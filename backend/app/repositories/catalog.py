from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.catalog import Dish, Restaurant


class CatalogRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def count_restaurants(self) -> int:
        return int(self.db.execute(select(func.count(Restaurant.id))).scalar_one())

    def count_dishes(self) -> int:
        return int(self.db.execute(select(func.count(Dish.id))).scalar_one())

    def get_restaurant(self, restaurant_id: str) -> Restaurant | None:
        return self.db.get(Restaurant, restaurant_id)

    def get_dish(self, dish_id: str) -> Dish | None:
        return self.db.get(Dish, dish_id)

    def upsert_restaurant(self, data: dict) -> Restaurant:
        existing = self.db.get(Restaurant, data["id"])
        if existing is None:
            record = Restaurant(**data)
            self.db.add(record)
            return record
        for key, value in data.items():
            if key != "id":
                setattr(existing, key, value)
        return existing

    def upsert_dish(self, data: dict) -> Dish:
        existing = self.db.get(Dish, data["id"])
        if existing is None:
            record = Dish(**data)
            self.db.add(record)
            return record
        for key, value in data.items():
            if key != "id":
                setattr(existing, key, value)
        return existing
