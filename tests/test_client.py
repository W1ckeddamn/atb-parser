import httpx
import pytest
import respx

from atb_parser import AsyncATBParser, ATBParser, ATBParserError
from atb_parser.parser import CATALOG_URL, SEARCH_URL

URL = CATALOG_URL + "economy"


def page_response(request: httpx.Request, markup: str, page_count: int = 3) -> httpx.Response:
    page = int(request.url.params["page"])
    # Every page returns the same cards; give them page-specific ids.
    page_markup = markup.replace('data-itemid="', f'data-itemid="{page}0000')
    return httpx.Response(200, json={"markup": page_markup, "page_count": page_count})


@respx.mock
async def test_async_parse_category_fetches_all_pages(catalog_markup):
    route = respx.get(URL).mock(side_effect=lambda r: page_response(r, catalog_markup))

    async with AsyncATBParser(delay=0, concurrency=2) as parser:
        products = await parser.parse_category("economy")

    assert route.call_count == 3
    assert sorted(r.request.url.params["page"] for r in route.calls) == ["1", "2", "3"]
    assert len(products) == 9
    assert len({p.id for p in products}) == 9


@respx.mock
async def test_async_parse_category_deduplicates(catalog_markup):
    respx.get(URL).mock(
        return_value=httpx.Response(200, json={"markup": catalog_markup, "page_count": 2})
    )

    async with AsyncATBParser(delay=0) as parser:
        products = await parser.parse_category("economy")

    assert len(products) == 3


@respx.mock
def test_sync_parse_category(catalog_markup):
    route = respx.get(URL).mock(side_effect=lambda r: page_response(r, catalog_markup, 2))

    with ATBParser(delay=0) as parser:
        products = parser.parse_category("economy")

    assert route.call_count == 2
    assert len(products) == 6


@respx.mock
async def test_accepts_301_with_json_body(catalog_markup):
    # Real site behaviour: page 1 is a 301 without Location but with data.
    respx.get(URL).mock(
        return_value=httpx.Response(301, json={"markup": catalog_markup, "page_count": 1})
    )

    async with AsyncATBParser(delay=0) as parser:
        products = await parser.parse_category("economy")

    assert len(products) == 3


@respx.mock
async def test_not_found_raises():
    respx.get(CATALOG_URL + "nope").mock(return_value=httpx.Response(404))

    async with AsyncATBParser(delay=0) as parser:
        with pytest.raises(httpx.HTTPStatusError):
            await parser.parse_category("nope")


@respx.mock
async def test_non_json_response_raises():
    respx.get(URL).mock(return_value=httpx.Response(200, text="<html>captcha</html>"))

    async with AsyncATBParser(delay=0) as parser:
        with pytest.raises(ATBParserError):
            await parser.parse_category("economy")


@respx.mock
async def test_retries_server_errors(catalog_markup, monkeypatch):
    monkeypatch.setattr("atb_parser.parser.asyncio.sleep", _no_sleep)
    route = respx.get(URL).mock(
        side_effect=[
            httpx.Response(503),
            httpx.Response(200, json={"markup": catalog_markup, "page_count": 1}),
        ]
    )

    async with AsyncATBParser(delay=0) as parser:
        products = await parser.parse_category("economy")

    assert route.call_count == 2
    assert len(products) == 3


@respx.mock
async def test_search(search_payload):
    route = respx.get(SEARCH_URL).mock(return_value=httpx.Response(200, json=search_payload))

    async with AsyncATBParser(delay=0) as parser:
        items = await parser.search("молоко")

    params = route.calls.last.request.url.params
    assert params["query"] == "молоко"
    assert params["q"]  # required for grouped results
    assert [i.title for i in items] == ["Молоко 0,9 кг Своя Лінія 1%", "Молоко 0,84 кг Ферма 2,5%"]


def test_concurrency_must_be_positive():
    with pytest.raises(ValueError):
        AsyncATBParser(concurrency=0)


async def _no_sleep(_seconds: float) -> None:
    return None
