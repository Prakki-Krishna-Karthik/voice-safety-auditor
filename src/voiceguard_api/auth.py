from __future__ import annotations

import base64
import hashlib
import hmac
import time
from dataclasses import dataclass


class AuthenticationError(ValueError):
    pass


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    roles: frozenset[str]
    expires_at: int

    def permits(self, role: str) -> bool:
        return role in self.roles or "admin" in self.roles


def issue_token(tenant_id: str, roles: set[str] | frozenset[str], secret: str, ttl_seconds: int = 3600, now: int | None = None) -> str:
    """Issue a compact HMAC token for local integration and service-to-service use.

    A deployment should normally put an OIDC/API-gateway in front of this service.
    The API still verifies a signed, expiring tenant and role claim itself.
    """
    if not secret or len(secret.encode("utf-8")) < 16:
        raise AuthenticationError("authentication secret is too short")
    if not tenant_id or not roles or ttl_seconds <= 0:
        raise AuthenticationError("invalid token claims")
    exp = int(time.time() if now is None else now) + ttl_seconds
    role_text = ",".join(sorted(set(roles)))
    body = f"{tenant_id}|{role_text}|{exp}".encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(body + b"|" + sig).decode("ascii").rstrip("=")


def verify_token(token: str, secret: str, now: int | None = None) -> Principal:
    if not secret or not token:
        raise AuthenticationError("missing credentials")
    try:
        encoded = token.encode("ascii") + b"=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(encoded)
        tenant, role_text, exp_text, signature = raw.split(b"|", 3)
        body = b"|".join((tenant, role_text, exp_text))
        expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            raise AuthenticationError("invalid credentials")
        exp = int(exp_text)
        if exp <= int(time.time() if now is None else now):
            raise AuthenticationError("credentials expired")
        tenant_id = tenant.decode("utf-8")
        roles = frozenset(x for x in role_text.decode("utf-8").split(",") if x)
        if not tenant_id or not roles or len(tenant_id) > 128:
            raise AuthenticationError("invalid credentials")
        allowed = {"producer", "reviewer", "operator", "admin"}
        if not roles <= allowed:
            raise AuthenticationError("invalid role")
        return Principal(tenant_id, roles, exp)
    except (AuthenticationError, ValueError, UnicodeDecodeError, base64.binascii.Error) as exc:
        if isinstance(exc, AuthenticationError):
            raise
        raise AuthenticationError("invalid credentials") from exc
