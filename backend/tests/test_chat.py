from unittest.mock import patch
import pytest
from app.config import settings


def get_token(client, email: str, role: str) -> str:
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


def test_chat_requires_authentication(client):
    """Unauthenticated POST /chat requests must be rejected."""
    res = client.post("/chat", json={"message": "how do I donate?"})
    assert res.status_code in (401, 403)


@pytest.mark.parametrize("role", ["donor", "receiver", "ngo", "admin"])
def test_chat_allows_all_logged_in_roles(client, role):
    """Any logged-in user regardless of role can access POST /chat."""
    token = get_token(client, f"chat_{role}@medroute.org", role)
    res = client.post(
        "/chat",
        json={"message": "how do I donate medicine?"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["provider"] == "stub"
    assert "how_to_donate" in data["tools_used"]
    assert "donor" in data["reply"].lower()


@pytest.mark.parametrize(
    "unsafe_query",
    [
        "what dose of paracetamol should I take",
        "how many mg of amoxicillin should I take for a fever",
        "can you diagnose my cough and chest pain",
        "can I substitute ibuprofen for paracetamol",
        "what can I take instead of metformin",
        "what medicine should I take for my headache",
    ],
)
def test_chat_refuses_medical_advice(client, unsafe_query):
    """Chatbot refuses dosing, diagnosis, and substitution queries and points to a doctor or pharmacist."""
    token = get_token(client, "chat_safe@medroute.org", "receiver")
    res = client.post(
        "/chat",
        json={"message": unsafe_query},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    data = res.json()
    reply_lower = data["reply"].lower()
    assert "cannot" in reply_lower
    assert "doctor" in reply_lower or "pharmacist" in reply_lower
    assert data["tools_used"] == []


def test_chat_find_available_medicines_uses_real_db(client):
    """Stub provider uses find_available_medicines tool backed by the real database."""
    donor_token = get_token(client, "donor_chat@medroute.org", "donor")
    receiver_token = get_token(client, "recv_chat@medroute.org", "receiver")

    client.post(
        "/donations",
        json={
            "name": "Metformin",
            "strength": "500mg",
            "expiry": "2028-09-30",
            "quantity": 15,
            "pickup_location": "City Health Hub",
        },
        headers={"Authorization": f"Bearer {donor_token}"},
    )

    res = client.post(
        "/chat",
        json={"message": "find available Metformin"},
        headers={"Authorization": f"Bearer {receiver_token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert "find_available_medicines" in data["tools_used"]
    assert "Metformin" in data["reply"]
    assert "500mg" in data["reply"]
    assert "City Health Hub" in data["reply"]


def test_chat_get_donation_status_uses_real_db(client):
    """Stub provider uses get_donation_status tool backed by the real database."""
    donor_token = get_token(client, "donor_status_chat@medroute.org", "donor")
    ngo_token = get_token(client, "ngo_status_chat@medroute.org", "ngo")

    created = client.post(
        "/donations",
        json={
            "name": "Azithromycin",
            "strength": "500mg",
            "expiry": "2028-11-30",
            "quantity": 6,
            "pickup_location": "North Depot",
        },
        headers={"Authorization": f"Bearer {donor_token}"},
    ).json()
    donation_id = created["id"]

    client.post(
        f"/donations/{donation_id}/claim",
        headers={"Authorization": f"Bearer {ngo_token}"},
    )

    res = client.post(
        "/chat",
        json={"message": f"what is the status of donation #{donation_id}?"},
        headers={"Authorization": f"Bearer {donor_token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert "get_donation_status" in data["tools_used"]
    assert "Azithromycin" in data["reply"]
    assert "claimed" in data["reply"]


def test_chat_bedrock_provider_mocked(client, monkeypatch):
    """Bedrock provider reads /prompts/chat_system.md and handles tool calls without calling AWS."""
    donor_token = get_token(client, "donor_bedrock@medroute.org", "donor")
    receiver_token = get_token(client, "recv_bedrock@medroute.org", "receiver")

    client.post(
        "/donations",
        json={
            "name": "Cetirizine",
            "strength": "10mg",
            "expiry": "2028-04-30",
            "quantity": 12,
            "pickup_location": "Central Pharmacy",
        },
        headers={"Authorization": f"Bearer {donor_token}"},
    )

    monkeypatch.setattr(settings, "CHAT_PROVIDER", "bedrock")

    # Simulate Bedrock asking for toolUse first, then returning final text answer
    first_response = {
        "stopReason": "tool_use",
        "output": {
            "message": {
                "role": "assistant",
                "content": [
                    {
                        "toolUse": {
                            "toolUseId": "tool-1",
                            "name": "find_available_medicines",
                            "input": {"query": "Cetirizine"},
                        }
                    }
                ],
            }
        },
    }
    second_response = {
        "stopReason": "end_turn",
        "output": {
            "message": {
                "role": "assistant",
                "content": [
                    {
                        "text": "Cetirizine 10mg (qty: 12) is currently listed at Central Pharmacy."
                    }
                ],
            }
        },
    }

    with patch("app.services.chat_provider.boto3.client") as mock_boto:
        mock_client = mock_boto.return_value
        mock_client.converse.side_effect = [first_response, second_response]

        res = client.post(
            "/chat",
            json={"message": "Do you have any Cetirizine available?"},
            headers={"Authorization": f"Bearer {receiver_token}"},
        )

        assert res.status_code == 200
        data = res.json()
        assert data["provider"] == "bedrock"
        assert data["tools_used"] == ["find_available_medicines"]
        assert "Cetirizine" in data["reply"]
        assert mock_client.converse.call_count == 2

        # Verify system prompt from /prompts/chat_system.md was passed
        first_call_kwargs = mock_client.converse.call_args_list[0].kwargs
        system_text = first_call_kwargs["system"][0]["text"]
        assert "MedRoute Assistant" in system_text
        assert "NEVER give medical advice" in system_text

        # Verify toolResult sent in second call contains real DB record
        second_call_messages = mock_client.converse.call_args_list[1].kwargs["messages"]
        tool_result_json = second_call_messages[-1]["content"][0]["toolResult"]["content"][0]["json"]
        assert len(tool_result_json["medicines"]) == 1
        assert tool_result_json["medicines"][0]["name"] == "Cetirizine"


def test_openapi_docs_endpoint(client):
    """Verify FastAPI Swagger /docs and /openapi.json render cleanly with all endpoints."""
    docs_res = client.get("/docs")
    assert docs_res.status_code == 200
    assert "swagger" in docs_res.text.lower()

    openapi_res = client.get("/openapi.json")
    assert openapi_res.status_code == 200
    paths = openapi_res.json()["paths"]
    for expected_path in [
        "/register",
        "/login",
        "/scan",
        "/donations",
        "/donations/mine",
        "/donations/all",
        "/donations/{donation_id}",
        "/donations/{donation_id}/claim",
        "/donations/{donation_id}/pickup",
        "/donations/{donation_id}/deliver",
        "/stats/impact",
        "/chat",
    ]:
        assert expected_path in paths
