(function () {
  "use strict";
  const parts = window.MingdingProtagonistParts;
  const {
    DETAIL_TABS, normalizeProtagonistTab, formatRevisionLabel, resolveLinkedProtagonistId, resolveSaveTabs,
    buildProtagonistHealthPill, copyProtagonistShareAnchor,
    basenameText, defaultEsc, defaultQuery, defaultRequest, cleanText, asList,
    openCharacterPreview, showToast,
  } = window.MingdingProtagonistParts.core;

  let activeMountController = null;
  let activeHubRefresh = null;

  function buildProtagonistUrl({ protagonistId = "", saveId = "", tab = "", binding = "" } = {}, queryFn = defaultQuery) {
    const params = { view: "protagonist" };
    if (protagonistId) params.protagonist = protagonistId;
    else if (saveId) params.save = saveId;
    if (tab) params.tab = tab;
    if (binding) params.binding = binding;
    return `/?${queryFn(params)}`;
  }

  function triggerProtagonistExemption({ projectId, projectName }) {
    if (typeof window.MingdingPreferences?.openOverrideDialog === "function") {
      window.MingdingPreferences.openOverrideDialog({ projectId, dossierId: projectId, projectName });
      return;
    }
    if (typeof window.StudioPreferences?.openExemptionDialog === "function") {
      window.StudioPreferences.openExemptionDialog({ projectId, projectName });
      return;
    }
    showToast("准则豁免模块尚未加载，请前往「创作准则」查看。", "error");
  }

  function createActionSession({ container, signal, request, esc, query, route }) {
    const state = {
      route: route instanceof URLSearchParams ? new URLSearchParams(route) : new URLSearchParams(route || location.search),
      hubData: null,
      officialCatalog: null,
      openingArchive: null,
      detail: null,
      tavernSaveDetail: null,
      detailPortraitIndex: 0,
      savePortraitIndex: 0,
      detailRenderController: null,
      hubSectionController: null,
      rosterQuery: "",
      rosterStatus: "all",
      archiveTag: "all",
      archiveQuery: "",
      officialCategory: "all",
      officialSupport: "all",
      officialQuery: "",
      causalVisibility: "all",
      linkedProtagonistCache: new Map(),
      onActionMutated: null,
      onReloadActiveDetail: null,
      onReloadActiveSave: null,
    };

    function updateUrl(params, replace = false) {
      const next = new URLSearchParams();
      next.set("view", "protagonist");
      for (const [k, v] of Object.entries(params || {})) {
        if (v != null && v !== "") next.set(k, String(v));
      }
      state.route = next;
      const target = `/?${next.toString()}`;
      if (window.StudioRouter?.syncUrl) {
        window.StudioRouter.syncUrl(target, { replace });
      } else {
        try {
          if (replace) history.replaceState(null, "", target);
          else history.pushState(null, "", target);
        } catch { /* ignore */ }
      }
    }

    function bindTablistKeyboard(tablist) {
      if (!tablist) return;
      tablist.addEventListener("keydown", event => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        const tabs = [...tablist.querySelectorAll('[role="tab"]:not([disabled])')];
        if (!tabs.length) return;
        const current = tabs.indexOf(document.activeElement);
        if (current < 0) return;
        event.preventDefault();
        let idx = current;
        if (event.key === "ArrowRight") idx = (current + 1) % tabs.length;
        else if (event.key === "ArrowLeft") idx = (current - 1 + tabs.length) % tabs.length;
        else if (event.key === "Home") idx = 0;
        else if (event.key === "End") idx = tabs.length - 1;
        tabs[idx].focus();
        tabs[idx].click();
      });
    }

    async function ensureArchiveData() {
      const tasks = [];
      if (!state.openingArchive) {
        tasks.push(
          request("protagonist/opening-archive", { signal })
            .then(data => { state.openingArchive = data; })
            .catch(() => { state.openingArchive = { items: [] }; })
        );
      }
      if (!state.officialCatalog) {
        tasks.push(
          request("protagonist/official-catalog", { signal })
            .then(data => { state.officialCatalog = data; })
            .catch(() => { state.officialCatalog = null; })
        );
      }
      if (tasks.length) await Promise.all(tasks);
    }

    function renderError(error, host = container) {
      if (!host) return;
      host.innerHTML = `<div class="pro-root">
        <div class="pro-card">
          <p class="error" role="alert">${esc(error?.message || "读取主控档案时发生异常。")}</p>
          <div><button type="button" class="studio-action" data-pro-retry>重新读取</button></div>
        </div>
      </div>`;
    }

    const views = { updateUrl, bindTablistKeyboard, ensureArchiveData, renderError };
    const session = { container, ctx: {}, state, request, signal, esc, query, views };
    Object.assign(views, parts.hub(session));
    Object.assign(views, parts.wizard(session));
    Object.assign(views, parts.archive(session));
    Object.assign(views, parts.saves(session));
    Object.assign(views, parts.details(session));
    Object.assign(views, parts.opening(session));
    Object.assign(views, parts.causal(session));
    Object.assign(views, parts.growth(session));
    return { state, views };
  }

  function buildProtagonistShellSpec(target = {}, opts = {}) {
    const focusMode = Boolean(opts.focusMode);
    const request = opts.request || defaultRequest;
    const esc = opts.esc || defaultEsc;
    const query = opts.query || defaultQuery;
    const protagonistId = cleanText(target.protagonistId || target.id);
    const saveId = protagonistId ? "" : cleanText(target.saveId);
    const isSave = Boolean(saveId && !protagonistId);

    const rawTab = cleanText(target.tab);
    const initialTab = normalizeProtagonistTab(rawTab, "persona");
    const initialScrollToSection = rawTab.toLowerCase() === "causal" ? "causal" : "";

    const shellState = {
      protagonistId,
      saveId,
      isSave,
      binding: cleanText(target.binding),
      activeTab: initialTab,
      pendingLocate: initialScrollToSection ? { tab: initialTab, section: initialScrollToSection } : null,
      detail: null,
      saveBundle: null,
      buildHandle: null,
      loaded: false,
      loadingError: null,
      activeCtx: null,
      sessionObj: null,
      frameController: null,
    };

    const currentUrl = () => buildProtagonistUrl({
      protagonistId: shellState.protagonistId,
      saveId: shellState.saveId,
      tab: shellState.activeTab,
      binding: shellState.binding,
    }, query);

    function ensureSession(bodyHost, frameSignal) {
      if (!shellState.sessionObj || shellState.frameController?.signal !== frameSignal) {
        const { state, views } = createActionSession({
          container: bodyHost,
          signal: frameSignal,
          request,
          esc,
          query,
          route: new URLSearchParams({
            view: "protagonist",
            ...(shellState.protagonistId ? { protagonist: shellState.protagonistId } : {}),
            ...(shellState.saveId ? { save: shellState.saveId } : {}),
            tab: shellState.activeTab,
            ...(shellState.binding ? { binding: shellState.binding } : {}),
          }),
        });
        views.openProtagonistSheet = (nextTarget, nextOpts = {}) => openProtagonistInSheet(nextTarget, {
          request, esc, query, push: true, ...nextOpts,
        });
        state.onActionMutated = updatedDetail => {
          shellState.detail = updatedDetail;
          shellState.loaded = true;
          views.invalidateLinkedProtagonistCache?.(updatedDetail?.protagonist?.protagonist_id);
          if (shellState.activeCtx) {
            renderActiveTab(shellState.activeCtx.bodyHost, shellState.activeCtx, { skipFetch: true });
          }
          activeHubRefresh?.();
        };
        state.onReloadActiveDetail = async () => {
          shellState.loaded = false;
          if (shellState.activeCtx) {
            await renderActiveTab(shellState.activeCtx.bodyHost, shellState.activeCtx, { forceReload: true });
          }
          activeHubRefresh?.();
        };
        state.onReloadActiveSave = async () => {
          shellState.loaded = false;
          if (shellState.activeCtx) {
            await renderActiveTab(shellState.activeCtx.bodyHost, shellState.activeCtx, { forceReload: true });
          }
          activeHubRefresh?.();
        };
        shellState.sessionObj = { state, views };
        shellState.frameController = { signal: frameSignal };
      }
      if (shellState.detail) {
        shellState.sessionObj.state.detail = shellState.detail;
      }
      if (shellState.saveBundle) {
        shellState.sessionObj.state.tavernSaveDetail = shellState.saveBundle;
      }
      return shellState.sessionObj;
    }

    async function loadData(frameSignal, { forceReload = false } = {}) {
      if (!forceReload && shellState.loaded && (shellState.detail || shellState.saveBundle)) return;
      const { state, views } = ensureSession(shellState.activeCtx?.bodyHost || document.createElement("div"), frameSignal);
      if (shellState.isSave) {
        const res = await request("protagonist", { params: { save: shellState.saveId }, signal: frameSignal });
        const save = res?.tavernSave || res?.save || (res?.save_id ? res : null);
        if (!save) throw new Error("未找到对应的酒馆存档主控记录，可能已被移动或移除。");
        const linkedId = resolveLinkedProtagonistId({ ...res, tavernSave: save });
        const bundle = {
          board: res.board || save.board,
          compliance: res.compliance || res.board?.compliance || save.board?.compliance || null,
          healthSummary: res.healthSummary || save.healthSummary || null,
          linkedProtagonistId: linkedId,
          linkedProtagonist: res.linkedProtagonist || null,
          tavernSave: save,
          tavernPersona: res?.tavernPersona || null,
          viewURL: res?.viewURL || save.viewURL || "",
          lastChangeSummary: res?.lastChangeSummary || null,
        };
        if (linkedId) {
          await views.ensureLinkedProtagonist?.(bundle, { signal: frameSignal, force: forceReload });
        }
        shellState.saveBundle = bundle;
        state.tavernSaveDetail = bundle;
        const gallery = window.MingdingProtagonistParts.core.resolveSaveGallery(save);
        state.savePortraitIndex = views.resolveInitialSavePortraitIndex(save, gallery);
      } else {
        const detail = await request("protagonist", { params: { id: shellState.protagonistId }, signal: frameSignal });
        if (shellState.binding && shellState.binding !== detail?.growth?.current_save_id &&
            asList(detail?.growth?.bindings).some(row => row.save_id === shellState.binding)) {
          detail.growth = (await views.readAction(detail.protagonist, "growth_view", { save_id: shellState.binding })).growth;
        }
        shellState.detail = detail;
        state.detail = detail;
        state.detailPortraitIndex = views.resolveInitialPortraitIndex(detail);
      }
      shellState.loaded = true;
    }

    function resolveTabs() {
      if (shellState.isSave) {
        if (!shellState.saveBundle) return [{ id: "persona", label: "人物设定", icon: "panel" }];
        return resolveSaveTabs(shellState.saveBundle);
      }
      const p = shellState.detail?.protagonist;
      const openingCount = p ? (asList(p.causal_web).length + asList(p.custom_start?.partners).length) : 0;
      return [
        { id: "persona", label: "人物设定", icon: "panel" },
        { id: "combat", label: "战斗构筑", icon: "crest" },
        { id: "opening", label: "开场白与因果", icon: "scroll", count: openingCount > 0 ? openingCount : undefined },
        { id: "growth", label: "成长与归档", icon: "compass" },
      ];
    }

    function resolveHeaderInfo() {
      if (shellState.isSave) {
        const save = shellState.saveBundle?.tavernSave;
        const name = cleanText(save?.name) || "酒馆存档主控";
        const meta = cleanText(save?.world_time) || basenameText(save?.chat_file);
        return {
          title: name,
          subtitle: meta ? `酒馆存档 · ${meta}` : "酒馆存档",
          version: meta || "只读存档",
        };
      }
      const p = shellState.detail?.protagonist;
      const name = cleanText(p?.name) || "主控档案";
      const rev = formatRevisionLabel(p);
      return {
        title: name,
        subtitle: `编辑中 · ${rev}`,
        version: rev,
      };
    }

    function buildOverflowItems(ctx) {
      const { views } = ensureSession(ctx.bodyHost, ctx.signal);
      const items = [];
      const header = resolveHeaderInfo();

      if (!focusMode) {
        items.push({
          id: "codex-share",
          icon: "share",
          label: "带去聊天",
          description: "复制精准锚点，直接粘贴到聊天框",
          onClick: () => copyProtagonistShareAnchor({
            title: header.title,
            url: currentUrl(),
            isSave: shellState.isSave,
          }),
        });
      }

      if (shellState.isSave && shellState.saveBundle?.tavernSave) {
        const bundle = shellState.saveBundle;
        const save = bundle.tavernSave;
        const openLinkedOrAdopted = nextId => {
          if (focusMode) {
            mountProtagonistInFocusFrame({ protagonistId: nextId, tab: "persona", binding: shellState.saveId }, { request, esc, query });
          } else {
            openProtagonistInSheet({ protagonistId: nextId, tab: "persona", binding: shellState.saveId }, {
              push: true, request, esc, query,
            });
          }
          activeHubRefresh?.();
        };

        items.push({
          id: "pro-wizard",
          icon: "compass",
          label: "打开主控优化向导",
          onClick: () => views.openWizard([], [save], null, { saveId: shellState.saveId }),
        });

        items.push({
          id: "pro-adopt-save",
          icon: bundle.linkedProtagonistId ? "quill" : "adopt",
          label: bundle.linkedProtagonistId ? "打开关联本地编辑主控" : "接管为本地编辑主控",
          onClick: () => {
            if (bundle.linkedProtagonistId) {
              openLinkedOrAdopted(bundle.linkedProtagonistId);
            } else {
              views.adoptTavernSave(shellState.saveId, null, { onAdopted: nextId => openLinkedOrAdopted(nextId) });
            }
          },
        });

        items.push({
          id: "pro-save-export",
          icon: "download",
          label: "导出开局预设 / Persona",
          onClick: () => views.openSaveExportModal(bundle, null, {
            onOpenLinked: openLinkedOrAdopted,
            onAdopted: nextId => openLinkedOrAdopted(nextId),
          }),
        });
        return items;
      }

      const detail = shellState.detail;
      const p = detail?.protagonist;
      if (!p) return items;
      const id = p.protagonist_id;

      items.push({
        id: "pro-wizard",
        icon: "compass",
        label: "打开主控优化向导",
        onClick: () => views.openWizard([p], asList(detail.growth?.available_saves), null, {
          id,
          saveId: detail.growth?.current_save_id,
        }),
      });

      items.push({
        id: "pro-exemption",
        icon: "feather",
        label: "准则豁免",
        onClick: () => triggerProtagonistExemption({ projectId: id, projectName: p.name }),
      });

      items.push({
        id: "pro-versions",
        icon: "history",
        label: `修订历史（${formatRevisionLabel(p)}）`,
        onClick: () => views.openVersionHistoryModal(detail, null),
      });

      items.push({
        id: "pro-export",
        icon: "download",
        label: "导出 .preset.json / 本局世界书 / Persona",
        onClick: () => views.openExport(detail, null),
      });

      items.push({
        id: "pro-legacy",
        icon: "sparkle",
        label: "功成归档 / 派生角色档案",
        onClick: () => views.openLegacy(p, null, detail.growth?.current_save_id),
      });

      if (!focusMode) {
        items.push({ separator: true });
        items.push({
          id: "pro-delete",
          icon: "trash",
          label: "删除主控",
          danger: true,
          onClick: () => views.deleteProtagonistFlow(detail, null, () => {
            window.CodexSheet?.close?.();
            activeHubRefresh?.();
          }),
        });
      }
      return items;
    }

    function handleLocateFromHealth(loc, ctx) {
      if (!loc) return;
      const availableTabs = resolveTabs();
      const targetTab = availableTabs.some(t => t.id === loc.tab) ? loc.tab : availableTabs[0].id;
      shellState.pendingLocate = loc;
      if (targetTab !== shellState.activeTab) {
        shellState.activeTab = targetTab;
        ctx.setTab?.(targetTab);
      } else if (targetTab === "combat" && shellState.buildHandle?.locate) {
        shellState.pendingLocate = null;
        shellState.buildHandle.locate(loc);
      } else {
        renderActiveTab(ctx.bodyHost, ctx, { skipFetch: true });
      }
    }

    async function renderActiveTab(bodyHost, ctx, { forceReload = false, skipFetch = false } = {}) {
      shellState.activeCtx = ctx;
      const frameSignal = ctx.signal;
      ctx.setRailVisible?.(false);
      shellState.buildHandle = null;

      if (!skipFetch) {
        bodyHost.innerHTML = `<div class="pro-sheet-wrap"><p class="quiet" role="status">正在读取主控档案…</p></div>`;
        try {
          await loadData(frameSignal, { forceReload });
        } catch (err) {
          if (frameSignal?.aborted) return;
          bodyHost.innerHTML = `<div class="pro-sheet-wrap"><div class="pro-card">
            <p class="error" role="alert">${esc(err?.message || "读取主控档案时发生异常。")}</p>
            <div><button type="button" class="studio-action" data-pro-sheet-retry>重新读取</button></div>
          </div></div>`;
          bodyHost.querySelector("[data-pro-sheet-retry]")?.addEventListener("click", () => {
            renderActiveTab(bodyHost, ctx, { forceReload: true });
          }, { signal: frameSignal });
          return;
        }
        if (frameSignal?.aborted) return;
      }

      const { views } = ensureSession(bodyHost, frameSignal);
      const header = resolveHeaderInfo();
      const tabs = resolveTabs();
      if (!tabs.some(t => t.id === shellState.activeTab) && tabs.length) {
        shellState.activeTab = tabs[0].id;
      }

      ctx.setTitle?.(header.title, header.subtitle);
      const healthSource = shellState.isSave ? shellState.saveBundle : shellState.detail;
      const healthPill = buildProtagonistHealthPill(healthSource, {
        title: header.title,
        isSave: shellState.isSave,
        signal: frameSignal,
        onLocate: loc => handleLocateFromHealth(loc, ctx),
      });
      ctx.setHealthPill?.(healthPill);
      ctx.setOverflowItems?.(buildOverflowItems(ctx));
      ctx.setTabs?.(tabs, shellState.activeTab);

      const panel = document.createElement("div");
      panel.className = focusMode ? "pro-root pro-focus-wrap" : "pro-root pro-sheet-wrap";
      bodyHost.replaceChildren(panel);

      const pendingLocate = shellState.pendingLocate;
      shellState.pendingLocate = null;

      const commonOpts = {
        inSheet: !focusMode,
        focusMode,
        scrollHost: ctx.scrollHost || null,
        signal: frameSignal,
        initialLocate: pendingLocate,
        scrollToSection: pendingLocate?.section || "",
        onBindingChange: nextBinding => {
          shellState.binding = nextBinding;
          if (!focusMode && window.StudioRouter?.syncUrl) {
            window.StudioRouter.syncUrl(currentUrl(), { replace: true });
          }
          if (shellState.activeCtx && shellState.activeTab === "growth") {
            renderActiveTab(shellState.activeCtx.bodyHost, shellState.activeCtx, { skipFetch: true });
          }
        },
        onGoCombat: () => {
          shellState.activeTab = "combat";
          ctx.setTab?.("combat");
        },
      };

      if (shellState.isSave) {
        const bundle = shellState.saveBundle;
        const onOpenLinked = (nextId, targetTab = "persona") => {
          const safeTab = normalizeProtagonistTab(targetTab, "persona");
          if (focusMode) {
            mountProtagonistInFocusFrame({ protagonistId: nextId, tab: safeTab, binding: shellState.saveId }, { request, esc, query });
          } else {
            openProtagonistInSheet({ protagonistId: nextId, tab: safeTab, binding: shellState.saveId }, {
              push: true, request, esc, query,
            });
          }
          activeHubRefresh?.();
        };
        const onAdoptSave = (targetSaveId, triggerBtn) => {
          views.adoptTavernSave(targetSaveId || shellState.saveId, triggerBtn, {
            signal: frameSignal,
            onAdopted: nextId => onOpenLinked(nextId, shellState.activeTab),
          });
        };
        const saveTabOpts = { ...commonOpts, onOpenLinked, onAdoptSave };
        if (shellState.activeTab === "persona") {
          views.renderSavePersonaTab(panel, bundle, saveTabOpts);
        } else if (shellState.activeTab === "combat") {
          shellState.buildHandle = views.renderSaveCombatTab(panel, bundle, saveTabOpts);
          if (pendingLocate && shellState.buildHandle?.locate) {
            shellState.buildHandle.locate(pendingLocate);
          }
        } else if (shellState.activeTab === "opening") {
          views.renderSaveOpeningTab(panel, bundle, saveTabOpts);
        } else {
          views.renderSaveGrowthTab(panel, bundle, saveTabOpts);
        }
      } else {
        const detail = shellState.detail;
        if (shellState.activeTab === "persona") {
          views.renderPersonaTab(panel, detail, commonOpts);
        } else if (shellState.activeTab === "combat") {
          shellState.buildHandle = views.renderCombatTab(panel, detail, commonOpts);
          if (pendingLocate && shellState.buildHandle?.locate) {
            shellState.buildHandle.locate(pendingLocate);
          }
        } else if (shellState.activeTab === "opening") {
          views.renderOpeningAndCausalTab(panel, detail, commonOpts);
        } else {
          await views.renderGrowthAndArchiveTab(panel, detail, commonOpts);
        }
      }

      window.StudioControls?.enhanceSelects(panel);
    }

    const headerInit = resolveHeaderInfo();
    return {
      kind: "protagonist",
      kindLabel: isSave ? "存档主控" : "主控",
      icon: "compass",
      title: headerInit.title,
      subtitle: headerInit.subtitle,
      version: headerInit.version,
      url: currentUrl(),
      fullUrl: currentUrl(),
      activeTab: initialTab,
      tabs: resolveTabs(),
      healthPill: null,
      primaryAction: null,
      hideShare: focusMode,
      overflowItems: [],
      render(bodyHost, ctx) {
        return renderActiveTab(bodyHost, ctx);
      },
      onTabChange(nextTab, ctx) {
        shellState.activeTab = nextTab;
        if (!focusMode && window.StudioRouter?.syncUrl) {
          window.StudioRouter.syncUrl(currentUrl(), { replace: true });
        }
        renderActiveTab(ctx.bodyHost, ctx, { skipFetch: shellState.loaded });
      },
      onRefresh(ctx, sync) {
        if (sync && typeof sync.canCommit === "function" && !sync.canCommit()) return false;
        shellState.loaded = false;
        return renderActiveTab(ctx.bodyHost, ctx, { forceReload: true });
      },
      onUnmount() {
        shellState.buildHandle = null;
        if (typeof opts.onClose === "function") opts.onClose();
      },
    };
  }

  function openProtagonistInSheet(target = {}, opts = {}) {
    const protagonistId = cleanText(target?.protagonistId || target?.id);
    const saveId = protagonistId ? "" : cleanText(target?.saveId);
    if (!protagonistId && !saveId) return null;

    if (!window.CodexSheet) {
      return null;
    }
    const spec = buildProtagonistShellSpec({
      protagonistId,
      saveId,
      tab: target.tab,
      binding: target.binding,
    }, { ...opts, focusMode: false });

    const sheetOpts = {
      baseUrl: opts.baseUrl,
      replaceUrl: Boolean(opts.replaceUrl),
      maximized: opts.maximized,
    };
    return opts.push
      ? window.CodexSheet.push(spec, sheetOpts)
      : window.CodexSheet.open(spec, sheetOpts);
  }

  function mountProtagonistInFocusFrame(target = {}, opts = {}) {
    const protagonistId = cleanText(target?.protagonistId || target?.id);
    const saveId = protagonistId ? "" : cleanText(target?.saveId);
    if (!protagonistId && !saveId) return null;
    if (!window.CodexFocusFrame) {
      return null;
    }
    let stopWatch = null;
    const stopSync = () => {
      if (typeof stopWatch === "function") {
        stopWatch();
        stopWatch = null;
      }
    };
    const spec = buildProtagonistShellSpec({
      protagonistId,
      saveId,
      tab: target.tab,
      binding: target.binding,
    }, {
      ...opts,
      focusMode: true,
      onClose: () => {
        stopSync();
        if (typeof opts.onClose === "function") opts.onClose();
      },
    });
    const mounted = window.CodexFocusFrame.mount(spec, { host: opts.host });
    if (mounted && window.StudioSync?.watch) {
      stopWatch = window.StudioSync.watch({
        scopes: ["protagonists", "preferences"],
        onRefresh: sync => window.CodexFocusFrame.refreshCurrent(sync),
      });
      if (opts.signal) {
        opts.signal.addEventListener("abort", stopSync, { once: true });
      }
    }
    return mounted;
  }

  async function mount(container, ctx = {}) {
    if (!container) return;
    if (activeMountController) activeMountController.abort();
    activeMountController = new AbortController();
    const { signal } = activeMountController;

    const request = ctx.request || defaultRequest;
    const esc = ctx.esc || defaultEsc;
    const query = ctx.query || defaultQuery;
    const route = new URLSearchParams(ctx.route || location.search);

    if (ctx.protagonistId) {
      route.set("protagonist", String(ctx.protagonistId));
      route.delete("save");
    } else if (ctx.saveId) {
      route.set("save", String(ctx.saveId));
      route.delete("protagonist");
    }
    if (ctx.section) {
      route.set("section", String(ctx.section));
    }

    const protagonistId = cleanText(route.get("protagonist"));
    const saveId = cleanText(route.get("save"));
    const tab = cleanText(route.get("tab"));
    const binding = cleanText(route.get("binding"));
    const isFocus = ctx.mode === "focus" || Boolean(window.CodexFocusFrame?.isFocusMode?.(route));

    if (isFocus && (protagonistId || saveId) && window.CodexFocusFrame) {
      mountProtagonistInFocusFrame({ protagonistId, saveId, tab, binding }, {
        request, esc, query, host: container, signal,
      });
      return;
    }

    const { state, views } = createActionSession({ container, signal, request, esc, query, route });

    views.openProtagonistSheet = (nextTarget, nextOpts = {}) => openProtagonistInSheet(nextTarget, {
      request, esc, query, ...nextOpts,
    });

    activeHubRefresh = () => {
      if (signal.aborted) return;
      state.hubData = null;
      if (!window.CodexSheet?.isOpen?.()) {
        views.renderHubPage().catch(() => {});
      }
    };

    signal.addEventListener("abort", () => {
      state.detailRenderController?.abort();
      state.hubSectionController?.abort();
      if (activeHubRefresh) activeHubRefresh = null;
    });

    async function routeAndRender(sync) {
      const pid = cleanText(state.route.get("protagonist"));
      const sid = cleanText(state.route.get("save"));
      const reqTab = cleanText(state.route.get("tab"));
      const reqBinding = cleanText(state.route.get("binding"));
      const section = views.resolveHubSection(state.route);
      if ((pid || sid) && section !== "era-legacy") {
        if (window.CodexSheet) {
          // 始终保留底层三签目录架 DOM，再弹出宽小窗；关窗时零重绘顺滑回目录
          if (!container.querySelector(".pro-hub-bar")) {
            await views.renderHubPage(sync);
          }
          const baseUrl = section === "mine"
            ? "/?view=protagonist"
            : `/?view=protagonist&section=${encodeURIComponent(section)}`;
          openProtagonistInSheet(
            { protagonistId: pid, saveId: sid, tab: reqTab, binding: reqBinding },
            { baseUrl, replaceUrl: true, request, esc, query },
          );
          return;
        }
        if (pid) return views.renderDetailPage(pid, sync);
        return views.renderTavernSaveDetailPage(sid, sync);
      }
      return views.renderHubPage(sync);
    }

    const handlePop = nextParams => {
      if (nextParams.get("view") !== "protagonist") return false;
      if (window.CodexSheet?.isOpen?.()) return false;
      state.route = nextParams;
      routeAndRender().catch(err => views.renderError(err));
      return true;
    };

    if (window.StudioRouter?.onPopState) {
      window.StudioRouter.onPopState(({ params }) => handlePop(params), { priority: 10, signal });
    } else {
      window.addEventListener("popstate", () => {
        handlePop(new URLSearchParams(location.search));
      }, { signal });
    }

    if (window.StudioSync) {
      const stop = StudioSync.watch({
        scopes: ["protagonists", "preferences"],
        onRefresh: sync => {
          state.openingArchive = null;
          if (window.CodexSheet?.isOpen?.()) {
            return window.CodexSheet.refreshCurrent(sync);
          }
          return routeAndRender(sync);
        },
      });
      signal.addEventListener("abort", stop, { once: true });
      await stop.ready;
    }
    await routeAndRender();
  }

  window.MingdingProtagonist = Object.freeze({
    mount,
    renderProtagonistView: mount,
    openProtagonistInSheet,
    mountProtagonistInFocusFrame,
    renderMcpCard: parts.renderMcpCard,
    openCharacterPreview,
  });
})();
