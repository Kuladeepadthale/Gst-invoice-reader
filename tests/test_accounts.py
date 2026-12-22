import hashlib
import hmac
import json
import time

import pytest
from fastapi.testclient import TestClient

from gstreader import api, auth, billing, db

PASSWORD = "correct-horse-1"


@pytest.fixture
def client():
    return TestClient(api.app)


def signup(client, email="asha@example.com"):
    return client.post("/api/signup", json={"name": "Asha", "email": email, "password": PASSWORD})


def test_signup_login_logout(client):
    assert signup(client).status_code == 200
    me = client.get("/api/me").json()
    assert me["logged_in"] and me["plan"] == "Free" and me["usage"]["free_limit"] == 25
    assert signup(client).status_code == 409                                     # same email again
    assert client.post("/api/signup", json={"email": "x@y.co", "password": "short"}).status_code == 400
    assert client.post("/api/signup", json={"email": "not-an-email", "password": PASSWORD}).status_code == 400
    client.post("/api/logout")
    assert client.get("/api/me").json() == {"logged_in": False}
    assert client.post("/api/login", json={"email": "asha@example.com", "password": "wrong-password"}).status_code == 401
    assert client.post("/api/login", json={"email": "ASHA@example.com ", "password": PASSWORD}).status_code == 200


def test_session_cookie_is_safe_and_hashed(client):
    r = signup(client)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    token = r.cookies[auth.COOKIE]
    with db.session() as s:
        stored = s.query(db.LoginSession).one()
        assert stored.token_hash != token and len(stored.token_hash) == 64
        assert s.query(db.User).one().password_hash.startswith("$argon2")


def test_login_rate_limit(client):
    signup(client)
    for _ in range(10):
        client.post("/api/login", json={"email": "asha@example.com", "password": "nope-nope-nope"})
    assert client.post("/api/login", json={"email": "asha@example.com", "password": PASSWORD}).status_code == 429


def test_other_websites_cannot_post(client):
    r = client.post("/api/signup", json={"email": "a@b.co", "password": PASSWORD}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_password_reset(client, monkeypatch):
    sent = []
    monkeypatch.setattr(auth, "send_email", lambda to, subject, body: sent.append(body))
    signup(client)
    assert client.post("/api/forgot", json={"email": "nobody@example.com"}).status_code == 200 and not sent
    client.post("/api/forgot", json={"email": "asha@example.com"})
    token = sent[0].split("token=")[1].split()[0]
    assert client.post("/api/reset", json={"token": "made-up", "password": "brand-new-pass"}).status_code == 400
    assert client.post("/api/reset", json={"token": token, "password": "brand-new-pass"}).status_code == 200
    assert client.post("/api/reset", json={"token": token, "password": "another-pass-1"}).status_code == 400   # used
    fresh = TestClient(api.app)
    assert fresh.post("/api/login", json={"email": "asha@example.com", "password": "brand-new-pass"}).status_code == 200


def test_free_plan_limit(client, monkeypatch):
    monkeypatch.setattr(billing, "FREE_INVOICES", 3)
    signup(client)
    user = auth.current_user(type("R", (), {"cookies": client.cookies})())
    billing.charge_usage(user, 3)
    with pytest.raises(Exception) as e:
        billing.charge_usage(user, 1)
    assert e.value.status_code == 402


# ---------------- Razorpay ----------------
class FakeRazorpay:
    def __init__(self):
        self.cancelled, self.status = [], "active"

    def create_subscription(self, plan_id, total_count, notes):
        self.notes = notes
        return {"id": "sub_TEST0000000001", "status": "created", "plan_id": plan_id}

    def fetch_subscription(self, sub_id):
        return {"id": sub_id, "status": self.status, "current_end": int(time.time()) + 30 * 86400}

    def cancel_subscription(self, sub_id, at_cycle_end=True):
        self.cancelled.append((sub_id, at_cycle_end))
        return {"id": sub_id, "status": "active"}


@pytest.fixture
def paid_env(monkeypatch):
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_key")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "test_secret")
    monkeypatch.setenv("RAZORPAY_PLAN_ID", "plan_TEST000000001")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "hook_secret")
    fake = FakeRazorpay()
    billing.set_client(fake)
    return fake


def sign(secret, msg: bytes):
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


def test_subscribe_verify_and_cancel(client, paid_env):
    assert client.post("/api/billing/subscribe").status_code == 401
    signup(client)
    s = client.post("/api/billing/subscribe").json()
    assert s["subscription_id"] == "sub_TEST0000000001" and s["key_id"] == "rzp_test_key"
    assert paid_env.notes["email"] == "asha@example.com"
    bad = {"razorpay_payment_id": "pay_1", "razorpay_subscription_id": s["subscription_id"], "razorpay_signature": "00"}
    assert client.post("/api/billing/verify", json=bad).status_code == 400
    good = dict(bad, razorpay_signature=sign("test_secret", b"pay_1|sub_TEST0000000001"))
    assert client.post("/api/billing/verify", json=good).json()["status"] == "active"
    me = client.get("/api/me").json()
    assert me["plan"] == "Paid" and me["usage"]["free_limit"] is None
    assert client.post("/api/billing/subscribe").status_code == 409             # no double subscription
    assert client.post("/api/billing/cancel").status_code == 200
    assert paid_env.cancelled == [("sub_TEST0000000001", True)]
    me = client.get("/api/me").json()
    assert me["plan"] == "Paid" and me["subscription"]["cancel_at_cycle_end"]   # paid month continues
    assert client.post("/api/billing/cancel").status_code == 400


def test_someone_elses_subscription_cannot_be_verified(client, paid_env):
    signup(client)
    sub = client.post("/api/billing/subscribe").json()["subscription_id"]
    other = TestClient(api.app)
    signup(other, "ravi@example.com")
    body = {"razorpay_payment_id": "pay_1", "razorpay_subscription_id": sub,
            "razorpay_signature": sign("test_secret", f"pay_1|{sub}".encode())}
    assert other.post("/api/billing/verify", json=body).status_code == 404


def webhook(client, event, entity, created_at, event_id):
    body = json.dumps({"event": event, "created_at": created_at,
                       "payload": {"subscription": {"entity": entity}}}).encode()
    return client.post("/webhooks/razorpay", content=body, headers={
        "x-razorpay-signature": sign("hook_secret", body), "x-razorpay-event-id": event_id,
        "content-type": "application/json", "origin": "https://api.razorpay.com"})


def test_webhooks_update_status_safely(client, paid_env):
    signup(client)
    sid = client.post("/api/billing/subscribe").json()["subscription_id"]
    end = int(time.time()) + 30 * 86400
    ent = {"id": sid, "status": "active", "current_end": end, "notes": {"user_id": "1"}}
    r = client.post("/webhooks/razorpay", content=b'{"event":"x"}', headers={"x-razorpay-signature": "bad"})
    assert r.status_code == 400
    assert webhook(client, "subscription.activated", ent, 100, "evt_1").json()["result"] == "updated"
    assert webhook(client, "subscription.activated", ent, 100, "evt_1").json()["result"] == "duplicate"
    assert client.get("/api/me").json()["plan"] == "Paid"
    assert webhook(client, "subscription.halted", dict(ent, status="halted"), 300, "evt_3").json()["result"] == "updated"
    assert client.get("/api/me").json()["plan"] == "Free"
    # a late, older event must not switch access back on
    assert webhook(client, "subscription.charged", ent, 200, "evt_2").json()["result"] == "stale"
    assert client.get("/api/me").json()["plan"] == "Free"


def test_access_rules():
    now = 1_000_000
    sub = db.Subscription(id="s", user_id=1, status="cancelled", current_end=now + 10)
    assert billing.has_access(sub, now) and not billing.has_access(db.Subscription(id="s", user_id=1, status="halted"), now)
    sub.current_end = now - 10
    assert not billing.has_access(sub, now)
    assert billing.has_access(db.Subscription(id="s", user_id=1, status="pending"), now)


def test_payments_not_configured(client):
    signup(client)
    r = client.post("/api/billing/subscribe")
    assert r.status_code == 503 and "not set up" in r.json()["detail"]
