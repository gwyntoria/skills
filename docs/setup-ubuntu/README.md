# setup-ubuntu.sh 重写规格

[重写规格与验收标准](https://github.com/gwyntoria/skills/issues/17)已确认，尚未实现。当前脚本按 [ADR 0001](adr/0001-backup-shell-config-before-writing.md) 合并托管块，重写版按 [ADR 0002](adr/0002-replace-selected-shell-config.md) 备份后完整替换所选 Shell 的配置。

## 运行与确认

从零编写单文件 Bash 脚本。软件清单、插件清单和版本常量集中在文件开头，Bash 和 Zsh 分别使用 heredoc 模板。运行时不依赖旧脚本、仓库文件或源码归档。

支持 Ubuntu 22.04 及以上的 Desktop、Server 和 WSL，架构为 amd64、arm64。普通用户在交互终端本地执行或通过 `curl | bash` 运行，需要提权时调用 sudo。环境不符立即退出。无参数进入安装，`--help` 仅显示帮助。无需组件菜单、静默模式、版本覆盖、强制覆盖或卸载入口。

数字菜单提供 1 Zsh（默认）和 2 Bash。展示系统、架构、运行环境、用户、安装清单、目标文件和登录 Shell 变更，明确告知原配置将完整备份并覆盖。确认默认否，支持 Ctrl+C。确认前不安装或写入。

## 固定安装清单

| 来源 | 软件 |
| --- | --- |
| APT 基础包 | git、curl、ca-certificates、build-essential、make、cmake、clang-format、procps、file、unzip、7zip |
| APT 按所选 Shell 安装 | Zsh 选 zsh，Bash 选 bash-completion |
| Homebrew | direnv、jq、ripgrep、fd、shellcheck、eza、lazygit、shfmt、fzf、zoxide、starship、uv、node@24（含 npm） |
| uv | Python 3.14，保留系统 Python 和 `/usr/bin/python3` |
| GitHub，仅 Zsh | Oh My Zsh、zsh-autosuggestions、zsh-syntax-highlighting |

按环境检查、APT 基础包、Homebrew、CLI 工具、开发运行时、所选 Shell 与插件、写入配置、切换登录 Shell 的顺序显示阶段。支持 `NO_COLOR`，保留底层报错，指明失败组件。不安装 wget、net-tools、textlint 及其规则包。

已有普通 CLI 即使来自其他来源也跳过。复用已有框架和插件，不主动升级或卸载。其他版本 Node.js 可共存，仍需 Homebrew node@24 并优先使用其 PATH。保留 nvm、pyenv 和旧 npm 配置，不迁移或主动初始化。Bash 模式跳过全部 Zsh 专属组件。

## 配置内容

两种 Shell 都初始化 Homebrew，将 `~/.local/bin` 和 node@24 的 bin 目录加入 PATH，使用 uv 管理的 Python 3.14。按命令可用性加载 Starship、zoxide、direnv 和 fzf 快捷键与模糊搜索。保留 cd，使用 z 和 zi 跳转。历史记录保存 50,000 条，忽略连续重复命令。仅在 Windows Terminal 下的 WSL 中同步工作目录。

| 别名 | 命令 |
| --- | --- |
| ls | `eza --group-directories-first --icons=auto` |
| ll | `eza -l --git --group-directories-first --icons=auto` |
| la | `eza -la --git --group-directories-first --icons=auto` |
| lt | `eza --tree --level=2 --icons=auto` |
| ..、...、.... | `cd ..`、`cd ../..`、`cd ../../..` |
| grep | `grep --color=auto` |
| lg | `lazygit` |
| mk | `make -j$(nproc)` |
| mc | `make clean` |

**Zsh** 使用 Oh My Zsh，设置 `ZSH_THEME=""`，禁用自动更新，启用大小写不敏感补全、跨终端历史共享与去重。依次加载 git、copypath、extract、fzf、zsh-autosuggestions、zsh-syntax-highlighting。仅由插件初始化 fzf，zoxide 取代 z 插件。

**Bash** 保留非交互式提前返回，启用 bash-completion、大小写不敏感补全、上下键按前缀搜索历史、窗口尺寸自动更新和历史追加写入。

末尾按存在性加载所选 Shell 的 `~/.zshrc.local` 或 `~/.bashrc.local`，不创建或改写它。安装程序也不得自行改写启动文件。保留另一种 Shell 的配置、Fish 配置、`.profile`、`.zprofile`、`.bash_profile`、`.inputrc`、`.npmrc` 和 Starship 配置。

## 写入与验收

| 场景 | 预期行为 |
| --- | --- |
| 环境、软件或插件安装失败 | 立即停止，保留已装软件，不写配置或切换登录 Shell |
| 目标为软链接 | 拒绝覆盖，保留链接及指向的文件 |
| 生成新配置 | 只处理所选的 `~/.zshrc` 或 `~/.bashrc`，在同目录生成临时文件，以 `zsh -n` 或 `bash -n` 检查，不解析、合并或注入旧托管块 |
| 原文件不存在 | 校验通过后直接创建，不备份 |
| 内容相同 | 跳过备份和写入，仍检查登录 Shell |
| 内容不同 | 完整备份为同目录的 `<文件名>.bak-YYYYMMDD-HHMMSS`，不覆盖或清理历史备份，再用 mv 原子替换 |
| 校验或备份失败 | 原文件不变，停止，不执行 chsh |
| 配置成功 | 仅在登录 Shell 不同时执行 chsh。失败则保留新配置并打印手动切换命令 |
| 执行结束 | 显示结果、配置路径、可用的备份路径与恢复命令、原登录 Shell 恢复命令和立即启用命令。当前终端不自动 source 或 exec |
