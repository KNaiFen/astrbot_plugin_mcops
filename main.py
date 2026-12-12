import asyncio
import difflib
import hashlib
import json
import math
import re
import shutil
import sqlite3
import time
import uuid
from datetime import datetime
from pathlib import Path

import aiohttp
from astrbot.api import AstrBotConfig
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.message_components import At, File, Image, Node, Nodes, Plain, Reply
from astrbot.api.star import Context, Star
from astrbot.core.utils.astrbot_path import get_astrbot_data_path

from .mcai.astrbot_agent import AstrBotAgent
from .mcai.attachments import message_attachments, receive_attachments, recognize_image
from .mcai.client import (
    HostClient,
    RemoteError,
    UnconfiguredHostClient,
    is_host_configured,
)
from .mcai.configuration import (
    allowed_group_ids,
    host_offline_route,
    incident_routes,
    powershell_path,
)
from .mcai.downloads import Downloads
from .mcai.jobs import Jobs
from .mcai.memory_job import MemoryJob
from .mcai.model_usage import parse_prices, task_usage
from .mcai.monitor.config_store import MonitorConfigManager
from .mcai.monitor.database import AmbiguousPurgeTargetError, TrendDatabase
from .mcai.monitor.formatters import (
    MAX_STATUS_SERVERS,
    format_all_server_ids,
    format_ambiguous_purge_message,
    format_binding,
    format_cleanup_message,
    format_server_address,
    format_status,
    format_target,
)
from .mcai.monitor.mcdata_args import parse_mcdata_arguments
from .mcai.monitor.monitor_service import MonitorService
from .mcai.monitor.server_address import ServerAddressError, parse_server_address
from .mcai.monitor.server_match import match_server
from .mcai.monitor.server_target import (
    ServerTarget,
    TargetResolver,
    normalize_instance_id,
)
from .mcai.monitor.status_provider import (
    CompositeStatusProvider,
    ManagedProbeProvider,
    McstatusProvider,
)
from .mcai.monitor.trend_service import TrendService
from .mcai.monthly_logs import A_LOGS, rotate
from .mcai.paths import workspace_root
from .mcai.plans import approval_command, plan_sections, schedule_time
from .mcai.readonly import answer_question, server_status
from .mcai.runtime_rules import install_rules
from .mcai.storage import Store
from .mcai.tasks import (
    AI_COMMAND_SUFFIXES,
    AI_COMMANDS,
    FORCE_ACTIONS,
    LEGACY_AI_COMMANDS,
    MC_COMMANDS,
    SERVER_ACTIONS,
    Tasks,
    format_delay_label,
    format_local_time,
    format_short_clock,
    space_commands,
)
from .mcai.tracing import trace_event
from .mcai.workspace import Workspace

ALL_COMMANDS = AI_COMMANDS | MC_COMMANDS
MEMBER_COMMANDS = frozenset(
    {
        "aisay",
        "aistatus",
        "aihelp",
        "ailist",
        "aiplan",
        "aiask",
        "mc",
        "mcinfo",
        "mclist",
        "mcdata",
        "mcget",
        "mcids",
        "mchelp",
        "mctime",
    }
)
MOVED_COMMANDS = {
    "aiserver": "mc",
    "aiswitch": "mcswitch",
    "aicmd": "mccmd",
    "aischedule": "mctime",
    "mcschedule": "mctime",
    "mcup": "mcupdate",
}
LEGACY_MCAI_MOVED = {
    "mcaiserver": "mc",
    "mcaiswitch": "mcswitch",
    "mcaicmd": "mccmd",
    "mcaischedule": "mctime",
}
HELP_ALIASES = frozenset({"mchelp"})
GROUP_MESSAGE_PART_LIMIT = 1800
DEFAULT_GROUP_FORWARD_THRESHOLD = 400
DEFAULT_COMMAND_DEBOUNCE_SECONDS = 10
MAX_INCIDENT_NOTIFY_AGE = 1800
MAX_INCIDENT_BATCH_LINES = 8
ACK_EMOJI_ID = "476"
HELP_TEXT = (
    "MCOps 群命令指南\n"
    "说明：任务名不含空格、最多 40 字；命令与参数间留空格；有唤醒前缀限制时请带前缀（默认 / ）或 @Bot。\n"
    "\n"
    "【AI 排障与任务】\n"
    "• 只读 AI 问答（默认仅管理员，不改文件不发命令）：\n"
    "  “/aiask 问题” （例： “/aiask cti服现在 TPS 为什么下降了？” ）\n"
    "\n"
    "【创建任务与补充线索】\n"
    "• 创建任务（管理员）：\n"
    "  “/ainew 任务名 问题描述” （例： “/ainew 主城卡顿 cti服昨天更新后一直掉TPS” ）\n"
    "  也可回复/引用玩家消息后发送 “/ainew 任务名 [补充说明]” ；任务名后的整段文字均作为内容，支持空格和换行，也可以直接附上或引用群文件和图片。\n"
    "• 轻度运维（管理员）：\n"
    "  “/airun 需求描述” （自动分配 r1、r2 等短名，无需起名，完成后自动收尾且不归档）\n"
    "  同样支持回复/引用消息后发送 “/airun [补充说明]” ，或直接附带群文件和图片。\n"
    "• 补充线索／继续排查（群成员）：\n"
    "  “/aisay 任务名 内容” （例： “/aisay 主城卡顿 坐标 120 65 -300 附近复现” ）\n"
    "  支持空格、换行及附带或引用群文件和图片；任务卡住、需要补条件或继续下达方向时都可用它推进。\n"
    "• 控制成员补充（管理员）：\n"
    "  “/aisaymode 任务名 false” （暂停普通成员补充）\n"
    "  “/aisaymode 任务名 true” （恢复开启；管理员始终可用 “/aisay 任务名 内容” ）\n"
    "\n"
    "【查看进度与方案】\n"
    "• 活动任务列表（群成员）： “/ailist [页码]” （省略页码默认第 1 页）\n"
    "• 任务进度与用量（群成员）： “/aistatus 任务名”\n"
    "• 待批或已批方案（群成员）： “/aiplan 任务名”\n"
    "\n"
    "【审批与任务控制（仅管理员）】\n"
    "• 批准待执行方案： “/aiapply 短码” （3 位短码，例： “/aiapply 9F2” ）；本群仅有一条 /airun 待批方案时可直接发 “/aiapply” ；罕见重码时可带任务名 “/aiapply 任务名 短码” 。\n"
    "• 暂停任务进度： “/aipause 任务名” （保留服务端占用与进度）\n"
    "• 续接暂停任务： “/airesume 任务名” （会一并读取暂停期间保存的补充）\n"
    "• 中止任务： “/aistop 任务名” （停止排查并释放服务端，不归档经验）\n"
    "• 结束任务： “/aidone 任务名 [归档|不归档]” （暂停或有未完成多轮方案时默认仅收尾，否则默认验收并归档；也支持 --archive／--no-archive／手动）。\n"
    "\n"
    "【MC 监控与控服】\n"
    "• 群成员： “/mc [目标]” 查在线人数与玩家， “/mcinfo 目标” 查单服详情， “/mclist” 仅列在用服务器， “/mcget 目标” 查地址， “/mcids” 列全部编号。\n"
    "• 趋势： “/mcdata [目标] [时间]” ，例如 “/mcdata 1 12h” 或 “/mcdata 7d” 。\n"
    "• 定时计划：群成员使用 “/mctime list” ，管理员使用 “/mctime pause|resume|delete 编号” 。\n"
    "• 管理员： “/mcadd 名称 地址” 、 “/mcbind B实例ID [显示名] [公开地址]” 、 “/mcbind upgrade 目标 B实例ID” 、 “/mcunbind 目标 [外置地址]” 。\n"
    "• 管理员： “/mcupdate 目标 新名称|新地址” 、 “/mcdel 目标” 归档、 “/mcpurge 目标” 清除历史、 “/mccleanup” 清理陈旧外置服。\n"
    "• 启停托管服： “/mcswitch 目标 start|stop|restart|forcestop|forcerestart [confirm]” ，强制动作按提示确认。\n"
    "• 控制台： “/mccmd 目标 命令” ，也可把命令写在下一行。停服与重启请用 “/mcswitch” 。\n"
    "\n"
    "【帮助】\n"
    "• 查看本帮助： “/aihelp” 或 “/mchelp”"
)


def canonical_command(name: str) -> str:
    if name in HELP_ALIASES:
        return "aihelp"
    return name


def command_fingerprint(text, parts=()):
    def media(part):
        # File.file may resolve or download the file; the fingerprint only reads metadata.
        if isinstance(part, File):
            return ("file", part.name, part.url, part.file_)
        if isinstance(part, Image):
            return ("image", part.url, part.file)

    features = []
    for part in parts:
        if isinstance(part, Reply):
            features.append(
                (
                    "reply",
                    str(part.id or ""),
                    (part.message_str or "").strip(),
                    tuple(item for child in part.chain or () if (item := media(child))),
                )
            )
        elif item := media(part):
            features.append(item)
    return (text.replace("\r\n", "\n").replace("\r", "\n"), tuple(features))


def parse_mccmd(raw_text: str) -> tuple[str, str]:
    usage = (
        "用法：\n/mccmd 实例ID\n命令\n"
        "（也兼容单行 “/mccmd 实例ID 命令” ，命令前带不带 / 均可）。\n"
        "例：\n/mccmd cti\nspark tps\n"
        "请用 “/mc” 查询实例 ID。"
    )
    normalized = raw_text.strip().replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    first_parts = lines[0].split(maxsplit=2)
    if len(first_parts) < 2:
        raise ValueError(usage)
    if len(lines) == 1:
        if len(first_parts) != 3:
            raise ValueError(usage)
        return first_parts[1], first_parts[2]
    if len(first_parts) == 2:
        body_lines = [line for line in lines[1:] if line.strip()]
        if not body_lines:
            raise ValueError(usage)
        if len(body_lines) == 1:
            return first_parts[1], body_lines[0]
    raise ValueError("控制台命令必须为单行文本，未发送命令。")


def _is_one_edit(left: str, right: str) -> bool:
    """Return True if two lowercase ASCII tokens differ by a single Damerau-Levenshtein edit."""
    if left == right or abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        diffs = [i for i, (a, b) in enumerate(zip(left, right)) if a != b]
        return len(diffs) == 1 or (
            len(diffs) == 2
            and diffs[1] == diffs[0] + 1
            and left[diffs[0]] == right[diffs[1]]
            and left[diffs[1]] == right[diffs[0]]
        )
    short, long = (left, right) if len(left) < len(right) else (right, left)
    for index, char in enumerate(short):
        if char != long[index]:
            return short[index:] == long[index + 1 :]
    return True


def _close_suffix_commands(sub: str, *, allow_fuzzy: bool) -> list[str]:
    candidates = [s for s in AI_COMMAND_SUFFIXES if _is_one_edit(sub, s)]
    if allow_fuzzy:
        for item in difflib.get_close_matches(
            sub, AI_COMMAND_SUFFIXES, n=2, cutoff=0.6
        ):
            if item not in candidates:
                candidates.append(item)
    return [f"ai{item}" for item in candidates[:2]]


def command_typo_message(text):
    """Return a helpful correction hint for mistyped /ai..., /mc..., or retired /mcai... commands, or None."""
    raw = text.strip()
    has_slash = raw.startswith("/")
    stripped = raw.removeprefix("/")
    if not stripped:
        return None
    head, *rest = stripped.split(maxsplit=1)
    tail = rest[0] if rest else ""
    lower_head = head.lower()
    if moved := MOVED_COMMANDS.get(lower_head):
        if lower_head in ("mcschedule", "mcup"):
            return f"“/{head}” 已改为 “/{moved}”，请改用 “/{moved}” 。"
        return f"“/{head}” 已归入 /mc 系列，请改用 “/{moved}” 。"
    if lower_head == "mcai":
        if not tail:
            return (
                "旧前缀 /mcai 已更换，不再兼容。请改用 /ai… 或 /mc… 指令，"
                "例如查看帮助请发送 “/aihelp” 或 “/mchelp” ，查看服务端状态请发送 “/mc” 。"
            )
        sub, *more = tail.split(maxsplit=1)
        sub_lower = sub.lower()
        if moved_sub := MOVED_COMMANDS.get("ai" + sub_lower):
            suggestion = f"/{moved_sub} {more[0]}".strip() if more else f"/{moved_sub}"
            return (
                f"旧前缀 /mcai 已更换，不再兼容，请改用 “{suggestion}” 。\n"
                "发送 “/aihelp” 或 “/mchelp” 可查看全部指令。"
            )
        candidate = "ai" + sub_lower
        if candidate in AI_COMMANDS:
            suggestion = f"/{candidate} {more[0]}".strip() if more else f"/{candidate}"
            return (
                f"旧前缀 /mcai 已更换（且指令名间不加空格），请改用 “{suggestion}” 。\n"
                "发送 “/aihelp” 或 “/mchelp” 可查看全部指令。"
            )
        if sub.isascii():
            close = _close_suffix_commands(sub_lower, allow_fuzzy=True)
            if close:
                guesses = " 或 ".join(f"“/{item}”" for item in close)
                return (
                    f"旧前缀 /mcai 已更换，不再兼容。你是不是想用 {guesses} ？\n"
                    "发送 “/aihelp” 或 “/mchelp” 可查看全部指令。"
                )
        return (
            "旧前缀 /mcai 已更换，不再兼容。请改用 /ai… 或 /mc… 指令，"
            "例如查状态用 “/mc” ，建任务用 “/ainew 任务名 问题描述” ，发送 “/aihelp” 或 “/mchelp” 查看全部指令。"
        )
    if lower_head in LEGACY_MCAI_MOVED:
        target = LEGACY_MCAI_MOVED[lower_head]
        return f"旧前缀 /mcai 已更换，不再兼容，“/{head}” 请改用 “/{target}” 。"
    if target := LEGACY_AI_COMMANDS.get(lower_head):
        if tail:
            return f"旧前缀 /mcai 已更换，不再兼容，请改用 “/{target} {tail}” 。"
        return f"旧前缀 /mcai 已更换，不再兼容，“/{head}” 请改用 “/{target}” 。"
    if lower_head.startswith("mcai"):
        sub = lower_head.removeprefix("mcai")
        matched_legacy = next(
            (
                cmd
                for cmd in sorted(
                    (*LEGACY_AI_COMMANDS.keys(), *LEGACY_MCAI_MOVED.keys()),
                    key=len,
                    reverse=True,
                )
                if lower_head.startswith(cmd)
            ),
            None,
        )
        if matched_legacy:
            target = (
                LEGACY_AI_COMMANDS.get(matched_legacy)
                or LEGACY_MCAI_MOVED[matched_legacy]
            )
            after = stripped[len(matched_legacy) :]
            if target == "aihelp":
                return "旧前缀 /mcai 已更换，不再兼容，查看帮助请直接发送 “/aihelp” 或 “/mchelp” 。"
            return (
                f"旧前缀 /mcai 已更换，不再兼容（且指令与参数间需加空格），请改用 “/{target} {after}” 。\n"
                "发送 “/aihelp” 或 “/mchelp” 可查看全部指令。"
            )
        if re.fullmatch(r"mcai[a-z0-9_-]*", lower_head):
            close = _close_suffix_commands(sub, allow_fuzzy=True) if sub else []
            if close:
                guesses = " 或 ".join(f"“/{item}”" for item in close)
                return (
                    f"旧前缀 /mcai 已更换，不再兼容。你是不是想用 {guesses} ？\n"
                    "发送 “/aihelp” 或 “/mchelp” 可查看全部可用指令。"
                )
            return (
                "旧前缀 /mcai 已更换，不再兼容，请改用 /ai… 或 /mc… 指令；"
                "发送 “/aihelp” 或 “/mchelp” 查看全部可用指令。"
            )
    if head in ALL_COMMANDS:
        if not has_slash:
            return None
        target = head if head in HELP_ALIASES else canonical_command(head)
        corrected = f"/{target} {tail}".strip() if tail else f"/{target}"
        return f"多输入了一个 / （或 @Bot 时无需再加 /），请发送 “{corrected}” 。"
    if lower_head == "ai":
        if not tail:
            return None
        sub, *more = tail.split(maxsplit=1)
        candidate = "ai" + sub.lower()
        if candidate in AI_COMMANDS:
            suggestion = f"/{candidate} {more[0]}".strip() if more else f"/{candidate}"
            return (
                f"MCOps 指令中间不加空格，你想使用的是不是 “{suggestion}” ？\n"
                "发送 “/aihelp” 或 “/mchelp” 可查看全部指令格式。"
            )
        return None
    if lower_head in ALL_COMMANDS:
        target = (
            lower_head if lower_head in HELP_ALIASES else canonical_command(lower_head)
        )
        corrected = f"/{target} {tail}".strip() if tail else f"/{target}"
        return f"指令区分大小写，请使用全小写： “{corrected}” 。"
    matched = next(
        (
            cmd
            for cmd in sorted(ALL_COMMANDS - {"mc"}, key=len, reverse=True)
            if lower_head.startswith(cmd)
        ),
        None,
    )
    if matched:
        target = matched if matched in HELP_ALIASES else canonical_command(matched)
        after = stripped[len(matched) :]
        if target in ("aihelp", "mchelp"):
            return f"直接发送 “/{target}” 即可查看全部命令帮助（后面无需附加字符）。"
        return (
            f"指令和参数之间需要加空格，例如 “/{target} {after}” 。\n"
            "发送 “/aihelp” 可查看完整用法。"
        )
    if lower_head.startswith("ai") and re.fullmatch(r"ai[a-z0-9_-]*", lower_head):
        sub = lower_head.removeprefix("ai")
        if len(sub) >= 3:
            close = _close_suffix_commands(sub, allow_fuzzy=False)
            if close:
                guesses = " 或 ".join(f"“/{item}”" for item in close)
                return (
                    f"没有 “/{head}” 这个指令。你是不是想用 {guesses} ？\n"
                    "发送 “/aihelp” 可查看全部可用指令。"
                )
    return None


class McaiCommandAttemptFilter(filter.CustomFilter):
    """Match woke group messages that appear to be mistyped mcai commands."""

    def filter(self, event: AstrMessageEvent, cfg) -> bool:
        if not event.is_at_or_wake_command:
            return False
        return command_typo_message(event.get_message_str()) is not None


def message_parts(text):
    offset = 0
    while offset < len(text):
        end = min(offset + GROUP_MESSAGE_PART_LIMIT, len(text))
        if end < len(text):
            boundary = text.rfind("\n", offset, end)
            if boundary > offset:
                end = boundary + 1
        yield text[offset:end]
        offset = end


def forwarded_text(text, bot_id):
    parts = text if isinstance(text, (list, tuple)) else (text,)
    return Nodes(
        [
            Node(uin=str(bot_id), name="MCOps", content=[Plain(subpart)])
            for item in parts
            for subpart in message_parts(item)
        ]
    )


def incident_clock(stamp, poll_now):
    if type(stamp) not in (int, float):
        return ""
    try:
        if not math.isfinite(stamp):
            return ""
        local = datetime.fromtimestamp(stamp)
    except (OverflowError, OSError, ValueError):
        return ""
    return local.strftime(
        "%H:%M:%S"
        if local.date() == datetime.fromtimestamp(poll_now).date()
        else "%m-%d %H:%M:%S"
    )


def incident_line(row, poll_now):
    clock = incident_clock(row.get("time"), poll_now)
    suffix = f"（{clock}）" if clock else ""
    if row.get("recovered"):
        return f"「{row['instance']}」：{row['summary']}{suffix}"
    status = ""
    if row.get("type") not in ("alert", "schedule"):
        status = (
            "，已保留现场。"
            if row["console_status"] == "complete"
            else "，已记录事件，控制台证据不完整。"
        )
    return f"「{row['instance']}」：{row['summary']}{status}{suffix}"


class MCAI(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config

    async def initialize(self):
        config = self.config
        context = self.context
        self.config_write_lock = asyncio.Lock()
        self.store = Store(
            Path(get_astrbot_data_path()) / "plugin_data" / "astrbot_plugin_mcops"
        )
        for name in A_LOGS:
            rotate(self.store.directory / name, time.time())
        install_rules(self.store)
        powershell = config.get("workspace_powershell_path", "")
        if powershell:
            powershell = str((self.store.directory / powershell).resolve())
        powershell = await asyncio.to_thread(powershell_path, powershell)
        self.workspace_memory = MemoryJob(8192)
        rules_path = self.store.directory / "AGENTS.md"
        review_rules_path = self.store.directory / "REVIEW_AGENTS.md"
        summary_rules_path = self.store.directory / "SUMMARY_AGENTS.md"
        cyber_rules_path = self.store.directory / "CYBER_AGENTS.md"
        self.tasks = Tasks(
            self.store,
            HostClient(
                config["host_url"].strip(),
                config.get("host_token", ""),
                config.get("host_fingerprint", ""),
            )
            if is_host_configured(config)
            else UnconfiguredHostClient(),
            AstrBotAgent(
                context,
                config.get("provider_id", ""),
                config.get("max_steps", 40),
                rules_path=rules_path,
                review_rules_path=review_rules_path,
                summary_rules_path=summary_rules_path,
                cyber_rules_path=cyber_rules_path,
                review_provider_id=config.get("review_provider_id", ""),
                review_reasoning_effort=config.get("review_reasoning_effort", ""),
                backup_provider_id=config.get("backup_provider_id", ""),
                backup_reasoning_effort=config.get("backup_reasoning_effort", ""),
                backup_review_provider_id=config.get("backup_review_provider_id", ""),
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
                forward_progress=config.get("forward_progress", False),
                enable_web_search=config.get("enable_web_search", True),
                web_search_tool_type=config.get("web_search_tool_type", "web_search"),
                web_search_mode=config.get("web_search_mode", "cached"),
                workspace_java_path=config.get("workspace_java_path", ""),
                enable_remote_compaction=config.get("enable_remote_compaction", False),
                remote_compaction_mode=config.get(
                    "remote_compaction_mode", "compaction_trigger"
                ),
                reasoning_effort=config.get("reasoning_effort", ""),
                fast_reasoning_effort=config.get("fast_reasoning_effort", ""),
                enable_alpha_search=config.get("enable_alpha_search", False),
            ),
            self.notify,
            task_token_limit=config.get("task_token_limit", 0),
            max_wakeup_minutes=config.get("task_max_wakeup_minutes", 1440),
            max_auto_wakeups=config.get("task_max_auto_wakeups", 6),
            model_failure_pause_minutes=config.get("model_failure_pause_minutes", 0),
            local_jobs=Jobs(self.store),
            downloads=Downloads(
                self.store,
                {
                    "curseforge_api_key": config.get("curseforge_api_key", ""),
                    "download_max_bytes": 2 * 1024**3,
                },
            ),
            workspace=Workspace(
                workspace_root(config, self.store.directory),
                powershell,
                self.workspace_memory.name,
                store_dir=self.store.directory,
            ),
        )
        self.trend_db = TrendDatabase(self.store.directory / "trends.sqlite3")
        self.monitor_config = MonitorConfigManager(
            config,
            self.config_write_lock,
            publish=lambda snapshot: self.monitor_service.set_config(snapshot),
        )
        self.monitor_service = MonitorService(
            self.trend_db,
            CompositeStatusProvider(
                McstatusProvider(), ManagedProbeProvider(self.monitor_request)
            ),
            config=self.monitor_config.snapshot,
            notification_sink=self.queue_player_notice,
        )
        self.trend_service = TrendService(self.trend_db)
        self.target_resolver = TargetResolver(self.monitor_instances)
        await self.trend_db.initialize()
        self.monitor_worker = asyncio.create_task(
            self.monitor_service.run_sampling_loop()
        )

        from .mcai.settings import Settings

        self.settings = Settings(
            self,
            rules_path,
            review_rules_path,
            summary_rules_path,
            cyber_rules_path=cyber_rules_path,
        )
        self.incident_worker = asyncio.create_task(self.deliver_incidents())
        self.ask_workers = {}
        self.ask_recent = {}
        self.command_recent = {}
        self.ack_workers = set()

        # Providers are loaded after plugins during a cold start, but already
        # exist when a running AstrBot installs or reloads this plugin.
        if context.get_all_providers():
            await self.tasks.start()

    @filter.on_astrbot_loaded()
    async def on_astrbot_loaded(self):
        await self.tasks.start()

    async def acknowledge_message(
        self,
        event,
        identity,
        *,
        emoji_id=ACK_EMOJI_ID,
        trace_kind="ask_ack_failed",
    ):
        platform = event.get_platform_name()
        try:
            async with asyncio.timeout(3):
                if platform == "aiocqhttp":
                    message_obj = getattr(event, "message_obj", None)
                    message_id = getattr(message_obj, "message_id", None)
                    if not message_id:
                        return
                    bot = getattr(event, "bot", None)
                    if bot is None:
                        adapter = self.context.get_platform_inst(
                            event.get_platform_id()
                        )
                        bot = adapter.get_client() if adapter else None
                    if bot is None:
                        return
                    api_message_id = (
                        int(message_id)
                        if isinstance(message_id, str) and message_id.isdigit()
                        else message_id
                    )
                    self_id = getattr(message_obj, "self_id", None)
                    routing = {"self_id": self_id} if self_id else {}
                    try:
                        await bot.call_action(
                            "set_msg_emoji_like",
                            message_id=api_message_id,
                            emoji_id=emoji_id,
                            set=True,
                            **routing,
                        )
                    except Exception:
                        group_id = event.get_group_id()
                        if not group_id:
                            raise
                        api_group_id = (
                            int(group_id)
                            if isinstance(group_id, str) and group_id.isdigit()
                            else group_id
                        )
                        await bot.call_action(
                            "set_group_reaction",
                            group_id=api_group_id,
                            message_id=api_message_id,
                            code=emoji_id,
                            is_add=True,
                            **routing,
                        )
                elif platform in ("telegram", "discord"):
                    await event.react("👌")
                elif platform == "lark":
                    await event.react("OK")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            task = identity() if callable(identity) else identity
            trace_event(
                self.store,
                trace_kind,
                task=task,
                platform=platform,
                emoji_id=emoji_id,
                error=f"{type(exc).__name__}: {exc}",
            )

    async def acknowledge_ask(self, event, identity):
        await self.acknowledge_message(
            event,
            identity,
            emoji_id=ACK_EMOJI_ID,
            trace_kind="ask_ack_failed",
        )

    def acknowledge_command(self, event, trace, *, task_id=None):
        identity = task_id if task_id is not None else (lambda: trace.get("task"))
        worker = asyncio.create_task(
            self.acknowledge_message(
                event,
                identity,
                emoji_id=ACK_EMOJI_ID,
                trace_kind="command_ack_failed",
            )
        )
        self.ack_workers.add(worker)
        worker.add_done_callback(self.ack_workers.discard)

    async def ask(self, event, identity, question, *, is_admin=False):
        sender = event.get_sender_id()
        current = self.tasks.client
        client = (
            HostClient(current.url, current.token, current.fingerprint)
            if getattr(current, "configured", True)
            else UnconfiguredHostClient()
        )
        ack_task = asyncio.create_task(self.acknowledge_ask(event, identity))
        cancelled = False
        try:
            group = event.get_group_id()
            access = self.monitor_service.group_sharing.resolve(
                raw_scope_id=event.unified_msg_origin,
                group_id=group,
                platform_id=event.get_platform_id(),
            )

            async def trend_reader(instance_name, **options):
                return await self.trend_service.player_summary(
                    access.data_scope_id, instance_name, **options
                )

            answer = await answer_question(
                self.tasks,
                client,
                event,
                identity,
                question,
                is_admin=is_admin,
                max_steps=self.config.get("ask_max_steps"),
                timeout_seconds=self.config.get("ask_timeout_seconds"),
                trend_reader=trend_reader,
            )
            text = space_commands("「只读问答」：" + answer)
            trace_event(self.store, "ask_answer", task=identity, reply=text)
            self.store.save(
                "outbox",
                identity,
                {
                    "id": identity,
                    "task": identity,
                    "origin": event.unified_msg_origin,
                    "text": text,
                    "mention": None,
                    "sent": False,
                },
            )
            self.tasks.wake_outbox()
        except asyncio.CancelledError:
            cancelled = True
            raise
        finally:
            if not ack_task.done() and not cancelled:
                await asyncio.wait({ack_task}, timeout=2)
            if not ack_task.done():
                ack_task.cancel()
            await asyncio.gather(ack_task, return_exceptions=True)
            await client.close()
            self.ask_workers.pop(sender, None)

    def queue_connection_alert(self, url, origins, now, state, error):
        recovered = error is None
        identity = uuid.uuid4().hex
        duration = max(0, int(now - state["since"]))
        summary = (
            f"与 B 的连接已恢复，中断约 {duration // 60} 分 {duration % 60} 秒。"
            if recovered
            else f"连不上 B：最近一次轮询错误类别为 {error}。"
        )
        text = summary
        if not recovered:
            text += f"\n可用 “/ainew 任务名 处理事件 {identity}” 发起排查"
        row = {
            "id": identity,
            "type": "alert",
            "reason": "connection",
            "recovered": recovered,
            "time": now,
            "since": state["since"],
            "duration_seconds": duration,
            "error_category": error or state["error_category"],
            "summary": summary,
            "origins": origins,
        }
        records = [
            ("connection_alert", identity, row),
            (
                "incident_connection",
                url,
                {}
                if recovered
                else {**state, "alerted": True, "error_category": error},
            ),
        ]
        for index, origin in enumerate(origins):
            key = f"incident-{identity}-{index}"
            records.append(
                (
                    "outbox",
                    key,
                    {
                        "id": key,
                        "task": None,
                        "origin": origin,
                        "mention": None,
                        "text": text,
                        "sent": False,
                    },
                )
            )
        self.store.save_many(*records)
        if origins:
            self.tasks.wake_outbox()

    async def poll_incidents(self, routes, *, now=None):
        client = self.tasks.client
        if not getattr(client, "configured", True):
            return
        dedicated = host_offline_route(
            self.config.get("host_offline_route", ""), self.config.get("group_ids", [])
        )
        if dedicated:
            origins = [dedicated]
        elif "*" in routes:
            origins = [routes["*"]]
        else:
            origins = sorted(set(routes.values()))
        existing_cursor = self.store.get("incident_cursor", client.url)
        cursor = existing_cursor or {"seq": 0}
        state = self.store.get("incident_connection", client.url) or {}
        revision = self.tasks.activity_revision
        poll_now = time.time() if now is None else now
        params = {
            "active": json.dumps(self.tasks.active_instances(), ensure_ascii=False),
            "stream": "1",
        }
        if routes:
            params.update(after=cursor["seq"], stream_id=cursor.get("stream_id", ""))
            if "event_id" in cursor:
                params["event_id"] = cursor["event_id"]
        else:
            params["active_only"] = "1"
        try:
            async with asyncio.timeout(15):
                feed = await client.request(
                    "GET", "/incidents", once=True, params=params
                )
        except (
            aiohttp.ClientError,
            RuntimeError,
            OSError,
            ValueError,
            TimeoutError,
        ) as exc:
            if not origins:
                return
            if not state:
                state = {"since": poll_now, "alerted": False}
                self.store.save("incident_connection", client.url, state)
                self.store.log("incident_delivery_pending", error=str(exc))
            if (
                not state["alerted"]
                and poll_now - state["since"]
                >= self.config.get("host_offline_alert_minutes", 3) * 60
            ):
                self.queue_connection_alert(
                    client.url, origins, poll_now, state, type(exc).__name__
                )
            return
        if self.tasks.activity_revision != revision:
            await self.tasks.sync_activity(force=True)
        if not routes and (
            not isinstance(feed, dict) or not {"stream_id", "high_water"} <= feed.keys()
        ):
            return
        if state:
            if state["alerted"] and origins:
                self.queue_connection_alert(client.url, origins, poll_now, state, None)
            else:
                self.store.save("incident_connection", client.url, {})
        if dedicated and not routes:
            return
        if not isinstance(feed, dict):
            raise ValueError("B 未返回留证流标识，请配套更新 A、B")
        items = feed["items"] if routes else []
        last = items[-1] if items else None
        initialize = existing_cursor is None and not state
        if not routes or existing_cursor is None or feed["reset"]:
            high_water = feed["high_water"]
            cursor = {"stream_id": feed["stream_id"], "seq": high_water}
            event_id = feed.get("high_water_id")
            if not event_id and last and last["seq"] == high_water:
                event_id = last["id"]
            if event_id:
                cursor["event_id"] = event_id
        elif last:
            cursor = {
                "stream_id": feed["stream_id"],
                "seq": last["seq"],
                "event_id": last["id"],
            }
        if not routes or initialize:
            if cursor != existing_cursor:
                self.store.save("incident_cursor", client.url, cursor)
            if routes:
                self.store.log(
                    "incident_cursor_initialized",
                    high_water=cursor["seq"],
                    skipped=len(items),
                )
            return

        groups, disk_updates, records = {}, {}, []
        stale = []
        for row in items:
            origin = routes.get(row["instance"], routes.get("*"))
            if not origin or not row.get("notify", True):
                continue
            stamp = row.get("time")
            expired = False
            if type(stamp) in (int, float):
                expired = stamp < poll_now - MAX_INCIDENT_NOTIFY_AGE
                if expired:
                    stale.append(row["seq"])
                if existing_cursor is None and stamp < state["since"]:
                    continue
            identity = row["id"]
            if self.store.get("outbox", "incident-" + identity) or self.store.get(
                "incident_notified", identity
            ):
                continue
            if row.get("type") == "schedule" and row.get("status") == "notice":
                records.append(("incident_notified", identity, {"time": poll_now}))
                expires_at = row.get("expires_at")
                if expires_at is None or poll_now < expires_at:
                    key = "incident-" + identity
                    records.append(
                        (
                            "outbox",
                            key,
                            {
                                "id": key,
                                "task": None,
                                "origin": origin,
                                "mention": None,
                                "text": row["summary"],
                                "expires_at": expires_at,
                                "sent": False,
                            },
                        )
                    )
                continue
            if row.get("reason") == "disk_low" and "affected_volumes" in row:
                disk_key = json.dumps([client.url, origin])
                if disk_key not in disk_updates:
                    saved = self.store.get("disk_alert_group", disk_key)
                    if not saved or saved["stream_id"] != feed["stream_id"]:
                        saved = {
                            "stream_id": feed["stream_id"],
                            "instances": {},
                            "alerted": [],
                        }
                    disk_updates[disk_key] = saved
                disk = disk_updates[disk_key]
                low, alerted = disk["instances"], set(disk["alerted"])
                if row.get("recovered"):
                    low.pop(row["instance"], None)
                    remaining = {
                        volume for volumes in low.values() for volume in volumes
                    }
                    notify = bool(alerted - remaining)
                    disk["alerted"] = sorted(alerted & remaining)
                else:
                    low[row["instance"]] = row["affected_volumes"]
                    notify = bool(set(row["affected_volumes"]) - alerted)
                    if not expired:
                        disk["alerted"] = sorted(alerted.union(row["affected_volumes"]))
                if not notify:
                    continue
            if expired:
                continue
            groups.setdefault(origin, []).append(row)

        records.extend(
            ("disk_alert_group", key, state) for key, state in disk_updates.items()
        )
        for origin, batch in groups.items():
            if len(batch) == 1:
                row = batch[0]
                key = "incident-" + row["id"]
                body = incident_line(row, poll_now)
                if not row.get("recovered"):
                    body += f"\n可用 “/ainew 任务名 处理事件 {row['id']}” 发起排查"
            else:
                digest = hashlib.sha256(",".join(row["id"] for row in batch).encode())
                key = "incident-batch-" + digest.hexdigest()[:16]
                lines = [f"收到 {len(batch)} 条服务端事件通知："]
                for row in batch[:MAX_INCIDENT_BATCH_LINES]:
                    line = incident_line(row, poll_now)
                    if not row.get("recovered"):
                        line += f"（事件 {row['id']}）"
                    lines.append("- " + line)
                if len(batch) > MAX_INCIDENT_BATCH_LINES:
                    lines.append(
                        f"… 另有 {len(batch) - MAX_INCIDENT_BATCH_LINES} 条事件，请前往 MCOps 设置页「故障与告警」查看完整记录。"
                    )
                if any(not row.get("recovered") for row in batch):
                    lines.append(
                        "\n如需排查，可用 “/ainew 任务名 处理事件 <事件编号>” 发起任务。"
                    )
                body = "\n".join(lines)
            records.append(
                (
                    "outbox",
                    key,
                    {
                        "id": key,
                        "task": None,
                        "origin": origin,
                        "mention": None,
                        "text": body,
                        "sent": False,
                    },
                )
            )
            records.extend(
                ("incident_notified", row["id"], {"time": poll_now}) for row in batch
            )
        if records or cursor != existing_cursor:
            self.store.save_many(*records, ("incident_cursor", client.url, cursor))
        if any(kind == "outbox" for kind, _, _ in records):
            self.tasks.wake_outbox()
        if stale:
            self.store.log(
                "incident_stale_skipped", count=len(stale), max_seq=max(stale)
            )

    async def deliver_incidents(self):
        while True:
            try:
                routes = incident_routes(
                    self.config.get("incident_routes", []),
                    self.config.get("group_ids", []),
                )
                await self.poll_incidents(routes)
            except (
                RuntimeError,
                OSError,
                ValueError,
                TimeoutError,
                sqlite3.Error,
            ) as exc:
                self.store.log("incident_delivery_pending", error=str(exc))
            await asyncio.sleep(5)

    async def manage_schedules(self, tail, is_admin, sender):
        parts = tail.split()
        client = self.tasks.client
        try:
            if parts == ["list"]:
                result = await client.request(
                    "GET", "/schedules", once=True, timeout=5, params={"health": "1"}
                )
                states = {"active": "启用", "paused": "暂停"}
                lines = []
                for row in result["items"]:
                    kind = {"backup": "备份", "restart": "重启", "command": "命令"}[
                        row["spec"]["kind"]
                    ]
                    last = row.get("last_result", {}).get("message", "尚未执行")
                    lines.append(
                        f"{row['id']} · {row['instance']} · {kind} · {schedule_time(row['spec'])}"
                        f"\n状态：{states[row['state']]}；下次：{row['next_local'] or '—'}；上次：{last}"
                    )
                health = result["health"]
                if health["status"] != "ready":
                    lines.insert(0, "B 调度降级：" + health["error"])
                return "\n".join(lines) or "当前没有定时计划。"
            if not parts or parts[0] not in ("pause", "resume", "delete"):
                raise ValueError(
                    "用法：“/mctime list” 查看定时计划，或管理员使用 “/mctime pause|resume|delete 编号” （编号可从 list 获取）。"
                )
            if len(parts) != 2 or not re.fullmatch(r"[0-9a-f]{32}", parts[1]):
                raise ValueError(
                    f"请提供正确的 32 位定时计划编号（可先用 “/mctime list” 查看）。\n用法：“/mctime {parts[0]} 编号”"
                )
            if not is_admin:
                raise ValueError("只有管理员可暂停、恢复或删除定时计划。")
            action, key = parts
            await client.request(
                "POST",
                f"/schedules/{key}",
                once=True,
                timeout=5,
                json={"action": action, "sender": sender},
            )
            return f"计划 {key} 已{'暂停' if action == 'pause' else '恢复' if action == 'resume' else '删除'}。"
        except (aiohttp.ClientError, OSError, TimeoutError, RemoteError) as exc:
            raise ValueError(
                f"无法读取或管理 B 的定时计划：{str(exc) or type(exc).__name__}"
            ) from exc

    async def notify(self, item):
        origin, text, mention = item["origin"], item["text"], item["mention"]
        parts = item.get("parts") or [text]
        mentions = [At(qq=mention)] if mention else []
        sent = item.get("parts_sent", 0)
        chains = [mentions + [Plain(text)]]
        forwarded = item.get("forwarded")
        threshold = self.config.get(
            "group_forward_threshold", DEFAULT_GROUP_FORWARD_THRESHOLD
        )
        if (
            sent
            or len(parts) > 1
            or len(text) > min(threshold, GROUP_MESSAGE_PART_LIMIT)
        ):
            platform = self.context.get_platform_inst(origin.split(":", 1)[0])
            if (
                platform
                and platform.meta().name == "aiocqhttp"
                and (
                    sent
                    and item.get("forwarded", True)
                    or not sent
                    and (len(parts) > 1 or len(text) > threshold)
                )
            ):
                if sent:
                    chains = [mentions]
                else:
                    login = await platform.get_client().get_login_info()
                    forwarded = True
                    chains = [
                        [
                            forwarded_text(
                                parts if len(parts) > 1 else text,
                                login["user_id"],
                            )
                        ]
                    ]
                    if mentions:
                        chains.append(mentions)
            elif len(parts) > 1 or len(text) > GROUP_MESSAGE_PART_LIMIT:
                if not sent:
                    forwarded = False
                chains = [
                    [Plain(subpart)]
                    for part in parts
                    for subpart in message_parts(part)
                ]
                chains[0][:0] = mentions
                chains = chains[sent:]
        for index, chain in enumerate(chains, 1):
            result = await self.context.send_message(origin, MessageChain(chain))
            if result is False:
                raise RuntimeError("平台暂时无法发送消息")
            if index < len(chains):
                # 后续分段或 @ 失败时，重试从它开始并使用独立的发送次数。
                item.update(
                    parts_sent=sent + index,
                    attempts=1,
                    **({"forwarded": forwarded} if forwarded is not None else {}),
                )
                self.store.save("outbox", item["id"], item)

    async def collect_attachments(
        self, workspace, task, event, attachments, *, folders=None
    ):
        agent = self.tasks.agent
        cyber_failover = getattr(agent, "cyber_failover", None)
        cyber_action = getattr(
            agent,
            "cyber_fallback_action",
            self.config.get("cyber_fallback_action", "pause"),
        )
        cyber_prefix = (
            agent.cyber_prompt_prefix(store=self.store, task=task)
            if callable(getattr(agent, "cyber_prompt_prefix", None))
            else ""
        )
        job = self.tasks.jobs.get(task)
        initial_cyber = bool(
            job is not None and job.get("cyber_fallback") and cyber_action == "fallback"
        )
        image_notices = []

        async def recognize(path):
            return await recognize_image(
                self.context,
                self.store,
                task,
                event.unified_msg_origin,
                self.config.get("provider_id", ""),
                path,
                failover=getattr(agent, "main_failover", None),
                cyber_failover=cyber_failover,
                cyber_fallback_action=cyber_action,
                cyber_prompt_prefix=cyber_prefix,
                initial_cyber=initial_cyber,
                on_notice=image_notices.append,
            )

        return await receive_attachments(
            workspace,
            task,
            attachments,
            recognize,
            folders=folders,
            external_notices=image_notices,
        )

    async def monitor_request(self, method, path, **kwargs):
        return await self.tasks.client.request(method, path, **kwargs)

    async def monitor_instances(self):
        return await self.monitor_request("GET", "/instances", once=True)

    async def queue_player_notice(self, target_umo, text):
        now = time.time()
        key = f"mc-player-{uuid.uuid4().hex}"
        self.store.save(
            "outbox",
            key,
            {
                "id": key,
                "task": None,
                "origin": target_umo,
                "mention": None,
                "text": text,
                "sent": False,
                "category": "player_notice",
                "created_at": now,
                "expires_at": now + 900,
            },
        )
        self.tasks.wake_outbox()

    async def change_monitor_server(self, scope, action, fields):
        db = self.trend_db
        identifier = fields.get("identifier", "")
        if action in ("bind_managed", "upgrade_to_managed"):
            instance = normalize_instance_id(fields["instance_id"])
            async with asyncio.timeout(5):
                instances = await self.monitor_instances()
            if not any(row["instance"] == instance for row in instances):
                raise ValueError("B 端实例不存在，请核对实例 ID")
            if action == "bind_managed":
                row = await db.bind_managed_server(
                    scope,
                    fields.get("name") or instance,
                    instance,
                    host=fields.get("host", ""),
                )
            else:
                row = await db.upgrade_external_to_managed(scope, identifier, instance)
        elif action == "add_external":
            row = await db.add_server(scope, fields["name"], fields["host"])
        elif action == "unbind_managed":
            row = await db.unbind_managed_server(
                scope, identifier, fallback_host=fields.get("host")
            )
        elif action == "update":
            row = await db.update_server(
                scope, identifier, fields.get("name"), fields.get("host")
            )
        elif action == "delete":
            row = await db.delete_server(scope, identifier)
        elif action == "purge":
            try:
                row = await db.purge_server(scope, identifier)
            except AmbiguousPurgeTargetError as exc:
                raise ValueError(
                    format_ambiguous_purge_message(identifier, exc.matches)
                ) from exc
        else:
            raise ValueError("不支持的服务器操作")
        if row is None:
            raise ValueError("未找到服务器，请核对名称或 ID")
        if action != "update" or "host" in fields:
            self.monitor_service.invalidate_baseline(scope, row["id"])
        return row

    async def resolve_monitor_target(
        self, scope, identifier, is_admin, *, allow_direct=False
    ):
        target = await self.target_resolver.resolve(
            scope,
            identifier,
            await self.trend_db.get_all_servers(scope),
            is_admin=is_admin,
            allow_direct=allow_direct,
        )
        if target is None:
            raise ValueError("未找到服务器，请用 “/mc” 查看本群服务器")
        return target

    async def cleanup_monitor_servers(self, scope):
        rows = await self.trend_db.cleanup_stale_servers(scope)
        for row in rows:
            self.monitor_service.invalidate_baseline(scope, row["id"])
        return rows

    async def monitor_text(self, command, tail, access, is_admin, trace_id):
        scope = access.data_scope_id
        if command == "mcinfo" and not tail:
            raise ValueError("用法：“/mcinfo 目标” 查看服务器详细运行状态")
        if command in {"mc", "mcinfo"} and tail:
            detailed = command == "mcinfo"
            target = await self.resolve_monitor_target(
                scope, tail, is_admin, allow_direct=True
            )
            if target.source_kind == "external":
                snapshot = await self.monitor_service.query_snapshot(
                    target, include_players=True
                )
                text = format_status(target, snapshot, include_players=True)
                if detailed:
                    if snapshot is not None and snapshot.latency_ms is not None:
                        text += f"\n探测延迟：{snapshot.latency_ms:.0f} ms"
                    text += "\n外置服无 Probe 性能数据。"
                return text
            return await server_status(
                self.tasks.client,
                self.store,
                "server-" + trace_id,
                target.managed_instance,
                label=format_target(target),
                public_host=target.host,
                detailed=detailed,
            )
        if command == "mc":
            removed = await self.cleanup_monitor_servers(scope)
            servers = await self.trend_db.get_all_servers(scope)
            if not servers:
                text = "本群暂无在用服务器。"
                return (
                    f"{format_cleanup_message(removed)}\n\n{text}" if removed else text
                )
            targets = [ServerTarget.from_record(scope, row) for row in servers.values()]
            shown = targets[:MAX_STATUS_SERVERS]
            omitted = max(0, len(targets) - len(shown))
            snapshots = await self.monitor_service.query_snapshots(shown)
            lines = [
                format_status(target, snapshot, offline_reason=reason)
                for target, snapshot, reason in snapshots
            ]
            if omitted:
                lines.append(f"另有 {omitted} 台服务器未显示，请使用 /mc <ID> 单独查询")
            text = "\n".join(lines)
            return f"{format_cleanup_message(removed)}\n\n{text}" if removed else text
        if command == "mclist":
            if tail:
                raise ValueError("用法：“/mclist” 列出本群在用服务器")
            servers = await self.trend_db.get_all_servers(scope)
            listing = "\n".join(
                format_target(ServerTarget.from_record(scope, row))
                for row in servers.values()
            )
            return listing or "本群暂无在用服务器。"
        if command == "mcids":
            if tail:
                raise ValueError("用法：“/mcids” 列出全部在用和已删除的服务器")
            return format_all_server_ids(
                await self.trend_db.get_all_servers(scope, include_deleted=True)
            )
        if command == "mcget":
            if not tail:
                raise ValueError("用法：“/mcget 目标” 查询服务器地址")
            return format_server_address(
                await self.resolve_monitor_target(scope, tail, is_admin)
            )

        if command == "mccleanup" and not tail:
            removed = await self.cleanup_monitor_servers(scope)
            return (
                format_cleanup_message(removed)
                if removed
                else "没有需要清理的陈旧外置服务器。"
            )
        action, fields = None, {}
        parts = tail.split()
        if command == "mcadd" and len(parts) >= 2:
            action, fields = (
                "add_external",
                {"name": " ".join(parts[:-1]), "host": parts[-1]},
            )
        elif command == "mcbind" and 1 <= len(parts) <= 3:
            if parts[0] == "upgrade" and len(parts) == 3:
                action, fields = (
                    "upgrade_to_managed",
                    {"identifier": parts[1], "instance_id": parts[2]},
                )
            elif parts[0] != "upgrade":
                action, fields = (
                    "bind_managed",
                    dict(zip(("instance_id", "name", "host"), parts)),
                )
        elif command == "mcunbind" and 1 <= len(parts) <= 2:
            action, fields = "unbind_managed", dict(zip(("identifier", "host"), parts))
        elif command == "mcupdate" and len(parts) >= 2:
            action = "update"
            value = " ".join(parts[1:])
            try:
                address = parse_server_address(value)
            except ServerAddressError:
                if any(char in value for char in ".:/[]"):
                    raise
                field = "name"
            else:
                field = (
                    "host"
                    if address.ip or any(char in value for char in ".:")
                    else "name"
                )
            fields = {"identifier": parts[0], field: value}
        elif command in ("mcdel", "mcpurge") and tail:
            action = "delete" if command == "mcdel" else "purge"
            fields = {"identifier": tail}
        if action is None:
            usage = {
                "mcadd": "名称 地址",
                "mcbind": "B实例ID [显示名] [公开地址] | upgrade 目标 B实例ID",
                "mcunbind": "目标 [外置地址]",
                "mcupdate": "目标 新名称|新地址",
                "mcdel": "目标",
                "mcpurge": "目标",
                "mccleanup": "",
            }
            raise ValueError(f"用法：“/{command} {usage[command]}”")
        row = await self.change_monitor_server(scope, action, fields)
        target = ServerTarget.from_record(scope, row)
        verb = {
            "add_external": "已添加",
            "bind_managed": "已绑定",
            "upgrade_to_managed": "已升级",
            "unbind_managed": "已解绑",
            "update": "已更新",
            "delete": "已归档",
            "purge": "已彻底删除",
        }[action]
        label = (
            format_binding(target)
            if target.source_kind == "managed"
            else format_server_address(target)
        )
        return f"{verb} {label}"

    async def monitor_charts(self, scope, tail):
        parts = tail.split()
        if len(parts) > 2:
            raise ValueError("用法：“/mcdata [目标] [时间]”，例如 “/mcdata 1 12h”")
        servers = await self.trend_db.get_all_servers(scope, include_deleted=True)
        query = parse_mcdata_arguments(*(parts + [None] * (2 - len(parts))), servers)
        active = {
            key: row for key, row in servers.items() if row["deleted_time"] is None
        }
        if query.identifier is not None:
            key = query.identifier
            row = match_server(servers, key, include_deleted_id=True)
            if row is None:
                raise ValueError("未找到服务器，归档服务器请使用 “/mcids” 中的数字 ID")
            selected = [row]
        else:
            selected = list(active.values())
        batch = await self.trend_service.render_servers(
            scope,
            selected,
            duration_seconds=query.duration.seconds,
            duration_label=query.duration.label,
            now=int(time.time()),
        )
        warnings = []
        if batch.limit_reached:
            warnings.append("一次最多显示 10 张趋势图，其他服务器可按 ID 查询。")
        if batch.failed_server_ids:
            warnings.append(
                f"这些服务器绘图失败：{'、'.join(map(str, batch.failed_server_ids))}"
            )
        if not batch.charts and not warnings:
            warnings.append("该时间范围内没有在线趋势数据。")
        return batch.charts, "\n".join(warnings)

    def _group_allowed(self, event: AstrMessageEvent, group: str, trace: dict) -> bool:
        allowed = allowed_group_ids(self.config.get("group_ids"))
        if allowed and group not in allowed:
            trace_event(
                self.store,
                "command_result",
                **trace,
                status="rejected",
                reason="群不在允许范围",
            )
            event.stop_event()
            return False
        return True

    def _command_window_stamp(self):
        window = self.config.get(
            "command_debounce_seconds", DEFAULT_COMMAND_DEBOUNCE_SECONDS
        )
        if window <= 0:
            self.command_recent.clear()
            return None
        now = time.monotonic()
        self.command_recent = {
            key: stamp
            for key, stamp in self.command_recent.items()
            if now - stamp < window
        }
        return now

    def _stop_debounced(self, event, trace):
        event.stop_event()
        trace_event(self.store, "command_result", **trace, status="debounced")

    @filter.command(
        "aihelp",
        alias=(ALL_COMMANDS - {"aihelp"}),
        priority=100,
    )
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE, priority=100)
    async def commands(self, event: AstrMessageEvent):
        raw_text = event.get_message_str()
        text = raw_text.strip()
        if not text:
            return
        raw_command, *arguments = text.split(maxsplit=1)
        tail = arguments[0] if arguments else ""
        raw_command = raw_command.removeprefix("/")
        if raw_command not in ALL_COMMANDS:
            return
        command = canonical_command(raw_command)
        group = event.get_group_id()
        sender = event.get_sender_id()
        admin_ids = {str(item) for item in self.config.get("admin_ids", [])}
        is_admin = event.is_admin() or sender in admin_ids
        trace = {
            "event_id": uuid.uuid4().hex,
            "task": None,
            "command": raw_command,
            "text": text,
            "group": group,
            "sender": sender,
            "is_admin": is_admin,
            "quoted": [
                part.message_str
                for part in event.get_messages()
                if isinstance(part, Reply)
            ],
        }
        if command == "aiask":
            trace["task"] = "ask-" + trace["event_id"]
        trace_event(self.store, "plugin_command", **trace)
        if not self._group_allowed(event, group, trace):
            return
        reserved_key = None
        stamp = self._command_window_stamp() if not is_admin else None
        if stamp is not None:
            scope = (event.get_platform_id(), group)
            fp = command_fingerprint(
                text.removeprefix("/"),
                event.get_messages() if command in ("ainew", "airun", "aisay") else (),
            )
            shared_key = (scope, "shared", fp)
            denied_key = (scope, "denied", fp)
            sender_key = (scope, "sender", sender, fp)
            if any(
                key in self.command_recent
                for key in (shared_key, denied_key, sender_key)
            ):
                self._stop_debounced(event, trace)
                return
            if command == "aiask" and self.config.get("allow_member_ask", False):
                reserved_key = sender_key
            else:
                reserved_key = denied_key
            self.command_recent[reserved_key] = stamp
        status = "handled"
        send = event.send
        onebot = event.get_platform_name() == "aiocqhttp"
        direct = command in MC_COMMANDS

        async def traced_send(message):
            nonlocal status
            reply_text = message.get_plain_text()
            merged = next(
                (part for part in message.chain if isinstance(part, Nodes)), None
            )
            if merged is not None:
                reply_text = "".join(
                    part.text
                    for node in merged.nodes
                    for part in node.content
                    if isinstance(part, Plain)
                )
                # AstrBot 开启分段回复时会把 @ 移到链首，发出前恢复合集在前。
                message = message.derive(
                    sorted(message.chain, key=lambda part: isinstance(part, At))
                )
            try:
                result = await send(message)
            except Exception as exc:
                if direct:
                    status = "failed"
                trace_event(
                    self.store,
                    "command_reply_failed",
                    **{
                        **trace,
                        "reply": reply_text,
                        "error": f"{type(exc).__name__}: {exc}",
                    },
                )
                raise
            trace_event(
                self.store,
                "command_reply_sent",
                **trace,
                reply=reply_text,
            )
            return result

        event.send = traced_send

        def reply(text="", *, parts=None):
            formatted = [space_commands(part) for part in (parts or (text,))]
            combined = "\n\n".join(formatted) if parts else formatted[0]
            trace_event(
                self.store, "command_reply", **trace, reply=combined, status="prepared"
            )
            if onebot and (
                len(formatted) > 1
                or len(combined)
                > self.config.get(
                    "group_forward_threshold", DEFAULT_GROUP_FORWARD_THRESHOLD
                )
            ):
                settings = self.context.get_config(event.unified_msg_origin)[
                    "platform_settings"
                ]
                nodes = [settings["reply_prefix"] + formatted[0], *formatted[1:]]
                chain = [
                    forwarded_text(
                        nodes if len(nodes) > 1 else nodes[0],
                        event.get_self_id(),
                    )
                ]
                if direct:
                    return MessageChain(chain)
                if settings["reply_with_mention"]:
                    chain.append(At(qq=sender))
                return event.chain_result(chain)
            if direct:
                prefix = self.context.get_config(event.unified_msg_origin)[
                    "platform_settings"
                ]["reply_prefix"]
                return MessageChain([Plain(prefix + combined)])
            return event.plain_result(combined)

        async def send_direct(text):
            for part in (text,) if onebot else message_parts(text):
                await event.send(reply(part))

        async def send_charts(chain):
            trace_event(
                self.store, "command_reply", **trace, reply="", status="prepared"
            )
            await event.send(MessageChain(chain))

        try:
            # Start the outbox even on installs without providers, after admitting the command.
            await self.tasks.start()
            if command not in MEMBER_COMMANDS:
                if not is_admin:
                    status = "rejected"
                    response = reply(
                        "该指令仅管理员可用。普通成员可使用 “/aisay 任务名 内容” 补充线索，或 “/aihelp” / “/mchelp” 查看可用指令。"
                    )
                    if direct:
                        await event.send(response)
                    else:
                        yield response
                    return
            if command == "aihelp":
                yield reply(HELP_TEXT)
                return
            if direct:
                access = self.monitor_service.group_sharing.resolve(
                    raw_scope_id=event.unified_msg_origin,
                    group_id=group,
                    platform_id=event.get_platform_id(),
                )
            if command == "mctime":
                text = await self.manage_schedules(tail, is_admin, sender)
                await send_direct(text)
                return
            if command == "mcdata":
                charts, warning = await self.monitor_charts(access.data_scope_id, tail)
                groups = [[Image.fromBase64(chart.image_base64)] for chart in charts]
                if onebot and len(groups) > 1:
                    await send_charts(
                        [
                            Nodes(
                                nodes=[
                                    Node(
                                        uin=event.get_self_id(),
                                        name="在线趋势",
                                        content=parts,
                                    )
                                    for parts in groups
                                ]
                            )
                        ]
                    )
                else:
                    for parts in groups:
                        await send_charts(parts)
                if warning:
                    await event.send(reply(warning))
                return
            if command in MC_COMMANDS - {"mcswitch", "mccmd"}:
                text = await self.monitor_text(
                    command, tail, access, is_admin, trace["event_id"]
                )
                await send_direct(text)
                return
            if command == "mccmd":
                identifier, console_command = parse_mccmd(raw_text)
                target = await self.resolve_monitor_target(
                    access.data_scope_id, identifier, is_admin, allow_direct=True
                )
                if target.source_kind == "external":
                    raise ValueError("外置服务器不支持控制台命令")
                name = target.managed_instance
                result = await self.tasks.run_console_command(
                    name, console_command, f"qq:{sender}"
                )
                text = f"已发送到 {name}：{result['sent']}\n"
                via_probe = result.get("via") == "probe"
                if via_probe and result.get("probe_messages_captured"):
                    text += "以下为命令返回：\n" + "\n".join(result["lines"])
                    if result["truncated_lines"] or result.get("probe_truncated"):
                        text += "\n…… 还有更多命令返回已省略。"
                elif result["lines"]:
                    text += (
                        f"以下为发送后 {result['elapsed']:.1f} 秒内控制台新增输出（可能混入同期服内日志）：\n"
                        + "\n".join(result["lines"])
                    )
                    if truncated := result["truncated_lines"]:
                        text += f"\n… 还有 {truncated} 行未显示，可在设置页或任务中查看完整控制台。"
                    elif result.get("output_truncated"):
                        text += "\n… 输出较长，已仅截取部分内容，可在设置页或任务中查看完整控制台。"
                elif via_probe:
                    text += "命令已通过 Probe 执行，等待期间控制台无新增输出。"
                else:
                    text += f"等待 {result['elapsed']:.1f} 秒内控制台无新增输出（部分命令静默生效或执行较慢）。"
                if result["gap"]:
                    text += "\n控制台输出过快，部分早期行已淘汰。"
                await send_direct(text)
                return
            if command == "mcswitch":
                parts = tail.split()
                if (
                    len(parts) not in (2, 3)
                    or parts[1] not in SERVER_ACTIONS
                    or (
                        len(parts) == 3
                        and (parts[1] not in FORCE_ACTIONS or parts[2] != "confirm")
                    )
                ):
                    raise ValueError(
                        "用法：“/mcswitch 实例ID start|stop|restart|forcestop|forcerestart [confirm]” 。"
                        "请用 “/mc” 查询实例 ID。"
                    )
                identifier, action = parts[:2]
                selected = await self.resolve_monitor_target(
                    access.data_scope_id, identifier, is_admin, allow_direct=True
                )
                if selected.source_kind == "external":
                    raise ValueError("外置服务器不支持启停操作")
                name = selected.managed_instance
                try:
                    result, control = await self.tasks.control_instance(
                        name,
                        action,
                        f"qq:{sender}",
                        origin=event.unified_msg_origin,
                        mention=None,
                        confirm=len(parts) == 3,
                    )
                except (aiohttp.ClientError, TimeoutError, RemoteError) as exc:
                    raise ValueError(
                        f"无法读取 B 的启停状态：{str(exc) or type(exc).__name__}"
                    ) from exc
                if control is None:
                    if result.get("already_stopped"):
                        await event.send(reply(result["message"]))
                        return
                    target = (
                        "Java" if result["target"] == "java" else "start.bat 启动链"
                    )
                    previous = result.get("previous")
                    label = format_target(selected)
                    if selected.server_id is not None:
                        label += f"（B 实例 {name}）"
                    description = (
                        f"{label} 有正在执行的停止/重启操作（{previous}），确认后将先取消停服等待，再{SERVER_ACTIONS[action]}"
                        if previous
                        else f"{label} 将{SERVER_ACTIONS[action]}"
                    )
                    await event.send(
                        reply(
                            f"{description}：{target} PID {result['pid']}。"
                            "强制结束可能丢失未保存的数据。"
                            f"确认后请在 120 秒内发送 “/mcswitch b:{name} {action} confirm” 。"
                        )
                    )
                    return
                try:
                    await event.send(
                        reply(
                            f"{name} {SERVER_ACTIONS[action]}已提交（操作编号 {control['id']}），正在执行…"
                        )
                    )
                finally:
                    self.tasks.observe_control_later(control)
                return
            if command == "aiask":
                if not is_admin and not self.config.get("allow_member_ask", False):
                    raise ValueError("该指令仅管理员可用。")
                if not tail.strip():
                    raise ValueError(
                        "用法：“/aiask 问题”，例： “/aiask cti服现在 TPS 为什么下降了？” 。"
                    )
                if sender in self.ask_workers:
                    raise ValueError("你已有一条只读问答正在处理，请等结果返回。")
                if not is_admin:
                    now = time.monotonic()
                    cooldown = self.config.get("member_ask_cooldown_seconds", 300)
                    self.ask_recent = {
                        key: stamp
                        for key, stamp in self.ask_recent.items()
                        if now - stamp < cooldown
                    }
                    if sender in self.ask_recent:
                        remaining = int(cooldown - (now - self.ask_recent[sender])) + 1
                        raise ValueError(f"只读问答冷却中，请 {remaining} 秒后再试。")
                    self.ask_recent[sender] = now
                identity = trace["task"]
                self.store.save(
                    "ask",
                    identity,
                    {
                        "id": identity,
                        "name": tail.splitlines()[0][:60],
                        "group": group,
                        "created": time.time(),
                    },
                )
                self.ask_workers[sender] = asyncio.create_task(
                    self.ask(event, identity, tail.strip(), is_admin=is_admin)
                )
                return
            if command == "ailist":
                try:
                    page = int(tail.strip() or "1")
                    if page < 1:
                        raise ValueError
                except ValueError as exc:
                    raise ValueError("用法：“/ailist [页码]”，页码为正整数") from exc
                yield reply(self.tasks.list_tasks(group, page))
                return
            name, *arguments = tail.split(maxsplit=1) or [""]
            content = arguments[0] if arguments else ""
            fast = command == "airun"
            attachments = (
                list(message_attachments(event, self.context, admin_ids, is_admin))
                if fast or command in ("ainew", "aisay") and name
                else []
            )
            if fast or command == "ainew":
                if fast:
                    name, content = None, tail.strip()
                elif not name:
                    raise ValueError(
                        "用法：“/ainew 任务名 问题描述”，例： “/ainew 主城卡顿 cti服昨天更新后掉TPS” ；也可先回复/引用玩家消息后发 “/ainew 任务名 [补充说明]” 。"
                    )
                quoted = [
                    part for part in event.get_messages() if isinstance(part, Reply)
                ]
                quoted_text = (quoted[0].message_str or "") if quoted else ""
                quoted_origin = None
                if quoted and quoted_text:
                    quoted_sender = str(quoted[0].sender_id or "")
                    astrbot_admins = ()
                    if quoted_sender and quoted_sender not in admin_ids:
                        try:
                            astrbot_admins = self.context.get_config(
                                event.unified_msg_origin
                            ).get("admins_id", ())
                        except AttributeError:
                            astrbot_admins = ()
                    quoted_origin = {
                        "sender": quoted_sender,
                        "is_admin": bool(quoted_sender)
                        and (
                            quoted_sender in admin_ids
                            or quoted_sender in astrbot_admins
                        ),
                    }
                report = quoted_text
                if report and content.strip():
                    report += "\n\n创建者补充：\n" + content.strip()
                elif not report:
                    report = content.strip()
                if not report.strip() and not attachments:
                    if fast:
                        raise ValueError(
                            "用法：“/airun 需求描述”，例： “/airun 把 cti 服最大人数改成 30 并重启” ；也可先回复/引用消息再发 “/airun [补充说明]” 。"
                        )
                    raise ValueError(
                        f"请填写问题描述或附上文件/图片。\n用法：“/ainew {name} 问题描述”，或先回复/引用一条包含问题的消息再发 “/ainew {name}” 。"
                    )
                if not fast:
                    self.tasks.check_create(group, name)
                task = uuid.uuid4().hex if attachments else None
                workspace = self.tasks.workspace
                options, notices = ({"mode": "fast"} if fast else {}), []
                try:
                    if task:
                        self.acknowledge_command(event, trace, task_id=task)
                        records, notices, saved = await self.collect_attachments(
                            workspace, task, event, attachments
                        )
                        if not saved and not report.strip():
                            yield reply("\n".join(notices))
                            return
                        options.update(
                            task_id=task,
                            attachments=records,
                            workspace_root=str(workspace.root) if saved else None,
                        )
                    if quoted_origin is not None:
                        options["quoted_origin"] = quoted_origin
                        options["admin_report"] = content.strip()
                    job = await self.tasks.create(
                        group,
                        event.unified_msg_origin,
                        name,
                        None,
                        sender,
                        report,
                        **options,
                    )
                finally:
                    if task and task not in self.tasks.jobs:
                        path = workspace.directory(task) / "attachments"
                        if path.exists():
                            shutil.rmtree(path)
                            path.parent.rmdir()
                trace["task"] = job["id"]
                if not task:
                    self.acknowledge_command(event, trace)
                if notices:
                    yield reply("\n".join(notices))
                return
            if not name:
                if command == "aiapply":
                    job, code = self.tasks.find_bare_approval(group)
                else:
                    hints = {
                        "aisay": "用法：“/aisay 任务名 内容”，例： “/aisay 主城卡顿 坐标 120 65 -300 复现” ；忘记任务名可用 “/ailist” 查看。",
                        "aisaymode": "用法：“/aisaymode 任务名 true|false”（true 开启、false 暂停普通成员补充）；忘记任务名可用 “/ailist” 查看。",
                        "aidone": "用法：“/aidone 任务名 [归档|不归档]”；也支持 --archive、--no-archive 或 手动。忘记任务名可用 “/ailist” 查看。",
                    }
                    raise ValueError(
                        hints.get(
                            command,
                            f"用法：“/{command} 任务名”；忘记任务名可用 “/ailist” 查看，或发送 “/aihelp” 查看全部用法。",
                        )
                    )
            else:
                code = content.strip()
                if command == "aiapply" and not code:
                    job, code = self.tasks.find_by_approval_code(group, name)
                else:
                    job = self.tasks.find(group, name)
            trace["task"] = job["id"]
            if command == "aisay":
                if not content.strip() and not attachments:
                    raise ValueError(
                        f"用法：“/aisay {name} 内容”，请填写要补充的信息（也可直接附上或引用群文件、图片）。"
                    )
                self.tasks.check_feedback(job, is_admin)
                records, notices = [], []
                folders, received = [], False
                try:
                    if attachments:
                        workspace = self.tasks.workspace
                        root = str(workspace.root)
                        if job.get("workspace_root", root) != root:
                            raise ValueError(
                                "任务工作区位置已变化，请恢复本任务原工作区配置"
                            )
                        self.acknowledge_command(event, trace)
                        records, notices, saved = await self.collect_attachments(
                            workspace, job["id"], event, attachments, folders=folders
                        )
                        self.tasks.check_feedback(job, is_admin)
                        if saved:
                            job["workspace_root"] = root
                            self.tasks.save(job)
                    accepted = bool(content.strip() or records)
                    if accepted:
                        self.tasks.feedback(
                            job,
                            sender,
                            content.strip(),
                            is_admin=is_admin,
                            feedback_id=trace["event_id"],
                            attachments=records,
                        )
                    received = True
                finally:
                    if not received:
                        for folder in folders:
                            if folder.exists():
                                shutil.rmtree(folder)
                if notices:
                    yield reply("\n".join(notices))
                if accepted and job["state"] == "paused":
                    yield reply(
                        f"「{name}」：补充已保存；任务仍暂停，管理员使用 “/airesume {name}” 后会一起读取。"
                    )
                elif accepted and not attachments:
                    self.acknowledge_command(event, trace)
            elif command == "aisaymode":
                mode = content.strip().lower()
                if mode not in ("true", "false"):
                    raise ValueError(
                        f"参数应为 true 或 false（当前收到：{content.strip() or '空'}）。\n用法：“/aisaymode {name} true|false”；true 开启、false 暂停普通成员补充，管理员仍可补充。"
                    )
                self.tasks.set_say_mode(job, mode == "true", sender)
                yield reply(
                    f"「{name}」："
                    + (
                        f"已开启普通成员 say 接收。暂停：“/aisaymode {name} false”"
                        if mode == "true"
                        else f"已暂停普通成员 say 接收，管理员仍可补充。恢复：“/aisaymode {name} true”"
                    )
                )
            elif command == "aiapply":
                self.tasks.check_approve(job, code)
                await self.tasks.wait_worker_idle(job)
                self.tasks.approve(job, sender, code)
                self.acknowledge_command(event, trace)
            elif command == "aistop":
                self.tasks.stop(job)
                self.acknowledge_command(event, trace)
            elif command == "aidone":
                option = content.strip()
                if not option:
                    self.tasks.stop(job, done=True)
                elif option in ("--archive", "归档", "--no-archive", "不归档", "手动"):
                    self.tasks.stop(
                        job, done=True, archive=option in ("--archive", "归档")
                    )
                else:
                    raise ValueError(
                        "用法：“/aidone 任务名 [归档|不归档]”；也支持 --archive、--no-archive 或 手动。"
                    )
                self.acknowledge_command(event, trace)
            elif command == "airesume":
                if job["state"] == "paused" and not job["stop_requested"]:
                    await self.tasks.wait_worker_idle(job)
                self.tasks.resume(job)
                self.acknowledge_command(event, trace)
            elif command == "aipause":
                self.tasks.pause_requested(job)
                self.acknowledge_command(event, trace)
            elif command == "aiplan":
                approved = job.get("approved_plan")
                if job["plan"]:
                    primary, extras = plan_sections(job["plan"])
                    fast_note = (
                        "（本群仅此待批时也可直接发 “/aiapply”）"
                        if job.get("mode") == "fast"
                        else ""
                    )
                    footer = (
                        f"\n\n任务已暂停，管理员续接：“/airesume {name}”"
                        if job["state"] == "paused"
                        else f"\n\n管理员批准：“{approval_command(job)}”{fast_note}"
                    ) + f"\n需调整：“/aisay {name} 内容”"
                    plan_parts = [f"「{name}」：\n{primary}{footer}", *extras]
                elif approved:
                    primary, extras = plan_sections(approved["snapshot"]["plan"])
                    plan_status = {
                        "active": "执行中",
                        "completed": "已完成",
                        "failed": "执行失败",
                        "invalidated": "已失效",
                        "replaced": "已被替代",
                        "stopped": "已中止",
                    }[approved["status"]]
                    task_status = {
                        "running": "观察决策",
                        "applying": "当前批次执行中",
                        "waiting": "等待",
                        "paused": "已暂停",
                        "done": "已验收",
                        "stopped": "已中止",
                    }[job["state"]]
                    if job["state"] == "waiting" and (wakeup := job.get("wakeup")):
                        clock = format_short_clock(
                            wakeup["wake_at"], self.tasks.clock()
                        )
                        task_status = f"待唤醒（{clock}）"
                    footer = (
                        f"\n\n批准人 QQ：{approved.get('approved_by', '未记录')}"
                        + f"\n方案状态：{plan_status}；任务状态：{task_status}"
                        + (
                            f"\n任务已暂停，管理员续接：“/airesume {name}”"
                            if job["state"] == "paused"
                            else ""
                        )
                        + (
                            f"\n方案已批准，按结果继续执行。补充：“/aisay {name} 内容”"
                            if self.tasks.active_plan(job)
                            else f"\n执行资格已结束。使用 “/aistatus {name}” 查看进度。"
                        )
                    )
                    plan_parts = [f"「{name}」：\n{primary}{footer}", *extras]
                else:
                    plan_parts = [
                        f"「{name}」：当前没有待批准方案。使用 “/aistatus {name}” 查看进度，或 “/aisay {name} 内容” 补充线索。"
                    ]
                if onebot:
                    yield reply(parts=plan_parts)
                else:
                    for part in plan_parts:
                        for chunk in message_parts(part):
                            yield reply(chunk)
            else:
                say_paused = job.get("say_paused", False)
                audience = "管理员" if say_paused else "群成员"
                fast_note = (
                    "（本群仅此待批时也可直接发 “/aiapply”）"
                    if job.get("mode") == "fast"
                    else ""
                )
                state = {
                    "running": f"排查中。{audience}可用 “/aisay {name} 内容” 补充线索。",
                    "applying": f"修复中。{audience}可用 “/aisay {name} 内容” 补充，执行结束后读取。",
                    "waiting": (
                        f"等待批准。\n查看方案：“/aiplan {name}”\n管理员批准：“{approval_command(job)}”{fast_note}\n需调整：“/aisay {name} 内容”"
                        if job["plan"]
                        else f"等待反馈。{audience}使用 “/aisay {name} 内容” 继续；确认问题解决后，管理员使用 “/aidone {name}” 验收。"
                    ),
                    "paused": f"已暂停。{audience}可用 “/aisay {name} 内容” 保存补充；管理员使用 “/airesume {name}” 续接。",
                }
                if self.tasks.active_plan(job):
                    state.update(
                        running=f"方案已批准，正在观察结果并决策下一批。{audience}可用 “/aisay {name} 内容” 补充线索。",
                        applying=f"方案已批准，正在执行当前批次。{audience}可用 “/aisay {name} 内容” 补充，执行结束后读取。",
                        waiting=f"方案已批准，等待必要补充。{audience}使用 “/aisay {name} 内容” 继续。",
                    )
                if job.get("trial") and not job["plan"]:
                    state["running"] = "正在根据本轮试玩反馈继续排查。"
                    state["waiting"] = (
                        f"正式服已完成启动检查。确认后使用 “/aidone {name}” 验收。"
                        if job.get("trial_published")
                        else (
                            f"已按管理员要求完成试服验证，无需发布正式服。确认后使用 “/aidone {name}” 验收。"
                            if job.get("trial_release_waived")
                            else f"正式服尚未完成发布。{job.get('trial_question') or '等待本轮试玩反馈。'}"
                        )
                    )
                if (
                    job.get("release_checkpoint") or job.get("release_submitted")
                ) and job.get("operation"):
                    state["applying"] = (
                        f"正在核对正式服操作 {job['operation']} 的进度。"
                    )
                if job["state"] == "waiting" and (wakeup := job.get("wakeup")):
                    local = format_local_time(wakeup["wake_at"])
                    remaining = format_delay_label(
                        wakeup["wake_at"] - self.tasks.clock()
                    )
                    notice = (
                        f"方案已批准，已安排在 {local} 自动继续"
                        if self.tasks.active_plan(job)
                        else f"待唤醒，预计 {local} 自动继续"
                    )
                    state["waiting"] = (
                        f"{notice}（A 端本地时间，剩余约 {remaining}）。"
                        f"\n原因：{wakeup['reason']}"
                        f"\n连续自动唤醒：{job.get('wakeup_streak', 0)} / {self.tasks.max_auto_wakeups}。"
                        f"\n{audience}可用 “/aisay {name} 内容” 提前补充。"
                        f"管理员可用 “/aipause {name}” 暂停或 “/aistop {name}” 中止。"
                    )
                usage = task_usage(
                    self.store,
                    job["id"],
                    parse_prices(self.config.get("model_prices", [])),
                )
                usage_line = (
                    f"\n本任务模型请求 {usage['requests']} 次（审核 {usage['review_requests']} 次），"
                    f"输入／输出 {usage['input_tokens']}／{usage['output_tokens']} token。"
                )
                if usage["cost"]:
                    usage_line += (
                        " 已配置单价的估算费用：" + "、".join(usage["cost"]) + "。"
                    )
                cyber_active = bool(
                    job.get("cyber_fallback")
                    and self.config.get("cyber_fallback_action", "pause") == "fallback"
                    and self.config.get("cyber_provider_id", "")
                )
                if cyber_active:
                    active_cyber = bool(job.get("active_provider_cyber"))
                    cyber_provider = (
                        job.get("active_provider_id") if active_cyber else ""
                    ) or self.config.get("cyber_provider_id", "")
                    channel_label = (
                        "Cyber 退避备用模型"
                        if active_cyber and job.get("active_provider_slot") == "backup"
                        else "Cyber 退避主模型"
                        if active_cyber
                        else "Cyber 退避通道"
                    )
                    usage_line += (
                        f"\n当前模型通道：{channel_label}（{cyber_provider}）。"
                        if cyber_provider
                        else f"\n当前模型通道：{channel_label}。"
                    )
                elif (
                    not job.get("active_provider_cyber")
                    and job.get("active_provider_slot") == "backup"
                    and job.get("active_provider_id")
                ):
                    usage_line += (
                        f"\n当前模型通道：备用 API（{job['active_provider_id']}）。"
                    )
                yield reply(
                    f"「{name}」：{state.get(job['state'], job['state'])}"
                    + (
                        f"\n普通成员 say：暂停，管理员仍可补充。恢复：“/aisaymode {name} true”"
                        if say_paused
                        else f"\n普通成员 say：开启。管理员暂停接收：“/aisaymode {name} false”"
                    )
                    + usage_line
                )
        except (
            ValueError,
            RemoteError,
            aiohttp.ClientError,
            TimeoutError,
            sqlite3.IntegrityError,
        ) as exc:
            if status == "failed":
                trace["error"] = f"{type(exc).__name__}: {exc}"
                raise
            status = "rejected"
            text = (
                "服务器名称、地址或托管实例 ID 已在本群使用"
                if isinstance(exc, sqlite3.IntegrityError)
                else str(exc) or "请求超时，请稍后重试。"
            )
            if direct:
                await event.send(reply(text))
            else:
                for part in (
                    message_parts(text)
                    if command == "aiapply" and not onebot
                    else (text,)
                ):
                    yield reply(part)
        except Exception as exc:
            status = "failed"
            trace["error"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            if (
                status == "handled"
                and reserved_key is not None
                and self.command_recent.get(reserved_key) == stamp
            ):
                # An older command finishing late must not replace a newer reservation.
                self.command_recent[shared_key] = max(
                    stamp, self.command_recent.get(shared_key, stamp)
                )
                del self.command_recent[reserved_key]
            trace_event(self.store, "command_result", **trace, status=status)
            if direct or status != "failed":
                # yield 的回复先经过发送阶段，再终止后续处理。
                event.stop_event()

    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE, priority=90)
    @filter.custom_filter(McaiCommandAttemptFilter)
    async def command_typo_hint(self, event: AstrMessageEvent):
        text = event.get_message_str().strip()
        hint = command_typo_message(text)
        if not hint:
            return
        group = event.get_group_id()
        sender = event.get_sender_id()
        admin_ids = {str(item) for item in self.config.get("admin_ids", [])}
        trace = {
            "event_id": uuid.uuid4().hex,
            "task": None,
            "command": text.removeprefix("/").split(maxsplit=1)[0],
            "text": text,
            "group": group,
            "sender": sender,
            "is_admin": event.is_admin() or sender in admin_ids,
            "quoted": [],
        }
        trace_event(self.store, "plugin_command", **trace)
        if not self._group_allowed(event, group, trace):
            return
        stamp = self._command_window_stamp() if not trace["is_admin"] else None
        if stamp is not None:
            key = ((event.get_platform_id(), group), "typo", command_fingerprint(text))
            if key in self.command_recent:
                self._stop_debounced(event, trace)
                return
            self.command_recent[key] = stamp
        try:
            formatted = space_commands(hint)
            trace_event(
                self.store, "command_reply", **trace, reply=formatted, status="prepared"
            )
            yield event.plain_result(formatted)
        finally:
            trace_event(self.store, "command_result", **trace, status="typo_hint")
            event.stop_event()

    async def terminate(self):
        self.incident_worker.cancel()
        self.monitor_worker.cancel()
        await asyncio.gather(
            self.incident_worker, self.monitor_worker, return_exceptions=True
        )
        await self.trend_db.close()
        await self.settings.close()
        questions = tuple(self.ask_workers.values())
        acks = tuple(self.ack_workers)
        for worker in (*questions, *acks):
            worker.cancel()
        await asyncio.gather(*questions, *acks, return_exceptions=True)
        await self.tasks.close()
        self.workspace_memory.close()
        self.store.close()
