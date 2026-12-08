(function () {
  "use strict";
  const {
    ORIGIN_LABELS, DETAIL_TABS, JOURNAL, normalizeProtagonistTab, formatRevisionLabel, proIcon, defaultEsc, defaultQuery, cleanText,
    asList, tierNumber, tierLabel, normalizeVisibility, renderStatusChip, formatRichText, formatNumber, basenameText,
  } = window.MingdingProtagonistParts.core;

  /* =========================================================================
   * MCP 右栏主控快照渲染：window.MingdingProtagonist.renderMcpCard(container, payload)
   * ========================================================================= */
  function renderMcpCard(container, payload = {}) {
    if (!container) return;
    const esc = defaultEsc;
    const save = payload.tavernSave || payload.save || (payload.save_id && !payload.protagonist && !payload.record ? payload : null);
    const isSave = Boolean(!payload.protagonist && !payload.record && save && typeof save === "object");
    const p = payload.protagonist || payload.record || save || payload;
    if (!p || typeof p !== "object") {
      container.innerHTML = `<p class="quiet">暂无可展示的主控档案快照。</p>`;
      return;
    }

    const tier = tierNumber(p.life_tier ?? payload.life_tier, p.level);
    const persona = p.persona || {};
    const op = p.opening || {};
    const cs = p.custom_start || {};
    const audit = payload.audit || {};
    const partners = asList(cs.partners);
    const causal = asList(p.causal_web);
    const visCounts = {
      public: causal.filter(c => normalizeVisibility(c.visibility) === "public").length,
      discerning: causal.filter(c => normalizeVisibility(c.visibility) === "discerning").length,
      hidden: causal.filter(c => normalizeVisibility(c.visibility) === "hidden").length,
    };
    const rawThumb = cleanText(
      payload.portraitResolved?.cardUrl
      || save?.portraitResolved?.cardUrl
      || payload.portrait_preview_url
      || save?.portrait_preview_url
      || save?.portrait_gallery?.[0]?.cardUrl
      || p.portrait_preview_url
    );
    const studioOrigin = document.documentElement.dataset.studioOrigin;
    const thumbUrl = rawThumb && rawThumb.startsWith("/") && studioOrigin
      ? new URL(rawThumb, studioOrigin).href
      : rawThumb;
    const viewUrl = cleanText(payload.viewURL || payload.url || save?.viewURL) || (
      studioOrigin && isSave && save?.save_id
        ? new URL("/?" + defaultQuery({ view: "protagonist", save: save.save_id }), studioOrigin).href
        : (studioOrigin && p.protagonist_id
          ? new URL("/?" + defaultQuery({ view: "protagonist", protagonist: p.protagonist_id }), studioOrigin).href
          : "")
    );
    const initialTab = normalizeProtagonistTab(payload.tab, "persona");
    let activeTab = initialTab;

    const card = document.createElement("article");
    card.className = "pro-mcp-card";
    if (tier) {
      card.dataset.lifeTier = String(tier);
      card.dataset.tier = String(tier);
    }

    const quickFacts = isSave
      ? [
          tierLabel(tier),
          cleanText(save.race),
          save.level != null ? `Lv.${save.level}` : "",
          cleanText(save.current_location || save.start_location),
        ].filter(Boolean)
      : [
          tierLabel(tier),
          cleanText(persona.race || cs.race),
          cs.level != null ? `Lv.${cs.level}` : "",
          cleanText(cs.start_location),
        ].filter(Boolean);

    const headBadges = isSave
      ? `<span class="pro-chip pro-chip--readonly">酒馆存档 · 只读</span>
         ${cleanText(save.world_time || basenameText(save.chat_file)) ? `<span class="pro-chip">${esc(cleanText(save.world_time) || basenameText(save.chat_file))}</span>` : ""}`
      : `${renderStatusChip(p.status, esc)}
         <span class="pro-chip">${esc(formatRevisionLabel(p))}</span>`;

    card.innerHTML = `
      <header class="pro-mcp-head${thumbUrl ? "" : " pro-mcp-head--no-art"}">
        ${thumbUrl ? `<div class="pro-mcp-thumb"><img alt="${esc(p.name || "主控")}" src="${esc(thumbUrl)}" referrerpolicy="no-referrer"></div>` : ""}
        <div class="pro-mcp-title">
          <div class="pro-badge-row">${headBadges}</div>
          <h2>${esc(p.name || (isSave ? "未命名存档主控" : "未命名主控"))}</h2>
          ${!isSave && p.epithet ? `<p style="color:var(--destiny-gold);font-family:var(--destiny-serif);font-size:.88rem">${esc(p.epithet)}</p>` : ""}
          ${quickFacts.length ? `<p style="color:var(--destiny-muted);font-size:.8rem">${esc(quickFacts.join(" · "))}</p>` : ""}
        </div>
      </header>

      <div class="pro-mcp-tabs" role="tablist" aria-label="主控右栏快照分区">
        <button type="button" role="tab" data-mcp-tab="persona" aria-selected="${activeTab === "persona"}">人物设定</button>
        <button type="button" role="tab" data-mcp-tab="combat" aria-selected="${activeTab === "combat"}">战斗构筑</button>
        <button type="button" role="tab" data-mcp-tab="opening" aria-selected="${activeTab === "opening"}">开场白与因果 (${partners.length + causal.length})</button>
        <button type="button" role="tab" data-mcp-tab="growth" aria-selected="${activeTab === "growth"}">成长与归档</button>
      </div>

      <div class="pro-mcp-panel" data-mcp-panel role="tabpanel"></div>

      ${viewUrl ? `<footer class="pro-mcp-foot">
        <span style="color:var(--destiny-muted)">完整立绘、世界书分条与酒馆导出请在本地页面查看</span>
        <a class="studio-action" href="${esc(viewUrl)}" data-pro-mcp-open>${proIcon("external", 14)}<span>${isSave ? "打开完整存档主控" : "打开完整主控档案"}</span></a>
      </footer>` : ""}
    `;

    const mcpImg = card.querySelector(".pro-mcp-thumb img");
    mcpImg?.addEventListener("error", () => {
      card.querySelector(".pro-mcp-thumb")?.remove();
      card.querySelector(".pro-mcp-head")?.classList.add("pro-mcp-head--no-art");
    }, { once: true });

    const panel = card.querySelector("[data-mcp-panel]");
    const paintPanel = () => {
      const link = card.querySelector("[data-pro-mcp-open]");
      if (link) {
        const url = new URL(viewUrl, document.baseURI);
        url.searchParams.set("tab", activeTab);
        link.href = url.href;
        const matchedTab = DETAIL_TABS.find(([key]) => key === activeTab);
        const openSpan = link.querySelector("span");
        if (openSpan) {
          openSpan.textContent = "打开" + (matchedTab ? matchedTab[1] : (isSave ? "存档主控" : "主控档案"));
        }
      }
      if (isSave) {
        if (activeTab === "persona") {
          const ids = asList(save.identities).map(x => cleanText(typeof x === "string" ? x : x?.name)).filter(Boolean);
          const idLine = ids.join(" / ") || cleanText(save.identity);
          const profs = asList(save.professions).map(x => cleanText(typeof x === "string" ? x : x?.name)).filter(Boolean);
          const res = save.resources || {};
          const resText = [
            res.hp ? `HP ${res.hp.current ?? 0}/${res.hp.max ?? 0}` : "",
            res.mp ? `MP ${res.mp.current ?? 0}/${res.mp.max ?? 0}` : "",
            res.sp ? `SP ${res.sp.current ?? 0}/${res.sp.max ?? 0}` : "",
            save.destiny_points != null ? `FP ${formatNumber(save.destiny_points)}` : "",
          ].filter(Boolean).join(" · ");
          const appearance = formatRichText(save.appearance);
          const reputation = formatRichText(save.reputation);
          const parts = [
            idLine ? `<div class="pro-mcp-snippet"><strong>身份：</strong>${esc(idLine)}</div>` : "",
            profs.length ? `<div class="pro-mcp-snippet"><strong>职业：</strong>${esc(profs.join(" / "))}</div>` : "",
            resText ? `<div class="pro-mcp-snippet"><strong>状态：</strong>${esc(resText)}</div>` : "",
            appearance ? `<div class="pro-mcp-snippet"><strong>外貌：</strong>${esc(appearance)}</div>` : "",
            reputation ? `<div class="pro-mcp-snippet"><strong>名望：</strong>${esc(reputation)}</div>` : "",
          ].filter(Boolean);
          panel.innerHTML = parts.length ? parts.join("") : `<p class="quiet">该酒馆存档暂无额外人物设定摘要。</p>`;
        } else if (activeTab === "combat") {
          const counts = save.summary_counts || {};
          const boardPlan = asList(payload.board?.plans)[0] || {};
          const attrsObj = boardPlan.attributes || save.attributes || {};
          const attrText = Object.entries(attrsObj).filter(([, v]) => v != null && v !== "").map(([k, v]) => `${k} ${v}`).join(" · ");
          const skCount = counts.skills ?? asList(save.skills).length;
          const eqCount = counts.equipment ?? asList(save.equipment).length;
          const bpCount = counts.backpack ?? asList(save.backpack).length;
          const astCount = counts.assets ?? asList(save.assets).length;
          panel.innerHTML = `<div class="pro-mcp-snippet">技能 ${skCount} 项 · 装备 ${eqCount} 件 · 道具 ${bpCount} 件 · 资产 ${astCount} 项</div>
            ${attrText ? `<div class="pro-mcp-snippet"><strong>五维面板：</strong>${esc(attrText)}</div>` : ""}`;
        } else if (activeTab === "opening") {
          const rawCtx = cleanText(save.opening_context);
          const rawGreet = cleanText(save.opening_greeting);
          const text = rawCtx || rawGreet;
          const excerpt = Array.from(text).length > 200 ? `${Array.from(text).slice(0, 200).join("")}…` : text;
          panel.innerHTML = `
            ${save.opening_title ? `<div class="pro-mcp-snippet"><strong>开局标题：</strong>${esc(save.opening_title)}</div>` : ""}
            <div class="pro-mcp-snippet">${esc(excerpt || "该酒馆存档未记录开场白原文。")}</div>
          `;
        } else {
          const legacyCount = asList(save.legacy_snapshots).length;
          const dates = formatRichText(save.important_dates);
          const metaParts = [
            cleanText(save.world_time) ? `世界时间 ${cleanText(save.world_time)}` : "",
            cleanText(save.current_location) ? `行至 ${cleanText(save.current_location)}` : "",
            save.relations_count != null ? `关联人物 ${save.relations_count} 位` : "",
            legacyCount ? `${legacyCount} 份功成归档` : "",
          ].filter(Boolean);
          panel.innerHTML = `${metaParts.length ? `<div class="pro-mcp-snippet">${esc(metaParts.join(" · "))}</div>` : ""}
            ${dates ? `<div class="pro-mcp-snippet"><strong>重要纪事：</strong>${esc(dates)}</div>` : ""}
            ${basenameText(save.chat_file) ? `<div class="pro-mcp-snippet"><strong>来源存档：</strong>${esc(basenameText(save.chat_file))}</div>` : ""}`;
        }
        return;
      }
      if (activeTab === "persona") {
        const anchors = asList(persona.continue_anchors).slice(0, 3).map(x => typeof x === "string" ? x : x?.text).filter(Boolean);
        panel.innerHTML = `
          ${persona.personality_core ? `<div class="pro-mcp-snippet"><strong>性格底色：</strong>${esc(persona.personality_core)}</div>` : ""}
          ${persona.speech_style ? `<div class="pro-mcp-snippet"><strong>说话风格：</strong>${esc(persona.speech_style)}</div>` : ""}
          ${anchors.length ? `<div class="pro-mcp-snippet"><strong>自动推进时的言行习惯：</strong>\n${anchors.map((a, i) => `${i + 1}. ${esc(a)}`).join("\n")}</div>` : ""}
          ${!persona.personality_core && !persona.speech_style && !anchors.length ? `<p class="quiet">尚未填写主角档案与演绎摘要。</p>` : ""}
        `;
      } else if (activeTab === "combat") {
        const skCount = asList(cs.skills).length;
        const eqCount = asList(cs.equipments).length;
        const ascCount = asList(cs.ascensions).length;
        panel.innerHTML = `<div class="pro-mcp-snippet">技能 ${skCount} 项 · 装备 ${eqCount} 件 · 登神 ${ascCount} 项 · 已绑定 ${asList(p.save_bindings).length} 个存档</div>
          ${audit.summary ? `<div class="pro-mcp-snippet"><strong>规则参考：</strong>${esc(audit.summary)}</div>` : ""}`;
      } else if (activeTab === "opening") {
        const text = cleanText(op.greeting_text);
        const excerpt = Array.from(text).length > 200 ? `${Array.from(text).slice(0, 200).join("")}…` : text;
        const beats = asList(op.arc_beats);
        panel.innerHTML = `
          <div class="pro-badge-row">
            <span class="pro-chip pro-chip--gold">${esc(op.base_official_name ? `改写自《${op.base_official_name}》` : (ORIGIN_LABELS[op.origin_mode] || "原创开场白"))}</span>
            <span class="pro-chip">主线骨架 ${beats.length} 阶段</span>
            <span class="pro-chip pro-chip--amber">公开 ${visCounts.public}</span>
            <span class="pro-chip pro-chip--blue">识货 ${visCounts.discerning}</span>
            <span class="pro-chip pro-chip--violet">隐秘 ${visCounts.hidden}</span>
          </div>
          ${partners.length ? `<div class="pro-mcp-snippet"><strong>同行伙伴（${partners.length}）：</strong>${esc(partners.map(x => x.name).filter(Boolean).join("、"))}</div>` : ""}
          <div class="pro-mcp-snippet">${esc(excerpt || "尚未撰写开场白正文。")}</div>
        `;
      } else {
        const journalBlocks = Object.values(JOURNAL).map(cfg => {
          const rows = asList(p[cfg.group]);
          return `<div class="pro-mcp-snippet"><strong>${esc(cfg.title)} · ${rows.length} 条</strong>
            ${rows.slice(0,3).map(row => `<div>${esc(row[cfg.heading])} · ${esc(cfg.states[row[cfg.key]]?.[0])}</div>`).join("")}</div>`;
        }).join("");
        panel.innerHTML = `${journalBlocks}<div class="pro-mcp-snippet">已绑定 ${asList(p.save_bindings).length} 个存档 · ${asList(p.build_plans).length} 份规划稿 · ${asList(p.legacy_snapshots).length} 份功成归档</div>`;
      }
    };

    for (const tab of card.querySelectorAll("[data-mcp-tab]")) {
      tab.addEventListener("click", () => {
        activeTab = tab.dataset.mcpTab;
        for (const t of card.querySelectorAll("[data-mcp-tab]")) {
          t.setAttribute("aria-selected", String(t.dataset.mcpTab === activeTab));
        }
        paintPanel();
      });
    }

    paintPanel();
    container.replaceChildren(card);
  }

  window.MingdingProtagonistParts.renderMcpCard = renderMcpCard;
})();
