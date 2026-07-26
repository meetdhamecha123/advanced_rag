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
            {"action": "send_email", "description": "Send an email. Set attach_pdf=True to attach a THEMED executive PDF (navy cover, numbered sections, a COLORED CHART auto-drawn from every markdown table, styled tables). When attaching, put a rich report in 'content' (NOT prose-only): (1) '## Executive Summary'; (2) the ACTUAL data as GitHub-flavored markdown tables (| Col | Col |\\n|---|---|\\n| val | val |) — each becomes a colored chart + styled table; (3) brief analysis under each. No tables → plain PDF, no charts.", "safety": "write", "params": {"to": "str", "subject": "str", "body": "str", "content": "str (rich markdown: summary + data tables + analysis)", "attach_pdf": "bool"}},
            {"action": "draft_email", "description": "Create a draft", "safety": "write_safe", "params": {"to": "str", "subject": "str", "body": "str"}},
            {"action": "reply_email", "description": "Reply to email", "safety": "write", "params": {"message_id": "str", "thread_id": "str", "body": "str"}},
            {"action": "forward_email", "description": "Forward email", "safety": "write", "params": {"message_id": "str", "to": "str"}},
            {"action": "send_email_with_attachment", "description": "Send an email with a Google Drive file attached. Resolves the file by name (or id), downloads it, and sends it as an attachment.", "safety": "write", "params": {"to": "str", "subject": "str", "body": "str", "drive_file_name": "str", "drive_file_id": "str"}},
        ]
    async def execute(self, action, params, access_token):
        c = GmailClient(access_token)
        try:
            to_addr = (params.get("to") or params.get("recipient") or params.get("email") or "").strip()
            subject = params.get("subject") or params.get("title") or "Report"
            body = params.get("body") or params.get("text") or params.get("content") or ""

            if action == "send_email":
                if not to_addr:
                    raise ValueError("Recipient email address ('to') is required.")
                attachments = []
                if params.get("attach_pdf") or params.get("attach_report") or params.get("pdf_report") or params.get("pdf"):
                    import base64
                    from app.utils.pdf_generator import md_to_pdf
                    pdf_source = (params.get("content") or params.get("report_content") or params.get("full_content") or body).strip()
                    pdf_bytes = md_to_pdf(pdf_source, title=subject)
                    pdf_b64 = base64.b64encode(pdf_bytes).decode("ascii")
                    fname = f"{subject.replace(' ', '_')}.pdf"
                    attachments.append({"filename": fname, "mime_type": "application/pdf", "content_base64": pdf_b64})
                data = await c.send_email(to_addr, subject, body, params.get("cc",""), params.get("bcc",""), attachments=attachments)
            elif action == "draft_email":
                data = await c.draft_email(to_addr, subject, body)
            elif action == "reply_email":
                data = await c.reply_email(params.get("message_id",""), params.get("thread_id",""), body)
            elif action == "forward_email":
                data = await c.forward_email(params.get("message_id",""), to_addr)
            elif action == "send_email_with_attachment":
                data = await self._send_with_drive_attachment(params, access_token)
            else:
                return MCPToolResult(success=False, error=f"Unknown: {action}", provider="gmail", action=action)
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
