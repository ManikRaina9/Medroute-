import pytest
import jwt
from app.config import settings
from app.models.user import User
from app.auth.security import verify_password
from app.seed_admin import seed_admin_user


def test_register_donor_and_receiver_success(client, db_session):
    """Public POST /register accepts donor and receiver roles as verified users."""
    for role in ["donor", "receiver"]:
        payload = {
            "email": f"{role}@example.com",
            "password": "securepassword123",
            "role": role,
            "full_name": f"Alice {role.capitalize()}",
        }
        response = client.post("/register", json=payload)
        assert response.status_code == 201
        data = response.json()
        assert data["email"] == f"{role}@example.com"
        assert data["role"] == role
        assert data["is_verified"] is True
        assert data["full_name"] == f"Alice {role.capitalize()}"
        assert "id" in data
        assert "password" not in data

        db_user = db_session.query(User).filter(User.email == f"{role}@example.com").first()
        assert db_user is not None
        assert db_user.hashed_password != "securepassword123"
        assert verify_password("securepassword123", db_user.hashed_password)


@pytest.mark.parametrize("restricted_role", ["admin", "ngo"])
def test_register_admin_and_ngo_rejected_on_public_endpoint(client, db_session, restricted_role):
    """Public POST /register must reject admin and ngo registration attempts."""
    response = client.post(
        "/register",
        json={
            "email": f"{restricted_role}@medroute.org",
            "password": "password123",
            "role": restricted_role,
            "full_name": f"Attempted {restricted_role}",
        },
    )
    assert response.status_code == 403
    assert "donor" in response.json()["detail"].lower()
    assert db_session.query(User).filter(User.email == f"{restricted_role}@medroute.org").first() is None


def test_ngo_register_unverified_and_admin_verify(client, db_session):
    """NGO registers unverified via /ngo/register and is verified by admin via PATCH /admin/users/{id}/verify."""
    ngo_res = client.post(
        "/ngo/register",
        json={
            "email": "help@charity.org",
            "password": "ngopassword123",
            "full_name": "City Relief NGO",
        },
    )
    assert ngo_res.status_code == 201
    ngo_data = ngo_res.json()
    assert ngo_data["role"] == "ngo"
    assert ngo_data["is_verified"] is False
    ngo_id = ngo_data["id"]

    # Non-admin (donor) cannot verify NGO
    client.post(
        "/register",
        json={"email": "donor_v@medroute.org", "password": "password123", "role": "donor"},
    )
    donor_token = client.post(
        "/login", json={"email": "donor_v@medroute.org", "password": "password123"}
    ).json()["access_token"]
    forbidden = client.patch(
        f"/admin/users/{ngo_id}/verify",
        headers={"Authorization": f"Bearer {donor_token}"},
    )
    assert forbidden.status_code == 403

    # Seed admin via seed_admin_user and verify NGO
    seed_admin_user(db_session, email="admin_v@medroute.gov", password="adminpassword123")
    admin_token = client.post(
        "/login", json={"email": "admin_v@medroute.gov", "password": "adminpassword123"}
    ).json()["access_token"]

    verify_res = client.patch(
        f"/admin/users/{ngo_id}/verify",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert verify_res.status_code == 200
    assert verify_res.json()["is_verified"] is True


def test_seed_admin_script_reads_env_vars(db_session, monkeypatch):
    """Admin seed script reads credentials from env vars and is idempotent."""
    monkeypatch.setenv("ADMIN_EMAIL", "seeded@medroute.gov")
    monkeypatch.setenv("ADMIN_PASSWORD", "supersecret123")
    monkeypatch.setenv("ADMIN_FULL_NAME", "Gov Admin")

    admin = seed_admin_user(db_session)
    assert admin.email == "seeded@medroute.gov"
    assert admin.role == "admin"
    assert admin.is_verified is True
    assert admin.full_name == "Gov Admin"
    assert verify_password("supersecret123", admin.hashed_password)

    # Idempotent re-run
    admin_again = seed_admin_user(db_session)
    assert admin_again.id == admin.id

    # Missing credentials fail cleanly
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.setattr(settings, "ADMIN_EMAIL", None)
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", None)
    with pytest.raises(ValueError):
        seed_admin_user(db_session)


def test_register_duplicate_email(client):
    """Test that duplicate email registration returns 400 Bad Request."""
    payload = {
        "email": "duplicate@example.com",
        "password": "password123",
        "role": "donor",
    }
    res1 = client.post("/register", json=payload)
    assert res1.status_code == 201

    res2 = client.post("/register", json=payload)
    assert res2.status_code == 400
    assert "already registered" in res2.json()["detail"].lower()


def test_register_invalid_role(client):
    """Test that registering with an invalid role returns 422 Unprocessable Entity."""
    payload = {
        "email": "invalid_role@example.com",
        "password": "password123",
        "role": "delivery",  # SPEC states: 'Delivery is a status, not a role.'
    }
    response = client.post("/register", json=payload)
    assert response.status_code == 422


def test_login_success(client):
    """Test successful login returns JWT token with role, user_id, and is_verified."""
    client.post(
        "/ngo/register",
        json={
            "email": "loginuser@example.com",
            "password": "mypassword123",
            "full_name": "NGO Worker",
        },
    )

    response = client.post(
        "/login",
        json={"email": "loginuser@example.com", "password": "mypassword123"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"
    assert data["role"] == "ngo"
    assert data["is_verified"] is False
    assert "user_id" in data

    token = data["access_token"]
    decoded = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    assert decoded["sub"] == "loginuser@example.com"
    assert decoded["role"] == "ngo"
    assert decoded["user_id"] == data["user_id"]
    assert "exp" in decoded


def test_login_wrong_password(client):
    """Test login with wrong password returns 401 Unauthorized."""
    client.post(
        "/register",
        json={
            "email": "testwrongpass@example.com",
            "password": "correctpassword",
            "role": "donor",
        },
    )

    response = client.post(
        "/login",
        json={"email": "testwrongpass@example.com", "password": "wrongpassword"},
    )
    assert response.status_code == 401
    assert "invalid" in response.json()["detail"].lower()


def test_login_nonexistent_user(client):
    """Test login with unregistered email returns 401 Unauthorized."""
    response = client.post(
        "/login",
        json={"email": "nonexistent@example.com", "password": "password123"},
    )
    assert response.status_code == 401
    assert "invalid" in response.json()["detail"].lower()
