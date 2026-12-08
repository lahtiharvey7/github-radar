# GitHub Radar

Every Monday this repo sweeps all of GitHub and files one issue labeled `radar` with what changed. Last week's issue closes automatically, so the open one is always current.

## What each digest covers

| Section | Source | Why it matters |
| --- | --- | --- |
| Rising new repos | Repos created in the last 7 days, ranked by stars | Spot tools before they are mainstream |
| Breakout repos | Repos created in the last 30 days with 1,000+ stars | Confirmed momentum, any topic |
| Trending | github.com/trending, weekly | What developers are starring right now |
| Topic pulse | New repos in each topic listed in `config.json` | Coverage of areas you choose |
| Releases | Recent releases of the repos in `release_watch` | Catch breaking changes in tools you run |
| Student Pack changes | education.github.com/pack, diffed against last week | New or changed free offers to claim |
| USD bounties | Open issues labeled bounty that name a dollar amount | Paid work, with crypto-token payouts filtered out |

A 🆕 marks a repo the radar has never listed before; `state/seen.json` remembers what it has shown.

## Run it

- **Automatically:** every Monday at 13:17 UTC.
- **Now:** Actions → Weekly radar → Run workflow.
- **Locally:** `python -m radar --dry-run` prints the digest without filing anything. Set `GITHUB_TOKEN` to avoid low anonymous rate limits.

No dependencies beyond Python 3.10+. Tests: `python -m unittest discover -s tests`.

## Change what it sweeps

Edit `config.json`: day windows, star thresholds, topics, the repos to watch for releases, and the minimum bounty in dollars. A push that touches config or code runs the tests only; the next scheduled or manual run uses the new settings.

## Cost

A run takes about two minutes of Actions time, roughly 8 minutes a month, well inside the private-repo allowance included with GitHub Pro.
