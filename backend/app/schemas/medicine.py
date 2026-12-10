from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict


class MedicineCreate(BaseModel):
    name: str
    strength: Optional[str] = None
    expiry: Optional[str] = None
    batch_number: Optional[str] = None
    manufacturer: Optional[str] = None


class MedicineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    strength: Optional[str] = None
    expiry: Optional[str] = None
    batch_number: Optional[str] = None
    manufacturer: Optional[str] = None
    created_at: datetime
