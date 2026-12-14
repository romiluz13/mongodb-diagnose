"""Offline fixtures for public, run-local version discovery."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/mongodb-diagnose/skills/mongodb-diagnose/scripts"
with patch.object(sys, "dont_write_bytecode", True), patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
    import research
    import versions


MCP = "https://api.github.com/repos/mongodb-js/mongodb-mcp-server/releases/latest"
MCP_TAG = MCP.removesuffix("latest") + "tags/v"
CHANGELOG = "https://raw.githubusercontent.com/mongodb-js/mongodb-mcp-server/main/CHANGELOG.md"
SKILLS = "https://api.github.com/repos/mongodb/agent-skills/releases/latest"
SERVER = "https://www.mongodb.com/docs/manual/release-notes.md"
DRIVER = "https://api.github.com/repos/mongodb/mongo-python-driver/releases/latest"


class VersionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.snapshot = self.root / "research/versions.json"
        self.installed = {
            "mcp": "3.2.1", "skills": "1.1.0", "server": "7.0.4", "fcv": "7.0",
            "driver_name": "pymongo", "driver": "3.2.0", "mcp_range": "^3.0.0",
        }
        self.payloads = {
            MCP: b'{"tag_name":"v3.5.0","prerelease":false}',
            SKILLS: b'{"tag_name":"v1.2.3"}',
            SERVER: b"# Release Notes\nMongoDB 9.0 (Upcoming)\nMongoDB 8.3 (Current Stable Release)\n",
            DRIVER: b'{"tag_name":"4.15.1"}',
        }
        self.transport = self.enterContext(patch.object(research, "_get", side_effect=self.get))

    def get(self, url):
        if url in self.payloads:
            return 200, "", self.payloads[url]
        return 404, "", b""

    def test_provenance_compatibility_and_run_local_reuse(self):
        result = versions.check(self.root, self.installed)
        self.assertEqual(result, json.loads(self.snapshot.read_bytes()))
        self.assertEqual(result["mcp"]["latest_compatible"], "3.5.0")
        self.assertEqual(result["skills"]["latest_compatible"], "unknown")
        self.assertEqual(result["server"]["latest_compatible"], "unknown")
        for key, latest, url in (("server", "8.3", SERVER), ("mcp", "3.5.0", MCP),
                                 ("skills", "1.2.3", SKILLS), ("driver", "4.15.1", DRIVER)):
            item = result[key]
            self.assertEqual(item["installed"], self.installed[key])
            self.assertEqual(item["latest_stable"], latest)
            self.assertEqual(research.sources(self.root)[item["source"]][2], url)
        self.transport.reset_mock()
        self.assertEqual(versions.check(self.root, self.installed), result)
        self.transport.assert_not_called()
        research.fetch(self.root, MCP, "", "")
        self.transport.assert_not_called()
        second = self.root / "second"
        second.mkdir()
        versions.check(second, self.installed)
        self.transport.assert_any_call(MCP)

    def test_offline_and_no_private_data_on_failure(self):
        self.transport.side_effect = OSError("private")
        result = versions.check(self.root, {})
        self.assertNotIn("private", self.snapshot.read_text())
        for key in ("mcp", "skills", "server", "driver"):
            self.assertEqual(result[key]["latest_stable"], "unknown")
            self.assertEqual(result[key]["latest_compatible"], "unknown")
            self.assertEqual(result[key]["installed"], "unknown")
            self.assertTrue(result[key]["reason"])
        self.transport.reset_mock()
        self.assertEqual(versions.check(self.root, {}), result)
        self.transport.assert_not_called()

    def test_reject_arbitrary_values_before_lookup(self):
        for bad in ({"driver_name": "private"}, {"mcp": "3.4.0/../private"},
                    {"mcp_range": "private"}, {"query": "private"}, {"server": False},
                    {"mcp_range": "<3/extra"}, {"mcp_range": "<03"}, {"mcp_range": "<3\n"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError) as caught:
                versions.check(self.root, bad)
            self.assertNotIn("private", str(caught.exception))
        self.transport.assert_not_called()
        self.assertFalse(self.snapshot.exists())

    def test_preview_draft_invalid_data_and_ambiguous_release(self):
        self.payloads.update({MCP: b'{"tag_name":"v4.0.0-rc1"}',
                              SKILLS: b'{"tag_name":"1.5.0","draft":true}',
                              SERVER: b"# Upcoming MongoDB 12.0\nMongoDB 11.0 (Preview)\n",
                              DRIVER: b"not JSON"})
        result = versions.check(self.root, self.installed)
        for key in ("mcp", "skills", "server", "driver"):
            self.assertEqual(result[key]["latest_stable"], "unknown")
            self.assertTrue(result[key]["reason"])

    def test_evidence_required_in_both_directions(self):
        known = dict(self.installed, skills="v1.2.3", host="atlas", driver="unknown")
        self.payloads[SERVER] = b"Current Stable Release: MongoDB 8.3"
        result = versions.check(self.root, known)
        self.assertEqual(result["server"]["host"], "atlas")
        self.assertEqual(result["server"]["status"], "behind")
        self.assertEqual(result["skills"]["latest_compatible"], "1.2.3")
        del known["mcp_range"]
        result = versions.check(self.root, known)
        self.assertEqual(result["skills"]["latest_compatible"], "unknown")
        self.assertEqual(result["mcp"]["latest_compatible"], "unknown")

    def test_current_release_in_separate_heading_and_series_lines(self):
        self.payloads[SERVER] = (b"## Current Stable Release\n\n(9.0-series)\n\n"
                                 b"- Release Notes for MongoDB 9.0\n\n## Previous Stable Releases\n(8.3-series)")
        self.assertEqual(versions.check(self.root, self.installed)["server"]["latest_stable"], "9.0")
        self.assertEqual(versions._current("## Current Stable Release\n\n(*9.0-series*)\n"), "9.0")

    def test_ambiguous_server_label_and_unrelated_redirect_are_not_evidence(self):
        self.payloads[SERVER] = b"MongoDB 9.0 (Current)\nMongoDB 8.3 (Current)\n"
        self.transport.side_effect = lambda url: (302, SKILLS, b"") if url == MCP else self.get(url)
        result = versions.check(self.root, self.installed)
        self.assertEqual(result["server"]["latest_stable"], "unknown")
        self.assertEqual(result["mcp"]["latest_stable"], "unknown")
        self.assertEqual(result["skills"]["latest_stable"], "1.2.3")

    def test_cached_results_are_recomputed_from_verified_bytes(self):
        result = versions.check(self.root, self.installed)
        result["mcp"]["latest_stable"] = "40.0.0"
        self.snapshot.write_text(json.dumps(result))
        self.assertEqual(versions.check(self.root, self.installed)["mcp"]["latest_stable"], "3.5.0")
        page = self.root / "research/pages" / (result["mcp"]["source"] + ".txt")
        page.write_bytes(b'{"tag_name":"v40.0.0"}')
        with self.assertRaisesRegex(ValueError, "digest"):
            versions.check(self.root, self.installed)

    def test_compatibility_uses_only_supported_explicit_constraints(self):
        for constraint, expected in (("^3.5.0", "3.5.0"), ("~3.4.1", "unknown"),
                                     (">=3.0.0 <4.0.0", "3.5.0"), ("3.5.0", "3.5.0"),
                                     ("3.6.0", "unknown"), ("^4.0.0", "unknown")):
            with self.subTest(constraint=constraint):
                result = versions.check(self.root, dict(self.installed, mcp_range=constraint))
                self.assertEqual(result["mcp"]["latest_compatible"], expected)
        self.assertEqual(sum(call.args == (MCP,) for call in self.transport.call_args_list), 1)

    def test_plugin_major_ranges_and_independent_tag_evidence(self):
        self.payloads[MCP_TAG + "2.1.2"] = b'{"tag_name":"v2.1.2"}'
        installed = {"mcp": "2.0.0", "skills": "1.2.1", "mcp_range": ">=2.0.0 <3"}
        mcp = versions.check(self.root, installed)["mcp"]
        self.assertEqual(mcp["installed"], "2.0.0")
        self.assertEqual(mcp["status"], "behind")
        self.assertEqual(mcp["latest_stable"], "3.5.0")
        self.assertIn("2.1.2", mcp["tested"])
        self.assertNotIn("2.0.0", mcp["tested"])
        self.assertIn("baseline", mcp["tested_source"])
        self.assertEqual(mcp["latest_compatible"], "2.1.2")
        self.assertIn("candidate", mcp["reason"])
        rows = research.sources(self.root)
        self.assertEqual(rows[mcp["source"]][2], MCP)
        self.assertEqual(rows[mcp["compatible_source"]][2], MCP_TAG + "2.1.2")
        self.assertEqual(mcp["compatible_url"], MCP_TAG + "2.1.2")
        self.transport.reset_mock()
        self.assertEqual(versions.check(self.root, installed)["mcp"], mcp)
        self.transport.assert_not_called()
        newer = versions.check(self.root, dict(installed, mcp_range="<4"))["mcp"]
        self.assertEqual(newer["latest_compatible"], "3.5.0")
        self.assertEqual(newer["compatible_source"], newer["source"])
        self.transport.assert_not_called()

    def test_newest_evidenced_tag_can_supersede_historical_baseline(self):
        self.payloads[CHANGELOG] = b"# Changes\n## 2.9.0-beta\n## 2.1.2\n## [2.1.10](link)\n## 2.1.9\n"
        self.payloads[MCP_TAG + "2.1.10"] = b'{"tag_name":"v2.1.10","prerelease":false}'
        item = versions.check(self.root, {"mcp_range": "<3"})["mcp"]
        self.assertEqual(item["latest_compatible"], "2.1.10")
        self.assertNotIn("2.1.10", item["tested"])
        self.assertEqual(item["installed"], "unknown")
        self.assertEqual(item["compatible_url"], MCP_TAG + "2.1.10")
        self.assertEqual([c.args[0] for c in self.transport.call_args_list if MCP_TAG in c.args[0]],
                         [MCP_TAG + "2.1.10"])

    def test_historical_version_is_not_itself_compatibility_evidence(self):
        for i, raw in enumerate((None, b'{"tag_name":"v2.1.3"}', b'{"tag_name":"v2.1.2","prerelease":true}')):
            run = self.root / str(i)
            run.mkdir()
            if raw:
                self.payloads[MCP_TAG + "2.1.2"] = raw
            item = versions.check(run, {"mcp": "2.1.2", "mcp_range": "<3"})["mcp"]
            self.assertIn("2.1.2", item["tested"])
            self.assertEqual(item["latest_compatible"], "unknown")
            self.assertEqual(item["compatible_source"], "unknown")
            self.assertTrue(item["reason"])
            self.transport.reset_mock()
            self.assertEqual(versions.check(run, {"mcp": "2.1.2", "mcp_range": "<3"})["mcp"], item)
            self.transport.assert_not_called()

    def test_snapshot_cannot_escape_research(self):
        self.snapshot.parent.mkdir()
        target = self.root / "untouched"
        self.snapshot.symlink_to(target)
        with self.assertRaises(ValueError):
            versions.check(self.root, self.installed)
        self.assertFalse(target.exists())
