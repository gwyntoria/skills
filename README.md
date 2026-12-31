# Gwyn Space Skills

![Gwyn Space Skills](assets/readme-hero.png)

## Skills

### dialog

写作与分析方法。

| Skill | 适用场景 | 主要输出 |
| --- | --- | --- |
| [`hecaitou`](skills/dialog/hecaitou/SKILL.md) | 用和菜头《槽边往事》中的方法分析问题、讨论选题、写公众号文章或续改中文随笔 | 问题判断与取舍、构思建议、中文随笔或指定范围的续写改稿 |
| [`wangshuo`](skills/dialog/wangshuo/SKILL.md) | 解释反常现象、检验类比与论证、推演交易与制度后果 | 决定性比较、足以改变判断的条件、有限判断与行动边界 |

### work

报告与工程类技能。

| Skill | 适用场景 | 主要输出 |
| --- | --- | --- |
| [`maintain-changelog`](skills/work/maintain-changelog/SKILL.md) | 按 Keep a Changelog 规范编写、更新或审核版本记录 | 有证据支撑的版本条目或分级审核结果 |
| [`scan-codebase`](skills/work/scan-codebase/SKILL.md) | 阅读实现代码前，先从 Git 历史判断仓库阶段与风险区域 | 当前阶段判断、风险地图和代码阅读顺序 |
| [`how`](skills/work/how/SKILL.md) | 理解代码如何运作、模块归属和架构分层 | 架构心智模型、模块分工与精炼视觉图解（流程图、时序图、调用树等） |
| [`why`](skills/work/why/SKILL.md) | 追查代码设计动机、历史决策和取舍 | 基于提交与讨论记录的调查结果，引用原文并区分证据、推断与未知 |
| [`check-format`](skills/work/check-format/SKILL.md) | 检查改动的 Python、Shell、Markdown 文件 | 按文件类型运行格式修正和静态检查脚本 |

### writing

中文写作审读技能。

| Skill | 适用场景 | 主要输出 |
| --- | --- | --- |
| [`review-chinese-writing`](skills/writing/review-chinese-writing/SKILL.md) | 审读面向普通读者的中文非虚构稿件，判断能否发布 | 两阶段评审报告：合格判定、必须修改项和按收益排序的提升建议 |

### creative

视觉与创作辅助技能。

| Skill | 适用场景 | 主要输出 |
| --- | --- | --- |
| [`image-prompt`](skills/creative/image-prompt/SKILL.md) | 按 5-Part Prompt Formula(Subject / Style / Lighting / Mood / Quality)严格补齐五要素并引导编写与单变量迭代 AI 生图提示词，确认后可派遣子代理直接实现 | 可直接复制的生图 Prompt、五要素拆解、可选 Negative Prompt、迭代微调建议，或子代理生成的图像 |

<details>
<summary>使用示例</summary>

在支持 Skills 的 Agent 中，可以直接调用：

```text
$wangshuo 分析这个决策，区分事实、推论、风险和未知
```

```text
$hecaitou 把上述的日常小事写成一篇中文随笔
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
根据 v1.2.0 到当前的修改 $maintain-changelog
```

```text
$review-chinese-writing 审查刚才编辑的文章
```

```text
$image-prompt
```

```text
$image-prompt 帮我写一张雨夜东京街头电影感人像的生图提示词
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
claude plugin install gwyn-space-skills-creative@gwyn-space
```

安装或更新插件后，新建会话以加载最新的 skill。

> 使用 Claude Code 的插件形式，单纯是为了在 npx skills 安装的时候能提供分类信息。
>
> 实际上 Codex 已经可以识别 Claude Code 格式声明的 GitHub 仓库，所以也可以直接在 Codex 中以 plugin 的方式添加本仓库。

### 补充说明

- `hecaitou` 与 `wangshuo` 是使用 [distilly](https://github.com/titanwings/distilly) 从公开材料中提炼的写作和分析方法。输出具有一定启发性，但与本人仍有不少差别，感兴趣的可以阅读他们的文章，再用相同的话题提问 AI。
- `maintain-changelog` 参考 [keep a changelog](https://keepachangelog.com/en/1.1.0/) 中的编写规则。
- `scan-codebase` 参考 [The Git Commands I Run Before Reading Any Code](https://piechowski.io/post/git-commands-before-reading-code/) 中提到的 git 命令，适合接手新代码库时运行，了解仓库现状。
- `how` 与 `why` 参考 [poteto](https://x.com/poteto) 为 Cursor 创建的 [pstack](https://github.com/cursor/plugins/tree/main/pstack) 中的 `how` 与 `why`；`how` 的视觉表达规范同时参考了 [humanlayer/skills](https://github.com/humanlayer/skills) 中的 `show-me`。
- `image-prompt` 提炼自 MagicShot 的 [How to Write AI Image Prompts That Actually Work (2026 Guide)](https://magicshot.ai/blog/ai-image-prompt-writing-guide) 中的 5-Part Prompt Formula 与风格修饰词规范。

### 已归档

- 根据 Git 记录编写中文日报、周报或工作总结。[`daily-weekly-reporting`](archive/skills/daily-weekly-reporting/SKILL.archived.md)
- 通过本地 `codex exec` 将代码审查、实现、重构、调试和技术验证交给 Codex。[`delegate-codex`](archive/skills/delegate-codex/SKILL.archived.md)
- 统一维护 Pi 子代理角色路由表：在 Pi 中获得委派授权后通过 `pi-subagents` 路由全部角色，在 Codex / Antigravity / Claude Code 等宿主中按需将执行类角色派发给本地 `pi` CLI。[`pi-subagent-routing`](archive/skills/pi-subagent-routing/SKILL.archived.md)

## Rules

| 规则 | 说明 |
| --- | --- |
| [`text-output.md`](rules/text-output.md) | 统一 Agent 回复、评论和长文的信息取舍、叙述顺序与语言表达 |
| [`markdown-references-and-images.md`](rules/markdown-references-and-images.md) | 按项目安装，统一 Markdown 笔记的来源脚注、`References` 条目和图片路径 |

### 已归档

- 检查与维护代码注释的规则。[`code-comments.md`](archive/rules/code-comments.md)
- 按角色路由并通过 `pi` CLI 执行子代理委派的策略。[`pi-delegation.md`](archive/rules/pi-delegation.md)

## Scripts

[`scripts/`](scripts/) 下包含 Ubuntu 配置脚本、`gwyn` 启动器和状态栏脚本。

| 脚本 | 运行环境 | 说明 |
| --- | --- | --- |
| [`setup-ubuntu.sh`](scripts/setup-ubuntu.sh) | Ubuntu（原生 / WSL） | 交互选择 Zsh（默认）或 Bash，按固定清单安装开发环境；完整备份后替换所选 Shell 配置并切换登录 Shell。[使用说明](docs/setup-ubuntu/README.md) |
| [`gwyn.sh`](scripts/gwyn.sh) | macOS / Linux（需 Bash 5.x+） | 更新 Skills、已支持的 Agent（含插件/扩展）和 Homebrew 包。传入 `tool` 打开 TUI，管理 Skills、Rules、Agent、Statusline 和 Codex Pets |

### GWYN TOOL

<table>
  <tr>
    <td><img src="assets/gwyn-tool.png" alt="gwyn-tool" ></td>
    <td><img src="assets/gwyn-tool-skill.png" alt="gwyn-tool-skill" ></td>
  </tr>
</table>

`gwyn tool` 用于管理我个人常用的 Skills、Rules、Agent、Statusline 和 [Codex Pets](https://github.com/gwyntoria/bestiary)。配置菜单需要 Python 3.11 或更高版本。在仓库中运行 `bash scripts/gwyn.sh tool` 或 `python3 scripts/gwyn-tool/main.py` 即可打开配置菜单。

用以下命令将脚本安装到 `~/.local/bin/gwyn`：

```bash
curl -fsSL https://raw.githubusercontent.com/gwyntoria/skills/refs/heads/main/scripts/gwyn.sh | bash -s -- install
```

安装后，运行 `gwyn tool` 打开配置菜单，运行 `gwyn update` 更新启动器，直接运行 `gwyn` 更新已安装的 Skills、受支持的 Agent、Homebrew 包。

或者直接运行如下命令直接进入 Gwyn Tool TUI：

```bash
curl -fsSL https://raw.githubusercontent.com/gwyntoria/skills/refs/heads/main/scripts/gwyn.sh | bash -s -- tool
```

### Ubuntu 配置

```bash
curl -fsSL https://raw.githubusercontent.com/gwyntoria/skills/refs/heads/main/scripts/setup-ubuntu.sh | bash
```

### Statusline

[`scripts/statusline/`](scripts/statusline/) 下提供各 Agent 的状态栏脚本，也可通过 `gwyn tool` 安装与管理。

| 脚本 | 适用 Agent | 说明 |
| --- | --- | --- |
| [`statusline.sh`](scripts/statusline/claude/statusline.sh) | Claude Code | 状态栏脚本 |
| [`powerline.py`](scripts/statusline/antigravity/powerline.py) | Antigravity CLI (`agy`) | Powerline 风格状态栏脚本（Catppuccin Mocha 配色，需 Nerd Font） |
| [`matrix.py`](scripts/statusline/antigravity/matrix.py) | Antigravity CLI (`agy`) | 框线分栏矩阵风格状态栏脚本（Bento 网格，无需 Nerd Font） |
| [`powerline.ts`](scripts/statusline/pi/powerline.ts) | Pi Coding Agent | Powerline 风格状态栏脚本（同 Antigravity `powerline.py` 配色，需 Nerd Font） |
| [`matrix.ts`](scripts/statusline/pi/matrix.ts) | Pi Coding Agent | 框线分栏矩阵风格状态栏脚本（Bento 网格，无需 Nerd Font） |

## License

本项目采用 [MIT License](LICENSE)。
