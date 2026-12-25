"""The gateway, spoken to the way an assistant does, on a real MongoDB with real data.

Needs DIAGNOSE_LAB_URI (run bench/lab.sh up). Nothing here is simulated.
"""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path

from client import Client

URI = os.environ.get("DIAGNOSE_LAB_URI")


@unittest.skipUnless(URI, "DIAGNOSE_LAB_URI is not set: no real MongoDB to test against")
class Gateway(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.client = Client(URI, cls.folder.name)
        cls.case = cls.client.ok("open", goal="Why are comment lookups slow?")

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        cls.folder.cleanup()

    def test_open_identifies_the_deployment_and_warns_about_write_access(self):
        self.assertRegex(self.case["case"], r"^\d{8}T\d{6}Z")
        self.assertRegex(self.case["server_version"], r"^\d+\.\d+\.\d+")
        self.assertEqual(self.case["identity"], "replica set ID")
        self.assertIn("can change data", self.case["warning"])      # the lab has no access control

    def test_survey_finds_the_missing_index_and_clears_the_harmless_scan(self):
        found = self.client.ok("survey", database="sample_mflix")
        costly = [s for s in found["suspects"] if s["kind"] == "costly shape"]
        self.assertEqual({s["on"] for s in costly}, {"sample_mflix.comments"})
        self.assertIn("reads the whole collection", costly[0]["why"])
        self.assertEqual(costly[0]["index_to_test"], {"email": 1, "date": -1})
        self.assertEqual(found["not_assessed"], [])
        harmless = self.client.ok("survey", database="sample_guides")
        self.assertEqual(harmless["suspects"], [])
        self.assertEqual([c["on"] for c in harmless["cleared"]], ["sample_guides.planets"])

    def test_survey_tells_a_waiting_query_from_a_working_one(self):
        found = self.client.ok("survey", database="sample_mflix")
        waiting = [s for s in found["suspects"] if s["kind"] == "waiting"]
        self.assertEqual([s["on"] for s in waiting], ["sample_mflix.movies"])
        self.assertIn("An index will not help", waiting[0]["why"])
        # What it waited behind ran in another database, so a survey of this one must point there.
        self.assertEqual(waiting[0]["busiest_elsewhere"][0]["on"], "sample_airbnb.listingsAndReviews")

    def test_explain_accepts_ordinary_queries(self):
        shapes = [
            {"filter": {"_id": {"$oid": "5a9427648b0beebeb69579e7"}}},
            {"filter": {"date": {"$gte": {"$date": "2010-01-01T00:00:00Z"}}, "name": {"$in": ["A", "B"]}}},
            {"filter": {"$or": [{"name": {"$regex": "^A"}}, {"email": None}]}, "projection": {"text": 0}, "skip": 10, "limit": 500},
            {"pipeline": [{"$match": {"name": "A"}}, {"$lookup": {"from": "movies", "localField": "movie_id", "foreignField": "_id", "as": "m"}},
                          {"$unwind": "$m"}, {"$group": {"_id": "$m.year", "n": {"$sum": 1}}}]},
        ]
        for shape in shapes:
            with self.subTest(shape=shape):
                plan = self.client.ok("explain", database="sample_mflix", collection="comments", **shape)
                self.assertTrue(plan["plan"])

    def test_explain_sees_the_scan_beneath_a_sort_and_keeps_values_out(self):
        plan = self.client.ok("explain", database="sample_mflix", collection="comments",
                              filter={"email": "someone.private@example.com"}, sort={"date": -1}, limit=10)
        self.assertEqual(plan["plan"], ["SORT", "COLLSCAN"])
        self.assertNotIn("someone.private", json.dumps(plan))

    def test_explain_refuses_writes_and_code(self):
        for stage in ({"$out": "x"}, {"$merge": {"into": "x"}}, {"$match": {"$where": "1"}},
                      {"$addFields": {"a": {"$function": {"body": "1", "args": [], "lang": "js"}}}}):
            with self.subTest(stage=stage):
                self.assertIn("not a read", self.client.error("explain", database="sample_mflix", collection="comments", pipeline=[stage]))

    def test_running_a_query_needs_a_person(self):
        message = self.client.error("explain", database="sample_mflix", collection="comments", filter={}, run=True)
        self.assertIn("person", message)
        with_person = Client(URI, self.folder.name, answer={"action": "accept", "content": {"run": True}})
        try:
            with_person.ok("open", goal="Run one explain")
            plan = with_person.ok("explain", database="sample_mflix", collection="comments",
                                  filter={"email": "x@example.com"}, limit=10, run=True)
            self.assertEqual(plan["documents_examined"]["value"], 41079)
        finally:
            with_person.close()

    def test_referee_protects_unique_and_ttl_indexes(self):
        for name, reason in (("email_1", "unique"), ("jwt_1", "expire")):
            verdict = self.client.ok("referee", database="sample_mflix",
                                     collection="users" if name == "email_1" else "sessions", action="drop", index=name)
            self.assertEqual(verdict["verdict"], "don't")
            self.assertIn(reason, " ".join(verdict["because"]))

    def test_referee_finds_the_redundant_index_and_the_useful_one(self):
        redundant = self.client.ok("referee", database="sample_mflix", collection="movies", action="drop", index="year_1")
        self.assertEqual(redundant["verdict"], "looks safe to hide")
        useful = self.client.ok("referee", database="sample_mflix", collection="comments", action="create", keys={"email": 1, "date": -1})
        self.assertEqual(useful["verdict"], "worth testing")
        pointless = self.client.ok("referee", database="sample_guides", collection="planets", action="create", keys={"hasRings": 1})
        self.assertEqual(pointless["verdict"], "don't")

    def test_the_connection_string_never_comes_back(self):
        secret = re.search(r"//(.+?)[/?]", URI).group(1)
        self.assertNotIn(secret, "".join(self.client.log))
        for path in Path(self.folder.name).rglob("*"):
            if path.is_file():
                self.assertNotIn(b"mongodb://", path.read_bytes())


if __name__ == "__main__":
    unittest.main()
