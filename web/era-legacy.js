(() => {
  "use strict";

  const activeMounts = new WeakMap();
  const controls = window.StudioControls;
  const fallbackEsc = value => String(value ?? "").replace(/[&<>"']/g, ch => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[ch]);
  const icon = (name, size = 16) => window.StudioIcons ? window.StudioIcons.icon(name, size) : "";
  const advTabs = { audit: ["冲突与 Token 透视", "sandbox"], export: ["开关编排与导出", "panel"] };
  const fates = { posthumous: "已故后日谈", legend: "在世传奇 NPC", servant: "英灵从者" };
  const modes = { coexist: "增量共存", surgical_replace: "局部替换", disable_event: "停用旧条" };
  const layers = { L0: "控制", L1: "时代总纲", L2: "地域与风闻", L3: "前代主角" };
  const sourceKinds = {
    summary_worldbook: ["总结世界书", "book"],
    acu_db: ["数据库", "sandbox"],
  };
  const threadKinds = { foreshadowing: "未回收伏笔", promise: "未履约约定" };
  const importanceLevels = {
    high: ["高", "red"],
    高: ["高", "red"],
    critical: ["极高", "red"],
    medium: ["中", "yellow"],
    中: ["中", "yellow"],
    low: ["低", "green"],
    低: ["低", "green"],
  };
  const projectTasks = {
    revise: ["继续修编本编年", "请读取世代档案与史稿，和我商定领地兴衰、人物结局与未竟伏笔，再把定稿保存到本编年。"],
    audit: ["核对冲突与常驻 Token", "请读取冲突与 Token 账单，与我核对旧条处置和常驻总纲。"],
    probes: ["设计试测探针对话", "请根据条目与触发词，设计应该命中和应该避开的对话；保存为本编年的探针并核对实际结果。"],
    new_entry: ["起草新增史稿条目", "和我一起起草新的史稿条目，确认后保存到当前世代。"],
    next_gen: ["叠加下一代（配跨度与归宿）", ""],
  };
  const isAssistantProbe = item => item && item.source === "agent";
  const arr = value => Array.isArray(value) ? value : [];
  const isNoStatSave = src => Boolean(src && src.save_id && src.has_stat_data === false);
  const firstAvailableSourceIndex = sources => {
    const idx = arr(sources).findIndex(src => !isNoStatSave(src));
    return idx >= 0 ? idx : 0;
  };
  const sourceNames = { official_worldbook: "官方世界书", primary_dlc: "现装 DLC", candlc_framework: "canDLC" };
  const levelName = { green: "通过", yellow: "留意", red: "需修正" };

  function sourceList(catalog) {
    const saves = arr(catalog.saves);
    const sources = [];
    for (const p of arr(catalog.protagonists)) {
      const bound = saves.filter(s => s.protagonist_id === p.protagonist_id || (p.save_id && s.save_id === p.save_id));
      if (bound.length) bound.forEach(s => sources.push({ ...p, ...s, protagonist_id: p.protagonist_id }));
      else sources.push(p);
    }
    for (const s of saves) if (!sources.some(item => item.save_id === s.save_id)) sources.push(s);
    return sources;
  }

  function readable(value) {
    if (value == null) return "";
    if (Array.isArray(value)) return value.map(readable).filter(Boolean).join("、");
    if (typeof value !== "object") return String(value);
    return [value.name || value.title, value.hint || value.resolution || value.status || value.summary || value.description]
      .filter(Boolean).map(String).join(" · ");
  }

  function delegationHintFromPreview(preview) {
    const gens = arr(preview?.project?.generations);
    const gen = gens[gens.length - 1];
    if (!gen) return "";
    const parts = [];
    const srcs = arr(gen.narrative_sources);
    if (srcs.length) parts.push("已探查来源：" + srcs.map(x => `${x.label || x.kind}（${x.detail || (x.count + " 条")}）`).join("；"));
    const chronCount = arr(gen.narrative_chronicle).length;
    const threadCount = arr(gen.open_threads).length;
    if (chronCount || threadCount) parts.push(`含 ${chronCount} 段自由叙事经历、${threadCount} 项未竟伏笔与约定`);
    return parts.length ? " " + parts.join("，") + "。" : "";
  }

  function delegationText(source, projectId, years, fate, extraHint = "") {
    const destination = projectId ? "请接续已有编年 " + projectId + " 的下一代" : "请新建一份后世编年";
    return `${destination}。前代主控「${source.name}」，档案编号：${source.protagonist_id || "未绑定"}，酒馆存档编号：${source.save_id || "未绑定"}。时间跨度 +${years} 年${fates[fate] ? "，主角归宿为" + fates[fate] : ""}。请先读取前代遗产、自由叙事经历与未竟事件/伏笔，和我讨论后世因果，再起草符合世界书规则的条目。${extraHint || ""}`;
  }

  function projectPrompt(project, task) {
    return `后世编年《${project.title}》（编号 ${project.chronicle_id}）。${task}`;
  }

  function defaultRequestFactory(signal) {
    const extCtx = window.StudioExtensions?.getContext?.();
    if (extCtx?.request) {
      return (path, opts = {}) => extCtx.request(path, { ...opts, signal: opts.signal || signal });
    }
    return async (path, { body, params, signal: reqSignal } = {}) => {
      const qs = params ? "?" + new URLSearchParams(Object.entries(params).filter(([, v]) => v != null && v !== "")).toString() : "";
      const init = body !== undefined
        ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: reqSignal || signal }
        : { cache: "no-store", signal: reqSignal || signal };
      const response = await fetch("/api/studio/" + path + qs, init);
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        const err = new Error(data.error || "请求失败，请重试。");
        err.status = response.status;
        throw err;
      }
      return data;
    };
  }

  async function mount(container, opts = {}) {
    if (!container) return { unmount() {}, refresh: async () => {} };
    const previous = activeMounts.get(container);
    if (previous) previous.unmount();

    const embedded = Boolean(opts?.embedded);
    const externalSignal = opts?.signal || null;
    if (externalSignal?.aborted) return { unmount() {}, refresh: async () => {} };

    const life = new AbortController();
    const { signal } = life;
    const extCtx = window.StudioExtensions?.getContext?.();
    const esc = typeof opts?.esc === "function" ? opts.esc : (extCtx?.esc || fallbackEsc);
    const rawRequest = typeof opts?.request === "function" ? opts.request : defaultRequestFactory(signal);
    const route = opts?.route instanceof URLSearchParams
      ? opts.route
      : new URLSearchParams(typeof opts?.route === "string" ? opts.route : location.search);

    function request(action, reqOpts) {
      const mergedOpts = { ...(reqOpts || {}), signal };
      const send = () => rawRequest("era-legacy/" + action, mergedOpts);
      const isWrite = action === "save" || action === "delete" || (action === "extract" && reqOpts?.body?.persist === true);
      return window.StudioSync && isWrite ? StudioSync.withWrite(["era_legacy"], send) : send();
    }

    const button = (action, label, glyph, value = "", classes = "", extraAttrs = "") =>
      `<button type="button" class="studio-action ${classes}" data-era="${action}" data-value="${esc(value)}"${extraAttrs ? " " + extraAttrs : ""}>${icon(glyph)}${esc(label)}</button>`;
    const note = text => `<p class="era-note">${esc(text)}</p>`;
    const select = (field, label, options, current) =>
      `<select data-field="${field}" aria-label="${esc(label)}">${options.map(([key, name]) => `<option value="${esc(key)}"${String(key) === String(current) ? " selected" : ""}>${esc(name)}</option>`).join("")}</select>`;
    const toggle = (field, label, checked) =>
      `<label class="era-toggle"><input type="checkbox" data-field="${field}" ${checked ? "checked" : ""}><span>${esc(label)}</span></label>`;
    const badge = (text, level = "") => `<span class="era-badge ${esc(level)}">${esc(text)}</span>`;
    const sectionHead = (name, content = "") => `<header class="era-head"><h3>${esc(name)}</h3>${content}</header>`;

    function deeds(value) {
      const text = readable(value);
      const parts = text.trim().replace(/[;；]\s*$/, "").split(/[;；](?=\s*\[[^\]\r\n]+\]\s*[:：])/u);
      const pairs = parts.map(part => /^\s*\[([^\]\r\n]+)\]\s*[:：]\s*([\s\S]*)$/u.exec(part));
      if (pairs.length < 2 || pairs.some(pair => !pair)) return `<p class="era-prose">${esc(text)}</p>`;
      return `<dl class="era-deeds">${pairs.map(([, label, detail]) => `<div><dt>${esc(label)}</dt><dd>${esc(detail)}</dd></div>`).join("")}</dl>`;
    }

    function onboardingView(open) {
      return `<details class="era-onboarding" data-onboarding${open ? " open" : ""}>
        <summary>${icon("history", 16)}<strong>3 步读懂后世编年</strong><small>只读预览前代档案 → 与助手多轮共创精修 → 按需微调并导出二周目世界书</small></summary>
        <ol class="era-steps">
          <li><span class="era-step-no" aria-hidden="true">①</span><div><b>只读预览前代存档</b><p>先看看前代留下的领地、经历、未竟伏笔与约定。</p></div></li>
          <li><span class="era-step-no" aria-hidden="true">②</span><div><b>正式建档并与聊天助手多轮修编</b><p>通过页面底栏委托口令浮窗和助手商定时间跨度、人物结局与伏笔收束，持续打磨合规史稿。</p></div></li>
          <li><span class="era-step-no" aria-hidden="true">③</span><div><b>按需展开高级微调，一键导出二周目纯世界书</b><p>核对常驻预算、触发探针与旧条处置，导出纯世界书挂入下一周目。</p></div></li>
        </ol>
      </details>`;
    }

    function sourceSummaryText(enabled, files, counts) {
      const enabledLabels = Object.entries(sourceKinds)
        .filter(([key]) => enabled.includes(key))
        .map(([key, [label]]) => {
          const count = counts?.[key]?.count;
          return Number.isInteger(count) ? `${label}（${count} 条）` : label;
        });
      const parts = [enabledLabels.length ? `已启用 ${enabledLabels.join(" + ")}` : "仅读取存档状态面板"];
      if (files.length) parts.push(`含 ${files.length} 个本地文件`);
      return parts.join(" · ");
    }

    function sourceOptions(state, index, { standalone = false } = {}) {
      const settings = state.sourceOptions.get(index);
      const enabled = settings?.enabled ?? Object.keys(sourceKinds);
      const files = settings?.files || [];
      const summaryText = sourceSummaryText(enabled, files, settings?.counts);
      const isOpen = Boolean(state.openSourceOptions?.has(index));
      return `<details class="era-source-options${standalone ? " era-source-options--standalone" : ""}" data-source-options="${index}"${isOpen ? " open" : ""}>
        <summary class="era-source-options-summary">
          <span class="era-source-options-head">${icon("book", 14)}<strong>数据来源：</strong><span class="era-source-options-brief">${esc(summaryText)}</span></span>
          <span class="era-source-options-caret" aria-hidden="true">▾</span>
        </summary>
        <div class="era-source-options-body" role="group" aria-label="数据来源">
          <div class="era-source-switches">${Object.entries(sourceKinds).map(([key, [label]]) => {
            const count = settings?.counts?.[key]?.count;
            return `<label><input type="checkbox" data-source-kind="${key}" ${enabled.includes(key) ? "checked" : ""}>
              <span>${label}${Number.isInteger(count) ? ` · ${count} 条` : ""}</span></label>`;
          }).join("")}</div>
          <div class="era-source-import-row">
            <label class="studio-action era-file-import">${icon("plus", 14)}<span>导入本地 .json / .jsonl</span><input type="file" multiple accept=".json,.jsonl" data-source-files></label>
            ${files.map((file, i) => button("remove-import", file.filename, "close", i, "era-imported")).join("")}
          </div>
        </div>
      </details>`;
    }

    function sourcesView(state, hasProject, creatingMode = "") {
      const sources = state.sources;
      const headingText = creatingMode === "add-source" ? "叠加下一代存档 · 选择前代记录" : "从前代存档起草";
      const introText = creatingMode === "add-source"
        ? "在当前编年上续接下一周目（不会覆盖既有世代）。可先只读预览多源遗产，再通过底栏委托浮窗让助手起草接力。"
        : "严格只读扫描前代主控与酒馆存档（绝不改动原存档）。先点「只读预览存档遗产」核对前代经历，也可随时在底栏打开委托口令浮窗交给助手起草。";
      return `<section class="era-sheet">${sectionHead(headingText, hasProject ? button("cancel-source", "返回编年", "back") : "")}
        ${note(introText)}
        <div class="era-sources">${sources.map((src, i) => {
          const noStat = isNoStatSave(src);
          const isPicked = !noStat && state.selectedSourceIndex === i;
          const metaParts = [
            src.world_time,
            noStat ? "" : (src.life_tier_label || (src.life_tier && "第 " + src.life_tier + " 层级")),
            noStat ? "" : (src.level && "Lv." + src.level),
          ]
            .map(v => String(v ?? "").trim())
            .filter(v => v && v !== "—" && v !== "-");
          const locationText = String(src.current_location ?? "").trim();
          return `<article class="era-source${isPicked ? " is-selected" : ""}${noStat ? " is-disabled" : ""}"${noStat ? ' aria-disabled="true" style="opacity:.62"' : ""}>
            <div class="era-source-name">${icon(src.save_id ? "tavern" : "dossier", 23)}<h4>${esc(src.name || "未命名主控")}</h4>${noStat ? badge("尚无主角面板") : ""}</div>
            ${metaParts.length ? `<div class="era-save-meta">${metaParts.map(text => `<span class="era-save-meta-item">${esc(text)}</span>`).join('<span class="era-meta-dot" aria-hidden="true">·</span>')}</div>` : ""}
            ${locationText && locationText !== "—" ? `<div class="era-save-location">${esc(locationText)}</div>` : ""}
            ${src.save_id ? `<small class="era-save-filename" title="${esc(src.chat_file || src.save_title || src.save_id)}">${esc(src.chat_file || src.save_title || src.save_id)}</small>` : ""}
            ${noStat ? note("纯原版存档尚无主角状态面板，请先在酒馆完成首轮推进或改选其他存档。") : ""}
            ${arr(src.legacy_snapshots).length ? note("功成归档 · " + src.legacy_snapshots.map(r => r.name || r.title || r.dossier_id).filter(Boolean).join("、")) : ""}
            ${noStat ? "" : sourceOptions(state, i)}
            <div class="era-actions">
              ${button("preview", "只读预览存档遗产", "book", i, "era-primary", noStat ? "disabled" : "")}
              ${sources.length > 1 ? button("pick-source", isPicked ? "已选为起草源" : "选为起草源", "compass", i, isPicked ? "is-picked" : "", noStat ? "disabled" : "") : ""}
            </div>
          </article>`;
        }).join("") || note("尚未发现可接力的主控或酒馆存档。")}</div></section>`;
    }

    function sourceTraceView(sources, { compact = false, showEmpty = false } = {}) {
      const list = arr(sources).filter(item => Object.hasOwn(sourceKinds, item.kind));
      if (!list.length) {
        if (!showEmpty) return "";
        return `<div class="era-source-trace era-source-trace--empty" data-era-source-trace>
          <div class="era-source-trace-head">${icon("book", 14)}<strong>多源叙事溯源</strong><span class="era-meta-dot" aria-hidden="true">·</span><span class="era-note">未命中总结世界书或数据库，当前仅依据存档最新状态面板提取。</span></div>
        </div>`;
      }
      return `<div class="era-source-trace${compact ? " era-source-trace--compact" : ""}" data-era-source-trace>
        <div class="era-source-trace-head">${icon("book", 14)}<strong>多源叙事溯源</strong><span class="era-meta-dot" aria-hidden="true">·</span><small>共接入 ${list.length} 处只读来源</small></div>
        <div class="era-source-trace-items">${list.map(item => {
          const [kindLabel, glyph] = sourceKinds[item.kind] || ["自由叙事", "book"];
          const tone = item.kind === "acu_db" ? "blue" : item.kind === "summary_worldbook" ? "green" : "";
          return `<div class="era-source-chip">
            <div class="era-source-chip-top">${icon(glyph, 13)}<span class="era-source-tag ${tone}">${esc(kindLabel)}</span><b>${esc(item.label || kindLabel)}</b><span class="era-meta-dot" aria-hidden="true">·</span><span class="era-source-count">${esc(item.count ?? 0)} 条</span>${item.detail ? `<span class="era-meta-dot" aria-hidden="true">·</span><small>${esc(item.detail)}</small>` : ""}</div>
          </div>`;
        }).join("")}</div>
      </div>`;
    }

    function narrativeChronicleView(items, { defaultOpen = false } = {}) {
      const list = arr(items);
      if (!list.length) return "";
      const first = list[0];
      const lead = [first.time_span, first.title || first.summary].filter(Boolean).join(" · ");
      return `<details class="era-facts era-facts--chronicle" data-era-chronicle${defaultOpen ? " open" : ""}>
        <summary>自由叙事经历<small>${list.length} 段 · ${esc(lead)}</small></summary>
        <ol class="era-chronicle-list">${list.map(row => {
          const [kindLabel] = sourceKinds[row.source] || ["叙事记录"];
          const sourceTone = row.source === "acu_db" ? "blue" : row.source === "summary_worldbook" ? "green" : "";
          const trail = [
            row.code ? `<span class="era-code">${esc(row.code)}</span>` : "",
            row.time_span ? `<span class="era-time">${esc(row.time_span)}</span>` : "",
            row.location ? `<span class="era-loc">${esc(row.location)}</span>` : "",
          ].filter(Boolean).join('<span class="era-meta-dot" aria-hidden="true">·</span>');
          return `<li class="era-chronicle-item">
            <div class="era-chronicle-meta">
              <span class="era-source-tag ${sourceTone}">${esc(kindLabel)}</span>
              ${trail}
            </div>
            <p class="era-chronicle-summary">${esc(row.summary || row.title || "")}</p>
            ${row.participants ? `<small class="era-chronicle-actors">参与：${esc(row.participants)}</small>` : ""}
          </li>`;
        }).join("")}</ol>
      </details>`;
    }

    function openThreadsView(items, { defaultOpen = false } = {}) {
      const list = arr(items);
      if (!list.length) return "";
      const fCount = list.filter(x => x.kind === "foreshadowing").length;
      const pCount = list.filter(x => x.kind === "promise").length;
      const counts = [fCount ? `伏笔 ${fCount}` : "", pCount ? `约定 ${pCount}` : ""].filter(Boolean).join(" · ");
      return `<details class="era-facts era-facts--threads" data-era-threads${defaultOpen ? " open" : ""}>
        <summary>未竟伏笔与约定<small>${list.length} 项${counts ? "（" + counts + "）" : ""} · ${esc(list[0].title || list[0].detail || "")}</small></summary>
        <ul class="era-thread-list">${list.map(row => {
          const kindText = threadKinds[row.kind] || "未竟线索";
          const kindTone = row.kind === "foreshadowing" ? "blue" : "yellow";
          const [impText, impLevel] = importanceLevels[String(row.importance || "").toLowerCase()] || [row.importance || "常规", ""];
          const metaTrail = [
            `<span class="era-meta-tone ${esc(impLevel)}">重要度 ${esc(impText)}</span>`,
            row.status ? `<span class="era-meta-status">${esc(row.status)}</span>` : "",
            row.id ? `<span class="era-code">${esc(row.id)}</span>` : "",
          ].filter(Boolean).join('<span class="era-meta-dot" aria-hidden="true">·</span>');
          return `<li class="era-thread-item">
            <div class="era-thread-head">
              <span class="era-source-tag ${kindTone}">${esc(kindText)}</span>
              <b>${esc(row.title || "未命名线索")}</b>
              <span class="era-thread-meta">${metaTrail}</span>
            </div>
            ${row.parties ? `<small class="era-thread-parties">涉及双方：${esc(row.parties)}</small>` : ""}
            ${row.detail ? `<p class="era-thread-detail">${esc(row.detail)}</p>` : ""}
            ${row.source ? `<small class="era-thread-source">信息来源：${esc(row.source)}</small>` : ""}
          </li>`;
        }).join("")}</ul>
      </details>`;
    }

    function generationCard(g, rows, { yearText, readOnly = false, isSnapshot = false, genIndex = 0, expandNarrative = false } = {}) {
      const factBlocks = [
        ["领地与遗产", g.assets_snapshot],
        ["已完成大事", g.completed_events],
        ["未竟大事", g.unresolved_events_resolutions],
        ["同伴寿元", g.companion_lifespan_hints],
      ].map(([label, items]) => {
        const list = arr(items).map(readable).filter(Boolean);
        return list.length ? `<details class="era-facts"><summary>${label}<small>${list.length} 项 · ${esc(list[0])}</small></summary><ul>${list.map(t => `<li>${esc(t)}</li>`).join("")}</ul></details>` : "";
      }).join("");
      const chips = rows.map((r, j) => {
        if (readOnly) return button("preview-read", r.title || "史稿草案", "book", r.entry_id);
        return button(isSnapshot ? "snapshot" : "read", r.title || "条目原文", "book", isSnapshot ? genIndex + "." + j : r.entry_id);
      }).join("");
      return `<article class="era-generation">
        <div class="era-head"><p class="era-year">${esc(yearText || g.source_time)}</p>${fates[g.fate_mode] ? badge(fates[g.fate_mode]) : ""}</div>
        <h3>${esc(g.protagonist_name || "前代主角")}</h3>
        <p class="era-headline">${esc(g.headline || "")}</p>
        ${g.deeds_summary && g.deeds_summary !== g.headline ? deeds(g.deeds_summary) : ""}
        ${!readOnly ? sourceTraceView(g.narrative_sources, { compact: true }) : ""}
        ${factBlocks}
        ${narrativeChronicleView(g.narrative_chronicle, { defaultOpen: expandNarrative })}
        ${openThreadsView(g.open_threads, { defaultOpen: expandNarrative })}
        ${chips ? `<div class="era-draft-chips">${readOnly ? `<span class="era-draft-label">初始史稿草案只读速览（共 ${rows.length} 条）</span>` : ""}<div class="era-actions era-chips">${chips}</div></div>` : ""}
      </article>`;
    }

    function previewView(s) {
      const pv = s.preview;
      const p = pv.project;
      const gens = arr(p.generations);
      const gen = gens[gens.length - 1] || {};
      const ordinal = gen.gen_index ?? gens.length;
      const previewRows = arr(p.entries).filter(x => x.generation_index === ordinal);
      const year = [gen.era_name || p.era_name, gen.current_year && gen.current_year + " 年"].filter(Boolean).join(" ");
      const isAdd = pv.mode === "add-source";
      const commitLabel = isAdd ? "正式叠加到当前编年" : "正式创建为编年工程";
      const bannerNote = isAdd
        ? `当前为向《${s.project?.title || p.title}》叠加第 ${ordinal} 代的只读预演，确认收录后才会保存这代史稿。`
        : "当前仅在浏览器内存里展示本次多源提取结果，未向本机磁盘写入任何编年文件，也绝不改动酒馆原存档。确认后可正式建档，或从底栏打开委托口令浮窗交给助手起草。";
      return `<section class="era-preview-banner" data-era-preview-banner>
        <div class="era-preview-banner-top">
          <div class="era-preview-heading">
            <h2>${esc(isAdd ? "叠加下一代 · 存档遗产预览" : "存档遗产 · 只读预览")}</h2>
            ${badge("只读预览 · 未建档（尚未保存）", "blue era-preview-badge")}
          </div>
          <div class="era-actions">
            ${button("exit-preview", "返回选择存档", "back")}
            ${button("commit-preview", commitLabel, "branch", "", "era-primary")}
          </div>
        </div>
        <p class="era-note">${esc(bannerNote)}</p>
      </section>
      ${sourceOptions(s, pv.sourceIndex, { standalone: true })}
      ${sourceTraceView(gen.narrative_sources, { showEmpty: true })}
      <ol class="era-timeline era-timeline--preview">
        <li>
          <div class="era-date"><b>第 ${esc(ordinal)} 代</b><span>预演相隔 ${esc(gen.years_elapsed)} 年</span></div>
          ${generationCard(gen, previewRows, { yearText: year, readOnly: true, expandNarrative: true })}
        </li>
      </ol>`;
    }

    function timeline(project) {
      const generations = arr(project.generations);
      const latestGen = generations[generations.length - 1];
      const discussHint = latestGen?.fate_mode === "discuss"
        ? `<p class="era-note" data-era-fate-hint>可在聊天中告知助手编排前代归宿与经过年数，或通过底栏「委托口令与实时预览」生成口令。</p>`
        : "";
      return `<div class="era-head era-guide"><p>从官方纪年起，沿时间轴翻阅每一代留下的人与事、多源经历与未竟因果。</p></div>
        ${discussHint}
        <ol class="era-timeline"><li class="era-baseline"><div class="era-date">官方基线</div><div><h3>复兴纪元 488 年</h3></div></li>
        ${generations.map((g, i) => {
          const ordinal = g.gen_index ?? i + 1;
          const history = arr(g.entry_snapshots);
          const current = arr(project.entries).filter(x => x.generation_index === ordinal);
          const rows = history.length && i < generations.length - 1 ? history : current.length ? current : history;
          const isSnapshot = rows === history;
          const year = [g.era_name || project.era_name, g.current_year && g.current_year + " 年"].filter(Boolean).join(" ");
          return `<li><div class="era-date"><b>第 ${esc(ordinal)} 代</b><span>相隔 ${esc(g.years_elapsed)} 年</span></div>
            ${generationCard(g, rows, { yearText: year, readOnly: false, isSnapshot, genIndex: i, expandNarrative: false })}</li>`;
        }).join("")}</ol>`;
    }

    function keywords(row, field, label) {
      const keys = arr(row[field]);
      return `<div class="era-keywords"><span>${label}</span><div>${keys.map(k =>
        `<button class="era-key" type="button" data-era="remove-key" data-key="${field}" data-value="${esc(k)}" aria-label="移除${label} ${esc(k)}">${esc(k)} ${icon("close", 11)}</button>`).join("")}
        <input data-key-add="${field}" aria-label="添加${label}，按回车确认" placeholder="添加${label} ↵"></div></div>`;
    }

    function arrangeRow(row, state) {
      const disposition = state.bindings.get(row.entry_id) || [];
      const renaming = state.renameId === row.entry_id;
      const strategyTip = "常驻每轮必读较占 Token，按词触发仅聊到关键词时注入";
      return `<div class="era-arrange-row" data-entry="${esc(row.entry_id)}">
        <div class="era-head"><div class="era-entry-heading">
        ${renaming ? `<form data-form="rename" data-id="${esc(row.entry_id)}"><input name="title" aria-label="条目标题" required value="${esc(row.title)}"><button class="studio-action">保存标题</button>${button("cancel-rename", "取消", "back")}</form>` : button("read", row.title, "book", row.entry_id, "era-title-link")}
        ${badge(row.constant ? "常驻注入（蓝灯）" : "按词触发（绿灯）", row.constant ? "blue era-state" : "green era-state")}
        ${badge(row.tokens + " Token", "era-token")}${(disposition.length ? disposition : ["增量共存"]).map(label => badge(label)).join("")}</div>
        ${toggle("enabled", "启用条目", row.enabled)}</div>
        <div class="era-key-stack">${keywords(row, "key", "主词")}${keywords(row, "keysecondary", "次词")}</div>
        <div class="era-settings">${toggle("selective", "严格次词匹配", row.selective)}
        <label class="era-toggle era-strategy" title="${strategyTip}"><span class="era-strategy-title">触发策略</span><input type="checkbox" data-field="constant" aria-label="触发策略：切换常驻注入与按词触发" ${row.constant ? "checked" : ""}><span class="era-strategy-label ${row.constant ? "blue" : "green"}">${row.constant ? "常驻注入（蓝灯）" : "按词触发（绿灯）"}</span><small class="era-strategy-tip">${strategyTip}</small></label>
        <label class="era-toggle" title="开启后，本条不会被其他条目正文带出，也不会从正文带出其他条目。"><input type="checkbox" data-field="prevent_recursion" aria-describedby="era-recursion-note" ${row.prevent_recursion && row.exclude_recursion ? "checked" : ""}>防递归保护</label>
        <label>排序 <input type="number" step="1" data-field="order" aria-label="条目排序" value="${esc(row.order)}"></label>
        <div class="era-row-tools">${button("rename", "改名", "pencil", row.entry_id)}${row.layer === "L1_era_anchor" ? "" : button("delete-entry", "删除条目", "close", row.entry_id)}</div></div>
        </div>`;
    }

    function bill(tokens = {}) {
      const level = tokens.level || "green";
      return `<div class="era-budget ${esc(level)}"><div class="era-head"><h3>时代总纲常驻预算</h3>${badge(levelName[level] || "待核对", level)}</div>
        <p><strong>${esc(tokens.l1_tokens ?? "—")}</strong> Token</p>
        <meter aria-label="时代总纲常驻 Token" min="0" low="600" high="900" optimum="0" max="${Math.max(1000, Number(tokens.l1_tokens) || 0)}" value="${Number(tokens.l1_tokens) || 0}"></meter>
        <div class="era-budget-scale"><span>600 以内精简</span><span>超过 900 建议压缩</span></div>
        <small>全部常驻条目合计 ${esc(tokens.constant_tokens ?? "—")} Token</small></div>`;
    }

    function arrangement(s) {
      const p = s.project;
      const bindings = new Map();
      const add = (id, label) => {
        if (!bindings.has(id)) bindings.set(id, []);
        if (!bindings.get(id).includes(label)) bindings.get(id).push(label);
      };
      for (const row of arr(p.entries)) {
        const replacing = row.override_mode === "surgical_replace";
        if (!replacing && row.override_mode !== "disable_event") continue;
        for (const item of arr(row.target_directives?.[replacing ? "replace_targets" : "disable_targets"])) {
          const tag = typeof item === "string" ? item : item.directive_tag;
          add(row.entry_id, replacing ? `替换 [>${tag}]` : `停用 [!${tag}]`);
        }
      }
      for (const item of arr(p.event_disables)) {
        if (item.enabled && item.entry_id && item.override_mode === "surgical_replace") add(item.entry_id, `替换 [>${item.directive_tag}]`);
      }
      return `<section class="era-sheet">${sectionHead("工程与开局")}
        <form data-form="meta" class="era-meta"><label>工程名<input required name="title" value="${esc(p.title)}"></label>
        <label>新纪元开局时间<input required name="opening_time_text" value="${esc(p.opening_time_text)}"></label>
        ${toggle("include_control_entry", "附带控制条", p.include_control_entry)}<button class="studio-action" type="submit">${icon("pencil")}保存开局设置</button></form>
        ${bill(s.tokens)}</section>
        <section class="era-sheet">${sectionHead("条目编排", button("new-entry", "新增史稿条目", "plus"))}<p class="era-note" id="era-recursion-note">开启防递归保护后，本条不会被其他条目正文触发，也不会从正文触发其他条目。</p><div class="era-layers">${Object.entries(layers).map(([key, name]) => {
          const rows = arr(p.entries).filter(r => r.layer?.startsWith(key));
          return `<details class="era-layer" data-layer="${key}" ${s.openLayers.has(key) ? "open" : ""}><summary><span class="era-layer-code">${key}</span><b>${name}</b><small>${key === "L0" ? "控制条预览" : rows.length + " 条"}</small></summary>
          ${key === "L0" ? `<div class="era-control">${esc(s.audit.control_preview || "目前无需生成控制条。")}</div>` : rows.map(row => arrangeRow(row, { bindings, renameId: s.renameId })).join("") || note("本层尚无条目。")}</details>`;
        }).join("")}</div></section>
        <section class="era-sheet era-export">${sectionHead("导出二周目世界书")}
        <div class="era-actions">${button("download", "下载二周目纯世界书 .json", "download", "", "era-primary")}${button("copy-check", "复制挂载与停用旧条核对单", "copy")}</div>
        <details data-checklist ${s.compiled ? "open" : ""}><summary>预读挂载与停用旧条核对单</summary><div data-check-text class="reading-copy">正在准备核对单…</div></details>
        </section>`;
    }

    function targets(s) {
      const map = new Map();
      const key = t => [t.source_book, t.uid].join(":");
      for (const item of arr(s.catalog.events)) map.set(key(item), { ...item, isEvent: true, mode: "coexist" });
      for (const target of arr(s.audit.affected_targets)) {
        const existing = map.get(key(target));
        if (existing && existing.mode !== "coexist" && target.mode === "coexist") continue;
        map.set(key(target), { ...existing, ...target, currently_disabled: existing?.currently_disabled ?? target.currently_disabled });
      }
      const priority = t => t.isEvent ? (t.currently_disabled ? 2 : 0) : 1;
      return [...map.values()].sort((a, b) => priority(a) - priority(b));
    }

    function scenarioResult(scenario, entries) {
      if (!scenario) return note("选择一个探针，查看这一轮会读到哪些条目。");
      const names = new Map(entries.map(row => [row.entry_id, row.title]));
      return `<div class="era-result"><div class="era-head"><b>${esc(scenario.label || "对话试测")}</b>${badge((scenario.budget?.used ?? 0) + " Token")}</div>
        ${scenario.note ? note(scenario.note) : ""}
        ${arr(scenario.checks).length ? `<ul class="era-verdicts">${scenario.checks.map(check => `<li>${badge(check.passed ? "通过" : "未通过", check.passed ? "green" : "red")}<span>${esc(names.get(check.entry_id) || check.entry_id)} · ${check.expected === "hit" ? "应命中" : "应避开"}</span><small>${check.known === false ? "找不到对应条目" : check.hit ? "实际命中" : "实际未命中"}</small></li>`).join("")}</ul>` : ""}
        ${arr(scenario.activated).map(r => `<div class="era-hit">${badge(r.kind === "constant" ? "蓝灯" : "绿灯", r.kind === "constant" ? "blue" : "green")}
         <div><b>${esc(r.title)}</b><small>${esc(arr(r.matches).length ? "触发词 · " + [...new Set(r.matches.map(m => m.key).filter(Boolean))].join("、") : r.reason || "")}</small></div><span>${esc(r.tokens)}</span></div>`).join("") || note("本轮未命中条目。")}
        ${arr(scenario.recursionEdges).length ? note("递归带出 · " + scenario.recursionEdges.map(x => x.fromTitle + " → " + x.toTitle).join("、")) : ""}</div>`;
    }

    function targetTable(s) {
      const all = targets(s);
      const inheritors = arr(s.project.entries).filter(row => row.layer.startsWith("L2") && row.enabled && row.content?.trim());
      function row(t, i) {
        const picking = s.bindingKey === t.source_book + ":" + t.uid;
        const mode = picking ? "surgical_replace" : t.mode;
        const options = Object.entries(modes).filter(([k]) => k === "coexist" || (t.directive_tag && (t.isEvent || k === "surgical_replace")));
        return `<div class="era-target" data-target="${i}"><div><b>${esc([t.group, t.title].filter((v, idx, a) => v && a.indexOf(v) === idx).join(" · ") || t.comment)}</b>
          <small>${esc(sourceNames[t.source_book] || t.source_book)} · UID ${esc(t.uid)}${t.isEvent ? t.currently_disabled ? " · 原书已停用" : " · 原书常驻" : ""}</small></div>
          ${select("mode", "处置 " + (t.title || t.comment), options, mode)}
          ${mode === "surgical_replace" ? `<div class="era-binding"><span>由哪条 L2 史稿承接</span>${inheritors.length ? select("binding", "选择 L2 承接条目", [["", "选择承接条目"], ...inheritors.map(r => [r.entry_id, r.title])], picking ? "" : t.entry_id) : note("本工程暂无已启用且有正文的 L2 条目。")}${picking ? button("cancel-bind", "取消", "back") : ""}</div>` : ""}</div>`;
      }
      const off = all.filter(t => t.isEvent && t.currently_disabled);
      return `<section class="era-sheet era-targets">${sectionHead("受影响原条与常驻大事件")}
        <div class="era-control"><b>控制条预览</b><span>${esc(s.audit.control_preview || "当前处置无需生成控制条。")}</span></div>
        ${all.map((t, i) => t.isEvent && t.currently_disabled ? "" : row(t, i)).join("")}
        <details class="era-facts" data-add-target ${s.addOpen ? "open" : ""}><summary>从原书势力与地域添加原条</summary>
        <label class="era-search">查找原条<input type="search" data-target-query aria-label="按名称或 UID 查找原书原条" placeholder="输入原条名称或 UID" value="${esc(s.query)}"></label><div data-target-matches></div></details>
        ${off.length ? `<details class="era-facts" data-off-events ${s.offOpen ? "open" : ""}><summary>查看原书已停用的 ${off.length} 条事件</summary>${all.map((t, i) => t.isEvent && t.currently_disabled ? row(t, i) : "").join("")}</details>` : ""}</section>`;
    }

    function auditView(s) {
      const a = s.audit;
      const scenarios = arr(a.scenarios);
      const chosen = scenarios[s.probeIndex] || scenarios[0];
      return `<div class="era-audit-top">${bill(s.tokens)}<div class="era-checks">${sectionHead("协议护栏")}
        ${arr(a.checks).map(c => `<div class="era-check"><i class="era-lamp ${esc(c.level)}"></i><span title="${esc(c.message)}">${esc(c.code === "core" ? "核心原条 · UID 5 / 7 / 8 / 60 / 61 / 62 与 canDLC" : c.title)}</span><small>${esc(levelName[c.level] || c.level)}</small></div>`).join("") || note("尚无护栏结果。")}</div></div>
        <div class="era-head era-guide">${note(a.blocked ? "请先处理红灯，再导出新局世界书；也可在页面底栏打开委托口令浮窗请助手协助排查。" : "如需助手核对冲突或压缩常驻总纲，可在页面底栏打开委托口令浮窗一键复制。")}</div>
        ${arr(a.findings).length ? `<details class="era-findings"><summary>查看 ${a.findings.length} 项核对结果</summary>${a.findings.map(x => `<p>${badge(levelName[x.level] || x.level, x.level)} <b>${esc(x.title)}</b> · ${esc(x.message)}</p>`).join("")}</details>` : ""}
        <section class="era-sheet era-probes">${sectionHead("世界书触发与防误触探针")}
        <div class="era-actions era-chips">${badge(s.presets.some(isAssistantProbe) ? "已保存的探针" : "默认探针")}${s.presets.map((item, i) => button("scenario", item.label, "sheet", i, chosen === item ? "era-primary" : "")).join("")}</div>
        <form data-form="simulate" class="era-simulate"><input name="dialogue" aria-label="试测对话" value="${esc(chosen?.dialogue || "")}" required placeholder="输入要检查的对话"><button type="submit" class="studio-action">${icon("sandbox")}试测对话</button>${button("save-probe", "将当前试测对话存为探针", "save")}</form>${scenarioResult(chosen, arr(s.project.entries))}</section>
        ${targetTable(s)}`;
    }

    function advancedView(s) {
      const p = s.project;
      const l1Tokens = s.tokens.l1_tokens ?? "—";
      const budgetLevel = s.tokens.level || "green";
      const hasYellow = arr(s.audit.findings).some(f => f.level === "yellow") || budgetLevel === "yellow";
      const healthLevel = s.audit.blocked ? "red" : (budgetLevel === "red" ? "red" : hasYellow ? "yellow" : "green");
      const healthLabel = levelName[healthLevel] || "通过";
      const entryCount = arr(p.entries).length;
      return `<details class="era-advanced" data-era-advanced${s.advancedOpen ? " open" : ""}>
        <summary class="era-advanced-summary">
          <span class="era-advanced-title">${icon("panel", 16)}<span><strong>高级微调 · 冲突排雷 / Token 透视 / 触发开关与旧条处置</strong><small>常规由助手在导出前自动核查，此处仅作按需手动微调</small></span></span>
          <span class="era-advanced-badges">
            ${badge("L1 常驻 " + l1Tokens + " Token", budgetLevel)}
            ${badge("核查：" + healthLabel, healthLevel)}
            ${badge("共 " + entryCount + " 条史稿", "era-token")}
            <span class="era-advanced-cue">${s.advancedOpen ? "收起" : "展开"}</span>
          </span>
        </summary>
        <div class="era-advanced-body">
          <nav class="era-subtabs" role="tablist" aria-label="高级微调分区">${Object.entries(advTabs).map(([id, [label, glyph]]) =>
            `<button type="button" role="tab" data-era="adv-tab" data-value="${id}" aria-selected="${id === s.advTab}"${id === s.advTab ? ' aria-current="page"' : ""}>${icon(glyph)}${esc(label)}</button>`).join("")}</nav>
          <div class="era-panel">${s.advTab === "audit" ? auditView(s) : arrangement(s)}</div>
        </div>
      </details>`;
    }

    function delegateDockView(s) {
      const usableSources = s.sources.filter(src => !isNoStatSave(src));
      const hasSources = usableSources.length > 0;
      const fallbackIdx = firstAvailableSourceIndex(s.sources);
      const rawIdx = Number.isInteger(s.selectedSourceIndex) ? s.selectedSourceIndex : fallbackIdx;
      const selectedIdx = (s.sources[rawIdx] && !isNoStatSave(s.sources[rawIdx])) ? rawIdx : fallbackIdx;
      const pickedSource = s.sources[selectedIdx];
      let title = "底栏委托助手 · 后世编年";
      let summary = "";
      let sourcePickerHtml = "";
      let disabled = false;

      if (s.preview) {
        const srcName = s.preview.source?.name || "当前存档";
        const isAdd = s.preview.mode === "add-source" && s.project;
        title = isAdd ? `委托助手叠加下一代 · ${srcName}` : `委托助手以此预览起草 · ${srcName}`;
        summary = "已汇总本次只读预览的多源叙事与伏笔线索，打开浮窗设定时间跨度与主角归宿，实时预览后一键复制口令。";
      } else if (s.project && !s.creating) {
        title = `委托助手协同修编 · 《${s.project.title}》`;
        summary = "在浮窗内切换继续修编、核对冲突与常驻 Token、设计试测探针、续写史稿或叠加下一代，实时预览委托口令。";
      } else {
        const isAdd = s.creating === "add-source" && s.project;
        title = isAdd ? "委托助手叠加下一代编年" : "委托助手从前代存档起草后世编年";
        if (hasSources) {
          summary = "选定前代存档后打开浮窗，配置时间跨度与主角归宿并实时预览委托口令。";
          if (usableSources.length > 1) {
            sourcePickerHtml = `<div class="era-dock-source">${select(
              "delegate_source",
              "选择前代起草存档",
              s.sources.flatMap((src, i) => isNoStatSave(src) ? [] : [[String(i), `${src.name || "未命名主控"}${src.world_time ? " · " + src.world_time : ""}`]]),
              String(selectedIdx),
            )}</div>`;
          } else if (pickedSource) {
            summary = `当前目标前代主控「${pickedSource.name || "未命名主控"}」，打开浮窗即可配置跨度与归宿并实时预览委托口令。`;
          }
        } else {
          summary = s.sources.length
            ? "当前存档尚无主角状态面板，请先在酒馆推进一轮后再起草。"
            : "尚未发现可接力的前代主控或酒馆存档，载入存档后即可在此生成委托口令。";
          disabled = true;
        }
      }

      return `<footer class="era-delegate-dock" data-era-delegate-dock aria-label="后世编年唯一底栏委托口令区">
        <div class="era-dock-main">
          <div class="era-dock-copy">
            <strong>${icon("feather", 15)}${esc(title)}</strong>
            <p class="era-note">${esc(summary)}</p>
          </div>
          ${sourcePickerHtml}
        </div>
        <div class="era-dock-action">
          ${button("open-delegate-dock", "委托口令与实时预览", "feather", "", "era-primary", disabled ? "disabled" : "")}
        </div>
      </footer>`;
    }

    if (!embedded) {
      window.StudioPage?.title?.("后世编年");
    }

    const bannerHtml = embedded
      ? ""
      : (controls?.pageBanner
        ? controls.pageBanner({
          title: "后世编年",
          subtitle: "只读梳理前代存档遗产、与助手多轮共创后世因果并导出二周目纯世界书。",
        })
        : "");

    container.innerHTML = `${bannerHtml}<section class="era-desk${embedded ? " era-desk--embedded" : ""}" data-era-embedded="${embedded ? "true" : "false"}"><div data-era-status role="status" aria-live="polite"></div><div data-era-page></div><div data-era-dock></div></section>`;
    const desk = container.querySelector(".era-desk");
    const page = desk.querySelector("[data-era-page]");
    const dockHost = desk.querySelector("[data-era-dock]");
    const status = desk.querySelector("[role=status]");

    const s = {
      catalog: {}, sources: [], sourceOptions: new Map(), openSourceOptions: new Set(), advTab: "audit", advancedOpen: false,
      openLayers: new Set(["L1"]), presets: [], probeIndex: 0,
      project: null, audit: {}, tokens: {}, preview: null,
      creating: null, compiled: null, bindingKey: "", query: "",
      renameId: "", offOpen: false, addOpen: false, onboardingOpen: null,
      selectedSourceIndex: 0,
    };
    let busy = false, dialog = null, watcher = null, disposed = false;
    const rows = () => arr(s.project?.entries);
    const getEntry = id => rows().find(x => x.entry_id === id);
    const getPreviewEntry = id => arr(s.preview?.project?.entries).find(x => x.entry_id === id);

    function candidateMatches() {
      const holder = page.querySelector("[data-target-matches]");
      if (!holder) return;
      const query = s.query.toLocaleLowerCase().trim();
      if (!query) { holder.replaceChildren(); return; }
      const known = new Set(targets(s).map(t => t.source_book + ":" + t.uid));
      const matches = arr(s.catalog.factions).filter(t => (t.source_book === "official_worldbook" || t.source_book === "primary_dlc") && t.directive_tag &&
        !known.has(t.source_book + ":" + t.uid) && [t.title, t.comment, t.group, sourceNames[t.source_book] || "", t.uid].join(" ").toLocaleLowerCase().includes(query));
      holder.innerHTML = matches.map(t => {
        const srcLabel = sourceNames[t.source_book] || t.source_book;
        return button("add-target", `${t.title} · ${srcLabel} · UID ${t.uid}`, "book", `${t.source_book}:${t.uid}`);
      }).join("") || note("没有匹配的可添加原条。");
    }

    let statusTimer = null;
    function message(text = "", error = false) {
      if (disposed) return;
      clearTimeout(statusTimer);
      status.textContent = text;
      status.classList.toggle("era-error", error);
      if (dialog?.open) {
        const dlgStatus = dialog.querySelector("[role=status]");
        if (dlgStatus) dlgStatus.textContent = text;
      }
      if (text && !error && !text.startsWith("正在")) {
        statusTimer = setTimeout(() => {
          if (!disposed && status.textContent === text && !status.classList.contains("era-error")) {
            status.textContent = "";
          }
        }, 3500);
      }
    }

    function draw() {
      if (disposed) return;
      const p = s.project;
      const hasProjects = arr(s.catalog.chronicles).length > 0;
      const guideOpen = s.onboardingOpen == null ? (!p || !hasProjects) : s.onboardingOpen;
      if (s.sources.length && (s.selectedSourceIndex >= s.sources.length || isNoStatSave(s.sources[s.selectedSourceIndex]))) {
        s.selectedSourceIndex = firstAvailableSourceIndex(s.sources);
      }

      if (s.preview) {
        page.innerHTML = previewView(s);
      } else if (p && !s.creating) {
        const list = arr(s.catalog.chronicles);
        const headingPart = embedded
          ? `<div class="era-toolbar-pick"><span class="era-toolbar-label">当前编年</span>${select("project", "编年工程", list.map(x => [x.chronicle_id, x.title]), p.chronicle_id)}</div>`
          : `<div><h2>后世编年</h2>${select("project", "编年工程", list.map(x => [x.chronicle_id, x.title]), p.chronicle_id)}</div>`;
        page.innerHTML = `<div class="era-toolbar">${headingPart}
          <div class="era-actions">${button("new", "新建 / 预览其他存档", "feather")}${button("add-source", "叠加下一代存档", "branch")}${button("download", "下载二周目纯世界书 .json", "download", "", "era-primary")}${button("delete", "删除工程", "close")}</div></div>
          ${onboardingView(guideOpen)}
          <div class="era-main-flow">
            ${timeline(p)}
            ${advancedView(s)}
          </div>`;
      } else {
        const topBar = embedded ? "" : `<header class="era-toolbar"><h2>后世编年</h2></header>`;
        page.innerHTML = `${topBar}${onboardingView(guideOpen)}${sourcesView(s, !!p, s.creating || "")}`;
      }
      dockHost.innerHTML = delegateDockView(s);
      controls?.enhanceSelects?.(desk);
      candidateMatches();
      const preview = page.querySelector("[data-check-text]");
      if (preview && s.compiled) renderChecklist(preview, s.compiled);
    }

    function accept(result) {
      if (!result?.project) throw Error("未收到编年正文，请重试。");
      s.project = result.project;
      s.audit = result.audit || {};
      s.tokens = result.token_summary || s.audit.token_summary || {};
      s.compiled = null;
      s.presets = arr(s.audit.scenarios);
      s.probeIndex = 0;
      s.bindingKey = "";
      s.renameId = "";
      s.catalog.chronicles = [{ chronicle_id: s.project.chronicle_id, title: s.project.title }, ...arr(s.catalog.chronicles).filter(x => x.chronicle_id !== s.project.chronicle_id)];
    }

    async function get(id) {
      accept(await request("get", { params: { id } }));
      s.query = ""; s.addOpen = false; s.offOpen = false;
      s.creating = null;
      s.preview = null;
      s.advancedOpen = false;
      s.advTab = "audit";
    }

    async function init() {
      s.catalog = await request("catalog");
      if (disposed) return;
      s.sources = sourceList(s.catalog);
      s.selectedSourceIndex = firstAvailableSourceIndex(s.sources);
      const pid = opts?.protagonistId || route.get("protagonist");
      if (pid && s.sources.some(source => source.protagonist_id === pid)) {
        s.sources = s.sources.filter(source => source.protagonist_id === pid);
        draw(); return;
      }
      const id = opts?.chronicleId || route.get("id") || arr(s.catalog.chronicles)[0]?.chronicle_id;
      if (id) await get(id);
      draw();
    }

    async function run(fn, waiting = "正在读取编年…") {
      if (busy || disposed) return false;
      busy = true;
      page.inert = true;
      dockHost.inert = true;
      if (dialog) dialog.querySelector("[data-era-body]").inert = true;
      message(waiting);
      try {
        const done = await fn();
        if (!disposed) message(typeof done === "string" ? done : "");
        return true;
      } catch (err) {
        if (disposed || err?.name === "AbortError") return false;
        let detail = err.message || "未能完成，请重试。";
        if (err.status === 409) detail += " 当前编辑内容已保留，可通过页首提示载入最新编年。";
        if (!s.project && !s.preview && !page.childElementCount) page.innerHTML = button("retry", "重新读取", "history");
        message(detail, true);
        return false;
      } finally {
        if (!disposed) {
          page.inert = false;
          dockHost.inert = false;
          if (dialog) dialog.querySelector("[data-era-body]").inert = false;
        }
        busy = false;
      }
    }

    function metaValues(form) {
      const fields = new FormData(form);
      return {
        title: String(fields.get("title") || "").trim(),
        opening_time_text: String(fields.get("opening_time_text") || "").trim(),
        include_control_entry: form.querySelector('[data-field="include_control_entry"]').checked,
      };
    }
    function revision() { return { chronicle_id: s.project.chronicle_id, expected_revision: s.project.revision }; }
    async function fullAudit() {
      const result = await request("audit-sim", { body: { chronicle_id: s.project.chronicle_id } });
      s.audit = result;
      s.tokens = result.token_summary;
      s.presets = arr(result.scenarios);
      s.probeIndex = 0;
    }
    async function save(payload) {
      if (s.advancedOpen && s.advTab === "export") s.openLayers = new Set([...page.querySelectorAll("[data-layer][open]")].map(el => el.dataset.layer));
      accept(await request("save", { body: { ...revision(), ...payload } }));
      if (s.advancedOpen && s.advTab === "audit") {
        await fullAudit();
      }
      draw();
      return "已保存。";
    }
    const patchEntry = (id, fields) => save({ patch_entry: { entry_id: id, ...fields } });

    function close() { dialog?.close(); }
    function open(title, content) {
      close();
      const box = document.createElement("dialog");
      dialog = box;
      box.className = "studio-glass-dialog era-dialog";
      box.setAttribute("aria-labelledby", "era-dialog-title");
      box.innerHTML = `<header class="era-head"><h2 id="era-dialog-title">${esc(title)}</h2>${button("close", "关闭", "close")}</header>
        <div data-era-body>${content}</div><p role="status" aria-live="polite"></p>`;
      desk.append(box);
      controls?.enhanceSelects?.(box);
      box.addEventListener("close", () => {
        box.remove();
        if (dialog === box) dialog = null;
      }, { once: true });
      box.showModal();
      return box;
    }

    function reader(row, snapshot, previewOnly = false) {
      if (!row) return;
      const badgeLabel = previewOnly ? "草案只读预览（未建档）" : (snapshot ? "本代留存原文" : row.constant ? "蓝灯常驻" : "绿灯触发");
      const editBtn = (snapshot || previewOnly) ? "" : button("edit", "手动微修", "pencil", row.entry_id);
      const panel = open(row.title, `<div class="era-reading-meta">${badge(badgeLabel)}${editBtn}</div>
        <article class="reading-copy era-reading"></article>`);
      window.StudioReader.render(panel.querySelector("article"), row.content || "", { bodyFormat: "markdown" });
    }

    function edit(id) {
      const row = getEntry(id);
      if (!row) return;
      open(row.title, `<form data-form="edit" data-entry="${esc(id)}"><label>微修正文<textarea required name="content" rows="12">${esc(row.content)}</textarea></label>
        <div class="era-actions"><button type="submit" class="studio-action">${icon("pencil")}保存正文</button>${button("read", "返回原文", "back", id)}</div></form>`);
    }

    function delegate(index, fromPreview = null, { projectMode = false } = {}) {
      const usableSources = s.sources.filter(src => !isNoStatSave(src));
      const fallbackIdx = firstAvailableSourceIndex(s.sources);
      const safeIndex = (Number.isFinite(index) && s.sources[index] && !isNoStatSave(s.sources[index])) ? index : fallbackIdx;
      const source = fromPreview?.source || s.sources[safeIndex];
      const useProjectMode = Boolean(projectMode && s.project && !fromPreview);
      if (!useProjectMode && (!source || isNoStatSave(source))) return;

      const radios = (name, choices, initial) => choices.map(([key, label]) =>
        `<label><input type="radio" name="${name}" value="${esc(key)}" ${key === initial ? "checked" : ""}><span>${esc(label)}</span></label>`).join("");

      const taskChoices = Object.entries(projectTasks)
        .filter(([key]) => key !== "next_gen" || usableSources.length > 0)
        .map(([key, [label]]) => [key, label]);

      const sourceSelectorBlock = !fromPreview && usableSources.length > 1
        ? `<label class="era-delegate-source-pick"><span>前代存档</span><select name="sourceIndex" aria-label="选择前代存档">${s.sources.flatMap((src, i) =>
          isNoStatSave(src) ? [] : [`<option value="${i}"${i === safeIndex ? " selected" : ""}>${esc(src.name || "未命名主控")}${src.world_time ? " · " + esc(src.world_time) : ""}</option>`]).join("")}</select></label>`
        : "";

      const subtitle = useProjectMode
        ? `当前编年：《${s.project.title}》（编号 ${s.project.chronicle_id}）`
        : `${source.name || "未命名主控"} · ${source.world_time || source.save_id || "前代记录"}`;

      const panel = open(
        useProjectMode ? "委托助手协同修编" : "让助手起草后世编年",
        `<p class="era-note">${esc(subtitle)}</p>
        <form data-form="delegate" data-source="${safeIndex}" data-from-preview="${fromPreview ? "1" : ""}" data-project-mode="${useProjectMode ? "1" : ""}">
          ${useProjectMode ? `<fieldset><legend>委托事项</legend><div class="era-options">${radios("task", taskChoices, "revise")}</div></fieldset>` : ""}
          <div data-generation-fields${useProjectMode ? " hidden" : ""}>
            ${sourceSelectorBlock}
            <fieldset><legend>时间跨度</legend><div class="era-options">${radios("years", [["50", "+50 年"], ["200", "+200 年"], ["custom", "自定义"]], "50")}</div>
            <label data-custom-years hidden>经过年数<input type="number" name="custom" min="1" max="999999" step="1" value="100" disabled></label></fieldset>
            <fieldset><legend>主角归宿 <small>选填，不选则先与助手聊着定</small></legend><div class="era-options">${radios("fate", Object.entries(fates), "")}</div></fieldset>
          </div>
          <div class="era-command"><b>委托口令预览</b><output data-command-preview></output></div>
          <div class="era-actions"><button type="submit" class="studio-action era-primary">${icon("copy")}复制委托口令</button></div>
        </form>`,
      );

      const form = panel.querySelector("form");
      let selectedFate = "";
      form.addEventListener("click", event => {
        const choice = event.target;
        if (!choice.matches('input[name="fate"]')) return;
        choice.checked = choice.value !== selectedFate;
        selectedFate = choice.checked ? choice.value : "";
        refreshCommand(form);
      });
      form.addEventListener("keydown", event => {
        if (event.key !== " " || !event.target.matches('input[name="fate"]')) return;
        event.preventDefault();
        if (!event.repeat) event.target.click();
      });
      refreshCommand(form);
    }

    function refreshCommand(form) {
      const isProjectMode = form.dataset.projectMode === "1" && Boolean(s.project);
      const task = isProjectMode ? (form.elements.task?.value || "revise") : "draft";
      const needGenFields = !isProjectMode || task === "next_gen";
      const genFields = form.querySelector("[data-generation-fields]");
      if (genFields) genFields.hidden = !needGenFields;

      const customInput = form.elements.custom;
      if (!needGenFields) {
        if (customInput) {
          customInput.disabled = true;
          customInput.required = false;
        }
        const taskBody = projectTasks[task]?.[1] || projectTasks.revise[1];
        const text = projectPrompt(s.project, taskBody);
        form.querySelector("[data-command-preview]").textContent = text;
        form.querySelector("[type=submit]").disabled = false;
        return text;
      }

      const custom = form.elements.years.value === "custom";
      customInput.closest("label").hidden = !custom;
      customInput.disabled = !custom;
      customInput.required = custom;
      const valid = !custom || customInput.validity.valid;
      const usePreview = form.dataset.fromPreview === "1" && s.preview;
      const pickedIndex = form.elements.sourceIndex ? Number(form.elements.sourceIndex.value) : Number(form.dataset.source);
      const source = usePreview ? s.preview.source : (s.sources[pickedIndex] || s.sources[0]);
      const isAdd = usePreview ? s.preview.mode === "add-source" : (isProjectMode && task === "next_gen") || s.creating === "add-source";
      const extraHint = usePreview ? delegationHintFromPreview(s.preview) : "";
      const text = valid && source
        ? delegationText(
          source,
          isAdd && s.project ? s.project.chronicle_id : "",
          custom ? String(customInput.valueAsNumber) : form.elements.years.value,
          form.elements.fate.value,
          extraHint,
        )
        : "请输入 1 至 999999 之间的整数年数。";
      form.querySelector("[data-command-preview]").textContent = text;
      form.querySelector("[type=submit]").disabled = !(valid && source);
      return text;
    }

    async function copy(value) {
      try {
        if (!navigator.clipboard?.writeText) throw Error();
        await navigator.clipboard.writeText(value);
      } catch {
        const field = document.createElement("textarea");
        field.value = value;
        (dialog || desk).append(field);
        field.select();
        let copied;
        try { copied = document.execCommand("copy"); } finally { field.remove(); }
        if (!copied) {
          open("复制正文", `<label>请选中并复制<textarea readonly rows="8">${esc(value)}</textarea></label>`);
          return "请从正文框复制。";
        }
      }
      return "已复制，可以使用了。";
    }

    function renderChecklist(preview, result) {
      window.StudioReader.render(preview, result.mount_checklist_markdown, { bodyFormat: "markdown" });
    }
    async function compile() {
      if (!s.compiled) s.compiled = await request("compile", { body: revision() });
      const preview = page.querySelector("[data-check-text]");
      if (preview) renderChecklist(preview, s.compiled);
      return s.compiled;
    }
    async function simulate(dialogue) {
      if (!dialogue.trim()) throw Error("请先写一句试测对话。");
      const audit = await request("audit-sim", { body: { chronicle_id: s.project.chronicle_id, dialogue: dialogue.trim() } });
      s.audit = audit;
      s.tokens = audit.token_summary || s.tokens;
      s.probeIndex = 0;
      draw();
    }
    function updateSources(index, settings) {
      if (s.preview) return click("preview", index, null, settings);
      s.sourceOptions.set(index, settings);
      const options = page.querySelector(`[data-source-options="${index}"]`);
      if (options) options.outerHTML = sourceOptions(s, index);
    }

    async function click(action, val, el, options) {
      if (action === "close") return close();
      if (action === "retry") return init();
      if (action === "adv-tab") {
        if (s.advTab === "export") s.openLayers = new Set([...page.querySelectorAll("[data-layer][open]")].map(node => node.dataset.layer));
        s.advTab = val;
        if (val === "audit" && !s.audit.full_audit) await fullAudit();
        draw(); return;
      }
      if (action === "new" || action === "add-source") { s.preview = null; s.creating = action; draw(); return; }
      if (action === "cancel-source") { s.preview = null; s.creating = null; draw(); return; }
      if (action === "pick-source") {
        s.selectedSourceIndex = Number(val) || 0;
        draw();
        return;
      }
      if (action === "open-delegate-dock") {
        if (s.preview) {
          delegate(s.preview.sourceIndex, s.preview);
        } else if (s.project && !s.creating) {
          delegate(s.selectedSourceIndex, null, { projectMode: true });
        } else {
          delegate(s.selectedSourceIndex, null, { projectMode: false });
        }
        return;
      }
      if (action === "remove-import") {
        const idx = Number(el.closest("[data-source-options]").dataset.sourceOptions);
        const settings = s.sourceOptions.get(idx);
        return updateSources(idx, { enabled: settings.enabled, files: settings.files.filter((_, i) => i !== Number(val)) });
      }
      if (action === "preview") {
        const idx = Number(val);
        const settings = options || s.sourceOptions.get(idx) || { enabled: Object.keys(sourceKinds), files: [] };
        const source = s.sources[idx];
        if (!source) throw Error("未找到所选存档。");
        if (isNoStatSave(source)) throw Error("这份存档尚无主角状态面板，请先在酒馆完成首轮推进后再提取。");
        s.selectedSourceIndex = idx;
        const isAdd = s.creating === "add-source" && Boolean(s.project);
        const base = isAdd ? revision() : {};
        const result = await request("extract", {
          body: {
            ...base,
            protagonist_id: source.protagonist_id || undefined,
            save_id: source.save_id || undefined,
            persist: false,
            years_elapsed: 50,
            fate_mode: "discuss",
            enabled_sources: settings.enabled, imported_files: settings.files,
          },
        });
        s.sourceOptions.set(idx, { ...settings, counts: result.available_sources });
        s.preview = {
          project: result.project,
          audit: result.audit || {},
          tokens: result.token_summary || result.audit?.token_summary || {},
          sourceIndex: idx,
          source,
          mode: isAdd ? "add-source" : "new",
        };
        draw();
        return "已生成只读预览（尚未保存）。";
      }
      if (action === "exit-preview") {
        s.preview = null;
        draw();
        return "";
      }
      if (action === "commit-preview") {
        const pv = s.preview;
        if (!pv?.project) return;
        const isAdd = pv.mode === "add-source" && Boolean(s.project);
        const body = isAdd
          ? { chronicle_id: s.project.chronicle_id, expected_revision: s.project.revision, project: pv.project }
          : { project: pv.project, expected_revision: 0 };
        const saved = await request("save", { body });
        s.preview = null;
        s.creating = null;
        s.advancedOpen = false;
        s.advTab = "audit";
        accept(saved);
        draw();
        return isAdd
          ? "已正式叠加新世代到当前编年，可在聊天中告知助手编排前代归宿与经过年数。"
          : "已正式创建编年工程，可在聊天中告知助手编排前代归宿与经过年数。";
      }
      if (action === "preview-read") {
        reader(getPreviewEntry(val), false, true);
        return;
      }
      if (action === "read") { reader(getEntry(val), false, false); return; }
      if (action === "snapshot") {
        const [i, j] = val.split(".").map(Number);
        reader(s.project.generations[i]?.entry_snapshots?.[j], true, false); return;
      }
      if (action === "edit") { edit(val); return; }
      if (action === "save-probe") {
        const dialogue = el.form.elements.dialogue.value.trim();
        if (!dialogue) throw Error("请先写一句试测对话。");
        const prior = arr(s.project.probe_cases);
        if (prior.some(p => p.dialogue === dialogue)) throw Error("这段对话已经保存为探针。");
        const test = await request("audit-sim", { body: { chronicle_id: s.project.chronicle_id, dialogue } });
        const hits = arr(test.scenarios?.[0]?.activated).map(row => row.id);
        await save({ patch_probes: [...prior, { id: crypto.randomUUID(), label: dialogue.slice(0, 32), dialogue, expect_hit: hits }] });
        return "已将这段对话及当前命中结果保存为探针。";
      }
      if (action === "new-entry") {
        open("新增史稿条目", `<form data-form="new-entry" class="era-meta"><label>标题<input name="title" required></label>
          <label>分层<select name="layer"><option value="L2_rumor_relic">地域风闻与遗物</option><option value="L2_region_faction">地域与势力</option><option value="L2_legacy_retainers">前代旧部</option></select></label>
          <label>触发词<input name="keys" required placeholder="多个词用顿号分隔"></label><label>正文<textarea name="content" required rows="5"></textarea></label>
          <button type="submit" class="studio-action era-primary">${icon("save")}保存史稿</button></form>`); return;
      }
      if (action === "add-target") {
        const rawVal = String(val || "");
        const [rawBook, rawUid] = rawVal.includes(":") ? rawVal.split(":", 2) : ["official_worldbook", rawVal];
        return save({ patch_target: { source_book: rawBook || "official_worldbook", uid: Number(rawUid), override_mode: "coexist" } });
      }
      if (action === "cancel-bind") { s.bindingKey = ""; draw(); return; }
      if (action === "rename" || action === "cancel-rename") {
        s.openLayers = new Set([...page.querySelectorAll("[data-layer][open]")].map(node => node.dataset.layer));
        s.renameId = action === "rename" ? val : "";
        draw();
        if (s.renameId) requestAnimationFrame(() => { const field = page.querySelector('[data-form="rename"] input'); field?.focus(); field?.select(); });
        return;
      }
      if (action === "delete-entry") {
        const row = getEntry(val);
        if (row && row.layer !== "L1_era_anchor") open("删除这条史稿？", `<p>「${esc(row.title)}」将从本工程的当前条目和导出世界书中移除。</p><div class="era-actions">${button("close", "保留条目", "back")}${button("confirm-entry", "确认删除", "close", val)}</div>`);
        return;
      }
      if (action === "confirm-entry") { await save({ delete_entry_id: val }); close(); return "条目已删除。"; }
      if (action === "scenario") {
        s.audit.scenarios = s.presets;
        s.probeIndex = Number(val);
        draw();
        return;
      }
      if (action === "remove-key") {
        const id = el.closest("[data-entry]").dataset.entry, key = el.dataset.key;
        return patchEntry(id, { [key]: arr(getEntry(id)[key]).filter(k => k !== val) });
      }
      if (action === "delete") {
        open("删除这份编年？", `<p>《${esc(s.project.title)}》的世代记录与条目将从编年目录移除。酒馆源存档仍可使用。</p><div class="era-actions">${button("close", "保留编年", "back")}${button("confirm-delete", "删除编年", "close")}</div>`);
        return;
      }
      if (action === "confirm-delete") {
        const id = s.project.chronicle_id;
        await request("delete", { body: revision() });
        close(); s.project = null;
        s.catalog.chronicles = arr(s.catalog.chronicles).filter(x => x.chronicle_id !== id);
        if (s.catalog.chronicles[0]) await get(s.catalog.chronicles[0].chronicle_id);
        draw(); return "已删除编年。";
      }
      if (action === "download" || action === "copy-check") {
        const result = await compile();
        if (action === "copy-check") return copy(result.mount_checklist_markdown);
        const file = URL.createObjectURL(new Blob([JSON.stringify(result.worldbook, null, 2)], { type: "application/json" }));
        const a = document.createElement("a");
        a.href = file; a.download = result.filename; desk.append(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(file), 1500);
        const panel = open("挂载与停用核对单", '<div data-install-check class="reading-copy"></div>');
        renderChecklist(panel.querySelector("[data-install-check]"), result);
        return "已准备好二周目纯世界书。";
      }
    }

    desk.addEventListener("click", event => {
      const el = event.target.closest("[data-era]");
      if (!el) return;
      if (el.dataset.era === "close") { close(); return; }
      run(() => click(el.dataset.era, el.dataset.value, el));
    }, { signal });

    desk.addEventListener("submit", event => {
      const form = event.target;
      if (!form.matches("[data-form]")) return;
      event.preventDefault();
      const values = Object.fromEntries(new FormData(form));
      run(async () => {
        if (form.dataset.form === "new-entry") {
          const key = values.keys.split(/[,，、\n]/u).map(w => w.trim()).filter(Boolean);
          if (!key.length || !values.title.trim() || !values.content.trim()) throw Error("请填写标题、触发词和正文。");
          const entry = { entry_id: crypto.randomUUID(), layer: values.layer, title: values.title.trim(), content: values.content.trim(), key, generation_index: s.project.generations.length };
          await save({ project: { ...s.project, entries: [...s.project.entries, entry] } });
          close(); return "史稿已保存。";
        }
        if (form.dataset.form === "simulate") return simulate(values.dialogue);
        if (form.dataset.form === "edit") {
          await patchEntry(form.dataset.entry, { content: values.content });
          reader(getEntry(form.dataset.entry), false, false);
          return "正文已保存。";
        }
        if (form.dataset.form === "meta") return save({ patch_meta: metaValues(form) });
        if (form.dataset.form === "delegate") return copy(refreshCommand(form));
        if (form.dataset.form === "rename") return patchEntry(form.dataset.id, { title: values.title.trim() });
      });
    }, { signal });

    desk.addEventListener("input", event => {
      const el = event.target;
      if (el.form?.dataset.form === "delegate") refreshCommand(el.form);
      if (el.matches("[data-target-query]")) { s.query = el.value; candidateMatches(); }
    }, { signal });

    desk.addEventListener("change", event => {
      const el = event.target;
      if (el.form?.dataset.form === "delegate") {
        if (el.name === "sourceIndex") s.selectedSourceIndex = Number(el.value) || 0;
        refreshCommand(el.form);
        return;
      }
      const option = el.closest("[data-source-options]");
      if (option) {
        const idx = Number(option.dataset.sourceOptions);
        const current = s.sourceOptions.get(idx) || { enabled: Object.keys(sourceKinds), files: [] };
        run(async () => {
          let files = current.files;
          if (el.matches("[data-source-files]")) {
            const added = await Promise.all([...el.files].map(async file => ({ filename: file.name, content: await file.text() })));
            const merged = new Map(files.map(file => [file.filename, file]));
            added.forEach(file => merged.set(file.filename, file));
            files = [...merged.values()];
          }
          const enabled = [...option.querySelectorAll("[data-source-kind]:checked")].map(input => input.dataset.sourceKind);
          return updateSources(idx, { enabled, files });
        }, s.preview ? "正在重新提取编年…" : "").then(ok => { if (!ok) draw(); });
        return;
      }
      const key = el.dataset.field;
      if (!key) return;
      if (key === "delegate_source") {
        s.selectedSourceIndex = Number(el.value) || 0;
        draw();
        return;
      }
      run(async () => {
        if (key === "project") { await get(el.value); draw(); return; }
        if (key === "mode" || key === "binding") {
          const target = targets(s)[Number(el.closest("[data-target]").dataset.target)];
          if (key === "mode" && el.value === "surgical_replace") {
            s.bindingKey = target.source_book + ":" + target.uid;
            draw(); return;
          }
          if (key === "binding" && !el.value) { draw(); return; }
          return save({
            patch_target: {
              source_book: target.source_book, uid: target.uid,
              override_mode: key === "binding" ? "surgical_replace" : el.value,
              ...(key === "binding" ? { entry_id: el.value } : {}),
            },
          });
        }
        if (key === "include_control_entry") return save({ patch_meta: metaValues(el.form) });
        const id = el.closest("[data-entry]")?.dataset.entry;
        if (!id) return;
        if (key === "order" && (!el.value.trim() || !Number.isInteger(Number(el.value)))) throw Error("请输入整数排序。");
        return patchEntry(id, { [key]: el.type === "checkbox" ? el.checked : Number(el.value) });
      }, "正在保存…");
    }, { signal });

    desk.addEventListener("keydown", event => {
      const field = event.target.dataset.keyAdd;
      if (event.isComposing || event.key !== "Enter" || !field) return;
      event.preventDefault();
      const el = event.target, id = el.closest("[data-entry]").dataset.entry;
      const word = el.value.trim(), existing = arr(getEntry(id)[field]);
      if (!word || existing.includes(word)) return;
      run(() => patchEntry(id, { [field]: [...existing, word] }), "正在保存触发词…");
    }, { signal });

    desk.addEventListener("toggle", event => {
      const details = event.target;
      if (details.matches("[data-onboarding]")) s.onboardingOpen = details.open;
      if (details.matches("[data-source-options]")) {
        const idx = Number(details.dataset.sourceOptions);
        if (details.open) s.openSourceOptions.add(idx);
        else s.openSourceOptions.delete(idx);
        return;
      }
      if (details.matches("[data-off-events]")) s.offOpen = details.open;
      if (details.matches("[data-add-target]")) s.addOpen = details.open;
      if (details.matches("[data-era-advanced]")) {
        s.advancedOpen = details.open;
        const cue = details.querySelector(".era-advanced-cue");
        if (cue) cue.textContent = details.open ? "收起" : "展开";
        if (details.open && s.advTab === "audit" && !s.audit.full_audit && !busy && s.project) {
          run(async () => {
            await fullAudit();
            draw();
          }, "正在拉取冲突与 Token 详检…");
        }
        return;
      }
      if (!details.matches("[data-checklist]") || !details.open || s.compiled || busy) return;
      run(async () => {
        await compile();
      }, "正在准备核对单…").then(ok => {
        if (!ok) details.querySelector("[data-check-text]").textContent = "尚未生成核对单。请到「冲突与 Token 透视」查看详情。";
      });
    }, { capture: true, signal });

    async function refreshFromRemote({ canCommit, force } = {}) {
      if (disposed) return false;
      if (s.preview && !force) return false;
      const currentId = s.project?.chronicle_id, currentAdvTab = s.advTab, currentAdvOpen = s.advancedOpen;
      const catalog = await request("catalog");
      const list = arr(catalog.chronicles);
      const id = list.find(row => row.chronicle_id === currentId)?.chronicle_id || list[0]?.chronicle_id;
      const result = id && await request("get", { params: { id } });
      const audit = id && currentAdvOpen && currentAdvTab === "audit" && await request("audit-sim", { body: { chronicle_id: id } });
      if (disposed || (canCommit && !canCommit()) || busy || s.preview || s.project?.chronicle_id !== currentId) return false;
      if (force) close();
      const probe = s.probeIndex;
      if (s.advancedOpen && s.advTab === "export") s.openLayers = new Set([...page.querySelectorAll("[data-layer][open]")].map(el => el.dataset.layer));
      s.catalog = catalog;
      s.sources = sourceList(catalog);
      if (result) {
        accept(result);
        if (audit) {
          s.audit = audit;
          s.tokens = audit.token_summary;
          s.presets = arr(audit.scenarios);
          s.probeIndex = Math.min(probe, Math.max(0, s.presets.length - 1));
        }
      } else s.project = null;
      draw();
    }

    function unmount() {
      if (disposed) return;
      disposed = true;
      clearTimeout(statusTimer);
      close();
      if (typeof watcher === "function") watcher();
      watcher = null;
      life.abort();
      if (activeMounts.get(container) === handle) activeMounts.delete(container);
    }

    const handle = { unmount, refresh: refreshFromRemote };
    activeMounts.set(container, handle);
    if (externalSignal) {
      externalSignal.addEventListener("abort", unmount, { once: true });
    }

    if (!opts?.skipSyncWatch && window.StudioSync?.watch) {
      watcher = window.StudioSync.watch({
        scopes: ["era_legacy", "protagonists"],
        isDirty: () => busy || Boolean(s.preview || s.renameId || s.bindingKey || dialog?.open),
        onRefresh: refreshFromRemote,
      });
      await watcher?.ready;
    }
    if (!disposed) {
      await run(init);
    }
    return handle;
  }

  window.MingdingEraLegacy = {
    mountEmbedded(container, opts = {}) {
      return mount(container, { ...opts, embedded: true });
    },
    mount,
  };
})();
