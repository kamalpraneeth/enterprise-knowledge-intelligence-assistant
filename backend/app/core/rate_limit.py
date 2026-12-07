"""
Proxy-aware rate limiting configuration for EKIA using slowapi.
Reads client IP from X-Forwarded-For when behind reverse proxies (Render / Vercel).
"""
from fastapi import Request
from slowapi import Limiter

from app.core.config import settings


def get_client_ip(request: Request) -> str:
    """Extract real client IP safely behind reverse proxies."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first_ip = forwarded.split(",")[0].strip()
        if first_ip:
            return first_ip
    if request.client and request.client.host:
        return request.client.host
    return "127.0.0.1"


limiter = Limiter(
    key_func=get_client_ip,
    default_limits=[f"{max(60, settings.RATE_LIMIT_PER_MINUTE * 4)}/minute"],
)
