from pydantic import BaseModel, Field


class ModerationDecision(BaseModel):
    violated: bool
    category: str = "其他"
    reason: str = "违反群规"
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
