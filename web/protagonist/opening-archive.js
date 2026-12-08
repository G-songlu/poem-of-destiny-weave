(function () {
  "use strict";
  const { proIcon, cleanText, asList, searchable, formatDate, copyText, openModal, confirmDialog, showToast } = window.MingdingProtagonistParts.core;

  const ARCHIVE_CATEGORIES = ["原创通用", "官方改写", "地区开局", "身份开局", "其他"];
  const STAGE_DEFAULTS = ["第一阶段", "第二阶段", "第三阶段", "第四阶段"];
  const MAX_ARC_BEATS = 4;

  function hooksToText(hooks) {
    if (Array.isArray(hooks)) {
      return hooks.map(cleanText).filter(Boolean).join("\n");
    }
    return cleanText(hooks);
  }

  function renderBeatRowHtml(beat, idx, esc) {
    const stageVal = cleanText(beat?.stage) || STAGE_DEFAULTS[idx] || `第 ${idx + 1} 阶段`;
    return `<div class="pro-beat-row" data-beat-row>
      <div class="pro-beat-row-head">
        <span class="pro-beat-index">主线阶段 ${idx + 1}</span>
        <button type="button" class="pro-partner-remove" data-remove-beat>移除此段</button>
      </div>
      <div class="pro-beat-grid">
        <label class="pro-deep-field">
          <span>阶段名</span>
          <input type="text" data-beat-field="stage" value="${esc(stageVal)}" placeholder="例如：第一阶段" maxlength="40">
        </label>
        <label class="pro-deep-field">
          <span>节点标题</span>
          <input type="text" data-beat-field="title" value="${esc(cleanText(beat?.title))}" placeholder="例如：落脚边镇与听闻异象" maxlength="80">
        </label>
      </div>
      <label class="pro-deep-field">
        <span>阶段焦点</span>
        <input type="text" data-beat-field="goal" value="${esc(cleanText(beat?.goal))}" placeholder="这一阶段主角自然关注的局势或目标">
      </label>
      <label class="pro-deep-field">
        <span>自然伏笔（多条可换行）</span>
        <textarea rows="2" data-beat-field="hooks" placeholder="随探索与传闻自然展开的线索，不强迫推进">${esc(hooksToText(beat?.hooks))}</textarea>
      </label>
      <label class="pro-deep-field">
        <span>自由退路</span>
        <input type="text" data-beat-field="exit_ramp" value="${esc(cleanText(beat?.exit_ramp))}" placeholder="若主角不想插手，也可顺理成章离开或转向的方向">
      </label>
    </div>`;
  }

  function mountBeatsEditor(dialog, initialBeats, esc) {
    const listEl = dialog.querySelector("[data-beats-list]");
    const addBtn = dialog.querySelector("[data-add-beat]");
    const countHint = dialog.querySelector("[data-beats-count]");

    const syncControls = () => {
      const rows = [...listEl.querySelectorAll("[data-beat-row]")];
      rows.forEach((row, idx) => {
        const badge = row.querySelector(".pro-beat-index");
        if (badge) badge.textContent = `主线阶段 ${idx + 1}`;
      });
      if (countHint) countHint.textContent = `${rows.length} / ${MAX_ARC_BEATS} 阶段`;
      if (addBtn) addBtn.disabled = rows.length >= MAX_ARC_BEATS;
    };

    const appendRow = (beat = {}) => {
      const rows = listEl.querySelectorAll("[data-beat-row]");
      if (rows.length >= MAX_ARC_BEATS) return null;
      const idx = rows.length;
      const tpl = document.createElement("template");
      tpl.innerHTML = renderBeatRowHtml(beat, idx, esc).trim();
      const node = tpl.content.firstElementChild;
      listEl.append(node);
      syncControls();
      return node;
    };

    asList(initialBeats).slice(0, MAX_ARC_BEATS).forEach(b => appendRow(b));
    syncControls();

    addBtn?.addEventListener("click", () => {
      const row = appendRow({});
      row?.querySelector('[data-beat-field="title"]')?.focus();
    });

    listEl.addEventListener("click", event => {
      const rmBtn = event.target.closest("[data-remove-beat]");
      if (!rmBtn) return;
      rmBtn.closest("[data-beat-row]")?.remove();
      syncControls();
    });

    return {
      collect() {
        const out = [];
        const rows = [...listEl.querySelectorAll("[data-beat-row]")];
        rows.forEach((row, idx) => {
          const read = name => cleanText(row.querySelector(`[data-beat-field="${name}"]`)?.value);
          const stage = read("stage") || STAGE_DEFAULTS[idx] || `第 ${idx + 1} 阶段`;
          const title = read("title");
          const goal = read("goal");
          const hooks = read("hooks");
          const exit_ramp = read("exit_ramp");
          if (!title && !goal && !hooks && !exit_ramp) return;
          out.push({ stage, title, goal, hooks, exit_ramp });
        });
        return out;
      },
    };
  }

  window.MingdingProtagonistParts.archive = function ({ state, request, signal, esc, query, views }) {
    function syncArchiveState(items) {
      const list = asList(items);
      state.openingArchive = { items: list };
      if (state.hubData?.stats) {
        state.hubData.stats.archive_count = list.length;
      }
      const officialTotal = Number.isFinite(state.officialCatalog?.total)
        ? state.officialCatalog.total
        : (state.hubData?.stats?.official_count ?? 0);
      const tabCountEl = document.querySelector("#pro-hub-tab-archive .pro-tab-count");
      if (tabCountEl) tabCountEl.textContent = String(list.length + officialTotal);
      const bannerArchiveStat = [...document.querySelectorAll(".pro-banner-stat")]
        .find(el => el.textContent.includes("通用开局模组"));
      if (bannerArchiveStat) {
        const strong = bannerArchiveStat.querySelector("strong");
        if (strong) strong.textContent = String(list.length);
      }
    }

    function openOpeningArchiveEditor(initial, trigger, panel) {
      const data = initial && typeof initial === "object" ? initial : {};
      const openingId = cleanText(data.opening_id);
      const isEdit = Boolean(openingId);
      const rawOriginMode = cleanText(data.origin_mode);
      const originMode = rawOriginMode === "official_remix"
        ? "official_based"
        : (rawOriginMode || (cleanText(data.base_official_name) ? "official_based" : "original"));
      const baseOfficialName = cleanText(data.base_official_name);
      const currentCategory = cleanText(data.category) || (originMode === "official_based" ? "官方改写" : "原创通用");
      const categoryOptions = ARCHIVE_CATEGORIES.includes(currentCategory)
        ? ARCHIVE_CATEGORIES
        : [currentCategory, ...ARCHIVE_CATEGORIES];
      const recLoc = cleanText(data.recommended_location || data.start_location || data.required_location);
      const recRace = cleanText(data.recommended_race || data.required_race);
      const recIdentity = cleanText(data.recommended_identity || data.required_identity);
      const tagsStr = asList(data.tags).map(cleanText).filter(Boolean).join("、");
      const initialBeats = asList(data.arc_beats);

      const modalTitle = isEdit
        ? "编辑通用开局模组"
        : (originMode === "official_based" ? "改写官方开局并收录" : "新建通用开局模组");

      openModal({
        title: modalTitle,
        commission: {edit: isEdit, title: originMode === "official_based" ? "和助手一起改写官方开局" : "和助手一起构思开局模组",
          prompt: `请与我${isEdit ? "修改档案馆中的通用开局模组「" + data.title + "」（" + openingId + "）" : baseOfficialName ? "以官方开局《" + baseOfficialName + "》为蓝本构思通用模组" : "构思一份通用开局模组"}。一起确定开场白、适用主控、同行伙伴与主线阶段后，整理并保存到开局模组档案馆。`},
        wide: true,
        trigger,
        bodyHtml: `
          <div class="pro-modal-form">
            ${baseOfficialName ? `
              <div class="pro-badge-row">
                <span class="pro-chip pro-chip--gold">改写蓝本：《${esc(baseOfficialName)}》</span>
              </div>
            ` : ""}
            <div class="pro-modal-grid-2">
              <label class="pro-deep-field">
                <span>模组标题（必填）</span>
                <input type="text" data-arch-ed-title value="${esc(cleanText(data.title))}" placeholder="例如：边陲商路夜宿" maxlength="80">
              </label>
              <label class="pro-deep-field">
                <span>分类</span>
                <select data-arch-ed-category aria-label="开局模组分类">
                  ${categoryOptions.map(cat => `<option value="${esc(cat)}"${cat === currentCategory ? " selected" : ""}>${esc(cat)}</option>`).join("")}
                </select>
              </label>
            </div>
            <label class="pro-deep-field">
              <span>标签（逗号或顿号分隔）</span>
              <input type="text" data-arch-ed-tags value="${esc(tagsStr)}" placeholder="例如：慢燃、边陲、学院、搭档同行">
            </label>
            <div class="pro-modal-grid-3">
              <label class="pro-deep-field">
                <span>推荐起始地点（选填）</span>
                <input type="text" data-arch-ed-location value="${esc(recLoc)}" placeholder="例如：白霜港">
              </label>
              <label class="pro-deep-field">
                <span>推荐种族（选填）</span>
                <input type="text" data-arch-ed-race value="${esc(recRace)}" placeholder="例如：人类 / 半精灵">
              </label>
              <label class="pro-deep-field">
                <span>推荐身份（选填）</span>
                <input type="text" data-arch-ed-identity value="${esc(recIdentity)}" placeholder="例如：流浪炼金学徒">
              </label>
            </div>
            <label class="pro-deep-field">
              <span>开场白正文</span>
              <small class="pro-field-note">可用 <code>&lt;user&gt;</code> 作为主角名占位，应用到任意主控时会自动换名</small>
              <textarea rows="8" data-arch-ed-greeting placeholder="写下可直接复用的通用开场白正文，需要主角名字的位置可写 <user>">${esc(cleanText(data.greeting_text))}</textarea>
            </label>
            <label class="pro-deep-field">
              <span>同行钩子（选填）</span>
              <textarea rows="2" data-arch-ed-companion placeholder="若带同行伙伴一起开局，伙伴如何自然切入开场">${esc(cleanText(data.companion_hooks))}</textarea>
            </label>
            <section class="pro-beats-editor" aria-label="前中期主线阶段编辑">
              <header class="pro-beats-editor-head">
                <div>
                  <strong>前中期主线阶段（选填）</strong>
                  <small>可自由增删 0–4 段自然伏笔与转向退路</small>
                </div>
                <span class="pro-chip" data-beats-count>${Math.min(initialBeats.length, MAX_ARC_BEATS)} / ${MAX_ARC_BEATS} 阶段</span>
              </header>
              <div class="pro-beats-list" data-beats-list></div>
              <div class="pro-beats-add-row">
                <button type="button" class="studio-action" data-add-beat>+ 添加主线阶段</button>
              </div>
            </section>
            <label class="pro-deep-field">
              <span>备注（选填）</span>
              <textarea rows="2" data-arch-ed-notes placeholder="简述适用角色风格、节奏或搭配建议">${esc(cleanText(data.notes))}</textarea>
            </label>
          </div>
        `,
        footerHtml: `
          <button type="button" data-modal-cancel>取消</button>
          <button type="button" class="primary" data-modal-save-archive>${isEdit ? "保存模组修改" : "保存并收录模组"}</button>
        `,
        onMount(dialog) {
          const beatsCtrl = mountBeatsEditor(dialog, initialBeats, esc);
          dialog.querySelector("[data-modal-cancel]")?.addEventListener("click", () => dialog.close());
          const saveBtn = dialog.querySelector("[data-modal-save-archive]");
          saveBtn?.addEventListener("click", async () => {
            const title = cleanText(dialog.querySelector("[data-arch-ed-title]")?.value);
            if (!title) {
              showToast("请填写开局模组标题。", "error");
              dialog.querySelector("[data-arch-ed-title]")?.focus();
              return;
            }
            const category = cleanText(dialog.querySelector("[data-arch-ed-category]")?.value) || "原创通用";
            const rawTags = cleanText(dialog.querySelector("[data-arch-ed-tags]")?.value);
            const tags = rawTags ? rawTags.split(/[,，、]+/u).map(cleanText).filter(Boolean) : [];
            const payload = {
              ...(openingId ? { opening_id: openingId } : {}),
              title,
              category,
              tags,
              recommended_location: cleanText(dialog.querySelector("[data-arch-ed-location]")?.value),
              recommended_race: cleanText(dialog.querySelector("[data-arch-ed-race]")?.value),
              recommended_identity: cleanText(dialog.querySelector("[data-arch-ed-identity]")?.value),
              greeting_text: cleanText(dialog.querySelector("[data-arch-ed-greeting]")?.value),
              companion_hooks: cleanText(dialog.querySelector("[data-arch-ed-companion]")?.value),
              arc_beats: beatsCtrl.collect(),
              notes: cleanText(dialog.querySelector("[data-arch-ed-notes]")?.value),
              origin_mode: originMode,
              ...(baseOfficialName ? { base_official_name: baseOfficialName } : {}),
            };

            saveBtn.disabled = true;
            try {
              const res = await request("protagonist/action", {
                method: "POST",
                signal,
                body: {
                  action: "save_to_opening_archive",
                  data: payload,
                },
              });
              syncArchiveState(res?.items);
              showToast(isEdit ? `已保存开局模组《${title}》。` : `已新建并收录开局模组《${title}》。`, "success");
              dialog.close();
              if (panel?.isConnected) renderArchiveHubPanel(panel);
              if (res.opening) openArchiveDetailModal(res.opening, trigger?.isConnected ? trigger : panel, panel);
            } catch (err) {
              showToast(err?.message || "保存开局模组失败，请重试。", "error");
            } finally {
              if (saveBtn.isConnected) saveBtn.disabled = false;
            }
          });
        },
      });
    }

    function renderArchiveHubPanel(panel) {
      const archiveItems = asList(state.openingArchive?.items);
      const catalog = state.officialCatalog;
      const officialList = asList(catalog?.backgrounds);
      const totalOfficial = Number.isFinite(catalog?.total) ? catalog.total : officialList.length;
      const supportedCount = catalog?.supportCounts?.supported ?? officialList.filter(b => b.eventSupport?.status === "supported").length;
      const bareHookCount = catalog?.supportCounts?.bare_hook ?? Math.max(0, totalOfficial - supportedCount);
      const supportedPct = totalOfficial > 0 ? Math.round((supportedCount / totalOfficial) * 100) : 0;

      const allTags = [...new Set(archiveItems.flatMap(item => asList(item.tags).map(cleanText).filter(Boolean)))];
      if (state.archiveTag !== "all" && !allTags.includes(state.archiveTag)) {
        state.archiveTag = "all";
      }
      const categories = asList(catalog?.categories).length
        ? catalog.categories
        : [...new Set(officialList.map(b => cleanText(b.category)).filter(Boolean))];
      const categoryCounts = catalog?.categoryCounts || {};

      panel.innerHTML = `
        <section class="pro-archive-section" aria-labelledby="pro-sec-personal">
          <header class="pro-section-head">
            <div class="pro-causal-section-title">
              <h2 id="pro-sec-personal">${proIcon("scroll", 18, "pro-section-icon")}<span>我沉淀的通用开局模组</span><span class="pro-tab-count">${archiveItems.length}</span></h2>
              <span class="pro-section-sub">存为通用开局模板：换新主角开档时自动替换主角名，直接套用</span>
            </div>
            <button type="button" class="studio-action studio-action--primary" data-new-opening-archive>${proIcon("quill", 15)}<span>+ 新建开局模组</span></button>
          </header>
          ${archiveItems.length ? `
            <div class="pro-roster-tools">
              <label class="pro-search-field">
                <span>搜索模组</span>
                <input type="search" data-archive-search placeholder="标题、分类、标签或推荐地点" value="${esc(state.archiveQuery)}" autocomplete="off">
              </label>
              ${allTags.length ? `<div class="pro-pill-group" role="group" aria-label="按标签筛选开局模组">
                <button type="button" data-archive-tag="all" aria-pressed="${state.archiveTag === "all"}">全部</button>
                ${allTags.map(tag => `<button type="button" data-archive-tag="${esc(tag)}" aria-pressed="${state.archiveTag === tag}">${esc(tag)}</button>`).join("")}
              </div>` : ""}
            </div>
            <div class="pro-archive-grid" data-archive-grid></div>
          ` : `
            <div class="pro-archive-empty">
              尚未收录个人通用开局模组。点击右上角 <strong>「+ 新建开局模组」</strong> 即可自由撰写，也可在下方官方预设开局图鉴中一键改写收录，或在任意主控详卡的 <strong>「开场白与主线骨架」</strong> 中收入档案馆。
            </div>
          `}
        </section>

        <section class="pro-archive-section" aria-labelledby="pro-sec-official">
          <header class="pro-section-head">
            <h2 id="pro-sec-official">${proIcon("compass", 18, "pro-section-icon")}<span>官方预设开局图鉴</span><span class="pro-tab-count">${totalOfficial}</span></h2>
            <span class="pro-section-sub">${catalog?.sourceVersion ? `对齐官方自定义开局 v${esc(catalog.sourceVersion)} · ` : ""}只读对照本机世界书与 DLC 事件链支撑度，支持一键以此底本改写收录</span>
          </header>
          ${catalog ? `
            <div class="pro-filter-bar">
              <div class="pro-eco-meter">
                <div class="pro-eco-meter-head">
                  <span>本机事件链生态对照：<strong style="color:var(--destiny-green)">${supportedCount} 条事件链支撑</strong> · <strong style="color:var(--destiny-amber)">${bareHookCount} 条裸钩子（缺后续）</strong></span>
                  <span>支撑率 ${supportedPct}%</span>
                </div>
                <div class="pro-eco-meter-track" aria-hidden="true">
                  <div class="pro-eco-meter-fill" style="inline-size:${supportedPct}%"></div>
                  <div class="pro-eco-meter-bare"></div>
                </div>
              </div>
              <div class="pro-filter-row">
                <div class="pro-pill-group" role="group" aria-label="官方开局分类筛选">
                  <button type="button" data-official-cat="all" aria-pressed="${state.officialCategory === "all"}">全部 (${totalOfficial})</button>
                  ${categories.map(cat => {
                    const count = categoryCounts[cat] ?? officialList.filter(b => b.category === cat).length;
                    return `<button type="button" data-official-cat="${esc(cat)}" aria-pressed="${state.officialCategory === cat}">${esc(cat)} (${count})</button>`;
                  }).join("")}
                </div>
              </div>
              <div class="pro-filter-row">
                <div class="pro-pill-group" role="group" aria-label="事件链支撑筛选">
                  <button type="button" data-official-support="all" aria-pressed="${state.officialSupport === "all"}">全部</button>
                  <button type="button" data-official-support="supported" aria-pressed="${state.officialSupport === "supported"}">
                    <span class="pro-chip-dot" style="color:var(--destiny-green)"></span>有本机事件链支撑 (${supportedCount})
                  </button>
                  <button type="button" data-official-support="bare_hook" aria-pressed="${state.officialSupport === "bare_hook"}">
                    <span class="pro-chip-dot" style="color:var(--destiny-amber)"></span>裸钩子 · 缺后续 (${bareHookCount})
                  </button>
                </div>
                <label class="pro-search-field">
                  <span>检索开局</span>
                  <input type="search" data-official-search placeholder="开局名、作者、门槛或关联事件" value="${esc(state.officialQuery)}" autocomplete="off">
                </label>
              </div>
            </div>
            <div class="pro-official-grid" data-official-grid></div>
          ` : `<div class="pro-archive-empty">暂时无法读取离线官方开局图鉴。</div>`}
        </section>
      `;

      panel.querySelector("[data-new-opening-archive]")?.addEventListener("click", event => {
        openOpeningArchiveEditor({ category: "原创通用", origin_mode: "original" }, event.currentTarget, panel);
      });

      /* 渲染个人沉淀开局 */
      if (archiveItems.length) {
        const archiveGrid = panel.querySelector("[data-archive-grid]");
        const paintArchive = () => {
          const q = searchable(state.archiveQuery).trim();
          const terms = q ? q.split(/\s+/u) : [];
          const matched = archiveItems.filter(item => {
            if (state.archiveTag !== "all" && !asList(item.tags).includes(state.archiveTag)) return false;
            if (!terms.length) return true;
            const recLoc = cleanText(item.recommended_location || item.start_location || item.required_location);
            const recRace = cleanText(item.recommended_race || item.required_race);
            const recIdentity = cleanText(item.recommended_identity || item.required_identity);
            const hay = searchable([
              item.title, item.category, asList(item.tags).join(" "), recLoc,
              recRace, recIdentity, item.greeting_text, item.base_official_name,
            ].join(" "));
            return terms.every(t => hay.includes(t));
          });
          if (!matched.length) {
            archiveGrid.innerHTML = `<p class="quiet">没有匹配的通用开局模组。</p>`;
            return;
          }
          archiveGrid.innerHTML = matched.map(item => {
            const autoRename = String(item.greeting_text || "").includes("<user>");
            const beatsCount = asList(item.arc_beats).length;
            const recLoc = cleanText(item.recommended_location || item.start_location || item.required_location);
            const recRace = cleanText(item.recommended_race || item.required_race);
            const recIdentity = cleanText(item.recommended_identity || item.required_identity);
            const recMeta = [
              recLoc ? `起点：${recLoc}` : "",
              recRace ? `种族：${recRace}` : "",
              recIdentity ? `身份：${recIdentity}` : "",
            ].filter(Boolean);
            const eventHref = item.linked_event_dossier_id
              ? `/?${query({ dossier: item.linked_event_dossier_id, view: "graph" })}`
              : "";
            return `<article class="pro-archive-card">
              <header class="pro-archive-card-head">
                <h3>${esc(item.title || "未命名开局")}</h3>
                <div class="pro-badge-row">
                  ${item.category ? `<span class="pro-chip pro-chip--gold">${esc(item.category)}</span>` : ""}
                  ${autoRename ? `<span class="pro-chip pro-chip--green">通用开局模板 · 自动替换主角名</span>` : ""}
                  ${item.base_official_name ? `<span class="pro-chip">改写自《${esc(item.base_official_name)}》</span>` : ""}
                </div>
              </header>
              ${recMeta.length ? `<div class="pro-archive-meta">${recMeta.map(m => `<span>${esc(m)}</span>`).join("")}</div>` : ""}
              ${asList(item.tags).length ? `<div class="pro-badge-row">${asList(item.tags).map(t => `<span class="pro-chip">${esc(t)}</span>`).join("")}</div>` : ""}
              ${item.greeting_text ? `<p class="pro-archive-excerpt">${esc(item.greeting_text)}</p>` : ""}
              <div class="pro-archive-meta">
                ${beatsCount ? `<span>含 ${beatsCount} 段前中期主线骨架</span>` : ""}
                ${item.source_protagonist_name ? `<span>源于：${esc(item.source_protagonist_name)}</span>` : ""}
                ${item.updated_at ? `<span>${esc(formatDate(item.updated_at))}</span>` : ""}
              </div>
              <div class="pro-card-actions">
                <button type="button" class="studio-action pro-compact-btn" data-read-archive="${esc(item.opening_id)}">${proIcon("book", 13)}<span>阅览全文与主线</span></button>
                <button type="button" class="studio-action pro-compact-btn" data-edit-opening-archive="${esc(item.opening_id)}">${proIcon("quill", 13)}<span>编辑</span></button>
                <button type="button" class="studio-action pro-compact-btn" data-copy-archive="${esc(item.opening_id)}">${proIcon("copy", 13)}<span>复制开场白</span></button>
                ${eventHref ? `<a class="studio-action pro-compact-btn" href="${esc(eventHref)}">${proIcon("graph", 14)}<span>关联事件链</span></a>` : ""}
                <button type="button" class="studio-action studio-action--danger pro-compact-btn pro-archive-delete-btn" data-delete-archive="${esc(item.opening_id)}">${proIcon("trash", 14)}<span>删除模组</span></button>
              </div>
            </article>`;
          }).join("");

          for (const btn of archiveGrid.querySelectorAll("[data-read-archive]")) {
            btn.addEventListener("click", () => {
              const item = archiveItems.find(x => x.opening_id === btn.dataset.readArchive);
              if (item) openArchiveDetailModal(item, btn, panel);
            });
          }
          for (const btn of archiveGrid.querySelectorAll("[data-edit-opening-archive]")) {
            btn.addEventListener("click", () => {
              const item = archiveItems.find(x => x.opening_id === btn.dataset.editOpeningArchive);
              if (item) openOpeningArchiveEditor(item, btn, panel);
            });
          }
          for (const btn of archiveGrid.querySelectorAll("[data-copy-archive]")) {
            btn.addEventListener("click", () => {
              const item = archiveItems.find(x => x.opening_id === btn.dataset.copyArchive);
              if (item) copyText(item.greeting_text, `《${item.title}》开场白`);
            });
          }
          for (const btn of archiveGrid.querySelectorAll("[data-delete-archive]")) {
            btn.addEventListener("click", async () => {
              const openingId = btn.dataset.deleteArchive;
              const item = archiveItems.find(x => x.opening_id === openingId);
              if (!item) return;
              const ok = await confirmDialog({
                title: "删除通用开局模组？",
                message: `确定永久删除自建开局模组《${item.title || openingId}》？此操作无法撤销（不影响官方预设开局图鉴或已套用的主控档案）。`,
                confirmLabel: "删除模组",
                danger: true,
                trigger: btn,
              });
              if (!ok) return;
              btn.disabled = true;
              try {
                const res = await request("protagonist/action", {
                  method: "POST",
                  signal,
                  body: { action: "delete_opening_archive", openingId },
                });
                syncArchiveState(res?.items);
                showToast(`已删除开局模组《${item.title || openingId}》。`, "success");
                renderArchiveHubPanel(panel);
              } catch (err) {
                btn.disabled = false;
                showToast(err?.message || "删除开局模组失败，请重试。", "error");
              }
            });
          }
        };

        const searchInput = panel.querySelector("[data-archive-search]");
        searchInput?.addEventListener("input", () => {
          state.archiveQuery = searchInput.value;
          paintArchive();
        });
        for (const btn of panel.querySelectorAll("[data-archive-tag]")) {
          btn.addEventListener("click", () => {
            state.archiveTag = btn.dataset.archiveTag;
            for (const b of panel.querySelectorAll("[data-archive-tag]")) {
              b.setAttribute("aria-pressed", String(b.dataset.archiveTag === state.archiveTag));
            }
            paintArchive();
          });
        }
        paintArchive();
      }

      /* 渲染官方预设开局图鉴 */
      if (catalog) {
        const officialGrid = panel.querySelector("[data-official-grid]");
        const paintOfficial = () => {
          const q = searchable(state.officialQuery).trim();
          const terms = q ? q.split(/\s+/u) : [];
          const matched = officialList.filter(item => {
            if (state.officialCategory !== "all" && item.category !== state.officialCategory) return false;
            const sup = item.eventSupport?.status || "bare_hook";
            if (state.officialSupport !== "all" && sup !== state.officialSupport) return false;
            if (!terms.length) return true;
            const evNames = asList(item.eventSupport?.matchedEvents).map(e => e.title).join(" ");
            const hay = searchable([
              item.name, item.category, item.author, item.description,
              item.requiredIdentity, item.requiredRace, item.requiredLocation, evNames,
            ].join(" "));
            return terms.every(t => hay.includes(t));
          });
          if (!matched.length) {
            officialGrid.innerHTML = `<p class="quiet">没有符合当前筛选条件的官方开局条目。</p>`;
            return;
          }
          officialGrid.innerHTML = matched.map((item, idx) => {
            const sup = item.eventSupport?.status === "supported" ? "supported" : "bare_hook";
            const evs = asList(item.eventSupport?.matchedEvents);
            const reqs = [
              item.requiredIdentity ? `身份：${item.requiredIdentity}` : "",
              item.requiredRace ? `种族：${item.requiredRace}` : "",
              item.requiredLocation ? `地点：${item.requiredLocation}` : "",
            ].filter(Boolean);
            return `<button type="button" class="pro-official-card" data-official-idx="${idx}" data-official-id="${esc(item.id || item.name)}" data-support="${sup}">
              <div class="pro-official-card-top">
                <span class="pro-official-card-title">${esc(item.name)}</span>
                <span class="pro-chip ${sup === "supported" ? "pro-chip--green" : "pro-chip--amber"}">
                  <span class="pro-chip-dot" aria-hidden="true"></span>${sup === "supported" ? "事件链支撑" : "裸钩子 · 缺后续"}
                </span>
              </div>
              <div class="pro-badge-row">
                ${item.category ? `<span class="pro-chip">${esc(item.category)}</span>` : ""}
                ${item.author ? `<span class="pro-chip pro-chip--gold">作者：${esc(item.author)}</span>` : ""}
                ${reqs.map(r => `<span class="pro-chip">${esc(r)}</span>`).join("")}
              </div>
              <p class="pro-official-desc">${esc(item.description || "")}</p>
              <div class="pro-official-events">
                ${evs.length
                  ? `<span>命中事件：${evs.slice(0, 2).map(e => esc(e.title)).join("、")}${evs.length > 2 ? ` 等 ${evs.length} 条` : ""}</span>`
                  : `<span>本机暂无配套事件链 · 适合自建后续或改写</span>`}
              </div>
            </button>`;
          }).join("");

          for (const card of officialGrid.querySelectorAll("[data-official-id]")) {
            card.addEventListener("click", () => {
              const targetId = card.dataset.officialId;
              const item = matched.find(b => (b.id || b.name) === targetId);
              if (item) openOfficialDetailModal(item, card, panel);
            });
          }
        };

        for (const btn of panel.querySelectorAll("[data-official-cat]")) {
          btn.addEventListener("click", () => {
            state.officialCategory = btn.dataset.officialCat;
            for (const b of panel.querySelectorAll("[data-official-cat]")) {
              b.setAttribute("aria-pressed", String(b.dataset.officialCat === state.officialCategory));
            }
            paintOfficial();
          });
        }
        for (const btn of panel.querySelectorAll("[data-official-support]")) {
          btn.addEventListener("click", () => {
            state.officialSupport = btn.dataset.officialSupport;
            for (const b of panel.querySelectorAll("[data-official-support]")) {
              b.setAttribute("aria-pressed", String(b.dataset.officialSupport === state.officialSupport));
            }
            paintOfficial();
          });
        }
        const searchInput = panel.querySelector("[data-official-search]");
        searchInput?.addEventListener("input", () => {
          state.officialQuery = searchInput.value;
          paintOfficial();
        });

        paintOfficial();
      }
    }

    async function chooseProtagonist(item, trigger) {
      try {
        const data = await request("protagonists", {signal});
        const locals = asList(data.protagonists);
        openModal({title: "套用到已有主控", trigger,
          bodyHtml: locals.length ? `<p>将《${esc(item.title)}》套用为所选主控的开局，原先的开局可在修订历史里查看。</p>
            <label class="pro-deep-field">选择主控<select data-apply-protagonist>${locals.map(p =>
              `<option value="${esc(p.protagonist_id)}">${esc(p.name)}</option>`).join("")}</select></label>` :
            "<p>尚无本地主控编辑稿。返回模组可让助手以此开新主控。</p>",
          footerHtml: locals.length ? '<button type="button" class="studio-action studio-action--primary" data-apply-to-protagonist>确认套用</button>' : "",
          onMount(dialog) {
            const button = dialog.querySelector("[data-apply-to-protagonist]");
            if (!button) return;
            button.onclick = async () => {
              if (button.disabled) return;
              const pid = dialog.querySelector("select").value;
              const p = locals.find(row => row.protagonist_id === pid);
              button.disabled = true;
              try {
                await request("protagonist/action", {signal, body:{action:"apply_opening_archive", protagonistId:pid, openingId:item.opening_id, expectedRevision:p.revision}});
                dialog.close();
                trigger.closest("dialog")?.close();
                if (window.CodexSheet && typeof views.openProtagonistSheet === "function") {
                  views.openProtagonistSheet({ protagonistId: pid, tab: "opening" }, { baseUrl: location.href });
                } else {
                  views.updateUrl({protagonist:pid, tab:"opening"});
                  await views.renderDetailPage(pid);
                }
              } catch (error) { showToast(error.message, "error"); button.disabled = false; }
            };
          },
        });
      } catch (error) { showToast(error.message, "error"); }
    }

    function openArchiveDetailModal(item, trigger, panel) {
      const beats = asList(item.arc_beats);
      const autoRename = String(item.greeting_text || "").includes("<user>");
      const eventHref = item.linked_event_dossier_id
        ? `/?${query({ dossier: item.linked_event_dossier_id, view: "graph" })}`
        : "";
      openModal({
        title: item.title || "通用开局模组",
        wide: true,
        trigger,
        bodyHtml: `
          <div class="pro-badge-row">
            ${item.category ? `<span class="pro-chip pro-chip--gold">${esc(item.category)}</span>` : ""}
            ${autoRename ? `<span class="pro-chip pro-chip--green">自动替换主角名（换新主角可直接套用）</span>` : ""}
            ${item.base_official_name ? `<span class="pro-chip">蓝本：《${esc(item.base_official_name)}》</span>` : ""}
            ${asList(item.tags).map(t => `<span class="pro-chip">${esc(t)}</span>`).join("")}
          </div>
          ${item.notes ? `<p class="pro-prose" style="color:var(--destiny-muted)">${esc(item.notes)}</p>` : ""}
          <div class="pro-dialog-reading">${esc(item.greeting_text || "（暂无开场白正文）")}</div>
          ${cleanText(item.companion_hooks) ? `
            <section class="pro-companion-hook" aria-label="同行钩子">
              <h3>同行钩子</h3>
              <p class="pro-prose">${esc(cleanText(item.companion_hooks))}</p>
            </section>
          ` : ""}
          ${beats.length ? `
            <div class="pro-arc-section">
              <h3 style="font-family:var(--destiny-serif);color:var(--destiny-heading)">前中期主线骨架（${beats.length} 阶段）</h3>
              <div class="pro-arc-timeline">${beats.map((b, i) => views.renderArcCardHtml(b, i)).join("")}</div>
            </div>
          ` : ""}
        `,
        footerHtml: `
          ${eventHref ? `<a class="studio-action" href="${esc(eventHref)}">${proIcon("graph", 15)}<span>前往关联事件档案</span></a>` : ""}
          <button type="button" class="studio-action" data-apply-archive-to-existing>${proIcon("adopt", 14)}套用到已有主控</button>
          ${StudioPrompt.button("让助手以此开新主控", `请读取通用开局模组《${item.title}》（${item.opening_id}），和我构思适合这一开局的新主控，定稿后建立主控档案并套用该模组。`)}
          <button type="button" class="studio-action" data-modal-edit-archive>${proIcon("quill", 14)}<span>编辑</span></button>
          <button type="button" class="studio-action studio-action--primary primary" data-modal-copy-greeting>${proIcon("copy", 14)}<span>一键复制开场白</span></button>
          <button type="button" data-modal-close>关闭</button>
        `,
        onMount(dialog) {
          dialog.querySelector("[data-apply-archive-to-existing]").onclick = event => chooseProtagonist(item, event.currentTarget);
          dialog.querySelector("[data-modal-edit-archive]")?.addEventListener("click", () => {
            dialog.close();
            openOpeningArchiveEditor(item, trigger, panel);
          });
          dialog.querySelector("[data-modal-copy-greeting]")?.addEventListener("click", () => {
            copyText(item.greeting_text, `《${item.title}》开场白`);
          });
          dialog.querySelector("[data-modal-close]")?.addEventListener("click", () => dialog.close());
        },
      });
    }

    function openOfficialDetailModal(item, trigger, panel) {
      const sup = item.eventSupport?.status === "supported" ? "supported" : "bare_hook";
      const evs = asList(item.eventSupport?.matchedEvents);
      const reqs = [
        item.requiredIdentity ? ["限定身份", item.requiredIdentity] : null,
        item.requiredRace ? ["限定种族", item.requiredRace] : null,
        item.requiredLocation ? ["限定地点", item.requiredLocation] : null,
      ].filter(Boolean);
      openModal({
        title: `《${item.name}》`,
        wide: true,
        trigger,
        bodyHtml: `
          <div class="pro-badge-row">
            <span class="pro-chip ${sup === "supported" ? "pro-chip--green" : "pro-chip--amber"}">
              <span class="pro-chip-dot" aria-hidden="true"></span>${sup === "supported" ? "有本机事件链支撑" : "裸钩子 · 缺后续事件链"}
            </span>
            ${item.category ? `<span class="pro-chip">${esc(item.category)}</span>` : ""}
            ${item.author ? `<span class="pro-chip pro-chip--gold">署名作者：${esc(item.author)}</span>` : ""}
          </div>
          ${reqs.length ? `<dl class="pro-dl">${reqs.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>` : ""}
          <div class="pro-dialog-reading">${esc(item.description || "")}</div>
          <section style="display:grid;gap:.45rem">
            <h3 style="font-family:var(--destiny-serif);color:var(--destiny-heading);font-size:.98rem">本机事件链核验</h3>
            ${item.eventSupport?.note ? `<p class="pro-prose" style="color:var(--destiny-muted);font-size:.86rem">${esc(item.eventSupport.note)}</p>` : ""}
            ${evs.length ? `<ul class="pro-dialog-events">${evs.map(ev => {
              const link = ev.sourceRef ? `/?${query({ sourceRef: ev.sourceRef })}` : "";
              return `<li>
                <span><strong>${esc(ev.title)}</strong>${ev.sourceLabel ? ` · <span style="color:var(--destiny-muted)">${esc(ev.sourceLabel)}</span>` : ""}</span>
                ${link ? `<a class="studio-action" href="${esc(link)}" target="_blank" rel="noopener">${proIcon("external", 14)}<span>查看来源条目</span></a>` : ""}
              </li>`;
            }).join("")}</ul>` : `<p class="quiet" style="font-size:.86rem">本机已装世界书与 DLC 中暂未检测到专属承接事件条目，非常适合点击下方按钮以此底本改写并收录。</p>`}
          </section>
          <p class="pro-roster-note">提示：可直接点击下方「以此底本改写并收录」在线改写存入个人模组库，或在聊天里让助手结合你的主控定制开局。</p>
        `,
        footerHtml: `
          <button type="button" class="studio-action" data-modal-copy-official>${proIcon("copy", 14)}<span>复制原开局文案</span></button>
          <button type="button" class="studio-action studio-action--primary" data-remix-official-opening>${proIcon("quill", 14)}<span>以此底本改写并收录</span></button>
          <button type="button" data-modal-close>关闭</button>
        `,
        onMount(dialog) {
          dialog.querySelector("[data-modal-copy-official]")?.addEventListener("click", () => {
            copyText(item.description, `《${item.name}》原开局文案`);
          });
          dialog.querySelector("[data-remix-official-opening]")?.addEventListener("click", () => {
            const bgName = cleanText(item.name);
            const initialRemix = {
              title: `${bgName}（改写）`,
              category: "官方改写",
              origin_mode: "official_based",
              base_official_name: bgName,
              recommended_location: cleanText(item.requiredLocation),
              recommended_race: cleanText(item.requiredRace),
              recommended_identity: cleanText(item.requiredIdentity),
              greeting_text: cleanText(item.openingPrompt || item.description || ""),
              tags: [cleanText(item.category), "官方改写"].filter(Boolean),
              notes: item.author ? `改写自官方预设开局《${bgName}》（原作者：${item.author}）` : `改写自官方预设开局《${bgName}》`,
            };
            dialog.close();
            openOpeningArchiveEditor(initialRemix, trigger, panel);
          });
          dialog.querySelector("[data-modal-close]")?.addEventListener("click", () => dialog.close());
        },
      });
    }

    return { renderArchiveHubPanel, openArchiveDetailModal };
  };
})();
