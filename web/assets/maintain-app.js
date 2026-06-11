(function () {
  const config = window.EDGE_MAINTAIN_CONFIG || {};
  const app = document.getElementById("app");
  const views = ["overview", "tables", "node", "upgrade", "logs", "trace", "accounts"];
  const state = {
    activeView: getViewFromHash(),
    activeDeviceId: null,
    devices: [],
    deviceOnline: {},
    showDeviceModal: false,
    editingDevice: null,
    summary: null,
    snapshot: null,
    services: null,
    edgeApp: null,
    logs: null,
    upgrade: null,
    tables: null,
    trace: null,
    actionMessage: "",
    edgeProfileMessage: "",
    deviceMessage: "",
    edgeDetection: null,
    lastActionOutput: "",
    showRecentLogs: false,
    showTraceTimeline: false,
    scanResults: [],
    pollTimer: null
  };

  function getViewFromHash() {
    const hash = window.location.hash.replace(/^#\/?/, "").split("?")[0];
    return views.includes(hash) ? hash : "overview";
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  async function fetchJson(path, extraParams = {}) {
    let url = `${config.apiBase}${path}`;
    const params = new URLSearchParams(extraParams);
    if (state.activeDeviceId && !params.has("deviceId")) {
      params.set("deviceId", state.activeDeviceId);
    }
    const qs = params.toString();
    if (qs) url += (path.includes("?") ? "&" : "?") + qs;
    const response = await fetch(url, { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  function statusClass(value) {
    const key = String(value || "").toLowerCase();
    if (["ready", "running", "healthy", "up", "completed"].includes(key)) return "status-ready";
    if (["warning", "waiting", "scaffold"].includes(key)) return "status-warning";
    if (["critical", "error", "failed", "stopped", "missing", "unknown", "down"].includes(key)) return "status-stopped";
    return "status-unknown";
  }

  function formatPercent(value) {
    return `${Number(value || 0).toFixed(1)}%`;
  }

  function formatFileSize(value) {
    const size = Number(value || 0);
    if (size >= 1024 * 1024) return `${(size / 1024 / 1024).toFixed(1)} MB`;
    if (size >= 1024) return `${(size / 1024).toFixed(1)} KB`;
    return `${size} B`;
  }

  function viewMeta(view) {
    const meta = {
      overview: ["3588分布式终端总览", "这里只看3588分布式终端的整体运行状态，不把日志、追溯和升级任务全部铺开。"],
      tables: ["表格处理", "支持上传 CSV 和 Excel 数据表，先完成字段检查、结构预览和处理结果回看。"],
      node: ["运维系统运行节点", "聚焦运维系统本机运行环境、网络接口和服务状态。"],
      upgrade: ["运维系统升级维护", "集中处理运维系统的 ZIP 本地升级、软件重启、日志打包和推理测试。"],
      logs: ["运维系统日志诊断", "进入这个模块后才加载与运维系统相关的日志快照，最近日志默认折叠。"],
      trace: ["运维系统运行追溯", "汇总运维系统的验证、基线、巡检和时间线留痕。"],
      accounts: ["运维账号", "保留调试和演示运维系统需要的最小账号集。"]
    };
    return meta[view] || meta.overview;
  }

  // -------------------------------------------------------------------
  // 设备管理
  // -------------------------------------------------------------------

  async function loadDevices() {
    try {
      const result = await fetch("/deviceList");
      state.devices = result?.datas?.devices || [];
      state.deviceOnline = {};
      state.devices.forEach((d) => {
        state.deviceOnline[d.deviceId] = d.status === "online";
      });
    } catch (err) {
      state.devices = [];
      state.deviceOnline = {};
    }
  }

  function switchDevice(deviceId) {
    state.activeDeviceId = deviceId || null;
    state.summary = null;
    state.snapshot = null;
    state.services = null;
    state.edgeApp = null;
    state.logs = null;
    state.upgrade = null;
    state.tables = null;
    state.trace = null;
    switchView(state.activeView, { force: true });
  }

  async function saveDevice(data) {
    const result = await postJson("/deviceSave", data);
    state.deviceMessage = result?.datas?.message || "设备已保存";
    await loadDevices();
    if (data.deviceId && !state.activeDeviceId) switchDevice(data.deviceId);
    render();
  }

  async function deleteDevice(deviceId) {
    if (!confirm(`确认删除设备 ${deviceId}？`)) return;
    const result = await postJson("/deviceDelete", { deviceId });
    state.deviceMessage = result?.datas?.message || "设备已删除";
    if (state.activeDeviceId === deviceId) switchDevice(null);
    await loadDevices();
    render();
  }

  async function testDeviceConnection(data) {
    const result = await postJson("/deviceTestConnection", data);
    state.deviceMessage = result?.datas?.message
      || (result?.datas?.connected ? "SSH 连接成功" : "SSH 连接失败");
    state.lastActionOutput = result?.datas?.deviceInfo || result?.resp_msg || "";
    render();
  }

  async function scanDevices() {
    state.deviceMessage = "正在扫描局域网设备...";
    render();
    try {
      const result = await postJson("/deviceScan", {});
      state.scanResults = result?.datas?.candidates || [];
      state.deviceMessage = `扫描完成，发现 ${state.scanResults.length} 个候选设备`;
    } catch (err) {
      state.deviceMessage = "扫描失败: " + err.message;
      state.scanResults = [];
    }
    render();
  }

  async function postJson(path, data) {
    const response = await fetch(`${config.apiBase}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
      cache: "no-store"
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  // -------------------------------------------------------------------

  async function loadBase(options = {}) {
    const force = Boolean(options.force);
    const touchHeartbeat = Boolean(options.touchHeartbeat);
    if (!force && !touchHeartbeat && state.summary && state.snapshot) return;
    const [summary, snapshot] = await Promise.all([
      fetchJson("/maintenanceSummary"),
      touchHeartbeat ? fetchJson("/nodeHeartbeat") : fetchJson("/nodeSnapshot")
    ]);
    state.summary = summary;
    state.snapshot = snapshot;
    if (!options.keepMessage) {
      state.actionMessage = touchHeartbeat ? snapshot?.datas?.summary || "节点心跳已写入" : "节点状态已刷新";
    }
  }

  async function ensureViewData(view, options = {}) {
    const force = Boolean(options.force);
    await loadBase(options);
    if (view === "node" && (force || !state.services || !state.edgeApp)) {
      const [services, edgeApp] = await Promise.all([
        fetchJson("/nodeServices"),
        fetchJson("/edgeAppSnapshot")
      ]);
      state.services = services;
      state.edgeApp = edgeApp;
    }
    if (view === "logs" && (force || !state.logs)) state.logs = await fetchJson("/logSnapshot");
    if (view === "upgrade" && (force || !state.upgrade)) state.upgrade = await fetchJson("/upgradeSnapshot");
    if (view === "tables" && (force || !state.tables)) state.tables = await fetchJson("/tableSnapshot");
    if (view === "trace" && (force || !state.trace)) state.trace = await fetchJson("/traceSnapshot");
  }

  async function switchView(view, options = {}) {
    state.activeView = views.includes(view) ? view : "overview";
    await ensureViewData(state.activeView, options);
    render();
  }

  async function refreshCurrent(options = {}) {
    await switchView(state.activeView, { ...options, force: true });
  }

  async function runMaintenanceAction(action, extraParams = {}) {
    const params = new URLSearchParams({ action, ...extraParams });
    const result = await fetchJson(`/maintenanceAction?${params.toString()}`);
    state.actionMessage = result?.datas?.summary || "运维系统维护动作已执行";
    state.lastActionOutput = result?.datas?.output || "";
    state.summary = null;
    state.snapshot = null;
    if (["local-upgrade", "collect-logs", "restart-software", "run-inference-test"].includes(action)) state.upgrade = null;
    if (action === "collect-logs") state.logs = null;
    if (["record-validation", "record-baseline", "record-patrol", "local-upgrade", "collect-logs", "restart-software", "run-inference-test"].includes(action)) state.trace = null;
    if (["local-upgrade", "run-inference-test"].includes(action)) state.edgeApp = null;
    await switchView(state.activeView, { force: true, keepMessage: true });
  }

  function readEdgeProfileForm() {
    const read = (name) => app.querySelector(`[data-edge-field="${name}"]`)?.value?.trim() || "";
    return {
      appName: read("appName"),
      processPattern: read("processPattern"),
      executablePath: read("executablePath"),
      installDir: read("installDir"),
      versionFile: read("versionFile"),
      startupCommand: read("startupCommand"),
      inferenceCommand: read("inferenceCommand"),
      inferenceWorkDir: read("inferenceWorkDir"),
      inferenceExpectPattern: read("inferenceExpectPattern"),
      inferenceTimeoutSec: read("inferenceTimeoutSec"),
      autoInferenceAfterUpgrade: app.querySelector('[data-edge-field="autoInferenceAfterUpgrade"]')?.value || "false",
      notes: read("notes"),
      logPaths: app.querySelector('[data-edge-field="logPaths"]')?.value || ""
    };
  }

  async function saveEdgeProfile() {
    const payload = readEdgeProfileForm();
    const params = new URLSearchParams(payload);
    const result = await fetchJson(`/edgeAppProfile?${params.toString()}`);
    state.edgeApp = result;
    state.edgeDetection = null;
    state.edgeProfileMessage = result?.datas?.summary || "运维系统配置已保存";
    render();
  }

  async function autoDetectEdgeProfile() {
    const result = await fetchJson("/edgeAppAutoDetect");
    state.edgeApp = result;
    state.edgeDetection = result?.datas?.detection || null;
    state.edgeProfileMessage = result?.datas?.summary || "已完成自动识别";
    render();
  }

  async function uploadUpgradePackage(file) {
    const formData = new FormData();
    formData.append("file", file);
    const response = await fetch(`${config.apiBase}/upgradePackage`, {
      method: "POST",
      body: formData
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    return response.json();
  }

  async function uploadAndRunUpgrade(file) {
    const uploadResult = await uploadUpgradePackage(file);
    state.actionMessage = uploadResult?.datas?.summary || "升级包已上传";
    await runMaintenanceAction("local-upgrade", {
      packageId: uploadResult?.datas?.package?.packageId || ""
    });
  }

  async function uploadTableFile(file) {
    const formData = new FormData();
    formData.append("file", file);
    const response = await fetch(`${config.apiBase}/tableUpload`, {
      method: "POST",
      body: formData
    });
    if (!response.ok) {
      let message = `HTTP ${response.status}`;
      try {
        const errorBody = await response.json();
        message = errorBody?.resp_msg || message;
      } catch (error) {
      }
      throw new Error(message);
    }
    return response.json();
  }

  async function uploadAndProcessTable(file) {
    const uploadResult = await uploadTableFile(file);
    state.actionMessage = uploadResult?.datas?.summary || "表格已上传并处理";
    state.tables = null;
    await switchView("tables", { force: true, keepMessage: true });
  }

  function getNavItems(modules) {
    const map = Object.fromEntries((modules || []).map((item) => [item.key, item]));
    return [
      { key: "overview", label: "终端总览", hint: "3588分布式终端整体状态与模块进度", status: "ready" },
      { key: "tables", label: "表格处理", hint: "CSV、Excel 数据导入", status: map.table?.status || "unknown" },
      { key: "node", label: "运行节点", hint: "节点状态、接口、服务", status: map.node?.status || "unknown" },
      { key: "logs", label: "软件日志", hint: "日志源、异常与快照", status: map.log?.status || "unknown" },
      { key: "upgrade", label: "软件升级", hint: "ZIP、本地重启和日志打包", status: map.upgrade?.status || "unknown" },
      { key: "trace", label: "运行追溯", hint: "验证、基线、巡检", status: map.trace?.status || "unknown" },
      { key: "accounts", label: "运维账号", hint: "调试和演示登录信息", status: "ready" }
    ];
  }

  function miniCards(items) {
    return items.map((item) => `
      <article class="mini-card compact-card">
        <div class="label">${escapeHtml(item.label)}</div>
        <div class="value ${item.code ? "value-code" : ""}">${escapeHtml(item.value ?? 0)}</div>
        <div class="subtle">${escapeHtml(item.hint || "")}</div>
      </article>
    `).join("");
  }

  function renderModules(modules) {
    return (modules || []).map((item) => `
      <article class="module-card">
        <div class="module-meta">
          <h3>${escapeHtml(item.title)}</h3>
          <span class="status ${statusClass(item.status)}">${escapeHtml(item.status)}</span>
        </div>
        <p>${escapeHtml(item.summary)}</p>
        <div class="module-foot">
          <span class="module-label">下一步</span>
          <span>${escapeHtml(item.nextStep)}</span>
        </div>
      </article>
    `).join("");
  }

  function renderMetrics(metrics) {
    return (metrics || []).map((item) => `
      <article class="metric-card">
        <div class="metric-card-head">
          <strong>${escapeHtml(item.label)}</strong>
          <span>${formatPercent(item.percent)}</span>
        </div>
        <div class="progress"><div class="progress-fill" style="width:${Math.max(4, Math.min(100, Number(item.percent || 0)))}%"></div></div>
        <p>${escapeHtml(item.detail)}</p>
      </article>
    `).join("");
  }

  function renderInterfaces(interfaces) {
    if (!(interfaces || []).length) return `<div class="empty-state">暂无网络接口信息</div>`;
    return `<div class="table-wrap"><table class="data-table"><thead><tr><th>接口名</th><th>IPv4</th><th>MAC</th><th>状态</th></tr></thead><tbody>${interfaces.map((item) => `<tr><td>${escapeHtml(item.name)}</td><td>${escapeHtml(item.ipv4)}</td><td>${escapeHtml(item.mac)}</td><td><span class="status ${statusClass(item.state)}">${escapeHtml(item.state)}</span></td></tr>`).join("")}</tbody></table></div>`;
  }

  function renderServices(services) {
    if (!(services || []).length) return `<div class="empty-state">暂无服务状态</div>`;
    return `<div class="table-wrap"><table class="data-table"><thead><tr><th>服务</th><th>状态</th><th>来源</th><th>实例数</th><th>说明</th></tr></thead><tbody>${services.map((item) => `<tr><td><strong>${escapeHtml(item.label)}</strong><div class="subtle">${escapeHtml(item.name)}</div></td><td><span class="status ${statusClass(item.status)}">${escapeHtml(item.status)}</span></td><td>${escapeHtml(item.source)}</td><td>${escapeHtml(item.count)}</td><td>${escapeHtml(item.detail)}</td></tr>`).join("")}</tbody></table></div>`;
  }

  function renderEdgeAppCard(response) {
    const data = response?.datas || {};
    const profile = data.profile || {};
    const runtime = data.runtime || {};
    const processes = data.processes || [];
    const logs = data.logs || [];
    const detection = state.edgeDetection || data.detection || {};
    const processCandidates = detection.processCandidates || [];
    const logCandidates = detection.logCandidates || [];
    const versionCandidates = detection.versionCandidates || [];
    return `<section class="panel section-gap"><div class="section-head"><div><h2>运维系统本体监控</h2><p>程序启动时会先自动尝试识别运维系统的候选进程、可执行文件、安装目录、版本文件和日志路径；这里也支持你在前端手动修正，并配置升级后的推理测试。</p></div><span class="status ${statusClass(runtime.status)}">${escapeHtml(runtime.status || "unknown")}</span></div><div class="mini-grid mini-grid-overview">${miniCards([{ label: "软件名称", value: profile.appName || "运维系统", hint: "可在配置文件中修改" }, { label: "实例数", value: runtime.instanceCount ?? 0, hint: `可用日志 ${runtime.availableLogCount ?? 0} 个` }, { label: "当前版本", value: runtime.version || "-", hint: runtime.versionSource || "-" }, { label: "监控时间", value: runtime.monitoredAt || "-", hint: profile.processPattern || "-" }, { label: "推理测试状态", value: runtime.inferenceStatus || "waiting", hint: runtime.lastInferenceAt || "-" }, { label: "推理测试摘要", value: runtime.lastInferenceSummary || "-", hint: "升级后验证 / 手动测试" }])}</div><div class="detail-grid section-gap-sm"><article class="detail-card"><div class="detail-title">软件接入配置</div><div class="config-form"><label class="form-field"><span>软件名称</span><input data-edge-field="appName" value="${escapeHtml(profile.appName || "")}"></label><label class="form-field"><span>进程匹配</span><input data-edge-field="processPattern" value="${escapeHtml(profile.processPattern || "")}"></label><label class="form-field"><span>可执行路径</span><input data-edge-field="executablePath" value="${escapeHtml(profile.executablePath || "")}"></label><label class="form-field"><span>安装目录</span><input data-edge-field="installDir" value="${escapeHtml(profile.installDir || "")}"></label><label class="form-field"><span>版本文件</span><input data-edge-field="versionFile" value="${escapeHtml(profile.versionFile || "")}"></label><label class="form-field"><span>启动命令</span><input data-edge-field="startupCommand" value="${escapeHtml(profile.startupCommand || "")}"></label><label class="form-field"><span>推理测试命令</span><input data-edge-field="inferenceCommand" value="${escapeHtml(profile.inferenceCommand || "")}" placeholder="如：python infer.py --input demo.dat"></label><label class="form-field"><span>推理工作目录</span><input data-edge-field="inferenceWorkDir" value="${escapeHtml(profile.inferenceWorkDir || "")}"></label><label class="form-field"><span>结果匹配关键字</span><input data-edge-field="inferenceExpectPattern" value="${escapeHtml(profile.inferenceExpectPattern || "")}" placeholder="如：PASS 或 score=0.98"></label><label class="form-field"><span>推理超时(秒)</span><input data-edge-field="inferenceTimeoutSec" value="${escapeHtml(profile.inferenceTimeoutSec || 60)}"></label><label class="form-field"><span>升级后自动执行</span><select data-edge-field="autoInferenceAfterUpgrade"><option value="true" ${profile.autoInferenceAfterUpgrade ? "selected" : ""}>开启</option><option value="false" ${profile.autoInferenceAfterUpgrade ? "" : "selected"}>关闭</option></select></label><label class="form-field form-field-wide"><span>日志路径</span><textarea data-edge-field="logPaths">${escapeHtml((profile.logPaths || []).join("\n"))}</textarea></label><label class="form-field form-field-wide"><span>说明</span><textarea data-edge-field="notes">${escapeHtml(profile.notes || "")}</textarea></label></div><div class="form-actions"><button class="action-btn primary" data-edge-action="save">保存配置</button><button class="action-btn" data-edge-action="autodetect">重新自动识别</button></div>${state.edgeProfileMessage ? `<div class="inline-message">${escapeHtml(state.edgeProfileMessage)}</div>` : ""}</article><article class="detail-card"><div class="detail-title">软件进程快照</div>${processes.length ? `<div class="process-list">${processes.map((item) => `<div class="process-item">${escapeHtml(item.summary)}</div>`).join("")}</div>` : `<div class="empty-state">当前没有匹配到运维系统进程，后续可把真实进程名写入配置文件或点“重新自动识别”。</div>`}</article></div><div class="source-grid section-gap-sm">${logs.map((item) => `<article class="source-card"><div class="module-meta"><h3>${escapeHtml(item.path)}</h3><span class="status ${statusClass(item.status)}">${escapeHtml(item.status)}</span></div><p>${escapeHtml(item.preview || "-")}</p></article>`).join("") || `<div class="empty-state">当前没有日志路径配置</div>`}</div>${detection.summary ? `<section class="panel section-gap-sm auto-detect-panel"><div class="section-head"><div><h2>自动识别结果</h2><p>${escapeHtml(detection.summary)}</p></div></div><div class="detail-grid"><article class="detail-card"><div class="detail-title">候选进程</div>${processCandidates.length ? `<div class="process-list">${processCandidates.map((item) => `<div class="process-item">${escapeHtml(item.summary)}</div>`).join("")}</div>` : `<div class="empty-state">没有找到明显的运维系统候选进程</div>`}</article><article class="detail-card"><div class="detail-title">候选版本与日志</div><div class="process-list">${versionCandidates.map((item) => `<div class="process-item">${escapeHtml(item.summary)}</div>`).join("") || `<div class="empty-state">没有找到版本文件候选</div>`}${logCandidates.map((item) => `<div class="process-item">${escapeHtml(item.summary)}</div>`).join("") || `<div class="empty-state">没有找到日志路径候选</div>`}</div></article></div></section>` : ""}</section>`;
  }

  function renderLogSources(sources) {
    if (!(sources || []).length) return `<div class="empty-state">暂无日志源信息</div>`;
    return sources.map((item) => `<article class="source-card"><div class="module-meta"><h3>${escapeHtml(item.name)}</h3><span class="status ${statusClass(item.status)}">${escapeHtml(item.status)}</span></div><p>${escapeHtml(item.description)}</p><div class="source-foot"><span>${escapeHtml(item.path)}</span><strong>${escapeHtml(item.count)} lines</strong></div></article>`).join("");
  }

  function renderIssues(issues) {
    if (!(issues || []).length) return `<div class="empty-state">当前没有检测到明显异常条目</div>`;
    return issues.map((item) => `<article class="issue-card"><div class="issue-head"><span class="status ${statusClass(item.level)}">${escapeHtml(item.level)}</span><span class="subtle">${escapeHtml(item.source)}</span></div><p>${escapeHtml(item.line)}</p></article>`).join("");
  }

  function renderRecentLogs(recent) {
    if (!(recent || []).length) return `<div class="empty-state">暂无最近日志</div>`;
    return `<div class="table-wrap"><table class="data-table"><thead><tr><th>来源</th><th>等级</th><th>内容</th></tr></thead><tbody>${recent.map((item) => `<tr><td>${escapeHtml(item.source)}</td><td><span class="status ${statusClass(item.level)}">${escapeHtml(item.level)}</span></td><td class="log-line-cell">${escapeHtml(item.line)}</td></tr>`).join("")}</tbody></table></div>`;
  }

  function renderUpgradeChannels(channels) {
    if (!(channels || []).length) return `<div class="empty-state">暂无升级通道信息</div>`;
    return channels.map((item) => `<article class="channel-card"><div class="service-meta"><h3>${escapeHtml(item.name)}</h3><span class="status ${statusClass(item.status)}">${escapeHtml(item.status)}</span></div><p>${escapeHtml(item.description)}</p><div class="channel-entry">${escapeHtml(item.entry)}</div></article>`).join("");
  }

  function upgradeActionLabel(action) {
    const labels = {
      "local-upgrade": "本地 ZIP 升级",
      "post-upgrade-inference": "升级后推理测试",
      "run-inference-test": "手动推理测试",
      "restart-software": "重启软件",
      "collect-logs": "打包日志",
      "record-validation": "记录验证",
      "record-baseline": "标记基线",
      "record-patrol": "记录巡检"
    };
    return labels[action] || action;
  }

  function renderUpgradeTasks(tasks) {
    if (!(tasks || []).length) return `<div class="empty-state">当前还没有升级或维护任务记录</div>`;
    return [...tasks].reverse().slice(0, 8).map((item) => `<article class="task-card"><div class="service-meta"><strong>${escapeHtml(upgradeActionLabel(item.action))}</strong><span class="status ${statusClass(item.status)}">${escapeHtml(item.status)}</span></div><div class="record-meta">${escapeHtml(item.time)} · ${escapeHtml(item.channel)} · ${escapeHtml(item.target)}</div><p>${escapeHtml(item.summary)}</p></article>`).join("");
  }

  function renderTraceCategories(categories) {
    if (!(categories || []).length) return `<div class="empty-state">当前还没有追溯分类统计</div>`;
    return categories.map((item) => `<article class="category-card"><div class="module-meta"><h3>${escapeHtml(item.name)}</h3><span class="status ${statusClass(item.status)}">${escapeHtml(item.status)}</span></div><div class="record-meta">${escapeHtml(item.lastTime || "-")}</div><p>累计 ${escapeHtml(item.count ?? 0)} 条，最近结果 ${escapeHtml(item.lastResult || "-")}</p></article>`).join("");
  }

  function renderTraceAssets(assets) {
    if (!(assets || []).length) return `<div class="empty-state">当前没有追溯资产信息</div>`;
    return assets.map((item) => `<article class="source-card"><div class="module-meta"><h3>${escapeHtml(item.name)}</h3><span class="status ${statusClass(item.status)}">${escapeHtml(item.status)}</span></div><p>${escapeHtml(item.detail)}</p><div class="source-foot"><span>${escapeHtml(item.path)}</span></div></article>`).join("");
  }

  function renderTraceRecords(records) {
    if (!(records || []).length) return `<div class="empty-state">当前还没有追溯时间线</div>`;
    return records.map((item) => `<article class="record-card"><div class="record-meta">${escapeHtml(item.time)} · ${escapeHtml(item.category)} · ${escapeHtml(item.result)}</div><strong>${escapeHtml(item.content)}</strong></article>`).join("");
  }

  function renderCheckpoints(checkpoints) {
    if (!(checkpoints || []).length) return `<div class="empty-state">当前还没有运行检查点</div>`;
    return checkpoints.map((item) => `<article class="mini-card"><div class="module-meta"><div class="label">${escapeHtml(item.title)}</div><span class="status ${statusClass(item.status)}">${escapeHtml(item.status)}</span></div><div class="value">${escapeHtml(item.value || "-")}</div><div class="subtle">${escapeHtml(item.detail || "")}</div></article>`).join("");
  }

  function renderSidebar(navItems, node) {
    const deviceLabel = state.activeDeviceId
      ? `已连接: ${state.activeDeviceId}`
      : "本机模式 (Windows)";
    const deviceHint = state.activeDeviceId
      ? "SSH 远端 RK3588 设备"
      : "使用 psutil 监控本机";

    return `<aside class="sidebar panel">
      <div class="sidebar-brand">
        <div class="eyebrow">${escapeHtml(config.projectCode || "rk3588_terminal_maintain")}</div>
        <h1>${escapeHtml(config.projectName || "运维系统")}</h1>
        <p>围绕3588分布式终端的运行、日志、升级和追溯做统一运维。</p>
      </div>
      <div class="sidebar-device">
        <div class="sidebar-device-label">目标设备</div>
        <div class="device-select-row">
          <select class="device-select" data-device-select>
            <option value="">🖥 本机 (Windows)</option>
            ${state.devices.map((d) => `<option value="${escapeHtml(d.deviceId)}" ${d.deviceId === state.activeDeviceId ? "selected" : ""}>📡 ${escapeHtml(d.hostname || d.deviceId)} (${escapeHtml(d.ip)}) ${state.deviceOnline[d.deviceId] ? "🟢" : "🔴"}</option>`).join("")}
          </select>
        </div>
        <div class="device-select-actions">
          <button class="action-btn-sm" data-device-action="manage">管理设备</button>
          <button class="action-btn-sm" data-device-action="scan">扫描</button>
        </div>
        <div class="sidebar-node-label">${escapeHtml(deviceLabel)}</div>
        <span class="device-hint">${escapeHtml(deviceHint)}</span>
        <strong>${escapeHtml(node.hostname || "-")}</strong>
        <span>${escapeHtml(node.ip || "-")} · ${escapeHtml(node.arch || "-")}</span>
      </div>
      <nav class="nav-list">${navItems.map((item) => `<button class="nav-item ${item.key === state.activeView ? "nav-item-active" : ""}" data-view="${escapeHtml(item.key)}"><div class="nav-meta"><strong>${escapeHtml(item.label)}</strong><span class="status ${statusClass(item.status)}">${escapeHtml(item.status)}</span></div><span class="nav-hint">${escapeHtml(item.hint)}</span></button>`).join("")}</nav>
    </aside>`;
  }

  function renderTopbar(node) {
    const meta = viewMeta(state.activeView);
    const deviceTag = state.activeDeviceId
      ? `<span class="device-tag">📡 ${escapeHtml(state.activeDeviceId)}</span>`
      : `<span class="device-tag">💻 本机</span>`;
    return `<section class="panel topbar"><div class="topbar-main"><div><div class="eyebrow">${deviceTag} 当前模块</div><h2>${escapeHtml(meta[0])}</h2><p>${escapeHtml(meta[1])}</p></div><div class="topbar-actions"><button class="action-btn primary" data-action="refresh">刷新模块</button><button class="action-btn" data-action="heartbeat">写入节点心跳</button></div></div><div class="topbar-foot"><span class="status ${statusClass(node.healthStatus)}">${escapeHtml(node.healthStatus || "unknown")}</span><span class="action-tip">${escapeHtml(state.actionMessage || node.healthSummary || "准备就绪")}</span><span class="last-updated">⏱ ${new Date().toLocaleTimeString()}</span></div></section>`;
  }

  function renderOverview(summary, snapshot) {
    const node = snapshot.node || {};
    return `<section class="panel"><div class="section-head"><div><h2>软件总况</h2><p>这里只展示运维系统的整体运行状态和节点摘要，不展开大段日志和时间线。</p></div></div><div class="mini-grid mini-grid-overview">${miniCards([{ label: "节点编号", value: node.nodeId || "-", hint: "软件运行节点唯一标识", code: true }, { label: "软件版本", value: node.softwareVersion || "-", hint: "当前运维系统运行版本" }, { label: "心跳次数", value: node.heartbeatCount ?? 0, hint: `最近心跳 ${node.lastHeartbeatAt || "-"}` }, { label: "节点健康", value: node.healthStatus || "unknown", hint: node.healthSummary || "-" }])}</div></section><section class="panel section-gap"><div class="section-head"><div><h2>四个运维模块</h2><p>点击左侧导航进入对应模块，查看围绕运维系统的节点、日志、升级、表格处理和追溯能力。</p></div></div><div class="module-grid">${renderModules(summary.modules || [])}</div></section>`;
  }

  function renderNodePage(snapshot, servicesResponse, edgeAppResponse) {
    const node = snapshot.node || {};
    const resources = snapshot.resources || {};
    const metrics = snapshot.metrics || [];
    const interfaces = snapshot.interfaces || [];
    const services = servicesResponse?.datas?.services || [];
    return `<section class="panel"><div class="section-head"><div><h2>运行环境资源</h2><p>聚焦运维系统本机运行环境的状态，便于确认软件运行环境是否稳定。</p></div></div><div class="metric-grid">${renderMetrics(metrics)}</div></section><section class="panel section-gap"><div class="detail-grid"><article class="detail-card"><div class="detail-title">运行节点档案</div><div class="detail-list"><div><span>系统版本</span><strong>${escapeHtml(node.distro || "-")}</strong></div><div><span>内核版本</span><strong>${escapeHtml(node.kernel || "-")}</strong></div><div><span>系统架构</span><strong>${escapeHtml(node.arch || "-")}</strong></div><div><span>CPU 型号</span><strong>${escapeHtml(node.cpuModel || "-")}</strong></div><div><span>CPU 核心</span><strong>${escapeHtml(node.cpuCores || "-")}</strong></div><div><span>软件版本</span><strong>${escapeHtml(node.softwareVersion || "-")}</strong></div></div></article><article class="detail-card"><div class="detail-title">资源摘要</div><div class="detail-list"><div><span>CPU 总负载</span><strong>${formatPercent(resources.cpuUsage)}</strong></div><div><span>最高单核</span><strong>${formatPercent(resources.cpuMaxCore)}</strong></div><div><span>内存占用</span><strong>${formatPercent(resources.memoryUsage)}</strong></div><div><span>磁盘占用</span><strong>${formatPercent(resources.diskUsage)}</strong></div><div><span>内存用量</span><strong>${escapeHtml(Number(resources.memoryUsedMb || 0).toFixed(0))} / ${escapeHtml(Number(resources.memoryTotalMb || 0).toFixed(0))} MB</strong></div><div><span>磁盘用量</span><strong>${escapeHtml(Number(resources.diskUsedGb || 0).toFixed(1))} / ${escapeHtml(Number(resources.diskTotalGb || 0).toFixed(1))} GB</strong></div><div><span>系统负载</span><strong>${escapeHtml(resources.loadAverage || "-")}</strong></div></div></article></div></section><section class="panel section-gap"><div class="section-head"><div><h2>网络接口</h2><p>用于确认运维系统所在本机当前对外可访问的网卡与地址。</p></div></div>${renderInterfaces(interfaces)}</section><section class="panel section-gap"><div class="section-head"><div><h2>软件相关服务状态</h2><p>通过进程和文件系统两类来源展示 运维系统关键组成状态。</p></div></div>${renderServices(services)}</section>${renderEdgeAppCard(edgeAppResponse)}`;
  }

  function renderLogsPage(logData) {
    const summary = logData.summary || {};
    return `<section class="panel"><div class="section-head"><div><h2>软件日志概况</h2><p>只在进入日志模块时读取与运维系统相关的日志快照，避免日志内容默认占满主界面。</p></div><span class="status ${statusClass(summary.health)}">${escapeHtml(summary.health || "unknown")}</span></div><div class="mini-grid mini-grid-logs">${miniCards([{ label: "日志源", value: summary.sourceCount, hint: "已纳入快照的来源数量" }, { label: "异常条目", value: summary.issueCount, hint: "warning / error / critical" }, { label: "错误条目", value: summary.errorCount, hint: "error 等级" }, { label: "告警条目", value: summary.warningCount, hint: "warning 等级" }])}</div></section><section class="panel section-gap"><div class="section-head"><div><h2>日志源状态</h2><p>确认运维系统日志和本地维护日志是否已纳入采集。</p></div></div><div class="source-grid">${renderLogSources(logData.sources || [])}</div></section><section class="panel section-gap"><div class="section-head"><div><h2>异常摘要</h2><p>优先展示 warning、error、critical 条目，最近软件日志默认收起。</p></div><button class="action-btn" data-toggle="logs">${state.showRecentLogs ? "收起最近日志" : "展开最近日志"}</button></div><div class="issue-list">${renderIssues(logData.issues || [])}</div>${state.showRecentLogs ? `<div class="section-gap-sm">${renderRecentLogs(logData.recent || [])}</div>` : `<div class="empty-state section-gap-sm">最近日志已折叠，点击右上角按钮再展开查看。</div>`}</section>`;
  }

  function renderUpgradePage(upgradeData) {
    const summary = upgradeData.summary || {};
    const latestPackage = upgradeData.latestPackage;
    const latestInference = upgradeData.latestInference || {};
    return `<section class="panel"><div class="section-head"><div><h2>软件升级任务概况</h2><p>把运维系统的 ZIP 本地升级、软件重启、日志打包和推理测试放在同一工作台里，支持升级后自动验证。</p></div><span class="status ${statusClass(summary.health)}">${escapeHtml(summary.health || "unknown")}</span></div><div class="mini-grid mini-grid-logs">${miniCards([{ label: "任务总数", value: summary.totalCount, hint: "累计软件升级和维护任务" }, { label: "完成任务", value: summary.completedCount, hint: "completed" }, { label: "告警任务", value: summary.warningCount ?? 0, hint: "warning" }, { label: "失败任务", value: summary.failedCount, hint: "failed" }])}</div><div class="action-grid"><button class="action-btn primary" data-upgrade-trigger="upload">上传升级包并执行</button><button class="action-btn" data-maint-action="run-inference-test">执行推理测试</button><button class="action-btn" data-maint-action="restart-software">重启软件</button><button class="action-btn" data-maint-action="collect-logs">打包日志</button></div><input type="file" data-upgrade-file accept=".zip,application/zip" hidden>${latestPackage ? `<div class="inline-message section-gap-sm">最近上传：${escapeHtml(latestPackage.fileName || "-")} · ${escapeHtml(latestPackage.uploadedAt || "-")} · ${escapeHtml(formatFileSize(latestPackage.size))}</div>` : `<div class="empty-state section-gap-sm">当前还没有上传本地 ZIP 升级包。</div>`}${latestInference.summary ? `<div class="inline-message section-gap-sm">最近推理测试：${escapeHtml(latestInference.time || "-")} · ${escapeHtml(latestInference.status || "waiting")} · ${escapeHtml(latestInference.summary || "-")}</div>` : ""}</section><section class="panel section-gap"><div class="section-head"><div><h2>升级通道</h2><p>查看运维系统本地升级、重启、日志打包和推理测试通道的就绪状态。</p></div></div><div class="channel-grid">${renderUpgradeChannels(upgradeData.channels || [])}</div></section><section class="panel section-gap"><div class="section-head"><div><h2>最近任务</h2><p>这里只展示运维系统升级和维护任务，不再和其他模块的记录混排。</p></div></div><div class="task-list">${renderUpgradeTasks(upgradeData.tasks || [])}</div>${state.lastActionOutput ? `<div class="log-box">${escapeHtml(state.lastActionOutput)}</div>` : ""}</section>`;
  }

  function renderTableHistory(tasks) {
    if (!(tasks || []).length) return `<div class="empty-state">当前还没有表格上传记录</div>`;
    return tasks.map((item) => `<article class="task-card"><div class="service-meta"><strong>${escapeHtml(item.fileName || "-")}</strong><span class="status ${statusClass(item.status || "completed")}">${escapeHtml(item.status || "completed")}</span></div><div class="record-meta">${escapeHtml(item.uploadedAt || "-")} · ${escapeHtml(formatFileSize(item.size || 0))} · ${escapeHtml(item.fileType || "table")}</div><p>${escapeHtml(item.summary || "-")}</p><div class="module-foot"><span class="module-label">结构</span><span>${escapeHtml(`${item.rowCount || 0} 行 / ${item.columnCount || 0} 列 / ${item.sheetName || "-"}`)}</span></div></article>`).join("");
  }

  function renderTablePreview(task) {
    if (!task) return `<div class="empty-state">当前还没有上传并处理过的数据表格。</div>`;
    const headers = task.headers || [];
    const rows = task.previewRows || [];
    if (!headers.length) return `<div class="empty-state">表格已上传，但没有解析出可预览字段。</div>`;
    return `<div class="table-wrap"><table class="data-table"><thead><tr>${headers.map((header) => `<th>${escapeHtml(header)}</th>`).join("")}</tr></thead><tbody>${rows.length ? rows.map((row) => `<tr>${headers.map((header) => `<td>${escapeHtml(row[header] ?? "")}</td>`).join("")}</tr>`).join("") : `<tr><td colspan="${headers.length}">当前表格没有数据行。</td></tr>`}</tbody></table></div>`;
  }

  function renderTablePage(tableData) {
    const summary = tableData.summary || {};
    const latest = tableData.latestTask || null;
    const supportedTypes = (tableData.supportedTypes || []).join(" / ");
    return `<section class="panel"><div class="section-head"><div><h2>表格处理概况</h2><p>上传 CSV 和 Excel 后，系统会立即生成字段、行列统计和预览摘要，适合先完成结构化数据导入与批量检查。</p></div><span class="status ${statusClass(summary.latestStatus || "waiting")}">${escapeHtml(summary.latestStatus || "waiting")}</span></div><div class="mini-grid mini-grid-logs">${miniCards([{ label: "上传总数", value: summary.totalCount ?? 0, hint: "累计处理过的数据表" }, { label: "CSV 数量", value: summary.csvCount ?? 0, hint: "csv" }, { label: "Excel 数量", value: summary.excelCount ?? 0, hint: "xlsx / xlsm" }, { label: "累计数据行", value: summary.totalRows ?? 0, hint: `最近上传 ${summary.latestUploadedAt || "-"}` }])}</div><div class="action-grid"><button class="action-btn primary" data-table-trigger="upload">上传数据表格</button></div><input type="file" data-table-file accept=".csv,.xlsx,.xlsm" hidden><div class="inline-message section-gap-sm">支持类型：${escapeHtml(supportedTypes || ".csv / .xlsx / .xlsm")}</div>${latest ? `<div class="inline-message section-gap-sm">最近处理：${escapeHtml(latest.fileName || "-")} · ${escapeHtml(latest.fileType || "-")} · ${escapeHtml(latest.summary || "-")}</div>` : `<div class="empty-state section-gap-sm">当前还没有上传数据表格。</div>`}</section><section class="panel section-gap"><div class="section-head"><div><h2>最新导入摘要</h2><p>先看最新表格的结构，再决定后续要不要加字段映射和导出规则。</p></div></div>${latest ? `<div class="mini-grid mini-grid-overview">${miniCards([{ label: "文件名", value: latest.fileName || "-", hint: latest.uploadedAt || "-" }, { label: "工作表", value: latest.sheetName || "-", hint: (latest.worksheetNames || []).join(" / ") || "-" }, { label: "行列规模", value: `${latest.rowCount || 0} / ${latest.columnCount || 0}`, hint: "数据行 / 字段列" }, { label: "空值数量", value: latest.missingCellCount || 0, hint: latest.encoding || latest.delimiter || "-" }])}</div>` : `<div class="empty-state">上传后这里会展示最新表格的结构摘要。</div>`}</section><section class="panel section-gap"><div class="section-head"><div><h2>字段预览</h2><p>这里只展示前几行样本，避免大表格直接铺满主界面。</p></div></div>${renderTablePreview(latest)}</section><section class="panel section-gap"><div class="section-head"><div><h2>最近导入记录</h2><p>保留最近几次表格处理记录，方便回看不同表格的数据规模和处理结果。</p></div></div><div class="task-list">${renderTableHistory(tableData.tasks || [])}</div></section>`;
  }

  function renderTracePage(traceData) {
    const summary = traceData.summary || {};
    return `<section class="panel"><div class="section-head"><div><h2>软件持续运维概况</h2><p>用摘要卡片和检查点看运维系统维护闭环，而不是一上来就展示整页时间线。</p></div><span class="status ${statusClass(summary.health)}">${escapeHtml(summary.health || "unknown")}</span></div><div class="mini-grid mini-grid-logs">${miniCards([{ label: "追溯总数", value: summary.totalCount, hint: "累计已写入的运维系统运维留痕" }, { label: "分类数量", value: summary.categoryCount, hint: "当前追溯类别数" }, { label: "升级任务", value: summary.taskCount, hint: "已纳入版本与维护任务" }, { label: "日志包", value: summary.bundleCount, hint: "已生成归档 bundle" }])}</div><div class="action-grid"><button class="action-btn primary" data-maint-action="record-validation">记录验证</button><button class="action-btn" data-maint-action="record-baseline">标记基线</button><button class="action-btn" data-maint-action="record-patrol">记录巡检</button></div></section><section class="panel section-gap"><div class="section-head"><div><h2>运行检查点</h2><p>先看运维系统的注册、心跳、基线、验证、巡检和最近升级等关键里程碑。</p></div></div><div class="checkpoint-grid">${renderCheckpoints(traceData.checkpoints || [])}</div></section><section class="panel section-gap"><div class="section-head"><div><h2>追溯分类与资产</h2><p>确认运维系统当前留痕覆盖范围以及本地落盘文件状态，时间线默认折叠。</p></div><button class="action-btn" data-toggle="trace">${state.showTraceTimeline ? "收起时间线" : "展开时间线"}</button></div><div class="category-grid">${renderTraceCategories(traceData.categories || [])}</div><div class="source-grid">${renderTraceAssets(traceData.assets || [])}</div>${state.showTraceTimeline ? `<div class="record-list section-gap-sm">${renderTraceRecords(traceData.recent || [])}</div>` : `<div class="empty-state section-gap-sm">追溯时间线已折叠，点击右上角按钮再展开查看。</div>`}</section>`;
  }

  function renderAccountsPage(accounts) {
    return `<section class="panel"><div class="section-head"><div><h2>运维账号</h2><p>保留最小账号集，方便继续调试和演示运维系统。</p></div></div><div class="accounts">${accounts.map((item) => `<div class="account-item"><strong>${escapeHtml(item.username)}</strong><div class="record-meta">${escapeHtml(item.password)} · ${escapeHtml(item.role)}</div></div>`).join("")}</div></section>`;
  }

  function renderMain(summary, snapshot) {
    if (state.activeView === "overview") return renderOverview(summary, snapshot);
    if (state.activeView === "node") return renderNodePage(snapshot, state.services, state.edgeApp);
    if (state.activeView === "logs") return renderLogsPage(state.logs?.datas || {});
    if (state.activeView === "upgrade") return renderUpgradePage(state.upgrade?.datas || {});
    if (state.activeView === "tables") return renderTablePage(state.tables?.datas || {});
    if (state.activeView === "trace") return renderTracePage(state.trace?.datas || {});
    return renderAccountsPage(config.defaultAccounts || []);
  }

  function render() {
    const summary = state.summary?.datas || {};
    const snapshot = state.snapshot?.datas || {};
    const node = snapshot.node || {};
    const navItems = getNavItems(summary.modules || []);
    app.innerHTML = `<div class="shell"><div class="app-frame">${renderSidebar(navItems, node)}<main class="main-content">${renderTopbar(node)}${renderMain(summary, snapshot)}</main></div>${renderDeviceModal()}</div>`;

    // --- 设备选择器 ---
    app.querySelector("[data-device-select]")?.addEventListener("change", (event) => {
      switchDevice(event.target.value || null);
    });
    app.querySelectorAll("[data-device-action]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const action = btn.getAttribute("data-device-action");
        if (action === "manage") {
          state.showDeviceModal = true;
          state.editingDevice = null;
          state.deviceMessage = "";
          state.lastActionOutput = "";
          state.scanResults = [];
          render();
        }
        if (action === "scan") {
          scanDevices().catch(renderError);
        }
      });
    });

    // --- 设备模态框事件 ---
    app.querySelectorAll("[data-close-modal]").forEach((el) => {
      el.addEventListener("click", () => {
        state.showDeviceModal = false;
        state.editingDevice = null;
        state.deviceMessage = "";
        state.lastActionOutput = "";
        state.scanResults = [];
        render();
      });
    });
    app.querySelector("[data-device-save]")?.addEventListener("click", () => {
      const read = (name) => app.querySelector(`[data-device-field="${name}"]`)?.value?.trim() || "";
      const logPathsRaw = read("logPaths");
      const data = {
        deviceId: read("deviceId"),
        hostname: read("hostname"),
        ip: read("ip"),
        port: parseInt(read("port") || "22", 10),
        username: read("username"),
        authType: read("authType"),
        password: read("password"),
        privateKeyPath: read("authType") === "key" ? read("password") : "",
        installDir: read("installDir"),
        logPaths: logPathsRaw ? logPathsRaw.split("\n").map((s) => s.trim()).filter(Boolean) : [],
      };
      if (!data.deviceId || !data.ip) {
        state.deviceMessage = "设备 ID 和 IP 地址为必填项。";
        render();
        return;
      }
      if (data.authType === "password") data.password = read("password");
      saveDevice(data).catch(renderError);
    });
    app.querySelector("[data-device-test]")?.addEventListener("click", () => {
      const read = (name) => app.querySelector(`[data-device-field="${name}"]`)?.value?.trim() || "";
      const data = {
        deviceId: read("deviceId") || "test-target",
        ip: read("ip"),
        port: parseInt(read("port") || "22", 10),
        username: read("username"),
        authType: read("authType"),
        password: read("authType") === "password" ? read("password") : "",
        privateKeyPath: read("authType") === "key" ? read("password") : "",
      };
      if (!data.ip) {
        state.deviceMessage = "请先填写 IP 地址。";
        render();
        return;
      }
      testDeviceConnection(data).catch(renderError);
    });
    app.querySelector("[data-device-scan-trigger]")?.addEventListener("click", () => {
      scanDevices().catch(renderError);
    });
    app.querySelectorAll("[data-device-edit]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.getAttribute("data-device-edit");
        const d = state.devices.find((x) => x.deviceId === id);
        if (d) {
          state.editingDevice = d;
          state.deviceMessage = "";
          state.lastActionOutput = "";
          state.scanResults = [];
          render();
        }
      });
    });
    app.querySelectorAll("[data-device-delete]").forEach((btn) => {
      btn.addEventListener("click", () => {
        deleteDevice(btn.getAttribute("data-device-delete")).catch(renderError);
      });
    });
    app.querySelectorAll("[data-device-fill]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const ip = btn.getAttribute("data-device-fill");
        const hostname = btn.getAttribute("data-fill-hostname") || ip;
        const ipEl = app.querySelector('[data-device-field="ip"]');
        const hostEl = app.querySelector('[data-device-field="hostname"]');
        const idEl = app.querySelector('[data-device-field="deviceId"]');
        if (ipEl) ipEl.value = ip;
        if (hostEl) hostEl.value = hostname;
        if (idEl && !idEl.value) idEl.value = "rk3588-" + ip.split(".").pop();
        state.deviceMessage = `已填入 ${ip}`;
        state.lastActionOutput = "";
        render();
      });
    });

    // --- 导航和其他事件 ---
    app.querySelectorAll("[data-view]").forEach((button) => {
      button.addEventListener("click", () => {
        const nextView = button.getAttribute("data-view");
        if (nextView === state.activeView) {
          refreshCurrent({ keepMessage: true }).catch(renderError);
          return;
        }
        window.location.hash = nextView;
      });
    });
    app.querySelector('[data-action="refresh"]')?.addEventListener("click", () => refreshCurrent({ keepMessage: false }).catch(renderError));
    app.querySelector('[data-action="heartbeat"]')?.addEventListener("click", () => refreshCurrent({ touchHeartbeat: true, keepMessage: false }).catch(renderError));
    app.querySelectorAll("[data-maint-action]").forEach((button) => button.addEventListener("click", () => runMaintenanceAction(button.getAttribute("data-maint-action")).catch(renderError)));
    app.querySelector('[data-upgrade-trigger="upload"]')?.addEventListener("click", () => {
      app.querySelector("[data-upgrade-file]")?.click();
    });
    app.querySelector("[data-upgrade-file]")?.addEventListener("change", (event) => {
      const file = event.target.files?.[0];
      if (!file) return;
      uploadAndRunUpgrade(file).catch(renderError).finally(() => {
        event.target.value = "";
      });
    });
    app.querySelector('[data-table-trigger="upload"]')?.addEventListener("click", () => {
      app.querySelector("[data-table-file]")?.click();
    });
    app.querySelector("[data-table-file]")?.addEventListener("change", (event) => {
      const file = event.target.files?.[0];
      if (!file) return;
      uploadAndProcessTable(file).catch(renderError).finally(() => {
        event.target.value = "";
      });
    });
    app.querySelector('[data-toggle="logs"]')?.addEventListener("click", () => { state.showRecentLogs = !state.showRecentLogs; render(); });
    app.querySelector('[data-toggle="trace"]')?.addEventListener("click", () => { state.showTraceTimeline = !state.showTraceTimeline; render(); });
    app.querySelector('[data-edge-action="save"]')?.addEventListener("click", () => saveEdgeProfile().catch(renderError));
    app.querySelector('[data-edge-action="autodetect"]')?.addEventListener("click", () => autoDetectEdgeProfile().catch(renderError));
  }

  function renderDeviceModal() {
    if (!state.showDeviceModal) return "";
    const edit = state.editingDevice || {};
    const scanHtml = state.scanResults.length
      ? `<div class="scan-results section-gap-sm"><div class="section-head"><h3>扫描结果 (${state.scanResults.length})</h3></div><div class="scan-list">${state.scanResults.map((d) => `<div class="scan-item" data-scan-ip="${escapeHtml(d.ip)}" data-scan-hostname="${escapeHtml(d.hostname || d.ip)}"><strong>${escapeHtml(d.ip)}</strong><span>${escapeHtml(d.hostname || "")} · SSH ${d.sshOpen ? "🟢" : "🔴"}</span><button class="action-btn-sm" data-device-fill="${escapeHtml(d.ip)}" data-fill-hostname="${escapeHtml(d.hostname || d.ip)}">填入</button></div>`).join("")}</div></div>`
      : "";

    return `<div class="modal-overlay" data-close-modal>
      <div class="modal-panel" onclick="event.stopPropagation()">
        <div class="modal-header">
          <h2>${edit.deviceId ? "编辑设备" : "新增 RK3588 设备"}</h2>
          <button class="action-btn-sm" data-close-modal>✕</button>
        </div>
        <div class="modal-body">
          <div class="config-form">
            <label class="form-field"><span>设备 ID *</span><input data-device-field="deviceId" value="${escapeHtml(edit.deviceId || "")}" placeholder="rk3588-001"></label>
            <label class="form-field"><span>主机名</span><input data-device-field="hostname" value="${escapeHtml(edit.hostname || "")}" placeholder="rk3588-nano-1"></label>
            <label class="form-field"><span>IP 地址 *</span><input data-device-field="ip" value="${escapeHtml(edit.ip || "")}" placeholder="192.168.1.100"></label>
            <label class="form-field"><span>SSH 端口</span><input data-device-field="port" value="${escapeHtml(edit.port || "22")}" type="number"></label>
            <label class="form-field"><span>用户名</span><input data-device-field="username" value="${escapeHtml(edit.username || "root")}"></label>
            <label class="form-field"><span>认证方式</span><select data-device-field="authType"><option value="password" ${edit.authType === "key" ? "" : "selected"}>密码</option><option value="key" ${edit.authType === "key" ? "selected" : ""}>密钥</option></select></label>
            <label class="form-field"><span>密码 / 密钥路径</span><input data-device-field="password" value="${escapeHtml(edit.password || edit.privateKeyPath || "")}" placeholder="密码 或 私钥路径"></label>
            <label class="form-field"><span>安装目录</span><input data-device-field="installDir" value="${escapeHtml(edit.installDir || "/opt/edge-app")}"></label>
            <label class="form-field form-field-wide"><span>日志路径 (每行一个)</span><textarea data-device-field="logPaths">${escapeHtml((edit.logPaths || []).join("\n"))}</textarea></label>
          </div>
          ${scanHtml}
          ${state.deviceMessage ? `<div class="inline-message">${escapeHtml(state.deviceMessage)}</div>` : ""}
          ${state.lastActionOutput ? `<div class="log-box">${escapeHtml(state.lastActionOutput)}</div>` : ""}
        </div>
        <div class="modal-footer">
          <div class="device-list section-gap-sm">
            <div class="section-head"><h3>已注册设备</h3></div>
            ${state.devices.length
              ? state.devices.map((d) => `<div class="device-item"><div><strong>${escapeHtml(d.deviceId)}</strong><span class="subtle">${escapeHtml(d.ip)} · ${escapeHtml(d.hostname)}</span></div><div><span class="status ${statusClass(d.status)}">${escapeHtml(d.status)}</span><button class="action-btn-sm" data-device-edit="${escapeHtml(d.deviceId)}">编辑</button><button class="action-btn-sm danger" data-device-delete="${escapeHtml(d.deviceId)}">删除</button></div></div>`).join("")
              : `<div class="empty-state">暂无设备，请添加 RK3588 设备</div>`}
          </div>
          <div class="form-actions">
            <button class="action-btn primary" data-device-save>保存设备</button>
            <button class="action-btn" data-device-test>测试连接</button>
            <button class="action-btn" data-device-scan-trigger>扫描局域网</button>
            <button class="action-btn" data-close-modal>关闭</button>
          </div>
        </div>
      </div>
    </div>`;
  }

  function renderError(error) {
    app.innerHTML = `<div class="shell"><section class="panel"><h2>初始化失败</h2><p>运维系统接口没有正常返回数据。</p><div class="log-box">${escapeHtml(String(error))}</div></section></div>`;
  }

  async function handleRouteChange() {
    await switchView(getViewFromHash(), { keepMessage: true });
  }

  async function init() {
    await loadDevices();
    await handleRouteChange();
  }

  window.addEventListener("hashchange", () => { handleRouteChange().catch(renderError); });
  init().catch(renderError);
  state.pollTimer = window.setInterval(async () => {
    await loadDevices();
    await refreshCurrent({ keepMessage: true }).catch(() => {});
  }, 2000);
})();
