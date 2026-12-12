from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .trend_chart import calculate_query_interval, generate_trend_chart_image

TREND_TIMEZONE = timezone(timedelta(hours=8))


@dataclass(frozen=True)
class ServerTrendSeries:
    server_id: int
    server_name: str
    server_label: str
    start_time: int
    end_time: int
    range_label: str
    interval_seconds: int
    history: tuple[Any, ...]
    gap_ranges: tuple[tuple[int, int | None], ...]
    is_deleted: bool

    @property
    def has_data(self) -> bool:
        return bool(self.history or self.gap_ranges)


@dataclass(frozen=True)
class RenderedTrendChart:
    server_id: int
    server_name: str
    server_label: str
    range_label: str
    image_base64: str


@dataclass(frozen=True)
class TrendBatchResult:
    charts: tuple[RenderedTrendChart, ...]
    has_renderable_data: bool
    limit_reached: bool
    failed_server_ids: tuple[int, ...]


class TrendService:
    """从存储读取趋势窗口，并在工作线程绘图。"""

    def __init__(
        self,
        database: Any,
        interval_calculator: Callable[[int], int] | None = None,
        chart_renderer: Callable[..., str] | None = None,
        font_path: Path | str | None = None,
        logger: logging.Logger | None = None,
    ):
        self._database = database
        self._interval_calculator = interval_calculator or calculate_query_interval
        self._chart_renderer = chart_renderer or generate_trend_chart_image
        self._font_path = font_path
        self._logger = logger or logging.getLogger(__name__)

    async def player_summary(
        self,
        scope_id,
        instance_name,
        *,
        hours=24,
        start_time=None,
        end_time=None,
        interval_minutes=None,
    ):
        def timestamp(value):
            moment = datetime.fromisoformat(value)
            return int(
                (
                    moment if moment.tzinfo else moment.replace(tzinfo=TREND_TIMEZONE)
                ).timestamp()
            )

        end = (
            timestamp(end_time)
            if end_time is not None
            else int(datetime.now().timestamp())
        )
        start = timestamp(start_time) if start_time is not None else end - hours * 3600
        if not 0 < end - start <= 30 * 86400:
            raise ValueError("趋势时间窗须大于 0 且不超过 30 天")
        server = await self._database.get_managed_server(scope_id, instance_name)
        if server is None:
            return {"available": False, "reason": "本群监控未绑定所选服。"}
        points = await self._database.get_trend_points(
            scope_id, server["id"], start, end, margin_seconds=0
        )
        gaps = await self._database.get_trend_gaps(scope_id, server["id"], start, end)
        width = 60 * max(
            interval_minutes or 60, (end - start + 72 * 60 - 1) // (72 * 60)
        )
        buckets, weekdays, hours_local = {}, {}, {}
        overall = [0, 0.0, None]
        peak_at = peak_resolution = None
        incomplete = 0
        active_minutes = 0.0

        for point in points:
            timestamp_mid = point.timestamp
            half = point.resolution_minutes * 30
            # A stored aggregate cannot be split into exact subintervals.
            if timestamp_mid - half < start or timestamp_mid + half > end:
                continue
            if overall[2] is None or point.count > overall[2]:
                peak_at = timestamp_mid
                peak_resolution = point.resolution_minutes
            local = datetime.fromtimestamp(timestamp_mid, TREND_TIMEZONE)
            if point.stats_complete:
                weight = point.weight_minutes
                total = point.avg_count * weight
                active_minutes += point.active_minutes
            else:
                weight, total = 0, 0.0
                incomplete += 1
            for group in (
                overall,
                buckets.setdefault(
                    start + (timestamp_mid - start) // width * width, [0, 0.0, None]
                ),
                weekdays.setdefault(local.isoweekday(), [0, 0.0, None]),
                hours_local.setdefault(local.hour, [0, 0.0, None]),
            ):
                group[0] += weight
                group[1] += total
                group[2] = max(point.count, group[2] or 0)

        def rows(groups):
            return [
                [key, round(total / weight, 2) if weight else None, peak, weight]
                for key, (weight, total, peak) in sorted(groups.items())
            ]

        weight, total, peak = overall
        return {
            "available": peak is not None,
            "window_start": datetime.fromtimestamp(start, TREND_TIMEZONE).isoformat(),
            "window_end": datetime.fromtimestamp(end, TREND_TIMEZONE).isoformat(),
            "mean_online": round(total / weight, 2) if weight else None,
            "peak_online": peak,
            "peak_time": datetime.fromtimestamp(peak_at, TREND_TIMEZONE).isoformat()
            if peak_at is not None
            else None,
            "peak_resolution_minutes": peak_resolution,
            "coverage_minutes": weight,
            "active_minutes": round(active_minutes, 2),
            "incomplete_points": incomplete,
            "interval_minutes": width // 60,
            "buckets": rows(buckets),
            "by_weekday": rows(weekdays),
            "by_local_hour": rows(hours_local),
            "gaps": [
                [max(start, gap.start_time), min(end, gap.end_time or end)]
                for gap in gaps[:48]
            ],
            "omitted_gaps": max(0, len(gaps) - 48),
            "note": "分组行依次为[起点Unix秒/周一=1/北京时间小时,均值,峰值,有效分钟]；缺测与统计不全的旧桶不计入均值。峰值时间为观测桶中点；缺测起止为Unix秒。",
        }

    async def fetch_server_series(
        self,
        scope_id: str,
        server: Mapping[str, Any],
        *,
        duration_seconds: int,
        duration_label: str,
        now: int,
        interval_seconds: int | None = None,
    ) -> ServerTrendSeries:
        if interval_seconds is None:
            interval_seconds = self._interval_calculator(duration_seconds)
        server_id = server["id"]
        server_name = server["name"]
        deleted_time = server.get("deleted_time")
        is_deleted = deleted_time is not None
        end_time = int(deleted_time) if is_deleted else now
        start_time = end_time - duration_seconds
        points = await self._database.get_trend_points(
            scope_id, server_id, start_time, end_time, interval_seconds=interval_seconds
        )
        history: list[Any] = []
        for point in points:
            resolution = max(0, int(getattr(point, "resolution_minutes", 0) or 0))
            half_bucket = resolution * 30
            if (
                point.timestamp + half_bucket < start_time
                or point.timestamp - half_bucket > end_time
            ):
                continue
            if (
                getattr(point, "avg_count", None) is not None
                or getattr(point, "stats_complete", None) is not None
            ):
                history.append(point)
            else:
                history.append((point.timestamp, point.count, resolution))
        gaps = await self._database.get_trend_gaps(
            scope_id, server_id, start_time, end_time
        )
        return ServerTrendSeries(
            server_id=int(server_id),
            server_name=server_name,
            server_label=f"[{server_id}]{server_name}",
            start_time=start_time,
            end_time=end_time,
            range_label=f"{duration_label}（截至删除）"
            if is_deleted
            else duration_label,
            interval_seconds=interval_seconds,
            history=tuple(history),
            gap_ranges=tuple((gap.start_time, gap.end_time) for gap in gaps),
            is_deleted=is_deleted,
        )

    async def render_series(self, series: ServerTrendSeries) -> str:
        font = {"font_path": self._font_path} if self._font_path is not None else {}
        return await asyncio.to_thread(
            self._chart_renderer,
            list(series.history),
            series.server_label,
            start_time=series.start_time,
            end_time=series.end_time,
            range_label=series.range_label,
            interval_seconds=series.interval_seconds,
            gap_ranges=list(series.gap_ranges),
            **font,
        )

    async def render_servers(
        self,
        scope_id: str,
        servers: Sequence[Mapping[str, Any]],
        *,
        duration_seconds: int,
        duration_label: str,
        now: int,
        max_images: int = 10,
        enforce_limit: bool = True,
        interval_seconds: int | None = None,
    ) -> TrendBatchResult:
        if interval_seconds is None:
            interval_seconds = self._interval_calculator(duration_seconds)
        charts: list[RenderedTrendChart] = []
        failures: list[int] = []
        limit_reached = False
        for server in servers:
            if enforce_limit and len(charts) >= max_images:
                limit_reached = True
                break
            series = await self.fetch_server_series(
                scope_id,
                server,
                duration_seconds=duration_seconds,
                duration_label=duration_label,
                now=now,
                interval_seconds=interval_seconds,
            )
            if not series.has_data:
                continue
            try:
                image_base64 = await self.render_series(series)
            except Exception as exc:
                self._logger.exception(
                    "生成单服趋势图失败: scope=%s, server_id=%s, error=%s",
                    scope_id,
                    series.server_id,
                    exc,
                )
                failures.append(series.server_id)
                continue
            charts.append(
                RenderedTrendChart(
                    series.server_id,
                    series.server_name,
                    series.server_label,
                    series.range_label,
                    image_base64,
                )
            )
        return TrendBatchResult(
            tuple(charts), bool(charts or failures), limit_reached, tuple(failures)
        )
