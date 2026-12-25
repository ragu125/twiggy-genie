from __future__ import annotations

import re

from app.core.clock import Clock
from app.core.errors import ConflictError, UnprocessableError
from app.models.catalog import Dish, Restaurant
from app.models.user import UserProfile
from app.services.delivery import check_restaurant_availability

# Canonical allergen tokens actually modeled in dataset/twiggy_genie_v1
SUPPORTED_ALLERGENS: frozenset[str] = frozenset(
    {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
)

ALLERGEN_ALIASES: dict[str, str] = {
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree_nuts": "tree_nut",
    "tree-nut": "tree_nut",
    "tree-nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "nuts": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "walnut": "tree_nut",
    "walnuts": "tree_nut",
    "milk": "dairy",
    "lactose": "dairy",
    "cheese": "dairy",
    "butter": "dairy",
    "ghee": "dairy",
    "cream": "dairy",
    "paneer": "dairy",
    "curd": "dairy",
    "yogurt": "dairy",
    "wheat": "gluten",
    "barley": "gluten",
    "rye": "gluten",
    "maida": "gluten",
    "soya": "soy",
    "soybean": "soy",
    "soybeans": "soy",
    "tofu": "soy",
    "edamame": "soy",
    "eggs": "egg",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
    "shell_fish": "shellfish",
    "shell fish": "shellfish",
}

# Name keyword fallback for unmodeled allergens (e.g., fish is absent from dataset schema)
UNMODELED_ALLERGEN_KEYWORDS: dict[str, re.Pattern[str]] = {
    "fish": re.compile(r"\b(fish|salmon|tuna|cod|mackerel|sardine|pomfret|rohu)\b", re.I),
}

# Stricter diet rank (higher = more restrictive)
DIET_STRICTNESS: dict[str, int] = {
    "nonveg": 0,
    "eggetarian": 1,
    "veg": 2,
    "jain": 3,
}


def normalize_allergen(raw: str) -> str:
    cleaned = raw.strip().lower()
    if cleaned in ALLERGEN_ALIASES:
        return ALLERGEN_ALIASES[cleaned]
    underscore = cleaned.replace("-", "_").replace(" ", "_")
    if underscore in ALLERGEN_ALIASES:
        return ALLERGEN_ALIASES[underscore]
    return underscore


def normalize_allergen_set(values: list[str] | set[str] | None) -> set[str]:
    if not values:
        return set()
    return {normalize_allergen(v) for v in values if v and str(v).strip()}


def resolve_effective_diet(profile_diet: str, request_diet: str | None = None) -> str:
    """Return the stricter diet so a request can narrow, never bypass, profile diet."""
    base = profile_diet.strip().lower()
    if not request_diet:
        return base
    req = request_diet.strip().lower()
    if DIET_STRICTNESS.get(req, -1) > DIET_STRICTNESS.get(base, -1):
        return req
    return base


def resolve_effective_allergens(
    profile_allergens: list[str] | None,
    extra_allergens: list[str] | None = None,
) -> set[str]:
    """Always union profile and request allergens so profile restrictions cannot be bypassed."""
    return normalize_allergen_set(profile_allergens) | normalize_allergen_set(extra_allergens)


def resolve_effective_budget_paise(
    profile_budget_paise: int | None,
    request_budget_paise: int | None = None,
) -> int | None:
    """Return the stricter budget limit when both profile and request limits exist."""
    if profile_budget_paise is not None and request_budget_paise is not None:
        return min(int(profile_budget_paise), int(request_budget_paise))
    if request_budget_paise is not None:
        return int(request_budget_paise)
    if profile_budget_paise is not None:
        return int(profile_budget_paise)
    return None


def check_diet_compatibility(dish: Dish, effective_diet: str) -> tuple[bool, str | None]:
    diet = effective_diet.strip().lower()
    veg_type = dish.veg_type.strip().lower()
    if diet == "nonveg":
        return True, None
    if diet == "eggetarian":
        if veg_type in {"veg", "egg"}:
            return True, None
        return False, f"Dish '{dish.name}' ({dish.id}) is nonveg and violates eggetarian diet."
    if diet == "veg":
        if veg_type == "veg":
            return True, None
        return False, f"Dish '{dish.name}' ({dish.id}) has veg_type='{veg_type}' and violates veg diet."
    if diet == "jain":
        if veg_type == "veg" and dish.jain_friendly:
            return True, None
        return False, f"Dish '{dish.name}' ({dish.id}) is not Jain-friendly."
    return False, f"Unsupported diet profile: {effective_diet!r}."


def check_allergen_compatibility(
    dish: Dish,
    effective_allergens: set[str],
) -> tuple[bool, list[str], dict]:
    """Fail-closed allergen check supporting aliases, missing data, and unmodeled allergens."""
    if not effective_allergens:
        return True, [], {}

    # Missing allergen metadata (None) cannot be treated as safe
    if dish.allergens is None:
        return (
            False,
            ["missing_allergen_data"],
            {
                "dish_id": dish.id,
                "reason": "MISSING_ALLERGEN_DATA",
                "note": "Allergen information is missing and cannot be assumed safe.",
            },
        )

    dish_allergens = normalize_allergen_set(dish.allergens)
    direct_conflicts = sorted(effective_allergens & dish_allergens)
    unsupported = sorted(effective_allergens - SUPPORTED_ALLERGENS)
    keyword_conflicts: list[str] = []

    for allergen in unsupported:
        pattern = UNMODELED_ALLERGEN_KEYWORDS.get(allergen)
        if pattern and pattern.search(dish.name):
            keyword_conflicts.append(allergen)

    if direct_conflicts or keyword_conflicts or unsupported:
        details = {
            "dish_id": dish.id,
            "dish_name": dish.name,
            "direct_conflicts": direct_conflicts,
            "keyword_conflicts": keyword_conflicts,
            "unsupported_allergens": unsupported,
            "supported_dataset_allergens": sorted(SUPPORTED_ALLERGENS),
        }
        codes: list[str] = []
        if direct_conflicts:
            codes.append(f"allergen_conflict:{','.join(direct_conflicts)}")
        if keyword_conflicts:
            codes.append(f"keyword_allergen_conflict:{','.join(keyword_conflicts)}")
        if unsupported:
            codes.append(f"unsupported_allergen:{','.join(unsupported)}")
        return False, codes, details

    return True, [], {}


def evaluate_dish_safety(
    *,
    dish: Dish,
    restaurant: Restaurant,
    profile: UserProfile | None,
    clock: Clock,
    enforce_open_hours: bool,
    extra_allergens: list[str] | None = None,
    request_diet: str | None = None,
    check_availability: bool = True,
) -> list[str]:
    issues: list[str] = []
    if check_availability:
        orderable, reason = check_restaurant_availability(
            restaurant=restaurant,
            clock=clock,
            enforce_open_hours=enforce_open_hours,
        )
        if not orderable and reason:
            issues.append(reason)

    if profile is not None or request_diet:
        eff_diet = resolve_effective_diet(
            profile.diet if profile is not None else "nonveg",
            request_diet,
        )
        diet_ok, _ = check_diet_compatibility(dish, eff_diet)
        if not diet_ok:
            issues.append("DIET_CONFLICT")

    eff_allergens = resolve_effective_allergens(
        profile.allergens if profile is not None else [],
        extra_allergens,
    )
    allergen_ok, _, _ = check_allergen_compatibility(dish, eff_allergens)
    if not allergen_ok:
        issues.append("ALLERGEN_CONFLICT")

    return issues


def enforce_dish_allowed_for_order(
    *,
    dish: Dish,
    restaurant: Restaurant,
    profile: UserProfile,
    clock: Clock,
    enforce_open_hours: bool,
    extra_allergens: list[str] | None = None,
    request_diet: str | None = None,
) -> None:
    """Raise deterministic machine-readable AppError if dish violates any safety rule."""
    orderable, avail_reason = check_restaurant_availability(
        restaurant=restaurant,
        clock=clock,
        enforce_open_hours=enforce_open_hours,
    )
    if not orderable:
        raise ConflictError(
            code="RESTAURANT_CLOSED",
            message=f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently unavailable for orders.",
            details={"restaurant_id": restaurant.id, "reason": avail_reason},
        )

    eff_diet = resolve_effective_diet(profile.diet, request_diet)
    diet_ok, diet_msg = check_diet_compatibility(dish, eff_diet)
    if not diet_ok:
        raise UnprocessableError(
            code="DIET_CONFLICT",
            message=diet_msg or "Dish violates dietary preference.",
            details={
                "dish_id": dish.id,
                "dish_veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "required_diet": eff_diet,
            },
        )

    eff_allergens = resolve_effective_allergens(profile.allergens, extra_allergens)
    allergen_ok, _codes, allergen_details = check_allergen_compatibility(dish, eff_allergens)
    if not allergen_ok:
        if allergen_details.get("unsupported_allergens") and not allergen_details.get("direct_conflicts"):
            msg = (
                f"Cannot verify safety of '{dish.name}' ({dish.id}) for unmodeled allergen(s): "
                f"{', '.join(allergen_details['unsupported_allergens'])}."
            )
        else:
            msg = f"Dish '{dish.name}' ({dish.id}) conflicts with allergen restrictions."
        raise UnprocessableError(
            code="ALLERGEN_CONFLICT",
            message=msg,
            details=allergen_details,
        )


def enforce_budget_allowed(
    *,
    total_paise: int,
    effective_budget_paise: int | None,
) -> None:
    if effective_budget_paise is not None and total_paise > effective_budget_paise:
        raise UnprocessableError(
            code="BUDGET_EXCEEDED",
            message="Order total exceeds the active spending limit.",
            details={
                "total_paise": int(total_paise),
                "budget_paise": int(effective_budget_paise),
                "over_by_paise": int(total_paise - effective_budget_paise),
            },
        )
