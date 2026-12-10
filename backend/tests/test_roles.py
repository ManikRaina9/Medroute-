import pytest


def get_token_for_user(client, email: str, role: str) -> str:
    """Helper to register and login a user, returning the access token."""
    client.post(
        "/register",
        json={
            "email": email,
            "password": "password123",
            "role": role,
            "full_name": f"{role.capitalize()} Test User",
        },
    )
    login_res = client.post(
        "/login",
        json={"email": email, "password": "password123"},
    )
    return login_res.json()["access_token"]


def test_wrong_role_request_rejected(client):
    """Test that requests from users with wrong roles are rejected with 403 Forbidden."""
    # Register and login as a donor
    donor_token = get_token_for_user(client, "donor@example.com", "donor")
    headers = {"Authorization": f"Bearer {donor_token}"}

    # Donor attempting to access admin-only endpoint
    admin_res = client.get("/protected/admin-only", headers=headers)
    assert admin_res.status_code == 403
    assert "operation not permitted" in admin_res.json()["detail"].lower()
    assert "admin" in admin_res.json()["detail"].lower()

    # Donor attempting to access ngo-only endpoint
    ngo_res = client.get("/protected/ngo-only", headers=headers)
    assert ngo_res.status_code == 403
    assert "operation not permitted" in ngo_res.json()["detail"].lower()
    assert "ngo" in ngo_res.json()["detail"].lower()


def test_correct_role_request_accepted(client):
    """Test that users with the expected role are granted access with 200 OK."""
    # Admin access
    admin_token = get_token_for_user(client, "admin@medroute.gov", "admin")
    admin_res = client.get(
        "/protected/admin-only",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert admin_res.status_code == 200
    assert admin_res.json()["message"] == "Admin access granted"

    # NGO access
    ngo_token = get_token_for_user(client, "ngo@aid.org", "ngo")
    ngo_res = client.get(
        "/protected/ngo-only",
        headers={"Authorization": f"Bearer {ngo_token}"},
    )
    assert ngo_res.status_code == 200
    assert ngo_res.json()["message"] == "NGO access granted"

    # Donor access
    donor_token = get_token_for_user(client, "donor2@medroute.org", "donor")
    donor_res = client.get(
        "/protected/donor-only",
        headers={"Authorization": f"Bearer {donor_token}"},
    )
    assert donor_res.status_code == 200
    assert donor_res.json()["message"] == "Donor access granted"

    # Receiver access
    receiver_token = get_token_for_user(client, "receiver@medroute.org", "receiver")
    receiver_res = client.get(
        "/protected/receiver-only",
        headers={"Authorization": f"Bearer {receiver_token}"},
    )
    assert receiver_res.status_code == 200
    assert receiver_res.json()["message"] == "Receiver access granted"


def test_multi_role_endpoint(client):
    """Test endpoints that allow multiple roles (e.g. ngo or admin)."""
    admin_token = get_token_for_user(client, "admin_multi@example.com", "admin")
    ngo_token = get_token_for_user(client, "ngo_multi@example.com", "ngo")
    donor_token = get_token_for_user(client, "donor_multi@example.com", "donor")
    receiver_token = get_token_for_user(client, "receiver_multi@example.com", "receiver")

    # Both NGO and Admin should succeed
    res_admin = client.get("/protected/ngo-or-admin", headers={"Authorization": f"Bearer {admin_token}"})
    assert res_admin.status_code == 200

    res_ngo = client.get("/protected/ngo-or-admin", headers={"Authorization": f"Bearer {ngo_token}"})
    assert res_ngo.status_code == 200

    # Donor and Receiver should be rejected with 403
    res_donor = client.get("/protected/ngo-or-admin", headers={"Authorization": f"Bearer {donor_token}"})
    assert res_donor.status_code == 403

    res_receiver = client.get("/protected/ngo-or-admin", headers={"Authorization": f"Bearer {receiver_token}"})
    assert res_receiver.status_code == 403


def test_unauthenticated_request_rejected(client):
    """Test that requests without authentication token are rejected with 401 or 403."""
    res = client.get("/protected/admin-only")
    assert res.status_code in [401, 403]


def test_invalid_token_rejected(client):
    """Test that requests with an invalid Bearer token are rejected with 401."""
    res = client.get("/protected/admin-only", headers={"Authorization": "Bearer invalid.jwt.token"})
    assert res.status_code == 401
