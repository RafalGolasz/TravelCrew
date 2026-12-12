"""Adapter SerpApi z lekkim, lokalnym cache TTL. Brak kluczy w logach/URL frontendowym."""
from __future__ import annotations

import asyncio
import os
import hashlib
import json
from contextvars import ContextVar
from dataclasses import dataclass
from uuid import uuid4
from datetime import datetime, timezone
from weakref import WeakValueDictionary
from typing import Any

import httpx
from .. import search_store


class SerpApiError(Exception):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
CACHE_TTL_SECONDS = 15 * 60
@dataclass
class Usage:
    workflow: str
    calls: int = 0
    cached: int = 0
    limited: bool = False


usage: ContextVar[Usage | None] = ContextVar("serpapi_usage", default=None)


def extra_search_enabled():
    return os.getenv("SERPAPI_EXTRA_SEARCH", "true").lower() not in {"0", "false", "off", "no"}



def fetched_at(payload: dict) -> str:
    return payload.get("_travelcrew_fetched_at") or datetime.now(timezone.utc).isoformat()


async def search_serpapi(params: dict[str, Any]) -> dict[str, Any]:
    meter = usage.get()
    if meter is None:
        meter = Usage(uuid4().hex)
        usage.set(meter)
    key = os.getenv("SERPAPI_API_KEY", "").strip()
    if not key:
        raise SerpApiError("Brak SERPAPI_API_KEY w backend/.env.", 503)

    digest = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()
    cache_key = f"serpapi:{digest}"
    cached = await search_store.get(cache_key)
    if cached is not None:
        meter.cached += 1
        return cached

    lock = _locks.setdefault(cache_key, asyncio.Lock())
    async with lock:
        cached = await search_store.get(cache_key)
        if cached is not None:
            meter.cached += 1
            return cached
        maximum = max(0, int(os.getenv("SERPAPI_WORKFLOW_MAX", "28")))
        if not await search_store.take_workflow_call(meter.workflow, maximum):
            meter.limited = True
            raise SerpApiError("Osiągnięto limit zapytań SerpApi dla tego wyszukiwania.", 429)
        meter.calls += 1
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(45.0), follow_redirects=False) as client:
                response = await client.get(
                    "https://serpapi.com/search.json",
                    params={**params, "api_key": key, "output": "json"},
                )
            if response.status_code in (401, 403):
                raise SerpApiError("SerpApi odrzuciło klucz API lub dostęp do usługi.", 502)
            if response.status_code == 429:
                raise SerpApiError("Wyczerpany limit lub zbyt wiele zapytań do SerpApi.", 429)
            response.raise_for_status()
            payload = response.json()
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise SerpApiError("Brak odpowiedzi SerpApi. Spróbuj ponownie.", 503) from exc
        except (httpx.HTTPStatusError, ValueError) as exc:
            raise SerpApiError("SerpApi zwróciło nieprawidłową odpowiedź.") from exc

        if not isinstance(payload, dict):
            raise SerpApiError("SerpApi nie zwróciło obiektu JSON.")
        if payload.get("error"):
            # Nie kopiujemy niekontrolowanej odpowiedzi do komunikatu w UI.
            raise SerpApiError("SerpApi zgłosiło błąd zapytania. Sprawdź parametry, limity i panel SerpApi.", 502)
        if payload.get("search_metadata", {}).get("status") == "Error":
            raise SerpApiError("Wyszukiwanie SerpApi zakończyło się błędem.", 502)
        stamp = (payload.get("search_metadata") or {}).get("processed_at")
        try:
            pulled = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            pulled = datetime.now(timezone.utc)
        payload["_travelcrew_fetched_at"] = pulled.isoformat()
        ttl = 30 if params.get("no_cache") else CACHE_TTL_SECONDS
        await search_store.put(cache_key, payload, ttl)
        return payload
