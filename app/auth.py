import os

from dotenv import load_dotenv
from fastapi import Header, HTTPException
from jose import JWTError, jwt

load_dotenv()

ALGORITHM = "HS256"
MIN_KEY_BYTES = 32  # HS256 needs a >= 256-bit key; same rule as the other services


def _load_secret() -> str:
    # No default: a missing secret must stop the container at startup, not reject every token at runtime.
    secret = os.getenv("JWT_SECRET")
    if not secret:
        raise RuntimeError("JWT_SECRET environment variable is not set")
    if len(secret.encode("utf-8")) < MIN_KEY_BYTES:
        raise RuntimeError(f"JWT_SECRET must be at least {MIN_KEY_BYTES} bytes for HS256")
    return secret


SECRET_KEY = _load_secret()   # runs once, when the module is imported at startup


def get_current_user_id(authorization: str | None = Header(default=None)) -> int:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid token")

    token = authorization[len("Bearer "):].strip()
    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM],                           # only HS256 accepted
            options={"require_exp": True, "leeway": 30},      # token must expire; 30 s clock skew
        )
        return int(payload["sub"])
    except (JWTError, KeyError, ValueError, TypeError):
        # bad signature / expired / no sub / non-numeric sub -> all 401, never 500
        raise HTTPException(status_code=401, detail="Invalid or expired token")