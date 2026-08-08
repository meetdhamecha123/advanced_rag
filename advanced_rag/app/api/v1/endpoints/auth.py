"""Login endpoints — single-user email + password → short-lived JWT."""

from fastapi import APIRouter, HTTPException, Request
from loguru import logger
from pydantic import BaseModel

from app.config.settings import get_settings
from app.core.login_auth import authenticate, create_access_token

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    # Plain str, not EmailStr: pydantic's email type needs the optional
    # `email-validator` package, which is not installed. The address is only
    # ever compared against the configured one, never parsed or sent.
    email: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int          # seconds
    email: str


@router.post("/login", response_model=LoginResponse)
async def login(request: LoginRequest):
    """Exchange email + password for a JWT.

    Returns the SAME 401 for an unknown email and a wrong password — distinguishing them
    would tell an attacker which half they got right.
    """
    if not authenticate(request.email, request.password):
        logger.warning(f"Failed login attempt for {request.email}")
        raise HTTPException(status_code=401, detail="Invalid email or password")

    token, expires_in = create_access_token(request.email)
    logger.info(f"✅ Login: {request.email}")
    return LoginResponse(access_token=token, expires_in=expires_in, email=request.email)


@router.get("/me")
async def me(request: Request):
    """Who the current token belongs to. The middleware has already validated it, so
    reaching this handler at all means the token is good — the frontend uses it to
    decide between the app and the login screen on load."""
    email = getattr(request.state, "user_email", None)
    settings = get_settings()
    if not (settings.auth_email and settings.auth_password_hash):
        # Auth not configured — the app is open, report that plainly.
        return {"authenticated": True, "email": None, "auth_enabled": False}
    if not email:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {"authenticated": True, "email": email, "auth_enabled": True}


@router.get("/status")
async def status():
    """Is login required at all? Open endpoint — the login page calls it before showing
    a form, so a deployment without credentials doesn't present an unusable login."""
    settings = get_settings()
    return {"auth_enabled": bool(settings.auth_email and settings.auth_password_hash)}
