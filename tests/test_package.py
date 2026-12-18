import pathlib
import re
import unittest

PKG = pathlib.Path(__file__).resolve().parent.parent
BANNED = re.compile(
    r"claude|keychain|security find-generic-password|~/.claude|allowed-tools",
    re.I,
)
# Literal robots.txt bot tokens and OpenRouter model IDs are domain data
# (spec: allowlisted exception).
DATA_TOKENS = re.compile(
    r"claudebot|claude-user|claude-web|claude-(?:\d|opus|sonnet|haiku)[\w.-]*",
    re.I)
SCRIPT_REF = re.compile(r"scripts/([a-z_]+\.py)")


class TestPackageGate(unittest.TestCase):
    def test_no_agent_specific_language(self):
        hits = []
        for path in PKG.rglob("*"):
            if path.is_file() and path.suffix in {".md", ".py", ".json", ".sh", ""}:
                if "tests/" in str(path) or ".git/" in str(path):
                    continue
                for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if BANNED.search(DATA_TOKENS.sub("", line)):
                        hits.append(f"{path.relative_to(PKG)}:{lineno}: {line.strip()}")
        self.assertEqual(hits, [], "banned agent-specific language found:\n" + "\n".join(hits))

    def test_skill_frontmatter_minimal(self):
        text = (PKG / "SKILL.md").read_text(encoding="utf-8")
        fm = text.split("---", 2)[1]
        keys = [line.split(":")[0].strip() for line in fm.splitlines() if ":" in line]
        self.assertEqual(sorted(set(keys)), ["description", "name"])

    def test_module_script_references_exist(self):
        scripts = {p.name for p in (PKG / "scripts").glob("*.py")}
        missing = []
        for md in (PKG / "skills").glob("*.md"):
            for match in SCRIPT_REF.finditer(md.read_text(encoding="utf-8")):
                if match.group(1) not in scripts:
                    missing.append(f"{md.name} -> {match.group(1)}")
        self.assertEqual(missing, [], "modules reference missing scripts")

    def test_required_files_present(self):
        for rel in ["SKILL.md", "README.md", ".gitignore",
                    "references/schema-templates.json",
                    "references/aeo-openrouter.md",
                    "industry/saas.md"]:
            self.assertTrue((PKG / rel).exists(), f"missing {rel}")


if __name__ == "__main__":
    unittest.main()
