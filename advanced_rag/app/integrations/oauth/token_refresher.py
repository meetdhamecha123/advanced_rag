"""Token Refresher."""
import time
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

class TokenRefresher:
    def __init__(self, token_store):
        self._token_store = token_store

    async def refresh(self, user_id: str, provider: str, refresh_token: str, db: AsyncSession) -> str | None:
        try:
            if provider == "google":
                return await self._refresh_google(user_id, refresh_token, db)
            else:
                logger.warning(f"Token refresh not implemented for: {provider}")
                return None
        except Exception as e:
            logger.error(f"Token refresh failed for {user_id}/{provider}: {e}")
            return None

    async def _refresh_google(self, user_id: str, refresh_token: str, db: AsyncSession) -> str | None:
        from app.config.settings import get_settings
        from app.integrations.oauth.google_oauth import GoogleOAuth
        settings = get_settings()
        oauth = GoogleOAuth(client_id=settings.google_client_id, client_secret=settings.google_client_secret, redirect_uri=settings.google_redirect_uri)
        try:
            result = await oauth.refresh_access_token(refresh_token)
            new_access_token = result["access_token"]
            existing = await self._token_store.get_tokens(user_id, "google", db)
            scopes = existing.get("scopes", []) if existing else []
            email = existing.get("email", "") if existing else ""
            await self._token_store.store_tokens(user_id=user_id, provider="google", access_token=new_access_token, refresh_token=refresh_token, expires_at=time.time() + result.get("expires_in", 3600), scopes=scopes, email=email, db=db)
            logger.info(f"🔄 Refreshed Google token for {user_id}")
            return new_access_token
        except Exception as e:
            logger.error(f"Google token refresh failed: {e}")
            return None
