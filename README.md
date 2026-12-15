# Alumni Exit Tracker - daily scan

Runs entirely on GitHub Actions, independent of any local machine or folder
path. Every day it uses Claude (with web search) to find named UChicago
alumni who left MBB/Prism-type strategy consulting, sorts them into 3
career-stage buckets, and queues the best cold-outreach candidates - all
written directly into the [Alumni Exit Tracker](https://app.notion.com/p/4270a08adfd981adbc72c1110c80bb60)
Notion page. No LinkedIn access, no scraping - public web search only.

This replaces an earlier version of this automation that ran as a local
Claude Code scheduled task. That task broke silently whenever the local
project folder got renamed or moved - running it on GitHub instead means it
no longer depends on this computer's folder structure at all.

## How it works

- `scripts/scan_alumni.py` calls the Anthropic API (Claude Opus 5.5, with
  the server-side web search tool) and writes structured findings to
  `alumni_scan_output.json` (not committed - purely a handoff file between
  the two steps of one run).
- `scripts/sync_notion.py` reads that file and syncs it into Notion via the
  REST API: it re-queries each database's existing rows every run (Notion is
  the only state this project keeps), matches by name, creates new rows,
  refreshes untouched ones, and leaves alone any row whose Status shows you've
  already started working it.
- `.github/workflows/daily-alumni-scan.yml` runs both scripts once a day
  (~8am Chicago time) and can also be triggered manually from the Actions tab.

## One-time setup after first push

1. **Get an Anthropic API key**: [console.anthropic.com](https://console.anthropic.com) ->
   Settings -> API Keys -> Create Key.
2. **Create a Notion integration**: [notion.so/my-integrations](https://www.notion.so/my-integrations) ->
   New integration -> give it a name (e.g. "Alumni Tracker Bot") -> Internal
   integration, no special capabilities needed beyond the defaults -> copy
   the **Internal Integration Secret**.
3. **Share the Notion page with that integration**: open the
   [Alumni Exit Tracker](https://app.notion.com/p/4270a08adfd981adbc72c1110c80bb60)
   page in Notion -> "..." menu (top right) -> Connections -> add the
   integration you just created. Sharing the parent page cascades access to
   all 4 databases underneath it - you don't need to share each one separately.
4. **Add repo secrets**: repo *Settings -> Secrets and variables -> Actions ->
   New repository secret*, one each for:
   - `ANTHROPIC_API_KEY` - from step 1
   - `NOTION_TOKEN` - from step 2
   - `NOTION_END_GOAL_DS_ID` = `4270a08a-dfd9-8145-8904-000babc46ddb`
   - `NOTION_SENIOR_DS_ID` = `4270a08a-dfd9-8181-9c32-000b6ac17e8d`
   - `NOTION_EARLY_CAREER_DS_ID` = `4270a08a-dfd9-8147-ae56-000b8030983a`
   - `NOTION_OUTREACH_DS_ID` = `4270a08a-dfd9-8118-acee-000b20a7e51b`

   (These 4 IDs are the Notion *data source* IDs for the 4 databases under
   the Alumni Exit Tracker page - they're fixed, just paste them as-is.)
5. **Run it once manually**: *Actions tab -> "Daily alumni scan" -> Run
   workflow*. Check the run's logs, then check the Notion page for new rows.
   It also now runs automatically every day.

## If something changes later

- **Renamed/moved a database or page in Notion**: the 4 data source IDs in
  step 4 don't change even if you rename or move the databases, only if you
  delete and recreate one - in that case, fetch the new data source ID and
  update that one repo secret.
- **A step starts failing**: check the Actions tab's run logs first - both
  scripts print what they're doing and exit non-zero with a clear message on
  failure (missing env vars, a Notion API error, etc.) rather than failing
  silently.
- **Notion's API version**: `NOTION_VERSION` is pinned to `2025-09-03` at the
  top of `scripts/sync_notion.py`. If Notion deprecates that version, bump it
  there.

## Cost

Each run makes one Claude Opus 5.5 call (with a handful of web searches) and
a few small Notion API calls. Expect well under $1/day; most days with
little new to find will cost less.
