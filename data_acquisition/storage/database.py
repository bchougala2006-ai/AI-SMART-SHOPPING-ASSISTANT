"""SQLite storage for electronics listings and their price snapshots."""

import hashlib
import json
import logging
import math
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Generator, List, Mapping, Optional, Union


LOGGER = logging.getLogger(__name__)
DEFAULT_DB_PATH = Path(__file__).with_name("electronics_prices.db")
DatabasePath = Union[str, Path]

STORE_PREFIXES = {
    "reliance digital": "REL",
    "tata cliq electronics": "CLIQ",
    "tata cliq": "CLIQ",
    "amazon india electronics": "AMZ",
    "amazon": "AMZ",
    "croma": "CROMA",
    "flipkart": "FLK",
    "meesho": "MSH",
    "myntra": "MYN",
    "ajio": "AJI",
    "nykaa": "NYK",
    "purplle": "PUR",
    "mamaearth": "MAM",
    "tira": "TIR",
}
STORE_PREFIX_ALIASES = {"flipkart": ("FLIP",)}


def get_connection(
    db_path: DatabasePath = DEFAULT_DB_PATH,
) -> sqlite3.Connection:
    """Open a SQLite connection with foreign-key checks enabled."""
    path_string = str(db_path)
    if path_string != ":memory:":
        Path(path_string).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path_string)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def _connection_scope(
    conn: Optional[sqlite3.Connection], db_path: DatabasePath
) -> Generator[sqlite3.Connection, None, None]:
    """Use a caller-owned connection or safely manage a new one."""
    if conn is not None:
        conn.execute("PRAGMA foreign_keys = ON")
        yield conn
        return

    connection = get_connection(db_path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def init_db(conn: sqlite3.Connection) -> None:
    """Create the product and price-history tables if they do not exist."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS products (
            product_id TEXT PRIMARY KEY,
            title TEXT,
            brand TEXT,
            model_id TEXT,
            variant_id TEXT,
            category TEXT,
            specifications TEXT,
            image_url TEXT,
            product_url TEXT,
            website TEXT NOT NULL,
            source_type TEXT NOT NULL DEFAULT 'scraped',
            UNIQUE (website, product_url)
        )
        """
    )
    product_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(products)").fetchall()
    }
    if "model_id" not in product_columns:
        conn.execute("ALTER TABLE products ADD COLUMN model_id TEXT")
    if "variant_id" not in product_columns:
        conn.execute("ALTER TABLE products ADD COLUMN variant_id TEXT")
    if "source_type" not in product_columns:
        conn.execute(
            "ALTER TABLE products ADD COLUMN source_type TEXT NOT NULL DEFAULT 'scraped'"
        )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS price_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT NOT NULL,
            price REAL,
            rating REAL,
            availability TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            source_type TEXT NOT NULL DEFAULT 'scraped',
            FOREIGN KEY (product_id)
                REFERENCES products (product_id)
                ON UPDATE CASCADE
                ON DELETE CASCADE
        )
        """
    )
    history_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(price_history)").fetchall()
    }
    if "source_type" not in history_columns:
        conn.execute(
            "ALTER TABLE price_history ADD COLUMN source_type TEXT NOT NULL DEFAULT 'scraped'"
        )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_price_history_product_time
        ON price_history (product_id, recorded_at)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_products_model_id
        ON products (model_id)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_products_model_variant
        ON products (model_id, variant_id)
        """
    )


def create_tables(
    conn: Optional[sqlite3.Connection] = None,
    db_path: DatabasePath = DEFAULT_DB_PATH,
) -> None:
    """Create or migrate the database tables, managing a connection if needed."""
    with _connection_scope(conn, db_path) as connection:
        init_db(connection)


def _clean_string(value: Any) -> Optional[str]:
    """Convert optional string-like fields to trimmed text."""
    if value is None:
        return None
    cleaned = " ".join(str(value).split())
    return cleaned or None


def _store_prefix(website: str) -> str:
    """Return a short stable prefix for a retailer."""
    known_prefix = STORE_PREFIXES.get(website.casefold())
    if known_prefix:
        return known_prefix
    words = re.findall(r"[A-Za-z0-9]+", website)
    return "".join(word[0] for word in words).upper() or "STORE"


def _scoped_product_id(
    website: str, supplied_id: Optional[str], product_url: Optional[str], title: Optional[str]
) -> str:
    """Prefix IDs by retailer so similar listings remain separate records."""
    prefix = _store_prefix(website)
    raw_id = _clean_string(supplied_id)
    if raw_id:
        accepted_prefixes = (prefix,) + STORE_PREFIX_ALIASES.get(
            website.casefold(), ()
        )
        if any(
            raw_id.upper().startswith(accepted_prefix + "_")
            for accepted_prefix in accepted_prefixes
        ):
            return raw_id
        return f"{prefix}_{raw_id}"
    identity = product_url or title or website
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12].upper()
    return f"{prefix}_{digest}"


def _optional_number(value: Any, field: str) -> Optional[float]:
    """Convert numeric fields safely, keeping missing or invalid values NULL."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        LOGGER.warning("Invalid %s value %r; storing NULL.", field, value)
        return None
    if not math.isfinite(number):
        LOGGER.warning("Non-finite %s value %r; storing NULL.", field, value)
        return None
    if field == "price" and number < 0:
        LOGGER.warning("Negative price value %r; storing NULL.", value)
        return None
    if field == "rating" and not 0 <= number <= 5:
        LOGGER.warning("Rating outside the 0-5 range %r; storing NULL.", value)
        return None
    return number


def _serialize_specifications(value: Any) -> Optional[str]:
    """Store optional specifications as text or JSON text."""
    if value is None:
        return None
    if isinstance(value, str):
        return _clean_string(value)
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        LOGGER.warning("Could not serialize specifications %r.", value)
        return _clean_string(value)


def upsert_product(
    conn: sqlite3.Connection, product_dict: Mapping[str, Any]
) -> str:
    """Insert or update one store listing and return its store-scoped ID.

    An existing row with the same store and product URL keeps its ID. If an ID
    is reused for a different URL in the same store, a URL hash prevents
    overwriting the other listing.
    """
    if not isinstance(product_dict, Mapping):
        raise TypeError("product_dict must be a mapping")

    website = _clean_string(product_dict.get("website"))
    if not website:
        raise ValueError("A product website/source is required.")

    product_url = _clean_string(
        product_dict.get("product_url") or product_dict.get("url")
    )
    title = _clean_string(product_dict.get("title"))

    existing_listing = None
    if product_url:
        existing_listing = conn.execute(
            """
            SELECT product_id FROM products
            WHERE website = ? AND product_url = ?
            """,
            (website, product_url),
        ).fetchone()

    if existing_listing:
        product_id = str(existing_listing[0])
    else:
        product_id = _scoped_product_id(
            website,
            _clean_string(product_dict.get("product_id")),
            product_url,
            title,
        )
        collision = conn.execute(
            "SELECT website, product_url FROM products WHERE product_id = ?",
            (product_id,),
        ).fetchone()
        if collision and (
            collision[0] != website
            or collision[1] != product_url
        ):
            identity = product_url or title or website
            suffix = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:10].upper()
            product_id = f"{product_id}_{suffix}"

    specifications = _serialize_specifications(product_dict.get("specifications"))
    conn.execute(
        """
        INSERT INTO products (
            product_id, title, brand, model_id, variant_id, category,
            specifications, image_url, product_url, website, source_type
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(product_id) DO UPDATE SET
            title = COALESCE(excluded.title, products.title),
            brand = COALESCE(excluded.brand, products.brand),
            model_id = COALESCE(excluded.model_id, products.model_id),
            variant_id = COALESCE(excluded.variant_id, products.variant_id),
            category = COALESCE(excluded.category, products.category),
            specifications = COALESCE(excluded.specifications, products.specifications),
            image_url = COALESCE(excluded.image_url, products.image_url),
            product_url = COALESCE(excluded.product_url, products.product_url),
            website = COALESCE(excluded.website, products.website),
            source_type = excluded.source_type
        """,
        (
            product_id,
            title,
            _clean_string(product_dict.get("brand")),
            _clean_string(product_dict.get("model_id")),
            _clean_string(product_dict.get("variant_id")),
            _clean_string(product_dict.get("category")),
            specifications,
            _clean_string(product_dict.get("image_url")),
            product_url,
            website,
            _clean_string(product_dict.get("source_type")) or "scraped",
        ),
    )
    return product_id


def insert_product(
    product: Mapping[str, Any],
    conn: Optional[sqlite3.Connection] = None,
    db_path: DatabasePath = DEFAULT_DB_PATH,
) -> str:
    """Insert or update one product listing and return its store-scoped ID."""
    with _connection_scope(conn, db_path) as connection:
        init_db(connection)
        return upsert_product(connection, product)


def insert_price_history(
    product: Mapping[str, Any],
    conn: Optional[sqlite3.Connection] = None,
    db_path: DatabasePath = DEFAULT_DB_PATH,
) -> int:
    """Append one price/rating/availability snapshot and return its row ID."""
    if not isinstance(product, Mapping):
        raise TypeError("product must be a mapping")
    product_id = _clean_string(product.get("product_id"))
    if not product_id:
        raise ValueError("A store-scoped product_id is required for price history.")

    price = _optional_number(product.get("price"), "price")
    rating = _optional_number(product.get("rating"), "rating")
    availability = _clean_string(product.get("availability")) or "Unavailable"
    if availability not in ("In Stock", "Out of Stock", "Unavailable"):
        LOGGER.warning(
            "Unrecognized availability %r; storing Unavailable.", availability
        )
        availability = "Unavailable"
    if price is None:
        availability = "Unavailable"
    recorded_at = (
        _clean_string(product.get("recorded_at"))
        or datetime.now(timezone.utc).isoformat()
    )
    source_type = _clean_string(product.get("source_type")) or "scraped"

    with _connection_scope(conn, db_path) as connection:
        init_db(connection)
        cursor = connection.execute(
            """
            INSERT INTO price_history (
                product_id, price, rating, availability, recorded_at, source_type
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (product_id, price, rating, availability, recorded_at, source_type),
        )
        return int(cursor.lastrowid)


def save_cleaned_products(
    records: List[Mapping[str, Any]],
    db_path: DatabasePath = DEFAULT_DB_PATH,
) -> int:
    """Save product rows and append snapshots in one transaction.

    Invalid input records are logged and skipped. A database error rolls back
    the batch and is re-raised so callers can handle it explicitly.
    """
    connection = get_connection(db_path)
    saved_count = 0
    try:
        with connection:
            init_db(connection)
            for record in records:
                try:
                    product_id = insert_product(record, conn=connection)
                    history_record = dict(record)
                    history_record["product_id"] = product_id
                    insert_price_history(history_record, conn=connection)
                    saved_count += 1
                except (TypeError, ValueError, sqlite3.IntegrityError):
                    LOGGER.exception("Skipping invalid product record %r.", record)
        return saved_count
    except sqlite3.Error:
        LOGGER.exception("Database transaction failed; the batch was rolled back.")
        raise
    finally:
        connection.close()


def get_all_products(
    conn: Optional[sqlite3.Connection] = None,
    db_path: DatabasePath = DEFAULT_DB_PATH,
) -> List[Dict[str, Any]]:
    """Return all stored product listing records for inspection."""
    with _connection_scope(conn, db_path) as connection:
        init_db(connection)
        cursor = connection.execute(
            """
            SELECT
                product_id, title, brand, model_id, variant_id, category,
                specifications, image_url, product_url, website, source_type
            FROM products
            ORDER BY website, title, product_id
            """
        )
        columns = [description[0] for description in cursor.description or ()]
        return [
            dict(row)
            if isinstance(row, sqlite3.Row)
            else dict(zip(columns, row))
            for row in cursor.fetchall()
        ]


def get_latest_prices_by_category(
    category: str,
    db_path: DatabasePath = DEFAULT_DB_PATH,
) -> List[Dict[str, Any]]:
    """Return each listing's latest price snapshot for a category."""
    connection = get_connection(db_path)
    try:
        init_db(connection)
        rows = connection.execute(
            """
            SELECT
                p.product_id, p.title, p.brand, p.model_id, p.variant_id,
                p.category, p.image_url, p.product_url, p.website, p.source_type,
                h.price, h.rating, h.availability, h.recorded_at,
                h.source_type AS history_source_type
            FROM products AS p
            JOIN price_history AS h
                ON h.id = (
                    SELECT h2.id
                    FROM price_history AS h2
                    WHERE h2.product_id = p.product_id
                    ORDER BY h2.recorded_at DESC, h2.id DESC
                    LIMIT 1
                )
            WHERE lower(p.category) = lower(?)
            ORDER BY p.website, p.title
            """,
            (category.strip(),),
        ).fetchall()
        return [dict(row) for row in rows]
    except sqlite3.Error:
        LOGGER.exception("Could not query latest prices for category %r.", category)
        raise
    finally:
        connection.close()


def get_price_comparison(
    model_id: str,
    db_path: DatabasePath = DEFAULT_DB_PATH,
    variant_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return latest listings for a model and exact optional variant ID."""
    normalized_model_id = _clean_string(model_id)
    if not normalized_model_id:
        raise ValueError("A model_id is required for price comparison.")

    connection = get_connection(db_path)
    try:
        init_db(connection)
        rows = connection.execute(
            """
            SELECT
                p.product_id, p.model_id, p.variant_id, p.title, p.brand,
                p.category, p.image_url, p.product_url, p.website, p.source_type,
                h.price, h.rating, h.availability, h.recorded_at,
                h.source_type AS history_source_type
            FROM products AS p
            JOIN price_history AS h
                ON h.id = (
                    SELECT h2.id
                    FROM price_history AS h2
                    WHERE h2.product_id = p.product_id
                    ORDER BY h2.recorded_at DESC, h2.id DESC
                    LIMIT 1
                )
            WHERE p.model_id = ?
                AND (
                    (? IS NULL AND (p.variant_id IS NULL OR p.variant_id = ''))
                    OR p.variant_id = ?
                )
            ORDER BY
                CASE WHEN h.price IS NULL THEN 1 ELSE 0 END,
                h.price ASC,
                p.website ASC
            """,
            (normalized_model_id, variant_id, variant_id),
        ).fetchall()
        return [dict(row) for row in rows]
    except sqlite3.Error:
        LOGGER.exception(
            "Could not compare prices for model_id %s.", normalized_model_id
        )
        raise
    finally:
        connection.close()


def format_price_comparison(
    model_id: str,
    db_path: DatabasePath = DEFAULT_DB_PATH,
    variant_id: Optional[str] = None,
    source_statuses: Optional[Mapping[str, Mapping[str, Any]]] = None,
    max_age_hours: int = 24,
) -> str:
    """Format comparable prices, freshness, stock, savings, and product links."""
    if max_age_hours < 0:
        raise ValueError("max_age_hours must be non-negative.")
    rows = get_price_comparison(model_id, db_path, variant_id=variant_id)
    if not rows:
        variant_text = (
            " and variant_id {!r}".format(variant_id) if variant_id else ""
        )
        return "No saved listings found for model_id {!r}{}.".format(
            model_id, variant_text
        )

    current_time = datetime.now(timezone.utc)
    eligible_prices_by_store: Dict[str, float] = {}
    row_statuses: List[str] = []
    current_failure_statuses = (
        "blocked",
        "no listing",
        "price unavailable",
        "request error",
    )
    for row in rows:
        run_status = (source_statuses or {}).get(row["website"], {}).get("status")
        status = run_status if run_status in current_failure_statuses else None
        if status is None:
            try:
                recorded_at = datetime.fromisoformat(
                    str(row["recorded_at"]).replace("Z", "+00:00")
                )
                if recorded_at.tzinfo is None:
                    recorded_at = recorded_at.replace(tzinfo=timezone.utc)
                stale = current_time - recorded_at > timedelta(hours=max_age_hours)
            except (TypeError, ValueError):
                stale = True
            status = (
                "data outdated"
                if stale
                else "price found" if row["price"] is not None else "no listing"
            )
        row_statuses.append(status)
        if (
            status == "price found"
            and row["price"] is not None
            and row["availability"] == "In Stock"
        ):
            price = float(row["price"])
            current_store_price = eligible_prices_by_store.get(row["website"])
            if current_store_price is None or price < current_store_price:
                eligible_prices_by_store[row["website"]] = price

    variant_label = variant_id or "unspecified"
    lines = [
        "Price comparison for {} (variant: {}):".format(model_id, variant_label)
    ]
    if not variant_id:
        lines.append(
            "WARNING: variant_id is not set; verify color/size/specifications before comparing."
        )

    lowest_price = (
        min(eligible_prices_by_store.values()) if eligible_prices_by_store else None
    )
    highest_price = (
        max(eligible_prices_by_store.values())
        if len(eligible_prices_by_store) > 1
        else None
    )
    for row_index, row in enumerate(rows):
        price = (
            f"₹{row['price']:,.2f}"
            if row["price"] is not None
            else "Unavailable"
        )
        status = row_statuses[row_index]
        recorded_source = row.get("history_source_type") or row.get("source_type")
        source_label = {
            "manual_csv": " [manual CSV]",
            "official_feed": " [approved feed CSV]",
        }.get(recorded_source, "")
        product_url = row.get("product_url") or "link unavailable"
        lines.append(
            "- {}: {} ({}, {}; checked {}){} | {}".format(
                row["website"],
                price,
                row["availability"],
                status,
                row["recorded_at"],
                source_label,
                product_url,
            )
        )
    if lowest_price is not None:
        savings = (highest_price or lowest_price) - lowest_price
        lines.append("Lowest fresh in-stock price: ₹{:,.2f}".format(lowest_price))
        if highest_price is not None and savings > 0:
            lines.append("Potential savings across stores: ₹{:,.2f}".format(savings))
    else:
        lines.append("No fresh in-stock prices are currently available to compare.")
    return "\n".join(lines)


def get_price_history(
    product_id: str,
    db_path: DatabasePath = DEFAULT_DB_PATH,
) -> List[Dict[str, Any]]:
    """Return all price snapshots for one store-scoped product ID."""
    connection = get_connection(db_path)
    try:
        init_db(connection)
        rows = connection.execute(
            """
            SELECT id, product_id, price, rating, availability, recorded_at,
                   source_type
            FROM price_history
            WHERE product_id = ?
            ORDER BY recorded_at, id
            """,
            (product_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    except sqlite3.Error:
        LOGGER.exception("Could not query price history for %s.", product_id)
        raise
    finally:
        connection.close()


if __name__ == "__main__":
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as temp_dir:
        test_db = Path(temp_dir) / "test_electronics.db"
        same_title_records = [
            {
                "product_id": "P001",
                "model_id": "sample-smart-tv",
                "title": "Sample Smart TV",
                "brand": "Example",
                "category": "tv",
                "url": "https://www.amazon.in/dp/EXAMPLE1",
                "website": "Amazon India Electronics",
                "image_url": "https://example.com/tv.jpg",
                "price": 19999,
                "rating": 4.2,
                "availability": "In Stock",
            },
            {
                "product_id": "P001",
                "model_id": "sample-smart-tv",
                "title": "Sample Smart TV",
                "brand": "Example",
                "category": "tv",
                "url": "https://www.reliancedigital.in/product/example1",
                "website": "Reliance Digital",
                "price": None,
                "rating": None,
                "availability": "Unavailable",
            },
            {
                "product_id": "P001",
                "model_id": "sample-smart-tv-second-listing",
                "title": "Sample Smart TV",
                "brand": "Example",
                "category": "tv",
                "url": "https://www.amazon.in/dp/EXAMPLE2",
                "website": "Amazon India Electronics",
                "price": 17999,
                "rating": 4.0,
                "availability": "In Stock",
            },
        ]
        assert save_cleaned_products(same_title_records, test_db) == 3
        latest = get_latest_prices_by_category("tv", test_db)
        assert len(latest) == 3
        stored_ids = {row["product_id"] for row in latest}
        assert "AMZ_P001" in stored_ids
        assert "REL_P001" in stored_ids
        assert any(product_id.startswith("AMZ_P001_") for product_id in stored_ids)
        comparison = get_price_comparison("sample-smart-tv", test_db)
        assert len(comparison) == 2
        assert comparison[0]["price"] == 19999.0
        assert comparison[1]["price"] is None
        assert get_price_history("AMZ_P001", test_db)[0]["price"] == 19999.0
        assert get_price_history("REL_P001", test_db)[0]["price"] is None
        assert len(get_all_products(db_path=test_db)) == 3
        updated_record = dict(same_title_records[0], image_url=None)
        assert insert_product(updated_record, db_path=test_db) == "AMZ_P001"
        amazon_product = next(
            row
            for row in get_all_products(db_path=test_db)
            if row["product_id"] == "AMZ_P001"
        )
        assert amazon_product["image_url"] == "https://example.com/tv.jpg"
        insert_price_history(
            {
                "product_id": "AMZ_P001",
                "price": -1,
                "rating": 4.0,
                "availability": "In Stock",
            },
            db_path=test_db,
        )
        last_snapshot = get_price_history("AMZ_P001", test_db)[-1]
        assert last_snapshot["price"] is None
        assert last_snapshot["availability"] == "Unavailable"
        print("SQLite storage tests passed; the database file was temporary.")
