#!/usr/bin/env python3
"""Install the bundled Research-sync skill locally. No network or global rule changes."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import sys
import tempfile

FILES = ("SKILL.md", "agents/openai.yaml", "references/git.md",
         "references/research.md", "scripts/research_sync.py")
SOURCE = Path(__file__).resolve().parent.parent / "skills" / "research-sync"


def check_tree(root, name="research-sync"):
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise ValueError(f"请检查目录或符号链接 {root}")
    if not root.exists():
        return
    for item in root.rglob("*"):
        if item.is_symlink() or not (item.is_file() or item.is_dir()):
            raise ValueError(f"发现链接或特殊文件 {item}")
    doc = root / "SKILL.md"
    if not doc.is_file() or f"name: {name}" not in doc.read_text(encoding="utf-8").splitlines()[:6]:
        raise ValueError(f"目录不是可识别的 {name} 安装 {root}")


def install(base, check=False):
    target = base / "skills" / "research-sync"
    legacy = target.with_name("rmt-sync")
    if base.is_symlink() or target.parent.is_symlink():
        raise ValueError("请使用实际安装路径，避免覆盖链接。")
    for path in (SOURCE, target):
        check_tree(path)
    previous = target
    if not target.exists() and (legacy.exists() or legacy.is_symlink()):
        check_tree(legacy, "rmt-sync")
        previous = legacy
    if not all((SOURCE / name).is_file() for name in FILES):
        raise ValueError("下载不完整，请使用整个 Research-sync 仓库。")
    same = all((target / name).is_file() and (target / name).read_bytes() ==
               (SOURCE / name).read_bytes() for name in FILES)
    if same:
        print(f"安装内容核对一致 {target}")
        return
    if check:
        raise ValueError(f"缺少技能或当前安装与下载版本不同 {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    with tempfile.TemporaryDirectory(prefix=".research-sync-install-", dir=base) as work:
        fresh = Path(work) / "research-sync"
        if previous.exists():
            shutil.copytree(previous, fresh)
            if previous == legacy:
                old_script = fresh / "scripts/rmt_sync.py"
                if old_script.is_file():
                    old_script.unlink()  # Only the staged copy. The original is backed up below.
        for name in FILES:
            dest = fresh / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.is_dir():
                raise ValueError(f"现有子目录与文件重名 {name}")
            shutil.copy2(SOURCE / name, dest)
        if previous.exists():
            backups = base / "research-sync-backups"
            if backups.is_symlink():
                raise ValueError("备份目录不应为链接。")
            backups.mkdir(exist_ok=True)
            backup = Path(tempfile.mkdtemp(prefix="previous-", dir=backups)) / previous.name
            os.rename(previous, backup)
        try:
            os.rename(fresh, target)
        except BaseException:
            if backup and not target.exists():
                os.rename(backup, previous)
            raise
    if backup:
        print(f"旧版本备份 {backup}")
    print(f"已安装 {target}。在新对话中使用 $research-sync。")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    where = p.add_mutually_exclusive_group()
    where.add_argument("--agents-home", type=Path, help="User skill base. Defaults to ~/.agents.")
    where.add_argument("--codex-home", type=Path, help="Alternative base for older Codex clients.")
    p.add_argument("--check", action="store_true", help="Compare the installed files without writing.")
    args = p.parse_args()
    install((args.agents_home or args.codex_home or Path.home() / ".agents").expanduser().absolute(),
            args.check)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as e:
        print(f"未完成。{e}", file=sys.stderr)
        sys.exit(2)
