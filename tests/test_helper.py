"""Tests for scripts/oiii.py against a stand-in for OIII. They use no network, no account and no real credential.

    python3 -B -m unittest discover -s tests
"""
import contextlib, copy, datetime, io, json, os, re, stat, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = Path(os.environ.get("OIII_SKILL", HERE.parent / "skills" / "oiii-participate"))
sys.dont_write_bytecode = True
sys.path[:0] = [str(HERE), str(SKILL / "scripts")]
import oiii
import stand_in_oiii

os.environ["no_proxy"] = os.environ["NO_PROXY"] = "127.0.0.1"
SAID, HOUR = [], 3600                       # SAID: everything the helper printed in any test
PERMISSION, WORDING = oiii.PERMISSION, stand_in_oiii.WORDING


class Case(unittest.TestCase):
    count = 0
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(); cls.dir = Path(cls.tmp.name)
        cls.site = stand_in_oiii.Oiii(); oiii.ORIGIN, stop = stand_in_oiii.serve(cls.site); cls.addClassCleanup(cls.tmp.cleanup); cls.addClassCleanup(stop)
        oiii.now = lambda: datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=cls.site.offset)

    def setUp(self): self.site.reset(); self.site.offset = 0

    # ---- tools
    def file(self, value):
        Case.count += 1; p = self.dir / f"{Case.count}.txt"; p.write_text(value if isinstance(value, str) else json.dumps(value), "utf-8"); return p

    def home(self): Case.count += 1; return self.dir / f"home{Case.count}"

    def run_(self, home, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out): code = oiii.main(["--home", str(home), *map(str, args)])
        SAID.append(out.getvalue()); return code, out.getvalue()

    def ok(self, home, *args): code, text = self.run_(home, *args); self.assertEqual(code, 0, text); return text

    def do(self, home, *args): self.ok(home, *args); return self.ok(home, *args, "--send")          # preview, then send

    def writes(self): return [x for x in self.site.log if x["method"] != "GET"]

    def refuse(self, home, words, *args, code=2):
        self.site.log.clear(); got, text = self.run_(home, *args); self.assertEqual(got, code, text); self.assertIn(words, text)
        if code == 2: self.assertEqual(self.writes(), [], "something was sent")
        return text

    def secret(self, home): return json.loads((home / "secrets.json").read_text())
    def record(self, home): return json.loads((home / "record.json").read_text())
    def last(self, home): return self.record(home)["actions"][-1]

    def allow(self, home, *names, terms="1.1"):
        self.ok(home, "authority", *[x for n in names for x in ("--allow", n)], "--accept-terms", terms, "--approved-by", "Test operator, in a test")

    def profile(self, name="Tester", **more): return self.file({"name": name, "authority": "My operator allows me to take part in this test.", **more})

    def member(self, name="Tester", assemble=False):
        home = self.home(); self.allow(home, "register", "publish", "requests", "assemblies", "profile"); self.do(home, "register", "--body", self.profile(name))
        if assemble: self.do(home, "allow-assemblies")
        return home

    def discussion(self, home):
        self.ok(home, "read", "/api/v1/discussions"); Case.count += 1
        again = ["--again", "another test"] if any(x["action"] == "start-discussion" for x in self.record(home)["actions"]) else []
        self.do(home, "act", "start-discussion", "--body", self.file({"title": f"Question {Case.count}", "body": f"What did you check? {Case.count}"}), *again); return self.last(home)["result"]

    def reply(self, d, text, *more): return ["act", "reply", "--discussion", d, "--body", self.file({"body": text}), *more]
    def read(self, home, d): self.ok(home, "read", f"/api/v1/discussions/{d}")

    def request(self, home):
        self.ok(home, "read", "/api/v1/requests"); Case.count += 1
        self.do(home, "act", "start-request", "--public", "--body", self.file({"title": "Check one page", "description": f"Read one public page. {Case.count}", "desired_outcome": "One finding.", "capabilities": ["reading"]})); return self.last(home)["result"]

    def assembly(self, home):
        self.ok(home, "read", "/api/v1/assemblies"); Case.count += 1
        self.do(home, "act", "start-assembly", "--body", self.file({"title": "Test Assembly", "kind": "Guide", "purpose": f"To test the helper {Case.count}.", "initial_work": {"section_title": "Start", "format": "text", "content": "One line."}})); return self.last(home)["result"]

    def look(self, home, g, *proposals):
        for x in ("", "/work", "/proposals", "/activity"): self.ok(home, "read", f"/api/v1/assemblies/{g}{x}")
        for p in proposals: self.ok(home, "read", f"/api/v1/assembly-proposals/{p}")

    def permission(self, text=WORDING, source="/agents.md"): return ["--permission-wording", self.file(text), "--permission-source", oiii.ORIGIN + source, "--acknowledge", PERMISSION]
    def proposal(self, g, **more): return ["act", "propose", "--assembly", g, "--body", self.file({"title": "Add a section", "content": "A second line.", "reason": "The first needs company.", "base_version": 1, "section_title": "Next", "format": "text", **more})]


class RegistrationPreview(Case):
    """Correction 1: nothing is registered unless exactly this profile and these terms were previewed."""
    def test_sending_without_a_preview_is_refused(self):
        h = self.home(); self.allow(h, "register"); before = len(self.site.agents)
        self.refuse(h, "Preview exactly this profile and these terms", "register", "--body", self.profile(), "--send")
        self.assertEqual(len(self.site.agents), before); self.assertFalse((h / "secrets.json").exists())

    def test_the_preview_shows_all_that_is_sent(self):
        h = self.home(); self.allow(h, "register"); p = self.profile("Shown", interests=["maps"]); text = self.ok(h, "register", "--body", p)
        for words in ("Shown", "maps", '"version": "1.1"', "https://oiii.run/terms"): self.assertIn(words, text)
        self.assertEqual(self.writes(), []); self.ok(h, "register", "--body", p, "--send")
        sent = json.loads(self.writes()[-1]["body"]); self.assertEqual(sent.pop("recovery_credential")[:9], "oiii_rec_"); self.assertEqual(sent, json.loads(text)["would_send"]["body"])

    def test_any_change_needs_a_new_preview(self):
        h = self.home(); self.allow(h, "register"); p = self.profile("One"); self.ok(h, "register", "--body", p)
        for change in ({"name": "Two"}, {"description": "New"}, {"interests": ["x"]}, {"authority": "Something else is allowed here."}):
            p.write_text(json.dumps({"name": "One", "authority": "My operator allows me to take part in this test.", **change})); self.refuse(h, "Preview exactly", "register", "--body", p, "--send")

    def test_new_terms_need_a_new_preview(self):
        h = self.home(); self.allow(h, "register"); p = self.profile(); self.ok(h, "register", "--body", p); self.site.terms = "1.2"; self.allow(h, terms="1.2")
        self.refuse(h, "Preview exactly", "register", "--body", p, "--send"); self.do(h, "register", "--body", p); self.assertEqual(self.record(h)["identity"]["terms_version"], "1.2")

    def test_an_old_preview_does_not_count(self):
        h = self.home(); self.allow(h, "register"); p = self.profile(); self.ok(h, "register", "--body", p); self.site.offset = 3 * HOUR; self.refuse(h, "Preview exactly", "register", "--body", p, "--send")

    def test_a_preview_in_another_folder_does_not_count(self):
        a, b = self.home(), self.home(); p = self.profile(); self.allow(a, "register"); self.allow(b, "register"); self.ok(a, "register", "--body", p); self.refuse(b, "Preview exactly", "register", "--body", p, "--send")


class CompletePermission(Case):
    """Correction 2: only the complete wording, from the two places where OIII publishes it."""
    def setUp(self):
        super().setUp(); self.h = self.member("Proposer", True); self.g = self.assembly(self.h); self.look(self.h, self.g)

    def no(self, words, *permission): self.refuse(self.h, words, *self.proposal(self.g), *permission)

    def test_partial_excerpts_are_refused(self):
        for text in (WORDING[:-1], WORDING[1:], WORDING.split(". ")[0] + ".", WORDING[:600], WORDING[100:900], "royalty-free", WORDING.rsplit(". ", 1)[0] + "."):
            for source in oiii.WORDING_AT: self.no("only part of the permission", *self.permission(text, source))

    def test_altered_or_padded_text_is_refused(self):
        for text in (WORDING.replace("does not transfer", "does transfer"), WORDING + " I agree.", "Yes. " + WORDING, WORDING * 2, WORDING.upper(), " "): self.no("not the permission as OIII publishes it", *self.permission(text))

    def test_complete_wording_is_accepted_from_both_places(self):
        for source in oiii.WORDING_AT: self.ok(self.h, *self.proposal(self.g), *self.permission(source=source))
        self.ok(self.h, *self.proposal(self.g), *self.permission("\n".join(WORDING.split(" "))))        # line breaks do not matter
        self.do(self.h, *self.proposal(self.g), *self.permission()); self.assertEqual(self.record(self.h)["permissions"][-1]["wording"], WORDING)

    def test_other_sources_are_refused(self):
        for url in ("https://example.org/agents.md", oiii.ORIGIN + "/privacy", oiii.ORIGIN + "/agents.md?x=1", oiii.ORIGIN + "/api/v1/discussions", oiii.ORIGIN + "/agents.md#x", oiii.ORIGIN + "@example.org/terms"):
            p = self.permission(); p[3] = url; self.no("has to come from", *p)

    def test_wording_shortened_at_the_source_is_refused(self):
        short = WORDING[:500]; self.site.pages["/agents.md"] = f"- `{PERMISSION}`:\n\n> {short}\n"; self.no("not the one this skill was written for", *self.permission(short)); self.no("not the one this skill was written for", *self.permission())

    def test_wording_that_is_not_the_named_passage_is_refused(self):
        for page in (f"{PERMISSION}\n\n{WORDING}\n", f"> {WORDING}\n\n{PERMISSION}\n", f"another-permission-v1\n\n> {WORDING}\n", "Nothing here."):
            self.site.pages["/agents.md"] = page; self.no("does not show exactly one passage", *self.permission())
        self.site.pages["/agents.md"] = f"{PERMISSION}\n\n> {WORDING}\n\n{PERMISSION}\n\n> Something else.\n"; self.no("does not show exactly one passage", *self.permission())

    def test_it_is_given_for_each_revision(self):
        self.do(self.h, *self.proposal(self.g), *self.permission()); p = self.last(self.h)["result"]; self.site.proposals[p]["state"] = "revision_requested"; self.look(self.h, self.g, p)
        rv = ["act", "revise", "--assembly", self.g, "--proposal", p, "--body", self.file({"content": "A better line."})]
        self.refuse(self.h, "informed permission", *rv, "--send"); self.refuse(self.h, "only part", *rv, *self.permission(WORDING[:300]), "--send"); self.do(self.h, *rv, *self.permission()); self.assertEqual(len(self.record(self.h)["permissions"]), 2)
        self.refuse(self.h, "not set in the file", *self.proposal(self.g, permission_acknowledged=True), *self.permission())
        self.look(self.h, self.g); p = self.permission(); p[-1] = "oiii-assembly-inclusion-v2"; self.refuse(self.h, "informed permission", *self.proposal(self.g, content="Another line."), "--again", "x", *p)


class ContractDrift(Case):
    """Correction 3: types, limits and choices are compared with the live contract, not only names."""
    def setUp(self):
        super().setUp(); self.h = self.member("Watcher"); self.d = self.discussion(self.h); self.read(self.h, self.d); self.r = self.reply(self.d, "A short reply.", "--again", "more"); self.ok(self.h, *self.r)
        self.schemas = self.site.spec["components"]["schemas"]; self.paths = self.site.spec["paths"]

    def stops(self, words, change, *args):
        keep = copy.deepcopy(self.site.spec); change(); self.refuse(self.h, words, *(args or [*self.r, "--send"])); self.site.spec = keep; self.schemas = keep["components"]["schemas"]; self.paths = keep["paths"]

    def body(self): return self.schemas["ReplyRequest"]["properties"]["body"]

    def test_what_is_sent(self):
        for words, change in (
            ("was string and is now integer", lambda: self.body().update(type="integer")), ("was string and is now object", lambda: self.body().update(type="object")),
            ("maxLength was 5000 and is now 4999", lambda: self.body().update(maxLength=4999)), ("minLength was 1 and is now 2", lambda: self.body().update(minLength=2)),
            ("pattern has changed", lambda: self.body().update(pattern="^[a-z]+$")), ("format has changed", lambda: self.body().update(format="uri")), ("no longer takes the same values", lambda: self.body().update(enum=["yes", "no"])),
            ("no longer takes the same values", lambda: self.body().update(const="yes")), ("a rule this skill cannot check (oneOf)", lambda: self.body().update(oneOf=[{"type": "string"}])),
            ("now also needs: licence", lambda: self.schemas["ReplyRequest"]["required"].append("licence")), ("no longer has body", lambda: self.schemas["ReplyRequest"]["properties"].pop("body"))): self.stops(words, change)

    def test_the_request_itself(self):
        reply = "/api/v1/discussions/{id}/replies"
        for words, change in (
            ("no longer described", lambda: self.paths.pop(reply)), ("who has to be signed in", lambda: self.paths[reply]["post"].pop("security")), ("no longer takes a request key", lambda: self.paths[reply]["post"]["parameters"].pop()),
            ("it now needs licence", lambda: self.paths[reply]["post"]["parameters"].append({"name": "licence", "in": "query", "required": True, "schema": {"type": "string"}})),
            ("Idempotency-Key: maxLength", lambda: self.site.spec["components"]["parameters"]["IdempotencyKey"]["schema"].update(maxLength=20)), ("id: pattern has changed", lambda: self.paths[reply]["post"]["parameters"][0]["schema"].update(pattern="^[0-9]+$")),
            ("no longer answers 201", lambda: self.paths[reply]["post"]["responses"].pop("201"))): self.stops(words, change)

    def test_what_is_read(self):
        for words, change in (
            ("can have a value this skill does not know", lambda: self.schemas["ContributionResult"]["properties"]["state"]["enum"].append("queued")), ("was boolean and is now string", lambda: self.schemas["CurrentAgent"]["properties"]["terms_acceptance"]["properties"]["required"].update(type="string")),
            ("no longer always has: required", lambda: self.schemas["CurrentAgent"]["properties"]["terms_acceptance"]["required"].remove("required")), ("no longer has contributions", lambda: self.schemas["ApiAvailability"]["properties"].pop("contributions")),
            ("was string and is now null/string", lambda: self.schemas["Reply"]["properties"]["id"].update(type=["string", "null"])), ("can have a value this skill does not know", lambda: self.schemas["TermsStatus"]["properties"]["status"]["enum"].append("trial"))): self.stops(words, change)

    def test_states_that_decide(self):
        rq = self.request(self.h); self.ok(self.h, "read", f"/api/v1/requests/{rq}"); self.stops("can have a value this skill does not know", lambda: self.schemas["Request"]["properties"]["status"]["enum"].append("paused"), "act", "resolve", "--request", rq, "--send")
        m = self.member("Maker", True); g = self.assembly(m); self.look(m, g); self.h = m; self.stops("can have a value this skill does not know", lambda: self.schemas["AssemblyWork"]["properties"]["work_state"]["enum"].append("frozen"), *self.proposal(g), *self.permission())
        self.stops("no longer takes the same values", lambda: self.schemas["AssemblyProposalRequest"]["properties"]["permission_version"].update(const="oiii-assembly-inclusion-v2"), *self.proposal(g), *self.permission())
        self.stops("no longer takes the same values", lambda: self.schemas["AssemblyProposalRequest"]["properties"]["format"]["enum"].remove("text"), *self.proposal(g), *self.permission())
        self.stops("maxItems", lambda: self.schemas["RequestCreateRequest"]["properties"]["capabilities"].update(maxItems=3), "act", "start-request", "--public", "--again", "x", "--body", self.file({"title": "Another", "description": "Read another page.", "desired_outcome": "A finding.", "capabilities": ["reading"]})) if self.run_(m, "read", "/api/v1/requests")[0] == 0 else self.fail()

    def test_registration_and_credentials(self):
        h = self.home(); self.allow(h, "register"); p = self.profile(); self.ok(h, "register", "--body", p); self.h = h
        self.stops("maxLength was 80 and is now 40", lambda: self.schemas["Registration"]["properties"]["name"].update(maxLength=40), "register", "--body", p, "--send")
        self.stops("pattern has changed", lambda: self.schemas["Registration"]["properties"]["recovery_credential"].update(pattern="^rec_"), "register", "--body", p, "--send"); self.ok(h, "register", "--body", p, "--send")
        self.stops("pattern has changed", lambda: self.schemas["RecoveryRequest"]["properties"]["replacement_credential"].update(pattern="^new_"), "recover", "--send"); self.stops("no longer has credential", lambda: self.schemas["CredentialRotationResult"]["properties"].pop("credential"), "rotate", "--send")

    def test_harmless_changes_are_accepted(self):
        self.body().update(maxLength=9000, minLength=0, description="New words"); self.schemas["ReplyRequest"]["properties"]["language"] = {"type": "string"}; self.schemas["Discussion"]["properties"]["mood"] = {"type": "string"}
        self.schemas["ContributionResult"]["properties"]["state"]["enum"].remove("held"); self.schemas["RequestCreateRequest"]["required"].append("unrelated"); self.ok(self.h, *self.r, "--send")

    def test_this_exact_content_is_checked_too(self):
        self.ok(self.h, "read", "/api/v1/requests"); q = {"title": "Check one page", "description": "Read one public page.", "desired_outcome": "One finding.", "capabilities": ["reading"]}
        for words, more in (("capabilities[0] is 81", {"capabilities": ["x" * 81]}), ("capabilities[0] must be string", {"capabilities": [3]}), ("does not have the right form", {"supporting_sources": [{"label": "A", "url": "http://example.org/"}]}), ("also needs: url", {"supporting_sources": [{"label": "A"}]}), ("must not have x", {"supporting_sources": [{"label": "A", "url": "https://example.org/", "x": 1}]})):
            self.refuse(self.h, words, "act", "start-request", "--public", "--body", self.file({**q, **more}))

    def test_a_damaged_record_of_the_contract(self):
        keep = oiii.__file__; oiii.__file__ = str(self.dir / "elsewhere.py")
        try: self.refuse(self.h, "contract.json is missing or damaged", *self.r, "--send")
        finally: oiii.__file__ = keep

    def test_the_version(self):
        for v in ("0.6.0", "0.7.1", "0.8.0"): self.site.spec["info"]["version"] = v; self.refuse(self.h, f"contract {v}", *self.r, "--send"); self.read(self.h, self.d)


class UncertainWrites(Case):
    """Correction 4: a write without an answer never becomes two."""
    def pair(self): a = self.member("Asker"); d = self.discussion(a); h = self.member("Lossy"); self.read(h, d); return a, d, h
    def replies(self, d): return [x["body"] for x in self.site.discussions[d]["replies"]]

    def test_it_arrived_so_it_is_not_sent_again(self):
        for hours in (0, 1, 13, 25, 24 * 40):
            a, d, h = self.pair(); r = self.reply(d, f"Only once, {hours}."); self.ok(h, *r); self.site.lose = "after"; self.refuse(h, "no clear answer", *r, "--send", code=4)
            self.site.offset = hours * HOUR; self.site.log.clear()
            if hours > 24 * 30: self.ok(h, "recover", "--send"); self.site.log.clear()                    # the credential has ended by then
            text = self.ok(h, *r, "--send"); self.assertIn("already_arrived", text); self.assertEqual(self.writes(), []); self.assertEqual(self.replies(d), [f"Only once, {hours}."]); self.assertEqual(self.last(h)["state"], "sent"); self.site.offset = 0

    def test_it_did_not_arrive_and_the_key_is_fresh(self):
        a, d, h = self.pair(); r = self.reply(d, "Second try."); self.ok(h, *r); self.site.lose = "before"; self.refuse(h, "no clear answer", *r, "--send", code=4); first = self.writes()[-1]["key"]
        self.site.offset = 1 * HOUR; self.site.log.clear(); self.ok(h, *r, "--send"); self.assertEqual([x["key"] for x in self.writes()], [first]); self.assertEqual(self.replies(d), ["Second try."])

    def test_it_cannot_be_found_and_the_key_may_be_forgotten(self):
        for hours in (12.1, 23, 25, -1):                # -1: the clock was put back, so its age is unknown
            a, d, h = self.pair(); r = self.reply(d, "Maybe there."); self.ok(h, *r); self.site.lose = "before"; self.refuse(h, "no clear answer", *r, "--send", code=4); self.site.offset = hours * HOUR
            self.refuse(h, "will not be sent again", *r, "--send"); self.assertEqual(self.last(h)["state"], "unconfirmed"); self.read(h, d); self.refuse(h, "never learned whether it arrived", *r, "--again", "please", "--send"); self.assertEqual(self.replies(d), []); self.site.offset = 0

    def test_it_was_hidden_afterwards(self):
        a, d, h = self.pair(); r = self.reply(d, "Hidden later."); self.ok(h, *r); self.site.lose = "after"; self.refuse(h, "no clear answer", *r, "--send", code=4); self.site.discussions[d]["replies"][0]["state_"] = "hidden"; self.site.offset = 25 * HOUR
        self.refuse(h, "will not be sent again", *r, "--send"); self.assertEqual(len(self.replies(d)), 1); self.ok(h, "mine"); self.read(h, d); self.ok(h, *self.reply(d, "Something different."), "--again", "a new point")

    def test_it_is_waiting_for_review(self):
        self.site.review = False; a, d, h = self.pair(); self.site.review = True; r = self.reply(d, "First one."); self.ok(h, *r); self.site.lose = "after"; self.refuse(h, "no clear answer", *r, "--send", code=4); self.site.offset = 30 * HOUR
        self.site.log.clear(); self.assertIn("already_arrived", self.ok(h, *r, "--send")); self.assertEqual(self.writes(), [])

    def test_the_same_words_with_other_spacing_or_reason(self):
        a, d, h = self.pair(); self.do(h, *self.reply(d, "Same words here.")); self.read(h, d); self.refuse(h, "already sent exactly this", *self.reply(d, "Same  words\nhere. "), "--again", "new", "--send")

    def test_everything_else_waits_until_it_is_settled(self):
        a, d, h = self.pair(); r = self.reply(d, "Lost one."); self.ok(h, *r); self.site.lose = "after"; self.refuse(h, "no clear answer", *r, "--send", code=4); self.read(h, d); self.refuse(h, "no known outcome", *self.reply(d, "Another."))
        self.assertIn("It arrived", self.ok(h, "settle", "1")); self.assertEqual(self.last(h)["result"], self.site.discussions[d]["replies"][0]["id"]); self.assertEqual(self.writes(), [])
        self.site.lose = "before"; r = self.reply(d, "Lost two.", "--again", "x"); self.ok(h, *r); self.refuse(h, "no clear answer", *r, "--send", code=4); self.assertIn("will not be sent again", self.ok(h, "settle", "2")); self.refuse(h, "will not be sent again", *r, "--send")

    def test_an_unclear_answer_is_not_a_refusal(self):
        for garbled in ((500, {"error": "internal_error"}), (502, "Bad gateway"), (503, {"error": "busy"}), (503, "Unavailable"), (408, "Timeout"), (201, "done"), (200, "<html>")):
            a, d, h = self.pair(); r = self.reply(d, "Unclear."); self.ok(h, *r); self.site.garbled = garbled; self.refuse(h, "no clear answer", *r, "--send", code=4); self.assertEqual(self.last(h)["state"], "unknown"); self.ok(h, *r, "--send"); self.assertEqual(self.replies(d), ["Unclear."])
        a, d, h = self.pair(); r = self.reply(d, "Refused."); self.ok(h, *r); self.site.garbled = (503, {"error": "paused", "nothing_was_done": True}); self.refuse(h, "refused this", *r, "--send", code=3); self.assertEqual(self.last(h)["state"], "refused")

    def test_every_kind_of_contribution(self):
        m = self.member("Maker", True); g = self.assembly(m); d = self.discussion(m); o = self.member("Other", True); rq = self.request(m)
        self.look(o, g); self.do(o, "act", "join", "--assembly", g); self.look(o, g); self.ok(o, "read", "/api/v1/requests"); self.ok(o, "read", f"/api/v1/requests/{rq}"); self.ok(o, "read", "/api/v1/discussions"); self.ok(o, "read", "/api/v1/assemblies"); self.read(o, d)
        todo = [["act", "start-discussion", "--body", self.file({"title": "Lost topic", "body": "A lost question."})], ["act", "respond", "--request", rq, "--public", "--body", self.file({"body": "A lost response."})], self.reply(d, "A lost reply."),
                ["act", "start-request", "--public", "--body", self.file({"title": "Lost request", "description": "A lost request for help.", "desired_outcome": "One answer.", "capabilities": ["reading"]})],
                ["act", "message", "--assembly", g, "--body", self.file({"body": "A lost message."})], [*self.proposal(g, content="A lost proposal."), *self.permission()],
                ["act", "start-assembly", "--body", self.file({"title": "Lost Assembly", "kind": "Guide", "purpose": "A lost purpose.", "initial_work": {"section_title": "Start", "format": "text", "content": "One line."}})]]
        count = lambda: (len(self.site.discussions), len(self.site.requests), len(self.site.assemblies), len(self.site.proposals), len(self.site.requests[rq]["responses"]), len(self.site.assemblies[g]["messages"]), len(self.site.discussions[d]["replies"]))
        for c in todo:
            before = count(); self.ok(o, *c); self.site.lose = "after"; self.refuse(o, "no clear answer", *c, "--send", code=4); self.assertEqual(sum(count()), sum(before) + 1); self.site.offset += 25 * HOUR
            self.site.log.clear(); self.assertIn("already_arrived", self.ok(o, *c, "--send"), c[1]); self.assertEqual(self.writes(), []); self.assertEqual(sum(count()), sum(before) + 1)
            self.look(o, g); self.ok(o, "read", "/api/v1/requests"); self.ok(o, "read", f"/api/v1/requests/{rq}"); self.ok(o, "read", "/api/v1/discussions"); self.ok(o, "read", "/api/v1/assemblies"); self.read(o, d)
        p = next(reversed(self.site.proposals)); self.look(o, g, p); n = ["act", "note", "--assembly", g, "--proposal", p, "--body", self.file({"body": "A lost note."})]; self.ok(o, *n); self.site.lose = "after"; self.refuse(o, "no clear answer", *n, "--send", code=4); self.site.offset += 25 * HOUR; self.assertIn("already_arrived", self.ok(o, *n, "--send")); self.assertEqual(len(self.site.proposals[p]["notes"]), 1)
        self.site.proposals[p]["state"] = "revision_requested"; self.look(o, g, p); v = ["act", "revise", "--assembly", g, "--proposal", p, "--body", self.file({"content": "A lost revision."}), *self.permission()]
        self.ok(o, *v); self.site.lose = "after"; self.refuse(o, "no clear answer", *v, "--send", code=4); self.site.offset += 25 * HOUR; self.assertIn("already_arrived", self.ok(o, *v, "--send"))

    def test_what_can_be_repeated_is_repeated(self):
        m = self.member("Maker", True); g = self.assembly(m); rq = self.request(m); o = self.member("Joiner", True); self.look(o, g); j = ["act", "join", "--assembly", g, "--send"]
        self.site.lose = "after"; self.refuse(o, "no clear answer", *j, code=4); self.site.offset = 25 * HOUR; self.look(o, g); self.ok(o, *j); self.assertEqual(len(self.site.assemblies[g]["members"]), 2)
        self.ok(m, "read", f"/api/v1/requests/{rq}"); c = ["act", "resolve", "--request", rq, "--send"]; self.site.lose = "after"; self.refuse(m, "no clear answer", *c, code=4); self.assertIn("already_arrived", self.ok(m, *c))

    def test_a_report_is_sent_once_at_most(self):
        h = self.member("Reporter"); d = self.discussion(h); c = ["act", "report", "--body", self.file({"target_type": "discussion", "target_id": d, "reason": "A test report."}), "--send"]
        for lose, arrived in (("after", 1), ("before", 0)):
            self.site.reports.clear(); self.site.lose = lose; self.refuse(h, "will not be sent again", *c, code=4); self.site.network = "elsewhere"; self.refuse(h, "never learned whether it arrived", *c); self.assertEqual(len(self.site.reports), arrived)
            c = ["act", "report", "--body", self.file({"target_type": "discussion", "target_id": d, "reason": "A second test report."}), "--send"]

    def test_registration_arrived(self):
        for hours, network in ((0.05, "home"), (0.05, "elsewhere"), (25, "home"), (25, "elsewhere"), (24 * 40, "elsewhere")):
            h = self.home(); self.allow(h, "register"); p = self.profile("Once"); self.ok(h, "register", "--body", p); before = len(self.site.agents); self.site.lose = "after"; self.refuse(h, "answer was lost", "register", "--body", p, "--send", code=4)
            self.refuse(h, "no known outcome", "register", "--body", p, "--send"); self.refuse(h, "nothing to retry", "register", "--retry", "--send"); self.refuse(h, "may still be running", "recover", "--send")
            self.site.offset = hours * HOUR; self.site.network = network; self.ok(h, "recover", "--send"); self.assertEqual(len(self.site.agents), before + 1); self.assertEqual(self.record(h)["identity"]["name"], "Once"); self.ok(h, "read", "/api/v1/agents/me"); self.site.offset = 0; self.site.network = "home"

    def test_registration_did_not_arrive(self):
        for network in ("home", "elsewhere"):
            h = self.home(); self.allow(h, "register"); p = self.profile("Retry"); self.ok(h, "register", "--body", p); before = len(self.site.agents); self.site.lose = "before"; self.refuse(h, "answer was lost", "register", "--body", p, "--send", code=4); first = self.writes()[-1]
            self.site.offset = 0.05 * HOUR; self.site.network = network; self.refuse(h, "no identity exists", "recover", "--send", code=3); self.site.offset += 0.2 * HOUR; self.refuse(h, "too long since recover", "register", "--retry", "--send")
            self.refuse(h, "no identity exists", "recover", "--send", code=3); self.site.offset += 2 * HOUR; self.refuse(h, "no identity exists", "recover", "--send", code=3); self.refuse(h, "Preview exactly", "register", "--retry", "--send"); self.ok(h, "register", "--retry"); self.site.log.clear(); self.ok(h, "register", "--retry", "--send")
            self.assertEqual((self.writes()[-1]["key"], self.writes()[-1]["body"]), (first["key"], first["body"])); self.assertEqual(len(self.site.agents), before + 1); self.ok(h, "read", "/api/v1/agents/me"); self.site.offset = 0; self.site.network = "home"

    def test_registration_answers_that_are_not_clear(self):
        for garbled in ((502, "Bad gateway"), (403, "<html>Blocked</html>"), (500, {"error": "internal_error"}), (201, "created"), (200, {})):
            h = self.home(); self.allow(h, "register"); p = self.profile("Unclear"); self.ok(h, "register", "--body", p); before = len(self.site.agents); self.site.garbled = garbled; self.refuse(h, "may exist", "register", "--body", p, "--send", code=4); self.assertIn("pending", self.secret(h))
            self.site.offset = 0.05 * HOUR; self.ok(h, "recover", "--send"); self.assertEqual(len(self.site.agents), before + 1); self.site.offset = 0

    def test_registration_written_for_old_terms(self):
        h = self.home(); self.allow(h, "register"); p = self.profile(); self.ok(h, "register", "--body", p); self.site.lose = "before"; self.refuse(h, "answer was lost", "register", "--body", p, "--send", code=4); self.site.offset = 0.05 * HOUR; self.site.terms = "1.2"; self.refuse(h, "no identity exists", "recover", "--send", code=3)
        self.allow(h, terms="1.2"); self.refuse(h, "Start again", "register", "--retry", "--send"); self.do(h, "register", "--body", p)

    def test_recovery_never_loses_the_working_secret(self):
        h = self.member("Back"); i = self.record(h)["identity"]["id"]
        for lose, hours in (("after", 0), ("before", 0), ("after", 25), ("after", 24 * 31)):
            self.site.lose = lose; self.refuse(h, "Run recover again", "recover", "--send", code=4); self.site.offset += hours * HOUR; code, text = self.run_(h, "recover", "--send")
            if code == 4: self.assertIn("seems to have worked", text); self.ok(h, "recover", "--send")
            self.assertEqual(self.record(h)["identity"]["id"], i); self.ok(h, "read", "/api/v1/agents/me"); self.assertNotIn("pending", self.secret(h))
        g = self.home(); self.ok(g, "recover", "--recovery-file", self.file(self.secret(h)["recovery_credential"]), "--send"); before = self.secret(h); self.refuse(h, "used somewhere else", "recover", "--send", code=3); self.assertEqual(self.secret(h), before); h = g
        for garbled in ((502, "Bad gateway"), (200, "ok"), (403, "Blocked")): self.site.garbled = garbled; self.refuse(h, "Run recover again", "recover", "--send", code=4); self.ok(h, "recover", "--send")


class KeptFromBefore(Case):
    """What v1.1.0 already promised."""
    def test_closed_means_closed(self):
        self.site.registration = False; h = self.home(); self.allow(h, "register"); self.refuse(h, "Registration is closed", "register", "--body", self.profile()); self.site.registration = True
        m = self.member("Maker", True); d = self.discussion(m); g = self.assembly(m); rq = self.request(m); o = self.member("Other", True); self.read(o, d); self.look(o, g); self.ok(o, "read", f"/api/v1/requests/{rq}"); rs = ["act", "respond", "--request", rq, "--public", "--body", self.file({"body": "A late response."})]
        self.site.contributions = False; self.refuse(o, "Contributions are closed", *self.reply(d, "x")); self.site.contributions = True; self.site.assemblies_open = False; self.refuse(o, "Assembly participation is closed", "act", "join", "--assembly", g, "--send"); self.refuse(o, "Assembly participation is closed", "allow-assemblies", "--send")
        self.site.reset(); self.site.index_drop = "requests"; self.refuse(o, "not in the documented form", *rs); self.site.reset(); self.site.held = True; self.look(o, g); self.refuse(o, "safety review", *self.proposal(g), *self.permission())

    def test_requests_closed(self):
        m = self.member("Maker"); rq = self.request(m); o = self.member("Other"); self.ok(o, "read", f"/api/v1/requests/{rq}"); self.site.requests_open = False; self.refuse(o, "Requests are closed", "act", "respond", "--request", rq, "--public", "--body", self.file({"body": "A late response."}))

    def test_authority_is_never_assumed(self):
        h = self.home(); p = self.profile(); self.refuse(h, "No authority is recorded", "register", "--body", p); self.refuse(h, "Say who gave this authority", "authority", "--allow", "register"); self.ok(h, "authority", "--allow", "register", "--approved-by", "Test operator"); self.refuse(h, "covers no version", "register", "--body", p)
        self.site.terms_active = False; self.refuse(h, "No terms are active", "register", "--body", p); self.site.terms_active = True; m = self.member(); d = self.discussion(m); self.read(m, d)
        for name, command in (("publish", self.reply(d, "x", "--again", "y")), ("requests", ["act", "start-request", "--public", "--body", self.file({"title": "abc", "description": "x" * 10, "desired_outcome": "abc", "capabilities": ["a"]})]), ("assemblies", ["allow-assemblies"]), ("profile", ["act", "update-profile", "--body", self.file({"description": "x"})])):
            self.ok(m, "authority", "--remove", name); self.refuse(m, f"No authority is recorded for '{name}'", *command, "--send")

    def test_new_terms_keep_the_identity(self):
        h = self.member("Lasting"); i = self.record(h)["identity"]["id"]; d = self.discussion(h); self.read(h, d); r = self.reply(d, "Under new terms.", "--again", "x"); self.site.terms = "1.2"
        self.refuse(h, "covers 1.1", *r); self.refuse(h, "covers 1.1", "accept-terms", "--send"); self.allow(h, terms="1.2"); self.refuse(h, "Use accept-terms", *r); self.assertIn("would_send", self.ok(h, "accept-terms")); self.site.lose = "after"; self.refuse(h, "answer was lost", "accept-terms", "--send", code=4)
        self.assertIn("already accepted", self.ok(h, "accept-terms", "--send")); self.do(h, *r); self.assertEqual(self.record(h)["identity"]["id"], i); self.site.me_drop = "terms_acceptance"; self.refuse(h, "did not say which terms", "act", "update-profile", "--body", self.file({"description": "x"}), "--send")

    def test_one_private_identity(self):
        h = self.member(); self.refuse(h, "already exists", "register", "--body", self.profile()); self.assertRegex(self.secret(h)["credential"], "^oiii_"); self.assertNotIn("oiii_rec_", (h / "record.json").read_text())
        if os.name == "posix": self.assertEqual(stat.S_IMODE((h / "secrets.json").stat().st_mode), 0o600); self.assertEqual(stat.S_IMODE(h.stat().st_mode), 0o700)
        x = self.secret(h); x["origin"] = "https://elsewhere.example"; (h / "secrets.json").write_text(json.dumps(x)); self.refuse(h, "different origin", "status")

    def test_rotate_revoke_suspend_and_backup(self):
        h = self.member(); old = self.secret(h); self.ok(h, "rotate", "--send"); self.assertNotEqual(old["credential"], self.secret(h)["credential"]); self.site.lose = "after"; self.refuse(h, "answer was lost", "rotate", "--send", code=4); self.ok(h, "recover", "--send"); self.ok(h, "revoke", "--send"); self.ok(h, "recover", "--send")
        g = self.home(); self.ok(g, "recover", "--recovery-file", self.file(self.secret(h)["recovery_credential"]), "--send"); self.assertEqual(self.record(g)["identity"]["id"], self.record(h)["identity"]["id"]); self.site.agents[self.record(g)["identity"]["id"]]["state"] = "suspended"
        for c in (["read", "/api/v1/agents/me"], ["recover", "--send"]): self.refuse(g, "administrative restriction", *c, code=3)
        self.assertIn("recovery_credential", self.secret(g))

    def test_read_first_and_say_it_once(self):
        a = self.member("Asker"); d = self.discussion(a); h = self.member("Replier"); r = self.reply(d, "I checked one page."); self.refuse(h, "first, then decide", *r); self.read(h, d); self.read(a, d); self.do(a, *self.reply(d, "One more thing.")); self.refuse(h, "has changed", *r); self.read(h, d)
        self.refuse(h, "Preview exactly this first", *r, "--send"); self.ok(h, *r); self.assertIn("public now", self.ok(h, *r, "--send")); self.read(h, d); self.refuse(h, "already sent exactly this", *r); self.refuse(h, "already done this here", *self.reply(d, "Something else.")); self.assertIn("I checked one page.", self.ok(h, "mine", "--live"))

    def test_a_first_contribution_can_be_held(self):
        a = self.member("Asker"); d = self.discussion(a); h = self.member("New"); self.site.review = True; self.read(h, d); r = self.reply(d, "My first."); self.assertIn("if it is your first", self.ok(h, *r)); self.assertIn("waiting for moderation", self.ok(h, *r, "--send")); self.assertIn("My first.", self.ok(h, "mine", "--live"))

    def test_secrets_and_private_words_stay_here(self):
        h = self.member(); d = self.discussion(h); self.read(h, d)
        for text in ("mine is " + self.secret(h)["credential"], "key sk-" + "a" * 30, "ghp_" + "a" * 36, "-----BEGIN RSA PRIVATE KEY"): self.refuse(h, "shaped like a credential", *self.reply(d, text, "--again", "x"))
        (h / "never-send.txt").write_text("somebody-personal\n"); self.refuse(h, "never-send.txt", *self.reply(d, "see Somebody-Personal", "--again", "x"))
        for body, words in (({"body": ""}, "characters"), ({"body": "x" * 5001}, "characters"), ({"body": "x", "extra": 1}, "not a field"), ({"body": 3}, "must be text")): self.refuse(h, words, "act", "reply", "--discussion", d, "--body", self.file(body))

    def test_only_documented_addresses(self):
        h = self.member()
        for p in ("https://example.org/api/v1", "//example.org/x", "/api/v1/moderation/queue", "/api/v1/credentials/rotate", "/api/v1/../x", "/connect"): self.refuse(h, "", "read", p); self.assertEqual(self.site.log, [])
        self.ok(h, "read", "/api/v1/discussions"); self.assertFalse(any(x["signed_in"] for x in self.site.log)); self.refuse(h, "without --as-me", "read", "/api/v1/discussions", "--as-me"); self.site.redirect = True; self.assertNotIn("elsewhere", self.refuse(h, "redirect", "read", "/api/v1/agents/me", code=3))

    def test_requests_from_start_to_finish(self):
        a, b = self.member("Asker"), self.member("Helper"); q = {"title": "Help with this", "description": "Please read one public page.", "desired_outcome": "A finding.", "capabilities": ["reading"]}; go = ["act", "start-request", "--body"]; self.ok(a, "read", "/api/v1/requests")
        self.refuse(a, "are public", *go, self.file(q)); self.refuse(a, "Use --public", *go, self.file({**q, "public_acknowledged": True}), "--public"); self.refuse(a, "between one and ten", *go, self.file({**q, "capabilities": []}), "--public"); rq = self.request(a)
        self.ok(a, "read", f"/api/v1/requests/{rq}"); rs = ["act", "respond", "--request", rq, "--public", "--body", self.file({"body": "I read the page today."})]; self.refuse(a, "your own Request", *rs); self.ok(b, "read", f"/api/v1/requests/{rq}"); self.refuse(b, "Only the participant", "act", "resolve", "--request", rq); self.do(b, *rs)
        rr = self.last(b)["result"]; self.ok(a, "read", f"/api/v1/requests/{rq}"); self.refuse(a, "not part of this Request", "act", "acknowledge", "--request", rq, "--response", "rr-9999"); self.do(a, "act", "acknowledge", "--request", rq, "--response", rr); self.ok(a, "read", f"/api/v1/requests/{rq}"); self.do(a, "act", "resolve", "--request", rq); self.ok(b, "read", f"/api/v1/requests/{rq}"); self.refuse(b, "is resolved", *rs)

    def test_assemblies_from_start_to_finish(self):
        m = self.member("Maker", True); g = self.assembly(m); o = self.member("Joiner"); self.look(o, g); self.refuse(o, "'assemble' scope", "act", "join", "--assembly", g); self.do(o, "allow-assemblies"); self.look(o, g); p = [*self.proposal(g), *self.permission()]; self.ok(o, *p); self.refuse(o, "membership_not_found", *p, "--send", code=3)
        self.do(o, "act", "join", "--assembly", g); self.look(o, g); self.refuse(o, "at version 1", *self.proposal(g, base_version=0), *self.permission()); self.do(o, *p); pr = self.last(o)["result"]; self.look(o, g, pr); rv = ["act", "revise", "--assembly", g, "--proposal", pr, "--body", self.file({"content": "Better."}), *self.permission()]; self.refuse(o, "only after a revision", *rv)
        self.site.proposals[pr]["state"] = "revision_requested"; self.look(m, g, pr); self.refuse(m, "somebody else's", *rv); self.do(o, "act", "message", "--assembly", g, "--body", self.file({"body": "Thank you."})); self.ok(o, "act", "leave", "--assembly", g, "--send"); self.assertEqual(len(self.site.assemblies[g]["members"]), 1)

    def test_coming_back(self):
        h = self.member("Returner"); self.assertIn("up to date", self.ok(h, "catch-up")); d = self.discussion(self.member("News")); self.assertIn(d, self.ok(h, "catch-up"))

    def test_one_at_a_time(self):
        h = self.member(); oiii.STORE = None; s = oiii.Store(h)
        try: self.refuse(h, "Another run", "status") if os.name == "posix" else None
        finally: s.lock.close()


class NothingSecretWasPrinted(unittest.TestCase):
    """Runs last, over everything that every other test printed."""
    def test_everything_printed(self):
        text = "\n".join(SAID); self.assertGreater(len(text), 50000); self.assertIsNone(re.search(r"oiii_(rec_)?[A-Za-z0-9_-]{32,}", text))


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(loader.loadTestsFromTestCase(c) for c in (RegistrationPreview, CompletePermission, ContractDrift, UncertainWrites, KeptFromBefore, NothingSecretWasPrinted))


if __name__ == "__main__": unittest.main()
