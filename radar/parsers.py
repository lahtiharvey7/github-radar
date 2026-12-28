"""Pure parsing helpers (no network), so they can be unit tested."""

from __future__ import annotations

import hashlib
import html
import re

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")


def strip_tags(fragment: str) -> str:
    return WS_RE.sub(" ", html.unescape(TAG_RE.sub(" ", fragment))).strip()


# --- GitHub Trending -------------------------------------------------------

ARTICLE_SPLIT = re.compile(r'<article[^>]*class="[^"]*Box-row[^"]*"[^>]*>')
REPO_HREF = re.compile(r'<h2[^>]*>.*?href="/([^/"]+/[^/"]+)"', re.S)
DESC = re.compile(r"<p[^>]*>(.*?)</p>", re.S)
PERIOD_STARS = re.compile(r"([\d,]+)\s+stars?\s+(?:today|this week|this month)")
LANG = re.compile(r'itemprop="programmingLanguage"[^>]*>([^<]+)<')


def parse_trending(page: str) -> list[dict]:
    """Return trending repos in page order: name, description, language, period_stars."""
    repos = []
    for chunk in ARTICLE_SPLIT.split(page)[1:]:
        chunk = chunk.split("</article>", 1)[0]
        m = REPO_HREF.search(chunk)
        if not m:
            continue
        desc = DESC.search(chunk)
        stars = PERIOD_STARS.search(chunk)
        lang = LANG.search(chunk)
        owner, repo = m.group(1).split("/", 1)
        text = strip_tags(desc.group(1)) if desc else ""
        # Some rows lead with button labels and "owner / repo"; keep only the description.
        text = re.sub(r"^.*?\b" + re.escape(owner) + r"\s*/\s*" + re.escape(repo) + r"\s*", "", text, flags=re.I)
        repos.append({
            "name": m.group(1),
            "description": text,
            "language": lang.group(1).strip() if lang else "",
            "period_stars": int(stars.group(1).replace(",", "")) if stars else 0,
        })
    return repos


# --- Student Developer Pack -------------------------------------------------

ABOUT_RE = re.compile(r'<h4[^>]*>\s*About\s+(.+?)\s*</h4>', re.S)


def parse_pack_offers(page: str) -> dict[str, str]:
    """Map each Student Pack partner to a short fingerprint of its offer text.

    The text between one partner's "About X" heading and the next is the offer
    block. Signed image URLs change on every request, so tags are stripped before
    hashing; only the visible words count.
    """
    offers: dict[str, str] = {}
    matches = list(ABOUT_RE.finditer(page))
    for i, m in enumerate(matches):
        name = strip_tags(m.group(1))
        end = matches[i + 1].start() if i + 1 < len(matches) else len(page)
        text = strip_tags(page[m.end():end])
        text = text.split("Get help at", 1)[0].strip()
        if name and name not in offers:
            offers[name] = text[:400]
    return offers


def diff_offers(old: dict[str, str], new: dict[str, str]) -> dict[str, list]:
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    changed = sorted(k for k in set(old) & set(new) if _fp(old[k]) != _fp(new[k]))
    return {"added": added, "removed": removed, "changed": changed}


def _fp(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


# --- Bounties ---------------------------------------------------------------

# A dollar amount that is not followed by a crypto ticker (USDC, USDT) or token name.
USD_RE = re.compile(r"(?:\$\s?(\d[\d,]*(?:\.\d+)?)(k\b)?(?![\d,]*\s*(?:USDC|USDT|JNZ|ETH|SOL))"
                    r"|(?<![\d.,])(\d[\d,]*(?:\.\d+)?)(k)?\s*USD\b(?!C|T))", re.I)
CRYPTO_RE = re.compile(r"\b(usdc|usdt|eth|sol|btc|tokens|jnz|web3|airdrop|crypto)\b", re.I)


def usd_amount(text: str, guard: str | None = None) -> float | None:
    """Return the largest plain-USD amount named in text, or None.

    If `guard` (default: text itself) names a crypto payment, return None, because
    those bounties were the bulk of low-value results when this was built.
    """
    if CRYPTO_RE.search(text if guard is None else guard):
        return None
    amounts = []
    for m in USD_RE.finditer(text):
        raw = m.group(1) or m.group(3)
        thousands = 1000 if m.group(2) or m.group(4) else 1
        try:
            amounts.append(float(raw.replace(",", "")) * thousands)
        except ValueError:
            continue
    return max(amounts) if amounts else None


# --- Spam -------------------------------------------------------------------

SPAM_RE = re.compile(r"usdt|\bvcc\b|billing-bypass|bypass-guide|crack(ed)?\b|keygen|airdrop|free-tier-proxy|uncensored|unfiltered[- ]ai|no[-_ ]filter|nsfw|hentai|porn|futa\b|成人|activator\b", re.I)


def is_spam(name: str, description: str = "") -> bool:
    """Repos that farm stars to sell payment workarounds, cracks, crypto schemes or adult content."""
    return bool(SPAM_RE.search(name) or SPAM_RE.search(description or ""))
