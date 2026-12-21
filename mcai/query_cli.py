"""One argument grammar for model queries and the installed MCAI CLI."""

import argparse
import json
import re

from jsonschema import validate

from .tool_arguments import (
    BACKGROUND_QUERY_TOOLS,
    arguments_for,
    model_continuations,
    query_position,
)
from .tool_schemas import QUERY_TOOLS

QUERY_COMMANDS = {
    "files": "mc_files",
    "logs": "mc_logs",
    "jar": "mc_jar",
    "nbt": "mc_nbt",
    "region-nbt": "mc_region_nbt",
    "region-blocks": "mc_region_blocks",
    "region-check": "mc_region_check",
    "region-export": "mc_region_export",
    "region-scan": "mc_region_scan",
    "diagnostics": "mc_diagnostics",
    "incidents": "mc_incidents",
}
EXAMPLES = {
    "jar": [
        ["jar", "list", "--path", "mods/example.jar", "--glob", "META-INF/*"],
        ["jar", "read", "--path", "mods/example.jar", "--entry", "META-INF/mods.toml"],
        [
            "jar",
            "symbols",
            "--path",
            "mods/example.jar",
            "--class-names",
            '["com.example.Mod"]',
        ],
        [
            "jar",
            "search",
            "--path",
            "mods/example.jar",
            "--query",
            "example",
            "--include-nested",
        ],
    ],
    "incidents": [
        ["incidents", "list"],
        ["incidents", "console", "--id", "实际故障编号", "--query", "Exception"],
        [
            "incidents",
            "file",
            "--id",
            "实际故障编号",
            "--attachment",
            "详情返回的附件编号",
            "--tail",
        ],
    ],
    "files": [
        ["files", "read", "--path", "server.properties", "--line-count", "30"],
        ["files", "search", "--glob", "config/**/*.toml", "--query", "timeout"],
    ],
    "logs": [
        ["logs", "search", "--query", "Exception", "--glob", "logs/**/*.log*"],
        ["logs", "sessions", "--hours", "72", "--player", "Steve"],
    ],
    "nbt": [
        [
            "nbt",
            "read",
            "--path",
            "level.dat",
            "--nbt-path",
            '["Data"]',
            "--view",
            "children",
        ],
        [
            "nbt",
            "select",
            "--path",
            "playerdata/player.dat",
            "--nbt-path",
            '["Inventory"]',
            "--selector",
            '{"by":"slot","slot":0}',
            "--relative-path",
            '["id"]',
        ],
    ],
    "region-nbt": [
        [
            "region-nbt",
            "read",
            "--path",
            "world/region/r.0.0.mca",
            "--x",
            "0",
            "--z",
            "0",
            "--view",
            "children",
        ]
    ],
    "region-blocks": [
        [
            "region-blocks",
            "read",
            "--path",
            "world/region/r.0.0.mca",
            "--block-x",
            "1",
            "--block-y",
            "64",
            "--block-z",
            "1",
        ]
    ],
    "region-check": [
        [
            "region-check",
            "--path",
            "world/region/r.0.0.mca",
            "--x",
            "0",
            "--z",
            "0",
            "--include-related",
        ]
    ],
    "region-export": [
        ["region-export", "--path", "world/region/r.0.0.mca", "--x", "0", "--z", "0"]
    ],
    "region-scan": [
        [
            "region-scan",
            "--world-path",
            "world",
            "--dataset",
            "entities",
            "--bounds",
            "[0,0,0,31,255,31]",
            "--result",
            "by_type",
        ],
        [
            "region-scan",
            "--world-path",
            "world",
            "--dataset",
            "entities",
            "--conditions",
            r'[{"op":"eq","path":["Tags","*"],"value":"\"keep\""}]',
        ],
    ],
    "diagnostics": [
        ["diagnostics", "jvm", "--samples", "1"],
        ["diagnostics", "chunk-jfr"],
        ["diagnostics", "memory-jfr", "--duration-seconds", "25"],
        [
            "diagnostics",
            "memory-trend",
            "--duration-seconds",
            "300",
            "--no-include-jfr",
        ],
        ["diagnostics", "class-histogram", "--top", "20"],
        [
            "diagnostics",
            "heap-dump",
            "--pid",
            "1234",
            "--admin-feedback-id",
            "实际管理员反馈编号",
            "--compress",
        ],
        ["diagnostics", "hprof-summary", "--path", "dumps/capture.hprof.gz"],
    ],
}
EXAMPLES["nbt"].append(
    [
        "nbt",
        "scan",
        "--scope",
        "playerdata",
        "--nbt-path",
        '["Inventory","*"]',
        "--contains-item",
        '{"id":"mod:gem"}',
    ]
)
EXAMPLES["region-blocks"].append(
    [
        "region-blocks",
        "read",
        "--dimension",
        "minecraft:overworld",
        "--block-x",
        "-1",
        "--block-y",
        "64",
        "--block-z",
        "-1",
    ]
)
GUIDANCE = {
    "nbt": "nbt-path/relative-path是JSON键或下标数组。selector按uuid、position、slot或match定位对象。"
    '先children看结构，再select定向取值。value/expected使用带类型SNBT，如1b、2L、"文字"；expected=null只表示已核实字段不存在。preview-batch不写入；scan支持playerdata/saved_data/glob跨文件检索与冻结目标。',
    "region-nbt": "x/z是全局区块坐标。read/select读取磁盘存档；preview-batch只预览changes。实际region_batch须提案。",
    "region-blocks": "read的block-x/y/z是全局方块坐标；search的x/z是全局区块坐标；preview-batch预览批量方块修改。可按dimension与world-path自动定位。磁盘数据不代表未保存的服内现场。",
    "region-check": "省略x/z检查整份文件（0字节空区域返回valid=true,empty=true；非空缺头返回unverifiable）；提供x/z点检查并返回fingerprint。",
    "region-scan": "bounds为全局方块[minX,minY,minZ,maxX,maxY,maxZ]；先限定必要范围。capture-targets冻结修改目标，target_fingerprint作为后续manifest_sha256。计数不代表实测耗时。",
    "logs": "search 默认按完整多行异常归组，用 view=value 读原文。sessions 聚合已闭合会话；start-time 优先于 hours，默认读最新日志和日期归档。时间按实例本地 ISO 格式。",
    "diagnostics": "process采集CPU/I/O增量、内存和线程；jvm还采集实际JDK的参数、堆概要和线程快照。"
    "chunk-jfr默认静默录制60秒区块生成与区域读写JFR（需复现时传--notify-user）；"
    "memory-jfr默认25秒（10至60）；memory-trend默认300秒，每60秒采样，末尾可附JFR。"
    "class-histogram可能暂停JVM；heap-dump可能停顿并占用数GB，须提供--admin-feedback-id；hprof-summary分析实例或任务范围内已有的.hprof或.hprof.gz。"
    "在线模式省略pid需唯一Java，采集绑定实例会话和进程创建时间。",
}
GUIDANCE["files"] = (
    "read 的 --offset 从 0 起按字符计；正偏移只读一行。"
    "search 可用上一页的 --after-file 和可选的 --after-line 续扫。"
)
GUIDANCE["logs"] += " 可用返回的 --after-file 续扫；仅可按行续扫时使用 --after-line。"
GUIDANCE["jar"] = (
    "read 长行用 --line-count 1 和 --offset 续读；search 与单类 symbols 用 --offset 续读命中。"
)
EXAMPLES["files"].append(
    [
        "files",
        "read",
        "--path",
        "world/stats/player.json",
        "--start-line",
        "1",
        "--offset",
        "8000",
    ]
)
GUIDANCE["nbt"] += (
    '\nselector格式：{"by":"uuid","uuid":"实际UUID"}；'
    '{"by":"position","x":1,"y":64,"z":1}；{"by":"slot","slot":0}；'
    '{"by":"match","fields":[{"nbt_path":["id"],"value":"\\"minecraft:stone\\""}]}。'
    "\nchanges是数组，每项op为set/delete；nbt_path指向目标，可带selector/relative_path。"
    "set需要expected或expected_sha256和value，delete需要expected或expected_sha256；expected=null仅用于确认新字段不存在。"
    '例如[{"op":"set","nbt_path":["Target","Count"],"expected":"1L","value":"2L"}]。'
)
GUIDANCE["region-nbt"] += (
    "\n" + GUIDANCE["nbt"] + "\npreview-batch的changes每项还需x/z全局区块坐标。"
)
GUIDANCE["region-scan"] += (
    "\nconditions为数组；匹配实体标签keep时，value必须保留SNBT字符串的双引号，"
    r'例如 [{"op":"eq","path":["Tags","*"],"value":"\"keep\""}]。'
    "op支持exists/not_exists/eq/ne/gt/ge/lt/le/contains；path支持*展开列表或数组，exists/not_exists只需path，其余还需带类型SNBT字符串value。"
)
EXAMPLES["files"].append(
    [
        "files",
        "preview-patch",
        "--path",
        "config/settings.toml",
        "--sha256",
        "a" * 64,
        "--edits",
        '[{"old":"timeout=30","new":"timeout=60"}]',
    ]
)
EXAMPLES["nbt"].append(
    [
        "nbt",
        "preview-batch",
        "--path",
        "test.nbt",
        "--changes",
        '[{"op":"set","nbt_path":["Count"],"expected":"1L","value":"2L"}]',
    ]
)
EXAMPLES["region-nbt"].append(
    [
        "region-nbt",
        "preview-batch",
        "--path",
        "world/region/r.0.0.mca",
        "--changes",
        '[{"op":"set","x":0,"z":0,"nbt_path":["Marker"],"expected":null,"value":"1b"}]',
    ]
)


class QueryHelp(Exception):
    pass


class QueryError(ValueError):
    pass


class QueryParser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(
            *args, allow_abbrev=False, argument_default=argparse.SUPPRESS, **kwargs
        )

    def print_help(self, file=None):
        raise QueryHelp(self.format_help())

    def error(self, message):
        raise QueryError(
            f"{message}\n{self.format_usage().strip()}；用该子命令 --help 查看参数与示例。"
        )


def parser():
    root = QueryParser(
        prog="mcai query <instance>",
        description="查询当前实例。AI使用mc_query的argv，无需填实例或安装路径。",
        epilog="参数采用独立字符串；路径含空格也只占一个参数。数组/对象参数是JSON字符串。"
        "后台结果沿next_call读取；job_id和operation_id取实际返回值，不重发采集。",
    )
    groups = root.add_subparsers(dest="_command", required=True)
    for command, name in QUERY_COMMANDS.items():
        description, schema = QUERY_TOOLS[name]
        examples = "\n".join(
            "mc_query " + json.dumps({"argv": value}, ensure_ascii=False)
            for value in EXAMPLES[command]
        )
        epilog = (
            GUIDANCE.get(command, "")
            + "\n调用示例（替换实际路径、坐标和编号）：\n"
            + examples
        )
        group = groups.add_parser(
            command,
            description=description,
            help=description.split("。")[0],
            epilog=epilog,
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )
        group.set_defaults(_tool=name)
        modes = schema.get("properties", {}).get("mode", {}).get("enum", [])
        branches = group.add_subparsers(dest="_mode", required=True) if modes else None
        for mode in modes or [None]:
            target = (
                branches.add_parser(
                    mode.replace("_", "-"),
                    description=description,
                    epilog=epilog,
                    formatter_class=argparse.RawDescriptionHelpFormatter,
                )
                if branches
                else group
            )
            fields = dict(schema.get("properties", {}))
            required = set(schema.get("required", []))
            choices = schema.get("oneOf", [])
            if mode and choices:
                choice = next(
                    item
                    for item in choices
                    if item["properties"]["mode"]["enum"] == [mode]
                )
                fields = {
                    key: value or fields[key]
                    for key, value in choice["properties"].items()
                }
                required = set(choice["required"])
            elif choices:
                for choice in choices:
                    fields.update(choice["properties"])
                required = set.intersection(
                    *(set(choice.get("required", [])) for choice in choices)
                )
            for key, field in fields.items():
                if key == "mode":
                    continue
                help_text = field.get("description", key)
                minimum = field.get("minimum", field.get("minItems"))
                maximum = field.get("maximum", field.get("maxItems"))
                details = []
                if minimum is not None and maximum is not None:
                    if not re.search(
                        rf"(?<!\d){minimum}\s*(?:-|–|—|~|～|至|到)\s*{maximum}(?!\d)",
                        help_text,
                    ):
                        details.append(f"范围 {minimum}-{maximum}")
                elif minimum is not None and not re.search(
                    rf"(?:至少|最少)\s*{minimum}(?!\d)", help_text
                ):
                    details.append(f"至少 {minimum}")
                elif maximum is not None and not re.search(
                    rf"(?:至多|最多|不超过)\s*{maximum}(?!\d)", help_text
                ):
                    details.append(f"至多 {maximum}")
                if "default" in field:
                    default = field["default"]
                    label = (
                        default
                        if isinstance(default, str)
                        else json.dumps(default, ensure_ascii=False)
                    )
                    if not re.search(
                        rf"默认\s*(?:为\s*)?{re.escape(label)}(?![\w.])", help_text
                    ):
                        details.append(f"默认 {label}")
                if details:
                    help_text += "（" + "，".join(details) + "）"
                options = {
                    "dest": key,
                    "required": key in required,
                    "help": help_text,
                }
                kind = field.get("type")
                if kind == "boolean":
                    options["action"] = argparse.BooleanOptionalAction
                else:
                    if kind == "integer":
                        options["type"] = int
                    elif kind == "number":
                        options["type"] = float
                    elif (
                        "$ref" in field
                        or kind in ("array", "object")
                        or "anyOf" in field
                    ):
                        options.update(type=json.loads, metavar="JSON")
                    if "enum" in field:
                        options["choices"] = field["enum"]
                target.add_argument("--" + key.replace("_", "-"), **options)
    return root


def parse_query(argv):
    root = target = parser()
    argv = list(argv)
    index = 0
    while index < len(argv):
        branches = next(
            (
                action
                for action in target._actions
                if isinstance(action, argparse._SubParsersAction)
            ),
            None,
        )
        if branches is None or argv[index] not in branches.choices:
            break
        target = branches.choices[argv[index]]
        index += 1

    options = target._option_string_actions
    while index + 1 < len(argv) and argv[index] != "--":
        option, value = argv[index : index + 2]
        action = options.get(option)
        if (
            action is not None
            and action.nargs is None
            and value.startswith("-")
            and value.partition("=")[0] not in options
        ):
            argv[index : index + 2] = [f"{option}={value}"]
        index += 1

    arguments = vars(root.parse_args(argv))
    name = arguments.pop("_tool")
    arguments.pop("_command")
    mode = arguments.pop("_mode", None)
    if mode is not None:
        arguments["mode"] = mode.replace("-", "_")
    validate(arguments, QUERY_TOOLS[name][1])
    if "after_line" in arguments and "after_file" not in arguments:
        raise QueryError("--after-line 必须配合 --after-file")
    if (
        name in ("mc_files", "mc_jar")
        and mode == "read"
        and arguments.get("offset", 0)
        and arguments.get("line_count", 1) != 1
    ):
        raise QueryError("--offset 大于 0 时 --line-count 必须为 1")
    if name == "mc_logs" and mode == "search":
        del arguments["mode"]
    return name, arguments


def query_argv(name, arguments):
    """Render continuation arguments using the same CLI vocabulary."""
    command = next(command for command, tool in QUERY_COMMANDS.items() if tool == name)
    argv = [command]
    if "mode" in arguments:
        argv.append(arguments["mode"].replace("_", "-"))
    elif name == "mc_logs":
        argv.append("search")
    elif name == "mc_nbt":
        argv.append("read")
    for key, value in arguments.items():
        if key in ("mode", "environment"):
            continue
        option = "--" + key.replace("_", "-")
        if isinstance(value, bool):
            argv.append(option if value else "--no-" + key.replace("_", "-"))
        else:
            argv.extend(
                [
                    option,
                    json.dumps(value, ensure_ascii=False)
                    if isinstance(value, (dict, list)) or value is None
                    else str(value),
                ]
            )
    return argv


def model_query_result(output, *, environment=None):
    output = model_continuations(output)
    call = output.get("next_call")
    if call and call["name"] in QUERY_TOOLS:
        arguments = call["arguments"]
        call.update(
            name="mc_query",
            arguments={
                "argv": query_argv(call["name"], arguments),
                **(
                    {"environment": "test"}
                    if arguments.get("environment", environment) == "test"
                    else {}
                ),
            },
        )
    return output


def query_operation(name, arguments):
    arguments = arguments_for(name, arguments, internal=True)
    action = {
        "mc_files": "files_query",
        "mc_logs": "logs",
        "mc_jar": "jar_query",
        "mc_nbt": "nbt_query",
        "mc_diagnostics": "diagnostics",
        "mc_incidents": "incidents",
        "mc_region_scan": "region_scan",
        "mc_region_export": "region_export",
    }.get(name, "region_query")
    if name == "mc_logs" and arguments.get("mode") != "sessions":
        arguments.setdefault("view", "events")
    if action == "region_query":
        mode = arguments.pop("mode", name.removeprefix("mc_region_"))
        if name == "mc_region_blocks":
            mode = {
                "read": "block",
                "search": "blocks",
                "preview_batch": "preview_batch",
            }[mode]
        arguments["mode"] = mode
    if name == "mc_nbt" and arguments.get("mode") == "scan":
        action = "nbt_scan"
    if arguments.get("offset") == 0 and query_position(
        action, {**arguments, "offset": 1}
    ):
        del arguments["offset"]
    return action, arguments


LOG_SESSIONS_UPGRADE = (
    "B 端版本暂不支持 logs sessions 会话聚合，请先配套更新 B 主机程序。"
)
JAR_UPGRADE = "B 端版本暂不支持 jar 检视查询，请先配套更新 B 主机程序。"
PAGINATION_UPGRADE = "B 端版本暂不支持该查询续页，请先配套更新 B 主机程序。"


def log_sessions_unsupported(action, arguments, error):
    return (
        action == "logs"
        and arguments.get("mode") == "sessions"
        and re.search(
            r"['\"]query['\"]|(?:缺少|缺失|missing|不支持|unsupported|unexpected).*(?:query|参数|parameter|sessions)|(?:参数|sessions).*不支持",
            str(error),
            re.I,
        )
        is not None
    )


def query_upgrade_message(action, arguments, error):
    if action == "jar_query" and re.fullmatch(
        r"(?:ValueError: )?未知操作[：:]\s*jar_query", str(error).strip()
    ):
        return JAR_UPGRADE
    if log_sessions_unsupported(action, arguments, error):
        return LOG_SESSIONS_UPGRADE
    if query_position(action, arguments) and re.search(
        r"未知参数|不支持.*参数|additional properties|unexpected|unrecognized|unknown (?:argument|parameter)",
        str(error),
        re.I,
    ):
        return PAGINATION_UPGRADE


def query_compat_result(action, arguments, result):
    message = None
    if result.get("status") == "failed":
        message = query_upgrade_message(action, arguments, result.get("error"))
    elif position := query_position(action, arguments):
        applied = (
            result.get("applied_position", {})
            if action in BACKGROUND_QUERY_TOOLS
            else result
        )
        if any(applied.get(key) != value for key, value in position.items()):
            message = PAGINATION_UPGRADE
    if message:
        return {
            "error_code": "unsupported",
            "execution_state": "not_executed",
            "not_executed": True,
            "error": message,
        }
    return result
