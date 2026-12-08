(() => {
  "use strict";

  const pinFields = ["dossierId", "branchId", "versionId", "sourceRef", "contentSHA256"];
  const CREATE_NEW_VOICE_ID = "create-new";
  const TIER_SHORT = {
    1: "一阶 · 普通",
    2: "二阶 · 中坚",
    3: "三阶 · 精英",
    4: "四阶 · 史诗",
    5: "五阶 · 传说",
    6: "六阶 · 神话",
    7: "七阶 · 神祇",
  };
  const DEFAULT_SCENES = [
    {
      id: "tavern",
      label: "酒馆偶遇与试探",
      text: "雨夜的港城石砌酒馆，壁炉火光摇曳。我端着麦酒坐到邻桌，借着一桩边陲传闻向她试探搭话。",
      builtin: true,
    },
    {
      id: "camp",
      label: "战后休整与负伤对话",
      text: "魔物袭扰刚刚平息，营地篝火旁弥漫着草药与焦铁味。我递去干净绷带与水囊，留意她肩头的伤势。",
      builtin: true,
    },
    {
      id: "negotiation",
      label: "利益谈判与底线试探",
      text: "城邦商会的私密石厅内，长桌摊开一份涉及遗迹归属的羊皮契约。我先抛出一项筹码，试探她的底线。",
      builtin: true,
    },
    {
      id: "crisis",
      label: "突发危机与并肩决断",
      text: "古遗址回廊突然崩塌，魔导灯明灭不定，退路已被断石封死。我迅速回头看向她，商议下一步突围方案。",
      builtin: true,
    },
    {
      id: "confide",
      label: "独处闲谈与秘密松口",
      text: "深夜露台外星轨清晰，四周再无旁人。我随口提起一桩旧闻，想看她是否愿意松口吐露真意。",
      builtin: true,
    },
  ];
  const COMPATIBILITY_OPTIONS = [
    { value: "default", label: "默认（不合并）" },
    { value: "merge", label: "合并相同角色连续发言" },
    { value: "semi_strict", label: "半严格（强制对话角色交替）" },
    { value: "strict", label: "严格（强制角色交替 · 用户最先）" },
    { value: "single_user", label: "单一用户消息" },
  ];
  const PRESET_FILTERS = [
    { id: "all", label: "全部段落" },
    { id: "style", label: "保留文风" },
    { id: "stripped", label: "已洗去协议" },
    { id: "review", label: "待核对" },
  ];
  const CATEGORY_META = {
    style: { label: "保留文风", tone: "green" },
    mvu: { label: "洗去 · MVU", tone: "red" },
    combat: { label: "洗去 · 战斗", tone: "red" },
    cot: { label: "洗去 · 思维链", tone: "red" },
    protocol: { label: "洗去 · 协议/宏", tone: "red" },
    review: { label: "待核对", tone: "amber" },
    disabled: { label: "原预设关闭", tone: "muted" },
  };
  const ASTROLABE_PLACEHOLDER = `<svg class="rehearsal-astrolabe" viewBox="0 0 120 120" width="96" height="96" fill="none" stroke="currentColor" aria-hidden="true">
    <circle cx="60" cy="60" r="46" stroke-width="0.9" stroke-opacity="0.45"/>
    <circle cx="60" cy="60" r="34" stroke-width="0.8" stroke-dasharray="3 4" stroke-opacity="0.55"/>
    <path d="M60 10v100M10 60h100M25 25l70 70M95 25 25 95" stroke-width="0.7" stroke-opacity="0.28"/>
    <polygon points="60,22 65,55 98,60 65,65 60,98 55,65 22,60 55,55" stroke-width="0.9" fill="currentColor" fill-opacity="0.08"/>
  </svg>`;
  const ICON_ZOOM = StudioIcons.icon("zoom", 14);
  const ICON_COPY = StudioIcons.icon("copy", 14);
  const ICON_SPARK = StudioIcons.icon("spark", 14);
  const ICON_CLOSE = StudioIcons.icon("close", 18);
  const ICON_PREV = StudioIcons.icon("back", 20);
  const ICON_NEXT = StudioIcons.icon("forward", 20);
  const ICON_BOOK = StudioIcons.icon("book", 14);
  const ICON_EXTERNAL = StudioIcons.icon("external", 13);
  const ICON_EYE = StudioIcons.icon("eye", 14);
  const ICON_EYE_OFF = StudioIcons.icon("eyeOff", 14);
  const ICON_SYNC = StudioIcons.icon("refresh", 14);
  const ICON_PLUG = StudioIcons.icon("plug", 14);
  const ICON_AGENT = StudioIcons.icon("chat", 14);
  const ICON_PLUS = StudioIcons.icon("plus", 13);
  const ICON_EDIT = StudioIcons.icon("pencil", 12);

  const pick = (record, fields = pinFields) => Object.fromEntries(
    fields.filter(key => record[key] != null).map(key => [key, record[key]]),
  );

  function stageHref(actor) {
    const actorParams = actor.sourceRef
      ? { sourceRef: actor.sourceRef, contentSHA256: actor.contentSHA256 }
      : { dossier: actor.dossierId, branch: actor.branchId || "main", version: actor.versionId };
    const params = new URLSearchParams({ view: "rehearsal" });
    for (const [key, value] of Object.entries(actorParams)) {
      if (value) params.set(key, value);
    }
    return `/?${params}`;
  }

  function returnHref(pageParams) {
    const raw = pageParams.get("rehearsalReturn");
    if (!raw?.startsWith("/?") || raw.length > 1600) return null;
    const address = new URL(raw, location.origin);
    if (address.origin !== location.origin || address.pathname !== "/" || address.hash) return null;
    const stage = address.searchParams;
    if (stage.get("view") !== "rehearsal") return null;
    const sourceRef = stage.get("sourceRef");
    if (sourceRef) {
      const contentSHA256 = stage.get("contentSHA256");
      if (sourceRef !== pageParams.get("sourceRef") || !/^[a-f0-9]{64}$/.test(contentSHA256)) return null;
      return stageHref({ sourceRef, contentSHA256 });
    }
    const dossierId = stage.get("dossier");
    const branchId = stage.get("branch");
    const versionId = stage.get("version");
    if (!dossierId || dossierId !== pageParams.get("dossier") ||
        branchId !== (pageParams.get("branch") || "main") || !versionId) return null;
    return stageHref({ dossierId, branchId, versionId });
  }

  const element = (tag, className = "", text = "") => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
  };
  const button = (text, run, primary = false, extraClass = "") => {
    const cls = [primary ? "primary" : "", extraClass].filter(Boolean).join(" ");
    const node = element("button", cls, text);
    node.type = "button";
    node.dataset.run = "";
    node.addEventListener("click", run);
    return node;
  };

  function isPrivateOrLocalHost(hostname) {
    const host = String(hostname || "").replace(/\.+$/, "").replace(/^\[|\]$/g, "").toLowerCase();
    if (!host || host === "localhost" || /\.(?:local|localhost|internal|home\.arpa)$/.test(host)) return true;
    if (/^\d{1,3}(?:\.\d{1,3}){3}$/.test(host)) {
      const [a, b] = host.split(".").map(Number);
      if (a === 0 || a === 10 || a === 127 || (a === 169 && b === 254)
          || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168)
          || (a === 100 && b >= 64 && b <= 127) || a >= 224) return true;
    }
    if (host.includes(":")) {
      if (host === "::1" || host === "::" || /^(?:fc|fd|fe8|fe9|fea|feb|ff)/i.test(host)
          || /^::ffff:(?:127\.|10\.|192\.168\.|169\.254\.|172\.(?:1[6-9]|2\d|3[01])\.)/i.test(host)) return true;
    }
    return false;
  }

  function safeOriginalURL(value) {
    if (typeof value !== "string" || !value) return null;
    try {
      const parsed = new URL(value);
      const allowedProto = parsed.protocol === "https:" || parsed.protocol === "http:";
      const defaultPort = parsed.protocol === "https:" ? "443" : "80";
      const portOk = !parsed.port || parsed.port === defaultPort;
      if (allowedProto && !parsed.username && !parsed.password && portOk && !isPrivateOrLocalHost(parsed.hostname)) {
        return parsed.href;
      }
    } catch { /* ignore */ }
    return null;
  }

  function mediaCandidates(source, variant = "card") {
    const urls = [];
    const primary = variant === "full" ? (source?.fullUrl || source?.cardUrl) : (source?.cardUrl || source?.fullUrl);
    if (typeof primary === "string" && primary) urls.push(primary);
    const fallback = source?.key && safeOriginalURL(source?.url);
    if (fallback && !urls.includes(fallback)) urls.push(fallback);
    if (!urls.length && typeof source?.url === "string" && source.url.startsWith("/")) urls.push(source.url);
    return urls;
  }

  function loadImageCandidates(img, urls, { onLoad, onError } = {}) {
    if (!urls.length) {
      onError?.();
      return;
    }
    let attempt = 0;
    img.referrerPolicy = "no-referrer";
    img.decoding = "async";
    const handleLoad = () => {
      img.removeEventListener("error", handleError);
      img.dataset.crop = img.naturalHeight >= img.naturalWidth ? "top" : "center";
      onLoad?.();
    };
    const handleError = () => {
      if (++attempt < urls.length) {
        img.src = urls[attempt];
      } else {
        img.removeEventListener("load", handleLoad);
        img.removeEventListener("error", handleError);
        onError?.();
      }
    };
    img.addEventListener("load", handleLoad, { once: true });
    img.addEventListener("error", handleError);
    img.src = urls[0];
  }

  function openPortraitLightbox(anchor, gallery, initialIndex, actorName, trigger) {
    if (!gallery.length) return;
    const dialog = element("dialog", "character-gallery-dialog rehearsal-lightbox");
    dialog.setAttribute("aria-label", `${actorName} 立绘预览`);
    const closeBtn = element("button", "character-gallery-close");
    closeBtn.type = "button";
    closeBtn.setAttribute("aria-label", "关闭立绘预览");
    closeBtn.innerHTML = ICON_CLOSE;
    closeBtn.addEventListener("click", () => dialog.close());
    const frame = element("div", "character-gallery-preview");
    frame.tabIndex = -1;
    const footer = element("footer");
    const caption = element("div", "character-gallery-caption");
    caption.setAttribute("aria-live", "polite");
    const titleEl = element("span");
    const posEl = element("span");
    caption.append(titleEl, posEl);
    footer.append(caption);

    let index = Math.max(0, Math.min(initialIndex, gallery.length - 1));
    let scale = 1;
    let x = 0;
    let y = 0;
    let drag = null;
    let closeTimer = 0;

    function clearCloseTimer() {
      if (closeTimer) {
        clearTimeout(closeTimer);
        closeTimer = 0;
      }
    }
    function syncCursor(dragging = false) {
      const img = frame.querySelector("img");
      if (!img) return;
      img.style.cursor = scale > 1 ? (dragging ? "grabbing" : "grab") : "zoom-out";
    }
    function clamp(val, limit) {
      return Math.max(-limit, Math.min(limit, val));
    }
    function applyTransform(nextScale, point) {
      const img = frame.querySelector("img");
      if (!img) return;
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
      syncCursor(Boolean(drag));
    }

    function showSlide(next) {
      clearCloseTimer();
      index = (next + gallery.length) % gallery.length;
      scale = 1;
      x = 0;
      y = 0;
      frame.dataset.zoomed = "false";
      const photo = gallery[index];
      titleEl.textContent = photo.title || `${actorName} · 立绘 ${index + 1}`;
      posEl.textContent = gallery.length > 1 ? `${index + 1} / ${gallery.length}` : "";
      const img = element("img");
      img.alt = `${actorName} · ${photo.title || "立绘"}`;
      const urls = (photo.sources || []).flatMap(src => mediaCandidates(src, "full"));
      frame.replaceChildren(img);
      syncCursor(false);
      loadImageCandidates(img, urls, {
        onError: () => frame.replaceChildren(element("p", "rehearsal-muted", "立绘暂时无法加载。")),
      });
    }

    if (gallery.length > 1) {
      const prevBtn = element("button");
      prevBtn.type = "button";
      prevBtn.setAttribute("aria-label", "上一张立绘");
      prevBtn.innerHTML = ICON_PREV;
      prevBtn.addEventListener("click", () => showSlide(index - 1));
      const nextBtn = element("button");
      nextBtn.type = "button";
      nextBtn.setAttribute("aria-label", "下一张立绘");
      nextBtn.innerHTML = ICON_NEXT;
      nextBtn.addEventListener("click", () => showSlide(index + 1));
      footer.prepend(prevBtn);
      footer.append(nextBtn);
      dialog.addEventListener("keydown", event => {
        if (event.key === "ArrowLeft") {
          event.preventDefault();
          showSlide(index - 1);
        } else if (event.key === "ArrowRight") {
          event.preventDefault();
          showSlide(index + 1);
        }
      });
    }

    frame.addEventListener("wheel", event => {
      if (!event.target.closest("img")) return;
      event.preventDefault();
      clearCloseTimer();
      applyTransform(Math.max(1, Math.min(2.4, scale + (event.deltaY < 0 ? 0.25 : -0.25))), event);
    }, { passive: false });
    frame.addEventListener("click", event => {
      if (!event.target.closest("img")) return;
      if (scale > 1) return;
      if (event.detail > 1) {
        clearCloseTimer();
        return;
      }
      clearCloseTimer();
      closeTimer = window.setTimeout(() => {
        closeTimer = 0;
        if (scale <= 1 && dialog.open) dialog.close();
      }, 220);
    });
    frame.addEventListener("dblclick", event => {
      if (!event.target.closest("img")) return;
      clearCloseTimer();
      applyTransform(scale > 1 ? 1 : 1.8, event);
    });
    frame.addEventListener("pointerdown", event => {
      if (event.target === frame) {
        clearCloseTimer();
        dialog.close();
        return;
      }
      if (scale <= 1 || !event.target.closest("img")) return;
      drag = { px: event.clientX, py: event.clientY, sx: x, sy: y };
      frame.dataset.dragging = "true";
      syncCursor(true);
      frame.setPointerCapture?.(event.pointerId);
    });
    frame.addEventListener("pointermove", event => {
      if (!drag) return;
      x = drag.sx + (event.clientX - drag.px);
      y = drag.sy + (event.clientY - drag.py);
      applyTransform(scale);
    });
    const endDrag = () => {
      drag = null;
      delete frame.dataset.dragging;
      syncCursor(false);
    };
    frame.addEventListener("pointerup", endDrag);
    frame.addEventListener("pointercancel", endDrag);
    dialog.addEventListener("click", event => {
      if (event.target === dialog) {
        clearCloseTimer();
        dialog.close();
      }
    });
    dialog.addEventListener("close", () => {
      clearCloseTimer();
      dialog.remove();
      trigger?.focus?.({ preventScroll: true });
    });

    dialog.append(closeBtn, frame, footer);
    anchor.append(dialog);
    showSlide(index);
    dialog.showModal();
    frame.focus({ preventScroll: true });
  }

  function request(action, data) {
    const send = () => sendRequest(action, data);
    const writes = ["session_save", "session_clear", "scene_save", "scene_delete", "scenes_reset",
      "connection_save", "connection_delete", "connection_select", "preset_select", "preset_import", "preset_adjust"];
    return window.StudioSync && writes.includes(action) ? StudioSync.withWrite(["rehearsal"], send) : send();
  }

  async function sendRequest(action, data) {
    const response = await fetch("/api/studio/rehearsal", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      cache: "no-store",
      body: JSON.stringify({ action, ...data }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "试戏房暂时无法响应。");
    return result;
  }

  function render(main, params) {
    StudioPage.title("试戏房");
    const dossierId = params.get("dossier");
    const route = dossierId
      ? { dossierId, branchId: params.get("branch") || "main" }
      : { sourceRef: params.get("sourceRef") || params.get("ref"), contentSHA256: params.get("contentSHA256") };
    const initialPin = { ...pick(route), ...(params.get("version") ? { versionId: params.get("version") } : {}) };

    const root = element("section", "rehearsal");
    root.innerHTML = `
      <a class="sheet-return rehearsal-return" data-role="back" hidden>
            <span class="sheet-return-arrow" aria-hidden="true">←</span>
            <span class="sheet-return-label">返回角色</span>
      </a>
      <header class="rehearsal-heading">
        <div class="rehearsal-heading-left">
          <div class="rehearsal-title-block">
            <span class="rehearsal-eyebrow">STAGE REHEARSAL · 典籍试戏房</span>
            <h1>角色试戏房</h1>
            <p data-role="actor" class="rehearsal-muted">正在读取角色稿…</p>
          </div>
        </div>
      </header>

      <div class="rehearsal-grid">
        <aside class="rehearsal-cast" aria-label="角色幕布与速览">
          <div class="rehearsal-cast-stage">
            <div class="rehearsal-portrait-card" data-role="portraitCard">
              <div class="rehearsal-portrait-art" data-role="portraitArt">${ASTROLABE_PLACEHOLDER}</div>
              <button type="button" class="rehearsal-portrait-trigger" data-role="portraitZoom" aria-label="放大查看角色立绘" hidden>
                <span class="rehearsal-portrait-zoom-chip">${ICON_ZOOM}<span data-role="portraitZoomLabel">放大立绘</span></span>
              </button>
              <div class="rehearsal-portrait-caption">
                <strong class="rehearsal-portrait-name" data-role="castName">载入中…</strong>
                <span class="rehearsal-portrait-tier" data-role="castTier" hidden></span>
              </div>
            </div>
            <div class="rehearsal-gallery-dots" data-role="gallerySwitch" hidden></div>
            <div class="rehearsal-cast-meta">
              <div class="rehearsal-source-row" data-role="sourceBadgeRow"></div>
              <dl class="rehearsal-hints-list" data-role="profileHints" hidden></dl>
            </div>
            <div class="rehearsal-cast-extra">
              <div class="rehearsal-cast-actions" data-role="castActions">
                <button type="button" class="rehearsal-cast-btn rehearsal-cast-btn--ref" data-rehearsal-open-ref data-role="openRefBtn" data-requires-actor title="在当前页弹窗速览角色设定与原文，不离开试戏房">
                  ${ICON_BOOK}<span>速览设定（弹窗）</span>
                </button>
                <a class="rehearsal-cast-btn studio-action" data-role="actorDetailLink" title="跳转到角色完整档案页" hidden>
                  ${ICON_EXTERNAL}<span>打开完整档案</span>
                </a>
              </div>
              <blockquote class="rehearsal-quote" data-role="castQuote" hidden></blockquote>
              <div class="rehearsal-voice-summary" data-role="voiceSummary"></div>
            </div>
          </div>

          <section class="rehearsal-card rehearsal-version-card" data-role="versionCard" hidden>
            <h2 class="rehearsal-card-title">上场角色稿</h2>
            <label class="rehearsal-label">上场版本<select data-role="versions"></select></label>
            <div class="rehearsal-actions" data-role="versionsActions"></div>
          </section>
        </aside>

        <section class="rehearsal-stage" aria-label="试戏剧场">
          <div class="rehearsal-mode-bar" data-role="modeBar">
            <div class="rehearsal-mode-switch" role="tablist" aria-label="试戏驱动方式">
              <button type="button" class="rehearsal-mode-tab" role="tab" data-rehearsal-mode="api" aria-selected="true">
                ${ICON_PLUG}<span>外部模型直连</span>
              </button>
              <button type="button" class="rehearsal-mode-tab" role="tab" data-rehearsal-mode="agent" aria-selected="false">
                ${ICON_AGENT}<span>聊天助手代演</span>
              </button>
            </div>
            <button type="button" class="rehearsal-ghost-btn rehearsal-sync-btn" data-rehearsal-sync-session data-role="syncSessionBtn" data-requires-actor>
              ${ICON_SYNC}<span>同步助手新台词</span>
            </button>
          </div>
          <div class="rehearsal-no-api-guide" data-role="noApiGuide" hidden>
            <span class="rehearsal-no-api-text">尚未配置接口？可直接切换「聊天助手代演」，免接口与角色对戏并自动回填台词。</span>
            <button type="button" class="rehearsal-btn-compact rehearsal-guide-switch" data-role="switchAgentFromGuide">切到助手代演</button>
          </div>

          <div class="rehearsal-scene-dock">
            <div class="rehearsal-scene-head">
              <span class="rehearsal-section-kicker">本场情境</span>
              <span class="rehearsal-scene-note" data-role="sceneLockNote">点选常用情境一键填入，或自由手写</span>
              <div class="rehearsal-scene-head-actions">
                <button type="button" class="rehearsal-ghost-btn" data-rehearsal-save-scene data-role="openSaveScene">${ICON_PLUS}<span>存为常用情境</span></button>
                <button type="button" class="rehearsal-ghost-btn" data-rehearsal-reset-scenes data-role="resetScenes" hidden>恢复默认情境</button>
                <button type="button" class="rehearsal-ghost-btn" data-role="clearScene" hidden>清空情境</button>
              </div>
            </div>
            <div class="rehearsal-scene-chips" role="group" aria-label="常用试戏情境" data-role="sceneChips"></div>
            <div class="rehearsal-save-scene-bar" data-role="saveSceneBar" hidden>
              <input type="text" data-role="sceneLabelInput" maxlength="40" placeholder="给这个情境起个简短名称，如：雪夜审讯">
              <button type="button" class="rehearsal-btn-compact" data-rehearsal-save-scene-confirm data-role="confirmSaveScene">保存到情境库</button>
              <button type="button" class="rehearsal-ghost-btn" data-role="cancelSaveScene">取消</button>
            </div>
            <label class="rehearsal-label rehearsal-scene-label">
              <span class="rehearsal-sr">场景</span>
              <textarea data-role="scene" rows="2" maxlength="1000" placeholder="定下一处西幻情境：例如雨夜酒馆的试探、营地篝火旁的包扎、或是古遗址石厅里的契约谈判…"></textarea>
            </label>
          </div>

          <div class="rehearsal-log" data-role="log"></div>

          <div class="rehearsal-compose">
            <div class="rehearsal-compose-head">
              <label class="rehearsal-section-kicker" for="rehearsal-message-input">你的来话</label>
              <span class="rehearsal-kbd-hint" data-role="kbdHint">Ctrl + Enter 发送</span>
            </div>
            <label class="rehearsal-label">
              <span class="rehearsal-sr">你的来话</span>
              <textarea id="rehearsal-message-input" data-role="message" rows="3" maxlength="8000" placeholder="以「来人」身份说一句台词，或写下推门、递物、停步等具体动作…"></textarea>
            </label>
            <div class="rehearsal-actions rehearsal-composer-bar" data-role="composer"></div>
            <details class="rehearsal-delegate-preview" data-role="delegatePreview" hidden>
              <summary>
                <span>已生成助手代演委托，发给聊天助手后会自动同步回填台词</span>
                <span class="rehearsal-muted">展开查看</span>
              </summary>
              <div class="rehearsal-delegate-body">
                <pre data-role="delegateText"></pre>
                <div class="rehearsal-actions">
                  <button type="button" class="rehearsal-btn-compact" data-role="copyDelegateAgain">${ICON_COPY}<span>复制委托口令</span></button>
                </div>
              </div>
            </details>
          </div>
        </section>

        <aside class="rehearsal-settings" aria-label="本场试戏调校">
          <details class="rehearsal-card rehearsal-drawer-card" data-role="provider">
            <summary class="rehearsal-drawer-summary">
              <span class="rehearsal-summary-main">
                <i class="rehearsal-lamp" data-role="providerLamp" data-state="idle" aria-hidden="true"></i>
                <span class="rehearsal-summary-title">模型连接</span>
                <span class="rehearsal-muted rehearsal-summary-sub" data-role="activeName"></span>
              </span>
              <span class="rehearsal-summary-hint" data-role="providerBrief">未配置</span>
            </summary>
            <div class="rehearsal-drawer-body">
              <div class="rehearsal-gemini-box">
                <button type="button" class="rehearsal-gemini-btn" data-rehearsal-gemini-preset data-role="geminiPresetBtn">
                  ${ICON_SPARK}<span>一键套用 Gemini 预设</span>
                </button>
                <p class="rehearsal-muted rehearsal-gemini-tip">自动填入推荐采样与严格交替；接口地址留空由你自填（支持官方 /v1beta/openai 或自建中转）。</p>
              </div>
              <label class="rehearsal-label">连接配置<select data-role="connections"></select></label>
              <label class="rehearsal-label">连接名称<input data-role="connectionName" maxlength="80" placeholder="例如：本地代理 / 主力模型"></label>
              <label class="rehearsal-label">接口地址<input type="url" data-role="baseURL" placeholder="https://你的接口地址/v1 或 /v1beta/openai" autocomplete="off"></label>
              <p class="rehearsal-muted rehearsal-endpoint" data-role="endpoint" aria-live="polite"></p>
              <label class="rehearsal-label">模型<input data-role="model" list="rehearsal-models" maxlength="240" autocomplete="off" placeholder="选择或手填模型名"><datalist id="rehearsal-models" data-role="modelList"></datalist></label>
              <label class="rehearsal-label">API 密钥（可选）
                <div class="rehearsal-key-row">
                  <input type="password" data-role="apiKey" maxlength="4000" autocomplete="off" placeholder="仅在本机加密保存">
                  <button type="button" class="rehearsal-key-toggle" data-rehearsal-toggle-key data-role="toggleKeyBtn" aria-pressed="false" aria-label="显示或隐藏密钥">
                    ${ICON_EYE}<span>显示</span>
                  </button>
                </div>
              </label>
              <p class="rehearsal-muted" data-role="keyStatus"></p>
              <label class="rehearsal-inline" data-role="clearKeyLabel" hidden><input type="checkbox" data-role="clearKey">清除已保存密钥</label>
              <label class="rehearsal-label">提示词后处理
                <select data-role="compatibility">
                  ${COMPATIBILITY_OPTIONS.map(opt => `<option value="${opt.value}">${opt.label}</option>`).join("")}
                </select>
              </label>
              <details class="rehearsal-advanced" data-role="advancedSampling"><summary>高级采样参数</summary><div data-role="sampling"></div></details>
              <label class="rehearsal-label">附加参数（选填，JSON）
                <textarea class="rehearsal-extra-input" data-rehearsal-extra-params data-role="extraParams" rows="2" spellcheck="false" placeholder='例如：{"reasoning_effort": "low"}'></textarea>
              </label>
              <p class="rehearsal-muted rehearsal-extra-hint" data-role="extraParamsHint" aria-live="polite"></p>
              <div class="rehearsal-actions rehearsal-conn-actions" data-role="connectionActions"></div>
              <p class="rehearsal-muted" data-role="connectionStatus" role="status"></p>
              <div class="rehearsal-test-reply" data-role="connectionTestResult" hidden></div>
            </div>
          </details>
        </aside>

        <details class="rehearsal-card rehearsal-drawer-card rehearsal-preset" data-role="presetCard">
          <summary class="rehearsal-drawer-summary rehearsal-preset-summary-head">
            <div class="rehearsal-summary-top">
              <span class="rehearsal-summary-main">
                <i class="rehearsal-lamp" data-role="presetLamp" data-state="idle" aria-hidden="true"></i>
                <span class="rehearsal-summary-title">文风预设洗词器</span>
                <span class="rehearsal-muted rehearsal-summary-sub" data-role="currentPreset"></span>
              </span>
              <span class="rehearsal-summary-hint" data-role="presetToggleHint">展开</span>
            </div>
            <div class="rehearsal-preset-digest" data-role="presetDigest"></div>
          </summary>
          <div class="rehearsal-preset-body">
            <div class="rehearsal-preset-controls">
              <div class="rehearsal-preset-toolbar">
                <label class="rehearsal-label">文风预设<select data-role="presetChoices"></select></label>
                <label class="rehearsal-label">另选本地文件<input type="file" data-role="file" accept=".json,.txt,application/json,text/plain"></label>
              </div>
              <p class="rehearsal-muted rehearsal-preset-statusline" data-role="presetStatus">未导入预设</p>
              <label class="rehearsal-label" data-role="orderLabel" hidden>原预设顺序<select data-role="orders"></select></label>
              <div class="rehearsal-preset-filters" role="group" aria-label="按洗词状态筛选段落" data-role="presetFilters"></div>
              <div data-role="presets" class="rehearsal-preset-list"></div>
            </div>
            <details class="rehearsal-style-preview" data-role="stylePreview" hidden open>
              <summary>
                <span>最终发送的文风</span>
                <span class="rehearsal-muted" data-role="styleMeta"></span>
              </summary>
              <pre data-role="styleText"></pre>
            </details>
          </div>
        </details>
      </div>

      <p data-role="status" class="rehearsal-status" role="status" aria-live="polite"></p>

      <section class="rehearsal-card rehearsal-preview" data-role="requestPreview" hidden>
        <div class="rehearsal-preview-head">
          <div>
            <h2>模型请求预览</h2>
            <p class="rehearsal-muted" data-role="requestSummary"></p>
          </div>
          <button type="button" class="rehearsal-ghost-btn" data-role="closeRequestPreview">收起预览</button>
        </div>
        <div data-role="requestMessages"></div>
      </section>

      <dialog class="rehearsal-adoption-dialog studio-glass-dialog" data-role="adoption" aria-labelledby="rehearsal-adoption-title" hidden>
        <div class="rehearsal-adoption-shell">
          <header class="rehearsal-adoption-head">
            <div>
              <span class="rehearsal-eyebrow">VOICE ADOPTION · 语料回收预演</span>
              <h2 id="rehearsal-adoption-title">采用选段并写入语料</h2>
              <p class="rehearsal-muted" data-role="adoptionTarget"></p>
            </div>
            <button type="button" class="rehearsal-dialog-close" data-role="adoptionClose" aria-label="关闭回收预演">${ICON_CLOSE}</button>
          </header>
          <div class="rehearsal-adoption-body">
            <div class="rehearsal-adoption-notice" data-role="adoptionNewNotice" hidden></div>
            <div class="rehearsal-adoption-controls">
              <label class="rehearsal-label">语料位置<select data-role="targets"></select></label>
              <div class="rehearsal-new-voice-field" data-role="newVoiceWrap" hidden>
                <label class="rehearsal-label">新角色语料标题
                  <div class="rehearsal-new-voice-row">
                    <input type="text" data-role="newVoiceLabel" maxlength="52" placeholder="例如：角色语料 · 对话示例">
                    <button type="button" data-role="refreshNewVoice">更新预览</button>
                  </div>
                </label>
                <p class="rehearsal-muted">将自动以 <code>【标题】</code> 安全追加在正文末尾，不覆写原有设定与脚本。</p>
              </div>
            </div>
            <div class="rehearsal-diff-frame">
              <div class="rehearsal-diff-legend">
                <span>写入位置预览</span>
                <span class="rehearsal-diff-tag">+ 绿色为本次安全新增</span>
              </div>
              <div data-role="adoptionDiff"></div>
            </div>
          </div>
          <footer class="rehearsal-actions rehearsal-adoption-foot" data-role="adoptionActions"></footer>
        </div>
      </dialog>

      <dialog class="rehearsal-ref-dialog studio-glass-dialog" data-role="refDialog" aria-labelledby="rehearsal-ref-title" hidden>
        <div class="rehearsal-ref-shell">
          <header class="rehearsal-ref-head">
            <div class="rehearsal-ref-head-info">
              <span class="rehearsal-eyebrow">CHARACTER CODEX · 随手查阅</span>
              <h2 id="rehearsal-ref-title" data-role="refTitle">角色设定与原文</h2>
              <p class="rehearsal-muted" data-role="refMeta"></p>
            </div>
            <button type="button" class="rehearsal-dialog-close" data-role="refClose" aria-label="关闭设定阅览小窗">${ICON_CLOSE}</button>
          </header>
          <div class="rehearsal-ref-toolbar">
            <div class="rehearsal-ref-tabs" role="tablist" aria-label="设定视图切换">
              <button type="button" class="rehearsal-ref-tab" role="tab" data-ref-tab="reading" aria-selected="true">阅读版</button>
              <button type="button" class="rehearsal-ref-tab" role="tab" data-ref-tab="raw" aria-selected="false">原文</button>
            </div>
            <div class="rehearsal-ref-toolbar-right">
              <span class="rehearsal-muted" data-role="refStats"></span>
              <button type="button" class="rehearsal-ghost-btn rehearsal-btn-compact" data-role="refCopyRaw" hidden>${ICON_COPY}<span>复制原文</span></button>
            </div>
          </div>
          <div class="rehearsal-ref-body">
            <div class="rehearsal-ref-pane" data-role="refReadingPane" role="tabpanel"></div>
            <div class="rehearsal-ref-pane" data-role="refRawPane" role="tabpanel" hidden>
              <pre class="rehearsal-ref-raw" data-role="refRawText"></pre>
            </div>
          </div>
        </div>
      </dialog>
    `;
    main.replaceChildren(root);
    window.StudioControls?.enhanceSelects(root);

    const field = name => root.querySelector(`[data-role="${name}"]`);
    const state = {
      actor: null,
      galleryIndex: 0,
      turns: [],
      presetSelection: null,
      presetData: null,
      presetFilter: "all",
      connection: null,
      connectionsList: [],
      edits: {},
      orderId: null,
      pending: null,
      choice: null,
      busy: false,
      activeQuickScene: null,
      mode: "api",
      scenes: DEFAULT_SCENES.map(item => ({ ...item })),
      builtinSceneCount: DEFAULT_SCENES.length,
      editingSceneId: null,
      actorRefCache: new Map(),
      refTab: "reading",
      refTrigger: null,
      lastDelegatedMessage: "",
      endpointTimer: null,
    };

    const sampling = [
      ["temperature", 0, 2, 0.01],
      ["top_p", 0, 1, 0.01],
      ["frequency_penalty", -2, 2, 0.01],
      ["presence_penalty", -2, 2, 0.01],
      ["max_tokens", 1, 32768, 1],
    ];
    for (const [name, min, max, step] of sampling) {
      const label = element("label", "rehearsal-label", name);
      const input = element("input");
      Object.assign(input, { type: "number", min, max, step });
      input.dataset.rehearsalParameter = name;
      label.append(input);
      field("sampling").append(label);
    }

    // 全局常用试戏情境库渲染与管理
    const chipHost = field("sceneChips");

    function closeSaveSceneBar() {
      state.editingSceneId = null;
      field("saveSceneBar").hidden = true;
      field("sceneLabelInput").value = "";
      field("confirmSaveScene").textContent = "保存到情境库";
    }

    function openSaveSceneBar(existing = null) {
      const sceneBox = field("scene");
      if (existing) {
        if (sceneBox.readOnly) {
          status("本场情境已定锚；点击「清空本场」后可修改情境内容。");
          return;
        }
        state.editingSceneId = existing.id;
        sceneBox.value = existing.text;
        field("sceneLabelInput").value = existing.label;
        field("confirmSaveScene").textContent = "更新常用情境";
        field("saveSceneBar").hidden = false;
        syncSceneUI();
        field("sceneLabelInput").focus();
        return;
      }
      if (!sceneBox.value.trim()) {
        status("请先在下方写好情境描述，再存为常用情境。");
        sceneBox.focus();
        return;
      }
      state.editingSceneId = null;
      field("sceneLabelInput").value = "";
      field("confirmSaveScene").textContent = "保存到情境库";
      field("saveSceneBar").hidden = false;
      field("sceneLabelInput").focus();
    }

    function applyScenesResponse(result) {
      const list = Array.isArray(result?.scenes) ? result.scenes : [];
      state.scenes = list.length ? list : DEFAULT_SCENES.map(item => ({ ...item }));
      const builtinCount = Number.isFinite(result?.builtinCount)
        ? result.builtinCount
        : state.scenes.filter(item => item.builtin).length;
      state.builtinSceneCount = builtinCount;
      renderSceneChips();
    }

    function renderSceneChips() {
      chipHost.replaceChildren();
      for (const item of state.scenes) {
        const wrap = element("span", `rehearsal-scene-chip-wrap${item.builtin ? "" : " is-custom"}`);
        wrap.dataset.sceneItem = item.id;
        const chip = element("button", "rehearsal-scene-chip", item.label);
        chip.type = "button";
        chip.dataset.scenePreset = item.id;
        chip.setAttribute("aria-pressed", "false");
        chip.title = item.text;
        chip.addEventListener("click", () => {
          const sceneBox = field("scene");
          if (sceneBox.readOnly) {
            status("本场情境已定锚；点击下方「清空本场」后可切换新场景。");
            return;
          }
          sceneBox.value = item.text;
          state.activeQuickScene = item.id;
          syncSceneUI();
          sceneBox.focus();
          status(`已填入情境「${item.label}」，可随时自由改写。`);
        });
        wrap.append(chip);

        if (!item.builtin) {
          const editBtn = element("button", "rehearsal-scene-chip-act rehearsal-scene-chip-edit");
          editBtn.type = "button";
          editBtn.dataset.sceneEdit = item.id;
          editBtn.setAttribute("aria-label", `编辑情境「${item.label}」`);
          editBtn.title = "编辑此常用情境";
          editBtn.innerHTML = ICON_EDIT;
          editBtn.addEventListener("click", () => openSaveSceneBar(item));
          wrap.append(editBtn);
        }

        const delBtn = element("button", "rehearsal-scene-chip-act rehearsal-scene-chip-del", "×");
        delBtn.type = "button";
        delBtn.dataset.sceneDelete = item.id;
        delBtn.setAttribute("aria-label", item.builtin ? `隐藏默认情境「${item.label}」` : `删除自定义情境「${item.label}」`);
        delBtn.title = item.builtin ? "隐藏此默认情境" : "删除此常用情境";
        delBtn.addEventListener("click", () => run(async () => {
          const res = await request("scene_delete", { sceneId: item.id });
          if (state.editingSceneId === item.id) closeSaveSceneBar();
          applyScenesResponse(res);
          status(item.builtin ? `已隐藏默认情境「${item.label}」，可随时点「恢复默认情境」找回。` : `已删除常用情境「${item.label}」。`);
        }));
        wrap.append(delBtn);

        chipHost.append(wrap);
      }
      field("resetScenes").hidden = state.builtinSceneCount >= DEFAULT_SCENES.length;
      syncSceneUI();
    }

    // 渲染预设洗词过滤芯片
    const filterHost = field("presetFilters");
    for (const item of PRESET_FILTERS) {
      const chip = element("button", "rehearsal-filter-chip", item.label);
      chip.type = "button";
      chip.dataset.presetFilter = item.id;
      chip.setAttribute("aria-pressed", String(item.id === state.presetFilter));
      chip.addEventListener("click", () => {
        state.presetFilter = item.id;
        for (const node of filterHost.querySelectorAll("button")) {
          node.setAttribute("aria-pressed", String(node.dataset.presetFilter === state.presetFilter));
        }
        if (state.presetData) renderPresetPrompts(state.presetData);
      });
      filterHost.append(chip);
    }

    field("scene").value = params.get("scene") || "";

    function syncSceneUI() {
      const sceneBox = field("scene");
      const locked = sceneBox.readOnly;
      const hasText = Boolean(sceneBox.value.trim());
      field("clearScene").hidden = locked || !hasText;
      field("openSaveScene").disabled = state.busy;
      field("resetScenes").disabled = state.busy;
      field("confirmSaveScene").disabled = state.busy;
      field("sceneLockNote").textContent = locked
        ? "本场情境已定锚 · 清空本场可换新场景"
        : "点选常用情境一键填入，或自由手写";
      for (const chip of chipHost.querySelectorAll("button[data-scene-preset]")) {
        const preset = state.scenes.find(row => row.id === chip.dataset.scenePreset);
        const active = Boolean(preset && sceneBox.value.trim() === preset.text);
        chip.setAttribute("aria-pressed", String(active));
        chip.disabled = state.busy || locked;
      }
      for (const act of chipHost.querySelectorAll(".rehearsal-scene-chip-act")) {
        act.disabled = state.busy;
      }
    }

    field("scene").addEventListener("input", () => {
      state.activeQuickScene = null;
      syncSceneUI();
    });
    field("clearScene").addEventListener("click", () => {
      if (field("scene").readOnly) return;
      field("scene").value = "";
      state.activeQuickScene = null;
      syncSceneUI();
      field("scene").focus();
    });
    field("openSaveScene").addEventListener("click", () => {
      if (!field("saveSceneBar").hidden && !state.editingSceneId) {
        closeSaveSceneBar();
      } else {
        openSaveSceneBar();
      }
    });
    field("cancelSaveScene").addEventListener("click", closeSaveSceneBar);
    field("confirmSaveScene").addEventListener("click", () => run(async () => {
      const label = field("sceneLabelInput").value.trim();
      const text = field("scene").value.trim();
      if (!label) {
        field("sceneLabelInput").focus();
        throw new Error("请先给常用情境起一个简短名称。");
      }
      if (!text) {
        field("scene").focus();
        throw new Error("请先写好情境正文，再保存到情境库。");
      }
      const isEdit = Boolean(state.editingSceneId);
      const res = await request("scene_save", {
        ...(state.editingSceneId ? { sceneId: state.editingSceneId } : {}),
        label,
        text,
      });
      closeSaveSceneBar();
      applyScenesResponse(res);
      status(isEdit ? `已更新常用情境「${label}」，全站角色均可复用。` : `已保存常用情境「${label}」，跨角色随时可点选。`);
    }));
    field("sceneLabelInput").addEventListener("keydown", event => {
      if (event.key === "Enter") {
        event.preventDefault();
        field("confirmSaveScene").click();
      } else if (event.key === "Escape") {
        closeSaveSceneBar();
      }
    });
    field("resetScenes").addEventListener("click", () => run(async () => {
      const res = await request("scenes_reset", {});
      applyScenesResponse(res);
      status("已恢复全部默认西幻情境。");
    }));

    function status(text, error = false) {
      field("status").textContent = text;
      field("status").classList.toggle("rehearsal-error", error);
    }

    function buttonsState() {
      for (const node of root.querySelectorAll("[data-run], [data-role='versions'], [data-role='file'], [data-role='orders'], [data-role='connections'], [data-role='presetChoices'], [data-rehearsal-sync-session], [data-rehearsal-open-ref]")) {
        node.disabled = state.busy || (node.dataset.requiresActor === "" && !state.actor);
      }
      const deleteConnBtn = root.querySelector("[data-rehearsal-delete-conn]");
      if (deleteConnBtn) deleteConnBtn.disabled = state.busy || !state.connection;
      const toggleKeyBtn = field("toggleKeyBtn");
      if (toggleKeyBtn) toggleKeyBtn.disabled = state.busy;
      const geminiBtn = field("geminiPresetBtn");
      if (geminiBtn) geminiBtn.disabled = state.busy;
      syncSceneUI();
    }

    async function run(action) {
      if (state.busy) return;
      state.busy = true;
      buttonsState();
      try {
        await action();
      } catch (error) {
        status(error.message || "试戏房暂时无法响应。", true);
      } finally {
        state.busy = false;
        buttonsState();
      }
    }

    function renderPortraitStage(actor) {
      const card = field("portraitCard");
      const art = field("portraitArt");
      const zoomBtn = field("portraitZoom");
      const zoomLabel = field("portraitZoomLabel");
      const switcher = field("gallerySwitch");

      if (actor.lifeTier >= 1 && actor.lifeTier <= 7) {
        card.dataset.lifeTier = String(actor.lifeTier);
      } else {
        delete card.dataset.lifeTier;
      }

      field("castName").textContent = actor.name || "未命名角色";
      const tierEl = field("castTier");
      const tierParts = [
        actor.lifeTierLabel || (actor.lifeTier ? TIER_SHORT[actor.lifeTier] : ""),
        actor.level ? `Lv.${actor.level}` : "",
      ].filter(Boolean);
      tierEl.textContent = tierParts.join(" · ");
      tierEl.hidden = !tierParts.length;

      const gallery = Array.isArray(actor.gallery) && actor.gallery.length
        ? actor.gallery
        : (actor.portrait ? [{ title: "主立绘", sources: [actor.portrait] }] : []);
      state.galleryIndex = Math.max(0, Math.min(state.galleryIndex, Math.max(0, gallery.length - 1)));

      function mountPhoto(idx) {
        state.galleryIndex = idx;
        art.dataset.loaded = "false";
        art.innerHTML = ASTROLABE_PLACEHOLDER;
        const initial = element("span", "rehearsal-portrait-monogram", (actor.name || "角").trim().slice(0, 1));
        art.append(initial);
        const photo = gallery[idx];
        const urls = photo ? (photo.sources || []).flatMap(src => mediaCandidates(src, "card")) : [];
        if (urls.length) {
          const img = element("img");
          img.alt = `${actor.name}立绘`;
          art.append(img);
          loadImageCandidates(img, urls, {
            onLoad: () => {
              art.dataset.loaded = "true";
            },
            onError: () => {
              img.remove();
              art.dataset.loaded = "false";
            },
          });
          zoomBtn.hidden = false;
          zoomLabel.textContent = gallery.length > 1 ? `放大 (${idx + 1}/${gallery.length})` : "放大立绘";
        } else {
          zoomBtn.hidden = true;
        }
        for (const dot of switcher.querySelectorAll("button")) {
          dot.setAttribute("aria-pressed", String(Number(dot.dataset.photoIndex) === idx));
        }
      }

      zoomBtn.onclick = () => openPortraitLightbox(root, gallery, state.galleryIndex, actor.name, zoomBtn);
      switcher.replaceChildren();
      if (gallery.length > 1) {
        switcher.hidden = false;
        gallery.forEach((photo, idx) => {
          const tab = element("button", "rehearsal-gallery-tab", photo.title || `立绘 ${idx + 1}`);
          tab.type = "button";
          tab.dataset.photoIndex = String(idx);
          tab.setAttribute("aria-pressed", String(idx === state.galleryIndex));
          tab.addEventListener("click", () => mountPhoto(idx));
          switcher.append(tab);
        });
      } else {
        switcher.hidden = true;
      }
      mountPhoto(state.galleryIndex);
    }

    function renderCastDetails(actor) {
      const badgeRow = field("sourceBadgeRow");
      const badges = [];
      if (actor.isReadOnlySource) {
        const tag = element("span", "rehearsal-badge rehearsal-badge--readonly", "酒馆只读原条");
        tag.title = actor.readOnlyReason || "酒馆原条只读，不可直接写回";
        badges.push(tag);
      } else {
        badges.push(element("span", "rehearsal-badge rehearsal-badge--editable", "编辑中档案 · 可回收语料"));
      }
      if (actor.lifeTier >= 1 && actor.lifeTier <= 7) {
        const tierBadge = element("span", "rehearsal-badge rehearsal-badge--tier", TIER_SHORT[actor.lifeTier] || `第${actor.lifeTier}阶`);
        tierBadge.dataset.lifeTier = String(actor.lifeTier);
        badges.push(tierBadge);
      }
      badgeRow.replaceChildren(...badges);

      const hints = actor.profileHints || {};
      const hintList = field("profileHints");
      const rows = [
        ["种族", hints.race],
        ["身份", hints.identity],
        ["底色", hints.personality],
      ].filter(([, val]) => Boolean(val));
      hintList.replaceChildren(...rows.map(([label, val]) => {
        const wrap = element("div", "rehearsal-hint-row");
        wrap.append(element("dt", "", label), element("dd", "", val));
        return wrap;
      }));
      hintList.hidden = !rows.length;

      const quoteEl = field("castQuote");
      if (hints.quote) {
        quoteEl.textContent = `“${hints.quote}”`;
        quoteEl.hidden = false;
      } else {
        quoteEl.hidden = true;
      }

      const voiceHost = field("voiceSummary");
      const sections = hints.voiceSections || [];
      voiceHost.replaceChildren();
      const head = element("div", "rehearsal-voice-head");
      head.append(
        element("span", "rehearsal-section-kicker", "角色语料"),
        element("span", "rehearsal-muted", sections.length ? `已有 ${sections.length} 节` : "暂无角色语料"),
      );
      voiceHost.append(head);
      if (sections.length) {
        const list = element("div", "rehearsal-voice-tags");
        for (const label of sections) {
          list.append(element("span", "rehearsal-voice-tag", label));
        }
        voiceHost.append(list);
      } else if (actor.canCreateVoiceSection) {
        voiceHost.append(element("p", "rehearsal-voice-guide", "当前初稿尚无角色语料；试戏后划选满意台词，可顺手新建角色语料并版本留档。"));
      }
      if (actor.isReadOnlySource) {
        voiceHost.append(element("p", "rehearsal-readonly-note", "可在台词下方选择整段或选段，开启本地修订稿并保存。"));
      }
    }

    function showActor(actor) {
      state.actor = actor;
      field("actor").textContent = [actor.name, actor.direction, actor.version].filter(Boolean).join(" ／ ");
      const back = field("back");
      back.hidden = false;
      const detailParams = actor.dossierId
        ? { dossier: actor.dossierId, branch: actor.branchId || "main" }
        : { sourceRef: actor.sourceRef, sourceMode: "panel" };
      const detailHref = `/?${new URLSearchParams({ ...detailParams, rehearsalReturn: stageHref(actor) })}`;
      back.href = detailHref;
      const backLabel = back.querySelector(".sheet-return-label");
      if (backLabel) backLabel.textContent = `返回 ${actor.name}`;
      const detailLink = field("actorDetailLink");
      if (detailLink) {
        detailLink.href = detailHref;
        detailLink.hidden = false;
      }

      field("versionCard").hidden = !actor.versions.length;
      const versions = field("versions");
      versions.replaceChildren(...actor.versions.map(version => new Option(
        `${version.label}${version.id === actor.headVersionId ? " · 当前稿" : ""}`,
        version.id,
      )));
      versions.value = actor.versionId || "";

      renderPortraitStage(actor);
      renderCastDetails(actor);
      renderChat();
    }

    const draftKey = actor => `mingding-rehearsal-draft:${stageHref(actor)}`;
    let stageReady = false;

    function rememberStage() {
      const actor = state.actor;
      if (!actor || !stageReady) return;
      const context = {
        scene: field("scene").value,
        message: field("message").value,
        mode: state.mode,
        delegatedMessage: state.lastDelegatedMessage,
        scrollY: window.scrollY,
      };
      const turns = state.turns.map(({ input, active, variants }) => ({
        input: { scene: input.scene, message: input.message, turns: input.turns, presetSelection: input.presetSelection },
        active,
        variants: variants.map(({ actor, reply, by, createdAt }) => ({
          actor: { ...pick(actor), name: actor.name, version: actor.version }, reply, by, createdAt,
        })),
      }));
      try {
        sessionStorage.setItem(draftKey(actor), JSON.stringify({ ...context, turns }));
      } catch {
        // Longer rehearsals can exceed the browser quota. Keep the unsent lines and use the saved dialogue.
        try { sessionStorage.setItem(draftKey(actor), JSON.stringify(context)); } catch { /* Browser storage may be off. */ }
      }
    }

    function restoreStage(actor, storedSession) {
      let draft;
      try { draft = JSON.parse(sessionStorage.getItem(draftKey(actor))); } catch { /* Use the saved dialogue. */ }
      const restoredDraft = typeof draft?.scene === "string" && typeof draft.message === "string" && !params.has("scene");
      if (restoredDraft) {
        field("scene").value = draft.scene;
        field("message").value = draft.message;
        state.lastDelegatedMessage = draft.delegatedMessage || "";
        if (Array.isArray(draft.turns)) {
          state.turns = draft.turns;
          field("scene").readOnly = state.turns.length > 0;
        }
        setMode(draft.mode);
        requestAnimationFrame(() => window.scrollTo({ top: Number(draft.scrollY) || 0, behavior: "instant" }));
      }
      applyIncomingSession(storedSession, { isInitial: !state.turns.length, preserveDraft: restoredDraft });
      syncSceneUI();
      stageReady = true;
    }

    for (const link of [field("back"), field("actorDetailLink")]) {
      link.addEventListener("click", event => {
        if (!state.actor) return;
        rememberStage();
        if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
          history.replaceState(history.state, "", stageHref(state.actor));
        }
      });
    }
    window.addEventListener("pagehide", rememberStage);

    async function loadActor(pin) {
      const { actor } = await request("context", pin);
      showActor(actor);
      return actor;
    }

    function parseExtraParams({ strict = false } = {}) {
      const raw = field("extraParams").value.trim();
      if (!raw) return { ok: true, value: {}, count: 0 };
      try {
        const parsed = JSON.parse(raw);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          const msg = "附加参数需为 JSON 对象（用花括号包裹，例如 {\"seed\": 42}）。";
          if (strict) throw new Error(msg);
          return { ok: false, error: msg };
        }
        return { ok: true, value: parsed, count: Object.keys(parsed).length };
      } catch (err) {
        if (strict && err instanceof Error && err.message.startsWith("附加参数")) throw err;
        const msg = "附加参数 JSON 格式有误，请检查引号、逗号与花括号。";
        if (strict) throw new Error(msg);
        return { ok: false, error: msg };
      }
    }

    function updateExtraParamsHint() {
      const input = field("extraParams");
      const hint = field("extraParamsHint");
      const raw = input.value.trim();
      if (!raw) {
        input.removeAttribute("aria-invalid");
        hint.classList.remove("rehearsal-error", "rehearsal-valid");
        hint.textContent = "选填；填写 JSON 对象后会随每次请求一并附带。";
        return;
      }
      const checked = parseExtraParams({ strict: false });
      if (checked.ok) {
        input.removeAttribute("aria-invalid");
        hint.classList.remove("rehearsal-error");
        hint.classList.add("rehearsal-valid");
        hint.textContent = `JSON 格式正确，将附带 ${checked.count} 项附加参数。`;
      } else {
        input.setAttribute("aria-invalid", "true");
        hint.classList.remove("rehearsal-valid");
        hint.classList.add("rehearsal-error");
        hint.textContent = checked.error;
      }
    }

    function setKeyVisibility(visible) {
      const input = field("apiKey");
      const btn = field("toggleKeyBtn");
      input.type = visible ? "text" : "password";
      btn.setAttribute("aria-pressed", String(visible));
      btn.innerHTML = visible ? `${ICON_EYE_OFF}<span>隐藏</span>` : `${ICON_EYE}<span>显示</span>`;
    }

    function connectionValues({ strictExtra = true } = {}) {
      const parameters = Object.fromEntries(
        [...field("sampling").querySelectorAll("input")]
          .filter(input => input.value !== "")
          .map(input => [input.dataset.rehearsalParameter, Number(input.value)]),
      );
      const extraCheck = parseExtraParams({ strict: strictExtra });
      const extraParams = extraCheck.ok ? extraCheck.value : {};
      return {
        baseURL: field("baseURL").value.trim(),
        model: field("model").value.trim(),
        apiKey: field("apiKey").value,
        clearKey: field("clearKey").checked,
        compatibility: field("compatibility").value,
        parameters,
        extraParams,
      };
    }

    function provider(required = true) {
      const values = connectionValues({ strictExtra: required });
      if (!values.baseURL || !values.model) {
        if (!required) return {};
        field("provider").open = true;
        field("provider").scrollIntoView({ block: "nearest", behavior: "smooth" });
        throw new Error("请先在右侧「模型连接」填写接口地址和模型，或切到「聊天助手代演」免接口对戏。");
      }
      return { provider: values, ...(state.connection && { connectionId: state.connection.id }) };
    }

    function updateNoApiGuide() {
      const hasSaved = Boolean(state.connectionsList.length || state.connection);
      const hasTypedUrl = Boolean(field("baseURL").value.trim());
      field("noApiGuide").hidden = state.mode !== "api" || hasSaved || hasTypedUrl;
    }

    function updateHeaderPills() {
      const conn = state.connection;
      const ready = Boolean(conn?.baseURL && conn?.model);
      const providerLamp = field("providerLamp");
      if (providerLamp) providerLamp.dataset.state = ready ? "ready" : "idle";
      const providerBrief = field("providerBrief");
      if (providerBrief) providerBrief.textContent = ready ? conn.model : "待配置";

      const preset = state.presetData;
      const presetLamp = field("presetLamp");
      if (presetLamp) presetLamp.dataset.state = (preset && state.presetSelection) ? "clean" : "idle";
    }

    function showConnections(result, identity = result.activeId) {
      const list = Array.isArray(result?.connections) ? result.connections : [];
      state.connectionsList = list;
      const select = field("connections");
      select.replaceChildren(new Option("新建连接", ""), ...list.map(item => new Option(item.name, item.id)));
      state.connection = list.find(item => item.id === identity) || null;
      const connection = state.connection;
      select.value = connection?.id || "";
      for (const role of ["baseURL", "model", "compatibility"]) {
        field(role).value = connection?.[role] ?? (role === "compatibility" ? "default" : "");
      }
      field("connectionName").value = connection?.name || "";
      field("connectionName").placeholder = "例如：本地代理 / 主力模型";
      field("activeName").textContent = connection ? " · " + connection.name : "";
      field("apiKey").value = "";
      setKeyVisibility(false);
      field("clearKey").checked = false;
      field("clearKeyLabel").hidden = !connection?.keySaved;
      field("keyStatus").textContent = connection?.keySaved
        ? "密钥已在本机加密保存，点右侧「显示」可查看；更换接口地址后需重新填写。"
        : "密钥未保存。";
      field("endpoint").textContent = connection?.endpoint ? `完整请求地址：${connection.endpoint}` : "";
      field("modelList").replaceChildren();
      for (const input of field("sampling").querySelectorAll("input")) {
        input.value = connection?.parameters?.[input.dataset.rehearsalParameter] ?? "";
      }
      const extra = connection?.extraParams;
      field("extraParams").value = extra && typeof extra === "object" && Object.keys(extra).length
        ? JSON.stringify(extra, null, 2)
        : "";
      updateExtraParamsHint();
      field("connectionTestResult").hidden = true;
      field("connectionTestResult").replaceChildren();
      updateHeaderPills();
      updateNoApiGuide();
      buttonsState();
    }

    function applyGeminiPreset() {
      field("baseURL").value = "";
      field("endpoint").textContent = "";
      field("compatibility").value = "strict";
      const defaults = {
        temperature: "1.0",
        top_p: "0.95",
        frequency_penalty: "",
        presence_penalty: "",
        max_tokens: "4096",
      };
      for (const input of field("sampling").querySelectorAll("input")) {
        const key = input.dataset.rehearsalParameter;
        if (Object.hasOwn(defaults, key)) input.value = defaults[key];
      }
      if (!field("connectionName").value.trim()) {
        field("connectionName").placeholder = "Gemini 试戏连接";
      }
      field("advancedSampling").open = true;
      field("connectionTestResult").hidden = true;
      field("connectionStatus").classList.remove("rehearsal-error");
      field("connectionStatus").textContent = "已套用 Gemini 推荐参数（严格交替 · 温度 1.0 · Top-P 0.95 · 上限 4096）。请填入你自己的 Gemini 官方（https://generativelanguage.googleapis.com/v1beta/openai）或中转接口地址。";
      updateNoApiGuide();
      field("baseURL").focus();
    }

    async function checkConnection(action) {
      const result = await request(action, {
        provider: connectionValues(),
        ...(state.connection && { connectionId: state.connection.id }),
      });
      const statusEl = field("connectionStatus");
      const testBox = field("connectionTestResult");
      if (action === "connection_models") {
        statusEl.textContent = result.models
          ? `已获取到 ${result.models.length} 个可用模型，可从下拉候选选择或直接手填。`
          : (result.status || "未能获取模型列表。");
        if (result.models) field("modelList").replaceChildren(...result.models.map(name => new Option(name, name)));
        statusEl.classList.toggle("rehearsal-error", !result.ok);
        testBox.hidden = true;
        return;
      }

      statusEl.textContent = result.status || (result.ok ? "连接测试成功。" : "连接测试失败。");
      statusEl.classList.toggle("rehearsal-error", !result.ok);
      if (result.ok) {
        const head = element("div", "rehearsal-test-reply-head");
        head.append(element("span", "rehearsal-test-reply-label", "模型实测回复"));
        const badges = element("span", "rehearsal-test-reply-meta");
        if (result.model) badges.append(element("span", "rehearsal-turn-badge", result.model));
        if (Number.isFinite(result.elapsedMs)) badges.append(element("span", "rehearsal-turn-badge", `${result.elapsedMs} ms`));
        head.append(badges);
        const body = element("p", "rehearsal-test-reply-body", (result.reply || "").trim() || "（接口已正常响应，返回空文本）");
        testBox.replaceChildren(head, body);
        testBox.hidden = false;
      } else {
        testBox.hidden = true;
        testBox.replaceChildren();
      }
    }

    async function refreshEndpointPreview() {
      const baseURL = field("baseURL").value.trim();
      updateNoApiGuide();
      if (!baseURL) {
        field("endpoint").textContent = "";
        return;
      }
      try {
        const result = await request("connection_endpoint", { baseURL });
        if (field("baseURL").value.trim() === baseURL) {
          field("endpoint").textContent = result.endpoint ? `完整请求地址：${result.endpoint}` : "";
        }
      } catch (error) {
        if (field("baseURL").value.trim() === baseURL) field("endpoint").textContent = error.message;
      }
    }

    function presetInput() {
      if (!state.presetSelection) return {};
      const { id, contentSHA256 } = state.presetSelection;
      return { presetSelection: { id, contentSHA256, orderId: state.orderId, presetEdits: Object.values(state.edits) } };
    }

    function turnInput() {
      return {
        scene: field("scene").value,
        message: field("message").value,
        turns: state.turns.slice(-20).map(turn => ({ user: turn.input.message, reply: turn.variants[turn.active].reply })),
        ...presetInput(),
      };
    }

    function serializeSessionTurns() {
      return state.turns.map(turn => {
        const current = turn.variants[turn.active] || turn.variants[0];
        return {
          user: turn.input.message,
          reply: current.reply,
          by: current.by || "api",
          createdAt: current.createdAt || new Date().toISOString(),
        };
      });
    }

    function hydrateTurnEntry(item, sceneText) {
      const actorSnapshot = state.actor
        ? { ...pick(state.actor), name: state.actor.name, version: state.actor.version }
        : { name: "角色", version: "" };
      return {
        input: { scene: sceneText || "", message: item.user || "" },
        active: 0,
        variants: [{
          actor: actorSnapshot,
          reply: item.reply || "",
          by: item.by || "api",
          createdAt: item.createdAt || "",
        }],
      };
    }

    function saveSessionSilent(pendingUserMessage = "") {
      if (!state.actor) return;
      request("session_save", {
        ...pick(state.actor),
        scene: field("scene").value,
        pendingUserMessage,
        turns: serializeSessionTurns(),
      }).catch(() => { /* 暂存失败不打断当前试戏 */ });
    }

    function applyIncomingSession(session, { isInitial = false, preserveDraft = false } = {}) {
      if (!session || typeof session !== "object") return 0;
      const incoming = Array.isArray(session.turns) ? session.turns : [];
      const sceneText = session.scene || field("scene").value;
      if (isInitial) {
        if (!state.turns.length) {
          if (!preserveDraft && session.scene && !field("scene").value.trim()) field("scene").value = session.scene;
          if (incoming.length) {
            state.turns = incoming.map(item => hydrateTurnEntry(item, sceneText));
            field("scene").readOnly = true;
          }
          if (!preserveDraft && session.pendingUserMessage && !field("message").value.trim()) {
            field("message").value = session.pendingUserMessage;
          }
          renderChat();
          syncSceneUI();
          return incoming.length;
        }
        return 0;
      }

      const lastTurn = state.turns.at(-1);
      // 已保存回合达到上限时，新增台词会挤走最早一轮，长度不再变化。
      const cursor = lastTurn ? incoming.findLastIndex(item => item.user === lastTurn.input.message &&
        lastTurn.variants.some(variant => variant.reply === item.reply &&
          (!variant.createdAt || !item.createdAt || variant.createdAt === item.createdAt))) : -1;
      const added = !lastTurn || cursor >= 0 ? incoming.slice(cursor + 1) : incoming.slice(state.turns.length);
      if (added.length) {
        for (const item of added) {
          state.turns.push(hydrateTurnEntry(item, sceneText));
        }
        if (session.scene && !field("scene").value.trim()) field("scene").value = session.scene;
        field("scene").readOnly = true;
        const lastUser = (added.at(-1)?.user || "").trim();
        const curMsg = field("message").value.trim();
        if (!preserveDraft && curMsg && (curMsg === lastUser || curMsg === state.lastDelegatedMessage)) {
          field("message").value = "";
        }
        renderChat();
        syncSceneUI();
        return added.length;
      }

      if (incoming.length && incoming.length === state.turns.length) {
        const latestIn = incoming.at(-1);
        const latestLocal = state.turns.at(-1);
        const localActive = latestLocal?.variants?.[latestLocal.active];
        if (latestIn && localActive && latestIn.user === latestLocal.input.message &&
            latestIn.reply && !latestLocal.variants.some(v => v.reply === latestIn.reply)) {
          latestLocal.variants.push(hydrateTurnEntry(latestIn, sceneText).variants[0]);
          latestLocal.active = latestLocal.variants.length - 1;
          renderChat();
          return 1;
        }
      }
      return 0;
    }

    async function syncSession({ silent = false, canCommit = () => true } = {}) {
      const actor = state.actor;
      if (!actor) return false;
      const res = await request("session_get", pick(actor));
      if (state.actor !== actor || !canCommit() || !root.isConnected) return false;
      const added = applyIncomingSession(res.session);
      if (added > 0) {
        field("delegatePreview").hidden = true;
        status(`已同步 ${added} 轮新台词，可继续对戏或直接划选回收语料。`);
      } else if (!silent) {
        status("当前已是最新对戏记录，暂未发现新的助手回填。");
      }
    }

    function buildAgentDelegationPrompt(actor, scene, message) {
      return [
        `请在试戏房代演「${actor.name}」的下一句。`,
        `本次角色：${actor.name} · ${actor.direction || "酒馆现装角色"} · ${actor.version || "当前稿"}`,
        `试戏位置：${new URL(stageHref(actor), location.href).href}`,
        `场景：${scene}`,
        `来人说：${message}`,
        `先读这版角色设定、已选文风和前几轮对话，再用${actor.name}自己的口吻回答。请将回复记回这一场试戏，让我能在网页上对照和选段。`,
      ].join("\n");
    }

    async function delegateToAgent() {
      const actor = state.actor;
      if (!actor) throw new Error("请等待角色资料载入完成。");
      const scene = field("scene").value.trim();
      const message = field("message").value.trim();
      if (!scene || !message) throw new Error("请先填写本场情境和你的来话，再复制给聊天助手代演。");
      await request("session_save", {
        ...pick(actor),
        scene,
        pendingUserMessage: message,
        turns: serializeSessionTurns(),
      });
      state.lastDelegatedMessage = message;
      if (field("message").value.trim() === message) window.StudioSync?.clearInput(field("message"));
      if (field("scene").value.trim() === scene) window.StudioSync?.clearInput(field("scene"));
      const promptText = buildAgentDelegationPrompt(actor, scene, message);
      field("delegateText").textContent = promptText;
      field("delegatePreview").hidden = false;
      try {
        await navigator.clipboard.writeText(promptText);
        field("delegatePreview").open = false;
        status("已暂存本轮台词并复制代演委托。请粘贴发给聊天助手，回填的台词会自动出现在这里。");
      } catch {
        field("delegatePreview").open = true;
        status("已暂存本轮台词；当前浏览器未开放自动复制，请从下方委托框直接复制发给聊天助手。");
      }
    }

    async function copyPlainText(text, triggerButton) {
      try {
        await navigator.clipboard.writeText(text);
        const orig = triggerButton.textContent;
        triggerButton.textContent = "已复制 ✓";
        setTimeout(() => { triggerButton.textContent = orig; }, 1400);
      } catch {
        status("剪贴板不可用，请直接选中文字手动复制。");
      }
    }

    function renderChat() {
      const log = field("log");
      if (!state.turns.length) {
        const empty = element("div", "rehearsal-empty");
        const subText = state.mode === "agent"
          ? "选好上方常用情境并写下你的来话，点「暂存并复制助手代演委托」发给聊天助手。回填的台词会自动出现，可以直接划选回收语料。"
          : "点选上方常用情境或手写背景，再向角色抛出一句来话；尚未配置外部模型时，可直接切到「聊天助手代演」免接口对戏。";
        empty.innerHTML = `
          <div class="rehearsal-empty-mark" aria-hidden="true">✧</div>
          <p class="rehearsal-empty-title">幕布已启，静候第一句开场</p>
          <p class="rehearsal-empty-sub">${subText}</p>
        `;
        log.replaceChildren(empty);
        return;
      }

      const entries = state.turns.map((turn, index) => {
        const entry = element("section", "rehearsal-turn");

        const user = element("div", "rehearsal-message rehearsal-user");
        const userHead = element("div", "rehearsal-msg-head");
        userHead.append(
          element("span", "rehearsal-speaker", "来人"),
          element("span", "rehearsal-turn-badge", `第 ${index + 1} 幕`),
        );
        user.append(userHead, element("p", "rehearsal-user-copy", turn.input.message));
        entry.append(user);

        const replies = element("div", "rehearsal-replies");
        for (const [variant, result] of turn.variants.entries()) {
          const card = element("section", `rehearsal-message rehearsal-actor-card${variant === turn.active ? " is-current" : ""}`);
          const caption = `${result.actor.name} · ${result.actor.version} · 回应 ${variant + 1}`;
          const head = element("div", "rehearsal-msg-head");
          const speaker = element("div", "rehearsal-actor-speaker");
          const avatar = element("span", "rehearsal-mini-avatar", (result.actor.name || "角").slice(0, 1));
          const portraitSrc = state.actor?.portrait?.cardUrl;
          if (portraitSrc) {
            const img = element("img");
            img.alt = "";
            img.src = portraitSrc;
            img.addEventListener("error", () => img.remove());
            avatar.append(img);
          }
          speaker.append(avatar, element("h3", "", result.actor.name));
          const meta = element("div", "rehearsal-msg-meta");
          if (result.by === "agent") {
            const agentTag = element("span", "rehearsal-agent-badge", "助手代演");
            agentTag.dataset.by = "agent";
            meta.append(agentTag);
          }
          if (result.actor.version) {
            meta.append(element("span", "studio-version-badge", result.actor.version));
          }
          meta.append(element("span", "rehearsal-turn-badge", `回应 ${variant + 1}`));
          head.append(speaker, meta);

          const area = element("textarea", "rehearsal-response");
          area.setAttribute("aria-label", caption);
          area.value = result.reply;
          const rows = result.reply.split("\n").reduce(
            (total, line) => total + Math.max(1, Math.ceil(Array.from(line).length / 26)),
            0,
          );
          area.rows = Math.min(14, Math.max(2, rows));
          area.readOnly = true;

          // 贴身划选台词浮条（仅编辑中档案可见）
          const selBar = element("div", "rehearsal-selection-bar");
          selBar.dataset.role = "selectionBar";
          selBar.hidden = true;
          const selPreview = element("span", "rehearsal-selection-preview");
          const selActions = element("div", "rehearsal-selection-actions");
          const selBtnLabel = state.actor?.hasExistingVoiceSections === false
            ? "新建语料并回收"
            : "预演回收到语料";
          const selAdoptBtn = button(selBtnLabel, () => run(() => selectExcerpt(result, turn, area)), true, "rehearsal-btn-compact");
          selAdoptBtn.dataset.role = "floatingAdopt";
          const selCancelBtn = element("button", "rehearsal-ghost-btn", "取消");
          selCancelBtn.type = "button";
          selCancelBtn.addEventListener("click", () => {
            area.setSelectionRange(0, 0);
            selBar.hidden = true;
          });
          selActions.append(selAdoptBtn, selCancelBtn);
          selBar.append(selPreview, selActions);

          const syncSelectionBar = () => {
            if (!state.actor?.dossierId && !state.actor?.isReadOnlySource) {
              selBar.hidden = true;
              return;
            }
            const rawStart = area.selectionStart ?? 0;
            const rawEnd = area.selectionEnd ?? 0;
            const pickedText = area.value.slice(rawStart, rawEnd).trim();
            if (!pickedText) {
              selBar.hidden = true;
              return;
            }
            const snippet = pickedText.length > 26 ? pickedText.slice(0, 26) + "…" : pickedText;
            const escaped = snippet.replace(/[<>&]/g, c => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;" }[c]));
            const quoted = /^[“"「『]/.test(pickedText) ? escaped : `“${escaped}”`;
            selPreview.innerHTML = `${ICON_SPARK}<span>已选 ${Array.from(pickedText).length} 字：${quoted}</span>`;
            selBar.hidden = false;
          };
          area.addEventListener("select", syncSelectionBar);
          area.addEventListener("mouseup", syncSelectionBar);
          area.addEventListener("keyup", syncSelectionBar);

          const tools = element("div", "rehearsal-card-tools");
          const copyBtn = element("button", "rehearsal-ghost-btn", "复制台词");
          copyBtn.type = "button";
          copyBtn.innerHTML = `${ICON_COPY}<span>复制台词</span>`;
          copyBtn.addEventListener("click", () => copyPlainText(result.reply, copyBtn.querySelector("span")));
          tools.append(copyBtn);

          if (state.actor?.dossierId || state.actor?.isReadOnlySource) {
            const adoptExcerptBtn = button("预览采用选段", () => run(() => selectExcerpt(result, turn, area)), false, "rehearsal-btn-compact");
            const adoptFullBtn = button(
              state.actor.hasExistingVoiceSections === false ? "整段新建语料" : "整段预演回收",
              () => run(() => selectExcerpt(result, turn, area, { fullReply: true })),
              false,
              "rehearsal-btn-compact",
            );
            tools.append(adoptExcerptBtn, adoptFullBtn);
          }

          card.append(head, area, selBar, tools);
          replies.append(card);
        }

        const options = element("div", "rehearsal-actions rehearsal-turn-actions");
        if (index === state.turns.length - 1 && state.mode === "api") {
          options.append(button("重答这一句", () => run(() => repeatTurn(turn, turn.variants[turn.active].actor)), false, "rehearsal-btn-compact"));
        }
        if (state.mode === "api" && state.actor?.versions.length && state.actor.versionId !== turn.variants[turn.active].actor.versionId) {
          options.append(button(`用 ${state.actor.version} 重演此处`, () => run(() => repeatTurn(turn, state.actor)), false, "rehearsal-btn-compact"));
        }
        entry.append(replies, options);
        return entry;
      });
      log.replaceChildren(...entries);
      buttonsState();
    }

    async function nextTurn() {
      const actor = state.actor;
      const input = turnInput();
      if (!input.scene.trim() || !input.message.trim()) throw new Error("请先填写场景和来话。");
      const connecting = provider();
      status(`${actor.name} 正在接话…`);
      const result = await request("generate", { ...pick(actor), ...input, ...connecting });
      state.turns.push({ input, active: 0, variants: [{ ...result, by: "api", createdAt: new Date().toISOString() }] });
      if (field("message").value === input.message) {
        field("message").value = "";
        window.StudioSync?.clearInput(field("message"));
      }
      if (field("scene").value === input.scene) window.StudioSync?.clearInput(field("scene"));
      field("scene").readOnly = true;
      renderChat();
      saveSessionSilent("");
      status("");
      field("message").focus();
    }

    async function repeatTurn(turn, actor) {
      const connecting = provider();
      status(`${actor.name} 正在重演这句…`);
      const result = await request("generate", { ...pick(actor), ...turn.input, ...connecting });
      turn.variants.push({ ...result, by: "api", createdAt: new Date().toISOString() });
      const live = turn === state.turns.at(-1);
      if (live) turn.active = turn.variants.length - 1;
      renderChat();
      saveSessionSilent("");
      status(live ? "已保留旧回复供对照，下一句接在最后一次回复后。" : "已并排保留这句的试演版本，后续已有回合按原先来去保留。");
    }

    function openAdoptionDialog() {
      const dialog = field("adoption");
      dialog.hidden = false;
      if (typeof dialog.showModal === "function" && !dialog.open) {
        window.StudioControls?.enhanceSelects(dialog);
        dialog.showModal();
      }
    }

    function closeAdoption() {
      state.pending = null;
      state.choice = null;
      const dialog = field("adoption");
      if (dialog.open && typeof dialog.close === "function") dialog.close();
      dialog.hidden = true;
    }

    async function selectExcerpt(result, turn, area, { fullReply = false } = {}) {
      let start;
      let end;
      if (fullReply) {
        start = 0;
        end = Array.from(result.reply).length;
      } else {
        start = Array.from(area.value.slice(0, area.selectionStart)).length;
        end = Array.from(area.value.slice(0, area.selectionEnd)).length;
      }
      if (start === end) throw new Error("请先在角色回复中拖选要采用的台词或动作，或点击「整段预演回收」。");
      let { actor } = await request("context", route);
      const controls = field("adoption").querySelector(".rehearsal-adoption-controls");
      controls.hidden = false;
      if (!actor.dossierId && actor.sourceRef) {
        const source = actor;
        controls.hidden = true;
        field("adoptionNewNotice").hidden = true;
        field("adoptionTarget").textContent = `为「${source.name}」开启本地修订稿后，即可预览选段的写入位置。`;
        field("adoptionDiff").textContent = Array.from(result.reply).slice(start, end).join("");
        field("adoptionActions").replaceChildren(button("以此开修订稿并预览", () => run(async () => {
          const draft = await StudioExtensions.getContext().request("dossier-manage", {body: {action:"open_from_source", sourceRef:source.sourceRef}});
          const {actor:target} = await request("context", {dossierId:draft.dossierId, branchId:draft.branchId || "main"});
          if (!field("adoption").open) return;
          controls.hidden = false;
          await prepare(target);
        }), true), button("取消", closeAdoption));
        openAdoptionDialog();
        return;
      }
      await prepare(actor);
      async function prepare(actor) {
        if (!actor.voiceTargets.length) {
          throw new Error(actor.readOnlyReason || "当前角色稿暂不支持直接写回语料。");
        }
        state.choice = {
          dossierId: actor.dossierId,
          branchId: actor.branchId,
          baseVersionId: actor.headVersionId,
          expectedRevision: actor.expectedRevision,
          selection: { ...pick(result.actor), reply: result.reply, start, end, scene: turn.input.scene },
        };
        const select = field("targets");
        select.replaceChildren(...actor.voiceTargets.map(target => new Option(target.label, target.id)));
        const noExisting = !actor.hasExistingVoiceSections;
        select.value = noExisting ? CREATE_NEW_VOICE_ID : actor.voiceTargets[0].id;

        const labelInput = field("newVoiceLabel");
        labelInput.value = actor.defaultNewVoiceLabel || "角色语料一 · 试戏台词";
        const notice = field("adoptionNewNotice");
        if (noExisting) {
          notice.textContent = "当前初稿尚无角色语料：已自动为你选定「新建角色语料」，可微调标题，核对预览后保存。";
          notice.hidden = false;
        } else {
          notice.hidden = true;
        }
        await previewAdoption();
        openAdoptionDialog();
      }
    }

    function syncNewVoiceControl() {
      const isCreate = field("targets").value === CREATE_NEW_VOICE_ID;
      field("newVoiceWrap").hidden = !isCreate;
    }

    function renderDiffPreview(preview) {
      const box = element("div", "rehearsal-diff");
      if (preview.before) {
        const beforePre = element("pre", "rehearsal-diff-context", preview.before.replace(/(?:\r?\n)+$/, ""));
        box.append(beforePre);
      }
      const addedBlock = element("div", "rehearsal-diff-added");
      const lines = preview.insertion.split(/\r?\n/);
      while (lines.length && !lines[0].trim()) lines.shift();
      while (lines.length && !lines.at(-1).trim()) lines.pop();
      for (const line of lines) {
        const row = element("div", "rehearsal-diff-line");
        row.append(
          element("span", "rehearsal-diff-gutter", "+"),
          element("span", /^【(?:(?:角色)?语料|声部)/u.test(line) ? "rehearsal-diff-heading" : "rehearsal-diff-text", line || " "),
        );
        addedBlock.append(row);
      }
      box.append(addedBlock);
      if (preview.after) {
        const afterPre = element("pre", "rehearsal-diff-context", preview.after.replace(/^(?:\r?\n)+/, ""));
        box.append(afterPre);
      }
      return box;
    }

    async function previewAdoption() {
      state.pending = null;
      field("adoptionActions").replaceChildren();
      syncNewVoiceControl();
      const voiceId = field("targets").value;
      const input = {
        ...state.choice,
        voiceId,
        ...(voiceId === CREATE_NEW_VOICE_ID ? { newVoiceLabel: field("newVoiceLabel").value.trim() } : {}),
      };
      const preview = await request("preview_adoption", input);
      const operationId = `rehearsal:${crypto.randomUUID()}`;
      state.pending = { ...input, previewSHA256: preview.previewSHA256, operationId, confirmed: true };
      const isNew = Boolean(preview.target?.isNewSection);
      field("adoptionTarget").textContent = [
        preview.target.name,
        preview.target.direction,
        preview.target.version,
        isNew ? `新建【${preview.target.label}】` : preview.target.label,
      ].filter(Boolean).join(" ／ ");
      field("adoptionDiff").replaceChildren(renderDiffPreview(preview));
      field("adoptionActions").append(
        button(isNew ? "确认新建并写入语料" : "采用这段", () => run(adopt), true),
        button("放弃", closeAdoption),
      );
      status("");
    }

    async function adopt() {
      const isNew = state.pending?.voiceId === CREATE_NEW_VOICE_ID;
      const targetId = state.pending.dossierId;
      const receipt = await request("adopt", state.pending);
      closeAdoption();
      await loadActor(route);
      status(isNew
        ? `已新建角色语料并写入 ${receipt.version}（原稿已完整留档）。`
        : `已将该选段写入 ${receipt.version} 的语料草稿。`);
      if (route.sourceRef) {
        const link = element("a", "studio-action", "");
        link.href = "/?" + new URLSearchParams({dossier:targetId});
        link.innerHTML = StudioIcons.icon("book", 15) + "打开修订稿";
        field("status").append(link);
      }
    }

    function renderPresetDigest(preset, selection) {
      const digest = field("presetDigest");
      if (!preset || !selection) {
        digest.innerHTML = `<div class="rehearsal-digest-chips"><span class="rehearsal-digest-chip" data-tone="muted">当前未使用文风预设</span></div>`;
        return;
      }
      const s = preset.summary || {
        totalCount: preset.includedCount + preset.removedCount,
        includedCount: preset.includedCount,
        removedCount: preset.removedCount,
        retainedStyleCount: preset.includedCount,
        strippedMvuCount: 0,
        strippedCombatCount: 0,
        strippedCotCount: 0,
        strippedProtocolCount: preset.removedCount,
        strippedCoreCount: preset.removedCount,
        reviewPendingCount: 0,
        originalDisabledCount: 0,
      };
      const chips = [
        { label: `保留奇幻文风 ${s.retainedStyleCount} 段`, tone: "green" },
      ];
      if (s.strippedMvuCount > 0) chips.push({ label: `洗去 MVU ${s.strippedMvuCount}`, tone: "red" });
      if (s.strippedCombatCount > 0) chips.push({ label: `洗去战斗 ${s.strippedCombatCount}`, tone: "red" });
      if (s.strippedCotCount > 0) chips.push({ label: `洗去 CoT ${s.strippedCotCount}`, tone: "red" });
      if (s.strippedProtocolCount > 0) chips.push({ label: `洗去协议/宏 ${s.strippedProtocolCount}`, tone: "red" });
      if (s.reviewPendingCount > 0) chips.push({ label: `待核对 ${s.reviewPendingCount}`, tone: "amber" });

      const total = Math.max(1, s.totalCount || (s.includedCount + s.removedCount));
      const pGreen = Math.max(s.includedCount ? 4 : 0, Math.round((s.includedCount / total) * 100));
      const pAmber = Math.round(((s.reviewPendingCount || 0) / total) * 100);
      const pRed = Math.max(0, 100 - pGreen - pAmber);

      digest.innerHTML = `
        <div class="rehearsal-digest-name">${selection.name.replace(/[<>&]/g, c => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;" }[c]))}</div>
        <div class="rehearsal-digest-chips">
          ${chips.map(c => `<span class="rehearsal-digest-chip" data-tone="${c.tone}">${c.label}</span>`).join("")}
        </div>
        <div class="rehearsal-digest-bar" aria-hidden="true">
          <span class="rehearsal-bar-green" style="width:${pGreen}%"></span>
          <span class="rehearsal-bar-amber" style="width:${pAmber}%"></span>
          <span class="rehearsal-bar-red" style="width:${pRed}%"></span>
        </div>
      `;
    }

    function matchesPresetFilter(part) {
      if (state.presetFilter === "all") return true;
      if (state.presetFilter === "style") return Boolean(part.enabled);
      if (state.presetFilter === "review") return part.category === "review";
      if (state.presetFilter === "stripped") {
        return !part.enabled && ["mvu", "combat", "cot", "protocol"].includes(part.category);
      }
      return true;
    }

    function renderPresetPrompts(preset) {
      const host = field("presets");
      const opened = new Set(Array.from(host.querySelectorAll("details[open][data-prompt]")).map(node => node.dataset.prompt));
      const nodes = [];
      for (const prompt of preset.prompts) {
        const visibleParts = prompt.parts.filter(matchesPresetFilter);
        if (state.presetFilter !== "all" && !visibleParts.length) continue;
        const pane = element("details", "rehearsal-prompt");
        pane.dataset.prompt = prompt.id;
        pane.open = opened.has(prompt.id) || (state.presetFilter === "style" && visibleParts.some(p => p.enabled));
        const original = prompt.unscheduled ? "未排入原顺序" : prompt.originalEnabled ? "原启用" : "原关闭";
        const keptInPrompt = prompt.parts.filter(p => p.enabled).length;
        const summaryEl = element("summary");
        summaryEl.append(
          element("span", "rehearsal-prompt-title", prompt.title),
          element("span", "rehearsal-prompt-meta", `${original} · 保留 ${keptInPrompt}/${prompt.parts.length}`),
        );
        pane.append(summaryEl);
        if (!prompt.parts.length) {
          pane.append(element("p", "rehearsal-muted", "空条目，无可发送正文。"));
        }
        for (const segment of visibleParts) {
          const row = element("div", "rehearsal-prompt-part");
          row.dataset.category = segment.category || "review";
          const topLine = element("div", "rehearsal-part-head");
          const label = element("label", "rehearsal-toggle");
          const toggle = element("input");
          toggle.type = "checkbox";
          toggle.checked = segment.enabled;
          toggle.disabled = segment.locked;
          label.append(toggle, document.createTextNode(segment.reason));
          const catMeta = CATEGORY_META[segment.category] || { label: segment.enabled ? "保留" : "已关闭", tone: "muted" };
          const catChip = element("span", "rehearsal-part-chip", segment.locked ? `${catMeta.label} · 锁定` : catMeta.label);
          catChip.dataset.tone = catMeta.tone;
          topLine.append(label, catChip);

          const text = element("textarea", "rehearsal-response");
          text.rows = Math.min(7, Math.max(2, Math.ceil(segment.text.length / 42)));
          text.value = segment.text;
          text.readOnly = segment.locked;
          text.setAttribute("aria-label", `${prompt.title} · ${segment.reason}`);
          const update = () => run(async () => {
            const old = state.edits[segment.id];
            const modified = text.value !== segment.original.replace(/\r\n?/g, "\n");
            state.edits[segment.id] = { id: segment.id, enabled: toggle.checked, ...(modified && { text: text.value }) };
            try {
              await savePresetAdjustment();
              status("");
            } catch (error) {
              if (old) state.edits[segment.id] = old;
              else delete state.edits[segment.id];
              toggle.checked = segment.enabled;
              throw error;
            }
          });
          toggle.addEventListener("change", update);
          text.addEventListener("change", update);
          row.append(topLine, text);
          if (segment.text !== segment.original) {
            const originalText = element("details");
            originalText.append(element("summary", "", "查看原文"), element("pre", "", segment.original));
            row.append(originalText);
          }
          pane.append(row);
        }
        nodes.push(pane);
      }
      if (!nodes.length) {
        host.replaceChildren(element("p", "rehearsal-muted rehearsal-preset-empty", "当前筛选条件下暂无预设段落。"));
      } else {
        host.replaceChildren(...nodes);
      }
    }

    function showPreset(result) {
      const { selection, preset } = result;
      state.presetSelection = selection;
      state.presetData = preset || null;
      state.edits = Object.fromEntries((selection?.presetEdits || []).map(edit => [edit.id, edit]));
      state.orderId = preset?.orderId ?? null;
      field("presetChoices").replaceChildren(
        new Option("不使用文风预设", "none"),
        ...result.choices.map(item => new Option(item.name, item.id)),
      );
      field("presetChoices").value = result.selectedId;
      field("currentPreset").textContent = selection ? " · " + selection.name : "";
      renderPresetDigest(preset, selection);
      updateHeaderPills();

      if (!preset) {
        field("presetStatus").textContent = result.notice || "当前未使用文风预设";
        field("presets").replaceChildren();
        field("stylePreview").hidden = true;
        field("orderLabel").hidden = true;
        return;
      }
      field("orders").replaceChildren(...preset.orders.map(order => new Option(String(order), String(order))));
      field("orders").value = String(preset.orderId);
      field("orderLabel").hidden = preset.orders.length < 2;
      field("presetStatus").textContent = `${selection.name} · ${selection.source} · 保留 ${preset.includedCount} 段，洗去/关闭 ${preset.removedCount} 段${result.notice ? " · " + result.notice : ""}`;
      field("stylePreview").hidden = false;
      field("styleText").textContent = preset.finalText || "本次没有发送预设段落。";
      field("styleMeta").textContent = preset.finalText ? `约 ${Array.from(preset.finalText).length} 字` : "空";
      renderPresetPrompts(preset);
    }

    async function savePresetAdjustment() {
      const pin = presetInput().presetSelection;
      if (!pin) return;
      const result = await request("preset_adjust", { ...pin, presetId: pin.id });
      showPreset(result);
    }

    // 底部输入操作按钮与模式联动
    const send = button("发送", () => run(nextTurn), true);
    const agentDelegateBtn = button("暂存并复制助手代演委托", () => run(delegateToAgent), false);
    agentDelegateBtn.dataset.rehearsalAgentDelegate = "";
    agentDelegateBtn.hidden = true;
    const preview = button("查看模型请求", () => run(async () => {
      const input = turnInput();
      if (!input.scene.trim()) throw new Error("请先选一枚常用情境或填写场景，再预览组装后的模型请求。");
      if (!input.message.trim()) {
        input.message = "（来人推门而入，试探地打量四周。）";
      }
      const { messages, request: payload, presetCount } = await request("preview", {
        ...pick(state.actor),
        ...input,
        ...provider(false),
      });
      const information = payload && Object.fromEntries(Object.entries(payload).filter(([key]) => key !== "messages"));
      field("requestSummary").textContent = `已组装 ${messages.length} 条消息 · 注入奇幻文风 ${presetCount || 0} 段${payload ? ` · 目标模型 ${payload.model}` : " · 未接外部模型（仅查看组装内容）"}`;
      const content = messages.map((message, index) => {
        const item = element("details", "rehearsal-request-msg");
        const label = { system: "场景、角色资料与清洗后文风", user: "来人", assistant: "角色" }[message.role] || message.role;
        item.append(
          element("summary", "", `${index + 1}. ${message.role} · ${label}`),
          element("pre", "", message.content),
        );
        item.open = message.role === "system";
        return item;
      });
      field("requestMessages").replaceChildren(
        ...(information ? [element("pre", "rehearsal-request-meta", JSON.stringify(information, null, 2))] : []),
        ...content,
      );
      field("requestPreview").hidden = false;
      field("requestPreview").scrollIntoView({ block: "nearest", behavior: "smooth" });
      status("");
    }));
    const resetStage = button("清空本场", () => {
      state.turns = [];
      state.lastDelegatedMessage = "";
      field("scene").readOnly = false;
      field("requestPreview").hidden = true;
      field("delegatePreview").hidden = true;
      renderChat();
      syncSceneUI();
      if (state.actor) {
        request("session_clear", pick(state.actor)).catch(() => { /* 清空暂存失败不阻塞界面 */ });
      }
      status("已清空本场对戏，可重新挑选或修改场景。");
    }, false, "rehearsal-ghost-btn");
    send.dataset.requiresActor = agentDelegateBtn.dataset.requiresActor = preview.dataset.requiresActor = "";
    field("composer").append(send, agentDelegateBtn, preview, resetStage);

    function setMode(nextMode) {
      state.mode = nextMode === "agent" ? "agent" : "api";
      const isApi = state.mode === "api";
      for (const tab of root.querySelectorAll("[data-rehearsal-mode]")) {
        tab.setAttribute("aria-selected", String(tab.dataset.rehearsalMode === state.mode));
      }
      send.hidden = !isApi;
      send.classList.toggle("primary", isApi);
      agentDelegateBtn.hidden = isApi;
      agentDelegateBtn.classList.toggle("primary", !isApi);
      field("kbdHint").textContent = isApi ? "Ctrl + Enter 发送" : "Ctrl + Enter 暂存并复制委托";
      updateHeaderPills();
      updateNoApiGuide();
      renderChat();
    }

    for (const tab of root.querySelectorAll("[data-rehearsal-mode]")) {
      tab.addEventListener("click", () => {
        setMode(tab.dataset.rehearsalMode);
        status(state.mode === "agent"
          ? "已切到「聊天助手代演」模式：写好情境与来话后可一键复制委托，助手回填台词自动入场。"
          : "已切到「外部模型直连」模式。");
      });
    }
    field("switchAgentFromGuide").addEventListener("click", () => {
      setMode("agent");
      status("已切到「聊天助手代演」模式：写好情境与来话后点击「暂存并复制助手代演委托」即可。");
    });
    field("syncSessionBtn").addEventListener("click", () => run(() => syncSession({ silent: false })));
    field("copyDelegateAgain").addEventListener("click", () => {
      const text = field("delegateText").textContent || "";
      if (text) copyPlainText(text, field("copyDelegateAgain").querySelector("span"));
    });

    const watcher = window.StudioSync?.watch({
      scopes: ["rehearsal"],
      isDirty: () => state.busy || !field("saveSceneBar").hidden,
      onRefresh: ({canCommit}) => syncSession({silent: true, canCommit}),
    });

    field("closeRequestPreview").addEventListener("click", () => {
      field("requestPreview").hidden = true;
    });

    field("message").addEventListener("keydown", event => {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
        if (state.mode === "api" && !send.disabled) {
          event.preventDefault();
          run(nextTurn);
        } else if (state.mode === "agent" && !agentDelegateBtn.disabled) {
          event.preventDefault();
          run(delegateToAgent);
        }
      }
    });

    field("versions").addEventListener("change", () => run(async () => {
      try {
        await loadActor({ ...route, versionId: field("versions").value });
        status("");
      } catch (error) {
        field("versions").value = state.actor.versionId;
        throw error;
      }
    }));
    field("versionsActions").append(button("刷新至当前稿", () => run(async () => {
      await loadActor(route);
      status("已读取当前档案版本。旧回复仍可对照。");
    }), false, "rehearsal-btn-compact"));

    // 模型连接动作条：保存 / 另存为新连接 / 删除连接 / 获取可用模型 / 测试连接
    const saveConnBtn = button("保存连接", () => run(async () => {
      const result = await request("connection_save", {
        name: field("connectionName").value,
        provider: connectionValues(),
        ...(state.connection && { connectionId: state.connection.id }),
      });
      showConnections(result);
      field("connectionStatus").classList.remove("rehearsal-error");
      field("connectionStatus").textContent = "连接已保存。";
    }), true);
    const saveAsConnBtn = button("另存为新连接", () => run(async () => {
      const rawName = field("connectionName").value.trim();
      const nextName = rawName && state.connection && rawName === state.connection.name
        ? `${rawName}（副本）`
        : rawName;
      const result = await request("connection_save", {
        name: nextName,
        provider: connectionValues(),
      });
      showConnections(result);
      field("connectionStatus").classList.remove("rehearsal-error");
      field("connectionStatus").textContent = "已另存为新的连接配置。";
    }));
    saveAsConnBtn.dataset.rehearsalSaveAsConn = "";
    const deleteConnBtn = button("删除连接", () => run(async () => {
      if (!state.connection) return;
      const removedName = state.connection.name;
      const result = await request("connection_delete", { connectionId: state.connection.id });
      showConnections(result);
      field("connectionStatus").classList.remove("rehearsal-error");
      field("connectionStatus").textContent = `已删除连接「${removedName}」。`;
    }), false, "rehearsal-btn-danger");
    deleteConnBtn.dataset.rehearsalDeleteConn = "";
    field("connectionActions").append(
      saveConnBtn,
      saveAsConnBtn,
      deleteConnBtn,
      button("获取可用模型", () => run(() => checkConnection("connection_models"))),
      button("测试连接", () => run(() => checkConnection("connection_test"))),
    );

    field("geminiPresetBtn").addEventListener("click", applyGeminiPreset);
    field("extraParams").addEventListener("input", updateExtraParamsHint);

    field("toggleKeyBtn").addEventListener("click", () => run(async () => {
      const input = field("apiKey");
      if (input.type === "text") {
        setKeyVisibility(false);
        return;
      }
      if (input.value) {
        setKeyVisibility(true);
        return;
      }
      if (state.connection?.keySaved) {
        const res = await request("connection_reveal", { connectionId: state.connection.id });
        if (res.apiKey) {
          input.value = res.apiKey;
          setKeyVisibility(true);
          field("keyStatus").textContent = "已显示本机保存的密钥，再次点击「隐藏」可重新遮盖。";
          return;
        }
        field("keyStatus").textContent = "未读取到已保存密钥，可直接输入新密钥。";
      }
      setKeyVisibility(true);
    }));

    field("connections").addEventListener("change", () => run(async () => {
      const connectionId = field("connections").value;
      const result = connectionId
        ? await request("connection_select", { connectionId })
        : await request("connections", {});
      showConnections(result, connectionId);
      field("connectionStatus").textContent = "";
    }));

    field("baseURL").addEventListener("input", () => {
      updateNoApiGuide();
      clearTimeout(state.endpointTimer);
      if (!field("baseURL").value.trim()) {
        field("endpoint").textContent = "";
        return;
      }
      state.endpointTimer = setTimeout(refreshEndpointPreview, 220);
    });
    field("baseURL").addEventListener("change", () => {
      clearTimeout(state.endpointTimer);
      refreshEndpointPreview();
    });

    // 内嵌「查看设定 / 原文」悬浮阅览小窗
    function setRefTab(tabName) {
      state.refTab = tabName === "raw" ? "raw" : "reading";
      const isRaw = state.refTab === "raw";
      for (const tab of root.querySelectorAll("[data-ref-tab]")) {
        tab.setAttribute("aria-selected", String(tab.dataset.refTab === state.refTab));
      }
      field("refReadingPane").hidden = isRaw;
      field("refRawPane").hidden = !isRaw;
      field("refCopyRaw").hidden = !isRaw || !(field("refRawText").textContent || "").trim();
    }

    function isVoiceHeading(heading, voiceLabelSet) {
      if (typeof heading !== "string") return false;
      const clean = heading.trim().replace(/^[【《「『](.+)[】》」』]$/u, "$1").trim();
      if (voiceLabelSet.has(heading.trim()) || voiceLabelSet.has(clean)) return true;
      return /^(?:(?:角色)?语料|声部)(?:[一二三四五六七八九十0-9·・：:\s]|$)/u.test(clean);
    }

    function renderRefContent(data) {
      const readingPane = field("refReadingPane");
      const rawTextEl = field("refRawText");
      const rawContent = typeof data?.rawContent === "string" ? data.rawContent : "";
      rawTextEl.textContent = rawContent || "（暂无原文内容）";

      const voiceLabels = Array.isArray(data?.voiceLabels) ? data.voiceLabels : [];
      const voiceSet = new Set(voiceLabels.flatMap(label => {
        const trimmed = String(label || "").trim();
        const stripped = trimmed.replace(/^[【《「『](.+)[】》」』]$/u, "$1").trim();
        return [trimmed, stripped].filter(Boolean);
      }));

      const rawSections = Array.isArray(data?.readingView?.sections) ? data.readingView.sections : [];
      const sections = rawSections.filter(sec =>
        (typeof sec?.heading === "string" && sec.heading.trim()) || (typeof sec?.text === "string" && sec.text.trim()),
      );
      const charCount = Array.from(rawContent).length;
      field("refStats").textContent = `${sections.length ? `${sections.length} 章` : "纯原文"} · 约 ${charCount} 字`;

      readingPane.replaceChildren();
      if (!sections.length) {
        const emptyBox = element("div", "rehearsal-ref-empty");
        emptyBox.append(
          element("p", "rehearsal-muted", "该角色当前没有可拆分的阅读版章节，可直接切换「原文」查看完整设定。"),
          button("切换到原文视图", () => setRefTab("raw"), false, "rehearsal-btn-compact"),
        );
        readingPane.append(emptyBox);
        return;
      }

      const chapterNodes = [];
      const bodyWrap = element("div", "rehearsal-ref-sections");
      sections.forEach((sec, idx) => {
        const headingText = typeof sec.heading === "string" ? sec.heading.trim() : "";
        const bodyText = typeof sec.text === "string" ? sec.text : "";
        const depth = Number.isInteger(sec.depth) ? Math.min(3, Math.max(0, sec.depth)) : 0;
        const voiceHit = isVoiceHeading(headingText, voiceSet);

        const secEl = element("section", `rehearsal-ref-section${voiceHit ? " is-voice" : ""}`);
        if (depth) secEl.dataset.depth = String(depth);

        let headingEl = null;
        if (headingText) {
          const headRow = element("div", "rehearsal-ref-sec-head");
          headingEl = element(depth === 0 ? "h3" : depth === 1 ? "h4" : "h5", "rehearsal-ref-sec-title", headingText);
          headingEl.tabIndex = -1;
          headRow.append(headingEl);
          if (voiceHit) headRow.append(element("span", "rehearsal-ref-badge rehearsal-ref-badge--voice", "角色语料"));
          if (sec.conditional === true) headRow.append(element("span", "rehearsal-ref-badge rehearsal-ref-badge--cond", "依条件显示"));
          secEl.append(headRow);
          chapterNodes.push({ label: headingText, target: secEl, isVoice: voiceHit, idx });
        } else if (sec.conditional === true) {
          secEl.append(element("span", "rehearsal-ref-badge rehearsal-ref-badge--cond", "依条件显示"));
        }

        if (sec.parts && window.MingdingReadingArrangement) {
          window.MingdingReadingArrangement.renderParts(secEl, sec.parts, headingEl);
        } else if (bodyText.trim()) {
          secEl.append(element("div", "rehearsal-ref-copy", bodyText));
        }
        bodyWrap.append(secEl);
      });

      if (chapterNodes.length > 2) {
        const toc = element("nav", "rehearsal-ref-toc");
        toc.setAttribute("aria-label", "设定章节快捷定位");
        for (const item of chapterNodes) {
          const pill = element("button", `rehearsal-ref-toc-btn${item.isVoice ? " is-voice" : ""}`, item.label);
          pill.type = "button";
          pill.addEventListener("click", () => {
            item.target.scrollIntoView({ block: "start", behavior: "smooth" });
          });
          toc.append(pill);
        }
        readingPane.append(toc);
      }
      readingPane.append(bodyWrap);
    }

    function closeRefDialog() {
      const dialog = field("refDialog");
      if (dialog.open && typeof dialog.close === "function") dialog.close();
      dialog.hidden = true;
      state.refTrigger?.focus?.({ preventScroll: true });
    }

    async function openRefDialog(trigger) {
      if (!state.actor) return;
      state.refTrigger = trigger || null;
      const actor = state.actor;
      field("refTitle").textContent = `${actor.name} · 角色设定与原文`;
      field("refMeta").textContent = [actor.direction, actor.version].filter(Boolean).join(" ／ ");
      const dialog = field("refDialog");
      dialog.hidden = false;
      if (typeof dialog.showModal === "function" && !dialog.open) dialog.showModal();

      const cacheKey = `${actor.dossierId || actor.sourceRef || ""}:${actor.versionId || actor.contentSHA256 || ""}`;
      let data = state.actorRefCache.get(cacheKey);
      if (!data) {
        field("refStats").textContent = "读取中…";
        field("refReadingPane").replaceChildren(element("p", "rehearsal-muted rehearsal-ref-loading", "正在载入角色设定与原文…"));
        field("refRawText").textContent = "";
        setRefTab(state.refTab);
        try {
          data = await request("actor_reference", pick(actor));
          state.actorRefCache.set(cacheKey, data);
        } catch (error) {
          field("refStats").textContent = "读取失败";
          field("refReadingPane").replaceChildren(element("p", "rehearsal-error", error.message || "暂时无法读取角色设定。"));
          return;
        }
      }
      renderRefContent(data);
      setRefTab(state.refTab);
    }

    field("openRefBtn").addEventListener("click", () => {
      openRefDialog(field("openRefBtn"));
    });
    for (const tab of root.querySelectorAll("[data-ref-tab]")) {
      tab.addEventListener("click", () => setRefTab(tab.dataset.refTab));
    }
    field("refCopyRaw").addEventListener("click", () => {
      const raw = field("refRawText").textContent || "";
      if (raw) copyPlainText(raw, field("refCopyRaw").querySelector("span"));
    });
    field("refClose").addEventListener("click", closeRefDialog);
    field("refDialog").addEventListener("cancel", event => {
      event.preventDefault();
      closeRefDialog();
    });
    field("refDialog").addEventListener("click", event => {
      if (event.target === field("refDialog")) closeRefDialog();
    });

    field("presetChoices").addEventListener("change", () => run(async () => {
      const current = state.presetSelection?.id || "none";
      try {
        showPreset(await request("preset_select", { presetId: field("presetChoices").value }));
      } catch (error) {
        field("presetChoices").value = current;
        throw error;
      }
    }));

    field("file").addEventListener("change", () => run(async () => {
      const file = field("file").files[0];
      if (!file) return;
      try {
        if (file.size > 9_000_000) throw new Error("预设文件过大。");
        showPreset(await request("preset_import", { name: file.name, presetText: await file.text() }));
      } finally {
        field("file").value = "";
      }
    }));

    field("orders").addEventListener("change", () => run(async () => {
      const oldEdits = state.edits;
      const oldOrder = state.orderId;
      state.edits = {};
      state.orderId = Number(field("orders").value);
      try {
        await savePresetAdjustment();
      } catch (error) {
        state.edits = oldEdits;
        state.orderId = oldOrder;
        field("orders").value = String(oldOrder);
        throw error;
      }
    }));

    field("presetCard").addEventListener("toggle", () => {
      const open = field("presetCard").open;
      field("presetToggleHint").textContent = open ? "收起" : "展开";
      if (open) field("stylePreview").open = true;
    });

    field("targets").addEventListener("change", () => run(previewAdoption));
    field("refreshNewVoice").addEventListener("click", () => run(previewAdoption));
    field("newVoiceLabel").addEventListener("change", () => {
      if (state.choice && field("targets").value === CREATE_NEW_VOICE_ID) run(previewAdoption);
    });
    field("newVoiceLabel").addEventListener("keydown", event => {
      if (event.key === "Enter" && state.choice && field("targets").value === CREATE_NEW_VOICE_ID) {
        event.preventDefault();
        run(previewAdoption);
      }
    });
    field("adoptionClose").addEventListener("click", closeAdoption);
    field("adoption").addEventListener("cancel", event => {
      event.preventDefault();
      closeAdoption();
    });
    field("adoption").addEventListener("click", event => {
      if (event.target === field("adoption")) closeAdoption();
    });

    renderSceneChips();
    updateExtraParamsHint();
    setMode("api");

    return run(async () => {
      await watcher?.ready;
      const actor = await loadActor(initialPin);
      const [connections, presets, scenesRes, sessionRes] = await Promise.allSettled([
        request("connections", {}),
        request("preset_selection", {}),
        request("scenes_list", {}),
        request("session_get", pick(actor)),
      ]);
      if (connections.status === "fulfilled") showConnections(connections.value);
      else updateNoApiGuide();
      if (presets.status === "fulfilled") showPreset(presets.value);
      else field("presetStatus").textContent = presets.reason.message || "无法读取默认文风预设。";
      if (scenesRes.status === "fulfilled") applyScenesResponse(scenesRes.value);
      restoreStage(actor, sessionRes.status === "fulfilled" ? sessionRes.value?.session : null);
      status(connections.status === "rejected" ? connections.reason.message : "", connections.status === "rejected");
    });
  }

  window.MingdingRehearsal = { render, returnHref };
})();
