# Gwyn Space Skills

![Gwyn Space Skills](assets/readme-hero.png)

## Skills

### dialog

写作与分析方法。

| Skill | 适用场景 | 主要输出 |
| --- | --- | --- |
| [`hecaitou`](skills/dialog/hecaitou/SKILL.md) | 从日常观察切入，分析平台、产品、关系与个人边界 | 带有具体场景、机制分析和边界意识的中文长文 |
| [`wangshuo`](skills/dialog/wangshuo/SKILL.md) | 分析组织、市场、公共议题和个人重大选择等复杂问题 | 证据分级、激励与博弈分析、有限判断和行动条件 |

### work

报告与工程类技能。

| Skill | 适用场景 | 主要输出 |
| --- | --- | --- |
| [`maintain-changelog`](skills/work/maintain-changelog/SKILL.md) | 按 Keep a Changelog 规范编写、更新或审核版本记录 | 有证据支撑的版本条目或分级审核结果 |
| [`scan-codebase`](skills/work/scan-codebase/SKILL.md) | 阅读实现代码前，先从 Git 历史判断仓库阶段与风险区域 | 当前阶段判断、风险地图和代码阅读顺序 |
| [`how`](skills/work/how/SKILL.md) | 理解代码如何运作、模块归属和架构分层 | 代码运行流程、关键概念、文件地图和注意事项 |
| [`why`](skills/work/why/SKILL.md) | 追查代码设计动机、历史决策和取舍 | 带来源引用和置信度分级的调查结果，区分证据、推断和未知 |
| [`check-format`](skills/work/check-format/SKILL.md) | 检查改动的 Python、Shell、Markdown 文件 | 按文件类型运行格式修正和静态检查脚本 |
| [`pi-subagent-routing`](skills/work/pi-subagent-routing/SKILL.md) | 统一维护 Pi 子代理角色路由表：在 Pi 中通过 `pi-subagents` 自动路由全部角色，在 Codex / Antigravity 等宿主中按需将执行类角色派发给本地 `pi` CLI | 内置 `references/routing-policy.md` 单一数据源与 `dispatch-pi.py` 执行脚本 |

### writing

中文写作审读技能。

| Skill | 适用场景 | 主要输出 |
| --- | --- | --- |
| [`review-chinese-writing`](skills/writing/review-chinese-writing/SKILL.md) | 审读面向普通读者的中文非虚构稿件，判断能否发布 | 两阶段评审报告：合格判定、必须修改项和按收益排序的提升建议 |

<details>
<summary>使用示例</summary>

在支持 Skills 的 Agent 中，可以直调用：

```text
$wangshuo 分析这个决策，区分事实、推论、风险和未知
```

```text
$hecaitou 把这上述的日常小事写成一篇中文随笔
```

```text
$scan-codebase
```

```text
$how 解释这个子系统的入口、数据流和模块分工
```

```text
$why 这个超时阈值被设为当前值？
```

```text
根据 v1.2.0 到 当前的修改 $maintain-changelog
```

```text
$review-chinese-writing 审查刚才编辑的文章
```

```text
$pi-subagent-routing 按当前计划派发执行任务给 pi
```

</details>

### Skills 安装

#### npx skills

安装前需要本地已有 Node.js 与 npm。运行下面的命令，从仓库中选择需要的 skill 和目标 Agent：

```bash
npx skills add gwyntoria/skills -g
```

也可以直接安装指定的 skill：

```bash
npx skills add gwyntoria/skills -g --skill how
```

#### Claude Code marketplace

添加 marketplace 并安装插件：

```bash
claude plugin marketplace add gwyntoria/skills
claude plugin install gwyn-space-skills-work@gwyn-space
claude plugin install gwyn-space-skills-dialog@gwyn-space
claude plugin install gwyn-space-skills-writing@gwyn-space
```

安装或更新插件后，新建会话以加载最新的 skill。

> 使用 Claude Code 的插件形式，单纯是为了在 npx skills 安装的时候能提供分类信息。
>
> 实际上 Codex 已经可以识别 Claude Code 格式声明的 GitHub 仓库，所以也可以直接在 Codex 中以 plugin 的方式添加本仓库。

### 补充说明

- `hecaitou` 与 `wangshuo` 是使用 [distilly](https://github.com/titanwings/distilly) 从公开材料中提炼的写作和分析方法。输出具有一定启发性，但与本人仍有不少差别，感兴趣的可以阅读他们的文章，再用相同的话题提问 AI。
- `maintain-changelog` 参考 [keep a changelog](https://keepachangelog.com/en/1.1.0/) 中的编写规则。
- `scan-codebase` 参考 [The Git Commands I Run Before Reading Any Code](https://piechowski.io/post/git-commands-before-reading-code/) 中提到的 git 命令，适合接手新代码库时运行，了解仓库现状。
- `how` 与 `why` 参考 [poteto](https://x.com/poteto) 为 Cursor 创建的 [pstack](https://github.com/cursor/plugins/tree/main/pstack) 中的 `how` 与 `why`。

### 已归档

- 根据 Git 记录编写中文日报、周报或工作总结。[`daily-weekly-reporting`](archive/skills/daily-weekly-reporting/SKILL.archived.md)
- 通过本地 `codex exec` 将代码审查、实现、重构、调试和技术验证交给 Codex。[`delegate-codex`](archive/skills/delegate-codex/SKILL.archived.md)

## Rules

| 规则 | 说明 |
| --- | --- |
| [`code-comments.md`](rules/code-comments.md) | 对修改代码注释的约束 |
| [`analysis-writing.md`](rules/analysis-writing.md) | 面向调研报告、技术/商业分析与长文写作的高信息密度行文规范 |
| [`markdown-references-and-images.md`](rules/markdown-references-and-images.md) | 按项目安装，统一 Markdown 笔记的来源脚注、`References` 条目和图片路径 |

### 已归档

- 按角色路由并通过 `pi` CLI 执行子代理委派的策略。[`pi-delegation.md`](archive/rules/pi-delegation.md)

## Scripts

[`scripts/`](scripts/) 下包含 Ubuntu 配置脚本、`gwyn` 启动器和状态栏脚本。

| 脚本 | 运行环境 | 说明 |
| --- | --- | --- |
| [`setup-ubuntu.sh`](scripts/setup-ubuntu.sh) | Ubuntu（原生 / WSL） | 交互选择 Zsh（默认）或 Bash，按固定清单安装开发环境；完整备份后替换所选 Shell 配置并切换登录 Shell。[使用说明](docs/setup-ubuntu/README.md) |
| [`gwyn.sh`](scripts/gwyn.sh) | macOS / Linux | 更新 Skill、已支持的 Agent、Homebrew 和 npm 全局包。传入 `tool` 打开 TUI，安装、清理、卸载或查看已支持的 Agent、Skills 和 Rules |
| [`statusline.sh`](scripts/statusline/claude/statusline.sh) | Claude Code | 状态栏脚本 |
| [`powerline.py`](scripts/statusline/antigravity/powerline.py) | Antigravity CLI (`agy`) | Powerline 风格状态栏脚本（Catppuccin Mocha 配色，需 Nerd Font）。 |
| [`matrix.py`](scripts/statusline/antigravity/matrix.py) | Antigravity CLI (`agy`) | 框线分栏矩阵风格状态栏脚本（Bento 网格，无需 Nerd Font）。 |
| [`powerline.ts`](scripts/statusline/pi/powerline.ts) | Pi Coding Agent | 同 Antigravity 一样的 UI |
| [`matrix.ts`](scripts/statusline/pi/matrix.ts) | Pi Coding Agent | 框线分栏矩阵风格状态栏脚本（无需 Nerd Font） |

### GWYN TOOL

<table>
  <tr>
    <td><img src="assets/gwyn-tool.png" alt="gwyn-tool" ></td>
    <td><img src="assets/gwyn-tool-skill.png" alt="gwyn-tool-skill" ></td>
  </tr>
</table>

`gwyn tool` 用于管理我个人常用的 Skills、Rules、Agent 和 [Codex Pets](https://github.com/gwyntoria/bestiary)。在仓库中运行 `bash scripts/gwyn.sh tool` 或 `python3 scripts/gwyn-tool/main.py` 即可打开配置菜单。

进入 Pet → Install 时，工具从 bestiary 的 main 分支读取宠物列表和配置。确认后只下载所选宠物的 PNG。卸载只读取本地目录。

用以下命令将脚本安装到 `~/.local/bin/gwyn`：

```bash
curl -fsSL https://raw.githubusercontent.com/gwyntoria/skills/refs/heads/main/scripts/gwyn.sh | bash -s -- install
```

安装后，运行 `gwyn tool` 打开配置菜单，运行 `gwyn update` 更新启动器，直接运行 `gwyn` 更新已安装的 Skills、受支持的 Agent、Homebrew 和 npm 全局包。

### Mac 或 Ubuntu 下可直接运行的脚本

可在交互终端执行如下命令打开 Ubuntu 和 Gwyn Tool 配置菜单：

```bash
curl -fsSL https://raw.githubusercontent.com/gwyntoria/skills/refs/heads/main/scripts/setup-ubuntu.sh | bash
```

```bash
curl -fsSL https://raw.githubusercontent.com/gwyntoria/skills/refs/heads/main/scripts/gwyn.sh | bash -s -- tool
```

## License

本项目采用 [MIT License](LICENSE)。
