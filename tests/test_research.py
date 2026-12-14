"""Run-scoped public research and exact citations, entirely offline."""

import hashlib
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/mongodb-diagnose/skills/mongodb-diagnose/scripts"
with patch.object(sys, "dont_write_bytecode", True), patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
    import research


BASE = "https://www.mongodb.com"
PAGE = BASE + "/docs/manual/indexes/"
API = "https://api.github.com/repos/mongodb/agent-skills"
RAW = "https://raw.githubusercontent.com/mongodb/agent-skills"


class ResearchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.book = self.root / "research/SOURCES.md"
        self.pages = self.root / "research/pages"
        self.calls = []
        self.responses = {}
        self.real_get = research._get
        self.enterContext(patch.object(research, "_get", side_effect=self.get))

    def get(self, url):
        self.calls.append(url)
        return self.responses.get(url, (404, "", b""))

    def fetch(self, url=PAGE, series="8.0", current="9.0"):
        return research.fetch(self.root, url, series, current)

    def quote(self, *args):
        return research.quote(self.root, list(args))

    def test_addresses(self):
        for url in (PAGE, BASE + "/products/cloud", BASE + "/company/blog/rss", BASE + "/legal/support",
                    API + "/releases/latest", API + "/releases/tags/v1.0.0", API + "/contents/skills?ref=main",
                    RAW + "/v1.2.0/path/refs/file.yml"):
            self.assertEqual(research.allowed(url), url)
        for prefix in ("mongodb.com", "https://mongodb.com"):
            self.assertEqual(research.allowed(prefix + "/docs/manual/indexes/"), PAGE)
        self.assertEqual(research.allowed("https://github.com/mongodb/agent-skills/blob/main/README.md"),
                         RAW + "/main/README.md")
        for url in ("http://www.mongodb.com/docs/", BASE + ".invalid/docs/", BASE + "@example.org/docs/",
                    BASE + "/docs/%2e/", PAGE + "../", PAGE + ".", PAGE + "/a", BASE + "/events",
                    BASE + "/community/forums", "file:///tmp/page", PAGE + "?q=private", PAGE + "?token=private",
                    RAW + "/pull/1/head/file", RAW + "/refs/head/file", RAW + "/cb11fb/README",
                    RAW + "/main/cb11fb0/README", RAW + "/main~1/file", API + "/issues/1",
                    API + "/contents/file?ref=012abcd", API + "/contents/file?ref=refs/pull/1/head"):
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "refused") as error:
                self.fetch(url)
            self.assertNotIn("private", str(error.exception))
        for bad in ("8.0.1", "../x", "9.0\n", "8x0"):
            with self.assertRaises(ValueError):
                self.fetch(series=bad)
            with self.assertRaises(ValueError):
                self.fetch(current=bad)
        self.assertFalse(self.calls)

    def test_series_redirect_tags_digest_and_deduplication(self):
        first = BASE + "/docs/v8.0/indexes.md?allTabs=true"
        last = BASE + "/docs/v8.0/core/indexes.md?allTabs=true"
        body = "# Indexes\nIndexes can help.\nCafé\n".encode()
        self.responses[first] = 302, "/docs/v8.0/core/indexes.md?allTabs=true&utm_source=other", b""
        self.responses[last] = 200, "", body
        out = self.fetch(PAGE + "?utm_source=a&allTabs=true&utm_source=b#test")
        self.assertIn("D-1 saved", out)
        self.assertIn("utm_source parameters removed: 3", out)
        self.assertIn("| Bytes | Fetched | UTM removed | SHA256 |", self.book.read_text())
        row = research.sources(self.root)["D-1"]
        self.assertEqual(row[2:6], [last, "pages/D-1.md", "series 8.0", str(len(body))])
        self.assertEqual(row[7:], ["3", hashlib.sha256(body).hexdigest()])
        self.assertNotIn("utm_source", self.book.read_text())
        self.assertEqual(self.quote("D-1", "Indexes can help."),
                         f'DOCUMENTED: "Indexes can help." {last.replace(".md", "/")} [D-1:2]')
        self.assertIn("D-1", self.fetch(PAGE + "?allTabs=true"))
        self.assertIn("D-1", self.fetch(last))
        self.assertEqual(self.calls, [first, last])
        self.assertEqual(len(research.sources(self.root)), 1)

    def test_fallback_note_and_release_notes(self):
        md = PAGE[:-1] + ".md"
        self.responses[md] = 200, "", b"Tab options on this page\nUse indexes."
        self.responses[BASE + "/docs/v8.0/indexes.md"] = 301, md, b""
        self.assertIn("?allTabs=true", self.fetch())
        self.assertIn("(different version: the current manual, running 8.0)", self.quote("D-1", "Use indexes."))
        self.assertIn("series 9.0", self.fetch(series="9.0"))
        release = BASE + "/docs/manual/release-notes/9.0"
        self.responses[release + ".md"] = 200, "", b"# Release"
        self.assertNotIn("different version", self.fetch(release + "/"))
        self.assertEqual(self.calls[-1], release + ".md")

    def test_series_redirect_to_unrelated_index_tries_manual_instead(self):
        index = BASE + "/docs/manual/"
        self.responses[BASE + "/docs/v8.0/indexes.md"] = 302, index, b""
        self.responses[index] = 200, "", b"Index of pages"
        self.responses[PAGE[:-1] + ".md"] = 200, "", b"Actual manual page"
        self.fetch()
        self.assertIn("different version", self.quote("D-1", "Actual manual page"))

    def test_concurrent_requests_share_verified_source(self):
        first = BASE + "/docs/v8.0/indexes.md"
        self.responses[first] = 200, "", b"Indexes\n" * 31
        with ThreadPoolExecutor(max_workers=4) as pool:
            outputs = list(pool.map(self.fetch, [PAGE] * 8))
        self.assertTrue(all("D-1" in output for output in outputs))
        self.assertEqual(self.calls, [first])
        self.assertEqual(len(self.quote("Indexes").splitlines()), 30)

    def test_cached_alias_and_unknown_series(self):
        self.assertFalse(research.sources(self.root))
        md = PAGE[:-1] + ".md"
        self.responses[md] = 200, "", b"Indexes"
        self.assertIn("series not recorded", self.fetch(series=""))
        self.responses[BASE + "/docs/alias.md"] = 302, md, b""
        self.assertIn("D-1 cached", self.fetch(BASE + "/docs/alias/", series=""))
        self.assertEqual(len(research.sources(self.root)), 1)
        self.assertIn("D-2 saved", self.fetch(series="8.0"))

    def test_html_keeps_original_but_hashes_searchable_text(self):
        address = BASE + "/legal/support-policy/lifecycles"
        body = b"<html><style>no</style><h1>A &amp; B</h1><div>Lifecycle</div><script>no</script></html>"
        self.responses[address] = 200, "", body
        self.fetch(address)
        self.assertEqual((self.pages / "D-1.html").read_bytes(), body)
        text = (self.pages / "D-1.txt").read_bytes()
        self.assertEqual(text, b"A & B\nLifecycle\n")
        self.assertEqual(research.sources(self.root)["D-1"][-1], hashlib.sha256(text).hexdigest())
        self.assertIn("[D-1:2]", self.quote("D-1", "Lifecycle"))

    def test_exact_quotes_and_search(self):
        self.responses[BASE + "/docs/v8.0/indexes.md"] = 200, "", b"Index\nIndex scans\nA *note*.\n"
        self.fetch()
        self.assertIn("D-1:2", self.quote("Index"))
        self.assertNotIn("DOCUMENTED", self.quote("Index"))
        self.assertIn("[D-1:2]", self.quote("D-1:2", "Index"))
        for args in ((), ("",), ("D-1", "Index"), ("D-1", "Index scans."), ("D-1", "index scans"),
                     ("D-2", "Index"), ("D-1:1", "Index scans"), ("D-1", "Index\nIndex scans"),
                     ("missing",), ("D-1", "Index scans[extra](url)")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.quote(*args)
        (self.pages / "D-1.md").write_text("Index scans\n")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.quote("D-1", "Index scans")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.fetch()

    def test_redirects_and_failure_leave_no_row(self):
        address = BASE + "/company/blog/post"
        for target in ("https://example.org/docs", "//example.org/docs", "/docs/../community", "/docs/?q=private"):
            self.responses[address] = 302, target, b""
            with self.assertRaisesRegex(ValueError, "refused"):
                self.fetch(address)
        self.assertEqual(self.calls, [address] * 4)
        self.calls.clear()
        for i in range(6):
            self.responses[address + str(i)] = 302, address + str(i + 1), b""
        with self.assertRaisesRegex(ValueError, "too many redirects"):
            self.fetch(address + "0")
        self.assertEqual(len(self.calls), 6)
        with self.assertRaisesRegex(ValueError, "not saved"):
            self.fetch()
        self.assertFalse(self.book.exists())
        self.assertFalse(list(self.pages.glob("D-*")))

    def test_no_links_or_path_substitution(self):
        data = self.root / "outside"
        data.mkdir()
        self.book.parent.symlink_to(data)
        with self.assertRaises(ValueError):
            self.fetch()
        self.book.parent.unlink()
        self.responses[BASE + "/docs/v8.0/indexes.md"] = 200, "", b"Indexes"
        self.fetch()
        page = self.pages / "D-1.md"
        other = data / "D-1.md"
        page.rename(other)
        for link in (page.symlink_to, page.hardlink_to):
            link(other)
            with self.assertRaises(ValueError):
                self.quote("D-1", "Indexes")
            page.unlink()
        self.book.write_text(self.book.read_text().replace("pages/", "../outside/"))
        with self.assertRaises(ValueError):
            self.quote("D-1", "Indexes")

    def test_public_client_has_no_redirect_handler_or_credentials(self):
        response = Mock(status=302)
        response.getheader.return_value = "https://example.org"
        with patch.object(research, "HTTPSConnection") as client:
            client.return_value.getresponse.return_value = response
            self.assertEqual(self.real_get(PAGE), (302, "https://example.org", b""))
            self.assertEqual(client.call_args.args, ("www.mongodb.com",))
            self.assertEqual(client.call_args.kwargs["timeout"], 30)
            self.assertIsNone(client.call_args.kwargs["context"].keylog_filename)
            call = client.return_value.request.call_args
            self.assertEqual(call.args[:2], ("GET", "/docs/manual/indexes/"))
            self.assertNotIn("authorization", str(call).lower())
            client.return_value.close.assert_called_once()

    def test_size_and_incomplete_response(self):
        response = Mock(status=200, length=0)
        with patch.object(research, "HTTPSConnection") as client, patch.object(research, "MAX_BYTES", 20):
            client.return_value.getresponse.return_value = response
            response.read.return_value = b"x" * 20
            self.assertEqual(self.real_get(PAGE), (200, "", b"x" * 20))
            response.read.assert_called_once_with(21)
            for length, data in ((0, b"x" * 21), (4, b"x" * 16)):
                response.length = length
                response.read.return_value = data
                with self.assertRaisesRegex(ValueError, "incomplete or oversized"):
                    self.real_get(PAGE)

    def test_no_invalid_text_or_partial_files(self):
        url = BASE + "/docs/v8.0/indexes.md"
        self.responses[url] = 200, "", b"data\0"
        with self.assertRaisesRegex(ValueError, "not a text page"):
            self.fetch()
        self.responses[url] = 200, "", b"data"
        with patch.object(research.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            self.fetch()
        self.assertFalse(list(self.pages.iterdir()))
        self.assertFalse(self.book.exists())
