"""Model output boundary. Internal tracking and recovery keep raw B results."""

import re

RESULT_CHAR_LIMIT = 9_000
PAGE_CHAR_LIMIT = 14_000

_ESC = r"(?:\x1b|(?<!\\)\\u001[bB])"
_ST = r"(?:\x1b\\|(?<!\\)\\u001[bB]\\\\|\x9c)"
ANSI = re.compile(
    rf"(?:{_ESC}\]|\x9d)[^\x1b\x07\x9c]*?(?:\x07|(?<!\\)\\u0007|{_ST})"
    rf"|(?:{_ESC}[PX^_]|\x90|\x98|\x9e|\x9f)[^\x1b\x9c]*?{_ST}"
    rf"|(?:{_ESC}\[|\x9b)[0-?]*[ -/]*[@-~]"
    rf"|{_ESC}[ -/]*[0-~]",
)
JOB_STATIC_FIELDS = (
    "instance",
    "task_id",
    "kind",
    "command",
    "cwd",
    "created",
    "started_at",
    "pid",
    "target_pid",
    "process_created",
    "session_id",
    "executable",
)
JOB_METADATA_NOTE = "静态元数据同前次轮询，已省略。"


def plain_output(value):
    if isinstance(value, str):
        return ANSI.sub("", value)
    if isinstance(value, list):
        return [plain_output(item) for item in value]
    if isinstance(value, dict):
        return {key: plain_output(item) for key, item in value.items()}
    return value


def console_continuations(data, arguments, *, cursor=None):
    if cursor is not None:
        data.update(cursor=cursor, next_cursor=cursor)
    pending = [
        {
            "name": "mc_console_line",
            "arguments": {
                "session_id": data["session_id"],
                "seq": row["seq"],
                "offset": row["next_offset"],
                **(
                    {"environment": "test"}
                    if arguments.get("environment") == "test"
                    else {}
                ),
            },
        }
        for row in data["items"]
        if row.get("next_offset") is not None
    ]
    data["events_complete"] = data["next_cursor"] is None
    if not data["events_complete"]:
        pending.append(
            {
                "name": "mc_console_read",
                "arguments": {
                    **{
                        key: value
                        for key, value in arguments.items()
                        if key not in ("after", "tail")
                    },
                    "cursor": data["cursor"],
                    "session_id": data["session_id"],
                },
            }
        )
    data.update(pending_reads=pending, complete=not pending)
    return pending


def model_result(name, arguments, result, operation_id=None):
    data = plain_output(result)
    if isinstance(data, dict) and data.get("error_code"):
        error = {
            "code": data["error_code"],
            "message": data.get("reason", data.get("error", "")),
            "execution_state": data["execution_state"],
        }
        if "path" in data:
            error["path"] = data["path"]
        if "error_details" in data:
            error["details"] = data["error_details"]
        details = {}
        if operation_id:
            details["operation_id"] = operation_id
        if "operation_record" in data:
            details["operation"] = data["operation_record"]
        output = {"ok": False, "data": details, "error": error}
        if (
            operation_id
            and name != "mc_operation_read"
            and error["execution_state"] != "not_executed"
        ):
            output["next_call"] = {
                "name": "mc_operation_read",
                "arguments": {"operation_id": operation_id},
            }
        return output

    output = {"ok": True, "data": data}
    if not isinstance(data, dict):
        return output
    if name == "mc_operation_read":
        data["operation_id"] = arguments["operation_id"]
    elif operation_id:
        data["operation_id"] = operation_id
    if "next_offset" in data:
        data["complete"] = data["next_offset"] is None
    elif "next_cursor" in data:
        data.setdefault("complete", data["next_cursor"] is None)
    next_name, next_args = name, dict(arguments)
    environment = (
        {"environment": "test"} if arguments.get("environment") == "test" else {}
    )
    if {"id", "status", "items"} <= data.keys():
        continuation = data.pop("continuation", None)
        data.pop("applied_position", None)
        if data["status"] == "failed":
            data["warning"] = (
                "后台任务执行失败（status=failed），输出可能不完整。请先核实 error 与退出码，"
                "勿将失败输出作为有效结论或送审依据。"
            )
        data["job_id"] = data.pop("id")
        if data["items"] and data["items"][0]["body"].get("tail_order") == "eof_first":
            data["tail_order"] = "eof_first"
            data["tail_note"] = (
                "尾行从文件末尾开始分块，每页内从旧到新；继续翻页将向前查看更早的尾行。"
            )
        probe = (
            data.get("progress", {}).get("kind")
            if data.get("kind") == "probe"
            else None
        )
        if name in ("mc_metrics", "mc_players"):
            probe = name[3:]
        if probe in ("metrics", "players"):
            limit = 8 if probe == "metrics" else 16
            if len(data["items"]) > limit:
                data["items"] = data["items"][:limit]
                cursor = data["items"][-1]["seq"]
                data.update(cursor=cursor, next_cursor=cursor, complete=False)
        for row in data["items"]:
            body = row["body"]
            if probe == "metrics":
                for field in (
                    "worlds",
                    "dimensions",
                    "slow_tick_events",
                    "state_events",
                ):
                    if isinstance(items := body.get(field), list) and len(items) > 8:
                        body[field] = (
                            items[-8:]
                            if field in ("slow_tick_events", "state_events")
                            else items[:8]
                        )
                        body[f"{field}_total"] = len(items)
                        data["details"] = {
                            "job_id": data["job_id"],
                            "reference": "probe-result.json",
                        }
            if (
                body.get("kind") in ("memory_jfr", "memory_trend")
                and "reference" in body
            ):
                body["message"] = (
                    "上方是内存摘要；详细分析可用 mc_artifact_read 按字段读取。"
                )
            elif {"reference", "characters", "preview"} <= body.keys():
                body["message"] = (
                    "先看overview；mc_artifact_read默认结构概览，result_path定向展开，view=value或offset读取原文。"
                )
        if (
            name == "mc_workspace"
            and arguments.get("mode") == "exec"
            and all(
                row["body"].keys() == {"output"}
                and isinstance(row["body"]["output"], str)
                for row in data["items"]
            )
        ):
            data["stdout"] = "".join(row["body"]["output"] for row in data.pop("items"))
            data.setdefault("stdout_truncated", not data["complete"])
        if data["next_cursor"] is not None:
            next_name = (
                "mc_job_wait"
                if data["status"] in ("pending", "running")
                else "mc_job_read"
            )
            next_args = {"job_id": data["job_id"], "after": data["cursor"]}
        else:
            if continuation and data["status"] == "completed":
                output["next_call"] = {
                    "name": continuation["name"],
                    "arguments": {**continuation["arguments"], **environment},
                }
                data["complete"] = False
                return output
            if name == "mc_jar" and data["status"] == "completed" and data["items"]:
                # Compatibility with the old B host's jar list/read pages.
                body = data["items"][0]["body"]
                for position in ("offset", "start_line"):
                    if (next_position := body.get(f"next_{position}")) is not None:
                        output["next_call"] = {
                            "name": name,
                            "arguments": {**arguments, position: next_position},
                        }
                        data["complete"] = False
                        return output
            artifact = max(
                (
                    row["body"]
                    for row in data.get("items", ())
                    if "reference" in row["body"]
                    and (
                        "characters" in row["body"]
                        or row["body"].get("kind") == "memory_trend"
                    )
                ),
                key=lambda body: body.get("kind") == "memory_trend",
                default=None,
            )
            if artifact is None:
                return output
            next_name = "mc_artifact_read"
            next_args = {"job_id": data["job_id"], "reference": artifact["reference"]}
    elif name == "mc_console_read":
        pending = console_continuations(data, arguments)
        if pending:
            output["next_call"] = pending[0]
        return output
    elif name == "mc_console_send":
        data["status"] = "cancelled" if data["cancelled"] else "sent"
        if "session_id" not in data:
            return output
        next_name, next_args = (
            "mc_console_read",
            {"after": data["cursor"], "session_id": data["session_id"], **environment},
        )
    elif (
        name == "mc_workspace"
        and arguments["mode"] == "read"
        and data.get("next_cursor") is not None
    ):
        next_args.pop("offset", None)
        next_args["cursor"] = data["next_cursor"]
    elif data.get("next_offset") is not None:
        next_args["offset"] = data["next_offset"]
        if name == "mc_web" and arguments["mode"] == "open":
            next_args = {
                "mode": "read",
                "reference": data["reference"],
                "offset": data["next_offset"],
            }
    elif data.get("next_cursor") is not None:
        next_args["after"] = data["next_cursor"]
    else:
        return output
    output["next_call"] = {"name": next_name, "arguments": next_args}
    return output
