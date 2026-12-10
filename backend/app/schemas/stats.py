from pydantic import BaseModel, ConfigDict


class ImpactStatsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total_donations: int
    claimed: int
    delivered: int
    expired_unclaimed: int
    units_delivered_before_expiry: int
