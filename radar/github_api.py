"""Minimal GitHub REST client built on the standard library."""

from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
USER_AGENT = "github-radar/1.0"


class GitHubError(RuntimeError):
    pass


def _token() -> str | None:
    return os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")


def request(method: str, path: str, params: dict | None = None, body: dict | None = None,
            retries: int = 3) -> dict | list:
    url = path if path.startswith("http") else API + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = json.dumps(body).encode() if body is not None else None
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": USER_AGENT,
    }
    token = _token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if data is not None:
        headers["Content-Type"] = "application/json"

    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as err:
            # Search API secondary rate limits come back as 403/429: wait and retry.
            if err.code in (403, 429) and method == "GET" and attempt < retries - 1:
                wait = int(err.headers.get("Retry-After") or 20 * (attempt + 1))
                time.sleep(min(wait, 90))
                continue
            if err.code >= 500 and method == "GET" and attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
                continue
            detail = err.read().decode(errors="replace")[:300]
            raise GitHubError(f"{method} {url} -> {err.code}: {detail}") from err
        except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError) as err:
            if method != "GET" or attempt == retries - 1:  # never repeat a write that may have landed
                raise GitHubError(f"{method} {url} failed: {err}") from err
            time.sleep(5 * (attempt + 1))
    raise GitHubError(f"{method} {url} failed after {retries} attempts")


def get(path: str, **params) -> dict | list:
    return request("GET", path, params=params or None)


def search(kind: str, query: str, sort: str | None = None, per_page: int = 30) -> list[dict]:
    params = {"q": query, "per_page": per_page}
    if sort:
        params["sort"] = sort
        params["order"] = "desc"
    result = request("GET", f"/search/{kind}", params=params)
    # Pause between searches to stay under the 30-per-minute search limit.
    time.sleep(2.5)
    return result.get("items", []) if isinstance(result, dict) else []


def fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")
