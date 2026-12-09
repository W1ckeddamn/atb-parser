"""Scrapers for the ATB Market catalog (https://www.atbmarket.com).

The catalog exposes a JSON endpoint ``/catalog/load-more-products/<slug>?page=N``
that returns rendered HTML of product cards plus the total page count.
Search goes through the multisearch.io widget the site itself uses.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
import uuid
from collections.abc import Iterable, Mapping
from difflib import get_close_matches
from typing import Any
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup, Tag

from .categories import CATEGORIES
from .models import Product, SearchItem

logger = logging.getLogger(__name__)

BASE_URL = "https://www.atbmarket.com/"
CATALOG_URL = "https://www.atbmarket.com/catalog/load-more-products/"

# Public parameters of the search widget embedded in atbmarket.com.
SEARCH_URL = "https://api.multisearch.io/"
SEARCH_PARAMS = {
    "id": "11280",
    "key": "63a6d0a760fd2d0562c4061b78e64754",
    "lang": "uk",
    "location": "498",
    "s": "mini",
}

USER_AGENTS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36 Edg/140.0.0.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:143.0) Gecko/20100101 Firefox/143.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.6 Safari/605.1.15",
)

DEFAULT_TIMEOUT = 20.0
MAX_ATTEMPTS = 3
CASHBACK_LABEL = "Національний Кешбек"


class ATBParserError(Exception):
    """Raised when the site returns something the parser can't handle."""


def build_headers() -> dict[str, str]:
    """Browser-like request headers with a random User-Agent."""
    return {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
        "Accept-Language": "uk-UA,uk;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": BASE_URL,
        "X-Requested-With": "XMLHttpRequest",
    }


# --------------------------------------------------------------------------- #
# Pure parsing helpers (no network)
# --------------------------------------------------------------------------- #


def find_category(query: str, categories: Mapping[str, str] = CATEGORIES) -> str | None:
    """Resolve a category name or slug (exact or fuzzy) to its slug."""
    needle = query.strip().lower()
    if not needle:
        return None

    lookup: dict[str, str] = {}
    for name, slug in categories.items():
        lookup[name.lower()] = slug
        lookup[slug.lower()] = slug

    if needle in lookup:
        return lookup[needle]

    prefixed = [key for key in lookup if key.startswith(needle)]
    if len(prefixed) == 1:
        return lookup[prefixed[0]]

    matches = get_close_matches(needle, list(lookup), n=1, cutoff=0.6)
    return lookup[matches[0]] if matches else None


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_card(card: Tag, base_url: str) -> Product | None:
    cart = card.find("div", class_="b-addToCart")
    if cart is None or not cart.get("data-itemid"):
        return None

    title_tag = card.find("div", class_="catalog-item__title")
    link_tag = title_tag.find("a") if title_tag else None
    title = title_tag.get_text(" ", strip=True) if title_tag else ""
    href = link_tag.get("href") if link_tag else None

    price_tag = card.find("data", class_="product-price__top")
    price = _to_float(price_tag.get("value")) if price_tag else None
    if price is None:
        return None

    old_price_tag = card.find("data", class_="product-price__bottom")
    img_tag = card.find("img", class_="catalog-item__img")

    return Product(
        id=int(cart["data-itemid"]),
        title=title,
        price=price,
        brand=cart.get("data-brand") or None,
        category=cart.get("data-category") or None,
        old_price=_to_float(old_price_tag.get("value")) if old_price_tag else None,
        image_url=img_tag.get("src") if img_tag else None,
        product_link=urljoin(base_url, href) if href else None,
        national_cashback=card.find(attrs={"data-tippy-content": CASHBACK_LABEL}) is not None,
    )


def parse_catalog_markup(markup: str, base_url: str = BASE_URL) -> list[Product]:
    """Extract products from the HTML returned by the catalog endpoint."""
    soup = BeautifulSoup(markup, "lxml")
    products: list[Product] = []
    for card in soup.find_all("article", class_="catalog-item"):
        try:
            product = _parse_card(card, base_url)
        except (TypeError, ValueError) as exc:
            logger.warning("Skipping malformed product card: %s", exc)
            continue
        if product is not None:
            products.append(product)
    return products


def parse_search_response(data: Mapping[str, Any]) -> list[SearchItem]:
    """Flatten a multisearch response into a list of items."""
    results = data.get("results")
    if not isinstance(results, Mapping):
        return []

    items: list[SearchItem] = []
    for group in results.get("item_groups", []):
        category = (group.get("category") or {}).get("name")
        for raw in group.get("items", []):
            price = _to_float(raw.get("price"))
            if price is None:
                continue
            items.append(
                SearchItem(
                    id=int(str(raw["id"]).split("_", 1)[0]),
                    title=raw.get("name", ""),
                    price=price,
                    currency=raw.get("currency", "грн"),
                    brand=raw.get("brand") or None,
                    category=category,
                    old_price=_to_float(raw.get("oldprice")),
                    url=raw.get("url"),
                    image_url=raw.get("picture"),
                    in_stock=bool(raw.get("is_presence", True)),
                )
            )
    return items


def _search_params(query: str) -> dict[str, str]:
    return {
        **SEARCH_PARAMS,
        "query": query,
        "q": uuid.uuid4().hex[:6],
        "uid": str(uuid.uuid4()),
        "m": str(int(time.time() * 1000)),
    }


def _unique(products: Iterable[Product]) -> list[Product]:
    seen: set[int] = set()
    unique: list[Product] = []
    for product in products:
        if product.id not in seen:
            seen.add(product.id)
            unique.append(product)
    return unique


def _decode_page(response: httpx.Response) -> tuple[int, list[Product]]:
    # The site answers the first page with "301 Moved Permanently" but no
    # Location header and a normal JSON body, so only 4xx/5xx are errors.
    if response.is_error:
        response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise ATBParserError(f"Unexpected non-JSON response from {response.url}") from exc
    if "markup" not in payload:
        raise ATBParserError(f"No 'markup' in response from {response.url}")
    return int(payload.get("page_count") or 1), parse_catalog_markup(payload["markup"])


def _catalog_url(category_slug: str) -> str:
    return urljoin(CATALOG_URL, category_slug)


# --------------------------------------------------------------------------- #
# Sync client
# --------------------------------------------------------------------------- #


class ATBParser:
    """Synchronous scraper. Use as a context manager to reuse the connection.

    >>> with ATBParser() as parser:
    ...     products = parser.parse_category("economy")
    """

    def __init__(self, delay: float = 0.3, timeout: float = DEFAULT_TIMEOUT) -> None:
        self.delay = delay
        self._client = httpx.Client(timeout=timeout, follow_redirects=True)

    def __enter__(self) -> ATBParser:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _get(self, url: str, params: Mapping[str, Any]) -> httpx.Response:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self._client.get(url, params=params, headers=build_headers())
                if response.status_code < 500:
                    return response
                logger.warning("HTTP %s from %s", response.status_code, response.url)
            except httpx.TransportError as exc:
                if attempt == MAX_ATTEMPTS:
                    raise
                logger.warning("Request to %s failed (%s), retrying", url, exc)
            time.sleep(attempt)
        return response

    def fetch_page(self, category_slug: str, page: int) -> tuple[int, list[Product]]:
        """Fetch one catalog page. Returns ``(page_count, products)``."""
        return _decode_page(self._get(_catalog_url(category_slug), {"page": page}))

    def parse_category(self, category_slug: str) -> list[Product]:
        """Fetch every page of a category, one after another."""
        page_count, products = self.fetch_page(category_slug, 1)
        for page in range(2, page_count + 1):
            time.sleep(self.delay)
            products.extend(self.fetch_page(category_slug, page)[1])
        return _unique(products)

    def search(self, query: str) -> list[SearchItem]:
        """Search products by name using the site's search widget."""
        response = self._get(SEARCH_URL, _search_params(query))
        response.raise_for_status()
        return parse_search_response(response.json())


# --------------------------------------------------------------------------- #
# Async client
# --------------------------------------------------------------------------- #


class AsyncATBParser:
    """Asynchronous scraper that downloads category pages concurrently.

    >>> async with AsyncATBParser(concurrency=4) as parser:
    ...     products = await parser.parse_category("economy")
    """

    def __init__(
        self,
        delay: float = 0.3,
        concurrency: int = 4,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be >= 1")
        self.delay = delay
        self._semaphore = asyncio.Semaphore(concurrency)
        self._client = httpx.AsyncClient(timeout=timeout, follow_redirects=True)

    async def __aenter__(self) -> AsyncATBParser:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get(self, url: str, params: Mapping[str, Any]) -> httpx.Response:
        async with self._semaphore:
            try:
                return await self._get_with_retries(url, params)
            finally:
                # Keep the slot busy for a moment: at most `concurrency`
                # requests per `delay` seconds hit the site.
                await asyncio.sleep(self.delay)

    async def _get_with_retries(self, url: str, params: Mapping[str, Any]) -> httpx.Response:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = await self._client.get(url, params=params, headers=build_headers())
                if response.status_code < 500:
                    return response
                logger.warning("HTTP %s from %s", response.status_code, response.url)
            except httpx.TransportError as exc:
                if attempt == MAX_ATTEMPTS:
                    raise
                logger.warning("Request to %s failed (%s), retrying", url, exc)
            await asyncio.sleep(attempt)
        return response

    async def fetch_page(self, category_slug: str, page: int) -> tuple[int, list[Product]]:
        """Fetch one catalog page. Returns ``(page_count, products)``."""
        response = await self._get(_catalog_url(category_slug), {"page": page})
        return _decode_page(response)

    async def parse_category(self, category_slug: str) -> list[Product]:
        """Fetch the first page, then the rest of the category in parallel."""
        page_count, products = await self.fetch_page(category_slug, 1)
        if page_count > 1:
            pages = await asyncio.gather(
                *(self.fetch_page(category_slug, page) for page in range(2, page_count + 1))
            )
            for _, page_products in pages:
                products.extend(page_products)
        return _unique(products)

    async def search(self, query: str) -> list[SearchItem]:
        """Search products by name using the site's search widget."""
        response = await self._get(SEARCH_URL, _search_params(query))
        response.raise_for_status()
        return parse_search_response(response.json())
