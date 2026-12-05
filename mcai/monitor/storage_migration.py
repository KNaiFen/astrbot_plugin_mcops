from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class DatabaseMigrationError(ValueError):
    """无法读取或迁移趋势数据库。"""


@dataclass(frozen=True)
class DatabaseCopyResult:
    status: str
    source_path: Path
    target_path: Path
    schema_version: int | None
    copied_bytes: int


def open_readonly_sqlite(db_path: Path) -> sqlite3.Connection:
    db_path = db_path.resolve()
    has_sidecars = any(
        db_path.with_name(db_path.name + suffix).exists()
        for suffix in ("-wal", "-shm", "-journal")
    )
    options = "mode=ro" if has_sidecars else "mode=ro&immutable=1"
    return sqlite3.connect(f"{db_path.as_uri()}?{options}", uri=True)


def read_schema_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    if row is None or not isinstance(row[0], str) or not row[0].isdecimal():
        raise DatabaseMigrationError("数据库缺少合法的 schema_version")
    try:
        version = int(row[0])
    except ValueError as exc:
        raise DatabaseMigrationError("数据库缺少合法的 schema_version") from exc
    if version <= 0:
        raise DatabaseMigrationError("数据库缺少合法的 schema_version")
    return version


def check_quick(connection: sqlite3.Connection) -> None:
    if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise DatabaseMigrationError("数据库未通过 SQLite quick_check")


def inspect_trend_database(db_path: Path | str) -> dict[str, Any]:
    path = Path(db_path).resolve()
    try:
        database_bytes = path.stat().st_size
    except FileNotFoundError:
        return {
            "exists": False,
            "bytes": 0,
            "database_bytes": 0,
            "wal_bytes": 0,
            "files": 0,
            "reclaimable_bytes": 0,
            "schema_version": None,
            "scope_count": 0,
            "active_server_count": 0,
            "deleted_server_count": 0,
            "trend_point_count": 0,
            "trend_gap_count": 0,
            "perf_point_count": 0,
            "complete": True,
        }

    try:
        wal_bytes = path.with_name(path.name + "-wal").stat().st_size
        files = 2
    except FileNotFoundError:
        wal_bytes = 0
        files = 1
    with closing(open_readonly_sqlite(path)) as conn:
        conn.execute("BEGIN")
        schema_version = read_schema_version(conn)
        free_pages = conn.execute("PRAGMA freelist_count").fetchone()[0]
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        scope_count = conn.execute("SELECT count(*) FROM scopes").fetchone()[0]
        active, deleted = conn.execute(
            "SELECT count(*) - count(deleted_time), count(deleted_time) FROM servers"
        ).fetchone()
        points = conn.execute("SELECT count(*) FROM trend_points").fetchone()[0]
        gaps = conn.execute("SELECT count(*) FROM trend_gaps").fetchone()[0]
        perf_points = (
            conn.execute("SELECT count(*) FROM perf_points").fetchone()[0]
            if schema_version >= 9
            else 0
        )
    return {
        "exists": True,
        "bytes": database_bytes + wal_bytes,
        "database_bytes": database_bytes,
        "wal_bytes": wal_bytes,
        "files": files,
        "reclaimable_bytes": free_pages * page_size,
        "schema_version": schema_version,
        "scope_count": scope_count,
        "active_server_count": active,
        "deleted_server_count": deleted,
        "trend_point_count": points,
        "trend_gap_count": gaps,
        "perf_point_count": perf_points,
        "complete": True,
    }


def export_database_manifest(db_path: Path | str) -> dict[str, Any]:
    with closing(open_readonly_sqlite(Path(db_path))) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN")
        version = read_schema_version(conn)
        fields = ", source_kind, managed_instance" if version >= 8 else ""
        return {
            "schema_version": version,
            "scopes": [
                dict(row)
                for row in conn.execute(
                    "SELECT scope_id, next_id, last_cleanup FROM scopes ORDER BY scope_id"
                )
            ],
            "servers": [
                dict(row)
                for row in conn.execute(
                    f"""SELECT scope_id, server_id AS id, name, host, created_time,
                              deleted_time, last_success_time, last_failed_time, failed_count{fields}
                       FROM servers ORDER BY scope_id, server_id"""
                )
            ],
        }


def copy_database_atomically(
    source_db_path: Path | str, target_db_path: Path | str, *, overwrite: bool = False
) -> DatabaseCopyResult:
    source, target = Path(source_db_path), Path(target_db_path)
    if not source.exists():
        return DatabaseCopyResult("source_missing", source, target, None, 0)
    existing = DatabaseCopyResult("already_exists", source, target, None, 0)
    if not overwrite and target.exists():
        return existing
    if source.resolve() == target.resolve():
        raise DatabaseMigrationError("目标不能是源数据库")

    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.migrating-{uuid.uuid4().hex}.tmp")
    try:
        with (
            closing(open_readonly_sqlite(source)) as src,
            closing(sqlite3.connect(temp)) as dst,
        ):
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")
            if dst.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise DatabaseMigrationError("迁移副本未通过 SQLite 完整性检查")
            if dst.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise DatabaseMigrationError("迁移副本未通过 SQLite 外键检查")
            schema_version = read_schema_version(dst)
        copied_bytes = temp.stat().st_size
        if any(
            target.with_name(target.name + suffix).exists()
            for suffix in ("-wal", "-shm", "-journal")
        ):
            if not overwrite and target.exists():
                return existing
            raise DatabaseMigrationError("请先关闭目标数据库并处理其日志文件")
        if overwrite:
            os.replace(temp, target)
        else:
            try:
                os.link(temp, target)
            except FileExistsError:
                return existing
        return DatabaseCopyResult(
            "copied", source, target, schema_version, copied_bytes
        )
    except sqlite3.Error as exc:
        raise DatabaseMigrationError("无法备份或校验 SQLite 趋势数据库") from exc
    finally:
        temp.unlink(missing_ok=True)
        for suffix in ("-wal", "-shm", "-journal"):
            temp.with_name(temp.name + suffix).unlink(missing_ok=True)
