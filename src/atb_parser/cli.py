"""Command-line interface: ``atb-parser --help``."""

from __future__ import annotations

import asyncio
import csv
import json
import logging
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import click
import httpx

from . import __version__
from .categories import CATEGORIES
from .db import DATABASE_URL_ENV, Database
from .models import Product
from .parser import AsyncATBParser, ATBParserError, find_category

db_url_option = click.option(
    "--db-url",
    envvar=DATABASE_URL_ENV,
    show_envvar=True,
    help="SQLAlchemy async URL. Default: sqlite+aiosqlite:///atb_prices.db",
)


def _run(coro):
    try:
        return asyncio.run(coro)
    except (httpx.HTTPError, ATBParserError) as exc:
        raise click.ClickException(f"Request failed: {exc}") from exc


def _write_products(products: Sequence[Product], path: Path) -> None:
    rows = [p.to_dict() for p in products]
    if path.suffix.lower() == ".csv":
        with path.open("w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(Product.__dataclass_fields__))
            writer.writeheader()
            writer.writerows(rows)
    else:
        path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, prog_name="atb-parser")
@click.option("-v", "--verbose", is_flag=True, help="Show HTTP requests and debug logs.")
def cli(verbose: bool) -> None:
    """Scrape products and prices from ATB Market (atbmarket.com)."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    if not verbose:
        logging.getLogger("httpx").setLevel(logging.WARNING)


@cli.command()
def categories() -> None:
    """List known catalog categories."""
    width = max(map(len, CATEGORIES))
    for name, slug in CATEGORIES.items():
        click.echo(f"{name:<{width}}  {slug}")


@cli.command()
@click.argument("category")
@click.option(
    "-o",
    "--output",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Write products to a .json or .csv file.",
)
@click.option("--json", "as_json", is_flag=True, help="Print products as JSON to stdout.")
@click.option("--save-db", is_flag=True, help="Store products and price changes in the database.")
@db_url_option
@click.option(
    "-d",
    "--delay",
    type=click.FloatRange(min=0),
    default=0.3,
    show_default=True,
    help="Pause after each request, in seconds.",
)
@click.option(
    "--concurrency",
    type=click.IntRange(min=1),
    default=4,
    show_default=True,
    help="Maximum parallel requests.",
)
def parse(
    category: str,
    output: Path | None,
    as_json: bool,
    save_db: bool,
    db_url: str | None,
    delay: float,
    concurrency: int,
) -> None:
    """Download every product of CATEGORY (name or slug, fuzzy matched)."""
    slug = find_category(category)
    if slug is None:
        raise click.BadParameter(
            f"unknown category {category!r}; see `atb-parser categories`",
            param_hint="CATEGORY",
        )

    async def main() -> list[Product]:
        async with AsyncATBParser(delay=delay, concurrency=concurrency) as parser:
            products = await parser.parse_category(slug)
        if save_db and products:
            async with Database(db_url) as db:
                stats = await db.save_products(products)
            click.echo(
                f"Saved to {db.url}: {stats.created} new, {stats.updated} updated, "
                f"{stats.price_changes} price changes",
                err=True,
            )
        return products

    click.echo(f"Parsing category: {slug}", err=True)
    started = time.perf_counter()
    products = _run(main())
    elapsed = time.perf_counter() - started

    if as_json:
        click.echo(json.dumps([p.to_dict() for p in products], ensure_ascii=False, indent=2))
    if output:
        _write_products(products, output)
        click.echo(f"Wrote {len(products)} products to {output}", err=True)

    click.echo(f"Found {len(products)} products in {elapsed:.1f}s", err=True)
    if products:
        prices = [p.price for p in products]
        click.echo(
            f"Price: avg {sum(prices) / len(prices):.2f}, "
            f"min {min(prices):.2f}, max {max(prices):.2f} UAH",
            err=True,
        )


@cli.command()
@click.argument("query")
@click.option("--json", "as_json", is_flag=True, help="Print results as JSON.")
def search(query: str, as_json: bool) -> None:
    """Search products by name, e.g. `atb-parser search молоко`."""

    async def main():
        async with AsyncATBParser(delay=0) as parser:
            return await parser.search(query)

    items = _run(main())
    if as_json:
        click.echo(json.dumps([i.to_dict() for i in items], ensure_ascii=False, indent=2))
        return
    if not items:
        click.echo("Nothing found.")
        return

    current_category = object()
    for item in items:
        if item.category != current_category:
            current_category = item.category
            click.echo(f"\n{item.category or 'Other'}")
        price = f"{item.price:.2f} {item.currency}"
        if item.old_price:
            price = f"{price} (was {item.old_price:.2f})"
        brand = f" [{item.brand}]" if item.brand else ""
        click.echo(f"  {item.id:>7}  {item.title}{brand} — {price}")


@cli.command()
@click.argument("product_id", type=int)
@db_url_option
def history(product_id: int, db_url: str | None) -> None:
    """Show the stored price history of PRODUCT_ID."""

    async def main():
        async with Database(db_url) as db:
            return await db.price_history(product_id)

    records = _run(main())
    if not records:
        raise click.ClickException(f"No price history for product {product_id}")
    for record in records:
        click.echo(f"{record.updated_at:%Y-%m-%d %H:%M}  {record.price:.2f} UAH")


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
