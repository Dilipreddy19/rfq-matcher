"""
api.py
------
Simple REST wrapper around the matching engine.
FastAPI chosen over Flask mainly for the auto-generated /docs page -
makes it easy to test without writing curl commands.

Run: uvicorn api:app --reload
Then open: http://localhost:8000/docs

TODO: add authentication before any real deployment
TODO: add request logging so we can track what descriptions come in
"""

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Optional
import os
from matcher import match, run_batch, RFQ_DATA, AI_FALLBACK_THRESHOLD


app = FastAPI(
    title="RFQ Matching Engine",
    description="Matches messy pipe/fitting descriptions to catalog parts. Uses rules engine first, falls back to Claude AI when confidence is low.",
    version="1.0.0",
)


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------

class MatchRequest(BaseModel):
    description: str

    class Config:
        json_schema_extra = {
            "example": {"description": "4in sch 40 cs pipe a106"}
        }


class MatchResponse(BaseModel):
    original_description: str
    extracted_attributes: dict
    matched_part_number: str
    confidence_score: float
    match_method: str       # rules_engine or ai_fallback
    reasoning: str          # what attributes matched and why
    caveats: Optional[str]  # anything the system wasn't sure about


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health")
def health():
    """quick check that the service is up and AI is configured"""
    return {
        "status": "ok",
        "ai_enabled": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "confidence_threshold": AI_FALLBACK_THRESHOLD,
        "catalog_size": len(RFQ_DATA),
    }


@app.post("/match", response_model=MatchResponse)
def match_single(request: MatchRequest):
    """
    Match one RFQ description to the best catalog part.
    Automatically uses AI fallback if the rules engine isn't confident.
    """
    if not request.description.strip():
        raise HTTPException(status_code=400, detail="description is empty")

    result = match(request.description)

    return MatchResponse(
        original_description=result["original_description"],
        extracted_attributes=result["extracted_attributes"],
        matched_part_number=result["matched_part_number"],
        confidence_score=result["confidence_score"],
        match_method=result["match_method"],
        reasoning=result["reasoning"],
        caveats=result.get("caveats"),
    )


@app.get("/batch")
def match_batch():
    """run all 10 sample RFQs and return results - useful for testing"""
    return run_batch(RFQ_DATA)
