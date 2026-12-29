"""Run offline from the repository root with python3 -m unittest discover -s tests -v."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import importlib.util

PROJECT = Path(__file__).resolve().parents[1]
SCRIPT = PROJECT / "skills/research-sync/scripts/research_sync.py"
INSTALL = PROJECT / "scripts/install_codex.py"
spec = importlib.util.spec_from_file_location("research_sync", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name).resolve()
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_AUTHOR_NAME": "Researcher", "GIT_AUTHOR_EMAIL": "r@example.invalid",
                    "GIT_COMMITTER_NAME": "Researcher", "GIT_COMMITTER_EMAIL": "r@example.invalid",
                    "GIT_TERMINAL_PROMPT": "0", "PYTHONDONTWRITEBYTECODE": "1"}
        for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
            self.env.pop(k, None)
        self.repo = self.root / "origin.git"
        self.a = self.root / "A 电脑"
        self.b = self.root / "B 电脑"
        self.args = ("--repo", str(self.repo), "--branch", "main")
        self.git(self.root, "init", "--bare", "-b", "main", self.repo)
        self.git(self.root, "init", "-b", "main", self.a)
        self.git(self.a, "remote", "add", "origin", self.repo)
        self.proof = "proofs/引理 1 [a].md"

    def run_in(self, wd, *args, fail=False):
        r = subprocess.run([str(arg) for arg in args], cwd=wd, capture_output=True,
                           env=self.env, text=True, timeout=45)
        self.assertEqual(r.returncode, 2 if fail else 0, (args, r.stdout, r.stderr))
        return r.stdout.strip() if not fail else r.stderr.strip()

    def git(self, wd, *args):
        return self.run_in(wd, "git", *args)

    def sync(self, wd, cmd, *args, **opts):
        return self.run_in(wd, sys.executable, SCRIPT, cmd, *args, **opts)

    def seed(self):
        (self.a / "AGENTS.md").write_text("Preserve user rules.\n")
        self.sync(self.a, "init")
        (self.a / "RESEARCH_CONTEXT.md").write_text("# Context\nFixed z only.\n")
        (self.a / "RESEARCH_STATUS.md").write_text("# Progress\nOpen uniform bound.\n")
        (self.a / "proofs").mkdir()
        (self.a / self.proof).write_text("Pointwise lemma.\n")
        self.sync(self.a, "seal", self.proof)
        self.sync(self.a, "commit", "-m", "Record evidence")
        return self.git(self.a, "rev-parse", "HEAD")

    def publish(self, wd, old, *opts):
        tip = self.git(wd, "rev-parse", "HEAD")
        preview = self.sync(wd, "plan", *self.args, *opts)
        self.assertIn(tip, preview)
        self.sync(wd, "push", *self.args, *opts, "--head", tip, "--base", old)
        self.assertEqual(tip, self.git(self.repo, "rev-parse", "main"))
        return tip

    def pair(self):
        old = self.seed()
        self.publish(self.a, "new", "--new-branch")
        self.git(self.root, "clone", self.repo, self.b)
        return old

    def advance(self, wd, text):
        (wd / "RESEARCH_STATUS.md").write_text("# Progress\n" + text + "\n")
        self.sync(wd, "seal")
        self.sync(wd, "commit", "-m", text)
        return self.git(wd, "rev-parse", "HEAD")

    def test_complete_two_way_handoff(self):
        old = self.pair()
        self.sync(self.b, "restore", *self.args)
        self.advance(self.b, "Bound disproved")
        (self.b / "my-notes.md").write_text("personal")
        latest = self.publish(self.b, old)
        self.sync(self.a, "restore", *self.args)
        self.assertEqual(latest, self.git(self.a, "rev-parse", "HEAD"))
        self.assertIn("disproved", (self.a / "RESEARCH_STATUS.md").read_text())
        self.assertFalse((self.a / "my-notes.md").exists())
        self.assertEqual((self.a / self.proof).read_bytes(), (self.b / self.proof).read_bytes())
        self.sync(self.a, "verify")
        self.assertIn("无需上传", self.sync(self.a, "plan", *self.args))

    def test_init_preserves_files_and_refuses_blanks(self):
        (self.a / "AGENTS.md").write_text("Original\n")
        self.sync(self.a, "init")
        contents = (self.a / "AGENTS.md").read_text()
        self.sync(self.a, "init")
        self.assertEqual(contents, (self.a / "AGENTS.md").read_text())
        self.assertTrue(contents.startswith("Original\n"))
        self.assertEqual(contents.count("RESEARCH-SYNC:BEGIN"), 1)
        self.assertIn("未填写", self.sync(self.a, "seal", fail=True))
        (self.a / "AGENTS.override.md").write_text("Other")
        self.sync(self.a, "init", fail=True)
        self.assertEqual(contents, (self.a / "AGENTS.md").read_text())

    def test_changed_missing_and_retired_evidence(self):
        self.seed()
        p = self.a / self.proof
        p.write_text("Corrected lemma.\n")
        self.assertIn("版本不一致", self.sync(self.a, "verify", fail=True))
        self.assertIn("已变化", self.sync(self.a, "seal", fail=True))
        self.sync(self.a, "seal", self.proof)
        self.sync(self.a, "verify")
        p.rename(self.a / "updated.md")
        self.assertIn("缺少", self.sync(self.a, "verify", fail=True))
        self.sync(self.a, "seal", "--retire", self.proof, "updated.md")
        self.assertNotIn(self.proof, self.sync(self.a, "verify"))

    def test_staged_and_unrelated_work(self):
        self.seed()
        (self.a / "draft.md").write_text("Unrelated\n")
        self.git(self.a, "add", "draft.md")
        before = self.git(self.a, "write-tree")
        self.assertIn("暂存区", self.sync(self.a, "commit", "-m", "Do not absorb", fail=True))
        self.assertEqual(before, self.git(self.a, "write-tree"))

    def test_refuse_mismatched_remote_branch_and_git_state(self):
        self.seed()
        self.sync(self.a, "plan", "--repo", str(self.root), "--branch", "main", fail=True)
        self.sync(self.a, "plan", "--repo", str(self.repo), "--branch", "other", fail=True)
        self.sync(self.a, "plan", *self.args, fail=True)
        self.git(self.a, "remote", "set-url", "--push", "origin", self.root)
        self.sync(self.a, "plan", *self.args, "--new-branch", fail=True)
        self.git(self.a, "checkout", "--detach")
        self.sync(self.a, "commit", "-m", "No branch", fail=True)

    def test_dirty_then_divergent(self):
        old = self.pair()
        self.advance(self.a, "Version A")
        newer = self.publish(self.a, old)
        (self.b / "notes.md").write_text("keep me\n")
        self.assertIn("本地改动", self.sync(self.b, "restore", *self.args, fail=True))
        self.assertEqual(self.git(self.b, "rev-parse", "HEAD"), old)
        self.assertEqual((self.b / "notes.md").read_text(), "keep me\n")
        local = self.advance(self.b, "Version B")
        self.assertIn("分叉", self.sync(self.b, "restore", *self.args, fail=True))
        self.assertIn("分叉", self.sync(self.b, "plan", *self.args, fail=True))
        self.assertEqual(self.git(self.b, "rev-parse", "HEAD"), local)
        self.assertEqual(self.git(self.repo, "rev-parse", "main"), newer)

    def test_stale_plan_and_uncommitted_manifest(self):
        old = self.pair()
        tip = self.advance(self.a, "More work")
        self.sync(self.a, "push", *self.args, "--head", old, "--base", old, fail=True)
        self.sync(self.a, "push", *self.args, "--head", tip, "--base", "new", fail=True)
        (self.a / "RESEARCH_STATUS.md").write_text("Pending new result\n")
        self.sync(self.a, "seal")
        self.sync(self.a, "plan", *self.args, fail=True)
        self.assertEqual(self.git(self.repo, "rev-parse", "main"), old)

    def test_bad_remote_does_not_replace_verified_copy(self):
        old = self.pair()
        (self.a / self.proof).write_text("Incomplete sync\n")
        self.git(self.a, "commit", "-am", "Manual incomplete commit")
        self.git(self.a, "push", "origin", "main")
        self.assertIn("版本不一致", self.sync(self.b, "restore", *self.args, fail=True))
        self.assertEqual(self.git(self.b, "rev-parse", "HEAD"), old)

    def test_sensitive_history_even_if_later_removed(self):
        old = self.pair()
        bad = self.a / ".env"
        bad.write_text("sample local values\n")
        self.git(self.a, "add", ".env")
        self.git(self.a, "commit", "-m", "Add example")
        self.git(self.a, "rm", ".env")
        self.git(self.a, "commit", "-m", "Remove example")
        self.assertIn("敏感", self.sync(self.a, "plan", *self.args, fail=True))
        self.assertEqual(self.git(self.repo, "rev-parse", "main"), old)

    def test_paths_secret_and_size(self):
        self.seed()
        (self.a / "link.md").symlink_to(self.a / self.proof)
        (self.a / "notes.txt").write_text("api_key=" + "dummy" * 5)
        (self.a / "large.md").write_bytes(b"a" * (8 * 1024 * 1024 + 1))
        for name in ("../other", "link.md", ".env", ".codex/auth.json", "proofs",
                     "notes.txt", str(self.a / self.proof), "large.md"):
            with self.subTest(name=name):
                self.sync(self.a, "seal", name, fail=True)
        self.sync(self.a, "verify")

    def test_ignored_local_file_cannot_be_replaced(self):
        old = self.pair()
        (self.b / ".git/info/exclude").write_text("local.csv\n")
        (self.b / "local.csv").write_text("local-only\n")
        (self.a / "local.csv").write_text("remote\n")
        self.sync(self.a, "seal", "local.csv")
        self.sync(self.a, "commit", "-m", "Add new example")
        self.publish(self.a, old)
        self.sync(self.b, "restore", *self.args, fail=True)
        self.assertEqual(self.git(self.b, "rev-parse", "HEAD"), old)
        self.assertEqual((self.b / "local.csv").read_text().strip(), "local-only")

    def test_skill_repo_blocked_before_network(self):
        self.seed()
        self.git(self.a, "remote", "set-url", "origin", "git@github.com:yunxiaoma0613/Research-sync.git")
        self.assertIn("技能仓库", self.sync(self.a, "plan", "--repo",
                      "yunxiaoma0613/Research-sync", "--branch", "main", fail=True))

    def test_clean_local_ahead_is_kept(self):
        old = self.pair()
        new = self.advance(self.b, "Pending draft")
        self.assertIn("尚未上传", self.sync(self.b, "restore", *self.args))
        self.assertEqual(new, self.git(self.b, "rev-parse", "HEAD"))
        self.assertEqual(old, self.git(self.repo, "rev-parse", "main"))

    def test_refuse_without_git_or_nested_project(self):
        self.sync(self.root, "init", fail=True)
        self.assertFalse((self.root / "AGENTS.md").exists())
        nested = self.a / "nested"
        nested.mkdir()
        self.sync(nested, "init", fail=True)
        self.assertFalse((nested / "RESEARCH_CONTEXT.md").exists())

    def test_private_verification(self):
        args = module.argparse.Namespace(repo="demo/math", verified_private=False)
        with mock.patch.object(module.shutil, "which", return_value=None):
            with self.assertRaises(module.Stop):
                module.privacy(args)
        args.verified_private = True
        with mock.patch.object(module.shutil, "which", return_value="gh"):
            for repo, visibility in (("demo/math", "PUBLIC"), ("wrong/math", "PRIVATE"),
                                     ("demo/math", "PRIVATE")):
                meta = {"nameWithOwner": repo, "visibility": visibility}
                with mock.patch.object(module.subprocess, "run", return_value=
                        subprocess.CompletedProcess([], 0, json.dumps(meta).encode())):
                    if visibility == "PRIVATE" and repo == args.repo:
                        module.privacy(args)
                    else:
                        with self.assertRaises(module.Stop):
                            module.privacy(args)

    def test_old_project_keeps_its_snapshot(self):
        self.seed()
        rules = self.a / "AGENTS.md"
        original = rules.read_text().replace("RESEARCH-SYNC:", "RMT-SYNC:").replace(
            "$research-sync", "$rmt-sync")
        rules.write_text(original)
        self.sync(self.a, "seal")
        before = (self.a / "RESEARCH_SOURCES.json").read_bytes()
        self.sync(self.a, "init")
        self.sync(self.a, "verify")
        self.assertEqual(rules.read_text(), original)
        self.assertEqual(before, (self.a / "RESEARCH_SOURCES.json").read_bytes())
        notes = self.a / "RESEARCH_STATUS.md"
        notes.write_text("<!-- RMT-SYNC:TODO -->\nDraft")
        self.assertIn("未填写", self.sync(self.a, "seal", fail=True))

    def test_legacy_install_upgrade(self):
        base = self.root / "user"
        old = base / "skills/rmt-sync"
        (old / "scripts").mkdir(parents=True)
        (old / "SKILL.md").write_text("---\nname: rmt-sync\n---\n")
        (old / "scripts/rmt_sync.py").write_text("# previous")
        (old / "custom.md").write_text("own notes")
        args = (sys.executable, INSTALL, "--agents-home", base)
        self.run_in(self.root, *args, "--check", fail=True)
        self.assertTrue(old.is_dir())
        self.run_in(self.root, *args)
        self.run_in(self.root, *args, "--check")
        target = base / "skills/research-sync"
        self.assertFalse(old.exists())
        self.assertIn("name: research-sync", (target / "SKILL.md").read_text())
        self.assertIn("$research-sync", (target / "agents/openai.yaml").read_text())
        self.assertTrue((target / "scripts/research_sync.py").is_file())
        self.assertFalse((target / "scripts/rmt_sync.py").exists())
        self.assertEqual((target / "custom.md").read_text(), "own notes")
        backup = next((base / "research-sync-backups").glob("*/rmt-sync/scripts/rmt_sync.py"))
        self.assertEqual(backup.read_text(), "# previous")

    def test_installer_repeated_install_and_backup(self):
        base = self.root / "home"
        args = (sys.executable, INSTALL, "--agents-home", base)
        self.run_in(self.root, *args)
        self.run_in(self.root, *args, "--check")
        self.run_in(self.root, *args)
        self.assertFalse((base / "research-sync-backups").exists())
        skill = base / "skills/research-sync"
        (skill / "custom.md").write_text("keep")
        (skill / "SKILL.md").write_text((skill / "SKILL.md").read_text() + "custom edit")
        self.run_in(self.root, *args, "--check", fail=True)
        self.run_in(self.root, *args)
        self.run_in(self.root, *args, "--check")
        self.assertEqual((skill / "custom.md").read_text(), "keep")
        self.assertTrue(next((base / "research-sync-backups").glob("*/research-sync/SKILL.md"))
                        .read_text().endswith("custom edit"))
        (skill / "link").symlink_to(self.repo)
        self.run_in(self.root, *args, fail=True)


if __name__ == "__main__":
    unittest.main()
