from __future__ import annotations

import hashlib
import hmac
from typing import Optional

from fastapi import Header, HTTPException, Request, status

from core.config import get_settings


def verify_internal_token(
    x_internal_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> None:
    """Validate internal service-to-service token for /tools/* and /webhooks/*."""
    expected = get_settings().internal_tool_token
    if not expected:
        return  # Unset only in local dev

    supplied = x_internal_token
    if not supplied and authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:].strip()

    if not supplied or not hmac.compare_digest(supplied, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid internal tool token",
        )


async def verify_apps_script_hmac(request: Request) -> bytes:
    """Verify HMAC-SHA256 signature sent in X-Signature header by Apps Script onEdit.gs."""
    secret = get_settings().apps_script_secret
    raw_body = await request.body()
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="APPS_SCRIPT_SECRET not configured on server",
        )

    sig_header = (request.headers.get("X-Signature") or "").strip()
    if sig_header.startswith("sha256="):
        sig_header = sig_header[7:]

    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    if not sig_header or not hmac.compare_digest(sig_header, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid X-Signature HMAC",
        )
    return raw_body
