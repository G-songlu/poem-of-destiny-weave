/* 独立全宽「双角对比」（/?view=build&compare=1&left=...&right=...） */
(() => {
  "use strict";

  const ATTR_ORDER = ["力量", "敏捷", "体质", "智力", "精神"];
  const RESOURCE_SPECS = [
    { key: "HP", label: "生命", tone: "hp" },
    { key: "MP", label: "魔力", tone: "mp" },
    { key: "SP", label: "体力", tone: "sp" },
  ];
  const DEFAULT_TAG_ORDER = ["伤害", "控制", "防护", "增益", "减益", "治疗", "功能", "持续", "连击/多段", "召唤"];
  const TAG_TONES = {
    伤害: "red",
    控制: "violet",
    防护: "blue",
    增益: "amber",
    减益: "plum",
    治疗: "teal",
    功能: "slate",
    持续: "sand",
    "连击/多段": "orange",
    召唤: "green",
  };
  const TIER_NAMES = ["普通", "中坚", "精英", "史诗", "传说", "神话", "神祇"];
  const GROUP_ORDER = [
    { id: "original", label: "我的原创" },
    { id: "editing", label: "编辑中角色" },
    { id: "dlc", label: "酒馆现装角色" },
  ];
  const NUMBER_FMT = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });


  function escHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, ch => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[ch]);
  }

  function svgIcon(ctx, name, size = 16) {
    return StudioIcons.icon(name === "clear" ? "close" : name, size);
  }

  function searchable(value) {
    return String(value ?? "").normalize("NFKC").toLocaleLowerCase("zh-CN");
  }

  function cleanStr(value) {
    return typeof value === "string" || Number.isFinite(value) ? String(value).trim() : "";
  }

  function finiteNumber(value) {
    if (value == null || value === "" || typeof value === "boolean") return null;
    if (typeof value === "number") return Number.isFinite(value) ? value : null;
    const text = String(value).replace(/[,，\s]/g, "").trim();
    if (!text) return null;
    const match = /^-?\d+(?:\.\d+)?/.exec(text);
    if (!match) return null;
    const parsed = Number(match[0]);
    return Number.isFinite(parsed) ? parsed : null;
  }

  function formatNumber(value) {
    return Number.isFinite(value) ? NUMBER_FMT.format(value) : "—";
  }

  function encodeRef(input) {
    if (!input) return "";
    if (typeof input === "string") {
      const trimmed = input.trim();
      if (trimmed.startsWith("tavern:") || trimmed.startsWith("dossier:")) return trimmed;
      return "";
    }
    if (typeof input !== "object") return "";
    if (input.kind === "tavern" || input.sourceRef) {
      const ref = cleanStr(input.sourceRef || input.id);
      return ref ? `tavern:${ref}` : "";
    }
    if (input.kind === "dossier" || input.dossierId) {
      const id = cleanStr(input.dossierId || input.id);
      const branch = cleanStr(input.branchId) || "main";
      return id ? `dossier:${id}:${branch}` : "";
    }
    return "";
  }

  function decodeRef(key) {
    const raw = cleanStr(key);
    if (!raw) return null;
    if (raw.startsWith("tavern:")) {
      const sourceRef = raw.slice("tavern:".length).trim();
      return sourceRef ? { sourceRef } : null;
    }
    if (raw.startsWith("dossier:")) {
      const rest = raw.slice("dossier:".length).trim();
      if (!rest) return null;
      const sep = rest.indexOf(":");
      if (sep > 0) {
        const dossierId = rest.slice(0, sep).trim();
        const branchId = rest.slice(sep + 1).trim() || "main";
        return dossierId ? { dossierId, branchId } : null;
      }
      return { dossierId: rest, branchId: "main" };
    }
    return null;
  }

  function buildHref({ left, right } = {}) {
    const params = new URLSearchParams({ view: "build", compare: "1" });
    const leftKey = encodeRef(left);
    const rightKey = encodeRef(right);
    if (leftKey) params.set("left", leftKey);
    if (rightKey) params.set("right", rightKey);
    return `/?${params.toString()}`;
  }

  function cleanDisplayName(row) {
    if (!row) return "未命名角色";
    if (row.displayName) return cleanStr(row.displayName);
    const dir = window.MingdingCharacterDirectory;
    if (row.kind !== "dossier" && typeof dir?.cleanCharacterName === "function") {
      const cleaned = dir.cleanCharacterName(row);
      if (cleaned) return cleaned;
    }
    return cleanStr(row.name || row.title) || "未命名角色";
  }

  function isOriginalRow(row) {
    const dir = window.MingdingCharacterDirectory;
    if (typeof dir?.original === "function") return Boolean(dir.original(row));
    return row?.originKind === "local" || row?.ownership === "original";
  }

  function normalizeTier(value) {
    const num = Number(value);
    return Number.isInteger(num) && num >= 1 && num <= 7 ? num : null;
  }

  function tierFullText(tier) {
    const n = normalizeTier(tier);
    return n ? `第 ${n} 层级 · ${TIER_NAMES[n - 1]}` : "";
  }

  function tierShortText(tier) {
    const n = normalizeTier(tier);
    return n ? `第 ${n} 阶 · ${TIER_NAMES[n - 1]}` : "";
  }

  function formatLevel(level) {
    const raw = cleanStr(level);
    if (!raw) return "";
    return /^lv\.?\s*/i.test(raw) ? raw.replace(/^lv\.?\s*/i, "Lv.") : `Lv.${raw}`;
  }

  function firstLetter(name) {
    return Array.from(cleanStr(name)).find(ch => /[\p{L}\p{N}]/u.test(ch))?.toUpperCase() || "✦";
  }

  function resolveContext(passed) {
    const fallback = window.StudioExtensions?.getContext?.() || {};
    const merged = { ...fallback, ...(passed || {}) };
    if (typeof merged.request !== "function") {
      merged.request = async (endpoint, { params, body, signal, method = "POST" } = {}) => {
        const qs = params ? `?${new URLSearchParams(Object.entries(params).filter(([, v]) => v != null)).toString()}` : "";
        const res = await fetch(`/api/studio/${endpoint}${qs}`, body ? {
          method,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
          signal,
        } : { cache: "no-store", signal });
        const payload = await res.json();
        if (!res.ok) throw new Error(payload?.error || "命定织谱暂时无法响应。");
        return payload;
      };
    }
    if (!merged.route) merged.route = new URLSearchParams(location.search);
    if (typeof merged.esc !== "function") merged.esc = escHtml;
    return merged;
  }

  function buildCandidates(items) {
    const seen = new Set();
    const list = [];
    for (const item of Array.isArray(items) ? items : []) {
      if (!item || (item.kind !== "dossier" && item.kind !== "tavern")) continue;
      const key = encodeRef(item);
      const ref = decodeRef(key);
      if (!key || !ref || seen.has(key)) continue;
      seen.add(key);

      const original = item.kind === "tavern" && isOriginalRow(item);
      const group = item.kind === "dossier" ? "editing" : original ? "original" : "dlc";
      const displayName = cleanDisplayName(item);
      const rawName = cleanStr(item.title || item.name) || displayName;
      const lifeTier = normalizeTier(item.lifeTier);
      const sourceMeta = item.kind === "dossier"
        ? (cleanStr(item.branch) && cleanStr(item.branch) !== "主线" ? `编辑中 · ${cleanStr(item.branch)}` : "编辑中角色")
        : original
          ? (cleanStr(item.author) ? `原创 · ${cleanStr(item.author)}` : "我的原创")
          : (cleanStr(item.sourceName || item.sourceLabel || item.author) || "酒馆现装角色");
      const skillCount = Number.isFinite(Number(item.skillCount)) ? Number(item.skillCount) : null;
      const searchText = searchable([
        displayName, rawName, item.author, item.sourceName, item.sourceLabel, item.branch,
        sourceMeta, tierFullText(lifeTier), tierShortText(lifeTier),
        group === "original" ? "我的原创 原创" : group === "editing" ? "编辑中 草稿" : "酒馆现装角色",
        ...(Array.isArray(item.keywords) ? item.keywords : []),
      ].filter(Boolean).join(" "));

      list.push({
        key,
        ref,
        kind: item.kind,
        group,
        isOriginal: original,
        displayName,
        rawName,
        lifeTier,
        sourceMeta,
        skillCount,
        portraitKey: cleanStr(item.portraitKey),
        portraitUrl: cleanStr(item.portraitUrl),
        searchText,
      });
    }

    const groupRank = { original: 0, editing: 1, dlc: 2 };
    list.sort((a, b) =>
      groupRank[a.group] - groupRank[b.group] ||
      a.displayName.localeCompare(b.displayName, "zh-CN")
    );
    return list;
  }

  function pickInitialPair(candidates, routeLeft, routeRight) {
    const validLeft = decodeRef(routeLeft) ? cleanStr(routeLeft) : "";
    const validRight = decodeRef(routeRight) ? cleanStr(routeRight) : "";
    const groupRank = { original: 0, editing: 1, dlc: 2 };
    const preferred = [...candidates].sort((a, b) =>
      groupRank[a.group] - groupRank[b.group] ||
      Number((b.skillCount ?? 1) > 0) - Number((a.skillCount ?? 1) > 0) ||
      a.displayName.localeCompare(b.displayName, "zh-CN")
    );
    const fallbackKeys = preferred.map(c => c.key);

    let leftKey = validLeft || fallbackKeys[0] || "";
    if (!validLeft && validRight && leftKey === validRight) {
      leftKey = fallbackKeys.find(k => k !== validRight) || leftKey;
    }

    let rightKey = validRight || fallbackKeys.find(k => k !== leftKey) || fallbackKeys[0] || "";
    return { leftKey, rightKey };
  }

  /* ---------- 容错规范化后端双角镜像数据 ---------- */

  function inferFilterTagsFromSkill(skill, tagOrder) {
    if (Array.isArray(skill?.filterTags) && skill.filterTags.length) {
      return [...new Set(skill.filterTags.map(cleanStr).filter(Boolean))];
    }
    const rawTags = []
      .concat(Array.isArray(skill?.tags) ? skill.tags : [])
      .concat(Array.isArray(skill?.tagsList) ? skill.tagsList : [])
      .map(cleanStr)
      .filter(Boolean);
    const joined = rawTags.join(" ");
    const hit = new Set();
    const order = Array.isArray(tagOrder) && tagOrder.length ? tagOrder : DEFAULT_TAG_ORDER;
    for (const tag of order) {
      if (rawTags.includes(tag)) hit.add(tag);
    }
    if (/强控|弱控|控制|眩晕|定身|禁锢|沉默|缴械|击退|压制/.test(joined)) hit.add("控制");
    if (/伤害|物理|能量|精神伤害|真实/.test(joined)) hit.add("伤害");
    if (/防护|护盾|减伤|格挡|反伤|免伤/.test(joined)) hit.add("防护");
    if (/治疗|回复|恢复|续航/.test(joined)) hit.add("治疗");
    if (/增益|强化|加速|充能/.test(joined)) hit.add("增益");
    if (/减益|削弱|易伤|破甲|虚弱|减速/.test(joined)) hit.add("减益");
    if (/持续|引导|领域|光环|每回合/.test(joined)) hit.add("持续");
    if (/连击|多段|追击|多次/.test(joined)) hit.add("连击/多段");
    if (/召唤|分身|傀儡|造物/.test(joined)) hit.add("召唤");
    if (/位移|传送|功能|驱散|净化|侦测|隐匿/.test(joined)) hit.add("功能");
    return [...hit];
  }

  function isPassiveSkill(skill) {
    const words = [cleanStr(skill?.type), cleanStr(skill?.kind), ...(Array.isArray(skill?.tags) ? skill.tags.map(cleanStr) : [])];
    return words.some(word => /^(?:被[动動]|passive\b)/i.test(word));
  }

  function extractAttrsFromObj(raw) {
    const out = {};
    let hasAny = false;
    const source = raw && typeof raw === "object" ? raw : {};
    for (const key of ATTR_ORDER) {
      const val = finiteNumber(source[key]);
      out[key] = val;
      if (val != null) hasAny = true;
    }
    return { values: out, hasAny };
  }

  function extractResourcesFromObj(raw) {
    const out = {};
    let hasAny = false;
    const source = raw && typeof raw === "object" ? raw : {};
    for (const spec of RESOURCE_SPECS) {
      const candidate = source[spec.key] ?? source[spec.key.toLowerCase()] ?? source[spec.label];
      const val = typeof candidate === "object" && candidate !== null
        ? finiteNumber(candidate.max ?? candidate.current ?? candidate.value)
        : finiteNumber(candidate);
      out[spec.key] = val;
      if (val != null) hasAny = true;
    }
    return { values: out, hasAny };
  }

  function normalizeMirrorSide(sideRaw, fallbackNode, fallbackPlan, candidate, tagOrder) {
    const side = sideRaw && typeof sideRaw === "object" ? sideRaw : {};
    const node = side.node || fallbackNode || {};
    const idRaw = side.identity && typeof side.identity === "object" ? side.identity : {};
    const kind = cleanStr(idRaw.kind || node.kind || candidate?.kind);
    const sourceRef = cleanStr(idRaw.sourceRef || node.sourceRef || candidate?.ref?.sourceRef);
    const dossierId = cleanStr(idRaw.dossierId || node.dossierId || candidate?.ref?.dossierId);
    const branchId = cleanStr(idRaw.branchId || node.branchId || candidate?.ref?.branchId) || "main";
    const name = cleanStr(idRaw.name || node.name || candidate?.rawName) || "未命名角色";
    const displayName = cleanDisplayName({
      ...idRaw,
      kind,
      name,
      sourceRef,
      author: idRaw.author,
      sourceLabel: idRaw.sourceLabel,
      sourceName: idRaw.sourceName,
    });
    const detailHref = cleanStr(idRaw.detailHref) || (
      dossierId
        ? `/?${new URLSearchParams({ dossier: dossierId, ...(branchId && branchId !== "main" ? { branch: branchId } : {}) }).toString()}`
        : sourceRef
          ? `/?${new URLSearchParams({ sourceRef, panelFrom: "entry" }).toString()}`
          : ""
    );

    const identity = {
      name,
      displayName,
      kind,
      sourceRef,
      dossierId,
      branchId,
      sourceLabel: cleanStr(idRaw.sourceLabel || candidate?.sourceMeta),
      statusLabel: cleanStr(idRaw.statusLabel || (kind === "dossier" ? "编辑中" : "酒馆现装")),
      lifeTier: normalizeTier(idRaw.lifeTier ?? node.lifeTier ?? candidate?.lifeTier),
      level: cleanStr(idRaw.level),
      race: cleanStr(idRaw.race),
      role: cleanStr(idRaw.role),
      portraitKey: cleanStr(idRaw.portraitKey || candidate?.portraitKey),
      portraitUrl: cleanStr(idRaw.portraitUrl || candidate?.portraitUrl),
      detailHref,
    };

    const planAttrs = fallbackPlan?.attributes || fallbackPlan?.stats || {};
    const attrsRes = extractAttrsFromObj(side.attributes || planAttrs);
    const hasStaticAttributes = typeof side.hasStaticAttributes === "boolean"
      ? (side.hasStaticAttributes && attrsRes.hasAny)
      : attrsRes.hasAny;

    const planResources = fallbackPlan?.resources || {};
    const resRes = extractResourcesFromObj(side.resources || planResources);
    const hasStaticResources = typeof side.hasStaticResources === "boolean"
      ? (side.hasStaticResources && resRes.hasAny)
      : resRes.hasAny;

    let activeSkills = Array.isArray(side.activeSkills) ? side.activeSkills : null;
    let passiveSkills = Array.isArray(side.passiveSkills) ? side.passiveSkills : null;
    if (!activeSkills || !passiveSkills) {
      const planSkills = Array.isArray(fallbackPlan?.skills) ? fallbackPlan.skills : [];
      activeSkills = activeSkills || planSkills.filter(s => !isPassiveSkill(s));
      passiveSkills = passiveSkills || planSkills.filter(s => isPassiveSkill(s));
    }
    activeSkills = activeSkills.map((s, idx) => ({
      ...s,
      _filterTags: inferFilterTagsFromSkill(s, tagOrder),
      _pickKey: `active:${idx}`,
      _skillRole: "主动",
    }));
    passiveSkills = passiveSkills.map((s, idx) => ({
      ...s,
      _filterTags: inferFilterTagsFromSkill(s, tagOrder),
      _pickKey: `passive:${idx}`,
      _skillRole: "被动",
    }));

    const equipments = Array.isArray(side.equipments) ? side.equipments
      : (Array.isArray(fallbackPlan?.equipment) ? fallbackPlan.equipment : []);
    const items = Array.isArray(side.items) ? side.items
      : (Array.isArray(fallbackPlan?.items) ? fallbackPlan.items : []);
    const assets = Array.isArray(side.assets) ? side.assets
      : (Array.isArray(fallbackPlan?.assets) ? fallbackPlan.assets : []);
    const ascensions = Array.isArray(side.ascensions) ? side.ascensions
      : (Array.isArray(fallbackPlan?.ascensions) ? fallbackPlan.ascensions : []);
    const rawStatuses = Array.isArray(side.statuses) ? side.statuses
      : (Array.isArray(fallbackPlan?.statuses) ? fallbackPlan.statuses : []);
    const statuses = rawStatuses
      .map(item => (typeof item === "string" ? { name: cleanStr(item) } : item))
      .filter(item => item && typeof item === "object" && cleanStr(item.name));
    const battleStyle = cleanStr(side.battleStyle ?? fallbackPlan?.battleStyle);

    const tagCounts = {};
    if (side.tagCounts && typeof side.tagCounts === "object") {
      for (const [k, v] of Object.entries(side.tagCounts)) {
        const n = finiteNumber(v);
        if (n != null && n > 0) tagCounts[k] = n;
      }
    } else {
      for (const skill of [...activeSkills, ...passiveSkills]) {
        for (const tag of skill._filterTags) {
          tagCounts[tag] = (tagCounts[tag] || 0) + 1;
        }
      }
    }

    const compRaw = side.compliance && typeof side.compliance === "object" ? side.compliance : {};
    const green = Math.max(0, finiteNumber(compRaw.green) ?? 0);
    const yellow = Math.max(0, finiteNumber(compRaw.yellow) ?? 0);
    const red = Math.max(0, finiteNumber(compRaw.red) ?? 0);
    const exempted = Math.max(0, finiteNumber(compRaw.exempted) ?? 0);
    const total = Math.max(green + yellow + red + exempted, finiteNumber(compRaw.total) ?? 0);
    const level = cleanStr(compRaw.level) || (red > 0 ? "red" : yellow > 0 ? "yellow" : exempted > 0 && green === 0 ? "exempted" : total > 0 ? "green" : "");
    const planForms = Array.isArray(fallbackPlan?.forms) ? fallbackPlan.forms : (Array.isArray(side.forms) ? side.forms : []);

    return {
      node,
      identity,
      condensedTargetKey:side.condensedTargetKey,
      attributes: attrsRes.values,
      hasStaticAttributes,
      resources: resRes.values,
      hasStaticResources,
      compliance: { green, yellow, red, exempted, total, level },
      forms: planForms,
      tagCounts,
      availableTags: Array.isArray(side.availableTags) && side.availableTags.length
        ? side.availableTags.map(cleanStr).filter(Boolean)
        : Object.keys(tagCounts),
      activeSkills,
      passiveSkills,
      equipments,
      items,
      assets,
      ascensions,
      statuses,
      battleStyle,
    };
  }

  function normalizeComparePayload(payload, leftCandidate, rightCandidate) {
    const mirror = payload?.mirror && typeof payload.mirror === "object" ? payload.mirror : {};
    const plans = Array.isArray(payload?.board?.value?.plans) ? payload.board.value.plans : [];
    const baseTagOrder = Array.isArray(mirror.tagOrder) && mirror.tagOrder.length
      ? mirror.tagOrder.map(cleanStr).filter(Boolean)
      : [...DEFAULT_TAG_ORDER];

    const left = normalizeMirrorSide(mirror.left, payload?.left, plans[0], leftCandidate, baseTagOrder);
    const right = normalizeMirrorSide(mirror.right, payload?.right, plans[1], rightCandidate, baseTagOrder);

    const extraTags = [
      ...Object.keys(left.tagCounts),
      ...Object.keys(right.tagCounts),
      ...left.availableTags,
      ...right.availableTags,
    ].filter(tag => tag && !baseTagOrder.includes(tag));

    const tagOrder = [...baseTagOrder, ...new Set(extraTags)];
    return { tagOrder, left, right };
  }

  /* ---------- 局部视觉渲染函数 ---------- */

  function renderPortraitSlot(identity, sideKey) {
    const letter = firstLetter(identity.displayName);
    const hasKey = /^[a-f0-9]{64}$/.test(identity.portraitKey || "");
    const hasUrl = Boolean(identity.portraitUrl);
    const imgMarkup = (hasKey || hasUrl)
      ? `<img alt="${escHtml(identity.displayName)}立绘" decoding="async" data-bc-portrait-key="${escHtml(hasKey ? identity.portraitKey : "")}" data-bc-portrait-url="${escHtml(identity.portraitUrl || "")}">`
      : "";
    return `<div class="bc-portrait" data-side="${sideKey}"${identity.lifeTier ? ` data-life-tier="${identity.lifeTier}"` : ""}>
      <div class="bc-portrait-fallback" aria-hidden="true">
        <svg class="bc-portrait-crest" viewBox="0 0 80 80" fill="none" aria-hidden="true">
          <circle cx="40" cy="40" r="32" opacity=".32"/>
          <circle cx="40" cy="40" r="24" stroke-dasharray="2 4" opacity=".55"/>
          <path d="M40 12v8m0 40v8M12 40h8m40 0h8" opacity=".4"/>
        </svg>
        <span class="bc-portrait-initial">${escHtml(letter)}</span>
      </div>
      ${imgMarkup}
    </div>`;
  }

  function bindPortraitImages(root) {
    if (!root) return;
    for (const img of root.querySelectorAll("img[data-bc-portrait-key], img[data-bc-portrait-url]")) {
      const key = img.dataset.bcPortraitKey || "";
      const originalUrl = img.dataset.bcPortraitUrl || "";
      const frame = img.parentElement;
      const onLoaded = () => {
        if (frame) frame.dataset.loaded = "true";
      };
      const onFailed = () => {
        img.remove();
        if (frame) delete frame.dataset.loaded;
      };
      img.addEventListener("load", onLoaded, { once: true });
      const primaryUrl = key ? `/api/studio/portrait?key=${encodeURIComponent(key)}&variant=card` : originalUrl;
      if (!primaryUrl) {
        onFailed();
        continue;
      }
      if (typeof window.StudioReader?.loadPortraitImage === "function") {
        window.StudioReader.loadPortraitImage(img, primaryUrl, key ? originalUrl : "", onFailed);
      } else {
        img.referrerPolicy = "no-referrer";
        img.addEventListener("error", () => {
          if (key && originalUrl && img.src !== originalUrl) {
            img.src = originalUrl;
          } else {
            onFailed();
          }
        });
        img.src = primaryUrl;
      }
    }
  }

  function renderIdentityCard(side, sideKey, ctx) {
    const id = side.identity;
    const comp = side.compliance;
    const tierText = tierFullText(id.lifeTier);
    const levelText = formatLevel(id.level);
    const metaParts = [...new Set([id.race, id.role, id.sourceLabel].filter(v => v && v !== id.statusLabel))];
    const nameHtml = id.detailHref
      ? `<a class="bc-card-name" href="${escHtml(id.detailHref)}" title="打开角色详情页"><span>${escHtml(id.displayName)}</span><span class="bc-card-link-icon">${svgIcon(ctx, "external", 14)}</span></a>`
      : `<span class="bc-card-name bc-card-name--static">${escHtml(id.displayName)}</span>`;

    const complianceHtml = comp.total > 0
      ? `<div class="bc-compliance-row" aria-label="协议审阅概况">
          <span class="bc-lamp" data-lamp="green"><i></i><strong>${comp.green}</strong> 通过</span>
          <span class="bc-lamp" data-lamp="yellow"${comp.yellow === 0 ? ' data-zero="true"' : ""}><i></i><strong>${comp.yellow}</strong> 提醒</span>
          <span class="bc-lamp" data-lamp="red"${comp.red === 0 ? ' data-zero="true"' : ""}><i></i><strong>${comp.red}</strong> 越界</span>
          ${comp.exempted > 0 ? `<span class="bc-lamp" data-lamp="exempted"><i></i><strong>${comp.exempted}</strong> 豁免</span>` : ""}
        </div>`
      : '<div class="bc-compliance-row"><span class="bc-lamp bc-lamp--quiet">暂未检出审阅条目</span></div>';

    return `<article class="bc-identity-card" data-side="${sideKey}"${id.lifeTier ? ` data-life-tier="${id.lifeTier}"` : ""}>
      <div class="bc-portrait-pane" data-side="${sideKey}">
        ${renderPortraitSlot(id, sideKey)}
      </div>
      <div class="bc-identity-body">
        <div class="bc-identity-kicker">
          <span class="bc-side-tag" data-side="${sideKey}">${sideKey === "left" ? "左侧角色" : "右侧角色"}</span>
          ${id.statusLabel ? `<span class="bc-status-chip">${escHtml(id.statusLabel)}</span>` : ""}
        </div>
        <h2 class="bc-identity-heading">${nameHtml}</h2>
        <div class="bc-tier-row">
          ${tierText ? `<span class="bc-tier-badge" data-life-tier="${id.lifeTier}"><i></i>${escHtml(tierText)}</span>` : '<span class="bc-tier-badge bc-tier-badge--muted">层级未记载</span>'}
          ${levelText ? `<span class="bc-level-badge">${escHtml(levelText)}</span>` : ""}
        </div>
        ${metaParts.length ? `<p class="bc-identity-meta">${escHtml(metaParts.join(" · "))}</p>` : ""}
        ${complianceHtml}
      </div>
    </article>`;
  }

  function renderAttrIcon(label) {
    const iconEl = window.MingdingBuild?.attributeIcon?.(label);
    return iconEl ? iconEl.outerHTML : "";
  }

  function renderButterflySection(left, right) {
    const bothMissing = !left.hasStaticAttributes && !right.hasStaticAttributes;
    const allVals = [];
    for (const key of ATTR_ORDER) {
      if (left.hasStaticAttributes && left.attributes[key] != null) allVals.push(left.attributes[key]);
      if (right.hasStaticAttributes && right.attributes[key] != null) allVals.push(right.attributes[key]);
    }
    const maxScale = Math.max(10, ...allVals);

    const legend = `<div class="bc-panel-legend" aria-hidden="true">
      <span class="bc-legend-item" data-side="left"><i></i>${escHtml(left.identity.displayName)}</span>
      <span class="bc-legend-item" data-side="right"><i></i>${escHtml(right.identity.displayName)}</span>
    </div>`;

    if (bothMissing) {
      return `<section class="bc-panel bc-butterfly-panel" aria-labelledby="bc-attr-heading">
        <header class="bc-panel-head">
          <div>
            <h3 id="bc-attr-heading">五维属性对照</h3>
            <p class="bc-panel-sub">力量 · 敏捷 · 体质 · 智力 · 精神</p>
          </div>
          ${legend}
        </header>
        <div class="bc-honest-empty">两位角色当前均未写静态五维面板。</div>
      </section>`;
    }

    const leftSum = left.hasStaticAttributes
      ? ATTR_ORDER.reduce((sum, key) => sum + (left.attributes[key] ?? 0), 0)
      : null;
    const rightSum = right.hasStaticAttributes
      ? ATTR_ORDER.reduce((sum, key) => sum + (right.attributes[key] ?? 0), 0)
      : null;

    const rowsHtml = ATTR_ORDER.map(attr => {
      const lv = left.hasStaticAttributes ? left.attributes[attr] : null;
      const rv = right.hasStaticAttributes ? right.attributes[attr] : null;
      const comparable = lv != null && rv != null;
      const leftWins = comparable && lv > rv;
      const rightWins = comparable && rv > lv;
      const lPct = lv != null ? Math.max(4, Math.min(100, (lv / maxScale) * 100)) : 0;
      const rPct = rv != null ? Math.max(4, Math.min(100, (rv / maxScale) * 100)) : 0;

      const leftCell = left.hasStaticAttributes
        ? `<div class="bc-bf-wing bc-bf-wing--left"${leftWins ? ' data-lead="true"' : ""}>
            <span class="bc-bf-val">${leftWins ? '<span class="bc-lead-star" title="该项领先" aria-label="领先">✦</span>' : ""}<strong>${formatNumber(lv)}</strong></span>
            <div class="bc-bf-track bc-bf-track--left" aria-hidden="true">
              <span class="bc-bf-fill" data-side="left" style="--bar-pct:${lPct.toFixed(1)}%"></span>
            </div>
          </div>`
        : '<div class="bc-bf-wing bc-bf-wing--left bc-bf-missing"><span>未写静态面板</span></div>';

      const rightCell = right.hasStaticAttributes
        ? `<div class="bc-bf-wing bc-bf-wing--right"${rightWins ? ' data-lead="true"' : ""}>
            <div class="bc-bf-track bc-bf-track--right" aria-hidden="true">
              <span class="bc-bf-fill" data-side="right" style="--bar-pct:${rPct.toFixed(1)}%"></span>
            </div>
            <span class="bc-bf-val"><strong>${formatNumber(rv)}</strong>${rightWins ? '<span class="bc-lead-star" title="该项领先" aria-label="领先">✦</span>' : ""}</span>
          </div>`
        : '<div class="bc-bf-wing bc-bf-wing--right bc-bf-missing"><span>未写静态面板</span></div>';

      return `<div class="bc-bf-row">
        ${leftCell}
        <div class="bc-bf-axis">${renderAttrIcon(attr)}<span>${escHtml(attr)}</span></div>
        ${rightCell}
      </div>`;
    }).join("");

    const totalRow = (leftSum != null || rightSum != null)
      ? `<div class="bc-bf-summary">
          <div class="bc-bf-sum-side bc-bf-sum-side--left"${leftSum != null && rightSum != null && leftSum > rightSum ? ' data-lead="true"' : ""}>
            <span>${leftSum != null ? `五维合计 <strong>${formatNumber(leftSum)}</strong>` : "未写静态面板"}</span>
          </div>
          <div class="bc-bf-sum-mid">底盘总点</div>
          <div class="bc-bf-sum-side bc-bf-sum-side--right"${leftSum != null && rightSum != null && rightSum > leftSum ? ' data-lead="true"' : ""}>
            <span>${rightSum != null ? `<strong>${formatNumber(rightSum)}</strong> 五维合计` : "未写静态面板"}</span>
          </div>
        </div>`
      : "";

    return `<section class="bc-panel bc-butterfly-panel" aria-labelledby="bc-attr-heading">
      <header class="bc-panel-head">
        <div>
          <h3 id="bc-attr-heading">五维属性对照</h3>
          <p class="bc-panel-sub">双侧同标尺延展，高出项以星芒标记</p>
        </div>
        ${legend}
      </header>
      <div class="bc-bf-rows">${rowsHtml}</div>
      ${totalRow}
    </section>`;
  }

  function renderResourcesSection(left, right) {
    const bothMissing = !left.hasStaticResources && !right.hasStaticResources;
    if (bothMissing) {
      return `<section class="bc-panel bc-resources-panel" aria-labelledby="bc-res-heading">
        <header class="bc-panel-head">
          <div>
            <h3 id="bc-res-heading">资源上限对照</h3>
            <p class="bc-panel-sub">生命 HP · 魔力 MP · 体力 SP</p>
          </div>
        </header>
        <div class="bc-honest-empty">两位角色当前均未写静态资源上限。</div>
      </section>`;
    }

    const rowsHtml = RESOURCE_SPECS.map(spec => {
      const lv = left.hasStaticResources ? left.resources[spec.key] : null;
      const rv = right.hasStaticResources ? right.resources[spec.key] : null;
      const rowMax = Math.max(1, lv ?? 0, rv ?? 0);
      const comparable = lv != null && rv != null;
      const leftWins = comparable && lv > rv;
      const rightWins = comparable && rv > lv;
      const lPct = lv != null && lv > 0 ? Math.max(5, Math.min(100, (lv / rowMax) * 100)) : 0;
      const rPct = rv != null && rv > 0 ? Math.max(5, Math.min(100, (rv / rowMax) * 100)) : 0;

      const leftHtml = !left.hasStaticResources
        ? '<div class="bc-bf-wing bc-bf-wing--left bc-bf-missing"><span>未写静态面板</span></div>'
        : lv == null
          ? '<div class="bc-bf-wing bc-bf-wing--left bc-bf-missing"><span>未记载</span></div>'
          : `<div class="bc-bf-wing bc-bf-wing--left"${leftWins ? ' data-lead="true"' : ""}>
              <span class="bc-bf-val">${leftWins ? '<span class="bc-lead-star" title="该项领先" aria-label="领先">✦</span>' : ""}<strong>${formatNumber(lv)}</strong></span>
              <div class="bc-bf-track bc-bf-track--left" aria-hidden="true">
                <span class="bc-bf-fill bc-res-fill" data-resource="${spec.tone}" data-side="left" style="--bar-pct:${lPct.toFixed(1)}%"></span>
              </div>
            </div>`;

      const rightHtml = !right.hasStaticResources
        ? '<div class="bc-bf-wing bc-bf-wing--right bc-bf-missing"><span>未写静态面板</span></div>'
        : rv == null
          ? '<div class="bc-bf-wing bc-bf-wing--right bc-bf-missing"><span>未记载</span></div>'
          : `<div class="bc-bf-wing bc-bf-wing--right"${rightWins ? ' data-lead="true"' : ""}>
              <div class="bc-bf-track bc-bf-track--right" aria-hidden="true">
                <span class="bc-bf-fill bc-res-fill" data-resource="${spec.tone}" data-side="right" style="--bar-pct:${rPct.toFixed(1)}%"></span>
              </div>
              <span class="bc-bf-val"><strong>${formatNumber(rv)}</strong>${rightWins ? '<span class="bc-lead-star" title="该项领先" aria-label="领先">✦</span>' : ""}</span>
            </div>`;

      return `<div class="bc-bf-row bc-res-row" data-resource="${spec.tone}">
        ${leftHtml}
        <div class="bc-bf-axis bc-res-axis">
          <span class="bc-res-pill" data-resource="${spec.tone}">${spec.key}</span>
          <span>${spec.label}</span>
        </div>
        ${rightHtml}
      </div>`;
    }).join("");

    return `<section class="bc-panel bc-resources-panel" aria-labelledby="bc-res-heading">
      <header class="bc-panel-head">
        <div>
          <h3 id="bc-res-heading">资源上限对照</h3>
          <p class="bc-panel-sub">各项资源独立按双方较高值定标</p>
        </div>
      </header>
      <div class="bc-bf-rows">${rowsHtml}</div>
    </section>`;
  }

  function renderTagDistributionSection(tagOrder, left, right) {
    const activeRows = tagOrder
      .map(tag => ({
        tag,
        leftCount: left.tagCounts[tag] || 0,
        rightCount: right.tagCounts[tag] || 0,
        tone: TAG_TONES[tag] || "slate",
      }))
      .filter(row => row.leftCount + row.rightCount > 0);

    if (!activeRows.length) {
      return `<section class="bc-panel bc-tags-panel" aria-labelledby="bc-tags-heading">
        <header class="bc-panel-head">
          <div>
            <h3 id="bc-tags-heading">战斗机制标签分布</h3>
            <p class="bc-panel-sub">依据当前生效战斗协议机制标签汇总</p>
          </div>
        </header>
        <div class="bc-honest-empty">两位角色暂未统计到可分类的战斗机制标签。</div>
      </section>`;
    }

    const maxCount = Math.max(1, ...activeRows.flatMap(r => [r.leftCount, r.rightCount]));
    const rowsHtml = activeRows.map(row => {
      const lPct = row.leftCount > 0 ? Math.max(8, (row.leftCount / maxCount) * 100) : 0;
      const rPct = row.rightCount > 0 ? Math.max(8, (row.rightCount / maxCount) * 100) : 0;
      const leftWins = row.leftCount > row.rightCount;
      const rightWins = row.rightCount > row.leftCount;
      return `<button type="button" class="bc-bf-row bc-tag-row" data-jump-tag="${escHtml(row.tag)}" title="点击进入技能对照，只看「${escHtml(row.tag)}」相关技能">
        <div class="bc-bf-wing bc-bf-wing--left"${leftWins ? ' data-lead="true"' : ""}>
          <span class="bc-bf-val"${row.leftCount === 0 ? ' data-zero="true"' : ""}>${leftWins ? '<span class="bc-lead-star" aria-hidden="true">✦</span>' : ""}<strong>${row.leftCount}</strong></span>
          <div class="bc-bf-track bc-bf-track--left" aria-hidden="true">
            ${row.leftCount > 0 ? `<span class="bc-bf-fill" data-side="left" style="--bar-pct:${lPct.toFixed(1)}%"></span>` : ""}
          </div>
        </div>
        <div class="bc-bf-axis bc-tag-axis" data-tag-tone="${row.tone}">
          <i></i><span>${escHtml(row.tag)}</span>
        </div>
        <div class="bc-bf-wing bc-bf-wing--right"${rightWins ? ' data-lead="true"' : ""}>
          <div class="bc-bf-track bc-bf-track--right" aria-hidden="true">
            ${row.rightCount > 0 ? `<span class="bc-bf-fill" data-side="right" style="--bar-pct:${rPct.toFixed(1)}%"></span>` : ""}
          </div>
          <span class="bc-bf-val"${row.rightCount === 0 ? ' data-zero="true"' : ""}><strong>${row.rightCount}</strong>${rightWins ? '<span class="bc-lead-star" aria-hidden="true">✦</span>' : ""}</span>
        </div>
      </button>`;
    }).join("");

    return `<section class="bc-panel bc-tags-panel" aria-labelledby="bc-tags-heading">
      <header class="bc-panel-head">
        <div>
          <h3 id="bc-tags-heading">战斗机制标签分布</h3>
          <p class="bc-panel-sub">按当前战斗协议通用标签镜像统计 · 点击任意机制行直达技能筛选</p>
        </div>
        <span class="bc-panel-meta">主动 + 被动总计 ${left.activeSkills.length + left.passiveSkills.length} / ${right.activeSkills.length + right.passiveSkills.length}</span>
      </header>
      <div class="bc-bf-rows bc-tag-rows">${rowsHtml}</div>
    </section>`;
  }

  function renderBattleStyleSection(left, right) {
    if (!left.battleStyle && !right.battleStyle) return "";
    function col(side, sideKey) {
      return `<div class="bc-dual-col bc-style-col" data-side="${sideKey}">
        <header class="bc-col-head bc-col-head--compact">
          <div class="bc-col-title">
            <i class="bc-col-dot" data-side="${sideKey}" aria-hidden="true"></i>
            <h4>${escHtml(side.identity.displayName)}</h4>
          </div>
        </header>
        <div class="bc-col-body">
          ${side.battleStyle
            ? `<p class="bc-style-copy">${escHtml(side.battleStyle)}</p>`
            : '<div class="bc-col-empty">未写战斗风格摘要</div>'}
        </div>
      </div>`;
    }
    return `<section class="bc-panel bc-style-panel" aria-labelledby="bc-style-heading">
      <header class="bc-panel-head">
        <div>
          <h3 id="bc-style-heading">战斗风格对照</h3>
          <p class="bc-panel-sub">双侧预设战斗风格与打法倾向摘要</p>
        </div>
      </header>
      <div class="bc-dual-grid">
        ${col(left, "left")}
        ${col(right, "right")}
      </div>
    </section>`;
  }

  function renderStatusesSection(left, right) {
    if (!left.statuses.length && !right.statuses.length) return "";
    function col(side, sideKey) {
      return `<div class="bc-dual-col" data-side="${sideKey}">
        <header class="bc-col-head bc-col-head--compact">
          <div class="bc-col-title">
            <i class="bc-col-dot" data-side="${sideKey}" aria-hidden="true"></i>
            <h4>${escHtml(side.identity.displayName)}</h4>
          </div>
          <span class="bc-col-count">${side.statuses.length} 项</span>
        </header>
        <div class="bc-col-body">
          ${side.statuses.length
            ? `<div class="bc-card-stack">${side.statuses.map(st => renderSkillCardSafe(st, { compact: true, headingLevel: 4, entries: side.entries, condensed: side.condensed })).join("")}</div>`
            : '<div class="bc-col-empty">暂无状态效果记载</div>'}
        </div>
      </div>`;
    }
    return `<section class="bc-panel bc-statuses-panel" aria-labelledby="bc-statuses-heading">
      <header class="bc-panel-head">
        <div>
          <h3 id="bc-statuses-heading">状态效果对照</h3>
          <p class="bc-panel-sub">双侧常驻或初始预设状态</p>
        </div>
        <span class="bc-panel-meta">${left.statuses.length} / ${right.statuses.length}</span>
      </header>
      <div class="bc-dual-grid">
        ${col(left, "left")}
        ${col(right, "right")}
      </div>
    </section>`;
  }

  function renderPanelTab(data, ctx) {
    return `<div class="bc-overview">
      <div class="bc-versus-cards">
        ${renderIdentityCard(data.left, "left", ctx)}
        <div class="bc-vs-divider" aria-hidden="true">
          <span class="bc-vs-emblem"><span>VS</span></span>
        </div>
        ${renderIdentityCard(data.right, "right", ctx)}
      </div>
      ${renderButterflySection(data.left, data.right)}
      ${renderResourcesSection(data.left, data.right)}
      ${renderTagDistributionSection(data.tagOrder, data.left, data.right)}
      ${renderBattleStyleSection(data.left, data.right)}
      ${renderStatusesSection(data.left, data.right)}
    </div>`;
  }

  function renderSkillCardSafe(skill, opts = {}) {
    if (typeof window.MingdingBuild?.renderSkill === "function") {
      return window.MingdingBuild.renderSkill(skill, { headingLevel: 3, ...opts });
    }
    const name = cleanStr(skill?.name) || "未命名";
    const desc = cleanStr(skill?.description);
    const action = opts.headerAction || "";
    return `<section class="build-skill"><header class="build-skill-header"><h3>${escHtml(name)}</h3>${action}</header>${desc ? `<p class="character-copy build-description">${escHtml(desc)}</p>` : ""}</section>`;
  }

  function renderAscensionCardSafe(card, { entries, condensed, headerAction = "", comparePicked = false } = {}) {
    if (typeof window.MingdingBuild?.renderAscension === "function") {
      return window.MingdingBuild.renderAscension(card, 3, undefined, entries, { condensed, headerAction, comparePicked });
    }
    const name = cleanStr(card?.name) || "未命名";
    const desc = cleanStr(card?.description || card?.text);
    return `<article class="build-ascension"${comparePicked ? ' data-compare-picked="true"' : ""}><header class="build-skill-header"><h3>${escHtml(name)}</h3>${headerAction}</header>${desc ? `<p class="character-copy build-description">${escHtml(desc)}</p>` : ""}</article>`;
  }

  function hasSideCondensed(side) {
    if (!side) return false;
    const entries = side.arrangedEntries;
    return Boolean(entries && typeof entries === "object" && Object.keys(entries).length > 0);
  }

  function resolveSkillByPickKey(side, pickKey) {
    const key = cleanStr(pickKey);
    if (!key || !side) return null;
    const match = /^(active|passive):(\d+)$/.exec(key);
    if (!match) return null;
    const [, pool, rawIdx] = match;
    const idx = Number(rawIdx);
    const list = pool === "passive" ? side.passiveSkills : side.activeSkills;
    const skill = list[idx];
    if (!skill) return null;
    return { skill, roleLabel: pool === "passive" ? "被动技能" : "主动技能", key };
  }

  function sideAvailableForms(side) {
    if (!side) return [];
    const plan = sideHoldingsPlan(side);
    if (typeof window.MingdingBuild?.availableForms === "function") {
      return window.MingdingBuild.availableForms(plan);
    }
    const forms = new Set();
    for (const f of side.forms || []) {
      const s = cleanStr(f);
      if (s) forms.add(s);
    }
    for (const item of [...side.activeSkills, ...side.passiveSkills, ...side.equipments, ...side.ascensions]) {
      const raw = item?.forms ?? item?.form ?? item?.["限定形态"] ?? item?.["形态"];
      const list = Array.isArray(raw) ? raw : (raw ? [raw] : []);
      for (const token of list) {
        for (const part of String(token).split(/[/／、,，]/u)) {
          const cleanPart = part.trim().replace(/限定$/u, "");
          if (cleanPart) forms.add(cleanPart);
        }
      }
    }
    return [...forms];
  }

  function skillMatchesForm(skill, selectedForm) {
    if (!selectedForm) return true;
    if (typeof window.MingdingBuild?.matchesForm === "function") {
      return window.MingdingBuild.matchesForm(skill, selectedForm);
    }
    const raw = skill?.forms ?? skill?.form ?? skill?.["限定形态"] ?? skill?.["形态"];
    if (!raw) return true;
    const list = (Array.isArray(raw) ? raw : [raw])
      .flatMap(v => String(v).split(/[/／、,，]/u))
      .map(s => s.trim().replace(/限定$/u, ""))
      .filter(Boolean);
    return !list.length || list.includes(selectedForm);
  }

  function filterSideSkills(side, kindFilter, tagFilter, formFilter = "") {
    const activePool = kindFilter === "passive" ? [] : side.activeSkills;
    const passivePool = kindFilter === "active" ? [] : side.passiveSkills;
    const matchTag = skill => !tagFilter || (Array.isArray(skill._filterTags) && skill._filterTags.includes(tagFilter));
    const matchForm = skill => skillMatchesForm(skill, formFilter);
    const active = activePool.filter(skill => matchTag(skill) && matchForm(skill));
    const passive = passivePool.filter(skill => matchTag(skill) && matchForm(skill));
    return { active, passive, totalMatched: active.length + passive.length, totalAll: side.activeSkills.length + side.passiveSkills.length };
  }

  function renderSkillsTab(data, state) {
    const { left, right, tagOrder } = data;
    const kind = state.skillKind;
    const selectedTag = state.skillTag;

    const leftForms = sideAvailableForms(left);
    const rightForms = sideAvailableForms(right);
    const leftForm = leftForms.includes(state.holdingForms?.left) ? state.holdingForms.left : "";
    const rightForm = rightForms.includes(state.holdingForms?.right) ? state.holdingForms.right : "";

    // 汇总当前类型切换下的全部实有机制标签及数量
    const leftPoolForTags = kind === "active" ? left.activeSkills : kind === "passive" ? left.passiveSkills : [...left.activeSkills, ...left.passiveSkills];
    const rightPoolForTags = kind === "active" ? right.activeSkills : kind === "passive" ? right.passiveSkills : [...right.activeSkills, ...right.passiveSkills];
    const tagTotals = new Map();
    for (const skill of [...leftPoolForTags, ...rightPoolForTags]) {
      for (const tag of skill._filterTags || []) {
        tagTotals.set(tag, (tagTotals.get(tag) || 0) + 1);
      }
    }
    const availableTags = tagOrder.filter(tag => tagTotals.has(tag));
    for (const tag of tagTotals.keys()) {
      if (!availableTags.includes(tag)) availableTags.push(tag);
    }
    const effectiveTag = selectedTag && tagTotals.has(selectedTag) ? selectedTag : "";

    const leftTotalAll = left.activeSkills.length + left.passiveSkills.length;
    const rightTotalAll = right.activeSkills.length + right.passiveSkills.length;
    const kindChoices = [
      { id: "all", label: "全部技能", count: `${leftTotalAll} / ${rightTotalAll}` },
      { id: "active", label: "仅主动", count: `${left.activeSkills.length} / ${right.activeSkills.length}` },
      { id: "passive", label: "仅被动", count: `${left.passiveSkills.length} / ${right.passiveSkills.length}` },
    ];

    const leftFiltered = filterSideSkills(left, kind, effectiveTag, leftForm);
    const rightFiltered = filterSideSkills(right, kind, effectiveTag, rightForm);

    function renderSkillWithPick(skill, sideKey) {
      const pickKey = skill._pickKey;
      const picked = Boolean(state.skillSlots?.[sideKey]?.has(pickKey));
      const fullKey = `${sideKey}:${pickKey}`;
      const pickBtn = typeof window.MingdingBuild?.comparePickButton === "function"
        ? window.MingdingBuild.comparePickButton(fullKey, picked, skill?.name, `data-bc-pick-skill="${escHtml(fullKey)}"`)
        : `<button type="button" class="build-compare-pick-btn" data-bc-pick-skill="${escHtml(fullKey)}" aria-pressed="${picked}">${picked ? "✓ 已选对比" : "+ 对比"}</button>`;
      return renderSkillCardSafe(skill, {
        headerAction: pickBtn,
        comparePicked: picked,
        entries: data[sideKey].entries,
        condensed: data[sideKey].condensed,
      });
    }

    function renderSideFormBar(forms, selectedForm, sideKey) {
      if (!forms.length) return "";
      return `<div class="build-equipment-forms bc-side-form-bar" role="group" aria-label="形态切换" data-bc-form-side="${sideKey}">
        <span aria-hidden="true">形态</span>
        <button type="button" data-bc-skill-form="" data-bc-form-side="${sideKey}" aria-pressed="${selectedForm === ""}">全部</button>
        ${forms.map(label => `<button type="button" data-bc-skill-form="${escHtml(label)}" data-bc-form-side="${sideKey}" aria-pressed="${selectedForm === label}">${escHtml(label)}</button>`).join("")}
      </div>`;
    }

    function renderSkillColumn(side, sideKey, filtered, forms, selectedForm) {
      const tierShort = tierShortText(side.identity.lifeTier);
      const hasAnyPool = filtered.totalAll > 0;
      const showSubgroups = kind === "all" && filtered.active.length > 0 && filtered.passive.length > 0;
      let cardsHtml = "";
      if (filtered.totalMatched === 0) {
        const reason = !hasAnyPool
          ? "该角色暂无技能记录"
          : selectedForm
            ? `「${selectedForm}」形态下暂无匹配技能`
            : effectiveTag
              ? `该角色暂无「${effectiveTag}」类${kind === "active" ? "主动" : kind === "passive" ? "被动" : ""}技能`
              : "该角色无此类技能";
        cardsHtml = `<div class="bc-col-empty">${escHtml(reason)}</div>`;
      } else if (showSubgroups) {
        cardsHtml = `
          <div class="bc-skill-subhead">主动技能 <span>${filtered.active.length}</span></div>
          <div class="bc-card-stack">${filtered.active.map(s => renderSkillWithPick(s, sideKey)).join("")}</div>
          <div class="bc-skill-subhead">被动技能 <span>${filtered.passive.length}</span></div>
          <div class="bc-card-stack">${filtered.passive.map(s => renderSkillWithPick(s, sideKey)).join("")}</div>`;
      } else {
        const list = [...filtered.active, ...filtered.passive];
        cardsHtml = `<div class="bc-card-stack">${list.map(s => renderSkillWithPick(s, sideKey)).join("")}</div>`;
      }

      const countText = effectiveTag || kind !== "all" || selectedForm
        ? `命中 ${filtered.totalMatched} / ${filtered.totalAll}`
        : `共 ${filtered.totalAll} 项`;

      return `<section class="bc-dual-col" data-side="${sideKey}">
        <header class="bc-col-head">
          <div class="bc-col-title">
            <i class="bc-col-dot" data-side="${sideKey}" aria-hidden="true"></i>
            <h3>${escHtml(side.identity.displayName)}</h3>
            ${tierShort ? `<span class="bc-col-tier">${escHtml(tierShort)}</span>` : ""}
          </div>
          <span class="bc-col-count">${escHtml(countText)}</span>
        </header>
        ${renderSideFormBar(forms, selectedForm, sideKey)}
        <div class="bc-col-body">${cardsHtml}</div>
      </section>`;
    }

    return `<div class="bc-skills-view">
      <div class="bc-skill-toolbar" role="region" aria-label="技能联动筛选">
        <div class="bc-toolbar-row">
          <span class="bc-toolbar-label">技能类型</span>
          <div class="bc-kind-pills" role="group" aria-label="按主动与被动筛选">
            ${kindChoices.map(item => `<button type="button" class="bc-pill" data-skill-kind="${item.id}" aria-pressed="${kind === item.id}">
              <span>${item.label}</span><small>${item.count}</small>
            </button>`).join("")}
          </div>
        </div>
        ${availableTags.length ? `<div class="bc-toolbar-row bc-toolbar-row--tags">
          <span class="bc-toolbar-label">机制标签</span>
          <div class="bc-tag-pills" role="group" aria-label="按战斗机制标签筛选">
            <button type="button" class="bc-tag-pill" data-skill-tag="" aria-pressed="${effectiveTag === ""}">全部机制</button>
            ${availableTags.map(tag => {
              const tone = TAG_TONES[tag] || "slate";
              const active = effectiveTag === tag;
              return `<button type="button" class="bc-tag-pill" data-skill-tag="${escHtml(tag)}" data-tag-tone="${tone}" aria-pressed="${active}">
                <i></i><span>${escHtml(tag)}</span><small>${tagTotals.get(tag)}</small>
              </button>`;
            }).join("")}
          </div>
        </div>` : ""}
      </div>

      <div class="bc-dual-grid">
        ${renderSkillColumn(left, "left", leftFiltered, leftForms, leftForm)}
        ${renderSkillColumn(right, "right", rightFiltered, rightForms, rightForm)}
      </div>
    </div>`;
  }

  function sideHoldingsPlan(side) {
    return {
      equipment: side.equipments,
      items: side.items,
      assets: side.assets,
      skills: [...side.activeSkills, ...side.passiveSkills],
      ascensions: side.ascensions,
      ...(Array.isArray(side.forms) && side.forms.length ? { forms: side.forms } : {}),
    };
  }

  function sideHoldingCount(side) {
    return side.equipments.length + side.items.length + side.assets.length;
  }

  function renderHoldingsTab(data, state) {
    const { left, right } = data;
    const leftCount = sideHoldingCount(left);
    const rightCount = sideHoldingCount(right);
    if (!leftCount && !rightCount) {
      return '<div class="bc-panel bc-honest-empty">两位角色当前均暂无装备、道具或资产记载。</div>';
    }

    function renderSideColumn(side, sideKey, count) {
      const tierShort = tierShortText(side.identity.lifeTier);
      const plan = sideHoldingsPlan(side);
      const bodyHtml = count === 0
        ? '<div class="bc-col-empty">该角色暂无装备、道具或资产记载</div>'
        : typeof window.MingdingBuild?.renderHoldingsBlock === "function"
          ? window.MingdingBuild.renderHoldingsBlock(plan, {
              idPrefix: `bc-hold-${sideKey}`,
              entries: side.entries,
              condensed: side.condensed,
              selectedForm: state.holdingForms[sideKey] || "",
              selectedSlots: state.holdingSlots[sideKey] || new Set(),
              singleColumn: true,
              emptyMessage: "该角色暂无装备、道具或资产记载。",
            })
          : '<div class="bc-col-empty">构筑组件未就绪，请刷新页面重试。</div>';

      return `<section class="bc-dual-col" data-side="${sideKey}">
        <header class="bc-col-head">
          <div class="bc-col-title">
            <i class="bc-col-dot" data-side="${sideKey}" aria-hidden="true"></i>
            <h3>${escHtml(side.identity.displayName)}</h3>
            ${tierShort ? `<span class="bc-col-tier">${escHtml(tierShort)}</span>` : ""}
          </div>
          <span class="bc-col-count">共 ${count} 项</span>
        </header>
        <div class="bc-col-body bc-holdings-host" data-bc-holdings-host="${sideKey}">${bodyHtml}</div>
      </section>`;
    }

    return `<div class="bc-holdings-view">
      <div class="bc-dual-grid">
        ${renderSideColumn(left, "left", leftCount)}
        ${renderSideColumn(right, "right", rightCount)}
      </div>
    </div>`;
  }

  function renderAscensionTab(data, state) {
    const { left, right } = data;
    if (!left.ascensions.length && !right.ascensions.length) {
      return '<div class="bc-panel bc-honest-empty">两位角色均暂无登神长阶记载。</div>';
    }

    function renderSideColumn(side, sideKey) {
      const tierShort = tierShortText(side.identity.lifeTier);
      const pickedSet = state.ascensionSlots?.[sideKey] || new Set();
      const bodyHtml = side.ascensions.length
        ? `<div class="bc-card-stack">${side.ascensions.map((card, idx) => {
            const picked = pickedSet.has(idx);
            const pickBtn = typeof window.MingdingBuild?.comparePickButton === "function"
              ? window.MingdingBuild.comparePickButton(`${sideKey}:${idx}`, picked, card?.name, `data-bc-pick-ascension="${sideKey}:${idx}"`)
              : `<button type="button" class="build-compare-pick-btn" data-bc-pick-ascension="${sideKey}:${idx}" aria-pressed="${picked}">${picked ? "✓ 已选对比" : "+ 对比"}</button>`;
            return renderAscensionCardSafe(card, {
              entries: side.entries,
              condensed: side.condensed,
              headerAction: pickBtn,
              comparePicked: picked,
            });
          }).join("")}</div>`
        : '<div class="bc-col-empty">该角色暂无登神长阶记载</div>';
      return `<section class="bc-dual-col" data-side="${sideKey}">
        <header class="bc-col-head">
          <div class="bc-col-title">
            <i class="bc-col-dot" data-side="${sideKey}" aria-hidden="true"></i>
            <h3>${escHtml(side.identity.displayName)}</h3>
            ${tierShort ? `<span class="bc-col-tier">${escHtml(tierShort)}</span>` : ""}
          </div>
          <span class="bc-col-count">共 ${side.ascensions.length} 项</span>
        </header>
        <div class="bc-col-body">${bodyHtml}</div>
      </section>`;
    }

    return `<div class="bc-ascension-view">
      <div class="bc-dual-grid">
        ${renderSideColumn(left, "left")}
        ${renderSideColumn(right, "right")}
      </div>
    </div>`;
  }

  /* ---------- 主挂载入口 ---------- */

  let activeUnmount = null;

  async function mount(main, passedCtx) {
    if (!main) return null;
    activeUnmount?.();

    const externalSignal = passedCtx?.signal || null;
    const controller = new AbortController();
    const signal = externalSignal ? AbortSignal.any([externalSignal, controller.signal]) : controller.signal;
    activeUnmount = () => controller.abort();
    if (externalSignal) {
      externalSignal.addEventListener("abort", () => controller.abort(), { once: true });
    }

    const ctx = resolveContext(passedCtx);
    const route = new URLSearchParams(location.search);
    StudioPage.title("双角对比");

    const archiveHead = typeof ctx.archiveHeading === "function" ? ctx.archiveHeading("compare") : "";
    main.innerHTML = `${archiveHead}<section class="bc-page" aria-label="双角对比">
      <p class="bc-lead-note">左右镜像对照两位角色的五维底盘、机制分布、技能池、持有与登神长阶（可自由选任意编辑中或酒馆现装角色）</p>
      <div class="bc-picker-bar" data-bc-pickers aria-label="选择对照角色">
        <div class="bc-picker-skeleton">正在载入可选角色列表…</div>
      </div>
      <div class="bc-tabs-bar" data-bc-tabs-bar hidden>
        <nav class="bc-tabs" role="tablist" aria-label="对照分区" data-bc-tabs></nav>
        <div class="bc-tabs-tools" data-bc-mode-slot hidden></div>
      </div>
      <div class="bc-stage" data-bc-stage aria-live="polite">
        <div class="bc-loading-card">
          <span class="bc-spinner" aria-hidden="true"></span>
          <span>正在准备双角对比…</span>
        </div>
      </div>
      <div class="build-compare-tray bc-compare-tray" data-bc-compare-tray role="region" aria-label="已选卡片对比栏" hidden></div>
    </section>`;

    const pageEl = main.querySelector(".bc-page");
    const pickerHost = pageEl.querySelector("[data-bc-pickers]");
    const tabsBar = pageEl.querySelector("[data-bc-tabs-bar]");
    const tabsHost = pageEl.querySelector("[data-bc-tabs]");
    const modeSlot = pageEl.querySelector("[data-bc-mode-slot]");
    const stageHost = pageEl.querySelector("[data-bc-stage]");
    const compareTray = pageEl.querySelector("[data-bc-compare-tray]");

    const state = {
      candidates: [],
      byKey: new Map(),
      leftKey: "",
      rightKey: "",
      activeTab: "panel", // panel | skills | holdings | ascension
      skillKind: "all",   // all | active | passive
      skillTag: "",
      condensed: true,
      skillSlots: { left: new Set(), right: new Set() },
      holdingForms: { left: "", right: "" },
      holdingSlots: { left: new Set(), right: new Set() },
      ascensionSlots: { left: new Set(), right: new Set() },
      holdingsBindings: { left: null, right: null },
      compareData: null,
      loading: false,
      error: "",
      openPicker: "",     // "" | "left" | "right"
      searchQuery: "",
      highlightIdx: 0,
      compareEpoch: 0,
      fetchController: null,
    };

    function syncUrl(replace = true) {
      const nextHref = buildHref({ left: state.leftKey, right: state.rightKey });
      if (location.pathname + location.search === nextHref) return;
      if (replace) history.replaceState(null, "", nextHref);
      else history.pushState(null, "", nextHref);
    }

    function candidateOrFallback(key) {
      const hit = state.byKey.get(key);
      if (hit) return hit;
      const side = key === state.leftKey ? state.compareData?.left : key === state.rightKey ? state.compareData?.right : null;
      if (side) {
        return {
          key,
          displayName: side.identity.displayName,
          lifeTier: side.identity.lifeTier,
          sourceMeta: side.identity.sourceLabel || side.identity.statusLabel || "",
          group: side.identity.kind === "dossier" ? "editing" : "dlc",
        };
      }
      return null;
    }

    function filteredCandidates(needle) {
      const terms = searchable(needle).trim().split(/\s+/u).filter(Boolean);
      const matched = terms.length
        ? state.candidates.filter(item => terms.every(term => item.searchText.includes(term)))
        : state.candidates;
      const ordered = [];
      for (const group of GROUP_ORDER) {
        for (const item of matched) {
          if (item.group === group.id) ordered.push(item);
        }
      }
      return ordered;
    }

    let pickerDismissController = null;
    function syncPickerOutsideDismiss() {
      pickerDismissController?.abort();
      pickerDismissController = null;
      if (!state.openPicker || signal.aborted || !pageEl.isConnected) return;
      pickerDismissController = new AbortController();
      const dismissSignal = AbortSignal.any([signal, pickerDismissController.signal]);
      const dismissHost = pageEl.closest("dialog") || pageEl.ownerDocument;
      dismissHost.addEventListener("pointerdown", event => {
        if (!pageEl.isConnected) {
          controller.abort();
          return;
        }
        if (state.openPicker && !pickerHost.contains(event.target)) {
          closePicker(false);
        }
      }, { signal: dismissSignal });
    }

    function closePicker(restoreFocus = false) {
      if (!state.openPicker) return;
      const side = state.openPicker;
      state.openPicker = "";
      state.searchQuery = "";
      state.highlightIdx = 0;
      syncPickerOutsideDismiss();
      renderPickerBar();
      if (restoreFocus) {
        pickerHost.querySelector(`[data-picker-trigger="${side}"]`)?.focus({ preventScroll: true });
      }
    }

    function renderPickerOptionList(side) {
      const matches = filteredCandidates(state.searchQuery);
      const currentKey = side === "left" ? state.leftKey : state.rightKey;
      const otherKey = side === "left" ? state.rightKey : state.leftKey;
      if (!matches.length) {
        return '<div class="bc-picker-empty">没有找到匹配的角色，换个关键词试试。</div>';
      }
      const flat = [];
      const sections = GROUP_ORDER.map(group => {
        const rows = matches.filter(item => item.group === group.id);
        if (!rows.length) return "";
        const itemsHtml = rows.map(item => {
          const idx = flat.length;
          flat.push(item);
          const isSelected = item.key === currentKey;
          const isOther = item.key === otherKey && !isSelected;
          const isActive = idx === state.highlightIdx;
          const meta = [tierShortText(item.lifeTier), item.sourceMeta, item.skillCount ? `${item.skillCount} 技能` : ""].filter(Boolean).join(" · ");
          return `<button type="button" class="bc-picker-option${isActive ? " is-highlighted" : ""}" role="option"
            data-picker-option="${escHtml(item.key)}" data-picker-side="${side}" data-option-idx="${idx}"
            aria-selected="${isSelected}">
            <span class="bc-tier-dot"${item.lifeTier ? ` data-life-tier="${item.lifeTier}"` : ""} aria-hidden="true"></span>
            <span class="bc-picker-option-main">
              <strong>${escHtml(item.displayName)}</strong>
              ${meta ? `<small>${escHtml(meta)}</small>` : ""}
            </span>
            ${isSelected ? '<span class="bc-opt-badge is-current">当前</span>' : isOther ? '<span class="bc-opt-badge">对侧</span>' : ""}
          </button>`;
        }).join("");
        return `<div class="bc-picker-group">
          <div class="bc-picker-group-title"><span>${escHtml(group.label)}</span><small>${rows.length}</small></div>
          ${itemsHtml}
        </div>`;
      }).join("");
      return sections;
    }

    function renderPickerSlot(side) {
      const key = side === "left" ? state.leftKey : state.rightKey;
      const item = candidateOrFallback(key);
      const isOpen = state.openPicker === side;
      const label = side === "left" ? "左侧角色" : "右侧角色";
      const subText = item
        ? [tierShortText(item.lifeTier), item.sourceMeta].filter(Boolean).join(" · ")
        : "点击选择角色";

      return `<div class="bc-combobox" data-side="${side}" data-open="${isOpen}">
        <button type="button" class="bc-picker-trigger" data-picker-trigger="${side}"
          aria-haspopup="listbox" aria-expanded="${isOpen}" aria-label="${label}：${escHtml(item?.displayName || "未选择")}">
          <span class="bc-picker-side-badge" data-side="${side}">${side === "left" ? "左" : "右"}</span>
          <span class="bc-picker-trigger-text">
            <span class="bc-picker-name-row">
              <span class="bc-tier-dot"${item?.lifeTier ? ` data-life-tier="${item.lifeTier}"` : ""} aria-hidden="true"></span>
              <strong>${escHtml(item?.displayName || "请选择角色")}</strong>
            </span>
            <small>${escHtml(subText)}</small>
          </span>
          <i class="bc-chevron" aria-hidden="true"></i>
        </button>
        ${isOpen ? `<div class="bc-picker-popover" data-picker-popover="${side}" role="dialog" aria-label="选择${label}">
          <div class="bc-picker-search-wrap">
            ${svgIcon(ctx, "search", 15)}
            <input type="search" class="bc-picker-search" data-picker-search="${side}" value="${escHtml(state.searchQuery)}"
              placeholder="输入角色名、作者或来源筛选…" autocomplete="off" aria-label="筛选${label}">
            ${state.searchQuery ? `<button type="button" class="bc-picker-clear" data-picker-clear aria-label="清空搜索">${svgIcon(ctx, "clear", 13)}</button>` : ""}
          </div>
          <div class="bc-picker-list" role="listbox" aria-label="${label}候选列表" data-picker-list>
            ${renderPickerOptionList(side)}
          </div>
        </div>` : ""}
      </div>`;
    }

    function renderPickerBar() {
      const canSwap = Boolean(state.leftKey && state.rightKey && state.leftKey !== state.rightKey);
      pickerHost.innerHTML = `
        ${renderPickerSlot("left")}
        <button type="button" class="studio-action bc-swap-btn" data-bc-swap ${canSwap ? "" : "disabled"} title="左右角色互换">
          ${svgIcon(ctx, "compare", 16)}<span>互换</span>
        </button>
        ${renderPickerSlot("right")}`;

      syncPickerOutsideDismiss();
      if (state.openPicker) {
        const searchInput = pickerHost.querySelector("[data-picker-search]");
        if (searchInput) {
          searchInput.focus({ preventScroll: true });
          searchInput.setSelectionRange(searchInput.value.length, searchInput.value.length);
        }
      }
    }

    function refreshOpenPickerList() {
      const side = state.openPicker;
      if (!side) return;
      const list = pickerHost.querySelector("[data-picker-list]");
      if (!list) return;
      const matches = filteredCandidates(state.searchQuery);
      if (state.highlightIdx >= matches.length) state.highlightIdx = Math.max(0, matches.length - 1);
      list.innerHTML = renderPickerOptionList(side);
      const clearHost = pickerHost.querySelector(".bc-picker-search-wrap");
      const existingClear = clearHost?.querySelector("[data-picker-clear]");
      if (state.searchQuery && !existingClear && clearHost) {
        clearHost.insertAdjacentHTML("beforeend", `<button type="button" class="bc-picker-clear" data-picker-clear aria-label="清空搜索">${svgIcon(ctx, "clear", 13)}</button>`);
      } else if (!state.searchQuery && existingClear) {
        existingClear.remove();
      }
    }

    function renderTabs() {
      if (!state.compareData) {
        tabsBar.hidden = true;
        return;
      }
      tabsBar.hidden = false;
      const { left, right } = state.compareData;
      const leftSkills = left.activeSkills.length + left.passiveSkills.length;
      const rightSkills = right.activeSkills.length + right.passiveSkills.length;
      const leftHoldings = sideHoldingCount(left);
      const rightHoldings = sideHoldingCount(right);
      const leftAscensions = left.ascensions.length;
      const rightAscensions = right.ascensions.length;

      const tabs = [
        { id: "panel", label: "面板", icon: "panel", count: "" },
        { id: "skills", label: "技能", icon: "active", count: `${leftSkills} / ${rightSkills}` },
        { id: "holdings", label: "持有", icon: "holdings", count: `${leftHoldings} / ${rightHoldings}` },
        { id: "ascension", label: "登神长阶", icon: "crown", count: `${leftAscensions} / ${rightAscensions}` },
      ];

      tabsHost.innerHTML = tabs.map(tab => `<button type="button" class="bc-tab" role="tab" data-bc-tab="${tab.id}"
        aria-selected="${state.activeTab === tab.id}" tabindex="${state.activeTab === tab.id ? "0" : "-1"}">
        ${svgIcon(ctx, tab.icon, 16)}
        <span>${tab.label}</span>
        ${tab.count ? `<small>${tab.count}</small>` : ""}
      </button>`).join("");

      const hasAnyCondensed = Boolean(hasSideCondensed(left) || hasSideCondensed(right));
      if (hasAnyCondensed) {
        modeSlot.hidden = false;
        modeSlot.innerHTML = `<div class="build-condensed-mode-group bc-condensed-mode-group" role="group" aria-label="精简视图显示切换">
          <button type="button" data-bc-mode="condensed" aria-pressed="${state.condensed}">精简视图</button>
          <button type="button" data-bc-mode="full" aria-pressed="${!state.condensed}">完整原文</button>
        </div>`;
      } else {
        modeSlot.hidden = true;
        modeSlot.innerHTML = "";
      }
    }

    function buildCrossCompareItems(kind) {
      if (!state.compareData) return [];
      const items = [];
      for (const sideKey of ["left", "right"]) {
        const side = state.compareData[sideKey];
        if (kind === "skill") {
          const set = state.skillSlots[sideKey];
          for (const pickKey of [...set]) {
            const resolved = resolveSkillByPickKey(side, pickKey);
            if (!resolved) {
              set.delete(pickKey);
              continue;
            }
            items.push({
              id: `${sideKey}:${pickKey}`,
              side: sideKey,
              ownerName: side.identity.displayName,
              roleLabel: resolved.roleLabel,
              card: resolved.skill,
              entries: side.entries,
              condensed: side.condensed,
            });
          }
          continue;
        }
        const set = kind === "equipment" ? state.holdingSlots[sideKey] : state.ascensionSlots[sideKey];
        const pool = kind === "equipment" ? side.equipments : side.ascensions;
        const roleLabel = kind === "equipment" ? "装备" : "登神长阶";
        for (const idx of [...set]) {
          const card = pool?.[idx];
          if (!card) {
            set.delete(idx);
            continue;
          }
          items.push({
            id: `${sideKey}:${idx}`,
            side: sideKey,
            ownerName: side.identity.displayName,
            roleLabel,
            card,
            entries: side.entries,
            condensed: side.condensed,
          });
        }
      }
      return items;
    }

    function syncSkillPickDom() {
      stageHost.querySelectorAll("[data-bc-pick-skill]").forEach(btn => {
        const raw = String(btn.dataset.bcPickSkill || "");
        const sep = raw.indexOf(":");
        if (sep <= 0) return;
        const sideKey = raw.slice(0, sep);
        const pickKey = raw.slice(sep + 1);
        const picked = Boolean(state.skillSlots[sideKey]?.has(pickKey));
        btn.setAttribute("aria-pressed", String(picked));
        btn.textContent = picked ? "✓ 已选对比" : "+ 对比";
        btn.title = picked ? "移出对比" : "加入对比";
        const card = btn.closest(".build-skill");
        if (card) {
          if (picked) card.dataset.comparePicked = "true";
          else delete card.dataset.comparePicked;
        }
      });
    }

    function syncAscensionPickDom() {
      stageHost.querySelectorAll("[data-bc-pick-ascension]").forEach(btn => {
        const [sideKey, rawIdx] = String(btn.dataset.bcPickAscension || "").split(":");
        const picked = Boolean(state.ascensionSlots[sideKey]?.has(Number(rawIdx)));
        btn.setAttribute("aria-pressed", String(picked));
        btn.textContent = picked ? "✓ 已选对比" : "+ 对比";
        btn.title = picked ? "移出对比" : "加入对比";
        const card = btn.closest(".build-ascension");
        if (card) {
          if (picked) card.dataset.comparePicked = "true";
          else delete card.dataset.comparePicked;
        }
      });
    }

    function syncCompareTray() {
      if (!state.compareData || !["skills", "holdings", "ascension"].includes(state.activeTab)) {
        compareTray.hidden = true;
        compareTray.innerHTML = "";
        return;
      }
      const kind = state.activeTab === "skills" ? "skill" : state.activeTab === "holdings" ? "equipment" : "ascension";
      const slots = kind === "skill" ? state.skillSlots : kind === "equipment" ? state.holdingSlots : state.ascensionSlots;
      const total = slots.left.size + slots.right.size;
      if (!total) {
        compareTray.hidden = true;
        compareTray.innerHTML = "";
        return;
      }
      const label = kind === "skill" ? "技能" : kind === "equipment" ? "装备" : "登神长阶";
      compareTray.innerHTML = `<span class="build-compare-tray-label">已选 <strong>${total}</strong> 项${label}（左 ${slots.left.size} · 右 ${slots.right.size}）</span>
        <button type="button" class="studio-action build-compare-open-btn" data-bc-open-multi="${kind}">${svgIcon(ctx, "compare", 15)}<span>并排对比（${total}）</span></button>
        <button type="button" class="build-compare-clear-btn" data-bc-clear-multi="${kind}">清空选择</button>`;
      compareTray.hidden = false;
    }

    function bindHoldingsColumns() {
      state.holdingsBindings = { left: null, right: null };
      if (!state.compareData || typeof window.MingdingBuild?.bindHoldingsBlock !== "function") return;
      for (const sideKey of ["left", "right"]) {
        const side = state.compareData[sideKey];
        if (!side || sideHoldingCount(side) === 0) continue;
        const host = stageHost.querySelector(`[data-bc-holdings-host="${sideKey}"]`);
        if (!host) continue;
        state.holdingsBindings[sideKey] = window.MingdingBuild.bindHoldingsBlock(host, sideHoldingsPlan(side), {
          idPrefix: `bc-hold-${sideKey}`,
          singleColumn: true,
          compareEnabled: true,
          entries: side.entries,
          condensed: side.condensed,
          state: {
            selectedForm: state.holdingForms[sideKey] || "",
            selectedSlots: state.holdingSlots[sideKey] || new Set(),
          },
          signal,
          emptyMessage: "该角色暂无装备、道具或资产记载。",
          onChange(next) {
            state.holdingForms[sideKey] = next.selectedForm || "";
            state.holdingSlots[sideKey] = next.selectedSlots instanceof Set ? next.selectedSlots : new Set();
            syncCompareTray();
          },
        });
      }
    }

    function renderStage() {
      if (!["panel", "skills", "holdings", "ascension"].includes(state.activeTab)) {
        state.activeTab = "panel";
      }
      renderTabs();
      if (state.error) {
        stageHost.innerHTML = `<div class="bc-panel bc-error-card" role="alert">
          <p>${escHtml(state.error)}</p>
          <button type="button" class="studio-action" data-bc-retry>重新加载对照</button>
        </div>`;
        syncCompareTray();
        return;
      }
      if (!state.compareData) {
        if (state.loading) {
          stageHost.innerHTML = `<div class="bc-loading-card">
            <span class="bc-spinner" aria-hidden="true"></span>
            <span>正在汇总两位角色的面板、机制分布与完整构筑…</span>
          </div>`;
        }
        syncCompareTray();
        return;
      }

      stageHost.dataset.loading = String(state.loading);
      let html = "";
      if (state.activeTab === "skills") {
        html = renderSkillsTab(state.compareData, state);
      } else if (state.activeTab === "holdings") {
        html = renderHoldingsTab(state.compareData, state);
      } else if (state.activeTab === "ascension") {
        html = renderAscensionTab(state.compareData, state);
      } else {
        html = renderPanelTab(state.compareData, ctx);
      }
      stageHost.innerHTML = html;
      if (state.activeTab === "panel") {
        bindPortraitImages(stageHost);
      } else if (state.activeTab === "holdings") {
        bindHoldingsColumns();
      }
      syncCompareTray();
    }

    function buildSideCondensed(side) {
      if (!side) return undefined;
      const entries = side.arrangedEntries || {};
      const entryStatuses = side.entryStatuses || {};
      if (!Object.keys(entries).length && !Object.keys(entryStatuses).length) return undefined;
      if (!(side.cardOverrides instanceof Map)) side.cardOverrides = new Map();
      return {
        entries,
        entryStatuses,
        displayMode: state.condensed ? "condensed" : "full",
        cardOverrides: side.cardOverrides,
      };
    }

    function syncSideCondensed(side) {
      if (!side) return;
      side.entries = state.condensed ? side.arrangedEntries : undefined;
      side.condensed = buildSideCondensed(side);
    }

    async function loadComparison() {
      const leftRef = decodeRef(state.leftKey);
      const rightRef = decodeRef(state.rightKey);
      if (!leftRef || !rightRef) {
        state.compareData = null;
        state.loading = false;
        state.error = "";
        stageHost.innerHTML = '<div class="bc-panel bc-honest-empty">请先在上方选择两位角色进行镜像对照。</div>';
        renderTabs();
        return;
      }

      state.fetchController?.abort();
      state.fetchController = new AbortController();
      const ticket = ++state.compareEpoch;
      state.loading = true;
      state.error = "";
      if (state.compareData) {
        stageHost.dataset.loading = "true";
      } else {
        renderStage();
      }

      try {
        const res = await ctx.request("lineage/compare", {
          body: { left: leftRef, right: rightRef },
          signal: state.fetchController.signal,
        });
        if (ticket !== state.compareEpoch || signal.aborted || !pageEl.isConnected) return;
        const normalized = normalizeComparePayload(res, state.byKey.get(state.leftKey), state.byKey.get(state.rightKey));
        await Promise.all(["left","right"].map(async key => {
          const side = normalized[key];
          side.cardOverrides = new Map();
          if (!side.condensedTargetKey) return;
          try {
            const result = await ctx.request("condensed/status", { params: { targetKey: side.condensedTargetKey }, signal: state.fetchController.signal });
            if (result && result.status !== "none") {
              if (result.status === "active" || result.status === "partial" || Number(result.activeCount) > 0) {
                side.arrangedEntries = result.entries || {};
              }
              side.entryStatuses = result.entryStatuses || {};
            }
          } catch (error) { if (error.name === "AbortError") throw error; }
          syncSideCondensed(side);
        }));
        if (ticket !== state.compareEpoch || signal.aborted || !pageEl.isConnected) return;
        state.compareData = normalized;
        state.loading = false;
        state.error = "";
        StudioPage.title("双角对比");
        renderPickerBar();
        renderStage();
      } catch (err) {
        if (err?.name === "AbortError" || ticket !== state.compareEpoch || signal.aborted) return;
        state.loading = false;
        state.error = err?.message || "未能获取双角对比数据，请稍后重试。";
        renderStage();
      }
    }

    function resetSideLocalState(side) {
      state.skillSlots[side] = new Set();
      state.holdingForms[side] = "";
      state.holdingSlots[side] = new Set();
      state.ascensionSlots[side] = new Set();
    }

    function selectCharacter(side, key) {
      if (!key) return;
      const changed = side === "left" ? state.leftKey !== key : state.rightKey !== key;
      if (side === "left") state.leftKey = key;
      else state.rightKey = key;
      state.openPicker = "";
      state.searchQuery = "";
      state.highlightIdx = 0;
      renderPickerBar();
      if (changed) {
        state.skillTag = "";
        resetSideLocalState(side);
        syncUrl(true);
        loadComparison();
      }
      pickerHost.querySelector(`[data-picker-trigger="${side}"]`)?.focus({ preventScroll: true });
    }

    function swapCharacters() {
      if (!state.leftKey || !state.rightKey || state.leftKey === state.rightKey) return;
      const tmp = state.leftKey;
      state.leftKey = state.rightKey;
      state.rightKey = tmp;
      [state.skillSlots.left, state.skillSlots.right] = [state.skillSlots.right, state.skillSlots.left];
      [state.holdingForms.left, state.holdingForms.right] = [state.holdingForms.right, state.holdingForms.left];
      [state.holdingSlots.left, state.holdingSlots.right] = [state.holdingSlots.right, state.holdingSlots.left];
      [state.ascensionSlots.left, state.ascensionSlots.right] = [state.ascensionSlots.right, state.ascensionSlots.left];
      state.openPicker = "";
      state.searchQuery = "";
      syncUrl(true);
      if (state.compareData) {
        state.compareData = {
          ...state.compareData,
          left: state.compareData.right,
          right: state.compareData.left,
        };
        StudioPage.title("双角对比");
        renderPickerBar();
        renderStage();
      } else {
        renderPickerBar();
      }
      loadComparison();
    }

    /* ---------- 事件委托 ---------- */

    pickerHost.addEventListener("click", event => {
      const trigger = event.target.closest("[data-picker-trigger]");
      if (trigger) {
        const side = trigger.dataset.pickerTrigger;
        if (state.openPicker === side) {
          closePicker(false);
        } else {
          state.openPicker = side;
          state.searchQuery = "";
          const matches = filteredCandidates("");
          const curKey = side === "left" ? state.leftKey : state.rightKey;
          const foundIdx = matches.findIndex(m => m.key === curKey);
          state.highlightIdx = foundIdx >= 0 ? foundIdx : 0;
          renderPickerBar();
        }
        return;
      }

      const opt = event.target.closest("[data-picker-option]");
      if (opt) {
        selectCharacter(opt.dataset.pickerSide, opt.dataset.pickerOption);
        return;
      }

      if (event.target.closest("[data-picker-clear]")) {
        state.searchQuery = "";
        state.highlightIdx = 0;
        const input = pickerHost.querySelector("[data-picker-search]");
        if (input) {
          input.value = "";
          input.focus({ preventScroll: true });
        }
        refreshOpenPickerList();
        return;
      }

      if (event.target.closest("[data-bc-swap]")) {
        swapCharacters();
      }
    }, { signal });

    modeSlot.addEventListener("click", event => {
      const modeBtn = event.target.closest("[data-bc-mode]");
      if (!modeBtn || !state.compareData) return;
      const nextCondensed = modeBtn.dataset.bcMode !== "full";
      if (nextCondensed === state.condensed) return;
      state.condensed = nextCondensed;
      for (const side of [state.compareData.left, state.compareData.right]) {
        side.cardOverrides?.clear();
        syncSideCondensed(side);
      }
      renderStage();
      modeSlot.querySelector(`[data-bc-mode="${nextCondensed ? "condensed" : "full"}"]`)?.focus({ preventScroll: true });
    }, { signal });

    compareTray.addEventListener("click", event => {
      const openBtn = event.target.closest("[data-bc-open-multi]");
      if (openBtn && state.compareData) {
        const rawKind = openBtn.dataset.bcOpenMulti;
        const kind = rawKind === "skill" ? "skill" : rawKind === "ascension" ? "ascension" : "equipment";
        const items = buildCrossCompareItems(kind);
        if (!items.length) {
          syncCompareTray();
          return;
        }
        const title = kind === "skill" ? "双角技能并排对比" : kind === "equipment" ? "双角装备并排对比" : "双角登神长阶并排对比";
        window.MingdingBuild?.openCompareDialog?.({
          title,
          kind,
          items,
          trigger: openBtn,
          onRemove(removeId) {
            const raw = String(removeId || "");
            const sep = raw.indexOf(":");
            const sideKey = sep > 0 ? raw.slice(0, sep) : "";
            const keyPart = sep > 0 ? raw.slice(sep + 1) : "";
            if (kind === "skill") {
              state.skillSlots[sideKey]?.delete(keyPart);
              syncSkillPickDom();
            } else if (kind === "equipment") {
              state.holdingSlots[sideKey]?.delete(Number(keyPart));
              state.holdingsBindings[sideKey]?.sync?.();
            } else {
              state.ascensionSlots[sideKey]?.delete(Number(keyPart));
              syncAscensionPickDom();
            }
            syncCompareTray();
            return buildCrossCompareItems(kind);
          },
          onClear() {
            if (kind === "skill") {
              state.skillSlots.left.clear();
              state.skillSlots.right.clear();
              syncSkillPickDom();
            } else if (kind === "equipment") {
              state.holdingSlots.left.clear();
              state.holdingSlots.right.clear();
              state.holdingsBindings.left?.sync?.();
              state.holdingsBindings.right?.sync?.();
            } else {
              state.ascensionSlots.left.clear();
              state.ascensionSlots.right.clear();
              syncAscensionPickDom();
            }
            syncCompareTray();
          },
        });
        return;
      }
      const clearBtn = event.target.closest("[data-bc-clear-multi]");
      if (clearBtn) {
        const rawKind = clearBtn.dataset.bcClearMulti;
        const kind = rawKind === "skill" ? "skill" : rawKind === "ascension" ? "ascension" : "equipment";
        if (kind === "skill") {
          state.skillSlots.left.clear();
          state.skillSlots.right.clear();
          syncSkillPickDom();
        } else if (kind === "equipment") {
          state.holdingSlots.left.clear();
          state.holdingSlots.right.clear();
          state.holdingsBindings.left?.sync?.();
          state.holdingsBindings.right?.sync?.();
        } else {
          state.ascensionSlots.left.clear();
          state.ascensionSlots.right.clear();
          syncAscensionPickDom();
        }
        syncCompareTray();
      }
    }, { signal });

    pickerHost.addEventListener("input", event => {
      const input = event.target.closest("[data-picker-search]");
      if (!input) return;
      state.searchQuery = input.value;
      state.highlightIdx = 0;
      refreshOpenPickerList();
    }, { signal });

    pickerHost.addEventListener("keydown", event => {
      const trigger = event.target.closest("[data-picker-trigger]");
      if (trigger && event.key === "ArrowDown" && !state.openPicker) {
        event.preventDefault();
        trigger.click();
        return;
      }
      if (!state.openPicker) return;
      if (event.key === "Escape") {
        event.preventDefault();
        closePicker(true);
        return;
      }
      const matches = filteredCandidates(state.searchQuery);
      if (!matches.length) return;
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const delta = event.key === "ArrowDown" ? 1 : -1;
        state.highlightIdx = (state.highlightIdx + delta + matches.length) % matches.length;
        refreshOpenPickerList();
        const highlighted = pickerHost.querySelector(`[data-option-idx="${state.highlightIdx}"]`);
        highlighted?.scrollIntoView?.({ block: "nearest" });
        return;
      }
      if (event.key === "Enter" && event.target.matches("[data-picker-search]")) {
        event.preventDefault();
        const chosen = matches[state.highlightIdx];
        if (chosen) selectCharacter(state.openPicker, chosen.key);
      }
    }, { signal });

    tabsHost.addEventListener("click", event => {
      const btn = event.target.closest("[data-bc-tab]");
      if (!btn) return;
      const next = btn.dataset.bcTab;
      if (next && next !== state.activeTab) {
        state.activeTab = next;
        renderStage();
      }
    }, { signal });

    tabsHost.addEventListener("keydown", event => {
      const order = ["panel", "skills", "holdings", "ascension"];
      const idx = order.indexOf(state.activeTab);
      if (idx < 0) return;
      if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
        event.preventDefault();
        const nextIdx = (idx + (event.key === "ArrowRight" ? 1 : -1) + order.length) % order.length;
        state.activeTab = order[nextIdx];
        renderStage();
        tabsHost.querySelector(`[data-bc-tab="${state.activeTab}"]`)?.focus({ preventScroll: true });
      }
    }, { signal });

    stageHost.addEventListener("click", event => {
      const cardViewBtn = event.target.closest("[data-build-card-view]");
      if (cardViewBtn && !cardViewBtn.closest("[data-bc-holdings-host]")) {
        const sideKey = cardViewBtn.closest("[data-side]")?.dataset.side;
        const overrides = sideKey && state.compareData?.[sideKey]?.cardOverrides;
        window.MingdingBuild?.toggleCardView?.(cardViewBtn, overrides || null);
        return;
      }

      const jumpTag = event.target.closest("[data-jump-tag]");
      if (jumpTag) {
        state.activeTab = "skills";
        state.skillKind = "all";
        state.skillTag = jumpTag.dataset.jumpTag || "";
        renderStage();
        tabsHost.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
        return;
      }

      const kindBtn = event.target.closest("[data-skill-kind]");
      if (kindBtn) {
        const nextKind = kindBtn.dataset.skillKind || "all";
        if (nextKind !== state.skillKind) {
          state.skillKind = nextKind;
          renderStage();
        }
        return;
      }

      const tagBtn = event.target.closest("[data-skill-tag]");
      if (tagBtn) {
        const nextTag = tagBtn.dataset.skillTag || "";
        state.skillTag = state.skillTag === nextTag ? "" : nextTag;
        renderStage();
        return;
      }

      const skillFormBtn = event.target.closest("[data-bc-skill-form]");
      if (skillFormBtn) {
        const sideKey = skillFormBtn.dataset.bcFormSide;
        const nextForm = skillFormBtn.dataset.bcSkillForm || "";
        if (sideKey === "left" || sideKey === "right") {
          state.holdingForms[sideKey] = state.holdingForms[sideKey] === nextForm ? "" : nextForm;
          renderStage();
        }
        return;
      }

      const ascPickBtn = event.target.closest("[data-bc-pick-ascension]");
      if (ascPickBtn) {
        const [sideKey, rawIdx] = String(ascPickBtn.dataset.bcPickAscension || "").split(":");
        const idx = Number(rawIdx);
        const set = state.ascensionSlots[sideKey];
        if (set && Number.isInteger(idx)) {
          if (!set.delete(idx)) set.add(idx);
          syncAscensionPickDom();
          syncCompareTray();
        }
        return;
      }

      const skillPickBtn = event.target.closest("[data-bc-pick-skill]");
      if (skillPickBtn) {
        const raw = String(skillPickBtn.dataset.bcPickSkill || "");
        const sep = raw.indexOf(":");
        if (sep > 0) {
          const sideKey = raw.slice(0, sep);
          const pickKey = raw.slice(sep + 1);
          const set = state.skillSlots[sideKey];
          if (set && pickKey) {
            if (!set.delete(pickKey)) set.add(pickKey);
            syncSkillPickDom();
            syncCompareTray();
          }
        }
        return;
      }

      if (event.target.closest("[data-bc-retry]")) {
        loadComparison();
      }
    }, { signal });

    function handleRouteSync() {
      if (signal.aborted || !pageEl.isConnected) {
        controller.abort();
        return;
      }
      const params = new URLSearchParams(location.search);
      if (params.get("view") !== "build" || params.has("sheet")) return;
      const nextLeft = cleanStr(params.get("left"));
      const nextRight = cleanStr(params.get("right"));
      if (nextLeft && nextRight && (nextLeft !== state.leftKey || nextRight !== state.rightKey)) {
        if (nextLeft !== state.leftKey) resetSideLocalState("left");
        if (nextRight !== state.rightKey) resetSideLocalState("right");
        state.leftKey = nextLeft;
        state.rightKey = nextRight;
        renderPickerBar();
        loadComparison();
      }
    }

    let unregisterRouterGuard = null;
    if (typeof window.StudioRouter?.registerGuard === "function") {
      unregisterRouterGuard = window.StudioRouter.registerGuard({
        id: "build-compare",
        onRouteChange: handleRouteSync,
        signal,
      });
    } else if (typeof window.StudioRouter?.onRouteChange === "function") {
      unregisterRouterGuard = window.StudioRouter.onRouteChange(handleRouteSync, { signal });
    } else {
      window.addEventListener("popstate", handleRouteSync, { signal });
    }

    signal.addEventListener("abort", () => {
      pickerDismissController?.abort();
      pickerDismissController = null;
      if (typeof unregisterRouterGuard === "function") unregisterRouterGuard();
      state.fetchController?.abort();
    }, { once: true });

    /* ---------- 初始加载候选与首屏对比 ---------- */

    try {
      const res = await ctx.request("cabinet", { params: { view: "build" }, signal });
      if (signal.aborted || !pageEl.isConnected) return;
      state.candidates = buildCandidates(res?.items || []);
      state.byKey = new Map(state.candidates.map(c => [c.key, c]));

      const picked = pickInitialPair(state.candidates, route.get("left"), route.get("right"));
      state.leftKey = picked.leftKey;
      state.rightKey = picked.rightKey;

      if (state.candidates.length < 2 && (!decodeRef(state.leftKey) || !decodeRef(state.rightKey))) {
        pickerHost.innerHTML = "";
        stageHost.innerHTML = '<div class="bc-panel bc-honest-empty">当前可对照的角色构筑不足两位。请先在角色档案或酒馆世界书中准备至少两位带构筑的角色。</div>';
        return;
      }

      syncUrl(true);
      renderPickerBar();
      await loadComparison();
    } catch (err) {
      if (err?.name === "AbortError" || signal.aborted || !pageEl.isConnected) return;
      pickerHost.innerHTML = "";
      stageHost.innerHTML = `<div class="bc-panel bc-error-card" role="alert">
        <p>${escHtml(err?.message || "未能读取角色构筑列表，请刷新页面重试。")}</p>
      </div>`;
    }
    return { destroy: () => controller.abort() };
  }

  window.MingdingBuildCompare = Object.freeze({ mount, buildHref });
})();
