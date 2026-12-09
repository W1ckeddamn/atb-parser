"""Async storage for products and their price history (SQLite or PostgreSQL)."""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, String, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, selectinload

from .models import Product

logger = logging.getLogger(__name__)

DEFAULT_DATABASE_URL = "sqlite+aiosqlite:///atb_prices.db"
DATABASE_URL_ENV = "ATB_DATABASE_URL"


def database_url_from_env() -> str:
    """Database URL from ``ATB_DATABASE_URL`` or a local SQLite file."""
    return os.environ.get(DATABASE_URL_ENV) or DEFAULT_DATABASE_URL


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class ProductRecord(Base):
    """Product metadata. Prices live in :class:`PriceRecord`."""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    title: Mapped[str] = mapped_column(String(255))
    brand: Mapped[str | None] = mapped_column(String(100))
    category: Mapped[str | None] = mapped_column(String(100))
    national_cashback: Mapped[bool] = mapped_column(Boolean, default=False)
    image_url: Mapped[str | None] = mapped_column(String(500))
    product_link: Mapped[str | None] = mapped_column(String(500))

    prices: Mapped[list[PriceRecord]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="PriceRecord.id",
    )


class PriceRecord(Base):
    """A price observation. A row is added only when the price changes."""

    __tablename__ = "price_history"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    price: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    product: Mapped[ProductRecord] = relationship(back_populates="prices")


@dataclass(frozen=True, slots=True)
class SaveStats:
    created: int
    updated: int
    price_changes: int


class Database:
    """Thin async wrapper around the engine.

    >>> async with Database("sqlite+aiosqlite:///atb_prices.db") as db:
    ...     await db.save_products(products)
    """

    def __init__(self, url: str | None = None, *, echo: bool = False) -> None:
        self.url = url or database_url_from_env()
        self.engine: AsyncEngine = create_async_engine(self.url, echo=echo)
        self._session = async_sessionmaker(self.engine, expire_on_commit=False)

    async def __aenter__(self) -> Database:
        await self.create_tables()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    async def create_tables(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def close(self) -> None:
        await self.engine.dispose()

    async def save_products(self, products: Iterable[Product]) -> SaveStats:
        """Upsert products and record prices that changed since the last run."""
        by_id = {p.id: p for p in products}
        if not by_id:
            return SaveStats(0, 0, 0)
        ids = list(by_id)

        async with self._session() as session, session.begin():
            existing = {
                record.id: record
                for record in await session.scalars(
                    select(ProductRecord).where(ProductRecord.id.in_(ids))
                )
            }

            latest_ids = (
                select(func.max(PriceRecord.id))
                .where(PriceRecord.product_id.in_(ids))
                .group_by(PriceRecord.product_id)
            )
            last_price = {
                record.product_id: record.price
                for record in await session.scalars(
                    select(PriceRecord).where(PriceRecord.id.in_(latest_ids))
                )
            }

            created = updated = changes = 0
            for product in by_id.values():
                fields = {
                    "title": product.title,
                    "brand": product.brand,
                    "category": product.category,
                    "national_cashback": product.national_cashback,
                    "image_url": product.image_url,
                    "product_link": product.product_link,
                }
                record = existing.get(product.id)
                if record is None:
                    session.add(ProductRecord(id=product.id, **fields))
                    created += 1
                else:
                    for key, value in fields.items():
                        setattr(record, key, value)
                    updated += 1

                previous = last_price.get(product.id)
                if previous is None or round(previous, 2) != round(product.price, 2):
                    session.add(PriceRecord(product_id=product.id, price=product.price))
                    changes += 1

        stats = SaveStats(created=created, updated=updated, price_changes=changes)
        logger.info("Saved %d products (%s)", len(by_id), stats)
        return stats

    async def get_products(self, *, with_prices: bool = True) -> list[ProductRecord]:
        query = select(ProductRecord).order_by(ProductRecord.id)
        if with_prices:
            query = query.options(selectinload(ProductRecord.prices))
        async with self._session() as session:
            return list(await session.scalars(query))

    async def price_history(self, product_id: int) -> list[PriceRecord]:
        query = (
            select(PriceRecord).where(PriceRecord.product_id == product_id).order_by(PriceRecord.id)
        )
        async with self._session() as session:
            return list(await session.scalars(query))
