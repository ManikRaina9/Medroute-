from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.models.donation import DonationStatus
from app.schemas.medicine import MedicineResponse


class DonationCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    strength: str = Field(..., min_length=1, max_length=100)
    expiry: str = Field(..., min_length=1, max_length=50)
    quantity: int = Field(..., gt=0)
    pickup_location: str = Field(..., min_length=1, max_length=500)
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lng: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    notes: Optional[str] = None
    batch_number: Optional[str] = None
    manufacturer: Optional[str] = None


class DonationRejectRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def reason_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Rejection reason must not be blank")
        return stripped


class DonationCancelRequest(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=500)


class StatusHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    donation_id: int
    from_status: Optional[str] = None
    to_status: str
    changed_by_id: int
    notes: Optional[str] = None
    changed_at: datetime


class DonationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    donor_id: int
    medicine_id: int
    quantity: int
    status: DonationStatus
    claimed_by_id: Optional[int] = None
    pickup_location: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    distance_km: Optional[float] = None
    notes: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    medicine: Optional[MedicineResponse] = None
    status_history: List[StatusHistoryResponse] = Field(default_factory=list)
