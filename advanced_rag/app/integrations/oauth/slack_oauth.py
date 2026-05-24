"""Slack OAuth2 Flow."""
from typing import Optional
from urllib.parse import urlencode
import httpx
from loguru import logger

SLACK_AUTH_URL = "https://slack.com/oauth/v2/authorize"
SLACK_TOKEN_URL = "https://slack.com/api/oauth.v2.access"

class SlackOAuth:
    def __init__(self, client_id: str, client_secret: str, redirect_uri: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri

    def generate_consent_url(self, scopes: list[str], state: Optional[str] = None) -> str:
        params = {"client_id": self.client_id, "scope": ",".join(scopes), "redirect_uri": self.redirect_uri}
        if state:
            params["state"] = state
        return f"{SLACK_AUTH_URL}?{urlencode(params)}"

    async def exchange_code(self, code: str) -> dict:
        async with httpx.AsyncClient() as client:
            resp = await client.post(SLACK_TOKEN_URL, data={"client_id": self.client_id, "client_secret": self.client_secret, "code": code, "redirect_uri": self.redirect_uri})
            resp.raise_for_status()
            data = resp.json()
            if not data.get("ok"):
                raise Exception(f"Slack OAuth error: {data.get('error', 'unknown')}")
            return {"access_token": data.get("access_token", ""), "scope": data.get("scope", ""), "bot_user_id": data.get("bot_user_id", ""), "team_id": data.get("team", {}).get("id", ""), "team_name": data.get("team", {}).get("name", "")}

    async def revoke_token(self, token: str) -> bool:
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.post("https://slack.com/api/auth.revoke", headers={"Authorization": f"Bearer {token}"})
                return resp.json().get("ok", False)
        except:
            return False
