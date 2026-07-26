"""Slack MCP Tools."""
from app.integrations.providers.base import MCPProvider, MCPToolResult, ActionSafety
from app.integrations.providers.slack.client import SlackClient

class SlackReadTool(MCPProvider):
    @property
    def provider_name(self): return "slack"
    @property
    def required_scopes(self): return ["channels:read", "channels:history", "users:read"]
    def get_action_safety(self, action): return ActionSafety.READ_ONLY
    def list_actions(self):
        return [
            {"action": "list_channels", "description": "List Slack channels", "safety": "read_only", "params": {"limit": "int"}},
            {"action": "get_channel_history", "description": "Get channel messages", "safety": "read_only", "params": {"channel": "str", "limit": "int"}},
            {"action": "get_thread_replies", "description": "Get thread replies", "safety": "read_only", "params": {"channel": "str", "thread_ts": "str"}},
            {"action": "search_messages", "description": "Search messages", "safety": "read_only", "params": {"query": "str", "count": "int"}},
            {"action": "get_user_info", "description": "Get user info", "safety": "read_only", "params": {"user_id": "str"}},
            {"action": "list_users", "description": "List users", "safety": "read_only", "params": {"limit": "int"}},
        ]
    async def execute(self, action, params, access_token):
        c = SlackClient(access_token)
        try:
            if action == "list_channels": data = await c.list_channels(params.get("limit",100))
            elif action == "get_channel_history": data = await c.get_channel_history(params["channel"], params.get("limit",20))
            elif action == "get_thread_replies": data = await c.get_thread_replies(params["channel"], params["thread_ts"])
            elif action == "search_messages": data = await c.search_messages(params["query"], params.get("count",20))
            elif action == "get_user_info": data = await c.get_user_info(params["user_id"])
            elif action == "list_users": data = await c.list_users(params.get("limit",100))
            else: return MCPToolResult(success=False, error=f"Unknown: {action}", provider="slack", action=action)
            return MCPToolResult(success=True, data=data, provider="slack", action=action)
        except Exception as e: return MCPToolResult(success=False, error=str(e), provider="slack", action=action)

class SlackWriteTool(MCPProvider):
    @property
    def provider_name(self): return "slack"
    @property
    def required_scopes(self): return ["chat:write", "reactions:write", "files:write"]
    def get_action_safety(self, action):
        return {"send_message": ActionSafety.WRITE_DESTRUCTIVE, "broadcast_message": ActionSafety.WRITE_DESTRUCTIVE, "reply_to_thread": ActionSafety.WRITE_DESTRUCTIVE, "add_reaction": ActionSafety.WRITE_SAFE, "upload_file": ActionSafety.WRITE_DESTRUCTIVE, "upload_pdf": ActionSafety.WRITE_DESTRUCTIVE, "send_drive_file": ActionSafety.WRITE_DESTRUCTIVE, "update_message": ActionSafety.WRITE_DESTRUCTIVE, "delete_message": ActionSafety.IRREVERSIBLE}.get(action, ActionSafety.WRITE_DESTRUCTIVE)
    def list_actions(self):
        return [
            {"action": "send_message", "description": "Send a message to ONE channel (by name or ID)", "safety": "write", "params": {"channel": "str", "text": "str"}},
            {"action": "broadcast_message", "description": "Send the same message to ALL channels the bot can access", "safety": "write", "params": {"text": "str"}},
            {"action": "reply_to_thread", "description": "Reply to thread", "safety": "write", "params": {"channel": "str", "thread_ts": "str", "text": "str"}},
            {"action": "add_reaction", "description": "Add emoji reaction", "safety": "write_safe", "params": {"channel": "str", "timestamp": "str", "emoji": "str"}},
            {"action": "upload_file", "description": "Upload TEXT content as a file to a channel", "safety": "write", "params": {"channels": "str", "content": "str", "filename": "str"}},
            {"action": "upload_pdf", "description": "Render Markdown 'content' as a THEMED executive PDF (navy cover, numbered sections, a COLORED CHART auto-drawn from every markdown table, styled tables) and upload it to a channel. For a data/analysis report ALWAYS build 'content' as a rich report, NOT prose-only: (1) '## Executive Summary'; (2) the ACTUAL data as GitHub-flavored markdown tables (| Col | Col |\\n|---|---|\\n| val | val |) — each becomes a colored chart + styled table; (3) brief analysis under each. No markdown tables → plain PDF, no charts.", "safety": "write", "params": {"channel": "str", "content": "str (rich markdown: summary + data tables + analysis)", "filename": "str", "title": "str (optional)"}},
            {"action": "send_drive_file", "description": "Send/upload a Google DRIVE file to a Slack channel (by file name or id). Use this for 'send <drive file> to <channel>'.", "safety": "write", "params": {"channel": "str", "drive_file_name": "str", "drive_file_id": "str (optional)"}},
            {"action": "update_message", "description": "Edit message", "safety": "write", "params": {"channel": "str", "ts": "str", "text": "str"}},
            {"action": "delete_message", "description": "Delete message", "safety": "irreversible", "params": {"channel": "str", "ts": "str"}},
        ]
    async def execute(self, action, params, access_token):
        c = SlackClient(access_token)
        try:
            if action == "send_message": data = await c.send_message(params["channel"], params["text"])
            elif action == "broadcast_message": data = await c.broadcast_message(params["text"])
            elif action == "reply_to_thread": data = await c.send_message(params["channel"], params["text"], params["thread_ts"])
            elif action == "add_reaction": data = await c.add_reaction(params["channel"], params["timestamp"], params["emoji"])
            elif action == "upload_file": data = await c.upload_file(params["channels"], params["content"], params["filename"])
            elif action == "upload_pdf": data = await self._upload_pdf(params, access_token)
            elif action == "send_drive_file": data = await self._send_drive_file(params, access_token)
            elif action == "update_message": data = await c.update_message(params["channel"], params["ts"], params["text"])
            elif action == "delete_message": data = await c.delete_message(params["channel"], params["ts"])
            else: return MCPToolResult(success=False, error=f"Unknown: {action}", provider="slack", action=action)
            return MCPToolResult(success=True, data=data, provider="slack", action=action)
        except Exception as e: return MCPToolResult(success=False, error=str(e), provider="slack", action=action)

    async def _upload_pdf(self, params, access_token):
        """Render Markdown 'content' → PDF bytes and upload to the channel as a real .pdf."""
        import asyncio
        from app.utils.pdf_generator import md_to_pdf
        content = params.get("content") or params.get("text") or ""
        title = params.get("title") or "Report"
        filename = params.get("filename") or "report.pdf"
        if not filename.lower().endswith(".pdf"):
            filename += ".pdf"
        c = SlackClient(access_token)
        raw_channel = (params.get("channel") or params.get("channel_id") or params.get("channels") or "").strip()
        if not raw_channel:
            channels_list = await c.list_channels()
            channel = channels_list[0]["id"] if channels_list else "general"
        else:
            try:
                channel = await c._resolve_channel(raw_channel)
            except Exception:
                channels_list = await c.list_channels()
                channel = channels_list[0]["id"] if channels_list else raw_channel

        # md_to_pdf is CPU-bound → run off the event loop.
        pdf_bytes = await asyncio.to_thread(md_to_pdf, content, title)
        res = await c.upload_file_bytes(channel, pdf_bytes, filename, title)
        return {**res, "bytes": len(pdf_bytes)}

    async def _send_drive_file(self, params, slack_token):
        """Composite: pull a Google Drive file and upload it to a Slack channel.

        The orchestrator only hands this tool the Slack token, so we fetch the
        Google token ourselves (single-user) to download the Drive bytes, then
        upload them to Slack via the current external-upload flow.
        """
        import base64
        from app.config.settings import get_settings
        from app.db.database import AsyncSessionLocal
        from app.integrations.oauth.token_store import TokenStore
        from app.integrations.providers.drive.client import DriveClient

        channel = (params.get("channel") or params.get("channels") or "").strip()
        if not channel:
            raise ValueError("Provide a 'channel' (name or ID) to send the file to.")
        file_id = (params.get("drive_file_id") or "").strip()
        file_name = (params.get("drive_file_name") or params.get("filename") or "").strip()

        settings = get_settings()
        ts = TokenStore(settings.oauth_encryption_key or settings.db_encryption_key)
        async with AsyncSessionLocal() as db:
            google_token = await ts.get_valid_access_token_any_user("google", db)
        if not google_token:
            raise ValueError("No Google account connected — can't fetch the Drive file.")

        drive = DriveClient(google_token)
        if not file_id:
            if not file_name:
                raise ValueError("Provide drive_file_name or drive_file_id.")
            match = await drive.find_file_by_name(file_name)
            if not match:
                raise ValueError(f"No Drive file found matching '{file_name}'.")
            file_id = match["id"]

        downloaded = await drive.download_file_bytes(file_id)
        content_bytes = base64.b64decode(downloaded["content_base64"])
        filename = downloaded.get("filename") or file_name or "file"

        result = await SlackClient(slack_token).upload_file_bytes(
            channel, content_bytes, filename, title=filename
        )
        return {"sent": True, "channel": channel, "filename": filename,
                "size": downloaded.get("size"), "slack": result}
