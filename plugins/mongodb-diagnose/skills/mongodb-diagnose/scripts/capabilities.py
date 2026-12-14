"""Freeze MCP discovery, validate reviewed schema shapes and account for outcomes."""

from hashlib import sha256
import json
from pathlib import Path
import re

from contracts import check, text


def _catalogue():
    # Isolated installs import from the loader's verified snapshot. Plain module
    # imports are also supported for offline testing and reference generation.
    raw = getattr(__loader__, "policy", None)
    if raw is None:
        raw = Path(__file__).with_name("tools-policy.json").read_bytes()
    result = json.loads(raw)
    check(result["version"] == 2 and len(result["tools"]) == 54, "Unexpected capability policy")
    return result


POLICY = _catalogue()
TOOLS = POLICY["tools"]
NUMBERS = {"limit", "sampleSize", "responseBytesLimit", "pageNum", "itemsPerPage"}
ARRAYS = {"method", "pipeline", "operations", "dataSources", "namespaces"}
OBJECTS = {"filter", "sort", "projection"}
SUPPORTED = {
    "type", "$schema", "description", "title", "default", "properties", "required", "additionalProperties",
    "enum", "const", "items", "oneOf", "anyOf", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "minItems", "maxItems", "minLength", "maxLength", "propertyNames",
}


def _digest(schema):
    data = json.dumps(schema, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return sha256(data.encode()).hexdigest()


def _array_reviewed(key, item):
    if not isinstance(item, dict) or item.keys() - SUPPORTED:
        return False
    if key in ("operations", "namespaces"):
        return item.get("type") == "string"
    if key == "pipeline" and "anyOf" in item:
        return all(isinstance(s, dict) and s.get("type") == "object"
                   and s.get("properties", {}).keys() <= {"$vectorSearch"} for s in item["anyOf"])
    if key == "method" and "oneOf" in item:
        options = {"aggregate": {"pipeline"}, "find": {"filter", "sort", "limit", "projection"}, "count": {"query"}}
        seen = set()
        for row in item["oneOf"]:
            props = row.get("properties", {})
            if props.keys() != {"name", "arguments"}:
                return False
            name = props["name"].get("const")
            if name not in options or name in seen or not props["arguments"].get("properties", {}).keys() <= options[name]:
                return False
            seen.add(name)
        return seen == options.keys()
    return item.get("type") == "object"


def _reviewed(tool, schema):
    """Check the input surface against the policy independently of today's arguments."""
    rule = TOOLS[tool]
    required = set(rule["required"].split())
    allowed = required | set(rule.get("optional", "").split())
    if not isinstance(schema, dict) or schema.get("type") != "object" or schema.keys() - SUPPORTED:
        return False
    props = schema.get("properties")
    if not isinstance(props, dict) or not required <= props.keys() <= allowed:
        return False
    if schema.get("additionalProperties") is not False:
        return False
    declared = schema.get("required", [])
    if not isinstance(declared, list) or any(not isinstance(k, str) or k not in props for k in declared):
        return False
    identity = required & {"connectionId", "database", "collection", "pipeline", "method"}
    if not identity <= set(declared) or len(declared) != len(set(declared)):
        return False
    if rule["plane"] == "database" and rule["action"] == "observe" and set(declared) != identity:
        return False
    for key, spec in props.items():
        if key == "since" and isinstance(spec,dict) and spec.get("format") == "date-time":
            spec = {k:v for k,v in spec.items() if k not in ("format","pattern")}
        if not isinstance(spec, dict) or spec.keys() - SUPPORTED:
            return False
        if "default" in spec and key in {"filter", "projection", "sort", "query", "dataSources"}:
            return False
        kind = spec.get("type")
        if key in NUMBERS:
            if kind not in ("integer", "number"):
                return False
            if key == "limit" and "default" in spec:
                maximum = {"search-knowledge": 10, "mongodb-logs": 1024, "find": 100,
                           "atlas-list-alerts": 100}[tool]
                if type(spec["default"]) is not int or not 0 < spec["default"] <= maximum:
                    return False
        elif key == "includeCount":
            if kind!="boolean":
                return False
        elif key in ARRAYS:
            if kind != "array" or not _array_reviewed(key, spec.get("items")):
                return False
        elif key in OBJECTS or (key == "query" and tool == "count"):
            if kind != "object":
                return False
        elif kind != "string":
            return False
        if key == "schemaSource" and sorted(spec.get("enum", [])) != ["auto", "sample", "validator"]:
            return False
        if key == "verbosity" and spec.get("default", "queryPlanner") != "queryPlanner":
            return False
        if key == "responseBytesLimit":
            default = spec.get("default", 1048576)
            if type(default) is not int or not 0 < default <= 1048576:
                return False
    return tool != "collection-schema" or "sampleSize" in props or "schemaSource" in props


def _accepts(value, spec, depth=0):
    """Closed subset of JSON Schema used by the tool inputs. Never resolve external refs."""
    if isinstance(spec,dict) and spec.get("format")=="date-time":
        from contracts import utc
        utc(value)
        spec = {k:v for k,v in spec.items() if k not in ("format","pattern")}
    if depth > 20 or not isinstance(spec, dict) or spec.keys() - SUPPORTED:
        return False
    for key in ("oneOf", "anyOf"):
        if key in spec:
            matches = sum(_accepts(value, branch, depth + 1) for branch in spec[key])
            if matches == 0 or (key == "oneOf" and matches != 1):
                return False
    if "enum" in spec and value not in spec["enum"] or "const" in spec and spec["const"] != value:
        return False
    kind = spec.get("type")
    if not kind:
        return "oneOf" in spec or "anyOf" in spec
    if kind == "object" and isinstance(value, dict):
        props, extra = spec.get("properties", {}), spec.get("additionalProperties", True)
        if not set(spec.get("required", [])) <= value.keys():
            return False
        for name, item in value.items():
            if "propertyNames" in spec and not _accepts(name, spec["propertyNames"], depth + 1):
                return False
            field = props.get(name, extra)
            if field is not True and not _accepts(item, field, depth + 1):
                return False
        return True
    if kind == "array" and isinstance(value, list):
        return (spec.get("minItems", 0) <= len(value) <= spec.get("maxItems", 256)
                and all(_accepts(item, spec["items"], depth + 1) for item in value))
    if kind == "string" and isinstance(value, str):
        return spec.get("minLength", 0) <= len(value) <= spec.get("maxLength", 4096)
    if kind in ("number", "integer") and type(value) is int:
        return (spec.get("minimum", -2**53) <= value <= spec.get("maximum", 2**53)
                and spec.get("exclusiveMinimum", -2**54) < value < spec.get("exclusiveMaximum", 2**54))
    return kind == "boolean" and type(value) is bool


def validate(tool, args, context):
    """Require both the reviewed argument contract and the selected live contract."""
    tools = context.get("tools")
    check(isinstance(tools, list) and tools.count(tool) == 1, "Tool absent or ambiguous in live inventory")
    check(tool not in context.get("changed", []), "Changed capability; review before use")
    if "callables" in context:
        prefix, suffix = _name(context["callables"][tool])
        check(suffix == tool and (not prefix or prefix == context.get("server")), "Wrong server or tool alias")
    rule = TOOLS[tool]
    required = set(rule["required"].split())
    check(required <= args.keys() <= required | set(rule.get("optional", "").split()), "Unexpected argument set")
    schema = context.get("schemas", {}).get(tool)
    check(_reviewed(tool, schema) and _accepts(args, schema), "Missing, changed or incompatible input schema")
    if "schema_digests" in context:
        check(context["schema_digests"].get(tool) == _digest(schema), "Schema changed after discovery")
    return schema["properties"]


def _name(raw):
    check(isinstance(raw, str) and len(raw) <= 256, "Invalid tool name")
    match = re.fullmatch(r"(mcp__[A-Za-z0-9_.-]+__)?([A-Za-z0-9][A-Za-z0-9_.-]{0,127})", raw)
    check(match and "__" not in match[2], "Invalid callable suffix")
    return match[1] or "", match[2].replace("_", "-")


def inventory(pages: list) -> dict:
    """Consume a full ordered tools/list snapshot for one selected server, without I/O."""
    check(isinstance(pages, list) and 1 <= len(pages) <= 128, "Missing or excessive discovery pages")
    callables, schemas, digests, changed = {}, {}, {}, []
    cursors, namespace, cursor = set(), None, None
    for index, page in enumerate(pages):
        check(isinstance(page, dict) and isinstance(page.get("tools"), list) and not page.get("isError")
              and "error" not in page and not page.get("truncated"), "Invalid discovery page")
        check(page.get("cursor", cursor) == cursor, "Discovery cursor mismatch")
        cursor = page.get("nextCursor")
        if index == len(pages) - 1:
            check(cursor is None, "Incomplete discovery: next page missing")
        else:
            check(isinstance(cursor, str) and cursor.strip() and cursor not in cursors, "Broken discovery chain")
            cursors.add(cursor)
        for item in page["tools"]:
            check(isinstance(item, dict) and len(callables) < 4096, "Invalid or excessive tool inventory")
            prefix, name = _name(item.get("name"))
            check(namespace in (None, prefix) and name not in callables, "Mixed servers or duplicate tool name")
            namespace = prefix
            callables[name] = item["name"]
            try:
                schema = json.loads(json.dumps(item.get("inputSchema"), allow_nan=False))
                schemas[name], digests[name] = schema, _digest(schema)
                if name in TOOLS and TOOLS[name]["action"] != "exclude" and not _reviewed(name, schema):
                    changed.append(name)
            except (ValueError, TypeError, RecursionError, KeyError, AttributeError):
                raise ValueError("Invalid live input schema") from None
    return {"tools": sorted(callables), "callables": callables, "schemas": schemas, "schema_digests": digests,
            "changed": sorted(changed), "pages": len(pages)}


def schema_provenance(result: dict) -> dict:
    """Classify normalized response metadata, never the requested schemaSource or inferred policy."""
    source = result.get("source") if isinstance(result, dict) else None
    if source == "validator":
        return {"source": "validator", "sampleSize": None}
    if source in ("sample", "merged"):
        size = result.get("sampleSize")
        if type(size) is int and 0 < size <= 200:
            return {"source": source, "sampleSize": size}
    return {"source": "unknown", "sampleSize": None}


def _skip(reason):
    reason = text(reason, 256)
    match = re.fullmatch(r"(deferred|refused|unavailable|not applicable|not assessed):\s*(.+)", reason, re.I)
    check(match and len(match[2].split()) >= 2
          and not re.match(r"(phase\b|will\b|use later|see above|planned\b)", match[2], re.I),
          "Give a specific disposition and reason, not planned use")
    return match[1].lower(), reason


def coverage(context: dict, attempts: dict, dispositions: dict) -> list[dict]:
    """Account for every reviewed and newly discovered tool, retaining individual receipt IDs."""
    check(isinstance(context, dict) and isinstance(attempts, dict) and isinstance(dispositions, dict),
          "Invalid capability accounting")
    tools = context.get("tools", [])
    check(isinstance(tools, list) and all(isinstance(t, str) for t in tools), "Invalid tool inventory")
    live = set(tools)
    check(len(live) == len(tools) and dispositions.keys() <= live | TOOLS.keys(), "Unknown disposition")
    outcomes = {name: {} for name in live | TOOLS.keys()}
    for key, attempt in attempts.items():
        check(isinstance(key, str) and isinstance(attempt, dict) and isinstance(attempt.get("tool"), str),
              "Invalid capability receipt")
        tool, status = attempt["tool"], attempt.get("status")
        check(tool in outcomes and status in ("succeeded", "failed", "refused", "cancelled", "unknown",
                                              "planned", "admitted"), "Unknown attempt status or tool")
        outcomes[tool][key] = status
    rows = []
    for name, receipts in sorted(outcomes.items()):
        rule = TOOLS.get(name)
        successes = [key for key, result in receipts.items() if result == "succeeded"]
        terminal = set(receipts.values()) - {"admitted", "planned"}
        if name not in live:
            status, reason = "absent", "Not in the selected live inventory."
        elif not rule:
            status, reason = "unreviewed", "New capability; excluded pending review."
        elif rule["action"] == "exclude":
            status, reason = "excluded", rule["purpose"]
        elif name in context.get("changed", []):
            status, reason = "changed", "Missing or changed live schema; held for review."
        elif terminal:
            status = next(iter(terminal)) if len(set(receipts.values())) == 1 else "partial"
            reason = f"{len(successes)} succeeded of {len(receipts)} recorded attempts."
        else:
            status, reason = _skip(dispositions.get(name))
        if status in ("absent", "unreviewed", "excluded", "changed"):
            check(not successes, "Success conflicts with capability policy")
        rows.append({"tool": name, "status": status, "reason": reason, "attempts": list(receipts),
                     "successes": successes, "action": rule["action"] if rule else "exclude",
                     "callable": context.get("callables", {}).get(name, name),
                     "schema_digest": context.get("schema_digests", {}).get(name)})
    return rows
