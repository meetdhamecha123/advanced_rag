"""Google Docs MCP Tools."""
from app.integrations.providers.base import MCPProvider, MCPToolResult, ActionSafety
from app.integrations.providers.docs.client import DocsClient

class DocsReadTool(MCPProvider):
    @property
    def provider_name(self): return "docs"
    @property
    def required_scopes(self): return ["https://www.googleapis.com/auth/documents.readonly"]
    def get_action_safety(self, action): return ActionSafety.READ_ONLY
    def list_actions(self):
        return [
            {"action": "get_document", "description": "Get document content", "safety": "read_only", "params": {"document_id": "str"}},
            {"action": "get_document_metadata", "description": "Get document metadata", "safety": "read_only", "params": {"document_id": "str"}},
        ]
    async def execute(self, action, params, access_token):
        c = DocsClient(access_token)
        try:
            if action == "get_document":
                data = await c.get_document(params["document_id"])
            elif action == "get_document_metadata":
                data = await c.get_document_metadata(params["document_id"])
            else:
                return MCPToolResult(success=False, error=f"Unknown: {action}", provider="docs", action=action)
            return MCPToolResult(success=True, data=data, provider="docs", action=action)
        except Exception as e: return MCPToolResult(success=False, error=str(e), provider="docs", action=action)

class DocsWriteTool(MCPProvider):
    @property
    def provider_name(self): return "docs"
    @property
    def required_scopes(self): return ["https://www.googleapis.com/auth/documents"]
    def get_action_safety(self, action):
        return {"create_document": ActionSafety.WRITE_SAFE, "insert_text": ActionSafety.WRITE_DESTRUCTIVE, "replace_text": ActionSafety.WRITE_DESTRUCTIVE, "append_text": ActionSafety.WRITE_SAFE}.get(action, ActionSafety.WRITE_DESTRUCTIVE)
    def list_actions(self):
        return [
            {"action": "create_document", "description": "Create a new Doc", "safety": "write_safe", "params": {"title": "str"}},
            {"action": "insert_text", "description": "Insert text", "safety": "write", "params": {"document_id": "str", "text": "str", "index": "int"}},
            {"action": "replace_text", "description": "Find and replace", "safety": "write", "params": {"document_id": "str", "find": "str", "replace": "str"}},
            {"action": "append_text", "description": "Append text", "safety": "write_safe", "params": {"document_id": "str", "text": "str"}},
        ]
    async def execute(self, action, params, access_token):
        c = DocsClient(access_token)
        try:
            if action == "create_document": data = await c.create_document(params["title"])
            elif action == "insert_text": data = await c.insert_text(params["document_id"], params["text"], params.get("index",1))
            elif action == "replace_text": data = await c.replace_text(params["document_id"], params["find"], params["replace"])
            elif action == "append_text": data = await c.insert_text(params["document_id"], params["text"], 999999)
            else: return MCPToolResult(success=False, error=f"Unknown: {action}", provider="docs", action=action)
            return MCPToolResult(success=True, data=data, provider="docs", action=action)
        except Exception as e: return MCPToolResult(success=False, error=str(e), provider="docs", action=action)
