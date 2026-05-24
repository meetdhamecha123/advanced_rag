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
        return {"send_email": ActionSafety.WRITE_DESTRUCTIVE, "draft_email": ActionSafety.WRITE_SAFE, "reply_email": ActionSafety.WRITE_DESTRUCTIVE, "forward_email": ActionSafety.WRITE_DESTRUCTIVE}.get(action, ActionSafety.WRITE_DESTRUCTIVE)
    def list_actions(self):
        return [
            {"action": "send_email", "description": "Send an email", "safety": "write", "params": {"to": "str", "subject": "str", "body": "str"}},
            {"action": "draft_email", "description": "Create a draft", "safety": "write_safe", "params": {"to": "str", "subject": "str", "body": "str"}},
            {"action": "reply_email", "description": "Reply to email", "safety": "write", "params": {"message_id": "str", "thread_id": "str", "body": "str"}},
            {"action": "forward_email", "description": "Forward email", "safety": "write", "params": {"message_id": "str", "to": "str"}},
        ]
    async def execute(self, action, params, access_token):
        c = GmailClient(access_token)
        try:
            if action == "send_email": data = await c.send_email(params["to"], params["subject"], params["body"], params.get("cc",""), params.get("bcc",""))
            elif action == "draft_email": data = await c.draft_email(params["to"], params["subject"], params["body"])
            elif action == "reply_email": data = await c.reply_email(params["message_id"], params["thread_id"], params["body"])
            elif action == "forward_email": data = await c.forward_email(params["message_id"], params["to"])
            else: return MCPToolResult(success=False, error=f"Unknown: {action}", provider="gmail", action=action)
            return MCPToolResult(success=True, data=data, provider="gmail", action=action)
        except Exception as e: return MCPToolResult(success=False, error=str(e), provider="gmail", action=action)
