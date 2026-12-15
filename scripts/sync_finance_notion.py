#!/usr/bin/env python3
"""
Read finance_inspiration_scan_output.json (written by scan_finance_inspiration.py)
and sync it into the 2 Notion databases under the "Finance Inspiration Guide"
toggle on the Career Exploration Hub page:

  - Experiences (Internships, Programs, Competitions) - one row per experience
  - Posts & Write-ups - one row per post

Notion itself is the only state this project keeps - there is no local
dedupe file. Each run re-queries both data sources' existing row titles and
matches by title (case-insensitive). For a row that already exists:
  - if its Status is still the untouched default ("To Review"), informational
    fields are refreshed with the latest findings.
  - otherwise the user has already started working that row, so it's left
    alone entirely (only logged as "already in progress").

This script never calls the Anthropic API - that's scan_finance_inspiration.py's job.

Required environment variables:
  NOTION_TOKEN
  NOTION_EXPERIENCES_DS_ID
  NOTION_POSTS_DS_ID

Exit codes:
  0 - success, even if some individual rows were skipped
  1 - missing required env vars, or finance_inspiration_scan_output.json is
      missing/malformed
"""

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

SCAN_OUTPUT_PATH = "finance_inspiration_scan_output.json"
NOTION_VERSION = "2025-09-03"

UNTOUCHED_STATUS = "To Review"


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


def status_of(page):
    prop = page.get("properties", {}).get("Status") or {}
    status = prop.get("status")
    return status.get("name") if status else None


def find_by_title(rows, title):
    target = title.strip().lower()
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


def sync_experience(data_source_id, existing_rows, exp, today):
    title = f"{exp['student_name']} — {exp['company_organization']}"
    properties = {
        "Name": title_prop(title),
        "Student Name": text_prop(exp["student_name"]),
        "Company/Organization": text_prop(exp["company_organization"]),
        "Type": select_prop(exp["type"]),
        "Year in School": select_prop(exp["year_in_school"]),
        "Source Link": url_prop(exp["source_link"]),
        "Notes": text_prop(exp["notes"]),
    }

    existing = find_by_title(existing_rows, title)
    if existing is None:
        properties["Priority"] = select_prop(exp["priority"])
        properties["Date Found"] = date_prop(today)
        create_page(data_source_id, properties)
        print(f"  + created: {title}")
        return

    if status_of(existing) != UNTOUCHED_STATUS:
        print(f"  = skipped (already in progress): {title}")
        return

    properties["Priority"] = select_prop(exp["priority"])
    update_page(existing["id"], properties)
    print(f"  ~ refreshed: {title}")


def sync_post(data_source_id, existing_rows, post, today):
    title = post["post_title"]
    properties = {
        "Name": title_prop(title),
        "Author": text_prop(post["author"]),
        "Platform": select_prop(post["platform"]),
        "Year in School (at time of post)": select_prop(post["year_in_school"]),
        "Source Link": url_prop(post["source_link"]),
        "Notes": text_prop(post["notes"]),
    }

    existing = find_by_title(existing_rows, title)
    if existing is None:
        properties["Priority"] = select_prop(post["priority"])
        properties["Date Found"] = date_prop(today)
        create_page(data_source_id, properties)
        print(f"  + created: {title}")
        return

    if status_of(existing) != UNTOUCHED_STATUS:
        print(f"  = skipped (already in progress): {title}")
        return

    properties["Priority"] = select_prop(post["priority"])
    update_page(existing["id"], properties)
    print(f"  ~ refreshed: {title}")


def main():
    global NOTION_TOKEN
    NOTION_TOKEN = os.environ.get("NOTION_TOKEN")
    experiences_ds_id = os.environ.get("NOTION_EXPERIENCES_DS_ID")
    posts_ds_id = os.environ.get("NOTION_POSTS_DS_ID")
    missing = [v for v in ("NOTION_TOKEN", "NOTION_EXPERIENCES_DS_ID", "NOTION_POSTS_DS_ID") if not os.environ.get(v)]
    if missing:
        print(f"FATAL: missing required env vars: {', '.join(missing)}", file=sys.stderr)
        return 1

    if not os.path.exists(SCAN_OUTPUT_PATH):
        print(f"FATAL: {SCAN_OUTPUT_PATH} not found - run scan_finance_inspiration.py first", file=sys.stderr)
        return 1

    with open(SCAN_OUTPUT_PATH) as f:
        result = json.load(f)

    today = datetime.now(timezone.utc).date().isoformat()
    experiences = result.get("experiences", [])
    posts = result.get("posts", [])

    if not experiences and not posts:
        print(f"Nothing to sync. run_notes: {result.get('run_notes', '')!r}")
        return 0

    print(f"Syncing {len(experiences)} experience(s)...")
    existing_experiences = query_all_rows(experiences_ds_id)
    for exp in experiences:
        sync_experience(experiences_ds_id, existing_experiences, exp, today)

    print(f"Syncing {len(posts)} post(s)...")
    existing_posts = query_all_rows(posts_ds_id)
    for post in posts:
        sync_post(posts_ds_id, existing_posts, post, today)

    return 0


if __name__ == "__main__":
    sys.exit(main())
