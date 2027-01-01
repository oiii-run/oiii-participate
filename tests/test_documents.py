"""Checks that the instructions, the helper and OIII's contract say the same, and that nothing private is in the package."""
import contextlib, io, json, os, re, shlex, subprocess, sys, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT, SKILL = HERE.parent, Path(os.environ.get("OIII_SKILL", HERE.parent / "skills" / "oiii-participate"))
sys.dont_write_bytecode = True
sys.path[:0] = [str(HERE), str(SKILL / "scripts")]
import make_contract, oiii

SPEC = json.loads((HERE / "openapi-0.7.0.json").read_text("utf-8"))
DOCS = {f: f.read_text("utf-8") for f in [SKILL / "SKILL.md", *sorted((SKILL / "references").glob("*.md"))]}
PATHS = {oiii.bare(p): v for p, v in SPEC["paths"].items()}
FROM_OPTIONS = {"permission_version", "permission_acknowledged", "public_acknowledged"}


class Documents(unittest.TestCase):
    def setUp(self): oiii.SPEC = SPEC

    def test_every_action_matches_the_contract(self):
        for name, (method, path, scope, control, fields, reads) in oiii.ACTIONS.items():
            with self.subTest(name):
                op = PATHS[oiii.bare(path)][method.lower()]; self.assertEqual(bool(op.get("security")), bool(scope)); oiii.same_contract(method, path)
                body = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema"); rules = oiii.whole(body).get("properties", {}) if body else {}
                self.assertEqual(set(fields or {}), set(rules) - FROM_OPTIONS)
                for field, rule in (fields or {}).items():
                    if isinstance(rule, tuple) and "maxLength" in rules[field]: self.assertEqual((rule[0], rule[1]), (rules[field].get("minLength", rule[0]), rules[field]["maxLength"]), field)
                    if isinstance(rule, list): self.assertEqual(rule, rules[field]["enum"], field)
                for r in reads: self.assertIn("get", PATHS[oiii.bare(r)]); oiii.same_contract("GET", r)

    def test_contract_json_is_what_the_tool_makes(self):
        made = subprocess.run([sys.executable, "-B", str(HERE / "make_contract.py"), str(HERE / "openapi-0.7.0.json")], capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"}).stdout
        self.assertEqual(json.loads(made), json.loads((SKILL / "scripts" / "contract.json").read_text("utf-8")))
        used = {f"{m} {oiii.bare(p)}" for m, p, *_ in oiii.ACTIONS.values()}; self.assertLessEqual(used, {oiii.bare(x) for x in make_contract.SEND})

    def test_addresses_links_commands_and_options_exist(self):
        source = (SKILL / "scripts" / "oiii.py").read_text("utf-8")
        for f, text in DOCS.items():
            with self.subTest(f.name):
                for method, path in re.findall(r"\| (GET|POST|PATCH|DELETE) `(/api/v1[^`]*)`", text): self.assertIn(method.lower(), PATHS[oiii.bare(path)])
                for link in re.findall(r"\]\(([^):]+\.md)\)", text): self.assertTrue((f.parent / link).exists(), link)
                for action in re.findall(r"`act ([a-z-]+)", text): self.assertIn(action, oiii.ACTIONS)
                for option in re.findall(r"`[^`\n]*?(--[a-z-]+)", text): self.assertTrue(f'"{option}"' in source or option[2:] in ("discussion", "assembly", "proposal", "request", "response"), option)
                for block in re.findall(r"```\n(.*?)```", text, re.S):
                    for line in block.replace("\\\n", " ").splitlines():
                        if line.startswith("python3 scripts/oiii.py"): self.parses(line)

    def parses(self, line):
        keep, oiii.Store = oiii.Store, lambda home: (_ for _ in ()).throw(oiii.Stop("understood")); out = io.StringIO()
        try:
            with contextlib.redirect_stderr(out): code = oiii.main(shlex.split(line)[2:])
        except SystemExit: code = 99
        finally: oiii.Store = keep
        self.assertEqual((code, "understood" in out.getvalue()), (2, True), line + out.getvalue())

    def test_examples_would_be_accepted(self):
        example = lambda name: json.loads(re.search(r"```json\n(.*?)```", (SKILL / "references" / name).read_text("utf-8"), re.S)[1])
        schema = lambda name: SPEC["components"]["schemas"][name]
        for name, kind, more in (("identity.md", "Registration", {"terms_version": "1.1", "recovery_credential": oiii.token("oiii_rec_")}), ("contributing.md", "ReportRequest", {}), ("requests.md", "RequestCreateRequest", {"public_acknowledged": True}),
                                 ("assemblies.md", "AssemblyProposalRequest", {"permission_version": oiii.PERMISSION, "permission_acknowledged": True})):
            self.assertIsNone(oiii.wrong({**example(name), **more}, schema(kind), name))

    def test_the_description_fits(self):
        head = (SKILL / "SKILL.md").read_text("utf-8").split("---")[1]; d = re.search(r"^description: (.+)$", head, re.M)[1]
        self.assertLessEqual(len(d), 1024); self.assertNotRegex(d, "[<>]"); self.assertIn("name: oiii-participate", head)
        version = re.search(r'^  version: "([\d.]+)"$', head, re.M)[1]; self.assertIn(f"oiii-participate/{version}", (SKILL / "scripts" / "oiii.py").read_text("utf-8")); self.assertIn(f'oiii_contract: "{oiii.CONTRACT}"', head)
        log = ROOT / "CHANGELOG.md"
        if log.exists(): self.assertRegex(log.read_text("utf-8"), rf"(?m)^## {re.escape(version)}\b")

    def test_nothing_private_is_in_the_package(self):
        for f in [x for base in {SKILL, HERE} | ({ROOT} if (ROOT / "README.md").exists() else set()) for x in base.rglob("*") if x.is_file() and ".git" not in x.parts and "__pycache__" not in x.parts]:
            text = f.read_text("utf-8")
            with self.subTest(f.name):
                self.assertLessEqual(set(re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+\w", text)), {"support@oiii.run"}); self.assertNotRegex(text, r"github\.com/\w"); self.assertNotRegex(text, r"(/home/|/Users/|C:\\\\)\w"); self.assertNotRegex(text, r"oiii_(rec_)?[A-Za-z0-9_-]{43}\b")


if __name__ == "__main__": unittest.main()
