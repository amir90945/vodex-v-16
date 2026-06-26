from __future__ import annotations

import asyncio
from datetime import UTC

import pytest

from modules import crypto_prices


def setup_function() -> None:
    crypto_prices.clear_crypto_cache_for_tests()


def test_popular_assets_have_safe_callbacks() -> None:
    assets = crypto_prices.popular_crypto_assets()
    assert len(assets) >= 8
    assert assets[0].coin_id == "bitcoin"
    assert all(len(f"crypto_coin:{item.coin_id}".encode()) <= 64 for item in assets)


def test_search_crypto_supports_symbol_and_exact_sort(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_get_json(url: str, **kwargs):
        assert url.endswith("/search")
        assert kwargs["params"]["query"] == "BTC"
        return {
            "coins": [
                {"id": "bitcoin-cash", "name": "Bitcoin Cash", "symbol": "BCH", "market_cap_rank": 20},
                {"id": "bitcoin", "name": "Bitcoin", "symbol": "BTC", "market_cap_rank": 1},
            ]
        }

    monkeypatch.setattr(crypto_prices, "_get_json", fake_get_json)
    results = asyncio.run(crypto_prices.search_crypto("BTC"))
    assert results[0].coin_id == "bitcoin"
    assert results[0].symbol == "BTC"


def test_search_crypto_supports_persian_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_get_json(url: str, **kwargs):
        assert kwargs["params"]["query"] == "ethereum"
        return {"coins": [{"id": "ethereum", "name": "Ethereum", "symbol": "eth", "market_cap_rank": 2}]}

    monkeypatch.setattr(crypto_prices, "_get_json", fake_get_json)
    results = asyncio.run(crypto_prices.search_crypto("اتریوم"))
    assert results[0].coin_id == "ethereum"
    assert results[0].symbol == "ETH"


def test_fetch_coingecko_quote(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_get_json(url: str, **kwargs):
        assert url.endswith("/coins/markets")
        assert kwargs["params"]["ids"] == "bitcoin"
        return [
            {
                "id": "bitcoin",
                "name": "Bitcoin",
                "symbol": "btc",
                "current_price": 65000.5,
                "price_change_percentage_24h": 2.5,
                "high_24h": 66000,
                "low_24h": 62000,
                "total_volume": 12_000_000_000,
                "market_cap": 1_250_000_000_000,
                "market_cap_rank": 1,
                "last_updated": "2026-06-26T12:30:00Z",
            }
        ]

    monkeypatch.setattr(crypto_prices, "_get_json", fake_get_json)
    quote = asyncio.run(crypto_prices.fetch_crypto_quote("bitcoin"))
    assert quote.name == "Bitcoin"
    assert quote.symbol == "BTC"
    assert quote.price_usd == 65000.5
    assert quote.updated_at.tzinfo == UTC
    assert quote.source == "CoinGecko"


def test_popular_quote_falls_back_to_binance(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_coingecko(_coin_id: str):
        raise RuntimeError("down")

    async def fake_binance(pair: str):
        assert pair == "BTCUSDT"
        return crypto_prices.CryptoQuote(
            coin_id="bn-btcusdt",
            name="BTC",
            symbol="BTC",
            price_usd=64000,
            change_24h=1.2,
            high_24h=65000,
            low_24h=63000,
            volume_24h=5_000_000,
            market_cap=None,
            market_cap_rank=None,
            updated_at=crypto_prices.datetime.now(UTC),
            source="Binance",
        )

    monkeypatch.setattr(crypto_prices, "_fetch_coingecko_quote", fake_coingecko)
    monkeypatch.setattr(crypto_prices, "_fetch_binance_quote", fake_binance)
    quote = asyncio.run(crypto_prices.fetch_crypto_quote("bitcoin"))
    assert quote.source == "Binance"
    assert quote.coin_id == "bn-btcusdt"



def test_popular_symbol_search_works_without_network(monkeypatch: pytest.MonkeyPatch) -> None:
    async def should_not_run(*_args, **_kwargs):
        raise AssertionError("network should not be called for exact popular symbols")

    monkeypatch.setattr(crypto_prices, "_get_json", should_not_run)
    results = asyncio.run(crypto_prices.search_crypto("BTC"))
    assert results[0].coin_id == "bitcoin"


def test_rejects_unsafe_or_too_short_queries() -> None:
    with pytest.raises(ValueError):
        asyncio.run(crypto_prices.search_crypto("x"))
    with pytest.raises(ValueError):
        asyncio.run(crypto_prices.fetch_crypto_quote("../secret"))
