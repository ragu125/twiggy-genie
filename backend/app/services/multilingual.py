"""Generalizable multilingual normalization for English, Tamil/Tanglish, and Hindi/Hinglish.

Strictly preserves backend safety: never weakens dietary/allergen constraints and
never treats casual phrases as order confirmation authorization.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

SupportedLanguage = Literal["auto", "en", "ta", "tanglish", "hi", "hinglish"]

_NUMBER_WORDS: dict[str, int] = {
    # English
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    # Tanglish
    "onnu": 1, "oru": 1, "rendu": 2, "irandu": 2, "moonu": 3, "naalu": 4, "anju": 5,
    # Hinglish
    "ek": 1, "do": 2, "teen": 3, "chaar": 4, "char": 4, "paanch": 5, "panch": 5,
}

_ALLERGEN_TERMS: dict[str, str] = {
    "peanut": "peanut", "peanuts": "peanut", "verkadalai": "peanut", "moongphali": "peanut", "singdana": "peanut",
    "dairy": "dairy", "milk": "dairy", "paal": "dairy", "doodh": "dairy", "butter": "dairy", "ghee": "dairy",
    "gluten": "gluten", "wheat": "gluten", "gothumai": "gluten", "gehu": "gluten",
    "egg": "egg", "eggs": "egg", "muttai": "egg", "anda": "egg",
    "soy": "soy", "soya": "soy",
    "shellfish": "shellfish", "prawn": "shellfish", "prawns": "shellfish", "eral": "shellfish", "jhinga": "shellfish",
    "tree_nut": "tree_nut", "nut": "tree_nut", "nuts": "tree_nut", "badam": "tree_nut", "cashew": "tree_nut",
}

_TANGLISH_MARKERS = re.compile(
    r"\b(enaku|venum|kulla|iruku|pannu|sollu|enga|irukura|konjam|rendu|moonu|saivam|asaivam|saapadu|vendaam|kudunga)\b",
    re.I,
)
_HINGLISH_MARKERS = re.compile(
    r"\b(mujhe|chahiye|rupaye|andar|hai|karo|mera|kahan|hatao|sasta|khana|nahi|shakahari|dijiye|batao|bhejo|kitna)\b",
    re.I,
)
_TAMIL_SCRIPT = re.compile(r"[\u0B80-\u0BFF]")
_DEVANAGARI_SCRIPT = re.compile(r"[\u0900-\u097F]")


@dataclass
class MultilingualHints:
    detected_language: str = "en"
    diet: str | None = None
    jain_only: bool = False
    allergens: list[str] = field(default_factory=list)
    budget_inr: int | None = None
    quantity: int | None = None
    spice_min: int | None = None
    wants_cheaper: bool = False
    intent_hint: str | None = None
    target_item_index: int | None = None


def detect_language(text: str, preferred: str = "auto") -> str:
    pref = (preferred or "auto").strip().lower()
    if pref != "auto" and pref in ("en", "ta", "tanglish", "hi", "hinglish"):
        return pref
    if _TAMIL_SCRIPT.search(text):
        return "ta"
    if _DEVANAGARI_SCRIPT.search(text):
        return "hi"
    if _TANGLISH_MARKERS.search(text):
        return "tanglish"
    if _HINGLISH_MARKERS.search(text):
        return "hinglish"
    return "en"


def extract_multilingual_hints(text: str, preferred_language: str = "auto") -> MultilingualHints:
    low = text.lower().strip()
    hints = MultilingualHints(detected_language=detect_language(text, preferred_language))

    # Budget patterns: "300 rupees kulla", "300 rupaye ke andar", "under 300", "₹300"
    m_budget = re.search(
        r"(?:under|below|max|within|<=?|₹|rs\.?)\s*(\d{2,5})|(\d{2,5})\s*(?:rupees?|rupaye|rs\.?|inr)?\s*(?:kulla|ullae?|ke andar|andar|tak|mein)",
        low,
    )
    if m_budget:
        val = m_budget.group(1) or m_budget.group(2)
        if val:
            hints.budget_inr = int(val)

    # Diet detection
    if re.search(r"\b(jain)\b", low):
        hints.diet = "jain"
        hints.jain_only = True
    elif re.search(r"\b(non[- ]?veg|asaivam|mansahari|chicken|mutton|fish|prawn)\b", low):
        hints.diet = "nonveg"
    elif re.search(r"\b(egg(?:etarian)?)\b", low):
        hints.diet = "eggetarian"
    elif re.search(r"\b(veg|vegetarian|saivam|shakahari)\b", low):
        hints.diet = "veg"

    # Allergen detection (never assumes unknown allergen is safe!)
    if re.search(r"\b(allerg\w*|no |without |illama|bina )\b", low):
        found: list[str] = []
        for token, canonical in _ALLERGEN_TERMS.items():
            if re.search(rf"\b{re.escape(token)}\b", low) and canonical not in found:
                found.append(canonical)
        hints.allergens = found

    # Quantity words
    m_num = re.search(r"\b(one|two|three|four|five|onnu|oru|rendu|irandu|moonu|naalu|anju|ek|do|teen|chaar|char|paanch|panch)\b", low)
    if m_num:
        hints.quantity = _NUMBER_WORDS.get(m_num.group(1))

    # Spice
    if re.search(r"\b(spicy|kaaram|karam|teekha|tikha|mirchi|hot)\b", low):
        hints.spice_min = 3

    # Cheaper preference
    if re.search(r"\b(cheaper|sasta|saste|kam price|low price|budget friendly)\b", low):
        hints.wants_cheaper = True

    # Ordinal target item ("second item remove pannu", "2nd item hatao")
    if re.search(r"\b(second|2nd|rendavathu|doosra|dusra)\b", low):
        hints.target_item_index = 2
    elif re.search(r"\b(first|1st|mudhal|pehla)\b", low):
        hints.target_item_index = 1

    # Intent hints (confirmation is intentionally NOT inferred from casual phrases!)
    if re.search(r"(order\s+enga\s+iruku|order\s+kahan\s+hai|where\s+is\s+my\s+order|track\s+(my\s+)?order)", low):
        hints.intent_hint = "track_order"
    elif re.search(r"(remove\s+pannu|hatao|delete\s+pannu|nikalo)", low):
        hints.intent_hint = "remove_item"
    elif re.search(r"(add\s+pannu|add\s+karo|podu|daalo)", low):
        hints.intent_hint = "add_to_cart"
    elif re.search(r"(cancel\s+pannu|cancel\s+karo|radd\s+karo)", low):
        hints.intent_hint = "cancel_order"

    return hints


def localized_language_instruction(preferred_language: str, detected: str) -> str:
    target = detected if preferred_language == "auto" else preferred_language
    mapping = {
        "en": "Respond in clear, concise English.",
        "ta": "Respond politely in Tamil (keeping dish IDs, prices in INR, and confirmation prompts clear).",
        "tanglish": "Respond in friendly Tanglish (Tamil written in English script), keeping dish IDs, allergens, and INR prices exact.",
        "hi": "Respond politely in Hindi (keeping dish IDs, prices in INR, and confirmation prompts clear).",
        "hinglish": "Respond in friendly Hinglish (Hindi written in English script), keeping dish IDs, allergens, and INR prices exact.",
    }
    return mapping.get(target, mapping["en"])
