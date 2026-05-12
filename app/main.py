from __future__ import annotations

import csv
import io
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import platform
import re
import shutil
import socket
import subprocess
import threading
import time
import uuid
import zipfile
from collections import Counter, deque
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import psutil
from fastapi import FastAPI, File, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from openpyxl import load_workbook


ROOT_DIR = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT_DIR / "web"
ASSET_DIR = WEB_DIR / "assets"
DATA_DIR = ROOT_DIR / "data"
LOG_DIR = ROOT_DIR / "logs"
RUNTIME_DIR = ROOT_DIR / "runtime"
UPLOAD_DIR = ROOT_DIR / "uploads"
BACKUP_DIR = ROOT_DIR / "backups"
BUNDLE_DIR = LOG_DIR / "bundles"
TABLE_UPLOAD_DIR = UPLOAD_DIR / "tables"
TABLE_RUNTIME_DIR = RUNTIME_DIR / "tables"

NODE_STATE_FILE = DATA_DIR / "node_state.json"
TRACE_RECORD_FILE = DATA_DIR / "trace_records.json"
UPGRADE_TASK_FILE = DATA_DIR / "upgrade_tasks.json"
TABLE_TASK_FILE = DATA_DIR / "table_tasks.json"
EDGE_APP_PROFILE_FILE = DATA_DIR / "edge_app_profile.json"
MAINTENANCE_LOG_FILE = LOG_DIR / "edge-maintain-win.log"
EDGE_RUNTIME_SAMPLE_LOG = LOG_DIR / "edge-function-service.log"

DEFAULT_SOFTWARE_VERSION = "0.1.0"
WINDOWS_UPGRADE_STRATEGY = "zip"
PROCESS_KEYWORD_PATTERN = re.compile(r"(lung|pulmonary|spiro|spirom|respir|breath)", re.IGNORECASE)
LOG_LEVEL_PATTERN = re.compile(r"\[(INFO|WARN|WARNING|ERROR|CRITICAL|DEBUG)\]", re.IGNORECASE)
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
IGNORED_PROCESS_NAMES = {"pwsh.exe", "powershell.exe", "python.exe", "pythonw.exe", "node.exe", "msedge.exe", "chrome.exe"}

FILE_LOCK = threading.Lock()
CACHE_LOCK = threading.Lock()
PROCESS_SCAN_LOCK = threading.Lock()
LOGGER = logging.getLogger("edge-maintain-win")
PROCESS_CACHE: dict[str, Any] = {"expiresAt": 0.0, "profileKey": "", "items": []}

DEFAULT_PROFILE = {
    "appName": "边缘计算管理模块",
    "processPattern": "lung|pulmonary|spiro|respir",
    "executablePath": "",
    "installDir": "",
    "versionFile": "",
    "startupCommand": "",
    "inferenceCommand": "",
    "inferenceWorkDir": "",
    "inferenceExpectPattern": "",
    "inferenceTimeoutSec": 60,
    "autoInferenceAfterUpgrade": False,
    "logPaths": [
        str(Path(os.environ.get("ProgramData", "C:\\ProgramData")) / "EdgeApp" / "logs" / "app.log"),
        str(Path(os.environ.get("ProgramData", "C:\\ProgramData")) / "EdgeApp" / "logs" / "error.log"),
        str(Path("logs") / "edge-function-service.log"),
    ],
    "notes": "将可执行路径、安装目录、版本文件和日志路径替换为真实边缘计算管理模块配置即可接入。",
    "upgradeStrategy": WINDOWS_UPGRADE_STRATEGY,
}


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def setup_logging() -> None:
    ensure_dir(LOG_DIR)
    if LOGGER.handlers:
        return
    LOGGER.setLevel(logging.INFO)
    handler = RotatingFileHandler(MAINTENANCE_LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    LOGGER.addHandler(handler)
    LOGGER.propagate = False


def log_line(level: str, message: str) -> None:
    getattr(LOGGER, level.lower(), LOGGER.info)(message)


def read_json_file(path: Path, default: Any) -> Any:
    if not path.exists():
        return json.loads(json.dumps(default))
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return json.loads(json.dumps(default))


def write_json_file(path: Path, data: Any) -> None:
    with FILE_LOCK:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def success_response(datas: dict[str, Any]) -> JSONResponse:
    return JSONResponse({"resp_code": 0, "resp_msg": "success", "resp_target": "null", "datas": datas})


def error_response(message: str, status_code: int = 400, datas: dict[str, Any] | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"resp_code": -1, "resp_msg": message, "resp_target": "null", "datas": datas or {}},
    )


def seed_text_file(path: Path, content: str) -> None:
    if not path.exists() or path.stat().st_size == 0:
        path.write_text(content, encoding="utf-8")


def default_node_state() -> dict[str, Any]:
    hostname = socket.gethostname()
    return {
        "nodeId": f"win-{hostname.lower()}",
        "nodeMode": "windows-local",
        "hostname": hostname,
        "softwareVersion": DEFAULT_SOFTWARE_VERSION,
        "createdAt": now_text(),
        "updatedAt": now_text(),
        "heartbeatCount": 0,
        "lastHeartbeatAt": "",
        "healthStatus": "warning",
        "healthSummary": "等待识别本机边缘计算管理模块。",
        "configBaselineAt": "",
        "configBaselineVersion": "",
        "lastValidationAt": "",
        "validationStatus": "waiting",
        "lastPatrolAt": "",
        "patrolStatus": "waiting",
        "lastInferenceAt": "",
        "inferenceStatus": "waiting",
        "lastInferenceSummary": "尚未执行推理测试。",
        "latestPackage": None,
        "latestTableTask": None,
    }


def normalize_profile(data: dict[str, Any]) -> dict[str, Any]:
    profile = dict(DEFAULT_PROFILE)
    profile.update(data or {})
    log_paths = profile.get("logPaths") or []
    if not isinstance(log_paths, list):
        log_paths = []
    cleaned = []
    for item in log_paths:
        value = str(item).strip()
        if value and value not in cleaned:
            cleaned.append(value)
    profile["logPaths"] = cleaned or list(DEFAULT_PROFILE["logPaths"])
    profile["upgradeStrategy"] = WINDOWS_UPGRADE_STRATEGY
    profile["inferenceCommand"] = str(profile.get("inferenceCommand") or "").strip()
    profile["inferenceWorkDir"] = str(profile.get("inferenceWorkDir") or "").strip()
    profile["inferenceExpectPattern"] = str(profile.get("inferenceExpectPattern") or "").strip()
    try:
        timeout_value = int(profile.get("inferenceTimeoutSec") or DEFAULT_PROFILE["inferenceTimeoutSec"])
    except (TypeError, ValueError):
        timeout_value = int(DEFAULT_PROFILE["inferenceTimeoutSec"])
    profile["inferenceTimeoutSec"] = max(5, min(600, timeout_value))
    auto_inference_value = profile.get("autoInferenceAfterUpgrade", DEFAULT_PROFILE["autoInferenceAfterUpgrade"])
    if isinstance(auto_inference_value, bool):
        profile["autoInferenceAfterUpgrade"] = auto_inference_value
    else:
        profile["autoInferenceAfterUpgrade"] = str(auto_inference_value).strip().lower() in {"1", "true", "yes", "on"}
    return profile


def profile_is_default_placeholder(profile: dict[str, Any]) -> bool:
    return normalize_profile(profile) == normalize_profile(DEFAULT_PROFILE)


def load_node_state() -> dict[str, Any]:
    data = read_json_file(NODE_STATE_FILE, default_node_state())
    base = default_node_state()
    base.update(data or {})
    return base


def save_node_state(state: dict[str, Any]) -> dict[str, Any]:
    state["updatedAt"] = now_text()
    write_json_file(NODE_STATE_FILE, state)
    return state


def load_trace_records() -> list[dict[str, Any]]:
    data = read_json_file(TRACE_RECORD_FILE, [])
    return data if isinstance(data, list) else []


def save_trace_records(records: list[dict[str, Any]]) -> None:
    write_json_file(TRACE_RECORD_FILE, records)


def load_upgrade_tasks() -> list[dict[str, Any]]:
    data = read_json_file(UPGRADE_TASK_FILE, [])
    return data if isinstance(data, list) else []


def save_upgrade_tasks(tasks: list[dict[str, Any]]) -> None:
    write_json_file(UPGRADE_TASK_FILE, tasks)


def load_table_tasks() -> list[dict[str, Any]]:
    data = read_json_file(TABLE_TASK_FILE, [])
    return data if isinstance(data, list) else []


def save_table_tasks(tasks: list[dict[str, Any]]) -> None:
    write_json_file(TABLE_TASK_FILE, tasks)


def load_profile() -> dict[str, Any]:
    return normalize_profile(read_json_file(EDGE_APP_PROFILE_FILE, DEFAULT_PROFILE))


def save_profile(profile: dict[str, Any]) -> dict[str, Any]:
    normalized = normalize_profile(profile)
    write_json_file(EDGE_APP_PROFILE_FILE, normalized)
    return normalized


def append_trace_record(category: str, content: str, result: str) -> dict[str, Any]:
    records = load_trace_records()
    item = {"time": now_text(), "category": category, "content": content, "result": result}
    records.append(item)
    save_trace_records(records)
    return item


def append_upgrade_task_record(channel: str, action: str, target: str, status: str, summary: str, output: str) -> dict[str, Any]:
    tasks = load_upgrade_tasks()
    task = {
        "id": uuid.uuid4().hex[:12],
        "time": now_text(),
        "channel": channel,
        "action": action,
        "target": target,
        "status": status,
        "summary": summary,
        "output": output,
    }
    tasks.append(task)
    save_upgrade_tasks(tasks)
    return task


def append_table_task_record(task: dict[str, Any]) -> dict[str, Any]:
    tasks = load_table_tasks()
    tasks.append(task)
    save_table_tasks(tasks)
    return task


def update_node_state_checkpoint(**kwargs: Any) -> dict[str, Any]:
    state = load_node_state()
    state.update(kwargs)
    return save_node_state(state)


def read_first_line(path_text: str) -> str:
    path = Path(path_text)
    if not path.exists():
        return ""
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            return handle.readline().strip()
    except Exception:
        return ""


def tail_file(path_text: str, line_count: int = 8) -> str:
    path = Path(path_text)
    if not path.exists():
        return "log file not found"
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            return "".join(deque(handle, maxlen=line_count)).strip() or "log file is empty"
    except Exception as exc:
        return f"failed to read log: {exc}"


def parse_log_level(line: str) -> str:
    match = LOG_LEVEL_PATTERN.search(line)
    if not match:
        return "info"
    level = match.group(1).lower()
    return "warning" if level == "warning" else level


def format_elapsed(start_time: float | None) -> str:
    if not start_time:
        return "-"
    seconds = max(0, int(time.time() - start_time))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def sanitize_table_headers(headers: list[Any], width: int) -> list[str]:
    values = list(headers or [])
    if len(values) < width:
        values.extend([""] * (width - len(values)))
    normalized: list[str] = []
    seen: Counter[str] = Counter()
    for index in range(width):
        raw = str(values[index] if index < len(values) else "").strip()
        header = raw or f"column_{index + 1}"
        seen[header] += 1
        if seen[header] > 1:
            header = f"{header}_{seen[header]}"
        normalized.append(header)
    return normalized


def rows_to_preview(rows: list[list[Any]], headers: list[str], limit: int = 8) -> list[dict[str, str]]:
    preview: list[dict[str, str]] = []
    for row in rows[:limit]:
        cells = list(row)
        if len(cells) < len(headers):
            cells.extend([""] * (len(headers) - len(cells)))
        preview.append({header: str(cells[index] or "") for index, header in enumerate(headers)})
    return preview


def read_csv_table(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    encoding_used = "utf-8-sig"
    decoded_text = ""
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            decoded_text = raw.decode(encoding)
            encoding_used = encoding
            break
        except UnicodeDecodeError:
            continue
    if not decoded_text:
        decoded_text = raw.decode("latin-1", errors="ignore")
        encoding_used = "latin-1"

    sample = decoded_text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel

    reader = csv.reader(io.StringIO(decoded_text), dialect)
    all_rows = [[str(cell or "").strip() for cell in row] for row in reader]
    non_empty_rows = [row for row in all_rows if any(str(cell).strip() for cell in row)]
    if not non_empty_rows:
        headers: list[str] = []
        data_rows: list[list[str]] = []
    else:
        headers = sanitize_table_headers(non_empty_rows[0], max(len(non_empty_rows[0]), 1))
        data_rows = non_empty_rows[1:]
    max_width = len(headers)
    if not max_width and data_rows:
        max_width = max(len(row) for row in data_rows)
        headers = sanitize_table_headers([], max_width)
    missing_cell_count = 0
    for row in data_rows:
        padded = list(row) + [""] * max(0, len(headers) - len(row))
        missing_cell_count += sum(1 for cell in padded[: len(headers)] if not str(cell).strip())
    return {
        "fileType": "csv",
        "encoding": encoding_used,
        "delimiter": getattr(dialect, "delimiter", ","),
        "sheetName": "CSV",
        "worksheetNames": ["CSV"],
        "headers": headers,
        "columnCount": len(headers),
        "rowCount": len(data_rows),
        "missingCellCount": missing_cell_count,
        "previewRows": rows_to_preview(data_rows, headers),
    }


def read_excel_table(path: Path) -> dict[str, Any]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    sheet = workbook.active
    worksheet_names = list(workbook.sheetnames)
    non_empty_rows: list[list[str]] = []
    for row in sheet.iter_rows(values_only=True):
        values = [str(cell).strip() if cell is not None else "" for cell in row]
        if any(values):
            non_empty_rows.append(values)

    if not non_empty_rows:
        headers: list[str] = []
        data_rows: list[list[str]] = []
    else:
        headers = sanitize_table_headers(non_empty_rows[0], max(len(non_empty_rows[0]), 1))
        data_rows = non_empty_rows[1:]
    max_width = len(headers)
    if not max_width and data_rows:
        max_width = max(len(row) for row in data_rows)
        headers = sanitize_table_headers([], max_width)
    missing_cell_count = 0
    for row in data_rows:
        padded = list(row) + [""] * max(0, len(headers) - len(row))
        missing_cell_count += sum(1 for cell in padded[: len(headers)] if not str(cell).strip())
    result = {
        "fileType": "excel",
        "encoding": "binary",
        "delimiter": "",
        "sheetName": sheet.title,
        "worksheetNames": worksheet_names,
        "headers": headers,
        "columnCount": len(headers),
        "rowCount": len(data_rows),
        "missingCellCount": missing_cell_count,
        "previewRows": rows_to_preview(data_rows, headers),
    }
    workbook.close()
    return result


def analyze_table_file(path: Path) -> dict[str, Any]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return read_csv_table(path)
    if suffix in {".xlsx", ".xlsm"}:
        return read_excel_table(path)
    raise RuntimeError("当前仅支持 CSV 和 Excel（.xlsx / .xlsm）文件。")


def system_drive() -> str:
    return os.environ.get("SystemDrive", "C:") + "\\"


def first_ipv4() -> str:
    for _, addrs in psutil.net_if_addrs().items():
        for addr in addrs:
            if addr.family == socket.AF_INET and addr.address != "127.0.0.1":
                return addr.address
    return "127.0.0.1"


def list_interfaces() -> list[dict[str, Any]]:
    interfaces = []
    stats = psutil.net_if_stats()
    for name, addrs in psutil.net_if_addrs().items():
        ipv4 = "-"
        mac = "-"
        for addr in addrs:
            if addr.family == socket.AF_INET and addr.address:
                ipv4 = addr.address
            elif getattr(psutil, "AF_LINK", object()) == addr.family:
                mac = addr.address
        interfaces.append({"name": name, "ipv4": ipv4, "mac": mac, "state": "up" if stats.get(name) and stats[name].isup else "down"})
    return interfaces


def common_scan_roots(profile: dict[str, Any]) -> list[Path]:
    roots = []
    for env_name in ("ProgramFiles", "ProgramFiles(x86)", "ProgramData", "LOCALAPPDATA", "APPDATA"):
        value = os.environ.get(env_name)
        if value:
            roots.append(Path(value))
    for value in (profile.get("executablePath"), profile.get("installDir"), profile.get("versionFile")):
        if value:
            candidate = Path(str(value))
            roots.append(candidate.parent if candidate.suffix else candidate)
    unique_roots = []
    for root in roots:
        if root.exists() and root not in unique_roots:
            unique_roots.append(root)
    return unique_roots


def limited_walk(root: Path, max_depth: int = 3) -> Iterable[tuple[Path, list[str], list[str]]]:
    root = root.resolve()

    def _on_error(_: OSError) -> None:
        return None

    for current, dirs, files in os.walk(root, onerror=_on_error):
        current_path = Path(current)
        try:
            depth = len(current_path.relative_to(root).parts)
        except ValueError:
            depth = 0
        dirs[:] = [item for item in dirs if not item.startswith(".")]
        if depth >= max_depth:
            dirs[:] = []
        yield current_path, dirs, files


def process_tokens_from_info(info: dict[str, Any]) -> list[str]:
    name = str(info.get("name") or "")
    exe = str(info.get("exe") or "")
    cmdline = info.get("cmdline") or []
    tokens = [name, exe, Path(exe).name if exe else "", Path(exe).stem if exe else ""]
    for token in cmdline:
        token = str(token)
        lowered = token.lower()
        if lowered.startswith("http://") or lowered.startswith("https://"):
            continue
        if any(lowered.endswith(ext) for ext in (".exe", ".bat", ".cmd", ".ps1", ".py")) or "\\" in token or "/" in token:
            tokens.append(token)
    return [item for item in tokens if item]


def detect_process_candidates(limit: int = 8) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for proc in psutil.process_iter(["pid", "name", "exe", "cmdline", "create_time"]):
        try:
            name = proc.info.get("name") or ""
            exe = proc.info.get("exe") or ""
            if name.lower() in IGNORED_PROCESS_NAMES:
                continue
            tokens = process_tokens_from_info(proc.info)
            blob = " ".join(tokens)
            cmdline = " ".join(proc.info.get("cmdline") or [])
            if PROCESS_KEYWORD_PATTERN.search(blob):
                candidates.append(
                    {
                        "summary": f"PID {proc.pid} | {name or '-'} | {Path(exe).name if exe else '-'} | {cmdline or exe or '-'}",
                        "name": name,
                        "exe": exe,
                        "cmdline": cmdline,
                    }
                )
        except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
    return candidates[:limit]


def detect_file_candidates(profile: dict[str, Any]) -> tuple[list[str], list[str]]:
    version_candidates: list[str] = []
    log_candidates: list[str] = []
    for root in common_scan_roots(profile):
        for current_path, _, files in limited_walk(root, max_depth=3):
            lowered_path = str(current_path).lower()
            for file_name in files:
                lowered_name = file_name.lower()
                full_path = str(current_path / file_name)
                if len(version_candidates) < 6 and (
                    lowered_name in {"version.txt", "product.version", "app.version"}
                    or ("version" in lowered_name and PROCESS_KEYWORD_PATTERN.search(full_path))
                ):
                    version_candidates.append(full_path)
                if len(log_candidates) < 8 and lowered_name.endswith(".log"):
                    if PROCESS_KEYWORD_PATTERN.search(full_path):
                        log_candidates.append(full_path)
            if len(version_candidates) >= 6 and len(log_candidates) >= 8:
                break
    return version_candidates, log_candidates


def auto_detect_profile(profile: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    detected = normalize_profile(profile)
    process_candidates = detect_process_candidates()
    version_candidates, log_candidates = detect_file_candidates(detected)
    executable_path = detected.get("executablePath") or ""
    install_dir = detected.get("installDir") or ""

    if process_candidates:
        chosen = process_candidates[0]
        exe = chosen.get("exe") or executable_path
        name = chosen.get("name") or Path(exe).stem or "edge-app"
        detected["processPattern"] = re.escape(Path(exe).stem or name)
        if exe:
            detected["executablePath"] = exe
            detected["installDir"] = str(Path(exe).parent)
            detected["startupCommand"] = f'"{exe}"'
            executable_path = exe
            install_dir = str(Path(exe).parent)

    candidate_root = Path(install_dir) if install_dir else (Path(executable_path).parent if executable_path else None)
    if candidate_root and candidate_root.exists():
        local_version = list(candidate_root.glob("**/version*.txt"))[:4]
        local_logs = list(candidate_root.glob("**/*.log"))[:6]
        version_candidates = [str(item) for item in local_version] + version_candidates
        log_candidates = [str(item) for item in local_logs] + log_candidates

    if version_candidates:
        detected["versionFile"] = version_candidates[0]
    if log_candidates:
        unique_logs = []
        for item in log_candidates:
            if item not in unique_logs:
                unique_logs.append(item)
        detected["logPaths"] = unique_logs[:6]

    detection = {
        "processCandidates": [{"summary": item["summary"]} for item in process_candidates],
        "versionCandidates": [{"summary": item} for item in version_candidates[:6]],
        "logCandidates": [{"summary": item} for item in log_candidates[:8]],
        "summary": "已根据当前 Windows 环境自动识别并回填边缘计算管理模块候选配置。"
        if process_candidates or version_candidates or log_candidates
        else "当前没有找到明显的边缘计算管理模块候选进程或日志，请手动填写。",
    }
    return save_profile(detected), detection


def normalized_windows_path(value: str) -> str:
    if not value:
        return ""
    try:
        return os.path.normcase(os.path.abspath(value))
    except Exception:
        return value.lower()


def matches_process_info(info: dict[str, Any], profile: dict[str, Any]) -> bool:
    if str(info.get("name") or "").lower() in IGNORED_PROCESS_NAMES:
        return False
    blob = " ".join(process_tokens_from_info(info))
    executable_path = str(profile.get("executablePath") or "").strip().lower()
    process_pattern = str(profile.get("processPattern") or "").strip()
    current_exe = str(info.get("exe") or "").strip()
    if executable_path and current_exe and normalized_windows_path(current_exe) == normalized_windows_path(executable_path):
        return True
    return re.search(process_pattern, blob, re.IGNORECASE) is not None if process_pattern else False


def profile_process_cache_key(profile: dict[str, Any]) -> str:
    return json.dumps(
        {
            "processPattern": profile.get("processPattern") or "",
            "executablePath": profile.get("executablePath") or "",
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def get_edge_processes(profile: dict[str, Any], limit: int = 6) -> list[dict[str, Any]]:
    cache_key = profile_process_cache_key(profile)
    now = time.time()
    with CACHE_LOCK:
        if PROCESS_CACHE["profileKey"] == cache_key and PROCESS_CACHE["expiresAt"] > now:
            return PROCESS_CACHE["items"][:limit]

    with PROCESS_SCAN_LOCK:
        with CACHE_LOCK:
            if PROCESS_CACHE["profileKey"] == cache_key and PROCESS_CACHE["expiresAt"] > time.time():
                return PROCESS_CACHE["items"][:limit]

        scan_limit = max(limit, 6)
        processes = []
        for proc in psutil.process_iter(["pid", "name", "exe", "cmdline", "create_time", "memory_info"]):
            if not matches_process_info(proc.info, profile):
                continue
            try:
                cmdline = " ".join(proc.info.get("cmdline") or [])
                mem_mb = (proc.info.get("memory_info").rss / 1024 / 1024) if proc.info.get("memory_info") else 0.0
                summary = (
                    f"PID {proc.pid} | {proc.info.get('name') or '-'} | "
                    f"已运行 {format_elapsed(proc.info.get('create_time'))} | 内存 {mem_mb:.1f} MB | "
                    f"{cmdline or proc.info.get('exe') or '-'}"
                )
                processes.append({"pid": proc.pid, "name": proc.info.get("name") or "", "exe": proc.info.get("exe") or "", "summary": summary})
            except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
                continue
            if len(processes) >= scan_limit:
                break
        with CACHE_LOCK:
            PROCESS_CACHE["profileKey"] = cache_key
            PROCESS_CACHE["expiresAt"] = time.time() + 3
            PROCESS_CACHE["items"] = processes
        return processes[:limit]


def current_software_version(profile: dict[str, Any]) -> str:
    version = read_first_line(str(profile.get("versionFile") or "")) if profile.get("versionFile") else ""
    return version or load_node_state().get("softwareVersion") or DEFAULT_SOFTWARE_VERSION


def build_edge_app_snapshot() -> dict[str, Any]:
    profile = load_profile()
    node_state = load_node_state()
    processes = get_edge_processes(profile)
    runtime = {
        "status": "running" if processes else "waiting",
        "detected": bool(processes),
        "instanceCount": len(processes),
        "version": current_software_version(profile),
        "versionSource": profile.get("versionFile") or "node_state.softwareVersion",
        "monitoredAt": now_text(),
        "availableLogCount": 0,
        "lastInferenceAt": node_state.get("lastInferenceAt") or "-",
        "inferenceStatus": node_state.get("inferenceStatus") or "waiting",
        "lastInferenceSummary": node_state.get("lastInferenceSummary") or "尚未执行推理测试。",
    }
    logs = []
    for log_path in profile.get("logPaths", []):
        exists = Path(log_path).exists()
        if exists:
            runtime["availableLogCount"] += 1
        logs.append({"path": log_path, "status": "ready" if exists else "missing", "preview": tail_file(log_path, 8)})
    return {"profile": profile, "runtime": runtime, "processes": [{"summary": item["summary"]} for item in processes], "logs": logs}


def build_node_snapshot() -> dict[str, Any]:
    node_state = load_node_state()
    profile = load_profile()
    software_version = current_software_version(profile)
    cpu_usage = psutil.cpu_percent(interval=0.1)
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage(system_drive())
    edge_running = bool(get_edge_processes(profile, limit=2))

    node_state["softwareVersion"] = software_version
    node_state["healthStatus"] = "healthy" if edge_running else "warning"
    node_state["healthSummary"] = "边缘计算管理模块运行正常。" if edge_running else "暂未识别到边缘计算管理模块进程。"
    save_node_state(node_state)

    node = {
        **node_state,
        "ip": first_ipv4(),
        "hostname": socket.gethostname(),
        "distro": f"{platform.system()} {platform.release()}",
        "kernel": platform.version(),
        "arch": platform.machine() or "x64",
        "cpuModel": platform.processor() or "Windows CPU",
        "cpuCores": psutil.cpu_count(logical=True) or 0,
    }
    resources = {
        "cpuUsage": cpu_usage,
        "memoryUsage": memory.percent,
        "diskUsage": disk.percent,
        "memoryUsedMb": memory.used / 1024 / 1024,
        "memoryTotalMb": memory.total / 1024 / 1024,
        "diskUsedGb": disk.used / 1024 / 1024 / 1024,
        "diskTotalGb": disk.total / 1024 / 1024 / 1024,
        "loadAverage": "N/A",
    }
    metrics = [
        {"label": "CPU 负载", "percent": cpu_usage, "detail": "Windows 本机处理器占用率。"},
        {"label": "内存占用", "percent": memory.percent, "detail": "本机内存资源使用情况。"},
        {"label": "磁盘占用", "percent": disk.percent, "detail": f"{system_drive()} 容量使用率。"},
        {"label": "软件进程占用", "percent": 100.0 if edge_running else 15.0, "detail": "用于快速判断边缘计算管理模块是否在运行。"},
    ]
    return {"node": node, "resources": resources, "metrics": metrics, "interfaces": list_interfaces()}


def build_node_services() -> dict[str, Any]:
    profile = load_profile()
    processes = get_edge_processes(profile, limit=3)
    services = [
        {"name": "edge-maintain-win-api", "label": "本地 Web 服务", "status": "running", "source": "process", "count": 1, "detail": "边缘计算管理模块运维系统本地接口入口。"},
        {"name": "edge-function-software", "label": "边缘计算管理模块进程", "status": "running" if processes else "waiting", "source": "process", "count": len(processes), "detail": "根据进程匹配和可执行路径识别本机边缘计算管理模块。"},
        {"name": "upgrade-package-cache", "label": "升级包缓存", "status": "ready" if UPLOAD_DIR.exists() else "missing", "source": "filesystem", "count": len(list(UPLOAD_DIR.glob('*.zip'))), "detail": "用于存放本地 ZIP 升级包。"},
        {"name": "table-upload-cache", "label": "表格处理缓存", "status": "ready" if TABLE_UPLOAD_DIR.exists() else "missing", "source": "filesystem", "count": len(list(TABLE_UPLOAD_DIR.glob('*'))), "detail": "用于存放 CSV 和 Excel 上传文件及处理缓存。"},
        {"name": "log-bundle-store", "label": "日志归档存储", "status": "ready" if BUNDLE_DIR.exists() else "missing", "source": "filesystem", "count": len(list(BUNDLE_DIR.glob('*.zip'))), "detail": "用于打包保存边缘计算管理模块和运维系统日志。"},
        {"name": "trace-store", "label": "追溯记录存储", "status": "ready" if TRACE_RECORD_FILE.exists() else "missing", "source": "filesystem", "count": len(load_trace_records()), "detail": "记录升级、巡检、验证和配置调整留痕。"},
    ]
    return {"services": services, "totalSize": len(services)}


def collect_log_sources() -> list[dict[str, Any]]:
    profile = load_profile()
    sources = [{"name": "运维系统日志", "path": str(MAINTENANCE_LOG_FILE), "description": "边缘计算管理模块运维系统自身运行日志。"}]
    for index, path_text in enumerate(profile.get("logPaths", []), 1):
        sources.append({"name": f"边缘计算管理模块日志 {index}", "path": path_text, "description": "边缘计算管理模块运行或错误日志。"})
    normalized = []
    seen = set()
    for item in sources:
        if item["path"] in seen:
            continue
        seen.add(item["path"])
        normalized.append(item)
    return normalized


def build_log_snapshot() -> dict[str, Any]:
    sources = []
    issues = []
    recent = []
    level_counter: Counter[str] = Counter()

    for source in collect_log_sources():
        path = Path(source["path"])
        preview = tail_file(str(path), 20)
        exists = path.exists()
        lines = preview.splitlines() if exists else []
        for line in lines[-12:]:
            level = parse_log_level(line)
            level_counter[level] += 1
            recent.append({"source": source["name"], "level": level, "line": line})
            if level in {"warning", "error", "critical"} and len(issues) < 10:
                issues.append({"source": source["name"], "level": level, "line": line})
        sources.append(
            {
                "name": source["name"],
                "path": source["path"],
                "status": "ready" if exists else "missing",
                "description": source["description"],
                "count": len(lines),
            }
        )

    summary = {
        "sourceCount": len(sources),
        "issueCount": len(issues),
        "errorCount": level_counter.get("error", 0) + level_counter.get("critical", 0),
        "warningCount": level_counter.get("warning", 0),
        "health": "healthy" if not issues else ("warning" if level_counter.get("critical", 0) == 0 else "critical"),
    }
    return {"summary": summary, "sources": sources, "issues": issues, "recent": recent[-20:]}


def build_upgrade_snapshot() -> dict[str, Any]:
    tasks = load_upgrade_tasks()
    node_state = load_node_state()
    profile = load_profile()
    channels = [
        {
            "name": "本地 ZIP 升级",
            "key": "local-upgrade",
            "status": "ready",
            "entry": "POST /action/upgradePackage + maintenanceAction?action=local-upgrade",
            "description": "上传 ZIP 升级包后覆盖安装目录并尝试重启边缘计算管理模块。",
        },
        {
            "name": "重启软件",
            "key": "restart-software",
            "status": "ready",
            "entry": "maintenanceAction?action=restart-software",
            "description": "停止并重新拉起边缘计算管理模块进程。",
        },
        {
            "name": "打包日志",
            "key": "collect-logs",
            "status": "ready",
            "entry": "maintenanceAction?action=collect-logs",
            "description": "将边缘计算管理模块日志和运维日志打成 ZIP 包。",
        },
        {
            "name": "推理测试",
            "key": "run-inference-test",
            "status": "ready" if profile.get("inferenceCommand") else "waiting",
            "entry": "maintenanceAction?action=run-inference-test",
            "description": "执行边缘计算管理模块推理测试命令，并把结果写入任务与追溯记录。",
        },
    ]
    status_counter = Counter(item.get("status", "waiting") for item in tasks)
    summary = {
        "totalCount": len(tasks),
        "completedCount": status_counter.get("completed", 0),
        "waitingCount": status_counter.get("waiting", 0),
        "failedCount": status_counter.get("failed", 0),
        "warningCount": status_counter.get("warning", 0),
        "health": "critical" if status_counter.get("failed", 0) else ("warning" if status_counter.get("warning", 0) else "healthy"),
    }
    return {
        "summary": summary,
        "channels": channels,
        "tasks": tasks,
        "latestPackage": node_state.get("latestPackage"),
        "latestInference": {
            "time": node_state.get("lastInferenceAt") or "-",
            "status": node_state.get("inferenceStatus") or "waiting",
            "summary": node_state.get("lastInferenceSummary") or "尚未执行推理测试。",
        },
    }


def build_table_snapshot() -> dict[str, Any]:
    tasks = load_table_tasks()
    node_state = load_node_state()
    latest_task = tasks[-1] if tasks else None
    type_counter = Counter(item.get("fileType", "unknown") for item in tasks)
    summary = {
        "totalCount": len(tasks),
        "csvCount": type_counter.get("csv", 0),
        "excelCount": type_counter.get("excel", 0),
        "totalRows": sum(int(item.get("rowCount", 0)) for item in tasks),
        "latestUploadedAt": latest_task.get("uploadedAt", "-") if latest_task else "-",
        "latestStatus": latest_task.get("status", "waiting") if latest_task else "waiting",
    }
    return {
        "summary": summary,
        "latestTask": latest_task or node_state.get("latestTableTask"),
        "tasks": list(reversed(tasks[-8:])),
        "supportedTypes": [".csv", ".xlsx", ".xlsm"],
    }


def build_trace_snapshot() -> dict[str, Any]:
    records = load_trace_records()
    tasks = load_upgrade_tasks()
    node_state = load_node_state()

    category_summary: dict[str, dict[str, Any]] = {}
    for record in records:
        category = record.get("category", "未分类")
        category_item = category_summary.setdefault(category, {"name": category, "count": 0, "lastTime": "", "lastResult": "", "status": "ready"})
        category_item["count"] += 1
        category_item["lastTime"] = record.get("time", "")
        category_item["lastResult"] = record.get("result", "")
        if record.get("result") == "失败":
            category_item["status"] = "warning"

    assets = [
        {"name": "节点状态", "status": "ready" if NODE_STATE_FILE.exists() else "missing", "detail": "记录本机资源、心跳和当前软件版本。", "path": str(NODE_STATE_FILE)},
        {"name": "追溯记录", "status": "ready" if TRACE_RECORD_FILE.exists() else "missing", "detail": "记录升级、巡检、验证和配置留痕。", "path": str(TRACE_RECORD_FILE)},
        {"name": "升级任务", "status": "ready" if UPGRADE_TASK_FILE.exists() else "missing", "detail": "记录升级包执行、重启和日志打包结果。", "path": str(UPGRADE_TASK_FILE)},
        {"name": "表格处理记录", "status": "ready" if TABLE_TASK_FILE.exists() else "missing", "detail": "记录 CSV / Excel 上传处理结果与预览摘要。", "path": str(TABLE_TASK_FILE)},
        {"name": "软件配置", "status": "ready" if EDGE_APP_PROFILE_FILE.exists() else "missing", "detail": "记录边缘计算管理模块进程匹配、安装目录和日志路径。", "path": str(EDGE_APP_PROFILE_FILE)},
        {"name": "日志归档目录", "status": "ready" if BUNDLE_DIR.exists() else "missing", "detail": "存放打包后的日志归档 ZIP。", "path": str(BUNDLE_DIR)},
    ]
    latest_upgrade = next((item for item in reversed(tasks) if item.get("action") == "local-upgrade"), None)
    checkpoints = [
        {"title": "节点建档", "status": "completed", "value": node_state.get("createdAt") or "-", "detail": "边缘计算管理模块运维系统在本机建档时间。"},
        {"title": "最近心跳", "status": "completed" if node_state.get("lastHeartbeatAt") else "waiting", "value": node_state.get("lastHeartbeatAt") or "-", "detail": f"累计 {node_state.get('heartbeatCount', 0)} 次本机心跳写入。"},
        {"title": "配置基线", "status": "completed" if node_state.get("configBaselineAt") else "waiting", "value": node_state.get("configBaselineAt") or "-", "detail": node_state.get("configBaselineVersion") or "尚未记录配置基线。"},
        {"title": "维护验证", "status": node_state.get("validationStatus") or "waiting", "value": node_state.get("lastValidationAt") or "-", "detail": "记录升级或维护后的验证确认时间。"},
        {"title": "推理测试", "status": node_state.get("inferenceStatus") or "waiting", "value": node_state.get("lastInferenceAt") or "-", "detail": node_state.get("lastInferenceSummary") or "尚未执行推理测试。"},
        {"title": "巡检记录", "status": node_state.get("patrolStatus") or "waiting", "value": node_state.get("lastPatrolAt") or "-", "detail": "记录本机边缘计算管理模块日常巡检时间。"},
        {"title": "最近升级", "status": latest_upgrade.get("status") if latest_upgrade else "waiting", "value": latest_upgrade.get("time") if latest_upgrade else "-", "detail": latest_upgrade.get("summary") if latest_upgrade else "尚未执行本地升级。"},
    ]
    summary = {
        "totalCount": len(records),
        "categoryCount": len(category_summary),
        "taskCount": len(tasks),
        "bundleCount": len(list(BUNDLE_DIR.glob("*.zip"))),
        "health": "warning" if any(item.get("status") == "warning" for item in category_summary.values()) else "healthy",
    }
    return {"summary": summary, "checkpoints": checkpoints, "categories": list(category_summary.values()), "assets": assets, "recent": list(reversed(records[-12:]))}


def stop_matching_processes(profile: dict[str, Any]) -> tuple[int, str]:
    stopped = 0
    for proc in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        if not matches_process_info(proc.info, profile):
            continue
        try:
            proc.terminate()
            proc.wait(timeout=5)
            stopped += 1
        except psutil.TimeoutExpired:
            proc.kill()
            stopped += 1
        except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
    return stopped, f"已停止 {stopped} 个匹配进程。"


def start_edge_software(profile: dict[str, Any]) -> str:
    startup_command = str(profile.get("startupCommand") or "").strip()
    if not startup_command:
        raise RuntimeError("未配置启动命令，无法重启边缘计算管理模块。")
    install_dir = str(profile.get("installDir") or "").strip()
    cwd = install_dir if install_dir and Path(install_dir).exists() else None
    subprocess.Popen(
        startup_command,
        cwd=cwd,
        shell=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
    )
    return f"已执行启动命令：{startup_command}"


def resolve_work_dir(*values: str) -> str | None:
    for value in values:
        candidate_text = str(value or "").strip()
        if not candidate_text:
            continue
        candidate = Path(candidate_text)
        if candidate.exists() and candidate.is_dir():
            return str(candidate)
    return None


def execute_inference_test(
    profile: dict[str, Any],
    *,
    action_name: str,
    channel: str,
    target: str | None = None,
    package_name: str | None = None,
) -> dict[str, Any]:
    command = str(profile.get("inferenceCommand") or "").strip()
    target_name = target or profile.get("appName", "边缘计算管理模块")
    run_at = now_text()
    if not command:
        summary = "未配置推理测试命令，无法执行升级后验证。"
        output = "请先在“边缘计算管理模块本体监控”里填写推理测试命令。"
        task = append_upgrade_task_record(channel, action_name, target_name, "warning", summary, output)
        update_node_state_checkpoint(lastInferenceAt=run_at, inferenceStatus="warning", lastInferenceSummary=summary)
        append_trace_record("推理测试", summary, "待确认")
        log_line("warning", summary)
        return {"status": "warning", "summary": summary, "output": output, "task": task, "runAt": run_at}

    timeout_sec = int(profile.get("inferenceTimeoutSec") or DEFAULT_PROFILE["inferenceTimeoutSec"])
    cwd = resolve_work_dir(str(profile.get("inferenceWorkDir") or ""), str(profile.get("installDir") or ""))
    expected_pattern = str(profile.get("inferenceExpectPattern") or "").strip()

    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            creationflags=CREATE_NO_WINDOW,
        )
        output = "\n".join([item for item in [result.stdout.strip(), result.stderr.strip()] if item]).strip() or "(no output)"
        status = "completed" if result.returncode == 0 else "failed"
        summary = "推理测试执行通过。"
        if result.returncode != 0:
            summary = f"推理测试执行失败，退出码 {result.returncode}。"
        elif expected_pattern and not re.search(expected_pattern, output, re.IGNORECASE):
            status = "failed"
            summary = f"推理测试输出未匹配预期内容：{expected_pattern}"
    except subprocess.TimeoutExpired:
        status = "failed"
        summary = f"推理测试超时，超过 {timeout_sec} 秒。"
        output = "推理测试命令执行超时。"
    except Exception as exc:
        status = "failed"
        summary = "推理测试执行异常。"
        output = str(exc)

    task = append_upgrade_task_record(channel, action_name, package_name or target_name, status, summary, output)
    update_node_state_checkpoint(lastInferenceAt=run_at, inferenceStatus=status, lastInferenceSummary=summary)
    append_trace_record("推理测试", summary, "完成" if status == "completed" else "失败")
    log_line("info" if status == "completed" else "error", f"{summary} output={output}")
    return {"status": status, "summary": summary, "output": output, "task": task, "runAt": run_at}


def merge_tree(source: Path, target: Path) -> None:
    ensure_dir(target)
    for item in source.rglob("*"):
        relative = item.relative_to(source)
        destination = target / relative
        if item.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, destination)


def resolve_package(package_id: str | None) -> dict[str, Any]:
    latest = load_node_state().get("latestPackage")
    if latest and (not package_id or latest.get("packageId") == package_id):
        return latest
    raise RuntimeError("未找到可用的升级包，请先上传 ZIP 升级包。")


def normalize_extracted_root(path: Path) -> Path:
    children = list(path.iterdir())
    if len(children) == 1 and children[0].is_dir():
        return children[0]
    return path


def perform_local_upgrade(package_id: str | None) -> tuple[str, str, dict[str, Any]]:
    profile = load_profile()
    install_dir = str(profile.get("installDir") or "").strip()
    if not install_dir:
        raise RuntimeError("未配置安装目录，无法执行本地升级。")
    install_path = Path(install_dir)
    if not install_path.exists():
        raise RuntimeError(f"安装目录不存在：{install_path}")

    package = resolve_package(package_id)
    package_path = Path(package["storedPath"])
    if not package_path.exists():
        raise RuntimeError("升级包文件不存在，请重新上传。")

    package_key = package["packageId"]
    stage_dir = RUNTIME_DIR / "staging" / package_key
    backup_dir = BACKUP_DIR / f"{package_key}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    shutil.rmtree(stage_dir, ignore_errors=True)
    ensure_dir(stage_dir.parent)
    ensure_dir(BACKUP_DIR)

    with zipfile.ZipFile(package_path, "r") as archive:
        archive.extractall(stage_dir)
    stage_root = normalize_extracted_root(stage_dir)

    shutil.copytree(install_path, backup_dir, dirs_exist_ok=True)
    stopped_count, stop_message = stop_matching_processes(profile)

    try:
        merge_tree(stage_root, install_path)
        start_message = start_edge_software(profile)
        version = current_software_version(profile)
        update_node_state_checkpoint(softwareVersion=version)
        output_parts = [
            stop_message,
            f"已备份目录：{backup_dir}",
            f"已覆盖安装目录：{install_path}",
            start_message,
        ]
        task_status = "completed"
        summary = f"已完成 ZIP 本地升级，升级包 {package.get('fileName')}。"
        if profile.get("autoInferenceAfterUpgrade"):
            inference_result = execute_inference_test(
                profile,
                action_name="post-upgrade-inference",
                channel="post-upgrade",
                target=profile.get("appName", "边缘计算管理模块"),
                package_name=package.get("fileName"),
            )
            output_parts.append(f"升级后推理测试：{inference_result['summary']}")
            if inference_result.get("output"):
                output_parts.append(inference_result["output"])
            if inference_result["status"] != "completed":
                task_status = "warning" if inference_result["status"] == "warning" else "failed"
                summary = f"ZIP 本地升级已完成，但升级后推理测试未通过，升级包 {package.get('fileName')}。"

        output = "\n".join(output_parts)
        task = append_upgrade_task_record("local", "local-upgrade", package.get("fileName", "-"), task_status, summary, output)
        append_trace_record("版本升级", summary, "完成" if task_status == "completed" else "待确认")
        log_line("info" if task_status == "completed" else "warning", summary)
        return summary, output, task
    except Exception as exc:
        merge_tree(backup_dir, install_path)
        fail_output = f"{stop_message}\n升级失败：{exc}\n已尝试从备份目录回滚：{backup_dir}"
        summary = f"ZIP 本地升级失败，升级包 {package.get('fileName')}。"
        append_upgrade_task_record("local", "local-upgrade", package.get("fileName", "-"), "failed", summary, fail_output)
        append_trace_record("版本升级", summary, "失败")
        log_line("error", fail_output)
        raise RuntimeError(fail_output) from exc
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def create_log_bundle() -> tuple[str, Path]:
    ensure_dir(BUNDLE_DIR)
    bundle_path = BUNDLE_DIR / f"log_bundle_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
    with zipfile.ZipFile(bundle_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for source in collect_log_sources():
            source_path = Path(source["path"])
            if source_path.exists():
                archive.write(source_path, arcname=source_path.name)
        archive.writestr("bundle_manifest.json", json.dumps({"createdAt": now_text()}, ensure_ascii=False, indent=2))
    return f"已生成日志包：{bundle_path.name}", bundle_path


def create_app() -> FastAPI:
    app = FastAPI(title="边缘计算管理模块运维系统")

    @app.on_event("startup")
    def on_startup() -> None:
        ensure_environment()

    @app.get("/")
    def root() -> RedirectResponse:
        return RedirectResponse(url="/index.html")

    @app.get("/index.html")
    def index_page() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    @app.get("/config.js")
    def config_file() -> FileResponse:
        return FileResponse(WEB_DIR / "config.js", media_type="application/javascript")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/action/maintenanceSummary")
    def maintenance_summary() -> JSONResponse:
        snapshot = build_node_snapshot()
        datas = {
            "node": snapshot["node"],
            "modules": [
                {"key": "node", "title": "边缘计算管理模块运行节点", "status": "ready", "summary": "已补齐 Windows 本机运行环境、资源状态、网络接口和软件服务状态展示。", "nextStep": "继续接入更多本机设备自检和异常告警规则。"},
                {"key": "log", "title": "边缘计算管理模块日志诊断", "status": "ready", "summary": "已接入边缘计算管理模块日志和维护系统日志快照，支持等级统计与异常摘要。", "nextStep": "继续细化日志来源分类和错误归因规则。"},
                {"key": "upgrade", "title": "边缘计算管理模块升级维护", "status": "ready", "summary": "已支持 ZIP 本地升级、软件重启、日志打包和升级后推理测试，结果会同步写入任务回执。", "nextStep": "继续补齐更严格的升级校验、回滚检查和推理结果判定。"},
                {"key": "table", "title": "边缘计算管理模块表格处理", "status": "ready", "summary": "已支持 CSV 和 Excel 上传处理，能够生成表头、行列统计和预览摘要。", "nextStep": "继续补齐字段映射、清洗规则和结果导出能力。"},
                {"key": "trace", "title": "边缘计算管理模块运行追溯", "status": "ready", "summary": "已支持验证、基线、巡检和升级留痕，开始形成持续运维闭环。", "nextStep": "继续补齐更细的配置审计和操作追踪。"},
            ],
        }
        return success_response(datas)

    @app.get("/action/nodeSnapshot")
    def node_snapshot() -> JSONResponse:
        return success_response(build_node_snapshot())

    @app.get("/action/nodeHeartbeat")
    def node_heartbeat() -> JSONResponse:
        state = load_node_state()
        state["heartbeatCount"] = int(state.get("heartbeatCount", 0)) + 1
        state["lastHeartbeatAt"] = now_text()
        save_node_state(state)
        data = build_node_snapshot()
        data["summary"] = f"本机心跳已写入，第 {state['heartbeatCount']} 次状态上报完成。"
        append_trace_record("节点心跳", data["summary"], "完成")
        return success_response(data)

    @app.get("/action/nodeServices")
    def node_services() -> JSONResponse:
        return success_response(build_node_services())

    @app.get("/action/edgeAppSnapshot")
    def edge_app_snapshot() -> JSONResponse:
        return success_response(build_edge_app_snapshot())

    @app.get("/action/edgeAppProfile")
    def edge_app_profile(
        appName: str | None = Query(default=None),
        processPattern: str | None = Query(default=None),
        executablePath: str | None = Query(default=None),
        installDir: str | None = Query(default=None),
        versionFile: str | None = Query(default=None),
        startupCommand: str | None = Query(default=None),
        inferenceCommand: str | None = Query(default=None),
        inferenceWorkDir: str | None = Query(default=None),
        inferenceExpectPattern: str | None = Query(default=None),
        inferenceTimeoutSec: str | None = Query(default=None),
        autoInferenceAfterUpgrade: str | None = Query(default=None),
        notes: str | None = Query(default=None),
        logPaths: str | None = Query(default=None),
    ) -> JSONResponse:
        profile = load_profile()
        if any(item is not None for item in [appName, processPattern, executablePath, installDir, versionFile, startupCommand, inferenceCommand, inferenceWorkDir, inferenceExpectPattern, inferenceTimeoutSec, autoInferenceAfterUpgrade, notes, logPaths]):
            if appName is not None:
                profile["appName"] = appName.strip() or profile["appName"]
            if processPattern is not None:
                profile["processPattern"] = processPattern.strip()
            if executablePath is not None:
                profile["executablePath"] = executablePath.strip()
            if installDir is not None:
                profile["installDir"] = installDir.strip()
            if versionFile is not None:
                profile["versionFile"] = versionFile.strip()
            if startupCommand is not None:
                profile["startupCommand"] = startupCommand.strip()
            if inferenceCommand is not None:
                profile["inferenceCommand"] = inferenceCommand.strip()
            if inferenceWorkDir is not None:
                profile["inferenceWorkDir"] = inferenceWorkDir.strip()
            if inferenceExpectPattern is not None:
                profile["inferenceExpectPattern"] = inferenceExpectPattern.strip()
            if inferenceTimeoutSec is not None:
                profile["inferenceTimeoutSec"] = inferenceTimeoutSec.strip()
            if autoInferenceAfterUpgrade is not None:
                profile["autoInferenceAfterUpgrade"] = autoInferenceAfterUpgrade.strip()
            if notes is not None:
                profile["notes"] = notes.strip()
            if logPaths is not None:
                profile["logPaths"] = [item.strip() for item in re.split(r"[\r\n;,]+", logPaths) if item.strip()]
            saved = save_profile(profile)
            append_trace_record("配置调整", "已在前端保存边缘计算管理模块接入配置。", "完成")
            log_line("info", "edge app profile saved from frontend")
            datas = build_edge_app_snapshot()
            datas["profile"] = saved
            datas["summary"] = "边缘计算管理模块配置已保存。"
            return success_response(datas)

        datas = build_edge_app_snapshot()
        datas["summary"] = "已读取当前边缘计算管理模块配置。"
        return success_response(datas)

    @app.get("/action/edgeAppAutoDetect")
    def edge_app_auto_detect() -> JSONResponse:
        profile = load_profile()
        detected_profile, detection = auto_detect_profile(profile)
        append_trace_record("自动识别", detection["summary"], "完成" if detection["processCandidates"] or detection["logCandidates"] or detection["versionCandidates"] else "待确认")
        datas = build_edge_app_snapshot()
        datas["profile"] = detected_profile
        datas["detection"] = detection
        datas["summary"] = detection["summary"]
        return success_response(datas)

    @app.get("/action/logSnapshot")
    def log_snapshot() -> JSONResponse:
        return success_response(build_log_snapshot())

    @app.post("/action/tableUpload")
    async def table_upload(file: UploadFile = File(...)) -> JSONResponse:
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in {".csv", ".xlsx", ".xlsm"}:
            return error_response("当前仅支持上传 CSV 和 Excel（.xlsx / .xlsm）文件。")
        ensure_dir(TABLE_UPLOAD_DIR)
        ensure_dir(TABLE_RUNTIME_DIR)
        task_id = uuid.uuid4().hex[:12]
        safe_name = Path(file.filename or f"table_{task_id}{suffix}").name
        stored_path = TABLE_UPLOAD_DIR / f"{task_id}_{safe_name}"
        content = await file.read()
        stored_path.write_bytes(content)
        try:
            analysis = analyze_table_file(stored_path)
        except Exception as exc:
            stored_path.unlink(missing_ok=True)
            return error_response(str(exc))

        preview_path = TABLE_RUNTIME_DIR / f"{task_id}.json"
        task = {
            "id": task_id,
            "fileName": safe_name,
            "fileType": analysis["fileType"],
            "size": len(content),
            "uploadedAt": now_text(),
            "storedPath": str(stored_path),
            "previewPath": str(preview_path),
            "sheetName": analysis["sheetName"],
            "worksheetNames": analysis["worksheetNames"],
            "encoding": analysis["encoding"],
            "delimiter": analysis["delimiter"],
            "headers": analysis["headers"],
            "columnCount": analysis["columnCount"],
            "rowCount": analysis["rowCount"],
            "missingCellCount": analysis["missingCellCount"],
            "previewRows": analysis["previewRows"],
            "status": "completed",
            "summary": f"已完成 {safe_name} 的表格解析，共 {analysis['rowCount']} 行、{analysis['columnCount']} 列。",
        }
        write_json_file(preview_path, task)
        append_table_task_record(task)
        state = load_node_state()
        state["latestTableTask"] = {
            "id": task["id"],
            "fileName": task["fileName"],
            "fileType": task["fileType"],
            "uploadedAt": task["uploadedAt"],
            "rowCount": task["rowCount"],
            "columnCount": task["columnCount"],
            "summary": task["summary"],
        }
        save_node_state(state)
        append_trace_record("表格处理", task["summary"], "完成")
        log_line("info", f"table uploaded and parsed: {safe_name}")
        return success_response({"task": task, "summary": task["summary"]})

    @app.post("/action/upgradePackage")
    async def upgrade_package(file: UploadFile = File(...)) -> JSONResponse:
        if not file.filename or not file.filename.lower().endswith(".zip"):
            return error_response("仅支持上传 ZIP 升级包。")
        ensure_dir(UPLOAD_DIR)
        package_id = uuid.uuid4().hex[:12]
        safe_name = Path(file.filename).name
        stored_path = UPLOAD_DIR / f"{package_id}_{safe_name}"
        content = await file.read()
        stored_path.write_bytes(content)
        package_info = {"packageId": package_id, "fileName": safe_name, "size": len(content), "storedPath": str(stored_path), "uploadedAt": now_text()}
        state = load_node_state()
        state["latestPackage"] = package_info
        save_node_state(state)
        append_trace_record("升级包上传", f"已上传升级包 {safe_name}。", "完成")
        log_line("info", f"uploaded package {safe_name}")
        return success_response({"package": package_info, "summary": f"升级包 {safe_name} 已上传。"})

    @app.get("/action/upgradeSnapshot")
    def upgrade_snapshot() -> JSONResponse:
        return success_response(build_upgrade_snapshot())

    @app.get("/action/tableSnapshot")
    def table_snapshot() -> JSONResponse:
        return success_response(build_table_snapshot())

    @app.get("/action/maintenanceAction")
    def maintenance_action(action: str = Query(...), packageId: str | None = Query(default=None)) -> JSONResponse:
        if action == "local-upgrade":
            try:
                summary, output, task = perform_local_upgrade(packageId)
                result = {"action": action, "status": task.get("status", "completed"), "summary": summary, "output": output, "task": task}
                if task.get("status") == "failed":
                    return error_response(summary, status_code=500, datas=result)
                return success_response(result)
            except Exception as exc:
                return error_response(str(exc), status_code=500, datas={"action": action, "status": "failed", "summary": "本地 ZIP 升级失败。", "output": str(exc), "task": None})

        if action == "restart-software":
            try:
                profile = load_profile()
                stopped_count, stop_message = stop_matching_processes(profile)
                start_message = start_edge_software(profile)
                summary = "已执行边缘计算管理模块重启。"
                output = f"{stop_message}\n{start_message}"
                task = append_upgrade_task_record("local", action, profile.get("appName", "边缘计算管理模块"), "completed", summary, output)
                append_trace_record("维护动作", summary, "完成")
                return success_response({"action": action, "status": "completed", "summary": summary, "output": output, "task": task, "stoppedCount": stopped_count})
            except Exception as exc:
                task = append_upgrade_task_record("local", action, "边缘计算管理模块", "failed", "边缘计算管理模块重启失败。", str(exc))
                append_trace_record("维护动作", "边缘计算管理模块重启失败。", "失败")
                return error_response(str(exc), status_code=500, datas={"action": action, "status": "failed", "summary": "边缘计算管理模块重启失败。", "output": str(exc), "task": task})

        if action == "collect-logs":
            summary, bundle_path = create_log_bundle()
            task = append_upgrade_task_record("local", action, bundle_path.name, "completed", summary, str(bundle_path))
            append_trace_record("日志归档", summary, "完成")
            return success_response({"action": action, "status": "completed", "summary": summary, "output": str(bundle_path), "task": task})

        if action == "run-inference-test":
            result = execute_inference_test(load_profile(), action_name=action, channel="manual")
            if result["status"] == "completed":
                return success_response({"action": action, **result})
            return error_response(
                result["summary"],
                status_code=500 if result["status"] == "failed" else 400,
                datas={"action": action, **result},
            )

        if action == "record-validation":
            state = update_node_state_checkpoint(lastValidationAt=now_text(), validationStatus="completed")
            summary = "已记录一次维护验证结果。"
            append_trace_record("验证记录", summary, "完成")
            return success_response({"action": action, "status": "completed", "summary": summary, "output": state["lastValidationAt"], "task": None})

        if action == "record-baseline":
            version = current_software_version(load_profile())
            state = update_node_state_checkpoint(configBaselineAt=now_text(), configBaselineVersion=version)
            summary = "已记录当前边缘计算管理模块配置基线。"
            append_trace_record("配置基线", summary, "完成")
            return success_response({"action": action, "status": "completed", "summary": summary, "output": f"{state['configBaselineAt']} / {version}", "task": None})

        if action == "record-patrol":
            state = update_node_state_checkpoint(lastPatrolAt=now_text(), patrolStatus="completed")
            summary = "已记录一次本机巡检。"
            append_trace_record("巡检记录", summary, "完成")
            return success_response({"action": action, "status": "completed", "summary": summary, "output": state["lastPatrolAt"], "task": None})

        return error_response("unknown action")

    @app.get("/action/traceSnapshot")
    def trace_snapshot() -> JSONResponse:
        return success_response(build_trace_snapshot())

    app.mount("/assets", StaticFiles(directory=ASSET_DIR), name="assets")
    return app


def ensure_environment() -> None:
    for path in (DATA_DIR, LOG_DIR, RUNTIME_DIR, UPLOAD_DIR, BACKUP_DIR, BUNDLE_DIR, TABLE_UPLOAD_DIR, TABLE_RUNTIME_DIR):
        ensure_dir(path)
    setup_logging()

    if not NODE_STATE_FILE.exists():
        save_node_state(default_node_state())
    if not TRACE_RECORD_FILE.exists():
        save_trace_records([])
        append_trace_record("部署记录", "初始化边缘计算管理模块运维系统。", "完成")
    if not UPGRADE_TASK_FILE.exists():
        save_upgrade_tasks([])
    if not TABLE_TASK_FILE.exists():
        save_table_tasks([])
    if not EDGE_APP_PROFILE_FILE.exists():
        save_profile(DEFAULT_PROFILE)

    seed_text_file(
        MAINTENANCE_LOG_FILE,
        "2026-04-04 10:00:12 [INFO] edge-maintain-win service started on local windows host\n"
        "2026-04-04 10:06:21 [WARN] waiting for edge computing management module process to be detected\n",
    )
    seed_text_file(
        EDGE_RUNTIME_SAMPLE_LOG,
        "2026-04-04 10:15:12 [INFO] edge computing management module service bootstrap finished\n"
        "2026-04-04 10:18:36 [WARN] device is waiting for calibration command\n",
    )

    profile = load_profile()
    if profile_is_default_placeholder(profile):
        threading.Thread(target=auto_detect_profile, args=(profile,), daemon=True).start()


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8081, reload=False)
