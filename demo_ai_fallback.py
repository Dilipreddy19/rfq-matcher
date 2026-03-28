"""
demo_ai_fallback.py
--------------------
Tests the AI fallback with descriptions that are harder than the sample RFQs.
Written in natural language, unusual ordering, words instead of abbreviations etc.

Set ANTHROPIC_API_KEY first to see the AI layer kick in.
Run: python demo_ai_fallback.py
"""

from matcher import match

# harder descriptions - more natural language, unusual phrasing
# some of these the rules engine handles fine now after fixes,
# but they represent the kind of thing that would trip up a simpler matcher
HARD_CASES = [
    "four inch carbon steel seamless pipe, A106 grade B, standard weight",
    "2\" LR elbow butt weld carbon steel schedule eighty",
    "stainless tee six inch seamless ASTM A403",
    "3 inch CS pipe fifty-three schedule forty",
    "small one inch pipe A106 heavy wall",
    "ten by six inch carbon steel weld reducing fitting",
    "2in 150 pound weld neck raised face carbon flange",
]

print("\nAI Fallback Demo - Hard Cases")
print("=" * 95)
print(f"{'DESCRIPTION':<52}  {'METHOD':<13}  {'CONF':>5}  MATCHED PART")
print("=" * 95)

for desc in HARD_CASES:
    result = match(desc)
    method = "AI" if result["match_method"] == "ai_fallback" else "Rules"
    print(f"{desc[:50]:<52}  {method:<13}  {result['confidence_score']:>4}%  {result['matched_part_number']}")
    if result.get("reasoning"):
        print(f"  -> {result['reasoning']}")
    print()

print("=" * 95)
