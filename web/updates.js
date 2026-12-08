"use strict";

const updateWordSegmenter = typeof Intl.Segmenter === "function" ? new Intl.Segmenter("zh-CN", { granularity: "word" }) : null;

function _wuEsc(value) {
  if (typeof esc === "function") return esc(value);
  const map = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  return String(value ?? "").replace(/[&<>"']/g, ch => map[ch]);
}

function _wuIcon(name, size = 15) {
  return typeof window !== "undefined" && window.StudioIcons?.icon ? window.StudioIcons.icon(name, size) : "";
}

function _wuSyncSelect(sel) {
  if (!sel || typeof window === "undefined") return;
  if (window.StudioControls?.enhanceSelect && !sel._studioProxyTrigger) {
    window.StudioControls.enhanceSelect(sel);
  }
  window.StudioControls?.syncSelect?.(sel);
}

function _wuEnhanceSelects(root) {
  if (!root || typeof window === "undefined") return;
  window.StudioControls?.enhanceSelects?.(root);
}

function updateDiff(before, after) {
  const words = text => updateWordSegmenter ? Array.from(updateWordSegmenter.segment(text), part => part.segment) : [...text];
  const a = words(String(before ?? "")), b = words(String(after ?? ""));
  let start = 0, end = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start++;
  while (end < a.length - start && end < b.length - start && a.at(-1 - end) === b.at(-1 - end)) end++;
  const left = a.slice(start, a.length - end), right = b.slice(start, b.length - end);
  const chunks = [];
  function add(kind, value) {
    if (!value) return;
    if (chunks.at(-1)?.kind === kind) chunks.at(-1).value += value;
    else chunks.push({ kind, value });
  }
  add("same", a.slice(0, start).join(""));
  if (!left.length || !right.length || left.length * right.length > 96_000 || Math.max(left.length, right.length) > 1500) {
    add("del", left.join(""));
    add("ins", right.join(""));
  } else {
    const table = Array.from({ length: left.length + 1 }, () => new Uint16Array(right.length + 1));
    for (let i = left.length - 1; i >= 0; --i) for (let j = right.length - 1; j >= 0; --j) {
      table[i][j] = left[i] === right[j] ? 1 + table[i + 1][j + 1] : Math.max(table[i + 1][j], table[i][j + 1]);
    }
    let i = 0, j = 0;
    while (i < left.length || j < right.length) {
      if (i < left.length && j < right.length && left[i] === right[j]) { add("same", left[i++]); j++; }
      else if (i < left.length && (j === right.length || table[i + 1][j] >= table[i][j + 1])) add("del", left[i++]);
      else add("ins", right[j++]);
    }
  }
  add("same", a.slice(a.length - end).join(""));
  return chunks.map(({ kind, value }, index) => {
    const chars = Array.from(value);
    if (kind !== "same") return `<${kind}>${_wuEsc(chars.length > 220 ? chars.slice(0, 220).join("") + "…" : value)}</${kind}>`;
    if (chars.length <= 64) return _wuEsc(value);
    const head = index > 0 ? chars.slice(0, 26).join("") : "";
    const tail = index < chunks.length - 1 ? chars.slice(-26).join("") : "";
    return `${_wuEsc(head)}…${_wuEsc(tail)}`;
  }).join("");
}

function bindIndependentOC(panel, call) {
  const form = panel.querySelector("form");
  const backup = panel.querySelector("#oc-backup");
  const search = panel.querySelector("#oc-search");
  const entry = panel.querySelector("#oc-entry");
  const confirm = panel.querySelector("#oc-confirm");
  const reload = panel.querySelector("#oc-reload");
  const status = panel.querySelector("#oc-status");
  const download = panel.querySelector("#oc-download");
  const link = download.querySelector("a");
  const filename = download.querySelector("p");
  let loaded = false;
  let busy = false;
  let entries = [];

  function message(text, failed = false) {
    status.className = failed ? "error" : "quiet";
    status.textContent = text;
  }

  function clearDownload() {
    download.hidden = true;
    link.removeAttribute("href");
    filename.textContent = "";
  }

  function controls() {
    backup.disabled = busy || !backup.value;
    search.disabled = busy || !entries.length;
    entry.disabled = busy || entry.options.length < 2;
    confirm.disabled = busy || !entry.value;
    reload.disabled = busy;
    form.setAttribute("aria-busy", String(busy));
    _wuSyncSelect(backup);
    _wuSyncSelect(entry);
  }

  function filterEntries() {
    const previous = entry.value;
    const normalize = text => text.normalize("NFKC").toLocaleLowerCase("zh-CN");
    const terms = normalize(search.value).trim().split(/\s+/u).filter(Boolean);
    const matches = entries.filter(row => terms.every(term =>
      normalize(row.title).includes(term) || String(row.uid).includes(term)));
    entry.replaceChildren(new Option(matches.length ? "请选择条目" : "没有匹配条目", ""),
      ...matches.map(row => new Option(row.title, row.uid)));
    if (matches.some(row => String(row.uid) === previous)) entry.value = previous;
    controls();
    return matches.length;
  }

  async function act(text, action) {
    if (busy) return;
    busy = true;
    controls();
    message(text);
    try {
      await action();
    } catch (error) {
      message(error.message || "操作未完成，请重试。", true);
    } finally {
      busy = false;
      controls();
    }
  }

  async function readEntries() {
    entries = [];
    entry.replaceChildren(new Option("请选择条目", ""));
    clearDownload();
    entries = await call(`/oc-entries?${query({ name: backup.value })}`);
    const matches = filterEntries();
    message(entries.length ? (matches ? "" : "这份备份里没有匹配条目。") : "这份备份里没有可选条目。可以试试另一份备份。");
  }

  function readBackups() {
    return act("正在读取合集备份…", async () => {
      const versions = await call("/originals");
      const previous = backup.value;
      const dates = versions.map(version => formatDate(Number(version.savedAt) * 1000));
      backup.replaceChildren(...versions.map((version, index) => {
        const date = dates[index];
        const detail = !date || dates.indexOf(date) !== dates.lastIndexOf(date) ? ` · ${version.name.slice(-12, -4)}` : "";
        return new Option(`${index === 0 ? "最新备份 · " : ""}${date || "备份"}${detail}`, version.name);
      }));
      if (versions.some(version => version.name === previous)) backup.value = previous;
      if (!versions.length) {
        backup.add(new Option("暂无已保存版本", ""));
        entries = [];
        entry.replaceChildren(new Option("等待合集备份", ""));
        clearDownload();
        message("还没有已保存的合集。可以先点击「重新检查全部书」备份现装版，再刷新列表。");
      } else {
        await readEntries();
      }
      loaded = true;
      _wuSyncSelect(backup);
      _wuSyncSelect(entry);
    });
  }

  panel.addEventListener("toggle", () => {
    if (panel.open) {
      _wuEnhanceSelects(panel);
      if (!loaded) readBackups();
    }
  });
  reload.addEventListener("click", readBackups);
  backup.addEventListener("change", () => act("正在读取所选版本…", readEntries));
  search.addEventListener("input", () => {
    const matches = filterEntries();
    if (!entry.value) clearDownload();
    message(matches ? "" : "这份备份里没有匹配条目。");
  });
  entry.addEventListener("change", () => {
    clearDownload();
    message("");
    controls();
  });

  form.addEventListener("submit", event => event.preventDefault());
  confirm.addEventListener("click", () => {
    if (!backup.value || !entry.value) return;
    act("正在从所选备份另存角色…", async () => {
      clearDownload();
      const receipt = await call("/independent-oc", { name: backup.value, uid: entry.value });
      const output = new URL(receipt.downloadURL, location.href);
      link.href = output.pathname + output.search;
      link.download = receipt.filename;
      filename.textContent = receipt.filename;
      download.hidden = false;
      message("独立世界书已生成。");
      link.focus();
    });
  });
}

function sharedMarkerGroups(groups, unchecked) {
  if (!groups.length) return `<p class="workshop-empty">${unchecked ? "检查工坊更新后，这里会列出共用标记的条目。" : "这次检查没有发现共用标记。"}</p>`;
  return `<ul class="workshop-groups">${groups.map((group, index) => {
    const initialOf = entry => {
      const first = entry.title.normalize("NFKD").match(/[\p{L}\p{N}]/u)?.[0];
      return entry.initial || (/^[A-Z]$/i.test(first || "") ? first.toUpperCase() : "#");
    };
    const initials = [...new Set(group.entries.map(initialOf))].sort((a, b) => a.localeCompare(b, "zh-CN"));
    const detailId = `workshop-detail-${index}`;
    return `<li class="workshop-group" data-shared-project="${_wuEsc(group.project)}" data-shared-key="${_wuEsc(group.key)}">
      <div class="workshop-group-heading">
        <h3>${_wuEsc(group.entries[0]?.title || "共用标记条目")}等 ${group.entries.length} 条</h3>
        <button class="studio-action ws-primary" type="button" data-shared-download data-download-name="mingding-workshop-group-${index + 1}.json">一键导出整组已移除工坊标记的 JSON</button>
      </div>
      <p role="status" data-shared-status hidden></p>
      ${group.entries.length > 8 ? `<div class="workshop-index-tools">
        <label class="workshop-index-search">查找角色<input type="search" data-workshop-search placeholder="输入角色名" autocomplete="off"></label>
        <div class="workshop-index-letters" role="group" aria-label="角色名拼音首字母">${initials.map(initial =>
          `<button type="button" data-workshop-letter="${_wuEsc(initial)}" aria-pressed="false"${initial === "#" ? ' aria-label="其他首字符"' : ""}>${_wuEsc(initial)}</button>`).join("")}</div>
      </div>` : ""}
      <div class="workshop-index" role="group" aria-label="共用标记角色">${group.entries.map(entry =>
        `<button type="button" class="workshop-index-chip" data-workshop-entry="${_wuEsc(entry.uid)}" data-initial="${_wuEsc(initialOf(entry))}" aria-pressed="false" aria-controls="${detailId}">
          <span>${_wuEsc(entry.title)}</span><small>现装 DLC 合集</small></button>`).join("")}</div>
      <p class="quiet" role="status" data-workshop-empty hidden>没有匹配的角色。</p>
      <div id="${detailId}" data-workshop-detail-slot></div>
    </li>`;
  }).join("")}</ul>`;
}

function sharedEntrySettings(entry) {
  const setting = key => Object.hasOwn(entry, key) ? entry[key] : null;
  const value = input => input == null ? "原件未设置" : typeof input === "boolean" ? (input ? "开启" : "关闭") :
    Array.isArray(input) ? (input.length ? input.map(item => `<code>${_wuEsc(item)}</code>`).join(" ") : "无") : _wuEsc(input);
  const positions = ["角色定义前", "角色定义后", "作者注释顶部", "作者注释底部", "聊天深度", "示例对话前", "示例对话后", "出口"];
  const position = setting("position");
  const roles = ["系统", "用户", "助手"];
  const labelled = (raw, map) => raw != null && Object.hasOwn(map, raw) ? `${map[raw]}（${value(raw)}）` : value(raw);
  const recursion = [["不可递归", "excludeRecursion"], ["防止进一步递归", "preventRecursion"], ["延迟到递归", "delayUntilRecursion"]];
  const switches = `<ul class="workshop-recursion">${recursion.map(([label, field]) => {
    const raw = setting(field);
    const enabled = raw === true || (Number.isInteger(raw) && raw > 0);
    const state = enabled ? "on" : raw === false || raw === 0 ? "off" : "unset";
    const status = enabled ? (field === "delayUntilRecursion" && Number.isInteger(raw) ? `开启（第 ${raw} 层）` : "开启")
      : state === "off" ? "关闭" : value(raw);
    return `<li><span>${label}</span><span data-recursion-state="${state}">${status}</span></li>`;
  }).join("")}</ul>`;
  return [
    ["条目名称", value(setting("comment") ?? setting("name"))],
    ["插入位置", labelled(position, positions)],
    ["插入深度", value(setting("depth"))],
    ["深度消息角色", labelled(setting("role"), roles)],
    ["顺序", value(setting("order"))],
    ["递归开关", switches],
  ].map(([label, display]) => `<div><dt>${label}</dt><dd>${display}</dd></div>`).join("");
}

function sharedEntryKeywords(entry) {
  const primary = Array.isArray(entry.key) ? entry.key : [];
  const secondary = Array.isArray(entry.keysecondary) ? entry.keysecondary : [];
  const tags = (label, keys) => `<div class="workshop-keyword-group"><strong>${label}</strong>${keys.length ?
    `<ul>${keys.map(key => `<li>${_wuEsc(key)}</li>`).join("")}</ul>` : '<span class="quiet">无</span>'}</div>`;
  const modes = ["任一匹配", "任一不匹配", "全部不匹配", "全部匹配"];
  const mode = Object.hasOwn(modes, entry.selectiveLogic) ? modes[entry.selectiveLogic] : "原件未设置";
  const switchLabel = value => value == null ? "原件未设置" : value ? "开启" : "关闭";
  const extra = [`常驻 ${switchLabel(entry.constant)}`, `使用辅助词 ${switchLabel(entry.selective)}`,
    secondary.length && `辅助词逻辑 ${mode}`].filter(Boolean);
  const groups = tags("主触发词", primary) + tags("辅助触发词", secondary)
    + `<p class="quiet">${extra.join(" · ")}</p>`;
  const count = primary.length + secondary.length;
  return count > 8 || [...primary, ...secondary].join("").length > 80
    ? `<details class="workshop-keywords"><summary>触发词（${count} 个）</summary>${groups}</details>`
    : `<div class="workshop-keywords">${groups}</div>`;
}

function bindSharedMarkers(panel, call) {
  const entries = new WeakMap();
  const endpoint = row => {
    const { sharedProject: project, sharedKey: key } = row.closest("[data-shared-project]").dataset;
    return `/shared-clean?${query({ project, key, uid: row.dataset.sharedUid })}`;
  };
  function updateDetail(group, choice) {
    const slot = group.querySelector("[data-workshop-detail-slot]");
    for (const chip of group.querySelectorAll(".workshop-index-chip")) chip.setAttribute("aria-pressed", String(chip === choice));
    slot.replaceChildren();
    if (!choice) return;
    const { workshopEntry: uid } = choice.dataset;
    const title = choice.querySelector("span").textContent;
    slot.innerHTML = `<article class="workshop-single-detail" data-shared-uid="${_wuEsc(uid)}">
      <div class="workshop-row-heading">
        <div><h4>${_wuEsc(title)}</h4><span class="quiet">现装 DLC 合集</span></div>
        <div class="workshop-single-actions">
          <button type="button" class="studio-action" data-shared-download data-download-name="mingding-workshop-entry-${_wuEsc(uid)}.json">下载单条已移除工坊标记的 JSON</button>
          <button type="button" class="studio-action ws-primary" data-shared-copy disabled>一键复制去标正文</button>
        </div>
      </div>
      <p role="status" data-shared-status hidden></p><p role="status" data-clipboard-status hidden></p>
      <div class="workshop-guide-body" data-shared-guide></div>
    </article>`;
    loadGuide(slot.querySelector("[data-shared-guide]"));
  }

  function filterIndex(group) {
    const needle = group.querySelector("[data-workshop-search]").value.normalize("NFKC").trim().toLocaleLowerCase("zh-CN");
    const letter = group.querySelector('[data-workshop-letter][aria-pressed="true"]')?.dataset.workshopLetter;
    let hasMatches = false;
    for (const chip of group.querySelectorAll(".workshop-index-chip")) {
      const title = chip.querySelector("span").textContent.normalize("NFKC").toLocaleLowerCase("zh-CN");
      chip.hidden = (letter && chip.dataset.initial !== letter) || !(`${title} ${chip.dataset.workshopEntry}`.includes(needle));
      if (chip.hidden && chip.getAttribute("aria-pressed") === "true") updateDetail(group, null);
      if (!chip.hidden) hasMatches = true;
    }
    group.querySelector("[data-workshop-empty]").hidden = hasMatches;
  }

  async function loadGuide(guide) {
    if (guide.dataset.loading) return;
    const row = guide.closest("[data-shared-uid]");
    guide.dataset.loading = "true";
    guide.textContent = "正在读取去标后的副本…";
    try {
      const book = await call(endpoint(row));
      const entry = book.entries?.[row.dataset.sharedUid];
      if (!entry || typeof entry.content !== "string") throw new Error("未取得完整的去标副本，请重新检查工坊更新。");
      if (!panel.contains(row)) return;
      entries.set(row, entry);
      row.querySelector("[data-shared-copy]").disabled = false;
      guide.innerHTML = `<p class="workshop-manual-note">① 在酒馆新建空白条目。② 按下方对照设置并粘贴正文。③ 停用原条目。</p>
        <dl class="workshop-settings">${sharedEntrySettings(entry)}</dl>${sharedEntryKeywords(entry)}
        <details class="workshop-copy-preview"><summary>查看去标后的完整正文</summary><textarea readonly aria-label="去标后的完整正文" spellcheck="false"></textarea></details>`;
      guide.querySelector("textarea").value = entry.content;
    } catch (error) {
      if (!panel.contains(row)) return;
      guide.replaceChildren(document.createTextNode(error.message || "无法读取去标副本。"));
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "studio-action";
      retry.dataset.sharedRetry = "";
      retry.textContent = "重试读取";
      guide.append(retry);
    } finally {
      delete guide.dataset.loading;
    }
  }

  panel.addEventListener("input", event => {
    if (!event.target.hasAttribute("data-workshop-search")) return;
    const group = event.target.closest("[data-shared-project]");
    for (const letter of group.querySelectorAll("[data-workshop-letter]")) letter.setAttribute("aria-pressed", "false");
    filterIndex(group);
  });
  panel.addEventListener("click", async event => {
    const button = event.target.closest("button");
    if (!button) return;
    const row = button.closest("[data-shared-uid], [data-shared-project]");
    if (button.hasAttribute("data-workshop-letter")) {
      const active = button.getAttribute("aria-pressed") !== "true";
      row.querySelector("[data-workshop-search]").value = "";
      for (const letter of row.querySelectorAll("[data-workshop-letter]")) letter.setAttribute("aria-pressed", String(active && letter === button));
      filterIndex(row);
      return;
    }
    if (button.hasAttribute("data-workshop-entry")) {
      updateDetail(row, button.getAttribute("aria-pressed") === "true" ? null : button);
      return;
    }
    if (button.hasAttribute("data-shared-retry")) loadGuide(button.closest("[data-shared-guide]"));
    if (button.hasAttribute("data-shared-copy") && entries.has(row)) {
      const status = row.querySelector("[data-clipboard-status]");
      status.hidden = false;
      try {
        await navigator.clipboard.writeText(entries.get(row).content);
        status.textContent = "已复制干净正文。";
      } catch {
        if (!panel.contains(row)) return;
        const preview = row.querySelector(".workshop-copy-preview");
        preview.open = true;
        const field = preview.querySelector("textarea");
        field.focus();
        field.select();
        status.textContent = "剪贴板暂不可用，已选中正文，可按 Ctrl+C 复制。";
      }
    }
    if (!button.hasAttribute("data-shared-download")) return;
    const status = row.querySelector(":scope > [data-shared-status]");
    button.disabled = true;
    status.hidden = false;
    status.textContent = "正在准备已移除工坊标记的 JSON…";
    try {
      const response = await fetch(`/api/workshop-update${endpoint(row)}`, { cache: "no-store" });
      if (!response.ok) throw new Error((await response.json()).error || "生成已移除工坊标记的 JSON 失败。");
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = button.dataset.downloadName;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1500);
      status.textContent = "已开始下载。";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
}

function renderDisableChecklistBlock(items, heading = "酒馆原书停用清单") {
  const rows = Array.isArray(items) ? items.filter(item => item && typeof item === "object") : [];
  if (!rows.length) return "";
  return `<div class="wu-checklist" data-wu-disable-checklist>
    <div class="wu-checklist-head">
      <strong>${_wuEsc(heading)}</strong>
      <span>导入覆盖包后，请到酒馆原书中确认以下旧条已停用，防止双触发</span>
    </div>
    <ul class="wu-checklist-rows">${rows.map(item => {
      const disabled = Boolean(item.disabled ?? item.sourceDisabled);
      return `<li class="wu-checklist-item" data-disabled="${disabled ? "true" : "false"}">
        <div class="wu-checklist-main">
          <span class="wu-checklist-book">${_wuEsc(item.bookName || item.book || "第三方世界书")}</span>
          <strong>${_wuEsc(item.title || item.comment || "原条目")}</strong>
          ${item.uid != null ? `<code class="wu-uid-tag">UID ${_wuEsc(item.uid)}</code>` : ""}
        </div>
        <span class="wu-state-pill" data-state="${disabled ? "disabled" : "active"}">${disabled ? "已停用" : "仍启用 · 需手动关闭"}</span>
      </li>`;
    }).join("")}</ul>
  </div>`;
}

async function renderWorkshopUpdates() {
  let overview = null;
  let report = null;
  let activeBookKey = "";
  let busy = false;
  const modDiffCache = new Map();
  const modManualDrafts = new Map();
  let adoptEntries = [];
  let adoptOldBookJson = null;

  const required = new Set(["CONFLICT_PAUSE", "BLOCK_COLLISION", "RETIRE_DELETED"]);
  const fieldNames = {
    comment: "名称", key: "触发词", keysecondary: "辅助触发词", disable: "停用", constant: "常驻",
    order: "读取顺序", position: "插入位置", depth: "插入深度", content: "正文", uid: "条目编号", extra: "工坊附带记录",
    probability: "触发概率", useProbability: "启用触发概率", matchWholeWords: "匹配完整词", caseSensitive: "区分大小写",
  };
  const changeLabels = { removed: "删除", added: "新增", updated: "更新" };
  const choiceLabels = {
    take_theirs: "采用作者新版", keep_ours: "保留我的改动", keep_mine: "保留我的改动",
    custom_merge: "手动合成", manual: "手动合成", defer: "暂存待处理",
  };
  const localChoiceLabels = { use_current: "沿用新版", keep_previous: "带入旧稿", archive_only: "单独归档旧稿" };
  const bookStatusLabels = { updated: "有新版", unchanged: "已同步", new: "新发现", missing: "未找到" };
  const mergeStatusLabels = {
    conflict: "需裁决",
    updated: "作者有更新",
    clean: "可直留",
    synced: "已同步",
    no_baseline: "无旧基线",
    auto_merged: "可自动合并",
    pending: "待确认",
  };
  const entryDownloads = new Set();

  StudioPage.title("工坊更新对比");
  for (const navLink of document.querySelectorAll("#studio-nav > a, .remote-shortcut")) {
    navLink.removeAttribute("aria-current");
  }
  const toolsToggle = document.querySelector("[data-workshop-tools-toggle]");
  if (toolsToggle) toolsToggle.dataset.active = "true";
  const mobileView = document.querySelector("[data-mobile-current-view]");
  if (mobileView) mobileView.textContent = "工坊工具";

  main.innerHTML = `
    <section class="updates-page ws-suite" data-updates-page>
      ${MingdingWorkshop.header("updates")}

      <section class="ws-card wu-books-panel" aria-labelledby="workshop-check-title" data-wu-books-panel>
        <div class="wu-panel-head">
          <div class="wu-panel-title-wrap">
            <h2 id="workshop-check-title" tabindex="-1">第三方世界书状态</h2>
            <p id="update-summary" class="ws-muted">正在扫描已挂载的第三方世界书…</p>
          </div>
          <div class="wu-head-actions">
            <button class="studio-action ws-primary" type="button" id="check-workshop" data-wu-check-all>${_wuIcon("refresh", 15)}<span>重新检查全部书</span></button>
          </div>
        </div>
        <div id="wu-book-strip" class="wu-book-strip" role="group" aria-label="第三方世界书筛选"></div>
        <div id="update-message" class="wu-status-line" role="status" aria-live="polite"></div>
        <div id="wu-relapse-slot" data-wu-relapse-slot></div>
      </section>

      <section class="ws-card wu-mods-panel" aria-labelledby="wu-mods-title" data-wu-mods-panel>
        <div class="wu-panel-head">
          <div class="wu-panel-title-wrap">
            <h2 id="wu-mods-title">已魔改的第三方条目 · 三方对照与裁决</h2>
            <p class="ws-muted">聚合展示本地档案修订与历史补丁，支持对照原件底本、作者新版与我的改动。复杂长文合并也可在聊天中让助手帮您比对并智能合成。</p>
          </div>
          <div id="wu-mods-filter-chip" class="wu-mods-filter-chip"></div>
        </div>
        <div id="wu-mods-list" class="wu-mods-list" data-wu-mods-list></div>
        <div id="update-result" class="wu-legacy-review"></div>
      </section>

      <section class="ws-card wu-delivery-panel" aria-labelledby="wu-delivery-title" data-wu-delivery-panel>
        <div class="wu-panel-head">
          <div class="wu-panel-title-wrap">
            <h2 id="wu-delivery-title">选择交付方式</h2>
            <p id="wu-recommendation-reason" class="ws-muted">根据改动条目数量与涉及世界书范围，为您推荐最省心的交付方式。</p>
          </div>
        </div>
        <div id="wu-delivery-grid" class="wu-delivery-grid">
          <article class="wu-delivery-card" data-delivery-mode="overlay_a">
            <div class="wu-delivery-head">
              <div>
                <h3>方式 A · 独立去标覆盖包</h3>
                <p class="ws-muted">适用：改少量条目或跨多本独立第三方世界书。自动剥离工坊标记，免重打整本，与原作者更新互不干扰。</p>
              </div>
              <span class="wu-rec-badge" data-rec-badge="overlay_a" hidden>推荐</span>
            </div>
            <p class="wu-delivery-scope" id="wu-overlay-scope"></p>
            <div class="wu-delivery-actions">
              <button type="button" class="studio-action" id="wu-export-overlay" data-wu-export-overlay>${_wuIcon("download", 15)}<span>生成并下载独立覆盖包</span></button>
            </div>
            <div id="wu-overlay-result" class="wu-delivery-receipt" role="status" aria-live="polite"></div>
          </article>

          <article class="wu-delivery-card" data-delivery-mode="compat_b">
            <div class="wu-delivery-head">
              <div>
                <h3>方式 B · 整本兼容版 DLC</h3>
                <p class="ws-muted">适用：对同一本大合集一次性批量深改大量条目。单文件直接覆盖，无需逐条停用原书条目。</p>
              </div>
              <span class="wu-rec-badge" data-rec-badge="compat_b" hidden>推荐</span>
            </div>
            <label class="ws-field wu-compat-picker">
              <span>选择目标世界书</span>
              <select id="wu-compat-book" aria-label="选择整本兼容版目标世界书">
                <option value="">等待读取世界书列表</option>
              </select>
            </label>
            <div class="wu-delivery-actions">
              <button type="button" class="studio-action" id="wu-export-compat" data-wu-export-compat>${_wuIcon("package", 15)}<span>生成并下载整本兼容版</span></button>
            </div>
            <div id="wu-compat-result" class="wu-delivery-receipt" role="status" aria-live="polite"></div>
          </article>
        </div>
      </section>

      <div class="wu-tools-stack" aria-label="更多维护工具">
        <details class="ws-card wu-fold workshop-fold" id="wu-adopt-fold" data-wu-adopt-fold>
          <summary>
            <span>收编以前在酒馆手改过的第三方条目</span>
            <small>以前直接在酒馆世界书里改过第三方角色或条目？选出后收编为本地档案，即可接入三方对照并导出方式 A 覆盖包。</small>
          </summary>
          <form class="wu-adopt-form" id="wu-adopt-form">
            <div class="wu-adopt-grid">
              <label class="ws-field">
                <span>所属第三方世界书</span>
                <select id="wu-adopt-book" aria-label="所属第三方世界书">
                  <option value="">请选择世界书</option>
                </select>
              </label>
              <label class="ws-field">
                <span>按条目名或 UID 筛选</span>
                <input type="search" id="wu-adopt-search" placeholder="输入条目名或 UID" autocomplete="off" disabled>
              </label>
              <label class="ws-field ws-wide">
                <span>选择曾手改过的条目</span>
                <select id="wu-adopt-entry" aria-label="选择曾手改过的条目" disabled>
                  <option value="">请先选择世界书</option>
                </select>
              </label>
              <label class="ws-field">
                <span>可选 · 旧作者原版 JSON（用于对齐底本差异）</span>
                <input type="file" id="wu-adopt-baseline" accept=".json,application/json">
                <small id="wu-adopt-baseline-hint" class="ws-muted">留空也可直接收编；若留有修改前的作者旧原版文件，载入后可精确还原修改底本。</small>
              </label>
              <label class="ws-field">
                <span>可选 · 本地档案名称</span>
                <input type="text" id="wu-adopt-name" placeholder="留空则沿用原条目名称" autocomplete="off">
              </label>
            </div>
            <div class="wu-actions-row">
              <button type="button" class="studio-action ws-primary" id="wu-adopt-submit" disabled>${_wuIcon("adopt", 15)}<span>收编入档案</span></button>
              <button type="button" class="studio-action" id="wu-adopt-clear-file" hidden>清除所选旧原版</button>
            </div>
            <div id="wu-adopt-status" class="wu-status-line" role="status" aria-live="polite"></div>
            <div id="wu-adopt-result" class="wu-adopt-receipt"></div>
          </form>
        </details>

        <details class="ws-card wu-fold workshop-fold" id="wu-manual-file-fold">
          <summary>
            <span>我有作者发来的新版文件（手动文件对比）</span>
            <small>作者直接发来了新版世界书 JSON？载入后即可与当前版本和本地改动逐项三方对照。</small>
          </summary>
          <div class="wu-manual-file-grid">
            <label class="ws-field">
              <span>更新范围</span>
              <select id="workshop-file-scope" aria-label="更新范围">
                <option value="file">仅检查所选文件（含单作者包）</option>
                <option value="collection">替换当前整本合集</option>
              </select>
            </label>
            <label class="ws-field">
              <span>选择新版 DLC 文件（.json）</span>
              <input type="file" id="workshop-file" accept=".json,application/json">
            </label>
          </div>
        </details>

        <details class="ws-card wu-fold workshop-fold workshop-shared" id="wu-shared-fold" aria-labelledby="workshop-shared-title" data-workshop-shared>
          <summary id="workshop-shared-title">
            <span>共用工坊标记处置</span>
            <small>原项目卸载或修复可能影响共用标记的自建条目。可下载已移除工坊标记的 JSON，或按对照在酒馆手动新建。</small>
          </summary>
          <div id="workshop-shared-content"></div>
        </details>

        <details class="ws-card wu-fold workshop-fold workshop-recovery" id="wu-recovery-fold">
          <summary>
            <span>从历史备份找回单个角色</span>
            <small>误删或改坏了角色时，可以从自动备份中挑一个角色另存为独立世界书。</small>
          </summary>
          <div id="workshop-backup"></div>
          <details class="update-file wu-sub-fold" id="independent-oc">
            <summary>从备份另存独立角色</summary>
            <p class="quiet">从合集备份找到你要保留的角色。另存后可在酒馆作为一本新世界书导入。</p>
            <form>
              <label class="ws-field"><span>合集备份版本</span><select id="oc-backup" disabled><option value="">等待加载备份</option></select></label>
              <label class="ws-field"><span>按人名筛选</span><input type="search" id="oc-search" disabled></label>
              <label class="ws-field"><span>备份里的条目</span><select id="oc-entry" disabled><option value="">请选择条目</option></select></label>
              <div class="wu-actions-row">
                <button class="studio-action ws-primary" type="button" id="oc-confirm" disabled>确认另存所选角色</button>
                <button class="studio-action" type="button" id="oc-reload">刷新备份列表</button>
              </div>
              <p id="oc-status" role="status" aria-live="polite"></p>
              <div id="oc-download" hidden><a class="studio-action ws-primary" download>下载独立世界书</a><p class="quiet"></p></div>
            </form>
          </details>
        </details>
      </div>
    </section>`;

  const section = main.querySelector(".updates-page");
  _wuEnhanceSelects(section);

  const summaryEl = section.querySelector("#update-summary");
  const messageEl = section.querySelector("#update-message");
  const bookStripEl = section.querySelector("#wu-book-strip");
  const relapseSlotEl = section.querySelector("#wu-relapse-slot");
  const modsListEl = section.querySelector("#wu-mods-list");
  const modsFilterChipEl = section.querySelector("#wu-mods-filter-chip");
  const result = section.querySelector("#update-result");
  const recReasonEl = section.querySelector("#wu-recommendation-reason");
  const overlayScopeEl = section.querySelector("#wu-overlay-scope");
  const overlayBtn = section.querySelector("#wu-export-overlay");
  const overlayResultEl = section.querySelector("#wu-overlay-result");
  const compatBookSelect = section.querySelector("#wu-compat-book");
  const compatBtn = section.querySelector("#wu-export-compat");
  const compatResultEl = section.querySelector("#wu-compat-result");
  const checkBtn = section.querySelector("#check-workshop");
  const picker = section.querySelector("#workshop-file");
  const fileScope = section.querySelector("#workshop-file-scope");
  const backupPane = section.querySelector("#workshop-backup");
  const sharedPane = section.querySelector("#workshop-shared-content");
  const sharedFold = section.querySelector("#wu-shared-fold");
  const manualFileFold = section.querySelector("#wu-manual-file-fold");
  const independent = section.querySelector("#independent-oc");

  const adoptFold = section.querySelector("#wu-adopt-fold");
  const adoptBookSelect = section.querySelector("#wu-adopt-book");
  const adoptSearchInput = section.querySelector("#wu-adopt-search");
  const adoptEntrySelect = section.querySelector("#wu-adopt-entry");
  const adoptBaselineInput = section.querySelector("#wu-adopt-baseline");
  const adoptBaselineHint = section.querySelector("#wu-adopt-baseline-hint");
  const adoptClearFileBtn = section.querySelector("#wu-adopt-clear-file");
  const adoptNameInput = section.querySelector("#wu-adopt-name");
  const adoptSubmitBtn = section.querySelector("#wu-adopt-submit");
  const adoptStatusEl = section.querySelector("#wu-adopt-status");
  const adoptResultEl = section.querySelector("#wu-adopt-result");

  const address = new URL(location.href);
  activeBookKey = address.searchParams.get("bookKey") || "";

  const fieldLabel = item => String(item.field_key || "").split(/,\s*/).map(key => fieldNames[key] || key).join("、");
  const entryTitle = item => (item.title || item.comment || item.character_name || "").replace(/^(?:\[(?:WS|DLC|角色|事件|扩展)\]\s*)+/u, "").trim() || "未命名条目";

  function setSource(source) {
    if (source === "file") address.searchParams.set("source", source);
    else address.searchParams.delete("source");
    history.replaceState(null, "", address);
  }

  function setBookKeyParam(bookKey) {
    if (bookKey) address.searchParams.set("bookKey", bookKey);
    else address.searchParams.delete("bookKey");
    history.replaceState(null, "", address);
  }

  async function call(path = "", body) {
    const response = await fetch(`/api/workshop-update${path}`, body !== undefined ? {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    } : { cache: "no-store" });
    const value = await response.json();
    if (!response.ok) throw new Error(value.error || "操作未能完成，请稍后重试。");
    return value;
  }

  function setPageMessage(text, isError = false) {
    messageEl.className = isError ? "wu-status-line error" : "wu-status-line quiet";
    messageEl.textContent = text;
  }

  bindIndependentOC(independent, call);
  bindSharedMarkers(sharedPane, call);

  function displayValue(value) {
    if (typeof value === "boolean") return value ? "是" : "否";
    if (Array.isArray(value)) return value.map(displayValue).join("、");
    if (value && typeof value === "object") return JSON.stringify(value, null, 2);
    return value == null ? "" : String(value);
  }

  function displayText(text, mode) {
    if (mode !== "entry_meta_patch") return text || "";
    try {
      return Object.entries(JSON.parse(text)).map(([key, value]) => `${fieldNames[key] || key}　${displayValue(value) || "空"}`).join("\n");
    } catch { return text || ""; }
  }

  function showCopy(label, text, version = "") {
    const content = String(text ?? "");
    return `<article class="wu-version-pane"><h4>${_wuEsc(label)}</h4><pre${content.length > 600 ? ' tabindex="0"' : ""}>${_wuEsc(content || "（这版没有这段内容）")}</pre>
      ${version && content ? `<button type="button" class="studio-action wu-mini-btn" data-copy-version="${_wuEsc(version)}" aria-label="复制${_wuEsc(label)}">复制</button>` : ""}</article>`;
  }

  function renderPair(before, after, beforeLabel, afterLabel, title = "") {
    return `<div class="update-pair">
      ${title ? `<h4>${_wuEsc(title)}</h4>` : ""}
      <p class="update-pair-label"><span class="diff-from">${_wuEsc(beforeLabel)}</span><span aria-hidden="true">→</span><span class="diff-to">${_wuEsc(afterLabel)}</span></p>
      ${before === after ? '<p class="quiet">两段内容相同。</p>' : `<div class="update-delta">${updateDiff(before, after)}</div>`}
      <details class="update-original"><summary>并排查看完整内容</summary>
        <div class="update-versions">${showCopy(beforeLabel, before)}${showCopy(afterLabel, after)}</div>
      </details>
    </div>`;
  }

  function renderBooksAndRelapse() {
    const books = Array.isArray(overview?.books) ? overview.books : [];
    const summary = overview?.summary || {};
    const disableAudit = overview?.disableAudit || { relapsed: [], checkedCount: 0, ok: true };
    const allRelapsed = Array.isArray(disableAudit.relapsed) ? disableAudit.relapsed : [];

    if (activeBookKey && !books.some(b => b.bookKey === activeBookKey)) {
      activeBookKey = "";
      setBookKeyParam("");
    }

    if (!books.length) {
      summaryEl.textContent = "当前未发现已挂载的第三方 DLC，您仍可在下方上传作者新版文件进行对比。";
      bookStripEl.innerHTML = `<p class="wu-empty-strip">尚未检测到已挂载的第三方世界书。若酒馆中新装了第三方 DLC，可点击右上角「重新检查全部书」，或展开下方「我有作者发来的新版文件」直接比对。</p>`;
    } else {
      const bookCount = Number(summary.bookCount ?? books.length);
      const updatedCount = Number(summary.updatedBookCount ?? books.filter(b => b.status === "updated").length);
      const modCount = Number(summary.modifiedCount ?? (overview?.modifications || []).length);
      const relapseCount = Number(summary.relapseCount ?? allRelapsed.length);
      const parts = [
        `共监控 ${bookCount} 本第三方世界书`,
        updatedCount > 0 ? `${updatedCount} 本有新版` : "均已同步",
        modCount > 0 ? `${modCount} 条已魔改` : "暂无魔改条目",
      ];
      if (relapseCount > 0) parts.push(`${relapseCount} 处原书旧条重新启用`);
      summaryEl.textContent = parts.join(" · ");

      const totalEntries = books.reduce((sum, b) => sum + (Number(b.entryCount) || 0), 0);
      const allCard = `<button type="button" class="wu-book-card wu-book-card--all" data-wu-book="" aria-pressed="${String(!activeBookKey)}">
        <div class="wu-book-card-top">
          <strong>全部第三方书</strong>
          <span class="wu-book-status" data-status="${updatedCount > 0 ? "updated" : "unchanged"}">${updatedCount > 0 ? `${updatedCount} 本有更新` : "全部已同步"}</span>
        </div>
        <div class="wu-book-card-meta">
          <span>${books.length} 本书 · ${totalEntries} 条</span>
          ${modCount > 0 ? `<span class="wu-book-mod-chip">改动 ${modCount} 条</span>` : ""}
          ${relapseCount > 0 ? `<span class="wu-book-relapse-chip">复燃 ${relapseCount}</span>` : ""}
        </div>
      </button>`;

      const bookDisplayName = book => book?.name || book?.bookName || book?.filename || book?.bookKey || "第三方世界书";
      const bookStatusOf = book => {
        if (book?.status) return String(book.status);
        if (book?.exists === false) return "missing";
        if (book?.updated) return "updated";
        if (book?.hasBaseline === false) return "new";
        return "unchanged";
      };
      const bookCards = books.map(book => {
        const status = bookStatusOf(book);
        const statusText = bookStatusLabels[status] || "已扫描";
        const isSelected = activeBookKey === book.bookKey;
        const mCount = Number(book.modifiedCount) || 0;
        const rCount = Number(book.disableRelapseCount ?? book.relapseCount) || 0;
        return `<button type="button" class="wu-book-card" data-wu-book="${_wuEsc(book.bookKey)}" data-book-status="${_wuEsc(status)}" aria-pressed="${String(isSelected)}">
          <div class="wu-book-card-top">
            <strong>${_wuEsc(bookDisplayName(book))}</strong>
            <span class="wu-book-status" data-status="${_wuEsc(status)}">${_wuEsc(statusText)}</span>
          </div>
          <div class="wu-book-card-meta">
            <span>${Number(book.entryCount) || 0} 条</span>
            ${mCount > 0 ? `<span class="wu-book-mod-chip">改动 ${mCount} 条</span>` : ""}
            ${rCount > 0 ? `<span class="wu-book-relapse-chip">复燃 ${rCount}</span>` : ""}
          </div>
        </button>`;
      }).join("");
      bookStripEl.innerHTML = allCard + bookCards;
    }

    const visibleRelapsed = activeBookKey
      ? allRelapsed.filter(item => item.bookKey === activeBookKey)
      : allRelapsed;

    if (visibleRelapsed.length > 0) {
      relapseSlotEl.innerHTML = `<aside class="wu-relapse-banner" role="region" aria-label="原书旧条重新启用提醒" data-wu-relapse-banner>
        <div class="wu-relapse-head">
          ${_wuIcon("alert", 18)}
          <div>
            <h3>原书旧条重新启用提醒（${visibleRelapsed.length} 处）</h3>
            <p>工坊更新可能重置了该条启用状态，请到酒馆原书中将其关闭，防止与您的覆盖包双触发。</p>
          </div>
        </div>
        <ul class="wu-relapse-list">${visibleRelapsed.map(item => `
          <li class="wu-relapse-item">
            <div class="wu-relapse-item-main">
              <span class="wu-relapse-book">${_wuEsc(item.bookName || item.bookKey || "第三方世界书")}</span>
              <strong>${_wuEsc(item.title || "原条目")}</strong>
              <code class="wu-uid-tag">UID ${_wuEsc(item.uid)}</code>
            </div>
            ${item.reason ? `<small class="wu-relapse-reason">${_wuEsc(item.reason)}</small>` : ""}
          </li>`).join("")}
        </ul>
      </aside>`;
    } else {
      relapseSlotEl.innerHTML = "";
    }
  }

  function renderModDiffBody(mod, rawDetail) {
    const detail = Array.isArray(rawDetail?.items)
      ? (rawDetail.items.find(item => item && (item.id === mod.id || (mod.dossierId && item.dossierId === mod.dossierId))) || rawDetail.items[0] || {})
      : (rawDetail || {});
    const base = String(detail?.baseContent ?? "");
    const local = String(detail?.localContent ?? "");
    const remote = String(detail?.remoteContent ?? "");
    const merged = String(detail?.mergedContent ?? "");
    const currentResolution = detail?.resolution || mod.resolution || "";
    const manualKey = `${mod.bookKey || ""}::${mod.id}`;
    const manualText = modManualDrafts.has(manualKey)
      ? modManualDrafts.get(manualKey)
      : (merged || local || remote);
    const manualOpen = currentResolution === "manual" || currentResolution === "custom_merge" || modManualDrafts.has(manualKey);

    let deltaBlocks = "";
    if (base) {
      const myChanged = base !== local;
      const authorChanged = base !== remote;
      if (myChanged) {
        deltaBlocks += `<div class="wu-diff-block">
          <p class="update-pair-label"><span class="diff-from">原件底本</span><span aria-hidden="true">→</span><span class="diff-to">我的改动</span></p>
          <div class="update-delta">${updateDiff(base, local)}</div>
        </div>`;
      }
      if (authorChanged) {
        deltaBlocks += `<div class="wu-diff-block">
          <p class="update-pair-label"><span class="diff-from">原件底本</span><span aria-hidden="true">→</span><span class="diff-to">作者新版</span></p>
          <div class="update-delta">${updateDiff(base, remote)}</div>
        </div>`;
      }
      if (myChanged && authorChanged && local !== remote) {
        deltaBlocks += `<div class="wu-diff-block">
          <p class="update-pair-label"><span class="diff-from">作者新版</span><span aria-hidden="true">↔</span><span class="diff-to">我的改动</span></p>
          <div class="update-delta">${updateDiff(remote, local)}</div>
        </div>`;
      }
      if (!myChanged && !authorChanged) {
        deltaBlocks = `<p class="quiet">原件底本、作者新版与我的改动三方内容一致。</p>`;
      }
    } else if (local !== remote) {
      deltaBlocks = `<div class="wu-diff-block">
        <p class="update-pair-label"><span class="diff-from">作者新版</span><span aria-hidden="true">↔</span><span class="diff-to">我的改动</span></p>
        <div class="update-delta">${updateDiff(remote, local)}</div>
      </div>`;
    } else {
      deltaBlocks = `<p class="quiet">作者新版与我的改动内容一致。</p>`;
    }

    const isTakeTheirs = currentResolution === "take_theirs";
    const isKeepMine = currentResolution === "keep_mine" || currentResolution === "keep_ours";
    const isManual = currentResolution === "manual" || currentResolution === "custom_merge";

    return `
      <div class="wu-mod-diff-wrap">
        ${deltaBlocks}
        <details class="update-original wu-threeway-fold">
          <summary>展开三方全文对照（原件底本 / 我的改动 / 作者新版）</summary>
          <div class="update-versions update-versions--three">
            ${showCopy("原件底本", base, "baseContent")}
            ${showCopy("我的改动", local, "localContent")}
            ${showCopy("作者新版", remote, "remoteContent")}
          </div>
        </details>
        <div class="wu-decision-bar" role="group" aria-label="三方裁决操作">
          <button type="button" class="studio-action" data-wu-resolve="take_theirs" aria-pressed="${String(isTakeTheirs)}">采用作者新版</button>
          <button type="button" class="studio-action" data-wu-resolve="keep_mine" aria-pressed="${String(isKeepMine)}">保留我的改动</button>
          <button type="button" class="studio-action" data-wu-resolve="manual" aria-pressed="${String(isManual)}">手动合成</button>
          <span class="wu-mod-resolve-status" data-wu-mod-status role="status"></span>
        </div>
        <div class="wu-manual-editor" data-wu-manual-editor${manualOpen ? "" : " hidden"}>
          <label class="ws-field">
            <span>手动合成最终内容</span>
            <textarea rows="8" data-wu-manual-text spellcheck="false">${_wuEsc(manualText)}</textarea>
          </label>
          <div class="wu-actions-row">
            <button type="button" class="studio-action ws-primary" data-wu-save-manual>保存手动合成</button>
            <span class="ws-muted">也可在聊天中让助手帮您比对并智能合成后直接写回。</span>
          </div>
        </div>
      </div>`;
  }

  function renderModifications() {
    const allMods = Array.isArray(overview?.modifications) ? overview.modifications : [];
    const books = Array.isArray(overview?.books) ? overview.books : [];
    const activeBook = books.find(b => b.bookKey === activeBookKey);
    const filtered = activeBookKey ? allMods.filter(m => m.bookKey === activeBookKey) : allMods;

    const activeBookLabel = activeBook ? (activeBook.name || activeBook.bookName || activeBook.filename || activeBook.bookKey) : "";
    if (activeBook) {
      modsFilterChipEl.innerHTML = `<span class="wu-active-filter">当前筛选：<strong>${_wuEsc(activeBookLabel)}</strong>
        <button type="button" class="studio-action wu-mini-btn" data-wu-clear-book>查看全部书</button></span>`;
    } else {
      modsFilterChipEl.innerHTML = "";
    }

    if (!filtered.length) {
      modsListEl.innerHTML = `<p class="wu-empty-strip">${
        activeBook
          ? `《${_wuEsc(activeBookLabel)}》暂无已魔改的档案修订或历史补丁。`
          : "当前还没有已魔改的第三方世界书档案或补丁；如以前直接在酒馆手改过条目，可展开下方「收编以前在酒馆手改过的第三方条目」。"
      }</p>`;
      return;
    }

    const openIds = new Set([...modsListEl.querySelectorAll("details.wu-mod-item[open]")].map(el => el.dataset.wuModKey));
    const upperMergeLabels = {
      CLEAN: "本地已改 · 原版未变",
      AUTO_MERGED: "已自动合并",
      CONFLICT_PAUSE: "存在冲突 · 待裁决",
      BLOCK_COLLISION: "区块碰撞 · 待裁决",
      RETIRE_DELETED: "作者已移除 · 待确认",
      UNCHANGED: "与原版一致",
      NO_BASELINE: "尚无原件底本",
    };
    modsListEl.innerHTML = filtered.map(mod => {
      const modKey = `${mod.bookKey || ""}::${mod.id}`;
      const kindLabel = mod.sourceType === "patch" ? "历史补丁" : "档案修订";
      const rawMerge = String(mod.mergeStatus || mod.status || "clean");
      const statusText = mergeStatusLabels[rawMerge] || mergeStatusLabels[rawMerge.toLowerCase()] || upperMergeLabels[rawMerge.toUpperCase()] || "待核对";
      const mergeTone = /conflict|collision|deleted/i.test(rawMerge) ? "red" : /updated|merged|no_baseline/i.test(rawMerge) ? "amber" : "neutral";
      const resLabel = mod.resolution ? (choiceLabels[mod.resolution] || mod.resolution) : "";
      const isOpen = openIds.has(modKey);
      const cachedDiff = modDiffCache.get(modKey);
      return `<details class="wu-mod-item" data-wu-mod-key="${_wuEsc(modKey)}" data-wu-mod-id="${_wuEsc(mod.id)}" data-wu-mod-book="${_wuEsc(mod.bookKey || "")}" data-wu-mod-type="${_wuEsc(mod.sourceType || "dossier")}" data-wu-dossier-id="${_wuEsc(mod.dossierId || "")}" data-wu-branch-id="${_wuEsc(mod.branchId || "main")}" data-wu-patch-id="${_wuEsc(mod.patchId || "")}"${isOpen ? " open" : ""}>
        <summary class="wu-mod-summary">
          <div class="wu-mod-summary-main">
            <span class="wu-kind-tag" data-kind="${_wuEsc(mod.sourceType || "dossier")}">${kindLabel}</span>
            <strong class="wu-mod-title">${_wuEsc(mod.title || "未命名条目")}</strong>
            <span class="wu-mod-meta">${_wuEsc(mod.bookName || mod.bookKey || "第三方世界书")}${mod.uid != null ? ` · UID ${_wuEsc(mod.uid)}` : ""}</span>
          </div>
          <div class="wu-mod-summary-tags">
            ${mod.disableRelapsed ? '<span class="wu-mod-pill" data-tone="red">原书已复燃</span>' : ""}
            <span class="wu-mod-pill" data-tone="${mergeTone}">${_wuEsc(statusText)}</span>
            ${resLabel ? `<span class="wu-mod-pill" data-tone="gold">已选：${_wuEsc(resLabel)}</span>` : ""}
          </div>
        </summary>
        <div class="wu-mod-body" data-wu-mod-body>
          ${cachedDiff ? renderModDiffBody(mod, cachedDiff) : '<p class="quiet">展开以载入三方对照内容…</p>'}
        </div>
      </details>`;
    }).join("");
  }

  function renderDeliveryPanel() {
    const rec = overview?.recommendation || {};
    const recommended = rec.recommended === "compat_b" ? "compat_b" : "overlay_a";
    const books = Array.isArray(overview?.books) ? overview.books : [];
    const mods = Array.isArray(overview?.modifications) ? overview.modifications : [];
    const scopedMods = activeBookKey ? mods.filter(m => m.bookKey === activeBookKey) : mods;

    recReasonEl.textContent = rec.reason || (recommended === "overlay_a"
      ? "当前改动条数较少或跨多本第三方世界书，推荐使用「方式 A · 独立去标覆盖包」。"
      : "当前对单本合集改动较多，推荐使用「方式 B · 整本兼容版 DLC」。");

    for (const card of section.querySelectorAll(".wu-delivery-card")) {
      const isRec = card.dataset.deliveryMode === recommended;
      card.classList.toggle("is-recommended", isRec);
      const badge = card.querySelector("[data-rec-badge]");
      if (badge) badge.hidden = !isRec;
    }

    overlayBtn.classList.toggle("ws-primary", recommended === "overlay_a");
    compatBtn.classList.toggle("ws-primary", recommended === "compat_b");

    const activeBook = books.find(b => b.bookKey === activeBookKey);
    const bookNameOf = b => b?.name || b?.bookName || b?.filename || b?.bookKey || "第三方世界书";
    const activeScopedMods = scopedMods.filter(m =>
      String(m.mergeStatus || m.status || "").toUpperCase() !== "UNCHANGED" || Boolean(m.adoptedManualEdit)
    );
    const packCount = activeScopedMods.length;
    overlayScopeEl.textContent = activeBook
      ? `本次将打包《${bookNameOf(activeBook)}》下的 ${packCount} 条已魔改条目为独立去标覆盖包。`
      : `本次将聚合打包全部第三方书下的 ${packCount} 条已魔改条目为独立去标覆盖包。`;
    overlayBtn.disabled = busy || packCount === 0;

    // 同步方式 B 目标世界书下拉与旧手改收编目标世界书下拉
    const prevCompat = compatBookSelect.value;
    const prevAdopt = adoptBookSelect.value;
    if (!books.length) {
      compatBookSelect.replaceChildren(new Option("暂无可选第三方世界书", ""));
      compatBookSelect.disabled = true;
      compatBtn.disabled = true;
      adoptBookSelect.replaceChildren(new Option("暂无已挂载的第三方世界书", ""));
      adoptBookSelect.disabled = true;
    } else {
      compatBookSelect.replaceChildren(...books.map(b => new Option(bookNameOf(b), b.bookKey)));
      compatBookSelect.disabled = busy;
      if (activeBookKey && books.some(b => b.bookKey === activeBookKey)) compatBookSelect.value = activeBookKey;
      else if (prevCompat && books.some(b => b.bookKey === prevCompat)) compatBookSelect.value = prevCompat;
      else compatBookSelect.value = books[0].bookKey;
      compatBtn.disabled = busy || !compatBookSelect.value;

      adoptBookSelect.replaceChildren(new Option("请选择第三方世界书", ""), ...books.map(b => new Option(bookNameOf(b), b.bookKey)));
      adoptBookSelect.disabled = busy;
      if (prevAdopt && books.some(b => b.bookKey === prevAdopt)) adoptBookSelect.value = prevAdopt;
      else if (activeBookKey && books.some(b => b.bookKey === activeBookKey)) adoptBookSelect.value = activeBookKey;
    }
    _wuSyncSelect(compatBookSelect);
    _wuSyncSelect(adoptBookSelect);
  }

  function renderProtected(items, open) {
    if (!items.length) return "";
    return `<details class="update-details" open>
      <summary>本地条目与待核对原件（${items.length}）</summary>
      <div class="update-comparisons">${items.map(item => {
        const outcome = localChoiceLabels[item.resolution] || ({
          missing: "新版缺少", unverified_missing: "新版缺少，身份待核对", local_revision: "同号本地版本有改动",
        })[item.status] ||
          `${item.new_origin === "verified_workshop" ? "已核验工坊条目占号" : "同号条目需核对"} · ${item.new_title || "新版未命名条目"}`;
        return `<details data-author-entry="${item.comparison_index}" data-remember="protected-${_wuEsc(item.uid)}" name="protected-update-comparisons" ${open(`protected-${item.uid}`)}>
          <summary>现装 DLC 合集《${_wuEsc(item.title)}》 · ${_wuEsc(outcome)}</summary><div class="entry-comparison"></div>
        </details>`;
      }).join("")}</div>
    </details>`;
  }

  function localVersionControls(item, compare) {
    const option = (choice, label) => `<button type="button" class="studio-action" data-local-choice="${choice}" data-local-uid="${_wuEsc(item.uid)}" aria-pressed="${item.resolution === choice}">${label}</button>`;
    const versionLink = (entry, prefix, label) => {
      if (!entry) return "";
      const url = URL.createObjectURL(new Blob([JSON.stringify(entry, null, 2) + "\n"], { type: "application/json" }));
      entryDownloads.add(url);
      return `<a class="studio-action" href="${_wuEsc(url)}" download="${prefix}-${_wuEsc(entry.uid)}.json">${label}</a>`;
    };
    const downloads = `<div class="update-decisions">${versionLink(compare.before_entry, "mingding-local-before", "下载更新前条目 JSON")}
      ${versionLink(compare.after_entry, "mingding-candidate", "下载新版条目 JSON")}</div>`;
    if (!report || report.status !== "checked") return downloads;
    if (item.status === "local_revision") {
      return `${downloads}<p>两份本地条目的编号和名称可对应。请核对这是不是你想沿用的编辑。</p>
        <div class="update-decisions">${option("use_current", "沿用新版")}${option("keep_previous", "旧稿带入兼容包")}</div>`;
    }
    if (item.status === "unverified_missing") {
      return `${downloads}<p>旧合集留下了原文，工坊标记无法确认归属。</p>
        <div class="update-decisions">${option("keep_previous", "旧稿带入兼容包")}${option("archive_only", "单独归档旧稿")}</div>`;
    }
    return downloads;
  }

  function renderVersions(item, newLabel) {
    const versions = [["修改时的原文", "base_text"], [newLabel, "theirs_text"], ["我的改法", "ours_text"]];
    const short = versions.every(([, key]) => (item[key] || "").length <= 24);
    return `<details class="update-original" ${short ? "open" : ""}><summary>查看三份原文</summary>
      <div class="update-versions update-versions--three ${short ? "update-versions--short" : ""}">${versions.map(([label, key]) => showCopy(label, String(item[key] ?? ""), key)).join("")}</div>
    </details>`;
  }

  function renderChoice(item, label) {
    const canKeep = item.action === "CONFLICT_PAUSE" && item.can_keep !== false && (item.target_uid_in_theirs != null || item.mode === "entry_create");
    const description = canKeep && !item.reason?.startsWith("已找到此前")
      ? "你和作者都改了这里。" : item.reason || "新版暂时找不到能准确对应的位置。";
    const author = displayText(item.theirs_text, item.mode);
    const own = displayText(item.ours_text, item.mode);
    return `<article class="update-issue" data-patch="${_wuEsc(item.patch_id)}">
      <h3>${_wuEsc(entryTitle(item))} · ${_wuEsc(fieldLabel(item))}</h3><p class="quiet">${_wuEsc(description)}</p>
      ${canKeep && author !== own ? `<div class="update-delta">${updateDiff(author, own)}</div>` : ""}
      ${renderVersions(item, label)}
      <div class="update-decisions">
        <button type="button" class="studio-action" data-choice="take_theirs">用${_wuEsc(label)}</button>
        ${canKeep ? '<button type="button" class="studio-action" data-choice="keep_ours">保留我的改法</button>' : '<button type="button" class="studio-action" data-choice="defer">暂存我的改法</button>'}
      </div>
      ${canKeep ? `<details class="update-original"><summary>自己合并</summary>
        <label class="ws-field"><span>${item.mode === "entry_meta_patch" ? "最终设置（JSON）" : "最终内容"}</span><textarea rows="6">${_wuEsc(item.ours_text ?? item.theirs_text ?? "")}</textarea></label>
        <button type="button" class="studio-action ws-primary" data-choice="custom_merge">保存我的改法</button>
      </details>` : ""}
    </article>`;
  }

  function renderLegacyReport() {
    for (const url of entryDownloads) URL.revokeObjectURL(url);
    entryDownloads.clear();
    if (!report) {
      backupPane.innerHTML = '<p class="workshop-empty">检查现装工坊更新时，会先保存合集恢复副本。</p>';
      sharedPane.innerHTML = sharedMarkerGroups([], true);
      result.innerHTML = "";
      return;
    }
    const opened = new Set([...result.querySelectorAll("details[open][data-remember]")].map(detail => detail.dataset.remember));
    const open = id => opened.has(id) ? "open" : "";
    const unchecked = report.status === "unchecked";

    backupPane.innerHTML = report.original_backup
      ? `<div class="workshop-backup-line"><p>已保存此次检查使用的现装合集。</p>
          <a class="studio-action" download href="/api/workshop-update/original?name=${encodeURIComponent(report.original_backup)}">下载现装合集备份</a></div>`
      : '<p class="workshop-empty">检查现装工坊更新时，会先保存合集恢复副本。</p>';

    const shared = report.shared_workshop_keys || [];
    sharedPane.innerHTML = sharedMarkerGroups(shared, unchecked || report.source !== "workshop");
    if (shared.length > 0 && sharedFold) {
      sharedFold.open = true;
    }

    if (unchecked) {
      result.innerHTML = "";
      return;
    }
    const protectedEntries = report.protected_local || [];
    const plain = {
      recorded: "已记住当前版本。下次在酒馆工坊更新后，就能查看变化。",
      unchanged: "",
      unrecognized: "这份世界书暂时读不到工坊条目。请确认酒馆工坊更新的是这份 DLC。",
    };
    if (Object.hasOwn(plain, report.status)) {
      const protectedHtml = renderProtected(protectedEntries, open);
      if (protectedHtml || plain[report.status]) {
        result.innerHTML = `<section class="update-result wu-legacy-box" aria-label="单书兼容核查">
          ${plain[report.status] ? `<p class="quiet">${_wuEsc(plain[report.status])}</p>` : ""}
          ${protectedHtml}
        </section>`;
      } else {
        result.innerHTML = "";
      }
      return;
    }

    const choices = report.choices || {};
    const withdrawn = new Set(report.withdrawn || []);
    const checks = Array.isArray(report.checks) ? report.checks : [];
    const changes = Array.isArray(report.changes) ? report.changes : [];
    const decisions = checks.filter(item => required.has(item.action));
    const pending = decisions.filter(item => !choices[item.patch_id] && !withdrawn.has(item.patch_id));
    const current = pending[0];
    const active = item => !withdrawn.has(item.patch_id) && (
      item.action === "CARRY_FORWARD" || ["keep_ours", "custom_merge"].includes(choices[item.patch_id])
    );
    const own = protectedEntries.length > 0 || checks.some(active);
    const sourceLabel = report.source === "file" ? "文件里的新版" : "工坊新版";
    const authorLabel = report.source === "file" ? "所选文件与原版" : "作者更新前后";
    const changed = changes.length;
    const missing = protectedEntries.filter(item => item.status === "missing").length;
    const collisions = protectedEntries.filter(item => item.status === "collision").length;
    const pendingLocal = protectedEntries.filter(item => ["local_revision", "unverified_missing"].includes(item.status) && !item.resolution).length;
    const local = checks.filter(item => typeof item.base_text === "string" && typeof item.ours_text === "string");
    const state = collisions ? "请先处理本地条目编号冲突"
      : (pendingLocal || current) ? `单书兼容审查：还有 ${pendingLocal + pending.length} 项改动等你选择`
      : report.file_ready ? "单书兼容包已生成"
      : own ? "单书兼容核查完成，可生成整本兼容包"
      : report.replace_installed ? "可以直接使用新版" : "所选新版文件已完成比对";

    const hasAnything = Boolean(collisions || missing || protectedEntries.length || current || report.file_ready || changed || local.length || report.source === "file");
    if (!hasAnything) {
      result.innerHTML = "";
      return;
    }

    result.innerHTML = `<section class="update-result wu-legacy-box" aria-label="单书兼容与文件比对结果">
      <h3 tabindex="-1">${_wuEsc(state)}</h3>
      ${collisions ? `<p>${collisions} 个旧合集条目与新版共用编号。可以分别下载两份原文，用已核对编号的整本文件重新检查。</p>` : ""}
      ${missing ? `<p>${missing} 个受保护的本地条目在新版中缺少，生成整本兼容包时会原样带入。</p>` : ""}
      ${renderProtected(protectedEntries, open)}
      ${current ? renderChoice(current, sourceLabel) : ""}
      ${!collisions && !pendingLocal && !current && own && !report.file_ready ? `<div class="wu-actions-row"><button type="button" class="studio-action ws-primary" data-generate>生成整本兼容包</button></div>` : ""}
      ${report.file_ready ? `<div class="wu-actions-row"><a class="studio-action ws-primary" download href="/api/workshop-update/download?${query({ source: report.source, review: report.id })}">${_wuIcon("download", 14)}下载兼容包</a></div>` : ""}
      ${changed ? `<details class="update-details"><summary>${authorLabel}（${changed} 条变动）</summary><div class="update-comparisons">
        ${changes.map((item, index) => `<details data-author-entry="${index}" name="author-update-comparisons"><summary>${_wuEsc(entryTitle(item))} · ${_wuEsc(changeLabels[item.change] || "已变动")}</summary><div class="entry-comparison"></div></details>`).join("")}
      </div></details>` : ""}
      ${local.length ? `<details class="update-details" data-remember="local" ${open("local")}><summary>历史补丁明细（${local.length}）</summary><div class="update-comparisons">
        ${local.map(item => {
          const id = item.patch_id;
          const inactive = withdrawn.has(id);
          const label = inactive ? "已撤回" : choiceLabels[choices[id]] || ({
            CARRY_FORWARD: "保留", USE_AUTHOR: "采用作者版", SUPERSEDED_BY_AUTHOR: "作者版已采用",
          })[item.action] || "待选择";
          return `<details data-local-entry="${_wuEsc(id)}" data-remember="${_wuEsc(id)}" name="local-update-comparisons" ${open(id)}>
            <summary>${_wuEsc(entryTitle(item))} · ${_wuEsc(fieldLabel(item))}　<span class="quiet">${_wuEsc(label)}</span></summary>
            <div class="entry-comparison"></div>
            ${inactive || active(item) ? `<button type="button" class="studio-action wu-mini-btn" data-toggle-patch="${_wuEsc(id)}" data-enable="${inactive}">${inactive ? "恢复这项改法" : "撤回这项改法"}</button>` : ""}
          </details>`;
        }).join("")}
      </div></details>` : ""}
    </section>`;
  }

  function renderAll() {
    renderBooksAndRelapse();
    renderModifications();
    renderDeliveryPanel();
    renderLegacyReport();
  }

  async function refreshOverview({ checkAll = false, statusText = "" } = {}) {
    if (statusText) setPageMessage(statusText);
    const overviewPath = activeBookKey ? `/overview?${query({ bookKey: activeBookKey })}` : "/overview";
    const nextOverview = checkAll
      ? await call("/check-all", activeBookKey ? { bookKey: activeBookKey } : {})
      : await call(overviewPath);
    overview = nextOverview;
    modDiffCache.clear();
    if (!activeBookKey && overview?.activeBookKey && !address.searchParams.has("bookKey")) {
      // 默认展示全部第三方书，保留用户手动切换聚焦的能力
    }
  }

  async function refreshLegacyQuiet(sourceParam = "") {
    try {
      report = await call(sourceParam === "file" ? "?source=file" : "");
    } catch {
      report = null;
    }
  }

  async function runBusy(label, action) {
    if (busy) return;
    busy = true;
    checkBtn.disabled = true;
    overlayBtn.disabled = true;
    compatBtn.disabled = true;
    setPageMessage(label);
    try {
      await action();
      setPageMessage("");
    } catch (error) {
      setPageMessage(error.message || "操作未能完成，请重试。", true);
    } finally {
      busy = false;
      checkBtn.disabled = false;
      renderAll();
    }
  }

  // 事件 1：重新检查全部书
  checkBtn.addEventListener("click", () => runBusy("正在重新扫描全部第三方世界书…", async () => {
    await refreshOverview({ checkAll: true });
    try {
      report = await call("/check", {});
      setSource(report.source);
    } catch {
      // 无 primary_dlc 或纯多独立书时静默忽略旧单书检查错误
    }
  }));

  // 事件 2：切换第三方书筛选
  bookStripEl.addEventListener("click", event => {
    const card = event.target.closest("[data-wu-book]");
    if (!card || busy) return;
    const nextKey = card.dataset.wuBook || "";
    if (nextKey === activeBookKey) return;
    activeBookKey = nextKey;
    setBookKeyParam(activeBookKey);
    renderAll();
  });

  modsFilterChipEl.addEventListener("click", event => {
    if (!event.target.closest("[data-wu-clear-book]")) return;
    activeBookKey = "";
    setBookKeyParam("");
    renderAll();
  });

  // 事件 3：展开魔改条目懒加载三方对照
  modsListEl.addEventListener("toggle", async event => {
    const detailEl = event.target;
    if (!detailEl.matches?.("details.wu-mod-item") || !detailEl.open) return;
    const modKey = detailEl.dataset.wuModKey;
    const bodyEl = detailEl.querySelector("[data-wu-mod-body]");
    if (!bodyEl || detailEl.dataset.loaded === "true") return;
    const mod = (overview?.modifications || []).find(m => `${m.bookKey || ""}::${m.id}` === modKey);
    if (!mod) return;
    detailEl.dataset.loaded = "true";
    bodyEl.innerHTML = '<p class="quiet">正在读取三方对照内容…</p>';
    try {
      const diff = await call(`/mod-diff?${query({ bookKey: mod.bookKey || "", id: mod.id })}`);
      modDiffCache.set(modKey, diff);
      if (!modsListEl.contains(detailEl)) return;
      bodyEl.innerHTML = renderModDiffBody(mod, diff);
    } catch (error) {
      delete detailEl.dataset.loaded;
      if (!modsListEl.contains(detailEl)) return;
      bodyEl.innerHTML = `<p class="error">${_wuEsc(error.message || "无法读取三方对照详情。")}</p>`;
    }
  }, true);

  // 事件 4：三方对照裁决与复制
  modsListEl.addEventListener("click", async event => {
    const btn = event.target.closest("button");
    if (!btn) return;
    const detailEl = btn.closest("details.wu-mod-item");
    if (!detailEl) return;
    const modKey = detailEl.dataset.wuModKey;
    const mod = (overview?.modifications || []).find(m => `${m.bookKey || ""}::${m.id}` === modKey);
    const cached = modDiffCache.get(modKey);

    if (btn.hasAttribute("data-copy-version") && cached) {
      const text = String(cached[btn.dataset.copyVersion] ?? "");
      try {
        await window.StudioControls?.copyText?.(text) || navigator.clipboard.writeText(text);
        btn.textContent = "已复制";
        setTimeout(() => { if (btn.isConnected) btn.textContent = "复制"; }, 1800);
      } catch {
        setPageMessage("剪贴板暂不可用，可选中原文复制。", true);
      }
      return;
    }

    if (btn.hasAttribute("data-wu-resolve") && mod) {
      const choice = btn.dataset.wuResolve;
      const editor = detailEl.querySelector("[data-wu-manual-editor]");
      if (choice === "manual") {
        if (editor) {
          editor.hidden = false;
          editor.querySelector("textarea")?.focus();
        }
        return;
      }
      await submitModResolution(detailEl, mod, choice, undefined);
      return;
    }

    if (btn.hasAttribute("data-wu-save-manual") && mod) {
      const textarea = detailEl.querySelector("[data-wu-manual-text]");
      const text = textarea ? textarea.value : "";
      modManualDrafts.set(modKey, text);
      await submitModResolution(detailEl, mod, "manual", text);
    }
  });

  modsListEl.addEventListener("input", event => {
    const ta = event.target.closest("[data-wu-manual-text]");
    if (!ta) return;
    const detailEl = ta.closest("details.wu-mod-item");
    if (detailEl) modManualDrafts.set(detailEl.dataset.wuModKey, ta.value);
  });

  async function submitModResolution(detailEl, mod, resolution, text) {
    const statusEl = detailEl.querySelector("[data-wu-mod-status]");
    const buttons = [...detailEl.querySelectorAll("[data-wu-resolve], [data-wu-save-manual]")];
    buttons.forEach(b => { b.disabled = true; });
    if (statusEl) { statusEl.className = "wu-mod-resolve-status quiet"; statusEl.textContent = "正在保存裁决…"; }
    try {
      if (mod.sourceType === "patch" && report?.id) {
        const legacyMap = { take_theirs: "take_theirs", keep_mine: "keep_ours", manual: "custom_merge" };
        report = await call("/choose", {
          source: report.source,
          review: report.id,
          patch: mod.patchId || mod.id,
          resolution: legacyMap[resolution] || resolution,
          text: resolution === "manual" ? text : undefined,
        });
      } else {
        await call("/resolve-dossier", {
          dossierId: mod.dossierId || mod.id,
          branchId: mod.branchId || "main",
          resolution,
          text: resolution === "manual" ? text : undefined,
          bookKey: mod.bookKey || "",
        });
      }
      await refreshOverview();
      renderAll();
      setPageMessage(`已保存《${mod.title || "条目"}》的裁决：${choiceLabels[resolution] || resolution}。`);
    } catch (error) {
      if (statusEl) { statusEl.className = "wu-mod-resolve-status error"; statusEl.textContent = error.message || "保存失败，请重试。"; }
    } finally {
      buttons.forEach(b => { if (b.isConnected) b.disabled = false; });
    }
  }

  // 事件 5：方式 A 独立去标覆盖包导出
  async function exportOverlayPackage(payload, targetEl) {
    targetEl.innerHTML = '<p class="quiet">正在剥离工坊标记并生成独立覆盖包…</p>';
    try {
      const receipt = await call("/export-overlay", payload || {});
      const outUrl = new URL(receipt.downloadURL, location.href);
      const href = outUrl.pathname + outUrl.search;
      const warningsHtml = Array.isArray(receipt.warnings) && receipt.warnings.length
        ? `<ul class="wu-receipt-warnings">${receipt.warnings.map(w => `<li>${_wuEsc(w)}</li>`).join("")}</ul>`
        : "";
      targetEl.innerHTML = `
        <div class="wu-receipt-box" data-mode="overlay_a">
          <div class="wu-receipt-head">
            <div>
              <strong>独立覆盖包已就绪（共 ${Number(receipt.entryCount) || 0} 条）</strong>
              <span class="ws-muted">${_wuEsc(receipt.filename || "overlay.json")}</span>
            </div>
            <a class="studio-action ws-primary" href="${_wuEsc(href)}" download="${_wuEsc(receipt.filename || "overlay.json")}">${_wuIcon("download", 14)}下载覆盖包</a>
          </div>
          ${warningsHtml}
          ${renderDisableChecklistBlock(receipt.disableChecklist || [], "酒馆原书停用清单")}
        </div>`;
      targetEl.querySelector("a[download]")?.click();
    } catch (error) {
      targetEl.innerHTML = `<p class="error">${_wuEsc(error.message || "生成独立覆盖包失败，请重试。")}</p>`;
    }
  }

  overlayBtn.addEventListener("click", () => {
    if (busy) return;
    exportOverlayPackage(activeBookKey ? { bookKey: activeBookKey } : {}, overlayResultEl);
  });

  // 事件 6：方式 B 整本兼容版 DLC 导出
  compatBtn.addEventListener("click", async () => {
    if (busy || !compatBookSelect.value) return;
    compatResultEl.innerHTML = '<p class="quiet">正在生成整本兼容版 DLC…</p>';
    try {
      const receipt = await call("/export-compat", {
        bookKey: compatBookSelect.value,
        source: report?.source || undefined,
        review: report?.id || undefined,
      });
      const outUrl = new URL(receipt.downloadURL, location.href);
      const href = outUrl.pathname + outUrl.search;
      compatResultEl.innerHTML = `
        <div class="wu-receipt-box" data-mode="compat_b">
          <div class="wu-receipt-head">
            <div>
              <strong>整本兼容版已就绪（已合入 ${Number(receipt.appliedCount) || 0} 条改动）</strong>
              <span class="ws-muted">${_wuEsc(receipt.bookName || compatBookSelect.value)} · ${_wuEsc(receipt.filename || "compat.json")}</span>
            </div>
            <a class="studio-action ws-primary" href="${_wuEsc(href)}" download="${_wuEsc(receipt.filename || "compat.json")}">${_wuIcon("download", 14)}下载整本兼容版</a>
          </div>
        </div>`;
      compatResultEl.querySelector("a[download]")?.click();
    } catch (error) {
      compatResultEl.innerHTML = `<p class="error">${_wuEsc(error.message || "生成整本兼容版失败，请重试。")}</p>`;
    }
  });

  // 事件 7：收编旧酒馆手改条目
  function syncAdoptEntryOptions() {
    const previous = adoptEntrySelect.value;
    const norm = text => String(text || "").normalize("NFKC").toLocaleLowerCase("zh-CN");
    const terms = norm(adoptSearchInput.value).trim().split(/\s+/u).filter(Boolean);
    const matches = adoptEntries.filter(row => terms.every(term =>
      norm(row.title).includes(term) || String(row.uid).includes(term)));
    adoptEntrySelect.replaceChildren(
      new Option(matches.length ? `请选择条目（${matches.length} 条可选）` : "没有匹配条目", ""),
      ...matches.map(row => new Option(`${row.title || "未命名"}（UID ${row.uid}${row.disabled ? " · 已停用" : ""}）`, String(row.uid))),
    );
    if (matches.some(row => String(row.uid) === previous)) adoptEntrySelect.value = previous;
    adoptEntrySelect.disabled = !adoptBookSelect.value || !matches.length;
    adoptSearchInput.disabled = !adoptEntries.length;
    adoptSubmitBtn.disabled = !adoptBookSelect.value || !adoptEntrySelect.value;
    _wuSyncSelect(adoptEntrySelect);
  }

  async function loadAdoptBookEntries() {
    const bookKey = adoptBookSelect.value;
    adoptEntries = [];
    adoptResultEl.innerHTML = "";
    if (!bookKey) {
      adoptEntrySelect.replaceChildren(new Option("请先选择世界书", ""));
      adoptEntrySelect.disabled = true;
      adoptSearchInput.disabled = true;
      adoptSubmitBtn.disabled = true;
      _wuSyncSelect(adoptEntrySelect);
      return;
    }
    adoptStatusEl.className = "wu-status-line quiet";
    adoptStatusEl.textContent = "正在读取该世界书的条目清单…";
    try {
      const payload = await call(`/book-entries?${query({ bookKey })}`);
      adoptEntries = Array.isArray(payload) ? payload : (Array.isArray(payload?.entries) ? payload.entries : []);
      syncAdoptEntryOptions();
      adoptStatusEl.textContent = adoptEntries.length ? "" : "这本书里没有可选条目。";
    } catch (error) {
      adoptStatusEl.className = "wu-status-line error";
      adoptStatusEl.textContent = error.message || "无法读取该书条目列表。";
    }
  }

  adoptFold.addEventListener("toggle", () => {
    if (adoptFold.open) {
      _wuEnhanceSelects(adoptFold);
      if (adoptBookSelect.value && !adoptEntries.length) loadAdoptBookEntries();
    }
  });
  adoptBookSelect.addEventListener("change", loadAdoptBookEntries);
  adoptSearchInput.addEventListener("input", syncAdoptEntryOptions);
  adoptEntrySelect.addEventListener("change", () => {
    adoptSubmitBtn.disabled = !adoptBookSelect.value || !adoptEntrySelect.value;
    _wuSyncSelect(adoptEntrySelect);
  });
  adoptBaselineInput.addEventListener("change", async () => {
    const file = adoptBaselineInput.files?.[0];
    if (!file) {
      adoptOldBookJson = null;
      adoptClearFileBtn.hidden = true;
      adoptBaselineHint.textContent = "留空也可直接收编；若留有修改前的作者旧原版文件，载入后可精确还原修改底本。";
      return;
    }
    try {
      adoptOldBookJson = JSON.parse(await file.text());
      adoptClearFileBtn.hidden = false;
      adoptBaselineHint.textContent = `已载入旧作者原版：${file.name}（收编时将自动对齐底本差异）。`;
    } catch {
      adoptOldBookJson = null;
      adoptBaselineInput.value = "";
      adoptClearFileBtn.hidden = true;
      adoptStatusEl.className = "wu-status-line error";
      adoptStatusEl.textContent = "所选旧原版 JSON 无法解析，请确认是完整的世界书文件。";
    }
  });
  adoptClearFileBtn.addEventListener("click", () => {
    adoptOldBookJson = null;
    adoptBaselineInput.value = "";
    adoptClearFileBtn.hidden = true;
    adoptBaselineHint.textContent = "留空也可直接收编；若留有修改前的作者旧原版文件，载入后可精确还原修改底本。";
  });
  adoptSubmitBtn.addEventListener("click", async () => {
    if (!adoptBookSelect.value || !adoptEntrySelect.value) return;
    adoptSubmitBtn.disabled = true;
    adoptStatusEl.className = "wu-status-line quiet";
    adoptStatusEl.textContent = "正在收编为本地档案…";
    adoptResultEl.innerHTML = "";
    try {
      const payload = {
        bookKey: adoptBookSelect.value,
        uid: Number.isFinite(Number(adoptEntrySelect.value)) ? Number(adoptEntrySelect.value) : adoptEntrySelect.value,
      };
      if (adoptOldBookJson) payload.oldOriginalBook = adoptOldBookJson;
      const customName = adoptNameInput.value.trim();
      if (customName) payload.name = customName;
      const receipt = await call("/adopt-manual", payload);
      adoptStatusEl.textContent = "";
      const dossierHref = receipt.url || `/?dossier=${encodeURIComponent(receipt.dossierId)}`;
      const alignText = receipt.baselineAligned
        ? (receipt.hasDiffFromOriginal ? "已对齐旧原版底本并识别到你的改动。" : "已对齐旧原版底本（当前正文与旧原版一致）。")
        : "已按当前酒馆内容建档入库。";
      adoptResultEl.innerHTML = `<div class="wu-receipt-box">
        <div class="wu-receipt-head">
          <div>
            <strong>${receipt.created === false ? "已关联现有档案" : "已收编入档案"}：《${_wuEsc(receipt.name || "未命名")}》</strong>
            <span class="ws-muted">${_wuEsc(receipt.bookName || receipt.bookKey)} · UID ${_wuEsc(receipt.uid)} · ${_wuEsc(alignText)}</span>
          </div>
          <div class="wu-actions-row">
            <a class="studio-action" href="${_wuEsc(dossierHref)}">${_wuIcon("dossier", 14)}打开档案</a>
            ${receipt.overlayReady !== false ? `<button type="button" class="studio-action ws-primary" data-wu-adopt-export data-book-key="${_wuEsc(receipt.bookKey || "")}" data-dossier-id="${_wuEsc(receipt.dossierId || "")}">${_wuIcon("download", 14)}导出此条方式 A 覆盖包</button>` : ""}
          </div>
        </div>
        <div data-wu-adopt-overlay-slot></div>
      </div>`;
      await refreshOverview();
      renderAll();
    } catch (error) {
      adoptStatusEl.className = "wu-status-line error";
      adoptStatusEl.textContent = error.message || "收编失败，请稍后重试。";
    } finally {
      adoptSubmitBtn.disabled = !adoptBookSelect.value || !adoptEntrySelect.value;
    }
  });
  adoptResultEl.addEventListener("click", event => {
    const btn = event.target.closest("[data-wu-adopt-export]");
    if (!btn) return;
    const slot = adoptResultEl.querySelector("[data-wu-adopt-overlay-slot]");
    if (!slot) return;
    exportOverlayPackage({
      bookKey: btn.dataset.bookKey || undefined,
      dossierIds: btn.dataset.dossierId ? [btn.dataset.dossierId] : undefined,
    }, slot);
  });

  // 事件 8：手动上传作者新版文件比对（保留既有行为）
  manualFileFold.addEventListener("toggle", () => {
    if (manualFileFold.open) _wuEnhanceSelects(manualFileFold);
  });
  picker.addEventListener("change", () => {
    const file = picker.files?.[0];
    if (!file) return;
    const replaceInstalled = fileScope.value === "collection";
    runBusy("正在读取并比对新版文件…", async () => {
      let book;
      try { book = JSON.parse(await file.text()); } catch { throw new Error("这个文件打不开。请选择完整的新版 DLC 文件。"); }
      report = await call("/check", { book, replaceInstalled });
      setSource(report.source);
      await refreshOverview().catch(() => {});
    }).finally(() => {
      picker.value = "";
      result.querySelector("h3[tabindex]")?.focus({ preventScroll: true });
    });
  });

  // 事件 9：传统单书兼容审查区域交互（100% 保留兼容）
  result.addEventListener("click", event => {
    const button = event.target.closest("button");
    if (!button || busy || !report) return;
    if (button.hasAttribute("data-copy-version")) {
      const { patch, localEntry } = button.closest("[data-patch], [data-local-entry]").dataset;
      const item = (report.checks || []).find(c => c.patch_id === (patch || localEntry));
      const version = button.dataset.copyVersion;
      const content = version === "custom" ? report.custom_texts?.[item.patch_id] : item?.[version];
      Promise.resolve().then(() => navigator.clipboard.writeText(String(content ?? ""))).then(() => {
        setPageMessage("已复制原文。");
        button.textContent = "已复制";
      }, () => {
        setPageMessage("剪贴板暂不可用，可选中原文复制。", true);
      });
      return;
    }
    const body = { source: report.source, review: report.id };
    if (button.dataset.localChoice) {
      runBusy("正在保存本地条目的选择…", async () => {
        report = await call("/choose", { ...body, localUid: button.dataset.localUid, resolution: button.dataset.localChoice });
      });
    }
    if (button.hasAttribute("data-generate")) {
      runBusy("正在生成兼容包…", async () => {
        report = await call("/generate", body);
      });
    }
    if (button.dataset.togglePatch) {
      const enabled = button.dataset.enable === "true";
      const patch = button.dataset.togglePatch;
      runBusy(enabled ? "正在恢复这项改法…" : "正在撤回这项改法…", async () => {
        report = await call("/toggle-patch", { ...body, patch, enabled });
      });
    }
    if (button.dataset.choice) {
      const item = button.closest("[data-patch]");
      runBusy("正在保存选择…", async () => {
        report = await call("/choose", {
          ...body,
          patch: item.dataset.patch,
          resolution: button.dataset.choice,
          text: button.dataset.choice === "custom_merge" ? item.querySelector("textarea").value : undefined,
        });
      });
    }
  });

  result.addEventListener("toggle", async event => {
    const entry = event.target;
    const { authorEntry, localEntry } = entry.dataset || {};
    if (!entry.open || entry.dataset.loaded || (authorEntry == null && localEntry == null) || !report) return;
    const output = entry.querySelector(".entry-comparison");
    entry.dataset.loaded = "true";
    if (localEntry != null) {
      const item = (report.checks || []).find(c => c.patch_id === localEntry);
      if (!item) return;
      const before = item.mode === "entry_create" ? "" : displayText(item.base_text, item.mode);
      const original = required.has(item.action)
        ? renderVersions(item, report.source === "file" ? "文件里的新版" : "工坊新版")
        : renderPair(before, displayText(item.ours_text, item.mode), "修改时的原文", "我的改法");
      const custom = report.custom_texts?.[localEntry];
      const merged = typeof custom === "string"
        ? `<details class="update-original"><summary>查看手动合成结果</summary>${showCopy("保存的合成稿", custom, "custom")}</details>`
        : "";
      output.innerHTML = original + merged;
      return;
    }
    output.textContent = "正在读取两份原文…";
    try {
      const compare = await call(`/entry?${query({ source: report.source, review: report.id, index: authorEntry })}`);
      if (!result.contains(entry)) return;
      const primaryFields = (compare.fields || []).filter(field => !["uid", "extra"].includes(field.key)).slice(0, 2);
      const otherFields = (compare.fields || []).filter(field => !primaryFields.includes(field));
      const protectedEntry = Object.hasOwn(compare, "before_entry");
      const beforeLabel = protectedEntry ? "更新前本地条目" : "更新前原版";
      const afterLabel = report.source === "file" ? "所选文件" : "更新后原版";
      const pairs = fields => fields.map(field => renderPair(displayValue(field.before), displayValue(field.after),
        beforeLabel, afterLabel, fieldNames[field.key] || field.key)).join("");
      output.innerHTML = pairs(primaryFields)
        + (otherFields.length ? `<details class="update-original"><summary>其他字段（${otherFields.length}）</summary>${pairs(otherFields)}</details>` : "")
        + (protectedEntry ? `<details class="update-original"><summary>完整条目 JSON</summary><div class="update-versions">
          ${showCopy(beforeLabel, displayValue(compare.before_entry))}${showCopy(afterLabel, displayValue(compare.after_entry))}</div></details>` : "");
      if (protectedEntry) {
        const item = (report.protected_local || []).find(row => row.comparison_index === Number(authorEntry));
        if (item) output.insertAdjacentHTML("beforeend", localVersionControls(item, compare));
      }
    } catch (error) {
      if (!result.contains(entry)) return;
      delete entry.dataset.loaded;
      output.textContent = error.message;
    }
  }, true);

  // 初始载入：并行拉取多书总览与旧单书快照（兼容无 primary_dlc）
  const initialSource = address.searchParams.get("source") === "file" ? "file" : "";
  if (initialSource === "file") manualFileFold.open = true;
  await runBusy("正在读取第三方世界书与魔改记录…", async () => {
    const [ovRes] = await Promise.allSettled([
      refreshOverview(),
      refreshLegacyQuiet(initialSource),
    ]);
    if (ovRes.status === "rejected" && !overview) {
      overview = {
        books: [],
        activeBookKey: "",
        disableAudit: { relapsed: [], checkedCount: 0, ok: true },
        modifications: [],
        recommendation: { recommended: "overlay_a", modeLabel: "方式 A · 独立去标覆盖包", reason: "当前未发现已挂载的第三方 DLC，您仍可在下方上传作者新版文件进行对比。" },
        summary: { bookCount: 0, updatedBookCount: 0, modifiedCount: 0, conflictCount: 0, relapseCount: 0 },
      };
    }
  });
}
