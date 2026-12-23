"""Daily pages carry link-preview tags, per-paper permalinks, share links and an author badge."""

from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit

from paper_radar.config import Config
from paper_radar.models import Paper
from paper_radar.render import anchor, badge_markdown, render_day, render_directory
from paper_radar.scoring import Decision

STATS = {"judged": 706, "must_read": 1, "maybe": 1, "excluded": 0, "tokens": 0, "cost": 0.01, "seconds": 1}


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta: dict[str, str] = {}
        self.ids: list[str] = []
        self.hrefs: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            key = a.get("property") or a.get("name")
            if key:
                self.meta[key] = a.get("content") or ""
        if a.get("id"):
            self.ids.append(a["id"])
        if tag == "a" and a.get("href"):
            self.hrefs.append(a["href"])


def _config(site_url="https://example.github.io/radar/"):
    config = Config(title="Agents Radar")
    config.output.site_url = site_url
    return config


def _decisions():
    must = Paper(id="arxiv:2612.32086", source="arxiv", title="OrdersLab: Self-Evolving Agents", abstract="a",
                 url="https://arxiv.org/abs/2612.32086")
    maybe = Paper(id="arxiv:2612.1", source="arxiv", title="A maybe paper", abstract="b", url="https://arxiv.org/abs/2612.1")
    return [Decision(must, 0.97, "must_read", {}, {}), Decision(maybe, 0.8, "maybe", {}, {})]


def _parse(page: str) -> Tags:
    tags = Tags()
    tags.feed(page)
    return tags


def test_day_page_has_link_preview_tags_naming_the_top_pick():
    tags = _parse(render_day(_config(), "2026-12-22", _decisions(), STATS))
    assert tags.meta["og:title"] == "Agents Radar · 2026-12-22"
    assert tags.meta["og:url"] == "https://example.github.io/radar/2026-12-22.html"
    assert tags.meta["description"].startswith("1 must-read out of 706 new papers")
    assert "OrdersLab" in tags.meta["og:description"]
    assert tags.meta["og:image"].startswith("https://") and tags.meta["twitter:card"] == "summary_large_image"


def test_cards_have_permalinks_and_share_links_to_them():
    tags = _parse(render_day(_config(), "2026-12-22", _decisions(), STATS))
    assert anchor("arxiv:2612.32086") == "p-arxiv-2612-32086"
    assert "p-arxiv-2612-32086" in tags.ids and "p-arxiv-2612-1" in tags.ids
    permalink = "https://example.github.io/radar/2026-12-22.html#p-arxiv-2612-32086"
    bsky = next(h for h in tags.hrefs if h.startswith("https://bsky.app/intent/compose"))
    text = parse_qs(urlsplit(bsky).query)["text"][0]
    assert text == f"Must-read on Agents Radar: OrdersLab: Self-Evolving Agents {permalink}"
    x = next(h for h in tags.hrefs if h.startswith("https://x.com/intent/post"))
    assert parse_qs(urlsplit(x).query)["url"] == [permalink]


def test_badge_only_on_must_reads_and_links_back():
    page = render_day(_config(), "2026-12-22", _decisions(), STATS)
    assert page.count('class="badge"') == 1
    md = badge_markdown(_config(), "2026-12-22", "arxiv:2612.32086")
    assert md.startswith("[![Paper Radar must-read · Agents Radar](https://img.shields.io/badge/Paper%20Radar-must--read")
    assert md.endswith("(https://example.github.io/radar/2026-12-22.html#p-arxiv-2612-32086)")


def test_without_a_site_url_sharing_falls_back_to_the_paper_and_no_badge():
    page = render_day(_config(site_url=""), "2026-12-22", _decisions(), STATS)
    tags = _parse(page)
    assert "og:url" not in tags.meta
    assert 'class="badge"' not in page
    bsky = next(h for h in tags.hrefs if h.startswith("https://bsky.app/intent/compose"))
    assert parse_qs(urlsplit(bsky).query)["text"][0].endswith("https://arxiv.org/abs/2612.32086")


def test_share_never_carries_a_non_http_paper_link():
    evil = Paper(id="rss:x", source="rss", title="t", abstract="a", url="javascript:alert(1)")
    page = render_day(_config(site_url=""), "2026-12-22", [Decision(evil, 0.97, "must_read", {}, {})], STATS)
    assert "javascript:" not in page and "intent/compose" not in page


def test_directory_has_preview_tags():
    tags = _parse(render_directory([]))
    assert tags.meta["og:title"] and tags.meta["og:image"].startswith("https://")


def test_rebuild_accepts_base_dir(tmp_path):
    # `paper-radar rebuild -c radars/agents.toml --base-dir .` crashed with AttributeError.
    from paper_radar.cli import main

    import shutil
    from pathlib import Path

    shutil.copyfile(Path(__file__).resolve().parents[1] / "radar.toml", tmp_path / "radar.toml")
    assert main(["rebuild", "-c", str(tmp_path / "radar.toml"), "--base-dir", str(tmp_path)]) == 0
    assert (tmp_path / "site" / "index.html").is_file()
