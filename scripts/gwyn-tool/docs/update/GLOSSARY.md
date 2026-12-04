# 工具更新

`gwyn` 中用于区分工具更新与启动器自更新的术语。

## Language

**更新范围 (Update scope)**：
一次更新所涵盖的全局技能、Agent 及其组件、Homebrew 软件包和 npm 全局包。某项处于更新范围内，仍需满足该项的更新条件。

**默认更新 (Default upgrade)**：
`gwyn` 无参数或传入 `upgrade` 运行时采用的 **更新范围**，涵盖已安装的全局技能、受支持的 Agent 及其组件，以及适用时的 Homebrew 软件包和 npm 全局包。

**启动器自更新 (Launcher self-update)**：
安装或更新本机 `gwyn` 启动器的操作。
