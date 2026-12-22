"""Database-backed tool functions for the MedRoute chatbot."""

from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session, joinedload

from app.models.donation import Donation, DonationStatus
from app.models.medicine import Medicine
from app.models.user import User, UserRole
from app.services.location import coarsen_location
from app.services.parser import check_is_expired


def find_available_medicines(
    db: Session, query: Optional[str] = None, limit: int = 10
) -> List[Dict[str, Any]]:
    """Search listed, unexpired medicines available for claiming, soonest expiry first."""
    q = (
        db.query(Donation)
        .join(Donation.medicine)
        .options(joinedload(Donation.medicine))
        .filter(Donation.status == DonationStatus.LISTED.value)
    )

    if query and query.strip():
        pattern = f"%{query.strip()}%"
        q = q.filter(
            (Medicine.name.ilike(pattern)) | (Medicine.strength.ilike(pattern))
        )

    donations = q.all()
    available: List[Dict[str, Any]] = []
    for d in donations:
        if d.medicine and d.medicine.expiry and check_is_expired(d.medicine.expiry):
            continue
        available.append(
            {
                "donation_id": d.id,
                "name": d.medicine.name if d.medicine else "Unknown",
                "strength": d.medicine.strength if d.medicine else None,
                "expiry": d.medicine.expiry if d.medicine else None,
                "quantity": d.quantity,
                "pickup_location": coarsen_location(d.pickup_location),
            }
        )

    available.sort(key=lambda item: (item["expiry"] or "9999-12-31", item["donation_id"]))
    return available[:limit]


def get_donation_status(
    db: Session, user: User, donation_id: Optional[int] = None
) -> Dict[str, Any]:
    """Get donation status from the database respecting role and ownership permissions."""
    base_query = db.query(Donation).options(
        joinedload(Donation.medicine),
        joinedload(Donation.status_history),
    )

    if donation_id is not None:
        donation = base_query.filter(Donation.id == donation_id).first()
        if not donation:
            return {"found": False, "error": f"Donation #{donation_id} was not found."}

        is_admin = user.role == UserRole.ADMIN.value
        is_involved = (
            donation.donor_id == user.id or donation.claimed_by_id == user.id
        )
        is_listed = donation.status == DonationStatus.LISTED.value

        if not (is_admin or is_involved or is_listed):
            return {
                "found": False,
                "error": f"You are not authorized to view donation #{donation_id}.",
            }

        visible_location = (
            donation.pickup_location
            if (is_admin or is_involved)
            else coarsen_location(donation.pickup_location)
        )

        return {
            "found": True,
            "donations": [
                {
                    "donation_id": donation.id,
                    "status": donation.status,
                    "medicine_name": donation.medicine.name if donation.medicine else "Unknown",
                    "strength": donation.medicine.strength if donation.medicine else None,
                    "expiry": donation.medicine.expiry if donation.medicine else None,
                    "quantity": donation.quantity,
                    "pickup_location": visible_location,
                }
            ],
        }

    # No specific ID provided: return donations relevant to the user
    if user.role == UserRole.ADMIN.value:
        donations = (
            base_query.order_by(Donation.created_at.desc(), Donation.id.desc())
            .limit(10)
            .all()
        )
    else:
        donations = (
            base_query.filter(
                (Donation.donor_id == user.id) | (Donation.claimed_by_id == user.id)
            )
            .order_by(Donation.created_at.desc(), Donation.id.desc())
            .limit(10)
            .all()
        )

    return {
        "found": len(donations) > 0,
        "donations": [
            {
                "donation_id": d.id,
                "status": d.status,
                "medicine_name": d.medicine.name if d.medicine else "Unknown",
                "strength": d.medicine.strength if d.medicine else None,
                "expiry": d.medicine.expiry if d.medicine else None,
                "quantity": d.quantity,
                "pickup_location": d.pickup_location,
            }
            for d in donations
        ],
    }


def how_to_donate() -> Dict[str, Any]:
    """Return step-by-step instructions on how to donate medicine in MedRoute."""
    return {
        "steps": [
            "1. Register or log in with a 'donor' account.",
            "2. Use POST /scan with a clear photo of the medicine strip to extract the name, strength, and expiry date.",
            "3. Confirm the medicine is unexpired and submit it via POST /donations with quantity and pickup location.",
            "4. Your donation starts as 'listed'. A receiver or NGO can claim it ('claimed').",
            "5. An NGO coordinates pickup ('picked_up') and delivery ('delivered') to the recipient.",
        ],
        "rules": [
            "Only unexpired medicines can be donated.",
            "Expired or unclear strips should not be listed.",
        ],
    }
