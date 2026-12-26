"""Typed LangGraph conversation state for the Insurance Billing Assistant."""

from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    """Conversation state persisted per session_id by the LangGraph checkpointer."""

    messages: Annotated[list[AnyMessage], add_messages]
