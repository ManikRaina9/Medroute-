from unittest.mock import patch
import io
import pytest


def get_token(client, email: str, role: str) -> str:
    """Helper to register and login a user and return the JWT access token."""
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
    return login_res.json()["access_token"]


def create_fake_image_bytes() -> bytes:
    """Return dummy JPEG header and bytes for testing."""
    return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00`\x00`\x00\x00\xff\xdb\x00C\x00fakeimagepayload"


def test_scan_donor_success_mocked_textract(client):
    """Test successful POST /scan by a donor with mocked Textract."""
    donor_token = get_token(client, "donor_scan@medroute.org", "donor")
    headers = {"Authorization": f"Bearer {donor_token}"}

    fake_textract_lines = [
        "PARACETAMOL 500mg TABLETS IP",
        "Mfg. Lic. No. 1234",
        "Batch No: B12345",
        "MFG 04/24 EXP 03/27",
    ]

    fake_image = create_fake_image_bytes()
    files = {"file": ("strip.jpg", fake_image, "image/jpeg")}

    with patch("app.routers.scan.extract_text_from_image", return_value=fake_textract_lines) as mock_extract:
        response = client.post("/scan", headers=headers, files=files)

        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "PARACETAMOL"
        assert data["strength"] == "500mg"
        assert data["expiry"] == "2027-03-31"
        assert data["is_expired"] is False
        mock_extract.assert_called_once_with(fake_image)


def test_scan_expired_medicine(client):
    """Test scan detects expired medicine and sets is_expired to True."""
    donor_token = get_token(client, "donor_expired@medroute.org", "donor")
    headers = {"Authorization": f"Bearer {donor_token}"}

    fake_textract_lines = [
        "Amoxicillin 250 mg Capsules",
        "EXP 01/2020",
    ]

    files = {"file": ("expired_strip.png", create_fake_image_bytes(), "image/png")}

    with patch("app.routers.scan.extract_text_from_image", return_value=fake_textract_lines):
        response = client.post("/scan", headers=headers, files=files)
        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "Amoxicillin"
        assert data["strength"] == "250mg"
        assert data["expiry"] == "2020-01-31"
        assert data["is_expired"] is True


def test_scan_unclear_fields_return_not_found(client):
    """Test that when medicine fields are not clearly printed, NOT_FOUND is returned."""
    donor_token = get_token(client, "donor_unclear@medroute.org", "donor")
    headers = {"Authorization": f"Bearer {donor_token}"}

    fake_textract_lines = [
        "Store in a cool dry place",
        "Keep out of reach of children",
    ]

    files = {"file": ("unclear.jpg", create_fake_image_bytes(), "image/jpeg")}

    with patch("app.routers.scan.extract_text_from_image", return_value=fake_textract_lines):
        response = client.post("/scan", headers=headers, files=files)
        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "NOT_FOUND"
        assert data["strength"] == "NOT_FOUND"
        assert data["expiry"] == "NOT_FOUND"
        assert data["is_expired"] is False


def test_scan_boto3_textract_client_mock(client):
    """Verify boto3 Textract client detect_document_text call contract is correctly structured."""
    donor_token = get_token(client, "donor_boto3@medroute.org", "donor")
    headers = {"Authorization": f"Bearer {donor_token}"}

    mock_textract_response = {
        "Blocks": [
            {"BlockType": "PAGE"},
            {"BlockType": "LINE", "Text": "Dolo 650mg Tablets"},
            {"BlockType": "LINE", "Text": "EXP: 12/2028"},
            {"BlockType": "WORD", "Text": "Dolo"},
        ]
    }

    files = {"file": ("dolo.jpg", create_fake_image_bytes(), "image/jpeg")}

    with patch("app.services.textract.boto3.client") as mock_boto:
        mock_client_instance = mock_boto.return_value
        mock_client_instance.detect_document_text.return_value = mock_textract_response

        response = client.post("/scan", headers=headers, files=files)
        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "Dolo"
        assert data["strength"] == "650mg"
        assert data["expiry"] == "2028-12-31"
        assert data["is_expired"] is False
        mock_client_instance.detect_document_text.assert_called_once()


@pytest.mark.parametrize("wrong_role", ["receiver", "ngo", "admin"])
def test_scan_wrong_roles_rejected(client, wrong_role):
    """Test that users with non-donor roles (receiver, ngo, admin) receive 403 Forbidden."""
    token = get_token(client, f"user_{wrong_role}@medroute.org", wrong_role)
    headers = {"Authorization": f"Bearer {token}"}

    files = {"file": ("strip.jpg", create_fake_image_bytes(), "image/jpeg")}

    with patch("app.routers.scan.extract_text_from_image") as mock_extract:
        response = client.post("/scan", headers=headers, files=files)
        assert response.status_code == 403
        assert "operation not permitted" in response.json()["detail"].lower()
        mock_extract.assert_not_called()


def test_scan_unauthenticated_rejected(client):
    """Test that unauthenticated requests to POST /scan are rejected."""
    files = {"file": ("strip.jpg", create_fake_image_bytes(), "image/jpeg")}
    response = client.post("/scan", files=files)
    assert response.status_code in [401, 403]


def test_scan_invalid_file_type_rejected(client):
    """Test that non-image file uploads are rejected with 400 Bad Request."""
    donor_token = get_token(client, "donor_filetype@medroute.org", "donor")
    headers = {"Authorization": f"Bearer {donor_token}"}

    files = {"file": ("document.txt", b"plain text content", "text/plain")}

    response = client.post("/scan", headers=headers, files=files)
    assert response.status_code == 400
    assert "must be an image" in response.json()["detail"].lower()


def test_scan_empty_file_rejected(client):
    """Test that empty file uploads are rejected with 400 Bad Request."""
    donor_token = get_token(client, "donor_empty@medroute.org", "donor")
    headers = {"Authorization": f"Bearer {donor_token}"}

    files = {"file": ("empty.jpg", b"", "image/jpeg")}

    response = client.post("/scan", headers=headers, files=files)
    assert response.status_code == 400
    assert "empty" in response.json()["detail"].lower()


def test_scan_textract_error_handled(client):
    """Test that errors from AWS Textract return 502 Bad Gateway."""
    donor_token = get_token(client, "donor_error@medroute.org", "donor")
    headers = {"Authorization": f"Bearer {donor_token}"}

    files = {"file": ("strip.jpg", create_fake_image_bytes(), "image/jpeg")}

    with patch("app.routers.scan.extract_text_from_image", side_effect=RuntimeError("Textract unreachable")):
        response = client.post("/scan", headers=headers, files=files)
        assert response.status_code == 502
        assert "failed" in response.json()["detail"].lower()
