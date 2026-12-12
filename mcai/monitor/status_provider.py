import asyncio
import logging
import math
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from aiohttp import ClientError

from ..client import RemoteError
from .schema import CPU_KINDS
from .server_address import ServerAddressError, parse_server_address
from .server_target import ServerTarget

LOG = logging.getLogger(__name__)
MANAGED_BATCH_LIMIT = 64
CPU_FIELDS = tuple(
    f"{kind}_cpu_{stat}" for kind in CPU_KINDS for stat in ("mean", "max_10s")
)


@dataclass(frozen=True)
class ServerPerfSample:
    tps_mean: float
    tps_min_10s: float
    mspt_mean: float
    mspt_max_10s: float
    mspt_max_tick: float
    slow_ticks: int
    loaded_chunks_mean: float
    loaded_chunks_max: int
    forced_chunks_max: int
    heap_used_bytes_mean: float
    heap_used_bytes_max: int
    heap_max_bytes: int | None
    process_cpu_mean: float | None = None
    process_cpu_max_10s: float | None = None
    system_cpu_mean: float | None = None
    system_cpu_max_10s: float | None = None


def parse_perf_sample(raw: object) -> ServerPerfSample | None:
    try:
        if not isinstance(raw, dict) or type(raw["partial"]) is not bool:
            raise ValueError("partial 必须为布尔值")
        for field, upper in (
            ("window_seconds", 60),
            ("elapsed_ms", 60000),
            ("slices_10s", 6),
        ):
            if type(raw[field]) is not int or not 1 <= raw[field] <= upper:
                raise ValueError(f"{field} 超出取值范围")
        values = {}
        for field in ServerPerfSample.__dataclass_fields__.values():
            name = field.name
            if name in CPU_FIELDS:
                continue
            value = raw[name]
            if name == "heap_max_bytes" and value is None:
                values[name] = None
                continue
            # Integers must fit SQLite; real sums must remain finite in an hour bucket.
            valid = (
                type(value) in (int, float) and 0 <= value <= sys.float_info.max / 128
                if field.type is float
                else type(value) is int and 0 <= value < 2**63
            )
            if not valid:
                raise ValueError(f"{name} 不是有效的非负数")
            values[name] = float(value) if field.type is float else value
    except (KeyError, ValueError) as exc:
        LOG.warning("忽略无效的 Probe 分钟性能样本：%s", exc)
        return None
    for name in CPU_FIELDS:
        value = raw.get(name)
        if value is None:
            continue
        if type(value) in (int, float) and 0 <= value <= 100 and math.isfinite(value):
            values[name] = float(value)
        else:
            LOG.warning("忽略无效的 CPU 分钟性能字段：%s", name)
    return ServerPerfSample(**values)


@dataclass(frozen=True)
class ServerStatusSnapshot:
    online_count: int
    players: tuple[str, ...] = ()
    players_complete: bool = False
    max_players: int | None = None
    latency_ms: float | None = None
    perf: ServerPerfSample | None = None


class StatusProvider(Protocol):
    async def query(
        self, target: ServerTarget, *, include_players: bool = False
    ) -> ServerStatusSnapshot | None: ...


class McstatusProvider:
    async def query(
        self, target: ServerTarget, *, include_players: bool = False
    ) -> ServerStatusSnapshot | None:
        from .slp_client import query_slp

        return await query_slp(target.host, include_players=include_players)


class ManagedProbeProvider:
    def __init__(self, request):
        self._request = request
        self._fallback = McstatusProvider()

    async def sample_instances(self, instances: Sequence[str]) -> dict[str, dict]:
        names = list(dict.fromkeys(instances))
        if not names:
            return {}
        if len(names) > MANAGED_BATCH_LIMIT:
            raise ValueError("单次最多查询 64 台托管实例")
        try:
            async with asyncio.timeout(12):
                response = await self._request(
                    "GET",
                    "/management/monitor_players",
                    once=True,
                    params={"instances": ",".join(names)},
                )
        except (ClientError, RemoteError, OSError, TimeoutError) as exc:
            LOG.warning("读取 B 端托管服在线状态失败：%s", exc)
            return {}
        return response["items"]

    @staticmethod
    def snapshot(
        item: dict | None, *, include_players: bool
    ) -> ServerStatusSnapshot | None:
        if item is None or "online_count" not in item:
            return None
        return ServerStatusSnapshot(
            item["online_count"],
            tuple(item["players"]) if include_players else (),
            include_players and item["players_complete"],
            perf=parse_perf_sample(item["perf"]) if "perf" in item else None,
        )

    @staticmethod
    def slp_fallback_host(target: ServerTarget, item: dict | None) -> str | None:
        if (
            item
            and item.get("running")
            and not item.get("request_watch")
            and item.get("reason") == "probe_unavailable_or_legacy"
            and target.host
        ):
            try:
                return parse_server_address(target.host).value
            except ServerAddressError:
                LOG.warning("托管实例 %s 的备用观察地址无效", target.managed_instance)
        return None

    async def query(
        self,
        target: ServerTarget,
        *,
        include_players: bool = False,
        fallback: StatusProvider | None = None,
    ) -> ServerStatusSnapshot | None:
        items = await self.sample_instances([target.managed_instance])
        item = items.get(target.managed_instance)
        if self.slp_fallback_host(target, item) is not None:
            return await (fallback or self._fallback).query(
                target, include_players=include_players
            )
        return self.snapshot(item, include_players=include_players)


class CompositeStatusProvider:
    def __init__(self, external: StatusProvider, managed: ManagedProbeProvider):
        self.external = external
        self.managed = managed

    async def query(
        self, target: ServerTarget, *, include_players: bool = False
    ) -> ServerStatusSnapshot | None:
        if target.source_kind == "external":
            return await self.external.query(target, include_players=include_players)
        return await self.managed.query(
            target, include_players=include_players, fallback=self.external
        )
