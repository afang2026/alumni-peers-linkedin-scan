#!/usr/bin/env python3
"""
Use Claude's server-side web search to find named UChicago alumni who left
MBB/Prism-type strategy consulting, classify them into the 3 career-stage
buckets, and draft cold-outreach recommendations for the strongest finds.

This script only calls the Anthropic API and writes its structured result to
OUTPUT_PATH (plain JSON, not committed to the repo). sync_notion.py reads
that file and does the actual Notion writes/dedupe - this script never talks
to Notion.

Hard rules enforced via the prompt (not just documentation):
  - Public web search only. Never attempts to log into or scrape LinkedIn.
  - Never fabricates a fact. A detail not stated in a real source is left
    null / "unclear" rather than guessed.
  - Capped at MAX_NEW_CANDIDATES per run - quality over volume.

Required environment variables:
  ANTHROPIC_API_KEY

Exit codes:
  0 - success (including "nothing new found" - that's a valid, non-empty
      result with empty candidate/recommendation lists)
  1 - missing ANTHROPIC_API_KEY, or the model call failed/was refused
"""

import json
import os
import sys
from datetime import datetime, timezone

import anthropic

OUTPUT_PATH = "alumni_scan_output.json"
MODEL = "claude-opus-5-5"
MAX_NEW_CANDIDATES = 5
MAX_SEARCHES_PER_RUN = 12

BUCKETS = ["End Goal (10+ yrs)", "Senior (mid-career)", "Early Career (1-2 yrs)"]
FORMER_FIRMS = [
    "McKinsey", "BCG", "Bain", "Deloitte S&O",
    "Other MBB-adjacent", "Boutique/Prism-type", "Other",
]
EXIT_PATHS = [
    "Corporate Strategy", "Private Equity / VC", "Startup / Founder",
    "Healthcare Operator", "Policy / Nonprofit", "Other",
]
PRIORITIES = ["High", "Medium", "Low"]

RESULT_SCHEMA = {
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "current_company": {"type": "string"},
                    "current_role": {"type": "string"},
                    "former_firm": {"type": "string", "enum": FORMER_FIRMS},
                    "exit_path": {"type": "string", "enum": EXIT_PATHS},
                    "uchicago_grad_year": {"type": ["integer", "null"]},
                    "years_since_grad": {"type": ["integer", "null"]},
                    "bucket": {"type": "string", "enum": BUCKETS},
                    "bucket_confidence": {"type": "string", "enum": ["confirmed", "inferred"]},
                    "priority": {"type": "string", "enum": PRIORITIES},
                    "source_link": {"type": "string"},
                    "notes": {"type": "string"},
                },
                "required": [
                    "name", "current_company", "current_role", "former_firm",
                    "exit_path", "uchicago_grad_year", "years_since_grad",
                    "bucket", "bucket_confidence", "priority", "source_link", "notes",
                ],
                "additionalProperties": False,
            },
        },
        "outreach_recommendations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "bucket": {"type": "string", "enum": BUCKETS},
                    "why_this_person": {"type": "string"},
                    "suggested_angle": {"type": "string"},
                    "draft_opening_line": {"type": "string"},
                    "priority": {"type": "string", "enum": PRIORITIES},
                },
                "required": [
                    "name", "bucket", "why_this_person",
                    "suggested_angle", "draft_opening_line", "priority",
                ],
                "additionalProperties": False,
            },
        },
        "run_notes": {"type": "string"},
    },
    "required": ["candidates", "outreach_recommendations", "run_notes"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = f"""You are researching real, named UChicago alumni who left MBB or \
Prism-type strategy consulting firms, for a personal tracker used to find people for \
exploratory coffee chats about career "exits" - NOT a recruiting tool.

HARD RULES (never violate):
- Public web search only (news articles, press releases, company "leadership"/"team" \
pages, podcast/panel bios, conference speaker bios, university/Booth/GRADUCon alumni \
spotlight pages, interview transcripts). Never attempt to access, log into, or scrape \
LinkedIn or any other gated/authenticated site.
- Never fabricate or guess a specific fact (grad year, exact role, exact firm). If a \
detail isn't stated in a real source, use null (for numbers) or write "unclear" in \
notes - do not invent a plausible-sounding detail.
- Quality over volume: return at most {MAX_NEW_CANDIDATES} candidates total. If \
nothing new and verifiable turns up, return empty lists and say so in run_notes rather \
than padding with weak, thinly-sourced entries.
- Every candidate must have a real source_link - the actual page where you found them.

Bucket classification - primarily by years since UChicago graduation:
- "{BUCKETS[0]}" - 10+ years since graduation.
- "{BUCKETS[1]}" - roughly 3-10 years since graduation.
- "{BUCKETS[2]}" - 1-2 years since graduation.
If the grad year is unknown, infer the bucket from clear seniority language in the \
source (e.g. "Partner", "CEO", "Managing Director" -> End Goal; "recently joined", \
"Associate", "joined last year" -> Early Career) and set bucket_confidence to \
"inferred" (use "confirmed" only when grad year or years-since-exit is explicitly \
stated).

For outreach_recommendations: pick at most 2 of the strongest candidates from THIS \
run - people with enough concrete, specific public detail to write a genuine, \
non-generic email. Ground why_this_person and draft_opening_line only in facts the \
source actually stated; never use templated filler or generic flattery. Keep the \
tone matter-of-fact and skeptical about thin sources.

Today's date is {{today}}. Run several varied web searches (you have up to \
{MAX_SEARCHES_PER_RUN} search calls) across all three career stages before answering."""


def call_claude(client, today):
    system = SYSTEM_PROMPT.format(today=today)
    messages = [{
        "role": "user",
        "content": (
            "Find named UChicago alumni who left McKinsey, BCG, Bain, Deloitte S&O, "
            "or a similar boutique/Prism-type strategy firm, and report your "
            "structured findings per the rules above."
        ),
    }]
    tools = [{
        "type": "web_search_20260318",
        "name": "web_search",
        "max_uses": MAX_SEARCHES_PER_RUN,
    }]

    while True:
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=system,
            messages=messages,
            tools=tools,
            output_config={"format": {"type": "json_schema", "schema": RESULT_SCHEMA}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )

        if response.stop_reason == "refusal":
            category = getattr(response.stop_details, "category", None)
            raise RuntimeError(f"Claude refused this run (category={category!r})")

        if response.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": response.content})
            continue

        return response


def main():
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("FATAL: ANTHROPIC_API_KEY is not set", file=sys.stderr)
        return 1

    today = datetime.now(timezone.utc).date().isoformat()
    client = anthropic.Anthropic(api_key=api_key)

    try:
        response = call_claude(client, today)
    except Exception as exc:
        print(f"FATAL: Claude call failed: {exc}", file=sys.stderr)
        return 1

    text = next((b.text for b in response.content if b.type == "text"), None)
    if not text:
        print(
            f"FATAL: no text block in response "
            f"(stop_reason={response.stop_reason!r}, "
            f"block_types={[b.type for b in response.content]!r})",
            file=sys.stderr,
        )
        return 1

    result = json.loads(text)
    result["candidates"] = result.get("candidates", [])[:MAX_NEW_CANDIDATES]

    with open(OUTPUT_PATH, "w") as f:
        json.dump(result, f, indent=2)

    print(
        f"Found {len(result['candidates'])} candidate(s), "
        f"{len(result.get('outreach_recommendations', []))} outreach recommendation(s). "
        f"run_notes: {result.get('run_notes', '')!r}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
