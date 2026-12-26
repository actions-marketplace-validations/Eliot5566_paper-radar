# Changelog

## 0.5.0 (unreleased)

Reliable daily runs, a clean start for new forks, and votes only you can cast.

- **Only your own votes set your thresholds.** `harvest` recorded any `radar-label:` issue, and anyone can open one on a public repo. It now counts issues from the repo's owner, members and collaborators; others are left open.
- Fix: `feedback_repo = ""` now means no voting. In GitHub Actions the empty value was replaced by the running repo, so the public radars showed vote links that fed the maintainer's personal labels.
- **The GitHub Action downloads about 1 MB instead of 26 MB**: `data/` is left out of source archives.
- A missing key now names the one you did set and the two config lines to change.
- Packaging: the license is declared the way setuptools requires from 2027-02-18. After that date the old form could have stopped `pip install .`, and with it every fork's daily run.
- `action.yml` passes its inputs as environment variables instead of pasting them into the script.
- **A new fork starts with an empty history.** This repo's personal radar kept its audit trail in `data/`, the folder a fork reads by default. A fork therefore skipped every paper this repo had judged in the last 14 days, so its first run judged almost nothing, and it published this repo's archive as its own. The history now lives in `data/mine/` (`run` and `harvest` take `--data-dir`). If you have a fork, your own files in `data/` stay where they are; syncing may ask you once to resolve `data/runs.jsonl` and `data/usage.jsonl`: keep yours.
- **The daily run copes with late schedules.** GitHub has been starting scheduled workflows 6 to 19 hours late. The workflow now asks three times a day, and `paper-radar due` turns every ask after the first good run into a no-op. A run that lands after midnight counts for the day before.
- **Dead sources are reported.** When a source fails on `output.source_alert_runs` run days in a row (default 3; `0` turns it off), the run logs it, adds a GitHub Actions warning and says so in the Slack, Discord, Telegram and email digests.
- **An interrupted run keeps what it paid for.** When an account runs out of credit part-way, the papers already judged are stored and the next run judges only the rest. The workflow commits `data/` even when a step fails, so decisions are not lost and a social post is not sent twice.
- Fix: a reply cut off half-way (`IncompleteRead`) ended the whole run instead of being retried.
- Fix: `radar.yml` did not pass `GEMINI_API_KEY` to your own radar, so `backend = "gemini"` could not work in a fork. It now also passes the optional `NCBI_API_KEY` and Reddit credentials.
- Signal radar: the four Reddit bundles are removed. Reddit shut its RSS feeds down on 2026-11-13 and they had answered 404 since.
- Internal: `jev.py` is split into `paper_radar/backends/`, one file per provider on one shared HTTP client with one set of retry rules. `paper_radar.jev` still re-exports the public names. For Claude, the repair turn now has its own retry budget. See [docs/architecture.md](docs/architecture.md).
- `runs.jsonl` keeps billing totals only; the per-request entries are in `usage.jsonl`, where they already were. Old files read as before. A line that does not parse is now reported with its file and line number.
- `paper-radar post --text "..." [--pin]` and the manual *Bluesky announcement* workflow post a free-text announcement from the radar's Bluesky account and can pin it to the profile.

## 0.4.0 (2026-12-23)

- **Weekly social post.** `paper-radar post --weekly` posts a radar's best picks of the week, linking to `weekly.html`, once per ISO week per network. The workflow sends it on Fridays (UTC) for every radar in `POST_RADARS`.
- **Research skills.** Two more agent skills next to `paper-radar-today`: `related-work` (prior art and baselines for an idea or draft, grouped the way reviewers ask, BibTeX from returned fields only) and `reading-list` (rank a pile of links, pick what a reading group should present). The Claude Code plugin installs all three, and `npx skills add Eliot5566/paper-radar` works for any agent that reads skills.
- MCP: new `radar_week` tool, this week's best papers from a public radar (reads `weekly.xml`).
- **Weekly picks.** Every radar now also publishes one page per ISO week (`week-2026-W52.html`) with the week's best shortlisted papers, must-reads first, then by match, each paper once. `weekly.html` is the latest week and `weekly.xml` is an RSS feed of the last four weeks' picks, for readers who want one email or post a week rather than five. `output.weekly_top` sets how many (default 10). Every page's nav, the archive and the feed directory link to it.
- **Shareable pages.** Every card now has a permalink (`#p-<paper id>`) and Share links for Bluesky, X and LinkedIn that point at it. They are plain intent links, so nothing is posted until the reader sends it. Must-read cards on a radar with `site_url` also offer authors a README badge ("Paper Radar · must-read · <radar>") that links back to the card.
- Day pages and the feed directory carry a description plus Open Graph and Twitter card tags, so a link pasted into Bluesky, X, LinkedIn or a chat app shows a card with the day's count and top pick instead of a bare URL.
- Fix: `paper-radar rebuild` crashed with `AttributeError: base_dir`; it now accepts `--base-dir` like `run`.
- **Empty-feed warning** (issue #2). A feed that moved or changed format used to look exactly like a quiet day: `fetched: 0`, exit 0, forever. Now, when `output.empty_alert_runs` run days in a row (default 3, enough to ride out arXiv holidays; `0` turns it off) fetched nothing and no source reported an error, the run logs a warning, records it as `alert` in `data/runs.jsonl`, shows "This radar may be stuck" on the front page and, on GitHub Actions, adds a warning annotation to the run summary. `paper-radar run --strict` also exits 3. Quiet days below the limit are unchanged.

## 0.3.0 (2026-12-17)

- **Renamed** from `JEV-Paper-Radar` to `paper-radar`. GitHub forwards the old repository URL, but GitHub Pages does not: the public pages and RSS feeds moved from `eliot5566.github.io/JEV-Paper-Radar/…` to `eliot5566.github.io/paper-radar/…`. Re-subscribe with the new feed URL. Every link, workflow check and test in the repository now uses the new name.
- MCP server: `paper-radar mcp` serves six tools over stdio to Codex, Claude Code or any MCP client: `list_radars`, `radar_today` (today's picks from a public radar), `search_papers`, `get_papers`, `my_radar` and `label_paper`. Standard library only, no model API calls, no key. See [docs/mcp.md](docs/mcp.md).
- Claude Code plugin: `claude plugin marketplace add Eliot5566/paper-radar`, then `claude plugin install paper-radar@paper-radar`, installs the server and a `paper-radar-today` skill. The same skill folder works in Codex under `~/.agents/skills/`.
- The public-metadata retriever is now also packaged as `paper_radar.retrieve`; the skill's `scripts/retrieve.py` stays a standalone copy, and a test keeps the two identical.
- Screening: `paper-radar screen --progress` for reading in ranked order. Label as you read; it lists the next records and says when a dry run of max(100, 3% of the ranked records) irrelevant records makes it safe to stop. Records without an abstract are listed apart and never counted by the rule. On the twelve CLEF TAR reviews, with the rule chosen on the other eleven each time, Jev found 98.0% of eligible studies and saved 69% of the reading, against 92.4% / 46% for a fixed threshold.
- Benchmark: `stopping.py` (stopping rules vs a fixed threshold, chosen leaving one review out) and `ensemble.py` (average several models' dumps). Jev, Claude Haiku 5.5 and both together compared on the same 27,889 records, and Gemini Decision 1 on the eight development reviews it finished, in `results.stopping.md`. Reports now print the exact command that reproduces them, backend and model included.
- New backend: Gemini Decision 1 (`backend = "gemini"`, `GEMINI_API_KEY`), a decision model with the same noul / choice / score questions as Jev. From PR #29. Its usage is now recorded before the reply is validated, so a malformed but billed reply still counts in `usage.jsonl`.
- Claude backend:
  - Structured outputs: the reply is constrained to a JSON schema built from the questions (choices as `enum`). The 0..1 and score ranges are still checked, and the one repair attempt stays for answers outside them.
  - `output_config.effort` defaults to `low` (`jev.effort`; `""` sends none). Haiku 5.5 otherwise runs at `medium` and spends output tokens thinking. `max_tokens` is 2048.
  - Prompt caching: the instructions and questions are a cached system prefix (sorted JSON, so the bytes are stable) and the paper is the whole user turn. Configure `cache_read_price_per_mtok` and `cache_creation_price_per_mtok`, or a cached run shows cost unknown.
  - `jev.batch = true` judges a run through the Message Batches API at half price, with per-paper fallback to ordinary calls for malformed, errored or expired results and a `jev.batch_timeout_minutes` cancel. Batch usage records carry `"batch": true` and cost estimates apply the 50% discount.
  - A refusal (`stop_reason: "refusal"`) is reported as such and not repaired.
- Benchmark results with thresholds fixed in advance (`results.loto.*.md`, 2026-11-25, `jev-1.13.0`): fitted on the 8 development reviews and applied to the 4 held-out ones, 99.2% recall (95% CI 95.7–99.9%) and 44.0% pooled WSS, against 96.9% and 77.8% when tuned per review. `run.py` now retries PubMed efetch on truncated or 429/5xx responses.
- Benchmark: `run.py --backend claude|gemini` (and `--batch` for Claude) scores the CLEF TAR records with another model into its own results file, with cost from every request's usage. Dumps gain a `triggered` column. New `loto.py` reports leave-one-topic-out (or dev-to-holdout) thresholds, a Wilson interval for recall, and a reliability table, from dumps only.
- Daily posts: `paper-radar post` sends a radar's top must-reads to Bluesky and Mastodon, at most once per day per network (`posts.jsonl`). The daily workflow posts the radars listed in the `POST_RADARS` repository variable; it is off until that variable and the secrets are set. See [docs/social-posts.md](docs/social-posts.md).

- Screening leaderboard: `showcase/leaderboard/` (published at `/try/leaderboard/`) ranks Jev, Claude, Gemini and their averages on the CLEF TAR reviews, built from `results.stopping.md` by `scripts/build_leaderboard.py`; a test fails when the page is stale.

- Launch prep: `docs/demo-agent.gif` (real Agents radar picks, drawn by `scripts/make_demo_gif.py`), MCP registry `server.json` and `smithery.yaml` (not submitted yet), and `docs/launch.md`.

## 0.2.0 — 2026-11-13

- Reject out-of-range, non-finite and boolean numeric answers before ranking or screening.
- Audit judging input/output/cache usage, including repair responses, failed judgements and aborted batches, in `data/usage.jsonl`.
- Configure output/cache rates and a pricing date; show unknown totals when usage or a required rate is missing. Day, archive and directory costs use request-level accounting.
- Keep historical and per-decision estimates distinct from complete judging costs; optional TL;DR generation is outside the audit.
- Tests also clear `ANTHROPIC_API_KEY` from the inherited environment.
- Keep CLI logging usable when a Windows pipe uses a legacy encoding: unrepresentable characters are escaped instead of aborting the command.
- Compatibility: `RunResult.cost`, `ScreenResult.cost` and run-level `cost_usd` can now be null when the total is unknown. Downstream consumers must handle that value rather than treating it as zero.


## 0.1.5 — 2026-11-12

- Claude backend: a malformed answer no longer fails the paper outright.
  The parser now tolerates prose around the JSON object and probabilities
  written as strings ("0.85"); a still-malformed answer gets one repair
  attempt, with the model's own reply echoed back and what was wrong with
  it. Verified against the live API: a bad reply `{"ai-agents": "high"}`
  was repaired to `{"ai-agents": 0.95}` in one turn.
- Quarantine: a paper that fails three days in a row is skipped for 30
  days (`data/quarantine.jsonl`) instead of being retried — and billed —
  every morning; it gets one fresh attempt when the window expires, and
  `run --rejudge` gives it a fresh chance immediately. This stops the
  13 papers in the Claude example repo that failed every day on Claude
  response-format errors from burning tokens on retries that never resolve.

## 0.1.4 — 2026-11-12

- Fix `__version__` lagging behind `pyproject.toml`: it still read 0.1.0
  on the 0.1.3 install, so `paper-radar --version` printed 0.1.0 while
  pip reported 0.1.3. New regression test asserts `__version__` matches
  `pyproject.toml`, so a future bump cannot silently drift again.

## 0.1.3 — 2026-11-11

- Discoverability: the PyPI description now names Claude as an alternative
  backend alongside Jev, and the keywords add `claude` and `anthropic`;
  the README first screen says the radar also runs on Claude (Haiku), with
  a link to the Claude section and the first-look calibration doc. The PyPI
  page itself only changes once this release is published.
- Claude calibration, first look: new `docs/claude-calibration.md` — Claude
  Haiku 5.5 judged 49 papers from the 2026-11-11 arXiv listing (6 relevant),
  Brier 0.040, ECE 0.081, suggested Claude thresholds must_read 0.65 /
  maybe 0.35 (versus Jev 0.80 / 0.50). Labels were made by Muse, not by the
  user, from titles and trimmed abstracts — a first look, not a
  user-validated calibration. Thresholds in `radar.toml` are unchanged.

## 0.1.2 — 2026-11-11

- Honest calibration labelling (A6): `paper-radar check` now warns when
  the backend is Claude that its probabilities are self-reported, not
  calibrated, and `paper-radar calibrate` says the same when fitting
  thresholds to Claude-judged labels. The Cochrane screening numbers
  (96.9% recall, 78% work saved) were measured with Jev and do not
  apply to Claude.
- GitHub Action (A7): new `action.yml` at the repo root — any repo with
  a `radar.toml` can run Paper Radar with
  `uses: Eliot5566/paper-radar@main` (pin a release tag once one is
  cut; `@v0.1.1` predates this file). Keys go in as secrets and are
  never printed.
- Screening story (A8): new `docs/screening.md` for systematic-review
  readers — how screening mode works, how to run and measure it, and
  the CLEF TAR 2019 benchmark against Cochrane reviewers' decisions.

## 0.1.1 — 2026-11-11

- Claude backend: stop sending `temperature` — `claude-haiku-5-5` rejects it
  with 400 "`temperature` is deprecated for this model" (verified against
  the live API 2026-11-11). Without this fix every Claude run failed.

## 0.1.0 — 2026-11-11

First packaged release (`pip install paper-radar`).

- Claude backend: `backend = "claude"` in `radar.toml` (or
  `paper-radar run --backend claude`) judges papers with Claude via the
  Anthropic Messages API, using `ANTHROPIC_API_KEY` and defaulting to
  `claude-haiku-5-5`. Stdlib only, like the Jev backends. Claude's
  probabilities are self-reported, not calibrated — run
  `paper-radar calibrate` on your own labels before trusting a run, and
  note that the Cochrane screening numbers in the README were measured
  with Jev and do not apply to Claude.
- PyPI publishing: a tag-triggered workflow (`.github/workflows/publish.yml`)
  publishes the sdist and wheel with PyPI Trusted Publishing (OIDC, no
  token stored in the repo).
