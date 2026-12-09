# atb-parser

[![CI](https://github.com/W1ckeddamn/atb-parser/actions/workflows/ci.yml/badge.svg)](https://github.com/W1ckeddamn/atb-parser/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Async scraper and price tracker for [ATB Market](https://www.atbmarket.com), the Ukrainian grocery chain.
It downloads whole catalog categories, searches products, and keeps a price history in SQLite or PostgreSQL.

```console
$ atb-parser parse economy --save-db
Parsing category: economy
Saved to sqlite+aiosqlite:///atb_prices.db: 221 new, 3 updated, 221 price changes
Found 224 products in 2.9s
Price: avg 87.97, min 9.90, max 621.90 UAH
```

## Features

- Fetches every page of a category in parallel, with a concurrency limit, a delay and retries
- Fuzzy category lookup: `economy`, `Економія` and `еконо` all work
- Product search through the site's own search API
- Export to JSON or CSV
- Price history: a new row is stored only when the price actually changes
- SQLite out of the box; PostgreSQL through `asyncpg`
- Sync and async Python API with typed dataclasses

## Installation

Requires Python 3.11+. With [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/W1ckeddamn/atb-parser.git
cd atb-parser
uv sync
uv run atb-parser --help
```

Or with pip:

```bash
pip install .            # add [postgres] for PostgreSQL support
atb-parser --help
```

## CLI

| Command | What it does |
| --- | --- |
| `atb-parser categories` | List known categories and their slugs |
| `atb-parser parse CATEGORY` | Download every product of a category |
| `atb-parser search QUERY` | Search products by name |
| `atb-parser history PRODUCT_ID` | Show the stored price history of a product |

```bash
# Print products as JSON / save to a file (.json or .csv)
atb-parser parse "овочі та фрукти" --json > vegetables.json
atb-parser parse 285-bakaliya -o bakaliya.csv

# Store prices in the database (run it on a schedule to build a history)
atb-parser parse economy --save-db
atb-parser history 10711

# Be gentler with the site
atb-parser parse economy --delay 1 --concurrency 2

atb-parser search молоко
atb-parser search "кава" --json
```

Add `-v` before the command to see HTTP requests: `atb-parser -v parse economy`.

## Python API

```python
import asyncio
from atb_parser import AsyncATBParser, Database, find_category


async def main():
    slug = find_category("еконо")  # -> "economy"
    async with AsyncATBParser(delay=0.3, concurrency=4) as parser:
        products = await parser.parse_category(slug)
        milk = await parser.search("молоко")

    print(products[0])
    # Product(id=10711, title='Прокладки 12 шт Kotex Ultra Night', price=74.9,
    #         brand='Kotex', category='Гігієнічні прокладки/тампони', old_price=113.9, ...)

    async with Database("sqlite+aiosqlite:///atb_prices.db") as db:
        stats = await db.save_products(products)
        history = await db.price_history(products[0].id)


asyncio.run(main())
```

A synchronous `ATBParser` with the same methods is available for scripts and notebooks.

### Product fields

| Field | Type | Description |
| --- | --- | --- |
| `id` | `int` | ATB product id |
| `title` | `str` | Product name |
| `price` | `float` | Current price, UAH |
| `old_price` | `float \| None` | Price before the discount, if on sale |
| `brand`, `category` | `str \| None` | As reported by the site |
| `image_url`, `product_link` | `str \| None` | Absolute URLs |
| `national_cashback` | `bool` | Eligible for the "Національний Кешбек" program |

## Database

The database URL comes from `--db-url` or the `ATB_DATABASE_URL` environment variable.
The default is a local SQLite file, `atb_prices.db`.

```bash
# PostgreSQL
pip install ".[postgres]"
export ATB_DATABASE_URL="postgresql+asyncpg://user:password@localhost:5432/atb_prices"
atb-parser parse economy --save-db
```

Tables are created on first use:

- `products`: id, title, brand, category, national_cashback, image_url, product_link
- `price_history`: id, product_id → products.id, price, updated_at (UTC)

## Development

```bash
uv sync                    # installs dev tools too
uv run pytest              # tests run offline against recorded HTML
uv run ruff check .
uv run ruff format .
```

Project layout:

```
src/atb_parser/
  parser.py      HTTP clients and HTML/JSON parsing
  db.py          SQLAlchemy models and storage
  cli.py         click-based command line
  categories.py  category name → slug map
  models.py      Product / SearchItem dataclasses
tests/           pytest suite with an HTML fixture from the real site
```

## Disclaimer

This is an unofficial project, not affiliated with ATB Market. It uses the site's public endpoints,
which can change without notice. Keep request rates reasonable and respect the site's terms of use.

## License

[MIT](LICENSE)
