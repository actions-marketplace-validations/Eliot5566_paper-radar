"""Post a radar's daily must-reads to Bluesky and Mastodon.

`paper-radar post -c radars/agents.toml` writes one short post per network:

    Agents Radar · 2026-12-16
    1,412 new papers read, 4 must-read:
    • Title of the first paper (94%)
    • ...
    https://you.github.io/repo/public/agents/

Each network turns on only when its environment variables are set, and a radar posts
at most once per day per network: `posts.jsonl` in the radar's data folder records
what was sent, so a re-run of the workflow never posts twice.

`paper-radar post --weekly` posts the week's best picks instead, linking to weekly.html,
once per ISO week per network (recorded as day "week-2026-W52").

* Bluesky   BLUESKY_HANDLE + BLUESKY_APP_PASSWORD (an app password, not your login),
            BLUESKY_SERVICE (default https://bsky.social)
* Mastodon  MASTODON_URL (your instance, e.g. https://mastodon.social) + MASTODON_TOKEN
            (an access token with write:statuses)
"""

from __future__ import annotations

import json
import os
import urllib.error
from datetime import datetime, timezone
from typing import Any, Callable

from .config import Config
from .http import post_json
from .scoring import Decision, rank
from .store import Store

LIMITS = {"bluesky": 300, "mastodon": 500}


def compose(config: Config, day: str, decisions: list[Decision], limit: int, *, top: int = 3) -> str | None:
    """The post text, or None when there is nothing worth posting (no must-read)."""
    must = [d for d in rank(decisions) if d.band == "must_read"]
    if not must:
        return None
    link = config.output.site_url
    head = f"{config.title} · {day}\n{len(decisions):,} new papers read, {len(must)} must-read:"
    tail = f"\n{link}" if link else ""
    budget = limit - len(head) - len(tail)
    picks = must[:top]
    while picks:
        room = budget // len(picks) - len("\n•  (100%)")
        if room >= 30:
            break
        picks = picks[:-1]
    lines = [f"\n• {_cut(d.paper.title, room)} ({round(d.relevance * 100)}%)" for d in picks]
    text = head + "".join(lines) + tail
    return text if len(text) <= limit else (head + tail)[:limit]


def compose_week(config: Config, week: str, items: list[tuple[str, Decision]], judged: int, limit: int,
                 *, top: int = 3) -> str | None:
    """The weekly post: the week's best picks, linking to weekly.html. None when nothing was shortlisted."""
    from .render import week_picks

    picks = [d for _, d in week_picks(items, top=top)]
    if not picks:
        return None
    site = config.output.site_url.rstrip("/")
    link = f"{site}/weekly.html" if site else ""
    head = f"{config.title} · best of week {week.split('-W')[1]}\n{judged:,} new papers read this week. Top picks:"
    tail = f"\n{link}" if link else ""
    budget = limit - len(head) - len(tail)
    while picks:
        room = budget // len(picks) - len("\n•  (100%)")
        if room >= 30:
            break
        picks = picks[:-1]
    lines = [f"\n• {_cut(d.paper.title, room)} ({round(d.relevance * 100)}%)" for d in picks]
    text = head + "".join(lines) + tail
    return text if len(text) <= limit else (head + tail)[:limit]


def _cut(text: str, room: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= room else text[: room - 1].rstrip() + "…"


def _link_facets(text: str, url: str) -> list[dict[str, Any]]:
    """Bluesky does not auto-link URLs; it wants their UTF-8 byte offsets."""
    if not url or url not in text:
        return []
    start = len(text[: text.index(url)].encode("utf-8"))
    return [{"index": {"byteStart": start, "byteEnd": start + len(url.encode("utf-8"))},
             "features": [{"$type": "app.bsky.richtext.facet#link", "uri": url}]}]


def post_bluesky(text: str, url: str, env: dict[str, str], poster: Callable[..., Any] = post_json) -> str:
    service = (env.get("BLUESKY_SERVICE") or "https://bsky.social").strip().rstrip("/")
    # Secrets pasted from a profile page often carry a leading "@" or a trailing space,
    # and Bluesky answers either with a bare 401.
    handle = env["BLUESKY_HANDLE"].strip().removeprefix("@")
    try:
        session = poster(f"{service}/xrpc/com.atproto.server.createSession",
                         {"identifier": handle, "password": env["BLUESKY_APP_PASSWORD"].strip()})
    except urllib.error.HTTPError as error:
        if error.code in (400, 401):
            raise RuntimeError(
                f"Bluesky login refused (HTTP {error.code}) for handle {handle!r}. Check that "
                "BLUESKY_HANDLE is the full handle (e.g. name.bsky.social) and BLUESKY_APP_PASSWORD "
                "is an app password (xxxx-xxxx-xxxx-xxxx), not the account password."
            ) from error
        raise
    record = {"$type": "app.bsky.feed.post", "text": text,
              "createdAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"), "langs": ["en"]}
    facets = _link_facets(text, url)
    if facets:
        record["facets"] = facets
    created = poster(f"{service}/xrpc/com.atproto.repo.createRecord",
                     {"repo": session["did"], "collection": "app.bsky.feed.post", "record": record},
                     headers={"Authorization": f"Bearer {session['accessJwt']}"})
    return str(created.get("uri", ""))


def announce_bluesky(
    text: str,
    env: dict[str, str],
    *,
    pin: bool = False,
    poster: Callable[..., Any] = post_json,
    getter: Callable[..., str] | None = None,
) -> str:
    """Post one free-text announcement and optionally pin it to the profile. Returns its at:// uri."""
    import re

    from .http import http_get

    getter = getter or http_get
    service = (env.get("BLUESKY_SERVICE") or "https://bsky.social").strip().rstrip("/")
    handle = env["BLUESKY_HANDLE"].strip().removeprefix("@")
    session = poster(f"{service}/xrpc/com.atproto.server.createSession",
                     {"identifier": handle, "password": env["BLUESKY_APP_PASSWORD"].strip()})
    auth = {"Authorization": f"Bearer {session['accessJwt']}"}
    record: dict[str, Any] = {"$type": "app.bsky.feed.post", "text": text,
                              "createdAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                              "langs": ["en"]}
    facets = [f for url in re.findall(r"https://\S+", text) for f in _link_facets(text, url)]
    if facets:
        record["facets"] = facets
    created = poster(f"{service}/xrpc/com.atproto.repo.createRecord",
                     {"repo": session["did"], "collection": "app.bsky.feed.post", "record": record}, headers=auth)
    if pin:
        query = f"repo={session['did']}&collection=app.bsky.actor.profile&rkey=self"
        try:
            current = json.loads(getter(f"{service}/xrpc/com.atproto.repo.getRecord?{query}", headers=auth))
            profile = dict(current.get("value") or {})
        except urllib.error.HTTPError as error:
            if error.code not in (400, 404):  # no profile record yet
                raise
            profile = {}
        profile["$type"] = "app.bsky.actor.profile"
        profile["pinnedPost"] = {"uri": created["uri"], "cid": created["cid"]}
        poster(f"{service}/xrpc/com.atproto.repo.putRecord",
               {"repo": session["did"], "collection": "app.bsky.actor.profile", "rkey": "self", "record": profile},
               headers=auth)
    return str(created.get("uri", ""))


def post_mastodon(text: str, env: dict[str, str], poster: Callable[..., Any] = post_json) -> str:
    instance = env["MASTODON_URL"].strip().rstrip("/")
    created = poster(f"{instance}/api/v1/statuses", {"status": text, "visibility": "public", "language": "en"},
                     headers={"Authorization": f"Bearer {env['MASTODON_TOKEN'].strip()}"})
    return str(created.get("url", ""))


def _already_posted(store: Store, day: str) -> set[str]:
    path = store.root / "posts.jsonl"
    if not path.exists():
        return set()
    done = set()
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                record = json.loads(line)
                if record.get("day") == day:
                    done.add(record.get("network", ""))
    return done


def post_day(
    config: Config,
    day: str | None = None,
    *,
    env: dict[str, str] | None = None,
    dry_run: bool = False,
    poster: Callable[..., Any] = post_json,
    log: Callable[[str], None] = print,
    weekly: bool = False,
) -> list[str]:
    """Post one day's must-reads, or with `weekly` the week's best (the week holding `day`).

    Returns the networks posted to; never raises for a network.
    """
    env = dict(os.environ if env is None else env)
    store = Store(config.data_path)
    days = store.days()
    if not days:
        log("No runs yet; nothing to post.")
        return []
    day = day or days[-1]
    if weekly:
        from .render import iso_week

        week = iso_week(day)
        in_week = [d for d in days if iso_week(d) == week]
        items = [(d, x) for d in in_week for x in store.load_decisions(d)]
        judged = sum(len(store.load_decisions(d)) for d in in_week)
        key = f"week-{week}"
        make = lambda limit: compose_week(config, week, items, judged, limit)  # noqa: E731
        link = config.output.site_url.rstrip("/") + "/weekly.html" if config.output.site_url else ""
        what = f"week {week}"
    else:
        decisions = store.load_decisions(day)
        key = day
        make = lambda limit: compose(config, day, decisions, limit)  # noqa: E731
        link = config.output.site_url
        what = day
    networks = {
        "bluesky": bool(env.get("BLUESKY_HANDLE", "").strip() and env.get("BLUESKY_APP_PASSWORD", "").strip()),
        "mastodon": bool(env.get("MASTODON_URL", "").strip() and env.get("MASTODON_TOKEN", "").strip()),
    }
    done = _already_posted(store, key)
    sent: list[str] = []
    for network, configured in networks.items():
        text = make(LIMITS[network])
        if text is None:
            log(f"{config.title} {what}: nothing shortlisted, not posting.")
            return sent
        if dry_run:
            log(f"--- {network} ({len(text)}/{LIMITS[network]} characters) ---\n{text}")
            continue
        if not configured:
            continue
        if network in done:
            log(f"{network}: already posted {config.title} for {what}.")
            continue
        try:
            if network == "bluesky":
                ref = post_bluesky(text, link, env, poster)
            else:
                ref = post_mastodon(text, env, poster)
        except Exception as error:  # a social post must never fail the radar
            log(f"  ! {network} post failed: {error}")
            continue
        store.root.mkdir(parents=True, exist_ok=True)
        with (store.root / "posts.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"day": key, "network": network, "ref": ref,
                                     "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}) + "\n")
        log(f"{network}: posted {config.title} for {what} {ref}")
        sent.append(network)
    return sent
