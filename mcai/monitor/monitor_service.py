"""Coordinate sampling, source guards, notices and scheduled trend rollup."""

import asyncio
import logging
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable, Sequence
from itertools import batched

from .config_store import MonitorConfigSnapshot
from .database import TrendDatabase
from .group_sharing import GroupSharingResolver
from .player_notifications import (
    PlayerNotificationState,
    complete_player_names,
    detect_player_changes,
    format_player_changes,
)
from .server_address import ServerAddressError, parse_server_address
from .server_target import ServerTarget
from .status_provider import (
    MANAGED_BATCH_LIMIT,
    CompositeStatusProvider,
    ServerStatusSnapshot,
)

LOG = logging.getLogger(__name__)


class MonitorService:
    def __init__(
        self,
        database: TrendDatabase,
        provider: CompositeStatusProvider,
        *,
        config: MonitorConfigSnapshot | None = None,
        notification_sink: Callable[[str, str], Awaitable[None]] | None = None,
    ):
        self.database = database
        self.provider = provider
        self.group_sharing = (
            config.group_sharing if config is not None else GroupSharingResolver()
        )
        self.notification_sink = notification_sink
        self._baselines: dict[tuple[str, int], PlayerNotificationState] = {}
        self._invalidated: set[tuple[str, int]] = set()
        self._round_lock = asyncio.Lock()
        self._rollup_lock = asyncio.Lock()

    def set_config(self, snapshot: MonitorConfigSnapshot) -> None:
        self.group_sharing = snapshot.group_sharing
        self._baselines.clear()

    def invalidate_baseline(self, scope_id: str, server_id: int) -> None:
        key = (scope_id, server_id)
        self._baselines.pop(key, None)
        if self._round_lock.locked():
            self._invalidated.add(key)

    async def query_snapshot(
        self,
        target: ServerTarget,
        *,
        include_players: bool = False,
    ) -> ServerStatusSnapshot | None:
        return await self.provider.query(target, include_players=include_players)

    async def query_snapshots(
        self, targets: Sequence[ServerTarget]
    ) -> list[tuple[ServerTarget, ServerStatusSnapshot | None, str | None]]:
        managed_ids = {}
        hosts: dict[int, str] = {}
        slp_targets: dict[str, ServerTarget] = {}
        for index, target in enumerate(targets):
            if target.source_kind == "managed":
                managed_ids[target.managed_instance] = None
            else:
                try:
                    host = parse_server_address(target.host).value
                except ServerAddressError:
                    continue
                hosts[index] = host
                slp_targets.setdefault(host, target)

        async with asyncio.TaskGroup() as group:
            probe = group.create_task(self._managed_batch(managed_ids))
            slp = group.create_task(self._slp_batch(slp_targets, include_players=False))
        items, slp_results = probe.result(), slp.result()

        fallbacks: dict[str, ServerTarget] = {}
        for index, target in enumerate(targets):
            if (
                target.source_kind == "managed"
                and (
                    host := self.provider.managed.slp_fallback_host(
                        target, items.get(target.managed_instance)
                    )
                )
                is not None
            ):
                hosts[index] = host
                if host not in slp_results:
                    fallbacks.setdefault(host, target)
        if fallbacks:
            slp_results.update(await self._slp_batch(fallbacks, include_players=False))

        results: list[tuple[ServerTarget, ServerStatusSnapshot | None, str | None]] = []
        for index, target in enumerate(targets):
            if index in hosts:
                results.append((target, slp_results.get(hosts[index]), None))
                continue
            if target.source_kind == "external":
                results.append((target, None, None))
                continue
            item = items.get(target.managed_instance)
            snapshot = self.provider.managed.snapshot(item, include_players=False)
            reason = (
                "stopped"
                if snapshot is None
                and item
                and item.get("exists")
                and item.get("running") is False
                and not item.get("state_unknown")
                and item.get("window_online")
                else None
            )
            results.append((target, snapshot, reason))
        return results

    async def _slp_batch(
        self, targets: dict[str, ServerTarget], *, include_players: bool
    ):
        # A bounded worker pool avoids creating one task for every configured address.
        entries = iter(targets.items())
        results = {}

        async def worker():
            for host, target in entries:
                try:
                    async with asyncio.timeout(10):
                        results[host] = await self.provider.external.query(
                            target, include_players=include_players
                        )
                except (OSError, TimeoutError) as exc:
                    LOG.warning("读取外置服 %s 的在线状态失败：%s", host, exc)
                    results[host] = None

        async with asyncio.TaskGroup() as group:
            for _ in range(min(8, len(targets))):
                group.create_task(worker())
        return results

    async def _managed_batch(self, instances):
        items = {}
        for names in batched(instances, MANAGED_BATCH_LIMIT):
            items.update(await self.provider.managed.sample_instances(names))
        return items

    async def sample_all_servers(self, *, now: int | None = None) -> None:
        async with self._round_lock:
            self._invalidated.clear()
            timestamp = int(time.time()) if now is None else now
            sharing = self.group_sharing
            records = await self.database.get_all_server_targets()
            active = {}
            paused = set()
            managed_ids = {}
            hosts = {}
            slp_targets = {}
            routes = {}
            for row in records:
                scope_id = row["scope_id"]
                if sharing.is_child_scope_id(scope_id):
                    paused.add(scope_id)
                    continue
                target = ServerTarget.from_record(scope_id, row)
                key = (scope_id, target.server_id)
                active[key] = target
                if route := sharing.notification_route_for_scope(scope_id):
                    if target.server_id in route.share.notification_server_ids:
                        routes[key] = route
                if target.source_kind == "managed":
                    managed_ids[target.managed_instance] = None
                else:
                    try:
                        host = parse_server_address(target.host).value
                    except ServerAddressError:
                        LOG.warning("已保存的外置服地址无效，跳过查询：%s / %s", *key)
                        continue
                    hosts[key] = host
                    slp_targets.setdefault(host, target)
            self._baselines = {
                key: value for key, value in self._baselines.items() if key in routes
            }
            await self.database.close_open_gaps_for_scopes(
                sorted(paused), timestamp=timestamp
            )

            async with asyncio.TaskGroup() as group:
                probe = group.create_task(self._managed_batch(managed_ids))
                slp = group.create_task(
                    self._slp_batch(slp_targets, include_players=False)
                )
            items, slp_results = probe.result(), slp.result()
            fallbacks = {}
            for key, target in active.items():
                if (
                    target.source_kind == "managed"
                    and (
                        host := self.provider.managed.slp_fallback_host(
                            target, items.get(target.managed_instance)
                        )
                    )
                    is not None
                ):
                    hosts[key] = host
                    if host not in slp_results:
                        fallbacks.setdefault(host, target)
            slp_results.update(await self._slp_batch(fallbacks, include_players=False))

            detail_targets = {}
            for key, host in hosts.items():
                snapshot = slp_results[host]
                if key not in routes or snapshot is None:
                    continue
                baseline = self._baselines.get(key)
                if (
                    baseline is None
                    or baseline.source != active[key].source
                    or baseline.online_count != snapshot.online_count
                ):
                    detail_targets.setdefault(host, active[key])
            for host, details in (
                await self._slp_batch(detail_targets, include_players=True)
            ).items():
                if details is not None:
                    slp_results[host] = details

            notices = defaultdict(list)
            for key, target in active.items():
                if key in self._invalidated or self.group_sharing.is_child_scope_id(
                    key[0]
                ):
                    continue
                route = routes.get(key) if sharing is self.group_sharing else None
                if key in hosts:
                    status = slp_results[hosts[key]]
                else:
                    status = self.provider.managed.snapshot(
                        items.get(target.managed_instance),
                        include_players=route is not None,
                    )
                if status is None:
                    result = await self.database.record_failure(
                        *key, timestamp=timestamp, expected_source=target.source
                    )
                else:
                    result = await self.database.record_online_sample(
                        *key,
                        status.online_count,
                        timestamp=timestamp,
                        expected_source=target.source,
                        perf=status.perf,
                    )
                if (
                    not result.accepted
                    or key in self._invalidated
                    or sharing is not self.group_sharing
                ):
                    continue
                if status is None:
                    self._baselines.pop(key, None)
                elif route is not None:
                    previous = self._baselines.get(key)
                    players = complete_player_names(status)
                    if (
                        previous is not None
                        and previous.source == target.source
                        and previous.online_count == status.online_count
                    ):
                        # A count-only SLP read keeps the last complete player baseline.
                        if not status.players_complete:
                            players = previous.players
                    self._baselines[key] = PlayerNotificationState(
                        target.source, status.online_count, players
                    )
                    if previous is not None:
                        changes = detect_player_changes(
                            previous,
                            source=target.source,
                            online_count=status.online_count,
                            players=players,
                            server_id=key[1],
                            server_name=target.name,
                        )
                        if changes:
                            for origin in route.unified_msg_origins:
                                notices[origin].append((key, changes))

            if self.notification_sink is not None and sharing is self.group_sharing:
                for origin, batches in notices.items():
                    changes = [
                        change
                        for key, batch in batches
                        if key not in self._invalidated
                        for change in batch
                    ]
                    if not changes:
                        continue
                    try:
                        async with asyncio.timeout(10):
                            await self.notification_sink(
                                origin, format_player_changes(changes)
                            )
                    except Exception:
                        LOG.exception("投递玩家进出通知失败：%s", origin)

    async def compact_if_needed(self, now: int | None = None) -> bool:
        timestamp = int(time.time()) if now is None else now
        async with self._rollup_lock:
            previous = await self.database.get_meta("last_compaction_at")
            if previous is not None and int(previous) // 3600 >= timestamp // 3600:
                return False
            await self.database.rollup(now=timestamp)
            return True

    async def run_sampling_loop(self) -> None:
        while True:
            try:
                await self.sample_all_servers()
                await self.compact_if_needed()
            except Exception:
                LOG.exception("服务器监控轮次失败")
            await asyncio.sleep(60 - time.time() % 60)
