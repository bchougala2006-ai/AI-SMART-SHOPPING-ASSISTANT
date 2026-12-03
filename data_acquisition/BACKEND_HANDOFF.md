# Backend Handoff

## Data model and identity

- `products` stores one retailer listing per store-scoped `product_id` (for
  example, `AMZ_...`, `FLK_...`, `MYN_...`). The existing `products` and
  `price_history` schema is unchanged.
- `price_history` stores timestamped price, rating, availability, and
  provenance snapshots. Use the latest snapshot for current-price views.
- `model_id` groups the same base product across retailers. Compare listings
  only when both `model_id` and `variant_id` match; variants distinguish
  attributes such as size, color, or storage.
- `source_type` identifies provenance: `scraped`, `manual_csv`, or
  `official_feed`.
- Category-specific `specifications` are JSON text in SQLite and are included
  in the ChromaDB product document.

SQLite is the source of truth for prices and history. ChromaDB is for semantic
product retrieval; do not use vector search as the authoritative price query.

## Python APIs

```python
from data_acquisition.pipeline import run_pipeline
from data_acquisition.storage.database import (
    create_tables,
    format_price_comparison,
    get_all_products,
    get_latest_prices_by_category,
    get_price_comparison,
    get_price_history,
)
from data_acquisition.storage.vector_store import search_similar_products
```

- `create_tables()` initializes or migrates the local SQLite schema.
- `get_all_products()` returns listing metadata.
- `get_price_history(product_id)` returns snapshots for one store listing.
- `get_latest_prices_by_category(category)` returns each listing's latest
  snapshot for a category.
- `get_price_comparison(model_id, variant_id=...)` returns latest rows for an
  exact model/variant pair. `format_price_comparison(...)` formats stock,
  freshness, links, and eligible prices.
- `search_similar_products(query, n_results=5)` returns Chroma matches with
  `product_id`, document, metadata, and cosine distance (lower is closer).
- `run_pipeline(limit=1, source=..., category=..., csv_input_path=...)` runs
  collection/import, cleaning, validation, SQLite persistence, and vector
  upsert. It returns stage counts, validated records, source statuses, and
  comparisons. Run this synchronous work in a background job rather than
  blocking an API request.

Default local paths are `data_acquisition/storage/electronics_prices.db` and
`data_acquisition/storage/chroma_db/`. These runtime stores are ignored by Git;
do not commit production database or vector-store files.

## API edge cases

- A missing or invalid price is `None` in Python / `null` in JSON, never `0`.
  Its availability is normalized to `"Unavailable"`. Ratings can also be
  `None`.
- A product-specific title may be valid even when its price is unavailable.
  Generic store landing pages with no price/rating and generic branding are
  rejected by validation.
- Do not recommend unavailable, out-of-stock, or stale prices as current
  bargains. Comparison formatting considers freshness and stock status.
- Preserve `source_type` in API responses. The included
  `sample_multi_category.csv` uses synthetic `manual_csv` demo prices and
  `example.com` links; it is not live or retailer-verified data.
- Registry entries for Amazon India, Reliance Digital, Croma, and Tata CLiQ
  have existing scraper connectors. Flipkart, Meesho, Myntra, AJIO, Nykaa,
  Purplle, Mamaearth, and Tira are feed/CSV-only until an approved connector
  is configured. A `feed only` status is not a failed live scrape.

## Local verification commands

Run these from the project root in PowerShell:

```powershell
.\.venv-chroma\Scripts\python.exe -m unittest discover -v
.\.venv-chroma\Scripts\python.exe -m data_acquisition.test_module
.\.venv-chroma\Scripts\python.exe -m data_acquisition.main --source csv --csv-input data_acquisition\sample_multi_category.csv --limit 6
```

The CSV command writes six demo product rows, six price-history snapshots, and
six ChromaDB documents to the local ignored stores. Running it again appends
new history snapshots. The CSV importer requires `product_id`, `model_id`,
`variant_id`, `title`, `category`, `website`, `product_url`, and `price`;
`url` is accepted as an alias in imported records. Optional columns include
brand, rating, availability, image URL, specifications, recorded time, and
source type.
