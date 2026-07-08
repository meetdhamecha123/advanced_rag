"""Runtime configuration endpoints (Settings UI).

Exposes the small set of user-tunable knobs — LLM reasoning effort + the deep-research
budget — plus read-only engine status (active model, provider priority, Claude
availability). Editable values persist via `app.config.runtime_config` so they take
effect immediately without an `.env` edit + restart.
"""
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from loguru import logger

from app.config.settings import get_settings
from app.config.runtime_config import get_runtime_config, set_runtime_config, effective

router = APIRouter(prefix="/config", tags=["config"])


class RuntimeConfigUpdate(BaseModel):
    """Partial patch — only the fields the user changed are sent (others stay None)."""
    bedrock_reasoning_effort: Optional[str] = None
    deep_research_max_subquestions: Optional[int] = None
    deep_research_max_rounds: Optional[int] = None
    deep_research_fetch_top: Optional[int] = None
    deep_research_max_cited: Optional[int] = None


def _payload() -> dict:
    """Current effective config + which keys are user-overridden vs. env default."""
    s = get_settings()
    eff = effective(s)
    model = (s.bedrock_model_id or "")
    return {
        "llm": {
            "active_model": model,
            "provider_priority": s.llm_provider_priority,
            "reasoning_effort": eff["bedrock_reasoning_effort"],
            "reasoning_effort_options": ["low", "medium", "high"],
            "is_gpt_oss": "gpt-oss" in model.lower(),
            "claude_active": "claude" in model.lower(),
            # Honest status: Claude on Bedrock authenticates but the AWS account has no
            # valid payment method, so the Marketplace subscription can't complete for API.
            "claude_note": (
                "Claude on Bedrock is billing-blocked on this AWS account "
                "(INVALID_PAYMENT_INSTRUMENT). Add a payment method to account 676480496290, "
                "grant Bedrock model access, then set BEDROCK_MODEL_ID to a Claude inference "
                "profile to switch — no code change needed."
            ),
        },
        "deep_research": {
            "max_subquestions": eff["deep_research_max_subquestions"],
            "max_rounds": eff["deep_research_max_rounds"],
            "fetch_top": eff["deep_research_fetch_top"],
            "max_cited": eff["deep_research_max_cited"],
        },
        # Keys present here are user overrides (differ from the env default).
        "overrides": list(get_runtime_config().keys()),
    }


@router.get("/runtime")
async def get_runtime():
    """Read the effective runtime config for the Settings page."""
    return _payload()


@router.put("/runtime")
async def put_runtime(req: RuntimeConfigUpdate):
    """Persist a partial override patch (reasoning effort / deep-research budget)."""
    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    if patch:
        try:
            set_runtime_config(patch)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    return _payload()
