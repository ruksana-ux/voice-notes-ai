import os
from dataclasses import dataclass
from typing import Optional, Tuple
from fastapi import Depends, Header, HTTPException, status
import jwt
from jwt import PyJWKClient

_jwks_clients: dict[str, PyJWKClient] = {}


@dataclass(frozen=True)
class TenantContext:
    """Authenticated Clerk tenant: organization, user and organization role."""

    org_id: str
    user_id: str
    org_role: str = "org:member"


def _is_dev_bypass_enabled() -> bool:
    return os.getenv("DEV_BYPASS_AUTH", "false").strip().lower() in ("1", "true", "yes", "on")


def _get_jwk_client(jwks_url: str) -> PyJWKClient:
    if jwks_url not in _jwks_clients:
        _jwks_clients[jwks_url] = PyJWKClient(jwks_url, cache_keys=True)
    return _jwks_clients[jwks_url]


def _decode_clerk_token(token: str) -> dict:
    """Verifies a Clerk JWT using CLERK_JWKS_URL and returns its decoded claims."""
    jwks_url = os.getenv("CLERK_JWKS_URL", "").strip()
    if not jwks_url:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="CLERK_JWKS_URL is not configured.",
        )

    try:
        jwk_client = _get_jwk_client(jwks_url)
        signing_key = jwk_client.get_signing_key_from_jwt(token)
        payload = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            options={"verify_aud": False},
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid authentication token: {exc}",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Could not verify authentication token: {exc}",
        )

    return payload or {}


def _identity_from_claims(payload: dict) -> TenantContext:
    """Builds a TenantContext from verified Clerk claims.

    Supports both the flat Clerk claims (`org_id`, `org_role`) and the nested
    organization object (`o.id`, `o.rol`). Personal workspaces without an
    organization fall back to the user id and act as the workspace owner.
    """
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token missing 'sub' claim.",
        )

    org_claim = payload.get("org_id") or payload.get("o", {}).get("id")
    org_id = org_claim or user_id

    org_role = (
        payload.get("org_role")
        or payload.get("orgRole")
        or payload.get("o", {}).get("rol")
        or payload.get("o", {}).get("role")
    )
    if not org_role:
        # A personal workspace has no Clerk organization: the user owns it.
        org_role = "org:admin" if not org_claim else "org:member"

    return TenantContext(org_id=str(org_id), user_id=str(user_id), org_role=str(org_role))


def verify_clerk_token_context(token: str) -> TenantContext:
    """Verifies a Clerk JWT and returns the full tenant context including role."""
    return _identity_from_claims(_decode_clerk_token(token))


def verify_clerk_token(token: str) -> Tuple[str, str]:
    """
    Verifies a Clerk JWT Bearer token using CLERK_JWKS_URL (PyJWT + cryptography)
    and returns (org_id, user_id). Falls back to user_id as org_id for personal
    workspaces when the 'org_id' claim is absent.
    """
    context = verify_clerk_token_context(token)
    return context.org_id, context.user_id


def resolve_tenant_context(authorization: Optional[str] = None) -> TenantContext:
    """
    Resolves the full tenant context (org_id, user_id, org_role) from an
    Authorization header or DEV_BYPASS_AUTH fallback. The dev bypass user is
    always treated as an organization admin.
    """
    dev_org = os.getenv("DEV_DEFAULT_ORG_ID", "org_dev_default")
    dev_user = os.getenv("DEV_DEFAULT_USER_ID", "user_dev_default")

    if not authorization or not authorization.strip():
        if _is_dev_bypass_enabled():
            return TenantContext(org_id=dev_org, user_id=dev_user, org_role="org:admin")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization Bearer token.",
        )

    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Authorization header format. Expected 'Bearer <token>'.",
        )

    token = parts[1].strip()
    if _is_dev_bypass_enabled() and token in ("dev_bypass_token", "demo-token"):
        return TenantContext(org_id=dev_org, user_id=dev_user, org_role="org:admin")

    return verify_clerk_token_context(token)


def resolve_tenant(authorization: Optional[str] = None) -> Tuple[str, str]:
    """
    Resolves (org_id, user_id) from an Authorization header or DEV_BYPASS_AUTH fallback.
    """
    context = resolve_tenant_context(authorization)
    return context.org_id, context.user_id


async def get_current_tenant(
    authorization: Optional[str] = Header(default=None),
) -> Tuple[str, str]:
    """FastAPI dependency returning (org_id, user_id) for the authenticated tenant."""
    return resolve_tenant(authorization)


async def get_current_org_role(
    authorization: Optional[str] = Header(default=None),
) -> str:
    """FastAPI dependency returning the Clerk organization role claim."""
    return resolve_tenant_context(authorization).org_role


async def get_current_context(
    tenant: Tuple[str, str] = Depends(get_current_tenant),
    org_role: str = Depends(get_current_org_role),
) -> TenantContext:
    """FastAPI dependency combining tenant identity with the organization role."""
    org_id, user_id = tenant
    return TenantContext(org_id=str(org_id), user_id=str(user_id), org_role=str(org_role))


async def require_org_admin(
    context: TenantContext = Depends(get_current_context),
) -> TenantContext:
    """Allows only Clerk `org:admin` (or equivalent owner) roles."""
    if context.org_role not in ("org:admin", "admin", "owner"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization admin privileges required.",
        )
    return context
