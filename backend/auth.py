import os
from typing import Optional, Tuple
from fastapi import Header, HTTPException, status
import jwt
from jwt import PyJWKClient

_jwks_clients: dict[str, PyJWKClient] = {}


def _is_dev_bypass_enabled() -> bool:
    return os.getenv("DEV_BYPASS_AUTH", "false").strip().lower() in ("1", "true", "yes", "on")


def _get_jwk_client(jwks_url: str) -> PyJWKClient:
    if jwks_url not in _jwks_clients:
        _jwks_clients[jwks_url] = PyJWKClient(jwks_url, cache_keys=True)
    return _jwks_clients[jwks_url]


def verify_clerk_token(token: str) -> Tuple[str, str]:
    """
    Verifies a Clerk JWT Bearer token using CLERK_JWKS_URL (PyJWT + cryptography)
    and returns (org_id, user_id). Falls back to user_id as org_id for personal
    workspaces when the 'org_id' claim is absent.
    """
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

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token missing 'sub' claim.",
        )

    # B2B org_id claim; fall back to personal workspace (user_id)
    org_id = payload.get("org_id") or payload.get("o", {}).get("id") or user_id
    return str(org_id), str(user_id)


def resolve_tenant(authorization: Optional[str] = None) -> Tuple[str, str]:
    """
    Resolves (org_id, user_id) from an Authorization header or DEV_BYPASS_AUTH fallback.
    """
    dev_org = os.getenv("DEV_DEFAULT_ORG_ID", "org_dev_default")
    dev_user = os.getenv("DEV_DEFAULT_USER_ID", "user_dev_default")

    if not authorization or not authorization.strip():
        if _is_dev_bypass_enabled():
            return dev_org, dev_user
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
        return dev_org, dev_user

    return verify_clerk_token(token)


async def get_current_tenant(
    authorization: Optional[str] = Header(default=None),
) -> Tuple[str, str]:
    """FastAPI dependency returning (org_id, user_id) for the authenticated tenant."""
    return resolve_tenant(authorization)
