"""Trend database schema definitions."""

SCHEMA_VERSION = 10

SERVERS_SCHEMA = """
    CREATE TABLE IF NOT EXISTS servers (
        scope_id TEXT NOT NULL,
        server_id INTEGER NOT NULL CHECK (server_id > 0),
        name TEXT NOT NULL CHECK (length(trim(name)) > 0),
        host TEXT NOT NULL DEFAULT '',
        source_kind TEXT NOT NULL DEFAULT 'external'
            CHECK (source_kind IN ('external', 'managed')),
        managed_instance TEXT,
        created_time INTEGER NOT NULL,
        last_success_time INTEGER,
        last_failed_time INTEGER,
        failed_count INTEGER NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
        deleted_time INTEGER,
        CHECK (
            (source_kind = 'external' AND managed_instance IS NULL
             AND host IS NOT NULL AND length(trim(host)) > 0)
            OR
            (source_kind = 'managed' AND managed_instance IS NOT NULL
             AND length(trim(managed_instance)) > 0 AND host IS NOT NULL)
        ),
        PRIMARY KEY (scope_id, server_id),
        FOREIGN KEY (scope_id) REFERENCES scopes(scope_id) ON DELETE CASCADE
    ) WITHOUT ROWID
"""

SERVER_INDEX_STATEMENTS = (
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_servers_active_scope_name
    ON servers(scope_id, name COLLATE NOCASE)
    WHERE deleted_time IS NULL
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_servers_active_scope_host
    ON servers(scope_id, host COLLATE NOCASE)
    WHERE deleted_time IS NULL AND length(trim(host)) > 0
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_servers_active_scope_managed
    ON servers(scope_id, managed_instance)
    WHERE deleted_time IS NULL AND managed_instance IS NOT NULL
    """,
)

CPU_KINDS = ("process", "system")
PERF_CPU_DEFINITIONS = tuple(
    definition
    for kind in CPU_KINDS
    for definition in (
        f"sum_{kind}_cpu REAL CHECK (sum_{kind}_cpu IS NULL OR sum_{kind}_cpu >= 0)",
        f"max_{kind}_cpu REAL CHECK (max_{kind}_cpu IS NULL OR max_{kind}_cpu >= 0)",
        f"{kind}_cpu_weight_minutes INTEGER NOT NULL DEFAULT 0 CHECK ({kind}_cpu_weight_minutes >= 0)",
        f"{kind}_cpu_sample_count INTEGER NOT NULL DEFAULT 0 CHECK ({kind}_cpu_sample_count >= 0)",
    )
)

PERF_POINTS_SCHEMA = f"""
    CREATE TABLE IF NOT EXISTS perf_points (
        scope_id TEXT NOT NULL,
        server_id INTEGER NOT NULL,
        bucket_start INTEGER NOT NULL,
        bucket_minutes INTEGER NOT NULL CHECK (bucket_minutes IN (1, 5, 10, 15, 30, 60)),
        sum_tps REAL NOT NULL CHECK (sum_tps >= 0),
        min_tps_10s REAL NOT NULL CHECK (min_tps_10s >= 0),
        sum_mspt REAL NOT NULL CHECK (sum_mspt >= 0),
        max_mspt_10s REAL NOT NULL CHECK (max_mspt_10s >= 0),
        max_mspt_tick REAL NOT NULL CHECK (max_mspt_tick >= 0),
        slow_ticks REAL NOT NULL DEFAULT 0 CHECK (slow_ticks >= 0),
        sum_loaded_chunks REAL NOT NULL CHECK (sum_loaded_chunks >= 0),
        max_loaded_chunks INTEGER NOT NULL CHECK (max_loaded_chunks >= 0),
        max_forced_chunks INTEGER NOT NULL CHECK (max_forced_chunks >= 0),
        sum_heap_used_bytes REAL NOT NULL CHECK (sum_heap_used_bytes >= 0),
        max_heap_used_bytes INTEGER NOT NULL CHECK (max_heap_used_bytes >= 0),
        heap_max_bytes INTEGER CHECK (heap_max_bytes IS NULL OR heap_max_bytes >= 0),
        weight_minutes INTEGER NOT NULL DEFAULT 1 CHECK (weight_minutes > 0),
        sample_count INTEGER NOT NULL DEFAULT 1 CHECK (sample_count > 0),
        {", ".join(PERF_CPU_DEFINITIONS)},
        PRIMARY KEY (scope_id, server_id, bucket_start, bucket_minutes),
        FOREIGN KEY (scope_id, server_id)
            REFERENCES servers(scope_id, server_id) ON DELETE CASCADE
    ) WITHOUT ROWID
"""

PERF_INDEX_STATEMENTS = (
    """
    CREATE INDEX IF NOT EXISTS idx_perf_rollup
    ON perf_points(bucket_minutes, bucket_start, scope_id, server_id)
    """,
)
