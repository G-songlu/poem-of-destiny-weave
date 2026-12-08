(function () {
  "use strict";

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null && text !== "") node.textContent = text;
    return node;
  }

  function safeLocalHref(url) {
    if (!url) return "";
    try {
      const target = new URL(url, location.href);
      if (!["http:", "https:"].includes(target.protocol) || target.pathname !== "/"
          || (target.origin !== location.origin && target.hostname !== "127.0.0.1")) return "";
      return target.pathname + target.search + target.hash;
    } catch {
      return "";
    }
  }

  function localLink(url, label) {
    const href = safeLocalHref(url);
    if (!href) return null;
    const link = element("a", "studio-action", label);
    link.prepend(icon("external"));
    link.href = href;
    return link;
  }

  const svgNS = "http://www.w3.org/2000/svg";
  const hash = "#character-relations";

  function icon(name) {
    const template = document.createElement("template");
    template.innerHTML = StudioIcons.icon(name, 20, "relation-icon");
    return template.content.firstElementChild;
  }

  function evidenceFloor(source, edge) {
    const raw = source?.floor ?? source?.messageFloor ?? source?.chatFloor ?? edge?.floor;
    if (raw == null || raw === "") return null;
    const num = Number(raw);
    return Number.isFinite(num) && num >= 0 ? num : String(raw).trim() || null;
  }

  function evidenceButtonLabel(source, edge) {
    const src = source || {};
    const kind = String(src.evidenceKind || edge?.evidenceKind || "").trim().toLowerCase();
    const floor = evidenceFloor(src, edge);
    if (kind === "database_entry") return "打开数据库条目";
    if (kind === "save_stat") {
      return floor != null ? `查看存档状态（第 ${floor} 楼）` : "查看存档状态";
    }
    if (src.kind === "save" || src.kind === "protagonist_save") {
      return floor != null ? `查看存档状态（第 ${floor} 楼）` : "查看存档状态";
    }
    return {
      worldbook: "打开世界书原条目",
      draft: "打开对应编辑稿",
      protagonist: "打开主控编辑稿",
    }[src.kind] || "";
  }

  function sourceLabel(source) {
    if (!source) return "";
    if (source.kind === "protagonist_save") return source.sourceFile || "存档记录";
    if (source.kind === "protagonist") return source.sourceLabel || "主控编辑稿";
    if (source.kind === "worldbook") return `${source.sourceFile || ""}《${source.title || source.name || ""}》`;
    if (source.kind === "save") {
      const floor = evidenceFloor(source);
      if (source.evidenceKind === "database_entry") {
        return `${source.sourceFile || "存档数据库"} · 数据库条目`;
      }
      if (floor != null) {
        return `${source.sourceFile || "存档记录"} · 第 ${floor} 楼${source.swipe != null ? ` · 滑选 ${source.swipe}` : ""}`;
      }
      return `${source.sourceFile || "存档记录"}${source.line != null ? ` · 第 ${source.line} 行` : ""}${source.swipe != null ? ` · 滑选 ${source.swipe}` : ""}`;
    }
    return `${source.sourceLabel || "本地编辑稿"} · ${source.branchId || "main"}${source.versionId ? ` · ${source.versionId}` : source.revision != null ? ` · 修订 ${source.revision}` : ""}`;
  }

  function buildCardTarget(nodeOrIdentity, fallbackKind = "character") {
    if (!nodeOrIdentity || typeof nodeOrIdentity !== "object") return null;
    const identity = nodeOrIdentity.identity || nodeOrIdentity;
    const viewURL = identity.viewURL || nodeOrIdentity.viewURL || "";
    const sourceRef = identity.sourceRef || nodeOrIdentity.sourceRef || "";
    const dossierId = identity.dossierId || nodeOrIdentity.dossierId || "";
    if (!viewURL && !sourceRef && !dossierId) return null;
    return {
      id: nodeOrIdentity.id || identity.id || "",
      name: nodeOrIdentity.name || identity.name || "",
      kind: nodeOrIdentity.kind === "event" || identity.kind === "event" ? "event" : fallbackKind,
      sourceRef: sourceRef || undefined,
      dossierId: dossierId || undefined,
      branchId: identity.branchId || undefined,
      versionId: identity.versionId || undefined,
      viewURL: safeLocalHref(viewURL) || viewURL || undefined,
      resolution: nodeOrIdentity.resolution || identity.resolution || undefined,
    };
  }

  function buildFocusParams(target, { saveId = "", includeSecondHop = false } = {}) {
    const params = new URLSearchParams();
    if (!target || typeof target !== "object") return params;
    const identity = target.identity || target;
    const nodeId = target.nodeId || target.id || identity.id || "";
    const sourceRef = target.sourceRef || identity.sourceRef || "";
    const dossierId = target.dossierId || identity.dossierId || "";
    const branchId = target.branchId || identity.branchId || "";
    const versionId = target.versionId || identity.versionId || "";
    const name = target.name || identity.name || "";
    if (nodeId) params.set("nodeId", String(nodeId));
    if (sourceRef) params.set("sourceRef", String(sourceRef));
    if (dossierId) params.set("dossierId", String(dossierId));
    if (branchId) params.set("branchId", String(branchId));
    if (versionId) params.set("versionId", String(versionId));
    if (saveId != null && saveId !== "") params.set("saveId", String(saveId));
    if (name) params.set("name", String(name));
    params.set("includeSecondHop", includeSecondHop ? "1" : "0");
    return params;
  }

  function triggerOpenCard(target, onOpenCharacterCard, event) {
    if (!target) return false;
    if (typeof onOpenCharacterCard === "function") {
      event?.preventDefault?.();
      onOpenCharacterCard(target);
      return true;
    }
    const href = safeLocalHref(target.viewURL);
    if (href) {
      if (event && event.currentTarget?.tagName === "A") return false;
      location.assign(href);
      return true;
    }
    return false;
  }

  function evidenceDetails(edge, open = false, callbacks = {}) {
    const details = element("details", "relation-evidence");
    details.open = open;
    const direction = !edge.event && (edge.direction === "incoming" ? "对方条目记载" : {
      worldbook: "本角色条目记载", draft: "编辑稿", save: "存档关系", protagonist_save: "存档关系", protagonist: "同行设定",
    }[edge.source?.kind]);
    const role = (edge.evidence || []).find(quote => quote.field?.endsWith("角色间关系"));
    const owners = edge.fromName && role ? `${edge.fromName}是${role.text}` :
      edge.fromName && edge.toName ? `${edge.fromName} → ${edge.toName}` : "";
    details.append(element("summary", null, [owners, direction, sourceLabel(edge.source)].filter(Boolean).join(" · ")));
    for (const quote of edge.evidence || []) {
      const block = element("div", "relation-quote");
      const locator = [quote.field, quote.line != null ? `原文第 ${quote.line} 行` : ""].filter(Boolean).join(" · ");
      block.append(element("span", "relation-locator", locator), element("blockquote", null, quote.text));
      details.append(block);
    }
    if (edge.candidates?.length) {
      const candidates = element("ul", "relation-candidates");
      for (const item of edge.candidates) {
        candidates.append(element("li", null, `${item.sourceFile}《${item.title || item.name}》`));
      }
      details.append(element("p", "relation-candidate-note", "原文名称对应多个条目，身份仍待确认。"), candidates);
    }
    const actionLabel = evidenceButtonLabel(edge.source, edge);
    const raw = actionLabel ? localLink(edge.source?.viewURL, actionLabel) : null;
    if (raw) {
      raw.setAttribute("aria-label", `${raw.textContent} · ${sourceLabel(edge.source)}`);
      raw.classList.add("studio-action");
      if (edge.source?.evidenceKind) raw.dataset.evidenceKind = edge.source.evidenceKind;
      if (typeof callbacks.onOpenCharacterCard === "function" && ["worldbook", "draft"].includes(edge.source?.kind)) {
        raw.addEventListener("click", event => {
          if (!ordinaryClick(event)) return;
          const target = buildCardTarget(edge.source, "character");
          if (target) triggerOpenCard(target, callbacks.onOpenCharacterCard, event);
        });
      }
      details.append(raw);
    }
    return details;
  }

  function renderEdge(edge, isEvent, callbacks = {}) {
    const card = element("li", "relation-edge");
    const top = element("div", "relation-edge-heading");
    const label = edge.target?.name || edge.mentionedName;
    const title = localLink(edge.target?.viewURL, label) || element("strong", null, label);
    if (title.tagName === "A" && typeof callbacks.onOpenCharacterCard === "function") {
      title.addEventListener("click", event => {
        if (!ordinaryClick(event)) return;
        const target = buildCardTarget(edge.target, "character");
        if (target) triggerOpenCard(target, callbacks.onOpenCharacterCard, event);
      });
    }
    if (edge.pairName) top.append(element("strong", null, edge.pairName + " ↔ "));
    top.append(title);
    if (!isEvent && edge.source?.kind === "worldbook") {
      top.append(element("span", "relation-direction", edge.direction === "incoming" ? "对方条目记载" : "本角色条目记载"));
    }
    if (edge.resolution === "ambiguous" || edge.resolution === "missing") {
      top.append(element("span", "relation-unresolved", edge.resolution === "ambiguous" ? "身份待确认" : "仅在设定/存档中提及，尚无独立条目"));
    }
    if (isEvent && edge.event) {
      const eventLink = localLink(edge.event.viewURL, edge.event.name);
      if (eventLink) {
        eventLink.classList.add("relation-event-link");
        if (typeof callbacks.onOpenCharacterCard === "function") {
          eventLink.addEventListener("click", event => {
            if (!ordinaryClick(event)) return;
            const target = buildCardTarget({ ...edge.event, kind: "event" }, "event");
            if (target) triggerOpenCard(target, callbacks.onOpenCharacterCard, event);
          });
        }
        top.append(eventLink);
      }
    }
    card.append(top, evidenceDetails(edge, false, callbacks));
    return card;
  }

  function renderGroup(board, title, edges, isEvent = false, callbacks = {}) {
    if (!edges.length) return;
    const group = element("section", "relation-group");
    const list = element("ul", "relation-edges");
    group.append(element("h3", null, title), list);
    for (const edge of edges) list.append(renderEdge(edge, isEvent, callbacks));
    board.append(group);
  }

  function normalizedName(value) {
    return String(value ?? "").normalize("NFKC").trim().replace(/\s*\([^()\r\n]+\)$/, "")
      .replace(/[・‧∙]/g, "·").replace(/\s*·\s*/g, "·").replace(/\s+/g, " ").toLowerCase();
  }

  function withoutSelfLinks(data) {
    const subject = data.subject || { name: "" };
    const identities = [subject, subject.installedIdentity].filter(Boolean);
    const names = new Set(identities.map(item => normalizedName(item.name)).filter(Boolean));
    const refs = new Set(identities.map(item => item.sourceRef).filter(Boolean));
    const external = edge => edge.resolution === "player" || ![
      { name: edge.mentionedName }, edge.target, ...(edge.candidates ?? []),
    ].some(item => item && (refs.has(item.sourceRef) || names.has(normalizedName(item.name))));
    return {
      ...data,
      subject,
      relations: Array.isArray(data.relations) ? data.relations.filter(external) : [],
      eventLinks: Array.isArray(data.eventLinks) ? data.eventLinks.filter(external) : [],
    };
  }

  function isUnindexedNode(nodeOrSubject) {
    if (!nodeOrSubject) return false;
    const id = nodeOrSubject.identity || nodeOrSubject;
    return Boolean(
      nodeOrSubject.unindexedMention === true
      || id.unindexedMention === true
      || nodeOrSubject.resolution === "missing"
      || id.resolution === "missing"
    );
  }

  function isMissingEdge(edge) {
    if (!edge || typeof edge !== "object") return false;
    return Boolean(
      edge.resolution === "missing"
      || edge.unindexedMention === true
      || isUnindexedNode(edge.target)
    );
  }

  function isEventNode(nodeOrSubject) {
    if (!nodeOrSubject) return false;
    const id = nodeOrSubject.identity || nodeOrSubject;
    return nodeOrSubject.kind === "event" || id.kind === "event" || id.nodeType === "event";
  }

  function graphModel(data, includeSecondHop = false) {
    const identity = data.subject || { name: "未知角色" };
    const savedGraph = data.graph;
    const subjectEntry = savedGraph?.nodes?.find(node => node.isSubject);
    const subjectId = subjectEntry?.id
      || identity.id
      || `person:${identity.sourceRef || identity.installedIdentity?.sourceRef || identity.dossierId || normalizedName(identity.name)}`;
    const subjectKind = isEventNode(identity) ? "event" : isUnindexedNode(identity) ? "uncertain" : "person";
    const subject = {
      id: subjectId,
      name: identity.name || subjectEntry?.name || "当前角色",
      kind: subjectKind,
      hop: 0,
      identity: { ...identity, ...(subjectEntry || {}) },
      resolution: identity.resolution || subjectEntry?.resolution,
      unindexedMention: Boolean(data.unindexedMention || identity.unindexedMention || subjectEntry?.unindexedMention),
      playerName: identity.playerName || subjectEntry?.playerName,
    };
    const nodes = new Map([[subject.id, subject]]);
    const lines = new Map();
    const direct = new Set();
    const secondHop = new Set();
    const events = new Set();
    const cast = new Set();

    const person = edge => {
      const target = edge.target;
      const id = target ? `person:${target.sourceRef || target.dossierId}` : `name:${edge.resolution}:${normalizedName(edge.mentionedName)}`;
      if (!nodes.has(id)) nodes.set(id, {
        id,
        name: target?.name || edge.mentionedName,
        kind: target || edge.resolution === "player" ? "person" : "uncertain",
        hop: 1,
        identity: target ?? edge.playerPortrait ?? { name: edge.mentionedName, resolution: edge.resolution },
        resolution: edge.resolution,
        unindexedMention: Boolean(edge.unindexedMention || edge.resolution === "missing"),
        playerName: edge.playerName,
      });
      return nodes.get(id);
    };
    const connect = (from, to, kind, edge) => {
      const id = JSON.stringify([from.id, to.id].sort());
      if (!lines.has(id)) lines.set(id, { id, from, to, kind, edges: [] });
      lines.get(id).edges.push(edge);
    };
    if (savedGraph) {
      for (const entry of savedGraph.nodes || []) {
        if (entry.id === subjectId) {
          subject.identity = { ...subject.identity, ...entry };
          if (entry.unindexedMention) subject.unindexedMention = true;
          continue;
        }
        if (isUnindexedNode(entry)) continue;
        const isEvt = entry.kind === "event" || entry.nodeType === "event";
        const isUncertain = !isEvt && entry.resolution === "ambiguous";
        const node = {
          id: entry.id,
          name: entry.name,
          kind: isEvt ? "event" : isUncertain ? "uncertain" : "person",
          hop: entry.hop ?? 1,
          identity: entry,
          resolution: entry.resolution,
          unindexedMention: false,
          playerName: entry.playerName,
        };
        nodes.set(node.id, node);
        if (isEvt) events.add(node);
        else direct.add(node);
      }
      for (const edge of savedGraph.edges || []) {
        let from = nodes.get(edge.from), to = nodes.get(edge.to);
        if (!from || !to || from === to) continue;
        const cited = { ...edge, fromName: from.name, toName: to.name };
        if (to === subject) [from, to] = [to, from];
        connect(from, to, from === subject ? "direct" : "peer", cited);
      }
      if (includeSecondHop && savedGraph.secondHop?.nodes?.length) {
        for (const entry of savedGraph.secondHop.nodes) {
          if (nodes.has(entry.id) || isUnindexedNode(entry)) continue;
          const isEvt = entry.kind === "event" || entry.nodeType === "event";
          const isUncertain = !isEvt && entry.resolution === "ambiguous";
          const node = {
            id: entry.id,
            name: entry.name,
            kind: isEvt ? "event" : isUncertain ? "uncertain" : "person",
            hop: 2,
            viaIds: entry.viaIds || [],
            viaNames: entry.viaNames || [],
            identity: entry,
            resolution: entry.resolution,
            unindexedMention: false,
            playerName: entry.playerName,
          };
          nodes.set(node.id, node);
          secondHop.add(node);
        }
        for (const edge of savedGraph.secondHop.edges || []) {
          let from = nodes.get(edge.from), to = nodes.get(edge.to);
          if (!from || !to || from === to) continue;
          const cited = { ...edge, fromName: from.name, toName: to.name };
          if (from.hop === 2 && to.hop !== 2) [from, to] = [to, from];
          connect(from, to, "second-hop", cited);
        }
      }
    }
    for (const edge of savedGraph ? [] : data.relations) {
      if (isMissingEdge(edge)) continue;
      const target = person(edge);
      if (target === subject) continue;
      direct.add(target);
      connect(subject, target, "direct", edge);
    }
    for (const edge of data.eventLinks) {
      if (edge.resolution !== "matched" || isUnindexedNode(edge.target)) continue;
      const id = `event:${edge.event.sourceRef}`;
      if (!nodes.has(id)) nodes.set(id, { id, name: edge.event.label || edge.event.name, kind: "event", hop: 1, identity: { ...edge.event, kind: "event" } });
      const event = nodes.get(id);
      const target = nodes.get(edge.target?.sourceRef) || person(edge);
      events.add(event);
      connect(subject, event, "event", edge);
      if (target === subject) continue;
      if (!direct.has(target) && !secondHop.has(target)) cast.add(target);
      connect(event, target, "event", edge);
    }
    const adjacency = new Map([...nodes.keys()].map(id => [id, []]));
    for (const line of lines.values()) {
      adjacency.get(line.from.id).push(line);
      adjacency.get(line.to.id).push(line);
    }
    const hasPeer = [...lines.values()].some(line => line.kind === "peer");
    const hasIndexedSecondHop = Boolean((savedGraph?.secondHop?.nodes || []).some(n => !isUnindexedNode(n)));
    return {
      subject, nodes, lines, adjacency, direct, secondHop, events, cast,
      hasPeer,
      hasSecondHop: hasIndexedSecondHop,
      secondHopExpanded: Boolean(includeSecondHop && secondHop.size > 0),
      network: Boolean(savedGraph),
    };
  }

  function evidenceBySource(edges) {
    const sources = new Map();
    for (const edge of edges) {
      const { source, direction } = edge;
      const key = JSON.stringify([source?.kind, source?.sourceRef || source?.dossierId || source?.sourceFile, direction, edge.from, edge.to,
        edge.resolution === "ambiguous" ? edge.mentionedName : null]);
      if (!sources.has(key)) sources.set(key, { ...edge, evidence: [] });
      const evidence = sources.get(key).evidence;
      for (const quote of edge.evidence || []) {
        if (!evidence.some(item => item.line === quote.line && item.text === quote.text && item.field === quote.field)) {
          evidence.push(quote);
        }
      }
    }
    return [...sources.values()];
  }

  function relationCaption(line) {
    if (line.kind === "event") return "同场事件";
    const labels = line.edges.map(edge => edge.label).filter(Boolean);
    if (line.edges.some(edge => edge.fromName)) {
      const affinity = labels.find(label => label.startsWith("好感 "));
      const roles = [...new Set(labels.filter(label => !label.startsWith("好感 ") &&
        !/^(?:原文 \d+ 处|.+记载|关联人物)$/.test(label)).map(label => label.split(/[／/]/)[0]))];
      if (roles.length) return [roles.slice(0, 2).join(" / "), affinity].filter(Boolean).join(" · ");
    }
    return labels.find(label => label.startsWith("好感 ")) ||
      labels.find(label => !/^原文 \d+ 处$/.test(label)) ||
      `原文 ${evidenceBySource(line.edges).reduce((count, edge) => count + edge.evidence.length, 0)} 处`;
  }

  function portrait(node, subject) {
    const frame = element("span", "relation-node-portrait");
    frame.setAttribute("aria-hidden", "true");
    if (node.kind !== "person") {
      frame.append(icon(node.kind));
      return frame;
    }
    frame.append(element("span", null, Array.from(node.name || "？")[0]));
    const key = node.identity?.portraitKey;
    const url = /^[a-f0-9]{64}$/.test(key || "")
      ? `/api/studio/portrait?key=${key}&variant=thumb`
      : node.identity?.portraitUrl;
    if (!url) return frame;
    const image = element("img");
    image.alt = "";
    image.decoding = "async";
    image.loading = "lazy";
    image.draggable = false;
    image.addEventListener("load", () => { image.dataset.crop = image.naturalHeight > image.naturalWidth ? "top" : "center"; }, { once: true });
    frame.append(image);
    if (window.StudioReader?.loadPortraitImage) {
      StudioReader.loadPortraitImage(image, url, subject ? null : node.identity.portraitUrl, () => image.remove());
    } else {
      image.addEventListener("error", () => image.remove(), { once: true });
      image.src = url;
    }
    return frame;
  }

  function nodeCaption(node, subject) {
    if (subject) {
      if (isEventNode(node)) return "事件节点";
      if (isUnindexedNode(node)) return "仅在设定/存档中提及";
      if (node.resolution === "player" || node.id === "player:protagonist") return "当前世界线主控";
      return "当前中心";
    }
    if (node.hop === 2) return "二跳关联";
    if (isEventNode(node)) return "事件节点";
    if (node.resolution === "ambiguous") return "身份待确认";
    if (isUnindexedNode(node)) return "尚无独立条目";
    if (node.resolution === "player" || node.id === "player:protagonist") return node.playerName || "当前主控";
    return "";
  }

  function renderNode(node, subject, select, remember, evidenceId, callbacks = {}) {
    const interactive = !subject && Boolean(select);
    const cardTarget = !subject ? buildCardTarget(node, isEventNode(node) ? "event" : "character") : null;
    const card = interactive
      ? element("button", "relation-node")
      : (!subject && !select && cardTarget && !callbacks.onOpenCharacterCard)
        ? (localLink(cardTarget.viewURL) || element("div", "relation-node"))
        : element(!subject && !select && cardTarget ? "button" : "div", "relation-node");
    card.classList.add("relation-node");
    card.dataset.kind = node.kind;
    card.dataset.nodeId = node.id;
    if (node.hop != null) card.dataset.hop = String(node.hop);
    if (subject) card.dataset.subject = "";
    if (isUnindexedNode(node)) card.dataset.unindexed = "true";
    if (interactive) {
      card.type = "button";
      card.draggable = false;
      card.dataset.relationSelection = node.id;
      card.dataset.relationFocus = node.id;
      card.setAttribute("aria-pressed", "false");
      if (evidenceId) card.setAttribute("aria-controls", evidenceId);
      card.title = `${node.name} · 单击看依据，双击以 TA 为中心漫游`;
      card.setAttribute("aria-label", `${node.name}（单击查看关系依据，双击以此为中心漫游）`);
      card.addEventListener("click", event => {
        if (!ordinaryClick(event)) return;
        select(node.id);
      });
      if (typeof callbacks.onRoam === "function") {
        card.addEventListener("dblclick", event => {
          event.preventDefault();
          event.stopPropagation();
          callbacks.onRoam(node);
        });
      }
    } else if (!subject && !select && cardTarget) {
      if (card.tagName === "BUTTON") {
        card.type = "button";
        card.dataset.relationFocus = node.id;
        card.setAttribute("aria-label", `打开${isEventNode(node) ? "事件" : "角色"}详卡 · ${node.name}`);
        card.addEventListener("click", event => {
          if (!ordinaryClick(event)) return;
          remember?.(card.dataset.relationFocus);
          triggerOpenCard(cardTarget, callbacks.onOpenCharacterCard, event);
        });
      } else if (card.tagName === "A") {
        card.draggable = false;
        card.dataset.relationFocus = node.id;
        card.setAttribute("aria-label", `打开${isEventNode(node) ? "事件" : "角色"} · ${node.name}`);
        card.addEventListener("click", event => {
          if (ordinaryClick(event)) remember?.(card.dataset.relationFocus);
        });
      }
    }
    const label = element("span", "relation-node-label");
    label.append(element("strong", null, node.name));
    const caption = nodeCaption(node, subject);
    if (caption) label.append(element("small", null, caption));
    card.append(portrait(node, subject), label);
    return card;
  }

  function groupByAffiliation(items, identity, heading) {
    const groups = new Map();
    for (const item of items) {
      const affiliation = identity(item)?.affiliation?.name;
      const groupName = affiliation || heading;
      if (!groups.has(groupName)) groups.set(groupName, []);
      groups.get(groupName).push(item);
    }
    return groups;
  }

  function nodeGroups(lane, nodes, heading, cards) {
    for (const [title, group] of groupByAffiliation(nodes, node => node.identity, heading)) {
      const section = element("section", "relation-node-group");
      section.append(element("h3", null, title));
      for (const node of group) section.append(cards.get(node.id));
      lane.append(section);
    }
  }

  function lineGeometry(start, end) {
    const { x: x0, y: y0 } = start;
    const { x: x1, y: y1 } = end;
    if (Math.abs(x1 - x0) < Math.min(start.width, end.width) * .75) {
      const a = x0 + start.width / 2, b = x1 + end.width / 2;
      const bend = Math.max(a, b) + 64;
      return `M${a} ${y0} C${bend} ${y0} ${bend} ${y1} ${b} ${y1}`;
    }
    const forward = x1 > x0;
    const a = x0 + (forward ? 1 : -1) * start.width / 2;
    const b = x1 - (forward ? 1 : -1) * end.width / 2;
    const bend = (a + b) / 2;
    return `M${a} ${y0} C${bend} ${y0} ${bend} ${y1} ${b} ${y1}`;
  }

  function arrangeOrbit(model, cards, lanes) {
    const remaining = new Set(model.direct);
    const order = [];
    while (remaining.size) {
      const previous = order.at(-1);
      const adjacent = previous && model.adjacency.get(previous.id)
        .map(line => line.from === previous ? line.to : line.from).find(node => remaining.has(node));
      const next = adjacent || remaining.values().next().value;
      order.push(next);
      remaining.delete(next);
    }
    lanes.append(cards.get(model.subject.id));
    const hasOuter = model.secondHop && model.secondHop.size > 0;
    const innerRadius = hasOuter ? (order.length <= 3 ? 0.48 : 0.56) : 1;
    const innerAngle = new Map();
    order.forEach((node, index) => {
      const angle = (index / Math.max(order.length, 1) * 2 - .5) * Math.PI;
      innerAngle.set(node.id, angle);
      const card = cards.get(node.id);
      card.style.setProperty("--orbit-x", (Math.cos(angle) * innerRadius).toFixed(4));
      card.style.setProperty("--orbit-y", (Math.sin(angle) * innerRadius).toFixed(4));
      lanes.append(card);
    });
    if (hasOuter) {
      const outerItems = [...model.secondHop].map(node => {
        const linkedAngles = (model.adjacency.get(node.id) || [])
          .map(line => line.from === node ? line.to : line.from)
          .map(other => innerAngle.get(other.id))
          .filter(angle => typeof angle === "number");
        let targetAngle = -Math.PI / 2;
        if (linkedAngles.length) {
          const sumX = linkedAngles.reduce((s, a) => s + Math.cos(a), 0);
          const sumY = linkedAngles.reduce((s, a) => s + Math.sin(a), 0);
          targetAngle = (Math.hypot(sumX, sumY) > 1e-4) ? Math.atan2(sumY, sumX) : linkedAngles[0];
        }
        return { node, targetAngle };
      }).sort((a, b) => a.targetAngle - b.targetAngle);
      const totalOuter = outerItems.length;
      const startAngle = outerItems[0]?.targetAngle ?? (-Math.PI / 2);
      const step = (Math.PI * 2) / Math.max(totalOuter, 1);
      outerItems.forEach(({ node }, index) => {
        const angle = startAngle + index * step;
        const card = cards.get(node.id);
        card.style.setProperty("--orbit-x", Math.cos(angle).toFixed(4));
        card.style.setProperty("--orbit-y", Math.sin(angle).toFixed(4));
        lanes.append(card);
      });
    }
  }

  function orbitPath(start, end, center, peer, boxes, width, height) {
    const dx = end.x - start.x, dy = end.y - start.y, length = Math.hypot(dx, dy) || 1;
    const mx = (start.x + end.x) / 2, my = (start.y + end.y) / 2;
    const sign = (mx - center.x) * -dy + (my - center.y) * dx >= 0 ? 1 : -1;
    const obstacles = peer ? [...boxes.values()].filter(box => box !== start && box !== end) : [];
    const bend = Math.min(82, length * .26) * sign;
    let best, score = Infinity;
    for (const offset of peer ? [bend, -bend, 0, bend * 1.8, -bend * 1.8] : [0]) {
      const cx = mx - dy / length * offset, cy = my + dx / length * offset;
      const anchor = box => {
        const x = cx - box.x, y = cy - box.y;
        const scale = Math.min(1, (box.width / 2) / (Math.abs(x) || .001), (box.height / 2) / (Math.abs(y) || .001));
        return [box.x + x * scale, box.y + y * scale];
      };
      const [x0, y0] = anchor(start), [x1, y1] = anchor(end);
      let penalty = 0;
      for (let i = 1; i < 20; i++) {
        const t = i / 20, u = 1 - t;
        const x = u * u * x0 + 2 * t * u * cx + t * t * x1;
        const y = u * u * y0 + 2 * t * u * cy + t * t * y1;
        if (x < 4 || y < 4 || x > width - 4 || y > height - 4) penalty++;
        if (obstacles.some(box => Math.abs(x - box.x) < box.width / 2 + 5 && Math.abs(y - box.y) < box.height / 2 + 5)) penalty++;
      }
      if (penalty < score) { best = `M${x0} ${y0} Q${cx} ${cy} ${x1} ${y1}`; score = penalty; }
      if (!penalty) break;
    }
    return best;
  }

  function renderMap(model, select, remember, evidenceId, callbacks = {}, signal = null) {
    const map = element("div", "relation-map");
    const stage = element("div", "relation-map-stage");
    const hasSecondHopNodes = Boolean(model.secondHop && model.secondHop.size > 0);
    const orbit = !model.events.size && (
      (model.direct.size >= 3 && (model.network || model.direct.size <= 14))
      || (model.direct.size >= 2 && model.hasPeer)
      || hasSecondHopNodes
    );
    stage.toggleAttribute("data-single", model.direct.size === 1 && !model.events.size && !hasSecondHopNodes);
    if (hasSecondHopNodes) stage.dataset.hasSecondHop = "true";
    if (orbit) {
      stage.dataset.arrangement = "orbit";
      const totalOrbitNodes = model.direct.size + (model.secondHop ? model.secondHop.size : 0);
      const minHeight = hasSecondHopNodes
        ? Math.max(430, Math.ceil(totalOrbitNodes / 2) * 58)
        : Math.max(270, Math.ceil(model.direct.size / 2) * 72);
      stage.style.setProperty("--orbit-height", `${minHeight}px`);
    }
    const svg = document.createElementNS(svgNS, "svg");
    svg.classList.add("relation-lines");
    svg.setAttribute("width", "1");
    svg.setAttribute("height", "1");
    svg.setAttribute("aria-hidden", "true");
    const lanes = element("div", "relation-map-lanes");
    const lead = element("div", "relation-map-lane relation-map-lead");
    const neighbors = element("div", "relation-map-lane relation-map-neighbors");
    const directGroups = element("div", "relation-map-lane relation-map-direct");
    const eventGroups = element("div", "relation-map-lane relation-map-events");
    const cast = element("div", "relation-map-lane relation-map-cast");
    const cards = new Map([...model.nodes].map(([id, node]) => [
      id,
      renderNode(node, node === model.subject, select, remember, evidenceId, callbacks),
    ]));
    if (orbit) arrangeOrbit(model, cards, lanes);
    else {
      lead.append(cards.get(model.subject.id));
      nodeGroups(directGroups, model.direct, "直接关系", cards);
      nodeGroups(eventGroups, model.events, "事件联动", cards);
      neighbors.append(directGroups, eventGroups);
      nodeGroups(cast, model.cast, "事件人物", cards);
      if (hasSecondHopNodes) nodeGroups(cast, model.secondHop, "二跳关联", cards);
      lanes.append(lead, neighbors, cast);
    }
    const buttons = element("div", "relation-line-controls");
    const connectors = [...model.lines.values()].map(line => {
      const path = document.createElementNS(svgNS, "path");
      path.dataset.kind = line.kind;
      path.dataset.lineId = line.id;
      const hit = document.createElementNS(svgNS, "path");
      hit.setAttribute("class", "relation-line-hit");
      hit.addEventListener("click", () => select(line.id));
      const button = element("button", "relation-line-control");
      button.type = "button";
      button.dataset.kind = line.kind;
      button.dataset.relationSelection = line.id;
      button.setAttribute("aria-pressed", "false");
      button.setAttribute("aria-controls", evidenceId);
      const label = relationCaption(line);
      button.title = `${line.from.name} ↔ ${line.to.name} · ${label}`;
      button.setAttribute("aria-label", `查看依据 · ${line.from.name}与${line.to.name} · ${label}`);
      button.append(element("span", null, label));
      button.addEventListener("click", () => select(line.id));
      svg.append(path, hit);
      buttons.append(button);
      return { line, path, hit, button };
    });
    stage.append(svg, lanes, buttons);
    map.append(stage);
    const layout = () => {
      if (!map.isConnected || !stage.clientWidth) return;
      const { clientWidth, clientHeight, clientLeft, clientTop } = stage;
      svg.setAttribute("width", String(clientWidth));
      svg.setAttribute("height", String(clientHeight));
      svg.setAttribute("viewBox", `0 0 ${clientWidth} ${clientHeight}`);
      const localBox = item => {
        const { offsetWidth: width, offsetHeight: height } = item;
        let x = width / 2, y = height / 2;
        for (let box = item; box && box !== stage; box = box.offsetParent) {
          x += box.offsetLeft;
          y += box.offsetTop;
        }
        if (orbit && item.classList.contains("relation-node")) { x -= width / 2; y -= height / 2; }
        return { x, y, width, height };
      };
      const boxes = new Map([...cards].map(([id, card]) => [id, localBox(card)]));
      const headings = [...lanes.querySelectorAll("h3")].filter(heading => heading.offsetHeight);
      const occupied = [...boxes.values(), ...headings.map(localBox)];
      const labels = connectors.map(({ line, path, hit, button }) => {
        const start = boxes.get(line.from.id), end = boxes.get(line.to.id);
        const avoidObstacles = line.kind === "peer" || line.kind === "second-hop";
        const geometry = orbit ? orbitPath(start, end, boxes.get(model.subject.id), avoidObstacles, boxes, clientWidth, clientHeight) : lineGeometry(start, end);
        path.setAttribute("d", geometry);
        hit.setAttribute("d", geometry);
        const length = path.getTotalLength();
        const label = button.firstElementChild;
        const width = label.offsetWidth + 8, height = label.offsetHeight + 6;
        const ratios = [.5, ...Array.from({ length: 14 }, (_, index) => {
          const offset = (Math.floor(index / 2) + 1) * .055;
          return .5 + (index % 2 ? -offset : offset);
        })];
        const points = ratios.map(ratio => path.getPointAtLength(length * ratio));
        return { button, length, width, height, points };
      }).sort((first, second) => first.length - second.length);
      for (const { button, width, height, points } of labels) {
        const scored = points.map(({ x, y }) => {
          const overflow = Math.max(width / 2 - x, x + width / 2 - clientWidth, 0) +
            Math.max(height / 2 - y, y + height / 2 - clientHeight, 0);
          const overlap = occupied.reduce((sum, box) => sum +
            Math.max(0, (width + box.width) / 2 - Math.abs(x - box.x)) *
            Math.max(0, (height + box.height) / 2 - Math.abs(y - box.y)), 0);
          return { x, y, width, height, penalty: overflow * 1000 + overlap };
        });
        const position = scored.reduce((best, point) => point.penalty < best.penalty ? point : best, scored[0]);
        occupied.push(position);
        button.style.left = `${position.x}px`;
        button.style.top = `${position.y}px`;
      }
      let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
      for (const { path } of connectors) {
        const box = path.getBBox();
        occupied.push({ x: box.x + box.width / 2, y: box.y + box.height / 2, width: box.width, height: box.height });
      }
      for (const { x, y, width, height } of occupied) {
        left = Math.min(left, x - width / 2);
        top = Math.min(top, y - height / 2);
        right = Math.max(right, x + width / 2);
        bottom = Math.max(bottom, y + height / 2);
      }
      return { left: left + clientLeft, top: top + clientTop, right: right + clientLeft, bottom: bottom + clientTop };
    };
    const observer = typeof ResizeObserver === "function" ? new ResizeObserver(() => {
      if (!map.isConnected) observer.disconnect();
      else layout();
    }) : null;
    if (observer) {
      observer.observe(stage);
      for (const card of cards.values()) observer.observe(card);
      signal?.addEventListener("abort", () => observer.disconnect(), { once: true });
    }
    return { map, layout, destroy: () => observer?.disconnect() };
  }

  function ordinaryClick(event) {
    return event.button === 0 && !(event.ctrlKey || event.metaKey || event.shiftKey || event.altKey);
  }

  function renderCompactMap(model, expanded, remember, callbacks = {}) {
    const compact = element("div", "relation-compact-map");
    compact.append(renderNode(model.subject, true, null, remember, "", callbacks));
    const lines = [...model.lines.values()];
    const groups = [
      ["直接关系", lines.filter(line => line.kind === "direct")],
      ["人物之间", lines.filter(line => line.kind === "peer")],
      ["二跳关联", lines.filter(line => line.kind === "second-hop")],
      ["事件联动", lines.filter(line => line.from === model.subject && line.kind === "event")],
      ["事件人物", lines.filter(line => line.from.kind === "event")],
    ];
    let number = 0;
    for (const [title, relations] of groups) {
      if (!relations.length) continue;
      const group = element("section", "relation-compact-group");
      group.append(element("h3", null, title));
      for (const [affiliation, entries] of groupByAffiliation(relations, line => line.to.identity, title)) {
        if (affiliation !== title) group.append(element("h4", null, affiliation));
        const list = element("ul", "relation-compact-rows");
        for (const line of entries) {
          const row = element("li", "relation-compact-row");
          row.dataset.kind = line.kind;
          const header = element("div", "relation-compact-row-head");
          const card = renderNode(line.to, false, null, remember, "", callbacks);
          if (card.hasAttribute("data-relation-focus")) card.dataset.relationFocus = line.id;
          if (line.kind === "second-hop") {
            const note = card.lastElementChild?.querySelector("small");
            const viaText = `经由 ${line.from.name}`;
            if (note) note.textContent = viaText;
            else card.lastElementChild?.append(element("small", null, viaText));
          } else if (line.kind === "peer" || line.from.kind === "event") {
            card.lastElementChild?.append(element("small", null, `与${line.from.name}`));
          }
          const caption = relationCaption(line);
          const button = element("button", "relation-compact-label");
          const evidence = element("div", "relation-compact-evidence");
          evidence.id = `character-relations-inline-${++number}`;
          button.type = "button";
          button.append(element("span", null, caption));
          button.setAttribute("aria-label", `查看依据 · ${line.from.name}与${line.to.name} · ${caption}`);
          button.setAttribute("aria-controls", evidence.id);
          const update = () => {
            const open = expanded.has(line.id);
            button.setAttribute("aria-expanded", String(open));
            evidence.hidden = !open;
            if (open && !evidence.hasChildNodes()) {
              appendNodeActionStrip(evidence, line.to, callbacks);
              appendEvidence(evidence, line.edges, callbacks);
            }
          };
          button.addEventListener("click", () => {
            if (expanded.has(line.id)) expanded.delete(line.id);
            else expanded.add(line.id);
            update();
            remember();
          });
          update();
          header.append(card, button);
          row.append(header, evidence);
          list.append(row);
        }
        group.append(list);
      }
      compact.append(group);
    }
    return compact;
  }

  function appendNodeActionStrip(container, node, callbacks = {}) {
    if (!node) return;
    const strip = element("div", "relation-inspector-actions");
    if (isUnindexedNode(node)) {
      strip.append(element("span", "relation-inline-badge relation-inline-badge--unindexed", "仅在设定/存档中提及，尚无独立条目"));
    } else if (isEventNode(node)) {
      strip.append(element("span", "relation-inline-badge relation-inline-badge--event", "事件节点"));
    }
    if (typeof callbacks.onRoam === "function" && !node.isSubject) {
      const roamBtn = element("button", "studio-action relation-roam-btn");
      roamBtn.type = "button";
      roamBtn.dataset.relationRoam = node.id;
      roamBtn.append(icon("network"), element("span", null, "以 TA 为中心看关系图"));
      roamBtn.addEventListener("click", () => callbacks.onRoam(node));
      strip.append(roamBtn);
    }
    const cardTarget = buildCardTarget(node, isEventNode(node) ? "event" : "character");
    if (cardTarget) {
      const openBtn = element("button", "studio-action relation-open-card-btn");
      openBtn.type = "button";
      openBtn.dataset.relationOpenCard = node.id;
      openBtn.append(icon("external"), element("span", null, isEventNode(node) ? "打开事件详卡" : "打开详卡"));
      openBtn.addEventListener("click", event => triggerOpenCard(cardTarget, callbacks.onOpenCharacterCard, event));
      strip.append(openBtn);
    }
    if (strip.childElementCount) container.append(strip);
  }

  function appendEvidence(container, edges, callbacks = {}) {
    const entries = evidenceBySource(edges);
    for (const entry of entries) container.append(evidenceDetails(entry, true, callbacks));
    return entries.length;
  }

  function selectedRelation(model, graph, id) {
    const node = model.nodes.get(id);
    const line = model.lines.get(id);
    const adjacent = node ? model.adjacency.get(node.id) : line ? [line] : [];
    const relatedLines = new Set(adjacent.map(item => item.id));
    for (const control of graph.querySelectorAll("[data-relation-selection]")) {
      control.setAttribute("aria-pressed", String(control.dataset.relationSelection === id));
    }
    for (const path of graph.querySelectorAll("[data-line-id]")) {
      path.toggleAttribute("data-selected", relatedLines.has(path.dataset.lineId));
    }
    if (!adjacent.length && !node) return null;
    const targetNode = node || (line.from === model.subject ? line.to : line.to === model.subject ? line.from : line.to);
    return {
      title: node?.name || `${line.from.name} · ${line.to.name}`,
      node: targetNode,
      isNodeSelection: Boolean(node),
      edges: adjacent.flatMap(item => item.edges),
    };
  }

  function canvasControls(viewport, world, percent) {
    const min = .45, max = 2.4;
    const view = { x: 0, y: 0, scale: 1 };
    const pointers = new Map();
    let autoFit = true;
    let dragged = false;
    let suppressClick = false;
    let dragOrigin;

    function draw() {
      world.style.transform = `translate(${view.x}px, ${view.y}px) scale(${view.scale})`;
      percent.textContent = `${Math.round(view.scale * 100)}%`;
    }

    function fit(bounds) {
      if (!bounds || !viewport.clientWidth || !viewport.clientHeight) return;
      const { left, right, top, bottom } = bounds;
      const inset = 14;
      view.scale = Math.min(1, Math.max(1, viewport.clientWidth - inset * 2) / Math.max(1, right - left),
        Math.max(1, viewport.clientHeight - inset * 2) / Math.max(1, bottom - top));
      view.x = (viewport.clientWidth - (left + right) * view.scale) / 2;
      view.y = (viewport.clientHeight - (top + bottom) * view.scale) / 2;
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
      if (trusted) for (const id of pointers.keys()) viewport.setPointerCapture(id);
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
      zoom(Math.exp(-delta * .0025), point(event));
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

  function controlButton(name, label, onClick) {
    const button = element("button", "relation-graph-control");
    button.type = "button";
    button.setAttribute("aria-label", label);
    button.dataset.tooltip = label;
    button.append(icon(name));
    button.addEventListener("click", onClick);
    return button;
  }

  function createHopToggle(getCount, onToggle) {
    const button = element("button", "relation-hop-toggle");
    button.type = "button";
    button.dataset.relationHopToggle = "1";
    const text = element("span");
    button.append(icon("branch"), text);
    button.addEventListener("click", onToggle);
    return {
      button,
      sync(active) {
        const count = typeof getCount === "function" ? getCount() : Number(getCount) || 0;
        button.hidden = count <= 0;
        button.setAttribute("aria-pressed", String(active));
        text.textContent = active ? "仅看直连" : "展开二跳关联";
        button.title = active
          ? "当前已叠加外环二跳关联，点击收起仅看直连与邻居互连"
          : `展开 ${count} 位精选二跳关联人物`;
        button.setAttribute("aria-label", active ? "切换为仅看直连" : `展开二跳关联（${count} 位）`);
      },
    };
  }

  function renderLegend(model) {
    if (!model.hasPeer && !model.secondHopExpanded) return null;
    const legend = element("div", "relation-legend");
    legend.append(element("span", "relation-legend-direct", `${model.subject.name}与关联人物`));
    if (model.hasPeer) legend.append(element("span", "relation-legend-peer", "关联人物之间"));
    if (model.secondHopExpanded) legend.append(element("span", "relation-legend-second", "二跳关联"));
    return legend;
  }

  function renderBreadcrumb(trail, onJumpIndex, onResetOrigin) {
    if (!Array.isArray(trail) || trail.length <= 1) return null;
    const nav = element("nav", "relation-roam-breadcrumb");
    nav.setAttribute("aria-label", "关系图漫游路径");
    const backBtn = element("button", "studio-action relation-roam-origin-btn");
    backBtn.type = "button";
    backBtn.dataset.relationRoamOrigin = "1";
    backBtn.textContent = "← 回到原角色";
    backBtn.addEventListener("click", () => onResetOrigin());
    nav.append(backBtn);

    const list = element("ol", "relation-roam-trail");
    trail.forEach((step, idx) => {
      const li = element("li");
      const isLast = idx === trail.length - 1;
      if (isLast) {
        const cur = element("span", "relation-roam-current", step.name);
        cur.setAttribute("aria-current", "location");
        li.append(cur);
      } else {
        const btn = element("button", "relation-roam-crumb", step.name);
        btn.type = "button";
        btn.dataset.relationRoamIndex = String(idx);
        btn.addEventListener("click", () => onJumpIndex(idx));
        li.append(btn);
      }
      if (!isLast) {
        const sep = element("span", "relation-roam-sep", "›");
        sep.setAttribute("aria-hidden", "true");
        li.append(sep);
      }
      list.append(li);
    });
    nav.append(list);
    return nav;
  }

  function renderFocusNotice(data, callbacks = {}) {
    if (!data) return null;
    const subject = data.subject || {};
    if (isEventNode(subject) || data.nodeType === "event" || data.eventNotice) {
      const box = element("div", "relation-focus-notice relation-event-notice");
      box.setAttribute("role", "status");
      const text = data.eventNotice || data.notice || `「${subject.name || "此事件"}」是事件节点，可打开事件详卡查看完整分支与出场人物。`;
      box.append(element("span", null, text));
      const target = buildCardTarget({ ...subject, kind: "event" }, "event");
      if (target) {
        const openBtn = element("button", "studio-action");
        openBtn.type = "button";
        openBtn.dataset.relationOpenCard = subject.id || subject.sourceRef || "";
        openBtn.append(icon("external"), element("span", null, "打开事件详卡"));
        openBtn.addEventListener("click", event => triggerOpenCard(target, callbacks.onOpenCharacterCard, event));
        box.append(openBtn);
      }
      return box;
    }
    if (data.unindexedMention === true || isUnindexedNode(subject)) {
      const box = element("div", "relation-focus-notice relation-unindexed-notice");
      box.setAttribute("role", "status");
      box.append(element("span", null, `「${subject.name || "该人物"}」仅在设定/存档中提及，尚无独立条目；下方为其反向关联视图。`));
      return box;
    }
    return null;
  }

  let dialogSeq = 0;

  function renderFullscreen(board, getState, remember, hopControl, callbacks, signal) {
    const uid = ++dialogSeq;
    const dialogId = `character-relations-fullscreen-${uid}`;
    const opener = element("button", "relation-fullscreen-open");
    opener.type = "button";
    opener.setAttribute("aria-haspopup", "dialog");
    opener.setAttribute("aria-controls", dialogId);
    opener.append(icon("network"), element("span", null, "查看完整关系图"));

    const dialog = element("dialog", "relation-fullscreen-dialog studio-glass-dialog");
    dialog.id = dialogId;
    dialog.setAttribute("aria-labelledby", `${dialogId}-title`);
    dialog.setAttribute("aria-describedby", `${dialogId}-gestures`);
    const header = element("header", "relation-graph-header");
    const headLeft = element("div", "relation-graph-head-left");
    const title = element("h3", null, "完整关系图");
    title.id = `${dialogId}-title`;
    const fsBreadcrumbSlot = element("div", "relation-fs-breadcrumb-slot");
    headLeft.append(title, fsBreadcrumbSlot);
    const tools = element("div", "relation-graph-tools");
    tools.setAttribute("role", "group");
    tools.setAttribute("aria-label", "关系图缩放与关闭");
    const percent = element("span", "relation-graph-scale");
    const viewport = element("div", "relation-graph-viewport");
    const world = element("div", "relation-graph-world");
    const canvas = canvasControls(viewport, world, percent);
    let graph;
    let selection = "";
    let lastControl;
    let outerScroll;
    const fit = () => canvas.fit(graph?.layout());
    const close = controlButton("close", "关闭关系图", () => dialog.close());
    close.autofocus = true;
    if (hopControl) {
      const fsToggle = hopControl.createButton();
      tools.append(fsToggle);
    }
    tools.append(percent, controlButton("minus", "缩小", () => canvas.zoomCentered(1 / 1.22)),
      controlButton("fit", "适应居中", fit), controlButton("plus", "放大", () => canvas.zoomCentered(1.22)), close);
    header.append(headLeft, tools);

    const hint = element("p", "relation-graph-hint", "拖动平移 · 滚轮或双指缩放 · 双击节点漫游 · 0 适应居中");
    hint.id = `${dialogId}-gestures`;
    viewport.append(world, hint);
    const drawer = element("section", "relation-fullscreen-evidence relation-inspector");
    drawer.id = `${dialogId}-evidence`;
    drawer.hidden = true;
    const drawerHeader = element("header", "relation-fullscreen-evidence-head");
    const drawerTitle = element("h3");
    drawerTitle.id = `${dialogId}-evidence-title`;
    drawer.setAttribute("aria-labelledby", drawerTitle.id);
    const drawerClose = controlButton("close", "收起关系依据", () => {
      select("");
      lastControl?.focus({ preventScroll: true });
    });
    drawerHeader.append(drawerTitle, drawerClose);
    const drawerActions = element("div", "relation-fs-actions");
    const citations = element("div", "relation-fullscreen-citations");
    drawer.append(drawerHeader, drawerActions, citations);
    const notice = element("p", "relation-announce");
    notice.setAttribute("role", "status");
    dialog.append(header, viewport, drawer, notice);
    (document.body || board).append(dialog);

    function syncHeaderMeta() {
      const { model, trail, onJumpIndex, onResetOrigin } = getState();
      title.textContent = `${model.subject.name} · 完整关系图`;
      const crumb = renderBreadcrumb(trail, onJumpIndex, onResetOrigin);
      fsBreadcrumbSlot.replaceChildren(...(crumb ? [crumb] : []));
    }

    function select(id) {
      const { model } = getState();
      selection = selection === id ? "" : id;
      const relation = graph ? selectedRelation(model, graph.map, selection) : null;
      drawer.hidden = !relation;
      if (!relation) {
        selection = "";
        notice.textContent = "";
        return;
      }
      lastControl = [...graph.map.querySelectorAll("[data-relation-selection]")]
        .find(control => control.dataset.relationSelection === selection);
      drawerTitle.textContent = relation.title;
      drawerActions.replaceChildren();
      if (relation.node && relation.node !== model.subject) {
        appendNodeActionStrip(drawerActions, relation.node, callbacks);
      }
      citations.replaceChildren();
      const count = appendEvidence(citations, relation.edges, callbacks);
      drawer.scrollTop = 0;
      notice.textContent = `${relation.title} · ${count} 份依据`;
    }

    function rebuild() {
      const { model } = getState();
      syncHeaderMeta();
      world.toggleAttribute("data-has-second-hop", Boolean(model.secondHopExpanded));
      if (!graph && !dialog.open) return;
      selection = "";
      drawer.hidden = true;
      notice.textContent = "";
      graph?.destroy?.();
      graph = renderMap(model, select, remember, drawer.id, callbacks, signal);
      world.replaceChildren(graph.map);
      if (dialog.open) fit();
    }

    opener.addEventListener("click", () => {
      outerScroll = { x: window.scrollX, y: window.scrollY, elements: [] };
      for (let ancestor = opener.parentElement; ancestor && ancestor !== document.documentElement; ancestor = ancestor.parentElement) {
        if (ancestor.scrollLeft || ancestor.scrollTop) outerScroll.elements.push([ancestor, ancestor.scrollLeft, ancestor.scrollTop]);
      }
      const { model } = getState();
      syncHeaderMeta();
      world.toggleAttribute("data-has-second-hop", Boolean(model.secondHopExpanded));
      if (!graph) {
        graph = renderMap(model, select, remember, drawer.id, callbacks, signal);
        world.replaceChildren(graph.map);
      }
      dialog.showModal();
      fit();
    });
    dialog.addEventListener("close", () => {
      canvas.endGesture();
      select("");
      opener.focus({ preventScroll: true });
      if (outerScroll) {
        for (const [ancestor, left, top] of outerScroll.elements) ancestor.scrollTo({ left, top, behavior: "instant" });
        window.scrollTo({ left: outerScroll.x, top: outerScroll.y, behavior: "instant" });
      }
    });
    dialog.addEventListener("keydown", event => {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === "+" || event.key === "=") canvas.zoomCentered(1.22);
      else if (event.key === "-") canvas.zoomCentered(1 / 1.22);
      else if (event.key === "0") fit();
      else return;
      event.preventDefault();
    });
    viewport.addEventListener("dblclick", event => {
      if (!event.target.closest(".relation-node, .relation-line-control, .relation-line-hit")) fit();
    });
    const observer = typeof ResizeObserver === "function" ? new ResizeObserver(() => {
      if (!board.isConnected) observer.disconnect();
      else if (dialog.open && canvas.isFitted()) fit();
    }) : null;
    observer?.observe(viewport);
    signal?.addEventListener("abort", () => {
      observer?.disconnect();
      graph?.destroy?.();
      if (dialog.open) dialog.close();
      dialog.remove();
    }, { once: true });
    return { opener, rebuild, close: () => { if (dialog.open) dialog.close(); } };
  }

  async function mount(root, options = {}) {
    if (!root) return null;
    const opts = options || {};
    const inheritedSignal = opts.signal || null;
    const controller = new AbortController();
    const signal = inheritedSignal ? AbortSignal.any([inheritedSignal, controller.signal]) : controller.signal;
    const hideWhenEmpty = opts.hideWhenEmpty === true;

    const board = element("section", "character-relations");
    board.id = "character-relations";
    board.setAttribute("aria-labelledby", "character-relations-title");
    const heading = element("h2", null, "角色关系");
    heading.id = "character-relations-title";
    const toolbar = element("div", "relation-toolbar");
    const toolbarLeft = element("div", "relation-toolbar-left");
    toolbarLeft.append(heading);
    const toolbarActions = element("div", "relation-toolbar-actions");
    toolbar.append(toolbarLeft, toolbarActions);
    const breadcrumbSlot = element("div", "relation-breadcrumb-slot");
    const noticeSlot = element("div", "relation-notice-slot");
    const bodySlot = element("div", "relation-body-slot");
    const status = element("p", "relation-status", "正在读取关系依据…");
    status.setAttribute("role", "status");
    board.append(toolbar, breadcrumbSlot, noticeSlot, status, bodySlot);
    if (hideWhenEmpty) root.hidden = true;
    root.append(board);

    let activeSaveId = opts.saveId != null ? String(opts.saveId) : "";
    let worldlines = Array.isArray(opts.worldlines) ? [...opts.worldlines] : [];
    let activeFetchController = null;
    let currentData = null;
    let model = null;
    let showSecondHop = false;
    let trail = [];
    let currentMap = null;
    let fullscreen = null;
    let hopToggles = [];
    let worldlineSelectEl = null;

    signal.addEventListener("abort", () => {
      activeFetchController?.abort();
      currentMap?.destroy?.();
    }, { once: true });

    const baseParams = () => {
      const params = new URLSearchParams();
      for (const key of ["refId", "dossierId", "branchId", "versionId", "saveRef", "swipe", "protagonistSave", "protagonistId"]) {
        if (opts[key] != null && opts[key] !== "") params.set(key, opts[key]);
      }
      if (activeSaveId !== "") params.set("saveId", activeSaveId);
      return params;
    };

    const routeKey = () => baseParams().toString();
    const expanded = new Set();

    function stepKey(target) {
      if (!target) return "";
      const id = target.identity || target;
      return String(target.id || id.id || id.sourceRef || id.dossierId || normalizedName(target.name || id.name));
    }

    function syncWorldlineControl() {
      if (opts.hideWorldlineSwitcher || !worldlines.length) {
        if (worldlineSelectEl) {
          worldlineSelectEl.closest(".relation-worldline-wrap")?.remove();
          worldlineSelectEl = null;
        }
        return;
      }
      if (!worldlineSelectEl) {
        const wrap = element("label", "relation-worldline-wrap");
        wrap.append(element("span", "relation-worldline-label", "世界线"));
        const selectEl = element("select", "relation-worldline-select");
        selectEl.dataset.relationWorldline = "1";
        selectEl.setAttribute("aria-label", "切换存档世界线");
        selectEl.addEventListener("change", () => {
          const nextSaveId = selectEl.value;
          activeSaveId = nextSaveId;
          opts.onWorldlineChange?.(nextSaveId);
          reloadCurrentWorldline();
        }, { signal });
        wrap.append(selectEl);
        toolbarActions.prepend(wrap);
        worldlineSelectEl = selectEl;
      }
      worldlineSelectEl.replaceChildren();
      for (const wl of worldlines) {
        const opt = document.createElement("option");
        const val = wl.id != null ? String(wl.id) : (wl.saveId != null ? String(wl.saveId) : "");
        opt.value = val;
        opt.textContent = wl.label || wl.name || (val === "__entry_only__" ? "仅看世界书原设" : val || "默认主存档");
        opt.selected = val === activeSaveId;
        worldlineSelectEl.append(opt);
      }
    }

    function remember(focus = null) {
      try {
        const state = {
          route: routeKey(),
          mode: model?.lines?.size ? "map" : "list",
          selection: "",
          focus,
          secondHop: showSecondHop,
          expanded: [...expanded],
          offset: board.getBoundingClientRect().top,
        };
        history.replaceState({ ...history.state, mingdingRelation: state }, "", hash);
      } catch {
        // Ignore history restrictions in sandboxed frames
      }
    }

    async function fetchJson(url) {
      activeFetchController?.abort();
      activeFetchController = new AbortController();
      const reqSignal = AbortSignal.any([signal, activeFetchController.signal]);
      const response = await fetch(url, { signal: reqSignal });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "暂时无法读取角色关系。");
      return payload;
    }

    async function roamToNode(targetNode) {
      if (!targetNode || signal.aborted) return;
      const targetKey = stepKey(targetNode);
      const existingIdx = trail.findIndex(item => item.key === targetKey);
      if (existingIdx >= 0 && existingIdx < trail.length - 1) {
        jumpToTrailIndex(existingIdx);
        return;
      }
      const focusParams = buildFocusParams(targetNode, {
        saveId: activeSaveId,
        includeSecondHop: showSecondHop,
      });
      status.textContent = `正在切换关系中心至「${targetNode.name || "目标角色"}」…`;
      status.hidden = false;
      try {
        const payload = await fetchJson(`/api/studio/character-relations/focus?${focusParams}`);
        if (signal.aborted || !board.isConnected) return;
        const data = withoutSelfLinks(payload);
        if (Array.isArray(payload.worldlines) && payload.worldlines.length && !worldlines.length) {
          worldlines = payload.worldlines;
        }
        const entry = {
          key: stepKey(data.subject) || targetKey,
          name: data.subject?.name || targetNode.name || "目标角色",
          target: targetNode,
          data,
          saveId: activeSaveId,
        };
        trail = [...trail, entry];
        currentData = data;
        status.hidden = true;
        renderCurrentState();
      } catch (error) {
        if (error?.name === "AbortError" || signal.aborted) return;
        status.textContent = error instanceof Error ? error.message : "暂时无法切换关系中心。";
        status.hidden = false;
      }
    }

    function jumpToTrailIndex(idx) {
      if (!trail[idx]) return;
      const targetStep = trail[idx];
      trail = trail.slice(0, idx + 1);
      if (targetStep.saveId !== activeSaveId) {
        reloadCurrentWorldline();
        return;
      }
      currentData = targetStep.data;
      status.hidden = true;
      renderCurrentState();
    }

    function resetToOrigin() {
      if (trail.length <= 1) return;
      jumpToTrailIndex(0);
    }

    async function reloadCurrentWorldline() {
      if (signal.aborted || !board.isConnected) return;
      status.textContent = "正在按所选世界线刷新角色关系…";
      status.hidden = false;
      try {
        const activeStep = trail.at(-1);
        let payload;
        if (trail.length > 1 && activeStep?.target) {
          const focusParams = buildFocusParams(activeStep.target, {
            saveId: activeSaveId,
            includeSecondHop: showSecondHop,
          });
          payload = await fetchJson(`/api/studio/character-relations/focus?${focusParams}`);
        } else {
          payload = await fetchJson(`/api/studio/character-relations?${baseParams()}`);
        }
        if (signal.aborted || !board.isConnected) return;
        const data = withoutSelfLinks(payload);
        if (Array.isArray(payload.worldlines) && payload.worldlines.length && !opts.worldlines?.length) {
          worldlines = payload.worldlines;
        }
        currentData = data;
        if (trail.length) {
          trail[trail.length - 1] = {
            ...trail[trail.length - 1],
            name: data.subject?.name || trail[trail.length - 1].name,
            data,
            saveId: activeSaveId,
          };
        } else {
          trail = [{
            key: stepKey(data.subject),
            name: data.subject?.name || "当前角色",
            data,
            saveId: activeSaveId,
            isOrigin: true,
          }];
        }
        status.hidden = true;
        renderCurrentState();
      } catch (error) {
        if (error?.name === "AbortError" || signal.aborted) return;
        status.textContent = error instanceof Error ? error.message : "暂时无法刷新角色关系。";
        status.hidden = false;
      }
    }

    const callbacks = {
      onRoam: roamToNode,
      onOpenCharacterCard: typeof opts.onOpenCharacterCard === "function" ? opts.onOpenCharacterCard : null,
    };

    const getSecondHopCount = () => (currentData?.graph?.secondHop?.nodes || []).filter(n => !isUnindexedNode(n)).length;

    function toggleSecondHop() {
      if (!getSecondHopCount()) return;
      showSecondHop = !showSecondHop;
      model = graphModel(currentData, showSecondHop);
      for (const ctrl of hopToggles) ctrl.sync(showSecondHop);
      renderCurrentState({ keepFullscreen: true });
      remember();
    }

    const hopControl = {
      createButton() {
        const ctrl = createHopToggle(getSecondHopCount, toggleSecondHop);
        ctrl.sync(showSecondHop);
        hopToggles.push(ctrl);
        return ctrl.button;
      },
    };

    function renderCurrentState({ keepFullscreen = false } = {}) {
      if (!currentData) return;
      syncWorldlineControl();
      const secondHopCount = getSecondHopCount();
      if (!secondHopCount) showSecondHop = false;
      model = graphModel(currentData, showSecondHop);
      const hasGraph = model.lines.size > 0 || secondHopCount > 0;

      const crumb = renderBreadcrumb(trail, jumpToTrailIndex, resetToOrigin);
      breadcrumbSlot.replaceChildren(...(crumb ? [crumb] : []));
      breadcrumbSlot.hidden = !crumb;

      const focusNotice = renderFocusNotice(currentData, callbacks);
      noticeSlot.replaceChildren(...(focusNotice ? [focusNotice] : []));
      noticeSlot.hidden = !focusNotice;

      if (!keepFullscreen) {
        // Keep toolbar controls synced without destroying worldline select
        for (const node of [...toolbarActions.children]) {
          if (!node.classList.contains("relation-worldline-wrap")) node.remove();
        }
        hopToggles = [];
        if (hasGraph) {
          if (!fullscreen) {
            fullscreen = renderFullscreen(
              board,
              () => ({ model, trail, onJumpIndex: jumpToTrailIndex, onResetOrigin: resetToOrigin }),
              remember,
              hopControl,
              callbacks,
              signal,
            );
          }
          const inlineHop = hopControl.createButton();
          toolbarActions.append(inlineHop, fullscreen.opener);
        }
      }
      for (const ctrl of hopToggles) ctrl.sync(showSecondHop);

      currentMap?.destroy?.();
      currentMap = null;
      bodySlot.replaceChildren();

      if (hasGraph) {
        let selection = "";
        const evidence = element("section", "relation-inspector");
        evidence.id = "character-relations-evidence";
        evidence.setAttribute("aria-labelledby", "character-relations-inspector-title");
        evidence.hidden = true;
        const notice = element("p", "relation-announce");
        notice.setAttribute("role", "status");

        const select = (id, write = true) => {
          selection = selection === id ? "" : id;
          const relation = currentMap ? selectedRelation(model, currentMap.map, selection) : null;
          if (!relation) {
            selection = "";
            evidence.hidden = true;
            notice.textContent = "";
            if (write) remember();
            return;
          }
          const headingEl = element("h3", null, relation.title);
          headingEl.id = "character-relations-inspector-title";
          const tools = element("header", "relation-inspector-heading");
          tools.append(headingEl);
          evidence.replaceChildren(tools);
          if (relation.node && relation.node !== model.subject) {
            appendNodeActionStrip(evidence, relation.node, callbacks);
          }
          const count = appendEvidence(evidence, relation.edges, callbacks);
          evidence.hidden = false;
          notice.textContent = `${relation.title} · ${count} 份依据`;
          if (write) {
            tools.scrollIntoView({ block: "nearest" });
            remember();
          }
        };

        const mapView = element("div", "relation-map-view");
        mapView.id = "character-relations-map";
        const legend = renderLegend(model);
        if (legend) mapView.append(legend);
        currentMap = renderMap(model, select, remember, evidence.id, callbacks, signal);
        currentMap.map.append(evidence, notice);
        mapView.append(currentMap.map, renderCompactMap(model, expanded, remember, callbacks));

        const uncertainEvents = (currentData.eventLinks || []).filter(edge => edge.resolution !== "matched" && !isMissingEdge(edge));
        if (uncertainEvents.length) {
          const extra = element("details", "relation-unresolved-details");
          extra.append(element("summary", null, `另有 ${uncertainEvents.length} 条身份待确认的事件联动`));
          const extraList = element("div", "relation-list");
          renderGroup(extraList, "身份待确认的事件联动", uncertainEvents, true, callbacks);
          extra.append(extraList);
          mapView.append(extra);
        }
        bodySlot.append(mapView);
        currentMap.layout();
        fullscreen?.rebuild();
      } else {
        const indexedRelations = (currentData.relations || []).filter(edge => !isMissingEdge(edge));
        const indexedEvents = (currentData.eventLinks || []).filter(edge => !isMissingEdge(edge));
        const list = element("div", "relation-list");
        list.id = "character-relations-list";
        renderGroup(list, "酒馆现装世界书", indexedRelations.filter(edge => edge.source?.kind === "worldbook"), false, callbacks);
        renderGroup(list, "存档关系", indexedRelations.filter(edge => ["protagonist_save", "save"].includes(edge.source?.kind)), false, callbacks);
        renderGroup(list, "本地编辑稿", indexedRelations.filter(edge => ["protagonist", "draft"].includes(edge.source?.kind)), false, callbacks);
        renderGroup(list, "事件联动", indexedEvents, true, callbacks);
        if (!list.childElementCount && !focusNotice) {
          list.append(element("p", "relation-status", "当前暂无与其他独立角色条目的关联记录。"));
        }
        bodySlot.append(list);
      }
    }

    board.addEventListener("click", event => {
      const link = event.target.closest("a[href]");
      if (link && !link.hasAttribute("data-relation-focus") && ordinaryClick(event)) remember();
    }, { signal });

    try {
      const payload = await fetchJson(`/api/studio/character-relations?${baseParams()}`);
      if (signal.aborted || !board.isConnected) return null;
      const data = withoutSelfLinks(payload);
      if (Array.isArray(payload.worldlines) && payload.worldlines.length && !worldlines.length) {
        worldlines = payload.worldlines;
      }
      const initialModel = graphModel(data, false);
      const indexedRelations = (data.relations || []).filter(edge => !isMissingEdge(edge));
      const indexedEvents = (data.eventLinks || []).filter(edge => !isMissingEdge(edge));
      const hasAny = Boolean(
        initialModel.lines.size
        || initialModel.hasSecondHop
        || indexedRelations.length
        || indexedEvents.length
      );
      if (!hasAny) {
        if (hideWhenEmpty && !worldlines.length) {
          root.replaceChildren();
          root.hidden = true;
          return null;
        }
        if (hideWhenEmpty) root.hidden = false;
        syncWorldlineControl();
        status.textContent = "这份资料暂时没有可核对的独立角色关系或共同出场。";
        return {
          setSaveId(nextSaveId) {
            activeSaveId = nextSaveId != null ? String(nextSaveId) : "";
            return reloadCurrentWorldline();
          },
          roamTo: roamToNode,
          resetToOrigin,
          destroy: () => controller.abort(),
        };
      }
      if (hideWhenEmpty) root.hidden = false;
      const stored = history.state?.mingdingRelation;
      const restored = location.hash === hash && stored?.route === routeKey() ? stored : null;
      showSecondHop = Boolean(restored?.secondHop && initialModel.hasSecondHop);
      for (const item of restored?.expanded || []) expanded.add(item);
      currentData = data;
      trail = [{
        key: stepKey(data.subject),
        name: data.subject?.name || "当前角色",
        data,
        saveId: activeSaveId,
        isOrigin: true,
      }];
      status.hidden = true;
      renderCurrentState();
      if (restored && Number.isFinite(restored.offset)) {
        requestAnimationFrame(() => {
          if (!board.isConnected || signal.aborted) return;
          window.scrollBy(0, board.getBoundingClientRect().top - restored.offset);
        });
      } else if (location.hash === hash && board.isConnected) {
        board.scrollIntoView({ block: "start" });
      }
    } catch (error) {
      if (error?.name === "AbortError" || signal.aborted) return null;
      if (hideWhenEmpty) {
        root.replaceChildren();
        root.hidden = true;
        return null;
      }
      status.textContent = error instanceof Error && !(error instanceof SyntaxError)
        ? error.message : "暂时无法读取角色关系。";
    } finally {
      if (!hideWhenEmpty && !status.hidden && status.isConnected && location.hash === hash) {
        board.scrollIntoView({ block: "start" });
      }
    }

    return {
      setSaveId(nextSaveId) {
        activeSaveId = nextSaveId != null ? String(nextSaveId) : "";
        return reloadCurrentWorldline();
      },
      roamTo: roamToNode,
      resetToOrigin,
      destroy: () => controller.abort(),
    };
  }

  window.MingdingCharacterRelations = Object.freeze({
    mount,
    evidenceButtonLabel,
    buildFocusParams,
    graphModel,
    isUnindexedNode,
  });
})();
