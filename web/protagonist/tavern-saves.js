(function () {
  "use strict";
  const {
    SAVE_DETAIL_TABS, JOURNAL, CAUSAL_GROUPS, VISIBILITY_META, personaSections,
    normalizeProtagonistTab, resolveLinkedProtagonistId, resolveSaveTabs,
    normalizeTierAndLevelDisplay, dedupeHeroSubtitle,
    renderHeroBannerCard, renderFocusMicroCard, renderVisibilityBadge,
    proIcon, formatRichText, basenameText, cleanText,
    asList, formatDate, tierNumber, tierLabel, showToast, copyText,
    bindLazyImages, resolveSaveGallery, openLightbox, openModal, relationPortraitHtml, openCharacterPreview,
    renderStatsCard,
  } = window.MingdingProtagonistParts.core;

  const CAUSAL_KIND_LABELS = Object.fromEntries(CAUSAL_GROUPS || []);

  const UNADOPTED_MODULES = [
    {
      key: "personality",
      title: "性格与演绎习惯",
      desc: "补全性格底色、说话分寸、临战反应与自动推进时的动作神态锚点。",
    },
    {
      key: "boundaries",
      title: "扮演边界与防 OOC 约定",
      desc: "写明角色底线与防越权代写约定，稳定聊天中的扮演分寸。",
    },
    {
      key: "opening_causal",
      title: "伙伴与关键物来路",
      desc: "梳理同行伙伴关系、装备/技能/资产来路因果、可见度与开局主线阶段。",
    },
    {
      key: "journal",
      title: "慢燃风闻池与决策台账",
      desc: "沉淀未完风闻线索、拍板决策与局内成长进度，随时回看和导出。",
    },
  ];

  window.MingdingProtagonistParts.saves = function ({ container, state, request, signal, esc, query, views }) {
    function getLinkedCache() {
      if (!(state.linkedProtagonistCache instanceof Map)) {
        state.linkedProtagonistCache = new Map();
      }
      return state.linkedProtagonistCache;
    }

    function invalidateLinkedProtagonistCache(protagonistId = "") {
      const cache = getLinkedCache();
      const id = cleanText(protagonistId);
      if (id) cache.delete(id);
      else cache.clear();
    }

    function extractLinkedProtagonist(bundle) {
      const raw = bundle?.linkedProtagonist;
      if (!raw || typeof raw !== "object") return null;
      if (raw.protagonist && typeof raw.protagonist === "object") return raw.protagonist;
      if (raw.protagonist_id || raw.persona || raw.custom_start || raw.rumor_pool || raw.decision_ledger) return raw;
      return null;
    }

    async function ensureLinkedProtagonist(bundle, opts = {}) {
      if (!bundle || typeof bundle !== "object") return null;
      const linkedId = resolveLinkedProtagonistId(bundle);
      if (!linkedId) {
        bundle.linkedProtagonistId = "";
        return null;
      }
      bundle.linkedProtagonistId = linkedId;
      const cache = getLinkedCache();
      const existing = extractLinkedProtagonist(bundle);
      if (existing && !opts.force) {
        const normalizedDetail = bundle.linkedProtagonist?.protagonist
          ? bundle.linkedProtagonist
          : { protagonist: existing };
        cache.set(linkedId, { detail: normalizedDetail, pending: null });
        return normalizedDetail;
      }
      const cached = cache.get(linkedId);
      if (!opts.force && cached?.detail) {
        bundle.linkedProtagonist = cached.detail;
        return cached.detail;
      }
      if (!opts.force && cached?.pending) {
        const detail = await cached.pending;
        if (detail) bundle.linkedProtagonist = detail;
        return detail;
      }
      const reqSignal = opts.signal || signal;
      const pending = Promise.resolve()
        .then(() => request("protagonist", { params: { id: linkedId }, signal: reqSignal }))
        .then(res => {
          const detail = res?.protagonist ? res : (res && typeof res === "object" && res.protagonist_id ? { protagonist: res } : null);
          if (detail) {
            cache.set(linkedId, { detail, pending: null });
            bundle.linkedProtagonist = detail;
          } else {
            cache.delete(linkedId);
          }
          return detail;
        })
        .catch(() => {
          if (cache.get(linkedId)?.pending === pending) cache.delete(linkedId);
          return null;
        });
      cache.set(linkedId, { detail: null, pending });
      return pending;
    }

    function openLinkedEditor(linkedId, targetTab = "persona", opts = {}, saveId = "") {
      const id = cleanText(linkedId);
      if (!id) return;
      if (typeof opts.onOpenLinked === "function") {
        opts.onOpenLinked(id, targetTab);
        return;
      }
      views.updateUrl({ protagonist: id, tab: targetTab, ...(saveId ? { binding: saveId } : {}) }, false);
      views.renderDetailPage(id).catch(err => views.renderError(err));
    }

    function bindLinkedAndAdoptActions(root, { linkedId = "", saveId = "", opts = {} } = {}) {
      root.querySelectorAll("[data-open-linked-protagonist]").forEach(btn => {
        btn.addEventListener("click", () => {
          const id = cleanText(btn.dataset.openLinkedProtagonist) || linkedId;
          const tab = cleanText(btn.dataset.openLinkedTab) || "persona";
          openLinkedEditor(id, tab, opts, saveId);
        }, opts.signal ? { signal: opts.signal } : undefined);
      });
      root.querySelectorAll("[data-adopt-from-preview]").forEach(btn => {
        btn.addEventListener("click", () => {
          const targetSaveId = cleanText(btn.dataset.adoptFromPreview) || saveId;
          if (!targetSaveId) return;
          if (typeof opts.onAdoptSave === "function") {
            opts.onAdoptSave(targetSaveId, btn);
          } else {
            adoptTavernSave(targetSaveId, btn);
          }
        }, opts.signal ? { signal: opts.signal } : undefined);
      });
    }

    function renderGoEditButton(linkedId, tab, label = "去编辑") {
      if (!linkedId) return "";
      return `<button type="button" class="studio-action pro-compact-btn pro-linked-edit-btn"
        data-open-linked-protagonist="${esc(linkedId)}" data-open-linked-tab="${esc(tab)}">
        ${proIcon("quill", 13)}<span>${esc(label)}</span>
      </button>`;
    }

    function renderUnadoptedPreviewCard({ saveId, scope = "persona", focusMode = false } = {}) {
      const focusOrder = {
        persona: ["personality", "boundaries", "opening_causal", "journal"],
        opening: ["opening_causal", "personality", "boundaries", "journal"],
        growth: ["journal", "personality", "boundaries", "opening_causal"],
      }[scope] || ["personality", "boundaries", "opening_causal", "journal"];
      const leadByScope = {
        persona: "当前为酒馆只读存档视图，不改动原存档。接管为本地编辑主控后，可同步补充并维护以下板块：",
        opening: "接管为本地编辑主控后，可在此补充同行伙伴与关键物来路因果、开局主线阶段，以及完整演绎设定与风闻台账：",
        growth: "接管为本地编辑主控后，可在此维护慢燃风闻池与决策台账、追踪局内成长，并补全演绎设定与伙伴来路：",
      }[scope] || "接管为本地编辑主控后，可补充完整主控板块：";
      const ordered = focusOrder
        .map(key => UNADOPTED_MODULES.find(item => item.key === key))
        .filter(Boolean);
      return `<section class="pro-linked-preview-card${focusMode ? " is-focus" : ""}" data-save-linked-preview="${esc(scope)}" aria-label="接管为本地编辑主控后可补充的板块">
        <header class="pro-linked-preview-head">
          <div class="pro-linked-preview-copy">
            <h3>接管为本地编辑主控后可补充的板块</h3>
            <p>${esc(leadByScope)}</p>
          </div>
          ${saveId ? `<button type="button" class="studio-action pro-adopt-preview-btn" data-adopt-from-preview="${esc(saveId)}">
            ${proIcon("adopt", 14)}<span>接管为本地编辑主控</span>
          </button>` : ""}
        </header>
        <ul class="pro-linked-preview-list">
          ${ordered.map(item => `<li><strong>${esc(item.title)}</strong><span>${esc(item.desc)}</span></li>`).join("")}
        </ul>
      </section>`;
    }

    function scheduleLinkedHydrate(panel, bundle, opts, rerender) {
      const linkedId = resolveLinkedProtagonistId(bundle);
      if (!linkedId || extractLinkedProtagonist(bundle) || opts._linkedHydrated) return;
      ensureLinkedProtagonist(bundle, { signal: opts.signal }).then(detail => {
        if (!detail || !panel.isConnected || opts.signal?.aborted) return;
        rerender(panel, bundle, { ...opts, _linkedHydrated: true });
      });
    }

    async function adoptTavernSave(saveId, triggerBtn, opts = {}) {
      if (!saveId) return null;
      if (triggerBtn) {
        triggerBtn.disabled = true;
        triggerBtn.dataset.loading = "true";
      }
      try {
        let res;
        try {
          res = await request("protagonist", {
            body: { action: "adopt_tavern_save", saveId },
            method: "POST",
            signal: opts.signal || signal,
          });
        } catch (err) {
          if (err?.status === 404 || err?.status === 405) {
            res = await request("protagonist/action", {
              body: { action: "adopt_tavern_save", saveId },
              method: "POST",
              signal: opts.signal || signal,
            });
          } else {
            throw err;
          }
        }
        const newId = cleanText(res?.protagonistId || res?.protagonist?.protagonist_id || res?.id);
        if (!newId) {
          throw new Error("创建编辑稿后未收到档案编号。");
        }
        state.hubData = null;
        invalidateLinkedProtagonistCache(newId);
        const name = cleanText(res?.protagonist?.name || state.tavernSaveDetail?.tavernSave?.name) || "存档主角";
        showToast(`已接管并打开「${name}」的本地编辑主控。`, "success");
        if (typeof opts.onAdopted === "function") {
          await opts.onAdopted(newId, res);
          return newId;
        }
        views.updateUrl({ protagonist: newId, tab: "persona", binding: saveId }, false);
        try {
          await views.renderDetailPage(newId);
        } catch {
          if (res?.protagonist) {
            state.detail = res;
            state.detailPortraitIndex = 0;
            views.paintDetail("persona");
          } else {
            throw new Error("新主控已创建，请刷新查看。");
          }
        }
        return newId;
      } catch (err) {
        showToast(err?.message || "未能创建编辑稿，请稍后重试。", "error");
        return null;
      } finally {
        if (triggerBtn && triggerBtn.isConnected) {
          triggerBtn.disabled = false;
          delete triggerBtn.dataset.loading;
        }
      }
    }

    function resolveInitialSavePortraitIndex(save, gallery) {
      if (!gallery.length) return 0;
      const rawIdx = save?.active_portrait_index ?? save?.portraitResolved?.activeGalleryIndex ?? save?.portrait_active_index;
      const explicitIdx = rawIdx != null && rawIdx !== "" ? Number(rawIdx) : NaN;
      if (Number.isInteger(explicitIdx) && explicitIdx >= 0 && explicitIdx < gallery.length) {
        return explicitIdx;
      }
      const coverIdx = gallery.findIndex(item => item.isCover);
      if (coverIdx >= 0) return coverIdx;
      const previewUrl = cleanText(save?.portrait_preview_url);
      if (previewUrl) {
        const matchedIdx = gallery.findIndex(item => item.cardUrl === previewUrl || item.fullUrl === previewUrl);
        if (matchedIdx >= 0) return matchedIdx;
      }
      return 0;
    }

    async function renderTavernSaveDetailPage(saveId, sync) {
      if (!sync) container.innerHTML = `<div class="pro-root"><p class="quiet" role="status">正在读取酒馆存档主控档案…</p></div>`;
      const res = await request("protagonist", { params: { save: saveId }, signal });
      const save = res?.tavernSave || res?.save || (res?.save_id ? res : null);
      if (!save) {
        throw new Error("未找到对应的酒馆存档主控记录，可能已被移动或移除。");
      }
      const bundle = {
        board: res.board || save.board,
        compliance: res.compliance || res.board?.compliance || save.board?.compliance || null,
        healthSummary: res.healthSummary || save.healthSummary || null,
        linkedProtagonistId: resolveLinkedProtagonistId({ ...res, tavernSave: save }),
        linkedProtagonist: res.linkedProtagonist || null,
        tavernSave: save,
        tavernPersona: res?.tavernPersona || null,
        viewURL: res?.viewURL || save.viewURL || "",
      };
      await ensureLinkedProtagonist(bundle, { signal });
      if (sync && !sync.canCommit()) return false;
      state.tavernSaveDetail = bundle;
      const gallery = resolveSaveGallery(save);
      state.savePortraitIndex = resolveInitialSavePortraitIndex(save, gallery);
      const availableTabs = resolveSaveTabs(state.tavernSaveDetail);
      const requestedTab = normalizeProtagonistTab(state.route.get("tab"), "persona");
      const activeTab = availableTabs.some(t => t.id === requestedTab) ? requestedTab : availableTabs[0].id;
      paintTavernSaveDetail(activeTab);
    }

    async function refreshTavernSaveDetail(saveId) {
      const targetSaveId = cleanText(saveId || state.tavernSaveDetail?.tavernSave?.save_id);
      if (!targetSaveId) return;
      state.hubData = null;
      if (typeof state.onReloadActiveSave === "function") {
        await state.onReloadActiveSave(targetSaveId);
        return;
      }
      const res = await request("protagonist", { params: { save: targetSaveId }, signal });
      const save = res?.tavernSave || res?.save || (res?.save_id ? res : null);
      if (!save) return;
      const routedSaveId = cleanText(state.route.get("save"));
      if (routedSaveId && routedSaveId !== targetSaveId) return;
      const bundle = {
        board: res.board || save.board,
        compliance: res.compliance || res.board?.compliance || save.board?.compliance || null,
        healthSummary: res.healthSummary || save.healthSummary || null,
        linkedProtagonistId: resolveLinkedProtagonistId({ ...res, tavernSave: save }),
        linkedProtagonist: res.linkedProtagonist || null,
        tavernSave: save,
        tavernPersona: res?.tavernPersona || null,
        viewURL: res?.viewURL || save.viewURL || "",
      };
      await ensureLinkedProtagonist(bundle, { signal, force: true });
      state.tavernSaveDetail = bundle;
      const gallery = resolveSaveGallery(save);
      state.savePortraitIndex = resolveInitialSavePortraitIndex(save, gallery);
      const availableTabs = resolveSaveTabs(state.tavernSaveDetail);
      const requestedTab = normalizeProtagonistTab(state.route.get("tab"), "persona");
      const activeTab = availableTabs.some(t => t.id === requestedTab) ? requestedTab : availableTabs[0].id;
      paintTavernSaveDetail(activeTab);
    }

    function paintTavernSaveDetail(activeTab) {
      state.detailRenderController?.abort();
      state.detailRenderController = new AbortController();

      const bundle = state.tavernSaveDetail;
      const save = bundle?.tavernSave;
      if (!save) return;

      const saveId = cleanText(save.save_id);
      const badgeInfo = normalizeTierAndLevelDisplay({
        tier: save.life_tier ?? save.life_tier_label,
        tierText: save.life_tier_label,
        level: save.level,
      });
      const tier = badgeInfo.tier;
      const tierText = badgeInfo.tierText;
      const lvText = badgeInfo.levelText;
      const cleanSaveEpithet = dedupeHeroSubtitle(save.identity, {
        tier,
        tierText,
        level: badgeInfo.levelNum,
        isReadOnly: true,
        stripTavernOrigin: true,
      });
      const counts = save.summary_counts || {};
      const arsenalTotal = (counts.equipment ?? asList(save.equipment).length)
        + (counts.skills ?? asList(save.skills).length)
        + (counts.assets ?? asList(save.assets).length);

      const availableTabs = resolveSaveTabs(bundle);
      const safeTab = availableTabs.some(t => t.id === activeTab) ? activeTab : availableTabs[0].id;

      StudioPage.title(save.name || "酒馆存档主控");

      const root = document.createElement("div");
      root.className = "pro-root";
      root.innerHTML = `
        <header class="pro-detail-header pro-save-detail-header" ${tier ? `data-life-tier="${tier}" data-tier="${tier}"` : ""}>
          <div class="pro-detail-header-top">
            <button type="button" class="sheet-return" data-back-hub>
              <span class="sheet-return-arrow" aria-hidden="true">←</span>
              <span class="sheet-return-label">主控档案</span>
            </button>

            <div class="pro-detail-title-group">
              <div class="pro-detail-kicker">
                <span class="pro-chip pro-chip--readonly">酒馆存档 · 只读</span>
                ${tierText ? `<span class="pro-chip pro-chip--gold">${esc(tierText)}</span>` : ""}
                ${lvText ? `<span class="pro-chip">${esc(lvText)}</span>` : ""}
                ${save.updated_at ? `<span class="pro-chip">存档于 ${esc(formatDate(save.updated_at))}</span>` : ""}
              </div>
              <div class="pro-detail-title-line">
                <h1>${esc(save.name || "未命名存档主角")}</h1>
                ${cleanSaveEpithet ? `<span class="pro-detail-epithet">${esc(cleanSaveEpithet)}</span>` : ""}
              </div>
            </div>
          </div>

          <div class="pro-export-bar">
            ${views.deepButton("optimization-wizard", "主控优化向导", "compass")}
            <button type="button" class="studio-action studio-action--primary pro-adopt-btn"
              data-protagonist-adopt-save="${esc(saveId)}">
              ${proIcon(bundle.linkedProtagonistId ? "quill" : "adopt", 16)}<span>${bundle.linkedProtagonistId ? "打开编辑稿" : "接管为本地编辑主控"}</span>
            </button>
          </div>
        </header>

        <div class="pro-detail-tabs-wrap">
          <div class="pro-tablist pro-detail-tabs" role="tablist" aria-label="酒馆存档主控分区">
            ${availableTabs.map(tab => {
              const badge = tab.count ? `<span class="pro-tab-count">${tab.count}</span>` : "";
              return `<button type="button" class="pro-tab" role="tab" id="pro-save-tab-${tab.id}" aria-controls="pro-save-panel"
                data-save-tab="${tab.id}" aria-selected="${safeTab === tab.id}">${esc(tab.label)}${badge}</button>`;
            }).join("")}
          </div>
        </div>

        <section id="pro-save-panel" class="pro-tabpanel" role="tabpanel" aria-labelledby="pro-save-tab-${safeTab}"></section>
      `;

      container.replaceChildren(root);

      root.querySelector("[data-back-hub]")?.addEventListener("click", () => {
        views.updateUrl({}, false);
        views.renderHubPage().catch(err => views.renderError(err));
      });

      root.querySelector("[data-optimization-wizard]").onclick = event => views.openWizard([], [save], event.currentTarget, {saveId});
      const adoptBtn = root.querySelector("[data-protagonist-adopt-save]");
      adoptBtn?.addEventListener("click", () => {
        if (bundle.linkedProtagonistId) {
          views.updateUrl({ protagonist: bundle.linkedProtagonistId, tab: "persona", binding: saveId });
          views.renderDetailPage(bundle.linkedProtagonistId).catch(views.renderError);
        } else adoptTavernSave(saveId, adoptBtn);
      });

      const tablist = root.querySelector(".pro-detail-tabs");
      views.bindTablistKeyboard(tablist);
      for (const tab of tablist.querySelectorAll("[data-save-tab]")) {
        tab.addEventListener("click", () => {
          const nextTab = tab.dataset.saveTab;
          if (nextTab === safeTab) return;
          views.updateUrl({ save: saveId, tab: nextTab }, true);
          paintTavernSaveDetail(nextTab);
        });
      }

      const panel = root.querySelector("#pro-save-panel");
      const tabOpts = { signal: state.detailRenderController.signal, inSheet: false, focusMode: false };
      if (safeTab === "persona") renderSavePersonaTab(panel, bundle, tabOpts);
      else if (safeTab === "combat") renderSaveCombatTab(panel, bundle, tabOpts);
      else if (safeTab === "opening") renderSaveOpeningTab(panel, bundle, tabOpts);
      else renderSaveGrowthTab(panel, bundle, tabOpts);
      window.StudioControls?.enhanceSelects(root);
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

    function formatListLabels(items) {
      return asList(items).map(item => {
        if (typeof item === "string" || Number.isFinite(item)) return cleanText(item);
        if (item && typeof item === "object") {
          const name = cleanText(item.name || item.title || item.label);
          const extra = cleanText(item.level != null ? `Lv.${item.level}` : (item.rank || item.tier || ""));
          return [name, extra].filter(Boolean).join(" ");
        }
        return "";
      }).filter(Boolean);
    }

    function mountRelations(layout, rows, options, count = rows.length) {
      const graph = document.createElement("div");
      graph.className = "pro-relationship-map";
      layout.append(graph);
      window.MingdingCharacterRelations.mount(graph, options);
      if (!rows.length) return;

      const groups = new Map([["已收录人物", []], ["其他关联人物", []]]);
      rows.forEach((value, index) => {
        const row = typeof value === "string" ? { name: value } : value;
        const matched = Boolean(row.matchedSourceRef || row.matchedDossierId || row.sourceRef || row.dossierId);
        const fields = row.fields || {};
        const relation = fields["关系定位"] || fields["关系"] || row.relation || row.relationship || row.opening_relation || row.identity;
        const note = [relation, fields["状态备注"] || fields["备注"] || row.note || row.status || row.summary].filter(Boolean).map(formatRichText).join(" · ");
        const affinity = fields["好感度"] ?? row.affinity ?? row.favorability;
        const tag = matched ? "button" : "div";
        groups.get(matched ? "已收录人物" : "其他关联人物").push(`<${tag} class="pro-relation-card"
          ${matched ? `type="button" data-preview-person="${index}" aria-haspopup="dialog"` : ""}>
          ${matched ? relationPortraitHtml(row, "pro-relation-portrait", "") : ""}
          <span class="pro-relation-content"><strong>${esc(row.name)}</strong>
            ${affinity != null && affinity !== "" ? `<span class="pro-relation-role">好感 ${esc(affinity)}</span>` : ""}
            ${note ? `<span class="pro-relation-note">${esc(note)}</span>` : ""}</span>
          ${matched ? '<span class="pro-preview-mark">速览 ↗</span>' : ""}</${tag}>`);
      });

      const list = document.createElement("section");
      list.className = "pro-card pro-relations-card";
      list.innerHTML = `<header class="pro-card-head"><h3>${proIcon("users", 17)} 关联人物 <span class="pro-tab-count">${esc(count)}</span></h3></header>
        ${[...groups].filter(([, cards]) => cards.length).map(([title, cards]) => `<section class="pro-relation-group">
          <h4>${title}<span>${cards.length}</span></h4><div class="pro-relations-grid">${cards.join("")}</div></section>`).join("")}`;
      list.querySelectorAll("[data-preview-person]").forEach(btn =>
        btn.addEventListener("click", () => openCharacterPreview(rows[Number(btn.dataset.previewPerson)], btn)));
      layout.append(list);
    }

    function isDemoSourceName(text) {
      if (window.__MINGDING_DEMO__) return true;
      return /(?:公开演示|演示版|体验站|\bdemo\b)/iu.test(text);
    }

    function sourceNote(source) {
      const raw = cleanText(source);
      if (!raw) return "";
      if (isDemoSourceName(raw)) return `<p class="pro-source-note">数据来源：数据库</p>`;
      const text = raw.replace(/^(?:酒馆\s*)?ACU\s*(?:数据库\s*[:：]?\s*)?/iu, "").trim() || raw;
      return `<p class="pro-source-note">数据来源：数据库（${esc(text)}）</p>`;
    }


    function renderSavePersonaTab(panel, bundleOrSave, opts = {}) {
      const bundle = bundleOrSave?.tavernSave ? bundleOrSave : { ...(state.tavernSaveDetail || {}), tavernSave: bundleOrSave };
      const save = bundle.tavernSave;
      if (!save) return;
      const focusMode = Boolean(opts.focusMode);
      const badgeInfo = normalizeTierAndLevelDisplay({
        tier: save.life_tier ?? save.life_tier_label,
        tierText: save.life_tier_label,
        level: save.level,
      });
      const tier = badgeInfo.tier;
      const tierText = badgeInfo.tierText;
      const gallery = resolveSaveGallery(save);
      if (!Number.isInteger(state.savePortraitIndex) || state.savePortraitIndex < 0 || state.savePortraitIndex >= gallery.length) {
        state.savePortraitIndex = resolveInitialSavePortraitIndex(save, gallery);
      }
      const currentPhoto = gallery[state.savePortraitIndex] || null;

      const idLabels = formatListLabels(save.identities);
      const profLabels = formatListLabels(save.professions);
      const fileDesc = [
        basenameText(save.chat_file),
        save.file_size_mb != null ? `${save.file_size_mb} MB` : "",
      ].filter(Boolean).join(" · ");
      const genderAge = [cleanText(save.gender), save.age != null && save.age !== "" ? `${save.age} 岁` : ""].filter(Boolean).join(" · ");
      const identityText = idLabels.length ? idLabels.join(" / ") : cleanText(save.identity);

      const heroMetaPills = [
        cleanText(save.race) ? { label: "种族", value: cleanText(save.race) } : null,
        genderAge ? { value: genderAge } : null,
        cleanText(save.talent_level) ? { label: "天赋", value: cleanText(save.talent_level) } : null,
        identityText ? { label: "身份", value: identityText } : null,
        profLabels.length ? { label: "职业", value: profLabels.join(" / ") } : null,
      ].filter(Boolean);

      const sublineItems = [
        cleanText(save.current_location) ? `当前地点：${cleanText(save.current_location)}` : "",
        cleanText(save.start_location) && cleanText(save.start_location) !== cleanText(save.current_location) ? `起点：${cleanText(save.start_location)}` : "",
        cleanText(save.world_time) ? `世界时间：${cleanText(save.world_time)}` : "",
        fileDesc ? `存档：${fileDesc}` : "",
      ].filter(Boolean);

      const topBannerHtml = focusMode
        ? renderFocusMicroCard({
            name: save.name || "未命名存档主角",
            tier,
            tierText,
            level: save.level,
            isReadOnly: true,
            photo: currentPhoto,
            resources: save.resources,
            destinyPoints: save.destiny_points,
            subtitle: [cleanText(save.race), identityText || cleanText(save.current_location)].filter(Boolean).join(" · "),
          }, esc)
        : renderHeroBannerCard({
            name: save.name || "未命名存档主角",
            epithet: "",
            tier,
            tierText,
            level: save.level,
            isReadOnly: true,
            metaPills: heroMetaPills,
            gallery,
            portraitIndex: state.savePortraitIndex,
            manageAttr: "data-manage-save-portrait",
            lightboxAttr: "data-open-save-lightbox",
            stepAttr: "data-save-portrait-step",
            resources: save.resources,
            money: save.money,
            destinyPoints: save.destiny_points,
            statuses: save.status_effects,
            showZeroCurrency: true,
            sublineItems,
          }, esc);

      /* 诚实二元边界：无数据库时，仅渲染有真实结构化数据的卡片，空块彻底隐藏不画空盒 */
      const linkedId = resolveLinkedProtagonistId(bundle);
      const linkedPro = extractLinkedProtagonist(bundle);
      const linkedPersona = linkedPro?.persona || {};
      const saveId = cleanText(save.save_id);

      const appearanceText = formatRichText(save.appearance);
      const linkedAttireText = formatRichText(linkedPersona.attire);
      const reputationText = formatRichText(save.reputation);
      const importantDatesText = formatRichText(save.important_dates);
      const hasReputation = Boolean(reputationText || importantDatesText);
      const relations = asList(save.relations_preview);
      const relationsCount = Number.isFinite(Number(save.relations_count))
        ? Number(save.relations_count)
        : relations.length;

      const structuredCards = [];
      if (appearanceText) {
        structuredCards.push(`<article class="pro-card pro-persona-card" data-save-block="appearance">
          <header class="pro-card-head"><h3>外貌与常服</h3></header>
          ${sourceNote(save.external_db_source)}
          <p class="pro-prose">${esc(appearanceText)}</p>
          ${linkedAttireText ? `<div class="pro-subblock"><span class="pro-subblock-label">常服与细节（关联编辑主控）</span><p class="pro-prose">${esc(linkedAttireText)}</p></div>` : ""}
        </article>`);
      } else if (linkedPro && (cleanText(linkedPersona.appearance) || linkedAttireText)) {
        structuredCards.push(`<article class="pro-card pro-persona-card pro-linked-section" data-linked-block="appearance">
          <header class="pro-card-head">
            <h3>外貌与常服</h3>
            ${renderGoEditButton(linkedId, "persona")}
          </header>
          ${cleanText(linkedPersona.appearance) ? `<p class="pro-prose">${esc(formatRichText(linkedPersona.appearance))}</p>` : ""}
          ${linkedAttireText ? `<div class="pro-subblock"><span class="pro-subblock-label">常服与细节</span><p class="pro-prose">${esc(linkedAttireText)}</p></div>` : ""}
        </article>`);
      }
      if (hasReputation) {
        structuredCards.push(`<article class="pro-card pro-persona-card" data-save-block="reputation">
          <header class="pro-card-head"><h3>名望与重要纪事</h3></header>
          ${sourceNote(save.external_db_source)}
          ${reputationText ? `<div class="pro-subblock"><span class="pro-subblock-label">名望与声誉</span><p class="pro-prose">${esc(reputationText)}</p></div>` : ""}
          ${importantDatesText ? `<div class="pro-subblock"><span class="pro-subblock-label">重要日期与纪事</span><p class="pro-prose">${esc(importantDatesText)}</p></div>` : ""}
        </article>`);
      }

      if (linkedPro) {
        const personalityTextFields = personaSections.personality[1].filter(([, , type]) => type !== "list");
        const filledPersonalityFields = personalityTextFields.filter(([fieldKey]) => cleanText(formatRichText(linkedPersona[fieldKey])));
        const anchors = asList(linkedPersona.continue_anchors).map(item =>
          typeof item === "string" ? cleanText(item) : cleanText(item?.text || item?.title)
        ).filter(Boolean);
        const forbidden = asList(linkedPersona.forbidden_ooc).map(item =>
          typeof item === "string" ? cleanText(item) : cleanText(item?.text || item?.title)
        ).filter(Boolean);
        const sourceTextFn = text => (typeof window.StudioControls?.sourceText === "function" ? window.StudioControls.sourceText(text) : text);
        const effectiveForbidden = forbidden.length
          ? forbidden.map(value => sourceTextFn(value))
          : ["依据官方世界书《世界规则》（虚海规则）的输入权限边界，严禁越权代写或篡改玩家明确声明的意图、台词与关键抉择；演绎习惯仅作玩家只发「继续」或简短指令时的参考。"];

        structuredCards.push(`<section class="pro-callout pro-callout--gold pro-personality-card pro-persona-card pro-linked-section" data-linked-block="personality" aria-label="性格与演绎习惯">
          <header class="pro-callout-head">
            <div class="pro-personality-head-copy">
              <h3>性格与演绎习惯</h3>
              <span class="pro-personality-kicker">来自关联本地编辑主控 · 角色气质、说话分寸与临战反应</span>
            </div>
            ${renderGoEditButton(linkedId, "persona")}
          </header>
          ${filledPersonalityFields.length
            ? `<div class="pro-personality-grid">${filledPersonalityFields.map(([key, label]) => `
                <div class="pro-personality-tile">
                  <span class="pro-personality-label">${esc(label)}</span>
                  <p class="pro-prose">${esc(formatRichText(linkedPersona[key]))}</p>
                </div>`).join("")}</div>`
            : `<p class="pro-personality-empty">关联主控尚未记录性格底色、说话风格与临战习惯，可点击右上角去编辑补充。</p>`}
          ${anchors.length ? `<div class="pro-persona-divider"></div>
            <div class="pro-personality-anchors">
              <div class="pro-personality-anchors-head">
                <span class="pro-personality-label">自动推进时的动作与神态锚点</span>
              </div>
              <ol class="pro-anchor-list">${anchors.map(line => `<li><span>${esc(line)}</span></li>`).join("")}</ol>
            </div>` : ""}
        </section>`);

        structuredCards.push(`<section class="pro-callout pro-callout--crimson pro-persona-card pro-linked-section" data-linked-block="boundaries" aria-label="扮演边界与防 OOC 约定">
          <header class="pro-callout-head">
            <div class="pro-personality-head-copy">
              <h3>扮演边界与防 OOC 约定</h3>
              <span class="pro-personality-kicker">来自关联本地编辑主控</span>
            </div>
            ${renderGoEditButton(linkedId, "persona")}
          </header>
          <p class="pro-callout-desc">依据官方世界书《世界规则》（虚海规则），以下越权代写或偏离人设的行为均明确禁止：</p>
          <ul class="pro-anchor-list">${effectiveForbidden.map(line => `<li><span>${esc(line)}</span></li>`).join("")}</ul>
        </section>`);
      }

      const unadoptedPreviewHtml = !linkedId
        ? renderUnadoptedPreviewCard({ saveId, scope: "persona", focusMode })
        : "";

      const layout = document.createElement("div");
      layout.className = "pro-persona-flow";
      layout.innerHTML = `${topBannerHtml}<div class="pro-persona-cards-grid" data-persona-cards-grid>${structuredCards.join("")}</div>${unadoptedPreviewHtml}`;

      const cardsGrid = layout.querySelector("[data-persona-cards-grid]");
      renderStatsCard(cardsGrid, save);
      if (!cardsGrid.children.length) {
        cardsGrid.remove();
      }
      mountRelations(layout, relations, {
        protagonistSave: save.save_id,
        hideWhenEmpty: true,
        signal: opts.signal,
      }, relationsCount);

      panel.replaceChildren(layout);
      bindLazyImages(layout);
      bindLinkedAndAdoptActions(layout, { linkedId, saveId, opts });
      scheduleLinkedHydrate(panel, bundle, opts, renderSavePersonaTab);

      const trigger = layout.querySelector("[data-open-save-lightbox]");
      trigger?.addEventListener("click", () => {
        if (gallery.length) openLightbox(gallery, state.savePortraitIndex, trigger);
      });

      for (const stepBtn of layout.querySelectorAll("[data-save-portrait-step]")) {
        stepBtn.addEventListener("click", event => {
          event.stopPropagation();
          const step = Number(stepBtn.dataset.savePortraitStep);
          state.savePortraitIndex = (state.savePortraitIndex + step + gallery.length) % gallery.length;
          renderSavePersonaTab(panel, bundle, opts);
        });
      }

      const manageBtn = layout.querySelector("[data-manage-save-portrait]");
      manageBtn?.addEventListener("click", () => {
        window.StudioReader?.openPortraitManager?.({
          targetKey: save.portraitTargetKey || `tavern_save:${save.save_id}`,
          characterName: save.name || "酒馆存档主角",
          trigger: manageBtn,
          onSaved: async () => {
            state.hubData = null;
            await refreshTavernSaveDetail(save.save_id);
          },
        });
      });
    }

    function renderSaveCombatTab(panel, bundle, opts = {}) {
      const save = bundle?.tavernSave || {};
      const focusMode = Boolean(opts.focusMode);
      const inSheet = opts.inSheet !== false && !focusMode;
      const wrap = document.createElement("div");
      wrap.className = "pro-combat-tab-wrap";
      const combatBadgeInfo = normalizeTierAndLevelDisplay({
        tier: save.life_tier ?? save.life_tier_label,
        tierText: save.life_tier_label,
        level: save.level,
      });
      if (focusMode) {
        const gallery = resolveSaveGallery(save);
        wrap.insertAdjacentHTML("beforeend", renderFocusMicroCard({
          name: save.name || "酒馆存档主角",
          tier: combatBadgeInfo.tier,
          tierText: combatBadgeInfo.tierText,
          level: save.level,
          isReadOnly: true,
          photo: gallery[0] || null,
          resources: save.resources,
          destinyPoints: save.destiny_points,
          subtitle: "战斗构筑",
        }, esc));
      }
      const boardHost = document.createElement("div");
      boardHost.className = "pro-combat-board-host";
      boardHost.dataset.proCombatBoard = "";
      wrap.append(boardHost);
      panel.replaceChildren(wrap);
      bindLazyImages(wrap);

      if (!window.MingdingBuild?.mount || !bundle?.board) return null;
      const gallery = resolveSaveGallery(save);
      const tierNum = combatBadgeInfo.tier;
      return window.MingdingBuild.mount(boardHost, bundle.board, {
        inSheet,
        focusMode,
        layout: focusMode ? "focus" : "split",
        scrollHost: opts.scrollHost || null,
        signal: opts.signal || state.detailRenderController?.signal,
        initialSection: opts.initialLocate?.section || "panel",
        initialLocate: opts.initialLocate || undefined,
        focusSection: opts.initialLocate?.section || "",
        focusCard: opts.initialLocate?.cardName || "",
        initialComplianceFilter: opts.initialLocate?.compliance || "",
        compliance: bundle.compliance || bundle.board?.compliance,
        sidebar: {
          portraitUrl: gallery[0]?.cardUrl || "",
          title: save.name || "存档主角",
          subtitle: cleanText(save.world_time || basenameText(save.chat_file)),
          badges: tierNum ? [{ label: combatBadgeInfo.tierText || tierLabel(tierNum), tier: tierNum }] : [],
          sourceBadge: "存档构筑",
        },
      });
    }

    function openingTexts(prompt, reply, { skipEmpty = false } = {}) {
      const blocks = [
        ["自定义开局设定", "玩家开局原案", prompt],
        ["第一轮开场剧情", "AI 首轮开场正文", reply],
      ].filter(([, , value]) => !skipEmpty || Boolean(cleanText(value)));
      return blocks.map(([title, label, value], i) => {
        const body = esc(value || "");
        const copyIdx = title === "第一轮开场剧情" ? 1 : 0;
        return `<article class="pro-manuscript-card">
          <header class="pro-manuscript-head"><div><span class="pro-subblock-label">${label}</span><h2>${title}</h2></div>
            ${value ? `<div class="pro-badge-row"><span class="pro-chip">${Array.from(value).length} 字</span>
              <button type="button" class="studio-action" data-opening-copy="${copyIdx}">${proIcon("copy", 14)}复制</button></div>` : ""}
          </header>
          ${!value ? '<p class="quiet">这份档案尚未记录此段正文。</p>' : i && value.length > 420
            ? `<details class="pro-opening-disclosure"><summary><span class="pro-when-closed">展开首轮正文</span><span class="pro-when-open">收起首轮正文</span></summary><div class="pro-manuscript-body">${body}</div></details>`
            : `<div class="pro-manuscript-body">${body}</div>`}
        </article>`;
      }).join("");
    }

    function bindOpeningCopy(panel, prompt, reply) {
      panel.querySelectorAll("[data-opening-copy]").forEach(btn => btn.addEventListener("click", () =>
        copyText([prompt, reply][Number(btn.dataset.openingCopy)], "正文")));
    }

    function renderSaveOpeningTab(panel, bundleOrSave, opts = {}) {
      const bundle = bundleOrSave?.tavernSave ? bundleOrSave : { ...(state.tavernSaveDetail || {}), tavernSave: bundleOrSave || {} };
      const save = bundle.tavernSave || {};
      const focusMode = Boolean(opts.focusMode);
      const linkedId = resolveLinkedProtagonistId(bundle);
      const linkedPro = extractLinkedProtagonist(bundle);
      const saveId = cleanText(save.save_id);

      const prompt = cleanText(save.opening_context) || cleanText(linkedPro?.opening?.greeting_text || linkedPro?.opening?.prompt);
      const reply = cleanText(save.opening_greeting) || cleanText(linkedPro?.opening?.first_ai_reply || linkedPro?.opening?.first_reply);
      const blocks = [];

      if (focusMode) {
        const badgeInfo = normalizeTierAndLevelDisplay({
          tier: save.life_tier ?? save.life_tier_label,
          tierText: save.life_tier_label,
          level: save.level,
        });
        const gallery = resolveSaveGallery(save);
        blocks.push(renderFocusMicroCard({
          name: save.name || "酒馆存档主控",
          tier: badgeInfo.tier,
          tierText: badgeInfo.tierText,
          level: save.level,
          isReadOnly: true,
          photo: gallery[0] || null,
          resources: save.resources,
          destinyPoints: save.destiny_points,
          subtitle: "开场白与因果",
        }, esc));
      }

      const openingHtml = openingTexts(prompt, reply, { skipEmpty: true });
      if (openingHtml) {
        blocks.push(openingHtml);
      } else if (!linkedPro) {
        blocks.push(`<p class="quiet">该酒馆存档未记录开场白原文。</p>`);
      }

      if (linkedPro) {
        const arcBeats = asList(linkedPro.opening?.arc_beats);
        if (arcBeats.length) {
          blocks.push(`<section class="pro-card pro-linked-section" data-linked-block="arc-beats">
            <header class="pro-card-head">
              <h3>开局主线阶段</h3>
              ${renderGoEditButton(linkedId, "opening")}
            </header>
            <div class="pro-linked-rows">
              ${arcBeats.map((beat, idx) => `<article class="pro-linked-row">
                <div class="pro-linked-row-head">
                  <span class="pro-chip pro-chip--gold">${esc(cleanText(beat?.stage) || `阶段 ${idx + 1}`)}</span>
                  <strong>${esc(cleanText(beat?.title) || `第 ${idx + 1} 阶段`)}</strong>
                </div>
                ${cleanText(beat?.goal) ? `<p class="pro-prose">${esc(cleanText(beat.goal))}</p>` : ""}
              </article>`).join("")}
            </div>
          </section>`);
        }

        const partners = asList(linkedPro.custom_start?.partners);
        const causalWeb = asList(linkedPro.causal_web);

        blocks.push(`<section class="pro-card pro-linked-section" data-linked-block="partners">
          <header class="pro-card-head">
            <h3>同行伙伴 <span class="pro-tab-count">${partners.length}</span></h3>
            ${renderGoEditButton(linkedId, "opening")}
          </header>
          ${partners.length ? `<div class="pro-linked-rows">
            ${partners.map(partner => {
              const name = cleanText(partner?.name || partner?.title || (typeof partner === "string" ? partner : "")) || "未命名伙伴";
              const role = cleanText(partner?.opening_relation || partner?.relation || partner?.relationship || partner?.role || partner?.identity);
              const note = formatRichText(partner?.note || partner?.reason || partner?.summary || partner?.description);
              const vis = cleanText(partner?.visibility);
              return `<article class="pro-linked-row">
                <div class="pro-linked-row-head">
                  <strong>${esc(name)}</strong>
                  ${role ? `<span class="pro-linked-meta">${esc(role)}</span>` : ""}
                  ${vis ? renderVisibilityBadge(vis, esc) : ""}
                </div>
                ${note ? `<p class="pro-prose">${esc(note)}</p>` : ""}
              </article>`;
            }).join("")}
          </div>` : `<p class="quiet pro-card-empty">关联主控尚未记录同行伙伴，可点击右上角去编辑补充。</p>`}
        </section>`);

        blocks.push(`<section class="pro-card pro-linked-section" data-linked-block="causal">
          <header class="pro-card-head">
            <h3>关键物与设定来路因果 <span class="pro-tab-count">${causalWeb.length}</span></h3>
            ${renderGoEditButton(linkedId, "opening")}
          </header>
          ${causalWeb.length ? `<div class="pro-linked-rows">
            ${causalWeb.map(entry => {
              const kindKey = cleanText(entry?.item_kind || entry?.kind || entry?.category || entry?.type).toLowerCase();
              const kindLabel = CAUSAL_KIND_LABELS[kindKey] || cleanText(entry?.kind_label) || "来路";
              const title = cleanText(entry?.item_name || entry?.target || entry?.name || entry?.title) || "关键设定";
              const origin = formatRichText(entry?.origin_cause || entry?.origin || entry?.source || entry?.story || entry?.reason || entry?.summary || entry?.description);
              const vis = cleanText(entry?.visibility);
              return `<article class="pro-linked-row">
                <div class="pro-linked-row-head">
                  <span class="pro-chip">${esc(kindLabel)}</span>
                  <strong>${esc(title)}</strong>
                  ${vis ? renderVisibilityBadge(vis, esc) : ""}
                </div>
                ${origin ? `<p class="pro-prose">${esc(origin)}</p>` : ""}
              </article>`;
            }).join("")}
          </div>` : `<p class="quiet pro-card-empty">关联主控尚未记录关键物与设定来路因果，可点击右上角去编辑补充。</p>`}
        </section>`);
      } else if (!linkedId) {
        blocks.push(renderUnadoptedPreviewCard({ saveId, scope: "opening", focusMode }));
      }

      panel.innerHTML = `<div class="pro-combined-tab">${blocks.join("")}</div>`;
      bindLazyImages(panel);
      bindOpeningCopy(panel, prompt, reply);
      bindLinkedAndAdoptActions(panel, { linkedId, saveId, opts });
      scheduleLinkedHydrate(panel, bundle, opts, renderSaveOpeningTab);
    }

    function renderSaveGrowthTab(panel, bundle, opts = {}) {
      const save = bundle?.tavernSave || {};
      const focusMode = Boolean(opts.focusMode);
      const linkedId = resolveLinkedProtagonistId(bundle);
      const linkedPro = extractLinkedProtagonist(bundle);
      const saveId = cleanText(save.save_id);

      const legacyMap = new Map();
      for (const row of [...asList(save.legacy_snapshots), ...asList(linkedPro?.legacy_snapshots)]) {
        if (row && row.dossier_id && !legacyMap.has(row.dossier_id)) {
          legacyMap.set(row.dossier_id, row);
        }
      }
      const legacy = [...legacyMap.values()];
      const blocks = [];

      if (focusMode) {
        const badgeInfo = normalizeTierAndLevelDisplay({
          tier: save.life_tier ?? save.life_tier_label,
          tierText: save.life_tier_label,
          level: save.level,
        });
        const gallery = resolveSaveGallery(save);
        blocks.push(renderFocusMicroCard({
          name: save.name || "酒馆存档主控",
          tier: badgeInfo.tier,
          tierText: badgeInfo.tierText,
          level: save.level,
          isReadOnly: true,
          photo: gallery[0] || null,
          resources: save.resources,
          destinyPoints: save.destiny_points,
          subtitle: "成长与归档",
        }, esc));
      }

      if (linkedPro) {
        const rumors = asList(linkedPro.rumor_pool);
        const decisions = asList(linkedPro.decision_ledger);

        blocks.push(`<section class="pro-card pro-linked-section" data-linked-block="rumors">
          <header class="pro-card-head">
            <h3>${proIcon("compass", 17)} 慢燃风闻池 <span class="pro-tab-count">${rumors.length}</span></h3>
            ${renderGoEditButton(linkedId, "growth")}
          </header>
          ${rumors.length ? `<div class="pro-linked-rows">
            ${rumors.map(row => {
              const stateKey = cleanText(row?.state);
              const stateInfo = JOURNAL.rumor.states[stateKey];
              const meta = [cleanText(row?.tone_or_region), VISIBILITY_META[row?.visibility]?.short].filter(Boolean).join(" · ");
              const hooks = [...asList(row?.hooks).map(cleanText), cleanText(row?.trigger_hint)].filter(Boolean);
              return `<article class="pro-linked-row" data-phase="${esc(stateKey)}">
                <div class="pro-linked-row-head">
                  <strong>${esc(cleanText(row?.title) || "未命名风闻")}</strong>
                  ${stateInfo ? `<span class="pro-chip pro-chip--gold">${esc(stateInfo[0])}</span>` : ""}
                  ${meta ? `<span class="pro-linked-meta">${esc(meta)}</span>` : ""}
                </div>
                ${cleanText(row?.summary) ? `<p class="pro-prose">${esc(cleanText(row.summary))}</p>` : ""}
                ${hooks.length ? `<p class="pro-linked-subnote">线索与展开时机：${esc(hooks.join("；"))}</p>` : ""}
              </article>`;
            }).join("")}
          </div>` : `<p class="quiet pro-card-empty">关联主控尚未记录慢燃风闻，可点击右上角去编辑补充。</p>`}
        </section>`);

        blocks.push(`<section class="pro-card pro-linked-section" data-linked-block="decisions">
          <header class="pro-card-head">
            <h3>${proIcon("scroll", 17)} 决策防遗忘台账 <span class="pro-tab-count">${decisions.length}</span></h3>
            ${renderGoEditButton(linkedId, "growth")}
          </header>
          ${decisions.length ? `<div class="pro-linked-rows">
            ${decisions.map(row => {
              const statusKey = cleanText(row?.status);
              const statusInfo = JOURNAL.decision.states[statusKey];
              const source = cleanText(row?.source);
              return `<article class="pro-linked-row" data-phase="${esc(statusKey)}">
                <div class="pro-linked-row-head">
                  <strong>${esc(cleanText(row?.topic) || "未命名议题")}</strong>
                  ${statusInfo ? `<span class="pro-chip pro-chip--gold">${esc(statusInfo[0])}</span>` : ""}
                  ${source ? `<span class="pro-linked-meta">${esc(source)}</span>` : ""}
                </div>
                ${cleanText(row?.decision) ? `<p class="pro-prose">${esc(cleanText(row.decision))}</p>` : ""}
                ${cleanText(row?.rationale) ? `<p class="pro-linked-subnote">拍板缘由：${esc(cleanText(row.rationale))}</p>` : ""}
              </article>`;
            }).join("")}
          </div>` : `<p class="quiet pro-card-empty">关联主控尚未记录决策条目，可点击右上角去编辑补充。</p>`}
        </section>`);
      } else if (!linkedId) {
        blocks.push(renderUnadoptedPreviewCard({ saveId, scope: "growth", focusMode }));
      }

      blocks.push(`<section class="pro-card">
        <header class="pro-card-head"><h3>${linkedId ? "关联编辑档案与传承" : "归档与后世传承"}</h3></header>
        <div class="pro-deep-actions">
          ${linkedId ? `<button type="button" class="studio-action studio-action--primary" data-open-linked-protagonist="${esc(linkedId)}" data-open-linked-tab="growth">${proIcon("quill", 15)}<span>打开关联本地编辑主控</span></button>` : ""}
          ${legacy.map(item => `<a class="studio-action" href="/?${esc(query({ dossier: item.dossier_id }))}">${proIcon("external", 14)}<span>查看 ${esc(item.name || "派生角色")}</span></a>`).join("")}
          <a class="studio-action" href="/?${esc(query({ view: "protagonist", section: "era-legacy" }))}">${proIcon("book", 14)}<span>前往后世编年</span></a>
        </div>
      </section>`);

      panel.innerHTML = `<div class="pro-combined-tab">${blocks.join("")}</div>`;
      bindLazyImages(panel);
      bindLinkedAndAdoptActions(panel, { linkedId, saveId, opts });
      scheduleLinkedHydrate(panel, bundle, opts, renderSaveGrowthTab);
    }

    function buildSavePersonaSummaryText(save) {
      const lines = [];
      if (cleanText(save.name)) lines.push(`姓名：${cleanText(save.name)}`);
      const basics = [
        cleanText(save.race) ? `种族：${cleanText(save.race)}` : "",
        cleanText(save.gender) ? `性别：${cleanText(save.gender)}` : "",
        save.age != null && save.age !== "" ? `年龄：${save.age}` : "",
      ].filter(Boolean);
      if (basics.length) lines.push(basics.join("；"));
      const ids = formatListLabels(save.identities);
      if (ids.length || cleanText(save.identity)) lines.push(`身份：${ids.length ? ids.join("、") : cleanText(save.identity)}`);
      const profs = formatListLabels(save.professions);
      if (profs.length) lines.push(`职业：${profs.join("、")}`);
      const appearance = formatRichText(save.appearance);
      if (appearance) lines.push(`外貌：${appearance}`);
      const reputation = formatRichText(save.reputation);
      if (reputation) lines.push(`名望：${reputation}`);
      return lines.join("\n");
    }

    function openSaveExportModal(bundle, trigger, opts = {}) {
      const save = bundle?.tavernSave || {};
      const personaText = buildSavePersonaSummaryText(save);
      const linkedId = cleanText(bundle?.linkedProtagonistId);
      const presetHref = linkedId ? `/api/studio/protagonist/export?${query({ id: linkedId, format: "preset", download: "1" })}` : "";
      openModal({
        title: `导出开局预设 / Persona · ${save.name || "存档主角"}`,
        wide: true,
        trigger,
        bodyHtml: `<div class="pro-modal-form">
          <section class="pro-card">
            <header class="pro-card-head"><h3>酒馆人设（User Persona）结构化摘要</h3>
              <button type="button" class="studio-action pro-compact-btn" data-copy-save-persona>${proIcon("copy", 14)}<span>复制 Persona</span></button>
            </header>
            <pre class="pro-export-wb-pre">${esc(personaText || "该存档暂未提供可导出的人物基础文本。")}</pre>
          </section>
          <section class="pro-card">
            <header class="pro-card-head"><h3>官方开局预设（.preset.json）</h3></header>
            <p class="pro-prose">${linkedId
              ? "此存档已关联本地编辑主控，可直接下载官方开局预设包，或切入本地编辑主控查看完整分条预览。"
              : "酒馆只读存档不直接改写原文件；点击下方「接管为本地编辑主控」后即可一键导出官方 .preset.json 与热挂载世界书。"}</p>
            <div class="pro-deep-actions">
              ${linkedId
                ? `<a class="studio-action studio-action--primary" href="${esc(presetHref)}" download>${proIcon("download", 15)}<span>下载 .preset.json</span></a>
                   <button type="button" class="studio-action" data-export-open-linked>${proIcon("quill", 15)}<span>打开关联本地编辑主控</span></button>`
                : `<button type="button" class="studio-action studio-action--primary" data-export-adopt-save>${proIcon("adopt", 15)}<span>接管为本地编辑主控并导出</span></button>`}
            </div>
          </section>
        </div>`,
        onMount(dialog) {
          dialog.querySelector("[data-copy-save-persona]")?.addEventListener("click", () => {
            copyText(personaText, "酒馆人设文本");
          });
          dialog.querySelector("[data-export-open-linked]")?.addEventListener("click", () => {
            dialog.close();
            opts.onOpenLinked?.(linkedId);
          });
          dialog.querySelector("[data-export-adopt-save]")?.addEventListener("click", async ev => {
            const btn = ev.currentTarget;
            const newId = await adoptTavernSave(cleanText(save.save_id), btn, { onAdopted: opts.onAdopted });
            if (newId && dialog.open) dialog.close();
          });
        },
      });
    }

    return {
      renderTavernSaveDetailPage, openTavernSave: renderTavernSaveDetailPage, refreshTavernSaveDetail,
      adoptTavernSave, resolveInitialSavePortraitIndex, ensureLinkedProtagonist, invalidateLinkedProtagonistCache,
      renderSavePersonaTab, renderSaveCombatTab, renderSaveOpeningTab, renderSaveGrowthTab,
      openSaveExportModal, mountRelations, sourceNote, openingTexts, bindOpeningCopy,
    };
  };
})();
