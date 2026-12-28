"""Run the weekly sweep: python -m radar [--dry-run]."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import sys

from . import github_api as gh
from . import sources
from .digest import render
from .parsers import diff_offers

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE = ROOT / "state"
MAX_ISSUE = 65000  # GitHub rejects issue bodies over 65,536 characters
SOURCES = ("rising", "breakout", "trending", "topic pulse", "releases", "bounties", "student pack")


def load_json(path: pathlib.Path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def collect(cfg: dict) -> tuple[dict, list[str]]:
    data: dict = {"config": cfg, "date": dt.date.today().isoformat()}
    errors: list[str] = []

    def attempt(label, fn, *args):
        try:
            return fn(*args)
        except Exception as err:  # one broken source must not sink the digest
            errors.append(f"{label}: {type(err).__name__}: {str(err)[:160]}")
            return None

    r, b = cfg["rising"], cfg["breakout"]
    data["rising_week"] = attempt("rising", sources.rising_repos, r["days"], r["min_stars"], r["limit"]) or []
    data["rising_month"] = attempt("breakout", sources.rising_repos, b["days"], b["min_stars"], b["limit"]) or []
    t = cfg["trending"]
    # A week-old hit would otherwise fill both tables.
    rising = {row["name"] for row in data["rising_week"]}
    data["rising_month"] = [row for row in data["rising_month"] if row["name"] not in rising]
    data["trending"] = attempt("trending", sources.trending, t["period"], t["limit"]) or []
    tp = cfg["topic_pulse"]
    if tp["topics"]:
        data["topic_pulse"] = attempt("topic pulse", sources.topic_pulse, tp["topics"], tp["days"], tp["per_topic"]) or {}
    data["releases"] = attempt("releases", sources.recent_releases, cfg["release_watch"], cfg["rising"]["days"]) or []
    unavailable = [r for r in data["releases"] if "error" in r]
    errors += [f"release watch {r['repo']}: {r['error']}" for r in unavailable]
    if unavailable and len(unavailable) >= len(cfg["release_watch"]):
        errors.append("releases: no watched repo could be read")
    bo = cfg["bounties"]
    data["bounties"] = attempt("bounties", sources.usd_bounties, bo["days"], bo["min_usd"], bo["limit"]) or []

    offers = attempt("student pack", sources.pack_offers)
    if offers:
        old = load_json(STATE / "pack_offers.json", None)
        data["pack_first_run"] = old is None
        data["pack_diff"] = diff_offers(old or offers, offers)
        data["pack_count"] = len(offers)
        data["_offers"] = offers
    else:
        data["pack_diff"] = None
    return data, errors


def listed_names(data: dict) -> set[str]:
    names = {r["name"] for key in ("rising_week", "rising_month", "trending") for r in data.get(key, [])}
    for rows in data.get("topic_pulse", {}).values():
        names |= {r["name"] for r in rows}
    return names


def file_issue(repo: str, title: str, body: str, label: str) -> str:
    try:
        gh.request("POST", f"/repos/{repo}/labels",
                   body={"name": label, "color": "0e8a16", "description": "Weekly GitHub Radar digest"})
    except gh.GitHubError:
        pass  # label already exists
    previous = gh.get(f"/repos/{repo}/issues", labels=label, state="open", per_page=20)
    # File the new digest first: if that fails, last week's stays open.
    issue = gh.request("POST", f"/repos/{repo}/issues", body={"title": title, "body": body, "labels": [label]})
    try:  # assigning the owner is what makes GitHub notify them
        gh.request("POST", f"/repos/{repo}/issues/{issue['number']}/assignees", body={"assignees": [repo.split("/")[0]]})
    except gh.GitHubError as err:  # an organization can't be assigned
        print(f"Could not assign the owner: {err}", file=sys.stderr)
    for old in previous:
        try:
            gh.request("PATCH", f"/repos/{repo}/issues/{old['number']}", body={"state": "closed", "state_reason": "completed"})
        except gh.GitHubError as err:  # the new digest is out, so its state must still be saved
            print(f"Could not close #{old['number']}: {err}", file=sys.stderr)
    return issue["html_url"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="print the digest instead of filing an issue")
    args = parser.parse_args()

    cfg = json.loads((ROOT / "config.json").read_text())
    seen = set(load_json(STATE / "seen.json", []))
    data, errors = collect(cfg)
    body = render(data, seen, errors)
    if len(body) > MAX_ISSUE:
        body = body[:MAX_ISSUE].rsplit("\n", 1)[0] + "\n\n_Cut to fit GitHub's size limit. Lower the limits in `config.json` to see everything._"
    title = f"GitHub Radar: week of {data['date']}"

    if args.dry_run:
        print(f"# {title}\n\n{body}")
        return 0

    repo = os.environ["GITHUB_REPOSITORY"]
    url = file_issue(repo, title, body, cfg.get("issue_label", "radar"))
    print(f"Filed {url}")

    # Remember only what was actually posted, in case the digest was cut.
    shown = {name for name in listed_names(data) if f"(https://github.com/{name})" in body}
    STATE.mkdir(exist_ok=True)
    (STATE / "seen.json").write_text(json.dumps(sorted(seen | shown), indent=0))
    # Keep the old snapshot if the changes were cut, so next week reports them.
    if data.get("_offers") and "## Student Developer Pack changes" in body and "## Bounties" in body:
        (STATE / "pack_offers.json").write_text(json.dumps(data["_offers"], indent=1, sort_keys=True))
    # Fail loudly only if every source failed, so a partial week still files. One unavailable
    # repo on the release watch list is not a failed source.
    enabled = [s for s in SOURCES if {"topic pulse": cfg["topic_pulse"]["topics"], "releases": cfg["release_watch"]}.get(s, True)]
    return 1 if all(any(e.startswith(f"{s}:") for e in errors) for s in enabled) else 0


if __name__ == "__main__":
    sys.exit(main())
