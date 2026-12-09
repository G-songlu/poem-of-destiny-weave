// 1D/2D combat protocol parser, tactical axis/grid view, and replay renderer.
// Report content is always escaped plain text.
(() => {
  // Action types use the unchanged protocol headings, including movement/escape.
  function battleStageType(title) {
    if (/^攻[击擊]行[动動]$/.test(title.trim())) return '攻击行动';
    if (/^[战戰][术術][动動]作(?:\s*[-－—–]\s*.+)?$/.test(title.trim())) return '战术动作';
    return title;
  }

  // Use the current action's rows to resolve its display name.
  function actorFromActionRows(stageType, rows) {
    const fieldPattern = stageType === '攻击行动'
      ? /^\s*攻方\s*[:：]\s*(.*?)\s*$/
      : /^战术动作(?:\s*[-—–－]|$)/.test(stageType)
        ? /^\s*(?:单位|單位)\s*[:：]\s*(.*?)\s*$/
        : null;
    if (!fieldPattern) return null;
    for (const row of rows) {
      for (const field of String(row).split(/[|｜]/)) {
        const match = fieldPattern.exec(field);
        if (!match) continue;
        const value = match[1].trim();
        const wrapped = /^\[([^\[\]\r\n]*)\]$/.exec(value);
        return (wrapped ? wrapped[1].trim() : value) || null;
      }
    }
    return null;
  }

  function parseActionInfo(text) {
    const content = text.trim();
    const blocks = [...content.matchAll(/<action_info>((?:(?!<\/?action_info>)[\s\S])*?)<\/action_info>/gi)];
    return blocks.length ? blocks.map(match => parsePanelContent(match[1])) : [parsePanelContent(content)];
  }

  function parsePanelContent(content) {
    const lines = content.split('\n').map(line => line.trim()).filter(Boolean);
    const sections = [];
    let currentSection = null;
    lines.forEach(line => {
      const titleMatch = line.match(/^\{(.+?)\}$/);
      if (titleMatch) {
        if (currentSection) sections.push(currentSection);
        currentSection = { title: titleMatch[1], stageType: battleStageType(titleMatch[1]), rows: [] };
        return;
      }
      if (line.startsWith('|') && line.endsWith('|') && currentSection) {
        currentSection.rows.push(line.slice(1, -1).trim());
      }
    });
    if (currentSection) sections.push(currentSection);
    // Display names are derived only after each section's own rows are complete.
    // Original headings stay unchanged for raw-output matching and navigation.
    sections.forEach(section => {
      section.displayTitle = section.title;
      const actor = actorFromActionRows(section.stageType, section.rows);
      if (actor) section.displayTitle = actor + ': ' + section.title;
    });
    return { sections };
  }

  const AxisNames = (() => {
    const position = /[（(]\s*位置\s*[\[【［]?\s*(?:[（(]\s*[+-]?\d+\s*[,，]\s*[+-]?\d+\s*[)）]|[+-]?\d+)\s*[\]】］]?\s*(?=[,，;；)）])/g;
    const separator = /^\s*(?:[—–]+|->|→|[,，;；、\/／])?\s*/;
    const listSeparator = /[、\/／]/;
    const leadingMark = /^【\s*(蓝方|藍方|红方|紅方)\s*】/;
    const anyMark = /[【\[［(（]\s*(蓝方|藍方|红方|紅方)\s*[】\]］)）]/;
    const followingGroup = /^\s*(\(([^()]*)\)|（([^（）]*)）)/;

    // The faction mark, wherever and however it is written, as a leading 【蓝方】; [艾琳](重伤) loses the template's square brackets.
    function normalize(name) {
      let text = String(name).trim();
      const found = text.match(anyMark);
      if (found && !(found.index === 0 && leadingMark.test(text))) text = '【' + found[1] + '】' + (text.slice(0, found.index) + text.slice(found.index + found[0].length)).trim();
      return text.replace(/^(【[^【】]*】\s*)?[\[［]([^\[\]［］]+)[\]］](?=\s*[（(])/, (all, faction = '', inner) => faction + inner.trim());
    }

    // Names before one "(位置X, …)", split at top-level separators; a name without a faction mark takes the previous one's.
    function split(text) {
      const names = [];
      let start = 0, depth = 0;
      for (let i = 0; i <= text.length; i++) {
        const ch = text[i];
        if (ch && /[（(\[【［]/.test(ch)) depth++;
        else if (ch && /[)）\]】］]/.test(ch)) depth = Math.max(0, depth - 1);
        if (i === text.length || (depth === 0 && listSeparator.test(ch))) {
          const name = text.slice(start, i).trim();
          if (name) names.push(name);
          start = i + 1;
        }
      }
      let faction = '';
      return names.map(normalize).map(name => {
        const own = name.match(leadingMark);
        if (own) { faction = own[0]; return name; }
        return faction + name;
      });
    }

    // The axis text (after "位置轴:") with every unit written "名称(位置X, …)" and joined by " — ".
    function expand(text) {
      const source = String(text), units = [];
      let end = 0, changed = false;
      for (const match of source.matchAll(position)) {
        if (match.index < end) continue;
        let depth = 1, close = match.index + match[0].length;
        for (; close < source.length; close++) {
          if (/[（(]/.test(source[close])) depth++;
          else if (/[)）]/.test(source[close]) && --depth === 0) break;
        }
        if (depth !== 0) continue;
        const chunk = source.slice(end, match.index), lead = chunk.match(separator)[0];
        if (listSeparator.test(lead)) changed = true;
        const raw = chunk.slice(lead.length).trim(), names = split(raw);
        if (names.length > 1 || (names.length === 1 && names[0] !== raw)) changed = true;
        // Bracket groups right after the position, other than a faction mark, are this unit's notes, so that the next
        // unit's name starts at its own faction mark. After the last unit they are left alone.
        let annotation = source.slice(match.index, close + 1), next = close + 1, group;
        while ((group = source.slice(next).match(followingGroup)) && !/位置/.test(group[1]) && !anyMark.test(group[1])
          && /[（(]\s*位置/.test(source.slice(next + group[0].length))) {
          const note = (group[2] ?? group[3]).trim();
          if (note) annotation = annotation.slice(0, -1) + ', ' + note + annotation.slice(-1);
          next += group[0].length;
          changed = true;
        }
        for (const name of names) units.push(name + annotation);
        end = next;
      }
      return changed && units.length ? units.join(' — ') + source.slice(end) : source;
    }

    return { expand };
  })();

  // Faction colors follow explicit labels in each snapshot.
  function axisCleanName(value) {
    const text = String(value).trim();
    return /^[\[【][^\[\]【】]+[\]】]$/.test(text) ? text.slice(1, -1).trim() : text;
  }

  const CARDINAL_META = Object.freeze({
    E: { code: 'E', label: '东', arrow: '→' },
    W: { code: 'W', label: '西', arrow: '←' },
    N: { code: 'N', label: '北', arrow: '↑' },
    S: { code: 'S', label: '南', arrow: '↓' },
  });

  function parseCardinal(raw) {
    const token = String(raw || '').trim().replace(/^[\[【(（]|[\]】)）]$/g, '').trim();
    if (/^(?:东|東|E|\+X|→)$/i.test(token)) return 'E';
    if (/^(?:西|W|-X|←)$/i.test(token)) return 'W';
    if (/^(?:北|N|\+Y|↑)$/i.test(token)) return 'N';
    if (/^(?:南|S|-Y|↓)$/i.test(token)) return 'S';
    return null;
  }

  function gridDistance2D(ax, ay, bx, by) {
    const dx = Math.abs(Number(ax) - Number(bx));
    const dy = Math.abs(Number(ay) - Number(by));
    const s = dx * dx + dy * dy;
    const d = s === 0 ? 0 : Math.ceil(Math.sqrt(s) - 1e-12);
    return { dx, dy, s, d };
  }

  function project2D(ox, oy, tx, ty, dirCode) {
    if (dirCode === 'W') return { f: ox - tx, s: Math.abs(ty - oy) };
    if (dirCode === 'N') return { f: ty - oy, s: Math.abs(tx - ox) };
    if (dirCode === 'S') return { f: oy - ty, s: Math.abs(tx - ox) };
    return { f: tx - ox, s: Math.abs(ty - oy) };
  }

  function isCellInCoverage2D(x, y, area) {
    const { cx, cy, radius, shape, dir } = area;
    const { d } = gridDistance2D(cx, cy, x, y);
    if (shape === '环') return d >= 1 && d <= radius;
    if (shape === '圆' || !shape) return d <= radius;
    const { f, s } = project2D(cx, cy, x, y, dir || 'E');
    if (shape === '扇') return d <= radius && f >= 0;
    if (shape === '锥') return d <= radius && f >= s;
    if (shape === '线') return f >= 0 && f <= radius && s === 0;
    return d <= radius;
  }

  // Strictly detect 1D vs 2D from the battle text itself (never hard-bound to global toggle).
  function detectCoordMode(rowsOrText) {
    const text = Array.isArray(rowsOrText) ? rowsOrText.join('\n') : String(rowsOrText || '');
    if (!text) return '1d';
    if (/坐[标標][范範][围圍]\s*[:：]\s*[\[【(（]?\s*[+-]?\d+\s*[~～至]\s*[+-]?\d+\s*[,，]\s*[+-]?\d+\s*[~～至]\s*[+-]?\d+/.test(text)) {
      return '2d';
    }
    if (/位置\s*[\[【［]?\s*[（(]\s*[+-]?\d+\s*[,，]\s*[+-]?\d+\s*[)）]/.test(text)) {
      return '2d';
    }
    if (/面向\s*[:：]?\s*[\[【]?\s*[东西南北東西]\s*[\]】]?/.test(text)) {
      return '2d';
    }
    return '1d';
  }

  function splitDetailParts(details) {
    const parts = [];
    let start = 0, nesting = 0;
    for (let i = 0; i <= details.length; i++) {
      const ch = details[i];
      if (ch && /[（(\[【]/.test(ch)) nesting++;
      else if (ch && /[)）\]】]/.test(ch)) nesting = Math.max(0, nesting - 1);
      if (i === details.length || (nesting === 0 && /[,，;；]/.test(ch))) {
        const part = details.slice(start, i).trim();
        if (part) parts.push(part);
        start = i + 1;
      }
    }
    return parts;
  }

  function parseUnitIdentity(rawPrefix) {
    const markedName = axisCleanName(rawPrefix.replace(/^\s*(?:[—–]+|->|→|[,，;；])?\s*/, ''));
    const factionMatch = markedName.match(/^【\s*(蓝方|藍方|红方|紅方)\s*】\s*/);
    const faction = factionMatch ? (/^[蓝藍]/.test(factionMatch[1]) ? 'blue' : 'red') : null;
    const factionLabel = faction === 'blue' ? '蓝方' : faction === 'red' ? '红方' : '';
    const fullName = axisCleanName(factionMatch ? markedName.slice(factionMatch[0].length) : markedName);
    const mcMatch = fullName.match(/[（(]\s*MC\s*[=＝]\s*(\d+(?:\.\d+)?)\s*[)）]/i);
    const countMatch = fullName.match(/[（(]\s*(\d+)\s*\/\s*(\d+)\s*[)）]/);
    const name = fullName.replace(/[（(]\s*MC\s*[=＝]\s*\d+(?:\.\d+)?\s*[)）]/ig, '')
      .replace(/[（(]\s*\d+\s*\/\s*\d+\s*[)）]/g, '').trim();
    return {
      name: name || fullName,
      fullName,
      faction,
      factionLabel,
      mc: mcMatch ? mcMatch[1] : null,
      count: countMatch ? `${countMatch[1]}/${countMatch[2]}` : null,
    };
  }

  function parseAxisUnits2D(row) {
    const field = row.match(/位置[轴軸]\s*[:：]\s*([^|]*)/);
    if (!field) return [];
    const text = AxisNames.expand(field[1]);
    const pattern = /[（(]\s*位置\s*[\[【［]?\s*[（(]\s*([+-]?\d+)\s*[,，]\s*([+-]?\d+)\s*[)）]\s*[\]】］]?\s*(?=[,，;；)）])/g;
    const units = [];
    let end = 0;
    for (const match of text.matchAll(pattern)) {
      if (match.index < end) continue;
      let depth = 1, close = match.index + match[0].length;
      for (; close < text.length; close++) {
        if (/[（(]/.test(text[close])) depth++;
        else if (/[)）]/.test(text[close]) && --depth === 0) break;
      }
      if (depth !== 0) continue;
      const ident = parseUnitIdentity(text.slice(end, match.index));
      const details = text.slice(match.index + match[0].length, close);
      end = close + 1;
      const x = Number(match[1]), y = Number(match[2]);
      if (!ident.fullName || !Number.isSafeInteger(x) || !Number.isSafeInteger(y)) continue;
      const parts = splitDetailParts(details);
      let cardinal = null;
      const notes = [];
      for (const part of parts) {
        const facing = /^面向\s*[:：]?\s*[\[【]?\s*(东|東|西|南|北|E|W|N|S|→|←|↑|↓)\s*(?:[（(][+-][XY][)）])?\s*[\]】]?\s*$/i.exec(part);
        if (facing) cardinal = parseCardinal(facing[1]);
        else notes.push(part);
      }
      units.push({
        ...ident,
        x, y,
        position: x,
        cardinal,
        direction: cardinal === 'W' ? -1 : cardinal === 'E' ? 1 : null,
        notes,
      });
    }
    return units;
  }

  function parseAxisUnits(row) {
    if (detectCoordMode(row) === '2d') {
      const units2d = parseAxisUnits2D(row);
      if (units2d.length) return units2d;
    }
    const field = row.match(/位置[轴軸]\s*[:：]\s*([^|]*)/);
    if (!field) return [];
    const text = AxisNames.expand(field[1]);
    // Locate the position first. Optional facing and notes must not determine
    // whether this unit exists, or a later unit could absorb its name.
    const pattern = /[（(]\s*位置\s*[\[【［]?\s*([+-]?\d+)\s*[\]】］]?\s*(?=[,，;；)）])/g;
    const units = [];
    let end = 0;
    for (const match of text.matchAll(pattern)) {
      if (match.index < end) continue;
      let depth = 1, close = match.index + match[0].length;
      for (; close < text.length; close++) {
        if (/[（(]/.test(text[close])) depth++;
        else if (/[)）]/.test(text[close]) && --depth === 0) break;
      }
      if (depth !== 0) continue;
      const ident = parseUnitIdentity(text.slice(end, match.index));
      const details = text.slice(match.index + match[0].length, close);
      end = close + 1;
      if (!ident.fullName || !Number.isSafeInteger(Number(match[1]))) continue;
      const parts = splitDetailParts(details);
      let direction = null;
      const notes = [];
      for (const part of parts) {
        const facing = /^面向\s*[:：]?\s*[\[【]?\s*(正向|负向|負向|正|负|負|→|←|\+|-)\s*[\]】]?\s*$/.exec(part);
        if (facing) direction = /^(负|負|←|-)/.test(facing[1]) ? -1 : 1;
        else notes.push(part);
      }
      units.push({ ...ident, position: Number(match[1]), direction, notes });
    }
    return units;
  }

  function parseAxisBounds2D(rows) {
    for (const row of rows) {
      const match = row.match(/坐[标標][范範][围圍]\s*[:：]\s*[\[【(（]?\s*([+-]?\d+)\s*[~～至]\s*([+-]?\d+)\s*[,，]\s*([+-]?\d+)\s*[~～至]\s*([+-]?\d+)\s*[\]】)）]?/);
      if (match) {
        const minX = Number(match[1]), maxX = Number(match[2]);
        const minY = Number(match[3]), maxY = Number(match[4]);
        if ([minX, maxX, minY, maxY].every(Number.isSafeInteger) && minX <= maxX && minY <= maxY) {
          return { minX, maxX, minY, maxY };
        }
      }
    }
    return null;
  }

  function parseAxisBounds(rows) {
    for (const row of rows) {
      const match = row.match(/坐[标標][范範][围圍]\s*[:：]\s*[\[【(（]?\s*([+-]?\d+)\s*(?:~|～|,|，|至|—|–|-)\s*([+-]?\d+)\s*[\]】)）]?/);
      if (match) {
        const min = Number(match[1]), max = Number(match[2]);
        if (Number.isSafeInteger(min) && Number.isSafeInteger(max) && min <= max) return {min, max};
      }
    }
    return null;
  }

  function parseLocalTerrains2D(rows) {
    const terrains = [];
    const seen = new Set();
    for (const row of rows) {
      // Only inspect environment/terrain rows, not general coordinate range headers
      if (!/(?:[环環]境|局部地形|地形)/.test(row)) continue;
      // Strip "坐标范围: [...]" to avoid matching battlefield bounds as terrain
      const cleaned = row.replace(/坐[标標][范範][围圍]\s*[:：][^|｜]*/g, '');
      const rectRe = /(?:([^\s|｜,，;；\[\]【】()（）:：]{1,16})\s*[（(]\s*)?([^\s|｜,，;；\[\]【】()（）:：]{1,16})\s*[\[【]\s*([+-]?\d+)\s*[~～至]\s*([+-]?\d+)\s*[,，]\s*([+-]?\d+)\s*[~～至]\s*([+-]?\d+)\s*[\]】](?:\s*[)）])?(?:\s*[:：]\s*([^|｜\]】;；,，]{1,40}))?/g;
      for (const m of cleaned.matchAll(rectRe)) {
        const parentName = (m[1] || '').trim();
        let label = (m[2] || '').trim();
        if (/^(?:坐标范围|覆盖区域|覆盖区间|位置)$/.test(label)) continue;
        if (/^局部地形附?$/.test(label)) label = parentName || '局部地形';
        const minX = Number(m[3]), maxX = Number(m[4]), minY = Number(m[5]), maxY = Number(m[6]);
        if (![minX, maxX, minY, maxY].every(Number.isSafeInteger) || minX > maxX || minY > maxY) continue;
        const key = `${label}:${minX},${maxX},${minY},${maxY}`;
        if (seen.has(key)) continue;
        seen.add(key);
        terrains.push({ label, minX, maxX, minY, maxY, note: (m[7] || '').trim() });
      }
      const cellRe = /([^\s|｜,，;；\[\]【】()（）:：]{1,16})\s*[（(]\s*([+-]?\d+)\s*[,，]\s*([+-]?\d+)\s*[)）](?:\s*[:：]\s*([^|｜\]】;；,，]{1,40}))?/g;
      for (const m of cleaned.matchAll(cellRe)) {
        const label = m[1].trim();
        if (/^(?:中心|位置|坐标|覆盖区域)$/.test(label)) continue;
        const x = Number(m[2]), y = Number(m[3]);
        if (!Number.isSafeInteger(x) || !Number.isSafeInteger(y)) continue;
        const key = `${label}:${x},${x},${y},${y}`;
        if (seen.has(key)) continue;
        seen.add(key);
        terrains.push({ label, minX: x, maxX: x, minY: y, maxY: y, note: (m[4] || '').trim() });
      }
    }
    return terrains;
  }

  function parseCoverageAreas2D(rows) {
    const areas = [];
    const seen = new Set();
    const areaRe = /覆[盖蓋][区區]域\s*[（(]\s*中心\s*[（(]\s*([+-]?\d+)\s*[,，]\s*([+-]?\d+)\s*[)）]\s*[,，]\s*R\s*=\s*[\[【]?\s*(\d+)\s*[\]】]?\s*[,，]\s*([^)）]+?)\s*[)）]/g;
    for (const row of rows) {
      for (const match of row.matchAll(areaRe)) {
        const cx = Number(match[1]), cy = Number(match[2]), radius = Number(match[3]);
        if (!Number.isSafeInteger(cx) || !Number.isSafeInteger(cy) || !Number.isSafeInteger(radius) || radius < 0) continue;
        const spec = match[4].trim();
        const shapeMatch = spec.match(/([圆圓环環扇锥錐线線])/);
        const rawShape = shapeMatch ? shapeMatch[1] : '圆';
        const shape = { '圓': '圆', '環': '环', '錐': '锥', '線': '线' }[rawShape] || rawShape;
        const dirMatch = spec.match(/([东西南北東西]|E|W|N|S)/i);
        const dir = dirMatch ? parseCardinal(dirMatch[1]) : null;
        const prefix = row.slice(0, match.index);
        let label = '';
        const named = prefix.match(/([^\s|｜,，;；\[\]【】()（）:：]{1,20})\s*[（(]\s*释放者\s*[:：][^()（）]*$/);
        if (named) label = named[1].trim();
        else {
          const head = prefix.match(/([^|｜:：]{1,24})\s*[:：]\s*$/);
          if (head && !/^(?:范围攻击覆盖区域|范围动作覆盖区域|覆盖区域|持续性区域\/环境)$/.test(head[1].trim())) {
            label = head[1].trim();
          }
        }
        const tail = row.slice(match.index + match[0].length, match.index + match[0].length + 48);
        const remaining = tail.match(/剩[余餘]\s*(?:回合\s*[:：]?\s*)?[\[【]?\s*(\d+)\s*[\]】]?\s*(?:回合)?/);
        const turns = remaining ? Number(remaining[1]) : null;
        const shapeDesc = dir && !['圆', '环'].includes(shape) ? `${shape}·${CARDINAL_META[dir].label}` : shape;
        const displayLabel = label || `${shapeDesc} R=${radius}`;
        const key = `${displayLabel}:${cx},${cy},${radius},${shape},${dir || ''}`;
        if (seen.has(key)) continue;
        seen.add(key);
        areas.push({ label: displayLabel, cx, cy, radius, shape, dir, shapeDesc, turns });
      }
    }
    return areas;
  }

  function parseAxisRanges(rows) {
    const result = [];
    for (const row of rows) {
      const markers = [...row.matchAll(/覆[盖蓋][区區][间間]\s*[:：]?\s*/g)];
      for (let i = 0; i < markers.length; i++) {
        const marker = markers[i];
        const start = marker.index + marker[0].length;
        const tail = row.slice(start, i + 1 < markers.length ? markers[i + 1].index : undefined);
        let rest = tail;
        const intervals = [];
        const intervalPattern = /^\s*[\[【(（]\s*([+-]?\d+)\s*[,，~～至]\s*([+-]?\d+)\s*[\]】)）]/;
        // Each pass consumes one interval; the loop ends when no further interval follows a union sign.
        let interval = rest.match(intervalPattern);
        while (interval) {
          const low = Number(interval[1]), high = Number(interval[2]);
          if (Number.isSafeInteger(low) && Number.isSafeInteger(high) && low <= high) intervals.push([low, high]);
          rest = rest.slice(interval[0].length);
          const union = rest.match(/^\s*(?:∪|[Uu]|、|\+)\s*/);
          if (union) rest = rest.slice(union[0].length);
          interval = union ? rest.match(intervalPattern) : null;
        }
        if (!intervals.length) continue;
        const prefix = row.slice(0, marker.index);
        const namedAreas = [...prefix.matchAll(/[（(]\s*释放者\s*[:：]/g)];
        const caster = prefix.match(/释放者\s*[:：]\s*([^|,，]+)/);
        const shape = prefix.match(/形状\s*[:：]\s*([^|]+)/);
        const type = prefix.match(/类型\s*[:：]\s*([^|]+)/);
        let label;
        if (namedAreas.length) {
          const nameEnd = namedAreas[namedAreas.length - 1].index;
          let nameStart = 0, depth = 0;
          for (let j = 0; j < nameEnd; j++) {
            if (/[（(]/.test(prefix[j])) depth++;
            else if (/[)）]/.test(prefix[j])) depth = Math.max(0, depth - 1);
            else if (depth === 0 && /[|,:：，]/.test(prefix[j])) nameStart = j + 1;
          }
          label = axisCleanName(prefix.slice(nameStart, nameEnd));
        }
        else {
          const parts = [];
          if (caster) parts.push(axisCleanName(caster[1].replace(/[（(]\s*位置[\s\S]*$/, '')));
          if (shape || type) parts.push(axisCleanName((shape || type)[1]));
          label = parts.join(' · ') || `范围 ${result.length + 1}`;
        }
        const remaining = tail.match(/剩[余餘]\s*(?:回合\s*[:：]?\s*)?[\[【]?\s*(\d+)\s*[\]】]?\s*(?:回合)?/);
        const turns = remaining ? Number(remaining[1]) : null;
        result.push({label, intervals, turns});
      }
    }
    return result;
  }

  // Custom and production headings do not start combat rounds. Only known
  // combat phases end preparation, always within this same action_info.
  function isCombatStageBoundary(title) {
    return /^(?:回合[结結]算|[战戰][况況][总總][览覽]|行[动動][顺順]序|[战戰][术術][动動]作(?:\s*[-—–－]\s*[^()（）]+)?|攻[击擊]行[动動]|[伤傷]害基[准準][计計]算|[结結]算清[单單]|[状狀][态態][维維][护護]|回合[结結]束|[战戰]意判定|[战戰][斗鬥][结結]算|[经經][验驗][结結]算)(?:\s*[（(].*[)）])?$/.test(title);
  }

  function isPreparationAxis(section, sections) {
    for (let i = sections.indexOf(section) - 1; i >= 0; i--) {
      const title = sections[i].stageType;
      if (/^(?:[战戰]前[资資]源推演|[资資]源[总總][结結])$/.test(title)) return true;
      if (isCombatStageBoundary(title)) return false;
    }
    return false;
  }

  function buildBattleAxis(section, sections, bounds, allRows = []) {
    const axisRows = section.rows.filter(row => /位置[轴軸]\s*[:：]/.test(row));
    if (!axisRows.length) return null;
    const is2D = detectCoordMode(axisRows) === '2d' || (bounds && bounds.minX !== undefined && detectCoordMode(section.rows) === '2d');
    const caption = /回合[结結]束/.test(section.stageType) ? '回合末站位' : /站位/.test(section.stageType) ? (isPreparationAxis(section, sections) ? '战前站位' : '回合初站位') : '当前站位';
    if (is2D) {
      const units = axisRows.flatMap(parseAxisUnits2D).sort((a, b) => (a.x - b.x) || (a.y - b.y));
      if (!units.length) return null;
      const contextRows = allRows.length ? allRows : sections.flatMap(sec => sec.rows);
      const terrains = parseLocalTerrains2D(contextRows);
      const areas = parseCoverageAreas2D([...section.rows, ...contextRows]);
      const declared = parseAxisBounds2D(section.rows) || parseAxisBounds2D(contextRows);
      const xs = units.map(u => u.x);
      const ys = units.map(u => u.y);
      const terrainXs = terrains.flatMap(t => [t.minX, t.maxX]);
      const terrainYs = terrains.flatMap(t => [t.minY, t.maxY]);
      const minX = declared ? Math.min(declared.minX, ...xs) : Math.min(...xs, ...terrainXs);
      const maxX = declared ? Math.max(declared.maxX, ...xs) : Math.max(...xs, ...terrainXs);
      const minY = declared ? Math.min(declared.minY, ...ys) : Math.min(...ys, ...terrainYs);
      const maxY = declared ? Math.max(declared.maxY, ...ys) : Math.max(...ys, ...terrainYs);
      const spanX = maxX - minX + 1, spanY = maxY - minY + 1;
      if (!Number.isSafeInteger(spanX) || !Number.isSafeInteger(spanY) || spanX > 36 || spanY > 36 || spanX * spanY > 400) {
        return null;
      }
      return { mode: '2d', units, terrains, areas, minX, maxX, minY, maxY, caption, declared, axisRows };
    }
    const units = axisRows.flatMap(parseAxisUnits).sort((a, b) => a.position - b.position);
    if (!units.length) return null;
    const rangeRows = [...section.rows];
    const index = sections.indexOf(section);
    for (let i = index + 1; i < sections.length && /^[范範][围圍][参參]考/.test(sections[i].stageType); i++) {
      rangeRows.push(...sections[i].rows);
    }
    const ranges = parseAxisRanges(rangeRows);
    const declared = parseAxisBounds(section.rows) || (bounds && bounds.min !== undefined ? bounds : null);
    const positions = units.map(unit => unit.position);
    const edges = ranges.flatMap(range => range.intervals.flat());
    const min = declared ? Math.min(declared.min, ...positions) : Math.min(...positions, ...edges);
    const max = declared ? Math.max(declared.max, ...positions) : Math.max(...positions, ...edges);
    // Keep exceptional unbounded text readable without creating enormous DOM grids.
    if (!Number.isSafeInteger(max - min) || max - min > 200) return null;
    return { mode: '1d', units, ranges, min, max, caption, declared, axisRows };
  }

  function presentationRowKind(row, section, axisModel) {
    if (/^(?:行动顺序|行動順序)$/.test(section.stageType) && section.rows.some(item => /^序列\s*[:：]/.test(item)) && !/^序列\s*[:：]/.test(row)) return 'initiative';
    if (axisModel && /^持续性[区區]域\/[环環]境\s*[:：]/.test(row) && (parseAxisRanges([row]).length || parseCoverageAreas2D([row]).length)) return 'area';
    if (/^(?:范围目标判定|範圍目標判定)\s*[:：]/.test(row)) return 'range-check';
    if (/^[结結]算清[单單]/.test(section.stageType) && /^(?:距离命中修正|距離命中修正|射程命中修正|掷骰|擲骰|命中加值|闪避减值|閃避減值|伤害修正|傷害修正|固伤修正|固傷修正|DR修正|巨兽范围承伤|巨獸範圍承傷|集群普攻|普通集群范围结算|巨兽集群范围结算)\s*(?:[:：（(])/.test(row)) return 'calculation';
    if (/^(?:攻[击擊]行[动動]|[战戰][术術][动動]作)/.test(section.stageType) && /^(?:范围消耗计算|範圍消耗計算)\s*[:：]/.test(row)) return 'calculation';
    if (/^(?:攻[击擊]行[动動]|[战戰][术術][动動]作)/.test(section.stageType) && /^ΔP\s*(?:计算|計算)\s*[:：]/.test(row)) return 'calculation';
    return 'normal';
  }

  const htmlEntities = Object.freeze({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' });
  const escape = value => String(value ?? '').replace(/[&<>"']/g, character => htmlEntities[character]);
  const distanceName = distance => distance === 0 ? '贴身' : distance <= 2 ? '近程' : distance <= 5 ? '中程' : distance <= 10 ? '远程' : '超距';
  const rangePrompt = '选择范围可突出所覆盖的站位。';
  const rangePrompt2D = '点击覆盖区域可高亮对应的二维覆盖格。';
  const isRangeReference = section => /^[范範][围圍][参參]考/.test(section.stageType);
  const resourceToken = /\b(HP|MP|SP)\s*\[?\s*(\d+(?:\.\d+)?)(?:\s*\/\s*(\d+(?:\.\d+)?))?(?:\s*([（(]\s*\d+(?:\.\d+)?\s*%[)）]))?(?:\s*\])?(?![\d./])/g;
  const resourceThreshold = { HP: 50, MP: 35, SP: 35 };

  // Keep the combat protocol resource thresholds and damage emphasis. Match source spans
  // before escaping so text can never supply markup, controls or style values.
  function formatActionText(raw, glossary) {
    return glossary?.length ? skillObservationText(raw, glossary) : escape(raw);
  }

  function highlightProtocolTokens(html) {
    // Only decorate already-escaped text segments outside HTML tags.
    return html.split(/(<[^>]+>)/g).map((part, idx) => {
      if (idx % 2 === 1) return part;
      return part
        .replace(/奇袭修正\s*[\[【]?\s*[+-]?\d+(?:\.\d+)?\s*[\]】]?/g,
          token => `<span class="md-battle-ambush-tag" data-battle-ambush-tag>${token}</span>`)
        .replace(/覆[盖蓋][区區]域\s*[（(][^()（）]*[（(][^()（）]*[)）][^()（）]*[)）]/g,
          token => `<span class="md-battle-area-tag" data-battle-area-tag>${token}</span>`)
        .replace(/(→\s*)(受影响|不受影响)/g,
          (_, arrow, status) => `${arrow}<span class="md-battle-hit-verdict" data-hit="${status === '受影响' ? 'yes' : 'no'}">${status}</span>`);
    }).join('');
  }

  function formatResourceTokens(raw, isCost, glossary) {
    let html = '';
    let offset = 0;
    for (const match of raw.matchAll(resourceToken)) {
      const [token, type, current, max] = match;
      const ratio = Number(current) / Number(max);
      const useMeter = !isCost && Number.isFinite(ratio) && Number(max) > 0;
      const low = useMeter && ratio * 100 <= resourceThreshold[type];
      const bar = useMeter ? `<span class="md-battle-meter" aria-hidden="true" style="--md-battle-ratio:${Math.min(1, ratio) * 100}%"></span>` : '';
      html += formatActionText(raw.slice(offset, match.index), glossary)
        + `<span class="md-battle-resource" data-resource="${type}"${low ? ' data-low' : ''}>${escape(token.trimEnd())}${bar}</span>`
        + escape(token.slice(token.trimEnd().length));
      offset = match.index + token.length;
    }
    return highlightProtocolTokens(html + formatActionText(raw.slice(offset), glossary));
  }

  function formatRow(row, glossary) {
    let isCost = false;
    return row.split(/[|｜]/).map(field => {
      const parsed = field.trim().match(/^([^:：]{1,40})([:：])\s*(.*)$/);
      if (!parsed) return `<span>${formatResourceTokens(field.trim(), isCost, glossary)}</span>`;
      const [, label, colon, value] = parsed;
      const trimmedLabel = label.trim();
      isCost = /^(?:消耗|消耗数值|消耗數值|资源消耗|資源消耗)$/.test(trimmedLabel);
      const emphatic = /^(?:最终伤害|最終傷害|结果|結果|检定结果|檢定結果|受影响目标|受影響目標)$/.test(trimmedLabel);
      const isAreaRow = /^(?:范围攻击覆盖区域|范围动作覆盖区域|覆盖区域|奇袭暴露)$/.test(trimmedLabel);
      const result = formatResourceTokens(value, isCost, glossary);
      return `<span${isAreaRow ? ' class="md-battle-row-highlight"' : ''}><b>${escape(label + colon)}</b> ${emphatic ? `<strong class="md-battle-outcome">${result}</strong>` : result}</span>`;
    }).join('');
  }

  const cleanActorName = name => String(name || '').normalize('NFKC').replace(/\s*\([^()]*\)\s*$/, '').trim();

  function portraitIndex(actors, participants = []) {
    const exact = new Map();
    const short = new Map();
    const byRef = new Map();
    const preferred = new Map();
    const originals = new Map();
    const shortName = name => name.split(/[·・]/, 1)[0].trim();
    const origin = document.documentElement.dataset.studioOrigin || '';
    const cachedLink = actor => /^[a-f0-9]{64}$/.test(actor?.portraitKey || '')
      ? `${origin}/api/studio/portrait?key=${actor.portraitKey}&variant=thumb` : null;
    const merge = (map, key, value) => {
      if (!map.has(key)) map.set(key, value);
      else if (map.get(key) !== value) map.set(key, null);
    };
    for (const actor of actors) {
      const name = cleanActorName(actor?.name);
      const url = cachedLink(actor);
      if (!name || !url) continue;
      merge(exact, name, url);
      merge(short, shortName(name), url);
      if (actor.sourceRef) merge(byRef, actor.sourceRef, url);
      // Only the server's indexed rows can supply a direct fallback.
      if (typeof actor.portraitUrl === 'string' && /^https:\/\//i.test(actor.portraitUrl)) {
        merge(originals, url, actor.portraitUrl);
      }
    }
    for (const actor of participants) {
      const name = cleanActorName(actor.name);
      const source = actor.sourceRef || (actor.source === 'installed' ? `primary_dlc:uid:${actor.uid}` : null);
      const url = byRef.get(source);
      if (!name || !url) continue;
      merge(preferred, name, url);
      merge(short, shortName(name), url);
    }
    return rawName => {
      const name = cleanActorName(rawName);
      const cached = preferred.get(name) || exact.get(name) || short.get(shortName(name));
      return cached && { cached, original: originals.get(cached) };
    };
  }

  function avatar(name, portrait) {
    return `<span class="md-battle-avatar" data-battle-portrait aria-hidden="true"><span>${escape([...String(name || '星')][0])}</span>${portrait ?
      `<img src="${escape(portrait.cached)}"${portrait.original ? ` data-portrait-fallback="${escape(portrait.original)}"` : ''} alt="" referrerpolicy="no-referrer" loading="lazy" decoding="async">` : ''}</span>`;
  }

  // Clean-room original solid winged-behemoth dragon crest + crown star (BL >= 10m, MC > 1).
  function mcBadge(value, insideButton = false) {
    const mc = Number(value);
    if (!Number.isFinite(mc) || mc <= 1) return '';
    const number = String(mc);
    const label = `巨兽系数 MC=${number}（体长 ≥ 10m）`;
    return `<span class="md-battle-mc" data-battle-mc="${escape(number)}" data-mc-tooltip="${escape(label)}" role="img" aria-label="${escape(label)}" ${insideButton ? 'aria-hidden="true"' : 'tabindex="0"'}><svg class="md-battle-behemoth-icon" width="22" height="14" viewBox="0 0 28 18" fill="currentColor" aria-hidden="true" focusable="false"><path class="md-battle-behemoth-star" d="M14 .5 14.7 1.85 16.05 2.4 14.7 2.95 14 4.3 13.3 2.95 11.95 2.4 13.3 1.85Z"/><path class="md-battle-behemoth-silhouette" d="M14 5.9 16.5 3.9 16.05 6.45 17.4 7.6C20.2 5.2 23.6 3.5 27 2.7 26.45 6.1 25.6 9.1 23.6 11.45L21.45 9.85 20.05 13.05 17.65 11.25 16.25 12.65 15.4 14.45 16.6 15.6 14 17.55 11.4 15.6 12.6 14.45 11.75 12.65 10.35 11.25 7.95 13.05 6.55 9.85 4.4 11.45C2.4 9.1 1.55 6.1 1 2.7 4.4 3.5 7.8 5.2 10.6 7.6L11.95 6.45 11.5 3.9Z"/></svg><span class="md-battle-mc-value">MC=${escape(number)}</span></span>`;
  }

  function format2DDistanceReadout(a, b) {
    const { dx, dy, s, d } = gridDistance2D(a.x, a.y, b.x, b.y);
    return `${a.name}(${a.x}, ${a.y}) → ${b.name}(${b.x}, ${b.y}) · ΔX=${dx}, ΔY=${dy} · S=${s} · 距离 D=${d}（${distanceName(d)}）${b.count ? ` · ${b.count}` : ''}`;
  }

  function grid2DPresentation(model, findPortrait) {
    const { units, minX, maxX, minY, maxY, terrains = [], areas = [], caption, declared } = model;
    const target = units.length - 1;
    const xs = Array.from({ length: maxX - minX + 1 }, (_, i) => minX + i);
    // Y 轴向上增大：顶部为 maxY（北 +Y），底部为 minY（南 -Y）
    const ys = Array.from({ length: maxY - minY + 1 }, (_, i) => maxY - i);
    const options = units.map((unit, index) => ({
      value: String(index),
      label: `${unit.factionLabel ? `${unit.factionLabel} · ` : ''}${unit.fullName}（(${unit.x}, ${unit.y})）`,
    }));
    const selectors = [['origin', '测距起点', 0], ['target', '测距目标', target]].map(([kind, label, index]) => `
      <div class="md-battle-selector"><span aria-hidden="true">${label}</span>
        ${StudioControls.select({ label, value: String(index), options, attrs: { 'data-battle-pick': kind } })}</div>`).join('');
    const readout = format2DDistanceReadout(units[0], units[target]);
    const stacks = new Map();
    units.forEach((unit, index) => {
      const key = `${unit.x},${unit.y}`;
      if (!stacks.has(key)) stacks.set(key, []);
      stacks.get(key).push({ unit, index });
    });
    const terrainAt = (x, y) => terrains.filter(t => x >= t.minX && x <= t.maxX && y >= t.minY && y <= t.maxY);

    const gridRows = ys.map(y => {
      const cells = xs.map(x => {
        const cellUnits = stacks.get(`${x},${y}`) || [];
        const cellTerrains = terrainAt(x, y);
        const terrainTitle = cellTerrains.map(t => t.note ? `${t.label}：${t.note}` : t.label).join('；');
        const terrainBadges = cellTerrains.length
          ? `<span class="md-battle-grid-terrain-tag" title="${escape(terrainTitle)}">${escape(cellTerrains[0].label)}</span>`
          : '';
        const unitButtons = cellUnits.map(({ unit, index }) => {
          const card = unit.cardinal ? CARDINAL_META[unit.cardinal] : null;
          const facingArrow = card ? card.arrow : '';
          const facingLabel = card ? `面向${card.label}` : '';
          const ariaLabel = [
            unit.factionLabel, unit.fullName, `坐标(${x}, ${y})`, facingLabel,
            ...unit.notes, Number(unit.mc) > 1 && `巨兽系数 MC=${Number(unit.mc)}`, '点击测距',
          ].filter(Boolean).join('，');
          const hasAmbush = unit.notes.some(n => /奇袭/.test(n));
          return `<button type="button" class="md-battle-unit md-battle-grid-unit${hasAmbush ? ' is-ambush' : ''}" data-battle-unit="${index}" data-unit-x="${x}" data-unit-y="${y}" data-faction="${unit.faction || ''}" data-unit-name="${escape(unit.name)}" data-unit-count="${escape(unit.count)}" aria-label="${escape(ariaLabel)}" aria-pressed="${index === target}">
            <span class="md-battle-markers"><span data-battle-origin-marker${index === 0 ? '' : ' hidden'}>起</span><span data-battle-target-marker${index === target ? '' : ' hidden'}>终</span></span>
            <span class="md-battle-grid-unit-head">${avatar(unit.name, findPortrait?.(unit.name))}<span class="md-battle-grid-unit-name">${escape(unit.name)}</span>${facingArrow ? `<span class="md-battle-facing-arrow" data-facing="${escape(card.code)}" title="${escape(facingLabel)}" aria-hidden="true">${facingArrow}</span>` : ''}</span>
            ${mcBadge(unit.mc, true)}${unit.count ? `<small>${escape(unit.count)}</small>` : ''}
            ${unit.notes.length ? `<span class="md-battle-state-list">${unit.notes.slice(0, 2).map(note => `<span data-battle-state>${escape(note)}</span>`).join('')}</span>` : ''}</button>`;
        }).join('');
        return `<div class="md-battle-grid-cell${cellTerrains.length ? ' has-terrain' : ''}${cellUnits.length > 1 ? ' is-stacked' : ''}" data-battle-cell data-grid-x="${x}" data-grid-y="${y}"${cellTerrains.length ? ` data-terrain-name="${escape(cellTerrains[0].label)}"` : ''}>
          <span class="md-battle-grid-coord" aria-hidden="true">${x},${y}</span>${terrainBadges}
          <div class="md-battle-grid-stack">${unitButtons}</div></div>`;
      }).join('');
      return `<div class="md-battle-grid-row" role="row"><span class="md-battle-grid-y-tick" aria-label="Y 轴 ${y}">${y}</span>${cells}</div>`;
    }).join('');

    const xTicks = `<div class="md-battle-grid-x-axis" aria-hidden="true"><span class="md-battle-grid-corner">Y＼X</span>${xs.map(x => `<span class="md-battle-grid-x-tick">${x}</span>`).join('')}</div>`;
    const terrainLegend = terrains.length ? `<div class="md-battle-terrain-legend" data-battle-terrain-legend>${terrains.map(t => {
      const rangeStr = (t.minX === t.maxX && t.minY === t.maxY) ? `(${t.minX}, ${t.minY})` : `[${t.minX}~${t.maxX}, ${t.minY}~${t.maxY}]`;
      return `<span class="md-battle-terrain-chip"><b>${escape(t.label)}</b> ${escape(rangeStr)}${t.note ? ` · ${escape(t.note)}` : ''}</span>`;
    }).join('')}</div>` : '';
    const areaButtons = areas.length ? `<div class="md-battle-area-list" data-battle-area-list>${areas.map((area, index) => `
      <button type="button" class="md-battle-range md-battle-area-btn" data-battle-area-2d="${escape(JSON.stringify(area))}" data-range-index="${index % 3}" data-range-label="${escape(area.label)}" aria-pressed="false">
        <span>${index + 1}. ${escape(area.label)} · 中心(${area.cx}, ${area.cy}) · R=${area.radius} · ${escape(area.shapeDesc)}${area.turns !== null ? ` · 剩余 ${escape(area.turns)} 回合` : ''}</span>
      </button>`).join('')}</div>` : '';

    return `<section class="md-battle-axis md-battle-grid-board" data-battle-axis data-coord-mode="2d" aria-label="${escape(caption)}（二维战场网格）">
      <div class="md-battle-axis-heading">
        <strong>${escape(caption)} <span class="md-battle-dim-badge" data-coord-badge="2d">2D 网格</span></strong>
        <span>${declared ? '坐标范围' : '当前分布'} [${minX}~${maxX}, ${minY}~${maxY}] · 北(+Y) / 东(+X)</span>
      </div>
      <div class="md-battle-selectors">${selectors}</div>
      ${terrainLegend}
      <div class="md-battle-scroll md-battle-grid-scroll" data-battle-scroll role="region" aria-label="二维战术坐标网格，可横向滚动" tabindex="0">
        <div class="md-battle-grid-canvas" style="--grid-cols:${xs.length}" role="grid" aria-label="二维战场坐标">
          ${gridRows}${xTicks}
        </div>
      </div>
      <p class="md-battle-distance md-battle-distance-2d" data-battle-distance aria-live="polite">${escape(readout)}</p>
      ${areaButtons}
      ${areas.length ? `<p class="md-battle-axis-note" data-battle-coverage aria-live="polite">${rangePrompt2D}</p>` : ''}
    </section>`;
  }

  function axisPresentation(model, findPortrait) {
    if (model.mode === '2d') return grid2DPresentation(model, findPortrait);
    const { units, min, max, caption, declared, relative, ranges } = model;
    const target = units.length - 1;
    const steps = max - min + 1;
    const positions = steps <= 201 ? Array.from({ length: steps }, (_, index) => min + index)
      : [...new Set([min, ...units.map(unit => unit.position), max])].sort((a, b) => a - b);
    const options = units.map((unit, index) => ({ value: String(index),
      label: `${unit.factionLabel ? `${unit.factionLabel} · ` : ''}${unit.fullName}（位置 ${unit.position}）` }));
    const selectors = [['origin', '测距起点', 0], ['target', '测距目标', target]].map(([kind, label, index]) => `
      <div class="md-battle-selector"><span aria-hidden="true">${label}</span>
        ${StudioControls.select({ label, value: String(index), options, attrs: { 'data-battle-pick': kind } })}</div>`).join('');
    const distance = Math.abs(units[0].position - units[target].position);
    const readout = `${units[0].name} → ${units[target].name} · 距离 ${distance}（${distanceName(distance)}）${units[target].count ? ` · ${units[target].count}` : ''}`;
    const stacks = new Map();
    units.forEach((unit, index) => {
      if (!stacks.has(unit.position)) stacks.set(unit.position, []);
      stacks.get(unit.position).push({ unit, index });
    });
    const cells = positions.map(position => `<div class="md-battle-cell" data-battle-position="${position}">
      <div class="md-battle-stack">${(stacks.get(position) || []).map(({ unit, index }) => {
        const facing = unit.direction ? unit.direction > 0 ? '→' : '←' : '';
        const label = [unit.factionLabel, unit.fullName, `位置 ${position}`, facing && `面向${unit.direction > 0 ? '正向' : '负向'}`, ...unit.notes, Number(unit.mc) > 1 && `巨兽系数 MC=${Number(unit.mc)}（体长 ≥ 10m）`, '选择为测距目标'].filter(Boolean).join('，');
        return `<button type="button" class="md-battle-unit" data-battle-unit="${index}" data-faction="${unit.faction || ''}" data-unit-name="${escape(unit.name)}" data-unit-count="${escape(unit.count)}" aria-label="${escape(label)}" aria-pressed="${index === target}">
          <span class="md-battle-markers"><span data-battle-origin-marker${index === 0 ? '' : ' hidden'}>起点</span><span data-battle-target-marker${index === target ? '' : ' hidden'}>目标</span></span>
          ${avatar(unit.name, findPortrait?.(unit.name))}
          <span>${escape(unit.name)}${facing ? ` <span aria-hidden="true">${facing}</span>` : ''}</span>
          ${mcBadge(unit.mc, true)}${unit.count ? `<small>${escape(unit.count)}</small>` : ''}
          ${unit.notes.length ? `<span class="md-battle-state-list">${unit.notes.map(note => `<span data-battle-state>${escape(note)}</span>`).join('')}</span>` : ''}</button>`;
      }).join('')}</div><span class="md-battle-tick">${position}</span></div>`).join('');
    const rulerWidth = positions.length * 10;
    const ticks = positions.map((_, index) => `M${index * 10 + 5} 4v5`).join(' ');
    const ruler = `<svg class="md-battle-axis-ruler" data-battle-axis-svg width="${rulerWidth}" height="10" viewBox="0 0 ${rulerWidth} 10" preserveAspectRatio="none"
      aria-hidden="true" focusable="false"><path d="M0 4H${rulerWidth} ${ticks}"/></svg>`;
    const regions = ranges.map(({ label, intervals, turns }, index) => {
      const intervalText = intervals.map(([low, high]) => `[${low}, ${high}]`).join(' ∪ ');
      const segments = intervals.map(([low, high]) => {
        const start = Math.max(low, min);
        const end = Math.min(high, max);
        return start <= end ? `<span style="--battle-start:${(start - min) / steps * 100}%;--battle-width:${(end - start + 1) / steps * 100}%"></span>` : '';
      }).join('');
      return `<button type="button" class="md-battle-range" data-battle-range="${escape(JSON.stringify(intervals))}" data-range-index="${index % 3}" data-range-label="${escape(label)}" aria-pressed="false">
        <span>${index + 1}. ${escape(label)} · 覆盖 ${escape(intervalText)}${turns !== null ? ` · 剩余 ${escape(turns)} 回合` : ''}</span>
        <span class="md-battle-range-track" aria-hidden="true">${segments}</span></button>`;
    }).join('');
    return `<section class="md-battle-axis" data-battle-axis data-coord-mode="1d" aria-label="${escape(caption)}">
      <div class="md-battle-axis-heading"><strong>${escape(caption)}</strong><span>${relative ? '相对坐标' : declared ? '坐标范围' : '当前分布'} ${min} ～ ${max}${steps > 201 ? ' · 轴刻度已压缩' : ''}</span></div>
      <div class="md-battle-selectors">${selectors}</div>
      <p class="md-battle-distance" data-battle-distance aria-live="polite">${escape(readout)}</p>
      <div class="md-battle-scroll" data-battle-scroll role="region" aria-label="站位坐标轴，可横向滚动" tabindex="0">
        <div class="md-battle-scroll-content" style="--battle-columns:${positions.length}">
          <div class="md-battle-track">${cells}${ruler}</div>${regions}
        </div>
      </div>
      ${relative ? '<p class="md-battle-axis-note">按战报所记的双人距离绘制相对位置。</p>' : ''}
      ${ranges.length ? `<p class="md-battle-axis-note" data-battle-coverage aria-live="polite">${rangePrompt}</p>` : ''}
    </section>`;
  }



  function battleIcon(name) {
    return StudioIcons.icon(name, 16, "md-battle-icon");
  }

  function getViewControls() {
    return `<div class="md-battle-controls" role="group" aria-label="战斗信息显示方式">
      <button type="button" data-battle-view="compact" aria-pressed="true">${battleIcon('compact')}简洁</button>
      <button type="button" data-battle-view="full" aria-pressed="false">${battleIcon('full')}完整</button>
    </div>`;
  }

  function normalizeGlossary(list) {
    return (Array.isArray(list) ? list : [])
      .filter(skill => skill?.name)
      .map((skill, index) => (Number.isInteger(skill.index) ? skill : { ...skill, index }));
  }

  function skillCardTemplates(skills) {
    if (!window.MingdingBuild || !skills?.length) return '';
    return skills.map(skill => `<template data-sim-skill-card="${skill.index}"
      data-sim-skill-name="${escape(skill.name)}" data-sim-skill-owner="${escape(skill.characterName)}" data-sim-skill-source="${escape(skill.source)}">
      ${MingdingBuild.renderSkill(skill, { headingLevel: 3 })}</template>`).join('');
  }

  function nativePanel({ sections }, findPortrait, participants, glossary = [], roundRows = []) {
    const allRows = sections.flatMap(section => section.rows);
    const contextRows = roundRows.length ? roundRows : allRows;
    const bounds = parseAxisBounds2D(contextRows) || parseAxisBounds(contextRows);
    return sections.map(section => {
      const axis = buildBattleAxis(section, sections, bounds, contextRows);
      for (const unit of axis?.units || []) {
        if (unit.mc == null) unit.mc = participants.find(actor => cleanActorName(actor.name) === cleanActorName(unit.name))?.mc;
      }
      const fullOnly = isRangeReference(section) || /^(?:伤害基准计算|傷害基準計算)$/.test(section.stageType);
      const secondaryRows = [];
      const rows = section.rows.filter(row => !axis?.axisRows.includes(row)).map(row => {
        const kind = presentationRowKind(row, section, axis);
        if (kind !== 'normal') secondaryRows.push(kind);
        return `<div class="md-battle-row"${kind === 'normal' ? '' : ` data-battle-secondary data-row-kind="${kind}" hidden`}>${formatRow(row, glossary)}</div>`;
      }).join('');
      const rowDetailLabel = secondaryRows.every(kind => kind === 'area')
        ? '区域详情'
        : secondaryRows.every(kind => kind === 'range-check')
          ? '范围判定明细'
          : '计算明细';
      const rowToggle = secondaryRows.length ? `<button class="md-battle-rows-toggle" type="button" data-battle-rows="${rowDetailLabel}（${secondaryRows.length} 行）" aria-expanded="false">展开${rowDetailLabel}（${secondaryRows.length} 行）</button>` : '';
      const rawAxis = axis ? `<details class="md-battle-axis-raw" data-battle-raw><summary>原始站位</summary>
        ${axis.axisRows.map(row => `<div class="md-battle-row">${formatRow(row)}</div>`).join('')}</details>` : '';
      return `<details class="md-battle-section" data-battle-section${fullOnly ? ' data-battle-full-only' : ' open'}>
        <summary>${escape(section.displayTitle)}</summary><div class="md-battle-section-body">${axis ? axisPresentation(axis, findPortrait) : ''}${rows}${rowToggle}${rawAxis}</div></details>`;
    }).join('');
  }

  function renderNative(raw, findPortrait, participants = [], showControls = true, glossary = [], emitSkillCards = false) {
    const panels = parseActionInfo(raw).filter(panel => panel.sections.length);
    if (!panels.length) return `<section class="md-battle"><p>未识别到战报面板。</p><pre>${escape(raw)}</pre></section>`;
    const indexed = normalizeGlossary(glossary);
    const cards = emitSkillCards ? skillCardTemplates(indexed) : '';
    const globalRows = panels.flatMap(panel => panel.sections.flatMap(sec => sec.rows));
    return `<article class="md-battle" data-battle-report aria-label="战报展板">${showControls ? getViewControls() : ''}${panels.map(panel => nativePanel(panel, findPortrait, participants, indexed, globalRows)).join('')}${cards}</article>`;
  }

  function relativeAxes(actors, round, findPortrait) {
    const before = round.distanceBefore;
    const after = round.distanceAfter;
    if (actors.length !== 2) {
      const values = [before, after].filter(distance => Number.isSafeInteger(distance) && distance >= 0);
      return values.length ? `<p class="md-battle-distance">本回合距离 ${values.join(' → ')}</p>` : '';
    }
    const axes = [[before, '回合初站位'], [after, '回合末站位']];
    if (before === after) axes.splice(0, 2, [before, '本回合站位']);
    return axes.filter(([distance]) => Number.isSafeInteger(distance) && distance >= 0).map(([distance, caption]) => {
      const units = actors.map((actor, index) => ({ name: actor.name, fullName: actor.name, position: index ? distance : 0,
        faction: null, factionLabel: '', direction: null, count: null, mc: actor.mc, notes: [] }));
      return axisPresentation({ units, min: 0, max: distance, caption, ranges: [], relative: true }, findPortrait);
    }).join('');
  }

  function renderLedger(report, selectedRound, axisOnly, portraits, { showTitle, replay, sheet, setup: sheetSetup, glossary: rawGlossary }) {
    const actors = report.setup?.actors || [];
    const source = report.sources || {};
    const glossary = normalizeGlossary(rawGlossary || report.skillGlossary || []);
    const findPortrait = portraitIndex(portraits, [...actors, ...(source.characters || [])]);
    const actorName = new Map(actors.map(actor => [actor.uid, actor.name]));
    const reportLines = (round, rounds) => {
      if (!round) return '';
      const axes = relativeAxes(actors, round, findPortrait);
      if (axisOnly) return axes;
      const resourceLine = (label, values = []) => values.length ? `<div class="md-battle-row"><b>${label}</b>${values.map(row =>
        `<span>${escape(actorName.get(row.uid) ?? row.uid)} · ${escape(row.resource)} ${escape(row.before)} → ${escape(row.after)}（${row.delta > 0 ? '+' : ''}${escape(row.delta)}）</span>`).join('')}</div>` : '';
      const actions = (round.actions || []).map(action => `<details class="md-battle-section" data-battle-section open>
        <summary>${escape(actorName.get(action.actorUid) ?? action.actorUid)} · ${escape(action.action)}</summary>
        <div class="md-battle-section-body"><p class="md-battle-outcome">${formatActionText(action.result, glossary)}</p>
          ${resourceLine('消耗', action.costs)}${resourceLine('结算变化', action.effects)}
          ${action.rolls?.length ? `<div class="md-battle-row"><b>骰点</b>${action.rolls.map(die => `<span>${escape(die.reason)} · D${escape(die.sides)} 掷出 ${escape(die.value)}</span>`).join('')}</div>` : ''}
          ${action.ruling ? `<p><b>本场裁定</b> ${formatActionText(action.ruling, glossary)}</p>` : ''}
          ${action.basis?.length ? `<details data-battle-raw><summary>核对依据</summary>${action.basis.map(item => `<blockquote>${escape(item.quote)} <small>UID ${escape(item.uid)}</small></blockquote>`).join('')}</details>` : ''}
        </div></details>`).join('');
      return `<p class="md-battle-ledger-round">本场推演 · 第 ${escape(round.number)} 回合，共 ${escape(rounds)} 回合</p>${axes}${actions}`;
    };
    const showRound = rounds => selectedRound && typeof selectedRound === 'object' ? selectedRound
      : rounds?.find(round => round.number === Number(selectedRound)) || rounds?.[0];
    function renderRounds(rounds, count) {
      const first = reportLines(showRound(rounds), count);
      if (!replay || axisOnly || (selectedRound && !sheet) || !rounds || rounds.length < 2) return first;
      const active = rounds.indexOf(showRound(rounds));
      const numbers = rounds.map((round, index) => round.number ?? index + 1);
      const attrs = { 'data-ledger-round': 'true', 'data-round-numbers': JSON.stringify(numbers) };
      if (sheet && !report.variants?.length) attrs['data-sheet-ledger'] = 'true';
      return `<div data-ledger-replay>
        <div class="md-sim-case-select"><span>回放回合</span>
          ${StudioControls.select({ label: '回放回合', value: String(active), attrs,
            options: numbers.map((number, index) => ({ value: String(index), label: `第 ${number} 回合` })) })}</div>
        <div data-ledger-active>${first}</div>
        ${rounds.map(round => `<template data-ledger-turn>${reportLines(round, count)}</template>`).join('')}
      </div>`;
    }
    const body = report.variants?.length ? report.variants.map(variant => `<section class="md-battle-variant">
      <h3>${version(variant.title)}</h3>${variant.change ? `<p>${formatActionText(variant.change, glossary)}</p>` : ''}
      ${renderRounds(variant.rounds, variant.roundCount ?? variant.rounds?.length)}
      ${variant.outcome ? `<p>${formatActionText(variant.outcome, glossary)}</p>` : ''}</section>`).join('')
      : renderRounds(report.rounds, report.roundCount ?? report.rounds?.length);
    if (!body) return axisOnly ? '' : '<p class="md-battle">战报没有可显示的回合。</p>';
    const setup = sheetSetup ?? ledgerSetup(report);
    const cards = !axisOnly ? skillCardTemplates(glossary) : '';
    return `<article class="md-battle" data-battle-report aria-label="战报展板">
      ${!axisOnly && showTitle ? `<h2>${version(report.title || '战斗推演')}</h2>` : ''}
      ${!axisOnly && (sheet || setup || body.includes('data-battle-raw')) ? getViewControls() : ''}${body}
      ${!axisOnly && report.outcome ? `<p>${formatActionText(report.outcome, glossary)}</p>` : ''}
      ${!axisOnly && setup ? `<details class="md-battle-section" data-battle-section data-battle-full-only><summary>本场约定与面板来源</summary><div class="md-battle-section-body">${setup}</div></details>` : ''}${cards}</article>`;
  }

  const resources = ['HP', 'MP', 'SP'];
  const numberFormat = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
  const number = value => numberFormat.format(value);
  const percent = value => `${number(value * 100)}%`;
  const rate = (strategy, field) => strategy.battles ? strategy[field] / strategy.battles : 0;

  function strategySideNames({ participants, strategySides, assumptions }, short = false) {
    if (strategySides) {
      const names = new Map(participants.map(actor => [actor.id, actor.name]));
      return [strategySides.protagonist, strategySides.opponent].map(side => {
        const members = side.map(id => names.get(id));
        if (members.length < 2) return members[0] || '小队';
        return short ? `${members[0].split(/[·・]/u, 1)[0]}小队` : `${members.join(' / ')}（${members.length}人小队）`;
      });
    }
    if (participants.length !== 2) return ['策略方', '对手方'];
    // Older reports sometimes state the strategy perspective only in the setup notes.
    const names = participants.map(actor => actor.name);
    const declared = names.filter(name => [name, name.split(/[·・]/, 1)[0]].some(label =>
      assumptions.some(note => note.includes(`结果以${label}为准`))));
    return declared.length === 1 && declared[0] === names[1] ? names.reverse() : names;
  }

  function strategyResult(row, [protagonist, opponent]) {
    const results = [
      ['win', `${protagonist} 胜`, row.wins],
      ['unresolved', '未决', row.unresolved],
      ['loss', `${opponent} 胜`, row.battles - row.wins - row.unresolved],
    ];
    return `<div class="md-sim-outcome-bar" data-sim-outcome-bar aria-hidden="true">${results.filter(([, , count]) => count > 0)
      .map(([kind, , count]) => `<span data-sim-outcome="${kind}" style="--sim-count:${Number(count)}"></span>`).join('')}</div>
      <div class="md-sim-outcome-values">${results.filter(([kind, , count]) => kind !== 'unresolved' || count > 0)
      .map(([kind, label, count]) => {
        const ratio = count / row.battles;
        const text = ratio > 0 && ratio < 0.00005 ? '&lt;0.01%' : percent(ratio);
        return `<span data-sim-outcome="${kind}">${escape(label)} <strong>${text}</strong></span>`;
      }).join('')}</div>`;
  }

  const defaultBlocks = ['summary_compare', 'mechanism_kpis', 'round_replay', 'methodology'];
  const blockSet = simulation => new Set(simulation.blocks ?? defaultBlocks);
  const isResourceComparison = comparison => ['mp', 'resource'].includes(comparison?.metric);
  const has = value => value !== undefined && value !== null;

  const version = text => StudioControls.version(text ?? '');
  const observationText = text => StudioControls.richText(text);
  const skillObservationText = (text, glossary) => StudioControls.richText(text, {
    entities: glossary,
    renderEntity: skill => {
      const icon = window.MingdingBuild?.skillIcon(skill.type) || battleIcon('insight');
      return `<button type="button" class="build-entity-link" data-sim-skill="${skill.index}" aria-haspopup="dialog">${icon}${escape(skill.name)}</button>`;
    },
  });

  function observationLinks(text, representatives, strategies) {
    const rounds = [...new Set([...text.matchAll(/(?<![\w])R([1-9]\d*)(?![\w])|第\s*([1-9]\d*)\s*回合/giu)]
      .map(match => Number(match[1] || match[2])))];
    const labels = representatives.map(sample => {
      const strategy = strategies.find(row => row.id === sample.strategyId);
      const names = [sample.title, strategy?.name].filter(Boolean);
      const keywords = names.flatMap(name => name.split(/[·（()）]/u).map(part => part.trim()).filter(part => part.length >= 4));
      return { sample, names: [sample.id, ...names], keywords };
    });
    if (labels.length > 1 && labels.every(label => label.keywords.length)) {
      let prefix = labels[0].keywords[0];
      while (prefix && !labels.every(label => label.keywords[0].startsWith(prefix))) prefix = prefix.slice(0, -1);
      if (prefix.length >= 2) {
        for (const { keywords } of labels) {
          const suffix = keywords[0].slice(prefix.length).trim();
          if (suffix.length >= 4) keywords.push(suffix);
        }
      }
    }
    const named = labels.filter(({ names, keywords }) => names.some(name => text.includes(name)) ||
      keywords.some(keyword => labels.filter(label => label.keywords.includes(keyword)).length === 1 && text.includes(keyword)))
      .map(({ sample }) => sample);
    const jumps = rounds.length ? rounds.flatMap(round => {
      const samples = (named.length ? named : representatives).filter(sample => sample.rounds.some(turn => turn.number === round));
      return (named.length ? samples : samples.slice(0, 1)).map(sample => ({ sample, round }));
    }) : named.map(sample => ({ sample }));
    return jumps.map(({ sample, round }) => {
      const label = round ? `跳至第 ${round} 回合回放${named.length > 1 ? ` · ${sample.title}` : ''}` : `回放 ${sample.title}`;
      return `<button type="button" class="md-sim-action" data-sim-open-replay="${escape(sample.id)}"${round ? ` data-sim-open-round="${round}"` : ''}>${version(label)}${battleIcon('jump')}</button>`;
    }).join('');
  }

  function observationCards(notes, representatives, strategies, glossary) {
    return `<section class="md-sim-panel md-sim-notes" data-report-block="custom_notes"><h3>实战观察</h3>
      <ul class="md-sim-insights">${notes.map(note => {
        const topic = typeof note === 'string' ? '' : note.topic;
        const summary = typeof note === 'string' ? note : note.summary;
        const highlights = typeof note === 'string' ? [] : note.highlights;
        const jumps = observationLinks([topic, summary].filter(Boolean).join(' '), representatives, strategies);
        return `<li class="md-sim-insight">${battleIcon('insight')}<div>
          ${topic ? `<h4>${skillObservationText(topic, glossary)}</h4>` : ''}
          ${StudioControls.highlightsRow(highlights)}
          <p>${skillObservationText(summary, glossary)}</p>
          ${jumps ? `<div class="md-sim-insight-actions">${jumps}</div>` : ''}</div></li>`;
      }).join('')}</ul></section>`;
  }

  function specializedColumn(comparison, strategies) {
    if (isResourceComparison(comparison) && strategies.some(row => row.focusMP)) return {
      name: '平均实扣 MP / 空蓝场次',
      read(row) {
        const mp = row.focusMP;
        if (!mp) return '—';
        const uses = Object.entries(mp.skillUses || {}).map(([name, count]) => `${escape(name)} ${number(count)} 次`).join(' · ');
        return `<strong>${number(mp.averageSpent)} MP</strong> · ${number(mp.emptyBattles)} / ${number(row.battles)} 场${uses ? `<small class="md-sim-trait">${uses}</small>` : ''}`;
      },
    };
    if (comparison?.metric === 'round_limit' && strategies.some(row => has(row.roundLimitBattles))) return {
      name: '达上限仍未决',
      read: row => has(row.roundLimitBattles) ? `${number(row.roundLimitBattles)} / ${number(row.battles)} 场` : '—',
    };
    const counts = comparison?.mechanism?.counts;
    if (comparison?.metric === 'mechanism' && counts) return {
      name: comparison.mechanism.label || '机制实际触发次数',
      read: row => has(counts[row.id]) ? `${number(counts[row.id])} 次` : '—',
    };
    return null;
  }

  function simulationOverview(simulation, comparison, blocks, glossary) {
    const { seedRange, totalBattles, strategies, representatives, kpis, customNotes = [] } = simulation;
    const sides = strategySideNames(simulation, true);
    const matchup = `${strategySideNames(simulation).map(escape).join(' vs ')} · 胜负分布`;
    const showKnockouts = strategies.some(row => has(row.knockouts) && row.knockouts !== row.wins);
    const sameDice = simulation.pairedRolls === true;
    const diceGroups = seedRange.end - seedRange.start + 1;
    const specialty = specializedColumn(comparison, strategies);
    const showReplay = blocks.has('round_replay') && representatives.length > 0;
    const strategyRows = strategies.map(row => {
      const sample = showReplay && representatives.find(item => item.strategyId === row.id);
      return `<tr data-sim-strategy-row="${escape(row.id)}">
        <th scope="row"><strong>${version(row.name)}</strong>${row.description ? `<small class="md-sim-trait">${version(row.description)}</small>` : ''}</th>
        <td class="md-sim-strategy-results">${strategyResult(row, sides)}</td>
        <td data-label="平均回合"><strong>${number(row.averageRounds)}</strong></td>
        ${specialty ? `<td data-label="专项对比">${specialty.read(row)}</td>` : ''}
        ${showKnockouts ? `<td data-label="击倒率"><strong>${has(row.knockouts) ? percent(rate(row, 'knockouts')) : '—'}</strong></td>` : ''}
        ${sameDice ? '' : `<td data-label="场次">${number(row.battles)}</td>`}
        ${showReplay ? `<td class="md-sim-replay-cell">${sample ? `<button type="button" class="md-sim-action" data-sim-open-replay="${escape(sample.id)}" aria-label="回放 ${escape(row.name)}">回放${battleIcon('jump')}</button>` : ''}</td>` : ''}</tr>`;
    }).join('');
    const summary = blocks.has('summary_compare') ? `<section class="md-sim-panel md-sim-summary" data-report-block="summary_compare">
      <h3>${version(comparison?.question || '胜负对照')}</h3>
      <div class="md-sim-matchline"><p class="md-sim-matchup">${matchup}</p><span>${number(totalBattles)} 场合计</span>
        ${sameDice ? `<p class="md-sim-dice-note"><strong>同骰运公平对照（${number(diceGroups)} 组随机战局）</strong></p>` : ''}</div>
      <table class="md-sim-strategies" aria-label="策略对比" data-sim-summary-table><thead><tr><th scope="col">策略 / 方案</th>
        <th scope="col">胜负分布</th><th scope="col">平均回合</th>
        ${specialty ? `<th scope="col">专项对比 <small>${escape(specialty.name)}</small></th>` : ''}
        ${showKnockouts ? '<th scope="col">击倒率</th>' : ''}${sameDice ? '' : '<th scope="col">场次</th>'}
        ${showReplay ? '<th scope="col">回放</th>' : ''}</tr></thead><tbody>${strategyRows}</tbody></table></section>` : '';
    const metrics = blocks.has('mechanism_kpis') ? `<section class="md-sim-panel md-sim-metrics" data-report-block="mechanism_kpis"><h3>机制专项</h3>
      <div class="md-sim-kpis" data-sim-kpis>${kpis.map(item => {
        const values = has(item.before) && has(item.after) ? `<div class="md-sim-kpi-comparison">
          <span><small>改版前</small><strong>${version(item.before)}</strong></span><span aria-hidden="true">→</span>
          <span><small>改版后</small><strong>${version(item.after)}</strong></span></div>` : `<strong>${version(item.value)}</strong>`;
        return `<div class="md-sim-kpi"><span>${version(item.label)}</span>${values}
          ${has(item.delta) ? `<b class="md-sim-kpi-delta">${version(item.delta)}</b>` : ''}
          ${item.detail ? `<p>${version(item.detail)}</p>` : ''}</div>`;
      }).join('')}</div></section>` : '';
    const notes = blocks.has('custom_notes') && customNotes.length ?
      observationCards(customNotes, showReplay ? representatives : [], strategies, glossary) : '';
    return summary + metrics + notes;
  }

  function formatProtocolBadge(rawProtocol, coordMode = '', activeProtocol = null) {
    const modeTag = coordMode === '2d' ? '2D 网格' : coordMode === '1d' ? '1D 轴' : '';
    let base = '';
    if (activeProtocol && typeof activeProtocol === 'object' && (activeProtocol.display_name || activeProtocol.protocol_display_version)) {
      const name = activeProtocol.display_name || (activeProtocol.mode === 'official' ? '官方战斗协议' : '更复杂与全面的战斗协议');
      const ver = activeProtocol.protocol_display_version || '';
      base = ver ? `${name} · ${ver}` : name;
    } else {
      const text = String(rawProtocol || '').trim();
      if (!text) {
        base = '更复杂与全面的战斗协议';
      } else if (/官方战斗协议|官方协议/.test(text)) {
        base = text;
      } else {
        const verMatch = text.match(/(?:@|v)(\d+(?:\.\d+)+)/i) || text.match(/\b(\d+\.\d+\.\d+)\b/);
        const ver = verMatch ? (verMatch[1].startsWith('v') ? verMatch[1] : `v${verMatch[1]}`) : '';
        if (/canDLC/i.test(text) || /^[\d.]+$/.test(text)) {
          base = ver ? `更复杂与全面的战斗协议 · ${ver}` : '更复杂与全面的战斗协议';
        } else {
          base = text.replace(/canDLC/gi, '更复杂与全面的战斗协议');
        }
      }
    }
    if (modeTag && !/(?:2D\s*网格|1D\s*轴)/.test(base)) return `${base} · ${modeTag}`;
    return base;
  }

  function detectReportCoordMode(input) {
    if (!input) return '';
    if (typeof input === 'string') return detectCoordMode(input);
    const report = input.report || input;
    if (typeof report === 'string') return detectCoordMode(report);
    if (typeof report?.action_info === 'string') return detectCoordMode(report.action_info);
    const sim = report?.simulation;
    if (sim) {
      if (sim.coordMode === '2d' || sim.coordMode === '1d') return sim.coordMode;
      const firstCase = sim.representatives?.[0];
      if (firstCase?.initial?.positions?.some(p => Number.isSafeInteger(p?.x) && Number.isSafeInteger(p?.y))) return '2d';
      const firstInfo = firstCase?.rounds?.[0]?.actionInfo || '';
      if (firstInfo) return detectCoordMode(firstInfo);
      return '1d';
    }
    if (report?.setup?.coordMode === '2d' || report?.sources?.protocol?.coordMode === '2d') return '2d';
    if (report?.setup?.coordMode === '1d' || report?.sources?.protocol?.coordMode === '1d') return '1d';
    return '';
  }

  function methodology(simulation, comparison, glossary) {
    const { participants, representatives, protocolVersion, assumptions, seedRange, totalBattles, roundLimit } = simulation;
    const { teams, protocol, adjudications, differences, previousReportKey, mechanism } = comparison || {};
    const coordMode = detectReportCoordMode({ simulation }) || protocol?.coordMode || '1d';
    const displayProto = formatProtocolBadge(protocolVersion, coordMode);
    const opening = representatives[0]?.initial;
    const starters = [...(teams?.ally || []), ...(teams?.enemy || [])];
    const sources = participants.map(actor => {
      const origin = actor.provenance || {};
      const member = starters.find(row => row.id === actor.id);
      const pools = opening?.states?.[actor.id];
      let openPos = '';
      if (member) {
        if (coordMode === '2d') {
          const mx = Array.isArray(member.position) ? member.position[0] : (member.x ?? member.position ?? 0);
          const my = Array.isArray(member.position) ? member.position[1] : (member.y ?? 0);
          const mFace = typeof member.facing === 'string' ? member.facing : ((member.facing ?? (teams?.ally?.includes(member) ? 1 : -1)) > 0 ? '东' : '西');
          openPos = `开局 (${mx}, ${my})（面向${mFace}）`;
        } else {
          openPos = `开局 ${member.position}（${(member.facing ?? (teams?.ally?.includes(member) ? 1 : -1)) > 0 ? '正' : '负'}向）`;
        }
      }
      const details = [actor.form, origin.label, origin.sourceFile, origin.version,
        origin.saveLine && `第 ${origin.saveLine} 行`, origin.contentSHA256 && `原文 SHA-256 ${origin.contentSHA256}`,
        actor.sourceRef, openPos,
        pools && resources.map(resource => `${resource} ${number(pools[resource])}`).join(' · ')].filter(Boolean);
      return `<b>${escape(actor.name)}</b> · 第 ${escape(actor.tier)} 层级${details.length ? `<span class="md-sim-source-detail">${details.map(observationText).join(' / ')}</span>` : ''}`;
    });
    const methodList = (heading, rows = []) => rows.length ? `<section class="md-sim-method-group"><h4>${heading}</h4>
      <ol>${rows.map((row, index) => `<li><span class="md-sim-method-index" aria-hidden="true">${String(index + 1).padStart(2, '0')}</span><div>${row}</div></li>`).join('')}</ol></section>` : '';
    const textList = (heading, rows = []) => methodList(heading, rows.map(text => skillObservationText(text, glossary)));
    const concise = value => typeof value === 'object' && value
      ? value.version || value.versionId || value.sourceRef || value.file || JSON.stringify(value) : String(value ?? '未设定');
    const playbooks = (comparison?.strategies || []).flatMap(strategy => Object.entries(strategy.gambits || {}).flatMap(([id, rows]) => {
      const actions = rows.filter(row => row.enabled && row.slot === '攻击')
        .sort((a, b) => a.priority - b.priority).map(row => row.skillName);
      return actions.length ? [`${strategy.name} · ${participants.find(actor => actor.id === id)?.name || id} · 攻击优先顺序 ${actions.join(' → ')}`] : [];
    }));
    return `<section class="md-sim-panel md-sim-scope" data-report-block="methodology"><h3>协议与参战来源</h3>
      <dl><div><dt>参照协议</dt><dd>${version(displayProto)}</dd></div>
        <div><dt>坐标模式</dt><dd>${coordMode === '2d' ? '二维战场网格 (2D)' : '一维站位轴 (1D)'}</dd></div>
        <div><dt>总场次与骰运</dt><dd>${number(totalBattles)} 场 · 种子 ${number(seedRange.start)}${seedRange.end === seedRange.start ? '' : `–${number(seedRange.end)}`}</dd></div>
        <div><dt>对局上限</dt><dd>${number(roundLimit)} 回合</dd></div></dl>
      ${methodList('参战者', sources)}
      ${textList('协议文件指纹', Object.values(protocol?.sources || {}).map(source => `${source.file} · SHA-256 ${source.sha256}`))}
      ${textList('简化假设', assumptions)}${textList('打法设置', playbooks)}
      ${textList('临时裁定', adjudications)}
      ${textList('机制观察口径', [mechanism?.detail, ...(mechanism?.evidence || []).map(hit => `第 ${number(hit.round)} 回合 · ${hit.line}`)].filter(Boolean))}
      ${textList('复跑改动', differences?.map(change => `${change.field} · ${concise(change.before)} → ${concise(change.after)}`))}
      ${previousReportKey ? `<a class="md-sim-action studio-action" data-battle-previous href="${escape(document.documentElement.dataset.studioOrigin || '')}/?view=report&amp;sheet=${encodeURIComponent(previousReportKey)}">${battleIcon('jump')}查看上一次对局</a>` : ''}</section>`;
  }

  const resourceLabels = { HP: '生命值', MP: '法力值', SP: '体力值' };

  function actorIdentityMarkup(actor, portrait, subtitleHtml = '', interactive = false) {
    const body = `${avatar(actor.name, portrait)}<div class="md-sim-actor-title"><strong>${escape(actor.name)}</strong>${subtitleHtml}</div>`;
    const key = escape(actor.id || actor.name || '');
    const attrs = `data-battle-actor-open="${key}" data-actor-name="${escape(actor.name || '')}"${actor.sourceRef ? ` data-actor-source-ref="${escape(actor.sourceRef)}"` : ''}${actor.dossierId ? ` data-actor-dossier-id="${escape(actor.dossierId)}"` : ''}`;
    if (interactive) {
      return `<button type="button" class="md-sim-actor-trigger" ${attrs} aria-label="查看角色「${escape(actor.name || '')}」档案">${body}</button>`;
    }
    return `<div class="md-sim-actor-wrap" ${attrs}>${body}</div>`;
  }

  function resourceTrend(caseData, participants, selectedRound) {
    const turns = simulationTurns(caseData);
    const left = 43;
    const right = 352;
    const top = 15;
    const bottom = 140;
    const space = (right - left) / turns.length;
    const x = index => left + (index + .5) * space;
    const y = value => bottom - value * (bottom - top);
    const grid = [0, .25, .5, .75, 1].map(tick => `<line x1="${left}" x2="${right}" y1="${y(tick)}" y2="${y(tick)}"/>
      <text x="37" y="${y(tick) + 4}" text-anchor="end">${tick * 100}%</text>`).join('');
    const steps = turns.map(([id, label], index) => {
      const last = turns.length - 1;
      const interval = Math.ceil(last / 7);
      if (index && index !== last && (index % interval || last - index < interval / 2)) return '';
      return `<text x="${x(index)}" y="158" text-anchor="middle">${typeof id === 'number' ? id : label}</text>`;
    }).join('');
    const active = id => String(id) === String(selectedRound);
    const selectedIndex = turns.findIndex(([id]) => active(id));
    const bandX = left + Math.max(0, selectedIndex) * space;
    const curves = resources.map(resource => `<g data-sim-chart-resource="${resource}"${resource === 'HP' ? '' : ' hidden'}>
      ${participants.map((actor, index) => {
        const maximum = Number(actor.maxResources[resource]);
        const points = turns.map(([, , snapshot]) => maximum > 0 ? (Number(snapshot.states?.[actor.id]?.[resource]) || 0) / maximum : 0);
        return `<g data-sim-series="${index}" data-sim-color="${index % 4}">
          <polyline points="${points.map((ratio, step) => `${x(step)},${y(ratio)}`).join(' ')}"/>
          ${points.map((ratio, step) => {
            const turnId = turns[step][0];
            const isActive = active(turnId);
            return `<circle class="md-sim-chart-ring" data-sim-chart-ring="${turnId}" cx="${x(step)}" cy="${y(ratio)}" r="5.4"${isActive ? ' data-active' : ''} aria-hidden="true"/><circle data-sim-chart-point="${turnId}" cx="${x(step)}" cy="${y(ratio)}" r="${isActive ? '3.6' : '2.4'}"${isActive ? ' data-active' : ''}><title>${escape(actor.name)} · ${turns[step][1]} · ${resource} ${percent(ratio)}</title></circle>`;
          }).join('')}</g>`;
      }).join('')}</g>`).join('');
    return `<section class="md-sim-panel md-sim-resource-trend" data-sim-resource-trend="HP"><header>
      <h3 data-sim-resource-title>生命值走势 <span>HP%</span></h3>
      <div class="md-sim-resource-switch" role="group" aria-label="走势图资源">
        ${resources.map(resource => `<button type="button" data-sim-resource="${resource}" aria-pressed="${resource === 'HP'}">${resource}%</button>`).join('')}
      </div></header>
      <figure class="md-sim-chart"><div class="md-sim-chart-frame">
        <svg width="376" height="168" viewBox="0 0 376 168" data-sim-hp-chart data-sim-resource-chart role="img" aria-label="从战前到终局的各角色 HP 百分比折线图">
          ${grid}<rect data-sim-current-band data-sim-band-width="${space}" x="${bandX}" y="${top}" width="${space}" height="${bottom - top}" rx="3"/>
          <line class="md-sim-band-cap" data-sim-band-cap="top" x1="${bandX + 2}" x2="${bandX + space - 2}" y1="${top}" y2="${top}"/>
          <line class="md-sim-band-cap" data-sim-band-cap="bottom" x1="${bandX + 2}" x2="${bandX + space - 2}" y1="${bottom}" y2="${bottom}"/>
          ${steps}${curves}</svg>
        <div class="md-sim-chart-turns" role="group" aria-label="点击走势图切换回放回合" style="--sim-chart-steps:${turns.length}">
          ${turns.map(([id, label], index) => `<button type="button" data-sim-chart-turn="${id}" data-sim-band-x="${left + index * space}"
            aria-label="${label}" title="${label}" aria-pressed="${active(id)}"></button>`).join('')}
        </div></div>
      <figcaption class="md-sim-legend">${participants.map((actor, index) => `<button type="button" data-sim-legend="${index}" aria-pressed="true">
        <i data-sim-color="${index % 4}"></i>${escape(actor.name)}</button>`).join('')}</figcaption></figure></section>`;
  }

  function statusCards(snapshot, participants, findPortrait, { title = '回合末状态', subtitle = '', precombat = false, interactiveActors = false } = {}) {
    return `<section class="md-sim-panel${precombat ? ' md-sim-precombat-summary' : ''}"${precombat ? ' data-sim-precombat-summary' : ''}>
      <div class="md-sim-panel-head"><h3>${escape(title)}</h3>${subtitle ? `<p class="md-sim-panel-sub">${escape(subtitle)}</p>` : ''}</div>
      <div class="md-sim-status-cards" data-sim-status-cards>
      ${participants.map(actor => {
        const values = snapshot.states[actor.id];
        const unit = snapshot.positions?.find(position => position.id === actor.id);
        const provenance = precombat ? [actor.tier && `第 ${actor.tier} 层级`, actor.form, actor.provenance?.version || actor.provenance?.label].filter(Boolean).join(' · ') : '';
        return `<div class="md-sim-status"><div class="md-sim-status-head">${actorIdentityMarkup(actor, findPortrait(actor.name), provenance ? `<small>${version(provenance)}</small>` : '', interactiveActors)}${mcBadge(actor.mc)}</div>
          ${resources.map(key => {
            const maximum = actor.maxResources[key];
            const current = values[key];
            const ratio = maximum > 0 ? current / maximum : 0;
            return `<div class="md-sim-pool" data-resource="${key}"${ratio * 100 <= resourceThreshold[key] ? ' data-low' : ''}><div><b>${key}</b><span>${number(current)} / ${number(maximum)} <small>· ${percent(ratio)}</small></span></div>
              <span class="md-battle-meter" role="meter" aria-label="${key}" aria-valuemin="0" aria-valuemax="${Math.max(1, maximum)}" aria-valuenow="${current}" style="--md-battle-ratio:${ratio * 100}%"></span></div>`;
          }).join('')}
          ${unit?.statuses?.length ? `<span class="md-battle-state-list">${unit.statuses.map(note => `<span data-battle-state>${escape(note)}</span>`).join('')}</span>` : ''}</div>`;
      }).join('')}</div></section>`;
  }

  function snapshotAxis(snapshot, participants, findPortrait, caption = '回合末站位', sides = null) {
    const rawPositions = snapshot.positions || [];
    if (!rawPositions.length) return '';
    const is2D = rawPositions.some(unit => Number.isSafeInteger(unit?.x) && Number.isSafeInteger(unit?.y));
    const blueIds = new Set(sides?.protagonist || []);
    const redIds = new Set(sides?.opponent || []);
    if (is2D) {
      const units = rawPositions.map(unit => {
        const actor = participants.find(entry => entry.id === unit.id);
        const faction = blueIds.has(unit.id) ? 'blue' : redIds.has(unit.id) ? 'red' : null;
        const factionLabel = faction === 'blue' ? '蓝方' : faction === 'red' ? '红方' : '';
        const x = Number.isSafeInteger(unit.x) ? unit.x : Number(unit.position || 0);
        const y = Number.isSafeInteger(unit.y) ? unit.y : 0;
        return {
          name: actor.name, fullName: actor.name, x, y, position: x,
          cardinal: parseCardinal(unit.facing) || (faction === 'red' ? 'W' : faction === 'blue' ? 'E' : null),
          notes: unit.statuses || [], faction, factionLabel, mc: actor.mc,
        };
      }).sort((a, b) => (a.x - b.x) || (a.y - b.y));
      const xs = units.map(u => u.x), ys = units.map(u => u.y);
      const minX = Math.min(...xs), maxX = Math.max(...xs);
      const minY = Math.min(...ys), maxY = Math.max(...ys);
      return axisPresentation({ mode: '2d', units, minX, maxX, minY, maxY, terrains: [], areas: [], caption }, findPortrait);
    }
    const units = rawPositions.map(unit => {
      const actor = participants.find(entry => entry.id === unit.id);
      const faction = blueIds.has(unit.id) ? 'blue' : redIds.has(unit.id) ? 'red' : null;
      const factionLabel = faction === 'blue' ? '蓝方' : faction === 'red' ? '红方' : '';
      return { name: actor.name, fullName: actor.name, position: unit.position, notes: unit.statuses || [],
        faction, factionLabel, mc: actor.mc };
    }).sort((a, b) => a.position - b.position);
    if (!units.length) return '';
    return axisPresentation({ mode: '1d', units, min: units[0].position, max: units.at(-1).position, caption, ranges: [] }, findPortrait);
  }

  function isPassiveSkill(skill) {
    if (/被[动動]|passive/i.test(String(skill.type || ''))) return true;
    if (String(skill.quality || '').trim() === '唯一') return true;
    return Array.isArray(skill.tags) && skill.tags.some(tag => /核心机制|唯一|常驻|被[动動]/.test(String(tag)));
  }

  function precombatMechanics(snapshot, participants, findPortrait, glossary = [], interactiveActors = false) {
    const shortName = value => cleanActorName(value).split(/[·・]/u, 1)[0].trim();
    const cards = participants.map(actor => {
      const full = cleanActorName(actor.name);
      const short = shortName(actor.name);
      const owned = glossary.filter(skill => {
        const owner = cleanActorName(skill.characterName);
        return owner === full || (short && shortName(owner) === short);
      });
      const passives = owned.filter(isPassiveSkill);
      const actives = owned.filter(skill => !isPassiveSkill(skill));
      const unit = snapshot.positions?.find(position => position.id === actor.id);
      const chip = skill => {
        const icon = window.MingdingBuild?.skillIcon(skill.type) || battleIcon('shield');
        const tagHint = [skill.quality, skill.power ? `威力 ${skill.power}` : '', (skill.tags || []).find(t => /核心机制|位移|强控|弱控|真实|范围/.test(t))].filter(Boolean).slice(0, 2).join(' · ');
        return `<span class="md-sim-precombat-item">
          <button type="button" class="build-entity-link" data-sim-skill="${skill.index}" aria-haspopup="dialog">${icon}${escape(skill.name)}</button>
          ${tagHint ? `<small>${escape(tagHint)}</small>` : ''}</span>`;
      };
      if (!owned.length && !unit?.statuses?.length) return '';
      const subText = [actor.tier && `第 ${actor.tier} 层级`, owned.length ? `已录 ${owned.length} 项技能` : ''].filter(Boolean).join(' · ');
      return `<article class="md-sim-precombat-card">
        <header>${actorIdentityMarkup(actor, findPortrait(actor.name), subText ? `<small>${escape(subText)}</small>` : '', interactiveActors)}</header>
        ${passives.length ? `<div class="md-sim-precombat-group"><span>常驻被动 / 核心机制</span><div class="md-sim-precombat-list">${passives.map(chip).join('')}</div></div>` : ''}
        ${actives.length ? `<div class="md-sim-precombat-group"><span>开局核心主动技</span><div class="md-sim-precombat-list">${actives.map(chip).join('')}</div></div>` : ''}
        ${!owned.length && unit?.statuses?.length ? `<p class="md-sim-precombat-empty">开局携带状态：${unit.statuses.map(escape).join('、')}</p>` : ''}
      </article>`;
    }).filter(Boolean).join('');
    const rawPrecombat = typeof snapshot.precombatInfo === 'string' && snapshot.precombatInfo.trim()
      ? `<div class="md-sim-precombat-raw" data-sim-precombat-raw><h4>官方战前资源推演记录</h4>${renderNative(snapshot.precombatInfo, findPortrait, participants, false, glossary, false)}</div>` : '';
    return `<section class="md-sim-panel md-sim-precombat-mechanics" data-sim-precombat-mechanics>
      <div class="md-sim-panel-head"><h3>开局战斗机制与常驻被动速览</h3><p class="md-sim-panel-sub">点击任一技能或机制词条可原地展开完整彩色技能卡</p></div>
      ${cards ? `<div class="md-sim-precombat-grid">${cards}</div>` : '<p class="md-sim-precombat-empty">本份战报未附参战者技能词典，可结合上方战前资源基准与下方初始站位查阅。</p>'}
      ${rawPrecombat}</section>`;
  }

  function simulationPrecombat(snapshot, participants, findPortrait, glossary, interactiveActors = false, sides = null) {
    const axisHtml = snapshotAxis(snapshot, participants, findPortrait, '战前初始站位', sides);
    const axis = axisHtml ? `<article class="md-battle" data-battle-report>${axisHtml}</article>` : '';
    return `<div class="md-sim-round-content" data-sim-precombat-view>
      ${statusCards(snapshot, participants, findPortrait, { title: '战前资源总结', subtitle: '对齐当前生效战斗协议的战前推演口径：开战前全员 HP / MP / SP 基准上限、当前值与初始状态', precombat: true, interactiveActors })}
      ${precombatMechanics(snapshot, participants, findPortrait, glossary, interactiveActors)}
      ${axis}</div>`;
  }

  function simulationRound(snapshot, participants, findPortrait, outcome, showResources, glossary = [], interactiveActors = false, sides = null) {
    const log = renderNative(snapshot.actionInfo, findPortrait, participants, false, glossary, false);
    const endAxis = log.includes('aria-label="回合末站位"') || log.includes('aria-label="回合末站位（二维战场网格）"') ? '' : snapshotAxis(snapshot, participants, findPortrait, '回合末站位', sides);
    const axis = endAxis ? `<article class="md-battle" data-battle-report>${endAxis}</article>` : '';
    const names = Object.fromEntries(participants.map(actor => [actor.id, actor.name]));
    const resourceRows = showResources ? (snapshot.mpActions || []).map(row => `<li><strong>${escape(names[row.actorId])} · ${formatActionText(row.skill, glossary)}</strong>
      <span>${number(row.before)} → ${number(row.after)} MP（实扣 ${number(row.spent)}）${row.span ? ` · 跨度 ${number(row.span)}` : ''}</span>
      ${row.targets?.length ? `<small>覆盖 ${row.targets.map(target => escape(names[target] || target)).join('、')}</small>` : ''}</li>`).join('') : '';
    return `<div class="md-sim-round-content">${outcome ? `<p class="md-sim-result"><b>终局</b> ${formatActionText(outcome, glossary)}</p>` : ''}
      ${statusCards(snapshot, participants, findPortrait, { interactiveActors })}
      ${resourceRows ? `<section class="md-sim-panel md-sim-mp"><h3>本回合资源消耗明细</h3><ul>${resourceRows}</ul></section>` : ''}
      ${axis}${log}</div>`;
  }

  function simulationTurns(caseData) {
    return [['precombat', '战前', caseData.initial],
      ...caseData.rounds.map(turn => [turn.number, `第 ${turn.number} 回合`, turn]),
      ['final', '终局', caseData.rounds.at(-1)]];
  }

  function activeTurn(turns, selectedRound) {
    if (selectedRound === 0 || String(selectedRound) === '0' || String(selectedRound) === 'precombat') {
      return turns.find(([id]) => id === 'precombat') || turns[0];
    }
    if (selectedRound != null && selectedRound !== '') {
      const matched = turns.find(([id]) => String(id) === String(selectedRound));
      if (matched) return matched;
    }
    return turns.find(([id]) => id === 1) || turns[0];
  }

  function simulationTimeline(caseData, selectedRound, visible) {
    const turns = simulationTurns(caseData);
    const selected = activeTurn(turns, selectedRound);
    return `<div class="md-sim-switches" data-sim-timeline="${escape(caseData.id)}" role="group" aria-label="回合时间轴"${visible ? '' : ' hidden'}>${turns.map(turn =>
      `<button type="button" data-sim-round="${turn[0]}" aria-pressed="${turn === selected}">${turn[1]}</button>`).join('')}</div>`;
  }

  function simulationCase(caseData, simulation, findPortrait, showResources, visible, selectedRound, glossary, interactiveActors = false) {
    const participants = caseData.participants || simulation.participants;
    const strategy = simulation.strategies.find(row => row.id === caseData.strategyId);
    const strategyLabel = strategy && strategy.name !== caseData.title ? `策略 ${version(strategy.name)} · ` : '';
    const cases = simulationTurns(caseData);
    const selected = activeTurn(cases, selectedRound);
    const roundMarkup = ([id, , snapshot]) => id === 'precombat'
      ? simulationPrecombat(snapshot, participants, findPortrait, glossary, interactiveActors, simulation.strategySides)
      : simulationRound(snapshot, participants, findPortrait, id === 'final' && caseData.outcome, showResources, glossary, interactiveActors, simulation.strategySides);
    return `<section class="md-sim-case" data-sim-page="${escape(caseData.id)}"${visible ? '' : ' hidden'}>
      <div class="md-sim-case-heading"><h3>${version(caseData.title)}</h3><p>${strategyLabel}第 ${number(caseData.seed - simulation.seedRange.start + 1)} 组骰运 · ${caseData.rounds.length} 回合</p></div>
      ${resourceTrend(caseData, participants, selected[0])}
      <div data-sim-active-round>${roundMarkup(selected)}</div>
      ${cases.map(turn => `<template data-sim-round-template="${turn[0]}">${roundMarkup(turn)}</template>`).join('')}
      </section>`;
  }

  // One set of panels for the studio dialog and the MCP App. The studio
  // places the same tablist in its rail, outside the scrolling main panel.
  let nextSheet = 0;
  function reportTabs(sections, requested, externalTabs, simulation = false) {
    const prefix = `battle-sheet-${++nextSheet}`;
    const active = sections.some(section => section.key === requested) ? requested : sections[0]?.key;
    const tablist = sections.length < 2 && !simulation ? '' : `<div class="md-report-tabs" data-battle-tabs="${prefix}" role="tablist" aria-label="战报分区">
      ${sections.map(({ key, label }) => `<button type="button" role="tab" id="${prefix}-tab-${key}" aria-controls="${prefix}-${key}"
        data-battle-tab="${key}" aria-selected="${key === active}" tabindex="${key === active ? 0 : -1}">${label}</button>`).join('')}</div>`;
    const panels = sections.map(({ key, label, html, block }) => `<section class="md-report-panel" id="${prefix}-${key}" data-battle-tab-panel="${key}"
      ${tablist ? `role="tabpanel" aria-labelledby="${prefix}-tab-${key}" tabindex="0"` : `aria-label="${label}"`}
      ${simulation && key === 'overview' ? 'data-sim-page="overview"' : ''}
      ${block ? `data-report-block="${block}" data-report-block-label="${label}"` : ''}${key === active ? '' : ' hidden'}>${html}</section>`).join('');
    return { prefix, tablist: externalTabs ? tablist : '', html: (externalTabs ? '' : tablist) + panels };
  }

  const standardReportBlocks = new Map([
    ['summary_compare', '胜负对照'], ['mechanism_kpis', '机制专项'], ['custom_notes', '实战观察'],
    ['round_replay', '逐回合回放'], ['methodology', '演练口径'],
  ]);
  const standardBlockMeta = {
    summary_compare: { icon: 'summary', scope: '总览', kind: 'overview' },
    mechanism_kpis: { icon: 'metrics', scope: '总览', kind: 'overview' },
    custom_notes: { icon: 'insight', scope: '总览', kind: 'overview' },
    round_replay: { icon: 'replay', scope: '回放', kind: 'replay' },
    methodology: { icon: 'method', scope: '口径', kind: 'methodology' },
  };
  const reportLayoutEmpty = '<p class="md-sim-empty" data-sim-layout-empty hidden>当前排布已隐藏所有版块。可在「版块定制」里重新显示。</p>';
  const customBlockTypes = {
    bar_compare: { label: '对比柱图', hint: '支持跨战报自动取数', icon: 'bars', fields: [['label', '项目名称'], ['value', '数值', 'number'], ['max', '上限', 'number', true], ['note', '说明', 'text', true]] },
    metric_grid: { label: '指标卡', hint: '2–6 项关键指标', icon: 'metrics', fields: [['label', '指标名称'], ['value', '数值或短文本'], ['delta', '变化量', 'text', true], ['detail', '说明', 'text', true]] },
    callout_note: { label: '结论卡', hint: '手动要点备忘', icon: 'note', fields: [['point', '结论内容']] },
  };
  const dynamicBarBindings = {
    strategy_avg_rounds: {
      label: '各策略平均回合', title: '各策略平均回合对照柱图', unit: '回合',
      description: '按当前战报各策略实测自动出图，可跨战报共享复用。',
      read: sim => (sim?.strategies || []).map(row => ({
        label: row.name, value: Number(row.averageRounds), max: sim.roundLimit,
        note: `${number(row.battles)} 场均值`,
      })),
    },
    strategy_win_rate: {
      label: '各策略胜率 %', title: '各策略胜率对照柱图', unit: '%',
      description: '按当前战报各策略胜率自动出图，可跨战报共享复用。',
      read: sim => (sim?.strategies || []).map(row => ({
        label: row.name, value: Number((rate(row, 'wins') * 100).toFixed(1)), max: 100,
        note: `${number(row.wins)} / ${number(row.battles)} 胜`,
      })),
    },
    strategy_ko_rate: {
      label: '各策略击倒率 %', title: '各策略击倒率对照柱图', unit: '%',
      description: '按当前战报各策略击倒比例自动出图，可跨战报共享复用。',
      read: sim => (sim?.strategies || []).filter(row => has(row.knockouts)).map(row => ({
        label: row.name, value: Number((rate(row, 'knockouts') * 100).toFixed(1)), max: 100,
        note: `${number(row.knockouts)} / ${number(row.battles)} 击倒`,
      })),
    },
    strategy_unresolved_rate: {
      label: '各策略未决率 %', title: '各策略未决率对照柱图', unit: '%',
      description: '按当前战报达上限仍未决的比例自动出图。',
      read: sim => (sim?.strategies || []).map(row => ({
        label: row.name, value: Number((rate(row, 'unresolved') * 100).toFixed(1)), max: 100,
        note: `${number(row.unresolved)} / ${number(row.battles)} 未决`,
      })),
    },
    participant_max_hp: {
      label: '全员战前 HP 上限', title: '参战全员战前 HP 上限对照', unit: 'HP',
      description: '按当前战报参战者战前 HP 上限自动出图。',
      read: sim => (sim?.participants || []).map(actor => ({
        label: actor.name, value: Number(actor.maxResources?.HP || 0),
        note: `第 ${actor.tier} 层级`,
      })),
    },
    participant_max_mp: {
      label: '全员战前 MP 上限', title: '参战全员战前 MP 上限对照', unit: 'MP',
      description: '按当前战报参战者战前 MP 上限自动出图。',
      read: sim => (sim?.participants || []).map(actor => ({
        label: actor.name, value: Number(actor.maxResources?.MP || 0),
        note: `第 ${actor.tier} 层级`,
      })),
    },
    participant_max_sp: {
      label: '全员战前 SP 上限', title: '参战全员战前 SP 上限对照', unit: 'SP',
      description: '按当前战报参战者战前 SP 上限自动出图。',
      read: sim => (sim?.participants || []).map(actor => ({
        label: actor.name, value: Number(actor.maxResources?.SP || 0),
        note: `第 ${actor.tier} 层级`,
      })),
    },
  };
  const dynamicBinding = key => Object.hasOwn(dynamicBarBindings, key) ? dynamicBarBindings[key] : undefined;
  const blockType = type => Object.hasOwn(customBlockTypes, type) ? customBlockTypes[type] : undefined;

  function canonicalBlockKey(block) {
    if (!block || typeof block !== 'object') return '';
    const sortValue = value => {
      if (Array.isArray(value)) return value.map(sortValue);
      if (value && typeof value === 'object') {
        return Object.fromEntries(Object.keys(value).sort()
          .filter(key => value[key] !== undefined && value[key] !== '')
          .map(key => [key, sortValue(value[key])]));
      }
      return value;
    };
    return JSON.stringify(sortValue(block));
  }

  function customizeButton() {
    return `<button type="button" class="studio-action" data-report-customize aria-haspopup="dialog" hidden>${battleIcon('layout')}<span>版块定制</span></button>`;
  }

  function renderCustomBlock(block, id, simulation = null) {
    if (!block || !blockType(block.type)) return '';
    const bound = block.type === 'bar_compare' ? dynamicBinding(block.binding) : undefined;
    const entries = bound ? bound.read(simulation)
      : Array.isArray(block.items) ? block.items.filter(item => item && typeof item === 'object') : [];
    const unit = block.unit || bound?.unit || '';
    let content;
    if (block.type === 'bar_compare') {
      if (bound && !entries.length) {
        content = `<p class="md-sim-custom-empty">当前战报不含「${escape(bound.label)}」所需统计，沿用到批量对照战报时将自动按本场数据出图。</p>`;
      } else {
        const signed = entries.some(item => Number(item.value) < 0);
        const commonMax = Math.max(0, ...entries.map(item => Math.abs(Number(item.value)) || 0));
        content = `<ul class="md-sim-custom-bars"${signed ? ' data-signed' : ''}>${entries.map(({ label, value, max, note }) => {
          const scale = Number(max) || commonMax;
          const width = scale > 0 ? Math.min(1, Math.abs(Number(value) || 0) / scale) * (signed ? 50 : 100) : 0;
          return `<li><div><strong>${escape(label)}</strong><b>${escape(value)}${unit ? ` <small>${escape(unit)}</small>` : ''}</b></div>
            <i aria-hidden="true"><span style="inline-size:${width}%;inset-inline-start:${signed ? 50 - (Number(value) < 0 ? width : 0) : 0}%"></span></i>${note ? `<small>${escape(note)}</small>` : ''}</li>`;
        }).join('')}</ul>`;
      }
    } else if (block.type === 'metric_grid') {
      content = `<div class="md-sim-kpis">${entries.map(({ label, value, delta, detail }) =>
        `<div class="md-sim-kpi"><span>${escape(label)}</span><strong>${escape(value)}</strong>
          ${has(delta) ? `<b class="md-sim-kpi-delta">${escape(delta)}</b>` : ''}${detail ? `<p>${escape(detail)}</p>` : ''}</div>`).join('')}</div>`;
    } else {
      const points = Array.isArray(block.points) ? block.points : [];
      content = `<ul class="md-sim-custom-points">${points.map(point => `<li>${escape(point)}</li>`).join('')}</ul>`;
    }
    return `<section class="md-sim-panel md-sim-custom-block" data-report-block="${escape(id)}" data-sim-custom-block="${block.type}"${bound ? ` data-sim-custom-binding="${escape(block.binding)}"` : ''}>
      <div class="md-sim-custom-head"><h3>${escape(block.title)}</h3>${bound ? `<span class="md-sim-dynamic-tag">自动随战报取数</span>` : ''}</div>${block.description ? `<p class="md-sim-custom-description">${escape(block.description)}</p>` : ''}${content}</section>`;
  }

  function openBattleDialog(dialog, trigger, signal) {
    dialog.addEventListener('click', event => {
      if (event.target.closest('[data-battle-dialog-close]')) dialog.close();
      if (event.target !== dialog) return;
      const bounds = dialog.getBoundingClientRect();
      if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) dialog.close();
    });
    dialog.addEventListener('close', () => {
      dialog.remove();
      if (trigger?.isConnected) trigger.focus({ preventScroll: true });
    }, { once: true });
    signal?.addEventListener('abort', () => {
      if (dialog.isConnected) {
        if (dialog.open) dialog.close();
        dialog.remove();
      }
    }, { once: true });
    hideMCTooltip();
    dialog.showModal();
  }

  function openObservationSkill(simulation, trigger) {
    const card = [...simulation.querySelectorAll('[data-sim-skill-card]')].find(node => node.dataset.simSkillCard === trigger.dataset.simSkill);
    if (!card) return;
    const dialog = document.createElement('dialog');
    dialog.className = 'md-sim-dialog studio-glass-dialog md-sim-skill-dialog mingding-build';
    dialog.setAttribute('aria-label', card.dataset.simSkillName);
    dialog.innerHTML = `<header><div>
      <strong>${escape(card.dataset.simSkillOwner || '技能详情')}</strong>
      ${card.dataset.simSkillSource ? `<small data-sim-skill-provenance>${version(card.dataset.simSkillSource)}</small>` : ''}</div>
      <button type="button" data-battle-dialog-close aria-label="关闭技能详情" autofocus>${battleIcon('close')}</button></header>`;
    const copy = card.content.cloneNode(true);
    copy.querySelectorAll('details').forEach(details => { details.open = true; });
    dialog.append(copy);
    (document.body || simulation).append(dialog);
    const meta = workspaceMeta.get(simulation);
    openBattleDialog(dialog, trigger, meta?.signal);
  }

  function reportBlockForm() {
    return `<form class="md-sim-block-form" data-report-block-form hidden>
      <div class="md-sim-form-step">
        <span class="md-sim-form-step-title">1. 选择积木类型</span>
        <input type="hidden" name="type" value="bar_compare">
        <div class="md-sim-type-picker" role="radiogroup" aria-label="积木类型">
          ${Object.entries(customBlockTypes).map(([id, type], index) => `<button type="button" role="radio"
            class="md-sim-type-card" data-block-type-choice="${id}" aria-checked="${index === 0}">
            <span class="md-sim-type-card-icon">${battleIcon(type.icon)}</span>
            <strong>${escape(type.label)}</strong><small>${escape(type.hint)}</small></button>`).join('')}
        </div>
      </div>
      <div class="md-sim-form-step" data-bar-source-step>
        <div class="md-sim-form-step-head">
          <span class="md-sim-form-step-title">2. 数据来源</span>
          <div class="md-sim-mode-switch" role="group" aria-label="柱图数据来源">
            <button type="button" data-bar-mode="dynamic" aria-pressed="true">自动取数（跨战报共享）</button>
            <button type="button" data-bar-mode="static" aria-pressed="false">手动录入</button>
          </div>
        </div>
        <input type="hidden" name="binding" value="strategy_win_rate">
        <div class="md-sim-binding-grid" data-bar-binding-list role="radiogroup" aria-label="自动取数维度">
          ${Object.entries(dynamicBarBindings).map(([key, meta], index) => `<button type="button" role="radio"
            class="md-sim-binding-chip" data-bar-binding="${key}" aria-checked="${key === 'strategy_win_rate' || (index === 0 && false)}">
            <strong>${escape(meta.label)}</strong><small>${escape(meta.unit)}</small></button>`).join('')}
        </div>
      </div>
      <div class="md-sim-form-step">
        <span class="md-sim-form-step-title" data-basics-title>3. 模板名称与说明</span>
        <div class="md-sim-form-basics">
          <label>图表名称<input name="title" placeholder="例如：各策略胜率对照柱图" required maxlength="120"></label>
          <label data-block-unit>单位（选填）<input name="unit" placeholder="回合 / % / MP" maxlength="24"></label>
        </div>
        <label>模板说明（选填）<input name="description" placeholder="一句话补充展示口径或适用场景" maxlength="1200"></label>
      </div>
      <fieldset class="md-sim-form-step" data-block-rows-step><legend class="md-sim-form-step-title">数据行（特殊定制数据建议直接在聊天让助手算好推送）</legend><div data-block-rows></div>
        <button type="button" class="md-sim-pill-btn" data-block-add>${battleIcon('plus')}<span>添加数据行</span></button></fieldset>
      <div class="md-sim-form-footer">
        <button type="submit" class="md-sim-pill-btn is-primary">${battleIcon('check')}<span>保存并预览</span></button>
      </div></form>`;
  }

  function bindBlockForm(form, save) {
    const rows = form.querySelector('[data-block-rows]');
    const rowsStep = form.querySelector('[data-block-rows-step]');
    const sourceStep = form.querySelector('[data-bar-source-step]');
    const bindingList = form.querySelector('[data-bar-binding-list]');
    const basicsTitle = form.querySelector('[data-basics-title]');
    const add = form.querySelector('[data-block-add]');
    const type = form.elements.type;
    const bindingInput = form.elements.binding;
    const typeButtons = [...form.querySelectorAll('[data-block-type-choice]')];
    const modeButtons = [...form.querySelectorAll('[data-bar-mode]')];
    const bindingButtons = [...form.querySelectorAll('[data-bar-binding]')];
    let barMode = 'dynamic';
    const limits = () => type.value === 'metric_grid' ? [2, 6] : type.value === 'bar_compare' ? [1, 12] : [1, 8];

    function applyBindingMeta(key, force = false) {
      const meta = dynamicBinding(key);
      if (!meta) return;
      bindingInput.value = key;
      for (const btn of bindingButtons) btn.setAttribute('aria-checked', String(btn.dataset.barBinding === key));
      const allAutoTitles = new Set(Object.values(dynamicBarBindings).map(item => item.title));
      const allAutoDescs = new Set(Object.values(dynamicBarBindings).map(item => item.description));
      if (force || !form.elements.title.value.trim() || allAutoTitles.has(form.elements.title.value.trim())) {
        form.elements.title.value = meta.title;
      }
      form.elements.unit.value = meta.unit;
      if (force || !form.elements.description.value.trim() || allAutoDescs.has(form.elements.description.value.trim())) {
        form.elements.description.value = meta.description;
      }
    }

    function syncVisibility() {
      const isBar = type.value === 'bar_compare';
      const isDynamic = isBar && barMode === 'dynamic';
      sourceStep.hidden = !isBar;
      bindingList.hidden = !isDynamic;
      rowsStep.hidden = isDynamic;
      rowsStep.disabled = isDynamic;
      basicsTitle.textContent = isBar ? '3. 模板名称与说明' : '2. 基本信息';
      form.querySelector('[data-block-unit]').hidden = !isBar;
      for (const btn of modeButtons) btn.setAttribute('aria-pressed', String(btn.dataset.barMode === barMode));
    }

    function setBlockType(next) {
      if (!blockType(next)) return;
      type.value = next;
      for (const btn of typeButtons) btn.setAttribute('aria-checked', String(btn.dataset.blockTypeChoice === next));
      resetRows();
      syncVisibility();
      if (next === 'bar_compare' && barMode === 'dynamic') applyBindingMeta(bindingInput.value || 'strategy_win_rate');
    }

    function syncRows() {
      const [minimum, maximum] = limits();
      add.disabled = rows.children.length >= maximum;
      [...rows.children].forEach((row, index) => {
        row.setAttribute('aria-label', `第 ${index + 1} 行`);
        row.querySelector('[data-block-remove]').disabled = rows.children.length <= minimum;
      });
    }
    function addRow(focus = false) {
      const fields = blockType(type.value).fields.map(([name, label, kind = 'text', optional]) =>
        `<label>${label}${optional ? '（选填）' : ''}<input name="${name}" type="${kind}"
          ${kind === 'number' ? 'step="any"' : `maxlength="${['point', 'note', 'detail'].includes(name) ? 1200 : 120}"`}
          ${name === 'max' ? 'min="0"' : ''}${optional ? '' : ' required'}></label>`).join('');
      rows.insertAdjacentHTML('beforeend', `<div class="md-sim-form-row" role="group">${fields}
        <button type="button" class="md-sim-icon-btn" data-block-remove aria-label="删除此数据行">${battleIcon('close')}</button></div>`);
      syncRows();
      if (focus) rows.lastElementChild.querySelector('input').focus({ preventScroll: true });
    }
    function resetRows() {
      rows.replaceChildren();
      const initialRows = type.value === 'callout_note' ? 1 : 2;
      for (let index = 0; index < initialRows; index++) addRow();
    }
    for (const btn of typeButtons) btn.addEventListener('click', () => setBlockType(btn.dataset.blockTypeChoice));
    for (const btn of modeButtons) btn.addEventListener('click', () => {
      barMode = btn.dataset.barMode;
      syncVisibility();
      if (barMode === 'dynamic') applyBindingMeta(bindingInput.value || 'strategy_win_rate');
    });
    for (const btn of bindingButtons) btn.addEventListener('click', () => applyBindingMeta(btn.dataset.barBinding, true));
    add.addEventListener('click', () => addRow(true));
    rows.addEventListener('click', event => {
      const remove = event.target.closest('[data-block-remove]');
      if (!remove) return;
      const row = remove.closest('[role="group"]');
      const neighbour = row.nextElementSibling || row.previousElementSibling;
      row.remove();
      syncRows();
      neighbour?.querySelector('input').focus({ preventScroll: true });
    });
    type.addEventListener('change', () => setBlockType(type.value));
    form.addEventListener('reset', () => requestAnimationFrame(() => {
      barMode = 'dynamic';
      bindingInput.value = 'strategy_win_rate';
      setBlockType('bar_compare');
    }));
    form.addEventListener('submit', event => {
      event.preventDefault();
      const kind = type.value;
      const block = { type: kind, title: form.elements.title.value.trim() };
      const description = form.elements.description.value.trim();
      const unit = form.elements.unit.value.trim();
      if (description) block.description = description;
      if (kind === 'bar_compare' && unit) block.unit = unit;
      if (kind === 'bar_compare' && barMode === 'dynamic') {
        block.binding = bindingInput.value || 'strategy_win_rate';
        save(block);
        return;
      }
      const entries = [...rows.children].map(row => Object.fromEntries([...row.querySelectorAll('input')]
        .filter(input => input.value.trim())
        .map(input => [input.name, input.type === 'number' ? input.valueAsNumber : input.value.trim()])));
      if (kind === 'callout_note') block.points = entries.map(entry => entry.point);
      else block.items = entries;
      save(block);
    });
    setBlockType(type.value || 'bar_compare');
  }

  function layoutStorage(key, value) {
    if (!key) return null;
    try {
      if (value) localStorage.setItem(key, JSON.stringify(value));
      else return JSON.parse(localStorage.getItem(key));
    } catch {
      return null;
    }
  }

  function bindReportCustomization(workspace, { custom = [], reportKey, request, signal, simulation = null, customizeTrigger = null }) {
    const trigger = customizeTrigger || workspace?.closest('.codex-sheet, .codex-focus-frame, .cabinet-sheet, dialog')?.querySelector('[data-report-customize]');
    if (!trigger) return;
    const storageKey = reportKey ? `mingding.report-layout.${reportKey}` : '';
    const containingTab = node => node.closest('[data-battle-tab-panel]').dataset.battleTabPanel;
    const standard = new Map([...workspace.querySelectorAll('[data-report-block]')].filter(node => standardReportBlocks.has(node.dataset.reportBlock))
      .map(node => [node.dataset.reportBlock, node]));
    const original = new Map(custom.map((block, index) => [`original-${index}`, block]));
    const saved = layoutStorage(storageKey);
    const removedOriginals = new Set(Array.isArray(saved?.removedOriginals) ? saved.removedOriginals.filter(id => original.has(id)) : []);
    const activeOriginals = () => new Map([...original].filter(([id]) => !removedOriginals.has(id)));
    const attached = new Map(Array.isArray(saved?.attached) ? saved.attached.filter(entry =>
      Array.isArray(entry) && /^library-[\w-]+$/.test(entry[0]) && blockType(entry[1]?.type)).slice(0, Math.max(0, 6 - activeOriginals().size)) : []);
    const customEntries = () => new Map([...activeOriginals(), ...attached]);
    const defaultOrder = () => [...standardReportBlocks.keys()].filter(id => standard.has(id))
      .flatMap(id => id === 'round_replay' ? [...customEntries().keys(), id] : [id]);
    const completeDefault = () => [...new Set([...defaultOrder(), ...customEntries().keys()])];
    let order = [...new Set([...(Array.isArray(saved?.order) ? saved.order : []), ...completeDefault()])].filter(id => standard.has(id) || customEntries().has(id));
    let hidden = new Set(Array.isArray(saved?.hidden) ? saved.hidden : []);
    let library = [];
    let pending = false;
    let dialog;
    const overview = workspace.querySelector('[data-battle-tab-panel="overview"]');
    const tabs = reportTablist(workspace);
    const row = id => [...workspace.querySelectorAll('[data-report-block]')].find(node => node.dataset.reportBlock === id);
    const saveLayout = () => layoutStorage(storageKey, { order, hidden: [...hidden], attached: [...attached], removedOriginals: [...removedOriginals] });
    const title = id => standard.get(id)?.dataset.reportBlockLabel || standardReportBlocks.get(id) || customEntries().get(id)?.title || '';

    function applyLayout() {
      const tabOrder = new Set(overview?.querySelector('.bench-checkup') ? ['overview'] : []);
      for (const id of order) {
        const block = row(id);
        if (!block) continue;
        if (block.parentElement === overview) overview.append(block);
        if (!block.hasAttribute('data-battle-tab-panel')) block.hidden = hidden.has(id);
        if (!hidden.has(id)) tabOrder.add(containingTab(block));
      }
      const choices = [...tabs.querySelectorAll('[data-battle-tab]')];
      const panels = workspace.querySelectorAll('[data-battle-tab-panel]');
      const currentlySelected = choices.find(choice => choice.getAttribute('aria-selected') === 'true');
      for (const choice of choices) choice.hidden = !tabOrder.has(choice.dataset.battleTab);
      for (const key of tabOrder) tabs.append(choices.find(choice => choice.dataset.battleTab === key));
      tabs.hidden = !tabOrder.size;
      workspace.querySelector('[data-sim-layout-empty]').hidden = Boolean(tabOrder.size);
      if (!tabOrder.size) {
        for (const panel of panels) panel.hidden = true;
      } else if (!currentlySelected || currentlySelected.hidden) {
        selectReportTab(tabs, tabs.querySelector('[data-battle-tab]:not([hidden])'), false, true);
      } else {
        for (const panel of panels) panel.hidden = panel.id !== currentlySelected.getAttribute('aria-controls');
      }
      for (const link of workspace.querySelectorAll('[data-sim-open-replay]')) link.disabled = !tabOrder.has('replay');
    }

    function mountBlock(id, block) {
      if (customEntries().size >= 6) throw new Error('这份战报最多可挂载 6 个自定义积木。');
      attached.set(id, block);
      overview.insertAdjacentHTML('beforeend', renderCustomBlock(block, id, simulation));
      order.push(id);
      applyLayout();
      saveLayout();
    }

    function detachBlock(id) {
      if (!customEntries().has(id)) return;
      row(id)?.remove();
      order = order.filter(item => item !== id);
      hidden.delete(id);
      if (attached.has(id)) attached.delete(id);
      else if (original.has(id)) removedOriginals.add(id);
      applyLayout();
      paintOrder();
      paintLibrary();
      saveLayout();
      status('已从当前战报移出该自定义版块。');
    }

    function isSavedInLibrary(id) {
      const block = customEntries().get(id);
      if (!block) return false;
      const key = canonicalBlockKey(block);
      return library.some(item => id === `library-${item.id}` || canonicalBlockKey(item.block) === key);
    }

    function blockMeta(id) {
      if (Object.hasOwn(standardBlockMeta, id)) return standardBlockMeta[id];
      const customBlock = customEntries().get(id);
      const type = blockType(customBlock?.type);
      return { icon: type?.icon || 'layout', scope: dynamicBinding(customBlock?.binding) ? '动态图' : '自定义', kind: 'custom' };
    }

    function paintOrder(focus) {
      if (!dialog) return;
      const list = dialog.querySelector('[data-report-layout]');
      list.innerHTML = order.map((id, index) => {
        const isHidden = hidden.has(id);
        const meta = blockMeta(id);
        const isCustom = customEntries().has(id);
        const savedInLib = isCustom && isSavedInLibrary(id);
        return `<li class="md-sim-layout-card" data-layout-id="${escape(id)}"${isHidden ? ' data-layout-hidden="true"' : ''}>
          <label class="md-sim-layout-toggle"><input type="checkbox" data-layout-visible${isHidden ? '' : ' checked'}>
            <span class="md-sim-check-box" aria-hidden="true">${battleIcon('check')}</span>
            <span class="md-sim-layout-meta">${battleIcon(meta.icon)}<span class="md-sim-layout-name">${escape(title(id))}</span>
              <span class="md-sim-scope-tag" data-scope-kind="${meta.kind}">${escape(meta.scope)}</span></span></label>
          <div class="md-sim-layout-actions">
            <button type="button" class="md-sim-icon-btn" data-layout-move="-1" aria-label="上移 ${escape(title(id))}"${index ? '' : ' disabled'}>${battleIcon('up')}</button>
            <button type="button" class="md-sim-icon-btn" data-layout-move="1" aria-label="下移 ${escape(title(id))}"${index === order.length - 1 ? '' : ' disabled'}>${battleIcon('down')}</button>
            ${isCustom ? (savedInLib
              ? `<button type="button" class="md-sim-pill-btn is-saved" data-layout-save data-layout-saved="true" disabled>${battleIcon('check')}<span>已收藏</span></button>`
              : `<button type="button" class="md-sim-pill-btn" data-layout-save>${battleIcon('star')}<span>收藏到我的积木库</span></button>`) : ''}
            ${isCustom ? `<button type="button" class="md-sim-icon-btn is-danger" data-layout-remove aria-label="移出 ${escape(title(id))}" title="从当前战报移出">${battleIcon('trash')}</button>` : ''}
          </div></li>`;
      }).join('');
      if (focus) [...list.children].find(item => item.dataset.layoutId === focus.id)
        ?.querySelector(`[data-layout-move="${focus.direction}"]:not([disabled])`)?.focus({ preventScroll: true });
    }

    function paintLibrary() {
      if (!dialog) return;
      const originalKeys = new Set([...activeOriginals().values()].map(canonicalBlockKey));
      dialog.querySelector('[data-report-library]').innerHTML = library.length ? library.map(({ id, block }) => {
        const type = blockType(block?.type);
        if (!type) return '';
        const bound = block.type === 'bar_compare' ? dynamicBinding(block.binding) : undefined;
        const used = attached.has(`library-${id}`) || originalKeys.has(canonicalBlockKey(block));
        const count = bound ? `跨战报自动取数 · ${bound.label}` : Array.isArray(block.items) ? `${block.items.length} 项数据` : Array.isArray(block.points) ? `${block.points.length} 条结论` : '';
        return `<li class="md-sim-library-card" data-library-id="${escape(id)}">
          <div class="md-sim-library-main">
            <div class="md-sim-library-head">
              <span class="md-sim-type-badge" data-block-kind="${block.type}">${battleIcon(type.icon)}<span>${escape(bound ? '动态柱图' : type.label)}</span></span>
              ${count ? `<span class="md-sim-library-count">${escape(count)}</span>` : ''}
            </div>
            <strong class="md-sim-library-name">${escape(block.title)}</strong>
            ${block.description ? `<small class="md-sim-library-desc">${escape(block.description)}</small>` : ''}
          </div>
          <div class="md-sim-library-actions">
            <button type="button" class="md-sim-pill-btn ${used ? 'is-used' : 'is-primary'}" data-library-use${used ? ' disabled' : ''}>${battleIcon(used ? 'check' : 'plus')}<span>${used ? '已沿用' : '沿用到当前战报'}</span></button>
            <button type="button" class="md-sim-pill-btn is-danger" data-library-delete aria-label="删除 ${escape(block.title)}">${battleIcon('trash')}<span>删除</span></button>
          </div></li>`;
      }).join('') : '<li class="md-sim-library-empty">积木库还没有模板，可点击上方「新建 DIY 图表模板」一键添加跨战报动态柱图，或收藏战报中的定制图表。</li>';
    }

    function status(message, error = false) {
      const output = dialog?.querySelector('[data-library-status]');
      if (!output) return;
      output.textContent = message;
      output.toggleAttribute('data-error', error);
    }

    function updateLibrary(item) {
      library = [...library.filter(row => row.id !== item.id), item];
      paintOrder();
      paintLibrary();
    }

    async function writeLibrary(body, method) {
      return request('report-blocks', { body, method, signal });
    }

    async function perform(action) {
      if (pending || !dialog?.open) return;
      const activeDialog = dialog;
      pending = true;
      status('正在处理…');
      try {
        await action(activeDialog);
      } catch (error) {
        if (activeDialog.open && !signal?.aborted) status(error.message, true);
      } finally {
        pending = false;
      }
    }

    function swapBlock(id, direction) {
      const index = order.indexOf(id);
      if (index < 0 || !order[index + direction]) return;
      [order[index], order[index + direction]] = [order[index + direction], order[index]];
      applyLayout();
      paintOrder({ id, direction });
      saveLayout();
    }

    function dispatch(event) {
      const button = event.target.closest('button');
      if (!button) return;
      const id = button.closest('[data-layout-id]')?.dataset.layoutId;
      const libraryId = button.closest('[data-library-id]')?.dataset.libraryId;
      if (button.matches('[data-layout-move]')) swapBlock(id, Number(button.dataset.layoutMove));
      if (button.matches('[data-layout-remove]')) detachBlock(id);
      if (button.matches('[data-layout-reset]')) {
        for (const origId of removedOriginals) {
          if (!row(origId) && original.has(origId)) {
            overview.insertAdjacentHTML('beforeend', renderCustomBlock(original.get(origId), origId, simulation));
          }
        }
        removedOriginals.clear();
        order = completeDefault();
        hidden.clear();
        applyLayout();
        paintOrder();
        paintLibrary();
        saveLayout();
        status('已恢复默认排布。');
      }
      if (button.matches('[data-layout-save]')) perform(async activeDialog => {
        const item = await writeLibrary({ block: customEntries().get(id) }, 'POST');
        if (activeDialog.open) { updateLibrary(item); status('已收藏到积木库。'); }
      });
      if (button.matches('[data-library-use]')) {
        const entry = library.find(item => item.id === libraryId);
        try {
          mountBlock(`library-${libraryId}`, entry.block);
          paintOrder();
          paintLibrary();
          status('已沿用到当前战报。');
        } catch (error) {
          status(error.message, true);
        }
      }
      if (button.matches('[data-library-delete]')) perform(async activeDialog => {
        await writeLibrary({ id: libraryId }, 'DELETE');
        library = library.filter(item => item.id !== libraryId);
        if (activeDialog.open) { paintOrder(); paintLibrary(); status('已删除模板。'); }
      });
      if (button.matches('[data-library-new]')) {
        const form = dialog.querySelector('[data-report-block-form]');
        form.hidden = !form.hidden;
        button.setAttribute('aria-expanded', String(!form.hidden));
        if (!form.hidden) form.querySelector('[name="title"]').focus({ preventScroll: true });
      }
    }

    async function open() {
      if (dialog?.open) return;
      dialog = document.createElement('dialog');
      const activeDialog = dialog;
      dialog.className = 'md-sim-dialog studio-glass-dialog md-sim-layout-dialog';
      dialog.setAttribute('aria-label', '版块定制');
      dialog.innerHTML = `<header><h2>${battleIcon('layout')}<span>版块定制</span></h2>
        <button type="button" class="md-sim-icon-btn" data-battle-dialog-close aria-label="关闭版块定制" autofocus>${battleIcon('close')}</button></header>
        <div class="md-sim-layout-content">
          <section class="md-sim-layout-section"><div class="md-sim-layout-section-head"><div><h3>当前战报排布</h3><p>勾选控制显隐，上下调整顺序，自定义版块可随时收藏或移出</p></div>
            <button type="button" class="md-sim-pill-btn" data-layout-reset>${battleIcon('reset')}<span>恢复默认排布</span></button></div><ol data-report-layout></ol></section>
          <section class="md-sim-layout-section"><div class="md-sim-layout-section-head"><div><h3>我的 DIY 图表与积木库</h3><p>跨战报自动取数模板与定制图表收藏库</p></div>
            <button type="button" class="md-sim-pill-btn is-primary" data-library-new aria-expanded="false">${battleIcon('plus')}<span>新建 DIY 图表模板</span></button></div>
            <aside class="md-sim-agent-hint" data-agent-open-hint>${battleIcon('star')}<p><strong>支持助手开放定制：</strong>通用维度柱图可直接在此一键新建，跨任意战报自动取数；如需<strong>特殊口径定制图表</strong>（如角色专属机制触发次数、特定回合资源差等），直接在聊天里告诉助手，算完会自动推送进本战报并支持收藏或移出。</p></aside>
            ${reportBlockForm()}<div data-library-preview aria-label="新积木预览" hidden></div><ul data-report-library></ul></section>
        </div><p data-library-status role="status"></p>`;
      (document.body || workspace).append(dialog);
      dialog.addEventListener('click', dispatch);
      dialog.addEventListener('change', event => {
        if (!event.target.matches('[data-layout-visible]')) return;
        const item = event.target.closest('[data-layout-id]');
        const id = item.dataset.layoutId;
        if (event.target.checked) hidden.delete(id);
        else hidden.add(id);
        item.toggleAttribute('data-layout-hidden', !event.target.checked);
        applyLayout();
        saveLayout();
      });
      bindBlockForm(dialog.querySelector('form'), block => perform(async activeDialog => {
        if (customEntries().size >= 6) throw new Error('这份战报最多可挂载 6 个自定义积木。');
        const item = await writeLibrary({ block }, 'POST');
        const id = `library-${item.id}`;
        if (!attached.has(id)) mountBlock(id, item.block);
        if (!activeDialog.open) return;
        updateLibrary(item);
        const form = dialog.querySelector('form');
        form.reset();
        form.hidden = true;
        const preview = dialog.querySelector('[data-library-preview]');
        preview.innerHTML = renderCustomBlock(item.block, `preview-${id}`, simulation);
        preview.hidden = false;
        dialog.querySelector('[data-library-new]').setAttribute('aria-expanded', 'false');
        dialog.querySelector('[data-library-new]').focus({ preventScroll: true });
        status('模板已保存，图表已加入当前战报。');
      }));
      paintOrder();
      paintLibrary();
      openBattleDialog(dialog, trigger, signal);
      status('正在读取积木库…');
      try {
        const result = await request('report-blocks', { signal });
        if (!activeDialog.open) return;
        library = result.items;
        paintOrder();
        paintLibrary();
        status('');
      } catch (error) {
        if (activeDialog.open && !signal?.aborted) status(error.message, true);
      }
    }

    for (const removedId of removedOriginals) row(removedId)?.remove();
    for (const [id, block] of attached) overview.insertAdjacentHTML('beforeend', renderCustomBlock(block, id, simulation));
    applyLayout();
    trigger.addEventListener('click', open, signal ? { signal } : undefined);
    signal?.addEventListener('abort', () => {
      if (dialog?.isConnected) {
        if (dialog.open) dialog.close();
        dialog.remove();
      }
    }, { once: true });
  }

  const benchmarkKinds = {active:"主动", passive:"被动", equipment:"装备", ascension:"登神", element:"要素", authority:"权能", law:"法则", skill:"技能"};
  const benchmarkMetricSets = {
    tank: [["averageSurvivalRounds","平均存活回合","number"],["surviveFiveRate","前五回合存活率"],["averageDamageTaken","场均有效承伤","number"],["unresolved25Rate","25 回合未决率"]],
    support: [["winRateLift","团队胜率增量","lift"],["partnerSurvivalLift","搭档存活率增量","lift"],["partnerSurvivalRate","搭档存活率"],["controlCoverage","有效控制覆盖"],["healingCoverage","有效治疗覆盖"]],
    summon: [["averageSurvivalRounds","裸本体平均存活回合","number"],["surviveFiveRate","前五回合存活率"],["averageDamageTaken","场均有效承伤","number"]],
  };
  function benchmarkStats(result, role) {
    const metrics = result.metrics || {};
    const common = [["winRate", role === "summon" ? "裸本体胜率" : "胜率"],["tenRoundRate","10 回合内终结率"],
      ["averageRounds","平均回合","number"],["emptyMpRate","空蓝率"],["emptySpRate","空体率"]];
    const entries = [...(benchmarkMetricSets[role] || []), ...common.filter(([key]) => role !== "summon" || key !== "winRate")];
    return `<dl>${entries.map(([key,label,unit]) => {
      const n = metrics[key];
      const formatted = !Number.isFinite(n) ? "—" : unit === "lift" ? `${n > 0 ? "+" : ""}${number(100*n)} 个百分点` :
        unit === "number" ? number(n) : percent(n);
      return `<div><dt>${label}</dt><dd>${formatted}</dd></div>`;
    }).join("")}</dl>`;
  }
  function benchmarkAudit(audit) {
    if (!audit) return "";
    const legacy = !Array.isArray(audit.partialItems);
    const incomplete = audit.unmodeledItems || [];
    const partialItems = audit.partialItems || incomplete.filter(item => item.modeledParts?.length);
    const skippedItems = audit.skippedItems || incomplete.filter(item => !item.modeledParts?.length);
    const types = [["active", ["主动", "技能"]], ["passive", ["被动"]], ["equipment", ["装备"]],
      ["ascension", ["登神", "要素", "权能", "法则", "神位", "神国"]]];
    const groups = types.map(([key, [label, ...others]]) => ({
      label,
      full: audit[key + "Full"] ?? audit[key + "Modeled"] ?? 0,
      partial: audit[key + "Partial"] ?? partialItems.filter(item => [key, label, ...others].includes(item.kind)).length,
      total: audit[key + "Total"] ?? 0,
    }));
    const sum = key => groups.reduce((total, group) => total + group[key], 0);
    const full = audit.full ?? sum("full");
    const partial = audit.partial ?? partialItems.length;
    const total = audit.total ?? sum("total");
    const skipped = audit.skipped ?? Math.max(0, total - full - partial);
    const states = [["full", "完整建模", full], ["partial", "部分建模", partial],
      ["skipped", legacy ? "旧报告未列已算项" : "整卡跳过", skipped]];
    const perType = groups.filter(group => group.total > 0).map(group =>
      `<span>${group.label} <b>${escape(group.full + group.partial)} / ${escape(group.total)}</b>${group.partial ? `（部分 ${escape(group.partial)}）` : ""}</span>`).join("");
    function items(label, list) {
      if (!list?.length) return "";
      return `<details><summary>${label} <b>${list.length}</b></summary><ul>${list.map(item =>
        typeof item === "string" ? `<li>${escape(item)}</li>` :
          `<li><strong>${escape(item.name)}</strong> ${escape(benchmarkKinds[item.kind] || item.kind || "")}
            ${item.modeledParts?.length ? `<small><b>已算</b> ${item.modeledParts.map(escape).join("、")}</small>` : ""}
            ${item.unmodeledParts?.length ? `<small><b>未算</b> ${item.unmodeledParts.map(escape).join("、")}</small>` : ""}
            ${!item.unmodeledParts?.length && item.reason ? `<small>${escape(item.reason)}</small>` : ""}</li>`).join("")}</ul></details>`;
    }
    return `<div class="bench-audit">
      <div class="bench-coverage"><strong>参与结算 ${escape(full + partial)} / ${escape(total)}</strong>
        <span>含完整与部分建模</span></div>
      <div class="bench-coverage-track" aria-hidden="true">${states.filter(([, , count]) => count > 0).map(([key, , count]) =>
        `<span data-model-state="${key}" style="flex-grow:${escape(count)}"></span>`).join("")}</div>
      <div class="bench-coverage-legend">${states.map(([key, label, count]) =>
        `<span><i data-model-state="${key}" aria-hidden="true"></i>${label} <b>${escape(count)}</b></span>`).join("")}</div>
      ${perType ? `<div class="bench-audit-counts">${perType}</div>` : ""}
      ${audit.lowCoverage ? `<div class="bench-fuse"><strong>部分机制仍需补齐评估</strong>
        <span>${escape(!legacy && audit.coverageNotice || "结果反映下列已算项目。未入模的机制可由聊天助手补齐评估。")}</span></div>` : ""}
      ${items("已部分结算", partialItems)}${items(legacy ? "旧报告未列已算项" : "整卡未入模", skippedItems)}
      ${items("已由本次专项脚本建模",audit.agentCustomModeled)}${items("完整建模清单",audit.modeledItems)}</div>`;
  }
  function beastMirrors(rows, forms, selected) {
    const groups = forms.map(form => ({
      name: form || "常态",
      rows: rows.filter(row => (row.form || "") === form).sort((a,b) =>
        Number(a.mirror === "aoe") - Number(b.mirror === "aoe") ||
        String(a.opponentName).localeCompare(String(b.opponentName),"zh-CN")),
    }));
    const column = index => `data-mirror-column="${index}"${index === selected ? ' data-current' : ''}`;
    const groupHeaders = groups.map((group,index) => {
      const mc = group.rows[0]?.mc;
      return `<th scope="colgroup" colspan="${group.rows.length}" ${column(index)}>${escape(group.name)}
        ${Number.isFinite(mc) ? `<span>MC ${number(mc)} · 受击评级 <b>+${number(2*(mc-1))}</b> = 2 × (${number(mc)} − 1)</span>` : ""}</th>`;
    }).join("");
    const cells = render => groups.map((group,index) => group.rows.map(row => render(row,index)).join("")).join("");
    function table(metrics, core) {
      const targets = cells((row,i) => `<th scope="col" ${column(i)} class="${core ? "bench-result" : ""}">
        ${row.mirror === "aoe" ? "范围爆发" : "纯单体"}<small>${escape(row.opponentName)}</small></th>`);
      return `<div class="bench-mirror-scroll"><table class="bench-mirrors" aria-label="${core ? "巨兽双镜核心指标" : "巨兽双镜全部指标"}">
        <thead><tr><th scope="col" rowspan="2">指标</th>${groupHeaders}</tr><tr>${targets}</tr></thead>
        <tbody>${metrics.map(([key,label,unit]) => `<tr><th scope="row">${label}</th>${cells((row,i) => {
          const value = unit === "damage" ? row.counts?.[key] : row.metrics?.[key];
          return `<td ${column(i)}>${Number.isFinite(value) ? (unit ? number(value) : percent(value)) : "—"}</td>`;
        })}</tr>`).join("")}</tbody></table></div>`;
    }
    const core = [["criticalRate","受击暴击率"],["strongCriticalRate","强 / 超暴击率"],
      ["sizeStrongCriticalRate","因体型升至强 / 超暴击"],["aoeExtraDamageShare","范围承伤额外折损"]];
    const rest = [["sizeCriticalRate","因体型触发暴击"],["superCriticalRate","受击超暴击率"],["winRate","胜率"],
      ["tenRoundRate","10 回合内终结率"],["averageRounds","平均回合","number"],["emptyMpRate","空蓝率"],["emptySpRate","空体率"],
      ["aoeBaseDamage","范围攻击累计基准","damage"],["aoeGeometryDamage","体型结算累计承伤","damage"]];
    return `<div class="bench-mirror-view">
      ${groups.length > 1 ? `<div class="bench-form-picker" role="group" aria-label="查看形态">${groups.map((group,i) =>
        `<button type="button" data-mirror-form="${i}" aria-pressed="${selected === i}">${escape(group.name)}</button>`).join("")}</div>` : ""}
      ${table(core,true)}<details class="bench-all-metrics"><summary>全部指标与范围承伤明细</summary>
        ${table(rest,false)}<p>范围承伤额外折损为体型结算与基准的差额，占体型结算累计承伤的比例。</p></details></div>`;
  }
  function benchmarkOverview(bench) {
    if (!bench) return "";
    const rows = bench.results || [], forms = [...new Set(rows.map(row => row.form || ""))];
    const audits = bench.formAudits || [];
    const mirrors = bench.archetype === "beast";
    const selected = Math.max(0, forms.findIndex(form => rows.some(row => (row.form || "") === form && row.mc > 1)));
    const byForm = mirrors && forms.length > 1 && audits.some(row => forms.includes(row.form || ""));
    const extraAudits = [...(byForm ? [] : audits.slice(1)), ...(bench.opponentAudits || [])];
    const primaryAudit = byForm ? forms.map((form, index) => {
      const row = audits.find(entry => (entry.form || "") === form);
      return `<section data-mirror-audit="${index}"${index === selected ? " data-current" : ""}>
        <h5>${escape(row?.name || bench.subject?.name)} · ${escape(form || "常态")}</h5>
        ${benchmarkAudit(row?.modelingAudit) || '<p>本报告缺少此形态的机制清单。</p>'}</section>`;
    }).join("") : benchmarkAudit(audits[0]?.modelingAudit || bench.modelingAudit);
    return `<section class="bench-checkup" aria-label="战力对标体检总览">
      <header><small>战力对标体检总览</small><h3>${escape(bench.subject?.name)} <span>第 ${escape(bench.subject?.tier ?? bench.tier)} 阶</span></h3>
        <p>${escape(bench.archetypeLabel)} <span>·</span> ${(bench.forms || []).map(escape).join(" / ")}</p>
        <b class="bench-ruler">标尺 ${escape(bench.tier)} 阶 · ${escape(bench.rulerLabel)}</b>
        ${bench.ascensionNotice ? `<p class="bench-ascension-notice">${escape(bench.ascensionNotice)}</p>` : ""}</header>
      <h4>逐对手对照</h4>${mirrors ? beastMirrors(rows,forms,selected) : `<div class="bench-form-grid">${forms.map(form => `<section class="bench-form">
        ${form ? `<h5>${escape(form)}</h5>` : ""}<div class="bench-results">${rows.filter(row => (row.form || "") === form).map(row => {
          const mirror = {single:"纯单体对手",aoe:"含 AoE 爆发靶"}[row.mirror];
          const group = bench.archetype === "support" ? (row.group === "baseline" ? "基线组" : "受测组") : "";
          return `<article class="bench-result"><header>${mirror || group ? `<small>${mirror || group}</small>` : ""}
            <strong>${escape(row.opponentName)}</strong></header>${benchmarkStats(row,bench.archetype)}</article>`;
        }).join("")}</div></section>`).join("")}</div>`}
      ${bench.summonBudget ? `<h4>召唤预算核对</h4><p>裸本体的结果单独列示。召唤单位须由聊天助手补入后再推演。</p>
      <ul>${(bench.summonBudget.checks || []).map(check => `<li><strong>${escape(check.label)} · ${escape(check.status)}</strong> ${escape(check.detail)}</li>`).join("")}</ul>` : ""}
      ${bench.alerts?.length ? `<div class="bench-alerts"><h4>边界提醒</h4>${bench.alerts.map(alert =>
        `<p class="${alert.level === "warn" ? "bench-alert-warn" : ""}"><i aria-hidden="true">✧</i>${escape(alert.message)}</p>`).join("")}</div>` : ""}
      <h4>机制建模覆盖率与未建模清单</h4>
      ${!byForm && audits.length > 1 ? `<h5>${escape(audits[0].name)} · ${escape(audits[0].form)}</h5>` : ""}
      ${primaryAudit}
      ${extraAudits.map(row => `<details class="bench-other-audit"><summary>${escape(row.name)}${row.form ? " · " + escape(row.form) : ""} · 机制清单</summary>${benchmarkAudit(row.modelingAudit)}</details>`).join("")}</section>`;
  }
  const workspaceMeta = new WeakMap();

  function resolveActorPayload(node, participants = []) {
    const id = node?.dataset?.battleActorOpen || '';
    const name = node?.dataset?.actorName || '';
    const found = participants.find(actor => (id && String(actor.id || '') === id) || (name && cleanActorName(actor.name) === cleanActorName(name)));
    if (found) {
      return {
        id: found.id,
        name: found.name,
        tier: found.tier,
        mc: found.mc,
        form: found.form,
        sourceRef: found.sourceRef || node?.dataset?.actorSourceRef || found.provenance?.sourceRef || null,
        dossierId: found.dossierId || node?.dataset?.actorDossierId || found.provenance?.dossierId || null,
        branchId: found.branchId || found.provenance?.branchId || null,
        provenance: found.provenance || null,
      };
    }
    return {
      id: id || null,
      name: name || id || '',
      sourceRef: node?.dataset?.actorSourceRef || null,
      dossierId: node?.dataset?.actorDossierId || null,
    };
  }

  function bindActorInteractions(content, participants = [], { onOpenCharacterCard, signal } = {}) {
    if (!content || typeof onOpenCharacterCard !== 'function') return;
    const enhanceWraps = () => {
      for (const wrap of content.querySelectorAll('.md-sim-actor-wrap[data-battle-actor-open]')) {
        wrap.setAttribute('role', 'button');
        wrap.tabIndex = 0;
        wrap.dataset.actorClickable = 'true';
        wrap.setAttribute('aria-label', `查看角色「${wrap.dataset.actorName || ''}」档案`);
      }
    };
    enhanceWraps();
    const fire = target => {
      const trigger = target?.closest?.('[data-battle-actor-open]');
      if (!trigger || !content.contains(trigger)) return false;
      onOpenCharacterCard(resolveActorPayload(trigger, participants));
      return true;
    };
    content.addEventListener('click', event => {
      if (event.defaultPrevented) return;
      if (fire(event.target)) event.stopPropagation();
    }, signal ? { signal } : undefined);
    content.addEventListener('keydown', event => {
      if (!['Enter', ' '].includes(event.key)) return;
      const trigger = event.target?.closest?.('.md-sim-actor-wrap[data-battle-actor-open]');
      if (!trigger || !content.contains(trigger)) return;
      event.preventDefault();
      fire(trigger);
    }, signal ? { signal } : undefined);
  }

  function renderSimulation(report, portraits, { showTitle = true, externalTabs, round, caseId, directReplay,
    skillGlossary, reportKey, request, onOpenCharacterCard, scrollHost, customizeTrigger } = {}) {
    const data = report.simulation;
    const blocks = blockSet(data);
    const interactiveActors = typeof onOpenCharacterCard === 'function';
    const summonBudgetOnly = report.benchmark?.archetype === "summon";
    if (summonBudgetOnly) blocks.delete("summary_compare");
    const glossary = (skillGlossary || report.skillGlossary || data.skillGlossary || [])
      .filter(skill => skill?.name).map((skill, index) => ({ ...skill, index }));
    const allSkills = [...glossary];
    const caseSkills = new Map();
    for (const item of data.representatives) {
      if (!item.skillGlossary) continue;
      const cards = item.skillGlossary.filter(skill => skill?.name).map(skill => {
        const card = { ...skill, index: allSkills.length };
        allSkills.push(card);
        return card;
      });
      caseSkills.set(item.id, cards);
    }
    const custom = data.customBlocks || [];
    const findPortrait = portraitIndex(portraits, data.participants);
    const first = data.representatives.find(item => item.id === caseId) || data.representatives[0];
    const replay = blocks.has('round_replay') && (first ? `
      <div class="md-sim-replay-controls" data-sim-replay-controls>
        ${data.representatives.length > 1 ? `<div class="md-sim-case-select">${StudioControls.select({
          label: '代表战局', value: first.id, attrs: { 'data-sim-case-picker': 'true' },
          options: data.representatives.map(item => ({ value: item.id, label: item.title })),
        })}</div>` : ''}
        ${data.representatives.map(item => simulationTimeline(item, item === first ? round : undefined, item === first)).join('')}
        ${getViewControls()}
      </div>
      <div class="md-sim-replay-scroll" data-sim-replay-scroll role="region" aria-label="当前回合回放" tabindex="0">
        ${data.representatives.map(item => simulationCase(item, data, findPortrait,
          isResourceComparison(report.comparison) || !report.comparison && Boolean(data.focusId), item === first, item === first ? round : undefined, caseSkills.get(item.id) || glossary, interactiveActors)).join('')}
      </div>`
      : '<p class="md-sim-empty">这份战报没有保存代表战局。</p>');
    const sections = [
      { key: 'overview', label: '对照总览', html: benchmarkOverview(report.benchmark) + simulationOverview(data, report.comparison, blocks, glossary) +
        custom.map((block, index) => renderCustomBlock(block, `original-${index}`, data)).join('') },
      { key: 'replay', label: '逐回合回放', html: replay, block: 'round_replay' },
      { key: 'methodology', label: '演练口径与来源', html: blocks.has('methodology') && methodology(data, report.comparison, glossary) },
    ].filter(section => section.html);
    if (request && !sections.some(section => section.key === 'overview')) {
      sections.unshift({ key: 'overview', label: '对照总览', html: '' });
    }
    if (!sections.length) sections.push({ key: 'overview', label: '对照总览', html: '<p>这份战报没有可显示的区块。</p>' });
    const tabs = reportTabs(sections, directReplay ? 'replay' : 'overview', externalTabs, true);
    const skillCards = skillCardTemplates(allSkills);
    const detectedMode = detectReportCoordMode({ simulation: data });
    const formattedProtocol = formatProtocolBadge(data.protocolVersion, detectedMode, report.active_protocol);
    return { ...tabs, protocol: formattedProtocol, coordMode: detectedMode, customizable: Boolean(request),
      bind(content, signal, bindOptions = {}) {
        const ws = content?.querySelector?.('[data-battle-simulation]');
        const activeSignal = signal || bindOptions.signal;
        const activeScrollHost = bindOptions.scrollHost || scrollHost || null;
        const activeOpenChar = bindOptions.onOpenCharacterCard || onOpenCharacterCard || null;
        const activeTrigger = bindOptions.customizeTrigger || customizeTrigger || null;
        if (ws) {
          workspaceMeta.set(ws, { signal: activeSignal, scrollHost: activeScrollHost, onOpenCharacterCard: activeOpenChar, participants: data.participants });
          if (request) bindReportCustomization(ws, { custom, reportKey, request, signal: activeSignal, simulation: data, customizeTrigger: activeTrigger });
        }
        bindActorInteractions(content, data.participants, { onOpenCharacterCard: activeOpenChar, signal: activeSignal });
        activeSignal?.addEventListener('abort', () => {
          hideMCTooltip();
          if (ws) {
            replayHistories.get(ws)?.clear?.();
            replayHistories.delete(ws);
            workspaceMeta.delete(ws);
          }
        }, { once: true });
      },
      html: `<article class="md-battle md-sim" data-battle-workspace="${tabs.prefix}" data-battle-simulation aria-label="多场战斗演练">
      ${showTitle ? `<h2>${version(report.title || '战斗演练')}</h2>` : ''}<div class="md-sim-return-slot"></div>
      ${tabs.html}${skillCards}${reportLayoutEmpty}</article>` };
  }

  function ledgerSetup(report) {
    const source = report.sources || {};
    const actors = report.setup?.actors || [];
    return [
      report.requestQuote && `<p>${escape(report.requestQuote)}</p>`,
      report.setup?.notes && `<p>${escape(report.setup.notes)}</p>`,
      report.setup?.diceOrigin && `<p>骰序来源 · ${escape(report.setup.diceOrigin)}</p>`,
      source.protocol && `<p>协议 · ${escape(formatProtocolBadge(source.protocol.displayVersion || source.protocol.version, source.protocol.coordMode || ''))}${source.protocol.file ? `（${escape(source.protocol.file)}）` : ''}</p>`,
      ...actors.map(actor => {
        const reference = source.characters?.find(item => item.uid === actor.uid);
        return actor.notes || reference ? `<p><b>${escape(actor.name)}</b> ${escape(reference?.saveLabel || [reference?.file, reference?.version].filter(Boolean).join(' · '))} ${escape(actor.notes)}</p>` : '';
      }),
    ].filter(Boolean).join('');
  }

  function renderSheetReplay(input, { portraits, round, caseId, replayNav = '', setup, directReplay, externalTabs = true,
    skillGlossary = input?.skillGlossary, reportKey, request, onOpenCharacterCard, scrollHost, customizeTrigger } = {}) {
    const report = input?.report || input;
    if (report?.simulation) return renderSimulation(report, portraits || [],
      { showTitle: false, externalTabs, round, caseId, directReplay, skillGlossary, reportKey, request, onOpenCharacterCard, scrollHost, customizeTrigger });
    const replay = render({ report, round }, { portraits, showTitle: false, replay: true, sheet: true, setup: '', skillGlossary });
    const sources = setup ?? (report && typeof report === 'object' ? ledgerSetup(report) : '');
    const sections = [{ key: 'replay', label: '战报回放', html: replay + replayNav, block: request ? 'round_replay' : '' }];
    if (sources) sections.push({ key: 'methodology', label: '本场约定与来源',
      block: request ? 'methodology' : '', html: `<div class="md-sim-panel md-sim-scope"><h3>本场约定与来源</h3>${sources}</div>` });
    if (request) sections.push({ key: 'overview', label: '自定义积木', html: '' });
    const tabs = reportTabs(sections, 'replay', externalTabs);
    const participants = report?.setup?.actors || [];
    const detectedMode = detectReportCoordMode(input);
    const rawProto = report?.sources?.protocol?.displayVersion || report?.sources?.protocol?.version || '';
    const activeProto = input?.active_protocol || report?.active_protocol || null;
    const protocol = (rawProto || activeProto || detectedMode)
      ? formatProtocolBadge(rawProto, detectedMode, activeProto)
      : '';
    return { ...tabs, protocol, coordMode: detectedMode, customizable: Boolean(request),
      bind(content, signal, bindOptions = {}) {
        const ws = content?.querySelector?.('.md-report-single');
        const activeSignal = signal || bindOptions.signal;
        const activeScrollHost = bindOptions.scrollHost || scrollHost || null;
        const activeOpenChar = bindOptions.onOpenCharacterCard || onOpenCharacterCard || null;
        const activeTrigger = bindOptions.customizeTrigger || customizeTrigger || null;
        if (ws) {
          workspaceMeta.set(ws, { signal: activeSignal, scrollHost: activeScrollHost, onOpenCharacterCard: activeOpenChar, participants });
          if (request) bindReportCustomization(ws, { reportKey, request, signal: activeSignal, customizeTrigger: activeTrigger });
        }
        bindActorInteractions(content, participants, { onOpenCharacterCard: activeOpenChar, signal: activeSignal });
        activeSignal?.addEventListener('abort', () => {
          hideMCTooltip();
          if (ws) {
            replayHistories.get(ws)?.clear?.();
            replayHistories.delete(ws);
            workspaceMeta.delete(ws);
          }
        }, { once: true });
      },
      html: `<div class="md-report-single" data-battle-workspace="${tabs.prefix}">
        <div class="md-sim-return-slot"></div>${tabs.html}${request ? reportLayoutEmpty : ''}</div>` };
  }

  function render(input, options = {}) {
    const portraits = Array.isArray(options.portraits) ? options.portraits : [];
    const findPortrait = portraitIndex(portraits);
    const glossary = normalizeGlossary(options.skillGlossary || input?.skillGlossary || input?.report?.skillGlossary || []);
    if (typeof input === 'string') return renderNative(input, findPortrait, [], true, glossary, Boolean(glossary.length));
    const report = input?.report || input;
    if (typeof report === 'string') return renderNative(report, findPortrait, [], true, glossary, Boolean(glossary.length));
    if (report?.simulation) return renderSimulation(report, portraits, {
      showTitle: options.showTitle !== false, round: options.round, caseId: options.caseId,
      directReplay: options.round != null || options.caseId != null, skillGlossary: options.skillGlossary || input?.skillGlossary,
    }).html;
    if (options.tabbed) return renderSheetReplay(input, { portraits, round: input?.round, externalTabs: false, skillGlossary: options.skillGlossary || input?.skillGlossary }).html;
    if (typeof report?.action_info === 'string') return renderNative(report.action_info, findPortrait, [], true, glossary, Boolean(glossary.length));
    if (report && (Array.isArray(report.rounds) || Array.isArray(report.variants) || input?.round)) {
      return renderLedger(report, input?.round, input?.axisOnly === true, portraits,
        { showTitle: options.showTitle !== false, replay: options.replay === true, sheet: options.sheet === true, setup: options.setup, glossary });
    }
    return '<p class="md-battle">没有可显示的战报。</p>';
  }

  function setRows(section, open) {
    const toggle = section.querySelector('[data-battle-rows]');
    if (!toggle) return;
    toggle.setAttribute('aria-expanded', String(open));
    toggle.textContent = `${open ? '收起' : '展开'}${toggle.dataset.battleRows}`;
    for (const row of section.querySelectorAll('[data-battle-secondary]')) row.hidden = !open;
  }

  // Match the original view behavior: full opens raw rows and calculation
  // panels, compact folds them while leaving individual disclosures usable.
  function setView(root, mode) {
    const full = mode === 'full';
    for (const section of root.querySelectorAll('[data-battle-section]')) {
      section.open = full || !section.hasAttribute('data-battle-full-only');
      setRows(section, full);
    }
    for (const detail of root.querySelectorAll('[data-battle-raw]')) detail.open = full;
    for (const button of root.querySelectorAll('[data-battle-view]')) {
      button.setAttribute('aria-pressed', String(button.dataset.battleView === mode));
    }
  }

  function axisPair(axis) {
    const units = [...axis.querySelectorAll('[data-battle-unit]')];
    return ['origin', 'target'].map(which => {
      const selected = axis.querySelector(`[data-battle-pick="${which}"]`).value;
      return units.find(unit => unit.dataset.battleUnit === selected);
    });
  }

  function revealAxisPair(axis, a, b, targetFirst = false) {
    const scroller = axis.querySelector('[data-battle-scroll]');
    if (!a || !b || !scroller.clientWidth) return false;
    const viewport = scroller.getBoundingClientRect();
    const origin = a.getBoundingClientRect();
    const target = b.getBoundingClientRect();
    const left = Math.min(origin.left, target.left);
    const right = Math.max(origin.right, target.right);
    const current = scroller.scrollLeft;
    const margin = 7;
    if (right - left + 2 * margin <= scroller.clientWidth) {
      if (left < viewport.left + margin || right > viewport.right - margin) {
        scroller.scrollTo({ left: current + (left + right - viewport.left - viewport.right) / 2, behavior: 'instant' });
      }
    } else {
      const card = targetFirst ? target : origin;
      if (card.left < viewport.left + margin) scroller.scrollLeft += card.left - viewport.left - margin;
      else if (card.right > viewport.right - margin) scroller.scrollLeft += card.right - viewport.right + margin;
    }
    return true;
  }

  const positionedAxes = new WeakSet();
  function centerAxes(root) {
    for (const axis of root.querySelectorAll('[data-battle-axis]')) {
      if (axis.dataset.coordMode === '2d') {
        const scroll = axis.querySelector('[data-battle-scroll]');
        if (scroll && !positionedAxes.has(axis)) {
          scroll.scrollLeft = 0;
          positionedAxes.add(axis);
        }
        continue;
      }
      if (!positionedAxes.has(axis) && revealAxisPair(axis, ...axisPair(axis))) positionedAxes.add(axis);
    }
  }

  function updateDistance(axis, reveal = false) {
    const [a, b] = axisPair(axis);
    if (!a || !b) return;
    const is2D = axis.dataset.coordMode === '2d';
    const count = b.dataset.unitCount;
    if (is2D) {
      const ax = Number(a.dataset.unitX), ay = Number(a.dataset.unitY);
      const bx = Number(b.dataset.unitX), by = Number(b.dataset.unitY);
      const { dx, dy, s, d } = gridDistance2D(ax, ay, bx, by);
      axis.querySelector('[data-battle-distance]').textContent =
        `${a.dataset.unitName}(${ax}, ${ay}) → ${b.dataset.unitName}(${bx}, ${by}) · ΔX=${dx}, ΔY=${dy} · S=${s} · 距离 D=${d}（${distanceName(d)}）${count ? ` · ${count}` : ''}`;
      for (const cell of axis.querySelectorAll('[data-battle-cell]')) {
        const cx = Number(cell.dataset.gridX), cy = Number(cell.dataset.gridY);
        cell.toggleAttribute('data-measure-origin', cx === ax && cy === ay);
        cell.toggleAttribute('data-measure-target', cx === bx && cy === by);
      }
    } else {
      const position = unit => Number(unit.closest('[data-battle-position]').dataset.battlePosition);
      const distance = Math.abs(position(a) - position(b));
      axis.querySelector('[data-battle-distance]').textContent = `${a.dataset.unitName} → ${b.dataset.unitName} · 距离 ${distance}（${distanceName(distance)}）${count ? ` · ${count}` : ''}`;
    }
    for (const unit of axis.querySelectorAll('[data-battle-unit]')) {
      unit.setAttribute('aria-pressed', String(unit === b));
      unit.querySelector('[data-battle-origin-marker]').hidden = unit !== a;
      unit.querySelector('[data-battle-target-marker]').hidden = unit !== b;
    }
    if (reveal) revealAxisPair(axis, a, b, true);
  }

  function updateCoverage(button, axis) {
    const active = button.getAttribute('aria-pressed') !== 'true';
    const intervals = active ? JSON.parse(button.dataset.battleRange) : [];
    for (const choice of axis.querySelectorAll('[data-battle-range]')) {
      choice.setAttribute('aria-pressed', String(active && choice === button));
    }
    for (const cell of axis.querySelectorAll('[data-battle-position]')) {
      const position = Number(cell.dataset.battlePosition);
      const covered = intervals.some(([low, high]) => position >= low && position <= high);
      if (covered) cell.dataset.rangeIndex = button.dataset.rangeIndex;
      else delete cell.dataset.rangeIndex;
    }
    axis.querySelector('[data-battle-coverage]').textContent = active ? `已突出「${button.dataset.rangeLabel}」覆盖的站位。` : rangePrompt;
  }

  function updateCoverage2D(button, axis) {
    const active = button.getAttribute('aria-pressed') !== 'true';
    const area = active ? JSON.parse(button.dataset.battleArea2d) : null;
    for (const choice of axis.querySelectorAll('[data-battle-area-2d]')) {
      choice.setAttribute('aria-pressed', String(active && choice === button));
    }
    let count = 0;
    for (const cell of axis.querySelectorAll('[data-battle-cell]')) {
      const x = Number(cell.dataset.gridX), y = Number(cell.dataset.gridY);
      const covered = Boolean(area && isCellInCoverage2D(x, y, area));
      if (covered) {
        cell.dataset.rangeIndex = button.dataset.rangeIndex;
        cell.toggleAttribute('data-area-center', x === area.cx && y === area.cy);
        count++;
      } else {
        delete cell.dataset.rangeIndex;
        cell.removeAttribute('data-area-center');
      }
    }
    const note = axis.querySelector('[data-battle-coverage]');
    if (note) {
      note.textContent = active
        ? `已高亮「${button.dataset.rangeLabel}」覆盖的 ${count} 个坐标格（中心 (${area.cx}, ${area.cy})，R=${area.radius}，${area.shapeDesc}）。`
        : rangePrompt2D;
    }
  }

  function selectSimulationCase(simulation, id) {
    const cases = [...simulation.querySelectorAll('.md-sim-case')];
    const active = cases.find(panel => panel.dataset.simPage === id);
    if (!active) return;
    if (active.hidden) {
      for (const panel of cases) panel.hidden = panel !== active;
      for (const timeline of simulation.querySelectorAll('[data-sim-timeline]')) timeline.hidden = timeline.dataset.simTimeline !== id;
      setView(active, simulation.dataset.battleMode || 'compact');
      simulation.querySelector('[data-sim-replay-scroll]').scrollTop = 0;
    }
    const picker = simulation.querySelector('[data-sim-case-picker]');
    if (picker) StudioControls.setValue(picker, id);
    centerAxes(simulation);
  }

  function selectSimulationRound(simulation, id) {
    const timeline = simulation.querySelector('[data-sim-timeline]:not([hidden])');
    const choices = [...(timeline?.querySelectorAll('[data-sim-round]') || [])];
    const choice = choices.find(button => button.dataset.simRound === id);
    if (!choice) return;
    const panel = simulation.querySelector('.md-sim-case:not([hidden])');
    if (choice.getAttribute('aria-pressed') !== 'true') {
      const turn = [...panel.querySelectorAll('[data-sim-round-template]')].find(template => template.dataset.simRoundTemplate === id);
      if (!turn) return;
      for (const button of choices) button.setAttribute('aria-pressed', String(choice === button));
      panel.querySelector('[data-sim-active-round]').replaceChildren(turn.content.cloneNode(true));
      setView(panel, simulation.dataset.battleMode || 'compact');
      const trend = panel.querySelector('[data-sim-resource-trend]');
      const chosenPoint = [...trend.querySelectorAll('[data-sim-chart-turn]')].find(point => point.dataset.simChartTurn === id);
      if (chosenPoint) {
        const band = trend.querySelector('[data-sim-current-band]');
        const bandX = Number(chosenPoint.dataset.simBandX);
        const bandW = Number(band?.dataset.simBandWidth || band?.getAttribute('width') || 0);
        band?.setAttribute('x', String(bandX));
        for (const cap of trend.querySelectorAll('[data-sim-band-cap]')) {
          cap.setAttribute('x1', String(bandX + 2));
          cap.setAttribute('x2', String(bandX + Math.max(4, bandW) - 2));
        }
      }
      for (const point of trend.querySelectorAll('[data-sim-chart-turn]')) point.setAttribute('aria-pressed', String(point === chosenPoint));
      for (const point of trend.querySelectorAll('[data-sim-chart-point]')) {
        const isCurrent = point.dataset.simChartPoint === id;
        point.toggleAttribute('data-active', isCurrent);
        point.setAttribute('r', isCurrent ? '3.6' : '2.4');
      }
      for (const ring of trend.querySelectorAll('[data-sim-chart-ring]')) ring.toggleAttribute('data-active', ring.dataset.simChartRing === id);
      const wsMeta = workspaceMeta.get(simulation);
      if (wsMeta?.onOpenCharacterCard) {
        for (const wrap of panel.querySelectorAll('.md-sim-actor-wrap[data-battle-actor-open]')) {
          wrap.setAttribute('role', 'button');
          wrap.tabIndex = 0;
          wrap.dataset.actorClickable = 'true';
        }
      }
      centerAxes(panel);
    }
    const bounds = timeline.getBoundingClientRect();
    const option = choice.getBoundingClientRect();
    if (option.left < bounds.left) timeline.scrollLeft += option.left - bounds.left;
    if (option.right > bounds.right) timeline.scrollLeft += option.right - bounds.right;
  }

  function selectResource(button) {
    const trend = button.closest('[data-sim-resource-trend]');
    const resource = button.dataset.simResource;
    trend.dataset.simResourceTrend = resource;
    for (const choice of trend.querySelectorAll('[data-sim-resource]')) choice.setAttribute('aria-pressed', String(choice === button));
    for (const curve of trend.querySelectorAll('[data-sim-chart-resource]')) curve.toggleAttribute('hidden', curve.dataset.simChartResource !== resource);
    trend.querySelector('[data-sim-resource-title]').innerHTML = `${resourceLabels[resource]}走势 <span>${resource}%</span>`;
    trend.querySelector('[data-sim-resource-chart]').setAttribute('aria-label', `从战前到终局的各角色 ${resource} 百分比折线图`);
  }

  function reportWorkspace(tabs) {
    return document.querySelector(`[data-battle-workspace="${tabs.dataset.battleTabs}"]`);
  }

  function reportTablist(workspace) {
    return document.querySelector(`[data-battle-tabs="${workspace.dataset.battleWorkspace}"]`);
  }

  function selectReportTab(tabs, button, focus = false, noHistory = false) {
    const workspace = reportWorkspace(tabs);
    if (!workspace) return;
    const changed = button.getAttribute('aria-selected') !== 'true';
    if (changed && !noHistory) rememberReport(workspace);
    for (const choice of tabs.querySelectorAll('[data-battle-tab]')) {
      choice.setAttribute('aria-selected', String(choice === button));
      choice.tabIndex = choice === button ? 0 : -1;
    }
    for (const panel of workspace.querySelectorAll('[data-battle-tab-panel]')) panel.hidden = panel.id !== button.getAttribute('aria-controls');
    if (changed) {
      const meta = workspaceMeta.get(workspace);
      const main = meta?.scrollHost || workspace.closest('.codex-sheet-main, .codex-focus-main, .cabinet-sheet-main');
      const scroll = main && (getComputedStyle(main).overflowY === 'auto' || getComputedStyle(main).overflowY === 'scroll' ? main : main.closest('.codex-sheet-body, .cabinet-sheet-body'));
      if (scroll) scroll.scrollTop = 0;
      const replay = workspace.querySelector('[data-sim-replay-scroll]');
      if (replay) replay.scrollTop = 0;
    }
    if (focus) button.focus({ preventScroll: true });
    centerAxes(workspace);
  }

  const replayHistories = new WeakMap();
  function rememberReport(workspace) {
    const tabs = reportTablist(workspace);
    const tab = tabs?.querySelector('[aria-selected="true"]');
    if (!tab || tab.hidden) return;
    function scroller() {
      const area = workspace.querySelector('[data-battle-tab-panel]:not([hidden])');
      return verticalScroller(area?.querySelector('[data-sim-replay-scroll]') || area || workspace);
    }
    if (!replayHistories.has(workspace)) {
      const headerSlot = workspace.closest('.codex-sheet, .codex-focus-frame, .cabinet-sheet')?.querySelector('[data-sheet-return-slot]');
      replayHistories.set(workspace, StudioControls.detailHistory({
        host: headerSlot || workspace.querySelector('.md-sim-return-slot'),
        scroller,
        restore({ tab, caseId, round }) {
          const target = [...tabs.querySelectorAll('[data-battle-tab]:not([hidden])')].find(choice => choice.dataset.battleTab === tab);
          if (!target) return;
          selectReportTab(tabs, target, false, true);
          if (caseId) selectSimulationCase(workspace, caseId);
          if (round) selectSimulationRound(workspace, round);
        },
      }));
    }
    const caseId = workspace.querySelector('.md-sim-case:not([hidden])')?.dataset.simPage;
    const round = workspace.querySelector('[data-sim-timeline]:not([hidden]) [aria-pressed="true"]')?.dataset.simRound;
    replayHistories.get(workspace).push({ tab: tab.dataset.battleTab, caseId, round }, tab.textContent.trim());
  }

  function verticalScroller(scroller) {
    while (scroller && !['auto', 'scroll'].includes(getComputedStyle(scroller).overflowY)) scroller = scroller.parentElement;
    return scroller || document.scrollingElement;
  }

  function keepReadingPosition(anchor, update) {
    const scroller = verticalScroller(anchor.parentElement);
    const before = anchor.getBoundingClientRect().top;
    update();
    const delta = anchor.getBoundingClientRect().top - before;
    if (delta) scroller.scrollTop += delta;
  }

  function setSimulationMode(simulation, mode) {
    const active = simulation.querySelector('.md-sim-case:not([hidden])');
    const scroller = verticalScroller(simulation.querySelector('[data-sim-replay-scroll]'));
    const viewportTop = Math.max(scroller.getBoundingClientRect().top,
      simulation.querySelector('[data-sim-replay-controls]').getBoundingClientRect().bottom);
    const sections = [...active.querySelectorAll('[data-battle-section]:not([data-battle-full-only]) > summary')];
    const anchor = sections.findLast(summary => summary.getBoundingClientRect().top <= viewportTop);
    simulation.dataset.battleMode = mode;
    if (anchor && scroller.scrollTop) keepReadingPosition(anchor, () => setView(simulation, mode));
    else setView(simulation, mode);
  }

  let mcTooltip;
  let tooltipAnchor;
  function showMCTooltip(anchor) {
    if (!anchor) return;
    if (!mcTooltip) {
      mcTooltip = document.createElement('span');
      mcTooltip.className = 'md-battle-mc-tooltip';
      mcTooltip.setAttribute('aria-hidden', 'true');
      mcTooltip.setAttribute('popover', 'manual');
      document.body.append(mcTooltip);
    }
    if (!mcTooltip.matches(':popover-open')) mcTooltip.showPopover();
    tooltipAnchor = anchor;
    mcTooltip.textContent = anchor.dataset.mcTooltip;
    const rect = anchor.getBoundingClientRect();
    const { width, height } = mcTooltip.getBoundingClientRect();
    mcTooltip.style.left = `${Math.max(6, Math.min(rect.left + rect.width / 2 - width / 2, innerWidth - width - 6))}px`;
    mcTooltip.style.top = `${rect.top > height + 8 ? rect.top - height - 6 : rect.bottom + 6}px`;
  }

  function hideMCTooltip() {
    if (!tooltipAnchor) return;
    mcTooltip.hidePopover();
    tooltipAnchor = null;
  }

  const reportTypeLabels = {benchmark:"强度对标", batch:"多局策略对照", single:"单局实战回放"};
  const reportType = item => item.badge?.label?.startsWith("强度对标") ? "benchmark" : item.reportType || "single";
  let catalogReportLabels = [];

  function catalogReportLabel(index) {
    return catalogReportLabels[index];
  }

  function catalogOptions(items) {
    // The cabinet keeps these indices when it sorts and filters the cards.
    catalogReportLabels = items.map(item => {
      const type = reportType(item);
      if (type === "benchmark") {
        item.winRates = {};
        item.winSummary = "逐对手指标见对照总览";
      }
      return reportTypeLabels[type];
    });
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const week = new Date(today);
    week.setDate(week.getDate() - 6);
    const estimate = item => Date.parse(item.reportTime || item.updatedAt || "");
    const dateGroup = item => {
      const stamp = estimate(item);
      if (!Number.isFinite(stamp)) return "unknown";
      if (stamp >= today) return "today";
      return stamp >= week ? "week" : "older";
    };
    const labels = { today: "今天", week: "近 7 天", older: "更早", unknown: "时间未记载" };
    const dateMatch = (item, value) => {
      const period = dateGroup(item);
      return !value || period === value || value === "week" && period === "today";
    };
    return {
      filters: [
        { key: "participants", label: "参战角色", control: "select", values: [["", "全部"], ...cabinetValueOptions(items, "participants")],
          matches: (item, value) => !value || item.participants?.includes(value) },
        { key: "period", label: "演练日期", control: "chips", values: [["", "全部"], ...Object.entries(labels).slice(0, 3)], matches: dateMatch },
        { key: "reportType", label: "战报类型", control: "chips", values: [["", "全部"], ...Object.entries(reportTypeLabels)],
          matches: (item, value) => !value || reportType(item) === value },
      ],
      group: item => labels[dateGroup(item)],
      sort: (first, second) => (estimate(second) || 0) - (estimate(first) || 0),
    };
  }

  function mountBattleSheet(ctx, input, options = {}) {
    const mainEl = ctx?.main || (ctx instanceof Element ? ctx : null);
    if (!mainEl) return null;
    const signal = options.signal || ctx?.signal;
    const scrollHost = options.scrollHost || ctx?.scrollHost || mainEl;
    const tabsHost = options.tabsHost || ctx?.tabsHost || null;
    const onOpenCharacterCard = options.onOpenCharacterCard || ctx?.onOpenCharacterCard || null;
    const customizeTrigger = options.customizeTrigger || ctx?.customizeTrigger || null;
    const replay = renderSheetReplay(input, {
      ...options,
      externalTabs: Boolean(tabsHost),
      onOpenCharacterCard,
      scrollHost,
      customizeTrigger,
    });
    if (tabsHost) tabsHost.innerHTML = replay.tablist || '';
    mainEl.innerHTML = replay.html || '';
    replay.bind?.(mainEl, signal, { scrollHost, onOpenCharacterCard, customizeTrigger });
    centerAxes(mainEl);
    return replay;
  }

  window.MingdingBattle = Object.freeze({
    render,
    renderSheetReplay,
    mountBattleSheet,
    catalogOptions,
    catalogReportLabel,
    centerAxes,
    mcBadge,
    customizeButton,
    detectCoordMode,
    gridDistance2D,
    isCellInCoverage2D,
    parseAxisUnits,
    parseAxisUnits2D,
    formatProtocolBadge,
  });
  document.addEventListener('load', event => {
    const img = event.target;
    if (img.matches?.('[data-battle-portrait] img')) {
      img.dataset.crop = img.naturalHeight > img.naturalWidth ? 'top' : 'center';
    }
  }, true);
  document.addEventListener('error', event => {
    const img = event.target;
    if (!img.matches?.('[data-battle-portrait] img')) return;
    const fallback = img.dataset.portraitFallback;
    if (fallback) {
      delete img.dataset.portraitFallback;
      img.src = fallback;
    } else {
      img.remove();
    }
  }, true);
  document.addEventListener('pointerover', event => {
    if (event.pointerType !== 'touch') showMCTooltip(event.target.closest?.('[data-mc-tooltip]'));
  });
  document.addEventListener('pointerout', event => {
    if (tooltipAnchor?.contains(event.target) && !tooltipAnchor.contains(event.relatedTarget)
      && !tooltipAnchor.contains(document.activeElement)) hideMCTooltip();
  });
  document.addEventListener('focusin', event => {
    const anchor = event.target.closest?.('[data-mc-tooltip]') || event.target.closest?.('[data-battle-unit]')?.querySelector('[data-mc-tooltip]');
    if (anchor) showMCTooltip(anchor);
    else hideMCTooltip();
  });
  document.addEventListener('focusout', hideMCTooltip);
  document.addEventListener('scroll', hideMCTooltip, true);
  window.addEventListener('resize', hideMCTooltip);
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && tooltipAnchor) {
      hideMCTooltip();
      return;
    }
    const tab = event.target.closest?.('[data-battle-tab]');
    if (!tab || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const tabs = tab.closest('[data-battle-tabs]');
    const choices = [...tabs.querySelectorAll('[data-battle-tab]:not([hidden])')];
    const step = ['ArrowLeft', 'ArrowUp'].includes(event.key) ? -1 : 1;
    let index = (choices.indexOf(tab) + step + choices.length) % choices.length;
    if (event.key === 'Home') index = 0;
    if (event.key === 'End') index = choices.length - 1;
    selectReportTab(tabs, choices[index], true);
  });
  document.addEventListener('click', event => {
    const button = event.target.closest?.('button');
    if (!button) return;
    if (button.hasAttribute("data-mirror-form")) {
      const view = button.closest(".bench-checkup");
      const selected = button.dataset.mirrorForm;
      view.querySelectorAll("[data-mirror-form]").forEach(other => other.setAttribute("aria-pressed", String(other === button)));
      view.querySelectorAll("[data-mirror-column]").forEach(cell =>
        cell.toggleAttribute("data-current", cell.dataset.mirrorColumn === selected));
      view.querySelectorAll("[data-mirror-audit]").forEach(panel =>
        panel.toggleAttribute("data-current", panel.dataset.mirrorAudit === selected));
      return;
    }
    if (button.hasAttribute('data-battle-tab')) {
      selectReportTab(button.closest('[data-battle-tabs]'), button);
      return;
    }
    const simulation = button.closest('[data-battle-simulation]');
    if (simulation && button.hasAttribute('data-sim-open-replay')) {
      const tabs = reportTablist(simulation);
      const tab = tabs?.querySelector('[data-battle-tab="replay"]:not([hidden])');
      if (!tab) return;
      rememberReport(simulation);
      selectSimulationCase(simulation, button.dataset.simOpenReplay);
      selectReportTab(tabs, tab, true, true);
      if (button.dataset.simOpenRound) selectSimulationRound(simulation, button.dataset.simOpenRound);
      return;
    }
    if (simulation && (button.hasAttribute('data-sim-round') || button.hasAttribute('data-sim-chart-turn'))) {
      selectSimulationRound(simulation, button.dataset.simRound ?? button.dataset.simChartTurn);
      return;
    }
    if (simulation && button.hasAttribute('data-sim-resource')) {
      selectResource(button);
      return;
    }
    if (button.hasAttribute('data-sim-skill')) {
      const skillHost = simulation || button.closest('[data-battle-report]');
      if (skillHost) {
        openObservationSkill(skillHost, button);
        return;
      }
    }
    if (simulation && button.hasAttribute('data-battle-view')) {
      if (button.getAttribute('aria-pressed') !== 'true') setSimulationMode(simulation, button.dataset.battleView);
      return;
    }
    if (simulation && button.hasAttribute('data-sim-legend')) {
      const enabled = button.getAttribute('aria-pressed') !== 'true';
      button.setAttribute('aria-pressed', String(enabled));
      for (const series of button.closest('figure').querySelectorAll(`[data-sim-series="${button.dataset.simLegend}"]`)) {
        series.toggleAttribute('hidden', !enabled);
      }
    }
    const report = button.closest('[data-battle-report]');
    if (!report) return;
    if (button.hasAttribute('data-battle-view')) {
      const mode = button.dataset.battleView;
      keepReadingPosition(button, () => setView(report, mode));
    }
    if (button.hasAttribute('data-battle-rows')) {
      keepReadingPosition(button, () => setRows(button.closest('[data-battle-section]'), button.getAttribute('aria-expanded') !== 'true'));
    }
    const axis = button.closest('[data-battle-axis]');
    if (!axis) return;
    if (button.hasAttribute('data-battle-range')) keepReadingPosition(button, () => updateCoverage(button, axis));
    if (button.hasAttribute('data-battle-area-2d')) keepReadingPosition(button, () => updateCoverage2D(button, axis));
    if (button.hasAttribute('data-battle-unit')) {
      const clickedId = button.dataset.battleUnit;
      const originPicker = axis.querySelector('[data-battle-pick="origin"]');
      const targetPicker = axis.querySelector('[data-battle-pick="target"]');
      if (axis.dataset.coordMode === '2d' && originPicker && targetPicker) {
        if (clickedId === targetPicker.value && clickedId !== originPicker.value) {
          // 再次点击当前目标则将其切为测距起点，方便连续两步点选任意两点测距
          const prevOrigin = originPicker.value;
          StudioControls.setValue(originPicker, clickedId);
          StudioControls.setValue(targetPicker, prevOrigin);
        } else {
          StudioControls.setValue(targetPicker, clickedId);
        }
      } else {
        StudioControls.setValue(targetPicker, clickedId);
      }
      updateDistance(axis, true);
    }
  });
  document.addEventListener('change', event => {
    const picker = event.target.closest?.('[data-sim-case-picker]');
    if (picker) {
      const simulation = picker.closest('[data-battle-simulation]');
      selectSimulationCase(simulation, picker.value);
    }
    const round = event.target.closest?.('[data-ledger-round]');
    if (round) {
      const replay = round.closest('[data-ledger-replay]');
      const turn = replay.querySelectorAll('[data-ledger-turn]')[Number(round.value)];
      if (turn) {
        replay.querySelector('[data-ledger-active]').replaceChildren(turn.content.cloneNode(true));
        const root = replay.closest('[data-battle-report]');
        const mode = root.querySelector('[data-battle-view][aria-pressed="true"]')?.dataset.battleView;
        if (mode) setView(root, mode);
        centerAxes(root);
      }
    }
    const selector = event.target.closest?.('[data-battle-pick]');
    if (selector) updateDistance(selector.closest('[data-battle-axis]'), selector.dataset.battlePick === 'target');
  });
})();
