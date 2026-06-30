"""Gmail MCP Tools."""
from app.integrations.providers.base import MCPProvider, MCPToolResult, ActionSafety
from app.integrations.providers.gmail.client import GmailClient

class GmailReadTool(MCPProvider):
    @property
    def provider_name(self): return "gmail"
    @property
    def required_scopes(self): return ["https://www.googleapis.com/auth/gmail.readonly"]
    def get_action_safety(self, action): return ActionSafety.READ_ONLY
    def list_actions(self):
        return [
            {"action": "search_emails", "description": "Search Gmail inbox", "safety": "read_only", "params": {"query": "str", "max_results": "int"}},
            {"action": "get_email", "description": "Get full email content", "safety": "read_only", "params": {"message_id": "str"}},
            {"action": "get_thread", "description": "Get email thread", "safety": "read_only", "params": {"thread_id": "str"}},
            {"action": "list_labels", "description": "List Gmail labels", "safety": "read_only", "params": {}},
        ]
    async def execute(self, action, params, access_token):
        c = GmailClient(access_token)
        try:
            if action == "search_emails": data = await c.search_emails(params.get("query",""), params.get("max_results",10))
            elif action == "get_email": data = await c.get_email(params["message_id"])
            elif action == "get_thread": data = await c.get_thread(params["thread_id"])
            elif action == "list_labels": data = await c.list_labels()
            else: return MCPToolResult(success=False, error=f"Unknown: {action}", provider="gmail", action=action)
            return MCPToolResult(success=True, data=data, provider="gmail", action=action)
        except Exception as e: return MCPToolResult(success=False, error=str(e), provider="gmail", action=action)

class GmailSendTool(MCPProvider):
    @property
    def provider_name(self): return "gmail"
    @property
    def required_scopes(self): return ["https://www.googleapis.com/auth/gmail.send"]
    def get_action_safety(self, action):
        return {"send_email": ActionSafety.WRITE_DESTRUCTIVE, "draft_email": ActionSafety.WRITE_SAFE, "reply_email": ActionSafety.WRITE_DESTRUCTIVE, "forward_email": ActionSafety.WRITE_DESTRUCTIVE, "send_email_with_attachment": ActionSafety.WRITE_DESTRUCTIVE}.get(action, ActionSafety.WRITE_DESTRUCTIVE)
    def list_actions(self):
        return [
            {"action": "send_email", "description": "Send an email", "safety": "write", "params": {"to": "str", "subject": "str", "body": "str"}},
            {"action": "draft_email", "description": "Create a draft", "safety": "write_safe", "params": {"to": "str", "subject": "str", "body": "str"}},
            {"action": "reply_email", "description": "Reply to email", "safety": "write", "params": {"message_id": "str", "thread_id": "str", "body": "str"}},
            {"action": "forward_email", "description": "Forward email", "safety": "write", "params": {"message_id": "str", "to": "str"}},
            {"action": "send_email_with_attachment", "description": "Send an email with a Google Drive file attached. Resolves the file by name (or id), downloads it, and sends it as an attachment.", "safety": "write", "params": {"to": "str", "subject": "str", "body": "str", "drive_file_name": "str", "drive_file_id": "str"}},
        ]
    async def execute(self, action, params, access_token):
        c = GmailClient(access_token)
        try:
            if action == "send_email": data = await c.send_email(params["to"], params["subject"], params["body"], params.get("cc",""), params.get("bcc",""))
            elif action == "draft_email": data = await c.draft_email(params["to"], params["subject"], params["body"])
            elif action == "reply_email": data = await c.reply_email(params["message_id"], params["thread_id"], params["body"])
            elif action == "forward_email": data = await c.forward_email(params["message_id"], params["to"])
            elif action == "send_email_with_attachment": data = await self._send_with_drive_attachment(params, access_token)
            else: return MCPToolResult(success=False, error=f"Unknown: {action}", provider="gmail", action=action)
            return MCPToolResult(success=True, data=data, provider="gmail", action=action)
        except Exception as e: return MCPToolResult(success=False, error=str(e), provider="gmail", action=action)

    async def _send_with_drive_attachment(self, params, access_token):
        """Composite: resolve a Drive file → download its bytes → email it as an attachment.

        The same Google access token covers both Drive (download) and Gmail (send)
        because the connect flow requests the full workspace scope set.
        """
        from app.integrations.providers.drive.client import DriveClient
        drive = DriveClient(access_token)
        file_id = (params.get("drive_file_id") or "").strip()
        file_name = (params.get("drive_file_name") or "").strip()
        if not file_id:
            if not file_name:
                raise ValueError("Provide drive_file_name or drive_file_id to attach a file.")
            match = await drive.find_file_by_name(file_name)
            if not match:
                raise ValueError(f"No Drive file found matching '{file_name}'.")
            file_id = match["id"]
        attachment = await drive.download_file_bytes(file_id)
        c = GmailClient(access_token)
        result = await c.send_email(
            to=params["to"], subject=params["subject"], body=params["body"],
            cc=params.get("cc", ""), bcc=params.get("bcc", ""),
            attachments=[attachment],
        )
        return {
            "sent": True,
            "to": params["to"],
            "subject": params["subject"],
            "attachment": {"filename": attachment["filename"], "mime_type": attachment["mime_type"], "size": attachment["size"]},
            "message_id": result.get("id", ""),
        }
