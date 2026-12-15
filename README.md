# UChicago Career Exploration - weekly scan

Runs entirely on GitHub Actions, independent of any local machine or folder
path. Once a week it runs both Claude-with-web-search scans (more
thoroughly than a cheap daily run could afford) and writes the findings
into the [UChicago Career Exploration Hub](https://app.notion.com/p/4270a08adfd981adbc72c1110c80bb60)
Notion page. No LinkedIn login/scraping, no automation of your own LinkedIn
account - public web search only (a public LinkedIn post that surfaces in
search results is a fine source; logging into or scraping the site itself is
not).

This replaces an earlier version of the alumni scan that ran as a local
Claude Code scheduled task. That task broke silently whenever the local
project folder got renamed or moved - running it on GitHub instead means it
no longer depends on this computer's folder structure at all.

## The two scans

1. **Alumni exit tracker** - finds named UChicago alumni who left MBB/
   Prism-type strategy consulting, sorts them into 3 career-stage buckets,
   and queues the best cold-outreach candidates.
   - `scripts/scan_alumni.py` -> `alumni_scan_output.json` -> `scripts/sync_notion.py`
   - Writes to: End Goal (10+ yrs), Senior (mid-career), Early Career (1-2 yrs),
     Cold Outreach Queue.
2. **First/second-year finance inspiration** - finds real, named UChicago
   undergrads (current or past - historical examples are fair game, doesn't
   need to be recent) who did something concrete in finance as freshmen/
   sophomores (internships, structured programs, competitions, club
   leadership, research), plus public posts/write-ups about that experience.
   - `scripts/scan_finance_inspiration.py` -> `finance_inspiration_scan_output.json`
     -> `scripts/sync_finance_notion.py`
   - Writes to: Experiences (Internships, Programs, Competitions), Posts & Write-ups.

Both scans are bundled into one weekly workflow
(`.github/workflows/weekly-scans.yml`, Monday ~6am Chicago time, also
triggerable manually from the Actions tab) since they share the same
Anthropic API setup and Notion write pattern. Both run every week - see
Cost below for why weekly (not daily) is what keeps this affordable.

- Each scan script only calls the Anthropic API and writes its structured
  findings to a local JSON file (not committed - purely a handoff file
  between the two steps of one run).
- Each sync script reads that file and syncs it into Notion via the REST
  API: it re-queries the relevant data source's existing rows every run
  (Notion is the only state this project keeps), matches by title, creates
  new rows, refreshes untouched ones, and leaves alone any row whose Status
  shows you've already started working it.

## One-time setup after first push

1. **Get an Anthropic API key**: [console.anthropic.com](https://console.anthropic.com) ->
   Settings -> API Keys -> Create Key.
2. **Create a Notion integration**: [notion.so/my-integrations](https://www.notion.so/my-integrations) ->
   New integration -> give it a name (e.g. "Career Hub Bot") -> Internal
   integration, no special capabilities needed beyond the defaults -> copy
   the **Internal Integration Secret**.
3. **Share the Notion page with that integration**: open the
   [UChicago Career Exploration Hub](https://app.notion.com/p/4270a08adfd981adbc72c1110c80bb60)
   page in Notion -> "..." menu (top right) -> Connections -> add the
   integration you just created. Sharing the top-level page cascades access
   to every database underneath it - you don't need to share each one
   separately.
4. **Add repo secrets**: repo *Settings -> Secrets and variables -> Actions ->
   New repository secret*, one each for:
   - `ANTHROPIC_API_KEY` - from step 1
   - `NOTION_TOKEN` - from step 2
   - `NOTION_END_GOAL_DS_ID` = `4270a08a-dfd9-8145-8904-000babc46ddb`
   - `NOTION_SENIOR_DS_ID` = `4270a08a-dfd9-8181-9c32-000b6ac17e8d`
   - `NOTION_EARLY_CAREER_DS_ID` = `4270a08a-dfd9-8147-ae56-000b8030983a`
   - `NOTION_OUTREACH_DS_ID` = `4270a08a-dfd9-8118-acee-000b20a7e51b`
   - `NOTION_EXPERIENCES_DS_ID` = `4370a08a-dfd9-81d9-b362-000b964eb6e1`
   - `NOTION_POSTS_DS_ID` = `4370a08a-dfd9-8160-a742-000b3382c0f1`

   (These 6 IDs are the Notion *data source* IDs for the databases under the
   Career Exploration Hub page - they're fixed, just paste them as-is.)
5. **Run it once manually**: *Actions tab -> "Weekly UChicago scan" -> Run
   workflow*. Check the run's logs, then check the Notion page for new rows.
   It also now runs automatically every Monday.

## If something changes later

- **Renamed/moved a database or page in Notion**: the 6 data source IDs in
  step 4 don't change even if you rename or move the databases, only if you
  delete and recreate one - in that case, fetch the new data source ID and
  update that one repo secret.
- **A step starts failing**: check the Actions tab's run logs first - all
  four scripts print what they're doing and exit non-zero with a clear
  message on failure (missing env vars, a Notion API error, etc.) rather
  than failing silently. `sync_*` depends on its own `scan_*` having
  written the handoff JSON file first.
- **Notion's API version**: `NOTION_VERSION` is pinned to `2025-09-03` at the
  top of `scripts/sync_notion.py` and `scripts/sync_finance_notion.py`. If
  Notion deprecates that version, bump it in both places.

## Cost

Tuned for a ~$1/month budget by trading frequency for depth: run rarely,
but thoroughly, rather than often and shallow.

- **Weekly, not daily** - both scans run once a week (Monday), not once a
  day. That's ~8.7 calls/month total (2 scans x ~4.3 weeks), versus ~60
  for a twice-daily-both-scans schedule or ~30 for a daily-alternating
  one. Frequency is the main lever here: cutting it ~7x is what makes
  room for a much deeper search budget per run at the same monthly cost.
- `MAX_SEARCHES_PER_RUN` is back up to 10 (versus 5 for the old daily
  cadence, or the original 12 for a twice-daily Opus setup) - each run
  can now actually dig, instead of being capped just above the model's
  first search batch.
- Both scripts still use `claude-haiku-5-5` at `output_config.effort:
  "low"` ($0.10 / $0.50 per million input/output tokens, vs. $4 / $20 for
  Opus) - cheap enough that at this call volume, tokens are a rounding
  error next to the flat $10-per-1,000-searches ($0.01/search) web
  search fee, which is still the main cost driver.
- Note on the search cap: the model tends to fire off a batch of 3-4
  parallel searches on its first move, and a batch that exceeds
  `max_uses` errors out *entirely* with no results rather than partially
  succeeding - this actually happened once at `MAX_SEARCHES_PER_RUN = 3`.
  10 leaves comfortable headroom above that.

Rough math: ~8.7 calls/month x (10 searches x $0.01 + a few cents in
Haiku tokens) comes out to **roughly $1/month**. Trade-off: each tracker
only gets a fresh look once a week instead of daily, so don't expect
same-day turnaround on a newly-posted write-up or internship
announcement - but each run covers much more ground, and Haiku is still
the quality trade-off versus Opus if that ever matters more than the
savings.
