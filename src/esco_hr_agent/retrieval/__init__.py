"""Retrieval: the retriever protocol and its value types (DESIGN 6.1)."""

from esco_hr_agent.retrieval.base import (
    Hit,
    QueryVariants,
    RetrievalOutput,
    Retriever,
    ToolUnavailable,
)

__all__ = ["Hit", "QueryVariants", "RetrievalOutput", "Retriever", "ToolUnavailable"]
