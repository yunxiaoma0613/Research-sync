# Research-sync

跨电脑保存和恢复随机矩阵、高维统计研究的 Codex 技能。用 GitHub 管理论文、推导、代码与研究进度。换机后，新对话可以沿着原文定位上次未完成的证明。

**这里存放技能代码。每个科研项目使用自己的私有仓库。请勿把论文、原始数据、对话或凭证提交到本仓库。**

## 1 · 每台 Mac 安装一次

需要 Python 3.9 或更高版本、Git 2.30 或更高版本。先在终端进入希望存放技能源代码的目录。

```bash
git clone https://github.com/yunxiaoma0613/Research-sync.git
cd Research-sync
python3 scripts/install_codex.py
python3 scripts/install_codex.py --check
```

安装器复制技能到 `~/.agents/skills/research-sync`，保留额外文件，更新前备份旧版本。它不改全局 `AGENTS.md`，不登录 GitHub，也不在后台运行。新开 Codex 对话，输入 `$research-sync` 可显式调用。若当前客户端已经提供同名技能，优先使用已有版本，避免重复安装。旧版自定义路径可用 `--codex-home "$HOME/.codex"`，请只选择一个安装位置。

从旧版 RMT-sync 升级时，安装器会先备份旧目录并迁移额外文件。旧项目可直接恢复，原校验值保持有效。升级后请使用 `$research-sync`。

要更新，在已克隆的 Research-sync 目录执行 `git pull --ff-only`，再运行上面的安装和检查命令。

## 2 · 在原电脑上首次整理

打开真正的科研项目，进入原来的 Codex 对话。需要访问私有仓库时，先确保本机有对应的 Git 读写权限。建议安装 [GitHub CLI](https://cli.github.com/) 并用 `gh auth login` 完成登录。若已有可用的 Git 与 GitHub 连接，可沿用现有授权。

以下用虚构项目名作示例。将 `OWNER/PROJECT` 换成你的账号和科研项目仓库名，按实际情况指定分支。

> Research-sync：根据当前对话和项目文件初始化研究记录，核对证明、反例、实验和未解决的问题。请将本项目同步到我的私有仓库 OWNER/PROJECT。若仓库尚不存在，请新建为私有。最后告诉我分支、已核实的版本以及换机恢复口令。

想先看整理效果，可只说“Research-sync：初始化并保存在本地，先不要上传”。

## 3 · 在新电脑上恢复

安装技能后，在存放项目的父目录开一个 Codex 对话。把上一步返回的仓库名和分支写入指令。

> Research-sync：从我的私有仓库 OWNER/PROJECT 的 main 分支恢复研究。如果本地还没有这个项目，先克隆到独立目录。核对原文与实验，指出当前已证范围、首个证明缺口和下一步。

也可先使用 GitHub Desktop 的 **File → Clone Repository**，然后在 Codex 打开克隆的项目根目录。原电脑完成推送后即可离线。

## 日常口令

| 目标 | 在科研项目中输入 |
| --- | --- |
| 开始工作 | `Research-sync：恢复当前项目，核实最新版本，接着上次的证明。` |
| 不改文件 | `Research-sync：仅检查本地记录和文件一致性。` |
| 暂停 | `Research-sync：保存当前研究进度到本地，暂不上传。` |
| 换电脑前 | `Research-sync：更新进度和证据索引，将本次成果同步到当前私有研究仓库并核对远端。` |
| 两台设备各有修改 | `Research-sync：比较双方的提交和研究假设，保护两边改动，先给出整合方案。` |

## 新会话能恢复什么

| 项目里的文件 | 内容 |
| --- | --- |
| `AGENTS.md` | 在已有指引末尾补充研究恢复流程 |
| `RESEARCH_CONTEXT.md` | 模型、归一化、维数比例、研究范围及约定 |
| `RESEARCH_STATUS.md` | 已证与待证、负结果、复现实验及下一步 |
| `RESEARCH_SOURCES.json` | 上述三个文件和选定证据的相对路径及 SHA-256 校验值 |

新对话读取这些记录并核对原文。文件校验只检查版本，无法证明数学结论。旧聊天窗口、未纳入版本管理的本地资料、运行环境和登录信息不会自动迁移。第一次整理时，应在原对话内调用，必要时另存获准保留的讨论摘要。

## 同步边界

- 同步前会核对目标仓库和分支，预览待推送历史。GitHub 项目推送要求核实为 Private。默认使用 `gh`，独立核验方式见 [Git 操作与异常处理](skills/research-sync/references/git.md)。
- 本地未提交修改会阻止自动快进。两边分叉时保留双方。正常同步不强推，不清空目录。同步后检查远端实际提交号。
- 文件只在列入证据索引或另行提交后随版本迁移。单文件上限 8 MiB。敏感数据、密钥、会话库和大文件请单独保管。首次推送会包含可达历史，自动检测不能替代上传前的内容审查。
- 如果没有 Git 写入权限，仍可本地整理或在有读取权限时查看远端记录。只有确认远端版本后才算同步完成。

## 代码与离线验证

- [技能入口](skills/research-sync/SKILL.md) · [研究记录规范](skills/research-sync/references/research.md) · [同步脚本](skills/research-sync/scripts/research_sync.py)
- 运行 `python3 -m unittest discover -s tests -v`。测试使用临时目录、本地裸仓库与合成数据，不访问你的研究仓库。
- 运行 `python3 skills/research-sync/scripts/research_sync.py --help` 查看子命令。同步操作的工作目录应为相应的科研项目根目录。
