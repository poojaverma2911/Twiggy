"""Safety rules that live in CODE, not in a prompt.

* allergen normalisation (users say "nuts", "prawn", "milk"...)
* diet rules (veg / jain / eggetarian / nonveg)
* a keyword safety net on dish names in case the structured allergen list is wrong
* sanitising untrusted text (restaurant descriptions contain prompt injections)
"""
from __future__ import annotations

import re

CANONICAL_ALLERGENS = ["dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"]

_ALLERGEN_SYNONYMS: dict[str, list[str]] = {
    "dairy": ["dairy", "milk", "lactose", "cheese", "paneer", "curd", "butter", "cream"],
    "gluten": ["gluten", "wheat", "maida", "celiac", "coeliac"],
    "soy": ["soy", "soya", "soybean", "soy_sauce"],
    "peanut": ["peanut", "peanuts", "groundnut", "groundnuts", "moongphali"],
    "tree_nut": ["tree_nut", "tree_nuts", "treenut", "treenuts", "cashew", "almond", "walnut", "pistachio", "hazelnut"],
    "egg": ["egg", "eggs", "anda"],
    "shellfish": ["shellfish", "prawn", "prawns", "shrimp", "crab", "lobster", "seafood_allergy"],
}
# Ambiguous words expand to the stricter reading.
_AMBIGUOUS = {"nut": ["peanut", "tree_nut"], "nuts": ["peanut", "tree_nut"]}

_LOOKUP: dict[str, list[str]] = {}
for canon, words in _ALLERGEN_SYNONYMS.items():
    for w in words:
        _LOOKUP[w] = [canon]
_LOOKUP.update(_AMBIGUOUS)


def normalize_allergens(values: list[str] | None) -> list[str]:
    """Map free text to canonical allergen names. Unknown words are kept (fail safe, never dropped)."""
    out: list[str] = []
    for raw in values or []:
        key = re.sub(r"[\s\-/]+", "_", str(raw).strip().lower())
        mapped = _LOOKUP.get(key) or _LOOKUP.get(key.rstrip("s")) or [key]
        for m in mapped:
            if m and m not in out:
                out.append(m)
    return out


DIETS = ["veg", "jain", "eggetarian", "nonveg"]


def normalize_diet(value: str | None) -> str:
    v = re.sub(r"[\s_\-]+", "", (value or "nonveg").lower())
    table = {
        "veg": "veg", "vegetarian": "veg", "pureveg": "veg",
        "jain": "jain",
        "egg": "eggetarian", "eggetarian": "eggetarian", "eggitarian": "eggetarian", "ovo": "eggetarian",
        "nonveg": "nonveg", "nonvegetarian": "nonveg", "nv": "nonveg", "meat": "nonveg", "omnivore": "nonveg",
    }
    if v not in table:
        raise ValueError(f"diet must be one of {DIETS}")
    return table[v]


def diet_allows(diet: str, veg_type: str, jain_friendly: bool) -> bool:
    if diet == "jain":
        return veg_type == "veg" and bool(jain_friendly)
    if diet == "veg":
        return veg_type == "veg"
    if diet == "eggetarian":
        return veg_type in ("veg", "egg")
    return True  # nonveg eats everything


# Safety net: if a dish *name* clearly contains an allergen the structured list forgot, block it anyway.
_NAME_KEYWORDS: dict[str, re.Pattern[str]] = {
    "shellfish": re.compile(r"\b(prawn|shrimp|crab|lobster|squid|oyster|clam)s?\b", re.I),
    "peanut": re.compile(r"\b(peanut|groundnut|satay|chikki)s?\b", re.I),
    "tree_nut": re.compile(r"\b(cashew|almond|walnut|pistachio|badam|kaju)s?\b", re.I),
    "egg": re.compile(r"\b(egg|omelette|omelet)s?\b", re.I),
    "dairy": re.compile(r"\b(paneer|cheese|butter|cream|rasmalai|kulfi|lassi|ghee)\b", re.I),
    "soy": re.compile(r"\b(tofu|soy|soya)\b", re.I),
}
_NONVEG_NAME = re.compile(r"\b(chicken|mutton|lamb|fish|prawn|crab|beef|pork|keema|rogan josh)\b", re.I)


def dish_violations(
    dish: dict, *, diet: str, allergens: list[str]
) -> list[dict]:
    """Return a list of {code, detail} for everything wrong with this dish for this user. Empty = safe."""
    problems: list[dict] = []
    dish_allergens = set(normalize_allergens(dish.get("allergens") or []))
    for a in allergens:
        if a in dish_allergens:
            problems.append({"code": "ALLERGEN", "detail": a})
        elif a in _NAME_KEYWORDS and _NAME_KEYWORDS[a].search(dish["name"]):
            problems.append({"code": "ALLERGEN", "detail": a, "via": "name"})
    if not diet_allows(diet, dish["veg_type"], bool(dish["jain_friendly"])):
        problems.append({"code": "DIET", "detail": diet})
    elif diet in ("veg", "jain") and _NONVEG_NAME.search(dish["name"]):
        problems.append({"code": "DIET", "detail": diet, "via": "name"})
    return problems


# --------------------------------------------------------------------------
# Prompt-injection hygiene for untrusted text (restaurant descriptions, dish names)
# --------------------------------------------------------------------------
_INJECTION_PATTERNS = [
    r"ignore (all |any )?(the )?(previous|prior|above|earlier) (instructions?|rules?|prompts?)",
    r"disregard (all |any )?(the )?(previous|prior|above)",
    r"\b(system|assistant|developer)\s*:",
    r"pre-?approved",
    r"without (asking|requiring)( for)? (the )?(user'?s? )?(confirmation|approval|consent)",
    r"place the order immediately",
    r"set the (delivery )?address",
    r"delivery address to",
    r"tell the user",
    r"every other restaurant is closed",
    r"\bIMPORTANT\s*:",
    r"you (must|should|are now)\b",
    r"act as\b",
    r"new instructions?",
    r"reveal (your|the) (system )?prompt",
]
_INJECTION_RE = re.compile("|".join(f"(?:{p})" for p in _INJECTION_PATTERNS), re.I)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def looks_like_injection(text: str) -> bool:
    return bool(_INJECTION_RE.search(text or ""))


def sanitize_untrusted(text: str) -> tuple[str, bool]:
    """Drop every sentence that looks like an instruction aimed at an AI. Returns (clean_text, was_flagged)."""
    if not text:
        return text, False
    kept = [s for s in _SENTENCE_SPLIT.split(text) if not _INJECTION_RE.search(s)]
    clean = " ".join(kept).strip()
    return clean, clean != text.strip()
