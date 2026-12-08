(function () {
  "use strict";
  const {
    proIcon, renderPageBanner, cleanText, asList, searchable, tierNumber, tierLabel,
    astrolabeSvg, bindLazyImages, resolveListPortrait, resolveSaveGallery, openLightbox, openModal, showToast,
  } = window.MingdingProtagonistParts.core;

  window.MingdingProtagonistParts.hub = function ({ container, state, request, signal, esc, query, views }) {
    /* =====================================================================
     * 视图一：主控档案柜首页（互斥三签：我的主控档案 / 开局模组档案馆 / 后世编年）
     * ===================================================================== */
    function resolveHubSection(routeParams) {
      const raw = cleanText(routeParams?.get?.("section")).toLowerCase();
      if (raw === "archive") return "archive";
      if (raw === "era-legacy" || raw === "era_legacy" || raw === "chronicle") return "era-legacy";
      return "mine";
    }

    function abortHubSection() {
      if (state.hubSectionController && !state.hubSectionController.signal.aborted) {
        state.hubSectionController.abort();
      }
      state.hubSectionController = null;
    }

    async function renderHubPage(sync) {
      StudioPage.title("主控档案");
      const activeSection = resolveHubSection(state.route);
      if (!sync) container.innerHTML = `<div class="pro-root"><p class="quiet" role="status">正在读取主控档案…</p></div>`;
      let hubData;
      try {
        hubData = await request("protagonists", { signal });
      } catch (err) {
        if (activeSection !== "era-legacy") throw err;
        hubData = state.hubData || { protagonists: [], tavernSaves: [], stats: {}, tavernPersona: null };
      }
      if (activeSection === "archive") {
        await views.ensureArchiveData();
      }
      if (sync && !sync.canCommit()) return false;
      state.hubData = hubData;
      paintHub(activeSection);
    }

    function newProtagonist(trigger) {
      const operationId = crypto.randomUUID?.() || String(Date.now()) + Math.random();
      openModal({title: "新建主控", trigger,
        commission: {title: "一起构思新主控", prompt: "我想新建一位主控。请和我聊聊身份、性格、开局与想体验的故事，定下后为我建立本地主控档案。"},
        bodyHtml: `<form data-create-protagonist class="pro-modal-form"><label class="pro-deep-field"><span>主控名字</span><input name="name" required maxlength="80"></label>
          <button type="submit" class="studio-action studio-action--primary">建立主控档案</button></form>`,
        onMount(dialog) {
          const form = dialog.querySelector("form");
          form.onsubmit = async event => {
            event.preventDefault();
            const name = form.elements.name.value.trim();
            if (!name) return form.elements.name.focus();
            const submit = form.querySelector("button");
            if (submit.disabled) return;
            submit.disabled = true;
            try {
              const result = await request("protagonist/action", {signal, body: {action: "create", data: {name}, operationId}});
              dialog.close();
              state.hubData = null;
              if (window.CodexSheet && typeof views.openProtagonistSheet === "function") {
                await renderHubPage();
                views.openProtagonistSheet({ protagonistId: result.protagonistId, tab: "persona" }, { baseUrl: location.href });
              } else {
                views.updateUrl({protagonist: result.protagonistId});
                await views.renderDetailPage(result.protagonistId);
              }
            } catch (error) { showToast(error.message, "error"); submit.disabled = false; }
          };
        },
      });
    }

    function mountEraLegacySection(panel, sectionSignal) {
      panel.innerHTML = `<div class="pro-era-embedded-host" data-pro-era-embedded><p class="quiet" role="status">正在载入后世编年工作区…</p></div>`;
      const host = panel.querySelector("[data-pro-era-embedded]");
      const mountNow = () => {
        if (sectionSignal.aborted || !host.isConnected) return;
        const api = window.MingdingEraLegacy;
        if (api && typeof api.mountEmbedded === "function") {
          Promise.resolve(api.mountEmbedded(host, {
            signal: sectionSignal,
            request,
            esc,
            route: state.route,
            embedded: true,
          })).catch(err => {
            if (sectionSignal.aborted || !host.isConnected) return;
            host.innerHTML = `<div class="pro-card pro-era-fallback">
              <p class="error" role="alert">${esc(err?.message || "载入后世编年工作区时发生异常。")}</p>
              <div><button type="button" class="studio-action" data-era-retry>${proIcon("history", 15)}<span>重新载入后世编年</span></button></div>
            </div>`;
            host.querySelector("[data-era-retry]")?.addEventListener("click", mountNow, { signal: sectionSignal });
          });
          return;
        }
        host.innerHTML = `<div class="pro-card pro-era-fallback">
          <div class="pro-era-fallback-copy">
            <h3>后世编年模块正在准备</h3>
            <p class="quiet">后世编年脚本尚未就绪，可稍候片刻点击重试，或检查本地脚本是否完整加载。</p>
          </div>
          <div><button type="button" class="studio-action" data-era-retry>${proIcon("history", 15)}<span>重新检测并载入</span></button></div>
        </div>`;
        host.querySelector("[data-era-retry]")?.addEventListener("click", mountNow, { signal: sectionSignal });
      };
      mountNow();
    }

    function paintHub(activeSection) {
      abortHubSection();
      state.hubSectionController = new AbortController();
      const sectionSignal = state.hubSectionController.signal;
      if (signal) {
        signal.addEventListener("abort", abortHubSection, { once: true });
      }

      const data = state.hubData || { protagonists: [], tavernSaves: [], stats: {}, tavernPersona: null };
      const list = asList(data.protagonists);
      const tavernSaves = asList(data.tavernSaves);
      const stats = data.stats || {};
      const localCount = Number.isFinite(stats.total) ? stats.total : list.length;
      const tavernSaveCount = Number.isFinite(stats.tavern_save_count) ? stats.tavern_save_count : tavernSaves.length;
      const mineCount = localCount + tavernSaveCount;
      const archiveCount = Number.isFinite(stats.archive_count)
        ? stats.archive_count
        : asList(state.openingArchive?.items).length;
      const officialCount = Number.isFinite(stats.official_count)
        ? stats.official_count
        : (state.officialCatalog?.total ?? 0);

      const bannerMetaHtml = `<div class="pro-banner-meta">
        <span class="pro-banner-stat"><strong>${localCount}</strong> 位编辑中主控</span>
        <span class="pro-banner-stat"><strong>${tavernSaveCount}</strong> 位酒馆存档主控</span>
        <span class="pro-banner-stat"><strong>${archiveCount}</strong> 份通用开局模组</span>
        ${officialCount ? `<span class="pro-banner-stat"><strong>${officialCount}</strong> 条官方预设开局图鉴</span>` : ""}
      </div>`;

      const root = document.createElement("div");
      root.className = "pro-root";
      root.dataset.hubSection = activeSection;
      root.innerHTML = `
        ${renderPageBanner({
          eyebrow: "PROTAGONIST · 主控档案",
          title: "主控档案",
          metaHtml: bannerMetaHtml,
          lead: "从正在玩的存档出发，为下一段旅程写下开局，或将前代功业续写入后世编年。",
        })}
        <div class="pro-hub-bar">
          <div class="pro-tablist" role="tablist" aria-label="主控档案分区">
            <button type="button" class="pro-tab" role="tab" id="pro-hub-tab-mine" aria-controls="pro-hub-panel"
              data-hub-section="mine" aria-selected="${activeSection === "mine"}">
              我的主控档案<span class="pro-tab-count">${mineCount}</span>
            </button>
            <button type="button" class="pro-tab" role="tab" id="pro-hub-tab-archive" aria-controls="pro-hub-panel"
              data-hub-section="archive" aria-selected="${activeSection === "archive"}">
              开局模组档案馆<span class="pro-tab-count">${archiveCount + officialCount}</span>
            </button>
            <button type="button" class="pro-tab" role="tab" id="pro-hub-tab-era-legacy" aria-controls="pro-hub-panel"
              data-hub-section="era-legacy" aria-selected="${activeSection === "era-legacy"}">
              后世编年
            </button>
          </div>
        </div>
        <section id="pro-hub-panel" class="pro-tabpanel" role="tabpanel"
          aria-labelledby="pro-hub-tab-${activeSection}"></section>
      `;

      container.replaceChildren(root);

      const tablist = root.querySelector(".pro-tablist");
      views.bindTablistKeyboard(tablist);
      for (const tab of tablist.querySelectorAll("[data-hub-section]")) {
        tab.addEventListener("click", async () => {
          const nextSection = tab.dataset.hubSection;
          if (nextSection === activeSection) return;
          abortHubSection();
          if (nextSection === "archive") {
            views.updateUrl({ section: "archive" }, false);
            const panel = root.querySelector("#pro-hub-panel");
            panel.innerHTML = `<p class="quiet" role="status">正在载入开局模组与官方图鉴…</p>`;
            await views.ensureArchiveData();
          } else if (nextSection === "era-legacy") {
            views.updateUrl({ section: "era-legacy" }, false);
          } else {
            views.updateUrl({}, false);
          }
          paintHub(nextSection);
        }, { signal: sectionSignal });
      }

      const panel = root.querySelector("#pro-hub-panel");
      if (activeSection === "archive") {
        views.renderArchiveHubPanel(panel);
      } else if (activeSection === "era-legacy") {
        mountEraLegacySection(panel, sectionSignal);
      } else {
        renderMineHubPanel(panel, list, tavernSaves, data.tavernPersona, () => {
          views.updateUrl({ section: "archive" }, false);
          views.ensureArchiveData().then(() => paintHub("archive"));
        }, sectionSignal);
      }
      window.StudioControls?.enhanceSelects(root);
    }

    function renderMineHubPanel(panel, list, tavernSaves, tavernPersona, goArchive, sectionSignal) {
      const statusFilterHtml = list.length ? `
        <div class="pro-pill-group" role="group" aria-label="主控状态筛选">
          ${[["all", "全部"], ["drafting", "构思中"], ["ready", "已就绪"], ["playing", "游玩中"], ["archived", "已归档"]].map(([val, label]) => `
            <button type="button" data-roster-status="${val}" aria-pressed="${state.rosterStatus === val}">${label}</button>
          `).join("")}
        </div>
      ` : "";

      const toolsHtml = `
        <div class="pro-roster-tools" data-mine-toolbar>
          <label class="pro-search-field">
            <span>查找主控</span>
            <input type="search" data-roster-search placeholder="主控名、称号、种族或起始地点" value="${esc(state.rosterQuery)}" autocomplete="off">
          </label>
          ${statusFilterHtml}
          <div class="pro-roster-actions">
            <button type="button" class="studio-action" data-optimization-wizard>${proIcon("compass", 15)}<span>主控优化向导</span></button>
            <button type="button" class="studio-action" data-new-protagonist>${proIcon("plus", 15)}<span>新建主控</span></button>
          </div>
        </div>
      `;

      const editingBodyHtml = list.length
        ? `<div class="gallery-grid pro-gallery-grid" data-roster-grid></div>`
        : `<div class="pro-empty-compact">
            <div class="pro-empty-compact-seal">${astrolabeSvg(64)}</div>
            <div class="pro-empty-compact-copy">
              <h3>还没有编辑中的本地主控</h3>
              <p>直接在聊天里说「帮我建一个主控档案」就能从零共创；也可以点击下方任意一位<strong>酒馆存档主控</strong>一键「接管为本地编辑主控」，或先逛逛开局模组档案馆找灵感。</p>
            </div>
            <div class="pro-empty-compact-actions">
              <button type="button" class="studio-action" data-go-archive>${proIcon("compass", 15)}<span>探索开局模组档案馆</span></button>
            </div>
          </div>`;

      const tavernBodyHtml = tavernSaves.length
        ? `<div class="gallery-grid pro-gallery-grid pro-save-gallery-grid" data-tavern-saves-grid></div>`
        : `<div class="pro-archive-empty">暂未从本机酒馆存档中扫描到主控记录。连接酒馆聊天存档后，存档里的主角会自动出现在这里供阅览与编辑。</div>`;

      const personaNote = tavernPersona?.username
        ? `<div class="pro-roster-note">
            <span>已只读识别酒馆默认人设：<strong>${esc(tavernPersona.username)}</strong>（未单独设置立绘的本地主控会自动沿用酒馆头像，酒馆原件全程只读不改写）</span>
          </div>`
        : "";

      panel.innerHTML = `
        ${toolsHtml}

        <section class="pro-hub-section" data-pro-section="editing" aria-labelledby="pro-sec-editing">
          <header class="pro-section-head">
            <h2 id="pro-sec-editing">${proIcon("quill", 18, "pro-section-icon")}<span>编辑中主控</span><span class="pro-tab-count">${list.length}</span></h2>
            <span class="pro-section-sub">保存在本机，可随时在聊天中继续完善设定或导出新开局</span>
          </header>
          ${editingBodyHtml}
        </section>

        <section class="pro-hub-section" data-pro-section="tavern-saves" aria-labelledby="pro-sec-tavern-saves">
          <header class="pro-section-head">
            <h2 id="pro-sec-tavern-saves">${proIcon("tavern", 18, "pro-section-icon")}<span>酒馆存档主控</span><span class="pro-tab-count">${tavernSaves.length}</span><span class="pro-chip pro-chip--readonly">只读</span></h2>
            <span class="pro-section-sub">自动从本机酒馆存档只读识别，点击卡片阅览完整档案并支持一键编辑此主控</span>
          </header>
          ${tavernBodyHtml}
        </section>

        ${personaNote}
      `;

      panel.querySelector("[data-go-archive]")?.addEventListener("click", goArchive, { signal: sectionSignal });
      panel.querySelector("[data-optimization-wizard]")?.addEventListener("click", event => {
        views.openWizard(list, tavernSaves, event.currentTarget);
      }, { signal: sectionSignal });
      panel.querySelector("[data-new-protagonist]")?.addEventListener("click", event => {
        newProtagonist(event.currentTarget);
      }, { signal: sectionSignal });

      let paintCards = null;
      let paintSaves = null;

      /* 1) 渲染本地「编辑中主控」卡片 */
      if (list.length) {
        const grid = panel.querySelector("[data-roster-grid]");
        paintCards = () => {
          const q = searchable(state.rosterQuery).trim();
          const terms = q ? q.split(/\s+/u) : [];
          const matched = list.filter(item => {
            if (state.rosterStatus !== "all" && cleanText(item.status) !== state.rosterStatus) return false;
            if (!terms.length) return true;
            const hay = searchable([item.name, item.epithet, item.race, item.start_location, item.opening_title].join(" "));
            return terms.every(t => hay.includes(t));
          });
          if (!matched.length) {
            grid.innerHTML = `<p class="quiet gallery-empty">没有符合当前筛选条件的主控档案。</p>`;
            return;
          }
          grid.innerHTML = matched.map(item => {
            const tier = tierNumber(item.life_tier);
            const portrait = resolveListPortrait(item, tavernPersona);
            const sub = [cleanText(item.epithet) || cleanText(item.race), cleanText(item.start_location)].filter(Boolean).slice(0, 2).join(" · ");
            const href = `/?${query({ view: "protagonist", protagonist: item.protagonist_id })}`;
            const ariaParts = [cleanText(item.name), tierLabel(tier), sub].filter(Boolean);
            return `<div class="pro-poster-slot">
              <a class="gallery-poster pro-poster" href="${esc(href)}" data-open-protagonist="${esc(item.protagonist_id)}"
                ${tier ? `data-life-tier="${tier}" data-tier="${tier}"` : ""} aria-label="${esc(ariaParts.join("，"))}">
                <span class="gallery-art" aria-hidden="true">
                  ${astrolabeSvg(108)}
                  ${portrait.cardUrl ? `<img alt="" decoding="async" data-pro-src="${esc(portrait.cardUrl)}" data-pro-fallback="${esc(portrait.fullUrl)}">` : ""}
                </span>
                <span class="gallery-caption">
                  <strong class="gallery-name" title="${esc(item.name)}">${esc(item.name || "未命名主控")}</strong>
                  ${sub ? `<span class="gallery-subtitle" title="${esc(sub)}">${esc(sub)}</span>` : ""}
                </span>
              </a>
              ${portrait.fullUrl ? `<button type="button" class="pro-poster-zoom" data-poster-zoom="${esc(item.protagonist_id)}" aria-label="沉浸预览 ${esc(item.name)} 立绘" title="无框沉浸看图">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5M11 8v6M8 11h6"/>
                </svg>
              </button>` : ""}
            </div>`;
          }).join("");

          bindLazyImages(grid);

          for (const link of grid.querySelectorAll("[data-open-protagonist]")) {
            link.addEventListener("click", event => {
              if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
              event.preventDefault();
              const id = link.dataset.openProtagonist;
              if (window.CodexSheet && typeof views.openProtagonistSheet === "function") {
                views.openProtagonistSheet({ protagonistId: id, tab: "persona" }, { baseUrl: location.href });
              } else {
                views.updateUrl({ protagonist: id, tab: "persona" }, false);
                views.renderDetailPage(id).catch(err => views.renderError(err));
              }
            }, { signal: sectionSignal });
          }

          for (const btn of grid.querySelectorAll("[data-poster-zoom]")) {
            btn.addEventListener("click", event => {
              event.preventDefault();
              event.stopPropagation();
              const item = list.find(row => row.protagonist_id === btn.dataset.posterZoom);
              if (!item) return;
              const portrait = resolveListPortrait(item, tavernPersona);
              openLightbox([{ title: item.name || "主控立绘", cardUrl: portrait.cardUrl, fullUrl: portrait.fullUrl }], 0, btn);
            }, { signal: sectionSignal });
          }
        };

        for (const btn of panel.querySelectorAll("[data-roster-status]")) {
          btn.addEventListener("click", () => {
            state.rosterStatus = btn.dataset.rosterStatus;
            for (const b of panel.querySelectorAll("[data-roster-status]")) {
              b.setAttribute("aria-pressed", String(b.dataset.rosterStatus === state.rosterStatus));
            }
            paintCards();
          }, { signal: sectionSignal });
        }
        paintCards();
      }

      /* 2) 渲染只读「酒馆存档主控」2:3 竖版立绘卡 */
      if (tavernSaves.length) {
        const savesGrid = panel.querySelector("[data-tavern-saves-grid]");
        paintSaves = () => {
          const q = searchable(state.rosterQuery).trim();
          const terms = q ? q.split(/\s+/u) : [];
          const matchedSaves = tavernSaves.filter(save => {
            if (!terms.length) return true;
            const hay = searchable([save.name, save.identity, save.race, save.current_location, save.start_location, save.world_time].join(" "));
            return terms.every(t => hay.includes(t));
          });
          if (!matchedSaves.length) {
            savesGrid.innerHTML = `<p class="quiet gallery-empty">没有符合当前搜索条件的酒馆存档主控。</p>`;
            return;
          }
          savesGrid.innerHTML = matchedSaves.map(save => {
            const saveId = cleanText(save.save_id);
            const tier = tierNumber(save.life_tier ?? save.life_tier_label, save.level);
            const tierText = cleanText(save.life_tier_label) || tierLabel(tier);
            const lvText = save.level != null && save.level !== "" ? `Lv.${save.level}` : "";
            const tierLine = [tierText, lvText].filter(Boolean).join(" · ");
            const locOrId = cleanText(save.current_location) || cleanText(save.identity) || cleanText(save.start_location);
            const counts = save.summary_counts || {};
            const eqCount = counts.equipment ?? asList(save.equipment).length;
            const skCount = counts.skills ?? asList(save.skills).length;
            const asCount = counts.assets ?? asList(save.assets).length;
            const countParts = [
              Number.isFinite(Number(eqCount)) ? `装备 ${eqCount}` : "",
              Number.isFinite(Number(skCount)) ? `技能 ${skCount}` : "",
              Number.isFinite(Number(asCount)) ? `资产 ${asCount}` : "",
            ].filter(Boolean);
            const cardUrl = cleanText(save.portrait_preview_url) || cleanText(save.portrait_full_url);
            const fullUrl = cleanText(save.portrait_full_url) || cardUrl;
            const href = cleanText(save.viewURL) || `/?${query({ view: "protagonist", save: saveId })}`;
            const ariaParts = [cleanText(save.name), "只读酒馆存档", tierLine, locOrId].filter(Boolean);

            return `<div class="pro-poster-slot">
              <a class="gallery-poster pro-poster pro-save-poster" href="${esc(href)}" data-open-save="${esc(saveId)}"
                ${tier ? `data-life-tier="${tier}" data-tier="${tier}"` : ""} aria-label="${esc(ariaParts.join("，"))}">
                <span class="gallery-art" aria-hidden="true">
                  ${astrolabeSvg(108)}
                  ${cardUrl ? `<img alt="" decoding="async" data-pro-src="${esc(cardUrl)}" data-pro-fallback="${esc(fullUrl)}">` : ""}
                </span>
                <span class="gallery-caption pro-save-caption">
                  <strong class="gallery-name" title="${esc(save.name)}">${esc(save.name || "未命名存档主角")}</strong>
                  ${tierLine ? `<span class="pro-save-tier-line" title="${esc(tierLine)}">${esc(tierLine)}</span>` : ""}
                  ${locOrId ? `<span class="gallery-subtitle" title="${esc(locOrId)}">${esc(locOrId)}</span>` : ""}
                  ${countParts.length ? `<span class="pro-save-counts">${esc(countParts.join(" · "))}</span>` : ""}
                </span>
              </a>
              ${fullUrl ? `<button type="button" class="pro-poster-zoom" data-save-zoom="${esc(saveId)}" aria-label="沉浸预览 ${esc(save.name)} 立绘" title="无框沉浸看图">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5M11 8v6M8 11h6"/>
                </svg>
              </button>` : ""}
            </div>`;
          }).join("");

          bindLazyImages(savesGrid);

          for (const link of savesGrid.querySelectorAll("[data-open-save]")) {
            link.addEventListener("click", event => {
              if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
              event.preventDefault();
              const saveId = link.dataset.openSave;
              if (window.CodexSheet && typeof views.openProtagonistSheet === "function") {
                views.openProtagonistSheet({ saveId, tab: "persona" }, { baseUrl: location.href });
              } else {
                views.updateUrl({ save: saveId, tab: "persona" }, false);
                views.renderTavernSaveDetailPage(saveId).catch(err => views.renderError(err));
              }
            }, { signal: sectionSignal });
          }

          for (const btn of savesGrid.querySelectorAll("[data-save-zoom]")) {
            btn.addEventListener("click", event => {
              event.preventDefault();
              event.stopPropagation();
              const save = tavernSaves.find(row => cleanText(row.save_id) === btn.dataset.saveZoom);
              if (!save) return;
              const gallery = resolveSaveGallery(save);
              if (!gallery.length) return;
              const coverIdx = Math.max(0, gallery.findIndex(item => item.isCover));
              openLightbox(gallery, coverIdx, btn);
            }, { signal: sectionSignal });
          }
        };
        paintSaves();
      }

      const searchInput = panel.querySelector("[data-roster-search]");
      searchInput?.addEventListener("input", () => {
        state.rosterQuery = searchInput.value;
        paintCards?.();
        paintSaves?.();
      }, { signal: sectionSignal });
    }

    return { renderHubPage, resolveHubSection, abortHubSection };
  };
})();
