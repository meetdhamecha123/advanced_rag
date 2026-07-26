"""
Integration Endpoints — OAuth connect/callback/status/disconnect.

Handles the OAuth2 lifecycle:
  POST   /connect/{provider}      → Start OAuth flow, get consent URL
  GET    /callback/{provider}     → OAuth callback, exchange code for tokens
  GET    /status                  → List all connected providers
  DELETE /disconnect/{provider}   → Revoke tokens
"""

import time

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger

from app.db.database import get_db_session
from app.config.settings import get_settings


router = APIRouter(prefix="/integrations", tags=["integrations"])


# ── Request/Response Models ──────────────────────────────────────────────────

class ConnectResponse(BaseModel):
    consent_url: str
    provider: str
    message: str


class ConnectionStatus(BaseModel):
    provider: str
    email: str
    connected: bool
    is_expired: bool
    user_id: str = ""   # actual stored key — needed for disconnect


class StatusResponse(BaseModel):
    connections: list[ConnectionStatus]


class DisconnectResponse(BaseModel):
    provider: str
    disconnected: bool


# ── Helpers ──────────────────────────────────────────────────────────────────

def _get_token_store():
    """Lazy-initialize TokenStore with encryption key from settings."""
    settings = get_settings()
    from app.integrations.oauth.token_store import TokenStore
    encryption_key = settings.oauth_encryption_key or settings.db_encryption_key
    if not encryption_key:
        raise HTTPException(
            status_code=500,
            detail="OAUTH_ENCRYPTION_KEY or DB_ENCRYPTION_KEY must be set in .env",
        )
    return TokenStore(encryption_key)


def _get_google_oauth():
    """Lazy-initialize GoogleOAuth with settings."""
    settings = get_settings()
    from app.integrations.oauth.google_oauth import GoogleOAuth
    return GoogleOAuth(
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        redirect_uri=settings.google_redirect_uri,
    )


def _get_slack_oauth():
    """Lazy-initialize SlackOAuth with settings."""
    settings = get_settings()
    from app.integrations.oauth.slack_oauth import SlackOAuth
    return SlackOAuth(
        client_id=settings.slack_client_id,
        client_secret=settings.slack_client_secret,
        redirect_uri=settings.slack_redirect_uri,
    )


# ── Endpoints ────────────────────────────────────────────────────────────────

@router.post("/connect/{provider}", response_model=ConnectResponse)
async def connect_provider(provider: str):
    """
    Start the OAuth flow for a provider.

    Returns a consent URL that the frontend should open in a new tab/popup.
    The user grants access, then Google redirects to /callback/{provider}.
    """
    if provider == "google":
        from app.integrations.oauth.scopes import GoogleScopes

        settings = get_settings()
        if not settings.google_client_id:
            raise HTTPException(
                status_code=500,
                detail="GOOGLE_CLIENT_ID not configured. See setup guide.",
            )

        oauth = _get_google_oauth()
        scopes = GoogleScopes.phase_4_workspace()  # Gmail + Drive + Docs + Sheets
        consent_url = oauth.generate_consent_url(scopes=scopes, state="rag-oauth")

        return ConnectResponse(
            consent_url=consent_url,
            provider=provider,
            message="Redirect user to consent_url to grant access",
        )

    elif provider == "slack":
        settings = get_settings()
        if not settings.slack_client_id:
            raise HTTPException(
                status_code=500,
                detail="SLACK_CLIENT_ID not configured. Create a Slack app at https://api.slack.com/apps",
            )

        slack_oauth = _get_slack_oauth()
        # NOTE: every scope here must be a valid *bot* token scope. `search:read`
        # is a USER-token-only scope — including it makes Slack reject the whole
        # install with "Invalid permissions requested". (The search_messages action
        # consequently needs a user token and won't work with this bot token.)
        scopes = [
            "channels:read", "channels:history", "groups:read", "groups:history",
            "chat:write", "chat:write.public", "users:read", "users:read.email",
            "reactions:write", "files:write", "files:read",
        ]
        consent_url = slack_oauth.generate_consent_url(scopes=scopes, state="rag-slack")

        return ConnectResponse(
            consent_url=consent_url,
            provider=provider,
            message="Redirect user to consent_url to grant Slack access",
        )

    raise HTTPException(status_code=400, detail=f"Unknown provider: {provider}")


@router.get("/callback/{provider}")
async def oauth_callback(
    provider: str,
    code: str = Query(..., description="Authorization code from OAuth provider"),
    state: str = Query(default="", description="State parameter for CSRF protection"),
    db: AsyncSession = Depends(get_db_session),
):
    """
    OAuth callback — exchanges auth code for tokens.

    This endpoint is called by Google/Slack after the user grants access.
    It exchanges the auth code for access + refresh tokens, fetches user info,
    and stores everything encrypted in the database.
    """
    if provider == "google":
        try:
            oauth = _get_google_oauth()
            token_store = _get_token_store()

            # Exchange code for tokens
            tokens = await oauth.exchange_code(code)

            # Fetch user info (email, name)
            user_info = await oauth.get_user_info(tokens["access_token"])
            user_email = user_info.get("email", "unknown")

            # Store encrypted tokens
            # Using email as user_id for now (single-user system)
            # In production, use a proper user_id from your auth system
            expires_at = time.time() + tokens.get("expires_in", 3600)

            await token_store.store_tokens(
                user_id=user_email,
                provider="google",
                access_token=tokens["access_token"],
                refresh_token=tokens.get("refresh_token", ""),
                expires_at=expires_at,
                scopes=tokens.get("scope", "").split(" "),
                email=user_email,
                db=db,
            )

            logger.info(f"✅ Google OAuth connected for {user_email}")

            # Redirect to frontend with success indicator. Use the configured frontend
            # origin (FRONTEND_URL) — NOT cors_origins[0], which pins to :5173 even when
            # the app is served on :4173, sending the browser to a dead port.
            settings = get_settings()
            frontend_url = settings.frontend_url or "http://localhost:5173"
            return RedirectResponse(
                url=f"{frontend_url}/integrations?status=connected&provider=google&email={user_email}"
            )

        except Exception as e:
            logger.error(f"Google OAuth callback failed: {e}")
            raise HTTPException(status_code=400, detail=f"OAuth failed: {str(e)}")

    elif provider == "slack":
        try:
            slack_oauth = _get_slack_oauth()
            token_store = _get_token_store()

            tokens = await slack_oauth.exchange_code(code)

            # Slack bot tokens don't expire — store with far-future expiry
            team_name = tokens.get("team_name", "workspace")
            bot_user_id = tokens.get("bot_user_id", "bot")
            team_id = tokens.get("team_id", "unknown")

            # IMPORTANT: store the Slack token under the SAME user_id the rest of
            # the app uses (the Google-connected email), NOT "slack-{team_id}".
            # The agent/orchestrator looks up tokens by the signed-in user's email
            # (see orchestrator.execute_workflow → get_valid_access_token), so a
            # team-scoped key is orphaned and surfaces as "No OAuth token for slack".
            # This is a single-user system, so the primary identity is the Google
            # account's email.
            from app.db.models import OAuthToken
            from sqlalchemy import select, delete as sa_delete

            primary = await db.execute(
                select(OAuthToken.user_id)
                .where(OAuthToken.provider == "google")
                .order_by(OAuthToken.created_at.desc())
                .limit(1)
            )
            owner_user_id = primary.scalar_one_or_none()
            if not owner_user_id:
                # No Google account connected yet — fall back to a workspace key,
                # but warn: the agent won't find Slack until Google is connected.
                owner_user_id = f"slack-{team_id}"
                logger.warning(
                    f"No Google connection found; storing Slack token under "
                    f"'{owner_user_id}'. Connect Google so the agent can use Slack."
                )

            # Clean up any orphaned team-scoped Slack token from earlier connects
            # so it doesn't linger as a stale duplicate.
            await db.execute(
                sa_delete(OAuthToken).where(
                    OAuthToken.provider == "slack",
                    OAuthToken.user_id.like("slack-%"),
                )
            )
            await db.commit()

            await token_store.store_tokens(
                user_id=owner_user_id,
                provider="slack",
                access_token=tokens["access_token"],
                refresh_token="",  # Slack bot tokens don't have refresh tokens
                expires_at=time.time() + (365 * 24 * 3600),  # 1 year
                scopes=tokens.get("scope", "").split(","),
                email=f"{bot_user_id}@{team_name}.slack",
                db=db,
            )

            logger.info(
                f"✅ Slack OAuth connected for {team_name} "
                f"(stored under user_id='{owner_user_id}')"
            )

            settings = get_settings()
            frontend_url = settings.frontend_url or "http://localhost:5173"
            return RedirectResponse(
                url=f"{frontend_url}/integrations?status=connected&provider=slack&team={team_name}"
            )

        except Exception as e:
            logger.error(f"Slack OAuth callback failed: {e}")
            raise HTTPException(status_code=400, detail=f"Slack OAuth failed: {str(e)}")

    raise HTTPException(status_code=400, detail=f"Unknown provider: {provider}")


@router.get("/status", response_model=StatusResponse)
async def get_connection_status(
    user_id: str = Query(default="", description="User ID (email) to check connections for"),
    db: AsyncSession = Depends(get_db_session),
):
    """
    List all connected integrations for a user.

    If user_id is empty, returns connections for all users (dev mode).
    """
    token_store = _get_token_store()

    if user_id:
        connections = await token_store.get_all_connections(user_id, db)
    else:
        # Dev mode: get all tokens
        from app.db.models import OAuthToken
        from sqlalchemy import select
        result = await db.execute(select(OAuthToken))
        tokens = result.scalars().all()
        connections = [
            {
                "provider": t.provider,
                "email": t.email or t.user_id,
                "connected_at": t.created_at.isoformat() if t.created_at else "",
                "is_expired": t.expires_at < time.time(),
                "user_id": t.user_id,
            }
            for t in tokens
        ]

    return StatusResponse(
        connections=[
            ConnectionStatus(
                provider=c["provider"],
                email=c.get("email", ""),
                connected=True,
                is_expired=c.get("is_expired", False),
                user_id=c.get("user_id", user_id),
            )
            for c in connections
        ]
    )


@router.delete("/disconnect/{provider}", response_model=DisconnectResponse)
async def disconnect_provider(
    provider: str,
    user_id: str = Query(..., description="User ID (email) to disconnect"),
    db: AsyncSession = Depends(get_db_session),
):
    """Revoke OAuth tokens for a provider."""
    token_store = _get_token_store()

    # Try to revoke at the provider first
    tokens = await token_store.get_tokens(user_id, provider, db)
    if tokens and provider == "google":
        oauth = _get_google_oauth()
        await oauth.revoke_token(tokens.get("access_token", ""))

    # Delete from our database
    deleted = await token_store.revoke(user_id, provider, db)

    return DisconnectResponse(provider=provider, disconnected=deleted)


# ── Slack: channel list + send a generated PDF ───────────────────────────────
# Used by the "Send dashboard to Slack (PDF)" flow: the frontend renders the dashboard,
# captures it to a PDF client-side, the user picks a channel + confirms, then POSTs the
# PDF here. We resolve the workspace's Slack token and upload the bytes.

async def _slack_token(db: AsyncSession) -> str:
    """Resolve a valid Slack bot token for the connected workspace, or 401 if not connected."""
    token = await _get_token_store().get_valid_access_token_any_user("slack", db)
    if not token:
        raise HTTPException(
            status_code=401,
            detail="Slack is not connected. Connect Slack under Integrations first.",
        )
    return token


@router.get("/slack/channels")
async def slack_channels(db: AsyncSession = Depends(get_db_session)):
    """List Slack channels for the send-to-Slack channel picker."""
    from app.integrations.providers.slack.client import SlackClient
    token = await _slack_token(db)
    try:
        channels = await SlackClient(token).list_channels(limit=200)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not list Slack channels: {e}")
    return {"channels": [{"id": c["id"], "name": c["name"]} for c in channels]}


@router.post("/slack/send-pdf")
async def slack_send_pdf(
    file: UploadFile = File(..., description="The PDF to upload"),
    channel: str = Form(..., description="Channel name or ID"),
    message: str = Form("", description="Optional message posted with the file"),
    db: AsyncSession = Depends(get_db_session),
):
    """Upload a (client-generated) PDF to a Slack channel. Mandatory-confirmation flow:
    the frontend shows a confirm modal before calling this — the action only runs on POST."""
    from app.integrations.providers.slack.client import SlackClient
    token = await _slack_token(db)

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty file.")
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only .pdf uploads are supported.")

    client = SlackClient(token)
    try:
        if message:
            # Post the caption first so the file lands under a titled message.
            await client.send_message(channel, message)
        result = await client.upload_file_bytes(channel, data, file.filename, title=file.filename)
    except Exception as e:
        logger.error(f"Slack send-pdf failed: {e}")
        raise HTTPException(status_code=502, detail=f"Slack upload failed: {e}")

async def _google_token(db: AsyncSession) -> str:
    """Resolve a valid Google access token for Gmail, or 401 if not connected."""
    token = await _get_token_store().get_valid_access_token_any_user("google", db)
    if not token:
        raise HTTPException(
            status_code=401,
            detail="Google/Gmail is not connected. Connect Google under Integrations first.",
        )
    return token


@router.post("/gmail/send-pdf")
async def gmail_send_pdf(
    file: UploadFile = File(..., description="The PDF to email"),
    to: str = Form(..., description="Recipient email address"),
    subject: str = Form("Dashboard Report", description="Email subject"),
    body: str = Form("", description="Email body text"),
    db: AsyncSession = Depends(get_db_session),
):
    """Send a (client-generated) PDF via Gmail attachment."""
    import base64
    from app.integrations.providers.gmail.client import GmailClient
    token = await _google_token(db)

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty file.")
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only .pdf uploads are supported.")

    client = GmailClient(token)
    try:
        pdf_b64 = base64.b64encode(data).decode("ascii")
        attachments = [{
            "filename": file.filename,
            "mime_type": "application/pdf",
            "content_base64": pdf_b64,
        }]
        result = await client.send_email(
            to=to,
            subject=subject,
            body=body or f"Please find attached the PDF report: {file.filename}",
            attachments=attachments,
        )
    except Exception as e:
        logger.error(f"Gmail send-pdf failed: {e}")
        raise HTTPException(status_code=502, detail=f"Gmail send failed: {e}")

    logger.info(f"📧 Gmail: sent {file.filename} ({len(data)} bytes) to {to}")
    return {"ok": True, "to": to, "filename": file.filename, "bytes": len(data), "result": result}

