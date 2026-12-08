"use strict";

(() => {
  const entities = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  const escape = value => String(value ?? "").replace(/[&<>"']/g, character => entities[character]);
  const hasText = value => typeof value === "string" && Boolean(value.trim());
  const records = value => Array.isArray(value) ? value.filter(item => item && typeof item === "object") : [];

  function renderPortraitExportNote(dossier) {
    const info = dossier?.portraitOverride;
    if (!info?.hasOverride) return "";
    if (info.hasExternalUrl) {
      const count = (info.externalUrls || []).length || 1;
      return `<p class="edition-portrait-export-note">已配置 ${count} 张图床外链立绘，导出世界书条目时将自动带入立绘外链。</p>`;
    }
    if (info.hasLocalOnly) {
      return `<p class="edition-portrait-export-note" data-tone="warn">本地上传的图片仅作本机预览，不会写入世界书；需带入酒馆请在「管理立绘」中填写图床外链。</p>`;
    }
    return "";
  }

  function workshopSourcePreview(dossier) {
    const status = dossier?.tavernStatus || {};
    const rawBook = status.workshopSourceBook;
    const bookObj = rawBook && typeof rawBook === "object" ? rawBook : null;
    const bookName = String(
      bookObj?.name || bookObj?.bookName || bookObj?.filename || (typeof rawBook === "string" ? rawBook : "") || status.sourceFile || "",
    ).trim();
    const rawRef = String(status.sourceRef || "");
    const refUidMatch = /[:#](\d+)\s*$/.exec(rawRef);
    const uid = status.workshopSourceUid ?? bookObj?.uid ?? (refUidMatch ? refUidMatch[1] : null);
    const title = String(status.workshopSourceTitle || bookObj?.title || bookObj?.comment || dossier?.name || "").trim();
    const disabled = typeof bookObj?.disabled === "boolean" ? bookObj.disabled : Boolean(status.sourceDisabled);
    return { bookName, title, uid, disabled };
  }

  function renderDisableChecklistHtml(items, { heading = "酒馆原书停用清单", hint = "" } = {}) {
    const rows = Array.isArray(items) ? items.filter(item => item && typeof item === "object") : [];
    if (!rows.length) return "";
    return `<div class="edition-disable-checklist" data-disable-checklist>
      <div class="edition-disable-checklist-head">
        <strong>${escape(heading)}</strong>
        ${hint ? `<span class="edition-disable-checklist-hint">${escape(hint)}</span>` : ""}
      </div>
      <ul class="edition-disable-checklist-rows">${rows.map(row => {
        const book = String(row.bookName || row.sourceBook || row.book || row.sourceFile || "第三方世界书").trim();
        const title = String(row.title || row.comment || row.name || "原条目").trim();
        const uid = row.uid != null && row.uid !== "" ? `UID ${row.uid}` : "";
        const isDisabled = Boolean(row.disabled ?? row.sourceDisabled);
        return `<li class="edition-disable-checklist-item" data-disabled="${isDisabled ? "true" : "false"}">
          <div class="edition-disable-checklist-main">
            <span class="edition-disable-checklist-book">${escape(book)}</span>
            <strong class="edition-disable-checklist-title">${escape(title)}</strong>
            ${uid ? `<code class="edition-disable-checklist-uid">${escape(uid)}</code>` : ""}
          </div>
          <span class="edition-disable-state" data-state="${isDisabled ? "disabled" : "active"}">${isDisabled ? "原书已停用" : "仍启用 · 请到原书手动关闭"}</span>
        </li>`;
      }).join("")}</ul>
    </div>`;
  }

  function renderExports(dossier) {
    const draft = dossier.structured_draft || {};
    const hasScript = Boolean(dossier.event_graph || (dossier.combat_enabled && Object.keys(draft).length));
    const hasEntry = Boolean(hasScript || hasText(dossier.formal_markdown) || dossier.confirmed_facts?.length);
    const workshop = Boolean(dossier.tavernStatus?.workshopManaged);
    const included = Boolean(dossier.includeInCollection);
    const needsReview = dossier.manuscript_needs_review;
    const canExport = workshop
      ? Boolean((hasEntry || hasText(dossier.exportContent)) && !needsReview)
      : (Object.hasOwn(dossier, "exportContent") ? hasText(dossier.exportContent) : hasEntry && !needsReview);
    const canJoin = dossier.tavernStatus?.collectionEligible;
    const isRefBaseline = Boolean(dossier.tavernStatus?.isReferenceBaseline);
    const wholeExportLabel = workshop
      ? "导出方式 A · 独立去标覆盖包"
      : isRefBaseline
        ? "整条导出（独立世界书条目）"
        : "整条导出（替换酒馆旧条）";
    const wsPreview = workshop ? workshopSourcePreview(dossier) : null;
    const wsGuideHtml = workshop ? `<div class="edition-workshop-guide" data-workshop-export-guide>
      <p class="edition-workshop-guide-lead">此条目关联第三方世界书，直接导出将自动剥离工坊标记生成独立覆盖包（方式 A），不会改动原作者原书。</p>
      ${wsPreview?.bookName ? renderDisableChecklistHtml(
        [{ bookName: wsPreview.bookName, title: wsPreview.title, uid: wsPreview.uid, disabled: wsPreview.disabled }],
        { heading: "酒馆原书停用清单预览", hint: "导入覆盖包后，请确认酒馆原书中的对应旧条已关闭，防止双触发" },
      ) : ""}
      <div class="edition-workshop-guide-foot">
        <a class="studio-action edition-workshop-link" href="/?view=workshop&amp;tab=updates">${StudioIcons.icon("refresh", 14)}前往工坊更新对比（合打多条覆盖包 / 切换方式 B 整本兼容版）</a>
      </div>
    </div>` : "";
    return `<section class="detail-section edition-export">
      <h2>导出</h2>
      ${isRefBaseline ? '<p class="edition-baseline-note" data-reference-baseline-note>官方世界书永只读，导出文件将采用独立条目 UID，可直接作为补充世界书挂载酒馆，不会改动官方原书。</p>' : ""}
      ${renderPortraitExportNote(dossier)}
      <div class="edition-export-main">
        <button class="primary" type="button" data-edition-export="whole_entry"${canExport ? "" : " disabled"}>${wholeExportLabel}</button>
        <button class="primary" type="button" data-edition-export="collection">导出我的自建合集 JSON</button>
      </div>
      ${wsGuideHtml}
      ${needsReview ? '<p class="review-note">这份文稿有设定待更新。采用修订后的完整稿后即可导出本方向。</p>'
        : !hasEntry ? '<p class="info-line">当前方向还没有可导出的完整条目。</p>'
        : !workshop && dossier.exportContentError ? `<p class="info-line">${escape(dossier.exportContentError)}</p>` : ""}
      <label class="edition-collection"><input type="checkbox" data-edition-collection${included ? " checked" : ""}${included || canJoin ? "" : " disabled"}>
        将本方向纳入自建合集</label>
      <div class="edition-feedback" data-edition-feedback role="status" tabindex="-1"></div>
      ${needsReview ? "" : `<details class="edition-other-formats"><summary>其他导出格式</summary>
        <form data-edition-export-form class="export-actions"><label class="field">文件格式<select name="format">
          <option value="md">成稿 · Markdown</option><option value="txt">成稿 · TXT</option>
          <option value="json">独立世界书 · JSON</option>${hasScript ? '<option value="ejs">已审脚本 · EJS</option>' : ""}
        </select></label><button type="submit">生成并下载</button></form></details>`}
    </section>`;
  }

  const compareReasons = {
    unbound: "当前方向还没有绑定酒馆现装条目。",
    source_unavailable: "当前无法读取所绑定的酒馆现装条目。",
    ambiguous_source: "多个酒馆现装条目符合当前绑定，暂时无法确定对照原件。",
  };
  const compareFields = {
    uid: "条目 UID", comment: "条目名称", key: "触发词", keysecondary: "次要触发词", order: "插入顺序",
    position: "插入位置", depth: "插入深度", displayIndex: "显示排序", disable: "启用状态",
    constant: "常驻状态", selective: "触发条件", selectiveLogic: "次词逻辑", extensions: "扩展字段",
    extra: "附加字段", addMemo: "保留备注", probability: "触发概率", useProbability: "启用概率",
    excludeRecursion: "免被递归", preventRecursion: "禁递归带出", delayUntilRecursion: "仅递归触发",
    scanDepth: "扫描深度", caseSensitive: "区分大小写", matchWholeWords: "全词匹配",
    useGroupScoring: "分组权重", group: "互斥分组", groupOverride: "分组覆盖", groupWeight: "分组权重值",
    matchPersonaDescription: "扫描主控简介", matchCharacterDescription: "扫描角色卡简介",
    matchCharacterPersonality: "扫描角色卡性格", matchCharacterDepthPrompt: "扫描角色深度提示",
    matchScenario: "扫描场景设定", matchCreatorNotes: "扫描作者附注", characterFilter: "限定角色",
    role: "消息角色", sticky: "粘滞回合", cooldown: "冷却回合", delay: "延迟回合", vectorized: "向量检索",
  };
  const baselineInternalFields = new Set([
    "uid", "displayIndex", "matchPersonaDescription", "matchCharacterDescription",
    "matchCharacterPersonality", "matchCharacterDepthPrompt", "matchScenario",
    "matchCreatorNotes", "useGroupScoring", "extensions", "extra",
  ]);
  const installedLabel = diff => {
    const base = diff.baselineLabel || (diff.isReferenceBaseline ? "官方原件基线" : "酒馆现装");
    return `${base}${diff.sourceFile ? ` · ${diff.sourceFile}` : ""}`;
  };
  const editingLabel = diff => `本地编辑稿${diff.version ? ` · ${diff.version}` : ""}`;

  function editionTexts(diff, raw) {
    const panel = (label, text, fallback) => `<section class="edition-text">
      <h3>${escape(label)}</h3>${typeof text === "string" && text.length
        ? `<pre class="${raw ? "edition-code" : "edition-readable"}" tabindex="0"><code>${escape(text)}</code></pre>`
        : `<p class="quiet">${escape(fallback)}</p>`}</section>`;
    const installedFallback = diff.isReferenceBaseline
      ? "官方原件基线没有正文。"
      : (compareReasons[diff.reason] || "酒馆现装条目没有正文。");
    return `<div class="edition-texts">
      ${panel(installedLabel(diff), diff.installedContent, installedFallback)}
      ${panel(editingLabel(diff), diff.editingContent, "当前方向还没有正文。")}
    </div>`;
  }

  function renderDiff(diff) {
    const isRefBaseline = Boolean(diff.isReferenceBaseline);
    const heading = isRefBaseline ? "与官方原件基线对比" : "与酒馆现装对比";
    const baselineNote = isRefBaseline
      ? '<p class="edition-baseline-note" data-reference-baseline-note>官方世界书永只读，此处仅作对照基线；修改定稿后请导出独立世界书挂载酒馆，不会改动官方原书。</p>'
      : "";
    const rawFields = diff.changedFields || [];
    const fields = isRefBaseline ? rawFields.filter(key => !baselineInternalFields.has(key)) : rawFields;
    const lines = (diff.unifiedDiff || "").match(/[^\n]*\n|[^\n]+$/g) || [];
    const lineTone = line => line.startsWith("@@") || line.startsWith("+++ ") || line.startsWith("--- ") ? "meta"
      : line.startsWith("+") ? "added" : line.startsWith("-") ? "removed" : "";
    const changes = lines.map(line => `<span data-diff-tone="${lineTone(line)}">${escape(line)}</span>`).join("");
    const sameText = isRefBaseline ? "当前正文与官方原件基线一致。" : "两版正文一致。";
    return `<section class="detail-section edition-diff"><h2>${heading}</h2>
      ${baselineNote}
      ${diff.canCompare
        ? `${fields.length ? `<p class="info-line">变动的条目字段 ${fields.map(key => escape(Object.hasOwn(compareFields, key) ? compareFields[key] : key)).join("、")}</p>` : ""}
          ${changes ? `<pre class="edition-code edition-unified" aria-label="正文逐行差异" tabindex="0">${changes}</pre>` :
            `<p class="info-line">${diff.reason === "no_draft" ? "当前方向还没有正文。" : sameText}</p>`}`
        : `<p class="info-line">${escape(compareReasons[diff.reason] || "尚无可比较的酒馆现装条目。")}</p>`}
      ${typeof diff.installedContent === "string" || hasText(diff.editingContent)
        ? `<details class="edition-text-disclosure"><summary>查看两版完整正文</summary>${editionTexts(diff, false)}</details>` : ""}
    </section>`;
  }

  function renderRaw(diff) {
    return `<section class="detail-section edition-diff"><h2>原件源码</h2>${editionTexts(diff, true)}</section>`;
  }

  function renderRawFolded(diff, { open = false } = {}) {
    const sourceText = diff?.isReferenceBaseline ? "官方原件基线" : "酒馆原件";
    return `<details class="edition-raw-disclosure" data-edition-raw-disclosure${open ? " open" : ""}>
      <summary>原件源码（对照查看${sourceText}与当前稿完整代码）</summary>
      ${editionTexts(diff, true)}
    </details>`;
  }

  function cardSkill(skill) {
    const effects = skill.effects;
    return {
      ...skill, type: [skill.type, skill.slot].filter(Boolean).join(" · "), costText: skill.costText || skill.cost,
      description: skill.description || skill.desc,
      effects: Array.isArray(effects) ? effects : Object.entries(effects || {}).map(([name, value]) => ({
        name, text: typeof value === "object" && value !== null ? JSON.stringify(value) : String(value ?? ""),
      })),
    };
  }

  function lawCards(law) {
    const cards = [
      { name: law.passiveName, description: law.passiveVal, type: "被动" },
      { name: law.activeName, description: law.activeVal, type: "主动" },
    ].filter(card => card.name || card.description);
    if (!cards.length) return [{ name: law.name, description: law.desc }];
    return cards.map((card, index) => ({
      ...card, name: [law.name, card.name].filter(Boolean).join(" · "),
      description: [card.description, index === 0 ? law.desc : ""].filter(Boolean).join("\n"),
    }));
  }

  function renderCombatDesign() {
    // WO-64：例外与部分豁免已统一呈现在每张构筑卡与左栏多选筛选中，顶栏不再重复铺设横框
    return "";
  }

  const preflightCategoryLabels = {
    protocol: "战斗协议",
    combat: "战斗协议",
    ejs: "EJS 语法",
    mvu: "MVU 路径",
    topology: "事件拓扑",
    event: "事件结构",
    trigger: "触发词",
    consistency: "设定一致",
    conflict: "覆写冲突",
    directive: "扩展指令",
    variable: "变量引用",
    gate: "触发门控",
  };

  const combatSectionLabels = {
    panel: "面板",
    active: "主动技能",
    passive: "被动技能",
    equipment: "装备与持有",
    holdings: "持有",
    items: "持有",
    assets: "持有",
    ascension: "登神",
  };

  // 全量后端战斗协议与排雷规则码 -> 玩家可读中文规则名（杜绝裸英文 rule_id 漏出）
  const RULE_ID_LABELS = Object.freeze({
    "A-01-DIRECT-ATTR-MOD": "禁止直接增减五维属性",
    "A-02-SKILL-POWER": "技能威力超出品质上限",
    "A-02-SKILL-COST": "技能资源消耗超出区间",
    "A-02-GEAR-STAT": "装备数值超出品质区间",
    "A-02-ATTR-CHECK-CAP": "属性检定加值超限",
    "A-02-HIT-DODGE-CAP": "命中或闪避修正超限",
    "A-02-PEN-CAP": "穿透数值超限",
    "A-02-DR-CAP": "伤害减免数值超限",
    "A-02-DMG-PCT-CAP": "百分比增伤超限",
    "A-02-LIFESTEAL-CAP": "吸血比例超限",
    "A-03-AFFIX-CAP": "效果词条数量超限",
    "A-04-DAMAGE-CATEGORY": "缺少明确伤害类型",
    "A-ACTION-POWER": "动作技不可填写攻击威力",
    "A-DISTANCE-LAYER": "距离表述未对齐层级刻度",
    "A-DISTANCE-QUALITY-CAP": "射程或范围超出品质上限",
    "A-GEAR-STAT-RANGE": "装备数值超出区间",
    "A-HOLDING-QUALITY": "持有物缺少可识别品质",
    "A-HOLDING-TIER": "持有物层级不匹配",
    "A-MOVE-CAP": "位移距离超出品质上限",
    "A-QUALITY-NAME": "品质名称不在协议表中",
    "A-SKILL-POWER-FORMAT": "技能威力格式建议规范",
    "A-TIER-QUALITY-CAP": "品质超出当前生命层级上限",
    "A-UNIQUE-CRAFT": "唯一品质不可生产制作",
    "A-UNIQUE-ORIGIN": "唯一品质缺少来源依据",
    "A-UNIQUE-POWER-QUALITY": "唯一品质强度基准提醒",
    "B-01-MISSING-ACTION-TYPE": "缺少明确行动类型标注",
    "B-02-PASSIVE-PROC-UNBOUNDED": "被动触发缺少频次限制",
    "C-01-NO-SAVE-CHECK": "控制或负面效果缺少豁免检定",
    "C-02-DURATION-CAP": "状态持续回合超限",
    "C-02-UNBOUNDED-STACK": "叠加效果缺少层数上限",
    "C-03-DISPEL-LOCK": "不可驱散锁定风险",
    "CORE-AFFIX-DAMAGE-STACK": "多伤害词条叠乘提醒",
    "CORE-ASCENSION-COUNT": "登神能力数量超限",
    "CORE-ASCENSION-EXCLUSIVE": "登神路径互斥冲突",
    "CORE-ATTRIBUTE-BUDGET": "五维属性总预算超限",
    "CORE-HOLDING-QUANTITY": "持有物数量异常",
    "CORE-RESOURCE-FORMULA": "基础资源上限公式偏差",
    "D-01-SEALED-EXCEPTION": "封印背景层级例外",
    "D-01-TIER-MISMATCH": "层级与设定不匹配",
    "D-02-LAW-SCALE": "法则尺度超限",
    "D-02-TIMESTOP-ACTION": "时停或额外行动越界",
    "D-03-ABSOLUTE-WORDING": "存在无条件绝对化措辞",
    "D-ELEMENT-PASSIVE-COST": "要素应为常驻被动无需消耗",
    "D-LAW-ACTIVE-COST": "法则主动消耗超限",
    "D-POWER-ACTIVE-COST": "权能主动消耗超限",
    "E-01-LIFESTEAL-AOE": "范围吸血收益过高风险",
    "E-02-REFUND-PROC-SNOWBALL": "资源回复触发滚雪球风险",
    "EJS-01-MACRO-IN-SCRIPT": "脚本内误用酒馆宏占位符",
    "EVT-06-UNGATED-LARGE-EVENT": "大型事件缺少触发门槛",
    "EVT-07-RENDER-TIME-CHAT-WRITE": "渲染阶段写入聊天状态风险",
    "INIT-01-SKILLCOUNT-OVERWRITE": "初始化覆盖技能数量字段",
    "INIT-02-EMPTY-BAG-OVERWRITE": "初始化清空背包字段风险",
    "LLM-LOAD-01": "条目篇幅过大提示",
    "LOOP-01-SELF-FUELING": "资源自循环永动风险",
    "P3-GOOD-TRADEOFF": "代价换强度设计备注",
    "PRIV-01-AUTO-TRIGGER-CC": "无消耗自动触发控制风险",
    "PRIV-01-ZERO-COST-ACTIVE": "零消耗主动技能风险",
    "PROTOCOL-SOURCE-UNVERIFIED": "协议来源暂未核实",
    "SOFT-RANGE-TARGETS": "范围效果未写明是否波及友方",
    "SYNTAX-EJS-ERR": "EJS 模板语法错误",
  });

  // 匹配裸英文规则码（如 A-SKILL-POWER-FORMAT、C-01-NO-SAVE-CHECK、CORE_RULE_01 等），避开 HP/MP/SP/EJS/MVU/DLC 等常见缩写
  const RAW_RULE_CODE_RE = /\b(?:[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+|[A-Z]{2,}(?:_[A-Z0-9]+)+)\b/g;
  const EXACT_RULE_CODE_RE = /^(?:[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+|[A-Z]{2,}(?:_[A-Z0-9]+)+)$/;

  function friendlyRuleLabel(ruleId) {
    const code = String(ruleId || "").trim().toUpperCase();
    if (!code) return "";
    if (Object.hasOwn(RULE_ID_LABELS, code)) return RULE_ID_LABELS[code];
    if (/^A-/.test(code)) return "数值或品质规范提醒";
    if (/^B-/.test(code)) return "行动或触发机制提醒";
    if (/^C-/.test(code)) return "控制与状态约束提醒";
    if (/^D-/.test(code)) return "层级与高阶规则提醒";
    if (/^E-|^LOOP-|^PRIV-/.test(code)) return "战斗循环平衡提醒";
    if (/^CORE-/.test(code)) return "核心面板或构筑约束";
    if (/^EJS-|^SYNTAX-/.test(code)) return "脚本语法异常";
    if (/^EVT-/.test(code)) return "事件结构排雷提醒";
    if (/^INIT-/.test(code)) return "初始化写入冲突风险";
    if (/^SOFT-/.test(code)) return "表述清晰度建议";
    return "协议核查提醒";
  }

  function cleanRuleCodesInText(text) {
    const raw = String(text ?? "").trim();
    if (!raw) return "";
    return raw
      .replace(/[（(\[]\s*([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+|[A-Z]{2,}(?:_[A-Z0-9]+)+)\s*[）)\]]/g, (_, code) => {
        const label = friendlyRuleLabel(code);
        return label ? `（${label}）` : "";
      })
      .replace(RAW_RULE_CODE_RE, code => friendlyRuleLabel(code))
      .replace(/\s{2,}/g, " ")
      .trim();
  }

  function extractFindingCardName(item) {
    const direct = String(
      item?.cardName || item?.abilityName || item?.ability_name || item?.skillName || item?.name || "",
    ).trim();
    if (direct && !EXACT_RULE_CODE_RE.test(direct)) return direct;
    const rawTitle = String(item?.title || "").trim();
    if (rawTitle.includes("·")) {
      const head = rawTitle.split("·")[0].trim();
      if (head && !EXACT_RULE_CODE_RE.test(head)) return head;
    }
    return "";
  }

  function inferFindingSection(item) {
    const raw = String(item?.section || item?.slot || "").trim().toLowerCase();
    if (raw === "panel" || raw === "attributes" || raw === "resources" || raw === "stats") return "panel";
    if (raw === "active" || raw === "active_skill") return "active";
    if (raw === "passive" || raw === "passive_skill") return "passive";
    if (raw === "equipment" || raw === "gear" || raw === "item" || raw === "items" || raw === "assets") return "equipment";
    if (raw === "holdings") return "holdings";
    if (raw === "ascension" || raw === "divinity" || raw === "element" || raw === "power" || raw === "law") return "ascension";
    if (raw === "skill") {
      const text = `${item?.title || ""} ${item?.reason || ""} ${item?.ruleId || item?.rule_id || ""}`;
      return /被动|passive/i.test(text) ? "passive" : "active";
    }
    const code = String(item?.ruleId || item?.rule_id || item?.code || "").trim().toUpperCase();
    if (/^CORE-(?:ATTRIBUTE|RESOURCE)/.test(code)) return "panel";
    if (/^(?:A-GEAR-|A-HOLDING-|CORE-HOLDING-)/.test(code)) return "equipment";
    if (/^(?:CORE-ASCENSION-|D-(?:ELEMENT|LAW|POWER)-|D-02-LAW)/.test(code)) return "ascension";
    if (/^B-02-PASSIVE/.test(code)) return "passive";
    if (/^(?:A-02-SKILL|A-SKILL-|A-ACTION-|PRIV-01-ZERO-COST-ACTIVE|B-01-)/.test(code)) return "active";
    return "";
  }

  function formatFindingTitle(item, cardName) {
    const ruleId = String(item?.ruleId || item?.rule_id || item?.code || "").trim();
    const rawTitle = String(item?.title || "").trim();
    if (rawTitle) {
      // 将 "卡片名 · RULE-ID" 清洗为 "卡片名 · 中文规则名"，避免裸英文码漏出
      const parts = rawTitle.split(/\s*[·・]\s*/).map(part => {
        const trimmed = part.trim();
        if (!trimmed) return "";
        if (EXACT_RULE_CODE_RE.test(trimmed)) return friendlyRuleLabel(trimmed);
        return cleanRuleCodesInText(trimmed);
      }).filter(Boolean);
      const deduped = parts.filter((part, idx) => idx === 0 || part !== parts[idx - 1]);
      if (deduped.length) return deduped.join(" · ");
    }
    const ruleText = friendlyRuleLabel(ruleId);
    if (cardName && ruleText) return `${cardName} · ${ruleText}`;
    return cardName || ruleText || "协议核查提醒";
  }

  function friendlyPreflightCategory(rawCategory) {
    const key = String(rawCategory || "").trim();
    if (!key) return "";
    const lower = key.toLowerCase();
    return Object.hasOwn(preflightCategoryLabels, lower) ? preflightCategoryLabels[lower] : key;
  }

  function buildCombatHref({ dossierId, branchId, compliance, focusSection, focusCard } = {}) {
    const current = new URLSearchParams(location.search);
    const params = new URLSearchParams();
    const did = dossierId || current.get("dossier") || "";
    const bid = branchId || current.get("branch") || "";
    if (did) params.set("dossier", did);
    if (bid && bid !== "main") {
      params.set("branch", bid);
    } else if (current.has("branch") && current.get("branch")) {
      params.set("branch", current.get("branch"));
    }
    params.set("tab", "combat");
    if (compliance) params.set("compliance", compliance);
    if (focusSection) params.set("focusSection", focusSection);
    if (focusCard) params.set("focusCard", focusCard);
    return `/?${params.toString()}`;
  }

  function isOnCurrentCombatTab(dossierId, branchId) {
    const params = new URLSearchParams(location.search);
    if (params.get("view")) return false;
    if (params.get("tab") !== "combat") return false;
    const currentDossier = params.get("dossier") || "";
    const currentBranch = params.get("branch") || "main";
    const sameDossier = !dossierId || currentDossier === dossierId;
    const sameBranch = !branchId || currentBranch === branchId;
    return sameDossier && sameBranch;
  }

  function triggerBuildFocus(detail) {
    const payload = detail && typeof detail === "object" ? detail : {};
    if (typeof window.MingdingBuild?.locate === "function") {
      try {
        window.MingdingBuild.locate(payload);
      } catch {
        // 交由 focusItem / 自定义事件继续兜底
      }
    }
    if (typeof window.MingdingBuild?.focusItem === "function") {
      try {
        window.MingdingBuild.focusItem(payload);
      } catch {
        // 交由自定义事件监听器继续兜底处理
      }
    }
    window.dispatchEvent(new CustomEvent("mingding:build-focus", { detail: payload }));
  }

  function positionMoreMenu(toggle, panel) {
    if (!toggle || !panel) return "";
    const vw = Math.max(window.innerWidth || document.documentElement?.clientWidth || 0, 320);
    const margin = 12;
    const maxWidth = Math.max(160, vw - margin * 2);
    panel.style.removeProperty("--more-shift-x");
    panel.style.maxInlineSize = `${maxWidth}px`;
    const rect = toggle.getBoundingClientRect();
    const measured = panel.offsetWidth || panel.getBoundingClientRect().width || 220;
    const panelWidth = Math.min(Math.max(measured, 200), maxWidth);
    const fitsEnd = rect.right - panelWidth >= margin;
    const fitsStart = rect.left + panelWidth <= vw - margin;
    let align = "end";
    let shiftX = 0;
    if (fitsEnd) {
      align = "end";
    } else if (fitsStart) {
      align = "start";
    } else {
      align = (vw - rect.left) >= rect.right ? "start" : "end";
      const rawLeft = align === "start" ? rect.left : rect.right - panelWidth;
      const clampedLeft = Math.max(margin, Math.min(rawLeft, vw - margin - panelWidth));
      shiftX = Math.round(clampedLeft - rawLeft);
    }
    panel.dataset.align = align;
    if (shiftX) {
      panel.style.setProperty("--more-shift-x", `${shiftX}px`);
    } else {
      panel.style.removeProperty("--more-shift-x");
    }
    return align;
  }

  function bindMoreMenuPosition(root, options = {}) {
    const scope = root && typeof root.querySelectorAll === "function" ? root : document;
    const signal = options?.signal;
    if (signal?.aborted) return;
    const listenerOpts = signal ? { signal } : undefined;
    const toggles = [...scope.querySelectorAll("[data-edition-more-toggle]")];
    for (const toggle of toggles) {
      if (toggle.dataset.morePositionBound === "true") continue;
      const menu = toggle.closest(".edition-more-menu") || toggle.parentElement;
      const panel = menu?.querySelector("[data-edition-more-panel]");
      if (!panel) continue;
      toggle.dataset.morePositionBound = "true";

      let resizeBound = false;
      const onResize = () => {
        if (!panel.isConnected || panel.hidden || signal?.aborted) {
          detachResize();
          return;
        }
        positionMoreMenu(toggle, panel);
      };
      const attachResize = () => {
        if (resizeBound || signal?.aborted) return;
        resizeBound = true;
        window.addEventListener("resize", onResize, signal ? { passive: true, signal } : { passive: true });
      };
      const detachResize = () => {
        if (!resizeBound) return;
        resizeBound = false;
        window.removeEventListener("resize", onResize);
      };

      const alignNow = () => {
        if (!panel.isConnected || signal?.aborted) {
          cleanup();
          return;
        }
        if (!panel.hidden && toggle.isConnected) {
          positionMoreMenu(toggle, panel);
          attachResize();
        } else {
          detachResize();
        }
      };

      let observer = null;
      const cleanup = () => {
        detachResize();
        observer?.disconnect();
        observer = null;
      };

      // 捕获阶段先记录一次，微任务与 MutationObserver 双保险确保在打开瞬间完成定位
      toggle.addEventListener("click", () => {
        queueMicrotask(alignNow);
      }, signal ? { capture: true, signal } : true);

      if (typeof MutationObserver === "function") {
        observer = new MutationObserver(() => {
          if (!panel.isConnected) {
            cleanup();
            return;
          }
          alignNow();
        });
        observer.observe(panel, { attributes: true, attributeFilter: ["hidden"] });
      }
      if (signal) signal.addEventListener("abort", cleanup, { once: true });
    }
  }

  function normalizeFindingLevel(item) {
    const lvl = String(item?.level || "").toLowerCase();
    if (lvl === "red" || lvl === "yellow" || lvl === "green") return lvl;
    const sev = String(item?.severity || "").toLowerCase();
    if (sev === "error" || sev === "critical") return "red";
    if (sev === "warning" || sev === "warn") return "yellow";
    return "yellow";
  }

  function isCombatProtocolFinding(item) {
    const cat = String(item?.category || item?.kind || "").trim().toLowerCase();
    return cat === "protocol" || cat === "combat";
  }

  function findingFingerprint(item) {
    return [
      String(item?.rule_id || item?.ruleId || "").trim().toLowerCase(),
      String(item?.section || "").trim().toLowerCase(),
      String(item?.cardName || item?.name || "").trim().toLowerCase(),
      String(item?.title || item?.reason || item?.detail || item?.message || "").trim().toLowerCase(),
    ].join("||");
  }

  function summarizeHealth(dossier, context = {}) {
    const comp = context?.completeness || dossier?.completeness || {};
    const dossierId = String(context?.dossierId || dossier?.dossier_id || "");
    const branchId = String(context?.branchId || dossier?.branchId || "main");
    const isEvent = Boolean(context?.isEvent || dossier?.kind === "event" || dossier?.event_graph);
    const protoObj = comp?.activeProtocol || context?.activeProtocol || null;
    const protocolLabel = protoObj?.display_name
      || (protoObj?.mode === "candlc" ? "更复杂与全面的战斗协议" : protoObj ? "官方战斗协议" : "");

    const combat = comp?.combat || null;
    const combatRed = Number(combat?.redCount) || 0;
    const combatYellow = Number(combat?.yellowCount) || 0;
    const combatHighlights = Array.isArray(combat?.highlights) ? combat.highlights.filter(x => x && typeof x === "object") : [];
    const hasCombatContent = Boolean(
      combat && (combat.ready || combat.hasPanel || combat.hasSkills || combatRed > 0 || combatYellow > 0 || combatHighlights.length > 0),
    );

    const pf = context?.preflight || comp?.preflight || dossier?.preflight || null;
    const rawFindings = Array.isArray(pf?.findings) ? pf.findings.filter(item => item && typeof item === "object") : [];

    const enrichFinding = (item, fallbackCategory = "") => {
      const level = normalizeFindingLevel(item);
      const cardName = extractFindingCardName(item);
      const section = inferFindingSection(item);
      const ruleId = String(item?.ruleId || item?.rule_id || item?.code || "").trim();
      const displayTitle = formatFindingTitle(item, cardName);
      const displayReason = cleanRuleCodesInText(item?.reason || item?.detail || item?.message || "");
      const displayHint = cleanRuleCodesInText(item?.hint || item?.suggestion || "");
      return {
        ...item,
        category: item?.category || fallbackCategory,
        level,
        compliance: level,
        ruleId,
        section,
        cardName,
        displayTitle,
        displayReason,
        displayHint,
      };
    };

    // 去重并把战斗协议审阅与幕后硬排雷清晰拆成两段，不再计入人设 9 项伪扫描
    const combatFindings = [];
    const combatSeen = new Set();
    const pushCombatFinding = item => {
      const fp = findingFingerprint(item);
      if (combatSeen.has(fp)) return;
      combatSeen.add(fp);
      combatFindings.push(enrichFinding(item, "protocol"));
    };
    for (const item of combatHighlights) pushCombatFinding(item);

    const preflightFindings = [];
    const pfSeen = new Set();
    for (const item of rawFindings) {
      if (isCombatProtocolFinding(item)) {
        pushCombatFinding(item);
        continue;
      }
      const fp = findingFingerprint(item);
      if (pfSeen.has(fp)) continue;
      pfSeen.add(fp);
      preflightFindings.push(enrichFinding(item));
    }

    const combatFindingRed = combatFindings.filter(f => f.level === "red").length;
    const combatFindingYellow = combatFindings.filter(f => f.level === "yellow").length;
    const resolvedCombatRed = Math.max(combatRed, combatFindingRed);
    const resolvedCombatYellow = Math.max(combatYellow, combatFindingYellow);

    const pfNonCombatRed = preflightFindings.filter(f => f.level === "red").length;
    const pfNonCombatYellow = preflightFindings.filter(f => f.level === "yellow").length;
    const pfExtraCount = Math.max(
      preflightFindings.length,
      (Number(pf?.consistencyCount) || 0) + (Number(pf?.conflictCount) || 0)
        + (Number(pf?.ejsErrorCount) || 0) + (Number(pf?.mvuCount) || 0) + (Number(pf?.topologyCount) || 0),
    );
    const pfUnlistedYellow = Math.max(0, pfExtraCount - preflightFindings.length);

    const redTotal = resolvedCombatRed + pfNonCombatRed;
    const yellowTotal = resolvedCombatYellow + pfNonCombatYellow + pfUnlistedYellow;
    const totalIssues = redTotal + yellowTotal;
    const hasIssues = totalIssues > 0;
    const tone = !hasIssues ? "green" : redTotal > 0 ? "red" : "yellow";

    let label = "";
    if (hasIssues) {
      if (redTotal > 0) {
        label = yellowTotal > 0 ? `体检 · ${redTotal} 越界 · ${yellowTotal} 提醒` : `体检 · ${redTotal} 越界`;
      } else {
        label = `体检 · ${yellowTotal} 项提醒`;
      }
    }

    const checkedAt = pf?.checkedAt ? (() => {
      const dt = new Date(pf.checkedAt);
      return Number.isFinite(dt.getTime())
        ? new Intl.DateTimeFormat("zh-CN", { dateStyle: "short", timeStyle: "short" }).format(dt)
        : "";
    })() : "";

    return {
      dossierId,
      branchId,
      isEvent,
      protocolLabel,
      checkedAt,
      hasIssues,
      hidden: !hasIssues,
      tone,
      label,
      counts: { red: redTotal, yellow: yellowTotal, missing: 0, total: totalIssues },
      sections: {
        combat: {
          ready: Boolean(combat?.ready),
          hasContent: hasCombatContent,
          redCount: resolvedCombatRed,
          yellowCount: resolvedCombatYellow,
          findings: combatFindings,
          hasIssues: resolvedCombatRed > 0 || resolvedCombatYellow > 0,
        },
        preflight: {
          checkedAt,
          findings: preflightFindings,
          unlistedCount: pfUnlistedYellow,
          hasIssues: pfNonCombatRed > 0 || pfNonCombatYellow > 0 || pfUnlistedYellow > 0,
        },
      },
    };
  }

  function renderHealthPill(dossier, context = {}) {
    const summary = summarizeHealth(dossier, context);
    if (!summary.hasIssues) return "";
    const parts = [];
    if (summary.sections.combat.hasIssues) {
      const c = summary.sections.combat;
      parts.push(`战斗协议审阅 ${c.redCount ? `${c.redCount} 越界` : ""}${c.redCount && c.yellowCount ? " / " : ""}${c.yellowCount ? `${c.yellowCount} 提醒` : ""}`);
    }
    if (summary.sections.preflight.hasIssues) {
      const count = summary.sections.preflight.findings.length + summary.sections.preflight.unlistedCount;
      parts.push(`幕后硬排雷 ${count} 项`);
    }
    const title = parts.length ? `${parts.join(" · ")}（点击展开体检抽屉）` : "点击展开体检抽屉";
    return `<button type="button" class="edition-health-pill" data-edition-health-pill data-tone="${escape(summary.tone)}" data-issue-count="${summary.counts.total}" title="${escape(title)}">
      <i class="edition-health-dot" aria-hidden="true"></i>
      <span>${escape(summary.label)}</span>
    </button>`;
  }

  function locateHealthIssue(detail, options = {}) {
    if (typeof options?.onLocate === "function") {
      options.onLocate(detail);
      return;
    }
    const { tab = "combat", dossierId = "", branchId = "main", section = "", cardName = "", compliance = "", issue = null } = detail || {};
    if (tab === "combat") {
      if (isOnCurrentCombatTab(dossierId, branchId)) {
        const payload = {};
        if (compliance) {
          payload.compliance = compliance;
          payload.complianceFilter = compliance;
        }
        if (section) payload.section = section;
        if (cardName) payload.cardName = cardName;
        if (issue) payload.issue = issue;
        triggerBuildFocus(payload);
        document.querySelector("[data-edition-build-slot]")?.scrollIntoView({ behavior: "smooth", block: "start" });
        return;
      }
      location.assign(buildCombatHref({ dossierId, branchId, compliance, focusSection: section, focusCard: cardName }));
      return;
    }
    const params = new URLSearchParams(location.search);
    if (dossierId) params.set("dossier", dossierId);
    if (branchId && branchId !== "main") params.set("branch", branchId);
    params.set("tab", tab);
    location.assign(`/?${params.toString()}`);
  }

  function renderHealthFindingRow(item, summary, defaultTab, findingIndex) {
    const level = normalizeFindingLevel(item);
    const categoryLabel = friendlyPreflightCategory(item?.category || item?.kind || "");
    const section = item?.section || inferFindingSection(item);
    const sectionLabel = Object.hasOwn(combatSectionLabels, section) ? combatSectionLabels[section] : "";
    const cardName = item?.cardName || extractFindingCardName(item);
    const title = item?.displayTitle || formatFindingTitle(item, cardName);
    const reason = item?.displayReason ?? cleanRuleCodesInText(item?.reason || item?.detail || item?.message || "");
    const hint = item?.displayHint ?? cleanRuleCodesInText(item?.hint || item?.suggestion || "");
    const rawCat = String(item?.category || item?.kind || "").toLowerCase();
    const targetTab = defaultTab === "combat"
      ? "combat"
      : (rawCat === "ejs" || rawCat === "mvu" || rawCat === "variable" || rawCat === "trigger")
        ? "raw"
        : (rawCat === "topology" || rawCat === "event" || rawCat === "gate")
          ? "graph"
          : (section || cardName) ? "combat" : "persona";
    const locateText = targetTab === "combat" ? "定位到该条"
      : targetTab === "raw" ? "查看原始条目"
      : targetTab === "graph" ? "查看流程图"
      : "查看设定";
    return `<li class="edition-preflight-item" data-tone="${escape(level)}">
      <div class="edition-preflight-item-head">
        <div class="edition-preflight-item-meta">
          ${categoryLabel ? `<span class="edition-preflight-cat">${escape(categoryLabel)}</span>` : ""}
          ${sectionLabel ? `<span class="edition-preflight-sec">${escape(sectionLabel)}</span>` : ""}
          ${title ? `<strong>${escape(title)}</strong>` : ""}
        </div>
        <button type="button" class="edition-preflight-locate" data-health-locate data-finding-index="${findingIndex}" data-locate-tab="${escape(targetTab)}" data-compliance="${escape(level)}" data-dossier-id="${escape(summary.dossierId)}" data-branch-id="${escape(summary.branchId)}" data-focus-section="${escape(section)}" data-focus-card="${escape(cardName)}">${locateText} <span aria-hidden="true">›</span></button>
      </div>
      ${reason ? `<p>${escape(reason)}</p>` : ""}
      ${hint ? `<small>建议：${escape(hint)}</small>` : ""}
    </li>`;
  }

  function openHealthDrawer(dossier, context = {}, options = {}) {
    const summary = summarizeHealth(dossier, context);
    const { combat, preflight } = summary.sections;
    const indexedFindings = [];
    const registerFinding = item => {
      const idx = indexedFindings.length;
      indexedFindings.push(item);
      return idx;
    };

    const combatBody = combat.findings.length
      ? `<ul class="edition-preflight-list">${combat.findings.map(item => renderHealthFindingRow(item, summary, "combat", registerFinding(item))).join("")}</ul>`
      : combat.hasIssues
        ? `<div class="edition-preflight-fallback">
            <p class="quiet">检测到 ${combat.redCount ? `${combat.redCount} 项越界` : ""}${combat.redCount && combat.yellowCount ? "、" : ""}${combat.yellowCount ? `${combat.yellowCount} 项提醒` : ""}，点击直达战斗构筑核查亮灯卡片。</p>
            <button type="button" class="edition-preflight-locate" data-health-locate data-locate-tab="combat" data-compliance="issues" data-dossier-id="${escape(summary.dossierId)}" data-branch-id="${escape(summary.branchId)}">定位到战斗构筑 <span aria-hidden="true">›</span></button>
          </div>`
        : `<p class="quiet">${combat.hasContent ? "当前战斗构筑符合生效协议，未发现越界或提醒。" : "当前尚未起草战斗构筑。"}</p>`;

    const preflightBody = preflight.findings.length
      ? `<ul class="edition-preflight-list">${preflight.findings.map(item => renderHealthFindingRow(item, summary, "preflight", registerFinding(item))).join("")}</ul>`
      : preflight.unlistedCount > 0
        ? `<div class="edition-preflight-fallback">
            <p class="quiet">幕后硬排雷检测到 ${preflight.unlistedCount} 项一致性或冲突提醒，可前往原始条目核对。</p>
            <button type="button" class="edition-preflight-locate" data-health-locate data-locate-tab="raw" data-dossier-id="${escape(summary.dossierId)}" data-branch-id="${escape(summary.branchId)}">查看原始条目 <span aria-hidden="true">›</span></button>
          </div>`
        : `<p class="quiet">已通过 EJS 语法、MVU 路径、设定一致性与事件拓扑排雷，无异常。</p>`;

    const hasMeta = Boolean(summary.protocolLabel || summary.checkedAt);
    const bodyHtml = `
      <div class="edition-health-sections" data-health-drawer-body>
        ${hasMeta ? `<div class="edition-health-meta">
          ${summary.protocolLabel ? `<span>生效协议：${escape(summary.protocolLabel)}</span>` : ""}
          ${summary.checkedAt ? `<span>最近体检：${escape(summary.checkedAt)}</span>` : ""}
        </div>` : ""}

        <section class="edition-health-group" data-health-group="combat">
          <header class="edition-health-group-head">
            <h3>战斗协议审阅 <small>${combat.hasIssues ? `${combat.redCount ? `${combat.redCount} 越界` : ""}${combat.redCount && combat.yellowCount ? " · " : ""}${combat.yellowCount ? `${combat.yellowCount} 提醒` : ""}` : "已通过"}</small></h3>
            ${combat.hasIssues ? `<button type="button" class="edition-preflight-locate" data-health-locate data-locate-tab="combat" data-compliance="issues" data-dossier-id="${escape(summary.dossierId)}" data-branch-id="${escape(summary.branchId)}">筛选待关注卡片 <span aria-hidden="true">›</span></button>` : ""}
          </header>
          ${combatBody}
        </section>

        <section class="edition-health-group" data-health-group="preflight">
          <header class="edition-health-group-head">
            <h3>幕后硬排雷 <small>EJS / MVU / 一致性 / 事件拓扑</small></h3>
          </header>
          ${preflightBody}
        </section>
      </div>`;

    const title = dossier?.name ? `体检汇总 · ${dossier.name}` : "体检汇总";
    const dialog = createGlassModal(title, bodyHtml, { className: "edition-health-drawer", signal: options?.signal });
    dialog.addEventListener("click", event => {
      const btn = event.target.closest("[data-health-locate]");
      if (!btn) return;
      dialog.close();
      const rawIdx = btn.dataset.findingIndex;
      const issue = rawIdx != null && rawIdx !== "" ? (indexedFindings[Number(rawIdx)] || null) : null;
      const section = btn.dataset.focusSection || issue?.section || "";
      const cardName = btn.dataset.focusCard || issue?.cardName || "";
      const compliance = btn.dataset.compliance || issue?.compliance || issue?.level || "";
      locateHealthIssue({
        tab: btn.dataset.locateTab || "combat",
        section,
        cardName,
        compliance,
        issue,
        dossierId: btn.dataset.dossierId || summary.dossierId,
        branchId: btn.dataset.branchId || summary.branchId,
      }, options);
    });
    return dialog;
  }

  function buildHealthPill(dossier, context = {}, options = {}) {
    const summary = summarizeHealth(dossier, context);
    if (!summary.hasIssues && !options?.returnHiddenNode) return null;
    const doc = options?.document || document;
    const button = doc.createElement("button");
    button.type = "button";
    button.className = "edition-health-pill";
    button.dataset.editionHealthPill = "";
    button.dataset.tone = summary.tone;
    button.dataset.issueCount = String(summary.counts.total);
    if (!summary.hasIssues) {
      button.hidden = true;
      return button;
    }
    button.title = "点击查看战斗协议审阅与幕后硬排雷体检明细";
    button.innerHTML = `<i class="edition-health-dot" aria-hidden="true"></i><span>${escape(summary.label)}</span>`;
    const listenerOpts = options?.signal ? { signal: options.signal } : undefined;
    button.addEventListener("click", () => openHealthDrawer(dossier, context, options), listenerOpts);
    return button;
  }

  // 撤除原霸屏的独立顶部完整度横栏，保留空返回以兼容既有调用方
  function renderCompletenessBar() {
    return "";
  }

  function bindCompletenessBar(root, options = {}) {
    bindMoreMenuPosition(root, options);
    const pill = root?.querySelector?.("[data-edition-health-pill]");
    if (pill && pill.dataset.healthPillBound !== "true" && options?.dossier) {
      pill.dataset.healthPillBound = "true";
      const listenerOpts = options?.signal ? { signal: options.signal } : undefined;
      pill.addEventListener("click", () => openHealthDrawer(options.dossier, options.context || {}, options), listenerOpts);
    }
  }

  function renderRawTab(dossier) {
    const rawPreview = hasText(dossier?.rawEntryPreview)
      ? dossier.rawEntryPreview
      : hasText(dossier?.exportContent)
        ? dossier.exportContent
        : (dossier?.formal_markdown || "");
    const synthesized = !hasText(dossier?.formal_markdown) && hasText(dossier?.rawEntryPreview);
    const hasContent = hasText(rawPreview);
    return `<section class="detail-section edition-raw-panel" aria-label="原始条目源码">
      <header class="edition-raw-head">
        <div>
          <h2>原始条目</h2>
          ${synthesized ? '<p class="edition-raw-note">由构筑草稿实时生成的条目骨架；在聊天中补写完整设定后会自动合入正式条目。</p>' : '<p class="quiet">当前版本的完整酒馆世界书条目源码（EJS / YAML），可直接复制使用。</p>'}
        </div>
        <div class="edition-raw-actions">
          <button type="button" class="studio-action" data-raw-copy${hasContent ? "" : " disabled"}>${StudioIcons.icon("copy", 15)}复制原始条目</button>
        </div>
      </header>
      <p class="edition-feedback" data-raw-feedback role="status" aria-live="polite"></p>
      ${hasContent
        ? `<pre class="edition-code edition-raw-code" tabindex="0"><code>${escape(rawPreview)}</code></pre>`
        : '<p class="empty">当前版本还没有可预览的原始条目内容。和助手聊好设定或起草构筑后，这里会实时呈现完整条目源码。</p>'}
    </section>`;
  }

  function bindRawTab(root, dossier, request, options = {}) {
    const copyBtn = root.querySelector("[data-raw-copy]");
    const feedback = root.querySelector("[data-raw-feedback]");
    const listenerOpts = options?.signal ? { signal: options.signal } : undefined;
    const text = hasText(dossier?.rawEntryPreview)
      ? dossier.rawEntryPreview
      : hasText(dossier?.exportContent)
        ? dossier.exportContent
        : (dossier?.formal_markdown || "");
    if (copyBtn && hasText(text)) {
      copyBtn.addEventListener("click", async () => {
        copyBtn.disabled = true;
        try {
          await copyEntryBody(root.ownerDocument, text);
          if (feedback) {
            feedback.textContent = "已复制当前原始条目源码，可直接粘贴到酒馆世界书。";
            feedback.dataset.tone = "success";
          }
        } catch (error) {
          if (feedback) {
            feedback.textContent = error.message || "未能写入剪贴板，请手动选中复制。";
            feedback.dataset.tone = "error";
          }
        } finally {
          copyBtn.disabled = false;
        }
      }, listenerOpts);
    }
  }

  function renderCombat(dossier, buildPage = null) {
    const count = Number(dossier?.battleReportCount) || 0;
    const reportLink = count
      ? `<p class="edition-battles"><button type="button" class="studio-action" data-edition-open-battles data-dossier-id="${escape(dossier.dossier_id || "")}" data-branch-id="${escape(dossier.branchId || "main")}" data-battle-count="${count}">${StudioIcons.icon("battle", 15)}查看此方向战报（${escape(count)}）</button></p>`
      : "";
    const plans = records(buildPage?.value?.plans);
    const emptyText = escape(buildPage?.emptyMessage || "当前方向还没有起草战斗面板、技能、持有或登神机制。");
    const draftPrompt = `请打开角色「${dossier.name}」的本地编辑稿（档案编号 ${dossier.dossier_id}），帮我一起构思并起草战斗面板与技能构筑，商定后保存回同一份稿件。`;
    return `<section class="detail-section edition-combat">
      ${renderCombatDesign(dossier)}
      ${plans.length
        ? '<div class="edition-combat-workbench" data-edition-build-slot></div>'
        : `<div class="edition-empty"><h2>战斗构筑尚未起草</h2><p>${emptyText}</p><div class="edition-combat-empty-actions">${StudioPrompt.button("让助手起草战斗构筑", draftPrompt)}</div></div>`}
      ${reportLink}</section>`;
  }

  function normalizeBattleList(payload) {
    if (!payload) return [];
    if (Array.isArray(payload)) return payload.filter(item => item && typeof item === "object");
    if (Array.isArray(payload.reports)) return payload.reports.filter(item => item && typeof item === "object");
    if (Array.isArray(payload.items)) return payload.items.filter(item => item && typeof item === "object");
    if (payload.report && typeof payload.report === "object") return [payload.report];
    return [];
  }

  function formatBattleReportTitle(item, index = 0) {
    return item?.title || item?.label || item?.name || item?.comparison?.question || `战报 #${index + 1}`;
  }

  function formatBattleReportMeta(item) {
    const parts = [];
    if (item?.savedAt || item?.createdAt || item?.updatedAt) {
      const dt = new Date(item.savedAt || item.createdAt || item.updatedAt);
      if (Number.isFinite(dt.getTime())) {
        parts.push(new Intl.DateTimeFormat("zh-CN", { dateStyle: "short", timeStyle: "short" }).format(dt));
      }
    }
    const rounds = Array.isArray(item?.rounds) ? item.rounds.length : Number(item?.roundCount || 0);
    if (rounds) parts.push(`${rounds} 回合`);
    const total = Number(item?.simulation?.totalBattles || item?.totalBattles || 0);
    if (total) parts.push(`${total.toLocaleString("zh-CN")} 场模拟`);
    return parts.join(" · ");
  }

  async function mountBattleSheetBody(bodyEl, item, dossier, request, signal) {
    bodyEl.innerHTML = '<p class="quiet" role="status">正在载入战报详情…</p>';
    const dossierId = dossier?.dossier_id || "";
    const branchId = dossier?.branchId || "main";
    const reportId = item?.reportId || item?.report_id || item?.id || "";
    let fullPayload = item;
    if (typeof request === "function" && reportId && !item?.rounds && !item?.report) {
      fullPayload = await request("battles", {
        params: { dossierId, branchId, reportId },
        ...(signal ? { signal } : {}),
      });
    }
    if (!bodyEl.isConnected || signal?.aborted) return;
    const report = fullPayload?.report || fullPayload;
    const portraits = fullPayload?.portraits || item?.portraits || {};
    const skillGlossary = fullPayload?.skillGlossary || report?.skillGlossary || [];
    if (typeof window.MingdingBattle?.render === "function") {
      bodyEl.innerHTML = window.MingdingBattle.render(report, {
        portraits,
        skillGlossary,
        showTitle: false,
        externalTabs: false,
      });
    } else if (typeof window.MingdingBattle?.renderSheetReplay === "function") {
      bodyEl.innerHTML = window.MingdingBattle.renderSheetReplay(report, {
        portraits,
        skillGlossary,
        externalTabs: false,
      });
    } else {
      bodyEl.innerHTML = `<section class="detail-section"><h3>${escape(formatBattleReportTitle(report))}</h3><p class="quiet">战报渲染器尚未就绪。</p></section>`;
    }
  }

  async function presentSingleBattleReport(reportItem, allReports, dossier, request, options = {}) {
    if (typeof options?.onOpenBattleReport === "function") {
      await options.onOpenBattleReport(reportItem, allReports);
      return;
    }
    const title = formatBattleReportTitle(reportItem);
    const reportId = reportItem?.reportId || reportItem?.report_id || reportItem?.id || "";
    if (typeof window.CodexSheet?.push === "function") {
      window.CodexSheet.push({
        kind: "battle",
        title,
        subtitle: dossier?.name ? `${dossier.name} · 关联战报` : "关联战报",
        dossierId: dossier?.dossier_id || "",
        branchId: dossier?.branchId || "main",
        reportId,
        report: reportItem,
        render: async (bodyEl, sheetCtx = {}) => {
          await mountBattleSheetBody(bodyEl, reportItem, dossier, request, sheetCtx.signal || options?.signal);
        },
      });
      return;
    }
    const dialog = createGlassModal(title, '<p class="quiet" role="status">正在载入战报详情…</p>', {
      className: "edition-battle-sheet-dialog",
      signal: options?.signal,
    });
    const body = dialog.querySelector(".edition-modal-body");
    try {
      await mountBattleSheetBody(body, reportItem, dossier, request, options?.signal);
    } catch (error) {
      if (dialog.isConnected) {
        body.innerHTML = `<p class="error" role="alert">${escape(error?.message || "暂时无法读取该份战报。")}</p>`;
      }
    }
  }

  async function openDossierBattles(dossier, request, options = {}) {
    const dossierId = dossier?.dossier_id || "";
    const branchId = dossier?.branchId || "main";
    let reports = normalizeBattleList(options?.reports || dossier?.battleReports);
    if (!reports.length && typeof request === "function") {
      const payload = await request("battles", {
        params: { dossierId, branchId },
        ...(options?.signal ? { signal: options.signal } : {}),
      });
      reports = normalizeBattleList(payload);
    }
    if (!reports.length) {
      createGlassModal("关联战报", '<p class="quiet">当前方向暂未收录可展示的战报记录。</p>', {
        className: "edition-battle-picker-dialog",
        signal: options?.signal,
      });
      return;
    }
    if (reports.length === 1) {
      await presentSingleBattleReport(reports[0], reports, dossier, request, options);
      return;
    }
    const rowsHtml = reports.map((item, index) => {
      const meta = formatBattleReportMeta(item);
      return `<button type="button" class="edition-battle-pick-row" data-pick-battle-index="${index}">
        <span class="edition-battle-pick-main">
          <strong>${escape(formatBattleReportTitle(item, index))}</strong>
          ${meta ? `<small>${escape(meta)}</small>` : ""}
        </span>
        <span class="edition-battle-pick-arrow" aria-hidden="true">›</span>
      </button>`;
    }).join("");
    const dialog = createGlassModal(
      `${dossier?.name ? `${dossier.name} · ` : ""}选择关联战报（${reports.length} 份）`,
      `<p class="quiet">选择任意一份战报在当前典籍小窗内原地打开，支持随时返回上一张。</p>
       <div class="edition-battle-pick-list" data-battle-pick-list>${rowsHtml}</div>`,
      { className: "edition-battle-picker-dialog", signal: options?.signal },
    );
    dialog.addEventListener("click", async event => {
      const btn = event.target.closest("[data-pick-battle-index]");
      if (!btn) return;
      const picked = reports[Number(btn.dataset.pickBattleIndex)];
      if (!picked) return;
      dialog.close();
      await presentSingleBattleReport(picked, reports, dossier, request, options);
    });
  }

  function bindCombat(root, dossier, request, options = {}) {
    const scope = root && typeof root.querySelectorAll === "function" ? root : document;
    const listenerOpts = options?.signal ? { signal: options.signal } : undefined;
    for (const btn of scope.querySelectorAll("[data-edition-open-battles]")) {
      if (btn.dataset.battlesBound === "true") continue;
      btn.dataset.battlesBound = "true";
      btn.addEventListener("click", async () => {
        if (btn.disabled) return;
        btn.disabled = true;
        try {
          await openDossierBattles(dossier, request, options);
        } catch (error) {
          createGlassModal("战报载入失败", `<p class="error" role="alert">${escape(error?.message || "暂时无法读取战报列表，请稍后重试。")}</p>`, {
            className: "edition-battle-picker-dialog",
            signal: options?.signal,
          });
        } finally {
          if (btn.isConnected) btn.disabled = false;
        }
      }, listenerOpts);
    }
  }

  function renderBuildHighlights(buildPage) {
    const diff = buildPage?.diff || buildPage?.diffs?.[0];
    const rows = records(diff?.rows).filter(row => row.status && row.status !== "unchanged");
    if (!rows.length) return "";
    const groups = [
      ["技能", rows.filter(row => ["active", "passive"].includes(row.section))],
      ["装备与持有", rows.filter(row => ["equipment", "items", "assets"].includes(row.section))],
      ["登神长阶", rows.filter(row => row.section === "ascension")],
      ["面板与风格", rows.filter(row => ["panel", "style", "statuses"].includes(row.section))],
    ].filter(([, items]) => items.length);
    if (!groups.length) return "";
    const statusMap = { added: "新增", removed: "移除", changed: "调整" };
    return `<section class="detail-section edition-build-highlights">
      <h2>构筑变更亮点</h2>
      <div class="edition-build-highlight-groups">${groups.map(([label, items]) => {
        const added = items.filter(r => r.status === "added");
        const changed = items.filter(r => r.status === "changed");
        const removed = items.filter(r => r.status === "removed");
        const summaryBits = [
          added.length ? `+${added.length} 新增` : "",
          changed.length ? `~${changed.length} 调整` : "",
          removed.length ? `−${removed.length} 移除` : "",
        ].filter(Boolean).join(" · ");
        return `<div class="edition-highlight-card">
          <h3>${escape(label)} <small>${escape(summaryBits)}</small></h3>
          <ul>${items.slice(0, 8).map(row => `<li><span data-diff-status="${escape(row.status)}">${escape(statusMap[row.status] || row.status)}</span> ${escape(row.name || row.section)}</li>`).join("")}
          ${items.length > 8 ? `<li class="quiet">其余 ${items.length - 8} 项变动请前往「战斗构筑」查看。</li>` : ""}</ul>
        </div>`;
      }).join("")}</div>
    </section>`;
  }

  const volatileOperations = new Map();
  const volatileNotices = new Map();

  function getStored(storage, key, fallback) {
    try {
      return JSON.parse(window[storage].getItem(key)) ?? fallback.get(key);
    } catch {
      return fallback.get(key);
    }
  }

  function setStored(storage, key, value, fallback) {
    try {
      if (value === undefined) window[storage].removeItem(key);
      else window[storage].setItem(key, JSON.stringify(value));
      fallback.delete(key);
    } catch {
      // The in-page ID still covers retries when browser storage is unavailable.
      if (value === undefined) fallback.delete(key);
      else fallback.set(key, value);
    }
  }

  function createFeedback(root, restoreButton) {
    const existing = root.querySelector("[data-edition-feedback]");
    if (existing) return existing;
    const feedback = root.ownerDocument.createElement("div");
    feedback.className = "edition-feedback";
    feedback.dataset.editionFeedback = "";
    feedback.setAttribute("role", "status");
    feedback.tabIndex = -1;
    if (restoreButton) restoreButton.insertAdjacentElement("afterend", feedback);
    else (root.querySelector(".detail-section") || root).prepend(feedback);
    return feedback;
  }

  async function copyEntryBody(doc, content) {
    try {
      const clipboard = doc.defaultView.navigator.clipboard;
      if (clipboard?.writeText) {
        await clipboard.writeText(content);
        return;
      }
    } catch {
      // Embedded browsers may deny Clipboard API access but allow a native copy command.
    }

    const field = doc.createElement("textarea");
    field.className = "edition-clipboard-field";
    field.value = content;
    field.readOnly = true;
    field.tabIndex = -1;
    const focused = doc.activeElement;
    const selection = doc.getSelection();
    const ranges = Array.from({ length: selection?.rangeCount || 0 }, (_, index) => selection.getRangeAt(index));
    doc.body.append(field);
    let copied;
    try {
      field.focus({ preventScroll: true });
      field.select();
      copied = doc.execCommand?.("copy");
    } catch {
      copied = false;
    } finally {
      field.remove();
      focused?.focus({ preventScroll: true });
      selection?.removeAllRanges();
      for (const range of ranges) selection.addRange(range);
    }
    if (!copied) throw new Error("未能写入剪贴板，请重试。");
  }

  function bind(root, dossier, request, options = {}) {
    window.StudioControls?.enhanceSelects(root);
    bindCombat(root, dossier, request, options);
    const signal = options?.signal;
    const listenerOpts = signal ? { signal } : undefined;
    const exports = [...root.querySelectorAll("[data-edition-export]")];
    const copy = root.querySelector("[data-edition-copy]");
    const form = root.querySelector("[data-edition-export-form]");
    const checkbox = root.querySelector("[data-edition-collection]");
    const restores = [...root.querySelectorAll("[data-restore-version]")];
    const context = dossier ? { dossierId: dossier.dossier_id, branchId: dossier.branchId || "main" } : {};
    const operationScope = `mingding.edition:${context.dossierId}:${context.branchId}`;
    const noticeKey = `${operationScope}:notice`;
    const notice = dossier && getStored("sessionStorage", noticeKey, volatileNotices);
    if (!exports.length && !copy && !form && !checkbox && !restores.length && !notice) return;

    const feedback = createFeedback(root, restores[0]);
    const doc = feedback.ownerDocument;
    const controlList = [...exports, ...restores, copy, checkbox, form?.querySelector("button")].filter(Boolean);
    let revision = dossier?.revision;
    let included = Boolean(dossier?.includeInCollection);
    let busy = false;

    function report(message, tone = "") {
      feedback.textContent = message;
      feedback.dataset.tone = tone;
    }

    function reportError(error) {
      report(error.message || "操作未完成，请重试。", "error");
      if (error.status !== 409) return;
      const reload = doc.createElement("button");
      reload.type = "button";
      reload.textContent = "重新读取";
      reload.addEventListener("click", () => location.reload());
      feedback.append(" ", reload);
    }

    async function run(action) {
      if (busy) return;
      busy = true;
      const enabled = controlList.filter(control => !control.disabled);
      enabled.forEach(control => { control.disabled = true; });
      try {
        await action();
      } catch (error) {
        reportError(error);
      } finally {
        enabled.forEach(control => { control.disabled = false; });
        busy = false;
      }
    }

    async function change(action, argument, data, confirmation) {
      const key = `${operationScope}:${action}:${argument}`;
      const perform = async () => {
        let body = getStored("localStorage", key, volatileOperations);
        if (!body) {
          if (confirmation && !window.confirm(confirmation)) return null;
          body = { ...context, action, data, expectedRevision: revision, operationId: window.crypto.randomUUID() };
          setStored("localStorage", key, body, volatileOperations);
        }
        report(action === "rollback" ? "正在恢复历史版本…" : "正在保存合集选择…");
        try {
          const result = await request("record", { body });
          setStored("localStorage", key, undefined, volatileOperations);
          return result;
        } catch (error) {
          if (error.status >= 400 && error.status < 500) setStored("localStorage", key, undefined, volatileOperations);
          throw error;
        }
      };
      // A second window waits for the same dossier write. The submitted
      // revision still guards against changes made by the chat or other users.
      const locks = window.navigator.locks;
      return locks ? locks.request(`mingding.edition:${context.dossierId}`, perform) : perform();
    }

    async function download(format) {
      report("正在生成文件…");
      const result = await request("export", { body: { ...context, format, expectedRevision: revision } });
      const url = new URL(result.downloadURL, location.origin);
      const worldbook = format === "whole_entry" || format === "collection";
      const validWorldbookPath = url.pathname === "/api/studio/worldbook-export" || url.pathname === "/api/workshop-update/download";
      if (worldbook ? !validWorldbookPath : url.pathname !== "/" || !url.searchParams.has("artifact")) {
        throw new Error("命定织谱未返回有效的下载地址。");
      }
      const link = doc.createElement("a");
      link.className = "studio-action";
      link.href = url.pathname + url.search;
      link.download = result.filename;
      link.innerHTML = StudioIcons.icon("download", 14) + "再次下载";
      const isOverlay = format === "whole_entry" && result.deliveryMode === "overlay_a";
      let message = format === "collection"
        ? `已生成自建合集，共 ${result.count} 条。`
        : isOverlay
          ? `已生成方式 A · 独立去标覆盖包（${result.filename || "overlay.json"}）。`
          : "文件已生成。";
      if (format === "whole_entry" && !isOverlay && result.replacementTarget) {
        const { sourceFile, title } = result.replacementTarget;
        message = `完整条目已生成。替换位置 ${sourceFile}《${title || dossier.name}》。`;
      }
      if (result.portraitExportNote) message += `（${result.portraitExportNote}）`;
      report(message, isOverlay ? "success" : "");
      feedback.append(" ", link);
      if (isOverlay || (Array.isArray(result.disableChecklist) && result.disableChecklist.length)) {
        const checklistHtml = renderDisableChecklistHtml(result.disableChecklist || [], {
          heading: "酒馆原书停用清单",
          hint: "导入独立覆盖包后，请将原书中仍启用的对应条目关闭，防止双触发",
        });
        const recHint = String(result.recommendation?.hint || result.recommendation?.reason || "").trim();
        if (checklistHtml || recHint) {
          const panel = doc.createElement("div");
          panel.className = "edition-overlay-receipt";
          panel.innerHTML = `${checklistHtml}${recHint ? `<p class="edition-overlay-rec-hint">${escape(recHint)}</p>` : ""}`;
          feedback.append(panel);
        }
      }
      link.click();
    }

    if (notice) {
      setStored("sessionStorage", noticeKey, undefined, volatileNotices);
      report(notice, "success");
      feedback.focus();
    }
    exports.forEach(button => button.addEventListener("click", () => run(() => download(button.dataset.editionExport)), listenerOpts));
    copy?.addEventListener("click", async () => {
      await run(async () => {
        await copyEntryBody(doc, dossier.exportContent);
        report(
          dossier.tavernStatus?.isReferenceBaseline
            ? "已复制完整条目正文，可新建独立世界书条目粘贴使用"
            : "已复制完整条目正文，可直接粘贴替换酒馆条目",
          "success",
        );
      });
      if (doc.activeElement === doc.body) copy.focus({ preventScroll: true });
    }, listenerOpts);
    const otherFormats = root.querySelector(".edition-other-formats");
    otherFormats?.addEventListener("toggle", () => {
      if (otherFormats.open) window.StudioControls?.enhanceSelects(otherFormats);
    }, listenerOpts);
    form?.addEventListener("submit", event => {
      event.preventDefault();
      const format = form.elements.format.value;
      run(() => download(format));
    }, listenerOpts);
    checkbox?.addEventListener("change", () => {
      const next = checkbox.checked;
      run(async () => {
        try {
          const result = await change("collection", next, { enabled: next });
          const actual = result.replayed && result.revision !== result.savedRevision
            ? await request("dossier", { params: context }) : result;
          revision = actual.revision;
          included = actual.includeInCollection;
          setStored("localStorage", `${operationScope}:collection:${!next}`, undefined, volatileOperations);
          report(included ? "已将本方向纳入自建合集。" : "已将本方向移出自建合集。", "success");
        } finally {
          checkbox.checked = included;
        }
      });
    }, listenerOpts);
    restores.forEach(button => button.addEventListener("click", () => run(async () => {
      const versionId = button.dataset.restoreVersion;
      const version = dossier.versions?.find(item => item.version_id === versionId)?.edit_version;
      const result = await change("rollback", versionId, { versionId },
        `恢复${version ? ` ${version}` : "这个历史版本"}？当前稿会保留在版本历史里。`);
      if (!result) return;
      const message = `已恢复历史版本${result.version ? `（当前生效版本：${result.version}）` : ""}。`;
      report(message, "success");
      setStored("sessionStorage", noticeKey, message, volatileNotices);
      const destination = new URL(location.href);
      destination.searchParams.delete("version");
      location.assign(destination.href);
    }), listenerOpts));
  }

  function createGlassModal(title, bodyHtml, { className = "", signal } = {}) {
    const dialog = document.createElement("dialog");
    dialog.className = `studio-glass-dialog edition-modal${className ? " " + className : ""}`;
    dialog.setAttribute("aria-label", title);
    dialog.innerHTML = `<header class="edition-modal-head">
        <h2>${escape(title)}</h2>
        <button type="button" class="edition-modal-close" data-modal-close aria-label="关闭">×</button>
      </header>
      <div class="edition-modal-body">${bodyHtml}</div>`;
    document.body.append(dialog);
    const close = () => { if (dialog.open) dialog.close(); else dialog.remove(); };
    dialog.querySelector("[data-modal-close]").addEventListener("click", close);
    let pressedBackdrop = false;
    dialog.addEventListener("pointerdown", event => { pressedBackdrop = event.target === dialog; });
    dialog.addEventListener("click", event => {
      if (pressedBackdrop && event.target === dialog) close();
      pressedBackdrop = false;
    });
    const onAbort = () => close();
    if (signal) {
      if (signal.aborted) {
        dialog.remove();
        return dialog;
      }
      signal.addEventListener("abort", onAbort, { once: true });
    }
    dialog.addEventListener("close", () => {
      if (signal) signal.removeEventListener("abort", onAbort);
      dialog.remove();
    }, { once: true });
    dialog.showModal();
    return dialog;
  }

  async function openExportModal(dossier, request) {
    const dialog = createGlassModal(`导出 · ${dossier.name}`, '<p class="quiet" role="status">正在准备导出条目…</p>', { className: "edition-export-dialog" });
    const body = dialog.querySelector(".edition-modal-body");
    try {
      let fresh = dossier;
      if (!Object.hasOwn(dossier, "exportContent")) {
        fresh = await request("dossier", { params: { dossierId: dossier.dossier_id, branchId: dossier.branchId || "main", stage: "export" } });
      }
      if (!dialog.isConnected) return dialog;
      body.innerHTML = renderExports(fresh) + `<section class="detail-section">${StudioPrompt.installSteps()}
        <a class="studio-action" href="/?view=workshop&amp;tab=submission&amp;pick=${encodeURIComponent(dossier.dossier_id)}">${StudioIcons.icon("package")}工坊投稿打包</a></section>`;
      bind(body, fresh, request);
    } catch (error) {
      if (dialog.isConnected) body.innerHTML = `<p class="error" role="alert">${escape(error.message || "暂时无法准备导出内容。")}</p>`;
    }
    return dialog;
  }

  async function openBindSourceModal(dossier, request, onDone) {
    const currentRef = dossier.tavernStatus?.sourceRef || "";
    const dialog = createGlassModal("绑定 / 切换现装基底", `
      <p class="quiet">将当前草稿与一位酒馆现装角色关联，便于在「版本与演化」中就地对比逐行差异并在整条导出时定位替换位置。</p>
      <input type="search" class="edition-bind-search" data-bind-search placeholder="按角色名或来源搜索现装角色" autocomplete="off">
      <div class="edition-bind-list" data-bind-list><p class="quiet" role="status">正在读取酒馆现装角色…</p></div>
      <div class="edition-feedback" data-bind-feedback role="status"></div>
      <footer class="edition-modal-footer">
        ${currentRef ? '<button type="button" class="studio-action" data-unbind-source>解除当前绑定（转为独立草稿）</button>' : ""}
        <button type="button" class="studio-action" data-modal-cancel>关闭</button>
      </footer>`, { className: "edition-bind-dialog" });
    dialog.querySelector("[data-modal-cancel]")?.addEventListener("click", () => dialog.close());
    const listEl = dialog.querySelector("[data-bind-list]");
    const searchEl = dialog.querySelector("[data-bind-search]");
    const feedback = dialog.querySelector("[data-bind-feedback]");
    let characters = [];

    async function applyBinding(sourceRef) {
      feedback.textContent = sourceRef ? "正在绑定现装基底…" : "正在解除绑定…";
      delete feedback.dataset.tone;
      try {
        const res = await request("dossier-manage", {
          body: {
            action: "bind_source",
            dossierId: dossier.dossier_id,
            branchId: dossier.branchId || "main",
            expectedRevision: dossier.revision,
            sourceRef: sourceRef || null,
          },
        });
        dialog.close();
        if (onDone) await onDone(res);
        else location.reload();
      } catch (error) {
        feedback.textContent = error.message || "绑定操作未能完成。";
        feedback.dataset.tone = "error";
      }
    }

    dialog.querySelector("[data-unbind-source]")?.addEventListener("click", () => applyBinding(null));

    function paint() {
      const needle = searchEl.value.trim().toLocaleLowerCase("zh-CN");
      const visible = characters.filter(ch => !needle || [ch.name, ch.sourceLabel, ch.author, ch.sourceRef].filter(Boolean).join(" ").toLocaleLowerCase("zh-CN").includes(needle));
      if (!visible.length) {
        listEl.innerHTML = '<p class="quiet">没有找到匹配的现装角色。</p>';
        return;
      }
      listEl.innerHTML = visible.map(ch => {
        const isCurrent = ch.sourceRef === currentRef;
        const cleanName = window.MingdingCharacterDirectory?.cleanCharacterName?.(ch) || ch.name;
        return `<div class="edition-bind-row" data-current="${isCurrent}">
          <div class="edition-bind-info"><strong>${escape(cleanName)}</strong><small>${escape([ch.sourceLabel, ch.ownership === "original" ? "我的原创" : "DLC"].filter(Boolean).join(" · "))}</small></div>
          <button type="button" class="studio-action" data-pick-source="${escape(ch.sourceRef)}"${isCurrent ? " disabled" : ""}>${isCurrent ? "当前基底" : "设为基底"}</button>
        </div>`;
      }).join("");
    }

    listEl.addEventListener("click", event => {
      const btn = event.target.closest("[data-pick-source]");
      if (btn && !btn.disabled) applyBinding(btn.dataset.pickSource);
    });
    searchEl.addEventListener("input", paint);

    try {
      const res = await request("tavern-characters");
      if (!dialog.isConnected) return dialog;
      characters = (res?.characters || []).filter(ch => !String(ch.sourceRef || "").startsWith("official_worldbook:"));
      paint();
    } catch (error) {
      if (dialog.isConnected) listEl.innerHTML = `<p class="error">${escape(error.message || "未能读取现装角色目录。")}</p>`;
    }
    return dialog;
  }

  function openDeleteDossierModal(dossier, request) {
    const dialog = createGlassModal("删除编辑中草稿", `
      <p>确认删除本地草稿 <strong>「${escape(dossier.name)}」</strong>？</p>
      <p class="quiet">此操作仅删除本地保存的编辑草稿与历史记录，<strong>绝不会修改或删除酒馆世界书原件</strong>。删除后不可撤销。</p>
      <div class="edition-feedback" data-delete-feedback role="status"></div>
      <footer class="edition-modal-footer">
        <button type="button" class="studio-action" data-modal-cancel>取消</button>
        <button type="button" class="studio-action edition-danger-btn" data-confirm-delete>确认删除此草稿</button>
      </footer>`, { className: "edition-delete-dialog" });
    const feedback = dialog.querySelector("[data-delete-feedback]");
    const confirmBtn = dialog.querySelector("[data-confirm-delete]");
    dialog.querySelector("[data-modal-cancel]")?.addEventListener("click", () => dialog.close());
    confirmBtn?.addEventListener("click", async () => {
      if (confirmBtn.disabled) return;
      confirmBtn.disabled = true;
      feedback.textContent = "正在删除草稿…";
      delete feedback.dataset.tone;
      try {
        await request("dossier-manage", {
          body: {
            action: "delete_dossier",
            dossierId: dossier.dossier_id,
            expectedRevision: dossier.revision,
            confirmed: true,
          },
        });
        dialog.close();
        location.assign("/");
      } catch (error) {
        confirmBtn.disabled = false;
        feedback.textContent = error.message || "删除草稿失败，请重试。";
        feedback.dataset.tone = "error";
      }
    });
    return dialog;
  }

  const api = Object.freeze({
    positionMoreMenu, bindMoreMenuPosition,
    summarizeHealth, renderHealthPill, buildHealthPill, openHealthDrawer,
    friendlyRuleLabel, cleanRuleCodesInText,
    renderCompletenessBar, bindCompletenessBar,
    renderRawTab, bindRawTab, copyEntryBody,
    renderExports, renderDiff, renderRaw, renderRawFolded,
    renderCombat, bindCombat, openDossierBattles, renderBuildHighlights,
    bind, openExportModal, openBindSourceModal, openDeleteDossierModal,
  });
  window.MingdingEdition = api;
  window.DossierEdition = api;
})();
