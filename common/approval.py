"""Human approval tokens for irreversible actions (record_decision).

The UI calls issue() only when a person clicks Approve or Reject; record_decision calls verify().
A token is an HMAC over (user, session, decision, subject, expiry), so it cannot be forged without
the secret, cannot be reused for another user, session, decision or subject, and expires.
Tokens are passed from the UI to the tool directly, never through the model, so no prompt or
poisoned document can produce one (rubric C13 approval gate, lecture Ch 12/13).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time

from common.config import Settings, get_settings

SECRET_FILE = ".approval_secret"


class ApprovalError(Exception):
    pass


def _secret(s: Settings) -> bytes:
    if s.approval_secret:
        return s.approval_secret.encode()
    path = s.data_dir / SECRET_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    try:  # first process to get here creates it; O_EXCL makes the race between containers safe
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    for _ in range(50):  # the other process may still be writing it
        value = path.read_text().strip()
        if value:
            return value.encode()
        time.sleep(0.02)
    raise ApprovalError("approval secret unavailable")


def _subject_hash(subject: str) -> str:
    return hashlib.sha256(subject.encode()).hexdigest()[:16]


def _sign(s: Settings, payload: str) -> str:
    return hmac.new(_secret(s), payload.encode(), hashlib.sha256).hexdigest()


def issue(user_id: str, session_id: str, decision: str, subject: str, *, ttl_s: int | None = None) -> str:
    s = get_settings()
    expires = int(time.time()) + (ttl_s if ttl_s is not None else s.approval_ttl_s)
    payload = f"{user_id}|{session_id}|{decision}|{_subject_hash(subject)}|{expires}"
    return base64.urlsafe_b64encode(payload.encode()).decode() + "." + _sign(s, payload)


def verify(token: str, *, user_id: str, session_id: str, decision: str, subject: str) -> None:
    """Raise ApprovalError unless the token approves exactly this decision and is unexpired."""
    s = get_settings()
    try:
        b64, sig = token.rsplit(".", 1)
        payload = base64.urlsafe_b64decode(b64.encode()).decode()
        t_user, t_session, t_decision, t_subject, t_exp = payload.split("|")
        expires = int(t_exp)
    except (ValueError, UnicodeDecodeError) as e:
        raise ApprovalError("malformed approval token") from e
    if not hmac.compare_digest(sig, _sign(s, payload)):
        raise ApprovalError("invalid approval token")
    if (t_user, t_session, t_decision, t_subject) != (user_id, session_id, decision, _subject_hash(subject)):
        raise ApprovalError("approval token does not match this decision")
    if expires < time.time():
        raise ApprovalError("approval token expired")


def token_sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
