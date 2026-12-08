(() => {
  "use strict";
  const ext = window.StudioExtensions;
  const viewName = "lorebook-sim";
  const title = "触发与 Token 透视";
  const kinds = {constant:"常驻蓝灯", keyword:"关键词绿灯", recursive:"递归连锁", sticky:"持续生效", budget:"预算挤出", inactive:"未触发"};
  const displayKind = row => row.reasonCode === "sticky" && row.kind === "keyword" ? "sticky" : row.kind;
  const tabs = {list:"触发清单", layers:"Prompt 注入顺序", chains:"递归触发链路", diagnose:"未触发诊断"};
  const sourceKinds = {installed:"酒馆现装",discovered:"其他世界书",dossiers:"本地编辑稿",protagonist:"主控专属",expansion:"扩展草案"};
  const ejsModes = [["static_estimate","按静态正文估算（推荐）"],["exclude_budget","不占普通预算"],["raw","按源码全文计费"]];
  const num = value => Number(value || 0).toLocaleString("zh-CN");
  const sum = rows => rows.reduce((total, row) => total + row.tokens, 0);
  const e = text => window.StudioExtensions.getContext().esc(text);
  const icon = (name, size = 17) => StudioIcons.icon(name, size);
  const button = (action, label, attrs = "") => `<button type="button" class="studio-action" data-ls="${action}" ${attrs}>${label}</button>`;
  const select = (name, label, options, current) => `<label class="ls-field"><span>${label}</span><select aria-label="${label}" name="${name}">${options.map(([value, text]) =>
    `<option value="${e(value)}"${String(value) === String(current) ? " selected" : ""}>${e(text)}</option>`).join("")}</select></label>`;
  const units = (values, suffix) => values.map(n => [n, `${n} ${suffix}`]);
  const heading = (symbol, text, side = "") => `<header class="ls-heading"><h3>${icon(symbol,19)}${text}</h3>${side}</header>`;
  const lamp = kind => `<span class="ls-lamp" data-kind="${e(kind)}">${e(kinds[kind] || kind)}</span>`;
  const empty = text => `<p class="ls-empty">${e(text)}</p>`;
  const notes = row => (row.notes || []).map(note => `<p class="ls-meta">${e(note)}</p>`).join("");

  function highlightWorkshop() {
    for (const link of document.querySelectorAll("#studio-nav > a, .remote-shortcut")) {
      link.removeAttribute("aria-current");
    }
    const toolsToggle = document.querySelector("[data-workshop-tools-toggle]");
    if (toolsToggle) toolsToggle.dataset.active = "true";
    const mobile = document.querySelector("[data-mobile-current-view]");
    if (mobile) mobile.textContent = "工坊工具";
  }

  function numericOptions(values, current, suffix) {
    const list = [...values];
    if (current != null && current !== "" && !list.includes(Number(current))) {
      list.push(Number(current));
      list.sort((a, b) => a - b);
    }
    return units(list, suffix);
  }

  function budgetOptions(current) {
    const values = [4096, 8192, 16384, 32768];
    if (current != null && current !== "" && !values.includes(Number(current))) {
      values.push(Number(current));
      values.sort((a, b) => a - b);
    }
    return [["", "不限"], ...values.map(n => [n, num(n)])];
  }

  function modeSelects(defaults = {}) {
    const scanDepth = defaults.scanDepth ?? 2;
    const recursionDepth = defaults.recursionDepth ?? 3;
    const budget = defaults.budget == null ? "" : defaults.budget;
    const ejsMode = defaults.ejsConstantMode || "static_estimate";
    return select("scanDepth", "扫描对话", numericOptions([0, 1, 2, 3, 4, 6, 8, 12, 24, 48], scanDepth, "楼"), scanDepth) +
      select("recursionDepth", "递归上限", numericOptions([0, 1, 2, 3, 4, 5, 8], recursionDepth, "轮"), recursionDepth) +
      select("budget", "Token 预算", budgetOptions(budget), budget) +
      select("ejsConstantMode", "EJS 常驻条口径", ejsModes, ejsMode) +
      `<label class="ls-field"><span>随机种子（选填）</span><input type="number" name="seed" min="0" step="1" placeholder="留空自动抽签" aria-label="随机种子"></label>`;
  }

  function defaultsHint(defaults = {}) {
    if (!defaults.fromTavernSettings) return "";
    const budgetText = defaults.budget == null ? "预算不限" : `预算上限 ${num(defaults.budget)} Token`;
    const recText = defaults.recursive === false
      ? "关闭递归"
      : defaults.tavernMaxRecursionSteps === 0
        ? `递归默认 ${num(defaults.recursionDepth)} 轮（酒馆为不限步数）`
        : `递归上限 ${num(defaults.recursionDepth)} 轮`;
    return `<p class="ls-defaults-hint">已按本机酒馆配置自动填入默认值：扫描最近 ${num(defaults.scanDepth)} 楼 · ${budgetText} · ${recText}。</p>`;
  }

  function revealCurrentNav(main) {
    const link = main.querySelector("[data-ls-nav]");
    if (!link) return;
    const nav = link.parentElement;
    const reveal = () => {
      const left = nav.getBoundingClientRect().left + nav.clientLeft;
      const right = left + nav.clientWidth;
      const bounds = link.getBoundingClientRect();
      if (bounds.right > right) nav.scrollLeft += Math.ceil(bounds.right - right);
      else if (bounds.left < left) nav.scrollLeft -= Math.ceil(left - bounds.left);
    };
    const observer = new ResizeObserver(reveal);
    observer.observe(nav);
    observer.observe(link);
    document.fonts.ready.then(reveal);
  }

  function budgetCard(result) {
    const {budget, activated, droppedByBudget, bloatWarnings} = result;
    const total = budget.used || 0;
    const ignored = budget.ignoredTokens || 0;
    const ejsExcluded = budget.ejsExcludedTokens || 0;
    const budgetUsed = budget.budgetUsed != null ? budget.budgetUsed : Math.max(0, total - ignored - ejsExcluded);
    const ejsCount = budget.ejsConstantCount || 0;
    const ejsRaw = budget.ejsRawTokens || 0;
    const ejsEst = budget.ejsEstimatedTokens || 0;
    const ejsMode = budget.ejsConstantMode || "static_estimate";
    const segmentKinds = ["constant","keyword","recursive"];
    if (activated.some(row => displayKind(row) === "sticky")) segmentKinds.push("sticky");
    const segments = segmentKinds.map(kind => {
      const tokens = sum(activated.filter(row => displayKind(row) === kind));
      return {kind,tokens,percent:total ? Math.round(tokens*100/total) : 0};
    });
    const top = activated.filter(row => row.kind === "constant" && row.tokens > 0).sort((a,b) => b.tokens-a.tokens).slice(0,5);
    const warnings = bloatWarnings.filter(t => !top.some(row => t === `常驻蓝灯「${row.title}」占用 ${row.tokens} Token`));
    const limitText = budget.limit == null ? "不限" : num(budget.limit);
    const hasExtra = ignored > 0 || ejsExcluded > 0;
    const scale = Math.max(1, budget.limit || 0, total);
    const breakdown = hasExtra
      ? `<div class="ls-bill-breakdown">
          <span>普通预算占用 <b>${num(budgetUsed)} / ${limitText}</b> T</span>
          ${ignored ? `<span>忽略预算额外占用 <b>+${num(ignored)}</b> T</span>` : ""}
          ${ejsExcluded ? `<span>不占预算的 EJS 常驻 <b>+${num(ejsExcluded)}</b> T</span>` : ""}
          <span>预计注入总量 <b>${num(total)}</b> T</span>
        </div>`
      : "";
    const ejsNotice = ejsCount
      ? `<p class="ls-ejs-note">${
          ejsMode === "exclude_budget"
            ? `<b>EJS 门控常驻提示 · 共 ${num(ejsCount)} 条（不占普通预算）</b>源码共 ${num(ejsRaw)} Token，离线按静态正文估算约 ${num(ejsEst)} Token，本轮仅列账不扣普通预算。`
            : ejsMode === "raw"
              ? `<b>EJS 门控常驻提示 · 共 ${num(ejsCount)} 条（按源码全文计费）</b>当前已按源码全文 ${num(ejsRaw)} Token 计入（静态正文约 ${num(ejsEst)} Token），较易挤占普通预算。`
              : `<b>EJS 门控常驻提示 · 共 ${num(ejsCount)} 条</b>源码共 ${num(ejsRaw)} Token，离线按静态正文估算约 ${num(ejsEst)} Token（实际注入长度视酒馆当下存档变量而定）。`
        }</p>`
      : "";
    return `<section class="ls-card ls-bill">${heading("compare","Token 账单",`<span class="ls-meta">${e(budget.method)}</span>`)}
      <div class="ls-billgrid"><div><p class="ls-bignum">${num(budgetUsed)} <small>/ ${limitText} Token${hasExtra ? "（普通预算）" : ""}</small></p>
      ${breakdown}
      <div class="ls-meter" aria-label="Token 预算分配">${segments.map(s => `<i data-kind="${s.kind}" style="width:${s.tokens*100/scale}%"></i>`).join("")}</div>
      <div class="ls-ledger">${segments.map(s => `<div>${lamp(s.kind)}<strong>${num(s.tokens)}</strong><small>${s.percent}%</small></div>`).join("")}
      <div>${lamp("budget")}<strong>${num(droppedByBudget.length)} 条</strong></div></div></div>
      <div class="ls-rank"><h4>高耗蓝灯榜 <small>前五条</small></h4>${top.map(row => `<div><span>${e(row.title)}</span><b>${num(row.tokens)}</b></div>`).join("") || empty("没有占用 Token 的常驻条目进入上下文。")}</div></div>
      ${ignored ? `<p class="ls-budget-note"><b>忽略预算额外占用 · ${num(ignored)} Token</b>这些条目在酒馆里不受普通预算上限限制，已单独列账并计入预计注入总量（总计 ${num(total)} Token）。</p>` : ""}
      ${ejsNotice}
      ${warnings.length ? `<div class="ls-warnings">${warnings.map(t => `<p>${icon("radar",15)} ${e(t)}</p>`).join("")}</div>` : ""}</section>`;
  }

  function hits(row) {
    return (row.matches || []).map(hit => {
      const where = hit.floor != null ? `第 ${e(hit.floor)}${hit.throughFloor != null && hit.throughFloor !== hit.floor ? "–"+e(hit.throughFloor) : ""} 楼` : hit.fromId ? "条目正文" : "";
      return `<span class="ls-hit"><mark>${e(hit.key)}</mark> ${e(hit.text && hit.text !== hit.key ? hit.text.slice(0,110) : "")} <small>${where}</small></span>`;
    }).join("");
  }

  function entryRow(row, index) {
    const tokenLabel = row.kind === "constant" && row.hasEjs && row.rawTokens != null && row.rawTokens !== row.tokens
      ? `${num(row.tokens)} T（源码 ${num(row.rawTokens)} T）`
      : `${num(row.tokens)} T`;
    return `<details class="ls-entry" data-index="${index}"><summary><span class="ls-rowhead">${lamp(displayKind(row))}<strong>${e(row.title)}</strong><small>${tokenLabel}</small></span>
      <span class="ls-meta">${e(row.sourceName)}</span>${hits(row)}</summary><div class="ls-entrybody"><p>${e(row.reason)}</p>${notes(row)}<pre></pre></div></details>`;
  }

  async function mount(main, ctx) {
    StudioPage.title(title);
    main.innerHTML = window.MingdingWorkshop.header("lorebook") + `<section class="ls-workbench"><header class="ls-title">${icon("radar",28)}<div><h2>${title}</h2><p>用一段对话查看哪些条目进入上下文，以及它们占了多少 Token。</p></div></header><div data-ls-root role="region" aria-label="${title}">${empty("正在读取本机世界书…")}</div></section>`;
    highlightWorkshop();
    revealCurrentNav(main);
    const root = main.querySelector("[data-ls-root]");
    const api = (path, opts) => ctx.request("wo34/"+path,opts);
    const {sources, defaultSelectedIds, saves, defaults = {}, warnings = []} = await api("sources");
    const initialIds = Array.isArray(defaultSelectedIds) && defaultSelectedIds.length
      ? defaultSelectedIds
      : sources.filter(s => s.tavernEnabled || s.kind === "installed").map(s => s.id);
    const validIds = new Set(sources.map(s => s.id));
    const selected = new Set(initialIds.filter(id => validIds.has(id)));
    if (!selected.size && sources.length) selected.add(sources[0].id);
    const custom = [];
    let messages = [{floor:1,text:"",name:""}], sampleContext = null, loadedSaveLabel = "";
    let result, lastBody, tab = "list", filter = "all", term = "", page = 0, visible = [], diagnosisVersion = 0, instruction = "";
    let triggers = [], missed = [], activatedById = new Map();
    let byRound = new Map(), byParent = new Map(), chainRound = "", chainParent = "";
    let running = false, edits = 0;
    const $ = selector => root.querySelector(selector);
    const value = name => root.querySelector('[name="'+name+'"]')?.value ?? "";
    const status = (msg, error = false) => {
      const node = $("[data-status]");
      node.textContent = msg;
      node.classList.toggle("ls-error", error);
    };
    const settingsSummaryText = () => {
      const scanD = value("scanDepth") || String(defaults.scanDepth ?? 2);
      const recD = value("recursionDepth") || String(defaults.recursionDepth ?? 3);
      const budgetVal = value("budget");
      const budgetText = budgetVal === "" ? "预算不限" : `预算 ${num(budgetVal)} T`;
      return `扫描 ${scanD} 楼 · 递归 ${recD} 轮 · ${budgetText}`;
    };
    const dialogSummaryText = () => {
      const filled = messages.filter(m => m.text.trim());
      if (!filled.length) return "空白对话（仅测常驻蓝灯）";
      if (loadedSaveLabel) return `已载入《${loadedSaveLabel}》最近 ${messages.length} 楼`;
      const preview = filled.at(-1).text.trim().replace(/\s+/g, " ").slice(0, 26);
      return `手工 ${messages.length} 楼 · ${preview}${filled.at(-1).text.trim().length > 26 ? "…" : ""}`;
    };
    root.innerHTML = `<section class="ls-card ls-hero-card">
        <div class="ls-hero-top">
          <div class="ls-sample">${select("saveId","酒馆存档",saves.map(s=>[s.id,s.name]),saves.find(s=>s.primary)?.id || saves[0]?.id)}
            ${select("sampleDepth","最近楼数",units([1,2,4,6,8,12,24],"楼"),6)}
            ${button("sample",icon("feather",15)+"一键载入最近存档对话",saves.length ? "" : "disabled")}</div>
          ${button("run",icon("radar",17)+"开始仿真透视")}
        </div>
        <div class="ls-quick-summary">
          <span><strong>世界书</strong> <em data-source-count></em></span>
          <span><strong>测试对话</strong> <em data-dialog-summary></em></span>
          <span><strong>参数</strong> <em data-settings-summary></em></span>
        </div>
      </section>
      <div class="ls-folds">
        <details class="ls-fold" data-fold="sources">
          <summary><span class="ls-fold-title">${icon("dossier",17)}装配世界书与临时导入</span><small data-source-fold-meta></small></summary>
          <div class="ls-fold-body">
            <div class="ls-source-tools"><input type="search" aria-label="查找世界书" placeholder="查找世界书" data-source-search>${button("all","全选")}${button("none","清空")}</div>
            <div class="ls-sources" data-sources></div>
            <details class="ls-import"><summary>添加临时世界书（粘贴或上传 JSON）</summary><div class="ls-import-body">
            <label class="ls-field"><span>世界书 JSON</span><textarea data-json rows="3" placeholder="粘贴酒馆世界书 JSON"></textarea></label>
            <div class="ls-actions">${button("paste","加入本次仿真")}<label class="studio-action ls-file">上传 JSON<input type="file" accept=".json,application/json" multiple data-files></label></div></div></details><div data-custom></div>
          </div>
        </details>
        <details class="ls-fold" data-fold="dialog">
          <summary><span class="ls-fold-title">${icon("feather",17)}手工编辑测试对话</span><small data-dialog-fold-meta></small></summary>
          <div class="ls-fold-body">
            <div data-messages class="ls-messages"></div>
            <div class="ls-edit-tools">${button("add-floor","＋ 添加一楼")}${button("reset-dialog","新建空白对话")}</div>
          </div>
        </details>
        <details class="ls-fold" data-fold="settings">
          <summary><span class="ls-fold-title">${icon("compare",17)}高级仿真参数</span><small data-settings-fold-meta></small></summary>
          <div class="ls-fold-body">
            <div class="ls-settings">${modeSelects(defaults)}</div>
            ${defaultsHint(defaults)}
          </div>
        </details>
      </div>
      <p data-status class="ls-status" role="status"></p><div data-results></div>`;
    window.StudioControls?.enhanceSelects(root);

    function syncSummaries() {
      const enabledCount = sources.filter(s => selected.has(s.id) && s.tavernEnabled).length;
      const totalSelected = selected.size + custom.length;
      const countText = enabledCount
        ? `已选 ${num(totalSelected)} 本（含 ${num(enabledCount)} 本酒馆启用）`
        : `已选 ${num(totalSelected)} 本`;
      $("[data-source-count]").textContent = countText;
      $("[data-source-fold-meta]").textContent = countText;
      const dlgText = dialogSummaryText();
      $("[data-dialog-summary]").textContent = dlgText;
      $("[data-dialog-fold-meta]").textContent = dlgText;
      const setText = settingsSummaryText();
      $("[data-settings-summary]").textContent = setText;
      $("[data-settings-fold-meta]").textContent = setText;
    }

    function renderSources() {
      const query = $("[data-source-search]").value.trim().toLowerCase();
      const groups = new Map();
      for (const source of sources) {
        const group = sourceKinds[source.kind] || "世界书";
        if (!(source.name + group + (source.tavernMountLabel || "")).toLowerCase().includes(query)) continue;
        if (!groups.has(group)) groups.set(group, []);
        groups.get(group).push(source);
      }
      $("[data-sources]").innerHTML = [...groups].map(([label,books]) => `<h4 class="ls-source-group">${e(label)}</h4>` + books.map(s => `<label class="ls-source">
        <input type="checkbox" value="${e(s.id)}" ${selected.has(s.id) ? "checked" : ""}><span><strong>${e(s.name)}${s.tavernMountLabel ? `<em class="ls-mount-tag" data-enabled="${s.tavernEnabled ? "true" : "false"}">${e(s.tavernMountLabel)}</em>` : ""}</strong><small>${num(s.count)} 条 · 蓝灯 ${num(s.constantCount)} · ${num(s.tokens)} T</small></span></label>`).join("")).join("") || empty("没有找到世界书。");
      sourceCount();
    }
    function sourceCount() { syncSummaries(); }
    function renderCustom() {
      $("[data-custom]").innerHTML = custom.map((s,i) => `<div class="ls-custom"><span>${e(s.name)}</span>${button("remove-book","移除",`data-index="${i}" aria-label="移除 ${e(s.name)}"`)}</div>`).join("");
      sourceCount();
    }
    function parseBook(raw, name) {
      let book;
      try { book = JSON.parse(raw.replace(/^\uFEFF/,"")); }
      catch (err) { throw new Error(`${name} 的 JSON 格式有误。${err.message}`); }
      const lore = book?.data?.character_book || book;
      if (!lore?.entries || typeof lore.entries !== "object") throw new Error(`${name} 缺少世界书条目集合 entries。`);
      return {name:lore.name || book.name || name,book};
    }
    function renderMessages() {
      $("[data-messages]").innerHTML = messages.map((m,i) => `<div class="ls-floor"><label><span>第 ${e(m.floor)} 楼${m.name ? " · "+e(m.name) : ""}</span><textarea rows="${messages.length === 1 ? 4 : 2}" data-floor="${i}" placeholder="输入这层对话，保留原有换行">${e(m.text)}</textarea></label>${messages.length > 1 ? button("remove-floor","移除",`data-index="${i}" aria-label="移除第 ${e(m.floor)} 楼"`) : ""}</div>`).join("");
      syncSummaries();
    }
    function changed() {
      edits++;
      if (result && !running) status("配置已修改。下方保留上次结果，开始仿真可重新计算。");
    }
    function searchRow(row) {
      return !term || [row.title,row.sourceName,row.reason,...(row.matches || []).map(h=>h.key)].some(text => String(text || "").toLowerCase().includes(term));
    }
    function renderPane() {
      const panel = $("[data-panel]");
      if (!panel) return;
      const diag = tab === "diagnose";
      const search = tab === "list" || diag;
      panel.innerHTML = `${search ? `<div class="ls-filters"><label class="ls-search"><span>${diag ? "查找未入选条目" : "查找触发条目"}</span><input type="search" data-list-search placeholder="名称、来源或关键词" aria-label="查找条目"></label>
        ${!diag ? select("filter","触发类型",[["all","全部"],...Object.entries(kinds).filter(([k])=>k!=="inactive")],filter) : ""}</div>` : ""}
        ${diag ? '<div data-diagnosis aria-live="polite"></div>' : ""}<div data-items></div>`;
      if (search) $("[data-list-search]").value = term;
      window.StudioControls?.enhanceSelects(panel);
      renderItems();
    }
    function renderItems() {
      const holder = $("[data-items]");
      let rows, renderer, noRows;
      if (tab === "layers") {
        rows = result.promptLayers;
        renderer = (layer,i) => {
          const entries = layer.entries;
          const ends = entries.length > 1 ? [entries[0].title, entries.at(-1).title] : entries.map(row=>row.title);
          return `<details class="ls-layer" data-layer="${i}"><summary><b>${e(layer.label)}</b><span>${num(entries.length)} 条 · ${num(layer.tokens)} T</span>
            <small class="ls-layer-preview">${ends.map(e).join(entries.length > 2 ? "　…　" : "　→　")}</small></summary><ol></ol></details>`;
        };
        noRows = "本次没有条目进入上下文。";
      } else if (tab === "chains") {
        rows = chainParent ? byParent.get(chainParent) : chainRound ? byRound.get(chainRound) : result.recursionEdges;
        renderer = edge => {
          const source = activatedById.get(edge.fromId);
          const children = byParent.get(edge.toId);
          const origin = source?.matches?.find(hit=>hit.floor != null);
          return `<article class="ls-edge"><span class="ls-round">第 ${e(edge.round)} 轮</span><div><strong>${e(edge.fromTitle || "输入对话")}</strong>
            ${source ? `<span>${lamp(displayKind(source))} ${origin ? `<small>第 ${e(origin.floor)} 楼 · <mark>${e(origin.key)}</mark></small>` : ""}</span>` : ""}
            <span class="ls-arrow">正文命中 <mark>${e(edge.key)}</mark> ↓</span><strong>${e(edge.toTitle)}</strong>
            ${children ? button("children",`继续看下游 · ${num(children.length)} 段`,`data-parent="${e(edge.toId)}"`) : ""}</div></article>`;
        };
        noRows = "本次没有递归连锁。可以提高递归上限或调整测试对话。";
      } else if (tab === "diagnose") {
        rows = missed.filter(searchRow);
        renderer = (row,i) => `<button type="button" class="ls-diagnose" data-ls="diagnose" data-index="${i}"><span>${lamp(row.kind)} <strong>${e(row.title)}</strong><small>${e(row.sourceName)}</small></span><b>查原因 ›</b></button>`;
        noRows = "没有找到符合条件的未入选条目。";
      } else {
        rows = triggers.filter(r => (filter === "all" || filter === displayKind(r)) && searchRow(r));
        renderer = entryRow;
        noRows = "没有找到符合条件的条目。";
      }
      const size = tab === "layers" ? Math.max(1,rows.length) : 20;
      const pages = Math.max(1, Math.ceil(rows.length/size));
      page = Math.min(Math.max(0,page),pages-1);
      visible = rows.slice(page*size,(page+1)*size);
      const chainIntro = tab === "chains" && byRound.size ? `<div class="ls-chain-nav" role="group" aria-label="按递归轮次查看">
        ${button("chain-round","全部链路",`data-round="" aria-pressed="${!chainParent && !chainRound}"`)}
        ${[...byRound].map(([round,edges])=>button("chain-round",`第 ${e(round)} 轮 · ${num(new Set(edges.map(edge=>edge.toId)).size)} 条`,`data-round="${e(round)}" aria-pressed="${!chainParent && chainRound===round}"`)).join("")}</div>
        ${chainParent ? `<p class="ls-path">查看「${e(activatedById.get(chainParent)?.title)}」正文带出的条目</p>` : ""}` : "";
      holder.innerHTML = `${chainIntro}<div class="ls-items">${visible.map(renderer).join("") || empty(noRows)}</div>${rows.length ? `<div class="ls-pager"><span>共 ${num(rows.length)} ${tab === "layers" ? "层" : "条"}</span>${pages > 1 ? `${button("prev","上一页",page===0?"disabled":"")}<small>${page+1} / ${pages}</small>${button("next","下一页",page===pages-1?"disabled":"")}` : ""}</div>` : ""}`;
    }
    function renderResult() {
      $("[data-results]").innerHTML = budgetCard(result) + `<section class="ls-card ls-results">${heading("dossier","仿真结果",`<span class="ls-meta">入选 ${num(result.summary.active)} / ${num(result.summary.total)} 条</span>`)}
        <div class="ls-tabs" role="group" aria-label="仿真结果分区">${Object.entries(tabs).map(([key,label]) => button("tab",label,`data-tab="${key}" aria-pressed="${tab===key}"`)).join("")}</div>
        <div data-panel></div></section>`;
      renderPane();
    }
    async function diagnose(row) {
      const version = ++diagnosisVersion;
      const target = $("[data-diagnosis]");
      instruction = "";
      target.textContent = "正在核对上次仿真条件…";
      target.scrollIntoView({block:"nearest"});
      try {
        const data = await api("diagnose",{body:{runId:result.runId,entryId:row.id,lastBody:lastBody || null}});
        if (version !== diagnosisVersion || !target.isConnected) return;
        if (data.runId && result) result.runId = data.runId;
        instruction = data.instruction || "";
        target.innerHTML = `<article class="ls-verdict"><h4>${e(data.entry.title)}</h4><p>${e(data.reason)}</p>${hits(data.entry)}${notes(data.entry)}
          ${instruction ? `<details><summary>优化关键词委托</summary><p>${e(instruction)}</p></details>${button("copy","复制优化关键词委托")}` : ""}</article>`;
      } catch (err) { if (version === diagnosisVersion) target.textContent = err.message; }
    }
    async function run(btn) {
      if (running) return;
      if (!selected.size && !custom.length) throw new Error("请先选择或添加一本世界书。");
      const rawSeed = value("seed").trim();
      const seedVal = rawSeed !== "" && /^\d+$/.test(rawSeed) ? Number(rawSeed) : crypto.getRandomValues(new Uint32Array(1))[0];
      const body = {sourceIds:[...selected],customBooks:[...custom],messages:messages.map(m=>({...m})),
        scanDepth:Number(value("scanDepth")),recursionDepth:Number(value("recursionDepth")),
        budget:value("budget") === "" ? null : Number(value("budget")),
        ejsConstantMode:value("ejsConstantMode") || "static_estimate",
        seed:seedVal,
        ...(sampleContext && {sampleContext})};
      const startEdits = edits;
      running = true; btn.disabled = true; status("正在核对触发词、递归与预算…");
      try {
        const next = await api("simulate",{body});
        result = next; lastBody = body; diagnosisVersion++; instruction = "";
        activatedById = new Map(result.activated.map(row => [row.id,row]));
        byRound = new Map(); byParent = new Map(); chainRound = ""; chainParent = "";
        for (const edge of result.recursionEdges) {
          const round = String(edge.round);
          if (!byRound.has(round)) byRound.set(round,[]);
          if (!byParent.has(edge.fromId)) byParent.set(edge.fromId,[]);
          byRound.get(round).push(edge);
          byParent.get(edge.fromId).push(edge);
        }
        triggers = ["keyword","recursive","sticky","constant"].flatMap(kind=>result.activated.filter(row=>displayKind(row)===kind)).concat(result.droppedByBudget);
        missed = [...result.droppedByBudget,...result.inactiveSample];
        tab = "list"; page = 0; term = ""; filter = "all";
        renderResult();
        status(startEdits !== edits ? "仿真已完成。配置已修改，可重新计算。" : "仿真已完成。");
        $("[data-results]").scrollIntoView({block:"start"});
      } finally { running = false; btn.disabled = false; }
    }
    root.addEventListener("input", event => {
      const el = event.target;
      if (el.matches("[data-source-search]")) renderSources();
      if (el.matches("[data-list-search]")) { term = el.value.trim().toLowerCase(); page=0; renderItems(); }
      if (el.matches("[data-floor]")) { loadedSaveLabel = ""; messages[Number(el.dataset.floor)].text=el.value; syncSummaries(); changed(); }
      if (el.name === "seed") changed();
    });
    root.addEventListener("change", async event => {
      const el = event.target;
      if (el.matches("[data-sources] input")) {
        if (el.checked) selected.add(el.value); else selected.delete(el.value);
        sourceCount(); changed();
      } else if (el.name === "filter") { filter=el.value; page=0; renderItems(); }
      else if (["scanDepth","recursionDepth","budget","ejsConstantMode"].includes(el.name)) { syncSummaries(); changed(); }
      else if (el.matches("[data-files]")) {
        try {
          const books = await Promise.all([...el.files].map(async file => parseBook(await file.text(),file.name)));
          custom.push(...books); renderCustom(); changed(); status(`已加入 ${books.length} 本临时世界书。`);
        } catch (err) { status(err.message,true); }
        el.value="";
      }
    });
    root.addEventListener("toggle",event => {
      const el = event.target;
      if (el.matches(".ls-entry") && el.open) el.querySelector("pre").textContent = visible[Number(el.dataset.index)]?.content || "此条没有可预览的正文。";
      if (el.matches(".ls-layer") && el.open && !el.querySelector("li")) {
        const layer = visible[Number(el.dataset.layer)];
        if (layer) el.querySelector("ol").innerHTML = layer.entries.map(r=>`<li><span>${e(r.title)}</span><small>${num(r.tokens)} T</small></li>`).join("");
      }
    },true);
    root.addEventListener("click",async event => {
      const btn = event.target.closest("[data-ls]");
      if (!btn) return;
      const i = Number(btn.dataset.index);
      try {
        switch (btn.dataset.ls) {
          case "all": sources.forEach(s=>selected.add(s.id)); renderSources(); changed(); break;
          case "none": selected.clear(); renderSources(); changed(); break;
          case "paste": custom.push(parseBook($("[data-json]").value,`临时世界书 ${custom.length+1}`)); renderCustom(); $("[data-json]").value=""; changed(); status("已加入临时世界书。"); break;
          case "remove-book": custom.splice(i,1); renderCustom(); changed(); break;
          case "add-floor": sampleContext=null; loadedSaveLabel=""; messages.push({floor:Number(messages.at(-1).floor)+1,text:"",name:""}); renderMessages(); $("[data-messages]").lastElementChild.querySelector("textarea").focus(); changed(); break;
          case "remove-floor": sampleContext=null; loadedSaveLabel=""; messages.splice(i,1); renderMessages(); changed(); break;
          case "reset-dialog": sampleContext=null; loadedSaveLabel=""; messages=[{floor:1,text:"",name:""}]; renderMessages(); changed(); $("[data-floor]").focus(); break;
          case "sample": {
            btn.disabled=true;
            try {
              const saveId = value("saveId");
              const data = await api("sample-chat",{params:{saveId,depth:value("sampleDepth")}});
              if (!data.messages.length) throw new Error("这份存档没有可读取的对话。");
              messages=data.messages.map(m=>({...m})); sampleContext=data.sampleContext || null;
              loadedSaveLabel = saves.find(s => s.id === saveId)?.name || "当前存档";
              renderMessages(); changed(); status(`已载入《${loadedSaveLabel}》最近 ${messages.length} 楼对话，点击「开始仿真透视」查看预算与命中结果。`);
            } finally { btn.disabled=false; }
            break;
          }
          case "run": await run(btn); break;
          case "tab": tab=btn.dataset.tab; term=""; page=0; diagnosisVersion++; instruction=""; root.querySelectorAll("[data-tab]").forEach(b=>b.setAttribute("aria-pressed",String(b===btn))); renderPane(); break;
          case "prev": page--; renderItems(); $("[data-panel]").scrollIntoView({block:"start"}); break;
          case "next": page++; renderItems(); $("[data-panel]").scrollIntoView({block:"start"}); break;
          case "chain-round": chainRound=btn.dataset.round; chainParent=""; page=0; renderItems(); break;
          case "children": chainParent=btn.dataset.parent; chainRound=""; page=0; renderItems(); $("[data-panel]").scrollIntoView({block:"start"}); break;
          case "diagnose": await diagnose(visible[i]); break;
          case "copy": await StudioControls.copyText(instruction); btn.textContent="已复制委托"; break;
        }
      } catch (err) { status(err.message,true); }
    });
    const draftId=ctx.route.get("draft");
    if(draftId){
      const draft=sources.find(source=>source.id==="expansion:"+draftId);
      if(draft){selected.add(draft.id);status("已带入扩展草案，可输入对话试测。");}
      else status("本地找不到这份扩展草案。",true);
    } else if (Array.isArray(warnings) && warnings.length) {
      const sample = warnings.slice(0, 2).map(w => (typeof w === "string" ? w : (w.reason || w.name || ""))).filter(Boolean).join("；");
      status(`已跳过 ${num(warnings.length)} 本存在条目编号或格式异常的世界书${sample ? "：" + sample : ""}。`, true);
    }
    renderSources(); renderCustom(); renderMessages();
  }
  ext.registerView(viewName,mount);
})();
