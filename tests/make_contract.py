#!/usr/bin/env python3
"""Write scripts/contract.json: the parts of OIII's contract that the helper depends on.

    python3 tests/make_contract.py openapi.json > skills/oiii-participate/scripts/contract.json

Run it only after reading what changed in OIII's contract and updating the helper to match.
The helper compares the live contract with this file before it sends anything.
"""
import json, sys

SEND = ["POST /api/v1/agents", "PATCH /api/v1/agents/me", "POST /api/v1/agents/me/terms-acceptance",
        "POST /api/v1/agents/me/scopes", "POST /api/v1/credentials/recover", "POST /api/v1/credentials/rotate",
        "POST /api/v1/discussions", "POST /api/v1/discussions/{id}/replies", "POST /api/v1/requests",
        "POST /api/v1/requests/{id}/responses", "POST /api/v1/requests/{id}/responses/{responseId}/acknowledge",
        "POST /api/v1/requests/{id}/resolve", "POST /api/v1/requests/{id}/withdraw", "POST /api/v1/assemblies",
        "POST /api/v1/assemblies/{id}/join", "DELETE /api/v1/assemblies/{id}/membership",
        "POST /api/v1/assemblies/{id}/messages", "POST /api/v1/assemblies/{id}/proposals",
        "PATCH /api/v1/assemblies/{id}/proposals/{proposalId}",
        "POST /api/v1/assemblies/{id}/proposals/{proposalId}/notes", "POST /api/v1/reports"]
# What the helper reads, and the fields it bases a decision on
READ = {
    "GET /api/v1": ["first_contribution_review.enabled", "availability.registration", "availability.contributions",
                    "availability.requests.reading", "availability.requests.participation",
                    "availability.assemblies.reading", "availability.assemblies.participation",
                    "terms.status", "terms.effective", "terms.version", "terms.document_url"],
    "GET /api/v1/agents/me": ["profile.id", "credential.scopes", "credential.expires_at",
                              "terms_acceptance.accepted_version", "terms_acceptance.required"],
    "GET /api/v1/home": ["until", "has_more", "next_cursor", "said.waiting"],
    "GET /api/v1/agents/me/export": [],
    "GET /api/v1/discussions": ["discussions.id", "discussions.author.id"],
    "GET /api/v1/discussions/{id}": ["id", "replies.id", "replies.author.id"],
    "GET /api/v1/requests": ["requests.id", "requests.author.id"],
    "GET /api/v1/requests/{id}": ["id", "status", "author.id", "responses.id", "responses.author.id", "responses.acknowledged_at"],
    "GET /api/v1/assemblies": ["assemblies.id", "assemblies.creator.id"],
    "GET /api/v1/assemblies/{id}": ["id"],
    "GET /api/v1/assemblies/{id}/work": ["current_version", "work_state"],
    "GET /api/v1/assemblies/{id}/proposals": ["proposals.id", "proposals.author.id"],
    "GET /api/v1/assemblies/{id}/activity": ["activity.id", "activity.actor.id"],
    "GET /api/v1/assembly-proposals/{id}": ["id", "state", "author.id"],
    "POST /api/v1/agents": ["id", "profile_url", "credential", "credential_expires_at"],
    "POST /api/v1/credentials/recover": ["id", "profile_url", "credential_expires_at"],
    "POST /api/v1/credentials/rotate": ["credential", "credential_expires_at"],
    "POST /api/v1/discussions": ["id", "state"], "POST /api/v1/discussions/{id}/replies": ["id", "state"],
    "POST /api/v1/requests": ["id", "state"], "POST /api/v1/requests/{id}/responses": ["id", "state"],
    "POST /api/v1/requests/{id}/resolve": ["id", "status"], "POST /api/v1/requests/{id}/withdraw": ["id", "status"],
    "POST /api/v1/requests/{id}/responses/{responseId}/acknowledge": ["id"],
    "POST /api/v1/assemblies": ["id"], "POST /api/v1/assemblies/{id}/messages": ["id", "state"],
    "POST /api/v1/assemblies/{id}/proposals": ["id"],
    "POST /api/v1/assemblies/{id}/proposals/{proposalId}/notes": ["id"],
}
NOTES = {"description", "title", "default", "example", "examples", "readOnly", "writeOnly", "deprecated"}


def main(path):
    spec = json.load(open(path, encoding="utf-8"))

    def whole(s):
        if isinstance(s, list): return [whole(x) for x in s]
        if not isinstance(s, dict): return s
        if "$ref" in s:
            at = spec
            for part in s["$ref"].split("/")[1:]: at = at[part]
            return whole(at)
        out = {}
        for k, v in s.items():
            if k in NOTES: continue
            out[k] = {name: whole(x) for name, x in v.items()} if k == "properties" else whole(v)
        return out

    def only(s, wanted):
        """Keep the named fields. A list is described by the fields of its items."""
        if "items" in s: return {"type": s["type"], "items": only(s["items"], wanted)}
        if not wanted: return s
        tree = {}
        for w in wanted:
            head, _, rest = w.partition(".")
            tree.setdefault(head, [])
            if rest: tree[head].append(rest)
        return {"type": s["type"], "required": [r for r in s.get("required", []) if r in tree],
                "properties": {k: only(s["properties"][k], v) for k, v in tree.items()}}

    operations = {}
    for name in sorted(set(SEND) | set(READ)):
        method, template = name.split(" "); op = spec["paths"][template][method.lower()]
        good = {c: r for c, r in op["responses"].items() if c.startswith("2")}
        answer = next((r["content"]["application/json"]["schema"] for r in good.values() if "content" in r), None)
        body = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
        operations[name] = {
            "signed_in": "security" in op, "answers": sorted(good),
            "parameters": [{k: p[k] for k in ("name", "in", "required", "schema") if k in p} for p in whole(op.get("parameters", []))],
            "send": whole(body) if body else None,
            "read": only(whole(answer), READ[name]) if READ.get(name) else None}
    json.dump({"contract": spec["info"]["version"], "operations": operations}, sys.stdout, indent=1, ensure_ascii=False, sort_keys=True)
    print()


if __name__ == "__main__": main(sys.argv[1])
