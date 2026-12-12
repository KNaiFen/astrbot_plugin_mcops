import codecs
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import re
import tempfile
import zlib
from collections import deque
from contextlib import closing
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath, PureWindowsPath
from zipfile import BadZipFile

from jsonschema import ValidationError, validate

from .evidence import json_size
from .paths import resolve_file
from .text_files import BOMS, patch_text
from .tool_schemas import QUERY_TOOLS
from .workspace_jar import (
    MIB,
    binary_entry,
    class_names,
    class_symbols,
    find_entry,
    is_text,
    open_jar,
    search_jar,
)

MAX_FIND_FILES = 10_000
IGNORED_SCAN_DIRS = frozenset(
    {
        ".git",
        ".mcai-probe",
        "backups",
        "backup",
        "logs",
        "libraries",
        "mods",
        "plugins",
        "bluemap",
        "dynmap",
        "pl3xmap",
        "squaremap",
        "simplebackups",
        "ftbbackups",
        "worldbackups",
        "crash-reports",
        "cache",
        ".cache",
    }
)

SENSITIVE_EXACT_NAMES = frozenset(
    {
        "banned-ips.json",
        "banned-ips.txt",
        ".env",
        "authorized_keys",
        "known_hosts",
    }
)
SENSITIVE_SUFFIXES = frozenset(
    {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".kdbx", ".ppk"}
)
SENSITIVE_NAME_RE = re.compile(
    r"^(?:\.env\..+|banned-ips.*|id_rsa.*|id_ed25519.*|id_ecdsa.*"
    r"|(?:.*[._-])?(?:secret|secrets|credential|credentials|password|passwords|passwd)(?:[._-].*)?)$",
    re.I,
)
PRIVATE_KEY_LABEL = r"(?:[A-Z0-9]+[ -])*PRIVATE KEY(?: BLOCK)?"
PRIVATE_KEY_RE = re.compile(
    rf"-{{4,5}}\s*BEGIN (?P<label>{PRIVATE_KEY_LABEL})\s*-{{4,5}}"
    r".*?(?:-{4,5}\s*END (?P=label)\s*-{4,5}|\Z)",
    re.I | re.S,
)
PRIVATE_KEY_MARKER_RE = re.compile(
    rf"-{{4,5}}\s*(BEGIN|END) {PRIVATE_KEY_LABEL}\s*-{{4,5}}", re.I
)

LOG_HEADER = re.compile(
    r"^(?P<bracket>\[)?(?:(?P<iso>\d{4}-\d\d-\d\d)[ T]|"
    r"(?P<day>\d{2})(?P<month>1[0-2]|0?[1-9])月(?P<year>\d{4}) )?"
    r"(?P<time>\d\d:\d\d:\d\d(?:[.,]\d+)?)"
    r"(?(bracket)(?=\])|(?=\s|$))"
)
NUMBER = r"-?\d+(?:\.\d+)?"
COORD_SEP = r"(?:\s*,\s*|\s+)"
LOG_TIME_UNIT = r"(?:ms|ns|ticks?|s)\b(?![ \t]*=)"
LOG_JITTER = re.compile(
    r"(?P<fixed>\b(?:error(?:[_ -]?code)?|exit[_ -]?code|code|errno|status|port)\s*(?:[=:]\s*|\s+)"
    r"(?:0x[0-9a-f]+|\d+)\b)"
    rf"|(?P<coords>\bx\s*=\s*{NUMBER}{COORD_SEP}y\s*=\s*{NUMBER}{COORD_SEP}z\s*=\s*{NUMBER}\b"
    rf"|\(\s*{NUMBER}\s*,\s*{NUMBER}\s*,\s*{NUMBER}\s*\))"
    rf"|(?P<metric>\b(?:server_tick|tick|gap_ms|mspt|tps|ping)\s*=\s*){NUMBER}(?:[ \t]*{LOG_TIME_UNIT})?\b"
    r"|(?P<worker>\bWorker-Main-)\d+\b"
    r"|(?P<uuid>\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b)"
    r"|(?P<address>\b0x[0-9a-f]+\b|@[0-9a-f]{4,}\b)"
    rf"|(?P<duration>(?<![\w.]){NUMBER}[ \t]*{LOG_TIME_UNIT})",
    re.I,
)
LOG_MAX_FILES = 256
LOG_MAX_LINES = 100_000
LOG_MAX_SCAN_BYTES = 64 * 1024 * 1024
LOG_MAX_LINE_CHARS = 120_000
LOG_MAX_EVENT_BYTES = 256_000
LOG_MAX_GROUPS = 1000
LOG_RESULT_BYTES = 4 * 1024 * 1024
LOG_SESSION_MAX_FILES = 128
LOG_SESSION_MAX_LINES = 2_000_000
LOG_SESSION_MAX_BYTES = 256 * 1024 * 1024
LOG_SESSION_ARCHIVE = re.compile(r"(\d{4}-\d\d-\d\d).*\.log(?:\.gz)?$", re.I)
LOG_SESSION_PAPER = re.compile(r"^\[(?P<time>\d\d:\d\d:\d\d)(?= INFO\]: )")
LOG_SESSION_MESSAGE = re.compile(
    r"(?:\]? \[Server thread/INFO\](?: \[[^\]\r\n]+\])*| INFO\]): "
    r"(?:(?P<player>[A-Za-z0-9_]{1,32}) (?P<event>joined|left) the game|"
    r"Stopping (?:the )?server)$"
)
LOG_SESSION_MARKERS = (
    "joined the game",
    "left the game",
    "Stopping the server",
    "Stopping server",
)
LOG_LIMIT_NOTE = "日志事件或去重分组数量过多，本次扫描已达上限；以上结果为截断前统计，请缩小时间范围或文件名后分批排查。"


class _LogSourceLimit(Exception):
    pass


class _SessionLogInput(io.RawIOBase):
    def __init__(self, stream, scan):
        self.stream, self.scan = stream, scan

    def readable(self):
        return True

    def readinto(self, buffer):
        available = LOG_SESSION_MAX_BYTES - self.scan["bytes"]
        if not available:
            if self.stream.read(1):
                raise _LogSourceLimit
            return 0
        size = self.stream.readinto(memoryview(buffer)[:available])
        self.scan["bytes"] += size
        return size


class _LogSnapshot(io.RawIOBase):
    def __init__(self, stream, size, scan):
        self.stream, self.remaining, self.scan = stream, size, scan

    def readable(self):
        return True

    def readinto(self, buffer):
        available = LOG_MAX_SCAN_BYTES - self.scan.get("source_bytes", 0)
        if self.remaining and not available:
            raise _LogSourceLimit
        data = self.stream.read(min(len(buffer), self.remaining, available))
        buffer[: len(data)] = data
        self.remaining -= len(data)
        self.scan["source_bytes"] = LOG_MAX_SCAN_BYTES - available + len(data)
        return len(data)


def shared_binary(path):
    if os.name != "nt":
        return path.open("rb")
    import ctypes
    import msvcrt
    from ctypes import wintypes

    create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
    create.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create.restype = wintypes.HANDLE
    handle = create(str(path), 0x80000000, 7, None, 3, 0x08000000, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), "rb")


def _log_window(source, size, available, encoding, cancelled, lines=None):
    """Seek to a complete line within the byte window, without decoding its prefix."""
    start = size - available
    if encoding == "utf-16":
        encoding = "utf-16-be" if source.read(2) == b"\xfe\xff" else "utf-16-le"
    width = 2 if encoding.startswith("utf-16") else 1
    start += -start % width
    end = size - size % width
    if start >= end or lines == 0:
        source.seek(size)
        return 0, encoding
    lf, cr = (char.encode(encoding) for char in ("\n", "\r"))
    # Use LF for CRLF; the lookahead also allows overlapping UTF-16 byte matches.
    newline = re.compile(
        b"(?=" + re.escape(lf) + b"|" + re.escape(cr) + b"(?!" + re.escape(lf) + b"))"
    )
    if lines is not None:
        # Keep EOF in scope even when the byte window contains too many lines.
        right = end
        while right > start and not cancelled():
            left = max(start, right - 65536)
            source.seek(left)
            block = source.read(min(right + width, end) - left)
            for pos in reversed([left + m.start() for m in newline.finditer(block)]):
                stop = pos + width
                if pos >= right or pos % width or stop >= end:
                    continue
                lines -= 1
                if lines == 0:
                    source.seek(stop)
                    return size - stop, encoding
            right = left
    source.seek(start - width)
    previous, first = source.read(width), source.read(width)
    if previous == lf or previous == cr and first != lf:
        source.seek(start)
        return size - start, encoding
    decoder = (
        codecs.getincrementaldecoder(encoding)(errors="ignore")
        if lines is None
        else None
    )
    skipped = 0
    while start < end and not cancelled():
        source.seek(start)
        block = source.read(min(65536 + width, end - start))
        match = next(
            (
                m
                for m in newline.finditer(block)
                if m.start() < 65536 and m.start() % width == 0
            ),
            None,
        )
        if decoder is not None:
            skipped += len(decoder.decode(block[: match.start() if match else 65536]))
            if skipped > LOG_MAX_LINE_CHARS:
                raise ValueError("文件单行超过120000字符，请定向缩小文件")
        if match:
            start += match.start() + width
            source.seek(start)
            return size - start, encoding
        start += 65536
    source.seek(size)
    return 0, encoding


def is_sensitive_path(raw):
    if not isinstance(raw, str) or not raw.strip():
        return False
    for segment in PureWindowsPath(raw).parts:
        # Check the Win32 base name, including aliases with trailing dots/spaces or ADS.
        cleaned = segment.split(":", 1)[0].strip().strip("*?").rstrip(" .").lower()
        if not cleaned:
            continue
        if cleaned in SENSITIVE_EXACT_NAMES:
            return True
        if any(cleaned.endswith(suffix) for suffix in SENSITIVE_SUFFIXES):
            return True
        stem = cleaned.rsplit(".", 1)[0] if "." in cleaned else cleaned
        if SENSITIVE_NAME_RE.fullmatch(cleaned) or SENSITIVE_NAME_RE.fullmatch(stem):
            return True
    return False


def jar_rows(directory, args, cancelled):
    options = {
        key: value
        for key, value in args.items()
        if key
        not in (
            "expected_directory",
            "environment",
            "production_instance",
            "exclude_sensitive",
            "declarations_only",
        )
    }
    try:
        validate(options, QUERY_TOOLS["mc_jar"][1])
    except ValidationError as error:
        raise ValueError(f"JAR 查询参数错误：{error.message}") from error
    root = Path(directory).resolve()
    path = resolve_file(root, options["path"])
    nested = options.get("nested_jar")
    if any(
        is_sensitive_path(value)
        for value in (
            options["path"],
            path.relative_to(root).as_posix(),
            nested,
            options.get("entry"),
        )
    ):
        raise ValueError("JAR 查询不允许读取敏感路径或条目")
    if path.suffix.lower() not in (".jar", ".zip") or Path(
        options["path"]
    ).suffix.lower() not in (".jar", ".zip"):
        raise ValueError("JAR 查询仅支持 .jar 或 .zip 文件")
    if cancelled():
        return
    mode = options["mode"]
    try:
        if mode == "search":
            result = search_jar(
                path,
                options,
                options.get("limit", 50),
                cancelled=cancelled,
                exclude=is_sensitive_path,
            )
            if not cancelled():
                yield result
            return
        with open_jar(path, nested, exclude=is_sensitive_path) as (jar, entries):
            budget = 6800
            if mode == "list":
                offset, limit = options.get("offset", 0), options.get("limit", 100)
                glob = options.get("glob", "*")
                items, skipped = [], 0
                next_offset = None
                for item in entries:
                    if cancelled():
                        return
                    if item.is_dir() or not fnmatchcase(item.filename, glob):
                        continue
                    if skipped < offset:
                        skipped += 1
                        continue
                    row = {"name": item.filename[:1024], "bytes": item.file_size}
                    if len(item.filename) > 1024:
                        row["name_truncated"] = True
                    size = len(json.dumps(row, ensure_ascii=False)) + 2
                    if items and (len(items) >= limit or size > budget):
                        next_offset = offset + len(items)
                        break
                    items.append(row)
                    budget -= size
                yield {
                    "entries": items,
                    "next_offset": next_offset,
                    "truncated": next_offset is not None,
                }
            elif mode == "read":
                name = options["entry"]
                item = find_entry(jar, name)
                if binary_entry(name):
                    raise ValueError(f"JAR 条目是二进制文件：{name}")
                if item.file_size > 8 * MIB:
                    raise ValueError(f"JAR 文本条目超过 8 MiB：{name}")
                try:
                    contents = jar.read(item).decode("utf-8-sig")
                except UnicodeDecodeError as error:
                    raise ValueError(f"JAR 条目不是 UTF-8 文本：{name}") from error
                if not is_text(contents):
                    raise ValueError(f"JAR 条目是二进制文件：{name}")
                lines = contents.splitlines()
                start = options.get("start_line", 1)
                end = min(len(lines), start - 1 + options.get("line_count", 200))
                result = []
                for index in range(start - 1, end):
                    if cancelled():
                        return
                    line = lines[index]
                    # Clip long lines and keep their line number addressable.
                    if len(line) > 1000:
                        line = line[:1000] + "…[行已截断]"
                    size = len(json.dumps(line, ensure_ascii=False)) + 2
                    if result and size > budget:
                        break
                    result.append(line)
                    budget -= size
                next_line = start + len(result)
                yield {
                    "entry": name,
                    "start_line": start,
                    "lines": result,
                    "next_start_line": next_line if next_line <= len(lines) else None,
                }
            else:
                declarations_only = args.get("declarations_only", False) or args.get(
                    "exclude_sensitive", False
                )
                for name in class_names(options):
                    if cancelled():
                        return
                    entry = name.replace(".", "/") + ".class"
                    if is_sensitive_path(entry):
                        raise ValueError("JAR 查询不允许读取敏感条目")
                    item = find_entry(jar, entry)
                    if item.file_size > 16 * MIB:
                        raise ValueError(f"单个 class 超过 16 MiB：{name}")
                    owner, symbols = class_symbols(
                        jar.read(item), declarations_only=declarations_only
                    )
                    declarations, constants = [], []
                    truncated = False
                    for kind, value, detail in symbols:
                        if cancelled():
                            return
                        declaration = kind in (
                            "class",
                            "super_class",
                            "interface",
                            "field",
                            "method",
                        )
                        row = {"kind": kind, "value": value[:400], "detail": detail}
                        size = len(json.dumps(row, ensure_ascii=False)) + 2
                        if size > budget or not declaration and len(constants) >= 20:
                            truncated = True
                            continue
                        truncated |= len(value) > 400
                        budget -= size
                        (declarations if declaration else constants).append(row)
                    yield {
                        "class_name": owner[:240],
                        "declarations": declarations,
                        **({} if declarations_only else {"constant_pool": constants}),
                        "truncated": truncated or len(owner) > 240,
                    }
    except BadZipFile as error:
        raise ValueError(f"JAR 或 ZIP 归档已损坏：{options['path']}") from error


def redact_private_key_line(line, hidden):
    safe, cursor = [], 0
    for marker in PRIVATE_KEY_MARKER_RE.finditer(line):
        if marker[1].upper() == "BEGIN" and not hidden:
            safe.extend((line[cursor : marker.start()], "[已脱敏私钥]"))
            hidden = True
        elif marker[1].upper() == "END" and hidden:
            hidden = False
        else:
            continue
        cursor = marker.end()
    if not hidden:
        safe.append(line[cursor:])
    return "".join(safe) or "[已脱敏私钥]", hidden


def find_files(directory, pattern, excluded=None, *, exclude_sensitive=False):
    root = Path(directory).resolve()
    if Path(pattern).is_absolute() or ".." in Path(pattern).parts:
        raise ValueError("glob 必须位于实例目录内")
    for path in root.glob(pattern):
        if not path.is_file():
            continue
        actual = resolve_file(root, path.relative_to(root))
        if exclude_sensitive and (
            is_sensitive_path(path.relative_to(root).as_posix())
            or is_sensitive_path(actual.relative_to(root).as_posix())
        ):
            continue
        if excluded and actual.is_relative_to(Path(excluded).resolve()):
            continue
        yield actual


def file_rows(directory, args, cancelled=lambda: False):
    mode = args["mode"]
    if mode not in ("find", "search"):
        path = resolve_file(directory, args["path"])
        if args.get("exclude_sensitive") and is_sensitive_path(
            path.relative_to(directory).as_posix()
        ):
            raise ValueError("只读问答不允许读取敏感文件。")
    if mode == "find":
        for count, path in enumerate(
            find_files(
                directory,
                args.get("pattern", "**/*"),
                exclude_sensitive=args.get("exclude_sensitive", False),
            ),
            1,
        ):
            if count > MAX_FIND_FILES:
                yield {
                    "partial": True,
                    "truncated_reason": "find_limit",
                    "matched_files": MAX_FIND_FILES,
                    "find_limit": MAX_FIND_FILES,
                    "note": f"匹配文件超过 {MAX_FIND_FILES} 个，已截断；请使用更具体的 glob 路径缩小范围。",
                }
                break
            stat = path.stat()
            yield {
                "path": path.relative_to(directory).as_posix(),
                "size": stat.st_size,
                "modified_ns": stat.st_mtime_ns,
            }
    elif mode == "stat":
        before = path.stat()
        with shared_binary(path) as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if (before.st_size, before.st_mtime_ns) != (
            path.stat().st_size,
            path.stat().st_mtime_ns,
        ):
            raise ValueError("读取期间文件变化，请重新查询")
        with shared_binary(path) as stream:
            prefix = stream.read(4)
        yield {
            "path": args["path"],
            "size": before.st_size,
            "modified_ns": before.st_mtime_ns,
            "sha256": digest,
            "bom": next(
                (codec for marker, codec in BOMS if prefix.startswith(marker)), None
            ),
        }
    elif mode == "preview_patch":
        _, preview = patch_text(path, args)
        yield preview
    elif mode == "search":
        counts = {}
        for row in log_rows(
            directory, {**args, "pattern": args.get("pattern", "**/*")}, cancelled
        ):
            if "error" in row or row.get("partial"):
                yield row
            elif args.get("result", "lines") == "lines":
                yield row
            elif row.get("matched"):
                counts[row["path"]] = counts.get(row["path"], 0) + 1
        for name, count in counts.items():
            yield {
                "path": name,
                **({"count": count} if args["result"] == "count" else {}),
            }
    elif mode in ("read", "tail"):
        if cancelled():
            return
        size = path.stat().st_size
        window = size > LOG_MAX_SCAN_BYTES
        if window and mode == "read":
            raise ValueError("文件读取超过64MiB，请缩小文件后重试")
        scan = {}
        encoding = args.get("encoding", "utf-8")
        with shared_binary(path) as source:
            if window:
                size, encoding = _log_window(
                    source, size, LOG_MAX_SCAN_BYTES, encoding, cancelled
                )
            stream = io.TextIOWrapper(
                io.BufferedReader(_LogSnapshot(source, size, scan)), encoding=encoding
            )
            tail = deque(maxlen=args.get("line_count", 100))
            hidden = False
            number = scanned_chars = 0
            while not cancelled():
                line = stream.readline(LOG_MAX_LINE_CHARS + 1)
                if not line:
                    break
                number += 1
                scanned_chars += len(line)
                if len(line) > LOG_MAX_LINE_CHARS:
                    raise ValueError("文件单行超过120000字符，请定向缩小文件")
                if scanned_chars > LOG_MAX_SCAN_BYTES:
                    raise ValueError("文件扫描超过64MiB字符上限，请缩小文件")
                if args.get("exclude_sensitive"):
                    line, hidden = redact_private_key_line(line, hidden)
                if number < args.get("start_line", 1):
                    continue
                if mode == "read" and number >= args.get("start_line", 1) + args.get(
                    "line_count", 100
                ):
                    break
                row = {
                    "path": args["path"],
                    "line": None if window else number,
                    "text": line.rstrip("\r\n"),
                    **({"tail_window": True} if window else {}),
                }
                if mode == "tail":
                    tail.append(row)
                else:
                    yield row
            if mode == "tail" and not cancelled():
                # Leave room for event envelopes and the first-row ordering marker.
                sizes = [len(json.dumps(row, ensure_ascii=False)) + 40 for row in tail]
                total = sum(sizes)
                if len(tail) <= 100 and total <= min(14000, 12000 + 40 * len(tail)):
                    yield from tail
                    return
                rows = list(tail)
                end = len(rows)
                while end and not cancelled():
                    start, size = end - 1, sizes[end - 1]
                    while (
                        start and end - start < 100 and size + sizes[start - 1] <= 12000
                    ):
                        start -= 1
                        size += sizes[start]
                    yield {**rows[start], "tail_order": "eof_first"}
                    yield from rows[start + 1 : end]
                    end = start
    else:
        raise ValueError("未知文件查询模式")


def _log_rows(directory, args, cancelled, scan):
    expression = re.compile(
        args["query"] if args.get("regex") else re.escape(args["query"]),
        0 if args.get("case_sensitive") else re.I,
    )
    start = (
        dt.datetime.fromisoformat(args["start_time"])
        if args.get("start_time")
        else None
    )
    end = dt.datetime.fromisoformat(args["end_time"]) if args.get("end_time") else None
    if start and start.tzinfo:
        start = start.astimezone().replace(tzinfo=None)
    if end and end.tzinfo:
        end = end.astimezone().replace(tzinfo=None)
    before, after = args.get("before", 3), args.get("after", 8)
    scanned_bytes = 0
    candidates = []
    for path in find_files(
        directory,
        args.get("pattern", "logs/**/*.log*"),
        exclude_sensitive=args.get("exclude_sensitive", False),
    ):
        if cancelled():
            return
        candidates.append((path, path.stat()))
    candidates.sort(
        key=lambda item: (
            item[0].name.lower() != "latest.log",
            -item[1].st_mtime_ns,
            item[0].relative_to(directory).as_posix(),
        )
    )
    for path, stat in candidates:
        if cancelled():
            return
        if scan["scanned_files"] >= LOG_MAX_FILES:
            scan.update(truncated_reason="scan_files", event_complete=True)
            return
        scan["scanned_files"] += 1
        dated = re.search(r"\d{4}-\d\d-\d\d", path.name)
        date = dated.group() if dated else None
        active_time = None
        history = deque(maxlen=before)
        remaining, emitted = 0, 0
        unknown_reported = False
        number = 0
        hidden = False
        compressed = path.suffix == ".gz"
        available = LOG_MAX_SCAN_BYTES - scan.get("source_bytes", 0)
        window = not compressed and stat.st_size > available
        encoding = args.get("encoding", "utf-8")
        try:
            with shared_binary(path) as raw:
                size = stat.st_size
                if window:
                    scan["truncated_reason"] = "tail_window"
                    size, encoding = _log_window(
                        raw,
                        size,
                        available,
                        encoding,
                        cancelled,
                        LOG_MAX_LINES - scan["scanned_lines"],
                    )
                snapshot = io.BufferedReader(_LogSnapshot(raw, size, scan))
                stream = io.TextIOWrapper(
                    gzip.GzipFile(fileobj=snapshot) if compressed else snapshot,
                    encoding=encoding,
                )
                while True:
                    if cancelled():
                        return
                    line = stream.readline(LOG_MAX_LINE_CHARS + 1)
                    if not line:
                        break
                    if window and len(line) > LOG_MAX_LINE_CHARS:
                        # A flood line must not hide later crash lines in the window.
                        while line and not line.endswith("\n") and not cancelled():
                            line = stream.readline(LOG_MAX_LINE_CHARS + 1)
                        number += 1
                        scan["scanned_lines"] += 1
                        scan["overlong_lines"] = scan.get("overlong_lines", 0) + 1
                        active_time = None
                        history.clear()
                        remaining = 0
                        continue
                    match = LOG_HEADER.match(line)
                    scanned_bytes += len(line.encode("utf-8"))
                    if (
                        scan["scanned_lines"] >= LOG_MAX_LINES
                        or not window
                        and scanned_bytes > LOG_MAX_SCAN_BYTES
                        or len(line) > LOG_MAX_LINE_CHARS
                    ):
                        scan.update(
                            truncated_reason=(
                                "scan_lines"
                                if scan["scanned_lines"] >= LOG_MAX_LINES
                                else "scan_bytes"
                                if not window and scanned_bytes > LOG_MAX_SCAN_BYTES
                                else "line_size"
                            ),
                            event_complete=number == 0 or bool(match),
                        )
                        return
                    number += 1
                    scan["scanned_lines"] += 1
                    if args.get("exclude_sensitive"):
                        line, hidden = redact_private_key_line(line, hidden)
                    if match:
                        line_date = match["iso"] or (
                            f"{match['year']}-{int(match['month']):02d}-{match['day']}"
                            if match["year"]
                            else date
                        )
                        active_time = None
                        if line_date:
                            try:
                                active_time = dt.datetime.fromisoformat(
                                    f"{line_date}T{match['time'].replace(',', '.')}"
                                )
                            except ValueError:
                                # A malformed log header starts an event with unknown time.
                                pass
                    inside = (not start and not end) or (
                        active_time is not None
                        and (start is None or active_time >= start)
                        and (end is None or active_time <= end)
                    )
                    matched = inside and bool(expression.search(line))
                    if (
                        (start or end)
                        and active_time is None
                        and not unknown_reported
                        and expression.search(line)
                    ):
                        yield {
                            "path": path.relative_to(directory).as_posix(),
                            "time_unknown": True,
                            "message": "发现匹配文本，但日志日期未知，无法确定是否位于请求的时间范围",
                        }
                        unknown_reported = True
                    row = {
                        "path": path.relative_to(directory).as_posix(),
                        "line": number,
                        "time": active_time.isoformat() if active_time else None,
                        "text": line.rstrip("\r\n"),
                        "matched": matched,
                        **({"tail_window": True} if window else {}),
                    }
                    if matched:
                        for previous in history:
                            if previous["line"] > emitted:
                                yield previous
                                emitted = previous["line"]
                        remaining = after + 1
                    if remaining:
                        if number > emitted:
                            yield row
                            emitted = number
                        remaining -= 1
                    history.append(row)
            current = path.stat()
            if (current.st_size, current.st_mtime_ns, current.st_ino) != (
                stat.st_size,
                stat.st_mtime_ns,
                stat.st_ino,
            ):
                yield {
                    "path": path.relative_to(directory).as_posix(),
                    "source_changed": True,
                    "message": "查询期间源日志发生追加或轮转，结果只代表本次读取",
                }
        except _LogSourceLimit:
            scan.update(truncated_reason="source_bytes", event_complete=number == 0)
            return
        except (OSError, UnicodeError, EOFError, zlib.error) as exc:
            yield {
                "path": path.relative_to(directory).as_posix(),
                "error": f"{type(exc).__name__}: {exc}",
            }
        if window:
            return


def log_scan_summary(scan, scanned_events, unique_groups_total=0, omitted_groups=0):
    return {
        "scanned_files": scan["scanned_files"],
        "scanned_events": scanned_events,
        "unique_groups_total": unique_groups_total,
        "omitted_groups": omitted_groups,
        **(
            {
                "partial": True,
                "truncated_reason": scan["truncated_reason"],
                "note": (
                    "日志超过剩余扫描额度，本次仅读取文件尾部；行号从尾部窗口起算。"
                    + ("窗口内超长行已跳过。" if scan.get("overlong_lines") else "")
                    if scan["truncated_reason"] == "tail_window"
                    else LOG_LIMIT_NOTE
                ),
            }
            if "truncated_reason" in scan
            else {}
        ),
    }


def _session_log_candidates(directory, args, start, end, cancelled):
    pattern = args.get("pattern", "logs/*.log*").replace("\\", "/")
    parts = PurePosixPath(pattern).parts
    if (
        PureWindowsPath(pattern).anchor
        or ":" in pattern
        or any(not part.rstrip(" .") for part in pattern.split("/"))
    ):
        raise ValueError("日志 glob 必须位于 logs/ 目录内")
    if len(parts) == 1 and re.fullmatch(r"[^/]*\.log[^/]*", pattern, re.I):
        pattern = "logs/**/" + pattern
    elif len(parts) < 2 or parts[0].lower() != "logs":
        raise ValueError("日志 glob 必须位于 logs/ 目录内")
    candidates = []
    for path in find_files(
        directory, pattern, exclude_sensitive=args.get("exclude_sensitive", False)
    ):
        if cancelled():
            return []
        if not path.is_relative_to(directory / "logs"):
            raise ValueError("日志文件必须位于 logs/ 目录内")
        archive = LOG_SESSION_ARCHIVE.fullmatch(path.name)
        if "pattern" not in args and not archive and path.name.lower() != "latest.log":
            continue
        date = dt.date.fromisoformat(archive[1]) if archive else None
        if (
            date
            and not start.date().toordinal() - 1
            <= date.toordinal()
            <= end.date().toordinal() + 1
        ):
            continue
        modified = dt.datetime.fromtimestamp(path.stat().st_mtime).date()
        suffix = (
            re.search(r"-(\d+)\.log(?:\.gz)?$", path.name[10:], re.I) if date else None
        )
        candidates.append(
            (date or modified, int(suffix[1]) if suffix else 0, path, date)
        )
    return sorted(
        candidates, key=lambda item: (item[0], item[3] is None, item[1], item[2])
    )


def _scan_session_log(
    path, archive_date, modified, encoding, scan, cancelled, observe, transition
):
    # Without a dated header, latest.log is anchored by its last day, not its first.
    date = archive_date
    day = 0
    first = previous = None
    with (
        shared_binary(path) as raw,
        closing(
            gzip.GzipFile(fileobj=raw) if path.suffix.lower() == ".gz" else raw
        ) as binary,
        io.TextIOWrapper(
            io.BufferedReader(_SessionLogInput(binary, scan)), encoding=encoding
        ) as stream,
        tempfile.SpooledTemporaryFile(
            max_size=512 * 1024, mode="w+t", encoding="ascii"
        ) as undated,
    ):

        def flush(anchor):
            if first is not None:
                observe(anchor + dt.timedelta(seconds=first))
                observe(anchor + dt.timedelta(seconds=day * 86400 + previous))
            undated.seek(0)
            for line in undated:
                if cancelled():
                    return
                seconds, player, event = line.split()
                transition(anchor + dt.timedelta(seconds=float(seconds)), player, event)

        while not cancelled():
            try:
                line = stream.readline(LOG_MAX_LINE_CHARS + 1)
            except _LogSourceLimit:
                scan["truncated_reason"] = "scan_bytes"
                return
            if not line:
                if date is None:
                    anchor = dt.datetime.combine(
                        modified - dt.timedelta(days=day), dt.time()
                    )
                    flush(anchor)
                return
            if (
                scan["scanned_lines"] >= LOG_SESSION_MAX_LINES
                or len(line) > LOG_MAX_LINE_CHARS
            ):
                scan["truncated_reason"] = (
                    "scan_lines"
                    if scan["scanned_lines"] >= LOG_SESSION_MAX_LINES
                    else "line_size"
                )
                return
            scan["scanned_lines"] += 1
            dated_header = LOG_HEADER.match(line)
            header = dated_header or LOG_SESSION_PAPER.match(line)
            if not header:
                continue
            try:
                clock = dt.time.fromisoformat(header["time"])
                explicit = (
                    dt.date.fromisoformat(header["iso"])
                    if dated_header and header["iso"]
                    else dt.date(
                        int(header["year"]), int(header["month"]), int(header["day"])
                    )
                    if dated_header and header["year"]
                    else None
                )
            except ValueError:
                continue
            seconds = (
                clock.hour * 3600
                + clock.minute * 60
                + clock.second
                + clock.microsecond / 1e6
            )
            rollover = previous is not None and previous - seconds > 12 * 3600
            if explicit is not None:
                if date is None:
                    flush(
                        dt.datetime.combine(
                            explicit - dt.timedelta(days=day + rollover), dt.time()
                        )
                    )
                date = explicit
            elif rollover:
                if date is None:
                    day += 1
                else:
                    date += dt.timedelta(days=1)
            first = seconds if first is None else first
            previous = seconds
            if date is not None:
                timestamp = dt.datetime.combine(date, clock)
                observe(timestamp)
            if not any(marker in line for marker in LOG_SESSION_MARKERS):
                continue
            if match := LOG_SESSION_MESSAGE.fullmatch(
                line.rstrip("\r\n"), header.end()
            ):
                player, event = match["player"] or "-", match["event"] or "stop"
                if date is None:
                    undated.write(f"{day * 86400 + seconds} {player} {event}\n")
                else:
                    transition(timestamp, player, event)


def log_sessions(directory, args, cancelled):
    """Summarize only complete, observed login sessions; never infer missing ends."""

    def local_time(value):
        moment = dt.datetime.fromisoformat(value)
        return moment.astimezone().replace(tzinfo=None) if moment.tzinfo else moment

    hours, top = args.get("hours", 72), args.get("top", 20)
    player = args.get("player")
    if not 1 <= hours <= 720 or not 1 <= top <= 100:
        raise ValueError("hours 须为 1–720，top 须为 1–100")
    if player is not None and not re.fullmatch(r"[A-Za-z0-9_]{1,32}", player):
        raise ValueError("player 须为精确游戏 ID")
    end = local_time(args["end_time"]) if "end_time" in args else dt.datetime.now()
    start = (
        local_time(args["start_time"])
        if "start_time" in args
        else end - dt.timedelta(hours=hours)
    )
    if not dt.timedelta(0) < end - start <= dt.timedelta(days=30):
        raise ValueError("日志会话时间窗须大于 0 且不超过 30 天")
    encoding = args.get("encoding", "utf-8")
    codecs.lookup(encoding)
    directory = Path(directory).resolve()
    scan = {"bytes": 0, "scanned_files": 0, "scanned_lines": 0}
    earliest = latest = None
    stops = 0
    totals, online, sessions = {}, {}, []

    def observe(timestamp):
        nonlocal earliest, latest
        earliest = timestamp if earliest is None else min(earliest, timestamp)
        latest = timestamp if latest is None else max(latest, timestamp)

    def close(name, timestamp, reason):
        row = totals[name]
        joined = online.pop(name, None)
        if joined is None or timestamp < joined:
            row["unpaired_leaves"] += 1
            if joined is not None:
                online[name] = joined
            return
        seconds = int((timestamp - joined).total_seconds())
        row["total_seconds"] += seconds
        row["closed_sessions"] += 1
        if name == player and len(sessions) < 100:
            sessions.append(
                {
                    "start": joined.isoformat(),
                    "end": timestamp.isoformat(),
                    "seconds": seconds,
                    "ended_by": reason,
                }
            )

    def transition(timestamp, name, event):
        nonlocal stops
        if not start <= timestamp <= end:
            return
        if event == "stop":
            stops += 1
            for name in list(online):
                close(name, timestamp, "server_stop")
            return
        row = totals.setdefault(
            name,
            {
                "player": name,
                "total_seconds": 0,
                "closed_sessions": 0,
                "open_sessions": 0,
                "unpaired_joins": 0,
                "unpaired_leaves": 0,
            },
        )
        if event == "joined":
            row["unpaired_joins"] += int(name in online)
            online[name] = timestamp
        else:
            close(name, timestamp, "leave")

    for modified, _, path, date in _session_log_candidates(
        directory, args, start, end, cancelled
    ):
        if cancelled():
            return
        if scan["scanned_files"] >= LOG_SESSION_MAX_FILES:
            scan["truncated_reason"] = "scan_files"
            break
        scan["scanned_files"] += 1
        _scan_session_log(
            path, date, modified, encoding, scan, cancelled, observe, transition
        )
        if scan.get("truncated_reason"):
            break
    if cancelled():
        return
    for name in online:
        totals[name]["open_sessions"] += 1
        totals[name]["unpaired_joins"] += 1
    covered = earliest is not None and earliest <= end and latest >= start
    ranked = sorted(
        totals.values()
        if player is None
        else [totals[player]]
        if player in totals
        else [],
        key=lambda row: (-row["total_seconds"], row["player"]),
    )
    yield {
        "kind": "summary",
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "coverage_start": max(start, earliest).isoformat() if covered else None,
        "coverage_end": min(end, latest).isoformat() if covered else None,
        **{key: value for key, value in scan.items() if key != "bytes"},
        "partial": "truncated_reason" in scan,
        "server_stops": stops,
        "players_total": len(totals),
        "top": ranked[:top],
        **{
            field: sum(row[field] for row in ranked)
            for field in ("open_sessions", "unpaired_joins", "unpaired_leaves")
        },
        **(
            {
                "player": player,
                "sessions": sessions,
                "omitted_sessions": (ranked[0]["closed_sessions"] if ranked else 0)
                - len(sessions),
            }
            if player is not None
            else {}
        ),
        "note": "基于日志上下线与停服记录，时长含挂机；仅累计窗内完整配对的会话，未闭合不补算。覆盖起止仅表示可见日志范围，中间可能缺测。",
    }


def log_rows(directory, args, cancelled):
    scan = {"scanned_files": 0, "scanned_lines": 0}
    size = 0
    with closing(_log_rows(directory, args, cancelled, scan)) as rows:
        for row in rows:
            size += json_size(row) + 2
            if size > LOG_RESULT_BYTES:
                scan["truncated_reason"] = "result_bytes"
                break
            yield row
    if "truncated_reason" in scan:
        yield log_scan_summary(scan, scan["scanned_lines"])


def log_groups(directory, args, cancelled, artifact):
    """Group complete events using a normalized signature and retain the first original."""
    expression = re.compile(
        args["query"] if args.get("regex") else re.escape(args["query"]),
        0 if args.get("case_sensitive") else re.I,
    )
    groups, issues, event = {}, [], []
    scan = {"scanned_files": 0, "scanned_lines": 0}
    scanned_events = event_bytes = 0
    artifact_bytes = json_size({"groups": [], "issues": []})
    omitted_new_group = False

    def normalize(match):
        if match["fixed"]:
            return match[0]
        if match["metric"] or match["worker"]:
            return f"{match[match.lastgroup]}<n>"
        return f"<{match.lastgroup}>"

    def finish():
        nonlocal scanned_events, artifact_bytes, omitted_new_group
        if not event:
            return True
        scanned_events += 1
        text = "\n".join(row["text"] for row in event)
        if not expression.search(text):
            return True
        signature = LOG_JITTER.sub(normalize, LOG_HEADER.sub("<time>", text, count=1))
        key = hashlib.sha256((event[0]["path"] + "\n" + signature).encode()).hexdigest()
        first, last = event[0], event[-1]
        span = [first["line"], last["line"], first["time"]]
        end = {"line": last["line"], "time": last["time"]}
        group = groups.get(key)
        if group is None:
            if len(groups) >= LOG_MAX_GROUPS:
                scan["truncated_reason"] = "unique_groups"
                omitted_new_group = True
                return False
            candidate = {
                "group_id": key,
                "path": first["path"],
                "count": 1,
                "first": {"line": first["line"], "time": first["time"]},
                "last": end,
                "ranges": [span],
                "event": event,
            }
            added = json_size(candidate) + 2
        else:
            count = group["count"] + 1
            added = (
                json_size(span)
                + 2
                + len(str(count))
                - len(str(group["count"]))
                + json_size(end)
                - json_size(group["last"])
            )
        if artifact_bytes + added > LOG_RESULT_BYTES:
            scan["truncated_reason"] = "artifact_bytes"
            omitted_new_group = group is None
            return False
        artifact_bytes += added
        if group is None:
            groups[key] = candidate
        else:
            group.update(count=count, last=end)
            group["ranges"].append(span)
        return True

    with closing(
        _log_rows(
            directory,
            {**args, "query": "", "regex": False, "before": 0, "after": 0},
            cancelled,
            scan,
        )
    ) as source:
        for row in source:
            if "text" not in row:
                artifact_bytes += json_size(row) + 2
                if artifact_bytes > LOG_RESULT_BYTES:
                    scan["truncated_reason"] = "artifact_bytes"
                    break
                issues.append(row)
                continue
            if event and (
                row["path"] != event[-1]["path"]
                or row["line"] != event[-1]["line"] + 1
                or LOG_HEADER.match(row["text"])
            ):
                if not finish():
                    break
                event, event_bytes = [], 0
            row["matched"] = bool(expression.search(row["text"]))
            event_bytes += json_size(row) + 2
            if event_bytes > LOG_MAX_EVENT_BYTES:
                scan["truncated_reason"] = "event_size"
                break
            event.append(row)
        else:
            if not cancelled() and scan.get("event_complete", True):
                finish()
    if cancelled():
        return
    rows = list(groups.values())
    artifact.write_text(
        json.dumps({"groups": rows, "issues": issues}, ensure_ascii=False),
        encoding="utf-8",
    )
    common = sorted(range(len(rows)), key=lambda i: -rows[i]["count"])[:24]
    rare = sorted(range(len(rows)), key=lambda i: rows[i]["count"])[:16]
    selected = list(dict.fromkeys([*common, *rare]))
    unique_total = len(rows) + omitted_new_group
    omitted = unique_total - len(selected)
    summary_issues, issues_bytes = [], 0
    for issue in issues:
        issues_bytes += json_size(issue) + 2
        if issues_bytes > 6000:
            break
        summary_issues.append(issue)
    yield {
        "view": "events",
        "scanned_lines": scan["scanned_lines"],
        "matching_events": sum(row["count"] for row in rows),
        "unique_groups": len(rows),
        **log_scan_summary(scan, scanned_events, unique_total, omitted),
        "issues": summary_issues,
        **({"issue_count": len(issues)} if len(issues) > len(summary_issues) else {}),
        "reference": artifact.name,
        "message": "按完整日志事件归组，保留UUID、坐标、路径及代表原文。未展示组在reference中按result_path定向读取；原始时间范围与查询条件仍适用。",
    }
    for i in selected:
        yield {
            **{key: value for key, value in rows[i].items() if key != "ranges"},
            "reference": artifact.name,
            "result_path": ["groups", i],
        }


def discover_worlds(directory, excluded=None):
    directory = Path(directory).resolve()
    found = {}
    excluded = Path(excluded).resolve() if excluded else None
    for parent, folders, _ in os.walk(directory):
        base = Path(parent)
        folders[:] = [
            name
            for name in folders
            if name.casefold() not in IGNORED_SCAN_DIRS
            and (
                excluded is None or not (base / name).resolve().is_relative_to(excluded)
            )
        ]
        for dataset in ("region", "entities", "poi", "data", "playerdata"):
            if dataset not in folders:
                continue
            folders.remove(dataset)
            if dataset in ("data", "playerdata") and not (
                (base / "level.dat").is_file()
                or any((base / name).is_dir() for name in ("region", "entities", "poi"))
            ):
                continue
            if not any(
                path.is_file()
                and (
                    path.suffix == ".dat"
                    if dataset in ("data", "playerdata")
                    else re.fullmatch(r"r\.-?\d+\.-?\d+\.mc[ar]", path.name)
                )
                for path in (base / dataset).iterdir()
            ):
                continue
            folder = base
            relative = folder.relative_to(directory).as_posix()
            if relative not in found:
                world = folder
                while world != directory and not (world / "level.dat").exists():
                    world = world.parent
                found[relative] = {
                    "world": world.relative_to(directory).as_posix(),
                    "dimension": folder.relative_to(world).as_posix(),
                    "path": relative,
                    "datasets": [],
                }
            if dataset not in found[relative]["datasets"]:
                found[relative]["datasets"].append(dataset)
            if len(found) > 256:
                raise ValueError(
                    "发现超过 256 个世界目录，请移出备份目录并缩小实例范围"
                )
    return sorted(found.values(), key=lambda item: item["path"])


def resolve_world_root(directory, excluded=None, *, world_path=None, dimension=None):
    """Resolve one discovered dimension directory; ambiguity is never guessed."""
    directory = Path(directory).resolve()
    worlds = discover_worlds(directory, excluded)
    if world_path is not None:
        relative = Path(world_path)
        target = (
            directory if str(relative) == "." else resolve_file(directory, relative)
        )
        worlds = [
            item
            for item in worlds
            if directory / item["path"] == target
            or (dimension is not None and directory / item["world"] == target)
        ]
    if dimension is not None:
        value = str(dimension)
        if re.fullmatch(r"-?\d+", value):
            number = int(value)
            value = "." if number == 0 else f"DIM{number}"
        elif value in (
            "minecraft:overworld",
            "minecraft:the_nether",
            "minecraft:the_end",
        ):
            value = {
                "minecraft:overworld": ".",
                "minecraft:the_nether": "DIM-1",
                "minecraft:the_end": "DIM1",
            }[value]
        elif ":" in value:
            if not re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+", value) or any(
                part in ("", ".", "..") for part in value.replace(":", "/").split("/")
            ):
                raise ValueError("维度命名空间或路径无效")
            value = "dimensions/" + value.replace(":", "/", 1)
        elif value != "." and not re.fullmatch(r"DIM-?\d+", value):
            raise ValueError("维度须为标准资源名或数字ID")
        worlds = [item for item in worlds if item["dimension"] == value]
    if len(worlds) != 1:
        candidates = [item["path"] for item in worlds] or [
            item["path"] for item in discover_worlds(directory, excluded)
        ]
        raise ValueError(
            f"世界/维度须唯一匹配，实际{len(worlds)}个；候选：{candidates}"
        )
    return directory / worlds[0]["path"]


def resolve_region_path(
    directory,
    excluded=None,
    *,
    path=None,
    dimension=None,
    world_path=None,
    block_x=None,
    block_z=None,
    x=None,
    z=None,
    dataset="region",
    require_exists=True,
):
    if path is not None:
        target = resolve_file(directory, path)
    else:
        if dataset not in ("region", "entities", "poi"):
            raise ValueError("区域dataset须为region、entities或poi")
        if block_x is not None or block_z is not None:
            if block_x is None or block_z is None or x is not None or z is not None:
                raise ValueError("须提供一对方块坐标或一对区块坐标")
            x, z = block_x // 16, block_z // 16
        if x is None or z is None:
            raise ValueError("缺少区块或方块坐标")
        base = resolve_world_root(
            directory, excluded, world_path=world_path, dimension=dimension
        )
        target = base / dataset / f"r.{x // 32}.{z // 32}.mca"
        if (
            dataset == "region"
            and not target.exists()
            and target.with_suffix(".mcr").is_file()
        ):
            target = target.with_suffix(".mcr")
    if require_exists and not target.is_file():
        raise ValueError(f"区域文件不存在：{target}")
    return target
