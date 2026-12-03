# Product Data Acquisition

This package collects configured product listings, cleans and validates them,
stores listing metadata and price history in SQLite, and indexes product
descriptions in ChromaDB for semantic search.

## Architecture

```text
catalog_config.py / authorized CSV import
                 |
                 v
SCRAPER_REGISTRY -> live connectors or CSV/feed import
        -> clean_products -> validate_products
        -> SQLite listings + price history
        -> ChromaDB descriptive product embeddings
```

The registry includes Amazon India, Flipkart, Meesho, Reliance Digital, Croma,
Tata CLiQ, Myntra, AJIO, Nykaa, Purplle, Mamaearth, and Tira. The configured
live scraper connectors remain Amazon India, Reliance Digital, Croma, and
Tata CLiQ. Other entries are explicitly feed/CSV-only until an approved
connector is configured; selecting one reports `feed only` rather than
pretending to scrape. Do not evade retailer access restrictions. Use an
authorized feed/API or the CSV workflow when live access is unavailable.

## Setup

From the project root in PowerShell, create or activate the project environment
and install the dependencies:

```powershell
py -3.13 -m venv .venv-chroma
.\.venv-chroma\Scripts\python.exe -m pip install requests beautifulsoup4 lxml chromadb playwright
.\.venv-chroma\Scripts\python.exe -m playwright install chromium
```

If `.venv-chroma` already exists, do not recreate it. Run the application with
that interpreter:

```powershell
.\.venv-chroma\Scripts\python.exe -m data_acquisition.main
```

The default is one configured Amazon product, a safe first run. `--limit`
applies per selected store. To attempt one product from all four sources:

The CLI configures stdout and stderr for UTF-8 automatically, so product titles
and rupee symbols do not require a separate `PYTHONIOENCODING` setting.

```powershell
.\.venv-chroma\Scripts\python.exe -m data_acquisition.main --source all --limit 1
```

Available source keys are `amazon`, `flipkart`, `meesho`, `reliance_digital`,
`croma`, `tatacliq`, `myntra`, `ajio`, `nykaa`, `purplle`, `mamaearth`, and
`tira`; use `csv` to run only an imported file. Supported categories are
`laptop`, `tv`, `smartwatch`, `earbuds`, `smartphones`, `appliances`, `clothing`,
`footwear`, `accessories`, and `beauty_skincare`.

```powershell
.\.venv-chroma\Scripts\python.exe -m data_acquisition.main --source amazon --category smartwatch --limit 2
```

The command reports live sources as `price found`, `blocked`, `no listing`,
`price unavailable`, `request error`, `not configured`, or `not checked`.
Registry-only sources report `feed only` until an approved connector is
configured. Price snapshots older than 24 hours are shown as `data outdated`.
Lowest-price and savings calculations include only fresh, in-stock prices. A
403/429 is reported as blocked, not retried or circumvented.

Reliance Digital, Tata CLiQ, and Croma use Playwright to render client-side
product pages before parsing. The fetcher waits for configured title selectors
and logs the returned HTML length plus title-selector and `₹` presence. You can
call a scraper's `get_page(url, headless=False)` while debugging to see the
browser; normal runs remain headless. If a retailer returns 401, 403, or 429,
the request is reported as blocked and is not retried or bypassed; use an
authorized retailer feed/API or the CSV import instead.

Playwright launches its bundled Chromium first. If that executable is missing,
the Windows fetcher checks the standard Chrome and Edge installation paths and
uses the first available browser. The browser's normal user agent and configured
viewport are used; this fallback addresses a missing local Playwright browser,
not retailer access restrictions.

Direct-file execution is also supported from the project root:

```powershell
.\.venv-chroma\Scripts\python.exe data_acquisition\main.py --source amazon --category smartwatch
```

## Updating products

Edit `ELECTRONICS_PRODUCTS` in `scrapers/electronics_config.py`. Each retailer
with an existing scraper has a separate list. This module remains available
for backward compatibility. `scrapers/catalog_config.py` adds the full source
registry, category choices, per-category specification field suggestions, and
store ID prefixes. For a new store with no approved scraper, use the CSV import
workflow rather than adding an unapproved live connector.

Use a direct product-page URL, an unused store-scoped `product_id`, the exact
category, and the brand. Specifications are optional.
Set `variant_id` consistently for the same exact color/storage/screen-size
variant at every store. Listings with different variant IDs are not compared.
If `variant_id` is omitted, the report warns that the comparison may not be
like-for-like.

```python
{
    "product_id": "CROMA_P005",
    "model_id": "fire-boltt-ninja-call-pro-plus",
    "variant_id": "black",
    "url": "REPLACE_WITH_THE_DIRECT_PRODUCT_URL",
    "brand": "Fire-Boltt",
    "category": "smartwatch",
    "specifications": {
        "Display": "1.83 inch",
        "Connectivity": "Bluetooth calling",
    },
}
```

`product_id` identifies one retailer listing; use a different store prefix and
ID for each listing, such as `AMZ_P001` and `CROMA_P005`. Use the same
`model_id` for the same base model and the same `variant_id` for the exact
variant. That is how SQLite groups only like-for-like listings without merging
the store records.

Use category-appropriate specification keys (for example `processor` and
`memory` for laptops, `size` and `material` for clothing, or `skin_type` and
`ingredients` for beauty products). SQLite stores specifications as JSON text;
ChromaDB uses them in the searchable product document.

Update a store's CSS selectors in that store's section of `STORE_CONFIGS` when
the retailer changes its HTML. Adding a product generally requires only its
configuration entry, not changes to the common scraper logic.

## Importing authorized or manually collected prices

Use the included [CSV template](./import_template.csv) for a retailer-approved
feed or a price you collected manually. It can represent Flipkart or any other
store by putting its name in the `website` column. Each row must include
`product_id`, `model_id`, `variant_id`, `title`, `category`, `website`,
`product_url`, and `price` (the price cell may be blank if unavailable).
Optional columns include `brand`, `rating`, `availability`, `image_url`,
`specifications` (plain text or JSON), `recorded_at` (ISO timestamp), and
`source_type`. Leave `source_type` blank or use `manual_csv` for manually
collected prices; use `official_feed` only when the data really came from an
authorized retailer feed. Other values are rejected.

Make a working copy of the header-only template, then add one row per store
listing.

```powershell
Copy-Item data_acquisition\import_template.csv data_acquisition\prices.csv
```

Use a unique `product_id` for every store listing, and identical `model_id`
and `variant_id` values only when the actual products and variants match.
Imports default to `source_type=manual_csv`; the pipeline does not label those
rows as scraped or retailer-verified.

```powershell
.\.venv-chroma\Scripts\python.exe -m data_acquisition.main --source all --limit 1 --csv-input data_acquisition\prices.csv --export-csv data_acquisition\price_comparisons.csv
```

For a CSV-only run that does not make live retailer requests:

```powershell
.\.venv-chroma\Scripts\python.exe -m data_acquisition.main --source csv --csv-input data_acquisition\prices.csv --export-csv data_acquisition\price_comparisons.csv
```

The input is added to the selected scraper run. The exported comparison CSV
contains stored listing details, retailer status, last recorded time,
availability, direct product links, and savings against the highest fresh
in-stock listing. Only models present in the current run or CSV input are
included in that run's comparison export.

## Storage

- SQLite database: `storage/electronics_prices.db`
- `products`: one row per store listing, keyed by store-scoped `product_id`.
- `price_history`: a timestamped price, rating, and availability snapshot for
  each successful collection, with its source type.
- `variant_id`: optional exact variant key used to prevent comparing different
  colors, sizes, or configurations.
- `source_type`: `scraped`, `manual_csv`, or `official_feed`, so data provenance
  remains identifiable.
- Persistent ChromaDB collection: `storage/chroma_db`

SQLite is the source of truth for prices and history. ChromaDB indexes the
product title, brand, category, model ID, and specifications, plus non-price
metadata for similarity search. It does not store prices or ratings as product
metadata. The default Chroma embedding function may download its model on the
first run.

The `search_similar_products(query, n_results=...)` helper in
`storage/vector_store.py` returns matching product IDs, documents, metadata,
and Chroma distance. Lower cosine distance means a closer match.

## Step 11 verification

Run the deterministic verification suite:

```powershell
.\.venv-chroma\Scripts\python.exe -m data_acquisition.test_module
```

It prints ten numbered `[PASS]` checks. It uses fixture HTML for all four
scraper parsers, a temporary SQLite database, and a uniquely identified
ChromaDB test document that is deleted after the search check. It does not
modify the production SQLite database or leave the test vector in the
collection.

The ten checks cover:

1. All four scraper adapters extract a product from fixture HTML.
2. The title is extracted and cleaned.
3. The price is numeric.
4. The rating is a decimal.
5. A missing price remains `None` and availability becomes `Unavailable`.
6. Same-store duplicates are removed while another store's listing remains.
7. SQLite stores the product.
8. SQLite stores a price-history snapshot.
9. ChromaDB stores an embedding and non-price metadata.
10. Similarity search returns the matching product.

Focused unit tests also cover generic landing-page rejection, catalog
categories, store prefixes, and registry entries.

Run the focused tests for the CSV workflow, exact-variant matching, stale-price
handling, source-block reporting, export, and existing-database migration:

```powershell
.\.venv-chroma\Scripts\python.exe -m unittest data_acquisition.test_features -v
```

These tests use temporary SQLite files and mocked web requests; they do not
change the production price database or make live retailer requests.

To additionally make one live request to a configured retailer, use
`--live`. This is optional; the retailer may return no data or block requests.

```powershell
.\.venv-chroma\Scripts\python.exe -m data_acquisition.test_module --live --source amazon
```

A live failure does not invalidate the deterministic offline checks. The
script reports blocked/no-data responses separately rather than pretending a
retailer returned a product.

## Capturing evidence

For a clear Step 11 demonstration, capture screenshots of:

1. The verification command and its ten `[PASS]` lines in the VS Code terminal.
2. A live `main.py` run showing scraped, validated, SQLite-saved, and
   Chroma-upsert counts. Note any retailer 403/no-data warnings.
3. The `products` and `price_history` tables opened with a VS Code SQLite
   viewer.
4. A `search_similar_products(...)` result showing the matched product ID and
   document.
5. The product entry in `electronics_config.py`, including its store-scoped
   `product_id`, `model_id`, and exact `variant_id` if comparing stores.
6. The exported comparison CSV opened in a spreadsheet, showing prices,
   statuses, timestamps, stock, and product links.

Do not include API credentials or other secrets in screenshots. A real
cross-store price comparison requires the same model to be returned by at
least two stores; a URL alone cannot overcome a retailer's access restrictions.
