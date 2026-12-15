#!/usr/bin/env bash

set -Eeuo pipefail

# ============================================================
# Ubuntu Development Environment (native and WSL)
#
# Usage:
#   ./setup-ubuntu.sh          Install interactively
#   ./setup-ubuntu.sh --help   Show help
#
# Fixed inventory for Ubuntu 22.04+, amd64/arm64, Zsh (default) or Bash.
# ============================================================

PROGRAM_NAME="setup-ubuntu.sh"
SCRIPT_PATH=""
SETUP_URL="https://raw.githubusercontent.com/gwyntoria/skills/refs/heads/main/scripts/setup-ubuntu.sh"
if [ -n "${BASH_SOURCE[0]:-}" ]; then
    SCRIPT_PATH="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/${BASH_SOURCE[0]##*/}"
    PROGRAM_NAME="${SCRIPT_PATH##*/}"
fi

MIN_UBUNTU_MAJOR=22
MIN_UBUNTU_MINOR=4
PYTHON_VERSION="3.14"
NODE_VERSION="24"
NODE_FORMULA="node@${NODE_VERSION}"
HOMEBREW_PREFIX="/home/linuxbrew/.linuxbrew"
HOMEBREW_BIN="${HOMEBREW_PREFIX}/bin/brew"
HOMEBREW_INSTALL_URL="https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh"
OH_MY_ZSH_REPO="https://github.com/ohmyzsh/ohmyzsh.git"
ZSH_AUTOSUGGESTIONS_REPO="https://github.com/zsh-users/zsh-autosuggestions.git"
ZSH_SYNTAX_HIGHLIGHTING_REPO="https://github.com/zsh-users/zsh-syntax-highlighting.git"

APT_BASE_PACKAGES=(
    git
    curl
    ca-certificates
    build-essential
    make
    cmake
    clang-format
    procps
    file
    unzip
    7zip
)

# Homebrew CLI formulae and the command each must provide.
BREW_CLI_FORMULAE=(
    direnv
    jq
    ripgrep
    fd
    shellcheck
    eza
    lazygit
    shfmt
    fzf
    zoxide
    starship
    uv
)
BREW_CLI_COMMANDS=(
    direnv
    jq
    rg
    fd
    shellcheck
    eza
    lazygit
    shfmt
    fzf
    zoxide
    starship
    uv
)

EXTERNAL_ZSH_PLUGINS=(
    zsh-autosuggestions
    zsh-syntax-highlighting
)

RESET=""
CYAN=""
GREEN=""
RED=""
YELLOW=""

IS_WSL=0
UBUNTU_PRETTY=""
UBUNTU_VERSION_ID=""
CPU_ARCH=""
CPU_ARCH_RAW=""
ACCOUNT_NAME=""
ORIGINAL_SHELL=""
ORIGINAL_UID=""
APT_COMMAND=""

SHELL_NAME="zsh"
SHELL_LABEL="Zsh"
SHELL_PATH=""
SHELL_RC=""
STATE_DIR=""
INSTALL_STARTED=0
CONFIG_ACTION=""
CONFIG_BACKUP=""
CONFIG_PATH=""

# Per-stage globals used inside the stage subshell.
CURRENT_STAGE=""
CURRENT_COMPONENT=""
STAGE_TMP_FILE=""
RENDERED_LINE=""
QUOTED_BREW_BIN=""
QUOTED_NODE_BIN=""
QUOTED_UV_PYTHON_BIN=""

# ------------------------------------------------------------
# Helpers
# ------------------------------------------------------------

command_exists() {
    command -v "$1" >/dev/null 2>&1
}

init_colors() {
    RESET="" CYAN="" GREEN="" RED="" YELLOW=""
    local colors=0
    if [ -t 1 ] && [ -z "${NO_COLOR+x}" ] && [ "${TERM:-dumb}" != dumb ]; then
        if colors=$(tput colors 2>/dev/null) && [[ "$colors" =~ ^[0-9]+$ ]] && [ "$colors" -ge 8 ]; then
            RESET=$'\e[0m'
            CYAN=$'\e[36m'
            GREEN=$'\e[32m'
            RED=$'\e[31m'
            YELLOW=$'\e[33m'
        fi
    fi
}

usage() {
    cat <<EOF
用法：${PROGRAM_NAME}
      ${PROGRAM_NAME} --help

交互式 Ubuntu 开发环境安装器。无参数进入安装；--help 只显示本帮助；其他参数报错退出。

支持环境
  Ubuntu 22.04 及以上 Desktop、Server 或 WSL；架构 amd64、arm64。
  请使用有 sudo 权限的普通用户在交互终端运行。
  本地执行：bash setup-ubuntu.sh
  管道执行：curl -fsSL ${SETUP_URL} | bash

交互流程
  数字菜单选择 1) Zsh（默认）或 2) Bash，确认前显示安装清单、配置目标、覆盖提示和登录 Shell 变更。
  默认拒绝；确认前不安装软件、不写入配置、不切换登录 Shell。

固定清单
  APT 基础包：${APT_BASE_PACKAGES[*]}
  APT Shell 包：Zsh 选择 zsh；Bash 选择 bash-completion
  Homebrew CLI：${BREW_CLI_FORMULAE[*]}
  开发运行时：Homebrew ${NODE_FORMULA}（含 npm）；uv 管理的 Python ${PYTHON_VERSION}
  Zsh 专属：GitHub 上的 Oh My Zsh、zsh-autosuggestions、zsh-syntax-highlighting
  已有普通 CLI、Oh My Zsh 和插件会复用，不主动升级；其他版本 Node.js 与系统 Python 保持共存。

配置文件影响
  仅处理所选 Shell 的 ~/.zshrc 或 ~/.bashrc，不合并旧内容，也不改写 Fish、其他 Shell 启动文件、
  .profile、.zprofile、.bash_profile、.inputrc、.npmrc 或 Starship 配置。
  目标为软链接时拒绝覆盖。内容变化时先在同目录备份为 <文件名>.bak-YYYYMMDD-HHMMSS，
  已有备份永不覆盖或自动清理；原文件不存在时直接创建；内容相同时跳过写入和备份。
  生成的配置末尾按存在性加载 ~/.zshrc.local 或 ~/.bashrc.local，但不会创建或改写它们。
  需要保留的个人设置请放入对应的 .local 文件，或从打印的时间戳备份中手动迁移。

登录 Shell
  写入成功或内容相同时，仅在当前登录 Shell 不同时执行 chsh。
  切换失败会保留新配置并打印手动 chsh 命令；配置恢复与登录 Shell 恢复分别打印。
  脚本不会自动加载新配置或替换当前终端进程；结束时打印立即启用命令。

其他
  NO_COLOR 可禁用颜色；不提供组件多选、静默安装、版本覆盖、强制覆盖或卸载入口。
EOF
}

parse_args() {
    if [ "$#" -eq 0 ]; then
        return 0
    fi
    if [ "$#" -eq 1 ] && [ "$1" = "--help" ]; then
        usage
        exit 0
    fi
    printf '错误：未知参数：%s\n\n' "$*" >&2
    usage >&2
    exit 2
}

require_safe_home() {
    if [ -z "${HOME:-}" ] || [ "$HOME" = "/" ]; then
        printf '错误：HOME 为空或指向不安全的位置，未执行安装。\n' >&2
        return 1
    fi
    case "$HOME" in
    /*) ;;
    *)
        printf '错误：HOME 必须是绝对路径，未执行安装。\n' >&2
        return 1
        ;;
    esac
}

is_interactive_terminal() {
    [ -t 1 ] || return 1
    { exec 3<>/dev/tty; } 2>/dev/null || return 1
    exec 3<&- 3>&-
    return 0
}

read_tty() {
    local prompt="$1"
    local result_var="$2"
    local value=""
    printf '%s' "$prompt"
    if ! IFS= read -r value </dev/tty; then
        return 1
    fi
    printf -v "$result_var" '%s' "$value"
}

state_write() {
    local key="$1"
    local value="$2"
    printf '%s\n' "$value" >"$STATE_DIR/$key"
}

state_read() {
    local key="$1"
    local value=""
    if [ -r "$STATE_DIR/$key" ]; then
        value="$(<"$STATE_DIR/$key")"
    fi
    printf '%s' "$value"
}

shell_quote() {
    local value="$1"
    printf "'%s'" "${value//\'/\'\\\'\'}"
}

canonical_shell_path() {
    local path="$1"
    if [ -n "$path" ] && command_exists readlink; then
        readlink -f -- "$path" 2>/dev/null || printf '%s' "$path"
    else
        printf '%s' "$path"
    fi
}

planned_shell_path() {
    local shell_name="$1"
    local resolved=""
    if resolved=$(type -P "$shell_name" 2>/dev/null); then
        printf '%s' "$resolved"
    else
        printf '/usr/bin/%s' "$shell_name"
    fi
}

on_interrupt() {
    trap - INT
    if [ "$INSTALL_STARTED" -eq 0 ]; then
        printf '\n已取消，未执行安装或写入。\n' >&2
    else
        printf '\n安装已中断；已安装的软件和已完成步骤保留，脚本不会自动回滚。\n' >&2
    fi
    exit 130
}

cleanup() {
    local rc=$?
    if [ -n "$STATE_DIR" ] && [ -d "$STATE_DIR" ]; then
        rm -rf -- "$STATE_DIR"
    fi
    return "$rc"
}

# ------------------------------------------------------------
# Environment check
# ------------------------------------------------------------

read_os_release() {
    local key value
    local os_id=""
    UBUNTU_PRETTY=""
    UBUNTU_VERSION_ID=""
    if [ ! -r /etc/os-release ]; then
        return 1
    fi
    while IFS='=' read -r key value || [ -n "$key" ]; do
        value=${value%\"}
        value=${value#\"}
        value=${value%\'}
        value=${value#\'}
        case "$key" in
        ID) os_id="$value" ;;
        VERSION_ID) UBUNTU_VERSION_ID="$value" ;;
        PRETTY_NAME) UBUNTU_PRETTY="$value" ;;
        esac
    done </etc/os-release
    [ "$os_id" = "ubuntu" ]
}

check_environment() {
    local uname_s uname_m uname_r entry
    local major minor
    local -a fields=()

    uname_s=$(uname -s) || return 1
    if [ "$uname_s" != "Linux" ]; then
        printf '错误：仅支持 Ubuntu（原生或 WSL），当前内核：%s。\n' "$uname_s" >&2
        return 1
    fi

    if ! read_os_release; then
        printf '错误：仅支持 Ubuntu 22.04 及以上版本（当前系统：%s）。\n' "${UBUNTU_PRETTY:-未知}" >&2
        return 1
    fi
    if [ -z "$UBUNTU_PRETTY" ]; then
        UBUNTU_PRETTY="Ubuntu $UBUNTU_VERSION_ID"
    fi
    if ! [[ "$UBUNTU_VERSION_ID" =~ ^([0-9]+)\.([0-9]+) ]]; then
        printf '错误：无法识别 Ubuntu 版本：%s。\n' "${UBUNTU_VERSION_ID:-未知}" >&2
        return 1
    fi
    major=${BASH_REMATCH[1]}
    minor=${BASH_REMATCH[2]}
    if [ "$((10#$major))" -lt "$MIN_UBUNTU_MAJOR" ] ||
        { [ "$((10#$major))" -eq "$MIN_UBUNTU_MAJOR" ] && [ "$((10#$minor))" -lt "$MIN_UBUNTU_MINOR" ]; }; then
        printf '错误：需要 Ubuntu 22.04 及以上版本，当前系统：%s。\n' "$UBUNTU_PRETTY" >&2
        return 1
    fi

    uname_r=$(uname -r) || return 1
    case "${uname_r,,}" in
    *microsoft*) IS_WSL=1 ;;
    *) IS_WSL=0 ;;
    esac

    uname_m=$(uname -m) || return 1
    CPU_ARCH_RAW="$uname_m"
    case "$uname_m" in
    x86_64) CPU_ARCH="amd64" ;;
    aarch64 | arm64) CPU_ARCH="arm64" ;;
    *)
        printf '错误：不支持架构 %s，仅支持 amd64 和 arm64。\n' "$uname_m" >&2
        return 1
        ;;
    esac

    ORIGINAL_UID=$(id -u) || return 1
    if [ "$ORIGINAL_UID" -eq 0 ]; then
        printf '错误：请使用有 sudo 权限的普通用户运行，不要使用 root 或 sudo bash。\n' >&2
        return 1
    fi

    entry=""
    if entry=$(getent passwd "$ORIGINAL_UID" 2>/dev/null) && [ -n "$entry" ]; then
        IFS=: read -r -a fields <<<"$entry"
        if [ "${#fields[@]}" -eq 7 ]; then
            ACCOUNT_NAME="${fields[0]}"
            ORIGINAL_SHELL="${fields[6]}"
        fi
    fi
    if [ -z "$ACCOUNT_NAME" ]; then
        ACCOUNT_NAME=$(id -un) || return 1
    fi
    if [ -z "$ORIGINAL_SHELL" ]; then
        ORIGINAL_SHELL="${SHELL:-}"
    fi
    if [ -z "$ACCOUNT_NAME" ] || [ -z "$ORIGINAL_SHELL" ]; then
        printf '错误：无法读取当前账号或登录 Shell，未执行安装。\n' >&2
        return 1
    fi

    if ! command_exists sudo; then
        printf '错误：未找到 sudo，无法在需要时安装系统软件包。\n' >&2
        return 1
    fi

    if command_exists apt-get; then
        APT_COMMAND="apt-get"
    elif command_exists apt; then
        APT_COMMAND="apt"
    else
        printf '错误：未找到 apt-get 或 apt，未执行安装。\n' >&2
        return 1
    fi

    printf '系统：%s\n' "$UBUNTU_PRETTY"
    printf '架构：%s（%s）\n' "$CPU_ARCH" "$CPU_ARCH_RAW"
    if [ "$IS_WSL" -eq 1 ]; then
        printf '运行环境：WSL\n'
    else
        printf '运行环境：Ubuntu（原生）\n'
    fi
    printf '用户：%s\n' "$ACCOUNT_NAME"
    printf '当前登录 Shell：%s\n' "$ORIGINAL_SHELL"
    return 0
}

# ------------------------------------------------------------
# Interactive selection and confirmation
# ------------------------------------------------------------

choose_shell() {
    local choice=""
    while :; do
        printf '\n请选择要配置的 Shell：\n'
        printf '  1) Zsh（默认）\n'
        printf '  2) Bash\n'
        if ! read_tty '选择 [1]: ' choice; then
            printf '\n已取消，未执行安装或写入。\n'
            return 1
        fi
        case "$choice" in
        "" | 1)
            SHELL_NAME="zsh"
            SHELL_LABEL="Zsh"
            return 0
            ;;
        2)
            SHELL_NAME="bash"
            SHELL_LABEL="Bash"
            return 0
            ;;
        *)
            printf '无效选择：%s。请输入 1 或 2。\n' "$choice"
            ;;
        esac
    done
}

print_plan() {
    local planned_shell="$1"
    local local_config="$SHELL_RC.local"
    local canonical_original canonical_planned

    canonical_original=$(canonical_shell_path "$ORIGINAL_SHELL")
    canonical_planned=$(canonical_shell_path "$planned_shell")

    printf '\n安装计划\n'
    printf '  目标 Shell：%s\n' "$SHELL_LABEL"
    printf '  配置文件：%s\n' "$SHELL_RC"
    if [ -L "$SHELL_RC" ]; then
        printf '  覆盖警告：目标文件是符号链接，写入阶段将拒绝覆盖并停止。\n'
    elif [ -f "$SHELL_RC" ]; then
        printf '  覆盖警告：将先完整备份现有配置，再用新模板完整覆盖，不合并原有内容。\n'
    else
        printf '  配置文件不存在：校验通过后将直接创建。\n'
    fi
    printf '  写入规则：内容变化时先完整备份为 %s.bak-YYYYMMDD-HHMMSS；原文件不存在则直接创建；内容相同则跳过备份和写入。\n' "$SHELL_RC"
    printf '  个人设置：末尾按存在性加载 %s，不会创建或改写该文件。\n' "$local_config"

    if [ "$canonical_original" = "$canonical_planned" ]; then
        printf '  登录 Shell：当前已是 %s，无需切换。\n' "$ORIGINAL_SHELL"
    else
        printf '  登录 Shell：%s -> %s（写入成功后执行 chsh）。\n' "$ORIGINAL_SHELL" "$planned_shell"
    fi

    printf '\n安装清单（固定，不提供组件或版本选择）：\n'
    printf '  APT 基础包：%s\n' "${APT_BASE_PACKAGES[*]}"
    if [ "$SHELL_NAME" = "zsh" ]; then
        printf '  APT Shell 包：zsh\n'
        printf '  Zsh 组件：Oh My Zsh、zsh-autosuggestions、zsh-syntax-highlighting\n'
    else
        printf '  APT Shell 包：bash-completion\n'
        printf '  Zsh 组件：跳过（选择 Bash 时不安装）\n'
    fi
    printf '  Homebrew CLI：%s\n' "${BREW_CLI_FORMULAE[*]}"
    printf '  开发运行时：Homebrew %s（含 npm）、uv Python %s\n' "$NODE_FORMULA" "$PYTHON_VERSION"
    printf '  已安装的普通 CLI、Shell 框架与插件将复用，不主动升级；其他 Shell 配置、Fish、.profile、\n'
    printf '  .zprofile、.bash_profile、.inputrc、.npmrc 和 Starship 配置保持不变。\n'
    printf '\n确认执行安装并写入配置？[y/N] '
}

confirm_install() {
    local answer=""
    if ! read_tty '' answer; then
        printf '\n已取消，未执行安装或写入。\n'
        return 1
    fi
    case "$answer" in
    y | Y) return 0 ;;
    *)
        printf '已取消，未执行安装或写入。\n'
        return 1
        ;;
    esac
}

# ------------------------------------------------------------
# Stage runner
# ------------------------------------------------------------

handle_stage_error() {
    local rc="$1"
    trap - ERR
    printf '%s错误：%s阶段失败，组件：%s（退出码 %s）。%s\n' \
        "$RED" "${CURRENT_STAGE:+$CURRENT_STAGE }" "${CURRENT_COMPONENT:-未知组件}" "$rc" "$RESET" >&2
    exit "$rc"
}

run_stage() {
    local number="$1"
    local label="$2"
    local stage_fn="$3"
    local rc=0

    printf '\n[%s/8] %s\n' "$number" "$label"
    (
        set -Eeuo pipefail
        CURRENT_STAGE="$label"
        CURRENT_COMPONENT="$label"
        STAGE_TMP_FILE=""
        trap 'handle_stage_error "$?"' ERR
        trap 'if [ -n "${STAGE_TMP_FILE:-}" ]; then rm -f -- "$STAGE_TMP_FILE"; fi' EXIT
        "$stage_fn"
    )
    rc=$?
    if [ "$rc" -ne 0 ]; then
        printf '%s阶段 [%s/8] %s 失败（退出码 %s）。%s\n' "$RED" "$number" "$label" "$rc" "$RESET" >&2
        return "$rc"
    fi
    printf '%s阶段 [%s/8] %s 完成。%s\n' "$GREEN" "$number" "$label" "$RESET"
    return 0
}

run_required_stage() {
    local rc=0
    set +e
    run_stage "$1" "$2" "$3"
    rc=$?
    set -e
    if [ "$rc" -ne 0 ]; then
        printf '\n%s安装已停止：阶段 [%s/8] %s 失败（退出码 %s）。已安装的软件保留，后续阶段不会执行。%s\n' \
            "$RED" "$1" "$2" "$rc" "$RESET" >&2
        exit "$rc"
    fi
}

# ------------------------------------------------------------
# Package and tool helpers
# ------------------------------------------------------------

package_installed() {
    local package="$1"
    local status=""
    if status=$(dpkg-query -W -f='${Status}' "$package" 2>/dev/null); then
        [ "$status" = "install ok installed" ]
        return $?
    fi
    return 1
}

ensure_apt_updated() {
    if [ -f "$STATE_DIR/apt_updated" ]; then
        return 0
    fi
    CURRENT_COMPONENT="${APT_COMMAND} update"
    sudo "$APT_COMMAND" update
    : >"$STATE_DIR/apt_updated"
}

zsh_plugin_installed() {
    local omz_dir="$1"
    local plugin="$2"
    [ -r "$omz_dir/custom/plugins/$plugin/$plugin.plugin.zsh" ] ||
        [ -r "$omz_dir/custom/plugins/$plugin/$plugin.zsh" ] ||
        [ -r "$omz_dir/plugins/$plugin/$plugin.plugin.zsh" ] ||
        [ -r "$omz_dir/plugins/$plugin/$plugin.zsh" ]
}

# ------------------------------------------------------------
# Installation stages
# ------------------------------------------------------------

stage_apt_packages() {
    CURRENT_STAGE="APT 基础包"
    CURRENT_COMPONENT="APT 基础包"
    local package
    local -a missing=()

    for package in "${APT_BASE_PACKAGES[@]}"; do
        if ! package_installed "$package"; then
            missing+=("$package")
        fi
    done

    if [ "${#missing[@]}" -eq 0 ]; then
        printf 'APT 基础包均已安装，跳过。\n'
        return 0
    fi

    printf '缺失的 APT 基础包：%s\n' "${missing[*]}"
    ensure_apt_updated
    CURRENT_COMPONENT="APT 基础包：${missing[*]}"
    sudo "$APT_COMMAND" install -y "${missing[@]}"

    for package in "${missing[@]}"; do
        if ! package_installed "$package"; then
            printf '错误：APT 包仍未安装：%s\n' "$package" >&2
            return 1
        fi
    done
    printf 'APT 基础包安装完成。\n'
}

stage_homebrew() {
    CURRENT_STAGE="Homebrew"
    CURRENT_COMPONENT="Homebrew"
    export HOMEBREW_NO_AUTO_UPDATE=1
    export HOMEBREW_NO_INSTALL_CLEANUP=1

    if ! command_exists brew; then
        if [ -x "$HOMEBREW_BIN" ]; then
            export PATH="${HOMEBREW_BIN%/*}:$PATH"
        else
            local installer="$STATE_DIR/homebrew-install.sh"
            CURRENT_COMPONENT="Homebrew 下载"
            curl -fsSL "$HOMEBREW_INSTALL_URL" -o "$installer"
            CURRENT_COMPONENT="Homebrew 安装"
            NONINTERACTIVE=1 /bin/bash "$installer"
            rm -f -- "$installer"
            export PATH="${HOMEBREW_BIN%/*}:$PATH"
        fi
    fi

    CURRENT_COMPONENT="Homebrew"
    local brew_path prefix config_brew
    if ! brew_path=$(type -P brew); then
        printf '错误：未找到可用的 brew 命令。\n' >&2
        return 1
    fi
    if ! prefix=$(brew --prefix) || [ -z "$prefix" ]; then
        printf '错误：无法获取 Homebrew 前缀。\n' >&2
        return 1
    fi
    case "$prefix" in
    /*) ;;
    *)
        printf '错误：Homebrew 前缀不是绝对路径：%s。\n' "$prefix" >&2
        return 1
        ;;
    esac
    if [ ! -d "$prefix" ]; then
        printf '错误：Homebrew 前缀目录不存在：%s。\n' "$prefix" >&2
        return 1
    fi

    export PATH="$prefix/bin:$prefix/sbin:$PATH"
    brew --version

    config_brew="$prefix/bin/brew"
    if [ ! -x "$config_brew" ]; then
        config_brew="$brew_path"
    fi
    state_write brew_bin "$config_brew"
    state_write brew_prefix "$prefix"
    printf 'Homebrew 就绪：%s\n' "$prefix"
}

stage_cli_tools() {
    CURRENT_STAGE="CLI 工具"
    CURRENT_COMPONENT="CLI 工具"
    export HOMEBREW_NO_AUTO_UPDATE=1
    export HOMEBREW_NO_INSTALL_CLEANUP=1

    local prefix
    prefix=$(state_read brew_prefix)
    if [ -z "$prefix" ]; then
        printf '错误：缺少 Homebrew 前缀，无法准备 CLI 工具。\n' >&2
        return 1
    fi
    export PATH="$prefix/bin:$prefix/sbin:$HOME/.local/bin:$PATH"

    local index formula command installed=0
    for index in "${!BREW_CLI_FORMULAE[@]}"; do
        formula="${BREW_CLI_FORMULAE[index]}"
        command="${BREW_CLI_COMMANDS[index]}"
        CURRENT_COMPONENT="$formula"
        if command_exists "$command"; then
            printf '复用已有 %s（%s）：%s\n' "$formula" "$command" "$(type -P "$command")"
            continue
        fi
        printf '安装 %s...\n' "$formula"
        brew install "$formula"
        if ! command_exists "$command"; then
            printf '错误：Homebrew 公式 %s 未提供命令 %s。\n' "$formula" "$command" >&2
            return 1
        fi
        installed=$((installed + 1))
    done

    if [ "$installed" -eq 0 ]; then
        printf '所需 CLI 工具均已可用，未安装新公式。\n'
    fi
}

stage_runtimes() {
    CURRENT_STAGE="开发运行时"
    CURRENT_COMPONENT="开发运行时"
    export HOMEBREW_NO_AUTO_UPDATE=1
    export HOMEBREW_NO_INSTALL_CLEANUP=1

    local prefix
    prefix=$(state_read brew_prefix)
    if [ -z "$prefix" ]; then
        printf '错误：缺少 Homebrew 前缀，无法准备运行时。\n' >&2
        return 1
    fi
    export PATH="$prefix/bin:$prefix/sbin:$HOME/.local/bin:$PATH"

    local node_bin node_version npm_version
    node_bin="$prefix/opt/${NODE_FORMULA}/bin"
    CURRENT_COMPONENT="$NODE_FORMULA"
    if [ -x "$node_bin/node" ]; then
        printf '复用已有 Homebrew %s：%s\n' "$NODE_FORMULA" "$node_bin"
    else
        printf '安装 Homebrew %s...\n' "$NODE_FORMULA"
        brew install "$NODE_FORMULA"
    fi
    if [ ! -x "$node_bin/node" ]; then
        printf '错误：Homebrew %s 未提供 %s/node。\n' "$NODE_FORMULA" "$node_bin" >&2
        return 1
    fi
    if [ ! -x "$node_bin/npm" ]; then
        printf '错误：Homebrew %s 未提供 npm。\n' "$NODE_FORMULA" >&2
        return 1
    fi

    export PATH="$node_bin:$PATH"
    CURRENT_COMPONENT="${NODE_FORMULA} node"
    node_version="$("$node_bin/node" --version)"
    case "$node_version" in
    "v${NODE_VERSION}."*) ;;
    *)
        printf '错误：%s/node 版本为 %s，预期主版本 %s。\n' "$node_bin" "$node_version" "$NODE_VERSION" >&2
        return 1
        ;;
    esac

    CURRENT_COMPONENT="${NODE_FORMULA} npm"
    npm_version="$("$node_bin/npm" --version)"
    if [ -z "$npm_version" ]; then
        printf '错误：无法读取 npm 版本。\n' >&2
        return 1
    fi
    state_write node_bin "$node_bin"
    printf 'Node.js %s 与 npm %s 就绪：%s\n' "$node_version" "$npm_version" "$node_bin"

    CURRENT_COMPONENT="uv Python ${PYTHON_VERSION}"
    local python_path=""
    if python_path=$(uv python find --managed-python --system "$PYTHON_VERSION" 2>/dev/null); then
        printf '复用已有 uv Python %s：%s\n' "$PYTHON_VERSION" "$python_path"
    else
        printf '安装 uv 管理的 Python %s...\n' "$PYTHON_VERSION"
        uv python install "$PYTHON_VERSION"
        if ! python_path=$(uv python find --managed-python --system "$PYTHON_VERSION"); then
            printf '错误：uv 未返回 Python %s 的路径。\n' "$PYTHON_VERSION" >&2
            return 1
        fi
    fi
    case "$python_path" in
    /*) ;;
    *)
        printf '错误：uv 返回的 Python 路径不是绝对路径：%s。\n' "$python_path" >&2
        return 1
        ;;
    esac
    if [ ! -x "$python_path" ]; then
        printf '错误：uv Python 可执行文件不存在：%s。\n' "$python_path" >&2
        return 1
    fi
    local python_version
    python_version="$("$python_path" --version)"
    case "$python_version" in
    *"Python ${PYTHON_VERSION}"*) ;;
    *)
        printf '错误：uv Python 版本为 %s，预期 %s。\n' "$python_version" "$PYTHON_VERSION" >&2
        return 1
        ;;
    esac
    local python_bin="${python_path%/*}"
    if [ ! -d "$python_bin" ]; then
        printf '错误：uv Python 目录不存在：%s。\n' "$python_bin" >&2
        return 1
    fi
    state_write uv_python_bin "$python_bin"
    printf 'uv Python 就绪：%s\n' "$python_path"
}

stage_bash_shell() {
    CURRENT_STAGE="所选 Shell 与插件"
    CURRENT_COMPONENT="Bash"
    local shell_path

    if ! command_exists bash; then
        printf '错误：未找到 bash。\n' >&2
        return 1
    fi

    if package_installed bash-completion; then
        printf '复用已有 bash-completion。\n'
    else
        ensure_apt_updated
        CURRENT_COMPONENT="bash-completion"
        sudo "$APT_COMMAND" install -y bash-completion
        if ! package_installed bash-completion; then
            printf '错误：bash-completion 仍未安装。\n' >&2
            return 1
        fi
    fi

    CURRENT_COMPONENT="Bash"
    if ! shell_path=$(type -P bash); then
        printf '错误：无法解析 bash 路径。\n' >&2
        return 1
    fi
    state_write shell_path "$shell_path"
    printf 'Bash 模式跳过 Oh My Zsh 和 Zsh 插件。\n'
}

stage_zsh_shell() {
    CURRENT_STAGE="所选 Shell 与插件"
    CURRENT_COMPONENT="zsh"
    local shell_path

    if command_exists zsh; then
        printf '复用已有 zsh：%s\n' "$(type -P zsh)"
    else
        ensure_apt_updated
        CURRENT_COMPONENT="zsh"
        sudo "$APT_COMMAND" install -y zsh
        if ! command_exists zsh; then
            printf '错误：zsh 安装后仍未找到命令。\n' >&2
            return 1
        fi
    fi
    if ! shell_path=$(type -P zsh); then
        printf '错误：无法解析 zsh 路径。\n' >&2
        return 1
    fi
    state_write shell_path "$shell_path"

    local omz_dir="$HOME/.oh-my-zsh"
    local custom_dir="$omz_dir/custom/plugins"
    CURRENT_COMPONENT="Oh My Zsh"
    if [ -s "$omz_dir/oh-my-zsh.sh" ]; then
        printf '复用已有 Oh My Zsh：%s\n' "$omz_dir"
    elif [ -e "$omz_dir" ]; then
        printf '错误：%s 已存在但缺少 oh-my-zsh.sh，拒绝覆盖。\n' "$omz_dir" >&2
        return 1
    else
        printf '安装 Oh My Zsh...\n'
        git clone --depth=1 "$OH_MY_ZSH_REPO" "$omz_dir"
        if [ ! -s "$omz_dir/oh-my-zsh.sh" ]; then
            printf '错误：Oh My Zsh 克隆后缺少 oh-my-zsh.sh。\n' >&2
            return 1
        fi
    fi

    local plugin plugin_dir repo
    for plugin in "${EXTERNAL_ZSH_PLUGINS[@]}"; do
        CURRENT_COMPONENT="$plugin"
        if zsh_plugin_installed "$omz_dir" "$plugin"; then
            printf '复用已有 Zsh 插件 %s。\n' "$plugin"
            continue
        fi
        plugin_dir="$custom_dir/$plugin"
        if [ -e "$plugin_dir" ]; then
            printf '错误：插件目录 %s 已存在但缺少插件文件，拒绝覆盖。\n' "$plugin_dir" >&2
            return 1
        fi
        case "$plugin" in
        zsh-autosuggestions) repo="$ZSH_AUTOSUGGESTIONS_REPO" ;;
        zsh-syntax-highlighting) repo="$ZSH_SYNTAX_HIGHLIGHTING_REPO" ;;
        *)
            printf '错误：未知 Zsh 插件：%s。\n' "$plugin" >&2
            return 1
            ;;
        esac
        mkdir -p -- "$custom_dir"
        printf '安装 Zsh 插件 %s...\n' "$plugin"
        git clone --depth=1 "$repo" "$plugin_dir"
        if ! zsh_plugin_installed "$omz_dir" "$plugin"; then
            printf '错误：Zsh 插件 %s 克隆后缺少插件文件。\n' "$plugin" >&2
            return 1
        fi
    done
}

stage_selected_shell() {
    CURRENT_STAGE="所选 Shell 与插件"
    if [ "$SHELL_NAME" = "zsh" ]; then
        stage_zsh_shell
    else
        stage_bash_shell
    fi
}

# ------------------------------------------------------------
# Configuration templates and writing
# ------------------------------------------------------------

emit_zsh_config() {
    cat <<'ZSH_TEMPLATE'
# Generated by setup-ubuntu.sh. Personal settings belong in ~/.zshrc.local.

if [ -x @@BREW_BIN@@ ]; then
    eval "$(@@BREW_BIN@@ shellenv zsh)"
elif command -v brew >/dev/null 2>&1; then
    eval "$(brew shellenv zsh)"
fi

typeset -U path PATH
_setup_ubuntu_prepend_path() {
    local dir="$1" remaining="$PATH" part new_path="$1"
    while [ -n "$remaining" ]; do
        case "$remaining" in
        *:*)
            part="${remaining%%:*}"
            remaining="${remaining#*:}"
            ;;
        *)
            part="$remaining"
            remaining=""
            ;;
        esac
        if [ "$part" != "$dir" ]; then
            new_path="$new_path:$part"
        fi
    done
    PATH="$new_path"
}
_setup_ubuntu_prepend_path "$HOME/.local/bin"
_setup_ubuntu_prepend_path @@UV_PYTHON_BIN@@
_setup_ubuntu_prepend_path @@NODE_BIN@@
unset -f _setup_ubuntu_prepend_path
export UV_PYTHON=@@PYTHON_VERSION@@

export ZSH="$HOME/.oh-my-zsh"
ZSH_THEME=""
DISABLE_AUTO_UPDATE=true
zstyle ':omz:update' mode disabled
plugins=(
    git
    copypath
    extract
    fzf
)
if [ -r "$ZSH/oh-my-zsh.sh" ]; then
    source "$ZSH/oh-my-zsh.sh"
fi
_setup_ubuntu_source_zsh_plugin() {
    local plugin="$1" suffix dir file
    for suffix in .plugin.zsh .zsh; do
        for dir in "${ZSH_CUSTOM:-$ZSH/custom}/plugins/$plugin" "$ZSH/plugins/$plugin"; do
            file="$dir/$plugin$suffix"
            if [ -r "$file" ]; then
                source "$file"
                return 0
            fi
        done
    done
    return 0
}
for _setup_ubuntu_plugin in zsh-autosuggestions zsh-syntax-highlighting; do
    _setup_ubuntu_source_zsh_plugin "$_setup_ubuntu_plugin"
done
unset -f _setup_ubuntu_source_zsh_plugin
unset _setup_ubuntu_plugin
zstyle ':completion:*' matcher-list 'm:{a-zA-Z}={A-Za-z}'

HISTSIZE=50000
SAVEHIST=50000
HISTFILE="$HOME/.zsh_history"
setopt SHARE_HISTORY
setopt HIST_IGNORE_DUPS
setopt HIST_IGNORE_ALL_DUPS

if command -v direnv >/dev/null 2>&1; then
    eval "$(direnv hook zsh)"
fi
if command -v zoxide >/dev/null 2>&1; then
    eval "$(zoxide init zsh)"
fi
if command -v starship >/dev/null 2>&1; then
    eval "$(starship init zsh)"
fi

if command -v eza >/dev/null 2>&1; then
    alias ls='eza -la --git --time-style=long-iso --group-directories-first --icons=auto'
    alias la='eza -laG --git --time-style=long-iso --group-directories-first --icons=auto'
    alias lt='eza --tree --level=2 --git-ignore --group-directories-first --icons=auto'
fi
alias ..='cd ..'
alias ...='cd ../..'
alias ....='cd ../../..'
alias grep='grep --color=auto'
if command -v lazygit >/dev/null 2>&1; then
    alias lg='lazygit'
fi
alias mk='make -j$(nproc)'
alias mc='make clean'

if { [ -n "${WSL_DISTRO_NAME:-}" ] || [ -n "${WSL_INTEROP:-}" ]; } &&
    { [ -n "${WT_SESSION:-}" ] || [ -n "${WT_PROFILE_ID:-}" ] || [ "${TERM_PROGRAM:-}" = "Windows_Terminal" ]; }; then
    __setup_ubuntu_wt_cwd() {
        command -v wslpath >/dev/null 2>&1 || return 0
        local windows_path
        windows_path=$(wslpath -w "$PWD" 2>/dev/null) || return 0
        [ -n "$windows_path" ] || return 0
        printf '\033]9;9;%s\033\\' "$windows_path"
    }
    autoload -Uz add-zsh-hook
    add-zsh-hook precmd __setup_ubuntu_wt_cwd
    __setup_ubuntu_wt_cwd
fi

if [ -f "$HOME/.zshrc.local" ]; then
    source "$HOME/.zshrc.local"
fi
ZSH_TEMPLATE
}

emit_bash_config() {
    cat <<'BASH_TEMPLATE'
# Generated by setup-ubuntu.sh. Personal settings belong in ~/.bashrc.local.

case $- in
*i*) ;;
*) return ;;
esac

if [ -x @@BREW_BIN@@ ]; then
    eval "$(@@BREW_BIN@@ shellenv bash)"
elif command -v brew >/dev/null 2>&1; then
    eval "$(brew shellenv bash)"
fi

_setup_ubuntu_prepend_path() {
    local dir="$1" remaining="$PATH" part new_path="$1"
    while [ -n "$remaining" ]; do
        case "$remaining" in
        *:*)
            part="${remaining%%:*}"
            remaining="${remaining#*:}"
            ;;
        *)
            part="$remaining"
            remaining=""
            ;;
        esac
        if [ "$part" != "$dir" ]; then
            new_path="$new_path:$part"
        fi
    done
    PATH="$new_path"
}
_setup_ubuntu_prepend_path "$HOME/.local/bin"
_setup_ubuntu_prepend_path @@UV_PYTHON_BIN@@
_setup_ubuntu_prepend_path @@NODE_BIN@@
unset -f _setup_ubuntu_prepend_path
export UV_PYTHON=@@PYTHON_VERSION@@

HISTSIZE=50000
HISTFILESIZE=50000
HISTCONTROL=ignoredups
shopt -s histappend
shopt -s checkwinsize

if [ -r /usr/share/bash-completion/bash_completion ]; then
    . /usr/share/bash-completion/bash_completion
elif [ -r /etc/bash_completion ]; then
    . /etc/bash_completion
fi
bind 'set completion-ignore-case on'
bind '"\e[A": history-search-backward'
bind '"\e[B": history-search-forward'

if command -v eza >/dev/null 2>&1; then
    alias ls='eza -la --git --time-style=long-iso --group-directories-first --icons=auto'
    alias la='eza -laG --git --time-style=long-iso --group-directories-first --icons=auto'
    alias lt='eza --tree --level=2 --git-ignore --group-directories-first --icons=auto'
fi
alias ..='cd ..'
alias ...='cd ../..'
alias ....='cd ../../..'
alias grep='grep --color=auto'
if command -v lazygit >/dev/null 2>&1; then
    alias lg='lazygit'
fi
alias mk='make -j$(nproc)'
alias mc='make clean'

if command -v fzf >/dev/null 2>&1; then
    if fzf --bash >/dev/null 2>&1; then
        eval "$(fzf --bash)"
    else
        if [ -r /usr/share/doc/fzf/examples/key-bindings.bash ]; then
            . /usr/share/doc/fzf/examples/key-bindings.bash
        fi
        if [ -r /usr/share/doc/fzf/examples/completion.bash ]; then
            . /usr/share/doc/fzf/examples/completion.bash
        fi
    fi
fi
if command -v direnv >/dev/null 2>&1; then
    eval "$(direnv hook bash)"
fi
if command -v zoxide >/dev/null 2>&1; then
    eval "$(zoxide init bash)"
fi
if command -v starship >/dev/null 2>&1; then
    eval "$(starship init bash)"
fi

if { [ -n "${WSL_DISTRO_NAME:-}" ] || [ -n "${WSL_INTEROP:-}" ]; } &&
    { [ -n "${WT_SESSION:-}" ] || [ -n "${WT_PROFILE_ID:-}" ] || [ "${TERM_PROGRAM:-}" = "Windows_Terminal" ]; }; then
    __setup_ubuntu_wt_cwd() {
        command -v wslpath >/dev/null 2>&1 || return 0
        local windows_path
        windows_path=$(wslpath -w "$PWD" 2>/dev/null) || return 0
        [ -n "$windows_path" ] || return 0
        printf '\033]9;9;%s\033\\' "$windows_path"
    }
    if [[ $(declare -p PROMPT_COMMAND 2>/dev/null) == 'declare -a '* ]]; then
        case " ${PROMPT_COMMAND[*]} " in
        *' __setup_ubuntu_wt_cwd '*) ;;
        *) PROMPT_COMMAND+=(__setup_ubuntu_wt_cwd) ;;
        esac
    else
        case $'\n'"${PROMPT_COMMAND:-}"$'\n' in
        *$'\n__setup_ubuntu_wt_cwd\n'*) ;;
        *) PROMPT_COMMAND="__setup_ubuntu_wt_cwd${PROMPT_COMMAND:+$'\n'$PROMPT_COMMAND}" ;;
        esac
    fi
    __setup_ubuntu_wt_cwd
fi

if [ -f "$HOME/.bashrc.local" ]; then
    . "$HOME/.bashrc.local"
fi
BASH_TEMPLATE
}

replace_token() {
    local token="$1"
    local value="$2"
    local prefix result="" rest="$RENDERED_LINE"
    while [[ "$rest" == *"$token"* ]]; do
        prefix=${rest%%"$token"*}
        result="${result}${prefix}${value}"
        rest=${rest#*"$token"}
    done
    RENDERED_LINE="${result}${rest}"
}

render_config_stream() {
    local line
    while IFS= read -r line || [ -n "$line" ]; do
        RENDERED_LINE="$line"
        replace_token '@@BREW_BIN@@' "$QUOTED_BREW_BIN"
        replace_token '@@NODE_BIN@@' "$QUOTED_NODE_BIN"
        replace_token '@@UV_PYTHON_BIN@@' "$QUOTED_UV_PYTHON_BIN"
        replace_token '@@PYTHON_VERSION@@' "$PYTHON_VERSION"
        printf '%s\n' "$RENDERED_LINE"
    done
}

stage_write_config() {
    CURRENT_STAGE="写入配置"
    CURRENT_COMPONENT="配置路径"
    local target="$HOME/.${SHELL_NAME}rc"
    SHELL_RC="$target"

    if [ -L "$target" ]; then
        printf '%s错误：拒绝覆盖符号链接：%s；链接及指向的文件保持不变。%s\n' "$RED" "$target" "$RESET" >&2
        return 1
    fi
    if [ -e "$target" ] && [ ! -f "$target" ]; then
        printf '错误：配置路径不是普通文件：%s\n' "$target" >&2
        return 1
    fi

    local brew_bin node_bin uv_python_bin shell_bin
    brew_bin=$(state_read brew_bin)
    node_bin=$(state_read node_bin)
    uv_python_bin=$(state_read uv_python_bin)
    shell_bin=$(state_read shell_path)
    if [ -z "$brew_bin" ] || [ -z "$node_bin" ] || [ -z "$uv_python_bin" ] || [ -z "$shell_bin" ]; then
        printf '错误：缺少前面阶段生成的路径信息，未写入配置。\n' >&2
        return 1
    fi
    if [ ! -x "$shell_bin" ]; then
        printf '错误：目标 Shell 不可执行：%s。\n' "$shell_bin" >&2
        return 1
    fi

    QUOTED_BREW_BIN=$(shell_quote "$brew_bin")
    QUOTED_NODE_BIN=$(shell_quote "$node_bin")
    QUOTED_UV_PYTHON_BIN=$(shell_quote "$uv_python_bin")

    CURRENT_COMPONENT="配置模板暂存"
    STAGE_TMP_FILE=$(mktemp "$HOME/.${SHELL_NAME}rc.tmp.XXXXXX")
    local staging="$STAGE_TMP_FILE"
    if [ "$SHELL_NAME" = "zsh" ]; then
        emit_zsh_config | render_config_stream >"$staging"
    else
        emit_bash_config | render_config_stream >"$staging"
    fi

    CURRENT_COMPONENT="配置语法检查"
    "$shell_bin" -n "$staging"

    if [ -f "$target" ] && cmp -s -- "$target" "$staging"; then
        rm -f -- "$staging"
        STAGE_TMP_FILE=""
        state_write config_action "unchanged"
        state_write config_backup ""
        state_write config_path "$target"
        printf '配置内容相同，跳过写入与备份：%s\n' "$target"
        return 0
    fi

    local backup=""
    local action="created"
    if [ -f "$target" ]; then
        CURRENT_COMPONENT="配置权限"
        chmod --reference="$target" "$staging"

        CURRENT_COMPONENT="配置备份"
        local stamp
        if ! stamp=$(date '+%Y%m%d-%H%M%S') || [ -z "$stamp" ]; then
            printf '错误：无法生成备份时间戳，原配置已保留。\n' >&2
            return 1
        fi
        backup="${target}.bak-${stamp}"
        if [ -e "$backup" ] || [ -L "$backup" ]; then
            printf '错误：备份文件已存在，拒绝覆盖：%s；原配置已保留。\n' "$backup" >&2
            return 1
        fi
        if ! (
            set -C
            : >"$backup"
        ) 2>/dev/null; then
            printf '错误：无法创建备份文件：%s；原配置已保留。\n' "$backup" >&2
            return 1
        fi
        if ! cp -p -- "$target" "$backup" || ! cmp -s -- "$target" "$backup"; then
            rm -f -- "$backup"
            printf '错误：备份原配置失败：%s；原配置已保留。\n' "$backup" >&2
            return 1
        fi
        action="replaced"
        printf '原配置已完整备份：%s\n' "$backup"
    else
        CURRENT_COMPONENT="配置权限"
        chmod 0644 "$staging"
    fi

    CURRENT_COMPONENT="配置原子替换"
    if ! mv -fT -- "$staging" "$target"; then
        printf '错误：无法原子替换配置：%s；原配置保持不变。\n' "$target" >&2
        return 1
    fi
    STAGE_TMP_FILE=""

    state_write config_action "$action"
    state_write config_backup "$backup"
    state_write config_path "$target"
    if [ "$action" = "replaced" ]; then
        printf '已写入新配置：%s\n' "$target"
    else
        printf '已创建配置：%s\n' "$target"
    fi
}

# ------------------------------------------------------------
# Login shell stage and summary
# ------------------------------------------------------------

stage_login_shell() {
    CURRENT_STAGE="切换登录 Shell"
    CURRENT_COMPONENT="登录 Shell"
    local target_shell target_canon original_canon

    target_shell="${SHELL_PATH:-}"
    if [ -z "$target_shell" ]; then
        target_shell=$(state_read shell_path)
    fi
    if [ -z "$target_shell" ] || [ ! -x "$target_shell" ]; then
        printf '错误：无法确定目标 Shell 路径。\n' >&2
        return 1
    fi

    target_canon=$(canonical_shell_path "$target_shell")
    original_canon=$(canonical_shell_path "$ORIGINAL_SHELL")
    if [ "$original_canon" = "$target_canon" ]; then
        printf '登录 Shell 已匹配：%s，无需执行 chsh。\n' "$ORIGINAL_SHELL"
        return 0
    fi

    CURRENT_COMPONENT="chsh"
    printf '切换登录 Shell：%s -> %s\n' "$ORIGINAL_SHELL" "$target_shell"
    if ! chsh -s "$target_shell" "$ACCOUNT_NAME"; then
        printf '%s警告：登录 Shell 切换失败；新配置已保留。%s\n' "$YELLOW" "$RESET" >&2
        printf '手动切换命令：'
        printf 'chsh -s %q %q\n' "$target_shell" "$ACCOUNT_NAME" >&2
        return 1
    fi
    printf '登录 Shell 已切换为 %s。\n' "$target_shell"
}

print_summary() {
    local login_rc="$1"
    local latest_backup="" candidate

    printf '\n============================================================\n'
    if [ "$login_rc" -eq 0 ]; then
        printf '%s安装完成%s\n' "$GREEN" "$RESET"
    else
        printf '%s配置已写入，但登录 Shell 切换失败%s\n' "$RED" "$RESET"
    fi
    printf '============================================================\n'
    printf '配置路径：%s\n' "$CONFIG_PATH"

    if [ -n "$CONFIG_BACKUP" ]; then
        printf '配置备份：%s\n' "$CONFIG_BACKUP"
        printf '恢复配置：'
        printf 'cp -p -- %q %q\n' "$CONFIG_BACKUP" "$CONFIG_PATH"
    else
        for candidate in "$CONFIG_PATH".bak-*; do
            if [ -f "$candidate" ]; then
                latest_backup="$candidate"
            fi
        done
        if [ "$CONFIG_ACTION" = "unchanged" ]; then
            printf '本次配置未变化，未生成新备份。\n'
            if [ -n "$latest_backup" ]; then
                printf '最近配置备份：%s\n' "$latest_backup"
                printf '恢复配置：'
                printf 'cp -p -- %q %q\n' "$latest_backup" "$CONFIG_PATH"
            fi
        else
            printf '原配置不存在，本次未生成备份。\n'
        fi
    fi

    printf '目标登录 Shell：%s\n' "$SHELL_PATH"
    printf '原登录 Shell：%s\n' "$ORIGINAL_SHELL"
    printf '恢复原登录 Shell：'
    printf 'chsh -s %q %q\n' "$ORIGINAL_SHELL" "$ACCOUNT_NAME"
    if [ "$login_rc" -ne 0 ]; then
        printf '登录 Shell 尚未切换；手动切换：'
        printf 'chsh -s %q %q\n' "$SHELL_PATH" "$ACCOUNT_NAME"
    fi
    printf '立即启用：exec %s -l\n' "$SHELL_NAME"
    printf '当前终端未自动加载新配置，也未替换当前进程。\n'
}

# ------------------------------------------------------------
# Main
# ------------------------------------------------------------

main() {
    parse_args "$@"
    require_safe_home
    init_colors
    trap on_interrupt INT

    printf '%s[1/8] %s%s\n' "$CYAN" "环境检查" "$RESET"
    if ! check_environment; then
        printf '环境检查失败，未执行安装或写入。\n' >&2
        return 1
    fi
    printf '阶段 [1/8] 环境检查 完成。\n'

    if ! is_interactive_terminal; then
        printf '错误：安装需要交互终端；请在交互终端本地运行或使用 curl | bash，--help 可独立查看帮助。\n' >&2
        return 1
    fi

    if ! choose_shell; then
        return 0
    fi
    SHELL_RC="$HOME/.${SHELL_NAME}rc"
    local planned_shell
    planned_shell=$(planned_shell_path "$SHELL_NAME")
    print_plan "$planned_shell"
    if ! confirm_install; then
        return 0
    fi

    INSTALL_STARTED=1
    STATE_DIR=$(mktemp -d "${TMPDIR:-/tmp}/setup-ubuntu.XXXXXX")
    trap cleanup EXIT

    run_required_stage 2 "APT 基础包" stage_apt_packages
    run_required_stage 3 "Homebrew" stage_homebrew
    run_required_stage 4 "CLI 工具" stage_cli_tools
    run_required_stage 5 "开发运行时" stage_runtimes
    run_required_stage 6 "所选 Shell 与插件" stage_selected_shell
    run_required_stage 7 "写入配置" stage_write_config

    SHELL_PATH=$(state_read shell_path)
    CONFIG_ACTION=$(state_read config_action)
    CONFIG_BACKUP=$(state_read config_backup)
    CONFIG_PATH=$(state_read config_path)

    local login_rc=0
    set +e
    run_stage 8 "切换登录 Shell" stage_login_shell
    login_rc=$?
    set -e

    print_summary "$login_rc"
    return "$login_rc"
}

# Running from stdin (curl | bash) leaves BASH_SOURCE empty. The final compound
# command is parsed completely before main runs, so interactive reads use /dev/tty.
if [ -z "${BASH_SOURCE[0]:-}" ] || [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
    exit $?
fi
