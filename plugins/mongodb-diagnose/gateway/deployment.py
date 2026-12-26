"""Reviewed reads only. The gateway writes every pipeline; the assistant supplies names, never commands."""
import re

from basics import Unavailable, check, date, digest, label, number, stamp
from upstream import member_uri, seeds

WRITERS = re.compile(r"write|dbAdmin|dbOwner|^root$|atlasAdmin|clusterAdmin|clusterManager|hostManager|restore|userAdmin|enableSharding", re.I)
INTERNAL = {"admin", "config", "local"}
SHARDED = "sharded cluster ID"
WHO = [{"$currentOp": {"allUsers": False, "idleConnections": False}}, {"$limit": 1}, {"$project": {"_id": 0, "host": 1}}]


def database_name(value):
    check(isinstance(value, str) and re.fullmatch(r"[^\s/\\.\"$*<>:|?\0]{1,63}", value), "Give one database name.")
    check(value not in INTERNAL and not value.startswith("__mdb_internal"), "That database belongs to MongoDB itself. Name an application database.")
    return value


def collection_name(value):
    check(isinstance(value, str) and 0 < len(value) <= 255 and "$" not in value and value.isprintable()
          and not value.startswith("system."), "Give one application collection name.")
    return value


STATISTICS = [
    {"$collStats": {"storageStats": {}, "latencyStats": {"histograms": True}, "queryExecStats": {}}},
    {"$project": {"host": 1, "shard": 1, "latencyStats": 1, "scans": "$queryExecStats.collectionScans.nonTailable",
                  "count": "$storageStats.count", "size": "$storageStats.size", "storageSize": "$storageStats.storageSize",
                  "indexes": "$storageStats.nindexes", "indexSize": "$storageStats.totalIndexSize"}}]


class Deployment:
    def __init__(self, upstream, case):
        self.upstream, self.case = upstream, case
        self.direct, self.start = None, 0
        self.hosts, self.arbiters = [], []
        self.names = {}      # what a member calls itself: its name in the replica set

    def call(self, tool, args, *, cost="read", seconds=30, connection="preconfigured"):
        """One read: (result or None, reason or None, attempt). Atlas reads have no connection."""
        args = {**args, "connectionId": connection} if connection else args
        return self.case.send(cost, [[tool, args]], lambda: self.upstream.calls([(tool, args)], seconds))[0]

    def many(self, reads, what):
        """Several pipelines at once: [(connection, database, collection or None, pipeline)] to [(rows or None, attempt)]."""
        batch = []
        for connection, database, collection, pipeline in reads:
            args = {"connectionId": connection, "database": database, "pipeline": pipeline, "responseBytesLimit": 4_000_000}
            batch.append(["aggregate-db", args] if collection is None else ["aggregate", {**args, "collection": collection}])
        found = []
        for data, why, attempt in self.case.send("read", batch, lambda: self.upstream.calls(batch)) if batch else []:
            rows = data.get("documents") if data else None
            if not isinstance(rows, list):
                self.gap(what, why or "no rows returned")
                found.append((None, attempt))
                continue
            if data.get("appliedLimits"):
                self.gap(what, "the server cut a result short")
            found.append(([r for r in rows if isinstance(r, dict)], attempt))
        return found

    def documents(self, database, pipeline, collection=None, *, what, connection="preconfigured"):
        """Rows, plus the attempt ID. A refusal by the server becomes a recorded gap, not an empty result."""
        return self.many([(connection, database, collection, pipeline)], what)[0]

    def gap(self, what, why):
        self.case.gap(f"{what}: {why}")

    def last_gap(self):
        return self.case.gaps[-1].partition(": ")[2] if self.case.gaps else "the server returned nothing, so check the name"

    # Identity

    def identify(self):
        """Names like rs0 repeat between staging and production, so compare the ID MongoDB generated."""
        rows, _ = self.documents("admin", [
            {"$currentOp": {"allUsers": False, "idleConnections": False}}, {"$limit": 1},
            {"$project": {"_id": 0, "host": 1, "roles": "$$USER_ROLES"}}], what="Who am I")
        if not rows:
            raise Unavailable(f"Could not identify the deployment: {self.last_gap()}.")
        host = rows[0].get("host", "")
        roles = sorted({label(r.get("role")) for r in rows[0].get("roles") or [] if isinstance(r, dict)})
        config = self._find("local", "system.replset", {"members.host": 1, "members.arbiterOnly": 1, "members.hidden": 1, "settings.replicaSetId": 1})
        if config:
            stable, kind = config[0].get("settings", {}).get("replicaSetId"), "replica set ID"
            self.arbiters = [m.get("host") for m in config[0].get("members", []) if m.get("arbiterOnly")]
            self.hosts = sorted(m["host"] for m in config[0].get("members", []) if not m.get("arbiterOnly") and isinstance(m.get("host"), str))
        else:
            cluster = self._find("config", "version", {"clusterId": 1})
            stable, kind = cluster[0].get("clusterId") if cluster else None, SHARDED
        if not stable:
            stable, kind = host.lower(), "host name only (weaker)"
        self.host = self._listed(host)
        return {"deployment": digest(stable)[:16], "kind": kind}, roles

    def _listed(self, host):
        """The replica set's name for a member. Atlas lists a different port from the one the member reports."""
        host = self.names.get(host, host) if isinstance(host, str) else host
        if host in self.hosts or host in self.arbiters or not isinstance(host, str):
            return host
        if len(self.hosts) == 1:        # a container or a proxy can report a name that is not in the list
            return self.hosts[0]
        same = [h for h in self.hosts if h.rpartition(":")[0].lower() == host.rpartition(":")[0].lower()]
        if not same:                    # on Kubernetes a member calls itself mongo-0, without its domain
            same = [h for h in self.hosts if h.partition(".")[0].lower() == host.partition(":")[0].lower() and h.rpartition(":")[2] == host.rpartition(":")[2]]
        return same[0] if len(same) == 1 else host

    def _find(self, database, collection, projection, filter=None):
        data, why, _ = self.call("find", {"database": database, "collection": collection, "filter": filter or {},
                                           "projection": {"_id": 0, **projection}, "limit": 1})
        rows = data.get("documents") if data else None
        return rows if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None

    def alias(self, host):
        """Host names stay out of reports. The number is stable within a case."""
        host = self._listed(host)
        if host in self.hosts:
            return f"member-{self.hosts.index(host) + 1}"
        return "member-" + digest(str(host).lower())[:6] if host else "member not shown"

    def version(self):
        data, _, _ = self.call("explain", {"database": "admin", "collection": "system.version",
                                            "method": [{"name": "find", "arguments": {"filter": {}, "limit": 1}}]})
        found = ((data or {}).get("explainResult", {}).get("serverInfo") or {}).get("version")
        return found if isinstance(found, str) and re.fullmatch(r"\d+\.\d+\.\d+[\w.-]*", found) else "not shown"

    def databases(self):
        data, why, _ = self.call("list-databases", {})
        rows = (data or {}).get("databases") or []
        return [{"name": label(d["name"]), "bytes": number(d.get("size")) or 0} for d in rows
                if isinstance(d, dict) and isinstance(d.get("name"), str) and d["name"] not in INTERNAL and not d["name"].startswith("__mdb_internal")]

    def members(self):
        """{host: connection} for every data-bearing member that can be reached and proves it belongs to this replica set."""
        if self.direct is None or self.start != self.upstream.starts:
            self.start = self.upstream.starts
            addresses = seeds(self.upstream.uri) if self.hosts else []
            known = {self._listed(a) for a in addresses}       # the string can leave members out; the set knows them all
            addresses = [a for a in addresses + [h for h in self.hosts if h not in known] if a not in self.arbiters]
            dialled = [(a, u) for a, u in ((a, member_uri(self.upstream.uri, a)) for a in addresses[:12]) if u] if len(self.hosts) > 1 else []
            calls = [("connect", {"connectionString": u}) for _, u in dialled]
            # The case file records that members were contacted, never the strings used to do it.
            opened = self.case.send("read", [["connect", {"member": i}] for i in range(len(calls))],
                                    lambda: self.upstream.calls(calls, 25)) if calls else []
            ready = [(a, d["connectionId"]) for (a, _), (d, _, _) in zip(dialled, opened) if d and isinstance(d.get("connectionId"), str)]
            called = [rows[0].get("host") if rows else None for rows, _ in self.many([(c, "admin", None, WHO) for _, c in ready], "Members")]
            found = {}
            for (address, connection), name in zip(ready, called):
                if not name or name in self.arbiters or not self._same(connection):
                    continue
                # The set can list an address while the member introduces itself by another name. Whoever answers there
                # is that member. A name that two machines share says nothing.
                only = called.count(name) == 1
                host = next((h for h in ([self._listed(name)] if only else []) + [self._listed(address)] if h in self.hosts), None)
                if host:
                    found.setdefault(host, connection)
                    if only:
                        self.names[name] = host
            if len(found) < max(1, len(self.hosts)):
                # The ordinary connection follows the primary, so ask who it reaches now. After a failover that is another member.
                host = self._listed(self.answering())
                found.setdefault(host, "preconfigured")
            self.host, self.direct = self._listed(self.host), found
        return self.direct, [self.alias(h) for h in self.hosts if h not in self.direct]

    def answering(self):
        """The member that the ordinary connection reaches at this moment."""
        rows, _ = self.documents("admin", WHO, what="Who answers")
        return rows[0].get("host") if rows else self.host

    def _same(self, connection):
        data, _, _ = self.call("find", {"database": "local", "collection": "system.replset", "filter": {}, "limit": 1,
                                         "projection": {"_id": 0, "settings.replicaSetId": 1}}, connection=connection)
        rows = (data or {}).get("documents") or [{}]
        return digest(rows[0].get("settings", {}).get("replicaSetId"))[:16] == self.case.identity["deployment"]

    # Reads the analyses are built on

    def collections(self, database):
        data, why, _ = self.call("list-collections", {"database": database})
        if data is None:
            raise Unavailable(f"Could not list collections: {why}.")
        rows = [c.get("name") if isinstance(c, dict) else c for c in data.get("collections", [])]
        return sorted(n for n in rows if isinstance(n, str) and not n.startswith("system."))

    def real_name(self, database, collection):
        """A name that was shown as unusual-name-1a2b3c4d can be used like any other."""
        if not collection.startswith("unusual-name-"):
            return collection
        return next((n for n in self.collections(database) if label(n) == collection), collection)

    def statistics(self, database, collection, connection="preconfigured"):
        return self.documents(database, STATISTICS, collection, what=f"Statistics for {label(collection)}", connection=connection)

    def indexes(self, database, collection, connection="preconfigured"):
        """$indexStats, because it carries the options that decide whether an index may go; the plain list does not."""
        return self.documents(database, [{"$indexStats": {}}], collection, what=f"Indexes on {label(collection)}", connection=connection)

    def shapes(self, database, collection=None, limit=12, connections=("preconfigured",)):
        """Per connection: (costliest collected shapes, what they are a share of, attempt). Values are placeholders already.
        `database` is a name, or a condition on names."""
        scope = {"key.queryShape.cmdNs.db": database, **({"key.queryShape.cmdNs.coll": collection} if collection else {})}
        metric = "$metrics."
        total = [{"$queryStats": {}}, {"$match": scope},
                 {"$group": {"_id": None, "micros": {"$sum": metric + "totalExecMicros.sum"}, "count": {"$sum": metric + "execCount"},
                             "since": {"$min": metric + "firstSeenTimestamp"}, "keys": {"$sum": 1}}}]
        ranked = [{"$queryStats": {}}, {"$match": scope},
                  {"$group": {"_id": {"hash": "$queryShapeHash", "db": "$key.queryShape.cmdNs.db", "coll": "$key.queryShape.cmdNs.coll", "command": "$key.queryShape.command"},
                              "shape": {"$first": "$key.queryShape"}, "kind": {"$first": "$key.collectionType"},
                              "apps": {"$addToSet": "$key.client.application.name"},
                              "count": {"$sum": metric + "execCount"}, "micros": {"$sum": metric + "totalExecMicros.sum"},
                              "max": {"$max": metric + "totalExecMicros.max"}, "working": {"$sum": metric + "workingTimeMillis.sum"},
                              "cpu": {"$sum": metric + "cpuNanos.sum"},
                              "queued": {"$sum": {"$ifNull": [metric + "queryExec.totalTimeQueuedMicros.sum", 0]}},
                              "docs": {"$sum": {"$ifNull": [metric + "queryExec.docsExamined.sum", metric + "docsExamined.sum"]}},
                              "returned": {"$sum": {"$ifNull": [metric + "queryExec.docsReturned.sum", metric + "docsReturned.sum"]}},
                              "scans": {"$sum": metric + "queryPlanner.planShapeCounters.accessPaths.collscan"},
                              "hasWorking": {"$max": {"$cond": [{"$isNumber": metric + "workingTimeMillis.sum"}, 1, 0]}},
                              "first": {"$min": metric + "firstSeenTimestamp"}, "last": {"$max": metric + "latestSeenTimestamp"}}},
                  {"$sort": {"micros": -1}}, {"$limit": limit}]
        found = self.many([(c, "admin", None, p) for c in connections for p in (total, ranked)], "Query statistics")
        return [(rows, whole[0] if whole else None, attempt) for (whole, _), (rows, attempt) in zip(found[::2], found[1::2])]


def since(moment):
    found = date(moment)
    return f"since {stamp(found)}" if found else "since the counter started"


def server_only(names):
    """Atlas Search and the monitoring agents query too. Their work is real but it is not the application's."""
    return bool(names) and all(re.match(r"mongot\b|MongoDB (?:Automation|Monitoring|CPS|MCP Server)\b", str(n) if n else "", re.I) for n in names)
