/* 角色行为预测工具 · 实验8集成版前端
 *
 * 关键集成点：
 * - 每次生成是一个带 task_id 的任务：创建后立即返回，页面轮询状态；
 * - 等待只显示“处理中/排队中”和已等待时间，不编造百分比；
 * - 刷新页面按 client_id 找回任务，未完成的继续轮询；服务重启中断的任务会显示失败并提示重做；
 * - AI 结果标注“需人工核验”，可编辑保存、重新生成、转人工、采用规则/缓存结果或放弃；
 * - 所有写操作只提交任务号+会话号+内容，校验以服务端结果为准。
 */

const state = {
  meta: null,
  characters: [],
  worlds: [],
  worldEntries: [],
  worldSelectedId: "",
  clientId: "",
  tasks: new Map(),
  order: [],
  drafts: new Map(),
  previews: new Map(),
  notices: new Map(),
  taskErrors: new Map(),
  saved: [],
  pollingTimer: null,
  creating: false,
};

const STATUS_LABELS = {
  queued: "排队中",
  processing: "处理中",
  succeeded: "已完成",
  failed: "失败",
  cancelled: "已取消",
  saved: "已保存",
  manual: "已转人工",
  abandoned: "已放弃",
};

const ORIGIN_LABELS = {
  ai_as_is: "AI 原样保存",
  ai_edited: "AI 编辑后保存",
  manual: "人工处理",
  rule: "规则建议（非 AI）",
  cache: "缓存结果（可能过期）",
};

/* ------------------------------------------------------------------ 基础工具 */

function $(selector, root = document) {
  return root.querySelector(selector);
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;",
  }[char]));
}

function truncate(text, limit) {
  const value = String(text ?? "");
  return value.length > limit ? `${value.slice(0, limit)}…` : value;
}

function shortId(taskId) {
  return String(taskId || "").slice(0, 8);
}

function formatTime(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString("zh-CN", { hour12: false });
}

function formatDuration(ms) {
  const seconds = Math.max(0, Math.round(Number(ms || 0) / 1000));
  if (seconds < 60) return `${seconds} 秒`;
  const minutes = Math.floor(seconds / 60);
  return `${minutes} 分 ${seconds % 60} 秒`;
}

function getClientId() {
  const pattern = /^[A-Za-z0-9_-]{8,64}$/;
  let value = "";
  try {
    value = localStorage.getItem("rbp_client_id") || "";
  } catch (error) {
    value = "";
  }
  // 支持用 ?client_id=... 固定会话，便于同一台机器上开多个独立会话做演示或测试。
  try {
    const fromUrl = new URLSearchParams(window.location.search).get("client_id") || "";
    if (pattern.test(fromUrl)) {
      value = fromUrl;
      localStorage.setItem("rbp_client_id", value);
    }
  } catch (error) {
    /* 忽略 URL 解析失败 */
  }
  if (!pattern.test(value)) {
    value = typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID()
      : `c${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;
    try {
      localStorage.setItem("rbp_client_id", value);
    } catch (error) {
      /* 隐私模式禁用 localStorage 时仅本次会话有效 */
    }
  }
  return value;
}

async function api(url, options = {}) {
  const response = await fetch(url, {
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let payload = null;
  try {
    payload = await response.json();
  } catch (error) {
    payload = null;
  }
  if (!response.ok) {
    const error = new Error(
      (payload && payload.error && payload.error.message)
      || (payload && payload.message)
      || (typeof payload?.error === "string" ? payload.error : "")
      || `请求失败（HTTP ${response.status}）`
    );
    error.code = (payload && payload.error && payload.error.code) || (payload && payload.code) || "http_error";
    error.status = response.status;
    error.actions = (payload && payload.error && payload.error.actions) || (payload && payload.actions) || [];
    throw error;
  }
  return payload || {};
}

function friendlyError(error) {
  const messages = {
    invalid_client: "会话标识失效，请刷新页面后重试。",
    too_many_active_tasks: "当前会话已有任务在处理中，请等待完成或取消其中一个后再发起。",
    server_busy: "服务器当前处理中的任务较多，请稍后重试。",
    character_not_found: "所选角色档案不存在，请刷新角色列表后重新选择。",
    simulation_disabled: "演示模拟已关闭，请使用正常调用。",
    simulation_unknown: "不支持该模拟类型。",
    task_not_cancellable: "任务已结束，无法取消。",
    task_not_editable: "任务状态已变化，请刷新后重试。",
    task_not_found: "任务不存在或不属于当前会话。",
    invalid_source: "保存失败：引用了本轮没有检索到的来源，请只勾选页面列出的来源。",
    invalid_items: "保存失败：请检查每条结果的行为、理由与置信度。",
    payload_too_large: "输入内容过大，请精简后重试。",
    task_still_active: "任务仍在处理中，请先取消后再删除。",
    rule_failed: "规则建议生成失败，请改用手工填写。",
  };
  return messages[error.code] || error.message || "操作失败，请稍后重试。";
}

function showMessage(text, kind = "info") {
  const element = $("#input-message");
  element.className = `message ${kind}`;
  element.textContent = text || "";
}

function setTaskError(taskId, message) {
  if (!message) {
    state.taskErrors.delete(taskId);
  } else {
    state.taskErrors.set(taskId, message);
  }
  renderTasks();
}

/* ------------------------------------------------------------------ 初始化 */

async function init() {
  state.clientId = getClientId();
  bindEvents();
  try {
    const payload = await api("/api/meta");
    state.meta = payload.meta || null;
  } catch (error) {
    state.meta = null;
  }
  applyMeta();
  const loaded = await Promise.allSettled([loadCharacters(), loadWorlds(), loadTasks(), loadSavedResults()]);
  if (loaded.some((item) => item.status === "rejected")) {
    showMessage("部分数据加载失败，请刷新页面或检查本地服务。", "error");
  }
  ensurePolling();
  tickElapsed();
  window.setInterval(tickElapsed, 1000);
}

function applyMeta() {
  const controls = $("#demo-controls");
  if (state.meta && state.meta.simulation_enabled) {
    controls.hidden = false;
  } else {
    controls.hidden = true;
    $("#demo-toggle").checked = false;
  }
}

function bindEvents() {
  $("#character-form").addEventListener("submit", saveCharacter);
  $("#ai-task-form").addEventListener("submit", (event) => {
    event.preventDefault();
    createTask({});
  });
  $("#demo-toggle").addEventListener("change", (event) => {
    $("#simulate-select").disabled = !event.target.checked;
    if (!event.target.checked) $("#simulate-select").value = "";
  });
  $("#rag-button").addEventListener("click", runRagFromForm);
  $("#refresh-button").addEventListener("click", loadCharacters);
  $("#cleanup-button").addEventListener("click", cleanupData);

  $("#world-save").addEventListener("click", saveWorld);
  $("#world-select").addEventListener("change", (event) => loadWorldEntries(event.target.value));
  $("#world-delete").addEventListener("click", deleteWorld);
  $("#world-refresh").addEventListener("click", async () => {
    await loadWorlds();
    await loadWorldEntries($("#world-select").value);
  });
  $("#world-entry-form").addEventListener("submit", saveWorldEntry);
  $("#world-entry-reset").addEventListener("click", resetWorldEntryForm);
  $("#world-entry-list").addEventListener("click", handleWorldEntryClick);

  const taskList = $("#task-list");
  taskList.addEventListener("click", handleTaskClick);
  taskList.addEventListener("input", handleDraftInput);
  taskList.addEventListener("change", handleDraftChange);

  $("#saved-result-list").addEventListener("click", handleSavedClick);
}

/* ------------------------------------------------------------------ 角色 */

async function loadCharacters() {
  const payload = await api("/api/characters");
  state.characters = payload.items || [];
  renderCharacters();
}

function renderCharacters() {
  const select = $("#character-select");
  const current = select.value;
  select.innerHTML = state.characters.length
    ? '<option value="">请选择角色</option>' +
      state.characters.map((item) => `<option value="${item.id}">${escapeHtml(item.name)}</option>`).join("")
    : '<option value="">请先保存角色</option>';
  if (state.characters.some((item) => String(item.id) === current)) {
    select.value = current;
  }
  renderCharacterWorldOptions();

  const list = $("#character-list");
  list.innerHTML = state.characters.length
    ? state.characters.map((item) => `
      <article class="character-card">
        <h3>${escapeHtml(item.name)}</h3>
        <p><strong>身份：</strong>${escapeHtml(item.identity)}</p>
        <p><strong>主要目标：</strong>${escapeHtml(item.goals || "（未填）")}</p>
        <p><strong>性格：</strong>${escapeHtml(item.personality)}</p>
        <p><strong>能力/弱点：</strong>${escapeHtml(item.capabilities_text || "（未填）")}</p>
        <p><strong>关系：</strong>${escapeHtml(item.relationships || "（未填）")}</p>
        <p><strong>价值观与底线：</strong>${escapeHtml(item.boundaries_text || "（未填）")}</p>
        <p><strong>背景与秘密：</strong>${escapeHtml(item.background_text || "（未填）")}</p>
        <p><strong>所属世界：</strong>${escapeHtml(worldNameById(item.world_id))}</p>
      </article>`).join("")
    : '<p class="empty-list">还没有保存角色档案。</p>';
}

function worldNameById(worldId) {
  const found = state.worlds.find((world) => String(world.id) === String(worldId));
  return found ? found.name : (worldId ? "（已删除的世界）" : "不挂世界");
}

function renderCharacterWorldOptions() {
  const select = document.querySelector('select[name="world_id"]');
  if (!select) return;
  const current = select.value || "";
  select.innerHTML = '<option value="">不挂世界</option>' +
    state.worlds.map((world) => `<option value="${world.id}">${escapeHtml(world.name)}</option>`).join("");
  if (state.worlds.some((world) => String(world.id) === current)) {
    select.value = current;
  }
}

async function saveCharacter(event) {
  event.preventDefault();
  const message = $("#character-message");
  try {
    const payload = await api("/api/characters", {
      method: "POST",
      body: JSON.stringify(Object.fromEntries(new FormData(event.target).entries())),
    });
    message.className = "message success";
    message.textContent = `已保存“${payload.item.name}”，可以发起任务。`;
    event.target.reset();
    await loadCharacters();
    $("#character-select").value = String(payload.item.id);
  } catch (error) {
    message.className = "message error";
    message.textContent = friendlyError(error);
  }
}

function selectedCharacter() {
  const value = $("#character-select").value;
  return state.characters.find((item) => String(item.id) === value) || null;
}

function characterRequestBody(character) {
  return {
    name: character.name,
    identity: character.identity,
    goals: character.goals,
    personality: character.personality,
    capabilities: character.capabilities_text ?? character.capabilities ?? "",
    relationships: character.relationships,
    boundaries: character.boundaries_text ?? character.boundaries ?? "",
    background: character.background_text ?? character.background ?? "",
    values: character.values_text ?? character.values ?? "",
    forbiddenActions: character.forbidden_actions ?? character.forbiddenActions ?? character.forbidden ?? "",
    world_id: character.world_id ?? "",
  };
}

/* ------------------------------------------------------------------ 创建任务 */

async function createTask({ forceNew = false, taskInput = null } = {}) {
  if (state.creating) return;
  const button = $("#create-task-button");
  state.creating = true;
  button.disabled = true;

  try {
    let body;
    if (taskInput) {
      body = {
        client_id: state.clientId,
        scene: taskInput.scene,
        choices: taskInput.choices,
        secondary_goals: taskInput.secondary_goals || "",
        force_new: forceNew,
      };
      if (taskInput.character_id) {
        body.character_id = taskInput.character_id;
      } else {
        body.character = taskInput.character;
      }
    } else {
      const selected = selectedCharacter();
      if (!selected) {
        showMessage("请先选择角色；如果还没有角色，请先在左侧保存角色档案。", "error");
        $("#character-select").focus();
        return;
      }
      const scene = $("#scene").value.trim();
      if (!scene) {
        showMessage("请输入当前场景或角色面临的问题。", "error");
        $("#scene").focus();
        return;
      }
      body = {
        client_id: state.clientId,
        character_id: selected.id,
        scene,
        secondary_goals: $("#secondary-goals").value.trim(),
        choices: $("#choices").value.trim(),
        force_new: forceNew,
      };
      if ($("#demo-toggle").checked) {
        const simulate = $("#simulate-select").value;
        if (simulate) body.simulate = simulate;
      }
    }

    showMessage("正在创建任务……", "info");
    const payload = await api("/api/ai/tasks", { method: "POST", body: JSON.stringify(body) });
    upsertTask(payload.task);
    ensurePolling();

    if (payload.deduplicated) {
      showMessage(`检测到重复提交，已合并到任务 #${shortId(payload.task.task_id)}，不会重复调用模型。`, "info");
    } else {
      showMessage(`任务 #${shortId(payload.task.task_id)} 已创建，正在处理。`, "success");
      $("#demo-toggle").checked = false;
      $("#simulate-select").disabled = true;
      $("#simulate-select").value = "";
    }
    scrollToTask(payload.task.task_id);
  } catch (error) {
    showMessage(friendlyError(error), "error");
  } finally {
    state.creating = false;
    button.disabled = false;
  }
}

function retryTask(task) {
  const input = task.input || {};
  if (input.character_id && !state.characters.some((item) => String(item.id) === String(input.character_id))) {
    showMessage("原任务使用的角色档案已被删除，请重新选择角色后再发起。", "error");
    return;
  }
  $("#scene").value = input.scene || "";
  $("#secondary-goals").value = input.secondary_goals || "";
  $("#choices").value = input.choices || "";
  if (input.character_id) $("#character-select").value = String(input.character_id);
  createTask({ forceNew: true, taskInput: input });
}

/* ------------------------------------------------------------------ 任务列表与轮询 */

async function loadTasks() {
  const payload = await api(`/api/ai/tasks?client_id=${encodeURIComponent(state.clientId)}&limit=20`);
  const items = payload.items || [];
  state.tasks.clear();
  state.order = [];
  for (const task of items) {
    state.tasks.set(task.task_id, task);
    state.order.push(task.task_id);
  }
  renderTasks();
  const active = items.filter((task) => ["queued", "processing"].includes(task.status));
  if (active.length) {
    showMessage(`已恢复 ${active.length} 个未完成任务，继续查询结果。`, "info");
  }
}

function upsertTask(task, render = true) {
  if (!task || !task.task_id) return;
  if (!state.tasks.has(task.task_id)) {
    state.order.unshift(task.task_id);
  }
  state.tasks.set(task.task_id, task);
  if (render) renderTasks();
}

function ensurePolling() {
  if (state.pollingTimer) return;
  const interval = (state.meta && state.meta.poll_interval_ms) || 700;
  state.pollingTimer = window.setInterval(pollActiveTasks, interval);
}

async function pollActiveTasks() {
  const active = [...state.tasks.values()].filter((task) => ["queued", "processing"].includes(task.status));
  if (!active.length) {
    window.clearInterval(state.pollingTimer);
    state.pollingTimer = null;
    return;
  }

  await Promise.all(active.map(async (task) => {
    try {
      const payload = await api(
        `/api/ai/tasks/${encodeURIComponent(task.task_id)}?client_id=${encodeURIComponent(state.clientId)}`
      );
      upsertTask(payload.task, false);
    } catch (error) {
      if (error.status === 404) {
        state.tasks.delete(task.task_id);
        state.order = state.order.filter((id) => id !== task.task_id);
        setTaskError(task.task_id, "");
      }
    }
  }));
  renderTasks();
}

function tickElapsed() {
  document.querySelectorAll("[data-elapsed-for]").forEach((element) => {
    const task = state.tasks.get(element.dataset.elapsedFor);
    if (!task || !task.created_at) return;
    const started = new Date(task.created_at).getTime();
    if (Number.isNaN(started)) return;
    element.textContent = formatDuration(Date.now() - started);
  });
}

function scrollToTask(taskId) {
  const element = document.getElementById(`task-${taskId}`);
  if (element) element.scrollIntoView({ behavior: "smooth", block: "start" });
}

/* ------------------------------------------------------------------ 渲染任务 */

function renderTasks() {
  const focus = captureFocus();
  const container = $("#task-list");
  const ids = state.order.filter((id) => state.tasks.has(id));
  if (!ids.length) {
    container.innerHTML = '<p class="empty-list">还没有任务。填写上方场景后点击“生成 AI 行为建议”。</p>';
    return;
  }
  container.innerHTML = ids.map((id) => renderTaskCard(state.tasks.get(id))).join("");
  restoreFocus(focus);
}

function renderTaskCard(task) {
  const draft = state.drafts.get(task.task_id);
  const preview = state.previews.get(task.task_id);
  return `<article class="task-card status-${task.status}" id="task-${task.task_id}">
    <header class="task-head">
      <div class="task-head-main">
        <span class="badge ${badgeClass(task.status)}">${escapeHtml(STATUS_LABELS[task.status] || task.status)}</span>
        <code class="task-id" title="任务编号 ${escapeHtml(task.task_id)}">#${shortId(task.task_id)}</code>
        ${task.outcome_label ? `<span class="outcome-label">${escapeHtml(task.outcome_label)}</span>` : ""}
        <span class="task-time">${escapeHtml(formatTime(task.created_at))}</span>
      </div>
      <div class="task-meta">
        ${task.provider ? `<span>${escapeHtml(providerLabel(task.provider))}</span>` : ""}
        ${task.config_version ? `<span>配置 v${escapeHtml(task.config_version)}</span>` : ""}
        <span>${escapeHtml(formatDuration(task.elapsed_ms))}</span>
      </div>
    </header>
    <div class="task-input">
      <p><strong>${escapeHtml(task.input.character_name || "未命名角色")}</strong>
        ${task.input.world_name ? `<span class="badge badge-muted">世界：${escapeHtml(task.input.world_name)}</span>` : ""}
        <span class="muted">· ${escapeHtml(truncate(task.input.scene, 120))}</span></p>
      ${task.input.secondary_goals ? `<p class="muted small">次要目标：${escapeHtml(truncate(task.input.secondary_goals, 100))}</p>` : ""}
      ${task.input.choices ? `<p class="muted small">候选：${escapeHtml(truncate(task.input.choices, 100))}</p>` : ""}
    </div>
    ${renderTaskBody(task, draft, preview)}
    ${renderTaskError(task)}
    ${task.events && task.events.length ? renderEvents(task.events) : ""}
  </article>`;
}

function renderTaskBody(task, draft, preview) {
  if (draft) return renderDraft(task, draft);
  if (["queued", "processing"].includes(task.status)) return renderWaiting(task);
  if (task.status === "failed") return renderFailure(task, preview);
  if (task.status === "cancelled") return renderCancelled(task, preview);
  if (task.status === "abandoned") return renderAbandoned(task);
  if (task.status === "saved" || task.status === "manual") return renderFinished(task, preview);
  return renderSuccess(task, preview);
}

function badgeClass(status) {
  return {
    queued: "badge-queued",
    processing: "badge-processing",
    succeeded: "badge-success",
    failed: "badge-error",
    cancelled: "badge-muted",
    saved: "badge-saved",
    manual: "badge-manual",
    abandoned: "badge-muted",
  }[status] || "badge-muted";
}

function providerLabel(provider) {
  return {
    stub: "本地 stub（非云端模型）",
    mock: "本地 mock（非云端模型）",
    cloud: "云端模型",
  }[provider] || provider;
}

function renderWaiting(task) {
  const cancelling = task.cancel_requested;
  const notice = state.notices.get(task.task_id);
  const statusText = cancelling ? "正在取消…" : (task.status === "queued" ? "排队中" : "处理中");
  return `<div class="waiting">
    <span class="spinner" aria-hidden="true"></span>
    <div class="waiting-body">
      <strong>${statusText}</strong>
      <p class="hint">${cancelling
        ? "已停止界面等待。已发出的模型请求无法中断，迟到结果会被丢弃并记录。"
        : `已等待 <span data-elapsed-for="${task.task_id}">${escapeHtml(formatDuration(task.elapsed_ms))}</span>。${escapeHtml(task.waiting?.hint || "")}`}</p>
      ${task.waiting?.slow && !cancelling
        ? `<p class="warn">等待时间已超过 ${escapeHtml(String(task.waiting.slow_warning_seconds || 15))} 秒，可继续等待或取消任务。</p>`
        : ""}
      ${notice ? `<p class="hint">${escapeHtml(notice)}</p>` : ""}
    </div>
  </div>
  ${task.can_cancel ? `<div class="task-actions">${actionButton(task, "cancel", "取消任务", "danger")}</div>` : ""}`;
}

function renderSuccess(task, preview) {
  const items = task.items || [];
  if (!items.length) {
    const outcomeLabel = task.outcome === "ok" ? "未生成建议" : (task.outcome_label || "未生成建议");
    return `<div class="outcome-panel">
      <p class="notice">${escapeHtml(task.notice || "本次没有生成可用建议。")}</p>
      <p class="hint">${escapeHtml(outcomeLabel)}。可以补充场景或角色信息后重试，也可以改用规则建议或人工处理。</p>
      ${renderActions(task)}
    </div>${renderPreview(task, preview)}`;
  }
  const conflictCount = items.filter((item) => item.consistency === "conflict").length;
  return `<p class="ai-warning">AI 生成内容，仅为可能性推测，可能不准确。请核对来源并结合角色设定人工确认后再使用。</p>
    ${conflictCount ? `<p class="warn">注意：${conflictCount} 条建议与世界设定冲突，请核对后再使用。</p>` : ""}
    ${task.consistency_checked === false ? `<p class="hint">未执行世界观一致性检查：${escapeHtml(task.consistency_notice || "无世界观设定")}</p>` : ""}
    <div class="behavior-list">${items.map(renderItem).join("")}</div>
    ${renderSources(task)}
    ${renderActions(task)}
    ${renderPreview(task, preview)}`;
}

function renderFailure(task, preview) {
  const error = task.error || {};
  return `<div class="error-panel">
    <div class="error-head"><span class="badge badge-error">任务失败</span><code>${escapeHtml(error.code || "unknown")}</code></div>
    <p>${escapeHtml(error.message || task.notice || "任务未完成。")}</p>
    <p class="hint">当前状态：未生成可用结果，也没有写入任何保存结果。重试会创建新的任务，不会重复写入。</p>
    ${renderActions(task)}
  </div>
  ${renderSources(task)}
  ${renderPreview(task, preview)}`;
}

function renderCancelled(task, preview) {
  return `<div class="cancelled-panel">
    <p class="notice">${task.late_result_ignored
      ? "任务已取消。你在模型返回前取消，迟到的模型结果已被丢弃并记录，不会显示或保存。"
      : (state.notices.get(task.task_id) || "任务已取消，未生成结果。")}</p>
    ${renderActions(task)}
  </div>${renderPreview(task, preview)}`;
}

function renderAbandoned(task) {
  return `<div class="cancelled-panel">
    <p class="notice">你已放弃本次结果，内容没有保存。</p>
    ${renderActions(task)}
  </div>`;
}

function renderFinished(task, preview) {
  const saved = task.saved_result;
  if (!saved) {
    return `<p class="notice">结果已保存，但归档记录不存在。可以重新生成或删除该任务。</p>
      ${renderActions(task)}${renderPreview(task, preview)}`;
  }
  return `<div class="saved-banner">
      <span class="badge badge-saved">已保存</span>
      <span class="origin">${escapeHtml(ORIGIN_LABELS[saved.origin] || saved.origin)}</span>
      <span class="hint">${escapeHtml(formatTime(saved.created_at))}</span>
    </div>
    ${renderConsistencySummary(saved)}
    <div class="behavior-list">${(saved.items || []).map(renderItem).join("")}</div>
    ${saved.note ? `<p class="hint">保存说明：${escapeHtml(saved.note)}</p>` : ""}
    ${renderActions(task)}
    ${renderPreview(task, preview)}`;
}

function renderConsistencySummary(record) {
  const items = record.items || [];
  const conflictCount = items.filter((item) => item.consistency === "conflict").length;
  const parts = [];
  if (conflictCount) {
    parts.push(`<p class="warn">注意：${conflictCount} 条建议与世界设定冲突，请核对。</p>`);
  }
  if (record.consistency_checked === false && record.consistency_notice) {
    parts.push(`<p class="hint">未执行世界观一致性检查：${escapeHtml(record.consistency_notice)}</p>`);
  }
  return parts.join("");
}

function renderItem(item) {
  const confidence = ["高", "中", "低"].includes(item.confidence) ? item.confidence : "中";
  const sources = item.sources || [];
  const consistency = item.consistency || "";
  const conflicts = item.conflicts || [];
  const consistencyBadge = consistency === "conflict"
    ? '<span class="conf conf-low">⚠ 与世界设定冲突</span>'
    : consistency === "ok"
      ? '<span class="conf conf-high">符合世界设定</span>'
      : consistency === "uncertain"
        ? '<span class="conf conf-mid">世界设定待核</span>'
        : "";
  return `<div class="behavior">
    <div class="behavior-head">
      <strong>${escapeHtml(item.behavior)}</strong>
      <span class="conf conf-${confidence === "高" ? "high" : confidence === "低" ? "low" : "mid"}">置信度：${confidence}</span>
    </div>
    ${consistencyBadge ? `<div class="consistency-row">${consistencyBadge}</div>` : ""}
    <p>${escapeHtml(item.reason)}</p>
    ${conflicts.length ? `<ul class="conflict-list">${conflicts.map((conflict) => `<li>⚠ [${escapeHtml(conflict.entry_id)}] ${escapeHtml(conflict.why)}${conflict.severity ? `（${escapeHtml(conflict.severity)}）` : ""}</li>`).join("")}</ul>` : ""}
    ${sources.length ? `<span class="source-refs">依据：${sources.map((source) => escapeHtml(source)).join("、")}</span>` : ""}
  </div>`;
}

function renderSources(task) {
  const sources = task.sources || [];
  if (!sources.length) return "";
  return `<details class="sources">
    <summary>检索来源（${sources.length}）</summary>
    <ul>${sources.map((source) => `
      <li>
        <span class="source-id">[${escapeHtml(source.source_id)}]</span>
        ${source.source_type === "world" ? '<span class="badge badge-muted">世界观</span>' : ""}
        ${escapeHtml(source.source_file || "")} / ${escapeHtml(source.title || "")}
        <p>${escapeHtml(truncate(source.text, 220))}</p>
      </li>`).join("")}
    </ul>
  </details>`;
}

function renderEvents(events) {
  const labels = {
    queued: "创建任务",
    processing: "开始处理",
    cancel_requested: "请求取消",
    cancelled: "已取消",
    succeeded: "执行完成",
    failed: "执行失败",
    saved: "保存结果",
    manual: "转人工",
    abandoned: "放弃结果",
  };
  return `<details class="events">
    <summary>状态记录（${events.length}）</summary>
    <ol>${events.map((event) => `<li><code>${escapeHtml(event.state)}</code> ${escapeHtml(labels[event.state] || "")} · ${escapeHtml(formatTime(event.at))}${event.detail ? `<br><span class="hint">${escapeHtml(event.detail)}</span>` : ""}</li>`).join("")}</ol>
  </details>`;
}

function renderTaskError(task) {
  const message = state.taskErrors.get(task.task_id);
  return message ? `<p class="message error small">${escapeHtml(message)}</p>` : "";
}

/* ------------------------------------------------------------------ 任务操作 */

function actionButton(task, action, label, extraClass = "", extraAttrs = "") {
  const base = extraClass.includes("primary") ? "primary" : "secondary";
  return `<button type="button" class="${base} small ${extraClass}"
    data-action="${action}" data-task="${task.task_id}" ${extraAttrs}>${label}</button>`;
}

function renderActions(task) {
  const buttons = [];
  if (task.status === "succeeded" && (task.items || []).length) {
    buttons.push(actionButton(task, "edit-open", "编辑并保存", "primary"));
    buttons.push(actionButton(task, "save-as-is", "直接保存"));
    buttons.push(actionButton(task, "retry", "重新生成"));
    buttons.push(actionButton(task, "manual-open", "转为人工处理"));
    buttons.push(actionButton(task, "abandon", "放弃结果", "danger"));
  } else if (task.status === "succeeded") {
    buttons.push(actionButton(task, "retry", "补充信息后重试"));
    buttons.push(actionButton(task, "preview-rule", "规则建议（非 AI）"));
    buttons.push(actionButton(task, "manual-open", "人工处理"));
    buttons.push(actionButton(task, "abandon", "放弃结果", "danger"));
  } else if (task.status === "failed") {
    buttons.push(actionButton(task, "retry", "重试"));
    buttons.push(actionButton(task, "preview-rule", "规则建议（非 AI）"));
    if (task.fallbacks && task.fallbacks.cached) {
      buttons.push(actionButton(task, "preview-cache", "查看上次成功结果（缓存）"));
    }
    buttons.push(actionButton(task, "manual-open", "人工处理"));
    buttons.push(actionButton(task, "abandon", "放弃结果", "danger"));
  } else if (task.status === "cancelled") {
    buttons.push(actionButton(task, "retry", "重新发起"));
    buttons.push(actionButton(task, "preview-rule", "规则建议（非 AI）"));
    buttons.push(actionButton(task, "manual-open", "人工处理"));
    buttons.push(actionButton(task, "abandon", "放弃结果", "danger"));
  } else if (task.status === "saved" || task.status === "manual") {
    buttons.push(actionButton(task, "retry", "重新生成"));
    buttons.push(actionButton(task, "delete", "删除任务", "danger"));
  } else if (task.status === "abandoned") {
    buttons.push(actionButton(task, "retry", "重新发起"));
    buttons.push(actionButton(task, "delete", "删除记录", "danger"));
  }
  return buttons.length ? `<div class="task-actions">${buttons.join("")}</div>` : "";
}

function renderPreview(task, preview) {
  if (!preview) return "";
  const isRule = preview.type === "rule";
  const source = preview.source || null;
  const metaText = isRule
    ? "规则模板生成，非 AI，质量低于 AI 建议，仅供兜底参考。"
    : `来自任务 #${shortId(source?.task_id)} · 生成于 ${escapeHtml(formatTime(source?.created_at))} · 可能已过期。`;
  return `<div class="preview-panel">
    <div class="preview-head">
      <strong>${isRule ? "规则建议（非 AI 基线）" : "上次成功结果（缓存）"}</strong>
      <span class="hint">${metaText}</span>
    </div>
    ${(preview.items || []).length
      ? `<div class="behavior-list">${preview.items.map(renderItem).join("")}</div>`
      : '<p class="notice">没有可展示的内容。</p>'}
    <div class="button-row">
      <button type="button" class="secondary small"
        data-action="${isRule ? "adopt-rule" : "adopt-cache"}"
        data-task="${task.task_id}" ${source ? `data-source-task="${source.task_id}"` : ""}>采用并保存</button>
      <button type="button" class="secondary small" data-action="preview-close" data-task="${task.task_id}">关闭预览</button>
    </div>
    <p class="hint">采用后会记录为“${isRule ? "规则建议" : "缓存结果"}”，与 AI 结果分开标注。</p>
  </div>`;
}

/* ------------------------------------------------------------------ 编辑 / 人工表单 */

function emptyItem() {
  return { behavior: "", reason: "", confidence: "中", sources: [], consistency: "", conflicts: [] };
}

function openDraft(task, mode) {
  const items = mode === "edit"
    ? (task.items || []).map((item) => ({
        behavior: item.behavior || "",
        reason: item.reason || "",
        confidence: item.confidence || "中",
        sources: [...(item.sources || [])],
        consistency: item.consistency || "",
        conflicts: Array.isArray(item.conflicts) ? item.conflicts.map((conflict) => ({ ...conflict })) : [],
      }))
    : [emptyItem()];
  if (!items.length) items.push(emptyItem());
  state.drafts.set(task.task_id, { mode, items, note: "" });
  state.previews.delete(task.task_id);
  setTaskError(task.task_id, "");
  renderTasks();
  scrollToTask(task.task_id);
}

function renderDraft(task, draft) {
  const isEdit = draft.mode === "edit";
  return `<div class="draft-panel">
    <p class="draft-title">${isEdit ? "编辑 AI 建议后保存" : "人工处理：写下你自己的判断"}</p>
    <p class="hint">${isEdit
      ? "可以修改行为、理由、置信度，并只从本轮检索来源中勾选依据。保存时后端会重新校验字段和来源编号。"
      : "人工处理不会自动带入 AI 结果；保存后记录为“人工处理”，与 AI 输出分开。"}</p>
    ${draft.items.map((item, index) => renderDraftRow(task, draft, item, index)).join("")}
    <div class="button-row">
      <button type="button" class="secondary small" data-action="draft-add" data-task="${task.task_id}">增加一条</button>
      <button type="button" class="primary small" data-action="save-draft" data-task="${task.task_id}">保存结果</button>
      <button type="button" class="secondary small" data-action="draft-close" data-task="${task.task_id}">取消</button>
    </div>
    <label>保存说明（可选）
      <textarea data-note data-task="${task.task_id}" data-focus-key="note-${task.task_id}"
        placeholder="例如：采用第 1 条；把“可能”改为“倾向”以保留不确定性。">${escapeHtml(draft.note)}</textarea>
    </label>
  </div>`;
}

function renderDraftRow(task, draft, item, index) {
  const selected = new Set(item.sources || []);
  const sources = task.sources || [];
  return `<div class="draft-row">
    <div class="draft-row-head">
      <strong>第 ${index + 1} 条</strong>
      <button type="button" class="secondary small danger" data-action="draft-remove"
        data-task="${task.task_id}" data-index="${index}">删除</button>
    </div>
    <label>行为
      <input data-field="behavior" data-index="${index}" data-task="${task.task_id}"
        data-focus-key="behavior-${task.task_id}-${index}"
        value="${escapeHtml(item.behavior)}" maxlength="120" placeholder="角色可能采取的行动">
    </label>
    <label>理由
      <textarea data-field="reason" data-index="${index}" data-task="${task.task_id}"
        data-focus-key="reason-${task.task_id}-${index}"
        placeholder="结合目标、性格、关系与场景说明理由">${escapeHtml(item.reason)}</textarea>
    </label>
    <label>置信度
      <select data-field="confidence" data-index="${index}" data-task="${task.task_id}"
        data-focus-key="confidence-${task.task_id}-${index}">
        ${["高", "中", "低"].map((value) => `<option value="${value}" ${item.confidence === value ? "selected" : ""}>${value}</option>`).join("")}
      </select>
    </label>
    ${sources.length ? `<div class="source-picks">
      <span>依据来源：</span>
      ${sources.map((source) => `<label class="inline">
        <input type="checkbox" data-source="${escapeHtml(source.source_id)}" data-index="${index}"
          data-task="${task.task_id}" ${selected.has(source.source_id) ? "checked" : ""}>
        [${escapeHtml(source.source_id)}] ${escapeHtml(source.source_file)}
      </label>`).join("")}
    </div>` : '<p class="hint">本轮没有检索来源，不能勾选来源。</p>'}
  </div>`;
}

function handleDraftInput(event) {
  const element = event.target;
  const taskId = element.dataset.task;
  if (!taskId) return;
  const draft = state.drafts.get(taskId);
  if (!draft) return;
  if (element.dataset.field) {
    const index = Number(element.dataset.index);
    if (draft.items[index]) draft.items[index][element.dataset.field] = element.value;
  } else if (element.hasAttribute("data-note")) {
    draft.note = element.value;
  }
}

function handleDraftChange(event) {
  const element = event.target;
  const taskId = element.dataset.task;
  if (!taskId) return;
  const draft = state.drafts.get(taskId);
  if (!draft) return;
  if (element.dataset.field === "confidence") {
    const index = Number(element.dataset.index);
    if (draft.items[index]) draft.items[index].confidence = element.value;
    return;
  }
  if (element.dataset.source !== undefined) {
    const index = Number(element.dataset.index);
    if (!draft.items[index]) return;
    const set = new Set(draft.items[index].sources || []);
    if (element.checked) set.add(element.dataset.source);
    else set.delete(element.dataset.source);
    draft.items[index].sources = [...set];
  }
}

async function saveDraft(task) {
  const draft = state.drafts.get(task.task_id);
  if (!draft) return;
  const items = draft.items.map((item) => {
    const cleaned = {
      behavior: String(item.behavior || "").trim(),
      reason: String(item.reason || "").trim(),
      confidence: item.confidence || "中",
      sources: [...new Set(item.sources || [])],
    };
    if (item.consistency) {
      cleaned.consistency = item.consistency;
      cleaned.conflicts = item.conflicts || [];
    }
    return cleaned;
  });
  if (!items.length || items.some((item) => !item.behavior || !item.reason)) {
    setTaskError(task.task_id, "每条结果都需要填写行为和理由。");
    return;
  }
  const url = draft.mode === "edit"
    ? `/api/ai/tasks/${task.task_id}/save`
    : `/api/ai/tasks/${task.task_id}/manual`;
  const body = { client_id: state.clientId, items, note: draft.note };
  if (draft.mode === "edit") body.mode = "edited";
  try {
    const payload = await api(url, { method: "POST", body: JSON.stringify(body) });
    state.drafts.delete(task.task_id);
    setTaskError(task.task_id, "");
    upsertTask(payload.task);
    await loadSavedResults();
    showMessage(`任务 #${shortId(task.task_id)} 的结果已保存。`, "success");
  } catch (error) {
    setTaskError(task.task_id, friendlyError(error));
  }
}

/* ------------------------------------------------------------------ 预览与保存操作 */

async function previewRule(task) {
  try {
    const character = task.input.character || {};
    const payload = await api("/api/predict", {
      method: "POST",
      body: JSON.stringify({
        character: {
          ...character,
          capabilities: character.capabilities || character.capabilities_text || "",
          boundaries: character.boundaries || character.boundaries_text || "",
          values: character.values || "",
          forbiddenActions: character.forbidden || character.forbiddenActions || "",
        },
        scene: task.input.scene,
        choices: task.input.choices,
        secondary_goals: task.input.secondary_goals || "",
      }),
    });
    state.previews.set(task.task_id, {
      type: "rule",
      items: (payload.result && payload.result.items) || [],
      notice: (payload.result && payload.result.notice) || "",
    });
    renderTasks();
  } catch (error) {
    setTaskError(task.task_id, friendlyError(error));
  }
}

function previewCache(task) {
  const cached = task.fallbacks && task.fallbacks.cached;
  if (!cached) {
    setTaskError(task.task_id, "没有可用的缓存结果。");
    return;
  }
  state.previews.set(task.task_id, { type: "cache", items: cached.items || [], source: cached });
  renderTasks();
}

async function adoptRule(task) {
  try {
    const payload = await api(`/api/ai/tasks/${task.task_id}/adopt-rule`, {
      method: "POST",
      body: JSON.stringify({ client_id: state.clientId }),
    });
    state.previews.delete(task.task_id);
    upsertTask(payload.task);
    await loadSavedResults();
    showMessage("已采用规则建议（非 AI）并保存。", "success");
  } catch (error) {
    setTaskError(task.task_id, friendlyError(error));
  }
}

async function adoptCache(task, sourceTaskId) {
  try {
    const payload = await api(`/api/ai/tasks/${task.task_id}/adopt-cache`, {
      method: "POST",
      body: JSON.stringify({ client_id: state.clientId, source_task_id: sourceTaskId }),
    });
    state.previews.delete(task.task_id);
    upsertTask(payload.task);
    await loadSavedResults();
    showMessage("已采用缓存结果并保存（标注为缓存，可能已过期）。", "success");
  } catch (error) {
    setTaskError(task.task_id, friendlyError(error));
  }
}

async function saveAsIs(task) {
  try {
    const payload = await api(`/api/ai/tasks/${task.task_id}/save`, {
      method: "POST",
      body: JSON.stringify({ client_id: state.clientId, mode: "as_is" }),
    });
    upsertTask(payload.task);
    await loadSavedResults();
    showMessage("AI 结果已原样保存。", "success");
  } catch (error) {
    setTaskError(task.task_id, friendlyError(error));
  }
}

async function abandonTask(task) {
  if (!window.confirm("放弃后不会保存任何内容，确定放弃本次结果吗？")) return;
  try {
    const payload = await api(`/api/ai/tasks/${task.task_id}/abandon`, {
      method: "POST",
      body: JSON.stringify({ client_id: state.clientId }),
    });
    upsertTask(payload.task);
    showMessage("已放弃本次结果。", "info");
  } catch (error) {
    setTaskError(task.task_id, friendlyError(error));
  }
}

async function cancelTask(task) {
  try {
    const payload = await api(`/api/ai/tasks/${task.task_id}/cancel`, {
      method: "POST",
      body: JSON.stringify({ client_id: state.clientId }),
    });
    state.notices.set(task.task_id, payload.message || "");
    upsertTask(payload.task);
    ensurePolling();
    showMessage(payload.message || "已请求取消。", "info");
  } catch (error) {
    setTaskError(task.task_id, friendlyError(error));
  }
}

async function deleteTask(task) {
  if (!window.confirm("删除后任务记录和已保存结果都会被移除，确定删除吗？")) return;
  try {
    await api(`/api/ai/tasks/${task.task_id}?client_id=${encodeURIComponent(state.clientId)}`, {
      method: "DELETE",
    });
    state.tasks.delete(task.task_id);
    state.order = state.order.filter((id) => id !== task.task_id);
    renderTasks();
    await loadSavedResults();
    showMessage("任务已删除。", "info");
  } catch (error) {
    setTaskError(task.task_id, friendlyError(error));
  }
}

/* ------------------------------------------------------------------ 事件分发 */

async function handleTaskClick(event) {
  const button = event.target.closest("[data-action]");
  if (!button) return;
  const taskId = button.dataset.task;
  const task = state.tasks.get(taskId);
  if (!task) return;
  const action = button.dataset.action;

  switch (action) {
    case "cancel":
      await cancelTask(task);
      break;
    case "retry":
      retryTask(task);
      break;
    case "edit-open":
      openDraft(task, "edit");
      break;
    case "manual-open":
      openDraft(task, "manual");
      break;
    case "save-as-is":
      await saveAsIs(task);
      break;
    case "preview-rule":
      await previewRule(task);
      break;
    case "preview-cache":
      previewCache(task);
      break;
    case "preview-close":
      state.previews.delete(taskId);
      renderTasks();
      break;
    case "adopt-rule":
      await adoptRule(task);
      break;
    case "adopt-cache":
      await adoptCache(task, button.dataset.sourceTask);
      break;
    case "abandon":
      await abandonTask(task);
      break;
    case "delete":
      await deleteTask(task);
      break;
    case "draft-add": {
      const draft = state.drafts.get(taskId);
      if (draft) {
        draft.items.push(emptyItem());
        renderTasks();
      }
      break;
    }
    case "draft-remove": {
      const draft = state.drafts.get(taskId);
      const index = Number(button.dataset.index);
      if (draft && draft.items.length > 1) {
        draft.items.splice(index, 1);
        renderTasks();
      } else {
        setTaskError(taskId, "至少保留一条结果；不想保存可以点“取消”。");
      }
      break;
    }
    case "draft-close":
      state.drafts.delete(taskId);
      setTaskError(taskId, "");
      renderTasks();
      break;
    case "save-draft":
      await saveDraft(task);
      break;
    default:
      break;
  }
}

/* ------------------------------------------------------------------ 已保存结果 */

async function loadSavedResults() {
  try {
    const payload = await api(`/api/saved-results?client_id=${encodeURIComponent(state.clientId)}&limit=50`);
    state.saved = payload.items || [];
  } catch (error) {
    state.saved = [];
  }
  renderSavedResults();
}

function renderSavedResults() {
  const container = $("#saved-result-list");
  if (!state.saved.length) {
    container.innerHTML = '<p class="empty-list">还没有保存结果。</p>';
    return;
  }
  container.innerHTML = state.saved.map((saved) => `<article class="saved-card">
    <header class="saved-head">
      <span class="badge badge-saved">${escapeHtml(ORIGIN_LABELS[saved.origin] || saved.origin)}</span>
      <span class="hint">任务 #${shortId(saved.task_id)} · ${escapeHtml(formatTime(saved.created_at))}</span>
      <button type="button" class="secondary small danger" data-action="delete-saved"
        data-result="${saved.id}" data-task="${escapeHtml(saved.task_id)}">删除</button>
    </header>
    <p><strong>${escapeHtml(saved.character_name || "未命名角色")}</strong>
      <span class="muted">· ${escapeHtml(truncate(saved.scene, 100))}</span></p>
    ${renderConsistencySummary(saved)}
    <div class="behavior-list">${(saved.items || []).map(renderItem).join("")}</div>
    ${saved.note ? `<p class="hint">说明：${escapeHtml(saved.note)}</p>` : ""}
  </article>`).join("");
}

async function handleSavedClick(event) {
  const button = event.target.closest("[data-action]");
  if (!button) return;
  if (button.dataset.action !== "delete-saved") return;
  if (!window.confirm("删除后该保存结果及其所属任务记录都会被移除，确定删除吗？")) return;
  try {
    await api(`/api/saved-results/${button.dataset.result}?client_id=${encodeURIComponent(state.clientId)}`, {
      method: "DELETE",
    });
    await Promise.all([loadTasks(), loadSavedResults()]);
    showMessage("保存结果已删除。", "info");
  } catch (error) {
    showMessage(friendlyError(error), "error");
  }
}

async function cleanupData() {
  if (!window.confirm("将删除超过保留期的任务（默认 7 天）和保存结果（默认 30 天），确定继续吗？")) return;
  try {
    const payload = await api("/api/ai/tasks/cleanup", {
      method: "POST",
      body: JSON.stringify({ client_id: state.clientId }),
    });
    const cleanup = payload.cleanup || {};
    await Promise.all([loadTasks(), loadSavedResults()]);
    showMessage(`清理完成：任务 ${cleanup.removed_tasks || 0} 个，保存结果 ${cleanup.removed_saved_results || 0} 条，运行日志 ${cleanup.removed_run_logs || 0} 份。`, "success");
  } catch (error) {
    showMessage(friendlyError(error), "error");
  }
}

/* ------------------------------------------------------------------ 世界观 */

async function loadWorlds() {
  try {
    const payload = await api("/api/worlds");
    state.worlds = payload.items || [];
  } catch (error) {
    state.worlds = [];
  }
  renderWorldOptions();
  renderCharacters();
}

function renderWorldOptions() {
  const select = $("#world-select");
  if (select) {
    const current = select.value || state.worldSelectedId || "";
    select.innerHTML = state.worlds.length
      ? '<option value="">请选择世界</option>' +
        state.worlds.map((world) => `<option value="${world.id}">${escapeHtml(world.name)}（${world.entry_count || 0} 条）</option>`).join("")
      : '<option value="">请先创建世界</option>';
    if (state.worlds.some((world) => String(world.id) === current)) {
      select.value = current;
    }
  }
  renderCharacterWorldOptions();
}

async function saveWorld() {
  const form = $("#world-form");
  const message = $("#world-message");
  const data = Object.fromEntries(new FormData(form).entries());
  try {
    const payload = await api("/api/worlds", { method: "POST", body: JSON.stringify(data) });
    message.className = "message success";
    message.textContent = `已保存世界“${payload.item.name}”。`;
    form.reset();
    await loadWorlds();
    const select = $("#world-select");
    select.value = String(payload.item.id);
    state.worldSelectedId = String(payload.item.id);
    await loadWorldEntries(payload.item.id);
  } catch (error) {
    message.className = "message error";
    message.textContent = friendlyError(error);
  }
}

async function loadWorldEntries(worldId) {
  state.worldSelectedId = String(worldId || "");
  const container = $("#world-entry-list");
  if (!worldId) {
    state.worldEntries = [];
    container.innerHTML = '<p class="empty-list">请选择一个世界查看条目。</p>';
    return;
  }
  try {
    const payload = await api(`/api/worlds/${encodeURIComponent(worldId)}/entries`);
    state.worldEntries = payload.items || [];
  } catch (error) {
    state.worldEntries = [];
  }
  renderWorldEntries();
}

function renderWorldEntries() {
  const container = $("#world-entry-list");
  if (!state.worldEntries.length) {
    container.innerHTML = '<p class="empty-list">这个世界还没有条目。</p>';
    return;
  }
  container.innerHTML = state.worldEntries.map((entry) => `<article class="world-entry ${entry.always_on ? "is-always" : ""}">
    <div class="world-entry-head">
      <strong>${escapeHtml(entry.title)}</strong>
      <span class="badge ${entry.always_on ? "badge-success" : "badge-muted"}">${entry.always_on ? "常驻" : escapeHtml(entry.category || "其他")}</span>
    </div>
    ${entry.keywords ? `<p class="muted small">关键词：${escapeHtml(entry.keywords)}</p>` : ""}
    <p>${escapeHtml(entry.content)}</p>
    <div class="button-row">
      <button type="button" class="secondary small" data-world-action="edit" data-entry="${entry.id}">编辑</button>
      <button type="button" class="secondary small danger" data-world-action="delete" data-entry="${entry.id}">删除</button>
    </div>
  </article>`).join("");
}

function resetWorldEntryForm() {
  const form = $("#world-entry-form");
  form.reset();
  form.querySelector('[name="entry_id"]').value = "";
  const message = $("#world-entry-message");
  message.className = "message";
  message.textContent = "";
}

async function saveWorldEntry(event) {
  event.preventDefault();
  const message = $("#world-entry-message");
  const worldId = $("#world-select").value;
  if (!worldId) {
    message.className = "message error";
    message.textContent = "请先创建并选择一个世界。";
    return;
  }
  const form = event.target;
  const raw = Object.fromEntries(new FormData(form).entries());
  const entryId = raw.entry_id;
  const body = {
    title: raw.title,
    keywords: raw.keywords,
    category: raw.category,
    content: raw.content,
    always_on: raw.always_on ? 1 : 0,
    priority: raw.priority,
  };
  const url = entryId
    ? `/api/worlds/${encodeURIComponent(worldId)}/entries/${encodeURIComponent(entryId)}`
    : `/api/worlds/${encodeURIComponent(worldId)}/entries`;
  try {
    await api(url, { method: "POST", body: JSON.stringify(body) });
    message.className = "message success";
    message.textContent = entryId ? "条目已更新。" : "条目已添加。";
    resetWorldEntryForm();
    await loadWorldEntries(worldId);
    await loadWorlds();
    $("#world-select").value = String(worldId);
  } catch (error) {
    message.className = "message error";
    message.textContent = friendlyError(error);
  }
}

function handleWorldEntryClick(event) {
  const button = event.target.closest("[data-world-action]");
  if (!button) return;
  const worldId = $("#world-select").value;
  const entryId = button.dataset.entry;
  if (button.dataset.worldAction === "edit") {
    const entry = state.worldEntries.find((item) => String(item.id) === String(entryId));
    if (!entry) return;
    const form = $("#world-entry-form");
    form.querySelector('[name="entry_id"]').value = entry.id;
    form.querySelector('[name="title"]').value = entry.title || "";
    form.querySelector('[name="keywords"]').value = entry.keywords || "";
    form.querySelector('[name="category"]').value = entry.category || "其他";
    form.querySelector('[name="content"]').value = entry.content || "";
    form.querySelector('[name="always_on"]').checked = !!entry.always_on;
    form.querySelector('[name="priority"]').value = entry.priority || 0;
  } else if (button.dataset.worldAction === "delete") {
    if (!window.confirm("确定删除这个条目吗？")) return;
    api(`/api/worlds/${encodeURIComponent(worldId)}/entries/${encodeURIComponent(entryId)}`, { method: "DELETE" })
      .then(async () => {
        await loadWorldEntries(worldId);
        await loadWorlds();
        $("#world-select").value = String(worldId);
      })
      .catch((error) => {
        const message = $("#world-entry-message");
        message.className = "message error";
        message.textContent = friendlyError(error);
      });
  }
}

async function deleteWorld() {
  const worldId = $("#world-select").value;
  if (!worldId) return;
  if (!window.confirm("删除世界会同时删除其所有条目，确定吗？")) return;
  try {
    await api(`/api/worlds/${encodeURIComponent(worldId)}`, { method: "DELETE" });
    state.worldSelectedId = "";
    await loadWorlds();
    await loadWorldEntries("");
    showMessage("世界已删除。", "info");
  } catch (error) {
    showMessage(friendlyError(error), "error");
  }
}

/* ------------------------------------------------------------------ RAG 辅助入口 */

async function runRagFromForm() {
  const selected = selectedCharacter();
  const result = $("#rag-result");
  if (!selected) {
    showMessage("请先选择角色。", "error");
    return;
  }
  result.hidden = false;
  result.className = "result";
  result.textContent = "正在检索知识库并调用模型……";
  try {
    const payload = await api("/api/rag", {
      method: "POST",
      body: JSON.stringify({
        character: characterRequestBody(selected),
        scene: $("#scene").value,
        choices: $("#choices").value,
        top_k: 3,
      }),
    });
    const citations = (payload.retrieved_chunks || []).map((item) =>
      `<li>[${escapeHtml(item.source_id)}] ${escapeHtml(item.source_file)}：${escapeHtml(truncate(item.text, 160))}</li>`
    ).join("");
    const warning = payload.error
      ? `<div class="notice error">${escapeHtml(payload.error)}：${escapeHtml(payload.message || "")}</div>`
      : "";
    result.innerHTML = `${warning}<div class="notice">${escapeHtml(payload.provider || "cloud")} · ${escapeHtml(String(payload.latency_ms || ""))} ms · 引用校验：${payload.citation_check && payload.citation_check.ok ? "通过" : "需人工核对"}</div>
      <p>${escapeHtml(payload.answer || "")}</p>
      <strong>检索来源</strong><ul>${citations || "<li>无</li>"}</ul>`;
  } catch (error) {
    result.className = "result error";
    result.textContent = friendlyError(error);
  }
}

/* ------------------------------------------------------------------ 焦点保持 */

function captureFocus() {
  const element = document.activeElement;
  if (!element || !$("#task-list").contains(element) || !element.dataset.focusKey) return null;
  return {
    key: element.dataset.focusKey,
    start: typeof element.selectionStart === "number" ? element.selectionStart : null,
    end: typeof element.selectionEnd === "number" ? element.selectionEnd : null,
  };
}

function restoreFocus(info) {
  if (!info) return;
  const element = document.querySelector(`[data-focus-key="${info.key}"]`);
  if (!element) return;
  element.focus();
  if (info.start !== null && typeof element.setSelectionRange === "function") {
    try {
      element.setSelectionRange(info.start, info.end);
    } catch (error) {
      /* 部分 input 类型不支持 setSelectionRange */
    }
  }
}

/* ------------------------------------------------------------------ 启动 */

document.addEventListener("DOMContentLoaded", () => {
  init().catch((error) => {
    showMessage(`初始化失败：${friendlyError(error)}`, "error");
  });
});
