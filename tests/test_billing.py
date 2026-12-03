"""billing.status() against fake Stripe objects (no network)."""

import stripe

from app import auth, billing

USER = auth.User("user-1", "a@example.com")


def _list(items):
    return stripe.ListObject.construct_from(
        {"object": "list", "data": items, "has_more": False, "url": "/v1/x"}, "sk_test")


def _customer(cid, uid):
    return stripe.Customer.construct_from({"id": cid, "object": "customer", "metadata": {"supabase_user_id": uid}}, "sk_test")


def _sub(status, interval="month", end=1900000000, cancel=False):
    return stripe.Subscription.construct_from({
        "id": "sub_1", "object": "subscription", "status": status, "cancel_at_period_end": cancel,
        "current_period_end": end,
        "items": {"object": "list", "data": [{"id": "si_1", "price": {"id": "price_x", "recurring": {"interval": interval}}}]},
    }, "sk_test")


def _patch(monkeypatch, customers, subs):
    billing._status_cache.clear()
    monkeypatch.setattr(stripe.Customer, "list", lambda **kw: _list(customers))
    monkeypatch.setattr(stripe.Subscription, "list", lambda **kw: _list(subs))


def test_active_subscription_is_pro(monkeypatch):
    _patch(monkeypatch, [_customer("cus_1", "user-1")], [_sub("active", "year", cancel=True)])
    s = billing.status(USER)
    assert s == {"pro": True, "interval": "year", "renews_at": 1900000000, "cancel_at_period_end": True}


def test_canceled_subscription_is_not_pro(monkeypatch):
    _patch(monkeypatch, [_customer("cus_1", "user-1")], [_sub("canceled")])
    assert billing.status(USER)["pro"] is False


def test_customer_of_another_user_with_same_email_is_ignored(monkeypatch):
    _patch(monkeypatch, [_customer("cus_2", "someone-else")], [_sub("active")])
    assert billing.status(USER)["pro"] is False


def test_status_is_cached_until_refresh(monkeypatch):
    _patch(monkeypatch, [_customer("cus_1", "user-1")], [])
    assert billing.status(USER)["pro"] is False
    monkeypatch.setattr(stripe.Subscription, "list", lambda **kw: _list([_sub("trialing")]))
    assert billing.status(USER)["pro"] is False          # cached
    assert billing.status(USER, refresh=True)["pro"] is True
