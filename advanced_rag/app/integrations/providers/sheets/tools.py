"""Google Sheets MCP Tools."""
from app.integrations.providers.base import MCPProvider, MCPToolResult, ActionSafety
from app.integrations.providers.sheets.client import SheetsClient

class SheetsReadTool(MCPProvider):
    @property
    def provider_name(self): return "sheets"
    @property
    def required_scopes(self): return ["https://www.googleapis.com/auth/spreadsheets.readonly"]
    def get_action_safety(self, action): return ActionSafety.READ_ONLY
    def list_actions(self):
        return [
            {"action": "get_spreadsheet", "description": "Get spreadsheet info", "safety": "read_only", "params": {"spreadsheet_id": "str"}},
            {"action": "read_range", "description": "Read data from range", "safety": "read_only", "params": {"spreadsheet_id": "str", "range": "str"}},
            {"action": "search_values", "description": "Search for values", "safety": "read_only", "params": {"spreadsheet_id": "str", "range": "str", "query": "str"}},
        ]
    async def execute(self, action, params, access_token):
        c = SheetsClient(access_token)
        try:
            if action == "get_spreadsheet": data = await c.get_spreadsheet(params["spreadsheet_id"])
            elif action == "read_range": data = await c.read_range(params["spreadsheet_id"], params["range"])
            elif action == "search_values":
                raw = await c.read_range(params["spreadsheet_id"], params["range"])
                q = params.get("query","").lower()
                rows = [r for r in raw.get("values",[]) if any(q in str(v).lower() for v in r)]
                data = {"matches": rows, "total": len(rows)}
            else: return MCPToolResult(success=False, error=f"Unknown: {action}", provider="sheets", action=action)
            return MCPToolResult(success=True, data=data, provider="sheets", action=action)
        except Exception as e: return MCPToolResult(success=False, error=str(e), provider="sheets", action=action)

class SheetsWriteTool(MCPProvider):
    @property
    def provider_name(self): return "sheets"
    @property
    def required_scopes(self): return ["https://www.googleapis.com/auth/spreadsheets"]
    def get_action_safety(self, action):
        return {"create_spreadsheet": ActionSafety.WRITE_SAFE, "write_range": ActionSafety.WRITE_DESTRUCTIVE, "append_rows": ActionSafety.WRITE_SAFE, "clear_range": ActionSafety.WRITE_DESTRUCTIVE}.get(action, ActionSafety.WRITE_DESTRUCTIVE)
    def list_actions(self):
        return [
            {"action": "create_spreadsheet", "description": "Create spreadsheet", "safety": "write_safe", "params": {"title": "str"}},
            {"action": "write_range", "description": "Write to range", "safety": "write", "params": {"spreadsheet_id": "str", "range": "str", "values": "list"}},
            {"action": "append_rows", "description": "Append rows", "safety": "write_safe", "params": {"spreadsheet_id": "str", "range": "str", "values": "list"}},
            {"action": "clear_range", "description": "Clear range", "safety": "write", "params": {"spreadsheet_id": "str", "range": "str"}},
        ]
    async def execute(self, action, params, access_token):
        c = SheetsClient(access_token)
        try:
            if action == "create_spreadsheet": data = await c.create_spreadsheet(params["title"])
            elif action == "write_range": data = await c.write_range(params["spreadsheet_id"], params["range"], params["values"])
            elif action == "append_rows": data = await c.append_rows(params["spreadsheet_id"], params["range"], params["values"])
            elif action == "clear_range": data = await c.clear_range(params["spreadsheet_id"], params["range"])
            else: return MCPToolResult(success=False, error=f"Unknown: {action}", provider="sheets", action=action)
            return MCPToolResult(success=True, data=data, provider="sheets", action=action)
        except Exception as e: return MCPToolResult(success=False, error=str(e), provider="sheets", action=action)
