"""Google OAuth2 Flow."""
from typing import Optional
from urllib.parse import urlencode
import httpx
from loguru import logger

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"

class GoogleOAuth:
    def __init__(self, client_id: str, client_secret: str, redirect_uri: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri

    def generate_consent_url(self, scopes: list[str], state: Optional[str] = None, force_prompt: bool = False) -> str:
        params = {"client_id": self.client_id, "redirect_uri": self.redirect_uri, "response_type": "code", "scope": " ".join(scopes), "access_type": "offline", "include_granted_scopes": "true", "prompt": "consent"}
        if state:
            params["state"] = state
        return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"

    async def exchange_code(self, code: str) -> dict:
        async with httpx.AsyncClient() as client:
            resp = await client.post(GOOGLE_TOKEN_URL, data={"client_id": self.client_id, "client_secret": self.client_secret, "code": code, "grant_type": "authorization_code", "redirect_uri": self.redirect_uri}, headers={"Content-Type": "application/x-www-form-urlencoded"})
            resp.raise_for_status()
            data = resp.json()
            logger.info(f"🔑 Google token exchange successful (expires_in={data.get('expires_in', '?')}s)")
            return {"access_token": data["access_token"], "refresh_token": data.get("refresh_token", ""), "expires_in": data.get("expires_in", 3600), "token_type": data.get("token_type", "Bearer"), "scope": data.get("scope", "")}

    async def refresh_access_token(self, refresh_token: str) -> dict:
        async with httpx.AsyncClient() as client:
            resp = await client.post(GOOGLE_TOKEN_URL, data={"client_id": self.client_id, "client_secret": self.client_secret, "refresh_token": refresh_token, "grant_type": "refresh_token"}, headers={"Content-Type": "application/x-www-form-urlencoded"})
            resp.raise_for_status()
            data = resp.json()
            return {"access_token": data["access_token"], "expires_in": data.get("expires_in", 3600), "token_type": data.get("token_type", "Bearer")}

    async def get_user_info(self, access_token: str) -> dict:
        async with httpx.AsyncClient() as client:
            resp = await client.get(GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"})
            resp.raise_for_status()
            data = resp.json()
            return {"email": data.get("email", ""), "name": data.get("name", ""), "picture": data.get("picture", ""), "id": data.get("id", "")}

    async def revoke_token(self, token: str) -> bool:
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.post(GOOGLE_REVOKE_URL, params={"token": token}, headers={"Content-Type": "application/x-www-form-urlencoded"})
                return resp.status_code == 200
        except:
            return False
