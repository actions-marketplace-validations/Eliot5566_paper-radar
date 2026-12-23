"""Issue #2: a feed that silently returns nothing must not look healthy forever."""

from datetime import date, timedelta

from paper_radar.jev import MockBackend
from paper_radar.pipeline import empty_streak, run
from paper_radar.store import Store

from .conftest import make_config

MONDAY = date(2026, 9, 21)
DEMO_DAY = date(2026, 9, 22)


def quiet(_):
    pass


def _empty_config(tmp_path, **output):
    empty = tmp_path / "empty.xml"
    empty.write_text('<rss version="2.0"><channel></channel></rss>', encoding="utf-8")
    config = make_config(tmp_path, sources=[{"type": "arxiv", "file": str(empty)}])
    for key, value in output.items():
        setattr(config.output, key, value)
    return config


def test_streak_counts_last_run_per_day_and_stops_at_a_real_day():
    runs = [
        {"day": "2026-09-18", "fetched": 400, "source_failures": []},
        {"day": "2026-09-21", "fetched": 0, "source_failures": []},
        {"day": "2026-09-22", "fetched": 0, "source_failures": []},
        {"day": "2026-09-22", "fetched": 0, "source_failures": []},  # a re-run of the same day
    ]
    assert empty_streak(runs) == 2
    # A source that raised is reported on its own day; it does not count as silent.
    assert empty_streak(runs + [{"day": "2026-09-23", "fetched": 0, "source_failures": [{"source": "arxiv"}]}]) == 0
    assert empty_streak(runs + [{"day": "2026-09-23", "fetched": 5, "source_failures": []}]) == 0


def test_quiet_days_stay_quiet_until_the_streak_reaches_the_limit(tmp_path):
    config = _empty_config(tmp_path)
    days = [MONDAY + timedelta(days=i) for i in range(3)]
    results = [run(config, MockBackend(), today=d, notify=False, log=quiet) for d in days]
    assert [bool(r.alert) for r in results] == [False, False, True]
    runs = Store(config.data_path).load_runs()
    assert "alert" not in runs[0] and "3 run days in a row" in runs[-1]["alert"]
    assert "This radar may be stuck" in (config.site_path / "index.html").read_text(encoding="utf-8")


def test_a_normal_day_clears_the_front_page_notice(tmp_path):
    from .conftest import make_config as fresh_config

    config = _empty_config(tmp_path, empty_alert_runs=1)
    assert run(config, MockBackend(), today=MONDAY, notify=False, log=quiet).alert
    demo = fresh_config(tmp_path)  # same data and site dirs, real demo feed
    result = run(demo, MockBackend(), today=DEMO_DAY, notify=False, log=quiet)
    assert result.judged and not result.alert
    assert "This radar may be stuck" not in (demo.site_path / "index.html").read_text(encoding="utf-8")


def test_zero_turns_the_alert_off(tmp_path):
    config = _empty_config(tmp_path, empty_alert_runs=0)
    for i in range(5):
        assert not run(config, MockBackend(), today=MONDAY + timedelta(days=i), notify=False, log=quiet).alert


def test_cli_warns_in_actions_and_strict_exits_3(tmp_path, monkeypatch, capsys):
    import shutil
    from pathlib import Path

    from paper_radar.cli import main

    root = Path(__file__).resolve().parents[1]
    shutil.copyfile(root / "radar.toml", tmp_path / "radar.toml")
    empty = tmp_path / "empty.xml"
    empty.write_text('<rss version="2.0"><channel></channel></rss>', encoding="utf-8")
    text = (tmp_path / "radar.toml").read_text(encoding="utf-8")
    import re

    # Point every source at the empty file and alert on the first empty day.
    text = re.sub(r"(?ms)^\[\[sources\]\].*?(?=^\[(?!\[sources))", "", text)
    text += f'\n[[sources]]\ntype = "arxiv"\nfile = "{empty.as_posix()}"\n'
    text = re.sub(r"(?m)^empty_alert_runs = \d+", "empty_alert_runs = 1", text)
    assert "empty_alert_runs = 1" in text
    (tmp_path / "radar.toml").write_text(text, encoding="utf-8")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    args = ["run", "-c", str(tmp_path / "radar.toml"), "--backend", "mock", "--no-notify", "--date", "2026-09-21"]
    assert main(args) == 0
    assert "::warning title=Paper Radar: empty feed::" in capsys.readouterr().out
    assert main(args[:-1] + ["2026-09-22", "--strict"]) == 3
