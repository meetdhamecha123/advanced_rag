"""MCP Orchestrator — multi-step workflow engine with confirmation gates."""
import uuid, time
from typing import Optional, Callable
from dataclasses import dataclass, field
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from app.integrations.mcp.action_classifier import ActionClassifier, ClassifiedAction
from app.integrations.mcp.confirmation_gate import get_confirmation_gate, PendingConfirmation
from app.integrations.mcp.execution_store import ExecutionStore
from app.integrations.providers.base import MCPToolResult

@dataclass
class WorkflowStep:
    index: int; provider: str; action: str; params: dict
    status: str = "pending"; result: Optional[MCPToolResult] = None
    classification: Optional[ClassifiedAction] = None; elapsed_ms: float = 0.0; error: Optional[str] = None
    @property
    def step_id(self): return f"step-{self.index}"
    def to_dict(self):
        return {"index": self.index, "provider": self.provider, "action": self.action, "params": self.params, "status": self.status, "safety": self.classification.safety.value if self.classification else "unknown", "needs_confirmation": self.classification.needs_confirmation if self.classification else False, "elapsed_ms": self.elapsed_ms, "result": {"success": self.result.success, "data": self.result.data, "error": self.result.error} if self.result else None, "error": self.error}

class WorkflowResult:
    def __init__(self, execution_id):
        self.execution_id = execution_id; self.steps = []; self.status = "pending"
        self.started_at = time.time(); self.completed_at = None; self.pending_confirmation = None
    @property
    def total_elapsed_ms(self): return ((self.completed_at or time.time()) - self.started_at) * 1000
    @property
    def all_succeeded(self): return all(s.status == "completed" and s.result and s.result.success for s in self.steps)

class MCPOrchestrator:
    def __init__(self):
        self._classifier = ActionClassifier()
        self._gate = get_confirmation_gate()
        self._execution_store = ExecutionStore()

    def _provider_tools(self, provider_name):
        """All tool instances (read + write) for a provider, or [] if unknown."""
        p = provider_name
        if p == "gmail":
            from app.integrations.providers.gmail.tools import GmailReadTool, GmailSendTool
            return [GmailReadTool(), GmailSendTool()]
        if p == "drive":
            from app.integrations.providers.drive.tools import DriveReadTool, DriveWriteTool
            return [DriveReadTool(), DriveWriteTool()]
        if p == "docs":
            from app.integrations.providers.docs.tools import DocsReadTool, DocsWriteTool
            return [DocsReadTool(), DocsWriteTool()]
        if p == "sheets":
            from app.integrations.providers.sheets.tools import SheetsReadTool, SheetsWriteTool
            return [SheetsReadTool(), SheetsWriteTool()]
        if p == "slack":
            from app.integrations.providers.slack.tools import SlackReadTool, SlackWriteTool
            return [SlackReadTool(), SlackWriteTool()]
        if p == "web":
            from app.integrations.providers.web.tools import WebSearchTool
            return [WebSearchTool()]
        return []

    def _get_provider_tool(self, provider_name, action):
        tools = self._provider_tools(provider_name)
        if not tools:
            raise ValueError(f"Unknown provider: {provider_name}")
        for t in tools:
            if action in [a["action"] for a in t.list_actions()]:
                return t
        return tools[-1]  # unknown action → write tool; execute() returns "Unknown action"

    def _provider_actions(self, provider_name) -> dict:
        """{action: {param: type}} across all tools of a provider — the param schema."""
        out: dict = {}
        for t in self._provider_tools(provider_name):
            for a in t.list_actions():
                out[a["action"]] = a.get("params", {}) or {}
        return out

    def _validate_step_def(self, provider, action, params) -> Optional[str]:
        """Validate an action + params against the provider's declared schema BEFORE
        executing. Catches hallucinated providers/actions/params and returns a CLEAR,
        actionable error the agent self-corrects from — instead of a cryptic 500.
        Also coerces obvious numeric strings in place (e.g. max_results '10' → 10)."""
        acts = self._provider_actions(provider)
        if not acts:
            return (f"Unknown provider '{provider}'. Valid providers: "
                    "gmail, drive, docs, sheets, slack, web.")
        if action not in acts:
            return (f"Unknown action '{action}' for provider '{provider}'. "
                    f"Valid actions: {', '.join(sorted(acts))}.")
        schema = acts[action]
        params = params if isinstance(params, dict) else {}
        unknown = [k for k in params if k not in schema]
        if unknown:
            return (f"Unknown parameter(s) {unknown} for {provider}.{action}. This action "
                    f"ONLY accepts: {schema or '(no params)'}. Remove invalid params and use exactly these.")
        for k, typ in schema.items():
            if k in params and isinstance(typ, str) and typ.startswith("int") and isinstance(params[k], str):
                try:
                    if params[k].strip():
                        params[k] = int(float(params[k]))
                except Exception:
                    pass
        return None

    async def execute_workflow(self, steps, user_id, db, prompt="", on_step_complete=None, auto_confirm=False):
        execution_id = str(uuid.uuid4())[:8]
        result = WorkflowResult(execution_id)
        await self._execution_store.create(user_id, prompt, steps, db, execution_id=execution_id)
        # Schema validation up-front: a hallucinated provider/action/param fails here with a
        # CLEAR error the agent can fix, instead of a cryptic tool 500. Coerces params in place.
        for sd in steps:
            verr = self._validate_step_def(sd.get("provider", ""), sd.get("action", ""), sd.get("params") or {})
            if verr:
                step = WorkflowStep(index=0, provider=sd.get("provider", ""),
                                    action=sd.get("action", ""), params=sd.get("params") or {})
                step.status = "failed"; step.error = verr
                result.steps.append(step); result.status = "failed"
                await self._execution_store.fail(execution_id, verr, db)
                return result
        await self._execution_store.update_status(execution_id, "running", db)
        for i, step_def in enumerate(steps):
            step = WorkflowStep(index=i, provider=step_def["provider"], action=step_def["action"], params=step_def.get("params", {}))
            tool = self._get_provider_tool(step.provider, step.action)
            step.classification = self._classifier.classify(step.provider, step.action, tool)
            result.steps.append(step)
        from app.config.settings import get_settings
        from app.config.runtime_config import effective
        from app.integrations.oauth.token_store import TokenStore
        settings = get_settings()
        # Runtime-tunable auto-confirm (Settings toggle) — overrides the .env default.
        auto_confirm_global = effective(settings)["mcp_auto_confirm"]
        encryption_key = settings.oauth_encryption_key or settings.db_encryption_key
        token_store = TokenStore(encryption_key)
        oauth_map = {"gmail": "google", "drive": "google", "docs": "google", "sheets": "google", "slack": "slack"}
        no_auth_providers = {"web"}  # API-key providers — no OAuth token needed
        for step in result.steps:
            if step.provider in no_auth_providers:
                access_token = ""  # tool reads its API key from settings
            else:
                oauth_provider = oauth_map.get(step.provider, step.provider)
                access_token = await token_store.get_valid_access_token(user_id, oauth_provider, db)
                if not access_token:
                    # Single-user fallback: the token may have been stored under a
                    # different identity key (e.g. a Slack team id vs. the Google email).
                    # Find any valid token for this provider rather than failing.
                    access_token = await token_store.get_valid_access_token_any_user(oauth_provider, db)
                if not access_token:
                    step.status = "failed"; step.error = f"No OAuth token for {oauth_provider}"
                    result.status = "failed"; await self._execution_store.fail(execution_id, step.error, db); return result
            if step.classification and step.classification.needs_confirmation and not auto_confirm_global and not auto_confirm:
                step.status = "waiting_confirmation"; result.status = "paused"
                desc = self._build_description(step)
                pending = await self._gate.create_pending(f"{execution_id}-{step.step_id}", step.provider, step.action, step.params, desc, step.classification.safety.value)
                result.pending_confirmation = pending
                await self._execution_store.update_status(execution_id, "paused", db)
                confirmed = await self._gate.wait_for_decision(f"{execution_id}-{step.step_id}", timeout=settings.mcp_confirmation_timeout_seconds)
                await self._execution_store.log_action(execution_id, user_id, step.provider, step.action, confirmed, "confirmed" if confirmed else "rejected", db)
                if not confirmed:
                    step.status = "skipped"; step.error = "User rejected or timeout"; result.status = "completed"; result.pending_confirmation = None
                    await self._execution_store.complete(execution_id, {"status": "partially_completed", "rejected_step": step.index}, db); return result
                result.pending_confirmation = None
                await self._execution_store.update_status(execution_id, "running", db)
            if step.classification and step.classification.safety.value in {"write", "write_destructive", "irreversible"}:
                from app.integrations.mcp.security import check_write_rate_limit
                try:
                    check_write_rate_limit(user_id, step.action, step.classification.safety.value)
                except PermissionError as e:
                    step.status = "failed"; step.error = str(e); result.status = "failed"
                    await self._execution_store.fail(execution_id, str(e), db); return result
            step.status = "running"; start = time.perf_counter()
            try:
                tool = self._get_provider_tool(step.provider, step.action)
                step.result = await tool.execute(action=step.action, params=step.params, access_token=access_token)
                step.elapsed_ms = (time.perf_counter() - start) * 1000; step.status = "completed"
                await self._execution_store.log_action(execution_id, user_id, step.provider, step.action, True, "success" if step.result.success else "error", db)
                if on_step_complete: await on_step_complete(step)
                if not step.result.success:
                    step.status = "failed"; result.status = "failed"
                    await self._execution_store.fail(execution_id, step.result.error or "Step failed", db); return result
            except Exception as e:
                step.elapsed_ms = (time.perf_counter() - start) * 1000; step.status = "failed"; step.error = str(e); result.status = "failed"
                await self._execution_store.fail(execution_id, str(e), db); return result
        result.status = "completed"; result.completed_at = time.time()
        await self._execution_store.complete(execution_id, {"steps_completed": len(result.steps), "all_succeeded": result.all_succeeded}, db)
        return result

    def preview_workflow(self, steps):
        """Classify + describe each step WITHOUT executing (dry-run preview).

        No OAuth lookup, no DB writes, no side effects — used to render exactly
        what would happen before the user commits.
        """
        previews = []
        for i, sd in enumerate(steps):
            provider = sd.get("provider", "")
            action = sd.get("action", "")
            params = sd.get("params", {})
            safety, needs_conf = "unknown", True
            try:
                tool = self._get_provider_tool(provider, action)
                cls = self._classifier.classify(provider, action, tool)
                safety, needs_conf = cls.safety.value, cls.needs_confirmation
            except Exception:
                pass
            step = WorkflowStep(index=i, provider=provider, action=action, params=params)
            previews.append({
                "index": i,
                "provider": provider,
                "action": action,
                "params": params,
                "safety": safety,
                "needs_confirmation": needs_conf,
                "description": self._build_description(step),
            })
        return previews

    def _build_description(self, step):
        if step.action == "send_email": return f"Send email to {step.params.get('to','?')} — Subject: {step.params.get('subject','')}"
        elif step.action == "send_email_with_attachment": return f"Email {step.params.get('drive_file_name') or step.params.get('drive_file_id','?')} to {step.params.get('to','?')} — Subject: {step.params.get('subject','')}"
        elif step.action == "reply_email": return f"Reply to email {step.params.get('message_id','')}"
        elif step.action == "forward_email": return f"Forward email to {step.params.get('to','?')}"
        elif step.action == "delete_file": return f"Delete file: {step.params.get('file_id','?')}"
        elif step.action == "share_file": return f"Share file with {step.params.get('email','?')}"
        elif step.action == "send_message": return f"Post to Slack #{step.params.get('channel','?')}"
        return f"{step.provider}/{step.action} ({len(step.params)} params)"
