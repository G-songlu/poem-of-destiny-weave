window.StudioPreferences = (() => {
  function enabledRules(state, pool) {
    const constitution = state.constitution_enabled === false ? [] : state.constitution;
    const custom = state.global_custom.enabled ? state.global_custom.rules : [];
    const activePool = pool.poolEnabled ? pool.preferences.filter(rule => rule.enabled !== false) : [];
    const activePoolIds = new Set(activePool.map(rule => rule.id));
    return [...activePool, ...[...constitution, ...custom].filter(rule => rule.enabled && !activePoolIds.has(rule.id))];
  }

  function previewText(preview) {
    return StudioControls.sourceText(preview?.text || "当前没有启用的创作准则。")
      .replaceAll("档案例外：", "本项目豁免：")
      .replaceAll("【命定创作宪法】", "【系统内置通用准则】")
      .replaceAll("【全局自定义设定】", "【早期保存的自定义准则】");
  }

  function openExemptionDialog({projectId, sourceRef, projectName, trigger, onSaved}) {
    const target = sourceRef ? {sourceRef} : {dossierId:projectId};
    const title = `${projectName || "当前项目"} · 准则豁免`;
    const dialog = window.MingdingProtagonistParts.core.openModal({title, trigger, wide:true,
      bodyHtml:'<div data-exemption-fields></div><section class="exemption-preview"><h3>本项目生效护栏</h3><pre data-exemption-preview></pre></section>',
      footerHtml:'<span role="status" data-exemption-status>正在读取准则…</span>',
    });
    dialog.classList.add("exemption-dialog");
    const fields = dialog.querySelector("[data-exemption-fields]");
    const preview = dialog.querySelector("[data-exemption-preview]");
    const status = dialog.querySelector("[data-exemption-status]");
    let revision, notes;
    async function load() {
      fields.inert = true;
      try {
        const [state, pool] = await Promise.all([
          request("preferences", {params:target}), request("wo30/memory/preference"),
        ]);
        if (!dialog.open) return;
        revision = state.revision;
        notes = {...state.dossier_overrides[state.projectId || projectId]};
        const rules = enabledRules(state, pool);
        fields.innerHTML = rules.map(rule => {
          const checked = Object.hasOwn(notes, rule.id);
          return `<article class="field exemption-rule" data-rule-id="${esc(rule.id)}">
            <label><input type="checkbox" data-exempt-toggle ${checked ? "checked" : ""}> ${esc(StudioControls.sourceText(rule.title))}</label>
            <details><summary>查看准则正文</summary><p>${esc(StudioControls.sourceText(rule.summary || rule.content))}</p></details>
            <input data-exempt-note aria-label="选填备注" value="${esc(notes[rule.id] || "")}"
              placeholder="选填备注（可不填，勾选上方开关即可豁免）" ${checked ? "" : "disabled"}></article>`;
        }).join("");
        preview.textContent = previewText(state.preview);
        status.textContent = rules.length ? "" : "当前没有启用的准则。";
      } catch (error) { status.textContent = error.message; }
      finally { fields.inert = false; }
    }
    fields.addEventListener("change", async event => {
      const article = event.target.closest("[data-rule-id]");
      if (!article) return;
      const id = article.dataset.ruleId;
      const toggle = article.querySelector("[data-exempt-toggle]");
      const note = article.querySelector("[data-exempt-note]");
      const overrides = {...notes};
      if (toggle.checked) overrides[id] = note.value.trim();
      else delete overrides[id];
      fields.inert = true;
      try {
        const state = await request("preferences", {body:{...target, overrides, expectedRevision:revision}});
        revision = state.revision;
        notes = {...state.dossier_overrides[state.projectId || projectId]};
        note.disabled = !toggle.checked;
        note.value = notes[id] || "";
        preview.textContent = previewText(state.preview);
        status.textContent = toggle.checked ? "本项目豁免已生效。" : "已撤销本条豁免。";
        onSaved?.(state);
      } catch (error) {
        await load();
        status.textContent = error.message;
      } finally { fields.inert = false; }
    });
    load();
    return dialog;
  }

  function mount(slot, {projectId, sourceRef, projectName}) {
    if (!slot || (!projectId && !sourceRef)) return;
    const target = sourceRef ? {sourceRef} : {dossierId:projectId};
    const button = document.createElement("button");
    button.type = "button";
    button.className = "studio-action";
    button.hidden = true;
    button.setAttribute("aria-haspopup", "dialog");
    button.innerHTML = cabinetIcon("feather", 15) + "<span>准则豁免</span>";
    let latest, pool;
    function paint(state) {
      const notes = state.dossier_overrides[state.projectId || projectId] || {};
      const count = enabledRules(state, pool).filter(rule => Object.hasOwn(notes, rule.id)).length;
      button.querySelector("span:last-child").textContent = count ? `准则豁免 · ${count}` : "准则豁免";
      button.classList.toggle("exemption-active", count > 0);
    }
    button.onclick = () => openExemptionDialog({projectId, sourceRef, projectName, trigger:button, onSaved:state => {
      latest = state;
      if (pool) paint(latest);
    }});
    slot.replaceChildren(button);
    StudioMemory.getRemoteSession().then(session => { button.hidden = session.isRemote; });
    Promise.all([request("preferences", {params:target}), request("wo30/memory/preference")]).then(([state, memory]) => {
      pool = memory;
      paint(latest || state);
    }).catch(error => { button.title = error.message; });
  }
  return {enabledRules, previewText, openExemptionDialog, mount};
})();

async function mountPreferences(sync) {
  const next = document.createElement("div");
  await renderPreferences(next);
  if (sync && !sync.canCommit()) return false;
  if (sync) {
    for (const prior of main.querySelectorAll("details[open]")) {
      const rule = prior.closest("[data-rule-id]")?.dataset.ruleId;
      const selector = rule ? `[data-rule-id="${CSS.escape(rule)}"] details`
        : prior.classList.length ? "details." + [...prior.classList].map(c => CSS.escape(c)).join(".") : null;
      const match = selector && next.querySelector(selector);
      if (match) match.open = true;
    }
    const motif = main.querySelector("[data-motif-list] [aria-pressed=true]")?.dataset.filter;
    if (motif) next.querySelector(`[data-motif-list] [data-filter="${CSS.escape(motif)}"]`)?.click();
  }
  main.replaceChildren(next);
}
async function renderPreferences(main) {
  StudioPage.title("创作准则");
  const memoryTab = route.get("tab") === "memory";
  const link = tab => tab === "memory" ? "/?view=preferences&tab=memory" : "/?view=preferences";
  const icon = StudioIcons.icon;
  main.innerHTML = StudioControls.pageBanner({title:"创作准则",
    subtitle:"管理写作与审阅准则，回看原创角色，为下一份构思找到自己的位置。"})
    + `<nav class="studio-subnav" aria-label="创作准则分区">
      <a class="studio-action" href="${link("rules")}" ${memoryTab ? "" : 'aria-current="page"'}>${icon("feather",17)}写作与审阅准则</a>
      <a class="studio-action" href="${link("memory")}" ${memoryTab ? 'aria-current="page"' : ""}>${icon("spark",17)}OC 灵感库与防撞车</a></nav>
      <div class="rm-work" data-memory-section></div><p class="rm-status" role="status" data-memory-status></p>`;
  const section = main.querySelector("[data-memory-section]");
  const message = text => { main.querySelector("[data-memory-status]").textContent = text; };
  const api = (path, body, signal) => request("wo30/" + path, {body, signal});
  const options = {esc, api, icon, message};
  if (memoryTab) {
    await StudioMemory.memory(section, options);
    return;
  }

  const [initial, session] = await Promise.all([request("preferences"), StudioMemory.getRemoteSession()]);
  main.querySelector(".studio-subnav").insertAdjacentHTML("beforebegin", MingdingBuild.renderProtocol(initial.active_protocol, {review:false}));
  let saved = initial;
  let pool;
  const custom = saved.global_custom;
  const ruleCard = (rule, content) => `<li class="preference-principle" data-rule-id="${esc(rule.id)}" data-enabled="${rule.enabled !== false}">
    <h3>${esc(StudioControls.sourceText(rule.title))}</h3>
    <p>${esc(StudioControls.sourceText(content))}</p>
    <span class="rm-badge${rule.enabled !== false ? " on" : ""}"><i></i>${rule.enabled !== false ? "已启用" : "已停用"}</span></li>`;
  main.insertAdjacentHTML("beforeend", `
    <form class="preferences-page">
      ${!session.isRemote ? `<details class="preference-section preference-overrides">
        <summary>单项目豁免</summary>
        <div data-override-fields></div>
      </details>` : ""}
      <details class="preference-section preference-constitution">
        <summary>系统内置通用准则${saved.constitution_enabled === false ? " · 已停用" : ""}</summary>
        <div data-constitution></div>
      </details>
      ${custom.rules.length || custom.freeform_note ? `<details class="preference-section preference-previous">
        <summary>早期保存的自定义准则${custom.enabled ? "" : " · 已停用"}</summary>
        <p>保留历史设定，供查阅。</p>
        <ol class="preference-principles">${custom.rules.map(rule => ruleCard(rule, rule.content)).join("")}</ol>
        ${custom.freeform_note ? `<p>${esc(StudioControls.sourceText(custom.freeform_note))}</p>` : ""}
      </details>` : ""}
      <details class="preference-section preference-preview">
        <summary>当前生效准则</summary>
        <pre data-preference-preview></pre>
      </details>
    </form>`);

  const form = main.querySelector(".preferences-page");
  const fields = form.querySelector("[data-override-fields]");
  const constitution = form.querySelector("[data-constitution]");
  const preview = form.querySelector("[data-preference-preview]");
  const editingNote = () => [...(fields?.querySelectorAll("[data-override-note]") || [])].some(el => el.value !== el.defaultValue);
  form.hasDraft = () => form.inert || editingNote() || Boolean(document.querySelector(".exemption-dialog[open]")) || [...constitution.querySelectorAll("[data-rule-id]")].some(article => {
    const original = saved.constitution.find(rule => rule.id === article.dataset.ruleId);
    const title = article.querySelector("[data-rule-title]");
    return title && (title.value !== original.title || article.querySelector("[data-rule-content]").value !== original.summary);
  });
  const drawPreview = data => { preview.textContent = StudioPreferences.previewText(data.preview); };
  function drawRules() {
    constitution.parentElement.querySelector("summary").textContent = "系统内置通用准则" + (saved.constitution_enabled === false ? " · 已停用" : "");
    if (session.isRemote) {
      constitution.innerHTML = `<ol class="preference-principles">${saved.constitution.map(rule => ruleCard(rule, rule.summary)).join("")}</ol>`;
      return;
    }
    constitution.innerHTML = `<label><input type="checkbox" data-constitution-toggle ${saved.constitution_enabled === false ? "" : "checked"}> 启用系统内置通用准则</label>
      <ol class="preference-principles">${saved.constitution.map(rule => `<li class="preference-principle" data-rule-id="${esc(rule.id)}" data-enabled="${rule.enabled !== false}">
        <label><input type="checkbox" data-rule-toggle ${rule.enabled ? "checked" : ""}> 启用「${esc(rule.title)}」<span class="rm-badge${rule.enabled ? " on" : ""}" style="margin-inline-start:auto"><i></i>${rule.enabled ? "已启用" : "已停用"}</span></label>
        <details><summary>查看与编辑准则</summary><label class="field">标题<input data-rule-title required value="${esc(rule.title)}"></label>
        <label class="field">正文<textarea data-rule-content required>${esc(rule.summary)}</textarea></label>
        <button type="button" class="studio-action" data-rule-save>保存本条</button></details></li>`).join("")}</ol>
      <button type="button" class="studio-action" data-rule-reset>恢复默认准则</button>`;
  }
  function drawOverrides() {
    if (!fields) return;
    const rules = new Map([...saved.constitution, ...saved.global_custom.rules, ...(pool?.preferences || [])].map(rule => [rule.id, rule.title]));
    const grouped = new Map();
    for (const project of saved.projects || []) {
      let group = grouped.get(project.dossierId);
      if (!group) {
        group = {label:project.label || project.dossierId, rows:[], rules:new Set()};
        grouped.set(project.dossierId, group);
      }
      for (const [key, reason] of Object.entries(project.overrides || {})) {
        if (!group.rules.has(key)) group.rows.push({key, reason, label:rules.get(key) || key});
        group.rules.add(key);
      }
      for (const row of project.accepted_exceptions || []) {
        group.rows.push({key:row.rule_id, reason:row.reason, label:row.topic || row.rule_id, scope:row.scope,
          sourceRef:project.sourceRef, branchId:row.branchId || project.branchId, topic:row.topic, branchName:row.branchName || project.branchName || (project.branchId && project.branchId !== "main" ? project.label : "")});
      }
    }
    fields.innerHTML = [...grouped].filter(([,g]) => g.rows.length).map(([id,g]) =>
      `<section class="preference-principle" data-override-project="${esc(id)}"><h3>${esc(g.label)}</h3>
      ${g.rows.map(row => `<article class="field pref-override-row" data-rule-id="${esc(row.key)}"
        ${row.scope ? `data-card-scope="${esc(row.scope)}" data-topic="${esc(row.topic)}" data-source-ref="${esc(row.sourceRef || "")}" data-branch-id="${esc(row.branchId || "main")}"` : ""}>
        <div><small>${row.scope ? "构筑卡豁免" : "创作准则"}${row.branchName ? " · "+esc(row.branchName) : ""}</small><strong>${esc(row.label)}</strong>
        ${row.scope ? `<small>${esc(row.key)}</small>` : ""}</div>
        <input data-override-note aria-label="选填备注" placeholder="选填备注" value="${esc(row.reason || "")}">
        <button type="button" class="studio-action" data-override-remove>撤销豁免</button></article>`).join("")}</section>`).join("")
      || "<p>当前没有单项目豁免。如需为某个角色、构筑、主控或事件放行特定准则或红黄灯，请直接打开该页面，点击顶栏「准则豁免」或构筑卡上的「豁免此条」。</p>";
  }
  async function saveChanges(changes) {
    form.inert = true;
    try {
      saved = await request("preferences", {body:{...changes, expectedRevision:saved.revision}});
      drawPreview(changes.dossierId ? await request("preferences") : saved);
      message("已保存。");
    } catch (error) {
      message(error.message);
      try {
        saved = await request("preferences");
        drawPreview(saved);
      } catch (refreshError) { message(refreshError.message); }
    } finally {
      drawRules();
      drawOverrides();
      form.inert = false;
    }
  }
  function saveRule(article) {
    const id = article.dataset.ruleId;
    const edited = saved.constitution.map(rule => rule.id === id ? {...rule,
      enabled:article.querySelector("[data-rule-toggle]").checked,
      title:article.querySelector("[data-rule-title]").value.trim(),
      summary:article.querySelector("[data-rule-content]").value.trim()} : rule);
    return saveChanges({constitution:edited});
  }
  async function updateOverride(el, remove) {
    const id = el.closest("[data-override-project]").dataset.overrideProject;
    const row = el.closest("[data-rule-id]").dataset;
    if (row.cardScope) {
      form.inert = true;
      try {
        const target = row.sourceRef ? {sourceRef:row.sourceRef} : {dossierId:id, branchId:row.branchId};
        await request("dossier-exception", {body:{...target, action:remove ? "remove" : "add",
          rule_id:row.ruleId, scope:row.cardScope, topic:row.topic, reason:remove ? "" : el.value.trim()}});
        saved = await request("preferences");
        drawOverrides();
        message(remove ? "已撤销此条豁免。" : "备注已保存。");
      } catch (error) { message(error.message); }
      finally { form.inert = false; }
      return;
    }
    const overrides = {...saved.dossier_overrides[id]};
    if (remove) delete overrides[row.ruleId]; else overrides[row.ruleId] = el.value.trim();
    return saveChanges({dossierId:id, overrides});
  }
  form.addEventListener("submit", event => event.preventDefault());
  form.addEventListener("change", event => {
    const el = event.target;
    if (el.matches("[data-override-note]")) updateOverride(el, false);
    if (el.matches("[data-constitution-toggle]")) saveChanges({constitution_enabled:el.checked});
    if (el.matches("[data-rule-toggle]")) saveRule(el.closest("[data-rule-id]"));
  });
  form.addEventListener("click", event => {
    const el = event.target.closest("button");
    if (!el) return;
    if (el.matches("[data-override-remove]")) updateOverride(el, true);
    if (el.matches("[data-rule-save]")) saveRule(el.closest("[data-rule-id]"));
    if (el.matches("[data-rule-reset]") && window.confirm("恢复系统内置通用准则的默认内容和逐条开关？")) saveChanges({resetConstitution:true});
  });
  drawRules();
  drawPreview(initial);
  pool = await StudioMemory.inbox(section, {...options, session, async onChange(next) {
    pool = next;
    try {
      saved = await request("preferences");
      drawOverrides();
      drawPreview(saved);
    } catch (error) { message(error.message); }
  }});
  drawOverrides();
  StudioControls.enhanceSelects(form);
  if (route.has("dossierId") && fields) form.querySelector(".preference-overrides").open = true;
}
