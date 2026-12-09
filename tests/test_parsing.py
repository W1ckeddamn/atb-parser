import pytest

from atb_parser import CATEGORIES, find_category, parse_catalog_markup, parse_search_response


def test_parses_all_product_cards(catalog_markup):
    products = parse_catalog_markup(catalog_markup)

    assert [p.id for p in products] == [10711, 11881, 543]
    assert [p.price for p in products] == [74.90, 69.90, 139.90]


def test_product_fields(catalog_markup):
    first = parse_catalog_markup(catalog_markup)[0]

    assert first.id == 10711
    assert first.title == "Прокладки 12 шт Kotex Ultra Night"
    assert first.brand == "Kotex"
    assert first.category == "Гігієнічні прокладки/тампони"
    assert first.price == 74.90
    assert first.old_price == 113.90
    assert (
        first.product_link == "https://www.atbmarket.com/product/prokladki-12-st-kotex-ultra-night"
    )
    assert first.image_url.endswith("catalog_list_10711.jpg")
    assert first.national_cashback is False


def test_detects_national_cashback(catalog_markup):
    products = parse_catalog_markup(catalog_markup)

    assert [p.national_cashback for p in products] == [False, False, True]


def test_skips_cards_without_cart_button():
    markup = '<article class="catalog-item"><div class="catalog-item__title">Ad</div></article>'

    assert parse_catalog_markup(markup) == []


def test_skips_cards_without_price():
    markup = """
    <article class="catalog-item">
      <div class="b-addToCart" data-itemid="1"></div>
      <div class="catalog-item__title"><a href="/product/x">X</a></div>
    </article>
    """

    assert parse_catalog_markup(markup) == []


def test_empty_markup():
    assert parse_catalog_markup("") == []


@pytest.mark.parametrize(
    ("query", "slug"),
    [
        ("economy", "economy"),
        ("Економія", "economy"),
        ("економія", "economy"),
        ("еконо", "economy"),
        ("Сири", "siri"),
        ("товари для тварин", "436-tovari-dlya-tvarin"),
        ("  285-bakaliya ", "285-bakaliya"),
    ],
)
def test_find_category(query, slug):
    assert find_category(query) == slug


@pytest.mark.parametrize("query", ["", "   ", "zzzzzzzz"])
def test_find_category_unknown(query):
    assert find_category(query) is None


def test_category_slugs_are_unique():
    slugs = list(CATEGORIES.values())
    assert len(slugs) == len(set(slugs))


def test_parse_search_response(search_payload):
    items = parse_search_response(search_payload)

    assert [i.id for i in items] == [135089, 168789]
    assert items[0].category == "Молоко"
    assert items[0].old_price is None
    assert items[1].old_price == 68.5
    assert items[1].in_stock is False


def test_parse_search_response_without_groups():
    assert parse_search_response({"results": [{"category_id": "1"}]}) == []
    assert parse_search_response({}) == []
