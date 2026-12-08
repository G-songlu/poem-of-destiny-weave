"use strict";

// Free-event story fields follow the worldbook generator. The showable graph
// uses the same story cards, node controls and edge types as saved event drafts.
const sampleFreeEvent = {
  title: "空钟台的最后一盏灯",
  tone: "港口起雾的晚上，一座停用的钟台亮了灯。",
  keys: ["空钟台", "雾灯"],
  lazy_gate: { enabled: true, logic: "AND", conditions: [
    { kind: "location", value: "旧港钟台附近" }, { kind: "time", value: "入夜后，末班渡船离港前" },
  ] },
  story_meta: {
    entry_scene: "钟台本该熄灯，值夜人却拆下自家灯罩，放在同样失约的末班渡船能看见的窗台。",
    absent_if_line: "若玩家不来，守灯人独自摇响雾钟，末班船照常改泊北堤。翌日，换泊的账册会留给港务所。",
    freedom_boundary: "玩家可以揭开改泊的原因、帮忙找钟绳，也可以直接离开。末班船在第三次钟响后离港。",
    actors: [
      { name: "路佩", role: "守灯人", short_motive: "先让末班船看见信号，避开浅滩。", long_motive: "保住这份差事，并说服港务所恢复废弃的夜航灯。" },
      { name: "伊辛", role: "渡工", short_motive: "按时带乘客换泊北堤。", long_motive: "找到能证明港灯一直无人维护的记录，让渡工不再独自担责。" },
    ],
  },
  nodes: [
    { id: "lamp", kind: "entry", title: "看见钟台灯火", cue: "接近灯塔或远望港口。", fact: "灯火亮起，本应靠南堤的末班船开始等待。" },
    { id: "rope", kind: "checkpoint", title: "雾钟响第三声", condition: "渡船离港前。", fact: "第三次钟响决定靠岸处。不论玩家是否到场，这个时点照常到来。" },
    { id: "stay", kind: "end", title: "同去登记经过", outcome: "参与的玩家可与渡工一同留下证词，并决定是否追查夜航灯。" },
    { id: "away", kind: "end", title: "渡船改泊北堤", outcome: "玩家缺席时，港务所于翌日收到账册，换泊事实保留。" },
  ],
  edges: [
    { id: "e-lamp", from: "lamp", to: "rope", kind: "advance", label: "等到末班渡船发出离港信号" },
    { id: "e-stay", from: "rope", to: "stay", kind: "branch", label: "玩家介入并留下" },
    { id: "e-away", from: "rope", to: "away", kind: "branch", label: "玩家缺席或已经离开" },
  ],
};

function eventUrl(item) {
  if (!item) return "/?view=events";
  if (item.kind === "dossier" && item.id) {
    const params = new URLSearchParams({ view: "events", dossier: item.id });
    if (item.branchId && item.branchId !== "main") params.set("branch", item.branchId);
    return "/?" + params.toString();
  }
  const ref = item.sourceRef || item.id;
  if (ref) return "/?" + new URLSearchParams({ view: "events", sourceRef: ref }).toString();
  return "/?view=events";
}

function normalizeChangedNodeSet(lastChangeSummary) {
  const set = new Set();
  if (!lastChangeSummary || typeof lastChangeSummary !== "object") return set;
  const lists = [
    lastChangeSummary.changedNodes,
    lastChangeSummary.changed_nodes,
    lastChangeSummary.nodes,
    lastChangeSummary.graph?.changedNodes,
    lastChangeSummary.graph?.nodes,
  ];
  for (const list of lists) {
    if (!Array.isArray(list)) continue;
    for (const entry of list) {
      if (typeof entry === "string" && entry.trim()) set.add(entry.trim());
      else if (entry && typeof entry === "object") {
        if (entry.id != null) set.add(String(entry.id).trim());
        if (entry.title) set.add(String(entry.title).trim());
      }
    }
  }
  return set;
}

function normalizeChangedStorySet(lastChangeSummary) {
  const set = new Set();
  if (!lastChangeSummary || typeof lastChangeSummary !== "object") return set;
  const lists = [
    lastChangeSummary.changedSections,
    lastChangeSummary.changed_sections,
    lastChangeSummary.changedFields,
    lastChangeSummary.changed_fields,
    lastChangeSummary.sections,
    lastChangeSummary.actors,
  ];
  for (const list of lists) {
    if (!Array.isArray(list)) continue;
    for (const entry of list) {
      if (typeof entry === "string" && entry.trim()) set.add(entry.trim());
    }
  }
  return set;
}

function normalizeEventTab(rawTab) {
  const key = String(rawTab || "").trim().toLowerCase();
  if (!key) return null;
  if (key === "flow" || key === "graph") return "flow";
  if (key === "story" || key === "overview") return "story";
  if (key === "raw") return "raw";
  if (key === "evolution") return "evolution";
  return null;
}

function buildEventHealthPill(dossier, item, options = {}) {
  const preflight = dossier?.preflight || dossier?.latest_preflight || item?.preflight || null;
  if (!preflight || typeof preflight !== "object") return null;

  const normalizeIssue = (entry, fallbackLevel) => {
    if (typeof entry === "string") {
      const text = entry.trim();
      return text ? { level: fallbackLevel, title: text, message: text } : null;
    }
    if (!entry || typeof entry !== "object") return null;
    const rawLvl = String(entry.level || entry.severity || fallbackLevel || "").trim().toLowerCase();
    const level = (rawLvl === "red" || rawLvl === "error" || rawLvl === "p0")
      ? "red"
      : (rawLvl === "yellow" || rawLvl === "warn" || rawLvl === "warning" || rawLvl === "p1")
        ? "yellow"
        : (rawLvl === "info" || rawLvl === "p2")
          ? "info"
          : (fallbackLevel || "yellow");
    return { ...entry, level };
  };

  const rawIssues = [
    ...(Array.isArray(preflight.findings) ? preflight.findings.map(x => normalizeIssue(x, "yellow")) : []),
    ...(Array.isArray(preflight.errors) ? preflight.errors.map(x => normalizeIssue(x, "red")) : []),
    ...(Array.isArray(preflight.warnings) ? preflight.warnings.map(x => normalizeIssue(x, "yellow")) : []),
    ...(Array.isArray(preflight.issues) ? preflight.issues.map(x => normalizeIssue(x, "yellow")) : []),
  ].filter(Boolean);

  const parseCount = (...values) => {
    for (const val of values) {
      if (val !== null && val !== undefined && val !== "" && Number.isFinite(Number(val))) {
        return Math.max(0, Math.floor(Number(val)));
      }
    }
    return null;
  };

  const issueRed = rawIssues.filter(i => i.level === "red").length;
  const issueYellow = rawIssues.filter(i => i.level === "yellow").length;
  const explicitRed = parseCount(preflight.redCount, preflight.errorCount);
  const explicitYellow = parseCount(preflight.yellowCount, preflight.warningCount);
  const redCount = explicitRed !== null ? Math.max(explicitRed, issueRed) : issueRed;
  const fallbackWarn = Math.max(
    0,
    (parseCount(preflight.consistencyCount) || 0) + (parseCount(preflight.conflictCount) || 0) - redCount,
  );
  const yellowCount = explicitYellow !== null
    ? Math.max(explicitYellow, issueYellow)
    : (issueYellow || fallbackWarn);

  const declaredStatus = String(preflight.status || preflight.level || "").trim().toLowerCase();
  const total = redCount + yellowCount;
  const isCleanStatus = declaredStatus === "ok" || declaredStatus === "green" || declaredStatus === "clean";
  const isFlaggedStatus = ["error", "red", "warn", "warning", "yellow"].includes(declaredStatus);
  if ((!total && !isFlaggedStatus) || (isCleanStatus && !total)) return null;

  const displayTotal = total || rawIssues.filter(i => i.level === "red" || i.level === "yellow").length || rawIssues.length || 1;
  const level = (redCount > 0 || declaredStatus === "error" || declaredStatus === "red") ? "red" : "yellow";
  const label = redCount > 0
    ? `体检 · ${redCount} 越界${yellowCount > 0 ? ` · ${yellowCount} 提醒` : ""}`
    : (level === "red" ? `体检 · ${displayTotal} 越界` : `体检 · ${displayTotal} 项提醒`);

  return {
    level,
    count: displayTotal,
    redCount,
    yellowCount,
    label,
    title: `点击查看事件体检明细（共 ${displayTotal} 项）`,
    issues: rawIssues,
    findings: rawIssues,
    ...(typeof options.onClick === "function" ? { onClick: options.onClick } : {}),
  };
}

function getEventTabs(item, dossier = null) {
  const isEditing = item?.kind === "dossier" || Boolean(dossier?.dossier_id);
  const hasEvolution = Boolean(
    isEditing
    || item?.hasEvolution
    || item?.linkedDossier?.dossierId
    || item?.linkedDossier?.hasEvolutionTree
    || item?.evolutionDossierId
    || dossier?.linkedDossier?.dossierId
    || dossier?.linkedDossier?.hasEvolutionTree
  );
  const tabs = [
    { key: "flow", label: "分支流程图", icon: "branch" },
    { key: "story", label: "故事与人物卡", icon: "book" },
    { key: "raw", label: "原始条目", icon: "dossier" },
  ];
  if (hasEvolution) {
    tabs.push({ key: "evolution", label: "版本与演化", icon: "history" });
  }
  return tabs;
}

function buildDossierEventRail(graph, item) {
  const collection = graph?.story_meta || {};
  const actors = Array.isArray(collection.actors) ? collection.actors.filter(actor => actor?.name) : [];
  const gate = graph?.lazy_gate;
  const conditions = Array.isArray(gate?.conditions) ? gate.conditions.filter(condition => condition && typeof condition === "object") : [];
  const keys = Array.isArray(graph?.keys) ? graph.keys.filter(Boolean).join("、") : (item?.keywords?.join("、") || "");
  return `<section class="cabinet-sheet-overview event-sheet-overview" aria-label="事件概览">
    ${item?.branch ? eventDetails([["方向", item.branch]]) : ""}
    ${eventDetails([["触发关键词", keys || "待记录"]])}
    ${gate ? `<details><summary>事件触发条件${gate.enabled === false ? "（已关闭）" : ""}</summary>
      ${conditions.length ? `${conditions.length > 1 ? `<p>${gate.logic === "OR" ? "满足任一条件" : "同时满足下列条件"}</p>` : ""}
        <ul class="event-paths">${conditions.map(condition => `<li>${esc(gateDescription(condition))}</li>`).join("")}</ul>`
        : '<p class="quiet">尚无门槛条件。</p>'}</details>` : ""}
    ${actors.length ? `<details${actors.length <= 2 ? " open" : ""}><summary>人物动机 · ${actors.length}</summary>
      ${actors.map(actor => `<div class="event-rail-actor"><strong>${esc(actor.name)}</strong>
        ${eventDetails([["短期", actor.short_motive], ["长期", actor.long_motive]])}</div>`).join("")}</details>` : ""}
  </section>`;
}

function buildTavernEventRail(item, { interactiveActors = false } = {}) {
  const actors = Array.isArray(item?.characters) ? item.characters.filter(Boolean) : [];
  const actorMarkup = actors.length
    ? `<div class="event-rail-actors"><span class="event-rail-label">关联角色</span><div class="event-rail-chips">${actors.map(name =>
      interactiveActors
        ? `<button type="button" class="event-rail-actor-chip" data-event-open-character="${esc(name)}">${esc(name)}</button>`
        : `<span class="event-rail-actor-chip">${esc(name)}</span>`
    ).join("")}</div></div>`
    : "";
  return `<section class="cabinet-sheet-overview event-sheet-overview" aria-label="事件概览">${eventDetails([
    ["来源", item?.sourceLabel],
    ["所属 DLC", item?.dlcGroup],
    ["触发关键词", item?.keywords?.join("、")],
    ["地区 / 地点", item?.locations?.join("、")],
  ])}${actorMarkup}</section>`;
}

function renderDossierFlowMarkup(graph, item, { changedNodes = new Set(), isFocus = false } = {}) {
  if (!graph || !Array.isArray(graph.nodes) || !graph.nodes.length) {
    return `<div class="event-showcase-card dossier-event event-flow-empty">
      <p class="empty">这个方向还没有绘制分支流程图，可切换到「故事与人物卡」查阅设定，或在聊天里让助手整理事件分支。</p>
      <button type="button" class="studio-action" data-event-switch-tab="story">${cabinetIcon("book", 15)}查看故事与人物卡</button>
    </div>`;
  }
  const firstChanged = isFocus && changedNodes.size
    ? graph.nodes.find(node => changedNodes.has(node.id) || (node.title && changedNodes.has(node.title)))
    : null;
  const start = firstChanged || graph.nodes.find(node => node.kind === "entry") || graph.nodes[0];
  const legendKinds = new Map(graph.nodes.map(node => eventNodeType(node)));
  return `<div class="event-showcase-card dossier-event${item?.kind === "sample" ? " event-sample" : ""}">
    <section id="event-topology-panel" class="event-flow-panel" aria-labelledby="event-flow-heading">
      <div class="event-diagram-heading">
        <div class="event-diagram-heading-main">
          <h3 id="event-flow-heading">分支流程图</h3>
          <span class="event-ig-count">共 ${graph.nodes.length} 个节点 · ${graph.edges.length} 条衔接</span>
        </div>
        <div class="event-diagram-heading-actions">
          <ul class="event-diagram-legend" data-event-legend aria-label="节点类型">${[...legendKinds].map(([kind, color]) =>
            `<li style="--event-kind-color:${color}">${esc(kind)}</li>`).join("")}</ul>
          <button type="button" class="studio-action event-ig-fullscreen-btn event-dossier-fs-btn" data-dossier-open-fs aria-haspopup="dialog">
            ${cabinetIcon("network", 15)}<span>全屏缩放视图</span>
          </button>
        </div>
      </div>
      <div class="event-diagram">${eventReadingDiagram(graph, start.id)}</div>
      <div class="event-ig-compact-host event-dossier-compact-host" data-dossier-compact-host>${renderDossierCompactList(graph, start.id)}</div>
    </section>
    <section id="event-current-node" class="event-node-detail-panel" aria-label="节点详情">
      <h3>节点详情</h3>
      <div class="event-node-preview" aria-live="polite" aria-atomic="true">${renderEventNodePreview(graph, start)}</div>
    </section>
  </div>`;
}

function applyChangedNodesHighlight(root, graph, changedNodes) {
  if (!root || !changedNodes || !changedNodes.size) return;
  const isNodeChanged = (id, title) => changedNodes.has(String(id || "")) || (title && changedNodes.has(String(title)));
  for (const el of root.querySelectorAll("[data-node-id]")) {
    const id = el.dataset.nodeId;
    const node = graph?.byId?.get(id)?.node;
    if (isNodeChanged(id, node?.title)) {
      el.dataset.focusChanged = "true";
      el.classList.add("event-node-changed");
    }
  }
  for (const el of root.querySelectorAll("[data-compact-node]")) {
    const id = el.dataset.compactNode;
    const node = graph?.byId?.get(id)?.node;
    if (isNodeChanged(id, node?.title)) {
      el.dataset.focusChanged = "true";
      el.classList.add("event-node-changed");
      const head = el.querySelector(".event-ig-compact-head");
      if (head && !head.querySelector(".event-focus-changed-tag")) {
        head.insertAdjacentHTML("beforeend", '<span class="event-focus-changed-tag">刚更新</span>');
      }
    }
  }
}

function renderDossierStoryMarkup(graph, dossier, { changedSections = new Set() } = {}) {
  const collection = graph?.story_meta || {};
  const actors = Array.isArray(collection.actors) ? collection.actors.filter(actor => actor?.name) : [];
  const storyFields = [
    ["开场情景", collection.entry_scene, "entry_scene"],
    ["主控缺席时的走向", collection.absent_if_line, "absent_if_line"],
    ["自由度边界", collection.freedom_boundary, "freedom_boundary"],
    ["利害", collection.stakes, "stakes"],
    ["额外规则", collection.extra_rules, "extra_rules"],
  ].filter(([, value]) => value != null && String(value).trim());
  const isChanged = (...keys) => keys.some(k => k && changedSections.has(k));
  const prose = typeof dossier?.formal_markdown === "string" ? dossier.formal_markdown.trim() : "";
  const showProse = prose && (!storyFields.length || prose.length > 80);

  return `<div class="event-story-panel">
    ${graph?.tone ? `<p class="event-story-tone">${esc(graph.tone)}</p>` : ""}
    ${storyFields.length ? `<section class="event-story-group" aria-label="故事设定卡">
      <h3 class="event-story-group-title">故事卡</h3>
      <div class="event-story-grid">${storyFields.map(([name, value, key]) =>
        `<article class="event-text-card"${isChanged(name, key, "story_meta") ? ' data-focus-changed="true"' : ""}>
          <h4>${esc(name)}</h4>
          <p class="reading-copy">${esc(value)}</p>
        </article>`).join("")}</div>
    </section>` : ""}
    ${actors.length ? `<section class="event-story-group" aria-label="人物卡">
      <h3 class="event-story-group-title">人物卡</h3>
      <div class="event-story-grid">${actors.map(actor =>
        `<article class="event-text-card"${isChanged(actor.name, "actors") ? ' data-focus-changed="true"' : ""}>
          <h4>${esc(actor.name)}${actor.role ? ` <span class="quiet">${esc(actor.role)}</span>` : ""}</h4>
          ${eventDetails([["短期动机", actor.short_motive], ["长期动机", actor.long_motive],
            ["真实想法", actor.true_thought], ["缺席时", actor.absent_route]])}
        </article>`).join("")}</div>
    </section>` : ""}
    ${!storyFields.length && !actors.length && !showProse ? '<p class="empty">档案尚未记录故事与人物设定。</p>' : ""}
    ${showProse ? `<section class="event-story-group event-story-prose-section" aria-label="补充设定正文">
      <h3 class="event-story-group-title">补充设定正文</h3>
      <div class="event-story-prose reading-copy" data-event-story-prose></div>
    </section>` : ""}
    ${graph?.extract_notes ? `<details class="event-story-notes"><summary>来源说明</summary><p class="reading-copy">${esc(graph.extract_notes)}</p></details>` : ""}
  </div>`;
}

function renderEventSheetTabs(tabs, activeKey, { prefix = "event-sheet" } = {}) {
  const effectiveActive = tabs.some(t => t.key === activeKey) ? activeKey : tabs[0]?.key || "flow";
  const tabAttr = key => (key === "flow" ? 'data-event-tab="flow"'
    : key === "story" ? 'data-event-tab="story"'
    : key === "raw" ? 'data-event-tab="raw"'
    : key === "evolution" ? 'data-event-tab="evolution"'
    : `data-event-tab="${esc(key)}"`);
  return `<div class="event-sheet-tabs" role="tablist" aria-label="事件详卡分区">
    ${tabs.map(tab => {
      const selected = tab.key === effectiveActive;
      return `<button type="button" role="tab" id="${esc(prefix)}-tab-${esc(tab.key)}" class="event-sheet-tab" ${tabAttr(tab.key)}
        aria-selected="${selected ? "true" : "false"}" aria-controls="${esc(prefix)}-panel-${esc(tab.key)}" tabindex="${selected ? "0" : "-1"}">
        ${cabinetIcon(tab.icon || "branch", 15)}<span>${esc(tab.label)}</span></button>`;
    }).join("")}
  </div>`;
}

function renderEventSheetPanels(tabs, activeKey, { prefix = "event-sheet", initialHtml = {} } = {}) {
  const effectiveActive = tabs.some(t => t.key === activeKey) ? activeKey : tabs[0]?.key || "flow";
  return tabs.map(tab => {
    const selected = tab.key === effectiveActive;
    return `<div class="event-sheet-panel" role="tabpanel" id="${esc(prefix)}-panel-${esc(tab.key)}" data-event-panel="${esc(tab.key)}"
      aria-labelledby="${esc(prefix)}-tab-${esc(tab.key)}"${selected ? "" : " hidden"}>${initialHtml[tab.key] || ""}</div>`;
  }).join("");
}

function bindEventSheetTabs(root, signal, { tablistRoot = root, scrollHost = null, onSelect } = {}) {
  const tablist = tablistRoot?.querySelector(".event-sheet-tabs");
  if (!tablist) return null;
  const tabs = [...tablist.querySelectorAll("[data-event-tab]")];
  const panels = new Map(
    [...root.querySelectorAll("[data-event-panel]")].map(panel => [panel.dataset.eventPanel, panel]),
  );
  let activeKey = tabs.find(tab => tab.getAttribute("aria-selected") === "true")?.dataset.eventTab || tabs[0]?.dataset.eventTab || "flow";

  function activate(key, { focusTab = false, resetScroll = true } = {}) {
    if (!panels.has(key)) return;
    const changed = activeKey !== key;
    activeKey = key;
    for (const tab of tabs) {
      const selected = tab.dataset.eventTab === key;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      if (selected && focusTab) tab.focus({ preventScroll: true });
    }
    for (const [panelKey, panel] of panels) {
      panel.hidden = panelKey !== key;
    }
    if (changed && resetScroll && scrollHost) {
      scrollHost.scrollTop = 0;
    }
    onSelect?.(key, panels.get(key));
  }

  tablist.addEventListener("click", event => {
    const tab = event.target.closest("[data-event-tab]");
    if (!tab) return;
    activate(tab.dataset.eventTab);
  }, signal ? { signal } : undefined);

  tablist.addEventListener("keydown", event => {
    const tab = event.target.closest("[data-event-tab]");
    if (!tab || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const index = tabs.indexOf(tab);
    let next = index;
    if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
    else if (event.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = tabs.length - 1;
    activate(tabs[next].dataset.eventTab, { focusTab: true });
  }, signal ? { signal } : undefined);

  return {
    activate,
    current: () => activeKey,
    panel: key => panels.get(key),
  };
}

const installedEventGraphCache = new Map();
const INSTALLED_GRAPH_CACHE_MAX = 80;
let installedGraphRequestToken = 0;

const INSTALLED_NODE_META = {
  entry: { label: "起点", color: "var(--destiny-green)", tone: "entry" },
  scene: { label: "事件幕", color: "var(--destiny-blue)", tone: "scene" },
  checkpoint: { label: "检查点", color: "var(--destiny-gold)", tone: "checkpoint" },
  condition: { label: "条件节点", color: "var(--destiny-amber)", tone: "condition" },
  branch: { label: "分支节点", color: "var(--destiny-amber)", tone: "branch" },
  parallel: { label: "并行节点", color: "var(--destiny-blue)", tone: "parallel" },
  end: { label: "结局", color: "var(--destiny-violet)", tone: "end" },
  control_entry: { label: "触发入口", color: "var(--destiny-gold)", tone: "control" },
  control_branch: { label: "条件切换", color: "var(--destiny-amber)", tone: "control" },
  control_close: { label: "阶段收束", color: "var(--destiny-muted)", tone: "control" },
  control_flow: { label: "控制节点", color: "var(--destiny-muted)", tone: "control" },
};

const INSTALLED_EDGE_META = {
  advance: { label: "顺序推进", color: "var(--destiny-gold-line)", dash: "" },
  branch: { label: "条件分支", color: "var(--destiny-amber)", dash: "6 4" },
  loop_back: { label: "阶段回环", color: "var(--destiny-amber)", dash: "4 3" },
  parallel_fork: { label: "并行推进", color: "var(--destiny-blue)", dash: "6 4" },
  signal_emit: { label: "信号联动", color: "var(--destiny-blue)", dash: "3 3" },
  exit: { label: "阶段收束", color: "var(--destiny-green)", dash: "" },
};

function cacheInstalledGraph(refId, graph) {
  if (installedEventGraphCache.size >= INSTALLED_GRAPH_CACHE_MAX && !installedEventGraphCache.has(refId)) {
    const oldest = installedEventGraphCache.keys().next().value;
    if (oldest !== undefined) installedEventGraphCache.delete(oldest);
  }
  installedEventGraphCache.set(refId, graph);
}

async function fetchInstalledEventGraph(refId, signal) {
  if (!refId) return null;
  if (installedEventGraphCache.has(refId)) {
    return installedEventGraphCache.get(refId);
  }
  const result = await request("event-graph", { params: { refId }, signal });
  if (signal?.aborted) return null;
  const graph = result && typeof result.graph === "object" && result.graph && Array.isArray(result.graph.nodes)
    && result.graph.nodes.length >= 2
    ? result.graph
    : null;
  cacheInstalledGraph(refId, graph);
  return graph;
}

function cleanReadableEventText(raw) {
  return String(raw ?? "")
    .replace(/<!--\s*checkPoint\s*[:：]?\s*/gi, "")
    .replace(/<!--\s*/g, "")
    .replace(/\s*-->/g, "")
    .replace(/<\/?(?:event|checkPoint)\b[^>]*>/gi, "")
    .replace(/\{\{\s*user\s*\}\}|<user>/gi, "主角")
    .replace(/\r\n?/g, "\n")
    .trim();
}

function summarizeControlScript(rawText, index) {
  const text = String(rawText ?? "").trim();
  const strippedDelim = text
    .replace(/<%#[\s\S]*?%>/g, "")
    .replace(/<%[-_=]?\s*|\s*[-_]?%>/g, " ")
    .replace(/\/\/[^\n]*/g, "")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .trim();

  if (index === 0 && (/poem-workshop-meta/i.test(text) || /getMessageVar|stat_data/.test(text))) {
    const conds = extractControlConditionHints(text);
    return {
      roleKey: "control_entry",
      title: "事件触发入口与状态判定",
      summary: conds.length
        ? `读取当前存档进度并判定是否激活本事件（${conds[0]}）。`
        : "负责读取当前存档进度与前提条件，决定是否开启事件及进入对应阶段。",
      conditions: conds,
    };
  }

  if (!strippedDelim || /^[\s};()]+$/.test(strippedDelim)) {
    return {
      roleKey: "control_close",
      title: "阶段收束",
      summary: "当前分支或阶段剧情段落结束，收束返回主控流转。",
      conditions: [],
    };
  }

  const conds = extractControlConditionHints(text);
  const stageMatch = text.match(/(?:阶段|stage|phase|_phase)\s*(?:===?|!==?)\s*['"]([^'"]{1,48})['"]/i)
    || text.match(/getMessageVar\(\s*['"][^'"]*阶段[^'"]*['"][^)]*\)\s*===?\s*['"]([^'"]{1,48})['"]/i);
  const isPureElse = /\}\s*else\s*\{/.test(strippedDelim) && !/\belse\s+if\b/.test(strippedDelim);

  if (stageMatch) {
    const stageVal = stageMatch[1].trim();
    return {
      roleKey: "control_branch",
      title: `切换至阶段：${stageVal}`,
      summary: `当存档进度满足「${stageVal}」阶段条件时，衔接至下一幕剧情。`,
      conditions: conds.length ? conds : [`当前阶段为「${stageVal}」`],
    };
  }
  if (isPureElse) {
    return {
      roleKey: "control_branch",
      title: "其余分支走向",
      summary: "当前置条件未命中时，转入此条备用分支剧情。",
      conditions: conds.length ? conds : ["不满足上一条条件时进入此分支"],
    };
  }
  if (/\bif\s*\(/.test(strippedDelim)) {
    const label = conds[0] ? `条件判断：${conds[0]}` : "条件判断与阶段切换";
    return {
      roleKey: "control_branch",
      title: label,
      summary: conds.length
        ? `根据存档状态判断是否激活下一幕：${conds.join("；")}。`
        : "根据存档中的事件变量与前置条件，决定是否激活下一幕剧情。",
      conditions: conds,
    };
  }
  return {
    roleKey: "control_flow",
    title: `流程衔接 #${index + 1}`,
    summary: "负责维护事件内部状态变量，衔接前后阶段剧情。",
    conditions: conds,
  };
}

function extractControlConditionHints(rawText) {
  const text = String(rawText ?? "");
  const hints = [];
  const push = value => {
    const clean = String(value || "").replace(/\s+/g, " ").trim();
    if (clean && !hints.includes(clean)) hints.push(clean);
  };

  for (const match of text.matchAll(/getMessageVar\(\s*['"]([^'"]+)['"][^)]*\)\s*(===?|!==?|>=|<=|>|<)\s*(['"][^'"]+['"]|\d+|true|false)/gi)) {
    const pathLabel = match[1].replace(/^stat_data\./, "");
    const opMap = { "==": "为", "===": "为", "!=": "不为", "!==": "不为", ">=": "不少于", "<=": "不超过", ">": "大于", "<": "小于" };
    const val = match[3].replace(/^['"]|['"]$/g, "");
    push(`${pathLabel} ${opMap[match[2]] || match[2]} ${val}`);
  }
  for (const match of text.matchAll(/\b(?:stage|phase|_phase)\s*(===?|!==?)\s*['"]([^'"]{1,48})['"]/gi)) {
    const opText = match[1].startsWith("!") ? "不为" : "为";
    push(`当前阶段${opText}「${match[2]}」`);
  }
  for (const match of text.matchAll(/\bif\s*\(\s*(!?\s*[a-zA-Z_][\w]{1,28})\s*\)/g)) {
    const expr = match[1].replace(/\s+/g, "");
    if (/^(?:true|false|null|undefined)$/i.test(expr)) continue;
    push(expr.startsWith("!") ? `尚未满足状态「${expr.slice(1)}」` : `已满足状态「${expr}」`);
  }
  for (const match of text.matchAll(/(?:location|_loc)\.includes\(\s*['"]([^'"]{1,24})['"]\s*\)/gi)) {
    push(`当前地点位于「${match[1]}」`);
  }
  return hints.slice(0, 4);
}

function formatReadableCondition(cond) {
  if (!cond) return "";
  if (typeof cond === "string") return cleanReadableEventText(cond);
  if (typeof cond === "object") {
    if (cond.not) return `不满足：${formatReadableCondition(cond.not)}`;
    if (Array.isArray(cond.conditions)) {
      const joiner = String(cond.logic || "AND").toUpperCase() === "OR" ? " 或 " : " 且 ";
      return cond.conditions.map(formatReadableCondition).filter(Boolean).join(joiner);
    }
    return gateDescription(cond);
  }
  return "";
}

function extractNodeStoryDetails(node, index, item) {
  const raw = String(node.text || "");
  const checkpoints = [];
  for (const match of raw.matchAll(/<!--\s*checkPoint\s*[:：]?\s*([\s\S]*?)-->/gi)) {
    const line = cleanReadableEventText(match[1]).replace(/\s+/g, " ").trim();
    if (line && !checkpoints.includes(line)) checkpoints.push(line);
  }

  const cleanedBody = raw
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(/<%#[\s\S]*?%>/g, "")
    .replace(/<%[-_=]?([\s\S]*?)[-_=]?%>/g, (_, inner) => {
      const choices = [...String(inner).matchAll(/['"]([\u4e00-\u9fff][^'"]{0,18})['"]/g)].map(m => m[1]);
      return choices.length ? choices.join(" / ") : "";
    })
    .replace(/<\/?(?:event|checkPoint)\b[^>]*>/gi, "")
    .replace(/\{\{\s*user\s*\}\}|<user>/gi, "主角")
    .replace(/\r\n?/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();

  // Derive a clear title without raw comment markers, half-cut sentences, or duplicated generic headers.
  const rawTitle = String(node.title || "").trim();
  let title = cleanReadableEventText(rawTitle)
    .replace(/^[-*#\s]+/, "")
    .replace(/[：:]\s*$/, "")
    .trim();

  if (/^<!--\s*checkPoint/i.test(rawTitle) && checkpoints.length) {
    title = checkpoints[0].replace(/[：:]\s*$/, "").trim();
  } else if (/^<!--/.test(rawTitle)) {
    // Non-checkpoint HTML comments are usually author meta-notes; prefer the first real story line instead.
    const realFirstLine = cleanedBody
      .split("\n")
      .map(line => line.trim())
      .find(line => line.length >= 2);
    if (realFirstLine) {
      const sentenceEnd = realFirstLine.slice(0, 32).search(/[。！？]/);
      title = sentenceEnd >= 6
        ? realFirstLine.slice(0, sentenceEnd).trim()
        : (realFirstLine.length > 26 ? `${realFirstLine.slice(0, 25)}…` : realFirstLine);
    }
  }

  const stageLine = cleanedBody.match(/(?:^|\n)\s*阶段\s*[:：]\s*([^\n]{1,40})/);
  const nameLine = cleanedBody.match(/(?:^|\n)\s*名称\s*[:：]\s*([^\n]{1,40})/);
  if (nameLine && stageLine) {
    const namePart = nameLine[1].trim().replace(/[：:]$/, "");
    const stagePart = stageLine[1].trim().replace(/[：:]$/, "");
    if (namePart && stagePart) {
      title = `${namePart} · ${stagePart}`;
    }
  } else if (/^名称\s*[:：]/.test(title)) {
    title = title.replace(/^名称\s*[:：]\s*/, "").trim();
  } else if (rawTitle.length >= 34 && cleanedBody.startsWith(title) && cleanedBody.length > title.length) {
    // Prefer a complete opening clause instead of a mid-word 36-char slice.
    const sentenceEnd = cleanedBody.slice(0, 42).search(/[。！？\n]/);
    if (sentenceEnd >= 6) {
      title = cleanedBody.slice(0, sentenceEnd).trim();
    }
  }

  if (!title || title.length < 2) {
    title = checkpoints[0] || `事件幕 #${index + 1}`;
  } else if (/^\[[^\]]{2,10}\]$/.test(title)) {
    const bracketTitle = title.slice(1, -1).trim();
    const firstSentence = cleanedBody
      .split("\n")
      .map(line => line.trim())
      .find(line => line.length >= 4 && !line.startsWith("[") && !line.startsWith("【"));
    title = firstSentence
      ? `${bracketTitle} · ${firstSentence.slice(0, 14)}${firstSentence.length > 14 ? "…" : ""}`
      : bracketTitle;
  }

  // Match known actors and places from the event facets plus explicit scene location cues.
  const searchPool = `${title}\n${cleanedBody}\n${checkpoints.join("\n")}`;
  const characters = (Array.isArray(item?.characters) ? item.characters : [])
    .filter(name => name && name.length >= 2 && searchPool.includes(name));
  const locations = (Array.isArray(item?.locations) ? item.locations : [])
    .filter(place => place && place.length >= 2 && searchPool.includes(place));
  const explicitLoc = cleanedBody.match(/(?:^|\n)\s*(?:地点|场景|位置)\s*[:：]\s*([^\n，。；;]{2,20})/);
  if (explicitLoc) {
    const loc = explicitLoc[1].trim();
    if (loc && !locations.includes(loc)) locations.unshift(loc);
  }

  // Remove redundant leading title line from body preview if repeated verbatim.
  const bodyLines = cleanedBody.split("\n").map(line => line.trim()).filter(Boolean);
  if (bodyLines.length > 1 && bodyLines[0].replace(/[：:]$/, "") === title) {
    bodyLines.shift();
  }
  const readableBody = bodyLines.join("\n");

  const ownConditions = [];
  const condStr = formatReadableCondition(node.condition);
  if (condStr) ownConditions.push(condStr);

  return {
    title,
    checkpoints,
    characters: [...new Set(characters)],
    locations: [...new Set(locations)],
    body: readableBody,
    ownConditions,
  };
}

function prepareInstalledEventGraph(rawGraph, item) {
  const normalized = dossierEventGraph(rawGraph);
  if (!normalized || normalized.nodes.length < 2) return null;

  const incoming = new Map(normalized.nodes.map(node => [node.id, []]));
  for (const edge of normalized.edges) {
    incoming.get(edge.to)?.push(edge);
  }

  const enrichedNodes = normalized.nodes.map((node, index) => {
    const isControl = Boolean(node.readonly || node.kind === "opaque_block");
    if (isControl) {
      const ctrl = summarizeControlScript(node.text, index);
      const meta = INSTALLED_NODE_META[ctrl.roleKey] || INSTALLED_NODE_META.control_flow;
      return {
        ...node,
        _index: index,
        _seq: index + 1,
        _isControl: true,
        _typeLabel: meta.label,
        _typeColor: meta.color,
        _typeTone: meta.tone,
        _displayTitle: ctrl.title,
        _summary: ctrl.summary,
        _body: "",
        _rawSnippet: String(node.text || "").trim(),
        _checkpoints: [],
        _characters: [],
        _locations: [],
        _conditions: ctrl.conditions,
      };
    }

    const meta = INSTALLED_NODE_META[node.kind] || INSTALLED_NODE_META.scene;
    const story = extractNodeStoryDetails(node, index, item);
    return {
      ...node,
      _index: index,
      _seq: index + 1,
      _isControl: false,
      _typeLabel: meta.label,
      _typeColor: meta.color,
      _typeTone: meta.tone,
      _displayTitle: story.title,
      _summary: story.body ? story.body.slice(0, 140) : (cleanReadableEventText(node.fact || node.outcome || node.cue) || ""),
      _body: story.body,
      _rawSnippet: String(node.text || "").trim(),
      _checkpoints: story.checkpoints,
      _characters: story.characters,
      _locations: story.locations,
      _conditions: story.ownConditions,
    };
  });

  const nodeById = new Map(enrichedNodes.map(node => [node.id, node]));

  // Inherit readable trigger hints from an immediately preceding control node so story nodes show how they activate.
  for (const node of enrichedNodes) {
    if (node._isControl) continue;
    const prevEdges = incoming.get(node.id) || [];
    for (const edge of prevEdges) {
      const prevNode = nodeById.get(edge.from);
      if (prevNode && prevNode._isControl && prevNode._conditions.length) {
        for (const hint of prevNode._conditions) {
          if (!node._conditions.includes(hint)) node._conditions.push(hint);
        }
      }
    }
  }

  const storyNodes = enrichedNodes.filter(node => !node._isControl);
  const controlNodes = enrichedNodes.filter(node => node._isControl);

  const incomingByNode = new Map(enrichedNodes.map(node => [node.id, []]));
  const outgoingByNode = new Map(enrichedNodes.map(node => [node.id, []]));
  for (const edge of normalized.edges) {
    outgoingByNode.get(edge.from)?.push(edge);
    incomingByNode.get(edge.to)?.push(edge);
  }

  const defaultSelected = enrichedNodes.find(node => !node._isControl && node.kind === "entry")
    || enrichedNodes.find(node => !node._isControl)
    || enrichedNodes[0];

  return {
    raw: normalized,
    nodes: enrichedNodes,
    edges: normalized.edges,
    nodeById,
    incomingByNode,
    outgoingByNode,
    storyCount: storyNodes.length,
    controlCount: controlNodes.length,
    hasFilterToggle: storyNodes.length >= 2 && controlNodes.length >= 1,
    defaultSelectedId: defaultSelected?.id || enrichedNodes[0].id,
  };
}

function buildFilteredGraphView(model, mode) {
  if (mode !== "story" || !model.hasFilterToggle) {
    return {
      nodes: model.nodes,
      edges: model.edges,
      nodeById: model.nodeById,
      incomingByNode: model.incomingByNode,
      outgoingByNode: model.outgoingByNode,
    };
  }
  // Collapse control nodes between story nodes into readable transition labels on direct edges.
  const storyNodes = model.nodes.filter(node => !node._isControl);
  const storySet = new Set(storyNodes.map(node => node.id));
  const collapsedEdges = [];
  const seenPairs = new Set();

  for (const start of storyNodes) {
    const queue = [{ id: start.id, hints: [], kind: "advance" }];
    const visitedCtrl = new Set();
    while (queue.length) {
      const current = queue.shift();
      for (const edge of model.outgoingByNode.get(current.id) || []) {
        const nextNode = model.nodeById.get(edge.to);
        if (!nextNode) continue;
        const nextKind = edge.kind && edge.kind !== "advance" ? edge.kind : current.kind;
        if (storySet.has(nextNode.id)) {
          const pairKey = `${start.id}->${nextNode.id}`;
          if (!seenPairs.has(pairKey) && start.id !== nextNode.id) {
            seenPairs.add(pairKey);
            const label = current.hints[0] || (edge.label && !/^(?:顺序流|控制引导)$/.test(edge.label) ? edge.label : "");
            collapsedEdges.push({
              id: `story_${collapsedEdges.length + 1}`,
              from: start.id,
              to: nextNode.id,
              kind: nextKind,
              label,
            });
          }
        } else if (!visitedCtrl.has(nextNode.id)) {
          visitedCtrl.add(nextNode.id);
          const nextHints = [...current.hints];
          if (nextNode._conditions.length) nextHints.push(nextNode._conditions[0]);
          queue.push({ id: nextNode.id, hints: nextHints, kind: nextKind });
        }
      }
    }
  }

  const nodeById = new Map(storyNodes.map(node => [node.id, node]));
  const incomingByNode = new Map(storyNodes.map(node => [node.id, []]));
  const outgoingByNode = new Map(storyNodes.map(node => [node.id, []]));
  for (const edge of collapsedEdges) {
    outgoingByNode.get(edge.from)?.push(edge);
    incomingByNode.get(edge.to)?.push(edge);
  }
  return { nodes: storyNodes, edges: collapsedEdges, nodeById, incomingByNode, outgoingByNode };
}

function wrapSvgTextLines(text, maxUnits = 13.5, maxLines = 2) {
  const chars = [...String(text || "").replace(/\s+/g, " ").trim()];
  if (!chars.length) return [""];
  const unitOf = ch => (/[\u0000-\u00ff]/.test(ch) ? 0.56 : 1);
  const lines = [];
  let line = "";
  let units = 0;

  for (let i = 0; i < chars.length; i++) {
    const ch = chars[i];
    const w = unitOf(ch);
    if (units + w > maxUnits && line) {
      if (lines.length === maxLines - 1) {
        let trimmed = line;
        let used = units;
        while (trimmed.length > 1 && used + 0.9 > maxUnits) {
          const last = [...trimmed].pop();
          trimmed = [...trimmed].slice(0, -1).join("");
          used -= unitOf(last);
        }
        lines.push(`${trimmed.trimEnd()}…`);
        return lines;
      }
      lines.push(line.trimEnd());
      line = ch === " " ? "" : ch;
      units = ch === " " ? 0 : w;
    } else {
      line += ch;
      units += w;
    }
  }
  if (line) lines.push(line.trimEnd());
  return lines.slice(0, maxLines);
}

function readableEdgeLabel(edge) {
  const custom = cleanReadableEventText(edge?.label || "");
  if (custom && !/^(?:顺序流|控制引导)$/.test(custom)) return custom;
  const meta = INSTALLED_EDGE_META[edge?.kind] || INSTALLED_EDGE_META.advance;
  return edge?.kind && edge.kind !== "advance" ? meta.label : "";
}

function computeInstalledGraphLayout(view) {
  const { nodes, edges, incomingByNode, outgoingByNode } = view;
  const cardW = 220;
  const storyH = 78;
  const ctrlH = 60;
  const nodeSize = node => ({ w: cardW, h: node._isControl ? ctrlH : storyH });

  // Detect whether the graph is a simple linear chain (common in multi-phase tavern events).
  const isLinearChain = nodes.length >= 2
    && edges.every(edge => edge.from !== edge.to && edge.kind !== "loop_back")
    && nodes.every(node => (incomingByNode.get(node.id)?.length || 0) <= 1 && (outgoingByNode.get(node.id)?.length || 0) <= 1);

  const positions = new Map();
  let layoutMode = "dag";
  let width = 640;
  let height = 220;

  if (isLinearChain) {
    // Walk connected components in chain order so serpentine S-flow never crosses cards.
    const visited = new Set();
    const ordered = [];
    const starts = nodes.filter(node => (incomingByNode.get(node.id)?.length || 0) === 0);
    for (const start of [...starts, ...nodes]) {
      let cur = start;
      while (cur && !visited.has(cur.id)) {
        visited.add(cur.id);
        ordered.push(cur);
        const nextEdge = (outgoingByNode.get(cur.id) || [])[0];
        cur = nextEdge ? view.nodeById.get(nextEdge.to) : null;
      }
    }

    layoutMode = "serpentine";
    const cols = ordered.length <= 4 ? ordered.length : ordered.length <= 6 ? 3 : 4;
    const gapX = 52;
    const gapY = 56;
    const padX = 28;
    const padY = 26;
    const stepX = cardW + gapX;
    const stepY = storyH + gapY;

    ordered.forEach((node, idx) => {
      const row = Math.floor(idx / cols);
      const colInRow = idx % cols;
      const col = row % 2 === 0 ? colInRow : cols - 1 - colInRow;
      const size = nodeSize(node);
      const x = padX + col * stepX;
      const y = padY + row * stepY + Math.round((storyH - size.h) / 2);
      positions.set(node.id, { x, y, w: size.w, h: size.h, row, col, slotY: padY + row * stepY });
    });

    const rows = Math.ceil(ordered.length / cols);
    width = padX * 2 + (cols - 1) * stepX + cardW;
    height = padY * 2 + (rows - 1) * stepY + storyH;
    return { layoutMode, positions, width, height, ordered };
  }

  // Layered DAG layout with back-edge detection and barycenter ordering.
  const backEdges = new Set();
  const state = new Map(); // 0=unvisited, 1=visiting, 2=done
  function dfs(id) {
    state.set(id, 1);
    for (const edge of outgoingByNode.get(id) || []) {
      if (edge.kind === "loop_back" || edge.from === edge.to || state.get(edge.to) === 1) {
        backEdges.add(edge.id);
      } else if (!state.get(edge.to)) {
        dfs(edge.to);
      }
    }
    state.set(id, 2);
  }
  for (const node of nodes) {
    if (!state.get(node.id)) dfs(node.id);
  }

  const forwardIncoming = new Map(nodes.map(node => [node.id, []]));
  const forwardOutgoing = new Map(nodes.map(node => [node.id, []]));
  for (const edge of edges) {
    if (backEdges.has(edge.id)) continue;
    forwardOutgoing.get(edge.from)?.push(edge.to);
    forwardIncoming.get(edge.to)?.push(edge.from);
  }

  const layerOf = new Map();
  function computeLayer(id, trail = new Set()) {
    if (layerOf.has(id)) return layerOf.get(id);
    if (trail.has(id)) return 0;
    trail.add(id);
    const preds = forwardIncoming.get(id) || [];
    const level = preds.length ? Math.max(...preds.map(pid => computeLayer(pid, trail) + 1)) : 0;
    trail.delete(id);
    layerOf.set(id, level);
    return level;
  }
  for (const node of nodes) computeLayer(node.id);

  const layers = [];
  for (const node of nodes) {
    const lv = layerOf.get(node.id) || 0;
    if (!layers[lv]) layers[lv] = [];
    layers[lv].push(node);
  }

  // Barycenter sort within each layer to minimize edge crossings.
  const rankInLayer = new Map();
  layers.forEach((group, lv) => {
    if (!group) return;
    if (lv > 0) {
      group.sort((a, b) => {
        const score = node => {
          const preds = (forwardIncoming.get(node.id) || []).map(pid => rankInLayer.get(pid)).filter(v => v != null);
          return preds.length ? preds.reduce((sum, v) => sum + v, 0) / preds.length : node._index;
        };
        return score(a) - score(b) || a._index - b._index;
      });
    }
    group.forEach((node, idx) => rankInLayer.set(node.id, idx));
  });

  const maxLayerCount = Math.max(1, ...layers.map(group => (group ? group.length : 0)));
  const gapX = 66;
  const gapY = 34;
  const padX = 28;
  const padTop = backEdges.size ? 64 : 28;
  const padBottom = 28;
  const stepX = cardW + gapX;
  const stepY = storyH + gapY;
  const totalContentH = (maxLayerCount - 1) * stepY + storyH;

  const ordered = [];
  layers.forEach((group, col) => {
    if (!group || !group.length) return;
    const colHeight = (group.length - 1) * stepY + storyH;
    const startY = padTop + Math.round((totalContentH - colHeight) / 2);
    group.forEach((node, row) => {
      const size = nodeSize(node);
      const x = padX + col * stepX;
      const y = startY + row * stepY + Math.round((storyH - size.h) / 2);
      positions.set(node.id, { x, y, w: size.w, h: size.h, row, col });
      ordered.push(node);
    });
  });

  width = padX * 2 + Math.max(0, layers.length - 1) * stepX + cardW;
  height = padTop + padBottom + totalContentH;
  return { layoutMode, positions, width, height, ordered, backEdges };
}

function buildInstalledEdgePath(fromPos, toPos, edge, layout) {
  const isLoop = edge.kind === "loop_back" || edge.from === edge.to || layout.backEdges?.has(edge.id);
  if (edge.from === edge.to) {
    const sx = fromPos.x + fromPos.w * 0.72;
    const tx = fromPos.x + fromPos.w * 0.28;
    const top = fromPos.y - 54;
    return {
      d: `M ${sx} ${fromPos.y} C ${sx + 26} ${top}, ${tx - 26} ${top}, ${tx} ${fromPos.y - 3}`,
      labelX: fromPos.x + fromPos.w / 2,
      labelY: top + 12,
      isLoop: true,
    };
  }
  if (isLoop) {
    const sx = fromPos.x + fromPos.w * 0.5;
    const tx = toPos.x + toPos.w * 0.5;
    const archY = Math.min(fromPos.y, toPos.y) - 44;
    return {
      d: `M ${sx} ${fromPos.y} C ${sx} ${archY}, ${tx} ${archY}, ${tx} ${toPos.y - 4}`,
      labelX: (sx + tx) / 2,
      labelY: archY + 8,
      isLoop: true,
    };
  }

  // Serpentine vertical drop between rows.
  if (layout.layoutMode === "serpentine" && fromPos.col === toPos.col && toPos.row > fromPos.row) {
    const x = fromPos.x + fromPos.w / 2;
    const sy = fromPos.y + fromPos.h;
    const ty = toPos.y - 4;
    return {
      d: `M ${x} ${sy} L ${x} ${ty}`,
      labelX: x,
      labelY: (sy + ty) / 2,
      isLoop: false,
    };
  }

  // Horizontal same-row connection (left-to-right or right-to-left in serpentine odd rows).
  const sameRow = Math.abs((fromPos.y + fromPos.h / 2) - (toPos.y + toPos.h / 2)) <= 12;
  if (sameRow) {
    const forward = toPos.x > fromPos.x;
    const sx = forward ? fromPos.x + fromPos.w : fromPos.x;
    const tx = forward ? toPos.x - 4 : toPos.x + toPos.w + 4;
    const y = fromPos.y + fromPos.h / 2;
    return {
      d: `M ${sx} ${y} L ${tx} ${y}`,
      labelX: (sx + tx) / 2,
      labelY: y - 13,
      isLoop: false,
    };
  }

  // General smooth horizontal Bezier curve between DAG layers.
  const forward = toPos.x >= fromPos.x;
  const sx = forward ? fromPos.x + fromPos.w : fromPos.x;
  const tx = forward ? toPos.x - 4 : toPos.x + toPos.w + 4;
  const sy = fromPos.y + fromPos.h / 2;
  const ty = toPos.y + toPos.h / 2;
  const mid = (sx + tx) / 2;
  return {
    d: `M ${sx} ${sy} C ${mid} ${sy}, ${mid} ${ty}, ${tx} ${ty}`,
    labelX: mid,
    labelY: sy * 0.3 + ty * 0.7 - 10,
    isLoop: false,
  };
}

function renderInstalledGraphSvg(view, layout, { selectedId, markerPrefix, fitInline = false, changedNodes = null }) {
  const { positions, width, height } = layout;
  const arrowId = `${markerPrefix}-arrow`;
  const arrowActiveId = `${markerPrefix}-arrow-active`;
  const edgeSvg = [];
  const edgeLabelSvg = [];

  for (const edge of view.edges) {
    const fromPos = positions.get(edge.from);
    const toPos = positions.get(edge.to);
    if (!fromPos || !toPos) continue;
    const meta = INSTALLED_EDGE_META[edge.kind] || INSTALLED_EDGE_META.advance;
    const active = selectedId && (edge.from === selectedId || edge.to === selectedId);
    const route = buildInstalledEdgePath(fromPos, toPos, edge, layout);
    const label = readableEdgeLabel(edge);
    const tip = `${view.nodeById.get(edge.from)?._displayTitle || edge.from} → ${view.nodeById.get(edge.to)?._displayTitle || edge.to}${label ? ` · ${label}` : ""}`;
    edgeSvg.push(`<path class="event-ig-edge" data-edge-id="${esc(edge.id)}" data-from="${esc(edge.from)}" data-to="${esc(edge.to)}"
      data-kind="${esc(edge.kind || "advance")}" data-active="${active ? "true" : "false"}"
      d="${route.d}" style="--ig-edge-color:${meta.color}"${meta.dash ? ` stroke-dasharray="${meta.dash}"` : ""}
      marker-end="url(#${active ? arrowActiveId : arrowId})"><title>${esc(tip)}</title></path>`);

    if (label) {
      const shortLabel = [...label].length > 12 ? `${[...label].slice(0, 11).join("")}…` : label;
      const pillW = Math.min(148, Math.max(54, shortLabel.length * 10 + 18));
      edgeLabelSvg.push(`<g class="event-ig-edge-pill" data-active="${active ? "true" : "false"}" transform="translate(${Math.round(route.labelX - pillW / 2)} ${Math.round(route.labelY - 10)})">
        <rect width="${pillW}" height="20" rx="10"/>
        <text x="${pillW / 2}" y="13.5" text-anchor="middle">${esc(shortLabel)}</text>
      </g>`);
    }
  }

  const nodeSvg = view.nodes.map(node => {
    const pos = positions.get(node.id);
    if (!pos) return "";
    const selected = node.id === selectedId;
    const changed = Boolean(changedNodes && changedNodes.size && (changedNodes.has(node.id) || changedNodes.has(node._displayTitle)));
    const outCount = (view.outgoingByNode.get(node.id) || []).length;
    const seqText = String(node._seq).padStart(2, "0");
    const lines = node._isControl
      ? wrapSvgTextLines(node._displayTitle, 14.5, 1)
      : wrapSvgTextLines(node._displayTitle, 13.5, 2);
    const titleSvg = node._isControl
      ? `<text class="event-ig-node-title is-control" x="14" y="42">${esc(lines[0])}</text>`
      : lines.length === 1
        ? `<text class="event-ig-node-title" x="14" y="51">${esc(lines[0])}</text>`
        : `<text class="event-ig-node-title" x="14" y="44">${esc(lines[0])}<tspan x="14" dy="18">${esc(lines[1])}</tspan></text>`;

    return `<g class="event-ig-node${changed ? " event-node-changed" : ""}" data-graph-node="${esc(node.id)}" role="button" tabindex="0"
      transform="translate(${pos.x} ${pos.y})"
      data-control="${node._isControl ? "true" : "false"}"
      data-tone="${esc(node._typeTone)}"
      data-selected="${selected ? "true" : "false"}"
      ${changed ? 'data-focus-changed="true"' : ""}
      aria-pressed="${selected ? "true" : "false"}"
      aria-label="${esc(`第 ${node._seq} 节点 · ${node._typeLabel} · ${node._displayTitle}`)}">
      <title>${esc(`#${seqText} [${node._typeLabel}] ${node._displayTitle}`)}</title>
      <rect class="event-ig-node-halo" x="-4" y="-4" width="${pos.w + 8}" height="${pos.h + 8}" rx="13"/>
      <rect class="event-ig-node-bg" width="${pos.w}" height="${pos.h}" rx="10" style="--ig-node-accent:${node._typeColor}"/>
      <rect class="event-ig-seq-pill" x="12" y="10" width="24" height="16" rx="8"/>
      <text class="event-ig-seq-text" x="24" y="21.5" text-anchor="middle">${esc(seqText)}</text>
      <circle class="event-ig-kind-dot" cx="46" cy="18" r="3.6" style="fill:${node._typeColor}"/>
      <text class="event-ig-kind-text" x="54" y="21.5">${esc(node._typeLabel)}</text>
      ${outCount >= 2 ? `<rect class="event-ig-branch-pill" x="${pos.w - 50}" y="10" width="38" height="16" rx="8"/><text class="event-ig-branch-text" x="${pos.w - 31}" y="21.5" text-anchor="middle">${outCount} 分支</text>` : ""}
      ${titleSvg}
    </g>`;
  }).join("");

  const fitClass = fitInline && width <= 1220 ? " is-fit-inline" : "";
  return `<svg class="event-ig-svg${fitClass}" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="group" aria-label="事件脉络图节点">
    <defs>
      <marker id="${esc(arrowId)}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
        <path d="M 1 1.5 L 9 5 L 1 8.5 z" class="event-ig-arrow"/>
      </marker>
      <marker id="${esc(arrowActiveId)}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M 1 1.5 L 9 5 L 1 8.5 z" class="event-ig-arrow is-active"/>
      </marker>
    </defs>
    <g class="event-ig-edges">${edgeSvg.join("")}</g>
    <g class="event-ig-edge-labels">${edgeLabelSvg.join("")}</g>
    <g class="event-ig-nodes">${nodeSvg}</g>
  </svg>`;
}

function renderInstalledNodeDetailHtml(model, view, node, { compact = false } = {}) {
  if (!node) return '<p class="quiet">点击上方任意节点查看详细内容与前后衔接。</p>';
  const incoming = view.incomingByNode.get(node.id) || [];
  const outgoing = view.outgoingByNode.get(node.id) || [];
  const seqLabel = `第 ${node._seq} / ${model.nodes.length} 节点`;
  const bodyText = node._body || "";
  const previewLimit = compact ? 260 : 420;
  const isLongBody = bodyText.length > previewLimit;
  const bodyPreview = isLongBody ? `${bodyText.slice(0, previewLimit).trimEnd()}…` : bodyText;

  const renderJumpList = (edges, direction) => {
    if (!edges.length) return "";
    const heading = direction === "in" ? "前置阶段" : "后续分支";
    const glyph = direction === "in" ? "back" : "forward";
    const buttons = edges.map(edge => {
      const targetId = direction === "in" ? edge.from : edge.to;
      const target = view.nodeById.get(targetId) || model.nodeById.get(targetId);
      if (!target) return "";
      const tag = readableEdgeLabel(edge);
      const seq = String(target._seq).padStart(2, "0");
      return `<button type="button" class="studio-action event-ig-jump-btn" data-graph-select="${esc(target.id)}"
        aria-label="${esc(`跳转到${heading}：第 ${target._seq} 节点 ${target._displayTitle}`)}">
        ${cabinetIcon(glyph, 14)}
        <span class="event-ig-jump-seq">#${esc(seq)}</span>
        <span class="event-ig-jump-name">${esc(target._displayTitle)}</span>
        ${tag ? `<span class="event-ig-jump-tag">${esc(tag)}</span>` : ""}
      </button>`;
    }).filter(Boolean).join("");
    if (!buttons) return "";
    return `<div class="event-ig-nav-group">
      <span class="event-ig-nav-label">${heading}</span>
      <div class="event-ig-nav-buttons">${buttons}</div>
    </div>`;
  };

  return `<article class="event-ig-detail-card${compact ? " is-compact" : ""}" data-node-id="${esc(node.id)}" data-control="${node._isControl ? "true" : "false"}">
    ${compact ? "" : `<header class="event-ig-detail-head">
      <div class="event-ig-detail-title-row">
        <span class="event-ig-detail-seq">${esc(seqLabel)}</span>
        <span class="event-ig-type-badge" style="--ig-node-accent:${node._typeColor}">${esc(node._typeLabel)}</span>
      </div>
      <h4 tabindex="-1">${esc(node._displayTitle)}</h4>
    </header>`}
    ${node._characters.length || node._locations.length ? `<div class="event-ig-detail-facets">
      ${node._characters.length ? `<div class="event-ig-facet">${cabinetIcon("users", 14)}<span>关键人物</span><ul>${node._characters.map(c => `<li>${esc(c)}</li>`).join("")}</ul></div>` : ""}
      ${node._locations.length ? `<div class="event-ig-facet">${cabinetIcon("compass", 14)}<span>关键地点</span><ul>${node._locations.map(loc => `<li>${esc(loc)}</li>`).join("")}</ul></div>` : ""}
    </div>` : ""}
    ${node._conditions.length ? `<div class="event-ig-detail-block">
      <h5>触发与切换条件</h5>
      <ul class="event-ig-cond-list">${node._conditions.map(c => `<li>${esc(c)}</li>`).join("")}</ul>
    </div>` : ""}
    ${node._checkpoints.length ? `<div class="event-ig-detail-block">
      <h5>本幕关键检查点</h5>
      <ul class="event-ig-cp-list">${node._checkpoints.map(cp => `<li>${esc(cp)}</li>`).join("")}</ul>
    </div>` : ""}
    ${node._isControl
      ? `<div class="event-ig-detail-block">
          <h5>节点说明</h5>
          <p class="event-ig-detail-copy">${esc(node._summary)}</p>
          ${node._rawSnippet ? `<details class="event-ig-snippet-fold"><summary>查看此段控制原文</summary><pre class="event-ig-snippet-code"><code>${esc(node._rawSnippet)}</code></pre></details>` : ""}
        </div>`
      : bodyPreview
        ? `<div class="event-ig-detail-block">
            <h5>摘要正文</h5>
            <p class="event-ig-detail-copy">${esc(bodyPreview)}</p>
            ${isLongBody ? `<details class="event-ig-snippet-fold"><summary>展开本节点完整正文</summary><p class="event-ig-detail-copy is-full">${esc(bodyText)}</p></details>` : ""}
          </div>`
        : ""}
    ${incoming.length || outgoing.length ? `<div class="event-ig-detail-nav">
      ${renderJumpList(incoming, "in")}
      ${renderJumpList(outgoing, "out")}
    </div>` : ""}
  </article>`;
}

function renderInstalledCompactListHtml(model, view, selectedId, changedNodes = null) {
  return `<ol class="event-ig-compact-list" aria-label="事件脉络节点清单">${view.nodes.map(node => {
    const selected = node.id === selectedId;
    const changed = Boolean(changedNodes && changedNodes.size && (changedNodes.has(node.id) || changedNodes.has(node._displayTitle)));
    const seq = String(node._seq).padStart(2, "0");
    const outgoing = view.outgoingByNode.get(node.id) || [];
    const nextTargets = outgoing.map(edge => {
      const target = view.nodeById.get(edge.to) || model.nodeById.get(edge.to);
      if (!target) return "";
      const tag = readableEdgeLabel(edge);
      const tSeq = String(target._seq).padStart(2, "0");
      return `<span class="event-ig-compact-next">→ #${esc(tSeq)} ${esc(target._displayTitle)}${tag ? `（${esc(tag)}）` : ""}</span>`;
    }).filter(Boolean).join("");

    return `<li class="event-ig-compact-item${changed ? " event-node-changed" : ""}" data-compact-node="${esc(node.id)}" data-selected="${selected ? "true" : "false"}" data-control="${node._isControl ? "true" : "false"}"${changed ? ' data-focus-changed="true"' : ""}>
      <span class="event-ig-compact-dot" style="--ig-node-accent:${node._typeColor}" aria-hidden="true"></span>
      <div class="event-ig-compact-card">
        <button type="button" class="event-ig-compact-trigger" data-graph-select="${esc(node.id)}"
          aria-expanded="${selected ? "true" : "false"}" aria-pressed="${selected ? "true" : "false"}">
          <div class="event-ig-compact-head">
            <span class="event-ig-compact-seq">#${esc(seq)}</span>
            <span class="event-ig-compact-title">${esc(node._displayTitle)}</span>
            <span class="event-ig-type-badge" style="--ig-node-accent:${node._typeColor}">${esc(node._typeLabel)}</span>
            ${changed ? '<span class="event-focus-changed-tag">刚更新</span>' : ""}
          </div>
          ${nextTargets ? `<div class="event-ig-compact-branches">${nextTargets}</div>` : ""}
        </button>
        ${selected ? `<div class="event-ig-compact-expand" role="region" aria-label="节点详情">${renderInstalledNodeDetailHtml(model, view, node, { compact: true })}</div>` : ""}
      </div>
    </li>`;
  }).join("")}</ol>`;
}

function createEventGraphCanvasController(viewport, world, scaleEl) {
  const minScale = 0.25;
  const maxScale = 2.4;
  const view = { x: 0, y: 0, scale: 1 };
  const pointers = new Map();
  let dragged = false;
  let suppressClick = false;
  let dragOrigin = null;

  function draw() {
    world.style.transform = `translate(${view.x}px, ${view.y}px) scale(${view.scale})`;
    if (scaleEl) scaleEl.textContent = `${Math.round(view.scale * 100)}%`;
  }

  function fit(bounds) {
    if (!bounds || !viewport.clientWidth || !viewport.clientHeight) return;
    const dialog = viewport.closest(".event-graph-fs-dialog");
    const headHeight = dialog?.querySelector(".event-graph-fs-head")?.getBoundingClientRect().height || 0;
    const drawerEl = dialog?.querySelector(".event-graph-fs-drawer:not([hidden])");
    const drawerHeight = drawerEl ? (drawerEl.getBoundingClientRect().height + 16) : 0;
    const insetX = 20;
    const topSafe = Math.max(20, Math.round(headHeight) + 12);
    const bottomSafe = Math.max(24, Math.round(drawerHeight) + 12);
    const availW = Math.max(120, viewport.clientWidth - insetX * 2);
    const availH = Math.max(120, viewport.clientHeight - topSafe - bottomSafe);
    const bw = Math.max(1, bounds.width);
    const bh = Math.max(1, bounds.height);
    const fitScale = Math.min(availW / bw, availH / bh);
    // Allow slightly smaller fit floor for very wide mobile DAGs so the full topology still fits cleanly on 390px screens.
    const floorScale = Math.min(minScale, fitScale);
    view.scale = Math.min(1.15, Math.max(floorScale, fitScale));
    view.x = Math.round((viewport.clientWidth - bw * view.scale) / 2);
    view.y = Math.round(topSafe + (availH - bh * view.scale) / 2);
    draw();
  }

  function zoom(factor, anchor, next = anchor) {
    const requested = view.scale * factor;
    const nextScale = Math.min(maxScale, Math.max(minScale, requested));
    const ratio = nextScale / view.scale;
    view.x = next.x - (anchor.x - view.x) * ratio;
    view.y = next.y - (anchor.y - view.y) * ratio;
    view.scale = nextScale;
    draw();
  }

  function zoomCentered(factor) {
    zoom(factor, { x: viewport.clientWidth / 2, y: viewport.clientHeight / 2 });
  }

  function point(event) {
    const box = viewport.getBoundingClientRect();
    return { x: event.clientX - box.left, y: event.clientY - box.top };
  }

  function pinch() {
    const [a, b] = pointers.values();
    return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, distance: Math.hypot(a.x - b.x, a.y - b.y) };
  }

  function beginDrag(trusted) {
    dragged = suppressClick = true;
    viewport.dataset.panning = "";
    if (trusted) {
      for (const id of pointers.keys()) {
        try { viewport.setPointerCapture(id); } catch { /* ignore synthetic pointers */ }
      }
    }
  }

  viewport.addEventListener("dragstart", event => event.preventDefault());
  viewport.addEventListener("pointerdown", event => {
    if (event.button !== 0 || pointers.size === 2) return;
    const position = point(event);
    if (!pointers.size) {
      dragged = suppressClick = false;
      dragOrigin = position;
    }
    pointers.set(event.pointerId, position);
    if (pointers.size === 2) beginDrag(event.isTrusted);
  });
  viewport.addEventListener("pointermove", event => {
    if (!pointers.has(event.pointerId)) return;
    const current = point(event);
    if (pointers.size === 2) {
      const before = pinch();
      pointers.set(event.pointerId, current);
      const after = pinch();
      zoom(after.distance / Math.max(before.distance, 1), before, after);
      return;
    }
    const previous = dragged ? pointers.get(event.pointerId) : dragOrigin;
    pointers.set(event.pointerId, current);
    if (!previous) return;
    const dx = current.x - previous.x;
    const dy = current.y - previous.y;
    if (!dragged && Math.hypot(dx, dy) <= 6) return;
    if (!dragged) beginDrag(event.isTrusted);
    view.x += dx;
    view.y += dy;
    draw();
  });
  for (const type of ["pointerup", "pointercancel", "lostpointercapture", "pointerleave"]) {
    viewport.addEventListener(type, event => {
      if (type === "lostpointercapture" && event.target !== viewport) return;
      if (type === "pointerleave" && dragged) return;
      pointers.delete(event.pointerId);
      if (!pointers.size) delete viewport.dataset.panning;
    });
  }
  viewport.addEventListener("click", event => {
    if (!suppressClick || event.detail === 0) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    suppressClick = false;
  }, true);
  viewport.addEventListener("wheel", event => {
    event.preventDefault();
    const delta = event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? viewport.clientHeight : 1);
    zoom(Math.exp(-delta * 0.0024), point(event));
  }, { passive: false });

  return {
    fit,
    zoomCentered,
    endGesture() {
      pointers.clear();
      delete viewport.dataset.panning;
      dragged = suppressClick = false;
    },
  };
}

function mountInstalledEventGraph(slot, rawGraph, item, signal, { onMounted, changedNodes = null, isFocus = false } = {}) {
  const model = prepareInstalledEventGraph(rawGraph, item);
  if (!model || !slot || !slot.isConnected) {
    if (slot) slot.replaceChildren();
    return;
  }

  let viewMode = "all";
  const firstChanged = isFocus && changedNodes?.size
    ? model.nodes.find(node => changedNodes.has(node.id) || changedNodes.has(node._displayTitle))
    : null;
  let selectedId = firstChanged?.id || model.defaultSelectedId;
  let fsDialog = null;
  let fsCanvas = null;
  let fsDrawerCollapsed = true;
  let currentLayout = null;

  const uniquePrefix = `evig-${Math.random().toString(36).slice(2, 8)}`;

  function getActiveView() {
    const view = buildFilteredGraphView(model, viewMode);
    if (!view.nodeById.has(selectedId)) {
      selectedId = view.nodes.find(node => !node._isControl)?.id || view.nodes[0]?.id || "";
    }
    return view;
  }

  function renderLegendItems(view) {
    const seen = new Map();
    for (const node of view.nodes) {
      if (!seen.has(node._typeLabel)) seen.set(node._typeLabel, node._typeColor);
    }
    return [...seen.entries()].map(([label, color]) =>
      `<li style="--event-kind-color:${color}">${esc(label)}</li>`,
    ).join("");
  }

  function renderModeToggle() {
    if (!model.hasFilterToggle) return "";
    return `<div class="event-ig-mode-switch" role="group" aria-label="脉络显示范围">
      <button type="button" data-ig-mode="all" aria-pressed="${viewMode === "all" ? "true" : "false"}">全部节点（${model.nodes.length}）</button>
      <button type="button" data-ig-mode="story" aria-pressed="${viewMode === "story" ? "true" : "false"}">剧情主线（${model.storyCount}）</button>
    </div>`;
  }

  slot.innerHTML = `<section id="event-installed-graph" class="cabinet-sheet-section event-ig-section" data-sheet-section="事件脉络图" aria-labelledby="${uniquePrefix}-heading">
    <div class="event-ig-head">
      <div class="event-ig-title-block">
        <h3 id="${uniquePrefix}-heading">${cabinetIcon("branch", 17)}<span>事件脉络图</span></h3>
        <span class="event-ig-count" data-ig-count></span>
      </div>
      <div class="event-ig-head-actions">
        <div data-ig-mode-host></div>
        <button type="button" class="studio-action event-ig-fullscreen-btn" data-ig-open-fs aria-haspopup="dialog">
          ${cabinetIcon("network", 15)}<span>查看完整脉络图</span>
        </button>
      </div>
    </div>
    <ul class="event-diagram-legend event-ig-legend" data-ig-legend aria-label="节点类型图例"></ul>
    <div class="event-ig-canvas-wrap" data-ig-canvas-wrap tabindex="0" aria-label="事件脉络图画布"></div>
    <div class="event-ig-compact-host" data-ig-compact-host></div>
    <div class="event-ig-detail-host" data-ig-detail-host aria-live="polite" aria-atomic="true"></div>
  </section>`;

  const section = slot.querySelector(".event-ig-section");
  const countEl = section.querySelector("[data-ig-count]");
  const modeHost = section.querySelector("[data-ig-mode-host]");
  const legendEl = section.querySelector("[data-ig-legend]");
  const canvasWrap = section.querySelector("[data-ig-canvas-wrap]");
  const compactHost = section.querySelector("[data-ig-compact-host]");
  const detailHost = section.querySelector("[data-ig-detail-host]");
  const openFsBtn = section.querySelector("[data-ig-open-fs]");

  function paintFullscreen() {
    if (!fsDialog || !fsDialog.isConnected || !fsDialog.open) return;
    const view = getActiveView();
    currentLayout = computeInstalledGraphLayout(view);
    const fsWorld = fsDialog.querySelector("[data-fs-world]");
    const fsCount = fsDialog.querySelector("[data-fs-count]");
    const fsModeHost = fsDialog.querySelector("[data-fs-mode-host]");
    const fsDrawer = fsDialog.querySelector("[data-fs-drawer]");
    const fsDrawerTitle = fsDialog.querySelector("[data-fs-drawer-title]");
    const fsDrawerBadge = fsDialog.querySelector("[data-fs-drawer-badge]");
    const fsDrawerBody = fsDialog.querySelector("[data-fs-drawer-body]");
    const fsDrawerToggle = fsDialog.querySelector("[data-fs-drawer-toggle]");

    if (fsWorld) {
      fsWorld.innerHTML = renderInstalledGraphSvg(view, currentLayout, {
        selectedId,
        markerPrefix: `${uniquePrefix}-fs`,
        changedNodes,
      });
    }
    if (fsCount) fsCount.textContent = `${view.nodes.length} 节点 · ${view.edges.length} 衔接`;
    if (fsModeHost) fsModeHost.innerHTML = renderModeToggle();

    const activeNode = view.nodeById.get(selectedId) || view.nodes[0];
    if (fsDrawer && activeNode) {
      fsDrawer.hidden = false;
      fsDrawer.dataset.collapsed = fsDrawerCollapsed ? "true" : "false";
      if (fsDrawerTitle) fsDrawerTitle.textContent = `#${String(activeNode._seq).padStart(2, "0")} ${activeNode._displayTitle}`;
      if (fsDrawerBadge) {
        fsDrawerBadge.textContent = activeNode._typeLabel;
        fsDrawerBadge.style.setProperty("--ig-node-accent", activeNode._typeColor);
      }
      if (fsDrawerToggle) {
        fsDrawerToggle.setAttribute("aria-expanded", String(!fsDrawerCollapsed));
        fsDrawerToggle.innerHTML = `${cabinetIcon(fsDrawerCollapsed ? "up" : "down", 16)}<span>${fsDrawerCollapsed ? "展开详情" : "收起详情"}</span>`;
      }
      if (fsDrawerBody) {
        fsDrawerBody.hidden = fsDrawerCollapsed;
        fsDrawerBody.innerHTML = renderInstalledNodeDetailHtml(model, view, activeNode, { compact: true });
      }
    }
  }

  function paintInline({ scrollNodeIntoView = false, scrollCompactCard = false } = {}) {
    const view = getActiveView();
    currentLayout = computeInstalledGraphLayout(view);
    const activeNode = view.nodeById.get(selectedId) || view.nodes[0];

    if (countEl) countEl.textContent = `共 ${view.nodes.length} 个节点 · ${view.edges.length} 条衔接`;
    if (modeHost) modeHost.innerHTML = renderModeToggle();
    if (legendEl) legendEl.innerHTML = renderLegendItems(view);
    if (canvasWrap) {
      canvasWrap.innerHTML = renderInstalledGraphSvg(view, currentLayout, {
        selectedId,
        markerPrefix: `${uniquePrefix}-inline`,
        fitInline: true,
        changedNodes,
      });
      if (scrollNodeIntoView && selectedId) {
        const targetEl = canvasWrap.querySelector(`[data-graph-node="${CSS.escape(selectedId)}"]`);
        targetEl?.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
      }
    }
    if (compactHost) {
      compactHost.innerHTML = renderInstalledCompactListHtml(model, view, selectedId, changedNodes);
      if (scrollCompactCard && selectedId) {
        const card = compactHost.querySelector(`[data-compact-node="${CSS.escape(selectedId)}"]`);
        card?.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
    }
    if (detailHost) {
      detailHost.innerHTML = renderInstalledNodeDetailHtml(model, view, activeNode);
    }
    paintFullscreen();
  }

  function selectNode(nextId, { fromJump = false, fromCompact = false, fromFullscreen = false } = {}) {
    if (!nextId) return;
    const view = getActiveView();
    if (!view.nodeById.has(nextId)) {
      // If user clicked a node hidden by story-only filter, switch back to full view automatically.
      if (model.nodeById.has(nextId)) viewMode = "all";
      else return;
    }
    selectedId = nextId;
    if (fromFullscreen) fsDrawerCollapsed = false;
    paintInline({ scrollNodeIntoView: fromJump && !fromFullscreen, scrollCompactCard: fromJump && fromCompact });
  }

  function setMode(nextMode) {
    if (nextMode !== "all" && nextMode !== "story") return;
    if (viewMode === nextMode) return;
    viewMode = nextMode;
    paintInline();
    if (fsDialog?.open && fsCanvas && currentLayout) {
      fsCanvas.fit({ width: currentLayout.width, height: currentLayout.height });
    }
  }

  function ensureFullscreenDialog() {
    if (fsDialog && fsDialog.isConnected) return fsDialog;
    const dialog = document.createElement("dialog");
    dialog.className = "event-graph-fs-dialog studio-glass-dialog";
    dialog.setAttribute("aria-label", `${item.title || "事件"} · 完整脉络图`);
    dialog.innerHTML = `<header class="event-graph-fs-head">
        <div class="event-graph-fs-title-wrap">
          <h3>${cabinetIcon("network", 18)}<span>${esc(item.title || "事件")} · 完整脉络图</span></h3>
          <span class="event-graph-fs-count" data-fs-count></span>
          <div data-fs-mode-host></div>
        </div>
        <div class="event-graph-fs-tools" role="group" aria-label="脉络图缩放与关闭">
          <span class="event-graph-fs-scale" data-fs-scale>100%</span>
          <button type="button" class="event-graph-fs-ctrl" data-fs-zoom-out aria-label="缩小" data-tooltip="缩小">${cabinetIcon("minus", 18)}</button>
          <button type="button" class="event-graph-fs-reset" data-fs-fit aria-label="复位视图" data-tooltip="复位视图">${cabinetIcon("fit", 16)}<span>复位视图</span></button>
          <button type="button" class="event-graph-fs-ctrl" data-fs-zoom-in aria-label="放大" data-tooltip="放大">${cabinetIcon("plus", 18)}</button>
          <button type="button" class="event-graph-fs-ctrl" data-fs-close aria-label="关闭脉络图" data-tooltip="关闭">${cabinetIcon("close", 18)}</button>
        </div>
      </header>
      <div class="event-graph-fs-viewport" data-fs-viewport>
        <div class="event-graph-fs-world" data-fs-world></div>
        <p class="event-graph-fs-hint">拖动平移 · 滚轮或双指缩放 · 点击节点查看详情 · 按 0 复位视图</p>
      </div>
      <section class="event-graph-fs-drawer" data-fs-drawer hidden aria-label="当前选中节点详情">
        <header class="event-graph-fs-drawer-head">
          <div class="event-graph-fs-drawer-meta">
            <span class="event-ig-type-badge" data-fs-drawer-badge></span>
            <strong data-fs-drawer-title></strong>
          </div>
          <button type="button" class="event-graph-fs-drawer-toggle" data-fs-drawer-toggle aria-expanded="true"></button>
        </header>
        <div class="event-graph-fs-drawer-body" data-fs-drawer-body></div>
      </section>`;
    document.body.append(dialog);
    fsDialog = dialog;

    const viewport = dialog.querySelector("[data-fs-viewport]");
    const world = dialog.querySelector("[data-fs-world]");
    const scaleEl = dialog.querySelector("[data-fs-scale]");
    fsCanvas = createEventGraphCanvasController(viewport, world, scaleEl);
    const fitView = () => {
      if (currentLayout) fsCanvas.fit({ width: currentLayout.width, height: currentLayout.height });
    };

    dialog.querySelector("[data-fs-zoom-out]").addEventListener("click", () => fsCanvas.zoomCentered(1 / 1.22));
    dialog.querySelector("[data-fs-zoom-in]").addEventListener("click", () => fsCanvas.zoomCentered(1.22));
    dialog.querySelector("[data-fs-fit]").addEventListener("click", fitView);
    dialog.querySelector("[data-fs-close]").addEventListener("click", () => dialog.close());
    dialog.querySelector("[data-fs-drawer-toggle]").addEventListener("click", () => {
      fsDrawerCollapsed = !fsDrawerCollapsed;
      paintFullscreen();
    });

    viewport.addEventListener("dblclick", event => {
      if (!event.target.closest("[data-graph-node]")) fitView();
    });

    dialog.addEventListener("click", event => {
      const modeBtn = event.target.closest("[data-ig-mode]");
      if (modeBtn) {
        setMode(modeBtn.dataset.igMode);
        return;
      }
      const nodeEl = event.target.closest("[data-graph-node]");
      if (nodeEl) {
        selectNode(nodeEl.dataset.graphNode, { fromFullscreen: true });
        return;
      }
      const jumpBtn = event.target.closest("[data-graph-select]");
      if (jumpBtn) {
        selectNode(jumpBtn.dataset.graphSelect, { fromJump: true, fromFullscreen: true });
      }
    });

    dialog.addEventListener("keydown", event => {
      const nodeEl = event.target.closest("[data-graph-node]");
      if (nodeEl && ["Enter", " "].includes(event.key)) {
        event.preventDefault();
        selectNode(nodeEl.dataset.graphNode, { fromFullscreen: true });
        return;
      }
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === "+" || event.key === "=") {
        event.preventDefault();
        fsCanvas.zoomCentered(1.22);
      } else if (event.key === "-") {
        event.preventDefault();
        fsCanvas.zoomCentered(1 / 1.22);
      } else if (event.key === "0") {
        event.preventDefault();
        fitView();
      }
    });

    dialog.addEventListener("close", () => {
      fsCanvas.endGesture();
      openFsBtn?.focus({ preventScroll: true });
    });

    return dialog;
  }

  openFsBtn?.addEventListener("click", () => {
    const dialog = ensureFullscreenDialog();
    fsDrawerCollapsed = true;
    dialog.showModal();
    paintFullscreen();
    requestAnimationFrame(() => {
      if (fsDialog?.open && currentLayout) {
        fsCanvas.fit({ width: currentLayout.width, height: currentLayout.height });
      }
    });
  }, { signal });

  section.addEventListener("click", event => {
    const modeBtn = event.target.closest("[data-ig-mode]");
    if (modeBtn) {
      setMode(modeBtn.dataset.igMode);
      return;
    }
    const nodeEl = event.target.closest("[data-graph-node]");
    if (nodeEl) {
      selectNode(nodeEl.dataset.graphNode);
      return;
    }
    const selectBtn = event.target.closest("[data-graph-select]");
    if (selectBtn) {
      const inCompact = Boolean(compactHost?.contains(selectBtn));
      const isJump = selectBtn.classList.contains("event-ig-jump-btn");
      selectNode(selectBtn.dataset.graphSelect, { fromJump: isJump, fromCompact: inCompact });
    }
  }, { signal });

  section.addEventListener("keydown", event => {
    const nodeEl = event.target.closest("[data-graph-node]");
    if (!nodeEl || !["Enter", " "].includes(event.key)) return;
    event.preventDefault();
    selectNode(nodeEl.dataset.graphNode);
  }, { signal });

  signal?.addEventListener("abort", () => {
    if (fsDialog?.isConnected) {
      if (fsDialog.open) fsDialog.close();
      fsDialog.remove();
    }
  }, { once: true });

  paintInline();
  onMounted?.();
}

function renderTavernFlowMarkup(readingArrangement, fallbackSections) {
  const sections = readingArrangement?.defaultEventSections ?? fallbackSections ?? [];
  return `<div class="event-reading-entry"><p class="event-reading-note">实时进度和触发结果以酒馆存档为准。</p>
    ${readingArrangement?.state === "arranged" ? window.MingdingReadingArrangement.eventMarkup(readingArrangement)
      : sections.length ? sections.map(({ title, fields, signalPatches = [] }, index) => `
      <section id="event-reading-${index}" class="cabinet-sheet-section event-reading-card"
        data-sheet-section="${esc(title)}">
        <h3>${esc(title)}</h3>
        ${fields.map(({ label, text }) => `<div class="event-reading-field">
          ${label ? `<h4>${esc(label)}</h4>` : ""}<p>${esc(text)}</p>
        </div>`).join("")}
        ${signalPatches.length ? `<details class="event-signal-details">
          <summary>信号写入细节 <span>（${signalPatches.length}）</span></summary>
          ${signalPatches.map(({ condition, code }) => `<div>
            ${condition ? `<p>${esc(condition)}</p>` : ""}<pre><code>${esc(code)}</code></pre>
          </div>`).join("")}
        </details>` : ""}
      </section>`).join("") : '<p class="empty">这个条目没有能单独阅读的正文，可切换到「原始条目」查看完整原文。</p>'}</div>`;
}

function renderEventRawView(panel, { metaItems = [], badges = [], rawText = "", note = "", emptyText = "该条目当前没有原始正文。", signal = null } = {}) {
  const hasContent = typeof rawText === "string" && rawText.length > 0;
  const rowsHtml = metaItems
    .filter(([, value]) => value != null && String(value).trim() !== "")
    .map(([label, value]) => `<div class="event-raw-meta-item"><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`)
    .join("");
  const badgesHtml = badges
    .filter(item => item && item.label)
    .map(item => `<span class="event-raw-badge" data-tone="${esc(item.tone || "neutral")}">${esc(item.label)}</span>`)
    .join("");
  panel.innerHTML = `<div class="event-raw-view">
    <section class="event-raw-meta" aria-label="条目元信息">
      <div class="event-raw-meta-top">
        ${badgesHtml ? `<div class="event-raw-badges">${badgesHtml}</div>` : "<div></div>"}
        <div class="event-raw-actions">
          <button type="button" class="studio-action event-raw-copy-btn" data-event-copy-raw${hasContent ? "" : " disabled"}>${cabinetIcon("sheet", 15)}复制原文</button>
        </div>
      </div>
      ${rowsHtml ? `<dl class="event-raw-meta-grid">${rowsHtml}</dl>` : ""}
      ${note ? `<p class="event-raw-note">${esc(note)}</p>` : ""}
      <p class="event-raw-copy-status" data-event-raw-status role="status" aria-live="polite"></p>
      <div class="event-raw-copy-fallback" data-event-raw-fallback hidden></div>
    </section>
    ${hasContent
      ? `<pre class="event-raw-code" tabindex="0"><code>${esc(rawText)}</code></pre>`
      : `<p class="empty">${esc(emptyText)}</p>`}
  </div>`;
  const copyBtn = panel.querySelector("[data-event-copy-raw]");
  const statusEl = panel.querySelector("[data-event-raw-status]");
  const fallbackEl = panel.querySelector("[data-event-raw-fallback]");
  if (!copyBtn || !hasContent) return;
  let timer;
  signal?.addEventListener("abort", () => clearTimeout(timer), { once: true });
  copyBtn.addEventListener("click", async () => {
    clearTimeout(timer);
    const originalHtml = copyBtn.dataset.originalHtml ?? copyBtn.innerHTML;
    copyBtn.dataset.originalHtml = originalHtml;
    try {
      await StudioControls.copyText(rawText);
      copyBtn.dataset.copied = "true";
      copyBtn.textContent = "已复制原文";
      if (fallbackEl) {
        fallbackEl.hidden = true;
        fallbackEl.replaceChildren();
      }
      if (statusEl) {
        statusEl.textContent = "已复制完整原始正文。";
        statusEl.dataset.tone = "success";
      }
      timer = setTimeout(() => {
        if (signal?.aborted) return;
        delete copyBtn.dataset.copied;
        copyBtn.innerHTML = originalHtml;
      }, 2000);
    } catch {
      delete copyBtn.dataset.copied;
      copyBtn.innerHTML = originalHtml;
      if (statusEl) {
        statusEl.textContent = "当前浏览器未允许自动复制，原文已选中，按 Ctrl+C 复制即可。";
        statusEl.dataset.tone = "warn";
      }
      if (fallbackEl) {
        fallbackEl.hidden = false;
        const field = document.createElement("textarea");
        field.readOnly = true;
        field.rows = 6;
        field.setAttribute("aria-label", "原始条目正文");
        field.value = rawText;
        fallbackEl.replaceChildren(field);
        field.focus({ preventScroll: true });
        field.select();
      }
    }
  }, signal ? { signal } : undefined);
}

function renderTavernStoryPanelHtml(item, readingArrangement, { interactiveActors = false } = {}) {
  const characters = Array.isArray(item?.characters) ? item.characters.filter(Boolean) : [];
  const locations = Array.isArray(item?.locations) ? item.locations.filter(Boolean) : [];
  const keywords = Array.isArray(item?.keywords) ? item.keywords.filter(Boolean) : [];
  const hasSummary = characters.length || locations.length || keywords.length;
  const summaryHtml = hasSummary ? `<section class="event-tavern-story-meta" aria-label="故事要素速览">
    ${characters.length ? `<div class="event-story-facet"><span>关联人物</span><div class="event-story-chips">${characters.map(name =>
      interactiveActors
        ? `<button type="button" class="event-story-chip is-interactive" data-event-open-character="${esc(name)}">${esc(name)}</button>`
        : `<span class="event-story-chip">${esc(name)}</span>`
    ).join("")}</div></div>` : ""}
    ${locations.length ? `<div class="event-story-facet"><span>关联地点</span><div class="event-story-chips">${locations.map(loc =>
      `<span class="event-story-chip">${esc(loc)}</span>`).join("")}</div></div>` : ""}
    ${keywords.length ? `<div class="event-story-facet"><span>触发关键词</span><div class="event-story-chips">${keywords.slice(0, 10).map(kw =>
      `<span class="event-story-chip">${esc(kw)}</span>`).join("")}</div></div>` : ""}
  </section>` : "";
  return `<div class="event-story-panel event-tavern-story-panel">
    ${summaryHtml}
    <p class="event-reading-status quiet" data-event-reading-status role="status" aria-live="polite" hidden></p>
    <div class="event-reading-host" data-event-reading-host>${renderTavernFlowMarkup(readingArrangement, item?.readingSections ?? [])}</div>
  </div>`;
}

async function mountEventDetail(ctx, item, options = {}) {
  const isCtxObject = ctx && typeof ctx === "object" && !(ctx instanceof Element);
  const mainEl = isCtxObject ? (ctx.main || ctx.content || ctx.root) : ctx;
  if (!mainEl) return null;
  const railEl = isCtxObject ? (ctx.rail || ctx.overview || null) : (options.rail || null);
  const tabsHostEl = isCtxObject ? (ctx.tabsHost || ctx.tabs || null) : (options.tabsHost || null);
  const scrollHost = options.scrollHost || (isCtxObject ? ctx.scrollHost : null) || mainEl;
  const signal = options.signal || (isCtxObject ? ctx.signal : null) || undefined;
  const isFocus = Boolean(options.isFocus || options.mode === "focus" || (isCtxObject && (ctx.isFocus || ctx.mode === "focus")));
  const onOpenCharacterCard = options.onOpenCharacterCard || (isCtxObject ? ctx.onOpenCharacterCard : null) || null;
  const setHealthPill = options.onHealthChange || (isCtxObject ? ctx.setHealthPill : null) || null;
  const setMoreItems = options.onMoreItemsChange || (isCtxObject ? ctx.setMoreItems : null) || null;
  const setTitle = isCtxObject ? ctx.setTitle : null;
  const refreshToc = options.refreshToc || (isCtxObject ? ctx.refreshToc : null) || null;

  const isSample = item?.kind === "sample";
  const isTavern = item?.kind === "tavern";
  const refId = isTavern ? (item.sourceRef || item.id) : "";
  const prefix = `evsheet-${Math.random().toString(36).slice(2, 8)}`;

  mainEl.innerHTML = '<p class="quiet event-sheet-loading" role="status">正在读取事件档案…</p>';

  let dossier = options.dossier || null;
  let readingArrangement = options.readingArrangement || null;

  if (isTavern) {
    if (!readingArrangement && window.MingdingReadingArrangement && refId) {
      try {
        ({ readingArrangement } = await request("reading-arrangement", { params: { refId }, signal }));
      } catch (error) {
        if (signal?.aborted) return null;
      }
    }
  } else if (!isSample && !dossier && item?.id) {
    dossier = await request("dossier", { params: { dossierId: item.id, branchId: item.branchId || "main" }, signal });
  }
  if (signal?.aborted) return null;

  const lastChangeSummary = options.lastChangeSummary || dossier?.lastChangeSummary || item?.lastChangeSummary || null;
  const changedNodes = normalizeChangedNodeSet(lastChangeSummary);
  const changedSections = normalizeChangedStorySet(lastChangeSummary);

  const graph = !isTavern ? dossierEventGraph(isSample ? sampleFreeEvent : dossier?.event_graph) : null;
  const title = item?.title || graph?.title || dossier?.name || "事件档案";
  setTitle?.(title);

  let tabsCtrl = null;
  const openEventHealthDrawer = () => {
    const preflight = dossier?.preflight || dossier?.latest_preflight || item?.preflight || null;
    if (window.DossierEdition?.openHealthDrawer) {
      const healthDossier = dossier
        ? { ...dossier, name: dossier.name || title, preflight: preflight || dossier.preflight }
        : { dossier_id: item?.id || "", branchId: item?.branchId || "main", name: title, preflight };
      window.DossierEdition.openHealthDrawer(healthDossier, null, {
        signal,
        onLocate(detail) {
          const mapped = normalizeEventTab(detail?.tab) || (detail?.tab === "persona" ? "story" : "raw");
          if (mapped && tabsCtrl) {
            tabsCtrl.activate(mapped);
          }
        },
      });
      return;
    }
    tabsCtrl?.activate("raw");
  };

  const healthPill = buildEventHealthPill(dossier, item, { onClick: openEventHealthDrawer });
  setHealthPill?.(healthPill);

  const tabs = getEventTabs(item, dossier);
  let urlTab = null;
  if (!options.initialTab && !options.tab && typeof location !== "undefined") {
    const sp = new URLSearchParams(location.search);
    const currentId = String(item?.id || dossier?.dossier_id || "");
    const sameTarget = (!isTavern && currentId && (sp.get("dossier") === currentId || sp.get("event") === currentId))
      || (isTavern && refId && (sp.get("sourceRef") === refId || sp.get("event") === refId));
    if (sameTarget) urlTab = sp.get("tab");
  }
  const rawRequestedTab = options.initialTab
    || options.tab
    || (isCtxObject ? (ctx.initialTab || ctx.tab || ctx.spec?.activeTab) : null)
    || urlTab
    || (isFocus && changedNodes.size ? "flow" : null);
  const requestedTab = normalizeEventTab(rawRequestedTab);
  const defaultTab = requestedTab && tabs.some(t => t.key === requestedTab)
    ? requestedTab
    : (!isTavern && !graph ? "story" : isTavern && !item?.hasGraph ? "story" : "flow");

  if (railEl) {
    railEl.innerHTML = isTavern
      ? buildTavernEventRail(item, { interactiveActors: typeof onOpenCharacterCard === "function" })
      : buildDossierEventRail(graph, item);
    if (typeof onOpenCharacterCard === "function") {
      railEl.addEventListener("click", event => {
        const chip = event.target.closest("[data-event-open-character]");
        if (!chip) return;
        onOpenCharacterCard({ name: chip.dataset.eventOpenCharacter });
      }, signal ? { signal } : undefined);
    }
  }

  const flowInitialHtml = isTavern
    ? (item.hasGraph
      ? '<div class="event-ig-slot" data-installed-graph-slot><p class="event-ig-loading quiet" role="status">正在载入事件脉络图…</p></div>'
      : `<div class="event-showcase-card event-flow-empty">
          <p class="empty">此现装事件为单幕结构，不含多分支流程图，可切换到「故事与人物卡」阅读完整剧情。</p>
          <button type="button" class="studio-action" data-event-switch-tab="story">${cabinetIcon("book", 15)}切换到故事与人物卡</button>
        </div>`)
    : renderDossierFlowMarkup(graph, item, { changedNodes, isFocus });

  const storyInitialHtml = isTavern
    ? renderTavernStoryPanelHtml(item, readingArrangement, { interactiveActors: typeof onOpenCharacterCard === "function" })
    : renderDossierStoryMarkup(graph, dossier, { changedSections });

  const tabsMarkup = renderEventSheetTabs(tabs, defaultTab, { prefix });
  const panelsMarkup = renderEventSheetPanels(tabs, defaultTab, {
    prefix,
    initialHtml: {
      flow: flowInitialHtml,
      story: storyInitialHtml,
      raw: "",
      evolution: "",
    },
  });

  if (tabsHostEl) {
    tabsHostEl.innerHTML = tabsMarkup;
    mainEl.innerHTML = `<div class="event-sheet-panels-host">${panelsMarkup}</div>`;
  } else {
    mainEl.innerHTML = `<div class="event-sheet-panels-host">${tabsMarkup}${panelsMarkup}</div>`;
  }

  const flowPanel = mainEl.querySelector('[data-event-panel="flow"]');
  const storyPanel = mainEl.querySelector('[data-event-panel="story"]');
  const rawPanel = mainEl.querySelector('[data-event-panel="raw"]');
  const evolutionPanel = mainEl.querySelector('[data-event-panel="evolution"]');

  // Render optional prose in editing event story tab via StudioReader.
  const proseHost = storyPanel?.querySelector("[data-event-story-prose]");
  if (proseHost && dossier?.formal_markdown) {
    if (window.StudioReader?.render) {
      window.StudioReader.render(proseHost, dossier.formal_markdown, { bodyFormat: "markdown" });
    } else {
      proseHost.textContent = dossier.formal_markdown;
    }
  }

  // Bind actor chips inside story panel for stack-drilling character CodexSheet.
  if (storyPanel && typeof onOpenCharacterCard === "function") {
    storyPanel.addEventListener("click", event => {
      const chip = event.target.closest("[data-event-open-character]");
      if (!chip) return;
      onOpenCharacterCard({ name: chip.dataset.eventOpenCharacter });
    }, signal ? { signal } : undefined);
  }

  // Bind dossier flowchart + changed-node highlights.
  if (!isTavern && graph && flowPanel) {
    if (typeof bindDossierGraph === "function") {
      bindDossierGraph(graph, { root: flowPanel, signal, title });
    }
    applyChangedNodesHighlight(flowPanel, graph, changedNodes);
    if (changedNodes.size) {
      flowPanel.addEventListener("click", () => {
        requestAnimationFrame(() => {
          if (!signal?.aborted) applyChangedNodesHighlight(flowPanel, graph, changedNodes);
        });
      }, signal ? { signal } : undefined);
    }
  }

  // Load installed event topology graph on demand into Tab 1.
  if (isTavern && item.hasGraph && flowPanel) {
    const graphSlot = flowPanel.querySelector("[data-installed-graph-slot]");
    if (graphSlot) {
      const requestToken = ++installedGraphRequestToken;
      const onGraphReady = loadedGraph => {
        if (requestToken !== installedGraphRequestToken || signal?.aborted || !graphSlot.isConnected) return;
        if (loadedGraph && Array.isArray(loadedGraph.nodes) && loadedGraph.nodes.length >= 2) {
          mountInstalledEventGraph(graphSlot, loadedGraph, item, signal, {
            changedNodes,
            isFocus,
            onMounted() {
              refreshToc?.({ resetScroll: false });
            },
          });
        } else {
          graphSlot.innerHTML = `<div class="event-showcase-card event-flow-empty">
            <p class="empty">此现装事件未解析出多节点分支图，可切换到「故事与人物卡」阅读完整剧情。</p>
            <button type="button" class="studio-action" data-event-switch-tab="story">${cabinetIcon("book", 15)}切换到故事与人物卡</button>
          </div>`;
        }
      };
      if (installedEventGraphCache.has(refId)) {
        onGraphReady(installedEventGraphCache.get(refId));
      } else {
        fetchInstalledEventGraph(refId, signal).then(onGraphReady).catch(() => {
          if (requestToken === installedGraphRequestToken && !signal?.aborted && graphSlot.isConnected) {
            graphSlot.innerHTML = '<p class="quiet">暂未能载入事件脉络图，可切换到「故事与人物卡」或「原始条目」查看。</p>';
          }
        });
      }
    }
  }

  // In-place reload helper for tavern reading arrangement (triggered from `···` menu).
  let currentArrangement = readingArrangement;
  let cachedSource = null;
  let sourcePromise = null;
  let cachedFullRaw = null;
  let rawLoaded = false;
  let evolutionLoaded = false;
  let cachedDiff = null;
  let diffPromise = null;

  async function ensureSource() {
    if (cachedSource) return cachedSource;
    if (!sourcePromise) {
      sourcePromise = request("source", { params: { refId }, signal }).then(
        res => { cachedSource = res; return res; },
        err => { sourcePromise = null; throw err; },
      );
    }
    return sourcePromise;
  }

  async function ensureFullRaw(firstSource) {
    if (cachedFullRaw != null) return { text: cachedFullRaw, incomplete: false };
    let fullText = typeof firstSource.content === "string" ? firstSource.content : "";
    let offset = firstSource.nextOffset;
    let pages = 0;
    let incomplete = false;
    while (offset != null && pages < 30) {
      pages += 1;
      try {
        const next = await request("source", { params: { refId, offset }, signal });
        if (signal?.aborted) return { text: fullText, incomplete: true };
        if (next.contentSHA256 && firstSource.contentSHA256 && next.contentSHA256 !== firstSource.contentSHA256) {
          incomplete = true;
          break;
        }
        fullText += typeof next.content === "string" ? next.content : "";
        offset = next.nextOffset;
      } catch (err) {
        if (signal?.aborted) throw err;
        incomplete = true;
        break;
      }
    }
    if (offset != null) incomplete = true;
    if (!incomplete) cachedFullRaw = fullText;
    return { text: fullText, incomplete };
  }

  async function ensureDiff() {
    if (cachedDiff) return cachedDiff;
    if (!diffPromise && item?.id) {
      diffPromise = request("diff", {
        params: { dossierId: item.id, branchId: item.branchId || "main" },
        signal,
      }).then(
        res => { cachedDiff = res; return res; },
        err => { diffPromise = null; throw err; },
      );
    }
    return diffPromise;
  }

  function showStoryStatus(message) {
    const status = storyPanel?.querySelector("[data-event-reading-status]");
    if (!status) return;
    status.textContent = message || "";
    status.hidden = !message;
  }

  async function reloadFlowInPlace() {
    if (!isTavern || !refId || signal?.aborted) return;
    try {
      const res = await request("reading-arrangement", { params: { refId }, signal });
      if (signal?.aborted) return;
      currentArrangement = res.readingArrangement;
      cachedSource = null;
      sourcePromise = null;
      cachedFullRaw = null;
      rawLoaded = false;
      const readingHost = storyPanel?.querySelector("[data-event-reading-host]");
      if (readingHost) {
        readingHost.innerHTML = renderTavernFlowMarkup(currentArrangement, item.readingSections ?? []);
      }
      publishMoreItems();
      showStoryStatus("已刷新事件阅读版。");
    } catch (error) {
      if (!signal?.aborted) showStoryStatus(error?.message || "重新读取事件阅读版失败，请稍后重试。");
    }
  }

  function buildMoreItems() {
    const list = [];
    if (isTavern && currentArrangement?.refId) {
      const instruction = currentArrangement.playerInstruction
        || `请为「${title}」整理事件阅读版。原件位置：${currentArrangement.refId}，版本指纹：${currentArrangement.contentSHA256 || ""}。请按原文分段排版并保存本次整理。`;
      list.push({
        id: "arrange-event-reading",
        label: "让助手整理事件阅读版",
        icon: "book",
        async onSelect() {
          try {
            await StudioControls.copyText(instruction);
            showStoryStatus("已复制整理指令，发送给聊天助手整理完成后点击「刷新阅读版」即可原地更新。");
          } catch {
            showStoryStatus("复制整理指令失败，请稍后重试。");
          }
        },
      });
      list.push({
        id: "refresh-event-reading",
        label: "刷新事件阅读版",
        icon: "refresh",
        onSelect: () => reloadFlowInPlace(),
      });
      if (currentArrangement.state && currentArrangement.state !== "default") {
        list.push({
          id: "reset-event-reading",
          label: "恢复默认排版",
          icon: "reset",
          async onSelect() {
            try {
              await request("reading-arrangement", {
                body: { action: "reset", refId: currentArrangement.refId, contentSHA256: currentArrangement.contentSHA256 },
                signal,
              });
              await reloadFlowInPlace();
            } catch (error) {
              if (!signal?.aborted) showStoryStatus(error?.message || "恢复默认排版失败。");
            }
          },
        });
      }
    }
    if (!isTavern && !isSample && dossier) {
      if (window.MingdingEdition?.openExportModal) {
        list.push({
          id: "export-event-dossier",
          label: "导出事件条目",
          icon: "download",
          onSelect: () => window.MingdingEdition.openExportModal(dossier, request),
        });
      }
      if (window.MingdingEdition?.openDeleteDossierModal) {
        list.push({
          id: "delete-event-dossier",
          label: "删除此草稿",
          icon: "trash",
          danger: true,
          onSelect: () => window.MingdingEdition.openDeleteDossierModal(dossier, request),
        });
      }
    }
    return list;
  }

  function publishMoreItems() {
    setMoreItems?.(buildMoreItems());
  }
  publishMoreItems();

  async function loadRawPanel(panel) {
    if (!panel || rawLoaded) return;
    panel.innerHTML = '<p class="quiet" role="status">正在读取原始条目正文…</p>';
    try {
      if (isTavern) {
        const src = await ensureSource();
        if (signal?.aborted) return;
        const { text: rawText, incomplete } = await ensureFullRaw(src);
        if (signal?.aborted) return;
        const meta = src.entryMeta || {};
        const uidText = meta.uid != null ? String(meta.uid) : (refId.match(/:uid:(\d+)$/)?.[1] || "—");
        const primaryKeys = Array.isArray(meta.key) && meta.key.length
          ? meta.key.join("、")
          : (item.keywords?.length ? item.keywords.join("、") : "无");
        const secondaryKeys = Array.isArray(meta.keysecondary) && meta.keysecondary.length
          ? meta.keysecondary.join("、")
          : "无";
        const badges = [];
        if (typeof meta.constant === "boolean") {
          badges.push({ label: meta.constant ? "常驻（蓝灯）" : "关键词触发（绿灯）", tone: meta.constant ? "constant" : "keyword" });
        }
        if (typeof meta.disable === "boolean") {
          badges.push({ label: meta.disable ? "已禁用" : "已启用", tone: meta.disable ? "disabled" : "enabled" });
        }
        renderEventRawView(panel, {
          metaItems: [
            ["来源世界书", meta.sourceFile || src.source_file || item.sourceLabel || "—"],
            ["条目 UID", uidText],
            ["主触发词", primaryKeys],
            ["次触发词", secondaryKeys],
          ],
          badges,
          rawText,
          note: incomplete ? "原始条目篇幅极长或读取中途受限，当前已展示前段完整内容。" : "",
          signal,
        });
      } else {
        let diffRes = null;
        if (!isSample) {
          try { diffRes = await ensureDiff(); } catch (err) { if (signal?.aborted) return; }
        }
        if (signal?.aborted) return;
        const rawText = (typeof diffRes?.editingContent === "string" && diffRes.editingContent)
          || (typeof dossier?.exportContent === "string" && dossier.exportContent)
          || (typeof dossier?.formal_markdown === "string" && dossier.formal_markdown)
          || (isSample ? JSON.stringify(sampleFreeEvent, null, 2) : "");
        const wf = dossier?.worldbook_fields || {};
        const keyList = Array.isArray(wf.key) && wf.key.length
          ? wf.key.join("、")
          : (Array.isArray(graph?.keys) && graph.keys.length ? graph.keys.join("、") : (item?.keywords?.join("、") || "待记录"));
        const secKeys = Array.isArray(wf.keysecondary) && wf.keysecondary.length ? wf.keysecondary.join("、") : "无";
        const badges = [];
        if (typeof wf.constant === "boolean") {
          badges.push({ label: wf.constant ? "常驻（蓝灯）" : "关键词触发（绿灯）", tone: wf.constant ? "constant" : "keyword" });
        }
        if (typeof wf.disable === "boolean") {
          badges.push({ label: wf.disable ? "已禁用" : "已启用", tone: wf.disable ? "disabled" : "enabled" });
        }
        renderEventRawView(panel, {
          metaItems: [
            ["档案来源", "本地自建事件"],
            ["版本状态", dossier?.tavernStatus?.label || item?.status || "编辑中"],
            ["主触发词", keyList],
            ["次触发词", secKeys],
          ],
          badges,
          rawText,
          emptyText: "当前自建事件方向尚未生成可导出的原始条目正文。",
          signal,
        });
      }
      rawLoaded = true;
    } catch (error) {
      if (!signal?.aborted) {
        if (typeof showError === "function") showError(error, panel);
        else panel.innerHTML = `<p class="error" role="alert">${esc(error?.message || "读取原始条目失败。")}</p>`;
      }
    }
  }

  async function loadEvolutionPanel(panel) {
    if (!panel || evolutionLoaded) return;
    const targetDossierId = !isTavern
      ? (item?.id || dossier?.dossier_id)
      : (item?.linkedDossier?.dossierId || item?.evolutionDossierId || dossier?.linkedDossier?.dossierId);
    const targetBranchId = !isTavern
      ? (item?.branchId || dossier?.branchId || "main")
      : (item?.linkedDossier?.branchId || "main");
    const targetVersionId = options.versionId
      || (typeof location !== "undefined" ? new URLSearchParams(location.search).get("version") : "")
      || undefined;
    if (!targetDossierId) {
      panel.innerHTML = '<p class="empty">当前事件暂无关联的版本与演化记录。</p>';
      evolutionLoaded = true;
      return;
    }
    panel.innerHTML = '<div class="event-evolution-workspace" data-event-evolution-slot><p class="quiet" role="status">正在读取版本与演化记录…</p></div>';
    const slot = panel.querySelector("[data-event-evolution-slot]");
    try {
      if (window.MingdingLineage?.mountEvolutionWorkspace) {
        await window.MingdingLineage.mountEvolutionWorkspace(slot, {
          dossier: !isTavern ? dossier : undefined,
          dossierId: targetDossierId,
          branchId: targetBranchId,
          versionId: targetVersionId,
          sourceRef: isTavern ? refId : (dossier?.tavernStatus?.sourceRef || undefined),
          characterName: title,
          linkedDossier: item?.linkedDossier,
          request,
          signal,
          scrollHost,
          isInstalledView: isTavern,
        });
        evolutionLoaded = true;
        return;
      }
      const diffData = await ensureDiff();
      if (signal?.aborted) return;
      const versions = Array.isArray(dossier?.versions) ? dossier.versions.slice().reverse() : [];
      const diffHtml = window.MingdingEdition?.renderDiff ? window.MingdingEdition.renderDiff(diffData) : "";
      const listHtml = versions.length
        ? `<ul class="event-version-list">${versions.map(ver => `<li><strong>${esc(ver.edit_version || ver.version_id)}</strong><span>${esc(ver.reason || "历史保存")}</span><small>${esc(ver.created_at || "")}</small></li>`).join("")}</ul>`
        : '<p class="quiet">还没有可恢复的历史版本。</p>';
      slot.innerHTML = `${diffHtml}<section class="event-evolution-history"><h3>历史版本</h3>${listHtml}</section>`;
      evolutionLoaded = true;
    } catch (error) {
      if (!signal?.aborted) {
        slot.innerHTML = `<p class="error" role="alert">${esc(error?.message || "读取版本与演化失败。")}</p>`;
      }
    }
  }

  tabsCtrl = bindEventSheetTabs(mainEl, signal, {
    tablistRoot: tabsHostEl || mainEl,
    scrollHost,
    async onSelect(key, panel) {
      if (key === "raw") await loadRawPanel(panel);
      else if (key === "evolution") await loadEvolutionPanel(panel);
      options.onTabChange?.(key);
      if (isCtxObject) ctx.onTabChange?.(key);
    },
  });

  // In-panel tab switch shortcut buttons (e.g. from empty flowchart to story tab).
  mainEl.addEventListener("click", event => {
    const switcher = event.target.closest("[data-event-switch-tab]");
    if (!switcher) return;
    tabsCtrl?.activate(switcher.dataset.eventSwitchTab);
  }, signal ? { signal } : undefined);

  if (defaultTab === "raw" && rawPanel) await loadRawPanel(rawPanel);
  else if (defaultTab === "evolution" && evolutionPanel) await loadEvolutionPanel(evolutionPanel);

  return {
    title,
    tabs,
    healthPill,
    moreItems: buildMoreItems(),
    activateTab: key => tabsCtrl?.activate(key),
    currentTab: () => tabsCtrl?.current() || defaultTab,
    reloadFlowInPlace,
  };
}

let activeFallbackEventDialog = null;

function openEventSheet(item, options = {}) {
  if (!item) return null;
  const url = eventUrl(item);
  const title = item.title ? cleanEventCardTitle(item.title, item) : "事件档案";
  const statusBadge = item.kind === "dossier" ? (item.status || "编辑中") : (item.dlcGroup || "酒馆现装");
  const initialTab = normalizeEventTab(options.initialTab || options.tab);
  const normalizedOptions = initialTab ? { ...options, initialTab } : options;

  if (typeof options.openWithSheet === "function") {
    return options.openWithSheet(item, normalizedOptions);
  }
  if (window.CodexSheet?.open) {
    return window.CodexSheet.open({
      kind: "event",
      icon: "branch",
      id: item.kind === "dossier" ? item.id : (item.sourceRef || item.id),
      title,
      statusBadge,
      url,
      tabs: getEventTabs(item),
      ...(initialTab ? { activeTab: initialTab } : {}),
      healthPill: buildEventHealthPill(null, item),
      mount: ctx => mountEventDetail(ctx, item, normalizedOptions),
    });
  }

  // Self-contained fallback native wide-sheet <dialog> when CodexSheet is not loaded.
  if (activeFallbackEventDialog?.isConnected) {
    if (activeFallbackEventDialog.open) activeFallbackEventDialog.close();
    activeFallbackEventDialog.remove();
  }
  const controller = new AbortController();
  const dialog = document.createElement("dialog");
  dialog.className = "codex-sheet event-codex-fallback-dialog studio-glass-dialog";
  dialog.setAttribute("aria-label", title);
  dialog.innerHTML = `<header class="event-fallback-sheet-header">
      <div class="event-fallback-title-wrap">
        <h2 data-ev-title>${esc(title)}</h2>
        ${statusBadge ? `<span class="event-fallback-badge">${esc(statusBadge)}</span>` : ""}
        <button type="button" class="event-fallback-health" data-ev-health hidden></button>
      </div>
      <div class="event-fallback-actions">
        <div class="event-fallback-more-wrap" data-ev-more-wrap hidden>
          <button type="button" class="studio-action" data-ev-more-toggle aria-haspopup="menu" aria-expanded="false">···</button>
          <div class="event-fallback-more-menu" data-ev-more-menu role="menu" hidden></div>
        </div>
        <button type="button" class="cabinet-sheet-close" data-ev-close aria-label="关闭详卡" autofocus>×</button>
      </div>
    </header>
    <div class="event-fallback-tabs-bar" data-ev-tabs></div>
    <div class="event-fallback-body">
      <aside class="event-fallback-rail" data-ev-rail aria-label="事件概览"></aside>
      <div class="event-fallback-main" data-ev-main></div>
    </div>`;
  document.body.append(dialog);
  activeFallbackEventDialog = dialog;

  const titleEl = dialog.querySelector("[data-ev-title]");
  const healthEl = dialog.querySelector("[data-ev-health]");
  const moreWrap = dialog.querySelector("[data-ev-more-wrap]");
  const moreToggle = dialog.querySelector("[data-ev-more-toggle]");
  const moreMenu = dialog.querySelector("[data-ev-more-menu]");
  const tabsEl = dialog.querySelector("[data-ev-tabs]");
  const railEl = dialog.querySelector("[data-ev-rail]");
  const mainEl = dialog.querySelector("[data-ev-main]");

  const cleanup = () => {
    controller.abort();
    if (dialog.isConnected) dialog.remove();
    if (activeFallbackEventDialog === dialog) activeFallbackEventDialog = null;
    if (options.opener?.isConnected) options.opener.focus({ preventScroll: true });
    options.onClose?.();
  };

  dialog.querySelector("[data-ev-close]")?.addEventListener("click", () => dialog.close(), { signal: controller.signal });
  dialog.addEventListener("close", cleanup, { once: true });
  dialog.addEventListener("click", event => {
    if (event.target === dialog) {
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) {
        dialog.close();
      }
    }
    if (!moreMenu.hidden && !moreWrap.contains(event.target)) {
      moreMenu.hidden = true;
      moreToggle.setAttribute("aria-expanded", "false");
    }
  }, { signal: controller.signal });

  moreToggle?.addEventListener("click", event => {
    event.stopPropagation();
    const nextOpen = moreMenu.hidden;
    moreMenu.hidden = !nextOpen;
    moreToggle.setAttribute("aria-expanded", String(nextOpen));
  }, { signal: controller.signal });

  dialog.showModal();
  mountEventDetail({
    main: mainEl,
    rail: railEl,
    tabsHost: tabsEl,
    scrollHost: mainEl,
    signal: controller.signal,
    setTitle(nextTitle) {
      if (titleEl && nextTitle) titleEl.textContent = nextTitle;
    },
    setHealthPill(pill) {
      const currentHealth = dialog.querySelector("[data-ev-health]");
      if (!currentHealth) return;
      const freshHealth = currentHealth.cloneNode(false);
      currentHealth.replaceWith(freshHealth);
      if (!pill) {
        freshHealth.hidden = true;
        freshHealth.textContent = "";
        freshHealth.removeAttribute("data-level");
      } else {
        freshHealth.hidden = false;
        freshHealth.dataset.level = pill.level;
        freshHealth.textContent = pill.label;
        freshHealth.title = pill.title || pill.label;
        if (typeof pill.onClick === "function") {
          freshHealth.addEventListener("click", ev => pill.onClick(ev), { signal: controller.signal });
        }
      }
    },
    setMoreItems(itemsList) {
      if (!moreWrap || !moreMenu) return;
      if (!Array.isArray(itemsList) || !itemsList.length) {
        moreWrap.hidden = true;
        moreMenu.replaceChildren();
        return;
      }
      moreWrap.hidden = false;
      moreMenu.replaceChildren();
      for (const entry of itemsList) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "event-fallback-more-item";
        btn.setAttribute("role", "menuitem");
        if (entry.danger) btn.dataset.danger = "true";
        btn.innerHTML = `${entry.icon ? cabinetIcon(entry.icon, 15) : ""}<span>${esc(entry.label)}</span>`;
        btn.addEventListener("click", () => {
          moreMenu.hidden = true;
          moreToggle.setAttribute("aria-expanded", "false");
          entry.onSelect?.();
        }, { signal: controller.signal });
        moreMenu.append(btn);
      }
    },
  }, item, normalizedOptions);

  return dialog;
}

function escapeEventRegExp(str) {
  return String(str ?? "").replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

// 剥离事件标题/摘要中裸露的引擎技术符号（如 [<莉莉娅丝]、[事件]、[本体] 等）
function stripEventEngineBrackets(raw) {
  const text = String(raw ?? "").trim();
  if (!text) return "";
  let cleaned = text
    .replace(/\[<[^\]\n]*\]?/g, " ")
    .replace(/\[[^\]\n]{1,64}\]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (!cleaned) {
    cleaned = text
      .replace(/^\[(?:<|!|>)?\s*/, "")
      .replace(/\s*\]$/, "")
      .trim();
  }
  return cleaned;
}

function stripEventComparePunct(raw) {
  return String(raw ?? "")
    .normalize("NFKC")
    .replace(/[\s·•・\-—–:：,，.。!！?？;；/\\|()（）【】\[\]「」『』《》“”"'‘’、_~`]+/gu, "")
    .toLowerCase();
}

// 自动剥离与左上角所属扩展名 / sourceLabel / bookName 重复的前缀，以及重复连写两遍的标题前缀
function cleanEventCardTitle(rawTitle, item = {}, originText = "") {
  let title = stripEventEngineBrackets(rawTitle);
  if (!title) return "未命名事件";

  const prefixPool = [
    originText,
    item?.dlcGroup,
    item?.sourceLabel,
    item?.bookName,
    item?.packName,
  ]
    .map(v => stripEventEngineBrackets(v))
    .filter(v => v && v.length >= 2);
  const prefixes = [...new Set(prefixPool)].sort((a, b) => b.length - a.length);

  const leadingSepRe = /^[·•・\-—–:：/|_\s]+/;
  const selfRepeatRe = /^(.{2,36}?)\s*(?:[·•・:：\-—–/]\s*)+\1(?=$|[\s(（【\-—–_·•・:：])/u;
  const bracketRepeatRe = /^【([^】]{2,24})】\s*(?:[·•・:：\-—–/]\s*)?(?=\1)/u;
  // 防止剥离同名扩展前缀后只剩下裸露的「入口」「本体」等无辨识度后缀
  const genericSuffixOnlyRe = /^(?:入口|本体|事件入口|事件本体|序章|终章|结局|前置|触发|主线|支线|总览|简介|说明|配置)(?:\s*[（(][^）)]*[）)])?$/u;
  const isMeaningfulRemainder = text => Boolean(text && text.length >= 2 && !genericSuffixOnlyRe.test(text));

  for (let pass = 0; pass < 4; pass += 1) {
    const before = title;
    title = title.replace(leadingSepRe, "").trim();

    for (const prefix of prefixes) {
      const escaped = escapeEventRegExp(prefix);
      const directRe = new RegExp(`^${escaped}\\s*(?:[·•・:：\\-—–/|]\\s*)+`, "iu");
      if (directRe.test(title)) {
        const candidate = title.replace(directRe, "").trim();
        if (isMeaningfulRemainder(candidate)) {
          title = candidate;
          break;
        }
      }
      const bracketedRe = new RegExp(`^【${escaped}】\\s*(?:[·•・:：\\-—–/|]\\s*)?`, "iu");
      if (bracketedRe.test(title)) {
        const candidate = title.replace(bracketedRe, "").trim();
        if (isMeaningfulRemainder(candidate)) {
          title = candidate;
          break;
        }
      }
    }

    const selfMatch = title.match(selfRepeatRe);
    if (selfMatch) {
      const candidate = title.slice(selfMatch[0].length - selfMatch[1].length).trim();
      if (candidate) title = candidate;
    }

    const brMatch = title.match(bracketRepeatRe);
    if (brMatch) {
      const candidate = title.replace(bracketRepeatRe, "").trim();
      if (candidate) title = candidate;
    }

    title = title.replace(leadingSepRe, "").trim();
    if (title === before) break;
  }

  return title || stripEventEngineBrackets(rawTitle) || "未命名事件";
}

// 过滤「当前事件为XXX」「本事件为XXX」及去标点后与标题同义的废话摘要
function cleanEventCardSummary(rawSummary, displayTitle = "", item = {}, originText = "") {
  const raw = stripEventEngineBrackets(rawSummary);
  if (!raw) return "";

  const boilerplateRe = /^(?:当前|本|该|触发)?事件(?:名称|标题|名)?\s*(?:为|是|[:：])\s*/u;
  const normTitle = stripEventComparePunct(displayTitle);
  const normRawTitle = stripEventComparePunct(stripEventEngineBrackets(item?.title || ""));
  const normOrigin = stripEventComparePunct(originText || item?.dlcGroup || item?.sourceLabel || item?.bookName || "");

  const isRedundantText = text => {
    const s = String(text ?? "").trim();
    if (!s) return true;
    if (boilerplateRe.test(s)) return true;
    const norm = stripEventComparePunct(s);
    if (!norm) return true;
    if (normTitle && norm === normTitle) return true;
    if (normRawTitle && norm === normRawTitle) return true;
    if (normOrigin && norm === normOrigin) return true;
    return false;
  };

  if (raw.includes("、")) {
    const kept = raw
      .split("、")
      .map(part => stripEventEngineBrackets(part))
      .filter(part => part && !boilerplateRe.test(part));
    if (!kept.length || kept.every(isRedundantText)) return "";
    const joined = kept.join("、");
    return isRedundantText(joined) ? "" : joined;
  }

  return isRedundantText(raw) ? "" : raw;
}

function eventCardMarkup(item, index) {
  const isDossier = item.kind === "dossier";
  const originText = isDossier
    ? (item.branch ? `编辑中 · ${item.branch}` : "我的原创")
    : (item.dlcGroup || (item.originKind === "local" ? "我的原创" : "已安装 DLC"));
  const displayTitle = cleanEventCardTitle(item.title, item, originText);
  const displaySummary = cleanEventCardSummary(item.summary, displayTitle, item, originText);
  const statParts = [];
  if (item.nodeCount > 0) statParts.push(`${item.nodeCount} 节点`);
  if (item.branchCount > 0) statParts.push(`${item.branchCount} 分支`);
  if (!statParts.length && item.status) statParts.push(item.status);
  const statusText = statParts.join(" · ");
  const isOriginal = item.originKind === "local" || isDossier;
  const accent = isDossier ? "local" : (isOriginal ? "local" : "dlc");

  return `<button type="button" class="event-directory-card" data-event-index="${index}" data-kind="${esc(item.kind)}"
    data-id="${esc(item.id)}" data-origin="${isOriginal ? "local" : "dlc"}" data-accent="${accent}"
    data-has-summary="${displaySummary ? "true" : "false"}"
    ${item.branchId ? `data-branch-id="${esc(item.branchId)}"` : ""}
    ${item.sourceRef ? `data-source-ref="${esc(item.sourceRef)}"` : ""}
    aria-haspopup="dialog">
    <span class="event-card-top">
      <span class="event-card-origin" title="${esc(originText)}">${esc(originText)}</span>
      ${statusText ? `<span class="event-card-status">${esc(statusText)}</span>` : ""}
    </span>
    <strong class="event-card-title" title="${esc(displayTitle)}">${esc(displayTitle)}</strong>
    ${displaySummary ? `<span class="event-card-summary">${esc(displaySummary)}</span>` : ""}
  </button>`;
}

function createFallbackEventSection({ key, title, icon = "", originFilter = false, collapseWhenEmpty = false, sectionClass = "", gridClass = "" }) {
  const section = document.createElement("section");
  section.className = `gallery-section ${sectionClass}`;
  section.dataset.gallerySection = key;
  const id = `gallery-${key}`;
  const originHtml = originFilter ? `<div class="character-directory-filters gallery-origin-filters" role="group" aria-label="${esc(title)}归属筛选" data-origin-filter="${esc(key)}">
    <button type="button" value="all" data-origin-value="all" aria-pressed="true">全部</button>
    <button type="button" value="original" data-origin-value="original" aria-pressed="false">原创</button>
    <button type="button" value="dlc" data-origin-value="dlc" aria-pressed="false">DLC</button>
  </div>` : "";
  section.innerHTML = `<header class="gallery-section-heading">
    <h2 id="${id}-title"><button type="button" data-gallery-toggle="section" aria-controls="${id}-content" aria-expanded="true">
      <span class="gallery-chevron" aria-hidden="true"></span>${icon}<span>${esc(title)}</span>
      <span class="gallery-section-count" aria-live="polite">0</span>
    </button></h2>
    <div class="gallery-section-actions">${originHtml}</div>
  </header>
  <div id="${id}-content" class="gallery-section-content" data-expanded="true"><div>
    <div class="gallery-grid ${gridClass}"></div>
  </div></div>`;
  const grid = section.querySelector(".gallery-grid");
  const countEl = section.querySelector(".gallery-section-count");
  const content = section.querySelector(".gallery-section-content");
  const toggleBtn = section.querySelector('[data-gallery-toggle="section"]');
  const originButtons = [...section.querySelectorAll("[data-origin-value]")];
  let selectedOrigin = "all";
  let currentItems = [];
  let currentRenderer = null;
  let currentEmpty = "";

  const setExpanded = expanded => {
    toggleBtn?.setAttribute("aria-expanded", String(expanded));
    content.dataset.expanded = String(expanded);
    content.inert = !expanded;
  };
  const paint = () => {
    const filtered = currentItems.filter(row => {
      const rec = row.item || row;
      const isOrig = rec.originKind === "local" || rec.ownership === "original" || rec.kind === "dossier";
      return selectedOrigin === "all" || (isOrig ? "original" : "dlc") === selectedOrigin;
    });
    for (const btn of originButtons) btn.setAttribute("aria-pressed", String(btn.dataset.originValue === selectedOrigin));
    countEl.textContent = String(filtered.length);
    grid.innerHTML = filtered.length ? filtered.map(currentRenderer).join("") : `<p class="quiet gallery-empty">${esc(currentEmpty)}</p>`;
  };
  toggleBtn?.addEventListener("click", () => setExpanded(toggleBtn.getAttribute("aria-expanded") === "false"));
  for (const btn of originButtons) {
    btn.addEventListener("click", () => {
      selectedOrigin = btn.dataset.originValue || "all";
      paint();
    });
  }
  return {
    section,
    grid,
    addTools(...nodes) {
      content.firstElementChild.prepend(...nodes.filter(Boolean));
    },
    update(rows, renderCard, emptyMessage, { searching = false } = {}) {
      currentItems = rows;
      currentRenderer = renderCard;
      currentEmpty = emptyMessage;
      if (collapseWhenEmpty && !searching) setExpanded(rows.length > 0);
      else if (searching && rows.length > 0) setExpanded(true);
      paint();
    },
  };
}

let eventDirectoryCleanup = null;

async function renderEventDirectory(container, { sync = null, onOpenEvent = null, skipAutoOpen = false } = {}) {
  const host = container || (typeof main !== "undefined" ? main : document.getElementById("studio-main"));
  if (!host) return false;
  if (typeof StudioPage !== "undefined") StudioPage.title("事件档案");
  const { events } = await request("events", sync?.signal ? { signal: sync.signal } : undefined);
  if (sync && !sync.canCommit()) return false;

  const prevKeyword = host.querySelector("#events-search")?.value || "";
  eventDirectoryCleanup?.();
  const controller = new AbortController();
  eventDirectoryCleanup = () => controller.abort();

  const allItems = (Array.isArray(events) ? events : [])
    .filter(item => item && item.kind !== "sample")
    .map(item => ({ kind: "dossier", originKind: item.kind === "tavern" ? "dlc" : "local", ...item }));

  const editingItems = allItems.filter(item => item.kind === "dossier");
  const installedItems = allItems.filter(item => item.kind === "tavern");
  const byDlc = (a, b) => (a.dlcGroup || "").localeCompare(b.dlcGroup || "", "zh-CN-u-co-pinyin")
    || (a.title || "").localeCompare(b.title || "", "zh-CN-u-co-pinyin");
  installedItems.sort(byDlc);

  const dlcGroups = [...new Set(installedItems.map(item => item.dlcGroup).filter(Boolean))]
    .sort((a, b) => a.localeCompare(b, "zh-CN-u-co-pinyin"));

  const bannerHtml = window.StudioControls?.pageBanner
    ? StudioControls.pageBanner({ title: "事件档案", titleId: "events-title" })
    : '<header class="page-heading studio-banner"><div class="studio-banner-row"><h1 id="events-title">事件档案</h1></div></header>';

  host.innerHTML = `<section class="event-directory" data-event-showcase aria-label="事件档案">
    ${bannerHtml}
    <div class="character-directory-controls event-directory-controls">
      <div class="character-directory-tools">
        <label class="character-directory-search" for="events-search"><span>查找事件</span>
          <input id="events-search" type="search" placeholder="搜索事件标题、所属 DLC、关键词、地点或人物" autocomplete="off">
        </label>
        <button class="studio-action" type="button" data-new-event>${cabinetIcon("plus", 16)}新建事件</button>
      </div>
    </div>
    <div id="event-editing-list" data-event-section="editing"></div>
    <div id="event-installed-list" data-event-section="installed"></div>
  </section>`;

  const root = host.querySelector(".event-directory");
  const searchInput = root.querySelector("#events-search");
  searchInput.value = prevKeyword;

  const makeSection = window.MingdingCharacterDirectory?.createSection || createFallbackEventSection;
  const editingSection = makeSection({
    key: "events-editing",
    title: "编辑中事件",
    icon: cabinetIcon("dossier"),
    originFilter: false,
    collapseWhenEmpty: true,
    sectionClass: "event-directory-section event-directory-editing",
    gridClass: "event-directory-grid",
  });
  const installedSection = makeSection({
    key: "events-installed",
    title: "酒馆现装事件",
    icon: cabinetIcon("tavern"),
    originalSort: false,
    originFilter: true,
    collapseWhenEmpty: false,
    sectionClass: "event-directory-section event-directory-installed",
    gridClass: "event-directory-grid",
  });

  root.querySelector("#event-editing-list").append(editingSection.section);
  root.querySelector("#event-installed-list").append(installedSection.section);

  let selectedDlcGroup = "";
  let dlcButtons = [];
  if (dlcGroups.length > 1) {
    const dlcBar = document.createElement("div");
    dlcBar.className = "event-dlc-filter-bar";
    dlcBar.setAttribute("role", "group");
    dlcBar.setAttribute("aria-label", "按所属 DLC 筛选");
    dlcBar.setAttribute("data-event-dlc-filters", "");
    dlcBar.innerHTML = `<span class="event-dlc-filter-label">所属 DLC</span>
      <div class="event-dlc-chips">${[["", "全部"], ...dlcGroups.map(name => [name, name])].map(([val, label]) =>
        `<button type="button" class="event-dlc-chip" data-dlc-group="${esc(val)}" aria-pressed="${val === "" ? "true" : "false"}">${esc(label)}</button>`
      ).join("")}</div>`;
    installedSection.addTools(dlcBar);
    dlcButtons = [...dlcBar.querySelectorAll("[data-dlc-group]")];
  }

  const indexMap = new Map();
  allItems.forEach((item, idx) => indexMap.set(item, idx));
  const searchBlob = item => [
    item.title, item.branch, item.sourceLabel, item.summary, item.dlcGroup, item.status,
    ...(item.locations || []), ...(item.characters || []), ...(item.keywords || []),
  ].filter(Boolean).join(" ").normalize("NFKC").toLocaleLowerCase("zh-CN");
  const blobs = new Map(allItems.map(item => [item, searchBlob(item)]));

  function refreshSections() {
    const rawQuery = searchInput.value.normalize("NFKC").toLocaleLowerCase("zh-CN").trim();
    const terms = rawQuery ? rawQuery.split(/\s+/u).filter(Boolean) : [];
    const matchesSearch = item => !terms.length || terms.every(term => blobs.get(item).includes(term));

    const editingRows = editingItems
      .filter(matchesSearch)
      .map(item => ({ item, initial: item.initial || "#" }));
    const installedRows = installedItems
      .filter(item => matchesSearch(item) && (!selectedDlcGroup || item.dlcGroup === selectedDlcGroup))
      .map(item => ({ item, initial: item.dlcInitial || item.initial || "#" }));

    editingSection.update(
      editingRows,
      ({ item }) => eventCardMarkup(item, indexMap.get(item)),
      terms.length ? "没有匹配的编辑中事件。" : "当前没有编辑中的事件草稿，点击右上角「新建事件」即可起草。",
      { searching: terms.length > 0 },
    );
    installedSection.update(
      installedRows,
      ({ item }) => eventCardMarkup(item, indexMap.get(item)),
      terms.length || selectedDlcGroup ? "没有匹配的酒馆现装事件。" : "安装含事件条目的世界书或 DLC 后，现装事件会在这里出现。",
      { searching: terms.length > 0 || Boolean(selectedDlcGroup) },
    );
  }

  searchInput.addEventListener("input", refreshSections, { signal: controller.signal });
  for (const btn of dlcButtons) {
    btn.addEventListener("click", () => {
      selectedDlcGroup = btn.dataset.dlcGroup || "";
      for (const other of dlcButtons) other.setAttribute("aria-pressed", String((other.dataset.dlcGroup || "") === selectedDlcGroup));
      refreshSections();
    }, { signal: controller.signal });
  }

  root.addEventListener("click", event => {
    const newBtn = event.target.closest("[data-new-event]");
    if (newBtn) {
      window.StudioPrompt?.newDossier?.("event");
      return;
    }
    const card = event.target.closest("[data-event-index]");
    if (!card) return;
    const item = allItems[Number(card.dataset.eventIndex)];
    if (!item) return;
    if (typeof onOpenEvent === "function") onOpenEvent(item, { opener: card });
    else openEventSheet(item, { opener: card });
  }, { signal: controller.signal });

  refreshSections();

  // Support direct link opening (`?view=events&sourceRef=...&tab=...` / `?view=events&dossier=...&tab=...` / `?view=events&event=...&tab=...`).
  if (!skipAutoOpen && typeof location !== "undefined") {
    const params = new URLSearchParams(location.search);
    const paramRef = params.get("sourceRef");
    const paramDossier = params.get("dossier");
    const paramBranch = params.get("branch") || "main";
    const paramEvent = params.get("event");
    const paramTab = normalizeEventTab(params.get("tab"));
    const paramVersion = params.get("version") || "";
    const openOpts = {};
    if (paramTab) openOpts.initialTab = paramTab;
    if (paramVersion) openOpts.versionId = paramVersion;
    let matched = null;
    if (paramDossier) {
      matched = allItems.find(it => it.kind === "dossier" && it.id === paramDossier && (it.branchId || "main") === paramBranch)
        || allItems.find(it => it.kind === "dossier" && it.id === paramDossier)
        || { kind: "dossier", id: paramDossier, branchId: paramBranch, title: "事件档案" };
    } else if (paramRef) {
      matched = allItems.find(it => it.kind === "tavern" && (it.sourceRef === paramRef || it.id === paramRef))
        || { kind: "tavern", id: paramRef, sourceRef: paramRef, title: "事件档案" };
    } else if (paramEvent) {
      matched = allItems.find(it => it.id === paramEvent || it.sourceRef === paramEvent || it.title === paramEvent);
    }
    if (matched) {
      if (typeof onOpenEvent === "function") onOpenEvent(matched, openOpts);
      else openEventSheet(matched, openOpts);
    }
  }

  return {
    items: allItems,
    editingItems,
    installedItems,
    refresh: refreshSections,
    destroy: () => controller.abort(),
  };
}

async function renderEventShowcase(sync) {
  return renderEventDirectory(typeof main !== "undefined" ? main : document.getElementById("studio-main"), { sync });
}

window.EventShowcase = Object.freeze({
  renderDirectory: renderEventDirectory,
  renderEventShowcase,
  openEventSheet,
  mountEventDetail,
  getEventTabs,
  normalizeEventTab,
  buildEventHealthPill,
  eventUrl,
  sampleFreeEvent,
  stripEventEngineBrackets,
  cleanEventCardTitle,
  cleanEventCardSummary,
  eventCardMarkup,
  prepareInstalledEventGraph,
  buildFilteredGraphView,
  computeInstalledGraphLayout,
  renderInstalledGraphSvg,
  fetchInstalledEventGraph,
  mountInstalledEventGraph,
});
