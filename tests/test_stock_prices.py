from __future__ import annotations

import asyncio

from modules import stock_prices


def setup_function() -> None:
    stock_prices._SEARCH_CACHE.clear()
    stock_prices._QUOTE_CACHE.clear()


def test_stock_search_parses_best_matches(monkeypatch) -> None:
    monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", "demo")

    async def fake_json(params):
        assert params["function"] == "SYMBOL_SEARCH"
        return {
            "bestMatches": [
                {
                    "1. symbol": "MSFT",
                    "2. name": "Microsoft Corporation",
                    "4. region": "United States",
                    "8. currency": "USD",
                    "9. matchScore": "0.99",
                }
            ]
        }

    monkeypatch.setattr(stock_prices, "_json", fake_json)
    rows = asyncio.run(stock_prices.search_stocks("Microsoft"))
    assert rows[0].symbol == "MSFT"
    assert rows[0].name == "Microsoft Corporation"


def test_stock_quote_parses_global_quote(monkeypatch) -> None:
    monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", "demo")

    async def fake_json(params):
        assert params["function"] == "GLOBAL_QUOTE"
        return {
            "Global Quote": {
                "01. symbol": "AAPL",
                "02. open": "200.00",
                "03. high": "205.00",
                "04. low": "198.50",
                "05. price": "203.40",
                "06. volume": "1234567",
                "07. latest trading day": "2026-06-25",
                "08. previous close": "201.00",
                "09. change": "2.40",
                "10. change percent": "1.1940%",
            }
        }

    monkeypatch.setattr(stock_prices, "_json", fake_json)
    quote = asyncio.run(stock_prices.fetch_stock_quote("AAPL"))
    assert quote.price == 203.4
    assert quote.change_percent == 1.194
    assert quote.volume == 1234567
