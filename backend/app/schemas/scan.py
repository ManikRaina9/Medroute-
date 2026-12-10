from typing import Optional
from pydantic import BaseModel, ConfigDict


class ScanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    strength: str
    expiry: str
    is_expired: bool
    raw_text: Optional[str] = None
