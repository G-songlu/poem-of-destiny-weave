(() => {
  "use strict";

  const stateLabels = { default: "默认排版", arranged: "已采用整理版", stale: "来源已更新，正在显示默认排版" };
  const kinds = { trigger: "触发条件", branch: "剧情分支", story: "剧情", signal: "信号写入细节" };

  function add(parent, tag, text, className) {
    const node = parent.ownerDocument.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    parent.append(node);
    return node;
  }

  function button(parent, label) {
    const node = add(parent, "button", label);
    node.type = "button";
    return node;
  }

  function sourceLine(part) {
    return `原文第 ${part.lineStart}${part.lineEnd === part.lineStart ? "" : `–${part.lineEnd}`} 行`;
  }

  function partBody(parent, part) {
    const block = add(parent, "div", null, "reading-arrangement-part");
    block.dataset.sourceLines = `${part.lineStart}:${part.lineEnd}`;
    if (part.annotation) add(block, "small", "助手注释", "reading-arrangement-line");
    if (part.label && part.kind !== "heading") add(block, "strong", part.label);
    if (part.conditional && !kinds[part.kind]) add(block, "small", "依酒馆条件显示", "source-reading-condition");
    for (const text of part.paragraphs || [part.text]) add(block, "p", text, "reading-arrangement-copy");
    add(block, "small", sourceLine(part), "reading-arrangement-line");
  }

  function renderParts(root, parts, heading) {
    let previousKind, target = root;
    for (const part of parts) {
      if (part.kind === "title") {
        if (heading) {
          heading.dataset.sourceLines = `${part.lineStart}:${part.lineEnd}`;
          heading.title = sourceLine(part);
        }
        continue;
      }
      if (part.kind !== previousKind) {
        target = root;
        if (part.kind === "signal") {
          target = add(root, "details", null, "event-signal-details reading-arrangement-signals");
          add(target, "summary", kinds.signal);
        } else if (kinds[part.kind]) {
          target = add(root, "div", null, "reading-arrangement-category");
          add(target, "div", kinds[part.kind], "reading-arrangement-type");
        }
      }
      partBody(target, part);
      previousKind = part.kind;
    }
  }

  function renderSourceNotes(parent, notes) {
    if (!notes?.length) return;
    const details = add(parent, "details", null, "reading-arrangement-notes");
    add(details, "summary", `控制、动态和缺损处的来源（${notes.length}）`);
    const list = add(details, "ul");
    for (const note of notes) {
      const item = add(list, "li");
      add(item, "span", `${sourceLine(note)} · ${note.label}`);
      if (note.annotation) add(item, "p", `助手注释 · ${note.annotation}`);
    }
  }

  function eventMarkup(arrangement) {
    const root = document.createElement("div");
    arrangement.sections.forEach((section, index) => {
      const card = add(root, "section", null, "cabinet-sheet-section event-reading-card");
      card.id = `event-reading-${index}`;
      card.dataset.sheetSection = section.heading;
      card.dataset.arrangementDepth = String(section.depth);
      const heading = add(card, `h${Math.min(6, section.depth + 3)}`, section.heading, "reading-arrangement-event-heading");
      renderParts(card, section.parts, heading);
    });
    renderSourceNotes(root, arrangement.sourceNotes);
    return root.innerHTML;
  }

  function mount(root, entry, { mode, onChanged } = {}) {
    const arrangement = entry?.readingArrangement;
    if (mode !== "reading" || !arrangement?.refId || !stateLabels[arrangement.state]) return;
    const controls = root.ownerDocument.createElement("div");
    controls.className = "reading-arrangement";
    controls.dataset.readingArrangement = arrangement.state;
    root.before(controls);
    const actions = add(controls, "div", null, "reading-arrangement-actions");
    const isEvent = arrangement.kind === "event";
    const task = isEvent ? "整理事件脉络" : "整理阅读版";
    const instruction = arrangement.playerInstruction ||
      `请为「${entry.title || entry.name || "当前条目"}」${task}。原件位置：${arrangement.refId}，版本指纹：${arrangement.contentSHA256}。请按原文分段排版并保存本次整理。`;
    actions.insertAdjacentHTML("beforeend", StudioPrompt.button(isEvent ? "让助手整理事件脉络" : "让助手整理阅读版", instruction));
    const delegate = actions.querySelector("button");
    const refresh = button(actions, isEvent ? "查看最新事件脉络" : "查看最新阅读版");
    refresh.hidden = true;
    refresh.addEventListener("click", () => onChanged?.());
    const status = add(controls, "p", stateLabels[arrangement.state], "reading-arrangement-status");
    status.setAttribute("role", "status");
    delegate.addEventListener("click", () => { refresh.hidden = false; });
    if (arrangement.state !== "default") {
      const reset = button(actions, "恢复默认排版");
      reset.addEventListener("click", async () => {
        reset.disabled = true;
        try {
          await request("reading-arrangement", { body: { action: "reset", refId: arrangement.refId,
            contentSHA256: arrangement.contentSHA256 } });
          status.textContent = "已恢复默认排版。";
          onChanged?.();
        } catch (error) {
          status.textContent = error.message || "恢复默认排版失败，可以刷新后重试。";
          refresh.hidden = false;
          reset.disabled = false;
        }
      });
    }
    if (arrangement.kind === "character" || arrangement.kind === "lore") renderSourceNotes(root, arrangement.sourceNotes);
  }

  window.MingdingReadingArrangement = Object.freeze({ mount, renderParts, eventMarkup });
})();
