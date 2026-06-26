from __future__ import annotations

import asyncio
import logging
import os
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from config import SETTINGS

logger = logging.getLogger(__name__)

_COINGECKO_BASE = "https://api.coingecko.com/api/v3"
_BINANCE_BASE = "https://data-api.binance.vision/api/v3"
_SEARCH_CACHE_SECONDS = 300
_QUOTE_CACHE_SECONDS = 20
_BINANCE_SYMBOL_CACHE_SECONDS = 1800
_SAFE_COIN_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
_SAFE_BINANCE_SYMBOL = re.compile(r"^[A-Z0-9]{2,20}$")

_SEARCH_CACHE: dict[str, tuple[float, list[CryptoSearchResult]]] = {}
_QUOTE_CACHE: dict[str, tuple[float, CryptoQuote]] = {}
_BINANCE_SYMBOLS_CACHE: tuple[float, list[str]] | None = None


@dataclass(frozen=True, slots=True)
class CryptoSearchResult:
    coin_id: str
    name: str
    symbol: str
    market_cap_rank: int | None = None
    source: str = "CoinGecko"


@dataclass(frozen=True, slots=True)
class CryptoQuote:
    coin_id: str
    name: str
    symbol: str
    price_usd: float
    change_24h: float | None
    high_24h: float | None
    low_24h: float | None
    volume_24h: float | None
    market_cap: float | None
    market_cap_rank: int | None
    updated_at: datetime
    source: str


_PERSIAN_ALIASES = {
    "بیت کوین": "bitcoin",
    "بیت‌کوین": "bitcoin",
    "بیتکوین": "bitcoin",
    "اتریوم": "ethereum",
    "اتر": "ethereum",
    "تتر": "tether",
    "بایننس": "binancecoin",
    "بی ان بی": "binancecoin",
    "سولانا": "solana",
    "ریپل": "ripple",
    "دوج": "dogecoin",
    "دوج کوین": "dogecoin",
    "کاردانو": "cardano",
    "ترون": "tron",
    "تون": "the-open-network",
    "تون کوین": "the-open-network",
    "شیبا": "shiba-inu",
    "لایت کوین": "litecoin",
    "آوالانچ": "avalanche-2",
    "پولکادات": "polkadot",
    "چین لینک": "chainlink",
}

_POPULAR_NAMES = {
    "bitcoin": "Bitcoin",
    "ethereum": "Ethereum",
    "tether": "Tether",
    "binancecoin": "BNB",
    "solana": "Solana",
    "ripple": "XRP",
    "dogecoin": "Dogecoin",
    "the-open-network": "Toncoin",
    "cardano": "Cardano",
    "tron": "TRON",
}

_POPULAR_IDS = {
    "bitcoin": "BTC",
    "ethereum": "ETH",
    "tether": "USDT",
    "binancecoin": "BNB",
    "solana": "SOL",
    "ripple": "XRP",
    "dogecoin": "DOGE",
    "the-open-network": "TON",
    "cardano": "ADA",
    "tron": "TRX",
}


def popular_crypto_assets() -> list[CryptoSearchResult]:
    return [CryptoSearchResult(coin_id=coin_id, name=_POPULAR_NAMES[coin_id], symbol=symbol) for coin_id, symbol in _POPULAR_IDS.items()]


def _local_search(query: str) -> list[CryptoSearchResult]:
    lowered = query.casefold()
    alias_id = _PERSIAN_ALIASES.get(lowered)
    results: list[CryptoSearchResult] = []
    for coin_id, symbol in _POPULAR_IDS.items():
        if alias_id == coin_id or lowered in {coin_id.casefold(), symbol.casefold(), _POPULAR_NAMES[coin_id].casefold()}:
            results.append(CryptoSearchResult(coin_id=coin_id, name=_POPULAR_NAMES[coin_id], symbol=symbol))
    return results


def _normalize_query(value: str) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    text = re.sub(r"\s+", " ", text)
    if len(text) < 2:
        raise ValueError("نام یا نماد ارز باید حداقل ۲ کاراکتر باشد")
    if len(text) > 64:
        raise ValueError("عبارت جستجو بیش از حد طولانی است")
    return text


def _headers() -> dict[str, str]:
    headers = {"User-Agent": "VordexFXBot/3.13.2", "Accept": "application/json"}
    demo_key = os.getenv("COINGECKO_DEMO_API_KEY", "").strip()
    if demo_key:
        headers["x-cg-demo-api-key"] = demo_key
    return headers


async def _get_json(url: str, *, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> Any:
    timeout = httpx.Timeout(SETTINGS.request_timeout_seconds)
    request_headers = _headers()
    if headers:
        request_headers.update(headers)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers=request_headers) as client:
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                response = await client.get(url, params=params)
                response.raise_for_status()
                return response.json()
            except (httpx.HTTPError, ValueError) as exc:
                last_error = exc
                if attempt == 0:
                    await asyncio.sleep(0.35)
        raise RuntimeError("سرویس قیمت ارز دیجیتال در دسترس نیست") from last_error


def _safe_float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result else None


def _safe_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _search_sort_key(item: CryptoSearchResult, query: str) -> tuple[int, int, int, str]:
    lowered = query.casefold()
    exact_symbol = item.symbol.casefold() == lowered
    exact_name = item.name.casefold() == lowered
    rank = item.market_cap_rank if item.market_cap_rank and item.market_cap_rank > 0 else 10_000_000
    return (0 if exact_symbol else 1, 0 if exact_name else 1, rank, item.name.casefold())


async def _search_coingecko(query: str, limit: int) -> list[CryptoSearchResult]:
    alias_id = _PERSIAN_ALIASES.get(query.casefold())
    search_term = alias_id or query
    payload = await _get_json(f"{_COINGECKO_BASE}/search", params={"query": search_term})
    coins = payload.get("coins", []) if isinstance(payload, dict) else []
    results: list[CryptoSearchResult] = []
    for row in coins:
        if not isinstance(row, dict):
            continue
        coin_id = str(row.get("id") or "").strip().lower()
        symbol = str(row.get("symbol") or "").strip().upper()
        name = str(row.get("name") or "").strip()
        if not _SAFE_COIN_ID.fullmatch(coin_id) or not symbol or not name:
            continue
        results.append(
            CryptoSearchResult(
                coin_id=coin_id,
                name=name[:80],
                symbol=symbol[:16],
                market_cap_rank=_safe_int(row.get("market_cap_rank")),
            )
        )
    if alias_id:
        results.sort(key=lambda item: (0 if item.coin_id == alias_id else 1, *_search_sort_key(item, query)))
    else:
        results.sort(key=lambda item: _search_sort_key(item, query))
    return results[:limit]


async def _binance_symbols() -> list[str]:
    global _BINANCE_SYMBOLS_CACHE
    now = time.monotonic()
    if _BINANCE_SYMBOLS_CACHE and now - _BINANCE_SYMBOLS_CACHE[0] < _BINANCE_SYMBOL_CACHE_SECONDS:
        return list(_BINANCE_SYMBOLS_CACHE[1])
    payload = await _get_json(f"{_BINANCE_BASE}/exchangeInfo")
    rows = payload.get("symbols", []) if isinstance(payload, dict) else []
    symbols = sorted(
        {
            str(row.get("symbol") or "").upper()
            for row in rows
            if isinstance(row, dict)
            and row.get("status") == "TRADING"
            and row.get("quoteAsset") == "USDT"
            and _SAFE_BINANCE_SYMBOL.fullmatch(str(row.get("symbol") or "").upper())
        }
    )
    _BINANCE_SYMBOLS_CACHE = (now, symbols)
    return symbols


async def _search_binance(query: str, limit: int) -> list[CryptoSearchResult]:
    normalized = re.sub(r"[^A-Za-z0-9]", "", query).upper()
    if not normalized:
        return []
    if normalized.endswith("USDT"):
        normalized = normalized[:-4]
    symbols = await _binance_symbols()
    exact = f"{normalized}USDT"
    matched = [symbol for symbol in symbols if symbol == exact]
    matched.extend(symbol for symbol in symbols if symbol != exact and symbol.startswith(normalized) and symbol.endswith("USDT"))
    results: list[CryptoSearchResult] = []
    for pair in matched[:limit]:
        base = pair[:-4]
        results.append(CryptoSearchResult(coin_id=f"bn-{pair.lower()}", name=base, symbol=base, source="Binance"))
    return results


async def search_crypto(query: str, *, limit: int = 8) -> list[CryptoSearchResult]:
    normalized = _normalize_query(query)
    limit = max(1, min(int(limit), 10))
    cache_key = normalized.casefold()
    cached = _SEARCH_CACHE.get(cache_key)
    if cached and time.monotonic() - cached[0] < _SEARCH_CACHE_SECONDS:
        return list(cached[1][:limit])

    results = _local_search(normalized)
    if results:
        _SEARCH_CACHE[cache_key] = (time.monotonic(), list(results))
        return results[:limit]
    try:
        remote_results = await _search_coingecko(normalized, limit)
        known_ids = {item.coin_id for item in results}
        results.extend(item for item in remote_results if item.coin_id not in known_ids)
    except Exception:
        logger.warning("CoinGecko search failed", exc_info=True)
    if not results:
        try:
            results = await _search_binance(normalized, limit)
        except Exception:
            logger.warning("Binance symbol search failed", exc_info=True)
    results = results[:limit]
    _SEARCH_CACHE[cache_key] = (time.monotonic(), list(results))
    return results


async def _fetch_coingecko_quote(coin_id: str) -> CryptoQuote:
    payload = await _get_json(
        f"{_COINGECKO_BASE}/coins/markets",
        params={
            "vs_currency": "usd",
            "ids": coin_id,
            "price_change_percentage": "24h",
            "precision": "full",
        },
    )
    if not isinstance(payload, list) or not payload or not isinstance(payload[0], dict):
        raise ValueError("ارز دیجیتال پیدا نشد")
    row = payload[0]
    price = _safe_float(row.get("current_price"))
    if price is None or price <= 0:
        raise RuntimeError("قیمت دریافتی نامعتبر بود")
    updated_raw = str(row.get("last_updated") or "")
    try:
        updated_at = datetime.fromisoformat(updated_raw.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        updated_at = datetime.now(UTC)
    return CryptoQuote(
        coin_id=coin_id,
        name=str(row.get("name") or coin_id)[:80],
        symbol=str(row.get("symbol") or "").upper()[:16],
        price_usd=price,
        change_24h=_safe_float(row.get("price_change_percentage_24h")),
        high_24h=_safe_float(row.get("high_24h")),
        low_24h=_safe_float(row.get("low_24h")),
        volume_24h=_safe_float(row.get("total_volume")),
        market_cap=_safe_float(row.get("market_cap")),
        market_cap_rank=_safe_int(row.get("market_cap_rank")),
        updated_at=updated_at,
        source="CoinGecko",
    )


async def _fetch_binance_quote(pair: str) -> CryptoQuote:
    pair = pair.upper()
    if not _SAFE_BINANCE_SYMBOL.fullmatch(pair):
        raise ValueError("نماد ارز دیجیتال نامعتبر است")
    payload = await _get_json(f"{_BINANCE_BASE}/ticker/24hr", params={"symbol": pair})
    if not isinstance(payload, dict):
        raise RuntimeError("پاسخ سرویس قیمت نامعتبر بود")
    price = _safe_float(payload.get("lastPrice"))
    if price is None or price <= 0:
        raise ValueError("نماد ارز دیجیتال پیدا نشد")
    base = pair[:-4] if pair.endswith("USDT") else pair
    close_time = _safe_int(payload.get("closeTime"))
    updated_at = datetime.fromtimestamp(close_time / 1000, tz=UTC) if close_time else datetime.now(UTC)
    return CryptoQuote(
        coin_id=f"bn-{pair.lower()}",
        name=base,
        symbol=base,
        price_usd=price,
        change_24h=_safe_float(payload.get("priceChangePercent")),
        high_24h=_safe_float(payload.get("highPrice")),
        low_24h=_safe_float(payload.get("lowPrice")),
        volume_24h=_safe_float(payload.get("quoteVolume")),
        market_cap=None,
        market_cap_rank=None,
        updated_at=updated_at,
        source="Binance",
    )


async def fetch_crypto_quote(coin_id: str, *, force: bool = False) -> CryptoQuote:
    normalized = str(coin_id or "").strip().lower()
    if normalized.startswith("bn-"):
        pair = normalized[3:].upper()
        if not _SAFE_BINANCE_SYMBOL.fullmatch(pair):
            raise ValueError("نماد ارز دیجیتال نامعتبر است")
    elif not _SAFE_COIN_ID.fullmatch(normalized):
        raise ValueError("شناسه ارز دیجیتال نامعتبر است")

    cached = _QUOTE_CACHE.get(normalized)
    if not force and cached and time.monotonic() - cached[0] < _QUOTE_CACHE_SECONDS:
        return cached[1]

    try:
        quote = await (_fetch_binance_quote(pair) if normalized.startswith("bn-") else _fetch_coingecko_quote(normalized))
    except Exception:
        if normalized in _POPULAR_IDS:
            quote = await _fetch_binance_quote(f"{_POPULAR_IDS[normalized]}USDT")
        else:
            raise
    _QUOTE_CACHE[normalized] = (time.monotonic(), quote)
    return quote


def clear_crypto_cache_for_tests() -> None:
    global _BINANCE_SYMBOLS_CACHE
    _SEARCH_CACHE.clear()
    _QUOTE_CACHE.clear()
    _BINANCE_SYMBOLS_CACHE = None
