# edge_maintain_win_prj

这是面向原边缘计算管理模块的 边缘计算管理模块运维系统。当前版本只管理 Windows 本机上的一个边缘计算管理模块实例，重点覆盖运行节点、日志诊断、ZIP 本地升级和运行追溯四个模块。

## 启动方式

- 双击 `start-edge-maintain-win.cmd`
- 或运行 `start-edge-maintain-win.ps1`

启动脚本会自动完成这些动作：

1. 创建或复用 `.venv`
2. 安装 `requirements.txt`
3. 在后台启动 FastAPI + Uvicorn
4. 打开 `http://127.0.0.1:8081/index.html`

如果只想后台启动不自动开浏览器，可以运行：

```powershell
.\start-edge-maintain-win.ps1 -NoBrowser
```

停止服务：

- 双击 `stop-edge-maintain-win.cmd`
- 或运行 `stop-edge-maintain-win.ps1`

## 主要目录

- `app/`
  后端服务，负责节点信息采集、日志读取、ZIP 升级、追溯落盘和 `/action/...` 接口。
- `web/`
  前端页面，复用原四模块结构并改为 本机维护语义。
- `data/`
  本地 JSON 文件，保存节点状态、追溯记录、升级任务和边缘计算管理模块接入配置。
- `logs/`
  运维日志、示例运行日志和日志归档 ZIP 输出目录。
- `uploads/`
  本地上传的 ZIP 升级包缓存目录。
- `backups/`
  本地升级时的安装目录备份，用于失败回滚。
- `scripts/`
  烟雾测试与运行状态重置脚本。
- `playwright-tests/`
  前端 Playwright 冒烟测试。

## 当前接口

- `GET /action/maintenanceSummary`
- `GET /action/nodeSnapshot`
- `GET /action/nodeHeartbeat`
- `GET /action/nodeServices`
- `GET /action/edgeAppSnapshot`
- `GET /action/edgeAppProfile`
- `GET /action/edgeAppAutoDetect`
- `GET /action/logSnapshot`
- `GET /action/upgradeSnapshot`
- `GET /action/tableSnapshot`
- `GET /action/traceSnapshot`
- `GET /action/maintenanceAction`
- `POST /action/upgradePackage`
- `POST /action/tableUpload`

## 当前支持的功能

- 本机运行节点监测
- 边缘计算管理模块本体接入配置与自动识别
- 软件日志诊断与异常摘要
- ZIP 本地升级
- CSV / Excel 表格上传处理与预览摘要
- 升级后自动推理测试 / 手动推理测试
- 软件重启
- 日志打包
- 维护验证 / 基线 / 巡检留痕

## 测试与重置

升级链路烟雾测试：

```powershell
.\scripts\smoke-upgrade.ps1
```

该脚本会创建临时测试安装目录，验证一次成功升级和一次失败回滚，然后自动恢复原来的软件接入配置。

恢复到干净首启状态：

```powershell
.\scripts\reset-runtime.ps1
```

这会清掉本地演示任务、追溯记录、上传包和备份目录，再重新启动服务。

前端冒烟测试：

```powershell
cd .\playwright-tests
npm install
npm test
```
