(() => {
  "use strict";
  const extensions = window.StudioExtensions;
  if (!extensions) return;
  const ctx = () => window.StudioExtensions.getContext();
  const esc = value => ctx().esc(value);
  const icon = (name, size = 17) => StudioIcons.icon(name, size);
  const action = (name, value, text, glyph) =>
    `<button type="button" class="studio-action" data-bench-action="${name}" data-ref="${esc(value)}">${icon(glyph)}${text}</button>`;
  const rowId = row => row.sourceRef || row.id;
  const isOriginal = row => row?.ownership === "original" || row?.originKind === "local";
  const percent = ratio => Number.isFinite(ratio) ? `${Math.round(ratio * 100)}%` : "未记录";
  const modelingSummary = audit => {
    if (Number.isInteger(audit?.total) && audit.total > 0 && Number.isInteger(audit?.full) && Number.isInteger(audit?.partial)) {
      const active = audit.full + audit.partial;
      return audit.partial > 0 ? `参与结算 ${active}/${audit.total}（完整 ${audit.full}）` : `参与结算 ${active}/${audit.total}`;
    }
    return `完整建模 ${percent(audit?.fullRatio ?? audit?.overallRatio)}`;
  };
  const empty = message => `<p class="bench-empty">${message}</p>`;

  function lights(row) {
    const items = [["red", "越界"], ["yellow", "提醒"], ["green", "通过"]];
    if (Number(row.compliance?.exempted) > 0) {
      items.splice(2, 0, ["exempted", "豁免"]);
    }
    return `<span class="bench-lights" aria-label="协议审阅">${items.map(([key, label]) =>
      `<span class="bench-light-${key}"><i></i>${esc(row.compliance?.[key] ?? "—")} ${label}</span>`).join("")}</span>`;
  }

  function card(row, mode, pinned, recommended) {
    const id = rowId(row);
    const built = mode === "builtin";
    const data = (label, value) => `<div><dt>${esc(label)}</dt><dd>${esc(value ?? "—")}</dd></div>`;
    const attr = ["力","敏","体","智","精"].map(key => data(key, row.attributes?.[key])).join("");
    const res = ["HP","MP","SP"].map(key => {
      const value = row.resources?.[key];
      return data(key, typeof value === "object" ? value?.max ?? value?.current : value);
    }).join("");
    const tags = (row.tags || []).map(esc).join(" · ");
    const topLabel = built
      ? `<small>${esc(row.roleLabel)}</small>`
      : `<span class="bench-card-badges">${isOriginal(row) ? '<span class="bench-origin-tag">原创</span>' : ""}<small class="bench-chassis-badge${recommended ? " is-precise" : ""}">${recommended ? "同阶参照" : "本机参照"}</small></span>`;
    return `<article class="bench-card ${built ? "bench-target" : "bench-reference"}">
      <div class="bench-card-top">${topLabel}${lights(row)}</div>
      <h3><button type="button" class="bench-card-link" data-bench-action="detail" data-ref="${esc(id)}">${esc(row.label || row.name)}${icon("forward",15)}</button></h3>
      ${built ? `<p>${esc(row.description || row.roleLabel)}</p><dl class="bench-attributes">${attr}</dl>
        <dl class="bench-resources">${res}${data("攻击",row.attack)}${data("防御",row.defense)}</dl>` :
        `<p class="bench-meta">${esc(row.tier)} 阶 · ${esc(modelingSummary(row.modelingAudit))}${tags ? " · " + tags : ""}</p>
        ${row.compliance?.red > 0 ? '<strong class="bench-warning">含协议红灯 · 仅作高压参照</strong>' : ""}
        ${mode === "pin" ? `<p class="bench-note">${esc(row.mechanismNote || "尚未填写核心机制摘要。")}</p>
          <div class="bench-actions">${action("edit",id,"编辑机制摘要","pencil")}${action("unpin",id,"取消钉选","close")}</div>` :
          pinned ? '<span class="bench-already">已钉选</span>' : action("pin",id,"钉选为体系参照","crest")}`}
      ${built ? "" : action("run",id,"跑一次同阶对标","battle")}
      </article>`;
  }

  async function mount(main, { request, route }) {
    StudioPage.title("试金石图鉴");
    const banner = StudioControls.pageBanner({title:"试金石图鉴", eyebrow:"战报展板 · 基准与参照"});
    main.innerHTML = `<section class="bench-lab"><a class="sheet-return" href="/?view=report"><span class="sheet-return-arrow" aria-hidden="true">←</span> 返回战报展板</a>${banner}
      <div class="bench-toolbar">
      <nav class="bench-tiers" aria-label="生命层级">${[1,2,3,4,5,6].map(n =>
        `<button type="button" data-bench-tier="${n}">${n} 阶</button>`).join("")}</nav></div>
      <div role="status" class="bench-status">正在翻阅标尺与本机角色……</div>
      <div data-bench-content></div></section>`;
    const root = main.querySelector(".bench-lab");
    const content = root.querySelector("[data-bench-content]");
    const status = root.querySelector('[role="status"]');
    let reports = [], pins = [], builtins = [], candidates = [];
    let lastRun = null, tierVisit = 0;
    let recommended = new Set(), rows = new Map(), pendingLoad;
    let tier = Number(route.get("tier"));
    if (!Number.isInteger(tier) || tier < 1 || tier > 6) tier = 5;
    let filter = "all", originalFirst = true, query = "";
    const forTier = row => Number(row.tier) === tier;
    const pinIds = () => new Set(pins.map(rowId));
    function showLastRun() {
      if (!lastRun || lastRun.tier !== tier) return;
      const bench = lastRun.benchmark;
      const observed = bench.results.find(row => row.group !== "baseline");
      const observation = bench.alerts?.[0]?.message || (observed
        ? `对阵${observed.opponentName}，${observed.form || "常态"}的胜率为 ${percent(observed.metrics.winRate)}。` : "");
      status.innerHTML = `<section class="bench-run-summary"><div>
        <small>${icon("check", 14)}同阶对标完成</small>
        <h2>${esc(bench.subject.name)} <span>第 ${esc(bench.tier)} 阶</span></h2>
        <p>${esc(bench.archetypeLabel)} · 每组 ${esc(bench.samples)} 局</p>
        ${observation ? `<p class="bench-observation">${esc(observation)}</p>` : ""}
        </div><a class="studio-action" href="/?view=report&amp;sheet=${encodeURIComponent(lastRun.reportKey)}">${icon("book", 16)}打开本次对标战报</a></section>`;
    }
    function showCandidates() {
      const occupied = pinIds();
      const needle = query.trim().toLowerCase();
      const filtered = candidates
        .map((row, index) => ({ row, index, original: isOriginal(row) }))
        .filter(({ row, original }) => {
          if (!forTier(row)) return false;
          if (filter === "original" && !original) return false;
          if (filter === "dlc" && original) return false;
          if (!needle) return true;
          const haystack = [row.name, row.label, row.roleLabel, original ? "原创" : "DLC", ...(row.tags || [])]
            .filter(Boolean).join(" ").toLowerCase();
          return haystack.includes(needle);
        });
      if (originalFirst) {
        filtered.sort((a, b) => Number(b.original) - Number(a.original) || a.index - b.index);
      }
      const visible = filtered.map(({ row }) => row);
      content.querySelector("[data-candidates]").innerHTML = visible.length ?
        visible.map(row => card(row, "candidate", occupied.has(rowId(row)), recommended.has(rowId(row)))).join("") :
        empty("本阶没有符合条件的候选角色。");
      const priorityBtn = content.querySelector("[data-bench-original-first]");
      if (priorityBtn) priorityBtn.setAttribute("aria-pressed", String(originalFirst));
      content.querySelectorAll("[data-bench-filter]").forEach(button =>
        button.setAttribute("aria-pressed", String(button.dataset.benchFilter === filter)));
    }
    function showPins() {
      const current = pins.filter(forTier);
      content.querySelector("[data-pins]").innerHTML = current.length ? current.map(row => card(row,"pin",true,recommended.has(rowId(row)))).join("") :
        empty("本阶尚未钉选。可从下方候选角色中选择体系参照。");
    }
    function renderTier() {
      const recent = reports.filter(forTier).slice(0,5);
      content.innerHTML = `<section class="bench-section"><header><div><small>第 ${tier} 阶 · 基础标尺</small>
        <h2>同阶标准对手<span>基础能力对照</span></h2></div></header>
        <div class="bench-grid">${builtins.filter(forTier).map(row => card(row,"builtin")).join("") || empty("本阶暂无内置标杆。")}</div></section>
        <section class="bench-section"><header><div><small>第 ${tier} 阶 · 体系对照</small>
        <h2>本机体系参照库<span>高难度对手</span></h2></div></header>
        <h3 class="bench-subheading">我已钉选的体系参照</h3><div class="bench-grid" data-pins></div>
        <div class="bench-candidate-tools"><h3 class="bench-subheading">本机可用候选角色</h3>
        <label><input type="search" aria-label="搜索本阶角色或流派" placeholder="搜索角色或流派" value="${esc(query)}"></label>
        <div class="bench-candidate-controls">
          <button type="button" class="bench-priority" data-bench-original-first aria-pressed="${originalFirst}">原创优先</button>
          <div class="bench-filters" role="group" aria-label="候选归属筛选">
            <button type="button" data-bench-filter="all">全部</button>
            <button type="button" data-bench-filter="original">原创</button>
            <button type="button" data-bench-filter="dlc">DLC</button>
          </div>
        </div></div>
        <div class="bench-grid" data-candidates></div></section>
        <section class="bench-section bench-recent"><h2>本阶近期对标战报</h2>${recent.length ?
          recent.map(item => `<a class="studio-action" href="/?view=report&amp;sheet=${encodeURIComponent(item.reportKey)}">${icon("book")}${esc(item.title)}</a>`).join("") :
          empty("本阶暂无对标战报。")}</section>
        <p class="bench-colophon">选一位本机角色即可对标。如需加入专属机制，可在聊天里与助手商定。结果会自动收录进「战报展板」。</p>`;
      showPins();
      showCandidates();
    }
    async function loadTier({canCommit} = {}) {
      pendingLoad?.abort();
      pendingLoad = new AbortController();
      const {signal} = pendingLoad;
      const options = {params:{tier},signal};
      root.querySelectorAll("[data-bench-tier]").forEach(button =>
        button.setAttribute("aria-pressed", String(Number(button.dataset.benchTier) === tier)));
      if (!canCommit) {
        content.replaceChildren();
        status.textContent = `正在翻阅第 ${tier} 阶标尺与本机角色……`;
      }
      try {
        const [roster, index] = await Promise.all([request("benchmark/roster",options),request("benchmark/reports",options)]);
        if (signal.aborted || !root.isConnected || (canCommit && !canCommit())) return false;
        reports = index.items || [];
        builtins = roster.builtins || [];
        candidates = roster.candidates || [];
        pins = roster.pins || [];
        recommended = new Set((roster.recommended || []).map(rowId));
        rows = new Map([...builtins, ...candidates, ...pins].map(row => [rowId(row),row]));
        status.textContent = "";
        const search = content.querySelector("input[type=search]");
        const caret = search && search === document.activeElement && [search.selectionStart, search.selectionEnd];
        renderTier();
        showLastRun();
        if (caret) {
          const next = content.querySelector("input[type=search]");
          next.focus({preventScroll:true});
          next.setSelectionRange(...caret);
        }
      } catch (error) {
        if (!signal.aborted && !canCommit) status.textContent = `${error.message} 点击阶位可重新读取。`;
        return false;
      }
    }
    function writePin(action, body) {
      const send = () => request("benchmark/" + action, {body});
      return window.StudioSync ? StudioSync.withWrite(["showcase"], send) : send();
    }
    function restoreFocus(trigger) {
      if (trigger.isConnected) trigger.focus();
      else {
        const next = [...root.querySelectorAll("[data-bench-action]")].find(button => button.dataset.ref === trigger.dataset.ref);
        (next || root.querySelector('[data-bench-tier][aria-pressed="true"]'))?.focus();
      }
    }
    function openDialog(row, trigger, editNote) {
      const dialog = document.createElement("dialog");
      dialog.className = "studio-glass-dialog bench-dialog" + (editNote ? " bench-dialog-note" : "");
      dialog.setAttribute("aria-labelledby","bench-dialog-title");
      dialog.innerHTML = `<header><div><small>${editNote ? "我的体系参照" : "试金石图鉴 · 构筑详卡"}</small>
        <h2 id="bench-dialog-title">${esc(row.label || row.name)}</h2></div>
        <button type="button" class="studio-action" data-close aria-label="关闭">${icon("close")}</button></header>
        ${editNote ? `<form><label>核心机制摘要 <small>（选填）</small>
          <textarea name="mechanismNote" rows="4">${esc(row.mechanismNote || "")}</textarea></label><p role="alert"></p>
          <div class="bench-actions"><button type="button" class="studio-action" data-close>取消</button>
          <button class="studio-action" type="submit">${trigger.dataset.benchAction === "edit" ? "保存摘要" : "确认钉选"}</button></div></form>` :
          '<div class="bench-build"></div>'}`;
      const lifecycle = new AbortController();
      document.body.append(dialog);
      dialog.addEventListener("close", () => { lifecycle.abort(); dialog.remove(); restoreFocus(trigger); }, { once:true });
      dialog.querySelectorAll("[data-close]").forEach(button => button.onclick = () => dialog.close());
      dialog.showModal();
      if (!editNote) {
        MingdingBuild.mount(dialog.querySelector(".bench-build"), row.buildBoard, {signal:lifecycle.signal, initialSection:"panel"});
        return;
      }
      const form = dialog.querySelector("form");
      form.elements.mechanismNote.focus();
      form.onsubmit = async event => {
        event.preventDefault();
        if (form.dataset.busy) return;
        form.dataset.busy = "1";
        const controls = dialog.querySelectorAll("button,textarea");
        controls.forEach(control => { control.disabled = true; });
        dialog.oncancel = event => event.preventDefault();
        try {
          const {pin} = await writePin("pin", {sourceRef:rowId(row), mechanismNote:form.elements.mechanismNote.value.trim()});
          pins = [...pins.filter(item => rowId(item) !== rowId(row)), pin];
          rows.set(rowId(row),pin);
          showPins(); showCandidates(); status.textContent = `已保存「${row.name}」的体系参照。`;
          if (dialog.open) dialog.close();
        } catch (error) { form.querySelector('[role="alert"]').textContent = error.message; }
        finally { delete form.dataset.busy; dialog.oncancel = null; controls.forEach(control => { control.disabled = false; }); }
      };
    }
    root.addEventListener("click", async event => {
      const button = event.target.closest("button");
      if (!button) return;
      if (button.dataset.benchTier) {
        tierVisit++; lastRun = null;
        tier = Number(button.dataset.benchTier);
        query = ""; filter = "all"; status.textContent = "";
        const url = new URL(location.href); url.searchParams.set("tier",String(tier)); history.replaceState(history.state,"",url);
        await loadTier(); return;
      }
      if (button.hasAttribute("data-bench-original-first")) { originalFirst = !originalFirst; showCandidates(); return; }
      if (button.dataset.benchFilter) { filter = button.dataset.benchFilter; showCandidates(); return; }
      const choice = button.dataset.benchAction, row = rows.get(button.dataset.ref);
      if (!row) return;
      if (choice === "run") {
        if (root.dataset.running) return;
        root.dataset.running = "true";
        const activeTier = tier, visit = tierVisit;
        lastRun = null;
        status.textContent = `正在为「${row.name}」运行同阶对标……`;
        button.disabled = true;
        try {
          const run = () => request("benchmark/run", {body: {sourceRef: rowId(row), tier: activeTier}});
          const result = await (window.StudioSync ? StudioSync.withWrite(["showcase"], run) : run());
          if (visit === tierVisit) {
            lastRun = {tier:activeTier, reportKey:result.reportKey, benchmark:result.benchmark};
            await loadTier();
            showLastRun();
          }
        } catch (error) { if (visit === tierVisit) status.textContent = error.message; }
        finally { delete root.dataset.running; button.disabled = false; }
        return;
      }
      if (choice !== "unpin") { openDialog(row,button,choice !== "detail"); return; }
      button.disabled = true;
      const activeLoad = pendingLoad;
      try {
        await writePin("unpin", {sourceRef:rowId(row)});
        if (activeLoad !== pendingLoad) return;
        pins = pins.filter(item => rowId(item) !== rowId(row));
        const original = candidates.find(item => rowId(item) === rowId(row));
        if (original) rows.set(rowId(row), original);
        showPins(); showCandidates(); restoreFocus(button); status.textContent = `已取消钉选「${row.name}」。`;
      } catch (error) { button.disabled = false; status.textContent = error.message; }
    });
    root.addEventListener("input", event => {
      if (event.target.type === "search") { query = event.target.value; showCandidates(); }
    });
    const watcher = window.StudioSync?.watch({scopes:["showcase","dossiers"], onRefresh:loadTier});
    await watcher?.ready;
    await loadTier();
  }

  function syncReportBadges(list) {
    for (const card of list.querySelectorAll(".cabinet-item")) {
      const badge = card.querySelector(".cabinet-snapshot-type");
      const status = card.querySelector(".cabinet-status");
      if (badge?.textContent.trim().startsWith("强度对标")) {
        badge.classList.add("bench-report-badge");
        if (status) status.hidden = true;
      } else if (status) {
        const label = MingdingBattle.catalogReportLabel(card.dataset.cabinetIndex);
        if (!label || status.textContent === label) continue;
        const rounds = status.textContent.trim();
        if (/^\d+ 回合$/u.test(rounds)) {
          const meta = card.querySelector(".cabinet-meta");
          if (meta) meta.append(` · ${rounds}`);
          else status.title = rounds;
        }
        status.textContent = label;
      }
    }
  }

  let reportObserver = null;
  window.addEventListener("pagehide", () => {
    reportObserver?.disconnect();
    reportObserver = null;
  });

  extensions.registerView("benchmark-lab",mount);
  extensions.onAfterRender(({main,view}) => {
    reportObserver?.disconnect();
    reportObserver = null;
    if (view !== "report") return;
    const controls = main.querySelector(".cabinet-controls");
    if (controls && !controls.querySelector("[data-bench-link]")) controls.insertAdjacentHTML("beforeend",
      `<a class="studio-action" data-bench-link href="/?view=benchmark-lab">${icon("benchmark")}试金石图鉴</a>`);
    const list = main.querySelector(".cabinet-items");
    if (!list) return;
    syncReportBadges(list);
    reportObserver = new MutationObserver(() => syncReportBadges(list));
    reportObserver.observe(list, {childList: true});
  });
})();
