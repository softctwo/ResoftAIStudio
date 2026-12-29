"""桌面安装包工作流只在手工触发或版本标签时运行。

作者：张彦龙
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DesktopPackageWorkflow(unittest.TestCase):
    def test_workflow_is_manual_or_tagged_and_not_on_every_pull_request(self):
        text = (ROOT / ".github/workflows/desktop-packages.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch", text)
        self.assertIn("tags:", text)
        self.assertIn('"v*"', text)
        self.assertIn("pull_request:", text)
        self.assertIn("paths:", text)
        linux = (ROOT / ".github/workflows/check-linux.yml").read_text(encoding="utf-8")
        self.assertNotIn("desktop:pack", linux)
        self.assertIn("windows-latest", text)
        self.assertIn("macos-latest", text)
        self.assertIn("npm run desktop:pack:win:lite", text)
        self.assertIn("npm run desktop:pack", text)
        self.assertIn("scripts/check-desktop-package.cjs", text)
        self.assertIn("actions/upload-artifact@", text)

    def test_manual_record_keeps_signing_and_keychain_pending(self):
        text = (ROOT / "docs/desktop-package-verify.md").read_text(encoding="utf-8")
        self.assertIn("待人工", text)
        self.assertIn("密钥链读写", text)
        self.assertIn("公证", text)
        self.assertNotIn("已完成公证", text)
        smoke = (ROOT / "scripts/check-desktop-package.cjs").read_text(encoding="utf-8")
        self.assertIn("/api/health", smoke)
        self.assertIn("内置调度 · 13 个智能体", smoke)
        self.assertIn("当前对话模型：未就绪。", smoke)
        self.assertIn("RESOFT_MODEL_HUB", smoke)
        self.assertIn("imported-server-app", smoke)
        self.assertIn("sample", smoke)


if __name__ == "__main__":
    unittest.main()
