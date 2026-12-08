(function () {
  "use strict";
  const {
    TIER_ORDINALS, CAUSAL_GROUPS, INJECTION_LABELS, VISIBILITY_META, proIcon, formatNumber, cleanText,
    asList, searchable, tierNumber, tierLabel, normalizeVisibility, normalizeRarity,
    astrolabeSvg, showToast, bindLazyImages, openModal, confirmDialog,
    renderEntitySnippet, renderVisibilityBadge,
  } = window.MingdingProtagonistParts.core;

  const AUDIT_CATEGORY_LABELS = {
    attributes: "五维面板",
    attribute: "五维面板",
    skill: "技能",
    skills: "技能",
    equipment: "装备",
    equipments: "装备",
    item: "道具",
    items: "道具",
    asset: "资产",
    assets: "资产",
    ascension: "登神长阶",
    ascensions: "登神长阶",
    partner: "同行伙伴",
    partners: "同行伙伴",
    causal_web: "来路因果",
    causal: "来路因果",
    identity: "身份设定",
    opening: "开局设定",
    general: "综合参考",
  };

  const AUDIT_GROUP_ORDER = [
    "五维面板", "技能", "装备", "道具", "资产", "登神长阶", "同行伙伴", "来路因果", "身份设定", "开局设定", "综合参考",
  ];

  const KIND_LABELS = Object.fromEntries(CAUSAL_GROUPS);

  const VISIBILITY_CHOICES = [
    ["public", VISIBILITY_META.public?.label || "公开可见"],
    ["discerning", VISIBILITY_META.discerning?.label || "识货可辨"],
    ["hidden", VISIBILITY_META.hidden?.label || "隐秘不露 · 心之壁"],
  ];

  const ENGLISH_PREFIX_RE = /^(?:attributes?|skills?|equipments?|items?|assets?|ascensions?|partners?|causal_web|causal|identity|opening|general)\s*[·:：/-]\s*/i;

  function formatSourceText(text) {
    const raw = cleanText(text);
    if (!raw) return "";
    return typeof window.StudioControls?.sourceText === "function"
      ? window.StudioControls.sourceText(raw)
      : raw;
  }

  function resolveAuditCategoryLabel(finding) {
    const direct = cleanText(finding?.category_label);
    if (direct) return direct;
    const key = cleanText(finding?.category).toLowerCase();
    return AUDIT_CATEGORY_LABELS[key] || "综合参考";
  }

  function cleanFindingTarget(finding) {
    const raw = cleanText(finding?.target);
    const cleaned = raw.replace(ENGLISH_PREFIX_RE, "").trim();
    return cleaned || raw || "参考条目";
  }

  function causalKindLabel(kind) {
    const k = cleanText(kind).toLowerCase();
    if (k === "hidden_identity" || k === "visible_identity" || k === "identity") return "身份";
    return KIND_LABELS[k] || AUDIT_CATEGORY_LABELS[k] || "其他";
  }

  function parseIgnoredKey(key) {
    const raw = cleanText(key);
    const idx = raw.indexOf(":");
    if (idx <= 0) return { kind: "other", name: raw };
    return {
      kind: cleanText(raw.slice(0, idx)).toLowerCase() || "other",
      name: cleanText(raw.slice(idx + 1)) || raw,
    };
  }

  function renderVisibilityChoicesHtml(currentVis, attrName, esc) {
    const active = normalizeVisibility(currentVis);
    return `<div class="pro-pill-group" role="group" aria-label="外界可见度选择">
      ${VISIBILITY_CHOICES.map(([val, label]) => `
        <button type="button" ${attrName}="${val}" aria-pressed="${active === val}">${esc(label)}</button>
      `).join("")}
    </div>`;
  }

  window.MingdingProtagonistParts.causal = function ({ state, request, signal, esc, views }) {
    function injectionModeLabel(val) {
      if (val === true || val === "direct" || val === "custom" || val === "manual") return { text: "直接带入", tone: "green" };
      if (val === false || val === "ai" || val === "auto") return { text: "AI 生成", tone: "blue" };
      const str = cleanText(val);
      return str ? { text: str, tone: "" } : { text: "默认", tone: "" };
    }

    async function saveProtagonistUpdate(p, data, reason, successMsg) {
      return views.runAction({
        action: "update",
        protagonistId: p.protagonist_id,
        expectedRevision: p.revision,
        reason,
        data,
      }, successMsg);
    }

    function buildKeyItemViewModel(p, audit, plan = {}, ignoredSet = new Set()) {
      const cs = p.custom_start || {};
      const entityPools = [
        ["equipment", asList(plan.equipment ?? cs.equipments)],
        ["asset", asList(plan.assets ?? cs.assets)],
        ["skill", asList(plan.skills ?? cs.skills)],
        ["item", asList(plan.items ?? cs.items)],
        ["ascension", asList(plan.ascensions ?? cs.ascensions)],
      ];
      const entityIndex = new Map();
      const matchedEntities = new Set();
      for (const [kind, arr] of entityPools) {
        for (const item of arr) {
          const name = cleanText(item?.name || item?.title);
          if (!name) continue;
          const key = `${kind}:${name}`;
          if (!entityIndex.has(key)) entityIndex.set(key, { kind, name, item });
        }
      }

      const keyGroups = new Map(
        CAUSAL_GROUPS
          .filter(([k]) => k !== "partner")
          .map(([k, label]) => [k, { kind: k, label, entries: [], missing: [] }])
      );
      const regularGroups = new Map(
        CAUSAL_GROUPS
          .filter(([k]) => k !== "partner")
          .map(([k, label]) => [k, { kind: k, label, items: [] }])
      );
      const pickKeyGroup = kind => {
        const k = cleanText(kind).toLowerCase();
        if (k === "hidden_identity" || k === "visible_identity" || k === "identity") {
          return keyGroups.get("identity");
        }
        return keyGroups.get(k) || keyGroups.get("other");
      };
      const pickRegularGroup = kind => {
        const k = cleanText(kind).toLowerCase();
        return regularGroups.get(k) || regularGroups.get("other");
      };

      const wovenKeys = new Set();
      for (const node of asList(p.causal_web)) {
        const kind = cleanText(node?.item_kind).toLowerCase() || "other";
        if (kind === "partner") continue;
        const name = cleanText(node?.item_name);
        if (!name) continue;
        const key = `${kind}:${name}`;
        wovenKeys.add(key);
        const entityHit = entityIndex.get(key);
        if (entityHit) matchedEntities.add(key);
        pickKeyGroup(kind).entries.push({
          ...node,
          item_kind: cleanText(node?.item_kind) || kind,
          item_name: name,
          visibility: normalizeVisibility(node?.visibility),
          entity: entityHit?.item || null,
        });
      }

      const missingKeys = new Set();
      const pendingMissingList = [];
      for (const m of asList(audit?.causalCoverage?.missing)) {
        const kind = cleanText(m?.item_kind).toLowerCase() || "other";
        if (kind === "partner") continue;
        const name = cleanText(m?.item_name);
        if (!name) continue;
        const key = `${kind}:${name}`;
        if (wovenKeys.has(key) || ignoredSet.has(key) || missingKeys.has(key)) continue;
        missingKeys.add(key);
        const entityHit = entityIndex.get(key);
        if (entityHit) matchedEntities.add(key);
        const row = {
          item_kind: kind,
          item_name: name,
          key,
          reason: cleanText(m?.reason),
          entity: entityHit?.item || null,
        };
        pickKeyGroup(kind).missing.push(row);
        pendingMissingList.push(row);
      }

      let regularCount = 0;
      for (const [key, { kind, name, item }] of entityIndex.entries()) {
        if (matchedEntities.has(key) || missingKeys.has(key) || ignoredSet.has(key)) continue;
        pickRegularGroup(kind).items.push({ kind, name, key, item });
        regularCount += 1;
      }

      return {
        groups: [...keyGroups.values()].filter(g => g.entries.length || g.missing.length),
        regularGroups: [...regularGroups.values()].filter(g => g.items.length),
        regularCount,
        pendingMissingList,
        entityIndex,
      };
    }

    function groupAuditFindings(findings) {
      const grouped = new Map();
      for (const f of findings) {
        const label = resolveAuditCategoryLabel(f);
        if (!grouped.has(label)) grouped.set(label, []);
        grouped.get(label).push(f);
      }
      return [...grouped.entries()].sort((a, b) => {
        const ia = AUDIT_GROUP_ORDER.indexOf(a[0]);
        const ib = AUDIT_GROUP_ORDER.indexOf(b[0]);
        const wa = ia >= 0 ? ia : 99;
        const wb = ib >= 0 ? ib : 99;
        return wa - wb || a[0].localeCompare(b[0], "zh-CN");
      });
    }

    function renderCausalTab(panel, detail, opts = {}) {
      const p = detail.protagonist;
      const cs = p.custom_start || {};
      const audit = detail.audit || {};
      const coverage = audit.causalCoverage || {};
      const visBreak = coverage.visibilityBreakdown || {};
      const partners = asList(cs.partners);
      const injections = cs.custom_injection_settings || cs.customInjectionSettings || {};
      const hideInlineAuditStrip = Boolean(opts.hideInlineAuditStrip);

      const bindings = asList(detail.growth?.bindings);
      const activeBinding = bindings.find(row => row.save_id === detail.growth?.current_save_id) || bindings[0] || null;
      const isActiveSaveMode = Boolean(
        coverage.isActiveSave || activeBinding || asList(p.save_bindings).length || cs.attribute_source === "tavern_save"
      );
      const currentLevel = activeBinding?.level ?? cs.level;
      const currentTier = activeBinding?.life_tier ?? p.life_tier;
      const currentLocation = cleanText(activeBinding?.current_location || cs.start_location) || "未定";

      const configFacts = isActiveSaveMode
        ? [
            ["当前地点", currentLocation],
            ["当前等级 / 层级", [currentLevel != null ? `Lv.${currentLevel}` : "", tierLabel(currentTier)].filter(Boolean).join(" · ") || "—"],
            ["当前金钱", cs.money != null ? formatNumber(cs.money) : "—"],
            ...(cleanText(activeBinding?.world_time) ? [["世界时间", cleanText(activeBinding.world_time)]] : []),
          ]
        : [
            ["起始地点", cleanText(cs.start_location) || "未定"],
            ["初始等级 / 层级", [cs.level != null ? `Lv.${cs.level}` : "", tierLabel(p.life_tier)].filter(Boolean).join(" · ") || "—"],
            ["天赋档位", cleanText(cs.talent_level) || "—"],
            ["初始金钱", cs.money != null ? formatNumber(cs.money) : "—"],
            ["转生点", cs.reincarnation_points != null ? formatNumber(cs.reincarnation_points) : "—"],
            ["命运点", cs.destiny_points != null ? formatNumber(cs.destiny_points) : "—"],
          ];

      const newGamePresetFacts = [
        ["起始地点", cleanText(cs.start_location) || "未定"],
        ["天赋档位", cleanText(cs.talent_level) || "—"],
        ["转生点", cs.reincarnation_points != null ? formatNumber(cs.reincarnation_points) : "—"],
        ["命运点", cs.destiny_points != null ? formatNumber(cs.destiny_points) : "—"],
      ];

      const injectionChipsHtml = INJECTION_LABELS.map(([key, label]) => {
        const m = injectionModeLabel(injections[key]);
        return `<span class="pro-chip${m.tone ? ` pro-chip--${m.tone}` : ""}">${esc(label)} · ${esc(m.text)}</span>`;
      }).join("");

      const findings = asList(audit.findings);
      const rawAuditLevel = cleanText(audit.level).toLowerCase();
      const safeAuditLevel = rawAuditLevel === "green" && !findings.length ? "green" : (rawAuditLevel === "green" ? "green" : "yellow");
      const auditHeadline = safeAuditLevel === "green"
        ? "规格与因果体检全部通过"
        : `有 ${findings.length || 1} 项规格参考提醒`;
      const groupedFindings = groupAuditFindings(findings);

      const ignoredKeys = [...new Set(
        [...asList(p.causal_ignored), ...asList(coverage.ignoredKeys)].map(cleanText).filter(Boolean)
      )];
      const ignoredSet = new Set(ignoredKeys);

      const partnerCausalMap = new Map();
      for (const node of asList(p.causal_web)) {
        if (cleanText(node?.item_kind).toLowerCase() !== "partner") continue;
        const name = cleanText(node?.item_name);
        if (name && !partnerCausalMap.has(name)) partnerCausalMap.set(name, node);
      }

      const keyModel = buildKeyItemViewModel(p, audit, detail.board?.plans?.[0], ignoredSet);
      const wovenKeyCount = keyModel.groups.reduce((sum, g) => sum + g.entries.length, 0);
      const pendingKeyCount = keyModel.pendingMissingList.length;

      panel.innerHTML = `
        <section class="pro-config-strip" aria-label="${isActiveSaveMode ? "当前局实况与开局预设" : "开局基础配置"}">
          <div class="pro-config-facts">
            ${configFacts.map(([k, v]) => `<div class="pro-config-cell"><span>${esc(k)}</span><strong>${esc(v)}</strong></div>`).join("")}
          </div>
          ${isActiveSaveMode ? `
            <details class="pro-new-game-disclosure" data-new-game-preset>
              <summary>
                <span>新开局预设参数与注入开关（仅开新档生效）</span>
                <span class="pro-new-game-summary-meta">天赋 ${esc(cleanText(cs.talent_level) || "—")} · 转生点 ${esc(cs.reincarnation_points != null ? formatNumber(cs.reincarnation_points) : "—")} · 展开 ▾</span>
              </summary>
              <div class="pro-new-game-body">
                <div class="pro-config-facts">
                  ${newGamePresetFacts.map(([k, v]) => `<div class="pro-config-cell"><span>${esc(k)}</span><strong>${esc(v)}</strong></div>`).join("")}
                </div>
                <div class="pro-injection-row">
                  <span>初始注入开关：</span>
                  ${injectionChipsHtml}
                </div>
              </div>
            </details>
          ` : `
            <details class="pro-new-game-disclosure" data-new-game-preset>
              <summary>
                <span>开局带入方式（初始注入开关）</span>
                <span class="pro-new-game-summary-meta">共 ${INJECTION_LABELS.length} 项设置 · 展开 ▾</span>
              </summary>
              <div class="pro-new-game-body">
                <div class="pro-injection-row" style="padding-block-start:0;border-block-start:0">
                  <span>开局带入方式：</span>
                  ${injectionChipsHtml}
                </div>
              </div>
            </details>
          `}
        </section>

        ${hideInlineAuditStrip ? "" : `<details class="pro-audit-bar pro-audit-strip" data-level="${esc(safeAuditLevel)}">
          <summary>
            <div class="pro-audit-summary-left">
              <span class="pro-chip ${safeAuditLevel === "green" ? "pro-chip--green" : "pro-chip--amber"}">
                <span class="pro-chip-dot" aria-hidden="true"></span>规格参考提醒
              </span>
              <strong class="pro-audit-headline">${esc(auditHeadline)}</strong>
            </div>
            <div class="pro-audit-summary-right">
              ${coverage.tracked != null ? `<span class="pro-chip">已补来路 ${esc(coverage.woven ?? 0)} / ${esc(coverage.tracked)}</span>` : ""}
              ${ignoredKeys.length ? `<span class="pro-chip">已忽略 ${esc(ignoredKeys.length)} 项</span>` : ""}
              ${audit.protocolVersion ? `<span class="pro-chip">${esc(audit.protocolVersion)}</span>` : ""}
              <span>${findings.length ? `展开 ${findings.length} 条参考 ▾` : "查看详情 ▾"}</span>
            </div>
          </summary>
          <div class="pro-audit-body">
            <p class="pro-audit-gentle-note">主控如有奇遇、神眷者核心或自定义设定可放心保留，以下仅作数值区间与防崩参考。</p>
            <div class="pro-badge-row">
              <span class="pro-chip pro-chip--amber">公开可见 ${esc(visBreak.public ?? 0)}</span>
              <span class="pro-chip pro-chip--blue">识货可辨 ${esc(visBreak.discerning ?? 0)}</span>
              <span class="pro-chip pro-chip--violet">隐秘不露 ${esc(visBreak.hidden ?? 0)}</span>
            </div>
            ${groupedFindings.length ? `<div class="pro-audit-groups">
              ${groupedFindings.map(([catLabel, rows]) => `
                <details class="pro-audit-group">
                  <summary>
                    <span class="pro-audit-group-title">${esc(catLabel)}（${rows.length} 条）</span>
                    <span class="pro-audit-group-toggle">展开 ▾</span>
                  </summary>
                  <div class="pro-audit-group-list">
                    ${rows.map(f => {
                      const itemTone = cleanText(f.level).toLowerCase() === "green" ? "green" : "yellow";
                      const reasonText = formatSourceText(f.reason);
                      const hintText = formatSourceText(f.hint);
                      return `<div class="pro-finding-item" data-level="${esc(itemTone)}">
                        <div><strong>${esc(cleanFindingTarget(f))}</strong></div>
                        ${reasonText ? `<p>${esc(reasonText)}</p>` : ""}
                        ${hintText ? `<p class="pro-finding-hint"><strong>参考建议：</strong>${esc(hintText)}</p>` : ""}
                      </div>`;
                    }).join("")}
                  </div>
                </details>
              `).join("")}
            </div>` : `<p class="quiet" style="font-size:.86rem">各项配置与心之壁分层清晰妥帖，暂无需要额外留意的参考项。</p>`}
          </div>
        </details>`}

        <section class="pro-causal-section pro-archive-section" aria-labelledby="pro-partners-title">
          <header class="pro-causal-section-head pro-section-head">
            <div class="pro-causal-section-title">
              <h2 id="pro-partners-title">${proIcon("users", 18, "pro-section-icon")}<span>同行伙伴 · 相识来路与心之壁</span><span class="pro-tab-count">${partners.length}</span></h2>
              <span class="pro-section-sub">明确每位同行伙伴的相识契机、相处分寸与外人可见度，避免引入角色缺少交集的突兀感</span>
            </div>
            <button type="button" class="studio-action studio-action--primary" data-open-partner-picker>${proIcon("users", 15)}<span>从世界书导入同行伙伴</span></button>
          </header>
          ${partners.length ? `<div class="pro-partners-grid">
            ${partners.map(partner => renderPartnerCardHtml(partner, partnerCausalMap.get(cleanText(partner?.name)))).join("")}
          </div>` : `<div class="pro-archive-empty">当前未配置同行伙伴。点击右上角「从世界书导入同行伙伴」，可直接挑选本机世界书或自建角色加入同行，并原地补全相识来路。</div>`}
        </section>

        <section class="pro-causal-section pro-archive-section" aria-labelledby="pro-causal-title">
          <header class="pro-causal-section-head pro-section-head">
            <div class="pro-causal-section-title">
              <div class="pro-causal-title-row">
                <h2 id="pro-causal-title">${proIcon("sparkle", 18, "pro-section-icon")}<span>关键物来路与心之壁</span></h2>
                <div class="pro-badge-row">
                  <span class="pro-chip pro-chip--green">已补来路 ${esc(wovenKeyCount)}</span>
                  ${pendingKeyCount ? `<span class="pro-chip pro-chip--amber">待补核心 ${esc(pendingKeyCount)}</span>` : ""}
                  ${keyModel.regularCount ? `<span class="pro-chip">常规持有已收纳 ${esc(keyModel.regularCount)}</span>` : ""}
                </div>
              </div>
              <span class="pro-section-sub">聚焦高阶装备、核心技能、资产与登神能力：写清来路、代价与外人眼里的心之壁边界</span>
            </div>
          </header>
          <div class="pro-pill-group" role="group" aria-label="按外界可见度筛选关键物与来路" style="justify-self:start">
            <button type="button" data-vis-filter="all" aria-pressed="${state.causalVisibility === "all"}">全部</button>
            <button type="button" data-vis-filter="public" aria-pressed="${state.causalVisibility === "public"}">公开可见</button>
            <button type="button" data-vis-filter="discerning" aria-pressed="${state.causalVisibility === "discerning"}">识货可辨</button>
            <button type="button" data-vis-filter="hidden" aria-pressed="${state.causalVisibility === "hidden"}">隐秘不露 · 心之壁</button>
          </div>
          <div data-causal-groups style="display:grid;gap:1.1rem"></div>

          ${(keyModel.regularCount || ignoredKeys.length) ? `
            <div class="pro-causal-drawers">
              ${keyModel.regularCount ? `
                <details class="pro-regular-holdings">
                  <summary>
                    <span>展开其余常规持有（${keyModel.regularCount} 件）</span>
                    <span class="pro-drawer-hint">普通消耗品与常见装备无需逐条编造来路，如需纳入因果可按需补充 ▾</span>
                  </summary>
                  <div class="pro-drawer-body">
                    ${keyModel.regularGroups.map(group => `
                      <div class="pro-regular-group">
                        <h4>${esc(group.label)} <span class="pro-tab-count">${group.items.length}</span></h4>
                        <ul class="pro-regular-list">
                          ${group.items.map(row => {
                            const rarity = normalizeRarity(row.item?.quality || row.item?.rarity);
                            return `<li class="pro-regular-item">
                              <div class="pro-regular-item-info">
                                <strong>${esc(row.name)}</strong>
                                ${rarity ? `<span class="pro-chip pro-chip--gold">${esc(rarity)}</span>` : ""}
                              </div>
                              <button type="button" class="studio-action pro-compact-btn" data-edit-item-causal data-item-kind="${esc(row.kind)}" data-item-name="${esc(row.name)}">补充来路</button>
                            </li>`;
                          }).join("")}
                        </ul>
                      </div>
                    `).join("")}
                  </div>
                </details>
              ` : ""}

              ${ignoredKeys.length ? `
                <details class="pro-ignored-bar">
                  <summary>
                    <span>已忽略的常规项（${ignoredKeys.length} 件）</span>
                    <span class="pro-drawer-hint">已移出待补提醒，可随时恢复追踪 ▾</span>
                  </summary>
                  <div class="pro-drawer-body">
                    <ul class="pro-ignored-list">
                      ${ignoredKeys.map(key => {
                        const parsed = parseIgnoredKey(key);
                        return `<li class="pro-ignored-item">
                          <div class="pro-regular-item-info">
                            <span class="pro-chip">${esc(causalKindLabel(parsed.kind))}</span>
                            <strong>${esc(parsed.name)}</strong>
                          </div>
                          <button type="button" class="studio-action pro-compact-btn" data-restore-causal="${esc(key)}">恢复追踪</button>
                        </li>`;
                      }).join("")}
                    </ul>
                  </div>
                </details>
              ` : ""}
            </div>
          ` : ""}
        </section>
      `;

      bindLazyImages(panel);

      /* 同行伙伴导入、编辑相识来路、移除 */
      panel.querySelector("[data-open-partner-picker]")?.addEventListener("click", event => {
        openPartnerPickerModal(p, partners, event.currentTarget);
      });

      for (const editBtn of panel.querySelectorAll("[data-edit-partner-causal]")) {
        editBtn.addEventListener("click", () => {
          const partnerName = editBtn.dataset.editPartnerCausal;
          const partner = partners.find(item => cleanText(item?.name) === partnerName);
          if (!partner) return;
          openPartnerCausalModal(p, partner, partnerCausalMap.get(partnerName) || null, editBtn);
        });
      }

      for (const rmBtn of panel.querySelectorAll("[data-remove-partner]")) {
        rmBtn.addEventListener("click", async () => {
          const partnerName = rmBtn.dataset.removePartner;
          const ok = await confirmDialog({
            title: "移除同行伙伴",
            message: `确定将「${partnerName}」从本主控的同行伙伴中移除吗？移除前会自动留存历史快照。`,
            confirmLabel: "确认移除",
            danger: true,
            trigger: rmBtn,
          });
          if (!ok) return;
          await views.runAction({
            action: "remove_partner",
            protagonistId: p.protagonist_id,
            partnerName,
            expectedRevision: p.revision,
          }, `已移除同行伙伴「${partnerName}」。`);
        });
      }

      /* 关键物来路与心之壁主列表渲染 + 可见度筛选 */
      const groupsHost = panel.querySelector("[data-causal-groups]");
      const findCausalNode = (kind, name) => asList(p.causal_web).find(n =>
        cleanText(n?.item_kind).toLowerCase() === cleanText(kind).toLowerCase()
        && cleanText(n?.item_name) === cleanText(name)
      ) || null;

      const bindItemCausalButtons = rootEl => {
        for (const btn of rootEl.querySelectorAll("[data-edit-item-causal]")) {
          btn.addEventListener("click", () => {
            const kind = cleanText(btn.dataset.itemKind) || "other";
            const name = cleanText(btn.dataset.itemName);
            if (!name) return;
            const node = findCausalNode(kind, name);
            const entityHit = keyModel.entityIndex.get(`${kind.toLowerCase()}:${name}`);
            openItemCausalModal(p, {
              kind: cleanText(node?.item_kind) || kind,
              name,
              node,
              entity: entityHit?.item || null,
            }, btn);
          });
        }

        for (const btn of rootEl.querySelectorAll("[data-ignore-causal]")) {
          btn.addEventListener("click", async () => {
            const key = cleanText(btn.dataset.ignoreCausal);
            if (!key) return;
            const parsed = parseIgnoredKey(key);
            const nextIgnored = [...new Set([...asList(p.causal_ignored).map(cleanText).filter(Boolean), key])];
            btn.disabled = true;
            try {
              await saveProtagonistUpdate(
                p,
                { causal_ignored: nextIgnored },
                `将「${parsed.name}」标为常规持有并移出待补`,
                `已将「${parsed.name}」移入已忽略的常规项。`
              );
            } catch {
              if (btn.isConnected) btn.disabled = false;
            }
          });
        }
      };

      const paintCausalGroups = () => {
        const filter = state.causalVisibility;
        const blocks = keyModel.groups.map(group => {
          const visibleEntries = group.entries.filter(e => filter === "all" || e.visibility === filter);
          const showMissing = filter === "all" ? group.missing : [];
          if (!visibleEntries.length && !showMissing.length) return "";
          return `<section class="pro-causal-group">
            <header class="pro-causal-group-head">
              <h3>${esc(group.label)} <span class="pro-tab-count">${visibleEntries.length + showMissing.length}</span></h3>
            </header>
            <div class="pro-causal-list">
              ${visibleEntries.map(entry => `
                <article class="pro-causal-card" data-visibility="${esc(entry.visibility)}">
                  <header class="pro-causal-card-top">
                    <div class="pro-causal-card-title">
                      <h4>${esc(entry.item_name)}</h4>
                      ${entry.entity?.quality || entry.entity?.rarity ? `<span class="pro-chip pro-chip--gold">${esc(normalizeRarity(entry.entity.quality || entry.entity.rarity))}</span>` : ""}
                      ${entry.entity && ((typeof entry.entity.cost === "number" && entry.entity.cost > 0) || (typeof entry.entity.cost === "string" && /^\s*\d+\s*$/.test(entry.entity.cost) && Number(entry.entity.cost) > 0)) ? `<span class="pro-chip">开局点数 ${esc(String(entry.entity.cost).trim())}</span>` : ""}
                    </div>
                    <div class="pro-causal-card-actions">
                      ${renderVisibilityBadge(entry.visibility, esc)}
                      <button type="button" class="studio-action pro-compact-btn" data-edit-item-causal data-item-kind="${esc(entry.item_kind)}" data-item-name="${esc(entry.item_name)}">${proIcon("quill", 13)}<span>编辑来路与可见度</span></button>
                    </div>
                  </header>
                  ${entry.entity ? renderEntitySnippet(entry.item_kind, entry.entity) : ""}
                  <div class="pro-causal-columns">
                    <div class="pro-causal-col">
                      <span class="pro-causal-col-label">来路因果</span>
                      <p>${esc(entry.origin_cause || "（尚未写明来路）")}</p>
                    </div>
                    <div class="pro-causal-col">
                      <span class="pro-causal-col-label">代价与限制</span>
                      <p>${esc(entry.cost_or_limit || "无特殊显性代价")}</p>
                    </div>
                    <div class="pro-causal-col">
                      <span class="pro-causal-col-label">旁人反应分寸</span>
                      <p>${esc(entry.npc_reaction_anchor || "依其眼力与阵营常识自然反应")}</p>
                    </div>
                  </div>
                </article>
              `).join("")}

              ${showMissing.map(m => `
                <div class="pro-causal-missing">
                  <div class="pro-causal-missing-copy">
                    <div class="pro-causal-missing-head">
                      <strong>${esc(m.item_name)}</strong>
                      <span class="pro-chip pro-chip--amber"><span class="pro-chip-dot" aria-hidden="true"></span>待补来路</span>
                    </div>
                    <p>${esc(formatSourceText(m.reason) || "尚未补齐来路因果与心之壁可见度，可直接编辑说明，或若属日常常规物可一键忽略。")}</p>
                  </div>
                  <div class="pro-causal-missing-actions">
                    <button type="button" class="studio-action pro-compact-btn" data-edit-item-causal data-item-kind="${esc(m.item_kind)}" data-item-name="${esc(m.item_name)}">${proIcon("quill", 13)}<span>编辑来路与可见度</span></button>
                    <button type="button" class="studio-action pro-compact-btn" data-ignore-causal="${esc(m.key)}">常规物，忽略</button>
                  </div>
                </div>
              `).join("")}
            </div>
          </section>`;
        }).filter(Boolean);

        groupsHost.innerHTML = blocks.length
          ? blocks.join("")
          : `<div class="pro-archive-empty">${filter === "all"
              ? (keyModel.regularCount
                ? "当前暂无待补核心项或已织补的关键物来路；常规持有已整齐收纳在下方折叠栏，可按需展开补充。"
                : "当前尚未记录关键持有物或来路因果。可点击右上角「让助手从当前存档梳理来路」，或在聊天中完善核心装备、技能与登神能力的来历。")
              : "当前可见度筛选下暂无已补来路的关键物条目。"}</div>`;

        bindItemCausalButtons(groupsHost);
      };

      for (const btn of panel.querySelectorAll("[data-vis-filter]")) {
        btn.addEventListener("click", () => {
          state.causalVisibility = btn.dataset.visFilter;
          for (const b of panel.querySelectorAll("[data-vis-filter]")) {
            b.setAttribute("aria-pressed", String(b.dataset.visFilter === state.causalVisibility));
          }
          paintCausalGroups();
        });
      }
      paintCausalGroups();

      /* 绑定底部常规持有栏的「补充来路」与已忽略栏的「恢复追踪」 */
      const drawersEl = panel.querySelector(".pro-causal-drawers");
      if (drawersEl) {
        bindItemCausalButtons(drawersEl);
        for (const restoreBtn of drawersEl.querySelectorAll("[data-restore-causal]")) {
          restoreBtn.addEventListener("click", async () => {
            const targetKey = cleanText(restoreBtn.dataset.restoreCausal);
            const parsed = parseIgnoredKey(targetKey);
            const nextIgnored = ignoredKeys.filter(k => k !== targetKey);
            restoreBtn.disabled = true;
            try {
              await saveProtagonistUpdate(
                p,
                { causal_ignored: nextIgnored },
                `恢复追踪「${parsed.name}」的来路因果`,
                `已恢复追踪「${parsed.name}」。`
              );
            } catch {
              if (restoreBtn.isConnected) restoreBtn.disabled = false;
            }
          });
        }
      }
    }

    function renderPartnerCardHtml(partner, causalNode) {
      const name = cleanText(partner?.name) || "未命名伙伴";
      const tier = tierNumber(partner?.lifeLevel ?? partner?.life_tier ?? partner?.lifeTier, partner?.level);
      const keys = asList(partner?.worldbook_keys || partner?.keys).map(cleanText).filter(Boolean);
      const missing = asList(partner?.missing_fields).map(cleanText).filter(Boolean);
      const portraitKey = cleanText(partner?.portrait_key || partner?.portraitKey);
      const extPortraitUrl = cleanText(partner?.portrait_url || partner?.portraitUrl);
      const localProxyUrl = /^[a-f0-9]{64}$/i.test(portraitKey)
        ? `/api/studio/portrait?key=${portraitKey}&variant=card`
        : "";
      const portraitUrl = localProxyUrl || extPortraitUrl;
      const portraitFallback = localProxyUrl && extPortraitUrl && extPortraitUrl !== localProxyUrl ? extPortraitUrl : "";

      const originCause = cleanText(causalNode?.origin_cause || partner?.opening_relation);
      const costOrLimit = cleanText(causalNode?.cost_or_limit);
      const vis = normalizeVisibility(causalNode?.visibility || partner?.visibility || "public");
      const metaChips = [
        tier ? `第${TIER_ORDINALS[tier - 1]}层级` : "",
        partner?.level != null ? `Lv.${partner.level}` : "",
        cleanText(partner?.race),
        partner?.affinity != null ? `初始好感 ${partner.affinity}` : "",
      ].filter(Boolean);

      return `<article class="pro-partner-card" ${tier ? `data-life-tier="${tier}" data-tier="${tier}"` : ""}>
        <div class="pro-partner-thumb" aria-hidden="true">
          ${astrolabeSvg(48, "gallery-astrolabe")}
          ${portraitUrl ? `<img alt="" decoding="async" data-pro-src="${esc(portraitUrl)}"${portraitFallback ? ` data-pro-fallback="${esc(portraitFallback)}"` : ""}>` : ""}
        </div>
        <div class="pro-partner-body">
          <div class="pro-partner-top">
            <h3>${esc(name)}</h3>
            <div class="pro-partner-actions">
              <button type="button" class="studio-action pro-compact-btn" data-edit-partner-causal="${esc(name)}">${proIcon("quill", 13)}<span>编辑相识来路</span></button>
              <button type="button" class="pro-partner-remove" data-remove-partner="${esc(name)}">移除</button>
            </div>
          </div>
          <div class="pro-badge-row">
            ${metaChips.map(c => `<span class="pro-chip">${esc(c)}</span>`).join("")}
            ${partner?.isContract ? `<span class="pro-chip pro-chip--gold">契约伙伴</span>` : ""}
            ${renderVisibilityBadge(vis, esc)}
            ${!originCause ? `<span class="pro-chip pro-chip--amber"><span class="pro-chip-dot" aria-hidden="true"></span>待补相识来路</span>` : ""}
          </div>
          ${originCause ? `
            <div class="pro-partner-causal-summary">
              <p class="pro-partner-relation"><strong>相识来路：</strong>${esc(originCause)}</p>
              ${costOrLimit ? `<p class="pro-partner-cost"><strong>代价与分寸：</strong>${esc(costOrLimit)}</p>` : ""}
            </div>
          ` : `
            <p class="pro-partner-pending-hint">尚未填写相识契机与同行缘由。补充后可自然衔接双方原世界书设定，避免拉外部角色同行时缺少交集的突兀感。</p>
          `}
          ${keys.length ? `<div class="pro-badge-row">
            <span style="color:var(--destiny-muted);font-size:.75rem">世界书关键词：</span>
            ${keys.slice(0, 8).map(k => `<span class="pro-chip pro-chip--blue">${esc(k)}</span>`).join("")}
          </div>` : ""}
          ${missing.length ? `<div class="pro-missing-note">原条目未写明以下项（已按规则自动补全默认值）：${esc(missing.join("、"))}</div>` : ""}
        </div>
      </article>`;
    }

    function openPartnerCausalModal(p, partner, causalNode, trigger) {
      const partnerName = cleanText(partner?.name);
      const originCause = cleanText(causalNode?.origin_cause || partner?.opening_relation);
      const costOrLimit = cleanText(causalNode?.cost_or_limit);
      let visibility = normalizeVisibility(causalNode?.visibility || partner?.visibility || "public");
      const sourceTag = cleanText(partner?.source_label || partner?.sourceLabel || partner?.source_ref || partner?.sourceRef);

      openModal({
        title: `编辑相识来路 · ${partnerName}`,
        commission: {edit: Boolean(originCause || costOrLimit), title: "和助手一起构思伙伴的来路",
          prompt: `请读主控「${p.name}」（${p.protagonist_id}）与同行伙伴「${partnerName}」${sourceTag ? "（" + sourceTag + "）" : ""}的原设定，和我构思双方怎样相识、同行的缘由、代价与旁人能看出多少。确认后更新伙伴关系与因果记录。`},
        trigger,
        bodyHtml: `
          <div class="pro-modal-form">
            <label class="pro-deep-field">
              <span>如何相识与同行缘由</span>
              <textarea rows="4" data-partner-origin placeholder="例如：在边陲商队遇袭时并肩解围，因目标同样指向王都遗迹而暂结同行之约">${esc(originCause)}</textarea>
            </label>
            <label class="pro-deep-field">
              <span>代价或相处分寸（选填）</span>
              <textarea rows="3" data-partner-cost placeholder="例如：各自保留底牌、不干涉对方过往；若涉及教团核心事务需先行商议">${esc(costOrLimit)}</textarea>
            </label>
            <div class="pro-deep-field">
              <span>外界可见度（心之壁）</span>
              ${renderVisibilityChoicesHtml(visibility, "data-partner-vis", esc)}
            </div>
          </div>
        `,
        footerHtml: `
          <div class="pro-modal-actions">
            <div class="pro-modal-actions-right">
              <button type="button" data-modal-cancel>取消</button>
              <button type="button" class="primary" data-modal-save-partner>保存相识来路</button>
            </div>
          </div>
        `,
        onMount(dialog) {
          for (const btn of dialog.querySelectorAll("[data-partner-vis]")) {
            btn.addEventListener("click", () => {
              visibility = normalizeVisibility(btn.dataset.partnerVis);
              for (const b of dialog.querySelectorAll("[data-partner-vis]")) {
                b.setAttribute("aria-pressed", String(b.dataset.partnerVis === visibility));
              }
            });
          }

          dialog.querySelector("[data-modal-cancel]")?.addEventListener("click", () => dialog.close());

          const saveBtn = dialog.querySelector("[data-modal-save-partner]");
          saveBtn?.addEventListener("click", async () => {
            const nextOrigin = cleanText(dialog.querySelector("[data-partner-origin]")?.value);
            const nextCost = cleanText(dialog.querySelector("[data-partner-cost]")?.value);
            const nextPartners = asList(p.custom_start?.partners).map(item => (
              cleanText(item?.name) === partnerName
                ? { ...item, opening_relation: nextOrigin, visibility }
                : item
            ));

            const existingWeb = asList(p.causal_web);
            const hitIdx = existingWeb.findIndex(n =>
              cleanText(n?.item_kind).toLowerCase() === "partner" && cleanText(n?.item_name) === partnerName
            );
            let nextCausalWeb = existingWeb.slice();
            if (hitIdx >= 0) {
              nextCausalWeb[hitIdx] = {
                ...existingWeb[hitIdx],
                item_kind: "partner",
                item_name: partnerName,
                origin_cause: nextOrigin,
                cost_or_limit: nextCost,
                visibility,
              };
            } else if (nextOrigin || nextCost) {
              nextCausalWeb.push({
                item_kind: "partner",
                item_name: partnerName,
                origin_cause: nextOrigin,
                cost_or_limit: nextCost,
                visibility,
              });
            }

            const partnerKey = `partner:${partnerName}`;
            const curIgnored = asList(p.causal_ignored).map(cleanText).filter(Boolean);
            const patch = {
              custom_start: { partners: nextPartners },
              causal_web: nextCausalWeb,
            };
            if (curIgnored.includes(partnerKey)) {
              patch.causal_ignored = curIgnored.filter(k => k !== partnerKey);
            }

            saveBtn.disabled = true;
            try {
              await saveProtagonistUpdate(
                p,
                patch,
                `编辑同行伙伴「${partnerName}」相识来路`,
                "已保存同行伙伴相识来路"
              );
              dialog.close();
            } finally {
              if (saveBtn.isConnected) saveBtn.disabled = false;
            }
          });
        },
      });
    }

    function openItemCausalModal(p, { kind, name, node, entity }, trigger) {
      let visibility = normalizeVisibility(node?.visibility || "discerning");
      const kindTitle = causalKindLabel(kind);

      openModal({
        title: `编辑来路与可见度 · ${name}`,
        commission: {edit: Boolean(node?.origin_cause || node?.cost_or_limit || node?.npc_reaction_anchor), title: "和助手一起梳理这件关键物",
          prompt: `请读主控「${p.name}」（${p.protagonist_id}）的存档与已有记录，和我梳理${kindTitle}「${name}」的来路、代价与外界可见度，再将商定内容记入档案。`},
        trigger,
        bodyHtml: `
          <div class="pro-modal-form">
            <div class="pro-badge-row">
              <span class="pro-chip pro-chip--gold">${esc(kindTitle)}</span>
              ${entity?.quality || entity?.rarity ? `<span class="pro-chip">${esc(normalizeRarity(entity.quality || entity.rarity))}</span>` : ""}
            </div>
            <label class="pro-deep-field">
              <span>来路因果</span>
              <textarea rows="4" data-causal-origin placeholder="说明这件物品、能力或资产从何而来、为何归属主角">${esc(cleanText(node?.origin_cause))}</textarea>
            </label>
            <label class="pro-deep-field">
              <span>代价或限制（选填）</span>
              <textarea rows="3" data-causal-cost placeholder="例如：使用会留下追踪印记、需要消耗特定条件，或暂时不能轻易展露">${esc(cleanText(node?.cost_or_limit))}</textarea>
            </label>
            <label class="pro-deep-field">
              <span>旁人反应分寸（选填）</span>
              <textarea rows="2" data-causal-reaction placeholder="例如：寻常路人只当旧饰品，唯有教会高阶人士能认出其中纹路">${esc(cleanText(node?.npc_reaction_anchor))}</textarea>
            </label>
            <div class="pro-deep-field">
              <span>外界可见度（心之壁）</span>
              ${renderVisibilityChoicesHtml(visibility, "data-item-vis", esc)}
            </div>
          </div>
        `,
        footerHtml: `
          <button type="button" data-modal-cancel>取消</button>
          <button type="button" class="primary" data-modal-save-causal>保存来路与可见度</button>
        `,
        onMount(dialog) {
          for (const btn of dialog.querySelectorAll("[data-item-vis]")) {
            btn.addEventListener("click", () => {
              visibility = normalizeVisibility(btn.dataset.itemVis);
              for (const b of dialog.querySelectorAll("[data-item-vis]")) {
                b.setAttribute("aria-pressed", String(b.dataset.itemVis === visibility));
              }
            });
          }

          dialog.querySelector("[data-modal-cancel]")?.addEventListener("click", () => dialog.close());

          const saveBtn = dialog.querySelector("[data-modal-save-causal]");
          saveBtn?.addEventListener("click", async () => {
            const originCause = cleanText(dialog.querySelector("[data-causal-origin]")?.value);
            if (!originCause) {
              showToast("请填写来路因果说明；若属日常常规物，可返回列表点击「常规物，忽略」。", "error");
              return;
            }
            const costOrLimit = cleanText(dialog.querySelector("[data-causal-cost]")?.value);
            const reactionAnchor = cleanText(dialog.querySelector("[data-causal-reaction]")?.value);

            const normalizedKind = cleanText(kind) || "other";
            const existingWeb = asList(p.causal_web);
            const hitIdx = existingWeb.findIndex(n =>
              cleanText(n?.item_kind).toLowerCase() === normalizedKind.toLowerCase()
              && cleanText(n?.item_name) === name
            );
            const nextCausalWeb = existingWeb.slice();
            const nextNode = {
              ...(hitIdx >= 0 ? existingWeb[hitIdx] : {}),
              item_kind: normalizedKind,
              item_name: name,
              origin_cause: originCause,
              cost_or_limit: costOrLimit,
              npc_reaction_anchor: reactionAnchor,
              visibility,
            };
            if (hitIdx >= 0) nextCausalWeb[hitIdx] = nextNode;
            else nextCausalWeb.push(nextNode);

            const itemKey = `${normalizedKind.toLowerCase()}:${name}`;
            const curIgnored = asList(p.causal_ignored).map(cleanText).filter(Boolean);
            const patch = { causal_web: nextCausalWeb };
            if (curIgnored.includes(itemKey)) {
              patch.causal_ignored = curIgnored.filter(k => k !== itemKey);
            }

            saveBtn.disabled = true;
            try {
              await saveProtagonistUpdate(
                p,
                patch,
                `编辑「${name}」来路因果与可见度`,
                `已保存「${name}」的来路与可见度。`
              );
              dialog.close();
            } finally {
              if (saveBtn.isConnected) saveBtn.disabled = false;
            }
          });
        },
      });
    }

    async function openPartnerPickerModal(p, currentPartners, trigger) {
      let candidates = [];
      try {
        const res = await request("protagonist/partner-candidates", { signal });
        candidates = asList(res?.candidates);
      } catch (err) {
        showToast(err?.message || "读取同行伙伴候选列表失败。", "error");
        return;
      }
      const existingNames = new Set(currentPartners.map(x => cleanText(x?.name)));
      let scope = "all";
      let search = "";
      let pickedRef = "";
      let visibility = "public";

      openModal({
        title: "从世界书 / 自建角色导入同行伙伴",
        wide: true,
        trigger,
        bodyHtml: `
          <div class="pro-roster-tools">
            <label class="pro-search-field">
              <span>检索角色</span>
              <input type="search" data-cand-search placeholder="角色名、种族或来源标签" autocomplete="off">
            </label>
            <div class="pro-pill-group" role="group" aria-label="候选来源筛选">
              <button type="button" data-cand-scope="all" aria-pressed="true">全部 (${candidates.length})</button>
              <button type="button" data-cand-scope="original" aria-pressed="false">原创</button>
              <button type="button" data-cand-scope="dlc" aria-pressed="false">DLC</button>
            </div>
          </div>
          <div class="pro-candidate-list" data-cand-list></div>
          <div class="pro-dialog-fields">
            <label class="pro-dialog-field">
              <span>开局同行关系说明（选填）</span>
              <input type="text" data-cand-relation placeholder="例如：受雇护送同行的佣兵 / 学院旧识，因同一委托结伴">
            </label>
            <div class="pro-filter-row">
              <div style="display:flex;flex-wrap:wrap;align-items:center;gap:.45rem">
                <span style="color:var(--destiny-muted);font-size:.82rem">初始外界可见度：</span>
                <div class="pro-pill-group" role="group" aria-label="同行伙伴初始可见度">
                  <button type="button" data-cand-vis="public" aria-pressed="true">公开可见</button>
                  <button type="button" data-cand-vis="discerning" aria-pressed="false">识货可辨</button>
                  <button type="button" data-cand-vis="hidden" aria-pressed="false">隐秘不露</button>
                </div>
              </div>
              <label class="pro-dialog-check">
                <input type="checkbox" data-cand-contract>
                <span>设为开局契约伙伴</span>
              </label>
            </div>
          </div>
        `,
        footerHtml: `
          <button type="button" data-modal-cancel>取消</button>
          <button type="button" class="primary" data-modal-import disabled>确认加入同行伙伴</button>
        `,
        onMount(dialog) {
          const listEl = dialog.querySelector("[data-cand-list]");
          const importBtn = dialog.querySelector("[data-modal-import]");

          const paintCandidates = () => {
            const q = searchable(search).trim();
            const terms = q ? q.split(/\s+/u) : [];
            const rows = candidates.filter(c => {
              const isOrig = Boolean(c.isOriginal || c.ownership === "original");
              if (scope === "original" && !isOrig) return false;
              if (scope === "dlc" && isOrig) return false;
              if (!terms.length) return true;
              const hay = searchable([c.name, c.race, c.sourceLabel, c.summary, asList(c.keys).join(" ")].join(" "));
              return terms.every(t => hay.includes(t));
            });
            if (!rows.length) {
              listEl.innerHTML = `<p class="quiet">未找到匹配的候选角色。</p>`;
              return;
            }
            listEl.innerHTML = rows.map(c => {
              const tier = tierNumber(c.lifeTier ?? c.life_tier ?? c.lifeLevel, c.level);
              const candKey = cleanText(c.portraitKey || c.portrait_key);
              const candExt = cleanText(c.portraitUrl || c.portrait_url);
              const candLocal = /^[a-f0-9]{64}$/i.test(candKey)
                ? `/api/studio/portrait?key=${candKey}&variant=card`
                : "";
              const imgUrl = candLocal || candExt;
              const imgFallback = candLocal && candExt && candExt !== candLocal ? candExt : "";
              const imported = existingNames.has(cleanText(c.name));
              const meta = [
                tier ? `第${TIER_ORDINALS[tier - 1]}阶` : "",
                c.level != null ? `Lv.${c.level}` : "",
                cleanText(c.race),
                cleanText(c.sourceLabel),
              ].filter(Boolean).join(" · ");
              return `<button type="button" class="pro-candidate-item" data-cand-ref="${esc(c.sourceRef)}"
                ${tier ? `data-life-tier="${tier}" data-tier="${tier}"` : ""} aria-pressed="${pickedRef === c.sourceRef}">
                <span class="pro-candidate-avatar" aria-hidden="true">
                  ${astrolabeSvg(36, "gallery-astrolabe")}
                  ${imgUrl ? `<img alt="" decoding="async" data-pro-src="${esc(imgUrl)}"${imgFallback ? ` data-pro-fallback="${esc(imgFallback)}"` : ""}>` : ""}
                </span>
                <span class="pro-candidate-info">
                  <strong>${esc(c.name)}${imported ? "（已在队列）" : ""}</strong>
                  <span title="${esc(meta)}">${esc(meta)}</span>
                </span>
              </button>`;
            }).join("");

            bindLazyImages(listEl, { observe: true, rootContainer: listEl });

            for (const btn of listEl.querySelectorAll("[data-cand-ref]")) {
              btn.addEventListener("click", () => {
                pickedRef = btn.dataset.candRef;
                importBtn.disabled = !pickedRef;
                for (const b of listEl.querySelectorAll("[data-cand-ref]")) {
                  b.setAttribute("aria-pressed", String(b.dataset.candRef === pickedRef));
                }
              });
            }
          };

          dialog.querySelector("[data-cand-search]")?.addEventListener("input", event => {
            search = event.target.value;
            paintCandidates();
          });

          for (const btn of dialog.querySelectorAll("[data-cand-scope]")) {
            btn.addEventListener("click", () => {
              scope = btn.dataset.candScope;
              for (const b of dialog.querySelectorAll("[data-cand-scope]")) {
                b.setAttribute("aria-pressed", String(b.dataset.candScope === scope));
              }
              paintCandidates();
            });
          }

          for (const btn of dialog.querySelectorAll("[data-cand-vis]")) {
            btn.addEventListener("click", () => {
              visibility = btn.dataset.candVis;
              for (const b of dialog.querySelectorAll("[data-cand-vis]")) {
                b.setAttribute("aria-pressed", String(b.dataset.candVis === visibility));
              }
            });
          }

          dialog.querySelector("[data-modal-cancel]")?.addEventListener("click", () => dialog.close());
          importBtn.addEventListener("click", async () => {
            if (!pickedRef) return;
            importBtn.disabled = true;
            try {
              const openingRelation = cleanText(dialog.querySelector("[data-cand-relation]")?.value);
              const isContract = Boolean(dialog.querySelector("[data-cand-contract]")?.checked);
              await views.runAction({
                action: "import_partner",
                protagonistId: p.protagonist_id,
                sourceRef: pickedRef,
                openingRelation,
                visibility,
                isContract,
                expectedRevision: p.revision,
              }, "已加入同行伙伴。");
              dialog.close();
            } finally {
              importBtn.disabled = false;
            }
          });

          paintCandidates();
        },
      });
    }

    return { renderCausalTab };
  };
})();
