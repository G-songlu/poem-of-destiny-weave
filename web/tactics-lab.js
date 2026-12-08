(() => {
  "use strict";

  const teamLabels = { ally: "我方阵容", enemy: "敌方阵容" };
  const basicSkills = [
    { name: "普攻", slot: "攻击" },
    { name: "拉近目标", slot: "动作" },
    { name: "拉开距离", slot: "动作" },
    { name: "待机回气", slot: "动作" },
  ];
  const slots = ["攻击", "动作"];
  const resources = ["HP", "MP", "SP"];
  const number = new Intl.NumberFormat("zh-CN");
  const escape = value => String(value ?? "").replace(/[&<>"']/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
  const option = (value, label, current, unavailable = false) =>
    `<option value="${escape(value)}"${value === current ? " selected" : ""}${unavailable ? " disabled" : ""}>${escape(label)}</option>`;
  const normalized = value => String(value ?? "").normalize("NFKC").trim().toLowerCase();
  const shortName = value => normalized(value).split(/[·・(]/, 1)[0];
  const removeIcon = StudioIcons.icon("close");
  const upIcon = StudioIcons.icon("up");
  const downIcon = StudioIcons.icon("down");

  function tierLabel(value) {
    if (value == null || value === "") return "";
    return /^[一二三四五六七\d]+$/u.test(String(value)) ? `第 ${value} 层级` : value;
  }

  function skillLabel(skill) {
    const cost = skill.costText?.trim();
    return [skill.name, skill.power != null ? `威力 ${skill.power}` : "", cost,
      skill.simulatable === false ? skill.reason || "未纳入推演" : ""].filter(Boolean).join(" · ");
  }

  function actorSlots(unit, currentSlot = "") {
    const extra = [];
    for (const candidate of ["免费", "反应"]) {
      if (currentSlot === candidate || (unit.entry.skills || []).some(skill => skill.slot === candidate)) {
        extra.push(candidate);
      }
    }
    return [...slots, ...extra];
  }

  function actorSkills(unit, slot) {
    const authored = (unit.entry.skills || []).filter(skill => skill.slot === slot);
    const known = new Set(authored.map(skill => skill.name));
    return [...authored, ...basicSkills.filter(skill => skill.slot === slot && !known.has(skill.name))];
  }

  function fallbackRows(entry) {
    return entry.gambits.filter(row => basicSkills.some(skill => skill.name === row.skillName));
  }

  function actorCard(unit, renderPortrait, working) {
    const { entry, id, position } = unit;
    const forms = entry.forms || [];
    const formLabel = `选择${entry.name}的形态`;
    const positionLabel = `${entry.name}初始站位`;
    const locked = working || unit.loading;
    return `<article class="tactics-actor" data-tactics-actor="${id}" aria-busy="${Boolean(unit.loading)}">
      <div class="tactics-actor-heading">
        ${renderPortrait(entry, "tactics-avatar")}
        <div class="tactics-actor-name"><h4>${escape(entry.name)}</h4>${tierLabel(entry.lifeTier) ? `<small>${escape(tierLabel(entry.lifeTier))}</small>` : ""}</div>
        <button type="button" class="tactics-icon" data-tactics-remove="${id}" aria-label="移除${escape(entry.name)}"${locked ? " disabled" : ""}>${removeIcon}</button>
      </div>
      <dl class="tactics-resources" aria-label="资源上限">${resources.map(resource =>
        `<div data-resource="${resource}"><dt>${resource}</dt><dd>${entry.resources?.[resource] == null ? "—" : number.format(entry.resources[resource])}</dd></div>`).join("")}</dl>
      <div class="tactics-actor-fields">
        ${forms.length > 1 ? `<label class="field"><span>形态</span><select data-tactics-form="${id}" aria-label="${escape(formLabel)}"${locked ? " disabled" : ""}>
          ${forms.map(form => option(form, form, entry.form || forms[0])).join("")}
        </select></label>` : ""}
        <label class="field"><span>初始站位</span><input type="number" step="1" min="-100" max="100" required data-tactics-position="${id}" value="${escape(position)}" aria-label="${escape(positionLabel)}"${locked ? " disabled" : ""}></label>
      </div>
    </article>`;
  }

  function renderRows(unit, rows, conditions) {
    const conditionOptions = value => option("", "无额外条件", value || "") + conditions.map(condition =>
      option(condition.id, condition.label, value)).join("");
    const indexLabel = index => String(index + 1).padStart(2, "0");
    return rows.map((row, index) => {
      const slot = row.slot;
      const label = indexLabel(index);
      const skills = actorSkills(unit, slot);
      const active = skills.find(skill => skill.name === row.skillName);
      return `<li class="tactics-row" data-tactics-row="${index}"${row.enabled ? "" : ' data-disabled'}>
        <span class="tactics-priority" aria-label="顺位 ${label}">${label}</span>
        <label class="tactics-row-field tactics-slot"><span>行动槽位</span><select data-row-field="slot" aria-label="第 ${label} 行行动槽位">
          ${actorSlots(unit, slot).map(value => option(value, `[${value}]`, slot)).join("")}
        </select></label>
        <label class="tactics-row-field tactics-skill"><span>技能</span><select data-row-field="skillName" aria-label="第 ${label} 行技能" title="${escape(active ? skillLabel(active) : row.skillName)}">
          ${active ? "" : option(row.skillName, row.skillName, row.skillName)}
          ${skills.map(skill => option(skill.name, skillLabel(skill), row.skillName, skill.simulatable === false)).join("")}
        </select></label>
        <label class="tactics-row-field tactics-condition-1"><span>条件 1</span><select data-row-field="condition1" aria-label="第 ${label} 行条件 1">${conditionOptions(row.condition1)}</select></label>
        <label class="tactics-row-field tactics-condition-2"><span>条件 2</span><select data-row-field="condition2" aria-label="第 ${label} 行条件 2">${conditionOptions(row.condition2)}</select></label>
        <div class="tactics-row-actions">
          <label class="tactics-enabled" title="启用"><input type="checkbox" data-row-field="enabled" aria-label="启用第 ${label} 行"${row.enabled ? " checked" : ""}></label>
          <button type="button" class="tactics-icon" data-row-move="-1" title="上移" aria-label="上移第 ${label} 行"${index === 0 ? " disabled" : ""}>${upIcon}</button>
          <button type="button" class="tactics-icon" data-row-move="1" title="下移" aria-label="下移第 ${label} 行"${index === rows.length - 1 ? " disabled" : ""}>${downIcon}</button>
          <button type="button" class="tactics-icon" data-row-delete title="删除" aria-label="删除第 ${label} 行">${removeIcon}</button>
        </div>
      </li>`;
    }).join("");
  }

  async function mount(root, { request, route, renderPortrait, bindPortraits }) {
    StudioPage.title("高级沙盘（试验）");
    root.innerHTML = `<section class="tactics-lab" data-tactics-lab aria-labelledby="tactics-title">
      ${StudioControls.pageBanner({title:"高级沙盘（试验）",titleId:"tactics-title", eyebrow:"战报展板"})}
      <div class="bench-toolbar"><a href="/?view=report" class="studio-action">${StudioIcons.icon("back")}战报展板</a>
        <p>选好双方角色，再按出招顺序编排策略，用相同骰运比较表现。</p></div>
      <form class="tactics-form">
        <fieldset data-tactics-fields disabled>
          <section class="tactics-section" aria-labelledby="tactics-lineup"><h2 id="tactics-lineup">双方布阵</h2>
            <p class="tactics-status quiet" role="status" data-tactics-notice>正在读取本机参战角色…</p>
            <div class="tactics-teams">${Object.entries(teamLabels).map(([team, label]) =>
              `<section class="tactics-team" data-tactics-team="${team}" aria-labelledby="tactics-${team}">
                <div class="tactics-team-heading"><h3 id="tactics-${team}">${label}</h3><span data-tactics-size>0 / 4</span>
                  <button type="button" data-tactics-picker="${team}" aria-label="添加${team === "ally" ? "我方" : "敌方"}角色" aria-haspopup="dialog">＋ 添加角色</button></div>
                <div class="tactics-members" data-tactics-members><p class="quiet">正在读取可参战角色…</p></div>
              </section>`).join("")}</div>
          </section>
          <section class="tactics-section tactics-playbook" aria-labelledby="tactics-playbook"><h2 id="tactics-playbook">优先级战术表</h2>
            <p class="tactics-rule">从首行起检查，每个行动槽执行首条条件、资源与射程都满足的战术。</p>
            <div class="tactics-tabs">
              <div role="tablist" aria-label="对照策略" data-tactics-strategies></div>
              <button type="button" data-tactics-copy>＋ 新增对照策略</button>
              <button type="button" data-tactics-delete-strategy>删除当前策略</button>
              <button type="button" data-tactics-undo-strategy hidden>撤销删除</button>
            </div>
            <div class="tactics-table-panel" id="tactics-strategy-panel" role="tabpanel">
              <div class="tactics-unit-tabs" role="group" aria-label="编辑参战角色" data-tactics-unit-tabs></div>
              <div data-tactics-table><p class="quiet">为任意一方添加角色即可编排战术。</p></div>
            </div>
          </section>
          <section class="tactics-section tactics-run" aria-labelledby="tactics-run-heading"><h2 id="tactics-run-heading">开始演练</h2>
            <div class="tactics-run-fields">
              <label class="field"><span>演练标题</span><input data-tactics-title placeholder="默认使用对战双方名称" maxlength="120"></label>
              <label class="field"><span>每组对照局数</span><select data-tactics-games>${[100, 200, 400, 800].map(value => option(value, `${value} 局`, 200)).join("")}</select></label>
              <button type="submit" class="primary" data-tactics-run disabled>开始同骰运演练</button>
            </div>
          </section>
        </fieldset>
        <p class="tactics-status quiet" role="status" data-tactics-status></p>
      </form>
      <dialog class="tactics-roster studio-glass-dialog" data-tactics-roster aria-labelledby="tactics-roster-title">
        <header><h2 id="tactics-roster-title">添加参战角色</h2>
          <button type="button" class="tactics-icon" data-tactics-roster-close aria-label="关闭角色选择">${removeIcon}</button></header>
        <label class="field"><span>查找角色</span><input type="search" data-tactics-search placeholder="输入角色名" autocomplete="off"></label>
        <p class="tactics-picker-count quiet" data-tactics-picker-count role="status"></p>
        <div class="tactics-choices" data-tactics-options></div>
      </dialog>
    </section>`;

    const lab = root.querySelector("[data-tactics-lab]");
    const select = selector => lab.querySelector(selector);
    const form = select(".tactics-form");
    window.StudioControls?.enhanceSelects(root);
    const fields = select("[data-tactics-fields]");
    const notice = select("[data-tactics-notice]");
    const status = select("[data-tactics-status]");
    const picker = select("[data-tactics-roster]");
    const lookup = select("[data-tactics-search]");
    const roster = select("[data-tactics-options]");
    const strategyTabs = select("[data-tactics-strategies]");
    const currentPanel = select("#tactics-strategy-panel");
    const unitTabs = select("[data-tactics-unit-tabs]");
    const table = select("[data-tactics-table]");
    const copy = select("[data-tactics-copy]");
    const run = select("[data-tactics-run]");
    const teams = { ally: [], enemy: [] };
    const strategies = [
      { name: "策略 A", fallback: false, gambits: {} },
      { name: "策略 B", fallback: true, gambits: {} },
    ];
    let actors = [], conditions = [];
    let strategyIndex = 0, selectedId = "", pickerTeam = "", loading = 0, running = false;
    let nextActorId = 0, nextRowId = 0, nextStrategyNo = 2;
    const removedStrategies = [];
    const units = () => [...teams.ally, ...teams.enemy];
    const findUnit = id => units().find(unit => unit.id === id);
    const activeUnit = () => findUnit(selectedId);
    const activeStrategy = () => strategies[strategyIndex];
    const gambitsFor = (strategy, unit) => {
      const byForm = strategy.gambits[unit.id] ??= {};
      const recommended = unit.entry.gambits;
      const fallback = strategy.fallback && unit.team === "ally" ? fallbackRows(unit.entry) : [];
      return byForm[unit.entry.form || ""] ??= structuredClone(fallback.length ? fallback : recommended);
    };

    function announce(message = "", isError = false, target = notice) {
      target.textContent = message;
      target.classList.toggle("error", isError);
    }

    function updateRun() {
      run.disabled = running || loading > 0 || !teams.ally.length || !teams.enemy.length;
      run.textContent = running ? "正在演练…" : strategies.length === 1 ? "开始单案演练" : "开始同骰运演练";
    }

    function renderTeam(team) {
      const group = select(`[data-tactics-team="${team}"]`);
      const members = teams[team].map(unit => actorCard(unit, renderPortrait, running)).join("");
      group.querySelector("[data-tactics-size]").textContent = `${teams[team].length} / 4`;
      group.querySelector("[data-tactics-picker]").disabled = running || loading > 0 || teams[team].length >= 4;
      const cards = group.querySelector("[data-tactics-members]");
      cards.innerHTML = members || '<p class="quiet">添加至少一名参战角色。</p>';
      window.StudioControls?.enhanceSelects(cards);
      bindPortraits(cards);
    }

    function renderStrategies() {
      strategyTabs.innerHTML = strategies.map((strategy, index) =>
        `<button type="button" role="tab" id="tactics-strategy-${index}" data-tactics-strategy="${index}" aria-controls="${currentPanel.id}"
          aria-selected="${index === strategyIndex}" tabindex="${index === strategyIndex ? 0 : -1}"${strategy.fallback ? ' title="我方基础行动，可直接编辑"' : ""}>${strategy.name}</button>`).join("");
      currentPanel.setAttribute("aria-labelledby", `tactics-strategy-${strategyIndex}`);
      copy.disabled = strategies.length >= 12;
      select("[data-tactics-delete-strategy]").disabled = strategies.length <= 1;
      const undo = select("[data-tactics-undo-strategy]");
      undo.hidden = removedStrategies.length === 0;
      undo.disabled = strategies.length >= 12;
      updateRun();
    }

    function renderPlaybook() {
      const unit = activeUnit();
      unitTabs.innerHTML = units().map(item => `<button type="button" data-tactics-unit="${item.id}" aria-pressed="${item.id === selectedId}">
        <span>${item.team === "ally" ? "我" : "敌"}</span>${escape(item.entry.name)}</button>`).join("");
      const rows = unit ? gambitsFor(activeStrategy(), unit) : [];
      table.innerHTML = unit ? `<div class="tactics-table-head" aria-hidden="true">
          <span>顺位</span><span>行动槽位</span><span>技能</span><span>条件 1</span><span>条件 2</span><span>行操作</span></div>
        <ol class="tactics-rows">${renderRows(unit, rows, conditions)}</ol>
        ${rows.length ? "" : '<p class="quiet tactics-empty-table">还没有战术行。</p>'}
        <div class="tactics-table-actions"><button type="button" data-tactics-add-row${rows.length >= 80 ? " disabled" : ""}>＋ 添加战术行</button>
          <button type="button" data-tactics-reset>↺ 重置推荐策略</button></div>`
        : '<p class="quiet tactics-empty-table">为任意一方添加角色即可编排战术。</p>';
      window.StudioControls?.enhanceSelects(table);
    }

    function renderRoster() {
      const terms = normalized(lookup.value).split(/\s+/u).filter(Boolean);
      const matches = actors.filter(actor => terms.every(term =>
        normalized([actor.name, actor.sourceLabel, actor.initial].filter(Boolean).join(" ")).includes(term)));
      select("[data-tactics-picker-count]").textContent = `找到 ${matches.length} 位角色`;
      roster.innerHTML = matches.map(actor => `<button type="button" class="tactics-choice" data-tactics-choice="${escape(actor.sourceRef)}">
        ${renderPortrait(actor, "tactics-avatar")}<span><strong>${escape(actor.name)}</strong>
        <small>${escape([tierLabel(actor.lifeTier), actor.sourceLabel].filter(Boolean).join(" · "))}</small></span></button>`).join("")
        || '<p class="quiet">没有匹配的参战角色。</p>';
      bindPortraits(roster);
    }

    async function addActor(team, sourceRef, focus) {
      if (loading || teams[team].length >= 4) return;
      loading += 1;
      renderTeam(team);
      updateRun();
      announce("正在读取角色的技能与资源…");
      let unit;
      try {
        const entry = await request("tactics/actor", { params: { sourceRef } });
        const distance = 3 + 2 * teams[team].length;
        unit = { id: `actor-${++nextActorId}`, team, entry, position: (team === "ally" ? -1 : 1) * distance };
        teams[team].push(unit);
        selectedId ||= unit.id;
        announce();
      } catch (error) {
        announce(error.message || "角色资料读取失败。请重新添加。", true);
      } finally {
        loading -= 1;
        renderTeam(team);
        renderPlaybook();
        updateRun();
        if (focus) (select(`[data-tactics-position="${unit?.id}"]`) || select(`[data-tactics-picker="${team}"]`))?.focus({ preventScroll: true });
      }
    }

    async function setForm(unit, chosenForm) {
      if (unit.entry.form === chosenForm || loading) return;
      unit.loading = true;
      loading += 1;
      renderTeam(unit.team);
      updateRun();
      announce("正在切换角色形态…");
      try {
        const entry = await request("tactics/actor", { params: { sourceRef: unit.entry.sourceRef, form: chosenForm } });
        unit.entry = entry;
        announce();
      } catch (error) {
        announce(error.message || "形态切换失败。请重试。", true);
      } finally {
        unit.loading = false;
        loading -= 1;
        renderTeam(unit.team);
        renderPlaybook();
        updateRun();
        select(`[data-tactics-form="${unit.id}"]`)?.focus({ preventScroll: true });
      }
    }

    function switchStrategy(index) {
      strategyIndex = index;
      renderStrategies();
      renderPlaybook();
      select(`[data-tactics-strategy="${index}"]`)?.focus({ preventScroll: true });
    }

    strategyTabs.addEventListener("keydown", event => {
      if (!event.target.matches("[data-tactics-strategy]")) return;
      const offsets = { ArrowLeft: -1, ArrowRight: 1 };
      if (!Object.hasOwn(offsets, event.key) && event.key !== "Home" && event.key !== "End") return;
      event.preventDefault();
      const index = event.key === "Home" ? 0 : event.key === "End" ? strategies.length - 1
        : (strategyIndex + offsets[event.key] + strategies.length) % strategies.length;
      switchStrategy(index);
    });
    lookup.addEventListener("input", renderRoster);
    picker.addEventListener("click", event => {
      const button = event.target.closest("button");
      if (button?.matches("[data-tactics-roster-close]")) picker.close();
      if (button?.matches("[data-tactics-choice]")) {
        picker.close();
        addActor(pickerTeam, button.dataset.tacticsChoice, true);
      }
    });
    form.addEventListener("input", event => {
      if (event.target.matches("[data-tactics-position]")) findUnit(event.target.dataset.tacticsPosition).position = event.target.value;
    });
    form.addEventListener("change", event => {
      const field = event.target;
      if (field.matches("[data-tactics-form]")) {
        const unit = findUnit(field.dataset.tacticsForm);
        if (loading) field.value = unit.entry.form;
        else setForm(unit, field.value);
        return;
      }
      const key = field.dataset.rowField;
      if (!key) return;
      const index = Number(field.closest("[data-tactics-row]").dataset.tacticsRow);
      const unit = activeUnit();
      const row = gambitsFor(activeStrategy(), unit)[index];
      row[key] = key === "enabled" ? field.checked : field.value;
      if (key === "enabled") {
        field.closest("[data-tactics-row]").toggleAttribute("data-disabled", !row.enabled);
      } else if (key === "slot") {
        const candidates = actorSkills(unit, row.slot);
        const picked = candidates.find(skill => skill.simulatable !== false) || candidates[0];
        if (picked) row.skillName = picked.name;
        renderPlaybook();
        const slot = select(`[data-tactics-row="${index}"] [data-row-field="slot"]`);
        (slot?._studioProxyTrigger || slot)?.focus({ preventScroll: true });
      } else if (key === "skillName") {
        const matched = actorSkills(unit, row.slot).find(skill => skill.name === row.skillName);
        field.title = matched ? skillLabel(matched) : row.skillName;
      }
    });
    form.addEventListener("click", event => {
      const button = event.target.closest("button");
      if (!button || button.hasAttribute("data-studio-select") || running) return;
      const action = button.dataset;
      if (action.tacticsPicker) {
        pickerTeam = action.tacticsPicker;
        select("#tactics-roster-title").textContent = `添加${teamLabels[pickerTeam].slice(0, 2)}角色`;
        lookup.value = "";
        renderRoster();
        window.StudioControls?.enhanceSelects(picker);
        picker.showModal();
        lookup.focus();
      } else if (action.tacticsRemove) {
        const { id, team } = findUnit(action.tacticsRemove);
        teams[team] = teams[team].filter(unit => unit.id !== id);
        strategies.forEach(strategy => delete strategy.gambits[id]);
        if (selectedId === id) selectedId = units()[0]?.id || "";
        renderTeam(team);
        renderPlaybook();
        updateRun();
        select(`[data-tactics-picker="${team}"]`)?.focus({ preventScroll: true });
      } else if (action.tacticsCopy !== undefined) {
        const number = nextStrategyNo++;
        strategies.push({ ...structuredClone(activeStrategy()), name: `策略 ${number < 26 ? String.fromCharCode(65 + number) : number + 1}` });
        switchStrategy(strategies.length - 1);
      } else if (action.tacticsDeleteStrategy !== undefined && strategies.length > 1) {
        const index = strategyIndex;
        const [strategy] = strategies.splice(index, 1);
        removedStrategies.push({ index, strategy });
        switchStrategy(Math.min(index, strategies.length - 1));
        announce(`已删除${strategy.name}，可撤销。`);
      } else if (action.tacticsUndoStrategy !== undefined && removedStrategies.length && strategies.length < 12) {
        const { index, strategy } = removedStrategies.pop();
        for (const id of Object.keys(strategy.gambits)) if (!findUnit(id)) delete strategy.gambits[id];
        const restoreAt = Math.min(index, strategies.length);
        strategies.splice(restoreAt, 0, strategy);
        switchStrategy(restoreAt);
        announce(`已恢复${strategy.name}。`);
      } else if (action.tacticsStrategy !== undefined) {
        switchStrategy(Number(action.tacticsStrategy));
      } else if (action.tacticsUnit) {
        selectedId = action.tacticsUnit;
        renderPlaybook();
        select(`[data-tactics-unit="${selectedId}"]`)?.focus({ preventScroll: true });
      } else if (action.tacticsAddRow !== undefined || action.tacticsReset !== undefined || button.closest("[data-tactics-row]")) {
        const unit = activeUnit();
        const strategy = activeStrategy();
        const rows = gambitsFor(strategy, unit);
        const index = Number(button.closest("[data-tactics-row]")?.dataset.tacticsRow);
        let focusTarget;
        if (action.tacticsAddRow !== undefined) {
          rows.push({ id: `custom-${++nextRowId}`, enabled: true, slot: "攻击", skillName: "普攻", condition1: "", condition2: "" });
          focusTarget = `[data-tactics-row="${rows.length - 1}"] [data-row-field="skillName"]`;
        } else if (action.tacticsReset !== undefined) {
          strategy.gambits[unit.id][unit.entry.form || ""] = structuredClone(unit.entry.gambits);
          focusTarget = "[data-tactics-reset]";
        } else if (action.rowMove) {
          const target = index + Number(action.rowMove);
          const row = rows.splice(index, 1)[0];
          rows.splice(target, 0, row);
          focusTarget = `[data-tactics-row="${target}"] [data-row-move="${action.rowMove}"]:not(:disabled)`;
          if (target === 0 || target === rows.length - 1) {
            focusTarget = `[data-tactics-row="${target}"] [data-row-field="enabled"]`;
          }
        } else if (action.rowDelete !== undefined) {
          rows.splice(index, 1);
          focusTarget = rows.length ? `[data-tactics-row="${Math.min(index, rows.length - 1)}"] [data-row-delete]` : "[data-tactics-add-row]";
        }
        renderPlaybook();
        if (focusTarget) {
          const target = select(focusTarget);
          (target?._studioProxyTrigger || target)?.focus({ preventScroll: true });
        }
      }
    });

    form.addEventListener("submit", async event => {
      event.preventDefault();
      if (run.disabled) return;
      const teamName = team => teams[team].map(({ entry }) => entry.name).join("、");
      const defaultTitle = `${teamName("ally")} vs ${teamName("enemy")}`;
      const title = select("[data-tactics-title]").value.trim() || Array.from(defaultTitle).slice(0, 120).join("");
      const games = Number(select("[data-tactics-games]").value);
      const teamPayload = team => teams[team].map(({ id, entry, position }) =>
        ({ id, sourceRef: entry.sourceRef, form: entry.form || undefined, position: Number(position) }));
      const strategyPayload = strategies.map(strategy => ({
        name: strategy.name,
        gambits: Object.fromEntries(units().map(unit => [
          unit.id, gambitsFor(strategy, unit).map((row, index) => ({ ...row, priority: index + 1 })),
        ])),
      }));
      running = true;
      fields.disabled = true;
      form.setAttribute("aria-busy", "true");
      updateRun();
      announce(strategies.length === 1 ? `正在运行 ${games} 局单案演练…` :
        `正在用相同骰序运行 ${games} 局 × ${strategies.length} 组策略…`, false, status);
      try {
        const { viewURL } = await request("tactics/simulate", {
          body: { title, games, teams: { ally: teamPayload("ally"), enemy: teamPayload("enemy") },
            strategies: strategyPayload, singleStrategy: strategies.length === 1, saveToCabinet: true },
        });
        if (!viewURL) throw new Error("战报地址未返回。可到战报展板查看已保存的结果。");
        const report = new URL(viewURL, location.href);
        if (report.searchParams.get("view") !== "report") throw new Error("无法打开本次演练的战报。");
        announce("演练完成，正在打开战报…", false, status);
        location.assign(report.pathname + report.search + report.hash);
      } catch (error) {
        running = false;
        fields.disabled = false;
        form.removeAttribute("aria-busy");
        updateRun();
        announce(error.message || "演练未完成。请重试。", true, status);
      }
    });

    ({ actors, conditions } = await request("tactics/actors"));
    renderStrategies();
    renderPlaybook();
    Object.keys(teams).forEach(renderTeam);
    fields.disabled = false;
    announce(actors.length ? "" : "未找到有可用战斗数据的本机角色。");
    const ref = route.get("sourceRef");
    const secondaryRef = route.get("entryRef");
    const name = normalized(route.get("name"));
    const names = name ? actors.filter(actor => normalized(actor.name) === name) : [];
    const aliases = name ? actors.filter(actor => shortName(actor.name) === shortName(name)) : [];
    const preferred = actors.find(actor => actor.sourceRef === ref) ||
      actors.find(actor => actor.sourceRef === secondaryRef) ||
      (names.length === 1 ? names[0] : aliases.length === 1 ? aliases[0] : null);
    if (preferred) await addActor("ally", preferred.sourceRef);
    else if (ref || name) announce("这张构筑没有可直接入阵的战斗面板。请在我方阵容选择参战角色。", true);
  }

  window.MingdingTactics = Object.freeze({ mount });
})();
