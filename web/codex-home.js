/* =====================================================================
   WO-62 支线 1 · 《命定织谱》高想象力双世界动态首页控制器 (web/codex-home.js)
   ─────────────────────────────────────────────────────────────────────
   契约：
   - 暴露全局 window.CodexHome = Object.freeze({ mount, unmount })
   - 只读聚合接口 GET /api/studio/home（通过 ctx.request("home") 或 fetch）
     支持 showcaseCards（5–7 张真实立绘卡），向下兼容旧版仅 featured 与 0 角色空态
   - 双世界空间形式：
     · ☽ 夜间《黄道星环 · 立绘公转》：3D 倾斜星盘黄道环轨道慢速公转 + 无缝星盘刻度导航带
     · ☀ 日间《博物棉纸 · 水彩展卷折扇》：博物馆棉纸装裱立绘微弧折扇展陈 + 无缝衬线纯字目录
     · 移动端（< 768px）：居中单焦立绘展台 + 左右轻拨与触控滑动 + 底部彻底去框无缝排印
   - 零风扇性能死线：
     全程仅 GPU transform + opacity；零实时背景模糊滤镜；零 CSS 无限循环动画；
     受控节流 RAF 在 document.hidden / IntersectionObserver 离屏 / 低动态模式 /
     移动端 / 悬停立绘卡时 100% 取消归零；AbortController 全量释放无泄漏。
   ===================================================================== */
(function () {
  "use strict";

  const IDLE_SLEEP_MS = 800;
  const PARALLAX_MAX_X = 6;
  const PARALLAX_MAX_Y = 4.5;
  const ORBIT_FRAME_MS = 33; // ~30fps 受控节流，平滑且低能耗
  const ORBIT_FULL_TURN_MS = 44000; // 夜间黄道星环约 44 秒绕行一周
  const DAY_AUTOTURN_MS = 5600; // 日间折扇约 5.6 秒悠缓翻阅一页
  const TRANSITION_MS = 540; // 切卡平滑转正 / 展扇时长
  const MAX_SHOWCASE_CARDS = 7;

  const TIER_ORDINALS = "一二三四五六七";
  const TIER_NAMES = ["普通", "中坚", "精英", "史诗", "传说", "神话", "神祇"];
  const ROMAN_NUMERALS = ["I", "II", "III", "IV"];

  const PORTAL_SPECS = Object.freeze([
    {
      key: "characters",
      label: "角色档案",
      href: "/?view=characters",
      icon: "dossier",
      desc: "人物设定、战斗构筑与战报展板",
    },
    {
      key: "protagonists",
      label: "主控档案",
      href: "/?view=protagonist",
      icon: "compass",
      desc: "主控命途、开局模组与后世编年",
    },
    {
      key: "events",
      label: "事件档案",
      href: "/?view=events",
      icon: "branch",
      desc: "分支脉络、故事线与人物关联",
    },
    {
      key: "expansions",
      label: "扩展工坊",
      href: "/?view=expansions",
      icon: "castle",
      desc: "世界书扩展包、条目树与版本演化",
    },
  ]);

  let activeUnmount = null;

  function fallbackEsc(text) {
    return String(text ?? "").replace(/[&<>"']/g, ch => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    })[ch]);
  }

  function fallbackIcon(name, size = 18) {
    if (window.StudioIcons && typeof window.StudioIcons.icon === "function") {
      return window.StudioIcons.icon(name, size);
    }
    const paths = {
      dossier: '<path d="M4 4h13v15H5a2 2 0 0 1 0-4h12M5 15V4m3 4h6m-6 3h4"/>',
      compass: '<circle cx="12" cy="12" r="9"/><path d="m16.2 7.8-2.6 6.4-5.8 2 2.6-6.4 5.8-2Z"/>',
      branch: '<circle cx="6" cy="5" r="2"/><circle cx="18" cy="6" r="2"/><circle cx="6" cy="19" r="2"/><path d="M6 7v10m0-6c4 0 12 0 12-3"/>',
      castle: '<path d="M4 20V9h3V5h2v2h2V5h2v2h2V5h2v4h3v11H4Z"/><path d="M10 20v-5a2 2 0 0 1 4 0v5"/>',
      scroll: '<path d="M8 4h10a2 2 0 0 1 2 2v10a4 4 0 0 1-4 4H6a2 2 0 0 1-2-2v-1h10"/><path d="M8 4a2 2 0 0 0-2 2v11"/>',
      quill: '<path d="M20 4c-5.5.5-10 3.5-12.5 8.5L5 20l7.5-2.5C17.5 15 20 10.5 20 4Z"/><path d="M9 15 5 20"/>',
    };
    const inner = paths[name] || paths.dossier;
    return `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="1.55" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${inner}</svg>`;
  }

  function isReducedMotion() {
    const root = document.documentElement;
    if (root.dataset.motion === "reduced") return true;
    if (root.dataset.motion === "full") return false;
    return Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
  }

  function isCompactViewport() {
    return Boolean(window.matchMedia?.("(max-width: 767.98px)")?.matches);
  }

  function currentThemeName() {
    return document.documentElement.dataset.theme === "night" ? "night" : "day";
  }

  function clampTier(raw) {
    const num = Number(raw);
    if (Number.isInteger(num) && num >= 1 && num <= 7) return num;
    return 0;
  }

  function formatTierFallback(tier) {
    if (!tier || tier < 1 || tier > 7) return "";
    return `第${TIER_ORDINALS[tier - 1]}层级 · ${TIER_NAMES[tier - 1]}`;
  }

  function mod(n, m) {
    if (!m) return 0;
    return ((n % m) + m) % m;
  }

  function shortestWrappedDelta(from, to, count) {
    if (count <= 1) return 0;
    let delta = mod(to - from, count);
    if (delta > count / 2) delta -= count;
    return delta;
  }

  function easeOutCubic(t) {
    const c = Math.max(0, Math.min(1, t));
    return 1 - Math.pow(1 - c, 3);
  }

  function buildBrandAstrolabeSvg() {
    return `<svg class="codex-home-brand-astrolabe" viewBox="0 0 36 36" width="22" height="22" fill="none" stroke="currentColor" aria-hidden="true" focusable="false">
      <circle cx="18" cy="18" r="15.5" stroke-width="0.9" opacity="0.72"/>
      <circle cx="18" cy="18" r="11.2" stroke-width="0.75" stroke-dasharray="2 3.5" opacity="0.68"/>
      <ellipse cx="18" cy="18" rx="15" ry="6.2" transform="rotate(-28 18 18)" stroke-width="0.85" opacity="0.82"/>
      <path d="M18 8.5 L19.4 16.6 L27.5 18 L19.4 19.4 L18 27.5 L16.6 19.4 L8.5 18 L16.6 16.6 Z" fill="currentColor" fill-opacity="0.22" stroke-width="0.8"/>
      <circle cx="18" cy="18" r="1.7" fill="currentColor" stroke="none"/>
    </svg>`;
  }

  function buildArmillarySvg() {
    const outerTicks = [];
    for (let i = 0; i < 24; i += 1) {
      const angle = (i * 15 * Math.PI) / 180;
      const isMajor = i % 2 === 0;
      const r1 = isMajor ? 210 : 216;
      const r2 = 224;
      const x1 = (240 + Math.cos(angle) * r1).toFixed(1);
      const y1 = (240 + Math.sin(angle) * r1).toFixed(1);
      const x2 = (240 + Math.cos(angle) * r2).toFixed(1);
      const y2 = (240 + Math.sin(angle) * r2).toFixed(1);
      outerTicks.push(
        `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke-width="${isMajor ? "1.05" : "0.65"}" opacity="${isMajor ? "0.78" : "0.46"}"/>`,
      );
    }
    return `<svg class="codex-home-armillary" viewBox="0 0 480 480" fill="none" stroke="currentColor" aria-hidden="true" focusable="false">
      <g class="armillary-ring-outer" data-armillary-outer>
        <circle cx="240" cy="240" r="224" stroke-width="0.75" opacity="0.62"/>
        <circle cx="240" cy="240" r="208" stroke-width="0.6" stroke-dasharray="2 10" opacity="0.52"/>
        ${outerTicks.join("")}
        <circle cx="240" cy="16" r="3" fill="currentColor" stroke="none" opacity="0.86"/>
        <circle cx="240" cy="464" r="2.2" fill="currentColor" stroke="none" opacity="0.56"/>
      </g>
      <g class="armillary-ring-middle" data-armillary-middle>
        <circle cx="240" cy="240" r="172" stroke-width="0.85" stroke-dasharray="26 10 4 10" opacity="0.70"/>
        <circle cx="240" cy="240" r="144" stroke-width="0.6" opacity="0.42"/>
        <ellipse cx="240" cy="240" rx="192" ry="72" transform="rotate(-24 240 240)" stroke-width="0.75" opacity="0.54"/>
        <circle cx="408" cy="154" r="2.6" fill="currentColor" stroke="none" opacity="0.80"/>
        <circle cx="72" cy="326" r="2.1" fill="currentColor" stroke="none" opacity="0.58"/>
      </g>
      <g class="armillary-ring-inner">
        <circle cx="240" cy="240" r="96" stroke-width="0.65" opacity="0.44"/>
        <path d="M240 124v28m0 176v28M124 240h28m176 0h28" stroke-width="0.8" opacity="0.56"/>
        <path d="M240 198 L244 236 L282 240 L244 244 L240 282 L236 244 L198 240 L236 236 Z" fill="currentColor" fill-opacity="0.14" stroke-width="0.7" opacity="0.74"/>
        <circle cx="240" cy="240" r="2.5" fill="currentColor" stroke="none" opacity="0.84"/>
      </g>
    </svg>`;
  }

  function buildEclipticTrackSvg() {
    const marks = [];
    for (let i = 0; i < 12; i += 1) {
      const a = (i * 30 * Math.PI) / 180;
      const cx = (300 + Math.cos(a) * 246).toFixed(1);
      const cy = (190 + Math.sin(a) * 76).toFixed(1);
      const r = i % 3 === 0 ? "2.6" : "1.5";
      const op = i % 3 === 0 ? "0.78" : "0.42";
      marks.push(`<circle cx="${cx}" cy="${cy}" r="${r}" fill="currentColor" stroke="none" opacity="${op}"/>`);
    }
    return `<svg class="codex-home-ecliptic-svg" viewBox="0 0 600 380" fill="none" stroke="currentColor" aria-hidden="true" focusable="false">
      <g transform="rotate(-7.5 300 190)">
        <ellipse cx="300" cy="190" rx="262" ry="86" stroke-width="0.7" stroke-dasharray="3 9" opacity="0.34"/>
        <ellipse cx="300" cy="190" rx="246" ry="76" stroke-width="1.05" opacity="0.52"/>
        <ellipse cx="300" cy="190" rx="224" ry="64" stroke-width="0.6" opacity="0.28"/>
        ${marks.join("")}
      </g>
    </svg>`;
  }

  function buildEmptySigilSvg() {
    return `<svg class="codex-home-empty-sigil" viewBox="0 0 96 96" fill="none" stroke="currentColor" aria-hidden="true" focusable="false">
      <circle cx="48" cy="48" r="40" stroke-width="0.85" opacity="0.52"/>
      <circle cx="48" cy="48" r="32" stroke-width="0.75" stroke-dasharray="2 6" opacity="0.66"/>
      <ellipse cx="48" cy="48" rx="42" ry="18" transform="rotate(-30 48 48)" stroke-width="0.8" opacity="0.58"/>
      <path d="M48 24 L51.5 44.5 L72 48 L51.5 51.5 L48 72 L44.5 51.5 L24 48 L44.5 44.5 Z" fill="currentColor" fill-opacity="0.14" stroke-width="0.8"/>
      <circle cx="48" cy="48" r="2.2" fill="currentColor" stroke="none"/>
    </svg>`;
  }

  function buildWorldlineText(worldline) {
    if (!worldline || typeof worldline !== "object") {
      return "静默书案 · 自由漫游";
    }
    const title = String(worldline.title || "").trim();
    const era = String(worldline.era || "").trim();
    if (!title && !era) {
      return "静默书案 · 自由漫游";
    }
    if (title && era && !title.includes(era)) {
      return `${title} · ${era}`;
    }
    return title || era;
  }

  function resolveCardOpenUrl(card) {
    if (!card || typeof card !== "object") return "/?view=characters";
    if (typeof card.openUrl === "string" && card.openUrl.trim()) {
      return card.openUrl.trim();
    }
    if (card.kind === "protagonist") {
      return card.id
        ? `/?view=protagonist&protagonist=${encodeURIComponent(card.id)}`
        : "/?view=protagonist";
    }
    if (card.kind === "dossier" && card.id) {
      return `/?dossier=${encodeURIComponent(card.id)}`;
    }
    const ref = card.sourceRef || card.id;
    if (ref) {
      return `/?sourceRef=${encodeURIComponent(ref)}`;
    }
    return "/?view=characters";
  }

  function resolveCardPortraitUrl(card) {
    if (!card || typeof card !== "object") return "";
    const cardUrl = String(card.cardUrl || "").trim();
    if (cardUrl) return cardUrl;
    const key = String(card.portraitKey || "").trim();
    if (key) {
      return `/api/studio/portrait?key=${encodeURIComponent(key)}&variant=card`;
    }
    return String(card.portraitUrl || "").trim();
  }

  function resolveCardBackUrl(tier) {
    const theme = currentThemeName();
    if (tier >= 1 && tier <= 7) {
      return `/assets/card-back-tier${tier}-${theme}.webp`;
    }
    return `/assets/card-back-${theme}.webp`;
  }

  function normalizeShowcaseCard(raw, idx, featuredFallback) {
    if (!raw || typeof raw !== "object") return null;
    const name = String(raw.name || "").trim();
    if (!name) return null;
    const tier = clampTier(raw.tier);
    const kind = String(raw.kind || "tavern").trim() || "tavern";
    const revision = Number.isInteger(raw.revision) ? raw.revision : Number(raw.revision) || 0;
    const revisionLabel = String(raw.revisionLabel || "").trim()
      || (revision > 0 ? `修订 #${revision}` : "");
    const isFeatured = Boolean(raw.isFeatured) || (idx === 0 && Boolean(featuredFallback));
    return {
      id: String(raw.id || "").trim(),
      sourceRef: String(raw.sourceRef || "").trim(),
      branchId: String(raw.branchId || "main").trim() || "main",
      kind,
      name,
      subtitle: String(raw.subtitle || raw.tierLabel || formatTierFallback(tier) || "").trim(),
      tier,
      tierLabel: String(raw.tierLabel || formatTierFallback(tier) || "").trim(),
      portraitKey: String(raw.portraitKey || "").trim(),
      portraitUrl: String(raw.portraitUrl || "").trim(),
      cardUrl: String(raw.cardUrl || "").trim(),
      openUrl: resolveCardOpenUrl(raw),
      badge: String(raw.badge || "").trim(),
      revision,
      revisionLabel,
      summary: String(raw.summary || "").trim(),
      isFeatured,
    };
  }

  function normalizeShowcaseList(data) {
    if (!data || typeof data !== "object") return [];
    const hasFeatured = Boolean(data.featured && typeof data.featured === "object" && data.featured.name);
    if (Array.isArray(data.showcaseCards)) {
      const list = [];
      for (let i = 0; i < data.showcaseCards.length && list.length < MAX_SHOWCASE_CARDS; i += 1) {
        const card = normalizeShowcaseCard(data.showcaseCards[i], list.length, list.length === 0);
        if (card) list.push(card);
      }
      if (list.length > 0) return list;
      // 显式传空数组 [] 代表 0 角色新玩家空态；但若 featured 非空仍兜底兼容
      if (!hasFeatured) return [];
    }
    if (hasFeatured) {
      const card = normalizeShowcaseCard(data.featured, 0, true);
      return card ? [card] : [];
    }
    return [];
  }

  function buildCardNoteLabel(card, isPrimaryFeatured) {
    if (!card || typeof card !== "object") return "";
    if (isPrimaryFeatured || card.isFeatured) {
      if (card.kind === "dossier" || (card.kind === "protagonist" && card.revisionLabel)) {
        return card.revisionLabel
          ? `案头未竟之卷 · ${card.revisionLabel}`
          : "案头未竟之卷";
      }
      return card.name ? `案头常阅之卷 · ${card.name}` : "案头常阅之卷";
    }
    return card.revisionLabel
      ? `${card.name} · ${card.revisionLabel}`
      : `${card.name}`;
  }

  function normalizeLatestDraft(raw) {
    if (!raw || typeof raw !== "object") return null;
    const name = String(raw.name || "").trim();
    const openUrl = String(raw.openUrl || "").trim();
    if (!name || !openUrl) return null;
    return {
      kind: String(raw.kind || "").trim(),
      id: String(raw.id || "").trim(),
      name,
      revisionLabel: String(raw.revisionLabel || "").trim(),
      openUrl,
      kindLabel: String(raw.kindLabel || "").trim(),
      updatedAt: String(raw.updatedAt || "").trim(),
    };
  }

  function resolveDraftIcon(kind) {
    switch (String(kind || "").trim().toLowerCase()) {
      case "protagonist":
        return "compass";
      case "event":
        return "branch";
      case "expansion":
        return "castle";
      case "character":
      case "dossier":
      default:
        return "dossier";
    }
  }

  function renderLatestDraftActionHtml(draft, esc, icon) {
    if (!draft) return "";
    const iconName = resolveDraftIcon(draft.kind);
    const titleBits = [draft.kindLabel, draft.name, draft.revisionLabel].filter(Boolean);
    const titleAttr = titleBits.length ? ` title="${esc(titleBits.join(" · "))}"` : "";
    return `<a class="studio-action studio-action--primary codex-home-primary-cta"
       href="${esc(draft.openUrl)}"
       data-home-nav
       data-home-continue-draft="true"
       data-draft-kind="${esc(draft.kind)}"
       data-draft-id="${esc(draft.id)}"${titleAttr}>
      ${icon(iconName, 17)}
      <span class="codex-home-primary-cta-text">继续上次修订 ·《${esc(draft.name)}》</span>
    </a>`;
  }

  function formatPortalCount(key, counts) {
    if (!counts || typeof counts !== "object") return "";
    const bucket = counts[key];
    if (!bucket || typeof bucket !== "object") return "";
    const total = Number(bucket.total);
    const drafts = Number(bucket.drafts);
    if (Number.isFinite(drafts) && drafts > 0 && Number.isFinite(total) && total > 0) {
      return `${total} 卷 · ${drafts} 修订中`;
    }
    if (Number.isFinite(total) && total > 0) {
      return `${total} 卷`;
    }
    return "";
  }

  function buildColophonParts(counts) {
    if (!counts || typeof counts !== "object") return [];
    const parts = [];
    const chars = Number(counts.characters?.total);
    const prots = Number(counts.protagonists?.total);
    const evts = Number(counts.events?.total);
    const exps = Number(counts.expansions?.total);
    if (Number.isFinite(chars) && chars > 0) parts.push(`${chars} 卷角色`);
    if (Number.isFinite(prots) && prots > 0) parts.push(`${prots} 卷主控`);
    if (Number.isFinite(evts) && evts > 0) parts.push(`${evts} 篇事件`);
    if (Number.isFinite(exps) && exps > 0) parts.push(`${exps} 卷扩展`);
    return parts;
  }

  function formatColophon(counts) {
    const parts = buildColophonParts(counts);
    if (!parts.length) return "";
    return `馆藏 · ${parts.join(" · ")}`;
  }

  function renderColophonHtml(parts, esc) {
    if (!parts.length) return "";
    const items = [
      `<span class="codex-home-colophon-item codex-home-colophon-lead">馆藏</span>`,
      ...parts.map(item => `<span class="codex-home-colophon-sep" aria-hidden="true">·</span><span class="codex-home-colophon-item">${esc(item)}</span>`),
    ];
    return items.join("");
  }

  function formatPrefsMeta(counts) {
    const prefs = counts?.preferences;
    if (!prefs || typeof prefs !== "object") return "写作偏好、审阅标尺与 OC 灵感库";
    const rules = Number(prefs.rules);
    const motifs = Number(prefs.motifs);
    const bits = [];
    if (Number.isFinite(rules) && rules > 0) bits.push(`${rules} 条准则`);
    if (Number.isFinite(motifs) && motifs > 0) bits.push(`${motifs} 组母题`);
    return bits.length ? `${bits.join(" · ")} · 写作偏好与 OC 灵感库` : "写作偏好、审阅标尺与 OC 灵感库";
  }

  function renderDeskEmptyHtml(esc) {
    const backStyle = `--codex-tier-card-back: url('${resolveCardBackUrl(0)}');`;
    return `<div class="codex-home-desk-empty" data-home-desk-empty style="${esc(backStyle)}">
      ${buildEmptySigilSvg()}
      <p class="codex-home-empty-caption">案头尚无未竟之卷<br>星穹与棉纸已备，静候启笔</p>
    </div>`;
  }

  function renderShowcaseHtml(cards, activeIndex, esc) {
    const count = cards.length;
    const activeCard = cards[activeIndex] || cards[0];
    const isPrimary = activeIndex === 0 && Boolean(activeCard?.isFeatured);
    const noteLabel = buildCardNoteLabel(activeCard, isPrimary);
    const openUrl = resolveCardOpenUrl(activeCard);
    const summary = String(activeCard?.summary || "").trim();
    const multi = count > 1;

    const slotsHtml = cards.map((card, idx) => {
      const tier = clampTier(card.tier);
      const tierAttr = tier ? ` data-life-tier="${tier}"` : "";
      const backStyle = `--codex-tier-card-back: url('${resolveCardBackUrl(tier)}');`;
      const portraitUrl = resolveCardPortraitUrl(card);
      const cardOpenUrl = resolveCardOpenUrl(card);
      const isAct = idx === activeIndex;
      const ariaText = isAct
        ? `${card.name}，${buildCardNoteLabel(card, idx === 0 && card.isFeatured)}`
        : `切换查看 ${card.name}`;
      return `<div class="codex-home-card-slot" data-home-slot="${idx}" data-active="${isAct ? "true" : "false"}">
        <a class="gallery-poster codex-home-featured-card codex-home-showcase-card"
           href="${esc(cardOpenUrl)}"${tierAttr}
           style="${esc(backStyle)}"
           data-home-card-index="${idx}"
           ${isAct ? 'data-home-featured-open="true" data-active="true"' : 'data-active="false"'}
           draggable="false"
           aria-label="${esc(ariaText)}">
          <span class="gallery-art" aria-hidden="true">
            ${portraitUrl ? `<img alt="" decoding="async" fetchpriority="${idx === 0 ? "high" : "low"}" draggable="false" data-home-portrait="${esc(portraitUrl)}">` : ""}
          </span>
          <span class="gallery-caption">
            <strong class="gallery-name" title="${esc(card.name)}">${esc(card.name)}</strong>
            ${card.subtitle ? `<span class="gallery-subtitle" title="${esc(card.subtitle)}">${esc(card.subtitle)}</span>` : ""}
          </span>
          <span class="codex-home-depth-veil" aria-hidden="true"></span>
        </a>
      </div>`;
    }).join("");

    const dotsHtml = multi
      ? `<div class="codex-home-dots" role="tablist" aria-label="立绘展陈序号">
          ${cards.map((card, idx) => `
            <button type="button"
              class="codex-home-dot"
              data-home-dot="${idx}"
              data-active="${idx === activeIndex ? "true" : "false"}"
              aria-label="${esc(`切换至 ${card.name}`)}"
              aria-selected="${idx === activeIndex ? "true" : "false"}"></button>
          `).join("")}
        </div>`
      : "";

    return `<div class="codex-home-showcase" data-home-showcase data-card-count="${count}" tabindex="0" aria-label="馆藏立绘展台">
      <div class="codex-home-ecliptic-layer" aria-hidden="true">
        ${buildEclipticTrackSvg()}
      </div>
      <div class="codex-home-poster-stage" data-home-track>
        ${slotsHtml}
      </div>
    </div>
    <div class="codex-home-featured-note" data-home-note-wrap>
      <div class="codex-home-controls-row">
        ${multi ? `<button type="button" class="codex-home-step-btn" data-home-prev aria-label="上一卷"><span aria-hidden="true">‹</span></button>` : ""}
        <a class="codex-home-featured-link" href="${esc(openUrl)}" data-home-featured-open data-home-note-link>
          <span data-home-note-text>${esc(noteLabel)}</span>
          <span class="codex-home-featured-arrow" aria-hidden="true">→</span>
        </a>
        ${multi ? `<button type="button" class="codex-home-step-btn" data-home-next aria-label="下一卷"><span aria-hidden="true">›</span></button>` : ""}
      </div>
      ${dotsHtml}
      <p class="codex-home-featured-summary" data-home-note-summary ${summary ? `title="${esc(summary)}"` : "hidden"}>${esc(summary)}</p>
    </div>`;
  }

  function loadShowcasePortraits(deskEl) {
    const imgs = deskEl?.querySelectorAll?.("img[data-home-portrait]") || [];
    for (const img of imgs) {
      const src = img.dataset.homePortrait;
      if (!src) continue;
      delete img.dataset.homePortrait;
      const art = img.parentElement;
      const onLoaded = () => {
        if (art && art.isConnected) art.dataset.loaded = "true";
      };
      const onFailed = () => {
        if (img.isConnected) img.remove();
        if (art && art.isConnected) delete art.dataset.loaded;
      };
      img.addEventListener("load", onLoaded, { once: true });
      if (window.StudioReader && typeof window.StudioReader.loadPortraitImage === "function") {
        window.StudioReader.loadPortraitImage(img, src, "", onFailed);
      } else {
        img.addEventListener("error", onFailed, { once: true });
        img.src = src;
      }
    }
  }

  async function fetchHomeData(ctx, signal) {
    if (ctx && ctx.initialData && typeof ctx.initialData === "object") {
      return ctx.initialData;
    }
    if (ctx && typeof ctx.request === "function") {
      return ctx.request("home", { signal });
    }
    const response = await fetch("/api/studio/home", { cache: "no-store", signal });
    if (!response.ok) {
      throw new Error(`home request failed (${response.status})`);
    }
    return response.json();
  }

  function isPlainPrimaryClick(ev) {
    return ev.button === 0 && !ev.metaKey && !ev.ctrlKey && !ev.shiftKey && !ev.altKey;
  }

  function unmount() {
    if (typeof activeUnmount === "function") {
      const fn = activeUnmount;
      activeUnmount = null;
      fn();
    }
  }

  function mount(container, ctx = {}) {
    unmount();
    if (!container) return () => {};

    const esc = typeof ctx.esc === "function" ? ctx.esc : fallbackEsc;
    const icon = typeof ctx.cabinetIcon === "function" ? ctx.cabinetIcon : fallbackIcon;
    const ac = new AbortController();
    const { signal } = ac;

    let showcaseCards = [];
    let activeIndex = 0;
    let displayPhase = 0; // 连续浮点相位（驱动星环公转与折扇翻页插值）

    let isInViewport = true;
    let isHovered = false;
    let isDragging = false;
    let dragStartX = 0;
    let dragStartPhase = 0;
    let dragDistance = 0;
    let suppressNextClickUntil = 0;

    // 过渡动画状态（仅在切卡或夜间公转时启用单 RAF，停驻即 0 RAF）
    let stageRaf = 0;
    let lastOrbitTick = 0;
    let transitionState = null; // { from, to, startAt, duration }
    let dayAutoTimer = 0;

    // 指针微视差（停手 0.8s 后 0 RAF 休眠）
    let parallaxRaf = 0;
    let idleTimer = 0;
    let tiltRaf = 0;
    let lastMoveAt = 0;
    let curX = 0;
    let curY = 0;
    let targetX = 0;
    let targetY = 0;

    // 1. 立即同步呈现纯净双世界扉页与无缝四阁目录
    const rootEl = document.createElement("section");
    rootEl.className = "codex-home";
    rootEl.dataset.codexHome = "true";
    rootEl.setAttribute("aria-labelledby", "codex-home-title");

    rootEl.innerHTML = `
      <div class="codex-home-stage" data-home-stage>
        <div class="codex-home-night-stage" aria-hidden="true">
          <div class="codex-home-nebula"></div>
          <div class="codex-home-armillary-wrap">${buildArmillarySvg()}</div>
          <div class="codex-home-star-grid"></div>
        </div>
        <div class="codex-home-day-stage" aria-hidden="true">
          <div class="codex-home-watercolor"></div>
          <div class="codex-home-book-frame"></div>
          <div class="codex-home-ribbon"></div>
        </div>
        <div class="codex-home-hero">
          <div class="codex-home-editorial">
            <p class="codex-home-worldline" data-home-worldline>
              ${buildBrandAstrolabeSvg()}
              <span class="codex-home-worldline-glyph" aria-hidden="true"></span>
              <span class="codex-home-worldline-rule" aria-hidden="true"></span>
              <span data-home-worldline-text>静默书案 · 自由漫游</span>
            </p>
            <h1 id="codex-home-title" class="codex-home-title">命定织谱</h1>
            <div class="codex-home-divider" aria-hidden="true">
              <span class="codex-home-divider-diamond"></span>
            </div>
            <p class="codex-home-lead">观星成卷，织命入典。于深空星穹与冷压棉纸之间，安放你正在雕琢的角色、世界线与奇谭。</p>
            <div class="codex-home-actions" data-home-actions hidden></div>
            <p class="codex-home-colophon" data-home-colophon hidden></p>
          </div>
          <div class="codex-home-desk" data-home-desk>
            ${renderDeskEmptyHtml(esc)}
          </div>
        </div>
      </div>

      <div class="codex-home-corridor-wrap">
        <nav class="codex-home-corridor" aria-label="命定织谱四阁入口">
          ${PORTAL_SPECS.map((spec, idx) => `
            <a class="codex-home-portal" href="${esc(spec.href)}" data-home-nav data-home-portal="${esc(spec.key)}">
              <span class="codex-home-portal-tick" aria-hidden="true">
                <span class="codex-home-portal-star"></span>
                <span class="codex-home-portal-numeral">${ROMAN_NUMERALS[idx] || ""}</span>
              </span>
              <div class="codex-home-portal-head">
                <span class="codex-home-portal-title">
                  <span class="codex-home-portal-icon">${icon(spec.icon, 17)}</span>
                  <span>${esc(spec.label)}</span>
                </span>
                <span class="codex-home-portal-count" data-home-count="${esc(spec.key)}" hidden></span>
              </div>
              <p class="codex-home-portal-desc">${esc(spec.desc)}</p>
            </a>
          `).join("")}
        </nav>

        <footer class="codex-home-footnote">
          <a class="codex-home-prefs-link" href="/?view=preferences" data-home-nav>
            ${icon("scroll", 16)}
            <span>创作准则</span>
            <span class="codex-home-prefs-meta" data-home-prefs-meta>写作偏好、审阅标尺与 OC 灵感库</span>
            <span aria-hidden="true">→</span>
          </a>
          <p class="codex-home-motto">聊天构思创作 · 此间观展归档</p>
        </footer>
      </div>
    `;

    container.replaceChildren(rootEl);

    const stageEl = rootEl.querySelector("[data-home-stage]");
    const deskEl = rootEl.querySelector("[data-home-desk]");
    const actionsEl = rootEl.querySelector("[data-home-actions]");
    const worldlineTextEl = rootEl.querySelector("[data-home-worldline-text]");
    const colophonEl = rootEl.querySelector("[data-home-colophon]");
    const prefsMetaEl = rootEl.querySelector("[data-home-prefs-meta]");
    const armillaryOuterEl = rootEl.querySelector("[data-armillary-outer]");
    const armillaryMiddleEl = rootEl.querySelector("[data-armillary-middle]");

    // 2. 双世界立绘展陈几何布局（纯 GPU transform + opacity）
    function canRunMotion() {
      return !signal.aborted
        && !document.hidden
        && isInViewport
        && !isReducedMotion()
        && !isCompactViewport()
        && showcaseCards.length > 1;
    }

    function stopStageRaf() {
      if (stageRaf) {
        cancelAnimationFrame(stageRaf);
        stageRaf = 0;
      }
      lastOrbitTick = 0;
    }

    function clearDayAutoTimer() {
      if (dayAutoTimer) {
        clearTimeout(dayAutoTimer);
        dayAutoTimer = 0;
      }
    }

    function syncActiveCardMeta(nextIndex) {
      const count = showcaseCards.length;
      if (!count || !deskEl) return;
      const clamped = mod(nextIndex, count);
      const changed = clamped !== activeIndex;
      activeIndex = clamped;
      const card = showcaseCards[activeIndex];
      if (!card) return;

      const slots = deskEl.querySelectorAll?.("[data-home-slot]") || [];
      for (const slot of slots) {
        const idx = Number(slot.dataset.homeSlot);
        const isAct = idx === activeIndex;
        slot.dataset.active = isAct ? "true" : "false";
        const anchor = slot.querySelector?.("[data-home-card-index]");
        if (anchor) {
          anchor.dataset.active = isAct ? "true" : "false";
          if (isAct) {
            anchor.setAttribute("data-home-featured-open", "true");
            anchor.setAttribute("aria-label", `${card.name}，${buildCardNoteLabel(card, activeIndex === 0 && card.isFeatured)}`);
          } else {
            anchor.removeAttribute("data-home-featured-open");
            const c = showcaseCards[idx];
            if (c) anchor.setAttribute("aria-label", `切换查看 ${c.name}`);
          }
        }
      }

      const dots = deskEl.querySelectorAll?.("[data-home-dot]") || [];
      for (const dot of dots) {
        const isAct = Number(dot.dataset.homeDot) === activeIndex;
        dot.dataset.active = isAct ? "true" : "false";
        dot.setAttribute("aria-selected", isAct ? "true" : "false");
      }

      if (changed || !deskEl.dataset.metaSynced) {
        deskEl.dataset.metaSynced = "true";
        const noteLink = deskEl.querySelector?.("[data-home-note-link]");
        const noteText = deskEl.querySelector?.("[data-home-note-text]");
        const noteSummary = deskEl.querySelector?.("[data-home-note-summary]");
        const label = buildCardNoteLabel(card, activeIndex === 0 && card.isFeatured);
        const url = resolveCardOpenUrl(card);
        if (noteLink) noteLink.setAttribute("href", url);
        if (noteText) noteText.textContent = label;
        if (noteSummary) {
          const sum = String(card.summary || "").trim();
          noteSummary.textContent = sum;
          noteSummary.hidden = !sum;
          if (sum) noteSummary.setAttribute("title", sum);
          else noteSummary.removeAttribute("title");
        }
      }
    }

    function applyShowcaseGeometry() {
      const count = showcaseCards.length;
      if (!count || !deskEl) return;
      const trackEl = deskEl.querySelector?.("[data-home-track]");
      const slots = deskEl.querySelectorAll?.("[data-home-slot]") || [];
      if (!slots.length) return;

      const theme = currentThemeName();
      const compact = isCompactViewport();
      const rect = trackEl?.getBoundingClientRect?.() || { width: 520, height: 340 };
      const trackWidth = Math.max(240, Number(rect.width) || 520);

      // 移动端：居中单焦立绘展台（零拥挤、零扫幕）
      if (compact || count === 1) {
        const focusedIdx = count === 1 ? 0 : mod(Math.round(displayPhase), count);
        for (const slot of slots) {
          const idx = Number(slot.dataset.homeSlot);
          const isAct = idx === focusedIdx;
          slot.style.transform = isAct ? "translate3d(0px, 0px, 0px) scale(1)" : "translate3d(0px, 8px, 0px) scale(0.9)";
          slot.style.opacity = isAct ? "1" : "0";
          slot.style.zIndex = isAct ? "60" : "1";
          slot.style.pointerEvents = isAct ? "auto" : "none";
          slot.style.setProperty?.("--slot-shade", "0");
        }
        syncActiveCardMeta(focusedIdx);
        return;
      }

      const nearestIdx = mod(Math.round(displayPhase), count);
      syncActiveCardMeta(nearestIdx);

      if (theme === "night") {
        // ☽ 夜间《黄道星环 · 立绘公转》：独立 2D 透视层 + 严格按景深排序 z-index（零穿模、前景实底零透字）
        const rx = Math.max(122, Math.min(212, trackWidth * 0.37));
        const ry = Math.max(20, Math.min(34, rx * 0.165));
        const tiltY = -Math.min(28, rx * 0.135);

        const layoutItems = [];
        for (const slot of slots) {
          const idx = Number(slot.dataset.homeSlot);
          const rel = shortestWrappedDelta(displayPhase, idx, count);
          const theta = (rel / count) * Math.PI * 2;
          const sinT = Math.sin(theta);
          const cosT = Math.cos(theta);
          const depth = (cosT + 1) * 0.5; // 1 = 正前景, 0 = 最远背景
          layoutItems.push({ slot, idx, sinT, cosT, depth });
        }

        // 严格按景深升序赋予互不碰撞的层级，杜绝同层交错
        const sortedByDepth = [...layoutItems].sort((a, b) => {
          if (Math.abs(a.depth - b.depth) > 1e-4) return a.depth - b.depth;
          if (a.idx === nearestIdx) return 1;
          if (b.idx === nearestIdx) return -1;
          return a.idx - b.idx;
        });
        const zRankMap = new Map();
        sortedByDepth.forEach((item, rank) => {
          zRankMap.set(item.slot, 20 + rank * 12);
        });

        for (const item of layoutItems) {
          const { slot, sinT, cosT, depth } = item;
          const x = sinT * rx;
          const y = -cosT * ry + sinT * tiltY + 6;
          const scale = 0.58 + 0.42 * Math.pow(depth, 0.85);
          const rotY = sinT * -14;
          // 前/中景卡严格保持 opacity=1 实底不透出后卡文字；最远背环微降透明度并配合深空暗幕保留纵深
          const opacity = depth >= 0.42 ? 1 : (0.76 + 0.24 * (depth / 0.42));
          const shade = depth >= 0.42
            ? Math.max(0, (1 - depth) * 0.52)
            : (0.30 + (1 - depth / 0.42) * 0.34);
          const zIndex = zRankMap.get(slot) || (20 + Math.round(depth * 80));

          slot.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0px) perspective(980px) rotateY(${rotY.toFixed(2)}deg) scale(${scale.toFixed(3)})`;
          slot.style.opacity = opacity === 1 ? "1" : opacity.toFixed(3);
          slot.style.zIndex = String(zIndex);
          slot.style.pointerEvents = "auto";
          slot.style.setProperty?.("--slot-shade", shade.toFixed(3));
        }

        // 星盘外环/中环与公转相位同源缓转（无 CSS infinite，静定时零重绘）
        const deg = (displayPhase / count) * 360;
        if (armillaryOuterEl) {
          armillaryOuterEl.style.transform = `rotate(${(deg * 0.35).toFixed(2)}deg)`;
        }
        if (armillaryMiddleEl) {
          armillaryMiddleEl.style.transform = `rotate(${(-deg * 0.22).toFixed(2)}deg)`;
        }
      } else {
        // ☀ 日间《博物棉纸 · 水彩展卷折扇》：微弧扇面叠影展陈（全实底零透字 + 严格按前景排序 z-index）
        const maxWing = Math.max(1, Math.floor(count / 2));
        const maxSpread = Math.max(110, Math.min(220, trackWidth * 0.39));
        const stepX = Math.min(82, maxSpread / maxWing);

        const dayItems = [];
        for (const slot of slots) {
          const idx = Number(slot.dataset.homeSlot);
          const offset = shortestWrappedDelta(displayPhase, idx, count);
          const absOff = Math.abs(offset);
          dayItems.push({ slot, idx, offset, absOff });
        }

        const sortedDay = [...dayItems].sort((a, b) => {
          if (Math.abs(b.absOff - a.absOff) > 1e-4) return b.absOff - a.absOff;
          if (a.idx === nearestIdx) return 1;
          if (b.idx === nearestIdx) return -1;
          return a.idx - b.idx;
        });
        const dayZMap = new Map();
        sortedDay.forEach((item, rank) => {
          dayZMap.set(item.slot, 20 + rank * 12);
        });

        for (const item of dayItems) {
          const { slot, offset, absOff } = item;
          const x = offset * stepX;
          const y = absOff * absOff * 10 + absOff * 7 - 10;
          const rotZ = offset * 6.4;
          const scale = Math.max(0.73, 1 - absOff * 0.085);
          const shade = Math.min(0.42, absOff * 0.13);
          const zIndex = dayZMap.get(slot) || Math.max(10, 100 - Math.round(absOff * 14));

          slot.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0px) rotate(${rotZ.toFixed(2)}deg) scale(${scale.toFixed(3)})`;
          slot.style.opacity = "1";
          slot.style.zIndex = String(zIndex);
          slot.style.pointerEvents = "auto";
          slot.style.setProperty?.("--slot-shade", shade.toFixed(3));
        }
      }
    }

    function scheduleDayAutoTurn() {
      clearDayAutoTimer();
      if (!canRunMotion() || currentThemeName() !== "day" || isHovered || isDragging || transitionState) {
        return;
      }
      dayAutoTimer = window.setTimeout(() => {
        dayAutoTimer = 0;
        if (!canRunMotion() || currentThemeName() !== "day" || isHovered || isDragging) return;
        goToIndex(activeIndex + 1, { animate: true });
      }, DAY_AUTOTURN_MS);
    }

    function stepStage(now) {
      stageRaf = 0;
      if (signal.aborted || document.hidden || !isInViewport || showcaseCards.length <= 1) {
        transitionState = null;
        return;
      }

      // 1) 切卡平滑转正 / 展扇过渡优先
      if (transitionState) {
        const elapsed = now - transitionState.startAt;
        const progress = Math.min(1, elapsed / transitionState.duration);
        const eased = easeOutCubic(progress);
        displayPhase = transitionState.from + (transitionState.to - transitionState.from) * eased;
        applyShowcaseGeometry();
        if (progress < 1) {
          stageRaf = requestAnimationFrame(stepStage);
          return;
        }
        displayPhase = mod(transitionState.to, showcaseCards.length);
        transitionState = null;
        applyShowcaseGeometry();
        // 过渡完成后，按当前主题决定是否继续悠缓运行或休眠
        syncMotionLoop();
        return;
      }

      // 2) 夜间黄道星环受控节流公转（悬停/低动态/移动端/离屏立即归零）
      if (currentThemeName() === "night" && canRunMotion() && !isHovered && !isDragging) {
        if (!lastOrbitTick) {
          lastOrbitTick = now;
        } else if (now - lastOrbitTick >= ORBIT_FRAME_MS) {
          const dt = Math.min(120, now - lastOrbitTick);
          lastOrbitTick = now;
          const deltaPhase = (dt / ORBIT_FULL_TURN_MS) * showcaseCards.length;
          displayPhase = mod(displayPhase + deltaPhase, showcaseCards.length);
          applyShowcaseGeometry();
        }
        stageRaf = requestAnimationFrame(stepStage);
        return;
      }

      // 其余情形完全 0 RAF 休眠
      lastOrbitTick = 0;
    }

    function syncMotionLoop() {
      clearDayAutoTimer();
      if (transitionState && !signal.aborted && !document.hidden && isInViewport && !isReducedMotion() && !isCompactViewport()) {
        if (!stageRaf) stageRaf = requestAnimationFrame(stepStage);
        return;
      }
      if (!canRunMotion() || isHovered || isDragging) {
        stopStageRaf();
        return;
      }
      if (currentThemeName() === "night") {
        if (!stageRaf) {
          lastOrbitTick = 0;
          stageRaf = requestAnimationFrame(stepStage);
        }
      } else {
        stopStageRaf();
        scheduleDayAutoTurn();
      }
    }

    function goToIndex(rawIndex, { animate = true } = {}) {
      const count = showcaseCards.length;
      if (!count) return;
      const targetIdx = mod(rawIndex, count);
      if (!animate || isReducedMotion() || isCompactViewport() || document.hidden || !isInViewport || count === 1) {
        transitionState = null;
        stopStageRaf();
        displayPhase = targetIdx;
        applyShowcaseGeometry();
        syncMotionLoop();
        return;
      }
      const delta = shortestWrappedDelta(displayPhase, targetIdx, count);
      transitionState = {
        from: displayPhase,
        to: displayPhase + delta,
        startAt: performance.now(),
        duration: TRANSITION_MS,
      };
      clearDayAutoTimer();
      if (!stageRaf) {
        stageRaf = requestAnimationFrame(stepStage);
      }
    }

    // 3. 指针微视差（±6px，停手 0.8s 后 0 RAF 休眠，切后台/低动态静定）
    function stopParallaxRaf() {
      if (parallaxRaf) {
        cancelAnimationFrame(parallaxRaf);
        parallaxRaf = 0;
      }
    }

    function clearIdleTimer() {
      if (idleTimer) {
        clearTimeout(idleTimer);
        idleTimer = 0;
      }
    }

    function applyParallaxVars(x, y) {
      rootEl.style.setProperty("--home-px", `${x.toFixed(2)}px`);
      rootEl.style.setProperty("--home-py", `${y.toFixed(2)}px`);
    }

    function resetParallaxImmediately() {
      stopParallaxRaf();
      clearIdleTimer();
      curX = 0;
      curY = 0;
      targetX = 0;
      targetY = 0;
      applyParallaxVars(0, 0);
    }

    function stepParallax(now) {
      if (signal.aborted || document.hidden || !isInViewport || isReducedMotion() || isCompactViewport()) {
        resetParallaxImmediately();
        return;
      }
      curX += (targetX - curX) * 0.14;
      curY += (targetY - curY) * 0.14;
      applyParallaxVars(curX, curY);

      const settled = Math.abs(targetX - curX) < 0.04 && Math.abs(targetY - curY) < 0.04;
      const idleExpired = lastMoveAt > 0 && now - lastMoveAt >= IDLE_SLEEP_MS;
      if (settled || idleExpired) {
        if (settled) {
          curX = targetX;
          curY = targetY;
          applyParallaxVars(curX, curY);
        }
        parallaxRaf = 0;
        return;
      }
      parallaxRaf = requestAnimationFrame(stepParallax);
    }

    function wakeParallax() {
      if (!parallaxRaf && !signal.aborted && !document.hidden && isInViewport && !isReducedMotion() && !isCompactViewport()) {
        parallaxRaf = requestAnimationFrame(stepParallax);
      }
    }

    if (stageEl) {
      stageEl.addEventListener("pointermove", ev => {
        if (ev.pointerType === "touch" || document.hidden || !isInViewport || isReducedMotion() || isCompactViewport()) return;
        const rect = stageEl.getBoundingClientRect();
        if (rect.width < 10 || rect.height < 10) return;
        const nx = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
        const ny = Math.max(0, Math.min(1, (ev.clientY - rect.top) / rect.height));
        targetX = (nx - 0.5) * 2 * PARALLAX_MAX_X;
        targetY = (ny - 0.5) * 2 * PARALLAX_MAX_Y;
        lastMoveAt = performance.now();
        clearIdleTimer();
        idleTimer = window.setTimeout(() => {
          idleTimer = 0;
          stopParallaxRaf();
        }, IDLE_SLEEP_MS);
        wakeParallax();
      }, { passive: true, signal });

      stageEl.addEventListener("pointerleave", () => {
        if (isReducedMotion() || isCompactViewport()) {
          resetParallaxImmediately();
          return;
        }
        targetX = 0;
        targetY = 0;
        lastMoveAt = performance.now();
        clearIdleTimer();
        idleTimer = window.setTimeout(() => {
          idleTimer = 0;
          curX = 0;
          curY = 0;
          applyParallaxVars(0, 0);
          stopParallaxRaf();
        }, IDLE_SLEEP_MS);
        wakeParallax();
      }, { passive: true, signal });
    }

    // 4. 精准立绘卡悬停缓停、拖拽/触控滑动微拨与键盘切卡
    if (deskEl) {
      const SHOWCASE_CARD_SELECTOR = ".codex-home-showcase-card";

      function setCardHoverPaused(paused) {
        const next = Boolean(paused);
        if (isHovered === next) return;
        isHovered = next;
        if (isHovered) {
          clearDayAutoTimer();
          if (!transitionState) stopStageRaf();
        } else {
          syncMotionLoop();
        }
      }

      deskEl.addEventListener("pointerover", ev => {
        if (ev.pointerType === "touch") return;
        const card = ev.target?.closest?.(SHOWCASE_CARD_SELECTOR);
        if (!card) return;
        setCardHoverPaused(true);
      }, { passive: true, signal });

      deskEl.addEventListener("pointerout", ev => {
        if (ev.pointerType === "touch") return;
        const fromCard = ev.target?.closest?.(SHOWCASE_CARD_SELECTOR);
        if (!fromCard) return;
        const toCard = ev.relatedTarget?.closest?.(SHOWCASE_CARD_SELECTOR);
        if (toCard) return;
        setCardHoverPaused(false);
      }, { passive: true, signal });

      deskEl.addEventListener("pointerdown", ev => {
        if (showcaseCards.length <= 1) return;
        if (ev.button !== undefined && ev.button !== 0) return;
        if (ev.target?.closest?.("button, [data-home-note-link]")) return;
        if (!ev.target?.closest?.("[data-home-showcase]")) return;
        isDragging = true;
        dragStartX = ev.clientX;
        dragStartPhase = displayPhase;
        dragDistance = 0;
        transitionState = null;
        clearDayAutoTimer();
        stopStageRaf();
      }, { passive: true, signal });

      const dragTarget = typeof window.addEventListener === "function" ? window : document;

      dragTarget.addEventListener("pointermove", ev => {
        if (!isDragging || signal.aborted) return;
        const dx = ev.clientX - dragStartX;
        dragDistance = Math.max(dragDistance, Math.abs(dx));
        if (isCompactViewport()) return;
        const sensitivity = currentThemeName() === "night" ? 135 : 115;
        displayPhase = mod(dragStartPhase - dx / sensitivity, showcaseCards.length);
        applyShowcaseGeometry();
      }, { passive: true, signal });

      const finishDrag = ev => {
        if (!isDragging) return;
        isDragging = false;
        const dx = (ev?.clientX ?? dragStartX) - dragStartX;
        if (dragDistance > 8) {
          suppressNextClickUntil = performance.now() + 260;
        }
        if (isCompactViewport()) {
          if (Math.abs(dx) >= 32) {
            goToIndex(dx < 0 ? activeIndex + 1 : activeIndex - 1, { animate: false });
          }
          return;
        }
        const snapped = mod(Math.round(displayPhase), showcaseCards.length);
        goToIndex(snapped, { animate: dragDistance > 8 });
      };

      dragTarget.addEventListener("pointerup", finishDrag, { passive: true, signal });
      dragTarget.addEventListener("pointercancel", finishDrag, { passive: true, signal });

      deskEl.addEventListener("keydown", ev => {
        if (showcaseCards.length <= 1) return;
        if (ev.key === "ArrowLeft") {
          ev.preventDefault();
          goToIndex(activeIndex - 1, { animate: true });
        } else if (ev.key === "ArrowRight") {
          ev.preventDefault();
          goToIndex(activeIndex + 1, { animate: true });
        }
      }, { signal });
    }

    // 5. 案头主角卡 3D 阻尼微倾兜底（当 codex-motion.js 未接管时自动生效，离卡回弹后 0 RAF）
    function stopTiltRaf() {
      if (tiltRaf) {
        cancelAnimationFrame(tiltRaf);
        tiltRaf = 0;
      }
    }

    function bindFallbackCardTilt() {
      if (window.__codexMotionMounted || !deskEl) return;
      let rx = 0;
      let ry = 0;
      let tx = 0;
      let ty = 0;
      let activeCard = null;

      function tickTilt() {
        if (signal.aborted || !activeCard || !activeCard.isConnected || document.hidden || isReducedMotion() || isCompactViewport()) {
          if (activeCard && activeCard.isConnected) {
            activeCard.style.setProperty("--rx", "0deg");
            activeCard.style.setProperty("--ry", "0deg");
          }
          rx = 0;
          ry = 0;
          tx = 0;
          ty = 0;
          tiltRaf = 0;
          return;
        }
        rx += (tx - rx) * 0.16;
        ry += (ty - ry) * 0.16;
        activeCard.style.setProperty("--rx", `${rx.toFixed(3)}deg`);
        activeCard.style.setProperty("--ry", `${ry.toFixed(3)}deg`);
        if (Math.abs(tx - rx) < 0.02 && Math.abs(ty - ry) < 0.02) {
          rx = tx;
          ry = ty;
          activeCard.style.setProperty("--rx", `${rx.toFixed(3)}deg`);
          activeCard.style.setProperty("--ry", `${ry.toFixed(3)}deg`);
          tiltRaf = 0;
          return;
        }
        tiltRaf = requestAnimationFrame(tickTilt);
      }

      deskEl.addEventListener("pointermove", ev => {
        if (ev.pointerType === "touch" || document.hidden || isReducedMotion() || isCompactViewport() || isDragging) return;
        const card = ev.target?.closest?.('.codex-home-featured-card[data-active="true"]');
        if (!card) return;
        activeCard = card;
        const rect = card.getBoundingClientRect();
        if (rect.width < 10 || rect.height < 10) return;
        const px = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
        const py = Math.max(0, Math.min(1, (ev.clientY - rect.top) / rect.height));
        const mult = currentThemeName() === "night" ? 8 : 5.5;
        ty = (px - 0.5) * mult;
        tx = (py - 0.5) * -(mult - 1);
        card.style.setProperty("--mx", `${(px * 100).toFixed(1)}%`);
        card.style.setProperty("--my", `${(py * 100).toFixed(1)}%`);
        if (!tiltRaf) tiltRaf = requestAnimationFrame(tickTilt);
      }, { passive: true, signal });

      deskEl.addEventListener("pointerout", ev => {
        const card = ev.target?.closest?.(".codex-home-featured-card");
        if (!card || (ev.relatedTarget && card.contains(ev.relatedTarget))) return;
        activeCard = card;
        tx = 0;
        ty = 0;
        if (!tiltRaf && !isReducedMotion() && !isCompactViewport()) {
          tiltRaf = requestAnimationFrame(tickTilt);
        }
      }, { passive: true, signal });
    }

    bindFallbackCardTilt();

    // 6. 可见性、离屏 IntersectionObserver、视口尺寸、低动态偏好与主题切换守卫
    function syncVisibility() {
      if (document.hidden) {
        rootEl.dataset.homePaused = "true";
        transitionState = null;
        stopStageRaf();
        clearDayAutoTimer();
        stopParallaxRaf();
        stopTiltRaf();
        clearIdleTimer();
      } else {
        delete rootEl.dataset.homePaused;
        syncMotionLoop();
      }
    }

    document.addEventListener("visibilitychange", syncVisibility, { signal });
    syncVisibility();

    const intersectionObserver = typeof IntersectionObserver === "function"
      ? new IntersectionObserver(entries => {
        const entry = entries[0];
        if (!entry) return;
        isInViewport = entry.isIntersecting;
        if (!isInViewport) {
          transitionState = null;
          stopStageRaf();
          clearDayAutoTimer();
          stopParallaxRaf();
        } else {
          syncMotionLoop();
        }
      }, { threshold: 0.05 })
      : null;
    intersectionObserver?.observe(rootEl);

    const resizeObserver = typeof ResizeObserver === "function" && stageEl
      ? new ResizeObserver(() => {
        applyShowcaseGeometry();
        syncMotionLoop();
      })
      : null;
    if (resizeObserver && stageEl) resizeObserver.observe(stageEl);

    const reducedMq = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    reducedMq?.addEventListener?.("change", () => {
      if (isReducedMotion()) {
        transitionState = null;
        stopStageRaf();
        clearDayAutoTimer();
        resetParallaxImmediately();
        stopTiltRaf();
        displayPhase = activeIndex;
        applyShowcaseGeometry();
      } else {
        syncMotionLoop();
      }
    }, { signal });

    const compactMq = window.matchMedia?.("(max-width: 767.98px)");
    compactMq?.addEventListener?.("change", () => {
      transitionState = null;
      displayPhase = activeIndex;
      applyShowcaseGeometry();
      syncMotionLoop();
    }, { signal });

    function syncShowcaseCardBackTheme() {
      if (!deskEl) return;
      const emptyEl = deskEl.querySelector?.("[data-home-desk-empty]");
      if (emptyEl) {
        emptyEl.style.setProperty("--codex-tier-card-back", `url('${resolveCardBackUrl(0)}')`);
      }
      const cards = deskEl.querySelectorAll?.(".codex-home-featured-card") || [];
      for (const el of cards) {
        const idx = Number(el.dataset.homeCardIndex);
        const card = showcaseCards[idx];
        const tier = clampTier(card?.tier);
        el.style.setProperty("--codex-tier-card-back", `url('${resolveCardBackUrl(tier)}')`);
      }
    }

    const attrObserver = typeof MutationObserver === "function"
      ? new MutationObserver(() => {
        if (isReducedMotion()) {
          transitionState = null;
          stopStageRaf();
          clearDayAutoTimer();
          resetParallaxImmediately();
          stopTiltRaf();
        }
        syncShowcaseCardBackTheme();
        displayPhase = activeIndex;
        applyShowcaseGeometry();
        syncMotionLoop();
      })
      : null;

    attrObserver?.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme", "data-motion"],
    });

    // 7. 导航与立绘直开 CodexSheet 事件委托
    function openShowcaseCard(card, ev) {
      if (!card) return;
      const openUrl = resolveCardOpenUrl(card);
      if (card.kind === "protagonist") {
        if (typeof ctx.navigate === "function") {
          ev.preventDefault();
          ctx.navigate(openUrl);
        }
        return;
      }
      if (typeof ctx.openCharacterInSheet === "function") {
        ev.preventDefault();
        const target = card.kind === "dossier"
          ? {
            dossierId: card.id,
            branchId: card.branchId || "main",
            title: card.name,
            name: card.name,
          }
          : {
            sourceRef: card.sourceRef || card.id,
            title: card.name,
            name: card.name,
          };
        ctx.openCharacterInSheet(target, { baseUrl: "/" });
        return;
      }
      if (typeof ctx.navigate === "function") {
        ev.preventDefault();
        ctx.navigate(openUrl);
      }
    }

    rootEl.addEventListener("click", ev => {
      if (performance.now() < suppressNextClickUntil) {
        ev.preventDefault();
        return;
      }

      const prevBtn = ev.target?.closest?.("[data-home-prev]");
      if (prevBtn) {
        ev.preventDefault();
        goToIndex(activeIndex - 1, { animate: true });
        return;
      }

      const nextBtn = ev.target?.closest?.("[data-home-next]");
      if (nextBtn) {
        ev.preventDefault();
        goToIndex(activeIndex + 1, { animate: true });
        return;
      }

      const dotBtn = ev.target?.closest?.("[data-home-dot]");
      if (dotBtn) {
        ev.preventDefault();
        const idx = Number(dotBtn.dataset?.homeDot ?? dotBtn.getAttribute?.("data-home-dot"));
        if (Number.isInteger(idx)) goToIndex(idx, { animate: true });
        return;
      }

      // 卡片点击：非当前主焦卡先平滑转正，当前主焦卡直开 CodexSheet
      const cardAnchor = ev.target?.closest?.("[data-home-card-index]");
      if (cardAnchor && showcaseCards.length) {
        if (!isPlainPrimaryClick(ev)) return;
        const idx = Number(cardAnchor.dataset?.homeCardIndex ?? cardAnchor.getAttribute?.("data-home-card-index"));
        if (Number.isInteger(idx) && idx !== activeIndex && showcaseCards.length > 1) {
          ev.preventDefault();
          goToIndex(idx, { animate: true });
          return;
        }
        openShowcaseCard(showcaseCards[activeIndex], ev);
        return;
      }

      // 续卷铭签或旧契约 [data-home-featured-open] 点击直开当前主焦卡
      const featuredAnchor = ev.target?.closest?.("[data-home-featured-open]");
      if (featuredAnchor && showcaseCards.length) {
        if (!isPlainPrimaryClick(ev)) return;
        openShowcaseCard(showcaseCards[activeIndex] || showcaseCards[0], ev);
        return;
      }

      const navAnchor = ev.target?.closest?.("a[data-home-nav]");
      if (navAnchor && isPlainPrimaryClick(ev)) {
        const href = navAnchor.getAttribute("href");
        if (href) {
          if (typeof ctx.navigate === "function") {
            ev.preventDefault();
            ctx.navigate(href);
          } else if (typeof window.StudioRouter?.navigate === "function") {
            ev.preventDefault();
            window.StudioRouter.navigate(href);
          }
        }
      }
    }, { signal });

    // 8. 填注聚合数据（支持 showcaseCards、旧版 featured 降级与 0 角色空态）
    function applyHomeData(data) {
      if (signal.aborted || !data || typeof data !== "object") return;

      if (worldlineTextEl) {
        worldlineTextEl.textContent = buildWorldlineText(data.activeWorldline);
      }

      const latestDraft = normalizeLatestDraft(data.latestDraft);
      if (actionsEl) {
        if (latestDraft) {
          actionsEl.innerHTML = renderLatestDraftActionHtml(latestDraft, esc, icon);
          actionsEl.hidden = false;
        } else {
          actionsEl.innerHTML = "";
          actionsEl.hidden = true;
        }
      }

      const counts = data.counts || null;
      if (colophonEl) {
        const parts = buildColophonParts(counts);
        const colophonText = formatColophon(counts);
        colophonEl.textContent = colophonText;
        if (parts.length) {
          colophonEl.innerHTML = renderColophonHtml(parts, esc);
        }
        colophonEl.hidden = !parts.length;
      }

      for (const spec of PORTAL_SPECS) {
        const countEl = rootEl.querySelector(`[data-home-count="${spec.key}"]`);
        if (!countEl) continue;
        const text = formatPortalCount(spec.key, counts);
        countEl.textContent = text;
        countEl.hidden = !text;
      }

      if (prefsMetaEl) {
        prefsMetaEl.textContent = formatPrefsMeta(counts);
      }

      showcaseCards = normalizeShowcaseList(data);
      activeIndex = 0;
      displayPhase = 0;
      isHovered = false;
      transitionState = null;
      stopStageRaf();
      clearDayAutoTimer();

      if (deskEl) {
        delete deskEl.dataset.metaSynced;
        if (showcaseCards.length > 0) {
          deskEl.innerHTML = renderShowcaseHtml(showcaseCards, 0, esc);
          loadShowcasePortraits(deskEl);
          applyShowcaseGeometry();
          syncMotionLoop();
        } else {
          deskEl.innerHTML = renderDeskEmptyHtml(esc);
        }
      }
    }

    fetchHomeData(ctx, signal)
      .then(applyHomeData)
      .catch(() => {
        /* 静默降级：保留纯净双世界扉页与无缝四阁目录 */
      });

    const cleanup = () => {
      ac.abort();
      transitionState = null;
      stopStageRaf();
      clearDayAutoTimer();
      stopParallaxRaf();
      stopTiltRaf();
      clearIdleTimer();
      attrObserver?.disconnect();
      intersectionObserver?.disconnect();
      resizeObserver?.disconnect();
    };

    activeUnmount = cleanup;
    return cleanup;
  }

  window.CodexHome = Object.freeze({ mount, unmount });
})();
