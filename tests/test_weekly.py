"""Weekly picks: one page per ISO week, weekly.html for the latest, and a weekly RSS feed."""

import xml.etree.ElementTree as ET

from paper_radar.models import Paper
from paper_radar.pipeline import rebuild_site
from paper_radar.render import iso_week, week_picks, week_range
from paper_radar.scoring import Decision
from paper_radar.store import Store


def _d(pid, rel, band):
    return Decision(Paper(id=pid, source="arxiv", title=f"Paper {pid}", abstract="a", url=f"https://arxiv.org/abs/{pid}"),
                    rel, band, {}, {})


def test_iso_week_and_range():
    assert iso_week("2026-12-22") == "2026-W52"
    assert iso_week("2027-01-01") == "2026-W53"  # ISO year, not calendar year
    assert week_range("2026-W52") == ("2026-12-21", "2026-12-27")


def test_picks_put_must_reads_first_and_keep_one_card_per_paper():
    items = [
        ("2026-12-21", _d("a", 0.85, "maybe")),
        ("2026-12-21", _d("b", 0.96, "must_read")),
        ("2026-12-22", _d("c", 0.97, "must_read")),
        ("2026-12-22", _d("a", 0.90, "maybe")),  # seen again later with a higher score
        ("2026-12-22", _d("skip", 0.99, "skip")),
        ("2026-12-22", _d("x", 0.99, "excluded")),
    ]
    picks = week_picks(items, top=10)
    assert [d.paper.id for _, d in picks] == ["c", "b", "a"]
    assert picks[2] == ("2026-12-22", items[3][1])
    assert len(week_picks(items, top=2)) == 2


def test_rebuild_writes_week_pages_weekly_alias_and_feed(config):
    config.output.site_url = "https://example.github.io/r"
    config.output.weekly_top = 2
    store = Store(config.data_path)
    store.write_decisions("2026-12-15", [_d("old", 0.95, "must_read")])
    store.write_decisions("2026-12-21", [_d("a", 0.85, "maybe"), _d("b", 0.96, "must_read")])
    store.write_decisions("2026-12-22", [_d("c", 0.97, "must_read"), _d("d", 0.2, "skip")])
    rebuild_site(config, store)
    site = config.site_path
    assert (site / "week-2026-W51.html").is_file() and (site / "week-2026-W52.html").is_file()
    weekly = (site / "weekly.html").read_text(encoding="utf-8")
    assert weekly == (site / "week-2026-W52.html").read_text(encoding="utf-8")
    assert "Paper c" in weekly and "Paper b" in weekly and "Paper a" not in weekly  # top 2 only
    assert "Paper old" not in weekly and 'href="week-2026-W51.html"' in weekly
    assert 'content="https://example.github.io/r/week-2026-W52.html"' in weekly
    # Cards link back to the day they were picked on.
    assert "2026-12-22.html%23p-c" in weekly
    assert 'href="weekly.html">This week' in (site / "index.html").read_text(encoding="utf-8")
    assert "week-2026-W52.html" in (site / "archive.html").read_text(encoding="utf-8")
    feed = ET.fromstring((site / "weekly.xml").read_text(encoding="utf-8"))
    assert feed.findtext("channel/title").endswith("weekly picks")
    assert [i.findtext("title") for i in feed.iter("item")] == ["★ Paper c", "★ Paper b", "★ Paper old"]
    assert 'href="https://example.github.io/r/weekly.xml"' in ET.tostring(feed, encoding="unicode")


def test_no_runs_still_writes_weekly_files(config):
    rebuild_site(config, Store(config.data_path))
    assert (config.site_path / "weekly.html").is_file() and (config.site_path / "weekly.xml").is_file()
