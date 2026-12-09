from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def catalog_markup() -> str:
    return (FIXTURES / "catalog_page.html").read_text(encoding="utf-8")


@pytest.fixture
def search_payload() -> dict:
    return {
        "query": "молоко",
        "total": 2,
        "results": {
            "item_groups": [
                {
                    "category": {"id": "398", "name": "Молоко", "count": 2},
                    "items": [
                        {
                            "id": "135089_1",
                            "name": "Молоко 0,9 кг Своя Лінія 1%",
                            "brand": "Своя Лінія",
                            "price": 51.8,
                            "currency": "грн",
                            "url": "https://www.atbmarket.com/product/moloko-09",
                            "picture": "https://src.zakaz.atbmarket.com/111301.jpg",
                            "is_presence": True,
                        },
                        {
                            "id": "168789_1",
                            "name": "Молоко 0,84 кг Ферма 2,5%",
                            "brand": "Ферма",
                            "price": 48.96,
                            "oldprice": 68.5,
                            "currency": "грн",
                            "is_presence": False,
                        },
                    ],
                }
            ],
            "categories": [],
        },
    }
