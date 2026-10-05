(() => {
  "use strict";
  window.__agentWebError = null;
  window.onerror = (message, source, line, column) => { window.__agentWebError = `${message} @ ${source}:${line}:${column}`; };
  let bridge = null;
  let current = null;
  let entriesSignature = "";
  let proposalSignature = "";
  const expanded = new Set();
  const $ = (id) => document.getElementById(id);

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[ch]));
  }

  function inline(value) {
    return esc(value)
      .replace(/!\[([^\]]*)\]\([^)]+\)/g, "[图片：$1]")
      .replace(/!\[([^\]]*)\]\[[^\]]*\]/g, "[图片：$1]")
      .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<span class="markdown-link" title="$2">$1</span>')
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/__([^_]+)__/g, "<strong>$1</strong>")
      .replace(/\*([^*]+)\*/g, "<em>$1</em>");
  }

  function tableCells(line) {
    return line.trim().replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim());
  }

  function isTableSeparator(line) {
    const cells = tableCells(line);
    return cells.length > 0 && cells.every((cell) => /^:?-{3,}:?$/.test(cell));
  }

  function markdown(source) {
    const text = String(source ?? "").replace(/\r\n?/g, "\n").replace(/\n{3,}/g, "\n\n");
    const lines = text.split("\n"), out = [];
    let inCode = false, code = [], list = null;
    const closeList = () => { if (list) { out.push(`</${list}>`); list = null; } };
    for (let index = 0; index < lines.length; index += 1) {
      const line = lines[index];
      if (/^\s*```/.test(line)) {
        if (inCode) { out.push(`<pre><code>${esc(code.join("\n"))}</code></pre>`); code = []; inCode = false; }
        else { closeList(); inCode = true; }
        continue;
      }
      if (inCode) { code.push(line); continue; }
      if (!line.trim()) { closeList(); continue; }
      if (line.includes("|") && index + 1 < lines.length && isTableSeparator(lines[index + 1])) {
        closeList();
        const headers = tableCells(line);
        index += 2;
        const rows = [];
        while (index < lines.length && lines[index].includes("|") && lines[index].trim()) {
          rows.push(tableCells(lines[index]));
          index += 1;
        }
        index -= 1;
        out.push(`<table><thead><tr>${headers.map((cell) => `<th>${inline(cell)}</th>`).join("")}</tr></thead><tbody>`);
        rows.forEach((row) => out.push(`<tr>${headers.map((_, cellIndex) => `<td>${inline(row[cellIndex] || "")}</td>`).join("")}</tr>`));
        out.push("</tbody></table>");
        continue;
      }
      const heading = line.match(/^\s*(#{1,3})\s+(.+)$/);
      if (heading) { closeList(); const level = heading[1].length; out.push(`<h${level}>${inline(heading[2])}</h${level}>`); continue; }
      const item = line.match(/^\s*[-*+]\s+(.+)$/) || line.match(/^\s*\d+[.)]\s+(.+)$/);
      if (item) { const type = /^\s*\d/.test(line) ? "ol" : "ul"; if (list !== type) { closeList(); list = type; out.push(`<${type}>`); } out.push(`<li>${inline(item[1])}</li>`); continue; }
      if (/^\s*>/.test(line)) { closeList(); out.push(`<blockquote>${inline(line.replace(/^\s*>\s?/, ""))}</blockquote>`); continue; }
      closeList(); out.push(`<p>${inline(line)}</p>`);
    }
    if (inCode) out.push(`<pre><code>${esc(code.join("\n"))}</code></pre>`);
    closeList();
    return out.join("");
  }

  function renderActivity(item) {
    const key = item.key, state = item.state || "info";
    const icons = {running: "◌", done: "✓", error: "!", stopped: "■", pending: "◇", info: "·"};
    const detail = item.detail ? `<button data-detail="${esc(key)}">${expanded.has(key) ? "收起" : "详情"}</button>` : "";
    const adjust = item.text === "任务规划" && state !== "running" ? `<button data-adjust-plan="${esc(key)}">调整</button>` : "";
    const body = expanded.has(key) && item.detail ? `<div class="activity-detail">${markdown(item.detail)}</div>` : "";
    const review = item.kind === "review" && state === "pending" ? `<a class="review-link" data-review="${esc(key)}">审阅变更 →</a>` : "";
    return `<div class="activity ${esc(state)}"><span class="state">${icons[state] || "·"}</span><span>${esc(item.text)}</span>${detail}${adjust}</div>${body}${review}`;
  }

  function renderMessages(entries, force = false) {
    const signature = JSON.stringify(entries);
    if (!force && signature === entriesSignature) return;
    const root = $("messages");
    const follow = root.hidden || root.scrollHeight - root.scrollTop - root.clientHeight < 32;
    const previous = root.scrollTop;
    root.innerHTML = entries.map((item) => {
      if (item.kind === "activity" || item.kind === "review") return renderActivity(item);
      const role = item.kind === "user" ? "你" : "Agent";
      return `<article class="message ${item.kind}"><div class="role">${role}</div><div class="markdown">${markdown(item.text)}</div></article>`;
    }).join("");
    root.hidden = entries.length === 0;
    $("welcome").hidden = entries.length !== 0;
    root.scrollTop = follow ? root.scrollHeight : Math.min(previous, root.scrollHeight);
    entriesSignature = signature;
  }

  function renderReview(proposal) {
    const signature = JSON.stringify(proposal);
    if (signature === proposalSignature) return;
    $("review-count").textContent = proposal.count ? `(${proposal.count})` : "";
    $("change-list").innerHTML = (proposal.changes || []).map((item, index) => `
      <div class="change-group${index === proposal.selected ? " active" : ""}">
        <label class="change-item">
          <input type="checkbox" data-file-select="${index}" ${item.selected ? "checked" : ""} ${item.partial ? 'data-partial="true"' : ""}>
          <button data-change="${index}">${esc(item.kind)} · ${esc(item.path)}</button>
        </label>
        <div class="hunk-list">${(item.hunks || []).map((hunk) => `<label><input type="checkbox" data-hunk="${esc(hunk.id)}" ${hunk.selected ? "checked" : ""}> <span>${esc(hunk.label)}</span></label>`).join("")}</div>
      </div>`).join("");
    $("change-list").querySelectorAll('[data-partial="true"]').forEach((item) => { item.indeterminate = true; });
    $("diff-view").textContent = proposal.diff || "任务生成源码变更后，在这里查看差异。";
    $("review-summary").textContent = proposal.summary || "暂无待应用变更";
    $("apply-change").disabled = !proposal.canApply;
    $("discard-change").disabled = !proposal.count;
    proposalSignature = signature;
  }

  function showPage(name, notifyBackend = false) {
    const page = name === "review" ? "review" : "chat";
    document.querySelectorAll(".tab").forEach((item) => item.classList.toggle("active", item.dataset.tab === page));
    $("chat-page").hidden = page !== "chat";
    $("review-page").hidden = page !== "review";
    if (notifyBackend) invoke("setPage", page);
  }

  function resizePrompt() {
    const prompt = $("prompt");
    prompt.style.height = "auto";
    prompt.style.height = `${Math.min(105, Math.max(54, prompt.scrollHeight))}px`;
  }

  function updateComposerControls() {
    const busy = !!current?.busy;
    const pending = !!current?.proposal?.count;
    const hasPrompt = !!$("prompt").value.trim();
    $("send").disabled = busy || pending || !hasPrompt;
    $("approval-mode").disabled = busy;
    $("model-select").disabled = busy || !!current?.modelLocked;
    $("open-settings").disabled = busy;
  }

  function renderUsage(usage) {
    const root = $("usage-summary");
    const known = (value) => value === null || value === undefined ? "未知" : String(value);
    root.hidden = !usage || !usage.requests;
    if (root.hidden) return;
    const cost = usage.cost === null || usage.cost === undefined ? "未知" : Number(usage.cost).toFixed(6).replace(/0+$/, "").replace(/\.$/, "");
    root.textContent = `Token ${known(usage.total_tokens)} · 缓存 ${known(usage.cached_tokens)} · 费用 ${cost} · 上下文 ${known(usage.contextCharacters)} / ${known(usage.contextLimit)} 字符`;
    root.title = `输入 Token：${known(usage.prompt_tokens)}；输出 Token：${known(usage.completion_tokens)}；请求：${known(usage.requests)}`;
  }

  function updateState(state) {
    const previous = current;
    current = state;
    const statusIndicator = $("status-indicator");
    statusIndicator.title = state.status || "就绪";
    statusIndicator.setAttribute("aria-label", state.status || "就绪");
    statusIndicator.classList.toggle("busy", !!state.busy);
    statusIndicator.classList.toggle("error", /失败|错误|停止/.test(state.status || ""));
    const select = $("session-list"), old = select.value;
    select.innerHTML = (state.sessions || []).map((item) => `<option value="${esc(item.id)}">${item.pinned ? "★ " : ""}${esc(item.title)}${item.pending ? " · 待应用" : ""}</option>`).join("");
    select.value = state.currentSession || old;
    $("pin-session").textContent = state.sessionPinned ? "◆" : "◇";
    $("pin-session").title = state.sessionPinned ? "取消固定会话" : "固定会话";
    const modelSelect = $("model-select"), currentModel = state.modelValue || "";
    const models = [...new Set([currentModel, ...(state.models || [])].filter(Boolean))];
    modelSelect.innerHTML = `${currentModel ? "" : '<option value="">未配置模型</option>'}${models.map((model) => `<option value="${esc(model)}">${esc(model)}</option>`).join("")}`;
    modelSelect.value = currentModel;
    modelSelect.title = state.modelLocked ? "模型由 EIDE_AGENT_MODEL 环境变量锁定，请在启动环境中修改" : "选择模型（下次任务生效）";
    $("approval-mode").value = state.approvalMode || "manual";
    $("approval-mode").title = state.approvalMode === "full" ? "自动应用仅限通过诊断的源码变更，不开放 Shell 或任意文件访问" : "手动审批：留在对话页；自动审阅：生成变更后打开审阅页";
    const prompt = $("prompt");
    const forceDraft = previous?.currentSession !== state.currentSession || (!previous?.busy && state.busy);
    if ((document.activeElement !== prompt || forceDraft) && prompt.value !== (state.draft || "")) { prompt.value = state.draft || ""; resizePrompt(); }
    $("send").hidden = !!state.busy;
    $("stop").hidden = !state.busy;
    $("retry").hidden = !state.retryable || !!state.busy || !!state.proposal.count;
    renderMessages(state.entries || []);
    renderReview(state.proposal || {count: 0, changes: [], summary: "暂无待应用变更", selected: -1});
    renderUsage(state.usage);
    showPage(state.activePage || "chat");
    updateComposerControls();
  }
  window.agentWebUI = {updateState};

  function invoke(name, ...args) { if (bridge && bridge[name]) bridge[name](...args); }
  function submitPrompt() {
    const value = $("prompt").value;
    if ($("send").disabled || !value.trim()) return;
    $("send").disabled = true;
    invoke("submit", value);
  }
  new QWebChannel(qt.webChannelTransport, (channel) => { bridge = channel.objects.bridge; });
  $("new-session").onclick = () => invoke("newSession");
  $("search-session").onclick = () => {
    const row = $("session-search-row");
    row.hidden = !row.hidden;
    if (!row.hidden) $("session-search-input").focus();
  };
  $("pin-session").onclick = () => invoke("toggleSessionPin");
  $("export-session").onclick = () => invoke("exportSession");
  $("open-settings").onclick = () => invoke("configure");
  $("delete-session").onclick = () => invoke("deleteSession");
  $("session-list").onchange = (event) => invoke("switchSession", event.target.value);
  $("session-search-input").oninput = (event) => invoke("searchSessions", event.target.value);
  $("approval-mode").onchange = (event) => invoke("setApprovalMode", event.target.value);
  $("model-select").onchange = (event) => invoke("setModel", event.target.value);
  $("send").onclick = submitPrompt;
  $("stop").onclick = () => invoke("stop");
  $("retry").onclick = () => invoke("retry");
  $("apply-change").onclick = () => invoke("applyProposal");
  $("discard-change").onclick = () => invoke("discardProposal");
  $("prompt").oninput = (event) => { invoke("updateDraft", event.target.value); resizePrompt(); updateComposerControls(); };
  $("prompt").onkeydown = (event) => { if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) { event.preventDefault(); submitPrompt(); } };
  document.querySelectorAll(".suggestion").forEach((button) => button.onclick = () => { const value = (button.dataset.prompt || "").replace(/\\n/g, "\n"); $("prompt").value = value; invoke("updateDraft", value); resizePrompt(); updateComposerControls(); $("prompt").focus(); });
  document.querySelectorAll(".tab").forEach((tab) => tab.onclick = () => showPage(tab.dataset.tab, true));
  $("change-list").onclick = (event) => {
    const item = event.target.closest("[data-change]");
    if (item) invoke("selectChange", Number(item.dataset.change));
  };
  $("change-list").onchange = (event) => {
    const hunk = event.target.closest("[data-hunk]");
    if (hunk) { invoke("setHunkSelected", hunk.dataset.hunk, hunk.checked); return; }
    const file = event.target.closest("[data-file-select]");
    if (file) invoke("setFileSelected", Number(file.dataset.fileSelect), file.checked);
  };
  $("messages").onclick = (event) => {
    const detail = event.target.closest("[data-detail]");
    if (detail) { const key = detail.dataset.detail; if (expanded.has(key)) expanded.delete(key); else expanded.add(key); renderMessages(current?.entries || [], true); }
    const review = event.target.closest("[data-review]");
    if (review) { invoke("openReview"); showPage("review", true); }
    const adjust = event.target.closest("[data-adjust-plan]");
    if (adjust) {
      const item = (current?.entries || []).find((entry) => entry.key === adjust.dataset.adjustPlan);
      const task = item?.detail ? `请根据以下已有计划继续调整并执行：\n${item.detail}` : "请重新规划并继续执行当前任务。";
      $("prompt").value = task;
      invoke("updateDraft", task);
      resizePrompt(); updateComposerControls(); $("prompt").focus();
    }
  };
  resizePrompt();
  updateComposerControls();
})();
