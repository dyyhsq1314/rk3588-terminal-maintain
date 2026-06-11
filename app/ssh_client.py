"""RK3588 SSH 连接工具模块。

提供到 RK3588 远端设备的 SSH 连接、命令执行、SCP 文件传输和连接池管理。
"""

from __future__ import annotations

import base64
import io
import logging
import os
import stat
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import paramiko

LOGGER = logging.getLogger("edge-maintain-win.ssh")


# ---------------------------------------------------------------------------
# 设备配置模型
# ---------------------------------------------------------------------------

@dataclass
class DeviceConfig:
    """单个 RK3588 设备的连接配置。"""

    deviceId: str
    hostname: str = ""
    ip: str = "127.0.0.1"
    port: int = 22
    username: str = "root"
    authType: str = "password"          # "password" | "key"
    password: str = ""                   # 密码（authType=password 时生效）
    privateKeyPath: str = ""             # 私钥路径（authType=key 时生效）
    connectionType: str = "ssh"          # "ssh" | "usb-net"
    installDir: str = "/opt/edge-app"
    logPaths: list[str] = field(default_factory=lambda: [
        "/var/log/edge-app/app.log",
        "/var/log/edge-app/error.log",
    ])
    status: str = "unknown"              # "online" | "offline" | "unknown"


# ---------------------------------------------------------------------------
# 命令执行结果
# ---------------------------------------------------------------------------

@dataclass
class SSHResult:
    """远程命令执行结果。"""

    exitCode: int
    stdout: str
    stderr: str
    elapsedMs: int = 0

    @property
    def ok(self) -> bool:
        return self.exitCode == 0

    @property
    def output(self) -> str:
        return self.stdout.strip()


# ---------------------------------------------------------------------------
# 连接池条目
# ---------------------------------------------------------------------------

@dataclass
class _PoolEntry:
    """连接池缓存项。"""

    client: paramiko.SSHClient
    sftp: paramiko.SFTPClient | None
    deviceId: str
    createdAt: float
    lastUsedAt: float


# ---------------------------------------------------------------------------
# SSH 客户端
# ---------------------------------------------------------------------------

class SSHClientPool:
    """SSH 连接池 —— 按 deviceId 缓存连接，自动管理生命周期。

    用法::

        pool = SSHClientPool(idle_timeout_sec=300)
        result = pool.exec_command(device, "uname -a")
        pool.push_file(device, "local.zip", "/opt/edge-app/package.zip")
        pool.disconnect("rk3588-001")
        pool.disconnect_all()
    """

    def __init__(self, idle_timeout_sec: int = 300) -> None:
        self._idle_timeout_sec = idle_timeout_sec
        self._entries: dict[str, _PoolEntry] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # 公开方法
    # ------------------------------------------------------------------

    def connect(self, device: DeviceConfig) -> paramiko.SSHClient:
        """建立到 *device* 的 SSH 连接（或返回已缓存的连接）。

        密钥认证 (authType="key"):
            优先用 *privateKeyPath* 指定的私钥文件。
            若未指定路径，尝试 ``~/.ssh/id_rsa`` 和 ``~/.ssh/id_ed25519``。

        密码认证 (authType="password"):
            通过 *password* 字段提供密码。
            密码在内存中 **明文** 存储；持久化到 ``devices.json`` 时做 base64 浅编码。
        """
        entry = self._get_or_reconnect(device)
        if entry is not None:
            entry.lastUsedAt = time.time()
            return entry.client
        return self._create_connection(device).client

    def exec_command(
        self,
        device: DeviceConfig,
        command: str,
        timeout: int = 30,
    ) -> SSHResult:
        """在远端设备上执行 *command* 并返回结构化结果。"""
        t0 = time.time()
        try:
            client = self.connect(device)
            transport = client.get_transport()
            if transport is None:
                raise ConnectionError("SSH transport not available")

            chan = transport.open_session(timeout=timeout)
            chan.settimeout(timeout)
            chan.exec_command(command)

            stdout = self._read_stream(chan, chan.makefile("r", -1))
            stderr = self._read_stream(chan, chan.makefile_stderr("r", -1))
            exit_code = chan.recv_exit_status()

            elapsed = int((time.time() - t0) * 1000)
            LOGGER.info("ssh[%s] cmd=%r exit=%d elapsed=%dms", device.deviceId, command, exit_code, elapsed)
            return SSHResult(exitCode=exit_code, stdout=stdout, stderr=stderr, elapsedMs=elapsed)
        except Exception as exc:
            elapsed = int((time.time() - t0) * 1000)
            LOGGER.warning("ssh[%s] cmd=%r failed: %s", device.deviceId, command, exc)
            return SSHResult(exitCode=-1, stdout="", stderr=str(exc), elapsedMs=elapsed)

    def push_file(self, device: DeviceConfig, local_path: str, remote_path: str) -> None:
        """SCP 推送文件到远端。"""
        client = self.connect(device)
        sftp = self._ensure_sftp(device, client)
        ensure_remote_dir(sftp, str(Path(remote_path).parent))
        sftp.put(local_path, remote_path)
        LOGGER.info("ssh[%s] push %s -> %s", device.deviceId, local_path, remote_path)

    def pull_file(self, device: DeviceConfig, remote_path: str, local_path: str) -> None:
        """SCP 从远端拉取文件到本地。"""
        client = self.connect(device)
        sftp = self._ensure_sftp(device, client)
        Path(local_path).parent.mkdir(parents=True, exist_ok=True)
        sftp.get(remote_path, local_path)
        LOGGER.info("ssh[%s] pull %s -> %s", device.deviceId, remote_path, local_path)

    def push_bytes(self, device: DeviceConfig, remote_path: str, data: bytes) -> None:
        """将内存中的字节数据通过 SFTP 写入远端文件。"""
        client = self.connect(device)
        sftp = self._ensure_sftp(device, client)
        ensure_remote_dir(sftp, str(Path(remote_path).parent))
        with sftp.open(remote_path, "wb") as fh:
            fh.write(data)
        LOGGER.info("ssh[%s] push_bytes -> %s (%d bytes)", device.deviceId, remote_path, len(data))

    def read_text(self, device: DeviceConfig, remote_path: str) -> str:
        """从远端读取文本文件内容。"""
        client = self.connect(device)
        sftp = self._ensure_sftp(device, client)
        with sftp.open(remote_path, "r") as fh:
            return fh.read()

    def check_alive(self, device: DeviceConfig) -> bool:
        """检查到 *device* 的连通性（快速 TCP 端口检测，不走 SSH 认证）。"""
        return quick_tcp_check(device.ip, device.port, timeout=2.0)

    def check_alive_ssh(self, device: DeviceConfig) -> bool:
        """检查到 *device* 的 SSH 连通性（完整认证 + 命令执行）。"""
        try:
            result = self.exec_command(device, "echo ok", timeout=10)
            return result.ok and "ok" in result.output
        except Exception:
            return False

    def disconnect(self, device_id: str) -> None:
        """断开并移除指定设备的连接缓存。"""
        with self._lock:
            entry = self._entries.pop(device_id, None)
        if entry is None:
            return
        self._close_entry(entry)
        LOGGER.info("ssh[%s] disconnected", device_id)

    def disconnect_all(self) -> None:
        """断开所有连接。"""
        with self._lock:
            entries = list(self._entries.values())
            self._entries.clear()
        for entry in entries:
            self._close_entry(entry)
        LOGGER.info("ssh pool: all connections closed")

    def reap_idle(self) -> int:
        """回收超过空闲时限的连接，返回回收数。"""
        now = time.time()
        stale: list[str] = []
        with self._lock:
            for device_id, entry in self._entries.items():
                if now - entry.lastUsedAt > self._idle_timeout_sec:
                    stale.append(device_id)
            for device_id in stale:
                self._close_entry(self._entries.pop(device_id))
        if stale:
            LOGGER.info("ssh pool: reaped %d idle connection(s)", len(stale))
        return len(stale)

    @property
    def active_count(self) -> int:
        with self._lock:
            return len(self._entries)

    # ------------------------------------------------------------------
    # 内部方法
    # ------------------------------------------------------------------

    def _get_or_reconnect(self, device: DeviceConfig) -> _PoolEntry | None:
        with self._lock:
            entry = self._entries.get(device.deviceId)
        if entry is None:
            return None
        transport = entry.client.get_transport()
        if transport is not None and transport.is_active():
            return entry
        # transport 已失效 —— 清理并重建
        self.disconnect(device.deviceId)
        return None

    def _create_connection(self, device: DeviceConfig) -> _PoolEntry:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        connect_kwargs: dict[str, Any] = {
            "hostname": device.ip,
            "port": device.port,
            "username": device.username,
            "timeout": 15,
            "banner_timeout": 15,
        }

        if device.authType == "key":
            key_path = device.privateKeyPath
            if key_path and Path(key_path).exists():
                connect_kwargs["key_filename"] = key_path
            else:
                # fallback to default ssh keys
                for candidate in (
                    str(Path.home() / ".ssh" / "id_rsa"),
                    str(Path.home() / ".ssh" / "id_ed25519"),
                ):
                    if Path(candidate).exists():
                        connect_kwargs["key_filename"] = candidate
                        break
                else:
                    raise FileNotFoundError(
                        f"未找到 SSH 私钥，请设置 device.privateKeyPath 或将密钥放入 ~/.ssh/"
                    )
        else:
            pwd = device.password
            # 尝试 base64 解码（支持浅编码存储）
            if pwd:
                try:
                    pwd = base64.b64decode(pwd.encode()).decode()
                except Exception:
                    pass  # 明文密码，直接使用
            connect_kwargs["password"] = pwd

        try:
            client.connect(**connect_kwargs)
        except Exception:
            client.close()
            raise

        entry = _PoolEntry(
            client=client,
            sftp=None,
            deviceId=device.deviceId,
            createdAt=time.time(),
            lastUsedAt=time.time(),
        )
        with self._lock:
            self._entries[device.deviceId] = entry
        LOGGER.info("ssh[%s] connected to %s:%d", device.deviceId, device.ip, device.port)
        return entry

    def _ensure_sftp(self, device: DeviceConfig, client: paramiko.SSHClient) -> paramiko.SFTPClient:
        with self._lock:
            entry = self._entries.get(device.deviceId)
        if entry is not None and entry.sftp is not None:
            # simple liveness probe
            try:
                entry.sftp.stat("/")
            except Exception:
                entry.sftp = None
        if entry is None or entry.sftp is None:
            sftp = client.open_sftp()
            if entry is not None:
                entry.sftp = sftp
            return sftp
        return entry.sftp

    @staticmethod
    def _close_entry(entry: _PoolEntry) -> None:
        if entry.sftp is not None:
            try:
                entry.sftp.close()
            except Exception:
                pass
        try:
            entry.client.close()
        except Exception:
            pass

    @staticmethod
    def _read_stream(chan: paramiko.Channel, stream: Any) -> str:
        try:
            data = stream.read().decode("utf-8", errors="replace")
        except Exception:
            data = ""
        return data


# ---------------------------------------------------------------------------
# 模块级单例（可选）
# ---------------------------------------------------------------------------

_default_pool: SSHClientPool | None = None
_pool_lock = threading.Lock()


def get_pool(*, idle_timeout_sec: int = 300) -> SSHClientPool:
    """返回模块级 SSHClientPool 单例。"""
    global _default_pool
    if _default_pool is None:
        with _pool_lock:
            if _default_pool is None:
                _default_pool = SSHClientPool(idle_timeout_sec=idle_timeout_sec)
    return _default_pool


# ---------------------------------------------------------------------------
# 辅助工具
# ---------------------------------------------------------------------------

def quick_tcp_check(host: str, port: int = 22, timeout: float = 2.0) -> bool:
    """轻量 TCP 端口连通性检测（不建立 SSH 会话）。"""
    import socket as _socket

    try:
        sock = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
        sock.settimeout(timeout)
        result = sock.connect_ex((host, port))
        sock.close()
        return result == 0
    except Exception:
        return False


def ensure_remote_dir(sftp: paramiko.SFTPClient, remote_path: str) -> None:
    """在远端递归创建目录（类似 ``mkdir -p``）。"""
    parts = Path(remote_path).parts
    current = ""
    if remote_path.startswith("/"):
        current = "/"
    for part in parts:
        if not part or part == "/":
            continue
        current = str(Path(current) / part)
        try:
            sftp.stat(current)
        except FileNotFoundError:
            sftp.mkdir(current)


def load_devices(file_path: str) -> list[DeviceConfig]:
    """从 JSON 文件加载设备配置列表。"""
    import json

    path = Path(file_path)
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    devices: list[DeviceConfig] = []
    for item in data.get("devices", []):
        devices.append(DeviceConfig(
            deviceId=item.get("deviceId", ""),
            hostname=item.get("hostname", ""),
            ip=item.get("ip", "127.0.0.1"),
            port=item.get("port", 22),
            username=item.get("username", "root"),
            authType=item.get("authType", "password"),
            password=item.get("password", ""),
            privateKeyPath=item.get("privateKeyPath", ""),
            connectionType=item.get("connectionType", "ssh"),
            installDir=item.get("installDir", "/opt/edge-app"),
            logPaths=item.get("logPaths", []),
            status=item.get("status", "unknown"),
        ))
    return devices


def save_devices(devices: list[DeviceConfig], file_path: str) -> None:
    """将设备配置列表保存为 JSON 文件。"""
    import json

    path = Path(file_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    items: list[dict[str, Any]] = []
    for d in devices:
        pwd = d.password
        # base64 浅编码存储
        if pwd and d.authType == "password":
            try:
                base64.b64decode(pwd.encode())
            except Exception:
                pwd = base64.b64encode(pwd.encode()).decode()
        items.append({
            "deviceId": d.deviceId,
            "hostname": d.hostname,
            "ip": d.ip,
            "port": d.port,
            "username": d.username,
            "authType": d.authType,
            "password": pwd,
            "privateKeyPath": d.privateKeyPath,
            "connectionType": d.connectionType,
            "installDir": d.installDir,
            "logPaths": d.logPaths,
            "status": d.status,
        })
    path.write_text(
        json.dumps({"devices": items}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
