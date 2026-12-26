"""What the daily run must survive: late schedules, dead sources, and an account that runs dry."""

import json
import os
import re
import socket
import threading
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import pytest

from paper_radar.backends import JevError, MockBackend, make_backend
from paper_radar.cli import main
from paper_radar.config import JevSettings
from paper_radar.notify import send_all
from paper_radar.pipeline import is_due, run, run_screening, source_alerts
from paper_radar.store import Store, StoreError

from .conftest import make_config

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 9, 22)
FIVE = time(5, 0)


def quiet(_):
    pass


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


# ── is today's run still needed? ────────────────────────────────────────────────


def test_a_good_run_settles_the_day():
    runs = [{"day": "2026-12-22", "at": "2026-12-22T06:10:00Z", "fetched": 300}]
    assert not is_due(runs, at("2026-12-22T09:37"), FIVE)
    assert is_due(runs, at("2026-12-23T06:07"), FIVE)
    assert is_due([], at("2026-12-22T06:07"), FIVE)


def test_a_run_that_lands_after_midnight_does_not_use_up_the_new_day():
    # Seen 2026-12-14/15: Monday's run started at 01:00 UTC on Tuesday.
    runs = [{"day": "2026-12-15", "at": "2026-12-15T01:11:00Z", "fetched": 300}]
    assert is_due(runs, at("2026-12-15T06:07"), FIVE)
    # And if Monday did run on time, a straggler at 01:00 has nothing to do.
    monday = [{"day": "2026-12-14", "at": "2026-12-14T06:10:00Z", "fetched": 300}]
    assert not is_due(monday, at("2026-12-15T01:00"), FIVE)


def test_a_run_that_fetched_nothing_gets_another_try():
    assert is_due([{"day": "2026-12-22", "at": "2026-12-22T06:10:00Z", "fetched": 0}], at("2026-12-22T09:37"), FIVE)


def test_cli_due_reads_the_data_dir(tmp_path, capsys):
    (tmp_path / "radar.toml").write_text((ROOT / "radar.toml").read_text(encoding="utf-8"), encoding="utf-8")
    Store(tmp_path / "data/mine").append_run({"day": "2026-12-22", "at": "2026-12-22T06:10:00Z", "fetched": 9})
    args = ["due", "-c", str(tmp_path / "radar.toml"), "--now", "2026-12-22T09:37"]
    assert main(args) == 0 and capsys.readouterr().out == "true\n"
    assert main([*args, "--data-dir", "data/mine"]) == 0 and capsys.readouterr().out == "false\n"


# ── a source that stays down ────────────────────────────────────────────────────


def _down(day, *names):
    return {"day": day, "fetched": 50, "source_failures": [{"source": n, "error": "HTTP Error 404"} for n in names]}


def test_source_alert_needs_consecutive_days_and_only_the_last_run_of_each(tmp_path):
    config = make_config(tmp_path)
    runs = [_down("2026-12-21", "a", "b"), _down("2026-12-22", "a"), _down("2026-12-23", "a", "b")]
    [alert] = source_alerts(config, runs)
    assert alert.startswith("a has failed on 3 run days in a row (HTTP Error 404)")
    assert source_alerts(config, runs + [_down("2026-12-23", "b")]) == [], "a recovered in the re-run"
    assert source_alerts(config, runs[1:]) == []
    config.output.source_alert_runs = 0
    assert source_alerts(config, runs) == []


def test_a_dead_source_reaches_the_run_result_and_the_digest(tmp_path):
    config = make_config(tmp_path)
    config.sources.append({"type": "rss", "name": "gone", "file": str(tmp_path / "missing.xml")})
    results = [run(config, MockBackend(), today=DAY + timedelta(days=i), notify=False, log=quiet) for i in range(3)]
    assert [len(r.source_alerts) for r in results] == [0, 0, 1]
    sent = []
    send_all(config, "2026-09-24", results[0].decisions, env={"SLACK_WEBHOOK_URL": "https://example.org/hook"},
             poster=lambda url, payload: sent.append(payload["text"]), log=quiet, warnings=results[2].source_alerts)
    assert "⚠ gone has failed on 3 run days in a row" in sent[0]


# ── stopping part-way ───────────────────────────────────────────────────────────


class RunsDry(MockBackend):
    """The account runs out of credit after `n` papers."""

    def __init__(self, n):
        super().__init__()
        self.left = n

    def decide(self, state, questions):
        self.left -= 1
        if self.left < 0:
            raise JevError("HTTP 402: out of credit", fatal=True, status=402)
        return super().decide(state, questions)


def test_a_fatal_error_keeps_what_was_already_judged(tmp_path):
    config = make_config(tmp_path)
    config.jev.concurrency = 1
    with pytest.raises(JevError):
        run(config, RunsDry(10), today=DAY, notify=False, log=quiet)
    store = Store(config.data_path)
    assert len(store.load_decisions(DAY.isoformat())) == 10
    assert is_due(store.load_runs(), at("2026-09-22T09:37"), FIVE), "an aborted run does not settle the day"
    assert run(config, MockBackend(), today=DAY, notify=False, log=quiet).judged == 34


def test_a_fatal_error_keeps_screened_records_too(tmp_path):
    config = make_config(tmp_path, screening={"enabled": True, "include": [{"id": "a", "text": "About agents"}]})
    config.jev.concurrency = 1
    with pytest.raises(JevError):
        run_screening(config, RunsDry(5), today=DAY, log=quiet)
    assert len(Store(config.data_path).screened_ids()) == 5


def test_a_reply_cut_off_half_way_is_retried():
    """http.client.IncompleteRead is not an OSError; it used to end the whole run."""
    answer = json.dumps({"answers": {"q": {"type": "noul", "noul": 0.9}}, "usage": {"input_tokens": 5}}).encode()
    server = socket.create_server(("127.0.0.1", 0))

    def serve():
        for body in (answer[:10], answer):
            conn, _ = server.accept()
            with conn:
                conn.recv(65536)
                conn.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d\r\n\r\n" % len(answer) + body)
                conn.shutdown(socket.SHUT_WR)
                while conn.recv(65536):
                    pass

    threading.Thread(target=serve, daemon=True).start()
    env = {"TYPESAFE_API_KEY": "k", "TYPESAFE_BASE_URL": f"http://127.0.0.1:{server.getsockname()[1]}"}
    backend = make_backend(JevSettings(backend="typesafe", max_retries=2, requests_per_minute=6000), env=env)
    result = backend.decide("state", {"q": {"type": "noul", "instructions": "x"}})
    server.close()
    assert result.answers["q"]["noul"] == 0.9
    assert len(result.request_usage) == 2 and result.request_usage[0]["input_tokens"] is None


# ── the audit trail ─────────────────────────────────────────────────────────────


def test_request_records_are_stored_once(tmp_path):
    config = make_config(tmp_path)
    run(config, MockBackend(), today=DAY, notify=False, log=quiet)
    store = Store(config.data_path)
    [logged], [audit] = store.load_runs(), store.load_usage()
    assert "responses" not in logged["billing"] and logged["billing"]["requests"] == 44
    assert len(audit["responses"]) == 44


def test_a_broken_line_names_its_file_and_line(tmp_path):
    store = Store(tmp_path)
    store.append_run({"day": "2026-09-22"})
    with store.runs_path.open("a", encoding="utf-8") as handle:
        handle.write("<<<<<<< HEAD\n")
    with pytest.raises(StoreError, match=r"runs\.jsonl, line 2"):
        store.load_runs()


# ── the workflow ────────────────────────────────────────────────────────────────


@pytest.mark.skipif(os.environ.get("GITHUB_REPOSITORY") != "Eliot5566/paper-radar",
                    reason="a fork, or a local checkout, may hold its own history in data/")
def test_a_fork_does_not_inherit_this_repos_history():
    """The default data dir is what a fork reads. Anything here counts as already seen
    there, so the fork's first run would skip the very papers it was set up to judge."""
    assert Store(ROOT / "data").days() == [] and Store(ROOT / "data").load_runs() == []


def test_workflow_passes_every_backend_key_and_commits_even_on_failure():
    workflow = (ROOT / ".github/workflows/radar.yml").read_text(encoding="utf-8")
    personal = workflow.split("- name: Read today's papers", 1)[1].split("- name:", 1)[0]
    from paper_radar.backends import KEY_ENV

    for key in KEY_ENV.values():
        assert f"{key}: ${{{{ secrets.{key} }}}}" in personal, f"a fork that sets {key} would be told it is missing"
    commit = workflow.split("- name: Commit audit trail", 1)[1].split("run:", 1)[0]
    assert "always()" in commit
    assert len(re.findall(r"- cron:", workflow)) > 1 and "paper_radar due" in workflow
