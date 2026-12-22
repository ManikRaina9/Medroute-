from typing import List, Optional, Sequence
from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models.user import User, UserRole
from app.models.medicine import Medicine
from app.models.donation import Donation, DonationStatus
from app.models.status_history import StatusHistory
from app.schemas.donation import (
    DonationCancelRequest,
    DonationCreate,
    DonationRejectRequest,
    DonationResponse,
)
from app.auth.dependencies import get_current_user, require_role, require_verified_role
from app.services.location import coarsen_location, haversine_km
from app.services.parser import NOT_FOUND, check_is_expired, normalize_expiry_input

router = APIRouter(prefix="/donations", tags=["Donations"])


def _donation_query(db: Session):
    return db.query(Donation).options(
        joinedload(Donation.medicine),
        joinedload(Donation.status_history),
    )


def _can_see_full_address(donation: Donation, viewer: User) -> bool:
    if viewer.role == UserRole.ADMIN.value:
        return True
    if donation.donor_id == viewer.id:
        return True
    if donation.claimed_by_id is not None and donation.claimed_by_id == viewer.id:
        return True
    return False


def _to_donation_response(
    donation: Donation,
    viewer: User,
    distance_km: Optional[float] = None,
) -> DonationResponse:
    resp = DonationResponse.model_validate(donation)
    resp.distance_km = distance_km
    if not _can_see_full_address(donation, viewer):
        resp.pickup_location = coarsen_location(donation.pickup_location)
        resp.lat = None
        resp.lng = None
    return resp


def _transition_donation(
    db: Session,
    donation_id: int,
    expected_from: Sequence[DonationStatus],
    target_to: DonationStatus,
    actor: User,
    set_claimed_by: bool = False,
    require_owner: bool = False,
    notes: Optional[str] = None,
) -> Donation:
    donation = _donation_query(db).filter(Donation.id == donation_id).first()
    if not donation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Donation not found",
        )

    if require_owner and donation.donor_id != actor.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the donor who created this donation can perform this action",
        )

    allowed_from_values = [s.value for s in expected_from]
    if donation.status not in allowed_from_values:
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
    update_values = {Donation.status: target_to.value}
    if set_claimed_by:
        update_values[Donation.claimed_by_id] = actor.id

    # Atomic conditional UPDATE prevents concurrent double-claims or stale transitions
    updated_count = (
        db.query(Donation)
        .filter(
            Donation.id == donation_id,
            Donation.status.in_(allowed_from_values),
        )
        .update(update_values, synchronize_session=False)
    )
    if updated_count == 0:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Donation was already modified by another request",
        )

    history = StatusHistory(
        donation_id=donation_id,
        from_status=prev_status,
        to_status=target_to.value,
        changed_by_id=actor.id,
        notes=notes,
    )
    db.add(history)
    db.commit()

    db.expire_all()
    return _donation_query(db).filter(Donation.id == donation_id).first()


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
    return _to_donation_response(created, viewer=current_user)


@router.get("", response_model=List[DonationResponse])
def list_donations(
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lng: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List available ('listed') unexpired donations with coarse locations, sorted and paginated."""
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
            results.append(_to_donation_response(d, viewer=current_user, distance_km=dist))

        results.sort(
            key=lambda r: (
                0 if r.distance_km is not None else 1,
                r.distance_km if r.distance_km is not None else float("inf"),
                r.medicine.expiry if r.medicine and r.medicine.expiry else "9999-12-31",
                r.id,
            )
        )
        return results[offset : offset + limit]

    unexpired.sort(key=lambda d: (expiry_key(d), d.created_at, d.id))
    paginated = unexpired[offset : offset + limit]
    return [_to_donation_response(d, viewer=current_user) for d in paginated]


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
    return [_to_donation_response(d, viewer=current_user) for d in donations]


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
    return [_to_donation_response(d, viewer=current_user) for d in donations]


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

    return _to_donation_response(donation, viewer=current_user)


@router.post("/{donation_id}/claim", response_model=DonationResponse)
def claim_donation(
    donation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_verified_role(UserRole.RECEIVER, UserRole.NGO)),
):
    """Claim a listed donation (receiver or verified ngo only)."""
    donation = _transition_donation(
        db=db,
        donation_id=donation_id,
        expected_from=[DonationStatus.LISTED],
        target_to=DonationStatus.CLAIMED,
        actor=current_user,
        set_claimed_by=True,
    )
    return _to_donation_response(donation, viewer=current_user)


@router.post("/{donation_id}/pickup", response_model=DonationResponse)
def pickup_donation(
    donation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_verified_role(UserRole.NGO)),
):
    """Mark a claimed donation as picked_up (verified ngo only)."""
    donation = _transition_donation(
        db=db,
        donation_id=donation_id,
        expected_from=[DonationStatus.CLAIMED],
        target_to=DonationStatus.PICKED_UP,
        actor=current_user,
    )
    return _to_donation_response(donation, viewer=current_user)


@router.post("/{donation_id}/deliver", response_model=DonationResponse)
def deliver_donation(
    donation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_verified_role(UserRole.NGO)),
):
    """Mark a picked_up donation as delivered (verified ngo only)."""
    donation = _transition_donation(
        db=db,
        donation_id=donation_id,
        expected_from=[DonationStatus.PICKED_UP],
        target_to=DonationStatus.DELIVERED,
        actor=current_user,
    )
    return _to_donation_response(donation, viewer=current_user)


@router.post("/{donation_id}/reject", response_model=DonationResponse)
def reject_donation(
    donation_id: int,
    payload: DonationRejectRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_verified_role(UserRole.NGO, UserRole.ADMIN)),
):
    """Reject a claimed or picked_up donation with a required reason (verified ngo or admin)."""
    donation = _transition_donation(
        db=db,
        donation_id=donation_id,
        expected_from=[DonationStatus.CLAIMED, DonationStatus.PICKED_UP],
        target_to=DonationStatus.REJECTED,
        actor=current_user,
        notes=payload.reason,
    )
    return _to_donation_response(donation, viewer=current_user)


@router.post("/{donation_id}/cancel", response_model=DonationResponse)
def cancel_donation(
    donation_id: int,
    payload: Optional[DonationCancelRequest] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DONOR)),
):
    """Cancel a listed donation (owning donor only)."""
    reason = (
        payload.reason.strip()
        if payload and payload.reason and payload.reason.strip()
        else "Cancelled by donor"
    )
    donation = _transition_donation(
        db=db,
        donation_id=donation_id,
        expected_from=[DonationStatus.LISTED],
        target_to=DonationStatus.CANCELLED,
        actor=current_user,
        require_owner=True,
        notes=reason,
    )
    return _to_donation_response(donation, viewer=current_user)
