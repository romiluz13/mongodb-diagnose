"""The rest of the tools on the same real server: its indexes, its log, its flight recorder, and a real fix that is scored."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from client import PLUGIN, ROOT, Client

URI = os.environ.get("DIAGNOSE_LAB_URI")
DATA = os.environ.get("DIAGNOSE_LAB_DATA")      # the server's own data folder: mongod.log and diagnostic.data


def workload(step):
    done = subprocess.run(["node", str(ROOT / "bench/workload.mjs"), step], capture_output=True, text=True, check=True,
                          env={**os.environ, "LAB_URI": URI})
    return done.stdout


def costly(survey):
    return next(s for s in survey["suspects"] if s["kind"] == "costly shape")


@unittest.skipUnless(URI, "DIAGNOSE_LAB_URI is not set: no real MongoDB to test against")
class Tools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.client = Client(URI, cls.folder.name)
        cls.case = cls.client.ok("open", goal="Check the lab")["case"]

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        cls.folder.cleanup()

    def test_read_indexes_shows_the_rules_that_a_plain_list_hides(self):
        users = {i["name"]: i for i in self.client.ok("read", what="indexes", database="sample_mflix", collection="users")["indexes"]}
        self.assertIn("unique", users["email_1"]["rules"])
        sessions = {i["name"]: i for i in self.client.ok("read", what="indexes", database="sample_mflix", collection="sessions")["indexes"]}
        self.assertEqual(sessions["jwt_1"]["rules"], ["expires documents after 31,536,000 s"])

    def test_read_fields_shows_names_and_types_but_no_values(self):
        found = self.client.ok("read", what="fields", database="sample_mflix", collection="movies")
        # A few films in the public data really have a text year or rating, and a sample sometimes catches one.
        for name in ("year", "imdb.rating"):
            self.assertIn("Number", found["fields"][name].split(" or "))
            self.assertLessEqual(set(found["fields"][name].split(" or ")), {"Number", "String"})

    def test_read_operations_counts_clients_without_addresses(self):
        found = self.client.ok("read", what="operations")
        self.assertGreaterEqual(sum(c["connections"] for c in found["clients"]), 1)
        self.assertNotRegex(json.dumps(found), r"\d+\.\d+\.\d+\.\d+:\d+")

    def test_read_warnings_reports_what_the_server_said_at_startup(self):
        found = self.client.ok("read", what="warnings")
        self.assertTrue(any("Access control is not enabled" in w for w in found["warnings"]), found)

    def test_atlas_says_what_is_missing(self):
        self.assertIn("API", self.client.error("atlas", what="clusters"))

    @unittest.skipUnless(DATA, "DIAGNOSE_LAB_DATA is not set: no real log files")
    def test_slow_log_ranks_queries_and_tells_waiting_from_working(self):
        found = self.client.ok("slow_log", file=self._log())
        top = found["groups"][0]
        self.assertEqual((top["on"], top["plan"]), ("sample_airbnb.listingsAndReviews", "COLLSCAN"))
        self.assertGreater(top["waiting_percent"], 50)
        self.assertIn("mostly waiting", top["reading"])
        self.assertNotIn("zzzz", json.dumps(found))

    @staticmethod
    def _log():
        logs = [p for p in Path(DATA).glob("mongod.log*") if b"zzzz" in p.read_bytes()]
        return str(max(logs, key=lambda p: p.stat().st_size))

    @unittest.skipUnless(DATA, "DIAGNOSE_LAB_DATA is not set: no real flight recorder")
    def test_flight_recorder_works_without_a_connection(self):
        offline = Client(None, self.folder.name)
        try:
            self.assertFalse(offline.ok("open", goal="What happened before we looked?")["connected"])
            found = offline.ok("flight_recorder", folder=f"{DATA}/diagnostic.data")
            moved = {m["metric"] for m in found["moved"]}
            self.assertLessEqual({"documents examined", "whole-collection reads", "time reads spent queued"}, moved)
            self.assertEqual(found["damaged_files"], [])
            self.assertIn("connection string", offline.error("survey", database="sample_mflix"))
        finally:
            offline.close()

    @unittest.skipUnless(DATA, "DIAGNOSE_LAB_DATA is not set: no real flight recorder")
    def test_flight_recorder_decodes_the_numbers_the_server_reports(self):
        sys.path.insert(0, str(PLUGIN / "gateway"))
        import ftdc
        from basics import Unavailable, date
        truth = json.loads(workload("truth"))
        at = date(truth["at"]).timestamp()
        for _ in range(30):                       # the server writes its newest samples to disk every ten seconds
            try:
                series, _ = ftdc.read(f"{DATA}/diagnostic.data", at - 1, at + 1)
            except Unavailable:
                time.sleep(1)
                continue
            found = {name: dict(points).get(at) for name, points in series.items()}
            if any(v is not None for v in found.values()):
                break
            time.sleep(1)
        for name, key in (("opcounters.query", "query"), ("opcounters.command", "command"),
                          ("wiredTiger.cache.bytes currently in the cache", "cache"), ("metrics.queryExecutor.scannedObjects", "scanned")):
            self.assertEqual(found["serverStatus." + name], truth[key], name)

    def test_calc_names_its_unit_like_a_person_would(self):
        found = self.client.ok("survey", database="sample_mflix")
        ids = {text.partition(" = ")[0]: key for key, text in found["facts"].items() if key in costly(found)["evidence"]}
        made = self.client.ok("calc", operation="ratio", facts=[ids["documents examined"], ids["executions"]], name="documents examined per run")
        self.assertIn("documents per query (", made["fact"])

    def test_cite_quotes_the_running_version_of_the_manual(self):
        page = "https://www.mongodb.com/docs/manual/core/index-hidden/"
        quote = "Hidden indexes are not visible to the query planner"
        found = self.client.ok("cite", url=page, quote=quote)
        self.assertRegex(found["id"], r"^D\d+$")
        # A near miss shows the real lines, so that the next try can copy one.
        self.assertIn("Hidden indexes are not visible", self.client.error("cite", url=page, quote="A hidden index is not visible to the planner"))
        self.assertIn("official", self.client.error("cite", url="https://example.com/x", quote=quote))

    def test_cite_reads_project_code_but_not_secrets(self):
        (Path(self.folder.name) / "app.js").write_text("const a = 1;\ndb.comments.find({ email });\n")
        (Path(self.folder.name) / ".env").write_text("X=1\n")
        self.assertRegex(self.client.ok("cite", file="app.js", start=2, end=2)["id"], r"^K\d+$")
        self.assertIn("secrets", self.client.error("cite", file=".env", start=1, end=1))
        self.assertIn("inside the project", self.client.error("cite", file="../x.js", start=1, end=1))


@unittest.skipUnless(URI, "DIAGNOSE_LAB_URI is not set: no real MongoDB to test against")
class WholeCase(unittest.TestCase):
    """From question to scored fix, across a lost conversation."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.client = Client(URI, self.folder.name)
        self.addCleanup(lambda: self.client.close())

    def test_a_fix_is_predicted_applied_by_a_person_and_scored(self):
        c = self.client
        case = c.ok("open", goal="Why are comment lookups slow?")["case"]
        found = c.ok("survey", database="sample_mflix")
        top = costly(found)
        self.assertRegex(found["facts"][top["evidence"][0]], r"^executions = [\d,]+ queries$")
        plan = c.ok("explain", database="sample_mflix", collection="comments", filter={"email": "a@example.com"}, sort={"date": -1}, limit=10)
        advice = c.ok("referee", database="sample_mflix", collection="comments", action="create", keys=top["index_to_test"])
        self.assertEqual(advice["verdict"], "worth testing")
        c.ok("decide", claim="Comment lookups scan because no index starts with email", status="accepted",
             why="The plan shows a full scan", evidence=[top["evidence"][0], plan["evidence"][0]])

        # The conversation is lost. A new session finds the accepted cause first.
        c.close()
        self.client = c = Client(URI, self.folder.name)
        note = c.ok("open", resume=case)["note"]
        self.assertLess(note.index("no index starts with email"), 700)

        scans = next(e for e in top["evidence"] if found["facts"][e].startswith("documents examined"))
        claim = {"kind": "finding", "title": "Comment lookups read the whole collection", "severity": "high", "confidence": "high",
                 "statement": f"Lookups by email examined {{{scans}}} in {{{top['evidence'][0]}:value}} runs because no index starts with `email`.", "evidence": top["evidence"],
                 "disproof": {"test": "Ask the planner for a better plan than a full scan.", "outcome": "survived", "evidence": plan["evidence"]},
                 "fix": {"action": "Create the index `{ email: 1, date: -1 }`.", "risk": "It uses disk space and slows writes a little.",
                         "test": "Explain the same query on a staging copy.", "rollback": "Hide the index, then drop it.",
                         "verify": "Score the prediction after a busy period.",
                         "predict": {"measure": "collection scans per run", "on": "sample_mflix.comments", "shape": top["hash"], "below": 0.05}}}
        wrong = {**claim, "statement": "Lookups by email examined 41,079 documents."}
        self.assertIn('"41,079"', c.error("report", answer="Add one index.", claims=[wrong]))
        bare = {**claim, "title": "Test an index on { email: 1, date: -1 }"}
        gap = {"kind": "limitation", "title": "Traffic was not seen", "statement": "Seen for 3 days only.", "severity": "high", "confidence": "high", "evidence": top["evidence"][:1]}
        both = c.error("report", answer="Add one index.", claims=[{**wrong, "title": "It takes 5 seconds"}, bare, gap])
        self.assertIn('"41,079"', both)                 # every problem at once, not one per try
        self.assertIn('"5"', both)
        self.assertIn('Claim 3 statement: write "3"', both)
        self.assertNotIn("Claim 2", both)               # an index pattern is not a measurement
        self.assertNotIn("disproof", both)              # nothing to disprove in a limitation
        same = {**claim, "disproof": {**claim["disproof"], "evidence": top["evidence"][:1]}}
        self.assertIn("different read", c.error("report", answer="Add one index.", claims=[same]))
        written = c.ok("report", answer="Add one index on comments.", claims=[claim])
        self.assertEqual(written["predictions"], ["P1"])
        brief = (Path(written["folder"]) / "BRIEF.md").read_text()
        self.assertTrue(brief.startswith("# Add one index on comments."))
        self.assertRegex(brief, r"examined [\d,.]+ documents in [\d,]+ runs because")
        self.assertIn("`{ email: 1, date: -1 }`", brief)
        verify = [sys.executable, "-I", str(PLUGIN / "gateway/verify.py"), written["folder"]]
        self.assertEqual(subprocess.run(verify, capture_output=True).returncode, 0)
        report = Path(written["folder"]) / "REPORT.md"
        report.write_text(re.sub(r"high confidence", "low confidence", report.read_text()))
        self.assertNotEqual(subprocess.run(verify, capture_output=True).returncode, 0)

        self.assertIn("applied", c.error("score", case=case, prediction="P1", step="check"))
        c.ok("score", case=case, prediction="P1", step="applied")
        self.assertEqual(c.ok("score", case=case, prediction="P1", step="check")["result"], "inconclusive")
        try:
            workload("fix")
            result = c.ok("score", case=case, prediction="P1", step="check")
        finally:
            workload("unfix")
        self.assertEqual(result["result"], "prediction met", result)
        self.assertLess(result["after"], result["before"])


if __name__ == "__main__":
    unittest.main()
