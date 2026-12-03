"""Supabase Auth: identify the user behind a request's bearer token.

The browser signs in with supabase-js and sends its access token as
`Authorization: Bearer <token>`. We ask Supabase who it belongs to
(GET /auth/v1/user), which also covers expiry and sign-out, and cache the
answer briefly so we don't call Supabase on every request.

Env: SUPABASE_URL, SUPABASE_ANON_KEY (both are public values).
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Optional

import httpx
from fastapi import Header, HTTPException

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_ANON_KEY = os.environ.get("SUPABASE_ANON_KEY", "")
CACHE_SECONDS = 60
_cache: dict[str, tuple[float, "User | None"]] = {}


@dataclass(frozen=True)
class User:
    id: str
    email: str


def configured() -> bool:
    return bool(SUPABASE_URL and SUPABASE_ANON_KEY)


async def _lookup(token: str) -> User | None:
    now = time.time()
    hit = _cache.get(token)
    if hit and hit[0] > now:
        return hit[1]
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(f"{SUPABASE_URL}/auth/v1/user",
                                 headers={"apikey": SUPABASE_ANON_KEY, "Authorization": f"Bearer {token}"})
    except httpx.HTTPError:
        raise HTTPException(503, "Sign-in service is unreachable. Try again in a moment.")
    user = None
    if r.status_code == 200:
        data = r.json()
        if data.get("id") and data.get("email"):
            user = User(data["id"], data["email"].lower())
    if len(_cache) > 5000:
        _cache.clear()
    _cache[token] = (now + CACHE_SECONDS, user)
    return user


async def optional_user(authorization: Optional[str] = Header(None)) -> User | None:
    if not configured() or not authorization or not authorization.lower().startswith("bearer "):
        return None
    return await _lookup(authorization.split(" ", 1)[1].strip())


async def require_user(authorization: Optional[str] = Header(None)) -> User:
    user = await optional_user(authorization)
    if user is None:
        raise HTTPException(401, "Please sign in first.")
    return user
