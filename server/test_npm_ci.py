"""安装入口约定。文档和持续集成只使用 npm ci，并记录 npm install 可能改写锁文件。

作者：张彦龙
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = (
    ROOT / ".github/workflows/check-linux.yml",
    ROOT / ".github/workflows/check-windows.yml",
    ROOT / ".github/workflows/desktop-packages.yml",
)
INSTALL_DOCS = (
    ROOT / "README.md",
    ROOT / "docs/engineering.md",
    ROOT / "docs/windows.md",
    ROOT / "docs/team.md",
    ROOT / "desktop/README.md",
)
LOCKFILE_NOTES = (
    ROOT / "README.md",
    ROOT / "docs/engineering.md",
)
FENCE = re.compile(r"```(?:sh|bash|shell)\n(.*?)```", re.S)
NPM_INSTALL = re.compile(r"(?<![\w-])npm install\b")
NPM_CI = re.compile(r"(?<![\w-])npm ci\b")


class NpmCiInstall(unittest.TestCase):
    def test_workflows_install_with_npm_ci(self):
        for path in WORKFLOWS:
            text = path.read_text(encoding="utf-8")
            self.assertRegex(text, NPM_CI, path.name)
            self.assertIsNone(NPM_INSTALL.search(text), path.name)

    def test_install_docs_use_npm_ci_in_commands(self):
        for path in INSTALL_DOCS:
            text = path.read_text(encoding="utf-8")
            self.assertRegex(text, NPM_CI, path.name)
            for block in FENCE.findall(text):
                self.assertIsNone(NPM_INSTALL.search(block), path.name)

    def test_readme_and_engineering_record_lockfile_rewrite(self):
        for path in LOCKFILE_NOTES:
            text = path.read_text(encoding="utf-8")
            self.assertIn("npm ci", text, path.name)
            self.assertIn("npm install", text, path.name)
            self.assertIn("package-lock.json", text, path.name)
            self.assertRegex(text, r"npm install.{0,40}改写")


if __name__ == "__main__":
    unittest.main()
