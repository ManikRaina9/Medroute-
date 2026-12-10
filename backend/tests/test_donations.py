from datetime import date, timedelta
import pytest


def get_token(client, email: str, role: str) -> tuple[str, int]:
    """Helper to register and login a user, returning (access_token, user_id)."""
    client.post(
        "/register",
        json={
            "email": email,
            "password": "password123",
            "role": role,
            "full_name": f"{role.capitalize()} User",
        },
    )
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
    pickup_location: str = "123 Main St",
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


def test_create_donation_success_and_history(client):
    """Donor can list an unexpired medicine; status is 'listed' and history is recorded."""
    donor_token, donor_id = get_token(client, "donor1@medroute.org", "donor")

    res = create_sample_donation(
        client,
        donor_token,
        name="Amoxicillin",
        strength="250mg",
        expiry="03/28",
        quantity=20,
        pickup_location="Sector 5 Clinic",
        lat=32.7266,
        lng=74.8570,
    )
    assert res.status_code == 201
    data = res.json()
    assert data["status"] == "listed"
    assert data["donor_id"] == donor_id
    assert data["quantity"] == 20
    assert data["pickup_location"] == "Sector 5 Clinic"
    assert data["medicine"]["name"] == "Amoxicillin"
    assert data["medicine"]["strength"] == "250mg"
    assert data["medicine"]["expiry"] == "2028-03-31"
    assert len(data["status_history"]) == 1
    assert data["status_history"][0]["from_status"] is None
    assert data["status_history"][0]["to_status"] == "listed"
    assert data["status_history"][0]["changed_by_id"] == donor_id
    assert data["status_history"][0]["changed_at"] is not None


def test_create_donation_rejects_expired_and_invalid(client):
    """Creating a donation with an expired date or invalid expiry is rejected."""
    donor_token, _ = get_token(client, "donor_exp@medroute.org", "donor")

    yesterday = (date.today() - timedelta(days=1)).isoformat()
    res_expired = create_sample_donation(client, donor_token, expiry=yesterday)
    assert res_expired.status_code == 400
    assert "expired" in res_expired.json()["detail"].lower()

    res_not_found = create_sample_donation(client, donor_token, expiry="NOT_FOUND")
    assert res_not_found.status_code == 400

    res_mfg_only = create_sample_donation(client, donor_token, expiry="MFG 04/24")
    assert res_mfg_only.status_code == 400


@pytest.mark.parametrize("role", ["receiver", "ngo", "admin"])
def test_create_donation_wrong_role_rejected(client, role):
    """Non-donors cannot create donations."""
    token, _ = get_token(client, f"non_donor_{role}@medroute.org", role)
    res = create_sample_donation(client, token)
    assert res.status_code == 403


def test_list_donations_listed_only_and_expiry_sort(client):
    """GET /donations returns listed items only, sorted soonest expiry first."""
    donor_token, _ = get_token(client, "donor_list@medroute.org", "donor")
    receiver_token, _ = get_token(client, "recv_list@medroute.org", "receiver")

    d_far = create_sample_donation(
        client, donor_token, name="MedFar", expiry="2029-12-31"
    ).json()
    d_soon = create_sample_donation(
        client, donor_token, name="MedSoon", expiry="2027-02-28"
    ).json()
    d_mid = create_sample_donation(
        client, donor_token, name="MedMid", expiry="2028-05-31"
    ).json()
    d_claimed = create_sample_donation(
        client, donor_token, name="MedClaimed", expiry="2027-01-31"
    ).json()

    # Claim one donation so it should disappear from GET /donations
    claim_res = client.post(
        f"/donations/{d_claimed['id']}/claim", headers=auth_header(receiver_token)
    )
    assert claim_res.status_code == 200

    res = client.get("/donations", headers=auth_header(receiver_token))
    assert res.status_code == 200
    items = res.json()
    names = [item["medicine"]["name"] for item in items]
    assert names == ["MedSoon", "MedMid", "MedFar"]
    assert d_claimed["id"] not in [item["id"] for item in items]


def test_list_donations_haversine_distance_sort(client):
    """GET /donations sorts by Haversine distance when lat & lng query params are provided."""
    donor_token, _ = get_token(client, "donor_geo@medroute.org", "donor")
    receiver_token, _ = get_token(client, "recv_geo@medroute.org", "receiver")

    # Reference point: New Delhi (28.6139, 77.2090)
    # Far: Mumbai (~1150 km)
    create_sample_donation(
        client,
        donor_token,
        name="FarMed",
        expiry="2027-03-31",
        pickup_location="Mumbai",
        lat=19.0760,
        lng=72.8777,
    )
    # Near: Gurgaon (~28 km)
    create_sample_donation(
        client,
        donor_token,
        name="NearMed",
        expiry="2028-03-31",
        pickup_location="Gurgaon",
        lat=28.4595,
        lng=77.0266,
    )
    # Medium: Jaipur (~240 km)
    create_sample_donation(
        client,
        donor_token,
        name="MidMed",
        expiry="2027-06-30",
        pickup_location="Jaipur",
        lat=26.9124,
        lng=75.7873,
    )
    # No coordinates
    create_sample_donation(
        client,
        donor_token,
        name="NoCoordMed",
        expiry="2027-04-30",
        pickup_location="Unknown Coords",
    )

    res = client.get(
        "/donations?lat=28.6139&lng=77.2090", headers=auth_header(receiver_token)
    )
    assert res.status_code == 200
    items = res.json()
    assert [i["medicine"]["name"] for i in items] == [
        "NearMed",
        "MidMed",
        "FarMed",
        "NoCoordMed",
    ]
    assert items[0]["distance_km"] < items[1]["distance_km"] < items[2]["distance_km"]
    assert items[3]["distance_km"] is None


def test_full_donation_lifecycle_and_status_history(client):
    """Test listed -> claimed -> picked_up -> delivered with role checks and status_history."""
    donor_token, donor_id = get_token(client, "donor_life@medroute.org", "donor")
    receiver_token, receiver_id = get_token(client, "recv_life@medroute.org", "receiver")
    ngo_token, ngo_id = get_token(client, "ngo_life@medroute.org", "ngo")
    admin_token, _ = get_token(client, "admin_life@medroute.org", "admin")

    # 1. Listed by donor
    created = create_sample_donation(client, donor_token).json()
    donation_id = created["id"]
    assert created["status"] == "listed"

    # 2. Claimed by receiver
    claimed = client.post(
        f"/donations/{donation_id}/claim", headers=auth_header(receiver_token)
    )
    assert claimed.status_code == 200
    assert claimed.json()["status"] == "claimed"
    assert claimed.json()["claimed_by_id"] == receiver_id

    # 3. Picked up by NGO
    picked = client.post(
        f"/donations/{donation_id}/pickup", headers=auth_header(ngo_token)
    )
    assert picked.status_code == 200
    assert picked.json()["status"] == "picked_up"

    # 4. Delivered by NGO
    delivered = client.post(
        f"/donations/{donation_id}/deliver", headers=auth_header(ngo_token)
    )
    assert delivered.status_code == 200
    final_data = delivered.json()
    assert final_data["status"] == "delivered"

    # Verify full status_history recorded with actors and timestamps
    history = final_data["status_history"]
    assert len(history) == 4
    assert [(h["from_status"], h["to_status"], h["changed_by_id"]) for h in history] == [
        (None, "listed", donor_id),
        ("listed", "claimed", receiver_id),
        ("claimed", "picked_up", ngo_id),
        ("picked_up", "delivered", ngo_id),
    ]
    assert all(h["changed_at"] is not None for h in history)

    # Verify /donations/mine for donor and receiver
    donor_mine = client.get("/donations/mine", headers=auth_header(donor_token)).json()
    assert [d["id"] for d in donor_mine] == [donation_id]
    recv_mine = client.get("/donations/mine", headers=auth_header(receiver_token)).json()
    assert [d["id"] for d in recv_mine] == [donation_id]

    # Verify admin can view all and inspect single donation
    admin_all = client.get("/donations/all", headers=auth_header(admin_token))
    assert admin_all.status_code == 200
    assert donation_id in [d["id"] for d in admin_all.json()]

    admin_one = client.get(
        f"/donations/{donation_id}", headers=auth_header(admin_token)
    )
    assert admin_one.status_code == 200
    assert admin_one.json()["status"] == "delivered"


def test_ngo_can_claim_donation(client):
    """NGO role is also permitted to claim a listed donation."""
    donor_token, _ = get_token(client, "donor_ngo_c@medroute.org", "donor")
    ngo_token, ngo_id = get_token(client, "ngo_c@medroute.org", "ngo")

    donation_id = create_sample_donation(client, donor_token).json()["id"]
    res = client.post(
        f"/donations/{donation_id}/claim", headers=auth_header(ngo_token)
    )
    assert res.status_code == 200
    assert res.json()["status"] == "claimed"
    assert res.json()["claimed_by_id"] == ngo_id


def test_transition_wrong_roles_rejected(client):
    """Verify role checks reject unauthorized roles on claim, pickup, deliver, and admin /all."""
    donor_token, _ = get_token(client, "donor_wr@medroute.org", "donor")
    receiver_token, _ = get_token(client, "recv_wr@medroute.org", "receiver")
    ngo_token, _ = get_token(client, "ngo_wr@medroute.org", "ngo")
    admin_token, _ = get_token(client, "admin_wr@medroute.org", "admin")

    donation_id = create_sample_donation(client, donor_token).json()["id"]

    # Wrong roles on /claim (only receiver and ngo allowed)
    assert client.post(f"/donations/{donation_id}/claim", headers=auth_header(donor_token)).status_code == 403
    assert client.post(f"/donations/{donation_id}/claim", headers=auth_header(admin_token)).status_code == 403

    # Claim properly so we can test /pickup role checks
    assert client.post(f"/donations/{donation_id}/claim", headers=auth_header(receiver_token)).status_code == 200

    # Wrong roles on /pickup (only ngo allowed)
    assert client.post(f"/donations/{donation_id}/pickup", headers=auth_header(donor_token)).status_code == 403
    assert client.post(f"/donations/{donation_id}/pickup", headers=auth_header(receiver_token)).status_code == 403
    assert client.post(f"/donations/{donation_id}/pickup", headers=auth_header(admin_token)).status_code == 403

    # Pickup properly so we can test /deliver role checks
    assert client.post(f"/donations/{donation_id}/pickup", headers=auth_header(ngo_token)).status_code == 200

    # Wrong roles on /deliver (only ngo allowed)
    assert client.post(f"/donations/{donation_id}/deliver", headers=auth_header(donor_token)).status_code == 403
    assert client.post(f"/donations/{donation_id}/deliver", headers=auth_header(receiver_token)).status_code == 403
    assert client.post(f"/donations/{donation_id}/deliver", headers=auth_header(admin_token)).status_code == 403

    # Wrong roles on /donations/all (only admin allowed)
    assert client.get("/donations/all", headers=auth_header(donor_token)).status_code == 403
    assert client.get("/donations/all", headers=auth_header(receiver_token)).status_code == 403
    assert client.get("/donations/all", headers=auth_header(ngo_token)).status_code == 403


def test_invalid_status_transitions_return_409(client):
    """Every invalid state transition must return 409 Conflict."""
    donor_token, _ = get_token(client, "donor_inv@medroute.org", "donor")
    receiver_token, _ = get_token(client, "recv_inv@medroute.org", "receiver")
    ngo_token, _ = get_token(client, "ngo_inv@medroute.org", "ngo")

    donation_id = create_sample_donation(client, donor_token).json()["id"]

    # From 'listed': cannot pickup or deliver
    assert client.post(f"/donations/{donation_id}/pickup", headers=auth_header(ngo_token)).status_code == 409
    assert client.post(f"/donations/{donation_id}/deliver", headers=auth_header(ngo_token)).status_code == 409

    # Move to 'claimed'
    assert client.post(f"/donations/{donation_id}/claim", headers=auth_header(receiver_token)).status_code == 200

    # From 'claimed': cannot claim again or deliver directly
    assert client.post(f"/donations/{donation_id}/claim", headers=auth_header(ngo_token)).status_code == 409
    assert client.post(f"/donations/{donation_id}/deliver", headers=auth_header(ngo_token)).status_code == 409

    # Move to 'picked_up'
    assert client.post(f"/donations/{donation_id}/pickup", headers=auth_header(ngo_token)).status_code == 200

    # From 'picked_up': cannot claim or pickup again
    assert client.post(f"/donations/{donation_id}/claim", headers=auth_header(receiver_token)).status_code == 409
    assert client.post(f"/donations/{donation_id}/pickup", headers=auth_header(ngo_token)).status_code == 409

    # Move to 'delivered'
    assert client.post(f"/donations/{donation_id}/deliver", headers=auth_header(ngo_token)).status_code == 200

    # From 'delivered': cannot claim, pickup, or deliver again
    assert client.post(f"/donations/{donation_id}/claim", headers=auth_header(receiver_token)).status_code == 409
    assert client.post(f"/donations/{donation_id}/pickup", headers=auth_header(ngo_token)).status_code == 409
    assert client.post(f"/donations/{donation_id}/deliver", headers=auth_header(ngo_token)).status_code == 409


def test_get_single_donation_permissions(client):
    """Non-involved users cannot view a claimed donation; admin can view all."""
    donor_token, _ = get_token(client, "donor_priv@medroute.org", "donor")
    receiver_token, _ = get_token(client, "recv_priv@medroute.org", "receiver")
    other_token, _ = get_token(client, "other_priv@medroute.org", "receiver")
    admin_token, _ = get_token(client, "admin_priv@medroute.org", "admin")

    donation_id = create_sample_donation(client, donor_token).json()["id"]

    # While listed, anyone logged in can view
    assert client.get(f"/donations/{donation_id}", headers=auth_header(other_token)).status_code == 200

    # Claim by receiver_token
    client.post(f"/donations/{donation_id}/claim", headers=auth_header(receiver_token))

    # Other unrelated user gets 403, while donor, claimer, and admin get 200
    assert client.get(f"/donations/{donation_id}", headers=auth_header(other_token)).status_code == 403
    assert client.get(f"/donations/{donation_id}", headers=auth_header(donor_token)).status_code == 200
    assert client.get(f"/donations/{donation_id}", headers=auth_header(receiver_token)).status_code == 200
    assert client.get(f"/donations/{donation_id}", headers=auth_header(admin_token)).status_code == 200
