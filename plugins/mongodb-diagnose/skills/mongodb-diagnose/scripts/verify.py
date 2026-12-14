"""Verify a standalone handoff or a run directory, without database or network access."""
from pathlib import Path

import claims
import render
from contracts import SCHEMA, check, decode, fields, read, sha


def verify(root: Path) -> dict:
    """Reject extra files and reconstruct all expected bytes, not just manifest hashes."""
    root = Path(root)
    expected = set(render.REPORTS) | {f"{key}.json" for key in render.TABLES} | {"manifest.json"}
    try:
        portable = (root / "manifest.json").exists() or not (root / "handoff").exists()
        directory = root if portable else root / "handoff"
        check(not root.is_symlink() and not directory.is_symlink(), "Unexpected handoff link")
        for path in directory.iterdir():
            check(path.name in expected, "Unrecognized file in handoff")
            expected.remove(path.name)
        check(not expected, "Missing handoff file")
    except OSError:
        raise ValueError("Handoff directory unavailable") from None

    data = {}
    for key in render.TABLES:
        row = fields(decode(read(directory, f"{key}.json")), f"schema {key}")
        check(type(row["schema"]) is int and row["schema"] == SCHEMA, "Bad handoff schema")
        data[key] = row[key]
    draft = {"schema": SCHEMA, "claims": data["claims"], "receipts": data["receipts"]}
    checked = render.prepare(draft, data["observations"], data["coverage"], data["metadata"])
    if not portable:
        ledger = {}
        for receipt in checked["receipts"]:
            if receipt["type"] == "document":
                claims.document(receipt, root, ledger, checked["metadata"]["versions"])
    regenerated = render.bundle(checked)
    for name, content in regenerated.items():
        check(read(directory, name) == content, "Inconsistent handoff content")
        if not portable and name in render.REPORTS:
            check(read(root, name) == content, "Report differs from handoff")
    return {"schema": SCHEMA, "run_id": checked["metadata"]["run_id"],
            "readiness": render.readiness(checked), "claims": len(checked["claims"]),
            "receipts": len(checked["receipts"]), "manifest_sha256": sha(regenerated["manifest.json"])}
