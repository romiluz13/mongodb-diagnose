"""Small fixed reads: indexes with their rules, field names, what runs now, startup warnings, and Atlas."""
import json
import re

from basics import Unavailable, check, date, keys, label, number, path, show, stamp
from deployment import server_only, since
from slowlog import plan


def rules(spec):
    """The options that make an index more than a speed-up. A plain index list leaves them out."""
    found = []
    if spec.get("unique"):
        found.append("unique")
    if (after := number(spec.get("expireAfterSeconds"))) is not None:
        found.append(f"expires documents after {show(after)} s")
    if spec.get("hidden"):
        found.append("hidden from the planner")
    if spec.get("sparse"):
        found.append("sparse")
    if isinstance(partial := spec.get("partialFilterExpression"), dict):
        found.append("partial, on " + ", ".join(path(k) for k in partial))
    if isinstance(collation := spec.get("collation"), dict):
        found.append("collation " + label(collation.get("locale")))
    return found


def indexes(d, database, collection):
    connections, unseen = d.members()
    unseen = list(unseen)
    found, rows, on = {}, [], f"{database}.{label(collection)}"
    answers = d.many([(c, database, collection, [{"$indexStats": {}}]) for c in connections.values()], f"Indexes on {label(collection)}")
    for host, (listed, attempt) in zip(connections, answers):
        if not listed:
            unseen.append(d.alias(host))
        for row in listed or []:
            entry = found.setdefault(row.get("name"), {"name": label(row.get("name")), "keys": keys(row.get("key")),
                                                       "rules": rules(row.get("spec") or {}), "uses": [], "_facts": []})
            uses, start = row.get("accesses") or {}, (row.get("accesses") or {}).get("since")
            count = number(uses.get("ops")) or 0
            entry["uses"].append(f"{show(count)} on {d.alias(host)} {since(start)}")
            entry["_facts"].append(len(rows))
            rows.append({"metric": f"uses of index {label(row.get('name'))}", "value": count, "unit": "uses", "on": on, "member": d.alias(host),
                         "window": since(start), "source": f"{attempt} $indexStats"})
    if not found:
        raise Unavailable(f"No indexes could be read: {d.last_gap()}.")
    facts = d.case.record(rows)
    for entry in found.values():
        entry["evidence"] = [facts[i]["id"] for i in entry.pop("_facts")]
    return {"on": on, "indexes": list(found.values()), "not_read": unseen,
            "read_this": "Uses count since each member started or the index last changed. TTL deletes and unique checks are not counted. Ask referee before dropping one."}


def fields(d, database, collection):
    data, why, _ = d.call("collection-schema", {"database": database, "collection": collection, "sampleSize": 50})
    if data is None:
        raise Unavailable(f"Could not sample the fields: {why}.")
    found = {}

    def walk(schema, prefix, depth):
        for name, entry in schema.items():
            types = entry.get("types") if isinstance(entry, dict) else None
            place = path(prefix + name)
            for kind in types if isinstance(types, list) else []:
                shown = label(kind.get("bsonType"))
                if shown == "Array":
                    shown = "Array of " + (" or ".join(sorted({label(t.get("bsonType")) for t in kind.get("types") or []})) or "nothing")
                if len(found) < 200 or place in found:
                    found[place] = found[place] + " or " + shown if place in found and shown not in found[place].split(" or ") else found.get(place, shown)
                if depth < 3 and isinstance(kind.get("fields"), dict):
                    walk(kind["fields"], place + ".", depth + 1)

    walk(data.get("schema") or {}, "", 0)
    return {"on": f"{database}.{label(collection)}", "fields": found, "read_this": "From a sample of 50 documents. Rare fields can be missing. * hides a name that looks like data."}


def operations(d):
    rows, attempt = d.documents("admin", [
        {"$currentOp": {"allUsers": True, "idleConnections": True}},
        {"$match": {"isFromUserConnection": True}},
        {"$group": {"_id": {"app": "$appName", "driver": "$clientMetadata.driver.name", "active": "$active", "tail": "$cursor.tailable", "op": {"$cond": ["$active", "$op", None]},
                            "ns": {"$cond": ["$active", "$ns", None]}, "plan": {"$cond": ["$active", "$planSummary", None]}},
                    "count": {"$sum": 1}, "longest": {"$max": {"$cond": ["$active", "$microsecs_running", 0]}},
                    "waiting": {"$sum": {"$cond": ["$waitingForLock", 1, 0]}}}},
        {"$sort": {"longest": -1}}, {"$limit": 200}], what="Current operations")
    if rows is None:
        raise Unavailable(f"Could not read current operations: {d.last_gap()}.")
    clients, running, member = {}, [], d.alias(d.answering())
    for row in rows:
        key, count = row.get("_id") or {}, number(row.get("count")) or 0
        app = _client(key)
        clients[app] = clients.get(app, 0) + count
        longest = (number(row.get("longest")) or 0) / 1e6
        # Heartbeats and change streams wait for seconds by design, and replication reads the oplog all day.
        idle = key.get("tail") or str(key.get("ns")).endswith("$cmd") or str(key.get("ns")).startswith("local.")
        if key.get("ns") and longest >= 0.1 and not idle and not server_only([key.get("app")]):
            running.append({"on": ".".join(label(p) for p in str(key["ns"]).split(".", 1)), "operation": label(key.get("op")), "plan": plan(key.get("plan")),
                            "count": count, "longest_seconds": round(longest, 1), "waiting_for_a_lock": number(row.get("waiting")) or 0, "client": app})
    ranked = sorted(clients.items(), key=lambda c: -c[1])[:15]
    now, source = "at " + stamp(), f"{attempt} $currentOp"
    facts = d.case.record([{"metric": f"open connections from {name}", "value": count, "unit": "connections", "on": "whole server", "member": member,
                            "window": now, "source": source} for name, count in ranked])
    return {"member": member, "running": running[:20], "clients": [{"client": n, "connections": c, "evidence": f["id"]} for (n, c), f in zip(ranked, facts)],
            "read_this": "One moment on one member. Many connections from one client can mean it opens a new client per request."}


KNOWN = re.compile(r"mongot|mongosh|mongodump|mongorestore|MongoDB (?:Shell|Compass|MCP Server|Automation Agent|Monitoring Module|CPS Module)|nodejs|PyMongo", re.I)


def _client(key):
    """Whoever connects chooses this name, so only a known tool or a single plain word is shown."""
    name = key.get("app") or key.get("driver") or "not-named"
    if found := KNOWN.match(str(name)):
        return found[0] + (" (Diagnose uses it)" if found[0] == "MongoDB MCP Server" else "")
    first = str(name).partition("|")[0]
    return first if re.fullmatch(r"[A-Za-z][\w-]{0,31}", first) and label(first) == first else label(f"{name} ")


def warnings(d):
    data, why, _ = d.call("mongodb-logs", {"type": "startupWarnings", "limit": 100}, cost="log")
    if data is None:
        raise Unavailable(f"Could not read the startup warnings: {why}.")
    found = []
    for line in data.get("logs") or []:
        try:
            row = json.loads(line)
        except (TypeError, ValueError):
            continue
        # Only the server's fixed message. Its attributes can hold paths and host names.
        if isinstance(row, dict) and isinstance(row.get("msg"), str) and row["msg"][:300] not in found:
            found.append(row["msg"][:300])
    return {"member": d.alias(d.answering()), "warnings": found, "read_this": "MongoDB wrote these when it started. Most are about safety or setup, not today's slowness."}


# Atlas. Shapes follow the output schemas shipped with MongoDB's MCP server 3.6.0.

def _names(index):
    """Performance Advisor lists keys as [{field: 1}, ...]."""
    spec = {}
    for part in index if isinstance(index, list) else []:
        if isinstance(part, dict):
            spec.update(part)
    return keys(spec)


def _spaces(row):
    names = row.get("namespace") or row.get("namespaces") or []
    return [label(n) for n in ([names] if isinstance(names, str) else names) if isinstance(n, str)][:10]


def _project(value):
    return value if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{24}", value) else "not shown"


def atlas(d, what, project=None, cluster=None, start=None, end=None):
    if what == "clusters":
        data = _atlas(d, "atlas-list-clusters", {"projectId": project} if project else {})
        return {"clusters": [{"cluster": label(c.get("clusterName") or c.get("name")), "project": _project(c.get("projectId") or data.get("projectId"))}
                             for c in data.get("clusters") or [] if isinstance(c, dict)][:50]}
    check(isinstance(project, str) and re.fullmatch(r"[0-9a-f]{24}", project), "Give the project ID that atlas with what clusters shows.")
    if what == "events":
        args = {"projectId": project, "limit": 100}
        if cluster:
            args["clusterNames"] = [cluster]
        if start:
            args["minDate"] = start
        if end:
            args["maxDate"] = end
        data = _atlas(d, "atlas-list-events", args)
        rows = [{"at": stamp(date(e.get("created"))) if date(e.get("created")) else "not shown", "event": label(e.get("eventTypeName"))}
                for e in data.get("events") or [] if isinstance(e, dict)]
        return {"events": rows, "read_this": "What changed in the project, newest first. An event just before a slowdown is a lead, not proof."}
    check(isinstance(cluster, str) and re.fullmatch(r"[\w-]{1,64}", cluster), "Give the cluster name.")
    where = {"projectId": project, "clusterName": cluster}
    if what == "metrics":
        window = {"start": start, **({"end": end} if end else {})} if start else {"period": "PT6H"}
        data = _atlas(d, "atlas-get-metrics", {**where, "scope": "process", **window})
        span, rows = data.get("window") or {}, []
        covers = f"{span.get('start', '?')} to {span.get('end', '?')}" if all(date(span.get(k)) for k in ("start", "end")) else "window not shown"
        for m in data.get("metrics") or []:
            for word in ("avg", "max"):
                if isinstance(m, dict) and (value := number(m.get(word))) is not None:
                    rows.append({"metric": f"{label(m.get('name'))}, {word}", "value": round(value, 4), "unit": label(m.get("units")).lower().replace("_", " "),
                                 "on": "whole server", "member": "Atlas primary", "window": covers, "source": "Atlas metrics"})
        return {"window": covers, "metrics": [d.case.fact_line(f["id"]) for f in d.case.record(rows)]}
    data = _atlas(d, "atlas-get-performance-advisor", {**where, "operations": ["suggestedIndexes", "dropIndexSuggestions"]})
    drop = data.get("dropIndexSuggestions") or {}
    return {"create": [{"on": _spaces(r), "keys": _names(r.get("index"))} for r in data.get("suggestedIndexes") or [] if isinstance(r, dict)][:20],
            "drop": [{"on": _spaces(r), "index": label(r.get("name")), "why": why} for kind, why in
                     (("unusedIndexes", "unused"), ("redundantIndexes", "redundant"), ("hiddenIndexes", "hidden"))
                     for r in drop.get(kind) or [] if isinstance(r, dict)][:30],
            "read_this": "Advice, not evidence. Ask referee about each one. An empty list can also mean that Atlas refused the request: the server reports both the same way."}


def _atlas(d, tool, args):
    data, why, _ = d.call(tool, args, seconds=60, connection=None)
    if data is None:
        raise Unavailable(f"Atlas did not answer: {why}.")
    return data
