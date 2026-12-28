from __future__ import annotations

import asyncio
import json
import time
import uuid
from abc import ABC, abstractmethod
from typing import Any


class BaseCache(ABC):
    @abstractmethod
    async def get(self, key: str) -> str | None: ...

    @abstractmethod
    async def set(self, key: str, value: str, ttl: int | None = None) -> None: ...

    @abstractmethod
    async def delete(self, key: str) -> None: ...

    @abstractmethod
    async def incr(self, key: str, window: int) -> int: ...

    @abstractmethod
    async def acquire_lock(self, key: str, ttl: int) -> str | None: ...

    @abstractmethod
    async def release_lock(self, key: str, token: str) -> None: ...

    async def get_json(self, key: str) -> Any | None:
        raw = await self.get(key)
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except (ValueError, TypeError):
            return None

    async def set_json(self, key: str, value: Any, ttl: int | None = None) -> None:
        await self.set(key, json.dumps(value, ensure_ascii=False), ttl=ttl)

    async def close(self) -> None:
        return None


class MemoryCache(BaseCache):
    """In-process fallback used in tests and when Redis is not configured."""

    def __init__(self) -> None:
        self._values: dict[str, tuple[str, float | None]] = {}
        self._lock = asyncio.Lock()

    def _purge(self, key: str, now: float) -> None:
        entry = self._values.get(key)
        if entry is not None:
            expires_at = entry[1]
            if expires_at is not None and expires_at <= now:
                self._values.pop(key, None)

    def _purge_expired(self, now: float) -> None:
        expired = [
            key
            for key, (_, expires_at) in self._values.items()
            if expires_at is not None and expires_at <= now
        ]
        for key in expired:
            self._values.pop(key, None)

    async def get(self, key: str) -> str | None:
        async with self._lock:
            self._purge(key, time.monotonic())
            entry = self._values.get(key)
            return entry[0] if entry else None

    async def set(self, key: str, value: str, ttl: int | None = None) -> None:
        async with self._lock:
            now = time.monotonic()
            self._purge_expired(now)
            expires = now + ttl if ttl else None
            self._values[key] = (value, expires)

    async def delete(self, key: str) -> None:
        async with self._lock:
            self._values.pop(key, None)

    async def incr(self, key: str, window: int) -> int:
        async with self._lock:
            now = time.monotonic()
            self._purge_expired(now)
            self._purge(key, now)
            entry = self._values.get(key)
            if entry is None:
                count = 1
                self._values[key] = (str(count), now + max(1, window))
            else:
                count = int(entry[0]) + 1
                self._values[key] = (str(count), entry[1])
            return count

    async def acquire_lock(self, key: str, ttl: int) -> str | None:
        token = uuid.uuid4().hex
        async with self._lock:
            now = time.monotonic()
            self._purge_expired(now)
            self._purge(key, now)
            if key in self._values:
                return None
            self._values[key] = (token, now + max(1, ttl))
            return token

    async def release_lock(self, key: str, token: str) -> None:
        async with self._lock:
            entry = self._values.get(key)
            if entry is not None and entry[0] == token:
                self._values.pop(key, None)


class RedisCache(BaseCache):
    def __init__(self, client: Any) -> None:
        self._client = client

    async def get(self, key: str) -> str | None:
        value = await self._client.get(key)
        if value is None:
            return None
        if isinstance(value, bytes):
            return value.decode("utf-8")
        return str(value)

    async def set(self, key: str, value: str, ttl: int | None = None) -> None:
        if ttl:
            await self._client.set(key, value, ex=ttl)
        else:
            await self._client.set(key, value)

    async def delete(self, key: str) -> None:
        await self._client.delete(key)

    async def incr(self, key: str, window: int) -> int:
        value = int(await self._client.incr(key))
        if value == 1:
            await self._client.expire(key, max(1, window))
        return value

    async def acquire_lock(self, key: str, ttl: int) -> str | None:
        token = uuid.uuid4().hex
        acquired = await self._client.set(key, token, nx=True, ex=max(1, ttl))
        return token if acquired else None

    async def release_lock(self, key: str, token: str) -> None:
        script = (
            "if redis.call('get', KEYS[1]) == ARGV[1] then "
            "return redis.call('del', KEYS[1]) else return 0 end"
        )
        try:
            await self._client.eval(script, 1, key, token)
        except Exception:
            try:
                await self._client.delete(key)
            except Exception:
                pass

    async def close(self) -> None:
        try:
            await self._client.aclose()
        except Exception:
            pass
