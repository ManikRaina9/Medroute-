import math
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models.user import User, UserRole
from app.models.medicine import Medicine
from app.models.donation import Donation, DonationStatus
from app.models.status_history import StatusHistory
from app.schemas.donation import DonationCreate, DonationResponse
from app.auth.dependencies import get_current_user, require_role
from app.services.parser import NOT_FOUND, check_is_expired, normalize_expiry_input

router = APIRouter(prefix="/donations", tags=["Donations"])


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Calculate great-circle distance in kilometers between two lat/lng points."""
    earth_radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return round(earth_radius_km * c, 3)


def _donation_query(db: Session):
    return db.query(Donation).options(
        joinedload(Donation.medicine),
        joinedload(Donation.status_history),
    )


def _to_donation_response(
    donation: Donation, distance_km: Optional[float] = None
) -> DonationResponse:
    resp = DonationResponse.model_validate(donation)
    resp.distance_km = distance_km
    return resp


def _transition_donation(
    db: Session,
    donation_id: int,
    expected_from: DonationStatus,
    target_to: DonationStatus,
    actor: User,
    set_claimed_by: bool = False,
) -> Donation:
    donation = _donation_query(db).filter(Donation.id == donation_id).first()
    if not donation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Donation not found",
        )

    if donation.status != expected_from.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Invalid status transition: cannot transition from "
                f"'{donation.status}' to '{target_to.value}'"
            ),
        )

    if target_to == DonationStatus.CLAIMED and donation.medicine and donation.medicine.expiry:
        if check_is_expired(donation.medicine.expiry):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot claim an expired medicine donation",
            )

    prev_status = donation.status
    donation.status = target_to.value
    if set_claimed_by:
        donation.claimed_by_id = actor.id

    history = StatusHistory(
        donation_id=donation.id,
        from_status=prev_status,
        to_status=target_to.value,
        changed_by_id=actor.id,
    )
    db.add(history)
    db.commit()
    db.refresh(donation)
    return donation


@router.post("", response_model=DonationResponse, status_code=status.HTTP_201_CREATED)
def create_donation(
    payload: DonationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DONOR)),
):
    """Create a new medicine donation listing (donor only). Rejects expired medicines."""
    if (payload.lat is None) != (payload.lng is None):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Both lat and lng must be provided together",
        )

    if payload.name.strip().upper() == NOT_FOUND or payload.strength.strip().upper() == NOT_FOUND:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Medicine name and strength cannot be NOT_FOUND",
        )

    normalized_expiry, is_expired = normalize_expiry_input(payload.expiry)
    if normalized_expiry == NOT_FOUND:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or unrecognized expiry date format",
        )
    if is_expired:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot list expired medicine (expired on {normalized_expiry})",
        )

    medicine = Medicine(
        name=payload.name.strip(),
        strength=payload.strength.strip(),
        expiry=normalized_expiry,
        batch_number=payload.batch_number,
        manufacturer=payload.manufacturer,
    )
    db.add(medicine)
    db.flush()

    donation = Donation(
        donor_id=current_user.id,
        medicine_id=medicine.id,
        quantity=payload.quantity,
        status=DonationStatus.LISTED.value,
        pickup_location=payload.pickup_location.strip(),
        lat=payload.lat,
        lng=payload.lng,
        notes=payload.notes,
    )
    db.add(donation)
    db.flush()

    history = StatusHistory(
        donation_id=donation.id,
        from_status=None,
        to_status=DonationStatus.LISTED.value,
        changed_by_id=current_user.id,
        notes="Donation listed",
    )
    db.add(history)
    db.commit()
    db.refresh(donation)

    created = _donation_query(db).filter(Donation.id == donation.id).first()
    return _to_donation_response(created)


@router.get("", response_model=List[DonationResponse])
def list_donations(
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lng: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List available ('listed') donations, soonest expiry first, with optional Haversine distance sort."""
    if (lat is None) != (lng is None):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Both lat and lng must be provided together",
        )

    donations = (
        _donation_query(db)
        .filter(Donation.status == DonationStatus.LISTED.value)
        .all()
    )

    # Filter out any listed donations that have since passed expiry
    unexpired = [
        d for d in donations
        if not (d.medicine and d.medicine.expiry and check_is_expired(d.medicine.expiry))
    ]

    def expiry_key(d: Donation) -> str:
        return d.medicine.expiry if d.medicine and d.medicine.expiry else "9999-12-31"

    if lat is not None and lng is not None:
        results: List[DonationResponse] = []
        for d in unexpired:
            dist = (
                haversine_km(lat, lng, d.lat, d.lng)
                if d.lat is not None and d.lng is not None
                else None
            )
            results.append(_to_donation_response(d, distance_km=dist))

        results.sort(
            key=lambda r: (
                0 if r.distance_km is not None else 1,
                r.distance_km if r.distance_km is not None else float("inf"),
                r.medicine.expiry if r.medicine and r.medicine.expiry else "9999-12-31",
                r.id,
            )
        )
        return results

    unexpired.sort(key=lambda d: (expiry_key(d), d.created_at, d.id))
    return [_to_donation_response(d) for d in unexpired]


@router.get("/mine", response_model=List[DonationResponse])
def list_my_donations(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List donations created by or claimed by the current authenticated user."""
    donations = (
        _donation_query(db)
        .filter(
            (Donation.donor_id == current_user.id)
            | (Donation.claimed_by_id == current_user.id)
        )
        .order_by(Donation.created_at.desc(), Donation.id.desc())
        .all()
    )
    return [_to_donation_response(d) for d in donations]


@router.get("/all", response_model=List[DonationResponse])
def list_all_donations(
    status_filter: Optional[DonationStatus] = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    """Admin-only endpoint to view all donations across all statuses."""
    query = _donation_query(db)
    if status_filter is not None:
        query = query.filter(Donation.status == status_filter.value)
    donations = query.order_by(Donation.created_at.desc(), Donation.id.desc()).all()
    return [_to_donation_response(d) for d in donations]


@router.get("/{donation_id}", response_model=DonationResponse)
def get_donation(
    donation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a single donation by ID. Admin can view all; others can view listed or own/claimed."""
    donation = _donation_query(db).filter(Donation.id == donation_id).first()
    if not donation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Donation not found",
        )

    is_admin = current_user.role == UserRole.ADMIN.value
    is_owner_or_claimer = (
        donation.donor_id == current_user.id
        or donation.claimed_by_id == current_user.id
    )
    is_listed = donation.status == DonationStatus.LISTED.value

    if not (is_admin or is_owner_or_claimer or is_listed):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to view this donation",
        )

    return _to_donation_response(donation)


@router.post("/{donation_id}/claim", response_model=DonationResponse)
def claim_donation(
    donation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RECEIVER, UserRole.NGO)),
):
    """Claim a listed donation (receiver or ngo only)."""
    donation = _transition_donation(
        db=db,
        donation_id=donation_id,
        expected_from=DonationStatus.LISTED,
        target_to=DonationStatus.CLAIMED,
        actor=current_user,
        set_claimed_by=True,
    )
    return _to_donation_response(donation)


@router.post("/{donation_id}/pickup", response_model=DonationResponse)
def pickup_donation(
    donation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.NGO)),
):
    """Mark a claimed donation as picked_up (ngo only)."""
    donation = _transition_donation(
        db=db,
        donation_id=donation_id,
        expected_from=DonationStatus.CLAIMED,
        target_to=DonationStatus.PICKED_UP,
        actor=current_user,
    )
    return _to_donation_response(donation)


@router.post("/{donation_id}/deliver", response_model=DonationResponse)
def deliver_donation(
    donation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.NGO)),
):
    """Mark a picked_up donation as delivered (ngo only)."""
    donation = _transition_donation(
        db=db,
        donation_id=donation_id,
        expected_from=DonationStatus.PICKED_UP,
        target_to=DonationStatus.DELIVERED,
        actor=current_user,
    )
    return _to_donation_response(donation)
