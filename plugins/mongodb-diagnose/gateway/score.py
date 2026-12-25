"""Did the fix do what the report said it would? Compare counters from the moment it was applied."""
from basics import check, date, number, show, stamp
from report import MEASURES

ENOUGH = 30


def snapshot(deployment, on):
    database, collection = on.split(".", 1)
    rows, _ = deployment.statistics(database, collection)
    check(rows, f"Could not read counters for {on}.")
    check(len(rows) == 1, "Predictions are not supported on sharded collections yet.")
    reads = (rows[0].get("latencyStats") or {}).get("reads") or {}
    starts, _ = deployment.indexes(database, collection)
    # The _id index's counter starts when the member does, so it reveals a restart that the totals would hide.
    start = next((r["accesses"].get("since") for r in starts or [] if r.get("name") == "_id_" and r.get("accesses")), None)
    return {"on": on, "member": deployment.alias(rows[0].get("host")), "started": stamp(date(start)) if date(start) else "",
            "latency": (number(reads.get("latency")) or 0) / 1000, "ops": number(reads.get("ops")) or 0,
            "scans": number(rows[0].get("scans")) or 0, "taken": stamp()}


def between(before, after, measure):
    """Average over the window between two snapshots, or a reason why there is none."""
    if before["member"] != after["member"]:
        return None, "the two readings come from different members"
    if not after["started"] or before["started"] != after["started"]:
        return None, "the member restarted, so its counters began again"
    top, bottom = MEASURES[measure]
    ops = after[bottom] - before[bottom]
    if ops < 0 or after[top] < before[top]:
        return None, "the counters went backwards"
    if ops < ENOUGH:
        return None, f"only {show(ops)} reads in the window; {ENOUGH} are needed"
    return (after[top] - before[top]) / ops, ""


def judge(prediction, report, applied, now):
    measure = prediction["measure"]
    after, why = between(applied, now, measure)
    if after is None:
        return {"result": "inconclusive", "why": why}
    before, _ = between(report, applied, measure)
    basis = "the time between the report and the change"
    if before is None:
        top, bottom = MEASURES[measure]
        before, basis = report[top] / report[bottom] if report[bottom] else None, "the whole time before the report, which may be a different mix of work"
    result = "prediction met" if after < prediction["below"] else "prediction missed"
    return {"result": result, "measure": measure, "on": prediction["on"], "expected_below": prediction["below"], "after": round(after, 3),
            "before": round(before, 3) if before is not None else None, "before_covers": basis,
            "window": f"{applied['taken']} to {now['taken']}",
            "read_this": "This shows the number changed after the fix. Other changes in the same window could have helped or hidden it."}
