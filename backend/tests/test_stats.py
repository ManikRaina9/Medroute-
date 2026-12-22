from datetime import datetime, timezone
from app.models.medicine import Medicine
from app.models.donation import Donation, DonationStatus
from app.models.status_history import StatusHistory
from app.seed_admin import seed_admin_user


def get_token(client, db_session, email: str, role: str, verified: bool = True) -> tuple[str, int]:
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
            json={"email": email, "password": "password123", "full_name": "Stats NGO"},
        )
        if verified:
            admin = seed_admin_user(
                db_session, email="stats_helper_admin@medroute.gov", password="password123"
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


def test_stats_impact_role_enforcement(client, db_session):
    """Only admin and ngo can access GET /stats/impact; donor, receiver, and unauth rejected."""
    donor_token, _ = get_token(client, db_session, "donor_stats@medroute.org", "donor")
    receiver_token, _ = get_token(client, db_session, "recv_stats@medroute.org", "receiver")
    ngo_token, _ = get_token(client, db_session, "ngo_stats@medroute.org", "ngo")
    admin_token, _ = get_token(client, db_session, "admin_stats@medroute.org", "admin")

    assert client.get("/stats/impact").status_code in (401, 403)
    assert client.get("/stats/impact", headers={"Authorization": f"Bearer {donor_token}"}).status_code == 403
    assert client.get("/stats/impact", headers={"Authorization": f"Bearer {receiver_token}"}).status_code == 403

    assert client.get("/stats/impact", headers={"Authorization": f"Bearer {ngo_token}"}).status_code == 200
    assert client.get("/stats/impact", headers={"Authorization": f"Bearer {admin_token}"}).status_code == 200


def test_stats_impact_real_counts(client, db_session):
    """Verify GET /stats/impact computes real counts from the database."""
    donor_token, donor_id = get_token(client, db_session, "donor_s@medroute.org", "donor")
    ngo_token, ngo_id = get_token(client, db_session, "ngo_s@medroute.org", "ngo", verified=True)
    admin_token, _ = get_token(client, db_session, "admin_s@medroute.org", "admin")

    # 1. Listed unexpired donation (via API)
    res1 = client.post(
        "/donations",
        json={
            "name": "Paracetamol",
            "strength": "500mg",
            "expiry": "2028-12-31",
            "quantity": 10,
            "pickup_location": "Clinic A",
        },
        headers={"Authorization": f"Bearer {donor_token}"},
    )
    assert res1.status_code == 201

    # 2. Claimed donation (via API)
    res2 = client.post(
        "/donations",
        json={
            "name": "Ibuprofen",
            "strength": "400mg",
            "expiry": "2028-10-31",
            "quantity": 4,
            "pickup_location": "Clinic B",
        },
        headers={"Authorization": f"Bearer {donor_token}"},
    )
    d2_id = res2.json()["id"]
    assert client.post(f"/donations/{d2_id}/claim", headers={"Authorization": f"Bearer {ngo_token}"}).status_code == 200

    # 3. Delivered before expiry (via API, quantity = 5)
    res3 = client.post(
        "/donations",
        json={
            "name": "Amoxicillin",
            "strength": "250mg",
            "expiry": "2029-05-31",
            "quantity": 5,
            "pickup_location": "Clinic C",
        },
        headers={"Authorization": f"Bearer {donor_token}"},
    )
    d3_id = res3.json()["id"]
    assert client.post(f"/donations/{d3_id}/claim", headers={"Authorization": f"Bearer {ngo_token}"}).status_code == 200
    assert client.post(f"/donations/{d3_id}/pickup", headers={"Authorization": f"Bearer {ngo_token}"}).status_code == 200
    assert client.post(f"/donations/{d3_id}/deliver", headers={"Authorization": f"Bearer {ngo_token}"}).status_code == 200

    # 4. Seed a donation that was delivered AFTER expiry (quantity = 3; counted in delivered, NOT units_delivered_before_expiry)
    past_med = Medicine(name="OldMed", strength="100mg", expiry="2020-01-31")
    db_session.add(past_med)
    db_session.flush()
    late_delivered = Donation(
        donor_id=donor_id,
        medicine_id=past_med.id,
        quantity=3,
        status=DonationStatus.DELIVERED.value,
        claimed_by_id=ngo_id,
        pickup_location="Clinic D",
    )
    db_session.add(late_delivered)
    db_session.flush()
    db_session.add(
        StatusHistory(
            donation_id=late_delivered.id,
            from_status=DonationStatus.PICKED_UP.value,
            to_status=DonationStatus.DELIVERED.value,
            changed_by_id=ngo_id,
            changed_at=datetime.now(timezone.utc),
        )
    )

    # 5. Seed an unclaimed donation that stayed 'listed' past its expiry date
    expired_listed_med = Medicine(name="ExpiredListed", strength="50mg", expiry="2021-06-30")
    db_session.add(expired_listed_med)
    db_session.flush()
    db_session.add(
        Donation(
            donor_id=donor_id,
            medicine_id=expired_listed_med.id,
            quantity=8,
            status=DonationStatus.LISTED.value,
            pickup_location="Clinic E",
        )
    )

    # 6. Seed an unclaimed donation with explicit 'expired' status
    expired_status_med = Medicine(name="ExpiredExplicit", strength="10mg", expiry="2022-03-31")
    db_session.add(expired_status_med)
    db_session.flush()
    db_session.add(
        Donation(
            donor_id=donor_id,
            medicine_id=expired_status_med.id,
            quantity=12,
            status=DonationStatus.EXPIRED.value,
            pickup_location="Clinic F",
        )
    )
    db_session.commit()

    stats_res = client.get("/stats/impact", headers={"Authorization": f"Bearer {admin_token}"})
    assert stats_res.status_code == 200
    stats = stats_res.json()

    assert stats["total_donations"] == 6
    assert stats["claimed"] == 3
    assert stats["delivered"] == 2
    assert stats["expired_unclaimed"] == 2
    assert stats["units_delivered_before_expiry"] == 5
