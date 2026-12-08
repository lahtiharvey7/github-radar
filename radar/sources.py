"""Each source returns plain data; failures are reported, not fatal."""

from __future__ import annotations

import datetime as dt

from . import github_api as gh
from .parsers import is_spam, parse_pack_offers, parse_trending, usd_amount


def _repo_row(item: dict) -> dict:
    return {
        "name": item["full_name"],
        "stars": item.get("stargazers_count", 0),
        "language": item.get("language") or "",
        "description": (item.get("description") or "").strip(),
        "topics": item.get("topics", [])[:5],
        "created": (item.get("created_at") or "")[:10],
        "license": ((item.get("license") or {}).get("spdx_id") or ""),
    }


def _clean(items: list[dict], limit: int) -> list[dict]:
    rows = [_repo_row(i) for i in items]
    return [r for r in rows if not is_spam(r["name"], r["description"])][:limit]


def rising_repos(days: int, min_stars: int, limit: int) -> list[dict]:
    """New repos across all of GitHub, ranked by stars gained since creation."""
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    items = gh.search("repositories", f"created:>{since} stars:>{min_stars}",
                      sort="stars", per_page=min(limit + 15, 100))
    return _clean(items, limit)


def topic_pulse(topics: list[str], days: int, per_topic: int) -> dict[str, list[dict]]:
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    out = {}
    for topic in topics:
        items = gh.search("repositories", f"topic:{topic} created:>{since}",
                          sort="stars", per_page=per_topic + 15)
        out[topic] = _clean(items, per_topic)
    return out


def trending(period: str, limit: int) -> list[dict]:
    page = gh.fetch_text(f"https://github.com/trending?since={period}")
    rows = [r for r in parse_trending(page) if not is_spam(r["name"], r["description"])]
    return rows[:limit]


def recent_releases(repos: list[str], days: int, per_repo: int = 2) -> list[dict]:
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    found = []
    for repo in repos:
        try:
            releases = gh.get(f"/repos/{repo}/releases", per_page=10)
        except gh.GitHubError as err:
            found.append({"repo": repo, "error": str(err)[:120]})
            continue
        recent = []
        for rel in releases:
            published = rel.get("published_at")
            if not published or rel.get("draft"):
                continue
            when = dt.datetime.fromisoformat(published.replace("Z", "+00:00"))
            if when >= cutoff:
                recent.append({
                    "repo": repo,
                    "tag": rel.get("tag_name", ""),
                    "name": (rel.get("name") or "").strip(),
                    "url": rel.get("html_url", ""),
                    "date": published[:10],
                    "prerelease": rel.get("prerelease", False),
                })
        # Busy repos ship many tags a week: keep the newest stable ones, then pre-releases.
        recent.sort(key=lambda r: (r["prerelease"], r["date"] and -int(r["date"].replace("-", ""))))
        shown = recent[:per_repo]
        if len(recent) > per_repo:
            shown[-1] = dict(shown[-1], more=len(recent) - per_repo)
        found += shown
    return found


def pack_offers() -> dict[str, str]:
    return parse_pack_offers(gh.fetch_text("https://education.github.com/pack"))


def usd_bounties(days: int, min_usd: float, limit: int) -> list[dict]:
    """Open bounty issues paid in plain dollars, largest first."""
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    # Separate queries: in one combined query, small crypto bounties fill all 100 slots.
    queries = [f'label:"💎 Bounty" state:open is:issue created:>{since}',
               f'label:bounty state:open is:issue created:>{since}']
    rows, seen = [], set()
    for query in queries:
        for item in gh.search("issues", query, sort="created", per_page=100):
            if item["html_url"] in seen:
                continue
            seen.add(item["html_url"])
            labels = " ".join(lbl.get("name", "") for lbl in item.get("labels", []))
            head = f"{item.get('title', '')} {labels}"
            body = (item.get("body") or "")[:600]
            amount = usd_amount(head) or usd_amount(f"{head} {body}", guard=head)
            if amount is None or amount < min_usd:
                continue
            rows.append({
                "repo": item["repository_url"].split("/repos/", 1)[1],
                "title": item.get("title", "").strip(),
                "url": item.get("html_url", ""),
                "usd": amount,
                "created": item.get("created_at", "")[:10],
                "comments": item.get("comments", 0),
            })
    rows.sort(key=lambda r: r["usd"], reverse=True)
    return rows[:limit]
