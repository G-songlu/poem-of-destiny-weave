"use strict";

const updateWordSegmenter = typeof Intl.Segmenter === "function" ? new Intl.Segmenter("zh-CN", { granularity: "word" }) : null;

function updateDiff(before, after) {
  const words = text => updateWordSegmenter ? Array.from(updateWordSegmenter.segment(text), part => part.segment) : [...text];
  const a = words(before), b = words(after);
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
    if (kind !== "same") return `<${kind}>${esc(chars.length > 220 ? chars.slice(0, 220).join("") + "…" : value)}</${kind}>`;
    if (chars.length <= 64) return esc(value);
    const head = index > 0 ? chars.slice(0, 26).join("") : "";
    const tail = index < chunks.length - 1 ? chars.slice(-26).join("") : "";
    return `${esc(head)}…${esc(tail)}`;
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
        message("还没有已保存的合集。可以先点击「检查工坊更新」备份现装版，再刷新列表。");
      } else {
        await readEntries();
      }
      loaded = true;
    });
  }

  panel.addEventListener("toggle", () => {
    if (panel.open && !loaded) readBackups();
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
    return `<li class="workshop-group" data-shared-project="${esc(group.project)}" data-shared-key="${esc(group.key)}">
      <div class="workshop-group-heading">
        <h3>${esc(group.entries[0]?.title || "共用标记条目")}等 ${group.entries.length} 条</h3>
        <button class="primary" type="button" data-shared-download data-download-name="mingding-workshop-group-${index + 1}.json">一键导出整组已移除工坊标记的 JSON</button>
      </div>
      <p role="status" data-shared-status hidden></p>
      ${group.entries.length > 8 ? `<div class="workshop-index-tools">
        <label class="workshop-index-search">查找角色<input type="search" data-workshop-search placeholder="输入角色名" autocomplete="off"></label>
        <div class="workshop-index-letters" role="group" aria-label="角色名拼音首字母">${initials.map(initial =>
          `<button type="button" data-workshop-letter="${esc(initial)}" aria-pressed="false"${initial === "#" ? ' aria-label="其他首字符"' : ""}>${esc(initial)}</button>`).join("")}</div>
      </div>` : ""}
      <div class="workshop-index" role="group" aria-label="共用标记角色">${group.entries.map(entry =>
        `<button type="button" class="workshop-index-chip" data-workshop-entry="${esc(entry.uid)}" data-initial="${esc(initialOf(entry))}" aria-pressed="false" aria-controls="${detailId}">
          <span>${esc(entry.title)}</span><small>现装 DLC 合集</small></button>`).join("")}</div>
      <p class="quiet" role="status" data-workshop-empty hidden>没有匹配的角色。</p>
      <div id="${detailId}" data-workshop-detail-slot></div>
    </li>`;
  }).join("")}</ul>`;
}

function sharedEntrySettings(entry) {
  const setting = key => Object.hasOwn(entry, key) ? entry[key] : null;
  const value = input => input == null ? "原件未设置" : typeof input === "boolean" ? (input ? "开启" : "关闭") :
    Array.isArray(input) ? (input.length ? input.map(item => `<code>${esc(item)}</code>`).join(" ") : "无") : esc(input);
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
    `<ul>${keys.map(key => `<li>${esc(key)}</li>`).join("")}</ul>` : '<span class="quiet">无</span>'}</div>`;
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
    slot.innerHTML = `<article class="workshop-single-detail" data-shared-uid="${esc(uid)}">
      <div class="workshop-row-heading">
        <div><h4>${esc(title)}</h4><span class="quiet">现装 DLC 合集</span></div>
        <div class="workshop-single-actions">
          <button type="button" data-shared-download data-download-name="mingding-workshop-entry-${esc(uid)}.json">下载单条已移除工坊标记的 JSON</button>
          <button type="button" class="primary" data-shared-copy disabled>一键复制去标正文</button>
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

async function renderWorkshopUpdates() {
  let report;
  let busy = false;
  const required = new Set(["CONFLICT_PAUSE", "BLOCK_COLLISION", "RETIRE_DELETED"]);
  const fieldNames = { comment: "名称", key: "触发词", keysecondary: "辅助触发词", disable: "停用", constant: "常驻",
    order: "读取顺序", position: "插入位置", depth: "插入深度", content: "正文", uid: "条目编号", extra: "工坊附带记录",
    probability: "触发概率", useProbability: "启用触发概率", matchWholeWords: "匹配完整词", caseSensitive: "区分大小写" };
  const changeLabels = { removed: "删除", added: "新增", updated: "更新" };
  const choiceLabels = { take_theirs: "采用作者版", keep_ours: "保留我的改法", custom_merge: "已手动合成",
    defer: "暂存待处理" };
  const localChoiceLabels = { use_current: "沿用新版", keep_previous: "带入旧稿", archive_only: "单独归档旧稿" };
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
    <section class="updates-page">
      ${MingdingWorkshop.header("updates")}
      <section class="workshop-card workshop-check" aria-labelledby="workshop-check-title"><div class="workshop-card-heading">
        <div><h2 id="workshop-check-title" tabindex="-1">检查总览</h2><p id="update-summary">正在读取检查记录…</p></div>
        <div class="update-controls"><button class="primary" type="button" id="check-workshop">检查工坊更新</button></div>
      </div><div id="update-message" role="status" aria-live="polite"></div></section>
      <section class="workshop-card workshop-shared" aria-labelledby="workshop-shared-title" data-workshop-shared>
        <h2 id="workshop-shared-title">共用工坊标记处置</h2>
        <p class="workshop-risk">原项目卸载或修复可能影响共用标记的自建条目。可下载已移除工坊标记的 JSON，或按对照在酒馆手动新建。</p>
        <div id="workshop-shared-content"></div>
      </section>
      <details class="workshop-card workshop-recovery workshop-fold">
        <summary>从历史备份找回单个角色
          <small>误删或改坏了角色时，可以从自动备份中挑一个角色另存。</small>
        </summary>
        <div id="workshop-backup"></div>
        <details class="update-file" id="independent-oc"><summary>从备份另存独立角色</summary>
        <p class="quiet">从合集备份找到你要保留的角色。另存后可在酒馆作为一本新世界书导入。</p>
        <form>
          <label class="field">合集备份版本<select id="oc-backup" disabled><option value="">等待加载备份</option></select></label>
          <label class="field">按人名筛选<input type="search" id="oc-search" disabled></label>
          <label class="field">备份里的条目<select id="oc-entry" disabled><option value="">请选择条目</option></select></label>
          <div class="update-controls"><button class="primary" type="button" id="oc-confirm" disabled>确认另存所选角色</button>
            <button type="button" id="oc-reload">刷新备份列表</button></div>
          <p id="oc-status" role="status" aria-live="polite"></p>
          <div id="oc-download" hidden><a class="button" download>下载独立世界书</a><p class="quiet"></p></div>
        </form>
        </details>
      </details>
      <details class="workshop-card workshop-compare workshop-fold">
        <summary>作者发新版了？三方对照合并
          <small>对照旧原文、作者新版和你的改法。两边都改了同一处时，由你选怎么合并。</small>
        </summary>
        <details class="update-file"><summary>我有作者发来的文件</summary>
        <label class="field">更新范围<select id="workshop-file-scope">
          <option value="file">仅检查所选文件（含单作者包）</option>
          <option value="collection">替换当前整本合集</option>
        </select></label>
        <label class="field">选择新版 DLC 文件<input type="file" id="workshop-file" accept=".json,application/json"></label>
        </details>
        <div id="update-result"></div>
      </details>
    </section>`;
  const section = main.querySelector(".updates-page");
  StudioControls.enhanceSelects(section);
  const result = section.querySelector("#update-result");
  const message = section.querySelector("#update-message");
  const summary = section.querySelector("#update-summary");
  const backupPane = section.querySelector("#workshop-backup");
  const sharedPane = section.querySelector("#workshop-shared-content");
  const check = section.querySelector("#check-workshop");
  const picker = section.querySelector("#workshop-file");
  const fileScope = section.querySelector("#workshop-file-scope");
  const independent = section.querySelector("#independent-oc");
  const address = new URL(location.href);
  const fieldLabel = item => item.field_key.split(/,\s*/).map(key => fieldNames[key] || key).join("、");
  const entryTitle = item => (item.title || item.comment || item.character_name || "").replace(/^(?:\[(?:WS|DLC|角色|事件|扩展)\]\s*)+/u, "").trim() || "未命名条目";

  function setSource(source) {
    if (source === "file") address.searchParams.set("source", source);
    else address.searchParams.delete("source");
    history.replaceState(null, "", address);
  }

  async function call(path = "", body) {
    const response = await fetch(`/api/workshop-update${path}`, body ? {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    } : { cache: "no-store" });
    const value = await response.json();
    if (!response.ok) throw new Error(value.error || "检查没有完成，请重试。");
    return value;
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
      return Object.entries(JSON.parse(text)).map(([key, value]) => {
        return `${fieldNames[key] || key}　${displayValue(value) || "空"}`;
      }).join("\n");
    } catch { return text || ""; }
  }

  function showCopy(label, text, version = "") {
    return `<article><h4>${esc(label)}</h4><pre${text.length > 600 ? ' tabindex="0"' : ""}>\n${esc(text || "（这版没有这段内容）")}</pre>
      ${version && text ? `<button type="button" data-copy-version="${version}" aria-label="复制${esc(label)}">复制</button>` : ""}</article>`;
  }

  function renderPair(before, after, beforeLabel, afterLabel, title = "") {
    return `<div class="update-pair">
      ${title ? `<h4>${esc(title)}</h4>` : ""}
      <p class="update-pair-label"><span class="diff-from">${esc(beforeLabel)}</span><span aria-hidden="true">→</span><span class="diff-to">${esc(afterLabel)}</span></p>
      ${before === after ? '<p class="quiet">两段内容相同。</p>' : `<div class="update-delta">${updateDiff(before, after)}</div>`}
      <details class="update-original"><summary>并排查看完整内容</summary>
        <div class="update-versions">${showCopy(beforeLabel, before)}${showCopy(afterLabel, after)}</div>
      </details>
    </div>`;
  }

  function renderProtected(items, open) {
    if (!items.length) return "";
    return `<details class="update-details" open>
      <summary>本地条目与待核对原件（${items.length}）</summary>
      <div class="update-comparisons">${items.map(item => {
        const outcome = localChoiceLabels[item.resolution] || ({ missing: "新版缺少", unverified_missing: "新版缺少，身份待核对",
          local_revision: "同号本地版本有改动" })[item.status] ||
          `${item.new_origin === "verified_workshop" ? "已核验工坊条目占号" : "同号条目需核对"} · ${item.new_title || "新版未命名条目"}`;
        return `<details data-author-entry="${item.comparison_index}" data-remember="protected-${esc(item.uid)}" name="protected-update-comparisons" ${open(`protected-${item.uid}`)}>
          <summary>现装 DLC 合集《${esc(item.title)}》 · ${esc(outcome)}</summary><div class="entry-comparison"></div>
        </details>`;
      }).join("")}</div>
    </details>`;
  }

  function localVersionControls(item, compare) {
    const option = (choice, label) => `<button type="button" data-local-choice="${choice}" data-local-uid="${esc(item.uid)}" aria-pressed="${item.resolution === choice}">${label}</button>`;
    const versionLink = (entry, prefix, label) => {
      if (!entry) return "";
      const url = URL.createObjectURL(new Blob([JSON.stringify(entry, null, 2) + "\n"], { type: "application/json" }));
      entryDownloads.add(url);
      return `<a class="button" href="${esc(url)}" download="${prefix}-${esc(entry.uid)}.json">${label}</a>`;
    };
    const downloads = `<div class="update-decisions">${versionLink(compare.before_entry, "mingding-local-before", "下载更新前条目 JSON")}
      ${versionLink(compare.after_entry, "mingding-candidate", "下载新版条目 JSON")}</div>`;
    if (report.status !== "checked") return downloads;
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

  function render() {
    for (const url of entryDownloads) URL.revokeObjectURL(url);
    entryDownloads.clear();
    const opened = new Set([...result.querySelectorAll("details[open][data-remember]")].map(detail => detail.dataset.remember));
    const open = id => opened.has(id) ? "open" : "";
    const unchecked = report.status === "unchecked";
    check.classList.toggle("primary", unchecked);
    check.textContent = unchecked ? "检查工坊更新" : "重新检查";
    backupPane.innerHTML = report.original_backup ? `<div class="workshop-backup-line"><p>已保存此次检查使用的现装合集。</p>
      <a class="button" download href="/api/workshop-update/original?name=${encodeURIComponent(report.original_backup)}">下载现装合集备份</a></div>` :
      '<p class="workshop-empty">检查现装工坊更新时，会先保存合集恢复副本。</p>';
    const shared = report.shared_workshop_keys || [];
    sharedPane.innerHTML = sharedMarkerGroups(shared, unchecked || report.source !== "workshop");
    if (unchecked) {
      summary.textContent = "尚无检查记录。";
      result.innerHTML = '<p class="workshop-empty">检查一次工坊更新或载入作者发来的文件后，即可对照改动。</p>';
      return;
    }
    const protectedEntries = report.protected_local || [];
    const missing = protectedEntries.filter(item => item.status === "missing").length;
    const collisions = protectedEntries.filter(item => item.status === "collision").length;
    const pendingLocal = protectedEntries.filter(item => ["local_revision", "unverified_missing"].includes(item.status) && !item.resolution).length;
    const plain = { recorded: "已记住当前版本。下次在酒馆工坊更新后，就能查看变化。", unchanged: "没有发现新的工坊更新。",
      unrecognized: "这份世界书暂时读不到工坊条目。请确认酒馆工坊更新的是这份 DLC。" };
    if (Object.hasOwn(plain, report.status)) {
      summary.textContent = plain[report.status];
      result.innerHTML = renderProtected(protectedEntries, open) || '<p class="workshop-empty">本次没有需要合并的改动。</p>';
      return;
    }
    const choices = report.choices;
    const withdrawn = new Set(report.withdrawn || []);
    const decisions = report.checks.filter(item => required.has(item.action));
    const pending = decisions.filter(item => !choices[item.patch_id] && !withdrawn.has(item.patch_id));
    const current = pending[0];
    const carried = report.checks.filter(item => item.action === "CARRY_FORWARD" && !withdrawn.has(item.patch_id)).length;
    const active = item => !withdrawn.has(item.patch_id) && (
      item.action === "CARRY_FORWARD" || ["keep_ours", "custom_merge"].includes(choices[item.patch_id])
    );
    const own = protectedEntries.length > 0 || report.checks.some(active);
    const sourceLabel = report.source === "file" ? "文件里的新版" : "工坊新版";
    const authorLabel = report.source === "file" ? "所选文件与原版" : "作者更新前后";
    const changed = report.changes.length;
    const local = report.checks.filter(item => typeof item.base_text === "string" && typeof item.ours_text === "string");
    const state = collisions ? "请先处理本地条目编号冲突" : (pendingLocal || current) ? `还有 ${pendingLocal + pending.length} 项改动等你选择` :
      report.file_ready ? "兼容包已生成" : own ? "可以生成兼容包" : report.replace_installed ? "可以直接使用新版" : "所选文件已检查";
    const label = report.source === "file" ? (report.replace_installed ? "按替换整本合集检查" : "按所选文件的范围检查") :
      changed ? `工坊更新了 ${changed} 个条目` : "工坊条目没有变化";
    summary.textContent = `${label}${carried ? `，${carried} 项本地改动可直接保留。` : "。"}`;
    result.innerHTML = `<section class="update-result" aria-label="检查结果">
      <h3 tabindex="-1">${state}</h3>
      ${collisions ? `<p>${collisions} 个旧合集条目与新版共用编号。可以分别下载两份原文。请用已核对编号的整本文件重新检查。</p>` : ""}
      ${missing ? `<p>${missing} 个受保护的本地条目在新版中缺少，生成兼容包时会原样带入。</p>` : ""}
      ${renderProtected(protectedEntries, open)}
      ${current ? renderChoice(current, sourceLabel) : ""}
      ${!collisions && !pendingLocal && !current && own && !report.file_ready ? `<div class="update-controls"><button type="button" class="primary" data-generate>生成兼容包</button></div>` : ""}
      ${report.file_ready ? `<p>这是为本次更新生成的独立文件。</p><a class="button primary" download href="/api/workshop-update/download?${query({ source: report.source, review: report.id })}">下载兼容包</a>` : ""}
      ${changed ? `<details class="update-details"><summary>${authorLabel}（${changed}）</summary><div class="update-comparisons">
        ${report.changes.map((item, index) => `<details data-author-entry="${index}" name="author-update-comparisons"><summary>${esc(entryTitle(item))} · ${changeLabels[item.change] || "已变动"}</summary><div class="entry-comparison"></div></details>`).join("")}
      </div></details>` : ""}
      ${local.length ? `<details class="update-details" data-remember="local" ${open("local")}><summary>本地改动（${local.length}）</summary><div class="update-comparisons">
        ${local.map(item => {
          const id = item.patch_id;
          const inactive = withdrawn.has(id);
          const label = inactive ? "已撤回" : choiceLabels[choices[id]] || ({ CARRY_FORWARD: "保留", USE_AUTHOR: "采用作者版",
            SUPERSEDED_BY_AUTHOR: "作者版已采用" })[item.action] || "待选择";
          return `<details data-local-entry="${esc(id)}" data-remember="${esc(id)}" name="local-update-comparisons" ${open(id)}>
            <summary>${esc(entryTitle(item))} · ${esc(fieldLabel(item))}　<span class="quiet">${label}</span></summary>
            <div class="entry-comparison"></div>
            ${inactive || active(item) ? `<button type="button" data-toggle-patch="${esc(id)}" data-enable="${inactive}">${inactive ? "恢复这项改法" : "撤回这项改法"}</button>` : ""}
          </details>`;
        }).join("")}
      </div></details>` : ""}
    </section>`;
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
    return `<article class="update-issue" data-patch="${esc(item.patch_id)}">
      <h3>${esc(entryTitle(item))} · ${esc(fieldLabel(item))}</h3><p class="quiet">${esc(description)}</p>
      ${canKeep && author !== own ? `<div class="update-delta">${updateDiff(author, own)}</div>` : ""}
      ${renderVersions(item, label)}
      <div class="update-decisions"><button type="button" data-choice="take_theirs">用${label}</button>
        ${canKeep ? '<button type="button" data-choice="keep_ours">保留我的改法</button>' : '<button type="button" data-choice="defer">暂存我的改法</button>'}
      </div>
      ${canKeep ? `<details class="update-original"><summary>自己合并</summary>
        <label class="field">${item.mode === "entry_meta_patch" ? "最终设置（JSON）" : "最终内容"}<textarea>${esc(item.ours_text ?? item.theirs_text ?? "")}</textarea></label>
        <button type="button" data-choice="custom_merge">保存我的改法</button>
      </details>` : ""}
    </article>`;
  }

  async function run(action, label, moveFocus = true) {
    if (busy) return;
    busy = true;
    const controls = [...section.querySelectorAll("button, input[type=file], select")].filter(control => !independent.contains(control));
    for (const element of controls) element.disabled = true;
    message.className = "quiet";
    message.textContent = label;
    try {
      report = await action();
      setSource(report.source);
      render();
      message.textContent = "";
      if (moveFocus) {
        result.closest("details.workshop-fold").open = true;
        const focus = typeof moveFocus === "string"
          ? result.querySelector(`[data-toggle-patch="${CSS.escape(moveFocus)}"]`)
          : result.querySelector("h3[tabindex]") || section.querySelector("#workshop-check-title");
        focus?.focus({ preventScroll: true });
      }
    } catch (error) {
      message.className = "error";
      message.textContent = error.message;
    } finally {
      for (const element of controls) element.disabled = false;
      busy = false;
    }
  }

  check.addEventListener("click", () => run(() => call("/check", {}), "正在检查工坊更新…"));
  picker.addEventListener("change", () => {
    const file = picker.files[0];
    if (!file) return;
    const replaceInstalled = fileScope.value === "collection";
    run(async () => {
      let book;
      try { book = JSON.parse(await file.text()); } catch { throw new Error("这个文件打不开。请选择完整的新版 DLC 文件。"); }
      return call("/check", { book, replaceInstalled });
    }, "正在读取文件…").finally(() => { picker.value = ""; });
  });
  result.addEventListener("click", event => {
    const button = event.target.closest("button");
    if (!button || busy) return;
    if (button.hasAttribute("data-copy-version")) {
      const { patch, localEntry } = button.closest("[data-patch], [data-local-entry]").dataset;
      const item = report.checks.find(check => check.patch_id === (patch || localEntry));
      const version = button.dataset.copyVersion;
      const content = version === "custom" ? report.custom_texts?.[item.patch_id] : item[version];
      Promise.resolve().then(() => navigator.clipboard.writeText(String(content ?? ""))).then(() => {
        message.className = "quiet";
        message.textContent = "已复制原文。";
        button.textContent = "已复制";
      }, () => {
        message.className = "error";
        message.textContent = "剪贴板暂不可用，可选中原文复制。";
      });
      return;
    }
    const body = { source: report.source, review: report.id };
    if (button.dataset.localChoice) {
      run(() => call("/choose", { ...body, localUid: button.dataset.localUid, resolution: button.dataset.localChoice }), "正在保存本地条目的选择…", false);
    }
    if (button.hasAttribute("data-generate")) run(() => call("/generate", body), "正在生成兼容包…");
    if (button.dataset.togglePatch) {
      const enabled = button.dataset.enable === "true";
      const patch = button.dataset.togglePatch;
      run(() => call("/toggle-patch", { ...body, patch, enabled }),
        enabled ? "正在恢复这项改法…" : "正在撤回这项改法…", patch);
    }
    if (button.dataset.choice) {
      const item = button.closest("[data-patch]");
      run(() => call("/choose", { ...body, patch: item.dataset.patch, resolution: button.dataset.choice,
        text: button.dataset.choice === "custom_merge" ? item.querySelector("textarea").value : undefined }), "正在保存选择…");
    }
  });
  result.addEventListener("toggle", async event => {
    const entry = event.target;
    const { authorEntry, localEntry } = entry.dataset;
    if (!entry.open || entry.dataset.loaded || (authorEntry == null && localEntry == null)) return;
    const output = entry.querySelector(".entry-comparison");
    entry.dataset.loaded = "true";
    if (localEntry != null) {
      const item = report.checks.find(check => check.patch_id === localEntry);
      const before = item.mode === "entry_create" ? "" : displayText(item.base_text, item.mode);
      const original = required.has(item.action) ? renderVersions(item, report.source === "file" ? "文件里的新版" : "工坊新版")
        : renderPair(before, displayText(item.ours_text, item.mode), "修改时的原文", "我的改法");
      const custom = report.custom_texts?.[localEntry];
      const merged = typeof custom === "string" ? `<details class="update-original"><summary>查看手动合成结果</summary>
        ${showCopy("保存的合成稿", custom, "custom")}</details>` : "";
      output.innerHTML = original + merged;
      return;
    }
    output.textContent = "正在读取两份原文…";
    try {
      const compare = await call(`/entry?${query({ source: report.source, review: report.id, index: authorEntry })}`);
      if (!result.contains(entry)) return;
      const primaryFields = compare.fields.filter(field => !["uid", "extra"].includes(field.key)).slice(0, 2);
      const otherFields = compare.fields.filter(field => !primaryFields.includes(field));
      const protectedEntry = Object.hasOwn(compare, "before_entry");
      const beforeLabel = protectedEntry ? "更新前本地条目" : "更新前原版";
      const afterLabel = report.source === "file" ? "所选文件" : "更新后原版";
      const pairs = fields => fields.map(field => renderPair(displayValue(field.before), displayValue(field.after),
        beforeLabel, afterLabel, fieldNames[field.key] || field.key)).join("");
      output.innerHTML = pairs(primaryFields) + (otherFields.length ? `<details class="update-original"><summary>其他字段（${otherFields.length}）</summary>${pairs(otherFields)}</details>` : "") +
        (protectedEntry ? `<details class="update-original"><summary>完整条目 JSON</summary><div class="update-versions">
          ${showCopy(beforeLabel, displayValue(compare.before_entry))}${showCopy(afterLabel, displayValue(compare.after_entry))}</div></details>` : "");
      if (protectedEntry) {
        const item = report.protected_local.find(item => item.comparison_index === Number(authorEntry));
        output.insertAdjacentHTML("beforeend", localVersionControls(item, compare));
      }
    } catch (error) {
      if (!result.contains(entry)) return;
      delete entry.dataset.loaded;
      output.textContent = error.message;
    }
  }, true);

  if (address.searchParams.get("source") === "file") result.closest("details.workshop-fold").open = true;
  await run(() => call(address.searchParams.get("source") === "file" ? "?source=file" : ""), "正在读取上次检查…", false);
}
