from pathlib import Path
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from fastapi import HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer_scheme = HTTPBearer(auto_error=False)


class JWTAuthenticator:
    def __init__(self, public_key_path: Path, algorithm: str) -> None:
        with public_key_path.open("rb") as key_file:
            self.public_key = serialization.load_pem_public_key(key_file.read())
        self.algorithm = algorithm

    def decode(self, token: str) -> dict[str, Any]:
        return jwt.decode(
            token,
            self.public_key,
            algorithms=[self.algorithm],
            options={"verify_aud": False, "verify_iss": False},
        )


async def require_user(request: Request) -> dict[str, Any]:
    if not request.app.state.settings.auth_required:
        user = {"sub": "local-development"}
        request.state.user = user
        return user

    credentials: HTTPAuthorizationCredentials | None = await bearer_scheme(request)
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="Bearer token required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        user = request.app.state.authenticator.decode(credentials.credentials)
        request.state.user = user
        return user
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=401,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=401,
            detail="Invalid bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc