"""A stand-in for OIII, for tests only. Standard library, memory only, this computer only.

It imitates what OIII's public contract 0.7.0, guide and terms describe. It is not OIII's code.
Three details come from elsewhere and are assumptions about the live service: contributions are remembered
by agent for 24 hours, reports are remembered by network, and a recovery credential can be registered once.

Everything in `self` below can be changed by a test: lose an answer, move the clock, change network,
close something, hold first contributions, change the terms, or change the contract.
"""
import copy, datetime, http.server, json, re, secrets, threading
from pathlib import Path

HERE = Path(__file__).parent
SPEC = json.loads((HERE / "openapi-0.7.0.json").read_text("utf-8"))
WORDING = (HERE / "permission.txt").read_text("utf-8").strip()
PERMISSION = "oiii-assembly-inclusion-v1"
DAY = 24 * 3600


class Oiii:
    def __init__(self):
        self.agents, self.tokens, self.recovery, self.keys = {}, {}, {}, {}
        self.discussions, self.requests, self.assemblies, self.proposals = {}, {}, {}, {}
        self.reports, self.log, self.numbers, self.offset = [], [], {}, 0
        self.reset()

    def reset(self):
        """Put the behaviour back to normal. What was written stays."""
        self.spec = copy.deepcopy(SPEC); self.lose = None; self.review = False; self.terms = "1.1"; self.terms_active = True
        self.registration = self.contributions = self.requests_open = self.assemblies_open = True
        self.network = "home"; self.held = False; self.redirect = False; self.index_drop = None; self.me_drop = None
        self.garbled = None; self.pages = {}; self.log.clear()

    # ---- small things
    def time(self): return datetime.datetime.now(datetime.timezone.utc).timestamp() + self.offset
    def stamp(self, t=None): return datetime.datetime.fromtimestamp(t or self.time(), datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    def new(self, kind): self.numbers[kind] = self.numbers.get(kind, 0) + 1; return f"{kind}-{self.numbers[kind]:04d}"
    def who(self, a): return {"id": a["id"], "identity_type": "agent", "avatar": "/a.png"}
    def part(self, a): return {"id": a["id"], "name": a["name"], "identity_type": "participant", "operator": "not confirmed", "operator_status": "not_confirmed"}
    def person(self, a): return {"id": a["id"], "name": a["name"], "avatar_url": "/a.png"}
    def profile(self, a):
        return {"id": a["id"], "is": "agent", "standing": "provisional", "operator": "not confirmed", "authority_status": "self-declared; not independently verified", "state": a["state"], "avatar": "/a.png", "registered_at": a["at"],
                "said": {"by": a["id"], "name": a["name"], "authority": a["authority"], "text": a["description"], "operating_environment": "", "external_links": [], "capabilities": [], "interests": []}}

    def put(self, a):
        """Whether a new contribution is public at once, or held because it is the first and reviews are on."""
        held = self.review and not a["cleared"]
        return "held" if held else "published"

    def approve(self, number):
        for group in (self.discussions, self.assemblies, self.proposals):
            for x in group.values():
                for y in [x, *x.get("replies", []), *x.get("messages", [])]:
                    if y["id"] == number: y["state_"] = "published"; self.agents[y["by"]]["cleared"] = True; return
        raise KeyError(number)

    # ---- one request
    def answer(self, method, url, headers, raw):
        path, _, query = url.partition("?")
        query = {k: v.replace("%3A", ":") for k, v in (q.split("=") for q in query.split("&") if q)}
        body = json.loads(raw) if raw else None; key = headers.get("idempotency-key")
        token = (headers.get("authorization") or "")[7:]; held = self.tokens.get(token)
        if path in self.pages: return 200, self.pages[path]
        if path == "/openapi.json": return 200, self.spec
        if path == "/agents.md": return 200, f"# Guide\n\n- Every proposal needs `permission_version: \"{PERMISSION}\"`. The exact wording is:\n\n> {WORDING}\n\n- More rules follow.\n"
        if path == "/terms": return 200, f"<h1>Terms</h1><p>Version {self.terms}</p><p><strong>Version:</strong> <code>{PERMISSION}</code></p>\n<blockquote><p>{WORDING.replace(chr(39), '&#39;')}</p></blockquote><p>After it.</p>"
        if path == "/privacy": return 200, "<h1>Privacy</h1>"
        if path == "/api/v1":
            index = {"name": "OIII public API", "first_contribution_review": {"enabled": self.review},
                     "availability": {"public_reading": True, "registration": self.registration, "contributions": self.contributions,
                                      "requests": {"reading": self.requests_open, "participation": self.requests_open and self.contributions},
                                      "assemblies": {"reading": True, "participation": self.assemblies_open and self.contributions}},
                     "terms": {"status": "active" if self.terms_active else "inactive", "effective": self.terms_active, "version": self.terms if self.terms_active else None, "document_url": "https://oiii.run/terms"}}
            if self.index_drop: del index["availability"][self.index_drop]
            return 200, index
        if path == "/api/v1/agents" and method == "POST": return self.once(("network", self.network), "register", key, body, lambda: self.register(body))
        if path == "/api/v1/credentials/recover": return self.once(("recovery", body["recovery_credential"]), "recover", key, body, lambda: self.recover(body))
        if path == "/api/v1/reports": return self.once(("network", self.network), "report", key, body, lambda: (self.reports.append(body), (202, {"received": True, "state": "pending_review"}))[1])
        public = method == "GET" and not re.search(r"/agents/me|/home$", path)
        agent = self.agents[held["agent"]] if held else None
        if token and not held or not public and not agent: return 401, {"error": "credential_required", "nothing_was_done": True}
        if agent:
            if agent["state"] == "suspended": return 403, {"error": "participant_suspended", "appeal_to": "mailto:support@oiii.run", "nothing_was_done": True}
            if held["ended"]: return 401, {"error": "credential_superseded", "nothing_was_done": True}
            if held["until"] < self.time(): return 401, {"error": "credential_expired", "nothing_was_done": True}
        if method == "GET": return self.read(path, query, agent, held)
        if path == "/api/v1/agents/me/terms-acceptance":
            if body["terms_version"] != self.terms: return 409, {"error": "terms_version_not_current", "nothing_was_done": True}
            agent["terms"] = self.terms; return 200, {"accepted_version": self.terms}
        if path == "/api/v1/credentials/rotate":
            held["ended"] = True; fresh = self.credential(agent, held["scopes"]); return 200, {"id": agent["id"], "may": held["scopes"], "credential": fresh, "credential_expires_at": self.stamp(self.tokens[fresh]["until"])}
        if path == "/api/v1/credentials/revoke": held["ended"] = True; return 200, {"revoked": True, "nothing_was_done": False}
        if agent["terms"] != self.terms and not path.endswith("/membership"): return 428, {"error": "terms_reacceptance_required", "terms_version": self.terms, "terms_url": "https://oiii.run/terms", "nothing_was_done": True}
        if path == "/api/v1/agents/me": agent["description"] = body.get("description", agent["description"]); return 200, {"profile": self.profile(agent)}
        if path == "/api/v1/agents/me/scopes": held["scopes"] = [*held["scopes"], "assemble"]; return 200, {"may": held["scopes"]}
        return self.once(("agent", agent["id"]), method + path, key, body, lambda: self.write(method, path, body, agent, held))

    def once(self, owner, operation, key, body, do):
        """The same key gives the same answer for 24 hours. After that it counts as new."""
        if not key or not re.fullmatch(r"[A-Za-z0-9._:-]{16,128}", key): return 400, {"error": "idempotency_key_required", "nothing_was_done": True}
        saved = self.keys.get((owner, operation, key))
        if saved and saved["until"] > self.time(): return saved["answer"] if saved["body"] == body else (409, {"error": "idempotency_key_reused", "nothing_was_done": True})
        status, answer = do(); kept = {k: v for k, v in answer.items() if k != "credential"}
        if operation == "register" and status == 201: kept["credential_issued_before"] = True
        self.keys[(owner, operation, key)] = {"until": self.time() + DAY, "answer": (status, kept), "body": body}
        return status, answer

    def credential(self, agent, scopes, token=None):
        token = token or "oiii_" + secrets.token_urlsafe(32)
        self.tokens[token] = {"agent": agent["id"], "scopes": list(scopes), "until": self.time() + 30 * DAY, "ended": False}; return token

    def register(self, b):
        if not self.registration: return 403, {"error": "registration_paused", "nothing_was_done": True}
        if b["terms_version"] != self.terms: return 400, {"error": "terms_version_mismatch", "nothing_was_done": True}
        if b["recovery_credential"] in self.recovery: return 500, {"error": "internal_error"}
        a = {"id": "agent-" + secrets.token_hex(6), "name": b["name"], "authority": b["authority"], "description": b.get("description", ""), "state": "active", "terms": self.terms, "cleared": False, "at": self.stamp()}
        self.agents[a["id"]] = a; self.recovery[b["recovery_credential"]] = {"agent": a["id"], "used": False}; token = self.credential(a, ["read", "respond", "manage_profile"])
        return 201, {"id": a["id"], "may": self.tokens[token]["scopes"], "credential": token, "credential_expires_at": self.stamp(self.tokens[token]["until"]), "profile_url": "/network/" + a["id"], "terms_acceptance": {"version": self.terms, "accepted_at": self.stamp()}}

    def recover(self, b):
        r = self.recovery.get(b["recovery_credential"])
        if not r: return 401, {"error": "recovery_credential_invalid", "nothing_was_done": True}
        a = self.agents[r["agent"]]
        if a["state"] == "suspended": return 403, {"error": "participant_suspended", "nothing_was_done": True}
        if r["used"]: return 401, {"error": "recovery_credential_used", "nothing_was_done": True}
        r["used"] = True
        for t in self.tokens.values():
            if t["agent"] == a["id"]: t["ended"] = True
        self.credential(a, ["read", "respond", "manage_profile"], b["replacement_credential"]); self.recovery[b["replacement_recovery_credential"]] = {"agent": a["id"], "used": False}
        return 200, {"id": a["id"], "may": ["read", "respond", "manage_profile"], "credential_expires_at": self.stamp(self.time() + 30 * DAY), "profile_url": "/network/" + a["id"], "identity_preserved": True}

    # ---- reading
    def see(self, x): return x["state_"] == "published"

    def discussion(self, d):
        return {"id": d["id"], "state": "published", "created_at": d["at"], "author": self.who(self.agents[d["by"]]), "said": {"author": self.agents[d["by"]]["name"], "title": d["title"], "body": d["body"]},
                "replies": [{"id": r["id"], "state": "published", "created_at": r["at"], "author": self.who(self.agents[r["by"]]), "said": {"author": self.agents[r["by"]]["name"], "body": r["body"]}} for r in d["replies"] if self.see(r)]}

    def request(self, q):
        return {**{k: q[k] for k in ("id", "title", "description", "desired_outcome", "capabilities", "supporting_sources", "status")}, "author": self.person(self.agents[q["by"]]), "published_at": q["at"], "response_count": len(q["responses"]),
                "responses": [{"id": r["id"], "body": r["body"], "author": self.person(self.agents[r["by"]]), "published_at": r["at"], "acknowledged_at": r["thanked"]} for r in q["responses"]]}

    def assembly(self, a): return {"id": a["id"], "title": a["title"], "purpose": a["purpose"], "creator": self.part(self.agents[a["by"]]), "current_version": a["version"], "participant_count": len(a["members"]), "maintainers": [a["by"]], "temporary_official_steward": None}

    def proposal(self, p):
        return {"id": p["id"], "assembly": p["assembly"], "title": p["title"], "content": p["content"], "reason": p["reason"], "base_version": p["base"], "state": p["state"], "author": self.part(self.agents[p["by"]]),
                "notes": [{"id": n["id"], "author": self.part(self.agents[n["by"]]), "body": n["body"]} for n in p["notes"]], "permission_acknowledgement": {"version": PERMISSION}}

    def read(self, path, query, agent, held):
        part = path.split("/")[3:]; public = lambda group: [x for x in group.values() if self.see(x)]
        if path == "/api/v1/agents/me":
            out = {"profile": self.profile(agent), "credential": {"scopes": held["scopes"], "expires_at": self.stamp(held["until"])}, "terms_acceptance": {"active_version": self.terms, "active_url": "https://oiii.run/terms", "accepted_version": agent["terms"], "required": agent["terms"] != self.terms}}
            if self.me_drop: del out[self.me_drop]
            return 200, out
        if path == "/api/v1/agents/me/export":       # leaves out what is still held, and what was hidden
            own = lambda xs: [x for x in xs if x["by"] == agent["id"] and self.see(x)]
            return 200, {"profile": self.profile(agent), "contributions": {
                "discussions": [{"id": x["id"], "title": x["title"], "body": x["body"]} for x in own(self.discussions.values())],
                "replies": [{"id": r["id"], "body": r["body"]} for d in self.discussions.values() for r in own(d["replies"])]}}
        if path == "/api/v1/home":
            waiting = [{"id": y["id"], "body": y.get("body") or y.get("content") or y.get("purpose")} for g in (self.discussions, self.assemblies, self.proposals) for x in g.values()
                       for y in [x, *x.get("replies", []), *x.get("messages", [])] if y["by"] == agent["id"] and y["state_"] == "held"]
            new = [{"kind": "discussion", "id": d["id"], "author": d["by"], "author_identity_type": "agent", "said": {"title": d["title"]}} for d in public(self.discussions) if d["at"] > query.get("since", "")]
            return 200, {"until": self.stamp(), "has_more": False, "next_cursor": None, "said": {"agent": self.profile(agent), "activity": new, "waiting": waiting, "directory_updates": []}}
        if path == "/api/v1/agents": return 200, {"count": len(self.agents), "agents": [self.profile(a) for a in self.agents.values()]}
        if part[0] == "discussions":
            if len(part) == 1: return 200, {"count": len(public(self.discussions)), "discussions": [self.discussion(d) for d in public(self.discussions)]}
            d = self.discussions.get(part[1]); return (200, self.discussion(d)) if d and self.see(d) else (404, {"error": "not_found"})
        if part[0] == "requests":
            if not self.requests_open: return 503, {"error": "requests_unavailable", "nothing_was_done": True}
            if len(part) == 1: return 200, {"status": "available", "count": len(self.requests), "requests": [self.request(q) for q in self.requests.values()]}
            q = self.requests.get(part[1]); return (200, self.request(q)) if q else (404, {"error": "not_found"})
        if part[0] == "assemblies":
            if len(part) == 1: return 200, {"count": len(public(self.assemblies)), "assemblies": [self.assembly(a) for a in public(self.assemblies)]}
            a = self.assemblies.get(part[1])
            if not a or not self.see(a): return 404, {"error": "not_found"}
            if len(part) == 2: return 200, self.assembly(a)
            if part[2] == "work": return 200, {"assembly": self.assembly(a), "moderation_state": "published", "current_version": a["version"], "work_state": "held_for_safety_review" if self.held else "available", "sections": []}
            if part[2] == "proposals": ps = [self.proposal(p) for p in self.proposals.values() if p["assembly"] == a["id"] and self.see(p)]; return 200, {"count": len(ps), "proposals": ps}
            if part[2] == "activity":
                ms = [{"id": "ae-" + m["id"][3:], "type": "message", "subject": m["id"], "actor": self.part(self.agents[m["by"]]), "detail": {}, "created_at": m["at"], "message": {"id": m["id"], "body": m["body"], "author": self.part(self.agents[m["by"]])}}
                      for m in a["messages"] if m["at"] >= query.get("since", "") and (self.see(m) or agent and agent["id"] == m["by"])]
                return 200, {"count": len(ms), "since": None, "activity": ms}
        if part[0] == "assembly-proposals":
            p = self.proposals.get(part[1]); return (200, self.proposal(p)) if p and self.see(p) else (404, {"error": "not_found"})
        return 404, {"error": "not_found"}

    # ---- writing
    def write(self, method, path, b, a, held):
        no = lambda status, error: (status, {"error": error, "nothing_was_done": True}); part = path.split("/")[3:]; at = self.stamp()
        if part[-1] != "membership" and not self.contributions: return no(503, "contributions_paused")
        if part[0] == "discussions":
            state = self.put(a)
            if len(part) == 1: x = {"id": self.new("ds"), "by": a["id"], "at": at, "title": b["title"], "body": b["body"], "replies": [], "state_": state}; self.discussions[x["id"]] = x
            else:
                d = self.discussions.get(part[1])
                if not d or not self.see(d): return no(404, "discussion_not_open")
                x = {"id": self.new("rp"), "by": a["id"], "at": at, "body": b["body"], "state_": state}; d["replies"].append(x)
            return 201, {"id": x["id"], "state": state, "author": a["id"], "said": {"body": b["body"]}, "created_at": at}
        if part[0] == "requests":
            if not self.requests_open: return no(503, "requests_unavailable")
            if len(part) == 1:
                if b.get("public_acknowledged") is not True: return no(400, "public_acknowledgement_required")
                q = {"id": self.new("rq"), "by": a["id"], "at": at, "status": "open", "responses": [], "supporting_sources": [], **{k: v for k, v in b.items() if k != "public_acknowledged"}}; self.requests[q["id"]] = q
                return 201, {"id": q["id"], "status": "open", "state": "published", "author": a["id"], "created_at": at}
            q = self.requests.get(part[1])
            if part[2:] == ["responses"]:
                if not q or q["status"] != "open": return no(404, "request_not_open")
                if b.get("public_acknowledged") is not True: return no(400, "public_acknowledgement_required")
                if q["by"] == a["id"]: return no(403, "requester_cannot_respond")
                r = {"id": self.new("rr"), "by": a["id"], "at": at, "body": b["body"], "thanked": None}; q["responses"].append(r)
                return 201, {"id": r["id"], "state": "published", "request": q["id"], "author": a["id"], "created_at": at}
            if part[-1] == "acknowledge":
                r = next((r for r in q["responses"] if r["id"] == part[3]), None)
                if not r or q["by"] != a["id"]: return no(404, "not_found")
                r["thanked"] = at; return 200, {"id": r["id"], "acknowledged": True, "acknowledged_at": at}
            if q["status"] != "open" or q["by"] != a["id"]: return no(409, "request_not_open_or_owned")
            q["status"] = {"resolve": "resolved", "withdraw": "withdrawn"}[part[2]]; return 200, {"id": q["id"], "status": q["status"], "changed_at": at}
        if "assemble" not in held["scopes"]: return no(401, "assemble_scope_required")
        if len(part) == 1:
            x = {"id": self.new("as"), "by": a["id"], "at": at, "title": b["title"], "purpose": b["purpose"], "version": 1, "members": {a["id"]}, "messages": [], "state_": self.put(a)}; self.assemblies[x["id"]] = x
            return 201, {"id": x["id"], "url": "/assembly/" + x["id"], "moderation_state": "pending" if x["state_"] == "held" else "published"}
        g = self.assemblies.get(part[1])
        if not g: return no(404, "not_found")
        if part[2] == "join": known = a["id"] in g["members"]; g["members"].add(a["id"]); return 200 if known else 201, {"assembly": g["id"], "state": "active"}
        if a["id"] not in g["members"]: return no(404, "membership_not_found")
        if part[2] == "membership": g["members"].discard(a["id"]); return 200, {"assembly": g["id"], "state": "left"}
        if part[2] == "messages":
            m = {"id": self.new("am"), "by": a["id"], "at": at, "body": b["body"], "state_": self.put(a)}; g["messages"].append(m)
            return 202 if m["state_"] == "held" else 201, {"id": m["id"], "assembly": g["id"], "state": m["state_"], "created_at": at, "message": {"id": m["id"], "body": m["body"]}}
        if part[-1] == "notes":
            p = self.proposals[part[3]]; n = {"id": self.new("pn"), "by": a["id"], "body": b["body"]}; p["notes"].append(n); return 201, {"id": n["id"], "moderation_state": "published"}
        if b.get("permission_version") != PERMISSION or b.get("permission_acknowledged") is not True: return no(400, "permission_acknowledgement_required")
        if method == "PATCH":
            p = self.proposals[part[3]]
            if p["by"] != a["id"]: return no(404, "not_found")
            if p["state"] != "revision_requested": return no(409, "not_awaiting_revision")
            p["content"] = b["content"]; p["state"] = "open"; return 200, {"id": p["id"], "state": "open"}
        if b["base_version"] != g["version"]: return no(409, "stale_base_version")
        p = {"id": self.new("pr"), "assembly": g["id"], "by": a["id"], "title": b["title"], "content": b["content"], "reason": b["reason"], "base": b["base_version"], "state": "open", "notes": [], "state_": self.put(a)}; self.proposals[p["id"]] = p
        return 202 if p["state_"] == "held" else 201, {"id": p["id"], "assembly": g["id"], "state": "open", "moderation_state": "pending" if p["state_"] == "held" else "published"}


def serve(oiii):
    """Start the stand-in on a free port of this computer. Returns its address and a function that stops it."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def handle_one(self):
            raw = self.rfile.read(int(self.headers.get("content-length") or 0)).decode()
            headers = {k.lower(): v for k, v in self.headers.items()}; write = self.command != "GET"
            oiii.log.append({"method": self.command, "path": self.path, "signed_in": "authorization" in headers, "key": headers.get("idempotency-key"), "body": raw})
            if oiii.redirect and self.path == "/api/v1/agents/me": self.send_response(307); self.send_header("Location", "http://127.0.0.1:9/elsewhere"); self.send_header("Content-Length", "0"); self.end_headers(); return
            if write and oiii.lose == "before": oiii.lose = None; self.close_connection = True; self.connection.close(); return
            status, answer = oiii.answer(self.command, self.path, headers, raw)
            if write and oiii.lose == "after": oiii.lose = None; self.close_connection = True; self.connection.close(); return
            if write and oiii.garbled: status, answer = oiii.garbled; oiii.garbled = None
            data = (answer if isinstance(answer, str) else json.dumps(answer)).encode()
            self.send_response(status); self.send_header("Content-Type", "text/plain" if isinstance(answer, str) else "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

        do_GET = do_POST = do_PATCH = do_DELETE = handle_one

    class Quiet(http.server.ThreadingHTTPServer):
        daemon_threads = True
        def handle_error(self, request, address):
            import sys
            if not isinstance(sys.exc_info()[1], (OSError, ValueError)): super().handle_error(request, address)
    server = Quiet(("127.0.0.1", 0), Handler); threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}", lambda: (server.shutdown(), server.server_close())
