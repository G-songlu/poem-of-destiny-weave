(() => {
  "use strict";
  const ext = window.StudioExtensions;
  const groups = { all: "全部提醒", combat: "战斗协议与面板", scale: "生命层级寿元与位格", mvu: "MVU 变量路径拼写", event: "事件信号与结构" };
  const kinds = { character: "角色", race: "种族", event: "事件", expansion: "扩展" };
  const kindToCategory = { character: "角色", event: "事件", expansion: "扩展", race: "扩展" };
  const categoryToKind = { "角色": "character", "事件": "event", "扩展": "expansion" };
  const defaultTagSpec = {
    categories: ["扩展", "角色", "事件"],
    cover_tags_limit: 5,
    preset_tag_groups: [
      { group: "扩展方向", tags: ["规则", "内容"] },
      { group: "种族", tags: ["人类", "精灵/半精灵", "兽族", "翼民", "龙裔/龙姬", "人鱼", "血族", "妖精", "人造人/人偶", "构装体", "不死生物", "魔物", "异域生物", "神明", "英灵/诗灵"] },
      { group: "身份", tags: ["冒险者", "战士", "骑士", "法师", "牧师/神官", "圣女", "修女", "炼金术士", "猎魔人", "佣兵", "猎人/游侠", "刺客/杀手", "盗贼", "商人", "工匠", "学者/研究员", "学生/学徒", "教师", "女仆", "贵族", "王族", "领主", "勇者", "旅行者", "侦探", "吟游诗人", "人妻", "老板娘"] },
      { group: "个性", tags: ["大姐姐", "妈妈系", "妹妹系", "大小姐", "傲娇", "三无", "病娇", "腹黑", "天然呆", "元气", "温柔", "冷淡", "毒舌", "雌小鬼", "疯批", "笨蛋", "成熟", "cbz", "hnh"] },
      { group: "外貌特征", tags: ["1011", "少女", "熟女", "巨乳", "贫乳", "肌肉", "男娘", "TS/性转", "白发红瞳"] },
      { group: "组织", tags: ["冒险者公会", "魔法协会", "炼金公会", "锻造协会", "金狮商会", "苍棘之塔", "阴影势力", "雾晶学院", "凛冬学院", "教会/神殿"] },
      { group: "势力", tags: ["帝国", "兽盟", "翼民圣国", "精灵王庭", "王国", "诺斯加德", "法环", "萨赫拉", "瓦伦蒂亚"] },
    ],
  };
  const types = { blank:"空白自定义扩展", region_worldview:"地域扩展", faction:"势力", wonder:"奇观", race_pack:"种族包", gameplay_system:"道途与机制子系统" };
  const sections = {
    overview:"总览", enable_replace:"总览", system_overview:"总览", era_chronicle:"总览",
    geography:"地理", territory_block:"地理", city_settlement:"地理", affected_regions:"地理",
    politics:"势力", organization:"势力", festivals:"势力", faction_override:"势力",
    core_rules:"机制", facilities_progression:"机制", mvu_update:"机制",
    race:"种族", companion_character_hook:"角色", legacy_heroes_rumors:"角色",
    companion_event_hook:"事件", entry_trigger:"事件",
  };
  const splitKeys = value => (Array.isArray(value) ? value : String(value || "").split(/[,，、;；\r\n]+/u))
    .map(s => String(s || "").trim()).filter(Boolean);
  const joinTargets = value => splitKeys(value).join("、");
  const normalizePackType = value => (value === "region_realm" ? "region_worldview" : Object.hasOwn(types, value) ? value : "blank");
  function pinnedRole(row) {
    const comment = String(row?.comment || "").trim();
    const order = Number(row?.order);
    if (/[\[［]mvu_update[\]］]/iu.test(comment) || order === 99998 || order === 99994) return "mvu_update";
    if (order === 114514 || /(?:[\]］]入口触发器|配套事件入口)(?:（[^）]*）|\([^)]*\))?\s*$/u.test(comment)) return "entry_trigger";
    if (/(?:[\]］])启用替换(?:（[^）]*）|\([^)]*\))?\s*$/u.test(comment)) return "enable_replace";
    return "";
  }
  function reorderEntries(entries) {
    const controls = [], normals = [], mvus = [], triggers = [];
    for (const row of entries) {
      const role = pinnedRole(row);
      if (role === "enable_replace") controls.push(row);
      else if (role === "mvu_update") mvus.push(row);
      else if (role === "entry_trigger") triggers.push(row);
      else normals.push(row);
    }
    const normalOrders = normals
      .map(r => Number(r.order))
      .filter(n => Number.isFinite(n) && n !== 99998 && n !== 99994 && n !== 114514)
      .sort((a, b) => a - b);
    const controlMax = controls.reduce((m, r) => Math.max(m, Number.isFinite(Number(r.order)) ? Number(r.order) : 1), 0);
    let prevOrder = null;
    normals.forEach((row, idx) => {
      const base = normalOrders[idx] ?? (prevOrder !== null ? prevOrder + 1 : Math.max(100, controlMax + 1));
      let next = prevOrder !== null ? Math.max(base, prevOrder + 1) : base;
      if (next === 99998 || next === 99994 || next === 114514) next += 1;
      row.order = next;
      prevOrder = next;
    });
    mvus.forEach(row => { row.order = 99998; });
    triggers.forEach(row => { row.order = 114514; });
    const ordered = [...controls, ...normals, ...mvus, ...triggers];
    ordered.forEach((row, idx) => { row.displayIndex = idx; });
    entries.splice(0, entries.length, ...ordered);
    return entries;
  }
  const e = value => window.StudioExtensions.getContext().esc(value);
  const icon = (name, size = 17) => window.StudioIcons.icon(name, size);
  const api = (path, body, params) => window.StudioExtensions.getContext().request("wo27/" + path, { body, params });
  function stripWsPrefix(text) {
    let cleaned = String(text || "").trim();
    if (!cleaned) return "";
    cleaned = cleaned.replace(/^(?:\s*[\[［]\s*WS\s*[\]］]\s*)+/iu, "").trim();
    while (true) {
      const next = cleaned
        .replace(/^(\s*[\[［]\s*DLC\s*[\]］]\s*(?:[\[［][^\]］\r\n]+[\]］]\s*){1,2})(?:[\[［]\s*WS\s*[\]］]\s*)+/iu, "$1")
        .trim();
      if (next === cleaned) break;
      cleaned = next;
    }
    return cleaned.replace(/^(?:\s*[\[［]\s*WS\s*[\]］]\s*)+/iu, "").trim();
  }
  function sanitizeRuleTitle(rawTitle) {
    let t = pretty(String(rawTitle || ""));
    t = t.replace(/\[[A-Z]{1,8}(?:-[A-Z0-9_]+)+\]\s*/g, "");
    t = t.replace(/\b[A-Z]{1,8}(?:-[A-Z0-9_]+){2,}\b/g, "协议核对");
    return t.trim() || "协议核对";
  }
  function workshopHeader(tab) {
    return StudioControls.pageBanner({title:"工坊工具",subtitle:"按需核对工坊更新、体检全库条目、透视触发预算或整理投稿材料。"}) +
      `<nav class="studio-subnav ws-workshop-subnav" aria-label="工坊工具分区">${StudioControls.workshopTools.map(({key, name, glyph, href}) =>
        `<a class="studio-action" href="${e(href)}"${key==="lorebook"?" data-ls-nav":""}${key===tab?' aria-current="page"':""}>${icon(glyph)}${e(name)}</a>`).join("")}</nav>`;
  }
  function sectionHeader(title, items, current) {
    const list = Array.isArray(items) ? items : [];
    const nav = list.length > 1
      ? `<nav class="studio-subnav" aria-label="${e(title)}分区">${list.map(([key,label,href,symbol]) =>
        `<a class="studio-action" href="${e(href)}"${key===current?' aria-current="page"':""}>${icon(symbol)}${e(label)}</a>`).join("")}</nav>`
      : "";
    return StudioControls.pageBanner({title}) + nav;
  }
  function expansionHeader() {
    return StudioControls.pageBanner({title:"扩展工坊"});
  }
  const action = (key, label, symbol, primary = false, attrs = "") => `<button type="button" class="studio-action${primary ? " ws-primary" : ""}" data-ws-action="${key}" ${attrs}>${icon(symbol)}${e(label)}</button>`;
  const heading = (title, symbol, subtitle = "") => `<div class="ws-heading">${icon(symbol, 23)}<div><h2>${e(title)}</h2>${subtitle ? `<p>${e(subtitle)}</p>` : ""}</div></div>`;
  const field = (label, html, wide = false) => `<label class="ws-field${wide ? " ws-wide" : ""}"><span>${e(label)}</span>${html}</label>`;
  const input = (name, val = "", example = "") => `<input name="${name}" value="${e(val)}" placeholder="${e(example)}">`;
  const area = (name, val = "", rows = 4, hint = "") => `<textarea name="${name}" rows="${rows}" placeholder="${e(hint)}">${e(val)}</textarea>`;
  const options = (choices, current) => Object.entries(choices).map(([key, label]) =>
    `<option value="${e(key)}"${key === current ? " selected" : ""}>${e(label)}</option>`).join("");
  const select = (name, choices, current) => `<select name="${name}">${options(choices, current)}</select>`;
  const note = (message, level = "") => `<p class="ws-status" role="status" data-level="${e(level)}">${e(message)}</p>`;
  const pretty = text => StudioControls.sourceText(text).replace(/静态解析/g,"条目检查")
    .replace(/命名空间/g,"变量分组").replace(/占位符/g,"待填内容").replace(/元数据/g,"附带记录").replace(/脱敏/g,"清理本地信息")
    .replace(/隐性碰撞/g,"可能重复或互相覆盖的条目");
  function changeGroup(pack, previous, next) {
    if (previous === next) return;
    if (next && pack.groups.includes(next)) throw new Error("已经有同名分组，请换一个名称。");
    if (!previous) { pack.groups.push(next); return; }
    const index = pack.groups.indexOf(previous);
    if (index < 0) throw new Error("找不到要修改的分组。");
    if (next) pack.groups[index] = next;
    else pack.groups.splice(index,1);
    for (const [uid,group] of Object.entries(pack.entryGroups)) {
      if (group !== previous) continue;
      if (next) pack.entryGroups[uid] = next;
      else delete pack.entryGroups[uid];
    }
  }
  window.MingdingWorkshop = {header: workshopHeader, expansionHeader, pretty, changeGroup, pinnedRole, reorderEntries};
  function stats(counts, labels = ["需修改", "需留意", "已通过"]) {
    return `<div class="ws-stats">${["red","yellow","green"].map((level,i) =>
      `<div class="ws-stat" data-level="${level}"><strong>${e(counts[level] ?? 0)}</strong><span>${labels[i]}</span></div>`).join("")}</div>`;
  }
  function auditBatchStats(summary) {
    const items = [
      ["red", "越界", summary?.red ?? 0],
      ["yellow", "提醒", summary?.yellow ?? 0],
      ["exempted", "豁免", summary?.exempted ?? 0],
      ["green", "通过", summary?.green ?? 0],
    ];
    return `<div class="ws-stats" style="grid-template-columns:repeat(auto-fit,minmax(6.5rem,1fr))">${items.map(([level, label, count]) =>
      `<div class="ws-stat" data-level="${e(level)}"><strong>${e(count)}</strong><span>${e(label)}</span></div>`).join("")}</div>`;
  }
  function countExemptedFindings(report) {
    const fromFindings = (report?.findings || []).filter(f => f?.level === "exempted" || f?.exception).length;
    return Math.max(Number(report?.summary?.exempted ?? 0), Number(report?.combat_summary?.exempted ?? 0), fromFindings);
  }
  function findingGroup(f) {
    if (f.category === "combat") return "combat";
    if (f.category === "narrative_scale") return "scale";
    if (f.category === "event" || f.path==="事件" || /事件[./。]|事件信号|MVU-EVENT-|uid=(?:540|554)\b/.test([f.path, f.rule_id, f.source_ref, f.title].join(" "))) return "event";
    return "mvu";
  }
  function finding(f) {
    const isExempted = f.level === "exempted" || Boolean(f.exception);
    const level = isExempted ? "exempted" : (f.level || "yellow");
    const badge = isExempted ? `<span class="ws-chip" data-level="exempted">豁免</span> ` : "";
    const excNote = isExempted ? String(f.displayExceptionNote || f.exceptionNote || "").trim() : "";
    return `<article class="ws-finding" data-level="${e(level)}"><h3>${badge}${e(sanitizeRuleTitle(f.title))}</h3>
      <span class="ws-source">${e(pretty(f.source_ref))}${f.line ? " · 第 " + e(f.line) + " 行" : ""}</span>
      ${f.evidence ? `<blockquote>${e(pretty(f.evidence))}</blockquote>` : ""}<p>${e(pretty(f.reason))}</p>
      ${excNote && !String(f.reason || "").includes(excNote) ? `<p class="ws-muted">豁免说明：${e(pretty(excNote))}</p>` : ""}
      ${f.hint ? `<p><b>修改建议</b>　${e(pretty(f.hint))}</p>` : ""}
      ${f.suggestion && f.suggestion !== f.hint ? `<code>${e(pretty(f.suggestion))}</code>` : ""}</article>`;
  }
  function reportBody(report, filter = "all") {
    const rows = (report.findings || []).filter(f => filter === "all" || findingGroup(f) === filter);
    const scale = report.scale_reference;
    return `${scale ? `<p class="ws-muted">${e(scale.tier_name.replace("_"," · "))} · 非长生种寿元参考：${e(scale.lifespan_bonus)} · ${e(scale.social_anchor)}</p>` : ""}
      ${rows.map(finding).join("") || note(filter === "all" ? "这一条没有发现需要修改的问题。" : "这一类没有提醒。","green")}`;
  }
  function ejsResult(v) {
    if(!v)return "";
    const warnings=v.warnings || [], errors=v.errors || [];
    const level=errors.length ? "red" : warnings.length ? "yellow" : "green";
    const verdict=errors.length ? `${errors.length} 处写法需要修正。` : warnings.length ? `语法通过，另有 ${warnings.length} 项需要留意。` : "EJS 写法通过。";
    return note(`已检查 ${v.checked_count} 条，${verdict}`,level) + [...errors,...warnings].map(row=>
      `<details class="ws-detail"><summary>${e(row.comment)}</summary><p>${e(pretty(row.detail))}</p></details>`).join("");
  }
  const checkAdvice = {
    "SUB-META-NAME-MISSING":"请填写作品名称。",
    "SUB-META-ORIGIN-MISSING":"请选择完全原创或二创 / 改编。改编作品还需填写原作与出处。",
    "SUB-META-AUTHOR-MISSING":"请补充作者署名。",
    "SUB-META-VERSION-MISSING":"请填写扩展包版本号，方便读者区分新旧版本。",
    "SUB-CAT-INVALID":"请在「扩展 / 角色 / 事件」中选择作品分类（不含系统核心）。",
    "SUB-TAG-PRESET-INVALID":"预设标签仅支持官方 7 组词表，其他补充标签请移到自定义标签。",
    "SUB-COVER-TAGS-LIMIT":"封面展示标签最多只能选 5 个，请精简后再保存。",
    "SUB-TAG-EMPTY":"可点开「02 分类与标签」的微调内容勾选标签，或让助手补齐。",
    "SUB-RACE-OVERVIEW-MISSING":"填写寿命、特质等设定，或直接贴入官方世界书《种族概览》原文。",
    "SUB-KEY-GENERIC":"可添加城邦、地域等次触发关键词，或换成更具体的专有名词。",
    "SUB-INIT-SKILLCOUNT":"保留旧档已有的技能，只补上缺少的内容。",
    "SUB-INIT-EMPTY-BAG":"只添加缺少的物品，保留玩家背包里已有的内容。",
    "SUB-INIT-UNSAFE-OVERWRITE":"添加首次写入的记录，再次触发时只补上缺少的内容。",
    "SUB-INIT-UNSAFE-STARTUP":"把首次触发放在开局填数据之后，或补上对应的地点与开启条件。",
    "SUB-INIT-UNGATED-EVENT":"可改用关键词触发，或在事件真正发生时才读取正文。",
  };
  function modal(root, title, contents) {
    const dialog = document.createElement("dialog");
    dialog.className = "studio-glass-dialog ws-dialog";
    dialog.setAttribute("aria-label", title);
    dialog.innerHTML = `<div class="ws-dialog-head"><h2>${e(title)}</h2><button type="button" class="studio-action" data-close>关闭</button></div>
      <div class="ws-dialog-body">${contents}</div>`;
    root.append(dialog);
    dialog.querySelector("[data-close]").onclick = () => dialog.close();
    dialog.addEventListener("close", () => dialog.remove(), { once: true });
    dialog.showModal();
    StudioControls.enhanceSelects(dialog);
    return dialog;
  }
  function confirmChoice(root,title,description,confirmLabel) {
    const dialog=modal(root,title,`<p>${e(description)}</p><div class="ws-actions"><button type="button" class="studio-action" data-cancel>取消</button>
      <button type="button" class="studio-action ws-primary" data-confirm>${e(confirmLabel)}</button></div>`);
    dialog.querySelector("[data-cancel]").onclick=()=>dialog.close();
    dialog.querySelector("[data-confirm]").onclick=()=>dialog.close("confirm");
    return new Promise(resolve=>dialog.addEventListener("close",()=>resolve(dialog.returnValue==="confirm"),{once:true}));
  }
  async function download(path, body, fallbackName) {
    const response = await fetch("/api/studio/wo27/" + path, {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify(body)});
    if (!response.ok) throw new Error((await response.json()).error || "文件生成失败，请重试。");
    const match = /filename\*=UTF-8''([^;]+)/i.exec(response.headers.get("Content-Disposition") || "");
    const anchor = document.createElement("a");
    anchor.download = match ? decodeURIComponent(match[1]) : fallbackName;
    anchor.href = URL.createObjectURL(await response.blob());
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(anchor.href), 10000);
  }

  const EXPANSION_ORIGIN_FILTERS = [
    ["all", "全部"],
    ["local_original", "原创"],
    ["workshop_dlc", "工坊"],
    ["official_embedded", "官方"],
  ];

  const EXPANSION_ORIGIN_BADGE = {
    local_original: "原创",
    workshop_dlc: "工坊",
    official_embedded: "官方",
  };

  function normalizeExpansionOrigin(rawOrigin) {
    const key = String(rawOrigin || "").trim();
    if (key === "local_original") return "local_original";
    if (key === "official_embedded") return "official_embedded";
    return "workshop_dlc";
  }

  async function workshopApi(path, params = null) {
    const url = new URL("/api/studio/workshop/" + String(path || "").replace(/^\/+/, ""), window.location.origin);
    if (params && typeof params === "object") {
      for (const [k, v] of Object.entries(params)) {
        if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
      }
    }
    const res = await fetch(url.toString());
    const data = await res.json();
    if (!res.ok) throw new Error(pretty(data?.error || `请求失败（${res.status}）`));
    return data;
  }

  function formatShortDate(raw) {
    if (!raw) return "";
    const d = new Date(raw);
    if (Number.isNaN(d.getTime())) return "";
    try {
      return new Intl.DateTimeFormat("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }).format(d);
    } catch {
      return "";
    }
  }

  function summarizeHealthPill(rawHealth) {
    if (window.ExpansionSheet?.buildHealthSummary) {
      return window.ExpansionSheet.buildHealthSummary(rawHealth);
    }
    if (!rawHealth || typeof rawHealth !== "object") return null;
    const red = Number(rawHealth.redCount ?? rawHealth.errorCount ?? 0) || 0;
    const yellow = Number(rawHealth.yellowCount ?? rawHealth.warningCount ?? 0) || 0;
    const total = Number(rawHealth.total ?? (red + yellow)) || 0;
    const levelRaw = String(rawHealth.level || "").toLowerCase();
    if (!total || levelRaw === "green" || levelRaw === "ok") return null;
    const level = red > 0 || levelRaw === "red" ? "red" : "yellow";
    const label = red > 0 && yellow > 0 ? `越界 ${red} · 提醒 ${yellow}` : red > 0 ? `越界 ${red}` : `提醒 ${yellow || total}`;
    return { level, label, total };
  }

  function countInstalledLamps(pack) {
    const entries = Array.isArray(pack?.entries) ? pack.entries : [];
    const blue = Number.isFinite(Number(pack?.constantCount))
      ? Number(pack.constantCount)
      : entries.filter(r => r?.constant === true || r?.strategy === "constant").length;
    const total = Number.isFinite(Number(pack?.entryCount)) ? Number(pack.entryCount) : entries.length;
    const green = Number.isFinite(Number(pack?.keywordCount)) ? Number(pack.keywordCount) : Math.max(0, total - blue);
    return { total, blue, green };
  }

  let expansionDirCleanup = null;

  async function mountExpansionDirectory(main, ctx) {
    StudioPage.title("扩展工坊");
    expansionDirCleanup?.();
    const controller = new AbortController();
    const { signal } = controller;
    expansionDirCleanup = () => controller.abort();

    const routeParams = ctx?.route || new URLSearchParams(window.location.search);
    const focusMode = window.CodexFocusFrame?.isFocusMode?.(routeParams)
      || String(routeParams.get("mode") || "").toLowerCase() === "focus";

    // 若聚焦模式直达单个扩展包，直接进 CodexFocusFrame，绝不先画大横幅
    const directDraftId = routeParams.get("draft") || routeParams.get("expansion") || "";
    const directPackId = routeParams.get("packId") || "";
    const directTab = routeParams.get("tab") || "entries";
    const directUid = routeParams.get("uid") || null;

    if (focusMode && (directDraftId || directPackId) && window.ExpansionSheet?.mountExpansionInFocusFrame) {
      window.ExpansionSheet.mountExpansionInFocusFrame({
        kind: directDraftId ? "draft" : "installed",
        id: directDraftId,
        packId: directPackId,
        tab: directTab,
        uid: directUid,
      }, { host: main });
      return;
    }

    const dirState = {
      drafts: [],
      installed: [],
      search: "",
      originFilter: "all",
      editingExpanded: true,
      installedExpanded: true,
      loading: true,
      error: "",
    };

    function renderDraftCard(d) {
      const typeLabel = types[normalizePackType(d.type)] || "扩展包";
      const total = Number(d.entryCount ?? 0);
      const blue = Number(d.constantCount ?? 0);
      const green = Number.isFinite(Number(d.keywordCount)) ? Number(d.keywordCount) : Math.max(0, total - blue);
      const health = summarizeHealthPill(d.healthSummary || d.health_summary);
      const subtitleText = String(d.summary || d.lastChangeSummary?.summary || "").trim();
      const updated = formatShortDate(d.updatedAt || d.updated_at);
      const linkedCount = Number(d.linkedCount ?? 0);

      return `<button type="button" class="exp-dir-card exp-dir-card--draft" data-open-draft="${e(d.id)}" aria-haspopup="dialog">
        <div class="exp-dir-card-top">
          <span class="exp-dir-origin is-draft">${e(typeLabel)}${d.region_name ? ` · ${e(d.region_name)}` : ""}</span>
          <div class="exp-dir-top-right">
            <span class="exp-dir-rev">修订 #${e(d.revision || 1)}</span>
            ${health ? `<span class="exp-dir-health" data-level="${e(health.level)}">${e(health.label)}</span>` : ""}
          </div>
        </div>
        <strong class="exp-dir-card-title">${e(d.name || "未命名扩展包")}</strong>
        ${subtitleText ? `<p class="exp-dir-card-summary">${e(pretty(subtitleText))}</p>` : ""}
        <div class="exp-dir-card-foot">
          <span class="exp-dir-stat-count">${total} 条</span>
          <span class="exp-dir-lamps" title="常驻触发 ${blue} 条 · 关键词触发 ${green} 条">
            <span><i class="exp-dir-dot is-blue"></i>${blue}</span>
            <span><i class="exp-dir-dot is-green"></i>${green}</span>
          </span>
          ${linkedCount > 0 ? `<span class="exp-dir-meta-chip">挂载 ${linkedCount}</span>` : ""}
          ${updated ? `<span class="exp-dir-time">${e(updated)}</span>` : ""}
        </div>
      </button>`;
    }

    function renderInstalledCard(p) {
      const originKind = normalizeExpansionOrigin(p.originKind);
      const originText = EXPANSION_ORIGIN_BADGE[originKind] || "工坊";
      const lamps = countInstalledLamps(p);
      const health = summarizeHealthPill(p.healthSummary || p.health_summary);
      const booksText = Array.isArray(p.books) && p.books.length ? p.books[0] : "";
      const relParts = [];
      if (Number(p.relatedCharacterCount) > 0) relParts.push(`${p.relatedCharacterCount} 角色`);
      if (Number(p.relatedEventCount) > 0) relParts.push(`${p.relatedEventCount} 事件`);

      return `<button type="button" class="exp-dir-card exp-dir-card--installed" data-open-installed="${e(p.packId)}" data-origin-kind="${e(originKind)}" aria-haspopup="dialog">
        <div class="exp-dir-card-top">
          <span class="exp-dir-origin is-${e(originKind)}">${e(originText)}</span>
          <div class="exp-dir-top-right">
            ${p.disabledCount > 0 && p.enabledCount === 0 ? `<span class="exp-dir-status-muted">全停用</span>` : ""}
            ${health ? `<span class="exp-dir-health" data-level="${e(health.level)}">${e(health.label)}</span>` : ""}
          </div>
        </div>
        <strong class="exp-dir-card-title">${e(p.title || "未命名现装扩展")}</strong>
        ${booksText ? `<p class="exp-dir-card-book">${e(booksText)}${p.books.length > 1 ? ` 等 ${p.books.length} 书` : ""}</p>` : ""}
        <div class="exp-dir-card-foot">
          <span class="exp-dir-stat-count">${lamps.total} 条</span>
          <span class="exp-dir-lamps" title="常驻触发 ${lamps.blue} 条 · 关键词触发 ${lamps.green} 条">
            <span><i class="exp-dir-dot is-blue"></i>${lamps.blue}</span>
            <span><i class="exp-dir-dot is-green"></i>${lamps.green}</span>
          </span>
          ${relParts.length ? `<span class="exp-dir-meta-chip">${e(relParts.join(" · "))}</span>` : ""}
        </div>
      </button>`;
    }

    function matchesSearch(haystack, terms) {
      if (!terms.length) return true;
      const norm = haystack.normalize("NFKC").toLocaleLowerCase("zh-CN");
      return terms.every(t => norm.includes(t));
    }

    function paintSections() {
      const root = main.querySelector(".exp-directory");
      if (!root) return;
      const rawQuery = dirState.search.normalize("NFKC").toLocaleLowerCase("zh-CN").trim();
      const terms = rawQuery ? rawQuery.split(/\s+/u).filter(Boolean) : [];

      const filteredDrafts = dirState.drafts.filter(d => {
        const blob = [d.name, types[normalizePackType(d.type)], d.region_name, d.summary, d.lastChangeSummary?.summary].filter(Boolean).join(" ");
        return matchesSearch(blob, terms);
      });

      const filteredInstalled = dirState.installed.filter(p => {
        const normalizedOrigin = normalizeExpansionOrigin(p.originKind);
        if (dirState.originFilter !== "all" && normalizedOrigin !== dirState.originFilter) return false;
        const entryTitles = (p.entries || []).map(row => row.title || row.comment || "").slice(0, 20);
        const blob = [p.title, EXPANSION_ORIGIN_BADGE[normalizedOrigin], p.originLabel, ...(p.books || []), ...entryTitles].filter(Boolean).join(" ");
        return matchesSearch(blob, terms);
      });

      const editingCountEl = root.querySelector("[data-exp-editing-count]");
      const editingBody = root.querySelector("[data-exp-editing-body]");
      const installedCountEl = root.querySelector("[data-exp-installed-count]");
      const installedBody = root.querySelector("[data-exp-installed-body]");
      const errSlot = root.querySelector("[data-exp-dir-error]");

      if (errSlot) {
        errSlot.innerHTML = dirState.error ? note(dirState.error, "red") : "";
      }

      if (editingCountEl) editingCountEl.textContent = String(filteredDrafts.length);
      if (editingBody) {
        if (dirState.loading) {
          editingBody.innerHTML = `<p class="quiet gallery-empty">正在读取本地编辑中扩展包…</p>`;
        } else if (filteredDrafts.length) {
          editingBody.innerHTML = `<div class="exp-dir-grid">${filteredDrafts.map(renderDraftCard).join("")}</div>`;
        } else if (terms.length) {
          editingBody.innerHTML = `<p class="quiet gallery-empty">没有匹配的编辑中扩展包。</p>`;
        } else {
          editingBody.innerHTML = `<p class="quiet gallery-empty exp-dir-empty-note">当前还没有本地编辑中扩展包，点击上方「新建扩展包」即可起草，或在自由聊天中让助手起草地域、势力与玩法世界书后自动落盘。</p>`;
        }
      }

      if (installedCountEl) installedCountEl.textContent = String(filteredInstalled.length);
      if (installedBody) {
        if (dirState.loading) {
          installedBody.innerHTML = `<p class="quiet gallery-empty">正在扫描酒馆现装扩展…</p>`;
        } else if (filteredInstalled.length) {
          installedBody.innerHTML = `<div class="exp-dir-grid">${filteredInstalled.map(renderInstalledCard).join("")}</div>`;
        } else {
          installedBody.innerHTML = `<p class="quiet gallery-empty">${terms.length || dirState.originFilter !== "all" ? "当前筛选条件下没有匹配的酒馆现装扩展。" : "酒馆当前未扫描到现装世界书扩展包。"}</p>`;
        }
      }

      for (const btn of root.querySelectorAll("[data-exp-origin-filter]")) {
        btn.setAttribute("aria-pressed", String(btn.dataset.expOriginFilter === dirState.originFilter));
      }
    }

    function renderShell() {
      main.innerHTML = `<section class="ws-suite exp-directory" data-expansion-directory aria-label="扩展工坊">
        ${expansionHeader()}
        <div class="character-directory-controls exp-directory-controls">
          <div class="character-directory-tools">
            <label class="character-directory-search" for="expansions-search">
              <span>查找扩展</span>
              <input id="expansions-search" type="search" value="${e(dirState.search)}" placeholder="搜索扩展名、类型、地域或来源世界书" autocomplete="off">
            </label>
            <button type="button" class="studio-action" data-exp-new>${icon("plus", 16)}<span>新建扩展包</span></button>
          </div>
        </div>
        <div data-exp-dir-error aria-live="polite"></div>

        <section class="gallery-section exp-dir-section" data-gallery-section="expansions-editing">
          <header class="gallery-section-heading">
            <h2 id="exp-editing-title">
              <button type="button" data-gallery-toggle="section" data-exp-toggle="editing" aria-controls="exp-editing-content" aria-expanded="${String(dirState.editingExpanded)}">
                <span class="gallery-chevron" aria-hidden="true"></span>${icon("dossier", 18)}<span>编辑中扩展包</span>
                <span class="gallery-section-count" data-exp-editing-count aria-live="polite">0</span>
              </button>
            </h2>
          </header>
          <div id="exp-editing-content" class="gallery-section-content" data-expanded="${String(dirState.editingExpanded)}">
            <div data-exp-editing-body></div>
          </div>
        </section>

        <section class="gallery-section exp-dir-section" data-gallery-section="expansions-installed">
          <header class="gallery-section-heading">
            <h2 id="exp-installed-title">
              <button type="button" data-gallery-toggle="section" data-exp-toggle="installed" aria-controls="exp-installed-content" aria-expanded="${String(dirState.installedExpanded)}">
                <span class="gallery-chevron" aria-hidden="true"></span>${icon("tavern", 18)}<span>酒馆现装扩展</span>
                <span class="gallery-section-count" data-exp-installed-count aria-live="polite">0</span>
              </button>
            </h2>
            <div class="gallery-section-actions">
              <div class="character-directory-filters gallery-origin-filters exp-origin-filters" role="group" aria-label="按扩展出处筛选">
                ${EXPANSION_ORIGIN_FILTERS.map(([val, label]) =>
                  `<button type="button" data-exp-origin-filter="${e(val)}" aria-pressed="${String(val === dirState.originFilter)}">${e(label)}</button>`
                ).join("")}
              </div>
            </div>
          </header>
          <div id="exp-installed-content" class="gallery-section-content" data-expanded="${String(dirState.installedExpanded)}">
            <div data-exp-installed-body></div>
          </div>
        </section>
      </section>`;
      paintSections();
    }

    async function loadDirectoryData() {
      try {
        const [draftsRes, installedRes] = await Promise.all([
          workshopApi("expansion/drafts"),
          workshopApi("expansion/installed", { includeOfficialEmbedded: "true" }),
        ]);
        if (signal.aborted) return;
        dirState.drafts = Array.isArray(draftsRes?.drafts) ? draftsRes.drafts : [];
        dirState.installed = Array.isArray(installedRes?.packs) ? installedRes.packs : [];
        dirState.error = "";
      } catch (err) {
        if (signal.aborted) return;
        dirState.error = pretty(err.message);
      } finally {
        dirState.loading = false;
        if (!signal.aborted) paintSections();
      }
    }

    renderShell();

    const searchEl = main.querySelector("#expansions-search");
    searchEl?.addEventListener("input", () => {
      dirState.search = searchEl.value;
      paintSections();
    }, { signal });

    main.addEventListener("click", async ev => {
      const originBtn = ev.target.closest("[data-exp-origin-filter]");
      if (originBtn) {
        dirState.originFilter = originBtn.dataset.expOriginFilter || "all";
        paintSections();
        return;
      }

      const toggleBtn = ev.target.closest("[data-exp-toggle]");
      if (toggleBtn) {
        const key = toggleBtn.dataset.expToggle;
        const expanded = toggleBtn.getAttribute("aria-expanded") !== "true";
        if (key === "editing") dirState.editingExpanded = expanded;
        else dirState.installedExpanded = expanded;
        toggleBtn.setAttribute("aria-expanded", String(expanded));
        const box = main.querySelector(`#exp-${key}-content`);
        if (box) {
          box.dataset.expanded = String(expanded);
          box.inert = !expanded;
        }
        return;
      }

      if (ev.target.closest("[data-exp-new]")) {
        window.ExpansionSheet?.createNewDraftModal?.(async saved => {
          await loadDirectoryData();
          if (saved?.id) {
            window.ExpansionSheet.openExpansionInSheet({ kind: "draft", id: saved.id }, { onChanged: loadDirectoryData });
          }
        });
        return;
      }

      const draftCard = ev.target.closest("[data-open-draft]");
      if (draftCard) {
        const id = draftCard.dataset.openDraft;
        window.ExpansionSheet?.openExpansionInSheet?.({ kind: "draft", id }, { onChanged: loadDirectoryData });
        return;
      }

      const instCard = ev.target.closest("[data-open-installed]");
      if (instCard) {
        const packId = instCard.dataset.openInstalled;
        window.ExpansionSheet?.openExpansionInSheet?.({ kind: "installed", packId }, { onChanged: loadDirectoryData });
      }
    }, { signal });

    const watcher = window.StudioSync?.watch?.({
      scopes: ["expansions"],
      isDirty: () => Boolean(window.CodexSheet?.isDirty?.()),
      onRefresh: async ({ canCommit }) => {
        if (signal.aborted) return false;
        await loadDirectoryData();
        if (!canCommit()) return false;
        if (window.CodexSheet?.isOpen?.()) {
          window.CodexSheet.refreshCurrent();
        }
      },
    });
    if (watcher?.ready) await watcher.ready;

    await loadDirectoryData();

    // 支持深链直达宽小窗（?view=expansions&draft=<id> / ?view=expansions&packId=<id>）
    if (!signal.aborted && (directDraftId || directPackId) && window.ExpansionSheet?.openExpansionInSheet) {
      window.ExpansionSheet.openExpansionInSheet({
        kind: directDraftId ? "draft" : "installed",
        id: directDraftId,
        packId: directPackId,
        tab: directTab,
        uid: directUid,
      }, { onChanged: loadDirectoryData });
    }
  }

  async function mount(main, ctx) {
    const oldSuite = ctx.route.get("view") === "workshop-suite";
    const requested = ctx.route.get("tab");
    const tab = ctx.route.get("view")==="expansions" || (oldSuite && requested==="expansion") ? "expansion"
      : ["updates","guardrail","submission"].includes(requested) ? requested : oldSuite ? "guardrail" : "updates";
    if (tab==="updates") return renderWorkshopUpdates();
    if (tab==="expansion") return mountExpansionDirectory(main, ctx);
    let catalog = { installed: [], dossiers: [] };
    let baseline;
    let catalogError = "";
    const audit = { mode:"single", pick:"", scope:"dossiers", draft:"", filter:"all", levelFilter:"all", result:null };
    const emptyPack = () => ({type:"blank",name:"",region_name:"",summary:"",disable_targets:"",replace_targets:"",
      entries:[],groups:[],entryGroups:{},scan:null,verification:null});
    const hydratePack = raw => {
      const merged = {...emptyPack(), ...(raw || {})};
      merged.type = normalizePackType(merged.type);
      merged.disable_targets = joinTargets(merged.disable_targets);
      merged.replace_targets = joinTargets(merged.replace_targets);
      return merged;
    };
    let pack = emptyPack(), drafts = [], draftPick = "", dirty = false, targetsOpen = false, skeletonOpen = false;
    let tagSpec = structuredClone(defaultTagSpec);
    const makeEmptyPost = (kind = "character") => ({
      kind, category: kindToCategory[kind] || "角色", pick: "", title: "", content: "", author: "", summary: "",
      keys: "", secondary_keys: "", origin_type: "", origin_source: "", install_notes: "", discord_url: "", version: "",
      lifespan: "", traits: "", habitat: "", society: "", weakness: "", positioning: "", habit: "", examples: "", classification: "",
      overview_line: "", raceMode: "generate", entries: [], entryRefs: [], race: null, check: null, built: null,
      preset_tags: {}, custom_tags: [], custom_tags_input: "", cover_tags: [],
      cover_portrait_url: "", cover_portrait_key: "", cover_source_ref: "", cover_dossier_id: "",
      id: "", revision: null, originalPayload: null, index: 0,
    });
    const posts = Object.fromEntries(Object.keys(kinds).map(kind => [kind, makeEmptyPost(kind)]));
    let post = posts.character, submissionDrafts = [], submissionPick = "";
    let submissionMode = "hub", guidePick = "", editingBasic = false, editingTaxonomy = false;
    let openEntryIndices = new Set();
    let preflightSeq = 0;
    let raceVersion = 0, raceTimer, draftTimer, draftVersion = 0;
    let busy = false;
    const $ = sel => main.querySelector(sel);
    function catalogRowValue(row) {
      if (row.sourceRef) return row.sourceRef;
      if (row.branchId && row.branchId !== "main") return `dossier:${row.dossierId}:${row.branchId}`;
      return row.dossierId;
    }
    function pickList(name, current, blank, filtered = false) {
      const group = (key, title) => {
        const rows = (catalog[key] || []).filter(r => !filtered || ["character","event","race","expansion","general","角色","事件","种族","扩展"].includes(r.kind));
        return rows.length ? `<optgroup label="${title}">${rows.map(row => {
          const value = catalogRowValue(row);
          const branchTag = row.branchId && row.branchId !== "main" ? (row.branchName || row.branchId) : "";
          const label = branchTag && !String(row.title || "").includes(branchTag)
            ? `${row.title}（${branchTag}）`
            : row.title;
          return `<option value="${e(value)}"${current === value ? " selected" : ""}>${e(label)}</option>`;
        }).join("")}</optgroup>` : "";
      };
      return `<select name="${name}"><option value="">${blank}</option>${group("dossiers","编辑中档案")}${group("installed","酒馆现装条目")}</select>`;
    }
    function reference(key) {
      const exact = (catalog.dossiers || []).find(item => catalogRowValue(item) === key);
      if (exact) return { dossierId: exact.dossierId, branchId: exact.branchId || "main" };
      if (typeof key === "string" && key.startsWith("dossier:")) {
        const rest = key.slice(8);
        const colonIdx = rest.indexOf(":");
        if (colonIdx > 0) {
          return { dossierId: rest.slice(0, colonIdx), branchId: rest.slice(colonIdx + 1) || "main" };
        }
        return { dossierId: rest, branchId: "main" };
      }
      const row = (catalog.dossiers || []).find(item => item.dossierId === key);
      return row ? { dossierId: key, branchId: row.branchId || "main" } : { sourceRef: key };
    }
    function selector(items, active, key) {
      return `<div class="ws-modes">${Object.entries(items).map(([value,label]) => `<button type="button" data-ws-action="${key}" data-value="${value}" aria-pressed="${active === value}">${e(label)}</button>`).join("")}</div>`;
    }
    function auditResults() {
      if (!audit.result) return "";
      const {batch, report, title} = audit.result;
      const category = field("筛选提醒", select("filter", groups, audit.filter));
      if (!batch) {
        const errCount = Number(report?.summary?.errors ?? 0);
        const warnCount = Number(report?.summary?.warnings ?? 0);
        const exCount = countExemptedFindings(report);
        const summaryChips = (errCount || warnCount || exCount)
          ? `<div class="ws-actions">
              <span class="ws-chip" data-level="red">越界 ${e(errCount)}</span>
              <span class="ws-chip" data-level="yellow">提醒 ${e(warnCount)}</span>
              ${exCount > 0 ? `<span class="ws-chip" data-level="exempted">豁免 ${e(exCount)}</span>` : ""}
            </div>`
          : "";
        return `<section class="ws-card">${heading(title || "体检结果","sheet")}${summaryChips}${category}${reportBody(report, audit.filter)}</section>`;
      }
      const levelLabels = { red: "越界", yellow: "提醒", exempted: "豁免", green: "通过" };
      const computedExempted = report.summary?.exempted != null
        ? Number(report.summary.exempted)
        : (report.results || []).filter(r => r?.summary?.level === "exempted" || countExemptedFindings(r) > 0).length;
      const batchSummary = { ...(report.summary || {}), exempted: computedExempted };
      const levelBar = `<div class="ws-modes" role="group" aria-label="按灯号筛选">${[
        ["all", "全部"],
        ["red", "越界"],
        ["yellow", "提醒"],
        ["exempted", "豁免"],
      ].map(([val, label]) => `<button type="button" data-ws-action="auditLevel" data-value="${val}" aria-pressed="${audit.levelFilter === val}">${label}</button>`).join("")}</div>`;
      const rows = (report.results || []).map((row,index)=>({row,index})).filter(({row}) => {
        if (audit.filter !== "all" && !(row.findings || []).some(f => findingGroup(f) === audit.filter)) return false;
        if (audit.levelFilter === "all") return true;
        const rowLevel = row?.summary?.level || "green";
        if (audit.levelFilter === "exempted") {
          return rowLevel === "exempted" || countExemptedFindings(row) > 0;
        }
        return rowLevel === audit.levelFilter;
      });
      return `<section class="ws-card">${heading(title,"sheet",`共检查 ${report.summary.total} 条，按每条最重的提醒计数。`)}
        ${auditBatchStats(batchSummary)}${report.skipped?.length ? `<details class="ws-detail"><summary>${report.skipped.length} 条未能巡检</summary>${report.skipped.map(r=>`<p>${e(r.title)} · ${e(pretty(r.reason))}</p>`).join("")}</details>` : ""}
        ${levelBar}${category}${rows.map(({row:r,index}) => {
          const lvl = String(r?.summary?.level || "green");
          const rowExempted = countExemptedFindings(r);
          return `<details class="ws-detail" data-report="${index}"><summary><span class="ws-chip" data-level="${e(lvl)}">${e(levelLabels[lvl] || "通过")}</span>${lvl !== "exempted" && rowExempted > 0 ? ` <span class="ws-chip" data-level="exempted">豁免 ${e(rowExempted)}</span>` : ""} ${e(r.title)}</summary><div></div></details>`;
        }).join("") || note("没有符合条件的条目。")}</section>`;
    }
    function guardrail() {
      const modes = {single:"单条体检",batch:"批量巡检",draft:"粘贴草稿"};
      const controls = audit.mode === "single" ? field("选择本地档案或现装条目",pickList("pick",audit.pick,"选择一份本地编辑稿或酒馆现装条目"))
        : audit.mode === "batch" ? field("巡检范围",select("scope",{dossiers:"编辑中档案",installed:"现装 DLC"},audit.scope))
        : field("草稿正文",area("draft",audit.draft,7,"粘贴设定或变量更新内容，稍后会自动检查。"));
      return `<div class="ws-grid"><div class="ws-main ws-stack"><section class="ws-card">
        ${heading("检查条目","crest","对照官方世界书与《更复杂与全面的战斗协议》，找出战斗面板、寿元位格与变量写法中值得再看的地方。")}
        ${selector(modes,audit.mode,"mode")}${controls}<div class="ws-actions">${action("audit",audit.mode === "batch" ? "开始批量巡检" : "开始体检","crest",true)}</div></section>
        <div data-results>${auditResults()}</div></div>
        <aside class="ws-aside ws-stack"><section class="ws-card"><div class="ws-kicker">官方世界书《生命层级与社会阶级》</div>
        ${heading("生命层级速查","book","从普通人到神祇，查寿元、飞行、社会地位与影响范围。")}
        ${action("tiers","查看七阶标尺","book")}</section>
        <section class="ws-card"><div class="ws-kicker">官方世界书《变量更新规则》</div>${heading("变量更新规则","branch","检查变量是否写进正确的位置。每条提醒都可对照原句核查。")}</section></aside></div>`;
    }
    function tierBody() {
      return `<p>层级衡量力量。出身、财富和爵位另计。非长生种的寿元增幅以常人寿命为基准。</p>${Object.values(baseline.tiers).map(t =>
        `<section class="ws-tier"><h3>${e(t.name.replace("_"," · "))} <small>Lv.${e(t.level_range.join("–").replace(/^(\d+)–\1$/, "$1"))}</small></h3>
        <p><b>寿元</b>　${e(t.lifespan_bonus)}　 <b>飞行</b>　${t.level_range[0] >= baseline.flight_min_level ? "可自由飞行" : "飞行需另有依据"}</p>
        <p><b>地位</b>　${e(t.social_anchor)}</p><p><b>影响力</b>　${e(t.benchmark)}</p></section>`).join("")}`;
    }
    function syncPackForm() {
      if (tab !== "expansion") return;
      for (const fieldName of ["name", "type", "region_name", "summary", "disable_targets", "replace_targets"]) {
        const el = main.querySelector(`.ws-panel [name="${fieldName}"]`);
        if (!el || el.closest("dialog")) continue;
        pack[fieldName] = fieldName === "type" ? normalizePackType(el.value) : el.value;
      }
      const details = main.querySelector("[data-targets-detail]");
      if (details) targetsOpen = details.open;
      const skeleton = main.querySelector("[data-skeleton-detail]");
      if (skeleton) skeletonOpen = skeleton.open;
    }
    function expansionGuidePrompt() {
      const hints = [
        pack.id ? `请接续本地扩展草案（编号 ${pack.id}）` : "",
        pack.name.trim() ? `暂定扩展包名称：「${pack.name.trim()}」` : "",
        pack.region_name.trim() ? `涉及地域或势力：「${pack.region_name.trim()}」` : "",
        pack.summary.trim() ? `扩展简介：「${pack.summary.trim()}」` : "",
      ].filter(Boolean);
      const context = hints.length ? `目前构思线索：${hints.join("；")}。` : "";
      return `我想构思一份《命定之诗》原生世界书扩展包。${context}请先只读核对官方世界书《世界规则》（uid=60）、《变量更新规则》（uid=7）、《生命层级与社会阶级》（uid=62）与《更复杂与全面的战斗协议》，结合现有扩展规范和我一起讨论主题边界、条目拆分方案与防冲突要点；确定方向后再帮我逐条起草并保存到扩展草案。`;
    }
    function expansion() {
      const isEmptyDraft = pack.entries.length === 0 && !pack.id;
      const guide = isEmptyDraft ? StudioPrompt.card({title:"和助手一起构思扩展",description:"先聊地域、势力或玩法，再让聊天助手整理条目并保存到本地草案。",prompt:expansionGuidePrompt()})
        : "";
      if (isEmptyDraft) {
        return `${guide}
          <div class="ws-grid ws-grid-empty"><div class="ws-main ws-stack"><details class="ws-card ws-start-card"><summary>手动新建扩展</summary>
            ${heading("开启新扩展","branch","可以先从第一条想法动笔，作品名与分组随时可以调整。")}
            <div class="ws-fields">
              ${field("扩展包名称（选填，可先起草再命名）",input("name",pack.name,"可留空，稍后再定作品名"))}
              ${field("地域或势力（选填）",input("region_name",pack.region_name,"如某片地域、组织或玩法主题"))}
              ${field("扩展简介（选填）",input("summary",pack.summary,"一句话记下你想给世界补上什么内容"),true)}
            </div>
            <div class="ws-start-paths">
              <div class="ws-start-direct">
                ${action("addFirstEntry","+ 从零新增第一条扩展条目","pencil",true)}
                <span class="ws-muted">零模板束缚，直接写第一条条目正文与触发词。</span>
              </div>
              <details class="ws-detail ws-skeleton-fold" data-skeleton-detail${skeletonOpen ? " open" : ""}>
                <summary>参考骨架（选填，仅预建分组与空白槽位，不限制内容）</summary>
                <p class="ws-muted">想省去手动建分组的功夫，可挑一个参考骨架预建目录槽位；生成后每一条都可以自由改名、删减或重写。</p>
                <div class="ws-skeleton-row">
                  ${field("选择参考骨架",select("type",types,normalizePackType(pack.type)))}
                  ${action("scaffold","按此骨架生成空框架","branch")}
                </div>
              </details>
            </div>
          </details></div>
          <aside class="ws-aside ws-stack"><section class="ws-card ws-drafts-card">${heading("打开本地草案","dossier")}
            ${drafts.length
              ? `${field("选择草案",draftSelector())}<div class="ws-actions">${action("loadDraft","打开草案","book",false,draftPick?"":"disabled")}${action("deleteDraft","删除草案","trash",false,draftPick?"":"disabled")}</div>`
              : `<p class="ws-muted ws-empty-hint">当前还没有保存过的本地草案。</p>`}
          </section></aside></div>`;
      }
      const roleLabels = { enable_replace: "置顶控制条", mvu_update: "固定 order=99994", entry_trigger: "固定 order=114514" };
      const tree = pack.entries.map((row,i) => {
        const title = row.comment.replace(/^(\[[^\]]+\])+/u,"") || row.comment;
        const role = pinnedRole(row);
        const canUp = !role && i > 0 && !pinnedRole(pack.entries[i - 1]);
        const canDown = !role && i < pack.entries.length - 1 && !pinnedRole(pack.entries[i + 1]);
        const attrs = `data-index="${i}"`;
        const pinHint = role ? ` title="系统关键锚点顺序受保护"` : "";
        return `<li class="ws-node"><div><small class="ws-source">${e(pack.entryGroups[row.uid] || "未分组")}${role ? ` · ${e(roleLabels[role])}` : ""}</small>
          <label><input type="checkbox" data-enable="${i}" ${row.disable ? "" : "checked"} aria-label="启用 ${e(title)}"><span>${e(title)}</span></label></div>
          <div class="ws-row-actions">${action("up","上移","branch",false,`${attrs}${pinHint} ${canUp?"":"disabled"}`)}
          ${action("down","下移","branch",false,`${attrs}${pinHint} ${canDown?"":"disabled"}`)}
          ${action("edit","编辑","pencil",false,attrs)}${action("remove","删除","close",false,attrs)}</div></li>`;
      }).join("");
      const s = pack.scan, v = pack.verification;
      const showTargets = targetsOpen || Boolean(pack.disable_targets || pack.replace_targets);
      const matrixHref = pack.id
        ? "/?view=consistency-lab&tab=expansion-matrix&source=" + encodeURIComponent("draft:" + pack.id)
        : "/?view=consistency-lab&tab=expansion-matrix";
      return `${guide}
        <div class="ws-grid"><div class="ws-main ws-stack"><section class="ws-card"><div class="ws-project-heading">${heading("扩展工程","branch")}</div>
        <div class="ws-fields">${field("扩展包名称",input("name",pack.name,"填写作品名"))}
        ${field("参考骨架",select("type",types,normalizePackType(pack.type)))}
        ${field("地域或势力（选填）",input("region_name",pack.region_name))}
        ${field("扩展简介（选填）",input("summary",pack.summary))}</div>
        <details class="ws-detail" data-targets-detail${showTargets ? " open" : ""}><summary>停用旧条目与挂接目标（选填）</summary><div class="ws-fields">
        ${field("停用旧条目",input("disable_targets",pack.disable_targets,"多个名称用顿号分隔"))}${field("挂接目标",input("replace_targets",pack.replace_targets,"填写原条目名称"))}</div></details>
        <div class="ws-actions">${action("saveDraft","保存草案","save",true)}
        ${pack.id?action("saveAs","另存为新草案","copy"):""}${action("scaffold","按此骨架生成空框架","branch")}</div></section>
        <section class="ws-card">${heading("条目目录","book",`共 ${pack.entries.length} 条，已启用 ${pack.entries.filter(r=>!r.disable).length} 条。`)}
        <div class="ws-actions">${action("manageEntries","管理条目","pencil",true)}${action("manageGroups","管理分组","branch")}${action("collect","收编本地角色或事件草稿","plus")}</div>
        ${tree ? `<ol class="ws-tree ws-order">${tree}</ol>` : note("目录为空。可以点击「管理条目」新增第一条，或按参考骨架生成框架。")}
        </section></div>
        <aside class="ws-aside ws-stack"><section class="ws-card">${heading("本地草案","dossier")}
        ${drafts.length
          ? `${field("选择草案",draftSelector())}<div class="ws-actions">${action("loadDraft","打开草案","book",false,draftPick?"":"disabled")}${action("deleteDraft","删除草案","trash",false,draftPick?"":"disabled")}${action("newDraft","新建工程","branch")}</div>`
          : `<p class="ws-muted ws-empty-hint">当前还没有保存过的本地草案。点击左侧「保存草案」即可留档。</p><div class="ws-actions">${action("newDraft","新建工程","branch")}</div>`}</section>
        <section class="ws-card">${heading("本机冲突扫描","crest","核对官方世界书、扩展战斗协议与现装 DLC 中的同名条目和挂接位置。")}
        <div class="ws-actions">${action("scan","扫描本机冲突","compare",true,tree?"":"disabled")}</div>
        ${s ? `${stats({red:s.summary.critical_count,yellow:s.summary.warning_count,green:s.summary.info_count},["强冲突","需核对","提示"])}
        <h3>启用替换指令预览</h3><pre class="ws-code">${e(s.recommended_directives.suggested_enable_replace_comment)}</pre>
        <div class="ws-actions">${action("apply","应用防冲突指令","branch")}</div>
        ${s.findings.map(f=>`<details class="ws-detail" data-level="${f.severity==="critical"?"red":f.severity==="warning"?"yellow":"green"}"><summary><span class="ws-verdict">${f.severity==="critical"?"强冲突":f.severity==="warning"?"需核对":"提示"}</span> ${e(pretty(f.title))}</summary><p>${e(pretty(f.detail).replace(/（类型：[^）]*）/g,""))}</p></details>`).join("")}` : ""}
        <div class="ws-card-foot"><a class="studio-action ws-matrix-link" href="${e(matrixHref)}">${icon("compare")}覆写冲突与变量核查</a></div></section>
        <section class="ws-card">${heading("导出独立世界书","dossier","先检查条目里的 EJS 写法，再将整包保存为 JSON。")}
        <div class="ws-actions">${action("verify","检查 EJS 写法","crest",false,tree?"":"disabled")}${action("exportPack","下载世界书","download",false,tree?"":"disabled")}</div>
        ${pack.id && !dirty ? `<a class="studio-action" data-sim-draft target="_blank" rel="noopener" href="/?view=lorebook-sim&amp;draft=${encodeURIComponent(pack.id)}">${icon("radar")}送入触发与 Token 透视</a>` : note("保存最新草案后，可送入触发与 Token 透视。")}${ejsResult(v)}</section></aside></div>`;
    }
    function draftSelector() {
      return select("draftPick",Object.fromEntries([["","选择已保存的草案"],...drafts.map(d=>[d.id,`${d.name} · ${d.entryCount} 条`])]),draftPick);
    }
    function changed() {
      dirty=true; pack.scan=null;pack.verification=null;
      const send=$("[data-sim-draft]");
      if(send) send.replaceWith(document.createTextNode("保存最新草案后，可送入触发与 Token 透视。"));
    }
    function groupDialog() {
      const dialog = modal(main,"管理分组","");
      const body = dialog.querySelector(".ws-dialog-body");
      function render() {
        body.innerHTML = `<form class="ws-manager-form" data-new-group>
          ${field("新增分组",input("groupName","","输入新分组名称"))}<button class="studio-action ws-primary">新增分组</button></form>
          <div class="ws-manage-list">${pack.groups.map((group,index) => {
            const count = pack.entries.filter(row=>pack.entryGroups[row.uid]===group).length;
            return `<form class="ws-manager-form" data-group="${index}">
              ${field(`${group} · ${count} 条`,input("groupName",group))}
              <div class="ws-row-actions"><button class="studio-action">保存名称</button>
              <button type="button" class="studio-action" data-delete-group>删除分组</button></div></form>`;
          }).join("") || note("尚无自定义分组。")}</div>`;
      }
      body.onsubmit = event => {
        event.preventDefault();
        const form = event.target, input = form.elements.groupName, next = input.value.trim();
        const previous = pack.groups[form.dataset.group] || "";
        try {
          if (!next) throw new Error("请填写分组名称。");
          changeGroup(pack,previous,next);
          dirty=true; render();
        } catch (err) {input.setCustomValidity(err.message);input.reportValidity();}
      };
      body.oninput = event => event.target.setCustomValidity("");
      body.onclick = async event => {
        const button = event.target.closest("[data-delete-group]");
        if (!button) return;
        const group = pack.groups[button.form.dataset.group];
        if (!await confirmChoice(main,"删除分组",`删除「${group}」后，组内条目会安全退回「未分组」。所有条目都会保留。`,"确认删除分组")) return;
        changeGroup(pack,group,"");dirty=true;render();
      };
      dialog.addEventListener("close",draw,{once:true});
      render();
    }
    function syncOrder() {
      reorderEntries(pack.entries);
    }
    function entryManager() {
      const dialog = modal(main,"管理条目","");
      const body = dialog.querySelector(".ws-dialog-body");
      const selected = new Set();
      let targetGroup = "", currentEdit = false;
      function updateControls() {
        body.querySelectorAll("[data-bulk]").forEach(button=>button.disabled=!selected.size);
        const all = body.querySelector("[data-all]");
        if (all) {
          all.checked=selected.size===pack.entries.length;
          all.indeterminate=selected.size>0 && !all.checked;
          body.querySelector("[data-count]").textContent=`选中 ${selected.size} 条`;
        }
      }
      function render() {
        body.innerHTML = `<button type="button" class="studio-action ws-primary" data-create-entry>${icon("pencil")}新增一条扩展条目</button>
          ${pack.entries.length ? `<div class="ws-bulk-tools">
            ${field("移至分组",select("targetGroup",Object.fromEntries([["","未分组"],...pack.groups.map(g=>[g,g])]),targetGroup))}
            <div class="ws-row-actions">
              ${[["move","应用分组"],["enable","启用"],["disable","停用"],["up","上移"],["down","下移"]].map(([key,label])=>`<button type="button" class="studio-action" data-bulk="${key}">${label}</button>`).join("")}
            </div></div>
            <div class="ws-manage-select"><label><input type="checkbox" data-all> 全选</label><small data-count></small></div>
            <div class="ws-manage-list">${pack.entries.map((row,index)=>`<label class="ws-manager-entry"><input type="checkbox" data-pick="${index}" ${selected.has(row)?"checked":""}>
              <span><strong>${e(row.comment.replace(/^(\[[^\]]+\])+/u,"") || row.comment)}</strong>
              <small>${e(pack.entryGroups[row.uid] || "未分组")} · ${row.disable?"已停用":"已启用"}</small></span></label>`).join("")}</div>` : note("目录为空，可以先新增一条扩展条目。")}`;
        StudioControls.enhanceSelects(body);
        updateControls();
      }
      body.onchange = event => {
        const el=event.target;
        if (el.name==="targetGroup") targetGroup=el.value;
        if (el.hasAttribute("data-all")) {
          selected.clear();
          if (el.checked) pack.entries.forEach(row=>selected.add(row));
          body.querySelectorAll("[data-pick]").forEach(input=>input.checked=el.checked);
        }
        if (el.hasAttribute("data-pick")) {
          const row=pack.entries[Number(el.dataset.pick)];
          if (el.checked) selected.add(row); else selected.delete(row);
        }
        updateControls();
      };
      body.onclick = event => {
        if (event.target.closest("[data-create-entry]")) {
          currentEdit=true;dialog.close();edit(-1);return;
        }
        const button=event.target.closest("[data-bulk]");
        if (!button || !selected.size) return;
        const key=button.dataset.bulk;
        if (key==="up" || key==="down") {
          const step=key==="up" ? 1 : -1;
          const entries=pack.entries;
          for (let i=step===1?1:entries.length-2; i>=0 && i<entries.length; i+=step) {
            const j=i-step;
            if (selected.has(entries[i]) && !selected.has(entries[j]) && !pinnedRole(entries[i]) && !pinnedRole(entries[j])) {
              [entries[i],entries[j]]=[entries[j],entries[i]];
            }
          }
          syncOrder();
        } else {
          for (const row of selected) {
            if (key==="move") {
              if (targetGroup) pack.entryGroups[row.uid]=targetGroup;
              else delete pack.entryGroups[row.uid];
            } else row.disable=key==="disable";
          }
        }
        changed(); render();
      };
      dialog.addEventListener("close",()=>{if(!currentEdit) draw();},{once:true});
      render();
    }
    function edit(i) {
      const row = pack.entries[i];
      const current = row || {comment:"",key:[],keysecondary:[],content:""};
      const prompt = `${expansionGuidePrompt()} 请${row ? "接着微调条目「"+row.comment+"」" : "与我构思一条新条目"}，确认后写入草案。`;
      const lead = row ? "" : StudioPrompt.card({title:"先聊这条扩展想写什么",description:"聊天助手会把定稿加入扩展草案。",prompt});
      const d = modal(main,row ? "编辑扩展条目" : "新增扩展条目",`${lead}${row?"":"<details><summary>手动填写条目</summary>"}<form><div class="ws-fields">${field("条目名称",input("comment",current.comment),"wide")}
        ${field("分组名称",`<input name="groupName" value="${e(pack.entryGroups[current.uid] || "")}" list="ws-group-options" placeholder="选择或自填分组">
        <datalist id="ws-group-options">${pack.groups.map(g=>`<option value="${e(g)}"></option>`).join("")}</datalist>`)}
        ${field("启用条目",`<input type="checkbox" name="enabled" ${current.disable?"":"checked"}>`)}
        ${field("主触发关键词",input("key",(current.key || []).join("、")))}${field("次触发关键词",input("keysecondary",(current.keysecondary || []).join("、")))}
        ${field("条目正文",area("content",current.content,8),true)}</div><button class="studio-action ws-primary" type="submit">保存条目</button></form>${row?"":"</details>"}`);
      d.addEventListener("close",()=>{if(d.returnValue!=="saved")draw();},{once:true});
      const form = d.querySelector("form");
      form.elements.comment.required = true;
      form.onsubmit = ev => {
        ev.preventDefault();
        const values = Object.fromEntries(new FormData(form)), title=values.comment.trim();
        if(!title){form.elements.comment.focus();return;}
        const normalMax = pack.entries.reduce((n, r) => (pinnedRole(r) ? n : Math.max(n, Number(r.order) || 0)), 99);
        const entry=row || {uid:pack.entries.reduce((n,r)=>Math.max(n,r.uid),0)+1,
          order:normalMax+1};
        Object.assign(entry,{comment:title,key:splitKeys(values.key),keysecondary:splitKeys(values.keysecondary),
          disable:!values.enabled,content:values.content});
        const group=values.groupName.trim();
        if(group){
          if(!pack.groups.includes(group))pack.groups.push(group);
          pack.entryGroups[entry.uid]=group;
        }else delete pack.entryGroups[entry.uid];
        if(!row){pack.entries.push(entry);syncOrder();}
        changed();d.close("saved");draw();
      };
      if(row) form.elements.comment.focus();
    }
    function raceResult() {
      const r = post.race;
      if (!r) return note("填写种族名、寿命/分类和特质后，这里会显示一行概览。");
      const verdict = r.format_valid
        ? "符合官方世界书《种族概览》格式。"
        : (r.format_issues || []).map(pretty).join("；");
      return `${r.line ? `<div class="ws-copy-row-head"><span class="ws-copy-label">概览单行</span>${action("copyRaceLine", "复制概览单行", "copy")}</div><pre class="ws-code">${e(r.line)}</pre>` : ""}
        ${r.setvar_snippet ? `<div class="ws-copy-row-head"><span class="ws-copy-label">动态挂载片段 (setvar)</span>${action("copyRaceSetvar", "复制 setvar 片段", "copy")}</div><pre class="ws-code">${e(r.setvar_snippet)}</pre>` : ""}
        ${r.destiny_var_placeholder ? `<p class="ws-muted">对应 uid=89 挂接槽位：<code>${e(r.destiny_var_placeholder)}</code></p>` : ""}
        ${note(verdict, r.format_valid ? "green" : "red")}`;
    }
    function raceSection() {
      const raceFieldSpecs = [
        ["lifespan", "寿命", "例如 ~200年"],
        ["classification", "分类（选填）", "无固定寿命时可填物种分类"],
        ["traits", "特质", "核心体质、外形或魔力特征"],
        ["habitat", "居所（选填）", "主要栖息地或聚居区域"],
        ["society", "社会（选填）", "社会结构与生活形态"],
        ["weakness", "弱点（选填）", "生理、环境或法则弱点"],
        ["positioning", "定位（选填）", "世界生态或剧情定位"],
        ["habit", "习性（选填）", "作息、食性或文化习性"],
        ["examples", "示例（选填）", "代表个体或分支示例"],
      ];
      return `<section class="ws-card ws-race"><div class="ws-kicker">官方世界书《种族概览》</div>${heading("种族概览","book","按官方格式生成一行概览，随投稿一起带出。")}
        ${selector({generate:"按设定生成",validate:"核对已有概览行"},post.raceMode,"raceMode")}
        ${post.raceMode==="validate" ? field("已有概览行",area("overview_line",post.overview_line,2,"保留行首空格与原有标点")) :
          `<div class="ws-fields">${raceFieldSpecs.map(([k,label,hint]) => field(label,input(k,post[k] || "",hint))).join("")}</div>`}
        <div data-race aria-live="polite">${raceResult()}</div></section>`;
    }
    function checklist() {
      const c = post.check;
      if (!c) return note("载入作品后会自动体检。", "");
      const blockers = c.blockers || [], warnings = c.warnings || [], tips = c.tips || [];
      const lamp = blockers.length ? "red" : warnings.length ? "yellow" : "green";
      const verdictText = blockers.length
        ? `发现 ${blockers.length} 项必须先修正的问题`
        : warnings.length
          ? `必填检查已通过，另有 ${warnings.length} 项投稿前留意`
          : "体检通过，可直接前往创意工坊投稿";
      return `<div class="ws-lamp-banner" data-level="${lamp}">
          <span class="ws-lamp-dot" aria-hidden="true"></span>
          <div><strong>${e(verdictText)}</strong>
          <small>阻断 ${blockers.length} · 留意 ${warnings.length} · 提示 ${tips.length}</small></div>
        </div>
        ${[["blockers","需要修改","red"],["warnings","投稿前留意","yellow"],["tips","防坑提示","green"]].map(([key,label,level]) =>
          (c[key] || []).map(row => `<details class="ws-detail" data-level="${level}" ${key === "blockers" ? "open" : ""}><summary><span class="ws-verdict">${label}</span> ${e(pretty(row.title))}</summary>
          ${row.entry ? `<p class="ws-source">${e(row.entry)}</p>` : ""}<p>${e(pretty(row.detail))}</p>${row.suggestion ? `<p>${e(checkAdvice[row.code] || pretty(row.suggestion))}</p>` : ""}</details>`).join("")).join("")}`;
    }
    const releaseFields = [
      ["title","标题","必填"], ["summary","简介 (Markdown)","支持 Markdown，选填"], ["install_notes","安装注意事项","纯文本，显示在工坊安装按钮旁，选填"],
      ["discord_url","Discord 讨论帖","选填"], ["version","版本号","选填"],
    ];
    function normalizePresetTags(raw) {
      const out = {};
      const validGroups = new Map((tagSpec.preset_tag_groups || []).map(g => [g.group, new Set(g.tags)]));
      const tagToGroup = new Map();
      for (const g of tagSpec.preset_tag_groups || []) {
        for (const t of g.tags) tagToGroup.set(t, g.group);
      }
      const add = (g, t) => {
        if (!validGroups.has(g) || !validGroups.get(g).has(t)) return;
        out[g] ||= [];
        if (!out[g].includes(t)) out[g].push(t);
      };
      if (Array.isArray(raw)) {
        for (const t of splitKeys(raw)) {
          const g = tagToGroup.get(t);
          if (g) add(g, t);
        }
      } else if (raw && typeof raw === "object") {
        for (const [g, list] of Object.entries(raw)) {
          for (const t of splitKeys(list)) add(g, t);
        }
      }
      return out;
    }
    function flatPresetTags(presetMap) {
      const flat = [];
      for (const g of tagSpec.preset_tag_groups || []) {
        for (const t of (presetMap?.[g.group] || [])) {
          if (!flat.includes(t)) flat.push(t);
        }
      }
      return flat;
    }
    function groupedPresetRows(presetMap) {
      return (tagSpec.preset_tag_groups || [])
        .map(g => ({ group: g.group, tags: (presetMap?.[g.group] || []).slice() }))
        .filter(row => row.tags.length > 0);
    }
    function allSelectedTags() {
      return [...new Set([...flatPresetTags(post.preset_tags), ...(post.custom_tags || [])])];
    }
    function hasCoverPortrait() {
      return Boolean(post.cover_portrait_key || post.cover_portrait_url || post.cover_dossier_id || post.cover_source_ref);
    }
    function coverPreviewSrc() {
      if (post.cover_portrait_key) return `/api/studio/portrait?key=${encodeURIComponent(post.cover_portrait_key)}&variant=card`;
      const params = new URLSearchParams();
      if (post.cover_portrait_url && /^https?:\/\//i.test(post.cover_portrait_url)) {
        params.set("cover_portrait_url", post.cover_portrait_url);
      } else if (post.id) {
        params.set("id", post.id);
      } else if (post.cover_dossier_id || post.cover_source_ref) {
        if (post.cover_dossier_id) params.set("dossierId", post.cover_dossier_id);
        if (post.cover_source_ref) params.set("sourceRef", post.cover_source_ref);
      } else {
        return "";
      }
      if (post.title) params.set("title", stripWsPrefix(post.title));
      return `/api/studio/wo27/submission/cover?${params.toString()}`;
    }
    function workPickerOptions(current) {
      const groupHtml = (label, rows) => rows.length
        ? `<optgroup label="${e(label)}">${rows.map(r => `<option value="${e(r.value)}"${current === r.value ? " selected" : ""}>${e(r.label)}</option>`).join("")}</optgroup>`
        : "";
      const dossierRows = (catalog.dossiers || []).map(row => {
        const branchTag = row.branchId && row.branchId !== "main" ? (row.branchName || row.branchId) : "";
        const branchSuffix = branchTag && !String(row.title || "").includes(branchTag) ? `（${branchTag}）` : "";
        return {
          value: row.branchId && row.branchId !== "main" ? `dossier:${row.dossierId}:${row.branchId}` : `dossier:${row.dossierId}`,
          label: `${row.title}${branchSuffix}（${kindToCategory[row.kind] || "角色"}）`,
        };
      });
      const packRows = (drafts || []).map(row => ({
        value: `pack:${row.id}`,
        label: `${row.name}（扩展 · ${row.entryCount} 条）`,
      }));
      const installedRows = (catalog.installed || []).map(row => ({
        value: `source:${row.sourceRef}`,
        label: `${row.title}（${kindToCategory[row.kind] || "扩展"}）`,
      }));
      return `<select name="guidePick"><option value="">先选一部作品（选填，不选也可直接让助手拟稿）</option>${groupHtml("编辑中档案", dossierRows)}${groupHtml("扩展工程草案", packRows)}${groupHtml("酒馆现装条目", installedRows)}</select>`;
    }
    function describeGuideSelection(value) {
      if (!value) return null;
      if (value.startsWith("dossier:")) {
        const rest = value.slice(8);
        const colonIdx = rest.indexOf(":");
        const id = colonIdx > 0 ? rest.slice(0, colonIdx) : rest;
        const branchId = colonIdx > 0 ? rest.slice(colonIdx + 1) : "main";
        const row = (catalog.dossiers || []).find(r => r.dossierId === id && (r.branchId || "main") === branchId)
          || (catalog.dossiers || []).find(r => r.dossierId === id);
        if (row) return { type: "dossier", id, branchId: row.branchId || branchId, title: row.title, kind: row.kind || "character", category: kindToCategory[row.kind] || "角色", portraitUrl: row.portraitUrl || "", portraitKey: row.portraitKey || "" };
      } else if (value.startsWith("pack:")) {
        const id = value.slice(5);
        const row = (drafts || []).find(r => r.id === id);
        if (row) return { type: "pack", id, title: row.name, kind: "expansion", category: "扩展", portraitUrl: "", portraitKey: "" };
      } else if (value.startsWith("source:")) {
        const ref = value.slice(7);
        const row = (catalog.installed || []).find(r => r.sourceRef === ref);
        if (row) return { type: "source", ref, title: row.title, kind: row.kind || "character", category: kindToCategory[row.kind] || "角色", portraitUrl: row.portraitUrl || "", portraitKey: row.portraitKey || "" };
      }
      return null;
    }
    function buildAssistantSubmissionPrompt(targetInfo = null) {
      const limit = tagSpec.cover_tags_limit || 5;
      if (targetInfo) {
        const sourceHint = targetInfo.type === "dossier"
          ? `本地编辑档案「${targetInfo.title}」（dossierId: ${targetInfo.id}）`
          : targetInfo.type === "pack"
            ? `本地扩展草案「${targetInfo.title}」（扩展草案 id: ${targetInfo.id}）`
            : `酒馆现装条目「${targetInfo.title}」（sourceRef: ${targetInfo.ref}）`;
        return `请帮我准备《命定之诗》创意工坊投稿包，目标作品是${sourceHint}（推荐分类：${targetInfo.category}）。请先调用 md_workshop_pack(action="submission_tag_spec") 核对官方 3 分类（扩展/角色/事件，不含系统核心）和 7 组官方预设标签白名单，再读取作品条目并执行前置体检；帮我整理好：1) 01 基本资料（标题、Markdown 简介、安装注意事项、Discord 讨论帖、版本号，未确定项留空）；2) 02 分类与标签（必填单选分类、按 7 组白名单挑选预设标签、必要的自定义补充标签、以及最多 ${limit} 个封面展示标签）；3) 核对条目和角色立绘封面信息后，调用 md_workshop_pack(action="submission_draft_save") 保存为投稿草稿给我检视搬运。`;
      }
      const draftHint = post.id ? `请接续这份投稿草稿（草稿编号 ${post.id}，标题「${post.title || "未命名"}」，分类「${post.category || kindToCategory[post.kind] || "角色"}」）。` : "";
      return `${draftHint || "我想准备一份《命定之诗》创意工坊投稿包。"}请先调用 md_workshop_pack(action="submission_tag_spec") 核对官方 3 分类（扩展/角色/事件，不含系统核心）与 7 组预设标签白名单，结合作品原文帮我整理/润色 01 基本资料（标题、简介、安装注意事项、Discord 讨论帖、版本号）与 02 分类与标签（分类、7 组官方预设标签、自定义补充标签、最多 ${limit} 个封面展示标签），完成前置体检后用 md_workshop_pack(action="submission_draft_save") 保存投稿草稿。`;
    }
    function releaseField([key,label,hint]) {
      const id = "ws-release-" + key;
      const attrs = `id="${id}" name="${key}" aria-describedby="${id}-hint"`;
      return `<div class="ws-release-field"><div><label for="${id}">${e(label)}${key === "title" ? ' <b>*</b>' : ""}</label>
        ${action("copyField","复制","copy",false,`data-release-field="${key}" aria-label="复制${e(label)}"`)}</div>
        ${["summary","install_notes"].includes(key) ? `<textarea ${attrs} rows="${key === "summary" ? 3 : 2}">${e(post[key])}</textarea>`
          : `<input ${attrs} ${key === "title" ? "required" : ""} type="${key === "discord_url" ? "url" : "text"}" value="${e(post[key])}">`}
        <small id="${id}-hint">${hint}</small></div>`;
    }
    function renderBasicCard() {
      const toggleLabel = editingBasic ? "收起微调" : "微调内容";
      const header = `<div class="ws-sub-card-head">
        ${heading("01 基本资料","feather","对应创意工坊第一步，每项均可直接一键复制到工坊表单。")}
        <div class="ws-actions">${action("toggleBasicEdit",toggleLabel,"pencil")}${action("copyInfo","复制全部基本资料","copy")}</div>
      </div>`;
      if (editingBasic) {
        return `<section class="ws-card ws-post-intro">${header}
          <div class="ws-release-fields">${releaseFields.map(releaseField).join("")}</div>
          <details class="ws-detail" ${post.origin_type ? "open" : ""}><summary>署名与出处（选填）</summary><div class="ws-fields">
          ${field("作者署名",input("author",post.author))}${field("作品出处",select("origin_type",{"":"未填写","original":"完全原创","derivative":"二创 / 改编"},post.origin_type))}
          ${post.origin_type==="derivative" ? field("原作与出处",input("origin_source",post.origin_source)) : ""}</div></details>
          <div class="ws-actions ws-card-foot">${action("savePost","保存微调并体检","save",true)}${action("toggleBasicEdit","完成微调","check")}</div></section>`;
      }
      const rows = releaseFields.map(([key, label]) => {
        const val = String(post[key] || "").trim();
        const multiline = key === "summary" || key === "install_notes";
        return `<div class="ws-copy-row">
          <div class="ws-copy-row-head">
            <span class="ws-copy-label">${e(label)}${key === "title" ? " <b>*</b>" : ""}</span>
            ${action("copyField","复制","copy",false,`data-release-field="${key}" aria-label="复制${e(label)}" ${val ? "" : "disabled"}`)}
          </div>
          ${val
            ? (multiline ? `<pre class="ws-copy-value ws-copy-pre">${e(val)}</pre>` : `<p class="ws-copy-value">${e(val)}</p>`)
            : `<p class="ws-copy-empty">${key === "title" ? "尚未填写标题（必填）" : "未填写（选填）"}</p>`}
        </div>`;
      }).join("");
      return `<section class="ws-card ws-post-intro">${header}<div class="ws-copy-list">${rows}</div></section>`;
    }
    function renderTaxonomyCard() {
      const categories = tagSpec.categories || defaultTagSpec.categories;
      const limit = tagSpec.cover_tags_limit || 5;
      const currentCategory = post.category || kindToCategory[post.kind] || "角色";
      const grouped = groupedPresetRows(post.preset_tags);
      const customTags = post.custom_tags || [];
      const coverTags = post.cover_tags || [];
      const overLimit = coverTags.length > limit;
      const toggleLabel = editingTaxonomy ? "收起微调" : "微调内容";
      const header = `<div class="ws-sub-card-head">
        ${heading("02 分类与标签","spark","对照创意工坊 3 大分类与 7 组官方预设标签，直接按组点选搬运。")}
        <div class="ws-actions">${action("toggleTaxonomyEdit",toggleLabel,"pencil")}${action("copyTaxonomy","复制标签清单","copy")}</div>
      </div>`;

      if (editingTaxonomy) {
        const catBtns = categories.map(cat =>
          `<button type="button" class="ws-tag-chip" data-ws-action="setCategory" data-category="${e(cat)}" aria-pressed="${currentCategory === cat}">${e(cat)}</button>`
        ).join("");
        const groupPickers = (tagSpec.preset_tag_groups || []).map(g => {
          const picked = new Set(post.preset_tags?.[g.group] || []);
          return `<div class="ws-tag-group-edit">
            <div class="ws-tag-group-title"><strong>${e(g.group)}</strong><small>${picked.size ? `已选 ${picked.size} 个` : "未选"}</small></div>
            <div class="ws-tag-chips">${g.tags.map(t =>
              `<button type="button" class="ws-tag-chip" data-ws-action="togglePresetTag" data-group="${e(g.group)}" data-tag="${e(t)}" aria-pressed="${picked.has(t)}">${e(t)}</button>`
            ).join("")}</div>
          </div>`;
        }).join("");
        const candidates = allSelectedTags();
        const coverSet = new Set(coverTags);
        const coverPicker = candidates.length
          ? `<div class="ws-tag-chips">${candidates.map(t => {
              const pressed = coverSet.has(t);
              const disabled = !pressed && coverTags.length >= limit;
              return `<button type="button" class="ws-tag-chip ws-cover-chip" data-ws-action="toggleCoverTag" data-tag="${e(t)}" aria-pressed="${pressed}" ${disabled ? "disabled" : ""}>${e(t)}</button>`;
            }).join("")}</div>`
          : `<p class="ws-muted">先在上方勾选预设标签或填写自定义标签，即可直接点选为封面展示标签。</p>`;
        return `<section class="ws-card ws-post-taxonomy">${header}
          <div class="ws-tax-block">
            <span class="ws-copy-label">作品分类 <b>*</b> <small class="ws-muted">（单选，不含系统核心）</small></span>
            <div class="ws-tag-chips">${catBtns}</div>
            ${currentCategory === "扩展" ? `<div class="ws-actions"><button type="button" class="ws-tag-chip" data-ws-action="toggleRaceKind" aria-pressed="${post.kind === "race"}">种族扩展（附《种族概览》校验）</button></div>` : ""}
          </div>
          <div class="ws-tax-block">
            <span class="ws-copy-label">官方 7 组预设标签 <small class="ws-muted">（点击即可勾选或取消）</small></span>
            <div class="ws-tag-groups-edit">${groupPickers}</div>
          </div>
          <div class="ws-tax-block">
            ${field("自定义补充标签（工坊「没有想要的？自己填写」，用顿号或逗号分隔）", input("custom_tags_input", post.custom_tags_input, "例如：银月骑士团、圣杯改编"))}
          </div>
          <div class="ws-tax-block">
            <div class="ws-copy-row-head">
              <span class="ws-copy-label">封面展示标签 <span class="ws-chip" data-level="${overLimit ? "red" : "green"}">${coverTags.length} / ${limit}</span></span>
            </div>
            ${coverPicker}
          </div>
          <div class="ws-actions ws-card-foot">${action("savePost","保存微调并体检","save",true)}${action("toggleTaxonomyEdit","完成微调","check")}</div></section>`;
      }

      const categoryStrip = categories.map(cat =>
        `<span class="ws-cat-pill${currentCategory === cat ? " is-active" : ""}">${e(cat)}</span>`
      ).join("");
      const presetRows = grouped.length
        ? `<div class="ws-preset-guide">${grouped.map(row => `<div class="ws-preset-guide-row">
            <span class="ws-preset-group-badge">${e(row.group)}</span>
            <div class="ws-tag-chips">${row.tags.map(t => `<span class="ws-tag-pill">${e(t)}</span>`).join("")}</div>
          </div>`).join("")}</div>`
        : `<p class="ws-copy-empty">尚未勾选官方 7 组预设标签。可点右上角「微调内容」勾选，或让助手按作品设定补齐。</p>`;
      return `<section class="ws-card ws-post-taxonomy">${header}
        <div class="ws-tax-block">
          <div class="ws-copy-row-head">
            <span class="ws-copy-label">作品分类 <b>*</b></span>
            <small class="ws-muted">到创意工坊直接点选高亮项${post.kind === "race" ? "（含《种族概览》校验）" : ""}</small>
          </div>
          <div class="ws-cat-strip">${categoryStrip}</div>
          ${currentCategory === "扩展" ? `<div class="ws-actions"><button type="button" class="ws-tag-chip" data-ws-action="toggleRaceKind" aria-pressed="${post.kind === "race"}">种族扩展（附《种族概览》校验）</button></div>` : ""}
        </div>
        <div class="ws-tax-block">
          <div class="ws-copy-row-head">
            <span class="ws-copy-label">官方预设标签（按工坊 7 组点选）</span>
            <small class="ws-muted">共 ${flatPresetTags(post.preset_tags).length} 个</small>
          </div>
          ${presetRows}
        </div>
        <div class="ws-tax-block">
          <div class="ws-copy-row-head">
            <span class="ws-copy-label">自定义补充标签（没有想要的？自己填写）</span>
            ${action("copyCustomTags","复制自定义标签","copy",false,customTags.length ? "" : "disabled")}
          </div>
          ${customTags.length
            ? `<div class="ws-tag-chips">${customTags.map(t => `<span class="ws-tag-pill ws-tag-custom">${e(t)}</span>`).join("")}</div>`
            : `<p class="ws-copy-empty">无自定义补充标签</p>`}
        </div>
        <div class="ws-tax-block">
          <div class="ws-copy-row-head">
            <span class="ws-copy-label">封面展示标签 <span class="ws-chip" data-level="${overLimit ? "red" : coverTags.length ? "green" : "yellow"}">${coverTags.length} / ${limit}</span></span>
            ${action("copyCoverTags","复制封面标签","copy",false,coverTags.length ? "" : "disabled")}
          </div>
          ${coverTags.length
            ? `<div class="ws-tag-chips">${coverTags.map(t => `<span class="ws-tag-pill ws-tag-cover">${e(t)}</span>`).join("")}</div>`
            : `<p class="ws-copy-empty">尚未挑选封面展示标签（最多 ${limit} 个）</p>`}
        </div></section>`;
    }
    function renderCoverCard() {
      const available = hasCoverPortrait();
      const preview = available ? coverPreviewSrc() : "";
      if (!available) {
        return `<div class="ws-cover-box ws-cover-empty">
          <div class="ws-cover-meta"><strong>封面图（可选）</strong>
          <p class="ws-muted">当前未关联角色立绘；可在角色页上传立绘，或前往创意工坊自行上传封面图。</p></div>
        </div>`;
      }
      return `<div class="ws-cover-box">
        ${preview ? `<div class="ws-cover-thumb"><img src="${e(preview)}" alt="${e(post.title || "作品")} 封面立绘" loading="lazy" onerror="this.closest('.ws-cover-thumb').hidden=true"></div>` : ""}
        <div class="ws-cover-meta">
          <strong>角色立绘封面图</strong>
          <p class="ws-muted">已检测到关联角色立绘，可一键导出原图作工坊封面，打包 .zip 时也会自动收入。</p>
          <div class="ws-actions">${action("downloadCover","下载立绘作封面","image")}</div>
        </div>
      </div>`;
    }
    function renderSubmissionHub() {
      const targetInfo = describeGuideSelection(guidePick);
      const guidePrompt = buildAssistantSubmissionPrompt(targetInfo);
      const draftCards = submissionDrafts.length
        ? `<div class="ws-sub-draft-list">${submissionDrafts.map(d => {
            const cat = d.category || kindToCategory[d.kind] || "角色";
            const tagCount = (d.preset_tag_count || 0) + (d.custom_tag_count || 0);
            return `<article class="ws-sub-draft-item">
              <div class="ws-sub-draft-main">
                <div class="ws-sub-draft-title">
                  <span class="ws-cat-pill is-active">${e(cat)}</span>
                  <strong>${e(d.title)}</strong>
                </div>
                ${d.summary ? `<p class="ws-muted">${e(d.summary)}</p>` : ""}
                <small class="ws-sub-draft-meta">标签 ${tagCount} 个 · 封面标签 ${d.cover_tag_count || 0}/${tagSpec.cover_tags_limit || 5}${d.has_cover_portrait ? " · 含立绘封面" : ""} · 第 ${d.revision} 版</small>
              </div>
              <div class="ws-actions">${action("openDraftCard","打开搬运台","forward",true,`data-draft-id="${e(d.id)}"`)}</div>
            </article>`;
          }).join("")}</div>`
        : `<p class="ws-muted ws-empty-hint">还没有已备好的投稿草稿。先在左侧选定作品并把口令交给助手，助手备好稿保存后就会直接出现在这里。</p>`;

      return `<div class="ws-sub-hub">
        <section class="ws-card ws-sub-hub-card">
          <div class="ws-kicker">第一步 · 助手备稿</div>
          ${heading("选作品交给助手备稿","chat","选好角色、事件或扩展包，一键复制委托口令给聊天助手，自动整理 01 基本资料、02 分类与标签并完成条目体检。")}
          ${field("选择要投稿的作品", workPickerOptions(guidePick))}
          <div class="ws-sub-prompt-box">
            <div class="ws-actions">
              ${StudioPrompt.button("复制助手备稿口令", guidePrompt)}
              ${targetInfo ? action("quickImportTarget","先直接带入查看","book",false) : ""}
            </div>
            <p class="ws-muted">${targetInfo
              ? `已锁定「${e(targetInfo.title)}」（推荐分类：${e(targetInfo.category)}）。复制口令发给助手后，直接回来点右侧草稿即可一键搬运。`
              : "未选作品也可直接复制口令，在聊天里告诉助手你要投稿哪部作品。"}</p>
          </div>
        </section>
        <section class="ws-card ws-sub-hub-card">
          <div class="ws-kicker">第二步 · 检视与搬运</div>
          ${heading("已备好的投稿草稿","package",submissionDrafts.length ? `共 ${submissionDrafts.length} 份草稿，点击即进入 01 / 02 / 03 一键搬运台。` : "助手保存投稿草稿后，可在这里一键打开预览、复制并下载。")}
          ${draftCards}
          <div class="ws-card-foot ws-sub-hub-foot">
            <span class="ws-muted">想从头自己手动填？</span>
            ${action("newBlankPost","新建空白草稿","pencil")}
          </div>
        </section>
      </div>`;
    }
    function normalizeSubmissionEntry(raw) {
      const base = raw && typeof raw === "object" ? structuredClone(raw) : {};
      return {
        ...base,
        comment: String(base.comment || ""),
        content: String(base.content || ""),
        key: splitKeys(base.key || []),
        keysecondary: splitKeys(base.keysecondary || []),
      };
    }
    function entryDisplayTitle(row, index) {
      return String(row?.comment || "").trim() || `未命名条目 ${index + 1}`;
    }
    function entryKeysPreview(row) {
      const list = splitKeys(row?.key || []);
      if (!list.length) return "无主触发词";
      return list.length > 3 ? `${list.slice(0, 3).join("、")} 等 ${list.length} 词` : list.join("、");
    }
    function entryCharCount(row) {
      return Array.from(String(row?.content || "")).length;
    }
    function renderEntriesCard() {
      const count = post.entries.length;
      const listHtml = count
        ? `<div class="ws-entry-list" data-entry-list>${post.entries.map((row, i) => {
            const title = entryDisplayTitle(row, i);
            const keysList = splitKeys(row?.key || []);
            const keysText = entryKeysPreview(row);
            const chars = entryCharCount(row);
            const isOpen = openEntryIndices.has(i);
            return `<details class="ws-entry-item" data-entry-index="${i}"${isOpen ? " open" : ""}>
              <summary class="ws-entry-summary">
                <div class="ws-entry-summary-main">
                  <span class="ws-entry-caret" aria-hidden="true">▸</span>
                  <span class="ws-entry-seq">#${i + 1}</span>
                  <div class="ws-entry-summary-copy">
                    <strong class="ws-entry-title" data-entry-title="${i}">${e(title)}</strong>
                    <div class="ws-entry-meta">
                      <span class="ws-entry-keys${keysList.length ? "" : " is-empty"}" data-entry-keys="${i}">${e(keysText)}</span>
                      <span class="ws-entry-chars" data-entry-chars="${i}">${chars} 字</span>
                    </div>
                  </div>
                </div>
                <div class="ws-entry-summary-actions">
                  <button type="button" class="studio-action ws-entry-mini-btn" data-ws-action="copyEntryContent" data-entry-index="${i}">${icon("copy", 14)}复制正文</button>
                  <button type="button" class="studio-action ws-entry-mini-btn ws-entry-danger-btn" data-ws-action="removeEntry" data-entry-index="${i}">${icon("trash", 14)}移出</button>
                </div>
              </summary>
              <div class="ws-entry-editor">
                <div class="ws-fields">
                  ${field("条目名称", `<input name="entry_comment" data-entry-index="${i}" data-entry-field="comment" value="${e(row.comment || "")}" placeholder="例如：[DLC][角色] 角色名称">`, true)}
                  ${field("主触发关键词", `<input name="entry_key" data-entry-index="${i}" data-entry-field="key" value="${e(keysList.join("、"))}" placeholder="多个词用顿号或逗号分隔">`)}
                  ${field("次触发关键词", `<input name="entry_keysecondary" data-entry-index="${i}" data-entry-field="keysecondary" value="${e(splitKeys(row.keysecondary || []).join("、"))}" placeholder="选填，多个词用顿号分隔">`)}
                  ${field("条目正文", `<textarea name="entry_content" data-entry-index="${i}" data-entry-field="content" rows="7" placeholder="在此输入或微调该条目的世界书正文…">${e(row.content || "")}</textarea>`, true)}
                </div>
              </div>
            </details>`;
          }).join("")}</div>`
        : `<p class="ws-muted ws-empty-hint ws-entries-empty">当前尚未收录条目，可从上方带入已有作品，或直接新增空白条目。</p>`;
      return `<section class="ws-card ws-post-entries" data-entries-panel>
        <div class="ws-sub-card-head">
          ${heading("已收录条目与正文", "book", "直接查看和编辑本投稿包含的全部条目，支持多条同时展开对比修改。")}
          <span class="ws-chip" data-level="${count ? "green" : "yellow"}">共 ${count} 条</span>
        </div>
        <div class="ws-entries-toolbar">
          <div class="ws-entries-tool-row">
            ${field("从档案或酒馆带入条目", pickList("pick", post.pick, "选择已有档案或酒馆条目"))}
            <div class="ws-actions ws-entries-tool-btns">
              ${action("import", "带入所选条目", "book", false, post.pick ? "" : "disabled")}
              ${action("addBlankEntry", "新增空白条目", "plus")}
            </div>
          </div>
          ${drafts.length ? `<div class="ws-entries-tool-row ws-entries-pack-row">
            ${field("从扩展工程草案带入整包", draftSelector())}
            <div class="ws-actions ws-entries-tool-btns">
              ${action("importPack", "带入草案整包", "branch", false, draftPick ? "" : "disabled")}
            </div>
          </div>` : ""}
        </div>
        ${listHtml}
        <div class="ws-actions ws-card-foot">
          ${action("savePost", "保存条目改动并体检", "save", true)}
        </div>
      </section>`;
    }
    function submission() {
      if (submissionMode === "hub") return renderSubmissionHub();
      const currentCategory = post.category || kindToCategory[post.kind] || "角色";
      const draftOptions = Object.fromEntries([["", "切换其他投稿草稿"], ...submissionDrafts.map(d => [d.id, `${d.title}（${d.category || kindToCategory[d.kind] || "角色"}）`])]);
      const polishPrompt = buildAssistantSubmissionPrompt(null);
      return `<div class="ws-sub-topbar">
        <div class="ws-sub-topbar-title">
          <span class="ws-cat-pill is-active">${e(currentCategory)}</span>
          <strong>${e(post.title || "未命名投稿草稿")}</strong>
          ${post.id ? `<small class="ws-muted">第 ${e(post.revision || 1)} 版</small>` : `<small class="ws-muted">未保存</small>`}
        </div>
        <div class="ws-sub-topbar-actions">
          ${submissionDrafts.length ? `<div class="ws-sub-switcher">${select("quickDraftSwitch", draftOptions, post.id || "")}</div>` : ""}
          ${StudioPrompt.edit(polishPrompt)}
          ${action("backToHub","返回选稿","back")}
          ${post.id ? action("deletePost","删除草稿","trash") : ""}
        </div>
      </div>
      <div class="ws-grid ws-submission"><div class="ws-main ws-stack">
        ${renderBasicCard()}
        ${renderTaxonomyCard()}
      </div><aside class="ws-aside ws-stack"><section class="ws-card ws-upload">
        ${heading("03 上传内容与体检","package","载入即自动体检亮灯，核对无误后直接下载搬运到创意工坊。")}
        <div class="ws-preflight-panel">
          <div class="ws-copy-row-head">
            <span class="ws-copy-label">自动前置体检</span>
            ${action("preflight","重新体检","crest")}
          </div>
          <div data-checks>${checklist()}</div>
        </div>
        <div class="ws-upload-main">${icon("book",26)}<h3>工坊世界书 (.json)</h3><p>下载后，在工坊「03 上传内容」的世界书文件处上传。</p>
        ${action("worldbook_json","下载工坊世界书 (.json)","download",true)}</div>
        ${renderCoverCard()}
        <div class="ws-optional-files">
          <p><b>正则文件（可选）</b><span>如无前端美化正则，工坊上传时留空即可。</span></p>
        </div>
        <div class="ws-actions ws-card-foot">
          ${action("bundle","下载完整投稿包 (.zip)","package",true)}
          ${action("copyTxt","复制正文文本","copy")}
          ${action("downloadTxt","下载正文 (.txt)","download")}
        </div>
      </section>
      ${post.kind === "race" ? raceSection() : ""}</aside>
      ${renderEntriesCard()}</div>`;
    }
    function draw() {
      main.innerHTML = `<section class="ws-suite">${workshopHeader(tab)}
        <div class="ws-panel"><div data-message aria-live="polite"></div>${catalogError ? note(catalogError,"red") : ""}${tab==="submission"?submission():guardrail()}</div></section>`;
      StudioControls.enhanceSelects(main);
    }
    function message(msg,level) { const el=$("[data-message]"); if(el) el.innerHTML = msg ? note(msg,level) : ""; }
    async function getAudit() {
      if (audit.mode === "batch") return {batch:true,title:audit.scope === "dossiers"?"自建档案巡检":"现装 DLC 巡检",report:await api("guardrail/batch",{scope:audit.scope})};
      if (audit.mode === "single" && !audit.pick) throw new Error("请先选择要体检的条目。");
      if (audit.mode === "draft" && !audit.draft.trim()) throw new Error("请先粘贴草稿正文。");
      const body = audit.mode === "single" ? reference(audit.pick) : {content:audit.draft};
      const row = [...catalog.dossiers,...catalog.installed].find(r=>r.sourceRef===audit.pick || r.dossierId===audit.pick);
      return {title:audit.mode==="single"?row?.title:"草稿体检",report:await api("guardrail/audit",body)};
    }
    function scheduleDraft() {
      clearTimeout(draftTimer);
      const version = ++draftVersion;
      if (!audit.draft.trim()) return;
      draftTimer = setTimeout(async()=>{
        try {
          const result = await getAudit();
          if (version!==draftVersion) return;
          audit.result=result; $("[data-results]").innerHTML = auditResults(); StudioControls.enhanceSelects($("[data-results]"));
        } catch (err) { if(version===draftVersion) message(err.message,"red"); }
      },450);
    }
    function scheduleRace() {
      clearTimeout(raceTimer);
      const version = ++raceVersion;
      raceTimer=setTimeout(async()=>{
        try {
          const fields = post.raceMode === "validate"
            ? { raw_line: post.overview_line }
            : {
                lifespan: post.lifespan,
                classification: post.classification,
                traits: post.traits,
                habitat: post.habitat,
                society: post.society,
                weakness: post.weakness,
                positioning: post.positioning,
                habit: post.habit,
                examples: post.examples,
              };
          const r = await api("submission/race-overview",{race_name:stripWsPrefix(post.title),...fields});
          if (version!==raceVersion) return;
          post.race=r;
          if ($("[data-race]")) $("[data-race]").innerHTML=raceResult();
        } catch(err){if(version===raceVersion) message(err.message,"red");}
      },230);
    }
    async function runAutoPreflight() {
      if (tab !== "submission" || submissionMode !== "workbench") return;
      const seq = ++preflightSeq;
      if (!post.entries.length) {
        post.check = null;
        const checksHost = $("[data-checks]");
        if (checksHost) checksHost.innerHTML = note("当前尚未收录条目，带入已有作品或新增空白条目后将自动体检。", "yellow");
        return;
      }
      try {
        const result = await api("submission/preflight", submissionBody());
        if (seq !== preflightSeq || tab !== "submission" || submissionMode !== "workbench") return;
        post.check = result;
        const checksHost = $("[data-checks]");
        if (checksHost) checksHost.innerHTML = checklist();
      } catch (err) {
        if (seq === preflightSeq) {
          const checksHost = $("[data-checks]");
          if (checksHost) checksHost.innerHTML = note(pretty(err.message), "red");
        }
      }
    }
    function hydratePostFromDraft(d) {
      const payload = d.payload || {};
      const kind = d.kind || categoryToKind[d.category] || "character";
      const customTags = splitKeys(payload.custom_tags || []);
      const rawEntries = Array.isArray(payload.entries) && payload.entries.length
        ? payload.entries
        : (payload.entry && typeof payload.entry === "object" && !Array.isArray(payload.entry)
            ? [payload.entry]
            : []);
      const entries = rawEntries.map(normalizeSubmissionEntry);
      if (!entries.length && typeof payload.content === "string" && payload.content.trim()) {
        entries.push(normalizeSubmissionEntry({
          comment: `[DLC][${kinds[kind]}]${stripWsPrefix(payload.title || d.title || "")}`,
          content: payload.content,
          key: payload.keys || [],
          keysecondary: payload.secondary_keys || [],
        }));
      }
      const cleanOriginal = { ...payload };
      if (rawEntries.length) delete cleanOriginal.entry;
      const loaded = {
        ...makeEmptyPost(kind),
        ...payload,
        kind,
        category: d.category || payload.category || kindToCategory[kind] || "角色",
        preset_tags: normalizePresetTags(payload.preset_tags),
        custom_tags: customTags,
        custom_tags_input: customTags.join("、"),
        cover_tags: splitKeys(payload.cover_tags || []),
        cover_portrait_url: String(payload.cover_portrait_url || ""),
        cover_portrait_key: String(payload.cover_portrait_key || ""),
        cover_source_ref: String(payload.cover_source_ref || ""),
        cover_dossier_id: String(payload.cover_dossier_id || ""),
        originalPayload: cleanOriginal,
        id: d.id,
        revision: d.revision,
        title: stripWsPrefix(payload.title || d.title || ""),
        raceMode: payload.overview_line ? "validate" : "generate",
        entries,
        entryRefs: entries.map(() => ""),
      };
      posts[kind] = loaded;
      post = loaded;
      openEntryIndices = new Set();
      submissionPick = d.id;
      submissionMode = "workbench";
      editingBasic = false;
      editingTaxonomy = false;
    }
    function dedupeIncomingUids(existingEntries, incomingEntries) {
      const used = new Set();
      for (const row of existingEntries || []) {
        const val = Number(row?.uid);
        if (Number.isInteger(val) && val >= 0) used.add(val);
      }
      let nextUid = used.size ? Math.max(...used) + 1 : 0;
      const allocate = () => {
        while (used.has(nextUid)) nextUid += 1;
        const chosen = nextUid;
        used.add(chosen);
        nextUid += 1;
        return chosen;
      };
      return (incomingEntries || []).map(row => {
        const copy = normalizeSubmissionEntry(row);
        const rawUid = row?.uid;
        const parsedUid = rawUid !== null && rawUid !== undefined && rawUid !== "" ? Number(rawUid) : NaN;
        if (Number.isInteger(parsedUid) && parsedUid >= 0 && !used.has(parsedUid)) {
          copy.uid = parsedUid;
          used.add(parsedUid);
        } else {
          copy.uid = allocate();
        }
        return copy;
      });
    }
    async function resolveExpansionEntriesForSubmission(expDraft) {
      const sourceEntries = Array.isArray(expDraft?.resolvedEntries) && expDraft.resolvedEntries.length
        ? expDraft.resolvedEntries
        : (expDraft?.entries || []);
      const linkMetaKeys = [
        "linkMode", "linkedDossierId", "linkedBranchId", "linkedRevision",
        "sourceSha", "linkedKind", "linkedTitle", "linkedAt",
      ];
      return Promise.all(sourceEntries.map(async raw => {
        const item = raw && typeof raw === "object" ? structuredClone(raw) : {};
        if (!Array.isArray(expDraft?.resolvedEntries) && item.linkMode === "reference" && item.linkedDossierId) {
          try {
            const res = await api("entry", null, {
              dossierId: item.linkedDossierId,
              branchId: item.linkedBranchId || "main",
            });
            if (res?.entry && typeof res.entry === "object") {
              const preservedUid = item.uid;
              Object.assign(item, res.entry);
              if (preservedUid !== undefined && preservedUid !== null) item.uid = preservedUid;
            }
          } catch {
            // 源档案若已不可读则保留扩展内现有快照
          }
        }
        for (const metaKey of linkMetaKeys) delete item[metaKey];
        return item;
      }));
    }
    function importEntries(entries, title, ref = "", portraitMeta = null) {
      if (ref && post.entryRefs.includes(ref)) {
        const existingIdx = post.entryRefs.indexOf(ref);
        if (existingIdx >= 0) openEntryIndices.add(existingIdx);
        submissionMode = "workbench";
        draw();
        message("这条材料已在条目清单中，已为你展开查看。", "yellow");
        return;
      }
      const incoming = dedupeIncomingUids(post.entries, entries || []);
      if (!incoming.length) throw new Error("所选作品暂无可带入的世界书条目。");
      const startIndex = post.entries.length;
      post.entries.push(...incoming);
      post.entryRefs.push(...incoming.map(() => ref));
      openEntryIndices.add(startIndex);
      if (!post.title) post.title = stripWsPrefix(title);
      if (portraitMeta) {
        if (portraitMeta.portraitUrl) post.cover_portrait_url = portraitMeta.portraitUrl;
        if (portraitMeta.portraitKey) post.cover_portrait_key = portraitMeta.portraitKey;
        if (portraitMeta.sourceRef) post.cover_source_ref = portraitMeta.sourceRef;
        if (portraitMeta.dossierId) post.cover_dossier_id = portraitMeta.dossierId;
      }
      post.pick = "";
      post.check = post.built = null;
      submissionMode = "workbench";
      draw();
      message(`已带入 ${incoming.length} 条目到清单。`, "green");
      if (post.kind === "race") scheduleRace();
      runAutoPreflight();
    }
    function submissionBody() {
      const {title,author,summary,origin_type,origin_source,version,install_notes,discord_url,category,
        preset_tags,custom_tags,cover_tags,cover_portrait_url,cover_portrait_key,cover_source_ref,cover_dossier_id}=post;
      const race = post.kind !== "race"
        ? {}
        : post.raceMode === "validate"
          ? { overview_line: post.overview_line }
          : {
              lifespan: post.lifespan,
              classification: post.classification,
              traits: post.traits,
              habitat: post.habitat,
              society: post.society,
              weakness: post.weakness,
              positioning: post.positioning,
              habit: post.habit,
              examples: post.examples,
            };
      const entries = post.entries.map(normalizeSubmissionEntry);
      const basePayload = { ...(post.originalPayload || {}) };
      delete basePayload.entry;
      return {
        kind:post.kind,
        payload:{
          ...basePayload,
          title:stripWsPrefix(title),author,summary,origin_type,origin_source,...race,version,install_notes,discord_url,
          category:category || kindToCategory[post.kind] || "角色",
          preset_tags:normalizePresetTags(preset_tags),
          custom_tags:splitKeys(custom_tags),
          cover_tags:splitKeys(cover_tags),
          cover_portrait_url:cover_portrait_url || "",
          ...(cover_portrait_key ? {cover_portrait_key} : {}),
          ...(cover_source_ref ? {cover_source_ref} : {}),
          ...(cover_dossier_id ? {cover_dossier_id} : {}),
          entries,
        },
      };
    }
    function inputChanged(el) {
      const name=el.name;
      if (!name || el.closest("dialog")) return;
      if(name==="guidePick"){guidePick=el.value;draw();return;}
      if(name==="quickDraftSwitch"){
        if(!el.value)return;
        api("submission/draft",null,{id:el.value}).then(d=>{
          hydratePostFromDraft(d);draw();runAutoPreflight();
        }).catch(err=>message(pretty(err.message),"red"));
        return;
      }
      if(name==="submissionPick"){submissionPick=el.value;draw();return;}
      if(name==="draftPick"){draftPick=el.value;draw();return;}
      if (tab==="guardrail") {
        audit[name]=el.value;
        if(name==="filter"){ $("[data-results]").innerHTML=auditResults(); StudioControls.enhanceSelects($("[data-results]")); return; }
        audit.result=null; $("[data-results]").innerHTML="";
        if(name==="draft") scheduleDraft();
      } else if(tab==="expansion") {
        pack[name]=name==="type" ? normalizePackType(el.value) : el.value;changed();
      } else {
        if (el.dataset.entryField && el.dataset.entryIndex != null) {
          const idx = Number(el.dataset.entryIndex);
          const row = post.entries[idx];
          if (!row) return;
          const prop = el.dataset.entryField;
          if (prop === "comment") {
            row.comment = el.value;
            const titleNode = main.querySelector(`[data-entry-title="${idx}"]`);
            if (titleNode) titleNode.textContent = entryDisplayTitle(row, idx);
          } else if (prop === "content") {
            row.content = el.value;
            const charsNode = main.querySelector(`[data-entry-chars="${idx}"]`);
            if (charsNode) charsNode.textContent = `${entryCharCount(row)} 字`;
          } else if (prop === "key") {
            row.key = splitKeys(el.value);
            const keysNode = main.querySelector(`[data-entry-keys="${idx}"]`);
            if (keysNode) {
              keysNode.textContent = entryKeysPreview(row);
              keysNode.classList.toggle("is-empty", row.key.length === 0);
            }
          } else if (prop === "keysecondary") {
            row.keysecondary = splitKeys(el.value);
          }
          if (post.check || post.built) {
            post.check = post.built = null;
            const checksHost = $("[data-checks]");
            if (checksHost) checksHost.innerHTML = note("条目已微调，点击「保存条目改动并体检」或「重新体检」刷新结论。", "");
          }
          return;
        }
        if (name === "custom_tags_input") {
          post.custom_tags_input = el.value;
          post.custom_tags = splitKeys(el.value);
          return;
        }
        post[name] = el.value;
        if (name === "pick") { const btn = $('[data-ws-action="import"]'); if (btn) btn.disabled = !post.pick; return; }
        if (post.check || post.built) {
          post.check = post.built = null;
          const checksHost = $("[data-checks]");
          if (checksHost) checksHost.innerHTML = note("内容已微调，点击「保存微调并体检」或「重新体检」刷新结论。", "");
        }
        if (name === "origin_type") draw();
        if (post.kind === "race" && ["title","lifespan","classification","traits","habitat","society","weakness","positioning","habit","examples","overview_line"].includes(name)) scheduleRace();
      }
    }
    main.addEventListener("input",ev=>{if(ev.target.matches("textarea,input:not([type=checkbox])"))inputChanged(ev.target);});
    main.addEventListener("toggle",ev=>{
      const detail=ev.target;
      if(detail.hasAttribute("data-targets-detail")){targetsOpen=detail.open;return;}
      if(detail.hasAttribute("data-skeleton-detail")){skeletonOpen=detail.open;return;}
      if(detail.matches(".ws-entry-item[data-entry-index]")){
        const idx = Number(detail.dataset.entryIndex);
        if (Number.isInteger(idx)) {
          if (detail.open) openEntryIndices.add(idx);
          else openEntryIndices.delete(idx);
        }
        return;
      }
      if(!detail.open || !detail.hasAttribute("data-report"))return;
      const content=detail.lastElementChild;
      if(!content.childElementCount)content.innerHTML=reportBody(audit.result.report.results[Number(detail.dataset.report)],audit.filter);
    },true);
    main.addEventListener("change",ev=>{
      if(ev.target.matches("select"))inputChanged(ev.target);
      if(ev.target.hasAttribute("data-enable")){
        pack.entries[Number(ev.target.dataset.enable)].disable=!ev.target.checked;changed();draw();
      }
    });
    async function run(key,el) {
      if(key==="addFirstEntry"){syncPackForm();edit(-1);return;}
      if(key==="newDraft" || key==="loadDraft"){
        if(dirty && !await confirmChoice(main,"离开当前草案","未保存的修改会丢失。","继续"))return;
        pack = key==="newDraft" ? emptyPack() : hydratePack(await api("expansion/draft",null,{id:draftPick}));
        targetsOpen = Boolean(pack.disable_targets || pack.replace_targets);
        skeletonOpen = false;
        draftPick=pack.id || "";dirty=false;draw();return;
      }
      if(key==="deleteDraft"){
        if(!draftPick)return;
        const target = drafts.find(d => d.id === draftPick);
        const label = target?.name || "未命名草案";
        if(!await confirmChoice(main,"删除草案",`确定删除本地草案「${label}」？删除后无法撤销。`,"确认删除")){message("");return;}
        const deletedId = draftPick;
        const payload = {id: deletedId};
        if(pack.id === deletedId && pack.revision != null) payload.expectedRevision = pack.revision;
        const remove = () => api("expansion/draft/delete", payload);
        await (window.StudioSync ? StudioSync.withWrite(["expansions"], remove) : remove());
        drafts = (await api("expansion/drafts")).drafts;
        if(pack.id === deletedId){pack = emptyPack();dirty = false;targetsOpen = false;}
        draftPick = pack.id && drafts.some(d => d.id === pack.id) ? pack.id : "";
        draw();message(`已删除草案「${label}」。`,"green");return;
      }
      if(key==="saveDraft" || key==="saveAs"){
        syncPackForm();
        const {scan,verification,...data}=pack;
        data.type = normalizePackType(data.type);
        data.disable_targets = joinTargets(data.disable_targets);
        data.replace_targets = joinTargets(data.replace_targets);
        if(key==="saveAs"){delete data.id;delete data.revision;}
        const write = () => api("expansion/draft",data);
        const saved = await (window.StudioSync ? StudioSync.withWrite(["expansions"], write) : write());
        pack.id=saved.id;pack.revision=saved.revision;pack.disable_targets=joinTargets(saved.disable_targets);pack.replace_targets=joinTargets(saved.replace_targets);dirty=false;draftPick=saved.id;
        drafts=(await api("expansion/drafts")).drafts;
        draw();message("草案已保存。","green");return;
      }
      if(key==="collect"){
        const choices = catalog.dossiers.filter(row=>["character","event"].includes(row.kind)).map(row=>[row.dossierId,row.title]);
        const d=modal(main,"收编本地角色或事件草稿",choices.length ? `<form>${field("选择草稿",select("pick",Object.fromEntries(choices),choices[0][0]))}<button type="submit" class="studio-action">${icon("plus")}加入条目目录</button><p role="status"></p></form>` : note("还没有可收编的角色或事件草稿。"));
        const form=d.querySelector("form");
        if(form) form.onsubmit=async ev=>{
          ev.preventDefault();const submit=form.querySelector('button[type="submit"]');submit.disabled=true;
          try{
            const r=await api("entry",null,reference(form.elements.pick.value));
            let uid=pack.entries.reduce((n,row)=>Math.max(n,Number(row.uid)||0),0);
            for(const entry of r.entries?.length ? r.entries : [r.entry]) pack.entries.push({...entry,uid:++uid});
            syncOrder();changed();d.close();draw();message("已加入目录，保存草案后生效。","green");
          } catch(err){form.querySelector('[role="status"]').textContent=pretty(err.message);submit.disabled=false;}
        };
        return;
      }
      if(key==="manageEntries"){entryManager();return;}
      if(key==="manageGroups"){groupDialog();return;}
      if(key==="remove"){
        const i=Number(el.dataset.index), row=pack.entries[i];
        if(!await confirmChoice(main,"删除条目",`从目录移除「${row.comment}」？`,"删除条目"))return;
        delete pack.entryGroups[row.uid];pack.entries.splice(i,1);changed();draw();return;
      }
      if(key==="up" || key==="down"){
        const i=Number(el.dataset.index), j=i+(key==="up"?-1:1);
        if(!pack.entries[j] || pinnedRole(pack.entries[i]) || pinnedRole(pack.entries[j]))return;
        [pack.entries[i],pack.entries[j]]=[pack.entries[j],pack.entries[i]];
        syncOrder();
        changed();draw();return;
      }
      if(key==="mode"){
        clearTimeout(draftTimer);++draftVersion;
        audit.mode=el.dataset.value;audit.result=null;audit.filter="all";audit.levelFilter="all";draw();return;
      }
      if(key==="auditLevel"){
        audit.levelFilter=el.dataset.value || "all";
        const host=$("[data-results]");
        if(host){host.innerHTML=auditResults();StudioControls.enhanceSelects(host);}
        return;
      }
      if(key==="audit"){
        clearTimeout(draftTimer);++draftVersion;
        audit.levelFilter="all";
        audit.result=await getAudit();draw();return;
      }
      if(key==="tiers"){
        baseline ||= await api("guardrail/baseline");modal(main,"七阶生命层级标尺",tierBody());return;
      }
      if(key==="edit"){edit(Number(el.dataset.index));return;}
      if(key==="scaffold"){
        syncPackForm();
        if(!pack.name.trim())throw new Error("按参考骨架生成空框架前，请先填写暂定的扩展包名称（后续随时可改）。");
        if((pack.entries.length || pack.groups.length) && !await confirmChoice(main,"重新生成目录","这会替换本页已编排的条目。","替换当前目录")){message("");return;}
        const kind = normalizePackType(pack.type);
        const s=await api("expansion/scaffold",{name:pack.name,type:kind,summary:pack.summary,region_name:pack.region_name,
          disable_targets:splitKeys(pack.disable_targets),replace_targets:splitKeys(pack.replace_targets)});
        pack.type=kind;
        pack.entries=s.entries;pack.entryGroups=Object.fromEntries(s.order_plan.map(row=>[row.uid,sections[row.role] || "其他条目"]));
        pack.groups=[...new Set(Object.values(pack.entryGroups))];dirty=true;
        pack.scan=null;pack.verification=s.ejs_validation;draw();return;
      }
      if(["scan","apply","verify","exportPack"].includes(key)){
        syncPackForm();
        const body={name:pack.name,entries:pack.entries,preserve_directory:true,
          disable_targets:splitKeys(pack.disable_targets),replace_targets:splitKeys(pack.replace_targets)};
        if(key==="exportPack"){
          pack.scan ||= await api("expansion/scan",body);
          if(pack.scan.summary.candlc_critical_count){
            draw();
            const detail=pack.scan.findings.filter(f=>f.dimension==="candlc_protocol" && f.severity==="critical").map(f=>pretty(f.detail)).join("；");
            if(!await confirmChoice(main,"确认覆盖扩展战斗协议核心规则",detail,"按扩展规则导出"))return;
            body.allow_candlc_override=true;
          }
          await download("expansion/export",body,body.name+".json");modal(main,"装回酒馆",StudioPrompt.installSteps());return;
        }
        const result=await api("expansion/"+key,body);
        if(key==="scan")pack.scan=result;
        if(key==="verify")pack.verification=result;
        if(key==="apply"){dirty ||= result.applied;pack.entries=result.entries;pack.scan=result.scan;pack.verification=result.ejs_validation;}
        draw();if(key==="apply")message(result.applied===false ? result.message : "防冲突指令已写入当前扩展包。",result.applied===false?"yellow":"green");return;
      }
      if(key==="openDraftCard"){
        const id=el.dataset.draftId;
        if(!id)return;
        const d=await api("submission/draft",null,{id});
        hydratePostFromDraft(d);draw();
        if(post.kind==="race")scheduleRace();
        runAutoPreflight();return;
      }
      if(key==="quickImportTarget"){
        const target=describeGuideSelection(guidePick);
        if(!target)throw new Error("请先在下拉框中选定一部作品。");
        if(target.type==="pack"){
          const draft=await api("expansion/draft",null,{id:target.id});
          const resolvedEntries=await resolveExpansionEntriesForSubmission(draft);
          if(!resolvedEntries.length)throw new Error("这份扩展草案还没有条目。");
          post=posts.expansion=makeEmptyPost("expansion");
          post.summary=draft.summary||"";
          importEntries(resolvedEntries,stripWsPrefix(draft.name),"pack:"+draft.id);return;
        }
        const selectorObj=target.type==="dossier"?{dossierId:target.id,branchId:target.branchId||"main"}:{sourceRef:target.ref};
        const r=await api("entry",null,selectorObj);
        const kind=r.kind && kinds[r.kind] ? r.kind : target.kind;
        post=posts[kind]=makeEmptyPost(kind);
        post.pick=target.type==="dossier"?(target.branchId && target.branchId!=="main" ? `dossier:${target.id}:${target.branchId}` : target.id):target.ref;
        importEntries(r.entries?.length?r.entries:[r.entry],stripWsPrefix(r.title.replace(/^(\[[^\]]+\])+/u,"")||r.title),post.pick,{
          portraitUrl:r.portraitUrl||target.portraitUrl,portraitKey:r.portraitKey||target.portraitKey,
          sourceRef:r.sourceRef||"",dossierId:r.dossierId||"",
        });return;
      }
      if(key==="newBlankPost"){
        post=posts.character=makeEmptyPost("character");
        openEntryIndices = new Set();
        submissionMode="workbench";editingBasic=true;editingTaxonomy=false;
        draw();return;
      }
      if(key==="backToHub"){
        submissionMode="hub";editingBasic=false;editingTaxonomy=false;
        submissionDrafts=(await api("submission/drafts")).drafts;
        draw();return;
      }
      if(key==="deletePost"){
        if(!post.id)return;
        const label=post.title||"未命名投稿";
        if(!await confirmChoice(main,"删除投稿草稿",`确定删除投稿草稿「${label}」？删除后无法撤销。`,"确认删除")){message("");return;}
        await api("submission/draft/delete",{id:post.id,expectedRevision:post.revision});
        submissionDrafts=(await api("submission/drafts")).drafts;
        post=posts.character=makeEmptyPost("character");
        submissionMode="hub";draw();message(`已删除投稿草稿「${label}」。`,"green");return;
      }
      if(key==="toggleBasicEdit"){editingBasic=!editingBasic;draw();return;}
      if(key==="toggleTaxonomyEdit"){
        if(editingTaxonomy) post.custom_tags=splitKeys(post.custom_tags_input);
        editingTaxonomy=!editingTaxonomy;draw();return;
      }
      if(key==="setCategory"){
        const nextCat=el.dataset.category;
        if(!nextCat || !(tagSpec.categories || defaultTagSpec.categories).includes(nextCat))return;
        post.category=nextCat;
        if(nextCat==="角色") post.kind="character";
        else if(nextCat==="事件") post.kind="event";
        else if(post.kind!=="race") post.kind="expansion";
        post.check=post.built=null;draw();return;
      }
      if(key==="togglePresetTag"){
        const group=el.dataset.group, tag=el.dataset.tag;
        if(!group || !tag)return;
        post.preset_tags=normalizePresetTags(post.preset_tags);
        const list=post.preset_tags[group] ||= [];
        const idx=list.indexOf(tag);
        if(idx>=0){
          list.splice(idx,1);
          if(!list.length) delete post.preset_tags[group];
          post.cover_tags=post.cover_tags.filter(t=>t!==tag || post.custom_tags.includes(t));
        }else list.push(tag);
        post.check=post.built=null;draw();return;
      }
      if(key==="toggleCoverTag"){
        const tag=el.dataset.tag;
        if(!tag)return;
        const limit=tagSpec.cover_tags_limit || 5;
        const idx=post.cover_tags.indexOf(tag);
        if(idx>=0) post.cover_tags.splice(idx,1);
        else if(post.cover_tags.length>=limit){message(`封面展示标签最多只能选 ${limit} 个。`,"yellow");return;}
        else post.cover_tags.push(tag);
        post.check=post.built=null;draw();return;
      }
      if(key==="toggleRaceKind"){
        clearTimeout(raceTimer);++raceVersion;
        const nextKind=post.kind==="race"?"expansion":"race";
        post.kind=nextKind;
        post.category="扩展";
        posts[nextKind]=post;
        post.check=post.built=null;
        draw();
        if(nextKind==="race")scheduleRace();
        return;
      }
      if(key==="kind"){
        clearTimeout(raceTimer);++raceVersion;post=posts[el.dataset.value];draw();
        if(post.kind==="race")scheduleRace();return;
      }
      if(key==="raceMode"){post.raceMode=el.dataset.value;post.check=post.built=post.race=null;draw();scheduleRace();return;}
      if (key === "addBlankEntry") {
        const nextIdx = post.entries.length;
        const [blankEntry] = dedupeIncomingUids(post.entries, [{ comment: "", content: "", key: [], keysecondary: [] }]);
        post.entries.push(blankEntry);
        post.entryRefs.push("");
        openEntryIndices.add(nextIdx);
        post.check = post.built = null;
        draw();
        main.querySelector(`.ws-entry-item[data-entry-index="${nextIdx}"] input[data-entry-field="comment"]`)?.focus();
        return;
      }
      if (key === "copyEntryContent") {
        const idx = Number(el.dataset.entryIndex);
        const row = post.entries[idx];
        if (!row || !String(row.content || "").trim()) {
          message("该条目的正文目前为空，暂无可复制内容。", "yellow");
          return;
        }
        await StudioControls.copyText(row.content);
        message(`已复制「${entryDisplayTitle(row, idx)}」的正文内容。`, "green");
        return;
      }
      if (key === "removeEntry") {
        const idx = Number(el.dataset.entryIndex);
        if (!Number.isInteger(idx) || idx < 0 || idx >= post.entries.length) return;
        const removedTitle = entryDisplayTitle(post.entries[idx], idx);
        post.entries.splice(idx, 1);
        post.entryRefs.splice(idx, 1);
        const nextOpen = new Set();
        for (const openIdx of openEntryIndices) {
          if (openIdx < idx) nextOpen.add(openIdx);
          else if (openIdx > idx) nextOpen.add(openIdx - 1);
        }
        openEntryIndices = nextOpen;
        post.check = post.built = null;
        draw();
        message(`已移出「${removedTitle}」。`, "");
        runAutoPreflight();
        return;
      }
      if(key==="import"){
        if(!post.pick)throw new Error("请先选择一条档案或酒馆条目。");
        const r=await api("entry",null,reference(post.pick));
        if(!post.entries.length && r.kind && kinds[r.kind]){
          post.kind=r.kind;
          post.category=kindToCategory[r.kind] || post.category;
          posts[r.kind]=post;
        }
        importEntries(r.entries?.length ? r.entries : [r.entry],stripWsPrefix(r.title.replace(/^(\[[^\]]+\])+/u,"") || r.title),post.pick,{
          portraitUrl:r.portraitUrl||"",portraitKey:r.portraitKey||"",sourceRef:r.sourceRef||"",dossierId:r.dossierId||"",
        });return;
      }
      if(key==="importPack"){
        const draft=await api("expansion/draft",null,{id:draftPick});
        const resolvedEntries=await resolveExpansionEntriesForSubmission(draft);
        if(!resolvedEntries.length)throw new Error("这份草案还没有条目。");
        importEntries(resolvedEntries,stripWsPrefix(draft.name),"pack:"+draft.id);return;
      }
      if(key==="loadPost"){
        const d=await api("submission/draft",null,{id:submissionPick});
        if(post.title || post.entries.length){
          if(!await confirmChoice(main,"打开投稿草稿","将用已保存的稿件替换当前稿件。","打开草稿"))return;
        }
        hydratePostFromDraft(d);draw();
        if(post.kind==="race")scheduleRace();
        runAutoPreflight();return;
      }
      const body=submissionBody();
      if(key==="savePost"){
        const saved=await api("submission/draft",{...body,...(post.id?{id:post.id,expectedRevision:post.revision}:{})});
        post.id=saved.id;post.revision=saved.revision;post.category=saved.category;submissionPick=saved.id;
        editingBasic=false;editingTaxonomy=false;
        submissionDrafts=(await api("submission/drafts")).drafts;
        draw();message("已保存投稿草稿，正在刷新体检…","green");
        await runAutoPreflight();return;
      }
      if(key==="preflight"){
        if(!post.entries.length){message("当前尚未收录条目，请先带入已有作品或新增空白条目。","yellow");return;}
        post.check=await api("submission/preflight",body);draw();return;
      }
      if(key==="copyField" || key==="copyInfo") {
        const cleanFieldValue = name => {
          const raw = String(post[name] ?? "");
          return name === "title" ? stripWsPrefix(raw) : raw;
        };
        const fields = key === "copyField" ? releaseFields.filter(([name]) => name === el.dataset.releaseField) : releaseFields;
        const value = key === "copyField"
          ? cleanFieldValue(fields[0][0])
          : fields.filter(([name]) => cleanFieldValue(name).trim())
              .map(([name,label]) => label + "：" + cleanFieldValue(name).trim()).join("\n\n");
        if (!value?.trim()) {message("这项资料目前为空。"); return;}
        await StudioControls.copyText(value);
        message(key === "copyField" ? fields[0][1] + "已复制。" : "基本资料已复制。","green");return;
      }
      if(key==="copyRaceLine"){
        const line = String(post.race?.line || "").replace(/\r?\n+$/g, "");
        if(!line.trim()){message("当前还没有可用的种族概览单行，请先填写寿命/分类与特质。","yellow");return;}
        await StudioControls.copyText(line);
        message("已复制种族概览单行。","green");return;
      }
      if(key==="copyRaceSetvar"){
        const snippet = String(post.race?.setvar_snippet || "").trim();
        if(!snippet){message("当前还没有可复制的 setvar 挂载片段。","yellow");return;}
        await StudioControls.copyText(snippet);
        message("已复制 setvar 动态挂载片段。","green");return;
      }
      if(key==="copyCustomTags"){
        if(!post.custom_tags.length){message("当前没有自定义补充标签。");return;}
        await StudioControls.copyText(post.custom_tags.join("、"));
        message("自定义补充标签已复制。","green");return;
      }
      if(key==="copyCoverTags"){
        if(!post.cover_tags.length){message("当前没有封面展示标签。");return;}
        await StudioControls.copyText(post.cover_tags.join("、"));
        message("封面展示标签已复制。","green");return;
      }
      if(key==="copyTaxonomy"){
        const lines=[`作品分类：${post.category || kindToCategory[post.kind] || "角色"}`];
        for(const row of groupedPresetRows(post.preset_tags)) lines.push(`${row.group}：${row.tags.join("、")}`);
        if(post.custom_tags.length) lines.push(`自定义补充标签：${post.custom_tags.join("、")}`);
        if(post.cover_tags.length) lines.push(`封面展示标签：${post.cover_tags.join("、")}`);
        await StudioControls.copyText(lines.join("\n"));
        message("分类与标签清单已复制。","green");return;
      }
      if(key==="copyTxt"){
        if(!post.entries.length){message("当前尚未收录条目，请先带入已有作品或新增空白条目。","yellow");return;}
        const built=await api("submission/build",body);
        if(!built.primary_txt_content?.trim()){message("当前没有可复制的正文内容。","yellow");return;}
        await StudioControls.copyText(built.primary_txt_content);
        message("已复制去标记后的干净正文文本。","green");return;
      }
      if(key==="downloadTxt"){
        if(!post.entries.length){message("当前尚未收录条目，请先带入已有作品或新增空白条目。","yellow");return;}
        post.check=await api("submission/preflight",body);
        draw();
        if(!post.check.ready){message("请先按体检结果修正阻断项。","red");return;}
        await download("submission/export",{...body,format:"txt"},(post.title||"作品")+".txt");
        message("正文文本 (.txt) 已生成。","green");return;
      }
      if(key==="downloadCover"){
        const cleanTitle = stripWsPrefix(post.title) || "作品";
        await download("submission/cover",{
          id:post.id||undefined,title:cleanTitle,
          dossierId:post.cover_dossier_id||undefined,
          sourceRef:post.cover_source_ref||undefined,
          payload:body.payload,
        },cleanTitle+"-封面.png");
        message("角色立绘封面图已下载。","green");return;
      }
      if(["worldbook_json","bundle"].includes(key)){
        if(!post.entries.length){message("当前尚未收录条目，请先带入已有作品或新增空白条目。","yellow");return;}
        post.check=await api("submission/preflight",body);
        draw();
        if (!post.check.ready) {message("请按投稿前体检结果补齐材料。","red");return;}
        const json = key === "worldbook_json";
        await download(json ? "submission/worldbook-json" : "submission/export",{...body,format:key},(post.title||"作品")+(json?".json":".zip"));
        message("投稿文件已生成。","green");
      }
    }
    main.addEventListener("click",async ev=>{
      const el=ev.target.closest("[data-ws-action]");
      if(!el || el.disabled || (el.tagName==="A" && (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey)))return;
      ev.preventDefault();
      if(el.closest("summary")) ev.stopPropagation();
      if(busy)return;
      const key=el.dataset.wsAction;
      const panel=$(".ws-panel");
      busy=true;panel.inert=true;main.setAttribute("aria-busy","true");
      try{
        if(["scaffold","scan","apply","verify","audit","preflight","worldbook_json","import","exportPack","bundle","downloadCover","downloadTxt","openDraftCard","quickImportTarget"].includes(key))message("正在处理，请稍候…");
        await run(key,el);
      }catch(err){message(pretty(err.message),"red");}
      finally{busy=false;panel.inert=false;main.removeAttribute("aria-busy");}
    });
    StudioPage.title(tab==="expansion"?"扩展工坊":StudioControls.workshopTools.find(tool => tool.key === tab).name);
    if (tab === "expansion") {
      const watcher = window.StudioSync?.watch({
        scopes: ["expansions", "preferences"],
        isDirty: () => dirty || busy,
        onRefresh: async ({canCommit, force}) => {
          const id = pack.id;
          const latest = (await api("expansion/drafts")).drafts;
          const stillExists = id && latest.some(draft => draft.id === id);
          const current = stillExists ? await api("expansion/draft", null, {id}) : null;
          if (!canCommit() || busy || id !== pack.id) return false;
          const preserveTransient = Boolean(current && current.id === pack.id && current.revision === pack.revision);
          const prevScan = preserveTransient ? pack.scan : null;
          const prevVerification = preserveTransient ? pack.verification : null;
          if (current || id || force) {
            pack = hydratePack(current);
            if (preserveTransient) {
              pack.scan = prevScan;
              pack.verification = prevVerification;
            }
          }
          dirty = false;
          if (!latest.some(draft => draft.id === draftPick)) {
            draftPick = latest.find(draft => !drafts.some(old => old.id === draft.id))?.id || "";
          }
          drafts = latest;
          draw();
        },
      });
      await watcher?.ready;
    }
    try {
      catalog=await api("catalog");
      if(tab!=="guardrail")drafts=(await api("expansion/drafts")).drafts;
      if(tab==="submission"){
        try {
          const remoteSpec=await api("submission/tag-spec");
          if(remoteSpec && Array.isArray(remoteSpec.preset_tag_groups)) tagSpec=remoteSpec;
        } catch {}
        submissionDrafts=(await api("submission/drafts")).drafts;
        const draftId=ctx.route.get("draft");
        const pick=ctx.route.get("pick");
        if(draftId){
          const isSubmissionDraft = submissionDrafts.some(row => row.id === draftId);
          if(isSubmissionDraft){
            const d=await api("submission/draft",null,{id:draftId});
            hydratePostFromDraft(d);
          }else{
            let expDraft = null;
            try{
              expDraft = await api("expansion/draft",null,{id:draftId});
            }catch{}
            if(expDraft && Array.isArray(expDraft.entries)){
              const resolvedEntries = await resolveExpansionEntriesForSubmission(expDraft);
              post=posts.expansion=makeEmptyPost("expansion");
              post.summary=expDraft.summary||"";
              if(resolvedEntries.length){
                importEntries(resolvedEntries,stripWsPrefix(expDraft.name),"pack:"+expDraft.id);
              }else{
                post.title=stripWsPrefix(expDraft.name||"");
                submissionMode="workbench";
              }
            }else{
              const d=await api("submission/draft",null,{id:draftId});
              hydratePostFromDraft(d);
            }
          }
        }else if(pick){
          const r=await api("entry",null,reference(pick));
          const kind=r.kind && kinds[r.kind] ? r.kind : "character";
          post=posts[kind]=makeEmptyPost(kind);post.pick=pick;
          importEntries(r.entries?.length?r.entries:[r.entry],r.title.replace(/^(\[[^\]]+\])+/u,"")||r.title,pick,{
            portraitUrl:r.portraitUrl||"",portraitKey:r.portraitKey||"",sourceRef:r.sourceRef||"",dossierId:r.dossierId||"",
          });
        }
      }
      if(tab==="expansion" && ctx.route.get("draft")){pack=hydratePack(await api("expansion/draft",null,{id:ctx.route.get("draft")}));draftPick=pack.id;}
    } catch(err){catalogError=pretty(err.message);}
    draw();
    if(tab==="submission" && submissionMode==="workbench"){
      if(post.kind==="race") scheduleRace();
      runAutoPreflight();
    }
  }

  let auditObserver = null;
  let auditSeq = 0;
  window.addEventListener("pagehide", () => {
    auditObserver?.disconnect();
    auditObserver = null;
  });

  function buildAuditDialogBody(report, findings) {
    const scaleRef = report.scale_reference && typeof report.scale_reference === "object" ? report.scale_reference : null;
    const checkedScale = report.checkedTierScale && typeof report.checkedTierScale === "object" ? report.checkedTierScale : null;
    const rawPaths = report.checkedPaths ?? report.checked_paths;
    const pathList = Array.isArray(rawPaths) ? rawPaths.filter(Boolean) : [];
    const pathCount = pathList.length || (Number.isInteger(report.mvu_paths_checked) ? report.mvu_paths_checked : 0);

    let scaleBlock = `<p class="ws-muted">已对照官方世界书《生命层级与社会阶级》（uid=62）核对寿元、飞行与社会位格。</p>`;
    if (typeof report.checkedTierScale === "string" && report.checkedTierScale.trim()) {
      scaleBlock = `<p class="ws-muted">${e(pretty(report.checkedTierScale.trim()))}</p>`;
    } else if (scaleRef || checkedScale) {
      const rawName = String(scaleRef?.tier_name || checkedScale?.tierName || checkedScale?.name || "").replace("_", " · ");
      const tierTag = !rawName && Number.isInteger(checkedScale?.detectedTier) ? `第 ${checkedScale.detectedTier} 层级` : rawName;
      const levelTag = Number.isInteger(checkedScale?.detectedLevel) ? `Lv.${checkedScale.detectedLevel}` : "";
      const bits = [
        [tierTag, levelTag].filter(Boolean).join(" "),
        scaleRef?.lifespan_bonus ? `非长生种寿元参考：${scaleRef.lifespan_bonus}` : "",
        scaleRef?.social_anchor || "",
      ].filter(Boolean);
      if (bits.length) scaleBlock = `<p class="ws-muted">${e(pretty(bits.join(" · ")))}</p>`;
    }

    const mvuBlock = pathList.length
      ? `<p class="ws-muted">已对照官方世界书《变量更新规则》（uid=7）核验 ${pathList.length} 条变量路径：</p>
         <ul class="ws-audit-paths">${pathList.map(p => `<li><code>${e(String(p))}</code></li>`).join("")}</ul>`
      : pathCount > 0
        ? `<p class="ws-muted">已对照官方世界书《变量更新规则》（uid=7）核验 ${pathCount} 条变量路径，书写位置全部符合规则。</p>`
        : `<p class="ws-muted">已对照官方世界书《变量更新规则》（uid=7）核对，本条目未发现异常变量写入。</p>`;

    if (!findings.length) {
      return `
        <div class="ws-audit-pass-banner">
          <span class="ws-audit-check" aria-hidden="true">✓</span>
          <div>
            <strong>叙事与变量核验通过</strong>
            <p>未发现寿元位格冲突或变量路径拼写异常。</p>
          </div>
        </div>
        <section class="ws-audit-basis">
          <h3>核验依据与范围</h3>
          <div class="ws-audit-basis-item"><h4>生命层级标尺（官方世界书 uid=62）</h4>${scaleBlock}</div>
          <div class="ws-audit-basis-item"><h4>变量更新规则（官方世界书 uid=7）</h4>${mvuBlock}</div>
        </section>`;
    }
    return `
      <p class="ws-source">核验依据：官方世界书《生命层级与社会阶级》（uid=62）、《变量更新规则》（uid=7）</p>
      ${scaleBlock}
      <div class="ws-audit-findings">${findings.map(finding).join("")}</div>`;
  }

  function openAuditDialog(root, report, findings, trigger) {
    const title = findings.length ? `叙事与变量体检 · 发现 ${findings.length} 处` : "叙事与变量体检 · 无异常";
    const dialog = modal(root, title, buildAuditDialogBody(report, findings));
    dialog.classList.add("ws-audit-dialog");
    dialog.addEventListener("click", event => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) {
        dialog.close();
      }
    });
    dialog.addEventListener("close", () => {
      if (trigger?.isConnected) trigger.focus({ preventScroll: true });
    }, { once: true });
  }

  for(const view of ["workshop-suite","workshop","expansions"]) ext.registerView(view,mount);
  ext.onAfterRender(async ctx=>{
    auditObserver?.disconnect();
    auditObserver = null;
    const token = ++auditSeq;
    const {main,view,route,dossierId,branchId}=ctx;
    if(view==="workshop-suite")return;
    const sourceRef=route.get("sourceRef");
    if(!sourceRef && !dossierId)return;
    if(sourceRef){
      if(!StudioReader.isWorldbookReference(sourceRef) || !main.querySelector(".character-panel,.reading-copy"))return;
      if(!main.querySelector(".character-page-heading")){
        try {
          const selected=await api("entry",null,{sourceRef});
          if(token !== auditSeq)return;
          if(!["event","character"].includes(selected.kind))return;
        }catch{return;}
      }
    }else if(!main.querySelector(".dossier-heading"))return;

    let report;
    try {
      const body = sourceRef
        ? { sourceRef, includeCombat: false }
        : { dossierId, branchId, includeCombat: false };
      report = await api("guardrail/audit", body);
    } catch {
      return;
    }
    if (token !== auditSeq || !main.isConnected) return;

    const findings = (report?.findings || []).filter(item => item?.category !== "combat");
    const hasRed = findings.some(item => item?.level === "red" || item?.severity === "error");
    const level = findings.length ? (hasRed ? "red" : "yellow") : "green";

    function mountBadge() {
      if (!main.isConnected || main.querySelector("[data-ws-audit]")) return;
      const heading = main.querySelector(".page-heading, .dossier-heading");
      if (!heading) return;
      const pill = document.createElement("button");
      pill.type = "button";
      pill.dataset.wsAudit = "";
      pill.dataset.wsAuditLevel = level;
      pill.setAttribute("aria-haspopup", "dialog");
      if (!findings.length) {
        pill.className = "ws-audit-pill ws-audit-ok";
        pill.textContent = "✓ 叙事与变量无异常";
      } else {
        pill.className = "ws-audit-pill ws-audit-alert";
        pill.textContent = hasRed
          ? `发现 ${findings.length} 处叙事/变量异常`
          : `发现 ${findings.length} 处叙事/变量提醒`;
      }
      pill.addEventListener("click", () => openAuditDialog(document.body, report, findings, pill));

      const metaLine = heading.querySelector("p.quiet") || heading.querySelector("p");
      if (metaLine) {
        metaLine.classList.add("ws-audit-meta-host");
        metaLine.append(pill);
      } else {
        const row = document.createElement("div");
        row.className = "ws-audit-inline-row";
        row.append(pill);
        heading.append(row);
      }
    }

    mountBadge();
    if (sourceRef || dossierId) {
      auditObserver = new MutationObserver(() => {
        if (token !== auditSeq || !main.isConnected) {
          auditObserver?.disconnect();
          return;
        }
        mountBadge();
      });
      auditObserver.observe(main, { childList: true });
    }
  });
})();
