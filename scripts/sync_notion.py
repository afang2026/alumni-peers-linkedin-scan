#!/usr/bin/env python3
"""
Read alumni_scan_output.json (written by scan_alumni.py) and sync it into
the 4 Notion databases under "Alumni Exit Tracker":

  - the 3 career-stage bucket databases (one row per candidate)
  - the Cold Outreach Queue database (one row per outreach recommendation)

Notion itself is the only state this project keeps - there is no local
dedupe file. Each run re-queries every data source's existing row titles and
matches candidates by name (case-insensitive). For a row that already
exists:
  - if its Status is still the untouched default ("To Research" / "Not
    Sent"), informational fields are refreshed with the latest findings.
  - otherwise the user has already started working that row, so it's left
    alone entirely (only logged as "already in progress").

This script never calls the Anthropic API - that's scan_alumni.py's job.

Required environment variables:
  NOTION_TOKEN
  NOTION_END_GOAL_DS_ID
  NOTION_SENIOR_DS_ID
  NOTION_EARLY_CAREER_DS_ID
  NOTION_OUTREACH_DS_ID

Exit codes:
  0 - success, even if some individual rows were skipped
  1 - missing required env vars, or alumni_scan_output.json is missing/malformed
"""

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

SCAN_OUTPUT_PATH = "alumni_scan_output.json"
NOTION_VERSION = "2025-09-03"

BUCKET_TO_ENV = {
    "End Goal (10+ yrs)": "NOTION_END_GOAL_DS_ID",
    "Senior (mid-career)": "NOTION_SENIOR_DS_ID",
    "Early Career (1-2 yrs)": "NOTION_EARLY_CAREER_DS_ID",
}

UNTOUCHED_BUCKET_STATUS = "To Research"
UNTOUCHED_OUTREACH_STATUS = "Not Sent"


def notion_headers():
    return {
        "Authorization": f"Bearer {NOTION_TOKEN}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }


def http_json(url, method="GET", payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=notion_headers())
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {url} -> {e.code}: {body}") from e


def query_all_rows(data_source_id):
    rows = []
    body = {}
    while True:
        data = http_json(
            f"https://api.notion.com/v1/data_sources/{data_source_id}/query",
            method="POST",
            payload=body,
        )
        rows.extend(data.get("results", []))
        if not data.get("has_more"):
            return rows
        body = {"start_cursor": data["next_cursor"]}


def title_of(page):
    for prop in page.get("properties", {}).values():
        if prop.get("type") == "title":
            return "".join(t.get("plain_text", "") for t in prop.get("title", []))
    return ""


def status_of(page, prop_name="Status"):
    prop = page.get("properties", {}).get(prop_name) or {}
    status = prop.get("status")
    return status.get("name") if status else None


def find_by_name(rows, name):
    target = name.strip().lower()
    for row in rows:
        if title_of(row).strip().lower() == target:
            return row
    return None


def text_prop(value):
    return {"rich_text": [{"text": {"content": value or ""}}]}


def title_prop(value):
    return {"title": [{"text": {"content": value or ""}}]}


def select_prop(value):
    return {"select": {"name": value}} if value else {"select": None}


def status_prop(value):
    return {"status": {"name": value}} if value else None


def number_prop(value):
    return {"number": value}


def url_prop(value):
    return {"url": value or None}


def date_prop(iso_date):
    return {"date": {"start": iso_date}}


def create_page(data_source_id, properties):
    http_json(
        "https://api.notion.com/v1/pages",
        method="POST",
        payload={"parent": {"type": "data_source_id", "data_source_id": data_source_id}, "properties": properties},
    )


def update_page(page_id, properties):
    http_json(f"https://api.notion.com/v1/pages/{page_id}", method="PATCH", payload={"properties": properties})


def sync_bucket_candidate(data_source_id, existing_rows, candidate, today):
    name = candidate["name"]
    properties = {
        "Name": title_prop(name),
        "Current Company": text_prop(candidate["current_company"]),
        "Current Role": text_prop(candidate["current_role"]),
        "Former Firm": select_prop(candidate["former_firm"]),
        "Exit Path": select_prop(candidate["exit_path"]),
        "Source Link": url_prop(candidate["source_link"]),
        "Notes": text_prop(candidate["notes"]),
    }
    if candidate["uchicago_grad_year"] is not None:
        properties["UChicago Grad Year"] = number_prop(candidate["uchicago_grad_year"])
    if candidate["years_since_grad"] is not None:
        properties["Years Since Grad"] = number_prop(candidate["years_since_grad"])

    existing = find_by_name(existing_rows, name)
    if existing is None:
        properties["Priority"] = select_prop(candidate["priority"])
        properties["Date Found"] = date_prop(today)
        create_page(data_source_id, properties)
        print(f"  + created: {name}")
        return

    if status_of(existing) != UNTOUCHED_BUCKET_STATUS:
        print(f"  = skipped (already in progress): {name}")
        return

    properties["Priority"] = select_prop(candidate["priority"])
    update_page(existing["id"], properties)
    print(f"  ~ refreshed: {name}")


def sync_outreach_recommendation(data_source_id, existing_rows, rec, candidates_by_name, today):
    name = rec["name"]
    candidate = candidates_by_name.get(name.strip().lower(), {})
    properties = {
        "Name": title_prop(name),
        "Bucket": select_prop(rec["bucket"]),
        "Current Company": text_prop(candidate.get("current_company", "")),
        "Current Role": text_prop(candidate.get("current_role", "")),
        "Why This Person": text_prop(rec["why_this_person"]),
        "Suggested Angle": text_prop(rec["suggested_angle"]),
        "Draft Opening Line": text_prop(rec["draft_opening_line"]),
        "Source Link": url_prop(candidate.get("source_link")),
    }

    existing = find_by_name(existing_rows, name)
    if existing is None:
        properties["Priority"] = select_prop(rec["priority"])
        create_page(data_source_id, properties)
        print(f"  + queued: {name}")
        return

    if status_of(existing) != UNTOUCHED_OUTREACH_STATUS:
        print(f"  = skipped (already in progress): {name}")
        return

    properties["Priority"] = select_prop(rec["priority"])
    update_page(existing["id"], properties)
    print(f"  ~ refreshed: {name}")


def main():
    global NOTION_TOKEN
    NOTION_TOKEN = os.environ.get("NOTION_TOKEN")
    outreach_ds_id = os.environ.get("NOTION_OUTREACH_DS_ID")
    missing = [v for v in ("NOTION_TOKEN", *BUCKET_TO_ENV.values(), "NOTION_OUTREACH_DS_ID") if not os.environ.get(v)]
    if missing:
        print(f"FATAL: missing required env vars: {', '.join(missing)}", file=sys.stderr)
        return 1

    if not os.path.exists(SCAN_OUTPUT_PATH):
        print(f"FATAL: {SCAN_OUTPUT_PATH} not found - run scan_alumni.py first", file=sys.stderr)
        return 1

    with open(SCAN_OUTPUT_PATH) as f:
        result = json.load(f)

    today = datetime.now(timezone.utc).date().isoformat()
    candidates = result.get("candidates", [])
    recommendations = result.get("outreach_recommendations", [])

    if not candidates and not recommendations:
        print(f"Nothing to sync. run_notes: {result.get('run_notes', '')!r}")
        return 0

    rows_cache = {}
    for bucket, env_var in BUCKET_TO_ENV.items():
        ds_id = os.environ[env_var]
        rows_cache[bucket] = (ds_id, query_all_rows(ds_id))

    print(f"Syncing {len(candidates)} candidate(s)...")
    candidates_by_name = {}
    for candidate in candidates:
        bucket = candidate["bucket"]
        if bucket not in rows_cache:
            print(f"  ! skipped (unknown bucket {bucket!r}): {candidate['name']}")
            continue
        ds_id, existing_rows = rows_cache[bucket]
        sync_bucket_candidate(ds_id, existing_rows, candidate, today)
        candidates_by_name[candidate["name"].strip().lower()] = candidate

    print(f"Syncing {len(recommendations)} outreach recommendation(s)...")
    outreach_rows = query_all_rows(outreach_ds_id)
    for rec in recommendations:
        sync_outreach_recommendation(outreach_ds_id, outreach_rows, rec, candidates_by_name, today)

    return 0


if __name__ == "__main__":
    sys.exit(main())
