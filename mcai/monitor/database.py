from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Iterable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiosqlite

from .formatters import normalize_server_name
from .schema import (
    CPU_KINDS,
    PERF_CPU_DEFINITIONS,
    PERF_INDEX_STATEMENTS,
    PERF_POINTS_SCHEMA,
    SCHEMA_VERSION,
    SERVER_INDEX_STATEMENTS,
    SERVERS_SCHEMA,
)
from .server_address import ensure_public_endpoint, parse_server_address
from .server_target import normalize_instance_id
from .status_provider import ServerPerfSample

logger = logging.getLogger(__name__)

DATABASE_FILENAME = "trends.sqlite3"
MAX_SERVERS_PER_SCOPE = 50
ONE_MINUTE = 1
FIVE_MINUTES = 5
TEN_MINUTES = 10
FIFTEEN_MINUTES = 15
THIRTY_MINUTES = 30
SIXTY_MINUTES = 60
DAY_SECONDS = 24 * 60 * 60
WEEK_SECONDS = 7 * DAY_SECONDS
MONTH_SECONDS = 30 * DAY_SECONDS
SHANGHAI_OFFSET_SECONDS = 8 * 60 * 60
AUTO_CLEANUP_DAYS = 10

_TREND_POINTS_SCHEMA = """
    CREATE TABLE IF NOT EXISTS trend_points (
        scope_id TEXT NOT NULL,
        server_id INTEGER NOT NULL,
        bucket_start INTEGER NOT NULL,
        bucket_minutes INTEGER NOT NULL
            CHECK (bucket_minutes IN (1, 5, 10, 15, 30, 60)),
        max_online INTEGER NOT NULL CHECK (max_online >= 0),
        min_online INTEGER NOT NULL
            CHECK (min_online >= 0 AND min_online <= max_online),
        sum_online REAL NOT NULL CHECK (sum_online >= 0),
        active_minutes REAL NOT NULL DEFAULT 0 CHECK (active_minutes >= 0),
        weight_minutes INTEGER NOT NULL DEFAULT 1 CHECK (weight_minutes > 0),
        sample_count INTEGER NOT NULL DEFAULT 1 CHECK (sample_count > 0),
        stats_complete INTEGER NOT NULL DEFAULT 1
            CHECK (stats_complete IN (0, 1)),
        PRIMARY KEY (scope_id, server_id, bucket_start, bucket_minutes),
        FOREIGN KEY (scope_id, server_id)
            REFERENCES servers(scope_id, server_id) ON DELETE CASCADE
    ) WITHOUT ROWID
"""

_TREND_GAPS_SCHEMA = """
    CREATE TABLE IF NOT EXISTS trend_gaps (
        scope_id TEXT NOT NULL,
        server_id INTEGER NOT NULL,
        gap_start INTEGER NOT NULL CHECK (gap_start >= 0),
        gap_end INTEGER,
        last_failure_time INTEGER NOT NULL CHECK (last_failure_time >= gap_start),
        failure_count INTEGER NOT NULL DEFAULT 1 CHECK (failure_count > 0),
        CHECK (gap_end IS NULL OR gap_end >= last_failure_time),
        PRIMARY KEY (scope_id, server_id, gap_start),
        FOREIGN KEY (scope_id, server_id)
            REFERENCES servers(scope_id, server_id) ON DELETE CASCADE
    ) WITHOUT ROWID
"""

_CORE_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    ) WITHOUT ROWID
    """,
    """
    CREATE TABLE IF NOT EXISTS scopes (
        scope_id TEXT PRIMARY KEY,
        next_id INTEGER NOT NULL DEFAULT 1 CHECK (next_id >= 1),
        last_cleanup INTEGER
    ) WITHOUT ROWID
    """,
    SERVERS_SCHEMA,
    _TREND_POINTS_SCHEMA,
    _TREND_GAPS_SCHEMA,
)

_TREND_INDEX_STATEMENTS = (
    """
    CREATE INDEX IF NOT EXISTS idx_trend_rollup
    ON trend_points(bucket_minutes, bucket_start, scope_id, server_id)
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_trend_gaps_open
    ON trend_gaps(scope_id, server_id)
    WHERE gap_end IS NULL
    """,
)

_PERF_AVERAGES = {
    "sum_tps": "tps_mean",
    "sum_mspt": "mspt_mean",
    "slow_ticks": "slow_ticks",
    "sum_loaded_chunks": "loaded_chunks_mean",
    "sum_heap_used_bytes": "heap_used_bytes_mean",
}
_PERF_EXTREMES = {
    "min_tps_10s": ("MIN", "tps_min_10s"),
    "max_mspt_10s": ("MAX", "mspt_max_10s"),
    "max_mspt_tick": ("MAX", "mspt_max_tick"),
    "max_loaded_chunks": ("MAX", "loaded_chunks_max"),
    "max_forced_chunks": ("MAX", "forced_chunks_max"),
    "max_heap_used_bytes": ("MAX", "heap_used_bytes_max"),
}
_PERF_CPU = {
    kind: (
        f"sum_{kind}_cpu",
        f"max_{kind}_cpu",
        f"{kind}_cpu_weight_minutes",
        f"{kind}_cpu_sample_count",
    )
    for kind in CPU_KINDS
}
_PERF_COLUMNS = (
    *_PERF_AVERAGES,
    *_PERF_EXTREMES,
    "heap_max_bytes",
    *(col for columns in _PERF_CPU.values() for col in columns),
)
_PERF_MERGE_EXTREMES = ", ".join(
    [
        f"{col} = {operation}(perf_points.{col}, excluded.{col})"
        for col, (operation, _) in _PERF_EXTREMES.items()
    ]
    + [
        f"""{col} = CASE
            WHEN perf_points.{col} IS NULL THEN excluded.{col}
            WHEN excluded.{col} IS NULL THEN perf_points.{col}
            ELSE MAX(perf_points.{col}, excluded.{col})
        END"""
        for col in ("heap_max_bytes", *(peak for _, peak, _, _ in _PERF_CPU.values()))
    ]
    + ["sample_count = perf_points.sample_count + excluded.sample_count"]
)
_PERF_CPU_MERGE_MINUTE = ", ".join(
    f"""{total} = CASE
        WHEN excluded.{count} = 0 THEN perf_points.{total}
        WHEN perf_points.{count} = 0 THEN excluded.{total}
        ELSE perf_points.{total} + (excluded.{total} - perf_points.{total}) / (perf_points.{count} + 1)
    END,
    {weight} = MAX(perf_points.{weight}, excluded.{weight}),
    {count} = perf_points.{count} + excluded.{count}"""
    for total, _, weight, count in _PERF_CPU.values()
)


class AmbiguousPurgeTargetError(ValueError):
    """按名称彻底删除时命中多个已删除服务器。"""

    def __init__(
        self,
        identifier: str,
        matches: Sequence[dict[str, Any]],
    ) -> None:
        self.identifier = str(identifier)
        self.matches = list(matches)
        super().__init__(
            f"找到多个名为 {self.identifier} 的已删除服务器，请改用 ID 彻底删除"
        )


@dataclass(frozen=True)
class TrendPoint:
    timestamp: int
    count: int
    resolution_minutes: int
    sample_count: int
    min_count: int | None = None
    avg_count: float | None = None
    active_minutes: float | None = None
    weight_minutes: int | None = None
    stats_complete: bool = True


@dataclass(frozen=True)
class PerfPoint:
    timestamp: int
    resolution_minutes: int
    weight_minutes: int
    sample_count: int
    tps_mean: float
    tps_min_10s: float
    mspt_mean: float
    mspt_max_10s: float
    mspt_max_tick: float
    slow_ticks: float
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


@dataclass(frozen=True)
class TrendGap:
    start_time: int
    end_time: int | None
    failure_count: int


type SampleSource = tuple[str, str, str | None]


@dataclass(frozen=True)
class SampleWrite:
    accepted: bool


def bucket_start(timestamp: int, minutes: int) -> int:
    seconds = minutes * 60
    return int(timestamp // seconds * seconds)


def _server_to_dict(row: aiosqlite.Row) -> dict[str, Any]:
    deleted_time = row["deleted_time"]
    return {
        "id": int(row["server_id"]),
        "name": row["name"],
        "host": row["host"],
        "source_kind": row["source_kind"],
        "managed_instance": row["managed_instance"],
        "created_time": int(row["created_time"]),
        "last_success_time": row["last_success_time"],
        "last_failed_time": row["last_failed_time"],
        "failed_count": int(row["failed_count"]),
        "deleted_time": int(deleted_time) if deleted_time is not None else None,
    }


async def _join_connection(connection: aiosqlite.Connection) -> None:
    # aiosqlite 0.22 moved the worker from the connection to an owned thread.
    worker = getattr(connection, "_thread", connection)
    if worker.is_alive():
        await asyncio.to_thread(worker.join, 1.0)


class TrendDatabase:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._connection: aiosqlite.Connection | None = None
        self._db_lock = asyncio.Lock()

    @property
    def connection(self) -> aiosqlite.Connection:
        if self._connection is None:
            raise RuntimeError("数据库尚未初始化")
        return self._connection

    async def initialize(self) -> None:
        async with self._db_lock:
            if self._connection is not None:
                return
            await asyncio.to_thread(self.path.parent.mkdir, parents=True, exist_ok=True)
            connection = await aiosqlite.connect(self.path)
            connection.row_factory = aiosqlite.Row
            try:
                await connection.execute("PRAGMA foreign_keys = ON")
                await connection.execute("PRAGMA busy_timeout = 5000")
                await self._ensure_schema(connection)
                await connection.execute("PRAGMA journal_mode = WAL")
                await connection.execute("PRAGMA synchronous = NORMAL")
            except BaseException:
                await connection.close()
                await _join_connection(connection)
                raise
            self._connection = connection

    @staticmethod
    async def _ensure_schema(connection: aiosqlite.Connection) -> None:
        await connection.execute("BEGIN IMMEDIATE")
        cursor = await connection.execute(
            "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
        tables = {row[0] for row in await cursor.fetchall()}
        cursor = await connection.execute("PRAGMA user_version")
        user_version = (await cursor.fetchone())[0]
        if tables or user_version:
            version = None
            if "meta" in tables:
                cursor = await connection.execute(
                    "SELECT value FROM meta WHERE key = 'schema_version'"
                )
                row = await cursor.fetchone()
                if row is not None:
                    version = int(row[0])
            if user_version == version and version in (8, 9):
                statements = (
                    (PERF_POINTS_SCHEMA, *PERF_INDEX_STATEMENTS)
                    if version == 8
                    else (
                        f"ALTER TABLE perf_points ADD COLUMN {col}"
                        for col in PERF_CPU_DEFINITIONS
                    )
                )
                for statement in statements:
                    await connection.execute(statement)
                await connection.execute(
                    "UPDATE meta SET value = ? WHERE key = 'schema_version'",
                    (str(SCHEMA_VERSION),),
                )
                await connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            elif user_version < 8 or version is not None and version < 8:
                raise ValueError(
                    f"不支持过旧的趋势数据库版本（schema={version}, user_version={user_version}）"
                )
            elif version != SCHEMA_VERSION or user_version != SCHEMA_VERSION:
                raise ValueError(
                    f"不支持的趋势数据库版本：schema={version}, user_version={user_version}"
                )
        else:
            for statement in (
                *_CORE_SCHEMA_STATEMENTS,
                *SERVER_INDEX_STATEMENTS,
                *_TREND_INDEX_STATEMENTS,
                PERF_POINTS_SCHEMA,
                *PERF_INDEX_STATEMENTS,
            ):
                await connection.execute(statement)
            await connection.execute(
                "INSERT INTO meta(key, value) VALUES('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            await connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        await connection.commit()

    async def close(self) -> None:
        async with self._db_lock:
            if self._connection is None:
                return
            connection = self._connection
            self._connection = None
            await connection.close()
            await _join_connection(connection)

    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[aiosqlite.Connection]:
        async with self._db_lock:
            connection = self.connection
            try:
                await connection.execute("BEGIN IMMEDIATE")
                yield connection
                await connection.commit()
            except BaseException:
                try:
                    await asyncio.shield(connection.rollback())
                except BaseException as rollback_error:
                    logger.error("SQLite 事务回滚失败: %s", rollback_error)
                raise

    async def _ensure_scope(
        self,
        connection: aiosqlite.Connection,
        scope_id: str,
    ) -> None:
        await connection.execute(
            "INSERT OR IGNORE INTO scopes(scope_id, next_id) VALUES(?, 1)",
            (scope_id,),
        )

    async def get_all_servers(
        self,
        scope_id: str,
        *,
        include_deleted: bool = False,
    ) -> dict[str, dict[str, Any]]:
        query = (
            "SELECT * FROM servers WHERE scope_id = ? ORDER BY server_id"
            if include_deleted
            else (
                "SELECT * FROM servers "
                "WHERE scope_id = ? AND deleted_time IS NULL "
                "ORDER BY server_id"
            )
        )
        async with self._db_lock:
            cursor = await self.connection.execute(query, (scope_id,))
            rows = await cursor.fetchall()
        return {str(row["server_id"]): _server_to_dict(row) for row in rows}

    async def get_all_server_targets(
        self, *, include_deleted: bool = False
    ) -> list[dict[str, Any]]:
        async with self._db_lock:
            cursor = await self.connection.execute(
                """
                SELECT * FROM servers
                WHERE ? OR deleted_time IS NULL
                ORDER BY scope_id, server_id
                """,
                (include_deleted,),
            )
            rows = await cursor.fetchall()
        return [{"scope_id": row["scope_id"], **_server_to_dict(row)} for row in rows]

    async def get_server_count(self, scope_id: str) -> int:
        async with self._db_lock:
            cursor = await self.connection.execute(
                """
                SELECT COUNT(*) AS count
                FROM servers
                WHERE scope_id = ? AND deleted_time IS NULL
                """,
                (scope_id,),
            )
            row = await cursor.fetchone()
        return int(row["count"])

    @staticmethod
    async def _get_server_row(
        connection: aiosqlite.Connection,
        scope_id: str,
        identifier: str,
        *,
        include_deleted: bool = False,
    ) -> aiosqlite.Row | None:
        identifier = str(identifier)
        deleted_filter = "" if include_deleted else " AND deleted_time IS NULL"
        if identifier.isascii() and identifier.isdecimal():
            cursor = await connection.execute(
                f"SELECT * FROM servers WHERE scope_id = ? AND server_id = ?{deleted_filter}",
                (scope_id, identifier),
            )
            row = await cursor.fetchone()
            if row is not None:
                return row

        cursor = await connection.execute(
            "SELECT * FROM servers WHERE scope_id = ? AND name = ? AND deleted_time IS NULL",
            (scope_id, identifier),
        )
        row = await cursor.fetchone()
        if row is not None or not include_deleted:
            return row

        cursor = await connection.execute(
            """
            SELECT * FROM servers
            WHERE scope_id = ? AND name = ? AND deleted_time IS NOT NULL
            ORDER BY server_id DESC
            LIMIT 1
            """,
            (scope_id, identifier),
        )
        return await cursor.fetchone()

    async def get_server(
        self,
        scope_id: str,
        identifier: str,
        *,
        include_deleted: bool = False,
    ) -> dict[str, Any] | None:
        async with self._db_lock:
            row = await self._get_server_row(
                self.connection,
                scope_id,
                str(identifier),
                include_deleted=include_deleted,
            )
        return _server_to_dict(row) if row is not None else None

    async def find_server_by_host(
        self,
        scope_id: str,
        host: str,
    ) -> dict[str, Any] | None:
        async with self._db_lock:
            cursor = await self.connection.execute(
                """
                SELECT * FROM servers
                WHERE scope_id = ? AND host = ? COLLATE NOCASE AND deleted_time IS NULL
                LIMIT 1
                """,
                (scope_id, host),
            )
            row = await cursor.fetchone()
        return _server_to_dict(row) if row is not None else None

    async def get_managed_server(self, scope_id: str, instance_name: str):
        async with self._db_lock:
            cursor = await self.connection.execute(
                """SELECT * FROM servers
                   WHERE scope_id = ? AND managed_instance = ? AND deleted_time IS NULL""",
                (scope_id, instance_name),
            )
            row = await cursor.fetchone()
        return _server_to_dict(row) if row is not None else None

    @staticmethod
    async def _check_target_names(connection, scope_id, server_id, name, instance_id):
        cursor = await connection.execute(
            """SELECT name, managed_instance FROM servers
               WHERE scope_id = ? AND server_id != ? AND deleted_time IS NULL""",
            (scope_id, server_id),
        )
        for other_name, other_instance in await cursor.fetchall():
            if (
                other_instance is not None
                and name.casefold() == other_instance.casefold()
                or instance_id is not None
                and instance_id.casefold() == other_name.casefold()
            ):
                raise ValueError("服务器名称与其他在用服务器的托管实例 ID 冲突")

    async def _insert_server(self, scope_id, name, host, instance_id):
        now = int(time.time())
        async with self._transaction() as connection:
            await self._ensure_scope(connection, scope_id)
            cursor = await connection.execute(
                "SELECT count(*) FROM servers WHERE scope_id = ? AND deleted_time IS NULL",
                (scope_id,),
            )
            if (await cursor.fetchone())[0] >= MAX_SERVERS_PER_SCOPE:
                raise ValueError(
                    f"当前会话最多保留 {MAX_SERVERS_PER_SCOPE} 台在用服务器"
                )
            cursor = await connection.execute(
                "SELECT next_id FROM scopes WHERE scope_id = ?", (scope_id,)
            )
            server_id = (await cursor.fetchone())[0]
            await self._check_target_names(
                connection, scope_id, server_id, name, instance_id
            )
            cursor = await connection.execute(
                """INSERT INTO servers(
                    scope_id, server_id, name, host, source_kind, managed_instance, created_time,
                    last_success_time
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING *""",
                (
                    scope_id,
                    server_id,
                    name,
                    host,
                    "external" if instance_id is None else "managed",
                    instance_id,
                    now,
                    now if instance_id is None else None,
                ),
            )
            row = await cursor.fetchone()
            await cursor.close()
            await connection.execute(
                "UPDATE scopes SET next_id = next_id + 1 WHERE scope_id = ?",
                (scope_id,),
            )
            return _server_to_dict(row)

    async def add_server(self, scope_id: str, name: str, host: str) -> dict[str, Any]:
        return await self._insert_server(
            scope_id,
            normalize_server_name(name),
            parse_server_address(host).value,
            None,
        )

    async def bind_managed_server(
        self, scope_id: str, name: str, instance_id: str, *, host: str = ""
    ) -> dict[str, Any]:
        return await self._insert_server(
            scope_id,
            normalize_server_name(name),
            parse_server_address(host).value if host else "",
            normalize_instance_id(instance_id),
        )

    async def upgrade_external_to_managed(
        self,
        scope_id: str,
        identifier: str,
        instance_id: str,
        *,
        new_name: str | None = None,
        keep_host: bool = True,
    ) -> dict[str, Any]:
        instance_id = normalize_instance_id(instance_id)
        async with self._transaction() as connection:
            row = await self._get_server_row(connection, scope_id, identifier)
            if row is None or row["source_kind"] != "external":
                raise ValueError("找不到在用的外置服务器")
            return await self._update_target(
                connection,
                row,
                name=row["name"]
                if new_name is None
                else normalize_server_name(new_name),
                host=row["host"] if keep_host else "",
                instance_id=instance_id,
            )

    async def unbind_managed_server(
        self, scope_id: str, identifier: str, *, fallback_host: str | None = None
    ) -> dict[str, Any]:
        row = await self.get_server(scope_id, identifier)
        if row is None or row["source_kind"] != "managed":
            raise ValueError("找不到在用的托管服务器")
        if not (host := row["host"] if fallback_host is None else fallback_host):
            raise ValueError("解绑需要提供有效的公网服务器地址")
        address = parse_server_address(host)
        async with asyncio.timeout(5):
            await ensure_public_endpoint(address.hostname, address.port)
        async with self._transaction() as connection:
            current = await self._get_server_row(connection, scope_id, str(row["id"]))
            if current is None or (
                current["source_kind"],
                current["host"],
                current["managed_instance"],
            ) != ("managed", row["host"], row["managed_instance"]):
                raise ValueError("服务器来源已变化，请重新确认后解绑")
            return await self._update_target(
                connection,
                current,
                name=current["name"],
                host=address.value,
                instance_id=None,
            )

    async def update_server(
        self,
        scope_id: str,
        identifier: str,
        new_name: str | None = None,
        new_host: str | None = None,
    ) -> dict[str, Any] | None:
        async with self._transaction() as connection:
            row = await self._get_server_row(connection, scope_id, identifier)
            if row is None:
                return None
            host = row["host"]
            if new_host is not None:
                host = (
                    ""
                    if new_host == "" and row["source_kind"] == "managed"
                    else parse_server_address(new_host).value
                )
            return await self._update_target(
                connection,
                row,
                name=row["name"]
                if new_name is None
                else normalize_server_name(new_name),
                host=host,
                instance_id=row["managed_instance"],
            )

    async def _update_target(self, connection, row, *, name, host, instance_id):
        scope_id, server_id = row["scope_id"], row["server_id"]
        await self._check_target_names(
            connection, scope_id, server_id, name, instance_id
        )
        changed = (host, instance_id) != (row["host"], row["managed_instance"])
        if changed:
            await connection.execute(
                """UPDATE trend_gaps SET gap_end = last_failure_time
                   WHERE scope_id = ? AND server_id = ? AND gap_end IS NULL""",
                (scope_id, server_id),
            )
        cursor = await connection.execute(
            """UPDATE servers SET name = ?, host = ?, source_kind = ?, managed_instance = ?,
                   failed_count = CASE WHEN ? THEN 0 ELSE failed_count END
               WHERE scope_id = ? AND server_id = ? RETURNING *""",
            (
                name,
                host,
                "external" if instance_id is None else "managed",
                instance_id,
                changed,
                scope_id,
                server_id,
            ),
        )
        updated = await cursor.fetchone()
        await cursor.close()
        return _server_to_dict(updated)

    async def delete_server(
        self,
        scope_id: str,
        identifier: str,
        *,
        now: int | None = None,
    ) -> dict[str, Any] | None:
        """软删除（归档）服务器：停止采样与默认展示，保留 ID 与历史趋势/故障记录。"""
        deleted_at = int(now if now is not None else time.time())
        async with self._transaction() as connection:
            row = await self._get_server_row(connection, scope_id, identifier)
            if row is None:
                return None
            server_id = int(row["server_id"])
            cursor = await connection.execute(
                """
                UPDATE servers
                SET deleted_time = ?
                WHERE scope_id = ? AND server_id = ? AND deleted_time IS NULL
                """,
                (deleted_at, scope_id, server_id),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("删除服务器时记录数量异常")
            await connection.execute(
                """
                UPDATE trend_gaps
                SET gap_end = MAX(?, last_failure_time)
                WHERE scope_id = ? AND server_id = ? AND gap_end IS NULL
                """,
                (deleted_at, scope_id, server_id),
            )
            updated_row = await self._get_server_row(
                connection,
                scope_id,
                str(server_id),
                include_deleted=True,
            )
            if updated_row is None:
                raise RuntimeError("软删除服务器后无法读取记录")
            return _server_to_dict(updated_row)

    async def purge_server(
        self,
        scope_id: str,
        identifier: str,
    ) -> dict[str, Any] | None:
        """彻底删除（真删除）服务器并级联清除其全部趋势与故障历史，不回收 ID。"""
        normalized = str(identifier).strip()
        if not normalized:
            return None
        async with self._transaction() as connection:
            row: aiosqlite.Row | None = None
            if normalized.isascii() and normalized.isdecimal():
                cursor = await connection.execute(
                    "SELECT * FROM servers WHERE scope_id = ? AND server_id = ?",
                    (scope_id, normalized),
                )
                row = await cursor.fetchone()
            else:
                cursor = await connection.execute(
                    """
                    SELECT * FROM servers
                    WHERE scope_id = ? AND name = ? AND deleted_time IS NULL
                    """,
                    (scope_id, normalized),
                )
                row = await cursor.fetchone()
                if row is None:
                    cursor = await connection.execute(
                        """
                        SELECT * FROM servers
                        WHERE scope_id = ? AND name = ? AND deleted_time IS NOT NULL
                        ORDER BY server_id
                        """,
                        (scope_id, normalized),
                    )
                    archived_rows = await cursor.fetchall()
                    if len(archived_rows) > 1:
                        raise AmbiguousPurgeTargetError(
                            normalized,
                            [_server_to_dict(item) for item in archived_rows],
                        )
                    if len(archived_rows) == 1:
                        row = archived_rows[0]
            if row is None:
                return None
            server = _server_to_dict(row)
            cursor = await connection.execute(
                "DELETE FROM servers WHERE scope_id = ? AND server_id = ?",
                (scope_id, int(server["id"])),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("彻底删除服务器时记录数量异常")
        return server

    async def close_open_gaps_for_scopes(
        self,
        scope_ids: Iterable[str],
        *,
        timestamp: int | None = None,
    ) -> int:
        """暂停 scope 采样前关闭开放故障，避免恢复后形成虚假长故障。"""
        normalized_scope_ids = sorted(
            {str(scope_id) for scope_id in scope_ids if str(scope_id)}
        )
        if not normalized_scope_ids:
            return 0

        closed_at = int(timestamp if timestamp is not None else time.time())
        placeholders = ",".join("?" for _ in normalized_scope_ids)
        async with self._transaction() as connection:
            cursor = await connection.execute(
                f"""
                UPDATE trend_gaps
                SET gap_end = MAX(?, last_failure_time)
                WHERE scope_id IN ({placeholders}) AND gap_end IS NULL
                """,
                (closed_at, *normalized_scope_ids),
            )
            return max(0, int(cursor.rowcount))

    async def _record_failure_gap(
        self,
        connection: aiosqlite.Connection,
        *,
        scope_id: str,
        server_id: int,
        timestamp: int,
    ) -> None:
        cursor = await connection.execute(
            """
            SELECT gap_start, last_failure_time
            FROM trend_gaps
            WHERE scope_id = ? AND server_id = ? AND gap_end IS NULL
            """,
            (scope_id, server_id),
        )
        current = await cursor.fetchone()
        if current is not None:
            if int(timestamp) < int(current["last_failure_time"]):
                return
            await connection.execute(
                """
                UPDATE trend_gaps
                SET last_failure_time = ?, failure_count = failure_count + 1
                WHERE scope_id = ? AND server_id = ? AND gap_start = ?
                """,
                (timestamp, scope_id, server_id, int(current["gap_start"])),
            )
            return

        cursor = await connection.execute(
            """
            SELECT last_success_time
            FROM servers
            WHERE scope_id = ? AND server_id = ?
            """,
            (scope_id, server_id),
        )
        server = await cursor.fetchone()
        if server is None:
            return
        last_success = server["last_success_time"]
        if last_success is not None and int(last_success) >= int(timestamp):
            return
        await connection.execute(
            """
            INSERT INTO trend_gaps(
                scope_id, server_id, gap_start, gap_end,
                last_failure_time, failure_count
            ) VALUES(?, ?, ?, NULL, ?, 1)
            """,
            (scope_id, server_id, timestamp, timestamp),
        )

    async def _close_failure_gap(
        self,
        connection: aiosqlite.Connection,
        *,
        scope_id: str,
        server_id: int,
        timestamp: int,
    ) -> None:
        await connection.execute(
            """
            UPDATE trend_gaps
            SET gap_end = ?
            WHERE scope_id = ? AND server_id = ? AND gap_end IS NULL
              AND gap_start <= ? AND last_failure_time <= ?
            """,
            (timestamp, scope_id, server_id, timestamp, timestamp),
        )

    async def _upsert_bucket(
        self,
        connection: aiosqlite.Connection,
        *,
        scope_id: str,
        server_id: int,
        bucket_start_ts: int,
        resolution_minutes: int,
        max_online: int,
        min_online: int,
        sum_online: float,
        active_minutes: float,
        weight_minutes: int,
        sample_count: int = 1,
        stats_complete: int = 1,
    ) -> None:
        normalized_max = max(0, int(max_online))
        normalized_min = min(normalized_max, max(0, int(min_online)))
        normalized_weight = max(1, min(int(resolution_minutes), int(weight_minutes)))
        normalized_samples = max(1, int(sample_count))
        normalized_sum = max(0.0, float(sum_online))
        normalized_active = min(
            float(normalized_weight),
            max(0.0, float(active_minutes)),
        )
        normalized_complete = 1 if stats_complete else 0
        if resolution_minutes == ONE_MINUTE:
            await connection.execute(
                """
                INSERT INTO trend_points(
                    scope_id, server_id, bucket_start, bucket_minutes,
                    max_online, min_online, sum_online, active_minutes,
                    weight_minutes, sample_count, stats_complete
                ) VALUES(?, ?, ?, 1, ?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(
                    scope_id, server_id, bucket_start, bucket_minutes
                ) DO UPDATE SET
                    max_online = MAX(trend_points.max_online, excluded.max_online),
                    min_online = MIN(trend_points.min_online, excluded.min_online),
                    sum_online = (
                        trend_points.sum_online * trend_points.sample_count
                        + excluded.sum_online * excluded.sample_count
                    ) / (trend_points.sample_count + excluded.sample_count),
                    active_minutes = (
                        trend_points.active_minutes * trend_points.sample_count
                        + excluded.active_minutes * excluded.sample_count
                    ) / (trend_points.sample_count + excluded.sample_count),
                    weight_minutes = 1,
                    sample_count = trend_points.sample_count + excluded.sample_count,
                    stats_complete = MIN(
                        trend_points.stats_complete,
                        excluded.stats_complete
                    )
                """,
                (
                    scope_id,
                    int(server_id),
                    int(bucket_start_ts),
                    normalized_max,
                    normalized_min,
                    normalized_sum,
                    normalized_active,
                    normalized_samples,
                    normalized_complete,
                ),
            )
            return

        await connection.execute(
            """
            INSERT INTO trend_points(
                scope_id, server_id, bucket_start, bucket_minutes,
                max_online, min_online, sum_online, active_minutes,
                weight_minutes, sample_count, stats_complete
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(
                scope_id, server_id, bucket_start, bucket_minutes
            ) DO UPDATE SET
                max_online = MAX(trend_points.max_online, excluded.max_online),
                min_online = MIN(trend_points.min_online, excluded.min_online),
                sum_online = CASE
                    WHEN trend_points.weight_minutes + excluded.weight_minutes
                        <= trend_points.bucket_minutes
                    THEN trend_points.sum_online + excluded.sum_online
                    ELSE (trend_points.sum_online + excluded.sum_online)
                        * trend_points.bucket_minutes
                        / (trend_points.weight_minutes + excluded.weight_minutes)
                END,
                active_minutes = CASE
                    WHEN trend_points.weight_minutes + excluded.weight_minutes
                        <= trend_points.bucket_minutes
                    THEN trend_points.active_minutes + excluded.active_minutes
                    ELSE (trend_points.active_minutes + excluded.active_minutes)
                        * trend_points.bucket_minutes
                        / (trend_points.weight_minutes + excluded.weight_minutes)
                END,
                weight_minutes = MIN(
                    trend_points.bucket_minutes,
                    trend_points.weight_minutes + excluded.weight_minutes
                ),
                sample_count = trend_points.sample_count + excluded.sample_count,
                stats_complete = MIN(
                    trend_points.stats_complete,
                    excluded.stats_complete
                )
            """,
            (
                scope_id,
                int(server_id),
                int(bucket_start_ts),
                int(resolution_minutes),
                normalized_max,
                normalized_min,
                normalized_sum,
                normalized_active,
                normalized_weight,
                normalized_samples,
                normalized_complete,
            ),
        )

    async def _upsert_point(
        self,
        connection: aiosqlite.Connection,
        *,
        scope_id: str,
        server_id: int,
        timestamp: int,
        count: int,
        resolution_minutes: int = ONE_MINUTE,
        sample_count: int = 1,
    ) -> None:
        start = bucket_start(timestamp, resolution_minutes)
        normalized_count = max(0, int(count))
        await self._upsert_bucket(
            connection,
            scope_id=scope_id,
            server_id=int(server_id),
            bucket_start_ts=start,
            resolution_minutes=resolution_minutes,
            max_online=normalized_count,
            min_online=normalized_count,
            sum_online=float(normalized_count),
            active_minutes=1.0 if normalized_count > 0 else 0.0,
            weight_minutes=1,
            sample_count=sample_count,
            stats_complete=1,
        )

    async def record_online_sample(
        self,
        scope_id: str,
        server_id: int,
        online_count: int,
        *,
        timestamp: int | None = None,
        expected_source: SampleSource | None = None,
        perf: ServerPerfSample | None = None,
    ) -> SampleWrite:
        if online_count < 0:
            raise ValueError("在线人数不能为负数")
        return await self._record_result(
            scope_id, server_id, online_count, timestamp, expected_source, perf
        )

    async def record_failure(
        self,
        scope_id: str,
        server_id: int,
        *,
        timestamp: int | None = None,
        expected_source: SampleSource | None = None,
    ) -> SampleWrite:
        return await self._record_result(
            scope_id, server_id, None, timestamp, expected_source
        )

    async def _record_result(
        self, scope_id, server_id, online_count, timestamp, expected_source, perf=None
    ):
        timestamp = int(time.time()) if timestamp is None else timestamp
        async with self._transaction() as connection:
            cursor = await connection.execute(
                """SELECT source_kind, host, managed_instance FROM servers
                   WHERE scope_id = ? AND server_id = ? AND deleted_time IS NULL""",
                (scope_id, server_id),
            )
            row = await cursor.fetchone()
            if (
                row is None
                or expected_source is not None
                and tuple(row) != expected_source
            ):
                return SampleWrite(False)
            if online_count is None:
                await connection.execute(
                    """UPDATE servers SET last_failed_time = MAX(COALESCE(last_failed_time, ?), ?),
                           failed_count = failed_count + 1
                       WHERE scope_id = ? AND server_id = ?
                       AND (last_success_time IS NULL OR last_success_time <= ?)""",
                    (timestamp, timestamp, scope_id, server_id, timestamp),
                )
                await self._record_failure_gap(
                    connection,
                    scope_id=scope_id,
                    server_id=server_id,
                    timestamp=timestamp,
                )
            else:
                await connection.execute(
                    """UPDATE servers SET last_success_time = MAX(COALESCE(last_success_time, ?), ?),
                           failed_count = CASE WHEN last_failed_time > ? THEN failed_count ELSE 0 END
                       WHERE scope_id = ? AND server_id = ?""",
                    (timestamp, timestamp, timestamp, scope_id, server_id),
                )
                await self._close_failure_gap(
                    connection,
                    scope_id=scope_id,
                    server_id=server_id,
                    timestamp=timestamp,
                )
                await self._upsert_point(
                    connection,
                    scope_id=scope_id,
                    server_id=server_id,
                    timestamp=timestamp,
                    count=online_count,
                )
                if perf is not None:
                    averages = ", ".join(
                        f"{col} = perf_points.{col} + (excluded.{col} - perf_points.{col})"
                        " / (perf_points.sample_count + 1)"
                        for col in _PERF_AVERAGES
                    )
                    cpu = []
                    for kind in _PERF_CPU:
                        mean = getattr(perf, f"{kind}_cpu_mean")
                        present = int(mean is not None)
                        cpu.extend(
                            (
                                mean,
                                getattr(perf, f"{kind}_cpu_max_10s"),
                                present,
                                present,
                            )
                        )
                    await connection.execute(
                        f"""
                        INSERT INTO perf_points(
                            scope_id, server_id, bucket_start, bucket_minutes, {", ".join(_PERF_COLUMNS)}
                        ) VALUES (?, ?, ?, 1, {", ".join("?" for _ in _PERF_COLUMNS)})
                        ON CONFLICT(scope_id, server_id, bucket_start, bucket_minutes)
                        DO UPDATE SET {averages}, weight_minutes = 1, {_PERF_MERGE_EXTREMES},
                            {_PERF_CPU_MERGE_MINUTE}
                        """,
                        (
                            scope_id,
                            server_id,
                            bucket_start(timestamp, ONE_MINUTE),
                            *(
                                getattr(perf, field)
                                for field in _PERF_AVERAGES.values()
                            ),
                            *(
                                getattr(perf, field)
                                for _, field in _PERF_EXTREMES.values()
                            ),
                            perf.heap_max_bytes,
                            *cpu,
                        ),
                    )
            return SampleWrite(True)

    async def compact(self) -> dict[str, dict[str, int]]:
        """Checkpoint and vacuum on the managed connection, outside any transaction."""

        def size():
            wal = self.path.with_name(self.path.name + "-wal")
            try:
                wal_bytes = wal.stat().st_size
            except FileNotFoundError:
                wal_bytes = 0
            return {"bytes": self.path.stat().st_size + wal_bytes}

        async with self._db_lock:
            before = await asyncio.to_thread(size)
            for statement in (
                "PRAGMA wal_checkpoint(TRUNCATE)",
                "VACUUM",
                "PRAGMA wal_checkpoint(TRUNCATE)",
            ):
                async with self.connection.execute(statement) as cursor:
                    if statement != "VACUUM" and (await cursor.fetchone())[0]:
                        raise RuntimeError("趋势数据库 WAL checkpoint 被其他连接占用")
            return {"before": before, "after": await asyncio.to_thread(size)}

    async def _rollup(
        self,
        connection: aiosqlite.Connection,
        *,
        source_minutes: Sequence[int],
        target_minutes: int,
        before: int,
    ) -> None:
        placeholders = ",".join("?" for _ in source_minutes)
        target_seconds = target_minutes * 60
        await connection.execute(
            f"""
            INSERT INTO trend_points(
                scope_id, server_id, bucket_start, bucket_minutes,
                max_online, min_online, sum_online, active_minutes,
                weight_minutes, sample_count, stats_complete
            )
            SELECT
                scope_id,
                server_id,
                target_start,
                target_minutes,
                max_online,
                min_online,
                CASE
                    WHEN weight_minutes <= target_minutes THEN sum_online
                    ELSE sum_online * target_minutes / weight_minutes
                END,
                CASE
                    WHEN weight_minutes <= target_minutes THEN active_minutes
                    ELSE active_minutes * target_minutes / weight_minutes
                END,
                MIN(target_minutes, weight_minutes),
                sample_count,
                stats_complete
            FROM (
                SELECT
                    scope_id,
                    server_id,
                    bucket_start - ((bucket_start % ? + ?) % ?) AS target_start,
                    ? AS target_minutes,
                    MAX(max_online) AS max_online,
                    MIN(min_online) AS min_online,
                    SUM(sum_online) AS sum_online,
                    SUM(active_minutes) AS active_minutes,
                    SUM(weight_minutes) AS weight_minutes,
                    SUM(sample_count) AS sample_count,
                    MIN(stats_complete) AS stats_complete
                FROM trend_points
                WHERE bucket_minutes IN ({placeholders}) AND bucket_start < ?
                GROUP BY scope_id, server_id, target_start
            )
            WHERE true
            ON CONFLICT(
                scope_id, server_id, bucket_start, bucket_minutes
            ) DO UPDATE SET
                max_online = MAX(trend_points.max_online, excluded.max_online),
                min_online = MIN(trend_points.min_online, excluded.min_online),
                sum_online = CASE
                    WHEN trend_points.weight_minutes + excluded.weight_minutes
                        <= trend_points.bucket_minutes
                    THEN trend_points.sum_online + excluded.sum_online
                    ELSE (trend_points.sum_online + excluded.sum_online)
                        * trend_points.bucket_minutes
                        / (trend_points.weight_minutes + excluded.weight_minutes)
                END,
                active_minutes = CASE
                    WHEN trend_points.weight_minutes + excluded.weight_minutes
                        <= trend_points.bucket_minutes
                    THEN trend_points.active_minutes + excluded.active_minutes
                    ELSE (trend_points.active_minutes + excluded.active_minutes)
                        * trend_points.bucket_minutes
                        / (trend_points.weight_minutes + excluded.weight_minutes)
                END,
                weight_minutes = MIN(
                    trend_points.bucket_minutes,
                    trend_points.weight_minutes + excluded.weight_minutes
                ),
                sample_count = trend_points.sample_count + excluded.sample_count,
                stats_complete = MIN(
                    trend_points.stats_complete,
                    excluded.stats_complete
                )
            """,
            (
                target_seconds,
                target_seconds,
                target_seconds,
                target_minutes,
                *source_minutes,
                before,
            ),
        )
        await connection.execute(
            f"""
            DELETE FROM trend_points
            WHERE bucket_minutes IN ({placeholders}) AND bucket_start < ?
            """,
            (*source_minutes, before),
        )
        sums = ", ".join(f"SUM({col}) AS {col}" for col in _PERF_AVERAGES)
        extremes = ", ".join(
            f"{operation}({col}) AS {col}"
            for col, (operation, _) in _PERF_EXTREMES.items()
        )
        scaled = ", ".join(
            f"{col} * (MIN(target_minutes, weight_minutes) * 1.0 / weight_minutes)"
            for col in _PERF_AVERAGES
        )
        merged = ", ".join(
            f"{col} = (perf_points.{col} + excluded.{col})"
            " * (MIN(perf_points.bucket_minutes, perf_points.weight_minutes + excluded.weight_minutes)"
            " * 1.0 / (perf_points.weight_minutes + excluded.weight_minutes))"
            for col in _PERF_AVERAGES
        )
        cpu_totals = ", ".join(
            f"SUM(COALESCE({total}, 0)) AS {total}, MAX({peak}) AS {peak}, "
            f"SUM({weight}) AS {weight}, SUM({count}) AS {count}"
            for total, peak, weight, count in _PERF_CPU.values()
        )
        cpu_scaled = ", ".join(
            f"CASE WHEN {weight} > 0 THEN {total} * (MIN(target_minutes, {weight}) * 1.0 / {weight}) END, "
            f"{peak}, MIN(target_minutes, {weight}), {count}"
            for total, peak, weight, count in _PERF_CPU.values()
        )
        cpu_merged = []
        for total, _, weight, count in _PERF_CPU.values():
            total_weight = f"(perf_points.{weight} + excluded.{weight})"
            capped_weight = f"MIN(perf_points.bucket_minutes, {total_weight})"
            cpu_merged.append(
                f"""{total} = CASE
                    WHEN {total_weight} > 0
                    THEN (COALESCE(perf_points.{total}, 0) + COALESCE(excluded.{total}, 0))
                        * ({capped_weight} * 1.0 / {total_weight})
                END,
                {weight} = {capped_weight},
                {count} = perf_points.{count} + excluded.{count}"""
            )
        await connection.execute(
            f"""
            INSERT INTO perf_points(
                scope_id, server_id, bucket_start, bucket_minutes,
                {", ".join(_PERF_COLUMNS)}, weight_minutes, sample_count
            )
            SELECT scope_id, server_id, target_start, target_minutes,
                {scaled}, {", ".join(_PERF_EXTREMES)}, heap_max_bytes, {cpu_scaled},
                MIN(target_minutes, weight_minutes), sample_count
            FROM (
                SELECT scope_id, server_id,
                    bucket_start - ((bucket_start % ? + ?) % ?) AS target_start,
                    ? AS target_minutes, {sums}, {extremes}, {cpu_totals},
                    MAX(heap_max_bytes) AS heap_max_bytes,
                    SUM(weight_minutes) AS weight_minutes, SUM(sample_count) AS sample_count
                FROM perf_points
                WHERE bucket_minutes IN ({placeholders}) AND bucket_start < ?
                GROUP BY scope_id, server_id, target_start
            )
            WHERE true
            ON CONFLICT(scope_id, server_id, bucket_start, bucket_minutes)
            DO UPDATE SET {merged}, {_PERF_MERGE_EXTREMES}, {", ".join(cpu_merged)},
                weight_minutes = MIN(
                    perf_points.bucket_minutes, perf_points.weight_minutes + excluded.weight_minutes
                )
            """,
            (
                target_seconds,
                target_seconds,
                target_seconds,
                target_minutes,
                *source_minutes,
                before,
            ),
        )
        await connection.execute(
            f"DELETE FROM perf_points WHERE bucket_minutes IN ({placeholders}) AND bucket_start < ?",
            (*source_minutes, before),
        )

    async def rollup(self, *, now: int | None = None) -> None:
        timestamp = int(now if now is not None else time.time())
        five_cutoff = bucket_start(timestamp - WEEK_SECONDS, FIVE_MINUTES)
        thirty_cutoff = bucket_start(timestamp - MONTH_SECONDS, THIRTY_MINUTES)
        async with self._transaction() as connection:
            await self._rollup(
                connection,
                source_minutes=(ONE_MINUTE,),
                target_minutes=FIVE_MINUTES,
                before=five_cutoff,
            )
            await self._rollup(
                connection,
                source_minutes=(
                    ONE_MINUTE,
                    FIVE_MINUTES,
                    TEN_MINUTES,
                    FIFTEEN_MINUTES,
                ),
                target_minutes=THIRTY_MINUTES,
                before=thirty_cutoff,
            )
            await connection.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES('last_compaction_at', ?)",
                (str(timestamp),),
            )
        async with self._db_lock:
            if self._connection is not None:
                await self._connection.execute("PRAGMA optimize")

    async def get_meta(self, key: str) -> str | None:
        async with self._db_lock:
            cursor = await self.connection.execute(
                "SELECT value FROM meta WHERE key = ?",
                (key,),
            )
            row = await cursor.fetchone()
        return row["value"] if row is not None else None

    async def get_perf_points(
        self, scope_id: str, server_id: int | str, start_time: int, end_time: int
    ) -> list[PerfPoint]:
        averages = ", ".join(
            f"{col} / weight_minutes AS {field}"
            for col, field in _PERF_AVERAGES.items()
            if col != "slow_ticks"
        )
        extremes = ", ".join(
            f"{col} AS {field}" for col, (_, field) in _PERF_EXTREMES.items()
        )
        cpu = ", ".join(
            f"CASE WHEN {weight} > 0 THEN {total} / {weight} END AS {kind}_cpu_mean, "
            f"{peak} AS {kind}_cpu_max_10s"
            for kind, (total, peak, weight, _) in _PERF_CPU.items()
        )
        async with self._db_lock:
            cursor = await self.connection.execute(
                f"""
                SELECT bucket_start AS timestamp, bucket_minutes AS resolution_minutes,
                    weight_minutes, sample_count, {averages}, slow_ticks, {extremes},
                    heap_max_bytes, {cpu}
                FROM perf_points
                WHERE scope_id = ? AND server_id = ? AND bucket_start BETWEEN ? AND ?
                ORDER BY bucket_start, bucket_minutes
                """,
                (scope_id, int(server_id), start_time, end_time),
            )
            return [PerfPoint(**row) for row in await cursor.fetchall()]

    async def get_trend_points(
        self,
        scope_id: str,
        server_id: int | str,
        start_time: int,
        end_time: int,
        *,
        margin_seconds: int = 60 * 60,
        interval_seconds: int | None = None,
        timezone_offset_seconds: int = SHANGHAI_OFFSET_SECONDS,
    ) -> list[TrendPoint]:
        if interval_seconds is not None and int(interval_seconds) < 60:
            raise ValueError("趋势聚合间隔不能小于 60 秒")

        async with self._db_lock:
            if interval_seconds is None:
                cursor = await self.connection.execute(
                    """
                    SELECT
                        bucket_start + bucket_minutes * 30 AS point_timestamp,
                        bucket_minutes,
                        max_online,
                        min_online,
                        sum_online,
                        active_minutes,
                        weight_minutes,
                        sample_count,
                        stats_complete
                    FROM trend_points
                    WHERE scope_id = ? AND server_id = ?
                      AND bucket_start >= ? AND bucket_start <= ?
                    ORDER BY bucket_start, bucket_minutes
                    """,
                    (
                        scope_id,
                        int(server_id),
                        int(start_time) - max(0, int(margin_seconds)),
                        int(end_time) + max(0, int(margin_seconds)),
                    ),
                )
            else:
                interval = int(interval_seconds)
                offset = int(timezone_offset_seconds)
                cursor = await self.connection.execute(
                    """
                    WITH source AS (
                        SELECT
                            bucket_start + bucket_minutes * 30 AS midpoint,
                            bucket_minutes,
                            max_online,
                            min_online,
                            sum_online,
                            active_minutes,
                            weight_minutes,
                            sample_count,
                            stats_complete
                        FROM trend_points
                        WHERE scope_id = ? AND server_id = ?
                          AND bucket_start >= ?
                          AND bucket_start <= ?
                          AND bucket_start + bucket_minutes * 60 >= ?
                    ), aggregated AS (
                        SELECT
                            ((midpoint + ?) - ((((midpoint + ?) % ?) + ?) % ?)) - ?
                                AS display_start,
                            MAX(bucket_minutes) AS source_minutes,
                            MAX(max_online) AS max_online,
                            MIN(min_online) AS min_online,
                            SUM(sum_online) AS sum_online,
                            SUM(active_minutes) AS active_minutes,
                            SUM(weight_minutes) AS weight_minutes,
                            SUM(sample_count) AS sample_count,
                            MIN(stats_complete) AS stats_complete
                        FROM source
                        GROUP BY display_start
                    )
                    SELECT
                        display_start + ? AS point_timestamp,
                        source_minutes AS bucket_minutes,
                        max_online,
                        min_online,
                        sum_online,
                        active_minutes,
                        weight_minutes,
                        sample_count,
                        stats_complete
                    FROM aggregated
                    ORDER BY display_start
                    """,
                    (
                        scope_id,
                        int(server_id),
                        int(start_time) - SIXTY_MINUTES * 60,
                        int(end_time),
                        int(start_time),
                        offset,
                        offset,
                        interval,
                        interval,
                        interval,
                        offset,
                        interval // 2,
                    ),
                )
            rows = await cursor.fetchall()
        display_minutes = (
            (int(interval_seconds) + 59) // 60 if interval_seconds is not None else 0
        )
        points: list[TrendPoint] = []
        for row in rows:
            complete = bool(int(row["stats_complete"]))
            weight = max(1, int(row["weight_minutes"]))
            avg_count = float(row["sum_online"]) / weight if complete else None
            active_minutes = (
                min(float(weight), max(0.0, float(row["active_minutes"])))
                if complete
                else None
            )
            points.append(
                TrendPoint(
                    timestamp=int(row["point_timestamp"]),
                    count=int(row["max_online"]),
                    resolution_minutes=max(
                        display_minutes,
                        int(row["bucket_minutes"]),
                    ),
                    sample_count=int(row["sample_count"]),
                    min_count=int(row["min_online"]) if complete else None,
                    avg_count=avg_count,
                    active_minutes=active_minutes,
                    weight_minutes=weight,
                    stats_complete=complete,
                )
            )
        return points

    async def get_trend_gaps(
        self,
        scope_id: str,
        server_id: int | str,
        start_time: int,
        end_time: int,
    ) -> list[TrendGap]:
        async with self._db_lock:
            cursor = await self.connection.execute(
                """
                SELECT gap_start, gap_end, failure_count
                FROM trend_gaps
                WHERE scope_id = ? AND server_id = ?
                  AND gap_start < ?
                  AND (gap_end IS NULL OR gap_end > ?)
                ORDER BY gap_start
                """,
                (scope_id, int(server_id), int(end_time), int(start_time)),
            )
            rows = await cursor.fetchall()
        return [
            TrendGap(
                start_time=int(row["gap_start"]),
                end_time=(int(row["gap_end"]) if row["gap_end"] is not None else None),
                failure_count=int(row["failure_count"]),
            )
            for row in rows
        ]

    async def cleanup_stale_servers(
        self,
        scope_id: str,
        *,
        now: int | None = None,
        days: int = AUTO_CLEANUP_DAYS,
    ) -> list[dict[str, Any]]:
        timestamp = int(now if now is not None else time.time())
        cutoff = timestamp - int(days) * DAY_SECONDS
        async with self._transaction() as connection:
            cursor = await connection.execute(
                """
                SELECT s.*,
                    MAX(
                        COALESCE(s.last_success_time, 0),
                        COALESCE((
                            SELECT MAX(t.bucket_start)
                            FROM trend_points t
                            WHERE t.scope_id = s.scope_id
                              AND t.server_id = s.server_id
                        ), 0)
                    ) AS effective_last_success
                FROM servers s
                WHERE s.scope_id = ? AND s.deleted_time IS NULL AND s.source_kind = 'external'
                """,
                (scope_id,),
            )
            rows = await cursor.fetchall()
            stale = [row for row in rows if int(row["effective_last_success"]) < cutoff]
            cleaned: list[dict[str, Any]] = []
            for row in stale:
                server_id = int(row["server_id"])
                await connection.execute(
                    """
                    UPDATE servers
                    SET deleted_time = ?
                    WHERE scope_id = ? AND server_id = ? AND deleted_time IS NULL
                    """,
                    (timestamp, scope_id, server_id),
                )
                await connection.execute(
                    """
                    UPDATE trend_gaps
                    SET gap_end = MAX(?, last_failure_time)
                    WHERE scope_id = ? AND server_id = ? AND gap_end IS NULL
                    """,
                    (timestamp, scope_id, server_id),
                )
                entry = _server_to_dict(row)
                entry["deleted_time"] = timestamp
                cleaned.append(entry)
            if stale:
                await connection.execute(
                    "UPDATE scopes SET last_cleanup = ? WHERE scope_id = ?",
                    (timestamp, scope_id),
                )

        return cleaned
