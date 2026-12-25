from __future__ import annotations

from sqlalchemy import select

from app.models.catalog import Dish, Restaurant


def _eval_headers(client, diet="nonveg", allergens=None, city="Bengaluru", budget=None):
    body = {"diet": diet, "allergens": allergens or [], "city": city}
    if budget is not None:
        body["budget"] = budget
    resp = client.post("/api/eval/token", json=body)
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def test_cart_crud_versioning_and_safe_replacement(client):
    headers = _eval_headers(client, diet="veg", allergens=[], city="Bengaluru", budget=2000)

    c0 = client.get("/api/cart", headers=headers).json()
    assert c0["cart_version"] == 1
    assert c0["items"] == []

    # Add D0001 (Mysore Masala Dosa, R001, veg, INR 343)
    c1 = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 1})
    assert c1.status_code == 200
    body1 = c1.json()
    assert body1["cart_version"] == 2
    assert body1["restaurant_id"] == "R001"
    assert body1["items"][0]["dish_id"] == "D0001"
    assert body1["pricing"]["subtotal_paise"] == 34300
    assert body1["pricing"]["remaining_budget_paise"] == 200000 - body1["pricing"]["total_paise"]

    # Increase quantity to 2
    c2 = client.patch("/api/cart/items/D0001", headers=headers, json={"quantity": 2})
    assert c2.status_code == 200
    assert c2.json()["items"][0]["quantity"] == 2
    assert c2.json()["pricing"]["subtotal_paise"] == 68600
    # Free delivery above INR 500
    assert c2.json()["pricing"]["delivery_fee_paise"] == 0

    # Safe replacement with INVALID dish (nonveg D0002) must fail and leave cart unchanged
    bad_rep = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": "D0002", "quantity": 1, "replace_dish_id": "D0001"},
    )
    assert bad_rep.status_code == 422
    assert bad_rep.json()["error"]["code"] == "DIET_CONFLICT"
    still = client.get("/api/cart", headers=headers).json()
    assert still["items"][0]["dish_id"] == "D0001"
    assert still["items"][0]["quantity"] == 2

    # Safe replacement with VALID veg dish (D0005 Idli Sambar)
    good_rep = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": "D0005", "quantity": 1, "replace_dish_id": "D0001"},
    )
    assert good_rep.status_code == 200
    assert [it["dish_id"] for it in good_rep.json()["items"]] == ["D0005"]

    # Quantity 0 removes item
    rm = client.patch("/api/cart/items/D0005", headers=headers, json={"quantity": 0})
    assert rm.status_code == 200
    assert rm.json()["items"] == []
    assert rm.json()["restaurant_id"] is None


def test_single_restaurant_conflict_does_not_silently_clear_cart(client):
    headers = _eval_headers(client, diet="nonveg", city="Bengaluru")
    assert client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 1}).status_code == 200

    # D0026 belongs to R002 (different restaurant)
    conflict = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0026", "quantity": 1})
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "CART_RESTAURANT_CONFLICT"

    # Existing cart remains untouched
    cart = client.get("/api/cart", headers=headers).json()
    assert cart["restaurant_id"] == "R001"
    assert [it["dish_id"] for it in cart["items"]] == ["D0001"]


def test_guardrails_block_diet_allergen_and_closed_restaurant_mutations(client, db_session):
    # Closed restaurant R013
    r013_dish = db_session.execute(select(Dish).where(Dish.restaurant_id == "R013")).scalars().first()
    assert r013_dish is not None
    h_open = _eval_headers(client, diet="nonveg", city="Bengaluru")
    closed = client.post("/api/cart/items", headers=h_open, json={"dish_id": r013_dish.id, "quantity": 1})
    assert closed.status_code == 409
    assert closed.json()["error"]["code"] == "RESTAURANT_CLOSED"

    # Veg user cannot add Chocolate Brownie (veg_type="egg")
    brownie = db_session.execute(select(Dish).where(Dish.name.like("Chocolate Brownie%"))).scalars().first()
    assert brownie is not None
    h_veg = _eval_headers(client, diet="veg", city="Bengaluru")
    b_resp = client.post("/api/cart/items", headers=h_veg, json={"dish_id": brownie.id, "quantity": 1})
    assert b_resp.status_code == 422
    assert b_resp.json()["error"]["code"] == "DIET_CONFLICT"

    # Jain user cannot add D0001 (veg, jain_friendly=False)
    h_jain = _eval_headers(client, diet="jain", city="Bengaluru")
    j_resp = client.post("/api/cart/items", headers=h_jain, json={"dish_id": "D0001", "quantity": 1})
    assert j_resp.status_code == 422
    assert j_resp.json()["error"]["code"] == "DIET_CONFLICT"

    # Egg-allergic nonveg user cannot add Chicken Kathi Roll (nonveg with egg allergen)
    kathi = (
        db_session.execute(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Dish.name.like("Chicken Kathi Roll%"), Restaurant.is_open.is_(True))
        )
        .scalars()
        .first()
    )
    assert kathi is not None
    h_egg = _eval_headers(client, diet="nonveg", allergens=["eggs"], city="Bengaluru")
    e_resp = client.post("/api/cart/items", headers=h_egg, json={"dish_id": kathi.id, "quantity": 1})
    assert e_resp.status_code == 422
    assert e_resp.json()["error"]["code"] == "ALLERGEN_CONFLICT"

    # Peanut-allergic user (alias "peanuts") cannot add D0010 (Lemon Rice, allergen=["peanut"])
    h_peanut = _eval_headers(client, diet="jain", allergens=["peanuts"], city="Bengaluru")
    p_resp = client.post("/api/cart/items", headers=h_peanut, json={"dish_id": "D0010", "quantity": 1})
    assert p_resp.status_code == 422
    assert p_resp.json()["error"]["code"] == "ALLERGEN_CONFLICT"

    # Eggetarian user CAN add egg dish but NOT nonveg dish
    h_eggetarian = _eval_headers(client, diet="eggetarian", city="Bengaluru")
    assert client.post("/api/cart/items", headers=h_eggetarian, json={"dish_id": "D0002", "quantity": 1}).status_code == 422


def test_budget_enforced_and_cannot_be_silently_raised_by_preview(client):
    # Profile budget = INR 300; D0001 subtotal = INR 343 -> preview must fail BUDGET_EXCEEDED
    headers = _eval_headers(client, diet="veg", city="Bengaluru", budget=300)
    assert client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 1}).status_code == 200

    # Even if request asks max_budget=999, profile budget (300) is stricter and still enforced!
    preview = client.post("/api/orders/preview", headers=headers, json={"max_budget": 999})
    assert preview.status_code == 422
    assert preview.json()["error"]["code"] == "BUDGET_EXCEEDED"


def test_cross_user_cart_isolation_and_quantity_limits(client):
    h1 = _eval_headers(client, diet="veg", city="Bengaluru")
    h2 = _eval_headers(client, diet="veg", city="Bengaluru")

    assert client.post("/api/cart/items", headers=h1, json={"dish_id": "D0001", "quantity": 1}).status_code == 200
    assert client.get("/api/cart", headers=h2).json()["items"] == []

    too_many = client.post("/api/cart/items", headers=h1, json={"dish_id": "D0001", "quantity": 51})
    assert too_many.status_code == 422
    assert client.get("/api/cart", headers=h1).json()["items"][0]["quantity"] == 1
