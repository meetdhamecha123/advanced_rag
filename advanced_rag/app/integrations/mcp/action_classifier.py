"""Action Classifier."""
from app.integrations.providers.base import ActionSafety
from loguru import logger

_GLOBAL_OVERRIDES = {
    ("gmail", "send_email"): ActionSafety.WRITE_DESTRUCTIVE,
    ("gmail", "send_email_with_attachment"): ActionSafety.WRITE_DESTRUCTIVE,
    ("gmail", "forward_email"): ActionSafety.WRITE_DESTRUCTIVE,
    ("drive", "delete_file"): ActionSafety.IRREVERSIBLE,
    ("drive", "share_file"): ActionSafety.WRITE_DESTRUCTIVE,
    ("slack", "send_message"): ActionSafety.WRITE_DESTRUCTIVE,
    ("slack", "upload_file"): ActionSafety.WRITE_DESTRUCTIVE,
}

class ClassifiedAction:
    def __init__(self, provider, action, safety):
        self.provider = provider
        self.action = action
        self.safety = safety
    @property
    def needs_confirmation(self): return self.safety in (ActionSafety.WRITE_DESTRUCTIVE, ActionSafety.IRREVERSIBLE)

class ActionClassifier:
    def classify(self, provider_name, action, provider_instance=None):
        override = _GLOBAL_OVERRIDES.get((provider_name, action))
        if override:
            return ClassifiedAction(provider_name, action, override)
        if provider_instance:
            try:
                safety = provider_instance.get_action_safety(action)
                return ClassifiedAction(provider_name, action, safety)
            except: pass
        return ClassifiedAction(provider_name, action, ActionSafety.WRITE_DESTRUCTIVE)
