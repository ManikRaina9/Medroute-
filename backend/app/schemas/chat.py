from typing import List
from pydantic import BaseModel, ConfigDict, Field


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)


class ChatResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    reply: str
    provider: str
    tools_used: List[str] = Field(default_factory=list)
