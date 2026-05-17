"""
Agents — Multi-agent framework for the Advanced RAG system.

This package provides the base abstractions for building specialized
agents that collaborate through an orchestrator to answer queries.
"""

from app.agents.base_agent import BaseAgent, AgentRole
from app.agents.agent_context import AgentContext

__all__ = ["BaseAgent", "AgentRole", "AgentContext"]
