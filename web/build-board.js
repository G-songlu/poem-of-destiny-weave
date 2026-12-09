"use strict";

(() => {
  const doc = document;
  const sourceText = value => window.StudioControls?.sourceText?.(value) ?? value;
  const make = (tag, cls, text) => {
    const node = doc.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  };

  // 依据官方世界书与《更复杂与全面的战斗协议》词表净室实现的标签分类与消耗渲染。
  const canon = value => String(value ?? "")
    .replace(/：/g, ":")
    .replace(/（/g, "(")
    .replace(/）/g, ")")
    .replace(/[【［]/g, "[")
    .replace(/[】］]/g, "]");

  const renderGlyphSvg = (name, size = 16) => (
    typeof window.StudioIcons?.icon === "function" ? window.StudioIcons.icon(name, size) : ""
  );

  const SkillTags = (() => {
    "use strict";
    // 距离五档：贴身 / 近程 / 中程 / 远程 / 超距（兼容超视距写法）
    const DISTANCE_TIER_RE = /(贴身|近程|中程|远程|超视距|超距)(\s*[(（][^()（）]*[)）])?/g;
    const DISTANCE_WORD_RE = /贴身|近程|中程|远程|超视距|超距/;
    const BARE_DISTANCE_RE = /^(?:贴身|近程|中程|远程|超视距|超距)(?:\s*\([^()]*\))?$/;
    const normalizeTier = word => (word === "超视距" ? "超距" : word);

    // 五维关联属性（UID=42 / UID=776159）
    const ATTRIBUTE_KEYS = Object.freeze({
      力量: "str",
      敏捷: "agi",
      体质: "con",
      智力: "int",
      精神: "spi",
    });

    // 核心功能与控制分级（对齐扩展战斗协议《品质效果限定》）
    const FUNCTION_TONES = Object.freeze({
      伤害: "red",
      治疗: "teal",
      控制: "violet",
      增益: "amber",
      减益: "plum",
      功能: "slate",
    });

    // 通用四大伤害类型（UID=776159；裸「精神」归属五维属性，仅「精神伤害」归属伤害）
    const DAMAGE_TONES = Object.freeze({
      物理: "red",
      能量: "blue",
      精神伤害: "violet",
      真实: "amber",
    });

    // 范围五形（UID=776159：圆 / 扇 / 锥 / 线 / 环，兼容全称）
    const SHAPE_GLYPHS = Object.freeze({
      圆: "circle",
      圆形: "circle",
      扇: "sector",
      扇形: "sector",
      锥: "cone",
      锥形: "cone",
      线: "line",
      直线: "line",
      环: "ring",
      环形: "ring",
    });

    // 八大法术学派（官方世界书 UID=283 伯伦斯法环 / UID=288 雾晶学院，并兼容惑控/幻术常用称谓）
    const SCHOOL_KEYS = Object.freeze({
      塑能: "evocation",
      防护: "abjuration",
      咒法: "conjuration",
      预言: "divination",
      惑心: "enchantment",
      惑控: "enchantment",
      幻象: "illusion",
      幻术: "illusion",
      死灵: "necromancy",
      变化: "transmutation",
    });

    // 技能/装备/道具大类（UID=42 / UID=776159）
    const CATEGORY_META = Object.freeze({
      主动: { icon: "active", tone: "amber" },
      主動: { icon: "active", tone: "amber" },
      被动: { icon: "passive", tone: "steel" },
      被動: { icon: "passive", tone: "steel" },
      武器: { icon: "weapon", tone: "red" },
      防具: { icon: "armor", tone: "blue" },
      饰品: { icon: "trinket", tone: "plum" },
      飾品: { icon: "trinket", tone: "plum" },
      消耗品: { icon: "consumable", tone: "green" },
      材料: { icon: "material", tone: "earth" },
    });
    const CATEGORY_PREFIX_RE = /^(主动|被动|主動|被動|武器|防具|饰品|飾品|消耗品|材料)(?=$|[\s/／·・,，、(（])/;
    const SCHOOL_RE = /^(塑能|防护|咒法|预言|惑心|惑控|幻象|幻术|死灵|变化)(?:系|学派)?$/;
    const SHAPE_TOKEN_RE = /(?:\+\s*|\b)(圆形|扇形|锥形|直线|环形|圆|扇|锥|线|环)/;
    const KEY_PREFIX_RE = /^(有效距离|范围|目标类型|威力)\s*[:：]\s*/;

    function resolveTargetFilterTone(text) {
      if (/敌方|敵方|敌人|enemy/i.test(text)) return "red";
      if (/友方|盟友|ally/i.test(text)) return "blue";
      if (/所有|全部|全体|all/i.test(text)) return "violet";
      if (/环境|環境/.test(text)) return "teal";
      return "";
    }

    function iconNode(targetDoc, name) {
      const holder = targetDoc.createElement("span");
      holder.className = "tag-icon";
      holder.setAttribute("aria-hidden", "true");
      holder.innerHTML = renderGlyphSvg(name, 16);
      return holder;
    }

    function classify(raw) {
      const normalized = canon(raw).trim();
      if (!normalized) return { kind: "", tone: "", icon: "" };

      const catMatch = CATEGORY_PREFIX_RE.exec(normalized);
      if (catMatch) {
        const meta = CATEGORY_META[catMatch[1]];
        return { kind: "type", tone: meta.tone, icon: meta.icon };
      }

      if (/^攻[击擊]\s*:\s*[+-]?\d/.test(normalized)) return { kind: "stat", tone: "red", icon: "weapon" };
      if (/^防[御禦]\s*:\s*[+-]?\d/.test(normalized)) return { kind: "stat", tone: "blue", icon: "armor" };

      const tierMatch = DISTANCE_WORD_RE.exec(normalized);
      const tier = tierMatch ? normalizeTier(tierMatch[0]) : "";

      if (/^有效距离\s*:/.test(normalized)) {
        return { kind: "dist", tone: "sand", icon: "distance", tier };
      }
      if (/^范围\s*:/.test(normalized)) {
        const shapeHit = SHAPE_TOKEN_RE.exec(normalized);
        const rawShape = shapeHit ? shapeHit[1] : "";
        const shortShape = rawShape === "直线" ? "线" : rawShape.replace(/形$/, "");
        return {
          kind: "area",
          tone: resolveTargetFilterTone(normalized) || "red",
          icon: SHAPE_GLYPHS[rawShape] || "area",
          tier,
          shape: shortShape,
        };
      }

      const targetBody = normalized.replace(/^目标类型\s*:\s*/, "");
      if (/^单体(?:\([^)]*\))?$/.test(targetBody)) {
        return { kind: "target", tone: resolveTargetFilterTone(targetBody) || "red", icon: "targetSingle" };
      }
      if (/^自身(?:\([^)]*\))?$/.test(targetBody)) {
        return { kind: "target", tone: "blue", icon: "self" };
      }
      if (/^(?:点选|点位|作用点|坐标点)(?:\([^)]*\))?$/.test(targetBody)) {
        return { kind: "target", tone: "slate", icon: "point" };
      }
      if (/^(?:环境|環境)(?:\([^)]*\))?$/.test(targetBody)) {
        return { kind: "target", tone: "teal", icon: "point" };
      }
      if (targetBody.includes("/") && /单体|自身|点选|点位|环境|范围\s*:/.test(targetBody)) {
        return { kind: "target", tone: "slate", icon: "targetSingle", tier };
      }

      if (BARE_DISTANCE_RE.test(normalized)) {
        return { kind: "dist", tone: "sand", icon: "distance", tier };
      }

      const schoolMatch = SCHOOL_RE.exec(normalized);
      if (schoolMatch) {
        const schoolKey = SCHOOL_KEYS[schoolMatch[1]];
        return { kind: "school", tone: schoolKey, icon: schoolKey };
      }

      if (Object.hasOwn(ATTRIBUTE_KEYS, normalized)) {
        const attrKey = ATTRIBUTE_KEYS[normalized];
        return { kind: "attr", tone: attrKey, icon: attrKey };
      }
      if (Object.hasOwn(FUNCTION_TONES, normalized)) {
        const tone = FUNCTION_TONES[normalized];
        return { kind: "func", tone, icon: tone };
      }
      if (/^(?:强控|弱控)$/.test(normalized)) {
        return { kind: "func", tone: "violet", icon: "violet" };
      }
      if (Object.hasOwn(DAMAGE_TONES, normalized)) {
        return { kind: "damage", tone: DAMAGE_TONES[normalized], icon: "power" };
      }
      if (/^威力\s*:/.test(normalized)) {
        return { kind: "power", tone: "amber", icon: "power" };
      }
      if (/^战阵(?=$|[:：(\s])/.test(normalized)) {
        return { kind: "mech", tone: "amber", icon: "users" };
      }
      if (/^铭文\s*:/.test(normalized)) {
        return { kind: "inscription", tone: "amber", icon: "quill" };
      }
      return { kind: "", tone: "", icon: "" };
    }

    function appendFormattedLabel(targetDoc, host, rawTag, info) {
      let body = rawTag;
      const prefix = KEY_PREFIX_RE.exec(body);
      if (prefix) {
        const keyNode = targetDoc.createElement("span");
        keyNode.className = "tag-key";
        keyNode.textContent = prefix[0];
        host.append(keyNode);
        body = body.slice(prefix[0].length);
      }
      if (!info.tier) {
        host.append(targetDoc.createTextNode(body));
        return;
      }
      let cursor = 0;
      for (const hit of body.matchAll(DISTANCE_TIER_RE)) {
        if (hit.index > cursor) host.append(targetDoc.createTextNode(body.slice(cursor, hit.index)));
        const tierNode = targetDoc.createElement("span");
        tierNode.className = "tier";
        tierNode.dataset.tier = normalizeTier(hit[1]);
        tierNode.textContent = hit[0];
        host.append(tierNode);
        cursor = hit.index + hit[0].length;
      }
      if (cursor < body.length) host.append(targetDoc.createTextNode(body.slice(cursor)));
    }

    function chip(targetDoc, raw) {
      const label = String(raw ?? "");
      const info = classify(label);
      const badge = targetDoc.createElement("span");
      badge.className = info.kind ? `tag tag-${info.kind}` : "tag";
      if (info.kind) badge.dataset.dlcTag = info.kind;
      if (info.tone) badge.dataset.dlcTone = info.tone;
      if (info.tier) badge.dataset.tier = info.tier;
      if (info.icon) badge.append(iconNode(targetDoc, info.icon));
      if (info.kind) appendFormattedLabel(targetDoc, badge, label, info);
      else badge.textContent = label;
      return badge;
    }

    return { classify, chip, iconNode };
  })();

  // 回合行动/攻击槽位与 HP/MP/SP 资源消耗解析，沿用原行文字与资源色标。
  const costPattern = /(动作|攻击)(?![\u4e00-\u9fff])|(动作|攻击)(?=[与和及或])|(?:(\d+(?:[,，]\d{3})*(?:\.\d+)?[%％]?\s*(?:(?:最大|当前)\s*)?)|\b)(HP|MP|SP)\b/gi;

  function costSlotChip(slot) {
    const isAction = slot === "动作";
    const kind = isAction ? "action" : "attack";
    const glyphName = isAction ? "actionSlot" : "attackSlot";
    const chip = make("span", `cost-slot cost-${kind}`);
    const icon = make("span", "cost-icon");
    icon.setAttribute("aria-hidden", "true");
    icon.innerHTML = renderGlyphSvg(glyphName, 15);
    chip.append(icon, doc.createTextNode(slot));
    return chip;
  }

  function costResourceChip(text, unit) {
    const upper = String(unit || "").toUpperCase();
    const lower = upper.toLowerCase();
    const glyphName = upper === "HP" ? "resourceHp" : upper === "MP" ? "resourceMp" : upper === "SP" ? "resourceSp" : "resourceOther";
    const chip = make("span", `resource-tag cost-resource resource-${lower}`);
    const icon = make("span", "resource-icon");
    icon.setAttribute("aria-hidden", "true");
    icon.innerHTML = renderGlyphSvg(glyphName, 15);
    chip.append(icon, make("span", "resource-text", text));
    return chip;
  }

  function costLine(text) {
    const line = make("span", "character-skill-cost");
    line.dataset.dlcCost = "";
    const source = String(text ?? "");
    let cursor = 0;
    for (const hit of source.matchAll(costPattern)) {
      if (hit.index > cursor) line.append(doc.createTextNode(source.slice(cursor, hit.index)));
      const slot = hit[1] || hit[2];
      line.append(slot ? costSlotChip(slot) : costResourceChip(hit[0], hit[4]));
      cursor = hit.index + hit[0].length;
    }
    if (cursor < source.length) line.append(doc.createTextNode(source.slice(cursor)));
    return line;
  }

  const QUALITY = { 普通: 'common', 优良: 'uncommon', 稀有: 'rare', 史诗: 'epic', 传说: 'legendary', 神话: 'mythic', 唯一: 'unique', 優良: 'uncommon', 史詩: 'epic', 傳說: 'legendary', 神話: 'mythic' };
  const clean = value => typeof value === "string" || Number.isFinite(value) ? String(value).trim() : "";
  const hasValue = value => !["", "—"].includes(clean(value));
  const records = value => Array.isArray(value) ? value.filter(item => item && typeof item === "object" && !Array.isArray(item)) : [];
  const strings = value => Array.isArray(value) ? value.filter(item => typeof item === "string" && item.trim()) : [];
  const ascensionTypes = new Map([
    ["要素", "要素"], ["权能", "权能"], ["法则", "法则"], ["神位", "神位"], ["神国", "神国"],
    ["element", "要素"], ["power", "权能"], ["law", "法则"], ["divinity", "神位"], ["domain", "神国"],
  ]);
  const ascensionType = value => ascensionTypes.get(clean(value));
  const entities = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  const escapeText = value => String(value ?? "").replace(/[&<>"']/g, char => entities[char]);
  const escape = value => clean(value).replace(/[&<>"']/g, char => entities[char]);

  let tooltip, tooltipTarget;
  function closeTooltip() {
    if (tooltip?.hidePopover && tooltip.matches(":popover-open")) tooltip.hidePopover();
    tooltip?.remove();
    tooltip = tooltipTarget = null;
  }

  function showTooltip(target) {
    if (!target?.dataset.buildTooltip || target === tooltipTarget) return;
    closeTooltip();
    tooltipTarget = target;
    tooltip = make("span", "build-icon-tooltip", target.dataset.buildTooltip);
    tooltip.setAttribute("aria-hidden", "true");
    tooltip.setAttribute("popover", "manual");
    (target.closest("dialog") || doc.body).append(tooltip);
    if (tooltip.showPopover) tooltip.showPopover();
    const anchor = target.getBoundingClientRect();
    const { width, height } = tooltip.getBoundingClientRect();
    const left = Math.max(8, Math.min(innerWidth - width - 8, anchor.left + (anchor.width - width) / 2));
    const top = anchor.top > height + 10 ? anchor.top - height - 6 : anchor.bottom + 6;
    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${top}px`;
  }

  const tooltipSelector = "[data-build-tooltip]";
  for (const event of ["pointerover", "focusin"]) {
    doc.addEventListener?.(event, ({ target }) => showTooltip(target.closest?.(tooltipSelector)));
  }
  for (const event of ["pointerout", "focusout"]) {
    doc.addEventListener?.(event, ({ target, relatedTarget }) => {
      if (target.closest?.(tooltipSelector) === tooltipTarget && !tooltipTarget?.contains(relatedTarget)) closeTooltip();
    });
  }
  doc.addEventListener?.("scroll", closeTooltip, true);
  doc.addEventListener?.("pointerdown", closeTooltip);
  doc.addEventListener?.("keydown", event => { if (event.key === "Escape") closeTooltip(); });
  const skillCosts = skill => clean(skill.costText || skill.cost || skill["消耗"]) || records(skill.costs)
    .filter(cost => clean(cost.amount) && clean(cost.resource))
    .map(cost => `${clean(cost.amount)} ${clean(cost.resource)}`).join(" · ");
  const skillPower = skill => hasValue(skill.power) ? clean(skill.power) :
    (strings(skill.tags).map(canon).find(tag => /^\s*威力\s*:/.test(tag)) || "").replace(/^\s*威力\s*:\s*/, "").trim();
  const reachTags = skill => strings(skill.tags).filter(tag => ["dist", "area", "target"].includes(SkillTags.classify(tag).kind));
  const complianceLabels = { green: "合规", yellow: "提醒", red: "越界", exempted: "豁免" };
  const PLACEHOLDER_EXCEPTION_NOTES = new Set([
    "玩家已在网页直接豁免",
    "网页一键豁免",
    "已在网页直接豁免",
    "手动豁免",
    "网页直接豁免",
    "玩家已直接豁免",
    "已在网页豁免",
    "默认豁免",
    "直接豁免",
  ]);

  function cleanExceptionNote(raw) {
    const normalized = clean(raw).replace(/\s+/g, " ");
    if (!normalized) return "";
    const bare = normalized.replace(/[。！!.,，;；]+$/u, "").trim();
    if (!bare || PLACEHOLDER_EXCEPTION_NOTES.has(bare)) return "";
    if (/^(?:玩家)?(?:已在)?网页(?:一键|直接)?豁免(?:[（(][^）)]*[）)])?$/u.test(bare)) return "";
    if (/^(?:手动|直接|默认)豁免$/u.test(bare)) return "";
    return normalized;
  }

  function resolvedComplianceLevel(compliance) {
    if (!compliance || typeof compliance !== "object") return "";
    const level = compliance.level;
    if (level === "exempted") return "exempted";
    const findings = records(compliance.findings);
    if (findings.length) {
      const hasExc = findings.some(f => f.exception || f.level === "exempted");
      const hasActiveWarn = findings.some(f => !f.exception && (f.level === "red" || f.level === "yellow"));
      if (hasExc && !hasActiveWarn) return "exempted";
    }
    if (compliance.exception && !compliance.hasPartialException && level !== "red" && level !== "yellow") return "exempted";
    return level || "";
  }

  function inspectCompliance(compliance) {
    if (!compliance || typeof compliance !== "object") {
      return { level: "", exemptedCount: 0, hasPartialException: false, hasAnyExempted: false };
    }
    const level = resolvedComplianceLevel(compliance);
    const findings = records(compliance.findings);
    const findingExcCount = findings.filter(f => f.exception || f.level === "exempted").length;
    const rawExcCount = Number.isInteger(compliance.exemptedCount) && compliance.exemptedCount >= 0
      ? compliance.exemptedCount
      : findingExcCount;
    const isWarn = level === "red" || level === "yellow";
    const hasPartialException = Boolean(
      isWarn && (
        compliance.hasPartialException === true
        || rawExcCount > 0
        || compliance.exception === true
      )
    );
    const exemptedCount = hasPartialException
      ? Math.max(1, rawExcCount)
      : (level === "exempted" ? Math.max(1, rawExcCount) : rawExcCount);
    return {
      level,
      exemptedCount,
      hasPartialException,
      hasAnyExempted: level === "exempted" || hasPartialException,
    };
  }

  function complianceDimensions(levelOrCompliance) {
    const dims = new Set();
    if (!levelOrCompliance) return dims;
    if (typeof levelOrCompliance === "string") {
      const key = clean(levelOrCompliance).toLowerCase();
      if (key === "red" || key === "yellow" || key === "exempted") dims.add(key);
      return dims;
    }
    if (typeof levelOrCompliance !== "object") return dims;
    const info = inspectCompliance(levelOrCompliance);
    const findings = records(levelOrCompliance.findings);
    for (const finding of findings) {
      if (!finding || typeof finding !== "object") continue;
      if (finding.exception || finding.level === "exempted") {
        dims.add("exempted");
        continue;
      }
      const fl = clean(finding.level || info.level).toLowerCase();
      if (fl === "red" || fl === "yellow") dims.add(fl);
    }
    if (info.level === "red" || info.level === "yellow") dims.add(info.level);
    if (info.hasAnyExempted) dims.add("exempted");
    return dims;
  }

  function complianceBadge(compliance) {
    const info = inspectCompliance(compliance);
    const { level } = info;
    if (!Object.hasOwn(complianceLabels, level)) return "";
    if (info.hasPartialException && (level === "yellow" || level === "red")) {
      return `<span class="build-compliance-badge" data-compliance="${level}" data-partial-exception="true" data-exempted-count="${info.exemptedCount}">${complianceLabels[level]} · ${info.exemptedCount} 豁免</span>`;
    }
    const label = level === "exempted" ? "豁免" : complianceLabels[level];
    return `<span class="build-compliance-badge" data-compliance="${level}">${label}</span>`;
  }

  function complianceNote(compliance, includeGreen = false, exceptionControl) {
    const findings = records(compliance?.findings);
    const levels = includeGreen ? ["red", "yellow", "exempted", "green"] : ["red", "yellow", "exempted"];
    const notes = levels.map(level => {
      const rows = findings.filter(finding => {
        const findingLevel = (finding.level === "exempted" || finding.exception)
          ? "exempted"
          : (finding.level || compliance.level);
        return findingLevel === level;
      }).map(finding => {
        const reason = escape(sourceText(finding.reason || ""));
        const hint = escape(sourceText(finding.hint || ""));
        const noteText = cleanExceptionNote(finding.exceptionNote);
        const note = escape(noteText);
        const quoteText = cleanExceptionNote(finding.user_quote);
        const quote = escape(quoteText);
        const originLabel = level === "exempted" && finding.originalLevel && complianceLabels[finding.originalLevel]
          ? `<span class="build-exempted-origin">豁免 · 原${complianceLabels[finding.originalLevel]}</span>`
          : "";
        const control = exceptionControl?.(finding) || "";
        if (!reason && !hint && !note && !quote && !control) return "";
        const showQuote = Boolean(quote && quote !== note);
        return `<li>
          ${originLabel || reason ? `<p>${originLabel}${reason}</p>` : ""}
          ${hint && level !== "exempted" ? `<p><strong>保魂改法</strong> ${hint}</p>` : ""}
          ${note ? `<p class="build-exception-note"><strong>豁免备注</strong> ${note}</p>` : ""}
          ${showQuote ? `<p><strong>玩家拍板</strong> <q>${quote}</q></p>` : ""}
          ${control}
        </li>`;
      }).join("");
      return rows ? `<ul class="build-compliance-note" data-compliance="${level}" aria-label="${complianceLabels[level]}">${rows}</ul>` : "";
    }).join("");
    return notes ? `<div class="build-review-notes"><p class="build-review-label">审阅意见</p>${notes}</div>` : "";
  }

  function extractRecentlyChangedNames(summary) {
    const names = new Set();
    if (!summary) return names;
    const addName = value => {
      if (typeof value === "string") {
        const text = clean(value).toLowerCase();
        if (text) names.add(text);
      } else if (value && typeof value === "object") {
        const text = clean(value.name || value.title || value.cardName || value.label).toLowerCase();
        if (text) names.add(text);
      }
    };
    const walk = node => {
      if (!node) return;
      if (typeof node === "string") {
        addName(node);
        return;
      }
      if (Array.isArray(node)) {
        for (const item of node) walk(item);
        return;
      }
      if (typeof node === "object") {
        addName(node);
        for (const key of [
          "items", "cards", "skills", "active", "passive", "equipment", "holdings", "ascension", "ascensions", "laws",
          "changedNames", "changedItems", "added", "changed", "updated", "entities", "names", "statuses", "combat",
        ]) {
          if (node[key] !== undefined) walk(node[key]);
        }
      }
    };
    walk(summary);
    return names;
  }

  function isRecentlyChangedCard(name, recentSet) {
    if (!recentSet || !recentSet.size) return false;
    const key = clean(name).toLowerCase();
    return Boolean(key && recentSet.has(key));
  }

  function renderMetrics(power, cost) {
    if (!power && !hasValue(cost)) return "";
    return `<div class="build-skill-metrics">
      ${power ? `<div class="build-metric"><span>威力</span><strong>${power}</strong></div>` : ""}
      ${hasValue(cost) ? `<div class="build-metric"><span>消耗</span>${costLine(cost).outerHTML}</div>` : ""}
    </div>`;
  }

  // 行内方括号标签解析器：提取最外层成对的 [ ] / 【 】 / ［ ］，识别官方协议中的消耗、位移与标签徽章，未识别文本原样保留。
  function bracketSegments(text) {
    const source = String(text ?? "");
    const spans = [];
    let openAt = -1;
    let nesting = 0;
    for (let idx = 0; idx < source.length; idx += 1) {
      const ch = source[idx];
      if (ch === "[" || ch === "【" || ch === "［") {
        if (nesting === 0) openAt = idx;
        nesting += 1;
      } else if ((ch === "]" || ch === "】" || ch === "］") && nesting > 0) {
        nesting -= 1;
        if (nesting === 0 && openAt >= 0) {
          spans.push({ start: openAt, end: idx + 1, inner: source.slice(openAt + 1, idx) });
          openAt = -1;
        }
      }
    }
    return spans;
  }

  function buildInlineTagBadge(inner, rawToken) {
    const normalized = canon(inner).trim();
    const costPrefix = /^\s*消耗\s*[:：]\s*/u.exec(inner);
    if (costPrefix) {
      const rest = inner.slice(costPrefix[0].length);
      const isFreeSub = /^(?:无|无消耗)(?:\s|$)/u.test(rest.trim());
      const badge = make("span", isFreeSub ? "dlc-inline dlc-inline--free-sub" : "dlc-inline");
      badge.dataset.dlcTag = "cost";
      badge.dataset.dlcTone = isFreeSub ? "free-sub" : "cost";
      if (isFreeSub) badge.dataset.dlcFreeSub = "true";
      const costBody = costLine(rest);
      costBody.classList.remove("character-skill-cost");
      badge.append(
        make("span", "tag-key", rawToken[0] + costPrefix[0]),
        costBody,
        doc.createTextNode(rawToken.slice(-1))
      );
      return badge;
    }
    if (/^位移\s*:\s*\d+$/u.test(normalized)) {
      const badge = make("span", "dlc-inline");
      badge.dataset.dlcTag = "move";
      badge.dataset.dlcTone = "move";
      badge.append(SkillTags.iconNode(doc, "move"), doc.createTextNode(rawToken));
      return badge;
    }
    const tagged = SkillTags.chip(doc, inner);
    if (!tagged.dataset.dlcTag) return null;
    tagged.className = "dlc-inline";
    const leftBracket = doc.createTextNode(rawToken[0]);
    const glyph = tagged.querySelector(".tag-icon");
    if (glyph) glyph.after(leftBracket);
    else tagged.prepend(leftBracket);
    tagged.append(doc.createTextNode(rawToken.slice(-1)));
    return tagged;
  }

  function decorateEffectValue(node, text) {
    const source = String(text ?? "");
    let cursor = 0;
    for (const span of bracketSegments(source)) {
      const badge = buildInlineTagBadge(span.inner, source.slice(span.start, span.end));
      if (!badge) continue;
      if (span.start > cursor) node.append(doc.createTextNode(source.slice(cursor, span.start)));
      node.append(badge);
      cursor = span.end;
    }
    if (cursor < source.length) node.append(doc.createTextNode(source.slice(cursor)));
    return node;
  }

  function effectMarks(...texts) {
    const segments = texts.flatMap(text => bracketSegments(clean(text))).map(({ inner }) => canon(inner).trim());
    return [["extraActive", "active", "附加主动效果", /^消耗\s*:\s*(?!(?:无|0|免费|无消耗)(?:\s|$))\S/u],
      ["move", "move", "位移", /^位移\s*:\s*\d+$/u]]
      .filter(([, , , pattern]) => segments.some(label => pattern.test(label))).map(([icon, tone, title]) => {
        const mark = make("span", `dlc-mark dlc-mark-${tone}`);
        mark.dataset.buildTooltip = title;
        mark.setAttribute("role", "img");
        mark.setAttribute("aria-label", title);
        mark.tabIndex = 0;
        mark.append(SkillTags.iconNode(doc, icon));
        return mark.outerHTML;
      }).join("");
  }

  function renderSkillCopy(tag, className, text) {
    return decorateEffectValue(make(tag, className), text).outerHTML;
  }

  function renderSettlement(full, condensed, mode = "condensed") {
    const showingFull = mode === "full";
    return `<div class="build-settlement build-settlement-inline" data-build-settlement data-view-mode="${showingFull ? "full" : "condensed"}">
      <div class="build-settlement-copy build-settlement-condensed"${showingFull ? " hidden" : ""}>${condensed}</div>
      <div class="build-settlement-copy build-settlement-full"${showingFull ? "" : " hidden"}>${full}</div>
    </div>`;
  }

  function cardViewToggleButton(name, mode = "condensed") {
    const showingFull = mode === "full";
    return `<button type="button" class="build-card-view-toggle" data-build-card-view="${escape(name)}" data-current-view="${showingFull ? "full" : "condensed"}" aria-pressed="${showingFull}">${showingFull ? "看精简" : "看原文"}</button>`;
  }

  function resolveCardCondensed(cardName, entries, condensed) {
    const map = condensed?.entries || entries;
    const statuses = condensed?.entryStatuses;
    const status = statuses && Object.hasOwn(statuses, cardName) ? statuses[cardName] : undefined;
    if (status === "stale") {
      return { state: "stale", arranged: "", mode: "full" };
    }
    const arranged = arrangedCopy(map?.[cardName]);
    if (!arranged) return { state: "none", arranged: "", mode: "full" };
    if (statuses && status && status !== "active") {
      return { state: "none", arranged: "", mode: "full" };
    }
    const globalMode = condensed?.displayMode === "full" ? "full" : "condensed";
    const override = condensed?.cardOverrides instanceof Map ? condensed.cardOverrides.get(cardName) : undefined;
    const mode = override === "full" || override === "condensed" ? override : globalMode;
    return { state: "active", arranged, mode };
  }

  function toggleCardView(button, overridesMap, onAfterToggle) {
    const card = button?.closest?.(".build-skill, .build-ascension");
    const settlement = card?.querySelector?.(":scope > .build-card-body [data-build-settlement], [data-build-settlement]");
    if (!card || !settlement) return false;
    const name = button.dataset.buildCardView || card.dataset.cardName || "";
    const nextFull = settlement.dataset.viewMode !== "full";
    const nextMode = nextFull ? "full" : "condensed";
    settlement.dataset.viewMode = nextMode;
    const condensedPane = settlement.querySelector(":scope > .build-settlement-condensed");
    const fullPane = settlement.querySelector(":scope > .build-settlement-full");
    if (condensedPane) condensedPane.hidden = nextFull;
    if (fullPane) fullPane.hidden = !nextFull;
    button.dataset.currentView = nextMode;
    button.setAttribute("aria-pressed", String(nextFull));
    button.textContent = nextFull ? "看精简" : "看原文";
    if (overridesMap instanceof Map && name) overridesMap.set(name, nextMode);
    const body = card.querySelector(":scope > .build-card-body");
    if (body) {
      body.classList.remove("is-clamped");
      card.querySelector(":scope > [data-build-card-expand]")?.remove();
      delete card.dataset.cardLong;
      delete card.dataset.cardExpanded;
    }
    onAfterToggle?.();
    return true;
  }

  function arrangedCopy(entry) {
    const markdown = typeof entry === "string" ? entry : entry?.markdown;
    if (markdown) {
      const note = make("div", "build-arranged-copy");
      window.StudioReader.render(note, markdown, { bodyFormat: "markdown" });
      return note.outerHTML;
    }
    if (!entry?.summary) return "";
    return `<div class="build-arranged-copy"><p>${escape(entry.summary)}</p>
      ${entry.highlights?.length ? `<ul>${entry.highlights.map(line => `<li>${escape(line)}</li>`).join("")}</ul>` : ""}
      ${entry.note ? `<small>${escape(entry.note)}</small>` : ""}</div>`;
  }

  function renderAscensionCopy(tag, className, text, headingLevel = 0) {
    const headings = headingLevel ? bracketSegments(text).filter(segment => {
      const lead = text.slice(0, segment.start).trimEnd();
      return /^[\p{Script=Han}A-Za-z][\p{Script=Han}A-Za-z\d·・、 /-]{0,27}$/u.test(segment.inner)
        && (!lead || /[。！？；.!?;]$/.test(lead) || text.slice(lead.length, segment.start).includes("\n"));
    }) : [];
    if (!headings.length) return renderSkillCopy(tag, className, text);
    const prose = value => decorateEffectValue(make("p", "character-copy"), value.trim()).outerHTML;
    const intro = text.slice(0, headings[0].start).trim();
    const title = `h${headingLevel}`;
    const wrapper = tag === "p" ? "div" : tag;
    return `<${wrapper} class="${className} build-ascension-copy">${intro ? prose(intro) : ""}${headings.map((segment, index) => {
      const body = text.slice(segment.end, headings[index + 1]?.start).trim();
      return `<section class="build-ascension-part"><${title}>${escape(segment.inner)}</${title}>${body ? prose(body) : ""}</section>`;
    }).join("")}</${wrapper}>`;
  }

  function renderEffects(effects, _compact = false, sectionHeading = 0) {
    if (!effects.length) return "";
    return `<dl class="build-effects character-skill-effects">${effects.map(item =>
      `<div><dt>${escape(item.name) || "效果"}${effectMarks(item.text)}</dt>
        ${sectionHeading ? renderAscensionCopy("dd", "character-copy", clean(item.text), sectionHeading)
          : renderSkillCopy("dd", "character-copy", clean(item.text))}</div>`
    ).join("")}</dl>`;
  }

  function cardType(raw) {
    if (!hasValue(raw)) return "";
    const badge = SkillTags.chip(doc, clean(raw));
    badge.className = "build-type";
    return badge.outerHTML;
  }

  // 严格遵循《更复杂与全面的战斗协议》《角色辅助指导》五维动机性格码定义。
  const PERSONALITY_DIMENSIONS = Object.freeze([
    { key: "relation", title: "关系动机", map: { Rc: "汲取型", Rr: "确认型", Rh: "庇护型", Rf: "给予型" } },
    { key: "emotion", title: "情绪定位", map: { Eu: "涌流型", Ed: "信标型", Et: "调控型", Ep: "私域型" } },
    { key: "action", title: "行动触发", map: { Ap: "迫动型", Ac: "应动型", Ai: "念动型", Aw: "蓄动型" } },
    { key: "conflict", title: "冲突核心", map: { Cp: "护则型", Cr: "护系型", Ct: "护己型", Cm: "护局型" } },
    { key: "meaning", title: "意义安置", map: { Pf: "锚泊型", Pw: "编织型", Pv: "游牧型", Ps: "散逸型" } },
  ]);
  const PERSONALITY_STABILITY = Object.freeze({ Sk: "固核型", Sm: "塑核型", Sf: "流核型" });
  const PERSONALITY_CODE_RE = /\b(R[crhf])(E[udtp])(A[pciw])(C[prtm])(P[fwvs])\s*[-–—]\s*(S[kmf])\b/;

  function parsePersonalityCode(input) {
    const raw = clean(input);
    if (!raw) return null;
    const hit = PERSONALITY_CODE_RE.exec(raw);
    if (!hit) return null;
    const [, r, e, a, c, p, s] = hit;
    const tokens = [r, e, a, c, p];
    const dimensions = PERSONALITY_DIMENSIONS.map((dim, idx) => {
      const code = tokens[idx];
      const full = dim.map[code] || "";
      return { key: dim.key, title: dim.title, code, label: full, short: full.replace(/型$/u, "") };
    });
    const stabFull = PERSONALITY_STABILITY[s] || "";
    const stability = { code: s, label: stabFull, short: stabFull.replace(/型$/u, "") };
    const code = `${r}${e}${a}${c}${p}-${s}`;
    const shortSummary = `${dimensions.map(d => d.short).join(" / ")} · ${stability.short}`;
    const fullSummary = `${dimensions.map(d => `${d.title}：${d.label}`).join("；")}；稳定性：${stability.label}`;
    return { code, dimensions, stability, shortSummary, fullSummary };
  }

  function extractPlanPersonalityCode(plan) {
    if (!plan || typeof plan !== "object") return null;
    const candidates = [
      plan.personalityCode,
      plan.personality_code,
      plan.personality,
      plan["性格码"],
      plan["性格"],
      plan.battleStyle,
      plan.style,
      plan.quote,
    ];
    if (Array.isArray(plan.identity)) {
      for (const item of plan.identity) candidates.push(item?.value, item?.text);
    }
    if (Array.isArray(plan.profile)) {
      for (const item of plan.profile) candidates.push(item?.text, item?.value);
    }
    for (const candidate of candidates) {
      const parsed = parsePersonalityCode(candidate);
      if (parsed) return parsed;
    }
    return null;
  }

  function renderPersonalityBadge(rawOrParsed, { className = "" } = {}) {
    const parsed = rawOrParsed && typeof rawOrParsed === "object" && rawOrParsed.code && rawOrParsed.shortSummary
      ? rawOrParsed
      : parsePersonalityCode(rawOrParsed);
    if (!parsed) return "";
    const cls = ["build-personality-badge", escape(className)].filter(Boolean).join(" ");
    return `<div class="${cls}" data-personality-code="${escape(parsed.code)}" title="${escape(parsed.fullSummary)}" aria-label="性格码 ${escape(parsed.code)}：${escape(parsed.shortSummary)}">
      <span class="build-personality-label">性格码</span>
      <code class="build-personality-code">${escape(parsed.code)}</code>
      <span class="build-personality-sep" aria-hidden="true">·</span>
      <span class="build-personality-summary">${escape(parsed.shortSummary)}</span>
    </div>`;
  }

  const INSCRIPTION_TAG_RE = /^[\[【［]?\s*铭文\s*[:：]\s*([\s\S]+?)\s*[\]】］]?$/u;
  const FORMATION_TAG_RE = /^[\[【［]?\s*战阵(?:\s*[:：]\s*[\s\S]+)?\s*[\]】］]?$/u;
  const INITIATIVE_BONUS_RE = /本技能先手\s*[+＋]\s*(\d+)/u;
  const FREE_SUB_EFFECT_RE = /[\[【［]\s*消耗\s*[:：]\s*无\s*[\]】］]/u;

  function extractCardInscription(card, tags) {
    const direct = clean(card?.inscription ?? card?.["铭文"]);
    if (direct) {
      const stripped = INSCRIPTION_TAG_RE.exec(direct);
      return clean(stripped ? stripped[1] : direct);
    }
    for (const raw of tags || []) {
      const hit = INSCRIPTION_TAG_RE.exec(clean(raw));
      if (hit && clean(hit[1])) return clean(hit[1]);
    }
    return "";
  }

  function extractInitiativeBonus(card, tags, effects, description) {
    const explicit = card?.initiativeBonus ?? card?.initiative_bonus;
    if (Number.isFinite(Number(explicit)) && Number(explicit) > 0) return Number(explicit);
    const pool = [
      ...(tags || []),
      ...((effects || []).flatMap(item => [item?.name, item?.text])),
      description,
      card?.purpose,
    ];
    for (const text of pool) {
      const hit = INITIATIVE_BONUS_RE.exec(clean(text));
      if (hit) {
        const num = Number(hit[1]);
        if (Number.isFinite(num) && num > 0) return num;
      }
    }
    return 0;
  }

  function hasFormationFlag(card, tags) {
    if (card?.isFormation === true || card?.is_formation === true || card?.formation === true) return true;
    return (tags || []).some(raw => FORMATION_TAG_RE.test(clean(raw)));
  }

  function hasFreeSubEffectFlag(card, effects, description) {
    if (card?.hasFreeSubEffect === true || card?.has_free_sub_effect === true) return true;
    const pool = [...((effects || []).map(item => item?.text)), description];
    return pool.some(text => FREE_SUB_EFFECT_RE.test(clean(text)));
  }

  function renderInscriptionBand(inscription) {
    const text = clean(inscription);
    if (!text) return "";
    return `<figure class="build-inscription-band" data-build-inscription aria-label="装备铭文">
      <span class="build-inscription-ornament" aria-hidden="true">❖</span>
      <blockquote class="build-inscription-text" lang="la">${escape(text)}</blockquote>
      <span class="build-inscription-ornament" aria-hidden="true">❖</span>
    </figure>`;
  }

  function renderV1350Badges({ isFormation = false, initiativeBonus = 0, hasFreeSub = false } = {}) {
    const items = [];
    if (isFormation) {
      items.push(`<span class="build-v1350-badge build-v1350-badge--formation" data-v1350-badge="formation">${SkillTags.iconNode(doc, "users").outerHTML}<span>战阵</span></span>`);
    }
    if (initiativeBonus > 0) {
      items.push(`<span class="build-v1350-badge build-v1350-badge--initiative" data-v1350-badge="initiative" data-initiative-bonus="${initiativeBonus}">${SkillTags.iconNode(doc, "spark").outerHTML}<span>本技能先手+${initiativeBonus}</span></span>`);
    }
    if (hasFreeSub) {
      items.push(`<span class="build-v1350-badge build-v1350-badge--free-sub" data-v1350-badge="free-sub" title="含 [消耗: 无] 独立子效果，可不占用主体行动槽触发">${SkillTags.iconNode(doc, "sparkle").outerHTML}<span>[消耗: 无]</span></span>`);
    }
    return items.length ? `<div class="build-v1350-badges" aria-label="机制特性">${items.join("")}</div>` : "";
  }

  function cardTags(item) {
    const tags = strings(item.tagsList || item.tags || item["标签"]);
    for (const [field, label] of [["attack", "攻击"], ["defense", "防御"]]) {
      if (hasValue(item[field]) && !tags.some(tag => new RegExp(`^${label}\\s*:`).test(canon(tag).trim()))) {
        tags.push(`${label}：${clean(item[field])}`);
      }
    }
    return tags;
  }

  function cardEffects(card) {
    const raw = card.effectsList || card.effects || card["效果"];
    if (Array.isArray(raw)) return records(raw).map(effect => ({ name: effect.name ?? effect.key, text: effect.text ?? effect.val }));
    if (raw && typeof raw === "object") return Object.entries(raw).map(([name, text]) => ({ name, text }));
    return hasValue(raw) ? [{ name: "效果", text: raw }] : [];
  }

  const STAR_FILLED_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M12 2.8l2.8 5.7 6.3.9-4.5 4.4 1.1 6.2L12 17l-5.7 3 1.1-6.2-4.5-4.4 6.3-.9z"/></svg>';
  const STAR_OUTLINE_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2.8l2.8 5.7 6.3.9-4.5 4.4 1.1 6.2L12 17l-5.7 3 1.1-6.2-4.5-4.4 6.3-.9z"/></svg>';

  function collectButton(collectable, kind, name, collected = false) {
    if (!collectable || !kind || !hasValue(name)) return "";
    const label = collected ? `取消收藏：${name}` : `将「${name}」收入灵感抽屉`;
    const icon = collected ? STAR_FILLED_SVG : STAR_OUTLINE_SVG;
    return `<button type="button" class="build-collect-btn" data-build-collect="${escape(kind)}" data-build-collect-name="${escape(name)}" aria-pressed="${collected}" title="${escape(collected ? "点击取消收藏" : "收入灵感抽屉")}" aria-label="${escape(label)}">${icon}</button>`;
  }

  function comparePickButton(key, picked = false, name = "", extraAttr = "") {
    if (!hasValue(key)) return "";
    const aria = picked ? `将「${clean(name) || "此项"}」移出对比` : `将「${clean(name) || "此项"}」加入对比`;
    return `<button type="button" class="build-compare-pick-btn" data-build-compare-pick="${escape(key)}"${extraAttr ? ` ${extraAttr}` : ""} aria-pressed="${Boolean(picked)}" title="${escape(picked ? "移出对比" : "加入对比")}" aria-label="${escape(aria)}">${picked ? "✓ 已选对比" : "+ 对比"}</button>`;
  }

  // 延续《命定之诗工作台》renderLocalSheetHtml 的品质、名称、类型、技能标签和消耗结构。
  function renderSkill(skill, { headingLevel = 4, className = "", compact = false, facets = null, formActive = true, change, entries, condensed, collectKind = "", collected = false, headerAction = "", exceptionControl, comparePicked = false, recentlyChanged = false } = {}) {
    if (!skill || typeof skill !== "object") return "";
    const heading = Number.isInteger(headingLevel) && headingLevel >= 2 && headingLevel <= 6 ? `h${headingLevel}` : "h4";
    const name = escape(skill.name) || "未命名";
    const quality = clean(skill.quality);
    const qualityKey = Object.hasOwn(QUALITY, quality) ? QUALITY[quality] : "";
    const type = cardType(skill.type ?? skill["类型"]);
    const rawTags = cardTags(skill);
    const inscription = extractCardInscription(skill, rawTags);
    const isFormation = hasFormationFlag(skill, rawTags);
    const power = escape(skillPower(skill));
    const cost = skillCosts(skill);
    const effects = cardEffects(skill).filter(item => clean(item.name) || clean(item.text));
    const purpose = escape(skill.purpose);
    const description = clean(skill.description);
    const initiativeBonus = extractInitiativeBonus(skill, rawTags, effects, description);
    const hasFreeSub = hasFreeSubEffectFlag(skill, effects, description);
    const tags = rawTags.filter(raw => {
      const text = clean(raw);
      if (inscription && INSCRIPTION_TAG_RE.test(text)) return false;
      if (isFormation && /^[\[【［]?\s*战阵\s*[\]】］]?$/u.test(text)) return false;
      return true;
    });
    const v1350BadgesHtml = renderV1350Badges({ isFormation, initiativeBonus, hasFreeSub });
    const inscriptionHtml = renderInscriptionBand(inscription);
    const marks = effectMarks(...effects.map(item => item.text), description);
    const details = [
      [skill.location ? "位置" : "穿戴部位", skill.location || equipmentPosition(skill)], ["数量", skill.quantity],
      ["层数", skill.stacks], ["剩余时间", skill.duration], ["来源", skill.source],
      ["总空间", skill.space], ["结算", skill.settlement],
    ].filter(([, value]) => hasValue(value));
    const children = named(skill.children);
    const internal = children.length ? `<details class="build-asset-children"><summary>内部资产（${children.length}）</summary>
      <div>${children.map(child => renderSkill(child, { headingLevel: Math.min(headingLevel + 1, 6), compact: true, entries, condensed })).join("")}</div></details>` : "";
    const cardCondensed = resolveCardCondensed(skill.name, entries, condensed);
    const copy = renderEffects(effects, compact) + (description
      ? renderSkillCopy("p", "character-copy build-description", description) : "");
    const condensedAction = cardCondensed.state === "active"
      ? cardViewToggleButton(skill.name, cardCondensed.mode)
      : cardCondensed.state === "stale"
        ? '<span class="build-condensed-stale-tag">原文已变，待更新</span>'
        : "";
    const bodyHtml = `${purpose ? `<p class="build-purpose"><strong>用途</strong> ${purpose}</p>` : ""}${cardCondensed.state === "active" ? renderSettlement(copy, cardCondensed.arranged, cardCondensed.mode) : copy}${internal}`;
    const cardCompInfo = inspectCompliance(skill.compliance);
    const cardLevel = cardCompInfo.level;
    const headerTools = [
      headerAction,
      collectButton(Boolean(collectKind), collectKind, skill.name, collected),
      complianceBadge(skill.compliance),
    ].filter(Boolean).join("");
    const extraClasses = [escape(className), recentlyChanged ? "codex-recently-changed" : ""].filter(Boolean).join(" ");
    return `<section class="build-skill${extraClasses ? ` ${extraClasses}` : ""}" data-card-name="${name}"${cardLevel ? ` data-compliance="${escape(cardLevel)}"` : ""}${cardCompInfo.hasPartialException ? ` data-partial-exception="true" data-exempted-count="${cardCompInfo.exemptedCount}"` : ""}${recentlyChanged ? ' data-recently-changed="true"' : ""}${qualityKey ? ` data-quality="${qualityKey}"` : ""}${comparePicked ? ' data-compare-picked="true"' : ""}
      ${facets ? ` data-build-skill-facets="${facets.join(" ")}" data-build-form-active="${formActive}"` : ""}${formActive ? "" : " hidden"}>
      <header class="build-skill-header">
        <${heading}>${name}${marks}</${heading}>
        ${quality || type ? `<div class="build-badges">
          ${quality ? `<span class="build-quality" data-dlc-quality="${qualityKey}">${escape(quality)}</span>` : ""}
          ${type}
        </div>` : ""}
        ${changeBadge(change)}
        ${condensedAction}
        ${headerTools ? `<div class="build-card-header-tools">${headerTools}</div>` : ""}
      </header>
      ${details.length ? `<dl class="build-card-details">${details.map(([label, value]) => `<div><dt>${label}</dt><dd>${escape(value)}</dd></div>`).join("")}</dl>` : ""}
      ${renderMetrics(power, cost)}
      ${cardChangeMetrics(change)}
      ${v1350BadgesHtml}
      ${tags.length ? `<div class="build-tags">${tags.map(tag => SkillTags.chip(doc, tag).outerHTML).join("")}</div>` : ""}
      ${inscriptionHtml}
      ${bodyHtml ? `<div class="build-card-body">${bodyHtml}</div>` : ""}
      ${complianceNote(skill.compliance, false, exceptionControl)}
    </section>`;
  }

  function renderEquipment(items, { headingLevel = 3, itemHeadingLevel = headingLevel + 1, compact = false } = {}) {
    const equipment = records(items).filter(item => hasValue(item.name));
    if (!equipment.length) return "";
    const heading = `h${headingLevel}`;
    const cards = equipment.map(item => renderSkill(item, { headingLevel: itemHeadingLevel, compact })).join("");
    return `<section class="build-equipment"><${heading}>装备</${heading}>
      ${compact ? `<div class="build-plan-group-list">${cards}</div>` : cards}</section>`;
  }

  function estimateLines(text, charsPerLine = 28) {
    const value = clean(text);
    if (!value) return 0;
    return value.split(/\r?\n/).reduce((sum, line) => sum + Math.max(1, Math.ceil(Array.from(line).length / charsPerLine)), 0);
  }

  function estimateCardWeight(raw, entries) {
    const unwrapped = raw && typeof raw === "object" && raw.item && typeof raw.item === "object" && !("name" in raw)
      ? raw.item : raw;
    const card = unwrapped && typeof unwrapped === "object" && unwrapped.old && !("effects" in unwrapped || "effectsList" in unwrapped || "description" in unwrapped || "tags" in unwrapped)
      ? unwrapped.old : unwrapped;
    if (!card || typeof card !== "object") return 160;
    let weight = 96;
    if (Array.from(clean(card.name)).length > 14) weight += 24;
    if (skillPower(card) || hasValue(skillCosts(card))) weight += 38;
    const tags = cardTags(card);
    if (tags.length) weight += 18 + Math.ceil(tags.length / 4) * 28;
    if (hasValue(card.purpose)) weight += 24 + estimateLines(card.purpose) * 22;
    const arranged = entries?.[card.name];
    if (arranged) {
      const summary = typeof arranged === "string"
        ? arranged
        : [arranged.summary, ...(arranged.highlights || []), arranged.note].filter(Boolean).join("\n");
      weight += 44 + estimateLines(summary) * 22;
    } else {
      const isAsc = Boolean(ascensionType(card.ascensionKind) || ascensionType(card.kind) || ascensionType(card.type));
      const effects = isAsc ? ascensionEffects(card) : cardEffects(card);
      let bodyWeight = 0;
      for (const eff of effects) bodyWeight += 24 + estimateLines(eff.text) * 22;
      const desc = clean(card.description || card.desc || card.text);
      if (desc) bodyWeight += 12 + estimateLines(desc) * 22;
      weight += Math.min(bodyWeight, 390);
    }
    const findings = records(card.compliance?.findings).filter(f => ["red", "yellow", "exempted"].includes(f.level || card.compliance?.level));
    if (findings.length) weight += 36 + findings.length * 56;
    return weight;
  }

  function tagMasonryCard(html, index, weight) {
    return html.replace(/^\s*<([a-z][a-z0-9-]*)(\s|>)/i, (_, tag, tail) =>
      `<${tag} data-card-index="${index}" data-card-weight="${weight}"${tail}`);
  }

  function renderWaterfall(cards, renderCard, { entries, singleColumn = false } = {}) {
    if (!cards.length) return "";
    const cols = [[], []];
    const heights = [0, 0];
    let visibleCount = 0;
    const rendered = cards.map((card, index) => {
      const weight = estimateCardWeight(card, entries);
      const html = tagMasonryCard(renderCard(card, index), index, weight);
      const isHidden = /^\s*<[a-z][^>]*\shidden(?=[\s>])/i.test(html);
      return { html, weight, isHidden };
    });
    for (const item of rendered) {
      if (item.isHidden) {
        cols[0].push(item.html);
        continue;
      }
      visibleCount += 1;
      const target = heights[0] <= heights[1] ? 0 : 1;
      cols[target].push(item.html);
      heights[target] += item.weight + 14;
    }
    const startNarrow = singleColumn || (typeof window !== "undefined" && window.innerWidth < 720);
    if (singleColumn || visibleCount <= 1 || startNarrow) {
      return `<div class="build-plan-group-list build-waterfall build-masonry-cols" data-build-masonry data-masonry-mode="single"${singleColumn ? ' data-masonry-locked="single"' : ""}${visibleCount === 0 ? ' data-masonry-empty="true"' : ""}>
        <div class="build-masonry-col" data-masonry-col="0">${rendered.map(item => item.html).join("")}</div>
        <div class="build-masonry-col" data-masonry-col="1" hidden></div>
      </div>`;
    }
    return `<div class="build-plan-group-list build-waterfall build-masonry-cols" data-build-masonry data-masonry-mode="double">
      <div class="build-masonry-col" data-masonry-col="0">${cols[0].join("")}</div>
      <div class="build-masonry-col" data-masonry-col="1">${cols[1].join("")}</div>
    </div>`;
  }

  function isNarrowMasonry(waterfall) {
    if (waterfall.dataset.masonryLocked === "single") return true;
    const rootFont = parseFloat(getComputedStyle(doc.documentElement).fontSize) || 16;
    const minWidth = 36 * rootFont;
    const width = waterfall.clientWidth || waterfall.closest(".mingding-build")?.clientWidth || window.innerWidth;
    return width < minWidth || window.innerWidth < 720;
  }

  function syncColumnChildren(column, nextNodes) {
    const same = column.children.length === nextNodes.length
      && nextNodes.every((node, idx) => column.children[idx] === node);
    if (!same) column.replaceChildren(...nextNodes);
  }

  function balanceMasonry(scope) {
    if (!scope) return;
    for (const waterfall of scope.querySelectorAll("[data-build-masonry]")) {
      const col0 = waterfall.querySelector(':scope > [data-masonry-col="0"]');
      const col1 = waterfall.querySelector(':scope > [data-masonry-col="1"]');
      if (!col0 || !col1) continue;
      const cards = [
        ...col0.querySelectorAll(":scope > [data-card-index]"),
        ...col1.querySelectorAll(":scope > [data-card-index]"),
      ].sort((a, b) => Number(a.dataset.cardIndex) - Number(b.dataset.cardIndex));
      const visible = cards.filter(card => !card.hidden);
      const hiddenCards = cards.filter(card => card.hidden);
      if (!visible.length) {
        waterfall.dataset.masonryEmpty = "true";
        waterfall.dataset.masonryMode = "single";
        col1.hidden = true;
        syncColumnChildren(col0, cards);
        syncColumnChildren(col1, []);
        continue;
      }
      delete waterfall.dataset.masonryEmpty;
      if (visible.length <= 1 || isNarrowMasonry(waterfall)) {
        waterfall.dataset.masonryMode = "single";
        col1.hidden = true;
        syncColumnChildren(col0, cards);
        syncColumnChildren(col1, []);
        continue;
      }
      waterfall.dataset.masonryMode = "double";
      col1.hidden = false;
      const buckets = [[], []];
      const heights = [0, 0];
      for (const card of visible) {
        const weight = Number(card.dataset.cardWeight) || 180;
        const target = heights[0] <= heights[1] ? 0 : 1;
        buckets[target].push(card);
        heights[target] += weight + 14;
      }
      for (const card of hiddenCards) buckets[0].push(card);
      syncColumnChildren(col0, buckets[0]);
      syncColumnChildren(col1, buckets[1]);
    }
  }

  function enhanceLongCards(scope) {
    if (!scope) return;
    for (const card of scope.querySelectorAll("[data-build-masonry] :is(.build-skill, .build-ascension)")) {
      if (card.hidden || card.offsetParent === null) continue;
      const body = card.querySelector(":scope > .build-card-body");
      if (!body || card.querySelector(":scope > [data-build-card-expand]")) continue;
      const textLen = Array.from((body.textContent || "").trim()).length;
      const height = body.scrollHeight;
      if ((height > 360 && textLen > 380) || height > 480) {
        body.classList.add("is-clamped");
        card.dataset.cardLong = "true";
        card.dataset.cardExpanded = "false";
        const toggle = make("button", "build-card-expand", "展开全部 ▾");
        toggle.type = "button";
        toggle.dataset.buildCardExpand = "";
        toggle.setAttribute("aria-expanded", "false");
        body.after(toggle);
      }
    }
  }

  function ascensionCards(plan) {
    const ascensions = records(plan.ascensions).map(card => ({
      ...card,
      ascensionKind: ascensionType(card.kind) || ascensionType(card.type),
    })).filter(card => card.ascensionKind && hasValue(card.name));
    const newLaws = new Set(ascensions.filter(card => card.ascensionKind === "法则").map(card => clean(card.name)));
    const laws = records(plan.laws).filter(card => hasValue(card.name) && !newLaws.has(clean(card.name)));
    return [...ascensions, ...laws.map(card => ({ ...card, ascensionKind: "法则" }))];
  }

  const ascensionKindToKey = { 要素: "element", 权能: "power", 法则: "law", 神位: "divinity", 神国: "domain" };

  function renderAscension(card, headingLevel = 4, change, entries, { collectable = false, collected = false, exceptionControl, condensed, headerAction = "", comparePicked = false, recentlyChanged = false } = {}) {
    const heading = `h${headingLevel}`;
    const kind = ascensionType(card.ascensionKind) || ascensionType(card.kind) || ascensionType(card.type) || "登神";
    const collectKey = ascensionKindToKey[kind] || "";
    const type = ascensionType(card.type) ? "" : escape(card.type);
    const role = type === "主动" ? "active" : type === "被动" ? "passive" : "";
    const description = clean(card.description || card.desc || card.text);
    const sectionHeading = ["法则", "权能"].includes(kind) ? Math.min(6, headingLevel + 1) : 0;
    const effects = ascensionEffects(card);
    const copy = renderEffects(effects, false, sectionHeading) + (description
      ? renderAscensionCopy("p", "character-copy build-description", description, sectionHeading) : "");
    const cardCondensed = resolveCardCondensed(card.name, entries, condensed);
    const condensedAction = cardCondensed.state === "active"
      ? cardViewToggleButton(card.name, cardCondensed.mode)
      : cardCondensed.state === "stale"
        ? '<span class="build-condensed-stale-tag">原文已变，待更新</span>'
        : "";
    const bodyHtml = cardCondensed.state === "active" ? renderSettlement(copy, cardCondensed.arranged, cardCondensed.mode) : copy;
    const cardCompInfo = inspectCompliance(card.compliance);
    const cardLevel = cardCompInfo.level;
    const headerTools = [
      headerAction,
      collectButton(collectable && Boolean(collectKey), collectKey, card.name, collected),
      complianceBadge(card.compliance),
    ].filter(Boolean).join("");
    return `<article class="build-ascension${kind === "法则" ? " build-law" : ""}${recentlyChanged ? " codex-recently-changed" : ""}" data-card-name="${escape(card.name)}"${cardLevel ? ` data-compliance="${escape(cardLevel)}"` : ""}${cardCompInfo.hasPartialException ? ` data-partial-exception="true" data-exempted-count="${cardCompInfo.exemptedCount}"` : ""}${recentlyChanged ? ' data-recently-changed="true"' : ""}${comparePicked ? ' data-compare-picked="true"' : ""}>
      <header class="build-skill-header"><${heading}>${escape(card.name)}</${heading}>
        <div class="build-badges">
          <span class="build-type build-ascension-kind">${kind}</span>
          ${type ? `<span class="build-type" data-law-type="${role}">${type}</span>` : ""}
        </div>
        ${changeBadge(change)}
        ${condensedAction}
        ${headerTools ? `<div class="build-card-header-tools">${headerTools}</div>` : ""}
      </header>
      ${renderMetrics("", skillCosts(card))}
      ${cardChangeMetrics(change)}
      ${bodyHtml ? `<div class="build-card-body">${bodyHtml}</div>` : ""}
      ${complianceNote(card.compliance, false, exceptionControl)}
    </article>`;
  }

  function ascensionEffects(card) {
    const paragraphs = new Map();
    const metadata = new Set(["name", "名称", "kind", "type", "类型", "rarity", "quality", "品质",
      "tags", "tagsList", "tag", "标签", "consume", "costText", "消耗", "cost", "description", "desc",
      "描述", "hidden", "_隐藏", "ascensionKind", "compliance", "nestedEffects", "exceptionReason", "text"]);
    function collect(value, path) {
      if (Array.isArray(value)) {
        value.forEach(item => collect(item, path));
      } else if (value && typeof value === "object") {
        if (("text" in value || "val" in value) && ("name" in value || "key" in value)) {
          collect(value.text ?? value.val, [...path, clean(value.name ?? value.key) || "效果"]);
        } else {
          for (const [key, child] of Object.entries(value)) collect(child, [...path, key]);
        }
      } else {
        const text = clean(value), name = path.join(" · ") || "效果";
        if (!text) return;
        const group = paragraphs.get(name) || [];
        // 后端会按效果名合并多段；原对象随卡保留供旧调用方读取。
        if (group.some(previous => (`\n${previous}\n`).includes(`\n${text}\n`))) return;
        paragraphs.set(name, [...group, text]);
      }
    }
    for (const key of ["effects", "effectsList", "effect", "效果"]) {
      collect(card[key], []);
      metadata.add(key);
    }
    for (const [key, label] of [["passive", "被动"], ["active", "主动"]]) {
      const title = clean(card[key + "Name"]);
      for (const field of [key + "Val", key]) collect(card[field], [title || label]);
      [key, key + "Val", key + "Name"].forEach(field => metadata.add(field));
    }
    for (const [key, value] of Object.entries(card)) {
      if (!metadata.has(key) && !/^[_$]/.test(key)) collect(value, [key]);
    }
    return [...paragraphs].map(([name, lines]) => ({ name, text: lines.join("\n") }));
  }

  function splitSkills(skills) {
    const active = [], passive = [];
    for (const skill of skills) {
      const kinds = [clean(skill.type), clean(skill.kind), ...strings(skill.tags)];
      const isPassive = kinds.some(kind => SkillTags.classify(kind).icon === "passive" ||
        /^(?:被[动動]|passive\b)/i.test(kind));
      (isPassive ? passive : active).push(skill);
    }
    return { active, passive };
  }

  function renderPlanCards(plan) {
    const { active, passive } = splitSkills(plan.skills);
    const equipment = renderEquipment(plan.equipment, { headingLevel: 4 });
    const ascensions = plan.ascension;
    if (plan.skills.length + ascensions.length < 4 && !(active.length && passive.length && ascensions.length)) {
      return plan.skills.map(skill => renderSkill(skill)).join("") + equipment +
        ascensions.map(card => renderAscension(card)).join("");
    }
    const sections = [
      ["主动技能", active, skill => renderSkill(skill, { headingLevel: 5 })],
      ["被动技能", passive, skill => renderSkill(skill, { headingLevel: 5 })],
      ["登神", ascensions, card => renderAscension(card, 5)],
    ];
    return sections.filter(([, cards]) => cards.length).map(([label, cards, renderCard]) =>
      `<section class="build-plan-group"><h4>${label}</h4>${cards.map(renderCard).join("")}</section>`).join("") + equipment;
  }

  const coordinatePair = value => Array.isArray(value) && value.length === 2
    && value.every(Number.isSafeInteger) && value[0] <= value[1];

  function renderDiagram(diagram) {
    if (diagram?.kind !== "range" || !coordinatePair(diagram.interval)) return "";
    const position = diagram.origin?.position;
    if (typeof diagram.origin?.label !== "string" || typeof diagram.targets !== "string") return "";
    const originName = escape(diagram.origin?.label), targets = escape(diagram.targets);
    if (!Number.isSafeInteger(position) || !originName || !targets) return "";
    const [start, end] = diagram.interval;
    const domain = diagram.domain ?? [Math.min(start, position), Math.max(end, position)];
    if (!coordinatePair(domain)) return "";
    const [min, max] = domain;
    const count = max - min + 1;
    if (!Number.isSafeInteger(count) || start < min || end > max || position < min || position > max) return "";

    // 站位轴刻度与斜纹覆盖条，以整格表示区间两端都包含。
    const ticks = count <= 21 ? Array.from({length: count}, (_, index) => min + index) : [min, max];
    const left = (start - min) / count * 100;
    const width = (end - start + 1) / count * 100;
    const origin = (position - min + .5) / count * 100;
    return `<figure class="build-range">
      <figcaption>
        <strong>${escape(diagram.label) || "站位与覆盖"}</strong>
        <span>施法位 ${originName}（${position}）</span>
        <span>覆盖 [${start}, ${end}]</span>
        <span>作用对象 ${targets}</span>
      </figcaption>
      <div class="build-range-viewport" role="region" aria-label="站位坐标轴" tabindex="0">
        <div class="build-range-axis" style="--range-columns:${ticks.length}"${count > 21 ? " data-compressed" : ""}>
          <div class="build-range-ticks">${ticks.map(tick => `<span>${tick}</span>`).join("")}</div>
          <div class="build-range-track" aria-hidden="true">
            <span class="build-range-segment" style="inset-inline-start:${left}%;inline-size:${width}%"></span>
            <span class="build-range-origin" style="inset-inline-start:${origin}%"></span>
          </div>
        </div>
      </div>
    </figure>`;
  }

  function renderComparison(plans) {
    const skillDetails = (skills, format) => skills.map(skill => {
      const details = format(skill);
      return hasValue(details) ? `${hasValue(skill.name) ? escape(skill.name) : "未命名"} · ${escape(details)}` : "";
    }).filter(Boolean);
    const rows = [
      ["用途", plan => hasValue(plan.purpose) ? [escape(plan.purpose)] : []],
      ["技能", plan => plan.skills.filter(skill => hasValue(skill.name)).map(skill => escape(skill.name))],
      ["资源消耗", plan => skillDetails(plan.skills, skillCosts)],
      ["距离 / 范围", plan => skillDetails(plan.skills, skill => reachTags(skill).join("、"))],
      ["登神", plan => plan.ascension.map(card => `${card.ascensionKind} · ${escape(card.name)}`)],
    ].map(([label, values]) => ({
      label, cells: plans.map(values),
    })).filter(({ cells }) => cells.some(values => values.length));
    if (!rows.length) return "";
    return `<div class="build-comparison" role="region" aria-label="方案对比" tabindex="0">
      <table style="--build-plan-count: ${plans.length}"><caption>方案对比</caption>
        <thead><tr><th scope="col">对比项</th>${plans.map(plan => `<th scope="col">${escape(plan.name)}</th>`).join("")}</tr></thead>
        <tbody>${rows.map(({ label, cells }) => `<tr><th scope="row">${label}</th>
          ${cells.map(values => `<td>${values.length ? values.map(value => `<div>${value}</div>`).join("") : "—"}</td>`).join("")}
        </tr>`).join("")}
        </tbody>
      </table>
    </div>`;
  }

  const reviewGuide = "打开构筑即由织谱本地按当前生效协议自动体检：标明越界与提醒项，并支持按单条一键豁免。只有准备改稿时才需交给助手。";
  const OFFICIAL_BASE_PROTOCOL_NOTICE = "当前使用官方基础战斗协议，已按官方核心数值表与品质限定核对技能威力、消耗与装备攻防";
  const BUILD_COMPLIANCE_SCOPE_HINT = "仅统计当前战斗构筑项，书眉胶囊统计全档案总计（含设定与触发条目）";
  function isOfficialBaseProtocol(protocol) {
    if (!protocol || typeof protocol !== "object") return false;
    const hasCandlc = Boolean(
      protocol.candlc?.filename
      || protocol.hasCandlc === true
      || protocol.has_candlc === true
      || protocol.mode === "extended"
      || protocol.mode === "candlc"
    );
    const explicitMissingRanges = (
      protocol.skill_power === false
      || protocol.equipment_stats === false
      || protocol.hasSkillPower === false
      || protocol.hasEquipmentStats === false
      || (protocol.capabilities && (protocol.capabilities.skill_power === false || protocol.capabilities.equipment_stats === false))
    );
    if (explicitMissingRanges) return true;
    if (hasCandlc) return false;
    const isOfficialMode = protocol.mode === "official" || protocol.source_scope === "official";
    const hasOfficialBook = Boolean(protocol.official_worldbook?.filename || protocol.filename);
    if (isOfficialMode) {
      if (protocol.status === "unavailable" && !hasOfficialBook && !protocol.display_name) return false;
      return true;
    }
    return false;
  }
  function formatProtocolVersion(protocol) {
    if (!protocol || typeof protocol !== "object") return "";
    const candidates = [protocol.protocol_display_version, protocol.display_version, protocol.version];
    for (const raw of candidates) {
      const text = clean(raw);
      if (!text || /^unknown$/i.test(text)) continue;
      if (/^v\d/i.test(text)) return "v" + text.slice(1);
      if (/^\d+(?:\.\d+)+$/.test(text)) return "v" + text;
      const hit = /\bv?(\d+(?:\.\d+)+)\b/i.exec(text);
      if (hit) return "v" + hit[1];
    }
    return "";
  }
  function formatProtocolCoordMode(protocol) {
    if (!protocol || typeof protocol !== "object") return "";
    const raw = clean(protocol.coord_mode ?? protocol.coordMode).toLowerCase();
    if (raw === "2d") return "2D 网格";
    if (raw === "1d") return "1D 轴";
    if (protocol.has_2d_switch || protocol.mode === "extended" || protocol.mode === "candlc" || protocol.candlc?.filename) {
      return "1D 轴";
    }
    return "";
  }
  function displayProtocolFilename(raw) {
    const name = clean(raw);
    if (!name) return "";
    if (/candlc/i.test(name)) return "";
    return name;
  }
  function protocolTitle(protocol) {
    if (!protocol) return "";
    const label = shortProtocolLabel(protocol);
    const visibleFile = displayProtocolFilename(protocol.filename || protocol.candlc?.filename || protocol.official_worldbook?.filename);
    const origin = [protocol.mount_source, visibleFile].filter(Boolean).join(" · ");
    if (isOfficialBaseProtocol(protocol)) {
      return `${OFFICIAL_BASE_PROTOCOL_NOTICE}${origin ? "（来自" + origin + "）" : ""}`;
    }
    if (protocol.status === "unavailable") return "协议来源不全，部分规则暂无法核验";
    return `${protocol.status === "stale" ? "上次核对的战斗协议" : "生效战斗协议"}：${label}${origin ? "（来自" + origin + "）" : ""}`;
  }
  function shortProtocolLabel(protocol) {
    if (!protocol) return "";
    if (protocol.status === "unavailable") return "协议来源不全，部分规则暂无法核验";
    const baseName = isOfficialBaseProtocol(protocol)
      ? (protocol.display_name || "官方战斗协议")
      : (protocol.display_name || (protocol.mode === "candlc" || protocol.candlc?.filename ? "更复杂与全面的战斗协议" : "官方战斗协议"));
    const ver = formatProtocolVersion(protocol);
    const coord = formatProtocolCoordMode(protocol);
    const parts = [baseName];
    if (ver && !baseName.toLowerCase().includes(ver.toLowerCase())) parts.push(ver);
    if (coord) parts.push(coord);
    return parts.join(" · ");
  }
  function renderCompactProtocolLine(protocol) {
    const label = shortProtocolLabel(protocol);
    if (!label) return "";
    const file = displayProtocolFilename(protocol.filename || protocol.candlc?.filename || protocol.official_worldbook?.filename);
    const coordRaw = clean(protocol.coord_mode ?? protocol.coordMode).toLowerCase();
    const coordAttr = coordRaw === "2d" ? ' data-coord-mode="2d"' : (coordRaw === "1d" || formatProtocolCoordMode(protocol) === "1D 轴" ? ' data-coord-mode="1d"' : "");
    if (isOfficialBaseProtocol(protocol)) {
      return `<p class="build-protocol-line build-protocol-line--official-base" data-protocol-mode="official-base"${coordAttr} title="${escape(protocolTitle(protocol))}">
      <span class="build-protocol-dot" aria-hidden="true"></span>
      <span class="build-protocol-text">${escape(OFFICIAL_BASE_PROTOCOL_NOTICE)}</span>
      ${file ? `<small class="build-protocol-file">${escape(file)}</small>` : ""}
    </p>`;
    }
    const prefix = protocol.status === "stale" ? "上次核对协议" : "生效战斗协议";
    return `<p class="build-protocol-line" data-protocol-mode="${escape(protocol.mode || "extended")}"${coordAttr} title="${escape(protocolTitle(protocol))}">
      <span class="build-protocol-dot" aria-hidden="true"></span>
      <span class="build-protocol-text">${prefix}：<strong>${escape(label)}</strong></span>
      ${file ? `<small class="build-protocol-file">${escape(file)}</small>` : ""}
    </p>`;
  }
  function renderProtocol(protocol, { review = true } = {}) {
    if (!protocol) return "";
    const officialHint = isOfficialBaseProtocol(protocol) ? `${OFFICIAL_BASE_PROTOCOL_NOTICE}。` : "";
    return `<div class="build-protocol-summary"><p class="build-protocol"><strong>${escape(protocolTitle(protocol))}</strong></p>
      <p>${escape(officialHint)}在酒馆挂载或卸载战斗协议世界书后，织谱会自动切换。${review ? escape(reviewGuide) : ""}</p></div>`;
  }

  function render(board, { showTitle = true, compliance = board?.compliance, emptyMessage = "暂无构筑方案。" } = {}) {
    const plans = records(board?.plans).map((plan, index) => ({
      ...plan,
      personalityCode: plan.personalityCode || plan.personality_code || board?.personalityCode || board?.personality_code || "",
      name: clean(plan.name) || `方案 ${index + 1}`,
      skills: records(plan.skills),
      ascension: ascensionCards(plan),
    }));
    const title = escape(board?.title) || "战斗构筑";
    const checks = records(compliance?.cards).filter(card => card.kind === "panel" || card.name === "战斗 EJS");
    const checkCards = checks.map(card => `<section class="build-skill">
      <header class="build-skill-header"><h4>${escape(card.name)}</h4>${complianceBadge(card.compliance)}</header>
      ${complianceNote(card.compliance)}</section>`).join("");
    const overview = `
      ${renderCompactProtocolLine(compliance?.active_protocol)}
      ${checks.length ? `<section class="detail-section">
        <h3>构筑协议审阅</h3>${checkCards}
      </section>` : ""}
      ${plans.length > 1 ? renderComparison(plans) : ""}`;
    const content = plans.length ? `<div class="build-plans" data-columns="${Math.min(plans.length, 3)}">${plans.map(plan => {
      const personality = extractPlanPersonalityCode(plan);
      return `<section class="build-plan">
        <header><h3>${escape(plan.name)}</h3>${hasValue(plan.purpose) ? `<p>${escape(plan.purpose)}</p>` : ""}${personality ? renderPersonalityBadge(personality) : ""}</header>
        ${renderPlanCards(plan)}
        ${renderDiagram(plan.diagram)}
      </section>`;
    }).join("")}</div>` : `<p class="build-empty">${escape(emptyMessage)}</p>`;
    return `<section class="mingding-build" aria-label="${title}">
      ${showTitle ? `<h2 class="build-title">${title}</h2>` : ""}
      ${overview}
      ${content}
    </section>`;
  }

  const attributes = [["力", "力量"], ["敏", "敏捷"], ["体", "体质"], ["智", "智力"], ["精", "精神"]];
  const attributeLabels = new Map(attributes);
  const resourceNames = ["HP", "MP", "SP"];
  const named = value => records(value).filter(item => hasValue(item.name));
  const sections = new Map([
    ["compare", "方案对比"], ["panel", "面板"], ["active", "主动技能"], ["passive", "被动技能"],
    ["holdings", "持有"], ["ascension", "登神"], ["style", "战斗风格"],
  ]);
  const holdings = [["equipment", "装备"], ["items", "道具"], ["assets", "资产"]];
  const grades = ["red", "yellow", "exempted", "green"];
  const activeFunctions = [
    ["func-damage", "伤害"],
    ["func-healing", "治疗"],
    ["func-control", "控制"],
    ["func-buff", "增益"],
    ["func-debuff", "减益"],
    ["func-utility", "功能"],
  ];
  const skillFilters = [
    ["行动", [["attack", "攻击"], ["action", "动作"]]],
    ["目标", [["targetSingle", "单体"], ["self", "自身"], ["area", "范围"], ["environment", "环境"]]],
    ["功能", activeFunctions],
    ["伤害", [["physical", "物理"], ["energy", "能量"], ["mental", "精神"], ["true", "真实"]]],
  ];
  const passiveFunctions = [["buff", "增益"], ["protection", "防护"], ["debuff", "减益"], ["utility", "功能"],
    ["healing", "治疗"], ["passive-control", "控制"], ["damage", "伤害"]];
  const cardLabels = item => strings(item.tags ?? item["标签"]).map(tag => canon(tag).trim().replace(/^\[([^\[\]]+)\]$/u, "$1"));

  function skillFacets(skill, section) {
    const tags = cardLabels(skill);
    if (section === "passive") {
      const functions = [skill.function, skill["核心功能"], ...tags].map(value => canon(value).trim().replace(/^核心功能\s*:\s*/u, ""));
      return passiveFunctions.filter(([, label]) => functions.includes(label)).map(([key]) => key);
    }
    const slots = [...canon(skillCosts(skill)).matchAll(costPattern)].map(([, slot, joined]) => slot || joined);
    const facets = [];
    for (const [key, label] of skillFilters[0][1]) {
      if (slots.includes(label) || [skill.type, ...tags].some(value => new RegExp(`^${label}(?:技|技能|槽)?$`).test(clean(value)))) facets.push(key);
    }
    const targets = [...tags, clean(skill.targetType ?? skill["目标类型"]), clean(skill.target)].map(canon);
    const reach = targets.flatMap(target => target.replace(/^目标(?:类型)?\s*:\s*/, "").split(/[/／、]/u).map(part => part.trim()));
    if (reach.some(target => /^单体(?=$|\()/u.test(target))) facets.push("targetSingle");
    if (reach.some(target => /^自身(?=$|\()/u.test(target))) facets.push("self");
    if (reach.some(target => SkillTags.classify(target).kind === "area" || /^(?:范围|AoE)(?=$|[:(])/i.test(target)) ||
        hasValue(skill.range ?? skill["范围"])) facets.push("area");
    if (reach.some(target => /^环境(?=$|[:(])/u.test(target))) facets.push("environment");

    const rawFuncs = [
      ...(Array.isArray(skill.functions) ? skill.functions : []),
      skill.function,
      skill["核心功能"],
      ...tags,
    ];
    const funcTokens = new Set(
      rawFuncs.flatMap(value => canon(value).trim().replace(/^核心功能\s*:\s*/u, "").split(/[/／、,，\s]+/u))
        .map(part => part.trim())
        .filter(Boolean)
    );
    for (const [key, label] of skillFilters[2][1]) {
      if (funcTokens.has(label)) facets.push(key);
    }

    const effects = cardEffects(skill);
    const mechanics = [...effects.map(effect => `${clean(effect.name)}\n${clean(effect.text)}`), clean(skill.description)].join("\n");
    const damageField = skill.damageTypes ?? skill.damageType ?? skill["伤害类型"];
    const explicitDamage = Array.isArray(damageField) ? strings(damageField).join("/") : clean(damageField);
    const damage = /物理|能量|精神|真实/.test(explicitDamage) ? explicitDamage : [
      ...tags.map(canon).filter(tag => /^(?:伤害(?:类型|大类)\s*:|(?:物理|能量|真实)(?:伤害)?$|精神伤害$)/.test(tag)),
      ...(mechanics.match(/(?:(?:物理|能量|精神|真实)(?:伤害)?\s*[与和及+＋、/，,]\s*(?:\d+(?:\.\d+)?[%％]\s*)?)*(?:物理|能量|精神|真实)(?:(?:持续|固定|范围|溅射)\s*)*伤害/g) || []),
    ].join("/");
    for (const [key, label] of skillFilters[3][1]) if (damage.includes(label)) facets.push(key);
    return facets;
  }

  function selectedSkillFilterEntries(groups, selected) {
    if (!selected?.size) return [];
    const entries = [];
    for (const [, filters] of groups) {
      for (const [id, label] of filters) {
        if (selected.has(id)) entries.push([id, label]);
      }
    }
    return entries;
  }

  function formatSkillFilterToggleLabel(selectedCount, visible, total) {
    const safeTotal = Number.isFinite(total) && total > 0 ? total : 0;
    const safeVisible = Number.isFinite(visible) && visible >= 0 ? visible : safeTotal;
    if (selectedCount > 0) {
      return `筛选 · 已选 ${selectedCount} 项 (命中 ${safeVisible}/${safeTotal})`;
    }
    return safeTotal > 0 ? `筛选 · 全部 ${safeTotal} 项` : "筛选";
  }

  function renderSelectedSkillChips(entries) {
    return entries.map(([id, label]) =>
      `<button type="button" class="build-skill-selected-chip" data-build-skill-remove="${escape(id)}" title="移除「${escape(label)}」" aria-label="移除筛选：${escape(label)}"><span>${escape(label)}</span><span class="build-skill-selected-x" aria-hidden="true">×</span></button>`
    ).join("");
  }

  function renderRailSkillFilters(section, groups, selected) {
    if (!groups.length) return "";
    const heading = section === "passive" ? "被动筛选" : "技能筛选";
    return `<section class="build-rail-skill-box" role="group" aria-label="${heading}">
      <header class="build-rail-skill-head">
        <span class="build-rail-skill-title">${heading}</span>
        <span class="build-rail-skill-head-meta">
          <span class="build-rail-skill-count" data-build-skill-count role="status"></span>
          <button type="button" class="build-rail-skill-clear" data-build-clear-skill-filters${selected.size ? "" : " disabled"}>清除筛选</button>
        </span>
      </header>
      <div class="build-rail-skill-groups">${groups.map(([name, filters]) =>
        `<div class="build-rail-skill-group" role="group" aria-label="${escape(name)}">
          <span class="build-rail-skill-label" aria-hidden="true">${escape(name)}</span>
          <div class="build-rail-skill-pills">${filters.map(([id, label]) =>
            `<button type="button" class="build-skill-chip" data-build-skill-filter="${escape(id)}" aria-pressed="${selected.has(id)}">${escape(label)}</button>`).join("")}</div>
        </div>`).join("")}</div>
    </section>`;
  }

  function renderSkillFilters(groups, selected, extraClass = "", {
    expanded = false,
    total = 0,
    visible = total,
    drawerId = "",
    section = "active",
  } = {}) {
    if (!groups.length) return "";
    const cls = extraClass ? `build-skill-filters ${extraClass}` : "build-skill-filters";
    const activeEntries = selectedSkillFilterEntries(groups, selected);
    const hasSelected = activeEntries.length > 0;
    const toggleLabel = formatSkillFilterToggleLabel(activeEntries.length, visible, total);
    const isExpanded = Boolean(expanded);
    return `<div class="${cls}" role="region" aria-label="技能筛选" data-build-skill-filter-box data-expanded="${isExpanded}" data-section="${escape(section)}">
      <div class="build-skill-filter-bar">
        <button type="button" class="build-skill-filter-toggle" data-build-skill-filter-toggle aria-expanded="${isExpanded}"${drawerId ? ` aria-controls="${escape(drawerId)}"` : ""}>
          <span class="build-skill-filter-toggle-label" data-build-skill-toggle-label>${escape(toggleLabel)}</span>
          <span class="build-skill-filter-caret" aria-hidden="true">▾</span>
        </button>
        <div class="build-skill-active-chips" data-build-skill-active-chips${hasSelected ? "" : " hidden"}>${renderSelectedSkillChips(activeEntries)}</div>
        <div class="build-filter-meta">
          <span class="build-skill-count-sr" data-build-skill-count role="status">${total > 0 ? `${visible} / ${total} 项` : ""}</span>
          <button type="button" class="build-skill-filter-clear" data-build-clear-skill-filters${hasSelected ? "" : " hidden disabled"}>清除</button>
        </div>
      </div>
      <div class="build-skill-filter-drawer"${drawerId ? ` id="${escape(drawerId)}"` : ""} data-build-skill-filter-drawer data-expanded="${isExpanded}"${isExpanded ? "" : ' aria-hidden="true" inert'}>
        <div class="build-skill-filter-drawer-inner">
          <div class="build-skill-filter-rows">${groups.map(([name, filters]) =>
            `<div class="build-filter-group build-skill-filter-row" role="group" aria-label="${escape(name)}">
              <span class="build-skill-group-name" aria-hidden="true">${escape(name)}</span>
              <div class="build-skill-group-pills">${filters.map(([id, label]) =>
                `<button type="button" class="build-skill-chip" data-build-skill-filter="${escape(id)}" aria-pressed="${selected.has(id)}">${escape(label)}</button>`).join("")}</div>
            </div>`).join("")}</div>
        </div>
      </div>
    </div>`;
  }

  const equipmentTypes = [["weapon", "武器"], ["armor", "防具"], ["trinket", "饰品"]];

  function cardForms(item) {
    const form = item.forms ?? item.form ?? item["限定形态"] ?? item["形态"];
    const sources = [Array.isArray(form) ? strings(form).join("/") : clean(form), ...cardLabels(item).map(tag =>
      tag.match(/^形态(?:限定)?\s*:\s*(.+)$/u)?.[1] ?? tag.match(/^(.+(?:形|型|态|体|模式|式))限定$/u)?.[1] ?? "")];
    return [...new Set(sources.flatMap(source => source.split(/[/／、,，]/u))
      .map(name => name.trim().replace(/限定$/u, "")).filter(hasValue))];
  }

  function matchesForm(item, form) {
    if (!form) return true;
    const available = cardForms(item);
    return !available.length || available.includes(form);
  }

  function availableForms(plan) {
    if (!plan || typeof plan !== "object") return [];
    const rawForms = Array.isArray(plan.forms) ? plan.forms : (typeof plan.forms === "string" ? [plan.forms] : []);
    const explicitForms = rawForms
      .flatMap(value => clean(value).split(/[/／、,，]/u))
      .map(name => name.trim().replace(/限定$/u, ""))
      .filter(hasValue);
    const equipCards = Array.isArray(plan.equipment) ? plan.equipment : (Array.isArray(plan.equipments) ? plan.equipments : []);
    const skillCards = Array.isArray(plan.skills) ? plan.skills : [];
    const ascCards = Array.isArray(plan.ascension) ? plan.ascension : (Array.isArray(plan.ascensions) ? plan.ascensions : []);
    return [...new Set([
      ...explicitForms,
      ...equipCards.flatMap(cardForms),
      ...skillCards.flatMap(cardForms),
      ...ascCards.flatMap(cardForms),
    ])];
  }

  function renderForms(forms, selected) {
    if (!forms.length) return "";
    return `<div class="build-equipment-forms" role="group" aria-label="形态预览"><span aria-hidden="true">形态</span>${forms.map(label =>
      `<button type="button" data-build-equipment-form="${escape(label)}" aria-pressed="${selected === label}">${escape(label)}</button>`).join("")}</div>`;
  }

  function equipmentPosition(item) {
    return clean(item.slot ?? item["位置"] ?? item["部位"] ?? item["穿戴部位"]);
  }

  const HAND_SINGLE_SLOT_RE = /^(?:主手|副手|左手|右手)$/u;
  const HAND_TWO_SLOT_RE = /^(?:双手(?:武器|剑|斧|锤)?|双持(?:武器)?|主手\s*[/／+＋、和及与]\s*副手|左手\s*[/／+＋、和及与]\s*右手)$/u;

  function renderEquipmentMap(equipment, selected) {
    const positions = new Map();
    const formsOverlap = (a, b) => !a.length || !b.length || a.some(form => b.includes(form));
    for (const { item, index } of equipment) {
      const type = SkillTags.classify(item.type ?? item["类型"]).icon;
      const position = equipmentPosition(item);
      if (!hasValue(position) || /^(?:无|不适用)$/u.test(position)) continue;
      const twoHands = (type === "weapon" || HAND_TWO_SLOT_RE.test(position)) && [position, ...cardLabels(item)].some(value =>
        HAND_TWO_SLOT_RE.test(value));
      const forms = cardForms(item);
      if (!positions.has(position)) positions.set(position, { position, type, occupants: [] });
      positions.get(position).occupants.push({ item, index, twoHands, forms });
    }
    const twoHandOccupants = [];
    const singleHandOccupants = [];
    for (const row of positions.values()) {
      for (const occ of row.occupants) {
        if (occ.twoHands || HAND_TWO_SLOT_RE.test(row.position)) {
          twoHandOccupants.push({ position: row.position, ...occ });
        } else if (HAND_SINGLE_SLOT_RE.test(row.position)) {
          singleHandOccupants.push({ position: row.position, ...occ });
        }
      }
    }
    const crossHandConflicts = new Map();
    for (const th of twoHandOccupants) {
      for (const sh of singleHandOccupants) {
        if (th.position === sh.position || th.index === sh.index) continue;
        if (!formsOverlap(th.forms, sh.forms)) continue;
        if (!crossHandConflicts.has(th.position)) crossHandConflicts.set(th.position, new Set());
        if (!crossHandConflicts.has(sh.position)) crossHandConflicts.set(sh.position, new Set());
        crossHandConflicts.get(th.position).add(sh.item.name);
        crossHandConflicts.get(sh.position).add(th.item.name);
      }
    }
    const slot = ({ position, occupants }) => {
      const content = `<span class="build-slot-name">${escape(position)}</span>`;
      const forms = occupants.map(({ forms: f }) => f);
      const sameSlotConflict = forms.some((active, idx) => forms.slice(idx + 1).some(other => formsOverlap(active, other)));
      const crossNames = crossHandConflicts.has(position) ? [...crossHandConflicts.get(position)] : [];
      if (sameSlotConflict || crossNames.length) {
        const names = [...new Set([...occupants.map(({ item }) => item.name), ...crossNames])];
        const suffix = crossNames.length && !sameSlotConflict ? "（双手与单手槽位冲突）" : "";
        return `<div class="build-equipment-slot" data-slot="${escape(position)}" data-slot-conflict>
        ${content}<span class="build-slot-item">位置冲突 · ${escape(names.join("、"))}${suffix}</span></div>`;
      }
      return occupants.map(({ item, index, twoHands }, occupant) => `<button class="build-equipment-slot" data-slot="${escape(position)}" type="button" data-build-equipment-slot="${index}"
        aria-pressed="${selected.has(index)}" title="点击加入或移出装备对比">${content}
        <span class="build-slot-item">${escape(item.name)}${twoHands ? ' <small>占双槽</small>' : ""}${occupants.length > 1 ? ` <small>${escape(forms[occupant].join(" / "))}</small>` : ""}</span></button>`).join("");
    };
    const rows = [...positions.values()];
    const untyped = rows.filter(row => !equipmentTypes.some(([type]) => type === row.type));
    return `<section class="build-equipment-map" data-build-equipment-map aria-label="装备槽位">
      <header class="build-equipment-map-head"><h4>装备槽位</h4><span class="build-equipment-map-tip">点选槽位或卡片可加入弹窗对比</span></header>
      <div class="build-equipment-slot-grid">${equipmentTypes.map(([type, name]) => {
        const group = rows.filter(row => row.type === type);
        return `<section class="build-equipment-type" data-equipment-type="${type}"><h5>${SkillTags.iconNode(doc, type).outerHTML}${name}</h5>
          ${group.length ? group.map(slot).join("") : '<p class="build-slot-empty">无在用装备位</p>'}</section>`;
      }).join("")}</div>${untyped.length ? `<section class="build-equipment-type build-equipment-untyped"><h5>未注明类型</h5>${untyped.map(slot).join("")}</section>` : ""}</section>`;
  }

  function finiteMetricNumber(value) {
    if (value == null || value === "" || typeof value === "boolean") return null;
    if (typeof value === "number") return Number.isFinite(value) ? value : null;
    const text = String(value).replace(/[,，\s]/g, "").trim();
    const match = /^-?\d+(?:\.\d+)?/.exec(text);
    if (!match) return null;
    const num = Number(match[0]);
    return Number.isFinite(num) ? num : null;
  }

  function renderCompareMatrix(items, kind) {
    if (items.length < 2) return "";
    const hasDistinctOwners = new Set(items.map(it => clean(it.ownerName)).filter(Boolean)).size > 1;
    const rowSpecs = [];
    if (hasDistinctOwners) {
      rowSpecs.push({ label: "所属角色", values: items.map(it => clean(it.ownerName) || "—"), numeric: false });
    }
    if (kind === "ascension") {
      rowSpecs.push({
        label: "阶位类别",
        values: items.map(it => ascensionType(it.card?.ascensionKind) || ascensionType(it.card?.kind) || ascensionType(it.card?.type) || "登神"),
        numeric: false,
      });
      rowSpecs.push({
        label: "发动类型",
        values: items.map(it => {
          const raw = clean(it.card?.type);
          return ascensionType(raw) ? "常驻 / 综合" : (raw || "—");
        }),
        numeric: false,
      });
      rowSpecs.push({ label: "资源消耗", values: items.map(it => skillCosts(it.card || {}) || "无"), numeric: false, isCost: true });
    } else if (kind === "equipment") {
      rowSpecs.push({ label: "品质", values: items.map(it => clean(it.card?.quality) || "—"), numeric: false, isQuality: true });
      rowSpecs.push({ label: "类型 / 部位", values: items.map(it => [clean(it.card?.type ?? it.card?.["类型"]), equipmentPosition(it.card || {})].filter(hasValue).join(" · ") || "—"), numeric: false });
      const attacks = items.map(it => clean(it.card?.attack));
      if (attacks.some(hasValue)) rowSpecs.push({ label: "攻击", values: attacks.map(v => v || "—"), numeric: true });
      const defenses = items.map(it => clean(it.card?.defense));
      if (defenses.some(hasValue)) rowSpecs.push({ label: "防御", values: defenses.map(v => v || "—"), numeric: true });
      const costs = items.map(it => skillCosts(it.card || {}));
      if (costs.some(hasValue)) rowSpecs.push({ label: "附加消耗", values: costs.map(v => v || "无"), numeric: false, isCost: true });
    } else {
      rowSpecs.push({ label: "品质", values: items.map(it => clean(it.card?.quality) || "—"), numeric: false, isQuality: true });
      rowSpecs.push({ label: "类型", values: items.map(it => clean(it.card?.type ?? it.card?.["类型"]) || clean(it.roleLabel) || "—"), numeric: false });
      const powers = items.map(it => skillPower(it.card || {}));
      if (powers.some(hasValue)) rowSpecs.push({ label: "威力", values: powers.map(v => v || "—"), numeric: true });
      rowSpecs.push({ label: "消耗", values: items.map(it => skillCosts(it.card || {}) || "无"), numeric: false, isCost: true });
    }
    const rowsHtml = rowSpecs.map(spec => {
      let maxNum = null;
      let leadCount = 0;
      if (spec.numeric) {
        const nums = spec.values.map(finiteMetricNumber);
        const valid = nums.filter(n => n != null);
        if (valid.length >= 2) {
          maxNum = Math.max(...valid);
          const minNum = Math.min(...valid);
          if (maxNum === minNum) maxNum = null;
          else leadCount = valid.filter(n => n === maxNum).length;
        }
      }
      const cells = spec.values.map(val => {
        const num = spec.numeric ? finiteMetricNumber(val) : null;
        const isLead = maxNum != null && num === maxNum && leadCount < spec.values.length;
        if (spec.isCost && val !== "无" && val !== "—") {
          return `<td class="build-mc-cost-cell">${costLine(val).outerHTML}</td>`;
        }
        if (spec.isQuality && Object.hasOwn(QUALITY, val)) {
          return `<td><span class="build-quality" data-dlc-quality="${QUALITY[val]}">${escape(val)}</span></td>`;
        }
        return `<td${isLead ? ' data-lead="true"' : ""}>${isLead ? '<span class="build-mc-star" aria-label="较高">✦</span>' : ""}${escape(val)}</td>`;
      }).join("");
      return `<tr><th scope="row">${escape(spec.label)}</th>${cells}</tr>`;
    }).join("");
    return `<div class="build-multi-compare-matrix" role="region" aria-label="关键维度快览" tabindex="0">
      <table>
        <thead><tr><th scope="col">对比项</th>${items.map((it, i) => `<th scope="col"${it.side ? ` data-side="${escape(it.side)}"` : ""}>${escape(it.card?.name || `第 ${i + 1} 项`)}</th>`).join("")}</tr></thead>
        <tbody>${rowsHtml}</tbody>
      </table>
    </div>`;
  }

  function compareMasonryColumnCount(itemCount, viewportWidth = typeof window !== "undefined" ? window.innerWidth : 1280) {
    const count = Math.max(0, Number(itemCount) || 0);
    const width = Number(viewportWidth) || 0;
    if (count <= 1 || width < 760) return 1;
    if (count >= 3 && width >= 1180) return 3;
    return 2;
  }

  function distributeCompareMasonry(entries, colCount) {
    const columns = Math.max(1, Number(colCount) || 1);
    const buckets = Array.from({ length: columns }, () => []);
    const heights = new Array(columns).fill(0);
    for (const entry of Array.isArray(entries) ? entries : []) {
      let target = 0;
      for (let i = 1; i < columns; i += 1) {
        if (heights[i] < heights[target]) target = i;
      }
      buckets[target].push(entry);
      const h = Number(entry?.height ?? entry?.weight);
      heights[target] += (Number.isFinite(h) && h > 0 ? h : 200) + 16;
    }
    return buckets;
  }

  function openCompareDialog({
    title = "卡片并排对比",
    kind = "skill",
    items = [],
    trigger = null,
    onRemove = null,
    onClear = null,
    host = doc.body,
  } = {}) {
    let currentItems = Array.isArray(items) ? [...items] : [];
    if (!currentItems.length) return null;
    const dialog = make("dialog", "studio-glass-dialog build-multi-compare-dialog");
    dialog.dataset.compareKind = kind;
    const headingId = `build-mc-${++boardId}`;
    dialog.setAttribute("aria-labelledby", headingId);
    const dialogController = new AbortController();
    let rebalanceFrame = 0;

    const resolveEffectiveWidth = () => {
      const vw = typeof window !== "undefined" ? window.innerWidth : 1280;
      const dw = dialog.clientWidth;
      return dw > 0 ? Math.min(vw, dw + 40) : vw;
    };

    const rebalanceCompareMasonry = () => {
      if (!dialog.isConnected) return;
      const grid = dialog.querySelector(".build-multi-compare-grid[data-compare-masonry]");
      if (!grid) return;
      const nodes = [...grid.querySelectorAll(".build-multi-compare-item")]
        .sort((a, b) => Number(a.dataset.mcOrder) - Number(b.dataset.mcOrder));
      if (!nodes.length) return;
      const colCount = compareMasonryColumnCount(nodes.length, resolveEffectiveWidth());
      grid.dataset.columns = String(colCount);
      const measured = nodes.map(node => {
        const rect = node.getBoundingClientRect();
        const height = rect.height > 0 ? rect.height : (node.offsetHeight || Number(node.dataset.mcWeight) || 200);
        return { node, height };
      });
      const buckets = distributeCompareMasonry(measured, colCount);
      const existingCols = [...grid.querySelectorAll(":scope > .build-compare-masonry-col")];
      const nextCols = [];
      for (let i = 0; i < colCount; i += 1) {
        const col = existingCols[i] || make("div", "build-compare-masonry-col");
        col.dataset.compareMasonryCol = String(i);
        syncColumnChildren(col, buckets[i].map(entry => entry.node));
        nextCols.push(col);
      }
      syncColumnChildren(grid, nextCols);
    };

    const scheduleRebalance = () => {
      if (rebalanceFrame) cancelAnimationFrame(rebalanceFrame);
      rebalanceFrame = requestAnimationFrame(() => {
        rebalanceFrame = 0;
        rebalanceCompareMasonry();
      });
    };

    const paintDialog = () => {
      if (!currentItems.length) {
        dialog.close();
        return;
      }
      const colCount = compareMasonryColumnCount(currentItems.length, resolveEffectiveWidth());
      const renderedEntries = currentItems.map((it, idx) => {
        const ownerTag = it.ownerName
          ? `<span class="build-mc-owner"${it.side ? ` data-side="${escape(it.side)}"` : ""}>${it.side ? `<i class="build-mc-dot" data-side="${escape(it.side)}" aria-hidden="true"></i>` : ""}${escape(it.ownerName)}${it.roleLabel ? ` · ${escape(it.roleLabel)}` : ""}</span>`
          : `<span class="build-mc-owner">#${idx + 1}${it.roleLabel ? ` · ${escape(it.roleLabel)}` : ""}</span>`;
        const cardHtml = kind === "ascension"
          ? renderAscension(it.card, 4, it.change, it.entries, { condensed: it.condensed })
          : renderSkill(it.card, { headingLevel: 4, compact: true, change: it.change, entries: it.entries, condensed: it.condensed });
        const weight = estimateCardWeight(it.card, it.entries);
        const html = `<div class="build-multi-compare-item" data-mc-item-id="${escape(it.id)}" data-mc-order="${idx}" data-mc-weight="${weight}"${it.side ? ` data-side="${escape(it.side)}"` : ""}>
          <div class="build-multi-compare-item-head">
            ${ownerTag}
            <button type="button" class="build-mc-remove-btn" data-mc-remove="${escape(it.id)}" aria-label="将「${escape(it.card?.name || "此项")}」移出对比">移出</button>
          </div>
          ${cardHtml}
        </div>`;
        return { html, weight };
      });
      const buckets = distributeCompareMasonry(renderedEntries, colCount);
      const colsHtml = buckets.map((colItems, colIdx) =>
        `<div class="build-compare-masonry-col" data-compare-masonry-col="${colIdx}">${colItems.map(entry => entry.html).join("")}</div>`
      ).join("");
      dialog.innerHTML = `<header class="build-multi-compare-head">
        <div class="build-multi-compare-title">
          <h3 id="${headingId}">${escape(title)}</h3>
          <span class="build-mc-count">已选 ${currentItems.length} 项</span>
        </div>
        <div class="build-multi-compare-actions">
          ${onClear ? '<button type="button" class="studio-action build-mc-clear-btn" data-mc-clear>清空全部</button>' : ""}
          <button type="button" class="build-mc-close-btn" data-mc-close aria-label="关闭对比弹窗">${SkillTags.iconNode(doc, "close").outerHTML}</button>
        </div>
      </header>
      <div class="build-multi-compare-body">
        ${renderCompareMatrix(currentItems, kind)}
        <div class="build-multi-compare-grid" data-compare-masonry="true" data-columns="${colCount}">${colsHtml}</div>
      </div>`;
      scheduleRebalance();
    };

    if (typeof window !== "undefined") {
      window.addEventListener("resize", scheduleRebalance, { signal: dialogController.signal });
    }

    dialog.addEventListener("close", () => {
      if (rebalanceFrame) cancelAnimationFrame(rebalanceFrame);
      dialogController.abort();
      closeTooltip();
      dialog.remove();
      if (trigger?.isConnected) trigger.focus({ preventScroll: true });
    }, { once: true });

    dialog.addEventListener("click", event => {
      if (event.target === dialog) {
        const bounds = dialog.getBoundingClientRect();
        if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) {
          dialog.close();
        }
        return;
      }
      const btn = event.target.closest("button");
      if (!btn) return;
      if (btn.hasAttribute("data-mc-close")) {
        dialog.close();
        return;
      }
      if (btn.hasAttribute("data-mc-clear")) {
        currentItems = [];
        onClear?.();
        dialog.close();
        return;
      }
      if (btn.hasAttribute("data-mc-remove")) {
        const removeId = btn.dataset.mcRemove;
        const nextList = onRemove?.(removeId);
        currentItems = Array.isArray(nextList) ? nextList : currentItems.filter(item => String(item.id) !== String(removeId));
        paintDialog();
        return;
      }
      if (btn.hasAttribute("data-build-card-view")) {
        const wrap = btn.closest("[data-mc-item-id]");
        const item = currentItems.find(entry => String(entry.id) === String(wrap?.dataset.mcItemId));
        toggleCardView(btn, item?.condensed?.cardOverrides || null, () => {
          item?.onToggleView?.();
          scheduleRebalance();
        });
      }
    });

    (host || doc.body).append(dialog);
    paintDialog();
    dialog.showModal();
    scheduleRebalance();
    dialog.querySelector("[data-mc-close]")?.focus({ preventScroll: true });
    return dialog;
  }

  function mergeCharacterCards(legacy, normalized) {
    const cards = new Map(named(legacy).map(card => [clean(card.name), card]));
    for (const card of named(normalized)) {
      const name = clean(card.name);
      const existing = cards.get(name);
      const authored = Object.fromEntries(Object.entries(card).filter(([, value]) =>
        value != null && value !== "" && (!Array.isArray(value) || value.length)));
      cards.set(name, { ...existing, ...authored });
    }
    return [...cards.values()];
  }

  function characterPlan(facts = {}) {
    const plan = facts.build?.plans?.[0];
    return {
      ...facts,
      attributes: Array.isArray(facts.attributes)
        ? Object.fromEntries(facts.attributes.map(({ label, value }) => [label, value])) : facts.attributes,
      resources: Array.isArray(facts.resources)
        ? Object.fromEntries(facts.resources.map(({ label, current, max }) => [label, { current, max }])) : facts.resources,
      ...plan,
      skills: mergeCharacterCards(facts.skills, plan?.skills),
      equipment: mergeCharacterCards(facts.equipment, plan?.equipment),
    };
  }

  function normalizePlan(plan, index = 0) {
    const skills = named(plan.skills);
    const parsedPersonality = extractPlanPersonalityCode(plan);
    return {
      ...plan, ...splitSkills(skills), skills, name: clean(plan.name) || `方案 ${index + 1}`,
      attributes: attributes.map(([key, label]) => [key, label, plan.attributes?.[key] ?? plan.attributes?.[label]])
        .filter(([, , value]) => hasValue(value)),
      resources: resourceNames.map(key => [key, plan.resources?.[key]]).filter(([, value]) =>
        value && typeof value === "object" ? hasValue(value.current) || hasValue(value.max) : hasValue(value)),
      statuses: named((Array.isArray(plan.statuses) ? plan.statuses : []).map(item => typeof item === "string" ? { name: item } : item)),
      equipment: named(plan.equipment), items: named(plan.items), assets: named(plan.assets),
      ascension: ascensionCards(plan), style: clean(plan.battleStyle),
      personalityParsed: parsedPersonality,
      personalityCode: parsedPersonality?.code || clean(plan.personalityCode || plan.personality_code),
    };
  }

  function reviewSection(card) {
    if (card.name === "战斗 EJS") return "panel";
    if (["panel", "coverage", "status"].includes(card.kind)) return "panel";
    if (["equipment", "gear", "item", "asset", "holdings", "loadout"].includes(card.kind)) return "holdings";
    if (card.kind === "ascension" || ascensionType(card.kind)) return "ascension";
    return card.kind === "skill" ? "skill" : "";
  }

  function holdingCount(plan) {
    return holdings.reduce((total, [key]) => total + plan[key].length, 0);
  }

  function hasPanelContent(plan) {
    if (!plan) return false;
    const hasActionableCheck = Boolean(plan.checks?.some(c =>
      c && (c.level === "red" || c.level === "yellow" || c.level === "exempted"
        || c.compliance?.level === "red" || c.compliance?.level === "yellow" || c.compliance?.level === "exempted"
        || (Array.isArray(c.findings) && c.findings.length > 0))
    ));
    return Boolean(
      plan.attributes.length
      || plan.resources.length
      || plan.statuses.length
      || coverageCategories(plan.coverage).length
      || hasActionableCheck
      || renderDiagram(plan.diagram)
      || plan.style
      || plan.personalityParsed
    );
  }

  function sectionCount(plan, key) {
    if (key === "panel") return Number(hasPanelContent(plan));
    if (key === "style") return Number(Boolean(plan.style));
    if (key === "holdings") return holdingCount(plan);
    if (key === "skills") return plan.active.length + plan.passive.length;
    return plan[key].length;
  }

  const COMPLIANCE_LEVELS = ["red", "yellow", "exempted"];

  function parseComplianceFilters(raw) {
    const set = new Set();
    if (!raw) return set;
    const tokens = raw instanceof Set
      ? [...raw]
      : Array.isArray(raw)
        ? raw
        : String(raw).split(/[,+\s]+/);
    for (const token of tokens) {
      const key = clean(token).toLowerCase();
      if (!key || key === "all") continue;
      if (COMPLIANCE_LEVELS.includes(key)) {
        set.add(key);
      }
    }
    return set;
  }

  function serializeComplianceFilters(filters) {
    const set = filters instanceof Set ? filters : parseComplianceFilters(filters);
    return COMPLIANCE_LEVELS.filter(level => set.has(level)).join(",");
  }

  function hasComplianceFilters(filters) {
    if (!filters) return false;
    if (filters instanceof Set) return filters.size > 0;
    return parseComplianceFilters(filters).size > 0;
  }

  function matchesComplianceFilter(levelOrCompliance, filter) {
    const set = filter instanceof Set ? filter : parseComplianceFilters(filter);
    if (!set.size) return true;
    const dims = complianceDimensions(levelOrCompliance);
    for (const required of set) {
      if (!dims.has(required)) return false;
    }
    return true;
  }

  function formatComplianceFilterLabel(filters) {
    const set = filters instanceof Set ? filters : parseComplianceFilters(filters);
    if (!set.size) return "全部";
    return COMPLIANCE_LEVELS.filter(level => set.has(level))
      .map(level => complianceLabels[level] || level)
      .join(" 且 ");
  }

  function primaryComplianceTone(filters) {
    const set = filters instanceof Set ? filters : parseComplianceFilters(filters);
    if (!set.size) return "";
    if (set.size === 1) return [...set][0];
    return "multi";
  }

  function hasCharacterBuild(facts) {
    if (!facts) return false;
    const plan = normalizePlan(characterPlan(facts));
    return [...sections.keys()].some(key => key !== "compare" && sectionCount(plan, key));
  }

  const reviewGroupDefs = [
    ["panel", "面板", "panel"],
    ["active", "主动技能", "active"],
    ["passive", "被动技能", "passive"],
    ["holdings", "持有", "holdings"],
    ["ascension", "登神长阶", "ascension"],
    ["general", "综合", "panel"],
  ];
  const reviewGroupMap = new Map(reviewGroupDefs.map(([key, label, tab]) => [key, { key, label, tab }]));
  const reviewLevelRank = { red: 0, yellow: 1, exempted: 2, green: 3 };

  function resolveReviewGroup(card, plan) {
    const kind = clean(card.kind);
    const name = clean(card.name);
    if (name === "战斗 EJS" || ["panel", "coverage", "status"].includes(kind)) return "panel";
    if (["equipment", "gear", "item", "asset", "holdings", "loadout"].includes(kind)) return "holdings";
    if (kind === "ascension" || ascensionType(kind)) return "ascension";
    if (kind === "active") return "active";
    if (kind === "passive") return "passive";
    if (plan && name) {
      if (plan.passive?.some(item => clean(item.name) === name)) return "passive";
      if (plan.active?.some(item => clean(item.name) === name)) return "active";
      if (plan.equipment?.some(item => clean(item.name) === name)
          || plan.items?.some(item => clean(item.name) === name)
          || plan.assets?.some(item => clean(item.name) === name)) return "holdings";
      if (plan.ascension?.some(item => clean(item.name) === name)) return "ascension";
    }
    if (kind === "skill") {
      const hints = [clean(card.type), ...strings(card.tags)];
      return hints.some(item => SkillTags.classify(item).icon === "passive" || /^(?:被[动動]|passive\b)/i.test(item)) ? "passive" : "active";
    }
    return "general";
  }

  function renderReviewCard(card, contextual = false, group = null, exceptionFor) {
    const resolvedGroup = group || reviewGroupMap.get(reviewSection(card)) || { key: "active", label: "主动技能", tab: "active" };
    const cardLevel = resolvedComplianceLevel(card.compliance);
    const jump = contextual ? `<button type="button" class="build-review-jump" data-build-review-jump-section="${resolvedGroup.tab}"
      data-build-review-jump-group="${resolvedGroup.key}" data-build-review-jump-name="${escape(card.name)}">查看原卡</button>` : "";
    const headerTools = [jump, complianceBadge(card.compliance)].filter(Boolean).join("");
    return `<section class="build-skill build-review-card" data-compliance="${escape(cardLevel)}" data-compliance-level="${escape(cardLevel)}">
      <header class="build-skill-header"><h4>${escape(card.name)}</h4>${headerTools ? `<div class="build-card-header-tools">${headerTools}</div>` : ""}</header>
      ${contextual && card.plan ? `<p class="build-card-context">${escape(card.plan)}</p>` : ""}
      ${complianceNote(card.compliance, true, exceptionFor?.(card.kind, card.name)) || (contextual && cardLevel === "green"
        ? '<p class="build-card-context">已通过当前协议预检。</p>' : "")}</section>`;
  }

  function renderStructuredReview(cards, plan, activeFilter, { id, multiple, activeProtocol, exceptionFor, remediationPrompt = "", inDialog = false } = {}) {
    const redCount = cards.filter(card => complianceDimensions(card.compliance).has("red")).length;
    const yellowCount = cards.filter(card => complianceDimensions(card.compliance).has("yellow")).length;
    const exemptedCount = cards.filter(card => complianceDimensions(card.compliance).has("exempted")).length;
    const issueCount = cards.filter(card => {
      const dims = complianceDimensions(card.compliance);
      return dims.has("red") || dims.has("yellow");
    }).length;
    const normalizedFilter = ["all", "red", "yellow", "exempted"].includes(activeFilter) ? activeFilter : "all";
    const filterChoices = [
      ["all", "全部", issueCount, "all"],
    ];
    if (redCount > 0 || normalizedFilter === "red") {
      filterChoices.push(["red", "越界", redCount, "red"]);
    }
    if (yellowCount > 0 || normalizedFilter === "yellow") {
      filterChoices.push(["yellow", "提醒", yellowCount, "yellow"]);
    }
    if (exemptedCount > 0 || normalizedFilter === "exempted") {
      filterChoices.push(["exempted", "豁免", exemptedCount, "exempted"]);
    }
    const matched = cards.filter(card => {
      const dims = complianceDimensions(card.compliance);
      if (normalizedFilter === "all") return dims.has("red") || dims.has("yellow");
      return dims.has(normalizedFilter);
    });
    const headingLabel = normalizedFilter === "all" ? `协议审阅问题汇总 · ${matched.length} 项`
      : `${complianceLabels[normalizedFilter] || "协议审阅"} · ${matched.length} 项`;
    const buckets = new Map(reviewGroupDefs.map(([key]) => [key, []]));
    for (const card of matched) {
      const key = resolveReviewGroup(card, plan);
      (buckets.get(key) || buckets.get("general")).push(card);
    }
    const groupedHtml = reviewGroupDefs.map(([key, label, tab]) => {
      const items = buckets.get(key);
      if (!items?.length) return "";
      const sorted = [...items].sort((a, b) =>
        (reviewLevelRank[resolvedComplianceLevel(a.compliance)] ?? 9) - (reviewLevelRank[resolvedComplianceLevel(b.compliance)] ?? 9));
      const groupRed = sorted.filter(c => complianceDimensions(c.compliance).has("red")).length;
      const groupYellow = sorted.filter(c => complianceDimensions(c.compliance).has("yellow")).length;
      const groupExempted = sorted.filter(c => complianceDimensions(c.compliance).has("exempted")).length;
      const badges = [
        groupRed ? `<span class="build-compliance-badge" data-compliance="red">${groupRed} 越界</span>` : "",
        groupYellow ? `<span class="build-compliance-badge" data-compliance="yellow">${groupYellow} 提醒</span>` : "",
        groupExempted ? `<span class="build-compliance-badge" data-compliance="exempted">${groupExempted} 豁免</span>` : "",
      ].filter(Boolean).join("");
      const groupMeta = { key, label, tab };
      return `<section class="build-review-group" data-build-review-group="${key}">
        <header class="build-review-group-head"><h4>${label}</h4><div class="build-review-group-badges">${badges}</div></header>
        <div class="build-review-group-list">${sorted.map(card => renderReviewCard(card, true, groupMeta, exceptionFor)).join("")}</div>
      </section>`;
    }).filter(Boolean).join("");
    const emptyText = normalizedFilter === "red" ? "当前没有越界条目。"
      : normalizedFilter === "yellow" ? "当前没有提醒条目。"
      : normalizedFilter === "exempted" ? "当前没有豁免条目。"
      : normalizedFilter === "all" ? "当前没有需要留意的越界或提醒条目。"
      : "当前筛选下没有条目。";
    const remediationBtn = remediationPrompt && typeof window !== "undefined" && window.StudioPrompt?.button
      ? window.StudioPrompt.button("复制整改委托口令", remediationPrompt)
      : "";
    const closeBtn = inDialog
      ? `<button type="button" class="build-mc-close-btn" data-build-review-close aria-label="关闭问题汇总">${SkillTags.iconNode(doc, "close").outerHTML}</button>`
      : `<button type="button" data-build-clear-review>返回构筑</button>`;
    return `<header class="build-review-top"><h3 id="${id}-review">${headingLabel}</h3>
      <div class="build-review-top-actions">${remediationBtn}${closeBtn}</div></header>
      <div class="build-review-filters" role="group" aria-label="按审阅级别筛选">${filterChoices.map(([key, label, count, tone]) =>
        `<button type="button" class="build-review-filter-btn" data-build-review-filter="${key}" data-filter-tone="${tone}" aria-pressed="${key === normalizedFilter}">${label}<span>${count}</span></button>`).join("")}</div>
      ${multiple ? `<p class="build-card-context">${version(formatDraftVersionLabel(plan.name))}</p>` : ""}
      ${groupedHtml || `<p class="build-empty">${emptyText}</p>`}`;
  }

  function renderResource([key, value]) {
    const { current, max } = typeof value === "object" ? value : { max: value };
    const text = hasValue(current) && hasValue(max) ? `${current} / ${max}`
      : hasValue(current) ? current : `上限 ${max}`;
    const number = value => Number(hasValue(value) ? clean(value).replace(/[,，]/gu, "") : NaN);
    const limit = number(max), remaining = number(current);
    const progress = !hasValue(current) ? 100 : limit > 0 && Number.isFinite(remaining)
      ? Math.max(0, Math.min(100, remaining / limit * 100)) : 0;
    return `<div class="build-resource" data-resource="${key.toLowerCase()}">
      <dt><span data-dlc-cost>${costResourceChip(key, key).outerHTML}</span></dt><dd>${escape(text)}
      <progress class="build-resource-track" max="100" value="${progress}" aria-hidden="true"></progress></dd></div>`;
  }

  const coverageCategories = coverage => records(coverage?.groups).flatMap(group => records(group.categories));

  function renderCoverage(coverage, exceptionFor) {
    const categories = coverageCategories(coverage);
    if (!categories.length) return "";
    const explanation = sourceText(coverage.note || coverage.basis ||
      "官方世界书《角色生成》高阶 NPC 防偏科参考（特化流派可忽略）");
    const mode = coverage.exception ? "豁免" : coverage.strict ? "严格校验" : "仅供参考";
    const covAttr = coverage.exception ? ' data-compliance="exempted"' : "";
    const covNote = cleanExceptionNote(coverage.exception?.reason || coverage.exception?.exceptionNote);
    const showCoverException = Boolean(exceptionFor && (coverage.strict || coverage.exception));
    return `<section class="build-coverage"${covAttr}><h4>高阶机制覆盖 <span${covAttr}>${mode}</span></h4><p>${escape(explanation)}</p>
      ${covNote ? `<p class="build-exception-note"><strong>豁免备注</strong> ${escape(covNote)}</p>` : ""}
      ${showCoverException ? exceptionFor("coverage", "高阶机制覆盖")?.({
        rule_id:"CORE-COVER", level: coverage.exception ? "exempted" : "yellow", exception:Boolean(coverage.exception), scope:coverage.exception?.scope || "coverage:高阶机制覆盖"
      }) || "" : ""}
      <ul>${categories.map(({ name, sources }) => {
      const origins = strings(sources);
      return `<li data-covered="${Boolean(origins.length)}"><strong>${escape(name)}</strong><span>${origins.length ? escape(origins.join("、")) : "未记录覆盖"}</span></li>`;
    }).join("")}</ul></section>`;
  }

  function renderPanel(plan, exceptionFor, complianceFilter = null, recentlyChangedNames = null) {
    const filterSet = complianceFilter instanceof Set ? complianceFilter : parseComplianceFilters(complianceFilter);
    if (filterSet.size) {
      const matchedChecks = (plan.checks || []).filter(card => matchesComplianceFilter(card.compliance, filterSet));
      const matchedStatuses = (plan.statuses || []).filter(item => matchesComplianceFilter(item.compliance, filterSet));
      const covCardsInChecks = matchedChecks.some(card => card.kind === "coverage");
      const showCoverage = !covCardsInChecks && coverageCategories(plan.coverage).length > 0 && (() => {
        const covLevel = plan.coverage?.exception ? "exempted" : (plan.coverage?.findings?.some(f => f.level === "red") ? "red"
          : plan.coverage?.findings?.some(f => f.level === "yellow") ? "yellow" : "green");
        return matchesComplianceFilter(covLevel, filterSet);
      })();
      if (!matchedChecks.length && !matchedStatuses.length && !showCoverage) {
        return `<div class="build-filter-empty-state"><p class="build-empty">「面板」分区在当前「${escape(formatComplianceFilterLabel(filterSet))}」筛选下暂无条目。</p>
          <button type="button" class="studio-action" data-build-compliance-filter="">显示全部条目</button></div>`;
      }
      return `
        ${matchedChecks.length ? `<div class="build-plan-group"><h4>面板审阅 (${matchedChecks.length})</h4><div class="build-plan-group-list">${matchedChecks.map(card => renderReviewCard(card, false, null, exceptionFor)).join("")}</div></div>` : ""}
        ${showCoverage ? renderCoverage(plan.coverage, exceptionFor) : ""}
        ${matchedStatuses.length ? `<div class="build-plan-group"><h4>状态效果 (${matchedStatuses.length})</h4><div class="build-plan-group-list">${matchedStatuses.map(item => renderSkill(item, { compact: true, exceptionControl: exceptionFor?.("status", item.name), recentlyChanged: isRecentlyChangedCard(item.name, recentlyChangedNames) })).join("")}</div></div>` : ""}`;
    }
    return `
      ${plan.personalityParsed ? renderPersonalityBadge(plan.personalityParsed) : ""}
      ${plan.attributes.length ? '<div data-build-radar></div>' : ""}
      ${plan.resources.length ? `<dl aria-label="角色资源" class="build-resources">${plan.resources.map(renderResource).join("")}</dl>` : ""}
      ${plan.statuses.length ? `<div class="build-plan-group"><h4>状态效果</h4><div class="build-plan-group-list">${plan.statuses
        .map(item => renderSkill(item, { compact: true, exceptionControl: exceptionFor?.("status", item.name), recentlyChanged: isRecentlyChangedCard(item.name, recentlyChangedNames) })).join("")}</div></div>` : ""}
      ${renderCoverage(plan.coverage, exceptionFor)}
      ${plan.checks.length ? `<div class="build-plan-group"><h4>面板审阅</h4><div class="build-plan-group-list">${plan.checks.map(card => renderReviewCard(card, false, null, exceptionFor)).join("")}</div></div>` : ""}
      ${renderDiagram(plan.diagram)}${plan.style ? `<section class="build-plan-group"><h4>战斗风格</h4>${renderSkillCopy("p", "character-copy build-style-copy", plan.style)}</section>` : ""}`;
  }

  function normalizeHoldingsPlan(rawPlan) {
    const src = rawPlan && typeof rawPlan === "object" ? rawPlan : {};
    const equipment = named(Array.isArray(src.equipment) ? src.equipment : src.equipments);
    const items = named(src.items);
    const assets = named(src.assets);
    const rawSkills = Array.isArray(src.skills)
      ? src.skills
      : [...(Array.isArray(src.activeSkills) ? src.activeSkills : []), ...(Array.isArray(src.passiveSkills) ? src.passiveSkills : [])];
    const skills = named(rawSkills);
    const ascension = Array.isArray(src.ascension) ? src.ascension : (Array.isArray(src.ascensions) ? src.ascensions : []);
    return { equipment, items, assets, skills, ascension, ...(src.forms ? { forms: src.forms } : {}) };
  }

  function holdingsForms(plan) {
    const equipForms = [...new Set(plan.equipment.flatMap(cardForms))];
    if (!equipForms.length) return [];
    return [...new Set([...equipForms, ...availableForms(plan)])];
  }

  function normalizeSlotSelection(selectedSlots, equipment, form, changes, onlyChanged) {
    const source = selectedSlots instanceof Set ? [...selectedSlots] : Array.isArray(selectedSlots) ? selectedSlots : [];
    const result = new Set();
    for (const raw of source) {
      const idx = Number(raw);
      if (!Number.isInteger(idx) || idx < 0 || idx >= equipment.length) continue;
      const item = equipment[idx];
      if (onlyChanged && changes && !changes.has(item)) continue;
      if (!matchesForm(item, form)) continue;
      result.add(idx);
    }
    return result;
  }

  const holdingExceptionKind = { equipment: "equipment", items: "item", assets: "asset" };

  function syncEquipmentSelection(scope, selected) {
    if (!scope) return;
    scope.querySelectorAll("[data-build-equipment-slot]").forEach(slot => {
      slot.setAttribute("aria-pressed", String(selected.has(Number(slot.dataset.buildEquipmentSlot))));
    });
    scope.querySelectorAll("[data-build-equipment-pick]").forEach(btn => {
      const picked = selected.has(Number(btn.dataset.buildEquipmentPick));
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

  function renderHoldingsBlock(rawPlan, {
    idPrefix = "build-holdings",
    selectedForm = "",
    selectedSlots = new Set(),
    entries,
    condensed,
    singleColumn = false,
    showForms = true,
    changes = null,
    onlyChanged = false,
    collect = null,
    compareEnabled = true,
    complianceFilter = "",
    recentlyChangedNames = null,
    emptyMessage = "暂无装备、道具或资产记载。",
  } = {}) {
    const plan = normalizeHoldingsPlan(rawPlan);
    const filterSet = complianceFilter instanceof Set ? complianceFilter : parseComplianceFilters(complianceFilter);
    const forms = showForms ? holdingsForms(plan) : [];
    const activeForm = clean(selectedForm) && (!showForms || forms.includes(clean(selectedForm))) ? clean(selectedForm) : "";
    const changeMap = changes instanceof Map ? changes : new Map();
    const equipped = [], dormant = [];
    plan.equipment.forEach((item, index) => {
      if (onlyChanged && !changeMap.has(item)) return;
      if (filterSet.size && !matchesComplianceFilter(item.compliance, filterSet)) return;
      (matchesForm(item, activeForm) ? equipped : dormant).push({ item, index });
    });
    const selected = normalizeSlotSelection(selectedSlots, plan.equipment, activeForm, changeMap, onlyChanged);
    const renderEquipCards = list => renderWaterfall(list, ({ item, index }) => {
      const picked = selected.has(index);
      const headerAction = compareEnabled
        ? comparePickButton(`equipment:${index}`, picked, item.name, `data-build-equipment-pick="${index}"`)
        : "";
      return renderSkill(item, {
        compact: true,
        change: changeMap.get(item),
        entries,
        condensed,
        exceptionControl: collect?.exceptionFor?.("equipment", item.name),
        collectKind: collect?.enabled ? "equipment" : "",
        collected: collect?.has?.("equipment", item.name) || false,
        headerAction,
        comparePicked: picked,
        recentlyChanged: isRecentlyChangedCard(item.name, recentlyChangedNames),
      });
    }, { entries: condensed?.entries || entries, singleColumn });
    const renderOtherCards = (items, groupKey) => {
      const exKind = holdingExceptionKind[groupKey] || "";
      return renderWaterfall(items, item => renderSkill(item, {
        compact: true,
        change: changeMap.get(item),
        entries,
        condensed,
        exceptionControl: exKind ? collect?.exceptionFor?.(exKind, item.name) : undefined,
        collectKind: "",
        collected: false,
        recentlyChanged: isRecentlyChangedCard(item.name, recentlyChangedNames),
      }), { entries: condensed?.entries || entries, singleColumn });
    };
    const groups = holdings.slice(1).map(([group, label]) => [group, label,
      plan[group].filter(item => (!onlyChanged || changeMap.has(item))
        && (!filterSet.size || matchesComplianceFilter(item.compliance, filterSet)))]);
    if (!equipped.length && !dormant.length && !groups.some(([, , items]) => items.length)) {
      if (filterSet.size) {
        return `<div class="build-filter-empty-state"><p class="build-empty">「持有」分区在当前「${escape(formatComplianceFilterLabel(filterSet))}」筛选下暂无条目。</p>
          <button type="button" class="studio-action" data-build-compliance-filter="">显示全部条目</button></div>`;
      }
      const emptyText = String(emptyMessage ?? "").trim();
      return emptyText.startsWith("<") ? emptyText : `<p class="build-empty">${escape(emptyText || "暂无装备、道具或资产记载。")}</p>`;
    }
    const formsBar = showForms && forms.length
      ? `<div class="build-holdings-forms-bar">${renderForms(forms, activeForm)}</div>`
      : "";
    const innerHtml = formsBar +
      (equipped.length ? `${renderEquipmentMap(equipped, selected)}
      <section class="build-plan-group build-equipment" data-build-equipped><h4>装备 (${equipped.length})</h4>${renderEquipCards(equipped)}</section>` : "") +
      groups.filter(([, , items]) => items.length).map(([group, label, items]) =>
        `<section class="build-plan-group build-${group}"><h4>${label} (${items.length})</h4>${renderOtherCards(items, group)}</section>`).join("") +
      (dormant.length ? `<details class="build-equipment-dormant" data-build-equipment-dormant><summary>当前休眠形态装备 (${dormant.length})</summary>${renderEquipCards(dormant)}</details>` : "");
    return `<div class="build-holdings-block${singleColumn ? " build-holdings-block--single" : ""}" data-build-holdings-block data-holdings-prefix="${escape(idPrefix)}"${singleColumn ? ' data-holdings-single-column="true"' : ""}>${innerHtml}</div>`;
  }

  const holdingsBindControllers = new WeakMap();

  function bindHoldingsBlock(container, rawPlan, {
    idPrefix = "build-holdings",
    singleColumn = false,
    entries,
    condensed,
    state = null,
    onChange = null,
    signal,
    showForms = true,
    compareEnabled = true,
    emptyMessage = "暂无装备、道具或资产记载。",
  } = {}) {
    if (!container) return null;
    holdingsBindControllers.get(container)?.abort();
    const localController = new AbortController();
    holdingsBindControllers.set(container, localController);
    if (signal) {
      if (signal.aborted) {
        localController.abort();
        return null;
      }
      signal.addEventListener("abort", () => localController.abort(), { once: true });
    }
    const plan = normalizeHoldingsPlan(rawPlan);
    const blockState = state && typeof state === "object" ? state : {};
    blockState.selectedForm = clean(blockState.selectedForm);
    blockState.selectedSlots = normalizeSlotSelection(blockState.selectedSlots, plan.equipment, blockState.selectedForm);

    const emitChange = () => {
      onChange?.({ selectedForm: blockState.selectedForm, selectedSlots: blockState.selectedSlots });
    };
    const refreshCards = () => {
      if (!container.isConnected) return;
      if (!singleColumn) balanceMasonry(container);
      enhanceLongCards(container);
    };
    const renderBlock = () => {
      container.innerHTML = renderHoldingsBlock(plan, {
        idPrefix,
        selectedForm: blockState.selectedForm,
        selectedSlots: blockState.selectedSlots,
        entries,
        condensed,
        singleColumn,
        showForms,
        compareEnabled,
        emptyMessage,
      });
      requestAnimationFrame(refreshCards);
    };

    if (!container.querySelector("[data-build-holdings-block]")) {
      renderBlock();
    } else {
      requestAnimationFrame(refreshCards);
    }

    container.addEventListener("toggle", event => {
      if (event.target?.open) requestAnimationFrame(refreshCards);
    }, { signal: localController.signal, capture: true });

    container.addEventListener("click", event => {
      const button = event.target.closest("button");
      if (!button || !container.contains(button)) return;
      if (button.hasAttribute("data-build-card-view")) {
        toggleCardView(button, condensed?.cardOverrides, () => requestAnimationFrame(refreshCards));
        return;
      }
      if (button.hasAttribute("data-build-card-expand")) {
        const card = button.closest(".build-skill, .build-ascension");
        const body = card?.querySelector(":scope > .build-card-body");
        if (!body) return;
        const expanded = button.getAttribute("aria-expanded") !== "true";
        body.classList.toggle("is-clamped", !expanded);
        card.dataset.cardExpanded = String(expanded);
        button.setAttribute("aria-expanded", String(expanded));
        button.textContent = expanded ? "收起 ▴" : "展开全部 ▾";
        return;
      }
      if (button.matches("[data-build-equipment-form]")) {
        const clickedForm = button.dataset.buildEquipmentForm || "";
        const nextForm = blockState.selectedForm === clickedForm ? "" : clickedForm;
        blockState.selectedForm = nextForm;
        blockState.selectedSlots = normalizeSlotSelection(blockState.selectedSlots, plan.equipment, nextForm);
        renderBlock();
        emitChange();
        [...container.querySelectorAll("[data-build-equipment-form]")].find(
          item => item.dataset.buildEquipmentForm === clickedForm
        )?.focus({ preventScroll: true });
        return;
      }
      if (button.matches("[data-build-equipment-slot], [data-build-equipment-pick], [data-build-equipment-remove], [data-build-equipment-clear]")) {
        const slot = button.dataset.buildEquipmentSlot ?? button.dataset.buildEquipmentPick;
        const removed = button.dataset.buildEquipmentRemove;
        if (slot !== undefined) {
          const idx = Number(slot);
          if (!blockState.selectedSlots.delete(idx)) blockState.selectedSlots.add(idx);
        } else if (removed !== undefined) {
          blockState.selectedSlots.delete(Number(removed));
        } else {
          blockState.selectedSlots.clear();
        }
        syncEquipmentSelection(container, blockState.selectedSlots);
        emitChange();
      }
    }, { signal: localController.signal });

    return {
      render: renderBlock,
      sync: () => syncEquipmentSelection(container, blockState.selectedSlots),
      state: blockState,
      destroy: () => localController.abort(),
    };
  }

  function renderHoldings(plan, id, form, selected, changes, onlyChanged, condensed, collect, complianceFilter = "", { singleColumn = false, recentlyChangedNames = null } = {}) {
    return renderHoldingsBlock(plan, {
      idPrefix: id,
      selectedForm: form,
      selectedSlots: selected,
      condensed,
      singleColumn,
      showForms: false,
      changes,
      onlyChanged,
      collect,
      compareEnabled: true,
      complianceFilter,
      recentlyChangedNames,
      emptyMessage: emptyChanges,
    });
  }

  function renderBuildSection(key, plan, id, form, selected, changes, onlyChanged, condensed, collect, { complianceFilter = null, pickedSet = null, singleColumn = false, recentlyChangedNames = null } = {}) {
    const filterSet = complianceFilter instanceof Set ? complianceFilter : parseComplianceFilters(complianceFilter);
    if (key === "panel") return renderPanel(plan, collect?.exceptionFor, filterSet, recentlyChangedNames);
    if (key === "style") return renderSkillCopy("p", "character-copy build-style-copy", plan.style);
    if (key === "holdings") return renderHoldings(plan, id, form, selected, changes, onlyChanged, condensed, collect, filterSet, { singleColumn, recentlyChangedNames });
    const indexedCards = plan[key].map((item, idx) => ({ item, idx }))
      .filter(({ item }) => (!onlyChanged || changes.has(item))
        && (!filterSet.size || matchesComplianceFilter(item.compliance, filterSet)));
    if (!indexedCards.length) {
      if (filterSet.size) {
        return `<div class="build-filter-empty-state"><p class="build-empty">「${escape(workbenchSections.get(key) || key)}」分区在当前「${escape(formatComplianceFilterLabel(filterSet))}」筛选下暂无条目。</p>
          <button type="button" class="studio-action" data-build-compliance-filter="">显示全部条目</button></div>`;
      }
      return onlyChanged ? emptyChanges : '<p class="build-empty">当前方案没有此类条目。</p>';
    }
    const entriesMap = condensed?.entries;
    if (key === "ascension") return renderWaterfall(indexedCards, ({ item, idx }) => {
      const aKind = ascensionKindToKey[ascensionType(item.ascensionKind) || ascensionType(item.kind) || ascensionType(item.type) || ""] || "";
      const picked = Boolean(pickedSet?.has(idx));
      return renderAscension(item, 4, changes.get(item), undefined, {
        condensed,
        exceptionControl: collect?.exceptionFor?.(aKind, item.name),
        collectable: Boolean(collect?.enabled),
        collected: aKind ? collect?.has?.(aKind, item.name) : false,
        headerAction: comparePickButton(`ascension:${idx}`, picked, item.name, `data-build-section-pick="${idx}" data-build-pick-section="ascension"`),
        comparePicked: picked,
        recentlyChanged: isRecentlyChangedCard(item.name, recentlyChangedNames),
      });
    }, { entries: entriesMap, singleColumn });
    return renderWaterfall(indexedCards, ({ item, idx }) => {
      const picked = Boolean(pickedSet?.has(idx));
      return renderSkill(item, {
        headingLevel: 3, className: "character-skill", compact: true, facets: skillFacets(item, key), formActive: matchesForm(item, form),
        change: changes.get(item), condensed,
        exceptionControl: collect?.exceptionFor?.("skill", item.name),
        collectKind: collect?.enabled ? "skill" : "",
        collected: collect?.has?.("skill", item.name) || false,
        headerAction: comparePickButton(`${key}:${idx}`, picked, item.name, `data-build-section-pick="${idx}" data-build-pick-section="${key}"`),
        comparePicked: picked,
        recentlyChanged: isRecentlyChangedCard(item.name, recentlyChangedNames),
      });
    }, { entries: entriesMap, singleColumn });
  }

  const diffStatuses = { added: "+ 新增", removed: "− 移除", changed: "~ 调整", unchanged: "无变化" };
  const emptyChanges = '<p class="build-empty">此分区没有相对基线新增或调整的条目。</p>';
  const diffGroups = new Map([
    ["panel", "五维与资源"], ["active", "主动技能"], ["passive", "被动技能"], ...holdings,
    ["ascension", "登神长阶"], ["statuses", "状态效果"], ["style", "战斗风格"],
  ]);
  const segmenter = new Intl.Segmenter("zh-CN", { granularity: "word" });

  function markedWords(text, other, side) {
    if (!text || text === other) return escapeText(text);
    const left = Array.from(segmenter.segment(text), part => part.segment);
    const right = Array.from(segmenter.segment(other || ""), part => part.segment);
    let prefix = 0, suffix = 0;
    while (prefix < Math.min(left.length, right.length) && left[prefix] === right[prefix]) prefix++;
    while (suffix < Math.min(left.length, right.length) - prefix &&
      left[left.length - 1 - suffix] === right[right.length - 1 - suffix]) suffix++;
    const before = left.slice(prefix, left.length - suffix);
    const after = right.slice(prefix, right.length - suffix);
    const unchanged = new Set();
    // Compare the shared words in order, with a bound for very long authored effects.
    if (before.length && after.length && before.length * after.length <= 40_000) {
      const match = Array.from({ length: before.length + 1 }, () => new Uint16Array(after.length + 1));
      for (let i = before.length - 1; i >= 0; i--) {
        for (let j = after.length - 1; j >= 0; j--) {
          match[i][j] = before[i] === after[j] ? match[i + 1][j + 1] + 1 : Math.max(match[i + 1][j], match[i][j + 1]);
        }
      }
      for (let i = 0, j = 0; i < before.length && j < after.length;) {
        if (before[i] === after[j]) { unchanged.add(i++); j++; }
        else if (match[i + 1][j] >= match[i][j + 1]) i++;
        else j++;
      }
    }
    const tag = side === "old" ? "del" : "ins";
    const groups = [];
    before.forEach((word, index) => {
      const edited = !unchanged.has(index);
      if (groups.at(-1)?.edited === edited) groups.at(-1).text += word;
      else groups.push({ edited, text: word });
    });
    return escapeText(left.slice(0, prefix).join("")) + groups.map(group => group.edited
      ? `<${tag} class="build-diff-word">${escapeText(group.text)}</${tag}>` : escapeText(group.text)).join("")
      + (suffix ? escapeText(left.slice(-suffix).join("")) : "");
  }

  function diffValue(value) {
    if (Array.isArray(value)) return value.map(diffValue).filter(Boolean).join(" · ");
    if (value && typeof value === "object") {
      if ("current" in value || "max" in value) return [value.current, value.max].filter(hasValue).join(" / ");
      if ("amount" in value) return [value.amount, value.resource].filter(hasValue).join(" ");
      if ("text" in value) return [value.name, value.text].filter(hasValue).join(" · ");
      if ("value" in value) return diffValue(value.value);
    }
    return clean(value);
  }

  function diffChange(change) {
    const { delta } = change;
    const unit = clean(change.unit);
    const withUnit = raw => {
      const value = diffValue(raw) || "—";
      return unit && value !== "—" && !value.toUpperCase().includes(unit.toUpperCase()) ? `${value} ${unit}` : value;
    };
    const direction = delta > 0 ? "up" : "down";
    return `<span class="build-diff-metric"><strong>${escape(change.field)}</strong>
      <span>${escape(withUnit(change.before))} → ${escape(withUnit(change.after))}</span>
      ${Number.isFinite(delta) && delta !== 0 ? `<strong data-direction="${direction}">
        ${delta > 0 ? "↑ +" : "↓ −"}${Math.abs(delta)}${unit ? ` ${escape(unit)}` : ""}</strong>` : ""}</span>`;
  }

  function changeBadge(row) {
    return row && row.status !== "unchanged"
      ? `<span class="build-change-badge" data-status="${row.status}">${row.renamedFrom ? "改名重构" : diffStatuses[row.status]}</span>` : "";
  }

  const renamedLabel = row => escape(row.renamedFrom ? `${row.renamedFrom} → ${row.name}` : row.name);

  function changedMetrics(row) {
    return records(row?.changes).filter(change => Number.isFinite(change.delta) && change.delta !== 0 ||
      /^(威力|消耗|攻击|防御|数量)(?:$| · )/.test(change.field));
  }

  function cardChangeMetrics(row) {
    const metrics = changedMetrics(row);
    return metrics.length ? `<div class="build-diff-row-metrics" aria-label="相对基线的指标变化">${metrics.map(diffChange).join("")}</div>` : "";
  }

  function diffSideCopy(card, other, side, section) {
    const readEffects = section === "ascension" ? ascensionEffects : cardEffects;
    const effects = readEffects(card);
    const peers = readEffects(other || {});
    const description = clean(card.description || card.desc || card.text);
    const peerDescription = clean(other?.description || other?.desc || other?.text);
    return (effects.length ? `<dl class="build-diff-effects">${effects.map(({ name, text }) => {
      const peer = peers.find(effect => effect.name === name);
      return `<div><dt>${escape(name) || "效果"}</dt><dd>${markedWords(clean(text), clean(peer?.text), side)}</dd></div>`;
    }).join("")}</dl>` : "") + (description ? `<p class="build-diff-copy">${markedWords(description, peerDescription, side)}</p>` : "");
  }

  function renderDiffSide(value, other, side, section) {
    const quality = clean(value?.quality);
    const qualityKey = Object.hasOwn(QUALITY, quality) ? QUALITY[quality] : "";
    const wrapper = contents => `<div class="build-diff-card" data-diff-side="${side}"${qualityKey ? ` data-quality="${qualityKey}"` : ""}>${contents}</div>`;
    if (value == null) return wrapper('<span class="build-diff-absent" aria-label="无此项">—</span>');
    if (section === "panel" || typeof value !== "object") {
      const text = diffValue(value), peer = diffValue(other);
      return wrapper(`<p class="build-diff-copy">${section === "panel" ? escape(text) : markedWords(text, peer, side)}</p>`);
    }
    const parts = [
      ["威力", skillPower(value)], ["攻击", value.attack], ["防御", value.defense],
      ["部位", equipmentPosition(value)], ["数量", value.quantity],
    ].filter(([, part]) => hasValue(part));
    const tags = cardTags(value).filter(tag => SkillTags.classify(tag).kind !== "power");
    const kind = ascensionType(value.kind) || ascensionType(value.type);
    const type = ascensionType(value.type) ? "" : cardType(value.type);
    const cost = skillCosts(value);
    const badge = complianceBadge(value.compliance);
    const notes = complianceNote(value.compliance);
    const effects = section === "ascension" ? ascensionEffects(value) : cardEffects(value);
    const marks = effectMarks(...effects.map(effect => effect.text), value.description);
    return wrapper(`
      ${quality || kind || type || badge || marks ? `<div class="build-diff-side-meta">
        ${quality ? `<span class="build-quality" data-dlc-quality="${qualityKey}">${escape(quality)}</span>` : ""}
        ${kind ? `<span class="build-type build-ascension-kind">${escape(kind)}</span>` : ""}${type}${marks}${badge}</div>` : ""}
      ${parts.length ? `<dl class="build-diff-stats">${parts.map(([field, part]) => `<div><dt>${field}</dt><dd>${escape(part)}</dd></div>`).join("")}</dl>` : ""}
      ${renderMetrics("", cost)}
      ${tags.length ? `<div class="build-tags">${tags.map(tag => SkillTags.chip(doc, tag).outerHTML).join("")}</div>` : ""}
      ${diffSideCopy(value, other, side, section)}
      ${notes && value.compliance.level === "yellow" ? `<details class="build-diff-review"><summary>审阅意见与保魂改法</summary>${notes}</details>` : notes}`);
  }

  function renderDiffRow(row, id, entityId) {
    const metrics = changedMetrics(row);
    const before = row.old?.compliance;
    const after = row.new?.compliance;
    const transition = before?.level !== after?.level && complianceBadge(before) && complianceBadge(after);
    const facets = ["active", "passive"].includes(row.section) ? [row.old, row.new].filter(Boolean)
      .map(card => skillFacets(card, row.section).join(" ")).join("|") : "";
    const label = row.section === "panel" ? attributeLabels.get(row.name) || row.name : row.name;
    return `<article id="${id}" tabindex="-1" class="build-diff-row" data-diff-row data-status="${row.status}"
      ${transition ? "data-review-changed" : ""} data-build-diff-facets="${facets}">
      <header><h5>${row.renamedFrom && entityId != null
        ? `<button class="build-entity-link" type="button" data-build-inspect="${entityId}">${renamedLabel(row)}</button>`
        : escape(label)}</h5><span class="build-diff-status">${row.renamedFrom ? "改名重构" : diffStatuses[row.status]}</span>
        ${transition ? `<div class="build-review-transition" aria-label="协议灯号变化">${complianceBadge(before)} <span>→</span> ${complianceBadge(after)}</div>` : ""}</header>
      ${metrics.length ? `<div class="build-diff-row-metrics">${metrics.map(diffChange).join("")}</div>` : ""}
      <div class="build-diff-columns">${renderDiffSide(row.old, row.new, "old", row.section)}${renderDiffSide(row.new, row.old, "new", row.section)}</div></article>`;
  }

  const viewLabels = new Map([["macro", "宏观演进"], ["compare", "自由版本对比"], ["single", "单版独立详阅"]]);
  const workbenchSections = new Map([["panel", "面板"], ["active", "主动技能"], ["passive", "被动技能"], ["holdings", "持有"], ["ascension", "登神长阶"]]);
  const skillKinds = new Map([["active", "主动"], ["passive", "被动"]]);
  const sectionGroups = {
    panel: ["panel", "statuses", "style"],
    active: ["active"],
    passive: ["passive"],
    holdings: holdings.map(([key]) => key),
    ascension: ["ascension"],
  };
  const comparisonStatuses = ["added", "changed", "removed"];
  const deltaSymbols = { added: "+", changed: "~", removed: "−", unchanged: "沿用" };
  const shortGrades = { red: "红", yellow: "黄", exempted: "豁", green: "绿" };
  function formatDraftVersionLabel(raw) {
    let text = clean(raw);
    if (!text) return "";
    // 清理误拼在真实语义版本（如「修订 #1」「酒馆现装 · V4.7」）前的人为 v1.0 前缀
    text = text.replace(/^v1\.0\s*(?:[·•/|:\-—]+\s*)+(?=修订|酒馆|现装|V\d)/i, "").trim();
    // 本地修订草稿若残留小写 v1.N，对齐为「修订 #N」；现装基线与大发布号（如 V4.7）保持原样清晰展示
    if (!/(?:酒馆|现装|原版|原件|基线)/.test(text)) {
      const draftMatch = /^v1\.(\d+)(?=$|\s|[（(·•/:\-—])(.*)$/.exec(text);
      if (draftMatch) {
        const revNum = Math.max(1, Number(draftMatch[1]) || 1);
        return `修订 #${revNum}${draftMatch[2] || ""}`;
      }
    }
    return text;
  }
  const versionLabel = name => {
    const formatted = formatDraftVersionLabel(name);
    const revMatch = /^(修订\s*#\d+)(?=\s|[（(]|$)/.exec(formatted);
    if (revMatch) return revMatch[1];
    return /^(V?\d+(?:\.\d+)+)(?=\s|[（(]|$)/i.exec(formatted)?.[1] || formatted;
  };
  const navIcon = { macro: "macro", compare: "compare", single: "book", panel: "panel", active: "active", passive: "passive",
    skills: "active", holdings: "holdings", ascension: "crown" };
  const version = name => window.StudioControls.version(name);
  const reviewOrder = [...grades].reverse();

  function gradeCounts(totals = {}, short = false) {
    const included = reviewOrder.filter(grade => totals[grade] > 0);
    if (!included.length) return "";
    return `<span class="build-grade-counts">${included.map(grade => {
      const label = `${totals[grade]}${short ? shortGrades[grade] : complianceLabels[grade]}`;
      return `<span class="build-grade-total" data-compliance="${grade}">${label}</span>`;
    }).join('<span class="build-grade-separator" aria-hidden="true"> · </span>')}</span>`;
  }

  function changeCounts(diff) {
    if (!diff) return "";
    const labels = { added: "新增", changed: "调整", removed: "移除" };
    const counts = comparisonStatuses.map(status => [status, diff.summary?.[status] ?? records(diff.rows).filter(row => row.status === status).length]);
    return `<span class="build-change-counts" aria-label="与上一版相比">${counts.filter(([, count]) => count).map(([status, count]) =>
      `<span data-status="${status}">${deltaSymbols[status]}${count} ${labels[status]}</span>`).join("") || "<span>无条目变化</span>"}</span>`;
  }

  function renderPlanSwitch(plans, index) {
    if (plans.length < 2) return "";
    return `<div class="build-plan-switch" role="group" aria-label="切换详阅版本">
      <div class="build-plan-switch-options">${plans.map((plan, planIndex) =>
        `<button type="button" data-build-plan-switch="${planIndex}" aria-label="${escape(formatDraftVersionLabel(plan.name))}" aria-pressed="${planIndex === index}">
          ${version(versionLabel(plan.name))}</button>`).join("")}</div></div>`;
  }

  function renderPairSelect(plans, pair, { inspect = false, onlyChanged = true } = {}) {
    const selector = side => {
      const other = side === "left" ? "right" : "left";
      const label = side === "left" ? "左侧版本" : "右侧版本";
      const attrs = { [`data-build-${inspect ? "inspect" : "diff"}-${side}`]: "" };
      const options = plans.map((plan, index) => ({ value: String(index), label: formatDraftVersionLabel(plan.name), disabled: index === pair[other] }));
      return `<div class="build-pair-select" data-pair-side="${side}"><span>${label}</span>
        ${window.StudioControls.select({ label, value: String(pair[side]), options, attrs })}</div>`;
    };
    return `<div class="build-pair-bar${inspect ? " build-inspect-pair" : ""}">
      <div class="build-pair-controls">${selector("left")}
        <button type="button" class="build-pair-swap" data-build-pair-swap aria-label="交换左右版本" data-build-tooltip="交换左右版本">${SkillTags.iconNode(doc, "compare").outerHTML}</button>
        ${selector("right")}</div>
      ${inspect ? "" : `<label class="build-diff-toggle"><input type="checkbox" data-build-only-changed${onlyChanged ? " checked" : ""}>仅看有变动条目</label>`}
    </div>`;
  }

  function noteList(value) {
    return (Array.isArray(value) ? value : []).map(note => typeof note === "string"
      ? { summary: clean(note), highlights: [] }
      : { topic: clean(note?.topic), summary: clean(note?.summary), highlights: strings(note?.highlights).slice(0, 6) }
    ).filter(note => note.summary);
  }

  function buildInventory(plan) {
    const base = [...plan.attributes.map(([, label, value]) => [label, value]), ...plan.resources];
    const entries = [
      ...base.map(([name, value]) => ["panel", name, value]),
      ...[...holdingKeys, "active", "passive", "ascension", "statuses"].flatMap(section =>
        plan[section].map(card => [section, clean(card.name), card])),
      ...(plan.style ? [["style", "战斗风格", plan.style]] : []),
    ];
    return indexEntries(entries);
  }

  const holdingKeys = holdings.map(([key]) => key);
  function indexEntries(entries) {
    const index = new Map(), seen = new Map();
    for (const [section, rawName, value] of entries) {
      const name = section === "panel" ? attributeLabels.get(rawName) || rawName : rawName;
      const identity = JSON.stringify([section, name]);
      const ordinal = seen.get(identity) || 0;
      seen.set(identity, ordinal + 1);
      const key = JSON.stringify([section, name, ordinal]);
      index.set(key, { key, section, name, value, ordinal });
    }
    return index;
  }

  function fallbackComparison(plans, inventories, left, right) {
    const first = inventories[left], second = inventories[right];
    const rows = [...new Set([...first.keys(), ...second.keys()])].map(key => {
      const old = first.get(key)?.value, newValue = second.get(key)?.value;
      const { name, section } = first.get(key) || second.get(key);
      const fields = value => value && typeof value === "object" ? Object.fromEntries(
        Object.entries(value).filter(([field]) => !["name", "compliance"].includes(field))) : { [name]: value };
      const a = fields(old), b = fields(newValue);
      const changes = old == null || newValue == null ? [] : [...new Set([...Object.keys(a), ...Object.keys(b)])]
        .filter(field => JSON.stringify(a[field]) !== JSON.stringify(b[field]))
        .map(field => ({ field, before: a[field], after: b[field] }));
      return { name, section, old, new: newValue, changes,
        status: old == null ? "added" : newValue == null ? "removed" : changes.length ? "changed" : "unchanged" };
    });
    return { oldName: plans[left].name, newName: plans[right].name, oldIndex: left, newIndex: right, rows };
  }

  function pairRenamedSkills(diff, before, after, adjacent) {
    const rows = records(diff.rows);
    const skill = row => row.section === "active" || row.section === "passive";
    const added = rows.filter(row => skill(row) && row.status === "added");
    const removed = rows.filter(row => skill(row) && row.status === "removed");
    const card = (inventory, row) => inventory.get(JSON.stringify([row.section, clean(row.name), 0]))?.value;
    const hint = (inventory, row, fallback) => clean(card(inventory, row)?.replaces || fallback?.replaces);
    const core = value => cardTags(value || {}).some(tag => clean(tag) === "核心机制");
    const slot = value => canon(skillCosts(value || {})).match(/(?:^|\[)\s*(攻击|动作)\s*:/u)?.[1];
    const sameSlot = (a, b) => core(a.old) && core(b.new) || (a.section === "active" && slot(a.old) && slot(a.old) === slot(b.new));
    const explicit = (a, b) => hint(after, b, b.new) === clean(a.name) || hint(before, a, a.old) === clean(b.name);
    const partners = new Map();
    const consumed = new Set();
    const match = predicate => {
      const oldRows = removed.filter(row => !consumed.has(row));
      const newRows = added.filter(row => !partners.has(row));
      const compatible = (a, b) => a.section === b.section && predicate(a, b);
      for (const target of newRows) {
        const candidates = oldRows.filter(row => compatible(row, target));
        if (candidates.length !== 1) continue;
        const [origin] = candidates;
        if (newRows.filter(row => compatible(origin, row)).length !== 1) continue;
        consumed.add(origin);
        const fields = [...new Set([...Object.keys(origin.old), ...Object.keys(target.new)])]
          .filter(field => !["name", "replaces", "compliance"].includes(field));
        const changes = fields.filter(field => JSON.stringify(origin.old[field]) !== JSON.stringify(target.new[field]))
          .map(field => ({ field, before: origin.old[field], after: target.new[field] }));
        partners.set(target, { ...target, old: origin.old, renamedFrom: origin.name, status: "changed", changes });
      }
    };
    match(explicit);
    if (adjacent) match((a, b) => !hint(before, a, a.old) && !hint(after, b, b.new) && sameSlot(a, b));
    if (!partners.size) return diff;
    const paired = rows.filter(row => !consumed.has(row)).map(row => partners.get(row) || row);
    const summary = { ...diff.summary };
    for (const status of comparisonStatuses) summary[status] = paired.filter(row => row.status === status).length;
    return { ...diff, rows: paired, summary };
  }

  function reviewRows(left, right) {
    const indexed = [left, right].map(cards => indexEntries(cards.map(card => ["review", clean(card.name), card])));
    const cells = [0, 1].map(side => key => indexed[side].get(key)?.value);
    const keys = [...new Set(indexed.flatMap(index => [...index.keys()]))];
    if (!keys.length) return "";
    const side = card => card ? complianceBadge(card.compliance) + complianceNote(card.compliance)
      : '<span class="build-diff-absent">未记录</span>';
    return `<section class="build-aligned-review"><h4>面板审阅</h4>
      ${keys.map(key => {
        const a = cells[0](key), b = cells[1](key);
        return `<article data-build-review-row><h5>${escape((a || b).name)}</h5>
          <div class="build-diff-columns"><div data-diff-side="old">${side(a)}</div><div data-diff-side="new">${side(b)}</div></div></article>`;
      }).join("")}</section>`;
  }

  function renderSectionDiff(diff, groups, id, entityIds) {
    const rows = records(diff.rows).filter(row => groups.includes(row.section))
      .sort((a, b) => Number(a.status === "unchanged") - Number(b.status === "unchanged"));
    return `<div class="build-diff build-section-diff">
      ${[...diffGroups].filter(([key]) => rows.some(row => row.section === key)).map(([key, label]) =>
        `<section class="build-diff-group" data-build-diff-group><h4>${label}</h4>
          ${rows.filter(row => row.section === key).map((row, index) => renderDiffRow(row, `${id}-${key}-${index}`,
            entityIds.get(JSON.stringify([row.section, clean(row.name), 0])))).join("")}</section>`).join("")}
      <p class="build-empty" data-build-diff-empty hidden>${rows.length ? "所选版本在此分区没有符合条件的变动。" : "所选版本在此分区没有条目。"}</p>
    </div>`;
  }

  function renderEvolutionSummary(summary, richText) {
    const notes = noteList(summary);
    return notes.length ? `<section class="build-evolution-summary" data-build-evolution-summary><h3>宏观演进概要</h3>
      <div class="build-evolution-notes">${notes.map(({ topic, summary, highlights }) =>
        `<article class="build-evolution-note"><header><h4><span class="build-evolution-diamond" aria-hidden="true"></span>
          ${richText(topic || "演进记录")}</h4></header>${StudioControls.highlightsRow(highlights)}<p>${richText(summary)}</p></article>`
      ).join("")}</div></section>` : "";
  }

  function macroCard(row, versionIndex, entityId) {
    const value = row.status === "removed" ? row.old : row.new;
    const quality = clean(value?.quality);
    const macroLevel = resolvedComplianceLevel(value?.compliance);
    const compliance = complianceLabels[macroLevel];
    const metrics = [skillPower(value || {}), skillCosts(value || {})].filter(hasValue).join(" · ");
    const condensed = row.section === "panel" ? diffValue(value) : metrics || diffValue(value?.attack ?? value?.defense ?? value?.quantity);
    const tooltipLabel = [quality, compliance].filter(Boolean).join(" · ");
    return `<button type="button" class="build-macro-entry" data-build-inspect="${entityId}" data-build-matrix-entry
      data-build-matrix-version="${versionIndex}" data-status="${row.status}"${quality ? ` data-quality="${QUALITY[quality] || ""}"` : ""}
      ${tooltipLabel ? ` data-build-tooltip="${escape(tooltipLabel)}"` : ""}>
      <strong>${quality ? '<i class="build-quality-point" aria-hidden="true"></i>' : ""}${renamedLabel(row)}</strong>
      ${condensed ? `<small>${escape(condensed)}</small>` : ""}
      <span class="build-macro-meta">${compliance ? `<i class="build-compliance-point" data-compliance="${macroLevel}" aria-label="${compliance}" role="img"></i>` : ""}
        <span>${row.renamedFrom ? "改名重构" : row.status === "unchanged" ? "沿用" : diffStatuses[row.status]}</span></span>
      </button>`;
  }

  function renderMatrix(plans, columns, totals, inventories, adjacent, entityIds) {
    const byColumn = columns.map(index => {
      const rows = index ? records(adjacent[index]?.rows) : [...inventories[0].values()].map(({ section, name, value }) =>
        ({ section, name, new: value, status: "unchanged" }));
      const indexed = indexEntries(rows.map(row => [row.section, clean(row.name), row]));
      return [...indexed.values()];
    });
    return `<div class="build-evolution-matrix" data-build-evolution-matrix role="region" aria-label="横向版本演进矩阵" tabindex="0">
      <table style="--build-matrix-columns:${columns.length}"><thead><tr><th scope="col">构成</th>${columns.map(index =>
        `<th scope="col" data-version-index="${index}"><strong>${version(formatDraftVersionLabel(plans[index].name))}</strong>
          ${gradeCounts(totals[index], true)}</th>`).join("")}</tr></thead>
      <tbody>${[...workbenchSections].map(([section, label]) => `<tr><th scope="row">${section === "panel" ? "面板与资源" : label}</th>
        ${byColumn.map((entries, column) => {
          const matching = entries.filter(entry => sectionGroups[section].includes(entry.section));
          return `<td><div class="build-matrix-cell" data-matrix-section="${section}">${matching.map(entry =>
            macroCard({ ...entry.value, name: entry.name }, columns[column], entityIds.get(entry.key))).join("") || '<span class="build-diff-absent">—</span>'}</div></td>`;
        }).join("")}</tr>`).join("")}</tbody></table></div>`;
  }

  function pillarLinks(index, initial, diff) {
    const buttons = [...workbenchSections].map(([section, label]) => {
      const matching = records(diff?.rows).filter(row => sectionGroups[section].includes(row.section));
      const counts = comparisonStatuses.map(status => [status, matching.filter(row => row.status === status).length]);
      if (index && !counts.some(([, count]) => count)) return "";
      const details = index ? counts.filter(([, count]) => count).map(([status, count]) =>
        `<span data-status="${status}">${deltaSymbols[status]}${count}</span>`).join(" ")
        : `<span>${[...initial.values()].filter(entry => sectionGroups[section].includes(entry.section)).length} 项</span>`;
      return `<button type="button" data-build-pillar="${section}" data-build-pillar-version="${index}">
        ${SkillTags.iconNode(doc, navIcon[section]).outerHTML}<strong>${label}</strong>${details}</button>`;
    }).join("");
    return buttons ? `<div class="build-creator-pillar"><dt>${index ? "本版改动板块" : "初始基线构成"}</dt>
      <dd class="build-pillar-links">${buttons}</dd></div>` : "";
  }

  function renderCreatorSummary(plan, index, totals, adjacent, inventory, linkText, side) {
    const intent = [...new Set([plan.purpose, plan.benefit].filter(hasValue))];
    const notes = noteList(plan.reviewNotes);
    if (!notes.length && /实测|复测|模拟.{0,10}(?:表明|证明|暴露|验证)|\d+\s*场/.test(clean(plan.tradeoff))) {
      notes.push({ summary: clean(plan.tradeoff) });
    }
    return `<article class="build-creator-summary" data-diff-side="${side}">
      <h4>${version(formatDraftVersionLabel(plan.name))}</h4>
      ${index ? changeCounts(adjacent[index]) : '<span class="build-baseline-mark">初始版本</span>'}
      <dl>
        ${intent.length ? `<div><dt>本版改版意图 / 优化点</dt><dd>${intent.map(text => `<p>${linkText(text)}</p>`).join("")}</dd></div>` : ""}
        ${pillarLinks(index, inventory, adjacent[index])}
        <div><dt>协议自动核验</dt><dd>${gradeCounts(totals[index]) || "暂无核验记录"}</dd></div>
        ${notes.length ? `<div><dt>实战 / 创作者复盘备注</dt><dd>${notes.map(({ topic, summary, highlights }) =>
          `${StudioControls.highlightsRow(highlights)}<p>${topic ? `<strong>${linkText(topic)} </strong>` : ""}${linkText(summary)}</p>`).join("")}</dd></div>` : ""}
      </dl>
    </article>`;
  }

  function changesForPlan(plan, diff) {
    const byCard = new Map();
    const groups = ["active", "passive", "ascension", ...holdings.map(([key]) => key)];
    const rows = records(diff?.rows).filter(row => groups.includes(row.section) && row.new != null);
    for (const group of groups) {
      const matching = rows.filter(row => row.section === group);
      for (const card of plan[group]) {
        const index = matching.findIndex(row => clean(row.name) === clean(card.name));
        if (index < 0) continue;
        const [row] = matching.splice(index, 1);
        if (["added", "changed"].includes(row.status)) byCard.set(card, row);
      }
    }
    return byCard;
  }

  function removedRows(diff, section) {
    return records(diff?.rows).filter(row => section.includes(row.section) && row.status === "removed" && row.old);
  }

  function renderRemoved(removed) {
    if (!removed.length) return "";
    return `<details class="build-removed"><summary>本方案已从基线移除 (${removed.length})</summary>
      ${renderWaterfall(removed, row => row.section === "ascension"
        ? renderAscension({ ...row.old, ascensionKind: ascensionType(row.old.kind) || ascensionType(row.old.type) || "法则" }, 4, row)
        : renderSkill(row.old, { compact: true, change: row }))}</details>`;
  }

  function condensedTarget(board, plans, index, params, host, { dossierId: explicitDossier, branchId: explicitBranch } = {}) {
    const plan = plans[index];
    const ref = params.get("sourceRef") || board.sourceRef;
    const dossier = explicitDossier || params.get("dossier");
    const branch = explicitBranch || params.get("branch") || "main";
    const protagonist = params.get("protagonist");
    const scope = new URLSearchParams();
    let key;
    if (params.get("view") === "protagonist") {
      key = protagonist ? `protagonist:${protagonist}` : params.get("save");
      const binding = host.closest(".pro-growth")?.querySelector("[data-growth-switch]")?.value || params.get("binding");
      if (protagonist && binding) scope.set("binding", binding);
    } else if (dossier && (!params.has("sourceRef") || params.get("view") === "build" || params.get("view") === "combat")) {
      key = `dossier:${dossier}:${branch}`;
    } else if (ref) {
      key = ref;
      if (plan.source?.mode || host.closest(".cabinet-sheet")?.querySelector(".build-source-badge")) {
        scope.set("save", plan.source?.mode === "selected" ? plan.source.refId : "current");
        if (plan.source?.mode === "selected") scope.set("swipe", plan.source.swipe);
      }
    } else if (params.has("sheet")) key = `sheet:${params.get("sheet")}`;
    else if (params.get("sample") === "1") key = "sheet:sample";
    if (!key) return null;
    if (index > 0 || (plans.length > 1 && key.startsWith("dossier:"))) {
      const planToken = plan.versionId || plan.id || plan.name;
      if (planToken) scope.set("plan", planToken);
      if (plans.some((other, i) => i !== index && other.name === plan.name)) scope.set("index", index);
    }
    return { targetKey: scope.size ? `${key}#${scope}` : key,
      title: [...new Set([board.characterName || board.title, plan.name].filter(Boolean))].join(" · ") };
  }

  const _CONDENSED_FIELDS = ["skills", "equipment", "items", "assets", "laws", "ascensions", "ascension"];

  function _canonicalSnapshot(value) {
    if (Array.isArray(value)) return value.map(_canonicalSnapshot);
    if (value && typeof value === "object") {
      return Object.fromEntries(
        Object.keys(value)
          .filter(key => key !== "compliance")
          .sort()
          .map(key => [key, _canonicalSnapshot(value[key])])
      );
    }
    return value;
  }

  function condensedSerial(plan) {
    if (!plan || typeof plan !== "object") return "[]";
    const projected = {};
    for (const key of _CONDENSED_FIELDS) {
      if (Object.hasOwn(plan, key)) projected[key] = _canonicalSnapshot(plan[key]);
    }
    return JSON.stringify([_canonicalSnapshot(projected)]);
  }

  async function condensedHash(plan) {
    if (!globalThis.crypto?.subtle) return "";
    const serial = condensedSerial(plan);
    const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(serial));
    return Array.from(new Uint8Array(bytes), value => value.toString(16).padStart(2, "0")).join("");
  }

  function hasUsableCondensed(value) {
    if (!value || value.status === "none") return false;
    if (value.status === "active" || value.status === "partial") return true;
    return Number(value.activeCount) > 0;
  }

  function condensedLabel(value, displayMode = "condensed") {
    if (!value) return "";
    const activeCount = Number.isInteger(value.activeCount) ? value.activeCount : Object.keys(value.entries || {}).length;
    const staleCount = Number.isInteger(value.staleCount)
      ? value.staleCount
      : (Array.isArray(value.staleEntries) ? value.staleEntries.length : 0);
    if (value.status === "active") {
      if (displayMode === "full") return `已暂切完整原文（保留 ${activeCount} 项精简提炼，随时切回）`;
      return `助手已提炼 ${activeCount} 项长卡（其余保持原文）`;
    }
    if (value.status === "partial") {
      if (displayMode === "full") return `已暂切完整原文（${activeCount} 项精简可用，${staleCount} 项原文已变待更新）`;
      return `${activeCount} 项已精简 · ${staleCount} 项原文已变（已自动显示原文）`;
    }
    if (value.status === "stale") {
      return staleCount ? `${staleCount} 项原文已更新，可重新整理精简版` : "设定已更新，可重新整理精简版";
    }
    return "";
  }

  function condensedDialog(root, identity, read, refresh, modeControl) {
    const dialog = make("dialog", "studio-glass-dialog build-inspector build-condensed-dialog");
    const headingId = `${root.querySelector(".build-tab-panel").id}-condensed`;
    dialog.setAttribute("aria-labelledby", headingId);
    dialog.innerHTML = `<header class="build-inspector-head"><h3 id="${headingId}">让助手整理精简版</h3>
      <button type="button" data-condensed-close aria-label="关闭">${SkillTags.iconNode(doc, "close").outerHTML}</button></header>
      <p class="build-condensed-target"></p>
      <div class="build-condensed-reassurance" role="note" aria-label="原件零改动说明">
        <strong>原件零改动保障</strong>
        <p>精简视图仅作为本机阅览辅助层单独存储，<strong>绝不会修改、覆盖或删减角色档案、酒馆世界书原件或导出正文</strong>；导出与实战始终保留 100% 完整原文，且单卡与全局均可随时无损切换。</p>
      </div>
      <p>复制委托发给聊天助手。助手会按卡核对原文与生效战斗协议，只挑复杂长卡提炼触发条件、代价与结算；若之后只改动了个别技能，其余未改卡片的精简视图仍会自动保留。</p>
      <p class="build-condensed-stale-list" data-condensed-stale-list hidden></p>
      <div class="build-condensed-actions">
        <span data-condensed-copy-slot>${StudioPrompt.button("复制委托口令", "")}</span>
        <button type="button" class="build-condensed-refresh-btn" data-condensed-refresh>查看最新整理版</button>
        <button type="button" class="build-condensed-toggle-btn" data-condensed-toggle-display hidden>切换显示完整原文</button>
        <button type="button" class="build-condensed-reset-btn" data-condensed-reset hidden>清除已存精简版</button>
      </div>
      <p class="build-condensed-reset-hint" data-condensed-reset-hint hidden>「清除已存精简版」仅清理本地保存的提炼缓存，不影响角色原件；若只需临时核对原文，点击上方无损切换或卡片右上角按钮即可。</p>
      <p role="status"></p>`;
    const dedupTitle = String(identity.title || "")
      .split(/\s*·\s*/)
      .map(s => s.trim())
      .filter((seg, idx, arr) => seg && seg !== arr[idx - 1])
      .join(" · ");
    dialog.querySelector(".build-condensed-target").textContent = dedupTitle || identity.title;
    const copy = dialog.querySelector("[data-condensed-copy-slot] button");
    copy.dataset.condensedCopy = "";
    const reset = dialog.querySelector("[data-condensed-reset]");
    const resetHint = dialog.querySelector("[data-condensed-reset-hint]");
    const staleList = dialog.querySelector("[data-condensed-stale-list]");
    const toggleDisplay = dialog.querySelector("[data-condensed-toggle-display]");
    const status = dialog.querySelector('[role="status"]');
    const update = message => {
      const value = read();
      const hasActive = hasUsableCondensed(value);
      const displayMode = modeControl?.getMode?.() === "full" ? "full" : "condensed";
      const hasSaved = Boolean(condensedLabel(value, displayMode));
      const promptText = value?.instruction || value?.playerInstruction || "";
      copy.disabled = !promptText;
      copy.dataset.studioPrompt = promptText;
      reset.hidden = !hasSaved;
      if (resetHint) resetHint.hidden = !hasSaved;
      if (staleList) {
        const staleNames = Array.isArray(value?.staleEntries) ? value.staleEntries.filter(Boolean) : [];
        staleList.hidden = !staleNames.length;
        if (staleNames.length) staleList.textContent = `原文已变、待重新整理（${staleNames.length} 项）：${staleNames.join("、")}`;
      }
      if (toggleDisplay) {
        toggleDisplay.hidden = !hasActive;
        toggleDisplay.textContent = displayMode === "full" ? "切换显示精简视图" : "切换显示完整原文";
        toggleDisplay.setAttribute("aria-pressed", String(displayMode === "full"));
      }
      const copyLabel = (value?.status === "partial" || value?.status === "stale")
        ? "重新整理变动项"
        : hasSaved ? "重新委托" : "复制委托口令";
      copy.querySelector("span").textContent = copyLabel;
      status.textContent = message || value?.error || condensedLabel(value, displayMode) || (value ? "当前卡片均显示原文。" : "正在读取整理状态…");
    };
    (doc.body || root).append(dialog);
    dialog.addEventListener("close", () => dialog.remove(), { once: true });
    modeControl?.signal?.addEventListener?.("abort", () => {
      if (dialog.open) dialog.close();
      dialog.remove();
    }, { once: true });
    dialog.querySelector("[data-condensed-close]").onclick = () => dialog.close();
    const refreshButton = dialog.querySelector("[data-condensed-refresh]");
    async function reload(action) {
      reset.disabled = refreshButton.disabled = true;
      if (toggleDisplay) toggleDisplay.disabled = true;
      if (action === "status") {
        status.textContent = "正在拉取最新整理版…";
      } else if (action === "reset") {
        status.textContent = "正在清除本地已存精简版…";
      }
      try {
        const result = await refresh(action);
        if (action === "reset") {
          update(read()?.status === "none" ? "已清除本地已存精简版，现显示完整原文。" : (result?.error || ""));
        } else if (action === "status") {
          if (result && result.ok === false) {
            update(result.error || "拉取失败，请稍后重试。");
          } else if (!result || result.status === "none") {
            update("当前暂无已保存的整理版，请先复制委托口令交由聊天助手整理。");
          } else if (result.status === "stale") {
            update(result.changed
              ? `设定原文已更新（${result.staleCount || 0} 项待重新整理），可重新委托助手整理。`
              : "已是最新状态：设定原文已更新，可重新委托助手整理。");
          } else if (result.changed) {
            const staleTail = result.staleCount > 0 ? `（另有 ${result.staleCount} 项原文已变待更新）` : "";
            update(`已更新 ${result.activeCount} 项精简内容${staleTail}。`);
          } else {
            const staleTail = result.staleCount > 0 ? `，另有 ${result.staleCount} 项待更新` : "";
            update(`已是最新整理版（当前共 ${result.activeCount} 项精简内容${staleTail}）。`);
          }
        } else {
          update("");
        }
      } finally {
        reset.disabled = refreshButton.disabled = false;
        if (toggleDisplay) toggleDisplay.disabled = false;
      }
    }
    refreshButton.onclick = () => reload("status");
    reset.onclick = () => reload("reset");
    if (toggleDisplay) {
      toggleDisplay.onclick = () => {
        const cur = modeControl?.getMode?.() === "full" ? "full" : "condensed";
        const next = cur === "full" ? "condensed" : "full";
        modeControl?.setMode?.(next);
        update();
      };
    }
    update();
    dialog.showModal();
    dialog.querySelector("[data-condensed-close]")?.focus({ preventScroll: true });
    return { update, dialog };
  }

  function renderRailSidebar(sidebar, { compact = false, protocol = null } = {}) {
    if (sidebar instanceof Element) return sidebar;
    if (compact) {
      const badges = (Array.isArray(sidebar?.badges) ? sidebar.badges : []).filter(Boolean);
      const firstBadge = badges[0];
      const tierBadgeHtml = firstBadge
        ? (typeof firstBadge === "string"
          ? `<span class="build-rail-micro-badge">${escape(firstBadge)}</span>`
          : `<span class="build-rail-micro-badge"${firstBadge.tier ? ` data-life-tier="${escape(firstBadge.tier)}"` : ""}${firstBadge.tone ? ` data-tone="${escape(firstBadge.tone)}"` : ""}>${escape(firstBadge.label)}</span>`)
        : "";
      const protoLabel = protocol ? shortProtocolLabel(protocol) : "";
      const protoTitle = protocol ? protocolTitle(protocol) : "";
      const protoHtml = protoLabel
        ? `<span class="build-rail-micro-protocol" title="${escape(protoTitle)}"><span class="build-protocol-dot" aria-hidden="true"></span><span>${escape(protoLabel)}</span></span>`
        : "";
      const avatarHtml = sidebar?.portraitUrl
        ? `<span class="build-rail-micro-avatar"><img src="${escape(sidebar.portraitUrl)}" alt="${escape(sidebar.title || "")}" loading="lazy"></span>`
        : "";
      if (!avatarHtml && !tierBadgeHtml && !protoHtml) return null;
      const wrap = make("div", "build-rail-micro");
      wrap.dataset.buildRailMicro = "true";
      wrap.innerHTML = `${avatarHtml}
        <div class="build-rail-micro-meta">
          ${tierBadgeHtml}
          ${protoHtml}
        </div>`;
      const img = wrap.querySelector(".build-rail-micro-avatar img");
      if (img) {
        const box = img.parentElement;
        const hideBroken = () => box?.remove();
        if (sidebar?.portraitFallbackUrl && window.StudioReader?.loadPortraitImage) {
          window.StudioReader.loadPortraitImage(img, sidebar.portraitUrl, sidebar.portraitFallbackUrl, hideBroken);
        } else {
          img.addEventListener("error", hideBroken, { once: true });
        }
      }
      return wrap;
    }
    if (!sidebar) return null;
    const wrap = make("div", "build-rail-summary");
    const portrait = sidebar.portraitUrl
      ? `<div class="build-rail-portrait"><img src="${escape(sidebar.portraitUrl)}" alt="${escape(sidebar.title || "")}" loading="lazy"></div>` : "";
    const badges = (Array.isArray(sidebar.badges) ? sidebar.badges : []).filter(Boolean).map(badge => (
      typeof badge === "string"
        ? `<span class="build-rail-badge">${escape(badge)}</span>`
        : `<span class="build-rail-badge"${badge.tier ? ` data-life-tier="${escape(badge.tier)}"` : ""}${badge.tone ? ` data-tone="${escape(badge.tone)}"` : ""}>${escape(badge.label)}</span>`
    )).join("");
    const facts = (Array.isArray(sidebar.facts) ? sidebar.facts : []).filter(([, val]) => hasValue(val))
      .map(([k, v]) => `<div><dt>${escape(k)}</dt><dd>${escape(v)}</dd></div>`).join("");
    const sourceBadge = sidebar.sourceBadge
      ? `<p class="build-rail-source">${escape(sidebar.sourceBadge)}</p>` : "";
    const formattedSub = sidebar.subtitle ? formatDraftVersionLabel(sidebar.subtitle) : "";
    wrap.innerHTML = `${portrait}
      <div class="build-rail-head">
        ${sidebar.title ? `<strong class="build-rail-title">${escape(sidebar.title)}</strong>` : ""}
        ${formattedSub ? `<span class="build-rail-sub">${escape(formattedSub)}</span>` : ""}
        ${badges ? `<div class="build-rail-badges">${badges}</div>` : ""}
      </div>
      ${sourceBadge}
      ${facts ? `<dl class="build-rail-facts">${facts}</dl>` : ""}`;
    const img = wrap.querySelector(".build-rail-portrait img");
    if (img) {
      const box = img.parentElement;
      const hideBroken = () => box?.remove();
      if (sidebar.portraitFallbackUrl && window.StudioReader?.loadPortraitImage) {
        window.StudioReader.loadPortraitImage(img, sidebar.portraitUrl, sidebar.portraitFallbackUrl, hideBroken);
      } else {
        img.addEventListener("error", hideBroken, { once: true });
      }
    }
    return wrap;
  }

  let boardId = 0;
  function mount(container, board, { tabs, reviewControls, compliance = board?.compliance, diff, diffs, skillName,
    preferSkills = false, emptyMessage = "暂无构筑方案。", signal, onSwitch, initialView, initialSection, initialPlan, initialLeft, initialRight, initialReview,
    initialComplianceFilter = "", initialLocate = null, focusSection = "", focusCard = "", hideReviseAction = false,
    dossierId: boundDossierId, branchId: boundBranchId, sourceRef: boundSourceRef, saveId: boundSaveId, collectContext,
    layout = "auto", hideProtocol = false, activeProtocol, sidebar, inSheet = false,
    focusMode = false, lastChangeSummary = null, onCondensedAction = null, onExceptionsChanged = null, scrollHost = null } = {}) {
    const inheritedSignal = signal;
    const controller = new AbortController();
    signal = inheritedSignal ? AbortSignal.any([inheritedSignal, controller.signal]) : controller.signal;
    const outerTabs = tabs, outerReview = reviewControls;
    const resolvedProtocol = activeProtocol || compliance?.active_protocol || board?.activeProtocol || null;
    const isFocusMode = Boolean(
      focusMode
      || layout === "focus"
      || container.closest?.('.codex-focus-frame, [data-codex-mode="focus"]')
    );
    const isInSheet = Boolean(
      inSheet
      || isFocusMode
      || container.closest?.("dialog.codex-sheet-dialog, .codex-sheet-dialog, .codex-sheet, .codex-focus-frame, [data-codex-sheet], [data-codex-shell], .bench-dialog")
    );
    const recentlyChangedNames = extractRecentlyChangedNames(
      lastChangeSummary ?? board?.lastChangeSummary ?? board?.last_change_summary
    );
    const useSplit = !outerTabs && !isFocusMode && layout !== "compact";
    const id = `build-workbench-${++boardId}`;
    const root = make(
      "section",
      `mingding-build build-workbench${useSplit ? " build-workbench--split" : ""}${isFocusMode ? " build-workbench--focus" : ""}${isInSheet ? " build-in-sheet" : ""}`
    );
    root.setAttribute("aria-label", clean(board?.title) || "战斗构筑");
    if (isFocusMode) root.dataset.focusMode = "true";
    if (isInSheet) root.dataset.inSheet = "true";
    if (tabs) {
      container.classList.add("build-workbench-host");
      signal?.addEventListener("abort", () => container.classList.remove("build-workbench-host"), { once: true });
    }
    container.append(root);
    const operations = make("div", "build-operation-slot");
    operations.hidden = true;
    const panel = make("section", "build-tab-panel");
    panel.tabIndex = 0;
    panel.id = `${id}-contents`;
    const returnSlot = make("div", "build-return-slot");
    const railSkillFilters = make("div", "build-rail-skill-filters");
    railSkillFilters.hidden = true;
    const railCompareBox = make("div", "build-rail-compare-box");
    railCompareBox.hidden = true;
    const railCondensedBox = make("div", "build-rail-condensed-box");
    railCondensedBox.hidden = true;
    const compareTray = make("div", "build-compare-tray");
    compareTray.setAttribute("role", "region");
    compareTray.setAttribute("aria-label", "已选卡片对比栏");
    compareTray.hidden = true;
    const protocolHtml = !hideProtocol && resolvedProtocol ? renderCompactProtocolLine(resolvedProtocol) : "";
    const officialBaseProtocol = !hideProtocol && isOfficialBaseProtocol(resolvedProtocol);
    let railEl = null;
    if (useSplit) {
      const splitLayout = make("div", "build-split-layout");
      const rail = make("aside", "build-split-rail");
      railEl = rail;
      rail.setAttribute("aria-label", "构筑侧栏");
      const summaryNode = renderRailSidebar(sidebar, {
        compact: isInSheet,
        protocol: (!hideProtocol && !(isInSheet && officialBaseProtocol)) ? resolvedProtocol : null,
      });
      if (summaryNode) rail.append(summaryNode);
      if (protocolHtml && !(isInSheet && (summaryNode?.classList?.contains("build-rail-micro") || officialBaseProtocol))) {
        const protocolWrap = make("div", "build-rail-protocol");
        protocolWrap.innerHTML = protocolHtml;
        rail.append(protocolWrap);
      }
      if (!reviewControls) { reviewControls = make("div", "build-local-review"); rail.append(reviewControls); }
      tabs = make("div", "build-local-rail");
      rail.append(tabs);
      rail.append(railSkillFilters);
      rail.append(railCompareBox);
      rail.append(railCondensedBox);
      const main = make("div", "build-split-main");
      if (protocolHtml && isInSheet && officialBaseProtocol) {
        const mainProtocolWrap = make("div", "build-rail-protocol build-main-protocol");
        mainProtocolWrap.innerHTML = protocolHtml;
        main.append(mainProtocolWrap);
      }
      main.append(returnSlot, operations, panel);
      splitLayout.append(rail, main);
      root.append(splitLayout, compareTray);
    } else {
      if (!tabs) { tabs = make("div", "build-local-rail"); root.append(tabs); }
      if (!reviewControls) { reviewControls = make("div", "build-local-review"); tabs.before(reviewControls); }
      if (protocolHtml && (!isFocusMode || officialBaseProtocol)) {
        const protocolWrap = make("div", "build-rail-protocol");
        protocolWrap.innerHTML = protocolHtml;
        (outerTabs ? root : reviewControls).before?.(protocolWrap) ?? root.prepend(protocolWrap);
      }
      root.append(returnSlot, railCondensedBox, operations, panel, compareTray);
    }

    const rawPlans = records(board?.plans);
    const boardPersonality = clean(board?.personalityCode || board?.personality_code);
    const plans = rawPlans.map((plan, idx) => normalizePlan(
      boardPersonality && !plan.personalityCode && !plan.personality_code
        ? { ...plan, personalityCode: boardPersonality }
        : plan,
      idx
    ));
    const checks = records(compliance?.cards).map(card => ({ ...card, compliance: card.compliance || card }));
    if (!plans.length && checks.some(card => reviewSection(card) === "panel")) {
      root.prepend(make("p", "build-empty", emptyMessage));
      plans.push(normalizePlan({ name: board?.title }));
      for (const card of checks) card.planIndex = 0;
    }
    if (!plans.length) {
      panel.append(make("p", "build-empty", emptyMessage));
      return;
    }
    const planChecks = plans.map((plan, index) => checks.filter(card => card.planIndex != null
      ? card.planIndex === index : card.plan ? card.plan === plan.name : index === 0));
    plans.forEach((plan, index) => {
      plan.checks = planChecks[index].filter(card => reviewSection(card) === "panel" || card.kind === "loadout");
    });

    const inventories = plans.map(buildInventory);
    const comparisons = new Map([...records(diffs), ...(!records(diffs).length && diff ? [diff] : [])].map(pair => [
      `${pair.oldIndex ?? plans.findIndex(plan => plan.name === pair.oldName)}:${pair.newIndex ?? plans.findIndex(plan => plan.name === pair.newName)}`, pair,
    ]));
    const pairedComparisons = new Map();
    function compare(left, right) {
      const key = `${left}:${right}`;
      if (!comparisons.has(key)) comparisons.set(key, fallbackComparison(plans, inventories, left, right));
      if (!pairedComparisons.has(key)) pairedComparisons.set(key,
        pairRenamedSkills(comparisons.get(key), inventories[left], inventories[right], Math.abs(left - right) === 1));
      return pairedComparisons.get(key);
    }
    const adjacent = plans.map((_, index) => index ? compare(index - 1, index) : null);
    const baseline = plans.map((_, index) => index ? compare(0, index) : null);
    const planChanges = plans.map((plan, index) => changesForPlan(plan, baseline[index]));
    const totals = planChecks.map((cards, index) => {
      const summary = index === 0 ? adjacent[1]?.summary?.review?.before : adjacent[index]?.summary?.review?.after;
      const extraCoverExempted = Boolean(plans[index]?.coverage?.exception)
        && !cards.some(card => card.kind === "coverage" && complianceDimensions(card.compliance).has("exempted"));
      if (!cards.length && !extraCoverExempted) return summary || {};
      return {
        red: cards.filter(card => complianceDimensions(card.compliance).has("red")).length,
        yellow: cards.filter(card => complianceDimensions(card.compliance).has("yellow")).length,
        exempted: cards.filter(card => complianceDimensions(card.compliance).has("exempted")).length + (extraCoverExempted ? 1 : 0),
        green: cards.filter(card => inspectCompliance(card.compliance).level === "green").length,
      };
    });
    const entityIds = new Map(), entities = [];
    const addEntries = entries => {
      for (const entry of entries.values()) {
        if (entityIds.has(entry.key)) continue;
        entityIds.set(entry.key, entities.length);
        entities.push(entry);
      }
    };
    inventories.forEach(addEntries);
    adjacent.filter(Boolean).forEach(diff => addEntries(indexEntries(records(diff.rows).map(row => [row.section, clean(row.name), row]))));
    const keywords = entities.map((entity, index) => ({ ...entity, index }))
      .filter(entity => ["active", "passive", "ascension", ...holdingKeys].includes(entity.section));
    function linkText(text) {
      return StudioControls.richText(clean(text), {
        entities: keywords,
        renderEntity: entity => `<button type="button" class="build-entity-link" data-build-inspect="${entity.index}" data-build-summary-entity>
          ${SkillTags.iconNode(doc, navIcon[pillarFor(entity.section)]).outerHTML}${escape(entity.name)}</button>`,
      });
    }

    const route = new URLSearchParams(typeof location !== "undefined" ? location.search : "");
    const resolvedFocusSection = clean(focusSection || route.get("focusSection"));
    const resolvedFocusCard = clean(focusCard || route.get("focusCard"));
    const rawInitialCompliance = initialComplianceFilter || route.get("compliance") || "";
    const complianceFilters = parseComplianceFilters(rawInitialCompliance);

    const resolveSectionForCard = (plan, cardName) => {
      const target = clean(cardName);
      if (!plan || !target) return "";
      if (plan.active?.some(item => clean(item.name) === target)) return "active";
      if (plan.passive?.some(item => clean(item.name) === target)) return "passive";
      if (plan.equipment?.some(item => clean(item.name) === target)
          || plan.items?.some(item => clean(item.name) === target)
          || plan.assets?.some(item => clean(item.name) === target)) return "holdings";
      if (plan.ascension?.some(item => clean(item.name) === target)) return "ascension";
      if (plan.statuses?.some(item => clean(item.name) === target)
          || plan.checks?.some(item => clean(item.name) === target)) return "panel";
      return "";
    };

    const normalizeTargetSection = (rawSec, plan) => {
      const sec = clean(rawSec).toLowerCase();
      if (!sec) return "";
      if (sec === "skills" || sec === "skill") {
        return plan?.active?.length ? "active" : plan?.passive?.length ? "passive" : "active";
      }
      if (["equipment", "gear", "item", "items", "asset", "assets", "loadout"].includes(sec)) {
        return "holdings";
      }
      return workbenchSections.has(sec) ? sec : "";
    };

    const multiple = plans.length > 1;
    let planIndex = Number.isInteger(initialPlan) && plans[initialPlan] ? initialPlan : 0;
    const hasExplicitFocus = Boolean(resolvedFocusSection || resolvedFocusCard || complianceFilters.size);
    let view = multiple
      ? (viewLabels.has(initialView) ? initialView : (hasExplicitFocus ? "single" : "macro"))
      : "single";
    const left = Number.isInteger(initialLeft) && plans[initialLeft] ? initialLeft : 0;
    const right = Number.isInteger(initialRight) && plans[initialRight] ? initialRight : 1;
    const pair = { left, right: left !== right ? right : left === 0 ? 1 : 0 };
    const entitySections = ["active", "passive", "holdings", "ascension"];
    const skillSections = ["active", "passive"];
    const defaults = preferSkills ? [...entitySections, "panel"] : ["panel", ...entitySections];
    const hasAnyEntitySection = plan => entitySections.some(key => sectionCount(plan, key) > 0);
    const firstAvailableSingleSection = plan => defaults.find(key => key === "panel" ? hasPanelContent(plan) : sectionCount(plan, key) > 0) || "panel";
    const skillTab = skillName ? skillSections.find(key => plans[planIndex][key].some(skill => clean(skill.name) === skillName)) : "";
    const focusTab = normalizeTargetSection(resolvedFocusSection, plans[planIndex])
      || (resolvedFocusCard ? resolveSectionForCard(plans[planIndex], resolvedFocusCard) : "");
    const requestedSection = focusTab || normalizeTargetSection(initialSection, plans[planIndex]);
    let current = skillTab || requestedSection || firstAvailableSingleSection(plans[planIndex]);
    if (view === "single" && current === "panel" && !hasPanelContent(plans[planIndex]) && hasAnyEntitySection(plans[planIndex])) {
      current = firstAvailableSingleSection(plans[planIndex]);
    }
    let singleSection = current, compareSection = requestedSection || "panel";
    let review = initialReview || "", onlyChanged = true, matrixStart = 0;
    const changedOnlyPlans = plans.map(() => new Set());
    const filtersBySection = () => ({ active: new Set(), passive: new Set() });
    const skillSelections = plans.map(filtersBySection);
    const compareFilters = filtersBySection();
    const cardViewOverrides = plans.map(() => new Map());
    const planForms = plans.map(availableForms);
    const selectedForms = plans.map(() => "");
    const selectedEquipment = plans.map(() => new Set());
    const comparePicks = plans.map((_, idx) => ({
      active: new Set(),
      passive: new Set(),
      holdings: selectedEquipment[idx],
      ascension: new Set(),
    }));
    let inspector, inspectorEntity, inspectPair, inspectTrigger;
    let toolbarState = "";
    const headerReturnSlot = container.closest(".cabinet-sheet")?.querySelector("[data-sheet-return-slot]");
    const history = StudioControls.detailHistory({
      host: headerReturnSlot || returnSlot,
      scroller() {
        if (scrollHost) return scrollHost;
        if (["auto", "scroll"].includes(getComputedStyle(panel).overflowY)) return panel;
        return root.closest(".codex-sheet-scroll, .codex-focus-scroll, .cabinet-sheet-body") || doc.scrollingElement;
      },
      restore(state) {
        ({ view, current, planIndex, singleSection, compareSection, review, onlyChanged, matrixStart } = state);
        complianceFilters.clear();
        for (const lv of parseComplianceFilters(state.complianceFilter)) complianceFilters.add(lv);
        Object.assign(pair, state.pair);
        compareFilters.active = new Set(state.compareFilters?.active || []);
        compareFilters.passive = new Set(state.compareFilters?.passive || []);
        paint();
      },
    });
    signal?.addEventListener("abort", () => history.clear(), { once: true });
    let masonryFrame = 0;
    function scheduleMasonryLayout() {
      if (masonryFrame) return;
      masonryFrame = requestAnimationFrame(() => {
        masonryFrame = 0;
        if (!panel.isConnected) return;
        balanceMasonry(panel);
        enhanceLongCards(panel);
      });
    }
    const masonryResize = typeof ResizeObserver === "function" ? new ResizeObserver(() => {
      if (!panel.isConnected) masonryResize.disconnect();
      else scheduleMasonryLayout();
    }) : null;
    masonryResize?.observe(panel);
    signal?.addEventListener("abort", () => {
      if (masonryFrame) cancelAnimationFrame(masonryFrame);
      masonryResize?.disconnect();
    }, { once: true });

    function remember() {
      const label = review ? (review === "all" ? "协议审阅" : complianceLabels[review]) : view === "macro" ? viewLabels.get(view)
        : workbenchSections.get(current) || viewLabels.get(view);
      history.push({ view, current, planIndex, singleSection, compareSection, review, complianceFilter: serializeComplianceFilters(complianceFilters), onlyChanged, matrixStart,
        pair: { ...pair },
        compareFilters: { active: [...compareFilters.active], passive: [...compareFilters.passive] } }, label);
    }

    const events = signal ? { signal } : undefined;
    const editingDossier = boundDossierId || collectContext?.dossierId;
    const resolvedSourceRef = boundSourceRef || collectContext?.sourceRef || board?.sourceRef;
    const resolvedSaveId = clean(boundSaveId || collectContext?.saveId);
    const targetOptions = editingDossier
      ? { dossierId: editingDossier, branchId: boundBranchId || collectContext?.branchId, ...(resolvedSaveId ? { saveId: resolvedSaveId } : {}) }
      : resolvedSourceRef
        ? { sourceRef: resolvedSourceRef, ...(resolvedSaveId ? { saveId: resolvedSaveId } : {}) }
        : {};
    const targets = plans.map((_, index) => typeof request === "function" && condensedTarget(board, plans, index, route, container, targetOptions));
    const arrangements = new Map();
    const condensedDisplayModes = new Map();
    const requests = new Map();
    const digests = new Map();
    let updateDialog;
    const getCondensedDisplayMode = (index = planIndex) => (condensedDisplayModes.get(index) === "full" ? "full" : "condensed");
    const activeCondensed = (index = planIndex) => {
      const arr = arrangements.get(index);
      if (!arr || arr.status === "none") return undefined;
      const entries = arr.entries || {};
      const entryStatuses = arr.entryStatuses || {};
      if (!Object.keys(entries).length && !Object.keys(entryStatuses).length) return undefined;
      return {
        entries,
        entryStatuses,
        displayMode: getCondensedDisplayMode(index),
        cardOverrides: cardViewOverrides[index],
      };
    };
    function setCondensedDisplayMode(index, mode) {
      const normalized = mode === "full" ? "full" : "condensed";
      const changed = getCondensedDisplayMode(index) !== normalized || cardViewOverrides[index].size > 0;
      condensedDisplayModes.set(index, normalized);
      cardViewOverrides[index].clear();
      if (changed && index === planIndex && view === "single") {
        paintCondensedStatus();
        paint();
        updateDialog?.();
      }
    }

    const collectEnabled = typeof request === "function";
    const isLocalHost = typeof location === "undefined"
      || ["localhost", "127.0.0.1", "[::1]", ""].includes(location.hostname);
    let isRemoteSession = !isLocalHost;
    const collectedMap = new Map();
    const collectKey = (kind, name) => `${clean(kind).toLowerCase()}:${clean(name).toLowerCase()}`;
    const collectState = {
      enabled: collectEnabled && !isRemoteSession,
      exceptionFor: undefined,
      has: (kind, name) => collectedMap.has(collectKey(kind, name)),
    };
    const exemptionEligible = Boolean((targetOptions.dossierId || targetOptions.sourceRef) && window.StudioMemory);
    const hasOuterExemptionSlot = () => Boolean(
      container.closest(".codex-sheet-dialog, [data-codex-sheet], .codex-focus-frame")
      || container.closest(".cabinet-sheet")?.querySelector("[data-project-exemption]")
      || container.closest("main")?.querySelector(".studio-page-actions [data-exemption-slot], .edition-toolbar-actions [data-exemption-slot], [data-project-exemption]")
    );
    const exceptionKinds = ["panel", "loadout", "skill", "equipment", "item", "asset", "status", "element", "power", "law", "divinity", "domain", "coverage"];

    const currentCollectSourceRef = clean(collectContext?.sourceRef || board?.sourceRef).toLowerCase();
    const currentCollectDossierId = clean(targetOptions.dossierId).toLowerCase();
    const currentCollectSourceName = (clean(collectContext?.sourceName || board?.characterName || board?.title) || "构筑展板").toLowerCase();

    function matchesCurrentCollectSource(item) {
      const src = item?.source && typeof item.source === "object" ? item.source : {};
      const itemRef = clean(src.sourceRef).toLowerCase();
      const itemDid = clean(src.dossierId).toLowerCase();
      if (currentCollectSourceRef || currentCollectDossierId) {
        if (currentCollectSourceRef && itemRef) return itemRef === currentCollectSourceRef;
        if (currentCollectDossierId && itemDid) return itemDid === currentCollectDossierId;
        return false;
      }
      if (itemRef || itemDid) return false;
      return clean(src.name).toLowerCase() === currentCollectSourceName;
    }

    function syncCollectButtonDom(button, collected) {
      if (!button) return;
      const name = button.dataset.buildCollectName || "";
      button.setAttribute("aria-pressed", String(collected));
      button.title = collected ? "点击取消收藏" : "收入灵感抽屉";
      button.setAttribute("aria-label", collected ? `取消收藏：${name}` : `将「${name}」收入灵感抽屉`);
      button.innerHTML = collected ? STAR_FILLED_SVG : STAR_OUTLINE_SVG;
    }

    function hideCollectButtonsForRemote() {
      for (const btn of root.querySelectorAll(".build-collect-btn, [data-build-collect]")) {
        btn.hidden = true;
        btn.disabled = true;
      }
    }

    let drawerSynced = false;
    function syncCollectedFromDrawer() {
      if (!collectState.enabled || isRemoteSession || drawerSynced) return;
      drawerSynced = true;
      request("lineage/drawer", { signal }).then(res => {
        if (signal?.aborted || !root.isConnected || isRemoteSession) return;
        collectedMap.clear();
        for (const item of records(res?.items)) {
          if (item.bucket !== "persona" && item.kind && item.name && item.id && matchesCurrentCollectSource(item)) {
            const key = collectKey(item.kind, item.name);
            if (!collectedMap.has(key)) collectedMap.set(key, item.id);
          }
        }
        for (const btn of root.querySelectorAll("[data-build-collect]")) {
          const hit = collectedMap.has(collectKey(btn.dataset.buildCollect, btn.dataset.buildCollectName));
          syncCollectButtonDom(btn, hit);
        }
      }).catch(() => { drawerSynced = false; });
    }

    if (typeof window !== "undefined" && typeof window.StudioMemory?.getRemoteSession === "function") {
      Promise.resolve(window.StudioMemory.getRemoteSession()).then(session => {
        if (signal.aborted || !root.isConnected) return;
        const remote = Boolean(session?.isRemote);
        const changedCollect = collectState.enabled !== (collectEnabled && !remote);
        isRemoteSession = remote;
        collectState.enabled = collectEnabled && !remote;
        if (remote) {
          collectState.exceptionFor = undefined;
          hideCollectButtonsForRemote();
          if (changedCollect) paint();
          return;
        }
        if (exemptionEligible) {
          collectState.exceptionFor = (kind, name) => {
            if (!plans[planIndex]?.exceptionEditable || !name || !exceptionKinds.includes(kind)) return undefined;
            return finding => {
              if (!finding.rule_id || (!finding.exception && !["red", "yellow", "exempted"].includes(finding.level))) return "";
              const scope = finding.scope || `${kind}:${name}`;
              const isExc = Boolean(finding.exception || finding.level === "exempted");
              return `<div class="build-exception"><button type="button" class="studio-action build-exception-btn ${isExc ? "build-exception-btn--remove" : "build-exception-btn--add"}" data-build-exception="${isExc ? "remove" : "add"}"
                data-rule="${escape(finding.rule_id)}" data-scope="${escape(scope)}" data-topic="${escape(name)}">${isExc ? "撤销豁免" : "豁免此条"}</button>
                ${isExc ? "" : '<details><summary>选填备注</summary><input aria-label="豁免备注" placeholder="选填备注"></details>'}</div>`;
            };
          };
        }
        syncCollectedFromDrawer();
        if (changedCollect || exemptionEligible) paint();
      }).catch(() => {});
    }
    const toast = make("div", "build-collect-toast");
    toast.setAttribute("role", "status");
    toast.hidden = true;
    root.append(toast);
    let toastTimer = null;
    function showCollectToast(message, showLink = true) {
      toast.innerHTML = `<span>${escape(message)}</span>${showLink ? ' <a href="/?view=lineage&tab=drawer">打开灵感抽屉</a>' : ""}`;
      toast.hidden = false;
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => { toast.hidden = true; }, 4200);
    }
    signal?.addEventListener("abort", () => clearTimeout(toastTimer), { once: true });
    if (collectState.enabled) {
      syncCollectedFromDrawer();
    }

    async function collectCard(button) {
      if (isRemoteSession || !collectState.enabled) return;
      const kind = button.dataset.buildCollect;
      const name = button.dataset.buildCollectName;
      if (!kind || !name || button.disabled) return;
      const key = collectKey(kind, name);
      const existingId = collectedMap.get(key);
      if (existingId) {
        button.disabled = true;
        try {
          const remove = () => request("lineage/drawer/delete", { body: { id: existingId, itemId: existingId } });
          await (window.StudioSync ? window.StudioSync.withWrite(["lineage"], remove) : remove());
          collectedMap.delete(key);
          syncCollectButtonDom(button, false);
          showCollectToast(`已取消收藏：「${name}」`, false);
        } catch (error) {
          showCollectToast(error.message || "取消收藏失败，请重试。", false);
        } finally {
          button.disabled = false;
        }
        return;
      }
      const plan = plans[planIndex];
      const rawPlan = rawPlans[planIndex] || plan;
      let found = null;
      if (kind === "skill") found = records(rawPlan.skills).find(row => clean(row.name) === name) || plan.skills.find(row => clean(row.name) === name);
      else if (kind === "equipment") found = records(rawPlan.equipment).find(row => clean(row.name) === name) || plan.equipment.find(row => clean(row.name) === name);
      else found = plan.ascension.find(row => clean(row.name) === name);
      if (!found) return;
      const rawTier = Number(plan.lifeTier ?? board?.lifeTier ?? collectContext?.sourceTier);
      const sourceTier = Number.isInteger(rawTier) && rawTier >= 1 && rawTier <= 7 ? rawTier : undefined;
      const sourceName = clean(collectContext?.sourceName || board?.characterName || board?.title) || "构筑展板";
      const body = {
        bucket: "combat",
        kind,
        name,
        card: found,
        sourceName,
        sourceLabel: clean(plan.name) || "构筑收录",
        ...(sourceTier ? { sourceTier } : {}),
        ...(targetOptions.dossierId ? { dossierId: targetOptions.dossierId } : {}),
        ...((collectContext?.sourceRef || board?.sourceRef) ? { sourceRef: collectContext?.sourceRef || board?.sourceRef } : {}),
      };
      button.disabled = true;
      try {
        const send = () => request("lineage/drawer/add", { body });
        const res = await (window.StudioSync ? window.StudioSync.withWrite(["lineage"], send) : send());
        const savedId = clean(res?.item?.id);
        if (savedId) collectedMap.set(key, savedId);
        syncCollectButtonDom(button, true);
        showCollectToast(res?.deduplicated ? `已在灵感抽屉中：「${name}」` : `已收入灵感抽屉：「${name}」`);
      } catch (error) {
        showCollectToast(error.message || "收录失败，请重试。", false);
      } finally {
        button.disabled = false;
      }
    }

    async function refreshCondensed(index, action = "status") {
      const target = targets[index];
      if (!target) return { ok: false, changed: false, status: "none", activeCount: 0, staleCount: 0, error: "当前对象不支持精简视图。" };
      const ticket = Symbol();
      requests.set(index, ticket);
      const prev = arrangements.get(index);
      const prevSig = prev
        ? JSON.stringify([prev.status || "", prev.arrangementRevision || "", prev.staleCount ?? 0, Object.keys(prev.entries || {}).sort(), prev.entries || {}])
        : "";
      try {
        const identity = { ...target };
        if (action === "reset") {
          identity.contentHash = prev?.contentSHA256;
          if (!identity.contentHash && globalThis.crypto?.subtle) {
            if (!digests.has(index)) digests.set(index, condensedHash(rawPlans[index] || plans[index]));
            identity.contentHash = await digests.get(index);
          }
          identity.arrangementRevision = prev?.arrangementRevision;
        } else if (!/:uid:\d+$/.test(identity.targetKey) && !prev?.contentSHA256 && globalThis.crypto?.subtle) {
          // Only pass client-computed projection hash when backend status has not yet supplied an authoritative digest;
          // backend _source_revision remains authoritative and matches condensedHash(rawPlans[index]) byte-for-byte.
          if (!digests.has(index)) digests.set(index, condensedHash(rawPlans[index] || plans[index]));
          const localHash = await digests.get(index);
          if (localHash) identity.contentHash = localHash;
        }
        const value = await request(`condensed/${action}`, action === "reset" ? { body: identity, signal } : { params: identity, signal });
        if (requests.get(index) !== ticket || signal?.aborted || !root.isConnected) return null;
        arrangements.set(index, value);
        const activeCount = Number.isInteger(value?.activeCount) ? value.activeCount : Object.keys(value?.entries || {}).length;
        const staleCount = Number.isInteger(value?.staleCount)
          ? value.staleCount
          : (Array.isArray(value?.staleEntries) ? value.staleEntries.length : 0);
        const nextSig = JSON.stringify([value?.status || "", value?.arrangementRevision || "", staleCount, Object.keys(value?.entries || {}).sort(), value?.entries || {}]);
        const changed = Boolean(prev) && prevSig !== nextSig;
        if (action === "reset" && value?.status === "none") {
          condensedDisplayModes.delete(index);
          cardViewOverrides[index].clear();
        } else if (hasUsableCondensed(value) && prev?.arrangementRevision && prev.arrangementRevision !== value.arrangementRevision) {
          condensedDisplayModes.set(index, "condensed");
          cardViewOverrides[index].clear();
        }
        if (index === planIndex && view === "single") {
          paintCondensedStatus();
          const prevKey = `${prev?.status || ""}:${prev?.arrangementRevision || ""}:${prev?.staleCount ?? ""}`;
          const nextKey = `${value?.status || ""}:${value?.arrangementRevision || ""}:${value?.staleCount ?? ""}`;
          if ((hasUsableCondensed(value) || hasUsableCondensed(prev) || value?.status === "stale" || prev?.status === "stale") && prevKey !== nextKey) {
            paint();
          }
          updateDialog?.();
        }
        return { ok: true, changed, status: value?.status || "none", activeCount, staleCount, prev, next: value };
      } catch (error) {
        if (requests.get(index) !== ticket || signal?.aborted || !root.isConnected) return null;
        const message = error.message || "读取失败，请再次查看最新整理版。";
        arrangements.set(index, { ...arrangements.get(index), error: message });
        if (planIndex === index) updateDialog?.();
        return { ok: false, changed: false, status: prev?.status || "none", activeCount: 0, staleCount: 0, error: message };
      }
    }

    function paintCondensedStatus() {
      const target = targets[planIndex];
      if (view !== "single" || !target) {
        railCondensedBox.hidden = true;
        railCondensedBox.innerHTML = "";
        return;
      }
      const value = arrangements.get(planIndex);
      const hasActive = hasUsableCondensed(value);
      const displayMode = getCondensedDisplayMode(planIndex);
      const statusText = condensedLabel(value, displayMode);
      railCondensedBox.hidden = false;
      railCondensedBox.innerHTML = `<div class="build-rail-condensed-inner">
        ${hasActive ? `<div class="build-condensed-mode-group" data-condensed-mode-group role="group" aria-label="精简视图显示切换">
          <button type="button" data-condensed-display="condensed" aria-pressed="${displayMode !== "full"}">精简视图</button>
          <button type="button" data-condensed-display="full" aria-pressed="${displayMode === "full"}">完整原文</button>
        </div>` : ""}
        <div class="build-rail-condensed-entry">
          <button type="button" class="build-rail-condensed-btn" data-condensed-open aria-label="整理精简版（一次整理全构筑）">
            ${icon("single")}<span>${hasActive ? "更新精简版" : "整理精简版"}</span>
          </button>
          <span class="build-rail-condensed-hint">一次整理全构筑</span>
        </div>
        ${statusText ? `<span class="build-rail-condensed-status" data-condensed-status role="status">${escape(statusText)}</span>` : ""}
      </div>`;
    }

    function openCondensedModal(triggerEl = null) {
      const index = planIndex;
      const target = targets[index];
      if (!target) return null;
      const opened = condensedDialog(
        root,
        target,
        () => arrangements.get(index),
        action => refreshCondensed(index, action),
        {
          getMode: () => getCondensedDisplayMode(index),
          setMode: mode => setCondensedDisplayMode(index, mode),
          signal,
        }
      );
      updateDialog = opened.update;
      opened.dialog.addEventListener("close", () => {
        updateDialog = null;
        triggerEl?.focus?.({ preventScroll: true });
      }, { once: true });
      refreshCondensed(index);
      return opened.dialog;
    }

    const buildCondensedAction = {
      id: "condensed",
      label: "让助手整理精简版",
      hint: "一次整理全构筑",
      get available() { return Boolean(targets[planIndex]); },
      open: triggerEl => openCondensedModal(triggerEl),
      run: triggerEl => openCondensedModal(triggerEl),
    };
    root.buildCondensedAction = buildCondensedAction;
    container.buildCondensedAction = buildCondensedAction;
    onCondensedAction?.(buildCondensedAction);
    tabs.setAttribute("role", "navigation");
    tabs.setAttribute("aria-label", "构筑阅览导航");
    tabs.classList.add("build-tabs", "build-view-rail");
    reviewControls.classList.add("build-review-controls");
    reviewControls.setAttribute("role", "group");

    function pillarFor(section) {
      return [...workbenchSections.keys()].find(key => sectionGroups[key].includes(section));
    }

    function shownSections() {
      return sectionGroups[current] || [current];
    }

    function filterGroups() {
      if (!skillSections.includes(current)) return [];
      const section = current;
      const facets = new Set();
      const rows = view === "compare" ? records(compare(pair.left, pair.right).rows).filter(row => row.section === section) : [];
      const skills = view === "compare" ? rows.flatMap(row => [row.old, row.new].filter(Boolean)) :
        plans[planIndex][section].filter(skill => matchesForm(skill, selectedForms[planIndex]) &&
          (!changedOnlyPlans[planIndex].has(current) || planChanges[planIndex].has(skill)));
      const count = view === "compare" ? rows.length : skills.length;
      if (count < 3) return [];
      for (const skill of skills) for (const facet of skillFacets(skill, section)) facets.add(facet);
      const groups = section === "passive" ? [["功能", passiveFunctions]] : skillFilters;
      return groups.map(([label, options]) => [label, options.filter(([key]) => facets.has(key))])
        .filter(([, options]) => options.length);
    }

    let skillFilterExpanded = false;

    function setSkillFilterExpanded(nextExpanded) {
      skillFilterExpanded = Boolean(nextExpanded);
      panel.querySelectorAll("[data-build-skill-filter-box]").forEach(box => {
        box.dataset.expanded = String(skillFilterExpanded);
        const toggle = box.querySelector("[data-build-skill-filter-toggle]");
        if (toggle) toggle.setAttribute("aria-expanded", String(skillFilterExpanded));
        const drawer = box.querySelector("[data-build-skill-filter-drawer]");
        if (drawer) {
          drawer.dataset.expanded = String(skillFilterExpanded);
          if (skillFilterExpanded) {
            drawer.removeAttribute("aria-hidden");
            drawer.inert = false;
          } else {
            drawer.setAttribute("aria-hidden", "true");
            drawer.inert = true;
          }
        }
      });
    }

    function selectedFilters() {
      if (!skillSections.includes(current)) return null;
      return view === "compare" ? compareFilters[current] : skillSelections[planIndex][current];
    }

    function pruneSelectedFilters(groups, active) {
      if (!active) return;
      const available = new Set(groups.flatMap(([, options]) => options.map(([key]) => key)));
      for (const key of [...active]) if (!available.has(key)) active.delete(key);
    }

    function shownFilters(groups, active, extraClass = "") {
      if (!active) return "";
      pruneSelectedFilters(groups, active);
      return renderSkillFilters(groups, active, extraClass, {
        expanded: skillFilterExpanded,
        drawerId: `${id}-skill-filter-drawer`,
        section: current || "active",
      });
    }

    function syncRailSkillFilters(groups, active) {
      if (!useSplit) {
        railSkillFilters.hidden = true;
        railSkillFilters.innerHTML = "";
        return;
      }
      if (review || view === "macro" || !current || !skillSections.includes(current) || !groups?.length || !active) {
        railSkillFilters.hidden = true;
        railSkillFilters.innerHTML = "";
        return;
      }
      pruneSelectedFilters(groups, active);
      railSkillFilters.innerHTML = renderRailSkillFilters(current, groups, active);
      railSkillFilters.hidden = false;
    }

    function activeSkillFilterLabels(groups, active) {
      if (!active?.size) return [];
      const labels = [];
      for (const [, options] of groups) {
        for (const [key, label] of options) {
          if (active.has(key)) labels.push(label);
        }
      }
      return labels;
    }

    function toggleSkillFilterKey(key) {
      const selected = selectedFilters();
      if (!selected || !key) return;
      if (!selected.delete(key)) {
        if (skillFilters[0][1].some(([id]) => id === key)) {
          for (const [id] of skillFilters[0][1]) selected.delete(id);
        }
        selected.add(key);
      }
      updateRows();
    }

    function getFilterMatch() {
      const filters = selectedFilters();
      if (!filters?.size) return () => true;
      const available = new Set(filterGroups().flatMap(([, options]) => options.map(([key]) => key)));
      const required = [...filters].filter(key => available.has(key));
      if (!required.length) return () => true;
      return facets => required.every(key => facets.includes(key));
    }

    function updateRows() {
      const active = selectedFilters(), matches = getFilterMatch();
      const groups = active ? filterGroups() : [];
      if (active) {
        root.querySelectorAll("[data-build-skill-filter]").forEach(button => {
          button.setAttribute("aria-pressed", String(active.has(button.dataset.buildSkillFilter)));
        });
        root.querySelectorAll("[data-narrow-skill-filter]").forEach(button => {
          button.setAttribute("aria-pressed", String(active.has(button.dataset.narrowSkillFilter)));
        });
        root.querySelectorAll("[data-build-clear-skill-filters], [data-narrow-clear-skill-filters]").forEach(clear => {
          clear.disabled = !active.size;
        });
      }
      const rows = [...panel.querySelectorAll(view === "compare" ? "[data-diff-row]" : "[data-build-skill-facets]")];
      for (const row of rows) {
        row.hidden = view === "compare" ? (onlyChanged && row.dataset.status === "unchanged" && !row.hasAttribute("data-review-changed")) ||
          !row.dataset.buildDiffFacets.split("|").some(side => matches(side.split(" "))) :
          row.dataset.buildFormActive !== "true" || !matches(row.dataset.buildSkillFacets.split(" "));
      }
      panel.querySelectorAll("[data-build-diff-group]").forEach(group => {
        group.hidden = !group.querySelector("[data-diff-row]:not([hidden])");
      });
      panel.querySelectorAll("[data-build-skill-group]").forEach(group => {
        group.hidden = !group.querySelector("[data-build-skill-facets]:not([hidden])");
      });
      const visible = rows.filter(row => !row.hidden).length;
      const total = rows.filter(row => row.dataset.buildFormActive !== "false").length;
      const empty = panel.querySelector("[data-build-diff-empty], [data-build-skill-empty]");
      if (empty) empty.hidden = Boolean(visible);
      const countText = `${visible} / ${total} 项`;
      root.querySelectorAll("[data-build-skill-count], [data-narrow-skill-count]").forEach(node => {
        node.textContent = countText;
      });
      if (active) {
        const activeEntries = selectedSkillFilterEntries(groups, active);
        const toggleText = formatSkillFilterToggleLabel(activeEntries.length, visible, total);
        const chipsHtml = renderSelectedSkillChips(activeEntries);
        panel.querySelectorAll("[data-build-skill-filter-box]").forEach(box => {
          const toggleLabel = box.querySelector("[data-build-skill-toggle-label]");
          if (toggleLabel) toggleLabel.textContent = toggleText;
          const chipsWrap = box.querySelector("[data-build-skill-active-chips]");
          if (chipsWrap) {
            chipsWrap.innerHTML = chipsHtml;
            chipsWrap.hidden = !activeEntries.length;
          }
          const clearBtn = box.querySelector(".build-skill-filter-clear[data-build-clear-skill-filters]");
          if (clearBtn) {
            clearBtn.hidden = !activeEntries.length;
            clearBtn.disabled = !activeEntries.length;
          }
        });
      }
      const activeBar = panel.querySelector("[data-build-skill-active-bar]");
      if (activeBar) {
        const hasSkillFilter = Boolean(active?.size);
        activeBar.hidden = !hasSkillFilter;
        const summary = activeBar.querySelector("[data-build-skill-active-summary]");
        if (summary) {
          if (hasSkillFilter) {
            const labels = activeSkillFilterLabels(groups, active);
            const labelsText = labels.join(" · ") || `${active.size} 项条件`;
            summary.innerHTML = `<span class="build-skill-active-wide">已筛 <strong>${visible}/${total}</strong> 项</span><span class="build-skill-active-narrow">当前筛选：<strong>${escape(labelsText)}</strong>（${visible}/${total}）</span>`;
            activeBar.title = `当前筛选：${labelsText}（${visible}/${total} 项）`;
          } else {
            summary.textContent = "";
            activeBar.removeAttribute("title");
          }
        }
      }
      paintNarrowTrigger();
      if (view === "single") scheduleMasonryLayout();
    }

    function sectionComplianceCount(plan, key, filter) {
      const filterSet = filter instanceof Set ? filter : parseComplianceFilters(filter);
      if (!filterSet.size) return sectionCount(plan, key);
      if (key === "panel") {
        const checkNames = new Set();
        let count = 0;
        for (const card of plan.checks || []) {
          if (matchesComplianceFilter(card.compliance, filterSet)) {
            count += 1;
            checkNames.add(clean(card.name));
          }
        }
        for (const st of plan.statuses || []) {
          if (!checkNames.has(clean(st.name)) && matchesComplianceFilter(st.compliance, filterSet)) count += 1;
        }
        return count;
      }
      if (key === "holdings") {
        return [...plan.equipment, ...plan.items, ...plan.assets]
          .filter(item => matchesComplianceFilter(item.compliance, filterSet)).length;
      }
      if (key === "active" || key === "passive" || key === "ascension") {
        return plan[key].filter(item => matchesComplianceFilter(item.compliance, filterSet)).length;
      }
      return 0;
    }

    function compareSectionStats(compared, sectionKey, leftPlan, rightPlan) {
      const groups = sectionGroups[sectionKey] || [sectionKey];
      const rows = records(compared?.rows).filter(row => groups.includes(row.section));
      const changedRows = rows.filter(row =>
        row.status !== "unchanged"
        || (row.old?.compliance?.level !== row.new?.compliance?.level
          && (row.old?.compliance?.level || row.new?.compliance?.level))
      );
      let extraTotal = 0;
      let extraChanged = 0;
      if (sectionKey === "panel") {
        const lChecks = leftPlan?.checks || [];
        const rChecks = rightPlan?.checks || [];
        if (lChecks.length || rChecks.length) {
          extraTotal = 1;
          const sig = list => JSON.stringify(list.map(c => [c.name, c.compliance?.level || "", c.compliance?.findings || []]));
          if (sig(lChecks) !== sig(rChecks)) extraChanged = 1;
        }
      }
      const total = rows.length + extraTotal;
      const changed = changedRows.length + extraChanged;
      return { total, changed, visible: onlyChanged ? changed : total };
    }

    function visibleCompareSectionsList(compared) {
      const leftPlan = plans[pair.left];
      const rightPlan = plans[pair.right];
      return [...workbenchSections.keys()].filter(sec => compareSectionStats(compared, sec, leftPlan, rightPlan).visible > 0);
    }

    function currentCompareSet() {
      if (view !== "single" || review || !entitySections.includes(current)) return null;
      return comparePicks[planIndex]?.[current] || null;
    }

    function buildCompareItems(section, pIdx) {
      const plan = plans[pIdx];
      const set = comparePicks[pIdx]?.[section];
      if (!plan || !set?.size) return [];
      const list = section === "holdings" ? plan.equipment : plan[section];
      const condensed = activeCondensed(pIdx);
      const roleLabel = section === "active" ? "主动技能" : section === "passive" ? "被动技能" : section === "holdings" ? "装备" : "登神长阶";
      const result = [];
      for (const idx of [...set]) {
        const card = list?.[idx];
        if (!card) {
          set.delete(idx);
          continue;
        }
        result.push({
          id: String(idx),
          card,
          roleLabel,
          change: planChanges[pIdx]?.get(card),
          entries: condensed?.entries,
          condensed,
        });
      }
      return result;
    }

    function syncSectionCardPicks(section, pIdx) {
      const set = comparePicks[pIdx]?.[section];
      if (!set) return;
      if (section === "holdings") {
        syncEquipmentSelection(panel, set);
        return;
      }
      panel.querySelectorAll(`[data-build-pick-section="${section}"]`).forEach(btn => {
        const idx = Number(btn.dataset.buildSectionPick);
        const picked = set.has(idx);
        btn.setAttribute("aria-pressed", String(picked));
        btn.textContent = picked ? "✓ 已选对比" : "+ 对比";
        btn.title = picked ? "移出对比" : "加入对比";
        const card = btn.closest(".build-skill, .build-ascension");
        if (card) {
          if (picked) card.dataset.comparePicked = "true";
          else delete card.dataset.comparePicked;
        }
      });
    }

    function syncCompareUI() {
      const set = currentCompareSet();
      const count = set ? set.size : 0;
      const sectionTitle = workbenchSections.get(current) || "";
      if (!count) {
        railCompareBox.hidden = true;
        railCompareBox.innerHTML = "";
        compareTray.hidden = true;
        compareTray.innerHTML = "";
        return;
      }
      const railHtml = `<div class="build-rail-compare-head"><strong>对比清单</strong><span>${escape(sectionTitle)} · ${count} 项</span></div>
        <div class="build-rail-compare-actions">
          <button type="button" class="studio-action build-compare-open-btn" data-build-open-compare>${icon("compare")}<span>打开对比 (${count})</span></button>
          <button type="button" class="build-compare-clear-btn" data-build-clear-compare>清空</button>
        </div>`;
      railCompareBox.innerHTML = railHtml;
      railCompareBox.hidden = !useSplit;
      compareTray.innerHTML = `<span class="build-compare-tray-label">已选 <strong>${count}</strong> 项${escape(sectionTitle)}</span>
        <button type="button" class="studio-action build-compare-open-btn" data-build-open-compare>${icon("compare")}<span>打开对比弹窗</span></button>
        <button type="button" class="build-compare-clear-btn" data-build-clear-compare>清空选择</button>`;
      compareTray.hidden = false;
    }

    const narrowDockTrigger = (useSplit && !isFocusMode && !root.closest("dialog"))
      ? make("button", "build-narrow-dock-trigger")
      : null;
    if (narrowDockTrigger) {
      root.classList.add("build-workbench--has-narrow-dock");
      narrowDockTrigger.type = "button";
      narrowDockTrigger.dataset.buildNarrowTrigger = "";
      narrowDockTrigger.setAttribute("aria-haspopup", "dialog");
      root.append(narrowDockTrigger);
    }

    function paintNarrowTrigger() {
      if (!narrowDockTrigger) return;
      if (view !== "single") {
        narrowDockTrigger.hidden = true;
        return;
      }
      narrowDockTrigger.hidden = false;
      const secName = review ? "问题汇总" : (workbenchSections.get(current) || "构筑");
      const activeSkill = (!review && skillSections.includes(current)) ? selectedFilters() : null;
      const skillCount = activeSkill ? activeSkill.size : 0;
      const hasComp = complianceFilters.size > 0;
      const compTone = primaryComplianceTone(complianceFilters);
      const filterDot = hasComp
        ? `<i class="build-narrow-dot" data-compliance="${escape(compTone)}" aria-hidden="true"></i>`
        : skillCount > 0
          ? `<i class="build-narrow-dot" data-skill-filter="active" aria-hidden="true"></i>`
          : "";
      let filterText = "筛选";
      if (hasComp && skillCount > 0) {
        filterText = `${formatComplianceFilterLabel(complianceFilters)} + ${skillCount}`;
      } else if (hasComp) {
        filterText = formatComplianceFilterLabel(complianceFilters);
      } else if (skillCount > 0) {
        filterText = `筛选(${skillCount})`;
      }
      narrowDockTrigger.innerHTML = `${filterDot}<span class="build-narrow-trigger-label">${escape(filterText)} · ${escape(secName)}</span>`;
      narrowDockTrigger.setAttribute("aria-label", `构筑筛选与分区（当前：${filterText} · ${secName}）`);
    }

    function openNarrowFilterDialog() {
      const dialog = make("dialog", "studio-glass-dialog build-narrow-filter-dialog");
      const headingId = `${id}-narrow-dialog-title`;
      dialog.setAttribute("aria-labelledby", headingId);
      const plan = plans[planIndex];
      const hasPanel = hasPanelContent(plan);
      const hasEntities = hasAnyEntitySection(plan);
      const red = totals[planIndex].red || 0;
      const yellow = totals[planIndex].yellow || 0;
      const exempted = totals[planIndex].exempted || 0;
      const issueTotal = red + yellow;
      const alertTotal = red + yellow + exempted;
      const hasCards = planChecks[planIndex].length > 0 && alertTotal > 0;

      const buildComplianceSectionHtml = () => {
        if (!hasCards) return "";
        const hasComp = complianceFilters.size > 0;
        return `<div class="build-narrow-section" data-narrow-compliance-section data-compliance-scope="build">
          <div class="build-narrow-section-head">
            <span title="${BUILD_COMPLIANCE_SCOPE_HINT}" data-build-tooltip="${BUILD_COMPLIANCE_SCOPE_HINT}">构筑提醒</span>
            <span class="build-compliance-filter-hint" title="${BUILD_COMPLIANCE_SCOPE_HINT}；支持多选交集" data-build-tooltip="${BUILD_COMPLIANCE_SCOPE_HINT}；支持多选交集">仅计本页构筑</span>
          </div>
          <div class="build-compliance-filter-pills" role="group" aria-label="按本页构筑提醒灯号多选筛选">
            <button type="button" class="build-compliance-pill" data-narrow-filter="" aria-pressed="${!hasComp && !review}">全部</button>
            ${red > 0 ? `<button type="button" class="build-compliance-pill" data-compliance="red" data-narrow-filter="red" aria-pressed="${complianceFilters.has("red") && !review}">越界 <b>${red}</b></button>` : ""}
            ${yellow > 0 ? `<button type="button" class="build-compliance-pill" data-compliance="yellow" data-narrow-filter="yellow" aria-pressed="${complianceFilters.has("yellow") && !review}">提醒 <b>${yellow}</b></button>` : ""}
            ${exempted > 0 ? `<button type="button" class="build-compliance-pill" data-compliance="exempted" data-narrow-filter="exempted" aria-pressed="${complianceFilters.has("exempted") && !review}">豁免 <b>${exempted}</b></button>` : ""}
          </div>
          ${issueTotal > 0 ? `<div class="build-compliance-summary-row">
            <button type="button" class="build-review-summary-link" data-narrow-review="all" aria-pressed="${review === "all"}" title="查看当前战斗构筑的全部越界与提醒项">
              <span>查看问题汇总</span><b>${issueTotal}</b>
            </button>
          </div>` : ""}
        </div>`;
      };

      const buildTabsHtml = () => {
        const hasComp = complianceFilters.size > 0;
        const tone = primaryComplianceTone(complianceFilters);
        return [...workbenchSections].map(([section, name]) => {
          if (section === "panel" && !hasPanel && hasEntities) return "";
          const cnt = hasComp ? sectionComplianceCount(plan, section, complianceFilters) : (section === "panel" ? "" : sectionCount(plan, section));
          const isEmpty = Boolean(hasComp && cnt === 0);
          const isSelected = !review && current === section;
          return `<button type="button" class="build-narrow-tab" data-narrow-tab="${section}" aria-selected="${isSelected}"${isEmpty ? ' data-filter-empty="true"' : ""}${hasComp && cnt > 0 ? ` data-filter-tone="${escape(tone)}"` : ""}>
            ${icon(section)}<span>${name}</span>${cnt !== "" ? `<small>${cnt}</small>` : ""}
          </button>`;
        }).join("");
      };

      const skillGroups = (!review && skillSections.includes(current)) ? filterGroups() : [];
      const activeSkill = (!review && skillSections.includes(current)) ? selectedFilters() : null;
      if (activeSkill) pruneSelectedFilters(skillGroups, activeSkill);
      const skillRows = [...panel.querySelectorAll("[data-build-skill-facets]")];
      const skillVisible = skillRows.filter(row => !row.hidden).length;
      const skillTotal = skillRows.filter(row => row.dataset.buildFormActive !== "false").length;
      const skillSectionHtml = (skillGroups.length && activeSkill) ? `<div class="build-narrow-section build-narrow-skill-section" data-narrow-skill-section>
        <div class="build-narrow-section-head">
          <span>${current === "passive" ? "被动功能筛选" : "技能属性筛选"}</span>
          <span class="build-narrow-skill-meta">
            <span class="build-narrow-skill-count" data-narrow-skill-count role="status">${skillVisible} / ${skillTotal} 项</span>
            <button type="button" class="build-rail-skill-clear" data-narrow-clear-skill-filters${activeSkill.size ? "" : " disabled"}>清除筛选</button>
          </span>
        </div>
        <div class="build-narrow-skill-groups">
          ${skillGroups.map(([groupName, options]) => `<div class="build-narrow-skill-group" role="group" aria-label="${escape(groupName)}">
            <span class="build-narrow-skill-group-label" aria-hidden="true">${escape(groupName)}</span>
            <div class="build-narrow-skill-pills">${options.map(([fid, flabel]) =>
              `<button type="button" class="build-skill-chip" data-narrow-skill-filter="${escape(fid)}" aria-pressed="${activeSkill.has(fid)}">${escape(flabel)}</button>`).join("")}</div>
          </div>`).join("")}
        </div>
      </div>` : "";

      dialog.innerHTML = `<header class="build-narrow-dialog-head">
        <h3 id="${headingId}">构筑筛选与分区</h3>
        <button type="button" class="build-mc-close-btn" data-narrow-close aria-label="关闭">${SkillTags.iconNode(doc, "close").outerHTML}</button>
      </header>
      ${buildComplianceSectionHtml()}
      <div class="build-narrow-section">
        <div class="build-narrow-section-head"><span>构筑分区</span></div>
        <div class="build-narrow-tab-list" data-narrow-tab-list>${buildTabsHtml()}</div>
      </div>
      ${skillSectionHtml}`;

      const syncNarrowDialog = () => {
        const hasComp = complianceFilters.size > 0;
        dialog.querySelectorAll("[data-narrow-filter]").forEach(btn => {
          const val = btn.dataset.narrowFilter || "";
          const pressed = val ? (complianceFilters.has(val) && !review) : (!hasComp && !review);
          btn.setAttribute("aria-pressed", String(pressed));
        });
        dialog.querySelectorAll("[data-narrow-review]").forEach(btn => {
          btn.setAttribute("aria-pressed", String(review === (btn.dataset.narrowReview || "all")));
        });
        const tabList = dialog.querySelector("[data-narrow-tab-list]");
        if (tabList) tabList.innerHTML = buildTabsHtml();
      };

      dialog.addEventListener("close", () => {
        dialog.remove();
        narrowDockTrigger?.focus({ preventScroll: true });
      }, { once: true });
      dialog.addEventListener("click", event => {
        if (event.target === dialog) {
          const bounds = dialog.getBoundingClientRect();
          if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) {
            dialog.close();
          }
          return;
        }
        const btn = event.target.closest("button");
        if (!btn) return;
        if (btn.hasAttribute("data-narrow-close")) {
          dialog.close();
          return;
        }
        if (btn.hasAttribute("data-narrow-skill-filter")) {
          toggleSkillFilterKey(btn.dataset.narrowSkillFilter);
          return;
        }
        if (btn.hasAttribute("data-narrow-clear-skill-filters")) {
          selectedFilters()?.clear();
          updateRows();
          return;
        }
        if (btn.hasAttribute("data-narrow-review")) {
          const nextRev = btn.dataset.narrowReview || "all";
          dialog.close();
          openReviewDialog(nextRev, narrowDockTrigger);
          return;
        }
        if (btn.hasAttribute("data-narrow-filter")) {
          applyComplianceFilter(btn.dataset.narrowFilter || "");
          syncNarrowDialog();
          return;
        }
        if (btn.hasAttribute("data-narrow-tab")) {
          const nextTab = btn.dataset.narrowTab;
          dialog.close();
          if (nextTab && (nextTab !== current || review)) {
            navigate("single", nextTab);
          }
        }
      });
      (doc.body || root).append(dialog);
      signal?.addEventListener("abort", () => {
        if (dialog.open) dialog.close();
        dialog.remove();
      }, { once: true });
      dialog.showModal();
    }

    function applyComplianceFilter(nextFilter, { replace = false } = {}) {
      const raw = clean(nextFilter).toLowerCase();
      const wasReview = Boolean(review);
      review = "";
      if (!raw || raw === "all") {
        complianceFilters.clear();
      } else if (!replace && COMPLIANCE_LEVELS.includes(raw)) {
        if (wasReview) {
          complianceFilters.clear();
          complianceFilters.add(raw);
        } else if (!complianceFilters.delete(raw)) {
          complianceFilters.add(raw);
        }
      } else {
        complianceFilters.clear();
        for (const lv of parseComplianceFilters(raw)) complianceFilters.add(lv);
      }
      if (complianceFilters.size && view === "single") {
        const plan = plans[planIndex];
        if (sectionComplianceCount(plan, current, complianceFilters) === 0) {
          const order = hasPanelContent(plan) ? ["panel", ...entitySections] : [...entitySections];
          const hit = order.find(sec => sectionComplianceCount(plan, sec, complianceFilters) > 0);
          if (hit) {
            current = hit;
            singleSection = hit;
          }
        }
      }
      paint();
      onSwitch?.();
    }

    const icon = key => SkillTags.iconNode(doc, navIcon[key]).outerHTML;
    const chapterTabs = (key, label) => `<div class="build-chapter-choices" role="tablist" aria-label="${label}分区" data-build-chapters="${key}">
      ${[...workbenchSections].map(([section, name]) => `<button type="button" id="${id}-${key}-${section}" role="tab"
        data-build-tab="${section}" aria-controls="${panel.id}">${icon(section)}<span>${name}</span><small></small></button>`).join("")}</div>`;
    tabs.innerHTML = multiple ? `<div class="build-view-choices" role="group" aria-label="构筑视角">
      ${[...viewLabels].map(([key, label]) => `
        <div class="build-view-node" data-build-view-node="${key}">
          <button type="button" id="${id}-${key}-view" data-build-view="${key}" aria-controls="${key === "macro" ? panel.id : `${id}-${key}-chapters`}">
            ${icon(key)}<span>${label}</span>${key === "macro" ? "" : '<i class="build-tree-caret" aria-hidden="true"></i>'}</button>
          ${key === "macro" ? "" : `<div class="build-chapter-fold" id="${id}-${key}-chapters">
            <div>${chapterTabs(key, label)}</div></div>`}
        </div>`).join("")}</div>` : chapterTabs("single", "构筑");

    function paintRail() {
      const focus = doc.activeElement?.dataset;
      const plan = plans[planIndex];
      const hasPanel = hasPanelContent(plan);
      const hasEntities = hasAnyEntitySection(plan);
      const compared = multiple ? compare(pair.left, pair.right) : null;

      for (const node of tabs.querySelectorAll("[data-build-view-node]")) {
        const key = node.dataset.buildViewNode, shown = key === view;
        const button = node.querySelector("[data-build-view]");
        button.setAttribute("aria-pressed", String(shown));
        const fold = node.querySelector(".build-chapter-fold");
        if (!fold) continue;
        button.setAttribute("aria-expanded", String(shown));
        fold.inert = !shown;
      }
      for (const group of tabs.querySelectorAll("[data-build-chapters]")) {
        const groupKey = group.dataset.buildChapters;
        for (const tab of group.querySelectorAll("[data-build-tab]")) {
          const sec = tab.dataset.buildTab;
          const count = tab.querySelector("small");
          if (groupKey === "compare") {
            const stats = compareSectionStats(compared, sec, plans[pair.left], plans[pair.right]);
            tab.hidden = stats.visible === 0;
            delete tab.dataset.filterEmpty;
            delete tab.dataset.filterTone;
            if (count) count.textContent = stats.visible > 0 ? String(stats.visible) : "";
          } else {
            tab.hidden = sec === "panel" && !hasPanel && hasEntities;
            if (complianceFilters.size) {
              const hit = sectionComplianceCount(plan, sec, complianceFilters);
              if (count) count.textContent = String(hit);
              if (hit === 0) {
                tab.dataset.filterEmpty = "true";
                delete tab.dataset.filterTone;
              } else {
                delete tab.dataset.filterEmpty;
                tab.dataset.filterTone = primaryComplianceTone(complianceFilters);
              }
            } else {
              delete tab.dataset.filterEmpty;
              delete tab.dataset.filterTone;
              if (count) count.textContent = entitySections.includes(sec) ? String(sectionCount(plan, sec)) : "";
            }
          }
          const selected = groupKey === view && sec === current && !tab.hidden;
          tab.setAttribute("aria-selected", String(selected && !review));
          tab.tabIndex = selected ? 0 : -1;
        }
      }
      const cards = planChecks[planIndex];
      reviewControls.setAttribute("aria-label", `构筑提醒筛选与审阅 · ${plan.name}`);
      const red = totals[planIndex].red || 0;
      const yellow = totals[planIndex].yellow || 0;
      const exempted = totals[planIndex].exempted || 0;
      const issueTotal = red + yellow;
      const alertTotal = red + yellow + exempted;
      if (view === "single" && cards.length && alertTotal > 0) {
        if (red === 0) complianceFilters.delete("red");
        if (yellow === 0) complianceFilters.delete("yellow");
        if (exempted === 0) complianceFilters.delete("exempted");
        const hasComp = complianceFilters.size > 0;
        reviewControls.hidden = false;
        reviewControls.innerHTML = `<div class="build-compliance-filter-box" data-compliance-scope="build">
          <div class="build-compliance-filter-head">
            <span class="build-compliance-filter-title" title="${BUILD_COMPLIANCE_SCOPE_HINT}" data-build-tooltip="${BUILD_COMPLIANCE_SCOPE_HINT}">构筑提醒</span>
            <span class="build-compliance-filter-hint" title="${BUILD_COMPLIANCE_SCOPE_HINT}；支持多选交集" data-build-tooltip="${BUILD_COMPLIANCE_SCOPE_HINT}；支持多选交集">仅计本页构筑</span>
          </div>
          <div class="build-compliance-filter-pills" role="group" aria-label="按本页构筑提醒灯号多选筛选">
            <button type="button" class="build-compliance-pill" data-build-compliance-filter="" aria-controls="${panel.id}" aria-pressed="${!hasComp && !review}">全部</button>
            ${red > 0 ? `<button type="button" class="build-compliance-pill" data-compliance="red" data-build-compliance-filter="red" aria-controls="${panel.id}" aria-pressed="${complianceFilters.has("red") && !review}">越界 <b>${red}</b></button>` : ""}
            ${yellow > 0 ? `<button type="button" class="build-compliance-pill" data-compliance="yellow" data-build-compliance-filter="yellow" aria-controls="${panel.id}" aria-pressed="${complianceFilters.has("yellow") && !review}">提醒 <b>${yellow}</b></button>` : ""}
            ${exempted > 0 ? `<button type="button" class="build-compliance-pill" data-compliance="exempted" data-build-compliance-filter="exempted" aria-controls="${panel.id}" aria-pressed="${complianceFilters.has("exempted") && !review}">豁免 <b>${exempted}</b></button>` : ""}
          </div>
          ${issueTotal > 0 ? `<div class="build-compliance-summary-row">
            <button type="button" class="build-review-summary-link" data-build-review="all" aria-controls="${panel.id}" aria-pressed="${review === "all"}" title="查看当前战斗构筑的全部越界与提醒项">
              <span>查看问题汇总</span><b>${issueTotal}</b>
            </button>
          </div>` : ""}
        </div>`;
      } else {
        complianceFilters.clear();
        reviewControls.innerHTML = "";
        reviewControls.hidden = true;
      }
      if (focus?.buildReview) reviewControls.querySelector(`[data-build-review="${focus.buildReview}"]`)?.focus({ preventScroll: true });
      else if (focus?.buildComplianceFilter !== undefined) {
        reviewControls.querySelector(`[data-build-compliance-filter="${focus.buildComplianceFilter}"]`)?.focus({ preventScroll: true });
      }
      paintNarrowTrigger();
    }

    function remediationPromptFor(index = planIndex) {
      const plan = plans[index];
      const issues = (planChecks[index] || []).filter(card => {
        const dims = complianceDimensions(card.compliance);
        return dims.has("red") || dims.has("yellow");
      });
      if (!issues.length) return "";
      const findings = issues.map(card => [card.name, ...(card.compliance?.findings || [])
        .filter(row => !row.exception && row.level !== "exempted")
        .map(row => row.reason)].filter(Boolean).join("："));
      return `请对照当前协议审阅「${board.characterName || board.title || plan?.name || ""}」构筑中的越界与提醒项。来源：${targets[index]?.targetKey || plan?.name || ""}。逐项核实并在本地修订稿中提出修改，保留原条。\n${findings.join("\n")}`;
    }

    async function handleExceptionAction(button, onSuccess) {
      if (!button?.hasAttribute("data-build-exception") || !(targetOptions.dossierId || targetOptions.sourceRef)) return false;
      root.inert = true;
      try {
        const result = await request("dossier-exception", {
          body: {
            ...targetOptions,
            action: button.dataset.buildException,
            rule_id: button.dataset.rule,
            scope: button.dataset.scope,
            topic: button.dataset.topic,
            reason: button.closest(".build-exception")?.querySelector("input")?.value || "",
          },
        });
        if (signal.aborted || !root.isConnected) return true;
        onExceptionsChanged?.(result);
        const next = result.board;
        if (!next?.value) {
          showCollectToast("豁免已更新，请刷新页面查看最新状态。", false);
          return true;
        }
        onSuccess?.();
        const position = panel.scrollTop;
        controller.abort();
        root.remove();
        mount(container, next.value, {
          tabs: outerTabs, reviewControls: outerReview, signal: inheritedSignal,
          compliance: next.compliance, diff: next.diff, diffs: next.diffs, emptyMessage: next.emptyMessage, ...targetOptions,
          hideReviseAction, initialComplianceFilter: serializeComplianceFilters(complianceFilters),
          initialView: view, initialSection: current, initialPlan: planIndex, initialLeft: pair.left, initialRight: pair.right,
          initialReview: review, collectContext, onSwitch, layout, hideProtocol, activeProtocol, sidebar, inSheet: isInSheet,
          focusMode: isFocusMode, lastChangeSummary, onCondensedAction, onExceptionsChanged, scrollHost,
        });
        const newPanel = container.querySelector(".build-tab-panel");
        if (newPanel) newPanel.scrollTop = position;
      } catch (error) { showCollectToast(error.message, false); }
      finally { root.inert = false; }
      return true;
    }

    let reviewDialogEl = null;
    function openReviewDialog(initialFilter = "all", triggerEl = null) {
      if (reviewDialogEl?.open) {
        reviewDialogEl.close();
      }
      const plan = plans[planIndex];
      const cards = planChecks[planIndex] || [];
      let dialogFilter = initialFilter || "all";
      const dialog = make("dialog", "studio-glass-dialog build-inspector build-review-dialog");
      reviewDialogEl = dialog;
      dialog.setAttribute("aria-labelledby", `${id}-review`);
      const body = make("div", "build-review-dialog-body");
      dialog.append(body);

      const paintDialog = () => {
        body.innerHTML = renderStructuredReview(cards, plan, dialogFilter, {
          id,
          multiple,
          activeProtocol: resolvedProtocol,
          exceptionFor: collectState.exceptionFor,
          remediationPrompt: remediationPromptFor(planIndex),
          inDialog: true,
        });
      };
      paintDialog();

      dialog.addEventListener("close", () => {
        if (reviewDialogEl === dialog) reviewDialogEl = null;
        dialog.remove();
        triggerEl?.focus?.({ preventScroll: true });
      }, { once: true });

      dialog.addEventListener("click", async event => {
        if (event.target === dialog) {
          const bounds = dialog.getBoundingClientRect();
          if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) {
            dialog.close();
          }
          return;
        }
        const btn = event.target.closest("button");
        if (!btn) return;
        if (btn.hasAttribute("data-build-review-close")) {
          dialog.close();
          return;
        }
        if (btn.hasAttribute("data-build-review-filter")) {
          dialogFilter = btn.dataset.buildReviewFilter || "all";
          paintDialog();
          dialog.querySelector(`[data-build-review-filter="${dialogFilter}"]`)?.focus({ preventScroll: true });
          return;
        }
        if (btn.hasAttribute("data-build-review-jump-section")) {
          dialog.close();
          jumpToReviewCard(btn);
          return;
        }
        if (btn.hasAttribute("data-build-exception")) {
          await handleExceptionAction(btn, () => {
            if (dialog.open) dialog.close();
          });
        }
      });

      (doc.body || root).append(dialog);
      signal?.addEventListener("abort", () => {
        if (dialog.open) dialog.close();
        dialog.remove();
      }, { once: true });
      dialog.showModal();
      dialog.querySelector("[data-build-review-close]")?.focus({ preventScroll: true });
      return dialog;
    }

    function paint() {
      closeTooltip();
      const plan = plans[planIndex];
      if (view === "single" && current === "panel" && !hasPanelContent(plan) && hasAnyEntitySection(plan)) {
        current = firstAvailableSingleSection(plan);
        singleSection = current;
      }
      if (view === "compare") {
        const compared = compare(pair.left, pair.right);
        const visibleSections = visibleCompareSectionsList(compared);
        if (visibleSections.length && !visibleSections.includes(current)) {
          current = visibleSections[0];
          compareSection = current;
        }
      }
      paintRail();
      const nextToolbar = view === "compare" ? `compare:${pair.left}:${pair.right}`
        : view === "single" ? `single:${planIndex}` : "macro";
      if (toolbarState !== nextToolbar) {
        operations.innerHTML = view === "compare" ? renderPairSelect(plans, pair, { onlyChanged })
          : view === "single" ? renderPlanSwitch(plans, planIndex) : "";
        paintCondensedStatus();
        if (view === "single" && targets[planIndex] && !requests.has(planIndex)) {
          refreshCondensed(planIndex);
        }
        if (view === "single") {
          const actionRow = make("div", "era-actions build-edit-actions");
          const sourceRef = collectContext?.sourceRef || route.get("sourceRef") || board.sourceRef;
          if (!hideReviseAction && !isFocusMode && sourceRef && !targetOptions.dossierId && !route.has("dossier") && !sourceRef.startsWith("dossier:")) {
            const revise = make("button", "studio-action");
            revise.type = "button";
            revise.innerHTML = StudioIcons.icon("pencil") + "以此开修订稿";
            revise.onclick = async () => {
              revise.disabled = true;
              try {
                const draft = await request("dossier-manage", { body: { action: "open_from_source", sourceRef } });
                location.assign("/?" + new URLSearchParams({ dossier: draft.dossierId, tab: "combat" }));
              } catch (error) {
                revise.disabled = false;
                const feedback = make("span", "error", error.message);
                feedback.setAttribute("role", "alert");
                revise.after(feedback);
              }
            };
            actionRow.append(revise);
          }
          if (exemptionEligible && !isFocusMode && !hasOuterExemptionSlot()) {
            const inlineExemption = make("span", "build-project-exemption-inline");
            inlineExemption.dataset.buildExemptionInline = "";
            actionRow.append(inlineExemption);
            window.StudioPreferences?.mount(inlineExemption, {
              projectId: targetOptions.dossierId,
              sourceRef: targetOptions.sourceRef,
              projectName: board.characterName || board.title,
            });
          }
          if (actionRow.childElementCount) operations.append(actionRow);
        }
        operations.hidden = !operations.childElementCount;
        toolbarState = nextToolbar;
      }
      const compareToggle = operations.querySelector("[data-build-only-changed]");
      if (compareToggle) compareToggle.checked = onlyChanged;
      panel.dataset.buildPerspective = view;
      panel.dataset.buildSection = review ? "review" : view === "macro" ? "macro" : current || "";
      panel.setAttribute("role", view === "macro" || !current || review ? "region" : "tabpanel");
      panel.setAttribute("aria-labelledby", review ? `${id}-review` : view === "macro" || !current ? `${id}-${view}-view` : `${id}-${view}-${current}`);
      if (review) {
        syncRailSkillFilters([], null);
        panel.innerHTML = renderStructuredReview(planChecks[planIndex], plan, review, {
          id, multiple, activeProtocol: resolvedProtocol, exceptionFor: collectState.exceptionFor,
          remediationPrompt: remediationPromptFor(planIndex),
        });
        syncCompareUI();
        return;
      }
      if (view === "macro") {
        syncRailSkillFilters([], null);
        const columns = plans.slice(matrixStart, matrixStart + 4).map((_, index) => index + matrixStart);
        panel.innerHTML = `${renderEvolutionSummary(board?.evolutionSummary, linkText)}
          <section class="build-evolution"><header><h3>版本演进矩阵</h3>
            ${plans.length > 4 ? `<div class="build-matrix-pages" role="group" aria-label="切换演进矩阵版本">
              <button type="button" data-build-matrix-page="-1"${matrixStart === 0 ? " disabled" : ""}>较早版本</button>
              <span>${matrixStart + 1}–${columns.at(-1) + 1} / ${plans.length}</span>
              <button type="button" data-build-matrix-page="1"${columns.at(-1) === plans.length - 1 ? " disabled" : ""}>较新版本</button></div>` : ""}
          </header>${renderMatrix(plans, columns, totals, inventories, adjacent, entityIds)}</section>`;
        syncCompareUI();
        return;
      }
      if (!current) {
        syncRailSkillFilters([], null);
        panel.innerHTML = `<p class="build-empty">${escape(emptyMessage)}</p>`;
        syncCompareUI();
        return;
      }
      const filterable = skillSections.includes(current);
      const currentGroups = filterable ? filterGroups() : [];
      const currentSelected = filterable ? selectedFilters() : null;
      syncRailSkillFilters(currentGroups, currentSelected);
      const filters = filterable ? shownFilters(currentGroups, currentSelected, useSplit ? "build-main-skill-filters" : "") : "";
      const activeSkillBar = (useSplit && filterable && currentGroups.length)
        ? `<div class="build-active-filter-bar build-active-skill-filter-bar" data-build-skill-active-bar hidden>
            <span class="build-skill-active-text" data-build-skill-active-summary></span>
            <button type="button" class="build-active-filter-clear" data-build-clear-skill-filters>清除</button>
          </div>`
        : "";
      if (view === "compare") {
        const compared = compare(pair.left, pair.right);
        const visibleSections = visibleCompareSectionsList(compared);
        if (!visibleSections.length) {
          syncRailSkillFilters([], null);
          panel.innerHTML = `<p class="build-empty build-compare-identical">两版本战斗构筑完全一致，暂无差异</p>`;
          syncCompareUI();
          return;
        }
        const panelReviewHtml = current === "panel" ? reviewRows(plans[pair.left].checks, plans[pair.right].checks) : "";
        panel.innerHTML = `${filters}${activeSkillBar}${panelReviewHtml}${renderSectionDiff(compared, shownSections(), id, entityIds)}`;
        updateRows();
        syncCompareUI();
        return;
      }
      const branch = baseline[planIndex];
      const showChangeToggle = Boolean(branch && entitySections.includes(current));
      const changedOnly = showChangeToggle && changedOnlyPlans[planIndex].has(current);
      const forms = filterable || current === "holdings" ? renderForms(planForms[planIndex], selectedForms[planIndex]) : "";
      const condensed = activeCondensed(planIndex);
      const hasComp = complianceFilters.size > 0;
      const activeHitCount = hasComp ? sectionComplianceCount(plan, current, complianceFilters) : null;
      const filterBanner = hasComp
        ? `<div class="build-active-filter-bar" data-compliance="${escape(primaryComplianceTone(complianceFilters))}">
            <span>当前筛选：<strong>${escape(formatComplianceFilterLabel(complianceFilters))}</strong>（本分区命中 ${activeHitCount} 项）</span>
            <button type="button" class="build-active-filter-clear" data-build-compliance-filter="">清除灯号筛选</button>
          </div>`
        : "";
      const headingBadges = (filterBanner || activeSkillBar)
        ? `<div class="build-section-heading-pills">${filterBanner}${activeSkillBar}</div>`
        : "";
      panel.innerHTML = `<div class="build-section-heading-row"><h3>${workbenchSections.get(current)}</h3>${headingBadges}</div>
        ${filters}
        ${forms || showChangeToggle ? `<div class="build-section-controls">${forms}
          ${showChangeToggle ? `<label class="build-diff-toggle" data-build-tooltip="对比基线：${escape(formatDraftVersionLabel(plans[0].name))}">
            <input type="checkbox" data-build-only-plan-changes${changedOnly ? " checked" : ""}><span>仅看相对 ${version(versionLabel(plans[0].name))} 有变动</span></label>` : ""}</div>` : ""}
        <section class="build-tab-plan" data-build-plan="${planIndex}">
          ${renderBuildSection(current, plan, `${id}-${planIndex}`, selectedForms[planIndex],
            selectedEquipment[planIndex], planChanges[planIndex], changedOnly, condensed, collectState, {
              complianceFilter: complianceFilters,
              pickedSet: comparePicks[planIndex]?.[current] || null,
              singleColumn: isFocusMode,
              recentlyChangedNames,
            })}
          ${filterable ? '<p class="build-empty" data-build-skill-empty hidden>没有符合筛选条件的技能。</p>' : ""}
          ${showChangeToggle ? renderRemoved(removedRows(branch, shownSections())) : ""}</section>`;
      if (filterable) updateRows();
      if (isRemoteSession) hideCollectButtonsForRemote();
      if (current === "panel" && !hasComp) {
        const target = panel.querySelector("[data-build-radar]");
        if (target) window.StudioReader?.renderCharacterAttributes(target, plan.attributes.map(([key, label, value]) => ({
          ...plan.attributeBreakdown?.[label], label, value, key,
        })), { build: true });
      }
      syncCompareUI();
      scheduleMasonryLayout();
    }

    function navigate(nextView, section, nextPlan) {
      if (nextPlan != null) planIndex = nextPlan;
      if (nextView === "macro") history.clear();
      const nextSection = section || (nextView === "compare" ? compareSection : singleSection);
      if (nextView !== view || nextSection !== current) skillFilterExpanded = false;
      view = nextView;
      current = nextSection;
      review = "";
      paint();
      if (view === "compare") compareSection = current;
      if (view === "single") singleSection = current;
      panel.scrollTop = 0;
      animate(panel, "build-content-enter");
      onSwitch?.();
    }

    function animate(element, className) {
      if (!element || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      element.classList.remove(className);
      void element.offsetWidth;
      element.classList.add(className);
      element.addEventListener("animationend", () => element.classList.remove(className), { once: true });
    }

    function jumpToPillar(button) {
      const section = button.dataset.buildPillar;
      const index = Number(button.dataset.buildPillarVersion);
      remember();
      if (!index) {
        navigate("single", section, 0);
        tabs.querySelector(`[data-build-view-node="single"] [data-build-tab="${section}"]`)?.focus({ preventScroll: true });
        return;
      }
      pair.left = index - 1;
      pair.right = index;
      if (skillSections.includes(section)) {
        compareFilters[section]?.clear();
      }
      onlyChanged = true;
      if (current === section) paint();
      else navigate("compare", section);
      const target = panel.querySelector('[data-diff-row]:not([hidden])');
      if (!target) return;
      target.focus({ preventScroll: true });
      target.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
      animate(target, "build-jump-highlight");
    }

    function paintInspector() {
      closeTooltip();
      const compared = compare(inspectPair.left, inspectPair.right);
      const indexed = indexEntries(records(compared.rows).map(row => [row.section, clean(row.name), row]));
      const row = indexed.get(inspectorEntity.key)?.value || compared.rows.find(item =>
        item.section === inspectorEntity.section && item.renamedFrom === inspectorEntity.name);
      const heading = `${id}-inspect-title`;
      const entity = row?.new ?? row?.old ?? inspectorEntity.value;
      const quality = clean(entity?.quality);
      const type = skillKinds.get(inspectorEntity.section) || "";
      const badge = quality || type || workbenchSections.get(pillarFor(inspectorEntity.section));
      const render = (side, which, other) => `<section class="build-inspect-version" data-diff-side="${which}">
        <h4>${version(formatDraftVersionLabel(plans[inspectPair[side]].name))}</h4>
        ${renderDiffSide(row?.[which], row?.[other], which, inspectorEntity.section)}
        <button type="button" data-build-inspect-version="${inspectPair[side]}">打开此版完整详阅 ${version(versionLabel(plans[inspectPair[side]].name))}</button>
      </section>`;
      inspector.innerHTML = `<header class="build-inspector-head"><h3 id="${heading}">
        ${badge ? `<span class="build-inspector-kind" data-quality="${QUALITY[quality] || ""}">${escape(badge)}</span>` : ""}
        <span>${row?.renamedFrom ? renamedLabel(row) : escape(inspectorEntity.name)}</span></h3>
        <button type="button" data-build-inspect-close aria-label="关闭微观对照" data-build-tooltip="关闭微观对照">${SkillTags.iconNode(doc, "close").outerHTML}</button></header>
        ${renderPairSelect(plans, inspectPair, { inspect: true })}
        ${row ? `<p class="build-inspect-status" data-status="${row.status}">${row.renamedFrom ? "改名重构" : diffStatuses[row.status]}</p>` : ""}
        <div class="build-diff-columns">${render("left", "old", "new")}${render("right", "new", "old")}</div>`;
    }

    function openInspector(button) {
      inspectorEntity = entities[Number(button.dataset.buildInspect)];
      if (!inspectorEntity || !multiple) return;
      inspectTrigger = button;
      const index = Number(button.dataset.buildMatrixVersion);
      inspectPair = Number.isInteger(index) ? { left: Math.max(0, index - 1), right: Math.max(1, index) } : { ...pair };
      if (!Number.isInteger(index) && ![inspectPair.left, inspectPair.right].some(side => inventories[side].has(inspectorEntity.key))) {
        const matching = inventories.findIndex(inventory => inventory.has(inspectorEntity.key));
        if (matching >= 0) inspectPair = { left: Math.max(0, matching - 1), right: Math.max(1, matching) };
      }
      if (!inspector) {
        inspector = make("dialog", "studio-glass-dialog build-inspector");
        inspector.setAttribute("aria-labelledby", `${id}-inspect-title`);
        (doc.body || root).append(inspector);
        inspector.addEventListener("close", () => { closeTooltip(); inspectTrigger?.focus({ preventScroll: true }); }, events);
        inspector.addEventListener("click", event => {
          if (event.target === inspector) {
            const bounds = inspector.getBoundingClientRect();
            if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) inspector.close();
            return;
          }
          const button = event.target.closest("button");
          if (!button) return;
          if (button.hasAttribute("data-build-inspect-close")) inspector.close();
          else if (button.hasAttribute("data-build-pair-swap")) {
            [inspectPair.left, inspectPair.right] = [inspectPair.right, inspectPair.left];
            paintInspector();
            const swap = inspector.querySelector("[data-build-pair-swap]");
            swap.focus({ preventScroll: true });
            animate(swap, "build-swap-active");
            animate(inspector.querySelector(".build-diff-columns"), "build-content-enter");
          } else if (button.hasAttribute("data-build-inspect-version")) {
            const section = pillarFor(inspectorEntity.section);
            if (view === "macro") remember();
            inspector.close();
            navigate("single", section, Number(button.dataset.buildInspectVersion));
            tabs.querySelector('[data-build-view="single"]')?.focus({ preventScroll: true });
          }
        }, events);
        inspector.addEventListener("change", event => {
          const side = event.target.hasAttribute("data-build-inspect-left") ? "left" :
            event.target.hasAttribute("data-build-inspect-right") ? "right" : "";
          if (!side) return;
          inspectPair[side] = Number(event.target.value);
          paintInspector();
          inspector.querySelector(`[data-build-inspect-${side}]`).focus({ preventScroll: true });
        }, events);
        signal?.addEventListener("abort", () => { if (inspector.open) inspector.close(); inspector.remove(); }, { once: true });
      }
      paintInspector();
      inspector.showModal();
      inspector.querySelector("[data-build-inspect-close]").focus({ preventScroll: true });
      closeTooltip();
    }

    tabs.addEventListener("click", event => {
      const main = event.target.closest("[data-build-view]");
      const tab = event.target.closest("[data-build-tab]");
      if (main && (main.dataset.buildView !== view || review)) {
        if (view === "macro" && main.dataset.buildView !== "macro") remember();
        navigate(main.dataset.buildView);
      } else if (tab && (tab.dataset.buildTab !== current || review)) {
        if (view === "macro") remember();
        navigate(view, tab.dataset.buildTab);
      }
    }, events);
    tabs.addEventListener("keydown", event => {
      const group = event.target.closest(".build-chapter-choices");
      const keys = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"];
      if (!group || !keys.includes(event.key)) return;
      const buttons = [...group.querySelectorAll("[data-build-tab]")].filter(btn => !btn.hidden && !btn.disabled);
      if (!buttons.length) return;
      const step = ["ArrowLeft", "ArrowUp"].includes(event.key) ? -1 : 1;
      const curIdx = buttons.indexOf(event.target);
      const index = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1
        : ((curIdx < 0 ? 0 : curIdx) + step + buttons.length) % buttons.length;
      event.preventDefault();
      if (current !== buttons[index].dataset.buildTab || review) {
        navigate(view, buttons[index].dataset.buildTab);
      }
      group.querySelector(`[data-build-tab="${current}"]`)?.focus({ preventScroll: true });
    }, events);
    reviewControls.addEventListener("click", event => {
      const filterBtn = event.target.closest("[data-build-compliance-filter]");
      if (filterBtn) {
        applyComplianceFilter(filterBtn.dataset.buildComplianceFilter || "");
        return;
      }
      const button = event.target.closest("[data-build-review]");
      if (!button) return;
      openReviewDialog(button.dataset.buildReview || "all", button);
    }, events);
    function jumpToReviewCard(button) {
      const rawTab = button.dataset.buildReviewJumpSection || "panel";
      const groupKey = button.dataset.buildReviewJumpGroup || "";
      const targetTab = rawTab === "skills" ? (groupKey === "passive" ? "passive" : "active") : rawTab;
      const targetName = clean(button.dataset.buildReviewJumpName);
      if (review || view === "macro") remember();
      if (skillSections.includes(targetTab)) {
        skillSelections[planIndex][targetTab]?.clear();
        selectedForms[planIndex] = "";
      } else if (targetTab === "holdings") {
        selectedForms[planIndex] = "";
      }
      changedOnlyPlans[planIndex].delete(targetTab);
      navigate("single", targetTab);
      requestAnimationFrame(() => {
        if (!panel.isConnected) return;
        let targetEl = null;
        if (targetName) {
          targetEl = [...panel.querySelectorAll("[data-card-name]")].find(node => clean(node.dataset.cardName) === targetName);
          if (!targetEl) {
            const heading = [...panel.querySelectorAll(".build-skill-header :is(h2, h3, h4, h5)")].find(
              node => clean(node.firstChild?.textContent || node.textContent) === targetName);
            targetEl = heading?.closest(".build-skill, .build-ascension");
          }
        }
        if (!targetEl && targetTab === "panel") {
          targetEl = panel.querySelector("[data-build-radar], .build-resources, .build-coverage") || panel;
        }
        if (!targetEl) return;
        targetEl.tabIndex = -1;
        targetEl.focus({ preventScroll: true });
        const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
        targetEl.scrollIntoView({ block: "center", behavior: reduced ? "instant" : "smooth" });
        animate(targetEl, "build-jump-highlight");
      });
    }

    root.addEventListener("toggle", event => {
      if (panel.contains(event.target) && event.target.open) scheduleMasonryLayout();
    }, { ...(events || {}), capture: true });

    root.addEventListener("click", async event => {
      const button = event.target.closest("button");
      if (!button) return;
      if (button.hasAttribute("data-build-narrow-trigger")) {
        openNarrowFilterDialog();
        return;
      }
      if (button.hasAttribute("data-build-open-compare")) {
        const sec = current;
        const pIdx = planIndex;
        const items = buildCompareItems(sec, pIdx);
        if (!items.length) {
          syncCompareUI();
          return;
        }
        const kind = sec === "holdings" ? "equipment" : sec === "ascension" ? "ascension" : "skill";
        openCompareDialog({
          title: `${workbenchSections.get(sec) || "卡片"}对比`,
          kind,
          items,
          trigger: button,
          onRemove(removeId) {
            comparePicks[pIdx]?.[sec]?.delete(Number(removeId));
            syncSectionCardPicks(sec, pIdx);
            syncCompareUI();
            return buildCompareItems(sec, pIdx);
          },
          onClear() {
            comparePicks[pIdx]?.[sec]?.clear();
            syncSectionCardPicks(sec, pIdx);
            syncCompareUI();
          },
        });
        return;
      }
      if (button.hasAttribute("data-build-clear-compare")) {
        const set = currentCompareSet();
        if (set) {
          set.clear();
          syncSectionCardPicks(current, planIndex);
          syncCompareUI();
        }
        return;
      }
      if (!panel.contains(button) && !operations.contains(button) && !railSkillFilters.contains(button) && !railCondensedBox.contains(button)) return;
      if (button.hasAttribute("data-build-compliance-filter")) {
        applyComplianceFilter(button.dataset.buildComplianceFilter || "");
        return;
      }
      if (button.hasAttribute("data-build-section-pick")) {
        const sec = button.dataset.buildPickSection;
        const idx = Number(button.dataset.buildSectionPick);
        const set = comparePicks[planIndex]?.[sec];
        if (set && Number.isInteger(idx)) {
          if (!set.delete(idx)) set.add(idx);
          syncSectionCardPicks(sec, planIndex);
          syncCompareUI();
        }
        return;
      }
      if (button.hasAttribute("data-build-exception") && (targetOptions.dossierId || targetOptions.sourceRef)) {
        await handleExceptionAction(button);
        return;
      }
      if (button.hasAttribute("data-build-card-view")) {
        toggleCardView(button, cardViewOverrides[planIndex], scheduleMasonryLayout);
        return;
      }
      if (button.hasAttribute("data-build-card-expand")) {
        const card = button.closest(".build-skill, .build-ascension");
        const body = card?.querySelector(":scope > .build-card-body");
        if (!body) return;
        const expanded = button.getAttribute("aria-expanded") !== "true";
        body.classList.toggle("is-clamped", !expanded);
        card.dataset.cardExpanded = String(expanded);
        button.setAttribute("aria-expanded", String(expanded));
        button.textContent = expanded ? "收起 ▴" : "展开全部 ▾";
        return;
      }
      if (button.hasAttribute("data-build-review-filter")) {
        review = button.dataset.buildReviewFilter || "all";
        paint();
        panel.querySelector(`[data-build-review-filter="${review}"]`)?.focus({ preventScroll: true });
        return;
      }
      if (button.hasAttribute("data-build-review-jump-section")) {
        jumpToReviewCard(button);
        return;
      }
      if (button.hasAttribute("data-build-collect")) {
        collectCard(button);
        return;
      }
      if (button.hasAttribute("data-condensed-display")) {
        const nextMode = button.dataset.condensedDisplay === "full" ? "full" : "condensed";
        setCondensedDisplayMode(planIndex, nextMode);
        railCondensedBox.querySelector(`[data-condensed-display="${nextMode}"]`)?.focus({ preventScroll: true });
        return;
      }
      if (button.hasAttribute("data-condensed-open")) {
        openCondensedModal(button);
      } else if (button.hasAttribute("data-build-inspect")) openInspector(button);
      else if (button.hasAttribute("data-build-pillar")) jumpToPillar(button);
      else if (button.hasAttribute("data-build-plan-switch")) {
        navigate("single", current, Number(button.dataset.buildPlanSwitch));
        operations.querySelector(`[data-build-plan-switch="${planIndex}"]`)?.focus({ preventScroll: true });
      } else if (button.hasAttribute("data-build-matrix-page")) {
        matrixStart = Math.max(0, Math.min(plans.length - 4, matrixStart + Number(button.dataset.buildMatrixPage)));
        paint();
        panel.querySelector(`[data-build-matrix-page="${button.dataset.buildMatrixPage}"]:not([disabled])`)?.focus({ preventScroll: true });
      } else if (button.hasAttribute("data-build-pair-swap")) {
        [pair.left, pair.right] = [pair.right, pair.left];
        paint();
        const swap = operations.querySelector("[data-build-pair-swap]");
        swap?.focus({ preventScroll: true });
        animate(swap, "build-swap-active");
        animate(panel.querySelector(".build-section-diff, .build-aligned-review"), "build-content-enter");
      } else if (button.matches("[data-build-clear-review]")) {
        const grade = review;
        navigate(view, current);
        reviewControls.querySelector(`[data-build-review="${grade}"]`)?.focus({ preventScroll: true });
      } else if (button.matches("[data-build-skill-filter-toggle]")) {
        setSkillFilterExpanded(!skillFilterExpanded);
        button.focus({ preventScroll: true });
      } else if (button.matches("[data-build-skill-remove]")) {
        const box = button.closest("[data-build-skill-filter-box]");
        toggleSkillFilterKey(button.dataset.buildSkillRemove);
        box?.querySelector("[data-build-skill-filter-toggle]")?.focus({ preventScroll: true });
      } else if (button.matches("[data-build-skill-filter]")) {
        toggleSkillFilterKey(button.dataset.buildSkillFilter);
      } else if (button.matches("[data-build-clear-skill-filters]")) {
        selectedFilters()?.clear();
        updateRows();
        const focusHost = button.closest(".build-skill-filters, .build-rail-skill-box") || (railSkillFilters.hidden ? panel : railSkillFilters);
        (focusHost.querySelector("[data-build-skill-filter-toggle]") || focusHost.querySelector("[data-build-skill-filter]"))?.focus({ preventScroll: true });
      } else if (button.matches("[data-build-equipment-form]")) {
        const clickedForm = button.dataset.buildEquipmentForm;
        const form = selectedForms[planIndex] === clickedForm ? "" : clickedForm;
        selectedForms[planIndex] = form;
        for (const item of selectedEquipment[planIndex]) {
          if (!matchesForm(plans[planIndex].equipment[item], form)) selectedEquipment[planIndex].delete(item);
        }
        paint();
        [...panel.querySelectorAll("[data-build-equipment-form]")].find(item => item.dataset.buildEquipmentForm === clickedForm)?.focus({ preventScroll: true });
      } else if (button.matches("[data-build-equipment-slot], [data-build-equipment-pick], [data-build-equipment-remove], [data-build-equipment-clear]")) {
        const group = button.closest("[data-build-plan]");
        const index = Number(group?.dataset.buildPlan ?? planIndex);
        const selected = selectedEquipment[index];
        const slot = button.dataset.buildEquipmentSlot ?? button.dataset.buildEquipmentPick;
        const removed = button.dataset.buildEquipmentRemove;
        if (slot !== undefined) {
          if (!selected.delete(Number(slot))) selected.add(Number(slot));
        } else if (removed !== undefined) selected.delete(Number(removed));
        else selected.clear();
        syncEquipmentSelection(group || panel, selected);
        syncCompareUI();
      }
    }, events);
    root.addEventListener("change", event => {
      if (!panel.contains(event.target) && !operations.contains(event.target)) return;
      const side = event.target.hasAttribute("data-build-diff-left") ? "left" :
        event.target.hasAttribute("data-build-diff-right") ? "right" : "";
      if (side) {
        pair[side] = Number(event.target.value);
        paint();
        operations.querySelector(`[data-build-diff-${side}]`)?.focus({ preventScroll: true });
      } else if (event.target.matches("[data-build-only-changed]")) {
        onlyChanged = event.target.checked;
        if (view === "compare") paint();
        else updateRows();
      } else if (event.target.matches("[data-build-only-plan-changes]")) {
        if (event.target.checked) changedOnlyPlans[planIndex].add(current);
        else changedOnlyPlans[planIndex].delete(current);
        if (event.target.checked && current === "holdings") {
          for (const item of selectedEquipment[planIndex]) {
            if (!planChanges[planIndex].has(plans[planIndex].equipment[item])) selectedEquipment[planIndex].delete(item);
          }
        }
        paint();
        panel.querySelector("[data-build-only-plan-changes]")?.focus({ preventScroll: true });
      }
    }, events);

    function findFocusCardNode(cardName) {
      const target = clean(cardName);
      if (!target) return null;
      const exact = [...panel.querySelectorAll("[data-card-name]")].find(node => clean(node.dataset.cardName) === target);
      if (exact) return exact;
      const heading = [...panel.querySelectorAll(".build-skill-header :is(h2, h3, h4, h5)")].find(
        node => clean(node.firstChild?.textContent || node.textContent) === target
      );
      if (heading) return heading.closest(".build-skill, .build-ascension") || heading;
      const fuzzy = [...panel.querySelectorAll("[data-card-name]")].find(
        node => clean(node.dataset.cardName).includes(target) || target.includes(clean(node.dataset.cardName))
      );
      return fuzzy || null;
    }

    function findFirstComplianceCardNode(targetCompSet) {
      const candidates = [...panel.querySelectorAll(".build-skill[data-compliance], .build-ascension[data-compliance], .build-review-card[data-compliance], .build-coverage[data-compliance]")];
      if (!candidates.length) return null;
      if (!targetCompSet?.size) return candidates[0];
      const hit = candidates.find(node => {
        const lv = clean(node.dataset.compliance).toLowerCase();
        const isPartial = node.dataset.partialException === "true" || Boolean(node.querySelector('[data-partial-exception="true"]'));
        const dims = new Set();
        if (lv === "red" || lv === "yellow" || lv === "exempted") dims.add(lv);
        if (isPartial) dims.add("exempted");
        return [...targetCompSet].every(req => dims.has(req));
      });
      return hit || candidates[0];
    }

    function scrollTargetIntoCenter(targetEl) {
      if (!targetEl) return;
      const reduced = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
      const behavior = reduced ? "instant" : "smooth";
      const host = scrollHost && scrollHost !== doc && scrollHost.isConnected ? scrollHost : null;
      if (host && typeof host.scrollTo === "function" && host.scrollHeight > host.clientHeight + 2) {
        const hostRect = host.getBoundingClientRect();
        const targetRect = targetEl.getBoundingClientRect();
        const nextTop = host.scrollTop + (targetRect.top - hostRect.top) - Math.max(0, (host.clientHeight - targetRect.height) / 2);
        host.scrollTo({ top: Math.max(0, nextTop), behavior });
        return;
      }
      targetEl.scrollIntoView?.({ block: "center", behavior });
    }

    let focusPulseTimer = null;
    signal?.addEventListener("abort", () => clearTimeout(focusPulseTimer), { once: true });

    function pulseFocusedNode(targetEl) {
      if (!targetEl) return;
      const detailsParent = targetEl.closest("details");
      if (detailsParent && !detailsParent.open) detailsParent.open = true;
      targetEl.tabIndex = -1;
      targetEl.focus?.({ preventScroll: true });
      scrollTargetIntoCenter(targetEl);
      targetEl.classList.remove("build-focus-pulse", "is-locate-highlight");
      void targetEl.offsetWidth;
      targetEl.classList.add("build-focus-pulse", "is-locate-highlight");
      clearTimeout(focusPulseTimer);
      focusPulseTimer = setTimeout(() => targetEl.classList.remove("build-focus-pulse", "is-locate-highlight"), 1900);
    }

    function applyFocusTarget({ section = "", cardName = "", compliance: nextCompliance, complianceFilter: nextComp } = {}, { isInitial = false } = {}) {
      const plan = plans[planIndex];
      const targetCard = clean(cardName);
      const rawComp = nextCompliance !== undefined ? nextCompliance : nextComp;
      const requestedCompSet = rawComp !== undefined ? parseComplianceFilters(rawComp) : null;
      let targetSection = normalizeTargetSection(section, plan);
      if (!targetSection && targetCard) {
        targetSection = resolveSectionForCard(plan, targetCard);
      }
      if (!targetSection && requestedCompSet?.size) {
        const order = hasPanelContent(plan) ? ["panel", ...entitySections] : [...entitySections];
        targetSection = order.find(sec => sectionComplianceCount(plan, sec, requestedCompSet) > 0) || "";
      }
      if (rawComp !== undefined) {
        complianceFilters.clear();
        for (const lv of requestedCompSet) complianceFilters.add(lv);
      }
      if (targetCard) {
        if (targetSection && skillSections.includes(targetSection)) {
          skillSelections[planIndex][targetSection]?.clear();
        }
        selectedForms[planIndex] = "";
        if (targetSection) changedOnlyPlans[planIndex].delete(targetSection);
      }
      const needSwitch = !isInitial
        || rawComp !== undefined
        || (targetSection && (view !== "single" || current !== targetSection || review));
      if (needSwitch) {
        view = "single";
        review = "";
        if (targetSection) {
          current = targetSection;
          singleSection = targetSection;
        }
        paint();
        onSwitch?.();
      }
      const revealAndPulse = () => {
        if (signal.aborted || !panel.isConnected) return;
        let targetEl = targetCard ? findFocusCardNode(targetCard) : null;
        if (targetCard && !targetEl && complianceFilters.size) {
          complianceFilters.clear();
          paint();
          onSwitch?.();
          targetEl = findFocusCardNode(targetCard);
        }
        if (targetCard && targetEl?.hidden) {
          if (skillSections.includes(current)) {
            skillSelections[planIndex][current]?.clear();
            updateRows();
          }
          if (targetEl.hidden) targetEl.hidden = false;
        }
        if (!targetEl && !targetCard && requestedCompSet?.size) {
          targetEl = findFirstComplianceCardNode(requestedCompSet);
          if (!targetEl && skillSections.includes(current) && selectedFilters()?.size) {
            selectedFilters().clear();
            updateRows();
            targetEl = findFirstComplianceCardNode(requestedCompSet);
          }
        }
        if (!targetEl && targetSection === "panel") {
          targetEl = panel.querySelector("[data-build-radar], .build-resources, .build-coverage, .build-review-card") || panel;
        } else if (!targetEl && targetSection) {
          targetEl = panel.querySelector(".build-section-heading-row") || panel;
        }
        if (targetEl) {
          balanceMasonry(panel);
          pulseFocusedNode(targetEl);
        }
      };
      requestAnimationFrame(() => requestAnimationFrame(revealAndPulse));
    }

    if (typeof window !== "undefined") {
      window.addEventListener("mingding:build-focus", event => {
        if (signal.aborted || !root.isConnected) return;
        const detail = event?.detail;
        if (!detail || typeof detail !== "object") return;
        applyFocusTarget(detail, { isInitial: false });
      }, events);
    }

    paint();
    if (initialLocate && typeof initialLocate === "object") {
      applyFocusTarget(initialLocate, { isInitial: true });
    } else if (resolvedFocusCard || resolvedFocusSection) {
      applyFocusTarget({ section: resolvedFocusSection, cardName: resolvedFocusCard }, { isInitial: true });
    } else if (skillTab && current === skillTab) {
      const heading = [...panel.querySelectorAll(".build-skill-header h3")].find(node => node.firstChild?.textContent === skillName);
      if (heading) { heading.tabIndex = -1; heading.focus(); }
    }
    return {
      root,
      buildCondensedAction,
      openCondensedDialog: openCondensedModal,
      openReviewDialog,
      locate: (opts = {}) => applyFocusTarget(opts || {}, { isInitial: false }),
      focusItem: applyFocusTarget,
      destroy: () => controller.abort(),
    };
  }

  function focusItem(detail = {}) {
    if (typeof window === "undefined" || typeof CustomEvent !== "function") return false;
    window.dispatchEvent(new CustomEvent("mingding:build-focus", { detail: detail || {} }));
    return true;
  }

  function tacticsLink(board, item) {
    const params = new URLSearchParams({ view: "tactics" });
    const sourceRef = item.kind === "dossier" ? `dossier:${item.id}:${item.branchId || "main"}`
      : item.kind === "tavern" ? item.id : board?.sourceRef;
    const name = clean(board?.characterName) || clean(item.title);
    if (sourceRef) params.set("sourceRef", sourceRef);
    if (item.kind === "dossier" && board?.sourceRef && board.sourceRef !== sourceRef) {
      params.set("entryRef", board.sourceRef);
    }
    if (name) params.set("name", name);
    return `/?${params}`;
  }

  window.MingdingBuild = Object.freeze({
    render, mount, protocolTitle, shortProtocolLabel, renderCompactProtocolLine, renderProtocol, reviewGuide,
    isOfficialBaseProtocol, OFFICIAL_BASE_PROTOCOL_NOTICE, BUILD_COMPLIANCE_SCOPE_HINT,
    renderSkillFilters, renderRailSkillFilters, formatSkillFilterToggleLabel,
    characterPlan, hasCharacterBuild, hasPanelContent, renderSkill, renderEquipment, renderAscension, tacticsLink,
    renderHoldingsBlock, bindHoldingsBlock, availableForms, matchesForm, cardForms, renderEquipmentMap, toggleCardView,
    openCompareDialog, comparePickButton, focusItem,
    compareMasonryColumnCount, distributeCompareMasonry, parseComplianceFilters, matchesComplianceFilter,
    complianceDimensions, skillFilters, skillFacets,
    cleanExceptionNote, inspectCompliance, complianceBadge, extractRecentlyChangedNames,
    formatDraftVersionLabel, versionLabel,
    parsePersonalityCode, renderPersonalityBadge, extractCardInscription, formatProtocolVersion, formatProtocolCoordMode,
    renderCostLine(text) { return hasValue(text) ? costLine(clean(text)).outerHTML : ""; },
    renderTagChip(tag) { return hasValue(tag) ? SkillTags.chip(doc, clean(tag)).outerHTML : ""; },
    skillPower, skillCosts,
    condensedHash, condensedSerial, condensedTarget,
    skillIcon(type) { return SkillTags.iconNode(doc, type === "被动" ? "passive" : "active").outerHTML; },
    attributeIcon(label) {
      const info = SkillTags.classify(label);
      return info.kind === "attr" ? SkillTags.iconNode(doc, info.icon) : null;
    },
  });
})();
