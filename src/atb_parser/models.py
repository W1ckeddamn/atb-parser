"""Plain data objects returned by the parsers."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class Product:
    """A product card from the ATB catalog."""

    id: int
    title: str
    price: float
    brand: str | None = None
    category: str | None = None
    old_price: float | None = None
    image_url: str | None = None
    product_link: str | None = None
    national_cashback: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class SearchItem:
    """A product returned by the site search."""

    id: int
    title: str
    price: float
    currency: str
    brand: str | None = None
    category: str | None = None
    old_price: float | None = None
    url: str | None = None
    image_url: str | None = None
    in_stock: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
