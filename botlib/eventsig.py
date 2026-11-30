"""Onebot event signature verification.

Kept separate from ``bot.py`` so it can be tested without loading config,
starting threads or touching the real state directory.
"""

from __future__ import annotations

import hashlib
import hmac


def verify(raw_body, supplied_header, secret):
    """Validate ``X-Signature: sha1=<hex>`` against the raw request body.

    A missing secret or header is rejected.  There is intentionally no
    unsigned fallback: silently accepting one would defeat the whole check.
    """
    secret = str(secret or "")
    if not secret:
        return False
    supplied = str(supplied_header or "").strip()
    if not supplied.lower().startswith("sha1="):
        return False
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha1).hexdigest()
    return hmac.compare_digest(supplied[5:].strip().lower(), digest)
