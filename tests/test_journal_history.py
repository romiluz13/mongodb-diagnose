"""Legacy notes remain historical; restarts import only verified restrictions."""

import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/mongodb-diagnose/skills/mongodb-diagnose/scripts"
PACKET = "9" * 64


class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(SCRIPTS))
        try:
            import history
            import journal
            cls.journal, cls.history = journal, history
        finally:
            sys.path.pop(0)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.current = self.new("current")

    def new(self, name, target="shop", member="node"):
        run = self.base / name
        run.mkdir()
        self.journal.init(run, PACKET)
        if target:
            self.journal.append(run, "identity", {"target": target, "member": member})
        return run

    def inherit(self, source, dest=None):
        return self.journal.append(dest or self.current, "inherit", {"source": source})

    def test_read_only_legacy_no_grants_or_stable_identity(self):
        legacy = self.base / "legacy"
        legacy.mkdir()
        (legacy / "STATE.md").write_text("Intake: no counts\nAUTHORIZATION: unverified\n")
        (legacy / "VALIDATION.md").write_text('TARGET pinned "shop"\nFINAL abandoned\n')
        evidence = legacy / "evidence"
        evidence.mkdir()
        (evidence / "E-1.md").write_text("CALL: count | shop.orders | count | 1\n" * 2)
        before = {p: p.read_bytes() for p in legacy.rglob("*") if p.is_file()}
        summary = self.history.inspect(legacy)
        self.assertFalse(summary["verified"])
        self.assertEqual(summary["version"], 1)
        self.assertEqual(summary["calls"], 2)
        self.assertNotIn("AUTHORIZATION", str(summary))
        with self.assertRaises(ValueError):
            self.inherit("legacy")
        self.assertEqual(before, {p: p.read_bytes() for p in legacy.rglob("*") if p.is_file()})
        (evidence / "E-2.md").symlink_to(legacy / "STATE.md")
        with self.assertRaises(ValueError):
            self.history.inspect(legacy)

    def test_fresh_identity_match_not_member_or_visible_database(self):
        prior = self.new("prior", member="different")
        self.journal.append(prior, "budget", {"limits": {"count": 99}}, source="host")
        ctx = {"grant": "never-import", "constraints": ["no probes"], "databases": ["shop"]}
        self.journal.append(prior, "context", {"context": ctx}, source="host")
        attempt = {"id": "a1", "tool": "count", "cost": "count", "fingerprint": "a" * 64}
        self.journal.append(prior, "admit", {**attempt, "tool_use_id": "h1"}, source="host")
        with self.assertRaises(ValueError):
            self.inherit("prior")
        self.journal.append(prior, "abandon", {})
        for dest in (self.new("other", "other"), self.new("no-id", "")):
            with self.assertRaises(ValueError):
                self.inherit("prior", dest)
        before = {p: p.read_bytes() for p in prior.iterdir()}
        state = self.inherit("prior")
        self.assertEqual(before, {p: p.read_bytes() for p in prior.iterdir()})
        self.assertEqual(state["phase"], 0)
        self.assertEqual(state["context"], {})
        self.assertEqual(state["attempts"], {})
        self.assertEqual(state["member"], "node")
        self.assertEqual(state["budgets"]["spent"]["count"], 1)
        self.assertEqual(state["budgets"]["limits"]["count"], 10)
        self.assertEqual(state["history"]["constraints"], ["no probes"])
        self.assertNotIn("never-import", str(state))
        self.assertNotIn("never-import", (self.current / "events.jsonl").read_text())
        with self.assertRaises(ValueError):
            self.inherit("prior")
        with self.assertRaises(ValueError):
            self.journal.append(self.current, "plan", attempt)
        self.journal.append(self.current, "abandon", {})
        newest = self.new("newest")
        chained = self.inherit("current", newest)
        self.assertEqual(chained["budgets"]["spent"]["count"], 1)
        with self.assertRaises(ValueError):
            self.journal.append(newest, "plan", attempt)
        prior.rename(self.base / "archive")
        self.assertEqual(self.journal.load(newest), chained)

    def test_hostless_alias_and_inherited_holds_exclude_unsent_requests(self):
        prior = self.new("hostless", target="")
        for target in ("not-shown", "unavailable", "databases shop", "a,b", "configured"):
            with self.assertRaises(ValueError):
                self.journal.append(prior, "identity", {"target": target, "member": ""})
        self.journal.append(prior, "identity", {"target": "shop", "member": ""})
        ctx = {"constraints": ["counts=False", "documents=True", "read-only=True"]}
        self.journal.append(prior, "context", {"context": ctx})
        self.journal.append(prior, "plan", {"id": "a1", "tool": "count", "cost": "count",
                                             "fingerprint": "c" * 64})
        self.journal.append(prior, "cancel", {"id": "a1"})
        self.journal.append(prior, "abandon", {})
        summary = self.inherit("hostless")["history"]
        self.assertEqual(summary["blocked"], [])
        self.assertEqual(summary["constraints"], ["counts=False", "read-only=True"])

    def test_refuse_path_traversal_links_and_forged_or_late_inheritance(self):
        prior = self.new("prior")
        self.journal.append(prior, "abandon", {})
        (self.base / "link").symlink_to(prior)
        for name in ("../prior", "link", ".", "..", str(prior), "missing", "current"):
            with self.assertRaises(ValueError):
                self.inherit(name)
        with self.assertRaises(ValueError):
            self.journal.append(self.current, "inherit", {"source": "prior", "spent": {}})
        self.journal.append(self.current, "phase", {"phase": 1})
        with self.assertRaises(ValueError):
            self.inherit("prior")


if __name__ == "__main__":
    unittest.main()
