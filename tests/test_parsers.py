import json
import pathlib
import tempfile
import unittest
import urllib.error
from unittest import mock

from radar import __main__ as radar_main
from radar import github_api as gh
from radar.digest import render
from radar.parsers import diff_offers, is_spam, parse_pack_offers, parse_trending, usd_amount

TRENDING = """
<article class="Box-row">
  <h2 class="h3 lh-condensed"><a href="/acme/widget" class="Link">acme / widget</a></h2>
  <p class="col-9 color-fg-muted my-1 pr-4">A &amp; B tool</p>
  <span itemprop="programmingLanguage">Python</span>
  <span class="d-inline-block float-sm-right">1,234 stars this week</span>
</article>
<article class="Box-row">
  <h2 class="h3"><a href="/foo/bar">foo / bar</a></h2>
  <span class="d-inline-block float-sm-right">87 stars this week</span>
</article>
"""

PACK = """
<h4 class="f5">About Name.com</h4><p class="mb-3">Domains</p>
<h5>Offer</h5><p>Free domain for a year <img src="https://x/y?sig=abc"></p>
<p>Get help at Name.com support</p>
<h4 class="f5">About Heroku</h4><p>PaaS</p><p>$13 per month for 24 months</p>
"""


class TrendingTests(unittest.TestCase):
    def test_parses_rows(self):
        rows = parse_trending(TRENDING)
        self.assertEqual([r["name"] for r in rows], ["acme/widget", "foo/bar"])
        self.assertEqual(rows[0]["period_stars"], 1234)
        self.assertEqual(rows[0]["description"], "A & B tool")
        self.assertEqual(rows[0]["language"], "Python")
        self.assertEqual(rows[1]["description"], "")

    def test_strips_button_labels_before_description(self):
        page = """<article class="Box-row"><h2><a href="/VoltAgent/awesome-design-md">x</a></h2>
        <p>Sponsor Star VoltAgent / awesome-design-md A collection of DESIGN.md files</p>
        <span>6,680 stars this week</span></article>"""
        self.assertEqual(parse_trending(page)[0]["description"], "A collection of DESIGN.md files")

    def test_empty_page(self):
        self.assertEqual(parse_trending("<html></html>"), [])


class PackTests(unittest.TestCase):
    def test_offers_and_diff(self):
        offers = parse_pack_offers(PACK)
        self.assertEqual(set(offers), {"Name.com", "Heroku"})
        self.assertNotIn("sig=", offers["Name.com"])
        newer = dict(offers, Heroku="$5 per month", Stripe="credits")
        del newer["Name.com"]
        self.assertEqual(diff_offers(offers, newer),
                         {"added": ["Stripe"], "removed": ["Name.com"], "changed": ["Heroku"]})


class BountyTests(unittest.TestCase):
    def test_usd(self):
        self.assertEqual(usd_amount("[$250] Fix login bug"), 250)
        self.assertEqual(usd_amount("Bounty $1,500 for parser"), 1500)
        self.assertEqual(usd_amount("Reward: 300 USD"), 300)
        self.assertEqual(usd_amount("Bounty: $2.5k"), 2500)
        self.assertEqual(usd_amount("$5k USD for the port"), 5000)
        self.assertEqual(usd_amount("Reward: 1.25k USD"), 1250)
        self.assertEqual(usd_amount("Reward: 99.50 USD"), 99.5)
        self.assertEqual(usd_amount("$50 keyboard fix"), 50)

    def test_rejects_crypto_and_missing(self):
        self.assertIsNone(usd_amount("Bounty 1 of 3: Contract review - 5 USDC"))
        self.assertIsNone(usd_amount("[100 JNZ] Discord bot example"))
        self.assertIsNone(usd_amount("$50 in ETH for docs"))
        self.assertIsNone(usd_amount("Add dark mode"))


class SpamTests(unittest.TestCase):
    def test_spam(self):
        self.assertTrue(is_spam("someone/coregold-usdt-vcc-openai-gpt6-billing-bypass-guide"))
        self.assertTrue(is_spam("x/Uncensored-AI-Image-Video-Generator"))
        self.assertTrue(is_spam("x/Hentai-Park"))
        self.assertTrue(is_spam("x/ai-image-video-generators-no-filter"))
        self.assertTrue(is_spam("x/content-client", "跨平台成人内容聚合客户端"))
        self.assertFalse(is_spam("n8n-io/n8n", "Fair-code workflow automation"))


class DigestTests(unittest.TestCase):
    def test_render_handles_empty_sources(self):
        cfg = {"rising": {"days": 7}, "breakout": {"days": 30}, "topic_pulse": {"days": 30},
               "bounties": {"min_usd": 50}}
        text = render({"config": cfg, "date": "2026-12-08", "pack_diff": None}, set(), ["trending: boom"])
        self.assertIn("Nothing this week", text)
        self.assertIn("trending: boom", text)

    def test_marks_new_repos(self):
        cfg = {"rising": {"days": 7}, "breakout": {"days": 30}, "topic_pulse": {"days": 30},
               "bounties": {"min_usd": 50}}
        row = {"name": "a/b", "stars": 10, "language": "Go", "license": "MIT", "description": "x|y"}
        text = render({"config": cfg, "date": "d", "rising_week": [row], "pack_diff": None}, {"c/d"}, [])
        self.assertIn("a/b](https://github.com/a/b) 🆕", text)
        self.assertIn("x\\|y", text)


class FilingTests(unittest.TestCase):
    def test_a_cut_digest_only_remembers_what_it_showed(self):
        cfg = json.loads((radar_main.ROOT / "config.json").read_text())
        rows = [{"name": f"o/r{i:04d}", "stars": 1, "language": "", "license": "", "description": "d" * 100}
                for i in range(900)]
        data = {"config": cfg, "date": "d", "rising_week": rows, "pack_diff": None}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(radar_main, "collect", return_value=(data, [])), \
                mock.patch.object(radar_main, "file_issue", return_value="u") as filed, mock.patch("builtins.print"), \
                mock.patch.object(radar_main, "STATE", pathlib.Path(tmp)), mock.patch("sys.argv", ["radar"]), \
                mock.patch.dict("os.environ", GITHUB_REPOSITORY="o/r"):
            radar_main.main()
            seen = json.loads((pathlib.Path(tmp) / "seen.json").read_text())
        body = filed.call_args[0][2]
        self.assertLess(len(body), 65536)
        self.assertTrue(0 < len(seen) < 900)
        self.assertTrue(all(f"/{name})" in body for name in seen))

    def test_exit_code_reports_only_a_total_failure(self):
        down = mock.Mock(side_effect=gh.GitHubError("down"))
        cfg = json.loads((radar_main.ROOT / "config.json").read_text())
        ok = {"rising_repos": [], "trending": [], "topic_pulse": {}, "usd_bounties": [], "pack_offers": {}}
        for everything_down, expected in ((True, 1), (False, 0)):
            sources = {n: down if everything_down else mock.Mock(return_value=v) for n, v in ok.items()}
            with tempfile.TemporaryDirectory() as tmp, mock.patch.multiple(radar_main.sources, **sources), \
                    mock.patch.object(gh, "get", down), mock.patch.object(radar_main, "file_issue", return_value="u"), \
                    mock.patch.object(radar_main, "STATE", pathlib.Path(tmp)), mock.patch("builtins.print"), \
                    mock.patch("sys.argv", ["radar"]), mock.patch.dict("os.environ", GITHUB_REPOSITORY="o/r"):
                self.assertTrue(cfg["release_watch"])
                self.assertEqual(radar_main.main(), expected)

    def test_new_issue_is_filed_before_old_one_closes(self):
        calls = []
        with mock.patch.object(gh, "get", return_value=[{"number": 7}]), \
                mock.patch.object(gh, "request", side_effect=lambda m, p, **k: calls.append((m, p)) or {"html_url": "u", "number": 8}):
            radar_main.file_issue("o/r", "t", "b", "radar")
        self.assertEqual(calls[1:], [("POST", "/repos/o/r/issues"), ("POST", "/repos/o/r/issues/8/assignees"), ("PATCH", "/repos/o/r/issues/7")])

    def test_reads_are_retried_and_writes_are_not(self):
        for method, expected in (("GET", 3), ("POST", 1)):
            with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("down")) as opened, \
                    mock.patch("time.sleep"):
                with self.assertRaises(gh.GitHubError):
                    gh.request(method, "/x")
            self.assertEqual(opened.call_count, expected)


if __name__ == "__main__":
    unittest.main()
