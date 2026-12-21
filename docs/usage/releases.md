# 0.25.7 发布说明

0.25.7 继续使用 `mcai-9`，最低要求 AstrBot **v4.30.0**。本次改动同时涉及 **A 端（AstrBot 插件）** 与 **B 端（Windows 主机）**，请按[升级步骤](operations.md#升级步骤)配套更新 A 与 B（仅升级 A 时默认查询仍兼容旧版 B，显式使用新增续页参数会提示升级 B）；已有托管窗口 `mcai tm` 若已在 `0.25.x` 无需重启，Probe 仍为 `0.9.1`，已安装同版 Probe 的服无需替换 JAR。

- [分页预算与只读问答裁剪](operations.md#状态查询与只读问答)：对齐 B 端分页与 A 端单页上限（14,000 字符），`/aiask` 超限时只从页尾收窄并同步回退游标，不再挖空列表中间项或压碎成纯文本头尾；常规任务已分页查询同步放宽至 14,000 字符减少无效外置，保留完整原始审核记录。
- [文件、日志与存档查询](queries.md#常见查询)：`files read`／`tail` 取消单行 120,000 字符报错并支持按字符 `--offset` 续读；`files search` 长行命中自动返回上下文片段与偏移，`count`／`files` 仅按聚合行计预算；`logs search`／`sessions` 优先扫描标准日志、隔离超长行与超大事件并支持 `--after-file`／`--after-line` 续扫；只读问答在整行脱敏后切片分页；独立与区域 NBT 超长 `String` 叶子按 Unicode 码点续读。
- [JAR 与工作区连续分页](queries.md#jar-与-zip-检视)：后台作业打通两层续读（先读完当前作业再自动续出外层查询，并保留试服目标）；`mc_query jar` 命中、类符号与长文本行，以及 A 工作区条目、差异与映射查询均改为连续前缀 `offset` 分页。

## 0.25.6 发布说明

0.25.6 继续使用 `mcai-9`，最低要求 AstrBot **v4.30.0**。本次运行时改动仅涉及 **A 端（AstrBot 插件）**：若 B 端、托管窗口与 Probe `0.9.1` 已在 `0.25.5`，只需更新 A 端插件即可，无需重启 B 端、托管窗口或替换 Probe JAR；从更旧版本升级请按[升级步骤](operations.md#升级步骤)配套更新。升级不会覆盖已有运行时规则；本版同步更新了 `AGENTS.md` 模板，建议升级后在设置页「[运行时规则](configuration.md#运行时规则)」对比并合并。

- [收紧执行进度汇报门槛](configuration.md#模型搜索与能力测试)：调整内置排障提示词、进度转发开关提示与 `AGENTS.md` 模板，开启 `forward_progress` 时改为默认静默推进，仅在查明核心致因／结论翻转、改换大方向或真正遇阻时通过 `commentary` 简短同步一句；常规中间采样、连续复测数值、预览／审核内部状态、纯预告以及即将发提案或最终答复前的重复内容不再播报，降低长排障刷屏。

## 0.25.5 发布说明

0.25.5 继续使用 `mcai-9`，最低要求 AstrBot **v4.30.0**。请按[升级步骤](operations.md#升级步骤)配套更新 A（AstrBot 插件）与 B（Windows 主机）。Probe 仍为 `0.9.1`，已安装同版 Probe 的服无需替换 JAR。

- [托管服 CPU](operations.md#状态查询与只读问答)：`/mcinfo` 可显示近 10 秒和近 60 秒的服务端及宿主机 CPU；由 B 在后台读取系统计数器，无需 Probe，停服仍可查看宿主机 CPU。
- [趋势库 Schema 10](operations.md#mc-服务器监控与趋势)：CPU 历史随有效 Probe 性能数据每分钟入库，沿用 7 天后 5 分钟、30 天后 30 分钟的聚合规则。Schema 8、9 原地升级；旧版 A 无法直接读取 Schema 10，回退前需准备升级前的备份。`/mcdata` 仍绘制在线人数。

## 0.25.4 发布说明

0.25.4 继续使用 `mcai-9`，最低要求 AstrBot **v4.30.0**。本次改动同时涉及 **A 端（AstrBot 插件）** 与 **B 端（Windows 主机）**，请按[升级步骤](operations.md#升级步骤)配套更新 A 与 B（仅升级 A 时仍兼容旧版 B，但 `logs sessions` 与 `jar` 查询会提示升级 B）；已有托管窗口 `mcai tm` 若已在 `0.25.x` 无需重启，随 B 包提供的 Probe `0.9.1` 构建与 `0.25.2` 相同，已安装 `0.9.1` 的服无需替换 JAR。升级不会覆盖已有运行时规则；本版同步更新了 `AGENTS.md`、`REVIEW_AGENTS.md` 与 `SUMMARY_AGENTS.md` 模板，建议升级后在设置页「[运行时规则](configuration.md#运行时规则)」对比并按需合并。

- [快通道、占用提示与多轮防空转](operations.md#任务批准与停止)：独立审核新增任务模式、管理员发单身份与报修正文，正常放行 `/airun` 快通道单批修改，且在动作被拦或追问时不再误自动结案；同群实例被占时直接提示占用任务名、状态、待批短码与可用命令（跨群与无群仍严格隔离）；多轮已批准方案连续空转或无实质推进时自动暂停并说明原因；待批清单中重复的验证项合并计数展示（如 `检查配置（3 项）`）。
- [只读问答、日志会话与 JAR 检视](queries.md#jar-与-zip-检视)：`/aiask` 新增读取本群及共享主群的历史在线人数趋势（不跨群泄露），未指明目标服时仍严禁猜测执行，同时附上最多 8 台可选服务器名称与简介供重新提问；B 端新增 [logs sessions](queries.md#常见查询)（按时段统计玩家在线时长与排行）和后台只读 `mc_query jar`（`list`／`read`／`symbols`／`search`，`/aiask` 开放过滤后的条目列表与类声明摘要），独立审核默认放行 B 端只读查证。
- [缓存稳定、上下文压缩与审核减摩](configuration.md#上下文与群消息范围)：将全部任务工具固定常驻在任务工具列表中，消除中途展开工具导致的提示词缓存失效（`mc_tools` 继续用于按需查阅详细用法与操作手册）；独立审核首轮定向证据展开上限提至 12,000 字符并修复分段去重，外置化结果摘要透明支持相对路径简写并保留续读提示；本地历史压缩连续超时自动按组减半窗口；[试服正式发布](operations.md#mod-试服试玩与正式发布)审核明确区分主机已程序校验项与人工／业务核验项。
- [沟通纪律与经验配方](operations.md#经验维护)：优化群聊回复与进度汇报纪律（受阻时不凑招、不说教、尊重管理员明确前提、不在工具前发空洞预告）；[经验知识库](operations.md#经验维护)归档新增可选「操作配方」元信息字段，沉淀已验证的查询或操作参数并在后续检索中加权优先命中。

## 0.25.3 发布说明

0.25.3 继续使用 `mcai-9`，最低要求 AstrBot **v4.30.0**。本次改动同时涉及 **A 端（AstrBot 插件）** 与 **B 端（Windows 主机）**，请按[升级步骤](operations.md#升级步骤)配套更新 A 与 B；已有托管窗口 `mcai tm` 若已在 `0.25.x` 无需重启，随 B 包提供的 Probe `0.9.1` 构建与 `0.25.2` 相同，已安装 `0.9.1` 的服无需替换 JAR。升级不会覆盖已有运行时规则；如需让 AI 审核放行「定时命令」计划，请在设置页「[运行时规则](configuration.md#运行时规则)」对比并合并新版 `REVIEW_AGENTS.md`。

- [共享子群放开管理](operations.md#mc-服务器监控与趋势)：取消共享子群只读限制，子群管理员可直接增删改绑清服务器（同步作用到共享主群列表）、触发无参 `/mc` 自动清理，并执行 `/mccmd`、`/mcswitch` 与 `/mctime`；Web [服务器监控页](configuration.md#服务器监控)放开子群历史记录编辑与删档，快捷添加指向共享主群。
- [管理员免防抖与 `/mc*` 直发](operations.md#状态查询与只读问答)：群命令防抖与误输入提示防抖均不对管理员生效，且管理员与普通成员防抖窗口双向互不干扰；全部 `/mc*` 命令的正文、趋势图、合集卡片、权限拒绝、报错提示与 `/mcswitch` 异步回执改为直接发送，不再附加 QQ 引用回复或 `@`（`/ai*` 命令保持原回复习惯）。
- [`/mcinfo` 排版优化](operations.md#状态查询与只读问答)：托管服 `/mcinfo` 改为状态与玩家、近 10／60 秒性能数据（标题换行，`慢拍` 改为 `慢Tick`）、已加载区块（括号明细换行）、JVM 堆与 GC、异常／维护提示共五段空行排版，空段自动省略。
- [定时维护增强](operations.md#定时备份与定时重启)：新增「定时执行命令」（单条，复用停服／重启拦截与停服配置复核，未运行或 B 停机错过均不补跑，优先走 Probe 且投递后不重发）；定时备份、重启、命令统一在设置页提供默认折叠的「提前通知（可选）」面板，支持提前 1 秒至 12 小时发送自定义文案，可分别勾选游戏内通知（`tellraw @a` 可选 9 种颜色与无颜色，带色块预览，回退控制台自动 ASCII 转义防乱码）与 QQ 群通知（复用实例通知群路由、原文直发不拼故障排查提示、到点自动过期丢弃，A 端轮询缩至 5 秒）；已有旧重启计划的分钟公告无损保留。

## 0.25.2 发布说明

0.25.2 继续使用 `mcai-9`，最低要求 AstrBot **v4.30.0**。本次改动涉及 **A 端（AstrBot 插件）**、**B 端（Windows 主机）** 与 **Probe `0.9.1`**（八个目标均已重编；已有托管窗口 `mcai tm` 若已在 `0.25.x` 无需为此重启）。请按[升级步骤](operations.md#升级步骤)配套更新 A 与 B；托管服如需修复 `/mccmd` 异步命令回执，停服后更换对应加载器的 [Probe 0.9.1](probe.md#安装)（未替换时旧 Probe 仍兼容并自动补读控制台输出）。

- [`/mccmd` 回执修复与 Probe 0.9.1](operations.md#任务批准与停止)：Probe 0.9.1 在短窗口内聚合同步与异步命令回执（首条最多等 1.5 秒，收到后再等 0.4 秒无新消息，总计最多 3.5 秒；定时重启公告继续只收同步回执）；无可展示回执时由 B 端补读发送后新增的控制台输出。无 Probe 通道走控制台时延长首行与总计等待窗（约 2.5 秒／4.5 秒），统一过滤输入回显和裸提示符并折叠连续重复行，A 端放宽请求超时并补充截断提示。
- [趋势库三档压缩](operations.md#mc-服务器监控与趋势)：`trends.sqlite3`（Schema 9 不变）的在线人数与 Probe 性能样本统一调整为 7 天、30 天后依次合并为 5、30 分钟桶（7 天内保留 1 分钟精度），旧库已有 60 分钟桶原样保留并兼容查询，旧 10、15 分钟桶满 30 天后并入 30 分钟桶；现有 `/mcdata` 趋势图保持兼容。同步更新[服务器监控说明](configuration.md#服务器监控)。

## 0.25.1 发布说明

0.25.1 继续使用 `mcai-9`，最低要求 AstrBot **v4.30.0**。本次运行时改动仅涉及 **A 端（AstrBot 插件）**：若 B 端、托管窗口与 Probe `0.9.0` 已在 `0.25.0`，只需更新 A 端插件即可，无需重启 B 端、托管窗口或替换 Probe JAR；从更旧版本升级请按[升级步骤](operations.md#升级步骤)配套更新。

- [群命令防抖](operations.md#状态查询与只读问答)：同平台同群内默认对相同内容的 `/ai*`、`/mc*` 指令与误输入提示按 10 秒固定窗口防抖，窗口内重复消息静默忽略（不回复、不贴表情、不触发默认模型），重复消息不续期；`/ainew`、`/airun`、`/aisay` 将引用和图片／文件元数据纳入比对，普通成员权限或个人问答冷却被拒不拦截管理员同名命令。
- [配置与设置页](configuration.md#aastrbot-插件)：新增 `command_debounce_seconds`（默认 `10`，填 `0` 可关闭），可在设置页「群与通知 → 只读问答与群回复」调整并立即生效。

## 0.25.0 发布说明

0.25.0 继续使用 `mcai-9`，最低要求 AstrBot **v4.30.0**。请按[升级步骤](operations.md#升级步骤)配套更新 A、B；托管服如需完整性能采样，停服后更换对应加载器的 [Probe 0.9.0](probe.md#安装)。

- [群查询](operations.md#状态查询与只读问答)：`/mc 目标` 显示运行状态和在线玩家，`/mcinfo 目标` 另查性能。数据盘空间和窗口会话在设置面板查看，长回复遵循群消息合集阈值。
- Probe 0.9.0 支持单次查询近 10 秒和近 60 秒指标，并按六个 10 秒槽汇总最近一分钟心跳，包含区块和堆内存。旧 Probe 仍可查近 10 秒。
- [趋势库](operations.md#mc-服务器监控与趋势)启动时从 Schema 8 原地升级至 9。每分钟性能点独立入库并按 5、15、60 分钟合并，人数趋势和归档保留。旧版插件离线导入脚本已移除。
- 公开 `main`、插件 ZIP 与主机 ZIP 的文档仅保留 [README](../../README.md) 和[用户手册](README.md)；完整源码包仍包含开发和设计文档。

## 0.24.1 发布说明

0.24.1 继续使用 `mcai-9`（A 端最低要求 AstrBot **v4.30.0**）。本次运行时改动仅涉及 **A 端（AstrBot 插件）**：若 B 端、托管窗口与 Probe `0.8.0` 已在 `0.24.0` 或 `0.23.1`，只需更新 A 端插件即可，无需重启 B 端、托管窗口或替换 Probe JAR；从更旧版本升级请按[升级步骤](operations.md#升级步骤)配套更新。随 B 包提供的 Probe `0.8.0` 构建与 `0.24.0` 相同。下载及校验见 [GitHub Release v0.24.1](https://github.com/KNaiFen/astrbot_plugin_mcops/releases/tag/v0.24.1)。

| 模块 | 主要更新与修复（`8c44d59`） |
|---|---|
| 群指令体验优化与前缀收口 | 无参 `/mc` 改为批量查询并展示本群全部在用服务器实时在线人数（区分 `N 人在线`、`未运行` 与 `无法取得在线状态`，移除普通已登记服的 `[托管]` 标识），`/mclist` 保持仅列出在用服务器清单；恢复 `/mchelp` 作为 `/aihelp` 别名；`/mcschedule` 更名为 `/mctime`，`/mcup` 更名为 `/mcupdate`（误输旧名时提示新指令）；`/mcdata` 改为直接发送纯趋势图，不再附带多余文字标题（单图与 QQ 合并转发节点均仅含图片）；快通道保持 `/airun` 且彻底移除裸 `/ai` 注册（不再拦截其他插件或默认对话的 `/ai` 消息）；正式停用旧版 `/mcai*` 兼容，发送 `/mcai` 或任意 `/mcai*` 均返回“旧前缀 `/mcai` 已更换”及新指令指引而不创建任务，详见[常用群指令](../../README.md#常用群指令)与[MC 服务器监控与趋势](operations.md#mc-服务器监控与趋势) |
| Web 控制台显示名与「服务器监控」页美化 | 在 `metadata.yaml` 中新增 AstrBot v4.30.0 `views` 视图声明，将 `views/settings` 展示标题定为「MCOps 管理控制台」并补充简介，解决 AstrBot 侧边栏与插件详情页显示裸英文 `settings` 的问题；重构「服务器监控」页视觉层次以对齐其余管理面板，并将已归档服务器独立移至页面最底部的折叠面板 |

## 0.24.0 发布说明

0.24.0 继续使用 `mcai-9`（A 端最低要求 AstrBot **v4.30.0**）。本次更新将 AstrBot 插件正式更名为 **`astrbot_plugin_mcops`（MC 运维台 / MCOps）**，插件包与仓库地址同步迁移至 `astrbot_plugin_mcops.zip` 与 [KNaiFen/astrbot_plugin_mcops](https://github.com/KNaiFen/astrbot_plugin_mcops)，数据目录与配置文件路径相应切换为 `AstrBot/data/plugin_data/astrbot_plugin_mcops/` 与 `astrbot_plugin_mcops_config.json`；B 端 Python 包 `mcai`、CLI `mcai host/tm`、`mcai_windows_host-0.24.0.zip` 与随包提供的 **Probe `0.8.0`** 保持完全兼容（Probe `0.8.0` 构建与 `0.23.1` 相同，已安装 `0.8.0` 的服无需替换 Probe JAR；已有 `0.23.1` 的 B 端与托管窗口继续兼容，按[升级步骤](operations.md#升级步骤)同步更新即可对齐版本）。下载及校验见 [GitHub Release v0.24.0](https://github.com/KNaiFen/astrbot_plugin_mcops/releases/tag/v0.24.0)。

| 模块 | 主要更新与修复（`823702a`） |
|---|---|
| 插件更名为 `astrbot_plugin_mcops`（MC 运维台） | 插件标识、展示名与仓库元数据更新为 `astrbot_plugin_mcops`／`MC 运维台`／`KNaiFen/astrbot_plugin_mcops`，同步切换数据目录（`plugin_data/astrbot_plugin_mcops`）、Dashboard Web API 前缀（`/astrbot_plugin_mcops/...`）、设置页标题（`MCOps 管理控制台`）、群内帮助与转发文案，以及 A 插件发行包名 `astrbot_plugin_mcops.zip`；保留 B 端 `mcai` 包与 CLI、`mcai-9` 协议、`mcai_windows_host-<版本>.zip` 与 Probe `0.8.0` 零破坏兼容，同步更新 `README.md` 与现行使用／设计／开发文档 |

## 0.23.1 发布说明

0.23.1 继续使用 `mcai-9`（A 端最低要求 AstrBot **v4.30.0**）。本次改动涉及 **A 端（AstrBot 插件）**、**B 端（Windows 主机及托管窗口 `mcai tm`）** 与 **Probe `0.8.0`**（八个目标均已重编）。请按[升级步骤](operations.md#升级步骤)配套更新 A 与 B；已安装旧版 Probe 的服如需使用 UTF-8 命令通道，请正常停服并用本版 B 包 `probe/` 中同一 Minecraft 版本和加载器的 `0.8.0` JAR 替换旧文件（未替换时自动回退托管控制台）；未装 Probe 的现代服（Java 17+、纯 ASCII `start.bat` 且实例 `encoding` 为 `auto`）如需生效控制台自动 UTF-8 代码页推断，请在停服后关闭并重开对应实例的托管窗口 `mcai tm`。下载及校验见 [GitHub Release v0.23.1](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.23.1)。

| 模块 | 主要更新与修复（`a08eb26`） |
|---|---|
| Probe 0.8.0 UTF-8 命令通道与双层隔离 | Probe 升至 `0.8.0` 并重编全部八个目标，新增仅接受本地 UTF-8 文件收件箱（`request_watch`）的 `command` 能力，在服务端主线程以原生 `Server` 身份执行单行命令并收集有界同步回执（最多 64 条、单条至多 2000 字符、总计至多 32 KiB），拦截停服动词；群管理员 `/mccmd` 与已批准的定时重启中文公告在当前唯一 JVM 的 Probe 支持 `request_watch` 与 `command` 时优先走该通道，解决 Windows 控制台中文乱码并优先返回纯净命令回执（`say` 等静默命令自动在短窗口内补抓控制台新增输出），投递后未确认终态时明确报结果未确认、禁止改走控制台重发；定时维护冲突检查同步识别待结算公告，AI 诊断工具仍严格限定固定只读查询白名单，详见[服内探针](probe.md#使用)与[任务、批准与停止](operations.md#任务批准与停止) |
| 托管控制台 `auto` 代码页智能推断 | 在保留原有 `bat_codepage` 审核与配置校验语义不变的前提下，托管窗口 `mcai tm` 启动时对默认 `encoding="auto"` 的纯 ASCII `start.bat` 自动识别一致的显式 `chcp` 或静态可确认的 Java 17+ 环境并切换初始代码页为 `65001`（UTF-8），解决未装 Probe 的现代服执行中文 `/mccmd` 与中文公告乱码问题；含非 ASCII 字节的 GBK 批处理脚本、Java 8 老服及包装/动态启动脚本继续保守沿用系统 ANSI（如 CP936），同步更新设置页字段提示与文档，详见[服务端配置](configuration.md#b服务端文件) |

## 0.23.0 发布说明

0.23.0 继续使用 `mcai-9`（A 端最低要求 AstrBot **v4.30.0**）。本次改动涉及 **A 端（AstrBot 插件）**、**B 端（Windows 主机）** 与 **Probe `0.7.0`**（八个目标均已重编）。请按[升级步骤](operations.md#升级步骤)配套更新 A 与 B；已安装旧版 Probe 的服请正常停服，用本版 B 包 `probe/` 中同一 Minecraft 版本和加载器的 `0.7.0` JAR 替换旧文件。托管服要避免 Probe 请求刷屏并启用后台人数采样，需 Probe `0.7.0` 或更新版。已有托管窗口 `mcai tm` 若已升级至 `0.22.10` 或更新版本，无需为本次更新重启。A 端新增监控与趋势图依赖 `aiosqlite`、`mcstatus`、`Pillow`、`tzdata`，随 A 端 `requirements.txt` 安装，B 端仍独立运行，不引入这些依赖。下载及校验见 [GitHub Release v0.23.0](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.23.0)。

| 模块 | 主要更新与修复（`c2d725a..c25a302`） |
|---|---|
| Probe 0.7.0 文件收件箱与临时文件回收 | Probe 升至 `0.7.0`，重编全部八个目标，通过文件收件箱（`request_watch`）接单，消除托管服控制台的 `mcai_probe request` 刷屏；B 端回收 Probe 交互临时文件，清理超过 120 秒的孤儿文件，遇旧版 Probe 自动回退至控制台通道，详见[服内探针](probe.md) |
| 双源 MC 服务器监控、趋势图与玩家进出通报 | A 端新增 `mcai/monitor/`，用 `mcstatus` 的 SLP 轮询外置公网服，也可监控管理员手动绑定的 B 端托管服。B 实例不会自动公开，`/mc` 不展示 B 端简介 `description`。在线人数每分钟采样，写入 SQLite Schema 8 的 `trends.sqlite3`，按 48h／7d／30d 分层压缩；中文趋势图最长查 3650 天，内置 SIL OFL-1.1 许可的 Noto Sans CJK 子集字体，并标出不可达时段。共享子群只能查询；主群或未共享群用无参 `/mc` 列表时，自动归档失联 10 天的外置服；玩家进出通报走独立发件箱，15 分钟后停止投递，已结算记录 7 天后清理。A 可独立启动监控，也可热接入 B，详见[MC 服务器监控与趋势](operations.md#mc-服务器监控与趋势) |
| 群指令体系收口为 `/mc*` 与 `/ai*` | 服务器监控与直接运维统一使用 `/mc*`：`/mc`、`/mclist`、`/mcdata`、`/mcget`、`/mcids`、`/mcadd`、`/mcbind`、`/mcbind upgrade`、`/mcunbind`、`/mcup`、`/mcdel`、`/mcpurge`、`/mccleanup`、`/mcswitch`、`/mccmd`、`/mcschedule`。管理员可用 `b:实例ID` 直达未绑定托管服，`/mcswitch` 强制停止或强制重启时必须用 `b:实例ID` 二次确认。`/ai*` 用于 AI 排障与任务协作，`/mcai…` 仅兼容 AI 指令；误发 `/aiserver`、`/aiswitch`、`/aicmd`、`/aischedule` 时会收到迁移提示，详见[常用群指令](../../README.md#常用群指令) |
| 独立监控设置页、三路写锁与存储治理 | Web 设置面板新增「服务器监控」页签，集中管理群级监控开关、子群共享和玩家进出通报；A 端用三路异步写锁串行保护配置保存；B 端新增 `GET /management/monitor_players`，复用 Probe 文件收件箱做后台人数采样；A 端数据占用统计、清理及 VACUUM 纳入 `trends.sqlite3`，详见[服务器监控设置](configuration.md#服务器监控) |

## 0.22.11 发布说明

0.22.11 继续使用 `mcai-9`（A 端最低要求 AstrBot **v4.30.0**）。本次改动同时涉及 **A 端（AstrBot 插件）** 与 **B 端（Windows 主机）**，请按[升级步骤](operations.md#升级步骤)配套更新 A 与 B；已有托管窗口 `mcai tm` 若已升级至 `0.22.10` 无需重启，随 B 包提供的 Probe 0.6.0 构建与 `0.22.3` 相同，已安装同构建的服无需替换 Probe JAR。升级不会自动覆盖已有运行时规则，本次 `AGENTS.md` 模板将群指令示例更新为 `/ai...`，建议升级后在「MCAI 设置 → 运行时规则」对比并按需合并（见[运行时规则](configuration.md#运行时规则)）。下载及校验见 [GitHub Release v0.22.11](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.22.11)。

| 模块 | 主要更新与修复（`912cab3..f1b14cb`） |
|---|---|
| 群指令前缀切换为 `/ai` 与 `/ai` 帮助别名 | 全部 18 个群指令主前缀切换为 `/ai…`（`/aihelp`、`/ainew`、`/airun`、`/aisay`、`/aiapply`、`/aiserver`、`/aiask`、`/aicmd`、`/aiswitch`、`/aischedule` 等），保留旧版 `/mcai…` 作为兼容别名过渡，帮助文本、交互提示、设置页、`AGENTS.md` 模板与文档统一改为新前缀示例；新增裸 `/ai` 等价于 `/aihelp`（兼容自定义唤醒前缀与 `@Bot ai`），不拦截带普通参数的 `/ai …` 与 `/aichat`／`/airplane` 等非 MCAI 消息，并同步完善新旧前缀拼错、双斜杠与大小写提示，详见[常用群指令](../../README.md#常用群指令) |
| 3 位短码与极简批准流程 | 待批方案短码由 6／8 位精简为 3 位大写十六进制（如 `9F2`，输入不区分大小写，生成时确定性避开本任务历史短码、同群活跃待批短码与同群活跃任务名，兼容升级前残留的 6／8 位短码）；`/ainew` 与 `/airun` 统一直接展示并支持 `/aiapply 短码`（兼容 `/aiapply 任务名 短码` 兜底，误发已失效旧短码时仍精准提示并附最新方案与新短码）；当本群进行中任务恰好仅有 1 个待批准方案且为 `/airun` 快通道时，管理员可直接发送无参数 `/aiapply` 免输短码批准（常规任务、无待批或多待批时均拒绝并列出指引），详见[任务、批准与停止](operations.md#任务批准与停止)与目标与任务状态 |
| `/aicmd` 换行写法与前导 `/` 兼容 | `/aicmd` 支持首行 `/aicmd 实例ID`、第二行写单行 MC 命令的换行写法（同时兼容单行 `/aicmd 实例ID 命令`），仍严格拒绝多行多条命令与控制字符；A/B 共用校验自动剥离命令前导 `/`（如 `/spark tps` 规范为 `spark tps` 后再写入托管控制台，兼容游戏内命令复制习惯并保证回显过滤一致），停服与重启类命令继续拦截并提示改用 `/aiswitch`，详见[任务、批准与停止](operations.md#任务批准与停止) |

## 0.22.10 发布说明

0.22.10 继续使用 `mcai-9`（A 端最低要求 AstrBot **v4.30.0**）。本次改动同时涉及 **A 端（AstrBot 插件）** 与 **B 端（Windows 主机及托管窗口 `mcai tm`）**，请按[升级步骤](operations.md#升级步骤)配套更新 A 与 B；如需生效「停服空闲后关闭托管窗口不报掉线」的退出终态同步，请在合适时机重启已有托管窗口。随 B 包提供的 Probe 0.6.0 构建与 `0.22.3` 相同，已安装同构建的服无需替换 Probe JAR。升级不会自动覆盖已有运行时规则，本次 `AGENTS.md` 模板补充了 `mc_sleep` 定时复查指引，建议升级后在「MCAI 设置 → 运行时规则」对比并按需合并（见[运行时规则](configuration.md#运行时规则)）。下载及校验见 [GitHub Release v0.22.10](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.22.10)。

| 模块 | 主要更新与修复（`316a92d..952155c`） |
|---|---|
| Agent 定时自唤醒工具 `mc_sleep` 与可配置护栏 | 新增只读定时自唤醒工具 `mc_sleep`，支持 Agent 预约相对延迟或 A 端本地时刻后自动醒来复查（保持任务进度、后台作业与已绑定实例）；任务进入「待唤醒」后可在 `/mcailist`、`/mcaistatus` 与设置页「任务看板」查看并支持一键「立即唤醒」，等待期间收到 `/mcaisay`、`/mcaipause`、中止或验收会自动取消预约，A 离线错过超过 24 小时则取消并提醒管理员；在「模型与能力 → 模型用量与费用保护」新增 `task_max_wakeup_minutes`（1–10080 分钟，默认 1440）与 `task_max_auto_wakeups`（0–100 次，默认 6，`0` 禁用新预约，管理员交互或立即唤醒后重新计数）护栏，并同步更新 `AGENTS.md` 规则模板，详见[任务定时待唤醒](operations.md#任务定时待唤醒)与[配置说明](configuration.md) |
| 故障留证三开关拆分、主线程无响应可调窗口与单调升级 | 将原单一 `incident_watch` 拆分为 `incident_exit`（Java 意外退出）、`incident_restart`（连续启动失败）与 `incident_unresponsive`（主线程无响应）三个独立热重载开关，并自动向后继承旧 `incident_watch` 配置；开放 `unresponsive_interval_seconds`（默认 30 秒，5–600）、`unresponsive_timeout_seconds`（默认 10 秒，1–60，须不大于间隔）与 `unresponsive_threshold`（默认 3 次，1–20），设置页实时换算预计触发耗时区间；活跃故障按「主线程无响应 → Java 意外退出 → 连续启动失败」单调升级防同级重复刷屏，同一 JVM 恢复响应时单独发送恢复通知并重置探测冷却，详见[故障留证与通知](configuration.md#故障留证与通知) |
| 健康告警修复与前后端默认值统一 | 修复主线程重卡顿导致 Probe 心跳超过 10 秒未更新时 `alert_performance` 持续计时被清零的问题（改为保留并继续推进计时，触发时按心跳停滞秒数告警，轻微时钟回拨不误清零，新鲜样本达标后再恢复）；窗口、磁盘与性能告警发过恢复通知后立即重置 1 小时冷却；同盘多实例磁盘告警改为由 A 端按目标群与卷去重，不同群互不屏蔽、同群等最后一个关联实例恢复后通知；托管窗口交互退出时限时补发终态并即时落盘，停服空闲后手动关窗不再误报掉线，窗口存活失联或运行中关窗照常告警；统一前后端与最小实例默认值（停服超时 `120` 秒、三项故障留证默认开启、三项健康告警默认关闭、瓶颈 MSPT 阈值 `66` ms） |
| 定时推迟闭环、排查编号补齐与 B 失联专用群 | 定时重启与定时备份因冲突发出推迟通知后，补执行成功时即使未开启 `notify_success` 也会自动补发「推迟后已完成」闭环通知（见[定时备份与定时重启](operations.md#定时备份与定时重启)）；崩溃、连崩与主线程无响应等所有非恢复事件通知统一附带事件编号与 `/mcainew 任务名 处理事件 <事件编号>` 排查提示，恢复通知保持简洁不附多余后缀；在「群与通知 → 故障通知与告警」新增独立配置项 `host_offline_route`（B 失联通知群），B 失联与恢复按「专用群 → `*` 默认通配群 → 全部故障通知群」优先级投递，仅配专用群也能正常监控 |

## 0.22.9 发布说明

0.22.9 继续使用 `mcai-9`（A 端最低要求 AstrBot **v4.30.0**）。本次运行时变更仅涉及 **A 端（AstrBot 插件）**：若 B 端、托管窗口与 Probe 0.6.0 已升级至 `0.22.8`，只需更新 A 端插件即可，无需重启 B 端、托管窗口或替换 Probe JAR；从 `0.22.7` 或更旧版本升级请按[升级步骤](operations.md#升级步骤)配套更新 A 与 B。随 B 包提供的 Probe 0.6.0 构建与 `0.22.3` 相同。下载及校验见 [GitHub Release v0.22.9](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.22.9)。

| 模块 | 主要更新与修复（`bc713ce`） |
|---|---|
| 快通道 `/mcairun` 独立思考强度 | 新增配置项 `fast_reasoning_effort`，在「MCAI 设置 → 模型与能力」四个模型槽位页签下方常驻提供「快通道（`/mcairun`）→ 快通道思考强度」输入框（支持 `none`／`minimal`／`low`／`medium`／`high`／`xhigh`／`max` 及自定义值）；留空沿用当前槽位的排障思考强度，填写后仅作用于 `/mcairun` 快通道主模型请求，不影响 `/mcainew` 常规排障或独立审核思考强度，并保持前缀缓存一致，同步更新[配置说明](configuration.md)与[任务、批准与停止](operations.md#任务批准与停止) |
| 任务简介重构：写清用户需求与 Agent 动作 | 重构任务简介提取链：先通过 `restore_compaction` 还原压缩历史，再按时间提取中文工具动作统计（查日志、查文件、扫描存档、Probe 诊断、提交维护方案等）与关键事件（`mc_say` 群沟通、`mc_propose` 方案摘要与步骤、`mc_plan_finish`、`mc_pause`、`mc_console_send`），持久化修复记录 `summary` 并补充初始描述（扩至 1000 字）、附件文件名、带管理员／群成员身份的前后补充与待批／已批方案摘要；重写简介系统提示词，要求以自然日常中文写清「当时用户要干啥 + Agent 实际干了啥及结果」、禁止编造和照抄英文内部字段或工具名，上限放宽至 180 字并按句末标点自然收尾（不再在 100 字处硬截半句）；在「任务看板」对旧任务点「刷新介绍」或「总结所选」即可按新逻辑重算，详见[经验维护](operations.md#经验维护) |

## 0.22.8 发布说明

0.22.8 继续使用 `mcai-9`（A 端最低要求 AstrBot **v4.30.0**）。本次改动同时涉及 **A 端（AstrBot 插件）** 与 **B 端（Windows 主机及 Java 存档辅助程序 `WorldTool`）**，请按[升级步骤](operations.md#升级步骤)配套更新 A 与 B；已有托管窗口若已升级至 0.22.3–0.22.7 无需重启，随 B 包提供的 Probe 0.6.0 构建与 0.22.3 相同，已安装同构建的服无需替换 Probe JAR。升级不会自动覆盖已有运行时规则，建议升级后在「MCAI 设置 → 运行时规则」对比并按需合并新版 `AGENTS.md` 与 `REVIEW_AGENTS.md`（见[运行时规则](configuration.md#运行时规则)）。下载及校验见 [GitHub Release v0.22.8](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.22.8)。

| 模块 | 主要更新与修复（`0cb52ad..8002825`） |
|---|---|
| 群内三层命令入口与极简短码批准 | 新增管理员直发单行 MC 控制台命令 `/mcaicmd 实例ID 命令`（不经 AI 审核、拦截停服与重启类命令、实例忙碌时拒绝，自适应静默窗口同步回显本次新增输出并过滤回显、折叠重复行）；新增轻量运维快通道 `/mcairun 需求描述`（自动分配 `r1`、`r2` 等短名，支持引用消息与群附件，与普通任务共享静态提示词前缀和推理强度，核实无须改动或单批提案验证覆盖核心目标后自动收尾、释放实例并生成简介且不写入经验库，遇追问／失败／暂停保留现场）；`/mcaiapply` 支持本群唯一短码直接发送 `/mcaiapply 短码` 省略任务名（重码时要求带任务名），同步优化快通道指引与 `/mcaisay` 尾部提示去重，详见[任务、批准与停止](operations.md#任务批准与停止) |
| 手动收尾区分、任务简介与多选独立导出 | `/mcaidone 任务名 [归档\|不归档]` 与任务看板验收弹窗区分「验收并归档」与「仅手动收尾」（暂停或有未完成多轮方案时默认仅收尾不写入经验库）；新增任务简短介绍（自动生成、看板展示／搜索及单条与批量总结），修复 Responses API 分段正文提取（过滤 `think` 思考块）并在简介中完整传递执行动作、验证通过／失败计数、最终结论与 `auto_closed` 自动收尾标识；「诊断导出」多选任务或问答改为逐项生成独立 ZIP 并可分别下载，详见[导出一次完整交互](operations.md#导出一次完整交互) |
| 存档空区域口径、校验稳定性与启停回执 | `WorldTool` 批量扫描与单文件 `mc_region_check` 统一将稳定 0 字节 `.mca`/`.mcr` 识别为空区域（单检返回 `valid=true, empty=true, validation="empty"`，并发写入期间不误判为空，非空截断文件头仍报 `unverifiable`，点检查与点恢复拒绝边界不变）；修复陈旧后台作业唤醒、多行与 CRLF 文本校验假失败并提速开局实例选择；完善整合包停服超时／旧 Java 滞留下的 `force_stop` 合并提案规则；`/mcaiswitch` 的 `start`、`restart`、`forcerestart` 群回执改为明确提示“已拉起启动器（尚未确认 MC 开服就绪，请用 `/mcaiserver` 或日志核对）”，详见[直接启停正式服](operations.md#直接启停正式服) |
| 群内、CLI 与工具帮助及文档全量对齐 | 补全群内 `/mcaihelp`（覆盖全部 18 条群命令、`/mcairun` 短名与引用、`/mcaicmd` 回显说明、`/mcaidone [归档\|不归档]` 与 `/mcaiswitch` 服务端口径）及 `/mcaidone` 缺参用法；补齐 B 端 `mcai --help` 全部子命令说明与 `mcai query` 中 `diagnostics chunk-jfr`、`region-check` 帮助；更新 `mc_console_send` 独立测试服免审说明并同步 `README.md`、[首次部署](install.md)与使用／设计文档 |

## 0.22.7 发布说明

0.22.7 继续使用 `mcai-9`，并将 A 端最低支持的 AstrBot 版本升级为 **v4.30.0**（不再兼容 v4.29.x）。本次运行时变更仅涉及 A 端（AstrBot 插件），若 B 端、托管窗口与 Probe 0.6.0 已升级至 0.22.3–0.22.6，请先将 AstrBot 更新至 v4.30.0+ 再更新 A 端插件，无需重启 B 端、托管窗口或替换 Probe JAR；从 0.22.2 或更旧版本升级请按[升级步骤](operations.md#升级步骤)配套更新。随 B 包提供的 Probe 0.6.0 构建与 0.22.3 相同。下载及校验见 [GitHub Release v0.22.7](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.22.7)。

| 模块 | 主要更新与修复（`38e08bb`） |
|---|---|
| AstrBot v4.30.0 运行时与事件协议适配 | 适配 AstrBot v4.30.0 模块重构与 Runner 强类型事件：将 `AgentContextWrapper`、`AstrAgentContext`、`FunctionToolExecutor` 导入路径迁移至 `astrbot.core.astr_agent_runtime.*`，将已移除的 `dump_messages_with_checkpoints` 替换为 `dump_messages`，主排障与 `/mcaiask` 只读问答改为监听 `tool.started` 并读取 `call_id`；插件 `metadata.yaml` 声明最低要求 `astrbot_version: ">=4.30.0"`，修复更新 AstrBot v4.30.0 后插件启动报 `No module named 'astrbot.core.astr_agent_tool_exec'` 的问题 |
| Responses API 历史回放与工具调用保真 | 适配 AstrBot v4.30.0 `ProviderOpenAIResponses._convert_chat_messages_to_response_input` 新增的 `_sanitize_assistant_messages` 校验，在 `responses_input_provider` 逐条转换私有副本中屏蔽重复裁剪（全量对话仍由 MCAI `normalize_history_pairs` 统一修复配对），避免多轮工具调用、交错推理与远程压缩回放时被误删 `function_call`／`function_call_output` |
| 集成测试基线、CI 与文档同步 | 集成验证基线、CI 校验脚本、固定环境清单（598 个 AstrBot v4.30.0 Python 源码文件，锁文件 `pywin32==312` 已满足上游新增 Windows 依赖）及[安装部署](install.md)、[运行维护](operations.md)与设计／开发文档统一升级至 AstrBot v4.30.0 |

## 0.22.6 发布说明

0.22.6 继续使用 `mcai-9`。本次运行时功能变更仅涉及 A 端（AstrBot 插件），若 B 端、托管窗口与 Probe 0.6.0 已升级至 0.22.3–0.22.5，只需更新 A 端插件即可，无需重启 B 端、托管窗口或替换 Probe JAR；从 0.22.2 或更旧版本升级请按[升级步骤](operations.md#升级步骤)配套更新。随 B 包提供的 Probe 0.6.0 构建与 0.22.3 相同。下载及校验见 [GitHub Release v0.22.6](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.22.6)。

| 模块 | 主要更新与修复（`ac8bfea`） |
|---|---|
| Cyber 退避主／备独立审核模型与思考强度 | 为 Cyber 退避主模型与 Cyber 退避备用模型新增可选的独立审核模型与独立审核思考强度配置（`cyber_review_provider_id`、`cyber_review_reasoning_effort`、`cyber_backup_review_provider_id`、`cyber_backup_review_reasoning_effort`）及独立审核容错通道 `cyber_review_failover`；审核模型留空时默认沿用对应 Cyber 排障模型，但仍可单独指定审核思考强度（例如排障用 `max`、审核用 `high`／`low`），全留空则完全保持既有行为；同步补齐保存校验、Cyber 主／备页签表单控件、14 项能力测试的审核探测与过期联动，以及[配置说明](configuration.md)与存储与恢复设计 |

## 0.22.5 发布说明

0.22.5 继续使用 `mcai-9`。本次运行时功能变更仅涉及 A 端（AstrBot 插件），若 B 端、托管窗口与 Probe 0.6.0 已升级至 0.22.3 或 0.22.4，只需更新 A 端插件即可，无需重启 B 端、托管窗口或替换 Probe JAR；从 0.22.2 或更旧版本升级请按[升级步骤](operations.md#升级步骤)配套更新。随 B 包提供的 Probe 0.6.0 构建与 0.22.3 相同。下载及校验见 [GitHub Release v0.22.5](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.22.5)。

| 模块 | 主要更新与修复（`6d623a2`） |
|---|---|
| Responses 托管搜索自动剥离与回放降级 | 统一兼容 `web_search` 与带空格 `web search` 拒绝文案；面对拒绝 `external_web_access` 参数或 `web_search_call` 多轮回放项、但只返回泛化 `does not support web search` 报错的第三方 Responses 中转站（如代理托管联网搜索的 `deepseek-flash` 等网关），`search_compatible_call` 自动按阶梯先剥离回放项／再剥离缓存或实时参数并用裸 `{"type": "web_search"}` 重试，且仅在重试成功后持久化对应槽位降级标记，真正不支持搜索的模型仍准确关闭搜索且不污染标记 |
| 能力测试 `not support` 分类与自动配置修正 | 放宽能力测试不支持判定正则（兼容 `does not support ...` 与 `not supported`），使不支持项（如 `web_search_preview`、`alpha_search` 等）正确归类为「明确不支持」并随全量测试自动关闭开关，不再误显示为红色失败 |
| 思考强度 `max` 前后端支持 | 设置页思考强度候选项列表新增 `max`；后端 `cap_reasoning_effort()` 纳入 `max` 等级，使配置 `max` 后经验归档仍正确降至 `low`、`/mcaiask` 只读问答仍正确封顶至 `high`；同步更新[配置说明](configuration.md)与集成设计 |

## 0.22.4 发布说明

0.22.4 继续使用 `mcai-9`。本次运行时功能变更仅涉及 A 端（AstrBot 插件），若 B 端、托管窗口与 Probe 0.6.0 已升级至 0.22.3，只需更新 A 端插件即可，无需重启 B 端、托管窗口或替换 Probe JAR；从 0.22.2 或更旧版本升级请按[升级步骤](operations.md#升级步骤)配套更新。随 B 包提供的 Probe 0.6.0 构建与 0.22.3 相同。下载及校验见 [GitHub Release v0.22.4](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.22.4)。

| 模块 | 主要更新与修复（`87c1a1b`） |
|---|---|
| OpenAI Compatible 模型接口全面兼容 | 集中统一 AstrBot 提供商协议识别，除 `openai_chat_completion` 与 `openai_responses` 外，自动放行基于 `ProviderOpenAIOfficial` 的 OpenAI Chat Completions 兼容适配器（如 OpenRouter、智谱、Groq、xAI、AiHubMix、小米、LongCat、MiraRouter、SSYCloud 及自定义子类），原生 Gemini／Anthropic 继续明确拒绝；补齐第三方 Chat Completions 网关兼容处理（能力测试 `max_completion_tokens` 拒绝自动回退 `max_tokens`、生产／只读问答／测试的工具 `strict` 拒绝自动剥离记忆、审核 `response_format` 拒绝降级与单一外层 JSON 代码围栏容错并保持严格字段与重复键校验、兼容 `finish_reason="end_turn"` 及常见 400／422 参数拒绝格式） |
| 四槽位独立业务能力与运行时跟随 | 主排障沿用原 7 项顶层能力配置平滑兼容老配置，备用排障、Cyber 退避主、Cyber 退避备分别新增紧凑对象块 `backup_capabilities`、`cyber_capabilities`、`cyber_backup_capabilities`（显式独立、默认保守关闭，不隐式继承主模型），独立管理托管搜索开关／格式／模式、`alpha/search` 独立搜索、进度汇报转发与远程上下文压缩开关／模式；主备及 Cyber 切换时系统提示词前缀、托管搜索、`mc_search` 路由、进度转发与压缩中途切槽的远程压缩策略全部按当前生效槽位独立运行并在同槽位内保持前缀稳定 |
| 四槽位统一 14 项能力测试与独立回写 | 主模型、备用模型、Cyber 主模型与 Cyber 备用模型统一支持完整 14 项能力测试及单项重测（Chat 模型跳过 Responses 专属项，未配思考强度时临时探测 `medium` 不改配置），全量测试结束后仅自动回写所属槽位配置（优先选用 `web_search` 与流式触发、进度转发不自动强开、单项重测不改配置），并按各槽位自己的托管搜索模式独立判断过期 |
| 设置页「模型与能力」页内选项卡重构 | 将「模型与能力」拆分为「主模型」「备用模型」「Cyber 主模型」「Cyber 备用模型」四个对称页内选项卡（支持键盘方向键／`Home`／`End` 切换），集中呈现各槽位模型配置、7 项独立能力、Chat／Responses 协议提示、「测试中／需重测」徽标与能力测试结果，支持表单验证自动跳转隐藏页签、单次「保存 A 设置」提交全部槽位并同步刷新过期徽标，以及测试自动配置完成后的即时回显；同步更新[配置说明](configuration.md)与设计文档 |

## 0.22.3 发布说明

0.22.3 继续使用 `mcai-9`。本版主要是发行包与版本号治理：Windows B 端离线安装包升级为带版本号命名（`mcai_windows_host-0.22.3.zip`），服内探针 Probe 八目标统一推进至 `0.6.0` 并重编。若你已升级至 `0.22.2` 且无需更新 Probe 版本号，运行时行为无变化，可按需更新 A、B 与 Probe 0.6.0（停服替换 `mods/` 中旧版 Probe JAR）；从 `0.22.1` 或更旧版本升级请按[升级步骤](operations.md#升级步骤)配套更新。下载及校验见 [GitHub Release v0.22.3](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.22.3)。

| 模块 | 主要更新与修复（`ac16837`） |
|---|---|
| B 端主机包带版本号命名 | Windows 主机发行包由无版本号文件名升级为 `mcai_windows_host-<版本>.zip`（本版即 `mcai_windows_host-0.22.3.zip`），同步更新构建、校验、发版流程、打包测试与全部安装／运维文档 |
| Probe 推进至 `0.6.0` | 全仓 Probe 源码、9 个 Gradle 模块、7 份加载器元数据与文档统一推进至 `0.6.0` 并重新构建全部 8 个目标平台 JAR（`1.7.10`–`1.21.1` Forge／Fabric／NeoForge）与源码包，随 B 包与 Release 附件一并提供；详见[服内探针说明](probe.md) |
| 组件版本推进规范与校验 | 明确 A 端、B 端与 Probe 任一组件更新必推对应版本号、禁止不同构建复用同一版本号的交付规则；新增 `scripts/release.py bump-probe <版本>` 一键同步工具与 `scripts/verify.py` 全量 19 处 Probe 版本一致性静态检查 |

## 0.22.2 发布说明

0.22.2 继续使用 `mcai-9`。本次改动同时涉及 A 端（AstrBot 插件）与 B 端（Windows 主机），请按[升级步骤](operations.md#升级步骤)配套更新 A 与 B（已有托管窗口若已升级至 0.22.0 无需重启，随 B 包提供的 Probe 0.5.0 与 0.22.0 相同，已安装同构建的服无需替换 Probe JAR）。升级不会自动覆盖已有运行时规则，建议升级后在「MCAI 设置 → 运行时规则」对比并按需合并新版 `AGENTS.md` 与 `REVIEW_AGENTS.md`。下载及校验见 [GitHub Release v0.22.2](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.22.2)。

| 模块 | 主要更新与修复（`a52b1fd..b8d789d`） |
|---|---|
| 独立测试服标记与双端防越权 | `instances.json` 新增可选布尔项 `is_test`（默认 `false`，支持在线热重载），设置页实例配置与「运行概览」新增独立测试服勾选开关与 `测试服` 徽标，`/mcaiserver` 同步显示 `[测试服]` 标识；配置加载与热更新禁止独立测试服与其他实例目录父子包含，并禁止在独立测试服上套娃创建任务副本；任务绑定时 A 端持久化 `is_test` 快照并通过 `expected_is_test` 交 B 端实时复核——独立测试服中途降权为正式服后 B 端立即拒绝测试请求，原正式服任务中途热升权后仍严格执行正式服停服备份流程；独立测试服安装工作区制品不再要求正式服发布即可 `/mcaidone` 验收 |
| 测试服分级权限与启动依赖护栏 | 统一测试目标（独立测试服与当前任务隔离副本 `environment=test`）权限分流：纯数据配置（`.properties`／`.toml`／`.yml`／`.yaml`／`.json`／`.json5`／`.cfg`／`.conf`／`.ini`／`.snbt`、`eula.txt`）、`delete_path`、NBT／区块／方块、启停验证在 A/B 双端核对启动依赖明确后免审免批自动入队（`test_direct`）；下载安装制品（`install_download`）、PowerShell 脚本（`script`／`mc_exec`）、修改 `start.bat` 及递归引用的 JVM `@args` 参数文件、启动依赖无法静态确认的操作、恢复与单独一步 `prepare_test` 免人工 `/mcaiapply` 批准但保留静态高危拦截与独立 AI 审核（按 `target_is_test` 测试服五条底线把关，通过即自动入队）；启动依赖解析兼容 `title`、`chcp`、`goto:LABEL` 及 `%SystemRoot%/System32/timeout.exe` 等常见整合包批处理写法并继续拦截本地伪造可执行文件；测试服 `mc_console_send` 强制核实 `java_running=true`，禁用 `stop`/`restart`/`end`（改走结构化步骤），常规安全单行 MC 命令免审直通、含 Shell 元字符或宿主机冲突命令名自动转独立审核；正式服所有变更、多轮提案、定时维护与 `copy_test_world` 保持原审核、审批与备份机制不变 |
| 测试服免备份留停服、安全删除与资源预检 | 测试服文件修改取消自动 `snapshot` 备份，严格保留自动停服与原运行状态下的自动复启；新增仅限测试服使用的 `delete_path` 步骤（正式服 A/B 双端拒绝、代码硬锁实例目录、禁止根目录及符号链接／NTFS 联接点穿透、删目录须显式 `recursive=true`）；升级 `prepare_test` 与 `copy_test_world` 磁盘余量预检（至少预留 1 GiB 或 5% 余量并扣除同卷并发预留，`copy_test_world` 联合核算备份卷与副本卷，源路径防重叠控制数据与工作区）与宿主机可用内存预检（递归解析 `start.bat` 与 `@args` 中的 `-Xms`/`-Xmx`）；仅使用隔离测试副本验证配置而未构建工作区制品的任务，在 `/mcaidone` 验收时自动停服、关窗并清理副本以释放全局试服名额 |
| 测试目标工具补齐与工作区作用域 | 为 `mc_status`、`mc_inventory`、`mc_verify`、`mc_exec` 及全部 7 个 Probe 工具（`mc_players`、`mc_metrics`、`mc_chunks`、`mc_runtime`、`mc_objects`、`mc_profile`、`mc_inspect`）补齐 `environment=test` 支持并在转发 Probe 时剥离路由字段，`/mcaiask` 仍严格禁止查询隔离副本；`mc_workspace(mode="exec")` 仅在任务绑定独立测试服时免除已批准多轮方案前置条件（仍保留静态拦截与独立审核），正式服任务即使已建隔离副本也保持原限制不变；同步更新[配置说明](configuration.md)、[运行维护](operations.md)与设计文档 |

## 0.22.1 发布说明

0.22.1 继续使用 `mcai-9`。本次运行时功能变更仅涉及 A 端（AstrBot 插件），若 B 端、托管窗口与 Probe 0.5.0 已升级至 0.22.0，只需更新 A 端插件即可，无需重启 B 端、托管窗口或替换 Probe JAR；从 0.21.x 或更旧版本升级请按[升级步骤](operations.md#升级步骤)配套更新对应组件。随 B 包提供的 Probe 0.5.0 构建与 0.22.0 相同。下载及校验见 [GitHub Release v0.22.1](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.22.1)。

| 模块 | 主要更新与修复（`e0c9bf3..8a78bd8`） |
|---|---|
| 上游 Cyber／安全策略风控三层检测 | 升级上游网络安全与内容策略风控拦截识别：在异常通道（`None`／`400`／`403`／`422`，含 Responses 流式 SSE `event: error` 与 `response.failed`）优先提取结构化错误码（`cyber_policy`、`cybersecurity_risk`、`invalid_prompt`、`content_policy_violation`、`content_filter`、`ResponsibleAIPolicyViolation`）并用官方 Cyber／Daybreak／Usage Policy 拦截文案兜底，同时在 HTTP 200 响应通道识别 `content_filter`、结构化 `refusal` 块与无工具 Cyber 屏蔽横幅（不再误作正常回复发进群），并彻底消除流式风控误判无限重试与 403 慢重试；严格排除 429 限流、5xx 过载与常规 401／403 认证权限错误 |
| 独立 Cyber 风控退避主／备通道 | 新增 `cyber_fallback_action`（默认 `pause` 立即暂停并通知，`fallback` 通知并自动切换至独立 Cyber 退避模型继续）及独立的 Cyber 主／备提供商与思考强度配置，与正常排障／审核主备解耦且绝不误切正常备用模型；任务内（主排障、远程／本地上下文压缩、独立审核、审核历史压缩）按任务级粘性持久沿用至结案（不影响其他任务），验收归档、`/mcaiask` 只读问答与群图片识别全部纳入退避并确保触发即通知，Cyber 主再撞风控可切 Cyber 备试一次、双撞即暂停／停止，`/mcaistatus` 准确显示当前退避槽位 |
| 可选 `CYBER_AGENTS.md` 前置说明与分开能力测试 | 新增第 4 份运行时规则模板 `mcai/cyber_rules.md`（首次自动安装为插件数据目录 `CYBER_AGENTS.md`，升级不覆盖，接入设置页差异与模板管理），开启 `enable_cyber_prompt` 且实际走 Cyber 退避模型时拼在全部系统提示词最前方，正常模型前缀零改动且不影响待批方案 `rules_hash`；设置页新增「Cyber 风控退避」配置分组与「保存并测试 Cyber 主模型」「保存并测试 Cyber 备用模型」两套独立 6 项能力测试（支持单项重测与过期提示，不改动主模型开关），同步更新[配置说明](configuration.md)与设计文档 |

## 0.22.0 发布说明

0.22.0 继续使用 `mcai-9`。本次改动涉及 A 端（AstrBot 插件）、B 端（Windows 主机与 Java 存档辅助程序）与 Probe 0.5.0（八目标已同步重编）；请按[升级步骤](operations.md#升级步骤)配套更新 A、B 与托管窗口，已安装 Probe 的服请停服后用本版 B 包 `probe/` 中同名的 JAR 替换旧文件。下载及校验见 [GitHub Release v0.22.0](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.22.0)。

| 模块 | 主要更新与修复（`8000883..e4645dc`） |
|---|---|
| A 端工作区 JAR 反编译、映射与修补 | 补齐 `mc_workspace` 只读与修补工具链：新增 `jar_read`、`jar_search`（支持一层嵌套 JAR）、`mapping_lookup`、`decompile`（Vineflower + mapping-io + ASM，首次缺工具时按固定 SHA-256 自动下载或经离线脚本预置）与 `jar_patch`（支持单次修补最大 64 MiB 的内嵌 JAR 并核验签名与双层哈希）；工作区 `exec` 注入已校验 JDK／ASM 环境变量并纳入独立审核，纯文本页合并为 `stdout`，同步完善试服地址监听与[试服发布指南](operations.md#mod-试服试玩与正式发布) |
| 上下文校准与免试玩授权 | 历史容量与审核预检升级为按最近 16 次有效用量双向校准，修复压缩缩减前后口径不一致与检查点重复压入；纯服务端改动支持任务管理员在 `/mcainew` 本人原始描述（`trial_feedback_id="report"`）或 `/mcaisay` 中书面授权免真人进服测试并经独立审核与 B 端同 SHA-256／`ready` 核验 |
| 大数据量存档、日志与诊断防爆治理 | `WorldTool` 改为动态 `-Xmx` 并支持大 `.mcc` 外部区块流式校验、扫描、计数、裁剪（`by_filter` 上限放宽至 2,000,000、支持 `not_exists`）与单区块直读，列表展示限制 10,000 行且冻结清单逐条落盘流式消费；64 MiB+ 大日志 `files tail` 与 `logs search` 直接窗口读尾，超过 256 MiB 的故障留证自动保存首 1 MiB＋尾 16 MiB 摘录；独立 NBT 限制 64 MiB 解压上限与有界 SNBT；方块批改按 section 合并单次解包打包大幅提速；区域快照／校验／安装全程流式化；世界发现与数据包清单跳过网页地图、备份、缓存等巨量目录，`files find` 设 10,000 上限；诊断脚本流式批量落库；JFR 汇总改为 128–1024 MiB 动态堆与 120 秒超时，离线 `.hprof.gz` 避免 Python 整包重复解压并放宽 Dominator 上限；文本补丁限制 16 MiB；共享 Broker 隔离单个 worker 启动异常、超帧与超长报错，不再拖垮其他并发任务 |
| Probe 0.5.0 高压实体扫描升级 | Probe 八目标重构按区块／类型聚合扫描（不缓存逐实体 UUID，支持最高 200 万实体聚合），跨 tick 游标快照防并发遍历异常，SNBT 输出按 UTF-8 字节预算提前熔断，慢拍摘要上限 16,384 条；B 端根据 MSPT 动态延长低 TPS 等待上限，详见[服内探针说明](probe.md) |
| 实服压测复盘与体验修复 | 离线或目标不明时 Probe 交换前置校验、严禁向实例目录落盘请求文件；多页 `files tail` 首页改为优先覆盖文件最末尾最新行（`eof_first`）；`mc_inventory` 新增 `query` 子串过滤并向 `/mcaiask` 开放离线组件声明核查；`mc_context_history` 错层报错与概览直出可复用完整 `result_path`，CLI `--help` 补齐范围／默认值与 `--conditions` 转义示例，独立审核材料自动附带冻结筛选条件、样本及触及的 `mods/`／`plugins/` 组件元数据；`region-check --include-related` 遇 0 字节关联文件不遮挡主结果（删除／导出／恢复仍安全拒绝）；`mc_plan_finish` 区分未读系统通知与真实管理员反馈；待批主卡改以通俗中文展示坐标范围与空气方块状态并同步更新[查询与运行文档](queries.md) |

## 0.21.4 发布说明

0.21.4 继续使用 `mcai-9`。本次运行时功能变更仅涉及 A 端（AstrBot 插件），若 B 端已升级至 0.21.3、托管窗口已升级至 0.21.1 且 Probe 0.5.0 已升级至 0.20.8，只需更新 A 端插件即可，无需重启 B 端、托管窗口或替换 Probe JAR；从 0.21.2 或更旧版本升级请按[升级步骤](operations.md#升级步骤)配套更新对应组件。随 B 包提供的 Probe 0.5.0 构建与 0.20.8 相同。下载及校验见 [GitHub Release v0.21.4](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.21.4)。

| 模块 | 主要更新与修复（`9d056c0`） |
|---|---|
| 诊断导出分类筛选与日期范围 | 设置页「诊断导出」拆分为「排障任务」「只读问答」「全部与全局日志」三段标签，替换原多选框为最新在前的复选框列表（展示中文状态、创建时间、群号、实例名与编号，勾选跨标签／搜索／日期与刷新保留，支持全选当前、取消当前与一键清空）；新增独立多关键词搜索框与紧邻可展开的「日期筛选」面板（默认按本地日期筛选并含今天／近 3 天／近 7 天快捷预设，支持切换精确到时分），日期与列表实时联动；勾选导出默认包含完整日志并可选按时间范围截取事件，未勾选时跟随当前标签范围（`tasks`／`questions`／`all`）和日期范围导出并实时显示导出范围说明；新建 `/mcaiask` 写入创建时间，历史问答读取时自动从留痕文件回填时间，同步更新[诊断导出使用说明](operations.md#导出一次完整交互) |

## 0.21.3 发布说明

0.21.3 继续使用 `mcai-9`。本次改动同时涉及 A 端（AstrBot 插件）与 B 端（主机留证与事件流），建议按[升级步骤](operations.md#升级步骤)配套更新 A、B（托管窗口与 Probe 0.5.0 无变化，无需重启托管窗口或替换 Probe JAR）；若暂仅升级 A 端插件，首次路由水位对齐与同群多条合并亦立即生效，配套升级 B 端后同步获得事件发生时间、30 分钟过期过滤及 B 端留证降噪。随 B 包提供的 Probe 0.5.0 构建与 0.20.8 相同。下载及校验见 [GitHub Release v0.21.3](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.21.3)。

| 模块 | 主要更新与修复（`1c324d1`） |
|---|---|
| 故障与告警通知防刷屏 | 未配置通知路由期间同步跟进 B 端事件水位；首次配置路由（含 `*` 默认通配）、更换 `host_url` 或重建 A 端数据库时直接对齐最新水位，不再从头回放历史存量；B 端留证流重置时改为返回尾部最新 200 条并补充事件发生时间，A 端自动跳过超过 30 分钟的过旧事件（记审计日志，历史仍可在设置页「故障与告警」查看）；群通知统一标注 A 端本地发生时间（跨日补月日），同一轮询批次发往同一群的多条事件自动合并为一条摘要通知（最多展开 8 条）并持久化单条／批次去重 |
| B 端故障留证降噪与消误报 | `planned_stop` 纳入正在运行的定时重启与离线定时备份（不屏蔽推迟中的计划与在线备份），避免计划内维护误判为 `Java 意外退出`或触发无响应；正常停服日志检查窗口由 16 KiB 扩至 64 KiB，兼容 Minecraft 1.7.10（如 GTNH）等旧版 `Stopping server` + `Saving worlds` 正常停服特征（命中崩溃特征时仍照常留证）；同一运行中的 Java 进程恢复后 30 分钟内不重复记录 `服务端主线程持续无响应`（期间真正退出或重启新进程不受冷却限制），同步更新[故障留证与通知配置说明](configuration.md#故障留证与通知) |

## 0.21.2 发布说明

0.21.2 继续使用 `mcai-9`。本次运行时功能变更仅涉及 A 端（AstrBot 插件），若 B 端、托管窗口与 Probe 0.5.0 已升级至 0.21.1，只需更新 A 端插件即可，无需重启 B 端、托管窗口或替换 Probe；从 0.21.0 或更旧版本升级仍请按[升级步骤](operations.md#升级步骤)配套更新。随 B 包提供的 Probe 0.5.0 构建与 0.20.8 相同。下载及校验见 [GitHub Release v0.21.2](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.21.2)。

| 模块 | 主要更新与修复（`a213976..1bc0489`） |
|---|---|
| 故障通知通配路由 | `incident_routes` 支持单一 `*` 默认通配（`*=平台ID:GroupMessage:群号`），未单独绑定的实例统一复用该路由接收故障留证、健康告警与恢复、[定时维护结果通知](operations.md#定时备份与定时重启)及主机级 B 失联／恢复告警；精确实例路由优先于 `*` 且不重复推送，`*` 不可重复且同样受 `group_ids` 限制；设置页「群与通知 → 故障通知与告警」实例下拉框固定置顶 `*（默认通配）`，无需先读取实例或等 B 在线即可添加并保存，刷新实例列表后保留选中，同步更新配置说明与 Schema |
| 工具校验缓存与验证精简 | 为 A 端静态工具 schema 校验与 `Draft202012Validator` 增加进程内复用缓存，并重构自动化测试夹具以缓存测试子进程与精简验证入口，提升回归执行效率且不改变运行时行为 |

## 0.21.1 发布说明

0.21.1 继续使用 `mcai-9`。请按[升级步骤](operations.md#升级步骤)配套更新 A、B 与托管窗口；随 B 包提供的 Probe 0.5.0 构建与 0.20.8 相同，已安装同构建的服无需替换 Probe JAR。下载及校验见 [GitHub Release v0.21.1](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.21.1)。

| 模块 | 主要更新与修复（`b060ae2`） |
|---|---|
| 隔离试服自动清理与幽灵自愈 | 任务经 `/mcaistop` 中止或仅试服验证结案（`/mcaidone` 免发布正式服）时，先立即释放正式服占用，再自动停服（正常停服超时转强停）、关闭隐藏试服窗口并清理试服副本、复制半成品、终端目录及暂存下载，失败保留原操作编号并在插件重载或下次绑定时自动重试；B 端自动收敛目录已删、窗口已退且无未结算操作的幽灵试服记录并解除 `workspace_dir` 切换阻塞 |
| 运行概览试服管控与数据清理 | 设置页「运行概览」新增试服完整管控入口（停止试服、强制停止试服、关闭试服窗口、删除试服）并展示目录／窗口／进程状态，活动任务受保护、手工删除同步结算 A 端待清理状态；「数据占用 → 清理已结束任务」新增「B 端试服目录」类别以预览和清理历史试服文件 |
| 正式服停服卡死强制升级 | 网页端与 QQ 群 `/mcaiswitch <实例ID> forcestop\|forcerestart` 支持在已确认受理的正常停止／重启卡死时，先安全取消原停服等待（B 端执行通道断线自动重试发送取消信号，取消重启后跳过后续启动步骤）并核对实时进程身份后无缝升级强杀；原进程若已自然停稳则跳过强杀；「运行概览」打开时自动只读核对启停进度并每 2 秒轮询解锁强制按钮 |

## 0.21.0 发布说明

0.21.0 继续使用 `mcai-9`。请按[升级步骤](operations.md#升级步骤)配套更新 A、B 与托管窗口；随 B 包提供的 Probe 0.5.0 构建与 0.20.8 相同，已安装同构建的服无需替换 Probe JAR。下载及校验见 [GitHub Release v0.21.0](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.21.0)。

| 模块 | 主要更新与修复（`47af380..d5caa9c`） |
|---|---|
| 主备模型 API 自动故障切换 | 排障与独立审核各自新增可选备用 OpenAI 兼容提供商、备用思考强度与共享冷却驻留时长 `backup_cooldown_minutes`（默认 10 分钟）；连续失败 3 次或遇到认证／额度／模型不存在错误时静默切备并按冷却回探主 API，仅在主备同时失败时告警，`/mcaiask`、经验归档与群图片识别共享主模型备用配置；设置页新增「保存并测试备用模型」独立能力验证，不改动主模型自动配置开关 |
| 远程上下文压缩与预算修复 | 新增 OpenAI Responses 远程上下文压缩（`enable_remote_compaction` / `remote_compaction_mode`，支持流式 `compaction_trigger` 与独立 `responses_compact`，不可用时自动回退本地五节摘要），纳入全量与单项能力测试；取消 75% 原地改写以完整保住长上下文缓存前缀，修正预算估算与 `web_search_mode`（`cached` / `live`）、`workspace_java_path` 配置支持及多处排障工具边界 |
| Codex Harness 协议对齐与只读问答 | 统一 Responses 缓存键、`reasoning.encrypted_content`、流式容错、审核 JSON schema 降级及任务追踪回放；强化 `/mcaiask` 只读问答（含单实例经验自动参考、限流退避与进度续接）及 `mc_query`／只读工具输出概览与定向回读 |
| 经验知识库 BM25 目录与过时替代 | 升级经验归档模板为顶部元信息与六节结构，新增本地 BM25 检索目录、分页预算与「替代案例」自动派生过时标记，设置页「经验知识库」同步展示分类与替代关系 |
| 验证回显、默认核心工具与文档／测试整理 | 修复控制台验证命令回显匹配与空实体区块误判，默认直接开放高频核心工具并优化群内提示文案；将根 `README.md` 重构为面向最终用户的产品介绍与四步开箱指南，拆清部署文档、Harness 设计主旨与开发规范，并精简整合自动化测试套件与验证入口 |

## 0.20.10 发布说明

0.20.10 继续使用 `mcai-9`。本次改动仅涉及 A 端（AstrBot 插件），若 B 端、托管窗口与 Probe 0.5.0 已升级至 0.20.8，只需更新 A 端插件即可，无需重启 B 端、托管窗口或替换 Probe；从 0.20.7 或更旧版本升级仍请按[升级步骤](operations.md#升级步骤)配套更新。随 B 包提供的 Probe 0.5.0 构建与 0.20.8 相同。下载及校验见 [GitHub Release v0.20.10](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.20.10)。

| 模块 | 主要更新与修复（`99ddde7`） |
|---|---|
| 群指令表情回应统一 | 将 `/mcaiask` 只读问答在 QQ 端的消息表情回应由 `124`（`👌`）统一调整为 `476`（`[不是吧]`），与其余异步任务指令保持一致 |

## 0.20.9 发布说明

0.20.9 继续使用 `mcai-9`。本次改动仅涉及 A 端（AstrBot 插件），若 B 端、托管窗口与 Probe 0.5.0 已升级至 0.20.8，只需更新 A 端插件即可，无需重启 B 端、托管窗口或替换 Probe；从 0.20.7 或更旧版本升级仍请按[升级步骤](operations.md#升级步骤)配套更新。随 B 包提供的 Probe 0.5.0 构建与 0.20.8 相同。下载及校验见 [GitHub Release v0.20.9](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.20.9)。

| 模块 | 主要更新与修复（`4dd5cf5`） |
|---|---|
| 任务收尾与占用即时同步 | `/mcaidone` 改为等待后台取消与必要试服清理完成并立即同步刷新 B 端活动任务目录后再发「已验收，任务结束。」，看到结束提示后即可立刻重启 MC 服务端（不再受 15 秒事件轮询或后台经验总结影响）；`/mcaistop` 在修复进行中先提示安全步骤结束后停止，结算同步后统一发送中止并释放确认；任务绑定／切换目标时同步刷新 B 端占用，并在事件轮询在途占用变化时自动补推防止旧结果覆写 |
| 直接启停与异步响应消除延迟 | `/mcaiswitch` 与网页端启停前自动短暂等待同实例刚触发的收尾中任务完成（并对曾失败停滞的取消自动唤醒重试一次）及强制刷新 B 端占用；`/mcaiapply`、`/mcairesume` 及网页端对应入口在原工作协程收尾期间短暂等待，消除瞬时连发误报；发件箱新增事件即时唤醒机制，新消息入箱、手动重试及同群连续消息送达后立即触发发送，消除原 1 秒轮询延迟 |
| 异步群指令表情回应 | 为不立即同步回文字的异步任务指令（`/mcainew`、未暂停或带附件时的 `/mcaisay`、`/mcaiapply`、`/mcaipause`、`/mcairesume`、`/mcaistop`、`/mcaidone`）在校验受理后立即添加 QQ 表情回应 `[不是吧]`（编号 `476`，OneBot 支持 NapCat `set_msg_emoji_like` 与 Lagrange `set_group_reaction` 回退，不支持时静默记留痕不阻塞）；`/mcainew` 重名与 `/mcaisay` 拒收校验前置到附件下载与贴表情之前，同步指令与被拒绝指令不贴表情 |

## 0.20.8 发布说明

0.20.8 继续使用 `mcai-9`。请按[升级步骤](operations.md#升级步骤)配套更新 A、B 与托管窗口；随 B 包提供的 Probe 0.5.0 已同步重构并发读写、旧版本适配与停服落盘，请一并停服替换服务端中的同名 JAR。下载及校验见 [GitHub Release v0.20.8](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.20.8)。

| 模块 | 主要更新与修复（`6156436`） |
|---|---|
| 安全边界与审核解析 | 隐藏 `connection/test` 与设置接口的 `host_token` 回传并收紧 CurseForge API 凭据／URL 校验；`resolve_file` 拦截 Windows ADS 与保留设备名；`/mcaiask` 限制 `logs/**` 检索边界并增强敏感文件过滤与连续私钥脱敏；送审即时冻结规则快照与哈希（`REVIEW_VERSION = 7`），替换 BAT `shlex` 为适配引号／续行的命令解析，统一 PowerShell 解析与多指令控制台命令校验；试服链路检查、备份目录边界与 `prepared=True` 恢复覆盖校验补齐 |
| 状态机、恢复与群聊排版 | 修复终止中任务并发改态、`apply_plan`/`remote` 恢复护栏及 `mc_query`/`mc_test_server` 实例绑定守卫；修正 272k 上下文预算与驱逐回读；区分永久错误快速暂停并修正 `main` 请求、用量统计及日志导出并发问题；配置保存安全替换连接并延后清理旧连接；待批方案改用项目符号与独立脚本摘要支持多轮规划，超 `1800` 字转发消息改为完整分段发送；经验索引原子校验并对归档目录统一 `canonical_directory` 归一化 |
| B 端终端、调度与留证运维 | 托管终端重连不阻塞并绑定原连接回包，执行通道超时／断流及时清理并排空残帧；取消标志持久合并防进度覆盖；数据清理扩充完整引用保护，定时维护校验后台作业并支持替代链轮替；健康告警抑制共享盘重复提醒；主机设置与热重载共用锁并加入可选 `host_revision`，支持关闭试服窗口后释放工作区切换限制；月度日志先退场再归档，故障留证源文件限制 256 MiB／gzip 64 MiB |
| MCAI Probe 与诊断引擎 | Probe 所有协议文件启用 Windows 共享删除读取与原子替换重试；就绪检查隔离坏第三方 JAR；修复 1.16.5 `DISPLAYTEST`／`MPL-2.0`／强转／Spark 发送者保留及 1.7.10 世界判断，停服等待收尾并忽略迟到回调；打通 `heap_dump -> hprof_summary` 闭环并严格分离 `stdout`/`stderr`，修复分代 ZGC／Shenandoah 堆计算与单调时钟 CPU 统计 |
| 离线存档、设置页与发布流水线 | 修复 `WorldTools.scan` 管道错位与 SNBT 非有限浮点往返（实体／方块实体／点检查改用二进制 NBT），统一严格正则文件名校验、`bounds` 负坐标与多版本兼容，`region_prune` 候选改存磁盘并自动释放；文件查询支持取消与体积／行长上限，日志检索捕获 `zlib.error`；修正设置页隐藏必填校验、失败重试、`host` 版本同步、`=` 截断、离线备份盘容错与 `mc_web` XHTML 编码；发行收集与 `--package-only` 改用明确白名单，GitHub Release 改为先建草稿再逐项核对 SHA-256 后公开 |

## 0.20.7 发布说明

0.20.7 继续使用 `mcai-9`。请按[升级步骤](operations.md#升级步骤)配套更新 A、B 与托管窗口。随 B 包提供的 Probe 0.5.0 构建与 0.20.1 相同。下载及校验见 [GitHub Release v0.20.7](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.20.7)。

| 模块 | 主要更新与修复（`d801b90`） |
|---|---|
| 维度坐标自动定位 | 区块读写、扫描、检查与批量方块改写支持按 `dimension` 或 `world_path` 自动映射到对应区域／实体文件，覆盖现代命名空间维度、旧数字维度和 Bukkit 分世界目录，歧义目录显式报错 |
| 扫描冻结闭环与哈希校验 | 新增 `mc_nbt scan` 后台批量扫描（`playerdata`／`saved_data`／`glob`），与 `mc_region_scan` 共同落盘冻结目标清单并生成内容指纹，配合 `nbt_prune`、`region_prune`（`from_scan`／受限 `by_filter`）及 `expected_sha256` 执行严格核对、停服备份与单步原子清理；独立 AI 审核升级至 `REVIEW_VERSION = 6` |
| 全区方块扫描与批量改写 | `mc_region_scan` 新增全区 `dataset="blocks"`（按名称／旧数字 ID／范围筛选与分块计数）；`mc_region_blocks preview_batch` 与方案 `block_batch` 支持单步最多 1000 处跨区块方块批量预览与修改 |
| Java 筛选下推与深度条件 | `WorldTool.java` 下推实体类型、UUID 与三维范围筛选，计数模式跳过 SNBT 生成并直接使用原始二进制 NBT 计算 SHA-256；`match_condition` 支持列表通配 `*` 与 `contains`，`contains_item` 递归检索嵌套容器（兼容旧 `tag` 与现代 `components`） |
| 旧版 Anvil 与修复鲁棒性 | 完善标准 1.7.10 Anvil `Blocks/Data/Add` 12 位扩展 ID 与 `HeightMap` 写入及 `level.dat` FML 注册表映射；修复 `by_filter` 跨数据集字段越界、`state/value` 冲突显示、缺失区域文件显式 `path` 点检查与重建恢复，以及单条畸形 UUID 实体中断整块扫描的问题 |

## 0.20.6 发布说明

0.20.6 继续使用 `mcai-9`。请按[升级步骤](operations.md#升级步骤)配套更新 A、B 与托管窗口。随 B 包提供的 Probe 0.5.0 构建与 0.20.1 相同。下载及校验见 [GitHub Release v0.20.6](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.20.6)。

| 模块 | 主要更新与修复（`22b1de0`） |
|---|---|
| 设置页视图与样式 | 移除设置页 `index.html` 中「经验知识库」末尾残留的重复闭合片段，恢复「运行时规则」「数据占用」「诊断导出」处于 `.settings-content` 布局容器内并消除各页签底部的孤立空白输入框；补充单列 Grid 列宽约束、窄屏表格防溢出、`details.panel` 折叠间距及复选组与隐藏行底边框规则。 |

## 0.20.5 发布说明

0.20.5 继续使用 `mcai-9`。请按[升级步骤](operations.md#升级步骤)配套更新 A、B 与托管窗口。随 B 包提供的 Probe 0.5.0 构建与 0.20.1 相同。下载及校验见 [GitHub Release v0.20.5](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.20.5)。

| 模块 | 主要更新与修复（`6cf28ab`） |
|---|---|
| 方案展示与审批沟通 | 调整 `plan_text()` 输出顺序与中文步骤文案：先给简短说明再列中文执行步骤，隐藏内部会话/下载 ID 与本机端口并将 `verify` 与文件/NBT/区块动作译为自然中文；从工具参数描述、使用示例与独立审核规则双向解绑，避免主模型在 `mc_propose.summary` 中堆砌防御性核验长文。 |
| 群聊提示与只读问答 | 精简主提示词、内置示例与[运行规则模板](configuration.md#运行时规则)，消除重复条文与纯预告废话，调整群内答复与 `/mcaiask` 只读问答为稳重简短的口语化表达；为 `mc_say`、试玩邀请、步数上限与 `final` 等待状态通知补齐管理员 `@` 提醒和更清晰的暂停续接提示。 |
| 内存诊断与导出 | 新增 `diagnostics memory-trend` 持续采样及附带内存 JFR，支持带管理员反馈同意和独立审核的 `diagnostics heap-dump`，完善 `hprof-summary` 对 `.hprof.gz` 流式读取及大文件预算判断；设置页「诊断导出」默认输出精简 ZIP（可按需勾选包含原始 API 请求报文与流式分片）。 |
| 上下文缓存与白名单 | 改进历史软裁剪为按完整工具组外部化以保留提示缓存，并允许已确认的隔离试服直接执行白名单只读控制台命令免审下发。 |

## 0.20.4 发布说明

0.20.4 继续使用 `mcai-9`。请按[升级步骤](operations.md#升级步骤)配套更新 A、B 与托管窗口。随 B 包提供的 Probe 0.5.0 构建与 0.20.1 相同。下载及校验见 [GitHub Release v0.20.4](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.20.4)。

| 模块 | 主要更新与修复（`640f69f`） |
|---|---|
| `/mcaiserver` 与群指令 | 修复 `server_status` 读取超过 `12000` 字符落盘为 `reference` 产物索引的 Probe `metrics` 样本时未解包导致的 `KeyError: 'tick_ms'`，改为分页读取 `/jobs/{id}/artifact` 还原完整样本，并兼容 `tick_ms` 为空或缺失；修复群指令未捕获异常被 `finally` 中的 `stop_event()` 静默吞没的问题；`group_ids` 与故障通知路由统一过滤空白及空字符串项。 |
| `/mcaiask` 只读问答 | 加固只读问答隐私脱敏与敏感文件拦截，屏蔽或脱敏玩家 IP、密钥、Token 及宿主机用户路径（游戏内坐标与实体等排障信息照常回答）；OneBot 端受理 `/mcaiask` 时先发送表情回执。 |
| 群控启停与设置页 | 新增 `/mcaiswitch 实例ID start\|stop\|restart\|forcestop\|forcerestart [confirm]` 群控正式服启停与一次性强停确认单机制，设置页同步支持强制启停控制与不确定提交核对。 |
| 审核、试服与诊断工具 | 完善多轮提案 `continuation` 范围说明，补充仅试服验证结案及免试玩授权证据校验；增强审核脚本路径/语法解析证据、`memory_jfr` 紧凑摘要、`hprof-summary` 头帧完整性校验、后台等待即时唤醒与诊断边界；精简运行规则并统一发版校验脚本。 |

## 0.20.3 发布说明

0.20.3 继续使用 `mcai-9`。请按[升级步骤](operations.md#升级步骤)配套更新 A、B 与托管窗口。随 B 包提供的 Probe 0.5.0 构建与 0.20.1 相同。下载及校验见 [GitHub Release v0.20.3](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.20.3)。

| 模块 | 主要更新与修复（`c4ca507`） |
|---|---|
| `/mcaiask` 只读问答 | 改为 `/mcaiask 问题` 纯问题格式，由模型结合实例说明绑定唯一服务端；问题信息不足以判断目标服务端时回复不知道是哪个服务端、不予作答。新增 `ask_max_steps`（默认 10 步）与 `ask_timeout_seconds`（默认 180 秒）配置项。 |
| 设置页与服务端配置 | 将原「服务端」拆分为「运行概览」与「服务端配置」独立页面，改善全页面主次层次、按钮间距及模型用量表与明细弹窗排版。新建服务端卡片默认预设停服超时 180 秒、开启主动保留故障现场、关闭窗口/磁盘/Probe 告警并将瓶颈 MSPT 阈值设为 66 ms。 |

## 0.20.2 发布说明

0.20.2 继续使用 `mcai-9`。请按[升级步骤](operations.md#升级步骤)配套更新 A、B 与托管窗口。随 B 包提供的 Probe 0.5.0 构建与 0.20.1 相同。

| 模块 | 主要更新与修复（`0efcb01`） |
|---|---|
| 经验知识库 | 设置页支持搜索和预览案例、编辑 Markdown、人工新建和删除案例，并管理目录关联或直接编辑索引。 |
| 模型用量与价格 | 设置页展示最近 30 天总量和非任务用量，支持查看单个任务的阶段明细。价格目录优先从 models.dev 同步，失败时尝试 models.opencode.ai；费用按已保存单价估算。 |
| 告警 | 设置页支持按实例和事件类型筛选历史及查看详情。B 自动清理已删除、换目录或停用告警的活跃状态，历史仍按留证库容量保留。 |
| 隔离试服 | B 全局只允许一个试服打开窗口或运行。设置页可查看活动试服，停服后可关闭试服窗口释放名额。 |
| 配置热重载 | B 通过 `update_config` WebSocket 消息同步配置给托管窗口；有操作正在执行时保留原配置快照，实例目录、Java 或编码变更在停服重开窗口后生效。 |
| JFR 诊断 | `chunk_jfr` 新增 `notify_user`，默认 `false`，需要玩家配合复现时可开启开录提醒。`memory_jfr` 与区块录制分开跟踪，不再发送区块录制提醒。 |

## 0.20.1 发布说明

0.20.1 继续使用 `mcai-9`。升级时配套更新 A、B 与托管窗口。Probe 仍为 0.5.0；如需本版改进，请停服后用本版 B 包中同名的 JAR 替换旧文件。下载及校验见 [GitHub Release v0.20.1](https://github.com/KNaiFen/astrbot_plugin_mcai/releases/tag/v0.20.1)。

| 模块 | 主要更新与修复 |
|---|---|
| 主机与群命令（`d977924`） | B 运行时窗口标题显示 `MCAI-HOST`，退出恢复原标题。群提示用引号分隔可复制命令；拼错、误加空格或漏写分隔时提示正确写法。排查提示引导用已有引用续读大结果，避免原样重查。 |
| 卡顿与 JVM 内存（`64623f4`） | Probe 提供全服／维度阶段计时、主线程 CPU 与 GC 停顿、内存池和近期回收数据，以及已加载实体的定向诊断。B 增加 JFR 内存摘要、类直方图和 HPROF 汇总；spark 仍可作为独立的采样来源。 |
| 模拟玩家（`5d4a721`） | 八个目标支持移动、传送、朝向、潜行和主手交互，返回小数位置与区块就绪状态。可选游戏模式、无敌和跳过原版玩家数据写入；已有同名数据时拒绝以临时模式创建。 |
| 区块归因与热点（`02b7a57`） | 提供已加载区块的计划刻积压和区块阶段独占墙钟榜，区分方块／流体计划刻、随机与区块 tick、刷怪及实体等类别。对象跨区仍按身份合并；采样达到容量上限时报告省略和淘汰。 |
| Mixin 兼容（`fceeff9`） | 区块阶段改用可组合的 MixinExtras 包装，Forge 1.16.5 使用明确的目标方法并限制在服务端主线程。已在八个安装目标及 CatServer 1.16.5 隔离服复核。 |

诊断参数、版本差异和模拟玩家命令见 [Probe 使用说明](probe.md)及[JVM 查询说明](queries.md)。

## 0.20.0 发布说明

0.20.0 使用 `mcai-9`。随 B 包提供的 Probe 标记为 0.5.0，包含高压开销优化及八目标模拟玩家通道修复。

| 模块 | 主要更新与修复 |
|---|---|
| Web 管理控制台 | B 端新增管理接口；A 端设置视图新增「任务看板」「经验知识库」「数据占用与清理」「作业与下载管理」及单选按项能力测试交互。 |
| 上下文架构与压缩 | 稳定主系统提示与工具前缀（动态时间信息移出系统提示），对 Responses 主请求、独立审核与审核反馈整理启用任务范围缓存键；实施 75% 软瘦身（SQLite 存根外置）与 85% 分批交接摘要两级压缩。 |
| 工具输出与知识检索 | 强化作业静态元数据去重、ANSI 清理、9,000／14,000 字符大结果外置与分页续读、日志异常聚类去重及大 NBT 分层展开；`mc_knowledge` 拆分为绑定时紧凑索引与按编号按需读取全文。 |
| 归档回填与审核容量 | `/mcaidone` 归档按主载荷优先合并作业连续 `output` 分块并按净预算回填近期 Tier-1 存根，保证精确数值进入总结请求与经验文档；独立审核前压缩过长反馈并保留原始 `tool_call` 证据，遇到 `context_length_exceeded` 时缩减证据视图而非放行或重放。 |
| 脚本审核提示 | 明确 `script_files` 始终相对于实例根目录解析、不随 `cwd` 变化；遗漏或误填子目录路径时提示正确的实例根目录相对路径并阻止原样重复失败。 |
| Probe 0.5.0 | 优化高压下的主线程与后台采样开销，补齐并验证 Forge 1.7.10／1.16.5／1.19.2／1.20.1／1.21.1、Fabric 1.20.1／1.21.1 与 NeoForge 1.21.1 共八个目标的模拟玩家网络通道。 |

## 0.19.1 修复记录

0.19.1 是维护版本，A、B 与托管窗口继续使用 `mcai-9`。从 0.18.0 或更旧版本升级时已要求配套更新，随 B 包提供的 Probe 仍标记 0.5.0。

| 编号 | 修复或说明 |
|---|---|
| AUD-01 | 跨盘恢复先按卷检查剩余空间，再校验候选并替换；替换失败时保留原目录和候选。 |
| AUD-02 | `scheduled_backup_dir` 省略、留空或只含空白时使用 `data_dir/backups`。 |
| AUD-03 | 在线备份从本次 `save-all flush` 对应的控制台游标之后查找完成回执。 |
| AUD-04 | 正式发布区分已准备和 B 已受理；断线先查原编号，只有证据充分才以原参数补交。 |
| AUD-05 | 托管命令发送、查单及退出等待有明确期限；到期保留原编号和未知状态。 |
| AUD-06 | 调度遇到暂时的 SQLite 错误会退避，持续故障会显示降级；一个实例的窗口等待不阻塞其他实例。 |
| AUD-07 | 收到通知即入发件箱并同时推进游标，一个群离线不会挡住其他群。 |
| AUD-08 | 日志只从行首识别时间；坏时间头标为未知，正文和堆栈不会中断查询。 |
| AUD-09 | 实例配置验证通过后再原子替换；留证容量保存后若应用失败，页面显示已保存值和运行上限。 |
| AUD-10 | Probe 在游戏主线程采集快照，历史统计在后台聚合，避免拖慢心跳和取消。 |
| AUD-11 | 0.19.0 审计整改先纠正监控范围说明；后续 `c8987d4` 将配置的另卷定时备份盘纳入磁盘空间告警，并在设置页单列占用。当前规则见[故障留证与通知](configuration.md#故障留证与通知)。 |
| AUD-12 | 文档明确 A 在插件启动时校验 PowerShell 7.3+；启动行为保持不变。 |
| AUD-13 | 源码 ZIP 附带构建清单，无 Git 的解包目录也可构建；三个候选 ZIP 校验后才替换旧产物。 |
| AUD-14 | 工作区列表和文本支持续页，文本按字符边界读取，后台处理文件 I/O。 |
| AUD-15 | 点恢复优先复用已核实空闲的扇区，保留其他区块的原始字节。 |
| AUD-16 | 审核说明明确只比较 Java 路径和停服命令；比较逻辑不变。 |
| AUD-17 | 修正 Probe 检查脚本的断言格式，恢复 Ruff 格式检查。 |
| AUD-18 | 通知游标保存留证库标识及末事件，换库或发现游标超出高水位时重新读取留存事件。 |
