"""
MCP Chat Endpoint — Natural language interface for Gmail, Drive, Docs, Sheets, Slack.

Flow:
  1. User sends natural language message
  2. LLM classifies intent → { provider, action, params }
  3. Execute MCP action via existing tool infrastructure
  4. LLM synthesizes human-readable response from raw data
  5. Return formatted response + metadata

Endpoint:
  POST /mcp/chat → MCPChatResponse
"""

import json
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger

from app.db.database import get_db_session
from app.config.settings import get_settings


router = APIRouter(prefix="/mcp", tags=["mcp-chat"])


# ── Request / Response Models ────────────────────────────────────────────────

class MCPChatMessage(BaseModel):
    role: str       # "user" or "assistant"
    content: str

class MCPChatRequest(BaseModel):
    message: str
    user_id: str = ""
    history: list[MCPChatMessage] = []

class MCPChatResponse(BaseModel):
    reply: str
    provider: str | None = None
    action: str | None = None
    raw_data: dict | list | None = None
    safety: str | None = None
    requires_confirmation: bool = False
    execution_id: str | None = None
    elapsed_ms: float = 0


# ── Action Catalog (built once, cached) ──────────────────────────────────────

_ACTION_CATALOG: str | None = None

def _build_action_catalog() -> str:
    """Build a text catalog of all MCP actions for the LLM system prompt."""
    global _ACTION_CATALOG
    if _ACTION_CATALOG:
        return _ACTION_CATALOG

    from app.api.v1.endpoints.mcp import _get_provider

    lines = []
    for prov_name in ["gmail", "drive", "docs", "sheets", "slack"]:
        try:
            tools = _get_provider(prov_name)
            for tool in tools.values():
                for a in tool.list_actions():
                    param_str = ", ".join(f'{k}: {v}' for k, v in a.get("params", {}).items())
                    lines.append(
                        f'  - {prov_name}.{a["action"]}({param_str}) '
                        f'[{a["safety"]}] — {a["description"]}'
                    )
        except Exception:
            pass

    _ACTION_CATALOG = "\n".join(lines)
    return _ACTION_CATALOG


# ── Intent Detection Prompt ──────────────────────────────────────────────────

INTENT_SYSTEM_PROMPT = """You are an AI assistant with access to external tools for Gmail, Google Drive, Google Docs, Google Sheets, and Slack.

## Available Tools
{catalog}

## Your Task
Given the user's message, determine which tool to call.

RULES:
1. If the message relates to one of the tools above, return ONLY valid JSON:
   {{"provider": "<provider>", "action": "<action>", "params": {{<params>}}}}
2. If the message is general conversation (greeting, thanks, unrelated), return:
   {{"type": "general", "reply": "<your helpful response>"}}
3. For params, infer values from the message. Use sensible defaults:
   - max_results: 5 (for searches)
   - query: extract the search query from the message
4. ONLY output raw JSON. No markdown, no explanation, no code fences.

## Examples
User: "Show my latest 5 emails"
{{"provider": "gmail", "action": "search_emails", "params": {{"query": "in:inbox", "max_results": 5}}}}

User: "Search Drive for budget report"
{{"provider": "drive", "action": "search_files", "params": {{"query": "budget report", "max_results": 5}}}}

User: "Send a message to #general saying hello team"
{{"provider": "slack", "action": "send_message", "params": {{"channel": "general", "text": "hello team"}}}}

User: "Hello, how are you?"
{{"type": "general", "reply": "Hello! I'm your AI assistant. I can help you with Gmail, Google Drive, Docs, Sheets, and Slack. What would you like to do?"}}
"""

SYNTHESIS_SYSTEM_PROMPT = """You are a helpful AI assistant. The user asked a question and we retrieved data from {provider}.
Summarize the data in a clear, readable format. Use bullet points or tables where appropriate.
Be concise but informative. If there are emails, show subject, from, and a snippet. 
If there are files, show name, type, and modified date. If there's spreadsheet data, format as a table.
If there are Slack messages, show channel, author, and text.
Do NOT say "here is the raw data" — just present the answer naturally."""


# ── Main Chat Endpoint ──────────────────────────────────────────────────────

@router.post("/chat", response_model=MCPChatResponse)
async def mcp_chat(
    request: MCPChatRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Natural language chat interface for MCP integrations.

    Accepts a message like "Show my latest emails" and:
    1. Uses LLM to detect which provider/action to call
    2. Executes the MCP action
    3. Uses LLM to format the result as a human-readable response
    """
    start = time.perf_counter()

    if not request.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    # ── Step 1: LLM Intent Detection ─────────────────────────────────────
    from app.llm.gateway import LLMGateway

    gateway = LLMGateway.get_instance()
    catalog = _build_action_catalog()
    system_prompt = INTENT_SYSTEM_PROMPT.format(catalog=catalog)

    # Build conversation context
    history_text = ""
    if request.history:
        history_text = "\n".join(
            f"{'User' if m.role == 'user' else 'Assistant'}: {m.content}"
            for m in request.history[-6:]  # last 6 messages for context
        )
        history_text = f"\n\nConversation history:\n{history_text}\n\n"

    intent_prompt = f"{history_text}User: {request.message}"

    try:
        intent_response = await gateway.generate(
            prompt=intent_prompt,
            system_instruction=system_prompt,
            temperature=0.1,  # Low temp for reliable JSON
            max_tokens=500,
        )
        intent_text = intent_response.strip()

        # Clean up potential markdown fences
        if intent_text.startswith("```"):
            intent_text = intent_text.split("\n", 1)[-1]
            if intent_text.endswith("```"):
                intent_text = intent_text[:-3]
            intent_text = intent_text.strip()

        intent = json.loads(intent_text)
        logger.info(f"🧠 MCP Chat intent: {intent}")

    except json.JSONDecodeError:
        # LLM returned non-JSON — treat as general conversation
        logger.warning(f"MCP Chat: LLM returned non-JSON intent: {intent_text[:200]}")
        elapsed = (time.perf_counter() - start) * 1000
        return MCPChatResponse(
            reply=intent_text if intent_text else "I'm not sure what you'd like to do. Try asking about your emails, Drive files, spreadsheets, or Slack messages!",
            elapsed_ms=round(elapsed, 1),
        )
    except Exception as e:
        logger.error(f"MCP Chat intent detection failed: {e}")
        elapsed = (time.perf_counter() - start) * 1000
        return MCPChatResponse(
            reply="I had trouble understanding that. Could you rephrase? You can ask me to search emails, find files in Drive, read spreadsheets, or interact with Slack.",
            elapsed_ms=round(elapsed, 1),
        )

    # ── Step 2: Handle general conversation ──────────────────────────────
    if intent.get("type") == "general":
        elapsed = (time.perf_counter() - start) * 1000
        return MCPChatResponse(
            reply=intent.get("reply", "How can I help you?"),
            elapsed_ms=round(elapsed, 1),
        )

    # ── Step 3: Execute MCP Action ───────────────────────────────────────
    provider = intent.get("provider", "")
    action = intent.get("action", "")
    params = intent.get("params", {})

    if not provider or not action:
        elapsed = (time.perf_counter() - start) * 1000
        return MCPChatResponse(
            reply="I detected your intent but couldn't determine the exact action. Could you be more specific?",
            elapsed_ms=round(elapsed, 1),
        )

    # Check safety level before executing — look up from tool metadata
    from app.api.v1.endpoints.mcp import _find_tool_for_action, _get_provider
    safety = "read_only"  # default for unknown
    try:
        tools = _get_provider(provider)
        for tool in tools.values():
            for a in tool.list_actions():
                if a["action"] == action:
                    safety = a.get("safety", "write_destructive")
                    break
    except Exception:
        pass

    # For destructive actions, return a confirmation request
    needs_confirmation = safety in ("write_destructive", "irreversible")
    if needs_confirmation:
        execution_id = str(uuid.uuid4())[:8]

        # Build a human-readable description of what will happen
        action_desc = f"{provider}.{action}"
        param_summary = ", ".join(f"{k}={v}" for k, v in params.items())

        elapsed = (time.perf_counter() - start) * 1000
        return MCPChatResponse(
            reply=f"⚠️ **This action requires your confirmation:**\n\n"
                  f"**Action:** `{action_desc}`\n"
                  f"**Parameters:** {param_summary}\n"
                  f"**Safety Level:** {safety.replace('_', ' ').title()}\n\n"
                  f"Click **Confirm** to proceed or **Cancel** to abort.",
            provider=provider,
            action=action,
            raw_data=params,
            safety=safety,
            requires_confirmation=True,
            execution_id=execution_id,
            elapsed_ms=round(elapsed, 1),
        )

    # Execute the action
    try:
        from app.api.v1.endpoints.mcp import _find_tool_for_action
        from app.integrations.oauth.token_store import TokenStore

        settings = get_settings()
        encryption_key = settings.oauth_encryption_key or settings.db_encryption_key
        if not encryption_key:
            raise HTTPException(status_code=500, detail="Encryption key not configured")

        token_store = TokenStore(encryption_key)

        # Map provider to OAuth provider name
        oauth_map = {"gmail": "google", "drive": "google", "docs": "google", "sheets": "google", "slack": "slack"}
        oauth_provider = oauth_map.get(provider, provider)

        access_token = await token_store.get_valid_access_token(
            user_id=request.user_id,
            provider=oauth_provider,
            db=db,
        )

        if not access_token:
            elapsed = (time.perf_counter() - start) * 1000
            return MCPChatResponse(
                reply=f"❌ You haven't connected your **{oauth_provider.title()}** account yet. "
                      f"Go to the **Integrations** page to connect it first.",
                provider=provider,
                action=action,
                elapsed_ms=round(elapsed, 1),
            )

        tool = _find_tool_for_action(provider, action)
        result = await tool.execute(action=action, params=params, access_token=access_token)

        if not result.success:
            elapsed = (time.perf_counter() - start) * 1000
            return MCPChatResponse(
                reply=f"❌ The action `{provider}.{action}` failed: {result.error}",
                provider=provider,
                action=action,
                safety=safety,
                elapsed_ms=round(elapsed, 1),
            )

        raw_data = result.data
        logger.info(f"✅ MCP Chat executed: {provider}.{action}")

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"MCP Chat execution error: {e}")
        elapsed = (time.perf_counter() - start) * 1000
        return MCPChatResponse(
            reply=f"❌ Failed to execute `{provider}.{action}`: {str(e)}",
            provider=provider,
            action=action,
            elapsed_ms=round(elapsed, 1),
        )

    # ── Step 4: LLM Synthesis — format raw data as readable response ─────
    try:
        # Truncate raw data for LLM context (avoid token overflow)
        data_str = json.dumps(raw_data, indent=2, default=str)
        if len(data_str) > 8000:
            data_str = data_str[:8000] + "\n... (truncated)"

        synthesis_prompt = (
            f"User asked: \"{request.message}\"\n\n"
            f"Action executed: {provider}.{action}\n\n"
            f"Raw data:\n{data_str}\n\n"
            f"Provide a clear, formatted summary for the user."
        )

        synthesis_response = await gateway.generate(
            prompt=synthesis_prompt,
            system_instruction=SYNTHESIS_SYSTEM_PROMPT.format(provider=provider),
            temperature=0.3,
            max_tokens=2000,
        )

        reply = synthesis_response.strip()

    except Exception as e:
        logger.warning(f"MCP Chat synthesis failed, returning raw: {e}")
        reply = f"Here's what I found from {provider}:\n\n```json\n{json.dumps(raw_data, indent=2, default=str)[:3000]}\n```"

    elapsed = (time.perf_counter() - start) * 1000

    return MCPChatResponse(
        reply=reply,
        provider=provider,
        action=action,
        raw_data=raw_data if isinstance(raw_data, (dict, list)) else {"result": str(raw_data)},
        safety=safety,
        elapsed_ms=round(elapsed, 1),
    )


# ── Confirm + Execute (for destructive actions) ─────────────────────────────

class MCPChatConfirmRequest(BaseModel):
    provider: str
    action: str
    params: dict
    user_id: str

@router.post("/chat/confirm", response_model=MCPChatResponse)
async def mcp_chat_confirm(
    request: MCPChatConfirmRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Execute a previously confirmed destructive action.
    Called after user clicks Confirm on the chat confirmation dialog.
    """
    start = time.perf_counter()

    try:
        from app.api.v1.endpoints.mcp import _find_tool_for_action
        from app.integrations.oauth.token_store import TokenStore

        settings = get_settings()
        encryption_key = settings.oauth_encryption_key or settings.db_encryption_key
        token_store = TokenStore(encryption_key)

        oauth_map = {"gmail": "google", "drive": "google", "docs": "google", "sheets": "google", "slack": "slack"}
        oauth_provider = oauth_map.get(request.provider, request.provider)

        access_token = await token_store.get_valid_access_token(
            user_id=request.user_id,
            provider=oauth_provider,
            db=db,
        )

        if not access_token:
            raise HTTPException(status_code=401, detail="No OAuth token found")

        tool = _find_tool_for_action(request.provider, request.action)
        result = await tool.execute(action=request.action, params=request.params, access_token=access_token)

        elapsed = (time.perf_counter() - start) * 1000

        if result.success:
            return MCPChatResponse(
                reply=f"✅ Done! `{request.provider}.{request.action}` completed successfully.",
                provider=request.provider,
                action=request.action,
                raw_data=result.data,
                safety="confirmed",
                elapsed_ms=round(elapsed, 1),
            )
        else:
            return MCPChatResponse(
                reply=f"❌ Action failed: {result.error}",
                provider=request.provider,
                action=request.action,
                safety="failed",
                elapsed_ms=round(elapsed, 1),
            )

    except HTTPException:
        raise
    except Exception as e:
        elapsed = (time.perf_counter() - start) * 1000
        return MCPChatResponse(
            reply=f"❌ Error: {str(e)}",
            provider=request.provider,
            action=request.action,
            elapsed_ms=round(elapsed, 1),
        )
