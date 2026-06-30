"""Web Search MCP Tools (Tavily-backed). API-key provider — no OAuth token."""
from app.integrations.providers.base import MCPProvider, MCPToolResult, ActionSafety
from app.integrations.providers.web.client import WebClient


class WebSearchTool(MCPProvider):
    @property
    def provider_name(self): return "web"

    @property
    def required_scopes(self): return []

    def get_action_safety(self, action): return ActionSafety.READ_ONLY

    def list_actions(self):
        return [
            {"action": "web_search",
             "description": "Search the LIVE internet for current/external info. "
                            "Returns a quick answer plus ranked results (title, url, snippet). "
                            "Use this whenever the goal needs facts not in the user's documents/tools. "
                            "For deeper research set search_depth='advanced'.",
             "safety": "read_only",
             "params": {"query": "str", "max_results": "int (optional, default 5)",
                        "search_depth": "str: basic|advanced (optional)"}},
            {"action": "fetch_url",
             "description": "Fetch and read the full clean text of ONE specific web page URL "
                            "(e.g. a result returned by web_search).",
             "safety": "read_only",
             "params": {"url": "str"}},
        ]

    async def execute(self, action, params, access_token=""):
        c = WebClient()  # reads TAVILY_API_KEY from settings; access_token unused
        try:
            if action == "web_search":
                data = await c.search(params["query"], int(params.get("max_results", 5) or 5),
                                      search_depth=params.get("search_depth", ""))
            elif action == "fetch_url":
                data = await c.fetch_url(params["url"])
            else:
                return MCPToolResult(success=False, error=f"Unknown: {action}", provider="web", action=action)
            return MCPToolResult(success=True, data=data, provider="web", action=action)
        except Exception as e:
            return MCPToolResult(success=False, error=str(e), provider="web", action=action)
