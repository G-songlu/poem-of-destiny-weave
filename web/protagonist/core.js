(function () {
  "use strict";
  const TIER_ORDINALS = "一二三四五六七";
  const TIER_NAMES = ["普通", "中坚", "精英", "史诗", "传说", "神话", "神祇"];
  const ATTR_NAMES = ["力量", "敏捷", "体质", "智力", "精神"];

  const STATUS_META = {
    drafting: { label: "构思中", tone: "amber" },
    ready: { label: "已就绪", tone: "green" },
    playing: { label: "游玩中", tone: "blue" },
    archived: { label: "已归档", tone: "" },
  };

  const ORIGIN_LABELS = {
    official_based: "改写自官方开局",
    archive_based: "引自开局档案馆",
    original: "原创开场白",
  };

  const VISIBILITY_META = {
    public: { label: "公开可见", short: "公开可见", tone: "amber" },
    discerning: { label: "识货可辨", short: "识货可辨", tone: "blue" },
    hidden: { label: "隐秘不露 · 心之壁", short: "隐秘不露", tone: "violet" },
  };

  const CAUSAL_GROUPS = [
    ["equipment", "装备"],
    ["asset", "资产"],
    ["skill", "技能"],
    ["item", "道具"],
    ["ascension", "登神"],
    ["partner", "同行伙伴"],
    ["identity", "身份"],
    ["other", "其他"],
  ];

  const RARITY_ZH = {
    common: "普通",
    uncommon: "优良",
    rare: "稀有",
    epic: "史诗",
    legendary: "传说",
    mythic: "神话",
    only: "唯一",
    unique: "唯一",
    普通: "普通",
    优良: "优良",
    稀有: "稀有",
    史诗: "史诗",
    传说: "传说",
    神话: "神话",
    唯一: "唯一",
  };

  const INJECTION_LABELS = [
    ["equipment", "装备"],
    ["item", "道具"],
    ["asset", "资产"],
    ["skill", "技能"],
    ["partner", "同行伙伴"],
  ];

  const DETAIL_TABS = [
    ["persona", "人物设定"],
    ["combat", "战斗构筑"],
    ["opening", "开场白与因果"],
    ["growth", "成长与归档"],
  ];

  const SAVE_DETAIL_TABS = [
    ["persona", "人物设定"],
    ["combat", "战斗构筑"],
    ["opening", "开场白与因果"],
    ["growth", "成长与归档"],
  ];

  const TAB_ALIASES = {
    persona: "persona",
    profile: "persona",
    "人物设定": "persona",
    "人物与演绎": "persona",
    combat: "combat",
    build: "combat",
    arsenal: "combat",
    skills: "combat",
    "战斗构筑": "combat",
    "战斗构筑与持有": "combat",
    opening: "opening",
    causal: "opening",
    "开场白与因果": "opening",
    growth: "growth",
    rumors: "growth",
    archive: "growth",
    legacy: "growth",
    "成长与归档": "growth",
  };

  function normalizeProtagonistTab(rawTab, fallback = "persona") {
    const key = cleanText(rawTab).toLowerCase();
    return TAB_ALIASES[key] || fallback;
  }

  function resolveActiveVersion(protagonist) {
    const versions = asList(protagonist?.versions);
    if (!versions.length) return null;
    const activeId = cleanText(protagonist?.active_version_id || protagonist?.activeVersionId);
    if (activeId) {
      const matched = versions.find(ver => cleanText(ver?.version_id) === activeId);
      if (matched) return matched;
    }
    return versions[versions.length - 1] || null;
  }

  function formatRevisionLabel(protagonist) {
    const versions = asList(protagonist?.versions);
    const activeId = cleanText(protagonist?.active_version_id || protagonist?.activeVersionId);
    if (activeId && versions.length) {
      const idx = versions.findIndex(ver => cleanText(ver?.version_id) === activeId);
      if (idx >= 0) {
        const ver = versions[idx];
        const verRev = Number(ver?.revision);
        if (Number.isInteger(verRev) && verRev >= 1) return `修订 #${verRev}`;
        const verLabel = cleanText(ver?.version_label);
        const vm = verLabel.match(/v\d+\.(\d+)/i);
        if (vm) return `修订 #${Number(vm[1]) || (idx + 1)}`;
        return verLabel || `修订 #${idx + 1}`;
      }
    }
    const rev = Number(protagonist?.revision);
    if (Number.isInteger(rev) && rev >= 1) return `修订 #${rev}`;
    const raw = cleanText(protagonist?.version_label);
    const m = raw.match(/v\d+\.(\d+)/i);
    if (m) return `修订 #${Number(m[1]) || 1}`;
    return raw || "修订 #1";
  }

  const JOURNAL = {
    rumor: {
      group: "rumor_pool", title: "慢燃风闻池", singular: "风闻", icon: "compass", key: "state",
      heading: "title", body: "summary", states: {
        idea: ["构想留档", "仅保存在本地档案"], rumor: ["暗埋风声", "仅作闲谈，人物不会催促"],
        ready: ["允许推进", "主角靠近或打听时自然展开"], active: ["进行中", "作为正在发生的剧情"],
        done: ["已完结", "随书归档，默认关闭"],
      },
    },
    decision: {
      group: "decision_ledger", title: "决策防遗忘台账", singular: "决策", icon: "scroll", key: "status",
      heading: "topic", body: "decision", states: {
        pending: ["待定", "留待商议"], confirmed: ["已拍板生效", "随本局世界书导出"],
        implemented: ["已实现", "已在剧情中兑现"], discarded: ["已废弃", "已经放下的决定"],
        superseded: ["已调整替换", "留存旧约定"], archived: ["已归档", "仅供回顾"],
      },
    },
  };

  function proIcon(name, size = 18, className = "pro-icon") {
    return window.StudioIcons ? window.StudioIcons.icon(name, size, className) : "";
  }

  function renderPageBanner({ eyebrow, title, metaHtml = "", lead = "" }) {
    if (typeof window.StudioControls?.pageBanner === "function") {
      try {
        const out = window.StudioControls.pageBanner({
          eyebrow,
          title,
          subtitle: lead,
          extraClass: "pro-banner",
          realm: "protagonist",
        });
        if (typeof out === "string" && out.includes("<h1")) {
          if (metaHtml && !out.includes("pro-banner-meta")) {
            return out.replace(/<\/(section|header|div)>\s*$/i, `${metaHtml}</$1>`);
          }
          return out;
        }
      } catch {
        /* 退回标准同款 .studio-banner */
      }
    }
    return `<section class="page-heading studio-banner pro-banner">
      <p class="cabinet-eyebrow">${defaultEsc(eyebrow)}</p>
      <h1>${defaultEsc(title)}</h1>
      ${metaHtml}
      ${lead ? `<p class="pro-banner-lead">${defaultEsc(lead)}</p>` : ""}
    </section>`;
  }

  function formatNumber(value) {
    const num = Number(value);
    if (value != null && value !== "" && Number.isFinite(num)) {
      return num.toLocaleString("zh-CN");
    }
    return cleanText(value);
  }

  function trimFixedDecimals(value, digits = 2) {
    return value
      .toFixed(digits)
      .replace(/(\.\d*?[1-9])0+$/, "$1")
      .replace(/\.0+$/, "");
  }

  function parseCurrencyValue(raw) {
    if (raw == null || raw === "") return null;
    let num = null;
    let suffix = "";
    if (typeof raw === "number") {
      if (!Number.isFinite(raw)) return null;
      num = raw;
    } else if (typeof raw === "string") {
      const text = raw.trim();
      if (!text) return null;
      const match = text.match(/^([+-]?(?:\d[\d,]*)(?:\.\d+)?)\s*(.*)$/);
      if (!match) return null;
      const parsed = Number(match[1].replace(/,/g, ""));
      if (!Number.isFinite(parsed)) return null;
      num = parsed;
      suffix = match[2].trim();
    } else {
      return null;
    }
    const abs = Math.abs(num);
    const sign = num < 0 ? "-" : "";
    const exactNum = formatNumber(num);
    let compactNum;
    if (abs < 100_000_000) {
      compactNum = exactNum;
    } else if (abs < 1_000_000_000_000) {
      const yi = abs / 100_000_000;
      if (Number(yi.toFixed(2)) >= 10000) {
        compactNum = `${sign}${trimFixedDecimals(abs / 1_000_000_000_000, 2)} 万亿`;
      } else {
        compactNum = `${sign}${trimFixedDecimals(yi, 2)} 亿`;
      }
    } else {
      compactNum = `${sign}${trimFixedDecimals(abs / 1_000_000_000_000, 2)} 万亿`;
    }
    const compact = suffix ? `${compactNum} ${suffix}` : compactNum;
    const exact = suffix ? `${exactNum} ${suffix}` : exactNum;
    return { num, suffix, compact, exact };
  }

  function formatCompactCurrency(raw) {
    const parsed = parseCurrencyValue(raw);
    return parsed ? parsed.compact : cleanText(raw);
  }

  function formatRichText(value) {
    if (value == null) return "";
    if (typeof value === "string" || Number.isFinite(value)) return cleanText(value);
    if (Array.isArray(value)) {
      return value.map(item => {
        if (typeof item === "string" || Number.isFinite(item)) return cleanText(item);
        if (item && typeof item === "object") {
          const head = cleanText(item.date || item.title || item.name || item.label || item.key);
          const body = cleanText(item.description || item.desc || item.text || item.value || item.event || item.summary);
          if (head && body) return `${head}：${body}`;
          return head || body || Object.entries(item).map(([k, v]) => `${k}：${formatRichText(v)}`).filter(Boolean).join(" · ");
        }
        return "";
      }).filter(Boolean).join("\n");
    }
    if (typeof value === "object") {
      return Object.entries(value)
        .map(([k, v]) => {
          const txt = formatRichText(v);
          return txt ? `${k}：${txt}` : "";
        })
        .filter(Boolean)
        .join("\n");
    }
    return "";
  }

  function basenameText(pathStr) {
    const raw = cleanText(pathStr);
    if (!raw) return "";
    return raw.split(/[\\/]/).pop() || raw;
  }

  const DATE_FORMAT = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });

  let toastNode = null;
  let toastTimer = null;

  function defaultEsc(value) {
    return String(value ?? "").replace(/[&<>"']/g, ch => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[ch]);
  }

  function defaultQuery(values) {
    return new URLSearchParams(
      Object.entries(values || {}).filter(([, val]) => val != null && val !== "")
    ).toString();
  }

  async function defaultRequest(endpoint, { params, body, signal, method = "POST" } = {}) {
    const qs = params ? defaultQuery(params) : "";
    const url = `/api/studio/${endpoint}${qs ? `?${qs}` : ""}`;
    const response = await fetch(url, body ? {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    } : { cache: "no-store", signal });
    const data = await response.json();
    if (!response.ok) {
      const error = new Error(data?.error || "暂时无法读取本地档案。");
      error.status = response.status;
      throw error;
    }
    return data;
  }

  function cleanText(value) {
    return typeof value === "string" || Number.isFinite(value) ? String(value).trim() : "";
  }

  function asList(value) {
    return Array.isArray(value) ? value : [];
  }

  function searchable(value) {
    return String(value ?? "").normalize("NFKC").toLocaleLowerCase("zh-CN");
  }

  function formatDate(value) {
    if (!value) return "";
    const d = new Date(value);
    return Number.isFinite(d.getTime()) ? DATE_FORMAT.format(d) : cleanText(value);
  }

  function tierNumber(value, fallbackLevel) {
    if (typeof value === "number" && Number.isInteger(value) && value >= 1 && value <= 7) return value;
    const raw = cleanText(value);
    if (raw) {
      const n = Number(raw);
      if (Number.isInteger(n) && n >= 1 && n <= 7) return n;
      const cnMatch = raw.match(/第([一二三四五六七1-7])/);
      if (cnMatch) {
        const idx = TIER_ORDINALS.indexOf(cnMatch[1]);
        if (idx >= 0) return idx + 1;
        const digit = Number(cnMatch[1]);
        if (digit >= 1 && digit <= 7) return digit;
      }
      if (/普通|凡人/.test(raw)) return 1;
      if (/中坚|超凡/.test(raw)) return 2;
      if (/精英|精锐/.test(raw)) return 3;
      if (/史诗|要素/.test(raw)) return 4;
      if (/传说|权能/.test(raw)) return 5;
      if (/神话|法则/.test(raw)) return 6;
      if (/神祇|神位|神阶|神明/.test(raw)) return 7;
    }
    const lv = Number(fallbackLevel);
    if (Number.isFinite(lv) && lv >= 1) {
      return Math.max(1, Math.min(7, Math.floor((lv - 1) / 4) + 1));
    }
    return 0;
  }

  function tierLabel(tier) {
    const n = tierNumber(tier);
    if (!n) return "";
    return `第${TIER_ORDINALS[n - 1]}层级 · ${TIER_NAMES[n - 1]}`;
  }

  function normalizeVisibility(raw) {
    const key = cleanText(raw).toLowerCase();
    if (Object.hasOwn(VISIBILITY_META, key)) return key;
    if (/公开/.test(key)) return "public";
    if (/识货|辨识/.test(key)) return "discerning";
    if (/隐秘|心之壁|隐藏/.test(key)) return "hidden";
    return "discerning";
  }

  function normalizeRarity(raw) {
    const key = cleanText(raw);
    return RARITY_ZH[key] || RARITY_ZH[key.toLowerCase()] || key;
  }

  function astrolabeSvg(size = 108, className = "gallery-astrolabe") {
    return `<svg class="${className}" width="${size}" height="${size}" viewBox="0 0 108 108" fill="none" stroke="currentColor" focusable="false" aria-hidden="true">
      <circle cx="54" cy="54" r="46" opacity=".26"/><circle cx="54" cy="54" r="39" stroke-dasharray="1 5" opacity=".62"/>
      <circle cx="54" cy="54" r="31" opacity=".32"/><circle cx="54" cy="54" r="17" opacity=".54"/>
      <ellipse cx="54" cy="54" rx="50" ry="23" transform="rotate(-32 54 54)" opacity=".62"/>
      <path d="M54 6v12m0 72v12M6 54h12m72 0h12M26 26l7 7m42 42 7 7m0-56-7 7M33 75l-7 7" opacity=".48"/>
      <path d="M54 32l4 17 18 5-18 5-4 17-4-17-18-5 18-5Z" fill="currentColor" fill-opacity=".16"/>
      <circle cx="54" cy="54" r="2" fill="currentColor"/>
    </svg>`;
  }

  function showToast(message, tone = "normal") {
    if (!message) return;
    if (!toastNode || !toastNode.isConnected) {
      toastNode = document.createElement("div");
      toastNode.className = "pro-toast";
      toastNode.setAttribute("role", "status");
      toastNode.setAttribute("aria-live", "polite");
      document.body.append(toastNode);
    }
    toastNode.dataset.tone = tone;
    toastNode.textContent = message;
    toastNode.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      if (toastNode) toastNode.hidden = true;
    }, 3200);
  }

  async function copyText(text, label = "内容") {
    const content = String(text ?? "");
    if (!content.trim()) {
      showToast(`暂无可复制的${label}。`, "error");
      return false;
    }
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(content);
      } else {
        const helper = document.createElement("textarea");
        helper.value = content;
        helper.setAttribute("readonly", "");
        helper.style.position = "fixed";
        helper.style.opacity = "0";
        document.body.append(helper);
        helper.select();
        document.execCommand("copy");
        helper.remove();
      }
      showToast(`已复制${label}。`, "success");
      return true;
    } catch {
      showToast(`复制${label}失败，请手动选中复制。`, "error");
      return false;
    }
  }

  function bindLazyImages(root, { observe = false, rootContainer = null } = {}) {
    if (!root) return;
    const images = [...root.querySelectorAll("img[data-pro-src]")];
    const loadOne = img => {
      const primary = img.dataset.proSrc;
      const fallback = img.dataset.proFallback || "";
      delete img.dataset.proSrc;
      if (!primary) {
        img.remove();
        return;
      }
      const host = img.parentElement;
      const markLoaded = () => {
        if (host) host.dataset.loaded = "true";
      };
      img.referrerPolicy = "no-referrer";
      img.addEventListener("load", markLoaded, { once: true });
      if (window.StudioReader?.loadPortraitImage && primary.startsWith("/api/studio/portrait?")) {
        window.StudioReader.loadPortraitImage(img, primary, fallback, () => img.remove());
      } else {
        let triedFallback = false;
        img.addEventListener("error", () => {
          if (!triedFallback && fallback && fallback !== primary) {
            triedFallback = true;
            img.src = fallback;
          } else {
            img.remove();
          }
        });
        img.src = primary;
      }
    };
    if (observe && typeof IntersectionObserver === "function") {
      const observer = new IntersectionObserver(entries => {
        for (const entry of entries) {
          if (!entry.isIntersecting || !entry.target.isConnected) continue;
          observer.unobserve(entry.target);
          loadOne(entry.target);
        }
      }, { root: rootContainer || null, rootMargin: "120px 0px" });
      for (const img of images) observer.observe(img);
      return;
    }
    for (const img of images) loadOne(img);
  }

  function normalizePortraitItem(entry, idx, fallbackTitle = "") {
    if (!entry || typeof entry !== "object") return null;
    const key = cleanText(entry.key || entry.portraitKey);
    const hexKey = /^[a-f0-9]{64}$/i.test(key) ? key : "";
    const rawUrl = cleanText(entry.url || entry.portraitUrl);
    const cardUrl = cleanText(entry.cardUrl || entry.portrait_preview_url)
      || (hexKey ? `/api/studio/portrait?key=${hexKey}&variant=card` : "")
      || rawUrl
      || cleanText(entry.fullUrl || entry.portrait_full_url);
    const fullUrl = cleanText(entry.fullUrl || entry.portrait_full_url)
      || (hexKey ? `/api/studio/portrait?key=${hexKey}&variant=full` : "")
      || rawUrl
      || cardUrl;
    if (!cardUrl && !fullUrl) return null;
    return {
      title: cleanText(entry.title) || fallbackTitle || `立绘 ${idx + 1}`,
      cardUrl: cardUrl || fullUrl,
      fullUrl: fullUrl || cardUrl,
      source: cleanText(entry.source) || (entry.kind ? "override" : "custom"),
      customIndex: entry.customIndex,
      isCover: Boolean(entry.isCover || entry.active),
    };
  }

  function resolveListPortrait(item, tavernPersona) {
    const preview = cleanText(item?.portrait_preview_url);
    const full = cleanText(item?.portrait_full_url) || preview;
    if (preview || full) return { cardUrl: preview || full, fullUrl: full || preview };
    const mode = cleanText(item?.portrait?.mode);
    const key = cleanText(tavernPersona?.portraitKey);
    if ((mode === "tavern_persona" || !mode) && /^[a-f0-9]{64}$/i.test(key)) {
      return {
        cardUrl: `/api/studio/portrait?key=${key}&variant=card`,
        fullUrl: `/api/studio/portrait?key=${key}&variant=full`,
      };
    }
    return { cardUrl: "", fullUrl: "" };
  }

  function resolveDetailGallery(detail) {
    const resolved = detail?.portraitResolved;
    const rawGallery = asList(resolved?.gallery)
      .map((p, idx) => normalizePortraitItem(p, idx))
      .filter(Boolean);
    if (rawGallery.length) {
      let fallbackCustomIdx = 0;
      return rawGallery.map(p => {
        const source = p.source || "custom";
        let customIndex = null;
        if (source === "custom") {
          customIndex = Number.isInteger(Number(p.customIndex)) && p.customIndex !== null && p.customIndex !== ""
            ? Number(p.customIndex)
            : fallbackCustomIdx;
          fallbackCustomIdx += 1;
        }
        return {
          title: p.title,
          cardUrl: p.cardUrl,
          fullUrl: p.fullUrl,
          source,
          customIndex,
          isCover: p.isCover,
        };
      });
    }
    const cardUrl = cleanText(resolved?.cardUrl);
    const fullUrl = cleanText(resolved?.fullUrl || cardUrl);
    if (cardUrl || fullUrl) {
      const hasOverride = Boolean(resolved?.hasPortraitOverride || resolved?.overridden);
      return [{
        title: `${cleanText(detail?.protagonist?.name) || "主控"}立绘`,
        cardUrl: cardUrl || fullUrl,
        fullUrl: fullUrl || cardUrl,
        source: hasOverride ? "override" : "custom",
        customIndex: hasOverride ? null : 0,
        isCover: true,
      }];
    }
    const key = cleanText(detail?.tavernPersona?.portraitKey);
    if (/^[a-f0-9]{64}$/i.test(key) && detail?.protagonist?.portrait?.mode !== "none") {
      return [{
        title: `${cleanText(detail?.tavernPersona?.username) || "酒馆人设"} · 只读头像`,
        cardUrl: `/api/studio/portrait?key=${key}&variant=card`,
        fullUrl: `/api/studio/portrait?key=${key}&variant=full`,
        source: "tavern_persona",
        customIndex: null,
        isCover: true,
      }];
    }
    return [];
  }

  function resolveSaveGallery(save) {
    const rawList = asList(save?.portrait_gallery?.length ? save.portrait_gallery : save?.portraitResolved?.gallery);
    const normalized = rawList
      .map((item, idx) => normalizePortraitItem(item, idx, `${cleanText(save?.name) || "存档主角"} · 立绘 ${idx + 1}`))
      .filter(Boolean);
    if (normalized.length) return normalized;
    const cardUrl = cleanText(save?.portrait_preview_url);
    const fullUrl = cleanText(save?.portrait_full_url) || cardUrl;
    if (cardUrl || fullUrl) {
      return [{
        title: `${cleanText(save?.name) || "存档主角"} · 立绘`,
        cardUrl: cardUrl || fullUrl,
        fullUrl: fullUrl || cardUrl,
        source: "tavern_persona",
        customIndex: null,
        isCover: true,
      }];
    }
    return [];
  }

  /* ==================== 无框沉浸灯箱（复用 .character-gallery-dialog 视觉语言） ==================== */
  function openLightbox(photos, startIndex = 0, trigger = null) {
    const valid = asList(photos).filter(p => cleanText(p?.fullUrl || p?.cardUrl));
    if (!valid.length) return;
    let index = Math.max(0, Math.min(valid.length - 1, startIndex));
    const dialog = document.createElement("dialog");
    dialog.className = "character-gallery-dialog";
    dialog.setAttribute("aria-label", "主控立绘沉浸预览");

    function makeIconBtn(label, path) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.setAttribute("aria-label", label);
      btn.title = label;
      btn.innerHTML = `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><path d="${path}"/></svg>`;
      return btn;
    }

    const closeBtn = makeIconBtn("关闭立绘预览", "M6 6l12 12M18 6 6 18");
    closeBtn.className = "character-gallery-close";
    closeBtn.addEventListener("click", () => dialog.close());
    dialog.append(closeBtn);

    const frame = document.createElement("div");
    frame.className = "character-gallery-preview";
    frame.tabIndex = -1;
    dialog.append(frame);

    const footer = document.createElement("footer");
    const caption = document.createElement("div");
    caption.className = "character-gallery-caption";
    caption.setAttribute("aria-live", "polite");
    const titleSpan = document.createElement("span");
    const posSpan = document.createElement("span");
    caption.append(titleSpan, posSpan);
    footer.append(caption);

    if (valid.length > 1) {
      const prevBtn = makeIconBtn("上一张", "m14 5-7 7 7 7");
      prevBtn.addEventListener("click", () => change(-1));
      footer.prepend(prevBtn);
      const nextBtn = makeIconBtn("下一张", "m10 5 7 7-7 7");
      nextBtn.addEventListener("click", () => change(1));
      footer.append(nextBtn);
      dialog.addEventListener("keydown", event => {
        if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
        event.preventDefault();
        change(event.key === "ArrowLeft" ? -1 : 1);
      });
    }
    dialog.append(footer);

    let scale = 1, x = 0, y = 0, drag = null;
    const clamp = (val, limit) => Math.max(-limit, Math.min(limit, val));

    function applyTransform(nextScale, point) {
      const img = frame.querySelector("img");
      if (!img?.dataset.crop) return;
      const rect = img.getBoundingClientRect();
      if (point && nextScale !== scale) {
        const ratio = nextScale / scale;
        x += (1 - ratio) * (point.clientX - rect.left - rect.width / 2);
        y += (1 - ratio) * (point.clientY - rect.top - rect.height / 2);
      }
      scale = nextScale;
      x = scale === 1 ? 0 : clamp(x, Math.max(0, (img.offsetWidth * scale - frame.clientWidth) / 2));
      y = scale === 1 ? 0 : clamp(y, Math.max(0, (img.offsetHeight * scale - frame.clientHeight) / 2));
      img.style.transform = `translate(${x}px, ${y}px) scale(${scale})`;
      frame.dataset.zoomed = String(scale > 1);
    }

    frame.addEventListener("wheel", event => {
      if (!event.target.closest("img")) return;
      event.preventDefault();
      applyTransform(Math.max(1, Math.min(2.4, scale + (event.deltaY < 0 ? .22 : -.22))), event);
    }, { passive: false });

    frame.addEventListener("dblclick", event => {
      if (event.target.closest("img")) applyTransform(scale > 1 ? 1 : 2, event);
    });

    frame.addEventListener("dragstart", event => event.preventDefault());
    frame.addEventListener("pointerdown", event => {
      if (!event.isPrimary || event.button !== 0 || scale <= 1 || !event.target.closest("img")) return;
      drag = { id: event.pointerId, x: event.clientX, y: event.clientY };
      frame.setPointerCapture(event.pointerId);
      frame.dataset.dragging = "true";
    });
    frame.addEventListener("pointermove", event => {
      if (drag?.id !== event.pointerId) return;
      x += event.clientX - drag.x;
      y += event.clientY - drag.y;
      drag.x = event.clientX;
      drag.y = event.clientY;
      applyTransform(scale);
    });
    frame.addEventListener("lostpointercapture", () => {
      drag = null;
      delete frame.dataset.dragging;
    });

    let pressedBackdrop = false;
    const isBackdrop = event => event.target === dialog || event.target === frame;
    dialog.addEventListener("pointerdown", event => { pressedBackdrop = isBackdrop(event); });
    dialog.addEventListener("click", event => {
      if (pressedBackdrop && isBackdrop(event)) dialog.close();
      pressedBackdrop = false;
    });

    const resize = typeof ResizeObserver === "function" ? new ResizeObserver(() => applyTransform(scale)) : null;
    resize?.observe(frame);

    function draw() {
      const photo = valid[index];
      titleSpan.textContent = photo.title || `立绘 ${index + 1}`;
      posSpan.textContent = `${index + 1} / ${valid.length}`;
      scale = 1;
      x = 0;
      y = 0;
      delete frame.dataset.zoomed;
      frame.replaceChildren();
      const img = document.createElement("img");
      img.alt = titleSpan.textContent;
      img.decoding = "async";
      img.referrerPolicy = "no-referrer";
      img.addEventListener("load", () => {
        img.dataset.crop = img.naturalHeight > img.naturalWidth ? "top" : "center";
      }, { once: true });
      img.addEventListener("error", () => {
        if (photo.cardUrl && img.src !== new URL(photo.cardUrl, location.href).href) {
          img.src = photo.cardUrl;
        } else {
          frame.textContent = "立绘暂未载入";
        }
      });
      frame.append(img);
      img.src = photo.fullUrl || photo.cardUrl;
    }

    function change(step) {
      index = (index + step + valid.length) % valid.length;
      draw();
    }

    dialog.addEventListener("close", () => {
      resize?.disconnect();
      dialog.remove();
      if (trigger?.isConnected) trigger.focus({ preventScroll: true });
    });

    document.body.append(dialog);
    dialog.showModal();
    draw();
  }

  /* ==================== 通用典籍轻弹窗辅助 ==================== */
  function openModal({ title, bodyHtml, footerHtml = "", wide = false, trigger = null, onMount, onDismiss, commission }) {
    const dialog = document.createElement("dialog");
    dialog.className = `studio-glass-dialog pro-dialog${wide ? " pro-dialog--wide" : ""}`;
    const coldStart = commission && !commission.edit;
    const actions = footerHtml ? `<footer class="pro-dialog-foot">${footerHtml}</footer>` : "";
    dialog.innerHTML = `
      <header class="pro-dialog-head">
        <h2>${defaultEsc(title)}</h2>
        ${commission?.edit ? StudioPrompt.edit(commission.prompt) : ""}
        <button type="button" class="pro-dialog-close" aria-label="关闭窗口">&times;</button>
      </header>
      <div class="pro-dialog-body">${coldStart ? `
        ${StudioPrompt.card({title: commission.title || "先和聊天助手一起构思", description: commission.description || "把想法聊到八分熟，助手会整理并存好。回来就能查看和微调。", prompt: commission.prompt})}
        <details class="pro-manual-entry"><summary>手动填写</summary>${bodyHtml}${actions}</details>` : bodyHtml}</div>
      ${coldStart ? "" : actions}
    `;
    const closeBtn = dialog.querySelector(".pro-dialog-close");
    const dismiss = () => onDismiss ? onDismiss(dialog) : dialog.close();
    dialog.setAttribute("aria-label", title);
    closeBtn.addEventListener("click", dismiss);
    if (onDismiss) dialog.addEventListener("cancel", event => { event.preventDefault(); dismiss(); });
    dialog.addEventListener("click", event => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right ||
          event.clientY < rect.top || event.clientY > rect.bottom) {
        dismiss();
      }
    });
    dialog.addEventListener("close", () => {
      dialog.remove();
      if (trigger?.isConnected) trigger.focus({ preventScroll: true });
    });
    document.body.append(dialog);
    dialog.showModal();
    onMount?.(dialog);
    window.StudioControls?.enhanceSelects(dialog);
    return dialog;
  }

  function relationPortrait(actor) {
    const key = actor.portraitKey || actor.portrait_key || actor.portrait?.key;
    const original = actor.portraitUrl || actor.portrait_url || actor.portrait?.url || "";
    const local = actor.portraitResolved?.cardUrl || actor.portrait?.cardUrl || actor.portrait_preview_url;
    const url = /^[a-f0-9]{64}$/i.test(key || "") ? `/api/studio/portrait?key=${key}&variant=thumb` : local || original;
    return { url, fallback: original };
  }

  function relationPortraitHtml(actor, className, alt) {
    const { url, fallback } = relationPortrait(actor);
    return `<span class="${className}"><span aria-hidden="true">${defaultEsc(Array.from(actor.name || "？")[0])}</span>
      ${url ? `<img data-pro-src="${defaultEsc(url)}" data-pro-fallback="${defaultEsc(fallback)}" decoding="async" alt="${defaultEsc(alt)}">` : ""}</span>`;
  }

  function openCharacterPreview(actor, trigger, options = {}) {
    const esc = defaultEsc;
    const ref = actor.matchedSourceRef || actor.sourceRef;
    const id = actor.dossierId || (!ref && actor.matchedDossierId);
    const branch = actor.branchId || "main";
    const route = id ? { dossier: id, branch } : { sourceRef: ref, sourceMode: "reading" };
    const pin = id ? { dossierId: id, branchId: branch, versionId: actor.versionId }
      : { sourceRef: ref, contentSHA256: actor.contentSHA256 };
    const tier = tierNumber(actor.lifeTier ?? actor.lifeLevel);
    return openModal({
      title: options.title || `${actor.name} · 人物速览`, trigger, wide: true,
      bodyHtml: `<div class="pro-preview-summary">
          ${relationPortraitHtml(actor, "pro-preview-portrait", `${actor.name}立绘`)}
          <div><h3>${esc(actor.name)}</h3>${tier ? `<span class="pro-chip pro-chip--gold" data-life-tier="${tier}">${tierLabel(tier)}</span>` : ""}
            ${actor.relation || actor.direction ? `<p>${esc(actor.relation || actor.direction)}</p>` : ""}</div></div>
        <div class="pro-tablist" role="tablist" aria-label="人物设定视图">
          <button type="button" role="tab" class="pro-tab" data-preview-mode="reading" aria-selected="true">阅读版</button>
          <button type="button" role="tab" class="pro-tab" data-preview-mode="raw" aria-selected="false">原文</button></div>
        <section class="pro-preview-reader" role="tabpanel" aria-label="人物设定"><p role="status">正在读取人物设定…</p></section>`,
      footerHtml: `<button type="button" class="studio-action" data-preview-copy hidden>${proIcon("copy", 14)}复制原文</button>
        <a class="studio-action" href="${esc(options.viewURL || "/?" + defaultQuery(route))}">${proIcon("external", 14)}前往完整角色页</a>`,
      async onMount(dialog) {
        bindLazyImages(dialog);
        const reader = dialog.querySelector(".pro-preview-reader");
        const buttons = [...dialog.querySelectorAll("[data-preview-mode]")];
        const copy = dialog.querySelector("[data-preview-copy]");
        let mode = "reading", data;
        function paint() {
          buttons.forEach(btn => {
            const active = btn.dataset.previewMode === mode;
            btn.setAttribute("aria-selected", String(active));
            btn.tabIndex = active ? 0 : -1;
          });
          if (!data) return;
          copy.hidden = mode !== "raw" || !data.rawContent;
          if (mode === "raw") {
            const pre = document.createElement("pre");
            pre.className = "pro-preview-original";
            pre.textContent = data.rawContent || "这份资料暂无原文。";
            reader.replaceChildren(pre);
            return;
          }
          const reading = window.StudioReader.normalizeReadingView(data.readingView, ref);
          if (reading?.sections.length) window.StudioReader.renderReading(reader, reading);
          else reader.textContent = "暂无可单独显示的阅读版，可切换至原文。";
        }
        buttons.forEach(btn => {
          btn.addEventListener("click", () => { mode = btn.dataset.previewMode; paint(); });
          btn.addEventListener("keydown", event => {
            if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
            event.preventDefault();
            const next = event.key === "Home" ? buttons[0] : event.key === "End" ? buttons[1] : buttons.find(other => other !== btn);
            next.click(); next.focus();
          });
        });
        copy.addEventListener("click", () => copyText(data?.rawContent, "人物原文"));
        paint();
        try {
          data = await (options.load ? options.load() : defaultRequest("rehearsal", { body: { action: "actor_reference", ...pin } }));
          if (dialog.open) paint();
        } catch (err) { reader.textContent = err.message || "暂时无法读取人物资料。"; }
      },
    });
  }

  function confirmDialog({ title, message, confirmLabel = "确认", danger = false, trigger = null }) {
    return new Promise(resolve => {
      let decided = false;
      openModal({
        title,
        trigger,
        bodyHtml: `<p class="pro-prose">${defaultEsc(message)}</p>`,
        footerHtml: `
          <button type="button" data-confirm-cancel>取消</button>
          <button type="button" class="${danger ? "pro-partner-remove" : "primary"}" data-confirm-ok>${defaultEsc(confirmLabel)}</button>
        `,
        onMount(dialog) {
          dialog.querySelector("[data-confirm-cancel]")?.addEventListener("click", () => {
            decided = true;
            dialog.close();
            resolve(false);
          });
          dialog.querySelector("[data-confirm-ok]")?.addEventListener("click", () => {
            decided = true;
            dialog.close();
            resolve(true);
          });
          dialog.addEventListener("close", () => {
            if (!decided) resolve(false);
          });
        },
      });
    });
  }

  /* ==================== 五维计算与雷达图渲染 ==================== */
  function computeFiveStats(protagonist) {
    const start = protagonist.custom_start || {};
    const final = start.attributes && Object.keys(start.attributes).length ? start.attributes : protagonist.attributes;
    if (final || start.attribute_source === "tavern_save") {
      return ATTR_NAMES.filter(label => final?.[label] != null && Number.isFinite(Number(final[label])))
        .map(label => ({ label, value: Number(final[label]) }));
    }
    const bases = start.base_points || start.basePoints || {};
    const points = start.attribute_points || start.attributePoints || {};
    return ATTR_NAMES.filter(label => bases[label] != null || points[label] != null).map(label => {
      const base = Number(bases[label]) || 0;
      const add = Number(points[label]) || 0;
      return { label, value: base + add, ...(add && bases[label] != null ? { base, add } : {}) };
    });
  }

  function renderStatsCard(container, protagonist) {
    if (!container) return;
    const stats = computeFiveStats(protagonist);
    if (!stats.length) return;
    const card = document.createElement("section");
    card.className = "pro-card pro-stats-card";
    card.innerHTML = '<header class="pro-card-head"><h3>五维属性</h3></header>';
    window.StudioReader.renderCharacterAttributes(card, stats);
    const first = container.firstElementChild;
    if (first?.classList?.contains("pro-tab-guide")) first.after(card);
    else container.prepend(card);
  }

  function renderEntitySnippet(kind, item) {
    const card = kind === "ascension" ? window.MingdingBuild.renderAscension(item, 5)
      : window.MingdingBuild.renderSkill(item, { headingLevel: 5, compact: true });
    return `<div class="pro-causal-entity">${card}</div>`;
  }

  function renderVisibilityBadge(vis, esc) {
    const key = normalizeVisibility(vis);
    const info = VISIBILITY_META[key];
    return `<span class="pro-vis-badge" data-visibility="${key}"><span class="pro-chip-dot" aria-hidden="true"></span>${esc(info.label)}</span>`;
  }

  function renderStatusChip(status, esc) {
    const info = STATUS_META[cleanText(status)] || { label: cleanText(status) || "草稿", tone: "" };
    return `<span class="pro-chip${info.tone ? ` pro-chip--${info.tone}` : ""}">${esc(info.label)}</span>`;
  }

  function parseResourcePair(raw) {
    if (raw == null) return null;
    if (typeof raw === "number" && Number.isFinite(raw)) {
      return { current: raw, max: raw, pct: 100 };
    }
    if (typeof raw === "string") {
      const m = raw.match(/(\d+(?:\.\d+)?)\s*[/／]\s*(\d+(?:\.\d+)?)/);
      if (m) {
        const cur = Number(m[1]), max = Number(m[2]);
        return { current: cur, max, pct: max > 0 ? Math.min(100, Math.max(0, Math.round((cur / max) * 100))) : 100 };
      }
      const n = Number(raw);
      if (Number.isFinite(n)) return { current: n, max: n, pct: 100 };
      return null;
    }
    if (typeof raw === "object") {
      const cur = Number(raw.current ?? raw.cur ?? raw.value ?? raw["当前"]);
      const max = Number(raw.max ?? raw.total ?? raw.limit ?? raw["上限"] ?? cur);
      if (!Number.isFinite(cur) && !Number.isFinite(max)) return null;
      const safeCur = Number.isFinite(cur) ? cur : max;
      const safeMax = Number.isFinite(max) ? max : safeCur;
      const pct = safeMax > 0 ? Math.min(100, Math.max(0, Math.round((safeCur / safeMax) * 100))) : 100;
      return { current: safeCur, max: safeMax, pct };
    }
    return null;
  }

  function renderVitalsCard({ resources, money, destinyPoints, statuses, showZeroCurrency = false } = {}, esc = defaultEsc) {
    const resObj = resources && typeof resources === "object" ? resources : {};
    const resourceRows = [
      { key: "hp", label: "生命值 HP", data: parseResourcePair(resObj.hp ?? resObj.HP ?? resObj["生命"]) },
      { key: "mp", label: "魔力值 MP", data: parseResourcePair(resObj.mp ?? resObj.MP ?? resObj["魔力"]) },
      { key: "sp", label: "体力值 SP", data: parseResourcePair(resObj.sp ?? resObj.SP ?? resObj["体力"]) },
    ].filter(r => r.data);

    const statusEffects = asList(statuses).map(eff => {
      if (typeof eff === "string") return { name: cleanText(eff), detail: "" };
      if (eff && typeof eff === "object") {
        return {
          name: cleanText(eff.name || eff.title || eff.label),
          detail: cleanText(eff.description || eff.effect || eff.duration || eff.summary),
        };
      }
      return null;
    }).filter(x => x && x.name);

    const parsedMoney = parseCurrencyValue(money);
    const numMoney = parsedMoney ? parsedMoney.num : null;
    const numFp = destinyPoints != null && destinyPoints !== "" && Number.isFinite(Number(destinyPoints)) ? Number(destinyPoints) : null;
    const hasCore = resourceRows.length > 0 || statusEffects.length > 0;
    const showMoney = parsedMoney !== null && (showZeroCurrency || hasCore || numMoney > 0 || (numFp !== null && numFp > 0));
    const showFp = numFp !== null && (showZeroCurrency || hasCore || numFp > 0 || (numMoney !== null && numMoney > 0));
    if (!hasCore && !showMoney && !showFp) return "";
    const moneyIcon = window.StudioIcons ? window.StudioIcons.icon("holdings", 15, "pro-icon") : "◈";

    return `
      <section class="pro-card pro-vitals-card" aria-label="当前状态、资金与命运点数">
        <header class="pro-card-head">
          <h3>当前状态、资金与命运点数</h3>
          ${(showFp || showMoney) ? `<div class="pro-vitals-pills">
            ${showFp ? `<span class="pro-fp-pill">${proIcon("sparkle", 14)}<span>命运点数 (FP)</span><strong>${esc(formatNumber(numFp))}</strong></span>` : ""}
            ${showMoney ? `<span class="pro-money-pill" title="${esc(`持有资金精确值：${parsedMoney.exact}`)}">${moneyIcon}<span>持有资金</span><strong>${esc(parsedMoney.compact)}</strong></span>` : ""}
          </div>` : `<span class="pro-card-kicker">基础资源</span>`}
        </header>
        ${resourceRows.length ? `<div class="pro-resource-bars">
          ${resourceRows.map(r => `
            <div class="pro-resource-row" data-res="${r.key}">
              <div class="pro-resource-head">
                <span>${esc(r.label)}</span>
                <strong>${esc(formatNumber(r.data.current))} / ${esc(formatNumber(r.data.max))}</strong>
              </div>
              <div class="pro-resource-track" aria-hidden="true">
                <div class="pro-resource-fill" style="inline-size:${r.data.pct}%"></div>
              </div>
            </div>
          `).join("")}
        </div>` : ""}
        ${statusEffects.length ? `<div class="pro-status-list">
          <span class="pro-status-label">当前状态效果：</span>
          ${statusEffects.map(eff => `<span class="pro-chip pro-chip--gold" ${eff.detail ? `title="${esc(eff.detail)}"` : ""}>${esc(eff.name)}</span>`).join("")}
        </div>` : ""}
      </section>
    `;
  }

  function hasBoardContent(board) {
    const plans = asList(board?.plans);
    if (!plans.length) return false;
    return plans.some(plan => {
      if (!plan || typeof plan !== "object") return false;
      const attrs = plan.attributes && typeof plan.attributes === "object"
        ? Object.values(plan.attributes).some(v => v != null && v !== "")
        : false;
      const res = plan.resources && typeof plan.resources === "object"
        ? Object.values(plan.resources).some(v => v != null && v !== "")
        : false;
      return attrs || res
        || asList(plan.skills).length > 0
        || asList(plan.equipment).length > 0
        || asList(plan.items).length > 0
        || asList(plan.assets).length > 0
        || asList(plan.ascensions).length > 0
        || asList(plan.statuses).length > 0;
    });
  }

  function resolveLinkedProtagonistId(bundle) {
    const save = bundle?.tavernSave || bundle || {};
    return cleanText(
      bundle?.linkedProtagonistId
      || bundle?.boundProtagonistId
      || save?.linkedProtagonistId
      || save?.boundProtagonistId
      || bundle?.linkedProtagonist?.protagonist?.protagonist_id
      || bundle?.linkedProtagonist?.protagonist_id
    );
  }

  function resolveSaveTabs(bundle) {
    const save = bundle?.tavernSave || bundle || {};
    const linkedId = resolveLinkedProtagonistId(bundle);
    const linkedPro = bundle?.linkedProtagonist?.protagonist
      || (bundle?.linkedProtagonist?.protagonist_id ? bundle.linkedProtagonist : null);
    const tabs = [{ id: "persona", label: "人物设定", icon: "panel" }];
    const counts = save.summary_counts || {};
    const arsenalCount = (counts.equipment ?? asList(save.equipment).length)
      + (counts.skills ?? asList(save.skills).length)
      + (counts.assets ?? asList(save.assets).length)
      + (counts.items ?? asList(save.backpack).length)
      + asList(save.ascension).length;
    if (hasBoardContent(bundle?.board) || arsenalCount > 0 || hasBoardContent(bundle?.linkedProtagonist?.board)) {
      tabs.push({
        id: "combat",
        label: "战斗构筑",
        icon: "crest",
        count: arsenalCount > 0 ? arsenalCount : undefined,
      });
    }
    const openingCount = linkedPro
      ? (asList(linkedPro.causal_web).length + asList(linkedPro.custom_start?.partners).length)
      : 0;
    const hasOpening = Boolean(
      cleanText(save.opening_context)
      || cleanText(save.opening_greeting)
      || linkedId
      || cleanText(linkedPro?.opening?.prompt)
      || cleanText(linkedPro?.opening?.first_reply)
      || asList(linkedPro?.opening?.arc_beats).length > 0
      || openingCount > 0
    );
    if (hasOpening) {
      tabs.push({
        id: "opening",
        label: "开场白与因果",
        icon: "scroll",
        ...(openingCount > 0 ? { count: openingCount } : {}),
      });
    }
    const hasGrowthArchive = Boolean(
      linkedId
      || asList(save.legacy_snapshots).length > 0
      || cleanText(formatRichText(save.reputation))
      || cleanText(formatRichText(save.important_dates))
      || (linkedPro && (
        asList(linkedPro.rumor_pool).length > 0
        || asList(linkedPro.decision_ledger).length > 0
        || asList(linkedPro.legacy_snapshots).length > 0
      ))
    );
    if (hasGrowthArchive) {
      tabs.push({ id: "growth", label: "成长与归档", icon: "compass" });
    }
    return tabs;
  }

  const PRO_HEALTH_CAT_MAP = {
    attributes: { group: "五维与战斗协议", tab: "combat", section: "panel" },
    attribute: { group: "五维与战斗协议", tab: "combat", section: "panel" },
    panel: { group: "五维与战斗协议", tab: "combat", section: "panel" },
    skill: { group: "五维与战斗协议", tab: "combat", section: "active" },
    skills: { group: "五维与战斗协议", tab: "combat", section: "active" },
    equipment: { group: "五维与战斗协议", tab: "combat", section: "holdings" },
    equipments: { group: "五维与战斗协议", tab: "combat", section: "holdings" },
    item: { group: "五维与战斗协议", tab: "combat", section: "holdings" },
    items: { group: "五维与战斗协议", tab: "combat", section: "holdings" },
    asset: { group: "五维与战斗协议", tab: "combat", section: "holdings" },
    assets: { group: "五维与战斗协议", tab: "combat", section: "holdings" },
    ascension: { group: "五维与战斗协议", tab: "combat", section: "ascension" },
    ascensions: { group: "五维与战斗协议", tab: "combat", section: "ascension" },
    combat_protocol: { group: "五维与战斗协议", tab: "combat", section: "panel" },
    partner: { group: "开场白与来路因果", tab: "opening", section: "partners" },
    partners: { group: "开场白与来路因果", tab: "opening", section: "partners" },
    causal_web: { group: "开场白与来路因果", tab: "opening", section: "causal" },
    causal: { group: "开场白与来路因果", tab: "opening", section: "causal" },
    opening: { group: "开场白与来路因果", tab: "opening", section: "opening" },
    worldbook: { group: "本局世界书排雷", tab: "opening", section: "worldbook" },
    persona: { group: "人物设定", tab: "persona", section: "persona" },
    identity: { group: "人物设定", tab: "persona", section: "persona" },
  };

  function stripHealthRulePrefix(text) {
    return cleanText(text)
      .replace(/^(?:attributes?|skills?|equipments?|items?|assets?|ascensions?|partners?|causal_web|causal|identity|opening|worldbook|general)\s*[·:：/-]\s*/i, "")
      .trim();
  }

  function mapHealthFinding(raw, defaultGroup = "综合参考", defaultTab = "combat") {
    if (!raw || typeof raw !== "object") return null;
    const catKey = cleanText(raw.category || raw.source || raw.scope || "").toLowerCase();
    const mapped = PRO_HEALTH_CAT_MAP[catKey] || null;
    const group = cleanText(raw.groupLabel || raw.category_label) || mapped?.group || defaultGroup;
    const tab = normalizeProtagonistTab(raw.tab || raw.locateTab || mapped?.tab || defaultTab, defaultTab);
    const section = cleanText(raw.section || raw.focusSection || mapped?.section || "");
    const rawLevel = cleanText(raw.level || raw.tone || "yellow").toLowerCase();
    const level = rawLevel === "red" ? "red" : (rawLevel === "green" || rawLevel === "ok" ? "green" : "yellow");
    const target = stripHealthRulePrefix(raw.entryTitle || raw.cardName || raw.target || raw.topic || raw.title || "");
    const title = cleanText(raw.title) || target || "参考提醒";
    const message = cleanText(raw.message || raw.reason || raw.detail || "");
    const suggestion = cleanText(raw.suggestion || raw.hint || "");
    const sourceText = text => (typeof window.StudioControls?.sourceText === "function" ? window.StudioControls.sourceText(text) : text);
    return {
      level,
      group,
      tab,
      section,
      cardName: cleanText(raw.cardName || raw.entryTitle || raw.target || raw.topic || ""),
      title: sourceText(title),
      message: sourceText(message),
      suggestion: sourceText(suggestion),
      ruleId: cleanText(raw.rule_id || raw.code || ""),
    };
  }

  function normalizeProtagonistHealthSummary(detail, { isSave = false } = {}) {
    const rawHealth = detail?.healthSummary || detail?.tavernSave?.healthSummary || null;
    const audit = detail?.audit || {};
    const compliance = detail?.compliance || detail?.board?.compliance || detail?.growth?.compliance || null;
    const protocolVersion = cleanText(
      rawHealth?.protocolVersion
      || audit?.protocolVersion
      || compliance?.active_protocol?.version
      || ""
    );

    let findings = [];
    if (rawHealth && Array.isArray(rawHealth.findings)) {
      findings = rawHealth.findings
        .map(item => mapHealthFinding(item, isSave ? "战斗构筑参考" : "综合参考", "combat"))
        .filter(item => item && item.level !== "green");
    } else if (Array.isArray(audit?.preflight?.findings)) {
      findings = audit.preflight.findings
        .map(item => mapHealthFinding(item, "综合参考", "combat"))
        .filter(item => item && item.level !== "green");
    } else if (Array.isArray(audit?.findings)) {
      const wbFindings = asList(audit?.worldbookPreflight?.findings).map(wf => ({ ...wf, category: "worldbook" }));
      findings = [...audit.findings, ...wbFindings]
        .map(item => mapHealthFinding(item, "综合参考", "combat"))
        .filter(item => item && item.level !== "green");
    } else if (compliance && typeof compliance === "object") {
      const compFindings = asList(compliance.findings);
      if (compFindings.length) {
        findings = compFindings
          .map(item => mapHealthFinding(item, "五维与战斗协议", "combat"))
          .filter(item => item && item.level !== "green");
      }
    }

    const explicitCount = Number(rawHealth?.issueCount ?? rawHealth?.count);
    const compRed = Number(compliance?.red_count ?? compliance?.redCount ?? 0) || 0;
    const compYellow = Number(compliance?.yellow_count ?? compliance?.yellowCount ?? 0) || 0;
    const rawCount = Number.isFinite(explicitCount) && explicitCount >= 0
      ? Math.max(explicitCount, findings.length)
      : (findings.length || (isSave ? (compRed + compYellow) : 0));

    const hasIssues = rawHealth && typeof rawHealth.hasIssues === "boolean"
      ? (rawHealth.hasIssues && (rawCount > 0 || cleanText(rawHealth.label) !== ""))
      : rawCount > 0;

    const redCount = findings.filter(f => f.level === "red").length || (rawHealth?.level === "red" ? 1 : 0);
    const level = !hasIssues
      ? "green"
      : (cleanText(rawHealth?.level).toLowerCase() === "red" || redCount > 0 ? "red" : "yellow");

    const yellowCount = Math.max(0, rawCount - redCount);
    const rawLabel = cleanText(rawHealth?.label);
    let label = "";
    if (hasIssues) {
      if (rawLabel) {
        const cleanedLabel = rawLabel
          .replace(/^●\s*/, "")
          .replace(/^体检\s*[·•]\s*/, "")
          .replace(/项参考提醒/g, "项提醒")
          .trim();
        label = cleanedLabel ? `体检 · ${cleanedLabel}` : `体检 · ${rawCount} 项提醒`;
      } else if (redCount > 0) {
        label = yellowCount > 0
          ? `体检 · ${redCount} 越界 · ${yellowCount} 提醒`
          : `体检 · ${redCount} 越界`;
      } else {
        label = `体检 · ${rawCount} 项提醒`;
      }
    }

    const grouped = new Map();
    for (const item of findings) {
      const key = item.group || "综合参考";
      if (!grouped.has(key)) grouped.set(key, []);
      grouped.get(key).push(item);
    }

    return {
      hasIssues,
      level,
      issueCount: rawCount,
      redCount,
      yellowCount,
      label,
      protocolVersion,
      summaryText: cleanText(rawHealth?.summary || audit?.preflight?.summary?.text || audit?.summary || ""),
      findings,
      groups: [...grouped.entries()],
    };
  }

  function openProtagonistHealthDrawer(summary, { title = "主控体检汇总", onLocate = null, signal = null, isSave = false } = {}) {
    if (!summary || !summary.hasIssues) return null;
    const esc = defaultEsc;
    const tabLabels = {
      persona: "人物设定",
      combat: "战斗构筑",
      opening: "开场白与因果",
      growth: "成长与归档",
    };

    const groupsHtml = summary.groups.length
      ? summary.groups.map(([groupName, rows]) => {
        const firstTab = rows[0]?.tab || "combat";
        return `<section class="pro-health-group" data-health-group="${esc(groupName)}">
          <header class="pro-health-group-head">
            <h3>${esc(groupName)} <small>${rows.length} 项</small></h3>
            ${onLocate ? `<button type="button" class="studio-action pro-compact-btn" data-pro-health-locate data-locate-tab="${esc(firstTab)}" data-locate-section="${esc(rows[0]?.section || "")}">定位到${esc(tabLabels[firstTab] || "对应分区")} ›</button>` : ""}
          </header>
          <ul class="pro-health-list">
            ${rows.map((item, idx) => `<li class="pro-health-item" data-level="${esc(item.level)}">
              <div class="pro-health-item-top">
                <span class="pro-health-dot" aria-hidden="true"></span>
                <strong>${esc(item.title)}</strong>
                ${onLocate ? `<button type="button" class="studio-action pro-compact-btn pro-health-locate-btn" data-pro-health-locate data-locate-tab="${esc(item.tab)}" data-locate-section="${esc(item.section)}" data-locate-card="${esc(item.cardName)}" data-locate-level="${esc(item.level)}" data-finding-idx="${idx}">定位 ›</button>` : ""}
              </div>
              ${item.message ? `<p class="pro-health-msg">${esc(item.message)}</p>` : ""}
              ${item.suggestion ? `<p class="pro-health-hint">参考建议：${esc(item.suggestion)}</p>` : ""}
            </li>`).join("")}
          </ul>
        </section>`;
      }).join("")
      : `<section class="pro-health-group">
          <p class="pro-prose">检测到 ${summary.issueCount} 项主控构筑或协议参考提醒，可切至「战斗构筑」查看逐卡说明。</p>
          ${onLocate ? `<div><button type="button" class="studio-action" data-pro-health-locate data-locate-tab="combat" data-locate-section="panel">定位到战斗构筑 ›</button></div>` : ""}
        </section>`;

    const bodyHtml = `<div class="pro-health-drawer-body" data-pro-health-drawer>
      <div class="pro-health-drawer-note">
        <p>${esc(summary.summaryText || (isSave
          ? "以下为对照当前生效战斗协议生成的温和参考提醒，仅供检视酒馆存档主控数值与构筑边界。"
          : "主控如有奇遇、神眷者核心或自定义设定可放心保留，以下仅作数值区间、因果来路与世界书排雷参考。"))}</p>
        ${summary.protocolVersion ? `<span class="pro-chip pro-chip--gold">生效协议 · ${esc(summary.protocolVersion)}</span>` : ""}
      </div>
      ${groupsHtml}
    </div>`;

    const dialog = openModal({
      title: `体检汇总 · ${title}`,
      wide: true,
      bodyHtml,
      onMount(dlg) {
        dlg.classList.add("pro-health-drawer", "edition-health-drawer");
        dlg.addEventListener("click", event => {
          const btn = event.target.closest("[data-pro-health-locate]");
          if (!btn || !onLocate) return;
          dlg.close();
          onLocate({
            tab: btn.dataset.locateTab || "combat",
            section: btn.dataset.locateSection || "",
            cardName: btn.dataset.locateCard || "",
            compliance: btn.dataset.locateLevel || "",
          });
        });
        if (signal) {
          signal.addEventListener("abort", () => {
            if (dlg.open) dlg.close();
          }, { once: true });
        }
      },
    });
    return dialog;
  }

  function buildProtagonistHealthPill(detail, { title = "", isSave = false, onLocate = null, signal = null } = {}) {
    const summary = normalizeProtagonistHealthSummary(detail, { isSave });
    if (!summary.hasIssues) return null;
    return {
      level: summary.level === "red" ? "red" : "yellow",
      label: summary.label,
      title: `点击展开主控体检明细（共 ${summary.issueCount} 项）`,
      onClick: () => openProtagonistHealthDrawer(summary, {
        title: title || detail?.protagonist?.name || detail?.tavernSave?.name || "主控",
        isSave,
        onLocate,
        signal,
      }),
    };
  }

  async function copyProtagonistShareAnchor({ title = "主控档案", url = "", isSave = false } = {}) {
    const label = isSave ? "存档主控" : "主控";
    if (typeof window.CodexSheet?.copyShareAnchor === "function") {
      await window.CodexSheet.copyShareAnchor({ kind: "protagonist", kindLabel: label, title, url });
      showToast("已复制锚点，可直接粘贴到聊天。", "success");
      return true;
    }
    const anchor = typeof window.CodexSheet?.buildShareAnchor === "function"
      ? window.CodexSheet.buildShareAnchor({ kind: "protagonist", kindLabel: label, title, url })
      : `[命定织谱·${label}] ${cleanText(title) || "未命名主控"} (${url || location.href}) `;
    return copyText(anchor, "聊天锚点");
  }

  function escapeRegExp(text) {
    return String(text ?? "").replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function compactCompareKey(text) {
    return cleanText(text).replace(/[\s·•｜|\/—–\-:：()（）]+/g, "").toLowerCase();
  }

  function normalizeTierAndLevelDisplay({ tier = 0, tierText = "", level = null } = {}) {
    const resolvedTier = tierNumber(tier || tierText, level);
    const rawLevel = level != null && level !== "" ? String(level).trim().replace(/^lv\.?\s*/i, "") : "";
    let cleanTierText = cleanText(tierText);
    if (cleanTierText && rawLevel) {
      const trailingLv = new RegExp(`(?:\\s*[·•｜|\\/—–\\-]?\\s*)\\bLv\\.?\\s*${escapeRegExp(rawLevel)}\\b\\s*$`, "i");
      cleanTierText = cleanTierText.replace(trailingLv, "").trim();
    }
    if (!cleanTierText && resolvedTier) {
      cleanTierText = tierLabel(resolvedTier);
    }
    return {
      tier: resolvedTier,
      tierText: cleanTierText,
      levelNum: rawLevel,
      levelText: rawLevel ? `Lv.${rawLevel}` : "",
    };
  }

  function dedupeHeroSubtitle(text, { tier = 0, tierText = "", level = null, isReadOnly = false, stripTavernOrigin = true } = {}) {
    const raw = cleanText(text);
    if (!raw) return "";
    const badgeInfo = normalizeTierAndLevelDisplay({ tier, tierText, level });
    const n = badgeInfo.tier;
    const ord = n ? TIER_ORDINALS[n - 1] : "";
    const tierName = n ? TIER_NAMES[n - 1] : "";
    const lvNum = badgeInfo.levelNum;
    const normTierKey = compactCompareKey(badgeInfo.tierText);
    const normLvKey = compactCompareKey(badgeInfo.levelText);

    let working = raw;
    if (stripTavernOrigin) {
      working = working.replace(/(?:^|[\s·•｜|—–\-])来自酒馆存档(?=$|[\s·•｜|—–\-:：])/g, " · ");
    }
    if (isReadOnly) {
      working = working.replace(/(?:^|[\s·•｜|—–\-])酒馆(?:存档\s*[·•]?\s*只读|只读存档)(?=$|[\s·•｜|—–\-:：])/g, " · ");
    }
    if (n && ord && tierName) {
      const tierPhrase = new RegExp(
        `第\\s*[${ord}${n}]\\s*层级(?:\\s*[·•\\-—\\/]\\s*${escapeRegExp(tierName)})?`,
        "gi"
      );
      working = working.replace(tierPhrase, " · ");
    }
    if (lvNum) {
      const lvPhrase = new RegExp(`(?<![A-Za-z0-9])Lv\\.?\\s*${escapeRegExp(lvNum)}(?![0-9])`, "gi");
      working = working.replace(lvPhrase, " · ");
    }
    working = working
      .replace(/[（(]\s*[·•｜|\/—–\-,\s]*[）)]/g, " · ")
      .replace(/\s*[·•｜|]\s*/g, " · ");

    const seen = new Set();
    const parts = [];
    for (const piece of working.split(" · ")) {
      const seg = piece.replace(/^[\s·•｜|—–\-:：]+|[\s·•｜|—–\-:：]+$/g, "").trim();
      if (!seg) continue;
      if (tierName && badgeInfo.tierText && seg === tierName) continue;
      const key = compactCompareKey(seg);
      if (!key) continue;
      if (normTierKey && key === normTierKey) continue;
      if (normLvKey && key === normLvKey) continue;
      if (seen.has(key)) continue;
      seen.add(key);
      parts.push(seg);
    }
    return parts.join(" · ");
  }

  /* ==================== 顶部紧凑横排通栏名片（编辑主控 & 只读存档 100% 视觉统一） ==================== */
  function renderHeroBannerCard({
    name = "未命名主控",
    epithet = "",
    tier = 0,
    tierText = "",
    level = null,
    statusChipHtml = "",
    isReadOnly = false,
    metaPills = [],
    gallery = [],
    portraitIndex = 0,
    manageAttr = "data-manage-portrait",
    lightboxAttr = "data-open-lightbox",
    stepAttr = "data-portrait-step",
    editButtonHtml = "",
    resources = null,
    money = null,
    destinyPoints = null,
    statuses = [],
    showZeroCurrency = false,
    sublineItems = [],
    portraitNote = "",
  } = {}, esc = defaultEsc) {
    const safeIdx = gallery.length ? Math.max(0, Math.min(gallery.length - 1, portraitIndex)) : 0;
    const currentPhoto = gallery[safeIdx] || null;
    const badgeInfo = normalizeTierAndLevelDisplay({ tier, tierText, level });
    const resolvedTier = badgeInfo.tier;
    const resolvedTierText = badgeInfo.tierText;
    const resolvedLevelText = badgeInfo.levelText;
    const cleanEpithet = dedupeHeroSubtitle(epithet, {
      tier: resolvedTier,
      tierText: resolvedTierText,
      level: badgeInfo.levelNum,
      isReadOnly,
      stripTavernOrigin: true,
    });

    const resObj = resources && typeof resources === "object" ? resources : {};
    const resList = [
      { key: "hp", label: "HP", data: parseResourcePair(resObj.hp ?? resObj.HP ?? resObj["生命"]) },
      { key: "mp", label: "MP", data: parseResourcePair(resObj.mp ?? resObj.MP ?? resObj["魔力"]) },
      { key: "sp", label: "SP", data: parseResourcePair(resObj.sp ?? resObj.SP ?? resObj["体力"]) },
    ].filter(r => r.data);

    const parsedMoney = parseCurrencyValue(money);
    const numMoney = parsedMoney ? parsedMoney.num : null;
    const numFp = destinyPoints != null && destinyPoints !== "" && Number.isFinite(Number(destinyPoints))
      ? Number(destinyPoints) : null;
    const hasRes = resList.length > 0;
    const showFp = numFp !== null && (showZeroCurrency || hasRes || numFp > 0 || (numMoney !== null && numMoney > 0));
    const showMoney = parsedMoney !== null && (showZeroCurrency || hasRes || numMoney > 0 || (numFp !== null && numFp > 0));

    const statusEffects = asList(statuses).map(eff => {
      if (typeof eff === "string") return { name: cleanText(eff), detail: "" };
      if (eff && typeof eff === "object") {
        return {
          name: cleanText(eff.name || eff.title || eff.label),
          detail: cleanText(eff.description || eff.effect || eff.duration || eff.summary),
        };
      }
      return null;
    }).filter(x => x && x.name);

    const hasVitals = hasRes || showFp || showMoney || statusEffects.length > 0;
    const cleanSubline = [...new Set(asList(sublineItems).map(cleanText).filter(Boolean))];
    const tierCompareKey = compactCompareKey(resolvedTierText);
    const levelCompareKey = compactCompareKey(resolvedLevelText);
    const epithetCompareKey = compactCompareKey(cleanEpithet);
    const seenPillKeys = new Set();
    const cleanMetaPills = asList(metaPills).filter(item => {
      if (!item) return false;
      const val = cleanText(item.value);
      if (!val) return false;
      const lbl = cleanText(item.label);
      const valKey = compactCompareKey(val);
      if (!lbl && (
        (tierCompareKey && valKey === tierCompareKey)
        || (levelCompareKey && valKey === levelCompareKey)
        || (epithetCompareKey && valKey === epithetCompareKey)
        || (isReadOnly && valKey === "酒馆存档只读")
      )) {
        return false;
      }
      const dedupeKey = `${compactCompareKey(lbl)}::${valKey}`;
      if (seenPillKeys.has(dedupeKey)) return false;
      seenPillKeys.add(dedupeKey);
      return true;
    });

    return `<section class="pro-hero-banner-card" ${resolvedTier ? `data-life-tier="${resolvedTier}" data-tier="${resolvedTier}"` : ""} aria-label="主控名片与核心状态">
      <div class="pro-hero-portrait" ${resolvedTier ? `data-life-tier="${resolvedTier}" data-tier="${resolvedTier}"` : ""}>
        <span class="gallery-art" aria-hidden="true">
          ${astrolabeSvg(76)}
          ${currentPhoto ? `<img alt="${esc(currentPhoto.title || name)}" decoding="async" data-pro-src="${esc(currentPhoto.cardUrl)}" data-pro-fallback="${esc(currentPhoto.fullUrl)}">` : ""}
        </span>
        <button type="button" class="pro-portrait-trigger" ${lightboxAttr} ${currentPhoto ? "" : 'data-no-image="true" disabled'}
          aria-label="${currentPhoto ? `沉浸放大查看 ${esc(currentPhoto.title || name)} 立绘` : "暂无立绘"}"></button>
        ${currentPhoto ? `<span class="pro-hero-zoom-badge" aria-hidden="true">看大图</span>` : ""}
        ${gallery.length > 1 ? `<div class="pro-hero-pager">
          <button type="button" ${stepAttr}="-1" aria-label="上一张立绘">‹</button>
          <span>${safeIdx + 1}/${gallery.length}</span>
          <button type="button" ${stepAttr}="1" aria-label="下一张立绘">›</button>
        </div>` : ""}
        <button type="button" class="pro-hero-manage-btn" ${manageAttr} title="管理立绘" aria-label="管理立绘">${proIcon("image", 13)}</button>
      </div>

      <div class="pro-hero-main">
        <header class="pro-hero-head">
          <div class="pro-hero-identity">
            <div class="pro-hero-name-row">
              <h2 class="pro-hero-name">${esc(name || "未命名主控")}</h2>
              ${cleanEpithet ? `<span class="pro-hero-epithet">${esc(cleanEpithet)}</span>` : ""}
              ${isReadOnly ? `<span class="pro-chip pro-chip--readonly">酒馆存档 · 只读</span>` : ""}
              ${statusChipHtml}
            </div>
            <div class="pro-hero-badges">
              ${resolvedTierText ? `<span class="pro-chip pro-chip--gold" ${resolvedTier ? `data-life-tier="${resolvedTier}"` : ""}>${esc(resolvedTierText)}</span>` : ""}
              ${resolvedLevelText ? `<span class="pro-chip">${esc(resolvedLevelText)}</span>` : ""}
              ${cleanMetaPills.map(item => `<span class="pro-chip${item.tone ? ` pro-chip--${esc(item.tone)}` : ""}">${item.label ? `<span class="pro-hero-pill-k">${esc(item.label)}</span>` : ""}${esc(item.value)}</span>`).join("")}
            </div>
          </div>
          ${editButtonHtml ? `<div class="pro-hero-head-actions">${editButtonHtml}</div>` : ""}
        </header>

        ${hasVitals ? `<div class="pro-hero-vitals-strip" aria-label="核心资源与资金">
          ${resList.length ? `<div class="pro-hero-res-bars">
            ${resList.map(r => `<div class="pro-hero-res" data-res="${r.key}">
              <div class="pro-hero-res-head"><span>${esc(r.label)}</span><strong>${esc(formatNumber(r.data.current))} / ${esc(formatNumber(r.data.max))}</strong></div>
              <div class="pro-hero-res-track" aria-hidden="true"><div class="pro-hero-res-fill" style="inline-size:${r.data.pct}%"></div></div>
            </div>`).join("")}
          </div>` : ""}
          ${(showFp || showMoney) ? `<div class="pro-hero-currency-pills">
            ${showFp ? `<span class="pro-fp-pill">${proIcon("sparkle", 13)}<span>FP</span><strong>${esc(formatNumber(numFp))}</strong></span>` : ""}
            ${showMoney ? `<span class="pro-money-pill" title="${esc(`持有资金精确值：${parsedMoney.exact}`)}">${proIcon("holdings", 13)}<span>资金</span><strong>${esc(parsedMoney.compact)}</strong></span>` : ""}
          </div>` : ""}
          ${statusEffects.length ? `<div class="pro-hero-statuses">
            <span class="pro-status-label">状态：</span>
            ${statusEffects.map(eff => `<span class="pro-chip pro-chip--gold" ${eff.detail ? `title="${esc(eff.detail)}"` : ""}>${esc(eff.name)}</span>`).join("")}
          </div>` : ""}
        </div>` : ""}

        ${(cleanSubline.length || portraitNote) ? `<footer class="pro-hero-subline">
          ${cleanSubline.map(txt => `<span>${esc(txt)}</span>`).join("")}
          ${portraitNote ? `<span class="pro-hero-portrait-note">${esc(portraitNote)}</span>` : ""}
        </footer>` : ""}
      </div>
    </section>`;
  }

  /* ==================== 聚焦镜顶部极薄一行微名片 (&mode=focus) ==================== */
  function renderFocusMicroCard({
    name = "主控",
    tier = 0,
    tierText = "",
    level = null,
    photo = null,
    resources = null,
    destinyPoints = null,
    subtitle = "",
    isReadOnly = false,
  } = {}, esc = defaultEsc) {
    const firstLetter = Array.from(cleanText(name) || "主")[0];
    const badgeInfo = normalizeTierAndLevelDisplay({ tier, tierText, level });
    const resolvedTierNum = badgeInfo.tier;
    const resolvedTier = badgeInfo.tierText;
    const resolvedLevelText = badgeInfo.levelText;
    const cleanSubtitle = dedupeHeroSubtitle(subtitle, {
      tier: resolvedTierNum,
      tierText: resolvedTier,
      level: badgeInfo.levelNum,
      isReadOnly,
      stripTavernOrigin: true,
    });
    const resObj = resources && typeof resources === "object" ? resources : {};
    const hp = parseResourcePair(resObj.hp ?? resObj.HP ?? resObj["生命"]);
    const mp = parseResourcePair(resObj.mp ?? resObj.MP ?? resObj["魔力"]);
    const sp = parseResourcePair(resObj.sp ?? resObj.SP ?? resObj["体力"]);
    const numFp = destinyPoints != null && destinyPoints !== "" && Number.isFinite(Number(destinyPoints)) ? Number(destinyPoints) : null;

    const metrics = [
      hp ? `<span class="pro-micro-metric" data-res="hp"><em>HP</em><strong>${esc(formatNumber(hp.current))}/${esc(formatNumber(hp.max))}</strong></span>` : "",
      mp ? `<span class="pro-micro-metric" data-res="mp"><em>MP</em><strong>${esc(formatNumber(mp.current))}/${esc(formatNumber(mp.max))}</strong></span>` : "",
      sp ? `<span class="pro-micro-metric" data-res="sp"><em>SP</em><strong>${esc(formatNumber(sp.current))}/${esc(formatNumber(sp.max))}</strong></span>` : "",
      numFp !== null && numFp > 0 ? `<span class="pro-micro-metric" data-res="fp"><em>FP</em><strong>${esc(formatNumber(numFp))}</strong></span>` : "",
    ].filter(Boolean);

    return `<section class="pro-focus-micro-card" ${resolvedTierNum ? `data-life-tier="${resolvedTierNum}" data-tier="${resolvedTierNum}"` : ""} aria-label="主控聚焦概览">
      <span class="pro-focus-micro-avatar" aria-hidden="true">
        <span class="pro-focus-micro-letter">${esc(firstLetter)}</span>
        ${photo?.cardUrl ? `<img alt="" decoding="async" data-pro-src="${esc(photo.cardUrl)}" data-pro-fallback="${esc(photo.fullUrl || photo.cardUrl)}">` : ""}
      </span>
      <div class="pro-focus-micro-copy">
        <div class="pro-focus-micro-top">
          <strong>${esc(name || "未命名主控")}</strong>
          ${resolvedTier ? `<span class="pro-chip pro-chip--gold">${esc(resolvedTier)}</span>` : ""}
          ${resolvedLevelText ? `<span class="pro-chip">${esc(resolvedLevelText)}</span>` : ""}
          ${cleanSubtitle ? `<span class="pro-focus-micro-sub">${esc(cleanSubtitle)}</span>` : ""}
        </div>
        ${metrics.length ? `<div class="pro-focus-micro-metrics">${metrics.join("")}</div>` : ""}
      </div>
    </section>`;
  }

  /* ==================== 主入口：mount(container, ctx) ==================== */
  const personaSections = {
    identity: ["基础信息与身份", [["race", "种族"], ["gender", "性别"], ["age", "年龄"], ["visible_identities", "显性身份", "list"], ["hidden_identities", "隐性身份", "list"], ["careers", "职业", "list"]]],
    appearance: ["外貌与常服", [["appearance", "外貌特征"], ["attire", "常服与细节"]]],
    personality: [
      "性格与演绎习惯",
      [
        ["personality_core", "性格底色"],
        ["speech_style", "说话风格"],
        ["emotional_thresholds", "情绪底线与待人分寸"],
        ["combat_temperament", "临战与战斗风格"],
        ["continue_anchors", "自动推进时的动作与神态锚点（只发「继续」时参考）", "list"],
      ],
    ],
    reputation: ["名望与重要纪事", [["reputation", "名望与声誉"], ["important_dates", "重要日期与纪事"]]],
    boundaries: ["扮演边界与防 OOC 约定", [["forbidden_ooc", "扮演边界", "list"]]],
  };

  const coreExports = Object.freeze({
    TIER_ORDINALS, ORIGIN_LABELS, VISIBILITY_META, CAUSAL_GROUPS, INJECTION_LABELS, DETAIL_TABS,
    SAVE_DETAIL_TABS, JOURNAL, normalizeProtagonistTab, resolveActiveVersion, formatRevisionLabel,
    hasBoardContent, resolveLinkedProtagonistId, resolveSaveTabs,
    normalizeProtagonistHealthSummary, openProtagonistHealthDrawer, buildProtagonistHealthPill,
    copyProtagonistShareAnchor, normalizeTierAndLevelDisplay, dedupeHeroSubtitle,
    renderHeroBannerCard, renderFocusMicroCard,
    proIcon, renderPageBanner, formatNumber, formatCompactCurrency,
    parseCurrencyValue, formatRichText,
    basenameText, defaultEsc, defaultQuery, defaultRequest, cleanText, asList, searchable,
    formatDate, tierNumber, tierLabel, normalizeVisibility, normalizeRarity, astrolabeSvg,
    showToast, copyText, bindLazyImages, resolveListPortrait, resolveDetailGallery, resolveSaveGallery,
    openLightbox, openModal, relationPortraitHtml, openCharacterPreview, confirmDialog, renderStatsCard,
    parseResourcePair, renderVitalsCard,
    renderEntitySnippet, renderVisibilityBadge, renderStatusChip, personaSections
  });
  window.MingdingProtagonistParts = { core: coreExports };
  window.ProtagonistCore = coreExports;
})();
