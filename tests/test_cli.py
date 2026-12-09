import json

import httpx
import respx
from click.testing import CliRunner

from atb_parser.cli import cli
from atb_parser.parser import CATALOG_URL, SEARCH_URL


def run(*args: str, env: dict | None = None):
    return CliRunner().invoke(cli, list(args), env=env, catch_exceptions=False)


def test_categories_lists_slugs():
    result = run("categories")

    assert result.exit_code == 0
    assert "economy" in result.output
    assert "Товари для тварин" in result.output


def test_parse_unknown_category():
    result = CliRunner().invoke(cli, ["parse", "zzzzzzzz"])

    assert result.exit_code == 2
    assert "unknown category" in result.output


@respx.mock
def test_parse_outputs_json_and_saves(tmp_path, catalog_markup):
    respx.get(CATALOG_URL + "economy").mock(
        return_value=httpx.Response(200, json={"markup": catalog_markup, "page_count": 1})
    )
    db_file = tmp_path / "prices.db"
    out_file = tmp_path / "products.csv"

    result = run(
        "parse",
        "еконо",
        "--json",
        "--delay",
        "0",
        "--save-db",
        "-o",
        str(out_file),
        env={"ATB_DATABASE_URL": f"sqlite+aiosqlite:///{db_file.as_posix()}"},
    )

    assert result.exit_code == 0, result.output
    assert db_file.exists()
    assert out_file.read_text(encoding="utf-8-sig").startswith("id,title,price")
    payload = json.loads(result.stdout)
    assert [p["id"] for p in payload] == [10711, 11881, 543]

    history = run(
        "history",
        "10711",
        env={"ATB_DATABASE_URL": f"sqlite+aiosqlite:///{db_file.as_posix()}"},
    )
    assert "74.90 UAH" in history.output


@respx.mock
def test_search(search_payload):
    respx.get(SEARCH_URL).mock(return_value=httpx.Response(200, json=search_payload))

    result = run("search", "молоко")

    assert result.exit_code == 0
    assert "Молоко 0,84 кг Ферма 2,5%" in result.output
    assert "was 68.50" in result.output


@respx.mock
def test_network_error_is_reported(monkeypatch):
    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr("atb_parser.parser.asyncio.sleep", no_sleep)
    route = respx.get(SEARCH_URL).mock(side_effect=httpx.ConnectError("boom"))

    result = CliRunner().invoke(cli, ["search", "x"])

    assert result.exit_code == 1
    assert "Request failed" in result.output
    assert route.call_count == 3
