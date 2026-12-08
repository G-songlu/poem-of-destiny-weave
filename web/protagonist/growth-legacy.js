(function () {
  "use strict";
  const {
    VISIBILITY_META, JOURNAL, proIcon, formatNumber, asList, formatDate, tierLabel, showToast, openModal,
    confirmDialog,
  } = window.MingdingProtagonistParts.core;

  window.MingdingProtagonistParts.growth = function ({ container, state, request, signal, esc, query, views }) {
    function deepButton(attr, label, icon = "quill", value = "") {
      return `<button type="button" class="studio-action" data-${attr}="${esc(value)}">${proIcon(icon, 15)}<span>${esc(label)}</span></button>`;
    }

    function operationKey() {
      return Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2,"0")).join("");
    }

    function deepWrite(p, action, args, message, operationId = operationKey()) {
      return views.runAction({ action, protagonist_id: p.protagonist_id, expectedRevision: p.revision,
        operationId, ...args }, message);
    }

    function readAction(p, action, args = {}) {
      return request("protagonist/action", { body: {action, protagonist_id: p.protagonist_id, ...args}, signal });
    }

    function field(name, label, value, {rows, required = false, options} = {}) {
      const attrs = `name="${name}" ${required ? "required" : ""}`;
      const control = options
        ? `<select ${attrs}>${Object.entries(options).map(([key, caption]) => `<option value="${esc(key)}" ${value === key ? "selected" : ""}>${esc(caption)}</option>`).join("")}</select>`
        : rows ? `<textarea ${attrs} rows="${rows}">${esc(value)}</textarea>` : `<input ${attrs} value="${esc(value)}">`;
      return `<label class="pro-deep-field"><span>${esc(label)}</span>${control}</label>`;
    }

    function journalForm({title, html, submit, trigger, onSubmit, extraFooter = "", wide = false, commission, mount}) {
      const formId = "pro-form-" + operationKey();
      const operationId = operationKey();
      return openModal({ title, trigger, wide, commission,
        bodyHtml: `<form class="pro-deep-form" id="${formId}">${html}</form>`,
        footerHtml: `${extraFooter}<span data-deep-error role="status"></span><button type="submit" class="studio-action studio-action--primary" data-deep-submit form="${formId}">${esc(submit)}</button>`,
        onMount(dialog) {
          const form = dialog.querySelector("form");
          const button = dialog.querySelector("[data-deep-submit]");
          form.addEventListener("submit", async e => {
            e.preventDefault();
            if (button.disabled) return;
            button.disabled = true;
            const error = dialog.querySelector("[data-deep-error]");
            error.textContent = "";
            try {
              await onSubmit(new FormData(form), dialog, operationId);
              dialog.close();
            } catch (err) {
              error.textContent = err.message || "未能保存，请再试一次。";
              button.disabled = false;
            }
          });
          mount?.(dialog, form, button);
        },
      });
    }

    function editJournal(p, kind, row, trigger) {
      const cfg = JOURNAL[kind];
      const rumor = kind === "rumor";
      const states = Object.fromEntries(Object.entries(cfg.states).map(([key, [label]]) => [key, label]));
      const html = field(cfg.heading, rumor ? "风闻标题" : "议题", row[cfg.heading], {required: true})
        + field(cfg.body, rumor ? "风闻内容" : "决策内容", row[cfg.body], {rows: 3})
        + `<div class="pro-deep-fields">${field(cfg.key, "当前状态", row[cfg.key], {options: states})}`
        + (rumor ? field("visibility", "可见度", row.visibility || "public", {options: Object.fromEntries(Object.entries(VISIBILITY_META).map(([k,v]) => [k,v.short]))}) : "") + "</div>"
        + (rumor ? field("tone_or_region", "氛围或地域", row.tone_or_region)
          + field("hooks", "线索（每行一条）", asList(row.hooks).join("\n"), {rows: 2})
          + field("trigger_hint", "展开时机", row.trigger_hint)
          : field("rationale", "拍板缘由", row.rationale, {rows: 2}));
      journalForm({ title: (row.id ? "编辑" : "新增") + cfg.singular, trigger, html, submit: "保存" + cfg.singular,
        commission: {edit: Boolean(row.id), title: "和助手一起整理" + cfg.singular,
          prompt: `请和我${row.id ? "修改" : "新增"}主控「${p.name}」（${p.protagonist_id}）的${cfg.singular}${row.id ? "「" + row[cfg.heading] + "」（" + row.id + "）" : ""}。聊清${rumor ? "风闻内容、线索和展开时机" : "议题、决定和缘由"}后，记入档案。`},
        extraFooter: row.id ? deepButton("deep-delete", "删除这条" + cfg.singular, "scroll") : "",
        async onSubmit(form, dialog, operation) {
          const values = Object.fromEntries(form);
          if (rumor) values.hooks = values.hooks.split(/\r?\n/).map(v => v.trim()).filter(Boolean);
          await deepWrite(p, kind + "_upsert", {[kind]: {...row, ...values}}, "已保存" + cfg.singular, operation);
        },
        mount(dialog) {
          dialog.querySelector("[data-deep-delete]")?.addEventListener("click", async e => {
            const btn = e.currentTarget;
            if (!await confirmDialog({title: "删除这条" + cfg.singular + "？", message: row[cfg.heading],
              confirmLabel: "确认删除", danger: true, trigger: btn})) return;
            btn.disabled = true;
            try {
              await deepWrite(p, kind + "_delete", {[kind + "_id"]: row.id}, "已删除" + cfg.singular);
              dialog.close();
            } catch (err) { dialog.querySelector("[data-deep-error]").textContent = err.message; btn.disabled = false; }
          });
        },
      });
    }

    async function renderJournal(panel, detail, opts = {}) {
      const session = await window.StudioMemory?.getRemoteSession?.();
      if (!panel.isConnected) return;
      const remote = Boolean(session?.isRemote);
      const locked = remote && session.readOnly;
      const p = detail.protagonist;
      panel.innerHTML = Object.entries(JOURNAL).map(([kind, cfg]) => {
        const rows = asList(p[cfg.group]);
        const rumor = kind === "rumor";
        const importButton = !remote && !rumor && detail.discussion_preview?.available && detail.discussion_preview.count
          ? deepButton("discussion-open", "从已装数据库的讨论表导入", "adopt") : "";
        const remoteNote = remote
          ? (rumor
            ? (locked
              ? '<p class="rm-remote-notice" role="status"><span>手机当前为只读阅览，在电脑端顶栏手机图标关闭「只读阅览锁」并刷新后即可切换风闻状态。</span><a href="/?view=remote-memory&amp;tab=remote">查看手机权限 ›</a></p>'
              : "")
            : '<p class="rm-remote-notice" role="note"><span>决策台账仅限电脑端新增或更改状态，手机端供随身查阅。</span><a href="/?view=remote-memory&amp;tab=remote">查看手机权限 ›</a></p>')
          : "";
        return `<section class="pro-deep-section" data-journal="${kind}"><header class="pro-deep-head">
          <div class="pro-deep-title">${proIcon(cfg.icon, 22)}<h2>${cfg.title}</h2><small>${rows.length} 条</small></div>
          <div class="pro-deep-actions">${remote ? "" : deepButton("deep-new", "新增" + cfg.singular, "quill", kind)}</div></header>
          ${remoteNote}
          ${rows.length ? rows.map(row => {
            const current = row[cfg.key];
            const meta = rumor ? [row.tone_or_region, VISIBILITY_META[row.visibility]?.short].filter(Boolean).join(" · ") : row.source;
            return `<article class="pro-journal-row" data-row-id="${esc(row.id)}" data-phase="${esc(current)}">
              <div class="pro-journal-content"><div class="pro-journal-heading"><h3>${esc(row[cfg.heading])}</h3>
              ${meta ? `<small>${esc(meta)}</small>` : ""}</div><p>${esc(row[cfg.body])}</p>
              ${!rumor && row.rationale ? `<details><summary>拍板缘由</summary><p>${esc(row.rationale)}</p></details>` : ""}
              ${rumor && (row.trigger_hint || asList(row.hooks).length) ? `<details><summary>线索与展开时机</summary><p>${esc([...asList(row.hooks),row.trigger_hint].filter(Boolean).join("\n"))}</p></details>` : ""}</div>
              ${remote ? "" : deepButton("deep-edit", "编辑", "quill", kind)}
              <div class="pro-deep-controls"><div class="pro-phase-switch" role="group" aria-label="${esc(row[cfg.heading])}的状态">
              ${Object.entries(cfg.states).map(([key,[label,hint]]) => `<button type="button" data-deep-state="${key}" ${locked || (remote && !rumor) ? "disabled" : ""} title="${hint}" aria-pressed="${current === key}">${label}</button>`).join("")}</div>
              <small>${esc(cfg.states[current]?.[1])}</small></div></article>`;
          }).join("") : `<p class="pro-deep-empty">${rumor ? "记下一条风闻，等主角愿意追寻时再让故事展开。" : "记下待定的议题或已经拍板的决定。生效的决定会随本局世界书导出。"}</p>`}
          ${importButton ? `<div class="pro-optional-import">${importButton}</div>` : ""}</section>`;
      }).join("");
      panel.onclick = async event => {
        const btn = event.target.closest("button");
        if (!btn) return;
        const kind = btn.closest("[data-journal]")?.dataset.journal;
        if (!JOURNAL[kind]) return;
        const cfg = JOURNAL[kind];
        const rowId = btn.closest("[data-row-id]")?.dataset.rowId;
        const row = asList(p[cfg.group]).find(item => item.id === rowId);
        if (btn.hasAttribute("data-discussion-open")) { openDiscussion(p, detail.discussion_preview, btn); return; }
        if (btn.hasAttribute("data-deep-new") || btn.hasAttribute("data-deep-edit")) { editJournal(p, kind, row || {}, btn); return; }
        const next = btn.dataset.deepState;
        if (!row || !cfg.states[next] || next === row[cfg.key]) return;
        const group = btn.closest('[role="group"]');
        group.querySelectorAll("button").forEach(b => { b.disabled = true; });
        try {
          if (kind === "rumor") {
            await deepWrite(p, "rumor_set_state", {rumor_id: row.id, state: next}, cfg.states[next][0]);
          } else {
            await deepWrite(p, "decision_upsert", {decision: {...row, [cfg.key]: next}}, cfg.states[next][0]);
          }
          container.querySelector(`[data-row-id="${CSS.escape(rowId)}"] [data-deep-state="${next}"]`)?.focus({preventScroll:true});
        } catch { group.querySelectorAll("button").forEach(b => { b.disabled = false; }); }
      };
    }

    function openDiscussion(p, preview, trigger) {
      const rows = asList(preview.rows);
      journalForm({ title: "从酒馆讨论表只读导入", trigger, wide: true, submit: "导入勾选的讨论",
        html: `<div class="pro-deep-title">${proIcon("tavern")}<strong>酒馆讨论表</strong><small>${rows.length} 条记录</small></div>
          <div class="pro-import-list">${rows.map(row => `<label class="pro-import-row"><input type="checkbox" name="row_ids" value="${esc(row.id)}" ${row.duplicate ? "disabled" : ""}>
          <span><strong>${esc(row.topic)}</strong><small>${esc([JOURNAL.decision.states[row.status]?.[0],row.category,row.duplicate ? "已收录" : ""].filter(Boolean).join(" · "))}</small><span>${esc(row.decision)}</span></span></label>`).join("")}</div>`,
        mount(dialog, form, button) {
          button.disabled = true;
          form.addEventListener("change", () => {
            const n = new FormData(form).getAll("row_ids").length;
            button.disabled = !n;
            button.textContent = n ? `导入所选 ${n} 条` : "导入勾选的讨论";
          });
        },
        async onSubmit(form, dialog, operation) {
          await deepWrite(p, "discussion_import", {row_ids: form.getAll("row_ids")}, "已收录到决策台账", operation);
        },
      });
    }


    function legacyLink(item) {
      return item?.dossier_id ? `<a class="studio-action" data-legacy-link href="/?${esc(query({dossier:item.dossier_id}))}">${proIcon("external", 15)}查看${esc(item.name || "派生角色")}档案</a>` : "";
    }

    function eraLink(p) {
      return `<a class="studio-action" href="/?${esc(query({view:"protagonist", section:"era-legacy", protagonist:p.protagonist_id}))}">${proIcon("book", 15)}前往后世编年</a>`;
    }

    function openLegacy(p, trigger, saveId = "") {
      const names = {legend: "在世传奇 NPC", servant: "英灵从者"};
      const originalTitle = /^来自酒馆存档\s*·/.test(p.epithet || "") ? "" : p.epithet;
      const choices = Object.entries(names).map(([kind, label]) => `<label class="pro-legacy-choice">
        <input type="radio" name="kind" value="${kind}" ${kind === "legend" ? "checked" : ""}>
        <span>${proIcon(kind === "legend" ? "quill" : "sparkle", 22)}<strong>${label}</strong>
        <small>${kind === "legend" ? "带着经历、关系与头衔，作为独立角色继续登场。" : "将生平铭入英灵座，以从者的灵基现界。"}</small></span></label>`).join("");
      const args = form => {
        const values = Object.fromEntries(form);
        if (values.kind === "servant" && values.soul_tier) values.soul_tier = Number(values.soul_tier);
        else delete values.soul_tier;
        return {...values, ...(saveId ? {save_id:saveId} : {})};
      };
      journalForm({title:"功成归档 / 派生角色档案", submit:"确认派生角色档案", trigger, wide:true,
        commission: {title: "一起回顾主控的生涯", prompt: `请读主控「${p.name}」（${p.protagonist_id}）的生涯记载，和我讨论以在世传奇或英灵身份继续登场。把商定的事迹和名号整理入档。`},
        html:`
          <div class="pro-legacy-options">${choices}</div>
          <div data-soul-tier hidden>${field("soul_tier","英灵本体生命层级","",{options:{"":"依生涯推定","4":"第四层级 · 史诗","5":"第五层级 · 传说","6":"第六层级 · 神话"}})}</div>
          <div class="pro-deep-fields">${field("name","角色名",p.name,{required:true})}${field("title","头衔",originalTitle)}</div>
          <p class="pro-field-note">英灵头衔可用开放式传说名号或生平伟业称号。依官方世界书《英灵》，无固定职阶限制。</p>
          ${field("historical_deeds","补记生平事迹","",{rows:2})}
          <div class="pro-legacy-preview"><h3>角色档案预览</h3><div data-legacy-facts aria-live="polite"></div>
          <details><summary>展开角色条目原文</summary><pre tabindex="0" data-legacy-preview></pre></details></div>`,
        mount(dialog, form, button) {
          let seq = 0, timer;
          const pre = dialog.querySelector("[data-legacy-preview]");
          const facts = dialog.querySelector("[data-legacy-facts]");
          function schedule(immediate) {
            const ticket = ++seq;
            clearTimeout(timer);
            button.disabled = true;
            pre.textContent = "";
            facts.textContent = "正在整理档案…";
            dialog.querySelector("[data-soul-tier]").hidden = form.elements.kind.value !== "servant";
            timer = setTimeout(async () => {
              try {
                const res = await readAction(p,"legacy_preview", args(new FormData(form)));
                if (seq !== ticket || !dialog.open) return;
                const preview = res.preview;
                const spirit = preview.kind === "servant";
                const redCards = asList(preview.compliance?.red_cards);
                const needsCompletion = asList(preview.needs_completion);
                const grades = [[spirit ? "生前" : "生涯来源", preview.source_life_tier, preview.source_level]];
                if (spirit) grades.push(["英灵本体",preview.soul_tier], ["现界灵基",preview.life_tier,preview.level]);
                facts.innerHTML = `<dl class="pro-legacy-grades">${grades.map(([label,tier,level]) => `<div><dt>${label}</dt>
                  <dd>${esc(tierLabel(tier))}${level ? ` <span>Lv.${esc(level)}</span>` : ""}</dd></div>`).join("")}</dl>
                  ${spirit ? "<p>真名解放时，从者面板提升至英灵本体的水平。</p>" : ""}
                  ${needsCompletion.length ? `<div class="pro-legacy-pending-note" role="note"><strong>降阶灵基待补提示（不影响派生）</strong><ul>${needsCompletion.map(item =>
                    `<li>${esc(StudioControls.sourceText(item.reason))}${item.hint ? ` <span>${esc(StudioControls.sourceText(item.hint))}</span>` : ""}</li>`).join("")}</ul></div>` : ""}
                  ${redCards.length ? `<div class="pro-legacy-issues"><strong>请先修正以下协议硬冲突</strong><ul>${redCards.map(card =>
                    `<li>${esc(card.name)} · ${esc(asList(card.findings).map(f => StudioControls.sourceText(f.reason)).join("；"))}</li>`).join("")}</ul></div>` : ""}`;
                pre.textContent = preview.markdown;
                button.disabled = !pre.textContent || redCards.length > 0;
              } catch(err) {
                if (seq === ticket && dialog.open) facts.textContent = err.message;
              }
            }, immediate ? 0 : 260);
          }
          form.addEventListener("input", e => schedule(e.target.name === "kind"));
          dialog.addEventListener("close", () => {clearTimeout(timer); seq++;});
          schedule(true);
        },
        async onSubmit(form, dialog, operation) {
          const result = await deepWrite(p, "legacy_derive", args(form), "已新建独立角色档案", operation);
          openModal({title:"角色档案已收录", bodyHtml:`<h3>${esc(result.dossier?.name || p.name)}</h3>
            <p>这份角色档案可独立编辑。主控的功成归档中已记下此次传承。</p>`,
            footerHtml: legacyLink(result.dossier || result.legacy) + eraLink(p)});
        },
      });
    }

    function listSaves(p, growth, trigger) {
      const bound = new Set(asList(growth.bindings).map(s => s.save_id));
      const saves = asList(growth.available_saves).filter(s => !bound.has(s.save_id));
      journalForm({title:"绑定酒馆存档", submit:"绑定所选存档", trigger,
        html:`<div class="pro-import-list">${saves.map((s,i) => `<label class="pro-import-row"><input type="radio" name="save_id" value="${esc(s.save_id)}" ${i ? "" : "checked"} required>
          <span><strong>${esc(s.name)} · Lv.${esc(s.level)}</strong><span>${esc(s.chat_file)}</span></span></label>`).join("")}</div>`,
        async onSubmit(form, dialog, operation) {
          await deepWrite(p, "save_bind", {save_id:form.get("save_id")}, "已绑定酒馆存档", operation);
        },
      });
    }

    function renderGrowth(panel, detail, opts = {}) {
      const p = detail.protagonist, growth = detail.growth || {};
      const bound = asList(growth.bindings);
      const current = bound.find(row => row.save_id === growth.current_save_id);
      const board = growth.board;
      const hasBaseline = Boolean(asList(board?.plans).length);
      const canBind = asList(growth.available_saves).some(s => !bound.some(b => b.save_id === s.save_id));
      const legacy = asList(p.legacy_snapshots).filter(s => s.dossier_id);
      const plans = asList(growth.plans);
      const compactBoard = Boolean(opts.compactBoard);
      panel.innerHTML = `<section class="pro-deep-section pro-growth" aria-label="局内成长与功成归档">
        <header class="pro-deep-head"><div class="pro-deep-title">${proIcon("compass",22)}<h2>局内成长与功成归档</h2></div>
        <div class="pro-deep-actions">${canBind ? deepButton("growth-bind","绑定酒馆存档","tavern") : ""}
        ${bound.length ? deepButton("growth-sync","同步最新存档进度","adopt") : ""}
        ${deepButton("growth-legacy-open","功成归档 / 派生角色","sparkle")}</div></header>
        ${bound.length > 1 ? `<label class="pro-deep-field pro-growth-choose"><span>查看绑定存档</span><select data-growth-switch>
          ${bound.map(s => `<option value="${esc(s.save_id)}" ${s.save_id === growth.current_save_id ? "selected" : ""}>${esc(s.name)} · Lv.${esc(s.level)} · ${esc(s.chat_file)}</option>`).join("")}</select></label>` : ""}
        ${current ? `<div class="pro-growth-facts"><div><small>当前存档</small><strong>${esc(current.name)}</strong><span>${esc([current.life_tier_label || tierLabel(current.life_tier), current.level && "Lv." + current.level].filter(Boolean).join(" · "))}</span></div>
          ${current.destiny_points != null && current.destiny_points !== "" ? `<div><small>命运点数</small><strong>${esc(formatNumber(current.destiny_points))} FP</strong><span>存档实时数值</span></div>` : ""}
          ${current.current_location || current.world_time ? `<div><small>行至</small><strong>${esc(current.current_location || current.world_time)}</strong>${current.current_location ? `<span>${esc(current.world_time)}</span>` : ""}</div>` : ""}
          <div><small>同步记录</small><strong>${esc(current.snapshot_count || 0)} 份快照</strong><span>${esc(formatDate(current.captured_at))}</span></div></div>` : ""}
        ${plans.length ? `<ul class="pro-saved-plans">${plans.map(row => `<li><span>${esc(row.title)}</span>
          ${deepButton("plan-delete","删除规划稿","scroll",row.id)}</li>`).join("")}</ul>` : ""}
        ${compactBoard
          ? (hasBaseline ? `<div class="pro-build-heading"><span>当前已有 ${asList(board.plans).length} 份构筑方案，可切至「战斗构筑」并排对照。</span>${typeof opts.onGoCombat === "function" ? deepButton("growth-go-combat", "前往战斗构筑", "crest") : ""}</div>` : `<p class="pro-deep-empty">${bound.length ? "同步最新存档进度后，可在「战斗构筑」查看面板、技能与装备。" : canBind ? "绑定酒馆存档，即可持续记录这次旅程的成长进度。" : "暂未找到可绑定的酒馆存档。"}</p>`)
          : (hasBaseline ? `<div class="pro-build-heading"><h3>${current ? "局内现状" : "档案构筑"}与下一阶段规划</h3></div><div data-growth-board></div>`
              : `<p class="pro-deep-empty">${bound.length ? "同步最新存档进度后，可以查看面板、技能与装备。" : canBind ? "绑定酒馆存档，即可查看这次旅程的成长，并从现状起草下一阶段的规划。" : "暂未找到可绑定的酒馆存档。"}</p>`)}
        <section class="pro-legacy-list"><h3>功成归档与后世传承</h3>${legacy.map(legacyLink).join("")}${eraLink(p)}</section>
        </section>`;
      const legacyBtn = panel.querySelector("[data-growth-legacy-open]");
      if (legacyBtn) legacyBtn.onclick = () => openLegacy(p, legacyBtn, growth.current_save_id);
      const goCombatBtn = panel.querySelector("[data-growth-go-combat]");
      if (goCombatBtn && typeof opts.onGoCombat === "function") goCombatBtn.onclick = () => opts.onGoCombat();
      const bindBtn = panel.querySelector("[data-growth-bind]");
      if (bindBtn) bindBtn.onclick = () => listSaves(p, growth, bindBtn);
      const sync = panel.querySelector("[data-growth-sync]");
      if (sync) sync.onclick = async () => {
        sync.disabled = true;
        try { await deepWrite(p, "save_sync", {save_id:growth.current_save_id}, "已同步最新存档进度"); }
        catch { sync.disabled = false; }
      };
      const choose = panel.querySelector("[data-growth-switch]");
      if (choose) choose.onchange = async () => {
        choose.disabled = true;
        try {
          const res = await readAction(p, "growth_view", {save_id:choose.value});
          if (!panel.isConnected || !choose.isConnected) return;
          detail.growth = res.growth;
          choose.disabled = false;
          if (typeof opts.onBindingChange === "function") {
            opts.onBindingChange(choose.value);
            if (panel.isConnected) renderGrowth(panel, detail, opts);
          } else {
            views.updateUrl({protagonist:p.protagonist_id, tab:"growth", binding:choose.value}, true);
            views.paintDetail("growth");
          }
          container.querySelector(".pro-growth-choose [role=combobox]")?.focus({preventScroll:true});
        } catch (err) {
          choose.disabled = false;
          choose.value = growth.current_save_id;
          showToast(err.message, "error");
        }
      };
      panel.querySelectorAll("[data-plan-delete]").forEach(btn => btn.onclick = async () => {
        const plan = plans.find(row => row.id === btn.dataset.planDelete);
        if (!plan || !await confirmDialog({title:"删除规划稿？", message:`将从此页对比展板移除「${plan.title}」。`,
          confirmLabel:"删除规划稿", danger:true, trigger:btn})) return;
        btn.disabled = true;
        try { await deepWrite(p, "plan_delete", {plan_id:plan.id, save_id:growth.current_save_id}, "已删除规划稿"); }
        catch { btn.disabled = false; }
      });
      if (!compactBoard && hasBaseline) {
        const host = panel.querySelector("[data-growth-board]");
        window.MingdingBuild.mount(host, board, {
          compliance:growth.compliance, diffs:growth.diffs, initialView:"compare", initialSection:"panel",
          initialLeft:0, initialRight:board.plans.length - 1, layout:"split",
          inSheet: Boolean(opts.inSheet),
          focusMode: Boolean(opts.focusMode),
          signal:opts.signal || state.detailRenderController.signal,
        });
      }
      (window.MingdingSelects?.enhance || window.StudioControls?.enhanceSelects)?.(panel);
    }

    return { deepButton, deepWrite, listSaves, readAction, renderJournal, openLegacy, renderGrowth };
  };
})();
