#!/usr/bin/env python3
"""Research-sync project handoffs. Run in the project root, not the skill checkout."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

VERSION = "1.0.1"
CORE = ("AGENTS.md", "RESEARCH_CONTEXT.md", "RESEARCH_STATUS.md")
MANIFEST = "RESEARCH_SOURCES.json"
START, END = "<!-- RESEARCH-SYNC:BEGIN -->", "<!-- RESEARCH-SYNC:END -->"
TODO = "<!-- RESEARCH-SYNC:TODO -->"
RULE = f"""{START}
## 恢复研究进度
开始研究时先读 RESEARCH_STATUS.md 与 RESEARCH_CONTEXT.md，再核对 RESEARCH_SOURCES.json 列出的关键原文。
先确认模型假设、已证范围、首个缺口与下一步。以原始证明和可复现记录为准，保留负结果。
如已安装 $research-sync，按需核验版本。每次取得实质进展后更新本地状态和证据索引。
仅在用户要求同步时向当前指定的研究仓库推送。若本地有改动或历史分叉，先保护双方记录。
{END}
"""
TEMPLATES = {
    CORE[1]: f"""# 研究背景
{TODO}
## 问题和研究范围
## 模型、维数比例、符号和归一化
## 用户确认的条件与不可改动的约定
## 依据、依赖和复现入口
""",
    CORE[2]: f"""# 研究进度
{TODO}
## 更新时间和当前目标
## 已证结论、适用范围与原文位置
## 待证结论、首个缺口和所需误差阶
## 数值证据与复现方式
## 已排除路线、反例及原因
## 下一步与验收条件
"""}
LIMIT = 8 * 1024 * 1024
BLOCKED = re.compile(
    r"(^|/)(\.env(?:\..*)?|\.codex|\.ssh|\.aws|\.git|\.gnupg|\.venv|__pycache__|"
    r"node_modules|\.DS_Store|\.netrc|\.npmrc|\.pypirc|\.git-credentials|auth\.json|"
    r"credentials?(?:[._-].*)?|secrets?(?:[._-].*)?|id_(?:rsa|dsa|ed25519|ecdsa)(?:\..*)?|"
    r"raw[-_]?data|data/raw|private|sessions|history\.jsonl)(/|$)|"
    r"\.(pem|key|p12|pfx|kdbx|sqlite3?|db|zip|tar|gz|7z|pyc)$", re.I)
SECRET = re.compile(
    rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-(?:proj-)?)[\w-]{16,}|"
    rb"AKIA[A-Z0-9]{16}|https?://[^/\s:@]+:[^/\s@]+@|"
    rb"(?i:\b(?:api[_-]?key|access[_-]?token|password|client_secret|refresh_token)"
    rb"['\"]?\s*[:=]\s*['\"]?[^\s,;'\"]{8,}|authorization:\s*bearer\s+\S{8,})")
GH = re.compile(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
                r"([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?", re.I)


class Stop(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Stop(message)


def git(*args, optional=False, raw=False):
    result = subprocess.run(
        ["git", "--literal-pathspecs", "-c", "core.quotePath=false", *args],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_NO_REPLACE_OBJECTS": "1"})
    if result.returncode:
        if optional:
            return None
        # Do not echo remote URLs or credentials in errors.
        raise Stop(f"git {args[0]} 失败（{result.returncode}），请检查权限、引用、工作树或网络。")
    return result.stdout if raw else result.stdout.decode("utf-8").rstrip("\n")


def split0(data):
    return [x for x in data.split("\0") if x]


def branch():
    return git("symbolic-ref", "--short", "-q", "HEAD", optional=True)


def head():
    return git("rev-parse", "--verify", "HEAD", optional=True)


def root():
    require(not any(os.environ.get(k) for k in
                    ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")),
            "请在普通 Git 工作目录中运行，不要覆盖 Git 路径。")
    here = Path.cwd()
    require(here not in {Path.home(), Path(here.anchor)} and
            not (here / "skills/research-sync/SKILL.md").exists() and
            not (here / "scripts/research_sync.py").exists() and
            not (here / "skills/rmt-sync/SKILL.md").exists() and
            not (here / "scripts/rmt_sync.py").exists(), "请选择独立的研究项目根目录。")
    top = git("rev-parse", "--show-toplevel", optional=True)
    require(top and Path(top).resolve() == here, "请在研究仓库根目录运行。普通文件夹需先核实范围再初始化 Git。")


def writable():
    require(branch(), "当前为 detached HEAD，请先确认当前分支。")
    for item in ("MERGE_HEAD", "REBASE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD",
                 "REVERT_HEAD", "sequencer", "BISECT_LOG", "index.lock"):
        require(not Path(git("rev-parse", "--git-path", item)).exists(),
                f"有未完成的 Git 操作或锁（{item}），已停止。")
    require(not git("ls-files", "-u"), "存在未解决冲突。")


def safe_path(name):
    p = Path(name)
    require(name and p.as_posix() == name and not p.is_absolute() and ".." not in p.parts
            and name != "." and not name.startswith("-") and "\\" not in name
            and not any(ord(c) < 32 for c in name), f"需要安全的仓库相对文件名 {name!r}")
    require(not BLOCKED.search(name), f"排除敏感或非项目路径 {name!r}")
    return p


def local(name, create=False):
    p = safe_path(name)
    require(not any(x.is_symlink() for x in (p, *p.parents)), f"拒绝符号链接 {name!r}")
    require(p.is_file() or (create and not p.exists()), f"缺少普通文件 {name!r}")
    return p


def write(name, data):
    path = local(name, create=True)
    if path.exists() and path.read_bytes() == data:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temporary = Path(f.name)
        f.write(data)
    try:
        if path.exists():
            temporary.chmod(path.stat().st_mode & 0o777)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def normalized_markers(text):
    # Accept v1.0.0 markers in memory only. Existing snapshots hash the original bytes.
    return text.replace("<!-- RMT-SYNC:", "<!-- RESEARCH-SYNC:")


def init():
    writable()
    for name in (*CORE, MANIFEST, "AGENTS.override.md"):
        local(name, create=True)
    override = Path("AGENTS.override.md")
    require(not override.exists() or not override.read_bytes().strip(),
            "AGENTS.override.md 有优先规则，请先核对并整合项目指引。")
    old = Path(CORE[0]).read_bytes().decode() if Path(CORE[0]).exists() else ""
    rules = normalized_markers(old)
    require(rules.count(START) == rules.count(END) <= 1 and
            (not rules.count(START) or rules.index(START) < rules.index(END)), "项目规则标记异常，保留原文。")
    if START not in rules:
        write(CORE[0], (old + ("\n\n" if old else "") + RULE).encode())
    for name, template in TEMPLATES.items():
        if not Path(name).exists():
            write(name, template.encode())
    print("已保留原文件并补齐缺项。填写背景和状态、核对原文后删除 TODO 标记，再运行 seal。")


def screen(name, data, current=True):
    require(len(data) <= LIMIT, f"{name} 超过 8 MiB，请单独保管并记录复现方式。")
    require(not SECRET.search(data), f"{name} 疑似包含凭证，请在本地核对，勿上传。")
    if b"\0" in data:
        require(Path(name).suffix.lower() in (".pdf", ".png", ".jpg", ".jpeg", ".webp"),
                f"{name} 为未支持的二进制文件，请单独保管。")
    if current and name in CORE:
        s = normalized_markers(data.decode())
        require(TODO not in s and s.strip(), f"{name} 仍为空或未填写。")
        if name == CORE[0]:
            require(s.count(START) == s.count(END) == 1 and s.index(START) < s.index(END),
                    "项目 AGENTS.md 缺少完整的 Research-sync 规则。")
        else:
            require(any(line.strip() and not line.lstrip().startswith(("#", "<!--"))
                        for line in s.splitlines()), f"{name} 仅含标题，请填写实际进度。")


def disk(name):
    p = local(name)
    require(p.stat().st_size <= LIMIT, f"{name} 超出大小上限。")
    return p.read_bytes()


def blob(oid, name):
    require(int(git("cat-file", "-s", oid)) <= LIMIT, f"{name} 超出大小上限。")
    return git("cat-file", "blob", oid, raw=True)


def tree(rev):
    files = {}
    for row in split0(git("ls-tree", "-rz", rev)):
        meta, path = row.split("\t", 1)
        mode, kind, oid = meta.split()
        files[path] = (mode, oid)
    return files


def stored(files, name):
    safe_path(name)
    require(name in files, f"版本中缺少 {name}，可能未提交。")
    mode, oid = files[name]
    require(mode in ("100644", "100755"), f"{name} 不是普通文件。")
    return blob(oid, name)


def index(data):
    doc = json.loads(data)
    require(isinstance(doc, dict) and doc.get("schema") == 1 and isinstance(doc.get("sha256"), dict),
            "无法识别证据索引。")
    paths = doc["sha256"]
    require(set(CORE) <= paths.keys() and MANIFEST not in paths, "证据索引缺少必需文件或包含自身。")
    for name, checksum in paths.items():
        safe_path(name)
        require(isinstance(checksum, str) and re.fullmatch("[0-9a-f]{64}", checksum),
                "索引校验值格式错误。")
    return paths


def digest(name, data):
    screen(name, data)
    return hashlib.sha256(data).hexdigest()


def seal(args):
    writable()
    previous = index(disk(MANIFEST)) if local(MANIFEST, True).exists() else {}
    paths = set(previous) | set(CORE) | set(args.files)
    for name in args.retire:
        require(name in previous and name not in CORE and name not in args.files,
                f"不能从索引移出 {name!r}")
        paths.remove(name)
    require(MANIFEST not in paths, "不可索引自身。")
    sums = {name: digest(name, disk(name)) for name in sorted(paths)}
    for name in paths - set(CORE) - set(args.files):
        require(previous[name] == sums[name], f"证据 {name} 已变化，核实后显式列入 seal。")
    write(MANIFEST, (json.dumps({"schema": 1, "sha256": sums}, indent=2, ensure_ascii=False)
                     + "\n").encode())
    print("本地已生成证据索引。未提交或上传。")
    verify()


def verify(rev=None):
    if rev:
        mapping = tree(rev)
        read = lambda name: stored(mapping, name)
    else:
        read = disk
    table = index(read(MANIFEST))
    for name, expected in table.items():
        require(digest(name, read(name)) == expected, f"版本不一致 {name}，先检查差异。")
    print(f"核验通过 {rev or '工作目录'}，共 {len(table)} 个文件。校验仅针对文件版本。")
    print(json.dumps(sorted(table), ensure_ascii=False))
    return table


def commit(args):
    writable()
    require(not git("diff", "--cached", "--name-only", "-z"), "暂存区已有内容，未改动。")
    require(args.message.strip() and not SECRET.search(args.message.encode()), "请检查提交说明。")
    files = verify()
    names = sorted({MANIFEST, *files})
    for name in names:
        local(name)
    git("add", "--", *names)
    staged = set(split0(git("diff", "--cached", "--name-only", "--no-renames", "-z")))
    require(staged <= set(names), "暂存区出现额外路径，未提交，请核对。")
    if staged:
        verify(git("write-tree"))
        git("commit", "-m", args.message, "--", *names)
        print("已提交到本地，未推送。")
    else:
        print("没有新的索引内改动。")
    verify(head())
    status()

def changes():
    return git("status", "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=none")


def status():
    url = git("remote", "get-url", "origin", optional=True)
    match = GH.fullmatch(url or "")
    info = {"branch": branch(), "head": head(),
            "origin": match.group(1) if match else ("local or other" if url else None),
            "present": [n for n in (*CORE, MANIFEST) if Path(n).is_file()]}
    print(json.dumps(info, ensure_ascii=False))
    print(changes() or "工作目录干净。")


def remote(args):
    writable()
    require(args.branch == branch(), "当前分支与目标不同，请先核实分支。")
    require(git("config", "--bool", "--get", "remote.origin.mirror", optional=True)
            not in ("true", "yes", "1"), "拒绝镜像推送配置。")
    for opt in ([], ["--push"]):
        urls = git("remote", "get-url", "--all", *opt, "origin").splitlines()
        require(len(urls) == 1, "origin 有多个地址，已停止。")
        url = urls[0]
        if Path(args.repo).is_absolute():
            require(url == args.repo and Path(url).is_dir() and not Path(url).is_symlink(),
                    "本地仓库地址与指定路径不符。")
        else:
            m = GH.fullmatch(url)
            require(m and m.group(1).lower() == args.repo.lower(),
                    "origin 读写地址必须指向指定的 GitHub 仓库，请检查凭证或地址。")
    require(head(), "请先提交项目文件。")
    return "refs/heads/" + args.branch


def privacy(args):
    if Path(args.repo).is_absolute():
        return
    if shutil.which("gh"):
        p = subprocess.run(["gh", "repo", "view", "github.com/" + args.repo,
                            "--json", "nameWithOwner,visibility"], capture_output=True,
                           env={**os.environ, "GH_PROMPT_DISABLED": "1"}, timeout=45)
        if p.returncode == 0:
            meta = json.loads(p.stdout)
            require(meta.get("visibility") == "PRIVATE" and
                    meta.get("nameWithOwner", "").lower() == args.repo.lower(),
                    "目标不是已核实的同名私有仓库，已停止。")
            return
    require(args.verified_private, "未能自动核实仓库为 Private。请先用 GitHub 核验目标和可见性。")


def remote_head(ref):
    rows = git("ls-remote", "--refs", "origin", ref).splitlines()
    if not rows:
        return None
    oid, actual = rows[0].split("\t")
    require(len(rows) == 1 and actual == ref and re.fullmatch("[0-9a-f]{40,64}", oid),
            "远端分支返回异常。")
    return oid


def fetch(ref):
    oid = remote_head(ref)
    if oid:
        git("fetch", "--no-tags", "--no-recurse-submodules", "origin", ref)
        require(git("rev-parse", "--verify", "FETCH_HEAD") == oid,
                "远端分支在读取时发生变化，请重新核对。")
    return oid


def compare(local_id, other):
    if not other:
        print("未找到远端同名分支。")
        return 0, 0
    ahead, behind = map(int, git("rev-list", "--left-right", "--count",
                                 local_id + "..." + other).split())
    print(f"本地领先 {ahead}，落后 {behind}，远端 {other}")
    require(not (ahead and behind), "分支已分叉。保留双方，分别检查新增提交再协调。")
    return ahead, behind


def restore(args):
    ref = remote(args)
    before = head()
    oid = fetch(ref)
    require(oid, "远端未找到同名分支，不切换分支。")
    ahead, behind = compare(before, oid)
    if behind:
        require(not changes(), "存在本地改动或未跟踪文件，未更新工作目录。")
        verify(oid)
        require(head() == before and branch() == args.branch, "本地分支已变化。")
        git("merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore", oid)
        require(head() == oid, "快进后版本异常，请检查本地状态。")
    elif ahead:
        print("保留本地领先版本，尚未上传。")
    if changes():
        print("本地另有改动，以下为工作目录校验。")
    status()
    verify()


def audit(old, tip):
    revisions = git("rev-list", "--reverse", (old + ".." if old else "") + tip).splitlines()
    seen = set()
    for rev in revisions:
        require(not SECRET.search(git("show", "-s", "--format=%B", rev, raw=True)),
                f"提交说明可能含凭证 {rev[:12]}。")
        names = set(split0(git("diff-tree", "-m", "--root", "-r", "--no-commit-id",
                               "--name-only", "--no-renames", "-z", rev)))
        print(rev[:12], json.dumps(sorted(names), ensure_ascii=False))
        files = tree(rev)
        for name in sorted(names):
            if name not in files:
                continue
            mode, oid = files[name]
            if (name, mode, oid) not in seen:
                screen(name, stored(files, name), current=False)
                seen.add((name, mode, oid))
    print(f"待推送 {len(revisions)} 个提交。请核对每次变更及资料权限。")


def publish(args):
    ref = remote(args)
    tip = head()
    if args.cmd == "push":
        require(tip == args.head, "HEAD 与已审阅版本不符，重新运行 plan。")
    require(git("rev-parse", "--is-shallow-repository") == "false",
            "浅克隆不能完整审查待上传历史。")
    if not Path(args.repo).is_absolute():
        require(args.repo.lower() != "yunxiaoma0613/research-sync",
                "研究成果请保存到对应的项目仓库，勿推送到技能仓库。")
    old = fetch(ref)
    ahead, behind = compare(tip, old)
    require(not behind, "远端领先，先恢复并核实进度。")
    if not old:
        require(args.new_branch, "首次发布或分支名有误，确认新分支后才可使用 --new-branch。")
    verify(tip)
    verify()
    require(disk(MANIFEST) == stored(tree(tip), MANIFEST), "证据索引尚未提交。")
    if changes():
        print("以下额外本地改动不在当前提交内，换机前核对是否遗漏。")
        print(changes())
    if tip == old:
        print("远端已包含这一版本，无需上传。")
        return
    audit(old, tip)
    if args.cmd == "plan":
        print(f"已预览，未推送。HEAD {tip}，基线 {old or 'new'}")
        return
    require(args.base == (old or "new"), "远端基线已变，重新运行 plan。")
    privacy(args)
    require(tip == head() and remote(args) == ref and remote_head(ref) == old,
            "推送前版本已变，请重新检查。")
    git("push", "--no-follow-tags", "--recurse-submodules=no", "origin", tip + ":" + ref)
    require(remote_head(ref) == tip, "推送后未确认远端版本，先检查远端再决定是否重试。")
    print(f"已核实远端 {args.repo} {args.branch} {tip}。")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--version", action="version", version=VERSION)
    sub = cli.add_subparsers(dest="cmd", required=True)
    for cmd in ("init", "status", "verify"):
        sub.add_parser(cmd)
    p = sub.add_parser("seal", help="Index reviewed sources, retaining earlier sources.")
    p.add_argument("files", nargs="*", help="New or updated relative file paths.")
    p.add_argument("--retire", action="append", default=[], help="Retire a path from the index only.")
    sub.add_parser("commit").add_argument("-m", "--message", required=True)
    for name in ("restore", "plan", "push"):
        p = sub.add_parser(name)
        p.add_argument("--repo", required=True, help="GitHub OWNER/NAME or an absolute local bare repository.")
        p.add_argument("--branch", required=True)
        if name != "restore":
            p.add_argument("--new-branch", action="store_true", help="Allow a verified first publication.")
        if name == "push":
            p.add_argument("--verified-private", action="store_true",
                           help="Use only with independent, current verification of GitHub private status.")
            p.add_argument("--head", required=True)
            p.add_argument("--base", required=True)
    args = cli.parse_args()
    root()
    if args.cmd in ("init", "status", "verify"):
        return {"init": init, "status": status, "verify": verify}[args.cmd]()
    return {"seal": seal, "commit": commit, "restore": restore, "plan": publish, "push": publish}[args.cmd](args)


if __name__ == "__main__":
    try:
        main()
    except (Stop, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"未完成。{exc}", file=sys.stderr)
        sys.exit(2)
