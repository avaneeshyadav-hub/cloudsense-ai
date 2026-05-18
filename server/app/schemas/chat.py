"""
Chat-related Pydantic models.

Defines the request body (user query) and response body (assistant message)
schemas used by the /chat endpoint.
"""

from typing import Annotated

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    # Cap to 4000 chars: long enough for any reasonable user query but
    # prevents abuse (huge prompts racking up LLM token cost).
    message: Annotated[str, Field(min_length=1, max_length=4000)]


class ChatResponse(BaseModel):
    id: str
    role: str = "assistant"
    content: str
    timestamp: str
