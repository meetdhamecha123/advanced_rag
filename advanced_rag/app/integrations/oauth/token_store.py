"""Token Store — Fernet-encrypted OAuth2 token persistence."""
import time, json
from typing import Optional
from cryptography.fernet import Fernet
from loguru import logger
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

class TokenStore:
    def __init__(self, encryption_key: str):
        if not encryption_key:
            raise ValueError("OAuth encryption key is required.")
        self._fernet = Fernet(encryption_key.encode())

    def _encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode()).decode()

    def _decrypt(self, ciphertext: str) -> str:
        return self._fernet.decrypt(ciphertext.encode()).decode()

    async def store_tokens(self, user_id: str, provider: str, access_token: str, refresh_token: str, expires_at: float, scopes: list[str], email: str = "", db: AsyncSession = None) -> None:
        from app.db.models import OAuthToken
        stmt = select(OAuthToken).where(OAuthToken.user_id == user_id, OAuthToken.provider == provider)
        result = await db.execute(stmt)
        existing = result.scalar_one_or_none()
        encrypted_access = self._encrypt(access_token)
        encrypted_refresh = self._encrypt(refresh_token) if refresh_token else ""
        scopes_json = json.dumps(scopes)
        if existing:
            existing.access_token_encrypted = encrypted_access
            existing.refresh_token_encrypted = encrypted_refresh
            existing.expires_at = expires_at
            existing.scopes = scopes_json
            existing.email = email or existing.email
            logger.info(f"🔑 Updated OAuth tokens for {user_id}/{provider}")
        else:
            token = OAuthToken(user_id=user_id, provider=provider, access_token_encrypted=encrypted_access, refresh_token_encrypted=encrypted_refresh, expires_at=expires_at, scopes=scopes_json, email=email)
            db.add(token)
            logger.info(f"🔑 Stored new OAuth tokens for {user_id}/{provider}")
        await db.commit()

    async def get_tokens(self, user_id: str, provider: str, db: AsyncSession) -> Optional[dict]:
        from app.db.models import OAuthToken
        stmt = select(OAuthToken).where(OAuthToken.user_id == user_id, OAuthToken.provider == provider)
        result = await db.execute(stmt)
        token = result.scalar_one_or_none()
        if not token:
            return None
        try:
            return {"access_token": self._decrypt(token.access_token_encrypted), "refresh_token": self._decrypt(token.refresh_token_encrypted) if token.refresh_token_encrypted else "", "expires_at": token.expires_at, "scopes": json.loads(token.scopes) if token.scopes else [], "email": token.email or "", "is_expired": token.expires_at < time.time()}
        except Exception as e:
            logger.error(f"Failed to decrypt tokens for {user_id}/{provider}: {e}")
            return None

    async def get_valid_access_token(self, user_id: str, provider: str, db: AsyncSession) -> Optional[str]:
        tokens = await self.get_tokens(user_id, provider, db)
        if not tokens:
            return None
        if tokens["expires_at"] > time.time() + 300:
            return tokens["access_token"]
        if tokens["refresh_token"]:
            from app.integrations.oauth.token_refresher import TokenRefresher
            refresher = TokenRefresher(self)
            return await refresher.refresh(user_id=user_id, provider=provider, refresh_token=tokens["refresh_token"], db=db)
        logger.warning(f"Token expired and no refresh_token for {user_id}/{provider}")
        return None

    async def get_valid_access_token_any_user(self, provider: str, db: AsyncSession) -> Optional[str]:
        """Single-user convenience: return a valid token for `provider` regardless
        of which user_id it was stored under. Used as a fallback when the exact
        (user_id, provider) lookup misses — avoids 'No OAuth token' failures caused
        by inconsistent identity keys in this single-user system."""
        from app.db.models import OAuthToken
        stmt = (
            select(OAuthToken.user_id)
            .where(OAuthToken.provider == provider)
            .order_by(OAuthToken.created_at.desc())
            .limit(1)
        )
        result = await db.execute(stmt)
        uid = result.scalar_one_or_none()
        if not uid:
            return None
        return await self.get_valid_access_token(uid, provider, db)

    async def get_all_connections(self, user_id: str, db: AsyncSession) -> list[dict]:
        from app.db.models import OAuthToken
        stmt = select(OAuthToken).where(OAuthToken.user_id == user_id)
        result = await db.execute(stmt)
        tokens = result.scalars().all()
        return [{"provider": t.provider, "email": t.email or "", "connected_at": t.created_at.isoformat() if t.created_at else "", "is_expired": t.expires_at < time.time(), "scopes": t.scopes} for t in tokens]

    async def revoke(self, user_id: str, provider: str, db: AsyncSession) -> bool:
        from app.db.models import OAuthToken
        stmt = delete(OAuthToken).where(OAuthToken.user_id == user_id, OAuthToken.provider == provider)
        result = await db.execute(stmt)
        await db.commit()
        deleted = result.rowcount > 0
        if deleted:
            logger.info(f"🗑️ Revoked tokens for {user_id}/{provider}")
        return deleted
