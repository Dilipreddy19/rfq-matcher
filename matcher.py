"""
RFQ Matching Engine
-------------------
Built for First Distributors.

Approach: two-layer hybrid
  1. Rules engine - fast regex + scoring for clean descriptions
  2. Claude AI fallback - for anything the rules engine isn't sure about

Started with pure rules, added AI layer after realizing some descriptions
are too vague/natural-language for regex to handle confidently.

TODO: handle fractional sizes like 1.5in, 2.5in properly
TODO: move lookup dictionaries to external yaml config so non-devs can update them
TODO: add unit tests for each extractor function
"""

import re
import json
import csv
import os
from dataclasses import dataclass, asdict
from typing import Optional
import urllib.request
import urllib.error


# ---------------------------------------------------------------------------
# Catalog & sample RFQ data
# ---------------------------------------------------------------------------

CATALOG = [
    {"part_number": "PIPE-CS-A106B-S40-4IN",        "type": "PIPE",    "size": 4,  "schedule": 40,  "material": "CARBON STEEL", "standard": "A106",     "pressure_class": None, "connection": "SEAMLESS", "seam": "SEAMLESS"},
    {"part_number": "PIPE-CS-A53-S40-3IN",           "type": "PIPE",    "size": 3,  "schedule": 40,  "material": "CARBON STEEL", "standard": "A53",      "pressure_class": None, "connection": "SEAMLESS", "seam": "SEAMLESS"},
    {"part_number": "PIPE-CS-A106B-S80-1IN",         "type": "PIPE",    "size": 1,  "schedule": 80,  "material": "CARBON STEEL", "standard": "A106",     "pressure_class": None, "connection": "SEAMLESS", "seam": "SEAMLESS"},
    {"part_number": "ELBOW-CS-A234WPB-S80-2IN",      "type": "ELBOW",   "size": 2,  "schedule": 80,  "material": "CARBON STEEL", "standard": "A234 WPB", "pressure_class": None, "connection": "BW",       "seam": None},
    {"part_number": "TEE-CS-A234WPB-S40-8IN",        "type": "TEE",     "size": 8,  "schedule": 40,  "material": "CARBON STEEL", "standard": "A234 WPB", "pressure_class": None, "connection": "BW",       "seam": None},
    {"part_number": "TEE-SS304-A403-S80-6IN-SMLS",   "type": "TEE",     "size": 6,  "schedule": 80,  "material": "304SS",        "standard": "A403",     "pressure_class": None, "connection": "BW",       "seam": "SEAMLESS"},
    {"part_number": "REDUCER-CS-A234WPB-S40-10L,6S", "type": "REDUCER", "size": 10, "schedule": 40,  "material": "CARBON STEEL", "standard": "A234 WPB", "pressure_class": None, "connection": "BW",       "seam": None},
    {"part_number": "FLANGE-CS-A105-150RF-WN - 2IN", "type": "FLANGE",  "size": 2,  "schedule": None,"material": "CARBON STEEL", "standard": "A105",     "pressure_class": 150,  "connection": "RF",       "seam": None},
    {"part_number": "FLANGE-CS-A105-300RF-WN-4IN",   "type": "FLANGE",  "size": 4,  "schedule": None,"material": "CARBON STEEL", "standard": "A105",     "pressure_class": 300,  "connection": "RF",       "seam": None},
    {"part_number": "FLANGE-CS-A105-150RF-SO-6IN",   "type": "FLANGE",  "size": 6,  "schedule": None,"material": "CARBON STEEL", "standard": "A105",     "pressure_class": 150,  "connection": "RF",       "seam": None},
]

RFQ_DATA = [
    (1,  "4 in sch 40 smls cs pipe a106 gr b"),
    (2,  "2in Schedule 80 carbon steel Elbow A234 wpb Long Radius"),
    (3,  "6 SCH80 ASTM A403 seamless 304ss Tee"),
    (4,  "3 Inch standard schedule CS pipe A53"),
    (5,  "8 in BW tee sch 40 A234 WPB"),
    (6,  "10x6 a234 wpb reducer bw Sch 40"),
    (7,  "2 inch 150 lb raised face WN flange A105 150#"),
    (8,  "4IN 300# Weld Neck Flange ASTM a105 RF"),
    (9,  "6 inch slip on flange 150 LB A105"),
    (10, "1 inch a106 sch 80 cs PIPE"),
]

# below this confidence % we call Claude AI to double-check
# 60 felt right after testing - high enough to catch genuinely vague descriptions
# without sending everything to the API
AI_FALLBACK_THRESHOLD = 60.0


# ---------------------------------------------------------------------------
# Normalization dictionaries
# These could move to a yaml/config file - hardcoded for now
# ---------------------------------------------------------------------------

MATERIAL_MAP = {
    "cs": "CARBON STEEL",
    "carbon steel": "CARBON STEEL",
    "304ss": "304SS",
    "ss304": "304SS",
    "304 ss": "304SS",
}

STANDARD_MAP = {
    "a106b": "A106", "a106": "A106",
    "a53": "A53",
    "a234wpb": "A234 WPB", "a234 wpb": "A234 WPB", "a234": "A234 WPB",
    "a403": "A403",
    "a105": "A105",
    "astm a106": "A106", "astm a53": "A53",
    "astm a105": "A105", "astm a234": "A234 WPB", "astm a403": "A403",
}

TYPE_MAP = {
    "pipe": "PIPE",
    "elbow": "ELBOW", "ell": "ELBOW",
    "tee": "TEE",
    "reducer": "REDUCER", "reducing": "REDUCER",
    "flange": "FLANGE", "flg": "FLANGE",
}

# "standard" = sch 40 for CS pipe - common industry default
SCHED_MAP = {
    "standard": 40,
    "std": 40,
    "xs": 80,
    "eighty": 80,
    "forty": 40,
}

CONN_MAP = {
    "butt weld": "BW", "bw": "BW",
    "weld neck": "WN", "wn": "WN",
    "slip on": "SO", "so": "SO",
    "raised face": "RF", "rf": "RF",
}

# type + size = 50 pts because wrong type or size = completely wrong part
# schedule/material = 30 pts, rest are tiebreakers
WEIGHTS = {
    "type":           25,
    "size":           25,
    "schedule":       15,
    "material":       15,
    "standard":       10,
    "pressure_class": 10,
    "seam":            5,
    "connection":      5,
}

NUMBER_WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8",
    "nine": "9", "ten": "10",
}


# ---------------------------------------------------------------------------
# Extraction functions
# ---------------------------------------------------------------------------

def _norm(text):
    """lowercase, collapse whitespace, convert number words to digits"""
    t = re.sub(r"\s+", " ", text.lower().strip())
    for word, digit in NUMBER_WORDS.items():
        t = re.sub(rf"\b{word}\b", digit, t)
    return t


def _extract_size(t):
    # reducer sizes like 10x6 - take the larger (inlet) size
    m = re.search(r"(\d+(?:\.\d+)?)\s*[xX]\s*(\d+(?:\.\d+)?)", t)
    if m:
        return float(max(float(m.group(1)), float(m.group(2))))

    for pat in [
        r"(\d+(?:\.\d+)?)\s*(?:in\b|inch(?:es)?\b|\")",
        r"(?:^|\s)(\d+(?:\.\d+)?)(?=\s)",
    ]:
        m = re.search(pat, t)
        if m:
            v = float(m.group(1))
            if 0.25 <= v <= 60:
                return v
    return None


def _extract_schedule(t):
    m = re.search(r"sch(?:edule)?\s*(\d+)", t)
    if m:
        return int(m.group(1))
    for k, v in SCHED_MAP.items():
        if re.search(rf"\b{re.escape(k)}\b", t):
            return v
    return None


def _extract_material(t):
    for k in sorted(MATERIAL_MAP, key=len, reverse=True):
        if k in t:
            return MATERIAL_MAP[k]
    return None


def _extract_standard(t):
    for k in sorted(STANDARD_MAP, key=len, reverse=True):
        if k in t:
            return STANDARD_MAP[k]
    return None


def _extract_type(t):
    for k, v in TYPE_MAP.items():
        if re.search(rf"\b{re.escape(k)}\b", t):
            return v
    return None


def _extract_pressure(t):
    m = re.search(r"(\d+)\s*(?:#|lb\b)", t)
    return int(m.group(1)) if m else None


def _extract_connection(t):
    for k in sorted(CONN_MAP, key=len, reverse=True):
        if k in t:
            return CONN_MAP[k]
    return None


def _extract_seam(t):
    if re.search(r"\bsmls\b|\bseamless\b", t):
        return "SEAMLESS"
    if re.search(r"\bwelded\b|\berw\b", t):
        return "WELDED"
    return None


@dataclass
class ParsedRFQ:
    raw: str
    type: Optional[str] = None
    size: Optional[float] = None
    schedule: Optional[int] = None
    material: Optional[str] = None
    standard: Optional[str] = None
    pressure_class: Optional[int] = None
    connection: Optional[str] = None
    seam: Optional[str] = None

    def to_dict(self):
        d = asdict(self)
        d.pop("raw")
        return {k: v for k, v in d.items() if v is not None}


def parse_description(description: str) -> ParsedRFQ:
    t = _norm(description)
    return ParsedRFQ(
        raw=description,
        type=_extract_type(t),
        size=_extract_size(t),
        schedule=_extract_schedule(t),
        material=_extract_material(t),
        standard=_extract_standard(t),
        pressure_class=_extract_pressure(t),
        connection=_extract_connection(t),
        seam=_extract_seam(t),
    )


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def score_match(parsed: ParsedRFQ, item: dict) -> tuple[float, list[str], list[str]]:
    """
    Score a parsed RFQ against one catalog item.

    Key decision: skip attributes the RFQ doesnt mention rather than
    penalizing them. A short description like "4in cs pipe" shouldnt
    score badly just because it didnt specify seam type.

    Also cap confidence when very few attributes were extracted -
    matching on only 1-2 things isnt really confident even if they match.
    """
    score, possible = 0, 0
    matched, missed = [], []

    checks = {
        "type":           (parsed.type,           item.get("type")),
        "size":           (parsed.size,           item.get("size")),
        "schedule":       (parsed.schedule,       item.get("schedule")),
        "material":       (parsed.material,       item.get("material")),
        "standard":       (parsed.standard,       item.get("standard")),
        "pressure_class": (parsed.pressure_class, item.get("pressure_class")),
        "seam":           (parsed.seam,           item.get("seam")),
        "connection":     (parsed.connection,     item.get("connection")),
    }

    for attr, (rfq_val, cat_val) in checks.items():
        if rfq_val is None:
            continue
        possible += WEIGHTS[attr]
        if rfq_val == cat_val:
            score += WEIGHTS[attr]
            matched.append(attr)
        else:
            missed.append(f"{attr} (got {rfq_val!r}, catalog has {cat_val!r})")

    if possible == 0:
        return 0.0, matched, missed

    raw_score = (score / possible) * 100

    # cap score when too few attributes found
    found_count = len(matched) + len(missed)
    if found_count <= 1:
        raw_score = min(raw_score, 40.0)
    elif found_count == 2:
        raw_score = min(raw_score, 65.0)

    return round(raw_score, 1), matched, missed


def rules_match(parsed: ParsedRFQ) -> tuple[dict, float, list[str], list[str]]:
    """Score all catalog items and return the best one."""
    scored = [(item, *score_match(parsed, item)) for item in CATALOG]
    scored.sort(key=lambda x: x[1], reverse=True)
    best_item, confidence, matched, missed = scored[0]
    return best_item, confidence, matched, missed


# ---------------------------------------------------------------------------
# Claude AI fallback
# ---------------------------------------------------------------------------

CATALOG_TEXT = "\n".join(
    f"- {item['part_number']}: {item['type']}, size={item['size']}in, "
    f"sch={item.get('schedule', 'N/A')}, material={item['material']}, "
    f"standard={item['standard']}, pressure_class={item.get('pressure_class', 'N/A')}, "
    f"connection={item.get('connection', 'N/A')}, seam={item.get('seam', 'N/A')}"
    for item in CATALOG
)

AI_SYSTEM_PROMPT = f"""You are an expert in industrial pipe fittings and materials for oil & gas procurement.

Match the RFQ description to the best part in this catalog:

{CATALOG_TEXT}

Reply with ONLY a JSON object, no markdown:
{{
  "matched_part_number": "exact part number from catalog",
  "confidence_score": 0-100,
  "reasoning": "one sentence explaining the match",
  "matched_on": ["attributes", "that", "matched"],
  "caveats": "any uncertainty or null"
}}"""


def call_claude_api(description: str) -> dict:
    """Call Claude when rules engine isnt confident enough."""
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return {
            "matched_part_number": None,
            "confidence_score": 0,
            "reasoning": "ANTHROPIC_API_KEY not set",
            "matched_on": [],
            "caveats": "set ANTHROPIC_API_KEY to enable AI fallback",
        }

    payload = json.dumps({
        "model": "claude-sonnet-4-5-20250929",
        "max_tokens": 300,
        "system": AI_SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": f'Match this: "{description}"'}],
    }).encode()

    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
            text = data["content"][0]["text"].strip()
            text = re.sub(r"^```json\s*|```$", "", text, flags=re.MULTILINE).strip()
            return json.loads(text)
    except Exception as e:
        # dont crash if AI fails - just use rules result
        return {
            "matched_part_number": None,
            "confidence_score": 0,
            "reasoning": f"AI call failed: {e}",
            "matched_on": [],
            "caveats": str(e),
        }


# ---------------------------------------------------------------------------
# Main match function
# ---------------------------------------------------------------------------

def match(description: str) -> dict:
    """
    Match one description using hybrid approach:
    parse -> score -> if confident return rules result, else call AI
    """
    parsed = parse_description(description)
    best_item, confidence, matched_attrs, missed_attrs = rules_match(parsed)

    if confidence >= AI_FALLBACK_THRESHOLD:
        reasoning = f"Matched on: {', '.join(matched_attrs)}."
        if missed_attrs:
            reasoning += f" Note: {'; '.join(missed_attrs)}."
        return {
            "original_description": description,
            "extracted_attributes": parsed.to_dict(),
            "matched_part_number": best_item["part_number"],
            "confidence_score": confidence,
            "match_method": "rules_engine",
            "reasoning": reasoning,
            "caveats": None,
        }
    else:
        print(f"  Low confidence ({confidence}%) -> escalating to Claude AI...")
        ai_result = call_claude_api(description)
        final_part = ai_result.get("matched_part_number") or best_item["part_number"]
        final_confidence = ai_result.get("confidence_score") or confidence
        return {
            "original_description": description,
            "extracted_attributes": parsed.to_dict(),
            "matched_part_number": final_part,
            "confidence_score": final_confidence,
            "match_method": "ai_fallback",
            "reasoning": ai_result.get("reasoning", "AI matched based on semantic understanding"),
            "caveats": ai_result.get("caveats"),
        }


# ---------------------------------------------------------------------------
# Batch + CSV
# ---------------------------------------------------------------------------

def run_batch(rfq_rows: list) -> list[dict]:
    results = []
    for rfq_id, description in rfq_rows:
        print(f"  Processing #{rfq_id}: {description[:50]}...")
        result = match(description)
        result["id"] = rfq_id
        results.append(result)
    return results


def write_csv(results: list[dict], path: str):
    fieldnames = [
        "id", "original_description", "extracted_attributes",
        "matched_part_number", "confidence_score",
        "match_method", "reasoning", "caveats",
    ]
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            row = dict(r)
            row["extracted_attributes"] = json.dumps(r["extracted_attributes"])
            writer.writerow({k: row.get(k) for k in fieldnames})
    print(f"\nResults written to {path}")


if __name__ == "__main__":
    print("\nRFQ Matching Engine")
    print(f"Threshold: {AI_FALLBACK_THRESHOLD}% | AI: {'enabled' if os.environ.get('ANTHROPIC_API_KEY') else 'disabled (set ANTHROPIC_API_KEY)'}")
    print("=" * 90)

    results = run_batch(RFQ_DATA)

    print(f"\n{'='*90}")
    print(f"{'ID':<4}  {'METHOD':<14}  {'CONF':>5}  {'MATCHED PART':<42}  DESCRIPTION")
    print(f"{'='*90}")
    for r in results:
        method = "AI" if r["match_method"] == "ai_fallback" else "Rules"
        print(f"{r['id']:<4}  {method:<14}  {r['confidence_score']:>4}%  {r['matched_part_number']:<42}  {r['original_description']}")
    print(f"{'='*90}\n")

    write_csv(results, "rfq_results.csv")
