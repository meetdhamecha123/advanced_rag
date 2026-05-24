"""Slack Web API Client."""
import httpx
SLACK_API = "https://slack.com/api"

class SlackClient:
    def __init__(self, access_token):
        self._headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}

    async def _get(self, method, params=None):
        async with httpx.AsyncClient() as c:
            resp = await c.get(f"{SLACK_API}/{method}", headers=self._headers, params=params or {})
            resp.raise_for_status()
            data = resp.json()
            if not data.get("ok"): raise Exception(f"Slack: {data.get('error','unknown')}")
            return data

    async def _post(self, method, json_data=None):
        async with httpx.AsyncClient() as c:
            resp = await c.post(f"{SLACK_API}/{method}", headers=self._headers, json=json_data or {})
            resp.raise_for_status()
            data = resp.json()
            if not data.get("ok"): raise Exception(f"Slack: {data.get('error','unknown')}")
            return data

    async def list_channels(self, limit=100):
        data = await self._get("conversations.list", {"types": "public_channel,private_channel", "limit": limit})
        return [{"id": c["id"], "name": c["name"], "topic": c.get("topic",{}).get("value",""), "num_members": c.get("num_members",0)} for c in data.get("channels",[])]

    async def get_channel_history(self, channel, limit=20):
        data = await self._get("conversations.history", {"channel": channel, "limit": limit})
        return data.get("messages",[])

    async def get_thread_replies(self, channel, thread_ts):
        data = await self._get("conversations.replies", {"channel": channel, "ts": thread_ts})
        return data.get("messages",[])

    async def search_messages(self, query, count=20):
        data = await self._get("search.messages", {"query": query, "count": count})
        return data.get("messages",{}).get("matches",[])

    async def get_user_info(self, user_id):
        data = await self._get("users.info", {"user": user_id})
        u = data.get("user",{})
        return {"id": u["id"], "name": u.get("real_name",""), "email": u.get("profile",{}).get("email","")}

    async def list_users(self, limit=100):
        data = await self._get("users.list", {"limit": limit})
        return [{"id": m["id"], "name": m.get("real_name",""), "email": m.get("profile",{}).get("email","")} for m in data.get("members",[]) if not m.get("is_bot") and not m.get("deleted")]

    async def send_message(self, channel, text, thread_ts=""):
        body = {"channel": channel, "text": text}
        if thread_ts: body["thread_ts"] = thread_ts
        data = await self._post("chat.postMessage", body)
        return {"ts": data.get("ts",""), "channel": data.get("channel","")}

    async def add_reaction(self, channel, timestamp, emoji):
        return await self._post("reactions.add", {"channel": channel, "timestamp": timestamp, "name": emoji})

    async def upload_file(self, channels, content, filename, title=""):
        async with httpx.AsyncClient() as c:
            resp = await c.post(f"{SLACK_API}/files.upload", headers={"Authorization": self._headers["Authorization"]}, data={"channels": channels, "content": content, "filename": filename, "title": title or filename})
            resp.raise_for_status()
            return resp.json()

    async def update_message(self, channel, ts, text):
        return await self._post("chat.update", {"channel": channel, "ts": ts, "text": text})

    async def delete_message(self, channel, ts):
        return await self._post("chat.delete", {"channel": channel, "ts": ts})
