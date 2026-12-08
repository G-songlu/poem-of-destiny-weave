(function () {
  "use strict";
  const {
    DETAIL_TABS, JOURNAL, CAUSAL_GROUPS, normalizeProtagonistTab, resolveActiveVersion, formatRevisionLabel,
    hasBoardContent, renderHeroBannerCard, renderFocusMicroCard,
    proIcon, formatRichText, formatNumber, formatCompactCurrency, cleanText, asList, formatDate, tierNumber,
    tierLabel, astrolabeSvg, showToast, copyText, bindLazyImages, resolveDetailGallery,
    openLightbox, openModal, confirmDialog, renderStatsCard, renderStatusChip,
    personaSections,
  } = window.MingdingProtagonistParts.core;

  const CAUSAL_KIND_LABEL_MAP = Object.fromEntries(CAUSAL_GROUPS);

  window.MingdingProtagonistParts.details = function ({ container, state, request, signal, esc, query, views }) {
    function resolveInitialPortraitIndex(detail) {
      const rawResolved = detail?.portraitResolved?.activeGalleryIndex;
      const resolvedIdx = rawResolved != null && rawResolved !== "" ? Number(rawResolved) : NaN;
      if (Number.isInteger(resolvedIdx) && resolvedIdx >= 0) return resolvedIdx;
      if (detail?.portraitResolved?.hasPortraitOverride || detail?.portraitResolved?.overridden) {
        const coverIdx = resolveDetailGallery(detail).findIndex(item => item.isCover);
        return coverIdx >= 0 ? coverIdx : 0;
      }
      const rawActive = detail?.protagonist?.portrait?.active_index;
      const activeIdx = rawActive != null && rawActive !== "" ? Number(rawActive) : NaN;
      return Number.isInteger(activeIdx) && activeIdx >= 0 ? activeIdx : 0;
    }

    async function renderDetailPage(protagonistId, sync) {
      if (!sync) container.innerHTML = `<div class="pro-root"><p class="quiet" role="status">正在读取主控档案详情…</p></div>`;
      const detail = await request("protagonist", { params: { id: protagonistId }, signal });
      const selected = state.route.get("binding");
      if (selected && selected !== detail?.growth?.current_save_id &&
          asList(detail?.growth?.bindings).some(row => row.save_id === selected)) {
        detail.growth = (await views.readAction(detail.protagonist, "growth_view", { save_id: selected })).growth;
      }
      if (sync && !sync.canCommit()) return false;
      state.detail = detail;
      state.detailPortraitIndex = resolveInitialPortraitIndex(detail);
      const activeTab = normalizeProtagonistTab(state.route.get("tab"), "persona");
      paintDetail(activeTab);
    }

    async function refreshDetail(protagonistId = state.detail?.protagonist?.protagonist_id) {
      const targetId = cleanText(protagonistId);
      if (!targetId) return;
      state.hubData = null;
      if (typeof state.onReloadActiveDetail === "function") {
        await state.onReloadActiveDetail(targetId);
        return;
      }
      const detail = await request("protagonist", { params: { id: targetId }, signal });
      const selected = state.route.get("binding");
      if (selected && selected !== detail?.growth?.current_save_id &&
          asList(detail?.growth?.bindings).some(row => row.save_id === selected)) {
        detail.growth = (await views.readAction(detail.protagonist, "growth_view", { save_id: selected })).growth;
      }
      const routedId = cleanText(state.route.get("protagonist"));
      if (routedId && routedId !== targetId) return;
      state.detail = detail;
      state.detailPortraitIndex = 0;
      const nextIdx = resolveInitialPortraitIndex(detail);
      const gallery = resolveDetailGallery(detail);
      state.detailPortraitIndex = nextIdx >= 0 && nextIdx < gallery.length ? nextIdx : 0;
      const activeTab = normalizeProtagonistTab(state.route.get("tab"), "persona");
      paintDetail(activeTab);
    }

    async function runAction(payload, successMsg) {
      try {
        const res = await request("protagonist/action", { body: payload, method: "POST", signal });
        if (successMsg) showToast(successMsg, "success");
        const id = state.detail?.protagonist?.protagonist_id;
        if (id && payload.action !== "delete") {
          const selected = state.route.get("binding");
          const hasFullDetail = Boolean(
            res && res.protagonist && res.audit && res.growth
            && res.portraitResolved && res.exportsPreview
          );
          const partialInlineActions = new Set([
            "rumor_set_state", "rumor_upsert", "rumor_delete", "decision_upsert", "decision_delete",
            "discussion_import", "plan_save", "plan_delete", "save_to_opening_archive",
          ]);
          if (hasFullDetail) {
            state.detail = res;
            state.detailPortraitIndex = resolveInitialPortraitIndex(res);
          } else if (state.detail && (res?.protagonist || res?.record) && partialInlineActions.has(payload.action)) {
            state.detail.protagonist = res.protagonist || res.record;
            if (res.growth) state.detail.growth = res.growth;
            if (res.activeSaveExport) state.detail.activeSaveExport = res.activeSaveExport;
            if (res.worldbookEntries && state.detail.exportsPreview) {
              state.detail.exportsPreview.worldbookEntries = res.worldbookEntries;
            }
            if (res.discussion_preview) state.detail.discussion_preview = res.discussion_preview;
          } else {
            state.detail = await request("protagonist", { params: { id }, signal });
            state.detailPortraitIndex = resolveInitialPortraitIndex(state.detail);
          }
          if (res?.growth && (!selected || res.growth.current_save_id === selected || payload.action === "save_bind")) {
            state.detail.growth = res.growth;
          } else if (selected && selected !== state.detail?.growth?.current_save_id &&
              asList(state.detail?.growth?.bindings).some(row => row.save_id === selected)) {
            state.detail.growth = (await views.readAction(state.detail.protagonist, "growth_view", {save_id:selected})).growth;
          }
          if (payload.action === "save_bind") views.updateUrl({protagonist:id, tab:"combat", binding:res.growth?.current_save_id}, true);
          if (typeof state.onActionMutated === "function") {
            state.onActionMutated(state.detail, payload);
          } else {
            const validTab = normalizeProtagonistTab(state.route.get("tab"), "persona");
            paintDetail(validTab);
          }
        }
        return res;
      } catch (err) {
        if (err?.status === 409) {
          showToast("主控档案已有新修订，请刷新后再执行操作。", "error");
        } else {
          showToast(err?.message || "操作未能完成，请重试。", "error");
        }
        throw err;
      }
    }

    function paintDetail(activeTab) {
      state.detailRenderController?.abort();
      state.detailRenderController = new AbortController();

      const detail = state.detail;
      const p = detail?.protagonist;
      if (!p) return;

      StudioPage.title(p.name || "主控档案");
      const tier = tierNumber(p.life_tier);
      const versions = asList(p.versions);
      const auditLevel = cleanText(detail?.audit?.level);
      const causalCount = asList(p.causal_web).length;
      const partnerCount = asList(p.custom_start?.partners).length;
      const id = p.protagonist_id;

      const displayEpithet = /^来自酒馆存档\b/.test(cleanText(p.epithet)) ? "" : cleanText(p.epithet);

      const root = document.createElement("div");
      root.className = "pro-root";
      root.innerHTML = `
        <header class="pro-detail-header" ${tier ? `data-life-tier="${tier}" data-tier="${tier}"` : ""}>
          <div class="pro-detail-header-top">
            <button type="button" class="sheet-return" data-back-hub>
              <span class="sheet-return-arrow" aria-hidden="true">←</span>
              <span class="sheet-return-label">主控档案</span>
            </button>

            <div class="pro-detail-title-group">
              <div class="pro-detail-kicker">
                ${tier ? `<span class="pro-chip pro-chip--gold">${esc(tierLabel(tier))}</span>` : ""}
                ${p.custom_start?.level != null && p.custom_start?.level !== "" ? `<span class="pro-chip">Lv.${esc(p.custom_start.level)}</span>` : ""}
                ${renderStatusChip(p.status, esc)}
                <span class="pro-version-anchor">
                  <button type="button" class="pro-version-btn" data-toggle-versions aria-haspopup="dialog">
                    ${esc(formatRevisionLabel(p))} ▾
                  </button>
                </span>
              </div>
              <div class="pro-detail-title-line">
                <h1>${esc(p.name || "未命名主控")}</h1>
                ${displayEpithet ? `<span class="pro-detail-epithet">${esc(displayEpithet)}</span>` : ""}
              </div>
            </div>
          </div>

          <div class="pro-export-bar">
            <span data-exemption-slot></span>
            ${views.deepButton("optimization-wizard", "主控优化向导", "compass")}
            ${views.deepButton("export-open", "导出到酒馆", "download")}
            ${views.deepButton("legacy-open", "功成归档 / 派生角色档案", "sparkle")}
            <button type="button" class="studio-action studio-action--danger" data-delete-protagonist>${proIcon("trash", 15)}<span>删除主控档案</span></button>
          </div>
        </header>

        <div class="pro-detail-tabs-wrap">
          <div class="pro-tablist pro-detail-tabs" role="tablist" aria-label="主控档案详卡分区">
            ${DETAIL_TABS.map(([tabId, label]) => {
              const badge = tabId === "opening" && (causalCount + partnerCount)
                ? `<span class="pro-tab-count">${causalCount + partnerCount}</span>`
                : "";
              return `<button type="button" class="pro-tab" role="tab" id="pro-tab-${tabId}" aria-controls="pro-detail-panel"
                data-detail-tab="${tabId}" aria-selected="${activeTab === tabId}">${esc(label)}${badge}</button>`;
            }).join("")}
          </div>
        </div>

        <section id="pro-detail-panel" class="pro-tabpanel" role="tabpanel" aria-labelledby="pro-tab-${activeTab}"></section>
      `;

      container.replaceChildren(root);
      StudioPreferences.mount(root.querySelector("[data-exemption-slot]"), {projectId:id, projectName:p.name});

      /* 顶栏返回胶囊 */
      root.querySelector("[data-legacy-open]").addEventListener("click", e => views.openLegacy(p, e.currentTarget, detail.growth?.current_save_id));
      root.querySelector("[data-back-hub]")?.addEventListener("click", () => {
        views.updateUrl({}, false);
        views.renderHubPage().catch(err => views.renderError(err));
      });

      root.querySelector("[data-optimization-wizard]").onclick = event => views.openWizard(
        [p], asList(detail.growth?.available_saves), event.currentTarget, {id, saveId: detail.growth?.current_save_id});
      root.querySelector("[data-export-open]").onclick = event => openExport(detail, event.currentTarget);

      const deleteProBtn = root.querySelector("[data-delete-protagonist]");
      deleteProBtn?.addEventListener("click", () => {
        deleteProtagonistFlow(detail, deleteProBtn, async () => {
          views.updateUrl({}, true);
          await views.renderHubPage();
        });
      });

      const verBtn = root.querySelector("[data-toggle-versions]");
      verBtn?.addEventListener("click", () => openVersionHistoryModal(detail, verBtn));

      /* 严格互斥 4 Tab 切换 */
      const tablist = root.querySelector(".pro-detail-tabs");
      views.bindTablistKeyboard(tablist);
      for (const tab of tablist.querySelectorAll("[data-detail-tab]")) {
        tab.addEventListener("click", () => {
          const nextTab = tab.dataset.detailTab;
          if (nextTab === activeTab) return;
          views.updateUrl({ protagonist: id, tab: nextTab, binding: state.route.get("binding") }, true);
          paintDetail(nextTab);
          container.querySelector(`[data-detail-tab="${nextTab}"]`)?.focus({ preventScroll: true });
        });
      }

      /* 只渲染当前激活 Tab 的唯一面板 DOM */
      const panel = root.querySelector("#pro-detail-panel");
      const tabOpts = { signal: state.detailRenderController.signal, inSheet: false, focusMode: false };
      if (activeTab === "persona") renderPersonaTab(panel, detail, tabOpts);
      else if (activeTab === "combat") renderCombatTab(panel, detail, tabOpts);
      else if (activeTab === "opening") renderOpeningAndCausalTab(panel, detail, tabOpts);
      else renderGrowthAndArchiveTab(panel, detail, tabOpts);
      window.StudioControls?.enhanceSelects(root);
    }

    async function deleteProtagonistFlow(detail, triggerBtn, onDeleted) {
      const p = detail?.protagonist;
      if (!p) return false;
      const id = p.protagonist_id;
      const ok = await confirmDialog({
        title: "删除主控档案？",
        message: `确定永久删除「${p.name || "该主控"}」的本地编辑稿及所有历史修订？此操作无法撤销（不会修改或删除酒馆原始存档）。`,
        confirmLabel: "确认删除",
        danger: true,
        trigger: triggerBtn,
      });
      if (!ok) return false;
      if (triggerBtn) triggerBtn.disabled = true;
      try {
        await request("protagonist/action", {
          method: "POST",
          signal,
          body: { action: "delete", protagonistId: id, expectedRevision: p.revision },
        });
        showToast(`已删除主控档案「${p.name || id}」。`, "success");
        state.detail = null;
        state.hubData = null;
        if (typeof onDeleted === "function") await onDeleted();
        return true;
      } catch (err) {
        if (triggerBtn && triggerBtn.isConnected) triggerBtn.disabled = false;
        showToast(err?.message || "删除主控档案失败，请重试。", "error");
        return false;
      }
    }

    function openVersionHistoryModal(detail, trigger) {
      const p = detail?.protagonist;
      if (!p) return;
      const id = p.protagonist_id;
      const versions = asList(p.versions);
      const activeVer = resolveActiveVersion(p);
      const activeVersionId = cleanText(p.active_version_id || p.activeVersionId || activeVer?.version_id);

      const formatVer = (ver, idx) => {
        const rev = Number(ver?.revision);
        if (Number.isInteger(rev) && rev >= 1) return `修订 #${rev}`;
        const raw = cleanText(ver?.version_label);
        const m = raw.match(/v\d+\.(\d+)/i);
        if (m) return `修订 #${Number(m[1]) || (idx + 1)}`;
        return raw || `修订 #${idx + 1}`;
      };

      const nodes = versions.map((ver, idx) => {
        const vid = cleanText(ver?.version_id) || `ver_${idx + 1}`;
        const explicitParent = cleanText(ver?.parent_version_id || ver?.parentVersionId);
        const inferredParent = idx > 0 ? cleanText(versions[idx - 1]?.version_id) : "";
        return {
          ver,
          origIdx: idx,
          versionId: vid,
          parentId: explicitParent || inferredParent,
          label: formatVer(ver, idx),
          createdAt: ver?.created_at || ver?.saved_at || "",
          reason: cleanText(ver?.reason || ver?.summary),
          isActive: Boolean(activeVersionId ? vid === activeVersionId : ver === activeVer),
        };
      });

      const nodeById = new Map(nodes.map(node => [node.versionId, node]));
      const childCountMap = new Map();
      for (const node of nodes) {
        if (node.parentId && nodeById.has(node.parentId)) {
          childCountMap.set(node.parentId, (childCountMap.get(node.parentId) || 0) + 1);
        }
      }
      for (const node of nodes) {
        const parent = node.parentId ? nodeById.get(node.parentId) : null;
        node.parentLabel = parent ? parent.label : "";
        node.isBranch = Boolean(parent && (childCountMap.get(node.parentId) || 0) > 1);
      }

      const displayNodes = [...nodes].reverse();
      let selectedId = (activeVersionId && nodeById.has(activeVersionId))
        ? activeVersionId
        : (displayNodes[0]?.versionId || "");
      let previewTab = "persona";
      const snapshotCache = new Map();

      const PREVIEW_TABS = [
        ["persona", "人设与身份"],
        ["combat", "战斗构筑"],
        ["opening", "开场白与因果"],
        ["journal", "风闻与决策"],
      ];

      function renderSnapshotSectionHtml(snapshot, tab) {
        if (!snapshot || typeof snapshot !== "object") {
          return `<p class="quiet">该版本暂未包含可预览的快照内容。</p>`;
        }
        const snapPersona = snapshot.persona && typeof snapshot.persona === "object" ? snapshot.persona : {};
        const snapOpening = snapshot.opening && typeof snapshot.opening === "object" ? snapshot.opening : {};
        const snapStart = snapshot.custom_start && typeof snapshot.custom_start === "object" ? snapshot.custom_start : {};
        const snapBoardPlan = asList(snapshot.board?.plans)[0] || {};
        const snapIdentity = snapshot.identity && typeof snapshot.identity === "object" ? snapshot.identity : {};

        if (tab === "persona") {
          const snapTier = tierNumber(snapshot.life_tier ?? snapIdentity.life_tier ?? snapBoardPlan.lifeTier);
          const snapLevel = snapStart.level ?? snapIdentity.level ?? snapBoardPlan.level;
          const race = cleanText(snapPersona.race || snapStart.race || snapIdentity.race);
          const genderAge = [cleanText(snapPersona.gender || snapIdentity.gender), cleanText(snapPersona.age || snapIdentity.age)].filter(Boolean).join(" · ");
          const visibleIds = asList(snapPersona.visible_identities || snapIdentity.visible_identities).map(cleanText).filter(Boolean);
          const hiddenIds = asList(snapPersona.hidden_identities || snapIdentity.hidden_identities).map(cleanText).filter(Boolean);
          const careers = asList(snapPersona.careers || snapIdentity.careers).map(cleanText).filter(Boolean);
          const basics = [
            snapTier ? tierLabel(snapTier) : "",
            snapLevel != null && snapLevel !== "" ? `Lv.${snapLevel}` : "",
            race ? `种族：${race}` : "",
            genderAge,
            visibleIds.length ? `身份：${visibleIds.join(" / ")}` : "",
            careers.length ? `职业：${careers.join(" / ")}` : "",
            hiddenIds.length ? `隐性身份：${hiddenIds.join(" / ")}` : "",
          ].filter(Boolean);

          const personalityFields = personaSections.personality[1]
            .filter(([, , type]) => type !== "list")
            .map(([key, label]) => [label, formatRichText(snapPersona[key])])
            .filter(([, val]) => Boolean(val));
          const anchors = asList(snapPersona.continue_anchors)
            .map(item => typeof item === "string" ? cleanText(item) : cleanText(item?.text || item?.title))
            .filter(Boolean);
          const boundaries = asList(snapPersona.forbidden_ooc)
            .map(item => typeof item === "string" ? cleanText(item) : cleanText(item?.text || item?.title))
            .filter(Boolean);
          const appearance = formatRichText(snapPersona.appearance);
          const attire = formatRichText(snapPersona.attire);
          const reputation = formatRichText(snapPersona.reputation);
          const importantDates = formatRichText(snapPersona.important_dates);

          return `<div class="pro-snap-blocks">
            <section class="pro-snap-block">
              <h4>${esc(cleanText(snapshot.name || p.name || "未命名主控"))}${cleanText(snapshot.epithet) ? ` · ${esc(cleanText(snapshot.epithet))}` : ""}</h4>
              ${basics.length ? `<p class="pro-snap-meta">${esc(basics.join(" · "))}</p>` : ""}
            </section>
            ${(appearance || attire) ? `<section class="pro-snap-block">
              <h5>外貌与常服</h5>
              ${appearance ? `<p class="pro-prose">${esc(appearance)}</p>` : ""}
              ${attire ? `<p class="pro-prose"><strong>常服与细节：</strong>${esc(attire)}</p>` : ""}
            </section>` : ""}
            ${(reputation || importantDates) ? `<section class="pro-snap-block">
              <h5>名望与重要纪事</h5>
              ${reputation ? `<p class="pro-prose">${esc(reputation)}</p>` : ""}
              ${importantDates ? `<p class="pro-prose"><strong>重要纪事：</strong>${esc(importantDates)}</p>` : ""}
            </section>` : ""}
            ${(personalityFields.length || anchors.length) ? `<section class="pro-snap-block">
              <h5>性格与演绎习惯</h5>
              ${personalityFields.map(([label, val]) => `<p class="pro-prose"><strong>${esc(label)}：</strong>${esc(val)}</p>`).join("")}
              ${anchors.length ? `<ul class="pro-snap-list">${anchors.map(line => `<li>${esc(line)}</li>`).join("")}</ul>` : ""}
            </section>` : ""}
            ${boundaries.length ? `<section class="pro-snap-block">
              <h5>扮演边界与防 OOC 约定</h5>
              <ul class="pro-snap-list">${boundaries.map(line => `<li>${esc(line)}</li>`).join("")}</ul>
            </section>` : ""}
          </div>`;
        }

        if (tab === "combat") {
          let attrsObj = snapBoardPlan.attributes || snapStart.attributes || snapshot.attributes || {};
          if (!Object.entries(attrsObj).some(([, val]) => val != null && val !== "")) {
            const bases = snapStart.base_points || snapStart.basePoints || {};
            const points = snapStart.attribute_points || snapStart.attributePoints || {};
            const computed = {};
            for (const key of ["力量", "敏捷", "体质", "智力", "精神"]) {
              if (bases[key] != null || points[key] != null) {
                computed[key] = (Number(bases[key]) || 0) + (Number(points[key]) || 0);
              }
            }
            attrsObj = computed;
          }
          const attrPairs = Object.entries(attrsObj).filter(([, val]) => val != null && val !== "");
          const resObj = snapBoardPlan.resources || snapStart.resources || {};
          const resPairs = Object.entries(resObj)
            .map(([k, v]) => [k.toUpperCase(), typeof v === "object" && v ? `${v.current ?? v.value ?? ""}/${v.max ?? v.total ?? ""}` : cleanText(v)])
            .filter(([, v]) => Boolean(v && v !== "/"));
          const fp = snapStart.destiny_points ?? snapBoardPlan.destiny_points;
          const money = snapStart.money ?? snapBoardPlan.money;
          const skills = asList(snapBoardPlan.skills ?? snapStart.skills ?? snapshot.skills);
          const equipments = asList(snapBoardPlan.equipment ?? snapStart.equipments ?? snapStart.equipment ?? snapshot.equipments);
          const items = asList(snapBoardPlan.items ?? snapStart.items ?? snapshot.items);
          const assets = asList(snapBoardPlan.assets ?? snapStart.assets ?? snapshot.assets);
          const ascensions = asList(snapBoardPlan.ascensions ?? snapStart.ascensions ?? snapshot.ascensions);

          const renderCompactItems = (title, list) => {
            if (!list.length) return "";
            return `<section class="pro-snap-block">
              <h5>${esc(title)}（${list.length}）</h5>
              <ul class="pro-snap-list">${list.map(row => {
                if (typeof row === "string") return `<li>${esc(row)}</li>`;
                const name = cleanText(row?.name || row?.title || "未命名项");
                const desc = cleanText(row?.summary || row?.effect || row?.description || row?.text || "");
                return `<li><strong>${esc(name)}</strong>${desc ? ` — ${esc(desc.slice(0, 140))}${desc.length > 140 ? "…" : ""}` : ""}</li>`;
              }).join("")}</ul>
            </section>`;
          };

          const hasAny = attrPairs.length || resPairs.length || fp != null || money != null
            || skills.length || equipments.length || items.length || assets.length || ascensions.length;
          if (!hasAny) return `<p class="quiet">该版本快照未记录战斗构筑数据。</p>`;

          return `<div class="pro-snap-blocks">
            ${(attrPairs.length || resPairs.length || fp != null || money != null) ? `<section class="pro-snap-block">
              <h5>面板与资源</h5>
              ${attrPairs.length ? `<p class="pro-snap-meta">${esc(attrPairs.map(([k, v]) => `${k} ${v}`).join(" · "))}</p>` : ""}
              ${(resPairs.length || fp != null || money != null) ? `<p class="pro-snap-meta">${esc([
                ...resPairs.map(([k, v]) => `${k} ${v}`),
                fp != null && fp !== "" ? `FP ${formatNumber(fp)}` : "",
                money != null && money !== "" ? `资金 ${formatCompactCurrency(money)}` : "",
              ].filter(Boolean).join(" · "))}</p>` : ""}
            </section>` : ""}
            ${renderCompactItems("技能", skills)}
            ${renderCompactItems("装备", equipments)}
            ${renderCompactItems("道具", items)}
            ${renderCompactItems("资产", assets)}
            ${renderCompactItems("登神长阶", ascensions)}
          </div>`;
        }

        if (tab === "opening") {
          const prompt = cleanText(snapOpening.greeting_text || snapOpening.prompt || snapOpening.context);
          const firstReply = cleanText(snapOpening.first_ai_reply || snapOpening.first_reply || snapOpening.greeting);
          const beats = asList(snapOpening.arc_beats);
          const partners = asList(snapshot.partners ?? snapStart.partners);
          const causal = asList(snapshot.causal_web);
          if (!prompt && !firstReply && !beats.length && !partners.length && !causal.length) {
            return `<p class="quiet">该版本快照未记录开场白、同行伙伴或来路因果。</p>`;
          }
          return `<div class="pro-snap-blocks">
            ${prompt ? `<section class="pro-snap-block"><h5>自定义开局设定</h5><div class="pro-snap-pre">${esc(prompt)}</div></section>` : ""}
            ${firstReply ? `<section class="pro-snap-block"><h5>第一轮开场剧情</h5><div class="pro-snap-pre">${esc(firstReply)}</div></section>` : ""}
            ${beats.length ? `<section class="pro-snap-block"><h5>开局主线阶段（${beats.length}）</h5>
              <ul class="pro-snap-list">${beats.map((b, i) => `<li><strong>${esc(cleanText(b?.stage) || `阶段 ${i + 1}`)} · ${esc(cleanText(b?.title) || "未命名")}</strong>${cleanText(b?.goal) ? ` — ${esc(cleanText(b.goal))}` : ""}</li>`).join("")}</ul></section>` : ""}
            ${partners.length ? `<section class="pro-snap-block"><h5>同行伙伴（${partners.length}）</h5>
              <ul class="pro-snap-list">${partners.map(item => {
                const name = cleanText(item?.name || item?.title || (typeof item === "string" ? item : "")) || "未命名伙伴";
                const rel = cleanText(item?.opening_relation || item?.relation || item?.role);
                const note = formatRichText(item?.note || item?.summary);
                return `<li><strong>${esc(name)}</strong>${rel ? `（${esc(rel)}）` : ""}${note ? ` — ${esc(note)}` : ""}</li>`;
              }).join("")}</ul></section>` : ""}
            ${causal.length ? `<section class="pro-snap-block"><h5>关键物与设定来路因果（${causal.length}）</h5>
              <ul class="pro-snap-list">${causal.map(item => {
                const kind = CAUSAL_KIND_LABEL_MAP[cleanText(item?.item_kind || item?.kind || item?.category).toLowerCase()] || "来路";
                const title = cleanText(item?.item_name || item?.target || item?.name || item?.title) || "关键设定";
                const origin = formatRichText(item?.origin_cause || item?.origin || item?.source || item?.reason || item?.summary);
                return `<li><strong>[${esc(kind)}] ${esc(title)}</strong>${origin ? ` — ${esc(origin)}` : ""}</li>`;
              }).join("")}</ul></section>` : ""}
          </div>`;
        }

        const rumors = asList(snapshot.rumors ?? snapshot.rumor_pool);
        const decisions = asList(snapshot.decisions ?? snapshot.decision_ledger);
        if (!rumors.length && !decisions.length) {
          return `<p class="quiet">该版本快照未记录慢燃风闻池或决策台账。</p>`;
        }
        return `<div class="pro-snap-blocks">
          ${rumors.length ? `<section class="pro-snap-block"><h5>慢燃风闻池（${rumors.length}）</h5>
            <ul class="pro-snap-list">${rumors.map(r => {
              const st = JOURNAL.rumor.states[cleanText(r?.state)]?.[0] || cleanText(r?.state);
              return `<li><strong>${esc(cleanText(r?.title) || "未命名风闻")}</strong>${st ? ` · [${esc(st)}]` : ""}${cleanText(r?.summary) ? ` — ${esc(cleanText(r.summary))}` : ""}</li>`;
            }).join("")}</ul></section>` : ""}
          ${decisions.length ? `<section class="pro-snap-block"><h5>决策防遗忘台账（${decisions.length}）</h5>
            <ul class="pro-snap-list">${decisions.map(d => {
              const st = JOURNAL.decision.states[cleanText(d?.status)]?.[0] || cleanText(d?.status);
              return `<li><strong>${esc(cleanText(d?.topic) || "未命名议题")}</strong>${st ? ` · [${esc(st)}]` : ""}${cleanText(d?.decision) ? ` — ${esc(cleanText(d.decision))}` : ""}</li>`;
            }).join("")}</ul></section>` : ""}
        </div>`;
      }

      openModal({
        title: `修订演化与只读快照 · ${p.name || "主控"}`,
        wide: true,
        trigger,
        bodyHtml: `<p class="pro-callout-desc">点击左侧任意演化节点即可原地只读查看该版本快照；切回此版（切换当前生效指针，不新增假版本号，后续枝梢完整保留随时可切回）。</p>
          <div class="pro-version-workbench" data-version-workbench>
            <aside class="pro-version-tree-col" aria-label="演化节点列表">
              ${displayNodes.length ? `<ul class="pro-version-list">${displayNodes.map(node => `
                <li class="pro-version-item${node.isActive ? " is-active" : ""}${node.isBranch ? " is-branch" : ""}" data-version-row="${esc(node.versionId)}">
                  <button type="button" class="pro-version-node-btn" data-version-select="${esc(node.versionId)}" aria-current="${node.versionId === selectedId ? "true" : "false"}">
                    <div class="pro-version-item-top">
                      <strong>${esc(node.label)}</strong>
                      ${node.isActive ? '<span class="pro-chip pro-chip--gold">当前生效</span>' : ""}
                    </div>
                    ${node.parentLabel ? `<span class="pro-version-lineage">承自 ${esc(node.parentLabel)}${node.isBranch ? " · 分叉枝" : ""}</span>` : `<span class="pro-version-lineage">初始起点</span>`}
                    ${node.reason ? `<p class="pro-version-item-note">${esc(node.reason)}</p>` : ""}
                    ${node.createdAt ? `<time class="pro-version-item-time">${esc(formatDate(node.createdAt))}</time>` : ""}
                  </button>
                </li>`).join("")}</ul>` : `<p class="quiet">尚无历史修订节点。</p>`}
            </aside>
            <section class="pro-version-preview-col" data-version-preview aria-live="polite">
              <div class="pro-version-preview-head" data-version-preview-head></div>
              <div class="pro-tablist pro-version-preview-tabs" role="tablist" aria-label="快照只读分区">
                ${PREVIEW_TABS.map(([tabId, label]) => `
                  <button type="button" class="pro-tab" role="tab" data-snap-tab="${tabId}" aria-selected="${previewTab === tabId}">${esc(label)}</button>
                `).join("")}
              </div>
              <div class="pro-version-preview-body" data-version-preview-body>
                <p class="quiet">请选择左侧演化节点查看只读快照。</p>
              </div>
            </section>
          </div>`,
        onMount(dialog) {
          const headEl = dialog.querySelector("[data-version-preview-head]");
          const bodyEl = dialog.querySelector("[data-version-preview-body]");
          let reqSeq = 0;

          function syncSelectionUi() {
            dialog.querySelectorAll("[data-version-select]").forEach(btn => {
              const active = btn.dataset.versionSelect === selectedId;
              btn.setAttribute("aria-current", active ? "true" : "false");
              btn.closest(".pro-version-item")?.classList.toggle("is-selected", active);
            });
            dialog.querySelectorAll("[data-snap-tab]").forEach(btn => {
              btn.setAttribute("aria-selected", String(btn.dataset.snapTab === previewTab));
            });
          }

          function paintPreviewHead(node) {
            if (!headEl) return;
            if (!node) {
              headEl.innerHTML = "";
              return;
            }
            headEl.innerHTML = `<div class="pro-version-preview-meta">
              <div class="pro-version-preview-title">
                <h3>${esc(node.label)}</h3>
                <span class="pro-chip${node.isActive ? " pro-chip--gold" : ""}">${node.isActive ? "当前生效指针" : "只读快照"}</span>
              </div>
              ${node.reason ? `<p class="pro-version-item-note">${esc(node.reason)}</p>` : ""}
            </div>
            <div class="pro-version-actions">
              ${node.isActive ? "" : `
                <button type="button" class="studio-action studio-action--primary pro-compact-btn" data-rollback-version="${esc(node.versionId)}">切回此版</button>
                <button type="button" class="studio-action pro-compact-btn" data-delete-version="${esc(node.versionId)}">删除留档</button>
              `}
            </div>`;
          }

          async function loadAndPaintSnapshot(vid) {
            selectedId = vid;
            syncSelectionUi();
            const node = nodeById.get(vid);
            paintPreviewHead(node);
            if (!node || !bodyEl) return;
            if (snapshotCache.has(vid)) {
              bodyEl.innerHTML = renderSnapshotSectionHtml(snapshotCache.get(vid), previewTab);
              return;
            }
            const ticket = ++reqSeq;
            bodyEl.innerHTML = `<p class="quiet" role="status">正在读取 ${esc(node.label)} 只读快照…</p>`;
            try {
              const res = await request("protagonist/action", {
                method: "POST",
                signal,
                body: { action: "version_snapshot", protagonistId: id, versionId: vid },
              });
              if (ticket !== reqSeq || !dialog.isConnected) return;
              const snap = res?.snapshot || res?.version?.snapshot || node.ver?.snapshot || null;
              snapshotCache.set(vid, snap);
              bodyEl.innerHTML = renderSnapshotSectionHtml(snap, previewTab);
            } catch (err) {
              if (ticket !== reqSeq || !dialog.isConnected) return;
              if (node.ver?.snapshot) {
                snapshotCache.set(vid, node.ver.snapshot);
                bodyEl.innerHTML = renderSnapshotSectionHtml(node.ver.snapshot, previewTab);
              } else {
                bodyEl.innerHTML = `<p class="error" role="alert">${esc(err?.message || "读取该版本快照失败，请稍后重试。")}</p>`;
              }
            }
          }

          dialog.addEventListener("click", async event => {
            const selectBtn = event.target.closest("[data-version-select]");
            if (selectBtn) {
              const nextVid = cleanText(selectBtn.dataset.versionSelect);
              if (nextVid) loadAndPaintSnapshot(nextVid);
              return;
            }
            const tabBtn = event.target.closest("[data-snap-tab]");
            if (tabBtn) {
              const nextTab = cleanText(tabBtn.dataset.snapTab);
              if (nextTab && nextTab !== previewTab) {
                previewTab = nextTab;
                syncSelectionUi();
                if (selectedId && snapshotCache.has(selectedId) && bodyEl) {
                  bodyEl.innerHTML = renderSnapshotSectionHtml(snapshotCache.get(selectedId), previewTab);
                }
              }
              return;
            }
            const btn = event.target.closest("[data-delete-version],[data-rollback-version]");
            if (!btn) return;
            const remove = btn.hasAttribute("data-delete-version");
            const targetVid = remove ? btn.dataset.deleteVersion : btn.dataset.rollbackVersion;
            const ok = await confirmDialog({
              title: remove ? "删除这份留档？" : "切回此版？",
              message: remove
                ? "删除后无法恢复这份历史留档，当前生效版本可继续使用。"
                : "切回此版（切换当前生效指针，不新增假版本号，后续枝梢完整保留随时可切回）。",
              confirmLabel: remove ? "删除留档" : "切回此版",
              danger: remove,
              trigger: btn,
            });
            if (!ok) return;
            btn.disabled = true;
            try {
              await runAction(
                {
                  action: remove ? "delete_version" : "rollback",
                  protagonistId: id,
                  ...(remove ? { version_id: targetVid } : { versionId: targetVid }),
                  expectedRevision: p.revision,
                },
                remove
                  ? "已删除留档。"
                  : "已切回此版（切换当前生效指针，后续枝梢完整保留随时可切回）。"
              );
              dialog.close();
            } catch {
              if (btn.isConnected) btn.disabled = false;
            }
          });

          if (selectedId) {
            loadAndPaintSnapshot(selectedId);
          }
        },
      });
    }

    function openExport(detail, trigger) {
      const id = detail.protagonist.protagonist_id;
      let pack = detail.activeSaveExport || {};
      const bindings = asList(detail.growth?.bindings);
      const currentId = detail.growth?.current_save_id || "";
      const defaultSteps = [
        "复制最新酒馆人设，在当前聊天使用的 User Persona 人设框中粘贴并保存。",
        "已有聊天世界书时，把下载的新条目并入原书；若尚未绑定世界书，导入下载的世界书并挂入当前聊天，下一楼生效。",
      ];
      const stepItems = steps => steps.map(step => `<li>${esc(step)}</li>`).join("");
      function download(format, label) {
        const href = "/api/studio/protagonist/export?" + query({id, format, download:"1"});
        return `<a class="studio-action" href="${esc(href)}" download data-export-download="${format}">${proIcon("download", 15)}${esc(label)}</a>`;
      }
      function renderWorldbookPreviewAccordion(entries, scopeKey) {
        const list = asList(entries);
        if (!list.length) {
          return `<p class="quiet pro-export-wb-empty">暂无可预览的世界书条目。</p>`;
        }
        return `<details class="pro-export-wb-accordion" data-export-wb-accordion="${esc(scopeKey)}">
          <summary>预览世界书分条内容（${list.length} 条）</summary>
          <div class="pro-export-wb-list">
            ${list.map((entry, idx) => `<article class="pro-export-wb-item">
              <div class="pro-export-wb-head">
                <span class="pro-export-wb-lamp ${entry.constant ? "is-blue" : "is-green"}" title="${entry.constant ? "蓝灯 · 始终激活" : "绿灯 · 关键词触发"}">${entry.constant ? "蓝灯 · 常驻" : "绿灯 · 触发"}</span>
                <span class="pro-export-wb-order">顺序 ${esc(entry.order ?? 0)}</span>
                <strong class="pro-export-wb-title">${esc(entry.comment || "未命名条目")}</strong>
                <button type="button" class="studio-action pro-export-wb-copy" data-wb-copy="${esc(scopeKey)}:${idx}">复制干净正文</button>
              </div>
              <details class="pro-export-wb-body">
                <summary>展开正文预览</summary>
                <pre class="pro-export-wb-pre">${esc(entry.content || "")}</pre>
              </details>
            </article>`).join("")}
          </div>
        </details>`;
      }
      const presetWarnings = asList(detail.exportsPreview?.presetWarnings).filter(w => w && (w.title || w.detail));
      const presetWarningsHtml = presetWarnings.length
        ? `<div class="pro-export-warnings" role="note" aria-label="开局预设导出提醒">${presetWarnings.map(w => `
            <div class="pro-export-warning" data-level="${esc(w.level || "yellow")}" data-code="${esc(w.code || "")}">
              <strong>${esc(w.title || "导出提醒")}</strong>
              ${w.detail ? `<p>${esc(w.detail)}</p>` : ""}
            </div>`).join("")}</div>`
        : "";
      openModal({title:"导出到酒馆", wide:true, trigger,
        bodyHtml:`<div class="pro-export-paths"><section class="pro-export-path pro-export-current">
          <h3>${proIcon("compass")}优化正在玩的存档</h3><p class="pro-export-caption">当前局热挂载强化 · 无需重开</p>
          ${bindings.length > 1 ? `<label class="pro-deep-field"><span>强化哪个存档</span><select data-export-save>${bindings.map(row =>
            `<option value="${esc(row.save_id)}" ${row.save_id === currentId ? "selected" : ""}>${esc([row.name,row.chat_file || row.save_id].filter(Boolean).join(" · "))}</option>`).join("")}</select></label>` : ""}
          <small data-export-target></small>
          <ol data-export-steps>${stepItems(defaultSteps)}</ol>
          <div class="pro-path-actions">${views.deepButton("copy-persona","复制最新酒馆人设","copy","active")}${download("active_save_worldbook","下载当前局热挂载世界书 .json")}</div>
          <div data-export-preview></div>
          </section><section class="pro-export-path"><h3>${proIcon("book")}用于开启新存档</h3><p class="pro-export-caption">开局完整包</p>
          ${presetWarningsHtml}
          ${StudioPrompt.installSteps("preset")}
          <div class="pro-path-actions">${download("preset","官方开局预设 .preset.json")}${download("worldbook","完整开局世界书 .json")}
          ${views.deepButton("copy-persona","复制开局酒馆人设","copy","new")}</div>
          <div data-export-new-preview></div></section></div>`,
        onMount(dialog) {
          const choose = dialog.querySelector("[data-export-save]");
          const link = dialog.querySelector('[data-export-download="active_save_worldbook"]');
          const activeCopy = dialog.querySelector('[data-copy-persona="active"]');
          const preview = dialog.querySelector("[data-export-preview]");
          const newPreview = dialog.querySelector("[data-export-new-preview]");
          const caption = dialog.querySelector("[data-export-target]");
          const wbBuckets = {
            active: [],
            new: asList(detail.exportsPreview?.worldbookEntries),
          };
          if (newPreview) {
            newPreview.innerHTML = renderWorldbookPreviewAccordion(wbBuckets.new, "new");
          }
          dialog.addEventListener("click", event => {
            const copyBtn = event.target.closest("[data-wb-copy]");
            if (!copyBtn) return;
            event.preventDefault();
            event.stopPropagation();
            const [scopeKey, rawIdx] = String(copyBtn.dataset.wbCopy || "").split(":");
            const entry = asList(wbBuckets[scopeKey])[Number(rawIdx)];
            if (!entry) return;
            copyText(entry.content, entry.comment || "世界书条目正文");
          });
          let seq = 0;
          async function refresh() {
            const saveId = choose?.value || currentId;
            const token = ++seq;
            const suffix = saveId ? ":" + saveId : "";
            link.href = "/api/studio/protagonist/export?" + query({id, format:"active_save_worldbook" + suffix, download:"1"});
            if (!pack.persona || (pack.active_save_worldbook?.save_id || "") !== saveId) {
              caption.textContent = "正在读取这局的条目…";
              activeCopy.disabled = true;
              wbBuckets.active = [];
              preview.replaceChildren();
              try {
                const res = await request("protagonist/export", {params:{id, format:"active_save_pack" + suffix, download:"0"}, signal});
                if (token !== seq || !dialog.isConnected) return;
                pack = res.data;
              } catch (err) {
                if (token === seq) caption.textContent = err.message || "读取存档失败，请重试。";
                return;
              }
            }
            const book = pack.active_save_worldbook || {};
            const entries = asList(book.entries_preview);
            const steps = asList(pack.steps);
            dialog.querySelector("[data-export-steps]").innerHTML = stepItems(steps.length ? steps : defaultSteps);
            caption.textContent = !choose && book.save_label ? "适用存档 · " + book.save_label : "";
            activeCopy.disabled = !pack.persona;
            wbBuckets.active = entries;
            preview.innerHTML = renderWorldbookPreviewAccordion(entries, "active");
          }
          choose?.addEventListener("change", refresh);
          refresh();
          dialog.querySelectorAll("[data-copy-persona]").forEach(btn => btn.onclick = async () => {
            const active = btn.dataset.copyPersona === "active";
            let value = active ? pack.persona : detail.exportsPreview?.personaText;
            try {
              if (!value) {
                const res = await request("protagonist/export", {params:{id, format:active ? "active_save_pack" : "persona", download:"0"}, signal});
                value = active ? res?.data?.persona : res?.content;
              }
              await copyText(value, "酒馆人设文本");
            } catch (err) { showToast(err.message || "获取酒馆人设文本失败。", "error"); }
          });
        },
      });
    }

    /* ---------------- Tab 1：主角档案与演绎 ---------------- */
    function editButton(key) {
      return `<button class="studio-action pro-edit-trigger" type="button" data-edit-persona="${key}"
        aria-label="编辑${personaSections[key][0]}">${proIcon("quill", 13)}编辑</button>`;
    }

    function editPersona(p, key, trigger) {
      const [title, fields] = personaSections[key];
      const sources = p.persona || {};
      const separateRows = key === "boundaries";
      const rowLabel = "约定";
      let revision = p.revision, changed = false, timer, pending, error;
      const initial = (value, type) => type === "list"
        ? (separateRows ? asList(value).map(formatRichText) : asList(value).map(formatRichText).join("\n")) : formatRichText(value);
      let saved = Object.fromEntries(fields.map(([field, , type]) => [field, initial(sources[field], type)]));
      function values(dialog) {
        const inputs = [...dialog.querySelectorAll("[data-persona-field]")];
        if (separateRows) return {[fields[0][0]]: inputs.map(input =>
          (input.value === input.defaultValue ? input.dataset.originalText : input.value).trim()).filter(Boolean)};
        return Object.fromEntries(inputs.map(input => [input.dataset.personaField, input.value]));
      }
      async function save(dialog) {
        clearTimeout(timer);
        if (pending) return pending;
        const status = dialog.querySelector("[data-save-status]");
        pending = (async () => {
          for (;;) {
            const next = values(dialog);
            const patch = {};
            for (const [field, , type] of fields) {
              if (separateRows) {
                if (JSON.stringify(next[field]) !== JSON.stringify(saved[field])) patch[field] = next[field];
              } else if (next[field] !== saved[field]) patch[field] = type === "list"
                  ? next[field].split(/\r?\n/).map(line => line.trim()).filter(Boolean) : next[field].trim();
            }
            if (!Object.keys(patch).length) return true;
            status.textContent = "正在保存…";
            try {
              const result = await request("protagonist/action", { method: "POST", signal, body: {
                action: "update", protagonistId: p.protagonist_id, expectedRevision: revision,
                data: { persona: patch }, reason: `编辑${title}`,
              } });
              revision = result.revision;
              saved = next;
              changed = true;
              state.hubData = null;
              if (state.detail?.growth?.current_save_id === state.route.get("binding")) result.growth = state.detail.growth;
              state.detail = result;
              error = null;
              status.textContent = "已保存并留档";
            } catch (err) {
              error = err;
              status.textContent = err.status === 409 ? "另有新修订，请关闭后重开，核对最新内容。" : (err.message || "保存失败，请重试。");
              return false;
            }
          }
        })();
        try { return await pending; } finally { pending = null; }
      }
      const finish = async dialog => {
        if (!await save(dialog)) {
          const discard = await confirmDialog({ title: "放弃尚未保存的修改？", message: "保留窗口可继续编辑或重试保存。", confirmLabel: "放弃修改", danger: true });
          if (!discard) return;
        }
        dialog.close();
        if (error?.status === 409) {
          refreshDetail(p.protagonist_id).catch(views.renderError);
        } else if (changed) {
          if (typeof state.onActionMutated === "function") state.onActionMutated(state.detail, { action: "update" });
          else paintDetail("persona");
        }
      };
      openModal({ title: `编辑${title}`, trigger,
        commission: {edit: fields.some(([field]) => Boolean(saved[field]?.length)), prompt: `请和我打磨主控「${p.name}」（${p.protagonist_id}）的${title}。先读取当前档案，围绕${fields.map(([, label]) => label).join("、")}讨论，定稿后更新这一部分。`},
        bodyHtml: separateRows ? `<div class="pro-edit-rows" data-persona-rows></div>
          ${views.deepButton("persona-add", "＋ 新增一条" + rowLabel, "quill")}` : `<div class="pro-edit-fields">${fields.map(([field, label, type]) => `<label>
          <span>${esc(label)}${type === "list" ? "（每行一条）" : ""}</span>
          <textarea rows="${type === "list" ? 4 : (fields.length > 4 ? 2 : 3)}" data-persona-field="${field}">${esc(saved[field])}</textarea></label>`).join("")}</div>`,
        footerHtml: '<span role="status" data-save-status>修改后自动保存</span><button class="studio-action" type="button" data-edit-done>完成</button>',
        onDismiss: finish,
        onMount(dialog) {
          dialog.querySelector("[data-edit-done]").addEventListener("click", () => finish(dialog));
          function scheduleSave() {
            clearTimeout(timer);
            dialog.querySelector("[data-save-status]").textContent = "待保存";
            timer = setTimeout(() => save(dialog), 900);
          }
          if (separateRows) {
            const rows = dialog.querySelector("[data-persona-rows]");
            const field = fields[0][0];
            const add = dialog.querySelector("[data-persona-add]");
            function renumber() {
              [...rows.children].forEach((row, i) => {
                row.firstElementChild.textContent = String(i + 1);
                row.querySelector("input").setAttribute("aria-label", rowLabel + " " + (i + 1));
                row.querySelector("button").setAttribute("aria-label", "删除" + rowLabel + " " + (i + 1));
              });
            }
            function append(value = "") {
              const row = document.createElement("div");
              row.className = "pro-edit-line";
              row.innerHTML = `<span aria-hidden="true"></span><input type="text" data-persona-field="${field}">
                <button type="button" class="studio-action" data-persona-remove>删除</button>`;
              const input = row.querySelector("input");
              input.value = StudioControls.sourceText(value);
              input.defaultValue = input.value;
              input.dataset.originalText = value;
              rows.append(row);
              return input;
            }
            (saved[field].length ? saved[field] : [""]).forEach(value => append(value));
            renumber();
            add.onclick = () => { const input = append(); renumber(); input.focus(); };
            rows.onclick = event => {
              const button = event.target.closest("[data-persona-remove]");
              if (!button) return;
              const row = button.closest(".pro-edit-line");
              const neighbor = row.nextElementSibling || row.previousElementSibling;
              row.remove();
              renumber();
              (neighbor?.querySelector("input") || add).focus();
              scheduleSave();
            };
          }
          dialog.addEventListener("input", scheduleSave);
          dialog.addEventListener("close", () => clearTimeout(timer));
        },
      });
    }

    function renderPersonaTab(panel, detail, opts = {}) {
      const p = detail.protagonist;
      const persona = p.persona || {};
      const cs = p.custom_start || {};
      const tier = tierNumber(p.life_tier);
      const gallery = resolveDetailGallery(detail);
      if (state.detailPortraitIndex >= gallery.length) state.detailPortraitIndex = 0;
      const currentPhoto = gallery[state.detailPortraitIndex] || null;
      const focusMode = Boolean(opts.focusMode);

      const visibleIds = asList(persona.visible_identities).map(cleanText).filter(Boolean);
      const hiddenIds = asList(persona.hidden_identities).map(cleanText).filter(Boolean);
      const careers = asList(persona.careers).map(cleanText).filter(Boolean);
      const raceText = cleanText(persona.race || cs.race);
      const genderAge = [cleanText(persona.gender), cleanText(persona.age)].filter(Boolean).join(" · ");

      const heroMetaPills = [
        raceText ? { label: "种族", value: raceText } : null,
        genderAge ? { value: genderAge } : null,
        visibleIds.length ? { label: "身份", value: visibleIds.join(" / ") } : null,
        careers.length ? { label: "职业", value: careers.join(" / ") } : null,
        hiddenIds.length ? { label: "隐性", value: hiddenIds.join(" / "), tone: "violet" } : null,
      ].filter(Boolean);

      const anchors = asList(persona.continue_anchors).map(item =>
        typeof item === "string" ? cleanText(item) : cleanText(item?.text || item?.title)
      ).filter(Boolean);

      const forbidden = asList(persona.forbidden_ooc).map(item =>
        typeof item === "string" ? cleanText(item) : cleanText(item?.text || item?.title)
      ).filter(Boolean);
      const effectiveForbidden = forbidden.length
        ? forbidden.map(value => StudioControls.sourceText(value))
        : ["依据官方世界书《世界规则》（虚海规则）的输入权限边界，严禁越权代写或篡改玩家明确声明的意图、台词与关键抉择；演绎习惯仅作玩家只发「继续」或简短指令时的参考。"];

      const usingTavernPersona = currentPhoto?.source === "tavern_persona" && detail.tavernPersona?.username;
      const personalityTextFields = personaSections.personality[1].filter(([, , type]) => type !== "list");
      const filledPersonalityFields = personalityTextFields.filter(([fieldKey]) => cleanText(formatRichText(persona[fieldKey])));
      const hasPersonalityText = filledPersonalityFields.length > 0;
      const hasReputation = Boolean(cleanText(formatRichText(persona.reputation)) || cleanText(formatRichText(persona.important_dates)));
      const hasExternalDb = Boolean(cleanText(persona.external_db_source));

      const growthBindings = asList(detail.growth?.bindings);
      const activeBinding = growthBindings.find(row => row.save_id === detail.growth?.current_save_id) || growthBindings[0] || null;
      const csFp = cs.destiny_points != null && cs.destiny_points !== "" && Number.isFinite(Number(cs.destiny_points))
        ? Number(cs.destiny_points) : null;
      const bindFp = activeBinding?.destiny_points != null && activeBinding.destiny_points !== "" && Number.isFinite(Number(activeBinding.destiny_points))
        ? Number(activeBinding.destiny_points) : null;
      const resolvedFp = (csFp != null && csFp > 0) ? csFp : (bindFp != null ? bindFp : csFp);
      const displayEpithet = /^来自酒馆存档\b/.test(cleanText(p.epithet)) ? "" : cleanText(p.epithet);

      const sublineItems = [
        cleanText(activeBinding?.current_location || cs.start_location) ? `所在地：${cleanText(activeBinding?.current_location || cs.start_location)}` : "",
        cleanText(activeBinding?.world_time) ? `世界时间：${cleanText(activeBinding.world_time)}` : "",
      ].filter(Boolean);

      const topBannerHtml = focusMode
        ? renderFocusMicroCard({
            name: p.name || "未命名主控",
            tier,
            level: cs.level,
            photo: currentPhoto,
            resources: cs.resources,
            destinyPoints: resolvedFp,
            subtitle: [raceText, visibleIds[0] || careers[0] || displayEpithet].filter(Boolean).join(" · "),
          }, esc)
        : renderHeroBannerCard({
            name: p.name || "未命名主控",
            epithet: displayEpithet,
            tier,
            level: cs.level,
            statusChipHtml: renderStatusChip(p.status, esc),
            isReadOnly: false,
            metaPills: heroMetaPills,
            gallery,
            portraitIndex: state.detailPortraitIndex,
            manageAttr: "data-manage-portrait",
            lightboxAttr: "data-open-lightbox",
            stepAttr: "data-portrait-step",
            editButtonHtml: editButton("identity"),
            resources: cs.resources,
            money: cs.money,
            destinyPoints: resolvedFp,
            statuses: cs.statuses,
            showZeroCurrency: cs.attribute_source === "tavern_save" || Boolean(activeBinding),
            sublineItems,
            portraitNote: usingTavernPersona ? `立绘沿用酒馆人设「${detail.tavernPersona.username}」头像` : "",
          }, esc);

      const layout = document.createElement("div");
      layout.className = "pro-persona-flow";
      layout.innerHTML = `
        ${topBannerHtml}

        <div class="pro-persona-cards-grid" data-persona-cards-grid>
          <article class="pro-card pro-persona-card" data-change-key="appearance">
            <header class="pro-card-head">
              <h3>外貌与常服</h3>
              ${editButton("appearance")}
            </header>
            ${persona.appearance || persona.attire ? views.sourceNote(persona.external_db_source) : ""}
            ${persona.appearance ? `<p class="pro-prose">${esc(persona.appearance)}</p>` : ""}
            ${persona.attire ? `<div class="pro-subblock"><span class="pro-subblock-label">常服与细节</span><p class="pro-prose">${esc(persona.attire)}</p></div>` : ""}
            ${!persona.appearance && !persona.attire ? `<p class="quiet pro-card-empty">尚未记录外貌特征与常服细节。</p>` : ""}
          </article>

          <article class="pro-card pro-persona-card" data-change-key="reputation">
            <header class="pro-card-head">
              <h3>名望与重要纪事</h3>
              ${editButton("reputation")}
            </header>
            ${hasExternalDb ? views.sourceNote(persona.external_db_source) : ""}
            ${hasReputation
              ? personaSections.reputation[1].filter(([key]) => cleanText(formatRichText(persona[key]))).map(([key, label]) =>
                  `<div class="pro-subblock"><span class="pro-subblock-label">${label}</span><p class="pro-prose">${esc(formatRichText(persona[key]))}</p></div>`).join("")
              : `<p class="quiet pro-card-empty">尚无记录，可直接编辑或让助手从酒馆存档梳理。</p>`}
          </article>

          <section class="pro-callout pro-callout--gold pro-personality-card pro-persona-card" data-change-key="personality" aria-label="性格与演绎习惯">
            <header class="pro-callout-head">
              <div class="pro-personality-head-copy">
                <h3>性格与演绎习惯</h3>
                <span class="pro-personality-kicker">角色气质、说话分寸与临战反应</span>
              </div>
              ${editButton("personality")}
            </header>
            ${hasPersonalityText
              ? `<div class="pro-personality-grid">${filledPersonalityFields.map(([key, label]) => `
                  <div class="pro-personality-tile">
                    <span class="pro-personality-label">${esc(label)}</span>
                    <p class="pro-prose">${esc(formatRichText(persona[key]))}</p>
                  </div>`).join("")}</div>`
              : `<p class="pro-personality-empty">尚未记录性格底色、说话风格与临战习惯，可点击右上角编辑或在聊天里与助手共创。</p>`}
            <div class="pro-persona-divider"></div>
            <div class="pro-personality-anchors">
              <div class="pro-personality-anchors-head">
                <span class="pro-personality-label">自动推进时的动作与神态锚点</span>
                <p class="pro-callout-desc">在酒馆只发「继续」或简短行动方向时，AI 会按以下习惯保持神态、动作与分寸。</p>
              </div>
              ${anchors.length
                ? `<ol class="pro-anchor-list">${anchors.map(line => `<li><span>${esc(line)}</span></li>`).join("")}</ol>`
                : `<p class="pro-personality-empty">尚未记录动作与神态锚点。</p>`}
            </div>
          </section>

          <section class="pro-callout pro-callout--crimson pro-persona-card" data-change-key="boundaries" aria-label="扮演边界与防 OOC 约定">
            <header class="pro-callout-head">
              <h3>扮演边界与防 OOC 约定</h3>
              ${editButton("boundaries")}
            </header>
            <p class="pro-callout-desc">依据官方世界书《世界规则》（虚海规则），以下越权代写或偏离人设的行为均明确禁止：</p>
            <ul class="pro-anchor-list">${effectiveForbidden.map(line => `<li><span>${esc(line)}</span></li>`).join("")}</ul>
          </section>
        </div>
      `;

      const cardsGrid = layout.querySelector("[data-persona-cards-grid]");
      renderStatsCard(cardsGrid, p);
      views.mountRelations(layout, asList(detail.relations_preview ?? cs.partners), {
        protagonistId: p.protagonist_id,
        hideWhenEmpty: true,
        signal: opts.signal,
      });
      layout.querySelectorAll("[data-edit-persona]").forEach(btn =>
        btn.addEventListener("click", () => editPersona(p, btn.dataset.editPersona, btn)));

      panel.replaceChildren(layout);
      bindLazyImages(layout);

      const trigger = layout.querySelector("[data-open-lightbox]");
      trigger?.addEventListener("click", () => {
        if (gallery.length) openLightbox(gallery, state.detailPortraitIndex, trigger);
      });

      for (const stepBtn of layout.querySelectorAll("[data-portrait-step]")) {
        stepBtn.addEventListener("click", event => {
          event.stopPropagation();
          const step = Number(stepBtn.dataset.portraitStep);
          state.detailPortraitIndex = (state.detailPortraitIndex + step + gallery.length) % gallery.length;
          renderPersonaTab(panel, detail, opts);
        });
      }

      const manageBtn = layout.querySelector("[data-manage-portrait]");
      manageBtn?.addEventListener("click", () => {
        window.StudioReader?.openPortraitManager?.({
          targetKey: detail.portraitResolved?.overrideTargetKey || `protagonist:${p.protagonist_id}`,
          characterName: p.name || "主控",
          trigger: manageBtn,
          originalCovers: gallery.flatMap((photo, index) => {
            if (photo.source !== "custom" && photo.source !== "tavern_persona") return [];
            return [{
              title: photo.title, url: photo.cardUrl, active: index === resolveInitialPortraitIndex(detail),
              onSelect: () => runAction({
                action: "set_portrait", protagonistId: p.protagonist_id, mode: photo.source,
                activeIndex: photo.customIndex ?? 0, expectedRevision: p.revision,
              }, "已更新主控封面。"),
            }];
          }),
          onSaved: async () => {
            state.hubData = null;
            state.detailPortraitIndex = 0;
            await refreshDetail(p.protagonist_id);
          },
        });
      });
    }

    /* ---------------- Tab 2：战斗构筑（100% 复用唯一公共 MingdingBuild） ---------------- */
    function renderCombatTab(panel, detail, opts = {}) {
      const p = detail.protagonist;
      const growth = detail.growth || {};
      const bound = asList(growth.bindings);
      const current = bound.find(row => row.save_id === growth.current_save_id) || null;
      const canBind = asList(growth.available_saves).some(s => !bound.some(b => b.save_id === s.save_id));
      const focusMode = Boolean(opts.focusMode);
      const inSheet = opts.inSheet !== false && !focusMode;

      const board = hasBoardContent(growth.board) ? growth.board : detail.board;
      const compliance = growth.compliance || detail.compliance || board?.compliance || null;
      const hasPlans = hasBoardContent(board);

      const wrap = document.createElement("div");
      wrap.className = "pro-combat-tab-wrap";

      const microHtml = focusMode ? renderFocusMicroCard({
        name: p.name || "未命名主控",
        tier: tierNumber(p.life_tier),
        level: p.custom_start?.level,
        photo: resolveDetailGallery(detail)[0] || null,
        resources: p.custom_start?.resources,
        destinyPoints: current?.destiny_points ?? p.custom_start?.destiny_points,
        subtitle: "战斗构筑",
      }, esc) : "";

      const showBindingBar = !focusMode && (bound.length > 0 || canBind);
      const bindingBarHtml = showBindingBar ? `<div class="pro-combat-binding-bar">
        ${bound.length > 1 ? `<label class="pro-combat-binding-select">
          <span>观测绑定存档</span>
          <select data-combat-growth-switch>
            ${bound.map(s => `<option value="${esc(s.save_id)}" ${s.save_id === growth.current_save_id ? "selected" : ""}>${esc(s.name)} · Lv.${esc(s.level)} · ${esc(s.chat_file)}</option>`).join("")}
          </select>
        </label>` : current ? `<span class="pro-combat-binding-info">${proIcon("tavern", 14)}<span>已同步存档：<strong>${esc(current.name)}</strong>${current.level ? ` · Lv.${esc(current.level)}` : ""}</span></span>` : `<span class="pro-combat-binding-info">${proIcon("crest", 14)}<span>当前展示本地开局构筑</span></span>`}
        <div class="pro-combat-binding-actions">
          ${canBind ? views.deepButton("combat-growth-bind", "绑定酒馆存档", "tavern") : ""}
          ${bound.length ? views.deepButton("combat-growth-sync", "同步存档进度", "adopt") : ""}
        </div>
      </div>` : "";

      wrap.innerHTML = `
        ${microHtml}
        ${bindingBarHtml}
        ${hasPlans ? `<div class="pro-combat-board-host" data-pro-combat-board></div>` : `<div class="pro-archive-empty">当前主控尚未配置五维面板、技能、装备或持有物。可在聊天里与助手共创战斗构筑，或绑定正在玩的酒馆存档同步当前面板。</div>`}
      `;

      panel.replaceChildren(wrap);
      bindLazyImages(wrap);
      window.StudioControls?.enhanceSelects(wrap);

      const bindBtn = wrap.querySelector("[data-combat-growth-bind]");
      if (bindBtn) bindBtn.addEventListener("click", () => views.listSaves?.(p, growth, bindBtn));

      const syncBtn = wrap.querySelector("[data-combat-growth-sync]");
      if (syncBtn) syncBtn.addEventListener("click", async () => {
        syncBtn.disabled = true;
        try {
          await views.deepWrite?.(p, "save_sync", { save_id: growth.current_save_id }, "已同步最新存档进度");
        } catch {
          if (syncBtn.isConnected) syncBtn.disabled = false;
        }
      });

      const switchSelect = wrap.querySelector("[data-combat-growth-switch]");
      if (switchSelect) switchSelect.addEventListener("change", async () => {
        switchSelect.disabled = true;
        try {
          const res = await views.readAction(p, "growth_view", { save_id: switchSelect.value });
          if (!wrap.isConnected) return;
          detail.growth = res.growth;
          if (typeof opts.onBindingChange === "function") opts.onBindingChange(switchSelect.value);
          renderCombatTab(panel, detail, opts);
        } catch (err) {
          switchSelect.disabled = false;
          switchSelect.value = growth.current_save_id;
          showToast(err?.message || "切换存档失败。", "error");
        }
      });

      if (hasPlans && window.MingdingBuild?.mount) {
        const host = wrap.querySelector("[data-pro-combat-board]");
        const plans = asList(board.plans);
        const multiPlan = plans.length > 1;
        const gallery = resolveDetailGallery(detail);
        const tierNum = tierNumber(p.life_tier);
        const buildHandle = window.MingdingBuild.mount(host, board, {
          inSheet,
          focusMode,
          layout: focusMode ? "focus" : "split",
          scrollHost: opts.scrollHost || null,
          signal: opts.signal || state.detailRenderController?.signal,
          compliance,
          diffs: growth.diffs || detail.diffs,
          initialView: multiPlan ? "compare" : "single",
          initialSection: opts.initialLocate?.section || "panel",
          initialLeft: 0,
          initialRight: multiPlan ? plans.length - 1 : 0,
          initialPlan: multiPlan ? plans.length - 1 : 0,
          initialLocate: opts.initialLocate || undefined,
          focusSection: opts.initialLocate?.section || "",
          focusCard: opts.initialLocate?.cardName || "",
          initialComplianceFilter: opts.initialLocate?.compliance || "",
          lastChangeSummary: detail.lastChangeSummary || null,
          sidebar: {
            portraitUrl: gallery[0]?.cardUrl || "",
            title: p.name || "主控",
            subtitle: formatRevisionLabel(p),
            badges: tierNum ? [{ label: tierLabel(tierNum), tier: tierNum }] : [],
            sourceBadge: current ? "局内同步" : "本地构筑",
          },
        });
        return buildHandle;
      }
      return null;
    }

    /* ---------------- Tab 3：开场白与因果（合并开场白主线 + 开局配置/伙伴/来路因果） ---------------- */
    function renderOpeningAndCausalTab(panel, detail, opts = {}) {
      const p = detail.protagonist;
      const focusMode = Boolean(opts.focusMode);
      const wrap = document.createElement("div");
      wrap.className = "pro-combined-tab";

      if (focusMode) {
        wrap.insertAdjacentHTML("beforeend", renderFocusMicroCard({
          name: p.name || "未命名主控",
          tier: tierNumber(p.life_tier),
          level: p.custom_start?.level,
          photo: resolveDetailGallery(detail)[0] || null,
          resources: p.custom_start?.resources,
          destinyPoints: p.custom_start?.destiny_points,
          subtitle: "开场白与因果",
        }, esc));
      }

      const openingSlot = document.createElement("section");
      openingSlot.className = "pro-combined-block";
      openingSlot.dataset.proSubSection = "opening";
      const causalSlot = document.createElement("section");
      causalSlot.className = "pro-combined-block";
      causalSlot.dataset.proSubSection = "causal";

      wrap.append(openingSlot, causalSlot);
      panel.replaceChildren(wrap);
      bindLazyImages(wrap);

      views.renderOpeningTab(openingSlot, detail, opts);
      views.renderCausalTab(causalSlot, detail, { ...opts, hideInlineAuditStrip: true });

      const targetSection = cleanText(opts.scrollToSection || opts.initialLocate?.section);
      if (targetSection === "causal" || targetSection === "partners") {
        const anchor = targetSection === "partners"
          ? (causalSlot.querySelector("#pro-partners-title") || causalSlot)
          : causalSlot;
        requestAnimationFrame(() => {
          try { anchor.scrollIntoView({ block: "start", behavior: "smooth" }); } catch { /* ignore */ }
        });
      }
    }

    /* ---------------- Tab 4：成长与归档（风闻池 + 决策台账 + 成长记录与功成归档） ---------------- */
    async function renderGrowthAndArchiveTab(panel, detail, opts = {}) {
      const p = detail.protagonist;
      const focusMode = Boolean(opts.focusMode);
      const wrap = document.createElement("div");
      wrap.className = "pro-combined-tab";

      if (focusMode) {
        wrap.insertAdjacentHTML("beforeend", renderFocusMicroCard({
          name: p.name || "未命名主控",
          tier: tierNumber(p.life_tier),
          level: p.custom_start?.level,
          photo: resolveDetailGallery(detail)[0] || null,
          resources: p.custom_start?.resources,
          destinyPoints: p.custom_start?.destiny_points,
          subtitle: "成长与归档",
        }, esc));
      }

      const journalSlot = document.createElement("section");
      journalSlot.className = "pro-combined-block";
      journalSlot.dataset.proSubSection = "journal";
      const archiveSlot = document.createElement("section");
      archiveSlot.className = "pro-combined-block";
      archiveSlot.dataset.proSubSection = "growth-archive";

      wrap.append(journalSlot, archiveSlot);
      panel.replaceChildren(wrap);
      bindLazyImages(wrap);

      views.renderGrowth(archiveSlot, detail, { ...opts, compactBoard: true });
      await views.renderJournal(journalSlot, detail, opts);
    }

    return {
      renderDetailPage, refreshDetail, openProtagonist: renderDetailPage, runAction, paintDetail,
      resolveInitialPortraitIndex, openExport, openVersionHistoryModal, deleteProtagonistFlow,
      renderPersonaTab, renderCombatTab, renderOpeningAndCausalTab, renderGrowthAndArchiveTab,
    };
  };
})();
