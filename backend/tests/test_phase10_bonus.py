from __future__ import annotations

from datetime import datetime, timedelta

from app.agent.confirmation_gate import classify_confirmation_reply
from app.core.clock import IST
from app.core.logging import redact_value
from app.services.context import get_meal_context
from app.services.multilingual import detect_language, extract_multilingual_hints


def _eval_headers(client, diet="veg", allergens=None, city="Bengaluru", budget=None):
    body = {"diet": diet, "allergens": allergens or [], "city": city}
    if budget is not None:
        body["budget"] = budget
    r = client.post("/api/eval/token", json=body)
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_multilingual_tanglish_and_hinglish_hints_and_safety():
    h1 = extract_multilingual_hints("Enaku 300 rupees kulla spicy veg food venum")
    assert h1.detected_language == "tanglish"
    assert h1.budget_inr == 300
    assert h1.diet == "veg"
    assert h1.spice_min == 3

    h2 = extract_multilingual_hints("Peanut allergy iruku, safe food suggest pannu")
    assert h2.detected_language == "tanglish"
    assert "peanut" in h2.allergens

    h3 = extract_multilingual_hints("Rendu dosa add pannu")
    assert h3.quantity == 2
    assert h3.intent_hint == "add_to_cart"

    h4 = extract_multilingual_hints("Cart la irukura second item remove pannu")
    assert h4.target_item_index == 2
    assert h4.intent_hint == "remove_item"

    h5 = extract_multilingual_hints("En order enga iruku?")
    assert h5.intent_hint == "track_order"

    h6 = extract_multilingual_hints("Mujhe 300 rupaye ke andar vegetarian khana chahiye")
    assert h6.detected_language == "hinglish"
    assert h6.budget_inr == 300
    assert h6.diet == "veg"

    h7 = extract_multilingual_hints("Do dosa add karo")
    assert h7.quantity == 2
    assert h7.intent_hint == "add_to_cart"

    h8 = extract_multilingual_hints("Mera order kahan hai?")
    assert h8.intent_hint == "track_order"

    assert detect_language("Vanakkam", preferred="ta") == "ta"

    # Casual Tanglish/Hinglish phrases MUST NOT confirm an order!
    for casual in ("seri", "ok pannu", "haan", "theek hai", "sari podu"):
        assert classify_confirmation_reply(casual) != "confirm"


def test_time_context_meal_windows_and_weather_fallback(client, test_clock):
    assert get_meal_context(datetime(2026, 12, 25, 8, 0, tzinfo=IST)).period == "breakfast"
    assert get_meal_context(datetime(2026, 12, 25, 13, 0, tzinfo=IST)).period == "lunch"
    assert get_meal_context(datetime(2026, 12, 25, 17, 0, tzinfo=IST)).period == "evening_snacks"
    assert get_meal_context(datetime(2026, 12, 25, 20, 30, tzinfo=IST)).period == "dinner"
    assert get_meal_context(datetime(2026, 12, 25, 1, 30, tzinfo=IST)).period == "late_night"

    h = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru")
    resp = client.get("/api/context/recommendations", params={"city": "Bengaluru"}, headers=h)
    assert resp.status_code == 200
    data = resp.json()
    assert data["timezone"] == "Asia/Kolkata"
    assert data["weather"]["available"] is False  # external lookup disabled in testing
    assert len(data["chips"]) >= 1


def test_group_invite_privacy_budget_security_and_high_value_checkout(client, test_clock):
    owner_h = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=5000)
    member_h = _eval_headers(client, diet="veg", allergens=["gluten"], city="Bengaluru", budget=5000)
    outsider_h = _eval_headers(client, diet="nonveg", allergens=[], city="Bengaluru", budget=5000)

    # Create group with shared budget ₹1,000
    create = client.post(
        "/api/groups",
        headers=owner_h,
        json={"title": "Team Lunch", "city": "Bengaluru", "shared_budget_inr": 1000, "invite_ttl_minutes": 10},
    )
    assert create.status_code == 201
    g = create.json()
    gid = g["id"]
    invite = g["invite_code"]
    assert invite.startswith("grp_")
    assert redact_value({"invite_code": invite, "msg": invite})["invite_code"] == "[REDACTED]"

    # Invalid invite rejected
    assert client.post("/api/groups/join", headers=member_h, json={"invite_code": "grp_wrong"}).status_code == 400

    # Valid member joins
    joined = client.post("/api/groups/join", headers=member_h, json={"invite_code": invite})
    assert joined.status_code == 200
    # Privacy: raw allergen list ('peanut' / 'gluten') must NOT be exposed to other members
    members_json = str(joined.json()["members"])
    assert "peanut" not in members_json and "gluten" not in members_json

    # Outsider cannot read group (uniform 404)
    assert client.get(f"/api/groups/{gid}", headers=outsider_h).status_code == 404

    # Member with gluten allergy cannot add gluten dish D0003 (Rava Upma contains gluten)
    bad_alg = client.post(
        f"/api/groups/{gid}/items",
        headers=member_h,
        json={"dish_id": "D0003", "quantity": 1, "is_shared": False},
    )
    assert bad_alg.status_code == 422

    # Owner adds D0001 (₹343, no allergens), member adds shared D0005 (Idli Sambar, Jain & allergen-free)
    assert client.post(f"/api/groups/{gid}/items", headers=owner_h, json={"dish_id": "D0001", "quantity": 1, "is_shared": False}).status_code == 200
    assert client.post(f"/api/groups/{gid}/items", headers=member_h, json={"dish_id": "D0005", "quantity": 1, "is_shared": True}).status_code == 200

    # Exceeding shared budget ₹1,000 is rejected
    over = client.post(f"/api/groups/{gid}/items", headers=owner_h, json={"dish_id": "D0001", "quantity": 2})
    assert over.status_code == 422

    # Member cannot preview/checkout (owner-only!)
    assert client.post(f"/api/groups/{gid}/preview", headers=member_h, json={"delivery_address": "Office BLR"}).status_code == 403

    # Owner previews, then item edit invalidates confirmation
    p1 = client.post(f"/api/groups/{gid}/preview", headers=owner_h, json={"delivery_address": "Office BLR"}).json()
    item_id = client.get(f"/api/groups/{gid}", headers=owner_h).json()["items"][0]["id"]
    # Member cannot remove owner's item
    assert client.delete(f"/api/groups/{gid}/items/{item_id}", headers=member_h).status_code == 403
    # Raise shared budget -> invalidates p1
    assert client.patch(f"/api/groups/{gid}/budget", headers=owner_h, json={"shared_budget_inr": 5000}).status_code == 200
    stale = client.post(f"/api/groups/{gid}/place", headers=owner_h, json={"confirmation_id": p1["confirmation_id"]})
    assert stale.status_code == 409

    # Add 5 more D0001 -> total > ₹2,000 -> requires high-value second confirmation!
    assert client.post(f"/api/groups/{gid}/items", headers=owner_h, json={"dish_id": "D0001", "quantity": 5}).status_code == 200
    p_hv = client.post(f"/api/groups/{gid}/preview", headers=owner_h, json={"delivery_address": "Office BLR"}).json()
    assert p_hv["requires_high_value_confirm"] is True
    blocked_hv = client.post(f"/api/groups/{gid}/place", headers=owner_h, json={"confirmation_id": p_hv["confirmation_id"]})
    assert blocked_hv.status_code == 409
    assert blocked_hv.json()["error"]["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"

    assert client.post(
        f"/api/groups/{gid}/confirm-high-value",
        headers=owner_h,
        json={"confirmation_id": p_hv["confirmation_id"], "high_value_challenge": p_hv["high_value_challenge"]},
    ).status_code == 200

    placed = client.post(f"/api/groups/{gid}/place", headers=owner_h, json={"confirmation_id": p_hv["confirmation_id"]})
    assert placed.status_code == 201
    assert placed.json()["payment_settlement"] is False

    # Duplicate checkout blocked
    dup = client.post(f"/api/groups/{gid}/place", headers=owner_h, json={"confirmation_id": p_hv["confirmation_id"]})
    assert dup.status_code == 409

    # Expired invite rejection test on a second group
    g2 = client.post("/api/groups", headers=owner_h, json={"title": "Expired", "invite_ttl_minutes": 5}).json()
    test_clock.set(test_clock.now_ist() + timedelta(minutes=10))
    exp = client.post("/api/groups/join", headers=member_h, json={"invite_code": g2["invite_code"]})
    assert exp.status_code == 410


def test_group_checkout_revalidates_member_profile_changes(client):
    owner_h = _eval_headers(client, diet="veg", allergens=[], city="Bengaluru", budget=5000)
    member_h = _eval_headers(client, diet="veg", allergens=[], city="Bengaluru", budget=5000)

    g = client.post(
        "/api/groups",
        headers=owner_h,
        json={"title": "Revalidation Group", "city": "Bengaluru", "shared_budget_inr": 2000},
    ).json()
    gid = g["id"]
    assert client.post("/api/groups/join", headers=member_h, json={"invite_code": g["invite_code"]}).status_code == 200
    assert client.post(f"/api/groups/{gid}/items", headers=member_h, json={"dish_id": "D0001", "quantity": 1}).status_code == 200

    preview = client.post(f"/api/groups/{gid}/preview", headers=owner_h, json={"delivery_address": "Office BLR"})
    assert preview.status_code == 200
    cid = preview.json()["confirmation_id"]

    # Member switches to jain after preview — D0001 (non-Jain) must block checkout!
    assert client.patch("/api/profile", headers=member_h, json={"diet": "jain"}).status_code == 200
    blocked = client.post(f"/api/groups/{gid}/place", headers=owner_h, json={"confirmation_id": cid})
    assert blocked.status_code == 422
    assert blocked.json()["error"]["code"] == "DIET_CONFLICT"

    # Re-preview must also fail while incompatible dish remains in group cart
    reprev = client.post(f"/api/groups/{gid}/preview", headers=owner_h, json={"delivery_address": "Office BLR"})
    assert reprev.status_code == 422
    assert reprev.json()["error"]["code"] == "DIET_CONFLICT"
