# 工具更新

工具管理命令中用于区分更新范围的术语。

## Language

**更新范围 (Update scope)**：
一次更新所涵盖的全局技能、Agent 及其组件、Homebrew 软件包和 npm 全局包。某项处于更新范围内，仍需满足该项的更新条件。

**默认更新 (Default upgrade)**：
工具管理命令无参数或传入 `upgrade` 运行时采用的 **更新范围**，涵盖已安装的全局技能、受支持的 Agent 及其组件，以及适用时的 Homebrew 软件包和 npm 全局包。

**gwyn-tool 自更新 (gwyn-tool install / update)**：
从远端获取新版本并安装或替换本机的 gwyn-tool 程序。
