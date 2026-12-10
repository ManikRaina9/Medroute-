from datetime import date, datetime
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models.user import User, UserRole
from app.models.donation import Donation, DonationStatus
from app.schemas.stats import ImpactStatsResponse
from app.auth.dependencies import require_role
from app.services.parser import check_is_expired

router = APIRouter(prefix="/stats", tags=["Stats"])


def _parse_iso_date(value: str):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except Exception:
        return None


@router.get("/impact", response_model=ImpactStatsResponse)
def get_impact_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.NGO)),
):
    """Return real impact metrics computed from the database (admin and ngo only)."""
    donations = (
        db.query(Donation)
        .options(
            joinedload(Donation.medicine),
            joinedload(Donation.status_history),
        )
        .all()
    )

    today = date.today()
    total_donations = len(donations)
    claimed = 0
    delivered = 0
    expired_unclaimed = 0
    units_delivered_before_expiry = 0

    claimed_statuses = {
        DonationStatus.CLAIMED.value,
        DonationStatus.PICKED_UP.value,
        DonationStatus.DELIVERED.value,
    }

    for d in donations:
        expiry_str = d.medicine.expiry if d.medicine and d.medicine.expiry else None

        if d.status in claimed_statuses:
            claimed += 1

        if d.status == DonationStatus.DELIVERED.value:
            delivered += 1
            # Determine delivery date from status_history if present, else updated_at/today
            delivery_date = today
            for entry in reversed(d.status_history or []):
                if entry.to_status == DonationStatus.DELIVERED.value and entry.changed_at:
                    delivery_date = entry.changed_at.date()
                    break
            else:
                if d.updated_at:
                    delivery_date = d.updated_at.date()

            exp_date = _parse_iso_date(expiry_str) if expiry_str else None
            if exp_date is not None and exp_date >= delivery_date:
                units_delivered_before_expiry += d.quantity

        is_unclaimed = d.claimed_by_id is None
        if d.status == DonationStatus.EXPIRED.value and is_unclaimed:
            expired_unclaimed += 1
        elif (
            d.status == DonationStatus.LISTED.value
            and is_unclaimed
            and expiry_str
            and check_is_expired(expiry_str, reference_date=today)
        ):
            expired_unclaimed += 1

    return ImpactStatsResponse(
        total_donations=total_donations,
        claimed=claimed,
        delivered=delivered,
        expired_unclaimed=expired_unclaimed,
        units_delivered_before_expiry=units_delivered_before_expiry,
    )
