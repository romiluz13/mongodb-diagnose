"""Offline, synthetic cases for the Diagnose v2 handoff."""
import ast
import copy
import hashlib
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPTS = (Path(__file__).resolve().parents[1] / "plugins" / "mongodb-diagnose" /
           "skills" / "mongodb-diagnose" / "scripts")


def load(name):
    path = SCRIPTS / f"{name}.py"
    module = types.ModuleType(name)
    module.__file__ = str(path)
    sys.modules[name] = module
    tree = ast.parse(path.read_bytes(), str(path), feature_version=(3, 11))
    exec(compile(tree, str(path), "exec"), vars(module))
    return module


with patch.dict(sys.modules):
    contracts, research, capabilities, claims, render, verify = map(
        load, ("contracts", "research", "capabilities", "claims", "render", "verify"))


def digest(data):
    return hashlib.sha256(data).hexdigest()


class ContractTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.metadata = {
            "mode": "incident", "run_id": "synthetic-one", "target": "cluster-alias",
            "phase_results": {"application": "done"}, "guard": "enforced",
            "scope": "one service", "versions": {"server": "8.0"},
            "skills": ["mongodb-query-optimizer"], "app_roots": [], "partial": False,
        }
        self.coverage = [{"tool": "explain", "status": "succeeded", "reason": "sampled",
                          "attempts": ["A1", "A2"], "successes": ["A1", "A2"]}]
        self.facts = [
            {"id": f"O{i}", "attempt": f"A{i}", "field": "executionTimeMillis", "value": value,
             "unit": "ms", "member": "m1", "target": "cluster-alias",
             "time": f"2026-03-01T12:0{i}:00Z", "window": "incident",
             "source": "explain"} for i, value in enumerate((20, 30), 1)
        ]
        self.receipts = [
            {"id": f"R{i}", "type": "observation", "observation": f"O{i}"}
            for i in (1, 2)
        ] + [{"id": "R3", "type": "calculation", "op": "difference",
              "inputs": ["R2", "R1"], "value": 10, "unit": "ms"}]
        self.claim = {
            "id": "C1", "kind": "finding", "title": "Increased latency", "severity": "medium",
            "statement": "The second sample was slower.", "confidence": "medium",
            "receipts": ["R3"],
            "disproof": {"test": "Compare against earlier sample",
                         "outcome": "inconclusive", "receipts": ["R1"]},
        }
        self.draft = {"schema": 2, "claims": [self.claim], "receipts": self.receipts}

    def deliver(self):
        return render.deliver(self.root, self.draft, observations=self.facts,
                              coverage=self.coverage, metadata=self.metadata)

    def save(self):
        for name, data in self.deliver().items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data if isinstance(data, bytes) else data.encode())

    def invalid(self, record, **updates):
        for key, value in updates.items():
            with self.subTest(key=key, value=value):
                before = copy.deepcopy(record)
                try:
                    record[key] = value
                    with self.assertRaises(ValueError):
                        self.deliver()
                finally:
                    record.clear()
                    record.update(before)

    def test_pure_render_and_round_trip(self):
        files = self.deliver()
        self.assertEqual(files, self.deliver())
        self.assertFalse(list(self.root.iterdir()))
        self.save()
        self.assertIsInstance(verify.verify(self.root), dict)

    def test_strict_values_and_citations(self):
        self.invalid(self.claim, id="bad ID", kind="guess", confidence="certain",
                     receipts=[], title="", statement=" ", disproof=None, fix={},
                     report="another report")
        self.invalid(self.claim, receipts=["R42"])
        self.invalid(self.claim, receipts=["R1", "R1"])
        self.invalid(self.claim["disproof"], receipts=["R99"], outcome="verified", test="")
        self.invalid(self.receipts[0], observation="missing", value=42, type="fact")

    def test_duplicate_ids_and_schema(self):
        self.invalid(self.draft, schema=True, receipts=self.receipts + self.receipts,
                     claims=[self.claim, self.claim])

    def test_recomputed_arithmetic(self):
        self.invalid(self.receipts[2], value=11, inputs=["R1", "R3"], op="eval", unit="s")
        self.invalid(self.receipts[2], value=float("nan"))
        self.invalid(self.facts[0], value=True, unit="s")
        self.receipts[2].update(op="ratio", unit="ratio", value=1.5)
        self.deliver()
        self.invalid(self.facts[0], value=0)

    def test_operator_input_is_not_a_measurement(self):
        self.receipts.append({"id": "R4", "type": "operator",
                              "statement": "The app felt slow.", "attribution": "operator"})
        self.invalid(self.claim, receipts=["R4"])
        self.invalid(self.receipts[2], inputs=["R1", "R4"])

    def test_code_location_and_revision(self):
        repo = self.root / "app"
        repo.mkdir()
        source = b"first\nsecond\n"
        (repo / "work.py").write_bytes(source)

        branch = repo / ".git" / "refs" / "heads" / "fixture"
        branch.parent.mkdir(parents=True)
        branch.write_text("a" * 40 + "\n")
        (repo / ".git" / "HEAD").write_text("ref: refs/heads/fixture\n")
        self.metadata["app_roots"] = [str(repo)]
        code = {"id": "R4", "type": "code", "root": 0, "path": "work.py",
                "start": 1, "end": 2, "revision": "a" * 40,
                "sha256": digest(source)}
        self.receipts.append(code)
        self.claim["receipts"].append("R4")
        files = self.deliver()
        self.assertNotIn(str(repo), str(files))
        self.invalid(code, start=0, end=3, root=True, path="../app/work.py",
                     revision="0" * 40, sha256="0" * 64)
        for name in (".env", ".env.test", "credentials.json", "secrets.yaml", "private.pem"):
            (repo / name).write_bytes(source)
            self.invalid(code, path=name)
        (repo / "work.py").write_bytes(b"changed\nsecond\n")
        with self.assertRaises(ValueError):
            self.deliver()

    def document(self):
        page = self.root / "research" / "pages" / "D-1.md"
        page.parent.mkdir(parents=True)
        data = b"Review latency samples and compare windows.\n"
        page.write_bytes(data)
        ledger = page.parents[1] / "SOURCES.md"
        url = "https://www.mongodb.com/docs/v8.0/sample.md"
        ledger.write_text(research.HEADER + f"| D-1 | {url} | {url} | pages/D-1.md | series 8.0 "
                          f"| {len(data)} | 2026-03-01T00:00:00Z | 0 | {digest(data)} |\n")
        doc = {"id": "R4", "type": "document", "source": "D-1",
               "line": 1, "served_url": url, "applicability": "series 8.0",
               "quote": "compare windows", "sha256": digest(data)}
        self.receipts.append(doc)
        self.claim["receipts"].append("R4")
        return doc, page

    def test_documents_resolve_exact_page_and_digest(self):
        doc, page = self.document()
        self.deliver()
        self.invalid(doc, quote="made up quote", sha256="a" * 64, source="D-2", line=2,
                     applicability="series 9.0", served_url="https://www.mongodb.com/docs/manual/")
        self.invalid(self.metadata, versions={"server": "7.0.2"})
        self.save()
        page.write_bytes(b"compare windows but changed")
        with self.assertRaises(ValueError):
            self.deliver()
        with self.assertRaises(ValueError):
            verify.verify(self.root)
        verify.verify(self.root / "handoff")

    def test_sensitive_material_rejected_or_not_exported(self):
        self.invalid(self.claim, statement="mongodb+srv://user:pass@host.example")
        self.invalid(self.claim, title="token=private", statement="see /tmp/private")
        self.metadata["app_roots"] = ["/private/checkout"]
        self.metadata["unpublished"] = "LOCAL-MATERIAL"
        self.coverage[0]["raw"] = "LOCAL-MATERIAL"
        files = str(self.deliver())
        self.assertNotIn("LOCAL-MATERIAL", files)
        self.assertNotIn("/private/checkout", files)

    def test_standalone_handoff_tampering(self):
        self.save()
        bundle = self.root / "handoff"
        verify.verify(bundle)
        for path in bundle.iterdir():
            raw = path.read_bytes()
            path.write_bytes(raw + b" ")
            with self.subTest(path=path.name), self.assertRaises(ValueError):
                verify.verify(bundle)
            path.write_bytes(raw)
        extra = bundle / "raw.json"
        extra.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            verify.verify(bundle)

    def test_readiness_and_empty_partial(self):
        self.metadata["partial"] = True
        self.save()
        self.assertEqual(verify.verify(self.root)["readiness"], "partial")
        self.draft.update(claims=[], receipts=[])
        self.facts.clear()
        self.coverage[0].update(status="failed", successes=[])
        self.save()
        self.assertEqual(verify.verify(self.root)["readiness"], "failed")

    def test_documented_draft_executes(self):
        doc = SCRIPTS.parents[4] / "docs" / "contracts.md"
        examples = doc.read_text().split("```json")[1:]
        self.draft = json.loads(examples[0].split("```")[0])
        self.save()
        self.assertEqual(verify.verify(self.root)["readiness"], "ready")
        self.draft = json.loads(examples[1].split("```")[0])
        self.facts.clear()
        self.coverage.clear()
        self.metadata["partial"] = True
        self.save()
        self.assertEqual(verify.verify(self.root)["readiness"], "partial")

    def test_no_unstructured_or_unknown_citations(self):
        self.invalid(self.claim, statement="Another claim C59 proves it",
                     title="As in D-453", confidence="high")
        self.invalid(self.claim["disproof"], test="As stated in R44", outcome="refuted")

    def test_closed_observations(self):
        self.invalid(self.facts[0], id="O2", value={}, source="", time="2026-02-29T00:00:00Z",
                     target="other-cluster", attempt="not verified", unit="", window="")
        self.invalid(self.facts[1], time="2026-03-03T05:08:00+01:00", extra="untrusted")

    def test_non_calculation_values_and_nested_calculations(self):
        for op, value, unit in (("sum", 50, "ms"), ("mean", 25, "ms"), ("percent", 150, "%")):
            self.receipts[2].update(op=op, value=value, unit=unit)
            self.deliver()
        self.receipts[2].update(op="sum", unit="ms", value=50)
        self.receipts.append({"id": "R4", "type": "calculation", "op": "difference",
                              "inputs": ["R3", "R1"], "unit": "ms", "value": 30})
        self.claim["receipts"] = ["R4"]
        self.deliver()
        self.receipts = self.receipts[:2]
        self.draft["receipts"] = self.receipts
        self.claim["receipts"] = ["R1", "R2"]
        self.facts[0].update(field="flag", value=True, unit="state")
        self.facts[1].update(field="winningPlan.stage", value="IXSCAN", unit="planner stage")
        self.deliver()

    def test_forged_calc_rejected_even_after_regenerating_hashes(self):
        self.save()
        bundle = self.root / "handoff"
        tables = {name: json.loads((bundle / f"{name}.json").read_bytes())[name]
                  for name in render.TABLES}
        tables["receipts"][2]["value"] = 200
        for name, value in render.bundle(tables).items():
            (bundle / name).write_bytes(value)
        with self.assertRaises(ValueError):
            verify.verify(bundle)

    def test_disallow_links_and_malformed_json(self):
        self.save()
        manifest = self.root / "handoff" / "manifest.json"
        original = self.root / "original"
        manifest.rename(original)
        manifest.symlink_to(original)
        with self.assertRaises(ValueError):
            verify.verify(self.root)
        for data in (b'{"a":1,"a":1}', b"\xff", b"[]", b"NaN", b"1e400"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                contracts.decode(data)

    def test_operator_labels_are_not_raw_evidence(self):
        self.receipts.append({"id": "R4", "type": "operator",
                              "statement": "Service was slow.", "attribution": "on-call"})
        self.claim["receipts"].append("R4")
        self.assertIn(b"unverified", self.deliver()["REPORT.md"])

    def test_unreferenced_inputs_not_in_handoff(self):
        self.facts.append({**self.facts[-1], "id": "O3", "field": "INTERNAL"})
        self.assertNotIn("INTERNAL", str(self.deliver()))
        self.invalid(self.draft, receipts=self.receipts + [
            {"type": "observation", "id": "R4", "observation": "O3"}])

    def test_ticket_actions_have_basis_and_cannot_execute(self):
        self.document()
        fix = {"action": "Review service latency", "risk": "Longer waits",
               "test": "Compare samples in staging", "rollback": "Restore previous configuration",
               "verify": "db-stats", "documents": ["R4"]}
        self.claim["fix"] = fix
        self.save()
        self.assertIn(b"Longer waits", (self.root / "FIX-PLAN.md").read_bytes())
        verify.verify(self.root)
        self.invalid(fix, risk="", test="", action="", rollback="", verify="create-index",
                     documents=["R1"])
        self.invalid(fix, risk="May take 15 minutes", verify="connect", documents=[],
                     action="Compare with O234")
        self.invalid(self.claim, severity="fatal", statement="Slower, also 20% above baseline",
                     title="99ms", confidence="high")
        self.invalid(self.claim["disproof"], test="Another 2 requests")

    def test_limitation_without_observations(self):
        self.claim.update(kind="limitation", severity="info", confidence="low", receipts=["R1"])
        self.receipts[:] = [{"id": "R1", "type": "operator", "attribution": "on-call",
                             "statement": "No readings available."}]
        self.metadata["partial"] = True
        self.facts.clear()
        self.coverage.clear()
        self.save()
        self.assertEqual(verify.verify(self.root)["readiness"], "partial")

    def test_skill_citations_and_coverage_links(self):
        skill = {"id": "R4", "type": "skill", "skill": "mongodb-query-optimizer",
                 "section": "Index selection"}
        self.receipts.append(skill)
        self.claim["receipts"].append("R4")
        self.save()
        verify.verify(self.root)
        self.invalid(skill, skill="mongodb-connection", section="")
        self.invalid(self.coverage[0], tool="count", status="failed", successes=["A1"])
        self.invalid(self.facts[1], member="unrelated", window="unrelated", attempt="A3")

    def test_block_hardlinks_and_raw_paths(self):
        self.save()
        path = self.root / "handoff" / "metadata.json"
        (self.root / "linked").hardlink_to(path)
        with self.assertRaises(ValueError):
            verify.verify(self.root / "handoff")
        for statement in ("path=/etc/private", "secret: PASSWORD = x", "apiKey : x",
                          "mongodb+srv://test", "user@example.test", "host 192.0.2.1"):
            self.invalid(self.claim, statement=statement)

    def test_numbers_derived_from_receipts_cannot_be_rounded_into_agreement(self):
        self.facts[1]["value"] = 10**18
        self.receipts[2]["value"] = 10**18 - 20
        self.deliver()
        self.invalid(self.receipts[2], value=10**18)

    def test_version_constraints_and_high_severity_disproof(self):
        self.metadata["versions"]["mcp_range"] = ">=1.2.3 <2.0.0"
        self.invalid(self.claim, severity="high")
        self.claim.update(severity="high", confidence="high")
        self.claim["disproof"].update(outcome="survived")
        with self.assertRaises(ValueError):
            self.deliver()
        self.facts.append({**self.facts[-1], "id": "O3", "attempt": "A3"})
        self.coverage[0]["attempts"].append("A3")
        self.coverage[0]["successes"].append("A3")
        self.receipts.append({"id": "R4", "type": "observation", "observation": "O3"})
        self.claim["disproof"]["receipts"] = ["R4"]
        self.save()
        verify.verify(self.root / "handoff")
        self.invalid(self.claim["disproof"], receipts=["R3"])

    def test_captured_field_requires_matching_unit(self):
        for row in self.facts:
            row["unit"] = "bytes"
        self.receipts[2]["unit"] = "bytes"
        with self.assertRaises(ValueError):
            self.deliver()

    def test_capability_dispositions_serialize(self):
        ctx = {"tools": list(capabilities.TOOLS)}
        outcomes = {key: {"tool": "explain", "status": "succeeded"} for key in ("A1", "A2")}
        dispositions = dict.fromkeys(ctx["tools"], "not applicable: outside workload scope")
        self.coverage = capabilities.coverage(ctx, outcomes, dispositions)
        self.save()
        self.assertEqual(verify.verify(self.root)["readiness"], "ready")

    def test_schema_provenance_and_scoped_metrics(self):
        self.facts[0].update(field="scope-d97cae563c77.schemaSource", value="sample",
                             unit="provenance", source="collection-schema")
        self.coverage[0].update(tool="collection-schema")
        self.receipts[:] = self.receipts[:1]
        self.claim["receipts"] = ["R1"]
        self.deliver()
        self.invalid(self.facts[0], value="validator inferred", unit="size")

    def test_use_evidence_aliases_only_for_known_skills_and_sources(self):
        self.invalid(self.metadata, mode="run", skills=["made-up"], target="")
        self.invalid(self.claim, statement="Latency reached one hundred milliseconds.")
        self.facts[0]["source"] = self.facts[1]["source"] = self.coverage[0]["tool"] = "drop-index"
        with self.assertRaises(ValueError):
            self.deliver()

    def test_offline_bundle_rejects_hidden_extra_bundle(self):
        self.save()
        bundle = self.root / "handoff"
        other = bundle / "handoff"
        other.mkdir()
        for path in bundle.iterdir():
            if path.is_file():
                (other / path.name).write_bytes(path.read_bytes())
        with self.assertRaises(ValueError):
            verify.verify(bundle)
