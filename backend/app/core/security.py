from functools import lru_cache
from typing import Any, Optional
import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from jwt import PyJWKClient, PyJWKClientConnectionError, PyJWTError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db
from app.models.user import User
from app.services.auth_service import sync_user_and_workspace

ROLE_SUPER_ADMIN = "super_admin"
ROLE_CUSTOMER_ADMIN = "customer_admin"

bearer_scheme = HTTPBearer(auto_error=False)


@lru_cache
def _get_jwk_client(jwks_url: str) -> PyJWKClient:
    """Cache PyJWKClient per JWKS URL."""
    return PyJWKClient(jwks_url, cache_keys=True)


def verify_supabase_token(token: str) -> dict[str, Any]:
    """Verify a Supabase Auth JWT using JWKS (preferred) or legacy HS256 secret."""
    settings = get_settings()
    supabase_url = settings.supabase_url.rstrip("/")
    expected_issuer = f"{supabase_url}/auth/v1" if supabase_url else None

    try:
        header = jwt.get_unverified_header(token)
    except PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        ) from exc

    alg = header.get("alg", "")
    decode_options = {
        "verify_signature": True,
        "verify_exp": True,
        "verify_aud": True,
        "verify_iss": bool(expected_issuer),
    }

    try:
        if alg == "HS256":
            if not settings.supabase_jwt_secret:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="HS256 token verification is not configured.",
                )
            signing_key = settings.supabase_jwt_secret
        else:
            if not supabase_url:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="SUPABASE_URL is not configured for JWKS verification.",
                )
            jwks_url = f"{supabase_url}/auth/v1/.well-known/jwks.json"
            signing_key = _get_jwk_client(jwks_url).get_signing_key_from_jwt(token).key

        payload = jwt.decode(
            token,
            signing_key,
            algorithms=[alg] if alg else ["ES256", "RS256"],
            audience="authenticated",
            issuer=expected_issuer,
            options=decode_options,
        )
    except HTTPException:
        raise
    except PyJWKClientConnectionError as exc:
        # Transient JWKS outage must return 503 (retryable), never 401 (which signs users out).
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication verification service is temporarily unreachable. Please retry.",
        ) from exc
    except PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
        ) from exc

    if not payload.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token subject is missing.",
        )

    return payload


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Authenticate request via Supabase Bearer JWT and return trusted DB User."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
        )

    payload = verify_supabase_token(credentials.credentials)

    try:
        supabase_user_id = uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user subject in token.",
        ) from exc

    email = payload.get("email")
    if not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email claim is missing from authentication token.",
        )

    user_meta = payload.get("user_metadata") or {}
    full_name = user_meta.get("full_name") if isinstance(user_meta, dict) else None

    user = sync_user_and_workspace(
        db=db,
        supabase_user_id=supabase_user_id,
        email=str(email),
        full_name=full_name,
    )

    if not user.is_active or user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is suspended or inactive.",
        )

    if user.role != ROLE_SUPER_ADMIN and user.workspace and user.workspace.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workspace is currently suspended.",
        )

    return user


def require_super_admin(current_user: User = Depends(get_current_user)) -> User:
    """Enforce server-side SUPER_ADMIN role from the database record."""
    if current_user.role != ROLE_SUPER_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Super Admin privileges required.",
        )
    return current_user


def verify_workspace_access(
    workspace_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
) -> uuid.UUID:
    """Ensure the authenticated user belongs to the requested workspace."""
    if current_user.workspace_id != workspace_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this workspace.",
        )
    return workspace_id
