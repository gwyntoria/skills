# Ubuntu 开发环境安装器

`scripts/setup-ubuntu.sh` 是 Ubuntu 22.04 及以上 Desktop、Server 和 WSL 的单文件交互安装器，支持 amd64、arm64。脚本不依赖仓库内其他文件或源码归档；配置写入采用 [ADR 0002](adr/0002-replace-selected-shell-config.md) 的完整替换策略。

## 运行

本地执行：

```bash
bash scripts/setup-ubuntu.sh
```

管道执行：

```bash
curl -fsSL https://raw.githubusercontent.com/gwyntoria/skills/refs/heads/main/scripts/setup-ubuntu.sh | bash
```

`--help` 只显示帮助且不需要交互终端；无参数进入安装，其他参数报错退出。安装需要交互终端，使用有 sudo 权限的普通用户运行；`NO_COLOR` 可禁用颜色。不提供组件多选、静默安装、版本覆盖、强制覆盖或卸载入口。

## 交互与安装清单

数字菜单提供 `1) Zsh（默认）` 和 `2) Bash`。确认前展示系统、架构、运行环境、用户、固定清单、配置目标、完整覆盖与备份提示以及登录 Shell 变更；默认拒绝，确认前不安装软件、不写入配置。

| 来源 | 固定清单 |
| --- | --- |
| APT 基础包 | `git`、`curl`、`ca-certificates`、`build-essential`、`make`、`cmake`、`clang-format`、`procps`、`file`、`unzip`、`7zip` |
| APT Shell 包 | Zsh 选 `zsh`；Bash 选 `bash-completion` |
| Homebrew CLI | `direnv`、`jq`、`ripgrep`、`fd`、`shellcheck`、`eza`、`lazygit`、`shfmt`、`fzf`、`zoxide`、`starship`、`uv` |
| 开发运行时 | Homebrew node@24（含 npm）；uv 管理的 Python 3.14 |
| GitHub，仅 Zsh | Oh My Zsh、zsh-autosuggestions、zsh-syntax-highlighting |

安装依次显示环境检查、APT 基础包、Homebrew、CLI 工具、开发运行时、所选 Shell 与插件、写入配置、切换登录 Shell 八个阶段。任一阶段失败立即停止，保留已安装的软件；写入配置前的失败不写入配置也不切换登录 Shell，登录 Shell 切换失败则保留新配置并打印手动切换命令。已有普通 CLI（来源不限）、Oh My Zsh 和插件会复用，不主动升级；其他版本 Node.js 不能替代 Homebrew node@24；系统 Python、其他 Node.js、nvm、pyenv 和旧 npm 配置保持原样。

## 生成的配置

Zsh 使用 Oh My Zsh，设置空主题并禁用自动更新，按顺序加载 git、copypath、extract、fzf、zsh-autosuggestions、zsh-syntax-highlighting。Bash 在非交互模式提前返回，启用 bash-completion。

两种 Shell 都初始化 Homebrew，将 `~/.local/bin`、node@24 的 bin 目录和 uv 管理的 Python 3.14 加入 PATH，按命令可用性初始化 Starship、zoxide、direnv 和 fzf 快捷键与模糊搜索。保留 `cd`，由 zoxide 提供 `z` 和 `zi`。历史上限为 50,000 条并忽略连续重复；仅在 WSL 的 Windows Terminal 会话中启用当前目录同步。

| 别名 | 行为 |
| --- | --- |
| ls | `eza -la --git --time-style=long-iso --group-directories-first --icons=auto` |
| la | `eza -laG --git --time-style=long-iso --group-directories-first --icons=auto` |
| lt | `eza --tree --level=2 --git-ignore --group-directories-first --icons=auto` |
| ..、...、.... | `cd ..`、`cd ../..`、`cd ../../..` |
| grep | `grep --color=auto` |
| lg | `lazygit` |
| mk | `make -j$(nproc)` |
| mc | `make clean` |

配置末尾按存在性加载 `~/.zshrc.local` 或 `~/.bashrc.local`。安装器不创建或改写这两个文件，也不改动另一 Shell 的启动文件、Fish、`.profile`、`.zprofile`、`.bash_profile`、`.inputrc`、`.npmrc` 或 Starship 配置。

## 配置替换与恢复

安装器只处理所选 Shell 的 `~/.zshrc` 或 `~/.bashrc`：

- 目标为软链接或非普通文件时拒绝覆盖。
- 新模板在目标同目录暂存，并通过 `zsh -n` 或 `bash -n` 校验。
- 原文件不存在时直接创建；内容相同时跳过写入和备份，但仍检查登录 Shell。
- 内容不同时先在同目录保存完整备份 `<文件名>.bak-YYYYMMDD-HHMMSS`，再用 `mv` 原子替换；已有备份不覆盖、不自动清理。
- 写入成功或内容相同时，仅当登录 Shell 不同才执行 `chsh`；切换失败保留新配置并打印手动切换命令。

完整替换不会合并旧配置。旧文件中的个人别名、环境变量和加载命令只保留在备份中；需要长期保留的内容请手动复制到 `~/.zshrc.local` 或 `~/.bashrc.local`，这两个文件会在每个新 Shell 的最后加载。

配置恢复与登录 Shell 恢复相互独立。安装结束会打印实际备份路径、恢复配置命令、原登录 Shell 恢复命令以及立即启用命令；脚本不会自动加载新配置或替换当前进程。

```bash
# 恢复配置（使用安装结束时打印的备份路径）
cp -p -- ~/.zshrc.bak-YYYYMMDD-HHMMSS ~/.zshrc

# 恢复安装前的登录 Shell（使用结束时打印的命令）
chsh -s /bin/bash "$USER"
```
