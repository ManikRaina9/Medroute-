import pytest
import jwt
from app.config import settings
from app.models.user import User
from app.auth.security import verify_password


def test_register_donor_success(client, db_session):
    """Test successful donor registration."""
    payload = {
        "email": "donor@example.com",
        "password": "securepassword123",
        "role": "donor",
        "full_name": "Alice Donor",
    }
    response = client.post("/register", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "donor@example.com"
    assert data["role"] == "donor"
    assert data["full_name"] == "Alice Donor"
    assert "id" in data
    assert "password" not in data

    # Verify password in DB is hashed and matches
    db_user = db_session.query(User).filter(User.email == "donor@example.com").first()
    assert db_user is not None
    assert db_user.hashed_password != "securepassword123"
    assert verify_password("securepassword123", db_user.hashed_password)


def test_register_all_valid_roles(client):
    """Test registration with all supported roles (donor, receiver, ngo, admin)."""
    roles = ["donor", "receiver", "ngo", "admin"]
    for role in roles:
        response = client.post(
            "/register",
            json={
                "email": f"{role}@medroute.org",
                "password": "password123",
                "role": role,
                "full_name": f"{role.capitalize()} User",
            },
        )
        assert response.status_code == 201
        assert response.json()["role"] == role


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
    """Test successful login returns JWT token with role and user_id."""
    # Register first
    client.post(
        "/register",
        json={
            "email": "loginuser@example.com",
            "password": "mypassword123",
            "role": "ngo",
            "full_name": "NGO Worker",
        },
    )

    # Login
    response = client.post(
        "/login",
        json={"email": "loginuser@example.com", "password": "mypassword123"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"
    assert data["role"] == "ngo"
    assert "user_id" in data

    # Decode and verify JWT claims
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
