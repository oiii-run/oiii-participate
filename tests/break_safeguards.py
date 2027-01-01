#!/usr/bin/env python3
"""Break one safeguard at a time in a copy of the helper, and check that the tests notice.

    python3 -B tests/break_safeguards.py            all of them, several at once. This takes a few minutes
    python3 -B tests/break_safeguards.py preview    only those with "preview" in their name

An unbroken copy is tried first and last, and has to pass. It changes nothing in this folder. A line starting with MISSED means that no test protects that safeguard.
"""
import concurrent.futures, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent / "skills" / "oiii-participate"
OFF = "if False: raise"
BREAKS = {
    # correction 1
    "registration preview": ("if not previewed(seen): raise Stop(\"Preview exactly this profile", "if False: raise Stop(\"Preview exactly this profile"),
    "registration preview is of this content": ('seen = "register:" + digest(body)', 'seen = "register:"'),
    "previews grow old": ("return now().timestamp() - STORE.record[\"previews\"].get(name, 0) <= READ_LASTS", "return name in STORE.record[\"previews\"]"),
    "registration preview covers the terms": ('seen = "register:" + digest(body)', 'seen = "register:" + digest({k: v for k, v in body.items() if k != "terms_version"})'),
    # correction 2
    "complete permission": ("if flat(given) != official:", "if flat(given) not in official:"),
    "permission is the known one": ("if hashlib.sha256(official.encode()).hexdigest() != WORDING_SHA256:", "if False:"),
    "permission comes from two places": ("if source not in [ORIGIN + path for path in WORDING_AT]: raise", "if not source.startswith(ORIGIN): raise"),
    "permission follows its name": ("if PERMISSION in parts[i - 1]]", "if True]"),
    "only one such passage": ("if len(found) != 1: raise", "if not found: raise"),
    "permission is asked for": ("if a.acknowledge != PERMISSION or not a.permission_wording or not a.permission_source:", "if not a.permission_wording:"),
    # correction 3
    "types of what is sent": ("if new and (not old or old - new): return", "if False: return"),
    "types of what is read": ("elif not new or new - old: return", "elif False: return"),
    "choices of what is sent": ("if sending and after is not None and (before is None or [x for x in before if x not in after]): return", "if False: return"),
    "choices of what is read": ("if not sending and before is not None and (after is None or [x for x in after if x not in before]): return", "if False: return"),
    "lower limits": ("if now_.get(rule, 0) > was.get(rule, 0): return", "if False: return"),
    "upper limits": ('if now_.get(rule, float("inf")) < was.get(rule, float("inf")): return', "if False: return"),
    "patterns and formats": ("if rule in now_ and now_[rule] != was.get(rule): return", "if False: return"),
    "new required fields": ('if extra: return f"{at} now also', 'if False: return f"{at} now also'),
    "fields that may be missing": ("if gone: return", "if False: return"),
    "removed fields": ('if name not in now_.get("properties", {}): return', 'if name not in now_.get("properties", {}): continue\n        if False: return'),
    "rules it does not know": ("if strange and (sending or strange", "if False and (sending or strange"),
    "route described": ('if not live_: problem = "it is no longer described"', 'if not live_: return {}'),
    "signing in": ('elif bool(live_.get("security")) != was["signed_in"]:', "elif False:"),
    "request key": ('if not problem and any(x["name"] == "Idempotency-Key"', 'if False and any(x["name"] == "Idempotency-Key"'),
    "answer codes": ('if code not in live_.get("responses", {}): problem', 'if code not in live_.get("responses", {}): continue\n            elif False: problem'),
    "reads are compared too": ('for address in reads: same_contract("GET", address)', "pass"),
    "identity is compared too": ('if op.get("security"): same_contract("GET", "/api/v1/agents/me")', "pass"),
    "index is compared too": ('    same_contract("GET", "/api/v1")\n', ""),
    "this exact content": ('if problem: raise Stop(f"OIII would not take this', 'if False: raise Stop(f"OIII would not take this'),
    "contract version": ('if not state["contract_supported"]:', "if False:"),
    # correction 4
    "look before repeating": ("if again and settle(again, who): return", "if False: return"),
    "old keys are not reused": ('elif entry["action"] not in REPEATABLE and not 0 <=', "elif False and not 0 <="),
    "clock put back": ('not 0 <= (now() - sent_at(entry)).total_seconds() <= RETRY_FOR: entry["state"] = "unconfirmed"', 'not (now() - sent_at(entry)).total_seconds() <= RETRY_FOR: entry["state"] = "unconfirmed"'),
    "retry window is inside 24 hours": ("RETRY_FOR = 12 * 3600", "RETRY_FOR = 48 * 3600"),
    "unconfirmed counts as sent": ('if x["state"] in ("sent", "unconfirmed")]', 'if x["state"] == "sent"]'),
    "same words": ('and x.get("mark") and x["mark"] == mark(body))', "and False)"),
    "held contributions are looked at": ('looked = [(home["waiting"], True),', "looked = [([], True),"),
    "unclear answers": ('return isinstance(answer, dict) and (answer.get("nothing_was_done") is True or 400 <= status < 500 and bool(answer.get("error")))', "return True"),
    "unclear server errors": ("400 <= status < 500 and bool", "400 <= status < 600 and bool"),
    "success has to be clear": ("if status in (200, 201, 202) and isinstance(answer, dict): pass", "if status in (200, 201, 202): pass"),
    "reports are sent once": ('elif a.action == "report":  ', "elif False:  "),
    "everything waits": ('if any(x["state"] == "unknown" for x in past): raise', OFF),
    "recorded before sending": ("STORE.keep()                                                     # recorded", "pass  # recorded"),
    "unknown registration": ("if pending and not a.retry:", "if False:"),
    "retry needs a check": ('if a.retry and not (pending and pending.get("not_committed")):', "if False:"),
    "the check is recent": ('if a.retry and not 0 <= now().timestamp() - float(pending["not_committed"]) <= CHECK_LASTS:', "if False:"),
    "let it finish": ('if pending.get("kind") == "registration" and 0 <= now()', "if False and 0 <= now()"),
    "secrets saved before sending": ('pending["sent_at"] = now().timestamp(); STORE.keep_secret()', 'pending["sent_at"] = now().timestamp()'),
    "recovery keeps the working secret": ("elif check == 401 and tried:  ", "elif False:  "),
    "recovery used somewhere else": ("elif check == 401 and tried:  ", "elif check == 401:  "),
    "registration for old terms": ('if body["terms_version"] != agreed:', "if False:"),
    # from before
    "registration open": ('if not state["registration"]:', "if False:"), "terms active": ('if not state["terms"]["active"]: raise', OFF),
    "terms version": ('if agreed != state["terms"]["version"]:', "if False:"), "terms still agreed": ('if not state["terms"]["active"] or state["terms"]["version"] != agreed:', "if False:"),
    "terms accepted": ('if who["terms_acceptance"].get("required") is not False:', "if False:"), "recorded authority": ('if name not in STORE.record["grants"]:', "if False:"),
    "contributions open": ('if control and not state["contributions"]:', "if False:"), "Assemblies open": ('if control == "assemblies" and not state["assembly_participation"]:', "if False:"),
    "Requests open": ('if control == "requests" and not state["requests_participation"]:', "if False:"), "read first": ('if not seen or now().timestamp() - seen["at"] > READ_LASTS:', "if not seen: continue\n        if False:"),
    "changed since read": ('if digest(current[address]) != seen["digest"]:', "if False:"), "once in one place": ("and same and not a.again", "and False"),
    "contribution preview": ("if written and not previewed(seen):", "if False:"), "held work": ('if work.get("work_state") != "available":', "if False:"),
    "one identity": ('if s.get("credential") or s.get("recovery_credential") or STORE.record.get("identity"):', "if False:"), "secrets in text": ("if re.search(shape, text): raise", OFF),
    "never-send list": ("if word.lower() in text.lower(): raise", OFF), "redirects": ("def redirect_request(self, *a, **k): return None", "pass"),
    "one origin": ('if self.secret.get("origin", ORIGIN) != ORIGIN:', "if False:"), "credential withheld": ('credential = answer.pop("credential", None)', 'credential = answer.get("credential"); print(credential)'),
    "private files": ("os.O_EXCL, 0o600)", "os.O_EXCL, 0o644)"), "public reads": ("return get(path, me() if mine else None), mine", 'return get(path, STORE.secret.get("credential")), mine'),
    "Request open": ('if asked["status"] != "open":', "if False:"), "own Request": ('if a.action == "respond" and mine:', "if False:"), "somebody else's Request": ('if a.action != "respond" and not mine:', "if False:"),
    "public said each time": ("if not a.public: raise", OFF), "somebody else's proposal": ('if proposal["author"]["id"] != STORE.record["identity"]["id"]: raise', OFF),
}


def attempt(item):
    name, (good, bad) = item; source = (SKILL / "scripts" / "oiii.py").read_text("utf-8")
    if good and source.count(good) != 1: return name, None, f"found {source.count(good)} times"
    with tempfile.TemporaryDirectory() as d:
        copy = Path(d) / "oiii-participate"; shutil.copytree(SKILL, copy); (copy / "scripts" / "oiii.py").write_text(source.replace(good, bad) if good else source, "utf-8")
        r = subprocess.run([sys.executable, "-B", str(HERE / "test_helper.py"), "-f"], env={**os.environ, "OIII_SKILL": str(copy)}, capture_output=True, text=True)
    return name, sorted(set(re.findall(r"^(?:FAIL|ERROR): (\S+)", r.stderr, re.M))), ""


if __name__ == "__main__":
    sound = ("nothing at all", ("", ""))           # an unbroken copy has to pass, or "caught" would mean nothing
    chosen = {k: v for k, v in BREAKS.items() if not sys.argv[1:] or any(w in k for w in sys.argv[1:])}; missed = 0
    with concurrent.futures.ThreadPoolExecutor(min(8, os.cpu_count() or 2)) as pool:
        for name, failed, why in pool.map(attempt, [sound, *chosen.items(), sound]):
            if name == sound[0]:
                if failed != []: sys.exit(f"The tests fail with nothing broken: {', '.join(failed or [why])}. Fix that first.")
                print("passed  with nothing broken", flush=True)
            elif failed: print(f"caught  {name}: {', '.join(failed)}", flush=True)
            else: missed += 1; print(f"MISSED  {name} {why}", flush=True)
    print(f"{len(chosen) - missed} of {len(chosen)} caught"); sys.exit(bool(missed))
