# 目录清单采用 JSON 格式以维持 Python 3.10 零依赖运行

`gwyn-tool` 将受支持的技能来源、规则来源、来源内技能依赖以及全局默认勾选抽离为随工具打包的单一声明式文件 `scripts/gwyn-tool/catalog.json`，采用标准 JSON 格式并通过 Python 标准库 `json` 解析。虽然仓库内已有手写解析的 `version.yaml`，但目录清单包含多层嵌套结构，选 JSON 可以在保持 Python 3.10+ 零第三方依赖的前提下避免自维护复杂解析器。

## Considered Options

- **YAML + `PyYAML`**：可读性最好且支持注释，但 `PyYAML` 不在 Python 标准库中，会破坏干净 macOS 与最小 Linux 环境下单命令直跑的体验。
- **YAML + 手写子集解析器**：能保持零依赖并允许注释，但目录清单包含嵌套对象、列表与依赖映射，自维护解析器会引入额外复杂度和边界 Bug。
- **TOML + 标准库 `tomllib`**：标准库原生支持且支持注释，但 `tomllib` 从 Python 3.11 才加入，会放弃 Ubuntu 22.04 等环境默认的 Python 3.10（当时配置菜单的最低版本）。

## Consequences

- `catalog.json` 不支持注释，需要通过清晰自解释的字段名保持可读性。
- 加载时复用项目已有的严格 JSON 校验（拒绝 `NaN`/`Infinity` 等非常规常量）并做结构校验，格式错误在启动阶段即明确报错。

## 后续决定

从 `gwyn-tool` 1.6.10 起，配置菜单最低要求为 Python 3.11，使用标准库 `tomllib` 读取独立的宠物图鉴 `pets.toml`。每次打开安装列表只请求这份清单，用户确认后才访问所选宠物的来源。维护者需要在清单中同步展示信息，换取列表请求次数不随宠物数量增加。该版本的技能与规则仍使用 `catalog.json`。

从 `gwyn-tool` 1.7.0 起，技能与规则的目录清单改用 `scripts/gwyn-tool/catalog.toml`。配置菜单已要求 Python 3.11，可复用标准库 `tomllib`，支持注释且无需第三方依赖。`[[skills.sources]]` 保留技能来源顺序，来源内依赖、默认勾选、默认安装目标和结构校验规则保持不变。清单缺失或无效时直接报错，不回退读取旧 JSON 清单。
