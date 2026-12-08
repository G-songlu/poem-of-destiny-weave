(function () {
  "use strict";
  const { ORIGIN_LABELS, proIcon, cleanText, asList, showToast, openModal, confirmDialog } = window.MingdingProtagonistParts.core;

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
          <input type="text" data-beat-field="title" value="${esc(cleanText(beat?.title))}" placeholder="例如：站稳脚跟与初探风声" maxlength="80">
        </label>
      </div>
      <label class="pro-deep-field">
        <span>阶段焦点</span>
        <input type="text" data-beat-field="goal" value="${esc(cleanText(beat?.goal))}" placeholder="这一阶段主角自然关注的局势或目标">
      </label>
      <label class="pro-deep-field">
        <span>自然伏笔（多条可换行）</span>
        <textarea rows="2" data-beat-field="hooks" placeholder="不靠 NPC 催促、随日常探索自然冒头的线索或传闻">${esc(hooksToText(beat?.hooks))}</textarea>
      </label>
      <label class="pro-deep-field">
        <span>自由退路 / 转向出口</span>
        <input type="text" data-beat-field="exit_ramp" value="${esc(cleanText(beat?.exit_ramp))}" placeholder="若主角不想插手，依然可以顺理成章转向的方向">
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

  window.MingdingProtagonistParts.opening = function ({ state, request, signal, esc, query, views }) {
    function renderArcCardHtml(beat, idx) {
      const hooks = Array.isArray(beat.hooks)
        ? beat.hooks.map(cleanText).filter(Boolean)
        : cleanText(beat.hooks)
          ? cleanText(beat.hooks).split(/\r?\n/).map(cleanText).filter(Boolean)
          : [];
      return `<article class="pro-arc-card">
        <header class="pro-arc-card-top">
          <span class="pro-chip pro-chip--gold">${esc(beat.stage || `阶段 ${idx + 1}`)}</span>
          <h3>${esc(beat.title || `第 ${idx + 1} 阶段`)}</h3>
        </header>
        ${beat.goal ? `<p class="pro-prose"><strong>阶段目标：</strong>${esc(beat.goal)}</p>` : ""}
        ${hooks.length ? `<ul class="pro-arc-hooks">${hooks.map(h => `<li>${esc(h)}</li>`).join("")}</ul>` : ""}
        ${beat.exit_ramp ? `<div class="pro-exit-ramp">
          <strong>自由退路 / 转向出口</strong>
          <span>${esc(beat.exit_ramp)}</span>
        </div>` : ""}
      </article>`;
    }

    function renderOpeningTab(panel, detail) {
      const p = detail.protagonist;
      const op = p.opening || {};
      const originMode = cleanText(op.origin_mode) || "original";
      let originBadge = ORIGIN_LABELS[originMode] || "原创开场白";
      if ((originMode === "official_based" || originMode === "official_remix") && op.base_official_name) {
        originBadge = `改写自官方 · 《${op.base_official_name}》`;
      }
      const greeting = cleanText(op.greeting_text);
      const beats = asList(op.arc_beats);
      const linkedEvent = detail.linkedEvent || (op.linked_event_dossier_id
        ? { dossier_id: op.linked_event_dossier_id, title: "关联事件档案", url: `/?${query({ dossier: op.linked_event_dossier_id, view: "graph" })}` }
        : null);

      panel.innerHTML = `
        <div class="pro-opening-toolbar">
          <div class="pro-badge-row">
            <span class="pro-chip pro-chip--gold">${esc(originBadge)}</span>
            ${cleanText(op.title) ? `<span class="pro-chip">${esc(cleanText(op.title))}</span>` : ""}
            ${op.archived_opening_id ? `<span class="pro-chip pro-chip--green">已收录开局档案馆</span>` : ""}
          </div>
          <div class="pro-toolbar-actions">
            <button type="button" class="studio-action" data-edit-pro-opening>${proIcon("quill", 14)}<span>编辑开场白与主线</span></button>
            <button type="button" class="studio-action" data-save-archive>${proIcon("book", 14)}<span>收入开局档案馆</span></button>
            <button type="button" class="studio-action" data-apply-archive>${proIcon("compass", 14)}<span>套用档案馆模组</span></button>
            ${linkedEvent
              ? `<a class="studio-action studio-action--primary" href="${esc(linkedEvent.url)}">${proIcon("graph", 15)}<span>前往关联事件档案</span></a>`
              : `<button type="button" class="studio-action studio-action--primary" data-spawn-event>${proIcon("graph", 14)}<span>派生到事件档案</span></button>`}
          </div>
        </div>

        ${views.openingTexts(greeting, op.first_ai_reply)}

        ${op.companion_hooks ? `
          <section class="pro-companion-hook" aria-label="同行伙伴在场钩子">
            <h3>同行伙伴在场钩子</h3>
            <p class="pro-prose">${esc(op.companion_hooks)}</p>
          </section>
        ` : ""}

        <section class="pro-arc-section" aria-labelledby="pro-arc-title">
          <header class="pro-section-head">
            <h2 id="pro-arc-title">${proIcon("scroll", 18, "pro-section-icon")}<span>前中期主线骨架</span><span class="pro-tab-count">${beats.length}</span></h2>
            <span class="pro-section-sub">仅作自然伏笔与方向参考，附自由退路 · 不让 NPC 强行催促剧情</span>
          </header>
          ${beats.length
            ? `<div class="pro-arc-timeline">${beats.map((b, i) => renderArcCardHtml(b, i)).join("")}</div>`
            : `<div class="pro-archive-empty">尚未记录前中期主线骨架。可点击上方「编辑开场白与主线」直接填写，或在聊天里让助手按开局与近期剧情梳理脉络。</div>`}
        </section>
      `;

      views.bindOpeningCopy(panel, greeting, op.first_ai_reply);

      panel.querySelector("[data-edit-pro-opening]")?.addEventListener("click", event => {
        openOpeningEditorModal(p, event.currentTarget);
      });

      panel.querySelector("[data-save-archive]")?.addEventListener("click", event => {
        openSaveArchiveModal(p, event.currentTarget);
      });

      panel.querySelector("[data-apply-archive]")?.addEventListener("click", event => {
        openApplyArchiveModal(p, event.currentTarget);
      });

      panel.querySelector("[data-spawn-event]")?.addEventListener("click", async event => {
        const btn = event.currentTarget;
        const ok = await confirmDialog({
          title: "派生开局主线到事件档案",
          message: "将依据当前主控的开场白与前中期主线骨架，在「事件档案」生成一份可双向直达的事件草稿档案。是否立即派生？",
          confirmLabel: "派生事件档案",
          trigger: btn,
        });
        if (!ok) return;
        btn.disabled = true;
        try {
          await views.runAction({
            action: "spawn_event_dossier",
            protagonistId: p.protagonist_id,
            expectedRevision: p.revision,
          }, "已派生至事件档案，可点击右上角按钮直接前往。");
        } finally {
          btn.disabled = false;
        }
      });
    }

    function openOpeningEditorModal(p, trigger) {
      const op = p.opening || {};
      const initialBeats = asList(op.arc_beats);

      openModal({
        title: "编辑开场白与主线",
        commission: {edit: Boolean(op.greeting_text || initialBeats.length || op.title), title: "和助手一起写开场白",
          prompt: `请读取主控「${p.name}」（${p.protagonist_id}）的开局，和我打磨开场白、同行伙伴如何登场、前中期主线与退路。定稿后更新这份主控档案。`},
        wide: true,
        trigger,
        bodyHtml: `
          <div class="pro-modal-form">
            <label class="pro-deep-field">
              <span>开局标题</span>
              <input type="text" data-op-title value="${esc(cleanText(op.title))}" placeholder="例如：霜港初雪与旧信" maxlength="80">
            </label>
            <label class="pro-deep-field">
              <span>开场白正文</span>
              <textarea rows="8" data-op-greeting placeholder="写下这段旅程的开篇情景、主角当下处境与环境氛围">${esc(cleanText(op.greeting_text))}</textarea>
            </label>
            <label class="pro-deep-field">
              <span>AI 首轮承接（选填）</span>
              <textarea rows="4" data-op-first-reply placeholder="若希望记录或预设酒馆第一楼的开篇承接，可在此填写">${esc(cleanText(op.first_ai_reply))}</textarea>
            </label>
            <label class="pro-deep-field">
              <span>同行在场钩子（选填）</span>
              <textarea rows="3" data-op-companion placeholder="说明同行伙伴在开场时的位置、动作或自然搭话的契机">${esc(cleanText(op.companion_hooks))}</textarea>
            </label>
            <section class="pro-beats-editor" aria-label="前中期主线阶段编辑">
              <header class="pro-beats-editor-head">
                <div>
                  <strong>前中期主线阶段（选填）</strong>
                  <small>仅作自然伏笔与方向参考，建议为每段留好自由退路</small>
                </div>
                <span class="pro-chip" data-beats-count>${Math.min(initialBeats.length, MAX_ARC_BEATS)} / ${MAX_ARC_BEATS} 阶段</span>
              </header>
              <div class="pro-beats-list" data-beats-list></div>
              <div class="pro-beats-add-row">
                <button type="button" class="studio-action" data-add-beat>+ 添加主线阶段</button>
              </div>
            </section>
          </div>
        `,
        footerHtml: `
          <button type="button" data-modal-cancel>取消</button>
          <button type="button" class="primary" data-modal-save-opening>保存开场白与主线</button>
        `,
        onMount(dialog) {
          const beatsCtrl = mountBeatsEditor(dialog, initialBeats, esc);
          dialog.querySelector("[data-modal-cancel]")?.addEventListener("click", () => dialog.close());
          const saveBtn = dialog.querySelector("[data-modal-save-opening]");
          saveBtn?.addEventListener("click", async () => {
            const nextOpening = {
              ...op,
              title: cleanText(dialog.querySelector("[data-op-title]")?.value),
              greeting_text: cleanText(dialog.querySelector("[data-op-greeting]")?.value),
              first_ai_reply: cleanText(dialog.querySelector("[data-op-first-reply]")?.value),
              companion_hooks: cleanText(dialog.querySelector("[data-op-companion]")?.value),
              arc_beats: beatsCtrl.collect(),
            };
            saveBtn.disabled = true;
            try {
              await views.runAction({
                action: "update",
                protagonistId: p.protagonist_id,
                expectedRevision: p.revision,
                reason: "编辑开场白与主线骨架",
                data: { opening: nextOpening },
              }, "已保存开场白与主线骨架。");
              dialog.close();
            } finally {
              if (saveBtn.isConnected) saveBtn.disabled = false;
            }
          });
        },
      });
    }

    function openSaveArchiveModal(p, trigger) {
      const op = p.opening || {};
      const defaultTitle = cleanText(op.title) || `${cleanText(p.name) || "主控"}开局模组`;
      openModal({
        title: "存为通用开局模板",
        commission: {title: "一起整理成通用开局模组", prompt: `请根据主控「${p.name}」（${p.protagonist_id}）现有开场白和主线，与我讨论如何让别的主控也能套用，再收进开局模组档案馆。`},
        trigger,
        bodyHtml: `
          <div class="pro-dialog-fields">
            <label class="pro-dialog-field">
              <span>模组标题</span>
              <input type="text" data-arch-title value="${esc(defaultTitle)}" maxlength="80">
            </label>
            <label class="pro-dialog-field">
              <span>分类</span>
              <input type="text" data-arch-category value="${esc(op.origin_mode === "official_based" || op.origin_mode === "official_remix" ? "官方改写" : "原创通用")}" placeholder="例如：通用开局 / 官方改写 / 地区开局" maxlength="40">
            </label>
            <label class="pro-dialog-field">
              <span>标签（逗号或顿号分隔）</span>
              <input type="text" data-arch-tags placeholder="例如：慢燃, 边陲, 学院, 搭档同行">
            </label>
            <label class="pro-dialog-field">
              <span>附注（选填）</span>
              <input type="text" data-arch-notes placeholder="简述适用角色风格或搭配建议" maxlength="200">
            </label>
            <label class="pro-dialog-check">
              <input type="checkbox" data-arch-anonymize checked>
              <span>自动替换主角名（换新主角可直接套用，自动把「${esc(p.name)}」转为通用主角名）</span>
            </label>
          </div>
        `,
        footerHtml: `
          <button type="button" data-modal-cancel>取消</button>
          <button type="button" class="primary" data-modal-submit>确认收录</button>
        `,
        onMount(dialog) {
          dialog.querySelector("[data-modal-cancel]")?.addEventListener("click", () => dialog.close());
          const submitBtn = dialog.querySelector("[data-modal-submit]");
          submitBtn?.addEventListener("click", async () => {
            const title = cleanText(dialog.querySelector("[data-arch-title]")?.value);
            if (!title) {
              showToast("请填写模组标题。", "error");
              return;
            }
            const category = cleanText(dialog.querySelector("[data-arch-category]")?.value) || "原创通用";
            const rawTags = cleanText(dialog.querySelector("[data-arch-tags]")?.value);
            const tags = rawTags ? rawTags.split(/[,，、\s]+/u).map(cleanText).filter(Boolean) : [];
            const notes = cleanText(dialog.querySelector("[data-arch-notes]")?.value);
            const anonymizeUser = Boolean(dialog.querySelector("[data-arch-anonymize]")?.checked);
            submitBtn.disabled = true;
            try {
              const result = await views.runAction({
                action: "save_to_opening_archive",
                protagonistId: p.protagonist_id,
                title,
                category,
                tags,
                anonymizeUser,
                notes,
                expectedRevision: p.revision,
              }, `已将《${title}》存为通用开局模板。`);
              state.openingArchive = {items: result.items};
              dialog.close();
              views.openArchiveDetailModal(result.opening, trigger);
            } finally {
              submitBtn.disabled = false;
            }
          });
        },
      });
    }

    async function openApplyArchiveModal(p, trigger) {
      let archive = state.openingArchive;
      if (!archive) {
        try {
          archive = await request("protagonist/opening-archive", { signal });
          state.openingArchive = archive;
        } catch (err) {
          showToast(err?.message || "暂时无法读取开局档案馆。", "error");
          return;
        }
      }
      const items = asList(archive?.items);
      let selectedId = items[0]?.opening_id || "";
      openModal({
        title: "从开局模组档案馆套用",
        wide: true,
        trigger,
        bodyHtml: items.length ? `
          <p class="pro-prose" style="color:var(--destiny-muted);font-size:.86rem">选择一份已保存的通用开局模板套用到当前主控（会带入开场白与主线骨架，旧版仍会保存在修订历史中）。</p>
          <div class="pro-candidate-list" data-apply-list>
            ${items.map(item => `
              <button type="button" class="pro-candidate-item" data-pick-opening="${esc(item.opening_id)}" aria-pressed="${item.opening_id === selectedId}" style="grid-template-columns:minmax(0,1fr)">
                <div class="pro-candidate-info">
                  <strong>${esc(item.title)}</strong>
                  <span>${esc([item.category, item.recommended_location || item.start_location || item.required_location, `${asList(item.arc_beats).length} 段主线`].filter(Boolean).join(" · "))}</span>
                </div>
              </button>
            `).join("")}
          </div>
          <div class="pro-dialog-reading" data-apply-preview></div>
        ` : `<p class="quiet">开局模组档案馆中暂无已保存模板。你可以先前往「开局模组档案馆」自由新建，或将任意主控的开场白收入档案馆。</p>`,
        footerHtml: items.length ? `
          <button type="button" data-modal-cancel>取消</button>
          <button type="button" class="primary" data-modal-apply>确认套用</button>
        ` : `<button type="button" data-modal-cancel>关闭</button>`,
        onMount(dialog) {
          dialog.querySelector("[data-modal-cancel]")?.addEventListener("click", () => dialog.close());
          if (!items.length) return;
          const preview = dialog.querySelector("[data-apply-preview]");
          const paintPreview = () => {
            const picked = items.find(x => x.opening_id === selectedId);
            preview.textContent = picked?.greeting_text || "（该模组暂无开场白正文）";
          };
          paintPreview();
          for (const btn of dialog.querySelectorAll("[data-pick-opening]")) {
            btn.addEventListener("click", () => {
              selectedId = btn.dataset.pickOpening;
              for (const b of dialog.querySelectorAll("[data-pick-opening]")) {
                b.setAttribute("aria-pressed", String(b.dataset.pickOpening === selectedId));
              }
              paintPreview();
            });
          }
          const applyBtn = dialog.querySelector("[data-modal-apply]");
          applyBtn?.addEventListener("click", async () => {
            if (!selectedId) return;
            applyBtn.disabled = true;
            try {
              await views.runAction({
                action: "apply_opening_archive",
                protagonistId: p.protagonist_id,
                openingId: selectedId,
                expectedRevision: p.revision,
              }, "已套用所选通用开局模板。");
              dialog.close();
            } finally {
              applyBtn.disabled = false;
            }
          });
        },
      });
    }

    return { renderArcCardHtml, renderOpeningTab };
  };
})();
