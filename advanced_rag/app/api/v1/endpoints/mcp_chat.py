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
        except Exception as e:
            logger.warning(f"⚠️ Failed to load MCP provider '{prov_name}': {e}")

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
5. NEVER invent or hallucinate IDs (message_id, thread_id, file_id, document_id, spreadsheet_id, etc.). If you don't have a real ID, do NOT use actions that require one. Instead, use a search/list action first.
6. For send_email: you MUST generate a real subject and body. If the user says "random", create appropriate content yourself.
7. IMPORTANT — Choosing the right action:
   - "send email" / "email someone" → gmail.send_email (NOT get_email)
   - "read email" / "show email" / "get email" → gmail.get_email (requires real message_id)
   - "search emails" / "find emails" / "latest emails" → gmail.search_emails
   - "reply to email" → gmail.reply_email (requires real message_id + thread_id)
   - "draft email" → gmail.draft_email
   - "list Drive files" / "show my files" → drive.list_files
   - "search Drive" / "find files" → drive.search_files
   - "create folder" → drive.create_folder
   - "read document" / "get doc" → docs.get_document (requires real document_id)
   - "create doc" / "new document" → docs.create_document
   - "append text to doc" → docs.append_text (requires real document_id)
   - "read spreadsheet range" / "show cells" → sheets.read_range (requires real spreadsheet_id + range)
   - "get spreadsheet info" → sheets.get_spreadsheet (requires real spreadsheet_id)
   - "create spreadsheet" → sheets.create_spreadsheet
   - "write to spreadsheet" → sheets.write_range (requires real spreadsheet_id)
   - "list channels" → slack.list_channels
   - "show channel messages" → slack.get_channel_history
   - "search Slack" → slack.search_messages

## Examples

### Gmail
User: "Show my latest 5 emails"
{{"provider": "gmail", "action": "search_emails", "params": {{"query": "in:inbox", "max_results": 5}}}}

User: "Read my last sent email"
{{"provider": "gmail", "action": "search_emails", "params": {{"query": "in:sent", "max_results": 1}}}}

User: "Show my last received email"
{{"provider": "gmail", "action": "search_emails", "params": {{"query": "in:inbox", "max_results": 1}}}}

User: "Show unread emails"
{{"provider": "gmail", "action": "search_emails", "params": {{"query": "is:unread", "max_results": 10}}}}

User: "Send an email to john@example.com about the meeting"
{{"provider": "gmail", "action": "send_email", "params": {{"to": "john@example.com", "subject": "About the Meeting", "body": "Hi John,\n\nI wanted to reach out regarding our upcoming meeting. Please let me know your availability.\n\nBest regards"}}}}

User: "Send a random email to test@example.com"
{{"provider": "gmail", "action": "send_email", "params": {{"to": "test@example.com", "subject": "Hello from Advanced RAG", "body": "Hi there!\n\nThis is a test email sent via the Advanced RAG integration system.\n\nBest regards"}}}}

User: "Draft an email to alice@example.com about project update"
{{"provider": "gmail", "action": "draft_email", "params": {{"to": "alice@example.com", "subject": "Project Update", "body": "Hi Alice,\n\nHere is the latest update on the project. Let me know if you have any questions.\n\nBest regards"}}}}

User: "List my Gmail labels"
{{"provider": "gmail", "action": "list_labels", "params": {{}}}}

### Google Drive
User: "Search Drive for budget report"
{{"provider": "drive", "action": "search_files", "params": {{"query": "budget report", "max_results": 5}}}}

User: "List my recent Drive files"
{{"provider": "drive", "action": "list_files", "params": {{"query": "", "max_results": 10}}}}

User: "Find project files in Drive"
{{"provider": "drive", "action": "search_files", "params": {{"query": "project", "max_results": 10}}}}

User: "Create a folder called Q4 Reports"
{{"provider": "drive", "action": "create_folder", "params": {{"name": "Q4 Reports"}}}}

User: "Get info about file 1ABC123"
{{"provider": "drive", "action": "get_file_metadata", "params": {{"file_id": "1ABC123"}}}}

### Google Docs
User: "Read the document with ID 1BxiMVs0XRA5nFMd"
{{"provider": "docs", "action": "get_document", "params": {{"document_id": "1BxiMVs0XRA5nFMd"}}}}

User: "Get the metadata of doc 1BxiMVs0XRA5nFMd"
{{"provider": "docs", "action": "get_document_metadata", "params": {{"document_id": "1BxiMVs0XRA5nFMd"}}}}

User: "Create a new Google Doc called Meeting Notes"
{{"provider": "docs", "action": "create_document", "params": {{"title": "Meeting Notes"}}}}

User: "Append 'Action Items:' to doc 1BxiMVs0XRA5nFMd"
{{"provider": "docs", "action": "append_text", "params": {{"document_id": "1BxiMVs0XRA5nFMd", "text": "Action Items:"}}}}

User: "Replace 'draft' with 'final' in doc 1BxiMVs0XRA5nFMd"
{{"provider": "docs", "action": "replace_text", "params": {{"document_id": "1BxiMVs0XRA5nFMd", "find": "draft", "replace": "final"}}}}

### Google Sheets
User: "Read Sheet1 A1:D10 from spreadsheet 1ABC123"
{{"provider": "sheets", "action": "read_range", "params": {{"spreadsheet_id": "1ABC123", "range": "Sheet1!A1:D10"}}}}

User: "Show spreadsheet info for 1ABC123"
{{"provider": "sheets", "action": "get_spreadsheet", "params": {{"spreadsheet_id": "1ABC123"}}}}

User: "Create a new spreadsheet called Q4 Budget"
{{"provider": "sheets", "action": "create_spreadsheet", "params": {{"title": "Q4 Budget"}}}}

User: "Write Hello to A1 of spreadsheet 1ABC123"
{{"provider": "sheets", "action": "write_range", "params": {{"spreadsheet_id": "1ABC123", "range": "Sheet1!A1", "values": [["Hello"]]}}}}

User: "Append a row with Name, Age, City to Sheet1 of 1ABC123"
{{"provider": "sheets", "action": "append_rows", "params": {{"spreadsheet_id": "1ABC123", "range": "Sheet1!A1", "values": [["Name", "Age", "City"]]}}}}

User: "Clear range A1:D10 in spreadsheet 1ABC123"
{{"provider": "sheets", "action": "clear_range", "params": {{"spreadsheet_id": "1ABC123", "range": "Sheet1!A1:D10"}}}}

User: "Search for 'revenue' in Sheet1 A1:Z100 of spreadsheet 1ABC123"
{{"provider": "sheets", "action": "search_values", "params": {{"spreadsheet_id": "1ABC123", "range": "Sheet1!A1:Z100", "query": "revenue"}}}}

### Slack
User: "List my Slack channels"
{{"provider": "slack", "action": "list_channels", "params": {{"limit": 20}}}}

User: "Show messages from #general"
{{"provider": "slack", "action": "get_channel_history", "params": {{"channel": "general", "limit": 20}}}}

User: "Search Slack for deployment"
{{"provider": "slack", "action": "search_messages", "params": {{"query": "deployment", "count": 10}}}}

User: "Send a message to #general saying hello team"
{{"provider": "slack", "action": "send_message", "params": {{"channel": "general", "text": "hello team"}}}}

User: "List Slack users"
{{"provider": "slack", "action": "list_users", "params": {{"limit": 50}}}}

### General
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

        # Fix literal newlines inside JSON string values.
        # LLMs often produce: {"body": "Hello,\n\nThis is..."} with REAL newlines
        # which json.loads() rejects. Replace unescaped newlines with \\n.
        import re
        # First try direct parse
        try:
            intent = json.loads(intent_text)
        except json.JSONDecodeError:
            # Sanitize: replace actual newlines/tabs inside the JSON with escaped versions
            sanitized = intent_text.replace("\r\n", "\\n").replace("\r", "\\n").replace("\n", "\\n").replace("\t", "\\t")
            intent = json.loads(sanitized)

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

    # ── Step 3a: Parameter Validation ────────────────────────────────────
    # Catch hallucinated IDs and missing required params BEFORE hitting the API.
    REQUIRED_PARAMS: dict[str, list[str]] = {
        # ── Gmail ─────────────────────────────────────────────────────────
        "send_email": ["to", "subject", "body"],
        "draft_email": ["to", "subject", "body"],
        "reply_email": ["message_id", "thread_id", "body"],
        "forward_email": ["message_id", "to"],
        "get_email": ["message_id"],
        "get_thread": ["thread_id"],
        "search_emails": ["query"],
        "list_labels": [],
        # ── Google Drive ─────────────────────────────────────────────────
        "search_files": ["query"],
        "list_files": [],
        "get_file_metadata": ["file_id"],
        "download_file": ["file_id"],
        "create_folder": ["name"],
        "share_file": ["file_id", "email"],
        "delete_file": ["file_id"],
        "copy_file": ["file_id"],
        # ── Google Docs ──────────────────────────────────────────────────
        "get_document": ["document_id"],
        "get_document_metadata": ["document_id"],
        "create_document": ["title"],
        "insert_text": ["document_id", "text"],
        "replace_text": ["document_id", "find", "replace"],
        "append_text": ["document_id", "text"],
        # ── Google Sheets ────────────────────────────────────────────────
        "get_spreadsheet": ["spreadsheet_id"],
        "read_range": ["spreadsheet_id", "range"],
        "search_values": ["spreadsheet_id", "range", "query"],
        "create_spreadsheet": ["title"],
        "write_range": ["spreadsheet_id", "range", "values"],
        "append_rows": ["spreadsheet_id", "range", "values"],
        "clear_range": ["spreadsheet_id", "range"],
        # ── Slack ────────────────────────────────────────────────────────
        "send_message": ["channel", "text"],
        "reply_to_thread": ["channel", "thread_ts", "text"],
        "add_reaction": ["channel", "timestamp", "emoji"],
        "upload_file": ["channels", "content", "filename"],
        "update_message": ["channel", "ts", "text"],
        "delete_message": ["channel", "ts"],
        "list_channels": [],
        "get_channel_history": ["channel"],
        "get_thread_replies": ["channel", "thread_ts"],
        "search_messages": ["query"],
        "get_user_info": ["user_id"],
        "list_users": [],
    }

    # Check for hallucinated IDs — real Gmail/Drive IDs are alphanumeric (base64url),
    # never English words like "last_sent_email_id" or "the message id of the email"
    ID_PARAMS = {"message_id", "thread_id", "file_id", "document_id", "spreadsheet_id"}
    _FAKE_ID_WORDS = {"the", "a", "an", "my", "of", "for", "this", "that", "last", "first",
                      "latest", "recent", "new", "old",  "sent", "received", "email", "mail",
                      "message", "thread", "file", "document", "sheet", "id", "random",
                      "example", "test", "sample", "placeholder", "unknown", "some"}
    import re as _re
    for id_param in ID_PARAMS:
        val = params.get(id_param, "")
        if not val or not isinstance(val, str):
            continue
        val = val.strip()
        # Split on spaces, underscores, hyphens and check for English words
        tokens = set(_re.split(r'[\s_\-]+', val.lower()))
        if tokens & _FAKE_ID_WORDS:
            logger.warning(f"🚫 Hallucinated {id_param}: {val!r}")
            elapsed = (time.perf_counter() - start) * 1000
            return MCPChatResponse(
                reply=f"I need a real {id_param.replace('_', ' ')} to do that. "
                      f"Try searching first (e.g., \"show my latest emails\") and then I can work with the results.",
                provider=provider,
                action=action,
                elapsed_ms=round(elapsed, 1),
            )

    required = REQUIRED_PARAMS.get(action, [])
    missing = [p for p in required if not params.get(p)]
    if missing:
        elapsed = (time.perf_counter() - start) * 1000
        return MCPChatResponse(
            reply=f"I need more information to perform `{provider}.{action}`. "
                  f"Missing: **{', '.join(missing)}**. Could you provide those details?",
            provider=provider,
            action=action,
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

    # For write/destructive actions, return a confirmation request
    needs_confirmation = safety in ("write", "write_destructive", "irreversible")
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
            error_msg = result.error or "Unknown error"

            # Detect 403 Forbidden → API not enabled in Google Cloud Console
            if "403" in error_msg and "Forbidden" in error_msg:
                api_names = {
                    "gmail": "Gmail API",
                    "drive": "Google Drive API",
                    "docs": "Google Docs API",
                    "sheets": "Google Sheets API",
                }
                api_name = api_names.get(provider, f"{provider} API")
                return MCPChatResponse(
                    reply=f"❌ **Access Denied (403 Forbidden)** for `{provider}.{action}`.\n\n"
                          f"The **{api_name}** is not enabled in your Google Cloud Console.\n\n"
                          f"**To fix:**\n"
                          f"1. Go to [Google Cloud Console → APIs & Services → Library](https://console.cloud.google.com/apis/library)\n"
                          f"2. Search for **\"{api_name}\"** and click **Enable**\n"
                          f"3. Also enable: **Gmail API**, **Google Drive API**, **Google Docs API**, **Google Sheets API**\n"
                          f"4. Go to **Integrations** page → **Disconnect** → **Reconnect** your Google account\n",
                    provider=provider,
                    action=action,
                    safety=safety,
                    elapsed_ms=round(elapsed, 1),
                )

            return MCPChatResponse(
                reply=f"❌ The action `{provider}.{action}` failed: {error_msg}",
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
        error_str = str(e)
        logger.error(f"MCP Chat execution error: {e}")
        elapsed = (time.perf_counter() - start) * 1000

        # Detect 403 Forbidden → likely API not enabled in Google Cloud Console
        if "403" in error_str and "Forbidden" in error_str:
            api_names = {
                "gmail": "Gmail API",
                "drive": "Google Drive API",
                "docs": "Google Docs API",
                "sheets": "Google Sheets API",
            }
            api_name = api_names.get(provider, f"{provider} API")
            return MCPChatResponse(
                reply=f"❌ **Access Denied (403 Forbidden)** for `{provider}.{action}`.\n\n"
                      f"This usually means the **{api_name}** is not enabled in your Google Cloud Console.\n\n"
                      f"**To fix:**\n"
                      f"1. Go to [Google Cloud Console → APIs & Services → Library](https://console.cloud.google.com/apis/library)\n"
                      f"2. Search for **\"{api_name}\"** and click **Enable**\n"
                      f"3. Also enable: **Gmail API**, **Google Drive API**, **Google Docs API**, **Google Sheets API**\n"
                      f"4. Go to **Integrations** page → **Disconnect** → **Reconnect** your Google account\n",
                provider=provider,
                action=action,
                elapsed_ms=round(elapsed, 1),
            )

        return MCPChatResponse(
            reply=f"❌ Failed to execute `{provider}.{action}`: {error_str}",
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
