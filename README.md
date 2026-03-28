# RFQ Matching Engine
built in Python, matches messy pipe/fitting descriptions to a product catalog.

---

## How I approached it

First thing I noticed was the descriptions are really inconsistent - some use abbreviations ("cs", "smls", "sch"), some spell things out, some mix both. So the first problem is just normalization.

I started with a pure rules-based approach: regex to extract attributes, lookup tables to normalize abbreviations, then weighted scoring to find the best catalog match. That got 10/10 on the sample data.

Then I thought about what happens in production with thousands of RFQs coming in. Some descriptions will be way more vague or oddly phrased than these samples. So I added Claude AI as a fallback layer - when the rules engine isn't confident, it sends the description to Claude which can understand it semantically rather than just pattern-matching.

The result is a hybrid: rules engine handles the fast/cheap/common case, AI handles the hard cases.

---

## Results

All 10 matched correctly.

| ID | Description | Matched Part | Confidence | Method |
|----|------------|-------------|-----------|--------|
| 1 | 4 in sch 40 smls cs pipe a106 gr b | PIPE-CS-A106B-S40-4IN | 100% | Rules |
| 2 | 2in Schedule 80 carbon steel Elbow A234 wpb | ELBOW-CS-A234WPB-S80-2IN | 100% | Rules |
| 3 | 6 SCH80 ASTM A403 seamless 304ss Tee | TEE-SS304-A403-S80-6IN-SMLS | 100% | Rules |
| 4 | 3 Inch standard schedule CS pipe A53 | PIPE-CS-A53-S40-3IN | 100% | Rules |
| 5 | 8 in BW tee sch 40 A234 WPB | TEE-CS-A234WPB-S40-8IN | 100% | Rules |
| 6 | 10x6 a234 wpb reducer bw Sch 40 | REDUCER-CS-A234WPB-S40-10L,6S | 100% | Rules |
| 7 | 2 inch 150 lb raised face WN flange A105 | FLANGE-CS-A105-150RF-WN - 2IN | 100% | Rules |
| 8 | 4IN 300# Weld Neck Flange ASTM a105 RF | FLANGE-CS-A105-300RF-WN-4IN | 93.3% | Rules |
| 9 | 6 inch slip on flange 150 LB A105 | FLANGE-CS-A105-150RF-SO-6IN | 93.3% | Rules |
| 10 | 1 inch a106 sch 80 cs PIPE | PIPE-CS-A106B-S80-1IN | 100% | Rules |

Items 8 and 9 score 93.3% because the descriptions don't specify schedule - which is correct for flanges since pressure class is what matters, not schedule.

---

## How the matching works

**Step 1 - Parse the description**

Run 8 extractors on the normalized text:
- size: handles "4 in", "4inch", "4\"", "10x6" (reducer), "four" (word)
- schedule: "sch 40", "schedule 80", "standard" -> 40, "eighty" -> 80
- material: "cs" -> CARBON STEEL, "304ss" -> 304SS
- standard: "a106", "a106b", "astm a234 wpb" etc
- type: "pipe", "tee", "elbow", "ell", "flange", "reducer"
- pressure_class: "150#", "300 lb"
- connection: "bw", "raised face" -> RF, "slip on" -> SO
- seam: "smls", "seamless" -> SEAMLESS

**Step 2 - Score against catalog**

Each matched attribute contributes weighted points:

```
type:           25 pts  (wrong type = definitely wrong part)
size:           25 pts  (wrong size = definitely wrong part)
schedule:       15 pts
material:       15 pts
standard:       10 pts
pressure_class: 10 pts
seam:            5 pts
connection:      5 pts
```

Important: attributes the description *doesn't mention* are skipped, not penalized. "4in cs pipe" shouldn't score badly for not specifying seam type - the buyer just didn't include it.

Also: if the parser only extracted 1-2 attributes total, I cap the confidence score even if those matched perfectly. Matching on just "type=PIPE" isn't really confident.

**Step 3 - AI fallback if needed**

If confidence < 60%, send to Claude API with the full catalog. It understands context and meaning rather than just patterns - handles things like "four inch" (word), weird ordering, missing abbreviations.

The threshold is configurable. 60% felt right after testing.

---

## Running it

```bash
pip install -r requirements.txt

# batch mode
python matcher.py

# API server
uvicorn api:app --reload
# then open http://localhost:8000/docs

# to enable AI fallback
$env:ANTHROPIC_API_KEY="your-key-here"  # PowerShell
# or
export ANTHROPIC_API_KEY="your-key-here"  # Mac/Linux
```

---

## API

POST /match
```json
{"description": "4in sch 40 cs pipe a106"}
```

Returns:
```json
{
  "matched_part_number": "PIPE-CS-A106B-S40-4IN",
  "confidence_score": 100.0,
  "match_method": "rules_engine",
  "reasoning": "Matched on: type, size, schedule, material, standard.",
  "caveats": null
}
```

---

## Tradeoffs and decisions

**Why not just use AI for everything?**
Cost and latency. For a distributor processing hundreds of RFQs a day, an API call on every single one adds up. The rules engine handles the common case instantly for free. AI is for the hard cases.

**Why weighted scoring instead of just counting matches?**
Getting the type wrong (pipe vs flange) is far more disqualifying than getting the seam type wrong. Equal weights would treat them the same.

**Why skip missing attributes instead of penalizing?**
Buyers don't always specify everything. A description that says "4in cs pipe" and doesn't mention seam type isn't wrong - it's just incomplete. Penalizing it would unfairly push the score down.

---

## What I'd improve with more time

- Unit tests for each extractor function (should have done this first honestly)
- Move the lookup dictionaries to a yaml config file so the ops team can update abbreviations without touching code
- Handle fractional sizes like 1.5in, 2.5in
- Vector embeddings for the catalog so semantic search replaces the lookup tables entirely
- Active learning - every confirmed match feeds back to improve the rules
- Bulk API endpoint for processing batches without running the script
