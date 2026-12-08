/* WO-51 独立仪式动效与双世界交互引擎（零业务侵入、低内存、静止零耗能）。 */
(() => {
  "use strict";

  if (typeof window === "undefined" || typeof document === "undefined") return;
  if (window.__codexMotionMounted) return;
  window.__codexMotionMounted = true;

  const root = document.documentElement;

  const isReduced = () => {
    if (root.dataset.motion === "reduced") return true;
    if (root.dataset.motion === "full") return false;
    return Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
  };
  const isCompactViewport = () => Boolean(window.matchMedia?.("(max-width: 767.98px)")?.matches);
  const isNight = () => root.dataset.theme === "night";
  const isDay = () => !isNight();

  const easeUnfold = t => 1 - Math.pow(1 - t, 3.0);
  const easeCloseFold = t => 1 - Math.pow(1 - t, 2.35);
  const easeBalancedCurtain = t =>
    0.24 * (t * t * (3 - 2 * t)) + 0.76 * (1 - Math.pow(1 - t, 2.05));

  const CODEX_OWN_SELECTOR = [
    ".codex-night-aura",
    ".codex-margin-rail",
    ".codex-nav-pin",
    ".codex-nav-glide",
    ".codex-banner-layer",
    ".codex-card-layer",
    ".codex-dialog-layer",
    ".codex-burst-node",
  ].join(", ");

  function createElFromHtml(html) {
    const tpl = document.createElement("template");
    tpl.innerHTML = html.trim();
    return tpl.content.firstElementChild;
  }

  /* =========================================================================
     1. 全局氛围与侧缘轨装饰（幂等插入 document.body 开头）
     ========================================================================= */
  function mountGlobalDecor() {
    if (!document.body) return;
    const specs = [
      [":scope > .codex-night-aura", "codex-night-aura"],
      [":scope > .codex-margin-rail.left", "codex-margin-rail left"],
      [":scope > .codex-margin-rail.right", "codex-margin-rail right"],
    ];
    const frag = document.createDocumentFragment();
    for (const [selector, className] of specs) {
      if (document.body.querySelector(selector)) continue;
      const el = document.createElement("div");
      el.className = className;
      el.setAttribute("aria-hidden", "true");
      frag.append(el);
    }
    if (frag.childNodes.length) {
      document.body.prepend(frag);
    }
  }

  /* =========================================================================
     2. 光标磁吸导航滑线（#studio-nav / .studio-subnav / .section-tabs）
     ========================================================================= */
  const navControllers = new Set();
  const navRegistry = new WeakMap();

  function getNavItems(container) {
    return [...container.children].filter(
      el => el.nodeType === 1 && el.matches("a, button") && !el.hidden,
    );
  }

  function getActiveNavItem(container) {
    return getNavItems(container).find(el =>
      el.getAttribute("aria-current") === "page"
      || el.getAttribute("aria-current") === "true"
      || el.getAttribute("aria-selected") === "true",
    ) || null;
  }

  function isNavVerticalOrHidden(container, items) {
    if (!container.isConnected) return true;
    const cs = getComputedStyle(container);
    if (cs.display === "none" || cs.visibility === "hidden" || cs.opacity === "0") return true;
    if (cs.flexDirection === "column" || cs.flexDirection === "column-reverse") return true;
    const cRect = container.getBoundingClientRect();
    if (cRect.width < 10 || cRect.height < 10) return true;
    if (container.id === "studio-nav" && items.length >= 2) {
      const r0 = items[0].getBoundingClientRect();
      const r1 = items[1].getBoundingClientRect();
      if (Math.abs(r1.top - r0.top) > Math.max(12, r0.height * 0.6) && Math.abs(r1.left - r0.left) < 24) {
        return true;
      }
    }
    return false;
  }

  function hideBar(bar) {
    if (!bar) return;
    bar.style.opacity = "0";
    bar.style.width = "0px";
  }

  function placeBar(container, bar, item) {
    if (!bar) return;
    if (!item || !item.isConnected || item.hidden) {
      hideBar(bar);
      return;
    }
    const cRect = container.getBoundingClientRect();
    const bRect = item.getBoundingClientRect();
    if (bRect.width < 2 || bRect.height < 2) {
      hideBar(bar);
      return;
    }
    bar.style.opacity = "";
    bar.style.width = `${bRect.width.toFixed(1)}px`;
    bar.style.transform = `translateX(${(bRect.left - cRect.left).toFixed(1)}px)`;
  }

  function enhanceMagneticNav(container) {
    if (!container || !container.isConnected) return;
    let ctrl = navRegistry.get(container);
    if (ctrl) {
      ctrl.sync();
      return;
    }

    let pin = container.querySelector(":scope > .codex-nav-pin");
    if (!pin) {
      pin = document.createElement("span");
      pin.className = "codex-nav-pin";
      pin.setAttribute("aria-hidden", "true");
      container.append(pin);
    }
    let glide = container.querySelector(":scope > .codex-nav-glide");
    if (!glide) {
      glide = document.createElement("span");
      glide.className = "codex-nav-glide";
      glide.setAttribute("aria-hidden", "true");
      container.append(glide);
    }

    let hoveredItem = null;

    function sync(targetOverride) {
      if (!container.isConnected) {
        cleanup();
        return;
      }
      const items = getNavItems(container);
      if (!items.length || isNavVerticalOrHidden(container, items)) {
        hideBar(pin);
        hideBar(glide);
        return;
      }
      const active = getActiveNavItem(container);
      const glideTarget = targetOverride !== undefined
        ? targetOverride
        : (hoveredItem && hoveredItem.isConnected ? hoveredItem : active);
      placeBar(container, pin, active);
      placeBar(container, glide, glideTarget);
    }

    const onPointerOver = ev => {
      if (ev.pointerType === "touch") return;
      const item = ev.target?.closest?.("a, button");
      if (!item || item.parentElement !== container || item.hidden) return;
      hoveredItem = item;
      const items = getNavItems(container);
      for (const node of items) node.classList.toggle("is-codex-hovered", node === item);
      if (isNavVerticalOrHidden(container, items)) {
        hideBar(pin);
        hideBar(glide);
        return;
      }
      placeBar(container, glide, item);
    };

    const onPointerLeave = () => {
      hoveredItem = null;
      for (const node of getNavItems(container)) node.classList.remove("is-codex-hovered");
      sync(getActiveNavItem(container));
    };

    const onClick = () => {
      requestAnimationFrame(() => sync());
    };

    container.addEventListener("pointerover", onPointerOver);
    container.addEventListener("pointerleave", onPointerLeave);
    container.addEventListener("click", onClick);

    const resizeObserver = typeof ResizeObserver === "function"
      ? new ResizeObserver(() => requestAnimationFrame(() => sync()))
      : null;
    resizeObserver?.observe(container);

    const attrObserver = typeof MutationObserver === "function"
      ? new MutationObserver(records => {
        for (const rec of records) {
          if (rec.type === "attributes") {
            requestAnimationFrame(() => sync());
            return;
          }
          if (rec.type === "childList") {
            const relevant = [...rec.addedNodes, ...rec.removedNodes].some(
              n => n.nodeType === 1 && !n.matches(".codex-nav-pin, .codex-nav-glide"),
            );
            if (relevant) {
              requestAnimationFrame(() => sync());
              return;
            }
          }
        }
      })
      : null;
    attrObserver?.observe(container, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["aria-current", "aria-selected", "hidden", "data-mobile-open"],
    });

    function cleanup() {
      resizeObserver?.disconnect();
      attrObserver?.disconnect();
      container.removeEventListener("pointerover", onPointerOver);
      container.removeEventListener("pointerleave", onPointerLeave);
      container.removeEventListener("click", onClick);
      navControllers.delete(ctrl);
      navRegistry.delete(container);
    }

    ctrl = { container, sync, cleanup };
    navRegistry.set(container, ctrl);
    navControllers.add(ctrl);
    requestAnimationFrame(() => sync());
  }

  function syncAllNavs() {
    for (const ctrl of [...navControllers]) {
      if (!ctrl.container.isConnected) ctrl.cleanup();
      else ctrl.sync();
    }
  }

  /* =========================================================================
     3. 横幅阵地感知 + 1.48s 光学扫幕 + 悬停微视差 + 夜间专属星尘 Canvas
     ========================================================================= */
  const REALM_VIEW_MAP = {
    protagonist: "protagonist",
    events: "events",
    expansions: "expansions",
    "era-legacy": "protagonist",
    "workshop-suite": "expansions",
    preferences: "preferences",
    "lorebook-sim": "tools",
    "consistency-lab": "tools",
    workshop: "tools",
    updates: "tools",
    merge: "tools",
    "remote-memory": "tools",
    tactics: "tools",
    "benchmark-lab": "tools",
  };

  const CHARACTER_VIEWS = new Set([
    "characters", "build", "builds", "report", "reports",
    "lineage", "dossier", "manuscript", "combat", "versions",
    "notes", "battles", "proposals", "rehearsal",
  ]);

  const ASTROLABE_SVG_HTML = `
    <svg class="codex-banner-layer codex-banner-astrolabe" viewBox="0 0 400 400" fill="none" stroke="currentColor" aria-hidden="true" focusable="false">
      <g class="ring-cw">
        <circle cx="200" cy="200" r="186" stroke-width="0.7" opacity="0.68"/>
        <circle cx="200" cy="200" r="174" stroke-width="2.6" stroke-dasharray="1 13" opacity="0.60"/>
        <circle cx="200" cy="200" r="158" stroke-width="0.6" opacity="0.46"/>
        <circle cx="200" cy="14" r="2.6" fill="currentColor"/>
      </g>
      <g class="ring-ccw">
        <circle cx="200" cy="200" r="134" stroke-width="0.8" stroke-dasharray="22 10 3 10" opacity="0.74"/>
        <circle cx="200" cy="200" r="108" stroke-width="0.6" opacity="0.42"/>
        <polygon points="200,98 206,194 302,200 206,206 200,302 194,206 98,200 194,194" stroke-width="0.65" opacity="0.52"/>
      </g>
    </svg>`;

  const bannerStates = new WeakMap();
  const liveBanners = new Set();
  const PLAYED_REALMS_KEY = "mingding-codex-played-realms";
  const playedBannerRealms = new Set();
  const dustControllers = new Set();

  try {
    const savedRealms = JSON.parse(window.sessionStorage.getItem(PLAYED_REALMS_KEY) || "[]");
    if (Array.isArray(savedRealms)) {
      for (const item of savedRealms) {
        if (typeof item === "string" && item.trim()) playedBannerRealms.add(item.trim());
      }
    }
  } catch { /* 受限上下文无法读写 sessionStorage 时退回内存集合 */ }

  function persistPlayedRealms() {
    try {
      window.sessionStorage.setItem(PLAYED_REALMS_KEY, JSON.stringify([...playedBannerRealms]));
    } catch { /* 忽略受限存储异常 */ }
  }

  function markRealmPlayed(realm) {
    if (!realm) return;
    playedBannerRealms.add(realm);
    persistPlayedRealms();
  }

  function unmarkRealmPlayed(realm) {
    if (!realm) return;
    playedBannerRealms.delete(realm);
    persistPlayedRealms();
  }

  function clearPlayedRealms() {
    playedBannerRealms.clear();
    persistPlayedRealms();
  }

  function resolveBannerRealm(banner) {
    const existing = (banner.dataset.bannerRealm || "").trim();
    if (existing) return existing;
    const params = new URLSearchParams(window.location.search);
    const v = (params.get("view") || "").trim().toLowerCase();
    const tab = (params.get("tab") || "").trim().toLowerCase();
    if (v === "remote-memory" && tab === "memory") return "preferences";
    if (v === "workshop-suite" && tab && tab !== "expansion") return "tools";
    if (Object.hasOwn(REALM_VIEW_MAP, v)) return REALM_VIEW_MAP[v];
    if (v && CHARACTER_VIEWS.has(v)) return "characters";
    if (!v && (params.has("dossier") || params.has("sourceRef"))) return "characters";

    const heading = (banner.querySelector("h1, h2")?.textContent || "").trim();
    if (heading) {
      if (/主控|后世编年/.test(heading)) return "protagonist";
      if (/事件/.test(heading)) return "events";
      if (/扩展/.test(heading)) return "expansions";
      if (/创作准则|偏好/.test(heading)) return "preferences";
      if (/透视|一致性|体检|工坊更新|投稿|沙盘|遥控|对比与合并/.test(heading)) return "tools";
    }
    return "characters";
  }

  function clearDustCanvas(ctrl) {
    if (!ctrl?.ctx) return;
    ctrl.ctx.clearRect(0, 0, ctrl.width || ctrl.canvas.width, ctrl.height || ctrl.canvas.height);
  }

  function resizeDustController(ctrl) {
    if (!ctrl || !ctrl.banner.isConnected) return;
    const rect = ctrl.banner.getBoundingClientRect();
    const w = Math.max(0, Math.round(rect.width));
    const h = Math.max(0, Math.round(rect.height));
    if (w < 2 || h < 2) {
      ctrl.width = 0;
      ctrl.height = 0;
      return;
    }
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (ctrl.width !== w || ctrl.height !== h || ctrl.dpr !== dpr || !ctrl.motes.length) {
      ctrl.width = w;
      ctrl.height = h;
      ctrl.dpr = dpr;
      ctrl.canvas.width = Math.max(1, Math.floor(w * dpr));
      ctrl.canvas.height = Math.max(1, Math.floor(h * dpr));
      ctrl.ctx?.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctrl.motes = Array.from({ length: 22 }, () => ({
        x: Math.random() * w,
        y: Math.random() * h,
        rad: 0.7 + Math.random() * 1.35,
        vx: -0.05 - Math.random() * 0.10,
        vy: -0.04 - Math.random() * 0.08,
        phase: Math.random() * Math.PI * 2,
      }));
    }
  }

  function shouldDrawStaticDust() {
    if (document.hidden || !isNight() || isReduced()) return false;
    for (const ctrl of [...dustControllers]) {
      if (!ctrl.banner.isConnected) {
        ctrl.resizeObserver?.disconnect();
        dustControllers.delete(ctrl);
      }
    }
    return dustControllers.size > 0;
  }

  // 默认完全停用常驻 60 FPS 粒子循环：仅在夜间非低动态时一次性静态绘制极轻星尘点阵，画完即止。
  function drawStaticDust(ctrl) {
    if (!ctrl?.ctx) return;
    if (ctrl.width < 2 || ctrl.height < 2) resizeDustController(ctrl);
    const { width: w, height: h, ctx, motes } = ctrl;
    if (w < 2 || h < 2) return;
    ctx.clearRect(0, 0, w, h);
    for (const m of motes) {
      const zone = Math.max(0, (m.x / Math.max(1, w) - 0.24) / 0.76);
      const alpha = (0.18 + 0.36 * (0.5 + 0.5 * Math.sin(m.phase))) * zone * 0.85;
      if (alpha <= 0.01) continue;
      ctx.fillStyle = `rgba(250, 227, 168, ${alpha.toFixed(3)})`;
      ctx.beginPath();
      ctx.arc(m.x, m.y, m.rad, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  function syncDustLoop() {
    if (!shouldDrawStaticDust()) {
      for (const ctrl of dustControllers) clearDustCanvas(ctrl);
      return;
    }
    for (const ctrl of dustControllers) {
      resizeDustController(ctrl);
      drawStaticDust(ctrl);
    }
  }

  function resizeAllDust() {
    for (const ctrl of [...dustControllers]) {
      if (!ctrl.banner.isConnected) {
        ctrl.resizeObserver?.disconnect();
        dustControllers.delete(ctrl);
      } else if (isNight() && !isReduced()) {
        resizeDustController(ctrl);
      }
    }
    syncDustLoop();
  }

  function findVisibleBanner() {
    for (const banner of document.querySelectorAll(".studio-banner")) {
      if (!banner.isConnected) continue;
      const rect = banner.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) return banner;
    }
    return document.querySelector(".studio-banner");
  }

  function finishBannerCurtain(banner, state) {
    if (state?.curtainRaf) {
      cancelAnimationFrame(state.curtainRaf);
      state.curtainRaf = 0;
    }
    banner.style.removeProperty("--beam");
    banner.style.removeProperty("--beam-alpha");
    banner.style.removeProperty("--wash");
    banner.style.removeProperty("--sat");
    delete banner.dataset.codexCurtain;
  }

  function playBannerCurtain(banner) {
    if (!banner || !banner.isConnected) return;
    let state = bannerStates.get(banner);
    if (!state) {
      state = { curtainRaf: 0, lastRealm: banner.dataset.bannerRealm || "" };
      bannerStates.set(banner, state);
    }
    if (state.curtainRaf) {
      cancelAnimationFrame(state.curtainRaf);
      state.curtainRaf = 0;
    }
    if (isReduced() || isCompactViewport()) {
      finishBannerCurtain(banner, state);
      return;
    }

    const dayMode = isDay();
    banner.style.removeProperty("--beam");
    banner.style.removeProperty("--beam-alpha");
    banner.style.removeProperty("--wash");
    banner.style.removeProperty("--sat");
    banner.dataset.codexCurtain = "active";
    if (dayMode) {
      banner.style.setProperty("--wash", "-20%");
      banner.style.setProperty("--sat", "0");
    } else {
      banner.style.setProperty("--beam", "-4%");
      banner.style.setProperty("--beam-alpha", "0");
    }

    const duration = 1480;
    const start = performance.now();

    function step(now) {
      if (!banner.isConnected || isReduced()) {
        finishBannerCurtain(banner, state);
        return;
      }
      const raw = Math.min(1, (now - start) / duration);
      const t = easeBalancedCurtain(raw);
      if (dayMode) {
        const wash = -20 + t * 175;
        banner.style.setProperty("--wash", `${wash.toFixed(2)}%`);
        banner.style.setProperty("--sat", t.toFixed(3));
      } else {
        const pct = -4 + t * 128;
        const beamAlpha = raw < 0.11
          ? raw / 0.11
          : (raw > 0.83 ? Math.max(0, (1 - raw) / 0.17) : 1);
        banner.style.setProperty("--beam", `${pct.toFixed(2)}%`);
        banner.style.setProperty("--beam-alpha", beamAlpha.toFixed(3));
      }
      if (raw < 1) {
        state.curtainRaf = requestAnimationFrame(step);
      } else {
        finishBannerCurtain(banner, state);
      }
    }

    state.curtainRaf = requestAnimationFrame(step);
  }

  function ensureBannerLayers(banner) {
    const specs = [
      [".codex-banner-art", '<div class="codex-banner-layer codex-banner-art" aria-hidden="true"></div>'],
      [".codex-banner-refract", '<div class="codex-banner-layer codex-banner-refract" aria-hidden="true"></div>'],
      [".codex-banner-sheen", '<div class="codex-banner-layer codex-banner-sheen" aria-hidden="true"></div>'],
      [".codex-banner-astrolabe", ASTROLABE_SVG_HTML],
      [".codex-banner-dust", '<canvas class="codex-banner-layer codex-banner-dust" aria-hidden="true"></canvas>'],
      [".codex-banner-beam", '<div class="codex-banner-layer codex-banner-beam" aria-hidden="true"></div>'],
    ];
    const frag = document.createDocumentFragment();
    for (const [sel, html] of specs) {
      if (!banner.querySelector(`:scope > ${sel}`)) {
        frag.append(createElFromHtml(html));
      }
    }
    if (frag.childNodes.length) {
      banner.prepend(frag);
    }
    return banner.querySelector(":scope > .codex-banner-dust");
  }

  function enhanceBanner(banner) {
    if (!banner || !banner.isConnected) return;
    const realm = resolveBannerRealm(banner);
    if (banner.dataset.bannerRealm !== realm) {
      banner.dataset.bannerRealm = realm;
    }

    let state = bannerStates.get(banner);
    const isNew = !state;
    const realmChanged = !isNew && state.lastRealm !== realm;

    if (isNew) {
      const dustCanvas = ensureBannerLayers(banner);
      banner.style.setProperty("--hx", "74%");
      banner.style.setProperty("--hy", "50%");
      banner.style.setProperty("--px", "0px");
      banner.style.setProperty("--py", "0px");

      banner.addEventListener("pointermove", ev => {
        if (ev.pointerType === "touch" || isReduced()) return;
        const r = banner.getBoundingClientRect();
        if (r.width < 2 || r.height < 2) return;
        const nx = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width));
        const ny = Math.max(0, Math.min(1, (ev.clientY - r.top) / r.height));
        banner.style.setProperty("--hx", `${(nx * 100).toFixed(1)}%`);
        banner.style.setProperty("--hy", `${(ny * 100).toFixed(1)}%`);
        banner.style.setProperty("--px", `${((nx - 0.5) * -10).toFixed(1)}px`);
        banner.style.setProperty("--py", `${((ny - 0.5) * -6).toFixed(1)}px`);
      }, { passive: true });

      banner.addEventListener("pointerleave", () => {
        banner.style.setProperty("--px", "0px");
        banner.style.setProperty("--py", "0px");
      });

      let dustCtrl = null;
      if (dustCanvas && typeof dustCanvas.getContext === "function") {
        const ctx = dustCanvas.getContext("2d");
        if (ctx) {
          dustCtrl = { banner, canvas: dustCanvas, ctx, motes: [], width: 0, height: 0, dpr: 1, resizeObserver: null };
          if (typeof ResizeObserver === "function") {
            dustCtrl.resizeObserver = new ResizeObserver(() => {
              if (!banner.isConnected) {
                dustCtrl.resizeObserver?.disconnect();
                dustControllers.delete(dustCtrl);
                return;
              }
              if (isNight() && !isReduced()) {
                resizeDustController(dustCtrl);
                drawStaticDust(dustCtrl);
              }
            });
            dustCtrl.resizeObserver.observe(banner);
          }
          dustControllers.add(dustCtrl);
        }
      }

      const realmObserver = typeof MutationObserver === "function"
        ? new MutationObserver(() => {
          if (!banner.isConnected) {
            realmObserver.disconnect();
            return;
          }
          const nextRealm = (banner.dataset.bannerRealm || "").trim();
          if (nextRealm && nextRealm !== state.lastRealm) {
            state.lastRealm = nextRealm;
            if (!playedBannerRealms.has(nextRealm)) {
              markRealmPlayed(nextRealm);
              playBannerCurtain(banner);
            } else {
              finishBannerCurtain(banner, state);
            }
          }
        })
        : null;
      realmObserver?.observe(banner, { attributes: true, attributeFilter: ["data-banner-realm"] });

      state = { curtainRaf: 0, lastRealm: realm, dustCtrl, realmObserver };
      bannerStates.set(banner, state);
      liveBanners.add(banner);
      syncDustLoop();
    } else if (realmChanged) {
      state.lastRealm = realm;
    }

    if (!playedBannerRealms.has(realm)) {
      markRealmPlayed(realm);
      playBannerCurtain(banner);
    } else if (isNew || realmChanged) {
      finishBannerCurtain(banner, state);
    }
  }

  function bindWordmarkReplay() {
    document.addEventListener("click", ev => {
      const wordmark = ev.target?.closest?.("a.wordmark");
      if (!wordmark || ev.button !== 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
      const onHome = window.location.pathname === "/" && !window.location.search;
      if (!onHome) {
        unmarkRealmPlayed("characters");
        return;
      }
      const banner = findVisibleBanner();
      if (!banner) return;
      ev.preventDefault();
      markRealmPlayed(resolveBannerRealm(banner));
      playBannerCurtain(banner);
    });
  }

  /* =========================================================================
     4. 竖卡 3D 液体阻尼倾斜 + 光学镭射引擎（绝不创建星砂粒子 Canvas！）
     ========================================================================= */
  const tiltStates = new WeakMap();
  const activeTilts = new Set();
  let hoveredPoster = null;
  let tiltRaf = 0;

  function enhancePoster(poster) {
    if (!poster || !poster.isConnected) return;
    const art = poster.querySelector(".gallery-art");
    if (!art) return;
    if (art.querySelector(":scope > .codex-holo-layer")) {
      poster.dataset.codexCard = "1";
      return;
    }
    const frag = document.createDocumentFragment();
    for (const cls of [
      "codex-card-layer codex-holo-layer",
      "codex-card-layer codex-sheen-layer",
      "codex-card-layer codex-prism-rim",
      "codex-card-layer codex-brackets",
    ]) {
      const span = document.createElement("span");
      span.className = cls;
      span.setAttribute("aria-hidden", "true");
      frag.append(span);
    }
    art.append(frag);
    poster.dataset.codexCard = "1";
  }

  function getTiltState(poster) {
    let st = tiltStates.get(poster);
    if (!st) {
      st = { el: poster, rx: 0, ry: 0, vrx: 0, vry: 0, targetRx: 0, targetRy: 0 };
      tiltStates.set(poster, st);
    }
    return st;
  }

  function resetAllTilts() {
    if (tiltRaf) {
      cancelAnimationFrame(tiltRaf);
      tiltRaf = 0;
    }
    hoveredPoster = null;
    for (const st of activeTilts) {
      st.rx = 0; st.ry = 0; st.vrx = 0; st.vry = 0; st.targetRx = 0; st.targetRy = 0;
      if (st.el.isConnected) {
        st.el.style.setProperty("--rx", "0deg");
        st.el.style.setProperty("--ry", "0deg");
      }
    }
    activeTilts.clear();
  }

  function tickCardTilt() {
    if (isReduced()) {
      resetAllTilts();
      return;
    }
    for (const st of [...activeTilts]) {
      if (!st.el.isConnected) {
        activeTilts.delete(st);
        continue;
      }
      const isHovered = st.el === hoveredPoster;
      const stiff = isHovered ? 0.16 : 0.062;
      const damp = isHovered ? 0.72 : 0.845;
      st.vrx = (st.vrx + (st.targetRx - st.rx) * stiff) * damp;
      st.vry = (st.vry + (st.targetRy - st.ry) * stiff) * damp;
      st.rx += st.vrx;
      st.ry += st.vry;

      const settledX = Math.abs(st.targetRx - st.rx) < 0.008 && Math.abs(st.vrx) < 0.008;
      const settledY = Math.abs(st.targetRy - st.ry) < 0.008 && Math.abs(st.vry) < 0.008;
      if (settledX) {
        st.rx = st.targetRx;
        st.vrx = 0;
      }
      if (settledY) {
        st.ry = st.targetRy;
        st.vry = 0;
      }

      st.el.style.setProperty("--rx", `${st.rx.toFixed(3)}deg`);
      st.el.style.setProperty("--ry", `${st.ry.toFixed(3)}deg`);

      if (settledX && settledY) {
        activeTilts.delete(st);
      }
    }
    if (activeTilts.size > 0) {
      tiltRaf = requestAnimationFrame(tickCardTilt);
    } else {
      tiltRaf = 0;
    }
  }

  function wakeTiltLoop() {
    if (!tiltRaf && !isReduced() && activeTilts.size > 0) {
      tiltRaf = requestAnimationFrame(tickCardTilt);
    }
  }

  function releasePoster(poster) {
    if (!poster) return;
    const st = tiltStates.get(poster);
    if (!st) return;
    st.targetRx = 0;
    st.targetRy = 0;
    activeTilts.add(st);
    wakeTiltLoop();
  }

  function bindCardTiltDelegation() {
    document.addEventListener("pointerover", ev => {
      if (ev.pointerType === "touch") return;
      const poster = ev.target?.closest?.(".gallery-poster");
      if (!poster || poster === hoveredPoster) return;
      if (hoveredPoster) releasePoster(hoveredPoster);
      hoveredPoster = poster;
      enhancePoster(poster);
      if (isReduced()) return;
      activeTilts.add(getTiltState(poster));
      wakeTiltLoop();
    }, { passive: true });

    document.addEventListener("pointermove", ev => {
      if (ev.pointerType === "touch" || isReduced()) return;
      const poster = ev.target?.closest?.(".gallery-poster");
      if (!poster) {
        if (hoveredPoster) {
          const prev = hoveredPoster;
          hoveredPoster = null;
          releasePoster(prev);
        }
        return;
      }
      if (poster !== hoveredPoster) {
        if (hoveredPoster) releasePoster(hoveredPoster);
        hoveredPoster = poster;
        enhancePoster(poster);
      }
      const cr = poster.getBoundingClientRect();
      if (cr.width < 2 || cr.height < 2) return;
      const px = Math.max(0, Math.min(1, (ev.clientX - cr.left) / cr.width));
      const py = Math.max(0, Math.min(1, (ev.clientY - cr.top) / cr.height));
      const mult = isDay() ? 7.5 : 10.5;
      const st = getTiltState(poster);
      st.targetRy = (px - 0.5) * mult;
      st.targetRx = (py - 0.5) * -(mult - 1);
      poster.style.setProperty("--mx", `${(px * 100).toFixed(1)}%`);
      poster.style.setProperty("--my", `${(py * 100).toFixed(1)}%`);
      activeTilts.add(st);
      wakeTiltLoop();
    }, { passive: true });

    document.addEventListener("pointerout", ev => {
      const poster = ev.target?.closest?.(".gallery-poster");
      if (!poster) return;
      if (ev.relatedTarget && poster.contains(ev.relatedTarget)) return;
      if (hoveredPoster === poster) hoveredPoster = null;
      releasePoster(poster);
    }, { passive: true });

    const releaseCurrent = () => {
      if (!hoveredPoster) return;
      const prev = hoveredPoster;
      hoveredPoster = null;
      releasePoster(prev);
    };
    window.addEventListener("blur", releaseCurrent);
    document.addEventListener("pointercancel", releaseCurrent, { passive: true });
  }

  /* =========================================================================
     5. 动效分层：仅桌面主宽小窗 CodexSheet 启用铺卷/水彩扫描与左下角星光；
        全站所有二级 <dialog> 直通原生开关、零延迟、零装饰层注入、零 clip-path 遮挡。
     ========================================================================= */
  const PRIMARY_CODEX_SHEET_SELECTOR = 'dialog.codex-sheet-dialog[data-codex-sheet="true"]';
  const SHEET_CLOSE_SELECTOR = ".codex-sheet-close, [data-sheet-close]";

  const CORNER_STARS_HTML = `
    <span class="codex-dialog-layer codex-corner-stars" aria-hidden="true">
      <svg viewBox="0 0 48 48" fill="currentColor" focusable="false">
        <path class="star-main" d="M24 7 L26.3 21.7 L41 24 L26.3 26.3 L24 41 L21.7 26.3 L7 24 L21.7 21.7 Z"/>
        <path class="star-sub1" d="M36 7 L37.1 10.9 L41 12 L37.1 13.1 L36 17 L34.9 13.1 L31 12 L34.9 10.9 Z" opacity="0.84"/>
        <path class="star-sub2" d="M11 30 L11.9 33.1 L15 34 L11.9 34.9 L11 38 L10.1 34.9 L7 34 L10.1 33.1 Z" opacity="0.72"/>
      </svg>
    </span>`;

  const dialogStates = new WeakMap();
  const dialogCloseBound = new WeakSet();

  const INSTANT_DRAWER_SELECTOR = ".reading-index-drawer, .rm-reader, [data-rm-reader]";

  function isPrimaryCodexSheetDialog(dialog) {
    if (!dialog || !(dialog instanceof HTMLDialogElement)) return false;
    if (dialog.dataset?.codexInstant === "true") return false;
    return Boolean(dialog.matches?.(PRIMARY_CODEX_SHEET_SELECTOR));
  }

  function isInstantDrawerDialog(dialog) {
    return Boolean(dialog?.matches?.(INSTANT_DRAWER_SELECTOR));
  }

  function getDialogState(dialog) {
    let st = dialogStates.get(dialog);
    if (!st) {
      st = { raf: 0, value: 1 };
      dialogStates.set(dialog, st);
    }
    return st;
  }

  function syncModalOpenClass() {
    if (!document.body) return;
    document.body.classList.toggle(
      "codex-modal-open",
      Boolean(document.querySelector("dialog[open]:not(.reading-index-drawer):not(.rm-reader):not([data-rm-reader])")),
    );
  }

  function ensureDialogLayers(dialog) {
    if (!isPrimaryCodexSheetDialog(dialog)) return;
    const specs = [
      [":scope > .codex-pole.left", '<span class="codex-dialog-layer codex-pole left" aria-hidden="true"><span class="finial"></span><span class="finial"></span></span>'],
      [":scope > .codex-pole.right", '<span class="codex-dialog-layer codex-pole right" aria-hidden="true"><span class="finial"></span><span class="finial"></span></span>'],
      [":scope > .codex-roll-shadow", '<span class="codex-dialog-layer codex-roll-shadow" aria-hidden="true"></span>'],
      [":scope > .codex-corner-stars", CORNER_STARS_HTML],
    ];
    const frag = document.createDocumentFragment();
    for (const [sel, html] of specs) {
      if (!dialog.querySelector(sel)) {
        frag.append(createElFromHtml(html));
      }
    }
    if (frag.childNodes.length) {
      dialog.append(frag);
    }
  }

  function clearDialogAnimProps(dialog) {
    dialog.style.removeProperty("--unroll");
    dialog.style.removeProperty("--wash");
    dialog.style.removeProperty("--lb-beam");
    dialog.style.removeProperty("--lb-wash");
    dialog.style.removeProperty("mask-image");
    dialog.style.removeProperty("-webkit-mask-image");
    delete dialog.dataset.codexUnrolling;
    delete dialog.dataset.codexLightboxAnim;
  }

  function clearDialogAnimState(dialog) {
    const st = dialogStates.get(dialog);
    if (st) {
      if (st.raf) {
        cancelAnimationFrame(st.raf);
        st.raf = 0;
      }
      st.value = 1;
    }
    clearDialogAnimProps(dialog);
  }

  function cleanupDialogAfterClose(dialog) {
    clearDialogAnimState(dialog);
    delete dialog.dataset.codexSheetAnimated;
    syncModalOpenClass();
  }

  function bindDialogCloseListener(dialog) {
    if (!dialog || dialogCloseBound.has(dialog)) return;
    dialogCloseBound.add(dialog);
    dialog.dataset.codexDialogBound = "1";
    dialog.addEventListener("close", () => cleanupDialogAfterClose(dialog));
  }

  function animateDialogUnroll(dialog, target, duration, stateAttr, onComplete) {
    const st = getDialogState(dialog);
    if (st.raf) {
      cancelAnimationFrame(st.raf);
      st.raf = 0;
    }
    if (isReduced() || isCompactViewport()) {
      st.value = target;
      clearDialogAnimProps(dialog);
      onComplete?.();
      return;
    }

    const from = target > 0.5 ? 0 : (Number.isFinite(st.value) ? st.value : 1);
    st.value = from;
    dialog.dataset.codexUnrolling = stateAttr;
    dialog.style.removeProperty("--wash");
    dialog.style.setProperty("--unroll", from.toFixed(4));
    let start = null;

    function frame(now) {
      if (!dialog.isConnected || !dialog.open) {
        st.raf = 0;
        clearDialogAnimProps(dialog);
        syncModalOpenClass();
        flushPendingScanAfterUnroll();
        return;
      }
      if (start === null) start = now;
      const raw = Math.min(1, (now - start) / duration);
      const eased = target > from ? easeUnfold(raw) : easeCloseFold(raw);
      st.value = from + (target - from) * eased;
      dialog.style.setProperty("--unroll", st.value.toFixed(4));
      if (raw < 1) {
        st.raf = requestAnimationFrame(frame);
      } else {
        st.raf = 0;
        st.value = target;
        if (target >= 1) {
          clearDialogAnimProps(dialog);
        } else {
          dialog.style.setProperty("--unroll", "0");
        }
        onComplete?.();
        flushPendingScanAfterUnroll();
      }
    }

    st.raf = requestAnimationFrame(frame);
  }

  function enhanceDialogOnOpen(dialog) {
    if (!dialog || !(dialog instanceof HTMLDialogElement)) return;
    if (isInstantDrawerDialog(dialog)) return;
    bindDialogCloseListener(dialog);
    syncModalOpenClass();

    // 硬红线：除主宽小窗 dialog.codex-sheet-dialog[data-codex-sheet="true"] 外，
    // 全站所有二级 <dialog> 一律禁用入场与收合重动画，不注入卷轴扫描/星光层，干脆即开即关。
    if (!isPrimaryCodexSheetDialog(dialog)) {
      clearDialogAnimState(dialog);
      return;
    }

    // 栈内切帧（push/pop）不关闭 dialog，绝不重播入场动画
    if (dialog.dataset.codexSheetAnimated === "1") return;
    dialog.dataset.codexSheetAnimated = "1";

    if (isCompactViewport()) {
      clearDialogAnimState(dialog);
      return;
    }

    dialog.classList.add("codex-dialog-enhanced");
    ensureDialogLayers(dialog);

    if (isReduced() || dialog.dataset.maximized === "true") {
      clearDialogAnimState(dialog);
      return;
    }

    const openDuration = isDay() ? 580 : 640;
    getDialogState(dialog).value = 0;
    animateDialogUnroll(dialog, 1, openDuration, "true");
  }

  function installDialogEnhancement() {
    if (typeof HTMLDialogElement !== "undefined" && typeof HTMLDialogElement.prototype.showModal === "function") {
      const origShowModal = HTMLDialogElement.prototype.showModal;
      HTMLDialogElement.prototype.showModal = function codexShowModal(...args) {
        const result = origShowModal.apply(this, args);
        try {
          enhanceDialogOnOpen(this);
        } catch (err) {
          console.error("[codex-motion] dialog showModal enhance failed:", err);
        }
        return result;
      };
    }

    // 所有 <dialog> 的 close() 直通原生关闭，二级弹窗零延迟，主宽小窗程序关窗同步可靠
    if (typeof HTMLDialogElement !== "undefined" && typeof HTMLDialogElement.prototype.close === "function") {
      const origClose = HTMLDialogElement.prototype.close;
      HTMLDialogElement.prototype.close = function codexClose(...args) {
        return origClose.apply(this, args);
      };
    }

    // 捕获阶段监听不冒泡的 close 事件，兜底同步 body.codex-modal-open 与动画状态
    document.addEventListener("close", ev => {
      if (ev.target instanceof HTMLDialogElement) {
        cleanupDialogAfterClose(ev.target);
      }
    }, true);

    // 仅对桌面非铺满主宽小窗的显式关闭按钮播放轻快收合，二级弹窗全部直通即点即关
    document.addEventListener("click", ev => {
      if (ev.button !== 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
      const btn = ev.target?.closest?.(SHEET_CLOSE_SELECTOR);
      if (!btn || btn.disabled) return;
      const dialog = btn.closest("dialog[open]");
      if (!isPrimaryCodexSheetDialog(dialog)) return;
      if (dialog._codexClosing || dialog.dataset.maximized === "true") return;
      if (isReduced() || isCompactViewport()) return;

      ev.preventDefault();
      ev.stopImmediatePropagation();

      if (dialog.dataset.codexUnrolling === "closing") return;

      const closeDuration = isDay() ? 280 : 300;
      animateDialogUnroll(dialog, 0, closeDuration, "closing", () => {
        if (!dialog.isConnected || !dialog.open) {
          clearDialogAnimState(dialog);
          syncModalOpenClass();
          return;
        }
        dialog._codexClosing = true;
        try {
          if (btn.isConnected) {
            btn.click();
          } else if (dialog.open) {
            dialog.close();
          }
        } finally {
          queueMicrotask(() => {
            dialog._codexClosing = false;
            if (dialog.isConnected && dialog.open) clearDialogAnimState(dialog);
          });
        }
      });
    }, true);
  }

  /* =========================================================================
     6. 昼夜分流全站点击微反馈
     ========================================================================= */
  const INTERACTIVE_SELECTOR =
    'button, a, .gallery-poster, .cabinet-item, input, select, summary, [role="tab"], [role="option"]';

  function spawnClickFeedback(x, y, whisper) {
    if (!document.body || isReduced()) return;
    const node = document.createElement("span");
    node.className = "codex-burst-node";
    node.setAttribute("aria-hidden", "true");
    node.style.left = `${x}px`;
    node.style.top = `${y}px`;
    const cls = whisper ? " whisper" : "";

    if (isDay()) {
      const fleckCount = whisper ? 2 : 4;
      let flecks = "";
      for (let i = 0; i < fleckCount; i++) {
        const ang = (Math.PI * 2 * i) / fleckCount + (Math.random() - 0.5) * 0.6;
        const dist = (whisper ? 12 : 22) + Math.random() * 12;
        const fx = `${(Math.cos(ang) * dist).toFixed(1)}px`;
        const fy = `${(Math.sin(ang) * dist + 5).toFixed(1)}px`;
        const fr = `${Math.round((Math.random() - 0.5) * 200)}deg`;
        flecks += `<span class="codex-foil-fleck${cls}" style="--fx:${fx};--fy:${fy};--fr:${fr}"></span>`;
      }
      node.innerHTML = `<div class="codex-ink-ripple${cls}"></div>${flecks}`;
    } else {
      node.innerHTML = `<div class="codex-burst-ring${cls}"></div><svg class="codex-burst-star${cls}" viewBox="0 0 24 24" fill="currentColor" focusable="false"><path d="M12 1 14.3 9.7 23 12 14.3 14.3 12 23 9.7 14.3 1 12 9.7 9.7Z"/></svg>`;
    }

    document.body.append(node);
    setTimeout(() => node.remove(), 680);
  }

  function bindClickMicroFeedback() {
    document.addEventListener("pointerdown", ev => {
      if (isReduced() || ev.button !== 0) return;
      if (!Number.isFinite(ev.clientX) || !Number.isFinite(ev.clientY)) return;
      const interactive = Boolean(ev.target?.closest?.(INTERACTIVE_SELECTOR));
      spawnClickFeedback(ev.clientX, ev.clientY, !interactive);
    }, { passive: true });
  }

  /* =========================================================================
     7. 全站扫描、动态 DOM 观察与主题/动效偏好联动
     ========================================================================= */
  let scanScheduled = false;

  function runScan() {
    scanScheduled = false;
    if (!document.body) return;

    mountGlobalDecor();

    for (const banner of [...liveBanners]) {
      if (!banner.isConnected) {
        const st = bannerStates.get(banner);
        if (st?.curtainRaf) cancelAnimationFrame(st.curtainRaf);
        st?.realmObserver?.disconnect();
        if (st?.dustCtrl) {
          st.dustCtrl.resizeObserver?.disconnect();
          dustControllers.delete(st.dustCtrl);
        }
        liveBanners.delete(banner);
      }
    }
    for (const banner of document.querySelectorAll(".studio-banner")) {
      enhanceBanner(banner);
    }

    for (const nav of document.querySelectorAll("#studio-nav, .studio-subnav, .section-tabs")) {
      enhanceMagneticNav(nav);
    }

    for (const poster of document.querySelectorAll(".gallery-poster:not([data-codex-card])")) {
      enhancePoster(poster);
    }

    for (const dialog of document.querySelectorAll("dialog:not([data-codex-dialog-bound])")) {
      if (!isPrimaryCodexSheetDialog(dialog)) continue;
      bindDialogCloseListener(dialog);
      if (dialog.open) enhanceDialogOnOpen(dialog);
    }

    if (document.body.classList.contains("codex-modal-open")) {
      syncModalOpenClass();
    }
    syncDustLoop();
  }

  let pendingScanAfterUnroll = false;

  function flushPendingScanAfterUnroll() {
    if (!pendingScanAfterUnroll) return;
    if (document.querySelector("dialog[data-codex-unrolling]")) return;
    pendingScanAfterUnroll = false;
    scheduleScan();
  }

  function scheduleScan() {
    if (document.querySelector("dialog[data-codex-unrolling]")) {
      pendingScanAfterUnroll = true;
      return;
    }
    if (scanScheduled) return;
    scanScheduled = true;
    requestAnimationFrame(runScan);
  }

  function isOwnMutationNode(node) {
    return node.nodeType === 1 && node.matches(CODEX_OWN_SELECTOR);
  }

  function observeDomAndPreferences() {
    if (typeof MutationObserver === "function") {
      if (document.body) {
        const bodyObserver = new MutationObserver(records => {
          for (const rec of records) {
            if (rec.type !== "childList") continue;
            const hasExternal = [...rec.addedNodes, ...rec.removedNodes].some(
              n => n.nodeType === 1 && !isOwnMutationNode(n),
            );
            if (hasExternal) {
              scheduleScan();
              return;
            }
          }
        });
        bodyObserver.observe(document.body, { childList: true, subtree: true });
      }

      let lastObservedTheme = root.dataset.theme || "";
      const rootObserver = new MutationObserver(records => {
        let themeAttrTouched = false;
        let fontChanged = false;
        let motionChanged = false;
        for (const rec of records) {
          if (rec.attributeName === "data-theme") themeAttrTouched = true;
          if (rec.attributeName === "data-font") fontChanged = true;
          if (rec.attributeName === "data-motion") motionChanged = true;
        }
        if (themeAttrTouched) {
          const nextTheme = root.dataset.theme || "";
          if (lastObservedTheme && nextTheme && nextTheme !== lastObservedTheme) {
            lastObservedTheme = nextTheme;
            clearPlayedRealms();
            const visibleBanner = findVisibleBanner();
            if (visibleBanner) {
              markRealmPlayed(resolveBannerRealm(visibleBanner));
              playBannerCurtain(visibleBanner);
            }
            for (const dialog of document.querySelectorAll("dialog[open]")) {
              clearDialogAnimState(dialog);
            }
          } else if (!lastObservedTheme && nextTheme) {
            lastObservedTheme = nextTheme;
          }
        }
        if (themeAttrTouched || fontChanged || motionChanged) {
          requestAnimationFrame(syncAllNavs);
          syncDustLoop();
        }
        if (motionChanged && isReduced()) {
          resetAllTilts();
          for (const banner of liveBanners) {
            if (banner.isConnected) finishBannerCurtain(banner, bannerStates.get(banner));
          }
          for (const dialog of document.querySelectorAll("dialog[open]")) {
            clearDialogAnimState(dialog);
          }
        }
      });
      rootObserver.observe(root, {
        attributes: true,
        attributeFilter: ["data-theme", "data-font", "data-motion"],
      });
    }

    document.addEventListener("visibilitychange", syncDustLoop);
    window.addEventListener("resize", () => {
      requestAnimationFrame(syncAllNavs);
      resizeAllDust();
    });
    window.addEventListener("studio:view-rendered", scheduleScan);
    document.fonts?.ready?.then(() => requestAnimationFrame(syncAllNavs));
  }

  // 立即安装 dialog 原型拦截与文档级交互委托，确保不遗漏任何早发调用
  installDialogEnhancement();
  bindCardTiltDelegation();
  bindClickMicroFeedback();
  bindWordmarkReplay();

  function boot() {
    mountGlobalDecor();
    observeDomAndPreferences();
    runScan();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot, { once: true });
  } else {
    boot();
  }
})();
