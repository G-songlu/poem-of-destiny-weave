"use strict";

const main = document.getElementById("studio-main");
let route = new URLSearchParams(location.search);
const dossierId = route.get("dossier");
const branchId = route.get("branch") || "main";
const proposalId = route.get("proposal");
const requestedView = route.get("view");
const hasDeepLinkParam = Boolean(
  dossierId || proposalId || route.has("sourceRef") || route.has("report") || route.has("battle")
  || route.has("sheet") || route.has("protagonist") || route.has("tavernSave") || route.has("save")
  || route.has("event") || route.has("section") || route.has("tab") || route.has("compare")
  || route.has("draft") || route.has("packId") || route.get("mode") === "focus"
);
let view = proposalId ? "proposals"
  : route.has("battle") && requestedView !== "report" ? "battles"
  : requestedView === "home" || (!requestedView && !hasDeepLinkParam) ? "home"
  : requestedView || "characters";
const contextArgs = { dossierId, branchId };
const dateFormat = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });
const statusText = { pending: "待审阅", deferred: "已延期", accepted: "已采用", rejected: "已否决" };

function esc(text) {
  return String(text ?? "").replace(/[&<>"']/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function query(values) {
  return new URLSearchParams(Object.entries(values).filter(([, value]) => value != null)).toString();
}

function dossierLink(params = {}) {
  return "/?" + query({ dossier: dossierId, branch: branchId, ...params });
}

function highlightStudioNavigation(parentView, mobileLabelOverride = "") {
  const tab = route.get("tab");
  const consistencyTab = view === "consistency-lab"
    ? (["playtest", "consistency", "expansion-matrix"].includes(tab) ? tab : "playtest")
    : null;
  const isWorkshopTool = view === "workshop"
    || view === "lorebook-sim"
    || view === "consistency-lab"
    || (view === "merge" && !dossierId && !route.has("sourceRef"))
    || (view === "workshop-suite" && tab !== "expansion");
  const isHomeView = !parentView && view === "home";
  const aliases = {
    home: "__home__",
    characters: "characters",
    manuscript: "characters",
    build: "characters",
    report: "characters",
    battles: "characters",
    proposals: "characters",
    lineage: "characters",
    rehearsal: "characters",
    tactics: "characters",
    merge: dossierId || route.has("sourceRef") ? "characters" : "__workshop_tools__",
    "workshop-suite": tab === "expansion" ? "expansions" : "__workshop_tools__",
    "remote-memory": tab === "memory" ? "preferences" : "remote-memory",
    "era-legacy": "protagonist",
    "consistency-lab": "__workshop_tools__",
    workshop: "__workshop_tools__",
    "lorebook-sim": "__workshop_tools__",
  };
  const current = parentView || (Object.hasOwn(aliases, view) ? aliases[view]
    : ["protagonist", "events", "expansions", "preferences"].includes(view) ? view : "characters");
  let activeLabel = mobileLabelOverride || (isHomeView ? "首页" : isWorkshopTool ? "工坊工具" : "角色档案");
  const wordmark = document.querySelector?.(".masthead .wordmark");
  if (wordmark) {
    if (isHomeView) {
      wordmark.dataset.homeActive = "true";
      wordmark.setAttribute("aria-current", "page");
    } else {
      delete wordmark.dataset.homeActive;
      wordmark.removeAttribute("aria-current");
    }
  }
  for (const link of document.querySelectorAll("#studio-nav > a, .remote-shortcut")) {
    const target = new URL(link.href).searchParams.get("view") || "characters";
    if (!isHomeView && !isWorkshopTool && current !== "__worldbook_entry__" && target === current) {
      link.setAttribute("aria-current", "page");
      if (!mobileLabelOverride) activeLabel = link.getAttribute("aria-label") || link.textContent.trim() || activeLabel;
    } else {
      link.removeAttribute("aria-current");
    }
  }
  const toolsToggle = document.querySelector?.("[data-workshop-tools-toggle]");
  if (toolsToggle) {
    if (isWorkshopTool) toolsToggle.dataset.active = "true";
    else delete toolsToggle.dataset.active;
    if (isWorkshopTool) toolsToggle.setAttribute("aria-current", "page");
    else toolsToggle.removeAttribute("aria-current");
  }
  const activeWorkshopTab = view === "consistency-lab" ? consistencyTab
    : ["guardrail", "submission"].includes(tab) ? tab
    : view === "workshop-suite" && tab !== "updates" ? "guardrail" : null;
  for (const itemLink of document.querySelectorAll("[data-workshop-tools-menu] a[href], .mobile-workshop-tools a[href]")) {
    const targetUrl = new URL(itemLink.href);
    const targetView = targetUrl.searchParams.get("view");
    const targetTab = targetUrl.searchParams.get("tab") || null;
    const sameView = targetView === view
      || (view === "merge" && !dossierId && !route.has("sourceRef") && targetView === "workshop" && !targetTab)
      || (view === "workshop-suite" && tab !== "expansion" && targetView === "workshop");
    if (sameView && targetTab === activeWorkshopTab) itemLink.setAttribute("aria-current", "page");
    else itemLink.removeAttribute("aria-current");
  }
  const mobileLabel = document.querySelector?.("[data-mobile-current-view]");
  if (mobileLabel) mobileLabel.textContent = activeLabel;
}

function archiveHeading(active) {
  const sections = [
    ["directory", "角色名录", "/?view=characters", "dossier"],
    ["compare", "双角对比", "/?view=build&compare=1", "compare"],
    ["report", "战报展板", "/?view=report", "battle"],
    ["drawer", "灵感抽屉", "/?view=lineage&tab=drawer", "feather"],
  ];
  return StudioControls.pageBanner({ title: "角色档案", titleId: "archive-title" }) +
    `<nav class="studio-subnav" aria-label="角色档案分区">${sections.map(([key, label, href, icon]) =>
      `<a class="studio-action" href="${esc(href)}"${key === active ? ' aria-current="page"' : ""}>${cabinetIcon(icon, 16)}${label}</a>`
    ).join("")}</nav>`;
}

function bindMobileNavDrawer() {
  const toggle = document.querySelector?.("[data-mobile-nav-toggle]");
  const nav = document.getElementById?.("studio-nav");
  if (!toggle || !nav) return;
  const setOpen = open => {
    toggle.setAttribute("aria-expanded", String(open));
    nav.dataset.mobileOpen = String(open);
    document.documentElement.classList.toggle("mobile-nav-open", open);
  };
  setOpen(false);
  toggle.addEventListener("click", event => {
    event.stopPropagation();
    setOpen(toggle.getAttribute("aria-expanded") !== "true");
  });
  nav.addEventListener("click", event => {
    if (event.target instanceof Element && event.target.closest("a")) setOpen(false);
  });
  document.addEventListener("click", event => {
    if (toggle.getAttribute("aria-expanded") !== "true") return;
    const path = typeof event.composedPath === "function" ? event.composedPath() : [];
    if (path.includes(nav) || path.includes(toggle)) return;
    if (event.target instanceof Node && !event.target.isConnected) return;
    if (!nav.contains(event.target) && !toggle.contains(event.target)) {
      setOpen(false);
    }
  });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && toggle.getAttribute("aria-expanded") === "true") {
      setOpen(false);
      toggle.focus({ preventScroll: true });
    }
  });
  const desktopQuery = matchMedia("(min-width: 768px)");
  desktopQuery.addEventListener?.("change", event => {
    if (event.matches) setOpen(false);
  });
}

function bindDynamicSelects() {
  if (typeof MutationObserver === "undefined" || typeof StudioControls === "undefined") return;
  const pending = "select:not(.studio-native-select-proxy):not([multiple]):not([data-native-select])";
  const observer = new MutationObserver(changes => {
    for (const change of changes) {
      for (const element of change.addedNodes) {
        if (element.nodeType !== 1 || !element.isConnected) continue;
        if (element.matches(pending)) StudioControls.enhanceSelect(element);
        else if (element.querySelector(pending)) StudioControls.enhanceSelects(element);
      }
    }
  });
  observer.observe(document.body, { childList: true, subtree: true });
}



function bindWorkshopToolsMenu() {
  const toggle = document.querySelector?.("[data-workshop-tools-toggle]");
  const menu = document.querySelector?.("[data-workshop-tools-menu]");
  if (!toggle || !menu) return;
  const groups = [...new Set(StudioControls.workshopTools.map(tool => tool.group))];
  const links = groups.map(group => {
    const items = StudioControls.workshopTools.filter(tool => tool.group === group).map(({glyph, name, href, description}) =>
      `<a class="studio-action wt-tool-link" href="${esc(href)}">${cabinetIcon(glyph, 22)}<span><strong>${esc(name)}</strong><small>${esc(description)}</small></span></a>`).join("");
    return `<section class="wt-group mobile-wt-group"><header class="wt-group-head"><h3>${esc(group)}</h3></header><div class="wt-list">${items}</div></section>`;
  }).join("");
  menu.innerHTML = links;
  const mobile = document.querySelector("[data-mobile-workshop-items]");
  if (mobile) mobile.innerHTML = links;

  const positionMenu = () => {
    menu.style.removeProperty("--wt-shift-x");
    const rect = menu.getBoundingClientRect();
    const pad = 12;
    let shift = 0;
    if (rect.left < pad) shift = pad - rect.left;
    else if (rect.right > window.innerWidth - pad) shift = (window.innerWidth - pad) - rect.right;
    if (shift) menu.style.setProperty("--wt-shift-x", `${Math.round(shift)}px`);
  };
  const setOpen = open => {
    menu.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    if (open) positionMenu();
    else menu.style.removeProperty("--wt-shift-x");
  };
  setOpen(false);
  toggle.addEventListener("click", event => {
    event.stopPropagation();
    setOpen(menu.hidden);
  });
  menu.addEventListener("click", event => {
    if (event.target.closest("a")) setOpen(false);
  });
  document.addEventListener("click", event => {
    if (!menu.hidden && !menu.contains(event.target) && !toggle.contains(event.target)) {
      setOpen(false);
    }
  });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !menu.hidden) {
      setOpen(false);
      toggle.focus({ preventScroll: true });
    }
  });
  window.addEventListener("resize", () => {
    if (!menu.hidden) positionMenu();
  });
}

function bindStudioGuide() {
  const dialog = document.getElementById?.("studio-guide");
  const grid = dialog?.querySelector?.(".guide-grid");
  const toolsHint = dialog?.querySelector?.("[data-guide-tools-hint]");
  const promptsHost = dialog?.querySelector?.("[data-guide-prompts]");
  const closeButton = dialog?.querySelector?.("[data-guide-close]");
  if (!dialog || !grid || !closeButton || typeof dialog.showModal !== "function") return;
  const chapters = [
    ["入门与玩法", "guide"], ["装回酒馆", "download"], ["幕后排雷与按需委托", "chat"],
  ];
  const scenes = [
    ["crest", "角色档案与构筑体检", "/?view=characters", MingdingBuild.reviewGuide],
    ["compass", "主控档案与后世编年", "/?view=protagonist", "兼容原版酒馆多存档世界线、热强化导出与开新档预设，并可将前代功业续写入「后世编年」。"],
    ["castle", "扩展工坊与幕后排雷", "/?view=expansions", "纯世界书扩展档案柜：左树右览分组维护、引用/拷贝双模式与包级演化，落盘自动体检。"],
    ["branch", "四品类演化树与无损切回", "/?view=characters", "角色、主控、事件、扩展均支持点击任意历史节点只读预览旧版内容，一键切回生效指针不生假版本号。"],
    ["rehearsal", "试戏房与角色语料", "/?view=rehearsal", "清洗酒馆预设中的系统指令、保留纯文风对戏；划选满意台词即可一键收进角色语料。"],
    ["compare", "双角对比与战报展板", "/?view=build&compare=1", "并排对照两人的面板、技能、持有与登神长阶；前往「战报展板」还可查看实战走势与同阶试金石。"],
    ["chat", "宽小窗「带去聊天」与聚焦镜", "/?view=characters", "在任意宽小窗右上角「···」点「带去聊天」即可复制精准锚点发给助手；改稿后在右栏聚焦镜直接看到本轮原位笔迹。"],
    ["phone", "手机随身阅读与轻写", "/?view=remote-memory&tab=remote", "同一局域网扫码配对，随时翻阅典籍；解锁轻写后可记灵感便笺、拨风闻状态、改长期偏好。"],
  ];
  const examples = [
    ["新建角色", "想做一名有鲜明弱点的角色。先和我聊身份与动机，聊定后把设定存为角色草稿。"],
    ["主控开场", "请围绕我选的主控，一起设计首幕的困境与同行伙伴，定稿后存进这位主控。"],
    ["自由事件", "我想写一场玩家也可以错过的事件。一起聊触发条件、人物打算和后果，定稿后存为事件草稿。"],
    ["起草或派生扩展包", "我想做一份新的地区/玩法世界书扩展（或从现装扩展派生修订）。先帮我梳理分组和条目框架，落盘到扩展工坊。"],
    ["后世编年续写", "请读取我选定的前代存档与总结世界书/数据库，整理前代事迹与同伴行踪，起草一份后世编年。"],
    ["试戏与角色语料", "安排这两位角色在旅店短暂重逢。与我选出贴合人物口吻的台词后，收进本地编辑稿的角色语料。"],
    ["精简版与事件脉络整理", "请先确认我要整理的角色或事件，保留原文，整理角色构筑精简版或按分幕整理事件脉络，并保存到本机。"],
    ["定制化百局战报模拟", "请与我确定对战角色、策略和需要单独处理的专属机制，核对专属机制补丁后跑一百局，保存战报并说明哪些效果已计入。"],
    ["事件触发条件核查与分支试跑", "请对照事件原文和当前存档，列出已满足与缺少的条件，试走可用分支。"],
    ["扩展覆写冲突与 MVU 变量防撞车", "请对照现装世界书核查这份扩展草案，列出覆写冲突和可能重名的 MVU 变量。"],
    ["世界书触发与 Token 透视", "请用最近一段对话试读这份扩展，找出漏触发的条目，并告诉我常驻条目占多少 Token。"],
    ["全库一致性巡检与查重", "请检查全库引用、触发词和信号，或对照原创角色与写作母题帮我防撞车避雷。"],
    ["制作工坊投稿包", "请读取我选中的作品，先拟好投稿说明并保存草稿，我会在工坊投稿打包里核对后导出。"],
  ];
  const nav = dialog.querySelector(".guide-tabs");
  nav.innerHTML = chapters.map(([name, glyph], i) =>
      `<button class="studio-action" type="button" data-guide-section="${i}">${cabinetIcon(glyph, 16)}${name}</button>`).join("");
  function openChapter(index) {
    for (const [i, button] of [...nav.children].entries()) button.setAttribute("aria-pressed", String(i === index));
    grid.hidden = index !== 0;
    toolsHint.hidden = index !== 1;
    promptsHost.hidden = index !== 2;
    dialog.querySelector(".guide-body").scrollTop = 0;
  }
  grid.innerHTML = scenes.map(([glyph, title, href, detail]) =>
    `<article><h3><a class="studio-action" href="${esc(href)}">${cabinetIcon(glyph, 17)}${esc(title)}</a></h3><p>${esc(detail)}</p></article>`
  ).join("") + `<article class="guide-glossary"><h3>通俗词典</h3><p>原始条目是酒馆加载的原文。本地编辑稿是你在这里修改的副本。触发词决定条目何时出现，Token 是条目占用的上下文长度单位。</p></article>`;
  toolsHint.innerHTML = StudioPrompt.installSteps() + StudioPrompt.installSteps("preset");
  promptsHost.innerHTML = `<div class="guide-prompts-grid">${examples.map(([name, prompt]) =>
    `<article class="guide-prompt-card"><h3>${esc(name)}</h3><p>${esc(prompt)}</p>${StudioPrompt.button("复制委托口令", prompt)}</article>`).join("")}</div>`;
  nav.addEventListener("click", event => {
    const target = event.target.closest("[data-guide-section]");
    if (target) openChapter(Number(target.dataset.guideSection));
  });
  openChapter(0);
  const selfUpdateHost = dialog.querySelector("[data-guide-self-update]");
  window.StudioSelfUpdate?.initBadge?.();
  for (const button of document.querySelectorAll("[data-guide-open]")) {
    button.addEventListener("click", () => {
      document.querySelector("[data-mobile-nav-toggle][aria-expanded=true]")?.click();
      dialog.showModal();
      if (selfUpdateHost) window.StudioSelfUpdate?.mountGuideUpdate?.(selfUpdateHost);
    });
  }
  closeButton.addEventListener("click", () => dialog.close());
  grid.addEventListener("click", event => {
    if (event.target.closest("a")) dialog.close();
  });
  let pressedBackdrop = false;
  const isBackdrop = event => {
    if (event.target !== dialog) return false;
    const rect = dialog.getBoundingClientRect();
    return event.clientX < rect.left || event.clientX >= rect.right || event.clientY < rect.top || event.clientY >= rect.bottom;
  };
  dialog.addEventListener("pointerdown", event => { pressedBackdrop = isBackdrop(event); });
  dialog.addEventListener("click", event => {
    if (pressedBackdrop && isBackdrop(event)) dialog.close();
    pressedBackdrop = false;
  });
}

function formatDate(value) {
  const date = new Date(value);
  return value && Number.isFinite(date.getTime()) ? dateFormat.format(date) : "";
}

function savedScopes(endpoint, body) {
  if (!body || body.previewOnly) return null;
  if (endpoint === "dossier-exception") return ["preferences","showcase","dossiers"];
  if (endpoint === "preferences" || /^(?:wo30|remote-memory)\/memory\/(preference(?:\/(delete|promote))?|upsert_motif|delete_motif|tag_character_motifs)$/.test(endpoint)) return ["preferences"];
  if (endpoint === "protagonist" || endpoint === "protagonist/action" && !["growth_view", "legacy_preview"].includes(body.action)) return ["protagonists"];
  if (["record", "decision", "decisions", "dossier-manage"].includes(endpoint)) return ["dossiers"];
  if (endpoint === "portrait-override") return ["dossiers", "reading"];
  if (endpoint === "wo33/condensed/reset" || endpoint === "condensed/reset") return ["condensed"];
  if (endpoint === "workshop/expansion/save" || endpoint === "workshop/expansion/delete") return ["expansions"];
  if (endpoint === "showcase/rename") return ["showcase", "dossiers"];
  if (endpoint === "report-blocks") return ["showcase"];
  if (endpoint === "reading-arrangement" && ["reset","apply"].includes(body.action)) return ["reading"];
  return null;
}
function request(endpoint, options = {}) {
  const scopes = savedScopes(endpoint, options.body);
  const send = () => sendStudioRequest(endpoint,options);
  return scopes && globalThis.StudioSync ? globalThis.StudioSync.withWrite(scopes,send) : send();
}
async function sendStudioRequest(endpoint, { params, body, signal, method = "POST" } = {}) {
  const response = await fetch(`/api/studio/${endpoint}${params ? `?${query(params)}` : ""}`, body ? {
    method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal,
  } : { cache: "no-store", signal });
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(StudioControls.sourceText(result.error || "命定织谱暂时无法响应。"));
    error.status = response.status;
    throw error;
  }
  return result;
}

function showError(error, root = main) {
  const message = document.createElement("p");
  message.className = "error";
  message.setAttribute("role", "alert");
  message.textContent = error.message || "未能读取，请重试。";
  root.replaceChildren(message);
  if (error.status === 409) {
    const reload = document.createElement("button");
    reload.type = "button";
    reload.textContent = "重新读取";
    reload.addEventListener("click", () => location.reload());
    root.append(reload);
  }
}

const sourceStages = { voice: "voices", voices: "voices", appearance: "appearance", biography: "biography", skills: "skills", combat: "combat", profile: "profile" };

function sourcePageLink(mode, { section, edition, isCharacter = false } = {}) {
  const next = new URLSearchParams(route);
  next.delete("sourceMode");
  next.delete("sourceSection");
  next.delete("panelSection");
  next.delete("tab");
  if (Object.hasOwn(sourceStages, next.get("stage"))) next.delete("stage");
  if (isCharacter) {
    if (["combat", "raw", "evolution"].includes(mode)) next.set("tab", mode);
  } else {
    if (mode === "raw" || mode === "reading") next.set("sourceMode", mode);
    if (section || mode === "skills" || mode === "profile") next.set("sourceSection", section || mode);
  }
  if (edition) next.set("panelFrom", edition);
  return "/?" + next;
}

function sheetReturn(href, label, fromRehearsal = false) {
  return `<a class="sheet-return" href="${esc(href)}"${fromRehearsal ? " data-rehearsal-return" : ""}><span class="sheet-return-arrow" aria-hidden="true">←</span><span class="sheet-return-label">${esc(label)}</span></a>`;
}

function rehearsalPageAction(startHref, extraHtml = "") {
  const primary = startHref ? `<a class="studio-action" href="${esc(startHref)}">${cabinetIcon("rehearsal", 16)}用这版试戏</a>` : "";
  const combined = [primary, extraHtml].filter(Boolean).join("");
  return combined ? `<div class="studio-page-actions">${combined}</div>` : "";
}

function renderCharacterProvenance(copy, panel, edition, mode) {
  const header = document.createElement("div");
  header.className = "character-provenance";
  const { id, facts } = edition;
  if (id === "save" && facts.source) {
    const { line, swipe, refId, mode: saveMode } = facts.source;
    const description = saveMode === "selected" ? "指定存档" : "当前存档";
    const locationLabel = [description, Number.isInteger(line) ? `第 ${line} 行` : "",
      Number.isInteger(swipe) ? `滑选 ${swipe}` : ""].filter(Boolean).join(" · ");
    const item = document.createElement(/^primary_chat:line:\d+$/.test(refId) ? "a" : "span");
    item.textContent = locationLabel;
    if (item.tagName === "A") {
      item.className = "studio-action";
      item.innerHTML = cabinetIcon("history", 15) + esc(locationLabel);
      item.href = `/?${query({ sourceRef: refId, sourceMode: "raw" })}`;
      item.setAttribute("aria-label", `${locationLabel}，查看存档原文`);
    }
    header.append(item);
  } else if (StudioReader.hasCharacterFacts(facts)) {
    const source = document.createElement("span");
    source.textContent = "条目设定";
    header.append(source);
  }
  if (panel.saved && StudioReader.hasCharacterFacts(panel.static)) {
    const target = id === "save" ? "entry" : "save";
    const link = document.createElement("a");
    link.className = "studio-action";
    link.innerHTML = target === "entry" ? cabinetIcon("book", 15) + "查看条目设定" : cabinetIcon("panel", 15) + "查看存档面板";
    link.href = sourcePageLink(mode === "combat" ? "combat" : "persona", { edition: target, isCharacter: true });
    link.dataset.sourceNav = "";
    header.append(link);
  }
  if (header.hasChildNodes()) copy.append(header);
}

function resolvePortraitUrl(portrait) {
  if (!portrait) return "";
  if (typeof portrait === "string") return portrait;
  const key = portrait.key || portrait.portraitKey || "";
  if (/^[a-f0-9]{64}$/.test(key)) return `/api/studio/portrait?key=${key}&variant=card`;
  return portrait.url || "";
}

let latestSourceRedraw;
async function renderSource(sync) {
  const params = { refId: route.get("sourceRef"), dossierId, branchId, stage: route.get("stage") };
  const character = StudioReader.isWorldbookReference(params.refId) && !params.refId.startsWith("candlc_framework:")
    ? request("character-panel", { params: { refId: params.refId, saveRef: route.get("saveRef"), swipe: route.get("swipe") },
      signal: AbortSignal.timeout(6_000) }).catch(() => null) : null;
  const first = await request("source", { params });
  const reading = StudioReader.normalizeReadingView(first.readingArrangement?.readingView || first.readingView, params.refId);
  const panel = StudioReader.verifiedCharacterPanel(await character, first);
  const redraw = next => {
    route = next;
    renderSourceView(params, first, reading, panel);
  };
  if (sync && !sync.canCommit()) return false;
  if (!latestSourceRedraw) StudioReader.bindSourceNavigation(main, next => latestSourceRedraw(next));
  latestSourceRedraw = redraw;
  redraw(new URLSearchParams(location.search));
}

function classifyNonCharacterSource(first, params) {
  const arrKind = first?.readingArrangement?.kind || "";
  const title = String(first?.title || "");
  const sourceLabel = String(first?.source_label || "");
  if (arrKind === "event" || /[\[【]事件[\]】]|(?:^|·)事件/.test(title)) {
    return { label: "事件条目", nav: "events" };
  }
  if (/扩展|DLC|模组/i.test(title) || /扩展/.test(sourceLabel)) {
    return { label: "扩展条目", nav: "expansions" };
  }
  if (/规则|协议|战斗/.test(title) || String(params?.refId || "").startsWith("candlc_framework:")) {
    return { label: "规则条目", nav: "__worldbook_entry__" };
  }
  return { label: "世界书条目", nav: "__worldbook_entry__" };
}

function renderSourceView(params, first, reading, panel) {
  const preference = route.get("panelFrom");
  const rawTab = route.get("tab");
  const sourceMode = route.get("sourceMode");
  const panelSection = route.get("panelSection");
  const rawStage = route.get("stage");
  const wantsCombatHint = rawTab === "combat" || panelSection === "skills"
    || rawStage === "combat" || rawStage === "skills" || route.get("sourceSection") === "skills";
  const hasSaveFallback = Boolean(panel?.buildFallback?.sourceLabel);
  const edition = panel && StudioReader.shownCharacterEdition(panel, wantsCombatHint && hasSaveFallback ? "save" : preference);
  const hasBuild = Boolean(hasSaveFallback || MingdingBuild.hasCharacterBuild(edition?.facts));
  const rawPlan = edition && MingdingBuild.characterPlan(edition.facts);
  const plan = rawPlan ? { ...rawPlan, exceptionEditable: true } : null;
  const skills = plan?.skills || [];
  const profile = edition?.facts.profile || [];
  const section = route.get("sourceSection")?.trim()
    || (Object.hasOwn(sourceStages, rawStage) ? sourceStages[rawStage] : null)
    || (["profile", "skills"].includes(panelSection) ? panelSection : null);
  const skill = StudioReader.skillFor(skills, section);
  const profileField = StudioReader.characterProfileField(profile, section === "appearance" ? "外貌特质" : section);
  const requestedReading = sourceMode === "reading";
  const linkedDossier = panel?.linkedDossier || null;
  const hasEvolution = Boolean(linkedDossier?.hasEvolutionTree);

  let mode;
  if (panel) {
    if (rawTab === "raw" || sourceMode === "raw") mode = "raw";
    else if ((rawTab === "evolution" || rawTab === "versions") && hasEvolution) mode = "evolution";
    else if (wantsCombatHint || (sourceMode !== "reading" && Boolean(skill))) mode = "combat";
    else mode = "persona";
  } else {
    mode = sourceMode === "raw" || rawTab === "raw" ? "raw" : "reading";
  }

  const raw = mode === "raw";
  const sourceTitle = (panel && panel.characterName) || (!raw && reading?.title) || first.title;
  StudioPage.title(sourceTitle);
  const entryMeta = panel ? null : classifyNonCharacterSource(first, params);
  if (entryMeta) {
    highlightStudioNavigation(entryMeta.nav, entryMeta.label);
  } else {
    highlightStudioNavigation();
  }

  const items = [];
  if (panel) {
    items.push(["人物设定", "persona", "panel"]);
    items.push(["战斗构筑", "combat", "crest"]);
    items.push(["原始条目", "raw", "dossier"]);
    if (hasEvolution) items.push(["版本与演化", "evolution", "branch"]);
  } else if (reading) {
    items.push(["阅读版", "reading", "book"], ["原始条目", "raw", "dossier"]);
  }

  const modes = items.length ? `<nav class="source-modes" aria-label="${panel ? "角色内容分区" : "来源阅读方式"}">${items.map(([label, target, icon]) =>
    `<a class="source-mode studio-action" data-source-nav href="${esc(sourcePageLink(target, { isCharacter: Boolean(panel) }))}"${mode === target ? ' aria-current="page"' : ""}>${cabinetIcon(icon, 15)}${label}</a>`
  ).join("")}</nav>` : "";

  const provenanceText = `${esc(first.source_label)}${first.sourceIncomplete ? " · 留存记录有截断" : ""}`;
  const provenance = panel
    ? `<p class="quiet">${provenanceText}</p>`
    : `<div class="source-entry-meta"><span class="source-entry-kind-badge">${esc(entryMeta.label)}</span><p class="quiet">${provenanceText}</p></div>`;
  const rehearsalReturn = typeof MingdingRehearsal !== "undefined" ? MingdingRehearsal.returnHref?.(route) : null;
  const back = rehearsalReturn ? sheetReturn(rehearsalReturn, "返回试戏房", true)
    : dossierId ? sheetReturn(dossierLink(), "返回角色档案")
    : panel ? sheetReturn("/", "返回角色名录") : "";

  const reviseAction = panel
    ? (linkedDossier?.dossierId
      ? `<a class="studio-action" href="/?${query({ dossier: linkedDossier.dossierId, branch: linkedDossier.branchId && linkedDossier.branchId !== "main" ? linkedDossier.branchId : null })}" data-source-revise-link>${cabinetIcon("pencil", 15)}继续编辑修订稿</a>`
      : `<button type="button" class="studio-action" data-source-open-revision="${esc(params.refId)}">${cabinetIcon("pencil", 15)}基于此角色开始修订</button>`)
    : "";
  const exemptionSlotHtml = panel ? '<span data-exemption-slot></span>' : "";
  const rehearsalLink = rehearsalPageAction(
    !rehearsalReturn && panel && "/?" + query({ view: "rehearsal", sourceRef: params.refId, contentSHA256: first.contentSHA256 }),
    [reviseAction, exemptionSlotHtml].filter(Boolean).join("")
  );

  const articleClass = panel ? (mode === "raw" ? "reading-copy" : "character-panel") : "reading-copy";
  const headingInner = panel
    ? `<div class="character-page-heading-main"><h1>${esc(sourceTitle)}</h1>${provenance}</div>${rehearsalLink}`
    : `${provenance}<h1>${esc(sourceTitle)}</h1>`;
  main.innerHTML = `${back}<header class="page-heading${panel ? " character-page-heading" : ""}">${headingInner}</header>${modes}${panel ? "" : rehearsalLink}
    <article class="${articleClass}"></article>`;

  if (panel) {
    globalThis.StudioPreferences?.mount(main.querySelector(".studio-page-actions [data-exemption-slot]"), {
      sourceRef: params.refId,
      projectName: sourceTitle,
    });
  }

  const openRevisionBtn = main.querySelector("[data-source-open-revision]");
  if (openRevisionBtn) {
    openRevisionBtn.addEventListener("click", async () => {
      if (openRevisionBtn.disabled) return;
      openRevisionBtn.disabled = true;
      const prevHtml = openRevisionBtn.innerHTML;
      openRevisionBtn.textContent = "正在开启修订稿…";
      try {
        const res = await request("dossier-manage", { body: { action: "open_from_source", sourceRef: params.refId } });
        const nextUrl = res.dossierId
          ? `/?${query({ dossier: res.dossierId })}`
          : (typeof res.url === "string" && res.url.startsWith("/") && !res.url.startsWith("//") ? res.url : "/");
        location.assign(nextUrl);
      } catch (error) {
        openRevisionBtn.disabled = false;
        openRevisionBtn.innerHTML = prevHtml;
        const tip = document.createElement("p");
        tip.className = "error";
        tip.setAttribute("role", "alert");
        tip.textContent = error.message || "开启修订稿失败，请重试。";
        openRevisionBtn.closest(".studio-page-actions")?.after(tip);
      }
    });
  }

  const copy = main.querySelector("article");
  if (panel && mode !== "persona" && route.get("portrait") !== "none") {
    StudioReader.renderCharacterHeadingPortrait(main.querySelector("h1"), panel);
  }

  // 1) 酒馆现装角色：人物设定（名片 → 人物关系图 → 完整阅读正文）
  if (panel && mode === "persona") {
    renderCharacterProvenance(copy, panel, edition, mode);
    const overview = route.get("portrait") === "none"
      ? { ...panel, portrait: null, gallery: [] }
      : { ...panel, sourceRef: panel.sourceRef || route.get("sourceRef") };
    StudioReader.renderCharacterOverview(copy, overview, edition, route.get("portrait") === "none" ? undefined : {
      targetKey: overview.sourceRef,
      characterName: panel.characterName,
      onSaved: () => renderSource(),
    });

    const relations = document.createElement("div");
    copy.append(relations);
    MingdingCharacterRelations.mount(relations, {
      refId: params.refId, saveRef: route.get("saveRef"), swipe: route.get("swipe"),
    });

    if (reading) {
      const readingWrap = document.createElement("section");
      readingWrap.className = "character-unified-reading";
      readingWrap.setAttribute("aria-label", "角色完整设定正文");
      if (edition.id === "save") {
        const basis = document.createElement("p");
        basis.className = "character-reading-basis";
        basis.textContent = "正文依据：酒馆世界书条目原文";
        readingWrap.append(basis);
      }
      const note = StudioReader.readingNote(reading);
      if (note) {
        const hint = document.createElement("p");
        hint.className = "source-reader-note";
        hint.textContent = note;
        readingWrap.append(hint);
      }
      const readingBody = document.createElement("div");
      readingBody.className = "reading-copy character-reading-body";
      readingBody.hidden = reading.sections.length === 0;
      readingWrap.append(readingBody);
      copy.append(readingWrap);
      if (reading.sections.length) {
        StudioReader.renderReading(readingBody, reading, StudioReader.characterReadingLinks(reading, panel));
      }
      MingdingReadingArrangement.mount(readingBody, first, { mode: "reading", onChanged: () => renderSource() });

      const readingSection = StudioReader.characterReadingRequest(section, reading, panel);
      if (profileField) {
        const headings = [...copy.querySelectorAll(".character-profile-section h2")];
        const target = headings.find(heading => heading.textContent === profileField.label);
        if (target) { target.tabIndex = -1; target.focus(); }
        else if (readingSection) StudioReader.openRequestedSection(readingBody, readingSection);
      } else if (readingSection) {
        StudioReader.openRequestedSection(readingBody, readingSection);
      } else if (requestedReading) {
        readingWrap.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth", block: "start" });
      }
    }
    return;
  }

  // 2) 酒馆现装角色：战斗构筑（非弹窗双栏构筑工作台）
  if (panel && mode === "combat") {
    renderCharacterProvenance(copy, panel, edition, mode);
    if (!hasBuild) {
      copy.insertAdjacentHTML("beforeend", `<section class="detail-section edition-empty">
        <h2>此角色暂未解析到战斗构筑</h2>
        <p>该酒馆条目目前没有可识别的战斗面板或技能表；你可以先查看「原始条目」，或基于此角色开启修订稿补充战斗构筑。</p>
      </section>`);
      return;
    }
    const board = { title: `${sourceTitle} · 战斗构筑`, characterName: sourceTitle, sourceRef: params.refId, lifeTier: plan?.lifeTier, plans: [plan] };
    const contents = document.createElement("div");
    contents.className = "character-skills build-character-skills";
    copy.append(contents);
    const tierNum = Number(plan?.lifeTier);
    const sidebar = {
      portraitUrl: route.get("portrait") === "none" ? "" : resolvePortraitUrl(panel.portrait),
      portraitFallbackUrl: route.get("portrait") === "none" ? "" : (panel.portrait?.url || ""),
      title: sourceTitle,
      subtitle: first.source_label || "",
      badges: Number.isInteger(tierNum) && tierNum >= 1 && tierNum <= 7 ? [{ label: MingdingCharacterDirectory.tierLabel(tierNum), tier: tierNum }] : [],
      sourceBadge: edition.id === "save" && panel.buildFallback?.sourceLabel
        ? panel.buildFallback.sourceLabel
        : (edition.id === "save" ? "当前存档面板构筑" : "条目设定构筑"),
      tacticsHref: MingdingBuild.tacticsLink(board, { kind: "tavern", id: params.refId, title: sourceTitle }),
    };
    MingdingBuild.mount(contents, board, {
      compliance: edition.facts.buildCompliance,
      preferSkills: true,
      skillName: skill?.name,
      sourceRef: params.refId,
      hideReviseAction: true,
      layout: "split",
      sidebar,
      collectContext: { sourceRef: params.refId, sourceName: sourceTitle, sourceTier: plan?.lifeTier },
    });
    return;
  }

  // 3) 酒馆现装角色：版本与演化（共享演化树与就地对比）
  if (panel && mode === "evolution" && hasEvolution) {
    const evoSlot = document.createElement("section");
    evoSlot.className = "character-evolution-workspace";
    evoSlot.dataset.sourceEvolutionSlot = "";
    copy.append(evoSlot);
    window.MingdingLineage?.mountEvolutionWorkspace?.(evoSlot, {
      sourceRef: params.refId,
      dossierId: linkedDossier.dossierId,
      branchId: linkedDossier.branchId || "main",
      characterName: sourceTitle,
      linkedDossier,
      request,
      isInstalledView: true,
    });
    return;
  }

  // 4) 非角色世界书条目：阅读版
  if (!panel && reading && !raw) {
    const note = StudioReader.readingNote(reading);
    if (note) {
      const hint = document.createElement("p");
      hint.className = "source-reader-note";
      hint.textContent = note;
      copy.before(hint);
    }
    copy.hidden = reading.sections.length === 0;
    StudioReader.renderReading(copy, reading, StudioReader.characterReadingLinks(reading, panel));
    MingdingReadingArrangement.mount(copy, first, { mode: "reading", onChanged: () => renderSource() });
    const readingSection = StudioReader.characterReadingRequest(section, reading, panel);
    if (readingSection && !StudioReader.openRequestedSection(copy, readingSection)) {
      const missing = document.createElement("p");
      missing.className = "source-reader-note";
      missing.textContent = "没有找到可直接定位的章节，可继续查看阅读版或原始条目。";
      copy.before(missing);
    }
    return;
  }

  // 5) 原始条目（角色第 3 签 & 非角色原件模式）
  if (!panel && !raw && first.readingArrangement?.refId) {
    MingdingReadingArrangement.mount(copy, first, { mode: "reading", onChanged: () => renderSource() });
  }
  const format = raw ? { bodyFormat: "text" } : first;
  let text = first.content;
  if (raw) {
    copy.classList.add("source-original");
    const rawBar = document.createElement("div");
    rawBar.className = "character-raw-tools";
    rawBar.innerHTML = `<button type="button" class="studio-action" data-source-raw-copy>${cabinetIcon("copy", 15)}复制原始条目</button>
      <p role="status" data-source-raw-status></p>`;
    copy.before(rawBar);
    const copyBtn = rawBar.querySelector("[data-source-raw-copy]");
    const copyStatus = rawBar.querySelector("[data-source-raw-status]");
    copyBtn?.addEventListener("click", async () => {
      copyBtn.disabled = true;
      try {
        await MingdingEdition.copyEntryBody(document, text);
        copyStatus.textContent = "已复制当前已载入的原始条目源码。";
      } catch (error) {
        copyStatus.textContent = error.message || "未能写入剪贴板，请手动选中复制。";
      } finally {
        copyBtn.disabled = false;
      }
    });
  }
  StudioReader.render(copy, text, format);
  if (first.nextOffset == null) return;
  let offset = first.nextOffset;
  const pagination = document.createElement("div");
  pagination.className = "source-pagination";
  const more = document.createElement("button");
  more.type = "button";
  more.textContent = "继续读原文";
  const status = document.createElement("p");
  status.className = "source-reader-note";
  status.setAttribute("role", "status");
  status.tabIndex = -1;
  more.addEventListener("click", async () => {
    const hadFocus = document.activeElement === more;
    more.disabled = true;
    status.textContent = "正在读取原文…";
    try {
      const next = await request("source", { params: { ...params, offset } });
      if (next.contentSHA256 !== first.contentSHA256) throw new Error("来源已更新，请刷新后阅读最新版。");
      text += next.content;
      StudioReader.render(copy, text, format);
      offset = next.nextOffset;
      status.textContent = offset == null ? "已读到原文末尾。" : "";
      if (offset == null) more.remove();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      more.disabled = false;
      if (hadFocus && document.activeElement === document.body) (offset == null ? status : more).focus({ preventScroll: true });
    }
  });
  pagination.append(more, status);
  main.append(pagination);
}

let studioSession = { isRemote: false, readOnly: false };
let cachedWorldlines = null;
let cachedCharacterIndex = null;

async function ensureStudioSession() {
  try {
    studioSession = await request("remote-session");
  } catch {
    studioSession = { isRemote: false, readOnly: false };
  }
  (typeof window !== "undefined" ? window : globalThis).StudioMemory?.syncRemoteIndicators?.(studioSession);
  return studioSession;
}

const REMOTE_READONLY_HINT_VIEWS = new Set([
  "expansions", "workshop", "events", "era-legacy", "lorebook-sim", "consistency-lab", "merge", "rehearsal",
]);

function mountRemoteReadonlyBar(container, activeView) {
  if (!container || !studioSession?.isRemote) return;
  if (!REMOTE_READONLY_HINT_VIEWS.has(activeView)) return;
  if (container.querySelector("[data-studio-remote-readonly-bar]")) return;
  const bar = document.createElement("aside");
  bar.className = "studio-remote-readonly-bar";
  bar.dataset.studioRemoteReadonlyBar = activeView;
  bar.setAttribute("role", "note");
  const modeText = studioSession.readOnly === false ? "手机轻写已开放" : "手机只读阅览中";
  bar.innerHTML = `<span>${modeText} · 本页编辑、保存与导出请在电脑端操作。</span><a href="/?view=remote-memory&amp;tab=remote">查看手机权限 ›</a>`;
  const heading = container.querySelector(".page-heading, .studio-banner");
  if (heading && heading.parentNode === container) {
    heading.insertAdjacentElement("afterend", bar);
  } else {
    container.prepend(bar);
  }
}

async function fetchWorldlines(params = {}, signal) {
  const hasFilter = Boolean(params?.sourceRef || params?.dossierId || params?.name);
  try {
    const res = await request("worldlines", { params, signal });
    if (Array.isArray(res?.worldlines)) {
      if (!hasFilter) cachedWorldlines = res;
      return res;
    }
  } catch { /* fallback below */ }
  if (!hasFilter && cachedWorldlines) return cachedWorldlines;
  return {
    defaultSaveId: "__entry_only__",
    hasSaveData: false,
    worldlines: [{ saveId: "__entry_only__", label: "仅看世界书原设", kind: "entry_only" }],
  };
}

function normalizeWorldlinesForUi(list) {
  if (!Array.isArray(list)) return [];
  return list.map(item => ({
    saveId: item.saveId ?? item.id ?? "",
    id: item.saveId ?? item.id ?? "",
    label: item.label || item.protagonistName || "世界线",
    kind: item.kind || (item.saveId === "__entry_only__" ? "entry_only" : "tavern_save"),
    protagonistName: item.protagonistName || "",
    avatarUrl: item.avatarUrl || "",
    floorCount: item.floorCount,
    hasCharacter: item.hasCharacter,
    isDefault: Boolean(item.isDefault),
  }));
}

function formatRawSourceTitle(refId) {
  const m = /^primary_chat:line:(\d+)$/i.exec(String(refId || "").trim());
  if (m) return `存档状态 · 第 ${m[1]} 楼`;
  return "原始条目源码";
}

function openRawSourceInSheet(refId, { push = true, title = "", baseUrl } = {}) {
  const cleanRef = String(refId || "").trim();
  if (!cleanRef) return;
  openCharacterInSheet({
    sourceRef: cleanRef,
    tab: "raw",
    isRawSource: true,
    title: title || formatRawSourceTitle(cleanRef),
  }, { push, baseUrl });
}

function mountWorldlineBar(container, { worldlines = [], hasSaveData, activeSaveId = "", panel = null, edition = null, onChange, signal } = {}) {
  const list = normalizeWorldlinesForUi(worldlines);
  const realSaves = list.filter(item => item.saveId && item.saveId !== "__entry_only__");
  const hasSavedEdition = Boolean(panel?.saved);
  if (hasSaveData === false) return null;
  if (!realSaves.length && !hasSavedEdition) return null;

  const bar = document.createElement("div");
  bar.className = "codex-worldline-bar";
  bar.dataset.codexWorldlineBar = "true";

  const options = list.length ? list : [
    { saveId: "__entry_only__", label: "仅看世界书原设" },
    ...(hasSavedEdition ? [{ saveId: "", label: "当前存档世界线" }] : []),
  ];
  const validValues = new Set(options.map(item => String(item.saveId)));
  const currentValue = (activeSaveId && validValues.has(String(activeSaveId)))
    ? activeSaveId
    : (edition?.id === "entry" && validValues.has("__entry_only__")
      ? "__entry_only__"
      : (options.find(w => w.isDefault)?.saveId ?? options[0]?.saveId ?? ""));

  let metaHtml = "";
  if (edition?.id === "save" && edition.facts?.source) {
    const { line, swipe, refId } = edition.facts.source;
    const parts = [Number.isInteger(line) ? `第 ${line} 楼` : "", Number.isInteger(swipe) ? `滑选 ${swipe}` : ""].filter(Boolean);
    const labelText = parts.length ? `存档状态（${parts.join(" · ")}）` : "当前存档状态";
    metaHtml = /^primary_chat:line:\d+$/.test(refId || "")
      ? `<a href="/?${query({ sourceRef: refId, sourceMode: "raw" })}" data-open-raw-source="${esc(refId)}">${esc(labelText)}</a>`
      : esc(labelText);
  } else if (currentValue === "__entry_only__") {
    metaHtml = "条目原设（不含存档进度）";
  } else {
    const matched = options.find(w => w.saveId === currentValue);
    if (matched?.floorCount) metaHtml = `共 ${matched.floorCount} 楼`;
  }

  const selectHtml = StudioControls.select({
    label: "切换存档世界线",
    value: currentValue,
    options: options.map(item => ({ value: item.saveId, label: item.label })),
    attrs: { "data-worldline-select": "true" },
  });

  bar.innerHTML = `<span class="codex-worldline-icon" aria-hidden="true">${cabinetIcon("globe", 15)}</span>
    <div class="codex-worldline-control">${selectHtml}</div>
    ${metaHtml ? `<span class="codex-worldline-meta">${metaHtml}</span>` : ""}`;

  const comboEl = bar.querySelector("[data-worldline-select]");
  comboEl?.addEventListener("change", () => {
    onChange?.(comboEl.value);
  }, { signal });

  bar.querySelector("[data-open-raw-source]")?.addEventListener("click", ev => {
    ev.preventDefault();
    const ref = ev.currentTarget.dataset.openRawSource;
    if (ref) openRawSourceInSheet(ref, { push: true });
  }, { signal });

  container.prepend(bar);
  return bar;
}

function triggerProjectExemptionModal({ projectId, sourceRef, projectName }) {
  if (studioSession?.isRemote || !globalThis.StudioPreferences?.mount) return;
  const host = document.createElement("span");
  host.hidden = true;
  host.style.display = "none";
  document.body.append(host);
  globalThis.StudioPreferences.mount(host, { projectId, sourceRef, projectName });
  const btn = host.querySelector("button");
  if (btn) {
    btn.hidden = false;
    btn.click();
    setTimeout(() => host.remove(), 500);
  } else {
    host.remove();
  }
}

async function resolveTargetByName(name, signal) {
  const clean = String(name || "").trim();
  if (!clean) return null;
  try {
    if (!cachedCharacterIndex) {
      const [dosRes, tavRes] = await Promise.all([
        request("dossiers", { signal }).catch(() => ({ dossiers: [] })),
        request("tavern-characters", { signal }).catch(() => ({ characters: [] })),
      ]);
      cachedCharacterIndex = {
        dossiers: dosRes?.dossiers || [],
        characters: tavRes?.characters || [],
      };
    }
    const norm = s => String(s || "").normalize("NFKC").trim().toLowerCase();
    const targetKey = norm(clean);
    const dos = cachedCharacterIndex.dossiers.find(d => d.kind !== "event" && norm(d.name) === targetKey);
    if (dos) return { dossierId: dos.dossier_id, branchId: "main", title: dos.name };
    const tav = cachedCharacterIndex.characters.find(c => norm(c.name) === targetKey || norm(MingdingCharacterDirectory?.cleanCharacterName?.(c) || "") === targetKey);
    if (tav) return { sourceRef: tav.sourceRef, title: tav.name };
  } catch { /* ignore */ }
  return null;
}

function handleOpenCharacterCard(target, { push = true } = {}) {
  if (!target) return;
  const openTarget = resolved => {
    if (window.CodexFocusFrame?.isActive?.()) {
      const nextUrl = buildCharacterUrl(resolved, resolved.tab || "persona", resolved.saveId || "") + "&mode=focus";
      try { history.replaceState(null, "", nextUrl); } catch { /* ignore */ }
      mountCharacterInFocusFrame(resolved);
      return;
    }
    openCharacterInSheet(resolved, { push });
  };
  if (target.dossierId) {
    openTarget({ dossierId: target.dossierId, branchId: target.branchId || "main", title: target.name || target.title });
    return;
  }
  if (target.sourceRef) {
    openTarget({ sourceRef: target.sourceRef, title: target.name || target.title });
    return;
  }
  if (target.viewURL && typeof target.viewURL === "string") {
    try {
      const parsed = new URL(target.viewURL, location.origin);
      const d = parsed.searchParams.get("dossier");
      const r = parsed.searchParams.get("sourceRef");
      if (d) { openTarget({ dossierId: d, branchId: parsed.searchParams.get("branch") || "main", title: target.name }); return; }
      if (r) { openTarget({ sourceRef: r, title: target.name }); return; }
      if (parsed.searchParams.get("view") === "protagonist") {
        const proId = parsed.searchParams.get("protagonist") || "";
        const saveId = parsed.searchParams.get("save") || "";
        if ((proId || saveId) && window.MingdingProtagonist?.openProtagonistInSheet && window.CodexSheet) {
          window.MingdingProtagonist.openProtagonistInSheet(
            { protagonistId: proId, saveId, tab: parsed.searchParams.get("tab") || "" },
            { push, request, esc, query },
          );
          return;
        }
        location.assign(parsed.pathname + parsed.search);
        return;
      }
    } catch { /* fallback */ }
  }
  if (target.name) {
    resolveTargetByName(target.name).then(found => {
      if (found) openTarget(found);
    });
  }
}

function buildCharacterUrl(target, activeTab, activeSaveId) {
  const params = {};
  if (target.dossierId) {
    params.dossier = target.dossierId;
    if (target.branchId && target.branchId !== "main") params.branch = target.branchId;
  } else if (target.sourceRef) {
    params.sourceRef = target.sourceRef;
  }
  if (activeTab && activeTab !== "persona") params.tab = activeTab;
  if (activeSaveId) params.saveId = activeSaveId;
  return "/?" + query(params);
}

function renderFocusMicroCard({ name = "", portrait = null, tier = null, summary = "", sourceRef = "", sourceTitle = "" } = {}) {
  const key = portrait?.key || portrait?.portraitKey || "";
  const url = portrait?.url || "";
  const hasArt = /^[a-f0-9]{64}$/.test(key) || /^https?:\/\//i.test(url);
  const firstLetter = Array.from(name || "").find(ch => /[\p{L}\p{N}]/u.test(ch))?.toUpperCase() || "✦";
  const tierNum = Number(tier);
  const tierText = Number.isInteger(tierNum) && tierNum >= 1 && tierNum <= 7
    ? MingdingCharacterDirectory.tierLabel(tierNum)
    : (typeof tier === "string" && tier.trim() ? tier.trim() : "");
  return `<section class="codex-focus-micro-card" data-focus-micro-card aria-label="角色速览">
    <span class="codex-focus-micro-avatar" aria-hidden="true">
      <span class="codex-focus-micro-letter">${esc(firstLetter)}</span>
      ${hasArt ? `<img alt="" loading="eager" decoding="async" data-focus-micro-img data-portrait-key="${esc(key)}" data-portrait-url="${esc(url)}">` : ""}
    </span>
    <div class="codex-focus-micro-main">
      <div class="codex-focus-micro-title-row">
        <strong>${esc(name || "角色")}</strong>
        ${tierText ? `<span class="codex-focus-micro-tier"${Number.isInteger(tierNum) ? ` data-tier="${tierNum}"` : ""}>${esc(tierText)}</span>` : ""}
      </div>
      ${summary ? `<p class="codex-focus-micro-summary">${esc(summary)}</p>` : ""}
    </div>
    ${sourceRef ? `<a class="codex-focus-micro-link" href="/?${query({ sourceRef, panelFrom: "entry" })}" title="${esc(sourceTitle || "查看原件基线")}">${cabinetIcon("book", 13)}<span>原件</span></a>` : ""}
  </section>`;
}

function bindFocusMicroAvatar(root) {
  const img = root?.querySelector?.("[data-focus-micro-img]");
  if (!img) return;
  const key = img.dataset.portraitKey;
  const url = img.dataset.portraitUrl;
  img.addEventListener("load", () => {
    img.parentElement?.setAttribute("data-loaded", "true");
  }, { once: true });
  StudioReader.loadPortraitImage(
    img,
    /^[a-f0-9]{64}$/.test(key) ? `/api/studio/portrait?key=${key}&variant=thumb` : url,
    url || null,
    () => img.remove(),
  );
}

function buildDossierMicroSummary(dossier) {
  const parts = [];
  const race = extractDossierBasicField(dossier, ["race", "种族"], /^[ \t]*(?:[-*+]\s+)?(?:\*\*)?种族(?:\*\*)?\s*[:：]\s*([^\r\n]+)/m);
  const identity = extractDossierBasicField(dossier, ["identity", "身份"], /^[ \t]*(?:[-*+]\s+)?(?:\*\*)?(?:当前)?身份(?:\*\*)?\s*[:：]\s*([^\r\n]+)/m);
  const career = extractDossierBasicField(dossier, ["career", "profession", "职业"], /^[ \t]*(?:[-*+]\s+)?(?:\*\*)?职业(?:定位)?(?:\*\*)?\s*[:：]\s*([^\r\n]+)/m);
  if (race) parts.push(race);
  if (identity) parts.push(identity);
  else if (career) parts.push(career);
  if (!parts.length && dossier?.summary) parts.push(String(dossier.summary).trim());
  return parts.join(" · ");
}

function buildSourceMicroSummary(panel, edition) {
  const fields = edition?.facts?.fields || panel?.static?.fields || {};
  const parts = [];
  for (const k of ["种族", "身份", "职业", "阵营"]) {
    const v = fields[k];
    if (v && String(v).trim()) parts.push(String(v).trim());
    if (parts.length >= 2) break;
  }
  if (!parts.length && panel?.summary) parts.push(String(panel.summary).trim());
  return parts.join(" · ");
}

function createCharacterShellSpec(target, { focusMode = false, initialTab = null, initialSaveId = "" } = {}) {
  const isRawSourceRef = Boolean(target.isRawSource || /^primary_chat:line:\d+$/i.test(target.sourceRef || ""));
  let state = {
    isDossier: Boolean(target.dossierId),
    isRawSource: isRawSourceRef,
    dossierId: target.dossierId || "",
    branchId: target.branchId || "main",
    sourceRef: target.sourceRef || "",
    versionId: target.versionId || "",
    activeTab: isRawSourceRef ? "raw" : (initialTab || target.tab || "persona"),
    saveId: initialSaveId || target.saveId || "",
    panelFrom: target.panelFrom || "",
    dossier: null,
    combatBuildPage: null,
    sourceFirst: null,
    sourceReading: null,
    sourcePanel: null,
    worldlines: [],
    hasSaveData: undefined,
    buildHandle: null,
    readingController: null,
    pendingLocate: null,
    loading: true,
    loadedKey: "",
  };

  async function loadData(signal, { forceReload = false } = {}) {
    const key = `${state.dossierId}|${state.branchId}|${state.sourceRef}|${state.saveId}|${state.activeTab}`;
    if (!forceReload && state.loadedKey === key && (state.dossier || state.sourceFirst)) return;

    if (state.isRawSource) {
      const first = await request("source", { params: { refId: state.sourceRef }, signal });
      state.sourceFirst = first;
      state.sourceReading = null;
      state.sourcePanel = null;
      state.worldlines = [];
      state.hasSaveData = false;
      state.loadedKey = key;
      state.loading = false;
      return;
    }

    const wlPromise = fetchWorldlines({
      dossierId: state.dossierId || undefined,
      sourceRef: state.sourceRef || undefined,
      name: target.name || target.title || undefined,
    }, signal);

    if (state.isDossier) {
      const stage = ["combat", "raw"].includes(state.activeTab) ? (state.activeTab === "raw" ? "export" : "combat") : undefined;
      const dossierPromise = request("dossier", {
        params: { dossierId: state.dossierId, branchId: state.branchId, stage },
        signal,
      });
      const combatPromise = (state.activeTab === "combat" || (focusMode && state.activeTab === "persona"))
        ? request("showcase", { params: { view: "build", dossierId: state.dossierId, branchId: state.branchId }, signal }).catch(err => ({
          emptyMessage: err?.message || "暂未读取到此方向的构筑数据。",
          value: { plans: [] },
        }))
        : Promise.resolve(state.combatBuildPage);
      const [dossier, combatBuildPage, wlRes] = await Promise.all([dossierPromise, combatPromise, wlPromise]);
      state.dossier = dossier;
      state.combatBuildPage = combatBuildPage;
      state.worldlines = wlRes?.worldlines || [];
      state.hasSaveData = typeof wlRes?.hasSaveData === "boolean"
        ? wlRes.hasSaveData
        : state.worldlines.some(w => (w.saveId || w.id) && (w.saveId || w.id) !== "__entry_only__");
      if (!state.saveId && wlRes?.defaultSaveId) state.saveId = wlRes.defaultSaveId;
    } else {
      const refId = state.sourceRef;
      const isWb = StudioReader.isWorldbookReference(refId) && !refId.startsWith("candlc_framework:");
      const panelPromise = isWb
        ? request("character-panel", {
          params: {
            refId,
            saveId: state.saveId || undefined,
            saveRef: target.saveRef || undefined,
            swipe: target.swipe || undefined,
          },
          signal,
        }).catch(() => null)
        : Promise.resolve(null);
      const firstPromise = request("source", { params: { refId }, signal });
      const [first, rawPanel, wlRes] = await Promise.all([firstPromise, panelPromise, wlPromise]);
      state.sourceFirst = first;
      state.sourceReading = StudioReader.normalizeReadingView(first.readingArrangement?.readingView || first.readingView, refId);
      state.sourcePanel = StudioReader.verifiedCharacterPanel(rawPanel, first);
      state.worldlines = rawPanel?.worldlines || wlRes?.worldlines || [];
      if (typeof rawPanel?.hasSaveData === "boolean") {
        state.hasSaveData = rawPanel.hasSaveData;
      } else if (typeof wlRes?.hasSaveData === "boolean") {
        state.hasSaveData = wlRes.hasSaveData;
      } else {
        state.hasSaveData = state.worldlines.some(w => (w.saveId || w.id) && (w.saveId || w.id) !== "__entry_only__");
      }
      if (!state.saveId && rawPanel?.activeSaveId) state.saveId = rawPanel.activeSaveId;
    }
    state.loadedKey = key;
    state.loading = false;
  }

  function resolveEffectiveEdition() {
    const panel = state.sourcePanel;
    if (!panel) return null;
    if (state.saveId === "__entry_only__") return StudioReader.shownCharacterEdition(panel, "entry");
    if (state.saveId && panel.saved) return StudioReader.shownCharacterEdition(panel, "save");
    const hasSaveFallback = Boolean(panel?.buildFallback?.sourceLabel);
    const pref = state.activeTab === "combat" && hasSaveFallback ? "save" : state.panelFrom;
    return StudioReader.shownCharacterEdition(panel, pref);
  }

  function resolveTabs() {
    if (state.isRawSource) {
      return [{ id: "raw", label: "原始条目", icon: "dossier" }];
    }
    if (state.isDossier) {
      return [
        { id: "persona", label: "人物设定", icon: "panel" },
        { id: "combat", label: "战斗构筑", icon: "crest" },
        { id: "raw", label: "原始条目", icon: "dossier" },
        { id: "evolution", label: "版本与演化", icon: "branch" },
      ];
    }
    if (state.sourcePanel) {
      const list = [
        { id: "persona", label: "人物设定", icon: "panel" },
        { id: "combat", label: "战斗构筑", icon: "crest" },
        { id: "raw", label: "原始条目", icon: "dossier" },
      ];
      if (state.sourcePanel.linkedDossier?.hasEvolutionTree) {
        list.push({ id: "evolution", label: "版本与演化", icon: "branch" });
      }
      return list;
    }
    if (state.loading && StudioReader.isWorldbookReference(state.sourceRef) && !state.sourceRef.startsWith("candlc_framework:")) {
      return [
        { id: "persona", label: "人物设定", icon: "panel" },
        { id: "combat", label: "战斗构筑", icon: "crest" },
        { id: "raw", label: "原始条目", icon: "dossier" },
      ];
    }
    if (state.sourceReading) {
      return [
        { id: "persona", label: "阅读版", icon: "book" },
        { id: "raw", label: "原始条目", icon: "dossier" },
      ];
    }
    return [{ id: "raw", label: "原始条目", icon: "dossier" }];
  }

  function buildOverflowItems(ctx) {
    const items = [];
    const isRemote = Boolean(studioSession?.isRemote);
    if (state.isRawSource) return items;

    if (state.isDossier && state.dossier) {
      const d = state.dossier;
      items.push({
        id: "rehearsal",
        icon: "rehearsal",
        label: "用这版试戏",
        href: "/?" + query({ dossier: state.dossierId, branch: state.branchId, view: "rehearsal" }),
      });
      if (!isRemote) {
        items.push({
          id: "exemption",
          icon: "feather",
          label: "准则豁免",
          onClick: () => triggerProjectExemptionModal({ projectId: state.dossierId, projectName: d.name }),
        });
      }
      if (state.buildHandle?.buildCondensedAction?.available) {
        items.push({
          id: "condensed",
          icon: "sparkle",
          label: "整理精简版（一次整理全构筑）",
          onClick: () => state.buildHandle.buildCondensedAction.open(),
        });
      }
      if (d.battleReportCount > 0) {
        items.push({
          id: "battles",
          icon: "battle",
          label: `查看关联战报（${d.battleReportCount}）`,
          onClick: () => openDossierBattlesInSheet(d, ctx.signal),
        });
      }
      if (!isRemote) {
        items.push({
          id: "export",
          icon: "download",
          label: "导出世界书 / 条目",
          onClick: () => MingdingEdition.openExportModal(d, request),
        });
        items.push({
          id: "bind-source",
          icon: "branch",
          label: "绑定 / 切换现装基底",
          onClick: () => MingdingEdition.openBindSourceModal(d, request, () => ctx.refresh()),
        });
        items.push({ separator: true });
        items.push({
          id: "delete-dossier",
          icon: "trash",
          label: "删除此草稿",
          danger: true,
          onClick: () => MingdingEdition.openDeleteDossierModal(d, request),
        });
      }
    } else if (state.sourceFirst && state.sourcePanel) {
      const panel = state.sourcePanel;
      const title = panel?.characterName || state.sourceFirst.title || "角色";
      const linked = panel?.linkedDossier;
      items.push({
        id: "rehearsal",
        icon: "rehearsal",
        label: "用这版试戏",
        href: "/?" + query({ view: "rehearsal", sourceRef: state.sourceRef }),
      });
      if (!isRemote) {
        if (linked?.dossierId) {
          items.push({
            id: "view-local-draft",
            icon: "dossier",
            label: "查看本地修订稿",
            onClick: () => openCharacterInSheet({ dossierId: linked.dossierId, branchId: linked.branchId || "main", title }, { push: true }),
          });
        }
        items.push({
          id: "exemption",
          icon: "feather",
          label: "准则豁免",
          onClick: () => triggerProjectExemptionModal({ sourceRef: state.sourceRef, projectName: title }),
        });
      }
      if (state.buildHandle?.buildCondensedAction?.available) {
        items.push({
          id: "condensed",
          icon: "sparkle",
          label: "整理精简版（一次整理全构筑）",
          onClick: () => state.buildHandle.buildCondensedAction.open(),
        });
      }
    }
    return items;
  }

  function applyPendingLocate() {
    const loc = state.pendingLocate;
    if (!loc) return;
    if (state.activeTab === "combat" && state.buildHandle?.locate) {
      state.pendingLocate = null;
      state.buildHandle.locate(loc);
    }
  }

  function buildHealthDescriptor(ctx) {
    if (!state.isDossier && state.sourcePanel) {
      const edition = resolveEffectiveEdition();
      const comp = edition?.facts?.buildCompliance;
      const counts = comp?.counts;
      const red = Number(counts?.red || 0);
      const yellow = Number(counts?.yellow || 0);
      const total = red + yellow;
      if (!total) return null;
      return {
        level: red > 0 ? "red" : "yellow",
        label: red > 0 ? `体检 · ${red} 越界${yellow ? ` · ${yellow} 提醒` : ""}` : `体检 · ${yellow} 项提醒`,
        title: `点击查看构筑体检明细（共 ${total} 项）`,
        onClick: () => {
          const compliance = red > 0 ? "red" : "yellow";
          if (state.activeTab !== "combat") {
            state.pendingLocate = { compliance };
            state.activeTab = "combat";
            ctx.setTab?.("combat");
          } else {
            state.buildHandle?.locate?.({ compliance });
          }
        },
      };
    }
    if (!state.isDossier || !state.dossier || !window.DossierEdition?.summarizeHealth) return null;
    const summary = window.DossierEdition.summarizeHealth(state.dossier);
    if (!summary || !summary.hasIssues) return null;
    return {
      level: summary.tone === "red" ? "red" : "yellow",
      label: summary.label,
      title: `点击展开体检明细（共 ${summary.counts?.total || 0} 项）`,
      onClick: () => {
        window.DossierEdition.openHealthDrawer(state.dossier, null, {
          signal: ctx.signal,
          onLocate(detail) {
            const targetTab = detail?.tab || "combat";
            let resolvedCompliance = detail?.compliance || detail?.level || "";
            if (resolvedCompliance === "issues") {
              resolvedCompliance = (summary.counts?.red || 0) > 0 ? "red" : ((summary.counts?.yellow || 0) > 0 ? "yellow" : "");
            }
            const loc = {
              section: detail?.section || "",
              cardName: detail?.cardName || detail?.topic || "",
              compliance: resolvedCompliance,
              ruleId: detail?.rule_id || "",
            };
            if (targetTab !== state.activeTab) {
              state.pendingLocate = loc;
              state.activeTab = targetTab;
              ctx.setTab?.(targetTab);
            } else if (targetTab === "combat" && state.buildHandle?.locate) {
              state.buildHandle.locate(loc);
            } else if (ctx.scrollHost) {
              ctx.scrollHost.scrollTo({ top: 0, behavior: "smooth" });
            }
          },
        });
      },
    };
  }

  async function renderActiveTab(bodyHost, ctx) {
    const signal = ctx.signal;
    const scrollHost = ctx.scrollHost;
    ctx.setRailVisible?.(false);
    state.readingController?.destroy?.();
    state.readingController = null;
    state.buildHandle = null;

    bodyHost.innerHTML = '<p class="quiet" role="status">正在读取档案…</p>';
    try {
      await loadData(signal);
    } catch (error) {
      if (!signal?.aborted) showError(error, bodyHost);
      return;
    }
    if (signal?.aborted) return;

    // 若草稿其实是事件，自动平滑切换至事件唯一典籍宽小窗/聚焦镜
    if (state.isDossier && state.dossier && (state.dossier.kind === "event" || Boolean(state.dossier.event_graph))) {
      const evItem = {
        kind: "dossier",
        id: state.dossier.dossier_id,
        branchId: state.branchId,
        title: state.dossier.name,
        status: state.dossier.tavernStatus?.label || "编辑中",
      };
      if (focusMode) {
        mountEventInFocusFrame(evItem, state.dossier);
      } else {
        openEventInSheet(evItem, { replaceCurrent: true, initialTab: state.activeTab === "graph" ? "flow" : state.activeTab });
      }
      return;
    }

    const formatDraftRevision = raw => {
      const text = String(raw || "").trim();
      if (!text) return "修订 #1";
      const minor = text.match(/^v\d+\.(\d+)$/i);
      if (minor) return `修订 #${Number(minor[1]) + 1}`;
      const major = text.match(/^v(\d+)$/i);
      if (major) return `修订 #${Math.max(1, Number(major[1]))}`;
      return text;
    };
    const title = state.isRawSource
      ? (target.title || formatRawSourceTitle(state.sourceRef))
      : state.isDossier
        ? (state.dossier?.name || "角色档案")
        : ((state.sourcePanel && state.sourcePanel.characterName) || state.sourceReading?.title || state.sourceFirst?.title || "世界书条目");
    const subtitle = state.isRawSource
      ? (state.sourceFirst?.source_label || state.sourceRef)
      : state.isDossier
        ? `编辑中 · ${formatDraftRevision(state.dossier?.tavernStatus?.version)}`
        : (state.sourceFirst?.source_label || "");

    ctx.setTitle?.(title, subtitle);
    ctx.setHealthPill?.(buildHealthDescriptor(ctx));
    ctx.setOverflowItems?.(buildOverflowItems(ctx));
    const nextTabs = resolveTabs();
    if (!nextTabs.some(t => t.id === state.activeTab) && nextTabs.length) {
      state.activeTab = nextTabs[0].id;
    }
    ctx.setTabs?.(nextTabs, state.activeTab);

    // 同步页签（尤其现装角色加载完成后可能动态带出第 4 签 版本与演化）
    const activeTab = state.activeTab;
    const lastChangeSummary = state.dossier?.lastChangeSummary || null;

    if (state.isDossier) {
      const dossier = state.dossier;
      const attachDossierBranchBar = hostEl => {
        const rawList = Array.isArray(dossier?.branches) && dossier.branches.length
          ? dossier.branches
          : (Array.isArray(dossier?.directions) ? dossier.directions : []);
        const branches = rawList
          .filter(b => b && typeof b === "object")
          .map(b => ({
            id: b.id ?? b.branch_id ?? b.branchId ?? "main",
            name: b.name ?? b.branch_name ?? b.branchName ?? "",
          }));
        if (branches.length <= 1 || !hostEl) return;
        const bar = document.createElement("nav");
        bar.className = "edition-branch-bar";
        bar.setAttribute("aria-label", "切换分支");
        bar.innerHTML = `<span class="edition-branch-bar-label">分支</span>${branches.map(b => {
          const active = String(b.id) === String(state.branchId);
          return `<button type="button" class="studio-action edition-branch-pill${active ? " studio-action--primary is-active" : ""}" data-switch-branch="${esc(b.id)}" aria-pressed="${active ? "true" : "false"}">${esc(b.name || (b.id === "main" ? "主线" : b.id))}</button>`;
        }).join("")}`;
        bar.addEventListener("click", ev => {
          const btn = ev.target.closest("[data-switch-branch]");
          if (!btn) return;
          const nextBranch = btn.dataset.switchBranch || "main";
          if (nextBranch === state.branchId) return;
          state.branchId = nextBranch;
          state.loadedKey = "";
          if (!focusMode) {
            const nextUrl = buildCharacterUrl({ ...target, branchId: nextBranch }, state.activeTab, state.saveId);
            window.StudioRouter?.syncUrl?.(nextUrl, { replace: true });
          } else {
            try {
              const u = new URL(location.href);
              u.searchParams.set("branch", nextBranch);
              history.replaceState(null, "", u.pathname + u.search + u.hash);
            } catch { /* ignore */ }
          }
          renderActiveTab(bodyHost, ctx);
        }, { signal });
        hostEl.prepend(bar);
      };
      if (activeTab === "persona") {
        const markdown = [];
        const manuscript = renderManuscript(dossier, markdown);
        const wrap = document.createElement("div");
        if (focusMode) {
          wrap.className = "edition-manuscript-layout codex-focus-character-persona";
          wrap.innerHTML = `${renderDossierIdentity(dossier, { focusMode: true })}
            <div class="codex-focus-dossier-stats" data-focus-dossier-stats></div>
            <div class="edition-manuscript-flow"><div data-dossier-relations></div>${manuscript}</div>`;
        } else {
          wrap.className = "edition-manuscript-layout";
          wrap.innerHTML = `${renderDossierIdentity(dossier)}
            <div class="edition-manuscript-flow"><div data-dossier-relations></div>${manuscript}</div>`;
        }
        bodyHost.replaceChildren(wrap);
        attachDossierBranchBar(bodyHost);

        // 聚焦态编辑中角色同样保留五维雷达图与 HP/MP/SP 同行三色条（零缩水）
        if (focusMode) {
          const statsSlot = wrap.querySelector("[data-focus-dossier-stats]");
          const plans = state.combatBuildPage?.value?.plans || [];
          const latestPlan = plans.length ? plans[plans.length - 1] : null;
          const panelStats = latestPlan?.panel || latestPlan?.stats || dossier.structured_draft?.panel || null;
          const rawAttrs = panelStats?.attributes || latestPlan?.attributes || dossier.structured_draft?.attributes;
          const rawRes = panelStats?.resources || latestPlan?.resources || dossier.structured_draft?.resources;
          if (statsSlot && (rawAttrs || rawRes)) {
            const attrArr = Array.isArray(rawAttrs)
              ? rawAttrs
              : (rawAttrs && typeof rawAttrs === "object"
                ? Object.entries(rawAttrs).map(([label, value]) => ({ label, value }))
                : []);
            const resArr = Array.isArray(rawRes)
              ? rawRes
              : (rawRes && typeof rawRes === "object"
                ? Object.entries(rawRes).map(([label, val]) => (
                  val && typeof val === "object"
                    ? { label, current: val.current ?? val.cur ?? val.value, max: val.max ?? val.limit ?? val.value }
                    : { label, current: val, max: val }
                ))
                : []);
            if (attrArr.length) StudioReader.renderCharacterAttributes?.(statsSlot, attrArr);
            if (resArr.length) StudioReader.renderCharacterResources?.(statsSlot, resArr);
            if (!statsSlot.childElementCount) statsSlot.remove();
          } else {
            statsSlot?.remove();
          }
        }

        // 世界线切换器（同步刷新关系网；无该角色存档数据时自动隐藏）
        mountWorldlineBar(bodyHost, {
          worldlines: state.worldlines,
          hasSaveData: state.hasSaveData,
          activeSaveId: state.saveId,
          signal,
          onChange(nextSaveId) {
            state.saveId = nextSaveId;
            renderActiveTab(bodyHost, ctx);
          },
        });

        // 立绘加载、多图画廊与点击放大灯箱
        const dossierGallery = buildDossierPortraitGallery(dossier);
        const heroImg = wrap.querySelector("[data-edition-portrait-img]");
        if (heroImg) {
          const key = heroImg.dataset.portraitKey;
          const url = heroImg.dataset.portraitUrl;
          const fallback = heroImg.parentElement?.querySelector("[data-portrait-fallback]");
          heroImg.addEventListener("load", () => { if (fallback) fallback.hidden = true; }, { once: true });
          StudioReader.loadPortraitImage(heroImg, /^[a-f0-9]{64}$/.test(key) ? `/api/studio/portrait?key=${key}&variant=card` : url, url || null, () => {
            heroImg.remove();
            if (fallback?.querySelector("span")) fallback.querySelector("span").textContent = "立绘暂未载入";
          });
          if (dossierGallery.length && typeof StudioReader.openPortraitViewer === "function") {
            heroImg.style.cursor = "zoom-in";
            heroImg.addEventListener("click", () => {
              StudioReader.openPortraitViewer(document.body, dossierGallery, 0, heroImg);
            }, { signal });
          }
        }
        wrap.querySelectorAll("[data-edition-gallery-thumb]").forEach(thumbBtn => {
          const idx = Number(thumbBtn.dataset.editionGalleryThumb) || 0;
          const img = thumbBtn.querySelector("img");
          const item = dossierGallery[idx];
          const src = item?.sources?.[0];
          if (img && src) {
            const primary = /^[a-f0-9]{64}$/.test(src.key || "") ? `/api/studio/portrait?key=${src.key}&variant=card` : src.url;
            StudioReader.loadPortraitImage(img, primary, src.url || null, () => { thumbBtn.hidden = true; });
          }
          thumbBtn.addEventListener("click", () => {
            if (dossierGallery.length && typeof StudioReader.openPortraitViewer === "function") {
              StudioReader.openPortraitViewer(document.body, dossierGallery, idx, thumbBtn);
            }
          }, { signal });
        });
        const managePortraitBtn = wrap.querySelector("[data-edition-manage-portrait]");
        if (managePortraitBtn) {
          if (studioSession?.isRemote) managePortraitBtn.hidden = true;
          else managePortraitBtn.addEventListener("click", () => {
            StudioReader.openPortraitManager?.({
              targetKey: `dossier:${state.dossierId}`,
              characterName: dossier.name,
              onSaved: () => { state.loadedKey = ""; renderActiveTab(bodyHost, ctx); },
            });
          }, { signal });
        }

        // 原件基线与查看战报改走栈内压栈
        wrap.querySelectorAll(".edition-hero-links a[href*='sourceRef=']").forEach(link => {
          link.addEventListener("click", ev => {
            if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
            ev.preventDefault();
            const sp = new URL(link.href, location.origin).searchParams;
            openCharacterInSheet({ sourceRef: sp.get("sourceRef"), panelFrom: sp.get("panelFrom") || "entry" }, { push: true });
          }, { signal });
        });
        wrap.querySelectorAll("[data-edition-open-battles], .edition-hero-links a[href*='view=battles']").forEach(btn => {
          btn.addEventListener("click", ev => {
            ev.preventDefault();
            openDossierBattlesInSheet(dossier, signal);
          }, { signal });
        });

        for (const prose of wrap.querySelectorAll("[data-manuscript-copy]")) {
          const copyText = markdown[prose.dataset.manuscriptCopy] || "";
          const isCharInfo = /<char_info>[\s\S]*<\/char_info>/i.test(copyText);
          StudioReader.render(prose, copyText, { bodyFormat: isCharInfo ? "text" : "markdown" });
        }

        const manuscriptBook = wrap.querySelector(".manuscript-book");
        if (manuscriptBook) {
          if (focusMode && lastChangeSummary) {
            window.StudioReader?.applyChangedSections?.(manuscriptBook, lastChangeSummary);
          }
          if (typeof window.StudioReader?.attachFloatingToc === "function") {
            const chapterHeads = [...manuscriptBook.querySelectorAll(".manuscript-chapter > h2")];
            const proseHeads = [...manuscriptBook.querySelectorAll(".manuscript-prose :is(h2, h3)")];
            const tocHeadings = (chapterHeads.length >= 2 ? chapterHeads : proseHeads.length >= 2 ? proseHeads : [...chapterHeads, ...proseHeads])
              .map(node => ({ node, label: node.textContent.trim(), depth: node.tagName === "H3" ? 1 : 0 }))
              .filter(item => item.label);
            if (tocHeadings.length >= 2) {
              state.readingController = window.StudioReader.attachFloatingToc(manuscriptBook, tocHeadings, {
                title: "章节目录",
                scrollHost,
                signal,
                focusMode,
              });
            }
          }
        }

        const relSlot = wrap.querySelector("[data-dossier-relations]");
        if (relSlot) {
          MingdingCharacterRelations.mount(relSlot, {
            dossierId: state.dossierId,
            branchId: state.branchId,
            versionId: state.versionId || undefined,
            saveId: state.saveId || undefined,
            worldlines: state.worldlines,
            hideWorldlineSwitcher: true,
            hideWhenEmpty: true,
            signal,
            onWorldlineChange: nextSaveId => { state.saveId = nextSaveId; renderActiveTab(bodyHost, ctx); },
            onOpenCharacterCard: t => handleOpenCharacterCard(t, { push: true }),
          });
        }
        return;
      }

      if (activeTab === "combat") {
        bodyHost.innerHTML = MingdingEdition.renderCombat(dossier, state.combatBuildPage);
        attachDossierBranchBar(bodyHost);
        MingdingEdition.bindCombat?.(bodyHost, dossier, request, {
          signal,
          onOpenBattleReport: (reportItem, allReports) => openBattleReportInSheet(reportItem, { dossier, allReports, push: true }),
        });
        const buildSlot = bodyHost.querySelector("[data-edition-build-slot]");
        if (buildSlot && state.combatBuildPage?.value?.plans?.length) {
          const initialPlan = state.combatBuildPage.value.plans.length > 1 ? state.combatBuildPage.value.plans.length - 1 : 0;
          const tierNum = Number(state.combatBuildPage.value?.lifeTier ?? dossier.lifeTier ?? dossier.structured_draft?.lifeTier);
          const sidebar = {
            portraitUrl: resolvePortraitUrl(dossier.portrait),
            title: dossier.name,
            subtitle: dossier.branch_name && dossier.branch_name !== "主线" ? `分支 · ${dossier.branch_name}` : formatDraftRevision(dossier.tavernStatus?.version),
            badges: Number.isInteger(tierNum) && tierNum >= 1 && tierNum <= 7 ? [{ label: MingdingCharacterDirectory.tierLabel(tierNum), tier: tierNum }] : [],
            sourceBadge: dossier.tavernStatus?.sourceRef ? "本地修订稿构筑" : "独立本地草稿构筑",
          };
          state.buildHandle = MingdingBuild.mount(buildSlot, state.combatBuildPage.value, {
            compliance: state.combatBuildPage.compliance,
            activeProtocol: state.combatBuildPage.compliance?.active_protocol || state.combatBuildPage.active_protocol || dossier.completeness?.activeProtocol,
            diff: state.combatBuildPage.diff,
            diffs: state.combatBuildPage.diffs,
            emptyMessage: state.combatBuildPage.emptyMessage,
            dossierId: state.dossierId,
            branchId: state.branchId,
            initialView: "single",
            initialPlan,
            initialLocate: state.pendingLocate || undefined,
            focusSection: state.pendingLocate?.section || "",
            focusCard: state.pendingLocate?.cardName || "",
            initialComplianceFilter: state.pendingLocate?.compliance || "",
            layout: focusMode ? "focus" : "split",
            inSheet: true,
            focusMode,
            lastChangeSummary,
            scrollHost,
            signal,
            sidebar,
            async onExceptionsChanged(result) {
              if (result?.board) state.combatBuildPage = result.board;
              try {
                const fresh = await request("dossier", { params: { dossierId: state.dossierId, branchId: state.branchId }, signal });
                if (fresh && !signal?.aborted) {
                  state.dossier = fresh;
                }
              } catch {
                if (state.dossier && result) {
                  if (Array.isArray(result.accepted_exceptions)) state.dossier.accepted_exceptions = result.accepted_exceptions;
                  if (typeof result.revision === "number") state.dossier.revision = result.revision;
                  if (result.review) state.dossier.compliance = result.review;
                }
              }
              if (!signal?.aborted) {
                ctx.setHealthPill?.(buildHealthDescriptor(ctx));
                ctx.setOverflowItems?.(buildOverflowItems(ctx));
              }
            },
            collectContext: {
              dossierId: state.dossierId,
              branchId: state.branchId,
              sourceRef: dossier.tavernStatus?.sourceRef,
              sourceName: dossier.name,
              sourceTier: state.combatBuildPage.value?.lifeTier,
            },
          });
          applyPendingLocate();
          ctx.setOverflowItems?.(buildOverflowItems(ctx));
        }
        return;
      }

      if (activeTab === "raw") {
        bodyHost.innerHTML = MingdingEdition.renderRawTab(dossier);
        attachDossierBranchBar(bodyHost);
        MingdingEdition.bindRawTab(bodyHost, dossier, request, { signal });
        return;
      }

      if (activeTab === "evolution") {
        const lineageSlot = document.createElement("section");
        lineageSlot.className = "detail-section";
        lineageSlot.dataset.versionLineageSlot = "";
        bodyHost.replaceChildren(lineageSlot);
        attachDossierBranchBar(bodyHost);
        window.MingdingLineage?.mountEvolutionWorkspace?.(lineageSlot, {
          dossier,
          dossierId: state.dossierId,
          branchId: state.branchId,
          versionId: state.versionId || undefined,
          request,
          signal,
          isInstalledView: false,
        });
        MingdingEdition.bind(bodyHost, dossier, request, { signal });
        return;
      }
      return;
    }

    // 酒馆现装角色 / 世界书条目
    const panel = state.sourcePanel;
    const first = state.sourceFirst;
    const reading = state.sourceReading;
    const edition = resolveEffectiveEdition();

    if (panel && activeTab === "persona") {
      const copy = document.createElement("article");
      copy.className = focusMode ? "character-panel codex-focus-character-persona" : "character-panel";
      bodyHost.replaceChildren(copy);

      mountWorldlineBar(copy, {
        worldlines: state.worldlines,
        hasSaveData: state.hasSaveData,
        activeSaveId: state.saveId,
        panel,
        edition,
        signal,
        onChange(nextSaveId) {
          state.saveId = nextSaveId;
          state.panelFrom = nextSaveId === "__entry_only__" ? "entry" : "save";
          state.loadedKey = "";
          renderActiveTab(bodyHost, ctx);
        },
      });

      const overview = { ...panel, sourceRef: panel.sourceRef || state.sourceRef };
      // 聚焦态 100% 保留完整名片（居中立绘 + 五维雷达图 + HP/MP/SP 同行三色条），零缩水
      StudioReader.renderCharacterOverview(copy, overview, edition, studioSession?.isRemote ? undefined : {
        targetKey: overview.sourceRef,
        characterName: panel.characterName,
        onSaved: () => { state.loadedKey = ""; renderActiveTab(bodyHost, ctx); },
      });
      if (focusMode) {
        const heroHeading = copy.querySelector(".character-overview h2, .character-overview h1, .character-hero-name");
        if (heroHeading) heroHeading.setAttribute("data-focus-hero-title", "true");
      }

      const relWrap = document.createElement("div");
      copy.append(relWrap);

      if (reading) {
        const readingWrap = document.createElement("section");
        readingWrap.className = "character-unified-reading";
        readingWrap.setAttribute("aria-label", "角色完整设定正文");
        if (edition?.id === "save") {
          const basis = document.createElement("p");
          basis.className = "character-reading-basis";
          basis.textContent = "正文依据：酒馆世界书条目原文";
          readingWrap.append(basis);
        }
        const note = StudioReader.readingNote(reading);
        if (note) {
          const hint = document.createElement("p");
          hint.className = "source-reader-note";
          hint.textContent = note;
          readingWrap.append(hint);
        }
        const readingBody = document.createElement("div");
        readingBody.className = "reading-copy character-reading-body";
        readingBody.hidden = reading.sections.length === 0;
        readingWrap.append(readingBody);
        copy.append(readingWrap);
        if (reading.sections.length) {
          state.readingController = StudioReader.renderReading(readingBody, reading, StudioReader.characterReadingLinks(reading, panel), {
            scrollHost,
            signal,
            focusMode,
          });
        }
        MingdingReadingArrangement.mount(readingBody, first, {
          mode: "reading",
          onChanged: () => { state.loadedKey = ""; renderActiveTab(bodyHost, ctx); },
        });
      }

      MingdingCharacterRelations.mount(relWrap, {
        refId: state.sourceRef,
        saveId: state.saveId || undefined,
        worldlines: state.worldlines,
        hideWorldlineSwitcher: true,
        signal,
        onWorldlineChange: nextSaveId => {
          state.saveId = nextSaveId;
          state.panelFrom = nextSaveId === "__entry_only__" ? "entry" : "save";
          state.loadedKey = "";
          renderActiveTab(bodyHost, ctx);
        },
        onOpenCharacterCard: t => handleOpenCharacterCard(t, { push: true }),
      });
      return;
    }

    if (panel && activeTab === "combat") {
      const copy = document.createElement("article");
      copy.className = "character-panel";
      bodyHost.replaceChildren(copy);

      mountWorldlineBar(copy, {
        worldlines: state.worldlines,
        hasSaveData: state.hasSaveData,
        activeSaveId: state.saveId,
        panel,
        edition,
        signal,
        onChange(nextSaveId) {
          state.saveId = nextSaveId;
          state.panelFrom = nextSaveId === "__entry_only__" ? "entry" : "save";
          state.loadedKey = "";
          renderActiveTab(bodyHost, ctx);
        },
      });

      const hasSaveFallback = Boolean(panel?.buildFallback?.sourceLabel);
      const hasBuild = Boolean(hasSaveFallback || MingdingBuild.hasCharacterBuild(edition?.facts));
      const rawPlan = edition && MingdingBuild.characterPlan(edition.facts);
      const plan = rawPlan ? { ...rawPlan, exceptionEditable: !studioSession?.isRemote } : null;
      if (!hasBuild || !plan) {
        copy.insertAdjacentHTML("beforeend", `<section class="detail-section edition-empty">
          <h2>此角色暂未解析到战斗构筑</h2>
          <p>该酒馆条目目前没有可识别的战斗面板或技能表；你可以先查看「原始条目」，或在右上角 ··· 中点「带去聊天」让助手为你补充战斗构筑。</p>
        </section>`);
        return;
      }
      const board = { title: `${title} · 战斗构筑`, characterName: title, sourceRef: state.sourceRef, lifeTier: plan?.lifeTier, plans: [plan] };
      const contents = document.createElement("div");
      contents.className = "character-skills build-character-skills";
      copy.append(contents);
      const tierNum = Number(plan?.lifeTier);
      const sidebar = {
        portraitUrl: resolvePortraitUrl(panel.portrait),
        portraitFallbackUrl: panel.portrait?.url || "",
        title,
        subtitle: first.source_label || "",
        badges: Number.isInteger(tierNum) && tierNum >= 1 && tierNum <= 7 ? [{ label: MingdingCharacterDirectory.tierLabel(tierNum), tier: tierNum }] : [],
        sourceBadge: edition.id === "save" && panel.buildFallback?.sourceLabel
          ? panel.buildFallback.sourceLabel
          : (edition.id === "save" ? "当前存档面板构筑" : "条目设定构筑"),
      };
      const activeSaveParam = (edition?.id === "save" && state.saveId && state.saveId !== "__entry_only__") ? state.saveId : undefined;
      state.buildHandle = MingdingBuild.mount(contents, board, {
        compliance: edition.facts.buildCompliance,
        preferSkills: true,
        sourceRef: state.sourceRef,
        saveId: activeSaveParam,
        hideReviseAction: true,
        layout: focusMode ? "focus" : "split",
        inSheet: true,
        focusMode,
        scrollHost,
        signal,
        sidebar,
        onExceptionsChanged(result) {
          const nextReview = result?.review || result?.board?.compliance || null;
          if (nextReview && edition?.facts) {
            edition.facts.buildCompliance = nextReview;
          }
          if (nextReview && state.sourcePanel) {
            const slot = edition?.id === "save" ? state.sourcePanel.saved : state.sourcePanel.static;
            if (slot) slot.buildCompliance = nextReview;
          }
          if (!signal?.aborted) {
            ctx.setHealthPill?.(buildHealthDescriptor(ctx));
            ctx.setOverflowItems?.(buildOverflowItems(ctx));
          }
        },
        collectContext: { sourceRef: state.sourceRef, sourceName: title, sourceTier: plan?.lifeTier },
      });
      ctx.setOverflowItems?.(buildOverflowItems(ctx));
      return;
    }

    if (panel && activeTab === "evolution" && panel.linkedDossier?.hasEvolutionTree) {
      const evoSlot = document.createElement("section");
      evoSlot.className = "character-evolution-workspace";
      evoSlot.dataset.sourceEvolutionSlot = "";
      bodyHost.replaceChildren(evoSlot);
      window.MingdingLineage?.mountEvolutionWorkspace?.(evoSlot, {
        sourceRef: state.sourceRef,
        dossierId: panel.linkedDossier.dossierId,
        branchId: panel.linkedDossier.branchId || "main",
        characterName: title,
        linkedDossier: panel.linkedDossier,
        request,
        signal,
        isInstalledView: true,
      });
      return;
    }

    // 非角色阅读版或原始条目
    const copy = document.createElement("article");
    copy.className = "reading-copy";
    bodyHost.replaceChildren(copy);
    if (!panel && reading && activeTab !== "raw") {
      state.readingController = StudioReader.renderReading(copy, reading, StudioReader.characterReadingLinks(reading, null), {
        scrollHost,
        signal,
        focusMode,
      });
      MingdingReadingArrangement.mount(copy, first, {
        mode: "reading",
        onChanged: () => { state.loadedKey = ""; renderActiveTab(bodyHost, ctx); },
      });
      return;
    }
    copy.classList.add("source-original");
    const rawBar = document.createElement("div");
    rawBar.className = "character-raw-tools";
    rawBar.innerHTML = `<button type="button" class="studio-action" data-source-raw-copy>${cabinetIcon("copy", 15)}复制原始条目</button>
      <p role="status" data-source-raw-status></p>`;
    bodyHost.prepend(rawBar);
    rawBar.querySelector("[data-source-raw-copy]")?.addEventListener("click", async () => {
      const statusEl = rawBar.querySelector("[data-source-raw-status]");
      try {
        await StudioControls.copyText(first.content || "");
        if (statusEl) statusEl.textContent = "已复制原始条目源码。";
      } catch (err) {
        if (statusEl) statusEl.textContent = err.message || "复制失败";
      }
    }, { signal });
    StudioReader.render(copy, first.content || "", { bodyFormat: "text" });
  }

  const tabs = resolveTabs();
  const initialUrl = buildCharacterUrl(target, state.activeTab, state.saveId);

  return {
    kind: state.isRawSource ? "source" : "character",
    kindLabel: state.isRawSource ? "存档原文" : "角色",
    icon: state.isRawSource ? "history" : "dossier",
    title: target.title || target.name || (state.isRawSource ? formatRawSourceTitle(state.sourceRef) : "角色档案"),
    url: initialUrl,
    fullUrl: initialUrl,
    tabs,
    activeTab: state.activeTab,
    onTabChange(tabId, ctx) {
      state.activeTab = tabId;
      if (!focusMode) {
        const nextUrl = buildCharacterUrl(target, state.activeTab, state.saveId);
        window.StudioRouter?.syncUrl(nextUrl, { replace: true });
      }
      renderActiveTab(ctx.bodyHost, ctx);
    },
    render(bodyHost, ctx) {
      if (ctx?.activeTab && ctx.activeTab !== state.activeTab) {
        state.activeTab = ctx.activeTab;
      }
      renderActiveTab(bodyHost, ctx);
    },
    async onRefresh(ctx, syncOpts) {
      if (syncOpts && !syncOpts.canCommit()) return false;
      state.loadedKey = "";
      await renderActiveTab(ctx.bodyHost, ctx);
      if (focusMode && !ctx.signal?.aborted) {
        const nextTitle = state.isDossier
          ? (state.dossier?.name || target.title || "角色档案")
          : (state.sourcePanel?.characterName || state.sourceFirst?.title || "世界书条目");
        const nextVersion = state.isDossier
          ? formatFocusDraftRevision(state.dossier?.tavernStatus?.version, state.dossier?.versions?.length)
          : (state.sourceFirst?.version || "");
        ctx.setTitle?.(nextTitle, nextVersion);
        ctx.setLastChangeSummary?.(state.dossier?.lastChangeSummary || null);
      }
      return true;
    },
    async renderDiff(diffHost, ctx) {
      if (!state.isDossier) {
        diffHost.innerHTML = '<p class="quiet">酒馆现装只读条目无本地改动对比。</p>';
        return;
      }
      diffHost.innerHTML = '<p class="quiet">正在计算本轮红绿差异…</p>';
      try {
        const diffData = await request("diff", { params: { dossierId: state.dossierId, branchId: state.branchId }, signal: ctx.signal });
        diffHost.innerHTML = MingdingEdition.renderDiff(diffData);
      } catch (err) {
        diffHost.innerHTML = `<p class="error">${esc(err.message || "暂时无法读取差异")}</p>`;
      }
    },
    getState: () => state,
    loadInitial: signal => loadData(signal),
  };
}

async function openCharacterInSheet(target, { push = false, baseUrl } = {}) {
  if (!window.CodexSheet) {
    location.assign(buildCharacterUrl(target, target.tab, target.saveId));
    return;
  }
  const spec = createCharacterShellSpec(target, {
    focusMode: false,
    initialTab: target.tab || "persona",
    initialSaveId: target.saveId || "",
  });
  const method = push && window.CodexSheet.isOpen() ? "push" : "open";
  window.CodexSheet[method](spec, { baseUrl });
}

async function mountCharacterInFocusFrame(target) {
  const spec = createCharacterShellSpec(target, {
    focusMode: true,
    initialTab: target.tab || null,
    initialSaveId: target.saveId || "",
  });
  // 先预取一次数据以准确决定默认聚焦签与 lastChangeSummary
  try {
    await spec.loadInitial();
  } catch { /* fall through to mount error display */ }
  const st = spec.getState();
  if (st.isDossier && st.dossier && (st.dossier.kind === "event" || Boolean(st.dossier.event_graph))) {
    return mountEventInFocusFrame({
      kind: "dossier",
      id: st.dossier.dossier_id,
      branchId: st.branchId,
      title: st.dossier.name,
      status: st.dossier.tavernStatus?.label || "编辑中",
    }, st.dossier);
  }
  const lcs = st.dossier?.lastChangeSummary || null;
  let focusTab = target.tab || "persona";
  if (!target.tab && lcs?.areas?.length) {
    if (lcs.areas.includes("combat") && !lcs.areas.includes("persona")) focusTab = "combat";
  }
  spec.activeTab = focusTab;
  spec.autoFocusChangedTab = !target.tab;
  spec.title = st.isDossier
    ? (st.dossier?.name || target.title || "角色档案")
    : (st.sourcePanel?.characterName || st.sourceFirst?.title || "世界书条目");
  spec.version = st.isDossier
    ? formatFocusDraftRevision(st.dossier?.tavernStatus?.version, st.dossier?.versions?.length)
    : (st.sourceFirst?.version || "");
  spec.justUpdated = Boolean(lcs?.summary);
  spec.lastChangeSummary = lcs;
  spec.hasHeroTitle = Boolean(st.isDossier || st.sourcePanel);
  spec.objectKey = st.isDossier
    ? `dossier:${st.dossierId}:${st.branchId}`
    : `source:${st.sourceRef}`;
  spec.onSelectBookmark = bookmark => handleFocusBookmarkSelect(bookmark);
  spec.fetchRedlineData = async ctx => {
    if (!st.isDossier || !st.dossierId) return null;
    // 存在 ≥ 2 个修订版本时优先交由 CodexFocusFrame 回退路径比对「上一修订 → 当前修订」（与无绑定草稿一致）
    if (Array.isArray(st.dossier?.versions) && st.dossier.versions.length >= 2) {
      return null;
    }
    const sections = [];
    const skills = [];
    try {
      const diffData = await request("diff", { params: { dossierId: st.dossierId, branchId: st.branchId }, signal: ctx?.signal });
      const rawSections = diffData?.sections || diffData?.changedSections || [];
      if (Array.isArray(rawSections)) {
        for (const item of rawSections) {
          if (!item || typeof item !== "object") continue;
          const before = String(item.before ?? item.installed ?? item.old ?? "");
          const after = String(item.after ?? item.draft ?? item.current ?? item.new ?? "");
          if (before !== after && (before || after)) {
            sections.push({ title: String(item.title || item.heading || item.section || "").trim(), before, after });
          }
        }
      }
      if (!sections.length && (diffData?.beforeText || diffData?.afterText || diffData?.installedText || diffData?.draftText)) {
        const before = String(diffData.beforeText ?? diffData.installedText ?? "");
        const after = String(diffData.afterText ?? diffData.draftText ?? "");
        if (before !== after) sections.push({ title: "", before, after });
      }
      const diffLines = diffData?.diffLines || diffData?.lines || null;
      const buildDiff = st.combatBuildPage?.diff;
      const rawSkillDiffs = buildDiff?.skills || buildDiff?.activeSkills || buildDiff?.changedSkills || [];
      if (Array.isArray(rawSkillDiffs)) {
        for (const sk of rawSkillDiffs) {
          if (!sk || typeof sk !== "object") continue;
          const metrics = [];
          for (const [k, label] of [["power", "威力"], ["cost", "消耗"], ["cooldown", "冷却"], ["range", "范围"], ["damage", "伤害"]]) {
            if (sk[k] && typeof sk[k] === "object" && (sk[k].before != null || sk[k].after != null)) {
              metrics.push({ label, before: String(sk[k].before ?? ""), after: String(sk[k].after ?? "") });
            }
          }
          if (Array.isArray(sk.changes)) {
            for (const ch of sk.changes) {
              if (ch && (ch.before != null || ch.after != null)) {
                metrics.push({ label: String(ch.label || ch.field || ""), before: String(ch.before ?? ""), after: String(ch.after ?? "") });
              }
            }
          }
          if (metrics.length || sk.beforeText || sk.afterText) {
            skills.push({
              name: String(sk.name || sk.title || ""),
              metrics,
              before: String(sk.beforeText ?? sk.before ?? ""),
              after: String(sk.afterText ?? sk.after ?? ""),
            });
          }
        }
      }
      return {
        sections,
        skills,
        diffLines,
        installedContent: diffData?.installedContent ?? null,
        editingContent: diffData?.editingContent ?? null,
        unifiedDiff: diffData?.unifiedDiff ?? "",
        changedFields: diffData?.changedFields ?? null,
      };
    } catch {
      return null;
    }
  };
  spec.tabs = st.isDossier
    ? [
      { id: "persona", label: "人物设定", icon: "panel" },
      { id: "combat", label: "战斗构筑", icon: "crest" },
      { id: "raw", label: "原始条目", icon: "dossier" },
      { id: "evolution", label: "版本与演化", icon: "branch" },
    ]
    : (st.sourcePanel ? [
      { id: "persona", label: "人物设定", icon: "panel" },
      { id: "combat", label: "战斗构筑", icon: "crest" },
      { id: "raw", label: "原始条目", icon: "dossier" },
      ...(st.sourcePanel.linkedDossier?.hasEvolutionTree ? [{ id: "evolution", label: "版本与演化", icon: "branch" }] : []),
    ] : [{ id: "persona", label: "阅读版", icon: "book" }, { id: "raw", label: "原始条目", icon: "dossier" }]);
  window.CodexFocusFrame.mount(spec, { host: main });
  StudioPage.title(spec.title);
}

async function openBattleReportInSheet(item, { dossier = null, round = 1, push = false, baseUrl, focusMode = false } = {}) {
  const resolvedReportId = item.reportId || item.report_id || "";
  const isDossierBattle = Boolean(dossier || item.dossierId || (resolvedReportId && item.kind !== "sheet"));
  const reportItem = {
    kind: isDossierBattle ? "dossier" : "sheet",
    id: item.dossierId || dossier?.dossier_id || item.id || item.sheetId || "",
    branchId: item.branchId || dossier?.branchId || "main",
    reportId: resolvedReportId,
    title: item.title || "战斗战报",
    badge: item.badge || null,
    participants: item.participants || [],
    participantPortraits: item.participantPortraits || [],
    sideNames: item.sideNames || [],
    sideParticipants: item.sideParticipants || [],
    winRates: item.winRates || null,
    winSummary: item.winSummary || "",
  };
  const battleUrl = cabinetLink("report", reportItem, round);

  async function loadAndRenderBattle(bodyHost, ctx, targetRound = round) {
    bodyHost.innerHTML = '<p class="quiet" role="status">正在读取战报详情…</p>';
    ctx.setRailVisible?.(false);
    try {
      let result;
      if (reportItem.kind === "dossier" && reportItem.reportId) {
        const res = await request("battles", {
          params: { dossierId: reportItem.id, branchId: reportItem.branchId, reportId: reportItem.reportId, round: targetRound },
          signal: ctx.signal,
        });
        result = reportSheet(res.report, reportItem, {
          round: targetRound,
          portraits: res.portraits,
          skillGlossary: res.skillGlossary,
          saved: true,
          onOpenCharacterCard: actor => handleOpenCharacterCard(actor, { push: true }),
        });
      } else {
        const params = {
          view: "report",
          ...(reportItem.kind === "sheet" ? { sheet: reportItem.id } : { dossierId: reportItem.id, branchId: reportItem.branchId }),
        };
        const page = await request("showcase", { params, signal: ctx.signal });
        if (Object.hasOwn(page, "badge")) reportItem.badge = page.badge;
        const replayRoute = new URLSearchParams(location.search);
        const direct = replayRoute.get("sheet") === reportItem.id && (replayRoute.has("case") || replayRoute.has("round"));
        result = {
          ...reportSheet(page.value, reportItem, {
            round: direct ? (replayRoute.get("round") ?? targetRound) : targetRound,
            caseId: direct ? replayRoute.get("case") : undefined,
            directReplay: direct,
            portraits: page.portraits,
            skillGlossary: page.skillGlossary,
            onOpenCharacterCard: actor => handleOpenCharacterCard(actor, { push: true }),
          }),
          title: page.title || reportItem.title,
        };
      }
      if (ctx.signal?.aborted) return;

      ctx.setTitle?.(result.title || reportItem.title, result.protocol || "");
      const useSheetRail = Boolean(!focusMode && result.rail && (ctx.railHost || typeof ctx.setRail === "function"));
      if (useSheetRail) {
        if (typeof ctx.setRail === "function") {
          ctx.setRail(result.rail);
        } else if (ctx.railHost) {
          ctx.railHost.innerHTML = result.rail;
          ctx.setRailVisible?.(true);
        }
        if (ctx.railHost) {
          bindCabinetPortraits(ctx.railHost, "thumb");
          ctx.railHost.querySelectorAll(".cabinet-report-people [data-actor-name]").forEach(el => {
            el.addEventListener("click", () => {
              handleOpenCharacterCard({ name: el.dataset.actorName }, { push: true });
            }, { signal: ctx.signal });
          });
        }
      } else {
        ctx.setRailVisible?.(false);
      }
      const wrap = document.createElement("div");
      wrap.className = "codex-battle-sheet-wrap";
      wrap.innerHTML = `${!useSheetRail && result.rail ? `<div class="codex-battle-overview-strip">${result.rail}</div>` : ""}
        <div class="codex-battle-tabs-bar" data-battle-tabs-host>${result.tablist || ""}</div>
        <div class="codex-battle-body" data-battle-body>${result.html || ""}</div>`;
      bodyHost.replaceChildren(wrap);
      bindCabinetPortraits(wrap, "thumb");

      if (!useSheetRail) {
        wrap.querySelectorAll(".cabinet-report-people [data-actor-name]").forEach(el => {
          el.addEventListener("click", () => {
            handleOpenCharacterCard({ name: el.dataset.actorName }, { push: true });
          }, { signal: ctx.signal });
        });
      }

      // 战报「版块定制」按钮
      const overflowItems = [];
      if (result.customizable) {
        const customBtn = document.createElement("button");
        customBtn.type = "button";
        customBtn.className = "studio-action";
        customBtn.dataset.reportCustomize = "";
        customBtn.innerHTML = `${cabinetIcon("layout", 15)}<span>版块定制</span>`;
        wrap.querySelector("[data-battle-tabs-host]")?.append(customBtn);
      }
      if (!studioSession?.isRemote && ["sheet", "dossier"].includes(reportItem.kind)) {
        overflowItems.push({
          id: "battle-rename",
          icon: "pencil",
          label: "修改标题与备注",
          onClick: () => openBattleRenameModal(reportItem, next => {
            reportItem.title = next.title;
            reportItem.badge = next.badge;
            ctx.setTitle?.(next.title, result.protocol || "");
          }),
        });
      }
      ctx.setOverflowItems?.(overflowItems);

      const battleBody = wrap.querySelector("[data-battle-body]");
      result.bind?.(wrap, ctx.signal, {
        scrollHost: ctx.scrollHost,
        onOpenCharacterCard: actor => handleOpenCharacterCard(actor, { push: true }),
      });

      // 拦截逐回合回放翻页
      battleBody?.addEventListener("click", ev => {
        const anchor = ev.target.closest("[data-cabinet-round]");
        if (!anchor || ev.defaultPrevented) return;
        ev.preventDefault();
        loadAndRenderBattle(bodyHost, ctx, Number(anchor.dataset.cabinetRound) || 1);
      }, { signal: ctx.signal });
    } catch (error) {
      if (!ctx.signal?.aborted) showError(error, bodyHost);
    }
  }

  const spec = {
    kind: "battle",
    kindLabel: "战报",
    icon: "battle",
    title: reportItem.title,
    url: battleUrl,
    fullUrl: battleUrl,
    render(bodyHost, ctx) {
      loadAndRenderBattle(bodyHost, ctx, round);
    },
    async onRefresh(ctx, syncOpts) {
      if (syncOpts && !syncOpts.canCommit()) return false;
      await loadAndRenderBattle(ctx.bodyHost, ctx, round);
      return true;
    },
  };

  if (focusMode && window.CodexFocusFrame) {
    window.CodexFocusFrame.mount(spec, { host: main });
    StudioPage.title(reportItem.title);
    return;
  }
  const method = push && window.CodexSheet?.isOpen() ? "push" : "open";
  window.CodexSheet?.[method](spec, { baseUrl });
}

function openBattleRenameModal(item, onSaved) {
  const dlg = document.createElement("dialog");
  dlg.className = "studio-glass-dialog";
  dlg.setAttribute("aria-label", "编辑战报标题与备注");
  dlg.innerHTML = `<header class="guide-heading"><h2>编辑标题与备注</h2><button type="button" class="cabinet-sheet-close" data-close>×</button></header>
    <form class="studio-new-body" style="padding:1rem 1.2rem;min-width:min(360px,86vw)">
      <label style="display:grid;gap:.3rem"><span>标题</span><input name="title" maxlength="120" required value="${esc(item.title || "")}"></label>
      <label style="display:grid;gap:.3rem"><span>备注（选填）</span><input name="label" maxlength="20" placeholder="留空隐藏" value="${esc(badgeNoteText(item.badge))}"></label>
      <div style="display:flex;gap:.5rem;justify-content:end"><button type="button" class="studio-action" data-close>取消</button><button type="submit" class="studio-action primary">保存</button></div>
      <p role="status" data-status></p>
    </form>`;
  document.body.append(dlg);
  dlg.querySelectorAll("[data-close]").forEach(btn => btn.addEventListener("click", () => dlg.close()));
  dlg.addEventListener("close", () => dlg.remove(), { once: true });
  const form = dlg.querySelector("form");
  form.addEventListener("submit", async ev => {
    ev.preventDefault();
    const titleVal = form.elements.title.value.trim();
    const noteVal = form.elements.label.value.trim();
    if (!titleVal) return;
    try {
      const res = await request("showcase/rename", {
        body: {
          kind: item.kind,
          id: item.id,
          branchId: item.branchId,
          reportId: item.reportId,
          title: titleVal,
          badge: noteVal ? { label: noteVal, icon: "battle" } : null,
        },
      });
      onSaved?.({ title: res.title, badge: res.badge ?? null });
      dlg.close();
    } catch (err) {
      form.querySelector("[data-status]").textContent = err.message || "保存失败";
    }
  });
  dlg.showModal();
}

async function openDossierBattlesInSheet(dossier, signal) {
  await window.DossierEdition?.openDossierBattles?.(dossier, request, {
    signal,
    onOpenBattleReport: reportItem => openBattleReportInSheet(reportItem, { dossier, push: true }),
  });
}

function openEventInSheet(item, { push = false, replaceCurrent = false, initialTab, baseUrl } = {}) {
  if (!window.EventShowcase?.openEventSheet) return;
  const url = window.EventShowcase.eventUrl(item);
  const title = item.title || "事件档案";
  const badge = item.kind === "dossier" ? (item.status || "编辑中") : (item.dlcGroup || "酒馆现装");
  const spec = {
    kind: "event",
    kindLabel: "事件",
    icon: "branch",
    id: item.kind === "dossier" ? item.id : (item.sourceRef || item.id),
    title,
    badge,
    url,
    tabs: window.EventShowcase.getEventTabs(item),
    healthPill: window.EventShowcase.buildEventHealthPill(null, item),
    mount: ctx => window.EventShowcase.mountEventDetail(ctx, item, {
      initialTab,
      onOpenCharacterCard: actor => handleOpenCharacterCard(actor, { push: true }),
    }),
  };
  if (replaceCurrent && window.CodexSheet?.isOpen()) {
    window.CodexSheet.open(spec, { resetStack: true });
  } else if (push && window.CodexSheet?.isOpen()) {
    window.CodexSheet.push(spec);
  } else if (window.CodexSheet?.open) {
    window.CodexSheet.open(spec, { baseUrl });
  } else {
    window.EventShowcase.openEventSheet(item, { initialTab });
  }
}

function formatFocusDraftRevision(raw, versionCount = 0) {
  const text = String(raw || "").trim();
  if (/^修订\s*#\d+$/.test(text)) return text.replace(/\s+/, " ");
  const minor = text.match(/^v\d+\.(\d+)$/i);
  if (minor) return `修订 #${Number(minor[1]) + 1}`;
  const major = text.match(/^v(\d+)$/i);
  if (major) return `修订 #${Math.max(1, Number(major[1]))}`;
  if (Number.isInteger(versionCount) && versionCount > 0) return `修订 #${versionCount}`;
  return text || "修订 #1";
}

let activeFocusSyncStop = null;
function replaceFocusSyncWatcher({ scopes, id, refresh }) {
  activeFocusSyncStop?.stop?.();
  activeFocusSyncStop = null;
  if (!refresh || !globalThis.StudioSync?.watch) return null;
  activeFocusSyncStop = globalThis.StudioSync.watch({
    scopes,
    id: id || undefined,
    trackInputs: true,
    isDirty: () => Boolean(globalThis.CodexFocusFrame?.isDirty?.()),
    async onRefresh(sync) {
      const handled = await globalThis.CodexFocusFrame?.refreshCurrent?.(sync);
      if (handled === true || handled === false) return handled;
      return refresh(sync);
    },
  });
  return activeFocusSyncStop;
}

function handleFocusBookmarkSelect(bookmark) {
  if (!bookmark?.url) return;
  try {
    const u = new URL(bookmark.url, location.origin);
    u.searchParams.set("mode", "focus");
    const sp = u.searchParams;
    try {
      history.replaceState(null, "", `${u.pathname}${u.search}${u.hash}`);
    } catch { /* ignore history restrictions */ }
    if (sp.get("view") === "expansions" && (sp.get("draft") || sp.get("packId")) && window.ExpansionSheet?.mountExpansionInFocusFrame) {
      activeFocusSyncStop?.stop?.();
      activeFocusSyncStop = null;
      window.ExpansionSheet.mountExpansionInFocusFrame({
        kind: sp.get("draft") ? "draft" : "installed",
        id: sp.get("draft") || "",
        packId: sp.get("packId") || "",
        tab: sp.get("tab") || "",
      }, { request, esc, query, host: main });
      return;
    }
    if (sp.get("view") === "protagonist" && window.MingdingProtagonist?.mountProtagonistInFocusFrame) {
      activeFocusSyncStop?.stop?.();
      activeFocusSyncStop = null;
      window.MingdingProtagonist.mountProtagonistInFocusFrame({
        protagonistId: sp.get("protagonist") || "",
        saveId: sp.get("save") || sp.get("tavernSave") || "",
        tab: sp.get("tab") || "",
      }, { request, esc, query });
      return;
    }
    if (sp.get("view") === "events" && (sp.get("event") || sp.get("sourceRef") || sp.get("dossier"))) {
      const evRef = sp.get("event") || sp.get("dossier") || sp.get("sourceRef") || "";
      const evBranch = sp.get("branch") || "main";
      const evItem = evRef.startsWith("dos_")
        ? { kind: "dossier", id: evRef, branchId: evBranch }
        : { kind: "tavern", id: evRef, sourceRef: evRef };
      mountEventInFocusFrame(evItem);
      replaceFocusSyncWatcher({
        scopes: ["dossiers", "reading", "preferences"],
        id: evRef.startsWith("dos_") ? evRef : undefined,
        refresh: () => true,
      });
      return;
    }
    if (sp.get("dossier") || sp.get("sourceRef")) {
      const nextDid = sp.get("dossier") || "";
      const nextBranch = sp.get("branch") || "main";
      const nextRef = sp.get("sourceRef") || "";
      mountCharacterInFocusFrame({
        dossierId: nextDid,
        branchId: nextBranch,
        sourceRef: nextRef,
        tab: sp.get("tab") || "",
        saveId: sp.get("saveId") || "",
      });
      replaceFocusSyncWatcher({
        scopes: nextDid ? ["dossiers", "preferences", "condensed", "reading"] : ["dossiers", "reading", "condensed"],
        id: nextDid || undefined,
        refresh: () => true,
      });
      return;
    }
    location.assign(u.href);
  } catch {
    location.assign(bookmark.url);
  }
}

function mountEventInFocusFrame(item, dossier = null) {
  const rawUrl = window.EventShowcase?.eventUrl?.(item) || location.href;
  const focusUrl = rawUrl.includes("mode=focus")
    ? rawUrl
    : `${rawUrl}${rawUrl.includes("?") ? "&" : "?"}mode=focus`;
  let currentDossier = dossier;
  const title = currentDossier?.name || item.title || "事件档案";
  const lcs = currentDossier?.lastChangeSummary || null;
  const isDossierEvent = item.kind === "dossier" || Boolean(currentDossier?.dossier_id);
  const versionLabel = isDossierEvent
    ? formatFocusDraftRevision(currentDossier?.tavernStatus?.version || item.version, currentDossier?.versions?.length || 0)
    : (item.dlcGroup || "");
  const rawTabs = window.EventShowcase?.getEventTabs?.(item, currentDossier) || [
    { key: "flow", label: "分支流程图", icon: "branch" },
    { key: "story", label: "故事与人物卡", icon: "book" },
    { key: "raw", label: "原始条目", icon: "dossier" },
  ];
  const focusTabs = rawTabs.map(t => ({
    id: t.key || t.id,
    label: t.label,
    icon: t.icon || "branch",
  }));
  const defaultTab = (item.kind === "tavern" && !item.hasGraph)
    ? "story"
    : (focusTabs[0]?.id || "flow");
  let eventCtrl = null;
  let pendingTab = defaultTab;

  const renderEventIntoHost = (bodyHost, ctx, nextDossier) => {
    const mainWrap = document.createElement("div");
    const hiddenTabsHost = document.createElement("div");
    bodyHost.replaceChildren(mainWrap);
    return Promise.resolve(window.EventShowcase?.mountEventDetail?.({
      main: mainWrap,
      tabsHost: hiddenTabsHost,
      scrollHost: ctx.scrollHost,
      signal: ctx.signal,
      isFocus: true,
      setTitle: ctx.setTitle,
      setHealthPill: ctx.setHealthPill,
      setMoreItems: ctx.setOverflowItems,
      onTabChange(key) {
        if (key && key !== pendingTab) {
          pendingTab = key;
          ctx.setActiveTab?.(key);
        }
      },
    }, item, {
      dossier: nextDossier,
      initialTab: pendingTab,
      isFocus: true,
      lastChangeSummary: nextDossier?.lastChangeSummary || null,
      onOpenCharacterCard: actor => handleOpenCharacterCard(actor, { push: true }),
    })).then(ctrl => {
      eventCtrl = ctrl || null;
      if (eventCtrl && pendingTab && eventCtrl.currentTab?.() !== pendingTab) {
        eventCtrl.activateTab?.(pendingTab);
      }
    });
  };

  window.CodexFocusFrame.mount({
    icon: "branch",
    title,
    version: versionLabel,
    justUpdated: Boolean(lcs?.summary),
    url: focusUrl,
    fullUrl: rawUrl,
    objectKey: isDossierEvent
      ? `event:dossier:${item.id || currentDossier?.dossier_id || ""}`
      : `event:source:${item.sourceRef || item.id || ""}`,
    lastChangeSummary: lcs,
    tabs: focusTabs,
    activeTab: defaultTab,
    onSelectBookmark: handleFocusBookmarkSelect,
    onTabChange(tabId) {
      pendingTab = tabId;
      eventCtrl?.activateTab?.(tabId);
    },
    render(bodyHost, ctx) {
      renderEventIntoHost(bodyHost, ctx, currentDossier);
    },
    async onRefresh(ctx, syncOpts) {
      if (syncOpts && !syncOpts.canCommit()) return false;
      if (isDossierEvent) {
        const evDossierId = item.id || currentDossier?.dossier_id || "";
        const evBranchId = item.branchId || currentDossier?.branchId || "main";
        if (evDossierId) {
          try {
            const fresh = await request("dossier", { params: { dossierId: evDossierId, branchId: evBranchId }, signal: ctx.signal });
            if (ctx.signal?.aborted) return false;
            if (fresh) {
              currentDossier = fresh;
              ctx.setTitle?.(
                fresh.name || item.title || "事件档案",
                formatFocusDraftRevision(fresh.tavernStatus?.version, fresh.versions?.length || 0),
              );
              ctx.setLastChangeSummary?.(fresh.lastChangeSummary || null);
            }
          } catch { /* fall through to re-render with existing data */ }
        }
      }
      if (ctx.signal?.aborted) return false;
      await renderEventIntoHost(ctx.bodyHost, ctx, currentDossier);
      return true;
    },
  }, { host: main });
  StudioPage.title(title);
}

const homeGuideKey = "mingding-home-guide-hidden";
function homeGuide() {
  try { if (localStorage.getItem(homeGuideKey) === "1") return ""; } catch { /* private browsing */ }
  return `<aside class="home-guide" data-home-guide aria-label="3 步读懂命定织谱与酒馆配合">
    <span class="home-guide-mark">${cabinetIcon("guide", 22)}</span>
    <div><h2>3 步读懂命定织谱与酒馆配合</h2><ol>
      <li>和助手聊好设定</li><li>在这里看稿体检与版本对比</li><li>导出后装回酒馆</li>
    </ol></div><button type="button" class="studio-action" data-home-guide-hide aria-label="收起首页导览">收起</button>
  </aside>`;
}

function openNewDossier(kind = "character") {
  const isEvent = kind === "event";
  const label = isEvent ? "自由事件" : "角色";
  const dialog = document.getElementById("studio-new-draft");
  const prompt = isEvent
    ? "和我一起构思一个自由事件。先聊人物的动机、玩家缺席时的走向及触发条件，聊定后把事件存为本地草稿并给我查看链接。"
    : "和我一起构思一个角色。先聊身份、动机和我最想写的一幕，聊定后将设定存为本地角色编辑稿并给我查看链接。";
  dialog.innerHTML = `<header class="guide-heading"><h2 id="new-draft-title">新建${label}草稿</h2>
    <form method="dialog"><button class="cabinet-sheet-close" aria-label="关闭">${cabinetIcon("close")}</button></form></header>
    <div class="studio-new-body">${StudioPrompt.card({ prompt })}
    <details class="studio-manual-entry"><summary>我想先手动建稿</summary>
      <form data-manual-dossier><label>${label}名称<input name="name" maxlength="160" required autocomplete="off"></label>
        <label>一句话构想（选填）<input name="tagline" maxlength="500"></label>
        <button type="submit" class="studio-action">${cabinetIcon("save", 16)}创建本地编辑稿</button>
        <p role="status" data-create-status></p></form>
    </details></div>`;
  let operationId = crypto.randomUUID();
  const form = dialog.querySelector("[data-manual-dossier]");
  form.addEventListener("input", () => { operationId = crypto.randomUUID(); });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const name = form.elements.name.value.trim();
    const submit = form.querySelector('[type="submit"]');
    if (!name || submit.disabled) return;
    submit.disabled = true;
    try {
      const result = await request("dossier-manage", { body: { action: "create",
        kind: isEvent ? "event" : "character", name, tagline: form.elements.tagline.value.trim(), operationId } });
      location.assign("/?" + query({ dossier: result.dossierId }));
    } catch (error) {
      form.querySelector("[data-create-status]").textContent = error.message;
      submit.disabled = false;
    }
  });
  dialog.showModal();
}
globalThis.MingdingDrafts = { open: openNewDossier };

async function renderCatalog(sync) {
  StudioPage.title("角色档案");
  const characters = request("tavern-characters", { signal: AbortSignal.timeout(6_000) }).catch(() => null);
  const { dossiers } = await request("dossiers");
  const directory = await characters;
  if (sync && !sync.canCommit()) return false;
  const keyword = main.querySelector("#catalog-search")?.value || "";
  const characterDossiers = dossiers.filter(dossier => dossier.kind !== "event");
  const hasCollection = dossiers.some(dossier => dossier.includeInCollection);
  main.innerHTML = `
    ${archiveHeading("directory")}\n    ${homeGuide()}
    <div class="character-directory-controls">
      <div class="character-directory-tools">
        <label class="character-directory-search" for="catalog-search"><span>查找角色</span>
          <input id="catalog-search" type="search" placeholder="搜索角色名、设定、作者或来源" autocomplete="off">
        </label>
        <button class="studio-action" type="button" data-new-character>${cabinetIcon("plus", 16)}新建角色</button>
        ${hasCollection ? '<button class="primary" type="button" data-edition-export="collection">导出我的自建合集 JSON</button>' : ""}
      </div>
      ${hasCollection ? '<div class="edition-feedback" data-edition-feedback role="status"></div>' : ""}
    </div>
    <div id="catalog-list"></div>
    <div id="tavern-characters" aria-busy="true"><p class="quiet" role="status">正在读取现装角色…</p></div>
  `;
  const searchInput = main.querySelector("#catalog-search");
  searchInput.value = keyword;
  main.querySelector("[data-new-character]").addEventListener("click", () => openNewDossier("character"));
  main.querySelector("[data-home-guide-hide]")?.addEventListener("click", () => {
    try { localStorage.setItem(homeGuideKey, "1"); } catch { /* dismiss for this visit */ }
    main.querySelector("[data-home-guide]")?.remove();
  });
  const updateDossierCatalog = bindCatalogFilters(characterDossiers, searchInput, directory?.characters ?? []);
  if (hasCollection) MingdingEdition.bind(main, null, request);
  const installedDir = MingdingCharacterDirectory.render(main.querySelector("#tavern-characters"), directory, { searchInput });
  const linkedRefs = new Set(characterDossiers.map(d => d.tavernStatus?.sourceRef).filter(Boolean));
  if (linkedRefs.size) installedDir?.enrich?.(null, linkedRefs);
  // 点击任意编辑中或酒馆现装角色卡 -> 居中典籍宽小窗打开（零重绘底层目录、100%保留搜索词与滚动位）
  const onPosterClick = event => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const poster = event.target.closest?.("a.gallery-poster[href]");
    if (!poster) return;
    const sp = new URL(poster.href, location.origin).searchParams;
    const dId = sp.get("dossier");
    const sRef = sp.get("sourceRef");
    if (!dId && !sRef) return;
    event.preventDefault();
    const title = poster.querySelector(".gallery-name")?.textContent?.trim() || "";
    openCharacterInSheet({
      dossierId: dId || "",
      branchId: sp.get("branch") || "main",
      sourceRef: sRef || "",
      tab: sp.get("tab") || "persona",
      title,
    }, { baseUrl: location.href });
  };
  main.querySelector("#catalog-list")?.addEventListener("click", onPosterClick);
  main.querySelector("#tavern-characters")?.addEventListener("click", onPosterClick);
  // 异步补全角色名录每张卡片的协议审阅灯号与生命层级（不阻塞首屏呈现）
  request("cabinet", { params: { view: "build" }, signal: AbortSignal.timeout(8_000) }).then(res => {
    if (!main.querySelector("#catalog-list")) return;
    const byDossier = new Map();
    const byRef = new Map();
    for (const item of res?.items || []) {
      if (item.kind === "dossier" && item.id) {
        if (!byDossier.has(item.id) || item.branchId === "main") byDossier.set(item.id, item);
      } else if (item.kind === "tavern" && (item.sourceRef || item.id)) {
        byRef.set(item.sourceRef || item.id, item);
      }
    }
    updateDossierCatalog(directory?.characters ?? [], byDossier);
    installedDir?.enrich?.(byRef, linkedRefs);
  }).catch(() => {});
}

function bindCatalogFilters(dossiers, filter, initialInstalled = []) {
  const rows = main.querySelector("#catalog-list");
  const { createSection, posterAttributes, posterArt, tierBadge, complianceLamp } = MingdingCharacterDirectory;
  const gallery = createSection({
    key: "local", title: "编辑中角色", icon: cabinetIcon("dossier"), countId: "catalog-count",
    originFilter: true, collapseWhenEmpty: true,
  });
  rows.append(gallery.section);
  let installed = initialInstalled;
  let buildMetaByDossier = new Map();
  const normalized = value => String(value || "").normalize("NFKC").trim().toLocaleLowerCase("zh-CN");
  const refresh = () => {
    const terms = normalized(filter.value).split(/\s+/u).filter(Boolean);
    const results = dossiers.map(dossier => {
      const reference = dossier.tavernStatus?.sourceRef;
      const matches = installed.filter(row => reference
        ? row.sourceRef === reference
        : row.ownership === "original" && normalized(row.name) === normalized(dossier.name));
      const character = matches.length === 1 ? matches[0] : {};
      const buildMeta = buildMetaByDossier.get(dossier.dossier_id) || {};
      return {
        ...character,
        ...buildMeta,
        ...dossier,
        complianceLevel: dossier.complianceLevel || buildMeta.complianceLevel || character.complianceLevel,
        lifeTier: Number.isInteger(dossier.lifeTier) ? dossier.lifeTier : (Number.isInteger(buildMeta.lifeTier) ? buildMeta.lifeTier : character.lifeTier),
        initial: dossier.initial || character.initial || normalized(dossier.name)[0]?.toUpperCase(),
      };
    }).filter(dossier => {
      if (!terms.length) return true;
      const haystack = normalized([
        dossier.name, dossier.title, dossier.tagline, dossier.summary,
        dossier.author, dossier.sourceName, dossier.sourceLabel, dossier.sourceFile,
        MingdingCharacterDirectory.original(dossier) ? "原创 我的原创" : "DLC",
        dossier.tavernStatus?.label,
      ].filter(Boolean).join(" "));
      return terms.every(term => haystack.includes(term));
    });
    gallery.update(results, dossier => `<a class="gallery-poster" href="/?${query({ dossier: dossier.dossier_id })}" ${posterAttributes(dossier)}>
      ${posterArt(dossier)}
      ${tierBadge(dossier)}
      ${complianceLamp(dossier)}
      <span class="gallery-caption">
        <strong class="gallery-name list-title" title="${esc(dossier.name)}">${esc(MingdingCharacterDirectory.cleanCharacterName(dossier))}</strong>
        ${MingdingCharacterDirectory.original(dossier) ? '<span class="gallery-subtitle">我的原创</span>' : ""}
        ${dossier.tagline ? `<span class="gallery-subtitle list-description" title="${esc(dossier.tagline)}">${esc(dossier.tagline)}</span>` : ""}
        ${dossierStatus(dossier)}
      </span>
    </a>`, terms.length ? "没有匹配的档案。" : "当前没有编辑中的角色档案。", { searching: terms.length > 0 });
  };
  filter.addEventListener("input", refresh);
  refresh();
  return (characters, metaMap) => {
    if (Array.isArray(characters)) installed = characters;
    if (metaMap instanceof Map) buildMetaByDossier = metaMap;
    refresh();
  };
}

function dossierStatus(dossier) {
  const status = dossier.tavernStatus;
  if (!status) return `<span class="list-status">${esc(formatDate(dossier.updated_at))}</span>`;
  const synced = status.state === "synced";
  const version = String(status.version ?? "").replace(/^v/i, "");
  const label = synced ? "与酒馆一致" : version ? `编辑中（v${version}）` : "编辑中";
  return `<span class="catalog-status" data-status="${synced ? "synced" : "editing"}">${esc(label)}</span>`;
}

function effectiveDossierView(rawTab, rawView, isEvent) {
  const token = rawTab || rawView || "";
  if (token === "raw") return "raw";
  if (token === "evolution" || token === "versions") return "evolution";
  if (token === "combat") return isEvent ? "persona" : "combat";
  if (token === "battles") return "battles";
  if (isEvent && token === "graph") return "graph";
  return "persona";
}

function dossierStatusPill(dossier) {
  const status = dossier.tavernStatus || {};
  const version = status.version || "v1.0";
  const baseRef = status.sourceRef || dossier.origin_source_ref || "";
  const baseTitle = dossier.tavern_binding?.title || dossier.origin_source_name || dossier.origin_source_label || "";
  if (baseRef) {
    const tone = status.state === "synced" ? "synced" : "editing";
    const prefix = status.state === "synced" ? `与酒馆一致 · ${version}` : `编辑中 · ${version}`;
    const baseLabel = baseTitle || dossier.name;
    const baseHref = `/?${query({ sourceRef: baseRef, panelFrom: "entry" })}`;
    return `<span class="edition-status-pill" data-tone="${tone}">${esc(prefix)} · 基于「<a href="${esc(baseHref)}">${esc(baseLabel)}</a>」</span>`;
  }
  return `<span class="edition-status-pill" data-tone="draft">独立新建 / 试写草稿 · ${esc(version)}</span>`;
}

function dossierHeader(dossier, activeView) {
  const isEvent = dossier.kind === "event" || Boolean(dossier.event_graph) || view === "graph";
  const tabs = isEvent
    ? [["persona", "事件设定"], ["graph", "事件图"], ["raw", "原始条目"], ["evolution", "版本与演化"]]
    : [["persona", "人物设定"], ["combat", "战斗构筑"], ["raw", "原始条目"], ["evolution", "版本与演化"]];
  const rehearsalReturn = typeof MingdingRehearsal !== "undefined" ? MingdingRehearsal.returnHref?.(route) : null;
  const rehearsalAction = !isEvent && !rehearsalReturn
    ? `<a class="studio-action" href="${esc(dossierLink({ view: "rehearsal", version: route.get("version") }))}">${cabinetIcon("rehearsal", 15)}用这版试戏</a>` : "";
  const directionHtml = dossier.directions.length > 1
    ? `<label class="edition-toolbar-direction"><span>方向</span><select id="direction-select">${dossier.directions.map(direction =>
      `<option value="${esc(direction.id)}"${direction.id === branchId ? " selected" : ""}>${esc(direction.name)}</option>`).join("")}</select></label>`
    : "";
  return `
    ${sheetReturn(rehearsalReturn || (isEvent ? "/?view=events" : "/"), rehearsalReturn ? "返回试戏房" : isEvent ? "返回事件目录" : "返回角色名录", Boolean(rehearsalReturn))}
    <div class="page-heading dossier-heading studio-banner"><h1>${esc(dossier.name)}</h1>${dossier.tagline ? `<p>${esc(dossier.tagline)}</p>` : ""}</div>
    <div class="edition-toolbar" role="region" aria-label="档案操作栏">
      <div class="edition-toolbar-left">
        ${dossierStatusPill(dossier)}
        ${directionHtml}
      </div>
      <div class="edition-toolbar-actions">
        ${dossierEditButton(dossier)}
        ${rehearsalAction}
        <button type="button" class="studio-action" data-edition-open-export>${cabinetIcon("download", 15)}导出</button>
        <span data-exemption-slot></span>
        <div class="edition-more-menu">
          <button type="button" class="studio-action" data-edition-more-toggle aria-haspopup="menu" aria-expanded="false">更多 ▾</button>
          <div class="edition-more-panel" data-edition-more-panel role="menu" hidden>
            ${!isEvent ? `<button type="button" class="edition-more-item" role="menuitem" data-edition-open-bind>${cabinetIcon("branch", 15)}绑定 / 切换现装基底</button>` : ""}
            <button type="button" class="edition-more-item" role="menuitem" data-danger="true" data-edition-open-delete>${cabinetIcon("trash", 15)}删除此草稿</button>
          </div>
        </div>
      </div>
    </div>
    ${!isEvent ? MingdingEdition.renderCompletenessBar(dossier) : ""}
    <nav class="section-tabs" aria-label="档案内容">
      ${tabs.map(([id, label]) => {
        const target = id === "persona" ? null : id;
        const current = id === activeView || (activeView === "battles" && id === "combat");
        return `<a href="${esc(dossierLink({ tab: target, rehearsalReturn }))}"${current ? ' aria-current="page"' : ""}>${esc(label)}</a>`;
      }).join("")}
    </nav>`;
}

function extractDossierBasicField(dossier, keys, labelPattern) {
  const draft = dossier?.structured_draft || {};
  const vp = draft.viewerProfile || {};
  for (const key of keys) {
    const candidate = dossier?.[key] ?? draft[key] ?? vp[key];
    if (candidate !== null && candidate !== undefined) {
      const text = String(candidate).trim();
      if (text && !/^(?:待定|待补|暂无|TODO|TBD|-+|—+)$/i.test(text)) return text;
    }
  }
  const md = String(dossier?.formal_markdown || "").replace(/<%[\s\S]*?%>/g, "\n");
  if (md && labelPattern) {
    const match = md.match(labelPattern);
    if (match && match[1]) {
      const text = match[1].trim().replace(/^\*\*|\*\*$/g, "").trim();
      if (text && !/^(?:待定|待补|暂无|TODO|TBD|-+|—+|（[^）]{0,20}）|\([^)]{0,20}\))$/i.test(text)) return text;
    }
  }
  return "";
}

function buildDossierPortraitGallery(dossier) {
  const list = [];
  const seen = new Set();
  const pushItem = (title, rawSrc) => {
    const key = String(rawSrc?.key || rawSrc?.portraitKey || "").trim();
    const url = String(rawSrc?.url || "").trim();
    if (!(/^[a-f0-9]{64}$/.test(key) || /^https?:\/\//i.test(url))) return;
    const sig = key || url;
    if (seen.has(sig)) return;
    seen.add(sig);
    list.push({
      title: String(title || (list.length === 0 ? "主立绘" : `立绘 ${list.length + 1}`)),
      sources: [{ key: key || undefined, url: url || undefined, alt: `${dossier?.name || "角色"}立绘` }],
    });
  };
  if (dossier?.portrait) pushItem(dossier.portrait.title || "主立绘", dossier.portrait);
  if (Array.isArray(dossier?.gallery)) {
    for (const entry of dossier.gallery) {
      if (!entry || typeof entry !== "object") continue;
      if (Array.isArray(entry.sources) && entry.sources.length) {
        const firstValid = entry.sources.find(s => s && (/^[a-f0-9]{64}$/.test(s.key || s.portraitKey || "") || /^https?:\/\//i.test(s.url || "")));
        if (firstValid) pushItem(entry.title, firstValid);
      } else {
        pushItem(entry.title, entry);
      }
    }
  }
  return list;
}

function renderDossierIdentity(dossier, { focusMode = false } = {}) {
  const portrait = dossier.portrait;
  const key = portrait?.key || portrait?.portraitKey || "";
  const url = portrait?.url || "";
  const hasArt = /^[a-f0-9]{64}$/.test(key) || /^https?:\/\//i.test(url);
  const gallery = buildDossierPortraitGallery(dossier);
  const firstLetter = Array.from(dossier.name || "").find(ch => /[\p{L}\p{N}]/u.test(ch))?.toUpperCase() || "✦";
  const status = dossier.tavernStatus || {};
  const baseRef = status.sourceRef || dossier.origin_source_ref || "";
  const baseTitle = dossier.tavern_binding?.title || dossier.origin_source_name || dossier.origin_source_label || "";
  const baseLinkLabel = status.isReferenceBaseline ? "查看官方原件基线" : "查看酒馆现装原件";
  const lifeTier = dossier.lifeTier || dossier.structured_draft?.lifeTier;
  const level = extractDossierBasicField(dossier, ["level", "等级"], /^[ \t]*(?:[-*+]\s+)?(?:\*\*)?(?:初始)?等级(?:\*\*)?\s*[:：]\s*([^\r\n]+)/m);
  const race = extractDossierBasicField(dossier, ["race", "种族"], /^[ \t]*(?:[-*+]\s+)?(?:\*\*)?种族(?:\*\*)?\s*[:：]\s*([^\r\n]+)/m);
  const identity = extractDossierBasicField(dossier, ["identity", "身份"], /^[ \t]*(?:[-*+]\s+)?(?:\*\*)?(?:当前)?身份(?:\*\*)?\s*[:：]\s*([^\r\n]+)/m);
  const career = extractDossierBasicField(dossier, ["career", "profession", "职业"], /^[ \t]*(?:[-*+]\s+)?(?:\*\*)?职业(?:定位)?(?:\*\*)?\s*[:：]\s*([^\r\n]+)/m);
  const chips = [["归属形态", baseRef ? "酒馆原件修订稿" : "独立本地草稿"]];
  if (lifeTier) chips.push(["生命层级", typeof lifeTier === "number" || /^\d+$/.test(lifeTier) ? `第 ${lifeTier} 层级` : lifeTier]);
  if (level) chips.push(["等级", /^\d+$/.test(level) ? `Lv.${level}` : level]);
  if (race) chips.push(["种族", race]);
  if (identity) chips.push(["身份", identity]);
  if (career) chips.push(["职业", career]);
  if (dossier.updated_at) chips.push(["最近更新", formatDate(dossier.updated_at)]);
  chips.push(["关联战报", `${dossier.battleReportCount || 0} 份`]);
  const thumbsHtml = gallery.length > 1
    ? `<div class="edition-portrait-thumbs" role="group" aria-label="多立绘画廊">${gallery.slice(0, 6).map((item, idx) => `<button type="button" class="edition-portrait-thumb" data-edition-gallery-thumb="${idx}" aria-label="查看${esc(item.title)}" title="${esc(item.title)}"><img alt="${esc(item.title)}" loading="lazy" decoding="async"></button>`).join("")}</div>`
    : "";
  const portraitHtml = `<div class="edition-hero-portrait-wrap"><div class="edition-hero-portrait" data-edition-portrait-box>
      <div class="edition-hero-portrait-placeholder" data-portrait-fallback><strong>${esc(firstLetter)}</strong><span>${hasArt ? "正在读取立绘" : "暂无立绘"}</span></div>
      ${hasArt ? `<img alt="${esc(dossier.name)}立绘" loading="eager" decoding="async" data-edition-portrait-img data-portrait-key="${esc(key)}" data-portrait-url="${esc(url)}">` : ""}
      <button type="button" class="edition-portrait-manage-btn" data-edition-manage-portrait>管理立绘</button>
    </div>${thumbsHtml}</div>`;
  const metaHtml = `<dl class="edition-identity-meta">${chips.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>`;
  const linksHtml = `<div class="edition-hero-links">
      ${baseRef ? `<a class="studio-action" title="${esc(baseTitle || dossier.name)}" href="/?${query({ sourceRef: baseRef, panelFrom: "entry" })}">${cabinetIcon("book", 15)}${baseLinkLabel}</a>` : ""}
      ${dossier.battleReportCount ? `<a class="studio-action" href="${esc(dossierLink({ view: "battles" }))}">${cabinetIcon("battle", 15)}查看战报</a>` : ""}
    </div>`;
  if (focusMode) {
    return `<section class="edition-identity codex-focus-hero-strip${hasArt ? "" : " is-no-art"}" aria-label="角色概览">
      ${portraitHtml}
      <div class="codex-focus-hero-main">
        <header class="codex-focus-hero-head">
          <h1 class="codex-focus-hero-name" data-focus-hero-title>${esc(dossier.name || "角色档案")}</h1>
          ${dossier.tagline ? `<p class="codex-focus-hero-tagline">${esc(dossier.tagline)}</p>` : ""}
        </header>
        ${metaHtml}
        ${linksHtml}
      </div>
    </section>`;
  }
  return `<aside class="edition-identity" aria-label="角色概览">
    ${portraitHtml}
    ${metaHtml}
    ${linksHtml}
  </aside>`;
}

function dossierEditButton(dossier, label) {
  const kind = dossier.kind === "event" || dossier.event_graph ? "事件" : "角色";
  const branch = branchId === "main" ? "" : `，创作方向「${branchId}」`;
  const prompt = `请打开${kind}「${dossier.name}」的本地编辑稿（档案编号 ${dossier.dossier_id}${branch}），读完当前版本后和我一起修改，聊定后保存到同一份稿件。`;
  return label ? StudioPrompt.button(label, prompt) : StudioPrompt.edit(prompt);
}

function renderManuscript(dossier, markdown) {
  const prose = content => `<div class="manuscript-prose" data-manuscript-copy="${markdown.push(content) - 1}"></div>`;
  const chapter = (heading, content) => `<section class="manuscript-chapter">
    ${heading ? `<h2>${esc(heading)}</h2>` : ""}${prose(content)}</section>`;
  const note = dossier.manuscript_needs_review ? '<p class="review-note" role="status">这份稿件有设定待更新。采用新版后即可导出。</p>' : "";
  const book = body => `${note}<article class="detail-section manuscript-book" aria-label="设定正文">${body}</article>`;
  const text = dossier.formal_markdown?.trim() || "";
  const isEvent = dossier.kind === "event" || Boolean(dossier.event_graph);
  const chapters = dossier.manuscriptSections || dossier.manuscriptReading?.sections || (text ? [{heading:"", text}] : []);
  if (!chapters.length) {
    const hasCombatDraft = Boolean(dossier.completeness?.combat?.ready || dossier.completeness?.combat?.hasPanel
      || dossier.completeness?.combat?.hasSkills || (dossier.combat_enabled && Object.keys(dossier.structured_draft || {}).length));
    if (!isEvent && hasCombatDraft) {
      return `<section class="detail-section edition-empty"><h2>人物设定正文尚未起草</h2>
        <p>这份稿件已起草了战斗构筑，你可以在聊天里让助手顺着这套机制补全外貌、性格与背景故事，或直接切往「战斗构筑」查看当前面板与技能。</p>
        <div class="edition-combat-empty-actions">${dossierEditButton(dossier, "让助手补写人设正文")}
          <a class="studio-action" href="${esc(dossierLink({ tab: "combat" }))}">${cabinetIcon("crest", 15)}前往战斗构筑</a></div></section>`;
    }
    if (dossier.manuscriptReading) return book(chapter("设定正文", "本条使用角色模板，可在「战斗构筑」查看面板与技能，在「原始条目」查阅原件源码。"));
    return `<section class="detail-section edition-empty"><h2>${isEvent ? "事件" : "人物"}设定尚未起草</h2>
      <p>和助手聊聊你想写的${isEvent ? "事件" : "人物"}，定下的内容会收在这里。</p>${dossierEditButton(dossier, "让助手开始起草")}</section>`;
  }
  const trial = !isEvent && !dossier.manuscriptReading && chapters.length === 1 && !chapters[0].heading &&
    !/<char_info\b|(?:^|\n)\s*姓名\s*[:：]/i.test(text) && text.length <= 320 && text.split(/\n\s*\n/).length <= 2;
  const body = trial ? `<section class="manuscript-chapter edition-trial"><h2>当前试写正文</h2>
      ${prose(text)}<small>可在顶栏点「让助手接着改」，扩写完整人设与战斗构筑。</small></section>`
    : chapters.map((section, i) => chapter(section.heading || (i === 0 ? "设定正文" : ""), section.text)).join("");
  return book(body);
}

function dossierEventGraph(value) {
  if (typeof value === "string") {
    try { value = JSON.parse(value); } catch { return null; }
  }
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const nodes = Array.isArray(value.nodes) ? value.nodes.filter(node => node && node.id != null)
    .map(node => ({ ...node, id: String(node.id) })) : [];
  const byId = new Map(nodes.map((node, index) => [node.id, { node, index }]));
  const edges = Array.isArray(value.edges) ? value.edges.filter(edge => edge && byId.has(String(edge.from)) && byId.has(String(edge.to)))
    .map(edge => ({ ...edge, from: String(edge.from), to: String(edge.to) })) : [];
  const outgoing = new Map(nodes.map(node => [node.id, []]));
  for (const edge of edges) outgoing.get(edge.from).push(edge);
  return { ...value, nodes, edges, byId, outgoing };
}

function eventDetails(fields) {
  const rows = fields.filter(([, value]) => value != null && String(value).trim()).map(([label, value]) =>
    `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`).join("");
  return rows ? `<dl class="event-facts">${rows}</dl>` : "";
}

function gateDescription(condition, depth = 0) {
  if (condition == null) return "其他条件";
  if (typeof condition === "boolean") return condition ? "始终满足" : "始终不满足";
  if (typeof condition === "string") return condition.trim() || "其他条件";
  if (typeof condition !== "object") return String(condition);
  if (depth <= 12 && Object.hasOwn(condition, "not") && condition.not != null) {
    const inner = gateDescription(condition.not, depth + 1);
    return inner ? `非（${inner}）` : "非（条件）";
  }
  if (depth <= 12 && Array.isArray(condition.conditions)) {
    const logic = String(condition.logic || "AND").toUpperCase() === "OR" ? "OR" : "AND";
    const joiner = logic === "OR" ? " 或 " : " 且 ";
    const parts = condition.conditions
      .map(item => gateDescription(item, depth + 1))
      .filter(text => text && text.trim());
    if (!parts.length) return logic === "OR" ? "满足任一条件" : "同时满足下列条件";
    const joined = parts.join(joiner);
    return depth > 0 && parts.length > 1 ? `（${joined}）` : joined;
  }
  const { kind, target_path: path, value, raw_expr: raw, operator } = condition;
  if (kind === "custom_js") return raw || "未记录额外条件";
  const labels = { location: "地点包含", time: "时间包含", item: "持有道具", npc_present: "关系中有角色",
    signal: "已收到信号", keyword: "依世界书触发词匹配" };
  if (kind === "stat_expr") {
    const operators = {
      gte: "至少", ">=": "至少", lte: "至多", "<=": "至多", gt: "大于", ">": "大于",
      lt: "小于", "<": "小于", ne: "不等于", "!=": "不等于", eq: "等于", "==": "等于",
      includes: "包含", contains: "包含",
    };
    const comparison = Object.hasOwn(operators, operator) ? operators[operator] : "等于";
    return `${path || "主角等级"} ${comparison} ${value ?? ""}`.trim();
  }
  const label = Object.hasOwn(labels, kind) ? labels[kind] : kind || "其他条件";
  return [label, value, path].filter(item => item != null && String(item).trim()).join(" ");
}

function renderEventNode(graph, node) {
  const edges = graph.outgoing.get(node.id);
  return eventDetails([
    ["如何接近", node.cue], ["触发时机", node.condition], ["必发生的事", node.fact],
    [node.kind === "end" ? "结局结果" : "结果", node.outcome], ["发送信号", node.signal_emit], ["正文", node.text],
  ]) + (edges.length ? `<ul class="event-paths">${edges.map(edge => {
    const target = graph.byId.get(edge.to);
    const [kind] = eventEdgeType(edge);
    return `<li><span class="quiet">${esc(kind)}</span> <a class="studio-action" href="#event-node-${target.index}" data-event-jump="${target.index}">${cabinetIcon("branch", 15)}${esc(target.node.title || target.node.id)}</a>
      ${edge.label ? `<span>${esc(edge.label)}</span>` : ""}
      ${edge.exit_condition ? `<p>退出条件　${esc(edge.exit_condition)}</p>` : ""}</li>`;
  }).join("")}</ul>` : "");
}

const eventCompactDiagram = matchMedia("(max-width: 820px)");

function eventReadingDiagram(graph, selectedId, startId = selectedId, { id = "dossier-topology", stacked = eventCompactDiagram.matches } = {}) {
  const layout = eventReadingLayout(graph, startId, stacked);
  const diagram = layout || graph;
  const positions = new Map(diagram.nodes.map((node, index) => [node.id, eventNodePosition(node, index)]));
  const hasLoop = diagram.edges.some(edge => {
    const from = positions.get(edge.from), to = positions.get(edge.to);
    return edge.kind === "loop_back" || (from.x === to.x && from.y === to.y);
  });
  return renderEventTopology(diagram, {
    id, viewBox: eventTopologyFit(diagram.nodes, hasLoop ? 93 : 18),
    selectedId, interactive: true, reading: true,
  });
}

function renderEventNodePreview(graph, node) {
  const [kind, color] = eventNodeType(node);
  return `<h3 tabindex="-1">${esc(node.title || node.id)}</h3>
    <span class="event-current-kind" style="--event-kind-color:${color}">${esc(kind)}</span>
    ${renderEventNode(graph, node) || '<p class="quiet">此节点暂无补充说明。</p>'}`;
}

function renderDossierCompactList(graph, selectedId) {
  const nodes = graph?.nodes || [];
  if (!nodes.length) return "";
  const indexById = new Map(nodes.map((node, index) => [node.id, index]));
  return `<ol class="event-ig-compact-list event-dossier-compact-list" aria-label="事件节点清单">${nodes.map((node, index) => {
    const [kind, color] = eventNodeType(node);
    const selected = node.id === selectedId;
    const seq = String(index + 1).padStart(2, "0");
    const outgoing = graph.outgoing?.get(node.id) || [];
    const nextTargets = outgoing.map(edge => {
      const target = graph.byId?.get(edge.to)?.node;
      if (!target) return "";
      const targetIndex = indexById.get(target.id);
      const tSeq = targetIndex == null ? "" : `#${String(targetIndex + 1).padStart(2, "0")} `;
      const [edgeKind] = eventEdgeType(edge);
      const cond = [edge.label, edge.exit_condition].filter(Boolean).join(" · ");
      const tag = cond || (edge.kind && edge.kind !== "advance" ? edgeKind : "");
      return `<span class="event-ig-compact-next">→ ${esc(tSeq)}${esc(target.title || target.id)}${tag ? `（${esc(tag)}）` : ""}</span>`;
    }).filter(Boolean).join("");
    return `<li class="event-ig-compact-item" data-compact-node="${esc(node.id)}" data-selected="${selected ? "true" : "false"}" data-control="${node.readonly ? "true" : "false"}">
      <span class="event-ig-compact-dot" style="--ig-node-accent:${color}" aria-hidden="true"></span>
      <div class="event-ig-compact-card">
        <button type="button" class="event-ig-compact-trigger" data-dossier-select="${esc(node.id)}"
          aria-expanded="${selected ? "true" : "false"}" aria-pressed="${selected ? "true" : "false"}">
          <div class="event-ig-compact-head">
            <span class="event-ig-compact-seq">#${esc(seq)}</span>
            <span class="event-ig-compact-title">${esc(node.title || node.id)}</span>
            <span class="event-ig-type-badge" style="--ig-node-accent:${color}">${esc(kind)}</span>
          </div>
          ${nextTargets ? `<div class="event-ig-compact-branches">${nextTargets}</div>` : ""}
        </button>
        ${selected ? `<div class="event-ig-compact-expand" role="region" aria-label="节点详情"><div class="event-dossier-compact-detail">${renderEventNodePreview(graph, node)}</div></div>` : ""}
      </div>
    </li>`;
  }).join("")}</ol>`;
}

function renderDossierGraph(graph, dossierName) {
  if (!graph) return '<p class="empty">这个方向还没有采用事件图。</p>';
  const story = graph.story_meta || {};
  const actors = Array.isArray(story.actors) ? story.actors.filter(actor => actor?.name) : [];
  const gate = graph.lazy_gate;
  const conditions = Array.isArray(gate?.conditions) ? gate.conditions.filter(condition => condition && typeof condition === "object") : [];
  const keys = Array.isArray(graph.keys) ? graph.keys.filter(Boolean).join("、") : "";
  const start = graph.nodes.find(node => node.kind === "entry") || graph.nodes[0];
  const legendKinds = new Map(graph.nodes.map(node => eventNodeType(node)));
  const heading = graph.title && graph.title !== dossierName ? graph.title : "故事与走向";
  const storyDetails = eventDetails([["开场", story.entry_scene], ["缺席走向", story.absent_if_line],
    ["玩家可以改变的事", story.freedom_boundary], ["利害", story.stakes], ["额外规则", story.extra_rules]]);
  return `<section class="detail-section dossier-event" aria-labelledby="dossier-event-title">
    <div class="event-view-heading">
      <h2 id="dossier-event-title">${esc(heading)}</h2>${graph.tone ? `<p class="quiet">${esc(graph.tone)}</p>` : ""}
    </div>
    ${start ? `<section id="event-topology-panel" aria-labelledby="event-flow-heading">
      <div class="event-diagram-heading">
        <div class="event-diagram-heading-main">
          <h3 id="event-flow-heading">检查点与走向</h3>
          <span class="event-ig-count">共 ${graph.nodes.length} 个节点 · ${graph.edges.length} 条衔接</span>
        </div>
        <div class="event-diagram-heading-actions">
          <ul class="event-diagram-legend" data-event-legend aria-label="节点类型">${[...legendKinds].map(([kind, color]) =>
            `<li style="--event-kind-color:${color}">${esc(kind)}</li>`).join("")}</ul>
          <button type="button" class="studio-action event-ig-fullscreen-btn event-dossier-fs-btn" data-dossier-open-fs aria-haspopup="dialog">
            ${cabinetIcon("network", 15)}<span>查看完整流程图</span>
          </button>
        </div>
      </div>
      <div class="event-diagram">${eventReadingDiagram(graph, start.id)}</div>
      <div class="event-ig-compact-host event-dossier-compact-host" data-dossier-compact-host>${renderDossierCompactList(graph, start.id)}</div>
      <div class="event-node-preview" aria-live="polite" aria-atomic="true">${renderEventNodePreview(graph, start)}</div>
    </section>` : '<p class="quiet">档案还没有记录检查点。</p>'}
    <details id="event-story-cards" class="event-full-text">
      <summary><span class="disclosure-open">展开全部文字</span><span class="disclosure-close">收起全部文字</span></summary>
      <section class="event-section"><h3>触发条件</h3>
        ${eventDetails([["触发词", keys], ["延迟触发", gate?.enabled === false ? "关闭" : gate?.enabled ? "开启" : "档案未记录"]])}
        ${conditions.length ? `${gate.enabled === false ? "<p>已保存的延迟条件</p>" : conditions.length > 1
          ? `<p>${gate.logic === "OR" ? "满足任一条件" : "同时满足下列条件"}</p>` : ""}
          <ul class="event-paths">${conditions.map(condition => `<li>${esc(gateDescription(condition))}</li>`).join("")}</ul>` : ""}
      </section>
      ${storyDetails || actors.length ? `<section class="event-section"><h3>故事与人物</h3>${storyDetails}
        ${actors.map(actor => `<article class="event-text-card"><h4>${esc(actor.name)}${actor.role ? ` <span class="quiet">${esc(actor.role)}</span>` : ""}</h4>
          ${eventDetails([["近期动机", actor.short_motive], ["长期动机", actor.long_motive], ["真实想法", actor.true_thought], ["缺席时", actor.absent_route]])}
        </article>`).join("")}</section>` : ""}
      ${graph.nodes.length ? `<section class="event-section"><h3>节点全文</h3>
        ${graph.nodes.map((node, index) => `<article class="event-text-card" id="event-node-${index}">
          <h4 tabindex="-1">${esc(node.title || node.id)} <span class="quiet">${esc(eventNodeType(node)[0])}</span></h4>
          ${renderEventNode(graph, node) || '<p class="quiet">此节点暂无补充说明。</p>'}
        </article>`).join("")}</section>` : ""}
      ${graph.extract_notes ? `<section class="event-section"><h3>来源说明</h3><p class="reading-copy">${esc(graph.extract_notes)}</p></section>` : ""}
    </details>
  </section>`;
}

function bindDossierGraph(graph, { root = main, signal, title } = {}) {
  const section = root.querySelector(".dossier-event");
  const diagram = section?.querySelector(".event-diagram");
  if (!diagram) return;
  const preview = section.querySelector(".event-node-preview");
  const compactHost = section.querySelector("[data-dossier-compact-host]");
  const openFsBtn = section.querySelector("[data-dossier-open-fs]");
  const startId = diagram.querySelector('[aria-pressed="true"]')?.dataset.nodeId || graph.nodes[0]?.id;
  if (!startId) return;
  let selectedId = startId;
  let fsDialog = null;
  let fsCanvas = null;
  let fsDrawerCollapsed = true;
  const fsPrefix = `evdf-${Math.random().toString(36).slice(2, 8)}`;
  const graphTitle = title || graph.title || section.querySelector("#dossier-event-title")?.textContent?.trim() || "事件";

  function syncSelectionAttrs(container) {
    if (!container) return;
    for (const node of container.querySelectorAll("[data-node-id]")) {
      const selected = node.dataset.nodeId === selectedId;
      node.setAttribute("aria-pressed", String(selected));
      if (selected) node.dataset.selected = "true";
      else delete node.dataset.selected;
    }
  }

  function paintFullscreen() {
    if (!fsDialog || !fsDialog.isConnected || !fsDialog.open) return;
    const fsWorld = fsDialog.querySelector("[data-fs-world]");
    const fsDrawer = fsDialog.querySelector("[data-fs-drawer]");
    const fsDrawerTitle = fsDialog.querySelector("[data-fs-drawer-title]");
    const fsDrawerBadge = fsDialog.querySelector("[data-fs-drawer-badge]");
    const fsDrawerBody = fsDialog.querySelector("[data-fs-drawer-body]");
    const fsDrawerToggle = fsDialog.querySelector("[data-fs-drawer-toggle]");
    if (fsWorld) {
      if (!fsWorld.querySelector("svg")) {
        fsWorld.innerHTML = eventReadingDiagram(graph, selectedId, startId, { id: fsPrefix, stacked: false });
      } else {
        syncSelectionAttrs(fsWorld);
      }
    }
    const hit = graph.byId?.get(selectedId) || (graph.nodes[0] ? { node: graph.nodes[0], index: 0 } : null);
    if (fsDrawer && hit?.node) {
      const [kind, color] = eventNodeType(hit.node);
      const seq = String((hit.index ?? 0) + 1).padStart(2, "0");
      fsDrawer.hidden = false;
      fsDrawer.dataset.collapsed = fsDrawerCollapsed ? "true" : "false";
      if (fsDrawerTitle) fsDrawerTitle.textContent = `#${seq} ${hit.node.title || hit.node.id}`;
      if (fsDrawerBadge) {
        fsDrawerBadge.textContent = kind;
        fsDrawerBadge.style.setProperty("--ig-node-accent", color);
      }
      if (fsDrawerToggle) {
        fsDrawerToggle.setAttribute("aria-expanded", String(!fsDrawerCollapsed));
        fsDrawerToggle.innerHTML = `${cabinetIcon(fsDrawerCollapsed ? "up" : "down", 16)}<span>${fsDrawerCollapsed ? "展开详情" : "收起详情"}</span>`;
      }
      if (fsDrawerBody) {
        fsDrawerBody.hidden = fsDrawerCollapsed;
        fsDrawerBody.innerHTML = `<div class="event-dossier-compact-detail">${renderEventNodePreview(graph, hit.node)}</div>`;
      }
    }
  }

  function selectNode(id, { scrollCompact = false, fromFullscreen = false } = {}) {
    const hit = graph.byId.get(id);
    if (!hit) return;
    const changed = selectedId !== id;
    selectedId = id;
    if (fromFullscreen) fsDrawerCollapsed = false;
    if (changed) {
      syncSelectionAttrs(diagram);
      if (preview) preview.innerHTML = renderEventNodePreview(graph, hit.node);
      if (compactHost) {
        compactHost.innerHTML = renderDossierCompactList(graph, selectedId);
        if (scrollCompact) {
          compactHost.querySelector(`[data-compact-node="${CSS.escape(selectedId)}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
        }
      }
    }
    paintFullscreen();
  }

  function ensureFullscreenDialog() {
    if (fsDialog && fsDialog.isConnected) return fsDialog;
    const dialog = document.createElement("dialog");
    dialog.className = "event-graph-fs-dialog studio-glass-dialog";
    dialog.setAttribute("aria-label", `${graphTitle} · 完整流程图`);
    dialog.innerHTML = `<header class="event-graph-fs-head">
        <div class="event-graph-fs-title-wrap">
          <h3>${cabinetIcon("network", 18)}<span>${esc(graphTitle)} · 完整流程图</span></h3>
          <span class="event-graph-fs-count">${graph.nodes.length} 节点 · ${graph.edges.length} 衔接</span>
        </div>
        <div class="event-graph-fs-tools" role="group" aria-label="流程图缩放与关闭">
          <span class="event-graph-fs-scale" data-fs-scale>100%</span>
          <button type="button" class="event-graph-fs-ctrl" data-fs-zoom-out aria-label="缩小" data-tooltip="缩小">${cabinetIcon("minus", 18)}</button>
          <button type="button" class="event-graph-fs-reset" data-fs-fit aria-label="复位视图" data-tooltip="复位视图">${cabinetIcon("fit", 16)}<span>复位视图</span></button>
          <button type="button" class="event-graph-fs-ctrl" data-fs-zoom-in aria-label="放大" data-tooltip="放大">${cabinetIcon("plus", 18)}</button>
          <button type="button" class="event-graph-fs-ctrl" data-fs-close aria-label="关闭流程图" data-tooltip="关闭">${cabinetIcon("close", 18)}</button>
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
          <button type="button" class="event-graph-fs-drawer-toggle" data-fs-drawer-toggle aria-expanded="false"></button>
        </header>
        <div class="event-graph-fs-drawer-body" data-fs-drawer-body></div>
      </section>`;
    document.body.append(dialog);
    fsDialog = dialog;

    const viewport = dialog.querySelector("[data-fs-viewport]");
    const world = dialog.querySelector("[data-fs-world]");
    const scaleEl = dialog.querySelector("[data-fs-scale]");
    fsCanvas = typeof createEventGraphCanvasController === "function"
      ? createEventGraphCanvasController(viewport, world, scaleEl)
      : null;

    const fitView = () => {
      const svgEl = world.querySelector("svg");
      if (!svgEl || !fsCanvas) return;
      const w = Number(svgEl.getAttribute("width")) || svgEl.viewBox?.baseVal?.width || 960;
      const h = Number(svgEl.getAttribute("height")) || svgEl.viewBox?.baseVal?.height || 460;
      fsCanvas.fit({ width: w, height: h });
    };

    dialog.querySelector("[data-fs-zoom-out]").addEventListener("click", () => fsCanvas?.zoomCentered(1 / 1.22));
    dialog.querySelector("[data-fs-zoom-in]").addEventListener("click", () => fsCanvas?.zoomCentered(1.22));
    dialog.querySelector("[data-fs-fit]").addEventListener("click", fitView);
    dialog.querySelector("[data-fs-close]").addEventListener("click", () => dialog.close());
    dialog.querySelector("[data-fs-drawer-toggle]").addEventListener("click", () => {
      fsDrawerCollapsed = !fsDrawerCollapsed;
      paintFullscreen();
    });
    viewport.addEventListener("dblclick", event => {
      if (!event.target.closest("[data-node-id]")) fitView();
    });
    dialog.addEventListener("click", event => {
      const nodeEl = event.target.closest("[data-node-id]");
      if (nodeEl) {
        selectNode(nodeEl.dataset.nodeId, { fromFullscreen: true });
        return;
      }
      const jumpLink = event.target.closest("[data-event-jump]");
      if (jumpLink) {
        event.preventDefault();
        const target = graph.nodes[Number(jumpLink.dataset.eventJump)];
        if (target) selectNode(target.id, { fromFullscreen: true });
      }
    });
    dialog.addEventListener("keydown", event => {
      const nodeEl = event.target.closest("[data-node-id]");
      if (nodeEl && ["Enter", " "].includes(event.key)) {
        event.preventDefault();
        selectNode(nodeEl.dataset.nodeId, { fromFullscreen: true });
        return;
      }
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === "+" || event.key === "=") {
        event.preventDefault();
        fsCanvas?.zoomCentered(1.22);
      } else if (event.key === "-") {
        event.preventDefault();
        fsCanvas?.zoomCentered(1 / 1.22);
      } else if (event.key === "0") {
        event.preventDefault();
        fitView();
      }
    });
    dialog.addEventListener("close", () => {
      fsCanvas?.endGesture();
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
      if (!fsDialog?.open || !fsCanvas) return;
      const svgEl = fsDialog.querySelector("[data-fs-world] svg");
      const w = Number(svgEl?.getAttribute("width")) || svgEl?.viewBox?.baseVal?.width || 960;
      const h = Number(svgEl?.getAttribute("height")) || svgEl?.viewBox?.baseVal?.height || 460;
      fsCanvas.fit({ width: w, height: h });
    });
  }, { signal });

  eventCompactDiagram.addEventListener("change", () => {
    const focused = document.activeElement?.closest("[data-node-id]");
    diagram.innerHTML = eventReadingDiagram(graph, selectedId, startId);
    if (focused && !focused.isConnected) {
      [...diagram.querySelectorAll("[data-node-id]")].find(node => node.dataset.nodeId === focused.dataset.nodeId)?.focus({ preventScroll: true });
    }
  }, { signal });
  diagram.addEventListener("click", event => selectNode(event.target.closest("[data-node-id]")?.dataset.nodeId));
  diagram.addEventListener("keydown", event => {
    const node = event.target.closest("[data-node-id]");
    if (!node || !["Enter", " "].includes(event.key)) return;
    event.preventDefault();
    selectNode(node.dataset.nodeId);
  });
  section.addEventListener("click", event => {
    const compactBtn = event.target.closest("[data-dossier-select]");
    if (compactBtn) {
      selectNode(compactBtn.dataset.dossierSelect, { scrollCompact: false });
      return;
    }
    const link = event.target.closest("[data-event-jump]");
    if (!link) return;
    event.preventDefault();
    const index = Number(link.dataset.eventJump);
    if (compactHost?.contains(link)) {
      if (graph.nodes[index]) selectNode(graph.nodes[index].id, { scrollCompact: true });
    } else if (preview?.contains(link)) {
      if (graph.nodes[index]) {
        selectNode(graph.nodes[index].id);
        preview.querySelector("h3")?.focus();
      }
    } else {
      const heading = section.querySelector(`#event-node-${index} h4`);
      heading?.focus();
    }
  }, { signal });

  signal?.addEventListener("abort", () => {
    if (fsDialog?.isConnected) {
      if (fsDialog.open) fsDialog.close();
      fsDialog.remove();
    }
  }, { once: true });
}

function renderBattleSetup(report, round) {
  const panel = values => Object.entries(values || {}).map(([key, value]) => `${key} ${value}`).join("　");
  const protocol = [report.sources.protocol?.file, report.sources.protocol?.version].filter(Boolean).join(" · ");
  return eventDetails([["推演原话", report.requestQuote], ["场地与条件", report.setup.notes],
    ["本回合距离", round.distanceBefore == null ? "" : `${round.distanceBefore} → ${round.distanceAfter}`],
    ["骰序来源", report.setup.diceOrigin], ["协议", protocol]]) + report.setup.actors.map(actor => {
    const source = report.sources.characters?.find(item => item.uid === actor.uid);
    const fromSave = source?.source === "save";
    const origin = fromSave ? source.saveLabel : [source?.file, source?.title, source?.version].filter(Boolean).join(" · ");
    return eventDetails([[actor.name, origin],
      [actor.origin === "assumption" ? "本场假设" : fromSave ? "存档面板" : "原件面板", actor.notes],
      ["五维", panel(actor.attributes)], ["开场资源", panel(actor.resources)], ["每回合行动资源", panel(actor.roundResources)]]);
  }).join("");
}

function renderBattleReport(result) {
  if (result.reports) {
    if (!result.reports.length) return '<p class="empty">这个方向还没有保存战报。</p>';
    return `<ul class="list">${result.reports.map(item => `<li><a class="list-row" href="${esc(dossierLink({ battle: item.reportId, round: 1 }))}">
      <span class="list-title">${esc(item.title)}</span><span class="quiet">共 ${esc(item.roundCount)} 回合</span></a></li>`).join("")}</ul>`;
  }
  const report = result.report;
  const round = report.rounds[0];
  const actors = new Map(report.setup.actors.map(actor => [actor.uid, actor.name]));
  const sourceLabel = item => {
    const protocol = report.sources?.protocol;
    const entry = (item.source === "protocol" ? protocol?.entries : report.sources?.characters)?.find(row => row.uid === item.uid);
    const book = item.source === "protocol" ? protocol?.file : entry?.file || entry?.saveLabel;
    return [book, entry?.title || entry?.name].filter(Boolean).join(" · ");
  };
  const roundLink = (number, label, icon) => `<a class="studio-action" href="${esc(dossierLink({ battle: report.reportId, round: number }))}">${cabinetIcon(icon, 15)}${label}</a>`;
  const resource = row => `${actors.get(row.uid)} · ${row.resource}　${row.before} → ${row.after}（${row.delta > 0 ? "+" : ""}${row.delta}）`;
  const changes = values => values.map(resource).join("　");
  return `<article class="detail-section">
    <h2>${esc(report.title)}</h2>
    <p class="info-line">本场推演 · 第 ${esc(round.number)} 回合，共 ${esc(report.roundCount)} 回合</p>
    ${MingdingBattle.render({report, round: round.number, axisOnly: true}, { portraits: result.portraits })}
    ${round.actions.map(action => `<section class="event-section">
      <h3>${esc(actors.get(action.actorUid))} · ${esc(action.action)}</h3>
      <p>${esc(action.result)}</p>
      ${eventDetails([["消耗", changes(action.costs)], ["结算变化", changes(action.effects)],
        ["骰点", action.rolls.map(die => `${die.reason} · D${die.sides} 掷出 ${die.value}`).join("　")],
        ["本场裁定", action.ruling]])}
      ${action.basis.length ? `<details><summary>核对依据</summary>${action.basis.map(item => `<blockquote>${esc(item.quote)} <small>${esc(sourceLabel(item))}</small></blockquote>`).join("")}</details>` : ""}
    </section>`).join("")}
    <nav class="review-actions" aria-label="回合翻页">
      ${round.number > 1 ? roundLink(round.number - 1, "上一回合", "back") : ""}
      ${round.number < report.roundCount ? roundLink(round.number + 1, "下一回合", "forward") : ""}
      <a class="studio-action" href="${esc(dossierLink({ view: "battles" }))}">← 返回战报列表</a>
    </nav>
    ${round.number === report.roundCount ? `<p class="reading-copy">${esc(report.outcome)}</p>` : ""}
    <details class="batch-review"><summary>查看本场约定与面板来源</summary>
      ${renderBattleSetup(report, round)}
    </details></article>`;
}


function versionPreflightDot(pf) {
  if (!pf || typeof pf !== "object") return "";
  const red = Number(pf.protocolRed) || 0;
  const issues = red + (Number(pf.protocolYellow) || 0) + (Number(pf.consistencyCount) || 0) + (Number(pf.conflictCount) || 0);
  const tone = (pf.status === "pass" || (pf.status && issues === 0)) ? "green" : red > 0 ? "red" : issues > 0 ? "yellow" : "";
  if (!tone) return "";
  const title = tone === "green" ? "自动排雷通过" : `自动排雷发现 ${issues} 项待关注`;
  return `<span class="version-pf-dot" data-tone="${tone}" title="${esc(title)}" aria-label="${esc(title)}"></span>`;
}

function renderVersions(dossier, version, { allowComparePick = false } = {}) {
  if (version) return `
    <section class="detail-section"><p class="route-back"><a class="studio-action" href="${esc(dossierLink({ tab: "evolution" }))}">← 返回版本与演化</a></p>
    <h2>${esc(version.reason)}</h2><p class="info-line">历史版本 · ${esc(formatDate(version.created_at))}</p>
    ${version.formal_markdown ? `<article class="reading-copy">${esc(version.formal_markdown)}</article>` : ""}
    <button type="button" data-restore-version="${esc(version.version_id)}">将这个版本恢复为当前稿</button>
    </section>`;
  if (!dossier.versions?.length) return '<p class="quiet">还没有可恢复的历史稿。</p>';
  return `<ul class="list">${dossier.versions.toReversed().map(item => `<li class="list-row version-history-row">
    <a class="version-history-main" href="${esc(dossierLink({ tab: "evolution", version: item.version_id }))}">
      ${versionPreflightDot(item.preflight)}
      <span class="list-title">${esc(item.edit_version || "")} ${esc(item.reason)}</span>
      <span class="list-status">${esc(formatDate(item.created_at))}</span>
    </a>
    ${allowComparePick ? `<div class="version-history-actions">
      <button type="button" class="studio-action" data-version-pick="left" data-version-id="${esc(item.version_id)}">设为左对比</button>
      <button type="button" class="studio-action" data-version-pick="right" data-version-id="${esc(item.version_id)}">设为右对比</button>
    </div>` : ""}
  </li>`).join("")}</ul>`;
}

const cabinetBuildCategories = [
  ["all", "全部"], ["dossier", "编辑中角色"], ["sheet", "聊天临时构筑"], ["tavern", "酒馆现装角色"],
];
const cabinetLabels = {
  build: ["GRIMOIRE BUILD · 构筑展板", "构筑详卡"],
  events: ["CHRONICLE · 事件档案", "事件详卡"],
  report: ["BATTLE RECORD · 战报展板", "战报详卡"],
};
const cabinetReviewLabels = { red: "越界", yellow: "提醒", green: "合规" };
const cabinetPercent = new Intl.NumberFormat("zh-CN", { style: "percent", maximumFractionDigits: 1 });
const cabinetRouteKeys = ["dossier", "branch", "report", "battle", "round", "case", "sheet", "sourceRef", "sample"];

function cabinetIcon(name, size = 18) {
  return StudioIcons.icon(name, size);
}

function cabinetLink(page, item, round, base = location.href) {
  const address = new URL(base, location.href);
  for (const key of cabinetRouteKeys) address.searchParams.delete(key);
  if (page === "build") for (const key of ["perspective", "section", "plan", "left", "right"]) address.searchParams.delete(key);
  address.searchParams.set("view", page);
  if (item) for (const [key, value] of new URLSearchParams(query({
    dossier: item.kind === "dossier" ? item.id : null,
    branch: item.kind === "dossier" ? item.branchId : null,
    report: item.reportId,
    round: round === "precombat" || round === 0 ? "precombat" : round > 1 ? round : null,
    sheet: item.kind === "sheet" ? item.id : null,
    sourceRef: item.kind === "tavern" ? item.sourceRef || item.id : null,
    sample: item.kind === "sample" ? "1" : null,
  }))) address.searchParams.set(key, value);
  return address.pathname + address.search + address.hash;
}

function cabinetSelection(params, items) {
  const dossier = params.get("dossier");
  const reportId = params.get("report") || params.get("battle");
  const sheet = params.get("sheet");
  const source = params.get("sourceRef");
  const rawRound = params.get("round");
  const round = rawRound === "precombat" || rawRound === "0" ? "precombat" : (Number(rawRound) || 1);
  let key;
  if (dossier) key = { kind: "dossier", id: dossier, branchId: params.get("branch") || "main", ...(reportId && { reportId }) };
  else if (sheet) key = { kind: "sheet", id: sheet };
  else if (source) key = { kind: "tavern", id: source };
  else if (params.get("sample") === "1") key = { kind: "sample", id: "sample" };
  const item = key && (items.find(item => Object.entries(key).every(([field, value]) =>
    item[field] === value || (field === "id" && key.kind === "tavern" && item.sourceRef === value))) || key);
  return { item, round };
}

function cabinetSearchText(item) {
  return [item.title, item.author, item.branch, item.sourceLabel, item.summary, item.winSummary, item.dlcGroup,
    ...(item.participants || []), ...(item.locations || []), ...(item.characters || []), ...(item.keywords || [])]
    .filter(Boolean).join(" ").normalize("NFKC").toLocaleLowerCase("zh-CN");
}

function cabinetReview(item) {
  const level = item.complianceLevel ?? item.reviewLevel;
  return Object.hasOwn(cabinetReviewLabels, level) ? level : null;
}

function cabinetPortrait(entry, className = "cabinet-avatar") {
  const name = entry.name || entry.title || "";
  const letter = Array.from(name).find(char => /[\p{L}\p{N}]/u.test(char))?.toUpperCase() || "✦";
  return `<span class="${className}" aria-hidden="true"><span>${esc(letter)}</span>${/^[a-f0-9]{64}$/.test(entry.portraitKey || "")
    ? `<img alt="" loading="lazy" decoding="async" data-cabinet-portrait="${entry.portraitKey}" data-cabinet-original="${esc(entry.portraitUrl)}">` : ""}</span>`;
}

function cabinetBuildPortrait(entry, className, variant, icon = "crest") {
  return `<span class="${className}" aria-hidden="true">${cabinetIcon(icon, 32)}
    ${/^[a-f0-9]{64}$/.test(entry.portraitKey || "") ? `<img alt="" loading="lazy" decoding="async"
      data-cabinet-portrait="${entry.portraitKey}" data-cabinet-original="${esc(entry.portraitUrl)}" data-portrait-variant="${variant}">` : ""}
    </span>`;
}

function bindCabinetPortraits(root, variant = "thumb") {
  for (const image of root.querySelectorAll("img[data-cabinet-portrait]")) {
    image.addEventListener("load", () => {
      if (image.parentElement) image.parentElement.dataset.loaded = "true";
      image.dataset.crop = image.naturalHeight > image.naturalWidth ? "top" : "center";
    }, { once: true });
    StudioReader.loadPortraitImage(image, `/api/studio/portrait?key=${image.dataset.cabinetPortrait}&variant=${image.dataset.portraitVariant || variant}`,
      image.dataset.cabinetOriginal, () => image.remove());
  }
}

function cabinetReportPreview(item) {
  const named = item.sideNames?.length === 2 ? item.sideNames : item.participants?.slice(0, 2) || [];
  const sides = named.map((name, index) => {
    const side = item.sideParticipants?.[index]?.[0] || name;
    return { ...item.participantPortraits?.find(row => row.name === side), name: side };
  });
  const matchup = sides.map((side, index) =>
    `${index ? '<span class="cabinet-versus" aria-hidden="true">vs</span>' : ""}${cabinetPortrait(side)}`).join("");
  const primary = [["first", named[0]], ["second", named[1]], ["unresolved", "未决"]];
  const results = primary.map(([key, label]) => ({ key, label, rate: item.winRates?.[key] }))
    .filter(({ rate }) => Number.isFinite(rate) && rate >= 0 && rate <= 1);
  const bar = `<span class="cabinet-mini-bar" aria-hidden="true">${results.map(({ key, rate }) => rate > 0
    ? `<span data-outcome="${key}" style="--cabinet-share:${rate}"></span>` : "").join("")}</span>`;
  const distribution = results.filter(({ key, rate }) => key !== "unresolved" || rate > 0)
    .map(({ key, label, rate }) => `${label || (key === "first" ? "前方" : "后方")} ${cabinetPercent.format(rate)}`);
  const summary = distribution.join(" · ") || item.winSummary || named.join(" vs ") || "暂无胜负统计";
  return { matchup, bar, summary, named, distribution };
}

function badgeNoteText(badge) {
  if (!badge) return "";
  if (typeof badge === "string") return badge.trim();
  if (typeof badge === "object" && typeof badge.label === "string") return badge.label.trim();
  return "";
}

function badgeMarkup(badge) {
  const note = badgeNoteText(badge);
  if (!note) return "";
  return esc(note);
}

function cabinetCard(page, item, index) {
  const review = page === "build" && item.kind !== "sample" ? cabinetReview(item) : null;
  const accent = review || (item.kind === "sample" ? "sample" : item.kind === "tavern" && item.originKind !== "local" ? "dlc" : "local");
  const displayTitle = page === "build" && item.kind === "tavern" ? MingdingCharacterDirectory.cleanCharacterName(item) : item.title;
  const title = `<strong class="cabinet-item-title"${displayTitle !== item.title ? ` title="${esc(item.title)}"` : ""}>${StudioControls.version(displayTitle)}</strong>`;
  const status = value => value ? `<span class="cabinet-status">${esc(value)}</span>` : "";
  const meta = value => value ? `<span class="cabinet-meta">${esc(value)}</span>` : "";
  const poster = page === "build" && item.kind !== "sheet";
  const { posterAttributes, posterArt, tierBadge } = MingdingCharacterDirectory;
  let content;
  if (page === "build") {
    const count = item.skillCount > 0 ? `${item.skillCount} 技能` : "";
    const info = [MingdingCharacterDirectory.original(item) ? "我的原创" : "", item.author || (!MingdingCharacterDirectory.original(item) && item.sourceLabel), count].filter(Boolean);
    const label = review && cabinetReviewLabels[review];
    const lamp = review ? `<span class="cabinet-build-lamp" data-review-level="${review}" data-build-tooltip="协议审阅：${label}"
      aria-label="协议审阅：${label}"><i aria-hidden="true"></i>${label}</span>` : "";
    const dossierLamp = item.kind === "dossier" && review ? `<span class="cabinet-build-lamp cabinet-build-lamp--dot" data-review-level="${review}" data-build-tooltip="协议审阅：${label}"
      aria-label="协议审阅：${label}"><i aria-hidden="true"></i></span>` : "";
    if (item.kind === "sheet") {
      const badge = badgeMarkup(item.badge);
      content = cabinetBuildPortrait(item, "cabinet-snapshot-art", "card", item.badge?.icon || "sheet") + `<span class="cabinet-build-caption">
        ${title}${badge ? `<span class="cabinet-snapshot-type">${badge}</span>` : meta(info.join(" · "))}
        </span>${lamp}`;
    } else {
      content = posterArt(item) + dossierLamp +
        `<span class="gallery-caption cabinet-build-caption">${title}${meta(info.join(" · "))}
          ${item.kind === "dossier" && item.badge ? `<span class="cabinet-snapshot-type">${badgeMarkup(item.badge)}</span>` : ""}</span>`;
    }
  } else if (page === "events") {
    const count = [item.nodeCount != null && `${item.nodeCount} 节点`, item.branchCount != null && `${item.branchCount} 分支`].filter(Boolean);
    const source = item.originKind === "dlc" ? "已安装 DLC" : "我的原创";
    content = `<span class="cabinet-kicker">${source}</span>${status(count.join(" · "))}${title}
      ${item.summary ? `<span class="cabinet-summary">${esc(item.summary)}</span>` : ""}`;
  } else {
    const { matchup, bar, summary } = cabinetReportPreview(item);
    const label = item.roundCount != null ? `${item.roundCount} 回合` : item.reportType === "batch" ? "批量策略对照" : "单场战报";
    const date = formatDate(item.reportTime || item.updatedAt);
    content = `<span class="cabinet-matchup">${matchup}</span>${status(label)}${title}${item.badge ? `<span class="cabinet-snapshot-type">${badgeMarkup(item.badge)}</span>` : ""}${bar}${meta([summary, date].filter(Boolean).join(" · "))}`;
  }
  return `<button type="button" class="cabinet-item${poster ? " gallery-poster" : ""}" data-cabinet-index="${index}" data-kind="${esc(item.kind)}"
    data-id="${esc(item.id)}" data-accent="${accent}" ${item.branchId ? `data-branch-id="${esc(item.branchId)}"` : ""}
    ${item.reportId ? `data-report-id="${esc(item.reportId)}"` : ""} ${poster ? posterAttributes(item) : ""}
    aria-haspopup="dialog" aria-controls="cabinet-sheet">${content}</button>`;
}

const cabinetValueOptions = (items, field) => [...new Set(items.flatMap(item => item[field] || []).filter(Boolean))]
  .sort((a, b) => a.localeCompare(b, "zh-CN")).map(value => [value, value]);

function cabinetFilterMarkup(filter) {
  if (filter.control === "select") {
    return `<div class="cabinet-facet-select"><span>${esc(filter.label)}</span>${StudioControls.select({ label: filter.label, value: filter.values[0][0], options: filter.values.map(([value, label]) => ({ value, label })), attrs: { "data-cabinet-filter": filter.key } })}</div>`;
  }
  return `<div class="cabinet-facet-chips" role="group" aria-label="${filter.label}">
    <span>${filter.label}</span><div class="cabinet-categories">${filter.values.map(([value, label]) =>
      `<button type="button" data-cabinet-filter="${filter.key}" data-filter-value="${esc(value)}" aria-pressed="false">${esc(label)}</button>`).join("")}</div></div>`;
}

const cabinetEmpty = {
  build: {
    all: "在聊天里开始战斗构筑后，方案会收录在这里。",
    tavern: "当前没有可读取的酒馆现装构筑。",
    dossier: "在聊天里开启任意角色的战斗构筑迭代后，会实时收录在此。",
    sheet: "在聊天里打开一份构筑方案后，快照会收录在这里。",
  },
  events: { all: "收藏本地事件档案或安装含事件条目的 DLC 后，事件会在这里出现。" },
  report: { all: "完成一次战斗演练后，战报会收录在这里。" },
};

let cabinetCleanup;
async function renderCabinet({ sync, page, title, items, placeholder, categories = [], filters = [], group, sort, load, sandboxLink, activeProtocol }) {
  StudioPage.title(title);
  items = items.filter(item => item.kind !== "sample");
  const usesSectionScroll = false;
  const letters = [..."ABCDEFGHIJKLMNOPQRSTUVWXYZ", ...(items.some(item => item.dlcInitial === "#") ? ["#"] : [])];
  // Resolve an open sheet before replacing its editor or its tabs.
  const selected = cabinetSelection(new URLSearchParams(location.search),items);
  const oldTab = main.querySelector('.cabinet-sheet [data-build-tab][aria-selected=true], .cabinet-sheet [data-battle-tab][aria-selected=true], .cabinet-sheet [data-event-tab][aria-selected=true]');
  const oldTabAttr = oldTab && [...oldTab.attributes].find(attr => ["data-build-tab","data-battle-tab","data-event-tab"].includes(attr.name));
  const scrollAreas = [".cabinet-sheet-body", ".cabinet-sheet-main"];
  const oldScroll = scrollAreas.map(cls => main.querySelector(cls)?.scrollTop || 0);
  const keyword = main.querySelector(".cabinet-search input")?.value || "";
  const initialSheet = sync && selected.item ? await load(selected.item, selected.round, sync.signal) : null;
  if (sync && !sync.canCommit()) return false;
  cabinetCleanup?.();
  const reportProtoLabel = (() => {
    if (!activeProtocol || typeof activeProtocol !== "object") return "";
    const name = activeProtocol.display_name || (activeProtocol.mode === "official" ? "官方战斗协议" : "更复杂与全面的战斗协议");
    const ver = activeProtocol.protocol_display_version || "";
    const mode = activeProtocol.coord_mode === "2d" ? "2D 网格" : "1D 轴";
    return [name, ver, mode].filter(Boolean).join(" · ");
  })();
  main.innerHTML = `<section class="studio-cabinet${page === "events" ? " event-showcase" : ""}" data-cabinet="${page}"
    ${page === "events" ? "data-event-showcase" : ""} aria-label="${esc(title)}">
    ${page === "events" ? StudioControls.pageBanner({ title: "事件档案", titleId: "events-title" }) : archiveHeading(page)}
    ${page === "report" ? `<details class="report-onboarding"${!items.length ? " open" : ""}><summary>${cabinetIcon("battle", 16)}<strong>3 步读懂战报展板</strong>${reportProtoLabel ? `<small>当前生效：${esc(reportProtoLabel)}</small>` : ""}</summary><ol class="report-onboarding-steps"><li><span class="report-step-no" aria-hidden="true">①</span><div><b>在聊天里发起模拟对战</b><p>直接告诉聊天助手想让哪两位角色交手，或拿同一角色的新旧版本对照，也可顺口指定用一维轴还是二维网格（2D 战场）演练。</p></div></li><li><span class="report-step-no" aria-hidden="true">②</span><div><b>按现行协议跑同骰运批量推演</b><p>助手会自动读取你酒馆当前生效的战斗协议与角色面板，用同骰运跑完单局或多局对照，避免单次脸黑脸白失真。</p></div></li><li><span class="report-step-no" aria-hidden="true">③</span><div><b>回到展板看胜率与逐回合回放</b><p>结果自动收录在这里，可查看伤害、血蓝走势、站位与距离判定，随时检验强度平衡与机制手感。</p></div></li></ol></details>` : ""}
    ${page === "build" ? MingdingBuild.renderProtocol(activeProtocol) : ""}
    <div class="cabinet-controls">
      ${categories.length ? `<div class="cabinet-categories" role="group" aria-label="构筑来源">${categories.map(([id, label]) =>
        `<button type="button" data-kind="${id}" aria-pressed="false">${label} (${items.filter(item => id === "all" || item.kind === id).length})</button>`).join("")}</div>` : ""}
      <label class="cabinet-search"><span>关键词</span><input type="search" placeholder="${esc(placeholder)}" autocomplete="off"></label>
      ${page === "events" ? `<button type="button" class="studio-action" data-new-event>${cabinetIcon("plus", 16)}新建自由事件草稿</button>` : ""}
      ${page === "build" ? `<a class="studio-action" href="/?view=build&amp;compare=1" data-build-compare-open>${cabinetIcon("compare", 16)}双角对比</a>` : ""}
      ${sandboxLink ? `<a class="studio-action" data-new-tactics href="${esc(sandboxLink.href)}">${cabinetIcon("sandbox", 16)}${esc(sandboxLink.label)}</a>` : ""}
    </div>
    ${page === "events" ? `<div class="cabinet-initials character-directory-index" role="group" aria-label="所属 DLC 拼音首字母">
      ${letters.map(letter => `<button type="button" data-initial="${letter}" aria-pressed="false"${letter === "#" ? ' aria-label="其他首字符"' : ""}>${letter}</button>`).join("")}</div>` : ""}
    ${filters.length ? `<div class="cabinet-facets">${filters.map(cabinetFilterMarkup).join("")}</div>` : ""}
    <p class="cabinet-count quiet" role="status"></p>
    <div class="cabinet-items" aria-label="${esc(title)}目录" role="group"${page === "events" ? " data-event-catalog" : ""}></div>
    <dialog class="cabinet-sheet studio-glass-dialog" id="cabinet-sheet" aria-labelledby="cabinet-sheet-title">
      <header class="cabinet-sheet-header">
        <div class="cabinet-sheet-return" data-sheet-return-slot></div>
        <div class="cabinet-sheet-heading"><span class="cabinet-sheet-kicker">${cabinetLabels[page][1]}</span>
          <div class="cabinet-title-line"><h2 id="cabinet-sheet-title"></h2>
            <button class="sheet-rename" type="button" aria-label="重命名标题" data-build-tooltip="重命名标题" hidden>${cabinetIcon("pencil", 15)}</button>
            <span class="cabinet-snapshot-type" data-sheet-type hidden></span></div>
          <span class="sheet-title-message" role="status"></span><span class="cabinet-sheet-protocol" hidden></span></div>
        <div class="cabinet-sheet-actions"><span data-project-exemption></span><a class="cabinet-sheet-link studio-action" hidden></a>
          ${page === "report" ? MingdingBattle.customizeButton() : ""}
          <button type="button" class="cabinet-sheet-close" aria-label="关闭详卡" autofocus>×</button></div>
      </header>
      <div class="cabinet-sheet-body">
        <aside class="cabinet-sheet-rail" aria-label="详卡概览"><div data-sheet-overview></div>
          <${usesSectionScroll ? "nav" : "div"} class="cabinet-sheet-toc" aria-label="详卡分区"></${usesSectionScroll ? "nav" : "div"}></aside>
        <div class="cabinet-sheet-main cabinet-content"></div>
      </div>
    </dialog>
  </section>`;
  const cabinet = main.querySelector(".studio-cabinet");
  const dialog = cabinet.querySelector(".cabinet-sheet");
  const header = dialog.querySelector("#cabinet-sheet-title");
  const protocol = dialog.querySelector(".cabinet-sheet-protocol");
  const link = dialog.querySelector(".cabinet-sheet-link");
  const tactics = dialog.querySelector("[data-sheet-tactics]");
  const body = dialog.querySelector(".cabinet-sheet-body");
  const overview = dialog.querySelector("[data-sheet-overview]");
  const toc = dialog.querySelector(".cabinet-sheet-toc");
  const content = dialog.querySelector(".cabinet-sheet-main");
  const list = cabinet.querySelector(".cabinet-items");
  const search = cabinet.querySelector(".cabinet-search input");
  search.value = keyword;
  const count = cabinet.querySelector(".cabinet-count");
  const categoryButtons = [...cabinet.querySelectorAll(".cabinet-controls button[data-kind]")];
  const initialButtons = [...cabinet.querySelectorAll("[data-initial]")];
  const facetButtons = [...cabinet.querySelectorAll("button[data-filter-value][data-cabinet-filter]")];
  const facetSelects = [...cabinet.querySelectorAll("select[data-cabinet-filter], [data-studio-select][data-cabinet-filter]")];
  const filterValues = Object.fromEntries(filters.map(filter => [filter.key, filter.values[0][0]]));
  const rows = items.map((item, index) => ({ item, index, initial: item.initial, terms: cabinetSearchText(item) }));
  if (sort) rows.sort((first, second) => sort(first.item, second.item));
  const buildGalleries = new Map();
  const visibleByGallery = new Map();
  if (page === "build") {
    for (const [key, label] of cabinetBuildCategories.slice(1)) {
      const gallery = MingdingCharacterDirectory.createSection({
        key, title: label, icon: cabinetIcon(key), originalSort: key === "tavern", originFilter: true,
        collapseWhenEmpty: key === "dossier",
        sectionClass: "cabinet-build-group", gridClass: "cabinet-build-grid",
        onCount(visible) {
          visibleByGallery.set(key, visible);
          const total = [...visibleByGallery].reduce((sum, [group, amount]) => sum + (buildGalleries.get(group).section.isConnected ? amount : 0), 0);
          count.textContent = `${total} 条档案`;
        },
      });
      gallery.section.dataset.cabinetGroup = key;
      buildGalleries.set(key, gallery);
    }
  }
  const historyKey = performance.timeOrigin;
  let category = "all", selectedLetter = "", active;
  let activeRequest;
  let sections = [], tocFrame = 0, preserveTocUntil = 0;
  history.scrollRestoration = "manual";

  const rename = dialog.querySelector(".sheet-rename");
  const typeBadge = dialog.querySelector("[data-sheet-type]");
  const titleMessage = dialog.querySelector(".sheet-title-message");

  function paintTitle(item, title) {
    header.innerHTML = StudioControls.version(title);
    typeBadge.innerHTML = badgeMarkup(item.badge);
    typeBadge.hidden = !typeBadge.innerHTML;
    rename.hidden = !(["build", "report"].includes(page) && ["sheet", "dossier"].includes(item.kind));
  }

  rename.addEventListener("click", () => {
    const item = active?.item;
    if (!item || dialog.querySelector(".sheet-edit")) return;
    const previous = header.textContent;
    const form = document.createElement("form");
    form.className = "sheet-edit";
    form.setAttribute("aria-label", "编辑标题与备注");
    form.innerHTML = `<label>标题<input name="title" aria-label="新标题" maxlength="120" required></label>
      <label>备注（选填）<input name="label" aria-label="备注（选填）" maxlength="20" placeholder="留空隐藏"></label>
      <div class="sheet-edit-actions"><button type="button" data-edit-cancel>取消</button><button type="submit">保存</button></div>`;
    const title = form.elements.namedItem("title"), label = form.elements.namedItem("label");
    title.value = previous;
    label.value = badgeNoteText(item.badge);
    const preservedIcon = (typeof item.badge === "object" && item.badge?.icon) || (page === "report" ? "battle" : "spark");
    titleMessage.textContent = "";
    rename.parentElement.append(form);
    title.focus();
    title.select();
    let saving = false;
    function close() {
      form.remove();
      if (active?.item === item) rename.focus({ preventScroll: true });
    }
    form.onkeydown = event => {
      if (event.key === "Escape" && !event.isComposing) {
        event.preventDefault(); event.stopPropagation();
        if (!saving) close();
      }
    };
    form.querySelector("[data-edit-cancel]").onclick = close;
    form.onsubmit = async event => {
      event.preventDefault();
      if (saving || active?.item !== item) return;
      const noteText = label.value.trim();
      const payload = { kind: item.kind, id: item.id, branchId: item.branchId, reportId: item.reportId,
        title: title.value.trim(), badge: noteText ? { label: noteText, icon: preservedIcon } : null };
      if (!payload.title) { title.focus(); return; }
      saving = true;
      try {
        let result;
        try {
          result = await request("showcase/rename", { body: payload });
        } catch (error) {
          if (error.status !== 423) throw error;
          if (!window.confirm(error.message)) return;
          result = await request("showcase/rename", { body: { ...payload, confirmed: true } });
        }
        item.title = result.title;
        item.badge = result.badge ?? null;
        const row = rows.find(row => row.item === item);
        if (row) row.terms = cabinetSearchText(item);
        refreshList();
        if (active?.item === item) {
          active.opener = list.querySelector(`[data-cabinet-index="${items.indexOf(item)}"]`);
          paintTitle(item, item.title);
          titleMessage.textContent = "标题与备注已保存";
        }
        close();
      } catch (error) {
        if (active?.item === item) titleMessage.textContent = error.message;
      } finally { saving = false; }
    };
  });

  function refreshList() {
    const terms = search.value.normalize("NFKC").toLocaleLowerCase("zh-CN").trim().split(/\s+/u);
    for (const button of categoryButtons) button.setAttribute("aria-pressed", String(button.dataset.kind === category));
    for (const button of facetButtons) {
      button.setAttribute("aria-pressed", String(button.dataset.filterValue === filterValues[button.dataset.cabinetFilter]));
    }
    const catalog = rows.filter(row => category === "all" || row.item.kind === category);
    const candidates = catalog.filter(row => terms.every(term => row.terms.includes(term)) &&
      filters.every(filter => filter.matches(row.item, filterValues[filter.key])));
    const empty = catalog.length ? "没有匹配的条目。" : cabinetEmpty[page][category];
    if (page === "build") {
      const groupedRows = new Map(
        [...buildGalleries].map(([key]) => [key, candidates.filter(row => group(row.item) === key)]),
      );
      const galleries = [...buildGalleries].filter(([key]) => {
        if (category !== "all" && key !== category) return false;
        // 「聊天临时构筑」数量为 0 时彻底隐藏不渲染，仅 > 0 时按需展示
        if (key === "sheet" && (groupedRows.get("sheet")?.length || 0) === 0) return false;
        return true;
      });
      if (!galleries.some(([key]) => key === "sheet")) visibleByGallery.set("sheet", 0);
      const sections = galleries.map(([, gallery]) => gallery.section);
      if (list.children.length !== sections.length || sections.some((section, index) => list.children[index] !== section)) {
        list.replaceChildren(...sections);
      }
      for (const [key, gallery] of galleries) {
        gallery.update(groupedRows.get(key) || [], ({ item, index }) => cabinetCard(page, item, index),
          terms[0] ? empty : cabinetEmpty.build[key], { searching: terms.length > 0 });
        bindCabinetPortraits(gallery.grid);
      }
      return;
    }
    const available = new Set(candidates.map(row => row.item.dlcInitial));
    for (const button of initialButtons) {
      button.disabled = button.dataset.initial !== selectedLetter && !available.has(button.dataset.initial);
      button.setAttribute("aria-pressed", String(button.dataset.initial === selectedLetter));
    }
    const matches = selectedLetter ? candidates.filter(row => row.item.dlcInitial === selectedLetter) : candidates;
    count.textContent = `${matches.length} ${page === "report" ? "份战报" : "条事件"}`;
    let previousGroup;
    const emptyMarkup = `<p class="quiet">${esc(empty)}</p>`;
    list.innerHTML = matches.length ? matches.map(({ item, index }) => {
      const label = group?.(item);
      const heading = label && label !== previousGroup ? `<h2 class="cabinet-group-heading">${esc(label)}</h2>` : "";
      previousGroup = label;
      return heading + cabinetCard(page, item, index);
    }).join("") : emptyMarkup;
    bindCabinetPortraits(list);
  }

  function setCurrentSection(id) {
    for (const button of toc.querySelectorAll("[data-sheet-target]")) {
      if (button.dataset.sheetTarget === id) button.setAttribute("aria-current", "location");
      else button.removeAttribute("aria-current");
    }
  }

  function sheetScroller() {
    return ["auto", "scroll"].includes(getComputedStyle(content).overflowY) ? content : body;
  }

  function jumpToSection(id, focus = true) {
    const target = sections.find(section => section.id === id);
    if (!target) return;
    setCurrentSection(id);
    const scroller = sheetScroller();
    const position = target.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop - 14;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    preserveTocUntil = performance.now() + (reduced ? 50 : 650);
    scroller.scrollTo({ top: position, behavior: reduced ? "instant" : "smooth" });
    if (focus) {
      target.tabIndex = -1;
      target.focus({ preventScroll: true });
    }
  }

  function syncCurrentSection() {
    if (tocFrame) return;
    tocFrame = requestAnimationFrame(() => {
      tocFrame = 0;
      if (!active || !sections.length || performance.now() < preserveTocUntil) return;
      const scroller = sheetScroller();
      if (scroller.scrollHeight > scroller.clientHeight + 8
        && scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 24) {
        setCurrentSection(sections[sections.length - 1].id);
        return;
      }
      const viewport = scroller.getBoundingClientRect();
      const line = viewport.top + 48;
      const current = toc.querySelector("[aria-current]")?.dataset.sheetTarget;
      const reached = sections.map(section => ({ id: section.id, top: section.getBoundingClientRect().top }))
        .filter(section => section.top <= line)
        .sort((a, b) => b.top - a.top || Number(b.id === current) - Number(a.id === current));
      setCurrentSection(reached[0]?.id || sections[0].id);
    });
  }

  async function select(item, round, { opener, updateRound = false, prepared } = {}) {
    activeRequest?.abort();
    const controller = new AbortController();
    activeRequest = controller;
    if (!active) active = { scroll: window.scrollY, opener };
    const { item: previousItem } = active;
    active.item = item;
    active.round = round;
    if (opener) history.pushState({ cabinet: historyKey }, "", cabinetLink(page, item, round));
    if (updateRound) history.replaceState(history.state, "", cabinetLink(page, item, round));
    if (previousItem !== item) {
      dialog.querySelector(".sheet-edit")?.remove();
      dialog.querySelector("[data-sheet-return-slot]")?.replaceChildren();
      titleMessage.textContent = "";
      paintTitle(item, item.title || cabinetLabels[page][1]);
      rename.hidden = true;
      protocol.hidden = true;
      link.hidden = true;
      if (tactics) tactics.hidden = true;
      overview.replaceChildren();
      toc.replaceChildren();
      toc.hidden = false;
      sections = [];
      preserveTocUntil = 0;
    }
    function refreshToc({ resetScroll = true } = {}) {
      if (!usesSectionScroll) return [];
      sections = [...content.querySelectorAll("[data-sheet-section][id]")]
        .filter(section => !section.hidden && !section.closest("[hidden]"));
      toc.innerHTML = sections.map((section, index) => `<button type="button" data-sheet-target="${esc(section.id)}"
        aria-controls="${esc(section.id)}"${index ? "" : ' aria-current="location"'}>${esc(section.dataset.sheetSection)}</button>`).join("");
      toc.hidden = !sections.length;
      preserveTocUntil = 0;
      for (const section of sections) {
        const depth = section.dataset.arrangementDepth;
        if (!depth || depth === "0") continue;
        const tab = toc.querySelector(`[data-sheet-target="${CSS.escape(section.id)}"]`);
        if (!tab) continue;
        tab.dataset.arrangementDepth = depth;
        tab.style.setProperty("--event-chapter-depth", depth);
      }
      if (resetScroll) {
        content.scrollTop = 0;
        if (!["auto", "scroll"].includes(getComputedStyle(content).overflowY)) body.scrollTop = 0;
      }
      return sections;
    }
    content.setAttribute("aria-busy", "true");
    content.innerHTML = '<p class="quiet" role="status">正在读取所选条目…</p>';
    if (!dialog.open) dialog.showModal();
    if (!updateRound) body.scrollTop = content.scrollTop = 0;
    try {
      const result = prepared || await load(item, round, controller.signal);
      if (controller.signal.aborted) return;
      const exemption = dialog.querySelector("[data-project-exemption]");
      if ((["build", "events"].includes(page) && item.kind === "dossier") || (page === "build" && item.kind === "tavern")) {
        globalThis.StudioPreferences?.mount(exemption, { ...(item.kind === "tavern" ? {sourceRef:item.id} : {projectId:item.id}), projectName:item.title });
        controller.signal.addEventListener("abort", () => exemption.replaceChildren(), { once: true });
      }
      const customize = dialog.querySelector("[data-report-customize]");
      if (customize) customize.hidden = !result.customizable;
      paintTitle(item, result.title || item.title || cabinetLabels[page][1]);
      protocol.textContent = result.protocol || "";
      protocol.hidden = !result.protocol;
      link.hidden = !result.link;
      if (result.link) {
        link.href = result.link;
        link.innerHTML = cabinetIcon("external", 15) + esc(result.linkLabel || "打开完整档案");
      }
      if (tactics) {
        tactics.hidden = !result.tacticsLink;
        if (result.tacticsLink) tactics.href = result.tacticsLink;
      }
      overview.innerHTML = result.rail || "";
      bindCabinetPortraits(overview, page === "build" ? "full" : "thumb");
      content.innerHTML = result.html || "";
      if (usesSectionScroll) {
        refreshToc({ resetScroll: false });
      } else if (page === "report") {
        toc.hidden = false;
        toc.innerHTML = result.tablist || "";
      } else {
        toc.hidden = false;
      }
      result.bind?.(content, controller.signal, { toc, overview, refreshToc });
      StudioControls.enhanceSelects(dialog);
    } catch (error) {
      if (!controller.signal.aborted) showError(error, content);
    } finally {
      if (!controller.signal.aborted) content.removeAttribute("aria-busy");
    }
  }

  function dismiss(fromHistory = false) {
    dialog.querySelector(".sheet-edit")?.remove();
    dialog.querySelector("[data-sheet-return-slot]")?.replaceChildren();
    if (!active) return;
    const { scroll, opener } = active;
    active = null;
    activeRequest?.abort();
    if (dialog.open) dialog.close();
    content.removeAttribute("aria-busy");
    content.replaceChildren();
    overview.replaceChildren();
    toc.replaceChildren();
    sections = [];
    if (!fromHistory) {
      if (history.state?.cabinet === historyKey) history.back();
      else history.replaceState(history.state, "", cabinetLink(page));
    }
    if (opener?.isConnected) opener.focus({ preventScroll: true });
    window.scrollTo({ top: scroll, behavior: "instant" });
  }

  search.addEventListener("input", () => {
    if (page === "build") selectedLetter = "";
    refreshList();
  });
  for (const button of categoryButtons) button.addEventListener("click", () => {
    const next = button.dataset.kind;
    if (next === category) return;
    category = next;
    search.value = "";
    selectedLetter = "";
    refreshList();
  });
  for (const button of initialButtons) button.addEventListener("click", () => {
    selectedLetter = selectedLetter === button.dataset.initial ? "" : button.dataset.initial;
    refreshList();
  });
  for (const button of facetButtons) button.addEventListener("click", () => {
    filterValues[button.dataset.cabinetFilter] = button.dataset.filterValue;
    refreshList();
  });
  for (const select of facetSelects) select.addEventListener("change", () => {
    filterValues[select.dataset.cabinetFilter] = select.value;
    refreshList();
  });
  list.addEventListener("click", event => {
    const button = event.target.closest("[data-cabinet-index]");
    if (!button) return;
    const picked = items[Number(button.dataset.cabinetIndex)];
    if (page === "report" && window.CodexSheet?.open) {
      openBattleReportInSheet(picked, { round: 1, baseUrl: location.href });
      return;
    }
    select(picked, 1, { opener: button });
  });
  const compareLink = cabinet.querySelector("[data-build-compare-open]");
  if (compareLink && compareLink.tagName === "BUTTON") {
    compareLink.addEventListener("click", () => {
      location.assign(window.MingdingBuildCompare?.buildHref?.() || "/?view=build&compare=1");
    });
  }
  dialog.querySelector(".cabinet-sheet-close").addEventListener("click", () => dismiss());
  dialog.addEventListener("cancel", event => { event.preventDefault(); dismiss(); });
  dialog.addEventListener("close", () => { if (!dialog.open) dismiss(); });
  let pressedBackdrop = false;
  const isBackdrop = event => {
    if (event.target !== dialog) return false;
    const rect = dialog.getBoundingClientRect();
    return event.clientX < rect.left || event.clientX >= rect.right || event.clientY < rect.top || event.clientY >= rect.bottom;
  };
  dialog.addEventListener("pointerdown", event => { pressedBackdrop = isBackdrop(event); });
  if (usesSectionScroll) {
    for (const scroller of [content, body]) scroller.addEventListener("scroll", syncCurrentSection, { passive: true });
    for (const type of ["wheel", "touchstart", "keydown"]) dialog.addEventListener(type, () => { preserveTocUntil = 0; }, { passive: true });
  }
  dialog.addEventListener("click", event => {
    if (pressedBackdrop && isBackdrop(event)) dismiss();
    pressedBackdrop = false;
    const button = usesSectionScroll && event.target.closest("[data-sheet-target]");
    if (button) jumpToSection(button.dataset.sheetTarget);
  });
  content.addEventListener("click", event => {
    const anchor = event.target.closest("[data-cabinet-round]");
    if (!active || !anchor || event.defaultPrevented || event.button !== 0 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    select(active.item, Number(anchor.dataset.cabinetRound), { updateRound: true });
  });
  content.addEventListener("change", event => {
    const selected = event.target.closest("[data-ledger-round][data-sheet-ledger]");
    if (!active || !selected) return;
    active.round = JSON.parse(selected.dataset.roundNumbers)[Number(selected.value)];
    history.replaceState(history.state, "", cabinetLink(page, active.item, active.round));
  });
  const navigation = new AbortController();
  cabinetCleanup = () => { navigation.abort(); activeRequest?.abort(); active = null; };
  if (window.StudioRouter?.onPopState) {
    window.StudioRouter.onPopState(() => {
      if (window.CodexSheet?.isOpen?.()) return false;
      const next = cabinetSelection(new URLSearchParams(location.search), items);
      if (next.item) {
        if (page === "report" && window.CodexSheet?.open) openBattleReportInSheet(next.item, { round: next.round });
        else select(next.item, next.round);
        return true;
      }
      if (active) { dismiss(true); return true; }
      return false;
    }, { priority: 20, signal: navigation.signal });
  }
  refreshList();
  if (selected.item) {
    if (page === "report" && window.CodexSheet?.open) {
      openBattleReportInSheet(selected.item, { round: selected.round, baseUrl: "/?view=report" });
    } else {
      await select(selected.item, selected.round, {prepared:initialSheet});
    }
  }
  if (sync && oldTabAttr) dialog.querySelector(`[${oldTabAttr.name}="${CSS.escape(oldTabAttr.value)}"]`)?.click();
  if (sync) scrollAreas.forEach((cls,i) => { dialog.querySelector(cls).scrollTop = oldScroll[i]; });
}

function buildSheet(page, item) {
  const tier = item.lifeTier ?? page.value?.lifeTier;
  const tierLabel = Number.isFinite(tier) ? `第 ${tier} 层级` : tier;
  const rail = `${item.portraitKey ? cabinetBuildPortrait(item, "cabinet-sheet-portrait", "card") : ""}<div class="cabinet-sheet-facts">
    ${eventDetails([["层级", tierLabel], ["作者", item.author], ["来源", item.sourceLabel], ["版本状态", item.status]])}
    ${page.sourceLabel ? `<p class="build-source-badge">${esc(page.sourceLabel)}</p>` : ""}
    <div class="cabinet-sheet-review" data-build-review-controls></div></div>`;
  const link = item.kind === "dossier" ? { dossier: item.id, branch: item.branchId } :
    item.kind === "tavern" ? { sourceRef: item.id } : null;
  return {
    title: page.title, rail, protocol: MingdingBuild.protocolTitle(page.compliance?.active_protocol),
    link: link && "/?" + query(link), linkLabel: "查看人物设定",
    tacticsLink: MingdingBuild.tacticsLink(page.value, item),
    bind(content, signal, { toc, overview }) {
      const params = new URLSearchParams(location.search);
      const index = key => params.has(key) ? Number(params.get(key)) : undefined;
      MingdingBuild.mount(content, page.value, { tabs: toc, reviewControls: overview.querySelector("[data-build-review-controls]"),
        compliance: page.compliance, diff: page.diff, diffs: page.diffs, emptyMessage: page.emptyMessage, signal,
        hideProtocol: true,
        dossierId: item.kind === "dossier" ? item.id : undefined,
        branchId: item.kind === "dossier" ? (item.branchId || "main") : undefined,
        sourceRef: item.kind === "tavern" ? item.id : undefined,
        collectContext: {
          dossierId: item.kind === "dossier" ? item.id : undefined,
          branchId: item.kind === "dossier" ? (item.branchId || "main") : undefined,
          sourceRef: item.kind === "tavern" ? item.id : page.value?.sourceRef,
          sourceName: item.title || page.value?.characterName || page.title,
          sourceTier: item.lifeTier ?? page.value?.lifeTier,
        },
        initialView: params.get("perspective"), initialSection: params.get("section"),
        initialPlan: index("plan"), initialLeft: index("left"), initialRight: index("right"),
        onSwitch() {
          const scroller = content.querySelector(".build-tab-panel") || content;
          if (scroller?.scrollTop) scroller.scrollTop = 0;
        } });
    },
  };
}

function reportSheet(value, item, { round, portraits, saved = false, caseId, directReplay, skillGlossary, onOpenCharacterCard } = {}) {
  const report = value?.report || value;
  const simulation = report?.simulation;
  const { bar, summary, named, distribution } = cabinetReportPreview(item);
  const names = item.participants?.length
    ? item.participants
    : (simulation?.participants?.length ? simulation.participants.map(actor => actor.name).filter(Boolean) : named);
  const people = names.map(name => {
    const portrait = item.participantPortraits?.find(actor => actor.name === name)
      || (Array.isArray(portraits) ? portraits.find(actor => actor.name === name) : portraits?.[name]);
    const mc = simulation?.participants.find(actor => actor.name === name)?.mc;
    return `<button type="button" class="cabinet-report-actor-btn" data-actor-name="${esc(name)}" title="查看「${esc(name)}」档案">${cabinetPortrait({ name, ...portrait })}<strong>${esc(name)}</strong>${MingdingBattle.mcBadge(mc, true)}</button>`;
  }).join("");
  const number = saved ? (report?.rounds?.[0]?.number ?? round) : round;
  const roundLink = (step, label, icon) => `<a class="studio-action" href="${esc(cabinetLink("report", item, step))}" data-cabinet-round="${step}">${cabinetIcon(icon, 15)}${label}</a>`;
  const replayNav = saved && report?.rounds?.length && report.roundCount > 1 ? `<nav class="review-actions" aria-label="回合翻页">
    ${number > 1 ? roundLink(number - 1, "上一回合", "back") : ""}
    ${number < report.roundCount ? roundLink(number + 1, "下一回合", "forward") : ""}</nav>` : "";
  const setup = saved && report?.sources && report?.setup && report?.rounds?.[0] ? renderBattleSetup(report, report.rounds[0]) : undefined;
  const replay = MingdingBattle.renderSheetReplay(value, {
    portraits,
    round: number,
    caseId,
    directReplay,
    replayNav,
    setup,
    skillGlossary: skillGlossary || report.skillGlossary || [],
    reportKey: [item.kind, item.id, item.branchId, item.reportId].join(":"),
    request,
    onOpenCharacterCard,
  });
  const count = simulation && `${simulation.totalBattles.toLocaleString("zh-CN")} 场`;
  const rates = ["first", "second", "unresolved"].filter(side => Number.isFinite(item.winRates?.[side]));
  const caption = count ? `<p class="cabinet-report-summary" role="group" aria-label="${esc(summary)}，${count}">
    ${rates.map(side => `<span aria-hidden="true" data-report-rate="${side}">${cabinetPercent.format(item.winRates[side])}</span>`).join("")}
    <span aria-hidden="true">${count}</span></p>` : "";
  const rail = people || caption ? `<section class="cabinet-sheet-overview" aria-label="对战双方">
    ${people ? `<div class="cabinet-report-people">${people}</div>` : ""}
    ${distribution.length && caption ? bar : ""}${caption}</section>` : "";
  const version = report?.sources?.protocol?.version;
  const protocol = replay.protocol || (version && (/^\d/.test(version) ? `扩展战斗协议 ${version}` : version));
  return {
    title: report?.title || item.title,
    rail,
    html: replay.html,
    tablist: replay.tablist,
    protocol,
    link: "",
    customizable: !!replay.customizable,
    bind(content, signal, extraOpts = {}) {
      replay.bind?.(content, signal, { onOpenCharacterCard, ...extraOpts });
      MingdingBattle.centerAxes(content);
    },
  };
}

async function renderShowcase(sync) {
  const build = view === "build";
  const { items, active_protocol } = await request("cabinet", { params: { view } });
  return renderCabinet({sync,
    page: view, title: build ? "构筑展板" : "战报展板", items, activeProtocol:active_protocol,
    placeholder: build ? "查找角色或构筑" : "按角色或战报标题查找",
    categories: [],
    group: build ? item => item.kind : undefined,
    ...(!build && MingdingBattle.catalogOptions(items.filter(item => item.kind !== "sample"))),
    async load(item, round, signal) {
      const context = { dossierId: item.id, branchId: item.branchId };
      if (!build && item.kind === "dossier" && item.reportId) {
        const { report, portraits, skillGlossary } = await request("battles", { params: { ...context, reportId: item.reportId, round }, signal });
        return reportSheet(report, item, { round, portraits, skillGlossary, saved: true });
      }
      const params = { view,
        ...(item.kind === "dossier" && context),
        ...(item.kind === "sheet" && { sheet: item.id }),
        ...(item.kind === "tavern" && { sourceRef: item.id }),
      };
      const page = await request("showcase", { params, signal });
      if (Object.hasOwn(page, "badge")) item.badge = page.badge;
      const replayRoute = new URLSearchParams(location.search);
      const direct = replayRoute.get("sheet") === item.id && (replayRoute.has("case") || replayRoute.has("round"));
      return build ? buildSheet(page, item) : { ...reportSheet(page.value, item, {
        round: direct ? (replayRoute.get("round") ?? round) : round,
        caseId: direct ? replayRoute.get("case") : undefined, directReplay: direct, portraits: page.portraits, skillGlossary: page.skillGlossary,
      }), title: page.title };
    },
  });
}

async function renderDossier(sync) {
  const rawTab = route.get("tab");
  const stageHint = rawTab || view;
  const stage = ["combat", "export", "raw"].includes(stageHint) ? (stageHint === "raw" ? "export" : stageHint) : undefined;
  const dossier = await request("dossier", { params: { ...contextArgs, stage } });
  const markdown = [];
  let body, graph, combatBuildPage = null;
  const isEvent = dossier.kind === "event" || Boolean(dossier.event_graph);
  if (isEvent) highlightStudioNavigation("events");
  const activeView = effectiveDossierView(rawTab, view, isEvent);
  const autoOpenExport = view === "export";
  if (activeView === "evolution") {
    const versionId = route.get("version");
    const version = versionId ? await request("version", { params: { ...contextArgs, versionId } }) : null;
    if (isEvent) {
      if (version) {
        body = renderVersions(dossier, version);
      } else {
        const diffData = await request("diff", { params: contextArgs });
        body = MingdingEdition.renderDiff(diffData)
          + '<section class="detail-section"><h2>历史版本</h2>' + renderVersions(dossier) + "</section>";
      }
    } else {
      const lineageSlot = '<section class="detail-section" data-version-lineage-slot></section>';
      body = version ? lineageSlot + renderVersions(dossier, version) : lineageSlot;
    }
  } else if (activeView === "raw") {
    body = MingdingEdition.renderRawTab(dossier);
  } else if (activeView === "combat") {
    try {
      combatBuildPage = await request("showcase", { params: { view: "build", dossierId, branchId } });
    } catch (error) {
      combatBuildPage = { emptyMessage: error?.message || "暂未读取到此方向的构筑数据。", value: { plans: [] } };
    }
    body = MingdingEdition.renderCombat(dossier, combatBuildPage);
  } else if (activeView === "graph") {
    graph = dossierEventGraph(dossier.event_graph);
    body = renderDossierGraph(graph, dossier.name);
  } else if (activeView === "battles") {
    const reportId = route.get("battle");
    const params = reportId ? { ...contextArgs, reportId, round: route.get("round") || 1 } : contextArgs;
    body = renderBattleReport(await request("battles", { params }));
  } else {
    const manuscript = renderManuscript(dossier, markdown);
    body = isEvent ? manuscript : `<div class="edition-manuscript-layout">${renderDossierIdentity(dossier)}
      <div class="edition-manuscript-flow"><div data-dossier-relations></div>${manuscript}</div></div>`;
  }
  if (sync && !sync.canCommit()) return false;
  main.innerHTML = dossierHeader(dossier, activeView) + body;
  if (!isEvent) MingdingEdition.bindCompletenessBar(main);
  globalThis.StudioPreferences?.mount(main.querySelector("[data-exemption-slot]"), { projectId: dossierId, projectName: dossier.name });

  // 顶部工具栏弹窗与「更多 ▾」菜单接线（使用 AbortController 防僵尸监听泄漏）
  if (renderDossier._menuAbort) renderDossier._menuAbort.abort();
  const menuAbort = typeof AbortController === "function" ? new AbortController() : null;
  renderDossier._menuAbort = menuAbort;
  const menuOpt = menuAbort ? { signal: menuAbort.signal } : undefined;
  const moreToggle = main.querySelector("[data-edition-more-toggle]");
  const morePanel = main.querySelector("[data-edition-more-panel]");
  if (moreToggle && morePanel) {
    const setMoreOpen = open => {
      morePanel.hidden = !open;
      moreToggle.setAttribute("aria-expanded", String(open));
      if (open) MingdingEdition.positionMoreMenu?.(moreToggle, morePanel);
    };
    moreToggle.addEventListener("click", event => {
      event.stopPropagation();
      setMoreOpen(morePanel.hidden);
    }, menuOpt);
    document.addEventListener("click", event => {
      if (!morePanel.hidden && !morePanel.contains(event.target) && !moreToggle.contains(event.target)) setMoreOpen(false);
    }, menuOpt);
    document.addEventListener("keydown", event => {
      if (event.key === "Escape" && !morePanel.hidden) { setMoreOpen(false); moreToggle.focus({ preventScroll: true }); }
    }, menuOpt);
    main.querySelector("[data-edition-open-bind]")?.addEventListener("click", () => {
      setMoreOpen(false);
      MingdingEdition.openBindSourceModal(dossier, request, () => renderDossier());
    }, menuOpt);
    main.querySelector("[data-edition-open-delete]")?.addEventListener("click", () => {
      setMoreOpen(false);
      MingdingEdition.openDeleteDossierModal(dossier, request);
    }, menuOpt);
  }
  main.querySelector(".edition-toolbar [data-edition-open-export]")?.addEventListener("click", () => {
    MingdingEdition.openExportModal(dossier, request);
  });

  // 人物设定首屏立绘加载与「管理立绘」入口
  const heroImg = main.querySelector("[data-edition-portrait-img]");
  if (heroImg) {
    const key = heroImg.dataset.portraitKey;
    const url = heroImg.dataset.portraitUrl;
    const fallback = heroImg.parentElement.querySelector("[data-portrait-fallback]");
    heroImg.addEventListener("load", () => { fallback.hidden = true; }, {once:true});
    StudioReader.loadPortraitImage(heroImg, /^[a-f0-9]{64}$/.test(key) ? `/api/studio/portrait?key=${key}&variant=card` : url, url || null, () => {
      heroImg.remove();
      fallback.querySelector("span").textContent = "立绘暂未载入";
    });
  }
  main.querySelector("[data-edition-manage-portrait]")?.addEventListener("click", () => {
    StudioReader.openPortraitManager?.({
      targetKey: `dossier:${dossierId}`,
      characterName: dossier.name,
      onSaved: () => renderDossier(),
    });
  });

  for (const prose of main.querySelectorAll("[data-manuscript-copy]")) {
    const copyText = markdown[prose.dataset.manuscriptCopy] || "";
    const isCharInfo = /<char_info>[\s\S]*<\/char_info>/i.test(copyText);
    StudioReader.render(prose, copyText, { bodyFormat: isCharInfo ? "text" : "markdown" });
  }
  if (activeView === "persona") {
    const manuscriptBook = main.querySelector(".manuscript-book");
    if (manuscriptBook && typeof window.StudioReader?.attachFloatingToc === "function") {
      const chapterHeads = [...manuscriptBook.querySelectorAll(".manuscript-chapter > h2")];
      const proseHeads = [...manuscriptBook.querySelectorAll(".manuscript-prose :is(h2, h3)")];
      let tocHeadings = [];
      if (chapterHeads.length >= 2) {
        tocHeadings = chapterHeads.map(node => ({ node, label: node.textContent.trim(), depth: 0 }));
      } else if (proseHeads.length >= 2) {
        tocHeadings = proseHeads.map(node => ({
          node,
          label: node.textContent.trim(),
          depth: node.tagName === "H3" ? 1 : 0,
        }));
      } else {
        const merged = [...chapterHeads, ...proseHeads].filter(node => node.textContent.trim());
        tocHeadings = merged.map(node => ({
          node,
          label: node.textContent.trim(),
          depth: node.matches(".manuscript-prose h3") ? 1 : 0,
        }));
      }
      tocHeadings = tocHeadings.filter(item => item.label);
      if (tocHeadings.length >= 2) {
        window.StudioReader.attachFloatingToc(manuscriptBook, tocHeadings, { title: "章节目录" });
      }
    }
  }
  if (activeView === "raw") {
    MingdingEdition.bindRawTab(main, dossier, request);
  }
  if (activeView === "combat" && combatBuildPage?.value?.plans?.length) {
    const buildSlot = main.querySelector("[data-edition-build-slot]");
    if (buildSlot) {
      const initialPlan = combatBuildPage.value.plans.length > 1 ? combatBuildPage.value.plans.length - 1 : 0;
      const tierNum = Number(combatBuildPage.value?.lifeTier ?? dossier.lifeTier ?? dossier.structured_draft?.lifeTier);
      const sidebar = {
        portraitUrl: resolvePortraitUrl(dossier.portrait),
        title: dossier.name,
        subtitle: dossier.branch_name && dossier.branch_name !== "主线" ? `分支 · ${dossier.branch_name}` : (dossier.tavernStatus?.version || ""),
        badges: Number.isInteger(tierNum) && tierNum >= 1 && tierNum <= 7 ? [{ label: MingdingCharacterDirectory.tierLabel(tierNum), tier: tierNum }] : [],
        sourceBadge: dossier.tavernStatus?.sourceRef ? "本地修订稿构筑" : "独立本地草稿构筑",
        tacticsHref: MingdingBuild.tacticsLink(combatBuildPage.value, { kind: "dossier", id: dossierId, branchId, title: dossier.name }),
      };
      MingdingBuild.mount(buildSlot, combatBuildPage.value, {
        compliance: combatBuildPage.compliance,
        activeProtocol: dossier.completeness?.activeProtocol || combatBuildPage.compliance?.active_protocol,
        diff: combatBuildPage.diff,
        diffs: combatBuildPage.diffs,
        emptyMessage: combatBuildPage.emptyMessage,
        dossierId,
        branchId,
        initialView: "single",
        initialPlan,
        initialComplianceFilter: route.get("compliance") || "",
        focusSection: route.get("focusSection") || "",
        focusCard: route.get("focusCard") || "",
        layout: "split",
        sidebar,
        collectContext: {
          dossierId,
          branchId,
          sourceRef: dossier.tavernStatus?.sourceRef,
          sourceName: dossier.name,
          sourceTier: combatBuildPage.value?.lifeTier,
        },
      });
    }
  }
  if (activeView === "evolution" && !isEvent) {
    const lineageSlot = main.querySelector("[data-version-lineage-slot]");
    if (lineageSlot) {
      window.MingdingLineage?.mountEvolutionWorkspace?.(lineageSlot, {
        dossier,
        dossierId,
        branchId,
        versionId: route.get("version") || undefined,
        request,
        isInstalledView: false,
      });
      main.querySelectorAll("[data-version-pick]").forEach(btn => {
        btn.addEventListener("click", () => {
          lineageSlot.dispatchEvent(new CustomEvent("ld:pick-compare", {
            detail: { side: btn.dataset.versionPick, versionId: btn.dataset.versionId },
          }));
        });
      });
    }
  }
  StudioPage.title(dossier.name);
  main.querySelector("#direction-select")?.addEventListener("change", event => {
    location.assign(dossierLink({ branch: event.target.value, tab: activeView === "persona" ? null : activeView }));
  });
  if (graph) bindDossierGraph(graph);
  if (activeView === "evolution") MingdingEdition.bind(main, dossier, request);
  if ((activeView === "persona" || activeView === "evolution" && route.has("version")) && !isEvent) {
    const relSlot = main.querySelector("[data-dossier-relations]") || main;
    MingdingCharacterRelations.mount(relSlot, {
      dossierId, branchId, versionId: route.get("version"), hideWhenEmpty: true,
    });
  }
  if (autoOpenExport && !sync) {
    MingdingEdition.openExportModal(dossier, request);
  }
}

function bindMastheadHeight() {
  const masthead = document.querySelector?.(".masthead");
  if (!masthead) return;
  const sync = () => {
    const height = Math.ceil(masthead.getBoundingClientRect().height || masthead.offsetHeight || 74);
    document.documentElement.style.setProperty("--studio-masthead-height", `${height}px`);
    document.documentElement.style.setProperty("--measured-header", `${height}px`);
  };
  sync();
  if (typeof ResizeObserver === "function") {
    new ResizeObserver(sync).observe(masthead);
  }
  window.addEventListener("resize", sync, { passive: true });
}

function bindBackToTop() {
  const button = document.querySelector?.("[data-back-to-top]");
  if (!button) return;
  let boundHost = null;
  const activeHost = () => {
    const sheetHost = window.CodexSheet?.isOpen?.() ? window.CodexSheet.getScrollHost?.() : null;
    if (sheetHost && sheetHost.isConnected) return sheetHost;
    const focusHost = window.CodexFocusFrame?.isActive?.() ? window.CodexFocusFrame.getScrollHost?.() : null;
    if (focusHost && focusHost.isConnected) return focusHost;
    return null;
  };
  const syncParent = host => {
    const targetParent = host?.closest?.("dialog[open]") || document.body;
    if (targetParent && button.parentElement !== targetParent) {
      targetParent.append(button);
    }
  };
  const update = () => {
    const host = activeHost();
    if (host !== boundHost) {
      boundHost?.removeEventListener("scroll", update);
      boundHost = host;
      boundHost?.addEventListener("scroll", update, { passive: true });
    }
    syncParent(host);
    const offset = host ? host.scrollTop : window.scrollY;
    const visible = offset > 320;
    button.dataset.visible = String(visible);
    button.tabIndex = visible ? 0 : -1;
    button.setAttribute("aria-hidden", String(!visible));
  };
  window.addEventListener("scroll", update, { passive: true });
  document.addEventListener("scroll", ev => {
    if (ev.target?.matches?.("[data-codex-scroll-host]")) update();
  }, { passive: true, capture: true });
  if (typeof MutationObserver === "function") {
    new MutationObserver(() => update()).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["open"] });
  }
  button.addEventListener("click", () => {
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const host = activeHost();
    if (host) host.scrollTo({ top: 0, behavior: reduced ? "instant" : "smooth" });
    else window.scrollTo({ top: 0, behavior: reduced ? "instant" : "smooth" });
  });
  update();
}

const _studioExt = (() => {
  const host = typeof window !== "undefined" ? window : globalThis;
  const existing = host.StudioExtensions || {};
  const views = existing._views instanceof Map ? existing._views : new Map();
  const afterRender = Array.isArray(existing._afterRender) ? existing._afterRender : [];
  const api = {
    _views: views,
    _afterRender: afterRender,
    registerView(name, mountFn) {
      if (typeof name === "string" && name && typeof mountFn === "function") views.set(name, mountFn);
    },
    onAfterRender(fn) {
      if (typeof fn === "function") afterRender.push(fn);
    },
    getContext() {
      return { main, request, route, view, dossierId, branchId, esc, query, cabinetIcon };
    },
  };
  host.StudioExtensions = api;
  return api;
})();

async function runStudioHooks() {
  const ctx = _studioExt.getContext();
  for (const hook of _studioExt._afterRender) {
    try { await hook(ctx); } catch (error) { console.error("[StudioExtensions]", error); }
  }
}

(async () => {
  try {
    for (const place of document.querySelectorAll("[data-studio-icon]")) {
      place.innerHTML = cabinetIcon(place.dataset.studioIcon, 17);
    }
    // 历史构筑展板深链无缝收口至角色页「战斗构筑」标签，零死链兼容
    if (view === "build" && route.has("sourceRef")) {
      history.replaceState(null, "", "/?" + query({
        sourceRef: route.get("sourceRef"),
        tab: "combat",
        panelFrom: route.get("panelFrom") || "entry",
      }));
      route = new URLSearchParams(location.search);
      view = "manuscript";
    } else if (view === "build" && dossierId) {
      history.replaceState(null, "", "/?" + query({
        dossier: dossierId,
        branch: branchId !== "main" ? branchId : null,
        tab: "combat",
      }));
      route = new URLSearchParams(location.search);
      view = "manuscript";
    }
    bindWorkshopToolsMenu();
    highlightStudioNavigation();
    bindMastheadHeight();
    bindMobileNavDrawer();
    bindStudioGuide();
    bindDynamicSelects();
    bindBackToTop();
    // 统一拦截宽小窗内点击存档楼层原文链接（如 primary_chat:line:640），走 CodexSheet.push() 无缝栈内打开与回退
    document.addEventListener("click", ev => {
      if (ev.defaultPrevented || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
      const anchor = ev.target?.closest?.("a[href]");
      if (!anchor || !window.CodexSheet?.isOpen?.()) return;
      const rawHref = anchor.getAttribute("href") || "";
      if (!rawHref.includes("primary_chat:line:")) return;
      try {
        const parsed = new URL(anchor.href, location.origin);
        const ref = parsed.searchParams.get("sourceRef") || "";
        if (/^primary_chat:line:\d+$/i.test(ref)) {
          ev.preventDefault();
          openRawSourceInSheet(ref, { push: true, title: anchor.textContent?.trim() || formatRawSourceTitle(ref) });
        }
      } catch { /* ignore invalid href */ }
    });
    await ensureStudioSession();

    // 历史 section= 深链兜底映射（如 /?section=compare / reports / drawer）
    const sectionAlias = route.get("section");
    if (!requestedView && sectionAlias) {
      if (sectionAlias === "compare") {
        view = "build";
      } else if (sectionAlias === "reports" || sectionAlias === "report") {
        view = "report";
      } else if (sectionAlias === "drawer") {
        view = "lineage";
      }
    }

    const isFocus = Boolean(globalThis.CodexFocusFrame?.isFocusMode?.(route));
    const extMount = _studioExt._views.get(view);
    let refresh, scopes;
    const isLegacyBuildSheet = view === "build" && route.has("sheet");
    const isBuildCompare = view === "build" && !isLegacyBuildSheet;
    if (!extMount && !isBuildCompare) {
      if (view === "home") {
        refresh = async () => {
          if (window.CodexSheet?.isOpen?.()) return false;
          if (window.CodexHome?.mount) {
            await window.CodexHome.mount(main, {
              request,
              esc,
              cabinetIcon,
              openCharacterInSheet: (target, opts) => openCharacterInSheet(target, { baseUrl: "/", ...(opts || {}) }),
              navigate: url => location.assign(url),
            });
            return true;
          }
          return false;
        };
        scopes = ["dossiers", "protagonists", "expansions", "preferences"];
      } else if (isLegacyBuildSheet || view === "report") {
        refresh = renderShowcase;
        scopes = isLegacyBuildSheet ? ["dossiers","showcase","condensed","preferences"] : ["showcase"];
      } else if (view === "events") {
        refresh = renderEventShowcase; scopes = ["dossiers","reading","preferences"];
      } else if (view === "preferences") {
        refresh = mountPreferences; scopes = ["preferences","dossiers","protagonists","expansions"];
      } else if (!["tactics","rehearsal","protagonist","era-legacy"].includes(view)) {
        if (route.has("sourceRef")) { refresh = renderCatalog; scopes = ["dossiers","reading","condensed"]; }
        else if (dossierId) { refresh = renderCatalog; scopes = ["dossiers","preferences","condensed","reading"]; }
        else if (view !== "merge") { refresh = renderCatalog; scopes = ["dossiers","reading","condensed"]; }
      }
    }
    if (refresh && globalThis.StudioSync) {
      const stop = globalThis.StudioSync.watch({scopes, id:dossierId || undefined,
        trackInputs:view !== "preferences",
        isDirty:() => !!main.querySelector(".preferences-page")?.hasDraft?.() ||
          !!main.querySelector(".rm-compare-form")?.hasDraft?.() ||
          Boolean(globalThis.CodexFocusFrame?.isDirty?.()),
        async onRefresh(sync) {
          if (isFocus && globalThis.CodexFocusFrame?.isActive?.()) {
            const handled = await globalThis.CodexFocusFrame.refreshCurrent(sync);
            if (handled === true || handled === false) return handled;
          }
          const result = await refresh(sync);
          if (result === false) return false;
          if (view === "report" || dossierId && !route.has("sourceRef"))
            await runStudioHooks();
        }});
      if (isFocus) activeFocusSyncStop = stop;
      await stop.ready;
    }

    // 状态三：左聊右看编辑聚焦镜 (?mode=focus)
    if (isFocus && (
      dossierId
      || route.has("sourceRef")
      || (view === "events" && (route.has("event") || route.has("sourceRef")))
      || (view === "report" && (route.has("sheet") || route.has("report")))
      || (view === "protagonist" && (route.has("protagonist") || route.has("save") || route.has("tavernSave")))
      || (view === "expansions" && (route.has("draft") || route.has("packId") || route.has("expansion")))
    )) {
      if (view === "expansions" && window.ExpansionSheet?.mountExpansionInFocusFrame) {
        const draftId = route.get("draft") || route.get("expansion") || "";
        const packId = route.get("packId") || "";
        await window.ExpansionSheet.mountExpansionInFocusFrame({
          kind: draftId ? "draft" : "installed",
          id: draftId,
          packId,
          tab: route.get("tab") || "entries",
          uid: route.get("uid") || "",
        }, { request, esc, query, host: main });
      } else if (view === "protagonist" && window.MingdingProtagonist?.mountProtagonistInFocusFrame) {
        await window.MingdingProtagonist.mountProtagonistInFocusFrame({
          protagonistId: route.get("protagonist") || "",
          saveId: route.get("save") || route.get("tavernSave") || "",
          tab: route.get("tab") || "",
        }, { request, esc, query });
      } else if (view === "report") {
        await openBattleReportInSheet({
          kind: route.has("sheet") ? "sheet" : "dossier",
          id: route.get("sheet") || dossierId || "",
          branchId,
          reportId: route.get("report") || route.get("battle") || "",
        }, { round: Number(route.get("round")) || 1, focusMode: true });
      } else if (view === "events" && (route.has("event") || route.has("sourceRef"))) {
        const evRef = route.get("event") || route.get("sourceRef") || "";
        const evItem = evRef.startsWith("dos_")
          ? { kind: "dossier", id: evRef, branchId }
          : { kind: "tavern", id: evRef, sourceRef: evRef };
        mountEventInFocusFrame(evItem);
      } else {
        await mountCharacterInFocusFrame({
          dossierId: dossierId || "",
          branchId,
          sourceRef: route.get("sourceRef") || "",
          tab: route.get("tab") || "",
          saveId: route.get("saveId") || "",
          panelFrom: route.get("panelFrom") || "",
          saveRef: route.get("saveRef") || "",
          swipe: route.get("swipe") || "",
        });
      }
    } else if (view === "home") {
      StudioPage.title("命定织谱");
      if (window.CodexHome?.mount) {
        await window.CodexHome.mount(main, {
          request,
          esc,
          cabinetIcon,
          openCharacterInSheet: (target, opts) => openCharacterInSheet(target, { baseUrl: "/", ...(opts || {}) }),
          navigate: url => location.assign(url),
        });
      } else {
        await renderCatalog();
      }
    } else if (view === "era-legacy") {
      // 历史深链 /?view=era-legacy 100% 兼容：平滑落焦至「主控档案」第 3 子签「后世编年」
      const eraRoute = new URLSearchParams(route.toString());
      eraRoute.set("view", "protagonist");
      eraRoute.set("section", "era-legacy");
      highlightStudioNavigation("protagonist");
      await MingdingProtagonist.mount(main, { request, route: eraRoute, esc, query, initialSection: "era-legacy" });
    } else if (view === "lineage" && extMount) {
      StudioPage.title("灵感抽屉");
      main.innerHTML = archiveHeading("drawer") + '<section data-lineage-content></section>';
      await extMount(main.querySelector("[data-lineage-content]"), _studioExt.getContext());
    }
    else if (extMount) await extMount(main, _studioExt.getContext());
    else if (view === "protagonist" || route.has("protagonist") || route.has("tavernSave")) await MingdingProtagonist.mount(main, { request, route, esc, query });
    else if (isBuildCompare && window.MingdingBuildCompare) await window.MingdingBuildCompare.mount(main, { request, route, esc, query, cabinetIcon, archiveHeading });
    else if (isLegacyBuildSheet || view === "report") await renderShowcase();
    else if (view === "tactics") await MingdingTactics.mount(main, {
      request, route, renderPortrait: cabinetPortrait, bindPortraits: bindCabinetPortraits,
    });
    else if (view === "events") await window.EventShowcase.renderDirectory(main, {
      onOpenEvent: (item, opts) => openEventInSheet(item, opts),
    });
    else if (view === "rehearsal") await MingdingRehearsal.render(main, route);
    else if (view === "preferences") await mountPreferences();
    else if (route.has("sourceRef")) {
      if (globalThis.CodexSheet) {
        await renderCatalog();
        await openCharacterInSheet({
          sourceRef: route.get("sourceRef"),
          tab: route.get("tab") || (route.get("sourceMode") === "raw" ? "raw" : "persona"),
          panelFrom: route.get("panelFrom") || "",
          saveId: route.get("saveId") || "",
          saveRef: route.get("saveRef") || "",
          swipe: route.get("swipe") || "",
        }, { baseUrl: "/?view=characters" });
      } else {
        await renderSource();
      }
    }
    else if (dossierId) {
      if (globalThis.CodexSheet) {
        await renderCatalog();
        const targetTab = route.get("tab") || (view === "combat" || view === "raw" || view === "evolution" ? view : "persona");
        await openCharacterInSheet({
          dossierId,
          branchId,
          tab: targetTab,
          versionId: route.get("version") || "",
          saveId: route.get("saveId") || "",
        }, { baseUrl: "/?view=characters" });
        if (route.has("battle") || requestedView === "battles") {
          await openBattleReportInSheet({
            kind: "dossier",
            id: dossierId,
            branchId,
            reportId: route.get("battle") || "",
          }, { round: Number(route.get("round")) || 1, push: true });
        }
      } else {
        await renderDossier();
      }
    }
    else if (view === "merge") await renderWorkshopUpdates();
    else await renderCatalog();
    if (typeof StudioControls !== "undefined") StudioControls.enhanceSelects(main);
    mountRemoteReadonlyBar(main, view);
    const ctx = _studioExt.getContext();
    await runStudioHooks();
    const host = typeof window !== "undefined" ? window : globalThis;
    if (typeof host.dispatchEvent === "function" && typeof CustomEvent === "function") {
      host.dispatchEvent(new CustomEvent("studio:view-rendered", { detail: ctx }));
    }
  } catch (error) {
    showError(error);
  } finally {
    main.removeAttribute("aria-busy");
  }
})();
