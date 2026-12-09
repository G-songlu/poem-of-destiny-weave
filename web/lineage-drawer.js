/* Character lineage归位组件（版本与谱系 / 双角对比）与重塑版双分区灵感抽屉（含跨阶折算台）。 */
(() => {
  "use strict";
  const combatKinds = { skill: "技能", equipment: "装备", element: "要素", power: "权能", law: "法则", domain: "神国", divinity: "神位" };
  const personaKinds = { concept: "设定构想", quote: "台词与语料", trait: "性格特质", story: "剧情与背景", relation: "羁绊关系" };
  const allKinds = { ...combatKinds, ...personaKinds, rejected: "历史片段" };
  const lights = { red: "红灯", yellow: "黄灯", green: "绿灯" };
  const rescaleLabels = {
    compatible: ["compatible", "同阶兼容 · 可直接采用"],
    needs_rescale: ["needs_rescale", "跨阶超标 · 建议保魂折算"],
    blocked: ["blocked", "规则或位阶受限 · 需先改编"],
  };

  const e = value => String(value ?? "").replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const ctx = () => window.StudioExtensions.getContext();
  const icon = name => StudioIcons.icon(name, 16);
  const action = (id, label, glyph, extra = "") =>
    `<button type="button" class="studio-action" data-action="${id}" ${extra}>${icon(glyph)}${e(label)}</button>`;
  const link = (url, label, glyph) => `<a class="studio-action" href="${e(url)}">${icon(glyph)}${e(label)}</a>`;
  const href = params => "/?" + ctx().query(params);
  const option = (value, label, selected = false) => `<option value="${e(value)}"${selected ? " selected" : ""}>${e(label)}</option>`;
  const tier = n => {
    const num = Number(n);
    if (!Number.isInteger(num) || num < 1 || num > 7) return "层级未记载";
    return MingdingCharacterDirectory.tierLabel(num).split(" · ")[0] || `第 ${num} 层级`;
  };
  const bucketOf = item => (item?.bucket === "persona" || item?.bucket === "combat")
    ? item.bucket
    : (Object.hasOwn(combatKinds, item?.kind) ? "combat" : "persona");
  const formatStateOf = item => {
    if (bucketOf(item) !== "combat") return "memo";
    if (item?.formatState === "formalized" || item?.formatState === "memo") return item.formatState;
    return item?.card && typeof item.card === "object" && Object.keys(item.card).length > 0 ? "formalized" : "memo";
  };
  const kindOptions = (bucket, selected) => {
    const map = bucket === "combat" ? combatKinds : personaKinds;
    const fallback = bucket === "combat" ? "skill" : "concept";
    const active = Object.hasOwn(map, selected) ? selected : fallback;
    return Object.entries(map).map(([k, v]) => option(k, v, k === active)).join("");
  };
  const tierOptions = selected => {
    const current = Number(selected);
    const valid = Number.isInteger(current) && current >= 1 && current <= 7 ? current : "";
    return option("", "不指定层级", valid === "")
      + Array.from({ length: 7 }, (_, i) => option(i + 1, tier(i + 1), i + 1 === valid)).join("");
  };

  function stripEjsTags(text) {
    let out = String(text ?? "");
    if (!out) return "";
    out = out.replace(/<%[-=]([\s\S]*?)%>/g, (match, _code, offset, full) => {
      const lineStart = full.lastIndexOf("\n", offset) + 1;
      const lineEnd = full.indexOf("\n", offset + match.length);
      const before = full.slice(lineStart, offset).trim();
      const after = full.slice(offset + match.length, lineEnd === -1 ? full.length : lineEnd).trim();
      return (before || after) ? "〔酒馆动态值〕" : "";
    });
    out = out.replace(/<%[\s\S]*?%>/g, "");
    out = out.replace(/<%_?[\s\S]*?_?%>/g, "");
    out = out.replace(/<%[\s\S]*$/g, "");
    out = out.replace(/%>/g, "");
    return out.replace(/[ \t]+$/gm, "").replace(/\n{3,}/g, "\n\n").trim();
  }

  function renderMarkdownInto(container, text) {
    if (!container) return;
    const raw = String(text ?? "");
    if (window.StudioReader?.render) {
      window.StudioReader.render(container, raw, { bodyFormat: "markdown" });
      return;
    }
    container.innerHTML = raw.split("\n").map(line => `<p>${e(line) || "&nbsp;"}</p>`).join("");
  }

  function flashButtonLabel(button, copiedText = "已复制", delay = 2200) {
    if (!button) return;
    if (!button.dataset.origHtml) button.dataset.origHtml = button.innerHTML;
    clearTimeout(button._ldFlashTimer);
    button.innerHTML = `${icon("spark")}${e(copiedText)}`;
    button.dataset.copied = "true";
    button._ldFlashTimer = setTimeout(() => {
      if (!button.isConnected) return;
      if (button.dataset.origHtml) button.innerHTML = button.dataset.origHtml;
      delete button.dataset.copied;
    }, delay);
  }

  function buildFormalizeDelegation(item) {
    const kindLabel = combatKinds[item.kind] || "战斗机制";
    const tierHint = item.source?.lifeTier ? `（意向层级：${tier(item.source.lifeTier)}）` : "（暂未指定目标生命层级）";
    const meta = [
      `- 灵感编号：${item.id}`,
      `- 标题：${item.name}`,
      `- 归类：${kindLabel}${tierHint}`,
      ...(item.tags?.length ? [`- 标签：${item.tags.join("、")}`] : []),
      ...(item.note ? [`- 备注：${item.note}`] : []),
    ];
    return [
      "请帮我把灵感抽屉里的这条战斗随手便笺，按现行官方协议细化为正式构筑卡：",
      ...meta,
      "",
      "【便笺原文】",
      String(item.content || "").trim(),
      "",
      "【执行要求】",
      "1. 请先只读查阅当前生效战斗协议（官方世界书 uid=42/49/50/62 及已挂载的扩展战斗协议），核对现行术语、标签与数值上限；",
      "2. 先与我商定目标生命层级、定位及核心机制取舍，再给出完整正式构筑方案；",
      `3. 确认后请将正式构筑卡存回编号 ${item.id} 的灵感，并保留标签与便笺原文。`,
    ].join("\n");
  }

  function call(path, body, params) {
    const send = () => ctx().request("lineage/" + path, { body, params });
    const scopes = path === "fork" || path === "drawer/to-dossier" || (path === "borrow/confirm" && body?.mode === "save") ? ["dossiers"]
      : ["milestone", "drawer/add", "drawer/delete", "drawer/update"].includes(path) ? ["lineage"] : null;
    return scopes && window.StudioSync ? StudioSync.withWrite(scopes, send) : send();
  }

  function renderCombatCard(item) {
    if (!item?.card) return "";
    return item.kind === "skill" || item.kind === "equipment"
      ? MingdingBuild.renderSkill(item.card, { compact: true, headingLevel: 3 })
      : MingdingBuild.renderAscension({ ...item.card, ascensionKind: combatKinds[item.kind] }, 3);
  }

  function announce(where, message) {
    const el = where?.querySelector?.("[data-notice]");
    if (el) el.textContent = message || "";
  }

  function modal(heading, body, parent = document.body, extraClass = "") {
    const el = document.createElement("dialog");
    el.className = `ld-dialog studio-glass-dialog${extraClass ? " " + extraClass : ""}`;
    el.setAttribute("aria-label", heading);
    el.innerHTML = `<header class="ld-dialog-head"><h2>${e(heading)}</h2><button type="button" data-close aria-label="关闭">×</button></header>
      <div class="ld-dialog-body">${body}</div><p role="status" data-notice></p>`;
    parent.append(el);
    el.querySelector("[data-close]").onclick = () => el.close();
    el.addEventListener("close", () => el.remove(), { once: true });
    el.showModal();
    StudioControls.enhanceSelects(el);
    return el;
  }

  function bindForm(el, submit) {
    const form = el.querySelector("form");
    if (!form) return;
    form.onsubmit = async event => {
      event.preventDefault();
      const btn = event.submitter || form.querySelector("[type=submit]");
      if (btn?.disabled) return;
      if (btn) btn.disabled = true;
      announce(el, "");
      try { await submit(new FormData(form), event.submitter); }
      catch (error) { announce(el, error.message || "操作失败，请重试。"); }
      finally { if (btn) btn.disabled = false; }
    };
  }

  async function copyPrompt(text, onStatus) {
    try {
      if (window.StudioControls?.copyText) {
        const res = await window.StudioControls.copyText(text);
        if (res?.ok !== false) {
          onStatus?.("已复制到剪贴板，直接粘贴给聊天助手即可。");
          return true;
        }
      }
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
        onStatus?.("已复制到剪贴板，直接粘贴给聊天助手即可。");
        return true;
      }
    } catch { /* fall back below */ }
    const area = document.createElement("textarea");
    area.value = text;
    area.style.cssText = "position:fixed;opacity:0;pointer-events:none";
    document.body.append(area);
    area.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch { ok = false; }
    area.remove();
    onStatus?.(ok ? "已复制到剪贴板，直接粘贴给聊天助手即可。" : "当前环境未开放剪贴板写入，请手动选中下方文本复制。");
    return ok;
  }

  const submitBtn = label => `<button class="studio-action ld-primary" type="submit">${icon("forward")}${e(label)}</button>`;
  const parseNotes = data => ({
    tags: String(data.get("tags") || "").split(/[、，,]/).map(x => x.trim()).filter(Boolean),
    note: String(data.get("note") || "").trim(),
  });
  const nodeLabel = n => [...new Set([n.name, n.branchName, n.label].filter(Boolean))].join(" · ");

  /* ---------- 1. 共享「版本与演化」工作区（演化树 + 窄屏卡片清单 + 全屏触控图 + 就地任意两节点对比） ---------- */
  const evoDateFormat = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });
  function formatEvoDate(value) {
    if (!value) return "";
    const parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? String(value) : evoDateFormat.format(parsed);
  }

  function preflightTone(pf) {
    if (!pf || typeof pf !== "object") return "";
    const red = Number(pf.protocolRed) || 0;
    const issues = red + (Number(pf.protocolYellow) || 0) + (Number(pf.consistencyCount) || 0) + (Number(pf.conflictCount) || 0);
    if (pf.status === "pass" || (pf.status && issues === 0)) return "green";
    if (red > 0 || pf.status === "red" || pf.status === "fail") return "red";
    if (issues > 0 || pf.status === "warn" || pf.status === "yellow") return "yellow";
    return "";
  }

  function preflightSummary(pf) {
    const tone = preflightTone(pf);
    if (!tone) return null;
    if (tone === "green") return { tone, label: "排雷通过", detail: "自动排雷通过，无越界或冲突项" };
    const parts = [];
    const red = Number(pf.protocolRed) || 0;
    const yellow = Number(pf.protocolYellow) || 0;
    const consistency = Number(pf.consistencyCount) || 0;
    const conflict = Number(pf.conflictCount) || 0;
    if (red) parts.push(`${red} 项越界`);
    if (yellow) parts.push(`${yellow} 项提醒`);
    if (consistency) parts.push(`${consistency} 项一致性`);
    if (conflict) parts.push(`${conflict} 项冲突`);
    const summary = parts.length ? parts.join(" · ") : "发现待关注项";
    return {
      tone,
      label: tone === "red" ? `排雷越界（${summary}）` : `排雷提醒（${summary}）`,
      detail: `自动排雷：${summary}`,
    };
  }

  function cleanEvolutionVersionLabel(raw) {
    let text = String(raw ?? "").trim();
    if (!text) return "";
    // 仅清理重复拼接在真实语义标签（如「修订 #1」「酒馆现装 · V4.7」）前的人为 v1.0 前缀
    text = text.replace(/^v1\.0\s*(?:[·•/|:\-—]+\s*)+(?=修订|酒馆|现装|V\d)/i, "").trim();
    return text;
  }

  function formatNodeOptionLabel(n) {
    if (!n) return "";
    const label = cleanEvolutionVersionLabel(n.label);
    if (isTavernNode(n)) {
      if (label && /酒馆|现装/.test(label)) {
        return [...new Set([n.name, label].filter(Boolean))].join(" · ");
      }
      return `[酒馆原版] ${[...new Set([n.name, label].filter(Boolean))].join(" · ") || "原件"}`;
    }
    const branch = n.branchName || (n.branchId === "main" ? "主线" : n.branchId) || "";
    const tag = n.current ? "（当前）" : "";
    const parts = [branch ? `[${branch}]` : "", n.name, label].filter(Boolean);
    return `${[...new Set(parts)].join(" · ")}${tag}`;
  }

  function isTavernNode(n) {
    return Boolean(n && (n.kind === "tavern" || String(n.id || "").startsWith("tavern:") || String(n.id || "").startsWith("tavern-version:")));
  }

  function computeEvolutionLayout(nodes, edges) {
    const present = new Set(nodes.map(n => n.id));
    const links = edges.filter(edge => present.has(edge.from) && present.has(edge.to));
    const incoming = new Map();
    const incomingEdges = new Map();
    for (const edge of links) {
      if (!incoming.has(edge.to)) incoming.set(edge.to, []);
      incoming.get(edge.to).push(edge.from);
      if (!incomingEdges.has(edge.to)) incomingEdges.set(edge.to, []);
      incomingEdges.get(edge.to).push(edge);
    }
    const ranks = new Map();
    function rank(id, seen = new Set()) {
      if (ranks.has(id)) return ranks.get(id);
      if (seen.has(id)) return 0;
      seen.add(id);
      const level = Math.max(0, ...(incoming.get(id) || []).map(p => rank(p, seen) + 1));
      seen.delete(id);
      ranks.set(id, level);
      return level;
    }
    const lanes = new Map(), positions = new Map(), occupied = new Map();
    const childCounts = new Map();
    for (const edge of links) {
      if (edge.kind === "version") {
        childCounts.set(edge.from, (childCounts.get(edge.from) || 0) + 1);
      }
    }
    const assignedChildLane = new Map();
    const chronological = [...nodes].sort((a, b) => rank(a.id) - rank(b.id) || Number(b.branchId === "main") - Number(a.branchId === "main"));
    for (const n of chronological) {
      const baseKey = JSON.stringify([n.dossierId || n.sourceRef || n.familyId, n.branchId, n.kind]);
      const incVersion = (incomingEdges.get(n.id) || []).find(edge => edge.kind === "version");
      let lane;
      if (incVersion && (childCounts.get(incVersion.from) || 0) > 1) {
        const parentPos = positions.get(incVersion.from);
        const siblingIndex = assignedChildLane.get(incVersion.from) || 0;
        assignedChildLane.set(incVersion.from, siblingIndex + 1);
        if (siblingIndex === 0 && parentPos) {
          lane = parentPos.lane;
        } else {
          const forkKey = `${baseKey}::fork::${incVersion.from}::${n.id}`;
          if (!lanes.has(forkKey)) lanes.set(forkKey, lanes.size);
          lane = lanes.get(forkKey);
        }
      } else if (incVersion && positions.has(incVersion.from)) {
        lane = positions.get(incVersion.from).lane;
      } else {
        if (!lanes.has(baseKey)) lanes.set(baseKey, lanes.size);
        lane = lanes.get(baseKey);
      }
      if (!occupied.has(lane)) occupied.set(lane, new Set());
      const parents = (incoming.get(n.id) || []).map(id => positions.get(id)).filter(Boolean);
      let col = Math.max(rank(n.id), ...parents.map(p => p.col + 1));
      while (occupied.get(lane).has(col)) col++;
      occupied.get(lane).add(col);
      positions.set(n.id, { lane, col, rank: rank(n.id) });
    }
    const columns = Math.max(0, ...Array.from(positions.values(), p => p.col)) + 1;
    const cardW = 186, cardH = 72;
    const colStep = 216, rowStep = 98;
    const padX = 24, padY = 20;
    const ordered = [...nodes].sort((a, b) => rank(a.id) - rank(b.id) || positions.get(a.id).lane - positions.get(b.id).lane);
    for (const n of ordered) {
      const pos = positions.get(n.id);
      pos.x = padX + pos.col * colStep;
      pos.y = padY + pos.lane * rowStep;
    }
    const width = Math.max(640, padX * 2 + (columns - 1) * colStep + cardW);
    const height = Math.max(124, padY * 2 + Math.max(0, lanes.size - 1) * rowStep + cardH);
    return { links, incomingEdges, positions, ordered, width, height, cardW, cardH };
  }

  function isCurrentEvolutionNode(n, { activeDossierId, activeBranchId, activeSourceRef } = {}) {
    if (!n) return false;
    return activeDossierId
      ? (n.dossierId === activeDossierId && (n.branchId || "main") === (activeBranchId || "main") && Boolean(n.current))
      : Boolean(activeSourceRef && n.sourceRef === activeSourceRef && isTavernNode(n));
  }

  function drawEvolutionTreeGraph(nodes, edges, {
    activeDossierId,
    activeBranchId,
    activeSourceRef,
    leftId,
    rightId,
    pickedNodeId = "",
    preflightByVersion,
  } = {}) {
    const { links, positions, width, height, cardW, cardH } = computeEvolutionLayout(nodes, edges);
    const paths = links.map(edge => {
      const a = positions.get(edge.from), b = positions.get(edge.to);
      const mid = (a.x + cardW + b.x) / 2;
      const d = `M ${a.x + cardW} ${a.y + cardH / 2} C ${mid} ${a.y + cardH / 2}, ${mid} ${b.y + cardH / 2}, ${b.x} ${b.y + cardH / 2}`;
      const edgeTitle = edge.kind === "fork"
        ? "派生新角色"
        : edge.kind === "branch"
          ? (edge.branchName ? `平行支线 · ${edge.branchName}` : "平行支线")
          : "版本演进";
      return `<path class="ld-edge" data-kind="${e(edge.kind)}" d="${d}"><title>${e(edgeTitle)}</title></path>`;
    }).join("");
    const short = (s, chars) => [...String(s || "")].length > chars ? [...s].slice(0, chars - 1).join("") + "…" : s;
    const cards = nodes.map(n => {
      const { x, y } = positions.get(n.id);
      const isCurrent = isCurrentEvolutionNode(n, { activeDossierId, activeBranchId, activeSourceRef });
      const isPicked = Boolean(pickedNodeId && n.id === pickedNodeId);
      const role = n.id === leftId && n.id === rightId ? "both" : n.id === leftId ? "left" : n.id === rightId ? "right" : "";
      const pf = n.preflight || (n.versionId && preflightByVersion?.get(n.versionId));
      const pfLevel = preflightTone(pf);
      const roleBadge = role === "left" ? "左" : role === "right" ? "右" : role === "both" ? "双" : "";
      const cleanLbl = cleanEvolutionVersionLabel(n.label);
      const branchTxt = n.branchName && (!cleanLbl || !cleanLbl.startsWith(n.branchName)) ? n.branchName : "";
      const detailLine = [branchTxt, cleanLbl].filter(Boolean).join(" · ");
      const full = `${nodeLabel(n)} · ${tier(n.lifeTier)}${isCurrent ? "（当前稿）" : ""}`;
      return `<g data-family-node="${e(n.id)}" role="button" tabindex="0" aria-label="${e(full)}" aria-pressed="${isPicked ? "true" : "false"}"
        transform="translate(${x} ${y})" data-current="${isCurrent ? "true" : "false"}" data-picked="${isPicked ? "true" : "false"}" data-kind="${e(n.kind || "")}"${role ? ` data-compare-role="${role}"` : ""}><title>${e(full)}</title>
        <rect class="ld-node-halo" x="-4" y="-4" width="${cardW + 8}" height="${cardH + 8}" rx="13"/>
        <rect class="ld-node-bg" width="${cardW}" height="${cardH}" rx="10"/>
        <circle class="ld-tier-dot" data-tier="${e(n.lifeTier)}" cx="14" cy="21" r="4"/>
        <text x="25" y="25" class="ld-node-name">${e(short(n.name, 9))}</text>
        ${isCurrent ? `<rect class="ld-current-pill" x="${cardW - (pfLevel ? 58 : 44)}" y="11" width="32" height="16" rx="8"/><text class="ld-current-text" x="${cardW - (pfLevel ? 42 : 28)}" y="22.5" text-anchor="middle">当前</text>` : ""}
        ${pfLevel ? `<circle class="ld-pf-dot" data-tone="${pfLevel}" cx="${cardW - 14}" cy="19" r="3.8"><title>${pfLevel === "green" ? "自动排雷通过" : "自动排雷有待关注项"}</title></circle>` : ""}
        ${roleBadge ? `<rect class="ld-role-pill" data-role="${role}" x="${cardW - 35}" y="46" width="25" height="17" rx="8.5"/><text class="ld-role-text" x="${cardW - 22.5}" y="58" text-anchor="middle">${roleBadge}</text>` : ""}
        <text x="14" y="44" class="ld-node-detail">${e(short(detailLine, 16))}</text>
        <text x="14" y="60" class="ld-node-caption">${e(tier(n.lifeTier))}</text>
      </g>`;
    }).join("");
    return {
      svg: `<svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="group" aria-label="角色版本演化树">${paths}${cards}</svg>`,
      width,
      height,
    };
  }

  const COMPACT_EVO_FOLD_THRESHOLD = 5;

  function planCompactEvolutionList(nodes, edges, {
    layoutInfo = null,
    activeDossierId = "",
    activeBranchId = "main",
    activeSourceRef = "",
    leftId = "",
    rightId = "",
    pickedNodeId = "",
    expanded = false,
  } = {}) {
    const list = Array.isArray(nodes) ? nodes : [];
    const layout = layoutInfo || computeEvolutionLayout(list, Array.isArray(edges) ? edges : []);
    if (!list.length) {
      return {
        entries: [],
        ordered: [],
        essentialIds: new Set(),
        totalCount: 0,
        visibleCount: 0,
        hiddenCount: 0,
        canFold: false,
        isFolded: false,
        threshold: COMPACT_EVO_FOLD_THRESHOLD,
      };
    }

    const branchSlotMap = new Map();
    const branchMetaById = new Map();
    for (const n of list) {
      const pos = layout.positions.get(n.id) || { lane: 0, col: 0, rank: 0 };
      const isOrigin = isTavernNode(n);
      const branchId = n.branchId || "main";
      const isSameDossier = !activeDossierId || !n.dossierId || n.dossierId === activeDossierId;
      const isMainBranch = !isOrigin && isSameDossier && branchId === "main";
      const isParallelBranch = !isOrigin && isSameDossier && branchId !== "main";
      const isForkDossier = !isOrigin && !isSameDossier;
      const groupOrder = isOrigin ? 0 : isMainBranch ? 1 : isParallelBranch ? 2 : 3;
      const indentLevel = (isOrigin || isMainBranch) ? 0 : isParallelBranch ? 1 : (branchId !== "main" ? 2 : 1);
      const branchTone = isOrigin ? "origin" : isMainBranch ? "main" : isParallelBranch ? "branch" : "fork";
      const branchGroupKey = `${n.dossierId || n.sourceRef || n.familyId || ""}::${branchId}::${isOrigin ? "tavern" : "evo"}`;
      let branchSlot = 0;
      if (isParallelBranch) {
        if (!branchSlotMap.has(branchGroupKey)) branchSlotMap.set(branchGroupKey, branchSlotMap.size % 3);
        branchSlot = branchSlotMap.get(branchGroupKey);
      }
      branchMetaById.set(n.id, {
        lane: pos.lane,
        col: pos.col,
        rank: pos.rank,
        isOrigin,
        isMainBranch,
        isParallelBranch,
        isForkDossier,
        groupOrder,
        indentLevel,
        branchTone,
        branchSlot,
        branchGroupKey,
      });
    }

    const ordered = [...list].sort((a, b) => {
      const ma = branchMetaById.get(a.id);
      const mb = branchMetaById.get(b.id);
      return ma.groupOrder - mb.groupOrder
        || ma.lane - mb.lane
        || ma.rank - mb.rank
        || ma.col - mb.col;
    });

    const present = new Set(ordered.map(n => n.id));
    const essentialIds = new Set();

    // 1. 酒馆原版或起始根节点
    const originNodes = ordered.filter(n => isTavernNode(n));
    if (originNodes.length) {
      for (const n of originNodes) essentialIds.add(n.id);
    } else {
      const rootNode = ordered.find(n => !(layout.incomingEdges.get(n.id) || []).length) || ordered[0];
      if (rootNode) essentialIds.add(rootNode.id);
    }

    // 2. 各分支最新节点与当前稿节点
    const byBranchGroup = new Map();
    for (const n of ordered) {
      const bm = branchMetaById.get(n.id);
      if (isCurrentEvolutionNode(n, { activeDossierId, activeBranchId, activeSourceRef })) {
        essentialIds.add(n.id);
      }
      if (bm.isOrigin) continue;
      if (!byBranchGroup.has(bm.branchGroupKey)) byBranchGroup.set(bm.branchGroupKey, []);
      byBranchGroup.get(bm.branchGroupKey).push(n);
    }
    for (const groupNodes of byBranchGroup.values()) {
      const tip = groupNodes.find(n => n.current) || groupNodes[groupNodes.length - 1];
      if (tip) essentialIds.add(tip.id);
    }

    // 3. 当前选中节点与左/右对比节点
    if (pickedNodeId && present.has(pickedNodeId)) essentialIds.add(pickedNodeId);
    if (leftId && present.has(leftId)) essentialIds.add(leftId);
    if (rightId && present.has(rightId)) essentialIds.add(rightId);

    // 4. 若核心关键卡不足 3 张，补充主线紧邻上一版，保持默认露出 3–5 张核心卡的黄金比例
    if (ordered.length > COMPACT_EVO_FOLD_THRESHOLD && essentialIds.size < 3) {
      const mainNodes = ordered.filter(n => branchMetaById.get(n.id)?.isMainBranch);
      if (mainNodes.length >= 2) {
        const prevMain = mainNodes[mainNodes.length - 2];
        if (prevMain && !essentialIds.has(prevMain.id) && essentialIds.size + 1 < ordered.length) {
          essentialIds.add(prevMain.id);
        }
      }
    }

    const totalCount = ordered.length;
    const hiddenCount = Math.max(0, totalCount - essentialIds.size);
    const canFold = totalCount > COMPACT_EVO_FOLD_THRESHOLD && hiddenCount > 0;
    const isFolded = canFold && !expanded;

    const entries = [];
    if (!isFolded) {
      for (const n of ordered) {
        entries.push({ type: "node", node: n, branch: branchMetaById.get(n.id) });
      }
      if (canFold && expanded) {
        entries.push({ type: "collapse-toggle", hiddenCount });
      }
    } else {
      let emittedPrimaryFold = false;
      let runCount = 0;
      let runIndent = 0;
      let runTone = "main";
      const flushRun = () => {
        if (!runCount) return;
        if (!emittedPrimaryFold) {
          entries.push({
            type: "expand-toggle",
            hiddenCount,
            segmentCount: runCount,
            indentLevel: runIndent,
            branchTone: runTone,
          });
          emittedPrimaryFold = true;
        } else {
          entries.push({
            type: "omitted-gap",
            hiddenCount,
            segmentCount: runCount,
            indentLevel: runIndent,
            branchTone: runTone,
          });
        }
        runCount = 0;
      };
      for (const n of ordered) {
        const bm = branchMetaById.get(n.id);
        if (essentialIds.has(n.id)) {
          flushRun();
          entries.push({ type: "node", node: n, branch: bm });
        } else {
          if (!runCount) {
            runIndent = bm.indentLevel;
            runTone = bm.branchTone;
          }
          runCount += 1;
        }
      }
      flushRun();
    }

    return {
      entries,
      ordered,
      essentialIds,
      totalCount,
      visibleCount: isFolded ? essentialIds.size : totalCount,
      hiddenCount,
      canFold,
      isFolded,
      threshold: COMPACT_EVO_FOLD_THRESHOLD,
    };
  }

  function createEvolutionCanvasControls(viewport, world, percent, getTopInset = null) {
    const min = 0.45, max = 2.4;
    const view = { x: 0, y: 0, scale: 1 };
    const pointers = new Map();
    let autoFit = true;
    let dragged = false;
    let suppressClick = false;
    let dragOrigin = null;

    function draw() {
      world.style.transform = `translate(${view.x}px, ${view.y}px) scale(${view.scale})`;
      if (percent) percent.textContent = `${Math.round(view.scale * 100)}%`;
    }

    function fit(bounds) {
      if (!bounds || !viewport.clientWidth || !viewport.clientHeight) return;
      const insetX = 20;
      const topInset = typeof getTopInset === "function" ? Math.max(20, Number(getTopInset()) || 20) : 20;
      const bottomInset = 36;
      const bw = Math.max(1, bounds.width);
      const bh = Math.max(1, bounds.height);
      const availW = Math.max(1, viewport.clientWidth - insetX * 2);
      const availH = Math.max(1, viewport.clientHeight - topInset - bottomInset);
      view.scale = Math.min(1.15, Math.max(0.35, Math.min(availW / bw, availH / bh)));
      view.x = (viewport.clientWidth - bw * view.scale) / 2;
      view.y = topInset + (availH - bh * view.scale) / 2;
      autoFit = true;
      draw();
    }

    function zoom(factor, anchor, next = anchor) {
      const requested = view.scale * factor;
      const scale = factor <= 1 && view.scale < min ? view.scale : Math.min(max, Math.max(min, requested));
      const ratio = scale / view.scale;
      view.x = next.x - (anchor.x - view.x) * ratio;
      view.y = next.y - (anchor.y - view.y) * ratio;
      view.scale = scale;
      autoFit = false;
      draw();
    }

    function zoomCentered(factor) {
      zoom(factor, { x: viewport.clientWidth / 2, y: viewport.clientHeight / 2 });
    }

    function point(event) {
      const box = viewport.getBoundingClientRect();
      return { x: event.clientX - box.left, y: event.clientY - box.top };
    }

    function pinch() {
      const [a, b] = pointers.values();
      return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, distance: Math.hypot(a.x - b.x, a.y - b.y) };
    }

    function beginDrag(trusted) {
      dragged = suppressClick = true;
      viewport.dataset.panning = "";
      if (trusted) {
        for (const id of pointers.keys()) {
          try { viewport.setPointerCapture(id); } catch { /* ignore synthetic pointers */ }
        }
      }
    }

    viewport.addEventListener("dragstart", event => event.preventDefault());
    viewport.addEventListener("pointerdown", event => {
      if (event.button !== 0 || pointers.size === 2) return;
      const position = point(event);
      if (!pointers.size) {
        dragged = suppressClick = false;
        dragOrigin = position;
      }
      pointers.set(event.pointerId, position);
      if (pointers.size === 2) beginDrag(event.isTrusted);
    });
    viewport.addEventListener("pointermove", event => {
      if (!pointers.has(event.pointerId)) return;
      const current = point(event);
      if (pointers.size === 2) {
        const before = pinch();
        pointers.set(event.pointerId, current);
        const after = pinch();
        zoom(after.distance / Math.max(before.distance, 1), before, after);
        return;
      }
      const previous = dragged ? pointers.get(event.pointerId) : dragOrigin;
      pointers.set(event.pointerId, current);
      if (!previous) return;
      const dx = current.x - previous.x, dy = current.y - previous.y;
      if (!dragged && Math.hypot(dx, dy) <= 6) return;
      if (!dragged) beginDrag(event.isTrusted);
      view.x += dx;
      view.y += dy;
      autoFit = false;
      draw();
    });
    for (const type of ["pointerup", "pointercancel", "lostpointercapture", "pointerleave"]) {
      viewport.addEventListener(type, event => {
        if (type === "lostpointercapture" && event.target !== viewport) return;
        if (type === "pointerleave" && dragged) return;
        pointers.delete(event.pointerId);
        if (!pointers.size) delete viewport.dataset.panning;
      });
    }
    viewport.addEventListener("click", event => {
      if (!suppressClick || event.detail === 0) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      suppressClick = false;
    }, true);
    viewport.addEventListener("wheel", event => {
      event.preventDefault();
      const delta = event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? viewport.clientHeight : 1);
      zoom(Math.exp(-delta * 0.0025), point(event));
    }, { passive: false });

    return {
      fit,
      zoomCentered,
      isFitted: () => autoFit,
      endGesture() {
        pointers.clear();
        delete viewport.dataset.panning;
        dragged = suppressClick = false;
      },
    };
  }

  function nodeJumpHref(n) {
    if (n.dossierId) {
      return href({
        dossier: n.dossierId,
        branch: n.branchId && n.branchId !== "main" ? n.branchId : undefined,
        tab: "evolution",
        version: !n.current && n.versionId ? n.versionId : undefined,
      });
    }
    if (n.sourceRef) return href({ sourceRef: n.sourceRef, panelFrom: "entry" });
    return null;
  }

  function renderTextDiffChapters(textDiff, onlyChanged) {
    const chapters = Array.isArray(textDiff) ? textDiff : [];
    const statusLabels = { added: "新增章节", removed: "移除章节", changed: "有改动", unchanged: "无变化" };
    const visible = onlyChanged ? chapters.filter(ch => ch.status !== "unchanged") : chapters;
    if (!chapters.length) {
      return '<p class="ld-empty">两节点均暂无可对照的设定正文。</p>';
    }
    if (!visible.length) {
      return '<div class="ld-evo-identical" role="status">两节点设定正文完全一致，没有任何文字差异。</div>';
    }
    return visible.map(ch => {
      const status = ch.status || "unchanged";
      const hunks = Array.isArray(ch.hunks) ? ch.hunks : [];
      let lineRows = "";
      if (hunks.length) {
        lineRows = hunks.flatMap(hunk => {
          const type = hunk.type || "equal";
          const prefix = type === "insert" ? "+" : type === "delete" ? "−" : " ";
          const lines = Array.isArray(hunk.lines) ? hunk.lines : (typeof hunk.text === "string" ? hunk.text.split("\n") : []);
          return lines.map(line => `<div class="ld-diff-line" data-type="${e(type)}"><span class="ld-diff-sign" aria-hidden="true">${prefix}</span><code>${e(line)}</code></div>`);
        }).join("");
      } else {
        const fallbackText = status === "removed" ? ch.leftText : ch.rightText ?? ch.leftText;
        const type = status === "added" ? "insert" : status === "removed" ? "delete" : "equal";
        const prefix = type === "insert" ? "+" : type === "delete" ? "−" : " ";
        lineRows = String(fallbackText || "").split("\n").map(line =>
          `<div class="ld-diff-line" data-type="${type}"><span class="ld-diff-sign" aria-hidden="true">${prefix}</span><code>${e(line)}</code></div>`
        ).join("");
      }
      return `<article class="ld-diff-chapter" data-status="${e(status)}">
        <header class="ld-diff-chapter-head">
          <h4>${e(ch.heading || "正文")}</h4>
          <span class="ld-diff-status-pill" data-status="${e(status)}">${e(statusLabels[status] || status)}</span>
        </header>
        <div class="ld-diff-lines" tabindex="0">${lineRows || '<div class="ld-diff-line" data-type="equal"><code>（空）</code></div>'}</div>
      </article>`;
    }).join("");
  }

  async function mountEvolutionWorkspace(container, {
    dossier,
    dossierId,
    branchId = "main",
    sourceRef,
    characterName,
    linkedDossier,
    versionId,
    request: customRequest,
    isInstalledView = false,
    signal: externalSignal = null,
  } = {}) {
    if (!container) return null;
    const mountController = new AbortController();
    const mountSignal = externalSignal ? AbortSignal.any([externalSignal, mountController.signal]) : mountController.signal;
    const req = customRequest || ctx().request;
    const activeDossierId = dossierId || linkedDossier?.dossierId || "";
    const activeBranchId = branchId || linkedDossier?.branchId || "main";
    const displayName = dossier?.name || characterName || linkedDossier?.name || "角色";
    const localVersions = Array.isArray(dossier?.versions) ? dossier.versions : [];
    const versionMetaById = new Map(localVersions.filter(v => v?.version_id).map(v => [v.version_id, v]));
    const preflightByVersion = new Map(localVersions.filter(v => v?.version_id && v.preflight).map(v => [v.version_id, v.preflight]));

    const origin = dossier?.lineage_origin;
    let originBadge = "";
    if (origin) {
      const originLabel = `派生自 ${origin.source_name || "未知来源"}${origin.source_label ? ` · ${origin.source_label}` : ""}`;
      const originUrl = origin.source_dossier_id
        ? href({
            dossier: origin.source_dossier_id,
            branch: origin.source_branch_id && origin.source_branch_id !== "main" ? origin.source_branch_id : undefined,
            tab: "evolution",
            version: origin.source_version_id || undefined,
          })
        : origin.source_ref ? href({ sourceRef: origin.source_ref, panelFrom: "entry" }) : "";
      originBadge = `<div class="ld-origin-badge">${icon("branch")}<span>${e(originLabel)}</span>${originUrl ? `<a class="studio-action" href="${e(originUrl)}">回到来源档案</a>` : ""}</div>`;
    }

    const directions = Array.isArray(dossier?.directions) ? dossier.directions : [];
    let branchBar = "";
    if (!isInstalledView && directions.length >= 2) {
      branchBar = `<div class="ld-branch-bar" role="group" aria-label="创作分支">
        <span class="ld-branch-label">创作分支</span>
        ${directions.map(dir => `<a class="studio-action ld-branch-pill" href="${e(href({ dossier: activeDossierId, branch: dir.id !== "main" ? dir.id : undefined, tab: "evolution" }))}"${dir.id === activeBranchId ? ' aria-current="page"' : ""}>${icon("branch")}${e(dir.name)}</a>`).join("")}
      </div>`;
    } else if (!isInstalledView && directions.length === 1) {
      branchBar = `<p class="ld-branch-single">${icon("branch")}<span>当前分支：${e(directions[0]?.name || "主线")}</span></p>`;
    }

    const reviseHref = linkedDossier?.dossierId
      ? href({
          dossier: linkedDossier.dossierId,
          branch: linkedDossier.branchId && linkedDossier.branchId !== "main" ? linkedDossier.branchId : undefined,
        })
      : "";

    const headerActions = isInstalledView
      ? (reviseHref ? `<a class="studio-action ld-primary" href="${e(reviseHref)}">${icon("pencil")}基于当前现装继续修订</a>` : "")
      : "";

    const isEventSubject = (dossier?.kind === "event") || Boolean(dossier?.event_graph);
    const subjectLabel = isEventSubject ? "事件" : "角色";
    const parallelBranchHint = !isInstalledView && activeDossierId
      ? `<p class="ld-branch-tip">如需在同一${subjectLabel}下另开平行分支${isEventSubject ? "" : "或派生独立新角色"}，可在聊天中直接说明方向与命名。</p>`
      : "";

    container.innerHTML = `<div class="ld-evo-workspace">
      <div class="ld-version-lineage-head">
        <div>
          <h2>${icon("branch")}版本与演化</h2>
          <p class="ld-sub">${isInstalledView
            ? "查看当前现装角色与其本地修订分支的演化脉络，点击任意节点原地只读预览内容，或任选两节点就地对照差异。"
            : "追踪从原版到各分支与历史版本的演进轨迹，点击任意节点原地只读预览正文与设定快照、对比差异或切回此版（切换当前生效指针）。"}</p>
          ${parallelBranchHint}
        </div>
        ${headerActions ? `<div class="ld-actions">${headerActions}</div>` : ""}
      </div>
      ${originBadge}
      ${branchBar}
      <div data-evo-tree-slot><p class="ld-empty" role="status">正在读取${subjectLabel}演化树…</p></div>
      <div data-evo-compare-slot></div>
      <div data-evo-timeline-slot></div>
    </div>`;

    const workspaceEl = container.querySelector(".ld-evo-workspace");

    const treeSlot = container.querySelector("[data-evo-tree-slot]");
    const compareSlot = container.querySelector("[data-evo-compare-slot]");
    const timelineSlot = container.querySelector("[data-evo-timeline-slot]");

    function canRestoreVersion(n) {
      if (isInstalledView || !activeDossierId || !n || isTavernNode(n)) return false;
      if (n.kind !== "dossier" || !n.versionId) return false;
      if (n.dossierId !== activeDossierId || (n.branchId || "main") !== activeBranchId) return false;
      return !n.current;
    }

    function openRestoreConfirmModal(targetVersionId, meta = {}) {
      if (!targetVersionId || !activeDossierId) return;
      const versionRec = versionMetaById.get(targetVersionId) || {};
      const verLabel = cleanEvolutionVersionLabel(meta.label || versionRec.edit_version) || "历史版本";
      const verReason = String(meta.reason || versionRec.reason || "").trim();
      const verTime = formatEvoDate(meta.createdAt || versionRec.created_at);
      const el = modal(`切回此版 · ${verLabel}`, `
        <p class="ld-origin">${icon("history")}<span>${e(displayName)} · ${e(verLabel)}${verTime ? `（${e(verTime)}）` : ""}</span></p>
        ${verReason ? `<p class="ld-restore-reason"><strong>版本说明：</strong>${e(verReason)}</p>` : ""}
        <p class="ld-hint">确认将当前生效指针切回 <strong>${e(verLabel)}</strong>？（切换当前生效指针，不新增假版本号，后续枝梢完整保留随时可切回。）</p>
        <footer>
          <button type="button" class="studio-action" data-restore-cancel>取消</button>
          <button type="button" class="studio-action ld-primary" data-restore-confirm>${icon("reset")}确认切回此版</button>
        </footer>`, document.body, "ld-restore-dialog");
      const cancelBtn = el.querySelector("[data-restore-cancel]");
      const confirmBtn = el.querySelector("[data-restore-confirm]");
      cancelBtn?.addEventListener("click", () => el.close());
      confirmBtn?.addEventListener("click", async () => {
        if (confirmBtn.disabled) return;
        confirmBtn.disabled = true;
        if (cancelBtn) cancelBtn.disabled = true;
        announce(el, "正在切换当前生效指针…");
        try {
          let expectedRevision = dossier?.revision;
          if (expectedRevision == null) {
            const latest = await req("dossier", { params: { dossierId: activeDossierId, branchId: activeBranchId } });
            expectedRevision = latest?.revision;
          }
          const operationId = globalThis.crypto?.randomUUID
            ? globalThis.crypto.randomUUID()
            : `restore-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
          const body = {
            dossierId: activeDossierId,
            branchId: activeBranchId,
            action: "rollback",
            data: { versionId: targetVersionId },
            expectedRevision,
            operationId,
          };
          const perform = () => req("record", { body });
          const runLocked = () => (window.navigator?.locks
            ? window.navigator.locks.request(`mingding.edition:${activeDossierId}`, perform)
            : perform());
          const result = window.StudioSync
            ? await window.StudioSync.withWrite(["dossiers", "lineage"], runLocked)
            : await runLocked();
          const noticeMessage = `已切回此版：${result?.version || verLabel}（切换当前生效指针，不新增假版本号，后续枝梢完整保留随时可切回）。`;
          try {
            window.sessionStorage?.setItem(`mingding.edition:${activeDossierId}:${activeBranchId}:notice`, noticeMessage);
          } catch { /* ignore private mode */ }
          el.close();
          const destination = new URL(location.href);
          destination.searchParams.delete("version");
          if (destination.href === location.href) location.reload();
          else location.assign(destination.href);
        } catch (error) {
          confirmBtn.disabled = false;
          if (cancelBtn) cancelBtn.disabled = false;
          const msg = error?.status === 409
            ? "档案已在别处更新，请刷新页面后重新确认再切回。"
            : (error?.message || "切回历史版本失败，请稍后重试。");
          announce(el, msg);
        }
      });
    }

    function canForkVersion(n) {
      if (isInstalledView || !activeDossierId || !n || isTavernNode(n)) return false;
      if (n.kind !== "dossier" || !n.versionId) return false;
      return n.dossierId === activeDossierId && (n.branchId || "main") === activeBranchId;
    }

    function openForkFromVersionModal(targetVersionId, meta = {}) {
      if (!targetVersionId || !activeDossierId) return;
      const versionRec = versionMetaById.get(targetVersionId) || {};
      const verLabel = cleanEvolutionVersionLabel(meta.label || versionRec.edit_version) || "历史版本";
      const defaultName = `${verLabel} 分支`;
      const el = modal(`从此版新建分支 · ${verLabel}`, `
        <p class="ld-origin">${icon("branch")}<span>${e(displayName)} · 基于 ${e(verLabel)} 建立平行分支</span></p>
        <form class="ld-fields" data-fork-form>
          <label>新分支名称<input name="branchName" maxlength="160" required value="${e(defaultName)}"></label>
          <footer>
            <button type="button" class="studio-action" data-fork-cancel>取消</button>
            <button type="submit" class="studio-action ld-primary" data-fork-confirm>${icon("branch")}创建平行分支</button>
          </footer>
        </form>`, document.body, "ld-fork-dialog");
      const cancelBtn = el.querySelector("[data-fork-cancel]");
      const confirmBtn = el.querySelector("[data-fork-confirm]");
      const form = el.querySelector("[data-fork-form]");
      cancelBtn?.addEventListener("click", () => el.close());
      form?.addEventListener("submit", async event => {
        event.preventDefault();
        if (confirmBtn.disabled) return;
        const branchName = String(form.elements.branchName?.value || "").trim();
        if (!branchName) {
          announce(el, "请填写新分支名称。");
          return;
        }
        confirmBtn.disabled = true;
        if (cancelBtn) cancelBtn.disabled = true;
        announce(el, "正在从所选历史节点创建分支…");
        try {
          let expectedRevision = dossier?.revision;
          if (expectedRevision == null) {
            const latest = await req("dossier", { params: { dossierId: activeDossierId, branchId: activeBranchId } });
            expectedRevision = latest?.revision;
          }
          const operationId = globalThis.crypto?.randomUUID
            ? globalThis.crypto.randomUUID()
            : `fork-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
          const body = {
            dossierId: activeDossierId,
            branchId: activeBranchId,
            action: "fork",
            data: { name: branchName, versionId: targetVersionId },
            expectedRevision,
            operationId,
          };
          const perform = () => req("record", { body });
          const runLocked = () => (window.navigator?.locks
            ? window.navigator.locks.request(`mingding.edition:${activeDossierId}`, perform)
            : perform());
          const result = window.StudioSync
            ? await window.StudioSync.withWrite(["dossiers", "lineage"], runLocked)
            : await runLocked();
          el.close();
          const newBranch = result?.branchId || "";
          const destination = new URL(location.href);
          destination.searchParams.delete("version");
          if (newBranch) destination.searchParams.set("branch", newBranch);
          if (destination.href === location.href) location.reload();
          else location.assign(destination.href);
        } catch (error) {
          confirmBtn.disabled = false;
          if (cancelBtn) cancelBtn.disabled = false;
          const msg = error?.status === 409
            ? "档案已在别处更新，请刷新页面后重新确认再建分支。"
            : (error?.message || "创建分支失败，请稍后重试。");
          announce(el, msg);
        }
      });
    }

    const treeParams = activeDossierId
      ? { dossierId: activeDossierId, familyOnly: "1" }
      : sourceRef ? { sourceRef, familyOnly: "1" } : null;
    if (!treeParams) {
      treeSlot.innerHTML = "";
      return;
    }

    let tree;
    try {
      tree = await req("lineage/tree", { params: treeParams });
    } catch (error) {
      if (treeSlot.isConnected) treeSlot.innerHTML = `<p class="ld-empty">${e(error?.message || "暂时无法读取演化树。")}</p>`;
      return;
    }
    if (!treeSlot.isConnected) return;
    const rawNodes = Array.isArray(tree?.nodes) ? tree.nodes : [];
    const rawEdges = Array.isArray(tree?.edges) ? tree.edges : [];
    if (!rawNodes.length) {
      treeSlot.innerHTML = '<p class="ld-empty">当前档案尚未形成多节点演化记录；保存新版本或创建平行分支后，这里会呈现完整演化树。</p>';
      return;
    }

    function parseVersionOrderNumber(item, fallbackIdx) {
      const text = String(item?.edit_version || "");
      const m = text.match(/(\d+)/);
      return m ? Number(m[1]) : fallbackIdx;
    }
    const localVersionsDesc = (() => {
      if (localVersions.length <= 1) return [...localVersions];
      const first = localVersions[0];
      const last = localVersions[localVersions.length - 1];
      const firstTime = Date.parse(first?.created_at || "") || 0;
      const lastTime = Date.parse(last?.created_at || "") || 0;
      const firstNum = parseVersionOrderNumber(first, 0);
      const lastNum = parseVersionOrderNumber(last, localVersions.length - 1);
      const isDescending = (firstTime && lastTime && firstTime !== lastTime)
        ? firstTime > lastTime
        : firstNum >= lastNum;
      return isDescending ? [...localVersions] : [...localVersions].reverse();
    })();
    const activeVersionId = String(dossier?.active_version_id || localVersionsDesc[0]?.version_id || "").trim();
    const versionParents = dossier?.version_parents && typeof dossier.version_parents === "object"
      ? dossier.version_parents
      : null;

    // 同步后端生效指针（active_version_id）与真实分叉父子边（version_parents），向下兼容无此字段的旧档
    const nodes = rawNodes.map(item => {
      if (
        activeDossierId
        && activeVersionId
        && item.kind === "dossier"
        && item.dossierId === activeDossierId
        && (item.branchId || "main") === activeBranchId
        && item.versionId
      ) {
        return { ...item, current: item.versionId === activeVersionId };
      }
      return { ...item };
    });

    let edges = rawEdges.map(edge => ({ ...edge }));
    if (activeDossierId && versionParents) {
      const sameBranchNodes = nodes.filter(
        n => n.kind === "dossier" && n.dossierId === activeDossierId && (n.branchId || "main") === activeBranchId && n.versionId,
      );
      const sameBranchNodeIds = new Set(sameBranchNodes.map(n => n.id));
      const nodeByVid = new Map(sameBranchNodes.map(n => [n.versionId, n]));
      const rebuilt = [];
      for (const n of sameBranchNodes) {
        const pVid = versionParents[n.versionId];
        if (pVid && nodeByVid.has(pVid) && pVid !== n.versionId) {
          rebuilt.push({ from: nodeByVid.get(pVid).id, to: n.id, kind: "version" });
        }
      }
      if (rebuilt.length) {
        edges = [
          ...edges.filter(edge => !(edge.kind === "version" && sameBranchNodeIds.has(edge.from) && sameBranchNodeIds.has(edge.to))),
          ...rebuilt,
        ];
      }
    }

    const byId = new Map(nodes.map(n => [n.id, n]));
    const tavernNode = nodes.find(n => isTavernNode(n));
    const currentNode = nodes.find(n => activeDossierId && n.dossierId === activeDossierId && (n.branchId || "main") === activeBranchId && n.current)
      || nodes.find(n => n.current)
      || nodes[nodes.length - 1];
    const dossierVersions = nodes.filter(n => n.dossierId === activeDossierId && (n.branchId || "main") === activeBranchId);
    const currentParentVid = (versionParents && currentNode?.versionId) ? versionParents[currentNode.versionId] : null;
    const prevVersionNode = (currentParentVid && dossierVersions.find(n => n.versionId === currentParentVid))
      || (dossierVersions.length >= 2 ? dossierVersions[dossierVersions.length - 2] : null);
    const urlVersionNode = versionId
      ? nodes.find(n => n.versionId === versionId && (!activeDossierId || n.dossierId === activeDossierId))
      : null;

    let leftId = (tavernNode && tavernNode.id !== currentNode?.id)
      ? tavernNode.id
      : (prevVersionNode && prevVersionNode.id !== currentNode?.id)
        ? prevVersionNode.id
        : (nodes.find(n => n.id !== currentNode?.id)?.id || nodes[0].id);
    let rightId = currentNode?.id || nodes[nodes.length - 1].id;
    let onlyChanged = true;
    let pickedNodeId = urlVersionNode?.id || "";
    let compactTreeExpanded = false;
    let lastCompareData = null;
    let compareController = null;
    const snapshotCache = new Map();
    const snapshotErrorById = new Map();
    let loadingSnapshotId = "";
    let snapshotController = null;

    const layoutInfo = computeEvolutionLayout(nodes, edges);

    function resolveNodeMeta(n) {
      const localMeta = n?.versionId ? versionMetaById.get(n.versionId) : null;
      const pf = n?.preflight || localMeta?.preflight || (n?.versionId && preflightByVersion.get(n.versionId)) || null;
      const pfInfo = preflightSummary(pf);
      const rawReason = String(n?.reason || localMeta?.reason || "").trim();
      const rawLabel = cleanEvolutionVersionLabel(n?.label || localMeta?.edit_version || "");
      const reason = rawReason && rawReason !== rawLabel ? rawReason : "";
      const createdAt = formatEvoDate(n?.createdAt || localMeta?.created_at || "");
      const isCurrent = isCurrentEvolutionNode(n, { activeDossierId, activeBranchId, activeSourceRef: sourceRef });
      const role = n.id === leftId && n.id === rightId ? "both" : n.id === leftId ? "left" : n.id === rightId ? "right" : "";
      const detailHref = nodeJumpHref(n);
      const restorable = canRestoreVersion(n);
      const forkable = canForkVersion(n);
      const edgeHint = (() => {
        const inc = layoutInfo.incomingEdges.get(n.id) || [];
        if (!inc.length) return isTavernNode(n) ? "只读原件起点" : "起始版本";
        const firstEdge = inc[0];
        const parentNode = byId.get(firstEdge.from);
        const parentLabel = parentNode ? (isTavernNode(parentNode) ? "酒馆原版" : (parentNode.label || parentNode.name)) : "";
        if (firstEdge.kind === "fork") return parentLabel ? `派生自 ${parentLabel}` : "派生新角色";
        if (firstEdge.kind === "branch") return parentLabel ? `分叉自 ${parentLabel}` : "平行支线";
        return parentLabel ? `承接自 ${parentLabel}` : "版本演进";
      })();
      return {
        pfInfo,
        reason,
        rawLabel,
        createdAt,
        isCurrent,
        role,
        detailHref,
        restorable,
        forkable,
        edgeHint,
      };
    }

    function renderNodeActionButtons(n, meta) {
      const roleLeft = meta.role === "left" || meta.role === "both";
      const roleRight = meta.role === "right" || meta.role === "both";
      return `${nodes.length >= 2 ? `<button type="button" class="studio-action" data-set-compare-side="left" data-node-id="${e(n.id)}" aria-pressed="${roleLeft ? "true" : "false"}">${icon("compare")}设为左对比</button>
        <button type="button" class="studio-action" data-set-compare-side="right" data-node-id="${e(n.id)}" aria-pressed="${roleRight ? "true" : "false"}">${icon("compare")}设为右对比</button>` : ""}
        ${meta.restorable ? `<button type="button" class="studio-action ld-restore-btn" data-version-restore="${e(n.versionId)}" data-node-id="${e(n.id)}">${icon("reset")}切回此版</button>` : ""}`;
    }

    function summarizeSnapshotCombatAndEvent(snap) {
      if (!snap || typeof snap !== "object") return "";
      const draft = snap.structured_draft && typeof snap.structured_draft === "object" ? snap.structured_draft : null;
      const evGraph = snap.event_graph && typeof snap.event_graph === "object" ? snap.event_graph : null;
      const chunks = [];

      if (draft && Object.keys(draft).length) {
        const lifeTier = draft.lifeTier ?? draft["生命层级"] ?? snap.life_tier ?? null;
        const level = draft.level ?? draft["等级"] ?? null;
        const attrs = draft.attributes || draft["属性"] || {};
        const resources = draft.resources || draft["资源"] || {};
        const skills = Array.isArray(draft.skills) ? draft.skills : (Array.isArray(draft["技能"]) ? draft["技能"] : []);
        const gears = Array.isArray(draft.equipment) ? draft.equipment
          : (Array.isArray(draft.gears) ? draft.gears : (Array.isArray(draft["装备"]) ? draft["装备"] : []));
        const ascensions = Array.isArray(draft.ascensions) ? draft.ascensions : [];
        const headBits = [];
        if (lifeTier) headBits.push(tier(lifeTier));
        if (level != null && level !== "") headBits.push(`Lv.${level}`);
        if (skills.length) headBits.push(`${skills.length} 项技能`);
        if (gears.length) headBits.push(`${gears.length} 件装备`);
        if (ascensions.length) headBits.push(`${ascensions.length} 项登神`);

        const attrEntries = Object.entries(attrs || {})
          .map(([k, v]) => {
            const val = (v && typeof v === "object") ? (v.total ?? v.value ?? v.base) : v;
            return val != null && val !== "" ? `${k} ${val}` : "";
          })
          .filter(Boolean);
        const resEntries = Object.entries(resources || {})
          .map(([k, v]) => {
            const val = (v && typeof v === "object") ? (v.max ?? v.base ?? v.current) : v;
            return val != null && val !== "" ? `${String(k).toUpperCase()} ${val}` : "";
          })
          .filter(Boolean);
        const skillNames = skills.map(s => String(s?.name || s?.["名称"] || "").trim()).filter(Boolean).slice(0, 8);
        const gearNames = gears.map(g => String(g?.name || g?.["名称"] || "").trim()).filter(Boolean).slice(0, 6);

        if (headBits.length || attrEntries.length || resEntries.length || skillNames.length || gearNames.length) {
          chunks.push(`<div class="ld-snap-card">
            <div class="ld-snap-card-title">${icon("crest")}<span>面板与构筑快照</span>${headBits.length ? `<small>${e(headBits.join(" · "))}</small>` : ""}</div>
            ${attrEntries.length ? `<p class="ld-snap-stat-line"><strong>五维</strong><span>${e(attrEntries.join(" · "))}</span></p>` : ""}
            ${resEntries.length ? `<p class="ld-snap-stat-line"><strong>资源</strong><span>${e(resEntries.join(" · "))}</span></p>` : ""}
            ${skillNames.length ? `<p class="ld-snap-stat-line"><strong>技能</strong><span>${e(skillNames.join("、"))}${skills.length > skillNames.length ? ` 等 ${skills.length} 项` : ""}</span></p>` : ""}
            ${gearNames.length ? `<p class="ld-snap-stat-line"><strong>持有</strong><span>${e(gearNames.join("、"))}${gears.length > gearNames.length ? ` 等 ${gears.length} 件` : ""}</span></p>` : ""}
          </div>`);
        }
      }

      if (evGraph) {
        const evNodes = Array.isArray(evGraph.nodes) ? evGraph.nodes : [];
        const evEdges = Array.isArray(evGraph.edges) ? evGraph.edges : [];
        const stageTitles = evNodes.map(item => String(item?.title || item?.label || item?.name || "").trim()).filter(Boolean).slice(0, 8);
        chunks.push(`<div class="ld-snap-card">
          <div class="ld-snap-card-title">${icon("branch")}<span>事件分支快照</span><small>${evNodes.length} 个节点 · ${evEdges.length} 条分支</small></div>
          ${stageTitles.length ? `<p class="ld-snap-stat-line"><strong>阶段节点</strong><span>${e(stageTitles.join(" → "))}${evNodes.length > stageTitles.length ? " …" : ""}</span></p>` : ""}
        </div>`);
      }

      return chunks.join("");
    }

    async function loadNodeSnapshot(n) {
      if (!n || !n.id) return null;
      if (snapshotCache.has(n.id)) return snapshotCache.get(n.id);
      if (loadingSnapshotId === n.id) return null;

      snapshotController?.abort();
      snapshotController = new AbortController();
      const signal = AbortSignal.any([mountSignal, snapshotController.signal]);
      loadingSnapshotId = n.id;
      snapshotErrorById.delete(n.id);
      paintTree();

      try {
        let data = null;
        if (n.kind === "dossier" && n.dossierId && n.versionId) {
          data = await req("version", {
            params: { dossierId: n.dossierId, versionId: n.versionId, branchId: n.branchId || "main" },
            signal,
          });
        } else if (isTavernNode(n) && n.sourceRef) {
          const src = await req("source", { params: { refId: n.sourceRef, offset: 0 }, signal });
          const readingSections = src?.readingView?.sections
            || src?.readingArrangement?.readingView?.sections
            || [];
          let readableBody = "";
          if (Array.isArray(readingSections) && readingSections.length) {
            readableBody = readingSections
              .map(sec => {
                const head = stripEjsTags(sec?.heading || "");
                const body = stripEjsTags(sec?.text || "");
                if (head && body) return `## ${head}\n${body}`;
                if (head) return `## ${head}`;
                return body;
              })
              .filter(Boolean)
              .join("\n\n");
          }
          if (!readableBody) {
            readableBody = stripEjsTags(src?.content || src?.text || "");
          }
          data = {
            reading_markdown: readableBody,
            formal_markdown: readableBody,
            edit_version: n.label || "酒馆原件",
            reason: "酒馆只读原件",
            isTavern: true,
          };
        } else {
          const cleanFallback = stripEjsTags(n.summary || n.reason || "");
          data = {
            reading_markdown: cleanFallback,
            formal_markdown: cleanFallback,
            edit_version: n.label || "历史节点",
            reason: String(n.reason || n.summary || ""),
          };
        }
        if (signal.aborted) return null;
        snapshotCache.set(n.id, data);
        return data;
      } catch (err) {
        if (signal.aborted) return null;
        snapshotErrorById.set(n.id, err?.message || "暂时无法读取该版本的只读快照。");
        return null;
      } finally {
        if (loadingSnapshotId === n.id) loadingSnapshotId = "";
        if (!signal.aborted && treeSlot.isConnected) paintTree();
      }
    }

    function renderPickedSnapshotPanel(n, meta) {
      if (!n) return "";
      const snap = snapshotCache.get(n.id);
      const errMsg = snapshotErrorById.get(n.id);
      const isLoading = loadingSnapshotId === n.id;
      let bodyHtml = "";
      if (isLoading) {
        bodyHtml = '<p class="ld-empty" role="status">正在读取该版本的完整只读快照…</p>';
      } else if (errMsg) {
        bodyHtml = `<p class="ld-empty">${e(errMsg)}</p>`;
      } else if (snap) {
        const metaSummaryHtml = summarizeSnapshotCombatAndEvent(snap);
        const rawText = stripEjsTags(snap.reading_markdown || snap.formal_markdown || "");
        bodyHtml = `${metaSummaryHtml}
          <div class="ld-snap-prose-wrap">
            <div class="ld-snap-prose-head">
              <span>完整设定正文</span>
              ${rawText ? `<small>约 ${rawText.length} 字</small>` : ""}
            </div>
            <div class="ld-snap-prose" data-evo-snap-prose>${rawText ? "" : '<p class="ld-empty">此版本暂无文字正文。</p>'}</div>
          </div>`;
      } else {
        bodyHtml = '<p class="ld-empty">正在准备版本快照…</p>';
      }

      return `<section class="ld-evo-snapshot-panel" data-evo-snapshot-panel data-snapshot-node-id="${e(n.id)}" role="region" aria-label="历史版本只读预览">
        <header class="ld-evo-snapshot-head">
          <div class="ld-evo-snapshot-title">
            ${icon("book")}
            <strong>只读查看 · ${e(formatNodeOptionLabel(n))}</strong>
            ${meta.isCurrent
              ? '<span class="ld-evo-current-tag">当前生效</span>'
              : '<span class="ld-evo-readonly-tag">只读预览 · 未切换当前生效版</span>'}
          </div>
          ${meta.detailHref ? `<a class="studio-action" href="${e(meta.detailHref)}">${icon("external")}在档案页打开</a>` : ""}
        </header>
        <div class="ld-evo-snapshot-body">${bodyHtml}</div>
      </section>`;
    }

    function renderNodeMetaBlock(n, meta) {
      const roleLabel = meta.role === "left" ? "左对比" : meta.role === "right" ? "右对比" : meta.role === "both" ? "左右同选" : "";
      return `<div class="ld-evo-node-details">
        <div class="ld-evo-node-info">
          <span class="ld-tier-dot-chip" data-tier="${e(n.lifeTier)}" aria-hidden="true"></span>
          <strong>${e(formatNodeOptionLabel(n))}</strong>
          <span class="ld-evo-meta-chip">${e(tier(n.lifeTier))}</span>
          ${meta.isCurrent ? '<span class="ld-evo-current-tag">当前稿</span>' : ""}
          ${roleLabel ? `<span class="ld-evo-role-tag" data-role="${e(meta.role)}">${e(roleLabel)}</span>` : ""}
          ${meta.pfInfo ? `<span class="ld-evo-pf-tag" data-tone="${e(meta.pfInfo.tone)}" title="${e(meta.pfInfo.detail)}">${e(meta.pfInfo.label)}</span>` : ""}
        </div>
        <div class="ld-evo-node-subline">
          ${meta.reason ? `<span class="ld-evo-node-reason">${e(meta.reason)}</span>` : `<span class="ld-evo-node-reason ld-muted">${e(meta.edgeHint)}</span>`}
          ${meta.createdAt ? `<span class="ld-evo-node-time">${icon("history")}${e(meta.createdAt)}</span>` : ""}
        </div>
      </div>`;
    }

    function renderCompactTreeList() {
      const plan = planCompactEvolutionList(nodes, edges, {
        layoutInfo,
        activeDossierId,
        activeBranchId,
        activeSourceRef: sourceRef,
        leftId,
        rightId,
        pickedNodeId,
        expanded: compactTreeExpanded,
      });
      const hasMultiBranch = plan.ordered.some(n => {
        const bId = n.branchId || "main";
        return (!isTavernNode(n) && bId !== "main") || (activeDossierId && n.dossierId && n.dossierId !== activeDossierId);
      });
      const shortBranchText = (s, max = 6) => ([...String(s || "")].length > max ? `${[...String(s)].slice(0, max - 1).join("")}…` : String(s || ""));
      return `<ol class="ld-compact-tree" data-folded="${plan.isFolded ? "true" : "false"}" data-total-nodes="${plan.totalCount}" aria-label="角色版本演化清单">${plan.entries.map(entry => {
        if (entry.type === "expand-toggle") {
          return `<li class="ld-compact-fold-row" data-fold-kind="expand" data-indent="${entry.indentLevel}" data-branch-tone="${e(entry.branchTone)}">
            <button type="button" class="ld-compact-fold-btn" data-compact-fold-toggle="expand" aria-expanded="false">
              <span>展开其余 ${entry.hiddenCount} 个历史版本 ▾</span>
            </button>
          </li>`;
        }
        if (entry.type === "omitted-gap") {
          return `<li class="ld-compact-fold-row is-secondary" data-fold-kind="omitted" data-indent="${entry.indentLevel}" data-branch-tone="${e(entry.branchTone)}">
            <button type="button" class="ld-compact-fold-btn is-subtle" data-compact-fold-toggle="expand" aria-expanded="false">
              <span>已收折 ${entry.segmentCount} 个早期版本 · 展开全部 ▾</span>
            </button>
          </li>`;
        }
        if (entry.type === "collapse-toggle") {
          return `<li class="ld-compact-fold-row" data-fold-kind="collapse">
            <button type="button" class="ld-compact-fold-btn is-collapse" data-compact-fold-toggle="collapse" aria-expanded="true">
              <span>收起早期版本 ▴</span>
            </button>
          </li>`;
        }

        const n = entry.node;
        const bm = entry.branch;
        const meta = resolveNodeMeta(n);
        const isPicked = Boolean(pickedNodeId && n.id === pickedNodeId);
        const roleLabel = meta.role === "left" ? "左A" : meta.role === "right" ? "右B" : meta.role === "both" ? "双侧" : "";
        const rawBranchName = isTavernNode(n)
          ? "原版"
          : (n.branchName || (n.branchId === "main" ? "主线" : n.branchId) || "");
        const showBranchPill = isTavernNode(n) || bm.isParallelBranch || bm.isForkDossier || hasMultiBranch;
        const branchPill = showBranchPill && rawBranchName ? shortBranchText(rawBranchName) : "";
        const cleanLabel = cleanEvolutionVersionLabel(n.label);
        const titleText = isTavernNode(n)
          ? ([...new Set([n.name, cleanLabel].filter(Boolean))].join(" · ") || "酒馆原件")
          : `${cleanLabel || n.name || "版本"}${n.name && n.name !== displayName ? ` · ${n.name}` : ""}`;
        const summaryLine = bm.isParallelBranch
          ? [meta.edgeHint, meta.reason].filter(Boolean).join(" · ")
          : (meta.reason || "");
        return `<li class="ld-compact-node" data-node-item="${e(n.id)}" data-current="${meta.isCurrent ? "true" : "false"}" data-picked="${isPicked ? "true" : "false"}" data-selected="${isPicked ? "true" : "false"}" data-kind="${e(n.kind || "")}" data-indent="${bm.indentLevel}" data-branch-tone="${e(bm.branchTone)}" data-branch-slot="${bm.branchSlot}">
          <span class="ld-compact-rail-dot" data-tier="${e(n.lifeTier)}" aria-hidden="true"></span>
          <div class="ld-compact-card">
            <button type="button" class="ld-compact-trigger" data-family-node="${e(n.id)}" aria-expanded="${isPicked ? "true" : "false"}" aria-pressed="${isPicked ? "true" : "false"}">
              <div class="ld-compact-head">
                <span class="ld-compact-title-group">
                  <span class="ld-compact-title">${e(titleText)}</span>
                  ${branchPill ? `<span class="ld-compact-branch" data-tone="${e(bm.branchTone)}">${e(branchPill)}</span>` : ""}
                </span>
                <span class="ld-compact-badges">
                  ${meta.isCurrent ? '<span class="ld-evo-current-tag">当前</span>' : ""}
                  ${roleLabel ? `<span class="ld-evo-role-tag" data-role="${e(meta.role)}">${e(roleLabel)}</span>` : ""}
                  ${meta.pfInfo ? `<span class="ld-compact-pf-dot" data-tone="${e(meta.pfInfo.tone)}" title="${e(meta.pfInfo.label)}" aria-label="${e(meta.pfInfo.label)}"></span>` : ""}
                </span>
              </div>
              ${!isPicked && summaryLine ? `<p class="ld-compact-summary">${e(summaryLine)}</p>` : ""}
            </button>
            ${isPicked ? `<div class="ld-compact-actions" role="region" aria-label="节点详情与快捷操作">
              <p class="ld-compact-full-reason">${e(meta.reason || meta.edgeHint)}</p>
              <div class="ld-compact-detail-meta">
                <span class="ld-compact-tier"><span class="ld-tier-dot-chip" data-tier="${e(n.lifeTier)}" aria-hidden="true"></span>${e(tier(n.lifeTier))}</span>
                ${rawBranchName ? `<span>${e(rawBranchName)}</span>` : ""}
                ${meta.createdAt ? `<time>${e(meta.createdAt)}</time>` : ""}
              </div>
              ${meta.pfInfo ? `<p class="ld-compact-pf-detail" data-tone="${e(meta.pfInfo.tone)}">${e(meta.pfInfo.detail)}</p>` : ""}
              <div class="ld-actions">${renderNodeActionButtons(n, meta)}</div>
            </div>` : ""}
          </div>
        </li>`;
      }).join("")}</ol>`;
    }

    function paintTimelineFold() {
      if (!timelineSlot) return;
      if (isInstalledView || !localVersions.length) {
        timelineSlot.innerHTML = "";
        return;
      }
      const currentVid = activeVersionId || localVersionsDesc[0]?.version_id;
      const rows = localVersionsDesc.map(item => {
        const vid = item.version_id;
        const isCurrent = vid === currentVid;
        const pfInfo = preflightSummary(item.preflight);
        const matchNode = nodes.find(n => n.versionId === vid && (!activeDossierId || n.dossierId === activeDossierId))
          || nodes.find(n => String(n.id).endsWith(`:${vid}`));
        return `<li class="ld-timeline-row" data-current="${isCurrent ? "true" : "false"}">
          <div class="ld-timeline-main">
            ${pfInfo ? `<span class="ld-timeline-pf-dot" data-tone="${e(pfInfo.tone)}" title="${e(pfInfo.detail)}" aria-label="${e(pfInfo.detail)}"></span>` : '<span class="ld-timeline-pf-dot" data-tone="none" aria-hidden="true"></span>'}
            <div class="ld-timeline-copy">
              <div class="ld-timeline-title-row">
                <strong>${e(cleanEvolutionVersionLabel(item.edit_version) || "历史版本")}</strong>
                ${isCurrent ? '<span class="ld-evo-current-tag">当前生效</span>' : ""}
                ${item.reason ? `<span class="ld-timeline-reason">${e(item.reason)}</span>` : ""}
              </div>
              <span class="ld-timeline-time">${e(formatEvoDate(item.created_at) || "时间未记载")}${pfInfo ? ` · ${e(pfInfo.label)}` : ""}</span>
            </div>
          </div>
          <div class="ld-actions ld-timeline-actions">
            ${matchNode ? `<button type="button" class="studio-action" data-timeline-preview="${e(matchNode.id)}">${icon("book")}只读预览</button>` : ""}
            ${matchNode && nodes.length >= 2 ? `<button type="button" class="studio-action" data-timeline-compare="left" data-node-id="${e(matchNode.id)}">左对比</button>
              <button type="button" class="studio-action" data-timeline-compare="right" data-node-id="${e(matchNode.id)}">右对比</button>` : ""}
            ${!isCurrent ? `<button type="button" class="studio-action ld-restore-btn" data-version-restore="${e(vid)}">${icon("reset")}切回此版</button>` : ""}
          </div>
        </li>`;
      }).join("");
      timelineSlot.innerHTML = `<details class="ld-version-timeline-fold">
        <summary>${icon("history")}<span>查看全部历史时间线（${localVersions.length} 版）</span></summary>
        <div class="ld-timeline-body">
          <ul class="ld-timeline-list">${rows}</ul>
        </div>
      </details>`;
    }

    /* ---------- 全屏触控演化图弹窗（看齐 character-relations.js） ---------- */
    let fsDialog = null;
    let fsCanvas = null;
    let fsWorld = null;
    let fsDrawer = null;
    let fsDrawerBody = null;
    let fsNotice = null;
    let fsGraphSize = { width: layoutInfo.width, height: layoutInfo.height };
    let fsOuterScroll = null;
    let fsReturnFocusEl = null;

    function syncFullscreenContent() {
      if (!fsDialog || !fsWorld) return;
      const rendered = drawEvolutionTreeGraph(nodes, edges, {
        activeDossierId,
        activeBranchId,
        activeSourceRef: sourceRef,
        leftId,
        rightId,
        pickedNodeId,
        preflightByVersion,
      });
      fsGraphSize = { width: rendered.width, height: rendered.height };
      fsWorld.innerHTML = rendered.svg;
      const picked = pickedNodeId ? byId.get(pickedNodeId) : null;
      if (picked && fsDrawer && fsDrawerBody) {
        const meta = resolveNodeMeta(picked);
        fsDrawer.hidden = false;
        fsDrawerBody.innerHTML = `${renderNodeMetaBlock(picked, meta)}
          <div class="ld-actions ld-fs-drawer-actions">${renderNodeActionButtons(picked, meta)}</div>`;
      } else if (fsDrawer) {
        fsDrawer.hidden = true;
      }
    }

    function ensureFullscreenDialog() {
      if (fsDialog && fsDialog.isConnected) return fsDialog;
      const dialog = document.createElement("dialog");
      dialog.className = "ld-evo-fullscreen-dialog studio-glass-dialog";
      dialog.setAttribute("aria-label", "完整角色演化图");
      dialog.innerHTML = `<header class="ld-fs-head">
          <div class="ld-fs-title-wrap">
            <h3>${icon("network")}<span>完整角色演化图</span></h3>
            <div class="ld-legend" aria-label="连线图例"><span><i></i>版本演进</span><span><i></i>平行支线</span><span><i></i>派生角色</span></div>
          </div>
          <div class="ld-fs-tools" role="group" aria-label="演化图缩放与关闭">
            <span class="ld-fs-scale" data-fs-scale>100%</span>
            <button type="button" class="ld-fs-ctrl" data-fs-zoom-out aria-label="缩小" data-tooltip="缩小">${icon("minus")}</button>
            <button type="button" class="ld-fs-ctrl" data-fs-fit aria-label="适应居中" data-tooltip="适应居中">${icon("fit")}</button>
            <button type="button" class="ld-fs-ctrl" data-fs-zoom-in aria-label="放大" data-tooltip="放大">${icon("plus")}</button>
            <button type="button" class="ld-fs-ctrl" data-fs-close aria-label="关闭演化图" data-tooltip="关闭">${icon("close")}</button>
          </div>
        </header>
        <div class="ld-fs-viewport" data-fs-viewport>
          <div class="ld-fs-world" data-fs-world></div>
          <p class="ld-fs-hint">拖动平移 · 滚轮或双指缩放 · 点击节点查看与操作 · 0 适应居中</p>
        </div>
        <section class="ld-fs-drawer" data-fs-drawer hidden aria-label="选中节点操作抽屉">
          <button type="button" class="ld-fs-drawer-close" data-fs-drawer-close aria-label="收起节点详情">${icon("close")}</button>
          <div class="ld-fs-drawer-body" data-fs-drawer-body></div>
        </section>
        <p class="ld-fs-notice" data-fs-notice role="status"></p>`;
      (document.body || workspaceEl).append(dialog);

      const headEl = dialog.querySelector(".ld-fs-head");
      const viewport = dialog.querySelector("[data-fs-viewport]");
      const world = dialog.querySelector("[data-fs-world]");
      const scaleEl = dialog.querySelector("[data-fs-scale]");
      fsWorld = world;
      fsDrawer = dialog.querySelector("[data-fs-drawer]");
      fsDrawerBody = dialog.querySelector("[data-fs-drawer-body]");
      fsNotice = dialog.querySelector("[data-fs-notice]");
      fsCanvas = createEvolutionCanvasControls(viewport, world, scaleEl, () => (headEl?.offsetHeight || 56) + 18);
      const fit = () => fsCanvas.fit(fsGraphSize);

      dialog.querySelector("[data-fs-zoom-out]").addEventListener("click", () => fsCanvas.zoomCentered(1 / 1.22));
      dialog.querySelector("[data-fs-zoom-in]").addEventListener("click", () => fsCanvas.zoomCentered(1.22));
      dialog.querySelector("[data-fs-fit]").addEventListener("click", fit);
      dialog.querySelector("[data-fs-close]").addEventListener("click", () => dialog.close());
      dialog.querySelector("[data-fs-drawer-close]").addEventListener("click", () => {
        pickedNodeId = "";
        paintTree();
        syncFullscreenContent();
      });

      viewport.addEventListener("dblclick", event => {
        if (!event.target.closest("[data-family-node]")) fit();
      });
      dialog.addEventListener("click", event => {
        const restoreBtn = event.target.closest("[data-version-restore]");
        if (restoreBtn) {
          const vid = restoreBtn.dataset.versionRestore;
          const n = restoreBtn.dataset.nodeId ? byId.get(restoreBtn.dataset.nodeId) : null;
          dialog.close();
          openRestoreConfirmModal(vid, n || {});
          return;
        }
        const sideBtn = event.target.closest("[data-set-compare-side]");
        if (sideBtn) {
          const side = sideBtn.dataset.setCompareSide;
          const id = sideBtn.dataset.nodeId;
          if (side === "left") leftId = id;
          else rightId = id;
          if (fsNotice) {
            const label = formatNodeOptionLabel(byId.get(id) || {});
            fsNotice.textContent = `已将「${label}」设为${side === "left" ? "左对比基线" : "右对比目标"}，关闭弹窗即可查看对照结果。`;
          }
          runCompare();
          syncFullscreenContent();
          return;
        }
        const nodeEl = event.target.closest("[data-family-node]");
        if (nodeEl) {
          pickedNodeId = nodeEl.dataset.familyNode;
          paintTree();
          syncFullscreenContent();
        }
      });
      dialog.addEventListener("keydown", event => {
        if (event.target.matches("[data-family-node]") && ["Enter", " "].includes(event.key)) {
          event.preventDefault();
          pickedNodeId = event.target.dataset.familyNode;
          paintTree();
          syncFullscreenContent();
          return;
        }
        if (event.ctrlKey || event.metaKey || event.altKey) return;
        if (event.key === "+" || event.key === "=") fsCanvas.zoomCentered(1.22);
        else if (event.key === "-") fsCanvas.zoomCentered(1 / 1.22);
        else if (event.key === "0") fit();
        else return;
        event.preventDefault();
      });
      dialog.addEventListener("close", () => {
        fsCanvas.endGesture();
        if (fsNotice) fsNotice.textContent = "";
        if (fsOuterScroll) {
          for (const [ancestor, left, top] of fsOuterScroll.elements) ancestor.scrollTo({ left, top, behavior: "instant" });
          window.scrollTo({ left: fsOuterScroll.x, top: fsOuterScroll.y, behavior: "instant" });
        }
        fsReturnFocusEl?.focus({ preventScroll: true });
      });

      let fsObserver = null;
      if (typeof ResizeObserver === "function") {
        fsObserver = new ResizeObserver(() => {
          if (!workspaceEl.isConnected) fsObserver.disconnect();
          else if (dialog.open && fsCanvas.isFitted()) fit();
        });
        fsObserver.observe(viewport);
      }

      mountSignal.addEventListener("abort", () => {
        fsObserver?.disconnect();
        if (dialog.open) dialog.close();
        dialog.remove();
      }, { once: true });

      fsDialog = dialog;
      return dialog;
    }

    function openFullscreenEvolutionModal(openerEl) {
      fsReturnFocusEl = openerEl || null;
      fsOuterScroll = { x: window.scrollX, y: window.scrollY, elements: [] };
      for (let ancestor = openerEl?.parentElement; ancestor && ancestor !== document.documentElement; ancestor = ancestor.parentElement) {
        if (ancestor.scrollLeft || ancestor.scrollTop) fsOuterScroll.elements.push([ancestor, ancestor.scrollLeft, ancestor.scrollTop]);
      }
      const dialog = ensureFullscreenDialog();
      syncFullscreenContent();
      dialog.showModal();
      fsCanvas.fit(fsGraphSize);
    }

    function paintTree() {
      const picked = pickedNodeId ? byId.get(pickedNodeId) : null;
      const pickedMeta = picked ? resolveNodeMeta(picked) : null;
      const graphRendered = drawEvolutionTreeGraph(nodes, edges, {
        activeDossierId,
        activeBranchId,
        activeSourceRef: sourceRef,
        leftId,
        rightId,
        pickedNodeId,
        preflightByVersion,
      });
      treeSlot.innerHTML = `<div class="ld-family-box">
        <div class="ld-family-box-head">
          <div class="ld-family-head-main">
            <h3>${subjectLabel}演化树 <small>共 ${nodes.length} 个节点</small></h3>
            <div class="ld-legend" aria-label="连线图例"><span><i></i>版本演进</span><span><i></i>平行支线</span><span><i></i>派生角色</span></div>
          </div>
          <button type="button" class="studio-action ld-fullscreen-open" data-evo-fullscreen-open aria-haspopup="dialog">${icon("network")}<span>查看完整演化图</span></button>
        </div>
        <div class="ld-graph ld-family-graph">${graphRendered.svg}</div>
        <div class="ld-compact-tree-wrap">${renderCompactTreeList()}</div>
        ${picked && pickedMeta ? `<div class="ld-evo-node-bar" role="region" aria-label="已选节点详情与操作">
          ${renderNodeMetaBlock(picked, pickedMeta)}
          <div class="ld-actions">
            ${renderNodeActionButtons(picked, pickedMeta)}
            <button type="button" class="studio-action ld-evo-clear-pick" data-clear-pick aria-label="收起节点详情" title="收起">×</button>
          </div>
        </div>${renderPickedSnapshotPanel(picked, pickedMeta)}` : '<p class="ld-family-hint">点击任意版本节点，可原地只读预览该版本的完整正文与面板快照、设为左/右对比或切回此版。</p>'}
      </div>`;
      if (picked) {
        const snap = snapshotCache.get(picked.id);
        if (snap) {
          const proseHost = treeSlot.querySelector("[data-evo-snap-prose]");
          const rawText = stripEjsTags(snap.reading_markdown || snap.formal_markdown || "");
          if (proseHost && rawText) renderMarkdownInto(proseHost, rawText);
        } else if (loadingSnapshotId !== picked.id && !snapshotErrorById.has(picked.id)) {
          loadNodeSnapshot(picked);
        }
      }
      if (fsDialog?.open) syncFullscreenContent();
    }

    function paintCompareResult(resultHost) {
      if (!lastCompareData || !resultHost) return;
      const res = lastCompareData;
      const chapters = Array.isArray(res.textDiff) ? res.textDiff : [];
      const added = chapters.filter(c => c.status === "added").length;
      const changed = chapters.filter(c => c.status === "changed").length;
      const removed = chapters.filter(c => c.status === "removed").length;
      const statBits = [
        added ? `+${added} 新增章节` : "",
        changed ? `~${changed} 改动章节` : "",
        removed ? `−${removed} 移除章节` : "",
      ].filter(Boolean);
      const summaryText = typeof res.summary === "string" ? res.summary : "";
      const hasBuild = Boolean(res.buildDiff?.hasBuild && res.buildDiff?.board?.plans?.length >= 2);
      resultHost.innerHTML = `<div class="ld-evo-compare-summary">
          <span class="ld-evo-pair-title"><strong>${e(res.left?.label || formatNodeOptionLabel(byId.get(leftId) || {}))}</strong>
            <span aria-hidden="true">→</span>
            <strong>${e(res.right?.label || formatNodeOptionLabel(byId.get(rightId) || {}))}</strong></span>
          <span class="ld-evo-stat-chips">${statBits.length ? statBits.map(b => `<span>${e(b)}</span>`).join("") : "<span>正文无差异</span>"}</span>
          ${summaryText ? `<p class="ld-evo-summary-note">${e(summaryText)}</p>` : ""}
        </div>
        <section class="ld-evo-text-section" aria-label="设定正文差异">
          ${renderTextDiffChapters(chapters, onlyChanged)}
        </section>
        ${hasBuild ? `<section class="ld-evo-build-section" aria-label="构筑演化差异">
          <h4 class="ld-evo-subhead">${icon("crest")}构筑演化差异</h4>
          <div data-evo-build-host></div>
        </section>` : ""}`;
      if (hasBuild && window.MingdingBuild?.mount) {
        const buildHost = resultHost.querySelector("[data-evo-build-host]");
        window.MingdingBuild.mount(buildHost, res.buildDiff.board, {
          compliance: res.buildDiff.compliance,
          diff: res.buildDiff.diff,
          initialView: "compare",
          initialLeft: 0,
          initialRight: 1,
          initialSection: "panel",
          layout: "split",
          hideProtocol: true,
          signal: compareController?.signal,
        });
      }
    }

    async function runCompare() {
      if (nodes.length < 2) {
        compareSlot.innerHTML = '<section class="ld-evo-compare"><p class="ld-empty">保存多个历史版本、平行分支或绑定酒馆原版后，即可在此任选两节点就地对比差异。</p></section>';
        return;
      }
      compareController?.abort();
      compareController = new AbortController();
      const signal = AbortSignal.any([mountSignal, compareController.signal]);
      paintTree();
      const canOriginalPreset = Boolean(tavernNode && currentNode && tavernNode.id !== currentNode.id);
      const canPrevPreset = Boolean(prevVersionNode && currentNode && prevVersionNode.id !== currentNode.id);
      compareSlot.innerHTML = `<section class="ld-evo-compare" aria-label="就地任意两节点对比">
        <header class="ld-evo-compare-head">
          <div>
            <h3>${icon("compare")}就地版本对比</h3>
            <p class="ld-sub">同页对照任意两版正文${isEventSubject ? "与分支脉络" : "与战斗构筑"}的演进差异，无需跳离当前${subjectLabel}页。</p>
          </div>
          <div class="ld-evo-presets">
            ${canOriginalPreset ? `<button type="button" class="studio-action" data-evo-preset="original" aria-pressed="${leftId === tavernNode.id && rightId === currentNode.id}">原版 vs 当前</button>` : ""}
            ${canPrevPreset ? `<button type="button" class="studio-action" data-evo-preset="prev" aria-pressed="${leftId === prevVersionNode.id && rightId === currentNode.id}">上一版 vs 当前</button>` : ""}
          </div>
        </header>
        <div class="ld-evo-compare-controls">
          <label class="ld-evo-select-wrap"><span>基线（左）</span>
            <select data-evo-left>${nodes.map(n => option(n.id, formatNodeOptionLabel(n), n.id === leftId)).join("")}</select>
          </label>
          <button type="button" class="studio-action ld-evo-swap-btn" data-evo-swap aria-label="交换左右对比节点" title="交换左右">${icon("compare")}</button>
          <label class="ld-evo-select-wrap"><span>对照（右）</span>
            <select data-evo-right>${nodes.map(n => option(n.id, formatNodeOptionLabel(n), n.id === rightId)).join("")}</select>
          </label>
          <label class="ld-evo-only-changed">
            <input type="checkbox" data-evo-only-changed${onlyChanged ? " checked" : ""}>
            <span>只看变动章节</span>
          </label>
        </div>
        <div class="ld-evo-compare-result" data-evo-result><p class="ld-empty" role="status">正在比对两节点正文与构筑差异…</p></div>
      </section>`;
      StudioControls.enhanceSelects(compareSlot);

      const resultHost = compareSlot.querySelector("[data-evo-result]");
      compareSlot.querySelector("[data-evo-left]")?.addEventListener("change", event => {
        leftId = event.target.value;
        runCompare();
      });
      compareSlot.querySelector("[data-evo-right]")?.addEventListener("change", event => {
        rightId = event.target.value;
        runCompare();
      });
      compareSlot.querySelector("[data-evo-swap]")?.addEventListener("click", () => {
        [leftId, rightId] = [rightId, leftId];
        runCompare();
      });
      compareSlot.querySelector("[data-evo-only-changed]")?.addEventListener("change", event => {
        onlyChanged = event.target.checked;
        paintCompareResult(resultHost);
      });
      compareSlot.querySelectorAll("[data-evo-preset]").forEach(btn => {
        btn.addEventListener("click", () => {
          if (btn.dataset.evoPreset === "original" && tavernNode && currentNode) {
            leftId = tavernNode.id;
            rightId = currentNode.id;
            runCompare();
          } else if (btn.dataset.evoPreset === "prev" && prevVersionNode && currentNode) {
            leftId = prevVersionNode.id;
            rightId = currentNode.id;
            runCompare();
          }
        });
      });

      try {
        const res = await req("lineage/evolution-compare", {
          body: { leftNodeId: leftId, rightNodeId: rightId, ...(activeDossierId ? { dossierId: activeDossierId } : {}) },
          signal,
        });
        if (signal.aborted || !resultHost.isConnected) return;
        lastCompareData = res;
        paintCompareResult(resultHost);
      } catch (error) {
        if (signal.aborted || !resultHost.isConnected) return;
        resultHost.innerHTML = `<p class="error" role="alert">${e(error?.message || "节点对比失败，请稍后重试。")}</p>`;
      }
    }

    mountSignal.addEventListener("abort", () => {
      compareController?.abort();
      snapshotController?.abort();
    }, { once: true });

    treeSlot.addEventListener("click", event => {
      const foldToggle = event.target.closest("[data-compact-fold-toggle]");
      if (foldToggle) {
        compactTreeExpanded = foldToggle.dataset.compactFoldToggle === "expand";
        paintTree();
        return;
      }
      const openFsBtn = event.target.closest("[data-evo-fullscreen-open]");
      if (openFsBtn) {
        openFullscreenEvolutionModal(openFsBtn);
        return;
      }
      const clearBtn = event.target.closest("[data-clear-pick]");
      if (clearBtn) {
        pickedNodeId = "";
        paintTree();
        return;
      }
      const restoreBtn = event.target.closest("[data-version-restore]");
      if (restoreBtn) {
        const vid = restoreBtn.dataset.versionRestore;
        const node = restoreBtn.dataset.nodeId ? byId.get(restoreBtn.dataset.nodeId) : null;
        openRestoreConfirmModal(vid, node || {});
        return;
      }
      const sideBtn = event.target.closest("[data-set-compare-side]");
      if (sideBtn) {
        const side = sideBtn.dataset.setCompareSide;
        const id = sideBtn.dataset.nodeId;
        if (side === "left") leftId = id;
        else rightId = id;
        runCompare();
        compareSlot.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth", block: "nearest" });
        return;
      }
      const nodeEl = event.target.closest("[data-family-node]");
      if (nodeEl) {
        const nextId = nodeEl.dataset.familyNode;
        const isCompactTrigger = nodeEl.classList.contains("ld-compact-trigger");
        pickedNodeId = (isCompactTrigger && pickedNodeId === nextId) ? "" : nextId;
        paintTree();
      }
    }, { signal: mountSignal });
    treeSlot.addEventListener("keydown", event => {
      if (event.target.matches("[data-family-node]") && !event.target.matches("button") && ["Enter", " "].includes(event.key)) {
        event.preventDefault();
        pickedNodeId = event.target.dataset.familyNode;
        paintTree();
      }
    }, { signal: mountSignal });

    timelineSlot.addEventListener("click", event => {
      const previewBtn = event.target.closest("[data-timeline-preview]");
      if (previewBtn) {
        const id = previewBtn.dataset.timelinePreview;
        if (id && byId.has(id)) {
          pickedNodeId = id;
          paintTree();
          treeSlot.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth", block: "nearest" });
        }
        return;
      }
      const restoreBtn = event.target.closest("[data-version-restore]");
      if (restoreBtn) {
        const vid = restoreBtn.dataset.versionRestore;
        openRestoreConfirmModal(vid);
        return;
      }
      const cmpBtn = event.target.closest("[data-timeline-compare]");
      if (cmpBtn) {
        const side = cmpBtn.dataset.timelineCompare;
        const id = cmpBtn.dataset.nodeId;
        if (!id) return;
        if (side === "left") leftId = id;
        else rightId = id;
        runCompare();
        compareSlot.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth", block: "nearest" });
      }
    }, { signal: mountSignal });

    // 允许外部版本历史列表按钮联动设置左右对比节点
    container.addEventListener("ld:pick-compare", event => {
      const { side, versionId: vid } = event.detail || {};
      const match = nodes.find(n => n.versionId === vid) || nodes.find(n => String(n.id).endsWith(`:${vid}`));
      if (!match) return;
      if (side === "left") leftId = match.id;
      else rightId = match.id;
      runCompare();
      compareSlot.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth", block: "nearest" });
    }, { signal: mountSignal });

    paintTree();
    paintTimelineFold();
    await runCompare();
    return { destroy: () => mountController.abort() };
  }

  const mountVersionLineage = mountEvolutionWorkspace;

  /* ---------- 3. 构筑展板「双角对比」直达全宽镜像对照台 ---------- */
  function openBuildCompare(opts = {}) {
    const dest = window.MingdingBuildCompare?.buildHref?.(opts) || "/?view=build&compare=1";
    location.assign(dest);
  }

  /* ---------- 4. 灵感抽屉：极简自由便笺新建、完整编辑、移出 ---------- */
  const bucketPrompts = {
    combat: {
      placeholder: "随手记下机制脑洞、聊天碎片或技能构想，支持分段与 Markdown，无需先算数值…",
      tip: "先以「随手便笺」收存，随时可在卡片上一键请助手按现行协议细化为正式构筑卡。",
    },
    persona: {
      placeholder: "随手记下台词碎片、性格反差、过往伏笔或设定灵感，支持分段与 Markdown…",
      tip: "支持自由分段与 Markdown，后续可随时原地修改或转存。",
    },
  };

  function openFreeAddModal(initialBucket, refresh) {
    let active = initialBucket === "persona" ? "persona" : "combat";
    const el = modal("记一条灵感", `<form class="ld-free-form">
      <div class="ld-bucket-switch" role="group" aria-label="灵感分区">
        <button type="button" class="studio-action" data-pick-bucket="combat" aria-pressed="${active === "combat"}">${icon("crest")}战斗机制灵感</button>
        <button type="button" class="studio-action" data-pick-bucket="persona" aria-pressed="${active === "persona"}">${icon("feather")}人设与设定片段</button>
      </div>
      <input type="hidden" name="bucket" value="${e(active)}">
      <p class="ld-form-tip" data-bucket-tip>${e(bucketPrompts[active].tip)}</p>
      <label class="ld-field-main">灵感正文
        <textarea name="content" rows="6" maxlength="4000" required autofocus placeholder="${e(bucketPrompts[active].placeholder)}"></textarea>
      </label>
      <div class="ld-fields">
        <label>标题（选填）<input name="name" maxlength="160" autocomplete="off" placeholder="留空自动取正文第一句"></label>
        <label>标签（选填）<input name="tags" autocomplete="off" placeholder="顿号分隔，如：护盾反伤、古龙"></label>
      </div>
      <details class="ld-more-fields">
        <summary>补充归类与来源（可选）</summary>
        <div class="ld-more-body">
          <div class="ld-fields ld-fields-3">
            <label data-kind-slot>具体子类型<select name="kind">${kindOptions(active)}</select></label>
            <label>来源角色 / 出处<input name="sourceName" maxlength="160" autocomplete="off" placeholder="例如：聊天脑暴 / 某角色构思"></label>
            <label>来源层级（1–7 阶）<select name="sourceTier">${tierOptions("")}</select></label>
          </div>
          <label>一句话备注<textarea name="note" maxlength="240" rows="2" placeholder="记一句适用场景或后续想改的方向…"></textarea></label>
        </div>
      </details>
      <footer>${submitBtn("收进灵感抽屉")}</footer>
    </form>`);

    const hiddenBucket = el.querySelector('input[name="bucket"]');
    const contentField = el.querySelector('textarea[name="content"]');
    const tipEl = el.querySelector("[data-bucket-tip]");
    const kindSlot = el.querySelector("[data-kind-slot]");

    function switchBucket(nextBucket) {
      if (nextBucket !== "combat" && nextBucket !== "persona") return;
      active = nextBucket;
      hiddenBucket.value = active;
      el.querySelectorAll("[data-pick-bucket]").forEach(btn => {
        btn.setAttribute("aria-pressed", String(btn.dataset.pickBucket === active));
      });
      contentField.placeholder = bucketPrompts[active].placeholder;
      if (tipEl) tipEl.textContent = bucketPrompts[active].tip;
      if (kindSlot) {
        kindSlot.innerHTML = `具体子类型<select name="kind">${kindOptions(active)}</select>`;
        StudioControls.enhanceSelects(kindSlot);
      }
    }

    el.querySelectorAll("[data-pick-bucket]").forEach(btn => {
      btn.onclick = () => switchBucket(btn.dataset.pickBucket);
    });

    bindForm(el, async data => {
      const bucket = data.get("bucket") === "persona" ? "persona" : "combat";
      const meta = parseNotes(data);
      const name = String(data.get("name") || "").trim();
      const content = String(data.get("content") || "").trim();
      const sourceName = String(data.get("sourceName") || "").trim();
      const tierRaw = String(data.get("sourceTier") || "").trim();
      const payload = {
        bucket,
        kind: String(data.get("kind") || (bucket === "combat" ? "skill" : "concept")),
        content,
        ...(name ? { name } : {}),
        ...(sourceName ? { sourceName } : {}),
        ...(tierRaw ? { sourceTier: Number(tierRaw) } : {}),
        ...meta,
      };
      await call("drawer/add", payload);
      el.close();
      await refresh(bucket);
    });
  }

  function editItem(item, refresh) {
    const initialBucket = bucketOf(item);
    const isFormalized = formatStateOf(item) === "formalized";
    const sourceName = item.source?.name || "";
    const sourceTier = item.source?.lifeTier ?? "";

    if (isFormalized) {
      const el = modal("编辑灵感", `<form class="ld-edit-form">
        <p class="ld-formalized-tip">${icon("spark")}<span>这条构筑卡已按协议规格化，核心数值与机制调整建议交给聊天助手修订；此处可随时修改标题、标签、备注与便笺原文。</span></p>
        <div class="ld-fields">
          <label>标题<input name="name" maxlength="160" required value="${e(item.name)}" autocomplete="off"></label>
          <label>标签（选填）<input name="tags" value="${e(item.tags?.join("、"))}" autocomplete="off" placeholder="顿号分隔，如：护盾反伤、古龙"></label>
        </div>
        <label>一句话备注（选填）<textarea name="note" maxlength="240" rows="2">${e(item.note)}</textarea></label>
        <details class="ld-more-fields"${item.content ? " open" : ""}>
          <summary>便笺原文与来源信息（可选）</summary>
          <div class="ld-more-body">
            <label>便笺原文（留作创作溯源记录）<textarea name="content" rows="4" maxlength="4000" placeholder="可补记原始脑洞、聊天灵感或迭代说明…">${e(item.content || "")}</textarea></label>
            <div class="ld-fields">
              <label>来源角色 / 出处<input name="sourceName" maxlength="160" value="${e(sourceName)}" autocomplete="off"></label>
              <label>来源层级（1–7 阶）<select name="sourceTier">${tierOptions(sourceTier)}</select></label>
            </div>
          </div>
        </details>
        <footer>${submitBtn("保存修改")}</footer>
      </form>`);
      bindForm(el, async data => {
        const tierRaw = String(data.get("sourceTier") || "").trim();
        const payload = {
          itemId: item.id,
          name: String(data.get("name") || "").trim(),
          content: String(data.get("content") || ""),
          sourceName: String(data.get("sourceName") || "").trim(),
          sourceTier: tierRaw ? Number(tierRaw) : null,
          ...parseNotes(data),
        };
        await call("drawer/update", payload);
        el.close();
        await refresh();
      });
      return;
    }

    let targetBucket = initialBucket;
    const el = modal("编辑灵感", `<form class="ld-edit-form">
      <div class="ld-bucket-switch" role="group" aria-label="所属分区">
        <button type="button" class="studio-action" data-pick-bucket="combat" aria-pressed="${targetBucket === "combat"}">${icon("crest")}战斗机制灵感</button>
        <button type="button" class="studio-action" data-pick-bucket="persona" aria-pressed="${targetBucket === "persona"}">${icon("feather")}人设与设定片段</button>
      </div>
      <input type="hidden" name="bucket" value="${e(targetBucket)}">
      <label class="ld-field-main">灵感正文
        <textarea name="content" rows="6" maxlength="4000" required placeholder="${e(bucketPrompts[targetBucket].placeholder)}">${e(item.content || "")}</textarea>
      </label>
      <div class="ld-fields">
        <label>标题（选填）<input name="name" maxlength="160" value="${e(item.name)}" autocomplete="off" placeholder="留空自动取正文第一句"></label>
        <label>标签（选填）<input name="tags" value="${e(item.tags?.join("、"))}" autocomplete="off" placeholder="顿号分隔，如：护盾反伤、古龙"></label>
      </div>
      <label>一句话备注（选填）<textarea name="note" maxlength="240" rows="2">${e(item.note)}</textarea></label>
      <details class="ld-more-fields">
        <summary>归类与来源信息（可选）</summary>
        <div class="ld-more-body">
          <div class="ld-fields ld-fields-3">
            <label data-kind-slot>具体子类型<select name="kind">${kindOptions(targetBucket, item.kind)}</select></label>
            <label>来源角色 / 出处<input name="sourceName" maxlength="160" value="${e(sourceName)}" autocomplete="off"></label>
            <label>来源层级（1–7 阶）<select name="sourceTier">${tierOptions(sourceTier)}</select></label>
          </div>
        </div>
      </details>
      <footer>${submitBtn("保存修改")}</footer>
    </form>`);

    const hiddenBucket = el.querySelector('input[name="bucket"]');
    const contentField = el.querySelector('textarea[name="content"]');
    const kindSlot = el.querySelector("[data-kind-slot]");

    el.querySelectorAll("[data-pick-bucket]").forEach(btn => {
      btn.onclick = () => {
        const nextBucket = btn.dataset.pickBucket;
        if (nextBucket !== "combat" && nextBucket !== "persona") return;
        targetBucket = nextBucket;
        hiddenBucket.value = targetBucket;
        el.querySelectorAll("[data-pick-bucket]").forEach(b => {
          b.setAttribute("aria-pressed", String(b.dataset.pickBucket === targetBucket));
        });
        contentField.placeholder = bucketPrompts[targetBucket].placeholder;
        if (kindSlot) {
          kindSlot.innerHTML = `具体子类型<select name="kind">${kindOptions(targetBucket, item.kind)}</select>`;
          StudioControls.enhanceSelects(kindSlot);
        }
      };
    });

    bindForm(el, async data => {
      const nextBucket = data.get("bucket") === "persona" ? "persona" : "combat";
      const tierRaw = String(data.get("sourceTier") || "").trim();
      const payload = {
        itemId: item.id,
        bucket: nextBucket,
        kind: String(data.get("kind") || (nextBucket === "combat" ? "skill" : "concept")),
        name: String(data.get("name") || "").trim(),
        content: String(data.get("content") || "").trim(),
        sourceName: String(data.get("sourceName") || "").trim(),
        sourceTier: tierRaw ? Number(tierRaw) : null,
        ...parseNotes(data),
      };
      await call("drawer/update", payload);
      el.close();
      await refresh(nextBucket !== initialBucket ? nextBucket : undefined);
    });
  }

  function removeItem(item, refresh) {
    const el = modal("移出抽屉", `<p>确认从灵感抽屉移出「${e(item.name)}」？不会影响任何原有角色档案。</p><form><footer>${submitBtn("确认移出")}</footer></form>`);
    bindForm(el, async () => {
      await call("drawer/delete", { itemId: item.id });
      el.close();
      await refresh();
    });
  }

  /* ---------- 5. 双栏跨阶折算台（官方 uid=42/62 + 当前生效协议） ---------- */
  function renderRescaleGuide(guide, compliance, activeProtocol = null) {
    if (!guide) return "";
    const [tone, badgeText] = rescaleLabels[guide.status] || ["compatible", "折算完成"];
    const pwr = guide.powerComparison || {};
    const cost = guide.costComparison || {};
    const gate = guide.ascensionGate;
    const grade = compliance?.level || "green";
    const findings = compliance?.findings || [];
    const protoName = guide.protocolName || activeProtocol?.display_name || "当前生效协议";
    return `<section class="ld-rescale-card" data-status="${e(tone)}">
      <header class="ld-rescale-head">
        <span class="ld-rescale-pill" data-status="${e(tone)}">${e(badgeText)}</span>
        <span class="ld-rescale-ref">依据官方 ${e(guide.scaleSource || "uid=62")} 与 ${e(protoName)}</span>
      </header>
      <div class="ld-rescale-grid">
        <div class="ld-metric">
          <small>层级跨度（uid=62）</small>
          <strong>${e(guide.sourceTierLabel)} → ${e(guide.targetTierLabel)}</strong>
          <span>${e([guide.targetLevelRange, guide.targetRangeScale ? `尺度：${guide.targetRangeScale}` : ""].filter(Boolean).join(" · "))}</span>
        </div>
        <div class="ld-metric" data-over="${Boolean(guide.qualityOverCap)}">
          <small>品质上限（${e(protoName)}）</small>
          <strong>${e(guide.sourceQuality || "未标注")} / 上限 ${e(guide.targetQualityCap)}</strong>
          <span>${guide.qualityOverCap ? "超出目标层级常规品质上限，须降阶折算" : "符合目标层级常规品质上限"}</span>
        </div>
        <div class="ld-metric" data-over="${Boolean(pwr.overCap)}">
          <small>威力 / 数值对照</small>
          <strong>${pwr.sourcePower != null ? e(pwr.sourcePower) : "—"} / 区间 ${pwr.targetCapRange ? `${e(pwr.targetCapRange[0])}–${e(pwr.targetCapRange[1])}` : "按登神"}</strong>
          <span>${e(pwr.note || "")}</span>
        </div>
        <div class="ld-metric">
          <small>消耗参考</small>
          <strong>${e(cost.sourceCost || "未填写消耗")}</strong>
          <span>${e(cost.targetReference || "")}</span>
        </div>
      </div>
      ${gate ? `<div class="ld-ascension-gate" data-allowed="${Boolean(gate.allowed)}">
        <strong>登神门控（${e(gate.kind)} · 需第 ${e(gate.requiredTier)} 阶 Lv.${e(gate.requiredLevel)}+）</strong>
        <p>${e(gate.hint)}</p>
      </div>` : ""}
      <div class="ld-review" data-grade="${e(grade)}">
        <h4><i></i>${e(lights[grade] || grade)} · 目标层级协议预检</h4>
        ${findings.length ? `<ul>${findings.map(f => `<li>${e(f.reason)}${f.hint ? `<p>${e(f.hint)}</p>` : ""}</li>`).join("")}</ul>` : "<p>在目标生命层级与当前协议下未发现冲突。</p>"}
      </div>
    </section>`;
  }

  function openRescaleWorkbench(item, localTargets) {
    const defaultTier = Number(item.source?.lifeTier) || 3;
    const formId = `ld-wb-form-${Date.now()}`;
    const el = modal("跨阶折算台", `<div class="ld-workbench-grid">
        <aside class="ld-wb-left">
          <div class="ld-wb-col-head"><h3>原卡参照</h3><span class="ld-origin">${e(item.source?.name || "灵感抽屉")} · ${e(tier(item.source?.lifeTier))}</span></div>
          <div class="ld-wb-source-card">${renderCombatCard(item)}</div>
        </aside>
        <section class="ld-wb-right">
          <div class="ld-wb-col-head"><h3>目标折算与协议核对</h3></div>
          <form class="ld-wb-form" id="${e(formId)}">
            <div class="ld-fields">
              <label>借用到哪个角色<select name="target">${option("", "仅按目标生命层级折算")}${localTargets.map((n, i) => option(i, `${n.name}${n.branchName && n.branchName !== "主线" ? " · " + n.branchName : ""}`)).join("")}</select></label>
              <label>目标生命层级（1–7 阶）<select name="tier">${Array.from({ length: 7 }, (_, i) => option(i + 1, tier(i + 1), i + 1 === defaultTier)).join("")}</select></label>
            </div>
            <div data-preview aria-live="polite"></div>
          </form>
        </section>
      </div>`, document.body, "ld-borrow ld-workbench-dialog");

    const footer = document.createElement("footer");
    footer.className = "ld-wb-footer";
    footer.dataset.wbActions = "";
    el.append(footer);

    const targetSel = el.querySelector("[name=target]");
    const tierSel = el.querySelector("[name=tier]");
    const output = el.querySelector("[data-preview]");
    let generation = 0, currentPayload = null, currentResult = null, adjustments = {};

    async function refreshPreview() {
      const ticket = ++generation;
      const chosen = targetSel.value === "" ? null : localTargets[Number(targetSel.value)];
      tierSel.disabled = Boolean(chosen);
      currentResult = null;
      announce(el, "");
      footer.innerHTML = "";
      output.innerHTML = '<p class="ld-empty">正在对照官方 uid=42/62 与当前生效战斗协议折算上限…</p>';
      currentPayload = chosen
        ? { itemId: item.id, target: chosen.sourceRef ? {sourceRef:chosen.sourceRef} : { dossierId: chosen.dossierId, branchId: chosen.branchId || "main" } }
        : { itemId: item.id, targetTier: Number(tierSel.value) };
      currentPayload.adjustments = {...adjustments};
      try {
        const response = await call("borrow/preview", currentPayload);
        if (ticket !== generation || !el.isConnected) return;
        currentResult = response;
        if (chosen && response.target?.lifeTier) tierSel.value = String(response.target.lifeTier);
        const guide = response.rescaleGuide;
        output.innerHTML = `${renderRescaleGuide(guide, response.compliance, response.activeProtocol)}
          ${response.target?.saveBlockedReason ? `<p class="ld-block-note">${e(response.target.saveBlockedReason)}</p>` : ""}
          ${guide?.delegationPrompt ? StudioPrompt.card({title:"与助手推敲改编",description:"带上目标层级、原卡和审阅意见，一起调整机制。",prompt:guide.delegationPrompt}) : ""}`;
        if (guide && (guide.status === "needs_rescale" || guide.qualityOverCap || guide.powerComparison?.overCap || Object.keys(adjustments).length)
            && ["skill","equipment"].includes(item.kind)) {
          output.insertAdjacentHTML("beforeend", `<section class="ld-fields"><label>目标品质<input name="adjustQuality" value="${e(adjustments.quality || (guide.qualityOverCap ? guide.targetQualityCap : guide.sourceQuality) || "")}"></label>
            ${guide.powerComparison?.sourcePower != null ? `<label>${item.kind === "skill" ? "技能威力" : "装备攻防上限"}<input name="adjustPower" type="number" min="0" step="any" value="${e(adjustments.power ?? (guide.powerComparison.overCap ? guide.powerComparison.targetCapMax : guide.powerComparison.sourcePower))}"></label>` : ""}
            ${item.kind === "skill" && guide.costComparison?.sourceCost ? `<label>消耗<input name="adjustCost" maxlength="300" value="${e(adjustments.costText || guide.costComparison.suggestedCost || guide.costComparison.sourceCost)}"></label>` : ""}
            <button type="button" class="studio-action" data-wb-adjust>${icon("refresh")}按微调值重新核对</button></section>`);
          output.querySelector("[data-wb-adjust]").onclick = () => {
            const quality = output.querySelector("[name=adjustQuality]").value.trim();
            const power = output.querySelector("[name=adjustPower]")?.value;
            const costText = output.querySelector("[name=adjustCost]")?.value.trim();
            adjustments = {...(quality ? {quality} : {}), ...(power ? {power:Number(power)} : {}), ...(costText ? {costText} : {})};
            refreshPreview();
          };
          output.querySelectorAll("input").forEach(input => input.oninput = () => {
            currentResult = null;
            footer.replaceChildren();
            announce(el, "数值已调整，重新核对后即可落稿。");
          });
        }
        const newDraftBtn = `<button type="button" class="studio-action${response.target?.canSave ? "" : " ld-primary"}" data-wb-to-dossier>${icon("plus")}按当前目标层级新建角色档</button>`;
        const saveBtn = response.target?.canSave
          ? `<button type="submit" form="${e(formId)}" class="studio-action ld-primary" data-wb-save>${icon("forward")}${chosen?.sourceRef ? "派生本地角色并存入构筑" : "确认存入目标角色草稿"}</button>` : "";
        footer.innerHTML = newDraftBtn + saveBtn;
        footer.querySelector("[data-wb-to-dossier]")?.addEventListener("click", async event => {
          const btn = event.currentTarget;
          if (btn.disabled) return;
          btn.disabled = true;
          announce(el, "正在按目标层级创建新角色草稿…");
          try {
            const tierVal = Number(tierSel.value);
            const res = await call("drawer/to-dossier", {
              itemId: item.id,
              ...(Number.isInteger(tierVal) && tierVal >= 1 && tierVal <= 7 ? { targetTier: tierVal, lifeTier: tierVal } : {}),
              ...(Object.keys(adjustments).length ? { adjustments: { ...adjustments } } : {}),
            });
            const dest = res?.url || res?.viewURL || (res?.dossierId ? href({ dossier: res.dossierId, tab: res.targetTab || "combat" }) : "");
            if (dest) location.assign(dest);
          } catch (error) {
            announce(el, error.message || "创建角色档失败，请重试。");
            btn.disabled = false;
          }
        });
      } catch (error) {
        if (ticket === generation) output.innerHTML = `<p class="ld-empty">${e(error.message || "折算预演失败。")}</p>`;
      }
    }

    targetSel.onchange = tierSel.onchange = () => { adjustments = {}; refreshPreview(); };
    bindForm(el, async () => {
      if (!currentResult?.target?.canSave) return;
      targetSel.disabled = tierSel.disabled = true;
      try {
        const {saved} = await call("borrow/confirm", {
          ...currentPayload,
          previewToken: currentResult.previewToken,
          mode: "save",
        });
        output.innerHTML = `<div class="ld-save-done">
          <p>已成功写入目标角色构筑草稿并留存新版本。</p>
          ${link(href({ dossier: saved.dossierId, branch: saved.branchId || "main", tab: "combat" }), "前往目标角色「战斗构筑」", "crest")}
        </div>`;
        footer.innerHTML = "";
        announce(el, `已将「${item.name}」写入目标角色草稿。`);
      } catch (error) {
        targetSel.disabled = false;
        tierSel.disabled = targetSel.value !== "";
        await refreshPreview();
        throw error;
      }
    });
    refreshPreview();
  }

  /* ---------- 6. 灵感抽屉主视图（双分区双态便笺 + 一键新建角色档） ---------- */
  async function mountDrawer(main, context) {
    StudioPage.title("灵感抽屉");
    const legacyTreeVisit = context.route.get("tab") === "tree" || !context.route.has("tab");
    main.innerHTML = `<div class="ld-page">
      ${legacyTreeVisit ? `<aside class="ld-migration-note" role="note">
        ${icon("branch")}<span>独立「演化树」页签已自然归位：<strong>版本演化与就地对比</strong>请前往各角色页的「版本与演化」，<strong>异质双角对比</strong>请前往「<a href="/?view=build&amp;compare=1">双角对比</a>」。</span>
      </aside>` : ""}
      <section data-content><p class="ld-empty" role="status">正在打开灵感抽屉…</p></section>
      <p data-notice role="status"></p>
    </div>`;

    const page = main.querySelector(".ld-page");
    const content = page.querySelector("[data-content]");
    const remote = await window.StudioMemory?.getRemoteSession?.();
    let items = [];
    let activeBucket = context.route.get("bucket") === "persona" ? "persona" : "combat";
    let keyword = "";
    let kindFilter = "";
    let epoch = 0;

    async function loadLocalTargets() {
      const [res, installed] = await Promise.all([ctx().request("dossiers"), ctx().request("tavern-characters")]);
      return [...(res.dossiers || []).filter(d => d.kind !== "event")
        .map(d => ({dossierId:d.dossier_id, branchId:"main", name:d.name, branchName:"主线"})),
        ...(installed.characters || []).map(row => ({sourceRef:row.sourceRef, name:row.name, branchName:"现装 · 派生本地角色"}))];
    }

    function renderCombatMemoCard(item) {
      const kindLabel = combatKinds[item.kind] || "机制便笺";
      return `<div class="ld-memo-card">
        <header class="ld-memo-head">
          <h3>${e(item.name)}</h3>
          <span class="ld-kind-pill">${e(kindLabel)}</span>
        </header>
        <div class="ld-memo-body" data-memo-markdown="${e(item.id)}"></div>
      </div>`;
    }

    function renderPersonaCard(item) {
      const kindLabel = personaKinds[item.kind] || allKinds[item.kind] || "设定片段";
      return `<div class="ld-persona-card">
        <header class="ld-persona-head">
          <h3>${e(item.name)}</h3>
          <span class="ld-kind-pill">${e(kindLabel)}</span>
        </header>
        <div class="ld-persona-body ld-memo-body" data-memo-markdown="${e(item.id)}"></div>
      </div>`;
    }

    function paint() {
      const combatItems = items.filter(it => bucketOf(it) === "combat");
      const personaItems = items.filter(it => bucketOf(it) === "persona");
      const currentList = activeBucket === "combat" ? combatItems : personaItems;
      const needle = keyword.trim().toLocaleLowerCase("zh-CN");
      const visible = currentList.filter(it => {
        if (kindFilter && it.kind !== kindFilter) return false;
        if (!needle) return true;
        const stateText = activeBucket === "combat"
          ? (formatStateOf(it) === "formalized" ? "已按协议规格化" : "随手便笺")
          : "";
        const hay = [it.name, it.source?.name, it.note, it.content, stateText, ...(it.tags || []), allKinds[it.kind]].join(" ").toLocaleLowerCase("zh-CN");
        return hay.includes(needle);
      });
      const kindMap = activeBucket === "combat" ? combatKinds : personaKinds;
      const availableKinds = [...new Set(currentList.map(it => it.kind))].filter(k => Object.hasOwn(kindMap, k));

      const isRemoteReadOnly = Boolean(remote?.isRemote && remote.readOnly !== false);
      content.innerHTML = `<header class="ld-section-head">
          <div>
            <h2>${icon("feather")}灵感抽屉</h2>
            <p>跨角色灵感收纳柜与跨阶折算台：先随手记下机制脑洞与人设片段，既可一键以此新建角色档，也可请助手细化为正式构筑卡后折算借用。</p>
          </div>
          <div class="ld-actions">
            ${isRemoteReadOnly
              ? `<a class="studio-action" href="/?view=remote-memory&amp;tab=remote">${icon("phone")}手机只读中 · 查看解锁方式</a>`
              : `<button type="button" class="studio-action ld-primary" data-action="free-add">${icon("spark")}+ 记一条灵感</button>`}
          </div>
        </header>
        ${isRemoteReadOnly
          ? `<p class="rm-remote-notice" role="status"><span>手机当前为只读阅览，在电脑端顶栏手机图标关闭「只读阅览锁」并刷新后即可记灵感。</span><a href="/?view=remote-memory&amp;tab=remote">查看手机权限 ›</a></p>`
          : ""}
        <div class="ld-tabs" role="tablist" aria-label="灵感抽屉分区">
          <button type="button" role="tab" data-bucket-tab="combat" aria-selected="${activeBucket === "combat"}" aria-pressed="${activeBucket === "combat"}">${icon("crest")}战斗机制灵感 <small>(${combatItems.length})</small></button>
          <button type="button" role="tab" data-bucket-tab="persona" aria-selected="${activeBucket === "persona"}" aria-pressed="${activeBucket === "persona"}">${icon("feather")}人设与设定片段 <small>(${personaItems.length})</small></button>
        </div>
        <div class="ld-tools ld-filters">
          <label class="ld-search-field"><span>筛选</span><input type="search" data-drawer-search value="${e(keyword)}" placeholder="按名称、来源、标签、状态或正文搜索" autocomplete="off"></label>
          <label class="ld-kind-field"><span>类型</span><select data-kind-filter>${option("", "全部类型")}${availableKinds.map(k => option(k, kindMap[k], k === kindFilter)).join("")}</select></label>
          <span class="ld-count">显示 ${visible.length} / ${currentList.length} 项</span>
        </div>
        <div class="ld-items">${visible.length ? visible.map(item => {
          const state = formatStateOf(item);
          const isCombat = activeBucket === "combat";
          const isMemoCombat = isCombat && state === "memo";
          const stateBadge = isCombat
            ? `<span class="ld-state-badge" data-state="${e(state)}">${state === "formalized" ? "已按协议规格化" : "随手便笺"}</span>`
            : "";
          const bodyHtml = isCombat
            ? (isMemoCombat
              ? renderCombatMemoCard(item)
              : `${renderCombatCard(item)}${item.content ? `<details class="ld-memo-archive"><summary>查看原始便笺记录</summary><div class="ld-memo-body" data-memo-markdown="${e(item.id)}"></div></details>` : ""}`)
            : renderPersonaCard(item);
          const footerHtml = isCombat
            ? (isMemoCombat
              ? `${action("to-dossier", "以此新建角色档", "plus")}
                ${StudioPrompt.button("复制委托口令", buildFormalizeDelegation(item))}
                ${action("edit", "编辑", "pencil")}
                ${action("remove", "移出", "back")}`
              : `${action("borrow", "跨阶折算 / 借用", "spark")}
                ${action("to-dossier", "以此新建角色档", "plus")}
                ${action("edit", "编辑", "pencil")}
                ${action("remove", "移出", "back")}`)
            : `${action("to-dossier", "以此新建角色档", "plus")}
              ${action("copy-persona", "复制片段", "book")}
              ${action("edit", "编辑", "pencil")}
              ${action("remove", "移出", "back")}`;
          return `<article class="ld-item" data-item-id="${e(item.id)}" data-bucket="${e(activeBucket)}" data-format-state="${e(state)}">
            <div class="ld-item-head">
              <div class="ld-item-source">${icon("branch")}<span>${e(item.source?.name || "自由收录")}${item.source?.label ? ` · ${e(item.source.label)}` : ""}${item.source?.lifeTier ? ` · ${tier(item.source.lifeTier)}` : ""}</span></div>
              ${stateBadge}
            </div>
            ${bodyHtml}
            ${item.tags?.length ? `<div class="ld-tags">${item.tags.map(t => `<span>${e(t)}</span>`).join("")}</div>` : ""}
            ${item.note ? `<p class="ld-note">${e(item.note)}</p>` : ""}
            <footer>${footerHtml}</footer>
          </article>`;
        }).join("") : `<p class="ld-empty">${currentList.length
            ? "当前筛选条件下没有匹配的灵感。"
            : (isRemoteReadOnly
              ? (activeBucket === "combat"
                ? "战斗机制灵感区还是空的。在电脑端关闭「只读阅览锁」并刷新后，即可在手机随手记下脑洞。"
                : "人设与设定片段区还是空的。在电脑端关闭「只读阅览锁」并刷新后，即可在手机随手收存台词或剧情点子。")
              : (activeBucket === "combat"
                ? "战斗机制灵感区还是空的。点上方「+ 记一条灵感」随手记下脑洞，或点击任意构筑卡右上角的星标微收藏。"
                : "人设与设定片段区还是空的。点上方「+ 记一条灵感」随手收存台词、性格反差或剧情点子。"))}</p>`}</div>`;

      const byId = new Map(visible.map(it => [it.id, it]));
      content.querySelectorAll("[data-memo-markdown]").forEach(node => {
        const entry = byId.get(node.dataset.memoMarkdown);
        if (entry) renderMarkdownInto(node, entry.content || "");
      });

      if (remote?.isRemote) {
        content.querySelectorAll("[data-action]").forEach(control => {
          if (control.dataset.action === "copy-persona" || (control.dataset.action === "free-add" && remote.readOnly === false)) return;
          control.remove();
        });
      }
      StudioControls.enhanceSelects(content);
      const searchInput = content.querySelector("[data-drawer-search]");
      if (searchInput) {
        searchInput.oninput = () => {
          keyword = searchInput.value;
          paint();
          const nextInput = content.querySelector("[data-drawer-search]");
          if (nextInput) {
            nextInput.focus({ preventScroll: true });
            nextInput.setSelectionRange(nextInput.value.length, nextInput.value.length);
          }
        };
      }
      const kindSelect = content.querySelector("[data-kind-filter]");
      if (kindSelect) {
        kindSelect.onchange = () => { kindFilter = kindSelect.value; paint(); };
      }
    }

    async function refresh(switchBucket) {
      if (switchBucket === "combat" || switchBucket === "persona") {
        activeBucket = switchBucket;
        kindFilter = "";
      }
      const ticket = ++epoch;
      try {
        const drawerRes = await call("drawer");
        if (ticket !== epoch || !page.isConnected) return false;
        items = drawerRes?.items || [];
        paint();
      } catch (error) {
        if (ticket === epoch && page.isConnected) content.innerHTML = `<p class="ld-empty">${e(error.message || "灵感抽屉加载失败。")}</p>`;
      }
    }

    page.onclick = async event => {
      const tabBtn = event.target.closest("[data-bucket-tab]");
      if (tabBtn) {
        activeBucket = tabBtn.dataset.bucketTab;
        kindFilter = "";
        paint();
        return;
      }
      const control = event.target.closest("[data-action]");
      if (!control) return;
      const itemId = control.closest("[data-item-id]")?.dataset.itemId;
      const item = items.find(it => it.id === itemId);
      switch (control.dataset.action) {
        case "free-add":
          openFreeAddModal(activeBucket, refresh);
          break;
        case "to-dossier":
          if (!item || control.disabled) return;
          control.disabled = true;
          announce(page, `正在以「${item.name}」创建新角色草稿…`);
          try {
            const payload = {
              itemId: item.id,
              ...(item.source?.lifeTier ? { lifeTier: Number(item.source.lifeTier) } : {}),
            };
            const res = await call("drawer/to-dossier", payload);
            const dest = res?.url || res?.viewURL || (res?.dossierId ? href({ dossier: res.dossierId, tab: res.targetTab || undefined }) : "");
            if (dest) location.assign(dest);
          } catch (error) {
            announce(page, error.message || "新建角色档失败，请重试。");
            control.disabled = false;
          }
          break;
        case "borrow":
          if (!item) return;
          control.disabled = true;
          try {
            const targets = await loadLocalTargets();
            if (control.isConnected) openRescaleWorkbench(item, targets);
          } catch (error) { announce(page, error.message); } finally { control.disabled = false; }
          break;
        case "copy-persona":
          if (item) {
            const ok = await copyPrompt(`【${item.name}】\n${item.content || ""}`, msg => announce(page, msg));
            if (ok) flashButtonLabel(control, "已复制");
          }
          break;
        case "edit":
          if (item) editItem(item, refresh);
          break;
        case "remove":
          if (item) removeItem(item, refresh);
          break;
      }
    };

    const watcher = window.StudioSync?.watch({
      scopes: ["lineage", "dossiers"],
      onRefresh: () => refresh(),
    });
    await watcher?.ready;
    await refresh();
    if (context.route.get("quickAdd") === "1" && (!remote?.isRemote || remote.readOnly === false)) {
      try {
        const cleanUrl = new URL(location.href);
        cleanUrl.searchParams.delete("quickAdd");
        history.replaceState(null, "", cleanUrl.pathname + cleanUrl.search + cleanUrl.hash);
      } catch { /* ignore history errors */ }
      openFreeAddModal(activeBucket, refresh);
    }
  }

  StudioExtensions.registerView("lineage", mountDrawer);
  window.MingdingLineage = Object.freeze({
    mountEvolutionWorkspace,
    mountVersionLineage,
    openBuildCompare,
    cleanEvolutionVersionLabel,
    formatNodeOptionLabel,
    planCompactEvolutionList,
    COMPACT_EVO_FOLD_THRESHOLD,
  });
})();
