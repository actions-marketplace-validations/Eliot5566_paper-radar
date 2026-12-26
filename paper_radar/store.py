"""Append-only audit trail kept in the repo (`data/`).

* `decisions/<day>.jsonl`          full records for must-read and maybe papers
* `decisions/<day>.rest.jsonl.gz`  compact records for everything else (keeps git small)
* `screening/<day>.jsonl`          every screened record, kept in full (see below)
* `runs.jsonl`                     one line per run: counts, tokens, cost, model, time
* `usage.jsonl`                    one line per judging batch, with every request it made
* `posts.jsonl`                    what was posted where, so a re-run never posts twice
* `labels.jsonl`                   your yes/no feedback, used by `paper-radar calibrate`
* `quarantine.jsonl`               papers that failed repeatedly: id, failure count,
                                  first/last failed day, last reason, quarantined_until

Screening records are never split or compressed: a systematic review has to be able to
account for every record it saw, including the ones the tool said no to.

Deduplication reads ids from the last `dedupe_days` of decision files, so there is no
ever-growing "seen" file rewritten on every run. Quarantined papers are skipped the
same way, for 30 days after their third consecutive failure, so a paper the model
cannot judge stops costing a call every morning.
"""

from __future__ import annotations

import gzip
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable

from .scoring import Decision

SHOWN_BANDS = {"must_read", "maybe"}

# A paper that fails this many days in a row is quarantined for this long,
# instead of being retried (and billed) every morning.
QUARANTINE_AFTER = 3
QUARANTINE_DAYS = 30


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """Every record in a .jsonl or .jsonl.gz file; an absent file is an empty one.

    A line that does not parse names its file and line number: a bad merge in data/ should
    not surface as a bare JSON error with 70 files to search.
    """
    if not path.exists():
        return []
    opener = gzip.open if path.suffix == ".gz" else open
    records: list[dict[str, Any]] = []
    with opener(path, "rt", encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if line.strip():
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError as error:
                    raise StoreError(f"{path}, line {number}: not valid JSON ({error})") from None
    return records


def append_jsonl(path: Path, records: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "at", encoding="utf-8") as handle:
        handle.writelines(json.dumps(r, ensure_ascii=False, allow_nan=False) + "\n" for r in records)


class StoreError(RuntimeError):
    """A file in the audit trail cannot be read."""


class Store:
    def __init__(self, data_dir: Path):
        self.root = data_dir
        self.decisions_dir = data_dir / "decisions"
        self.screening_dir = data_dir / "screening"
        self.runs_path = data_dir / "runs.jsonl"
        self.usage_path = data_dir / "usage.jsonl"
        self.posts_path = data_dir / "posts.jsonl"
        self.labels_path = data_dir / "labels.jsonl"
        self.quarantine_path = data_dir / "quarantine.jsonl"

    def append_usage(self, record: dict[str, Any]) -> None:
        append_jsonl(self.usage_path, [record])

    def load_usage(self) -> list[dict[str, Any]]:
        return read_jsonl(self.usage_path)

    # ------------------------------------------------------------------ decisions
    def _full(self, day: str) -> Path:
        return self.decisions_dir / f"{day}.jsonl"

    def _rest(self, day: str) -> Path:
        return self.decisions_dir / f"{day}.rest.jsonl.gz"

    def write_decisions(self, day: str, decisions: Iterable[Decision]) -> None:
        decisions = list(decisions)
        shown = [d.to_dict(full=True) for d in decisions if d.band in SHOWN_BANDS]
        rest = [d.to_dict(full=False) for d in decisions if d.band not in SHOWN_BANDS]
        if shown:
            append_jsonl(self._full(day), shown)
        if rest:
            append_jsonl(self._rest(day), rest)

    def load_decisions(self, day: str) -> list[Decision]:
        return [Decision.from_dict(r) for r in [*read_jsonl(self._full(day)), *read_jsonl(self._rest(day))]]

    def days(self) -> list[str]:
        if not self.decisions_dir.exists():
            return []
        names = {p.name.split(".")[0] for p in self.decisions_dir.iterdir() if p.name[:4].isdigit()}
        return sorted(names)

    def clear_day(self, day: str) -> int:
        """Forget one day's decisions so they can be judged again.

        Used by `run --rejudge` after the criteria change: today's items are inside the
        dedupe window, so without this a rerun judges nothing and the page keeps showing
        verdicts from the old config. Returns how many files were removed.
        """
        removed = 0
        for path in (self._full(day), self._rest(day)):
            if path.exists():
                path.unlink()
                removed += 1
        # A changed config may fix what made a paper fail, so rejudging a day
        # also gives its quarantined papers a fresh chance.
        if self.quarantine_path.exists():
            records = self.load_quarantine()
            kept = {k: v for k, v in records.items() if v.get("last_failed") != day}
            if len(kept) != len(records):
                self._write_quarantine(kept)
        return removed

    def seen_ids(self, today: date, window_days: int) -> set[str]:
        cutoff = (today - timedelta(days=window_days)).isoformat()
        ids: set[str] = set()
        for day in self.days():
            if day >= cutoff:
                ids.update(d.paper.id for d in self.load_decisions(day))
        return ids

    # ----------------------------------------------------------------- quarantine

    def load_quarantine(self) -> dict[str, dict[str, Any]]:
        """Papers that failed repeatedly: {id: {failures, first_failed, last_failed, last_reason, quarantined_until}}."""
        return {str(r["id"]): r for r in read_jsonl(self.quarantine_path)}

    def _write_quarantine(self, records: dict[str, dict[str, Any]]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with self.quarantine_path.open("w", encoding="utf-8") as handle:
            for record in sorted(records.values(), key=lambda r: str(r["id"])):
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    def quarantined_ids(self, today: date) -> set[str]:
        """Ids to skip this run: failed QUARANTINE_AFTER times and still in the window."""
        now = today.isoformat()
        return {
            paper_id
            for paper_id, record in self.load_quarantine().items()
            if record.get("quarantined_until") and record["quarantined_until"] >= now
        }

    def record_failures(self, day: str, failures: list[tuple[Any, str]]) -> list[str]:
        """Count today's failures; quarantine a paper after QUARANTINE_AFTER of them.

        Returns the ids newly quarantined by this call. A quarantined paper is
        skipped for QUARANTINE_DAYS, then gets one fresh attempt; a further
        failure quarantines it again.
        """
        records = self.load_quarantine()
        newly: list[str] = []
        for paper, reason in failures:
            record = records.get(paper.id, {"id": paper.id, "failures": 0, "first_failed": day})
            record["failures"] = int(record.get("failures") or 0) + 1
            record["last_failed"] = day
            record["last_reason"] = reason
            until = str(record.get("quarantined_until") or "")
            if record["failures"] >= QUARANTINE_AFTER and until < day:
                record["quarantined_until"] = (date.fromisoformat(day) + timedelta(days=QUARANTINE_DAYS)).isoformat()
                newly.append(paper.id)
            records[paper.id] = record
        if failures:
            self._write_quarantine(records)
        return newly

    # ----------------------------------------------------------------------- runs
    def append_run(self, summary: dict[str, Any]) -> None:
        append_jsonl(self.runs_path, [summary])

    def load_runs(self) -> list[dict[str, Any]]:
        return read_jsonl(self.runs_path)

    # ------------------------------------------------------------------ screening
    def _screening(self, day: str) -> Path:
        return self.screening_dir / f"{day}.jsonl"

    def write_screening(self, day: str, decisions: Iterable[Any]) -> None:
        """Every screened record is kept in full — a review has to account for all of them."""
        append_jsonl(self._screening(day), (d.to_dict() for d in decisions))

    def load_screening(self, day: str) -> list[dict[str, Any]]:
        return read_jsonl(self._screening(day))

    def screening_days(self) -> list[str]:
        if not self.screening_dir.exists():
            return []
        return sorted(p.stem for p in self.screening_dir.glob("*.jsonl"))

    def screened_ids(self) -> set[str]:
        return {r["paper"]["id"] for day in self.screening_days() for r in self.load_screening(day)}

    def eligibility_index(self) -> dict[str, float]:
        """paper id -> eligibility score, across every screening run."""
        index: dict[str, float] = {}
        for day in self.screening_days():
            for record in self.load_screening(day):
                index[record["paper"]["id"]] = float(record["eligibility"])
        return index

    def ranking_index(self) -> tuple[dict[str, float], list[str]]:
        """(paper id -> reading priority, ids with no abstract).

        The priority is the eligibility score, except that records an exclusion
        criterion fired on go last. Records with no abstract are returned apart: a human
        reads them whatever happens, and their labels say nothing about the ranking, so
        a stopping rule must not count them. The benchmark ranks the same way."""
        index: dict[str, float] = {}
        manual: dict[str, None] = {}
        for day in self.screening_days():
            for record in self.load_screening(day):
                pid = record["paper"]["id"]
                verdict = record.get("verdict")
                if verdict == "manual":
                    manual[pid] = None
                    index.pop(pid, None)
                    continue
                manual.pop(pid, None)
                if verdict == "exclude_criterion" or record.get("triggered"):
                    index[pid] = 0.0
                else:
                    index[pid] = float(record["eligibility"])
        return index, list(manual)

    # --------------------------------------------------------------------- labels
    def add_label(self, paper_id: str, relevant: bool, when: str) -> None:
        append_jsonl(self.labels_path, [{"id": paper_id, "relevant": relevant, "at": when}])

    def load_labels(self) -> dict[str, bool]:
        return {r["id"]: bool(r["relevant"]) for r in read_jsonl(self.labels_path)}

    def relevance_index(self) -> dict[str, float]:
        index: dict[str, float] = {}
        for day in self.days():
            for d in self.load_decisions(day):
                index[d.paper.id] = d.relevance
        return index
