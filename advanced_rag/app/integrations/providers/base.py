"""MCP Provider Base — abstract interface."""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

class ActionSafety(str, Enum):
    READ_ONLY = "read_only"
    WRITE_SAFE = "write_safe"
    WRITE_DESTRUCTIVE = "write"
    IRREVERSIBLE = "irreversible"

@dataclass
class MCPToolResult:
    success: bool
    data: Any = None
    error: Optional[str] = None
    provider: str = ""
    action: str = ""
    metadata: dict = field(default_factory=dict)

class MCPProvider(ABC):
    @property
    @abstractmethod
    def provider_name(self) -> str: ...
    @property
    @abstractmethod
    def required_scopes(self) -> list[str]: ...
    @abstractmethod
    async def execute(self, action: str, params: dict, access_token: str) -> MCPToolResult: ...
    @abstractmethod
    def get_action_safety(self, action: str) -> ActionSafety: ...
    @abstractmethod
    def list_actions(self) -> list[dict]: ...
