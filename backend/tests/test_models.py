import pytest
from app.models.user import User, UserRole
from app.models.medicine import Medicine
from app.models.donation import Donation, DonationStatus
from app.auth.security import hash_password


def test_create_tables_and_records(db_session):
    """Test that users, medicines, and donations tables and relationships function correctly."""
    # 1. Create Donor User
    donor = User(
        email="donor_model@test.com",
        hashed_password=hash_password("password123"),
        role=UserRole.DONOR.value,
        full_name="Donor User",
    )
    # 2. Create NGO User
    ngo = User(
        email="ngo_model@test.com",
        hashed_password=hash_password("password123"),
        role=UserRole.NGO.value,
        full_name="NGO User",
    )
    db_session.add_all([donor, ngo])
    db_session.commit()
    db_session.refresh(donor)
    db_session.refresh(ngo)

    assert donor.id is not None
    assert ngo.id is not None

    # 3. Create Medicine
    medicine = Medicine(
        name="Amoxicillin",
        strength="500mg",
        expiry="2026-12",
        batch_number="AMX12345",
        manufacturer="PharmaCorp",
    )
    db_session.add(medicine)
    db_session.commit()
    db_session.refresh(medicine)

    assert medicine.id is not None
    assert medicine.name == "Amoxicillin"

    # 4. Create Donation
    donation = Donation(
        donor_id=donor.id,
        medicine_id=medicine.id,
        quantity=3,
        status=DonationStatus.LISTED.value,
        notes="Unopened box",
    )
    db_session.add(donation)
    db_session.commit()
    db_session.refresh(donation)

    assert donation.id is not None
    assert donation.status == "listed"
    assert donation.donor.email == "donor_model@test.com"
    assert donation.medicine.name == "Amoxicillin"

    # 5. NGO Claims Donation
    donation.claimed_by_id = ngo.id
    donation.status = DonationStatus.CLAIMED.value
    db_session.commit()
    db_session.refresh(donation)

    assert donation.claimed_by.email == "ngo_model@test.com"
    assert donation.status == "claimed"
