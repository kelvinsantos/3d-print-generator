"""Stripe subscriptions, with Stripe as the only source of truth (no database).

- Each signed-in user maps to one Stripe Customer, found by email and tagged
  with metadata.supabase_user_id so a changed/shared email can't take over.
- "Pro" = the customer has a subscription that is active or trialing.
- Checkout and the customer portal are Stripe-hosted pages.
- Status is cached for a minute; the app asks for a refresh after checkout.

Env: STRIPE_SECRET_KEY, STRIPE_PRICE_MONTHLY, STRIPE_PRICE_YEARLY,
     PUBLIC_URL (optional; Render's RENDER_EXTERNAL_URL is used if unset).
"""

from __future__ import annotations

import os
import time
from typing import Any

import stripe

from . import auth

STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "")
PRICES = {
    "monthly": os.environ.get("STRIPE_PRICE_MONTHLY", ""),
    "yearly": os.environ.get("STRIPE_PRICE_YEARLY", ""),
}
CACHE_SECONDS = 60
ACTIVE = {"active", "trialing"}

stripe.api_key = STRIPE_SECRET_KEY
_status_cache: dict[str, tuple[float, dict]] = {}
_price_cache: dict[str, Any] = {}


def enabled() -> bool:
    """Billing is on only when Stripe *and* sign-in are configured.
    Without them (local dev, tests) downloads are free."""
    return bool(STRIPE_SECRET_KEY and PRICES["monthly"] and auth.configured())


def public_url(fallback: str) -> str:
    return (os.environ.get("PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL") or fallback).rstrip("/")


# ---------------------------------------------------------------- customers & status


def customer_id(user: auth.User, create: bool = False) -> str | None:
    for c in stripe.Customer.list(email=user.email, limit=20).auto_paging_iter():
        if (c.metadata or {}).get("supabase_user_id") == user.id:
            return c.id
    if not create:
        return None
    c = stripe.Customer.create(email=user.email, metadata={"supabase_user_id": user.id})
    return c.id


def status(user: auth.User, refresh: bool = False) -> dict:
    now = time.time()
    hit = _status_cache.get(user.id)
    if hit and hit[0] > now and not refresh:
        return hit[1]
    info = {"pro": False, "interval": None, "renews_at": None, "cancel_at_period_end": False}
    cid = customer_id(user)
    if cid:
        for sub in stripe.Subscription.list(customer=cid, status="all", limit=20).auto_paging_iter():
            if sub.status not in ACTIVE:
                continue
            item = sub["items"]["data"][0] if sub["items"]["data"] else None
            price = item["price"] if item else None
            end = sub.get("current_period_end") or (item.get("current_period_end") if item else None)
            info = {
                "pro": True,
                "interval": (price.get("recurring") or {}).get("interval") if price else None,
                "renews_at": end,
                "cancel_at_period_end": bool(sub.get("cancel_at_period_end")),
            }
            break
    _status_cache[user.id] = (now + CACHE_SECONDS, info)
    return info


# ---------------------------------------------------------------- hosted pages


def checkout_url(user: auth.User, interval: str, base_url: str) -> str:
    price = PRICES.get(interval)
    if not price:
        raise ValueError(f"No Stripe price configured for '{interval}'.")
    session = stripe.checkout.Session.create(
        mode="subscription",
        customer=customer_id(user, create=True),
        client_reference_id=user.id,
        line_items=[{"price": price, "quantity": 1}],
        allow_promotion_codes=True,
        subscription_data={"metadata": {"supabase_user_id": user.id}},
        success_url=f"{base_url}/?checkout=success",
        cancel_url=f"{base_url}/?checkout=cancel",
    )
    return session.url


def portal_url(user: auth.User, base_url: str) -> str:
    cid = customer_id(user)
    if not cid:
        raise ValueError("No billing account yet. Subscribe first.")
    return stripe.billing_portal.Session.create(customer=cid, return_url=f"{base_url}/").url


def prices() -> dict:
    """Display info for the pricing dialog (amounts come from Stripe, cached)."""
    out = {}
    for key, pid in PRICES.items():
        if not pid:
            continue
        if pid not in _price_cache:
            p = stripe.Price.retrieve(pid)
            _price_cache[pid] = {"amount": p.unit_amount, "currency": p.currency,
                                 "interval": (p.recurring or {}).get("interval")}
        out[key] = _price_cache[pid]
    return out
