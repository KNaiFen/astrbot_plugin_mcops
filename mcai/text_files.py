"""Exact text patches retaining the source encoding and line endings."""

import codecs
import difflib
import gzip
import hashlib
import io
import ipaddress
import json
import re
import tomllib
from pathlib import PureWindowsPath

MAX_PATCH_TEXT_BYTES = 16 * 1024**2
PATCH_SIZE_ERROR = "文本补丁目标超过 16 MiB 上限，请缩小目标文件或改用专用工具"

BOMS = (
    (codecs.BOM_UTF32_LE, "utf-32-le"),
    (codecs.BOM_UTF32_BE, "utf-32-be"),
    (codecs.BOM_UTF8, "utf-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
)


def decode_text(data, encoding=None):
    for marker, codec in BOMS:
        if data.startswith(marker):
            return data[len(marker) :].decode(codec), codec, marker
    codec = codecs.lookup(encoding or "utf-8").name
    return data.decode(codec), codec, b""


def parse_document(data, format, encoding=None):
    if format == "nbt":
        import nbtlib

        return nbtlib.File.parse(
            io.BytesIO(gzip.decompress(data) if data.startswith(b"\x1f\x8b") else data)
        )
    text, _, _ = decode_text(data, encoding)
    if format == "json":
        return json.loads(text)
    if format == "toml":
        return tomllib.loads(text)
    if format == "yaml":
        import yaml

        try:
            return yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ValueError(f"YAML 格式无效：{exc}") from exc
    raise ValueError("支持校验的格式为 json/toml/yaml/nbt")


def patch_text(path, arguments):
    if path.stat().st_size > MAX_PATCH_TEXT_BYTES:
        raise ValueError(PATCH_SIZE_ERROR)
    return patch_data(path.read_bytes(), arguments, path.name)


def patch_data(data, arguments, name):
    if len(data) > MAX_PATCH_TEXT_BYTES:
        raise ValueError(PATCH_SIZE_ERROR)
    actual = hashlib.sha256(data).hexdigest()
    if actual != arguments["sha256"].lower():
        raise ValueError("文件已变化，请重新读取并提案")
    original, codec, marker = decode_text(data, arguments.get("encoding"))
    content = original
    if not arguments["edits"]:
        raise ValueError("补丁不能为空")
    for edit in arguments["edits"]:
        old, new = edit["old"], edit["new"]
        if not old:
            raise ValueError("补丁原文不能为空")
        # Match logical lines while retaining the endings of this exact occurrence.
        pattern = re.compile(
            r"(?:\r\n|\r|\n)".join(
                re.escape(part) for part in re.split(r"\r\n|\r|\n", old)
            )
        )
        matches = list(pattern.finditer(content))
        if len(matches) != 1:
            raise ValueError("补丁原文必须唯一匹配，请补充上下文")
        match = matches[0]
        endings = re.findall(r"\r\n|\r|\n", match[0])
        nearby = re.search(r"\r\n|\r|\n", content[match.start() :])
        ending = endings[-1] if endings else nearby[0] if nearby else "\n"
        old_lines = re.split(r"\r\n|\r|\n", match[0])
        new_lines = re.split(r"\r\n|\r|\n", new)
        new_endings = [ending] * (len(new_lines) - 1)
        for operation, start, stop, first, last in difflib.SequenceMatcher(
            a=old_lines, b=new_lines, autojunk=False
        ).get_opcodes():
            if operation in ("equal", "replace"):
                for previous, current in zip(range(start, stop), range(first, last)):
                    if previous < len(endings) and current < len(new_endings):
                        new_endings[current] = endings[previous]
        new = "".join(
            line + (new_endings[index] if index < len(new_endings) else "")
            for index, line in enumerate(new_lines)
        )
        content = content[: match.start()] + new + content[match.end() :]
    updated = marker + content.encode("utf-8" if codec == "utf-8-sig" else codec)
    if arguments.get("format"):
        parse_document(updated, arguments["format"], codec)
    return updated, {
        "sha256": actual,
        "result_sha256": hashlib.sha256(updated).hexdigest(),
        "encoding": codec,
        "bom": bool(marker),
        "diff": "".join(
            difflib.unified_diff(
                original.splitlines(keepends=True),
                content.splitlines(keepends=True),
                fromfile=str(name),
                tofile=str(name),
            )
        ),
    }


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

IPV4_RE = re.compile(
    r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}"
    r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?::\d{1,5})?(?![\d.])"
)
IPV6_CANDIDATE_RE = re.compile(
    r"(?<![A-Za-z0-9_.])"
    r"(?:\[(?P<bracketed>[0-9a-fA-F:.]{2,45}(?:%[A-Za-z0-9_.-]+)?)\](?::\d{1,5})?"
    r"|(?P<plain>(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F:.]{1,15}(?:%[A-Za-z0-9_.-]+)?))"
    r"(?![A-Za-z0-9_.:])"
)
HOST_USER_PATH_RE = re.compile(
    r"([A-Za-z]:[/\\]Users[/\\]|/Users/|/home/)([^/\\:\s\"']+)", re.I
)
URI_CRED_RE = re.compile(
    r"(?<![A-Za-z0-9+.-])([A-Za-z0-9+.-]+://)([^\s/@:\"']+:[^\s/@\"']+)@"
)
BEARER_RE = re.compile(r"\b(Bearer)\s+[A-Za-z0-9._~+/=-]{8,}", re.I)
PREFIXED_SECRET_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,})\b"
)
_SECRET_KEY_BODY = (
    r"(?:password|passwd|pwd|secret|api[_-]?key|apikey|access[_-]?key|secret[_-]?key|"
    r"private[_-]?key|auth[_-]?token|access[_-]?token|refresh[_-]?token|bot[_-]?token|"
    r"webhook[_-]?url|passphrase|credential|credentials)"
)
KV_SECRET_RE = re.compile(
    r"(?im)("
    r"(?:^[-*\s]*[\"']?(?:[A-Za-z0-9_.-]*[._-])?(?:"
    + _SECRET_KEY_BODY
    + r"|token)[\"']?"
    r"|(?<![A-Za-z0-9_.-])(?:[\"'](?:[A-Za-z0-9_.-]*[._-])?(?:"
    + _SECRET_KEY_BODY
    + r"|token)[\"']"
    r"|[A-Za-z0-9_.-]*" + _SECRET_KEY_BODY + r"|[A-Za-z0-9_.-]*token))"
    r"\s*[:=]\s*)"
    r"(?:\"((?:\\[^\r\n]|[^\\\r\n\"])*)\"|'((?:\\[^\r\n]|[^\\\r\n'])*)'|([^\s,;#\r\n}\]]+))"
)
SENSITIVE_KEY_RE = re.compile(r"(?:^|[._-])(?:" + _SECRET_KEY_BODY + r"|token)$", re.I)
VERSION_KEYS = frozenset(
    {
        "version",
        "versions",
        "game_version",
        "loader_version",
        "probe_version",
        "mc_version",
        "java_version",
        "protocol",
        "protocol_version",
    }
)
STATUS_HIDDEN_KEYS = frozenset(
    {"directory", "canonical_directory", "configured_java", "world_tools_java"}
)


def _is_valid_ipv6(candidate):
    address = candidate.split("%", 1)[0]
    if not any(ch in "0123456789abcdefABCDEF" for ch in address):
        return False
    try:
        ipaddress.IPv6Address(address)
        return True
    except ValueError:
        return False


def _replace_ipv6(match):
    candidate = match.group("bracketed") or match.group("plain") or ""
    return "[已脱敏IP]" if _is_valid_ipv6(candidate) else match.group(0)


def _replace_kv_secret(match):
    prefix = match.group(1)
    if match.group(2) is not None:
        raw = match.group(2)
        if not raw.strip() or raw.strip().lower() in {
            "null",
            "none",
            "true",
            "false",
            "[已脱敏",
        }:
            return match.group(0)
        return f'{prefix}"[已脱敏]"'
    if match.group(3) is not None:
        raw = match.group(3)
        if not raw.strip() or raw.strip().lower() in {
            "null",
            "none",
            "true",
            "false",
            "[已脱敏",
        }:
            return match.group(0)
        return f"{prefix}'[已脱敏]'"
    raw = match.group(4) or ""
    if not raw.strip() or raw.strip().lower() in {
        "null",
        "none",
        "true",
        "false",
        "[已脱敏",
    }:
        return match.group(0)
    return f"{prefix}[已脱敏]"


def redact_ask_text(text, *, preserve_versions=False):
    if not text:
        return text
    text = PRIVATE_KEY_RE.sub("[已脱敏私钥]", text)
    text = IPV6_CANDIDATE_RE.sub(_replace_ipv6, text)
    if not preserve_versions:
        text = IPV4_RE.sub("[已脱敏IP]", text)
    text = HOST_USER_PATH_RE.sub(r"\1[已脱敏]", text)
    if "://" in text:
        text = URI_CRED_RE.sub(r"\1[已脱敏]@", text)
    text = BEARER_RE.sub(r"\1 [已脱敏]", text)
    text = PREFIXED_SECRET_RE.sub("[已脱敏]", text)
    text = KV_SECRET_RE.sub(_replace_kv_secret, text)
    return text


def is_sensitive_key(key):
    return bool(isinstance(key, str) and SENSITIVE_KEY_RE.search(key.strip()))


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


def sanitize_ask_data(value, *, key=None, hide_status_paths=False):
    if isinstance(value, str):
        if value.lstrip().startswith(("{", "[")):
            try:
                structured = json.loads(value)
            except json.JSONDecodeError:
                pass
            else:
                if isinstance(structured, (dict, list)):
                    return json.dumps(
                        sanitize_ask_data(
                            structured, hide_status_paths=hide_status_paths
                        ),
                        ensure_ascii=False,
                    )
        return redact_ask_text(
            value, preserve_versions=bool(key and key.lower() in VERSION_KEYS)
        )
    if isinstance(value, list):
        return [
            sanitize_ask_data(item, key=key, hide_status_paths=hide_status_paths)
            for item in value
        ]
    if isinstance(value, dict):
        if isinstance(value.get("path"), str) and is_sensitive_path(value["path"]):
            return {
                "path": redact_ask_text(value["path"]),
                "redacted": True,
                "text": "[已屏蔽敏感文件]",
            }
        cleaned = {}
        for item_key, item_value in value.items():
            if hide_status_paths and item_key in STATUS_HIDDEN_KEYS:
                continue
            safe_key = (
                redact_ask_text(item_key) if isinstance(item_key, str) else item_key
            )
            if is_sensitive_key(item_key):
                if isinstance(item_value, str):
                    cleaned[safe_key] = (
                        "[已脱敏]"
                        if item_value.strip()
                        and item_value.strip().lower() not in {"null", "none"}
                        else item_value
                    )
                    continue
                if isinstance(item_value, (int, float)) and not isinstance(
                    item_value, bool
                ):
                    cleaned[safe_key] = "[已脱敏]"
                    continue
            cleaned[safe_key] = sanitize_ask_data(
                item_value,
                key=item_key if isinstance(item_key, str) else None,
                hide_status_paths=hide_status_paths,
            )
        return cleaned
    return value
