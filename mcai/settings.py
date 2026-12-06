"""AstrBot plugin view APIs; all B access uses the existing authenticated client."""

import asyncio
import json
import math
import sqlite3
import time
import uuid
from contextlib import AsyncExitStack
from pathlib import Path
from tempfile import TemporaryFile
from urllib.parse import urlsplit
from urllib.request import getproxies

import aiohttp
from astrbot.api.web import (
    error_response,
    file_response,
    json_response,
    request,
    stream_response,
)

from .agent_runtime import (
    CYBER_FALLBACK_ACTIONS,
    is_supported_provider,
    provider_protocol,
)
from .astrbot_agent import (
    SLOT_CAPABILITY_DEFAULTS,
    SLOT_CAPABILITY_FIELDS,
    AstrBotAgent,
)
from .capabilities import (
    CAPABILITY_ITEMS,
    detected_settings,
    provider_identity,
    test_backup_capabilities,
    test_capabilities,
    test_cyber_capabilities,
)
from .cleanup import (
    A_CATEGORIES,
    B_CATEGORIES,
    REPREVIEW,
    a_plan,
    a_protection,
    checked_path,
    clean,
    cleanup_categories,
    cleanup_scope,
    compact_database,
    confirm_cleanup,
    delete_log_archives,
    public_items,
    settled,
)
from .client import HostClient, RemoteError, UnconfiguredHostClient, is_host_configured
from .configuration import (
    host_offline_route,
    incident_routes,
    powershell_path,
    powershell_version,
)
from .downloads import MODRINTH
from .environment import executable_status
from .model_prices import sync_upstream_prices
from .model_usage import parse_prices, task_usage, usage_report
from .monitor.config_store import MONITOR_FIELDS
from .monitor.routing import parse_scope_group_route
from .monthly_logs import A_LOGS, archive_list
from .paths import web_identity, workspace_root
from .plans import plan_identity, plan_text
from .review import digest
from .runtime_rules import change_rule, rules_status
from .storage_usage import STORAGE_TIMEOUT, a_storage
from .tasks import SERVER_ACTIONS, can_escalate_force, occupies_instance
from .tracing import (
    diagnostic_name,
    export_cleanup,
    export_diagnostics,
    export_diagnostics_separate,
)


def _diagnostic_time(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _diagnostic_questions(directory, questions):
    for item in questions:
        if _diagnostic_time(item.get("created")):
            continue
        path = directory / "traces" / f"{item['id']}.jsonl"
        try:
            with path.open("rb") as stream:
                line = next((line for line in stream if line.strip()), b"")
            try:
                row = json.loads(line) if line else None
            except ValueError:
                row = None
            stamp = row.get("time") if isinstance(row, dict) else None
            item["created"] = stamp if _diagnostic_time(stamp) else path.stat().st_mtime
        except FileNotFoundError:
            item["created"] = None
    return questions


def _newest_diagnostics(items):
    return sorted(
        reversed(items),
        key=lambda item: (
            item["created"] if _diagnostic_time(item["created"]) else -math.inf
        ),
        reverse=True,
    )


def filtered_tasks(store, state, search):
    labels = {
        "running": "运行中",
        "applying": "执行方案中",
        "paused": "已暂停",
        "waiting": "等待中",
        "stopped": "已中止",
        "done": "已验收",
    }
    search = search.casefold()
    rows = []
    for job in store.all("task"):
        value = job["state"]
        if state != "all" and not (
            occupies_instance(job) if state == "active" else value == state
        ):
            continue
        label = (
            "手动收尾"
            if value == "done" and job.get("resolution") == "manual_close"
            else labels[value]
        )
        mode = job.get("mode", "normal")
        if (
            search
            in " ".join(
                (
                    job["name"],
                    job["group"],
                    job.get("instance") or "",
                    job["id"],
                    job.get("brief") or "",
                    value,
                    label,
                    "待唤醒 定时唤醒"
                    if value == "waiting" and job.get("wakeup")
                    else "",
                    mode,
                    "快通道" if mode == "fast" else "",
                )
            ).casefold()
        ):
            rows.append(job)
    return sorted(rows, key=lambda job: job["created"], reverse=True)


class Settings:
    def __init__(
        self,
        plugin,
        rules_path,
        review_rules_path,
        summary_rules_path,
        *,
        cyber_rules_path=None,
    ):
        self.plugin = plugin
        self.rules_path = rules_path
        self.review_rules_path = review_rules_path
        self.summary_rules_path = summary_rules_path
        self.cyber_rules_path = cyber_rules_path or (
            rules_path.parent / "CYBER_AGENTS.md"
        )
        self.worker = None
        self.running_target = None
        self.retention_worker = asyncio.create_task(self.retention_loop())
        self.result = plugin.store.get("capability_test", "latest")
        self.backup_result = plugin.store.get("capability_test", "backup_latest")
        self.cyber_primary_result = plugin.store.get(
            "capability_test", "cyber_primary_latest"
        )
        self.cyber_backup_result = plugin.store.get(
            "capability_test", "cyber_backup_latest"
        )
        for route, handler, methods in (
            ("settings", self.settings, ["GET", "POST"]),
            ("monitor/overview", self.monitor_overview, ["GET"]),
            ("monitor/settings", self.monitor_settings, ["POST"]),
            ("monitor/servers", self.monitor_servers, ["POST"]),
            ("connection/test", self.connection_test, ["POST"]),
            ("host", self.host, ["GET", "POST"]),
            ("host/curseforge/test", self.curseforge, ["POST"]),
            ("capabilities", self.capabilities, ["GET", "POST"]),
            ("capabilities/cancel", self.cancel_capabilities, ["POST"]),
            ("rules", self.rules, ["GET", "POST"]),
            ("storage", self.storage, ["GET"]),
            ("storage/host", self.host_storage, ["GET"]),
            ("storage/cleanup", self.cleanup, ["GET", "POST"]),
            ("storage/vacuum", self.vacuum, ["POST"]),
            ("storage/logs", self.logs, ["GET", "POST"]),
            ("diagnostics", self.diagnostics, ["GET", "POST"]),
            ("diagnostics/outbox", self.outbox, ["POST"]),
            ("model/usage", self.model_usage, ["GET"]),
            ("model/catalog", self.model_catalog, ["GET"]),
            ("model/catalog/sync", self.model_catalog, ["POST"]),
            ("management/host", self.host_management, ["GET", "POST"]),
            ("management/tasks", self.manage_tasks, ["GET", "POST"]),
            ("management/knowledge", self.knowledge, ["GET", "POST"]),
            ("management/environment", self.environment, ["GET"]),
            ("management/connections", self.connection_events, ["GET"]),
            ("management/modrinth", self.modrinth, ["POST"]),
        ):
            plugin.context.register_web_api(
                "/astrbot_plugin_mcops/" + route,
                self.handler(handler),
                methods,
                "MCOps 设置与诊断",
            )
        plugin.context.register_web_api(
            "/astrbot_plugin_mcops/diagnostics/file",
            self.diagnostic_file,
            ["GET"],
            "MCOps 诊断下载",
        )
        plugin.context.register_web_api(
            "/astrbot_plugin_mcops/management/attachment",
            self.attachment,
            ["GET"],
            "MCOps 故障留证附件下载",
        )

    def handler(self, callback):
        async def call():
            audit = {"endpoint": callback.__name__}
            try:
                result = await (
                    callback(audit) if callback == self.cleanup else callback()
                )
                return json_response(result)
            except TimeoutError:
                self.plugin.store.log(
                    "settings_error",
                    error="request timeout",
                    **audit,
                )
                return error_response("请求超时，请检查 B 是否在线、地址和网络连接")
            except (ValueError, KeyError, OSError, RemoteError) as exc:
                self.plugin.store.log("settings_error", error=str(exc), **audit)
                return error_response(str(exc))

        return call

    async def provider(self, identity):
        if not identity:
            raise ValueError("请在插件设置页选择明确的模型提供商")
        provider = await self.plugin.context.provider_manager.get_provider_by_id(
            identity
        )
        if provider is None:
            raise ValueError(f"模型提供商不存在：{identity}")
        return provider

    async def rules(self):
        store = self.plugin.store
        if request.method == "GET":
            return rules_status(store)
        body = await request.json()
        if not isinstance(body, dict) or not isinstance(body.get("name"), str):
            raise ValueError("请选择要操作的运行时规则文件")
        return change_rule(
            store,
            body["name"],
            body.get("action"),
            body.get("template_sha256"),
            body.get("file_sha256"),
        )

    async def storage(self):
        try:
            async with asyncio.timeout(STORAGE_TIMEOUT):
                return await asyncio.to_thread(
                    a_storage,
                    self.plugin.store.directory,
                    self.plugin.tasks.workspace.root,
                )
        except TimeoutError as exc:
            raise ValueError("A 端数据占用统计超时") from exc

    async def host_storage(self):
        async with asyncio.timeout(STORAGE_TIMEOUT):
            return await self.plugin.tasks.client.request("GET", "/storage")

    async def vacuum(self):
        tasks = self.plugin.tasks
        side = (await request.json()).get("side")
        sender = request.username
        if not sender or side not in ("a", "b"):
            raise ValueError("请登录设置页并选择需要压缩的数据库")
        if side == "b":
            return await self.maintenance_request(
                "POST",
                "/storage/vacuum",
                json={"sender": sender},
                timeout=aiohttp.ClientTimeout(total=300, connect=10),
            )
        if (
            tasks.workers
            or tasks.archive_workers
            or tasks.local_jobs.workers
            or tasks.reference_lock.locked()
            or self.plugin.ask_workers
            or (self.worker and not self.worker.done())
        ):
            raise ValueError(
                "A 端仍有任务、归档、后台工作、问答、清理或能力测试，请等待后压缩"
            )
        state = compact_database(self.plugin.store, sender)
        trends = None
        if self.plugin.trend_db.path.is_file():
            try:
                trends = await self.plugin.trend_db.compact()
            except (sqlite3.Error, RuntimeError, OSError) as exc:
                raise ValueError(f"状态库已压缩，趋势库压缩失败：{exc}") from exc
        return {
            **{
                stage: {
                    "bytes": state[stage]["bytes"]
                    + (trends[stage]["bytes"] if trends else 0)
                }
                for stage in ("before", "after")
            },
            "databases": {"state": state, "trends": trends},
        }

    async def logs(self):
        store = self.plugin.store
        if request.method == "GET":
            side = request.query.get("side")
            if side == "a":
                return {"archives": archive_list(store.directory, A_LOGS)}
            if side == "b":
                return await self.maintenance_request("GET", "/storage/logs")
            raise ValueError("请选择 A 或 B 的日志归档")
        body = await request.json()
        sender, side = request.username, body.get("side")
        if not sender or side not in ("a", "b"):
            raise ValueError("请登录设置页并选择 A 或 B 的日志归档")
        if side == "b":
            return await self.maintenance_request(
                "POST", "/storage/logs", json={**body, "sender": sender}
            )
        return delete_log_archives(store, A_LOGS, sender, body)

    async def maintenance_request(self, method, path, **kwargs):
        try:
            return await self.plugin.tasks.client.request(
                method, path, once=True, **kwargs
            )
        except aiohttp.ClientError as exc:
            raise ValueError("未收到 B 的维护响应，请检查连接及 B 审计日志") from exc

    async def cleanup(self, audit):
        store = self.plugin.store
        if request.method == "GET":
            return {
                "tasks": [
                    {field: row[field] for field in ("id", "name", "group", "state")}
                    for row in store.all("task")
                    if settled(row)
                ],
            }

        sender = request.username
        audit["sender"] = sender
        body = await request.json()
        if isinstance(body, dict):
            audit.update(task=body.get("task_id"), action=body.get("action"))
        action = body.get("action") if isinstance(body, dict) else None
        if not sender or action not in ("preview", "execute"):
            raise ValueError("请登录设置页，先预览再确认清理")
        if "days" in body:
            audit["days"] = body["days"]
            return await self.cleanup_batch(body, sender)
        return await self.cleanup_task(body, sender)

    async def cleanup_task(self, body, sender):
        tasks, store = self.plugin.tasks, self.plugin.store
        key, categories = cleanup_scope(body, A_CATEGORIES | B_CATEGORIES)
        action = body["action"]
        local = A_CATEGORIES.intersection(categories)
        remote = sorted(B_CATEGORIES.intersection(categories))
        request_body = {"task_id": key, "categories": remote, "sender": sender}

        async def host_cleanup(action, **fields):
            try:
                return await client.request(
                    "POST",
                    "/storage/cleanup",
                    once=True,
                    json={**request_body, "action": action, **fields},
                )
            except (aiohttp.ClientError, TimeoutError) as exc:
                raise ValueError(
                    "未收到 B 的清理响应，请检查连接和 B 审计日志后重新预览"
                ) from exc
            except RemoteError as exc:
                if body["action"] == "execute" and action == "preview":
                    raise ValueError(f"{REPREVIEW}：{exc}") from exc
                raise

        async with tasks.reference_lock, AsyncExitStack() as stack:
            workspace = tasks.workspace.root
            if remote:
                # Settings saves can replace and close the shared client mid-cleanup.
                current_client = tasks.client
                client = HostClient(
                    current_client.url, current_client.token, current_client.fingerprint
                )
                stack.push_async_callback(client.close)

            def protection():
                try:
                    return a_protection(store, key)
                except ValueError as exc:
                    if action == "execute":
                        raise ValueError(f"{REPREVIEW}：{exc}") from exc
                    raise

            if remote:
                settled_ids = protection()[3]
                b = await host_cleanup(
                    "preview",
                    settled_tasks=settled_ids if "backups" in remote else [key],
                )
            else:
                b = {"items": [], "token": None}

            def current():
                task, server_dirs, protected, settled_ids = protection()
                try:
                    items, state = a_plan(store, workspace, task, server_dirs, local)
                    if conflict := protected.intersection(
                        item["id"] for item in [*items, *b["items"]]
                    ):
                        raise ValueError(
                            "数据仍被未结算操作、待恢复审核或多轮方案引用："
                            + "、".join(sorted(conflict))
                        )
                    token = digest(
                        {
                            "task": key,
                            "sender": sender,
                            "categories": categories,
                            "state": state,
                            "a": items,
                            "b": b["token"],
                            "host": [client.url, client.fingerprint]
                            if remote
                            else None,
                        }
                    )
                    return items, token, settled_ids
                except ValueError as exc:
                    if action == "execute":
                        raise ValueError(f"{REPREVIEW}：{exc}") from exc
                    raise

            items, token, settled_ids = current()
            if action == "preview":
                return {"a": public_items(items), "b": b["items"], "token": token}
            confirm_cleanup(body, token, categories)
            if not items and not b["items"]:
                raise ValueError("没有可清理的数据，请重新预览")

            archive = None
            if any(item["kind"] != "workspace" for item in items):
                archive = await asyncio.to_thread(
                    export_cleanup,
                    store.directory,
                    checked_path(store.directory, "exports"),
                    key,
                    items,
                )
                items, token, settled_ids = current()
                confirm_cleanup(body, token, categories)
            b_result = None
            if b["items"]:
                b_result = await host_cleanup(
                    "execute",
                    token=b["token"],
                    confirm_backups=body.get("confirm_backups"),
                    settled_tasks=settled_ids if "backups" in remote else [key],
                )
            try:
                if b_result is not None:
                    items, token, _ = current()
                    confirm_cleanup(body, token, categories)
                a = clean(store, key, sender, items, archive=archive)
            except (OSError, ValueError) as exc:
                if b_result is not None:
                    raise ValueError(f"B 端已执行清理；A 端未完成：{exc}") from exc
                raise
            return {"a": a, "b": b_result["items"] if b_result else []}

    async def cleanup_batch(self, body, sender, *, automatic=False):
        store = self.plugin.store
        days = body["days"]
        if type(days) is not int or days <= 0:
            raise ValueError("清理天数必须是正整数")
        categories = cleanup_categories(
            body.get("categories"),
            (A_CATEGORIES | B_CATEGORIES) - ({"backups"} if automatic else set()),
        )
        cutoff = time.time() - days * 86400
        tasks, skipped, entries = [], [], []
        for task in store.all("task"):
            ended = task.get("settled_at")
            if (ended if ended is not None else task.get("created", 0)) >= cutoff:
                continue
            info = {"id": task["id"], "name": task["name"], "settled_at": ended}
            if not settled(task):
                skipped.append({**info, "reason": "任务未结算"})
                continue
            if ended is None:
                skipped.append({**info, "reason": "旧任务没有结算时间，请单独清理"})
                continue
            scope = {"task_id": task["id"], "categories": categories}
            try:
                preview = await self.cleanup_task(
                    {**scope, "action": "preview"}, sender
                )
            except (OSError, RemoteError, ValueError) as exc:
                skipped.append({**info, "reason": str(exc)})
                continue
            items = preview["a"] + preview["b"]
            if not items:
                skipped.append({**info, "reason": "没有可清理的数据"})
                continue
            totals, records = {}, {}
            for item in items:
                kind = item["kind"]
                totals[kind] = totals.get(kind, 0) + item["bytes"]
                if "records" in item:
                    count = records.setdefault(kind, {"count": 0, "bytes": 0})
                    count["count"] += item["records"]
                    count["bytes"] += item["record_bytes"]
            tasks.append({**info, "categories": totals, "records": records})
            entries.append((scope, preview["token"]))
        token = digest(
            {
                "sender": sender,
                "days": days,
                "categories": categories,
                "entries": entries,
                "tasks": tasks,
                "skipped": skipped,
            }
        )
        if not automatic and body["action"] == "preview":
            return {"tasks": tasks, "skipped": skipped, "token": token}
        if not automatic:
            confirm_cleanup(body, token, categories)
        completed, failed = [], []
        for row, (scope, task_token) in zip(tasks, entries, strict=True):
            try:
                result = await self.cleanup_task(
                    {
                        **scope,
                        "action": "execute",
                        "token": task_token,
                        "confirm_backups": body.get("confirm_backups"),
                    },
                    sender,
                )
            except (OSError, RemoteError, ValueError) as exc:
                failed.append({**row, "reason": str(exc)})
            else:
                completed.append(
                    {
                        **row,
                        "bytes": result["a"]["bytes"]
                        + sum(item["bytes"] for item in result["b"]),
                    }
                )
        return {"completed": completed, "skipped": skipped, "failed": failed}

    async def retain_tasks(self):
        days = self.plugin.config.get("auto_cleanup_days", 0)
        if days <= 0:
            return
        store = self.plugin.store
        day = time.strftime("%Y-%m-%d")
        if store.get("retention", "last_day") == day:
            return
        store.save("retention", "last_day", day)
        store.log("retention_cleanup_started", day=day, days=days)
        result = await self.cleanup_batch(
            {
                "days": days,
                "categories": sorted((A_CATEGORIES | B_CATEGORIES) - {"backups"}),
            },
            "自动保留期限",
            automatic=True,
        )
        store.log("retention_cleanup_completed", day=day, days=days, **result)

    async def retention_loop(self):
        next_prune = 0
        while True:
            await asyncio.sleep(60)
            try:
                now = time.time()
                if now >= next_prune:
                    self.plugin.store.prune_player_notices(now)
                    next_prune = now + 86400
                await self.retain_tasks()
            except (OSError, RemoteError, ValueError) as exc:
                self.plugin.store.log("retention_cleanup_failed", error=str(exc))

    async def diagnostics(self):
        if request.method == "GET":
            store = self.plugin.store
            store.expire_outbox(
                time.time(), active_ids=self.plugin.tasks.outbox_sending
            )
            tasks = store.all("task")
            questions = await asyncio.to_thread(
                _diagnostic_questions, store.directory, store.all("ask")
            )
            task_names = {
                item["id"]: item.get("name", "故障通知")
                for item in tasks
                if item.get("id") is not None
            }
            task_names.update({item["id"]: "只读问答" for item in questions})
            return {
                "outbox": {
                    **store.outbox_status(),
                    "items": [
                        {
                            "id": item["id"],
                            "task_name": (
                                "玩家进出通知"
                                if item.get("category") == "player_notice"
                                else task_names.get(item.get("task"), "故障通知")
                            ),
                            "origin": item["origin"],
                            "first_line": item["text"].partition("\n")[0],
                            "attempts": item.get(
                                "total_attempts", item.get("attempts", 0)
                            ),
                            "error": item.get("error"),
                            "retry_at": item.get("retry_at"),
                            "single_fault": item.get("single_fault", False),
                            "failed": item.get("failed", False),
                        }
                        for item in store.pending_outbox(limit=-1, include_failed=True)
                    ],
                },
                "tasks": _newest_diagnostics(
                    [
                        {
                            key: item.get(key)
                            for key in (
                                "id",
                                "name",
                                "group",
                                "created",
                                "state",
                                "instance",
                                "settled_at",
                                "brief",
                                "resolution",
                            )
                        }
                        for item in tasks
                    ]
                ),
                "questions": _newest_diagnostics(questions),
            }
        content_type = (request.content_type or "").split(";", 1)[0]
        if content_type in ("application/x-www-form-urlencoded", "multipart/form-data"):
            form = await request.form()
            body = dict(form)
            if "task_ids" in form:
                body["task_ids"] = form.getlist("task_ids")
        else:
            body = await request.json() if await request.body() else {}
            if not isinstance(body, dict):
                raise ValueError("诊断导出请求须为 JSON 对象")
        include_raw_api = body.get(
            "include_raw_api", request.query.get("include_raw_api", False)
        )
        if isinstance(include_raw_api, str):
            value = include_raw_api.lower()
            if value in ("true", "false", "1", "0"):
                include_raw_api = value in ("true", "1")
        if not isinstance(include_raw_api, bool):
            raise ValueError("include_raw_api 须为布尔值")
        scope = body.get("scope", request.query.get("scope", "all"))
        scope = "all" if scope in (None, "") else scope
        if scope not in ("all", "tasks", "questions"):
            raise ValueError("导出范围仅支持 all、tasks 或 questions")
        task_ids = body.get("task_ids")
        if task_ids is not None:
            if not isinstance(task_ids, list) or any(
                not isinstance(key, str) for key in task_ids
            ):
                raise ValueError("任务编号须为字符串列表")
            task_ids = list(dict.fromkeys(task_ids))
        store = self.plugin.store
        options = dict(
            start=float(body.get("start", 0)),
            end=float(body["end"]) if body.get("end") is not None else None,
            task_ids=task_ids,
            include_raw_api=include_raw_api,
        )
        if task_ids and len(task_ids) > 1:
            return await asyncio.to_thread(
                export_diagnostics_separate, store, **options
            )
        label = diagnostic_name(store, task_ids[0]) if task_ids else None
        return await asyncio.to_thread(
            export_diagnostics, store, **options, scope=scope, filename_label=label
        )

    async def outbox(self):
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("发件箱请求须为 JSON 对象")
        key, action, sender = body.get("id"), body.get("action"), request.username
        if not sender or not isinstance(key, str) or action not in ("retry", "discard"):
            raise ValueError("请登录设置页并选择消息及操作")
        if action == "discard" and body.get("confirm") is not True:
            raise ValueError("请先确认丢弃该消息")
        store = self.plugin.store
        active = self.plugin.tasks.outbox_sending
        store.expire_outbox(time.time(), active_ids=active)
        item = store.get("outbox", key)
        if key in active:
            raise ValueError("消息正在发送，请稍后重试操作")
        if item and item.get("expired") and action == "retry":
            raise ValueError("消息已过期，不能重试")
        if not item or item["sent"]:
            raise ValueError("消息已结算或不存在，请刷新发件箱")
        if action == "retry":
            item.pop("failed", None)
            item.pop("retry_at", None)
        else:
            item.update(sent=True, discarded=True)
        store.save("outbox", key, item)
        if action == "retry":
            self.plugin.tasks.wake_outbox()
        if action == "discard":
            store.log(
                "message_outbox_discarded",
                outbox=key,
                task=item.get("task"),
                sender=sender,
            )
        return {"ok": True}

    async def model_usage(self):
        return usage_report(
            self.plugin.store, parse_prices(self.plugin.config.get("model_prices", []))
        )

    async def model_catalog(self):
        self.web_sender()
        store = self.plugin.store
        return {
            "catalog": (
                await sync_upstream_prices(store)
                if request.method == "POST"
                else store.get("model_catalog", "latest")
            ),
            "bindings": store.get("model_price_meta", "bindings") or {},
        }

    def web_sender(self):
        if not request.username:
            raise ValueError("请登录 AstrBot Dashboard")
        return f"web:{request.username}"

    async def host_management(self):
        sender = self.web_sender()
        tasks, store = self.plugin.tasks, self.plugin.store
        if request.method == "GET":
            view = request.query["view"]
            paths = {
                "schedules": "/schedules",
                "servers": "/management/servers",
                "probe": "/management/probe",
                "events": "/management/events",
                "event": "/management/event",
                "storage": "/management/storage",
                "backup": "/management/backup",
                "environment": "/management/environment",
            }
            if view not in paths:
                raise ValueError("未知的 B 管理视图")
            params = {
                key: request.query[key]
                for key in (
                    "instance",
                    "live",
                    "existing_only",
                    "kind",
                    "before",
                    "limit",
                    "id",
                    "mode",
                    "after",
                    "attachment",
                    "line",
                    "offset",
                )
                if key in request.query
            }
            if view == "schedules":
                params["health"] = "1"
            async with asyncio.timeout(24 if view == "environment" else 9):
                result = await self.maintenance_request(
                    "GET", paths[view], params=params
                )
            if view == "servers":
                occupancy = {
                    job.get("directory"): job
                    for job in tasks.jobs.values()
                    if occupies_instance(job)
                }

                async def decorate(row):
                    directory = row["canonical_directory"]
                    job = occupancy.get(directory)
                    row["occupant"] = (
                        {key: job[key] for key in ("id", "name", "state")}
                        if job
                        else None
                    )
                    control = store.get("web_control", directory)
                    row["web_control"] = control
                    if control:
                        operation = None
                        try:
                            async with asyncio.timeout(3):
                                operation = await tasks.web_control_status(
                                    control, seal=False
                                )
                        except (
                            aiohttp.ClientError,
                            OSError,
                            TimeoutError,
                            ValueError,
                            RemoteError,
                        ) as exc:
                            store.log(
                                "web_control_status_pending",
                                operation=control["id"],
                                error=str(exc),
                            )
                        if operation and operation["status"] not in (
                            "pending",
                            "running",
                        ):
                            row["web_control"] = None
                        else:
                            row["web_control"] = {
                                **control,
                                "status": operation["status"]
                                if operation
                                else "unknown",
                                "can_escalate_force": not job
                                and not row.get("maintenance_active")
                                and can_escalate_force(control, operation),
                            }
                    for trial in row.get("tests", []):
                        archived = tasks.jobs.get(trial["task_id"]) or store.get(
                            "task", trial["task_id"]
                        )
                        trial["task_name"] = (
                            archived["name"] if archived else trial["task_id"]
                        )
                        trial["task_state"] = archived["state"] if archived else None
                        trial["task_active"] = bool(
                            archived and occupies_instance(archived)
                        )
                        if trial["task_active"]:
                            for field in ("can_stop", "can_force_stop", "can_delete"):
                                trial[field] = False

                await asyncio.gather(*(decorate(row) for row in result["items"]))
            return result

        body = await request.json()
        action = body["action"]
        if action == "reload":
            store.log("web_reload_instances", sender=sender)
            return await self.maintenance_request("POST", "/configuration/reload")
        if action == "job_cancel":
            key = web_identity(body["id"])
            store.log("web_job_cancel", sender=sender, job=key)
            return await self.maintenance_request("POST", f"/jobs/{key}/cancel")
        if action in ("close_test", "stop_test", "force_stop_test", "delete_test"):
            key, task_id = uuid.uuid4().hex, web_identity(body["task_id"])
            mode = action.removesuffix("_test")
            job = tasks.jobs.get(task_id) or store.get("task", task_id)
            if mode != "close" and job and occupies_instance(job):
                raise ValueError("试服所属任务仍在进行，请先中止或结束该任务")
            arguments = {"mode": mode, "expected_directory": body["directory"]}
            if mode == "delete":
                arguments["force"] = body.get("force", False)
            store.log(
                "web_close_test_window" if mode == "close" else f"web_{action}",
                sender=sender,
                operation=key,
                task_id=task_id,
            )
            async with asyncio.timeout(25 if mode == "close" else None):
                result = await tasks.client.call(
                    body["instance"],
                    "test_server",
                    arguments,
                    operation_id=key,
                    task_id=task_id,
                )
            if mode == "delete" and job and job.get("cleanup", {}).get("pending"):
                job["cleanup"]["host_done"] = True
                tasks.save(job)
                await tasks.cleanup_local_trial(job)
                tasks.forget_settled(job)
            return result
        if action == "schedule":
            command = body["command"]
            if command not in ("create", "edit", "pause", "resume", "delete"):
                raise ValueError("未知的定时计划管理动作")
            path = (
                "/schedules"
                if command == "create"
                else f"/schedules/{web_identity(body['id'])}"
            )
            payload = {"action": command, "sender": sender}
            if command in ("create", "edit"):
                payload.update(instance=body["instance"], spec=body["spec"])
            async with asyncio.timeout(9):
                return await self.maintenance_request("POST", path, json=payload)
        if action not in SERVER_ACTIONS and action != "control_status":
            raise ValueError("未知的正式服管理动作")
        directory, name = body["directory"], body["instance"]
        try:
            if action == "control_status":
                async with tasks.create_lock, asyncio.timeout(12):
                    control = store.get("web_control", directory)
                    if control is None or control["instance"] != name:
                        raise ValueError("没有待核对的启停操作")
                    return await tasks.web_control_status(control, seal=True)
            result, _ = await tasks.control_instance(
                name, action, sender, directory=directory
            )
            return result
        except aiohttp.ClientError as exc:
            raise ValueError("未收到 B 的维护响应，请检查连接及 B 审计日志") from exc

    async def manage_tasks(self):
        sender = self.web_sender()
        tasks, store = self.plugin.tasks, self.plugin.store
        if request.method == "GET":
            state = request.query.get("state", "active")
            page = max(1, int(request.query.get("page", 1)))
            rows = filtered_tasks(store, state, request.query.get("search", ""))
            result = []
            prices = parse_prices(self.plugin.config.get("model_prices", []))
            for job in rows[(page - 1) * 30 : page * 30]:
                plan = job.get("plan")
                approved = job.get("approved_plan")
                result.append(
                    {
                        **{
                            field: job.get(field)
                            for field in (
                                "id",
                                "name",
                                "group",
                                "state",
                                "instance",
                                "directory",
                                "created",
                                "say_paused",
                                "pause_reason",
                                "cancel_pending",
                                "model_retry",
                                "active_provider_id",
                                "active_provider_slot",
                                "active_provider_cyber",
                                "cyber_fallback",
                                "archive_error",
                                "archive_state",
                                "pause_after_operation",
                                "brief",
                                "brief_updated_at",
                                "brief_error",
                                "resolution",
                            )
                        },
                        "plan": {"text": plan_text(plan), "code": plan["approval_code"]}
                        if plan
                        else None,
                        "mode": job.get("mode", "normal"),
                        "wakeup": job.get("wakeup"),
                        "wakeup_streak": job.get("wakeup_streak", 0),
                        "max_auto_wakeups": tasks.max_auto_wakeups,
                        "continuation": approved["snapshot"]["plan"].get("continuation")
                        if approved
                        else None,
                        "continuation_status": approved["status"] if approved else None,
                        "brief_running": job["id"] in tasks.brief_workers,
                        "usage": task_usage(store, job["id"], prices),
                        "token_limit": tasks.task_token_limit
                        * (1 + job.get("token_limit_renewals", 0)),
                    }
                )
            return {
                "items": result,
                "count": len(rows),
                "brief_batch": tasks.brief_batch,
                "missing_brief_count": sum(
                    not job.get("brief") and job["state"] not in ("running", "applying")
                    for job in rows
                ),
            }
        body = await request.json()
        action = body["action"]
        if action == "brief_batch_cancel":
            return {"batch": await tasks.cancel_brief_batch()}
        if action == "brief_batch":
            async with tasks.create_lock:
                if body.get("mode") == "missing":
                    state, search = body.get("state", "active"), body.get("search", "")
                    if not isinstance(state, str) or not isinstance(search, str):
                        raise ValueError("任务状态和搜索词须为字符串")
                    ids = [
                        job["id"]
                        for job in filtered_tasks(store, state, search)
                        if not job.get("brief")
                        and job["state"] not in ("running", "applying")
                    ]
                    only_missing = True
                else:
                    ids, only_missing = body.get("ids"), body.get("only_missing", False)
                    if (
                        not isinstance(ids, list)
                        or not ids
                        or any(
                            not isinstance(key, str) or not key.strip() for key in ids
                        )
                    ):
                        raise ValueError("请选择任务，编号须为非空字符串列表")
                    if not isinstance(only_missing, bool):
                        raise ValueError("only_missing 须为布尔值")
                return tasks.start_brief_batch(
                    list(dict.fromkeys(ids)), force=not only_missing, sender=sender
                )
        key = body["id"]
        if action in ("approve", "resume", "wake_now"):
            existing = tasks.jobs.get(key)
            if existing and (
                action == "resume"
                and existing["state"] == "paused"
                and not existing["stop_requested"]
                or action == "approve"
                and existing.get("plan")
                and isinstance(body.get("code"), str)
                and body["code"].strip().upper() == existing["plan"]["approval_code"]
                or action == "wake_now"
                and existing.get("wakeup")
            ):
                await tasks.wait_worker_idle(existing)
        async with tasks.create_lock:
            job = tasks.jobs.get(key)
            if action == "brief":
                job = job or store.get("task", key)
                if job is None:
                    raise ValueError("所选任务不存在")
                if job["state"] in ("running", "applying"):
                    raise ValueError(
                        "任务正在排查或执行，请等待任务暂停或结束后再生成介绍"
                    )
                return {"queued": tasks.brief_later(job, force=True), "running": True}
            if action == "archive":
                job = job or next(store.task_records(selected=[key]), None)
                if (
                    not job
                    or job["state"] != "done"
                    or job.get("resolution", "resolved") != "resolved"
                    or not job.get("archive_error")
                    or job.get("archive_state") not in ("pending", "ready")
                    or job.get("cancel_pending")
                    or key in tasks.archive_workers
                ):
                    raise ValueError("当前任务没有可重试的归档，或已在归档中")
                tasks.log(job, "web_task_control", sender=sender, action=action)
                tasks.jobs[key] = job
                tasks.archive_later(job)
                return {"queued": True}
            if (
                job is None
                or job["state"] in ("done", "stopped")
                or job["stop_requested"]
            ):
                raise ValueError("没有这个进行中的任务，或任务正在结束")
            if action not in (
                "say",
                "approve",
                "pause",
                "resume",
                "stop",
                "done",
                "wake_now",
            ):
                raise ValueError("未知的任务管理动作")
            tasks.log(job, "web_task_control", sender=sender, action=action)
            if action == "say":
                if type(body.get("enabled")) is not bool:
                    raise ValueError("请选择是否接收群成员反馈")
                tasks.set_say_mode(job, body["enabled"], sender)
            elif action == "approve":
                code = body.get("code")
                if not isinstance(code, str):
                    raise ValueError("请填写当前待批准方案短码")
                if plan := job.get("plan"):
                    reviewed = plan.get("reviewed", {})
                    record = store.get("tool_call", reviewed.get("call_id")) or {}
                    if (
                        record.get("task") != key
                        or record.get("id") != plan["id"]
                        or record.get("decision", {}).get("decision") != "allow"
                        or reviewed.get("arguments_hash") != plan_identity(plan)
                    ):
                        raise ValueError("当前方案缺少可核对的独立 AI 审核，不能批准")
                tasks.approve(job, sender, code.strip())
            elif action == "pause":
                tasks.pause_requested(job)
            elif action == "resume":
                tasks.resume(job)
            elif action == "wake_now":
                tasks.wake_now(job, sender=sender)
            else:
                archive = body.get("archive")
                if (
                    action == "done"
                    and "archive" in body
                    and not isinstance(archive, bool)
                ):
                    raise ValueError("archive 须为布尔值")
                tasks.stop(job, done=action == "done", archive=archive)
            return {
                "state": job["state"],
                "pause_after_operation": job.get("pause_after_operation", False),
            }

    async def knowledge(self):
        sender = self.web_sender()
        knowledge, store = self.plugin.tasks.knowledge, self.plugin.store
        async with knowledge.lock:
            if request.method == "GET":
                return knowledge.web_read(request.query.get("name"))
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("经验文档请求须为 JSON 对象")
            name, result = knowledge.web_save(body)
            store.log(
                "web_knowledge_saved",
                sender=sender,
                document=name,
                action=body.get("action") or "raw",
                previous=body.get("revision", body.get("index_revision")),
            )
            return result

    async def environment(self):
        self.web_sender()
        plugin = self.plugin
        proxy = {}
        for kind, value in getproxies().items():
            if kind in ("http", "https"):
                try:
                    parsed = urlsplit(value if "://" in value else "http://" + value)
                    proxy[kind.upper() + "_PROXY"] = (
                        f"{parsed.scheme}://{parsed.netloc.rsplit('@', 1)[-1]}"
                        if parsed.hostname
                        else "已设置"
                    )
                except ValueError:
                    proxy[kind.upper() + "_PROXY"] = "已设置"
            elif kind == "no":
                proxy["NO_PROXY"] = (
                    f"已设置（{len([part for part in value.split(',') if part.strip()])} 项）"
                )
        shell = await asyncio.to_thread(
            executable_status,
            plugin.tasks.workspace.powershell_path,
            powershell_version,
        )
        return {
            "powershell": shell,
            "memory_mib": plugin.workspace_memory.limit_mib,
            "proxy": proxy,
        }

    async def modrinth(self):
        sender = self.web_sender()
        try:
            async with asyncio.timeout(10):
                await self.plugin.tasks.downloads.request(
                    MODRINTH + "/search", {"query": "minecraft", "limit": 1}
                )
        except (aiohttp.ClientError, ValueError, TimeoutError) as exc:
            self.plugin.store.log(
                "web_modrinth_check", sender=sender, error=type(exc).__name__
            )
            raise ValueError(
                f"A 无法访问 Modrinth API（{type(exc).__name__}），请检查代理及 NO_PROXY"
            ) from exc
        return {"ok": True}

    async def connection_events(self):
        self.web_sender()
        page = max(1, int(request.query.get("page", 1)))
        rows = self.plugin.store.all("connection_alert")[::-1]
        return {"items": rows[(page - 1) * 30 : page * 30], "count": len(rows)}

    async def attachment(self):
        output = TemporaryFile()
        try:
            self.web_sender()
            params = {
                "id": web_identity(request.query["id"]),
                "attachment": web_identity(
                    request.query["attachment"], attachment=True
                ),
            }
            async with asyncio.timeout(90):
                await self.maintenance_request(
                    "GET", "/management/attachment", params=params, sink=output
                )
        except (ValueError, OSError, KeyError, RemoteError, TimeoutError) as exc:
            output.close()
            return error_response(str(exc) or "读取留证附件超时")
        except asyncio.CancelledError:
            output.close()
            raise

        def chunks():
            with output:
                yield from iter(lambda: output.read(262144), b"")

        return stream_response(
            chunks(),
            content_type="application/gzip",
            headers={
                "Content-Disposition": f'attachment; filename="{params["attachment"]}.gz"'
            },
        )

    async def diagnostic_file(self):
        filename = request.query.get("filename", "")
        if (
            Path(filename).name != filename
            or not filename.startswith("mcai-diagnostics-")
            or not filename.endswith(".zip")
        ):
            return error_response("诊断文件名无效")
        path = self.plugin.store.directory / "exports" / filename
        if not path.is_file():
            return error_response("诊断文件不存在")
        return file_response(path, filename=filename, content_type="application/zip")

    def notification_platforms(self):
        return [
            {
                "id": platform.config["id"],
                "name": meta.adapter_display_name or meta.name,
                "type": meta.name,
            }
            for platform in self.plugin.context.platform_manager.platform_insts
            for meta in [platform.meta()]
            if platform.config.get("id")
            and meta.support_proactive_message
            and meta.name != "webchat"
        ]

    async def monitor_overview(self):
        plugin = self.plugin
        scopes = {}
        for row in await plugin.trend_db.get_all_server_targets(include_deleted=True):
            scopes.setdefault(row["scope_id"], []).append(row)
        instances, error = [], None
        try:
            async with asyncio.timeout(3):
                rows = await plugin.monitor_instances()
            instances = [
                {"instance": row["instance"], "is_test": bool(row.get("is_test"))}
                for row in rows
            ]
        except (
            aiohttp.ClientError,
            RemoteError,
            TimeoutError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ) as exc:
            error = str(exc) or "读取 B 端实例清单超时"
        sharing = plugin.monitor_service.group_sharing
        return {
            "scopes": scopes,
            "read_only_scopes": [],
            "shared_child_scopes": {
                scope: access.data_scope_id
                for scope in scopes
                for route in [parse_scope_group_route(scope)]
                if (
                    access := sharing.resolve(
                        raw_scope_id=scope,
                        group_id=route.group_id if route else scope,
                        platform_id=route.platform_id if route else None,
                    )
                ).is_child
            },
            "config": {key: plugin.config.get(key, []) for key in MONITOR_FIELDS},
            "platforms": self.notification_platforms(),
            "b_instances": instances,
            "b_error": error,
        }

    async def monitor_settings(self):
        if not request.username:
            raise ValueError("请先登录设置页")
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("监控配置必须是 JSON 对象")
        try:
            await self.plugin.monitor_config.save(body)
        except RuntimeError as exc:
            raise ValueError(str(exc)) from exc
        return {"saved": True}

    async def monitor_servers(self):
        if not request.username:
            raise ValueError("请先登录设置页")
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("服务器操作必须是 JSON 对象")
        scope, action = body.get("scope_id"), body.get("action")
        if not isinstance(scope, str) or not scope.strip():
            raise ValueError("请选择群 scope")
        scope = scope.strip()
        db = self.plugin.trend_db
        if parse_scope_group_route(scope) is None and not await db.get_all_servers(
            scope, include_deleted=True
        ):
            raise ValueError("请填写完整群 scope：平台ID:GroupMessage:群号")
        required = {
            "add_external": ("name", "host"),
            "bind_managed": ("instance_id",),
            "upgrade_to_managed": ("identifier", "instance_id"),
            "unbind_managed": ("identifier",),
            "update": ("identifier",),
            "delete": ("identifier",),
            "purge": ("identifier",),
        }
        if not isinstance(action, str) or action not in required:
            raise ValueError("不支持的服务器操作")
        fields = {
            key: body[key]
            for key in ("identifier", "name", "host", "instance_id")
            if key in body
        }
        if type(fields.get("identifier")) is int:
            fields["identifier"] = str(fields["identifier"])
        if any(not isinstance(value, str) for value in fields.values()):
            raise ValueError("服务器参数必须是文本")
        fields = {key: value.strip() for key, value in fields.items()}
        if any(not fields.get(key) for key in required[action]):
            raise ValueError("缺少服务器操作参数")
        if action == "update" and not {"name", "host"} & fields.keys():
            raise ValueError("请输入新名称或新地址")
        try:
            row = await self.plugin.change_monitor_server(scope, action, fields)
        except sqlite3.IntegrityError as exc:
            raise ValueError("服务器名称、地址或托管实例 ID 已在本群使用") from exc
        except aiohttp.ClientError as exc:
            raise ValueError(f"无法连接 B：{exc}") from exc
        return {"server": row}

    async def settings(self):
        plugin = self.plugin
        if request.method == "POST":
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("配置请求必须是 JSON 对象")
            if MONITOR_FIELDS & body.keys():
                raise ValueError("监控配置请在「服务器监控」单独保存")
            schema = json.loads(
                (Path(__file__).parents[1] / "_conf_schema.json").read_text(
                    encoding="utf-8"
                )
            )
            fields = {key: value for key, value in body.items() if key in schema}
            types = {
                "string": str,
                "int": int,
                "bool": bool,
                "list": list,
                "object": dict,
            }

            def validate_field(field, value, spec):
                if type(value) is not types[spec["type"]]:
                    raise ValueError(f"{field} 类型不正确")
                if spec["type"] == "object":
                    for key, item in value.items():
                        if key not in spec["items"]:
                            raise ValueError(f"{field}.{key} 不是有效配置项")
                        validate_field(f"{field}.{key}", item, spec["items"][key])
                elif "options" in spec and value not in spec["options"]:
                    raise ValueError(f"{field} 仅支持 {' 或 '.join(spec['options'])}")

            for key, value in fields.items():
                validate_field(key, value, schema[key])
            if not 1 <= fields.get("task_max_wakeup_minutes", 1440) <= 10080:
                raise ValueError("单次定时唤醒最长等待分钟数须为 1 至 10080")
            if not 0 <= fields.get("task_max_auto_wakeups", 6) <= 100:
                raise ValueError("连续自动唤醒次数上限须为 0 至 100")
            if "host_token" in fields and not fields["host_token"].strip():
                del fields["host_token"]
            if any(
                fields.get(key, 0) < 0
                for key in (
                    "task_token_limit",
                    "model_failure_pause_minutes",
                    "backup_cooldown_minutes",
                    "member_ask_cooldown_seconds",
                    "command_debounce_seconds",
                )
            ):
                raise ValueError(
                    "单任务 token 上限、自动暂停分钟数、备用冷却分钟数、问答冷却秒数及命令防抖秒数不能小于 0"
                )
            if "model_prices" in fields:
                parse_prices(fields["model_prices"])
            if "model_price_meta" in body and (
                not isinstance(body["model_price_meta"], dict)
                or not all(
                    isinstance(row, dict) for row in body["model_price_meta"].values()
                )
            ):
                raise ValueError("模型价格来源须为提供商到来源对象的映射")
            if fields.get("host_offline_alert_minutes", 3) < 1:
                raise ValueError("B 失联告警分钟数至少为 1")
            if fields.get("auto_cleanup_days", 0) < 0:
                raise ValueError("自动清理天数不能小于 0")
            allowed = fields.get("group_ids", plugin.config.get("group_ids", []))
            incident_routes(
                fields.get("incident_routes", plugin.config.get("incident_routes", [])),
                allowed,
            )
            route = host_offline_route(
                fields.get(
                    "host_offline_route", plugin.config.get("host_offline_route", "")
                ),
                allowed,
            )
            if "host_offline_route" in fields:
                fields["host_offline_route"] = route
            if (
                "group_forward_threshold" in fields
                and fields["group_forward_threshold"] < 1
            ):
                raise ValueError("QQ 长回复合集门槛须为正整数")
            if (
                not 1
                <= fields.get("ask_max_steps", plugin.config.get("ask_max_steps", 10))
                <= 200
            ):
                raise ValueError("只读问答模型步数为 1–200")
            if (
                fields.get(
                    "ask_timeout_seconds",
                    plugin.config.get("ask_timeout_seconds", 180),
                )
                < 1
            ):
                raise ValueError("只读问答超时秒数须为正整数")
            for key in (
                "provider_id",
                "review_provider_id",
                "backup_provider_id",
                "backup_review_provider_id",
                "cyber_provider_id",
                "cyber_review_provider_id",
                "cyber_backup_provider_id",
                "cyber_backup_review_provider_id",
            ):
                if fields.get(key):
                    provider = await self.provider(fields[key])
                    if not is_supported_provider(provider):
                        if key in (
                            "cyber_provider_id",
                            "cyber_review_provider_id",
                            "cyber_backup_provider_id",
                            "cyber_backup_review_provider_id",
                        ):
                            raise ValueError(
                                "Cyber 退避模型（含审核与备用）仅支持 OpenAI 兼容 Chat／Responses 提供商"
                            )
                        raise ValueError(
                            "排障与审核模型（含备用）仅支持 OpenAI 兼容 Chat／Responses 提供商"
                        )
            merged_models = {**plugin.config, **fields}
            if merged_models.get("backup_provider_id") and merged_models.get(
                "backup_provider_id"
            ) == merged_models.get("provider_id"):
                raise ValueError("备用排障模型不能与主排障模型相同")
            if merged_models.get("backup_review_provider_id") and merged_models.get(
                "backup_review_provider_id"
            ) == merged_models.get("review_provider_id"):
                raise ValueError("备用审核模型不能与主审核模型相同")
            if (
                merged_models.get("cyber_fallback_action", "pause")
                not in CYBER_FALLBACK_ACTIONS
            ):
                raise ValueError("cyber_fallback_action 仅支持 pause 或 fallback")
            if merged_models.get(
                "cyber_fallback_action", "pause"
            ) == "fallback" and not merged_models.get("cyber_provider_id"):
                raise ValueError(
                    "启用 Cyber 风控切换退避策略时，必须配置 Cyber 退避主模型"
                )
            if merged_models.get("cyber_review_provider_id") and not merged_models.get(
                "cyber_provider_id"
            ):
                raise ValueError(
                    "配置 Cyber 退避主审核模型前，必须先配置 Cyber 退避主模型"
                )
            if merged_models.get("cyber_backup_provider_id"):
                if not merged_models.get("cyber_provider_id"):
                    raise ValueError(
                        "配置 Cyber 退避备用模型前，必须先配置 Cyber 退避主模型"
                    )
                if merged_models.get("cyber_backup_provider_id") == merged_models.get(
                    "cyber_provider_id"
                ):
                    raise ValueError("Cyber 退避备用模型不能与 Cyber 退避主模型相同")
            if merged_models.get("cyber_backup_review_provider_id"):
                effective_cyber_review = merged_models.get(
                    "cyber_review_provider_id"
                ) or merged_models.get("cyber_provider_id")
                if not effective_cyber_review:
                    raise ValueError(
                        "配置 Cyber 退避备用审核模型前，必须先配置 Cyber 退避主模型"
                    )
                if (
                    merged_models.get("cyber_backup_review_provider_id")
                    == effective_cyber_review
                ):
                    raise ValueError(
                        "Cyber 退避备用审核模型不能与 Cyber 退避主审核模型相同"
                    )
            async with plugin.tasks.create_lock:
                if (
                    not 1
                    <= fields.get("max_steps", plugin.config.get("max_steps", 40))
                    <= 200
                ):
                    raise ValueError("模型步数为 1–200")
                if (
                    plugin.tasks.workers
                    or plugin.tasks.archive_workers
                    or plugin.tasks.local_jobs.workers
                    or (self.worker and not self.worker.done())
                ):
                    raise ValueError(
                        "任务或能力测试正在运行，请暂停任务或等待操作完成后保存 A 配置"
                    )
                for field in SLOT_CAPABILITY_FIELDS.values():
                    if field in fields:
                        fields[field] = {
                            **SLOT_CAPABILITY_DEFAULTS,
                            **plugin.config.get(field, {}),
                            **fields[field],
                        }
                config = {**plugin.config, **fields}
                client = self.connection_client(fields)
                agent = AstrBotAgent(
                    plugin.context,
                    config.get("provider_id", ""),
                    config.get("max_steps", 40),
                    rules_path=self.rules_path,
                    review_rules_path=self.review_rules_path,
                    summary_rules_path=self.summary_rules_path,
                    cyber_rules_path=self.cyber_rules_path,
                    review_provider_id=config.get("review_provider_id", ""),
                    review_reasoning_effort=config.get("review_reasoning_effort", ""),
                    backup_provider_id=config.get("backup_provider_id", ""),
                    backup_reasoning_effort=config.get("backup_reasoning_effort", ""),
                    backup_review_provider_id=config.get(
                        "backup_review_provider_id", ""
                    ),
                    backup_review_reasoning_effort=config.get(
                        "backup_review_reasoning_effort", ""
                    ),
                    backup_cooldown_minutes=config.get("backup_cooldown_minutes", 10),
                    cyber_fallback_action=config.get("cyber_fallback_action", "pause"),
                    cyber_provider_id=config.get("cyber_provider_id", ""),
                    cyber_reasoning_effort=config.get("cyber_reasoning_effort", ""),
                    cyber_review_provider_id=config.get("cyber_review_provider_id", ""),
                    cyber_review_reasoning_effort=config.get(
                        "cyber_review_reasoning_effort", ""
                    ),
                    cyber_backup_provider_id=config.get("cyber_backup_provider_id", ""),
                    cyber_backup_reasoning_effort=config.get(
                        "cyber_backup_reasoning_effort", ""
                    ),
                    cyber_backup_review_provider_id=config.get(
                        "cyber_backup_review_provider_id", ""
                    ),
                    cyber_backup_review_reasoning_effort=config.get(
                        "cyber_backup_review_reasoning_effort", ""
                    ),
                    enable_cyber_prompt=config.get("enable_cyber_prompt", False),
                    backup_capabilities=config.get("backup_capabilities"),
                    cyber_capabilities=config.get("cyber_capabilities"),
                    cyber_backup_capabilities=config.get("cyber_backup_capabilities"),
                    reasoning_effort=config.get("reasoning_effort", ""),
                    fast_reasoning_effort=config.get("fast_reasoning_effort", ""),
                    forward_progress=config.get("forward_progress", False),
                    enable_web_search=config.get("enable_web_search", True),
                    web_search_tool_type=config.get(
                        "web_search_tool_type", "web_search"
                    ),
                    web_search_mode=config.get("web_search_mode", "cached"),
                    workspace_java_path=config.get("workspace_java_path", ""),
                    enable_alpha_search=config.get("enable_alpha_search", False),
                    enable_remote_compaction=config.get(
                        "enable_remote_compaction", False
                    ),
                    remote_compaction_mode=config.get(
                        "remote_compaction_mode", "compaction_trigger"
                    ),
                )
                workspace = workspace_root(config, plugin.store.directory)
                shell = config.get("workspace_powershell_path", "")
                if shell:
                    shell = str((plugin.store.directory / shell).resolve())
                shell = await asyncio.to_thread(powershell_path, shell)
                async with plugin.config_write_lock:
                    if not await plugin.config.save_config_async(fields):
                        raise ValueError("配置已被更新的保存请求替代，请重新读取设置")
                    if "model_price_meta" in body:
                        plugin.store.save(
                            "model_price_meta", "bindings", body["model_price_meta"]
                        )
                    plugin.tasks.workspace.root = workspace
                    plugin.tasks.workspace.powershell_path = shell
                    if "curseforge_api_key" in fields:
                        plugin.tasks.downloads.config["curseforge_api_key"] = fields[
                            "curseforge_api_key"
                        ]
                    # Background requests can still hold this client across the swap.
                    plugin.tasks.retired_clients.append(plugin.tasks.client)
                    plugin.tasks.client, plugin.tasks.agent = client, agent
                    plugin.tasks.task_token_limit = config.get("task_token_limit", 0)
                    plugin.tasks.max_wakeup_minutes = config.get(
                        "task_max_wakeup_minutes", 1440
                    )
                    plugin.tasks.max_auto_wakeups = config.get(
                        "task_max_auto_wakeups", 6
                    )
                    plugin.tasks.model_failure_pause_minutes = config.get(
                        "model_failure_pause_minutes", 0
                    )
                    return {"saved": True}
        providers = plugin.context.get_all_providers()
        return {
            "config": {
                "web_search_mode": "cached",
                "workspace_java_path": "",
                "task_max_wakeup_minutes": 1440,
                "task_max_auto_wakeups": 6,
                "host_offline_route": "",
                "command_debounce_seconds": 10,
                "backup_provider_id": "",
                "fast_reasoning_effort": "",
                "backup_reasoning_effort": "",
                "backup_review_provider_id": "",
                "backup_review_reasoning_effort": "",
                "backup_cooldown_minutes": 10,
                "cyber_fallback_action": "pause",
                "cyber_provider_id": "",
                "cyber_reasoning_effort": "",
                "cyber_review_provider_id": "",
                "cyber_review_reasoning_effort": "",
                "cyber_backup_provider_id": "",
                "cyber_backup_reasoning_effort": "",
                "cyber_backup_review_provider_id": "",
                "cyber_backup_review_reasoning_effort": "",
                "enable_cyber_prompt": False,
                **{
                    key: value
                    for key, value in plugin.config.items()
                    if key not in ("host_token", "curseforge_api_key")
                },
                **{
                    field: {**SLOT_CAPABILITY_DEFAULTS, **plugin.config.get(field, {})}
                    for field in SLOT_CAPABILITY_FIELDS.values()
                },
            },
            "host_token_configured": bool(plugin.config.get("host_token")),
            "curseforge_configured": bool(plugin.config.get("curseforge_api_key")),
            "platforms": self.notification_platforms(),
            "providers": [
                {
                    "id": provider.provider_config["id"],
                    "name": provider.provider_config.get(
                        "name", provider.provider_config["id"]
                    ),
                    "model": provider.get_model(),
                    "type": provider.provider_config.get("type", ""),
                    "protocol": provider_protocol(provider) or "",
                }
                for provider in providers
            ],
        }

    def connection_client(self, body):
        if not isinstance(body, dict):
            raise ValueError("连接配置必须是 JSON 对象")
        config = self.plugin.config
        for key in ("host_url", "host_token", "host_fingerprint"):
            if key in body and not isinstance(body[key], str):
                raise ValueError(f"{key} 类型不正确")
        token = body.get("host_token", "")
        url = body.get("host_url", config.get("host_url", "")).strip()
        if not is_host_configured({"host_url": url}):
            return UnconfiguredHostClient()
        fingerprint = body.get("host_fingerprint", config.get("host_fingerprint", ""))
        fingerprints = [
            "".join(value.replace(":", "").split()).lower()
            for value in (fingerprint, config.get("host_fingerprint", ""))
        ]
        if not token.strip() and (
            url.rstrip("/") != config.get("host_url", "").strip().rstrip("/")
            or fingerprints[0] != fingerprints[1]
        ):
            raise ValueError("变更 B 地址或证书指纹时，必须重新填写非空 host_token")
        token = token if token.strip() else config.get("host_token", "")
        return HostClient(url, token, fingerprint)

    async def connection_test(self):
        client = self.connection_client(await request.json())
        if (
            not client.configured
            or not client.token.strip()
            or not urlsplit(client.url).hostname
        ):
            raise ValueError("连接测试需要完整的 host_url 与非空 host_token")
        try:
            async with asyncio.timeout(15):
                instances = await client.request("GET", "/instances")
            return {"ok": True, "instances": len(instances)}
        finally:
            await client.close()

    async def host(self):
        async with asyncio.timeout(20):
            if request.method == "GET":
                return await self.plugin.tasks.client.request("GET", "/configuration")
            return await self.plugin.tasks.client.request(
                "PUT", "/configuration", json=await request.json()
            )

    async def curseforge(self):
        async with asyncio.timeout(100):
            result = await self.plugin.tasks.downloads.request(
                "https://api.curseforge.com/v1/games/432"
            )
            return {"ok": True, "game": result["data"]["name"]}

    async def cancel_capabilities(self):
        if self.worker and not self.worker.done():
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
        return {"cancelled": True}

    async def capabilities(self):
        config = self.plugin.config
        manager = self.plugin.context.provider_manager
        slots = {
            "primary": (
                "provider_id",
                "reasoning_effort",
                "review_provider_id",
                "review_reasoning_effort",
                "result",
                "latest",
                "排障模型",
            ),
            "backup": (
                "backup_provider_id",
                "backup_reasoning_effort",
                "backup_review_provider_id",
                "backup_review_reasoning_effort",
                "backup_result",
                "backup_latest",
                "备用排障模型",
            ),
            "cyber_primary": (
                "cyber_provider_id",
                "cyber_reasoning_effort",
                "cyber_review_provider_id",
                "cyber_review_reasoning_effort",
                "cyber_primary_result",
                "cyber_primary_latest",
                "Cyber 退避主模型",
            ),
            "cyber_backup": (
                "cyber_backup_provider_id",
                "cyber_backup_reasoning_effort",
                "cyber_backup_review_provider_id",
                "cyber_backup_review_reasoning_effort",
                "cyber_backup_result",
                "cyber_backup_latest",
                "Cyber 退避备用模型",
            ),
        }

        def probe_settings(target):
            provider_key, effort_key, review_key, review_effort_key, *_ = slots[target]
            fields = (provider_key, effort_key)
            if review_key:
                fields += (review_key, review_effort_key)
            settings = {key: config.get(key, "") for key in fields}
            block = SLOT_CAPABILITY_FIELDS.get(target)
            source = config.get(block, {}) if block else config
            settings["web_search_mode"] = source.get("web_search_mode", "cached")
            return settings

        def identity(main, review, target, settings):
            review_effort_key = slots[target][3]
            review_settings = (
                {review_effort_key: settings[review_effort_key]}
                if target != "primary" and review_effort_key
                else {}
            )
            return (
                provider_identity(main, settings) if main is not None else None,
                provider_identity(review, review_settings)
                if review is not None
                else None,
            )

        if request.method == "GET":
            running = bool(self.worker and not self.worker.done())
            response = {
                "running": running,
                "running_target": self.running_target if running else None,
            }
            for target, (provider_key, _, review_key, _, attr, _, _) in slots.items():
                saved = getattr(self, attr)
                response[attr] = saved
                stale = False
                if saved:
                    settings = probe_settings(target)
                    main = (
                        await manager.get_provider_by_id(settings[provider_key])
                        if settings[provider_key]
                        else None
                    )
                    review = (
                        await manager.get_provider_by_id(settings[review_key])
                        if review_key and settings[review_key]
                        else None
                    )
                    stale = identity(main, review, target, settings) != (
                        saved.get("identity"),
                        saved.get("review_identity"),
                    )
                response["stale" if target == "primary" else f"{target}_stale"] = stale
            return response

        body = await request.json() if request.method == "POST" else {}
        target = body.get("target", "primary") if isinstance(body, dict) else "primary"
        if not isinstance(target, str) or target not in slots:
            raise ValueError("未知的能力测试目标")
        only = body.get("only") if isinstance(body, dict) else None
        if only is not None and (
            not isinstance(only, str) or only not in CAPABILITY_ITEMS
        ):
            raise ValueError("未知的单项能力测试")
        if self.worker and not self.worker.done():
            raise ValueError("能力测试已在运行")
        if self.plugin.tasks.workers:
            raise ValueError("请先暂停排障任务，再测试模型能力")

        (
            provider_key,
            effort_key,
            review_key,
            review_effort_key,
            attr,
            store_key,
            label,
        ) = slots[target]
        settings = probe_settings(target)
        main_id, review_id = settings[provider_key], settings.get(review_key)
        if not main_id and not (target in ("backup", "cyber_backup") and review_id):
            if target == "backup":
                raise ValueError("请先选择备用排障模型或备用审核模型")
            if target == "cyber_backup":
                raise ValueError("请先选择Cyber 退避备用模型或Cyber 退避备用审核模型")
            if target != "primary":
                raise ValueError(f"请先选择{label}")
        main = await self.provider(main_id) if main_id or target == "primary" else None
        review = await self.provider(review_id) if review_id else None
        if main is not None and not is_supported_provider(main):
            raise ValueError(f"{label}仅支持 OpenAI 兼容 Chat／Responses 提供商")
        if review is not None and not is_supported_provider(review):
            raise ValueError("审核模型仅支持 OpenAI 兼容 Chat／Responses 提供商")

        previous = getattr(self, attr)

        def progress(result):
            if (
                only
                and previous
                and (result.get("identity"), result.get("review_identity"))
                == (previous.get("identity"), previous.get("review_identity"))
                and "items" in result
            ):
                items = {only: result["items"][only]} if only in result["items"] else {}
                result = {**result, "items": {**previous["items"], **items}}
            setattr(self, attr, result)
            self.plugin.store.save("capability_test", store_key, result)

        async def run():
            try:
                kwargs = {"store": self.plugin.store, "only": only}
                if target == "primary":
                    result = await test_capabilities(
                        main, review, settings, progress, **kwargs
                    )
                elif target == "backup":
                    result = await test_backup_capabilities(
                        main, review, settings, progress, **kwargs
                    )
                else:
                    result = await test_cyber_capabilities(
                        main,
                        settings,
                        progress,
                        target=target,
                        effort_key=effort_key,
                        review=review,
                        review_effort_key=review_effort_key,
                        **kwargs,
                    )
                if only is None and main is not None:
                    changes = detected_settings(result)
                    block = SLOT_CAPABILITY_FIELDS.get(target)
                    if changes:
                        async with self.plugin.config_write_lock:
                            updated = (
                                {
                                    **SLOT_CAPABILITY_DEFAULTS,
                                    **config.get(block, {}),
                                    **changes,
                                }
                                if block
                                else changes
                            )
                            if not await config.save_config_async(
                                {block: updated} if block else changes
                            ):
                                raise ValueError(
                                    "能力配置已被更新的保存请求替代，请重新测试"
                                )
                            agent = self.plugin.tasks.agent
                            if block:
                                setattr(agent, block, updated)
                            else:
                                for key, value in changes.items():
                                    setattr(agent, key, value)
                    result["applied"] = changes
                progress(result)
            except asyncio.CancelledError:
                if current := getattr(self, attr):
                    progress({**current, "cancelled": True})
                raise
            except Exception as exc:
                self.plugin.store.log("capability_test_error", error=str(exc))
                progress(
                    {**(getattr(self, attr) or {}), "error": str(exc), "complete": True}
                )
            finally:
                self.running_target = None

        setattr(self, attr, None)
        self.running_target = target
        self.worker = asyncio.create_task(run())
        return (
            {"started": True}
            if target == "primary"
            else {"started": True, "target": target}
        )

    async def close(self):
        self.retention_worker.cancel()
        await asyncio.gather(self.retention_worker, return_exceptions=True)
        if self.worker and not self.worker.done():
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
