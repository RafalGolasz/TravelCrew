"""Short-lived search state, shared between workers when Redis is configured."""
import json
import os
from functools import lru_cache
from time import monotonic

from fastapi import HTTPException

_local: dict[str, tuple[float, dict]] = {}


@lru_cache
def redis_client(url: str):
    from redis.asyncio import Redis

    return Redis.from_url(url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2)


async def get(key: str) -> dict | None:
    url = os.getenv("REDIS_URL")
    if url:
        try:
            raw = await redis_client(url).get(f"travelcrew:v1:{key}")
            return json.loads(raw) if raw else None
        except Exception as exc:
            raise HTTPException(503, "Pamięć wyszukiwań Redis jest niedostępna.") from exc
    entry = _local.get(key)
    return entry[1] if entry and entry[0] > monotonic() else None


async def put(key: str, value: dict, ttl: int) -> None:
    url = os.getenv("REDIS_URL")
    if url:
        try:
            await redis_client(url).set(f"travelcrew:v1:{key}", json.dumps(value), ex=ttl)
            return
        except Exception as exc:
            raise HTTPException(503, "Pamięć wyszukiwań Redis jest niedostępna.") from exc
    now = monotonic()
    if len(_local) >= 1024:
        for name, (expires, _) in list(_local.items()):
            if expires <= now:
                _local.pop(name, None)
        if len(_local) >= 1024:
            _local.pop(next(iter(_local)))
    _local[key] = (now + ttl, value)



async def reserve(key: str, milliseconds: int) -> bool:
    """Reserve a provider's rate-limit slot across workers if Redis is enabled."""
    url = os.getenv("REDIS_URL")
    if url:
        try:
            return bool(await redis_client(url).set(f"travelcrew:v1:rate:{key}", "1", nx=True, px=milliseconds))
        except Exception as exc:
            raise HTTPException(503, "Pamięć wyszukiwań Redis jest niedostępna.") from exc
    name = f"rate:{key}"
    if await get(name) is not None:
        return False
    await put(name, {"reserved": True}, milliseconds / 1000)
    return True


async def health() -> dict:
    url = os.getenv("REDIS_URL")
    if not url:
        return {"status": "ok", "cache": "memory"}
    try:
        if await redis_client(url).ping():
            return {"status": "ok", "cache": "redis"}
    except Exception as exc:
        raise HTTPException(503, "Redis jest niedostępny.") from exc
    raise HTTPException(503, "Redis nie odpowiada na PING.")


async def close() -> None:
    url = os.getenv("REDIS_URL")
    try:
        if url and redis_client.cache_info().currsize:
            await redis_client(url).aclose()
    finally:
        redis_client.cache_clear()


_workflows: dict[str, tuple[float, int]] = {}


async def take_workflow_call(workflow: str, maximum: int) -> bool:
    """Reserve before network I/O. In Redis the check and increment are atomic."""
    ttl = 7200
    url = os.getenv("REDIS_URL")
    if url:
        script = """
        local n = tonumber(redis.call('GET', KEYS[1]) or '0')
        if n >= tonumber(ARGV[1]) then return 0 end
        redis.call('SET', KEYS[1], n + 1, 'EX', ARGV[2])
        return 1
        """
        try:
            return bool(await redis_client(url).eval(script, 1, "travelcrew:quota:" + workflow, maximum, ttl))
        except Exception as exc:
            raise HTTPException(503, "Nie można sprawdzić limitu workflow.") from exc
    now = monotonic()
    if len(_workflows) >= 1024:
        for key, (expires, _) in list(_workflows.items()):
            if expires <= now:
                del _workflows[key]
    expires, count = _workflows.get(workflow, (0, 0))
    if expires <= now:
        count = 0
    if count >= maximum:
        return False
    _workflows[workflow] = (now + ttl, count + 1)
    return True
