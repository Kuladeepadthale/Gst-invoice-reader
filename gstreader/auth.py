"""Accounts: passwords hashed with Argon2, random session tokens in an HttpOnly cookie
(only their SHA-256 is stored), simple rate limiting and password reset links."""
import hashlib
import logging
import os
import re
import secrets
import smtplib
import time
from collections import defaultdict
from datetime import timedelta
from email.message import EmailMessage

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException, Request
from sqlalchemy import delete, select

from . import db

COOKIE = "gst_session"
SESSION_DAYS = 14
RESET_MINUTES = 30
EMAIL_RX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_hasher = PasswordHasher()
_DUMMY = _hasher.hash("timing-equaliser")
_attempts = defaultdict(list)
log = logging.getLogger("gstreader.auth")


def _sha(token):
    return hashlib.sha256(token.encode()).hexdigest()


def normalise_email(email):
    email = (email or "").strip().lower()
    if len(email) > 254 or not EMAIL_RX.match(email):
        raise HTTPException(400, "Enter a valid email address")
    return email


def check_password(password):
    if len(password or "") < 10:
        raise HTTPException(400, "Use a password of at least 10 characters")
    if len(password) > 200:
        raise HTTPException(400, "Password is too long")


def rate_limit(key, limit=10, window=900):
    now = time.time()
    hits = [t for t in _attempts[key] if now - t < window]
    if len(hits) >= limit:
        raise HTTPException(429, "Too many attempts. Wait 15 minutes and try again.")
    hits.append(now)
    _attempts[key] = hits


def create_user(name, email, password):
    email = normalise_email(email)
    check_password(password)
    name = (name or "").strip()[:120] or email.split("@")[0]
    with db.session() as s:
        if s.scalar(select(db.User).where(db.User.email == email)):
            raise HTTPException(409, "An account with this email already exists. Log in instead.")
        user = db.User(email=email, name=name, password_hash=_hasher.hash(password))
        s.add(user)
        s.commit()
        return user


def authenticate(email, password, ip="?"):
    email = normalise_email(email)
    rate_limit(f"login:{ip}:{email}")
    with db.session() as s:
        user = s.scalar(select(db.User).where(db.User.email == email))
        try:
            _hasher.verify(user.password_hash if user else _DUMMY, password or "")
        except (VerificationError, InvalidHashError):
            user = None
        if not user:
            raise HTTPException(401, "Email or password is wrong")
        if _hasher.check_needs_rehash(user.password_hash):
            user.password_hash = _hasher.hash(password)
            s.commit()
        return user


def start_session(user_id):
    token = secrets.token_urlsafe(32)
    with db.session() as s:
        s.add(db.LoginSession(token_hash=_sha(token), user_id=user_id,
                              expires_at=db.utcnow() + timedelta(days=SESSION_DAYS)))
        s.commit()
    return token


def end_session(token):
    if token:
        with db.session() as s:
            s.execute(delete(db.LoginSession).where(db.LoginSession.token_hash == _sha(token)))
            s.commit()


def set_cookie(response, request, token):
    secure = os.getenv("SECURE_COOKIES", "auto")
    is_secure = request.url.scheme == "https" if secure == "auto" else secure.lower() == "true"
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax",
                        secure=is_secure, path="/")


def current_user(request: Request, required=True):
    token = request.cookies.get(COOKIE)
    if token:
        with db.session() as s:
            sess = s.get(db.LoginSession, _sha(token))
            if sess and sess.expires_at > db.utcnow():
                return s.get(db.User, sess.user_id)
    if required:
        raise HTTPException(401, "Please log in")
    return None


def send_email(to, subject, body):
    host = os.getenv("SMTP_HOST")
    if not host:                       # development: print instead of sending
        log.warning("Email to %s | %s\n%s", to, subject, body)
        print(f"\n--- Email to {to}: {subject}\n{body}\n---\n", flush=True)
        return
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = os.getenv("MAIL_FROM", os.getenv("SMTP_USER", "")), to, subject
    msg.set_content(body)
    with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=20) as smtp:
        smtp.starttls()
        if os.getenv("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], os.getenv("SMTP_PASSWORD", ""))
        smtp.send_message(msg)


def request_reset(email, base_url, ip="?"):
    """Always looks the same to the caller, so it never reveals which emails have accounts."""
    try:
        email = normalise_email(email)
    except HTTPException:
        return
    rate_limit(f"reset:{ip}", limit=5)
    with db.session() as s:
        user = s.scalar(select(db.User).where(db.User.email == email))
        if not user:
            return
        token = secrets.token_urlsafe(32)
        s.add(db.PasswordReset(token_hash=_sha(token), user_id=user.id,
                               expires_at=db.utcnow() + timedelta(minutes=RESET_MINUTES)))
        s.commit()
    send_email(email, "Reset your GST Invoice Reader password",
               f"Use this link within {RESET_MINUTES} minutes to choose a new password:\n\n"
               f"{base_url}/reset?token={token}\n\nIf you did not ask for this, ignore this email.")


def reset_password(token, password):
    check_password(password)
    with db.session() as s:
        row = s.get(db.PasswordReset, _sha(token or ""))
        if not row or row.used or row.expires_at < db.utcnow():
            raise HTTPException(400, "This reset link is invalid or has expired. Ask for a new one.")
        row.used = True
        user = s.get(db.User, row.user_id)
        user.password_hash = _hasher.hash(password)
        s.execute(delete(db.LoginSession).where(db.LoginSession.user_id == user.id))   # log out everywhere
        s.commit()
        return user
