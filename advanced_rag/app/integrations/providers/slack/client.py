"""Slack Web API Client."""
import re
import httpx
from app.integrations.providers.slack.formatting import to_slack_mrkdwn, chunk_message
SLACK_API = "https://slack.com/api"

# Slack channel IDs look like C0BDT397CCC / G… / D… (uppercase). Anything else
# (e.g. "social", "new-channel") is a human channel name that must be resolved.
_CHANNEL_ID_RE = re.compile(r"^[CGD][A-Z0-9]{6,}$")

class SlackClient:
    def __init__(self, access_token):
        self._headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}
        self._channel_cache = None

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

    async def _all_channels(self):
        """Cached list of channels the bot can see (public + private it's in)."""
        if self._channel_cache is None:
            data = await self._get("conversations.list", {"types": "public_channel,private_channel", "limit": 1000})
            self._channel_cache = [{"id": c["id"], "name": c["name"]} for c in data.get("channels", [])]
        return self._channel_cache

    async def _resolve_channel(self, channel):
        """Accept a channel ID or a human name ('social', '#new-channel') and
        return a usable channel ID. chat.postMessage needs an ID — a bare name
        otherwise fails with channel_not_found."""
        ch = (channel or "").strip().lstrip("#")
        if not ch:
            raise Exception("no channel specified")
        if _CHANNEL_ID_RE.match(ch):
            return ch
        for c in await self._all_channels():
            if c["name"].lower() == ch.lower():
                return c["id"]
        raise Exception(f"channel_not_found: no channel named '{channel}'")

    @staticmethod
    def _fmt(text):
        # Convert Markdown → Slack mrkdwn, but NEVER let a formatting error break a send.
        try:
            return to_slack_mrkdwn(text)
        except Exception:
            return text or ""

    async def _post_message(self, channel_id, text, thread_ts=""):
        """chat.postMessage, auto-joining the channel and retrying once if the bot isn't a
        member (Slack returns not_in_channel) — the most common intermittent send failure."""
        body = {"channel": channel_id, "text": text}
        if thread_ts:
            body["thread_ts"] = thread_ts
        try:
            return await self._post("chat.postMessage", body)
        except Exception as e:
            if "not_in_channel" in str(e) or "is_archived" in str(e):
                try:  # best-effort join (needs channels:join scope), then retry once
                    await self._post("conversations.join", {"channel": channel_id})
                    return await self._post("chat.postMessage", body)
                except Exception:
                    pass
            raise

    async def send_message(self, channel, text, thread_ts=""):
        channel_id = await self._resolve_channel(channel)
        # Format (tables survive, bold/links render), then chunk so the FULL message is
        # delivered across several posts instead of being truncated.
        chunks = chunk_message(self._fmt(text)) or [""]
        first = None
        for ch in chunks:
            data = await self._post_message(channel_id, ch, thread_ts)
            if first is None:
                first = data
        first = first or {}
        return {"ts": first.get("ts", ""), "channel": first.get("channel", ""), "parts": len(chunks)}

    async def broadcast_message(self, text):
        """Post the same message to EVERY channel the bot can access."""
        channels = await self._all_channels()
        chunks = chunk_message(self._fmt(text)) or [""]   # format + chunk once for all channels
        results = []
        for c in channels:
            try:
                ts = ""
                for ch in chunks:
                    data = await self._post_message(c["id"], ch)
                    ts = ts or data.get("ts", "")
                results.append({"channel": c["name"], "ok": True, "ts": ts})
            except Exception as e:
                results.append({"channel": c["name"], "ok": False, "error": str(e)})
        sent = sum(1 for r in results if r["ok"])
        return {"total_channels": len(channels), "sent": sent, "failed": len(channels) - sent, "results": results}

    async def add_reaction(self, channel, timestamp, emoji):
        return await self._post("reactions.add", {"channel": channel, "timestamp": timestamp, "name": emoji})

    async def upload_file_bytes(self, channel, content_bytes, filename, title=""):
        """Upload raw bytes to a channel using Slack's CURRENT upload flow.

        The legacy files.upload API was deprecated/removed (returns
        method_deprecated), so we use the 3-step external upload:
          1) files.getUploadURLExternal  → {upload_url, file_id}
          2) POST the bytes to upload_url
          3) files.completeUploadExternal → shares the file into the channel
        """
        channel_id = await self._resolve_channel(channel)
        length = len(content_bytes)
        auth = {"Authorization": self._headers["Authorization"]}
        async with httpx.AsyncClient(timeout=120.0) as c:
            # 1) reserve an upload URL
            r1 = await c.post(
                f"{SLACK_API}/files.getUploadURLExternal",
                headers=auth,
                data={"filename": filename, "length": str(length)},
            )
            r1.raise_for_status()
            d1 = r1.json()
            if not d1.get("ok"):
                raise Exception(f"Slack: {d1.get('error', 'getUploadURLExternal failed')}")
            upload_url, file_id = d1["upload_url"], d1["file_id"]

            # 2) push the bytes to the pre-signed URL (no auth header needed)
            r2 = await c.post(upload_url, files={"file": (filename, content_bytes)})
            r2.raise_for_status()

            # 3) finalize + share into the channel
            r3 = await c.post(
                f"{SLACK_API}/files.completeUploadExternal",
                headers={**auth, "Content-Type": "application/json; charset=utf-8"},
                json={"files": [{"id": file_id, "title": title or filename}],
                      "channel_id": channel_id},
            )
            r3.raise_for_status()
            d3 = r3.json()
            if not d3.get("ok"):
                raise Exception(f"Slack: {d3.get('error', 'completeUploadExternal failed')}")
            return {"ok": True, "file_id": file_id, "channel": channel_id, "filename": filename}

    async def upload_file(self, channels, content, filename, title=""):
        # Back-compat shim: text content → bytes, via the new upload flow.
        data = content.encode("utf-8") if isinstance(content, str) else content
        return await self.upload_file_bytes(channels, data, filename, title)

    async def update_message(self, channel, ts, text):
        return await self._post("chat.update", {"channel": channel, "ts": ts, "text": text})

    async def delete_message(self, channel, ts):
        return await self._post("chat.delete", {"channel": channel, "ts": ts})
