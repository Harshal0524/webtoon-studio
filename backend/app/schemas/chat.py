from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=12000)
    model: str = "qwen3:4b"
    system: str | None = None


class ChatResponse(BaseModel):
    model: str
    response: str