import pytest

from atb_parser import Database, Product


@pytest.fixture
async def db():
    async with Database("sqlite+aiosqlite:///:memory:") as database:
        yield database


def make_product(product_id: int = 1, price: float = 10.0, **kwargs) -> Product:
    return Product(id=product_id, title=f"Product {product_id}", price=price, **kwargs)


async def test_save_new_products(db):
    stats = await db.save_products([make_product(1), make_product(2)])

    assert (stats.created, stats.updated, stats.price_changes) == (2, 0, 2)
    products = await db.get_products()
    assert [p.id for p in products] == [1, 2]
    assert [len(p.prices) for p in products] == [1, 1]


async def test_unchanged_price_is_not_duplicated(db):
    await db.save_products([make_product(1, 10.0)])
    stats = await db.save_products([make_product(1, 10.0)])

    assert (stats.created, stats.updated, stats.price_changes) == (0, 1, 0)
    assert len(await db.price_history(1)) == 1


async def test_price_change_is_recorded(db):
    await db.save_products([make_product(1, 10.0)])
    await db.save_products([make_product(1, 12.5)])
    await db.save_products([make_product(1, 10.0)])

    history = await db.price_history(1)
    assert [h.price for h in history] == [10.0, 12.5, 10.0]
    assert history[0].updated_at <= history[-1].updated_at


async def test_metadata_is_updated(db):
    await db.save_products([make_product(1, brand="Old")])
    await db.save_products([make_product(1, brand="New", national_cashback=True)])

    [product] = await db.get_products(with_prices=False)
    assert product.brand == "New"
    assert product.national_cashback is True


async def test_duplicate_ids_in_one_batch(db):
    stats = await db.save_products([make_product(1, 10.0), make_product(1, 11.0)])

    assert stats.created == 1
    assert [h.price for h in await db.price_history(1)] == [11.0]


async def test_empty_batch(db):
    stats = await db.save_products([])

    assert stats.created == stats.updated == stats.price_changes == 0
