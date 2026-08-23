"use strict";

const state = {
  token: null,
  evidenceIds: [],
};

const elements = {
  healthDot: document.querySelector("#health-dot"),
  healthLabel: document.querySelector("#health-label"),
  healthDetail: document.querySelector("#health-detail"),
  planForm: document.querySelector("#plan-form"),
  workDir: document.querySelector("#work-dir"),
  files: document.querySelector("#files"),
  background: document.querySelector("#background"),
  task: document.querySelector("#task"),
  modelCheckButton: document.querySelector("#model-check-button"),
  planButton: document.querySelector("#plan-button"),
  executeButton: document.querySelector("#execute-button"),
  confirmPlan: document.querySelector("#confirm-plan"),
  notice: document.querySelector("#notice"),
  runStatus: document.querySelector("#run-status"),
  analysisDetails: document.querySelector("#analysis-details"),
  catalogSection: document.querySelector("#catalog-section"),
  catalogCount: document.querySelector("#catalog-count"),
  catalogList: document.querySelector("#catalog-list"),
  planSection: document.querySelector("#plan-section"),
  planSummary: document.querySelector("#plan-summary"),
  stepList: document.querySelector("#step-list"),
  planJson: document.querySelector("#plan-json"),
  questions: document.querySelector("#questions"),
  confirmationBlock: document.querySelector("#confirmation-block"),
  resultSection: document.querySelector("#result-section"),
  runId: document.querySelector("#run-id"),
  runMeta: document.querySelector("#run-meta"),
  runDir: document.querySelector("#run-dir"),
  directAnswer: document.querySelector("#direct-answer"),
  evidenceSection: document.querySelector("#evidence-section"),
  evidenceList: document.querySelector("#evidence-list"),
  evidenceSummary: document.querySelector("#evidence-summary"),
  visualSection: document.querySelector("#visual-section"),
  chartList: document.querySelector("#chart-list"),
  reportText: document.querySelector("#report-text"),
  followUpSection: document.querySelector("#follow-up-section"),
  followUpForm: document.querySelector("#follow-up-form"),
  followUp: document.querySelector("#follow-up"),
  followUpButton: document.querySelector("#follow-up-button"),
  followUpAnswer: document.querySelector("#follow-up-answer"),
};

class APIError extends Error {
  constructor(message, code = "request_failed") {
    super(message);
    this.code = code;
  }
}

async function api(path, body = null) {
  const options = body === null
    ? { method: "GET" }
    : {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      };
  let response;
  try {
    response = await fetch(path, options);
  } catch (_error) {
    throw new APIError("无法连接本地测试服务，请确认服务仍在运行。", "network_error");
  }
  let payload;
  try {
    payload = await response.json();
  } catch (_error) {
    throw new APIError("本地服务返回了无法解析的响应。", "invalid_response");
  }
  if (!response.ok) {
    const error = payload.error || {};
    throw new APIError(error.message || `请求失败（HTTP ${response.status}）`, error.code);
  }
  return payload;
}

function setBusy(button, busy, label) {
  if (!button.dataset.defaultLabel) {
    button.dataset.defaultLabel = button.textContent.trim();
  }
  button.disabled = busy;
  button.textContent = busy ? label : button.dataset.defaultLabel;
}

function setNotice(message, kind = "info") {
  elements.notice.textContent = message;
  elements.notice.className = "notice";
  if (kind === "error" || kind === "success") {
    elements.notice.classList.add(`is-${kind}`);
  }
}

function setRunStatus(label, kind = "neutral") {
  elements.runStatus.textContent = label;
  elements.runStatus.className = "run-badge";
  if (["success", "warning", "error"].includes(kind)) {
    elements.runStatus.classList.add(`is-${kind}`);
  }
}

function makeText(tag, text, className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) {
    node.className = className;
  }
  return node;
}

function showAnalysisDetails({ open = false } = {}) {
  elements.analysisDetails.hidden = false;
  elements.analysisDetails.open = open;
}

function renderCatalog(catalog) {
  elements.catalogList.replaceChildren();
  elements.catalogCount.textContent = `${catalog.length} 个数据集`;
  catalog.forEach((dataset) => {
    const card = document.createElement("article");
    card.className = "catalog-card";
    const top = document.createElement("div");
    top.className = "card-topline";
    top.append(
      makeText("span", dataset.relative_path, "card-title"),
      makeText("span", `${dataset.row_count} × ${dataset.column_count}`, "mono card-meta"),
    );
    const meta = makeText(
      "p",
      `${dataset.file_format.toUpperCase()} · 重复行 ${dataset.duplicate_row_count} · ${dataset.dataset_id}`,
      "card-meta",
    );
    const columns = dataset.columns
      .map((column) => `${column.name} [${column.dtype}; 缺失 ${column.missing_count}]`)
      .join(" · ");
    card.append(top, meta, makeText("p", columns, "column-list"));
    elements.catalogList.append(card);
  });
  elements.catalogSection.hidden = false;
  showAnalysisDetails();
}

function renderQuestions(payload) {
  elements.questions.replaceChildren();
  elements.questions.append(makeText("strong", "还需要你补充一项关键信息"));
  const list = document.createElement("ul");
  payload.questions.forEach((question) => list.append(makeText("li", question)));
  elements.questions.append(list);
  elements.questions.hidden = false;
  elements.planSummary.textContent = "把答案补充到左侧问题中，再点击“开始分析”。";
  elements.stepList.replaceChildren();
  elements.planJson.textContent = "";
  elements.confirmationBlock.hidden = true;
  elements.planSection.hidden = false;
  showAnalysisDetails({ open: true });
}

function renderPlan(plan, adjustments = {}, requiresConfirmation = false) {
  elements.questions.hidden = true;
  elements.questions.replaceChildren();
  const removed = adjustments.removed_unsolicited_chart_steps || [];
  const adjustmentText = removed.length
    ? ` 已自动去除 ${removed.length} 个你未要求的图表步骤。`
    : "";
  elements.planSummary.textContent = `${plan.task_summary}；共 ${plan.steps.length} 个白名单步骤。${adjustmentText}`;
  elements.stepList.replaceChildren();
  plan.steps.forEach((step, index) => {
    const card = document.createElement("article");
    card.className = "step-card";
    const top = document.createElement("div");
    top.className = "card-topline";
    top.append(
      makeText("span", `${step.step_id} · ${step.operation}`, "card-title"),
      makeText("span", String(index + 1).padStart(2, "0"), "step-number"),
    );
    const dependency = step.input_step_ids.length
      ? `前置步骤：${step.input_step_ids.join("、")}`
      : `输入数据集：${step.dataset_ids.join("、")}`;
    card.append(
      top,
      makeText("p", dependency, "card-meta"),
      makeText("p", `参数：${JSON.stringify(step.params)}`, "fact-list mono"),
    );
    elements.stepList.append(card);
  });
  elements.planJson.textContent = JSON.stringify(plan, null, 2);
  elements.confirmPlan.checked = false;
  elements.executeButton.disabled = true;
  elements.confirmationBlock.hidden = !requiresConfirmation;
  elements.planSection.hidden = false;
  showAnalysisDetails({ open: requiresConfirmation });
}

function renderEvidence(evidence) {
  elements.evidenceList.replaceChildren();
  state.evidenceIds = evidence
    .filter((item) => item.status === "completed")
    .map((item) => item.evidence_id);
  evidence.forEach((item) => {
    const card = document.createElement("article");
    card.className = "evidence-card";
    const top = document.createElement("div");
    top.className = "card-topline";
    top.append(
      makeText("span", `${item.evidence_id} · ${item.operation}`, "card-title mono"),
      makeText("span", item.status, "evidence-status"),
    );
    const facts = Object.keys(item.facts).length
      ? JSON.stringify(item.facts)
      : item.message || "无可用事实";
    card.append(top, makeText("p", facts, "fact-list mono"));
    elements.evidenceList.append(card);
  });
  elements.evidenceSummary.textContent = `${evidence.length} 项 EvidenceRef`;
  elements.evidenceSection.hidden = false;
}

function renderCharts(charts) {
  elements.chartList.replaceChildren();
  elements.visualSection.hidden = charts.length === 0;
  charts.forEach((path) => {
    const figure = document.createElement("figure");
    figure.className = "chart-card";
    const image = document.createElement("img");
    image.alt = `本次运行图表：${path}`;
    const query = new URLSearchParams({ token: state.token, path });
    image.src = `/api/artifact?${query.toString()}`;
    image.loading = "lazy";
    figure.append(image, makeText("figcaption", path, "mono"));
    elements.chartList.append(figure);
  });
}

function renderDirectAnswer(answer) {
  elements.directAnswer.replaceChildren();
  const fallback = (answer.items || []).map((item) => item.text).join(" ");
  elements.directAnswer.append(
    makeText("p", answer.answer || fallback || "本次分析没有形成可用结论。", "answer-natural"),
  );

  const source = answer.model_used
    ? "中文解释由模型根据本次计算依据生成"
    : "中文结论来自本地确定性结果";
  const evidenceCount = (answer.evidence_ids || []).length;
  elements.directAnswer.append(
    makeText("p", `${source} · 引用了 ${evidenceCount} 项计算依据`, "answer-source"),
  );

  if ((answer.items || []).length === 0) {
    return;
  }
  const facts = document.createElement("div");
  facts.className = "answer-facts";
  facts.append(makeText("p", "关键数据", "answer-facts-label"));
  answer.items.forEach((item) => {
    const row = document.createElement("article");
    row.className = "answer-fact";
    row.append(
      makeText("strong", item.label, "answer-item-label"),
      makeText("p", item.text, "answer-item-text"),
    );
    facts.append(row);
  });
  elements.directAnswer.append(facts);
}

function privacyText(payload) {
  const count = payload.privacy?.redacted_text_fragments || 0;
  return count
    ? ` 其中 ${count} 个疑似敏感片段已在发送前局部脱敏。`
    : "";
}

function resetResults() {
  state.token = null;
  state.evidenceIds = [];
  elements.catalogSection.hidden = true;
  elements.planSection.hidden = true;
  elements.evidenceSection.hidden = true;
  elements.resultSection.hidden = true;
  elements.followUpSection.hidden = true;
  elements.followUpAnswer.hidden = true;
  elements.visualSection.hidden = true;
  elements.analysisDetails.hidden = true;
  elements.analysisDetails.open = false;
  elements.directAnswer.replaceChildren();
  elements.confirmationBlock.hidden = true;
  elements.confirmPlan.checked = false;
  elements.runMeta.textContent = "";
  elements.runDir.textContent = "";
}

async function loadHealth() {
  try {
    const payload = await api("/api/health");
    if (payload.status === "ready") {
      elements.healthDot.className = "status-dot is-ready";
      elements.healthLabel.textContent = `配置就绪 · ${payload.config.model}`;
      elements.healthDetail.textContent = `${payload.config.base_url} · Key 已配置`;
    } else {
      elements.healthDot.className = "status-dot is-error";
      elements.healthLabel.textContent = "配置需要修正";
      elements.healthDetail.textContent = payload.error.message;
    }
  } catch (error) {
    elements.healthDot.className = "status-dot is-error";
    elements.healthLabel.textContent = "服务不可用";
    elements.healthDetail.textContent = error.message;
  }
}

function renderCompletedRun(payload) {
  elements.runId.textContent = payload.run_id;
  elements.runDir.textContent = payload.run_dir;
  elements.reportText.textContent = payload.report;
  renderDirectAnswer(payload.direct_answer);
  renderEvidence(payload.evidence);
  renderCharts(payload.charts);
  elements.resultSection.hidden = false;
  elements.followUpSection.hidden = state.evidenceIds.length === 0;
  elements.confirmationBlock.hidden = true;
  showAnalysisDetails({ open: false });

  const completed = payload.status === "completed";
  const answerSource = payload.direct_answer.model_used ? "模型证据解释" : "确定性中文回退";
  elements.runMeta.textContent = `${answerSource} · ${payload.evidence.length} 项计算依据 · 技术详情默认收起`;
  setRunStatus(completed ? "分析完成" : payload.status, completed ? "success" : "warning");
  setNotice(
    completed
      ? "分析完成。先看下方中文结论；图表只会在你明确要求时出现。"
      : `运行状态为 ${payload.status}，结论只使用已经完成的计算依据。`,
    completed ? "success" : "info",
  );
  elements.resultSection.scrollIntoView({ behavior: "smooth", block: "start" });
}

async function executeCurrentPlan(confirmed, triggerButton = null) {
  if (!state.token) {
    return false;
  }
  if (triggerButton) {
    setBusy(triggerButton, true, "正在分析…");
  }
  setRunStatus("分析中", "warning");
  setNotice("正在执行本地白名单工具，并把计算结果整理成中文回答。", "info");
  try {
    const payload = await api("/api/execute", {
      session_token: state.token,
      confirmed,
    });
    renderCompletedRun(payload);
    return true;
  } catch (error) {
    setRunStatus("分析失败", "error");
    setNotice(`分析失败 [${error.code}]：${error.message}`, "error");
    if (error.code === "confirmation_required") {
      elements.confirmationBlock.hidden = false;
      showAnalysisDetails({ open: true });
    }
    return false;
  } finally {
    if (triggerButton) {
      setBusy(triggerButton, false, "");
    }
    elements.confirmPlan.checked = false;
    elements.executeButton.disabled = true;
  }
}

elements.modelCheckButton.addEventListener("click", async () => {
  setBusy(elements.modelCheckButton, true, "正在调用模型…");
  setNotice("正在用合成字段结构测试模型，不会发送你的数据文件。", "info");
  try {
    const payload = await api("/api/model-check", {});
    setNotice(
      `模型连接正常：${payload.config.model}，本次耗时 ${payload.latency_ms} ms。`,
      "success",
    );
  } catch (error) {
    setNotice(`模型连接测试失败 [${error.code}]：${error.message}`, "error");
  } finally {
    setBusy(elements.modelCheckButton, false, "");
  }
});

elements.planForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  resetResults();
  const files = elements.files.value
    .split(/[\n,]/)
    .map((item) => item.trim())
    .filter(Boolean);
  setBusy(elements.planButton, true, "正在理解问题…");
  setRunStatus("准备分析", "warning");
  setNotice("正在本地只读识别数据结构，并生成受严格约束的分析步骤。", "info");
  try {
    const payload = await api("/api/plan", {
      work_dir: elements.workDir.value,
      files,
      background: elements.background.value,
      task: elements.task.value,
    });
    if (payload.status === "needs_task") {
      setRunStatus("等待具体问题", "warning");
      setNotice(payload.message, "info");
      elements.task.focus();
      return;
    }
    renderCatalog(payload.catalog);
    if (payload.status === "needs_clarification") {
      renderQuestions(payload);
      setRunStatus("需要补充信息", "warning");
      setNotice(`还需要一项关键信息，尚未执行分析。${privacyText(payload)}`, "info");
      return;
    }
    state.token = payload.session_token;
    const requiresConfirmation = payload.execution_requires_confirmation === true;
    renderPlan(payload.plan, payload.plan_adjustments, requiresConfirmation);
    if (requiresConfirmation) {
      setRunStatus("等待危险确认", "warning");
      setNotice("计划包含危险动作。请展开下方计划核对，并在确认框中明确同意。", "info");
      return;
    }
    setBusy(elements.planButton, true, "正在分析并整理回答…");
    await executeCurrentPlan(false);
  } catch (error) {
    setRunStatus("无法开始分析", "error");
    setNotice(`无法开始分析 [${error.code}]：${error.message}`, "error");
  } finally {
    setBusy(elements.planButton, false, "");
  }
});

elements.confirmPlan.addEventListener("change", () => {
  elements.executeButton.disabled = !elements.confirmPlan.checked || !state.token;
});

elements.executeButton.addEventListener("click", async () => {
  if (!state.token || !elements.confirmPlan.checked) {
    return;
  }
  await executeCurrentPlan(true, elements.executeButton);
});

elements.followUpForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.token) {
    return;
  }
  setBusy(elements.followUpButton, true, "正在回答…");
  elements.followUpAnswer.hidden = true;
  try {
    const payload = await api("/api/follow-up", {
      session_token: state.token,
      question: elements.followUp.value,
      evidence_ids: state.evidenceIds,
    });
    const citations = payload.evidence_ids.join("、");
    const prefix = payload.model_used ? "回答" : "确定性证据回答";
    elements.followUpAnswer.textContent = `${prefix}：${payload.answer}\n\n计算依据：${citations}`;
    elements.followUpAnswer.hidden = false;
  } catch (error) {
    elements.followUpAnswer.textContent = `追问失败 [${error.code}]：${error.message}`;
    elements.followUpAnswer.hidden = false;
  } finally {
    setBusy(elements.followUpButton, false, "");
  }
});

loadHealth();
