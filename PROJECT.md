# RK3588 分布式终端运维系统

## 项目概览

| 项目 | 说明 |
|------|------|
| **项目名** | 运维系统 |
| **项目代号** | `rk3588_terminal_maintain` |
| **仓库** | https://github.com/dyyhsq1314/rk3588-terminal-maintain |
| **工作目录** | `C:\Users\29468\Desktop\interface transition\codex-backup\edge_maintain_win_prj` |
| **技术栈** | Python 3 + FastAPI + 原生 JS (SPA) |
| **启动地址** | http://127.0.0.1:8081/index.html |

---

## 当前状态（已完成）

### 后端 (`app/main.py`，约1492行)
- FastAPI 单文件后端，处理所有 `/action/*` API
- **当前基于 `psutil`** — 监控的是 Windows 本机进程
- 7 个功能区：总览、表格、节点、升级、日志、追溯、账号
- JSON 文件持久化（`data/` 目录下的 `.json` 文件）
- 使用 `PROCESS_KEYWORD_PATTERN = re.compile(r"(lung|pulmonary|spiro|spirom|respir|breath)")` 匹配肺功能相关进程
- 升级策略：ZIP 本地覆盖 (`WINDOWS_UPGRADE_STRATEGY = "zip"`)

### 前端 (`web/`)
- 原生 JS 单页应用（无框架依赖）
- Hash 路由：`#/overview`, `#/tables`, `#/node`, `#/upgrade`, `#/logs`, `#/trace`, `#/accounts`
- 侧边栏描述："围绕3588分布式终端的运行、日志、升级和追溯做统一运维"
- 所有模块名已改为"运维系统"主题
- 简单账号系统（admin / maint / root）

### 数据存储
```
data/
├── node_state.json          # 运行节点状态
├── trace_records.json       # 追溯记录
├── upgrade_tasks.json       # 升级任务
├── edge_app_profile.json    # 边缘应用配置
└── table_tasks.json         # 表格处理任务
```

---

## 待开发：改造为 RK3588 远程终端维护系统

### 核心变更

```
Before:  [Windows PC] → psutil → [本地 Windows 进程]
After:   [Windows PC] → paramiko/SSH → [RK3588 #1 (Ubuntu/ARM)]
                       → paramiko/SSH → [RK3588 #2 (Ubuntu/ARM)]
                       → USB 网络共享      → [RK3588 #N (Debian/ARM)]
```

### 开发阶段

#### Phase 1: 基础设施 — SSH 连接层
**文件**: `requirements.txt`, `app/ssh_client.py`, `data/devices.json`

- [ ] 添加 `paramiko` 依赖
- [ ] 创建 `app/ssh_client.py` — SSH 工具类
  - `connect(device)` — 支持密码 + 密钥认证
  - `exec_command(cmd, timeout)` — 执行远端命令
  - `push_file(local, remote)` / `pull_file(remote, local)` — SCP 传输
  - `check_alive()` — 连通性检测
  - 连接池管理（按 deviceId 缓存，超时断开）
- [ ] 新增设备配置模型 `data/devices.json`
  ```json
  {
    "devices": [{
      "deviceId": "rk3588-001",
      "hostname": "rk3588-nano-1",
      "ip": "192.168.1.100",
      "port": 22,
      "username": "root",
      "authType": "password|key",
      "connectionType": "ssh|usb-net",
      "installDir": "/opt/lung-app",
      "logPaths": ["/var/log/lung-app/app.log"],
      "status": "online|offline|unknown"
    }]
  }
  ```

#### Phase 2: 设备管理 API（`app/main.py` 新增）
- [ ] `GET  /action/deviceList` — 设备列表 + 在线状态
- [ ] `POST /action/deviceSave` — 新增/编辑设备
- [ ] `POST /action/deviceDelete` — 删除设备
- [ ] `POST /action/deviceTestConnection` — 测试连接
- [ ] `POST /action/deviceScan` — 扫描局域网 RK3588 (arp/nmap)

#### Phase 3: 远端命令映射改造（`app/main.py` 全面改）
所有现有 API 改为接受 `?deviceId=` 参数，远程执行：

| 本地操作 (psutil) | → 远程操作 (SSH) |
|-------------------|------------------|
| `psutil.cpu_percent()` | `top -bn1 \| grep 'Cpu(s)'` |
| `psutil.virtual_memory()` | `free -m \| grep Mem:` |
| `psutil.disk_usage()` | `df -h / \| tail -1` |
| `psutil.process_iter()` | `ps aux --sort=-%mem \| head -20` |
| `subprocess.run(cmd)` | `exec_command(cmd)` |
| 本地 `tail` 日志文件 | `tail -n 20 /var/log/...` |
| 本地 ZIP 覆盖升级 | SCP 推送 → 远端解压 → systemctl restart |
| 本地进程停止 | `systemctl stop` / `pkill` |
| 本地进程启动 | `systemctl start` / 启动脚本 |

现有 API 映射：
- `nodeSnapshot` → 远程 CPU/内存/磁盘/网络（ARM架构标注）
- `nodeHeartbeat` → SSH ping + 更新 lastSeenAt
- `nodeServices` → 远程 `systemctl list-units`
- `edgeAppSnapshot` → 远程 `ps aux` + 版本 + 日志
- `logSnapshot` → SSH `tail` 远程日志
- `upgradeSnapshot` → 远程升级任务记录
- `upgradePackage` → SCP 推送 + 远程解压 + 重启
- `traceSnapshot` → 远程追溯记录
- `maintenanceAction` → 远程维护动作
- `edgeAppAutoDetect` → 远程进程扫描 + 日志发现

#### Phase 4: 前端改造 (`web/assets/maintain-app.js`)
- [ ] 新增设备选择器（侧边栏顶部，下拉列表 + 在线状态灯）
- [ ] 新增设备管理面板（CRUD 模态框）
- [ ] 新增 state 字段：`activeDeviceId`, `devices`, `deviceOnline`
- [ ] 所有 `fetchJson()` 调用加 `?deviceId=` 参数
- [ ] 无设备时显示引导页 "请添加 RK3588 设备"

#### Phase 5: 数据隔离
```
data/
├── devices.json              ← 设备配置列表
├── devices/
│   ├── rk3588-001/
│   │   ├── device_state.json
│   │   ├── trace_records.json
│   │   ├── upgrade_tasks.json
│   │   └── table_tasks.json
│   └── rk3588-002/
│       └── ...
```

### RK3588 上需要执行的操作（5类）
1. **升级推送** — SCP 推送安装包 → 远程解压覆盖 → systemctl restart
2. **远程重启** — SSH `reboot` / `systemctl restart`
3. **远程日志** — SSH `tail` / `journalctl` 获取应用日志
4. **远程进程监控** — `ps aux` / `top` / `free` / `df` 监控资源
5. **远程推理测试** — 远程执行推理命令，捕获输出和时间

### 安全与兼容
- 无设备时显示引导页，不报错
- SSH 连接失败有明确提示，不影响其他设备
- 所有远程操作带超时（默认 30s）
- 升级操作保留远端 tar 备份回滚
- 密码 base64 浅编码存储

---

## 关键文件清单

| 文件 | 说明 | 需改动 |
|------|------|--------|
| `requirements.txt` | Python 依赖 | ✅ 加 `paramiko` |
| `app/main.py` | FastAPI 后端主文件 (~1492行) | ✅ 全面改造 |
| `app/ssh_client.py` | SSH 连接工具类 | 🆕 新建 |
| `data/devices.json` | 设备配置存储 | 🆕 新建 |
| `web/index.html` | 前端 HTML | ❌ 已改好 |
| `web/config.js` | 前端配置 | 可选微调 |
| `web/assets/maintain-app.js` | 前端主逻辑 (~480行) | ✅ 加设备选择器 |
| `web/assets/maintain-app.css` | 前端样式 | ✅ 加设备相关样式 |
| `data/devices/<id>/` | 每设备数据隔离目录 | 🆕 新建 |

## 启动方式

```powershell
# 安装依赖
pip install -r requirements.txt

# 启动服务
python -m uvicorn app.main:app --host 127.0.0.1 --port 8081

# 或直接
python app/main.py
```

访问 http://127.0.0.1:8081/index.html

---

*文档生成: 2026-06-10 | 下一步: Phase 1 — 添加 paramiko + 创建 ssh_client.py*
