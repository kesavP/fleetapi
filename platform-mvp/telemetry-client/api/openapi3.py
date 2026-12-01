#!/usr/bin/env python3
"""Writes api/openapi.json (OpenAPI 3.0.3) from api/swagger.json (Swagger 2.0), the source the Go client is generated from.

The published description of the API is the OpenAPI 3 one; Swagger 2.0 stays the source because go-swagger reads only 2.0. This converts
the parts of Swagger 2.0 the spec uses (query and path parameters, JSON and binary responses, response headers, an API key in a header,
definitions) and fails on anything else, so a new construct is noticed rather than dropped. Standard library only:

    python3 api/openapi3.py api/swagger.json api/openapi.json
"""
import json
import sys

SCHEMA_KEYS = ("type", "format", "enum", "default", "minimum", "maximum", "items")


def refs(node):
    """Rewrites #/definitions/X to #/components/schemas/X, everywhere."""
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k == "$ref" and isinstance(v, str) and v.startswith("#/definitions/"):
                out[k] = "#/components/schemas/" + v[len("#/definitions/"):]
            else:
                out[k] = refs(v)
        return out
    if isinstance(node, list):
        return [refs(v) for v in node]
    return node


def parameter(p, where):
    if p.get("in") not in ("query", "path", "header"):
        raise SystemExit(f"{where}: parameter {p.get('name')} is in {p.get('in')!r}, which this converter does not handle")
    out = {"name": p["name"], "in": p["in"], "required": bool(p.get("required", False))}
    if p.get("description"):
        out["description"] = p["description"]
    schema = {k: p[k] for k in SCHEMA_KEYS if k in p}
    if p.get("type") == "array":
        fmt = p.get("collectionFormat", "csv")
        if fmt == "multi":
            out["style"], out["explode"] = "form", True
        elif fmt == "csv":
            out["style"], out["explode"] = "form", False
        else:
            raise SystemExit(f"{where}: collectionFormat {fmt!r} is not handled")
    out["schema"] = schema
    return out


def response(r, produces, where):
    out = {"description": r.get("description", "")}
    if "headers" in r:
        out["headers"] = {name: {"description": h.get("description", ""), "schema": {k: h[k] for k in SCHEMA_KEYS if k in h}}
                          for name, h in r["headers"].items()}
    schema = r.get("schema")
    if schema is not None:
        if schema.get("type") == "file":
            binary = [m for m in produces if m != "application/json"]
            if not binary:
                raise SystemExit(f"{where}: a file response needs a non-JSON media type in produces")
            out["content"] = {m: {"schema": {"type": "string", "format": "binary"}} for m in binary}
        else:
            out["content"] = {"application/json": {"schema": refs(schema)}}
    return out


def convert(s):
    if s.get("swagger") != "2.0":
        raise SystemExit("not a Swagger 2.0 document")
    out = {
        "openapi": "3.0.3",
        "info": s["info"],
        "servers": [{"url": "{scheme}://{hub}" + s.get("basePath", ""),
                     "variables": {"scheme": {"default": "https", "enum": ["https", "http"]},
                                   "hub": {"default": "hub.example.com", "description": "The hub's host (and port)."}}}],
        "tags": s.get("tags", []),
        "security": s.get("security", []),
        "paths": {},
        "components": {"schemas": refs(s.get("definitions", {})), "securitySchemes": {}},
    }
    for name, d in s.get("securityDefinitions", {}).items():
        if d.get("type") != "apiKey":
            raise SystemExit(f"security {name}: only apiKey is handled")
        out["components"]["securitySchemes"][name] = {"type": "apiKey", "name": d["name"], "in": d["in"],
                                                      **({"description": d["description"]} if "description" in d else {})}
    global_produces = s.get("produces", ["application/json"])
    for path, methods in s["paths"].items():
        out["paths"][path] = {}
        for method, op in methods.items():
            where = f"{method.upper()} {path}"
            if "consumes" in op or any(p.get("in") in ("body", "formData") for p in op.get("parameters", [])):
                raise SystemExit(f"{where}: request bodies are not handled")
            produces = op.get("produces", global_produces)
            new = {k: op[k] for k in ("operationId", "tags", "summary", "description") if k in op}
            new["parameters"] = [parameter(p, where) for p in op.get("parameters", [])]
            new["responses"] = {code: response(r, produces, f"{where} {code}") for code, r in op["responses"].items()}
            out["paths"][path][method] = new
    return out


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: openapi3.py <swagger.json> <openapi.json>")
    with open(sys.argv[1]) as f:
        doc = convert(json.load(f))
    with open(sys.argv[2], "w") as f:
        json.dump(doc, f, indent=2)
        f.write("\n")
