import fs from "node:fs";
import crypto from "node:crypto";
import * as acorn from "./vendor/acorn.mjs";

/**
 * 1:1 字符偏移保持的 EJS 掩码器（零执行，纯文本替换）。
 * 将非 JS 文本与注释等长替换为空格（保留 \n），并处理输出表达式标签。
 */
function maskEjsToJs(content) {
  const len = content.length;
  const out = new Array(len);
  for (let i = 0; i < len; i++) {
    out[i] = content[i] === "\n" ? "\n" : " ";
  }

  const blocks = [];
  let idx = 0;
  while (idx < len) {
    const open = content.indexOf("<%", idx);
    if (open === -1) break;
    const close = content.indexOf("%>", open + 2);
    if (close === -1) {
      return { masked: null, blocks, error: `Unclosed EJS tag at offset ${open}` };
    }
    const innerStart = open + 2;
    const tagChar = content[innerStart];
    const isComment = tagChar === "#";
    const isOutput = tagChar === "-" || tagChar === "=";

    let codeStart = innerStart;
    if (tagChar === "_" || tagChar === "-" || tagChar === "=" || tagChar === "#") {
      codeStart += 1;
    }
    let codeEnd = close;
    if (codeEnd > codeStart && (content[codeEnd - 1] === "_" || content[codeEnd - 1] === "-")) {
      codeEnd -= 1;
    }

    blocks.push({
      open,
      close: close + 2,
      kind: isComment ? "comment" : isOutput ? "output" : "script",
      codeStart,
      codeEnd,
    });

    if (!isComment) {
      if (isOutput) {
        // 用等长空白保留原代码字符，仅检查末尾是否有分号；用空隙填入 '(' 与 ');' 保持合法表达式语句
        for (let i = codeStart; i < codeEnd; i++) {
          out[i] = content[i];
        }
        const trimmed = content.slice(codeStart, codeEnd).trim();
        if (trimmed.length > 0 && !trimmed.endsWith(";")) {
          // open..open+3 至少有 "<%-" 3个字符，close..close+2 有 "%>" 2个字符
          out[open + 2] = "(";
          out[close] = ")";
          out[close + 1] = ";";
        }
      } else {
        for (let i = codeStart; i < codeEnd; i++) {
          out[i] = content[i];
        }
      }
    }
    idx = close + 2;
  }

  return { masked: out.join(""), blocks, error: null };
}

function sha256Text(s) {
  return crypto.createHash("sha256").update(s, "utf8").digest("hex");
}

function getPropKeyName(prop) {
  if (!prop || prop.type !== "Property") return null;
  if (prop.computed) return null;
  if (prop.key.type === "Identifier") return prop.key.name;
  if (prop.key.type === "Literal") return String(prop.key.value);
  return null;
}

/**
 * 纯静态求值 AST 节点（不执行任何代码，遇到动态表达式标记 dynamic）。
 */
function evalStaticNode(node, content) {
  if (!node) return { value: null, dynamic: true };
  switch (node.type) {
    case "Literal":
      return { value: node.value, dynamic: false };
    case "TemplateLiteral":
      if (node.expressions.length === 0) {
        return { value: node.quasis.map((q) => q.value.cooked).join(""), dynamic: false };
      }
      return { value: content.slice(node.start, node.end), dynamic: true };
    case "UnaryExpression":
      if (node.operator === "-" && node.argument.type === "Literal" && typeof node.argument.value === "number") {
        return { value: -node.argument.value, dynamic: false };
      }
      if (node.operator === "+" && node.argument.type === "Literal" && typeof node.argument.value === "number") {
        return { value: +node.argument.value, dynamic: false };
      }
      return { value: content.slice(node.start, node.end), dynamic: true };
    case "ArrayExpression": {
      const arr = [];
      let dyn = false;
      for (const el of node.elements) {
        if (!el) {
          arr.push(null);
          continue;
        }
        const res = evalStaticNode(el, content);
        if (res.dynamic) dyn = true;
        arr.push(res.value);
      }
      return { value: arr, dynamic: dyn };
    }
    case "ObjectExpression": {
      const obj = {};
      let dyn = false;
      for (const prop of node.properties) {
        if (prop.type === "SpreadElement") {
          dyn = true;
          continue;
        }
        const k = getPropKeyName(prop);
        if (k === null) {
          dyn = true;
          continue;
        }
        const res = evalStaticNode(prop.value, content);
        if (res.dynamic) dyn = true;
        obj[k] = res.value;
      }
      return { value: obj, dynamic: dyn };
    }
    default:
      return { value: content.slice(node.start, node.end), dynamic: true };
  }
}

function galleryProperty(object, name) {
  for (let index = object.properties.length - 1; index >= 0; index--) {
    const property = object.properties[index];
    const key = getPropKeyName(property);
    if (key === null) return null; // A spread or computed key could override the earlier value.
    if (key === name) return property.kind === "init" ? property.value : null;
  }
  return null;
}

function galleryString(node, content) {
  if (node?.type !== "Literal" && node?.type !== "TemplateLiteral") return null;
  const { value, dynamic } = evalStaticNode(node, content);
  return !dynamic && typeof value === "string" ? value : null;
}

function galleryLiterals(node, content) {
  if (node?.type !== "ArrayExpression") return [];
  const gallery = [];
  for (const item of node.elements) {
    const direct = galleryString(item, content);
    if (direct !== null) {
      gallery.push(direct);
    } else if (item?.type === "ObjectExpression") {
      const urls = galleryProperty(item, "sources");
      gallery.push({
        title: galleryString(galleryProperty(item, "title"), content),
        sources: urls?.type === "ArrayExpression"
          ? urls.elements.map(url => galleryString(url, content)).filter(url => url !== null)
          : [],
        url: galleryString(galleryProperty(item, "url"), content),
        src: galleryString(galleryProperty(item, "src"), content),
      });
    }
  }
  return gallery;
}

/**
 * 提取 ObjectExpression 中各顶层项及其子字段的精确 span。
 */
function extractNamedObject(objNode, content, name) {
  const items = [];
  if (!objNode || objNode.type !== "ObjectExpression") return items;

  for (const prop of objNode.properties) {
    if (prop.type !== "Property") continue;
    const itemName = getPropKeyName(prop);
    if (itemName === null) continue;
    const itemVal = evalStaticNode(prop.value, content);
    const rawText = content.slice(prop.start, prop.end);
    const valRaw = content.slice(prop.value.start, prop.value.end);

    const fieldSpans = {};
    if (prop.value.type === "ObjectExpression") {
      for (const sub of prop.value.properties) {
        if (sub.type !== "Property") continue;
        const subKey = getPropKeyName(sub);
        if (subKey === null) continue;
        const subValRaw = content.slice(sub.value.start, sub.value.end);
        fieldSpans[subKey] = {
          prop_start: sub.start,
          prop_end: sub.end,
          val_start: sub.value.start,
          val_end: sub.value.end,
          val_sha256: sha256Text(subValRaw),
          node_type: sub.value.type,
        };
        if (subKey === "效果" && sub.value.type === "ObjectExpression") {
          const effSpans = {};
          for (const ef of sub.value.properties) {
            if (ef.type !== "Property") continue;
            const efKey = getPropKeyName(ef);
            if (efKey === null) continue;
            const efValRaw = content.slice(ef.value.start, ef.value.end);
            effSpans[efKey] = {
              prop_start: ef.start,
              prop_end: ef.end,
              val_start: ef.value.start,
              val_end: ef.value.end,
              val_sha256: sha256Text(efValRaw),
              node_type: ef.value.type,
            };
          }
          fieldSpans["效果_subspans"] = effSpans;
        }
      }
    }

    items.push({
      name: itemName,
      value: itemVal.value,
      dynamic: itemVal.dynamic,
      ...(name === "profile" && itemName === "gallery"
        ? { gallery_literals: galleryLiterals(galleryProperty(objNode, "gallery"), content) } : {}),
      prop_start: prop.start,
      prop_end: prop.end,
      val_start: prop.value.start,
      val_end: prop.value.end,
      span_sha256: sha256Text(rawText),
      val_sha256: sha256Text(valRaw),
      field_spans: fieldSpans,
    });
  }
  return items;
}

function walkAst(node, visitor) {
  if (!node || typeof node !== "object") return;
  visitor(node);
  for (const key of Object.keys(node)) {
    if (key === "loc" || key === "start" || key === "end") continue;
    const child = node[key];
    if (Array.isArray(child)) {
      for (const c of child) walkAst(c, visitor);
    } else if (child && typeof child.type === "string") {
      walkAst(child, visitor);
    }
  }
}

function extractWorkshopMeta(content) {
  const re = /<%#\s*poem-workshop-meta:v1-start\s*(\{[\s\S]*?\})\s*poem-workshop-meta:v1-end\s*%>/g;
  const metas = [];
  let m;
  while ((m = re.exec(content)) !== null) {
    try {
      metas.push(JSON.parse(m[1]));
    } catch {
      metas.push({ parse_error: true, raw: m[1] });
    }
  }
  return metas;
}

function extractEventStructure(content) {
  const blocks = [];
  const evRe = /<event>([\s\S]*?)<\/event>/gi;
  let m;
  while ((m = evRe.exec(content)) !== null) {
    const raw = m[0];
    blocks.push({
      kind: "event",
      id: null,
      start: m.index,
      end: m.index + raw.length,
      sha256: sha256Text(raw),
      length: raw.length,
    });
  }
  const cpRe = /<checkPoint\b([^>]*)>([\s\S]*?)<\/checkPoint>/gi;
  while ((m = cpRe.exec(content)) !== null) {
    const raw = m[0];
    const attrs = m[1] || "";
    const idMatch = attrs.match(/\bid\s*=\s*["']([^"']+)["']/i);
    blocks.push({
      kind: "checkPoint",
      id: idMatch ? idMatch[1] : null,
      start: m.index,
      end: m.index + raw.length,
      sha256: sha256Text(raw),
      length: raw.length,
    });
  }
  const cpCommentRe = /<!--\s*checkPoint\s*-->/gi;
  while ((m = cpCommentRe.exec(content)) !== null) {
    const raw = m[0];
    blocks.push({
      kind: "checkPoint_marker",
      id: null,
      start: m.index,
      end: m.index + raw.length,
      sha256: sha256Text(raw),
      length: raw.length,
    });
  }
  blocks.sort((a, b) => a.start - b.start);
  return blocks;
}

function detectMacroHazards(content, blocks) {
  const hazards = [];
  const macroRe = /(\{\{|\}\}|<user>|<char>)/i;
  for (const b of blocks) {
    const raw = content.slice(b.open, b.close);
    const hit = macroRe.exec(raw);
    if (hit) {
      hazards.push({
        start: b.open,
        end: b.close,
        kind: b.kind,
        token: hit[1],
        snippet: raw.slice(0, 120),
        reason: `EJS ${b.kind} 块内包含裸酒馆宏符号 ${hit[1]}，模板执行前会被宏替换破坏脚本`,
      });
    }
  }
  return hazards;
}

function extractJsonPatches(content) {
  const patches = [];
  const uvRe = /<UpdateVariable>([\s\S]*?)(?:<\/UpdateVariable>|<!--\s*SYSTEM_COMMAND_END|<%|$)/g;
  const objRe = /\{[^{}]*"op"\s*:\s*"(?:replace|delta|insert|remove|move|add|copy|test)"[^{}]*\}/g;
  let um;
  const seen = new Set();
  while ((um = uvRe.exec(content)) !== null) {
    const seg = um[1];
    let om;
    while ((om = objRe.exec(seg)) !== null) {
      const key = `${um.index + om.index}:${om[0]}`;
      if (seen.has(key)) continue;
      seen.add(key);
      try {
        const parsed = JSON.parse(om[0]);
        patches.push({
          ...parsed,
          invalid_official_op: parsed.op === "add",
          start: um.index + om.index,
          end: um.index + om.index + om[0].length,
        });
      } catch {
        patches.push({
          raw: om[0],
          parse_error: true,
          invalid_official_op: false,
          start: um.index + om.index,
          end: um.index + om.index + om[0].length,
        });
      }
    }
  }
  // Fallback scan anywhere for standalone Patch lines if not inside <UpdateVariable>
  let gm;
  while ((gm = objRe.exec(content)) !== null) {
    const already = patches.some((p) => gm.index >= p.start && gm.index < p.end);
    if (!already) {
      try {
        const parsed = JSON.parse(gm[0]);
        patches.push({
          ...parsed,
          invalid_official_op: parsed.op === "add",
          start: gm.index,
          end: gm.index + gm[0].length,
        });
      } catch {
        // ignore invalid fragment outside UpdateVariable
      }
    }
  }
  return patches;
}

function parseEntry(entry) {
  const uid = entry.uid;
  const content = String(entry.content ?? "");
  const workshopMetas = extractWorkshopMeta(content);
  const jsonPatches = extractJsonPatches(content);
  const eventBlocks = extractEventStructure(content);

  if (!content.includes("<%")) {
    return {
      uid,
      has_ejs: false,
      ejs_block_count: 0,
      syntax_ok: true,
      syntax_error: null,
      workshop_metas: workshopMetas,
      objects: emptyObjects(),
      var_calls: [],
      json_patches: jsonPatches,
      event_blocks: eventBlocks,
      macro_hazards: [],
      init_risks: [],
      ejs_blocks: [],
    };
  }

  const { masked, blocks, error: maskError } = maskEjsToJs(content);
  const macroHazards = detectMacroHazards(content, blocks);
  if (maskError) {
    return {
      uid,
      has_ejs: true,
      ejs_block_count: blocks.length,
      syntax_ok: false,
      syntax_error: maskError,
      workshop_metas: workshopMetas,
      objects: emptyObjects(),
      var_calls: [],
      json_patches: jsonPatches,
      event_blocks: eventBlocks,
      macro_hazards: macroHazards,
      init_risks: [],
      ejs_blocks: blocks,
    };
  }

  let ast;
  try {
    ast = acorn.parse(masked, {
      ecmaVersion: "latest",
      sourceType: "script",
      allowReturnOutsideFunction: true,
      locations: true,
    });
  } catch (err) {
    return {
      uid,
      has_ejs: true,
      ejs_block_count: blocks.length,
      syntax_ok: false,
      syntax_error: `${err.message} (pos ${err.pos})`,
      workshop_metas: workshopMetas,
      objects: emptyObjects(),
      var_calls: [],
      json_patches: jsonPatches,
      event_blocks: eventBlocks,
      macro_hazards: macroHazards,
      init_risks: [],
      ejs_blocks: blocks,
    };
  }

  const objects = emptyObjects();
  const targetNames = new Set(Object.keys(objects));
  const aliases = { 技能: "skillObj", 装备: "gearObj", 道具: "bagObj", 背包: "bagObj",
    资产: "houseObj", 状态效果: "statusObj" };
  const varCalls = [];
  const customTierColors = new Set();
  let hasSkillCountCheck = false;
  let emptyBagObjDeclared = false;
  const setvarTargets = [];

  walkAst(ast, (node) => {
    if (node.type === "Property" && getPropKeyName(node) === "custom_tiercolor") {
      const color = evalStaticNode(node.value, content);
      if (!color.dynamic && typeof color.value === "string") {
        customTierColors.add(color.value);
      }
    }
    if (
      node.type === "VariableDeclarator" &&
      node.id?.type === "Identifier" &&
      node.id.name === "bagObj" &&
      node.init?.type === "ObjectExpression" &&
      node.init.properties.length === 0
    ) {
      emptyBagObjDeclared = true;
    }
    if (node.type === "Identifier" && node.name === "skillCount") {
      hasSkillCountCheck = true;
    } else if (
      node.type === "BinaryExpression" &&
      node.left?.type === "MemberExpression" &&
      node.left.property?.type === "Identifier" &&
      node.left.property.name === "length" &&
      content.slice(node.left.start, node.left.end).includes("技能")
    ) {
      hasSkillCountCheck = true;
    }

    if (
      node.type === "VariableDeclarator" &&
      node.id?.type === "Identifier" &&
      targetNames.has(node.id.name) &&
      node.init?.type === "ObjectExpression"
    ) {
      objects[node.id.name].push(...extractNamedObject(node.init, content, node.id.name));
    } else if (
      node.type === "AssignmentExpression" &&
      node.left?.type === "Identifier" &&
      targetNames.has(node.left.name) &&
      node.right?.type === "ObjectExpression"
    ) {
      objects[node.left.name].push(...extractNamedObject(node.right, content, node.left.name));
    } else if (
      node.type === "Property" &&
      node.value?.type === "ObjectExpression"
    ) {
      const k = getPropKeyName(node);
      if (Object.hasOwn(aliases, k) && objects[aliases[k]].length === 0) {
        objects[aliases[k]].push(...extractNamedObject(node.value, content, aliases[k]));
      } else if (k === "登神长阶") {
        for (const item of extractNamedObject(node.value, content)) {
          if ((item.name === "神位" || item.name === "神国") && !item.dynamic) {
            const value = typeof item.value === "string" ? { 名称: item.value } : item.value;
            if (typeof value?.名称 === "string" && value.名称.trim()) {
              objects.elementObj.push({ ...item, name: value.名称, value, inferred_subtype: item.name });
            }
          }
        }
        for (const sub of node.value.properties) {
          if (sub.type !== "Property" || sub.value?.type !== "ObjectExpression") continue;
          const sk = getPropKeyName(sub);
          if (!["要素", "权能", "法则"].includes(sk)) continue;
          const extracted = extractNamedObject(sub.value, content).map((it) => ({ ...it, inferred_subtype: sk }));
          objects.elementObj.push(...extracted);
        }
      }
    } else if (node.type === "CallExpression" && node.callee?.type === "Identifier") {
      const fn = node.callee.name;
      if (fn === "setvar" || fn === "getvar" || fn === "getMessageVar" || fn === "setMessageVar" || fn === "setLocalVar") {
        const arg0 = node.arguments[0] ? evalStaticNode(node.arguments[0], content) : null;
        const arg1 = node.arguments[1] && node.arguments[1].type === "Identifier" ? node.arguments[1].name : null;
        const callRec = {
          fn,
          path_expr: arg0 ? arg0.value : null,
          path_dynamic: arg0 ? arg0.dynamic : true,
          arg1_ident: arg1,
          start: node.start,
          end: node.end,
        };
        varCalls.push(callRec);
        if (fn === "setvar") {
          const isEmptyInlineObj = node.arguments[1]?.type === "ObjectExpression" && node.arguments[1].properties.length === 0;
          setvarTargets.push({
            ...callRec,
            is_empty_obj: isEmptyInlineObj || (arg1 === "bagObj" && emptyBagObjDeclared),
          });
        }
      }
    }
  });

  const initRisks = [];
  const overwriteCalls = setvarTargets.filter((c) => {
    const p = String(c.path_expr || "");
    return p.includes(".技能") || p.includes(".装备") || p.includes(".背包") || p.includes(".资产") || ["skillObj", "gearObj", "bagObj", "houseObj"].includes(c.arg1_ident);
  });
  if (hasSkillCountCheck && overwriteCalls.length > 0) {
    initRisks.push({
      kind: "skillcount_overwrite",
      start: overwriteCalls[0].start,
      end: overwriteCalls[0].end,
      paths: overwriteCalls.map((c) => String(c.path_expr || c.arg1_ident || "")),
      reason: "使用 skillCount 阈值判定并整份 setvar 覆盖技能/装备/背包，旧档已有成长或融合技能降数时可能清空原有装备与背包",
    });
  }
  const emptyBagCalls = setvarTargets.filter((c) => String(c.path_expr || "").includes(".背包") && c.is_empty_obj);
  if (emptyBagCalls.length > 0) {
    initRisks.push({
      kind: "empty_bag_overwrite",
      start: emptyBagCalls[0].start,
      end: emptyBagCalls[0].end,
      paths: emptyBagCalls.map((c) => String(c.path_expr || "")),
      reason: "存在向 stat_data.关系列表.<角色>.背包 写入空对象 {} 的逻辑，可能清空玩家原有背包物品",
    });
  }

  return {
    uid,
    has_ejs: true,
    ejs_block_count: blocks.length,
    syntax_ok: true,
    syntax_error: null,
    workshop_metas: workshopMetas,
    objects,
    custom_tiercolors: [...customTierColors],
    var_calls: varCalls,
    json_patches: jsonPatches,
    event_blocks: eventBlocks,
    macro_hazards: macroHazards,
    init_risks: initRisks,
    ejs_blocks: blocks,
  };
}

function emptyObjects() {
  return { skillObj: [], gearObj: [], elementObj: [], profile: [], bagObj: [], houseObj: [], statusObj: [] };
}

const rawInput = fs.readFileSync(0, "utf8");
const payload = JSON.parse(rawInput);
const results = (payload.entries || []).map(parseEntry);
process.stdout.write(JSON.stringify({ results }));
