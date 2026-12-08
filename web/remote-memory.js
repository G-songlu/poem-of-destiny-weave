/* 手机配对与旧 OC 灵感库。所有管理操作均通过本机服务完成。 */
(() => {
  "use strict";
  const phoneIcon = size => StudioIcons.icon("phone", size);
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
  async function getRemoteSession() {
    try {
      const response = await fetch("/api/studio/remote-session", {cache: "no-store"});
      if (!response.ok) return {isRemote: !local, readOnly: !local};
      const data = await response.json();
      const session = {isRemote: Boolean(data?.isRemote), readOnly: Boolean(data?.readOnly)};
      syncRemoteIndicators(session);
      return session;
    } catch {
      const fallback = {isRemote: !local, readOnly: !local};
      syncRemoteIndicators(fallback);
      return fallback;
    }
  }
  function syncRemoteIndicators(session) {
    if (typeof document === "undefined") return;
    const isRemote = Boolean(session?.isRemote);
    const readOnly = session?.readOnly !== false;
    const rootEl = document.documentElement;
    if (!isRemote) {
      rootEl.removeAttribute("data-remote-session");
      document.querySelectorAll(".remote-shortcut").forEach(el => {
        el.removeAttribute("data-remote-state");
      });
      document.querySelectorAll("[data-rm-nav-pill]").forEach(el => el.remove());
      return;
    }
    const mode = readOnly ? "readonly" : "writable";
    const label = readOnly ? "只读阅览" : "轻写已开放";
    rootEl.setAttribute("data-remote-session", mode);
    document.querySelectorAll(".remote-shortcut").forEach(el => {
      el.setAttribute("data-remote-state", mode);
      el.setAttribute("title", `手机随身阅读 · 当前：${label}`);
      el.setAttribute("aria-label", `手机随身阅读（当前：${label}）`);
    });
    const footer = document.querySelector(".mobile-nav-footer");
    if (footer) {
      let pill = footer.querySelector("[data-rm-nav-pill]");
      if (!pill) {
        pill = document.createElement("a");
        pill.className = "rm-nav-mode-pill";
        pill.dataset.rmNavPill = "";
        pill.href = "/?view=remote-memory&tab=remote";
        footer.append(pill);
      }
      pill.dataset.mode = mode;
      pill.innerHTML = `<i></i><span>${readOnly ? "手机 · 只读阅览" : "手机 · 轻写已开放"}</span>`;
    }
  }
  const fmtTime = seconds => seconds ? new Date(seconds * 1000).toLocaleTimeString("zh-CN", {hour:"2-digit",minute:"2-digit",hour12:false}) : "—";
  function fmtDateTime(iso) {
    if (!iso) return "";
    const date = new Date(iso);
    if (!Number.isFinite(date.getTime())) return "";
    const pad = num => String(num).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }
  function buildMotifResyncPrompt(freshness) {
    const untagged = Array.isArray(freshness?.untaggedCharacters) ? freshness.untaggedCharacters : [];
    const changed = Array.isArray(freshness?.changedCharacters) ? freshness.changedCharacters : [];
    const parts = [];
    if (untagged.length) {
      parts.push(`新增未归类原创角色：${untagged.map(item => item.ref ? `${item.name}（${item.ref}）` : item.name).join("、")}`);
    }
    if (changed.length) {
      parts.push(`设定已更新原创角色：${changed.map(item => item.ref ? `${item.name}（${item.ref}）` : item.name).join("、")}`);
    }
    const scope = parts.length ? parts.join("；") : "当前全部有正文的原创角色";
    return `请先读命定织谱的原创角色库与现有写作母题，重点查阅这些角色（${scope}）。结合新旧设定判断哪些角色适合归入已有母题、哪些需要新母题，然后更新母题和角色标签。`;
  }
  const badge = (content, active) => `<span class="rm-badge${active ? " on" : ""}"><i></i>${content}</span>`;
  function title(icon, heading, end = "") {
    return `<header class="rm-heading"><h2>${icon}${heading}</h2>${end}</header>`;
  }
  function action(key, label, extra = "") {
    return `<button type="button" class="studio-action" data-rm-action="${key}" ${extra}>${label}</button>`;
  }
  function localLink(url, label, esc, icon) {
    const resolved = new URL(url || "/", location.href);
    return url && resolved.origin === location.origin && /^(https?):$/.test(resolved.protocol)
      ? `<a class="studio-action" href="${esc(resolved.pathname + resolved.search)}">${icon}${esc(label)}</a>` : "";
  }

  async function mount(main, ctx) {
    const {route, esc, request} = ctx;
    const icon = StudioIcons.icon;
    if (route.get("tab") === "memory") {
      const target = new URL(location.href);
      target.searchParams.set("view", "preferences");
      location.replace(target);
      return;
    }
    StudioPage.title("手机随身阅读");
    main.innerHTML = StudioControls.pageBanner({title:"手机随身阅读",
      subtitle:"手机与电脑连上同一局域网，即可配对并翻阅档案与展板。"})
      + '<div class="rm-work" data-rm-panel="remote"></div><p class="rm-status" role="status" data-rm-status></p>';
    const api = (path, body, signal) => request("wo30/" + path, {body, signal});
    const root = main.querySelector(".rm-work");
    const status = main.querySelector("[data-rm-status]");
    let statusTimer;
    const message = text => {
      clearTimeout(statusTimer);
      status.textContent = text;
      statusTimer = setTimeout(() => { status.textContent = ""; }, 3200);
    };
    try {
      const session = await getRemoteSession();
      if (session.isRemote) {
        await renderPhoneSessionCard(root, {esc, icon, message, initialSession: session});
        return;
      }
      await remote(root, {api, esc, icon, message});
    } catch (error) {
      root.innerHTML = `<div class="rm-card"><p role="alert">${esc(error.message)}</p><a class="studio-action" href="/?view=remote-memory&amp;tab=remote">${icon("history",16)}重新读取</a></div>`;
    }
  }

  async function renderPhoneSessionCard(root, {esc, icon, message, initialSession}) {
    let session = initialSession || await getRemoteSession();
    function draw() {
      const writable = session.readOnly === false;
      const entries = [
        {
          icon: icon("spark", 18),
          title: "记一条灵感",
          desc: "打开灵感抽屉并直接弹出随手便笺框，收存机制脑洞或人设片段。",
          href: "/?view=lineage&tab=drawer&quickAdd=1",
          cta: "立即去记",
        },
        {
          icon: icon("compass", 18),
          title: "拨动风闻状态",
          desc: "在主控档案的慢燃风闻池中切换风闻阶段（决策台账仅限电脑端修改）。",
          href: "/?view=protagonist",
          cta: "前往主控档案",
        },
        {
          icon: icon("feather", 18),
          title: "管理个人长期偏好",
          desc: "增改删个人长期偏好与避雷事项，或启停偏好池总开关。",
          href: "/?view=preferences",
          cta: "前往创作准则",
        },
      ];
      root.innerHTML = `<div class="rm-phone-status-wrap">
        <section class="rm-card rm-phone-status-card" data-phone-mode="${writable ? "writable" : "readonly"}">
          ${title(phoneIcon(21), "当前手机权限状态", badge(writable ? "轻写已开放" : "只读阅览中", writable))}
          <p class="rm-phone-status-desc">${writable
            ? "电脑端已关闭「只读阅览锁」，现在可直接在手机使用以下 3 项轻操作；其余重编辑、导入导出与更新仍受保护、仅限电脑端操作。"
            : "当前处于「只读阅览」模式，可自由翻阅全站角色、主控、事件、战报与扩展。如需记灵感、拨风闻或改偏好，请先在电脑端解锁。"}</p>
          <div class="rm-phone-guide-box">
            <strong>如何切换手机权限？</strong>
            <p>在电脑端打开命定织谱，点击顶栏右侧的<strong>手机图标</strong>进入「手机随身阅读」，在右侧「访问权限」中关闭或开启<strong>「只读阅览锁」</strong>，再点下方按钮刷新即可生效。</p>
            <div class="rm-phone-guide-actions">
              <button type="button" class="studio-action" data-rm-refresh-session>${icon("history", 15)}刷新权限状态</button>
            </div>
          </div>
          <div class="rm-phone-actions" aria-label="手机轻写功能入口">
            ${entries.map(item => writable
              ? `<a class="rm-phone-action" href="${esc(item.href)}">
                  <span class="rm-phone-action-icon">${item.icon}</span>
                  <div class="rm-phone-action-copy">
                    <h3>${esc(item.title)}</h3>
                    <p>${esc(item.desc)}</p>
                  </div>
                  <span class="rm-phone-action-cta">${esc(item.cta)} ›</span>
                </a>`
              : `<div class="rm-phone-action is-locked" aria-disabled="true">
                  <span class="rm-phone-action-icon">${item.icon}</span>
                  <div class="rm-phone-action-copy">
                    <h3>${esc(item.title)}</h3>
                    <p>${esc(item.desc)}</p>
                  </div>
                  <span class="rm-phone-action-lock">关锁后可用</span>
                </div>`).join("")}
          </div>
          <p class="rm-phone-footnote">配对码刷新、已连设备管理与断开局域网服务请在电脑端操作。</p>
        </section>
      </div>`;
    }
    draw();
    root.addEventListener("click", async event => {
      const btn = event.target.closest("[data-rm-refresh-session]");
      if (!btn || btn.disabled) return;
      btn.disabled = true;
      try {
        session = await getRemoteSession();
        draw();
        message(session.readOnly === false ? "已同步：当前已开放手机轻写。" : "已同步：当前仍为只读阅览模式。");
      } catch {
        btn.disabled = false;
        message("刷新权限状态失败，请稍后重试。");
      }
    });
  }

  async function remote(root, {api, esc, icon, message}) {
    let state = await api("remote/status"), busy = false, revision = 0;
    const ips = () => state.interfaces || [];
    function draw() {
      const {enabled,readOnly,code,expiresAt,qrSvg,url,devices=[]} = state;
      const valid = enabled && code && expiresAt > Date.now()/1000;
      const selectedIp = root.querySelector("[name=ip]")?.value || state.ip;
      const net = `<label class="rm-field">电脑的局域网地址<select name="ip">${ips().length ? ips().map(ip =>
        `<option ${ip === selectedIp ? "selected" : ""}>${esc(ip)}</option>`).join("") : '<option value="">自动选择</option>'}</select></label>`;
      const qr = valid && qrSvg ? `<div class="rm-qr" data-rm-qr><img width="166" height="166" alt="手机配对二维码" src="data:image/svg+xml;charset=utf-8,${esc(encodeURIComponent(qrSvg))}"></div>` : "";
      const pair = enabled ? `<div class="rm-pairing">${qr}<div><p class="rm-kicker">一次性配对码</p><strong class="rm-code" data-rm-code>${valid ? esc(code) : "等待换码"}</strong>
        <p>${valid ? "有效至 " + fmtTime(expiresAt) + " · 仅限一台设备使用" : "配对码已使用或过期，请刷新后配对。"}</p>${action("refresh",icon("history",15)+"刷新配对码")}</div></div>
        <div class="rm-address"><span>手机浏览器地址</span><code>${esc(url)}</code></div>` :
        `<div class="rm-off"><span class="rm-phone-mark">${phoneIcon(46)}</span><div><h3>用手机翻阅档案与展板</h3><p>手机与电脑连上同一局域网，开启后扫码配对。</p></div></div>
          <div class="rm-start">${net}${action("start",phoneIcon(16)+"开启手机随身阅读")}</div>`;
      root.innerHTML = `<div class="rm-remote-grid"><section class="rm-card rm-pair">
        ${title(phoneIcon(21),"手机配对",badge(enabled ? "已开启" : "已关闭",enabled))}${pair}</section>
        <section class="rm-card rm-access">${title(icon("crest",21),"访问权限")}
        <div class="rm-lock"><div><h3>只读阅览锁</h3><p>${readOnly !== false ? "手机可以翻阅档案与展板。关闭只读阅览锁可开放三项轻操作。" : "手机可以记灵感便笺、拨风闻状态、增改删个人偏好及开关偏好池。"}</p></div>
        <button type="button" class="rm-switch" data-rm-action="lock" role="switch" aria-label="只读阅览锁" aria-checked="${readOnly !== false}" ${enabled ? "" : "disabled"}><i></i></button></div>
        <div class="rm-service"><div><h3>局域网服务</h3><p>${enabled ? "关闭后，手机将立即断开连接。" : "当前仅在这台电脑上使用。"}</p></div>
        ${enabled ? action("stop","立即关闭局域网服务") : ""}</div></section>
        <section class="rm-card rm-devices">${title(icon("panel",21),"已连接设备",`<span class="rm-count">${devices.length} 台</span>`)}
        ${devices.length ? devices.map(d => `<div class="rm-device">${phoneIcon(22)}<div><strong>${esc(d.ip)}</strong><small>${esc(d.ua)}</small></div><time>${fmtTime(d.loginAt)} 登录</time></div>`).join("") : '<p class="rm-empty">暂无已连接设备。配对成功的手机会列在这里。</p>'}
        ${enabled ? action("kick","踢出全部设备",devices.length ? "" : "disabled") : ""}</section></div>`;
      StudioControls.enhanceSelects(root);
    }
    draw();
    root.addEventListener("click", async event => {
      const btn = event.target.closest("[data-rm-action]");
      if (!btn || busy) return;
      const key = btn.dataset.rmAction;
      const body = key === "lock" ? {read_only: !state.readOnly} : key === "start" ? {ip:root.querySelector("[name=ip]").value} : {};
      busy = true; revision++; btn.disabled = true;
      try {
        state = await api("remote/" + key, body); draw();
        message(({start:"手机随身阅读已开启。",stop:"局域网服务已关闭。",refresh:"已换用新的配对码。",kick:"已断开全部设备。",lock:"手机访问权限已更新。"})[key]);
      } catch (error) { btn.disabled = false; message(error.message); }
      finally { busy = false; }
    });
    const timer = setInterval(async () => {
      if (!root.isConnected) return clearInterval(timer);
      if (busy || document.hidden || !state.enabled) return;
      const version = revision;
      try {
        const next = await api("remote/status");
        if (version !== revision || busy) return;
        if (JSON.stringify(next) !== JSON.stringify(state) || (state.code && state.expiresAt <= Date.now()/1000 && root.querySelector("[data-rm-qr]"))) {
          state = next; draw();
        }
      } catch (error) { if (version === revision) message(error.message); }
    }, 3500);
  }

  async function memory(root, {api, esc, icon, message}) {
    const [library, session] = await Promise.all([api("memory/library"), getRemoteSession()]);
    let characters = library.characters || [];
    const tiers = library.tierDistribution || [], themes = library.themes || [];
    let freshness = library.motifFreshness || null;
    const staticSkillCount = Number.isFinite(Number(library.staticSkillCharacterCount))
      ? Number(library.staticSkillCharacterCount)
      : characters.filter(c => c.hasStaticSkills && c.themes?.length).length;
    const combatSourceNote = staticSkillCount > 0
      ? `统计自含静态技能卡的 ${staticSkillCount} 位原创角色 · 对齐 canDLC 标签`
      : "当前原创库暂无静态技能卡";
    const stateBadges = {
      portrait_only: ["纯立绘档案 · 暂未写入文本设定", "portrait"],
      minimal_draft: ["独立试写草稿 · 设定待补充", "draft"],
      dynamic_build: ["动态技能卡 · 详阅档案查看", "dynamic"],
    };
    const max = Math.max(1,...tiers.map(t => t.count));
    const unplaced = characters.length - tiers.reduce((sum,tier) => sum + tier.count, 0);
    const tierName = tier => (["一","二","三","四","五","六","七"][tier-1] || tier) + "阶";
    const hasLevelValue = value => value != null && String(value).trim() !== "";
    const compareLevels = (a, b) => {
      const na = Number(a.level), nb = Number(b.level);
      if (Number.isFinite(na) && Number.isFinite(nb) && na !== nb) return na - nb;
      return String(a.level).localeCompare(String(b.level), "zh-CN", { numeric: true });
    };
    const countLevels = rows => {
      const map = new Map();
      for (const row of rows) {
        if (!hasLevelValue(row?.level)) continue;
        const key = String(row.level).trim();
        const prev = map.get(key);
        if (prev) prev.count += 1;
        else map.set(key, { level: row.level, count: 1 });
      }
      return [...map.values()].sort(compareLevels);
    };
    const knownTiers = new Set(tiers.map(t => t.tier));
    const tierLevelTotals = new Map();
    const levelGroups = [];
    for (const t of tiers) {
      const total = Number(t?.count) || 0;
      if (total <= 0) continue;
      let levels = [];
      let unleveledCount = 0;
      if (Array.isArray(t.levels)) {
        levels = t.levels
          .filter(item => item && hasLevelValue(item.level) && Number(item.count) > 0)
          .map(item => ({ level: item.level, count: Number(item.count) }))
          .sort(compareLevels);
        const leveledSum = levels.reduce((sum, item) => sum + item.count, 0);
        const hasExplicitUnleveled = t.unleveledCount != null && String(t.unleveledCount).trim() !== "" && Number.isFinite(Number(t.unleveledCount));
        unleveledCount = hasExplicitUnleveled
          ? Math.max(0, Number(t.unleveledCount))
          : Math.max(0, total - leveledSum);
      } else {
        const inTier = characters.filter(c => c.lifeTier === t.tier);
        levels = countLevels(inTier);
        const leveledSum = levels.reduce((sum, item) => sum + item.count, 0);
        unleveledCount = Math.max(0, total - leveledSum);
      }
      for (const item of levels) {
        const key = String(item.level).trim();
        tierLevelTotals.set(key, (tierLevelTotals.get(key) || 0) + item.count);
      }
      levelGroups.push({
        key: String(t.tier),
        heading: `${tierName(t.tier)} · 共 ${total} 位`,
        title: t.label || tierName(t.tier),
        levels,
        note: unleveledCount > 0
          ? (levels.length ? `另有 ${unleveledCount} 位仅标注层级、未写具体 Lv.` : `共 ${unleveledCount} 位仅标注层级、未写具体 Lv.`)
          : "",
      });
    }
    const untieredFromChars = countLevels(characters.filter(c => !knownTiers.has(c.lifeTier) && hasLevelValue(c.level)));
    const fallbackLevels = [];
    if (untieredFromChars.length) {
      fallbackLevels.push(...untieredFromChars);
    } else if (Array.isArray(library.levelDistribution)) {
      for (const item of library.levelDistribution) {
        if (!item || !hasLevelValue(item.level) || Number(item.count) <= 0) continue;
        const key = String(item.level).trim();
        const extra = Number(item.count) - (tierLevelTotals.get(key) || 0);
        if (extra > 0) fallbackLevels.push({ level: item.level, count: extra });
      }
      fallbackLevels.sort(compareLevels);
    }
    if (fallbackLevels.length) {
      const extraTotal = fallbackLevels.reduce((sum, item) => sum + item.count, 0);
      levelGroups.push({
        key: "untiered",
        heading: `未归入层级 · 共 ${extraTotal} 位`,
        title: "未归入 1–7 阶但标注了具体等级的角色",
        levels: fallbackLevels,
        note: "",
      });
    }
    const levelDistributionHtml = levelGroups.length
      ? `<div data-rm-level-groups style="display:grid;gap:.55rem;margin-top:.6rem">${levelGroups.map(group =>
        `<div data-rm-tier-group="${esc(group.key)}" title="${esc(group.title)}" style="padding:.5rem .65rem;border:1px solid var(--destiny-hairline);border-radius:var(--destiny-radius-compact,6px);background:color-mix(in srgb,var(--destiny-surface) 52%,transparent)">
          <div style="display:flex;align-items:baseline;justify-content:space-between;gap:.5rem;color:var(--destiny-heading);font-weight:650;font-size:.83rem"><span>${esc(group.heading)}</span></div>
          ${group.levels.length ? `<div class="rm-tags" style="margin-top:.4rem">${group.levels.map(x => `<span>Lv.${esc(x.level)} · ${esc(x.count)} 位</span>`).join("")}</div>` : ""}
          ${group.note ? `<p class="rm-chart-note" style="margin:.35rem 0 0">${esc(group.note)}</p>` : ""}
        </div>`).join("")}</div>`
      : '<p class="rm-empty" style="margin-top:.55rem">暂无等级记录</p>';
    let motifs = library.motifs || [];
    let selectedMotif = "";
    function cloud(rows) {
      return rows.slice(0,8).map((t,i) => `<span class="${i<2 ? "often" : ""}">${esc(t.name)} <small>×${esc(t.count)}</small></span>`).join("") || '<p class="rm-empty">暂无记录</p>';
    }
    root.innerHTML = `<div class="rm-memory-grid">
      <section class="rm-card">${title(icon("crest",20),"生命层级分布",`<span class="rm-count">${characters.length} 位角色</span>`)}
      <div class="rm-chart">${tiers.map(t => `<div title="${esc(t.label)} · ${esc(t.count)} 位"><strong>${esc(t.count)}</strong><i style="--height:${Math.max(1, Math.round(58 * t.count / max))}px"></i><small>${tierName(t.tier)}</small></div>`).join("")}</div>
      ${unplaced > 0 ? `<p class="rm-chart-note">另有 ${unplaced} 位角色尚无层级记录。</p>` : ""}
      <details class="rm-fold"><summary>查看等级分布</summary>${levelDistributionHtml}</details></section>
      <section class="rm-card">${title(icon("spark",20),"机制与写作母题",!session.isRemote ? action("motifs",icon("pencil",14)+"管理母题") : "")}
        <div class="rm-theme-block"><div class="rm-theme-head"><h3>${icon("battle",15)}战斗机制</h3><p class="rm-theme-note">${esc(combatSourceNote)}</p></div><div class="rm-tags rm-themes">${cloud(themes)}</div></div>
        <div class="rm-theme-block"><div class="rm-theme-head"><h3>${icon("feather",15)}写作母题</h3><p class="rm-theme-note rm-motif-freshness" data-motif-freshness></p></div><div class="rm-tags rm-themes rm-motif-tags" data-motif-list></div><div class="rm-motif-stale-slot" data-motif-stale-slot></div></div></section>
      <section class="rm-card rm-compare">${title(icon("compare",20),"角色定位防撞车")}
      ${StudioPrompt.card({title:"和聊天助手一起查重", description:"说说新角色是谁、要达成什么，以及你最想保留的特色。助手会对照原创角色与写作母题，给出拉开差异的办法。", label:"复制查重委托口令", prompt:"请查阅命定织谱的原创角色档案与写作母题，帮我检查下面的新角色构思。指出最接近的已有角色、重合在哪几处，并给出保留核心创意的区分办法。我的新角色构思是：［在此补充］"})}
      <details class="rm-fold" data-quick-check><summary>网页快速关键词自查</summary><form class="rm-compare-form"><label class="rm-field rm-concept">一句话角色构思<input name="concept" maxlength="500" placeholder="你想写一个怎样的人？"></label><label class="rm-field">种族<input name="race" placeholder="输入种族" maxlength="120"></label>
      <label class="rm-field">生命层级<select name="lifeTier"><option value="">不限层级</option>${tiers.map(t => `<option value="${esc(t.tier)}">${tierName(t.tier)} · ${esc(t.label)}</option>`).join("")}</select></label>
      <label class="rm-field">关键词 / 战斗风格<input name="keywords" placeholder="如形态切换、护盾" maxlength="500"></label><button type="submit" class="primary">检测重合度</button></form>
      <div data-rm-matches aria-live="polite"><p class="rm-empty">写下新角色的构思，即可查看与哪些旧角色接近。</p></div></details></section>
      <details class="rm-card rm-archive"><summary>${icon("book",19)}已收录的原创角色 <span class="rm-count">${characters.length} 位</span></summary>
      <div class="rm-roster"></div></details></div>`;
    const form = root.querySelector(".rm-compare-form"), results = root.querySelector("[data-rm-matches]");
    StudioControls.enhanceSelects(root);
    form.hasDraft = () => [...new FormData(form).values()].some(value => String(value).length > 0);
    let pending;
    const roster = root.querySelector(".rm-roster");
    const freshnessEl = root.querySelector("[data-motif-freshness]");
    const staleSlot = root.querySelector("[data-motif-stale-slot]");

    function paintFreshness() {
      if (freshnessEl) {
        const lastStamp = fmtDateTime(freshness?.lastUpdatedAt);
        const tagged = Number(freshness?.taggedCount) || 0;
        const proseTotal = Number(freshness?.proseCharacterCount) || 0;
        const skipped = Number(freshness?.skippedPortraitOnlyCount) || 0;
        if (!motifs.length && !lastStamp) {
          freshnessEl.textContent = "尚未归纳";
          freshnessEl.removeAttribute("title");
        } else {
          const timePart = lastStamp ? `上次归纳：${lastStamp}` : "尚未归纳";
          const coverPart = proseTotal > 0 ? `已覆盖 ${tagged}/${proseTotal} 位有正文原创角色` : "暂无有正文原创角色";
          freshnessEl.textContent = `${timePart} · ${coverPart}`;
          if (skipped > 0) freshnessEl.title = `另有 ${skipped} 位纯立绘档案壳未计入母题统计`;
          else freshnessEl.removeAttribute("title");
        }
      }
      if (!staleSlot) return;
      if (!freshness?.isStale) {
        staleSlot.replaceChildren();
        return;
      }
      const untagged = Array.isArray(freshness.untaggedCharacters) ? freshness.untaggedCharacters : [];
      const changed = Array.isArray(freshness.changedCharacters) ? freshness.changedCharacters : [];
      const lines = [];
      if (untagged.length) {
        lines.push(`<li><strong>新增未归类 OC（${untagged.length}）</strong><span>${esc(untagged.map(item => item.name).join("、"))}</span></li>`);
      }
      if (changed.length) {
        lines.push(`<li><strong>设定已更新 OC（${changed.length}）</strong><span>${esc(changed.map(item => item.name).join("、"))}</span></li>`);
      }
      const resyncPrompt = buildMotifResyncPrompt(freshness);
      staleSlot.innerHTML = `<div class="rm-motif-stale-banner" data-motif-stale role="region" aria-label="写作母题待重梳提醒">
        <div class="rm-motif-stale-head">
          <strong>${icon("spark", 15)}写作母题有新角色或正文变动待同步</strong>
          <button type="button" class="studio-action rm-motif-resync-btn" data-rm-copy-resync>${icon("feather", 14)}复制助手重梳口令</button>
        </div>
        ${lines.length ? `<ul class="rm-motif-stale-list">${lines.join("")}</ul>` : ""}
        <p class="rm-motif-stale-status" data-rm-resync-status role="status" aria-live="polite"></p>
        <div class="rm-motif-stale-fallback" data-rm-resync-fallback hidden></div>
      </div>`;
      const copyBtn = staleSlot.querySelector("[data-rm-copy-resync]");
      const statusEl = staleSlot.querySelector("[data-rm-resync-status]");
      const fallbackEl = staleSlot.querySelector("[data-rm-resync-fallback]");
      let timer;
      copyBtn?.addEventListener("click", async () => {
        clearTimeout(timer);
        const originalHtml = copyBtn.dataset.originalHtml ?? copyBtn.innerHTML;
        copyBtn.dataset.originalHtml = originalHtml;
        try {
          await StudioControls.copyText(resyncPrompt);
          copyBtn.dataset.copied = "true";
          copyBtn.textContent = "已复制重梳口令";
          if (fallbackEl) {
            fallbackEl.hidden = true;
            fallbackEl.replaceChildren();
          }
          if (statusEl) {
            statusEl.textContent = "已复制重梳口令，粘贴到聊天发送给助手即可更新写作母题。";
            statusEl.dataset.tone = "success";
          }
          message("已复制助手重梳口令。");
          timer = setTimeout(() => {
            delete copyBtn.dataset.copied;
            copyBtn.innerHTML = originalHtml;
          }, 2200);
        } catch {
          delete copyBtn.dataset.copied;
          copyBtn.innerHTML = originalHtml;
          if (statusEl) {
            statusEl.textContent = "当前浏览器未允许自动复制，口令已选中，按 Ctrl+C 复制即可。";
            statusEl.dataset.tone = "warn";
          }
          if (fallbackEl) {
            fallbackEl.hidden = false;
            const field = document.createElement("textarea");
            field.readOnly = true;
            field.rows = 3;
            field.setAttribute("aria-label", "助手重梳写作母题口令");
            field.value = resyncPrompt;
            fallbackEl.replaceChildren(field);
            field.focus({ preventScroll: true });
            field.select();
          }
        }
      });
    }

    function paintMotifs() {
      if (!motifs.some(m => m.name === selectedMotif)) selectedMotif = "";
      const members = name => characters.filter(c => c.writingThemes.includes(name));
      root.querySelector("[data-motif-list]").innerHTML = motifs.map(m =>
        `<button type="button" class="studio-action rm-motif-btn" data-filter="${esc(m.name)}" aria-pressed="${selectedMotif===m.name}" title="${esc(m.description || m.name)}">${icon("spark",13)}<span>${esc(m.name)}</span><small class="rm-motif-count">${members(m.name).length}</small></button>`
      ).join("") || StudioPrompt.card({
        title: "初次归纳母题",
        description: "请聊天助手通读原创角色库，从有正文的角色里归纳反复出现的写作母题。",
        prompt: "请读取命定织谱的原创角色库，从有正文的原创角色中找出反复出现的写作母题，为每类给出名称、说明与归类理由，然后用命定织谱记录母题并给角色加上对应标签。",
      });
      paintFreshness();
      const visible = selectedMotif ? members(selectedMotif) : characters;
      roster.innerHTML = visible.map(c => {
        const stateInfo = stateBadges[c.profileState];
        const summary = [c.race, c.profession].filter(Boolean).join(" · ");
        return `<article class="rm-roster-card" data-profile-state="${esc(c.profileState || "complete")}">
          <div class="rm-roster-head"><h3>${esc(c.name)}</h3></div>
          ${stateInfo ? `<span class="rm-profile-pill" data-state="${esc(stateInfo[1])}">${esc(stateInfo[0])}</span>` : ""}
          ${summary ? `<p class="rm-roster-summary">${esc(summary)}</p>` : ""}
          ${c.writingThemes.length ? `<small class="rm-roster-detail">写作母题　${esc(c.writingThemes.join("、"))}</small>` : ""}
          ${c.skills?.length ? `<small class="rm-roster-detail">代表技能　${esc(c.skills.slice(0,3).map(s=>s.name).join("、"))}</small>` : ""}
          <div class="rm-roster-foot">${localLink(c.url,"查看角色",esc,icon("book",14))}</div>
        </article>`;
      }).join("") || '<p class="rm-empty">暂无符合条件的角色。</p>';
      root.querySelector(".rm-archive .rm-count").textContent = selectedMotif ? selectedMotif + " · " + visible.length + " 位" : visible.length + " 位";
    }
    paintMotifs();
    root.querySelector("[data-motif-list]").onclick = event => {
      const button = event.target.closest("[data-filter]");
      if (!button) return;
      selectedMotif = selectedMotif === button.dataset.filter ? "" : button.dataset.filter;
      paintMotifs();
      const archive = roster.closest("details");
      archive.open = true;
      archive.scrollIntoView({block:"nearest"});
    };
    const manage = root.querySelector('[data-rm-action="motifs"]');
    if (manage) manage.onclick = () => {
      const dialog = document.createElement("dialog");
      dialog.className = "studio-glass-dialog rm-editor";
      dialog.setAttribute("aria-label","管理写作母题");
      dialog.innerHTML = `<header class="rm-heading"><h2>管理写作母题</h2><button type="button" data-close>关闭</button></header>
        <p>在这里微调分类与角色标签。需要重读整批原创角色、重新归类时，请交给聊天助手。</p><form data-category><label class="rm-field">母题分类<select name="category"></select></label>
        <label class="rm-field">名称<input name="name" required maxlength="120"></label>
        <label class="rm-field">说明<textarea name="description" maxlength="4000"></textarea></label>
        <div class="rm-editor-actions"><button type="button" data-remove>删除分类</button><button type="submit" class="primary">保存分类</button></div></form>
        <form data-tagging><h3>给原创角色归类</h3><label class="rm-field">角色<select name="character">${characters.map(c => `<option value="${esc(c.dossierId || c.sourceRef)}">${esc(c.name)}</option>`).join("")}</select></label>
        <fieldset><legend>写作母题</legend><div data-options></div></fieldset><button class="primary" type="submit">保存角色标签</button></form><p role="status"></p>`;
      document.body.append(dialog);
      const category = dialog.querySelector("[data-category]"), tagging = dialog.querySelector("[data-tagging]");
      const select = category.elements.category, remove = category.querySelector("[data-remove]");
      function showCategory() {
        const m = motifs.find(item => item.id === select.value);
        category.elements.name.value = m?.name || "";
        category.elements.description.value = m?.description || "";
        remove.hidden = !m;
        remove.textContent = "删除分类";
        delete remove.dataset.confirm;
      }
      function showTags() {
        const c = characters.find(c => (c.dossierId || c.sourceRef) === tagging.elements.character.value);
        tagging.querySelector("[data-options]").innerHTML = motifs.map(m => `<label><input type="checkbox" value="${esc(m.name)}" ${c?.writingThemes.includes(m.name) ? "checked" : ""}>${esc(m.name)}</label>`).join("") || "先在上方新建分类。";
        tagging.querySelector("[type=submit]").disabled = !c || !motifs.length;
      }
      function refresh(id) {
        select.innerHTML = '<option value="">新建母题</option>' + motifs.map(m => `<option value="${esc(m.id)}">${esc(m.name)}</option>`).join("");
        select.value = id || "";
        StudioControls.enhanceSelects(dialog);
        StudioControls.syncSelect(select);
        showCategory(); showTags();
      }
      async function save(action, body) {
        if (dialog.dataset.saving) return;
        dialog.dataset.saving = "true";
        category.inert = tagging.inert = true;
        try {
          const state = await api("memory/" + action, body);
          try {
            const latest = await api("memory/library");
            motifs = latest.motifs || state.motifs || [];
            characters = latest.characters || characters;
            freshness = latest.motifFreshness || freshness;
          } catch {
            motifs = state.motifs;
            characters.forEach(c => { c.writingThemes = [...new Set([...(state.characterMotifs[c.dossierId] || []), ...(state.characterMotifs[c.sourceRef] || [])])]; });
          }
          paintMotifs();
          refresh(action === "upsert_motif" ? motifs.find(m=>m.name===body.name.trim())?.id : select.value);
          dialog.querySelector("[role=status]").textContent = "已保存。";
        } catch(error) { dialog.querySelector("[role=status]").textContent = error.message; }
        finally { delete dialog.dataset.saving; category.inert = tagging.inert = false; }
      }
      select.onchange = showCategory;
      tagging.elements.character.onchange = showTags;
      category.onsubmit = event => {
        event.preventDefault();
        save("upsert_motif",{...(select.value ? {motifId:select.value} : {}), name:category.elements.name.value,description:category.elements.description.value});
      };
      remove.onclick = () => {
        if (remove.dataset.confirm) return save("delete_motif",{motifId:select.value});
        remove.dataset.confirm = "true"; remove.textContent = "确认删除分类和对应标签";
      };
      tagging.onsubmit = event => {
        event.preventDefault();
        save("tag_character_motifs",{characterRef:tagging.elements.character.value, motifs:[...tagging.querySelectorAll("input:checked")].map(i=>i.value),mode:"replace"});
      };
      dialog.querySelector("[data-close]").onclick = () => dialog.close();
      dialog.addEventListener("close",()=>dialog.remove(),{once:true});
      dialog.showModal(); refresh();
    };
    let debounce;
    form.oninput = form.onchange = () => {
      pending?.abort();
      clearTimeout(debounce);
      debounce = setTimeout(() => form.requestSubmit(), 350);
    };
    form.addEventListener("submit", async event => {
      event.preventDefault();
      pending?.abort();
      const controller = new AbortController();
      pending = controller;
      clearTimeout(debounce);
      const body = Object.fromEntries(new FormData(form));
      if (!Object.values(body).some(value => value.trim())) {
        results.textContent = "请先写下构思，或填写一个想对照的条件。";
        return;
      }
      results.textContent = "正在与已收录角色对照…";
      try {
        const {matches} = await api("memory/compare", body, controller.signal);
        if (controller.signal.aborted) return;
        results.innerHTML = matches.map(m => `<article class="rm-match">
          <div class="rm-score"><b>${esc(m.score)}</b><small>相似度 %</small></div>
          <div><h3>${esc(m.name)}</h3><div class="rm-tags">${Object.entries(m.dimensions).map(([key, values]) =>
            `<span>${esc(key)} · ${esc(values.join("、"))}</span>`).join("")}</div>
          <p>${esc(m.suggestion)}</p></div>${localLink(m.url,"查看角色",esc,icon("book",14))}</article>`).join("")
          || '<p class="rm-empty">已收录角色中尚未找到相同的定位线索。</p>';
      } catch (error) { if (!controller.signal.aborted) results.textContent = error.message; }
    });
  }

  async function inbox(root, {api, esc, icon, message, session, onChange}) {
    let state = await api("memory/preference");
    const canEdit = !session.isRemote || !session.readOnly;
    root.innerHTML = `<section class="rm-card rm-prefs" aria-labelledby="rm-pool-title">
      <header class="rm-heading"><h2 id="rm-pool-title">${icon("feather",20)}个人长期偏好与避雷池</h2>
        <div class="rm-pool-tools"><span data-rm-pool-label></span><button type="button" role="switch"
         class="rm-switch" aria-label="个人长期偏好与避雷池总开关" data-rm-action="toggle-pool"
         ${canEdit ? "" : "disabled"}><i></i></button></div></header>
      <p>开启后，池内每一条偏好和避雷事项都会用于后续创作。平时在聊天中提及的长期口味与避雷，助手会自动按需记入此池；也可在此手动增改。</p>
      <p class="rm-pool-priority">单项目豁免 <span aria-hidden="true">›</span><span class="sr-only"> 优先于 </span>个人长期偏好池 <span aria-hidden="true">›</span><span class="sr-only"> 优先于 </span>系统内置通用准则</p>
      ${canEdit ? action("add", icon("plus",16)+"添加偏好") : '<p class="rm-remote-notice">手机当前为只读阅览。在电脑端点击顶栏手机图标，关闭「只读阅览锁」后刷新即可编辑。<a href="/?view=remote-memory&amp;tab=remote">查看手机权限 ›</a></p>'}
      <div data-rm-preferences></div><div data-rm-summary></div></section>`;
    const prefList = root.querySelector("[data-rm-preferences]");
    const toggle = root.querySelector('[data-rm-action="toggle-pool"]');
    function paintPrefs() {
      toggle.setAttribute("aria-checked", String(state.poolEnabled));
      root.querySelector("[data-rm-pool-label]").textContent = state.poolEnabled ? "已生效" : "已暂停";
      prefList.innerHTML = state.preferences.map(pref => {
        const isEnabled = pref.enabled !== false;
        return `<article data-rm-pref="${esc(pref.id)}" data-enabled="${isEnabled}" class="rm-pref">
        <div><div style="display:flex;align-items:center;gap:.55rem;flex-wrap:wrap"><h3>${esc(pref.title)}</h3><span class="rm-badge${isEnabled ? " on" : ""}" data-rm-pref-state><i></i>${isEnabled ? "已启用" : "已停用"}</span></div><p>${esc(pref.content)}</p></div>
        ${canEdit ? `<div class="rm-pref-tools"><button type="button" class="rm-switch" data-rm-action="toggle-item" role="switch" aria-label="启用「${esc(pref.title)}」" aria-checked="${isEnabled}"><i></i></button>${action("edit","编辑")}${action("delete","删除")}</div>` : ""}</article>`;
      }).join("")
        || '<p class="rm-empty">把希望长期沿用的写作习惯或避雷事项记在这里。</p>';
      root.querySelector("[data-rm-summary]").innerHTML = state.summary
        ? StudioPrompt.button("复制生效偏好摘要", state.summary) : "";
    }
    paintPrefs();
    async function save(path, body) {
      state = await api(path, body);
      paintPrefs();
      onChange?.(state);
    }
    function editor(pref) {
      const dialog = document.createElement("dialog");
      dialog.className = "studio-glass-dialog rm-editor";
      dialog.setAttribute("aria-labelledby","rm-editor-title");
      dialog.innerHTML = `<form><header class="rm-heading"><h2 id="rm-editor-title">${pref ? "编辑偏好" : "添加偏好"}</h2><button type="button" data-close>关闭</button></header>
        <label class="rm-field">标题<input name="title" required maxlength="120" value="${esc(pref?.title || "")}"></label>
        <label class="rm-field">偏好或避雷事项<textarea name="content" rows="4" required maxlength="4000">${esc(pref?.content || "")}</textarea></label>
        <label style="display:flex;align-items:center;gap:.5rem;margin-top:.7rem;font-size:.86rem;color:var(--destiny-text)"><input type="checkbox" name="enabled" ${pref?.enabled === false ? "" : "checked"}> 启用本条偏好（停用后暂不写入助手上下文）</label>
        <div class="rm-editor-actions"><button class="primary" type="submit">保存偏好</button></div>
        <p role="status"></p></form>`;
      document.body.append(dialog);
      dialog.showModal();
      dialog.addEventListener("close", () => dialog.remove(), {once:true});
      dialog.querySelector("[data-close]").onclick = () => dialog.close();
      const editForm = dialog.querySelector("form");
      editForm.onsubmit = async event => {
        event.preventDefault();
        if (editForm.inert) return;
        const fields = {
          title: editForm.elements.title.value,
          content: editForm.elements.content.value,
          enabled: Boolean(editForm.elements.enabled?.checked),
        };
        editForm.inert = true;
        try {
          await save("memory/preference", {...fields, ...(pref && {id:pref.id})});
          dialog.close();
          message("偏好已保存。");
        } catch (error) { dialog.querySelector("[role=status]").textContent = error.message; }
        finally { editForm.inert = false; }
      };
    }
    root.addEventListener("click", async event => {
      const button = event.target.closest("[data-rm-action]");
      if (!button || !canEdit || button.disabled) return;
      const key = button.dataset.rmAction;
      const id = button.closest("[data-rm-pref]")?.dataset.rmPref;
      const pref = state.preferences.find(item => item.id === id);
      if (key === "edit" || key === "add") return editor(pref);
      if (key === "delete" && !button.dataset.confirm) {
        button.dataset.confirm = "true";
        button.textContent = "确认删除";
        return;
      }
      button.disabled = true;
      try {
        if (key === "delete") {
          await save("memory/preference/delete", {id});
          message("偏好已删除。");
        } else if (key === "toggle-item" && pref) {
          const nextEnabled = pref.enabled === false;
          await save("memory/preference", {id: pref.id, enabled: nextEnabled});
          message(nextEnabled ? `已启用「${pref.title}」。` : `已停用「${pref.title}」。`);
        } else if (key === "toggle-pool") {
          await save("memory/preference/toggle", {poolEnabled:!state.poolEnabled});
          message(state.poolEnabled ? "偏好池已开启。" : "偏好池已暂停。");
        }
      } catch (error) { message(error.message); }
      finally { button.disabled = false; }
    });
    return state;
  }

  const readerHosts = new WeakSet();
  function reader({main,route,view,dossierId,esc,cabinetIcon:icon}) {
    const cabinet = ["events","build"].includes(view);
    const sheetViews = ["characters","events","build","expansions","protagonist","home","report"];
    if (!(cabinet || sheetViews.includes(view) || route.has("sourceRef") || dossierId)) return;
    if (readerHosts.has(main)) return;
    readerHosts.add(main);
    const narrow = matchMedia("(max-width: 767px)");
    const host = document.createElement("div");
    host.className = "rm-reader-tools";
    host.innerHTML = `<button data-rm-reader-toggle type="button" aria-label="章节速跳与阅读字号" aria-haspopup="dialog" aria-expanded="false">${icon("book",22)}</button>
      <dialog class="studio-glass-dialog rm-reader" data-rm-reader aria-labelledby="rm-reader-title"><header class="rm-heading"><h2 id="rm-reader-title">${icon("book",20)}章节速跳</h2><button type="button" data-reader-close aria-label="关闭阅读设置">关闭</button></header>
      <div class="rm-chapters"></div><div class="rm-font"><strong>阅读字号</strong><div>${[["compact","紧凑"],["medium","中"],["large","大"]].map(([k,name])=>`<button type="button" data-rm-size="${k}">${name}</button>`).join("")}</div></div>
      <button type="button" class="studio-action" data-reader-top>↑ 回到顶部</button></dialog>`;
    const btn=host.querySelector("[data-rm-reader-toggle]"), dialog=host.querySelector("dialog");
    let scope=null, selected="medium", headings=[];
    try { selected=localStorage.getItem("wo30-reader-size") || selected; } catch {}
    function font(size) {
      selected=["compact","medium","large"].includes(size) ? size : "medium";
      if (scope) scope.dataset.rmFont = selected;
      for (const b of dialog.querySelectorAll("[data-rm-size]")) b.setAttribute("aria-pressed",String(b.dataset.rmSize===selected));
    }
    function sync() {
      let target = null;
      if (narrow.matches && !document.documentElement.classList.contains("codex-focus-mode")) {
        const currentRoute = typeof location === "object" ? new URLSearchParams(location.search || "") : route;
        const currentView = currentRoute.get("view") || view;
        const hasSourceRef = currentRoute.has("sourceRef") || route.has("sourceRef");
        const isCabinet = ["events","build"].includes(currentView);
        const proReader = document.querySelector(".pro-dialog[open]:has(.pro-preview-reader)");
        const codexSheet = document.querySelector('.codex-sheet-dialog[open]:not(:has([data-sheet-body][aria-busy="true"]))');
        if (proReader) target = proReader;
        else if (codexSheet) target = codexSheet;
        else if (isCabinet) target = main.querySelector('.cabinet-sheet[open]:not(:has(.cabinet-sheet-main[aria-busy="true"]))');
        else if (currentView === "protagonist") target = main;
        else if (hasSourceRef) target = main.querySelector(".source-reader") ? main : null;
        else if (["manuscript","combat","graph"].includes(currentView)) target = main;
      }
      if (scope!==target) {
        if (dialog.open) dialog.close();
        if (scope) delete scope.dataset.rmFont;
        scope=target;
      }
      if (scope) {
        const parent=scope.matches("dialog") ? scope : document.body;
        if (host.parentNode!==parent) parent.append(host);
        font(selected);
      } else if (host.isConnected) host.remove();
      document.body.classList.toggle("rm-reading-active",Boolean(scope));
    }
    narrow.addEventListener("change",sync);
    const observer=new MutationObserver(sync);
    observer.observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:["open","aria-busy"]});
    sync();
    btn.onclick=()=>{
      const area=scope.querySelector(".cabinet-sheet-main, [data-sheet-body]") || scope;
      headings=[...area.querySelectorAll("h2,h3,h4,h5,h6")].filter(el=>el.getClientRects().length && !el.closest(".rm-reader-tools,nav,dialog:not([open])") && el.textContent.trim());
      dialog.querySelector(".rm-chapters").innerHTML=headings.length ? headings.map((h,i)=>`<button type="button" data-rm-jump="${i}">${esc(h.textContent.trim())}<span aria-hidden="true">›</span></button>`).join("") : '<p class="rm-empty">本页仅有一个章节。</p>';
      dialog.showModal();StudioControls.enhanceSelects(dialog);btn.setAttribute("aria-expanded","true");
    };
    dialog.addEventListener("close",()=>btn.setAttribute("aria-expanded","false"));
    dialog.addEventListener("click",event=>{
      const el=event.target.closest("button");
      if (!el) {if(event.target===dialog){const r=dialog.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)dialog.close();}return;}
      if (el.hasAttribute("data-reader-close")) return dialog.close();
      if (el.dataset.rmSize) {
        font(el.dataset.rmSize);
        try {localStorage.setItem("wo30-reader-size",selected);} catch {}
        return;
      }
      dialog.close();
      const target=headings[Number(el.dataset.rmJump)];
      if (target) {
        const source = target.closest(".source-reading-content");
        if (source) {
          const index = [...source.querySelectorAll(".source-reading-section > :is(h2,h3,h4,h5,h6)")].indexOf(target);
          const jump = source.closest(".source-reader")?.querySelector(".source-jump");
          if (jump && index >= 0) {
            jump.selectedIndex = index + 1;
            jump.dispatchEvent(new Event("change"));
            return;
          }
        }
        target.tabIndex=-1; target.focus({preventScroll:true});target.scrollIntoView({block:"start"});
      } else if (scope.matches("dialog")) {
        for(const area of [scope,...scope.querySelectorAll(".cabinet-sheet-main,.cabinet-sheet-body,.codex-sheet-scroll,.pro-dialog-body")]) area.scrollTop=0;
      } else window.scrollTo(0,0);
    });
  }
  StudioExtensions.registerView("remote-memory",mount);
  window.StudioMemory = {inbox, memory, getRemoteSession, syncRemoteIndicators};
  StudioExtensions.onAfterRender(reader);
})();
