"""Spam checks shared by the public forms: a honeypot field and a minimum time.

The form carries a signed copy of the time it was rendered (`started`). A
submission whose token is missing, forged or younger than MIN_SECONDS is
treated as automated. Real people never see or fill in the honeypot field.
"""
import time

from django.core import signing

HONEYPOT_FIELD = "website"
STARTED_FIELD = "started"
MIN_SECONDS = 3
MAX_AGE = 60 * 60 * 24  # a form left open for a day must be reloaded
SALT = "feedback.form-started"


def started_token(at=None):
    return signing.dumps(at if at is not None else time.time(), salt=SALT)


def seconds_since(token):
    """Seconds since the token was made, or None if it is missing or invalid."""
    try:
        started = float(signing.loads(token or "", salt=SALT, max_age=MAX_AGE))
    except (signing.BadSignature, TypeError, ValueError):
        return None
    return time.time() - started


def spam_problem(data):
    """A short reason if the submission looks automated, otherwise ''."""
    if (data.get(HONEYPOT_FIELD) or "").strip():
        return "honeypot"
    elapsed = seconds_since(data.get(STARTED_FIELD))
    if elapsed is None:
        return "no-token"
    if elapsed < MIN_SECONDS:
        return "too-fast"
    return ""
