"""Idempotent database seeder for Twiggy Genie restaurants and dishes.

Usage:
    python -m scripts.seed
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base, SessionLocal, engine
from app.models import Dish, Restaurant


def resolve_data_file(filename: str) -> Path:
    """Resolve JSON data file from data/<filename>, falling back to repo root."""
    data_candidate = settings.data_dir / filename
    if data_candidate.exists():
        return data_candidate
    root_candidate = settings.base_dir / filename
    if root_candidate.exists():
        return root_candidate
    raise FileNotFoundError(
        f"Could not find {filename} in {settings.data_dir} or {settings.base_dir}"
    )


def seed_database(db: Session) -> dict[str, int]:
    """Create tables and idempotently seed restaurants and dishes preserving exact IDs."""
    Base.metadata.create_all(bind=db.get_bind())

    restaurants_path = resolve_data_file("restaurants.json")
    dishes_path = resolve_data_file("dishes.json")

    with restaurants_path.open("r", encoding="utf-8") as fh:
        restaurants_data: list[dict] = json.load(fh)
    with dishes_path.open("r", encoding="utf-8") as fh:
        dishes_data: list[dict] = json.load(fh)

    existing_restaurants = {
        r.id: r for r in db.scalars(select(Restaurant)).all()
    }
    inserted_restaurants = 0
    for row in restaurants_data:
        rid = str(row["id"])
        fields = {
            "name": row["name"],
            "city": row["city"],
            "cuisine": row["cuisine"],
            "description": row.get("description", ""),
            "lat": float(row["lat"]),
            "lng": float(row["lng"]),
            "rating": float(row.get("rating", 0.0)),
            "open_hours": row.get("open_hours", ""),
            "is_open": bool(row.get("is_open", True)),
            "price_band": int(row.get("price_band", 2)),
        }
        if rid in existing_restaurants:
            obj = existing_restaurants[rid]
            for key, value in fields.items():
                setattr(obj, key, value)
        else:
            db.add(Restaurant(id=rid, **fields))
            inserted_restaurants += 1

    db.flush()

    existing_dishes = {d.id: d for d in db.scalars(select(Dish)).all()}
    inserted_dishes = 0
    for row in dishes_data:
        did = str(row["id"])
        fields = {
            "restaurant_id": str(row["restaurant_id"]),
            "name": row["name"],
            "veg_type": str(row["veg_type"]).lower(),
            "jain_friendly": bool(row.get("jain_friendly", False)),
            "spice_level": int(row.get("spice_level", 0)),
            "allergens": [str(a).strip().lower() for a in row.get("allergens", [])],
            "price": int(row["price"]),
            "prep_minutes": int(row.get("prep_minutes", 15)),
            "rating": float(row.get("rating", 0.0)),
        }
        if did in existing_dishes:
            obj = existing_dishes[did]
            for key, value in fields.items():
                setattr(obj, key, value)
        else:
            db.add(Dish(id=did, **fields))
            inserted_dishes += 1

    db.commit()

    total_restaurants = db.scalar(select(func.count()).select_from(Restaurant)) or 0
    total_dishes = db.scalar(select(func.count()).select_from(Dish)) or 0

    return {
        "inserted_restaurants": inserted_restaurants,
        "inserted_dishes": inserted_dishes,
        "total_restaurants": int(total_restaurants),
        "total_dishes": int(total_dishes),
    }


def main() -> None:
    """Entry point for `python -m scripts.seed`."""
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        stats = seed_database(db)
    print(
        "Seed complete: "
        f"restaurants={stats['total_restaurants']} (inserted={stats['inserted_restaurants']}), "
        f"dishes={stats['total_dishes']} (inserted={stats['inserted_dishes']})"
    )


if __name__ == "__main__":
    main()
