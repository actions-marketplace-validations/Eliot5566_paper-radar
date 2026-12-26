"""Static site (GitHub Pages) and RSS feed. Self-contained HTML, no JS, light + dark."""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from email.utils import format_datetime
from typing import Any
from urllib.parse import quote, urlencode
from xml.sax.saxutils import escape as xml_escape

from . import REPO_URL, __version__
from .config import Config
from .feedback import issue_url
from .questions import PAPER_TYPES
from .scoring import Decision, rank

TYPE_LABELS = {k: k.replace("_", " ") for k in PAPER_TYPES}

# Link previews on Bluesky, X, LinkedIn and chat apps. A raw GitHub URL, so a fork
# gets a working card too without shipping a binary inside the package.
BLUESKY_URL = "https://bsky.app/profile/eliot5566.bsky.social"  # where the public radars post daily
SOCIAL_IMAGE = "https://raw.githubusercontent.com/Eliot5566/paper-radar/main/docs/social-preview.png"

CSS = """
:root{--bg:#f6f6f3;--surface:#fff;--text:#1a1b1e;--muted:#5d6168;--border:#e2e2dc;--accent:#2563eb;
--must:#0b7a53;--must-bg:#e6f4ee;--maybe:#9a6412;--maybe-bg:#fbf1e1;--chip:#eef1f8;--track:#e3e6ee;--warn-bg:#fff7e0;--warn:#7a5a00}
@media (prefers-color-scheme:dark){:root{--bg:#0e1014;--surface:#161a21;--text:#e7e9ec;--muted:#9aa0a8;--border:#2a303b;
--accent:#7ea6ff;--must:#44c99a;--must-bg:#12281f;--maybe:#e3ad55;--maybe-bg:#2b2112;--chip:#1e2430;--track:#2a3140;--warn-bg:#2b250f;--warn:#e9cf7a}}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans TC","PingFang TC",sans-serif}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
.wrap{max-width:820px;margin:0 auto;padding:0 16px}
header.top{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:18px 0 8px}
.brand{display:flex;align-items:center;gap:10px;font-weight:650;letter-spacing:-.01em}
.brand svg{width:26px;height:26px;color:var(--accent)}
nav a{margin-left:14px;font-size:14px;color:var(--muted)}
.hero{padding:18px 0 8px}
.hero h1{font-size:28px;line-height:1.2;margin:0 0 4px;letter-spacing:-.02em}
.hero p.sub{margin:0;color:var(--muted)}
.funnel{display:grid;grid-template-columns:1fr auto 1fr auto 1fr;align-items:center;gap:8px;margin:18px 0 10px}
.stage{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:12px 14px}
.stage b{display:block;font-size:26px;font-variant-numeric:tabular-nums;letter-spacing:-.02em}
.stage span{font-size:13px;color:var(--muted)}
.stage.must{border-color:var(--must);background:var(--must-bg)}.stage.must b{color:var(--must)}
.arrow{color:var(--muted);font-size:18px}
.meta{font-size:13px;color:var(--muted);margin:0 0 6px;font-variant-numeric:tabular-nums}
.banner{background:var(--warn-bg);color:var(--warn);border-radius:10px;padding:10px 12px;font-size:14px;margin:12px 0}
.by .discuss{color:var(--accent)}
.banner .why{display:block;margin-top:4px;font-size:12.5px;opacity:.8;font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
h2{font-size:18px;margin:28px 0 10px;display:flex;align-items:baseline;gap:8px}
h2 small{font-weight:400;color:var(--muted);font-size:14px}
.card{background:var(--surface);border:1px solid var(--border);border-radius:14px;padding:14px 16px;margin:10px 0}
.card.must_read{border-left:4px solid var(--must)}.card.maybe{border-left:4px solid var(--maybe)}
.row{display:flex;flex-wrap:wrap;align-items:center;gap:6px;font-size:12.5px}
.pct{font-weight:700;font-variant-numeric:tabular-nums;font-size:13px;padding:2px 8px;border-radius:999px}
.must_read .pct{background:var(--must-bg);color:var(--must)}.maybe .pct{background:var(--maybe-bg);color:var(--maybe)}
.tag{background:var(--chip);border-radius:999px;padding:2px 8px;color:var(--muted)}
.card h3{font-size:16.5px;line-height:1.35;margin:8px 0 4px;letter-spacing:-.01em}
.by{margin:0;color:var(--muted);font-size:13px}
.tldr{margin:8px 0 0;font-size:14.5px}
.why{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.why .chip{display:inline-flex;align-items:center;gap:6px;background:var(--chip);border-radius:8px;padding:3px 8px;font-size:12.5px}
.meter{width:44px;height:6px;border-radius:3px;background:var(--track);overflow:hidden}
.meter i{display:block;height:100%;background:var(--accent)}
details{margin-top:8px}summary{cursor:pointer;color:var(--muted);font-size:13px}
details p{font-size:14px;margin:6px 0 0}
.id{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:11.5px;color:var(--muted)}
.foot{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-top:10px;flex-wrap:wrap}
.vote{font-size:12.5px;color:var(--muted)}
.vote a{display:inline-block;border:1px solid var(--border);border-radius:8px;padding:1px 8px;margin-left:6px;text-decoration:none}
.vote a:hover{border-color:var(--accent);text-decoration:none}
.list{background:var(--surface);border:1px solid var(--border);border-radius:14px;padding:4px 14px;margin:10px 0}
.list li{list-style:none;padding:8px 0;border-bottom:1px solid var(--border);font-size:14px}
.list li:last-child{border-bottom:0}.list ul{margin:0;padding:0}
.list .pct{background:var(--chip);color:var(--muted);margin-right:6px}
.empty{color:var(--muted);font-size:14px;padding:6px 0}
table{width:100%;border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums;background:var(--surface);border:1px solid var(--border);border-radius:12px;overflow:hidden}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--border)}th{color:var(--muted);font-weight:500}
footer{color:var(--muted);font-size:13px;padding:28px 0 40px}
footer code{font-size:12px}
.share{font-size:12.5px;color:var(--muted);display:inline-flex;flex-wrap:wrap;gap:4px;align-items:center}
.share a{display:inline-block;border:1px solid var(--border);border-radius:8px;padding:1px 8px;text-decoration:none}
.share a:hover{border-color:var(--accent);text-decoration:none}
.badge{margin-top:8px}.badge summary{font-size:12.5px}
.badge code{display:block;white-space:pre-wrap;word-break:break-all;background:var(--chip);border-radius:8px;padding:8px 10px;margin-top:6px;font-size:12px}
.card:target{outline:2px solid var(--accent);outline-offset:2px}
@media (max-width:560px){.funnel{grid-template-columns:1fr 1fr 1fr}.arrow{display:none}.stage b{font-size:22px}.hero h1{font-size:24px}}
"""

LOGO = (
    '<svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">'
    '<circle cx="16" cy="16" r="13" opacity=".35"/><circle cx="16" cy="16" r="8" opacity=".6"/>'
    '<circle cx="16" cy="16" r="2.5" fill="currentColor"/><path d="M16 16 L26 7" stroke-linecap="round"/></svg>'
)


def _e(text: Any) -> str:
    return html.escape(str(text if text is not None else ""), quote=True)


def _url(value: str) -> str:
    """Only http(s) links reach an href; feeds are untrusted input."""
    return _e(value) if str(value).lower().startswith(("http://", "https://")) else "#"


def _pct(value: float) -> str:
    return f"{round(value * 100)}%"


def _num(value: int) -> str:
    return f"{value:,}"


def _money(value: float | None) -> str:
    return f"≈ ${value:.4f}" if value is not None else "cost unknown"


SINGULAR = {
    "points": "point", "comments": "comment", "likes": "like", "reposts": "repost",
    "replies": "reply", "upvotes": "upvote",
}


def _metric(name: str, value: int) -> str:
    """"1 reply", not "1 replie" — chopping the s off "replies" does not work."""
    return f"{value:,} {SINGULAR.get(name, name) if value == 1 else name}"


def _authors(authors: list[str]) -> str:
    if not authors:
        return ""
    return ", ".join(authors[:3]) + (" et al." if len(authors) > 3 else "")


def day_stats(day: str, decisions: list[Decision], runs: list[dict[str, Any]], usage: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    day_runs = [r for r in runs if r.get("day") == day]
    # Costs belong to requests, including failed/repaired judgements and reruns.
    # Historical decision-only estimates cannot establish the full day's bill.
    accounted = [r for r in day_runs if r.get("billing") or not (r.get("judged") or r.get("failed"))]
    complete = bool(day_runs) and len(accounted) == len(day_runs) and all(r.get("cost_usd") is not None for r in day_runs)
    cost = sum(float(r["cost_usd"]) for r in day_runs) if complete else None
    tokens = sum(int(r.get("input_tokens") or 0) for r in day_runs) if day_runs else sum(d.input_tokens for d in decisions)
    if usage is not None:
        audits = [r for r in usage if r.get("day") == day]
        legacy = [r for r in day_runs if not r.get("billing") and (r.get("judged") or r.get("failed"))]
        # Aborted attempts have an audit but no normal run record. Count them
        # here, without counting the normal run's copy of its billing twice.
        audited_tokens = sum(int(r.get("input_tokens") or 0) for r in audits)
        run_tokens = sum(int(r.get("input_tokens") or 0) for r in day_runs if r.get("billing"))
        tokens = max(audited_tokens, run_tokens) + sum(int(r.get("input_tokens") or 0) for r in legacy)
        expected_requests = sum(int(r.get("billing", {}).get("requests") or 0) for r in day_runs)
        recorded_requests = sum(int(r.get("requests") or 0) for r in audits)
        missing_audit = recorded_requests < expected_requests or (bool(decisions) and not audits)
        complete = not legacy and not missing_audit and all(r.get("cost_usd") is not None for r in audits)
        cost = sum(float(r["cost_usd"]) for r in audits) if complete else None
    counts = {band: sum(1 for d in decisions if d.band == band) for band in ("must_read", "maybe", "excluded")}
    # From the run record, not from this process, so a rebuild keeps saying which source
    # was down on the day it was down. Only the LATEST run counts: the first version took
    # the union of every run that day, so after a source recovered the page kept saying
    # it "did not answer" — next to cards that source had just delivered.
    failed: dict[str, str] = {}
    recorded = [r for r in day_runs if "source_failures" in r]
    for failure in (recorded[-1].get("source_failures") or []) if recorded else []:
        failed[str(failure.get("source") or "?")] = str(failure.get("error") or "")
    return {
        "judged": len(decisions),
        "source_failures": [{"source": k, "error": v} for k, v in failed.items()],
        **counts,
        "tokens": tokens,
        "cost": cost,
        "seconds": sum(float(r.get("seconds") or 0) for r in day_runs),
        "fetched": sum(int(r.get("fetched") or 0) for r in day_runs),
        "backend": (day_runs[-1].get("backend") if day_runs else "") or "",
        "model": (day_runs[-1].get("model") if day_runs else "") or (decisions[0].model if decisions else ""),
    }


def anchor(paper_id: str) -> str:
    """A stable fragment id for one paper, so a card can be linked to directly."""
    return "p-" + (re.sub(r"[^A-Za-z0-9_-]+", "-", paper_id).strip("-") or "paper")


def _permalink(config: Config, day: str, paper_id: str) -> str:
    """The day page plus the card's fragment, or "" when the radar has no public site."""
    site = config.output.site_url.rstrip("/")
    return f"{site}/{day}.html#{anchor(paper_id)}" if site and day else ""


def _share(d: Decision, config: Config, day: str) -> str:
    """Share links. Plain intent URLs: nothing is posted until the reader presses send."""
    p = d.paper
    link = _permalink(config, day, p.id) or (p.url if str(p.url).lower().startswith(("http://", "https://")) else "")
    if not link:
        return ""
    lead = "Must-read" if d.band == "must_read" else "Worth a look"
    text = f"{lead} on {config.title}: {p.title}"
    if len(text) > 220:
        text = text[:219].rstrip() + "…"
    targets = [
        ("Bluesky", "https://bsky.app/intent/compose?" + urlencode({"text": f"{text} {link}"}, quote_via=quote)),
        ("X", "https://x.com/intent/post?" + urlencode({"text": text, "url": link}, quote_via=quote)),
        ("LinkedIn", "https://www.linkedin.com/sharing/share-offsite/?" + urlencode({"url": link}, quote_via=quote)),
    ]
    links = "".join(f'<a href="{_e(url)}" target="_blank" rel="noopener">{name}</a>' for name, url in targets)
    return f'<span class="share">Share{links}</span>'


def _badge_label(config: Config) -> str:
    return "must-read · " + (config.title.split("·")[-1].strip() or config.title)


def _shields(text: str) -> str:
    # shields.io static badges use "-" and "_" as separators, so literal ones are doubled.
    return quote(text.replace("-", "--").replace("_", "__"), safe="")


def badge_image(config: Config) -> str:
    return f"https://img.shields.io/badge/{_shields('Paper Radar')}-{_shields(_badge_label(config))}-0b7a53"


def badge_markdown(config: Config, day: str, paper_id: str) -> str:
    """A README badge an author can paste: "Paper Radar | must-read · <radar>" linking back here."""
    return f"[![Paper Radar {_badge_label(config)}]({badge_image(config)})]({_permalink(config, day, paper_id)})"


def _badge(d: Decision, config: Config, day: str) -> str:
    if d.band != "must_read" or not _permalink(config, day, d.paper.id):
        return ""
    return (
        '<details class="badge"><summary>Is this your paper? Add a badge to its README</summary>'
        f'<p><img src="{_e(badge_image(config))}" alt="Paper Radar {_e(_badge_label(config))}" height="20" loading="lazy"></p>'
        f"<code>{_e(badge_markdown(config, day, d.paper.id))}</code></details>"
    )


def _votes(d: Decision, feedback_repo: str | None) -> str:
    """Two links that open a pre-filled GitHub issue; `paper-radar harvest` turns them into labels."""
    if not feedback_repo:
        return ""
    p = d.paper
    yes = issue_url(feedback_repo, p.id, p.title, p.url, "yes")
    no = issue_url(feedback_repo, p.id, p.title, p.url, "no")
    return (
        f'<span class="vote">Useful?<a href="{_e(yes)}" title="Record this paper as relevant">👍</a>'
        f'<a href="{_e(no)}" title="Record this paper as not relevant">👎</a></span>'
    )


def _card(
    d: Decision,
    labels: dict[str, str],
    feedback_repo: str | None = "",
    *,
    config: Config | None = None,
    day: str = "",
) -> str:
    p = d.paper
    tags = [f'<span class="pct">{_pct(d.relevance)}</span>']
    if d.paper_type:
        tags.append(f'<span class="tag">{_e(TYPE_LABELS.get(d.paper_type, d.paper_type))}</span>')
    if d.code is not None and d.code >= 0.6:
        tags.append('<span class="tag">code / data</span>')
    tags.append(f'<span class="tag">{_e(p.source)}</span>')
    why = "".join(
        f'<span class="chip" title="P(match) = {v:.2f}"><span class="meter"><i style="width:{round(v * 100)}%"></i></span>'
        f"{_e(labels.get(k, k))} {_pct(v)}</span>"
        for k, v in d.top_interests()
    )
    if p.metrics:
        # Shown because it is useful context, kept out of `state()` because the model is
        # never asked to compare numbers and this radar does not rank by popularity.
        tags.append(f'<span class="tag">{_e(" · ".join(_metric(k, v) for k, v in p.metrics.items()))}</span>')
    meta = " · ".join(x for x in [_authors(p.authors), ", ".join(p.categories[:3])] if x)
    summary = f'<p class="tldr">{_e(d.summary)}</p>' if d.summary else ""
    abstract = f"<details><summary>Abstract</summary><p>{_e(p.abstract)}</p></details>" if p.abstract else ""
    discuss = (
        f'<a class="discuss" href="{_url(p.discussion)}">discussion</a>'
        if p.discussion and p.discussion != p.url
        else ""
    )
    # The folded copies are listed rather than dropped: the page should admit what it
    # decided not to show you.
    if p.duplicates:
        items = "".join(
            f'<li><a href="{_url(str(x.get("url") or ""))}">{_e(str(x.get("title") or ""))}</a>'
            f' <span class="tag">{_e(str(x.get("source") or ""))}</span></li>'
            for x in p.duplicates
        )
        also = (
            f"<details><summary>Same story elsewhere ({len(p.duplicates)})</summary>"
            f'<div class="list"><ul>{items}</ul></div></details>'
        )
    else:
        also = ""
    share = _share(d, config, day) if config is not None else ""
    badge = _badge(d, config, day) if config is not None else ""
    return (
        f'<article class="card {d.band}" id="{anchor(p.id)}"><div class="row">{"".join(tags)}</div>'
        f'<h3><a href="{_url(p.url)}">{_e(p.title)}</a></h3>'
        f'<p class="by">{_e(meta)}{" · " if meta and discuss else ""}{discuss}</p>{summary}<div class="why">{why}</div>{abstract}{also}{badge}'
        f'<div class="foot"><span class="id">{_e(p.id)}</span>{share}{_votes(d, feedback_repo)}</div></article>'
    )


def social_meta(title: str, description: str, url: str = "") -> str:
    """Description, Open Graph and Twitter card tags, so a shared link shows a card."""
    tags = [
        f'<meta name="description" content="{_e(description)}">',
        '<meta property="og:type" content="website"><meta property="og:site_name" content="Paper Radar">',
        f'<meta property="og:title" content="{_e(title)}">',
        f'<meta property="og:description" content="{_e(description)}">',
        f'<meta property="og:image" content="{SOCIAL_IMAGE}">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<meta name="twitter:title" content="{_e(title)}">',
        f'<meta name="twitter:description" content="{_e(description)}">',
        f'<meta name="twitter:image" content="{SOCIAL_IMAGE}">',
    ]
    if url:
        tags.append(f'<meta property="og:url" content="{_e(url)}"><link rel="canonical" href="{_e(url)}">')
    return "".join(tags)


def _page(config: Config, title: str, body: str, *, description: str = "", url: str = "") -> str:
    feed = "feed.xml"
    description = description or f"{config.title}: new papers read against plain-English interests, with the few worth opening kept."
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{_e(title)}</title>"
        f"{social_meta(title, description, url)}"
        f'<link rel="alternate" type="application/rss+xml" title="{_e(config.title)}" href="{feed}">'
        f'<link rel="alternate" type="application/rss+xml" title="{_e(config.title)} · weekly" href="weekly.xml">'
        f"<style>{CSS}</style></head><body><div class=\"wrap\">"
        f'<header class="top"><a class="brand" href="index.html">{LOGO}<span>{_e(config.title)}</span></a>'
        f'<nav><a href="index.html">Latest</a><a href="weekly.html">This week</a><a href="archive.html">Archive</a>'
        f'<a href="{feed}">RSS</a></nav></header>'
        f"{body}"
        f'<footer>Built with <a href="{REPO_URL}">Paper Radar</a> v{__version__}. Percentages are the model\'s '
        "probability that a paper matches your interest statement, not a quality score. "
        "Every decision is logged in <code>data/decisions/</code>. Label a paper with "
        "<code>paper-radar label &lt;id&gt; yes|no</code>, then run <code>paper-radar calibrate</code>.</footer>"
        "</div></body></html>"
    )


def render_day(
    config: Config,
    day: str,
    decisions: list[Decision],
    stats: dict[str, Any],
    *,
    mock: bool = False,
    notice: str = "",
) -> str:
    labels = {i.id: i.display for i in config.interests}
    ex_labels = {e.id: e.display for e in config.exclusions}
    votes_repo = config.output.feedback_repo
    ranked = rank(decisions)
    must = [d for d in ranked if d.band == "must_read"]
    maybe = [d for d in ranked if d.band == "maybe"]
    near = [d for d in ranked if d.band == "skip"][: config.output.near_misses]
    excluded = [d for d in ranked if d.band == "excluded"]

    engine = stats.get("model") or "?"
    if stats.get("backend"):
        engine += f" via {stats['backend']}"
    meta_bits = []
    if stats.get("seconds"):
        meta_bits.append(f"{stats['seconds']:.0f} s")
    meta_bits.append(f"{_num(stats['tokens'])} input tokens")
    if not mock:
        meta_bits.append("judging " + _money(stats.get("cost")))
    meta_bits.append(engine)

    banner = ""
    if notice:
        banner += f'<div class="banner warn"><b>This radar may be stuck.</b> {_e(notice)}</div>'
    if mock:
        banner = (
            '<div class="banner"><b>Offline demo.</b> These papers are fictional samples and the scores come from '
            "a keyword heuristic, not Jev. Add a TypeSafe or OpenRouter key to run the real model.</div>"
        )
    # A source that was down looks exactly like a strict filter: "1 read → 1 must-read"
    # with no explanation. Say which feed was missing, so the number can be read properly.
    for failure in stats.get("source_failures") or []:
        banner += (
            f'<div class="banner warn"><b>{_e(failure["source"])} did not answer on this run.</b> '
            "The counts below cover the sources that did. "
            f'<span class="why">{_e(failure["error"])}</span></div>'
        )

    body = [
        '<section class="hero">',
        f"<h1>{_e(day)}</h1>",
        f'<p class="sub">{_e(config.output.tagline or "Every new paper was read against your interests. These are the ones worth your time.")}</p>',
        banner,
        '<div class="funnel">',
        f'<div class="stage"><b>{_num(stats["judged"])}</b><span>papers read</span></div><div class="arrow">→</div>',
        f'<div class="stage"><b>{_num(len(must) + len(maybe))}</b><span>shortlisted</span></div><div class="arrow">→</div>',
        f'<div class="stage must"><b>{_num(len(must))}</b><span>must-read</span></div>',
        "</div>",
        f'<p class="meta">{_e(" · ".join(meta_bits))}</p>',
        "</section>",
        f'<h2>Must-read <small>≥ {_pct(config.thresholds.must_read)}</small></h2>',
        "".join(_card(d, labels, votes_repo, config=config, day=day) for d in must) or '<p class="empty">Nothing crossed the must-read bar today.</p>',
        f'<h2>Maybe <small>{_pct(config.thresholds.maybe)} to {_pct(config.thresholds.must_read)}</small></h2>',
        "".join(_card(d, labels, votes_repo, config=config, day=day) for d in maybe) or '<p class="empty">No maybes today.</p>',
    ]
    if near:
        items = "".join(
            f'<li><span class="pct">{_pct(d.relevance)}</span><a href="{_url(d.paper.url)}">{_e(d.paper.title)}</a>'
            f"{_votes(d, votes_repo)}</li>"
            for d in near
        )
        body.append(
            f"<details><summary>Near misses ({len(near)}): just under your maybe bar, useful for tuning thresholds"
            f'</summary><div class="list"><ul>{items}</ul></div></details>'
        )
    if excluded:
        items = "".join(
            f'<li><a href="{_url(d.paper.url)}">{_e(d.paper.title)}</a> '
            f'<span class="tag">{_e(", ".join(ex_labels.get(k, k) for k in d.excluded_by))}</span></li>'
            for d in excluded
        )
        body.append(
            f"<details><summary>Filtered by your exclusions ({len(excluded)})</summary>"
            f'<div class="list"><ul>{items}</ul></div></details>'
        )
    if must or maybe:
        picks = must or maybe
        lead = f"{len(must)} must-read{'s' if len(must) != 1 else ''}" if must else f"{len(maybe)} worth a look"
        description = f"{lead} out of {_num(stats['judged'])} new papers. Top pick: {picks[0].paper.title}"
    else:
        description = ""
    site = config.output.site_url.rstrip("/")
    url = f"{site}/{day}.html" if site and day[:4].isdigit() else ""
    return _page(config, f"{config.title} · {day}", "".join(body), description=description[:300], url=url)


def iso_week(day: str) -> str:
    """"2026-W52" for a YYYY-MM-DD day. ISO weeks start on Monday."""
    year, week, _ = datetime.fromisoformat(day).isocalendar()
    return f"{year}-W{week:02d}"


def week_range(week: str) -> tuple[str, str]:
    """Monday and Sunday of an ISO week such as "2026-W52"."""
    year, num = week.split("-W")
    monday = datetime.fromisocalendar(int(year), int(num), 1).date()
    sunday = datetime.fromisocalendar(int(year), int(num), 7).date()
    return monday.isoformat(), sunday.isoformat()


def week_picks(items: list[tuple[str, Decision]], top: int) -> list[tuple[str, Decision]]:
    """The week's best shortlisted papers: must-reads first, then by relevance, one card per paper."""
    best: dict[str, tuple[str, Decision]] = {}
    for day, d in items:
        if d.band not in ("must_read", "maybe"):
            continue
        held = best.get(d.paper.id)
        if held is None or d.relevance > held[1].relevance:
            best[d.paper.id] = (day, d)
    ranked = sorted(best.values(), key=lambda x: (x[1].band != "must_read", -x[1].relevance, x[0]))
    return ranked[:top]


def render_week(
    config: Config,
    week: str,
    items: list[tuple[str, Decision]],
    *,
    judged: int,
    days: list[str],
    top: int = 10,
    weeks: list[str] | None = None,
) -> str:
    """One page per ISO week: the best of every day's shortlist, for readers who do not want daily."""
    labels = {i.id: i.display for i in config.interests}
    picks = week_picks(items, top)
    must = sum(1 for _, d in items if d.band == "must_read")
    monday, sunday = week_range(week)
    cards = "".join(
        f'<p class="meta">{_e(day)}</p>{_card(d, labels, config.output.feedback_repo, config=config, day=day)}'
        for day, d in picks
    )
    others = ""
    if weeks:
        links = " · ".join(
            f'<a href="week-{_e(w)}.html">{_e(w)}</a>' if w != week else f"<b>{_e(w)}</b>" for w in sorted(weeks, reverse=True)[:12]
        )
        others = f'<p class="meta">Other weeks: {links}</p>'
    body = (
        '<section class="hero">'
        f"<h1>Week {_e(week.split('-W')[1])}: the {len(picks)} best</h1>"
        f'<p class="sub">{_e(monday)} to {_e(sunday)}. The top picks of {len(days)} daily run{"s" if len(days) != 1 else ""}, '
        "for when once a week is enough.</p>"
        '<div class="funnel">'
        f'<div class="stage"><b>{_num(judged)}</b><span>papers read</span></div><div class="arrow">→</div>'
        f'<div class="stage"><b>{_num(must)}</b><span>must-read this week</span></div><div class="arrow">→</div>'
        f'<div class="stage must"><b>{_num(len(picks))}</b><span>picked here</span></div>'
        "</div></section>"
        f"<h2>Top {len(picks)} <small>must-reads first, then by match</small></h2>"
        + (cards or '<p class="empty">Nothing was shortlisted this week.</p>')
        + others
    )
    description = (
        f"The {len(picks)} best of {_num(judged)} new papers, {monday} to {sunday}. Top pick: {picks[0][1].paper.title}"
        if picks
        else f"{config.title}, week of {monday}."
    )
    site = config.output.site_url.rstrip("/")
    url = f"{site}/week-{week}.html" if site else ""
    return _page(config, f"{config.title} · week {week}", body, description=description[:300], url=url)


def render_archive(config: Config, rows: list[tuple[str, dict[str, Any]]], weeks: list[str] | None = None) -> str:
    week_links = (
        '<p class="meta">Weekly picks: '
        + " · ".join(f'<a href="week-{_e(w)}.html">{_e(w)}</a>' for w in sorted(weeks or [], reverse=True))
        + "</p>"
        if weeks
        else ""
    )
    lines = "".join(
        f'<tr><td><a href="{_e(day)}.html">{_e(day)}</a></td><td>{_num(s["judged"])}</td>'
        f'<td>{_num(s["maybe"] + s["must_read"])}</td><td>{_num(s["must_read"])}</td><td>{_money(s.get("cost"))}</td></tr>'
        for day, s in sorted(rows, reverse=True)
    )
    body = (
        '<section class="hero"><h1>Archive</h1><p class="sub">Every run, newest first.</p></section>'
        f"{week_links}"
        "<table><thead><tr><th>Day</th><th>Read</th><th>Shortlisted</th><th>Must-read</th><th>Judging cost</th></tr></thead>"
        f"<tbody>{lines}</tbody></table>"
    )
    return _page(config, f"{config.title} · Archive", body)


def render_feed(config: Config, items: list[tuple[str, Decision]], *, name: str = "feed.xml", title: str = "") -> str:
    """RSS 2.0 of must-read + maybe. Subscribe in any reader, or in Zotero (File > New Feed)."""
    labels = {i.id: i.display for i in config.interests}
    site = config.output.site_url.rstrip("/")
    now = format_datetime(datetime.now(timezone.utc))
    entries = []
    for day, d in items:
        p = d.paper
        star = "★ " if d.band == "must_read" else ""
        why = ", ".join(f"{labels.get(k, k)} {_pct(v)}" for k, v in d.top_interests())
        desc = f"<p><b>{_pct(d.relevance)}</b> · {why}</p>"
        if d.summary:
            desc += f"<p>{html.escape(d.summary)}</p>"
        desc += f"<p>{html.escape(p.abstract)}</p>"
        try:
            pub = format_datetime(datetime.fromisoformat(day).replace(tzinfo=timezone.utc))
        except ValueError:
            pub = now
        entries.append(
            "<item>"
            f"<title>{xml_escape(star + p.title)}</title><link>{xml_escape(p.url)}</link>"
            f'<guid isPermaLink="false">{xml_escape(p.id)}</guid><pubDate>{pub}</pubDate>'
            + "".join(f"<category>{xml_escape(c)}</category>" for c in p.categories[:5])
            + (f"<author>{xml_escape(', '.join(p.authors[:6]))}</author>" if p.authors else "")
            + f"<description>{xml_escape(desc)}</description></item>"
        )
    self_link = f'<atom:link href="{xml_escape(site)}/{name}" rel="self" type="application/rss+xml"/>' if site else ""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
        f"<title>{xml_escape(title or config.title)}</title><link>{xml_escape(site or REPO_URL)}</link>"
        "<description>Papers selected by Paper Radar</description>"
        f"<lastBuildDate>{now}</lastBuildDate>{self_link}{''.join(entries)}</channel></rss>"
    )


DIRECTORY_CSS = """
.feeds{display:grid;gap:14px;margin:22px 0 8px}
.feed-card{border:1px solid var(--border);border-radius:12px;background:var(--surface);padding:16px 18px}
.feed-card h2{margin:0 0 2px;font-size:17px;letter-spacing:-.01em}
.feed-card h2 a{color:inherit}
.feed-card .sub{margin:0 0 10px;color:var(--muted);font-size:14px}
.counts{display:flex;flex-wrap:wrap;gap:6px;align-items:baseline;font-size:14px;color:var(--muted);margin:0 0 10px}
.counts b{color:var(--text);font-variant-numeric:tabular-nums}
.counts .hit{color:var(--must)}
.peek{margin:0 0 12px;padding:0;list-style:none;font-size:14px}
.peek li{margin:2px 0;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.links{display:flex;gap:8px;flex-wrap:wrap}
.links a{display:inline-block;border:1px solid var(--border);border-radius:999px;padding:4px 12px;font-size:14px}
.quiet{color:var(--muted);font-size:14px}
.cta{border:1px solid var(--border);border-radius:12px;background:var(--surface);padding:16px 18px;margin:18px 0}
.cta h2{margin:0 0 6px;font-size:16px}
.cta p{margin:0;color:var(--muted);font-size:14px}
"""


def render_directory(radars: list[dict[str, Any]], *, title: str = "Paper Radar · live feeds") -> str:
    """A directory of every public radar, so a visitor can subscribe without forking anything.

    Each card carries the feed's own numbers from today, because "247 read, 14 kept" says
    more about what the thing does than any description of it.
    """
    # _url() sanitises links that came out of a paper feed and rewrites anything that is
    # not http(s) to "#". These are relative paths this function built, so they use _e().
    cards = []
    for r in radars:
        peek = "".join(f"<li>· {_e(t)}</li>" for t in r.get("top", [])[:3])
        counts = (
            f'<p class="counts"><b>{_num(r["judged"])}</b> read <span>→</span> '
            f'<b>{_num(r["shortlisted"])}</b> shortlisted <span>→</span> '
            f'<b class="hit">{_num(r["must_read"])}</b> worth opening '
            f'<span>· {_e(r["day"])} · judging {_money(r.get("cost"))}</span></p>'
            if r.get("judged") is not None
            else '<p class="counts quiet">No run recorded yet.</p>'
        )
        note = (
            f'<p class="counts quiet">⚠ {_e(", ".join(r["source_failures"]))} did not answer on this run.</p>'
            if r.get("source_failures")
            else ""
        )
        cards.append(
            f'<article class="feed-card"><h2><a href="{_e(r["url"])}">{_e(r["title"])}</a></h2>'
            f'<p class="sub">{_e(r["tagline"])}</p>{counts}{note}'
            + (f'<ul class="peek">{peek}</ul>' if peek else "")
            + f'<p class="links"><a href="{_e(r["url"])}">Open</a>'
            f'<a href="{_e(r["url"])}weekly.html">This week</a>'
            f'<a href="{_e(r["feed"])}">RSS</a></p></article>'
        )

    body = (
        '<section class="hero"><h1>Live feeds</h1>'
        '<p class="sub">Each one reads every new paper in its field each weekday and keeps the few that match. '
        "Take the RSS link — nothing to install, no key, no account.</p></section>"
        f'<div class="feeds">{"".join(cards)}</div>'
        '<section class="cta"><h2>Want one for your own interests?</h2>'
        f'<p>These are ordinary config files in the repo. Fork it, write what you care about in plain English, '
        f'and a GitHub Action publishes your own page and feed. <a href="{REPO_URL}">Paper Radar on GitHub</a>.</p>'
        "</section>"
    )
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{_e(title)}</title>"
        + social_meta(
            title,
            "Daily research feeds: every new paper in a field, judged against plain-English interests, "
            "with only the few that match kept.",
        )
        + f"<style>{CSS}{DIRECTORY_CSS}</style></head><body><div class=\"wrap\">"
        f'<header class="top"><a class="brand" href="index.html">{LOGO}<span>{_e(title)}</span></a>'
        f'<nav><a href="{BLUESKY_URL}">Bluesky</a><a href="{REPO_URL}">GitHub</a></nav></header>{body}'
        f'<footer>Built with <a href="{REPO_URL}">Paper Radar</a> v{__version__}. Percentages are the model\'s '
        "probability that a paper matches an interest statement, not a quality score. Every decision is logged "
        "in <code>data/</code>.</footer></div></body></html>"
    )
