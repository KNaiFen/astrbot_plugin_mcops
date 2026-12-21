# 查询命令与按需帮助

[使用索引](README.md) · [运行维护](operations.md)

AI 通过 `mc_query` 查询当前绑定实例的文件、日志、JAR、存档和进程。群内仍用自然语言提出目标，无须手写这些内部命令。

## 查看帮助

`mc_query` 的 `argv` 是参数数组，从查询类别开始；不填写 `mcai`、`query`、实例 ID 或安装路径。路径中的中文、空格、反斜杠均放在同一个字符串中。

```json
{"argv":["--help"]}
{"argv":["files","read","--help"]}
{"argv":["nbt","select","--help"]}
```

顶层帮助列出类别，类别及子命令帮助说明用途、必填参数、单位和示例，并显示已定义的取值范围和默认值。布尔开关采用 `--regex`／`--no-regex` 等形式；数组和对象作为 JSON 字符串传入。输入错误时沿返回的具体用法修正，不重新收集已有效证据。

检索词以负号开头时，也可独立传入，例如 `["files","search","--glob","*.log","--query","-241,-318"]`。检索词若与当前子命令的选项同名，用等号传入，例如 `--query=--help`。

## 常见查询

| 目标 | 类别与用法 |
|---|---|
| 读取配置 | `files read --path server.properties --line-count 30` |
| 查找文件 | `files find --glob config/**/*.toml` |
| 检索文本 | `files search --glob config/**/*.toml --query timeout` |
| 定向查询日志 | `logs search --query Exception --glob logs/**/*.log*` |
| 近期玩家在线时长与排行 | `logs sessions --hours 72 --top 20` |
| 查看独立 NBT 结构 | `nbt read --path level.dat --nbt-path '["Data"]' --view children` |
| 跨玩家／独立 NBT 检索 | `nbt scan --scope playerdata`、`nbt scan --scope saved_data --query village` |
| 区域存档／方块查询 | `region-nbt`、`region-blocks` |
| 批量方块修改预览 | `region-blocks preview-batch`，参数见[批量方块预览](#批量方块预览) |
| 区域检查、导出或扫描 | `region-check`、`region-export`、`region-scan` |
| 实例进程与 JVM 采样 | `diagnostics process`、`diagnostics jvm --samples 1` |
| 新图生成或区块存盘时卡顿 | `diagnostics chunk-jfr` 默认静默录制 60 秒，沿后台结果读取 |
| GC 停顿、分配热点与老对象 | `diagnostics memory-jfr --duration-seconds 25`，允许 10–60 秒，需 JDK 11+，与当前 Probe 慢拍对齐 |
| 持续观察内存与 GC | `diagnostics memory-trend --duration-seconds 300 --interval-seconds 60`，静默采样 |
| 实时类实例和字节排行 | `diagnostics class-histogram --top 30`，可能暂停 JVM，按需执行 |
| 采集在线堆转储 | `diagnostics heap-dump --pid 1234 --admin-feedback-id 实际反馈编号`，群内任务须管理员明确同意并通过独立审核 |
| 已有堆转储的持有链 | `diagnostics hprof-summary --path dumps/capture.hprof.gz`，流式读取已有 `.hprof` 或 `.hprof.gz` |
| 查已留证的故障 | `incidents list`；按返回的事件编号用 `incidents show`、`incidents console` 定向查看 |

群里只需描述问题，例如「生存服刚才崩了」或「一跑新图就卡」。Agent 会自己挑选查询。只有需要玩家或管理员当场进服复现时，任务内的 `diagnostics chunk-jfr` 才传 `--notify-user`；A 观察到录制已开始且尚未结束时在任务群提醒一次，然后继续读取结果。直接在 B CLI 运行没有任务群可通知；内存 JFR 始终没有复现提醒，结果直接附带 GC 次数、Full GC、GC 后堆趋势、Top 分配热点和老对象样本数等紧凑摘要，完整分析仍可按引用分页读取。JFR 报告区分不支持、录制期间未观察到和录制不完整；`hprof-summary` 严格校验 HPROF 文件头、记录帧与分段结束标记完整性。区块生成有实测时长；区域读写只提供时间点、次数与字节数。

内存趋势允许采样 120–1200 秒、间隔 30–120 秒，默认分别为 300、60 秒。优先用 Probe 读取堆、GC 和服内指标；Probe 不可用时保留进程采样，有可用 `jcmd` 则补采堆概要。结束后默认附加 30 秒内存 JFR（允许 10–60 秒），可用 `--no-include-jfr` 关闭。堆转储可用 `--compress` 直接生成 `.hprof.gz`；通过群内任务执行时，顶层 `evidence_ids` 引用已结算的 `process` 或 `jvm` 结果供审核。

`/aiask` 的 JVM 诊断只开放 `process` 和 `jvm`；内存趋势、JFR、堆转储和离线分析通过排障任务使用。问答也可用 `mc_inventory` 核对离线实例的模组、插件和数据包。可选 `query` 按组件 ID、名称、路径或来源做不区分大小写的子串过滤，保留对应的问题发现；过滤结果不能用作全量基线或运行时比较。问答不接受 `baseline_job_id`。

例如 AI 的读取参数为：

```json
{"argv":["files","read","--path","server.properties","--line-count","30"]}
```

NBT 的路径、选择器与相对路径配合示例：

```json
{"argv":["nbt","select","--path","playerdata/player.dat","--nbt-path","[\"Inventory\"]","--selector","{\"by\":\"slot\",\"slot\":0}","--relative-path","[\"id\"]"]}
```

先查看 `children` 得到真实结构，再按 UUID、方块实体位置、Slot 或字段匹配选中对象。相对路径从所选对象内开始。SNBT 的值保留类型，例如 `1b`、`2L` 和带引号字符串；修改预览中的 `expected=null` 仅表示已核实新字段不存在。

读取超长 NBT String 时，value 视图返回 text；使用 next_offset 作为下一次 --offset，按 Unicode 字符计。太大的 NBT 容器返回截断预览、字节数或其下界，以及可展开的子节点概览。沿原路径用 `children` 逐层查找，再按需读取具体字段；多条结果按返回的续页偏移继续。区域 NBT 的 `read` 可直接读取大 `.mcc` 的指定路径；方块查询读取方块所需的数据，单点查询可带回该坐标的方块实体。独立 NBT 文件原始内容或 gzip 解压后超过 64 MiB 时会报错。

区域 NBT 的 `x/z` 使用全局区块坐标；单点方块读取的 `block-x/y/z` 使用全局方块坐标。存档查询反映已保存数据，活动现场通过 Probe 查询。

日志默认按完整多行异常归组，返回次数、时间范围和首条原文。tick、耗时、UUID 和实体坐标等抖动不会单独开组，端口和普通错误码仍区分。时间仅从行首日志头解析；正文与续行继承本条事件时间，损坏的时间头标为时间未知。返回 `partial: true` 时，计数只覆盖已扫部分；缩小文件名或时间范围再查。查询和预览不会执行生产修复；实际修改继续提交方案，经审核和批准后执行。

`logs search` 优先查 `latest.log`，再查从新到旧的日期归档，最后查其他辅助日志。超长行或超大事件会单独报告，后续仍可扫描。普通日志超过剩余额度时优先查尾部；`files tail` 对超过 64 MiB 的文本也只查尾部，窗口长行没有原始行号，无法按行续读。

`files read --path world/stats/player.json --start-line 1 --line-count 1` 定位长行；把 `next_offset` 用作下次的 `--offset`。正偏移只允许读取一行，省略 `--line-count` 时自动按一行处理。问答先对整行脱敏再计算偏移，超过脱敏上限不返回正文。`files search --result lines` 对长行给出匹配片段和 `match_offset`，可用路径、行号和附近偏移回读；`count` 或 `files` 则返回文件级结果。

搜索触限时，按返回的 `next_after_file` 和可选的 `next_after_line` 分别传 `--after-file` 和 `--after-line`。日志事件和文件级结果不从文件中间续扫。没有可用游标时可缩小 `--glob`。任务中先沿 `next_call` 读完当前作业，再沿它发起下一页查询；旧 B 若提示续页不支持，请配套更新 B 主机程序。

`logs sessions` 默认统计过去 72 小时的完整会话，`--hours` 可设 1–720，`--start-time` 优先于它，`--end-time` 默认当前时间。时间用 B 本地 ISO 格式，最长 30 天。`--player` 按精确游戏 ID 返回会话明细；`--top` 允许 1–100，默认 20。默认只读 `latest.log` 和按日期归档的普通或 gzip 日志，`--glob` 可收窄到 `logs/` 内，`--encoding` 默认 UTF-8。

```json
{"argv":["logs","sessions","--hours","168","--top","10"]}
{"argv":["logs","sessions","--start-time","2026-11-20T18:00:00","--end-time","2026-11-21T02:00:00","--player","Steve"]}
```

统计以服务端上下线记录为准，含挂机；停服会结算当时已记录的在线会话。续页沿用首次解析的起止时间，只统计本段内闭合的会话，各页不能直接合成整个时间窗的排行。未配对或截断的会话不补算时长，`partial` 和 `truncated_reason` 表示扫描触及上限。日志缺失会缩小可核实的范围。询问历史在线**人数**分布时，`/aiask` 会优先使用本群或显式共享的监控趋势；缺测时间不计为零。`logs sessions` 提示 B 版本不支持时，请配套更新 B 主机程序。

`files tail` 可在一页容纳时仍按原顺序输出；需要多页时，首页直接包含文件最末尾，继续翻页查看更早的尾行（`tail_order: eof_first`）。每页内仍按原文件顺序阅读。

`files find` 最多返回 10,000 个匹配文件；发现更多时返回 `partial: true` 和 `truncated_reason: find_limit`，可用更具体的 `--glob` 缩小范围。世界自动发现和数据包清单会忽略大小写跳过插件、网页地图、备份、日志和缓存等目录；数据包清单也跳过区块、实体、兴趣点和玩家数据目录。文本补丁的预览和应用都只接受不超过 16 MiB 的目标文件。

## JAR 与 ZIP 检视

`jar` 只读当前实例目录内的 `.jar` 或 `.zip`。用 `--nested-jar` 指定归档中的嵌套 JAR 条目。普通群成员用 `/aiask` 时仅可列条目或看类声明，敏感路径与条目会被过滤，常量池字面值不会返回。

A 工作区的 `jar_entries`、`jar_search`、`jar_diff`、`mapping_lookup` 均按 `next_call` 读取连续结果页。

| 子命令 | 用法 |
|---|---|
| `list` | 列出名称、大小，`--glob` 匹配条目，`--offset` 从 0 开始，`--limit` 默认 100。按 `next_offset` 续读。 |
| `read` | 用 `--entry` 读取 UTF-8 文本资源，`--start-line` 从 1 开始，`--line-count` 默认 200。多行按 `next_start_line` 续读；长行用 `--line-count 1` 和 `next_offset` 按字符续读。 |
| `symbols` | 用 `--class-names` 传 1–10 个 Java 类名，返回类、父类、接口、字段、方法声明及有界常量池摘要。单类可按 `next_offset` 继续，每页 `--limit` 为 1–200（默认 100）。签名使用 JVM 描述符；需要完整反编译或补丁时用 A 的工作区。 |
| `search` | 用 `--query` 搜类符号或文本，`--scope` 可选 `all`、`classes`、`resources`，默认 `all`；支持 `--regex`、`--case-sensitive`、`--glob` 和 `--include-nested`，`--limit` 默认 50，按 `next_offset` 续读；`scan_truncated` 表示未扫完整个大型资源。 |

```json
{"argv":["jar","list","--path","mods/example.jar","--glob","META-INF/*"]}
{"argv":["jar","read","--path","mods/example.jar","--entry","META-INF/mods.toml"]}
{"argv":["jar","symbols","--path","mods/example.jar","--class-names","[\"com.example.Mod\"]"]}
{"argv":["jar","search","--path","mods/example.jar","--query","example","--include-nested"]}
```

查询由 B 在后台执行，大结果有界返回，未完成时沿原后台编号等待或取消。若提示 B 不支持 JAR 查询，请配套更新 B 主机程序。

## 维度与坐标自动定位

先用 `mc_status` 查看实际世界路径。区域查询可提供明确的 `--path`，也可省略文件名，用 `--dimension` 和坐标解析已存在区域；多世界时用 `--world-path` 指定世界根目录或实际维度目录。自动定位的查询仍须提供 `--dimension`，不能仅凭 `--world-path`。单点方块用 `--block-x/y/z`，区域NBT用全局区块 `--x/--z`；点检查／导出可用区块坐标或 `--block-x/--block-z` 二选一。负坐标向下取整，例如方块 `(-1,64,-1)` 位于区块 `(-1,-1)`、区域 `r.-1.-1`。

```json
{"argv":["region-blocks","read","--dimension","minecraft:overworld","--block-x","-1","--block-y","64","--block-z","-1"]}
{"argv":["region-blocks","read","--world-path","world/DIM-1","--dimension","minecraft:the_nether","--block-x","1","--block-y","64","--block-z","1"]}
{"argv":["region-nbt","read","--dimension","-1","--dataset","region","--x","-1","--z","-1","--view","children"]}
{"argv":["region-nbt","read","--dimension","minecraft:overworld","--dataset","entities","--x","0","--z","0","--view","children"]}
```

标准维度为 `minecraft:overworld`、`minecraft:the_nether`、`minecraft:the_end`；旧版（含1.7.10）支持数字 `0/-1/1/其他整数` 或 `DIM<number>`，模组维度 `mod:dimension` 对应 `dimensions/mod/dimension`。发现范围包括Bukkit分离世界，例如下界实际目录可为 `world_nether/DIM-1`。世界与维度条件须唯一匹配；返回多个候选时，用返回的实际目录补充 `--world-path`，或以明确 `--path` 查询单文件。自动定位不创建未保存的区块或区域；物理 `--dataset` 为 `region/entities/poi`，默认 `region`，其中仅 `region` 在 `.mca` 不存在时回退 `.mcr`。`region-blocks`固定读取方块区域，不接受这个物理 `--dataset`。

区域扫描只传 `--world-path` 时，填写实际维度目录，例如下界是 `world/DIM-1`；也可用 `--world-path world --dimension minecraft:the_nether` 从世界根目录定位。扫描的 `--dataset` 表示逻辑数据类型，和单文件查询的物理目录选项不同：

```json
{"argv":["region-scan","--world-path","world/DIM-1","--dimension","minecraft:the_nether","--dataset","blocks","--name","minecraft:chest","--bounds","[-32,0,-32,31,255,31]","--result","by_chunk"]}
```

## 独立NBT扫描

`nbt scan` 启动 `nbt_scan` 后台工作。`--scope playerdata` 默认在唯一主世界的 `playerdata/*.dat` 查找，多世界时用 `--world-path` 指定主世界目录；`saved_data` 默认扫描发现维度下的 `data/*.dat`，可用 `--world-path/--dimension` 收窄到唯一目录；`glob` 必须带 `--glob` 指明实例内文件模式，可用于其他位置的NBT。它不会把文件当作普通文本检索。

```json
{"argv":["nbt","scan","--scope","playerdata","--world-path","world","--nbt-path","[\"Inventory\",\"*\"]","--contains-item","{\"id\":\"mod:gem\"}"]}
{"argv":["nbt","scan","--scope","saved_data","--query","village","--result","by_file"]}
{"argv":["nbt","scan","--scope","glob","--glob","world/playerdata/*.dat","--nbt-path","[\"EnderItems\",\"*\"]","--contains-item","{\"id\":\"minecraft:diamond\"}"]}
```

`--nbt-path` 先选择节点；`--query` 在其下按忽略大小写的字段名或字符串子串搜索，命中节点再接受 `--conditions/--contains-item` 过滤。`--contains-item` 递归查嵌套Compound和列表中的物品 `id`，包含容器内的容器、旧 `tag` 与现代 `components`；可附成对的 `nbt_path/value` 或 `conditions` 限定物品自身字段，递归超过32层报错。它筛选外层扫描对象；要以背包物品为冻结目标，应先用 `--nbt-path '["Inventory","*"]'` 选中物品。

`--result` 可为默认的 `list`、按文件计数 `by_file` 或按NBT标签类型计数 `by_type`，三者默认冻结目标；纯查询可加 `--no-capture-targets`。列表最多显示 10,000 行；冻结时继续采集完整目标，不冻结时到达上限即停止。沿原 `job_id` 续读；读取期间文件变化会失败。`/aiask` 也跟踪本次问答启动的 `nbt_scan`，结束时取消尚未结算工作。

## 区域扫描与冻结清单

`region-scan --dataset` 支持 `entities/block_entities/chunks/poi/blocks`。`--bounds` 为全局方块 `[minX,minY,minZ,maxX,maxY,maxZ]`，边界包含端点。`blocks` 可用注册名 `--name` 或0–4095的旧数字 `--legacy-id` 筛选，按 `list/by_type/by_state/by_chunk/top_chunks` 返回坐标、类型、完整状态或区块计数；旧数字注册名检索依赖 `level.dat` 的FML映射。扫描只计已存储方块，不主动加载区块，也不代表实时耗时。

```json
{"argv":["region-scan","--dimension","minecraft:overworld","--dataset","blocks","--name","minecraft:chest","--bounds","[0,0,0,31,255,31]","--result","by_state"]}
{"argv":["region-scan","--world-path","world","--dataset","block_entities","--contains-item","{\"id\":\"mod:gem\"}","--result","list"]}
{"argv":["region-scan","--world-path","world","--dataset","block_entities","--conditions","[{\"path\":[\"Items\",\"*\",\"id\"],\"op\":\"eq\",\"value\":\"\\\"mod:gem\\\"\"}]","--capture-targets","--result","by_type"]}
```

实体／方块实体的 `--conditions` 支持 `exists/not_exists/eq/ne/gt/ge/lt/le/contains`；`exists/not_exists` 只需 `path`，其余需带类型SNBT字符串 `value`。路径里的 `*` 仅展开列表／数组，`exists` 有任一路径命中即可，`not_exists` 要求无任何路径命中，多个条件全部满足。`contains` 对字符串检查子串、对列表／数组检查带类型元素、对Compound检查字符串键。`--contains-item` 用法与独立NBT扫描相同；这些NBT过滤不应用于 `dataset=blocks`，方块按名称、数字ID及范围筛选。实体类型、UUID、范围及 `exists/not_exists` 条件先在Java流式过滤；无复杂NBT条件和容器检索的计数模式在Java端直接汇总。

区域扫描对 `entities/block_entities/blocks` 的 `list` 默认冻结完整目标，计数模式加 `--capture-targets` 才冻结。列表最多显示 10,000 行；若用 `--no-capture-targets` 关闭冻结，达到上限时提前结束并标明结果不完整。原后台目录内的 `targets.json` 保存精确文件、坐标／NBT路径与标签SHA-256，`manifest.json` 保存数量、文件范围和样本。摘要的 `target_fingerprint` 是目标清单内容哈希，后续提案以原 `job_id` 作为 `scan_job_id`、该指纹作为 `manifest_sha256`；不要计算 `manifest.json` 文件哈希替代。分页只限制展示，实际清理消费完整清单。

只有同实例、同目录已完成且非 `partial` 的清单可用于 `region_prune/nbt_prune`。提案还须明确删除／设置完整对象或 `relative_path` 字段；执行会复核冻结对象旧值。`region_prune by_filter`另可在停服后按明确范围筛选，必须声明匹配上限；具体字段与备份边界见扫描与冻结清理。

## 批量方块预览

`region-blocks preview-batch` 的 `--changes` 为1–1000项JSON数组，每项用全局 `block_x/block_y/block_z`、完整带类型SNBT `state`，以及 `expected` 或 `expected_sha256`。哈希来自方块扫描中的状态标签SHA-256，不是SNBT文本哈希；两个旧值条件同时提供时都须匹配。示例中的旧状态须换成实际查询结果：

```json
{"argv":["region-blocks","preview-batch","--dimension","minecraft:overworld","--changes","[{\"block_x\":1,\"block_y\":64,\"block_z\":1,\"expected\":\"{Name:\\\"minecraft:stone\\\"}\",\"state\":\"{Name:\\\"minecraft:air\\\"}\"}]"]}
```

也可用 `--path world/region/r.0.0.mca` 固定一份区域文件；自动定位时按实际区域与区块分组，重复坐标拒绝。预览不落盘，实际修改通过 `mc_propose` 的 `block_batch`。类型变化且存在方块实体时，每项须用 `remove_block_entity` 提交完整旧SNBT。标准Anvil `Blocks/Data/Add`支持0–4095数字ID与0–15元数据；未知扩展数组仍拒绝方块写入，MCR列式方块仍只读，详见方块边界。

## 结果与后续操作

返回沿用 `ok/data`、证据引用及 `next_call`。后台状态由 `data.status` 表示，`complete` 说明读取范围；发起查询后沿原 `job_id` 等待和续读，`mc_job_wait` 在有新增输出事件或任务结束时立即返回。长字段先看概览，用路径或文本定位取回必要部分。未知执行状态沿原 `operation_id` 查询，不换编号重跑。

全部任务工具（含控制台、Probe 诊断、查询、提案、网页、下载、工作区、试服与 MOD 搜索）均固定常驻在任务工具列表中，可直接调用；详细参数说明、示例与专项操作指引通过 `mc_tools` 按需查阅。安装更新保留用户编辑的运行时规则文件。

## 在 B 的虚拟环境中运行

CLI 与 AI 入口使用相同参数解析和底层查询。无需全局安装或修改系统 PATH：

```powershell
& 'D:\MCAI\.venv\Scripts\python.exe' -m mcai --config 'D:\MCAI\host.json' query cti files read --path server.properties --line-count 30
& 'D:\MCAI\.venv\Scripts\python.exe' -m mcai query cti nbt select --help
```

子命令帮助无需连接 B。普通查询返回 JSON；耗时工作可能返回后台任务句柄，AI 任务通过现有后台与产物工具续读。

B 也会拒绝缺少非空 `--admin-feedback-id` 的堆转储请求；反馈身份核对和独立审核在 A 的群任务流程中进行。
