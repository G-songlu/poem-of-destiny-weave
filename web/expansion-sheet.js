/* =====================================================================
   WO-66 · 扩展工坊典籍宽小窗 & 聚焦镜模块 (web/expansion-sheet.js)
   - 全局导出 window.ExpansionSheet:
     - openExpansionInSheet({ kind: "draft"|"installed", id, packId, tab, uid }, opts)
     - mountExpansionInFocusFrame({ kind: "draft"|"installed", id, packId, tab, uid }, opts)
     - createNewDraftModal(onCreated)
   - 严格对齐 DESIGN.md：
     - 书眉右侧固定交给 CodexSheet [···] [⤢] [×]，不挂载独立豁免控件
     - 3 签严格原词：包内条目 ｜ 包概览与关联 ｜ 版本与演化（现装 2 签）
     - 2A 工作空间：左分组条目树 × 右 StudioReader 沉浸阅览与原地微调
     - 引用挂载 vs 独立拷贝双模式 + 源稿已更新一键同步 + 包级版本 Diff/回滚
     - 扩展体检胶囊 + 二级抽屉精准切回「包内条目」定位高亮对应 uid
   ===================================================================== */
(() => {
  "use strict";

  if (typeof window === "undefined" || typeof document === "undefined") return;

  const API_BASE = "/api/studio/workshop/";

  const PACK_TYPES = Object.freeze({
    blank: "空白自定义扩展",
    region_worldview: "地域扩展",
    faction: "势力",
    wonder: "奇观",
    race_pack: "种族包",
    gameplay_system: "道途与机制子系统",
  });

  const ORIGIN_LABELS = Object.freeze({
    local_original: "原创",
    workshop_dlc: "工坊",
    official_embedded: "官方",
  });

  function normalizeOriginKind(rawOrigin, isDraft = false) {
    const key = String(rawOrigin || "").trim();
    if (key === "local_original") return "local_original";
    if (key === "official_embedded") return "official_embedded";
    if (key === "workshop_dlc" || key === "manual_dlc") return "workshop_dlc";
    return isDraft ? "local_original" : "workshop_dlc";
  }

  const HEALTH_CATEGORY_LABELS = Object.freeze({
    override: "覆写冲突与断链",
    override_conflict: "覆写冲突与断链",
    conflict: "覆写冲突与断链",
    ejs: "EJS 语法与酒馆宏",
    syntax: "EJS 语法与酒馆宏",
    macro: "EJS 语法与酒馆宏",
    mvu: "变量路径核验",
    trigger: "触发词与扫描设置",
    keyword: "触发词与扫描设置",
    budget: "常驻上下文预算",
    token: "常驻上下文预算",
    token_budget: "常驻上下文预算",
    link: "引用同步状态",
    general: "条目体检提醒",
  });

  const esc = value => String(value ?? "").replace(/[&<>"']/g, ch => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
  ));

  const icon = (name, size = 15) => {
    if (window.StudioIcons?.icon) return window.StudioIcons.icon(name, size);
    return "";
  };

  const pretty = text => {
    const raw = window.MingdingWorkshop?.pretty
      ? window.MingdingWorkshop.pretty(text)
      : (window.StudioControls?.sourceText ? window.StudioControls.sourceText(text) : String(text ?? ""));
    return String(raw || "")
      .replace(/静态解析/g, "条目检查")
      .replace(/命名空间/g, "变量分组")
      .replace(/占位符/g, "待填内容")
      .replace(/元数据/g, "附带记录")
      .replace(/脱敏/g, "清理本地信息");
  };

  const splitKeys = value => (Array.isArray(value) ? value : String(value || "").split(/[,，、;；\r\n]+/u))
    .map(s => String(s || "").trim())
    .filter(Boolean);

  const normalizePackType = value => (
    value === "region_realm" ? "region_worldview" : Object.hasOwn(PACK_TYPES, value) ? value : "blank"
  );

  function renderStudioSelect({ label, value, options, attrs = {} }) {
    const normalized = Array.isArray(options)
      ? options.map(opt => ({
          value: String(opt?.value ?? ""),
          label: String(opt?.label ?? opt?.value ?? ""),
          ...(opt?.disabled ? { disabled: true } : {}),
        }))
      : [];
    if (typeof window.StudioControls?.select === "function") {
      return window.StudioControls.select({
        label,
        value: String(value ?? ""),
        options: normalized,
        attrs,
      });
    }
    const chosen = normalized.find(o => o.value === String(value ?? "")) || normalized[0] || { value: "", label: "" };
    const dataAttrs = Object.entries(attrs || {})
      .filter(([k]) => /^data-[a-z0-9-]+$/.test(k))
      .map(([k, v]) => `${k}="${esc(v)}"`)
      .join(" ");
    return `<button type="button" role="combobox" data-studio-select ${dataAttrs} value="${esc(chosen.value)}" aria-label="${esc(label)}" aria-haspopup="listbox" aria-expanded="false" data-options="${esc(JSON.stringify(normalized))}"><span class="studio-select-label">${esc(chosen.label)}</span><i aria-hidden="true" class="studio-chevron"></i></button>`;
  }

  function readSelectValue(root, fieldKey, fallback = "") {
    const btn = root?.querySelector?.(`[data-studio-select][data-exp-select="${fieldKey}"]`);
    if (btn && btn.value !== undefined) return String(btn.value);
    return String(fallback ?? "");
  }

  function estimateTokens(text) {
    const raw = String(text || "");
    if (!raw) return 0;
    let cjk = 0;
    let ascii = 0;
    for (const ch of raw) {
      if (ch.codePointAt(0) > 0x2e7f) cjk += 1;
      else ascii += 1;
    }
    return Math.max(1, Math.round(cjk * 1.15 + ascii * 0.32));
  }

  function formatTime(raw) {
    if (!raw) return "";
    const d = new Date(raw);
    if (Number.isNaN(d.getTime())) return String(raw);
    try {
      return new Intl.DateTimeFormat("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      }).format(d);
    } catch {
      return d.toLocaleString();
    }
  }

  function cleanEntryTitle(entry, fallbackIndex = 0) {
    const raw = String(entry?.comment || entry?.name || entry?.title || "").trim();
    if (!raw) return `未命名条目 ${fallbackIndex + 1}`;
    const stripped = raw.replace(/^(?:[\[［][^\]］]+[\]］]\s*)+/u, "").trim();
    return stripped || raw;
  }

  function isEntryConstant(entry) {
    if (!entry || typeof entry !== "object") return false;
    if (entry.constant === true) return true;
    const strategy = String(entry.strategy || entry.triggerMode || "").toLowerCase();
    return strategy === "constant" || strategy === "blue";
  }

  function isEntryDisabled(entry) {
    if (!entry || typeof entry !== "object") return false;
    if (typeof entry.disable === "boolean") return entry.disable;
    if (typeof entry.enabled === "boolean") return !entry.enabled;
    return false;
  }

  function parseDirectiveTargets(entry, overrideTargetsByUid = null) {
    const out = [];
    const uidKey = entry?.uid != null ? String(entry.uid) : "";
    const rawTargets = Array.isArray(entry?.overrideTargets) && entry.overrideTargets.length
      ? entry.overrideTargets
      : (uidKey && Array.isArray(overrideTargetsByUid?.[uidKey]) ? overrideTargetsByUid[uidKey] : []);

    for (const t of rawTargets) {
      if (!t) continue;
      if (typeof t === "string") {
        out.push({ kind: "replace", name: t, book: "", status: "" });
      } else if (typeof t === "object") {
        const matches = Array.isArray(t.matches) ? t.matches : [];
        const matchBooks = [...new Set(
          matches
            .map(m => String(m?.sourceBookLabel || m?.sourceBook || m?.book || "").trim())
            .filter(Boolean)
        )];
        const book = matchBooks.join(" / ")
          || String(t.sourceBookLabel || t.book || t.sourceBook || t.worldbook || "").trim();
        out.push({
          kind: String(t.kind || t.type || "replace").trim() || "replace",
          name: String(t.entryName || t.name || t.title || t.target || "").trim(),
          book,
          status: String(t.status || "").trim(),
        });
      }
    }

    const comment = String(entry?.comment || entry?.name || "");
    const re = /[\[［]([!！>＞<＜])([^\]］]+)[\]］]/gu;
    let m;
    while ((m = re.exec(comment)) !== null) {
      const sym = m[1];
      const name = String(m[2] || "").trim();
      if (!name) continue;
      const kind = (sym === "!" || sym === "！")
        ? "disable"
        : (sym === "<" || sym === "＜")
          ? "require"
          : "replace";
      if (!out.some(item => item.kind === kind && item.name === name)) {
        out.push({ kind, name, book: "", status: "" });
      }
    }
    return out.filter(item => item.name);
  }

  async function apiRequest(path, { method, body, params } = {}) {
    const cleanPath = String(path || "").replace(/^\/+/, "");
    const url = new URL(API_BASE + cleanPath, window.location.origin);
    if (params && typeof params === "object") {
      for (const [k, v] of Object.entries(params)) {
        if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
      }
    }
    const useMethod = method || (body !== undefined ? "POST" : "GET");
    const init = {
      method: useMethod,
      headers: body !== undefined ? { "Content-Type": "application/json" } : {},
      body: body !== undefined ? JSON.stringify(body) : undefined,
    };
    const res = await fetch(url.toString(), init);
    const ct = res.headers.get("Content-Type") || "";
    const payload = ct.includes("application/json") ? await res.json() : await res.text();
    if (!res.ok) {
      const msg = typeof payload === "object" && payload?.error
        ? payload.error
        : `请求失败（${res.status}）`;
      throw new Error(pretty(msg));
    }
    return payload;
  }

  async function downloadJsonExport(body, fallbackFilename) {
    const res = await fetch(API_BASE + "expansion/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      let rawErr = "";
      let errJson = null;
      try {
        errJson = await res.json();
        if (errJson?.error) rawErr = String(errJson.error);
      } catch { /* ignore */ }
      const err = new Error(pretty(rawErr || "导出独立世界书失败，请稍后重试。"));
      err.rawError = rawErr;
      err.status = res.status;
      err.payload = errJson;
      throw err;
    }
    const blob = await res.blob();
    const disp = res.headers.get("Content-Disposition") || "";
    const match = /filename\*=UTF-8''([^;]+)/i.exec(disp) || /filename="?([^";]+)"?/i.exec(disp);
    const filename = match ? decodeURIComponent(match[1]) : (fallbackFilename || "expansion.json");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    document.body.append(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(a.href), 10000);
    return filename;
  }

  function withSyncWrite(fn) {
    if (window.StudioSync?.withWrite) {
      return window.StudioSync.withWrite(["expansions"], fn);
    }
    return fn();
  }

  /* -------------------------------------------------------------------
     扩展体检汇总解析（纯只读解析后端 healthSummary，无异常返回 null）
     ------------------------------------------------------------------- */
  function buildHealthSummary(rawHealth) {
    if (!rawHealth || typeof rawHealth !== "object") return null;
    const rawList = [
      ...(Array.isArray(rawHealth.issues) ? rawHealth.issues : []),
      ...(Array.isArray(rawHealth.findings) ? rawHealth.findings : []),
      ...(Array.isArray(rawHealth.items) ? rawHealth.items : []),
    ];
    const dedup = [];
    const seen = new Set();
    for (const item of rawList) {
      if (!item || typeof item !== "object") continue;
      const levelRaw = String(item.level || item.severity || "yellow").toLowerCase();
      const level = (levelRaw === "red" || levelRaw === "error" || levelRaw === "critical")
        ? "red"
        : (levelRaw === "green" || levelRaw === "info" || levelRaw === "ok")
          ? "info"
          : "yellow";
      if (level === "info") continue;
      const uid = item.uid ?? item.entryUid ?? item.entry_uid ?? null;
      const key = `${level}|${uid ?? ""}|${item.category || ""}|${item.title || item.message || ""}`;
      if (seen.has(key)) continue;
      seen.add(key);
      dedup.push({
        level,
        category: String(item.category || item.dimension || "general").toLowerCase(),
        categoryLabel: item.categoryLabel || HEALTH_CATEGORY_LABELS[String(item.category || item.dimension || "general").toLowerCase()] || "条目体检提醒",
        uid: uid != null && uid !== "" ? String(uid) : null,
        entryTitle: String(item.entryTitle || item.entry_title || item.comment || "").trim(),
        title: pretty(item.title || item.message || "发现需核对项"),
        detail: pretty(item.detail || item.reason || item.description || ""),
        hint: pretty(item.hint || item.suggestion || ""),
        targetName: String(item.targetName || item.target_name || "").trim(),
        targetBook: String(item.targetBook || item.target_book || "").trim(),
      });
    }

    const redCount = Number.isFinite(Number(rawHealth.redCount ?? rawHealth.errorCount ?? rawHealth.criticalCount))
      ? Number(rawHealth.redCount ?? rawHealth.errorCount ?? rawHealth.criticalCount)
      : dedup.filter(x => x.level === "red").length;
    const yellowCount = Number.isFinite(Number(rawHealth.yellowCount ?? rawHealth.warningCount))
      ? Number(rawHealth.yellowCount ?? rawHealth.warningCount)
      : dedup.filter(x => x.level === "yellow").length;
    const total = Number.isFinite(Number(rawHealth.total ?? rawHealth.totalCount))
      ? Number(rawHealth.total ?? rawHealth.totalCount)
      : (redCount + yellowCount || dedup.length);

    const declaredLevel = String(rawHealth.level || rawHealth.status || "").toLowerCase();
    if (!total || declaredLevel === "green" || declaredLevel === "ok" || declaredLevel === "clean") {
      return null;
    }

    const level = (redCount > 0 || declaredLevel === "red" || declaredLevel === "error") ? "red" : "yellow";
    const byUid = new Map();
    for (const issue of dedup) {
      if (!issue.uid) continue;
      const prev = byUid.get(issue.uid);
      if (!prev || (prev === "yellow" && issue.level === "red")) {
        byUid.set(issue.uid, issue.level);
      }
    }

    let label = "";
    if (redCount > 0 && yellowCount > 0) label = `体检 · ${redCount} 越界 · ${yellowCount} 提醒`;
    else if (redCount > 0) label = `体检 · ${redCount} 项越界`;
    else label = `体检 · ${yellowCount || total} 项提醒`;

    return {
      level,
      redCount,
      yellowCount,
      total,
      label,
      issues: dedup,
      byUid,
      constantTokens: Number(
        rawHealth.totalConstantTokens ?? rawHealth.constantTokens ?? rawHealth.constant_tokens ?? 0
      ) || 0,
      budgetTokens: Number(
        rawHealth.constantTokenBudget ?? rawHealth.budgetTokens ?? rawHealth.budget_tokens ?? 0
      ) || 0,
    };
  }

  /* -------------------------------------------------------------------
     二级弹窗基础壳（严格遵守 DESIGN.md：挂 document.body、零入场动画、Esc 仅关最顶层）
     ------------------------------------------------------------------- */
  function openSubDialog({ title, subtitle = "", bodyHtml = "", width = "md", iconName = "", onMount = null }) {
    const dlg = document.createElement("dialog");
    dlg.className = `exp-sub-dialog exp-sub-dialog--${width}`;
    dlg.dataset.codexInstant = "true";
    dlg.setAttribute("aria-modal", "true");
    dlg.setAttribute("aria-label", title);
    const titleGlyph = iconName ? `<span class="exp-sub-title-icon" aria-hidden="true">${icon(iconName, 16)}</span>` : "";
    dlg.innerHTML = `
      <div class="exp-sub-dialog-head">
        <div class="exp-sub-dialog-title">
          <h3>${titleGlyph}<span>${esc(title)}</span></h3>
          ${subtitle ? `<p>${esc(subtitle)}</p>` : ""}
        </div>
        <button type="button" class="exp-sub-close" data-sub-close title="关闭" aria-label="关闭">${icon("close", 15)}</button>
      </div>
      <div class="exp-sub-dialog-body">${bodyHtml}</div>
    `;
    document.body.append(dlg);

    const close = val => {
      if (dlg.open) dlg.close(val);
    };

    dlg.querySelector("[data-sub-close]")?.addEventListener("click", () => close());
    dlg.addEventListener("click", ev => {
      if (ev.target === dlg) close();
    });
    dlg.addEventListener("close", () => dlg.remove(), { once: true });

    dlg.showModal();
    if (typeof onMount === "function") {
      onMount(dlg, { close, body: dlg.querySelector(".exp-sub-dialog-body") });
    }
    return dlg;
  }

  function confirmSubDialog({ title, description, confirmLabel = "确认", danger = false, iconName = "castle" }) {
    return new Promise(resolve => {
      openSubDialog({
        title,
        width: "sm",
        iconName,
        bodyHtml: `
          <p class="exp-confirm-copy">${esc(description)}</p>
          <div class="exp-sub-actions">
            <button type="button" class="studio-action" data-cancel>取消</button>
            <button type="button" class="studio-action ${danger ? "exp-btn-danger" : "exp-btn-primary"}" data-confirm>${esc(confirmLabel)}</button>
          </div>
        `,
        onMount: (dlg, { close }) => {
          dlg.querySelector("[data-cancel]")?.addEventListener("click", () => close("cancel"));
          dlg.querySelector("[data-confirm]")?.addEventListener("click", () => close("confirm"));
          dlg.addEventListener("close", () => resolve(dlg.returnValue === "confirm"), { once: true });
        },
      });
    });
  }

  /* -------------------------------------------------------------------
     新建扩展包弹窗（createNewDraftModal）
     ------------------------------------------------------------------- */
  function createNewDraftModal(onCreated, { initialName = "", initialType = "blank" } = {}) {
    const guidePrompt = "我想制作一份《命定之诗》原生世界书扩展包。请先核对官方世界书《世界规则》（uid=60）、《变量更新规则》（uid=7）和《生命层级与社会阶级》（uid=62），与我商定主题边界和分组后，逐条起草并保存到本地扩展草案。";
    const typeOptions = Object.entries(PACK_TYPES).map(([value, label]) => ({ value, label }));

    return openSubDialog({
      title: "新建扩展包",
      subtitle: "创建本地编辑中扩展包，可随时新增条目、划分分组或收编本地角色与事件。",
      width: "md",
      bodyHtml: `
        <div class="exp-assist-hint">
          <div class="exp-assist-hint-copy">
            ${icon("sparkle", 15)}
            <span>也可以直接在聊天里告诉助手你的地域、势力或玩法构思，由助手直接起草并写入本地扩展包。</span>
          </div>
          <button type="button" class="studio-action exp-btn-quiet" data-copy-guide>${icon("copy", 14)}<span>复制构思引子</span></button>
        </div>
        <form class="exp-form" data-new-draft-form>
          <div class="exp-form-grid">
            <label class="exp-field exp-field--wide">
              <span>扩展包名称 <b>*</b></span>
              <input name="name" required value="${esc(initialName)}" placeholder="例如：银月港扩展包、北境教会异闻录" autocomplete="off">
            </label>
            <div class="exp-field">
              <span>扩展类型</span>
              ${renderStudioSelect({
                label: "扩展类型",
                value: initialType,
                options: typeOptions,
                attrs: { "data-exp-select": "type" },
              })}
            </div>
            <label class="exp-field">
              <span>涉及地域或势力（选填）</span>
              <input name="region_name" placeholder="例如：诺斯加德北境、雾晶学院" autocomplete="off">
            </label>
            <label class="exp-field exp-field--wide">
              <span>扩展简介（选填）</span>
              <textarea name="summary" rows="3" placeholder="用一两句话记下这个扩展包为世界补充了什么内容…"></textarea>
            </label>
          </div>
          <p class="exp-form-status" data-form-status role="status"></p>
          <div class="exp-sub-actions">
            <button type="button" class="studio-action" data-cancel>取消</button>
            <button type="submit" class="studio-action exp-btn-primary" data-submit>${icon("plus", 15)}<span>创建并打开</span></button>
          </div>
        </form>
      `,
      onMount: (dlg, { close }) => {
        const copyBtn = dlg.querySelector("[data-copy-guide]");
        copyBtn?.addEventListener("click", async () => {
          try {
            await (window.StudioControls?.copyText?.(guidePrompt) || navigator.clipboard?.writeText?.(guidePrompt));
            const span = copyBtn.querySelector("span");
            if (span) span.textContent = "已复制";
            window.setTimeout(() => { if (span) span.textContent = "复制构思引子"; }, 1800);
          } catch { /* ignore */ }
        });

        dlg.querySelector("[data-cancel]")?.addEventListener("click", () => close());
        const form = dlg.querySelector("[data-new-draft-form]");
        const statusEl = dlg.querySelector("[data-form-status]");
        const submitBtn = dlg.querySelector("[data-submit]");
        form?.elements?.name?.focus();

        form?.addEventListener("submit", async ev => {
          ev.preventDefault();
          const name = String(form.elements.name.value || "").trim();
          if (!name) {
            statusEl.textContent = "请填写扩展包名称。";
            statusEl.dataset.level = "red";
            form.elements.name.focus();
            return;
          }
          submitBtn.disabled = true;
          statusEl.textContent = "正在创建扩展包…";
          statusEl.dataset.level = "";
          try {
            const packType = normalizePackType(readSelectValue(form, "type", initialType));
            const regionName = String(form.elements.region_name.value || "").trim();
            const summary = String(form.elements.summary.value || "").trim();
            let initialEntries = [];
            if (packType !== "blank") {
              statusEl.textContent = "正在按所选模板生成起步条目…";
              const scaffold = await apiRequest("expansion/scaffold", {
                body: {
                  name,
                  type: packType,
                  region_name: regionName,
                  summary,
                },
              });
              if (Array.isArray(scaffold?.entries)) {
                initialEntries = scaffold.entries;
              }
            }
            statusEl.textContent = "正在保存扩展包…";
            const saved = await withSyncWrite(() => apiRequest("expansion/draft", {
              body: {
                name,
                type: packType,
                region_name: regionName,
                summary,
                entries: initialEntries,
                groups: [],
                entryGroups: {},
              },
            }));
            close("created");
            if (typeof onCreated === "function") {
              await onCreated(saved);
            } else {
              openExpansionInSheet({ kind: "draft", id: saved.id });
            }
          } catch (err) {
            statusEl.textContent = pretty(err.message);
            statusEl.dataset.level = "red";
            submitBtn.disabled = false;
          }
        });
      },
    });
  }

  function normalizeLinkedRecord(rawItem, entry = null) {
    if (!rawItem || typeof rawItem !== "object") return null;
    const meta = rawItem.linkMeta || rawItem.sourceLink || {};
    const rawMode = String(rawItem.linkMode || rawItem.mode || meta.linkMode || meta.mode || "").trim();
    const dossierId = String(
      rawItem.linkedDossierId || rawItem.dossierId || meta.linkedDossierId || meta.dossierId || ""
    ).trim();
    const branchId = String(
      rawItem.linkedBranchId || rawItem.branchId || meta.linkedBranchId || meta.branchId || "main"
    ).trim() || "main";
    const mode = rawMode === "reference"
      ? "reference"
      : (rawMode === "independent" || rawMode === "copy")
        ? "copy"
        : (dossierId ? "reference" : "copy");
    const kind = String(
      rawItem.kind || rawItem.dossierKind || rawItem.linkedKind || meta.kind || "character"
    ).trim() || "character";
    const title = String(
      rawItem.title
      || rawItem.dossierName
      || rawItem.linkedTitle
      || rawItem.linkedDossierName
      || meta.title
      || meta.dossierName
      || (entry ? cleanEntryTitle(entry) : "")
      || dossierId
    ).trim();
    return {
      uid: rawItem.uid ?? entry?.uid ?? null,
      mode,
      linkMode: mode,
      dossierId,
      linkedDossierId: dossierId,
      branchId,
      linkedBranchId: branchId,
      dossierName: title,
      title,
      dossierKind: kind,
      kind,
      linkedRevision: rawItem.linkedRevision ?? meta.linkedRevision ?? null,
      currentRevision: rawItem.currentRevision ?? rawItem.currentSourceRevision ?? meta.currentRevision ?? null,
      stale: Boolean(rawItem.stale ?? meta.stale),
      missing: Boolean(rawItem.missing ?? meta.missing),
    };
  }

  function buildDossierHref(info) {
    const did = String(info?.dossierId || info?.linkedDossierId || "").trim();
    if (!did) return "";
    const branch = String(info?.branchId || info?.linkedBranchId || "main").trim() || "main";
    const params = new URLSearchParams();
    const kind = String(info?.kind || info?.dossierKind || "").trim();
    if (kind === "event" || kind === "事件") params.set("view", "events");
    params.set("dossier", did);
    params.set("branch", branch);
    return "/?" + params.toString();
  }

  /* -------------------------------------------------------------------
     规范化扩展包状态（统一草稿与酒馆现装扩展模型）
     ------------------------------------------------------------------- */
  function normalizePackState(kind, raw) {
    const isDraft = kind === "draft";
    const rawHealth = raw?.healthSummary || raw?.health_summary || raw?.preflight || null;
    const overrideTargetsByUid = (
      rawHealth?.overrideTargetsByUid && typeof rawHealth.overrideTargetsByUid === "object"
        ? rawHealth.overrideTargetsByUid
        : (rawHealth?.override_targets_by_uid && typeof rawHealth.override_targets_by_uid === "object"
          ? rawHealth.override_targets_by_uid
          : {})
    );

    const entries = Array.isArray(raw?.entries) ? raw.entries.map((row, idx) => {
      const uid = row?.uid != null ? row.uid : (idx + 1);
      const uidKey = String(uid);
      const overrideTargets = Array.isArray(row?.overrideTargets) && row.overrideTargets.length
        ? row.overrideTargets
        : (Array.isArray(overrideTargetsByUid[uidKey]) ? overrideTargetsByUid[uidKey] : []);
      return {
        ...row,
        uid,
        comment: String(row?.comment || row?.name || row?.title || `未命名条目 ${idx + 1}`),
        content: String(row?.content || ""),
        key: splitKeys(row?.key || row?.keys || []),
        keysecondary: splitKeys(row?.keysecondary || row?.secondaryKeys || []),
        constant: isEntryConstant(row),
        disable: isEntryDisabled(row),
        order: Number.isFinite(Number(row?.order)) ? Number(row.order) : (100 + idx),
        depth: Number.isFinite(Number(row?.depth)) ? Number(row.depth) : 4,
        position: row?.position ?? 0,
        book: String(row?.book || raw?.books?.[0] || ""),
        overrideTargets,
      };
    }) : [];

    const groups = Array.isArray(raw?.groups) ? [...new Set(raw.groups.filter(Boolean))] : [];
    const entryGroups = raw?.entryGroups && typeof raw.entryGroups === "object"
      ? { ...raw.entryGroups }
      : {};

    // 现装扩展无自定义 entryGroups 时，若跨多本书则按书名分组，否则按自然条目展示
    if (!isDraft && !groups.length) {
      const uniqueBooks = [...new Set(entries.map(r => r.book).filter(Boolean))];
      if (uniqueBooks.length > 1) {
        groups.push(...uniqueBooks);
        for (const r of entries) {
          if (r.book) entryGroups[String(r.uid)] = r.book;
        }
      }
    }

    const entryByUid = new Map(entries.map(r => [String(r.uid), r]));
    const linkedStatusRaw = raw?.linkedStatus || raw?.linked_status || {};
    const linkedMap = new Map();
    if (Array.isArray(linkedStatusRaw)) {
      for (const item of linkedStatusRaw) {
        if (item?.uid != null) {
          const uidKey = String(item.uid);
          const normalized = normalizeLinkedRecord(item, entryByUid.get(uidKey) || null);
          if (normalized) linkedMap.set(uidKey, normalized);
        }
      }
    } else if (linkedStatusRaw && typeof linkedStatusRaw === "object") {
      for (const [k, v] of Object.entries(linkedStatusRaw)) {
        if (v && typeof v === "object") {
          const uidKey = String(k);
          const normalized = normalizeLinkedRecord({ uid: k, ...v }, entryByUid.get(uidKey) || null);
          if (normalized) linkedMap.set(uidKey, normalized);
        }
      }
    }
    for (const r of entries) {
      const uidKey = String(r.uid);
      if (!linkedMap.has(uidKey) && (r.linkedDossierId || r.linkMeta || r.sourceLink)) {
        const normalized = normalizeLinkedRecord(r, r);
        if (normalized) linkedMap.set(uidKey, normalized);
      }
    }

    const health = buildHealthSummary(rawHealth);

    const revision = Number.isFinite(Number(raw?.revision)) ? Number(raw.revision) : 1;
    const rawActiveRev = raw?.activeRevision ?? raw?.active_revision;
    const activeRevision = Number.isFinite(Number(rawActiveRev)) && Number(rawActiveRev) >= 1
      ? Number(rawActiveRev)
      : revision;

    return {
      kind,
      isDraft,
      id: isDraft ? String(raw?.id || "") : String(raw?.packId || raw?.id || ""),
      packId: !isDraft ? String(raw?.packId || raw?.id || "") : "",
      name: String(raw?.name || raw?.title || "未命名扩展包").trim(),
      revision,
      activeRevision,
      type: normalizePackType(raw?.type),
      region_name: String(raw?.region_name || raw?.regionName || "").trim(),
      summary: String(raw?.summary || "").trim(),
      disable_targets: Array.isArray(raw?.disable_targets)
        ? raw.disable_targets.join("、")
        : String(raw?.disable_targets || "").trim(),
      replace_targets: Array.isArray(raw?.replace_targets)
        ? raw.replace_targets.join("、")
        : String(raw?.replace_targets || "").trim(),
      originKind: normalizeOriginKind(raw?.originKind, isDraft),
      originLabel: ORIGIN_LABELS[normalizeOriginKind(raw?.originKind, isDraft)] || (isDraft ? "原创" : "工坊"),
      version: String(raw?.version || "").trim(),
      books: Array.isArray(raw?.books) ? raw.books : [],
      entries,
      groups,
      entryGroups,
      linkedMap,
      overrideTargetsByUid,
      relatedCharacters: Array.isArray(raw?.relatedCharacters) ? raw.relatedCharacters : [],
      relatedEvents: Array.isArray(raw?.relatedEvents) ? raw.relatedEvents : [],
      health,
      lastChangeSummary: raw?.lastChangeSummary || raw?.last_change_summary || null,
      updatedAt: raw?.updatedAt || raw?.updated_at || "",
      raw,
    };
  }

  function buildExpansionUrl(kind, id, tab, uid) {
    const params = new URLSearchParams({ view: "expansions" });
    if (kind === "draft") params.set("draft", id);
    else params.set("packId", id);
    if (tab && tab !== "entries") params.set("tab", tab);
    if (uid != null && uid !== "") params.set("uid", String(uid));
    return "/?" + params.toString();
  }

  /* -------------------------------------------------------------------
     体检抽屉弹窗（点击「定位到该条」自动切回包内条目 + 选中 uid + 平滑高亮）
     ------------------------------------------------------------------- */
  function openHealthDrawer(packState, onLocateEntry) {
    const health = packState.health;
    if (!health || !health.issues.length) return;

    const grouped = new Map();
    for (const issue of health.issues) {
      const cat = issue.categoryLabel || "条目体检提醒";
      if (!grouped.has(cat)) grouped.set(cat, []);
      grouped.get(cat).push(issue);
    }

    const budgetNote = health.constantTokens > 0
      ? `<div class="exp-health-budget">常驻条目当前约 <strong>${health.constantTokens}</strong> Token${health.budgetTokens ? `（参考预算 ${health.budgetTokens}）` : ""}</div>`
      : "";

    const sectionsHtml = [...grouped.entries()].map(([catLabel, list]) => `
      <section class="exp-health-group">
        <h4><span>${esc(catLabel)}</span><small>${list.length} 项</small></h4>
        <div class="exp-health-list">
          ${list.map((issue, idx) => {
            const targetInfo = issue.targetName
              ? `<p class="exp-health-target">涉及目标：<strong>${esc(issue.targetName)}</strong>${issue.targetBook ? `（来源：${esc(issue.targetBook)}）` : ""}</p>`
              : "";
            const entryTitle = issue.entryTitle
              || (issue.uid ? cleanEntryTitle(packState.entries.find(r => String(r.uid) === String(issue.uid))) : "");
            return `<article class="exp-health-item" data-level="${esc(issue.level)}">
              <div class="exp-health-item-head">
                <span class="exp-lamp-badge" data-level="${esc(issue.level)}">${issue.level === "red" ? "越界" : "提醒"}</span>
                <strong>${esc(issue.title)}</strong>
                ${issue.uid ? `<button type="button" class="studio-action exp-btn-locate" data-locate-uid="${esc(issue.uid)}">${icon("jump", 13)}<span>定位到该条</span></button>` : ""}
              </div>
              ${entryTitle ? `<div class="exp-health-entry-ref">条目：${esc(entryTitle)}</div>` : ""}
              ${targetInfo}
              ${issue.detail ? `<p class="exp-health-detail">${esc(issue.detail)}</p>` : ""}
              ${issue.hint ? `<p class="exp-health-hint"><b>建议</b>　${esc(issue.hint)}</p>` : ""}
            </article>`;
          }).join("")}
        </div>
      </section>
    `).join("");

    openSubDialog({
      title: `扩展体检 · ${health.label}`,
      subtitle: "对照官方世界书、酒馆宏、变量路径与覆写关系的自动体检结果。",
      width: "lg",
      bodyHtml: `${budgetNote}<div class="exp-health-drawer-body">${sectionsHtml}</div>`,
      onMount: (dlg, { close }) => {
        dlg.addEventListener("click", ev => {
          const btn = ev.target.closest("[data-locate-uid]");
          if (!btn) return;
          const uid = btn.dataset.locateUid;
          close("locate");
          if (typeof onLocateEntry === "function") onLocateEntry(uid);
        });
      },
    });
  }

  /* -------------------------------------------------------------------
     核心工作空间控制器（同时服务 CodexSheet 宽小窗与 CodexFocusFrame 聚焦镜）
     ------------------------------------------------------------------- */
  function createExpansionController({ initialKind, initialId, initialTab = "entries", initialUid = null, focusMode = false, onChanged = null }) {
    const state = {
      kind: initialKind === "installed" ? "installed" : "draft",
      id: String(initialId || ""),
      pack: null,
      loading: true,
      loadError: "",
      activeTab: initialTab || "entries",
      selectedUid: initialUid != null ? String(initialUid) : null,
      editingEntryUid: null, // null = 阅览态；"__new__" = 新建条目；具体 uid = 编辑该条
      editingOverview: false,
      treeSearch: "",
      collapsedGroups: new Set(),
      mobileTreeOpen: false,
      highlightUid: null,
      versionsData: null,
      versionsViewMode: "snapshot", // "snapshot"（只读查看此版内容）| "diff"（版本对比）
      selectedVersionRev: null,
      versionSnapshotCache: new Map(),
      versionSnapshotLoading: false,
      versionSnapshotError: "",
      diffFrom: null,
      diffTo: null,
      diffResult: null,
      diffLoading: false,
      statusMessage: "",
      statusLevel: "",
      shellCtx: null,
      bodyEl: null,
      busy: false,
    };

    function notifyChanged() {
      if (typeof onChanged === "function") {
        try { onChanged(state.pack); } catch { /* ignore */ }
      }
    }

    function setBannerStatus(msg, level = "") {
      state.statusMessage = msg || "";
      state.statusLevel = level || "";
      const bar = state.bodyEl?.querySelector("[data-exp-status]");
      if (bar) {
        bar.textContent = state.statusMessage;
        bar.dataset.level = state.statusLevel;
        bar.hidden = !state.statusMessage;
      }
    }

    function buildTabsDef() {
      const count = state.pack?.entries?.length;
      const tabs = [
        { id: "entries", label: "包内条目", icon: "book", count: Number.isFinite(count) ? count : "" },
        { id: "overview", label: "包概览与关联", icon: "dossier" },
      ];
      if (state.kind === "draft") {
        tabs.push({ id: "versions", label: "版本与演化", icon: "history" });
      }
      return tabs;
    }

    function buildHeaderSubtitle() {
      if (!state.pack) return state.kind === "draft" ? "扩展包草案" : "酒馆现装扩展";
      if (state.pack.isDraft) {
        const typeLabel = PACK_TYPES[state.pack.type] || "扩展包";
        const parts = [`修订 #${state.pack.revision}`, typeLabel];
        if (state.pack.region_name) parts.push(state.pack.region_name);
        return parts.join(" · ");
      }
      const parts = [state.pack.originLabel];
      if (state.pack.version) parts.push(state.pack.version);
      if (state.pack.books?.length) parts.push(state.pack.books[0]);
      return parts.join(" · ");
    }

    function buildHealthPillSpec() {
      const health = state.pack?.health;
      if (!health) return null;
      return {
        level: health.level,
        label: health.label,
        title: `查看 ${health.label} 详情并定位到对应条目`,
        onClick: () => openHealthDrawer(state.pack, uid => locateEntry(uid)),
      };
    }

    function buildOverflowItems() {
      if (!state.pack) return [];
      const pack = state.pack;
      const items = [];

      if (pack.isDraft) {
        items.push({
          id: "exp-export-json",
          group: "导出与流转",
          icon: "download",
          label: "导出独立世界书 (.json)",
          description: "自动汇总引用挂载条目并导出完整世界书",
          disabled: !pack.entries.length,
          onClick: () => handleExportJson(),
        });
        items.push({
          id: "exp-submission",
          group: "导出与流转",
          icon: "package",
          label: "送去工坊投稿打包",
          description: "带入工坊投稿台核验分类与标签",
          onClick: () => {
            const url = `/?view=workshop&tab=submission&draft=${encodeURIComponent(pack.id)}`;
            if (window.CodexSheet?.isOpen?.()) window.CodexSheet.close({ restoreUrl: false });
            window.location.href = url;
          },
        });
        items.push({
          id: "exp-lorebook-sim",
          group: "排雷透视",
          icon: "radar",
          label: "触发与 Token 透视",
          description: "用一段对话测算触发策略与上下文开销",
          href: `/?view=lorebook-sim&draft=${encodeURIComponent(pack.id)}`,
          target: "_blank",
          rel: "noopener",
        });
        items.push({
          id: "exp-conflict-matrix",
          group: "排雷透视",
          icon: "compare",
          label: "覆写冲突与变量核查",
          description: "对照本机全部世界书核查同名冲突",
          href: `/?view=consistency-lab&tab=expansion-matrix&source=${encodeURIComponent("draft:" + pack.id)}`,
          target: "_blank",
          rel: "noopener",
        });
        items.push({ separator: true });
        items.push({
          id: "exp-delete-draft",
          icon: "trash",
          label: "删除扩展包",
          danger: true,
          onClick: () => handleDeleteDraft(),
        });
      } else {
        items.push({
          id: "exp-fork-installed",
          group: "衍生创作",
          icon: "branch",
          label: "以此参考建兼容衍生扩展",
          description: "复制为本地编辑中扩展包，绝不修改酒馆原件",
          onClick: () => handleForkInstalled(),
        });
        items.push({
          id: "exp-export-installed",
          group: "导出与透视",
          icon: "download",
          label: "导出独立世界书 (.json)",
          description: "导出本扩展包的干净独立世界书副本",
          disabled: !pack.entries.length,
          onClick: () => handleExportJson(),
        });
        items.push({
          id: "exp-lorebook-sim",
          group: "导出与透视",
          icon: "radar",
          label: "触发与 Token 透视",
          href: "/?view=lorebook-sim",
          target: "_blank",
          rel: "noopener",
        });
      }
      return items;
    }

    function syncShellChrome() {
      const ctx = state.shellCtx;
      if (!ctx || !state.pack) return;
      if (focusMode) {
        const versionTag = state.pack.isDraft ? `修订 #${state.pack.revision}` : state.pack.originLabel;
        ctx.setTitle?.(state.pack.name, versionTag);
      } else {
        ctx.setTitle?.(state.pack.name, buildHeaderSubtitle());
        ctx.setTabs?.(buildTabsDef(), state.activeTab);
      }
      ctx.setHealthPill?.(buildHealthPillSpec());
      ctx.setOverflowItems?.(buildOverflowItems());
    }

    async function loadPackData({ preserveSelection = true } = {}) {
      state.loading = true;
      state.loadError = "";
      try {
        const raw = state.kind === "draft"
          ? await apiRequest("expansion/draft", { params: { id: state.id } })
          : await apiRequest("expansion/installed/detail", { params: { packId: state.id } });
        state.pack = normalizePackState(state.kind, raw);
        if (!preserveSelection || !state.pack.entries.some(r => String(r.uid) === String(state.selectedUid))) {
          state.selectedUid = state.pack.entries.length ? String(state.pack.entries[0].uid) : null;
        }
      } catch (err) {
        state.loadError = pretty(err.message);
      } finally {
        state.loading = false;
      }
    }

    async function loadVersionSnapshot(rev, { rerender = true } = {}) {
      const targetRev = Number(rev);
      if (!state.pack?.isDraft || !Number.isInteger(targetRev) || targetRev < 1) return null;
      state.selectedVersionRev = targetRev;
      state.versionSnapshotError = "";
      if (state.versionSnapshotCache.has(targetRev)) {
        state.versionSnapshotLoading = false;
        if (rerender) renderCurrentTab();
        return state.versionSnapshotCache.get(targetRev);
      }
      state.versionSnapshotLoading = true;
      if (rerender) renderCurrentTab();
      try {
        const snap = await apiRequest("expansion/draft/version", {
          params: { id: state.pack.id, revision: targetRev },
        });
        state.versionSnapshotCache.set(targetRev, snap);
        return snap;
      } catch (err) {
        state.versionSnapshotError = pretty(err.message);
        return null;
      } finally {
        state.versionSnapshotLoading = false;
        if (rerender && state.activeTab === "versions") renderCurrentTab();
      }
    }

    async function loadVersionsData() {
      if (!state.pack?.isDraft) return;
      try {
        const data = await apiRequest("expansion/draft/versions", { params: { id: state.pack.id } });
        state.versionsData = data;
        const versions = Array.isArray(data?.versions) ? data.versions : [];
        const activeRev = Number(data?.activeRevision ?? data?.active_revision ?? data?.currentRevision ?? state.pack.activeRevision ?? state.pack.revision);
        if (!state.selectedVersionRev || !versions.some(v => Number(v.revision) === Number(state.selectedVersionRev))) {
          state.selectedVersionRev = activeRev || (versions[0] ? Number(versions[0].revision) : null);
        }
        if (state.selectedVersionRev) {
          await loadVersionSnapshot(state.selectedVersionRev, { rerender: false });
        }
        if (versions.length >= 2) {
          const sorted = [...versions].sort((a, b) => Number(b.revision) - Number(a.revision));
          if (!state.diffTo || !sorted.some(v => Number(v.revision) === Number(state.diffTo))) {
            state.diffTo = activeRev && sorted.some(v => Number(v.revision) === activeRev)
              ? activeRev
              : Number(sorted[0].revision);
          }
          const toObj = sorted.find(v => Number(v.revision) === Number(state.diffTo));
          const toParent = Number(toObj?.parentRevision ?? toObj?.parent_revision ?? 0);
          if (!state.diffFrom || !sorted.some(v => Number(v.revision) === Number(state.diffFrom)) || Number(state.diffFrom) === Number(state.diffTo)) {
            if (toParent && sorted.some(v => Number(v.revision) === toParent) && toParent !== Number(state.diffTo)) {
              state.diffFrom = toParent;
            } else {
              const fallback = sorted.find(v => Number(v.revision) !== Number(state.diffTo));
              state.diffFrom = fallback ? Number(fallback.revision) : null;
            }
          }
          if (state.versionsViewMode === "diff" && state.diffFrom && state.diffTo) {
            await loadVersionDiff(state.diffFrom, state.diffTo, { rerender: false });
          }
        } else {
          state.diffFrom = null;
          state.diffTo = null;
          state.diffResult = null;
        }
      } catch (err) {
        state.versionsData = { error: pretty(err.message), versions: [] };
      }
    }

    async function loadVersionDiff(fromRev, toRev, { rerender = true } = {}) {
      if (!state.pack?.isDraft || !fromRev || !toRev || Number(fromRev) === Number(toRev)) {
        state.diffResult = null;
        if (rerender) renderCurrentTab();
        return;
      }
      state.diffFrom = Number(fromRev);
      state.diffTo = Number(toRev);
      state.diffLoading = true;
      if (rerender) renderCurrentTab();
      try {
        state.diffResult = await apiRequest("expansion/draft/diff", {
          params: { id: state.pack.id, from: state.diffFrom, to: state.diffTo },
        });
      } catch (err) {
        state.diffResult = { error: pretty(err.message), changedEntries: [] };
      } finally {
        state.diffLoading = false;
        if (rerender) renderCurrentTab();
      }
    }

    function locateEntry(uid) {
      if (uid == null) return;
      state.selectedUid = String(uid);
      state.editingEntryUid = null;
      state.highlightUid = String(uid);
      state.mobileTreeOpen = false;
      if (state.activeTab !== "entries") {
        state.activeTab = "entries";
        state.shellCtx?.setTab?.("entries");
      }
      renderCurrentTab();
      window.requestAnimationFrame(() => {
        const readerPane = state.bodyEl?.querySelector("[data-exp-reader-pane]");
        const treeNode = state.bodyEl?.querySelector(`[data-tree-uid="${CSS.escape ? CSS.escape(String(uid)) : String(uid)}"]`);
        treeNode?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
        if (readerPane) {
          readerPane.scrollIntoView?.({ block: "start", behavior: "smooth" });
          readerPane.classList.remove("exp-locate-pulse");
          void readerPane.offsetWidth;
          readerPane.classList.add("exp-locate-pulse");
        }
        window.setTimeout(() => { state.highlightUid = null; }, 1400);
      });
    }

    function isCandlcGuardError(err) {
      const raw = `${err?.rawError || ""}\n${err?.message || ""}`;
      return /allow_candlc_override|(?:canDLC|扩展战斗协议|更复杂与全面的战斗协议)[\s\S]{0,24}(?:核心协议|战斗协议|协议冲突|核心规则)|独立战斗扩展/i.test(raw);
    }

    async function handleExportJson(allowCandlcOverride = false) {
      if (!state.pack) return;
      try {
        setBannerStatus(allowCandlcOverride ? "正在放行战斗协议保护并导出 (.json)…" : "正在生成独立世界书 (.json)…", "");
        const disableTargets = splitKeys(state.pack.disable_targets);
        const replaceTargets = splitKeys(state.pack.replace_targets);
        const body = state.pack.isDraft
          ? {
              id: state.pack.id,
              name: state.pack.name,
              entries: state.pack.raw?.entries || state.pack.entries,
              preserve_directory: true,
              disable_targets: disableTargets,
              replace_targets: replaceTargets,
              ...(allowCandlcOverride ? { allow_candlc_override: true } : {}),
            }
          : {
              name: state.pack.name,
              entries: state.pack.entries,
              preserve_directory: true,
              disable_targets: disableTargets,
              replace_targets: replaceTargets,
              ...(allowCandlcOverride ? { allow_candlc_override: true } : {}),
            };
        const filename = await downloadJsonExport(body, `${state.pack.name}.json`);
        setBannerStatus(`已导出「${filename}」。`, "green");
      } catch (err) {
        if (!allowCandlcOverride && isCandlcGuardError(err)) {
          const confirmed = await confirmSubDialog({
            title: "确认放行扩展战斗协议核心保护",
            description: "当前扩展包触及了《更复杂与全面的战斗协议》的核心规则条目。如果本扩展包确实用于替换或改造战斗协议，可点击下方按钮放行并导出；否则建议先取消并核对条目标题与替换指令。",
            confirmLabel: "确认放行并导出",
            danger: true,
            iconName: "castle",
          });
          if (confirmed) {
            await handleExportJson(true);
            return;
          }
          setBannerStatus("已取消导出，你可以先检查扩展包内涉及战斗协议的条目。", "yellow");
          return;
        }
        setBannerStatus(pretty(err.message), "red");
      }
    }

    async function handleDeleteDraft() {
      if (!state.pack?.isDraft) return;
      const ok = await confirmSubDialog({
        title: "删除扩展包",
        description: `确定永久删除本地扩展包「${state.pack.name}」及其版本历史？此操作无法撤销。`,
        confirmLabel: "确认删除",
        danger: true,
      });
      if (!ok) return;
      try {
        await withSyncWrite(() => apiRequest("expansion/draft/delete", {
          body: { id: state.pack.id, expectedRevision: state.pack.revision },
        }));
        notifyChanged();
        if (!focusMode) window.CodexSheet?.close?.();
        else window.location.href = "/?view=expansions";
      } catch (err) {
        setBannerStatus(pretty(err.message), "red");
      }
    }

    async function handleForkInstalled() {
      if (!state.pack || state.pack.isDraft) return;
      const defaultName = `${state.pack.name}（衍生扩展）`;
      openSubDialog({
        title: "以此参考建兼容衍生扩展",
        subtitle: "将当前现装扩展的条目结构复制到一份全新的本地编辑中扩展包，原酒馆文件保持绝对只读。",
        width: "sm",
        bodyHtml: `
          <form class="exp-form" data-fork-form>
            <label class="exp-field">
              <span>新扩展包名称 <b>*</b></span>
              <input name="name" required value="${esc(defaultName)}" autocomplete="off">
            </label>
            <p class="exp-form-status" data-fork-status role="status"></p>
            <div class="exp-sub-actions">
              <button type="button" class="studio-action" data-cancel>取消</button>
              <button type="submit" class="studio-action exp-btn-primary" data-submit>${icon("branch", 15)}<span>生成本地草案</span></button>
            </div>
          </form>
        `,
        onMount: (dlg, { close }) => {
          dlg.querySelector("[data-cancel]")?.addEventListener("click", () => close());
          const form = dlg.querySelector("[data-fork-form]");
          const statusEl = dlg.querySelector("[data-fork-status]");
          const submitBtn = dlg.querySelector("[data-submit]");
          form?.elements?.name?.select?.();
          form?.addEventListener("submit", async ev => {
            ev.preventDefault();
            const name = String(form.elements.name.value || "").trim();
            if (!name) return;
            submitBtn.disabled = true;
            statusEl.textContent = "正在生成本地衍生扩展包…";
            try {
              const forked = await withSyncWrite(() => apiRequest("expansion/draft/fork-installed", {
                body: { packId: state.pack.packId, name },
              }));
              close("forked");
              notifyChanged();
              if (focusMode) {
                mountExpansionInFocusFrame({ kind: "draft", id: forked.id }, { onChanged });
              } else {
                openExpansionInSheet({ kind: "draft", id: forked.id }, { onChanged });
              }
            } catch (err) {
              statusEl.textContent = pretty(err.message);
              statusEl.dataset.level = "red";
              submitBtn.disabled = false;
            }
          });
        },
      });
    }

    async function handleSyncLinked(uids = null) {
      if (!state.pack?.isDraft) return;
      try {
        setBannerStatus("正在同步源档案最新定稿…", "");
        const updated = await withSyncWrite(() => apiRequest("expansion/draft/sync-linked", {
          body: {
            id: state.pack.id,
            expectedRevision: state.pack.revision,
            ...(Array.isArray(uids) && uids.length ? { uids } : {}),
          },
        }));
        state.pack = normalizePackState("draft", updated);
        state.versionsData = null;
        state.versionSnapshotCache.clear();
        syncShellChrome();
        notifyChanged();
        renderCurrentTab();
        setBannerStatus("已同步源档案最新定稿，体检结果已刷新。", "green");
      } catch (err) {
        setBannerStatus(pretty(err.message), "red");
      }
    }

    async function handleDeleteEntry(uid) {
      if (!state.pack?.isDraft) return;
      const entry = state.pack.entries.find(r => String(r.uid) === String(uid));
      if (!entry) return;
      const ok = await confirmSubDialog({
        title: "删除条目",
        description: `确定从扩展包移出「${cleanEntryTitle(entry)}」？历史版本中仍可查回。`,
        confirmLabel: "确认删除",
        danger: true,
      });
      if (!ok) return;
      try {
        const updated = await withSyncWrite(() => apiRequest("expansion/draft/entry/delete", {
          body: {
            id: state.pack.id,
            expectedRevision: state.pack.revision,
            uid: entry.uid,
          },
        }));
        state.pack = normalizePackState("draft", updated);
        state.editingEntryUid = null;
        state.versionsData = null;
        state.versionSnapshotCache.clear();
        if (!state.pack.entries.some(r => String(r.uid) === String(state.selectedUid))) {
          state.selectedUid = state.pack.entries.length ? String(state.pack.entries[0].uid) : null;
        }
        syncShellChrome();
        notifyChanged();
        renderCurrentTab();
        setBannerStatus(`已删除「${cleanEntryTitle(entry)}」。`, "green");
      } catch (err) {
        setBannerStatus(pretty(err.message), "red");
      }
    }

    function openGroupManagerDialog() {
      if (!state.pack?.isDraft) return;
      let localGroups = [...state.pack.groups];
      let localMapping = { ...state.pack.entryGroups };
      let changed = false;
      let saving = false;

      openSubDialog({
        title: "管理分组",
        subtitle: "自由新建、重命名或删除分组。删除分组时，组内条目会安全退回「未分组」。",
        width: "md",
        bodyHtml: `<div class="exp-group-mgr" data-group-mgr></div>`,
        onMount: (dlg, { body }) => {
          const host = body.querySelector("[data-group-mgr]");

          async function persistGroups(nextGroups, nextMapping) {
            const current = state.pack;
            if (!current?.isDraft) throw new Error("当前扩展包状态已失效，请重新打开。");
            const payload = {
              id: current.id,
              revision: current.revision,
              name: current.name,
              type: current.type,
              region_name: current.region_name,
              summary: current.summary,
              disable_targets: current.disable_targets,
              replace_targets: current.replace_targets,
              entries: current.raw?.entries || current.entries,
              groups: nextGroups,
              entryGroups: nextMapping,
            };
            const saved = await withSyncWrite(() => apiRequest("expansion/draft", { body: payload }));
            state.pack = normalizePackState("draft", saved);
            localGroups = [...state.pack.groups];
            localMapping = { ...state.pack.entryGroups };
            state.versionsData = null;
            state.versionSnapshotCache.clear();
            changed = true;
            syncShellChrome();
            notifyChanged();
          }

          function paintMgr(errMsg = "") {
            const currentEntries = state.pack?.entries || [];
            const rowsHtml = localGroups.length
              ? localGroups.map((g, idx) => {
                  const count = currentEntries.filter(r => localMapping[String(r.uid)] === g).length;
                  return `<form class="exp-group-row" data-rename-group="${idx}">
                    <div class="exp-group-row-input">
                      <input name="groupName" value="${esc(g)}" aria-label="分组名称">
                      <small>${count} 条</small>
                    </div>
                    <div class="exp-group-row-btns">
                      <button type="submit" class="studio-action"${saving ? " disabled" : ""}>改名</button>
                      <button type="button" class="studio-action exp-btn-danger" data-del-group="${idx}"${saving ? " disabled" : ""}>删除</button>
                    </div>
                  </form>`;
                }).join("")
              : `<p class="exp-empty-note">当前还没有自定义分组，可以在上方新建第一个分组。</p>`;

            host.innerHTML = `
              <form class="exp-group-add" data-add-group>
                <input name="newGroup" placeholder="输入新分组名称（如：地理风物、组织势力、核心机制）" autocomplete="off">
                <button type="submit" class="studio-action exp-btn-primary"${saving ? " disabled" : ""}>${icon("plus", 14)}<span>新增分组</span></button>
              </form>
              ${errMsg ? `<p class="exp-form-status" data-level="red">${esc(errMsg)}</p>` : ""}
              <div class="exp-group-list">${rowsHtml}</div>
            `;
          }

          host.addEventListener("submit", async ev => {
            ev.preventDefault();
            if (saving) return;
            const form = ev.target;
            if (form.hasAttribute("data-add-group")) {
              const name = String(form.elements.newGroup.value || "").trim();
              if (!name) return paintMgr("请填写分组名称。");
              if (localGroups.includes(name)) return paintMgr("已经有同名分组，请换一个名称。");
              const prevGroups = [...localGroups];
              const prevMapping = { ...localMapping };
              const nextGroups = [...localGroups, name];
              const nextMapping = { ...localMapping };
              saving = true;
              try {
                await persistGroups(nextGroups, nextMapping);
                saving = false;
                paintMgr("");
              } catch (err) {
                localGroups = prevGroups;
                localMapping = prevMapping;
                saving = false;
                paintMgr(pretty(err.message));
              }
              return;
            }
            if (form.hasAttribute("data-rename-group")) {
              const idx = Number(form.dataset.renameGroup);
              const prev = localGroups[idx];
              const next = String(form.elements.groupName.value || "").trim();
              if (!next) return paintMgr("分组名称不能为空。");
              if (next === prev) return;
              if (localGroups.includes(next)) return paintMgr("已经有同名分组，请换一个名称。");
              const prevGroups = [...localGroups];
              const prevMapping = { ...localMapping };
              const nextGroups = [...localGroups];
              nextGroups[idx] = next;
              const nextMapping = { ...localMapping };
              for (const [uid, grp] of Object.entries(nextMapping)) {
                if (grp === prev) nextMapping[uid] = next;
              }
              saving = true;
              try {
                await persistGroups(nextGroups, nextMapping);
                saving = false;
                paintMgr("");
              } catch (err) {
                localGroups = prevGroups;
                localMapping = prevMapping;
                saving = false;
                paintMgr(pretty(err.message));
              }
            }
          });

          host.addEventListener("click", async ev => {
            if (saving) return;
            const delBtn = ev.target.closest("[data-del-group]");
            if (!delBtn) return;
            const idx = Number(delBtn.dataset.delGroup);
            const name = localGroups[idx];
            if (!name) return;
            const prevGroups = [...localGroups];
            const prevMapping = { ...localMapping };
            const nextGroups = localGroups.filter((_, i) => i !== idx);
            const nextMapping = { ...localMapping };
            for (const [uid, grp] of Object.entries(nextMapping)) {
              if (grp === name) delete nextMapping[uid];
            }
            saving = true;
            try {
              await persistGroups(nextGroups, nextMapping);
              saving = false;
              paintMgr("");
            } catch (err) {
              localGroups = prevGroups;
              localMapping = prevMapping;
              saving = false;
              paintMgr(pretty(err.message));
            }
          });

          dlg.addEventListener("close", () => {
            if (changed) renderCurrentTab();
          }, { once: true });

          paintMgr();
        },
      });
    }

    async function openLinkDossierDialog() {
      if (!state.pack?.isDraft) return;
      let catalogData = { dossiers: [] };
      try {
        catalogData = await apiRequest("catalog");
      } catch (err) {
        setBannerStatus(pretty(err.message), "red");
        return;
      }
      const dossiers = (catalogData?.dossiers || []).filter(d => ["character", "event", "角色", "事件"].includes(d.kind));
      const dossierOptions = dossiers.map(d => ({
        value: String(d.dossierId || ""),
        label: `${d.title}（${d.kind === "event" || d.kind === "事件" ? "事件" : "角色"}）`,
      }));
      const groupOptions = [{ value: "", label: "未分组" }, ...state.pack.groups.map(g => ({ value: g, label: g }))];

      openSubDialog({
        title: "收编本地角色或事件档案",
        subtitle: "选择本地编辑中的角色或事件，并决定以「引用挂载」或「独立拷贝」方式收入当前扩展包。",
        width: "md",
        bodyHtml: dossiers.length
          ? `<form class="exp-form" data-link-form>
              <div class="exp-field">
                <span>选择本地档案 <b>*</b></span>
                ${renderStudioSelect({
                  label: "选择本地档案",
                  value: dossierOptions[0]?.value || "",
                  options: dossierOptions,
                  attrs: { "data-exp-select": "dossierId" },
                })}
              </div>
              <div class="exp-field">
                <span>放入分组（选填）</span>
                ${renderStudioSelect({
                  label: "放入分组",
                  value: "",
                  options: groupOptions,
                  attrs: { "data-exp-select": "group" },
                })}
              </div>
              <fieldset class="exp-mode-fieldset">
                <legend>收录模式</legend>
                <div class="exp-mode-cards">
                  <label class="exp-mode-card">
                    <input type="radio" name="mode" value="reference" checked>
                    <span class="exp-mode-card-body">
                      <strong>引用挂载 <em>推荐</em></strong>
                      <small>保留与原档案的同步关联。源稿更新时可一键同步，导出世界书时自动汇总最新定稿。</small>
                    </span>
                  </label>
                  <label class="exp-mode-card">
                    <input type="radio" name="mode" value="copy">
                    <span class="exp-mode-card-body">
                      <strong>独立拷贝</strong>
                      <small>将当前定稿复制为包内独立条目，后续包内改动与原档案完全独立、互不影响。</small>
                    </span>
                  </label>
                </div>
              </fieldset>
              <p class="exp-form-status" data-link-status role="status"></p>
              <div class="exp-sub-actions">
                <button type="button" class="studio-action" data-cancel>取消</button>
                <button type="submit" class="studio-action exp-btn-primary" data-submit>${icon("plus", 15)}<span>确认收编</span></button>
              </div>
            </form>`
          : `<p class="exp-empty-note">当前还没有可收编的本地角色或事件草稿。先在角色档案或事件档案创建草稿后再来收编。</p>`,
        onMount: (dlg, { close }) => {
          dlg.querySelector("[data-cancel]")?.addEventListener("click", () => close());
          const form = dlg.querySelector("[data-link-form]");
          if (!form) return;
          const statusEl = dlg.querySelector("[data-link-status]");
          const submitBtn = dlg.querySelector("[data-submit]");
          form.addEventListener("submit", async ev => {
            ev.preventDefault();
            const dossierId = readSelectValue(form, "dossierId", dossierOptions[0]?.value || "").trim();
            const group = readSelectValue(form, "group", "").trim();
            const mode = String(form.elements.mode.value || "reference");
            if (!dossierId) return;
            submitBtn.disabled = true;
            statusEl.textContent = "正在收编档案条目…";
            statusEl.dataset.level = "";
            try {
              const updated = await withSyncWrite(() => apiRequest("expansion/draft/link", {
                body: {
                  id: state.pack.id,
                  expectedRevision: state.pack.revision,
                  dossierId,
                  branchId: "main",
                  mode,
                  group,
                },
              }));
              state.pack = normalizePackState("draft", updated);
              state.versionsData = null;
              state.versionSnapshotCache.clear();
              close("linked");
              syncShellChrome();
              notifyChanged();
              renderCurrentTab();
              setBannerStatus(
                mode === "reference" ? "已按「引用挂载」收编到当前扩展包。" : "已按「独立拷贝」收编到当前扩展包。",
                "green",
              );
            } catch (err) {
              statusEl.textContent = pretty(err.message);
              statusEl.dataset.level = "red";
              submitBtn.disabled = false;
            }
          });
        },
      });
    }

    /* -----------------------------------------------------------------
       渲染 Tab 1：包内条目（2A 左分组条目树 × 右单条阅览与原地微调）
       ----------------------------------------------------------------- */
    function buildGroupedEntries(pack, query) {
      const q = String(query || "").normalize("NFKC").toLocaleLowerCase("zh-CN").trim();
      const filtered = pack.entries.filter(row => {
        if (!q) return true;
        const grp = pack.entryGroups[String(row.uid)] || "未分组";
        const hay = [row.comment, grp, ...(row.key || []), ...(row.keysecondary || [])]
          .join(" ").normalize("NFKC").toLocaleLowerCase("zh-CN");
        return hay.includes(q);
      });

      const buckets = new Map();
      for (const g of pack.groups) buckets.set(g, []);
      const ungrouped = [];
      for (const row of filtered) {
        const g = pack.entryGroups[String(row.uid)] || "";
        if (g && buckets.has(g)) buckets.get(g).push(row);
        else if (g) {
          buckets.set(g, [row]);
        } else {
          ungrouped.push(row);
        }
      }
      const result = [];
      for (const [name, list] of buckets.entries()) {
        if (list.length || !q) result.push({ name, items: list, ungrouped: false });
      }
      if (ungrouped.length || (!result.length && !q)) {
        result.push({ name: "未分组", items: ungrouped, ungrouped: true });
      }
      return { groups: result, totalMatched: filtered.length };
    }

    function renderTreeNodeHtml(row) {
      const pack = state.pack;
      const uidStr = String(row.uid);
      const selected = state.editingEntryUid === null && uidStr === String(state.selectedUid);
      const editing = String(state.editingEntryUid) === uidStr;
      const isConst = row.constant;
      const disabled = row.disable;
      const tokens = estimateTokens(row.content);
      const issueLevel = pack.health?.byUid?.get(uidStr) || "";
      const linkInfo = pack.linkedMap.get(uidStr);
      const isStale = Boolean(linkInfo?.stale);
      const isMissing = Boolean(linkInfo?.missing);

      return `<button type="button" class="exp-tree-item${selected || editing ? " is-selected" : ""}${disabled ? " is-disabled" : ""}"
        data-tree-uid="${esc(uidStr)}" aria-current="${selected || editing ? "true" : "false"}" title="${esc(row.comment)}">
        <span class="exp-lamp-dot ${isConst ? "is-blue" : "is-green"}" title="${isConst ? "常驻触发" : "关键词触发"}"></span>
        <span class="exp-tree-item-copy">
          <span class="exp-tree-item-title">${esc(cleanEntryTitle(row))}</span>
          <span class="exp-tree-item-meta">
            <span>~${tokens}t</span>
            ${disabled ? '<span class="exp-tree-off">停用</span>' : ""}
            ${linkInfo?.mode === "reference" ? `<span class="exp-tree-ref${isStale || isMissing ? " is-stale" : ""}">${isMissing ? "源稿缺失" : (isStale ? "源稿已更新" : "引用")}</span>` : ""}
          </span>
        </span>
        ${issueLevel ? `<span class="exp-tree-issue-dot" data-level="${esc(issueLevel)}" title="${issueLevel === "red" ? "本条有越界项" : "本条有体检提醒"}"></span>` : ""}
      </button>`;
    }

    function renderEntryEditorHtml(entry, isNew) {
      const pack = state.pack;
      const currentGroup = isNew ? "" : (pack.entryGroups[String(entry.uid)] || "");
      const groupOptions = [
        { value: "", label: "未分组" },
        ...pack.groups.map(g => ({ value: g, label: g })),
      ];
      const isConst = Boolean(entry.constant);
      const isEnabled = !entry.disable;
      const linkInfo = !isNew ? pack.linkedMap.get(String(entry.uid)) : null;
      const refDetachNoticeHtml = linkInfo?.mode === "reference"
        ? `<div class="exp-link-banner is-stale">
            <div class="exp-link-banner-copy">
              ${icon("linkCheck", 15)}
              <span>本条当前为「引用挂载」（关联「${esc(linkInfo.dossierName || linkInfo.dossierId || "源档案")}」）。在扩展包内保存微调后，将自动解除引用并转为「独立维护」，避免导出时被源档案覆盖本次改动。</span>
            </div>
          </div>`
        : "";

      return `<div class="exp-editor-wrap" data-codex-dirty="true">
        <div class="exp-editor-head">
          <div>
            <h3>${isNew ? "新增扩展条目" : `微调条目 · ${esc(cleanEntryTitle(entry))}`}</h3>
            <p class="exp-muted">保存后直接单条落盘并自动刷新体检结果，不打断当前阅读位置。</p>
          </div>
          <button type="button" class="studio-action" data-cancel-entry-edit>取消</button>
        </div>
        ${refDetachNoticeHtml}
        <form class="exp-form exp-entry-form" data-entry-edit-form>
          <div class="exp-form-grid">
            <label class="exp-field exp-field--wide">
              <span>条目标题 <b>*</b></span>
              <input name="comment" required value="${esc(entry.comment || "")}" placeholder="例如：[DLC][扩展] 银月港风物志">
            </label>
            <div class="exp-field">
              <span>所属分组</span>
              ${renderStudioSelect({
                label: "所属分组",
                value: currentGroup,
                options: groupOptions,
                attrs: { "data-exp-select": "group" },
              })}
            </div>
            <div class="exp-field">
              <span>触发策略</span>
              <div class="exp-segmented" role="radiogroup" aria-label="触发策略">
                <label class="exp-seg-opt">
                  <input type="radio" name="strategy" value="keyword"${!isConst ? " checked" : ""}>
                  <span><i class="exp-lamp-dot is-green"></i>关键词触发</span>
                </label>
                <label class="exp-seg-opt">
                  <input type="radio" name="strategy" value="constant"${isConst ? " checked" : ""}>
                  <span><i class="exp-lamp-dot is-blue"></i>常驻触发</span>
                </label>
              </div>
            </div>
            <label class="exp-field">
              <span>主触发关键词</span>
              <input name="key" value="${esc((entry.key || []).join("、"))}" placeholder="多个词用顿号或逗号分隔">
            </label>
            <label class="exp-field">
              <span>次触发关键词（选填）</span>
              <input name="keysecondary" value="${esc((entry.keysecondary || []).join("、"))}" placeholder="选填，多个词用顿号分隔">
            </label>
            <div class="exp-field exp-field--inline-nums">
              <label class="exp-sub-num">
                <span>插入顺序</span>
                <input type="number" name="order" value="${esc(entry.order ?? 100)}">
              </label>
              <label class="exp-sub-num">
                <span>扫描深度</span>
                <input type="number" name="depth" min="0" max="999" value="${esc(entry.depth ?? 4)}">
              </label>
              <label class="exp-sub-toggle">
                <input type="checkbox" name="enabled"${isEnabled ? " checked" : ""}>
                <span>启用本条</span>
              </label>
            </div>
            <label class="exp-field exp-field--wide">
              <span>条目正文</span>
              <textarea name="content" rows="12" placeholder="在此编写或微调世界书条目正文…">${esc(entry.content || "")}</textarea>
            </label>
            <label class="exp-field exp-field--wide">
              <span>本次改动摘要（选填，记入版本时间线）</span>
              <input name="changeSummary" placeholder="例如：补充港口夜市细节与触发词">
            </label>
          </div>
          <p class="exp-form-status" data-entry-edit-status role="status"></p>
          <div class="exp-sub-actions">
            <button type="button" class="studio-action" data-cancel-entry-edit>取消</button>
            <button type="submit" class="studio-action exp-btn-primary" data-save-entry-btn>${icon("save", 15)}<span>保存本条</span></button>
          </div>
        </form>
      </div>`;
    }

    function renderEntryReaderHtml(entry) {
      const pack = state.pack;
      if (!entry) {
        return `<div class="exp-reader-empty">
          ${icon("book", 28)}
          <h3>当前扩展包还没有条目</h3>
          <p>${pack.isDraft ? "点击左侧「＋ 新增条目」动笔，或切到「包概览与关联」收编已有本地角色与事件。" : "此现装扩展包暂无可展示的条目。"}</p>
          ${pack.isDraft ? `<button type="button" class="studio-action exp-btn-primary" data-add-entry>${icon("plus", 15)}<span>新增第一条条目</span></button>` : ""}
        </div>`;
      }
      const uidStr = String(entry.uid);
      const groupName = pack.entryGroups[uidStr] || "未分组";
      const tokens = estimateTokens(entry.content);
      const directives = parseDirectiveTargets(entry, pack.overrideTargetsByUid);
      const linkInfo = pack.linkedMap.get(uidStr);
      const entryIssues = (pack.health?.issues || []).filter(it => String(it.uid || "") === uidStr);

      const keysHtml = entry.key?.length
        ? entry.key.map(k => `<span class="exp-kw-tag">${esc(k)}</span>`).join("")
        : `<span class="exp-muted">${entry.constant ? "常驻条目无需触发词" : "尚未设置主触发词"}</span>`;
      const secKeysHtml = entry.keysecondary?.length
        ? `<div class="exp-meta-row"><span class="exp-meta-k">次触发词</span><div class="exp-meta-v exp-kw-list">${entry.keysecondary.map(k => `<span class="exp-kw-tag is-secondary">${esc(k)}</span>`).join("")}</div></div>`
        : "";
      const overrideHtml = directives.length
        ? `<div class="exp-meta-row"><span class="exp-meta-k">覆写与停用目标</span><div class="exp-meta-v exp-directive-list">${directives.map(d => {
            const kindLabel = d.kind === "disable" ? "停用" : (d.kind === "require" ? "依赖" : "替换");
            const bookText = d.book
              ? d.book
              : (d.status === "resolved_internal"
                ? "本扩展包内"
                : (d.status === "unresolved" || d.status === "missing_dependency" || d.status === "suspected_typo"
                  ? "未在已连接世界书中找到"
                  : "未命中已连接世界书"));
            return `<span class="exp-directive-item">${kindLabel}「<strong>${esc(d.name)}</strong>」<em> · ${esc(bookText)}</em></span>`;
          }).join("")}</div></div>`
        : "";

      const linkHref = linkInfo ? buildDossierHref(linkInfo) : "";
      const linkTargetLabel = linkInfo ? (linkInfo.dossierName || linkInfo.dossierId || "源档案") : "";
      const linkBannerHtml = linkInfo
        ? `<div class="exp-link-banner${linkInfo.stale || linkInfo.missing ? " is-stale" : ""}">
            <div class="exp-link-banner-copy">
              ${icon("linkCheck", 15)}
              <span>${linkInfo.mode === "reference" ? "引用挂载自" : "独立拷贝自"}本地档案
                ${linkHref && !linkInfo.missing
                  ? `<a class="exp-inline-dossier-link" style="text-decoration:none;font-weight:600" href="${esc(linkHref)}" target="_blank" rel="noopener">${esc(linkTargetLabel)}</a>`
                  : `<strong>${esc(linkTargetLabel)}</strong>`}
                ${linkInfo.linkedRevision ? `（同步版次 #${esc(linkInfo.linkedRevision)}）` : ""}
              </span>
            </div>
            ${linkInfo.mode === "reference" && linkInfo.stale && !linkInfo.missing && pack.isDraft
              ? `<button type="button" class="studio-action exp-btn-primary exp-btn-compact" data-sync-uid="${esc(uidStr)}">${icon("refresh", 14)}<span>源稿已更新 · 一键同步</span></button>`
              : `<span class="exp-link-state">${linkInfo.mode === "reference" ? (linkInfo.missing ? "源档案已移出" : "已同步最新") : "独立维护"}</span>`}
          </div>`
        : "";

      const issueInlineHtml = entryIssues.length
        ? `<div class="exp-entry-issues">
            ${entryIssues.map(it => `<div class="exp-entry-issue-line" data-level="${esc(it.level)}">
              <span class="exp-lamp-badge" data-level="${esc(it.level)}">${it.level === "red" ? "越界" : "提醒"}</span>
              <span><strong>${esc(it.title)}</strong>${it.detail ? ` — ${esc(it.detail)}` : ""}</span>
            </div>`).join("")}
          </div>`
        : "";

      const isPulsing = state.highlightUid && String(state.highlightUid) === uidStr;

      return `<article class="exp-reader-pane${isPulsing ? " exp-locate-pulse" : ""}" data-exp-reader-pane data-entry-uid="${esc(uidStr)}">
        <header class="exp-entry-header">
          <div class="exp-entry-header-top">
            <div class="exp-entry-title-block">
              <div class="exp-entry-kicker">
                <span>${esc(groupName)}</span>
                <span>·</span>
                <span>${entry.disable ? "已停用" : "已启用"}</span>
                <span>·</span>
                <span>约 ${tokens} Token</span>
                ${!pack.isDraft && entry.book ? `<span>·</span><span>${esc(entry.book)}</span>` : ""}
              </div>
              <h3 class="exp-entry-title">${esc(cleanEntryTitle(entry))}</h3>
              ${entry.comment !== cleanEntryTitle(entry) ? `<div class="exp-entry-raw-name">${esc(entry.comment)}</div>` : ""}
            </div>
            <div class="exp-entry-actions">
              <button type="button" class="studio-action exp-btn-quiet" data-copy-entry-body title="复制条目正文">${icon("copy", 14)}<span>复制正文</span></button>
              ${pack.isDraft ? `<button type="button" class="studio-action exp-btn-primary" data-edit-entry="${esc(uidStr)}">${icon("pencil", 14)}<span>微调本条</span></button>` : ""}
              ${pack.isDraft ? `<button type="button" class="studio-action exp-btn-quiet exp-btn-danger-ghost" data-delete-entry="${esc(uidStr)}" title="删除本条">${icon("trash", 14)}</button>` : ""}
            </div>
          </div>

          <div class="exp-entry-meta-strip">
            <div class="exp-meta-row">
              <span class="exp-meta-k">触发策略</span>
              <span class="exp-meta-v exp-strategy-val">
                <i class="exp-lamp-dot ${entry.constant ? "is-blue" : "is-green"}"></i>
                <strong>${entry.constant ? "常驻触发" : "关键词触发"}</strong>
                <span class="exp-meta-sep">·</span>
                <span>顺序 ${esc(entry.order)}</span>
                <span class="exp-meta-sep">·</span>
                <span>深度 ${esc(entry.depth)}</span>
              </span>
            </div>
            <div class="exp-meta-row">
              <span class="exp-meta-k">主触发词</span>
              <div class="exp-meta-v exp-kw-list">${keysHtml}</div>
            </div>
            ${secKeysHtml}
            ${overrideHtml}
          </div>
          ${linkBannerHtml}
          ${issueInlineHtml}
        </header>

        <div class="exp-entry-body" data-exp-entry-body></div>
      </article>`;
    }

    function renderEntriesTab(container) {
      const pack = state.pack;
      const { groups, totalMatched } = buildGroupedEntries(pack, state.treeSearch);
      const selectedEntry = pack.entries.find(r => String(r.uid) === String(state.selectedUid)) || pack.entries[0] || null;
      if (selectedEntry && state.selectedUid !== String(selectedEntry.uid)) {
        state.selectedUid = String(selectedEntry.uid);
      }

      const isEditingNew = state.editingEntryUid === "__new__";
      const editingEntry = isEditingNew
        ? { uid: null, comment: "", key: [], keysecondary: [], content: "", constant: false, disable: false, order: 100 + pack.entries.length, depth: 4 }
        : (state.editingEntryUid != null ? pack.entries.find(r => String(r.uid) === String(state.editingEntryUid)) : null);

      const treeGroupsHtml = groups.map(grp => {
        const collapsed = state.collapsedGroups.has(grp.name);
        return `<section class="exp-tree-group" data-group-name="${esc(grp.name)}"${collapsed ? ' data-collapsed="true"' : ""}>
          <button type="button" class="exp-tree-group-head" data-toggle-group="${esc(grp.name)}" aria-expanded="${String(!collapsed)}">
            <span class="exp-tree-caret" aria-hidden="true"></span>
            <span class="exp-tree-group-name">${esc(grp.name)}</span>
            <span class="exp-tree-group-count">${grp.items.length}</span>
          </button>
          <div class="exp-tree-group-items"${collapsed ? " hidden" : ""}>
            ${grp.items.length ? grp.items.map(renderTreeNodeHtml).join("") : `<div class="exp-tree-empty-group">暂无条目</div>`}
          </div>
        </section>`;
      }).join("");

      const currentLabel = selectedEntry ? cleanEntryTitle(selectedEntry) : "暂无条目";
      const blueCount = pack.entries.filter(r => r.constant).length;
      const greenCount = pack.entries.length - blueCount;

      container.innerHTML = `
        <div class="exp-status-bar" data-exp-status role="status" data-level="${esc(state.statusLevel)}"${state.statusMessage ? "" : " hidden"}>${esc(state.statusMessage)}</div>
        <div class="exp-workspace${focusMode ? " is-focus" : ""}">
          <div class="exp-mobile-bar">
            <button type="button" class="exp-mobile-picker" data-toggle-mobile-tree aria-expanded="${String(state.mobileTreeOpen)}">
              <span class="exp-mobile-picker-copy">
                <small>包内条目（${pack.entries.length}）</small>
                <strong>${esc(currentLabel)}</strong>
              </span>
              <span class="exp-mobile-picker-caret">${state.mobileTreeOpen ? "收起列表" : "切换条目"}</span>
            </button>
            ${pack.isDraft ? `<button type="button" class="studio-action exp-btn-primary exp-btn-compact" data-add-entry>${icon("plus", 14)}<span>新增条目</span></button>` : ""}
          </div>

          <aside class="exp-tree-rail${state.mobileTreeOpen ? " is-mobile-open" : ""}" aria-label="包内条目目录">
            <div class="exp-tree-toolbar">
              <div class="exp-tree-search-wrap">
                ${icon("search", 14)}
                <input type="search" class="exp-tree-search" data-tree-search value="${esc(state.treeSearch)}" placeholder="筛选条目标题或关键词…" autocomplete="off">
              </div>
              ${pack.isDraft ? `<div class="exp-tree-actions">
                <button type="button" class="studio-action exp-btn-primary exp-btn-compact" data-add-entry>${icon("plus", 14)}<span>新增条目</span></button>
                <button type="button" class="studio-action exp-btn-quiet exp-btn-compact" data-manage-groups>${icon("branch", 14)}<span>管理分组</span></button>
              </div>` : `<div class="exp-tree-stat-line">
                <span>共 ${pack.entries.length} 条</span>
                <span>·</span>
                <span><i class="exp-lamp-dot is-blue"></i>${blueCount}</span>
                <span><i class="exp-lamp-dot is-green"></i>${greenCount}</span>
              </div>`}
            </div>
            <div class="exp-tree-scroll">
              ${totalMatched ? treeGroupsHtml : `<p class="exp-empty-note">${state.treeSearch ? "没有匹配的条目。" : "目录为空，点击上方「新增条目」开始。"}</p>`}
            </div>
          </aside>

          <div class="exp-detail-stage">
            ${editingEntry ? renderEntryEditorHtml(editingEntry, isEditingNew) : renderEntryReaderHtml(selectedEntry)}
          </div>
        </div>
      `;

      // 用 StudioReader 安全渲染正文
      if (!editingEntry && selectedEntry) {
        const bodyHost = container.querySelector("[data-exp-entry-body]");
        if (bodyHost) {
          if (window.StudioReader?.render) {
            window.StudioReader.render(bodyHost, selectedEntry.content || "（本条目正文为空）", { bodyFormat: "markdown" });
          } else {
            const pre = document.createElement("div");
            pre.className = "exp-fallback-prose";
            pre.textContent = selectedEntry.content || "（本条目正文为空）";
            bodyHost.replaceChildren(pre);
          }
        }
      }

      if (editingEntry) {
        bindEntryEditorEvents(container, editingEntry, isEditingNew);
      }

      const searchInput = container.querySelector("[data-tree-search]");
      if (searchInput) {
        searchInput.addEventListener("input", () => {
          state.treeSearch = searchInput.value;
          const pos = searchInput.selectionStart;
          renderEntriesTab(container);
          const nextInput = container.querySelector("[data-tree-search]");
          if (nextInput) {
            nextInput.focus({ preventScroll: true });
            if (typeof pos === "number") nextInput.setSelectionRange(pos, pos);
          }
        });
      }
    }

    function bindEntryEditorEvents(container, editingEntry, isNew) {
      const form = container.querySelector("[data-entry-edit-form]");
      const statusEl = container.querySelector("[data-entry-edit-status]");
      const saveBtn = container.querySelector("[data-save-entry-btn]");
      if (!form) return;

      form.addEventListener("submit", async ev => {
        ev.preventDefault();
        const comment = String(form.elements.comment.value || "").trim();
        if (!comment) {
          statusEl.textContent = "请填写条目标题。";
          statusEl.dataset.level = "red";
          form.elements.comment.focus();
          return;
        }
        const nextUid = isNew
          ? (state.pack.entries.reduce((max, r) => Math.max(max, Number(r.uid) || 0), 0) + 1)
          : editingEntry.uid;
        const linkInfo = !isNew ? state.pack.linkedMap.get(String(editingEntry.uid)) : null;
        const rawExisting = isNew
          ? {}
          : (state.pack.raw?.entries?.find(r => String(r.uid) === String(editingEntry.uid)) || {});
        const isDetachingReference = !isNew && (
          linkInfo?.mode === "reference" || rawExisting.linkMode === "reference"
        );
        if (isDetachingReference) {
          const confirmed = await confirmSubDialog({
            title: "保存微调并转为独立维护",
            description: `本条当前为「引用挂载」（关联「${linkInfo?.dossierName || rawExisting.linkedTitle || "源档案"}」）。保存原地微调后，将自动解除引用并转为扩展包内的「独立维护」条目，以避免后续导出时被源档案覆盖本次修改。`,
            confirmLabel: "确认保存并转为独立维护",
            iconName: "castle",
          });
          if (!confirmed) return;
        }
        const constant = form.elements.strategy.value === "constant";
        const entryPayload = {
          ...rawExisting,
          uid: nextUid,
          comment,
          key: splitKeys(form.elements.key.value),
          keysecondary: splitKeys(form.elements.keysecondary.value),
          constant,
          disable: !form.elements.enabled.checked,
          order: Number.isFinite(Number(form.elements.order.value)) ? Number(form.elements.order.value) : 100,
          depth: Number.isFinite(Number(form.elements.depth.value)) ? Number(form.elements.depth.value) : 4,
          content: String(form.elements.content.value || ""),
          ...(isDetachingReference
            ? {
                linkMode: "copy",
                linkedDossierId: null,
                linkedBranchId: null,
                linkedRevision: null,
                sourceSha: null,
                linkedKind: null,
                linkedTitle: null,
              }
            : {}),
        };
        const group = readSelectValue(form, "group", "").trim();
        const changeSummary = String(form.elements.changeSummary.value || "").trim();

        saveBtn.disabled = true;
        statusEl.textContent = "正在保存并体检…";
        statusEl.dataset.level = "";
        try {
          const saved = await withSyncWrite(() => apiRequest("expansion/draft/entry", {
            body: {
              id: state.pack.id,
              expectedRevision: state.pack.revision,
              entry: entryPayload,
              group,
              changeSummary,
            },
          }));
          state.pack = normalizePackState("draft", saved);
          state.selectedUid = String(nextUid);
          state.editingEntryUid = null;
          state.versionsData = null;
          state.versionSnapshotCache.clear();
          syncShellChrome();
          notifyChanged();
          renderCurrentTab();
          setBannerStatus(
            isNew
              ? `已新增条目「${cleanEntryTitle(entryPayload)}」。`
              : (isDetachingReference
                ? `已保存「${cleanEntryTitle(entryPayload)}」，并已自动转为独立维护条目。`
                : `已保存「${cleanEntryTitle(entryPayload)}」，修订号已更新。`),
            "green",
          );
        } catch (err) {
          statusEl.textContent = pretty(err.message);
          statusEl.dataset.level = "red";
          saveBtn.disabled = false;
        }
      });
    }

    /* -----------------------------------------------------------------
       渲染 Tab 2：包概览与关联（基本资料 + 引用挂载 / 独立拷贝清单）
       ----------------------------------------------------------------- */
    function renderOverviewTab(container) {
      const pack = state.pack;
      const blueCount = pack.entries.filter(r => r.constant).length;
      const greenCount = pack.entries.length - blueCount;
      const enabledCount = pack.entries.filter(r => !r.disable).length;
      const totalTokens = pack.entries.reduce((acc, r) => acc + estimateTokens(r.content), 0);

      let metaSectionHtml = "";
      if (pack.isDraft && state.editingOverview) {
        const typeOpts = Object.entries(PACK_TYPES).map(([value, label]) => ({ value, label }));
        metaSectionHtml = `<section class="exp-overview-section">
          <div class="exp-section-head">
            <h3>编辑扩展包概览</h3>
            <button type="button" class="studio-action" data-toggle-overview-edit>取消</button>
          </div>
          <form class="exp-form" data-overview-form data-codex-dirty="true">
            <div class="exp-form-grid">
              <label class="exp-field">
                <span>扩展包名称 <b>*</b></span>
                <input name="name" required value="${esc(pack.name)}">
              </label>
              <div class="exp-field">
                <span>扩展类型</span>
                ${renderStudioSelect({
                  label: "扩展类型",
                  value: pack.type,
                  options: typeOpts,
                  attrs: { "data-exp-select": "type" },
                })}
              </div>
              <label class="exp-field">
                <span>涉及地域或势力（选填）</span>
                <input name="region_name" value="${esc(pack.region_name)}" placeholder="例如：帝国北境、苍棘之塔">
              </label>
              <label class="exp-field">
                <span>停用旧条目（选填，顿号分隔）</span>
                <input name="disable_targets" value="${esc(pack.disable_targets)}" placeholder="例如：旧版设定名">
              </label>
              <label class="exp-field exp-field--wide">
                <span>挂接替换目标（选填，顿号分隔）</span>
                <input name="replace_targets" value="${esc(pack.replace_targets)}" placeholder="填写需要挂接替换的原条目名称">
              </label>
              <label class="exp-field exp-field--wide">
                <span>扩展简介</span>
                <textarea name="summary" rows="3" placeholder="简述本扩展包的主题、地域范围与游玩看点…">${esc(pack.summary)}</textarea>
              </label>
            </div>
            <p class="exp-form-status" data-overview-status role="status"></p>
            <div class="exp-sub-actions">
              <button type="button" class="studio-action" data-toggle-overview-edit>取消</button>
              <button type="submit" class="studio-action exp-btn-primary" data-save-overview-btn>${icon("save", 15)}<span>保存概览</span></button>
            </div>
          </form>
        </section>`;
      } else {
        metaSectionHtml = `<section class="exp-overview-section">
          <div class="exp-section-head">
            <h3>扩展包档案概览</h3>
            ${pack.isDraft
              ? `<button type="button" class="studio-action" data-toggle-overview-edit>${icon("pencil", 14)}<span>编辑概览</span></button>`
              : `<button type="button" class="studio-action exp-btn-primary" data-fork-installed-btn>${icon("branch", 14)}<span>以此参考建兼容衍生扩展</span></button>`}
          </div>
          <dl class="exp-overview-dl">
            <div><dt>扩展名称</dt><dd>${esc(pack.name)}</dd></div>
            <div><dt>${pack.isDraft ? "扩展类型" : "出处分类"}</dt><dd>${esc(pack.isDraft ? (PACK_TYPES[pack.type] || "扩展包") : pack.originLabel)}</dd></div>
            <div><dt>条目统计</dt><dd>共 ${pack.entries.length} 条（已启用 ${enabledCount} 条 · 常驻 ${blueCount} 条 · 关键词 ${greenCount} 条 · 约 ${totalTokens} Token）</dd></div>
            ${pack.isDraft ? `<div><dt>当前版次</dt><dd>修订 #${esc(pack.revision)}${pack.updatedAt ? ` · 更新于 ${esc(formatTime(pack.updatedAt))}` : ""}</dd></div>` : ""}
            ${pack.region_name ? `<div><dt>地域 / 势力</dt><dd>${esc(pack.region_name)}</dd></div>` : ""}
            ${!pack.isDraft && pack.books?.length ? `<div><dt>来源世界书</dt><dd>${esc(pack.books.join("、"))}</dd></div>` : ""}
            ${pack.disable_targets ? `<div><dt>停用旧条目</dt><dd>${esc(pack.disable_targets)}</dd></div>` : ""}
            ${pack.replace_targets ? `<div><dt>挂接目标</dt><dd>${esc(pack.replace_targets)}</dd></div>` : ""}
            <div class="is-wide"><dt>扩展简介</dt><dd>${pack.summary ? esc(pack.summary) : '<span class="exp-muted">暂未填写简介。</span>'}</dd></div>
          </dl>
        </section>`;
      }

      let linkedSectionHtml = "";
      if (pack.isDraft) {
        const linkedEntries = [...pack.linkedMap.entries()].map(([uid, info]) => ({
          uid,
          entry: pack.entries.find(r => String(r.uid) === String(uid)),
          info,
        })).filter(x => x.entry);
        const staleUids = linkedEntries
          .filter(x => x.info.mode === "reference" && x.info.stale && !x.info.missing)
          .map(x => x.entry.uid);

        linkedSectionHtml = `<section class="exp-overview-section">
          <div class="exp-section-head">
            <div>
              <h3>已关联的本地角色与事件</h3>
              <p class="exp-muted">支持「引用挂载」（源档案更新后一键同步）与「独立拷贝」（包内独立演进）两种收编模式。</p>
            </div>
            <div class="exp-section-head-actions">
              ${staleUids.length ? `<button type="button" class="studio-action exp-btn-primary" data-sync-all-linked>${icon("refresh", 14)}<span>同步全部已更新引用（${staleUids.length}）</span></button>` : ""}
              <button type="button" class="studio-action" data-open-link-modal>${icon("plus", 14)}<span>收编本地档案</span></button>
            </div>
          </div>
          ${linkedEntries.length
            ? `<div class="exp-linked-list">${linkedEntries.map(({ uid, entry, info }) => {
                const sourceHref = buildDossierHref(info);
                return `
                <div class="exp-linked-row${info.stale || info.missing ? " is-stale" : ""}">
                  <div class="exp-linked-row-main">
                    <div class="exp-linked-row-top">
                      <span class="exp-mode-tag ${info.mode === "reference" ? "is-ref" : "is-copy"}">${info.mode === "reference" ? "引用挂载" : "独立拷贝"}</span>
                      <button type="button" class="exp-jump-entry-btn" data-jump-entry="${esc(uid)}">${esc(cleanEntryTitle(entry))}</button>
                    </div>
                    <div class="exp-linked-row-meta">
                      <span>来源：${esc(info.dossierName || info.dossierId || "本地档案")}</span>
                      ${info.linkedRevision ? `<span>· 同步于修订 #${esc(info.linkedRevision)}</span>` : ""}
                      ${info.missing
                        ? `<span class="exp-stale-note">· 源档案已移出</span>`
                        : (info.stale ? `<span class="exp-stale-note">· 源稿已更新</span>` : "")}
                    </div>
                  </div>
                  <div class="exp-linked-row-actions">
                    ${info.mode === "reference" && info.stale && !info.missing
                      ? `<button type="button" class="studio-action exp-btn-primary exp-btn-compact" data-sync-uid="${esc(uid)}">${icon("refresh", 13)}<span>一键同步</span></button>`
                      : ""}
                    ${sourceHref && !info.missing
                      ? `<a class="studio-action exp-btn-quiet exp-btn-compact" href="${esc(sourceHref)}" target="_blank" rel="noopener">查看源档案</a>`
                      : ""}
                  </div>
                </div>
              `;
              }).join("")}</div>`
            : `<p class="exp-empty-note">尚未收编本地角色或事件档案。点击右上角「收编本地档案」，可将已打磨好的角色或事件挂载进本扩展包。</p>`}
        </section>`;
      } else {
        const chars = pack.relatedCharacters || [];
        const events = pack.relatedEvents || [];
        linkedSectionHtml = `<section class="exp-overview-section">
          <div class="exp-section-head">
            <h3>同源关联角色与事件</h3>
          </div>
          ${(chars.length || events.length)
            ? `<div class="exp-related-grid">
                ${chars.length ? `<div class="exp-related-col">
                  <h4>关联角色（${chars.length}）</h4>
                  <ul class="exp-related-list">${chars.map(c => `<li>
                    <a class="exp-related-link" href="/?sourceRef=${encodeURIComponent(c.sourceRef)}" target="_blank" rel="noopener">${esc(c.title)}</a>
                    <small>${esc(c.book || "")}</small>
                  </li>`).join("")}</ul>
                </div>` : ""}
                ${events.length ? `<div class="exp-related-col">
                  <h4>关联事件（${events.length}）</h4>
                  <ul class="exp-related-list">${events.map(ev => `<li>
                    <a class="exp-related-link" href="/?view=events&amp;sourceRef=${encodeURIComponent(ev.sourceRef)}" target="_blank" rel="noopener">${esc(ev.title)}</a>
                    <small>${esc(ev.book || "")}</small>
                  </li>`).join("")}</ul>
                </div>` : ""}
              </div>`
            : `<p class="exp-empty-note">本现装扩展包未识别到跨条关联的独立角色或事件。</p>`}
        </section>`;
      }

      container.innerHTML = `
        <div class="exp-status-bar" data-exp-status role="status" data-level="${esc(state.statusLevel)}"${state.statusMessage ? "" : " hidden"}>${esc(state.statusMessage)}</div>
        <div class="exp-overview-wrap">
          ${metaSectionHtml}
          ${linkedSectionHtml}
        </div>
      `;

      if (pack.isDraft && state.editingOverview) {
        const form = container.querySelector("[data-overview-form]");
        const statusEl = container.querySelector("[data-overview-status]");
        const saveBtn = container.querySelector("[data-save-overview-btn]");
        form?.addEventListener("submit", async ev => {
          ev.preventDefault();
          const name = String(form.elements.name.value || "").trim();
          if (!name) {
            statusEl.textContent = "请填写扩展包名称。";
            statusEl.dataset.level = "red";
            return;
          }
          saveBtn.disabled = true;
          statusEl.textContent = "正在保存概览…";
          try {
            const saved = await withSyncWrite(() => apiRequest("expansion/draft", {
              body: {
                id: pack.id,
                revision: pack.revision,
                name,
                type: normalizePackType(readSelectValue(form, "type", pack.type)),
                region_name: String(form.elements.region_name.value || "").trim(),
                summary: String(form.elements.summary.value || "").trim(),
                disable_targets: splitKeys(form.elements.disable_targets.value).join("、"),
                replace_targets: splitKeys(form.elements.replace_targets.value).join("、"),
                entries: pack.raw?.entries || pack.entries,
                groups: pack.groups,
                entryGroups: pack.entryGroups,
              },
            }));
            state.pack = normalizePackState("draft", saved);
            state.editingOverview = false;
            state.versionsData = null;
            state.versionSnapshotCache.clear();
            syncShellChrome();
            notifyChanged();
            renderCurrentTab();
            setBannerStatus("扩展包概览已保存。", "green");
          } catch (err) {
            statusEl.textContent = pretty(err.message);
            statusEl.dataset.level = "red";
            saveBtn.disabled = false;
          }
        });
      }
    }

    /* -----------------------------------------------------------------
       渲染 Tab 3：版本与演化（演化树分叉轨 + 点击只读快照预览 / 版本对比互斥 + 指针切回）
       ----------------------------------------------------------------- */
    function buildVersionTreeRows(rawVersions, activeRev) {
      const asc = [...(rawVersions || [])]
        .filter(v => v && Number.isFinite(Number(v.revision)))
        .sort((a, b) => Number(a.revision) - Number(b.revision));
      if (!asc.length) return { rows: [], hasBranches: false };

      const revMap = new Map();
      const childrenByParent = new Map();
      for (let i = 0; i < asc.length; i++) {
        const raw = asc[i];
        const rev = Number(raw.revision);
        let parentRev = raw.parentRevision ?? raw.parent_revision;
        if (parentRev === undefined) {
          parentRev = i > 0 ? Number(asc[i - 1].revision) : null;
        }
        parentRev = Number.isInteger(Number(parentRev)) && Number(parentRev) >= 1 && Number(parentRev) !== rev
          ? Number(parentRev)
          : null;
        const item = { ...raw, revision: rev, parentRevision: parentRev };
        revMap.set(rev, item);
        const key = parentRev && revMap.has(parentRev) ? parentRev : 0;
        if (!childrenByParent.has(key)) childrenByParent.set(key, []);
        childrenByParent.get(key).push(item);
      }

      let hasBranches = false;
      for (const [parentKey, list] of childrenByParent.entries()) {
        if (parentKey !== 0 && list.length > 1) {
          hasBranches = true;
          break;
        }
      }

      if (!hasBranches) {
        const rows = [...asc].reverse().map(raw => {
          const node = revMap.get(Number(raw.revision));
          return {
            ...node,
            depth: 0,
            isForkHead: false,
            isBranchTip: (childrenByParent.get(node.revision) || []).length === 0,
          };
        });
        return { rows, hasBranches: false };
      }

      // 存在分叉时：先标出含当前生效节点的路径作为主轨（depth 0），其余分叉轨缩进呈现
      const activeLine = new Set();
      let cursor = activeRev;
      const guard = new Set();
      while (cursor && revMap.has(cursor) && !guard.has(cursor)) {
        activeLine.add(cursor);
        guard.add(cursor);
        cursor = revMap.get(cursor).parentRevision;
      }

      const ordered = [];
      const visited = new Set();
      function walk(node, depth, isForkHead) {
        if (!node || visited.has(node.revision)) return;
        visited.add(node.revision);
        const kids = (childrenByParent.get(node.revision) || []).slice();
        ordered.push({
          ...node,
          depth: Math.min(depth, 3),
          isForkHead: Boolean(isForkHead),
          isBranchTip: kids.length === 0,
        });
        // 主轨优先直行，支线按修订号从新到旧展开
        kids.sort((a, b) => {
          const aMain = activeLine.has(a.revision) ? 1 : 0;
          const bMain = activeLine.has(b.revision) ? 1 : 0;
          if (aMain !== bMain) return bMain - aMain;
          return b.revision - a.revision;
        });
        kids.forEach((child, idx) => {
          const isSideFork = kids.length > 1 && !activeLine.has(child.revision) && (idx > 0 || activeLine.has(kids[0].revision));
          walk(child, isSideFork ? depth + 1 : depth, isSideFork);
        });
      }

      const roots = (childrenByParent.get(0) || []).sort((a, b) => a.revision - b.revision);
      for (const r of roots) walk(r, 0, false);
      for (const node of revMap.values()) {
        if (!visited.has(node.revision)) walk(node, 0, false);
      }
      // 演化树按新修订靠近顶部的直觉：若根在最前则保持清晰父→子自上而下阅读，分叉缩进从父节点长出
      return { rows: ordered, hasBranches: true };
    }

    function renderSnapshotPreviewHtml(snap, activeRev) {
      if (state.versionSnapshotLoading) {
        return `<div class="exp-loading-box">正在读取 修订 #${esc(state.selectedVersionRev)} 只读快照…</div>`;
      }
      if (state.versionSnapshotError) {
        return `<p class="exp-empty-note">${esc(state.versionSnapshotError)}</p>`;
      }
      if (!snap) {
        return `<p class="exp-empty-note">点击左侧任意修订节点，即可在此只读预览该版本的完整分组与条目正文。</p>`;
      }

      const rev = Number(snap.revision);
      const parentRev = snap.parentRevision ?? snap.parent_revision ?? null;
      const isCurrent = rev === activeRev;
      const entries = Array.isArray(snap.entries) ? snap.entries : [];
      const groups = Array.isArray(snap.groups) ? snap.groups : [];
      const entryGroups = snap.entryGroups && typeof snap.entryGroups === "object" ? snap.entryGroups : {};
      const blueCount = entries.filter(r => isEntryConstant(r)).length;
      const greenCount = entries.length - blueCount;
      const disabledCount = entries.filter(r => isEntryDisabled(r)).length;

      // 按分组组织快照条目
      const buckets = new Map();
      for (const g of groups) buckets.set(g, []);
      const ungrouped = [];
      for (const row of entries) {
        const g = entryGroups[String(row.uid)] || "";
        if (g && buckets.has(g)) buckets.get(g).push(row);
        else if (g) buckets.set(g, [row]);
        else ungrouped.push(row);
      }
      const groupedList = [];
      for (const [gName, items] of buckets.entries()) {
        if (items.length) groupedList.push({ name: gName, items });
      }
      if (ungrouped.length) groupedList.push({ name: "未分组", items: ungrouped });

      const autoOpenAll = entries.length <= 6;
      let flatIndex = 0;
      const entriesHtml = groupedList.length
        ? groupedList.map(grp => `
            <section class="exp-snap-group">
              <header class="exp-snap-group-head">
                <h4>${esc(grp.name)}</h4>
                <small>${grp.items.length} 条</small>
              </header>
              <div class="exp-snap-entry-list">
                ${grp.items.map(row => {
                  const idx = flatIndex++;
                  const isConst = isEntryConstant(row);
                  const disabled = isEntryDisabled(row);
                  const keys = splitKeys(row.key || row.keys || []);
                  const secKeys = splitKeys(row.keysecondary || row.secondaryKeys || []);
                  const tokens = estimateTokens(row.content);
                  const openAttr = autoOpenAll || idx < 3 ? " open" : "";
                  return `<details class="exp-snap-entry${disabled ? " is-disabled" : ""}"${openAttr}>
                    <summary class="exp-snap-entry-head">
                      <span class="exp-lamp-dot ${isConst ? "is-blue" : "is-green"}" title="${isConst ? "常驻触发" : "关键词触发"}"></span>
                      <strong>${esc(cleanEntryTitle(row, idx))}</strong>
                      <span class="exp-snap-entry-meta">
                        <span>${isConst ? "常驻" : "关键词"}</span>
                        ${disabled ? "<span>· 停用</span>" : ""}
                        <span>· ~${tokens}t</span>
                      </span>
                    </summary>
                    <div class="exp-snap-entry-body">
                      ${keys.length ? `<div class="exp-snap-keys"><span>主触发词：</span>${keys.map(k => `<span class="exp-kw-tag">${esc(k)}</span>`).join("")}</div>` : ""}
                      ${secKeys.length ? `<div class="exp-snap-keys"><span>次触发词：</span>${secKeys.map(k => `<span class="exp-kw-tag is-secondary">${esc(k)}</span>`).join("")}</div>` : ""}
                      <div class="exp-snap-prose" data-snap-entry-idx="${idx}"></div>
                    </div>
                  </details>`;
                }).join("")}
              </div>
            </section>
          `).join("")
        : `<p class="exp-empty-note">该修订版本暂未包含世界书条目。</p>`;

      return `<div class="exp-snap-view" data-exp-snapshot-rev="${esc(rev)}">
        <header class="exp-snap-header">
          <div class="exp-snap-header-copy">
            <div class="exp-snap-title-line">
              <h4>修订 #${esc(rev)} · ${esc(snap.name || state.pack.name)}</h4>
              ${isCurrent
                ? `<span class="exp-rev-tag is-current">当前生效</span>`
                : `<span class="exp-rev-tag is-readonly">只读预览 · 未切换生效版</span>`}
            </div>
            <div class="exp-snap-meta-line">
              <span>${parentRev ? `承接自 修订 #${esc(parentRev)}` : "初始版本"}</span>
              ${snap.savedAt || snap.updated_at ? `<span>·</span><span>${esc(formatTime(snap.savedAt || snap.updated_at))}</span>` : ""}
              <span>·</span>
              <span>共 ${entries.length} 条（常驻 ${blueCount} · 关键词 ${greenCount}${disabledCount ? ` · 停用 ${disabledCount}` : ""}）</span>
              ${groups.length ? `<span>·</span><span>${groups.length} 个分组</span>` : ""}
            </div>
            ${snap.reason || snap.summary ? `<p class="exp-snap-reason">${esc(pretty(snap.reason || snap.summary))}</p>` : ""}
          </div>
          <div class="exp-snap-header-actions">
            ${!isCurrent ? `<button type="button" class="studio-action exp-btn-compact" data-compare-with-active="${esc(rev)}">${icon("compare", 13)}<span>与当前生效对比</span></button>` : ""}
            ${!isCurrent ? `<button type="button" class="studio-action exp-btn-primary exp-btn-compact" data-rollback-rev="${esc(rev)}">${icon("reset", 13)}<span>切回此版</span></button>` : ""}
          </div>
        </header>
        <div class="exp-snap-groups">${entriesHtml}</div>
      </div>`;
    }

    function renderDiffLinesHtml(entryDiff) {
      const lines = Array.isArray(entryDiff?.diffLines) && entryDiff.diffLines.length
        ? entryDiff.diffLines
        : (Array.isArray(entryDiff?.lineDiff) ? entryDiff.lineDiff : []);
      if (!lines.length) {
        const beforeText = String(entryDiff?.before?.content ?? entryDiff?.beforeContent ?? entryDiff?.before ?? "");
        const afterText = String(entryDiff?.after?.content ?? entryDiff?.afterContent ?? entryDiff?.after ?? "");
        if (beforeText === afterText) return `<p class="exp-muted">正文内容无变化，仅调整了条目元信息或触发设置。</p>`;
        const built = [];
        if (beforeText) {
          for (const l of beforeText.split(/\r?\n/).slice(0, 60)) built.push(`- ${l}`);
        }
        if (afterText) {
          for (const l of afterText.split(/\r?\n/).slice(0, 60)) built.push(`+ ${l}`);
        }
        return `<div class="exp-diff-lines">${built.map(renderSingleDiffLine).join("")}</div>`;
      }
      return `<div class="exp-diff-lines">${lines.map(renderSingleDiffLine).join("")}</div>`;
    }

    function renderSingleDiffLine(rawLine) {
      const line = typeof rawLine === "string"
        ? { text: rawLine, type: rawLine.startsWith("+") ? "add" : rawLine.startsWith("-") ? "del" : "ctx" }
        : { text: String(rawLine?.text ?? rawLine?.line ?? ""), type: String(rawLine?.type || rawLine?.kind || "ctx") };
      const cls = line.type === "add" || line.type === "added"
        ? "is-add"
        : (line.type === "del" || line.type === "removed" ? "is-del" : "is-ctx");
      return `<div class="exp-diff-line ${cls}">${esc(line.text)}</div>`;
    }

    function renderVersionsTab(container) {
      const pack = state.pack;
      if (!state.versionsData) {
        container.innerHTML = `<div class="exp-loading-box">正在载入版本演化树…</div>`;
        loadVersionsData().then(() => {
          if (state.activeTab === "versions") renderVersionsTab(container);
        });
        return;
      }
      if (state.versionsData.error) {
        container.innerHTML = `<div class="exp-empty-note">${esc(state.versionsData.error)}</div>`;
        return;
      }

      const versions = [...(state.versionsData.versions || [])]
        .sort((a, b) => Number(b.revision) - Number(a.revision));
      const activeRev = Number(
        state.versionsData.activeRevision
        ?? state.versionsData.active_revision
        ?? state.versionsData.currentRevision
        ?? pack.activeRevision
        ?? pack.revision
      );
      if (!state.selectedVersionRev || !versions.some(v => Number(v.revision) === Number(state.selectedVersionRev))) {
        state.selectedVersionRev = activeRev || (versions[0] ? Number(versions[0].revision) : null);
      }

      const { rows: treeRows, hasBranches } = buildVersionTreeRows(versions, activeRev);
      const selectedRev = Number(state.selectedVersionRev || activeRev);

      const timelineHtml = treeRows.length
        ? `<ol class="exp-version-list exp-evo-tree${hasBranches ? " has-branches" : ""}" aria-label="扩展包演化树">${treeRows.map(v => {
            const rev = Number(v.revision);
            const parentRev = v.parentRevision;
            const isCurrent = rev === activeRev;
            const isSelected = rev === selectedRev && state.versionsViewMode === "snapshot";
            const isFrom = state.versionsViewMode === "diff" && Number(state.diffFrom) === rev;
            const isTo = state.versionsViewMode === "diff" && Number(state.diffTo) === rev;
            const affected = Array.isArray(v.changedUids) ? v.changedUids
              : (Array.isArray(v.affectedEntries) ? v.affectedEntries
                : (Array.isArray(v.changedEntries) ? v.changedEntries : []));
            const parentHint = v.isForkHead && parentRev
              ? `分叉自 修订 #${parentRev}`
              : (parentRev ? `承接自 #${parentRev}` : "起始版本");
            return `<li class="exp-version-item exp-evo-node${isCurrent ? " is-current" : ""}${isSelected ? " is-selected" : ""}${isFrom || isTo ? " is-picked" : ""}${v.isForkHead ? " is-fork" : ""}" data-evo-depth="${v.depth}" data-version-rev="${esc(rev)}">
              <span class="exp-evo-rail-dot" aria-hidden="true"></span>
              <div class="exp-evo-node-card">
                <button type="button" class="exp-evo-node-trigger" data-preview-rev="${esc(rev)}" aria-pressed="${isSelected ? "true" : "false"}">
                  <div class="exp-version-item-head">
                    <div class="exp-version-rev">
                      <strong>修订 #${esc(rev)}</strong>
                      ${isCurrent ? `<span class="exp-rev-tag is-current">当前生效</span>` : ""}
                      ${v.isForkHead && parentRev ? `<span class="exp-rev-tag is-fork">分叉自 #${esc(parentRev)}</span>` : ""}
                      ${isFrom ? `<span class="exp-rev-tag">左基准</span>` : ""}
                      ${isTo ? `<span class="exp-rev-tag">右对比</span>` : ""}
                    </div>
                    <span class="exp-version-time">${esc(formatTime(v.savedAt || v.timestamp || v.updatedAt))}</span>
                  </div>
                  <p class="exp-version-summary">${esc(pretty(v.changeSummary || v.summary || (rev === 1 ? "创建初始扩展草案" : "保存扩展包修订")))}</p>
                </button>
                <div class="exp-version-foot">
                  <span class="exp-version-meta">共 ${esc(v.entryCount ?? "—")} 条${affected.length ? ` · 变动 ${affected.length} 条` : ""} · ${esc(parentHint)}</span>
                  <div class="exp-version-actions">
                    ${!isCurrent ? `<button type="button" class="studio-action exp-btn-compact" data-rollback-rev="${esc(rev)}">${icon("reset", 13)}<span>切回此版</span></button>` : ""}
                  </div>
                </div>
              </div>
            </li>`;
          }).join("")}</ol>`
        : `<p class="exp-empty-note">保存扩展包修改后，这里会自动沉淀每次修订的演化节点。</p>`;

      const versionOptions = versions.map(v => {
        const rev = Number(v.revision);
        return {
          value: String(rev),
          label: `修订 #${rev}${rev === activeRev ? "（当前生效）" : ""}`,
        };
      });

      const isSnapshotMode = state.versionsViewMode !== "diff";
      let rightPanelHtml = "";
      let activeSnapshotObj = null;

      if (isSnapshotMode) {
        activeSnapshotObj = selectedRev ? state.versionSnapshotCache.get(selectedRev) || null : null;
        if (!activeSnapshotObj && selectedRev && !state.versionSnapshotLoading && !state.versionSnapshotError) {
          loadVersionSnapshot(selectedRev, { rerender: true });
        }
        rightPanelHtml = renderSnapshotPreviewHtml(activeSnapshotObj, activeRev);
      } else {
        let diffBodyHtml = "";
        if (versions.length < 2) {
          diffBodyHtml = `<p class="exp-empty-note">当前仅有 1 个修订版本；再保存一次修改后，即可在此自由对比任意两版的条目增删与正文变化。</p>`;
        } else if (state.diffLoading) {
          diffBodyHtml = `<div class="exp-loading-box">正在计算两版差异…</div>`;
        } else if (state.diffResult?.error) {
          diffBodyHtml = `<p class="exp-empty-note">${esc(state.diffResult.error)}</p>`;
        } else if (!state.diffResult) {
          diffBodyHtml = `<div class="exp-loading-box">正在准备版本对比…</div>`;
          if (state.diffFrom && state.diffTo) {
            loadVersionDiff(state.diffFrom, state.diffTo, { rerender: true });
          }
        } else {
          const changed = Array.isArray(state.diffResult?.changedEntries)
            ? state.diffResult.changedEntries
            : (Array.isArray(state.diffResult?.affectedEntries) ? state.diffResult.affectedEntries : []);
          if (!changed.length) {
            diffBodyHtml = `<p class="exp-empty-note">修订 #${esc(state.diffFrom)} 与 修订 #${esc(state.diffTo)} 之间没有条目正文差异。</p>`;
          } else {
            const statusLabel = { added: "新增", modified: "修订", removed: "删除", deleted: "删除" };
            diffBodyHtml = `<div class="exp-diff-entries">
              ${changed.map(item => {
                const st = String(item.status || item.kind || "modified").toLowerCase();
                const label = statusLabel[st] || "变动";
                return `<details class="exp-diff-card" open>
                  <summary class="exp-diff-card-head">
                    <span class="exp-diff-status" data-status="${esc(st)}">${esc(label)}</span>
                    <strong>${esc(cleanEntryTitle({ comment: item.comment || item.title }))}</strong>
                    ${item.uid != null ? `<button type="button" class="studio-action exp-btn-quiet exp-btn-compact" data-jump-entry="${esc(item.uid)}">跳至条目</button>` : ""}
                  </summary>
                  <div class="exp-diff-card-body">${renderDiffLinesHtml(item)}</div>
                </details>`;
              }).join("")}
            </div>`;
          }
        }
        rightPanelHtml = `
          ${versions.length >= 2 ? `<div class="exp-diff-selectors exp-diff-compare-row" role="group" aria-label="选择对比版本">
            <span class="exp-diff-field">
              <span class="exp-diff-label">基准版本</span>
              ${renderStudioSelect({
                label: "基准版本",
                value: String(state.diffFrom ?? ""),
                options: versionOptions,
                attrs: { "data-exp-select": "diffFrom" },
              })}
            </span>
            <span class="exp-diff-arrow" aria-hidden="true">→</span>
            <span class="exp-diff-field">
              <span class="exp-diff-label">对比版本</span>
              ${renderStudioSelect({
                label: "对比版本",
                value: String(state.diffTo ?? ""),
                options: versionOptions,
                attrs: { "data-exp-select": "diffTo" },
              })}
            </span>
            <button type="button" class="studio-action exp-btn-primary exp-btn-compact exp-diff-run-btn" data-run-version-diff>对比</button>
          </div>` : ""}
          ${diffBodyHtml}
        `;
      }

      container.innerHTML = `
        <div class="exp-status-bar" data-exp-status role="status" data-level="${esc(state.statusLevel)}"${state.statusMessage ? "" : " hidden"}>${esc(state.statusMessage)}</div>
        <div class="exp-versions-layout">
          <section class="exp-versions-timeline">
            <div class="exp-timeline-head">
              <h3>演化树 <small>共 ${versions.length} 版</small></h3>
              <p class="exp-muted">点击任意修订节点只读预览该版内容；切回历史版仅移动生效指针，后续枝梢完整保留。</p>
            </div>
            ${timelineHtml}
          </section>
          <section class="exp-versions-diff">
            <div class="exp-diff-toolbar">
              <div class="exp-ver-mode-tabs" role="tablist" aria-label="版本审阅模式">
                <button type="button" role="tab" class="exp-ver-mode-tab${isSnapshotMode ? " is-active" : ""}" data-ver-mode="snapshot" aria-selected="${isSnapshotMode ? "true" : "false"}">${icon("book", 14)}<span>只读查看此版内容</span></button>
                <button type="button" role="tab" class="exp-ver-mode-tab${!isSnapshotMode ? " is-active" : ""}" data-ver-mode="diff" aria-selected="${!isSnapshotMode ? "true" : "false"}">${icon("compare", 14)}<span>版本对比</span></button>
              </div>
            </div>
            <div class="exp-ver-stage" role="tabpanel">
              ${rightPanelHtml}
            </div>
          </section>
        </div>
      `;

      // 在「只读查看此版内容」模式下，使用 StudioReader 安全渲染全部条目的完整正文
      if (isSnapshotMode && activeSnapshotObj && Array.isArray(activeSnapshotObj.entries)) {
        const snapGroups = Array.isArray(activeSnapshotObj.groups) ? activeSnapshotObj.groups : [];
        const snapMap = activeSnapshotObj.entryGroups && typeof activeSnapshotObj.entryGroups === "object"
          ? activeSnapshotObj.entryGroups
          : {};
        const buckets = new Map();
        for (const g of snapGroups) buckets.set(g, []);
        const ungrouped = [];
        for (const row of activeSnapshotObj.entries) {
          const g = snapMap[String(row.uid)] || "";
          if (g && buckets.has(g)) buckets.get(g).push(row);
          else if (g) buckets.set(g, [row]);
          else ungrouped.push(row);
        }
        const orderedEntries = [];
        for (const list of buckets.values()) orderedEntries.push(...list);
        orderedEntries.push(...ungrouped);

        container.querySelectorAll("[data-snap-entry-idx]").forEach(host => {
          const idx = Number(host.dataset.snapEntryIdx);
          const entry = orderedEntries[idx];
          const text = String(entry?.content || "（本条目正文为空）");
          if (window.StudioReader?.render) {
            window.StudioReader.render(host, text, { bodyFormat: "markdown" });
          } else {
            const pre = document.createElement("div");
            pre.className = "exp-fallback-prose";
            pre.textContent = text;
            host.replaceChildren(pre);
          }
        });
      }

      const fromSel = container.querySelector('[data-studio-select][data-exp-select="diffFrom"]');
      const toSel = container.querySelector('[data-studio-select][data-exp-select="diffTo"]');
      const runDiffBtn = container.querySelector("[data-run-version-diff]");
      if (fromSel && toSel) {
        const applyDiff = (explicit = false) => {
          const f = Number(fromSel.value);
          const t = Number(toSel.value);
          if (!f || !t) return;
          if (f === t) {
            if (explicit) setBannerStatus("请选择两个不同的修订版本进行对比。", "yellow");
            return;
          }
          loadVersionDiff(f, t);
        };
        fromSel.addEventListener("change", () => applyDiff(false));
        toSel.addEventListener("change", () => applyDiff(false));
        runDiffBtn?.addEventListener("click", () => applyDiff(true));
      }
    }

    function renderCurrentTab() {
      const host = state.bodyEl;
      if (!host) return;
      if (state.loading) {
        host.innerHTML = `<div class="exp-loading-box">正在载入扩展包档案…</div>`;
        return;
      }
      if (state.loadError || !state.pack) {
        host.innerHTML = `<div class="exp-empty-note">${esc(state.loadError || "未能载入扩展包。")}</div>`;
        return;
      }
      if (state.activeTab === "overview") {
        renderOverviewTab(host);
      } else if (state.activeTab === "versions" && state.pack.isDraft) {
        renderVersionsTab(host);
      } else {
        state.activeTab = "entries";
        renderEntriesTab(host);
      }
    }

    function bindDelegatedClicks(host, signal) {
      host.addEventListener("click", async ev => {
        const target = ev.target;

        const toggleMobile = target.closest("[data-toggle-mobile-tree]");
        if (toggleMobile) {
          state.mobileTreeOpen = !state.mobileTreeOpen;
          renderCurrentTab();
          return;
        }

        const toggleGroup = target.closest("[data-toggle-group]");
        if (toggleGroup) {
          const g = toggleGroup.dataset.toggleGroup;
          if (state.collapsedGroups.has(g)) state.collapsedGroups.delete(g);
          else state.collapsedGroups.add(g);
          renderCurrentTab();
          return;
        }

        const treeItem = target.closest("[data-tree-uid]");
        if (treeItem) {
          state.selectedUid = treeItem.dataset.treeUid;
          state.editingEntryUid = null;
          state.mobileTreeOpen = false;
          renderCurrentTab();
          return;
        }

        if (target.closest("[data-add-entry]")) {
          state.editingEntryUid = "__new__";
          state.mobileTreeOpen = false;
          renderCurrentTab();
          return;
        }

        if (target.closest("[data-manage-groups]")) {
          openGroupManagerDialog();
          return;
        }

        const editBtn = target.closest("[data-edit-entry]");
        if (editBtn) {
          state.editingEntryUid = editBtn.dataset.editEntry;
          renderCurrentTab();
          return;
        }

        if (target.closest("[data-cancel-entry-edit]")) {
          state.editingEntryUid = null;
          renderCurrentTab();
          return;
        }

        const delEntryBtn = target.closest("[data-delete-entry]");
        if (delEntryBtn) {
          await handleDeleteEntry(delEntryBtn.dataset.deleteEntry);
          return;
        }

        if (target.closest("[data-copy-entry-body]")) {
          const entry = state.pack?.entries?.find(r => String(r.uid) === String(state.selectedUid));
          if (entry) {
            try {
              await (window.StudioControls?.copyText?.(entry.content || "") || navigator.clipboard?.writeText?.(entry.content || ""));
              setBannerStatus(`已复制「${cleanEntryTitle(entry)}」的正文。`, "green");
            } catch {
              setBannerStatus("当前环境无法访问剪贴板。", "yellow");
            }
          }
          return;
        }

        const syncUidBtn = target.closest("[data-sync-uid]");
        if (syncUidBtn) {
          await handleSyncLinked([Number(syncUidBtn.dataset.syncUid)]);
          return;
        }

        if (target.closest("[data-sync-all-linked]")) {
          await handleSyncLinked(null);
          return;
        }

        if (target.closest("[data-toggle-overview-edit]")) {
          state.editingOverview = !state.editingOverview;
          renderCurrentTab();
          return;
        }

        if (target.closest("[data-fork-installed-btn]")) {
          handleForkInstalled();
          return;
        }

        if (target.closest("[data-open-link-modal]")) {
          await openLinkDossierDialog();
          return;
        }

        const jumpBtn = target.closest("[data-jump-entry]");
        if (jumpBtn) {
          ev.preventDefault();
          ev.stopPropagation();
          locateEntry(jumpBtn.dataset.jumpEntry);
          return;
        }

        const verModeBtn = target.closest("[data-ver-mode]");
        if (verModeBtn) {
          const nextMode = verModeBtn.dataset.verMode === "diff" ? "diff" : "snapshot";
          if (state.versionsViewMode !== nextMode) {
            state.versionsViewMode = nextMode;
            if (nextMode === "diff" && state.diffFrom && state.diffTo && !state.diffResult) {
              await loadVersionDiff(state.diffFrom, state.diffTo, { rerender: true });
            } else if (nextMode === "snapshot" && state.selectedVersionRev) {
              await loadVersionSnapshot(state.selectedVersionRev, { rerender: true });
            } else {
              renderCurrentTab();
            }
          }
          return;
        }

        const previewRevBtn = target.closest("[data-preview-rev]");
        if (previewRevBtn) {
          const rev = Number(previewRevBtn.dataset.previewRev);
          if (rev) {
            state.versionsViewMode = "snapshot";
            await loadVersionSnapshot(rev, { rerender: true });
          }
          return;
        }

        const cmpActiveBtn = target.closest("[data-compare-with-active]");
        if (cmpActiveBtn) {
          const rev = Number(cmpActiveBtn.dataset.compareWithActive);
          const activeRev = Number(
            state.versionsData?.activeRevision
            ?? state.versionsData?.active_revision
            ?? state.pack?.activeRevision
            ?? state.pack?.revision
          );
          if (rev && activeRev && rev !== activeRev) {
            state.versionsViewMode = "diff";
            await loadVersionDiff(rev, activeRev, { rerender: true });
          }
          return;
        }

        const pickFrom = target.closest("[data-pick-diff-from]");
        if (pickFrom) {
          const rev = Number(pickFrom.dataset.pickDiffFrom);
          if (rev && rev !== Number(state.diffTo)) {
            state.versionsViewMode = "diff";
            loadVersionDiff(rev, state.diffTo || state.pack.revision);
          }
          return;
        }

        const pickTo = target.closest("[data-pick-diff-to]");
        if (pickTo) {
          const rev = Number(pickTo.dataset.pickDiffTo);
          if (rev && rev !== Number(state.diffFrom)) {
            state.versionsViewMode = "diff";
            loadVersionDiff(state.diffFrom || 1, rev);
          }
          return;
        }

        const rollbackBtn = target.closest("[data-rollback-rev]");
        if (rollbackBtn) {
          const targetRev = Number(rollbackBtn.dataset.rollbackRev);
          const ok = await confirmSubDialog({
            title: `切回 修订 #${targetRev}`,
            description: `将「当前生效」指针切回 修订 #${targetRev} 并同步当前工作内容。不会新增假版本号，原有后续修订枝梢会完整保留在演化树中，随时可再切回。`,
            confirmLabel: "确认切回此版",
            iconName: "castle",
          });
          if (!ok) return;
          try {
            const rolled = await withSyncWrite(() => apiRequest("expansion/draft/rollback", {
              body: {
                id: state.pack.id,
                expectedRevision: state.pack.revision,
                targetRevision: targetRev,
              },
            }));
            state.pack = normalizePackState("draft", rolled);
            state.versionsData = null;
            state.versionSnapshotCache.clear();
            state.selectedVersionRev = targetRev;
            state.diffResult = null;
            syncShellChrome();
            notifyChanged();
            await loadVersionsData();
            renderCurrentTab();
            setBannerStatus(`已将当前生效指针切回 修订 #${targetRev}，后续枝梢完整保留。`, "green");
          } catch (err) {
            setBannerStatus(pretty(err.message), "red");
          }
        }
      }, { signal });
    }

    function buildShellSpec() {
      const targetUrl = buildExpansionUrl(state.kind, state.id, state.activeTab, state.selectedUid);
      return {
        kind: "expansion",
        kindLabel: "扩展",
        icon: "castle",
        objectKey: `expansion:${state.kind}:${state.id}`,
        lastChangeSummary: state.pack?.lastChangeSummary || null,
        title: state.pack?.name || "正在载入扩展包…",
        subtitle: buildHeaderSubtitle(),
        version: state.pack?.isDraft ? `修订 #${state.pack.revision}` : (state.pack?.originLabel || ""),
        url: targetUrl,
        fullUrl: targetUrl,
        activeTab: state.activeTab,
        tabs: buildTabsDef(),
        healthPill: buildHealthPillSpec(),
        overflowItems: () => buildOverflowItems(),
        isDirty: () => Boolean(state.editingEntryUid !== null || state.editingOverview),
        onTabChange(tabId, ctx) {
          state.shellCtx = ctx;
          state.activeTab = tabId;
          state.bodyEl = ctx.bodyHost;
          renderCurrentTab();
        },
        render(bodyEl, ctx) {
          state.shellCtx = ctx;
          state.bodyEl = bodyEl;
          bindDelegatedClicks(bodyEl, ctx.signal);
          renderCurrentTab();
          if (state.loading) {
            loadPackData().then(() => {
              if (ctx.signal?.aborted) return;
              syncShellChrome();
              renderCurrentTab();
            });
          }
        },
        async onRefresh(ctx) {
          if (state.editingEntryUid !== null || state.editingOverview) return false;
          state.shellCtx = ctx;
          state.bodyEl = ctx.bodyHost;
          await loadPackData({ preserveSelection: true });
          if (ctx.signal?.aborted) return false;
          syncShellChrome();
          renderCurrentTab();
          return true;
        },
      };
    }

    return { state, buildShellSpec, loadPackData, syncShellChrome, locateEntry };
  }

  /* -------------------------------------------------------------------
     公共入口：openExpansionInSheet / mountExpansionInFocusFrame
     ------------------------------------------------------------------- */
  function openExpansionInSheet({ kind = "draft", id = "", packId = "", tab = "entries", uid = null } = {}, opts = {}) {
    const resolvedKind = kind === "installed" || (!id && packId) ? "installed" : "draft";
    const resolvedId = resolvedKind === "installed" ? String(packId || id) : String(id || packId);
    if (!resolvedId) return null;

    if (window.CodexFocusFrame?.isFocusMode?.()) {
      return mountExpansionInFocusFrame({ kind: resolvedKind, id: resolvedId, packId: resolvedId, tab, uid }, opts);
    }

    const ctrl = createExpansionController({
      initialKind: resolvedKind,
      initialId: resolvedId,
      initialTab: tab || "entries",
      initialUid: uid,
      focusMode: false,
      onChanged: opts.onChanged,
    });

    const spec = ctrl.buildShellSpec();
    if (opts.push && window.CodexSheet?.isOpen?.()) {
      return window.CodexSheet.push(spec, opts);
    }
    return window.CodexSheet?.open?.(spec, opts) || null;
  }

  function mountExpansionInFocusFrame({ kind = "draft", id = "", packId = "", tab = "entries", uid = null } = {}, opts = {}) {
    const resolvedKind = kind === "installed" || (!id && packId) ? "installed" : "draft";
    const resolvedId = resolvedKind === "installed" ? String(packId || id) : String(id || packId);
    if (!resolvedId) return null;

    const ctrl = createExpansionController({
      initialKind: resolvedKind,
      initialId: resolvedId,
      initialTab: tab || "entries",
      initialUid: uid,
      focusMode: true,
      onChanged: opts.onChanged,
    });

    const spec = ctrl.buildShellSpec();
    let syncStop = null;
    const prevUnmount = spec.onUnmount;
    spec.onUnmount = () => {
      syncStop?.stop?.();
      syncStop = null;
      prevUnmount?.();
    };
    const mounted = window.CodexFocusFrame?.mount?.(spec, opts) || null;
    if (mounted && window.StudioSync?.watch) {
      syncStop = window.StudioSync.watch({
        scopes: ["expansions", "dossiers", "preferences"],
        id: resolvedKind === "draft" ? resolvedId : undefined,
        isDirty: () => Boolean(ctrl.state.editingEntryUid !== null || ctrl.state.editingOverview),
        async onRefresh(sync) {
          if (sync && !sync.canCommit()) return false;
          const prevRev = ctrl.state.pack?.revision;
          await ctrl.loadPackData({ preserveSelection: true });
          const nextSummary = ctrl.state.pack?.lastChangeSummary || null;
          if (ctrl.state.pack?.revision !== prevRev && nextSummary) {
            window.CodexFocusFrame?.refreshCurrent?.({
              title: ctrl.state.pack?.name,
              version: ctrl.state.pack?.isDraft ? `修订 #${ctrl.state.pack.revision}` : (ctrl.state.pack?.originLabel || ""),
              justUpdated: Boolean(nextSummary?.summary),
              lastChangeSummary: nextSummary,
            });
            return true;
          }
          ctrl.syncShellChrome();
          if (ctrl.state.shellCtx?.bodyHost) {
            spec.onRefresh?.(ctrl.state.shellCtx);
          }
          return true;
        },
      });
    }
    return mounted;
  }

  window.ExpansionSheet = Object.freeze({
    openExpansionInSheet,
    mountExpansionInFocusFrame,
    createNewDraftModal,
    buildHealthSummary,
    parseDirectiveTargets,
    normalizePackState,
    estimateTokens,
    PACK_TYPES,
    ORIGIN_LABELS,
  });
})();
