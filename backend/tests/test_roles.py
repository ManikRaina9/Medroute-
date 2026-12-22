import pytest
from app.seed_admin import seed_admin_user


def get_token_for_user(client, db_session, email: str, role: str, verified: bool = True) -> tuple[str, int]:
    """Helper to create and login a user of any role, returning (token, user_id)."""
    if role in ("donor", "receiver"):
        client.post(
            "/register",
            json={
                "email": email,
                "password": "password123",
                "role": role,
                "full_name": f"{role.capitalize()} Test User",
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
                db_session, email="role_helper_admin@medroute.gov", password="password123"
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


def test_protected_demo_routes_removed(client, db_session):
    """Verify the /protected/* demo routes have been removed."""
    admin_token, _ = get_token_for_user(client, db_session, "admin_rm@medroute.gov", "admin")
    res = client.get("/protected/admin-only", headers={"Authorization": f"Bearer {admin_token}"})
    assert res.status_code == 404


def test_wrong_role_requests_rejected(client, db_session):
    """Requests from users with wrong roles are rejected with 403 Forbidden."""
    donor_token, _ = get_token_for_user(client, db_session, "donor@example.com", "donor")
    receiver_token, _ = get_token_for_user(client, db_session, "receiver@example.com", "receiver")
    ngo_token, ngo_id = get_token_for_user(client, db_session, "ngo@example.com", "ngo", verified=True)

    # Donor attempting admin-only endpoints
    assert client.get("/donations/all", headers={"Authorization": f"Bearer {donor_token}"}).status_code == 403
    assert client.patch(f"/admin/users/{ngo_id}/verify", headers={"Authorization": f"Bearer {donor_token}"}).status_code == 403
    assert client.get("/stats/impact", headers={"Authorization": f"Bearer {donor_token}"}).status_code == 403

    # Receiver attempting donor-only / admin-only endpoints
    assert client.get("/stats/impact", headers={"Authorization": f"Bearer {receiver_token}"}).status_code == 403
    assert client.get("/donations/all", headers={"Authorization": f"Bearer {receiver_token}"}).status_code == 403

    # NGO attempting admin-only endpoint
    assert client.get("/donations/all", headers={"Authorization": f"Bearer {ngo_token}"}).status_code == 403
    assert client.patch(f"/admin/users/{ngo_id}/verify", headers={"Authorization": f"Bearer {ngo_token}"}).status_code == 403


def test_unverified_ngo_cannot_claim_pickup_deliver_or_reject(client, db_session):
    """Unverified NGO accounts are blocked from claim, pickup, deliver, and reject until verified."""
    donor_token, _ = get_token_for_user(client, db_session, "donor_uv@medroute.org", "donor")
    receiver_token, _ = get_token_for_user(client, db_session, "recv_uv@medroute.org", "receiver")
    unverified_ngo_token, unverified_ngo_id = get_token_for_user(
        client, db_session, "ngo_unverified@aid.org", "ngo", verified=False
    )
    admin_token, _ = get_token_for_user(client, db_session, "admin_uv@medroute.gov", "admin")

    d1_id = client.post(
        "/donations",
        json={
            "name": "Paracetamol",
            "strength": "500mg",
            "expiry": "2028-12-31",
            "quantity": 10,
            "pickup_location": "Clinic 1",
        },
        headers={"Authorization": f"Bearer {donor_token}"},
    ).json()["id"]

    # Unverified NGO cannot claim
    res_claim = client.post(
        f"/donations/{d1_id}/claim",
        headers={"Authorization": f"Bearer {unverified_ngo_token}"},
    )
    assert res_claim.status_code == 403
    assert "not verified" in res_claim.json()["detail"].lower()

    # Receiver claims it instead
    assert client.post(
        f"/donations/{d1_id}/claim",
        headers={"Authorization": f"Bearer {receiver_token}"},
    ).status_code == 200

    # Unverified NGO cannot pickup or reject
    res_pickup = client.post(
        f"/donations/{d1_id}/pickup",
        headers={"Authorization": f"Bearer {unverified_ngo_token}"},
    )
    assert res_pickup.status_code == 403
    assert "not verified" in res_pickup.json()["detail"].lower()

    res_reject = client.post(
        f"/donations/{d1_id}/reject",
        json={"reason": "Damaged seal"},
        headers={"Authorization": f"Bearer {unverified_ngo_token}"},
    )
    assert res_reject.status_code == 403

    # Admin verifies the NGO
    verify_res = client.patch(
        f"/admin/users/{unverified_ngo_id}/verify",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert verify_res.status_code == 200
    assert verify_res.json()["is_verified"] is True

    # Now the verified NGO CAN pickup and deliver
    assert client.post(
        f"/donations/{d1_id}/pickup",
        headers={"Authorization": f"Bearer {unverified_ngo_token}"},
    ).status_code == 200
    assert client.post(
        f"/donations/{d1_id}/deliver",
        headers={"Authorization": f"Bearer {unverified_ngo_token}"},
    ).status_code == 200


def test_unauthenticated_and_invalid_token_rejected(client):
    """Requests without valid authentication tokens are rejected."""
    assert client.get("/donations/all").status_code in [401, 403]
    assert client.get("/stats/impact").status_code in [401, 403]
    assert client.get("/donations/all", headers={"Authorization": "Bearer invalid.jwt.token"}).status_code == 401
