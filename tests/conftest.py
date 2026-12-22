import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    """Every test gets an empty database and no Razorpay keys unless it sets them."""
    from gstreader import auth, billing, db
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/test.db")
    for k in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_PLAN_ID", "RAZORPAY_WEBHOOK_SECRET", "SMTP_HOST"):
        monkeypatch.delenv(k, raising=False)
    db.reset_engine()
    auth._attempts.clear()
    billing.set_client(None)
    yield
    db.reset_engine()
