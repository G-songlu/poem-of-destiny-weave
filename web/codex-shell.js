/* =====================================================================
   WO-64 · 全站双壳三态引擎 + 唯一路由器 (web/codex-shell.js)
   暴露全局接口：
   - window.StudioRouter
   - window.CodexSheet
   - window.CodexFocusFrame
   ===================================================================== */
(() => {
  "use strict";

  if (typeof window === "undefined" || typeof document === "undefined") return;

  /* -------------------------------------------------------------------
     公共基础工具（复用 StudioIcons / StudioControls，降级自洽）
     ------------------------------------------------------------------- */
  const esc = value => String(value ?? "").replace(/[&<>"']/g, ch => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
  ));
  const cssEscape = value => (
    typeof CSS !== "undefined" && typeof CSS.escape === "function"
      ? CSS.escape(String(value))
      : String(value ?? "").replace(/["\\]/g, "\\$&")
  );
  const nextFrame = cb => (
    typeof window.requestAnimationFrame === "function"
      ? window.requestAnimationFrame(cb)
      : window.setTimeout(cb, 0)
  );

  const SHELL_ICONS = Object.freeze({
    back: '<path d="M19 12H5m6-7-7 7 7 7"/>',
    share: '<path d="M20 11.5a7.5 7.5 0 0 1-11.2 6.5L4 19.5l1.5-4.3A7.5 7.5 0 1 1 20 11.5Z"/><path d="M9 11.5h.01M12 11.5h.01M15 11.5h.01"/>',
    chat: '<path d="M20 11.2a7.6 7.6 0 0 1-11.4 6.6L4 19.4l1.6-4.4A7.6 7.6 0 1 1 20 11.2Z"/><path d="M8.5 10h7M8.5 13.2h4.5"/>',
    maximize: '<path d="M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7"/>',
    restore: '<path d="M4 14h6v6M10 14l-7 7M20 10h-6V4M14 10l7-7"/>',
    more: '<circle cx="5" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="19" cy="12" r="1.6" fill="currentColor" stroke="none"/>',
    close: '<path d="m6 6 12 12M18 6 6 18"/>',
    external: '<path d="M14 4h6v6m0-6-9 9m7 0v6a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h6"/>',
    check: '<path d="m4.5 12.5 4.8 4.8L20 6.7"/>',
    day: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.93 4.93l1.42 1.42m11.3 11.3 1.42 1.42m0-14.14-1.42 1.42M6.35 17.65l-1.42 1.42"/>',
    night: '<path d="M20.9 13.35A9 9 0 0 1 10.65 3.1 9 9 0 1 0 20.9 13.35Z"/>',
    font: '<path d="M4 7V5h16v2M12 5v14M9 19h6"/>',
    sparkle: '<path d="M12 3c.8 4.4 2.8 6.8 7.5 9-4.7 2.2-6.7 4.6-7.5 9-.8-4.4-2.8-6.8-7.5-9 4.7-2.2 6.7-4.6 7.5-9Z"/>',
    diff: '<path d="M12 4v16M5 9h5M7.5 6.5v5M14 15h5"/>',
    adopt: '<path d="M5 4h11a2 2 0 0 1 2 2v13a1 1 0 0 1-1 1H6.5A2.5 2.5 0 0 1 4 17.5V5a1 1 0 0 1 1-1Z"/><path d="M4 17.5A1.5 1.5 0 0 1 5.5 16H18"/><path d="M11 7.5v5M8.5 10h5"/>',
    quill: '<path d="M20.2 3.8c-3.9.4-7.8 2.5-10.7 5.5L5.4 13.4l5.2 5.2 4.1-4.1c3-2.9 5.1-6.8 5.5-10.7Z"/><path d="M5.4 13.4 3.5 20.5l7.1-1.9M10.5 11.5l2 2"/>',
    castle: '<path d="M4 20V9h3V5h2v2h2V5h2v2h2V5h2v4h3v11H4Z"/><path d="M10 20v-5a2 2 0 0 1 4 0v5"/>',
    compass: '<circle cx="12" cy="12" r="9"/><path d="m16.2 7.8-2.6 6.4-5.8 2 2.6-6.4 5.8-2Z"/>',
    dossier: '<path d="M4 4h13v15H5a2 2 0 0 1 0-4h12M5 15V4m3 4h6m-6 3h4"/>',
    branch: '<circle cx="6" cy="5" r="2"/><circle cx="18" cy="6" r="2"/><circle cx="6" cy="19" r="2"/><path d="M6 7v10m12-9c0 5-12 2-12 8"/>',
    download: '<path d="M12 3v11m-4-4 4 4 4-4M3.5 15v5h17v-5"/>',
    feather: '<path d="M3 21 15 9m-9 9 1-7 8-8c5-2 8 1 6 6l-8 8-7 1Zm6-6h5"/>',
    rehearsal: '<path d="m3 5 11-2 1 7c.3 3-1.6 5.9-4.5 7-3.5-.6-5.5-2.8-6-6zm2.5 3 2-.4m2.3-.4 2-.4m-5 4.9q2.4 1.6 4.4-.8M15 7l6 2-2 7q-1 4.4-5.2 5-2.3-1-3.4-3m4-.7q1.3-1.6 3-.6"/>',
    trash: '<path d="M4 7h16"/><path d="M9.5 7V4.8c0-.4.4-.8.8-.8h3.4c.4 0 .8.4.8.8V7"/><path d="M6.5 7l.9 12.2c.1.7.7 1.3 1.4 1.3h6.4c.7 0 1.3-.6 1.4-1.3L17.5 7"/><path d="M10 11.2v5.5M14 11.2v5.5"/>',
    plus: '<path d="M12 4v16M4 12h16"/>',
    copy: '<path d="M8 6V3.5h8L20 7v9h-3"/><path d="M4 7h9l3 3v10.5H4zM12 7v4h4"/>',
    edit: '<path d="M12 4H5a1.5 1.5 0 0 0-1.5 1.5v13A1.5 1.5 0 0 0 5 20h13a1.5 1.5 0 0 0 1.5-1.5v-7"/><path d="M18.4 3.6a1.9 1.9 0 0 1 2.7 2.7L12.6 14.8l-3.6.9.9-3.6 8.5-8.5Z"/>',
    history: '<path d="M5 4h14M5 20h14M7 4v4l5 4 5-4V4M7 20v-4l5-4 5 4v4"/>',
    shield: '<path d="M12 3 5 6v5.5c0 4.6 3 8.1 7 9.5 4-1.4 7-4.9 7-9.5V6l-7-3Z"/>',
    eye: '<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
    book: '<path d="M12 6C9 4 6 4 3 5v14c3-1 6-1 9 1 3-2 6-2 9-1V5c-3-1-6-1-9 1zm0 0v14"/>',
    scroll: '<path d="M8 4h10a2 2 0 0 1 2 2v10a4 4 0 0 1-4 4H6a2 2 0 0 1-2-2v-1h10"/><path d="M8 4a2 2 0 0 0-2 2v11"/><path d="M10 9h6M10 13h4"/>',
    panel: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16m3-11h6m-6 5h4"/>',
    crest: '<circle cx="12" cy="12" r="9"/><path d="m12 1 2 8 9 3-9 3-2 8-2-8-9-3 9-3zM12 9v6m-3-3h6"/>',
    battle: '<path d="m4 3 3 1 12 13-2 2L4 6zm16 0-3 1-4 5m-3 4-5 5m-2-2 5 5m8-1 4-4"/>',
    refresh: '<path d="M20 9a8 8 0 0 0-14-4L3.5 8M4 15a8 8 0 0 0 14 4l2.5-3M3.5 3v5H9m11.5 13v-5H15"/>',
    reset: '<path d="M5.5 9.5A7 7 0 1 1 5 15M4.5 5v4.5H9"/>',
    compare: '<path d="M4 7h15m-4-4 4 4-4 4m5 6H5m4-4-4 4 4 4"/>',
    radar: '<circle cx="11" cy="11" r="8.2"/><circle cx="11" cy="11" r="4.8" stroke-dasharray="18 12"/><path d="m11 11 6-6m.3 12.3 4 4"/><circle cx="9" cy="8.5" r=".7"/>',
    package: '<path d="m3.5 7 8.5-4 8.5 4v11L12 22l-8.5-4zM3.5 7l8.5 4 8.5-4M12 11v4m-4-10 8.5 4"/><circle cx="12" cy="17" r="2"/>',
    save: '<path d="M5 3h13v18l-6.5-4L5 21z"/><circle cx="12" cy="9" r="3"/><path d="m10.5 11.5-.6 2.9 2.1-1 2.1 1-.6-2.9"/>',
    users: '<circle cx="9" cy="8.5" r="3"/><path d="M3.5 19c.6-3.2 2.8-4.8 5.5-4.8s4.9 1.6 5.5 4.8"/><circle cx="16.8" cy="9.5" r="2.3"/><path d="M16.5 14.6c2 .3 3.5 1.6 4 4.4"/>',
    image: '<rect x="3" y="4" width="18" height="16" rx="2.5"/><circle cx="9" cy="10" r="1.8"/><path d="m21 16-5.2-5.2a1.2 1.2 0 0 0-1.7 0L7 18"/>',
    upload: '<path d="M12 16V5m0 0-4 4m4-4 4 4"/><path d="M4 17v2a1.5 1.5 0 0 0 1.5 1.5h13A1.5 1.5 0 0 0 20 19v-2"/>',
    crown: '<path d="m2.5 8 5 3L12 4l4.5 7 5-3-2.5 10H5zM6 21h12"/><path d="m12 9 .8 2.3 2.2.7-2.2.8L12 15l-.8-2.2L9 12l2.2-.7z"/>',
    pencil: '<path d="m4 15-1 6 6-1L21 8l-5-5L4 15Zm9-9 5 5"/>',
  });

  function renderIcon(name, size = 15) {
    if (!name) return "";
    const key = String(name).trim();
    if (!key) return "";
    if (Object.hasOwn(SHELL_ICONS, key)) {
      const w = Number.isFinite(Number(size)) ? Number(size) : 15;
      return `<svg class="studio-icon" width="${w}" height="${w}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" focusable="false" aria-hidden="true">${SHELL_ICONS[key]}</svg>`;
    }
    if (window.StudioIcons?.body?.(key)) {
      return window.StudioIcons.icon(key, size);
    }
    return "";
  }

  async function copyPlainText(text) {
    if (typeof window.StudioControls?.copyText === "function") {
      return window.StudioControls.copyText(text);
    }
    const value = String(text ?? "");
    if (navigator?.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(value);
        return true;
      } catch { /* fallback below */ }
    }
    const ta = document.createElement("textarea");
    ta.value = value;
    ta.readOnly = true;
    ta.style.cssText = "position:fixed;top:-9999px;left:-9999px;opacity:0;";
    document.body.append(ta);
    try {
      ta.select();
      if (!document.execCommand?.("copy")) throw new Error("copy failed");
      return true;
    } finally {
      ta.remove();
    }
  }

  function toAbsoluteUrl(rawUrl) {
    if (!rawUrl) return window.location.href;
    try {
      return new URL(String(rawUrl), window.location.origin).href;
    } catch {
      return window.location.href;
    }
  }

  function stripFocusParam(rawUrl) {
    try {
      const u = new URL(String(rawUrl || window.location.href), window.location.origin);
      u.searchParams.delete("mode");
      return u.href;
    } catch {
      return window.location.href;
    }
  }

  const KIND_LABELS = Object.freeze({
    character: "角色",
    dossier: "角色",
    source: "条目",
    event: "事件",
    report: "战报",
    battle: "战报",
    build: "构筑",
    protagonist: "主控",
    expansion: "扩展",
    chronicle: "编年",
  });

  // 全站宽小窗与聚焦镜左上角品类固定图标（兜底映射：角色=dossier、主控=compass、事件=branch、扩展=castle）
  const KIND_DEFAULT_ICONS = Object.freeze({
    character: "dossier",
    dossier: "dossier",
    source: "dossier",
    protagonist: "compass",
    event: "branch",
    expansion: "castle",
    report: "battle",
    battle: "battle",
    build: "crest",
    chronicle: "scroll",
  });

  function resolveKindLabel(spec = {}) {
    if (typeof spec.kindLabel === "string" && spec.kindLabel.trim()) return spec.kindLabel.trim();
    const k = String(spec.kind || "").trim().toLowerCase();
    return KIND_LABELS[k] || "档案";
  }

  function resolveKindIcon(spec = {}) {
    const explicit = typeof spec.icon === "string" ? spec.icon.trim() : "";
    if (explicit && renderIcon(explicit, 16)) return explicit;
    const k = String(spec.kind || "").trim().toLowerCase();
    if (Object.hasOwn(KIND_DEFAULT_ICONS, k)) return KIND_DEFAULT_ICONS[k];
    return explicit || "";
  }

  function buildShareAnchor({ kind = "", kindLabel = "", title = "", url = "" } = {}) {
    const label = resolveKindLabel({ kind, kindLabel });
    const name = String(title || "未命名条目").trim() || "未命名条目";
    const absUrl = stripFocusParam(toAbsoluteUrl(url || window.location.href));
    // 末尾精确保留 1 个空格，方便玩家直接粘贴到聊天框接着打指令。
    return `[命定织谱·${label}] ${name} (${absUrl}) `;
  }

  function isElementDirty(container) {
    if (!container) return false;
    if (container.querySelector(".sheet-edit, [data-codex-dirty='true']")) return true;
    for (const el of container.querySelectorAll("textarea:not([readonly]), input:not([readonly]):not([type='hidden']):not([type='search'])")) {
      if (el.dataset?.codexIgnoreDirty === "true") continue;
      if (el.type === "checkbox" || el.type === "radio") {
        if (el.checked !== el.defaultChecked) return true;
      } else if (typeof el.defaultValue === "string" && el.value !== el.defaultValue) {
        return true;
      }
    }
    return false;
  }

  function hasAnyOpenDialog(exclude = null) {
    for (const dlg of document.querySelectorAll("dialog[open]")) {
      if (dlg !== exclude) return true;
    }
    return false;
  }

  function hasHigherOpenDialog(sheetDialog) {
    if (!sheetDialog) return false;
    const opened = [...document.querySelectorAll("dialog[open]")];
    if (opened.length <= 1) return false;
    // 若存在任何不是当前宽小窗的打开 <dialog>，均视为更上层子弹窗（灯箱/对比/导出/删除确认等）。
    return opened.some(dlg => dlg !== sheetDialog);
  }

  /* ===================================================================
     1. 全站唯一路由器 StudioRouter
     =================================================================== */
  const routerPopListeners = [];
  const routerGuards = new Set();
  let routerMainRouteHandler = null;
  let routerInitialized = false;
  let routerPopBound = false;

  function getSearchParams(input) {
    if (input instanceof URLSearchParams) return new URLSearchParams(input);
    if (input instanceof URL) return new URLSearchParams(input.search);
    if (typeof input === "string") {
      try {
        if (input.startsWith("?")) return new URLSearchParams(input);
        const u = new URL(input, window.location.origin);
        return new URLSearchParams(u.search);
      } catch {
        return new URLSearchParams(input);
      }
    }
    return new URLSearchParams(window.location.search);
  }

  function buildUrl(target, options = {}) {
    const pathname = options.pathname || window.location.pathname || "/";
    let url;
    if (target instanceof URL) {
      url = new URL(target.href);
    } else if (typeof target === "string") {
      url = new URL(target, window.location.origin);
    } else {
      url = new URL(pathname, window.location.origin);
      const base = options.merge ? getSearchParams() : new URLSearchParams();
      const entries = target instanceof URLSearchParams || target instanceof Map
        ? [...target.entries()]
        : (target && typeof target === "object" ? Object.entries(target) : []);
      for (const [key, val] of entries) {
        if (val === undefined || val === null || val === "") base.delete(key);
        else base.set(key, String(val));
      }
      const qs = base.toString();
      url.search = qs ? `?${qs}` : "";
    }
    if (options.hash !== undefined) {
      url.hash = options.hash ? (String(options.hash).startsWith("#") ? String(options.hash) : `#${options.hash}`) : "";
    }
    if (options.absolute) return url.href;
    return `${url.pathname}${url.search}${url.hash}`;
  }

  function syncUrl(target, options = {}) {
    const nextHref = buildUrl(target, { ...options, absolute: true });
    const nextRel = buildUrl(target, { ...options, absolute: false });
    const currentHref = window.location.href;
    const state = {
      ...(options.state && typeof options.state === "object" ? options.state : {}),
      __codexRouter: true,
    };
    const useReplace = Boolean(options.replace || nextHref === currentHref);
    try {
      if (useReplace) window.history.replaceState(state, "", nextRel);
      else window.history.pushState(state, "", nextRel);
    } catch {
      /* 沙箱或受限 history 环境静默降级 */
    }
    return nextHref;
  }

  function registerGuard(fnOrConfig) {
    if (typeof fnOrConfig === "function") {
      routerGuards.add(fnOrConfig);
      return () => routerGuards.delete(fnOrConfig);
    }
    if (fnOrConfig && typeof fnOrConfig === "object") {
      const cleanups = [];
      if (typeof fnOrConfig.guard === "function") {
        routerGuards.add(fnOrConfig.guard);
        cleanups.push(() => routerGuards.delete(fnOrConfig.guard));
      }
      if (typeof fnOrConfig.onRouteChange === "function") {
        cleanups.push(onPopState(ctx => {
          fnOrConfig.onRouteChange(ctx);
          return false;
        }, { priority: fnOrConfig.priority || 0, signal: fnOrConfig.signal }));
      }
      if (fnOrConfig.signal && typeof fnOrConfig.signal.addEventListener === "function") {
        fnOrConfig.signal.addEventListener("abort", () => {
          for (const fn of cleanups) fn();
        }, { once: true });
      }
      return () => {
        for (const fn of cleanups) fn();
      };
    }
    return () => {};
  }

  function onPopState(handler, options = {}) {
    if (typeof handler !== "function") return () => {};
    const entry = {
      handler,
      priority: Number.isFinite(Number(options.priority)) ? Number(options.priority) : 0,
    };
    routerPopListeners.push(entry);
    routerPopListeners.sort((a, b) => b.priority - a.priority);
    const remove = () => {
      const idx = routerPopListeners.indexOf(entry);
      if (idx >= 0) routerPopListeners.splice(idx, 1);
    };
    if (options.signal) {
      if (options.signal.aborted) {
        remove();
        return () => {};
      }
      options.signal.addEventListener("abort", remove, { once: true });
    }
    return remove;
  }

  function handleWindowPopState(event) {
    const context = {
      event,
      href: window.location.href,
      params: getSearchParams(),
      state: event?.state || null,
    };
    for (const entry of [...routerPopListeners]) {
      try {
        const consumed = entry.handler(context);
        if (consumed === true) return;
      } catch (err) {
        console.error("[StudioRouter] popstate listener failed:", err);
      }
    }
    if (typeof routerMainRouteHandler === "function") {
      try {
        routerMainRouteHandler(context);
      } catch (err) {
        console.error("[StudioRouter] route handler failed:", err);
      }
    }
  }

  function ensureRouterBound() {
    if (routerPopBound) return;
    routerPopBound = true;
    window.addEventListener("popstate", handleWindowPopState);
  }

  function navigate(target, options = {}) {
    const nextHref = buildUrl(target, { ...options, absolute: true });
    if (!options.force) {
      for (const guard of [...routerGuards]) {
        try {
          if (guard({ from: window.location.href, to: nextHref, options }) === false) {
            return false;
          }
        } catch (err) {
          console.error("[StudioRouter] guard failed:", err);
        }
      }
    }
    syncUrl(nextHref, { replace: options.replace, state: options.state });
    if (!options.silent && typeof routerMainRouteHandler === "function") {
      routerMainRouteHandler({
        event: null,
        href: nextHref,
        params: getSearchParams(nextHref),
        state: options.state || null,
      });
    }
    return true;
  }

  function init(options = {}) {
    ensureRouterBound();
    if (typeof options.onRoute === "function") {
      routerMainRouteHandler = options.onRoute;
    }
    if (typeof options.onPopState === "function") {
      onPopState(options.onPopState, { priority: options.priority || 0, signal: options.signal });
    }
    routerInitialized = true;
    return StudioRouter;
  }

  const StudioRouter = Object.freeze({
    init,
    navigate,
    syncUrl,
    onPopState,
    onRouteChange: onPopState,
    registerGuard,
    getSearchParams,
    buildUrl,
  });

  ensureRouterBound();

  /* ===================================================================
     2. 统一 ··· 收纳下拉菜单（四边视口自适应防裁切，全站复用）
     =================================================================== */
  let activeOverflow = null;

  function closeActiveOverflow() {
    if (!activeOverflow) return;
    const current = activeOverflow;
    activeOverflow = null;
    current.close();
  }

  function isCodexShareOverflowItem(item) {
    if (!item || typeof item !== "object" || item.separator) return false;
    const id = String(item.id || "").trim().toLowerCase();
    if (id === "codex-share" || id === "share") return true;
    const cls = String(item.className || "").toLowerCase();
    if (cls.includes("codex-share")) return true;
    if (item.attrs && (item.attrs["data-codex-share"] === "true" || item.attrs["data-sheet-share"] === "true")) {
      return true;
    }
    const label = String(item.label || "").trim();
    if (label.includes("带去聊天")) return true;
    return false;
  }

  // 统一重排 ··· 菜单：清理首尾/连续分割线，并将「带去聊天 (codex-share)」强制收口在最底部分割线下方
  function normalizeOverflowItems(rawList) {
    if (!Array.isArray(rawList)) return [];
    const visible = rawList.filter(item => item && !item.hidden);
    if (!visible.length) return [];

    const regular = [];
    const shareItems = [];
    for (const item of visible) {
      if (isCodexShareOverflowItem(item)) {
        shareItems.push(item);
      } else {
        regular.push(item);
      }
    }

    const cleanedRegular = [];
    for (const item of regular) {
      if (item.separator) {
        if (!cleanedRegular.length || cleanedRegular[cleanedRegular.length - 1].separator) continue;
        cleanedRegular.push(item);
      } else {
        cleanedRegular.push(item);
      }
    }
    while (cleanedRegular.length && cleanedRegular[cleanedRegular.length - 1].separator) {
      cleanedRegular.pop();
    }

    if (!shareItems.length) return cleanedRegular;
    if (!cleanedRegular.length) return shareItems;
    return [...cleanedRegular, { separator: true }, ...shareItems];
  }

  function mountOverflowMenu(triggerBtn, itemsSource, options = {}) {
    if (!triggerBtn) {
      return { open() {}, close() {}, toggle() {}, setItems() {}, destroy() {}, isOpen: () => false };
    }
    let currentItemsSource = itemsSource;
    let menuEl = null;
    let openLife = null;
    let destroyed = false;
    const mountLife = new AbortController();

    if (options.signal) {
      if (options.signal.aborted) {
        destroyed = true;
        return { open() {}, close() {}, toggle() {}, setItems() {}, destroy() {}, isOpen: () => false };
      }
      options.signal.addEventListener("abort", () => destroy(), { once: true });
    }

    function resolveItems() {
      const raw = typeof currentItemsSource === "function" ? currentItemsSource() : currentItemsSource;
      return normalizeOverflowItems(raw);
    }

    function syncTriggerVisibility() {
      if (options.autoHide === false) return;
      const list = resolveItems().filter(item => !item.separator);
      triggerBtn.hidden = list.length === 0;
    }

    function positionMenu() {
      if (!menuEl || !triggerBtn.isConnected) return;
      const rect = triggerBtn.getBoundingClientRect();
      const vw = window.innerWidth || document.documentElement.clientWidth || 1280;
      const vh = window.innerHeight || document.documentElement.clientHeight || 800;
      const pad = 8;
      const gap = 6;

      // 先测量自然尺寸
      const menuRect = menuEl.getBoundingClientRect();
      const menuW = Math.min(Math.max(menuRect.width || 210, 196), vw - pad * 2);
      const naturalH = menuEl.scrollHeight || menuRect.height || 220;

      // 水平对齐：默认右对齐触发按钮，不足时向内夹紧防左右裁切
      let left = rect.right - menuW;
      if (left < pad) left = Math.min(rect.left, vw - menuW - pad);
      left = Math.max(pad, Math.min(left, vw - menuW - pad));

      // 垂直对齐：下方空间不足且上方更宽裕时向上翻折，并限制 maxHeight
      const spaceBelow = vh - rect.bottom - pad - gap;
      const spaceAbove = rect.top - pad - gap;
      const openUp = spaceBelow < Math.min(naturalH, 220) && spaceAbove > spaceBelow;
      const maxH = Math.max(96, Math.min(460, openUp ? spaceAbove : spaceBelow));
      menuEl.style.maxHeight = `${Math.floor(maxH)}px`;
      const actualH = Math.min(naturalH, maxH);
      const top = openUp
        ? Math.max(pad, rect.top - actualH - gap)
        : Math.min(vh - actualH - pad, rect.bottom + gap);

      menuEl.style.left = `${Math.round(left)}px`;
      menuEl.style.top = `${Math.round(top)}px`;
    }

    function close() {
      if (!menuEl) return;
      const el = menuEl;
      menuEl = null;
      if (openLife) {
        openLife.abort();
        openLife = null;
      }
      if (activeOverflow?.close === close) activeOverflow = null;
      triggerBtn.setAttribute("aria-expanded", "false");
      try {
        if (el.matches?.(":popover-open")) el.hidePopover?.();
      } catch { /* ignore */ }
      el.remove();
    }

    function open() {
      if (destroyed || triggerBtn.disabled) return;
      const items = resolveItems();
      const actionItems = items.filter(item => !item.separator);
      if (!actionItems.length) return;
      if (activeOverflow && activeOverflow.close !== close) closeActiveOverflow();
      if (menuEl) {
        close();
        return;
      }

      const menu = document.createElement("div");
      menu.className = "codex-overflow-menu";
      menu.setAttribute("role", "menu");
      menu.setAttribute("aria-label", options.ariaLabel || "更多操作");
      if (typeof menu.showPopover === "function") {
        menu.setAttribute("popover", "manual");
      }

      let lastGroup = "";
      for (const item of items) {
        if (item.separator) {
          const sep = document.createElement("div");
          sep.className = "codex-overflow-sep";
          sep.setAttribute("role", "separator");
          menu.append(sep);
          continue;
        }
        const groupName = String(item.group || "").trim();
        if (groupName && groupName !== lastGroup) {
          const gh = document.createElement("div");
          gh.className = "codex-overflow-group";
          gh.setAttribute("role", "presentation");
          gh.textContent = groupName;
          menu.append(gh);
          lastGroup = groupName;
        }
        const clickHandler = typeof item.onClick === "function"
          ? item.onClick
          : (typeof item.onSelect === "function" ? item.onSelect : null);
        const isLink = Boolean(item.href && !clickHandler);
        const node = document.createElement(isLink ? "a" : "button");
        node.className = item.className
          ? `codex-overflow-item ${String(item.className).trim()}`
          : "codex-overflow-item";
        node.setAttribute("role", "menuitem");
        if (isLink) {
          node.href = item.href;
          if (item.target) node.target = item.target;
          if (item.rel) node.rel = item.rel;
        } else {
          node.type = "button";
          if (item.disabled) node.disabled = true;
        }
        if (item.danger) node.dataset.danger = "true";
        if (item.active) node.dataset.active = "true";
        if (item.id) node.dataset.overflowId = String(item.id);
        if (item.title) node.title = String(item.title);
        if (item.attrs && typeof item.attrs === "object") {
          for (const [k, v] of Object.entries(item.attrs)) {
            if (/^data-[a-z0-9-]+$/i.test(k)) node.setAttribute(k, String(v));
          }
        }

        const iconSvg = item.icon ? renderIcon(item.icon, 15) : "";
        const iconHtml = iconSvg ? `<span class="codex-overflow-item-icon">${iconSvg}</span>` : "";
        const descHtml = item.description ? `<span class="codex-overflow-item-desc">${esc(item.description)}</span>` : "";
        node.innerHTML = `${iconHtml}<span class="codex-overflow-item-copy"><span class="codex-overflow-item-label">${esc(item.label || "")}</span>${descHtml}</span>`;

        node.addEventListener("click", ev => {
          if (item.disabled) {
            ev.preventDefault();
            return;
          }
          if (item.keepOpen !== true) close();
          if (clickHandler) {
            clickHandler(ev, item);
          }
        });
        menu.append(node);
      }

      const host = triggerBtn.closest("dialog[open]") || document.body;
      host.append(menu);
      try {
        menu.showPopover?.();
      } catch { /* fallback fixed positioning */ }

      menuEl = menu;
      activeOverflow = { close, menu, trigger: triggerBtn };
      triggerBtn.setAttribute("aria-expanded", "true");
      positionMenu();

      openLife = new AbortController();
      const sig = { signal: openLife.signal };
      document.addEventListener("pointerdown", ev => {
        if (!menuEl) return;
        if (menuEl.contains(ev.target) || triggerBtn.contains(ev.target)) return;
        close();
      }, { ...sig, capture: true });
      document.addEventListener("keydown", ev => {
        if (ev.key !== "Escape" || !menuEl) return;
        ev.preventDefault();
        ev.stopImmediatePropagation();
        close();
        triggerBtn.focus({ preventScroll: true });
      }, { ...sig, capture: true });
      window.addEventListener("resize", positionMenu, sig);
      document.addEventListener("scroll", ev => {
        if (menuEl && !menuEl.contains(ev.target)) close();
      }, { ...sig, capture: true });
    }

    function toggle() {
      if (menuEl) close();
      else open();
    }

    function setItems(next) {
      currentItemsSource = next;
      syncTriggerVisibility();
      if (menuEl) {
        close();
        open();
      }
    }

    function destroy() {
      if (destroyed) return;
      destroyed = true;
      close();
      mountLife.abort();
    }

    triggerBtn.setAttribute("aria-haspopup", "menu");
    triggerBtn.setAttribute("aria-expanded", "false");
    triggerBtn.addEventListener("click", ev => {
      ev.preventDefault();
      ev.stopPropagation();
      toggle();
    }, { signal: mountLife.signal });
    syncTriggerVisibility();

    return {
      open,
      close,
      toggle,
      setItems,
      destroy,
      isOpen: () => Boolean(menuEl),
    };
  }

  /* ===================================================================
     3. CodexSheet 居中典籍宽小窗引擎
     =================================================================== */
  let sheetDialog = null;
  let sheetParts = null;
  let sheetStack = [];
  let sheetBaseHref = null;
  let sheetBaseScroll = { x: 0, y: 0 };
  let sheetPrevFocus = null;
  let sheetShareTimer = null;
  let sheetToastTimer = null;
  let sheetToastEl = null;
  let sheetOverflowCtrl = null;
  let sheetPointerDownOnBackdrop = false;
  let sheetFrameSeq = 0;

  function clearSheetToast() {
    if (sheetToastTimer) {
      window.clearTimeout(sheetToastTimer);
      sheetToastTimer = null;
    }
    if (sheetToastEl) {
      sheetToastEl.remove();
      sheetToastEl = null;
    }
  }

  function showSheetCopyToast(message) {
    if (!sheetParts?.surface) return;
    clearSheetToast();
    const toast = document.createElement("div");
    toast.className = "codex-sheet-toast";
    toast.setAttribute("role", "status");
    toast.setAttribute("aria-live", "polite");
    toast.innerHTML = `${renderIcon("check", 14)}<span>${esc(message || "已复制锚点，可直接粘贴到聊天")}</span>`;
    sheetParts.surface.append(toast);
    sheetToastEl = toast;
    sheetToastTimer = window.setTimeout(() => {
      clearSheetToast();
    }, 1800);
  }

  function ensureSheetDialog() {
    if (sheetDialog && sheetDialog.isConnected) return sheetDialog;
    const dlg = document.createElement("dialog");
    dlg.className = "codex-sheet-dialog studio-glass-dialog";
    dlg.dataset.codexSheet = "true";
    dlg.setAttribute("aria-modal", "true");
    dlg.innerHTML = `
      <div class="codex-sheet-surface" data-sheet-surface>
        <header class="codex-sheet-header">
          <div class="codex-sheet-header-left">
            <button type="button" class="codex-sheet-back" data-sheet-back hidden aria-label="返回上一张">
              ${renderIcon("back", 14)}<span>返回上一张</span>
            </button>
            <span class="codex-sheet-kind-icon" data-sheet-kind-icon hidden></span>
            <div class="codex-sheet-title-group">
              <h2 class="codex-sheet-title" data-sheet-title></h2>
              <span class="codex-sheet-subtitle" data-sheet-subtitle hidden></span>
            </div>
            <span class="codex-sheet-badge" data-sheet-badge hidden></span>
            <button type="button" class="codex-health-pill" data-sheet-health hidden></button>
          </div>
          <div class="codex-sheet-header-right">
            <span class="codex-sheet-primary-slot" data-sheet-primary-slot></span>
            <button type="button" class="codex-shell-btn codex-shell-btn--icon codex-overflow-btn" data-sheet-overflow title="更多操作" aria-label="更多操作">
              ${renderIcon("more", 16)}
            </button>
            <button type="button" class="codex-shell-btn codex-shell-btn--icon codex-sheet-max-btn" data-sheet-maximize aria-pressed="false" title="铺满视口" aria-label="铺满视口">
              ${renderIcon("maximize", 15)}
            </button>
            <button type="button" class="codex-shell-btn codex-shell-btn--icon codex-sheet-close" data-sheet-close title="关闭" aria-label="关闭">
              ${renderIcon("close", 15)}
            </button>
          </div>
        </header>
        <nav class="codex-sheet-tabs" data-sheet-tabs aria-label="档案分区" hidden>
          <div class="codex-sheet-tabs-list" role="tablist" data-sheet-tabs-list></div>
          <div class="codex-sheet-tabs-extra" data-sheet-tabs-extra hidden></div>
        </nav>
        <div class="codex-sheet-stage no-rail" data-sheet-stage>
          <aside class="codex-sheet-rail" data-sheet-rail hidden></aside>
          <div class="codex-sheet-scroll" data-sheet-scroll data-codex-scroll-host="true">
            <div class="codex-sheet-body" data-sheet-body></div>
          </div>
        </div>
      </div>
    `;
    document.body.append(dlg);

    const parts = {
      surface: dlg.querySelector("[data-sheet-surface]"),
      backBtn: dlg.querySelector("[data-sheet-back]"),
      kindIcon: dlg.querySelector("[data-sheet-kind-icon]"),
      title: dlg.querySelector("[data-sheet-title]"),
      subtitle: dlg.querySelector("[data-sheet-subtitle]"),
      badge: dlg.querySelector("[data-sheet-badge]"),
      healthBtn: dlg.querySelector("[data-sheet-health]"),
      primarySlot: dlg.querySelector("[data-sheet-primary-slot]"),
      overflowBtn: dlg.querySelector("[data-sheet-overflow]"),
      maxBtn: dlg.querySelector("[data-sheet-maximize]"),
      closeBtn: dlg.querySelector("[data-sheet-close]"),
      tabsNav: dlg.querySelector("[data-sheet-tabs]"),
      tabsList: dlg.querySelector("[data-sheet-tabs-list]"),
      tabsExtra: dlg.querySelector("[data-sheet-tabs-extra]"),
      stage: dlg.querySelector("[data-sheet-stage]"),
      rail: dlg.querySelector("[data-sheet-rail]"),
      scroll: dlg.querySelector("[data-sheet-scroll]"),
      body: dlg.querySelector("[data-sheet-body]"),
    };

    parts.backBtn.addEventListener("click", () => CodexSheet.pop());
    parts.closeBtn.addEventListener("click", () => CodexSheet.close());

    parts.maxBtn.addEventListener("click", () => {
      const next = dlg.dataset.maximized !== "true";
      applyMaximizedState(dlg, parts.maxBtn, next);
    });

    // 多层弹窗 Esc 守卫：有更高层 <dialog open> 或 overflow 菜单打开时绝不误关外层宽小窗
    dlg.addEventListener("cancel", ev => {
      ev.preventDefault();
      if (activeOverflow) {
        closeActiveOverflow();
        return;
      }
      if (hasHigherOpenDialog(dlg)) return;
      CodexSheet.close();
    });

    // Backdrop 点击仅当按下和抬起的目标均为 dialog 本身，且无更高层弹窗时关闭
    dlg.addEventListener("pointerdown", ev => {
      sheetPointerDownOnBackdrop = ev.target === dlg;
    });
    dlg.addEventListener("click", ev => {
      const clickedBackdrop = sheetPointerDownOnBackdrop && ev.target === dlg;
      sheetPointerDownOnBackdrop = false;
      if (!clickedBackdrop) return;
      if (activeOverflow) {
        closeActiveOverflow();
        return;
      }
      if (hasHigherOpenDialog(dlg)) return;
      CodexSheet.close();
    });

    sheetDialog = dlg;
    sheetParts = parts;
    return dlg;
  }

  function syncShellFloatInset(scrollHost, targetEl, options = {}) {
    if (!scrollHost || !targetEl || !scrollHost.isConnected) return;
    if (typeof targetEl.style?.setProperty !== "function") return;
    const vw = window.innerWidth || document.documentElement?.clientWidth || 0;
    const vh = window.innerHeight || document.documentElement?.clientHeight || 0;
    if (vw <= 0 || vh <= 0) return;
    const rect = scrollHost.getBoundingClientRect?.();
    if (!rect || rect.width <= 0 || rect.height <= 0) return;
    const scrollbarW = Math.max(0, (scrollHost.offsetWidth || 0) - (scrollHost.clientWidth || 0));
    const compact = vw <= 640 || Boolean(options.focusMode);
    const pad = compact ? 14 : 18;
    const rightBound = Math.min(vw, rect.right - scrollbarW);
    const bottomBound = Math.min(vh, rect.bottom);
    const rightPx = Math.max(pad, Math.round(vw - (rightBound - pad)));
    const bottomPx = Math.max(pad, Math.round(vh - (bottomBound - pad)));
    targetEl.style.setProperty("--codex-float-right", `${rightPx}px`);
    targetEl.style.setProperty("--codex-float-bottom", `${bottomPx}px`);
  }

  function clearShellFloatInset(targetEl) {
    if (!targetEl || typeof targetEl.style?.removeProperty !== "function") return;
    targetEl.style.removeProperty("--codex-float-right");
    targetEl.style.removeProperty("--codex-float-bottom");
  }

  function applyMaximizedState(dlg, maxBtn, maximized) {
    if (!dlg || !maxBtn) return;
    if (maximized) {
      dlg.dataset.maximized = "true";
      maxBtn.setAttribute("aria-pressed", "true");
      maxBtn.title = "还原画幅";
      maxBtn.setAttribute("aria-label", "还原画幅");
      maxBtn.innerHTML = renderIcon("restore", 15);
    } else {
      delete dlg.dataset.maximized;
      maxBtn.setAttribute("aria-pressed", "false");
      maxBtn.title = "铺满视口";
      maxBtn.setAttribute("aria-label", "铺满视口");
      maxBtn.innerHTML = renderIcon("maximize", 15);
    }
    if (sheetParts?.scroll) {
      nextFrame(() => syncShellFloatInset(sheetParts.scroll, dlg));
    }
  }

  function renderHealthPill(el, healthPill, signal) {
    if (!el) return;
    const shouldHide = !healthPill
      || healthPill.hidden
      || ((healthPill.level === "green" || healthPill.level === "ok") && healthPill.hideWhenClean !== false && !healthPill.forceShow)
      || (!healthPill.label && !healthPill.text);
    if (shouldHide) {
      el.hidden = true;
      el.textContent = "";
      el.removeAttribute("data-level");
      return;
    }
    el.hidden = false;
    el.dataset.level = String(healthPill.level || "yellow");
    el.textContent = String(healthPill.label || healthPill.text);
    el.title = String(healthPill.title || healthPill.label || healthPill.text);
    el.disabled = Boolean(healthPill.disabled);
    if (typeof healthPill.onClick === "function") {
      el.addEventListener("click", ev => healthPill.onClick(ev), { signal });
    }
  }

  function renderPrimaryAction(slot, action, signal) {
    slot.replaceChildren();
    if (!action || action.hidden) return;
    const isLink = Boolean(action.href && !action.onClick);
    const btn = document.createElement(isLink ? "a" : "button");
    btn.className = `codex-shell-btn ${action.primary ? "codex-shell-btn--primary" : ""} ${action.className || ""}`.trim();
    if (isLink) {
      btn.href = action.href;
      if (action.target) btn.target = action.target;
    } else {
      btn.type = "button";
      btn.disabled = Boolean(action.disabled);
    }
    if (action.title) btn.title = String(action.title);
    btn.innerHTML = `${action.icon ? renderIcon(action.icon, 14) : ""}<span>${esc(action.label || "")}</span>`;
    if (typeof action.onClick === "function") {
      btn.addEventListener("click", ev => action.onClick(ev), { signal });
    }
    slot.append(btn);
  }

  function buildSheetShareOverflowItem(frame) {
    return {
      id: "codex-share",
      icon: "share",
      label: "带去聊天",
      description: "复制精准锚点，直接粘贴到聊天框",
      keepOpen: true,
      attrs: { "data-codex-share": "true", "data-sheet-share": "true" },
      onClick: async ev => {
        const current = sheetStack[sheetStack.length - 1] || frame;
        if (!current) return;
        const anchor = typeof current.spec.buildShareAnchor === "function"
          ? current.spec.buildShareAnchor(current)
          : buildShareAnchor({
            kind: current.spec.kind,
            kindLabel: current.spec.kindLabel,
            title: current.spec.title,
            url: current.url || current.spec.url || window.location.href,
          });
        try {
          await copyPlainText(anchor);
          const btn = ev?.currentTarget || ev?.target?.closest?.(".codex-overflow-item");
          if (btn) {
            btn.dataset.copied = "true";
            const labelEl = btn.querySelector(".codex-overflow-item-label");
            const descEl = btn.querySelector(".codex-overflow-item-desc");
            if (labelEl) labelEl.textContent = "已复制锚点";
            if (descEl) descEl.textContent = "可直接粘贴到聊天框";
          }
          showSheetCopyToast("已复制锚点，可直接粘贴到聊天");
          if (sheetShareTimer) window.clearTimeout(sheetShareTimer);
          sheetShareTimer = window.setTimeout(() => {
            sheetShareTimer = null;
            closeActiveOverflow();
          }, 900);
        } catch (err) {
          console.warn("[CodexSheet] copy share anchor failed:", err);
        }
      },
    };
  }

  function resolveSheetOverflowItems(frame, rawItems) {
    const spec = frame?.spec || {};
    const source = rawItems !== undefined ? rawItems : spec.overflowItems;
    const evaluated = typeof source === "function"
      ? source(buildSheetContext(frame))
      : source;
    const list = Array.isArray(evaluated) ? evaluated.filter(Boolean) : [];
    if (spec.hideShare === true) {
      return normalizeOverflowItems(list.filter(item => !isCodexShareOverflowItem(item)));
    }
    const hasShare = list.some(isCodexShareOverflowItem);
    if (hasShare) return normalizeOverflowItems(list);
    const shareItem = buildSheetShareOverflowItem(frame);
    return normalizeOverflowItems([...list, { separator: true }, shareItem]);
  }

  function syncRailVisibility(frame) {
    if (!sheetParts) return;
    const targetFrame = frame || sheetStack[sheetStack.length - 1] || null;
    const hasChild = sheetParts.rail.childNodes.length > 0;
    let visible;
    if (targetFrame?.railExplicitHidden === true) {
      visible = false;
    } else if (targetFrame?.railExplicitHidden === false) {
      visible = true;
    } else {
      visible = hasChild;
    }
    sheetParts.rail.hidden = !visible;
    sheetParts.stage.classList.toggle("no-rail", !visible);
  }

  function renderSheetFrame(frame, { restoreScroll = false } = {}) {
    const dlg = ensureSheetDialog();
    const parts = sheetParts;
    const spec = frame.spec || {};

    closeActiveOverflow();
    if (sheetOverflowCtrl) {
      sheetOverflowCtrl.destroy();
      sheetOverflowCtrl = null;
    }

    // 签发本帧专属 AbortController，确保一切监听随出栈/刷新/关闭自动清零
    if (frame.controller && !frame.controller.signal.aborted) {
      frame.controller.abort();
    }
    frame.controller = new AbortController();
    const { signal } = frame.controller;

    // 1. 书眉
    const prevFrame = sheetStack.length > 1 ? sheetStack[sheetStack.length - 2] : null;
    parts.backBtn.hidden = !prevFrame;
    if (prevFrame) {
      const prevTitle = prevFrame.spec?.title || "上一张";
      parts.backBtn.title = `返回：${prevTitle}`;
      parts.backBtn.setAttribute("aria-label", `返回上一张：${prevTitle}`);
    }

    const resolvedKindIcon = resolveKindIcon(spec);
    if (resolvedKindIcon) {
      parts.kindIcon.innerHTML = renderIcon(resolvedKindIcon, 16);
      parts.kindIcon.dataset.kindIcon = resolvedKindIcon;
      parts.kindIcon.hidden = false;
    } else {
      parts.kindIcon.innerHTML = "";
      delete parts.kindIcon.dataset.kindIcon;
      parts.kindIcon.hidden = true;
    }

    parts.title.textContent = String(spec.title || "档案详情");
    dlg.setAttribute("aria-label", String(spec.title || "档案详情"));

    if (spec.subtitle) {
      parts.subtitle.textContent = String(spec.subtitle);
      parts.subtitle.hidden = false;
    } else {
      parts.subtitle.textContent = "";
      parts.subtitle.hidden = true;
    }

    const badgeText = spec.badge || spec.statusBadge || "";
    if (badgeText) {
      parts.badge.textContent = String(badgeText);
      parts.badge.hidden = false;
    } else {
      parts.badge.textContent = "";
      parts.badge.hidden = true;
    }

    // 重建 healthBtn 的点击绑定（用 cloneNode 清干净旧监听）
    const freshHealthBtn = parts.healthBtn.cloneNode(false);
    parts.healthBtn.replaceWith(freshHealthBtn);
    parts.healthBtn = freshHealthBtn;
    renderHealthPill(parts.healthBtn, spec.healthPill, signal);

    renderPrimaryAction(parts.primarySlot, spec.primaryAction, signal);

    sheetOverflowCtrl = mountOverflowMenu(
      parts.overflowBtn,
      () => resolveSheetOverflowItems(frame),
      {
        signal,
        autoHide: spec.hideShare === true,
        ariaLabel: `${spec.title || "当前档案"} 更多操作`,
      },
    );

    // 2. 38px 细金一级大区条
    const rawTabs = Array.isArray(spec.tabs) ? spec.tabs.filter(Boolean) : [];
    const tabs = rawTabs.map(tab => ({ ...tab, id: tab.id ?? tab.key }));
    if (!frame.activeTab && tabs.length) {
      frame.activeTab = spec.activeTab || tabs[0].id;
    } else if (tabs.length && !tabs.some(t => t.id === frame.activeTab)) {
      frame.activeTab = tabs[0].id;
    }

    parts.tabsList.replaceChildren();
    parts.tabsExtra.replaceChildren();
    if (tabs.length && typeof spec.mount !== "function") {
      parts.tabsNav.hidden = false;
      for (const tab of tabs) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "codex-sheet-tab";
        btn.setAttribute("role", "tab");
        btn.dataset.tabId = String(tab.id);
        btn.setAttribute("aria-selected", String(tab.id === frame.activeTab));
        if (tab.disabled) btn.disabled = true;
        if (tab.title) btn.title = String(tab.title);
        if (tab.dot) btn.classList.add("has-fresh-update");
        const countHtml = tab.count !== undefined && tab.count !== null && tab.count !== ""
          ? `<span class="codex-sheet-tab-count">${esc(tab.count)}</span>` : "";
        btn.innerHTML = `${tab.icon ? renderIcon(tab.icon, 14) : ""}<span>${esc(tab.label || tab.id)}</span>${countHtml}`;
        btn.addEventListener("click", () => {
          if (tab.disabled || frame.activeTab === tab.id) return;
          frame.activeTab = tab.id;
          frame.scrollTop = 0;
          for (const sib of parts.tabsList.querySelectorAll(".codex-sheet-tab")) {
            sib.setAttribute("aria-selected", String(sib.dataset.tabId === String(tab.id)));
          }
          btn.classList.remove("has-fresh-update");
          parts.scroll.scrollTop = 0;
          if (typeof spec.onTabChange === "function") {
            spec.onTabChange(tab.id, buildSheetContext(frame));
          } else {
            renderSheetBodyAndRail(frame);
          }
        }, { signal });
        parts.tabsList.append(btn);
      }
      if (typeof spec.renderTabExtra === "function") {
        parts.tabsExtra.hidden = false;
        spec.renderTabExtra(parts.tabsExtra, buildSheetContext(frame));
      } else {
        parts.tabsExtra.hidden = true;
      }
    } else if (typeof spec.mount === "function") {
      parts.tabsNav.hidden = false;
      parts.tabsExtra.hidden = true;
    } else {
      parts.tabsNav.hidden = true;
      parts.tabsExtra.hidden = true;
    }

    // 3. 左栏 + 主画布渲染
    renderSheetBodyAndRail(frame);

    // 4. 恢复或重置滚动位置，并同步宽小窗浮钮右对齐基准
    const targetScroll = restoreScroll ? (frame.scrollTop || 0) : 0;
    const targetRailScroll = restoreScroll ? (frame.railScrollTop || 0) : 0;
    parts.scroll.scrollTop = targetScroll;
    parts.rail.scrollTop = targetRailScroll;
    const syncSheetFloat = () => {
      if (dlg.open && parts.scroll?.isConnected) {
        syncShellFloatInset(parts.scroll, dlg);
      }
    };
    window.addEventListener("resize", syncSheetFloat, { signal, passive: true });
    if (restoreScroll && (targetScroll > 0 || targetRailScroll > 0)) {
      nextFrame(() => {
        if (parts.scroll.isConnected) parts.scroll.scrollTop = targetScroll;
        if (parts.rail.isConnected) parts.rail.scrollTop = targetRailScroll;
        syncSheetFloat();
      });
    } else {
      syncSheetFloat();
    }
  }

  function buildSheetContext(frame) {
    const setOverflowItems = items => {
      frame.spec.overflowItems = items;
      sheetOverflowCtrl?.setItems(() => resolveSheetOverflowItems(frame, items));
    };
    const setRailVisible = visible => {
      const show = Boolean(visible);
      frame.railExplicitHidden = !show;
      sheetParts.rail.hidden = !show;
      sheetParts.stage.classList.toggle("no-rail", !show);
    };
    const setRail = content => {
      sheetParts.rail.replaceChildren();
      if (content === null || content === undefined || content === false || content === "") {
        frame.railExplicitHidden = true;
        sheetParts.rail.hidden = true;
        sheetParts.stage.classList.add("no-rail");
        return sheetParts.rail;
      }
      if (typeof content === "string") {
        sheetParts.rail.innerHTML = content;
      } else if (Array.isArray(content)) {
        sheetParts.rail.append(...content.filter(Boolean));
      } else if (typeof content === "function") {
        content(sheetParts.rail, buildSheetContext(frame));
      } else if (content && typeof content === "object" && "nodeType" in content) {
        sheetParts.rail.append(content);
      }
      const hasContent = sheetParts.rail.childNodes.length > 0 || Boolean((sheetParts.rail.textContent || "").trim());
      frame.railExplicitHidden = !hasContent;
      sheetParts.rail.hidden = !hasContent;
      sheetParts.stage.classList.toggle("no-rail", !hasContent);
      return sheetParts.rail;
    };
    return {
      frameId: frame.id,
      spec: frame.spec,
      activeTab: frame.activeTab,
      signal: frame.controller.signal,
      dialog: sheetDialog,
      railHost: sheetParts.rail,
      rail: sheetParts.rail,
      bodyHost: sheetParts.body,
      main: sheetParts.body,
      tabsHost: sheetParts.tabsList,
      scrollHost: sheetParts.scroll,
      tabsExtraHost: sheetParts.tabsExtra,
      setRailVisible,
      setRail,
      setTitle(nextTitle, nextSubtitle) {
        if (nextTitle !== undefined) {
          frame.spec.title = String(nextTitle);
          sheetParts.title.textContent = frame.spec.title;
        }
        if (nextSubtitle !== undefined) {
          frame.spec.subtitle = String(nextSubtitle);
          sheetParts.subtitle.textContent = frame.spec.subtitle;
          sheetParts.subtitle.hidden = !frame.spec.subtitle;
        }
      },
      setHealthPill(pill) {
        frame.spec.healthPill = pill;
        const fresh = sheetParts.healthBtn.cloneNode(false);
        sheetParts.healthBtn.replaceWith(fresh);
        sheetParts.healthBtn = fresh;
        renderHealthPill(sheetParts.healthBtn, pill, frame.controller.signal);
      },
      setOverflowItems,
      setMoreItems: setOverflowItems,
      setTab(tabId) {
        const btn = sheetParts.tabsList.querySelector(`.codex-sheet-tab[data-tab-id="${cssEscape(tabId)}"]`);
        btn?.click();
      },
      setTabs(nextTabs, nextActiveTab) {
        const list = Array.isArray(nextTabs) ? nextTabs.filter(Boolean).map(t => ({ ...t, id: t.id ?? t.key })) : [];
        frame.spec.tabs = list;
        if (nextActiveTab !== undefined && list.some(t => t.id === nextActiveTab)) {
          frame.activeTab = nextActiveTab;
        } else if (list.length && !list.some(t => t.id === frame.activeTab)) {
          frame.activeTab = list[0].id;
        }
        sheetParts.tabsList.replaceChildren();
        if (!list.length) {
          sheetParts.tabsNav.hidden = true;
          return;
        }
        sheetParts.tabsNav.hidden = false;
        const sig = frame.controller.signal;
        for (const tab of list) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "codex-sheet-tab";
          btn.setAttribute("role", "tab");
          btn.dataset.tabId = String(tab.id);
          btn.setAttribute("aria-selected", String(tab.id === frame.activeTab));
          if (tab.disabled) btn.disabled = true;
          if (tab.title) btn.title = String(tab.title);
          if (tab.dot) btn.classList.add("has-fresh-update");
          const countHtml = tab.count !== undefined && tab.count !== null && tab.count !== ""
            ? `<span class="codex-sheet-tab-count">${esc(tab.count)}</span>` : "";
          btn.innerHTML = `${tab.icon ? renderIcon(tab.icon, 14) : ""}<span>${esc(tab.label || tab.id)}</span>${countHtml}`;
          btn.addEventListener("click", () => {
            if (tab.disabled || frame.activeTab === tab.id) return;
            frame.activeTab = tab.id;
            frame.scrollTop = 0;
            for (const sib of sheetParts.tabsList.querySelectorAll(".codex-sheet-tab")) {
              sib.setAttribute("aria-selected", String(sib.dataset.tabId === String(tab.id)));
            }
            btn.classList.remove("has-fresh-update");
            sheetParts.scroll.scrollTop = 0;
            if (typeof frame.spec.onTabChange === "function") {
              frame.spec.onTabChange(tab.id, buildSheetContext(frame));
            } else {
              renderSheetBodyAndRail(frame);
            }
          }, { signal: sig });
          sheetParts.tabsList.append(btn);
        }
      },
      push: (nextSpec, opts) => CodexSheet.push(nextSpec, opts),
      pop: opts => CodexSheet.pop(opts),
      close: opts => CodexSheet.close(opts),
      refresh: patch => CodexSheet.refreshCurrent(patch),
    };
  }

  function renderSheetBodyAndRail(frame) {
    const spec = frame.spec || {};
    frame.railExplicitHidden = null;
    const ctx = buildSheetContext(frame);

    sheetParts.rail.replaceChildren();
    sheetParts.rail.hidden = true;
    sheetParts.stage.classList.add("no-rail");
    if (typeof spec.renderRail === "function") {
      frame.railExplicitHidden = false;
      sheetParts.rail.hidden = false;
      spec.renderRail(sheetParts.rail, ctx);
    }
    syncRailVisibility(frame);

    sheetParts.body.replaceChildren();
    const activeTabDef = Array.isArray(spec.tabs)
      ? spec.tabs.find(t => (t.id ?? t.key) === frame.activeTab)
      : null;
    if (typeof spec.mount === "function" && typeof spec.render !== "function" && typeof activeTabDef?.render !== "function") {
      Promise.resolve(spec.mount(ctx)).finally(() => syncRailVisibility(frame));
      return;
    }
    if (typeof activeTabDef?.render === "function") {
      activeTabDef.render(sheetParts.body, ctx);
    } else if (typeof spec.render === "function") {
      spec.render(sheetParts.body, ctx);
    } else if (typeof spec.html === "string") {
      sheetParts.body.innerHTML = spec.html;
    }
    syncRailVisibility(frame);
  }

  function abortFrame(frame) {
    if (!frame) return;
    if (frame.controller && !frame.controller.signal.aborted) {
      frame.controller.abort();
    }
    try {
      frame.spec?.onUnmount?.(frame);
    } catch (err) {
      console.error("[CodexSheet] onUnmount failed:", err);
    }
  }

  function createFrame(spec) {
    return {
      id: `sheet_${++sheetFrameSeq}`,
      spec: { ...spec },
      url: spec?.url ? toAbsoluteUrl(spec.url) : null,
      activeTab: spec?.activeTab || (Array.isArray(spec?.tabs) && spec.tabs[0]?.id) || null,
      scrollTop: 0,
      railScrollTop: 0,
      controller: new AbortController(),
    };
  }

  function openSheet(spec, options = {}) {
    if (!spec || typeof spec !== "object") return null;
    const dlg = ensureSheetDialog();
    const wasOpen = dlg.open && sheetStack.length > 0;

    if (!wasOpen) {
      sheetBaseHref = options.baseUrl ? toAbsoluteUrl(options.baseUrl) : window.location.href;
      sheetBaseScroll = { x: window.scrollX || 0, y: window.scrollY || 0 };
      sheetPrevFocus = (typeof HTMLElement !== "undefined" && document.activeElement instanceof HTMLElement)
        ? document.activeElement
        : (typeof document.activeElement?.focus === "function" ? document.activeElement : null);
    }

    if (options.resetStack !== false && sheetStack.length) {
      for (let i = sheetStack.length - 1; i >= 0; i -= 1) {
        abortFrame(sheetStack[i]);
      }
      sheetStack = [];
    }

    const frame = createFrame(spec);
    sheetStack.push(frame);

    if (options.maximized !== undefined) {
      applyMaximizedState(dlg, sheetParts.maxBtn, Boolean(options.maximized));
    }

    renderSheetFrame(frame, { restoreScroll: false });

    if (!dlg.open) {
      document.body.classList.add("codex-sheet-open");
      dlg.showModal();
    }
    // 延后至下一动画帧再读取布局并同步浮钮偏移，避免宽小窗入场首帧触发同步 Forced Reflow
    if (dlg.open && sheetParts?.scroll) {
      const scheduleFloatSync = typeof window.requestAnimationFrame === "function"
        ? window.requestAnimationFrame.bind(window)
        : nextFrame;
      scheduleFloatSync(() => {
        if (dlg.open && sheetParts?.scroll?.isConnected) {
          syncShellFloatInset(sheetParts.scroll, dlg);
        }
      });
    }

    if (options.syncUrl !== false && frame.url) {
      StudioRouter.syncUrl(frame.url, {
        replace: Boolean(options.replaceUrl),
        state: {
          codexSheet: true,
          codexSheetDepth: sheetStack.length,
          codexSheetFrameId: frame.id,
        },
      });
    }
    return frame;
  }

  function pushSheet(spec, options = {}) {
    if (!spec || typeof spec !== "object") return null;
    if (!sheetDialog?.open || !sheetStack.length) {
      return openSheet(spec, options);
    }
    const prevTop = sheetStack[sheetStack.length - 1];
    if (prevTop && sheetParts) {
      prevTop.scrollTop = sheetParts.scroll.scrollTop || 0;
      prevTop.railScrollTop = sheetParts.rail.scrollTop || 0;
      // 挂起下层帧监听，防止栈中休眠帧泄漏全局事件
      if (prevTop.controller && !prevTop.controller.signal.aborted) {
        prevTop.controller.abort();
      }
      try {
        prevTop.spec?.onSuspend?.(prevTop);
      } catch (err) {
        console.error("[CodexSheet] onSuspend failed:", err);
      }
    }

    const frame = createFrame(spec);
    sheetStack.push(frame);
    renderSheetFrame(frame, { restoreScroll: false });

    if (options.syncUrl !== false && frame.url) {
      StudioRouter.syncUrl(frame.url, {
        replace: Boolean(options.replaceUrl),
        state: {
          codexSheet: true,
          codexSheetDepth: sheetStack.length,
          codexSheetFrameId: frame.id,
        },
      });
    }
    return frame;
  }

  function popSheet(options = {}) {
    if (!sheetStack.length) return false;
    if (sheetStack.length === 1) {
      return closeSheet(options);
    }
    const top = sheetStack.pop();
    abortFrame(top);

    const restored = sheetStack[sheetStack.length - 1];
    renderSheetFrame(restored, { restoreScroll: true });

    if (!options.fromPopState && options.syncUrl !== false && restored.url) {
      StudioRouter.syncUrl(restored.url, {
        replace: true,
        state: {
          codexSheet: true,
          codexSheetDepth: sheetStack.length,
          codexSheetFrameId: restored.id,
        },
      });
    }
    return true;
  }

  function closeSheet(options = {}) {
    if (!sheetDialog && !sheetStack.length) return false;
    const top = sheetStack[sheetStack.length - 1];
    if (!options.force && typeof top?.spec?.beforeClose === "function") {
      if (top.spec.beforeClose() === false) return false;
    }

    closeActiveOverflow();
    if (sheetOverflowCtrl) {
      sheetOverflowCtrl.destroy();
      sheetOverflowCtrl = null;
    }
    if (sheetShareTimer) {
      window.clearTimeout(sheetShareTimer);
      sheetShareTimer = null;
    }
    clearSheetToast();

    for (let i = sheetStack.length - 1; i >= 0; i -= 1) {
      abortFrame(sheetStack[i]);
    }
    sheetStack = [];

    const dlg = sheetDialog;
    clearShellFloatInset(dlg);
    if (dlg?.open) {
      dlg.close();
    }
    if (sheetParts) {
      sheetParts.body.replaceChildren();
      sheetParts.rail.replaceChildren();
      sheetParts.tabsList.replaceChildren();
      sheetParts.tabsExtra.replaceChildren();
    }

    // 仅当页面上不再有其他打开中的 <dialog> 时才释放 body 滚动锁
    if (!hasAnyOpenDialog(dlg)) {
      document.body.classList.remove("codex-sheet-open");
    }

    const restoreHref = sheetBaseHref;
    const restorePos = { ...sheetBaseScroll };
    const focusBack = sheetPrevFocus;
    sheetBaseHref = null;
    sheetPrevFocus = null;

    if (!options.fromPopState && options.restoreUrl !== false && restoreHref) {
      StudioRouter.syncUrl(restoreHref, {
        replace: options.replaceUrl !== false,
        state: { codexSheet: false },
      });
    }

    if (typeof options.onClosed === "function") {
      options.onClosed();
    }

    // 保持底层目录原滚动位与焦点，零重绘底层目录
    nextFrame(() => {
      if (!CodexSheet.isOpen() && !CodexFocusFrame.isActive()) {
        if (Math.abs((window.scrollY || 0) - restorePos.y) > 2) {
          window.scrollTo({ left: restorePos.x, top: restorePos.y, behavior: "instant" });
        }
        if (focusBack?.isConnected) {
          try {
            focusBack.focus({ preventScroll: true });
          } catch { /* ignore */ }
        }
      }
    });
    return true;
  }

  function refreshCurrentSheet(patchOrSpec) {
    const frame = sheetStack[sheetStack.length - 1];
    if (!frame || !sheetDialog?.open) return false;
    frame.scrollTop = sheetParts.scroll.scrollTop || 0;
    frame.railScrollTop = sheetParts.rail.scrollTop || 0;

    const isSyncCall = Boolean(patchOrSpec && typeof patchOrSpec === "object" && typeof patchOrSpec.canCommit === "function");
    if (isSyncCall) {
      if (typeof frame.spec.onRefresh === "function") {
        return frame.spec.onRefresh(buildSheetContext(frame), patchOrSpec);
      }
      return "fallback";
    }

    if (patchOrSpec && typeof patchOrSpec === "object") {
      frame.spec = { ...frame.spec, ...patchOrSpec };
      if (patchOrSpec.url) frame.url = toAbsoluteUrl(patchOrSpec.url);
      if (patchOrSpec.activeTab) frame.activeTab = patchOrSpec.activeTab;
    }

    if (typeof frame.spec.onRefresh === "function" && !patchOrSpec) {
      const handled = frame.spec.onRefresh(buildSheetContext(frame));
      if (handled === true) return true;
    }

    renderSheetFrame(frame, { restoreScroll: true });
    return true;
  }

  function isSheetDirty() {
    const frame = sheetStack[sheetStack.length - 1];
    if (!frame || !sheetDialog?.open) return false;
    if (typeof frame.spec.isDirty === "function" && frame.spec.isDirty()) return true;
    return isElementDirty(sheetDialog);
  }

  function currentSheet() {
    const frame = sheetStack[sheetStack.length - 1];
    if (!frame || !sheetDialog?.open) return null;
    return {
      id: frame.id,
      spec: frame.spec,
      title: frame.spec.title || "",
      kind: frame.spec.kind || "",
      kindLabel: resolveKindLabel(frame.spec),
      url: frame.url,
      activeTab: frame.activeTab,
      signal: frame.controller.signal,
      scrollHost: sheetParts?.scroll || null,
      railHost: sheetParts?.rail || null,
      bodyHost: sheetParts?.body || null,
    };
  }

  // 注册高优先级 popstate 处理：浏览器后退时自动平滑出栈或关窗，零重绘底层目录
  StudioRouter.onPopState(({ href, state }) => {
    if (!CodexSheet.isOpen()) return false;
    const depth = Number(state?.codexSheetDepth || 0);
    if (sheetStack.length > 1) {
      if (depth > 0 && depth < sheetStack.length) {
        while (sheetStack.length > depth + 1) {
          abortFrame(sheetStack.pop());
        }
        CodexSheet.pop({ fromPopState: true });
        return true;
      }
      const prev = sheetStack[sheetStack.length - 2];
      if (prev?.url && prev.url === href) {
        CodexSheet.pop({ fromPopState: true });
        return true;
      }
    }
    if (!state?.codexSheet || (sheetBaseHref && href === sheetBaseHref)) {
      CodexSheet.close({ fromPopState: true, restoreUrl: false });
      return true;
    }
    return false;
  }, { priority: 100 });

  const CodexSheet = Object.freeze({
    open: openSheet,
    push: pushSheet,
    pop: popSheet,
    close: closeSheet,
    isOpen: () => Boolean(sheetDialog?.open && sheetStack.length > 0),
    current: currentSheet,
    stackDepth: () => sheetStack.length,
    refreshCurrent: refreshCurrentSheet,
    isDirty: isSheetDirty,
    buildShareAnchor,
    mountOverflowMenu,
    normalizeOverflowItems,
    resolveKindIcon,
    renderIcon,
    icons: SHELL_ICONS,
    kindIcons: KIND_DEFAULT_ICONS,
    getScrollHost: () => (sheetDialog?.open ? (sheetParts?.scroll || null) : null),
  });

  /* ===================================================================
     4. CodexFocusFrame 右栏编辑聚焦镜 (?mode=focus · WO-66 同体异幅升级)
     =================================================================== */
  const FOCUS_BOOKMARKS_KEY = "md_focus_bookmarks_v1";
  const FOCUS_BOOKMARKS_MAX = 5;
  const FOCUS_HERO_TITLE_SELECTOR = [
    ".panel-hero-name",
    ".dossier-hero h1",
    ".dossier-hero h2",
    ".protagonist-hero-name",
    ".edition-hero h1",
    ".edition-hero h2",
    ".character-page-heading h1",
    ".codex-focus-micro-card .codex-focus-micro-title-row strong",
    "[data-focus-hero-title]",
  ].join(", ");

  let focusState = null;
  let focusOverflowCtrl = null;
  let focusFrameSeq = 0;
  let focusBookmarksMemory = [];
  const redlineSnapshots = new WeakMap();

  function isFocusMode(paramsInput) {
    if (paramsInput && typeof paramsInput === "object" && !(paramsInput instanceof URLSearchParams) && !(paramsInput instanceof URL)) {
      return String(paramsInput.mode || "").toLowerCase() === "focus";
    }
    const params = getSearchParams(paramsInput);
    return String(params.get("mode") || "").toLowerCase() === "focus";
  }

  function isReducedMotion() {
    return document.documentElement.dataset.motion === "reduced"
      || Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
  }

  function ensureFocusUrl(rawUrl) {
    try {
      const u = new URL(String(rawUrl || window.location.href), window.location.origin);
      u.searchParams.set("mode", "focus");
      return `${u.pathname}${u.search}${u.hash}`;
    } catch {
      return String(rawUrl || "");
    }
  }

  /* -------------------------------------------------------------------
     4.1 按需活页书签（sessionStorage 持久化，最多 5 个，单对象 0 像素隐藏）
     ------------------------------------------------------------------- */
  function readStoredBookmarks() {
    try {
      if (typeof window.sessionStorage !== "undefined") {
        const raw = window.sessionStorage.getItem(FOCUS_BOOKMARKS_KEY);
        if (raw) {
          const parsed = JSON.parse(raw);
          if (Array.isArray(parsed)) {
            focusBookmarksMemory = parsed
              .filter(item => item && typeof item === "object" && item.key)
              .slice(0, FOCUS_BOOKMARKS_MAX);
            return focusBookmarksMemory.map(item => ({ ...item }));
          }
        }
      }
    } catch { /* 受限隐私模式或单测环境回退内存态 */ }
    return focusBookmarksMemory.map(item => ({ ...item }));
  }

  function writeStoredBookmarks(list) {
    const clean = (Array.isArray(list) ? list : [])
      .filter(item => item && typeof item === "object" && item.key)
      .slice(0, FOCUS_BOOKMARKS_MAX)
      .map(item => ({
        key: String(item.key),
        kind: String(item.kind || ""),
        title: String(item.title || "未命名档案"),
        url: String(item.url || ""),
        tab: String(item.tab || ""),
        updated: Number(item.updated) || Date.now(),
        hasRecentChange: Boolean(item.hasRecentChange),
      }));
    focusBookmarksMemory = clean;
    try {
      if (typeof window.sessionStorage !== "undefined") {
        window.sessionStorage.setItem(FOCUS_BOOKMARKS_KEY, JSON.stringify(clean));
      }
    } catch { /* 静默降级至内存 */ }
    return clean.map(item => ({ ...item }));
  }

  function deriveBookmarkKey(item = {}) {
    if (typeof item.key === "string" && item.key.trim()) return item.key.trim();
    const rawUrl = item.url || item.fullUrl || "";
    if (rawUrl) {
      try {
        const u = new URL(String(rawUrl), window.location.origin);
        u.searchParams.delete("mode");
        u.searchParams.delete("tab");
        const qs = u.searchParams.toString();
        return qs ? `${u.pathname}?${qs}` : u.pathname;
      } catch { /* fallback below */ }
    }
    const kind = String(item.kind || "item").trim();
    const title = String(item.title || "").trim();
    return title ? `${kind}:${title}` : "";
  }

  function recordBookmark(item) {
    if (!item || typeof item !== "object") return getBookmarks();
    const key = deriveBookmarkKey(item);
    if (!key) return getBookmarks();
    const current = readStoredBookmarks();
    const existingIdx = current.findIndex(entry => entry.key === key);
    const prev = existingIdx >= 0 ? current[existingIdx] : null;
    const entry = {
      key,
      kind: String(item.kind || prev?.kind || ""),
      title: String(item.title || prev?.title || "未命名档案").trim() || "未命名档案",
      url: String(item.url || item.fullUrl || prev?.url || window.location.href),
      tab: String(item.tab || item.activeTab || prev?.tab || ""),
      updated: Number(item.updated) || Date.now(),
      hasRecentChange: item.hasRecentChange !== undefined
        ? Boolean(item.hasRecentChange)
        : Boolean(item.justUpdated || item.lastChangeSummary || prev?.hasRecentChange),
    };
    const next = current.filter(b => b.key !== key);
    next.unshift(entry);
    const saved = writeStoredBookmarks(next.slice(0, FOCUS_BOOKMARKS_MAX));
    if (focusState?.parts?.root?.isConnected) {
      renderFocusBookmarks(focusState);
    }
    return saved;
  }

  function getBookmarks() {
    return readStoredBookmarks();
  }

  function removeBookmark(key) {
    const target = String(key ?? "").trim();
    if (!target) return getBookmarks();
    const next = readStoredBookmarks().filter(entry => entry.key !== target);
    const saved = writeStoredBookmarks(next);
    if (focusState?.parts?.root?.isConnected) {
      renderFocusBookmarks(focusState);
    }
    return saved;
  }

  function renderFocusBookmarks(state) {
    const host = state?.parts?.bookmarks;
    if (!host) return;
    host.replaceChildren();
    const list = readStoredBookmarks();
    // 单对象时 0 像素隐藏
    if (list.length < 2) {
      host.hidden = true;
      return;
    }
    host.hidden = false;
    const activeKey = state.bookmarkKey || deriveBookmarkKey(state.spec);
    const sig = state.controller?.signal;

    const track = document.createElement("div");
    track.className = "codex-focus-bookmarks-track";
    track.setAttribute("role", "list");

    for (const bm of list) {
      const isCurrent = bm.key === activeKey;
      const itemWrap = document.createElement("div");
      itemWrap.className = `codex-focus-bookmark${isCurrent ? " is-active" : ""}`;
      itemWrap.setAttribute("role", "listitem");
      itemWrap.dataset.bookmarkKey = bm.key;

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "codex-focus-bookmark-btn";
      if (isCurrent) btn.setAttribute("aria-current", "page");
      btn.title = bm.title;
      btn.innerHTML = `<span class="codex-focus-bookmark-title">${esc(bm.title)}</span>${bm.hasRecentChange ? '<span class="codex-focus-bookmark-dot" aria-label="刚更新" title="刚更新"></span>' : ""}`;
      btn.addEventListener("click", () => {
        if (isCurrent) return;
        if (typeof state.spec?.onSelectBookmark === "function") {
          state.spec.onSelectBookmark(bm, buildFocusContext(state));
          return;
        }
        if (bm.url) {
          const focusHref = ensureFocusUrl(bm.url);
          if (typeof routerMainRouteHandler === "function") {
            StudioRouter.navigate(focusHref);
          } else {
            try {
              window.location.assign(focusHref);
            } catch { /* ignore */ }
          }
        }
      }, sig ? { signal: sig } : undefined);

      const closeBtn = document.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "codex-focus-bookmark-remove";
      closeBtn.setAttribute("aria-label", `移除书签：${bm.title}`);
      closeBtn.title = "移除此活页";
      closeBtn.textContent = "×";
      closeBtn.addEventListener("click", ev => {
        ev.preventDefault();
        ev.stopPropagation();
        removeBookmark(bm.key);
      }, sig ? { signal: sig } : undefined);

      itemWrap.append(btn, closeBtn);
      track.append(itemWrap);
    }
    host.append(track);
  }

  function triggerGlobalAppearanceToggle(attrName) {
    const existing = document.querySelector(`.masthead [${attrName}], [${attrName}]`);
    if (existing) {
      existing.click();
      return;
    }
    const ghost = document.createElement("button");
    ghost.type = "button";
    ghost.setAttribute(attrName, "");
    ghost.hidden = true;
    document.body.append(ghost);
    try {
      ghost.click();
    } finally {
      ghost.remove();
    }
  }

  function buildAppearanceOverflowItems() {
    const isNightNow = document.documentElement.dataset.theme === "night";
    const isSansNow = document.documentElement.dataset.font === "sans";
    return [
      {
        id: "focus-theme",
        group: "阅读外观",
        icon: isNightNow ? "day" : "night",
        label: isNightNow ? "切换到日间典籍" : "切换到夜间星穹",
        onClick: () => triggerGlobalAppearanceToggle("data-theme-toggle"),
      },
      {
        id: "focus-font",
        group: "阅读外观",
        icon: "font",
        label: isSansNow ? "切换为典籍衬线字" : "切换为清晰无衬线",
        onClick: () => triggerGlobalAppearanceToggle("data-font-toggle"),
      },
    ];
  }

  function normalizeTextKey(value) {
    return String(value ?? "").trim().replace(/\s+/g, " ").toLowerCase();
  }

  function collectChangeTargets(summary) {
    const targets = new Set();
    if (!summary || typeof summary !== "object") return targets;
    const keys = [
      "targets", "names", "changedSections", "sections",
      "changedSkills", "skills", "changedEquipment", "equipment",
      "changedItems", "items", "changedNodes", "nodes", "anchors",
    ];
    for (const key of keys) {
      const list = summary[key];
      if (!Array.isArray(list)) continue;
      for (const item of list) {
        if (typeof item === "string" && item.trim()) {
          targets.add(normalizeTextKey(item));
        } else if (item && typeof item === "object") {
          for (const field of ["id", "key", "name", "title", "label"]) {
            if (typeof item[field] === "string" && item[field].trim()) {
              targets.add(normalizeTextKey(item[field]));
            }
          }
        }
      }
    }
    return targets;
  }

  function collectAnchorSpecs(summary) {
    if (!summary || typeof summary !== "object") return [];
    const seen = new Set();
    const anchors = [];
    const groups = [
      { keys: ["anchors"], defaultTab: "" },
      { keys: ["changedSections", "sections"], defaultTab: "persona" },
      { keys: ["changedSkills", "skills", "changedEquipment", "equipment"], defaultTab: "combat" },
      { keys: ["changedNodes", "nodes"], defaultTab: "graph" },
      { keys: ["changedItems", "items", "targets", "names"], defaultTab: "" },
    ];
    for (const group of groups) {
      for (const key of group.keys) {
        const list = summary[key];
        if (!Array.isArray(list)) continue;
        for (const item of list) {
          let label = "";
          let target = "";
          let tab = group.defaultTab;
          if (typeof item === "string") {
            label = item.trim();
            target = label;
          } else if (item && typeof item === "object") {
            label = String(item.label || item.title || item.name || item.key || item.id || "").trim();
            target = String(item.target || item.id || item.key || item.name || item.title || label).trim();
            if (typeof item.tab === "string" && item.tab.trim()) tab = item.tab.trim();
            else if (typeof item.area === "string" && item.area.trim()) tab = item.area.trim();
          }
          const norm = normalizeTextKey(label || target);
          if (!norm || seen.has(norm)) continue;
          seen.add(norm);
          anchors.push({ label: label || target, target: target || label, tab });
        }
      }
    }
    return anchors.slice(0, 8);
  }

  function resolveChangedTabId(summary, tabs) {
    if (!summary || !Array.isArray(tabs) || !tabs.length) return null;
    const candidates = [];
    if (typeof summary.primaryArea === "string") candidates.push(summary.primaryArea);
    if (typeof summary.tab === "string") candidates.push(summary.tab);
    if (Array.isArray(summary.areas)) candidates.push(...summary.areas);

    const aliasMap = {
      persona: ["persona", "profile", "overview", "reading", "story"],
      combat: ["combat", "build", "skills", "equipment"],
      graph: ["graph", "flow", "topology", "relations"],
      raw: ["raw", "source"],
      versions: ["versions", "evolution", "lineage", "history"],
    };

    for (const raw of candidates) {
      const norm = normalizeTextKey(raw);
      if (!norm) continue;
      const direct = tabs.find(t => normalizeTextKey(t.id) === norm);
      if (direct) return direct.id;
      const aliases = aliasMap[norm] || [];
      for (const alias of aliases) {
        const hit = tabs.find(t => normalizeTextKey(t.id) === alias);
        if (hit) return hit.id;
      }
    }
    return null;
  }

  function resolveAnchorTabId(anchorTab, tabs) {
    if (!anchorTab || !Array.isArray(tabs) || !tabs.length) return null;
    return resolveChangedTabId({ tab: anchorTab }, tabs);
  }

  function mountChangedStarBadge(el) {
    if (!el || el.querySelector(".codex-changed-star, .codex-changed-pill, [data-codex-changed-badge]")) return;
    const badge = document.createElement("span");
    badge.className = "codex-changed-star";
    badge.dataset.codexChangedBadge = "true";
    badge.setAttribute("aria-label", "刚更新");
    badge.innerHTML = '<span class="codex-changed-star-glyph" aria-hidden="true">✦</span><span>刚更新</span>';
    const heading = el.matches?.("h1, h2, h3, h4, summary")
      ? el
      : el.querySelector(":scope > summary, :scope > header h2, :scope > header h3, :scope > header h4, :scope > h2, :scope > h3, :scope > h4, .build-skill-title, .skill-name, .source-section-title, .event-node-title");
    if (heading) {
      if (heading.querySelector?.(".codex-changed-star, .codex-changed-pill, [data-codex-changed-badge]")) return;
      heading.append(badge);
    } else {
      el.append(badge);
    }
  }

  function stripMarkdownSyntax(text) {
    return String(text ?? "")
      .replace(/^#{1,6}\s+/gm, "")
      .replace(/^>\s?/gm, "")
      .replace(/^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?/gm, "")
      .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
      .replace(/(\*\*|__)(.*?)\1/g, "$2")
      .replace(/(\*|_)(.*?)\1/g, "$2")
      .replace(/~~(.*?)~~/g, "$1")
      .replace(/`([^`]+)`/g, "$1")
      .replace(/\r?\n+/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function normalizeSectionHeadingKey(value) {
    let text = String(value ?? "")
      .replace(/[✦✧★*]\s*(?:刚更新|已更新|新)\s*$/gu, "")
      .replace(/\s+刚更新\s*$/gu, "")
      .replace(/^#{1,6}\s+/, "")
      .replace(/(\*\*|__)(.*?)\1/g, "$2")
      .trim();
    text = text.replace(/^[【《「『（(](.+)[】》」』）)]$/u, "$1").trim();
    // 剥离常见章节序号前缀（如「一、」「1.」「（二）」「第3章」「Part 1:」）
    text = text
      .replace(/^(?:第[一二三四五六七八九十百0-9]+[章节回幕部节][\s·・:：.\-—]*)/u, "")
      .replace(/^(?:[（(]?[一二三四五六七八九十0-9]+[)）]?[\s]*[、.．:：·・\-—]\s*)/u, "")
      .replace(/^(?:[（(][一二三四五六七八九十0-9]+[)）]\s*)/u, "")
      .replace(/^(?:part\s*\d+[\s:：.\-—]*)/i, "")
      .trim();
    return normalizeTextKey(text);
  }

  function headingMatchesTarget(rawHeading, targetKey) {
    const cleanHeading = String(rawHeading ?? "").replace(/✦\s*刚更新/g, "").trim();
    const normTarget = normalizeTextKey(targetKey);
    const strippedTarget = normalizeSectionHeadingKey(targetKey);
    if (!cleanHeading || (!normTarget && !strippedTarget)) return false;
    const normHeading = normalizeTextKey(cleanHeading);
    const strippedHeading = normalizeSectionHeadingKey(cleanHeading);
    if (normHeading === normTarget || (strippedTarget && strippedHeading === strippedTarget)) return true;
    if (normTarget.length >= 2 && normHeading.includes(normTarget)) return true;
    if (strippedTarget.length >= 2 && strippedHeading && (strippedHeading.includes(strippedTarget) || strippedTarget.includes(strippedHeading))) {
      return true;
    }
    return false;
  }

  function findFocusTargetElement(rootEl, targetKey) {
    if (!rootEl || !targetKey) return null;
    const norm = normalizeTextKey(targetKey);
    const strippedNorm = normalizeSectionHeadingKey(targetKey);
    if (!norm && !strippedNorm) return null;

    // 1. 显式属性精确匹配
    const attrSel = "[data-change-key],[data-section-id],[data-section-title],[data-card-name],[data-skill-name],[data-item-name],[data-node-id],[data-node-label]";
    for (const el of rootEl.querySelectorAll(attrSel)) {
      const vals = [
        el.dataset.changeKey, el.dataset.sectionId, el.dataset.sectionTitle,
        el.dataset.cardName, el.dataset.skillName, el.dataset.itemName,
        el.dataset.nodeId, el.dataset.nodeLabel,
      ].filter(Boolean);
      if (vals.some(v => headingMatchesTarget(v, targetKey))) {
        return el;
      }
    }

    // 2. 语义容器 / 章节 / 技能卡标题匹配
    const boxSel = ".source-reading-section, .manuscript-chapter, .source-section, .build-skill, .build-equipment-item, .build-ascension, .event-node-card, section[id], article, details";
    for (const box of rootEl.querySelectorAll(boxSel)) {
      const heading = box.querySelector(":scope > summary, :scope > header h2, :scope > header h3, :scope > header h4, :scope > header, :scope > h2, :scope > h3, :scope > h4, .build-skill-title, .skill-name, .source-section-title");
      const rawHeading = heading?.textContent || box.id || "";
      if (headingMatchesTarget(rawHeading, targetKey)) {
        return box;
      }
    }

    // 3. 退回直接匹配标题节点（正文中 Markdown 渲染的 h2/h3/h4/h5 保持精确命中）
    for (const h of rootEl.querySelectorAll("h2, h3, h4, h5")) {
      if (headingMatchesTarget(h.textContent || "", targetKey)) {
        if (h.closest?.(".manuscript-prose, .source-reader")) return h;
        return h.closest("section, article") || h;
      }
    }
    return null;
  }

  function triggerSinglePulseHighlight(el) {
    if (!el) return;
    el.classList.remove("codex-focus-pulse-once");
    // 触发一次受控重排以支持重复点击重播单次 1.2s 呼吸边
    try { void el.offsetWidth; } catch { /* ignore */ }
    el.classList.add("codex-focus-pulse-once");
    const clear = () => {
      el.classList.remove("codex-focus-pulse-once");
    };
    el.addEventListener("animationend", clear, { once: true });
    window.setTimeout(clear, 1320);
  }

  function applyChangeHighlight(rootEl, lastChangeSummary, options = {}) {
    if (!rootEl) return [];
    for (const oldStar of rootEl.querySelectorAll(".codex-changed-star")) {
      oldStar.remove();
    }
    for (const prev of rootEl.querySelectorAll(".codex-recently-changed")) {
      prev.classList.remove("codex-recently-changed");
      prev.removeAttribute("data-codex-changed");
    }
    const targets = collectChangeTargets(lastChangeSummary);
    if (!targets.size) return [];

    const matched = [];
    const seen = new Set();
    const mark = el => {
      if (!el || seen.has(el)) return;
      seen.add(el);
      el.classList.add("codex-recently-changed");
      el.setAttribute("data-codex-changed", "true");
      mountChangedStarBadge(el);
      matched.push(el);
    };

    // 1. 显式数据键精准命中
    const attrSelectors = "[data-change-key],[data-section-id],[data-section-title],[data-card-name],[data-skill-name],[data-item-name],[data-node-id],[data-node-label]";
    for (const el of rootEl.querySelectorAll(attrSelectors)) {
      const vals = [
        el.dataset.changeKey, el.dataset.sectionId, el.dataset.sectionTitle,
        el.dataset.cardName, el.dataset.skillName, el.dataset.itemName,
        el.dataset.nodeId, el.dataset.nodeLabel,
      ].filter(Boolean).map(normalizeTextKey);
      if (vals.some(v => targets.has(v))) mark(el);
    }

    // 2. 语义卡片 / 章节容器标题命中
    const containerSel = ".source-reading-section, .manuscript-chapter, .source-section, .build-skill, .build-equipment-item, .build-ascension, .event-node-card, section[id], article, details";
    for (const box of rootEl.querySelectorAll(containerSel)) {
      if (seen.has(box)) continue;
      const heading = box.querySelector(":scope > summary, :scope > header, :scope > h2, :scope > h3, :scope > h4, .build-skill-title, .skill-name, .source-section-title");
      const text = normalizeTextKey(heading?.textContent || box.id || "");
      if (!text) continue;
      for (const target of targets) {
        if (text === target || (target.length >= 2 && text.includes(target))) {
          mark(box);
          break;
        }
      }
    }

    if (matched.length && options.scrollIntoView) {
      const reduced = isReducedMotion();
      try {
        matched[0].scrollIntoView({ block: "nearest", behavior: reduced ? "instant" : "smooth" });
      } catch { /* ignore */ }
    }
    return matched;
  }

  function stripDuplicateUpdatePrefix(raw) {
    let value = String(raw ?? "").trim();
    // 防呆剥离开头可能重复叠加的「本轮更新」「本次更新」「本轮更新：」「本轮更新:」前缀
    while (/^(?:本轮更新|本次更新)(?:\s*[:：]\s*|\s+)/u.test(value)) {
      value = value.replace(/^(?:本轮更新|本次更新)(?:\s*[:：]\s*|\s+)/u, "").trim();
    }
    if (value === "本轮更新" || value === "本次更新") return "";
    // 清洗冗余连环冒号（如「章节: ...」「章节：...」「技能：A；章节：B」），避免呈现「本轮更新：章节：...」
    value = value.replace(/^(?:章节|正文|设定)\s*[:：]\s*/u, "").trim();
    value = value.replace(/(^|[；;（(]\s*)(?:章节|正文|设定)\s*[:：]\s*/gu, "$1");
    value = value.replace(/(^|[；;（(]\s*)(技能|持有|装备|登神|事件节点|面板|属性|关系)\s*[:：]\s*/gu, "$1$2 ");
    value = value.replace(/\s*[:：]\s*[:：]\s*/gu, "：");
    return value.trim();
  }

  /* -------------------------------------------------------------------
     4.2 原位修订笔迹引擎（淡朱砂删除线 + 鎏金新增轻底，彻底取代黑框代码 Diff）
     ------------------------------------------------------------------- */
  function tokenizeRedlineText(text) {
    const str = String(text ?? "");
    if (!str) return [];
    // 中英混排词/字级切分；超长段落按句/子句切分以保障零卡顿
    if (str.length > 520) {
      return str.match(/[^。！？；\n]+[。！？；\n]*|\s+/g) || [str];
    }
    return str.match(/[A-Za-z0-9_.%+\-/]+|\s+|[\u4e00-\u9fff]|[^\sA-Za-z0-9_\u4e00-\u9fff]/g) || [str];
  }

  function computeInlineDiffTokens(beforeText, afterText) {
    const a = tokenizeRedlineText(beforeText);
    const b = tokenizeRedlineText(afterText);
    if (!a.length && !b.length) return [];
    if (!a.length) return [{ type: "ins", text: b.join("") }];
    if (!b.length) return [{ type: "del", text: a.join("") }];
    if (beforeText === afterText) return [{ type: "eq", text: afterText }];

    // 前后缀剪枝，大幅缩小 DP 矩阵
    let start = 0;
    while (start < a.length && start < b.length && a[start] === b[start]) start += 1;
    let endA = a.length - 1;
    let endB = b.length - 1;
    while (endA >= start && endB >= start && a[endA] === b[endB]) {
      endA -= 1;
      endB -= 1;
    }

    const prefix = a.slice(0, start);
    const suffix = a.slice(endA + 1);
    const midA = a.slice(start, endA + 1);
    const midB = b.slice(start, endB + 1);
    const ops = [];

    if (prefix.length) ops.push({ type: "eq", text: prefix.join("") });

    if (midA.length * midB.length > 36000) {
      if (midA.length) ops.push({ type: "del", text: midA.join("") });
      if (midB.length) ops.push({ type: "ins", text: midB.join("") });
    } else if (midA.length && midB.length) {
      const m = midA.length;
      const n = midB.length;
      const dp = Array.from({ length: m + 1 }, () => new Uint16Array(n + 1));
      for (let i = m - 1; i >= 0; i -= 1) {
        const row = dp[i];
        const nextRow = dp[i + 1];
        for (let j = n - 1; j >= 0; j -= 1) {
          if (midA[i] === midB[j]) row[j] = nextRow[j + 1] + 1;
          else row[j] = nextRow[j] >= row[j + 1] ? nextRow[j] : row[j + 1];
        }
      }
      let i = 0;
      let j = 0;
      while (i < m && j < n) {
        if (midA[i] === midB[j]) {
          ops.push({ type: "eq", text: midA[i] });
          i += 1;
          j += 1;
        } else if (dp[i + 1][j] >= dp[i][j + 1]) {
          ops.push({ type: "del", text: midA[i] });
          i += 1;
        } else {
          ops.push({ type: "ins", text: midB[j] });
          j += 1;
        }
      }
      while (i < m) { ops.push({ type: "del", text: midA[i] }); i += 1; }
      while (j < n) { ops.push({ type: "ins", text: midB[j] }); j += 1; }
    } else if (midA.length) {
      ops.push({ type: "del", text: midA.join("") });
    } else if (midB.length) {
      ops.push({ type: "ins", text: midB.join("") });
    }

    if (suffix.length) ops.push({ type: "eq", text: suffix.join("") });

    // 合并相邻同类片段
    const merged = [];
    for (const op of ops) {
      if (!op.text) continue;
      const prev = merged[merged.length - 1];
      if (prev && prev.type === op.type) prev.text += op.text;
      else merged.push({ ...op });
    }
    return merged;
  }

  function renderInlineDiffHtml(beforeText, afterText) {
    const tokens = computeInlineDiffTokens(beforeText, afterText);
    return tokens.map(tok => {
      const safe = esc(tok.text);
      if (tok.type === "del") return `<del class="codex-redline-del">${safe}</del>`;
      if (tok.type === "ins") return `<ins class="codex-redline-ins">${safe}</ins>`;
      return safe;
    }).join("");
  }

  function snapshotAndPatchHtml(el, nextHtml) {
    if (!el) return;
    if (!redlineSnapshots.has(el)) {
      redlineSnapshots.set(el, el.innerHTML);
    }
    el.dataset.codexRedlinePatched = "true";
    el.innerHTML = nextHtml;
  }

  const REDLINE_METRIC_RE = /^(?:[-*+]\s*)?(?:\*\*)?(威力|伤害|倍率|消耗|冷却|范围|射程|持续|目标|效果)(?:\*\*)?\s*[:：]?\s*(.+)$/;
  const REDLINE_HEADING_RE = /^(?:#{1,6}\s+(.+?)\s*#*|[【《]([^】》]{1,40})[】》])\s*$/;

  function splitMarkdownBlocks(markdown) {
    const raw = String(markdown ?? "").replace(/\r\n/g, "\n").trim();
    if (!raw) return [];
    const lines = raw.split("\n");
    const blocks = [];
    let paraBuf = [];
    const flushPara = () => {
      if (!paraBuf.length) return;
      const joined = paraBuf.join("\n").trim();
      paraBuf = [];
      if (joined) blocks.push(joined);
    };
    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line || /^[-*_]{3,}$/.test(line)) {
        flushPara();
        continue;
      }
      if (/^#{1,6}\s+/.test(line) || /^(?:[-*+]|\d+[.)])\s+/.test(line) || /^>\s*/.test(line)) {
        flushPara();
        blocks.push(line);
        continue;
      }
      paraBuf.push(line);
    }
    flushPara();
    return blocks;
  }

  function stripTemplateBlocksForRedline(text) {
    let s = String(text ?? "").replace(/\r\n/g, "\n");
    // 剥离酒馆/创作台内置 EJS 模板构建块（如 <%# char-info-ejs-builder.start.v2 %> ... <%# char-info-ejs-builder.end %>）
    s = s.replace(/<%#\s*char-info-ejs-builder\.start[\s\S]*?char-info-ejs-builder\.end\s*%>/gi, "");
    // 剥离零散 EJS 标签与 HTML 注释，确保原位笔迹只比对玩家可读正文
    s = s.replace(/<%[\s\S]*?%>/g, "");
    s = s.replace(/<!--[\s\S]*?-->/g, "");
    return s.replace(/\n{3,}/g, "\n\n").trim();
  }

  function splitMarkdownToSections(markdown) {
    const raw = stripTemplateBlocksForRedline(markdown);
    if (!raw) return [];
    const lines = raw.split("\n");
    const sections = [];
    let current = { title: "", rawHeading: "", lines: [] };
    const pushCurrent = () => {
      const body = current.lines.join("\n").trim();
      if (current.title || body) {
        sections.push({
          title: current.title,
          rawHeading: current.rawHeading,
          body,
        });
      }
    };
    for (const rawLine of lines) {
      const trimmed = rawLine.trim();
      const m = REDLINE_HEADING_RE.exec(trimmed);
      if (m) {
        pushCurrent();
        const headingText = (m[1] || m[2] || "").replace(/(\*\*|__)(.*?)\1/g, "$2").trim();
        current = { title: headingText, rawHeading: trimmed, lines: [] };
      } else {
        current.lines.push(rawLine);
      }
    }
    pushCurrent();
    return sections;
  }

  function diffTextDocumentsToSections(beforeDoc, afterDoc) {
    const beforeStr = stripTemplateBlocksForRedline(beforeDoc);
    const afterStr = stripTemplateBlocksForRedline(afterDoc);
    if (beforeStr === afterStr) return [];
    if (!beforeStr && !afterStr) return [];

    const beforeSecs = splitMarkdownToSections(beforeStr);
    const afterSecs = splitMarkdownToSections(afterStr);

    // 若两份文档均无章节标题，作为整篇单节比对
    const hasNamedHeadings = beforeSecs.some(s => s.title) || afterSecs.some(s => s.title);
    if (!hasNamedHeadings) {
      return [{
        title: "",
        before: beforeStr,
        after: afterStr,
        mode: !beforeStr ? "added" : (!afterStr ? "deleted" : "modified"),
      }];
    }

    const beforeMap = new Map();
    const beforeOrder = [];
    for (const sec of beforeSecs) {
      const key = normalizeSectionHeadingKey(sec.title) || normalizeTextKey(sec.title) || "__intro__";
      if (!beforeMap.has(key)) {
        beforeMap.set(key, { ...sec });
        beforeOrder.push(key);
      } else {
        const existing = beforeMap.get(key);
        existing.body = [existing.body, sec.body].filter(Boolean).join("\n\n");
      }
    }

    const usedKeys = new Set();
    const diffs = [];
    for (const sec of afterSecs) {
      const key = normalizeSectionHeadingKey(sec.title) || normalizeTextKey(sec.title) || "__intro__";
      const prev = beforeMap.get(key);
      if (prev) {
        usedKeys.add(key);
        if (prev.body.trim() !== sec.body.trim()) {
          diffs.push({
            title: sec.title || prev.title,
            before: prev.body,
            after: sec.body,
            mode: !prev.body.trim() ? "added" : (!sec.body.trim() ? "deleted" : "modified"),
          });
        }
      } else if (sec.body.trim() || sec.title) {
        diffs.push({
          title: sec.title,
          before: "",
          after: sec.body || sec.title,
          mode: "added",
        });
      }
    }

    for (const key of beforeOrder) {
      if (usedKeys.has(key)) continue;
      const prev = beforeMap.get(key);
      if (prev && (prev.body.trim() || prev.title)) {
        diffs.push({
          title: prev.title,
          before: prev.body || prev.title,
          after: "",
          mode: "deleted",
        });
      }
    }
    return diffs;
  }

  function diffStructuredDraftSkills(prevDraft, currDraft) {
    if (!prevDraft || !currDraft || typeof prevDraft !== "object" || typeof currDraft !== "object") return [];
    const extractSkills = draft => {
      const list = [];
      for (const field of ["active_skills", "activeSkills", "skills", "passive_skills", "passiveSkills"]) {
        if (Array.isArray(draft[field])) {
          for (const item of draft[field]) {
            if (item && typeof item === "object" && (item.name || item.title)) list.push(item);
          }
        }
      }
      return list;
    };
    const prevMap = new Map();
    for (const sk of extractSkills(prevDraft)) {
      const name = String(sk.name || sk.title || "").trim();
      if (name) prevMap.set(normalizeTextKey(name), sk);
    }
    const result = [];
    const metricFields = [
      [["power", "威力"], "威力"],
      [["damage", "伤害"], "伤害"],
      [["cost", "消耗"], "消耗"],
      [["cooldown", "冷却"], "冷却"],
      [["range", "范围", "射程"], "范围"],
      [["target", "目标"], "目标"],
      [["duration", "持续"], "持续"],
    ];
    for (const sk of extractSkills(currDraft)) {
      const name = String(sk.name || sk.title || "").trim();
      if (!name) continue;
      const prev = prevMap.get(normalizeTextKey(name));
      if (!prev) continue;
      const metrics = [];
      for (const [keys, label] of metricFields) {
        const prevVal = keys.map(k => prev[k]).find(v => v !== undefined && v !== null && String(v).trim() !== "");
        const currVal = keys.map(k => sk[k]).find(v => v !== undefined && v !== null && String(v).trim() !== "");
        const ps = prevVal !== undefined ? String(prevVal).trim() : "";
        const cs = currVal !== undefined ? String(currVal).trim() : "";
        if (ps !== cs && (ps || cs)) {
          metrics.push({ label, before: ps, after: cs });
        }
      }
      const prevDesc = String(prev.description ?? prev.effect ?? prev.desc ?? prev.summary ?? "").trim();
      const currDesc = String(sk.description ?? sk.effect ?? sk.desc ?? sk.summary ?? "").trim();
      const prevTags = new Set(Array.isArray(prev.tags) ? prev.tags.map(t => String(t).trim()).filter(Boolean) : []);
      const currTags = new Set(Array.isArray(sk.tags) ? sk.tags.map(t => String(t).trim()).filter(Boolean) : []);
      const removedTags = [...prevTags].filter(t => !currTags.has(t));
      const addedTags = [...currTags].filter(t => !prevTags.has(t));
      if (metrics.length || prevDesc !== currDesc || removedTags.length || addedTags.length) {
        result.push({
          name,
          metrics,
          tags: (removedTags.length || addedTags.length) ? { removed: removedTags, added: addedTags } : null,
          bodyBefore: prevDesc !== currDesc ? prevDesc : "",
          bodyAfter: prevDesc !== currDesc ? currDesc : "",
        });
      }
    }
    return result;
  }

  function parseDiffLinesToRedline(diffLinesOrText, summary = null) {
    const rawLines = Array.isArray(diffLinesOrText)
      ? diffLinesOrText
      : String(diffLinesOrText || "").split(/\r?\n/);
    const changedSkills = Array.isArray(summary?.changedSkills) ? summary.changedSkills : [];
    const changedSections = Array.isArray(summary?.changedSections) ? summary.changedSections : [];
    const defaultSkillName = typeof changedSkills[0] === "string"
      ? changedSkills[0]
      : (changedSkills[0]?.name || changedSkills[0]?.label || "");
    const defaultSecName = typeof changedSections[0] === "string"
      ? changedSections[0]
      : (changedSections[0]?.title || changedSections[0]?.label || "");

    const chunks = [];
    let currentHeading = "";
    let curDel = [];
    let curAdd = [];
    const flushChunk = () => {
      if (!curDel.length && !curAdd.length) return;
      chunks.push({
        heading: currentHeading,
        del: curDel,
        add: curAdd,
      });
      curDel = [];
      curAdd = [];
    };

    for (const raw of rawLines) {
      const line = String(raw ?? "");
      if (!line) {
        flushChunk();
        continue;
      }
      if (/^---\s|^\+\+\+\s|^\\/.test(line)) continue;
      if (/^@@/.test(line)) {
        flushChunk();
        const ctxPart = line.replace(/^@@[^@]*@@\s*/, "").trim();
        const hm = REDLINE_HEADING_RE.exec(ctxPart);
        if (hm) currentHeading = (hm[1] || hm[2] || "").trim();
        continue;
      }
      if (line.startsWith("-") && !line.startsWith("---")) {
        const cleaned = line.slice(1).trim();
        if (!cleaned) continue;
        const hm = REDLINE_HEADING_RE.exec(cleaned);
        if (hm && !curDel.length && !curAdd.length) {
          currentHeading = (hm[1] || hm[2] || "").trim();
        }
        curDel.push(cleaned);
      } else if (line.startsWith("+") && !line.startsWith("+++")) {
        const cleaned = line.slice(1).trim();
        if (!cleaned) continue;
        const hm = REDLINE_HEADING_RE.exec(cleaned);
        if (hm) {
          flushChunk();
          currentHeading = (hm[1] || hm[2] || "").trim();
          continue;
        }
        curAdd.push(cleaned);
      } else {
        flushChunk();
        const ctxLine = line.startsWith(" ") ? line.slice(1).trim() : line.trim();
        const hm = REDLINE_HEADING_RE.exec(ctxLine);
        if (hm) currentHeading = (hm[1] || hm[2] || "").trim();
      }
    }
    flushChunk();

    if (!chunks.length) return null;

    const metricPairs = [];
    const sections = [];
    const sectionIndex = new Map();

    for (const chunk of chunks) {
      const remainingDel = [];
      const remainingAdd = [];
      const delMetricMap = new Map();
      for (const d of chunk.del) {
        const m = REDLINE_METRIC_RE.exec(d);
        if (m) delMetricMap.set(m[1], m[2].trim());
        else remainingDel.push(d);
      }
      for (const a of chunk.add) {
        const m = REDLINE_METRIC_RE.exec(a);
        if (m && delMetricMap.has(m[1])) {
          metricPairs.push({ label: m[1], before: delMetricMap.get(m[1]), after: m[2].trim() });
          delMetricMap.delete(m[1]);
        } else if (m) {
          metricPairs.push({ label: m[1], before: "", after: m[2].trim() });
        } else {
          remainingAdd.push(a);
        }
      }
      for (const [label, before] of delMetricMap.entries()) {
        metricPairs.push({ label, before, after: "" });
      }
      if (remainingDel.length || remainingAdd.length) {
        const secTitle = chunk.heading || defaultSecName || "";
        const mapKey = normalizeSectionHeadingKey(secTitle) || "__chunk__" + sections.length;
        if (chunk.heading && sectionIndex.has(mapKey)) {
          const prevSec = sections[sectionIndex.get(mapKey)];
          if (remainingDel.length) prevSec.before = [prevSec.before, remainingDel.join("\n")].filter(Boolean).join("\n\n");
          if (remainingAdd.length) prevSec.after = [prevSec.after, remainingAdd.join("\n")].filter(Boolean).join("\n\n");
        } else {
          if (chunk.heading) sectionIndex.set(mapKey, sections.length);
          sections.push({
            title: secTitle,
            before: remainingDel.join("\n"),
            after: remainingAdd.join("\n"),
            mode: !remainingDel.length ? "added" : (!remainingAdd.length ? "deleted" : "modified"),
          });
        }
      }
    }

    const skills = [];
    if (metricPairs.length) {
      skills.push({
        name: defaultSkillName,
        metrics: metricPairs,
      });
    }
    if (!sections.length && !skills.length) return null;
    return { sections, skills };
  }

  function normalizeRedlinePayload(rawData, summary = null) {
    if (!rawData && !summary) return null;
    if (typeof rawData === "string") {
      return parseDiffLinesToRedline(rawData, summary);
    }
    const source = rawData && typeof rawData === "object" ? rawData : {};
    const sections = [];
    const skills = [];

    const rawSections = source.sections
      || source.paragraphs
      || source.changedSections
      || source.manuscriptDiff?.sections
      || (Array.isArray(source.manuscriptDiff) ? source.manuscriptDiff : null)
      || source.changes
      || source.diffSummary?.sections;
    if (Array.isArray(rawSections)) {
      for (const item of rawSections) {
        if (!item || typeof item !== "object") continue;
        const before = String(item.before ?? item.old ?? item.oldText ?? item.previous ?? item.installed ?? item.installedText ?? item.beforeText ?? "");
        const after = String(item.after ?? item.new ?? item.newText ?? item.current ?? item.draft ?? item.draftText ?? item.afterText ?? "");
        if ((!before && !after) || before === after) continue;
        sections.push({
          title: String(item.title || item.heading || item.section || item.key || item.name || item.label || "").trim(),
          before,
          after,
          mode: item.mode || (!before.trim() ? "added" : (!after.trim() ? "deleted" : "modified")),
        });
      }
    }

    const rawSkills = source.skills
      || source.cards
      || source.combat
      || source.activeSkills
      || source.changedSkills
      || source.diffSummary?.skills;
    if (Array.isArray(rawSkills)) {
      for (const item of rawSkills) {
        if (!item || typeof item !== "object") continue;
        const metrics = [];
        if (Array.isArray(item.metrics)) {
          for (const m of item.metrics) {
            if (!m || typeof m !== "object") continue;
            const mb = String(m.before ?? m.old ?? "");
            const ma = String(m.after ?? m.new ?? "");
            if (mb === ma) continue;
            metrics.push({
              label: String(m.label || m.field || m.name || "").trim(),
              before: mb,
              after: ma,
            });
          }
        }
        const shorthandMap = [
          ["power", "威力"],
          ["cost", "消耗"],
          ["cooldown", "冷却"],
          ["range", "范围"],
          ["damage", "伤害"],
        ];
        for (const [k, label] of shorthandMap) {
          const val = item[k];
          if (val && typeof val === "object" && ("before" in val || "after" in val || "old" in val || "new" in val)) {
            const mb = String(val.before ?? val.old ?? "");
            const ma = String(val.after ?? val.new ?? "");
            if (mb !== ma) {
              metrics.push({ label, before: mb, after: ma });
            }
          }
        }
        const bodyBefore = String(item.bodyBefore ?? item.before ?? item.oldDescription ?? "");
        const bodyAfter = String(item.bodyAfter ?? item.after ?? item.newDescription ?? "");
        const tags = item.tags && typeof item.tags === "object" ? item.tags : null;
        const hasTagDiff = Boolean(tags && ((Array.isArray(tags.removed) && tags.removed.length) || (Array.isArray(tags.added) && tags.added.length)));
        if (metrics.length || hasTagDiff || (bodyBefore !== bodyAfter && (bodyBefore || bodyAfter))) {
          skills.push({
            name: String(item.name || item.title || item.cardName || item.key || "").trim(),
            metrics,
            tags,
            bodyBefore: bodyBefore !== bodyAfter ? bodyBefore : "",
            bodyAfter: bodyBefore !== bodyAfter ? bodyAfter : "",
          });
        }
      }
    }

    // 兼容后端 /api/studio/diff 原生字段（installedContent/editingContent、beforeText/afterText 等全文对照）
    if (!sections.length) {
      const docPairs = [
        [source.installedContent, source.editingContent],
        [source.beforeText, source.afterText],
        [source.installedText, source.draftText],
        [source.oldContent, source.newContent],
        [source.previousMarkdown, source.currentMarkdown],
        [source.before, source.after],
      ];
      for (const [beforeDoc, afterDoc] of docPairs) {
        if (typeof beforeDoc === "string" && typeof afterDoc === "string" && beforeDoc.trim() !== afterDoc.trim()) {
          const computed = diffTextDocumentsToSections(beforeDoc, afterDoc);
          if (computed.length) {
            sections.push(...computed);
            break;
          }
        }
      }
    }

    // 兼容 unifiedDiff / diff / diffLines / lines / diffText
    if (!sections.length && !skills.length) {
      const diffSource = source.unifiedDiff
        || source.diff
        || source.diffLines
        || source.diffText
        || source.lines
        || summary?.unifiedDiff
        || summary?.diff
        || summary?.diffLines
        || summary?.diffText;
      if (diffSource) {
        const parsed = parseDiffLinesToRedline(diffSource, summary);
        if (parsed) {
          sections.push(...parsed.sections);
          skills.push(...parsed.skills);
        }
      }
    }

    if (!sections.length && !skills.length) return null;
    return { sections, skills };
  }

  function clearInlineRedline(container) {
    if (!container) return false;
    for (const injected of container.querySelectorAll("[data-codex-redline-injected='true']")) {
      injected.remove();
    }
    for (const patched of container.querySelectorAll("[data-codex-redline-patched='true']")) {
      if (redlineSnapshots.has(patched)) {
        patched.innerHTML = redlineSnapshots.get(patched);
        redlineSnapshots.delete(patched);
      }
      patched.removeAttribute("data-codex-redline-patched");
    }
    container.removeAttribute("data-codex-redline-active");
    container.classList.remove("codex-redline-active");
    return true;
  }

  function applyMetricRedlineToCard(cardEl, metric) {
    if (!cardEl || !metric) return false;
    const labelNorm = normalizeTextKey(metric.label);
    const oldHtml = metric.before ? `<del class="codex-redline-del">${esc(metric.before)}</del>` : "";
    const newHtml = metric.after ? `<ins class="codex-redline-ins">${esc(metric.after)}</ins>` : "";
    const arrowHtml = oldHtml && newHtml ? '<span class="codex-redline-arrow" aria-hidden="true">→</span>' : "";
    const renderedValue = `<span class="codex-redline-metric">${oldHtml}${arrowHtml}${newHtml}</span>`;

    // 1. 尝试直接命中已有的 .build-metric
    for (const box of cardEl.querySelectorAll(".build-metric")) {
      const labelEl = box.querySelector("span");
      const boxLabel = normalizeTextKey(labelEl?.textContent || "");
      const matched = boxLabel && labelNorm && (
        boxLabel === labelNorm
        || (boxLabel === "威力" && (labelNorm === "伤害" || labelNorm === "倍率"))
        || (labelNorm === "威力" && (boxLabel === "伤害" || boxLabel === "倍率"))
      );
      if (matched) {
        const valEl = box.querySelector("strong, .character-skill-cost, [data-dlc-cost]") || box.lastElementChild;
        if (valEl && valEl !== labelEl) {
          snapshotAndPatchHtml(valEl, renderedValue);
          return true;
        }
      }
    }

    // 2. 尝试命中 .build-card-details 的 <dt>/<dd>
    for (const row of cardEl.querySelectorAll(".build-card-details > div")) {
      const dt = row.querySelector("dt");
      const dd = row.querySelector("dd");
      if (dt && dd && normalizeTextKey(dt.textContent) === labelNorm) {
        snapshotAndPatchHtml(dd, renderedValue);
        return true;
      }
    }

    // 3. 若卡内原本无该指标块，原地插入一条优雅指标行（关闭时通过 data-codex-redline-injected 彻底清除）
    let metricsWrap = cardEl.querySelector(".build-skill-metrics");
    if (!metricsWrap) {
      metricsWrap = document.createElement("div");
      metricsWrap.className = "build-skill-metrics codex-redline-metrics-injected";
      metricsWrap.dataset.codexRedlineInjected = "true";
      const head = cardEl.querySelector(".build-skill-header, header, h3, h4");
      if (head?.parentNode === cardEl) {
        if (typeof head.after === "function") head.after(metricsWrap);
        else if (typeof cardEl.insertBefore === "function") cardEl.insertBefore(metricsWrap, head.nextSibling || null);
        else cardEl.append(metricsWrap);
      } else {
        cardEl.append(metricsWrap);
      }
    }
    const metricEl = document.createElement("div");
    metricEl.className = "build-metric codex-redline-metric-row";
    metricEl.dataset.codexRedlineInjected = "true";
    metricEl.innerHTML = `<span>${esc(metric.label || "数值")}</span><strong>${renderedValue}</strong>`;
    metricsWrap.append(metricEl);
    return true;
  }

  const REDLINE_EXCLUDED_BLOCK_SELECTOR = ".quiet, .review-note, .codex-focus-hero-tagline, .source-reading-condition, [data-codex-redline-injected='true']";

  function headingLevelOf(el) {
    const m = /^H([1-6])$/i.exec(el?.tagName || "");
    return m ? Number(m[1]) : 99;
  }

  function isReadableBlockEl(el) {
    if (!el || el.nodeType !== 1) return false;
    if (el.matches?.(REDLINE_EXCLUDED_BLOCK_SELECTOR)) return false;
    if (el.closest?.("header.codex-focus-hero-head, .edition-hero, .character-relations, .build-skill, nav, button")) return false;
    const txt = (el.textContent || "").trim();
    return Boolean(txt);
  }

  function collectBlocksInContainer(scopeEl) {
    if (!scopeEl) return [];
    const blocks = [];
    const seen = new Set();
    const push = el => {
      if (!el || seen.has(el) || !isReadableBlockEl(el)) return;
      seen.add(el);
      blocks.push(el);
    };
    const candidates = scopeEl.querySelectorAll(".source-section-copy, .manuscript-prose p, .manuscript-prose li, .manuscript-prose blockquote, .source-reader p, .source-reader li, .source-reader blockquote, p, li, blockquote");
    for (const el of candidates) {
      // 跳过内嵌了段落/列表子块的容器，优先精确到叶级段落
      if (el.matches?.(".source-section-copy") && el.querySelector?.("p, li, blockquote")) continue;
      push(el);
    }
    if (!blocks.length) {
      const plainProse = scopeEl.matches?.(".manuscript-prose, .source-section-copy, .source-reader")
        ? [scopeEl]
        : [...scopeEl.querySelectorAll(".manuscript-prose, .source-section-copy, .source-reader")];
      for (const el of plainProse) {
        if (!el.querySelector?.("p, li, blockquote")) push(el);
      }
    }
    return blocks;
  }

  function collectBlocksAfterHeading(headingEl) {
    const blocks = [];
    const level = headingLevelOf(headingEl);
    let cursor = headingEl?.nextElementSibling || null;
    while (cursor) {
      if (/^H[1-6]$/i.test(cursor.tagName || "") && headingLevelOf(cursor) <= level) break;
      if (cursor.matches?.("p, blockquote, .source-section-copy")) {
        if (isReadableBlockEl(cursor)) blocks.push(cursor);
      } else if (cursor.matches?.("ul, ol")) {
        for (const li of cursor.querySelectorAll("li")) {
          if (isReadableBlockEl(li)) blocks.push(li);
        }
      } else {
        for (const inner of collectBlocksInContainer(cursor)) {
          blocks.push(inner);
        }
      }
      cursor = cursor.nextElementSibling;
    }
    return blocks;
  }

  function alignRedlineBlocks(beforeBlocks, afterBlocks) {
    const normA = beforeBlocks.map(b => normalizeTextKey(stripMarkdownSyntax(b)));
    const normB = afterBlocks.map(b => normalizeTextKey(stripMarkdownSyntax(b)));
    const m = beforeBlocks.length;
    const n = afterBlocks.length;
    if (!m && !n) return [];
    if (!m) return afterBlocks.map(after => ({ type: "ins", before: "", after }));
    if (!n) return beforeBlocks.map(before => ({ type: "del", before, after: "" }));

    const dp = Array.from({ length: m + 1 }, () => new Uint16Array(n + 1));
    for (let i = m - 1; i >= 0; i -= 1) {
      for (let j = n - 1; j >= 0; j -= 1) {
        if (normA[i] && normA[i] === normB[j]) dp[i][j] = dp[i + 1][j + 1] + 1;
        else dp[i][j] = dp[i + 1][j] >= dp[i][j + 1] ? dp[i + 1][j] : dp[i][j + 1];
      }
    }
    const rawOps = [];
    let i = 0;
    let j = 0;
    while (i < m && j < n) {
      if (normA[i] && normA[i] === normB[j]) {
        rawOps.push({ type: "eq", before: beforeBlocks[i], after: afterBlocks[j] });
        i += 1;
        j += 1;
      } else if (dp[i + 1][j] >= dp[i][j + 1]) {
        rawOps.push({ type: "del", before: beforeBlocks[i], after: "" });
        i += 1;
      } else {
        rawOps.push({ type: "ins", before: "", after: afterBlocks[j] });
        j += 1;
      }
    }
    while (i < m) { rawOps.push({ type: "del", before: beforeBlocks[i], after: "" }); i += 1; }
    while (j < n) { rawOps.push({ type: "ins", before: "", after: afterBlocks[j] }); j += 1; }

    // 将相邻 del/ins 块配对为 mod，使原位段落呈现精确的淡朱砂删改 + 鎏金新增
    const paired = [];
    let idx = 0;
    while (idx < rawOps.length) {
      if (rawOps[idx].type === "eq") {
        paired.push(rawOps[idx]);
        idx += 1;
        continue;
      }
      const dels = [];
      const inss = [];
      while (idx < rawOps.length && rawOps[idx].type !== "eq") {
        if (rawOps[idx].type === "del") dels.push(rawOps[idx].before);
        else inss.push(rawOps[idx].after);
        idx += 1;
      }
      const pairCount = Math.min(dels.length, inss.length);
      for (let k = 0; k < pairCount; k += 1) {
        paired.push({ type: "mod", before: dels[k], after: inss[k] });
      }
      for (let k = pairCount; k < dels.length; k += 1) {
        paired.push({ type: "del", before: dels[k], after: "" });
      }
      for (let k = pairCount; k < inss.length; k += 1) {
        paired.push({ type: "ins", before: "", after: inss[k] });
      }
    }
    return paired;
  }

  function findBestBlockEl(blockEls, usedSet, targetPlainText, preferredIndex = -1) {
    const targetNorm = normalizeTextKey(targetPlainText);
    if (!blockEls.length) return null;
    if (targetNorm) {
      for (const el of blockEls) {
        if (usedSet.has(el)) continue;
        if (normalizeTextKey(el.textContent || "") === targetNorm) return el;
      }
      let bestEl = null;
      let bestScore = 0;
      const sample = targetNorm.slice(0, 60);
      for (const el of blockEls) {
        if (usedSet.has(el)) continue;
        const domNorm = normalizeTextKey(el.textContent || "");
        if (!domNorm) continue;
        if (domNorm.includes(sample) || targetNorm.includes(domNorm.slice(0, 60))) {
          const score = Math.min(domNorm.length, targetNorm.length) / Math.max(domNorm.length, targetNorm.length, 1);
          if (score > bestScore) {
            bestScore = score;
            bestEl = el;
          }
        }
      }
      if (bestEl && bestScore >= 0.25) return bestEl;
    }
    if (preferredIndex >= 0 && preferredIndex < blockEls.length && !usedSet.has(blockEls[preferredIndex])) {
      return blockEls[preferredIndex];
    }
    for (const el of blockEls) {
      if (!usedSet.has(el)) return el;
    }
    return null;
  }

  function insertDeletedBlockAfter(anchorEl, fallbackHost, deletedPlainText, headingLabel = "") {
    if (!deletedPlainText) return null;
    const note = document.createElement("p");
    note.className = "codex-redline-paragraph codex-redline-deleted-block";
    note.dataset.codexRedlineInjected = "true";
    const headHtml = headingLabel ? `<del class="codex-redline-del"><strong>${esc(headingLabel)}</strong></del> ` : "";
    note.innerHTML = `${headHtml}<del class="codex-redline-del">${esc(deletedPlainText)}</del>`;
    if (anchorEl?.parentNode) {
      if (typeof anchorEl.after === "function") anchorEl.after(note);
      else if (typeof anchorEl.parentNode.insertBefore === "function") {
        anchorEl.parentNode.insertBefore(note, anchorEl.nextSibling || null);
      } else {
        anchorEl.parentNode.append(note);
      }
      return note;
    }
    if (fallbackHost) {
      fallbackHost.append(note);
      return note;
    }
    return null;
  }

  function applySectionRedlineToDom(container, sec, usedBlocks) {
    let applied = 0;
    const rawHost = sec.title ? findFocusTargetElement(container, sec.title) : null;
    const isInlineHeading = Boolean(rawHost && /^H[2-6]$/i.test(rawHost.tagName || "") && rawHost.closest?.(".manuscript-prose, .source-reader"));
    let hostSection = isInlineHeading ? (rawHost.closest?.(".manuscript-chapter, .source-reading-section, .source-section, section, article") || container) : rawHost;
    if (!hostSection) {
      hostSection = container.querySelector(".source-reading-section.codex-recently-changed, .manuscript-chapter.codex-recently-changed, .source-section.codex-recently-changed, .source-reading-section, .manuscript-chapter, .source-section, .manuscript-book, .source-reading-content") || container;
    }

    const scopeBlocks = isInlineHeading
      ? collectBlocksAfterHeading(rawHost)
      : collectBlocksInContainer(hostSection);
    const blockEls = scopeBlocks.length ? scopeBlocks : collectBlocksInContainer(container);

    const beforePlainAll = stripMarkdownSyntax(sec.before || "");
    const afterPlainAll = stripMarkdownSyntax(sec.after || "");

    // 情况 A：纯删除章节（当前正文已不存在该章）
    if (beforePlainAll && !afterPlainAll) {
      const insertHost = container.querySelector(".manuscript-book, .source-reading-content") || hostSection || container;
      const box = document.createElement("section");
      box.className = "codex-redline-deleted-section";
      box.dataset.codexRedlineInjected = "true";
      const delBlocks = splitMarkdownBlocks(sec.before).map(stripMarkdownSyntax).filter(Boolean);
      const bodyHtml = (delBlocks.length ? delBlocks : [beforePlainAll])
        .map(line => `<p class="codex-redline-paragraph"><del class="codex-redline-del">${esc(line)}</del></p>`)
        .join("");
      box.innerHTML = `${sec.title ? `<h4><del class="codex-redline-del">${esc(sec.title)}</del></h4>` : ""}${bodyHtml}`;
      insertHost.append(box);
      return 1;
    }

    // 情况 B：纯新增章节（上一版本没有该章）
    if (!beforePlainAll && afterPlainAll) {
      if (isInlineHeading && rawHost && !usedBlocks.has(rawHost)) {
        snapshotAndPatchHtml(rawHost, `<ins class="codex-redline-ins">${esc(rawHost.textContent || sec.title)}</ins>`);
        usedBlocks.add(rawHost);
        applied += 1;
      }
      const afterBlocks = splitMarkdownBlocks(sec.after).map(stripMarkdownSyntax).filter(Boolean);
      const allContainerBlocks = collectBlocksInContainer(container);
      // 优先精确匹配已渲染在 DOM 中的对应新增段落，避免误标整章或重复追加
      if (afterBlocks.length) {
        const searchPool = isInlineHeading && scopeBlocks.length ? scopeBlocks : allContainerBlocks;
        for (const blk of afterBlocks) {
          const hit = findBestBlockEl(searchPool, usedBlocks, blk);
          if (hit) {
            snapshotAndPatchHtml(hit, `<ins class="codex-redline-ins">${esc(hit.textContent || blk)}</ins>`);
            usedBlocks.add(hit);
            applied += 1;
          }
        }
      } else if (isInlineHeading && scopeBlocks.length) {
        for (const el of scopeBlocks) {
          if (usedBlocks.has(el)) continue;
          const plain = (el.textContent || "").trim();
          if (!plain) continue;
          snapshotAndPatchHtml(el, `<ins class="codex-redline-ins">${esc(plain)}</ins>`);
          usedBlocks.add(el);
          applied += 1;
        }
      }
      if (!applied) {
        const note = document.createElement("p");
        note.className = "codex-redline-paragraph";
        note.dataset.codexRedlineInjected = "true";
        note.innerHTML = `<ins class="codex-redline-ins">${esc(afterPlainAll)}</ins>`;
        (hostSection || container).append(note);
        applied += 1;
      }
      return applied;
    }

    // 情况 C：修订章节（逐块对齐，精准定位变更段落/列表项/删除段落）
    const beforeBlocks = splitMarkdownBlocks(sec.before);
    const afterBlocks = splitMarkdownBlocks(sec.after);
    const ops = alignRedlineBlocks(beforeBlocks, afterBlocks);
    let lastAnchorEl = isInlineHeading ? rawHost : null;
    let afterIdx = 0;

    for (const op of ops) {
      if (op.type === "eq") {
        const plain = stripMarkdownSyntax(op.after);
        const hit = findBestBlockEl(blockEls, usedBlocks, plain, afterIdx);
        if (hit) lastAnchorEl = hit;
        afterIdx += 1;
        continue;
      }
      if (op.type === "mod") {
        const beforePlain = stripMarkdownSyntax(op.before);
        const afterPlain = stripMarkdownSyntax(op.after);
        const hit = findBestBlockEl(blockEls, usedBlocks, afterPlain, afterIdx);
        afterIdx += 1;
        if (hit) {
          const domAfter = (hit.textContent || "").trim() || afterPlain;
          const diffHtml = renderInlineDiffHtml(beforePlain, domAfter);
          if (diffHtml && (diffHtml.includes("codex-redline-del") || diffHtml.includes("codex-redline-ins"))) {
            snapshotAndPatchHtml(hit, diffHtml);
            usedBlocks.add(hit);
            lastAnchorEl = hit;
            applied += 1;
          }
        } else {
          const diffHtml = renderInlineDiffHtml(beforePlain, afterPlain);
          if (diffHtml) {
            const note = document.createElement("p");
            note.className = "codex-redline-paragraph";
            note.dataset.codexRedlineInjected = "true";
            note.innerHTML = diffHtml;
            (hostSection || container).append(note);
            lastAnchorEl = note;
            applied += 1;
          }
        }
        continue;
      }
      if (op.type === "ins") {
        const afterPlain = stripMarkdownSyntax(op.after);
        const hit = findBestBlockEl(blockEls, usedBlocks, afterPlain, afterIdx);
        afterIdx += 1;
        if (hit) {
          snapshotAndPatchHtml(hit, `<ins class="codex-redline-ins">${esc((hit.textContent || "").trim() || afterPlain)}</ins>`);
          usedBlocks.add(hit);
          lastAnchorEl = hit;
          applied += 1;
        } else if (afterPlain) {
          const note = document.createElement("p");
          note.className = "codex-redline-paragraph";
          note.dataset.codexRedlineInjected = "true";
          note.innerHTML = `<ins class="codex-redline-ins">${esc(afterPlain)}</ins>`;
          (hostSection || container).append(note);
          lastAnchorEl = note;
          applied += 1;
        }
        continue;
      }
      if (op.type === "del") {
        const beforePlain = stripMarkdownSyntax(op.before);
        const inserted = insertDeletedBlockAfter(lastAnchorEl, hostSection || container, beforePlain);
        if (inserted) {
          lastAnchorEl = inserted;
          applied += 1;
        }
      }
    }

    // 兜底：若存在真实正文文本差异但上述块级匹配未命中，对首段做整段原位对照
    if (!applied && beforePlainAll !== afterPlainAll) {
      const targetPara = blockEls[0] || null;
      const diffHtml = renderInlineDiffHtml(beforePlainAll, afterPlainAll || targetPara?.textContent || "");
      if (diffHtml && (diffHtml.includes("codex-redline-del") || diffHtml.includes("codex-redline-ins"))) {
        if (targetPara && !usedBlocks.has(targetPara)) {
          snapshotAndPatchHtml(targetPara, diffHtml);
          usedBlocks.add(targetPara);
        } else {
          const note = document.createElement("p");
          note.className = "codex-redline-paragraph";
          note.dataset.codexRedlineInjected = "true";
          note.innerHTML = diffHtml;
          (hostSection || container).append(note);
        }
        applied += 1;
      }
    }
    return applied;
  }

  function applyInlineRedline(container, redlineData, enabled = true) {
    if (!container) return { applied: 0, active: false, delCount: 0, insCount: 0 };
    clearInlineRedline(container);
    if (!enabled) return { applied: 0, active: false, delCount: 0, insCount: 0 };

    const normalized = normalizeRedlinePayload(redlineData, focusState?.lastChangeSummary || null);
    if (!normalized) return { applied: 0, active: false, delCount: 0, insCount: 0 };

    let applied = 0;
    const usedBlocks = new Set();

    // 1. 正文段落原位修订笔迹（仅当当前画布存在正文容器，或无技能卡差异时注入正文）
    const hasProseArea = Boolean(
      container.querySelector(".source-reading-section, .manuscript-chapter, .manuscript-book, .manuscript-prose, .source-section, .source-reader, .source-section-copy")
      || (!container.querySelector(".build-skill, .build-workbench") && container.querySelector("p, li, blockquote")),
    );
    if (hasProseArea || !normalized.skills.length) {
      for (const sec of normalized.sections) {
        applied += applySectionRedlineToDom(container, sec, usedBlocks);
      }
    }

    // 2. 战斗构筑技能卡数值 / 标签 / 描述原位修订笔迹
    for (const skill of normalized.skills) {
      let cardEl = skill.name ? findFocusTargetElement(container, skill.name) : null;
      if (!cardEl) {
        cardEl = container.querySelector(".build-skill.codex-recently-changed, .build-skill[data-recently-changed='true'], .build-skill");
      }
      if (!cardEl) continue;

      if (Array.isArray(skill.metrics)) {
        for (const metric of skill.metrics) {
          if (applyMetricRedlineToCard(cardEl, metric)) applied += 1;
        }
      }

      if (skill.tags && typeof skill.tags === "object") {
        const removed = Array.isArray(skill.tags.removed) ? skill.tags.removed : [];
        const added = Array.isArray(skill.tags.added) ? skill.tags.added : [];
        if (removed.length || added.length) {
          let tagsWrap = cardEl.querySelector(".build-tags");
          if (!tagsWrap) {
            tagsWrap = document.createElement("div");
            tagsWrap.className = "build-tags";
            tagsWrap.dataset.codexRedlineInjected = "true";
            cardEl.append(tagsWrap);
          }
          for (const tag of removed) {
            const delTag = document.createElement("del");
            delTag.className = "codex-redline-del codex-redline-tag";
            delTag.dataset.codexRedlineInjected = "true";
            delTag.textContent = String(tag);
            tagsWrap.append(delTag);
            applied += 1;
          }
          for (const tag of added) {
            const insTag = document.createElement("ins");
            insTag.className = "codex-redline-ins codex-redline-tag";
            insTag.dataset.codexRedlineInjected = "true";
            insTag.textContent = String(tag);
            tagsWrap.append(insTag);
            applied += 1;
          }
        }
      }

      if (skill.bodyBefore || skill.bodyAfter) {
        const bodyTarget = cardEl.querySelector(".build-card-body p, .build-card-body");
        if (bodyTarget) {
          const html = renderInlineDiffHtml(skill.bodyBefore, skill.bodyAfter || bodyTarget.textContent || "");
          if (html) {
            snapshotAndPatchHtml(bodyTarget, html);
            applied += 1;
          }
        }
      }
    }

    const delCount = container.querySelectorAll("del.codex-redline-del").length;
    const insCount = container.querySelectorAll("ins.codex-redline-ins").length;
    const active = (delCount + insCount) > 0;
    if (active) {
      container.dataset.codexRedlineActive = "true";
      container.classList.add("codex-redline-active");
    }
    return { applied, active, delCount, insCount };
  }

  function studioApiUrl(path) {
    const origin = document.documentElement?.dataset?.studioOrigin || "";
    try {
      return origin ? new URL(path, origin).href : path;
    } catch {
      return path;
    }
  }

  function resolveFocusDossierCoords(state) {
    const spec = state?.spec || {};
    const st = typeof spec.getState === "function" ? spec.getState() : null;
    let dossierId = st?.dossierId || st?.dossier?.dossier_id || spec.dossierId || "";
    let branchId = st?.branchId || st?.dossier?.branchId || spec.branchId || "main";
    if (!dossierId && typeof spec.objectKey === "string" && spec.objectKey.startsWith("dossier:")) {
      const segs = spec.objectKey.split(":");
      dossierId = segs[1] || "";
      if (segs[2]) branchId = segs[2];
    }
    if (!dossierId) {
      const sp = getSearchParams(spec.url || spec.fullUrl || window.location.search);
      dossierId = sp.get("dossier") || sp.get("dossierId") || "";
      branchId = sp.get("branch") || sp.get("branchId") || branchId || "main";
    }
    return {
      dossierId: String(dossierId || "").trim(),
      branchId: String(branchId || "main").trim() || "main",
      dossier: st?.dossier || null,
    };
  }

  async function fetchJsonSafe(url, signal) {
    if (typeof window.fetch !== "function") return null;
    const resp = await window.fetch(url, signal ? { signal } : undefined);
    if (!resp?.ok) return null;
    return resp.json().catch(() => null);
  }

  async function fetchFallbackRedlineData(state, signal) {
    const { dossierId, branchId, dossier: inMemDossier } = resolveFocusDossierCoords(state);
    if (!dossierId || typeof window.fetch !== "function") return null;

    let dossier = inMemDossier;
    if (!dossier) {
      const q = new URLSearchParams({ dossierId, branchId }).toString();
      dossier = await fetchJsonSafe(studioApiUrl(`/api/studio/dossier?${q}`), signal);
      if (signal?.aborted) return null;
    }

    // 优先路径 1：同档案存在 ≥ 2 个版本时，按 active_version_id -> parent_version_id（或次新版本）比对上一修订与当前修订
    const versions = Array.isArray(dossier?.versions) ? dossier.versions : [];
    const activeVer = dossier?.active_version_id
      ? versions.find(v => v?.version_id === dossier.active_version_id)
      : versions[0];
    const prevVersionId = activeVer?.parent_version_id
      || (versions.length >= 2 ? versions[1]?.version_id : null);
    if (prevVersionId) {
      const qVer = new URLSearchParams({
        dossierId,
        branchId,
        versionId: String(prevVersionId),
      }).toString();
      const prevVersion = await fetchJsonSafe(studioApiUrl(`/api/studio/version?${qVer}`), signal);
      if (signal?.aborted) return null;
      if (prevVersion && typeof prevVersion === "object") {
        const sections = diffTextDocumentsToSections(
          prevVersion.formal_markdown || "",
          dossier.formal_markdown || "",
        );
        const skills = diffStructuredDraftSkills(
          prevVersion.structured_draft || null,
          dossier.structured_draft || null,
        );
        if (sections.length || skills.length) {
          return { sections, skills, source: "previous-revision" };
        }
      }
    }

    // 优先路径 2：对照酒馆/官方基线（直接消费 /api/studio/diff 原生字段 installedContent/editingContent/unifiedDiff）
    const qDiff = new URLSearchParams({ dossierId, branchId }).toString();
    const diffData = await fetchJsonSafe(studioApiUrl(`/api/studio/diff?${qDiff}`), signal);
    if (signal?.aborted) return null;
    if (diffData && typeof diffData === "object") {
      const normalized = normalizeRedlinePayload(diffData, state?.lastChangeSummary || null);
      if (normalized) return { ...normalized, source: "tavern-diff" };
    }
    return null;
  }

  function hasRedlineCapability(summary, spec) {
    if (!summary || typeof summary !== "object") return false;
    const inlineCandidate = spec?.redlineData
      || summary.redline
      || summary.diffSummary
      || (Array.isArray(summary.diffLines) && summary.diffLines.length ? summary : null)
      || (typeof summary.diffText === "string" && summary.diffText.trim() ? summary : null)
      || (typeof summary.unifiedDiff === "string" && summary.unifiedDiff.trim() ? summary : null);
    if (inlineCandidate && normalizeRedlinePayload(inlineCandidate, summary)) {
      return true;
    }
    // 诚实隐藏原则：已加载的初版 #1（无上一版本且无酒馆基线正文差异）直接隐藏开关，绝不做假开关
    const st = typeof spec?.getState === "function" ? spec.getState() : null;
    if (st?.dossier) {
      const versions = Array.isArray(st.dossier.versions) ? st.dossier.versions : [];
      const tavernStatus = st.dossier.tavernStatus || {};
      const hasPrevVersion = versions.length >= 2;
      const hasTavernDiff = Boolean(tavernStatus.canCompare && tavernStatus.state === "editing" && tavernStatus.reason === "different");
      if (!hasPrevVersion && !hasTavernDiff) {
        return false;
      }
      return true;
    }
    return Boolean(
      summary.hasBaseline
      || summary.previousRevision
      || summary.baseRevision
      || typeof spec?.fetchRedlineData === "function",
    );
  }

  function updateFocusRedlineToggleUi(state, result = null) {
    const toggleBtn = state?.parts?.changeWrap?.querySelector("[data-focus-redline-toggle]");
    if (!toggleBtn) return;
    const active = Boolean(state.redlineEnabled);
    toggleBtn.setAttribute("aria-checked", String(active));
    toggleBtn.setAttribute("aria-pressed", String(active));
    toggleBtn.classList.toggle("is-active", active);

    let statsEl = toggleBtn.querySelector("[data-focus-redline-stats]");
    if (!active || !result) {
      delete toggleBtn.dataset.delCount;
      delete toggleBtn.dataset.insCount;
      if (statsEl) {
        statsEl.textContent = "";
        statsEl.hidden = true;
      }
      return;
    }
    const delCount = Number(result.delCount || 0);
    const insCount = Number(result.insCount || 0);
    toggleBtn.dataset.delCount = String(delCount);
    toggleBtn.dataset.insCount = String(insCount);
    if (!statsEl) {
      statsEl = document.createElement("span");
      statsEl.className = "codex-focus-redline-stats";
      statsEl.dataset.focusRedlineStats = "true";
      statsEl.setAttribute("aria-live", "polite");
      toggleBtn.append(statsEl);
    }
    if (delCount > 0 || insCount > 0) {
      const parts = [];
      if (delCount > 0) parts.push(`-${delCount}`);
      if (insCount > 0) parts.push(`+${insCount}`);
      statsEl.textContent = parts.join(" / ");
      statsEl.hidden = false;
    } else {
      statsEl.textContent = "";
      statsEl.hidden = true;
    }
  }

  function hideFocusRedlineToggle(state) {
    const toggleBtn = state?.parts?.changeWrap?.querySelector("[data-focus-redline-toggle]");
    if (toggleBtn) {
      toggleBtn.hidden = true;
      toggleBtn.setAttribute("aria-checked", "false");
      toggleBtn.setAttribute("aria-pressed", "false");
      toggleBtn.classList.remove("is-active");
    }
    if (state) {
      state.redlineEnabled = false;
      state.redlineUnavailable = true;
    }
  }

  async function resolveAndCacheFocusRedline(state, { allowFetch = true } = {}) {
    if (!state) return null;
    if (state.redlineUnavailable) return null;
    let data = state.cachedRedlineData
      || state.spec?.redlineData
      || state.lastChangeSummary?.redline
      || state.lastChangeSummary?.diffSummary
      || state.lastChangeSummary;
    let normalized = normalizeRedlinePayload(data, state.lastChangeSummary);
    if (normalized) {
      state.cachedRedlineData = normalized;
      return normalized;
    }
    if (!allowFetch) return null;

    const sig = state.controller?.signal;
    if (typeof state.spec?.fetchRedlineData === "function") {
      try {
        const fetched = await state.spec.fetchRedlineData(buildFocusContext(state));
        if (sig?.aborted) return null;
        normalized = normalizeRedlinePayload(fetched, state.lastChangeSummary);
        if (normalized) {
          state.cachedRedlineData = normalized;
          return normalized;
        }
      } catch (err) {
        console.warn("[CodexFocusFrame] fetchRedlineData failed:", err);
      }
    }

    try {
      const fallback = await fetchFallbackRedlineData(state, sig);
      if (sig?.aborted) return null;
      normalized = normalizeRedlinePayload(fallback, state.lastChangeSummary);
      if (normalized) {
        state.cachedRedlineData = normalized;
        return normalized;
      }
    } catch (err) {
      console.warn("[CodexFocusFrame] fallback redline fetch failed:", err);
    }
    return null;
  }

  function applyRedlineSafely(state, normalized) {
    if (!state?.parts?.body) return { applied: 0, active: false, delCount: 0, insCount: 0 };
    state.applyingRedline = true;
    try {
      return applyInlineRedline(state.parts.body, normalized, true);
    } finally {
      state.applyingRedline = false;
    }
  }

  async function applyOrLoadFocusRedline(state, enabled) {
    if (!state?.parts?.body) return { applied: 0, active: false, delCount: 0, insCount: 0 };
    state.redlineEnabled = Boolean(enabled);
    const toggleBtn = state.parts.changeWrap?.querySelector("[data-focus-redline-toggle]");
    updateFocusRedlineToggleUi(state, null);

    if (!state.redlineEnabled) {
      state.applyingRedline = true;
      try {
        clearInlineRedline(state.parts.body);
      } finally {
        state.applyingRedline = false;
      }
      return { applied: 0, active: false, delCount: 0, insCount: 0 };
    }

    // 同步快速路径：已有内联或缓存差异时立即原位注入（零微任务延迟）
    const syncCandidate = state.cachedRedlineData
      || state.spec?.redlineData
      || state.lastChangeSummary?.redline
      || state.lastChangeSummary?.diffSummary
      || state.lastChangeSummary;
    let normalized = normalizeRedlinePayload(syncCandidate, state.lastChangeSummary);

    if (!normalized) {
      if (toggleBtn) toggleBtn.dataset.loading = "true";
      try {
        normalized = await resolveAndCacheFocusRedline(state, { allowFetch: true });
      } finally {
        if (toggleBtn) delete toggleBtn.dataset.loading;
      }
      if (state.controller?.signal?.aborted || !state.redlineEnabled) {
        return { applied: 0, active: false, delCount: 0, insCount: 0 };
      }
    }

    if (!normalized) {
      // 诚实隐藏：确实没有任何可展示的正文/技能差异，隐藏假开关
      hideFocusRedlineToggle(state);
      return { applied: 0, active: false, delCount: 0, insCount: 0 };
    }

    state.cachedRedlineData = normalized;
    const res = applyRedlineSafely(state, normalized);
    updateFocusRedlineToggleUi(state, res);
    return res;
  }

  function probeFocusRedlineAvailability(state) {
    if (!state || state.redlineProbed || state.redlineUnavailable) return;
    const toggleBtn = state.parts?.changeWrap?.querySelector("[data-focus-redline-toggle]");
    if (!toggleBtn || toggleBtn.hidden) return;
    const inlineCandidate = state.cachedRedlineData
      || state.spec?.redlineData
      || state.lastChangeSummary?.redline
      || state.lastChangeSummary?.diffSummary
      || state.lastChangeSummary;
    if (normalizeRedlinePayload(inlineCandidate, state.lastChangeSummary)) {
      state.redlineProbed = true;
      return;
    }
    const { dossierId } = resolveFocusDossierCoords(state);
    if (!dossierId || typeof window.fetch !== "function") return;
    state.redlineProbed = true;
    resolveAndCacheFocusRedline(state, { allowFetch: true }).then(normalized => {
      if (state.controller?.signal?.aborted) return;
      if (!normalized) {
        hideFocusRedlineToggle(state);
      } else if (state.redlineEnabled && state.parts?.body) {
        const res = applyRedlineSafely(state, normalized);
        updateFocusRedlineToggleUi(state, res);
      }
    }).catch(() => { /* 静默降级 */ });
  }

  function jumpToFocusAnchor(state, anchor) {
    if (!state || !anchor) return;
    const tabs = Array.isArray(state.spec?.tabs) ? state.spec.tabs.filter(Boolean) : [];
    const targetTabId = resolveAnchorTabId(anchor.tab, tabs);

    const locateAndPulse = () => {
      const targetEl = findFocusTargetElement(state.parts.body, anchor.target || anchor.label);
      if (!targetEl) return false;
      const reduced = isReducedMotion();
      try {
        targetEl.scrollIntoView({ block: "center", behavior: reduced ? "instant" : "smooth" });
      } catch { /* ignore */ }
      triggerSinglePulseHighlight(targetEl);
      return true;
    };

    if (targetTabId && targetTabId !== state.activeTab) {
      const tabBtn = state.parts.tabs.querySelector(`.codex-focus-tab[data-tab-id="${cssEscape(targetTabId)}"]`);
      if (tabBtn) {
        tabBtn.click();
        nextFrame(() => {
          if (!locateAndPulse()) {
            window.setTimeout(() => { locateAndPulse(); }, 180);
          }
        });
        return;
      }
    }
    locateAndPulse();
  }

  function renderFocusChangeBar(state, signal) {
    const wrap = state.parts.changeWrap;
    const summary = state.lastChangeSummary;
    const spec = state.spec || {};
    wrap.replaceChildren();
    if (!summary || typeof summary !== "object") {
      wrap.hidden = true;
      return;
    }
    const rawText = String(summary.summary || summary.text || summary.headline || "").trim();
    const cleanedText = stripDuplicateUpdatePrefix(rawText);
    const anchors = collectAnchorSpecs(summary);
    const targets = [...collectChangeTargets(summary)];
    const fallbackText = targets.length
      ? `已更新 ${targets.slice(0, 3).join("、")}${targets.length > 3 ? ` 等 ${targets.length} 处` : ""}`
      : "";
    const summaryText = cleanedText || fallbackText;
    const canRedline = hasRedlineCapability(summary, spec);

    if (!summaryText && !anchors.length && !canRedline) {
      wrap.hidden = true;
      return;
    }

    wrap.hidden = false;
    const strip = document.createElement("div");
    strip.className = "codex-focus-change-strip codex-focus-change-bar";
    strip.dataset.focusChangeStrip = "true";

    const mainRow = document.createElement("div");
    mainRow.className = "codex-focus-change-main";

    if (summaryText) {
      const copy = document.createElement("span");
      copy.className = "codex-focus-change-summary";
      copy.innerHTML = `<strong>本轮更新：</strong>${esc(summaryText)}`;
      mainRow.append(copy);
    }

    if (anchors.length) {
      const anchorList = document.createElement("div");
      anchorList.className = "codex-focus-anchors";
      anchorList.setAttribute("role", "group");
      anchorList.setAttribute("aria-label", "本轮改动定位");
      for (const anchor of anchors) {
        const pill = document.createElement("button");
        pill.type = "button";
        pill.className = "codex-focus-anchor-pill";
        pill.dataset.focusAnchor = anchor.target;
        if (anchor.tab) pill.dataset.focusAnchorTab = anchor.tab;
        pill.title = `定位到：${anchor.label}`;
        pill.innerHTML = `<span class="codex-focus-anchor-dot" aria-hidden="true">✦</span><span>${esc(anchor.label)}</span>`;
        pill.addEventListener("click", () => jumpToFocusAnchor(state, anchor), { signal });
        anchorList.append(pill);
      }
      mainRow.append(anchorList);
    }

    strip.append(mainRow);

    if (canRedline) {
      const toggleBtn = document.createElement("button");
      toggleBtn.type = "button";
      toggleBtn.className = "codex-focus-redline-toggle";
      toggleBtn.dataset.focusRedlineToggle = "true";
      toggleBtn.setAttribute("role", "switch");
      toggleBtn.setAttribute("aria-checked", String(Boolean(state.redlineEnabled)));
      toggleBtn.setAttribute("aria-pressed", String(Boolean(state.redlineEnabled)));
      if (state.redlineEnabled) toggleBtn.classList.add("is-active");
      toggleBtn.title = "在正文与技能卡原地显隐上一修订笔迹";
      toggleBtn.innerHTML = '<span class="codex-focus-redline-switch-track" aria-hidden="true"><span class="codex-focus-redline-switch-thumb"></span></span><span>原位笔迹</span>';
      toggleBtn.addEventListener("click", () => {
        applyOrLoadFocusRedline(state, !state.redlineEnabled);
      }, { signal });
      strip.append(toggleBtn);
    }

    wrap.append(strip);
    if (canRedline) {
      probeFocusRedlineAvailability(state);
    }
  }

  /* -------------------------------------------------------------------
     4.3 顶栏滚过首屏名片淡入 + 1.5px 细金阅读进度丝（纯 transform 零重排）
     ------------------------------------------------------------------- */
  const FOCUS_ALWAYS_SHOW_TITLE_TABS = new Set([
    "combat",
    "build",
    "raw",
    "source",
    "evolution",
    "versions",
    "lineage",
    "flow",
    "graph",
  ]);

  function detectFocusHeroTitleElement(state) {
    if (!state?.parts?.body) return null;
    if (state.spec?.hasHeroTitle === false) return null;
    const candidates = state.parts.body.querySelectorAll(FOCUS_HERO_TITLE_SELECTOR);
    for (const el of candidates) {
      if (el.hidden || el.closest?.("[hidden]")) continue;
      return el;
    }
    return null;
  }

  function syncFocusScrollChrome(state) {
    if (!state?.parts?.root?.isConnected) return;
    const { parts, spec } = state;
    const scrollEl = parts.scroll;
    const scrollTop = Math.max(0, Number(scrollEl.scrollTop || 0));
    const maxScroll = Math.max(0, Number(scrollEl.scrollHeight || 0) - Number(scrollEl.clientHeight || 0));
    const activeTabKey = String(state.activeTab || "").toLowerCase();
    parts.root.dataset.activeTab = activeTabKey;

    // 1. 1.5px 细金阅读进度丝（纯 transform: scaleX，零重排）
    if (parts.progress) {
      const ratio = maxScroll > 0 ? Math.max(0, Math.min(1, scrollTop / maxScroll)) : 0;
      parts.progress.style.transform = `scaleX(${ratio.toFixed(4)})`;
      parts.progress.classList.toggle("is-active", scrollTop > 4 && maxScroll > 0);
    }

    // 2. 顶栏对象名淡入逻辑：战斗构筑/原始条目/演化等无首屏大名片页签（或正文无可见名片时）始终清晰展示对象名
    const forceShowTitle = FOCUS_ALWAYS_SHOW_TITLE_TABS.has(activeTabKey);
    const heroEl = forceShowTitle ? null : detectFocusHeroTitleElement(state);
    const hasHero = !forceShowTitle && spec.hasHeroTitle !== false && Boolean(heroEl);

    if (!hasHero) {
      parts.title.removeAttribute("data-hero-deferred");
      parts.title.classList.add("is-revealed");
    } else {
      parts.title.dataset.heroDeferred = "true";
      let passedHero = false;
      if (heroEl && typeof heroEl.getBoundingClientRect === "function" && typeof parts.bar?.getBoundingClientRect === "function") {
        const heroRect = heroEl.getBoundingClientRect();
        const barRect = parts.bar.getBoundingClientRect();
        if (heroRect.height > 0 && barRect.height > 0) {
          passedHero = heroRect.bottom <= barRect.bottom + 4;
        } else {
          passedHero = scrollTop >= 48;
        }
      } else {
        passedHero = scrollTop >= 48;
      }
      parts.title.classList.toggle("is-revealed", passedHero);
    }

    parts.bar?.classList.toggle("is-scrolled", scrollTop > 6);
  }

  function buildFocusContext(state) {
    const setOverflowItems = items => {
      state.spec.overflowItems = items;
      focusOverflowCtrl?.setItems(() => {
        const custom = typeof items === "function"
          ? items(buildFocusContext(state))
          : (Array.isArray(items) ? items : []);
        const cleaned = Array.isArray(custom) ? custom.filter(Boolean) : [];
        const appearance = buildAppearanceOverflowItems();
        return cleaned.length ? [...cleaned, { separator: true }, ...appearance] : appearance;
      });
    };
    return {
      frameId: state.id,
      spec: state.spec,
      activeTab: state.activeTab,
      lastManualTabAt: state.lastManualTabAt,
      lastChangeSummary: state.lastChangeSummary,
      signal: state.controller.signal,
      scrollHost: state.parts.scroll,
      bodyHost: state.parts.body,
      setTitle(nextTitle, nextVersion) {
        if (nextTitle !== undefined) {
          state.spec.title = String(nextTitle);
          state.parts.title.textContent = state.spec.title;
        }
        if (nextVersion !== undefined) {
          state.spec.version = String(nextVersion);
          state.parts.version.textContent = state.spec.version;
          state.parts.version.hidden = !state.spec.version;
        }
      },
      setVersion(nextVersion) {
        state.spec.version = String(nextVersion || "");
        state.parts.version.textContent = state.spec.version;
        state.parts.version.hidden = !state.spec.version;
      },
      setLastChangeSummary(nextSummary) {
        state.lastChangeSummary = nextSummary && typeof nextSummary === "object" ? nextSummary : null;
        state.spec.lastChangeSummary = state.lastChangeSummary;
        state.spec.justUpdated = Boolean(state.lastChangeSummary?.summary);
        state.cachedRedlineData = null;
        state.redlineProbed = false;
        state.redlineUnavailable = false;
        renderFocusChangeBar(state, state.controller.signal);
      },
      invalidateRedline() {
        state.cachedRedlineData = null;
        state.redlineProbed = false;
        state.redlineUnavailable = false;
      },
      setHealthPill(pill) {
        state.spec.healthPill = pill;
        const fresh = state.parts.healthBtn.cloneNode(false);
        state.parts.healthBtn.replaceWith(fresh);
        state.parts.healthBtn = fresh;
        renderHealthPill(state.parts.healthBtn, pill, state.controller.signal);
      },
      setOverflowItems,
      setMoreItems: setOverflowItems,
      setTab(tabId) {
        const btn = state.parts.tabs.querySelector(`.codex-focus-tab[data-tab-id="${cssEscape(tabId)}"]`);
        btn?.click();
      },
      refresh: patch => CodexFocusFrame.refreshCurrent(patch),
      applyChangeHighlight: summary => applyChangeHighlight(state.parts.body, summary ?? state.lastChangeSummary),
      applyInlineRedline: (data, enabled = true) => applyInlineRedline(state.parts.body, data, enabled),
      clearInlineRedline: () => clearInlineRedline(state.parts.body),
      syncScrollChrome: () => syncFocusScrollChrome(state),
    };
  }

  function renderFocusInner(state, { restoreScroll = false } = {}) {
    const { spec, parts } = state;
    closeActiveOverflow();
    if (focusOverflowCtrl) {
      focusOverflowCtrl.destroy();
      focusOverflowCtrl = null;
    }

    if (state.controller && !state.controller.signal.aborted) {
      state.controller.abort();
    }
    state.controller = new AbortController();
    const { signal } = state.controller;

    // 1. 44px 极薄聚焦顶条（首屏有独立大名片时不重复写两遍大号名字）
    const resolvedFocusIcon = resolveKindIcon(spec);
    if (resolvedFocusIcon) {
      parts.icon.innerHTML = renderIcon(resolvedFocusIcon, 15);
      parts.icon.dataset.kindIcon = resolvedFocusIcon;
      parts.icon.hidden = false;
    } else {
      parts.icon.innerHTML = "";
      delete parts.icon.dataset.kindIcon;
      parts.icon.hidden = true;
    }

    parts.title.textContent = String(spec.title || "编辑聚焦");

    if (spec.version) {
      parts.version.textContent = String(spec.version);
      parts.version.hidden = false;
    } else {
      parts.version.textContent = "";
      parts.version.hidden = true;
    }

    const freshHealth = parts.healthBtn.cloneNode(false);
    parts.healthBtn.replaceWith(freshHealth);
    parts.healthBtn = freshHealth;
    renderHealthPill(parts.healthBtn, spec.healthPill, signal);

    const fullHref = stripFocusParam(spec.fullUrl || spec.url || window.location.href);
    parts.expandBtn.href = fullHref;
    const freshExpand = parts.expandBtn.cloneNode(true);
    parts.expandBtn.replaceWith(freshExpand);
    parts.expandBtn = freshExpand;
    parts.expandBtn.addEventListener("click", ev => {
      if (typeof spec.onExpandFullView === "function") {
        ev.preventDefault();
        spec.onExpandFullView(fullHref, buildFocusContext(state));
      }
    }, { signal });

    focusOverflowCtrl = mountOverflowMenu(parts.overflowBtn, () => {
      const custom = typeof spec.overflowItems === "function"
        ? spec.overflowItems(buildFocusContext(state))
        : (Array.isArray(spec.overflowItems) ? spec.overflowItems : []);
      const cleaned = Array.isArray(custom) ? custom.filter(Boolean) : [];
      const appearance = buildAppearanceOverflowItems();
      return cleaned.length ? [...cleaned, { separator: true }, ...appearance] : appearance;
    }, {
      signal,
      autoHide: false,
      ariaLabel: `${spec.title || "当前档案"} 聚焦操作`,
    });

    // 2. 按需活页书签条（单对象 0 像素隐藏）
    renderFocusBookmarks(state);

    // 3. 34px 紧凑视图条（保持原词四签：人物设定 / 战斗构筑 / 原始条目 / 版本与演化）
    const tabs = Array.isArray(spec.tabs) ? spec.tabs.filter(Boolean) : [];
    const changedTabId = resolveChangedTabId(state.lastChangeSummary, tabs);
    const withinManualGrace = (Date.now() - (state.lastManualTabAt || 0)) < 5000;

    if (!state.activeTab && tabs.length) {
      state.activeTab = spec.activeTab || changedTabId || tabs[0].id;
    } else if (changedTabId && changedTabId !== state.activeTab && spec.autoFocusChangedTab !== false) {
      if (withinManualGrace) {
        state.freshDotTabs.add(changedTabId);
      } else {
        state.activeTab = changedTabId;
        state.freshDotTabs.delete(changedTabId);
      }
    }
    if (tabs.length && !tabs.some(t => t.id === state.activeTab)) {
      state.activeTab = tabs[0].id;
    }

    parts.tabs.replaceChildren();
    if (tabs.length) {
      parts.tabs.hidden = false;
      for (const tab of tabs) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "codex-focus-tab";
        btn.setAttribute("role", "tab");
        btn.dataset.tabId = String(tab.id);
        btn.setAttribute("aria-selected", String(tab.id === state.activeTab));
        if (tab.disabled) btn.disabled = true;
        if (state.freshDotTabs.has(tab.id) || tab.dot) btn.classList.add("has-fresh-update");
        btn.innerHTML = `${tab.icon ? renderIcon(tab.icon, 13) : ""}<span>${esc(tab.label || tab.id)}</span>`;
        btn.addEventListener("click", () => {
          if (tab.disabled || state.activeTab === tab.id) return;
          state.activeTab = tab.id;
          state.lastManualTabAt = Date.now();
          state.freshDotTabs.delete(tab.id);
          state.scrollTop = 0;
          for (const sib of parts.tabs.querySelectorAll(".codex-focus-tab")) {
            sib.setAttribute("aria-selected", String(sib.dataset.tabId === String(tab.id)));
          }
          btn.classList.remove("has-fresh-update");
          parts.scroll.scrollTop = 0;
          if (typeof spec.onTabChange === "function") {
            spec.onTabChange(tab.id, buildFocusContext(state));
            applyChangeHighlight(parts.body, state.lastChangeSummary);
            if (state.redlineEnabled) applyOrLoadFocusRedline(state, true);
            syncFocusScrollChrome(state);
          } else {
            renderFocusBody(state);
          }
        }, { signal });
        parts.tabs.append(btn);
      }
    } else {
      parts.tabs.hidden = true;
    }

    // 4. 本轮更新细金锚点条 + 原位修订笔迹开关 + 正片结果画布
    renderFocusChangeBar(state, signal);
    renderFocusBody(state);

    // 5. 绑定滚动进度丝与首屏淡入监听（全绑定 signal 防泄漏）
    const onScrollOrResize = () => {
      syncFocusScrollChrome(state);
    };
    parts.scroll.addEventListener("scroll", onScrollOrResize, { signal, passive: true });

    // 监听异步渲染插入的首屏名片节点（如角色名片异步载入后同步顶栏，并在开启原位笔迹时自动补挂）
    if (typeof MutationObserver === "function") {
      const mo = new MutationObserver(() => {
        if (state.applyingRedline) return;
        syncFocusScrollChrome(state);
        if (
          state.redlineEnabled
          && state.cachedRedlineData
          && !parts.body.dataset.codexRedlineActive
          && !parts.body.querySelector(":scope > p.quiet[role='status']")
        ) {
          const res = applyRedlineSafely(state, state.cachedRedlineData);
          updateFocusRedlineToggleUi(state, res);
        }
      });
      try {
        mo.observe(parts.body, { childList: true, subtree: true });
        signal.addEventListener("abort", () => mo.disconnect(), { once: true });
      } catch { /* ignore */ }
    }

    // 6. 恢复滚动位并同步聚焦镜滚动容器的悬浮胶囊右对齐基准
    const targetScroll = restoreScroll ? (state.scrollTop || 0) : 0;
    parts.scroll.scrollTop = targetScroll;
    const syncFocusFloat = () => {
      if (parts.scroll?.isConnected) {
        syncShellFloatInset(parts.scroll, document.documentElement, { focusMode: true });
        syncFocusScrollChrome(state);
      }
    };
    window.addEventListener("resize", syncFocusFloat, { signal, passive: true });
    nextFrame(() => {
      if (restoreScroll && targetScroll > 0 && parts.scroll.isConnected) {
        parts.scroll.scrollTop = targetScroll;
      }
      syncFocusFloat();
    });
  }

  function renderFocusBody(state) {
    const { spec, parts } = state;
    const ctx = buildFocusContext(state);
    clearInlineRedline(parts.body);
    parts.body.replaceChildren();
    const activeTabDef = Array.isArray(spec.tabs)
      ? spec.tabs.find(t => t.id === state.activeTab)
      : null;
    if (typeof activeTabDef?.render === "function") {
      activeTabDef.render(parts.body, ctx);
    } else if (typeof spec.render === "function") {
      spec.render(parts.body, ctx);
    } else if (typeof spec.html === "string") {
      parts.body.innerHTML = spec.html;
    }
    applyChangeHighlight(parts.body, state.lastChangeSummary, { scrollIntoView: !state.hasScrolledOnce });
    if (state.redlineEnabled) {
      applyOrLoadFocusRedline(state, true);
    }
    syncFocusScrollChrome(state);
    state.hasScrolledOnce = true;
  }

  function mountFocusFrame(spec, options = {}) {
    if (!spec || typeof spec !== "object") return null;
    // 若宽小窗仍处于开启态，先干净收起，避免双壳重叠
    if (CodexSheet.isOpen()) {
      CodexSheet.close({ restoreUrl: false, force: true });
    }
    if (focusState) {
      unmountFocusFrame({ keepFocusClass: true });
    }

    document.documentElement.classList.add("codex-focus-mode");
    const host = options.host || document.getElementById("studio-main") || document.body;

    const frameEl = document.createElement("section");
    frameEl.className = "codex-focus-frame";
    frameEl.dataset.codexFocusFrame = "true";
    frameEl.setAttribute("aria-label", String(spec.title || "编辑聚焦视图"));
    frameEl.innerHTML = `
      <header class="codex-focus-bar" data-focus-bar>
        <div class="codex-focus-bar-left">
          <span class="codex-focus-icon" data-focus-icon hidden></span>
          <h1 class="codex-focus-title" data-focus-title></h1>
          <span class="codex-focus-version" data-focus-version hidden></span>
          <button type="button" class="codex-health-pill" data-focus-health hidden></button>
        </div>
        <div class="codex-focus-bar-right">
          <a class="codex-shell-btn codex-focus-expand" data-focus-expand target="_blank" rel="noopener" title="展开完整视图" aria-label="展开完整视图">
            ${renderIcon("external", 14)}<span class="codex-expand-label">完整视图</span>
          </a>
          <button type="button" class="codex-shell-btn codex-shell-btn--icon codex-overflow-btn codex-focus-overflow-btn" data-focus-overflow title="更多操作" aria-label="更多操作">
            ${renderIcon("more", 15)}
          </button>
        </div>
        <span class="codex-focus-progress" data-focus-progress aria-hidden="true"></span>
      </header>
      <nav class="codex-focus-bookmarks" data-focus-bookmarks aria-label="本次聚焦活页书签" hidden></nav>
      <nav class="codex-focus-tabs" data-focus-tabs role="tablist" aria-label="对象视图" hidden></nav>
      <div class="codex-focus-scroll" data-focus-scroll data-codex-scroll-host="true">
        <div class="codex-focus-change-wrap" data-focus-change-wrap hidden></div>
        <div class="codex-focus-body" data-focus-body></div>
      </div>
    `;

    host.replaceChildren(frameEl);
    if (host.hasAttribute?.("aria-busy")) host.setAttribute("aria-busy", "false");

    const parts = {
      root: frameEl,
      bar: frameEl.querySelector("[data-focus-bar]"),
      progress: frameEl.querySelector("[data-focus-progress]"),
      icon: frameEl.querySelector("[data-focus-icon]"),
      title: frameEl.querySelector("[data-focus-title]"),
      version: frameEl.querySelector("[data-focus-version]"),
      healthBtn: frameEl.querySelector("[data-focus-health]"),
      expandBtn: frameEl.querySelector("[data-focus-expand]"),
      overflowBtn: frameEl.querySelector("[data-focus-overflow]"),
      bookmarks: frameEl.querySelector("[data-focus-bookmarks]"),
      tabs: frameEl.querySelector("[data-focus-tabs]"),
      scroll: frameEl.querySelector("[data-focus-scroll]"),
      changeWrap: frameEl.querySelector("[data-focus-change-wrap]"),
      body: frameEl.querySelector("[data-focus-body]"),
    };

    const bookmarkKey = deriveBookmarkKey({
      key: spec.bookmarkKey,
      kind: spec.kind,
      title: spec.title,
      url: spec.url || spec.fullUrl || window.location.href,
    });

    focusState = {
      id: `focus_${++focusFrameSeq}`,
      spec: { ...spec },
      bookmarkKey,
      activeTab: spec.activeTab || null,
      lastManualTabAt: 0,
      lastChangeSummary: spec.lastChangeSummary || null,
      redlineEnabled: false,
      cachedRedlineData: null,
      redlineProbed: false,
      redlineUnavailable: false,
      applyingRedline: false,
      freshDotTabs: new Set(),
      scrollTop: 0,
      hasScrolledOnce: false,
      controller: new AbortController(),
      parts,
    };

    if (spec.recordBookmark !== false && bookmarkKey) {
      recordBookmark({
        key: bookmarkKey,
        kind: spec.kind || "",
        title: spec.title || "编辑聚焦",
        url: spec.url || spec.fullUrl || window.location.href,
        tab: spec.activeTab || "",
        updated: Date.now(),
        hasRecentChange: Boolean(spec.justUpdated || spec.lastChangeSummary),
      });
    }

    renderFocusInner(focusState, { restoreScroll: false });
    return currentFocusFrame();
  }

  function unmountFocusFrame(options = {}) {
    if (!focusState) {
      if (!options.keepFocusClass) document.documentElement.classList.remove("codex-focus-mode");
      return false;
    }
    const prev = focusState;
    focusState = null;
    closeActiveOverflow();
    if (focusOverflowCtrl) {
      focusOverflowCtrl.destroy();
      focusOverflowCtrl = null;
    }
    if (prev.parts?.body) {
      clearInlineRedline(prev.parts.body);
    }
    if (prev.controller && !prev.controller.signal.aborted) {
      prev.controller.abort();
    }
    try {
      prev.spec?.onUnmount?.(prev);
    } catch (err) {
      console.error("[CodexFocusFrame] onUnmount failed:", err);
    }
    prev.parts?.root?.remove();
    clearShellFloatInset(document.documentElement);
    if (!options.keepFocusClass) {
      document.documentElement.classList.remove("codex-focus-mode");
    }
    return true;
  }

  function refreshCurrentFocusFrame(patchOrSpec) {
    if (!focusState || !focusState.parts.root.isConnected) return false;
    focusState.scrollTop = focusState.parts.scroll.scrollTop || 0;
    const isSyncCall = Boolean(patchOrSpec && typeof patchOrSpec === "object" && typeof patchOrSpec.canCommit === "function");
    if (isSyncCall) {
      if (typeof focusState.spec.onRefresh === "function") {
        return focusState.spec.onRefresh(buildFocusContext(focusState), patchOrSpec);
      }
      return "fallback";
    }
    if (patchOrSpec && typeof patchOrSpec === "object") {
      focusState.spec = { ...focusState.spec, ...patchOrSpec };
      if ("lastChangeSummary" in patchOrSpec) {
        focusState.lastChangeSummary = patchOrSpec.lastChangeSummary || null;
        focusState.cachedRedlineData = null;
        focusState.redlineProbed = false;
        focusState.redlineUnavailable = false;
      }
      if ("redlineData" in patchOrSpec) {
        focusState.cachedRedlineData = patchOrSpec.redlineData || null;
        focusState.redlineProbed = false;
        focusState.redlineUnavailable = false;
      }
      if (patchOrSpec.activeTab && (Date.now() - focusState.lastManualTabAt) >= 5000) {
        focusState.activeTab = patchOrSpec.activeTab;
      }
    }
    if (typeof focusState.spec.onRefresh === "function" && !patchOrSpec) {
      const handled = focusState.spec.onRefresh(buildFocusContext(focusState));
      if (handled === true) return true;
    }
    renderFocusInner(focusState, { restoreScroll: true });
    return true;
  }

  function isFocusDirty() {
    if (!focusState || !focusState.parts.root.isConnected) return false;
    if (typeof focusState.spec.isDirty === "function" && focusState.spec.isDirty()) return true;
    return isElementDirty(focusState.parts.root);
  }

  function currentFocusFrame() {
    if (!focusState || !focusState.parts.root.isConnected) return null;
    return {
      id: focusState.id,
      spec: focusState.spec,
      activeTab: focusState.activeTab,
      lastManualTabAt: focusState.lastManualTabAt,
      lastChangeSummary: focusState.lastChangeSummary,
      redlineEnabled: focusState.redlineEnabled,
      signal: focusState.controller.signal,
      scrollHost: focusState.parts.scroll,
      bodyHost: focusState.parts.body,
    };
  }

  const CodexFocusFrame = Object.freeze({
    isFocusMode,
    mount: mountFocusFrame,
    unmount: unmountFocusFrame,
    isActive: () => Boolean(focusState && focusState.parts.root.isConnected),
    current: currentFocusFrame,
    refreshCurrent: refreshCurrentFocusFrame,
    isDirty: isFocusDirty,
    applyChangeHighlight,
    applyInlineRedline,
    clearInlineRedline,
    normalizeRedlinePayload,
    parseDiffLinesToRedline,
    recordBookmark,
    getBookmarks,
    removeBookmark,
    stripUpdatePrefix: stripDuplicateUpdatePrefix,
    getScrollHost: () => (focusState?.parts?.root?.isConnected ? focusState.parts.scroll : null),
  });

  window.StudioRouter = StudioRouter;
  window.CodexSheet = CodexSheet;
  window.CodexFocusFrame = CodexFocusFrame;
})();
