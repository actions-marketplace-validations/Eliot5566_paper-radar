"""The daily run: collect -> dedupe -> judge every paper with Jev -> decide -> store -> render -> notify."""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date, datetime, time as clock, timedelta, timezone
from typing import Any, Callable

from .backends.base import Backend, JevError
from .cluster import fold
from .config import Config
from .models import Paper
from .notify import send_all
from .questions import build_questions, build_screening_questions
from .render import day_stats, iso_week, render_archive, render_day, render_feed, render_week, week_picks
from .scoring import Decision, decide
from .screening import MANUAL, ScreenDecision, format_prisma, prisma_counts, screen
from .sources import Getter, collect
from .store import QUARANTINE_AFTER, Store
from .summarize import summarize_top
from .usage import response_usage, summarize_usage

Log = Callable[[str], None]


@dataclass
class RunResult:
    day: str
    fetched: int
    judged: int
    failed: int
    decisions: list[Decision]
    seconds: float
    tokens: int
    cost: float | None
    billing: dict[str, Any] = field(default_factory=dict)
    alert: str = ""
    source_alerts: list[str] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        return {b: sum(1 for d in self.decisions if d.band == b) for b in ("must_read", "maybe", "skip", "excluded")}


def estimate_tokens_per_paper(
    config: Config, avg_paper_chars: int = 1600, questions: dict[str, Any] | None = None
) -> int:
    """Rough estimate: fixed request overhead + questions + a typical title and abstract (~4 chars/token)."""
    if questions is None:
        questions = build_questions(config)
    return 250 + len(json.dumps(questions)) // 4 + avg_paper_chars // 4


def judge_all(
    backend: Backend,
    papers: list[Paper],
    questions: dict[str, dict[str, Any]],
    config: Config,
    log: Log = print,
    verdict: Callable[[Paper, Any, Config], Any] = None,  # type: ignore[assignment]
    usage: list[dict[str, Any]] | None = None,
) -> tuple[list[Any], list[tuple[Paper, str]]]:
    """Fan out one call per paper. `verdict` turns a Jev result into a decision;
    the daily radar passes `decide`, screening passes `screen`."""
    verdict = verdict or decide
    decisions: list[Any] = []
    failures: list[tuple[Paper, str]] = []
    fatal: list[JevError] = []
    stop = threading.Event()
    lock = threading.Lock()

    def work(paper: Paper) -> Any | None:
        if stop.is_set():
            return None
        try:
            result = backend.decide(paper.state(), questions)
        except JevError as error:
            return handle(paper, error)
        return handle(paper, result)

    def handle(paper: Paper, result: Any) -> Any | None:
        if isinstance(result, JevError):
            error = result
            if usage is not None:
                with lock:
                    usage.extend(error.request_usage or [response_usage({})])
            if error.fatal:
                stop.set()
                with lock:
                    fatal.append(error)
            with lock:
                failures.append((paper, str(error)))
            return None
        if usage is not None:
            with lock:
                usage.extend(result.request_usage or [response_usage({
                    "model": result.model,
                    "usage": {"input_tokens": result.input_tokens,
                              "output_tokens": 0 if backend.name == "mock" else None,
                              "cost": result.cost},
                })])
        return verdict(paper, result, config)

    batch = getattr(backend, "decide_batch", None)
    if papers and config.jev.batch and batch is not None:
        # One Message Batches request for the whole run (Claude only): half
        # price, no rate-limit pacing. Outcomes come back in input order.
        outcomes = batch([p.state() for p in papers], questions, log=log)
        for paper, outcome in zip(papers, outcomes):
            decision = handle(paper, outcome)
            if decision is not None:
                decisions.append(decision)
        if fatal:
            fatal[0].partial = decisions
            raise fatal[0]
        return decisions, failures

    done = 0
    with ThreadPoolExecutor(max_workers=config.jev.concurrency) as pool:
        futures = [pool.submit(work, p) for p in papers]
        for future in as_completed(futures):
            decision = future.result()
            done += 1
            if decision is not None:
                decisions.append(decision)
            if done % 250 == 0:
                log(f"  … {done}/{len(papers)} judged")
    if fatal:
        fatal[0].partial = decisions
        raise fatal[0]
    return decisions, failures


def _judge_with_audit(backend, papers, questions, config, store, day, log, verdict=None, save=None):
    """Judge, and keep what was paid for even if a fatal error (out of credit, a revoked
    key) stops the run part-way: the usage always, and through `save` the decisions already
    made, so the next run judges only the rest."""
    records: list[dict[str, Any]] = []
    try:
        decisions, failures = judge_all(backend, papers, questions, config, log, verdict, usage=records)
    except JevError as error:
        if save is not None and error.partial:
            save(day, error.partial)
            log(f"  ! stopped early; kept the {len(error.partial)} already judged, the rest wait for the next run")
        raise
    finally:
        billing = summarize_usage(records, config.jev)
        store.append_usage({"day": day, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            "backend": backend.name, "model": backend.model, **billing})
    return decisions, failures, billing


def _cost_text(cost):
    return f"≈${cost:.4f}" if cost is not None else "cost unknown (see data/usage.jsonl)"


def _last_run_per_day(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Newest day first. A re-run replaces the day's earlier runs, so neither a repeated
    broken day nor a source that recovered in the afternoon is counted twice."""
    last = {str(r["day"]): r for r in runs if r.get("day")}
    return [last[day] for day in sorted(last, reverse=True)]


def empty_streak(runs: list[dict[str, Any]]) -> int:
    """How many of the latest days in a row had a run that fetched nothing at all.

    Only the last run of each day counts, so re-running a broken day does not inflate the
    streak, and a day where a source raised an error is not counted: that day already
    says which source failed. Any day that fetched something ends the streak.
    """
    streak = 0
    for r in _last_run_per_day(runs):
        if int(r.get("fetched") or 0) > 0 or r.get("source_failures"):
            break
        streak += 1
    return streak


def empty_alert(config: Config, runs: list[dict[str, Any]]) -> str:
    """A warning when the feed has been silently empty for `output.empty_alert_runs` days."""
    need = config.output.empty_alert_runs
    streak = empty_streak(runs)
    if not need or streak < need:
        return ""
    return (
        f"No papers fetched on {streak} run days in a row, and no source reported an error. "
        "A feed that moved or changed format looks like this; check the source URLs in your config."
    )


def source_alerts(config: Config, runs: list[dict[str, Any]]) -> list[str]:
    """One warning per source that failed on each of the last `output.source_alert_runs` days."""
    need = config.output.source_alert_runs
    days = _last_run_per_day(runs)
    if not need or not days:
        return []
    alerts = []
    for failure in days[0].get("source_failures") or []:
        name = failure.get("source")
        streak = 0
        for r in days:
            if not any(f.get("source") == name for f in r.get("source_failures") or []):
                break
            streak += 1
        if streak >= need:
            alerts.append(
                f"{name} has failed on {streak} run days in a row ({failure.get('error') or 'no detail'}). "
                "Fix or remove it in your config."
            )
    return alerts


def is_due(runs: list[dict[str, Any]], now: datetime, after: clock) -> bool:
    """Has no run fetched papers since `after` (UTC) last passed?

    The boundary is a time and not midnight because a late run can land after midnight:
    one that starts at 01:00 reads the previous day's announcements, and must not stand in
    for the run that reads today's. A run that fetched nothing does not count either, so a
    feed that was late gets another look.
    """
    now = now.astimezone(timezone.utc)
    boundary = datetime.combine(now.date(), after, tzinfo=timezone.utc)
    if now < boundary:
        boundary -= timedelta(days=1)
    since = boundary.strftime("%Y-%m-%dT%H:%M:%SZ")  # the format of `at`, which sorts as text
    return not any(str(r.get("at") or "") >= since and int(r.get("fetched") or 0) > 0 for r in runs)


def _record_run(
    store: Store,
    result: RunResult,
    backend: Backend,
    source_failures: list[dict[str, str]] | None = None,
    alert: str = "",
) -> None:
    """One line per run in data/runs.jsonl, including days with nothing new."""
    store.append_run(
        {
            "day": result.day,
            "source_failures": source_failures or [],
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "backend": backend.name,
            "model": result.decisions[0].model if result.decisions else backend.model,
            "fetched": result.fetched,
            "judged": result.judged,
            "failed": result.failed,
            **result.counts(),
            "input_tokens": result.tokens,
            "cost_usd": round(result.cost, 6) if result.cost is not None else None,
            # Totals only. The per-request entries are in usage.jsonl, once.
            "billing": {k: v for k, v in result.billing.items() if k != "responses"},
            "seconds": round(result.seconds, 1),
            **({"alert": alert} if alert else {}),
        }
    )


def _log_source_alerts(config: Config, store: Store, log: Log) -> list[str]:
    alerts = source_alerts(config, store.load_runs())
    for alert in alerts:
        log(f"  ! {alert}")
    return alerts


def _collect(config: Config, today: date, getter: Getter | None, log: Log) -> tuple[list[Paper], list[dict[str, str]]]:
    """Fetch every source; returns the papers and which sources failed."""
    failures: list[dict[str, str]] = []
    kwargs = {} if getter is None else {"getter": getter}
    papers = collect(
        config.sources, today=today, base_dir=config.base_dir, log=log, failures=failures, **kwargs
    )
    return papers, failures


def rebuild_site(config: Config, store: Store, *, mock: bool = False) -> list[str]:
    """Regenerate every page from the audit trail (cheap, so the site is never stale)."""
    site = config.site_path
    site.mkdir(parents=True, exist_ok=True)
    (site / ".nojekyll").write_text("", encoding="utf-8")
    runs = store.load_runs()
    usage = store.load_usage()
    days = store.days()
    rows: list[tuple[str, dict[str, Any]]] = []
    feed_items: list[tuple[str, Decision]] = []
    for day in days:
        decisions = store.load_decisions(day)
        stats = day_stats(day, decisions, runs, usage)
        rows.append((day, stats))
        day_mock = mock or stats.get("backend") == "mock"
        (site / f"{day}.html").write_text(render_day(config, day, decisions, stats, mock=day_mock), encoding="utf-8")
    for day in days[-config.output.feed_days :]:
        shown = [d for d in store.load_decisions(day) if d.band in ("must_read", "maybe")]
        feed_items.extend((day, d) for d in sorted(shown, key=lambda d: d.relevance, reverse=True))
    feed_items.sort(key=lambda item: item[0], reverse=True)
    # The front page says so when the feed has gone quiet for too long. Quiet days write
    # no day page of their own, so this is the only place a reader would see it.
    notice = str(runs[-1].get("alert") or "") if runs else ""
    if days:
        latest = days[-1]
        if notice:
            stats = dict(rows[-1][1])
            latest_mock = mock or stats.get("backend") == "mock"
            page = render_day(config, latest, store.load_decisions(latest), stats, mock=latest_mock, notice=notice)
        else:
            page = (site / f"{latest}.html").read_text(encoding="utf-8")
        (site / "index.html").write_text(page, encoding="utf-8")
    else:
        empty_stats = {"judged": 0, "must_read": 0, "maybe": 0, "excluded": 0, "tokens": 0, "cost": 0.0, "seconds": 0}
        (site / "index.html").write_text(
            render_day(config, "No runs yet", [], empty_stats, mock=mock, notice=notice), encoding="utf-8"
        )
    # Weekly picks: one page per ISO week, plus weekly.html for the latest one.
    by_week: dict[str, list[str]] = {}
    for day in days:
        by_week.setdefault(iso_week(day), []).append(day)
    weeks = sorted(by_week)
    judged = {day: stats["judged"] for day, stats in rows}
    for week in weeks:
        items = [(day, d) for day in by_week[week] for d in store.load_decisions(day)]
        page = render_week(
            config, week, items, judged=sum(judged[d] for d in by_week[week]), days=by_week[week],
            top=config.output.weekly_top, weeks=weeks,
        )
        (site / f"week-{week}.html").write_text(page, encoding="utf-8")
    weekly_items = [
        (min(by_week[week]), d)
        for week in reversed(weeks[-4:])
        for _, d in week_picks([(day, d) for day in by_week[week] for d in store.load_decisions(day)], config.output.weekly_top)
    ]
    (site / "weekly.xml").write_text(
        render_feed(config, weekly_items, name="weekly.xml", title=f"{config.title} · weekly picks"), encoding="utf-8"
    )
    if weeks:
        (site / "weekly.html").write_text((site / f"week-{weeks[-1]}.html").read_text(encoding="utf-8"), encoding="utf-8")
    else:
        (site / "weekly.html").write_text((site / "index.html").read_text(encoding="utf-8"), encoding="utf-8")
    (site / "archive.html").write_text(render_archive(config, rows, weeks), encoding="utf-8")
    (site / "feed.xml").write_text(render_feed(config, feed_items), encoding="utf-8")
    return days


def run(
    config: Config,
    backend: Backend,
    *,
    today: date,
    getter: Getter | None = None,
    limit: int | None = None,
    dry_run: bool = False,
    notify: bool = True,
    rejudge: bool = False,
    env: dict[str, str] | None = None,
    log: Log = print,
) -> RunResult:
    day = today.isoformat()
    store = Store(config.data_path)
    started = time.monotonic()

    if rejudge and store.clear_day(day):
        # Before seen_ids, so today's own decisions stop counting as "already seen".
        # Earlier days still do: an item judged yesterday should not come back.
        log(f"Re-judging {day}: previous decisions for that day have been discarded")
    log(f"Collecting papers for {day}")
    papers, source_failures = _collect(config, today, getter, log)
    fetched = len(papers)
    seen = store.seen_ids(today, config.output.dedupe_days)
    quarantined = store.quarantined_ids(today)
    fresh = [p for p in papers if p.id not in seen and p.id not in quarantined and p.title]
    if quarantined:
        log(f"  - skipping {len(quarantined)} paper(s) quarantined after repeated failures (data/quarantine.jsonl)")
    if config.fold_duplicates and fresh:
        # Before judging, not after: fifteen outlets reporting one announcement should
        # cost one judgement, not fifteen.
        before = len(fresh)
        fresh = fold(fresh, threshold=config.fold_threshold)
        if before != len(fresh):
            log(f"  - folded {before} items into {len(fresh)} stories")
    cap = min(config.max_papers, limit) if limit else config.max_papers
    if len(fresh) > cap:
        log(f"  ! {len(fresh)} new papers exceeds the cap of {cap}; judging the first {cap}")
        fresh = fresh[:cap]
    questions = build_questions(config)
    per_paper = estimate_tokens_per_paper(config)
    log(
        f"{fetched} fetched, {len(fresh)} new. {len(questions)} questions per paper "
        f"(≈{per_paper} input tokens, ≈${len(fresh) * per_paper * config.jev.price_per_mtok / 1e6:.4f} input-only estimate)"
    )
    if dry_run or not fresh:
        quiet = RunResult(day, fetched, 0, 0, [], time.monotonic() - started, 0, 0.0)
        if not dry_run:
            # Still record the run and rebuild: data/ must exist for the workflow's commit
            # step, and the Pages artifact has to stay valid on days with nothing new.
            if fetched == 0 and not source_failures:
                pending = {"day": day, "fetched": 0, "source_failures": []}
                quiet.alert = empty_alert(config, [*store.load_runs(), pending])
                if quiet.alert:
                    log(f"  ! {quiet.alert}")
            _record_run(store, quiet, backend, source_failures, quiet.alert)
            quiet.source_alerts = _log_source_alerts(config, store, log)
            rebuild_site(config, store)
        return quiet

    log(f"Asking {backend.name} ({backend.model}) about {len(fresh)} papers")
    decisions, failures, billing = _judge_with_audit(
        backend, fresh, questions, config, store, day, log, save=store.write_decisions
    )
    for paper, reason in failures[:5]:
        log(f"  ! {paper.id}: {reason}")
    if failures:
        log(f"  ! {len(failures)} paper(s) failed and will be retried next run")
        newly = store.record_failures(day, failures)
        if newly:
            log(
                f"  ! {len(newly)} paper(s) quarantined after {QUARANTINE_AFTER} failed attempts "
                f"(skipped for 30 days, see data/quarantine.jsonl): {', '.join(newly[:5])}"
            )

    summarize_top(config.summaries, decisions, env=env, log=log)
    store.write_decisions(day, decisions)
    seconds = time.monotonic() - started
    tokens = billing["input_tokens"]
    cost = billing["cost_usd"]
    result = RunResult(day, fetched, len(decisions), len(failures), decisions, seconds, tokens, cost, billing)
    _record_run(store, result, backend, source_failures)
    result.source_alerts = _log_source_alerts(config, store, log)
    rebuild_site(config, store)
    if notify:
        sent = send_all(config, day, decisions, env=env, log=log, warnings=result.source_alerts)
        if sent:
            log(f"Sent digest via {', '.join(sent)}")
    c = result.counts()
    log(
        f"Done: {len(decisions):,} read → {c['maybe'] + c['must_read']} shortlisted → {c['must_read']} must-read "
        f"({c['excluded']} excluded) in {seconds:.0f}s, {tokens:,} input tokens, {_cost_text(cost)}"
    )
    return result


@dataclass
class ScreenResult:
    day: str
    fetched: int
    screened: int
    failed: int
    decisions: list[ScreenDecision]
    counts: dict[str, Any]
    seconds: float
    tokens: int
    cost: float | None
    billing: dict[str, Any] = field(default_factory=dict)


def run_screening(
    config: Config,
    backend: Backend,
    *,
    today: date,
    getter: Getter | None = None,
    limit: int | None = None,
    log: Log = print,
) -> ScreenResult:
    """Screen every new record against the review's eligibility criteria.

    Two differences from the daily radar, both of them because this is a review and not
    a feed. Deduplication is against every record ever screened, not a rolling window —
    a study must be screened once and stay screened. And records without an abstract
    never reach Jev at all: they go straight to the manual pile, which costs nothing and
    keeps the tool from inventing a judgement out of a title.
    """
    day = today.isoformat()
    store = Store(config.data_path)
    started = time.monotonic()

    log(f"Collecting records for {day}")
    papers, source_failures = _collect(config, today, getter, log)
    fetched = len(papers)
    if source_failures:
        # In a review this is not a cosmetic problem: PRISMA's "records identified"
        # would silently under-count, and a record never fetched is never screened.
        names = ", ".join(f["source"] for f in source_failures)
        log(f"  ! {len(source_failures)} source(s) did not answer ({names}).")
        log("    The PRISMA counts below are incomplete — rerun before reporting them.")

    already = store.screened_ids()
    fresh = [p for p in papers if p.id not in already and p.title]
    duplicates = fetched - len(fresh)
    cap = min(config.max_papers, limit) if limit else config.max_papers
    if len(fresh) > cap:
        log(f"  ! {len(fresh)} new records exceeds the cap of {cap}; screening the first {cap}")
        fresh = fresh[:cap]

    judgeable = [p for p in fresh if p.abstract.strip()]
    unjudgeable = [p for p in fresh if not p.abstract.strip()]
    questions = build_screening_questions(config)
    log(
        f"{fetched} fetched, {len(fresh)} new, {len(unjudgeable)} without an abstract. "
        f"{len(questions)} criteria per record"
    )

    decisions: list[ScreenDecision] = []
    failures: list[tuple[Paper, str]] = []
    billing = summarize_usage([], config.jev)
    if judgeable:
        log(f"Screening {len(judgeable)} records with {backend.name} ({backend.model})")
        decisions, failures, billing = _judge_with_audit(
            backend, judgeable, questions, config, store, day, log, screen, save=store.write_screening
        )
    for paper in unjudgeable:
        decisions.append(ScreenDecision(paper=paper, verdict=MANUAL, eligibility=0.0, model=backend.model))
    for paper, reason in failures[:5]:
        log(f"  ! {paper.id}: {reason}")
    if failures:
        log(f"  ! {len(failures)} record(s) failed and will be retried next run")

    if decisions:
        store.write_screening(day, decisions)
    counts = prisma_counts(decisions, identified=fetched, duplicates=duplicates)
    seconds = time.monotonic() - started
    tokens = billing["input_tokens"]
    cost = billing["cost_usd"]
    log("")
    log(format_prisma(counts))
    log("")
    log(f"{seconds:.0f}s, {tokens:,} input tokens, {_cost_text(cost)}")
    return ScreenResult(day, fetched, len(decisions), len(failures), decisions, counts, seconds, tokens, cost, billing)
