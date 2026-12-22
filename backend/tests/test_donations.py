from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import threading
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models.medicine import Medicine
from app.models.donation import Donation, DonationStatus
from app.models.status_history import StatusHistory
from app.seed_admin import seed_admin_user


def get_token(client, db_session, email: str, role: str, verified: bool = True) -> tuple[str, int]:
    """Helper to create and login a user, returning (access_token, user_id)."""
    if role in ("donor", "receiver"):
        client.post(
            "/register",
            json={
                "email": email,
                "password": "password123",
                "role": role,
                "full_name": f"{role.capitalize()} User",
            },
        )
    elif role == "ngo":
        ngo_res = client.post(
            "/ngo/register",
            json={
                "email": email,
                "password": "password123",
                "full_name": "Test NGO",
            },
        )
        if verified:
            admin = seed_admin_user(
                db_session, email="donations_helper_admin@medroute.gov", password="password123"
            )
            admin_token = client.post(
                "/login", json={"email": admin.email, "password": "password123"}
            ).json()["access_token"]
            client.patch(
                f"/admin/users/{ngo_res.json()['id']}/verify",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
    elif role == "admin":
        seed_admin_user(db_session, email=email, password="password123")

    login_res = client.post(
        "/login",
        json={"email": email, "password": "password123"},
    )
    data = login_res.json()
    return data["access_token"], data["user_id"]


def auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def create_sample_donation(
    client,
    donor_token: str,
    name: str = "Paracetamol",
    strength: str = "500mg",
    expiry: str = "2028-06-30",
    quantity: int = 10,
    pickup_location: str = "Flat 4B, 123 Main St, Sector 5, New Delhi",
    lat: float | None = None,
    lng: float | None = None,
):
    payload = {
        "name": name,
        "strength": strength,
        "expiry": expiry,
        "quantity": quantity,
        "pickup_location": pickup_location,
    }
    if lat is not None and lng is not None:
        payload["lat"] = lat
        payload["lng"] = lng
    return client.post("/donations", json=payload, headers=auth_header(donor_token))


def test_create_donation_success_and_history(client, db_session):
    """Donor can list an unexpired medicine; status is 'listed' and history is recorded."""
    donor_token, donor_id = get_token(client, db_session, "donor1@medroute.org", "donor")

    res = create_sample_donation(
        client,
        donor_token,
        name="Amoxicillin",
        strength="250mg",
        expiry="03/28",
        quantity=20,
        pickup_location="Flat 2A, 45 Gandhi Nagar, Jammu",
        lat=32.7266,
        lng=74.8570,
    )
    assert res.status_code == 201
    data = res.json()
    assert data["status"] == "listed"
    assert data["donor_id"] == donor_id
    assert data["quantity"] == 20
    assert data["pickup_location"] == "Flat 2A, 45 Gandhi Nagar, Jammu"
    assert data["medicine"]["name"] == "Amoxicillin"
    assert data["medicine"]["strength"] == "250mg"
    assert data["medicine"]["expiry"] == "2028-03-31"
    assert len(data["status_history"]) == 1
    assert data["status_history"][0]["from_status"] is None
    assert data["status_history"][0]["to_status"] == "listed"
    assert data["status_history"][0]["changed_by_id"] == donor_id
    assert data["status_history"][0]["changed_at"] is not None


def test_create_donation_rejects_expired_and_invalid(client, db_session):
    """Creating a donation with an expired date or invalid expiry is rejected."""
    donor_token, _ = get_token(client, db_session, "donor_exp@medroute.org", "donor")

    yesterday = (date.today() - timedelta(days=1)).isoformat()
    res_expired = create_sample_donation(client, donor_token, expiry=yesterday)
    assert res_expired.status_code == 400
    assert "expired" in res_expired.json()["detail"].lower()

    assert create_sample_donation(client, donor_token, expiry="NOT_FOUND").status_code == 400
    assert create_sample_donation(client, donor_token, expiry="MFG 04/24").status_code == 400


@pytest.mark.parametrize("role", ["receiver", "ngo", "admin"])
def test_create_donation_wrong_role_rejected(client, db_session, role):
    """Non-donors cannot create donations."""
    token, _ = get_token(client, db_session, f"non_donor_{role}@medroute.org", role)
    res = create_sample_donation(client, token)
    assert res.status_code == 403


def test_coarse_location_visibility_rules(client, db_session):
    """GET /donations returns coarse location until claimed; claimer, donor, and admin see full address."""
    donor_token, _ = get_token(client, db_session, "donor_loc@medroute.org", "donor")
    receiver_token, _ = get_token(client, db_session, "recv_loc@medroute.org", "receiver")
    other_receiver_token, _ = get_token(client, db_session, "other_loc@medroute.org", "receiver")
    admin_token, _ = get_token(client, db_session, "admin_loc@medroute.gov", "admin")

    full_addr = "Flat 4B, 123 MG Road, Indiranagar, Bengaluru"
    created = create_sample_donation(
        client,
        donor_token,
        pickup_location=full_addr,
        lat=12.9716,
        lng=77.5946,
    ).json()
    donation_id = created["id"]

    # Receiver browsing GET /donations sees only coarse location & no exact coordinates
    recv_list = client.get("/donations", headers=auth_header(receiver_token)).json()
    assert len(recv_list) == 1
    assert recv_list[0]["pickup_location"] == "Indiranagar, Bengaluru"
    assert "Flat 4B" not in recv_list[0]["pickup_location"]
    assert "123 MG Road" not in recv_list[0]["pickup_location"]
    assert recv_list[0]["lat"] is None
    assert recv_list[0]["lng"] is None

    # Receiver viewing GET /donations/{id} before claim also sees coarse location
    recv_detail_before = client.get(f"/donations/{donation_id}", headers=auth_header(receiver_token)).json()
    assert recv_detail_before["pickup_location"] == "Indiranagar, Bengaluru"

    # Donor and Admin see full address on GET /donations
    donor_list = client.get("/donations", headers=auth_header(donor_token)).json()
    assert donor_list[0]["pickup_location"] == full_addr
    assert donor_list[0]["lat"] == 12.9716

    admin_list = client.get("/donations", headers=auth_header(admin_token)).json()
    assert admin_list[0]["pickup_location"] == full_addr
    assert admin_list[0]["lat"] == 12.9716

    # Once claimed by receiver, claimer sees full address
    claimed_res = client.post(f"/donations/{donation_id}/claim", headers=auth_header(receiver_token)).json()
    assert claimed_res["pickup_location"] == full_addr
    assert claimed_res["lat"] == 12.9716

    claimer_detail = client.get(f"/donations/{donation_id}", headers=auth_header(receiver_token)).json()
    assert claimer_detail["pickup_location"] == full_addr

    # Unrelated user cannot view claimed donation
    assert client.get(f"/donations/{donation_id}", headers=auth_header(other_receiver_token)).status_code == 403


def test_list_donations_listed_only_expiry_sort_and_pagination(client, db_session):
    """GET /donations returns listed items only, soonest expiry first, with limit/offset pagination."""
    donor_token, _ = get_token(client, db_session, "donor_list@medroute.org", "donor")
    receiver_token, _ = get_token(client, db_session, "recv_list@medroute.org", "receiver")

    create_sample_donation(client, donor_token, name="MedFar", expiry="2029-12-31")
    create_sample_donation(client, donor_token, name="MedSoon", expiry="2027-02-28")
    create_sample_donation(client, donor_token, name="MedMid", expiry="2028-05-31")
    d_claimed = create_sample_donation(client, donor_token, name="MedClaimed", expiry="2027-01-31").json()

    assert client.post(f"/donations/{d_claimed['id']}/claim", headers=auth_header(receiver_token)).status_code == 200

    res_all = client.get("/donations", headers=auth_header(receiver_token))
    assert res_all.status_code == 200
    assert [i["medicine"]["name"] for i in res_all.json()] == ["MedSoon", "MedMid", "MedFar"]

    # Pagination: limit=1, offset=1 -> MedMid
    res_page = client.get("/donations?limit=1&offset=1", headers=auth_header(receiver_token))
    assert res_page.status_code == 200
    assert [i["medicine"]["name"] for i in res_page.json()] == ["MedMid"]


def test_list_donations_haversine_distance_sort(client, db_session):
    """GET /donations sorts by Haversine distance when lat & lng query params are provided."""
    donor_token, _ = get_token(client, db_session, "donor_geo@medroute.org", "donor")
    receiver_token, _ = get_token(client, db_session, "recv_geo@medroute.org", "receiver")

    create_sample_donation(
        client, donor_token, name="FarMed", expiry="2027-03-31",
        pickup_location="10 Marine Drive, Mumbai", lat=19.0760, lng=72.8777,
    )
    create_sample_donation(
        client, donor_token, name="NearMed", expiry="2028-03-31",
        pickup_location="20 Cyber Hub, Gurgaon", lat=28.4595, lng=77.0266,
    )
    create_sample_donation(
        client, donor_token, name="MidMed", expiry="2027-06-30",
        pickup_location="30 MI Road, Jaipur", lat=26.9124, lng=75.7873,
    )
    create_sample_donation(
        client, donor_token, name="NoCoordMed", expiry="2027-04-30",
        pickup_location="Unknown Coords",
    )

    res = client.get("/donations?lat=28.6139&lng=77.2090", headers=auth_header(receiver_token))
    assert res.status_code == 200
    items = res.json()
    assert [i["medicine"]["name"] for i in items] == ["NearMed", "MidMed", "FarMed", "NoCoordMed"]
    assert items[0]["distance_km"] < items[1]["distance_km"] < items[2]["distance_km"]
    assert items[3]["distance_km"] is None


def test_full_donation_lifecycle_and_status_history(client, db_session):
    """Test listed -> claimed -> picked_up -> delivered with role checks and status_history."""
    donor_token, donor_id = get_token(client, db_session, "donor_life@medroute.org", "donor")
    receiver_token, receiver_id = get_token(client, db_session, "recv_life@medroute.org", "receiver")
    ngo_token, ngo_id = get_token(client, db_session, "ngo_life@medroute.org", "ngo", verified=True)
    admin_token, _ = get_token(client, db_session, "admin_life@medroute.org", "admin")

    created = create_sample_donation(client, donor_token).json()
    donation_id = created["id"]

    claimed = client.post(f"/donations/{donation_id}/claim", headers=auth_header(receiver_token))
    assert claimed.status_code == 200
    assert claimed.json()["status"] == "claimed"

    picked = client.post(f"/donations/{donation_id}/pickup", headers=auth_header(ngo_token))
    assert picked.status_code == 200
    assert picked.json()["status"] == "picked_up"

    delivered = client.post(f"/donations/{donation_id}/deliver", headers=auth_header(ngo_token))
    assert delivered.status_code == 200
    final_data = delivered.json()
    assert final_data["status"] == "delivered"

    history = final_data["status_history"]
    assert [(h["from_status"], h["to_status"], h["changed_by_id"]) for h in history] == [
        (None, "listed", donor_id),
        ("listed", "claimed", receiver_id),
        ("claimed", "picked_up", ngo_id),
        ("picked_up", "delivered", ngo_id),
    ]
    assert all(h["changed_at"] is not None for h in history)

    admin_all = client.get("/donations/all", headers=auth_header(admin_token))
    assert admin_all.status_code == 200
    assert donation_id in [d["id"] for d in admin_all.json()]


def test_reject_donation_workflow_and_permissions(client, db_session):
    """NGO or admin can reject from claimed or picked_up with a reason; recorded in status_history."""
    donor_token, _ = get_token(client, db_session, "donor_rej@medroute.org", "donor")
    receiver_token, _ = get_token(client, db_session, "recv_rej@medroute.org", "receiver")
    ngo_token, ngo_id = get_token(client, db_session, "ngo_rej@medroute.org", "ngo", verified=True)
    admin_token, admin_id = get_token(client, db_session, "admin_rej@medroute.gov", "admin")

    d1_id = create_sample_donation(client, donor_token).json()["id"]
    d2_id = create_sample_donation(client, donor_token).json()["id"]

    # Cannot reject from 'listed' -> 409
    assert client.post(
        f"/donations/{d1_id}/reject",
        json={"reason": "Cannot reject listed"},
        headers=auth_header(ngo_token),
    ).status_code == 409

    # Claim d1 -> NGO rejects from 'claimed'
    client.post(f"/donations/{d1_id}/claim", headers=auth_header(receiver_token))

    # Wrong roles cannot reject (donor, receiver)
    assert client.post(
        f"/donations/{d1_id}/reject",
        json={"reason": "Bad"},
        headers=auth_header(donor_token),
    ).status_code == 403
    assert client.post(
        f"/donations/{d1_id}/reject",
        json={"reason": "Bad"},
        headers=auth_header(receiver_token),
    ).status_code == 403

    # Blank reason rejected (422)
    assert client.post(
        f"/donations/{d1_id}/reject",
        json={"reason": "   "},
        headers=auth_header(ngo_token),
    ).status_code == 422

    rej1 = client.post(
        f"/donations/{d1_id}/reject",
        json={"reason": "Blister pack opened"},
        headers=auth_header(ngo_token),
    )
    assert rej1.status_code == 200
    assert rej1.json()["status"] == "rejected"
    assert rej1.json()["status_history"][-1]["to_status"] == "rejected"
    assert rej1.json()["status_history"][-1]["notes"] == "Blister pack opened"
    assert rej1.json()["status_history"][-1]["changed_by_id"] == ngo_id

    # Claim & pickup d2 -> Admin rejects from 'picked_up'
    client.post(f"/donations/{d2_id}/claim", headers=auth_header(receiver_token))
    client.post(f"/donations/{d2_id}/pickup", headers=auth_header(ngo_token))
    rej2 = client.post(
        f"/donations/{d2_id}/reject",
        json={"reason": "Batch recalled by regulator"},
        headers=auth_header(admin_token),
    )
    assert rej2.status_code == 200
    assert rej2.json()["status"] == "rejected"
    assert rej2.json()["status_history"][-1]["from_status"] == "picked_up"
    assert rej2.json()["status_history"][-1]["changed_by_id"] == admin_id


def test_cancel_donation_workflow_and_permissions(client, db_session):
    """Owning donor can cancel only from listed; recorded in status_history."""
    donor1_token, donor1_id = get_token(client, db_session, "donor_c1@medroute.org", "donor")
    donor2_token, _ = get_token(client, db_session, "donor_c2@medroute.org", "donor")
    receiver_token, _ = get_token(client, db_session, "recv_c@medroute.org", "receiver")
    ngo_token, _ = get_token(client, db_session, "ngo_c@medroute.org", "ngo", verified=True)
    admin_token, _ = get_token(client, db_session, "admin_c@medroute.gov", "admin")

    d1_id = create_sample_donation(client, donor1_token).json()["id"]
    d2_id = create_sample_donation(client, donor1_token).json()["id"]

    # Another donor or non-donor roles cannot cancel d1
    assert client.post(f"/donations/{d1_id}/cancel", headers=auth_header(donor2_token)).status_code == 403
    assert client.post(f"/donations/{d1_id}/cancel", headers=auth_header(receiver_token)).status_code == 403
    assert client.post(f"/donations/{d1_id}/cancel", headers=auth_header(ngo_token)).status_code == 403
    assert client.post(f"/donations/{d1_id}/cancel", headers=auth_header(admin_token)).status_code == 403

    # Owning donor cancels d1 from listed
    cancel_res = client.post(
        f"/donations/{d1_id}/cancel",
        json={"reason": "No longer available"},
        headers=auth_header(donor1_token),
    )
    assert cancel_res.status_code == 200
    data = cancel_res.json()
    assert data["status"] == "cancelled"
    assert data["status_history"][-1]["from_status"] == "listed"
    assert data["status_history"][-1]["to_status"] == "cancelled"
    assert data["status_history"][-1]["changed_by_id"] == donor1_id
    assert data["status_history"][-1]["notes"] == "No longer available"

    # Cannot cancel again once cancelled -> 409
    assert client.post(f"/donations/{d1_id}/cancel", headers=auth_header(donor1_token)).status_code == 409

    # Claim d2 -> owning donor cannot cancel once claimed -> 409
    client.post(f"/donations/{d2_id}/claim", headers=auth_header(receiver_token))
    assert client.post(f"/donations/{d2_id}/cancel", headers=auth_header(donor1_token)).status_code == 409


def test_expired_listed_donation_cannot_be_claimed(client, db_session):
    """A listed donation whose expiry date has passed cannot be claimed (returns 409)."""
    _, donor_id = get_token(client, db_session, "donor_pexp@medroute.org", "donor")
    receiver_token, _ = get_token(client, db_session, "recv_pexp@medroute.org", "receiver")

    expired_med = Medicine(name="ExpiredDrug", strength="500mg", expiry="2020-01-31")
    db_session.add(expired_med)
    db_session.flush()
    donation = Donation(
        donor_id=donor_id,
        medicine_id=expired_med.id,
        quantity=5,
        status=DonationStatus.LISTED.value,
        pickup_location="Old Clinic",
    )
    db_session.add(donation)
    db_session.commit()

    res = client.post(f"/donations/{donation.id}/claim", headers=auth_header(receiver_token))
    assert res.status_code == 409
    assert "expired" in res.json()["detail"].lower()


def test_invalid_status_transitions_return_409(client, db_session):
    """Every invalid state transition must return 409 Conflict."""
    donor_token, _ = get_token(client, db_session, "donor_inv@medroute.org", "donor")
    receiver_token, _ = get_token(client, db_session, "recv_inv@medroute.org", "receiver")
    ngo_token, _ = get_token(client, db_session, "ngo_inv@medroute.org", "ngo", verified=True)

    donation_id = create_sample_donation(client, donor_token).json()["id"]

    # From 'listed'
    assert client.post(f"/donations/{donation_id}/pickup", headers=auth_header(ngo_token)).status_code == 409
    assert client.post(f"/donations/{donation_id}/deliver", headers=auth_header(ngo_token)).status_code == 409

    # Move to 'claimed'
    assert client.post(f"/donations/{donation_id}/claim", headers=auth_header(receiver_token)).status_code == 200
    assert client.post(f"/donations/{donation_id}/claim", headers=auth_header(ngo_token)).status_code == 409
    assert client.post(f"/donations/{donation_id}/deliver", headers=auth_header(ngo_token)).status_code == 409

    # Move to 'picked_up'
    assert client.post(f"/donations/{donation_id}/pickup", headers=auth_header(ngo_token)).status_code == 200
    assert client.post(f"/donations/{donation_id}/claim", headers=auth_header(receiver_token)).status_code == 409
    assert client.post(f"/donations/{donation_id}/pickup", headers=auth_header(ngo_token)).status_code == 409

    # Move to 'delivered'
    assert client.post(f"/donations/{donation_id}/deliver", headers=auth_header(ngo_token)).status_code == 200
    assert client.post(f"/donations/{donation_id}/claim", headers=auth_header(receiver_token)).status_code == 409
    assert client.post(f"/donations/{donation_id}/pickup", headers=auth_header(ngo_token)).status_code == 409
    assert client.post(f"/donations/{donation_id}/deliver", headers=auth_header(ngo_token)).status_code == 409


def test_concurrent_claim_prevented(tmp_path):
    """Two users claiming the same donation simultaneously: exactly one succeeds (200) and one gets 409."""
    db_file = tmp_path / "concurrent_claim.db"
    concurrent_engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    ConcurrentSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=concurrent_engine)
    Base.metadata.create_all(bind=concurrent_engine)

    def override_get_db():
        db = ConcurrentSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as setup_client:
            # Register donor + two receivers
            setup_client.post(
                "/register",
                json={"email": "donor_race@medroute.org", "password": "password123", "role": "donor"},
            )
            setup_client.post(
                "/register",
                json={"email": "recv1_race@medroute.org", "password": "password123", "role": "receiver"},
            )
            setup_client.post(
                "/register",
                json={"email": "recv2_race@medroute.org", "password": "password123", "role": "receiver"},
            )

            donor_tok = setup_client.post(
                "/login", json={"email": "donor_race@medroute.org", "password": "password123"}
            ).json()["access_token"]
            r1_tok = setup_client.post(
                "/login", json={"email": "recv1_race@medroute.org", "password": "password123"}
            ).json()["access_token"]
            r2_tok = setup_client.post(
                "/login", json={"email": "recv2_race@medroute.org", "password": "password123"}
            ).json()["access_token"]

            donation_id = create_sample_donation(setup_client, donor_tok).json()["id"]

        barrier = threading.Barrier(2)

        def claim_worker(token: str) -> int:
            with TestClient(app) as worker_client:
                barrier.wait(timeout=5)
                resp = worker_client.post(
                    f"/donations/{donation_id}/claim",
                    headers=auth_header(token),
                )
                return resp.status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(claim_worker, r1_tok)
            f2 = executor.submit(claim_worker, r2_tok)
            statuses = sorted([f1.result(), f2.result()])

        assert statuses == [200, 409]

        with ConcurrentSessionLocal() as verify_db:
            claimed_history = (
                verify_db.query(StatusHistory)
                .filter(
                    StatusHistory.donation_id == donation_id,
                    StatusHistory.to_status == DonationStatus.CLAIMED.value,
                )
                .all()
            )
            assert len(claimed_history) == 1
    finally:
        app.dependency_overrides.clear()
        concurrent_engine.dispose()
