"""Monthly subscriptions with Razorpay.

Flow: the server creates a subscription for the user's plan, the browser opens Razorpay
Checkout with its id, the server checks the payment signature, and Razorpay webhooks keep
the status up to date every month (charged, pending, halted, cancelled).
"""
import hashlib
import hmac
import json
import os
import time
from datetime import datetime

import httpx
from fastapi import HTTPException
from sqlalchemy import select

from . import db

API = "https://api.razorpay.com/v1"
ACCESS_STATUSES = {"active", "authenticated", "pending"}   # pending: Razorpay is retrying a failed charge
FREE_INVOICES = int(os.getenv("FREE_INVOICES_PER_MONTH", "25"))


def settings():
    return {"key_id": os.getenv("RAZORPAY_KEY_ID", ""), "key_secret": os.getenv("RAZORPAY_KEY_SECRET", ""),
            "plan_id": os.getenv("RAZORPAY_PLAN_ID", ""), "webhook_secret": os.getenv("RAZORPAY_WEBHOOK_SECRET", ""),
            "price_label": os.getenv("PLAN_PRICE_LABEL", "Set PLAN_PRICE_LABEL"),
            "months": int(os.getenv("RAZORPAY_TOTAL_COUNT", "120"))}


def configured():
    s = settings()
    return bool(s["key_id"] and s["key_secret"] and s["plan_id"])


class RazorpayClient:
    """The few Razorpay API calls we need, over HTTPS with Basic auth."""

    def __init__(self, key_id, key_secret):
        self.http = httpx.Client(base_url=API, auth=(key_id, key_secret), timeout=20)

    def _call(self, method, path, **kw):
        r = self.http.request(method, path, **kw)
        if r.status_code >= 400:
            try:
                msg = r.json()["error"]["description"]
            except Exception:
                msg = r.text[:200]
            raise HTTPException(502, f"Razorpay: {msg}")
        return r.json()

    def create_subscription(self, plan_id, total_count, notes):
        return self._call("POST", "/subscriptions", json={"plan_id": plan_id, "total_count": total_count,
                                                           "customer_notify": True, "notes": notes})

    def fetch_subscription(self, sub_id):
        return self._call("GET", f"/subscriptions/{sub_id}")

    def cancel_subscription(self, sub_id, at_cycle_end=True):
        return self._call("POST", f"/subscriptions/{sub_id}/cancel", json={"cancel_at_cycle_end": at_cycle_end})


_client = None


def client():
    global _client
    if _client is None:
        if not configured():
            raise HTTPException(503, "Payments are not set up yet (missing Razorpay keys or plan)")
        s = settings()
        _client = RazorpayClient(s["key_id"], s["key_secret"])
    return _client


def set_client(c):
    """Tests swap in a fake client."""
    global _client
    _client = c


def _hmac(secret, message: bytes):
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def payment_signature_ok(payment_id, stored_sub_id, signature):
    """Checkout success: HMAC-SHA256(payment_id + '|' + subscription_id, key_secret).
    Always use the subscription id we stored, never the one the browser sends."""
    secret = settings()["key_secret"]
    if not (secret and payment_id and stored_sub_id and signature):
        return False
    return hmac.compare_digest(_hmac(secret, f"{payment_id}|{stored_sub_id}".encode()), signature)


def webhook_signature_ok(raw_body: bytes, signature):
    """Webhooks: HMAC-SHA256 of the raw request body with the webhook secret."""
    secret = settings()["webhook_secret"]
    return bool(secret and signature) and hmac.compare_digest(_hmac(secret, raw_body), signature)


def latest_subscription(s, user_id):
    return s.scalars(select(db.Subscription).where(db.Subscription.user_id == user_id)
                     .order_by(db.Subscription.created_at.desc())).first()


def has_access(sub, now=None):
    if not sub:
        return False
    now = now or time.time()
    if sub.status in ACCESS_STATUSES:
        return True
    return sub.status == "cancelled" and bool(sub.current_end) and sub.current_end > now


def _apply(sub, entity, event_time):
    if event_time and event_time < sub.last_event_at:
        return False                                  # an older event arrived late: keep the newer state
    sub.status = entity.get("status", sub.status)
    if entity.get("current_end"):
        sub.current_end = int(entity["current_end"])
    if event_time:
        sub.last_event_at = int(event_time)
    return True


def start_subscription(user):
    s_ = settings()
    with db.session() as s:
        current = latest_subscription(s, user.id)
        if has_access(current) and current.status != "cancelled":
            raise HTTPException(409, "You already have an active plan")
        data = client().create_subscription(s_["plan_id"], s_["months"], {"user_id": str(user.id), "email": user.email})
        s.add(db.Subscription(id=data["id"], user_id=user.id, status=data.get("status", "created")))
        s.commit()
    return {"key_id": s_["key_id"], "subscription_id": data["id"], "name": user.name, "email": user.email}


def confirm_payment(user, payment_id, subscription_id, signature):
    with db.session() as s:
        sub = s.get(db.Subscription, subscription_id or "")
        if not sub or sub.user_id != user.id:
            raise HTTPException(404, "Subscription not found")
        if not payment_signature_ok(payment_id, sub.id, signature):
            raise HTTPException(400, "Payment could not be verified")
        try:                                           # the webhook will confirm too; this makes access instant
            _apply(sub, client().fetch_subscription(sub.id), 0)
        except HTTPException:
            pass
        if sub.status in ("created", ""):
            sub.status = "authenticated"
        s.commit()
        return sub.status


def cancel(user):
    with db.session() as s:
        sub = latest_subscription(s, user.id)
        if not sub or not has_access(sub) or sub.cancel_at_cycle_end:
            raise HTTPException(400, "There is no active plan to cancel")
        client().cancel_subscription(sub.id, at_cycle_end=True)
        sub.cancel_at_cycle_end = True
        s.commit()
        return sub.current_end


def handle_webhook(raw_body: bytes, signature, event_id):
    if not webhook_signature_ok(raw_body, signature):
        raise HTTPException(400, "Bad signature")
    event = json.loads(raw_body)
    with db.session() as s:
        if event_id:
            if s.get(db.WebhookEvent, event_id):
                return "duplicate"
            s.add(db.WebhookEvent(event_id=event_id))
        entity = ((event.get("payload") or {}).get("subscription") or {}).get("entity") or {}
        if not event.get("event", "").startswith("subscription.") or not entity.get("id"):
            s.commit()
            return "ignored"
        sub = s.get(db.Subscription, entity["id"])
        if not sub:
            user_id = (entity.get("notes") or {}).get("user_id")
            if not (user_id and str(user_id).isdigit() and s.get(db.User, int(user_id))):
                s.commit()
                return "unknown subscription"
            sub = db.Subscription(id=entity["id"], user_id=int(user_id), status="created")
            s.add(sub)
        changed = _apply(sub, entity, event.get("created_at", 0))
        s.commit()
        return "updated" if changed else "stale"


def usage(s, user_id, month=None):
    month = month or datetime.now().strftime("%Y-%m")
    row = s.get(db.Usage, (user_id, month))
    return row, month


def charge_usage(user, count):
    """Free plan: FREE_INVOICES a month. Paid plan: no limit. Counts invoices checked."""
    with db.session() as s:
        paid = has_access(latest_subscription(s, user.id))
        row, month = usage(s, user.id)
        used = row.invoices if row else 0
        if not paid and used + count > FREE_INVOICES:
            left = max(FREE_INVOICES - used, 0)
            raise HTTPException(402, f"The free plan checks {FREE_INVOICES} invoices a month and you have {left} left. "
                                     "Subscribe for unlimited checks.")
        if row:
            row.invoices += count
        else:
            s.add(db.Usage(user_id=user.id, month=month, invoices=count))
        s.commit()


def account_summary(user):
    with db.session() as s:
        sub = latest_subscription(s, user.id)
        row, month = usage(s, user.id)
        paid = has_access(sub)
        return {"name": user.name, "email": user.email, "plan": "Paid" if paid else "Free",
                "price_label": settings()["price_label"], "payments_ready": configured(),
                "subscription": None if not sub else {"status": sub.status, "current_end": sub.current_end,
                                                      "cancel_at_cycle_end": sub.cancel_at_cycle_end},
                "usage": {"month": month, "invoices": row.invoices if row else 0,
                          "free_limit": None if paid else FREE_INVOICES}}
