"""
Parametric / Non-Parametric Router
------------------------------------
Passes the user query to an LLM and classifies it as either:
  - "parametric"     → handled by the existing Text2CAD assembly pipeline
  - "non_parametric" → handed off to a separate generation function (TBD)
"""

import os
import sys
import requests

OPENROUTER_KEY   = os.environ.get("OPENROUTER_API_KEY", "")
OPENROUTER_MODEL = "google/gemini-3.1-flash-lite-preview"

ROUTER_SYSTEM_PROMPT = """\
You are a CAD model classifier. Given a natural language description of a 3D object, \
classify it as either "parametric" or "non_parametric".

Rules:
- "parametric": the object is primarily made of well-defined geometric primitives \
(boxes, cylinders, spheres, cones, extrusions, etc.) and can be fully described \
with exact dimensions and boolean operations. Examples: a desk lamp, a hex bolt, \
a phone stand, a gear, a bracket.
- "non_parametric": the object has organic, sculpted, or freeform surfaces that \
cannot be cleanly described with primitives. Examples: a human face, an animal, \
a twisted vase, terrain, a cartoon character.

Respond with ONLY one of these two words, nothing else: parametric, non_parametric\
"""


def classify_query(user_query: str, debug: bool = False) -> str:
    """
    Classify the user query as 'parametric' or 'non_parametric'.
    Returns the classification string.
    """

    if not OPENROUTER_KEY:
        print("[Router] ERROR: OPENROUTER_API_KEY env var not set.")
        sys.exit(1)

    print(f"[Router] Classifying query...")

    try:
        resp = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {OPENROUTER_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": OPENROUTER_MODEL,
                "max_tokens": 5,   # only ever returns one word
                "messages": [
                    {"role": "system", "content": ROUTER_SYSTEM_PROMPT},
                    {"role": "user",   "content": user_query},
                ],
            },
            timeout=30,
        )
        resp.raise_for_status()
    except requests.exceptions.RequestException as e:
        print(f"[Router] ERROR calling OpenRouter: {e}")
        sys.exit(1)

    result = resp.json()["choices"][0]["message"]["content"].strip().lower()

    # Normalise — model might add punctuation or whitespace
    if "non_parametric" in result or "non-parametric" in result or "non" in result:
        classification = "non_parametric"
    elif "parametric" in result:
        classification = "parametric"
    else:
        print(f"[Router] WARNING: Unexpected LLM response '{result}', defaulting to 'parametric'")
        classification = "parametric"

    print(f"[Router] Classification: {classification}")

    if debug:
        print(f"[Router] Raw LLM response: '{result}'")

    return classification