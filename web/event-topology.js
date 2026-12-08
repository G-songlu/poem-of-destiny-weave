"use strict";

const topologyNodeWidth = 200;
const topologyNodeHeight = 84;
const eventNodeKinds = {
  entry: ["起点", "var(--destiny-green)"],
  scene: ["事件幕", "var(--destiny-blue)"],
  checkpoint: ["检查点", "var(--destiny-gold)"],
  condition: ["条件", "var(--destiny-amber)"],
  branch: ["分支", "var(--destiny-amber)"],
  parallel: ["并行", "var(--destiny-blue)"],
  timer: ["计时", "var(--destiny-blue)"],
  reward: ["奖励", "var(--destiny-green)"],
  end: ["结局", "var(--destiny-violet)"],
  opaque_block: ["原生锁定区", "var(--destiny-muted)"],
};
const eventEdgeKinds = {
  advance: ["推进", "var(--destiny-muted)", "none"],
  branch: ["分支", "var(--destiny-amber)", "6,4"],
  loop_back: ["回环", "var(--destiny-amber)", "4,3"],
  parallel_fork: ["并行分支", "var(--destiny-blue)", "6,4"],
  signal_emit: ["发送信号", "var(--destiny-blue)", "2,3"],
  exit: ["退出", "var(--destiny-green)", "none"],
};

function eventNodePosition(node, index = 0) {
  const x = Number(node.pos?.x ?? NaN), y = Number(node.pos?.y ?? NaN);
  return {
    x: Number.isFinite(x) ? x : 80 + index % 3 * 280,
    y: Number.isFinite(y) ? y : 70 + Math.floor(index / 3) * 165,
  };
}

function eventNodeType(node) {
  const kind = node.readonly ? "opaque_block" : node.kind;
  return eventNodeKinds[Object.hasOwn(eventNodeKinds, kind) ? kind : "scene"];
}

function eventEdgeType(edge) {
  return eventEdgeKinds[Object.hasOwn(eventEdgeKinds, edge.kind) ? edge.kind : "advance"];
}

function eventTopologyFit(nodes, topPadding = 93) {
  if (!nodes.length) return { x: 0, y: 0, w: 960, h: 460 };
  const positions = nodes.map(eventNodePosition);
  const padding = 18;
  const left = Math.min(...positions.map(p => p.x)) - padding;
  const top = Math.min(...positions.map(p => p.y)) - topPadding;
  return { x: left, y: top, w: Math.max(...positions.map(p => p.x)) + topologyNodeWidth + padding - left,
    h: Math.max(...positions.map(p => p.y)) + topologyNodeHeight + padding - top };
}

// Lay out short, rooted event trees for reading. Keep authored positions on
// larger graphs, loops, and paths with multiple incoming links.
function eventReadingLayout(graph, startId, stacked) {
  if (graph.edges.length !== graph.nodes.length - 1) return null;
  const levels = [];
  const seen = new Set();
  let row = [startId];
  while (row.length) {
    if (row.length > 2 || levels.length === (stacked ? 4 : 3)) return null;
    for (const id of row) {
      if (seen.has(id)) return null;
      seen.add(id);
    }
    levels.push(row);
    row = row.flatMap(id => graph.outgoing.get(id).map(edge => edge.to));
  }
  if (seen.size !== graph.nodes.length) return null;
  const positions = new Map(levels.flatMap((ids, level) => ids.map((id, index) => {
    const offset = index - (ids.length - 1) / 2;
    return [id, stacked ? { x: 112 + offset * 224, y: level * 147 } : { x: level * 380, y: 84 + offset * 168 }];
  })));
  return { ...graph, nodes: graph.nodes.map(node => ({ ...node, pos: positions.get(node.id) })) };
}

function eventTopologyEdgeRoute(from, to, kind) {
  const width = topologyNodeWidth, height = topologyNodeHeight;
  if (from.x === to.x && from.y === to.y) {
    return { path: `M ${from.x + width * .7} ${from.y} C ${from.x + width + 35} ${from.y - 95}, ${from.x - 35} ${from.y - 95}, ${from.x + width * .3} ${from.y - 3}`,
      labelX: from.x + width / 2, labelY: from.y - 68, labelWidth: width };
  }
  if (kind === "loop_back") {
    const leftward = to.x < from.x;
    const sx = from.x + width * (leftward ? .35 : .65);
    const tx = to.x + width * (leftward ? .65 : .35);
    const bend = Math.min(from.y, to.y) - 70;
    return { path: `M ${sx} ${from.y} C ${sx} ${bend}, ${tx} ${bend}, ${tx} ${to.y - 3}`,
      labelX: (sx + tx) / 2, labelY: bend + 5, labelWidth: width };
  }
  const dx = to.x - from.x, dy = to.y - from.y;
  if (Math.abs(dx) / width >= Math.abs(dy) / height) {
    const sx = from.x + (dx > 0 ? width : 0);
    const tx = to.x + (dx > 0 ? -3 : width + 3);
    const sy = from.y + height / 2, ty = to.y + height / 2;
    const mid = (sx + tx) / 2;
    // Put divergent labels toward their own branch when several paths leave one node.
    return { path: `M ${sx} ${sy} C ${mid} ${sy}, ${mid} ${ty}, ${tx} ${ty}`,
      labelX: mid, labelY: sy * .25 + ty * .75 - (sy === ty ? 22 : 13), labelWidth: Math.max(80, Math.abs(tx - sx) - 10) };
  }
  const sy = from.y + (dy > 0 ? height : 0);
  const ty = to.y + (dy > 0 ? -3 : height + 3);
  const sx = from.x + width / 2, tx = to.x + width / 2;
  const mid = (sy + ty) / 2;
  return { path: `M ${sx} ${sy} C ${sx} ${mid}, ${tx} ${mid}, ${tx} ${ty}`,
    labelX: tx, labelY: ty + (dy > 0 ? -24 : 24), labelWidth: width };
}

function renderEventTopology(graph, { id, viewBox, selectedId = null, interactive = false, reading = false }) {
  const nodes = graph.nodes || [], byId = new Map(nodes.map((node, index) => [node.id, eventNodePosition(node, index)]));
  const marker = esc(id + "-arrow");
  const edgeLabels = [];
  const edges = (graph.edges || []).map(edge => {
    const from = byId.get(edge.from), to = byId.get(edge.to);
    if (!from || !to) return "";
    const [kind, color, dash] = eventEdgeType(edge);
    const condition = [edge.label, edge.exit_condition].filter(Boolean).join(" · ");
    const { path, labelX, labelY, labelWidth } = eventTopologyEdgeRoute(from, to, edge.kind);
    if (reading && (condition || edge.kind !== "advance")) {
      edgeLabels.push(`<foreignObject data-edge-label="${esc(edge.id)}" x="${labelX - labelWidth / 2}" y="${labelY - 19}" width="${labelWidth}" height="38">
        <div xmlns="http://www.w3.org/1999/xhtml" class="event-edge-label" style="--event-edge-color:${color}"><span>${esc(condition || kind)}</span></div>
      </foreignObject>`);
    }
    return `<path data-edge-id="${esc(edge.id)}" d="${path}" fill="none" style="stroke:${color}"
      stroke-width="2" stroke-dasharray="${dash}" marker-end="url(#${marker})"><title>${esc([kind, condition].filter(Boolean).join(" · "))}</title></path>`;
  }).join("");
  const cards = nodes.map(node => {
    const [kind, color] = eventNodeType(node);
    const isSelected = selectedId === node.id;
    const { x, y } = byId.get(node.id);
    const title = String(node.title || node.id);
    const preview = String(node.fact || node.cue || node.text || "").replace(/\s+/g, " ");
    return `<g data-node-id="${esc(node.id)}" transform="translate(${x}, ${y})"${isSelected ? ' data-selected="true"' : ""}
      ${interactive ? `tabindex="0" role="button" aria-label="${esc(kind + " " + title)}" aria-pressed="${isSelected}"` : 'style="cursor:grab;"'}>
      <title>${esc(title)}</title>
      <rect width="${topologyNodeWidth}" height="${topologyNodeHeight}" rx="9"
        style="fill:var(--event-node-fill,var(${!interactive && isSelected ? "--destiny-selected" : "--destiny-panel"}));
          stroke:var(--event-node-stroke,${!interactive && isSelected ? "var(--destiny-bright)" : color})" stroke-width="${!interactive && isSelected ? 2.5 : 1.5}" />
      ${reading ? `<foreignObject x="13" y="8" width="${topologyNodeWidth - 26}" height="${topologyNodeHeight - 16}" aria-hidden="true">
        <div xmlns="http://www.w3.org/1999/xhtml" class="event-diagram-node" style="--event-node-color:${color}">
          <span>${esc(kind)}</span><strong>${esc(title)}</strong>
        </div></foreignObject>` : `<text x="12" y="22" font-size="11" style="fill:${color}">${esc(kind)}</text>
        <text class="node-title-lbl" x="12" y="45" font-size="13" font-weight="600" style="fill:var(--destiny-text)">${esc(title.slice(0, 14))}${title.length > 14 ? "…" : ""}</text>
        <text x="12" y="67" font-size="11" style="fill:var(--destiny-muted)">${esc(preview.slice(0, 16))}${preview.length > 16 ? "…" : ""}</text>`}
    </g>`;
  }).join("");
  const { x, y, w, h } = viewBox;
  return `<svg id="${esc(id)}" class="topo-svg" viewBox="${x} ${y} ${w} ${h}"${reading ? ` width="${w}" height="${h}"` : ""}${interactive ? ' role="group" aria-label="事件流程图节点"' : ""}>
    <defs><marker id="${marker}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
      <path d="M 0 1 L 10 5 L 0 9 z" style="fill:var(--destiny-muted)" />
    </marker></defs>
    ${edges}${edgeLabels.join("")}${cards}
  </svg>`;
}
