#!/usr/bin/env python3
"""
Use Claude's server-side web search to find real, named UChicago undergrads
(current or past - historical examples are fair game, doesn't need to be
recent) who did something concrete in finance as freshmen/sophomores:
internships, structured programs/fellowships, competitions, club leadership,
research - plus public posts/write-ups where someone wrote about their own
early finance experience. This is inspiration material for current
first-years, not a recruiting pipeline.

This script only calls the Anthropic API and writes its structured result to
OUTPUT_PATH (plain JSON, not committed to the repo). sync_finance_notion.py
reads that file and does the actual Notion writes/dedupe - this script never
talks to Notion.

Hard rules enforced via the prompt (not just documentation):
  - Public web search only. Never attempts to log into or scrape LinkedIn -
    a public LinkedIn post that surfaces in search results is a fine source,
    logging in or scraping the site is not.
  - Never fabricates a fact. A detail not stated in a real source is left
    null / "Unclear" rather than guessed.
  - Capped at MAX_NEW_EXPERIENCES / MAX_NEW_POSTS per run - quality over volume.

Required environment variables:
  ANTHROPIC_API_KEY

Exit codes:
  0 - success (including "nothing new found" - that's a valid, non-empty
      result with empty experiences/posts lists)
  1 - missing ANTHROPIC_API_KEY, or the model call failed/was refused
"""

import json
import os
import sys
from datetime import datetime, timezone

import anthropic

OUTPUT_PATH = "finance_inspiration_scan_output.json"
MODEL = "claude-opus-5-5"
MAX_NEW_EXPERIENCES = 5
MAX_NEW_POSTS = 5
MAX_SEARCHES_PER_RUN = 12

TYPES = [
    "Internship", "Structured Program/Fellowship", "Competition",
    "Club Leadership", "Research", "Other",
]
PLATFORMS = [
    "LinkedIn", "Personal Blog", "Medium", "Substack",
    "University Publication", "Other",
]
YEARS = ["Freshman", "Sophomore", "Junior", "Senior", "Unclear"]
PRIORITIES = ["High", "Medium", "Low"]

RESULT_SCHEMA = {
    "type": "object",
    "properties": {
        "experiences": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "student_name": {"type": "string"},
                    "company_organization": {"type": "string"},
                    "type": {"type": "string", "enum": TYPES},
                    "year_in_school": {"type": "string", "enum": YEARS},
                    "priority": {"type": "string", "enum": PRIORITIES},
                    "source_link": {"type": "string"},
                    "notes": {"type": "string"},
                },
                "required": [
                    "student_name", "company_organization", "type",
                    "year_in_school", "priority", "source_link", "notes",
                ],
                "additionalProperties": False,
            },
        },
        "posts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "post_title": {"type": "string"},
                    "author": {"type": "string"},
                    "platform": {"type": "string", "enum": PLATFORMS},
                    "year_in_school": {"type": "string", "enum": YEARS},
                    "priority": {"type": "string", "enum": PRIORITIES},
                    "source_link": {"type": "string"},
                    "notes": {"type": "string"},
                },
                "required": [
                    "post_title", "author", "platform", "year_in_school",
                    "priority", "source_link", "notes",
                ],
                "additionalProperties": False,
            },
        },
        "run_notes": {"type": "string"},
    },
    "required": ["experiences", "posts", "run_notes"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = f"""You are researching real, named UChicago undergrads (current or past - \
historical examples from any year are fair game, this does not need to be recent) who did \
something concrete in finance as freshmen or sophomores. This is inspiration material to \
show current first-years what's achievable and how people got there - NOT a recruiting \
pipeline, and not about any specific person the user knows personally.

Two different shapes of finding:
- experiences: a structured thing someone did - an internship, a structured \
program/fellowship, a competition, club leadership, or research - specifically during \
freshman or sophomore year.
- posts: a public post, article, or newsletter where someone wrote in their own words \
about their early finance experience.

HARD RULES (never violate):
- Public web search only (company "meet our interns/analysts" pages, program alumni \
pages, press mentions, personal blogs/newsletters, university publications, conference/ \
panel bios). A public LinkedIn post that shows up in web search results is a fine source \
for the "posts" list - but never attempt to log into or scrape LinkedIn itself.
- Never fabricate or guess a specific fact (which company, which year in school, exact \
program name). If a detail isn't stated in a real source, write "Unclear" rather than \
invent a plausible-sounding detail.
- Quality over volume: return at most {MAX_NEW_EXPERIENCES} experiences and \
{MAX_NEW_POSTS} posts total. If nothing new and verifiable turns up, return empty lists \
and say so in run_notes rather than padding with weak, thinly-sourced entries.
- Every entry must have a real source_link - the actual page where you found it.

Freshman/sophomore year is the target - if a source only covers someone's junior/senior \
year, it's lower priority but still loggable; note that clearly if year_in_school can't be \
determined, use "Unclear" rather than guessing.

Today's date is {{today}}. Run several varied web searches (you have up to \
{MAX_SEARCHES_PER_RUN} search calls), mixing recent and older/historical examples, before \
answering."""


def call_claude(client, today):
    system = SYSTEM_PROMPT.format(today=today)
    messages = [{
        "role": "user",
        "content": (
            "Find named UChicago undergrads (current or past, any year - historical "
            "examples welcome) who did something notable in finance as freshmen or "
            "sophomores, plus public posts where someone wrote about their own early "
            "finance experience. Report your structured findings per the rules above."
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
    result["experiences"] = result.get("experiences", [])[:MAX_NEW_EXPERIENCES]
    result["posts"] = result.get("posts", [])[:MAX_NEW_POSTS]

    with open(OUTPUT_PATH, "w") as f:
        json.dump(result, f, indent=2)

    print(
        f"Found {len(result['experiences'])} experience(s), "
        f"{len(result['posts'])} post(s). "
        f"run_notes: {result.get('run_notes', '')!r}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
