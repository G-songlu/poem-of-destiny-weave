(() => {
  "use strict";

  const gapLine = /^([ \t]*)<truncated [1-9][0-9]* bytes>(?=[ \t]*\r?$)/gm;
  const inlineTags = { strong: "strong", em: "em", del: "s" };
  const blockTags = { paragraph: "p", blockquote: "blockquote" };
  const cjkLetter = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/u;
  const openingQuote = /[“‘「『《〈]/u;
  const closingQuote = /[”’」』》〉]/u;
  const pairedStars = /(?<![\\*])\*\*(?![\s*])([^*\\\x60\r\n]+?)(?<!\s)\*\*(?!\*)/gu;

  function element(parent, name) {
    const child = parent.ownerDocument.createElement(name);
    parent.append(child);
    return child;
  }

  function markArchiveGaps(text, sourceIncomplete) {
    if (sourceIncomplete !== true) return { text, marker: "" };
    let marker = "\uE000studio-gap\uE001";
    while (text.includes(marker)) marker += "\uE001";
    return { text: text.replace(gapLine, (_, indent) => indent + marker), marker };
  }

  function appendText(parent, value, marker) {
    if (!value) return;
    if (!marker || !value.includes(marker)) {
      parent.append(value);
      return;
    }
    const parts = value.split(marker);
    parent.append(parts[0]);
    for (const part of parts.slice(1)) {
      const note = element(parent, "span");
      note.className = "source-reader-gap";
      note.textContent = "原聊天记录在此处缺失。";
      parent.append(part);
    }
  }

  function appendOrdinaryText(parent, value, marker, previous) {
    let copied = 0;
    for (const match of value.matchAll(pairedStars)) {
      const [wrapped, phrase] = match;
      const start = match.index;
      const end = start + wrapped.length;
      if (start === 0 && previous?.type === "escape") continue;
      // CommonMark 的标点边界会跳过 CJK 引号紧贴正文的成对加粗。
      const tightOpening = cjkLetter.test(value[start - 1] || "") && openingQuote.test(phrase[0]);
      const tightClosing = cjkLetter.test(value[end] || "") && closingQuote.test(phrase.at(-1));
      if (!cjkLetter.test(phrase) || (!tightOpening && !tightClosing)) continue;
      appendText(parent, value.slice(copied, start), marker);
      appendText(element(parent, "strong"), phrase, marker);
      copied = end;
    }
    appendText(parent, value.slice(copied), marker);
  }

  function compactPower(token, previous, next) {
    return token.raw === "**" + token.text + "**" && /^[A-Za-z0-9_$]+(?:\.[A-Za-z0-9_$]+)*$/.test(token.text)
      && previous?.type === "text" && /[A-Za-z0-9_$)\]]$/.test(previous.raw)
      && next?.type === "text" && /^[A-Za-z0-9_$(\[]/.test(next.raw);
  }

  function appendTokens(parent, tokens, marker) {
    for (const [index, token] of tokens.entries()) {
      const previous = tokens[index - 1];
      if (token.type === "strong" && compactPower(token, previous, tokens[index + 1])) {
        appendText(parent, token.raw, marker);
        continue;
      }
      if (Object.hasOwn(inlineTags, token.type) || Object.hasOwn(blockTags, token.type)) {
        const block = element(parent, inlineTags[token.type] || blockTags[token.type]);
        appendTokens(block, token.tokens, marker);
        continue;
      }
      switch (token.type) {
        case "space":
        case "def":
          break;
        case "heading": {
          const heading = element(parent, "h" + Math.min(6, token.depth + 1));
          appendTokens(heading, token.tokens, marker);
          break;
        }
        case "list": {
          const list = element(parent, token.ordered ? "ol" : "ul");
          if (token.ordered && Number.isSafeInteger(token.start)) list.start = token.start;
          for (const entry of token.items) {
            const item = element(list, "li");
            if (entry.task) item.append(entry.checked ? "[x] " : "[ ] ");
            appendTokens(item, entry.tokens, marker);
          }
          break;
        }
        case "code":
          appendText(element(element(parent, "pre"), "code"), token.text, marker);
          break;
        case "codespan":
          appendText(element(parent, "code"), token.text, marker);
          break;
        case "hr":
          element(parent, "hr");
          break;
        case "br":
          element(parent, "br");
          break;
        case "link":
          appendTokens(parent, token.tokens, marker);
          if (token.href !== token.text) appendText(parent, "（" + token.href + "）", marker);
          break;
        case "escape":
          appendText(parent, token.text, marker);
          break;
        case "text":
          if (token.tokens) appendTokens(parent, token.tokens, marker);
          else appendOrdinaryText(parent, token.raw, marker, previous);
          break;
        default:
          appendText(parent, token.raw, marker);
      }
    }
  }

  function render(container, source, { bodyFormat, sourceIncomplete } = {}) {
    const original = typeof source === "string" ? source : "";
    const { text, marker } = markArchiveGaps(original, bodyFormat === "markdown" && sourceIncomplete === true);
    let content = container.ownerDocument.createDocumentFragment();
    let format = "text";
    if (bodyFormat === "markdown" && typeof window.marked?.lexer === "function") {
      try {
        appendTokens(content, window.marked.lexer(text), marker);
        format = "markdown";
      } catch {
        content = container.ownerDocument.createDocumentFragment();
      }
    }
    if (format === "text") appendText(content, text, marker);
    container.classList.add("source-reader");
    container.dataset.readerFormat = format;
    container.replaceChildren(content);
  }

  function isWorldbookReference(ref) {
    return typeof ref === "string" && /^[a-z_]+:(?:uid:|file:)/u.test(ref);
  }

  function normalizeReadingView(value, ref) {
    // An older server or tool card may contain only the original worldbook source.
    if (!Array.isArray(value?.sections) && isWorldbookReference(ref)) {
      return { title: "", sections: [], partial: true };
    }
    if (!Array.isArray(value?.sections)) return null;
    const sections = value.sections.filter(section => typeof section?.text === "string"
      && (section.text.trim() || (typeof section.heading === "string" && section.heading.trim())));
    return {
      title: typeof value.title === "string" ? value.title.trim() : "",
      sections: sections.some(section => section.text.trim()) ? sections : [],
      partial: value.partial === true || sections.length < value.sections.length,
      arranged: value.arranged === true,
    };
  }

  function readingNote({ sections, partial, arranged }) {
    if (!sections.length) return "这条资料暂没有可单独显示的正文。";
    return partial && !arranged ? "阅读版仅显示能单独确认的正文。" : "";
  }

  function sectionDepth(section) {
    return Number.isInteger(section.depth) ? Math.min(4, Math.max(0, section.depth)) : 0;
  }

  const DEFAULT_TOC_SELECTOR = "h2, h3, h4, .reading-heading, [data-reading-heading]";
  const activeFloatingTocs = new WeakMap();

  function getMastheadOffset(doc) {
    const view = doc?.defaultView;
    let height = 0;
    if (view?.getComputedStyle) {
      const raw = view.getComputedStyle(doc.documentElement).getPropertyValue("--studio-masthead-height").trim();
      const parsed = Number.parseFloat(raw);
      if (Number.isFinite(parsed) && parsed > 0) height = parsed;
    }
    if (!height) {
      const masthead = doc?.querySelector?.(".masthead");
      if (masthead) height = masthead.offsetHeight || masthead.getBoundingClientRect().height || 0;
    }
    return height + 20;
  }

  function inferHeadingDepth(node) {
    const rawDepth = node?.dataset?.depth ?? node?.parentElement?.dataset?.depth;
    if (rawDepth != null && rawDepth !== "") {
      const parsed = Number.parseInt(rawDepth, 10);
      if (Number.isInteger(parsed)) return Math.min(4, Math.max(0, parsed));
    }
    const match = /^H([2-6])$/i.exec(node?.tagName || "");
    if (match) return Math.min(4, Math.max(0, Number.parseInt(match[1], 10) - 2));
    return 0;
  }

  function isElementHidden(node, view, rootConnected) {
    if (!node) return true;
    if (node.hidden || node.closest?.("[hidden]")) return true;
    if (rootConnected && view?.getComputedStyle) {
      const style = view.getComputedStyle(node);
      if (style.display === "none" || style.visibility === "hidden") return true;
    }
    return false;
  }

  const UPDATED_BADGE_SELECTOR = "[data-codex-changed-badge], .codex-changed-pill, .codex-changed-star, .codex-updated-badge";
  const TRAILING_UPDATED_TEXT_RE = /(?:\s*[✦✧★*]\s*(?:刚更新|已更新|新)\s*|\s+刚更新\s*)+$/gu;
  const UPDATED_TEXT_HINT_RE = /(?:[✦✧★*]\s*(?:刚更新|已更新|新)|\s+刚更新)\s*$/u;

  function stripUpdatedBadgeText(text) {
    return String(text ?? "").replace(TRAILING_UPDATED_TEXT_RE, "").trim();
  }

  function isHeadingUpdated(node, rawLabel = "") {
    if (UPDATED_TEXT_HINT_RE.test(String(rawLabel || ""))) return true;
    if (!node || node.nodeType !== 1) return false;
    if (
      node.dataset?.recentlyChanged === "true"
      || node.dataset?.codexChanged === "true"
      || node.classList?.contains?.("codex-heading-recently-changed")
      || node.classList?.contains?.("codex-recently-changed")
    ) {
      return true;
    }
    if (node.querySelector?.(UPDATED_BADGE_SELECTOR)) return true;
    const section = node.closest?.(".source-reading-section, .manuscript-chapter, section, article");
    if (
      section
      && (
        section.dataset?.recentlyChanged === "true"
        || section.dataset?.codexChanged === "true"
        || section.classList?.contains?.("codex-section-recently-changed")
        || section.classList?.contains?.("codex-recently-changed")
      )
    ) {
      return true;
    }
    return false;
  }

  function headingPlainText(node) {
    if (!node) return "";
    if (!node.querySelector?.(UPDATED_BADGE_SELECTOR) || typeof node.cloneNode !== "function") {
      return stripUpdatedBadgeText(node.textContent || "");
    }
    const clone = node.cloneNode(true);
    for (const badge of clone.querySelectorAll(UPDATED_BADGE_SELECTOR)) badge.remove();
    return stripUpdatedBadgeText(clone.textContent || "");
  }

  function collectFloatingHeadings(contentRoot, explicitHeadings, headingSelector) {
    const view = contentRoot.ownerDocument?.defaultView;
    const rootConnected = contentRoot.isConnected;
    const rawItems = [];
    if (Array.isArray(explicitHeadings) && explicitHeadings.length) {
      for (const entry of explicitHeadings) {
        const node = entry?.node;
        if (!node || node.nodeType !== 1) continue;
        if (rootConnected ? !node.isConnected : !contentRoot.contains(node)) continue;
        const rawEntryLabel = entry.label != null ? String(entry.label).trim() : "";
        const nodeRawText = String(node.textContent || "").trim();
        const cleanNodeText = headingPlainText(node);
        const label = (rawEntryLabel && rawEntryLabel !== nodeRawText)
          ? (stripUpdatedBadgeText(rawEntryLabel) || cleanNodeText)
          : (cleanNodeText || stripUpdatedBadgeText(rawEntryLabel));
        if (!label) continue;
        const depth = Number.isInteger(entry.depth)
          ? Math.min(4, Math.max(0, entry.depth))
          : inferHeadingDepth(node);
        const isUpdated = Boolean(entry.isUpdated || entry.updated || isHeadingUpdated(node, rawEntryLabel));
        rawItems.push({ node, label, depth, isUpdated });
      }
    } else {
      const selector = headingSelector || DEFAULT_TOC_SELECTOR;
      for (const node of contentRoot.querySelectorAll(selector)) {
        if (node.closest("dialog, .reading-index-drawer")) continue;
        if (isElementHidden(node, view, rootConnected)) continue;
        const label = headingPlainText(node);
        if (!label) continue;
        rawItems.push({ node, label, depth: inferHeadingDepth(node), isUpdated: isHeadingUpdated(node) });
      }
    }
    if (!rawItems.length) return [];
    const minDepth = Math.min(...rawItems.map(item => item.depth));
    if (minDepth > 0) {
      for (const item of rawItems) item.depth = Math.max(0, item.depth - minDepth);
    }
    return rawItems;
  }

  function floatingMenuIcon() {
    if (typeof window.StudioIcons?.icon === "function") {
      return window.StudioIcons.icon("menu", 14);
    }
    return '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true" focusable="false"><path d="M4 6h16M4 12h16M4 18h16"/></svg>';
  }

  function isElementScrollHost(host, doc) {
    return Boolean(host && host.nodeType === 1 && host !== doc?.documentElement && host !== doc?.body);
  }

  function resolveScrollHost(rawHost, doc) {
    if (!rawHost) return null;
    if (isElementScrollHost(rawHost, doc)) return rawHost;
    return null;
  }

  function applyChangedSections(container, lastChangeSummary) {
    if (!container || container.nodeType !== 1) return [];
    const list = Array.isArray(lastChangeSummary?.changedSections)
      ? lastChangeSummary.changedSections
      : Array.isArray(lastChangeSummary) ? lastChangeSummary : [];
    const normalized = new Set(
      list.map(item => headingName(String(item || "")).toLocaleLowerCase("zh-CN")).filter(Boolean),
    );
    if (!normalized.size) return [];
    const matched = [];
    const candidates = container.querySelectorAll(".source-reading-section, .manuscript-chapter, section");
    for (const block of candidates) {
      const heading = block.querySelector(":scope > :is(h2, h3, h4, h5, h6, .reading-heading, [data-reading-heading])");
      if (!heading) continue;
      const key = headingName(headingPlainText(heading)).toLocaleLowerCase("zh-CN");
      if (!key || !normalized.has(key)) continue;
      // 废除大段正文左侧粗金竖线重框，改为在章节标题旁挂载轻量「刚更新」星标徽章
      block.classList.remove("codex-recently-changed");
      block.classList.add("codex-section-recently-changed");
      block.dataset.recentlyChanged = "true";
      heading.classList.add("codex-heading-recently-changed");
      heading.dataset.recentlyChanged = "true";
      if (!heading.querySelector("[data-codex-changed-badge]")) {
        const pill = classed(heading, "span", "codex-changed-pill");
        pill.dataset.codexChangedBadge = "true";
        const star = element(pill, "span");
        star.setAttribute("aria-hidden", "true");
        star.textContent = "✦";
        pill.append("刚更新");
      }
      matched.push(block);
    }
    return matched;
  }

  function attachFloatingToc(contentRoot, headings, options = {}) {
    const noop = { destroy() {}, refresh() {} };
    if (!contentRoot || contentRoot.nodeType !== 1) return noop;
    const doc = contentRoot.ownerDocument;
    const body = doc?.body;
    const view = doc?.defaultView;
    if (!doc || !body || !view) return noop;

    const signal = options?.signal;
    if (signal?.aborted) return noop;

    const previous = activeFloatingTocs.get(doc);
    if (previous) previous.destroy();

    const hostDialog = contentRoot.closest?.("dialog") || null;
    const mountTarget = (options?.mountTarget && options.mountTarget.nodeType === 1)
      ? options.mountTarget
      : (hostDialog || body);

    // 兜底清除可能残留的孤儿悬浮目录节点
    for (const stale of body.querySelectorAll(":scope > [data-reading-index-toggle], :scope > [data-reading-index-drawer]")) {
      if (stale instanceof HTMLDialogElement && stale.open) stale.close();
      stale.remove();
    }
    if (mountTarget !== body) {
      for (const stale of mountTarget.querySelectorAll(":scope > [data-reading-index-toggle]")) {
        stale.remove();
      }
    }

    const explicitHeadings = Array.isArray(headings) && headings.length ? headings : null;
    const drawerTitle = typeof options?.title === "string" && options.title.trim() ? options.title.trim() : "章节目录";
    const buttonLabel = typeof options?.buttonLabel === "string" && options.buttonLabel.trim() ? options.buttonLabel.trim() : "目录";
    const headingSelector = typeof options?.headingSelector === "string" && options.headingSelector.trim()
      ? options.headingSelector.trim() : DEFAULT_TOC_SELECTOR;
    const scrollHost = resolveScrollHost(options?.scrollHost, doc);
    const isFocusMode = () => Boolean(
      options?.focusMode === true
      || doc.documentElement?.dataset?.studioMode === "focus"
      || contentRoot.closest?.("[data-codex-focus], .codex-focus-frame"),
    );

    let destroyed = false;
    let everConnected = contentRoot.isConnected;
    let ancestorsObserved = false;
    let items = [];
    let drawer = null;
    let toggle = null;
    let listEl = null;
    let tabs = [];
    let active = -1;
    let scheduled = 0;
    let connectCheckRaf = 0;
    let focusCleanups = [];
    let trackingBound = false;
    let hostResizeObserver = null;
    let backToTopObserver = null;
    let positionRaf = 0;

    function getVisibleHostBounds() {
      const vw = view.innerWidth || doc.documentElement?.clientWidth || 0;
      const vh = view.innerHeight || doc.documentElement?.clientHeight || 0;
      if (scrollHost && scrollHost.isConnected) {
        const rect = scrollHost.getBoundingClientRect();
        if (rect && rect.width > 0 && rect.height > 0) {
          const scrollbarW = Math.max(0, (scrollHost.offsetWidth || 0) - (scrollHost.clientWidth || 0));
          return {
            vw: vw || rect.right,
            vh: vh || rect.bottom,
            left: Math.max(0, rect.left),
            right: Math.min(vw > 0 ? vw : rect.right, rect.right - scrollbarW),
            bottom: Math.min(vh > 0 ? vh : rect.bottom, rect.bottom),
            bounded: true,
          };
        }
      }
      return { vw, vh, left: 0, right: vw, bottom: vh, bounded: false };
    }

    function findBackToTop() {
      return mountTarget.querySelector?.("[data-back-to-top]") || doc.querySelector?.("[data-back-to-top]") || null;
    }

    function applyFloatVar(el, name, value) {
      if (el && typeof el.style?.setProperty === "function") {
        el.style.setProperty(name, value);
      }
    }

    function clearFloatVar(el, name) {
      if (el && typeof el.style?.removeProperty === "function") {
        el.style.removeProperty(name);
      }
    }

    function syncFloatingPosition() {
      if (!toggle || toggle.hidden || !toggle.isConnected) return;
      const bounds = getVisibleHostBounds();
      if (bounds.vw <= 0 || bounds.vh <= 0) return;

      const compact = bounds.vw <= 640 || isFocusMode();
      const pad = compact ? 14 : 18;
      const baseMinW = compact ? 84 : 96;
      const pillH = compact ? 38 : 42;
      const availW = Math.max(76, Math.floor((bounds.right - bounds.left) - pad * 2));
      const applyUnifiedPillBox = el => {
        if (!el?.style) return;
        el.style.boxSizing = "border-box";
        el.style.blockSize = `${pillH}px`;
        el.style.minBlockSize = `${pillH}px`;
        el.style.height = `${pillH}px`;
        el.style.paddingBlock = "0";
        el.style.lineHeight = "1.25";
        el.style.overflow = "visible";
        el.style.borderRadius = "999px";
      };

      applyUnifiedPillBox(toggle);
      toggle.style.maxInlineSize = `${availW}px`;

      const backBtn = findBackToTop();
      if (backBtn) applyUnifiedPillBox(backBtn);
      const backVisible = Boolean(backBtn && backBtn.dataset?.visible === "true" && !backBtn.hidden);
      toggle.dataset.hasBackToTop = String(backVisible);

      let stackOffset = 0;
      if (backVisible) {
        const backRect = backBtn.getBoundingClientRect?.();
        const backH = backRect && backRect.height > 0 ? Math.ceil(backRect.height) : pillH;
        stackOffset = Math.max(pillH, backH) + 10;
      }

      // 统一右边界与底边界基准（已扣除独立滚动容器 scrollbarW，保证 ≡ 目录 与 ↑ 回顶 0px 对齐且底部零裁切）
      const safeBottomLimit = Math.min(bounds.bottom, bounds.vh);
      const targetRight = Math.max(bounds.left + pad, bounds.right - pad);
      const baseTargetBottom = Math.max(pad, safeBottomLimit - pad);
      const targetBottom = Math.max(pad, baseTargetBottom - stackOffset);

      let rightPx = Math.max(pad, Math.round(bounds.vw - targetRight));
      const baseBottomPx = Math.max(pad, Math.ceil(bounds.vh - baseTargetBottom));
      let bottomPx = Math.max(pad, Math.ceil(bounds.vh - targetBottom));

      const minWidthPx = Math.min(availW, baseMinW);
      toggle.style.minInlineSize = `${minWidthPx}px`;
      toggle.style.left = "auto";
      toggle.style.top = "auto";
      toggle.style.insetInlineEnd = `${rightPx}px`;
      toggle.style.insetBlockEnd = `${bottomPx}px`;
      toggle.style.transform = "none";

      // 实测 rect 校准：消除宽小窗/窄聚焦容器包含块偏差与底部 2–3px 裁切
      const btnRect = toggle.getBoundingClientRect?.();
      if (btnRect && btnRect.width > 0 && btnRect.height > 0) {
        const diffRight = btnRect.right - targetRight;
        if (Math.abs(diffRight) > 1) {
          rightPx = Math.max(pad, Math.round(rightPx + diffRight));
          toggle.style.insetInlineEnd = `${rightPx}px`;
        }
        const diffBottom = btnRect.bottom - targetBottom;
        if (Math.abs(diffBottom) > 0.5) {
          bottomPx = Math.max(pad, Math.ceil(bottomPx + diffBottom));
          toggle.style.insetBlockEnd = `${bottomPx}px`;
        }
        const checked = toggle.getBoundingClientRect();
        if (checked.left < bounds.left + pad) {
          rightPx = Math.max(pad, Math.round(rightPx - ((bounds.left + pad) - checked.left)));
          toggle.style.insetInlineEnd = `${rightPx}px`;
        }
        const bottomOverflow = checked.bottom - targetBottom;
        if (bottomOverflow > 0) {
          bottomPx = Math.max(pad, Math.ceil(bottomPx + bottomOverflow));
          toggle.style.insetBlockEnd = `${bottomPx}px`;
        }
      }

      // 将校准后的统一右边界与底边界通过 CSS 变量 + 内联同步给 ↑ 回顶 与宿主容器
      const rightCss = `${rightPx}px`;
      const baseBottomCss = `${baseBottomPx}px`;
      applyFloatVar(mountTarget, "--codex-float-right", rightCss);
      applyFloatVar(mountTarget, "--codex-float-bottom", baseBottomCss);
      applyFloatVar(doc.documentElement, "--codex-float-right", rightCss);
      applyFloatVar(doc.documentElement, "--codex-float-bottom", baseBottomCss);

      if (backBtn) {
        applyFloatVar(backBtn, "--codex-float-right", rightCss);
        applyFloatVar(backBtn, "--codex-float-bottom", baseBottomCss);
        backBtn.style.maxInlineSize = `${availW}px`;
        backBtn.style.minInlineSize = `${minWidthPx}px`;
        backBtn.style.left = "auto";
        backBtn.style.top = "auto";
        backBtn.style.insetInlineEnd = rightCss;
        backBtn.style.insetBlockEnd = baseBottomCss;

        if (backVisible) {
          const tRect = toggle.getBoundingClientRect?.();
          const bRect = backBtn.getBoundingClientRect?.();
          if (tRect && bRect && tRect.width > 0 && bRect.width > 0) {
            // 同步两颗胶囊同宽、同高，保证左右边缘 0px 严丝合缝且纵向间距充足无裁切
            const unifiedW = Math.min(availW, Math.max(minWidthPx, Math.ceil(tRect.width), Math.ceil(bRect.width)));
            const unifiedH = Math.max(pillH, Math.ceil(tRect.height), Math.ceil(bRect.height));
            toggle.style.minInlineSize = `${unifiedW}px`;
            backBtn.style.minInlineSize = `${unifiedW}px`;
            toggle.style.blockSize = `${unifiedH}px`;
            toggle.style.height = `${unifiedH}px`;
            backBtn.style.blockSize = `${unifiedH}px`;
            backBtn.style.height = `${unifiedH}px`;
            const postToggle = toggle.getBoundingClientRect();
            const postBack = backBtn.getBoundingClientRect();
            const backDiffRight = postBack.right - postToggle.right;
            if (Math.abs(backDiffRight) > 0.5) {
              const alignedBackRight = Math.max(pad, Math.round(rightPx + backDiffRight));
              backBtn.style.insetInlineEnd = `${alignedBackRight}px`;
              applyFloatVar(backBtn, "--codex-float-right", `${alignedBackRight}px`);
            }
            const minToggleBottom = postBack.top - 10;
            if (postToggle.bottom > minToggleBottom + 0.5) {
              bottomPx = Math.max(pad, Math.ceil(bottomPx + (postToggle.bottom - minToggleBottom)));
              toggle.style.insetBlockEnd = `${bottomPx}px`;
            }
          }
        }
      }

      if (drawer?.open) {
        const drawerMaxW = Math.max(200, Math.min(368, availW));
        drawer.style.inlineSize = `${drawerMaxW}px`;
        drawer.style.maxInlineSize = `${availW}px`;
        const toggleRect = toggle.getBoundingClientRect?.();
        const toggleH = toggleRect && toggleRect.height > 0 ? Math.ceil(toggleRect.height) : pillH;
        const drawerBottom = Math.max(pad, Math.ceil(bottomPx + toggleH + 10));
        drawer.style.insetInlineEnd = rightCss;
        drawer.style.insetBlockEnd = `${drawerBottom}px`;
      }
    }

    function revealChapter(list, tab) {
      if (!list || !tab) return;
      const bounds = list.getBoundingClientRect();
      const item = tab.getBoundingClientRect();
      if (item.top < bounds.top) list.scrollTop -= bounds.top - item.top;
      else if (item.bottom > bounds.bottom) list.scrollTop += item.bottom - bounds.bottom;
    }

    function update(index) {
      if (active === index || index < 0 || index >= tabs.length) return;
      if (active >= 0 && tabs[active]) tabs[active].removeAttribute("aria-current");
      tabs[index].setAttribute("aria-current", "location");
      revealChapter(listEl, tabs[index]);
      active = index;
    }

    function isShortInFocusMode() {
      if (!isFocusMode()) return false;
      const host = scrollHost || doc.documentElement;
      const clientH = scrollHost ? scrollHost.clientHeight : (view.innerHeight || host?.clientHeight || 0);
      const scrollH = host ? host.scrollHeight : 0;
      return clientH > 0 && scrollH > 0 && scrollH <= clientH * 2;
    }

    function syncVisibility() {
      if (!toggle) return false;
      const hidden = !contentRoot.isConnected
        || Boolean(contentRoot.hidden || contentRoot.closest?.("[hidden]"))
        || isShortInFocusMode();
      toggle.hidden = hidden;
      if (hidden && drawer?.open) drawer.close();
      if (!hidden) syncFloatingPosition();
      return !hidden;
    }

    function clearFocusListeners() {
      for (const off of focusCleanups) off();
      focusCleanups = [];
    }

    function unbindTracking() {
      if (scheduled) {
        view.cancelAnimationFrame(scheduled);
        scheduled = 0;
      }
      if (positionRaf) {
        view.cancelAnimationFrame(positionRaf);
        positionRaf = 0;
      }
      if (hostResizeObserver) {
        hostResizeObserver.disconnect();
        hostResizeObserver = null;
      }
      if (backToTopObserver) {
        backToTopObserver.disconnect();
        backToTopObserver = null;
      }
      if (trackingBound) {
        if (scrollHost) scrollHost.removeEventListener("scroll", scheduleTracking);
        else view.removeEventListener("scroll", scheduleTracking);
        view.removeEventListener("resize", scheduleTracking);
        trackingBound = false;
      }
    }

    function unmountUi() {
      clearFocusListeners();
      unbindTracking();
      const backBtn = findBackToTop();
      if (backBtn) {
        clearFloatVar(backBtn, "--codex-float-right");
        clearFloatVar(backBtn, "--codex-float-bottom");
        if (backBtn.style) {
          backBtn.style.insetInlineEnd = "";
          backBtn.style.insetBlockEnd = "";
          backBtn.style.minInlineSize = "";
          backBtn.style.maxInlineSize = "";
          backBtn.style.blockSize = "";
          backBtn.style.minBlockSize = "";
          backBtn.style.height = "";
          backBtn.style.paddingBlock = "";
          backBtn.style.lineHeight = "";
          backBtn.style.overflow = "";
          backBtn.style.borderRadius = "";
          backBtn.style.boxSizing = "";
          backBtn.style.left = "";
          backBtn.style.top = "";
        }
      }
      clearFloatVar(mountTarget, "--codex-float-right");
      clearFloatVar(mountTarget, "--codex-float-bottom");
      clearFloatVar(doc.documentElement, "--codex-float-right");
      clearFloatVar(doc.documentElement, "--codex-float-bottom");
      if (drawer) {
        if (drawer.open) drawer.close();
        drawer.remove();
        drawer = null;
      }
      if (toggle) {
        toggle.remove();
        toggle = null;
      }
      listEl = null;
      tabs = [];
      active = -1;
    }

    function trackReading() {
      scheduled = 0;
      if (destroyed) return;
      if (contentRoot.isConnected) {
        everConnected = true;
        observeAncestors();
      } else if (everConnected) {
        destroy();
        return;
      } else {
        return;
      }
      if (!toggle || !items.length) return;
      if (!syncVisibility()) return;
      const focusIndex = items.findIndex(({ node }) => node === doc.activeElement);
      let line;
      let viewportBottom;
      if (scrollHost) {
        const hostRect = scrollHost.getBoundingClientRect();
        line = hostRect.top + 36;
        viewportBottom = hostRect.bottom;
      } else {
        line = getMastheadOffset(doc) + 24;
        viewportBottom = view.innerHeight;
      }
      const bounds = items.map(({ node }) => node.getBoundingClientRect());
      if (focusIndex !== -1 && bounds[focusIndex].top >= line - 24 && bounds[focusIndex].bottom <= viewportBottom) {
        update(focusIndex);
        return;
      }
      const next = bounds.findIndex(rect => rect.top > line);
      update(next < 0 ? items.length - 1 : Math.max(0, next - 1));
    }

    function scheduleTracking() {
      if (!scheduled && !destroyed) scheduled = view.requestAnimationFrame(trackReading);
    }

    function buildUi() {
      unmountUi();
      if (items.length < 2) return;

      drawer = classed(body, "dialog", "reading-index-drawer studio-glass-dialog");
      drawer.dataset.readingIndexDrawer = "";
      drawer.id = "reading-index-drawer";
      drawer.setAttribute("aria-labelledby", "reading-index-drawer-title");

      const header = element(drawer, "header");
      const heading = element(header, "h2");
      heading.id = "reading-index-drawer-title";
      heading.textContent = drawerTitle;
      const dismiss = classed(header, "button", "reading-index-close");
      dismiss.type = "button";
      dismiss.textContent = "关闭";
      dismiss.addEventListener("click", () => drawer.close());

      function renderTocItemContent(li, tab, item) {
        const cleanLabel = stripUpdatedBadgeText(item.label || headingPlainText(item.node));
        const updated = Boolean(item.isUpdated || isHeadingUpdated(item.node));
        item.label = cleanLabel;
        item.isUpdated = updated;
        if (typeof tab.replaceChildren === "function") tab.replaceChildren();
        else tab.textContent = "";
        const labelSpan = classed(tab, "span", "reading-index-item-label");
        labelSpan.textContent = cleanLabel;
        if (updated) {
          li.dataset.updated = "true";
          tab.dataset.updated = "true";
          const badge = classed(tab, "span", "reading-toc-updated-badge");
          badge.dataset.tocUpdatedBadge = "true";
          badge.setAttribute("aria-label", "刚更新");
          badge.textContent = "✦ 新";
        } else {
          delete li.dataset.updated;
          delete tab.dataset.updated;
        }
      }

      listEl = classed(drawer, "ol", "reading-index-list");
      tabs = items.map((item, index) => {
        const { node, depth } = item;
        const li = element(listEl, "li");
        if (depth) {
          li.dataset.depth = String(depth);
          li.style.setProperty("--chapter-indent", `${depth * .85}rem`);
        }
        const tab = classed(li, "button", "reading-index-item-btn");
        tab.type = "button";
        renderTocItemContent(li, tab, item);
        tab.addEventListener("click", () => {
          drawer.close();
          focusHeading(node, "smooth", { scrollHost });
          update(index);
        });
        const onFocus = () => update(index);
        node.addEventListener("focus", onFocus);
        focusCleanups.push(() => node.removeEventListener("focus", onFocus));
        return tab;
      });

      function syncUpdatedItemBadges() {
        for (let i = 0; i < items.length; i += 1) {
          const item = items[i];
          const tab = tabs[i];
          const li = tab?.parentElement;
          if (!item || !tab || !li) continue;
          const nowUpdated = Boolean(item.isUpdated || isHeadingUpdated(item.node));
          if (nowUpdated !== Boolean(tab.dataset.updated === "true")) {
            item.isUpdated = nowUpdated;
            renderTocItemContent(li, tab, item);
          }
        }
      }

      toggle = classed(mountTarget, "button", "reading-index-toggle");
      toggle.type = "button";
      toggle.dataset.readingIndexToggle = "";
      if (scrollHost) toggle.dataset.scrollHostBound = "true";
      toggle.setAttribute("aria-controls", drawer.id);
      toggle.setAttribute("aria-haspopup", "dialog");
      toggle.setAttribute("aria-expanded", "false");
      toggle.innerHTML = `${floatingMenuIcon()}<span></span>`;
      toggle.querySelector("span").textContent = buttonLabel;

      toggle.addEventListener("click", () => {
        if (!drawer || !drawer.isConnected) return;
        syncUpdatedItemBadges();
        drawer.showModal();
        toggle.setAttribute("aria-expanded", "true");
        syncFloatingPosition();
        const chapter = tabs[active] || tabs[0];
        if (chapter) {
          chapter.focus({ preventScroll: true });
          revealChapter(listEl, chapter);
        }
      });

      drawer.addEventListener("close", () => {
        toggle?.setAttribute("aria-expanded", "false");
      });
      drawer.addEventListener("click", event => {
        if (event.target !== drawer) return;
        const bounds = drawer.getBoundingClientRect();
        if (event.clientX < bounds.left || event.clientX > bounds.right ||
            event.clientY < bounds.top || event.clientY > bounds.bottom) drawer.close();
      });

      update(0);
      syncVisibility();
      if (typeof MutationObserver === "function") {
        const backBtn = findBackToTop();
        if (backBtn) {
          backToTopObserver = new MutationObserver(() => syncFloatingPosition());
          backToTopObserver.observe(backBtn, { attributes: true, attributeFilter: ["data-visible", "hidden"] });
        }
      }
      if (scrollHost) {
        scrollHost.addEventListener("scroll", scheduleTracking, { passive: true });
        if (typeof ResizeObserver === "function") {
          hostResizeObserver = new ResizeObserver(scheduleTracking);
          hostResizeObserver.observe(scrollHost);
          hostResizeObserver.observe(contentRoot);
          if (mountTarget && mountTarget !== body && mountTarget !== scrollHost) {
            hostResizeObserver.observe(mountTarget);
          }
        }
      } else {
        view.addEventListener("scroll", scheduleTracking, { passive: true });
      }
      view.addEventListener("resize", scheduleTracking, { passive: true });
      trackingBound = true;
      scheduleTracking();
      positionRaf = view.requestAnimationFrame(() => {
        positionRaf = 0;
        syncFloatingPosition();
      });
    }

    function refresh() {
      if (destroyed) return;
      if (contentRoot.isConnected) {
        everConnected = true;
        observeAncestors();
      } else if (everConnected) {
        destroy();
        return;
      }
      items = collectFloatingHeadings(contentRoot, explicitHeadings, headingSelector);
      if (items.length < 2) {
        unmountUi();
        return;
      }
      buildUi();
    }

    const observer = typeof MutationObserver === "function"
      ? new MutationObserver(records => {
        if (destroyed) return;
        let checkRemoval = false;
        let checkAdded = false;
        let checkAttr = false;
        for (const rec of records) {
          if (rec.type === "childList") {
            if (rec.removedNodes.length) checkRemoval = true;
            if (rec.addedNodes.length) checkAdded = true;
          } else if (rec.type === "attributes") {
            checkAttr = true;
          }
        }
        if (checkAdded && !everConnected && contentRoot.isConnected) {
          everConnected = true;
          observeAncestors();
          syncVisibility();
          scheduleTracking();
        }
        if (checkRemoval && everConnected && !contentRoot.isConnected) {
          destroy();
          return;
        }
        if (checkAttr) syncVisibility();
      })
      : null;

    function observeAncestors() {
      if (!observer || ancestorsObserved || !contentRoot.isConnected) return;
      ancestorsObserved = true;
      let ancestor = contentRoot;
      while (ancestor && ancestor !== body && ancestor !== doc.documentElement) {
        observer.observe(ancestor, { attributes: true, attributeFilter: ["hidden"] });
        ancestor = ancestor.parentElement;
      }
    }

    observer?.observe(body, { childList: true, subtree: true });
    observeAncestors();

    function destroy() {
      if (destroyed) return;
      destroyed = true;
      if (signal) signal.removeEventListener("abort", destroy);
      if (connectCheckRaf) {
        view.cancelAnimationFrame(connectCheckRaf);
        connectCheckRaf = 0;
      }
      observer?.disconnect();
      unmountUi();
      if (activeFloatingTocs.get(doc) === controller) {
        activeFloatingTocs.delete(doc);
      }
    }

    if (signal) signal.addEventListener("abort", destroy, { once: true });

    const controller = { destroy, refresh };
    activeFloatingTocs.set(doc, controller);
    refresh();
    if (!everConnected) {
      connectCheckRaf = view.requestAnimationFrame(() => {
        connectCheckRaf = 0;
        if (destroyed) return;
        if (contentRoot.isConnected) {
          everConnected = true;
          observeAncestors();
          syncVisibility();
          scheduleTracking();
        } else {
          destroy();
        }
      });
    }
    return controller;
  }

  function renderReading(container, { sections, title }, optionsOrLinks, maybeOptions) {
    const options = (optionsOrLinks && !Array.isArray(optionsOrLinks) && typeof optionsOrLinks === "object")
      ? optionsOrLinks
      : (maybeOptions && typeof maybeOptions === "object" ? maybeOptions : {});
    const content = container.ownerDocument.createElement("div");
    content.className = "source-reading-content";
    const headings = [];
    for (const [index, chapter] of sections.entries()) {
      const { heading, text, conditional } = chapter;
      const showHeading = typeof heading === "string" && heading.trim() && (index !== 0 || heading.trim() !== title);
      if (!showHeading && !text.trim() && conditional !== true) continue;
      const section = element(content, "section");
      section.className = "source-reading-section";
      let headingNode;
      if (showHeading) {
        const depth = sectionDepth(chapter);
        headingNode = element(section, `h${depth + 2}`);
        if (depth) section.dataset.depth = String(depth);
        headingNode.textContent = heading;
        headingNode.tabIndex = -1;
        headings.push({ node: headingNode, label: heading.trim(), depth });
      }
      if (conditional === true) {
        const note = element(section, "p");
        note.className = "source-reading-condition";
        note.textContent = "依酒馆条件显示";
      }
      if (chapter.parts && window.MingdingReadingArrangement) {
        window.MingdingReadingArrangement.renderParts(section, chapter.parts, headingNode);
      } else if (text.trim()) {
        const copy = element(section, "div");
        copy.className = "source-section-copy";
        copy.textContent = text;
      } else section.classList.add("source-reading-heading");
    }
    if (options.lastChangeSummary) {
      applyChangedSections(content, options.lastChangeSummary);
    }
    container.classList.add("source-reader");
    container.dataset.readerFormat = "sections";
    container.replaceChildren(content);
    return attachFloatingToc(content, headings, options);
  }

  const voiceHeading = /^(?:(?:角色)?语料|声部)(?:[一二三四五六七八九十0-9·・：:\s（(]|$)/u;
  const biographyHeadings = ["小传", "人物小传", "人物传记", "传记", "生平", "生平传记", "背景故事", "人物背景"];

  function headingName(value) {
    return value.trim().replace(/^[【《「『](.+)[】》」』]$/u, "$1").trim();
  }

  function requestedHeading(headings, request) {
    if (!request) return null;
    if (["voice", "voices", "声部", "语料", "角色语料"].includes(request)) return headings.find(heading => voiceHeading.test(headingName(heading)));
    const names = ["biography", "小传"].includes(request) ? biographyHeadings
      : request === "appearance" ? ["外貌特质", "外貌描写", "外观形象", "外貌"]
      : request === "skills" ? ["技能", "主动技能"] : [headingName(request)];
    for (const name of names) {
      const matches = headings.filter(heading => headingName(heading) === name);
      if (matches.length) return matches.length === 1 ? matches[0] : null;
    }
    return null;
  }

  function storyHeadings(reading, panel) {
    return Array.from(new Set((panel?.sections || []).filter(section => section.kind === "story"
      && reading?.sections.some(original => original.heading === section.heading && original.text === section.text))
      .map(section => section.heading)));
  }

  function characterReadingLinks(reading, panel) {
    const sections = reading?.sections || [];
    const headings = sections.filter((section, index) => !sectionDepth(section) && typeof section.heading === "string"
      && section.heading.trim() && headingName(section.heading) !== panel?.characterName
      && (section.text.trim() || (sections[index + 1] && sectionDepth(sections[index + 1]))))
      .map(section => section.heading);
    const stories = storyHeadings(reading, panel);
    const links = stories.length > 1 ? [[null, "小传与章节"]] : stories.map(name => [name, name]);
    const firstVoice = requestedHeading(headings, "voices");
    for (const heading of new Set(headings)) {
      if (heading === firstVoice) links.push(["voices", "角色语料"]);
      else if (!stories.includes(heading) && !voiceHeading.test(headingName(heading)) && requestedHeading(headings, heading)) {
        links.push([heading, heading]);
      }
    }
    return links;
  }

  function characterReadingRequest(section, reading, panel) {
    if (!["biography", "小传"].includes(section)) return section;
    const stories = storyHeadings(reading, panel);
    if (stories.length > 1) return null; // Use the reading page's chapter selector when there are several stories.
    return stories[0] || section;
  }

  function focusHeading(target, behavior = "auto", options = {}) {
    if (!target || !target.isConnected) return false;
    target.tabIndex = -1;
    target.focus({ preventScroll: true });
    const doc = target.ownerDocument;
    const view = doc.defaultView;
    const reduced = Boolean(view?.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
    const resolvedBehavior = reduced ? "instant" : behavior;
    const scrollHost = resolveScrollHost(options?.scrollHost, doc);
    if (scrollHost) {
      const hostRect = scrollHost.getBoundingClientRect();
      const targetRect = target.getBoundingClientRect();
      const top = scrollHost.scrollTop + (targetRect.top - hostRect.top) - 20;
      if (typeof scrollHost.scrollTo === "function") {
        scrollHost.scrollTo({ top: Math.max(0, Math.round(top)), behavior: resolvedBehavior });
      } else {
        scrollHost.scrollTop = Math.max(0, Math.round(top));
      }
      return true;
    }
    const offset = getMastheadOffset(doc);
    const scrollY = view?.scrollY ?? doc.documentElement?.scrollTop ?? 0;
    const top = scrollY + target.getBoundingClientRect().top - offset;
    if (typeof view?.scrollTo === "function") {
      view.scrollTo({ top: Math.max(0, Math.round(top)), behavior: resolvedBehavior });
    } else {
      target.scrollIntoView({ block: "start", behavior: resolvedBehavior });
    }
    return true;
  }

  function openRequestedSection(container, request, options = {}) {
    const headings = Array.from(container.querySelectorAll(".source-reading-section > :is(h2, h3, h4, h5, h6)"));
    const name = requestedHeading(headings.map(heading => heading.textContent), request);
    return focusHeading(headings.find(heading => heading.textContent === name), "auto", options);
  }

  function verifiedCharacterPanel(value, source) {
    return value?.available === true && typeof value.characterName === "string" && value.characterName.trim()
      && typeof source.ref_id === "string" && value.source?.refId === source.ref_id
      && typeof source.contentSHA256 === "string" && value.source.contentSHA256 === source.contentSHA256 ? value : null;
  }

  function hasCharacterFacts(edition) {
    return Boolean(edition && (edition.quote || [edition.identity, edition.attributes, edition.resources, edition.skills, edition.profile, edition.equipment]
      .some(items => items?.length)));
  }

  function shownCharacterEdition(panel, choice) {
    if (panel.saved && (choice !== "entry" || !hasCharacterFacts(panel.static))) return { id: "save", facts: panel.saved };
    return { id: "entry", facts: panel.static || {} };
  }

  function classed(parent, tag, className) {
    const child = element(parent, tag);
    child.className = className;
    return child;
  }

  function valueText(value) {
    return typeof value === "boolean" ? (value ? "是" : "否") : String(value ?? "");
  }

  function addFacts(parent, items, className, label) {
    const facts = (items || []).filter(item => item?.label && valueText(item.value).trim());
    if (!facts.length) return;
    const list = classed(parent, "dl", className);
    list.setAttribute("aria-label", label);
    for (const item of facts) {
      const row = element(list, "div");
      element(row, "dt").textContent = item.label;
      element(row, "dd").textContent = valueText(item.value);
    }
  }

  function portraitURL(portrait, document, variant) {
    const key = portrait?.key || portrait?.portraitKey || "";
    if (/^[a-f0-9]{64}$/.test(key)) {
      const path = "/api/studio/portrait?key=" + key + "&variant=" + variant;
      const origin = document.documentElement.dataset.studioOrigin;
      return origin ? new URL(path, origin).href : path;
    }
    const url = portrait?.url || portrait?.portraitUrl;
    if (typeof url !== "string" || !url.trim()) return null;
    try {
      const resolved = new URL(url.trim(), document.baseURI);
      if (resolved.username || resolved.password) return null;
      if (resolved.origin === document.location.origin && /^\/(?:assets|api\/studio)\//u.test(resolved.pathname)) {
        return resolved.href;
      }
      if (resolved.protocol === "https:" || resolved.protocol === "http:") {
        return resolved.href;
      }
    } catch { /* An invalid source address leaves the text visible. */ }
    return null;
  }

  function indexedOriginalURL(value) {
    if (typeof value !== "string" || !value.trim()) return null;
    try {
      const original = new URL(value.trim());
      if ((original.protocol === "https:" || original.protocol === "http:") && !original.username && !original.password) {
        return original.href;
      }
    } catch { /* An unusable original leaves the next source available. */ }
    return null;
  }

  function portraitURLs(sources, document, variant) {
    const urls = new Set();
    for (const source of sources || []) {
      const cached = portraitURL(source, document, variant);
      if (!cached) continue;
      urls.add(cached);
      // 有代理键时优先本地缓存，加载失败自动回退直连外链（无 Referer）。
      const key = source?.key || source?.portraitKey || "";
      const original = key && indexedOriginalURL(source?.url || source?.portraitUrl);
      if (original) urls.add(original);
    }
    return [...urls];
  }

  function loadPortraitCandidates(img, urls, onFailure) {
    let attempt = 0;
    img.referrerPolicy = "no-referrer";
    function failed() {
      if (++attempt < urls.length) img.src = urls[attempt];
      else {
        img.removeEventListener("error", failed);
        onFailure();
      }
    }
    img.addEventListener("error", failed);
    img.src = urls[attempt];
  }

  function loadPortraitImage(img, primaryURL, originalURL, onFailure) {
    const fallback = indexedOriginalURL(originalURL);
    loadPortraitCandidates(img, fallback && fallback !== primaryURL ? [primaryURL, fallback] : [primaryURL], onFailure);
  }

  // 头像保留竖图上部，横图居中。大图和副页标题头像共用同一裁切。
  function loadCharacterPortrait(frame, urls, alt, { failed, loaded, eager = false } = {}) {
    const img = element(frame, "img");
    img.alt = alt;
    img.decoding = "async";
    img.loading = eager ? "eager" : "lazy";
    img.addEventListener("load", () => {
      frame.removeAttribute("aria-busy");
      img.dataset.crop = img.naturalHeight > img.naturalWidth ? "top" : "center";
      loaded?.();
    }, { once: true });
    loadPortraitCandidates(img, urls, () => {
      img.remove();
      frame.removeAttribute("aria-busy");
      if (failed) failed();
      else frame.remove();
    });
  }

  function galleryTitle(photo, index) {
    return photo.title || `立绘 ${index + 1}`;
  }

  function matchingPortrait(gallery, portrait) {
    const matches = photo => photo.sources.some(source => source.url === portrait.url);
    const primary = gallery.findIndex(photo => photo.title === "主立绘" && matches(photo));
    return primary < 0 ? gallery.findIndex(matches) : primary;
  }

  function openPortraitViewer(anchor, gallery, index, trigger) {
    const dialog = classed(anchor, "dialog", "character-gallery-dialog");
    dialog.setAttribute("aria-label", "立绘预览");
    function control(parent, label, glyph) {
      const button = element(parent, "button");
      button.type = "button";
      button.setAttribute("aria-label", label);
      button.dataset.buildTooltip = label;
      button.innerHTML = StudioIcons.icon(glyph, 20);
      return button;
    }
    const close = control(dialog, "关闭立绘", "close");
    close.className = "character-gallery-close";
    close.addEventListener("click", () => dialog.close());
    const frame = classed(dialog, "div", "character-gallery-preview");
    frame.tabIndex = -1;
    frame.setAttribute("autofocus", "");
    const count = gallery.length;
    const controls = element(dialog, "footer");
    const caption = classed(controls, "div", "character-gallery-caption");
    caption.setAttribute("aria-live", "polite");
    const title = element(caption, "span");
    const position = element(caption, "span");
    if (count > 1) {
      const previous = control(controls, "上一张", "back");
      previous.addEventListener("click", () => change(-1));
      controls.prepend(previous);
      const next = control(controls, "下一张", "forward");
      next.addEventListener("click", () => change(1));
      dialog.addEventListener("keydown", event => {
        if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
        event.preventDefault();
        change(event.key === "ArrowLeft" ? -1 : 1);
      });
    }

    let scale = 1, x = 0, y = 0, drag = null;
    function clamp(value, limit) {
      return Math.max(-limit, Math.min(limit, value));
    }
    function transform(nextScale, point) {
      const img = frame.querySelector("img");
      if (!img?.dataset.crop) return;
      const imgRect = img.getBoundingClientRect();
      if (point && nextScale !== scale) {
        const ratio = nextScale / scale;
        x += (1 - ratio) * (point.clientX - imgRect.left - imgRect.width / 2);
        y += (1 - ratio) * (point.clientY - imgRect.top - imgRect.height / 2);
      }
      scale = nextScale;
      x = scale === 1 ? 0 : clamp(x, Math.max(0, (img.offsetWidth * scale - frame.clientWidth) / 2));
      y = scale === 1 ? 0 : clamp(y, Math.max(0, (img.offsetHeight * scale - frame.clientHeight) / 2));
      img.style.transform = `translate(${x}px, ${y}px) scale(${scale})`;
      frame.dataset.zoomed = String(scale > 1);
    }
    frame.addEventListener("wheel", event => {
      if (!event.target.closest("img")) return;
      event.preventDefault();
      transform(Math.max(1, Math.min(2, scale + (event.deltaY < 0 ? .2 : -.2))), event);
    }, { passive: false });
    frame.addEventListener("dblclick", event => {
      if (event.target.closest("img")) transform(scale > 1 ? 1 : 2, event);
    });
    frame.addEventListener("dragstart", event => event.preventDefault());
    frame.addEventListener("pointerdown", event => {
      if (!event.isPrimary || event.button !== 0 || scale <= 1 || !event.target.closest("img")) return;
      drag = { id: event.pointerId, x: event.clientX, y: event.clientY };
      frame.setPointerCapture(event.pointerId);
      frame.dataset.dragging = "true";
    });
    frame.addEventListener("pointermove", event => {
      if (drag?.id !== event.pointerId) return;
      x += event.clientX - drag.x;
      y += event.clientY - drag.y;
      drag.x = event.clientX;
      drag.y = event.clientY;
      transform(scale);
    });
    frame.addEventListener("lostpointercapture", () => {
      drag = null;
      delete frame.dataset.dragging;
    });
    let pressedBackground = false;
    const isBackground = event => event.target === dialog || event.target === frame;
    dialog.addEventListener("pointerdown", event => { pressedBackground = isBackground(event); });
    dialog.addEventListener("click", event => {
      if (pressedBackground && isBackground(event)) dialog.close();
      pressedBackground = false;
    });
    const resize = new ResizeObserver(() => transform(scale));
    resize.observe(frame);

    function draw() {
      const photo = gallery[index];
      title.textContent = galleryTitle(photo, index);
      position.textContent = `${index + 1} / ${count}`;
      scale = 1;
      x = y = 0;
      delete frame.dataset.zoomed;
      frame.replaceChildren();
      frame.setAttribute("aria-busy", "true");
      loadCharacterPortrait(frame, portraitURLs(photo.sources, dialog.ownerDocument, "full"), title.textContent, {
        eager: true,
        failed() { element(frame, "span").textContent = "立绘暂未载入"; },
      });
    }
    function change(step) {
      index = (index + step + count) % count;
      draw();
    }

    dialog.addEventListener("close", () => {
      resize.disconnect();
      dialog.remove();
      if (trigger.isConnected) trigger.focus({ preventScroll: true });
    });
    dialog.showModal();
    draw();
  }

  function portraitZoom(button, anchor, gallery, index, label) {
    button.type = "button";
    button.setAttribute("aria-haspopup", "dialog");
    button.setAttribute("aria-label", `放大${label}`);
    button.addEventListener("click", () => openPortraitViewer(anchor, gallery, index, button));
  }

  const portraitManageIcon = StudioIcons.icon("image", 14);
  const MAX_PORTRAIT_BYTES = 8 * 1024 * 1024;
  const ALLOWED_IMAGE_TYPES = new Set(["image/png", "image/jpeg", "image/webp", "image/gif"]);
  const ALLOWED_IMAGE_EXT = /\.(?:png|jpe?g|webp|gif)$/i;

  function normalizeOverridePayload(payload) {
    const raw = payload?.override && typeof payload.override === "object" ? payload.override : (payload || {});
    const rawItems = Array.isArray(raw.items) ? raw.items
      : Array.isArray(payload?.items) ? payload.items
      : Array.isArray(raw.portraits) ? raw.portraits : [];
    const rawActive = Number.isInteger(raw.activeIndex) ? raw.activeIndex
      : Number.isInteger(payload?.activeIndex) ? payload.activeIndex
      : rawItems.findIndex(item => item?.isCover || item?.active);
    const activeIndex = rawItems.length ? Math.max(0, Math.min(rawItems.length - 1, rawActive >= 0 ? rawActive : 0)) : 0;
    const items = rawItems.map((item, idx) => ({
      id: item?.id ?? String(idx),
      kind: item?.kind === "local" ? "local" : "url",
      url: item?.url || item?.portraitUrl || "",
      key: item?.key || item?.portraitKey || "",
      title: typeof item?.title === "string" ? item.title.trim() : "",
      isCover: idx === activeIndex,
    }));
    const overridden = Boolean(payload?.overridden ?? raw.overridden ?? payload?.hasOverride ?? items.length > 0);
    return { items, activeIndex, overridden, raw: payload };
  }

  function overrideToPanelMedia(state, characterName) {
    if (!state.overridden || !state.items.length) return null;
    const gallery = state.items.map((item, idx) => {
      const source = {};
      if (item.key) source.key = item.key;
      if (item.url) source.url = item.url;
      return { title: item.title || (idx === state.activeIndex ? "主立绘" : `立绘 ${idx + 1}`), sources: [source] };
    });
    const active = state.items[state.activeIndex] || state.items[0];
    const portrait = {
      ...(active.key ? { key: active.key } : {}),
      ...(active.url ? { url: active.url } : {}),
      alt: `${characterName || "角色"}立绘`,
    };
    return { portrait, gallery };
  }

  function formatFileSize(bytes) {
    if (!Number.isFinite(bytes) || bytes < 0) return "";
    if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }

  function portraitApiURL(path, doc) {
    const origin = doc.documentElement.dataset.studioOrigin;
    return origin ? new URL(path, origin).href : path;
  }

  async function requestPortraitOverride(doc, method, paramsOrBody) {
    const isGet = method === "GET";
    const base = "/api/studio/portrait-override";
    const endpoint = isGet
      ? portraitApiURL(`${base}?target=${encodeURIComponent(paramsOrBody.target)}`, doc)
      : portraitApiURL(base, doc);
    const send = async () => {
      const response = await fetch(endpoint, isGet ? { method: "GET" } : {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(paramsOrBody),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || "保存立绘失败，请稍后重试。");
      return data;
    };
    if (!isGet && window.StudioSync?.withWrite) {
      return window.StudioSync.withWrite(["dossiers", "characters"], send);
    }
    return send();
  }

  function openPortraitManager({ targetKey, target, characterName = "", originalCovers = [], onSaved, trigger } = {}) {
    const resolvedTarget = String(targetKey || target || "").trim();
    if (!resolvedTarget) return null;
    const doc = document;
    const dialog = classed(doc.body, "dialog", "studio-glass-dialog portrait-manager-dialog");
    dialog.setAttribute("aria-labelledby", "portrait-manager-title");

    let state = { items: [], activeIndex: 0, overridden: false, raw: null };
    let activeTab = "url";
    let busy = false;
    let previewTimer = null;
    let pendingUpload = null;

    dialog.innerHTML = `
      <header class="portrait-manager-head">
        <div>
          <h2 id="portrait-manager-title">管理立绘</h2>
          ${characterName ? `<p class="portrait-manager-sub"></p>` : ""}
        </div>
        <button type="button" class="portrait-manager-close" data-pm-close aria-label="关闭立绘管理">
          ${StudioIcons.icon("close", 18)}
        </button>
      </header>
      <p class="portrait-manager-notice">仅保存在本机，绝不改动酒馆原件；若填写图床外链，导出世界书时会自动带入。</p>
      <section class="portrait-manager-section" aria-label="当前立绘清单">
        <div class="portrait-manager-section-head">
          <h3>当前立绘清单 <span data-pm-count></span></h3>
          <button type="button" class="studio-action portrait-manager-reset" data-pm-reset disabled>恢复默认立绘</button>
        </div>
        <div class="portrait-manager-grid" data-pm-list>
          <p class="portrait-manager-empty">正在读取立绘配置…</p>
        </div>
      </section>
      <section class="portrait-manager-section portrait-manager-add" aria-label="添加新立绘">
        <div class="portrait-manager-tabs" role="tablist" aria-label="添加立绘方式">
          <button type="button" role="tab" data-pm-tab="url" aria-selected="true">粘贴图床外链</button>
          <button type="button" role="tab" data-pm-tab="upload" aria-selected="false">上传本地图片</button>
        </div>
        <form class="portrait-manager-pane" data-pm-pane="url">
          <div class="portrait-manager-url-layout">
            <div class="portrait-manager-preview" data-pm-url-preview><span>预览区</span></div>
            <div class="portrait-manager-fields">
              <label class="portrait-manager-field">
                <span>图床外链地址</span>
                <input type="url" name="url" placeholder="https://example.com/character.png" autocomplete="off" required>
              </label>
              <label class="portrait-manager-field">
                <span>立绘名称（选填）</span>
                <input type="text" name="title" placeholder="例如：常服、战斗差分、主立绘" maxlength="40">
              </label>
              <p class="portrait-manager-preview-hint" data-pm-url-hint>输入公开直链图片地址后可实时预览。</p>
              <div class="portrait-manager-actions">
                <button type="submit" class="primary" data-pm-submit-url>添加并设为封面</button>
              </div>
            </div>
          </div>
        </form>
        <form class="portrait-manager-pane" data-pm-pane="upload" hidden>
          <p class="portrait-manager-upload-note">本地图片仅供本机预览，需带入酒馆请填写图床外链。支持 PNG / JPEG / WebP / GIF，单张不超过 8 MB。</p>
          <div class="portrait-manager-url-layout">
            <div class="portrait-manager-preview" data-pm-upload-preview><span>预览区</span></div>
            <div class="portrait-manager-fields">
              <label class="portrait-manager-field">
                <span>选择本地图片</span>
                <input type="file" name="file" accept="image/png,image/jpeg,image/webp,image/gif">
              </label>
              <label class="portrait-manager-field">
                <span>立绘名称（选填）</span>
                <input type="text" name="title" placeholder="例如：常服、战斗差分" maxlength="40">
              </label>
              <p class="portrait-manager-preview-hint" data-pm-upload-hint>尚未选择图片文件。</p>
              <div class="portrait-manager-actions">
                <button type="submit" class="primary" data-pm-submit-upload disabled>上传并设为封面</button>
              </div>
            </div>
          </div>
        </form>
      </section>
      <p class="portrait-manager-status" data-pm-status role="status" aria-live="polite"></p>
    `;

    const sub = dialog.querySelector(".portrait-manager-sub");
    if (sub) sub.textContent = characterName;

    const listEl = dialog.querySelector("[data-pm-list]");
    const countEl = dialog.querySelector("[data-pm-count]");
    const resetBtn = dialog.querySelector("[data-pm-reset]");
    const statusEl = dialog.querySelector("[data-pm-status]");
    const urlForm = dialog.querySelector('[data-pm-pane="url"]');
    const uploadForm = dialog.querySelector('[data-pm-pane="upload"]');
    const urlPreview = dialog.querySelector("[data-pm-url-preview]");
    const urlHint = dialog.querySelector("[data-pm-url-hint]");
    const uploadPreview = dialog.querySelector("[data-pm-upload-preview]");
    const uploadHint = dialog.querySelector("[data-pm-upload-hint]");
    const uploadSubmit = dialog.querySelector("[data-pm-submit-upload]");

    function setStatus(text, tone = "") {
      statusEl.textContent = text || "";
      if (tone) statusEl.dataset.tone = tone;
      else delete statusEl.dataset.tone;
    }

    function setBusy(nextBusy) {
      busy = nextBusy;
      dialog.toggleAttribute("aria-busy", busy);
      dialog.querySelectorAll("button").forEach(btn => {
        if (btn.hasAttribute("data-pm-close")) return;
        if (btn === resetBtn) btn.disabled = busy || !state.overridden;
        else if (btn === uploadSubmit) btn.disabled = busy || !pendingUpload;
        else if (btn.dataset.isCover === "true") btn.disabled = true;
        else btn.disabled = busy;
      });
    }

    function renderList() {
      countEl.textContent = state.items.length ? `（${state.items.length} 张）` : "";
      resetBtn.disabled = busy || !state.overridden;
      listEl.replaceChildren();
      if (!state.items.length) {
        if (originalCovers.length) {
          classed(listEl, "h4", "portrait-manager-sub").textContent = "档案中的立绘";
          for (const cover of originalCovers) {
            const card = classed(listEl, "article", "portrait-manager-card");
            const urls = portraitURLs([cover], doc, "thumb");
            if (urls.length) loadCharacterPortrait(classed(card, "div", "portrait-manager-thumb"), urls, cover.title);
            classed(card, "strong", "portrait-manager-card-title").textContent = cover.title;
            const choose = classed(card, "button", "portrait-card-btn");
            choose.type = "button";
            choose.textContent = cover.active ? "当前封面" : "设为封面";
            choose.dataset.isCover = String(Boolean(cover.active));
            choose.disabled = busy || cover.active;
            choose.onclick = async () => {
              if (busy || cover.active) return;
              setBusy(true);
              try { await cover.onSelect(); if (dialog.open) dialog.close(); }
              catch (error) { setStatus(error.message || "切换封面失败。", "error"); }
              finally { if (dialog.isConnected) setBusy(false); }
            };
          }
          return;
        }
        classed(listEl, "p", "portrait-manager-empty").textContent = "当前沿用默认立绘，可在下方粘贴图床外链或上传本地图片。";
        return;
      }
      state.items.forEach((item, index) => {
        const card = classed(listEl, "article", "portrait-manager-card" + (item.isCover ? " is-cover" : ""));
        const thumb = classed(card, "div", "portrait-manager-thumb");
        const urls = portraitURLs([{ key: item.key, url: item.url }], doc, "thumb");
        if (urls.length) {
          thumb.setAttribute("aria-busy", "true");
          loadCharacterPortrait(thumb, urls, item.title || `立绘 ${index + 1}`, {
            failed() { classed(thumb, "span", "portrait-manager-thumb-fallback").textContent = "暂未载入"; },
          });
        } else {
          classed(thumb, "span", "portrait-manager-thumb-fallback").textContent = "暂无预览";
        }
        const meta = classed(card, "div", "portrait-manager-card-meta");
        const badges = classed(meta, "div", "portrait-manager-card-badges");
        if (item.isCover) classed(badges, "span", "portrait-badge-cover").textContent = "封面";
        classed(badges, "span", "portrait-badge-kind").textContent = item.kind === "local" ? "本地图片" : "图床外链";
        classed(meta, "strong", "portrait-manager-card-title").textContent = item.title || `立绘 ${index + 1}`;
        const actions = classed(card, "div", "portrait-manager-card-actions");
        const coverBtn = classed(actions, "button", "portrait-card-btn");
        coverBtn.type = "button";
        coverBtn.dataset.pmCover = String(item.id);
        coverBtn.dataset.pmIndex = String(index);
        coverBtn.dataset.isCover = String(item.isCover);
        coverBtn.disabled = busy || item.isCover;
        coverBtn.textContent = item.isCover ? "当前封面" : "设为封面";
        const removeBtn = classed(actions, "button", "portrait-card-btn portrait-card-btn-danger");
        removeBtn.type = "button";
        removeBtn.dataset.pmRemove = String(item.id);
        removeBtn.dataset.pmIndex = String(index);
        removeBtn.disabled = busy;
        removeBtn.textContent = "删除";
        actions.append(coverBtn, removeBtn);
        card.append(thumb, meta, actions);
        listEl.append(card);
      });
    }

    function switchTab(next) {
      activeTab = next;
      dialog.querySelectorAll("[data-pm-tab]").forEach(tab => {
        tab.setAttribute("aria-selected", String(tab.dataset.pmTab === activeTab));
      });
      urlForm.hidden = activeTab !== "url";
      uploadForm.hidden = activeTab !== "upload";
    }

    function updateUrlPreview(rawUrl) {
      const value = rawUrl.trim();
      urlPreview.replaceChildren();
      if (!value) {
        element(urlPreview, "span").textContent = "预览区";
        urlHint.textContent = "输入公开直链图片地址后可实时预览。";
        delete urlHint.dataset.tone;
        return;
      }
      let parsed;
      try {
        parsed = new URL(value);
      } catch {
        element(urlPreview, "span").textContent = "链接无效";
        urlHint.textContent = "请填写以 http:// 或 https:// 开头的完整图片链接。";
        urlHint.dataset.tone = "error";
        return;
      }
      if (!["http:", "https:"].includes(parsed.protocol) || parsed.username || parsed.password) {
        element(urlPreview, "span").textContent = "协议不支持";
        urlHint.textContent = "仅支持公开的 http:// 或 https:// 图片外链。";
        urlHint.dataset.tone = "error";
        return;
      }
      urlHint.textContent = "正在加载预览…";
      delete urlHint.dataset.tone;
      const img = element(urlPreview, "img");
      img.alt = "外链立绘预览";
      img.referrerPolicy = "no-referrer";
      img.addEventListener("load", () => {
        img.dataset.crop = img.naturalHeight > img.naturalWidth ? "top" : "center";
        urlHint.textContent = `预览就绪（${img.naturalWidth} × ${img.naturalHeight}）。`;
        urlHint.dataset.tone = "ok";
      }, { once: true });
      img.addEventListener("error", () => {
        img.remove();
        element(urlPreview, "span").textContent = "无法加载";
        urlHint.textContent = "图片暂时无法直接预览，请确认外链是否可公开访问（仍可尝试保存）。";
        urlHint.dataset.tone = "warn";
      }, { once: true });
      img.src = parsed.href;
    }

    async function loadCurrent() {
      try {
        const payload = await requestPortraitOverride(doc, "GET", { target: resolvedTarget });
        if (!dialog.isConnected) return;
        state = normalizeOverridePayload(payload);
        renderList();
      } catch (err) {
        if (!dialog.isConnected) return;
        listEl.replaceChildren();
        classed(listEl, "p", "portrait-manager-empty").textContent = "暂未读取到自定义立绘记录，可直接添加新立绘。";
        setStatus(err?.message || "", "error");
      }
    }

    async function mutate(body, successMessage) {
      if (busy) return;
      setBusy(true);
      setStatus("正在保存立绘配置…");
      try {
        const result = await requestPortraitOverride(doc, "POST", { target: resolvedTarget, ...body });
        if (!dialog.isConnected) return;
        state = normalizeOverridePayload(result);
        renderList();
        setStatus(successMessage, "ok");
        onSaved?.({ ...result, normalized: state, targetKey: resolvedTarget });
      } catch (err) {
        if (!dialog.isConnected) return;
        setStatus(err?.message || "操作失败，请重试。", "error");
      } finally {
        if (dialog.isConnected) setBusy(false);
      }
    }

    dialog.addEventListener("click", event => {
      if (event.target === dialog) {
        const rect = dialog.getBoundingClientRect();
        if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) {
          dialog.close();
        }
        return;
      }
      const btn = event.target.closest("button");
      if (!btn) return;
      if (btn.hasAttribute("data-pm-close")) { dialog.close(); return; }
      if (btn.dataset.pmTab) { switchTab(btn.dataset.pmTab); return; }
      if (btn.hasAttribute("data-pm-reset")) {
        mutate({ action: "reset" }, "已恢复默认立绘。");
        return;
      }
      if (btn.hasAttribute("data-pm-cover")) {
        const index = Number(btn.dataset.pmIndex);
        mutate({ action: "set_cover", id: btn.dataset.pmCover, index, activeIndex: index }, "已切换封面立绘。");
        return;
      }
      if (btn.hasAttribute("data-pm-remove")) {
        const index = Number(btn.dataset.pmIndex);
        mutate({ action: "remove", id: btn.dataset.pmRemove, index }, "已移除该张立绘。");
      }
    });

    urlForm.elements.url.addEventListener("input", event => {
      clearTimeout(previewTimer);
      const val = event.target.value;
      previewTimer = setTimeout(() => updateUrlPreview(val), 280);
    });

    urlForm.addEventListener("submit", async event => {
      event.preventDefault();
      const url = urlForm.elements.url.value.trim();
      const title = urlForm.elements.title.value.trim();
      let parsed;
      try { parsed = new URL(url); } catch { parsed = null; }
      if (!parsed || !["http:", "https:"].includes(parsed.protocol) || parsed.username || parsed.password) {
        setStatus("请填写合法的 http:// 或 https:// 图床外链地址。", "error");
        urlForm.elements.url.focus();
        return;
      }
      await mutate({ action: "add_url", url: parsed.href, title, setCover: true }, "已添加外链立绘并设为封面。");
      if (statusEl.dataset.tone === "ok") {
        urlForm.reset();
        updateUrlPreview("");
      }
    });

    uploadForm.elements.file.addEventListener("change", event => {
      const file = event.target.files?.[0];
      pendingUpload = null;
      uploadSubmit.disabled = true;
      uploadPreview.replaceChildren();
      if (!file) {
        element(uploadPreview, "span").textContent = "预览区";
        uploadHint.textContent = "尚未选择图片文件。";
        delete uploadHint.dataset.tone;
        return;
      }
      if ((file.type && !ALLOWED_IMAGE_TYPES.has(file.type)) || (!file.type && !ALLOWED_IMAGE_EXT.test(file.name))) {
        element(uploadPreview, "span").textContent = "格式不支持";
        uploadHint.textContent = "仅支持 PNG、JPEG、WebP 或 GIF 图片。";
        uploadHint.dataset.tone = "error";
        event.target.value = "";
        return;
      }
      if (file.size > MAX_PORTRAIT_BYTES) {
        element(uploadPreview, "span").textContent = "超出 8 MB";
        uploadHint.textContent = `所选图片为 ${formatFileSize(file.size)}，超过了 8 MB 上限，请压缩后再试。`;
        uploadHint.dataset.tone = "error";
        event.target.value = "";
        return;
      }
      uploadHint.textContent = "正在读取图片…";
      delete uploadHint.dataset.tone;
      const reader = new FileReader();
      reader.onload = () => {
        if (!dialog.isConnected) return;
        const dataUrl = String(reader.result || "");
        pendingUpload = { filename: file.name, dataUrl };
        const img = element(uploadPreview, "img");
        img.alt = "本地图片预览";
        img.addEventListener("load", () => {
          img.dataset.crop = img.naturalHeight > img.naturalWidth ? "top" : "center";
        }, { once: true });
        img.src = dataUrl;
        uploadHint.textContent = `已选中：${file.name}（${formatFileSize(file.size)}）`;
        uploadHint.dataset.tone = "ok";
        uploadSubmit.disabled = busy;
      };
      reader.onerror = () => {
        if (!dialog.isConnected) return;
        element(uploadPreview, "span").textContent = "读取失败";
        uploadHint.textContent = "无法读取所选文件，请重新选择。";
        uploadHint.dataset.tone = "error";
      };
      reader.readAsDataURL(file);
    });

    uploadForm.addEventListener("submit", async event => {
      event.preventDefault();
      if (!pendingUpload) {
        setStatus("请先选择一张本地图片。", "error");
        return;
      }
      const title = uploadForm.elements.title.value.trim();
      await mutate({
        action: "upload",
        filename: pendingUpload.filename,
        dataUrl: pendingUpload.dataUrl,
        title,
        setCover: true,
      }, "已上传本地立绘并设为封面（仅供本机预览）。");
      if (statusEl.dataset.tone === "ok") {
        pendingUpload = null;
        uploadForm.reset();
        uploadPreview.replaceChildren();
        element(uploadPreview, "span").textContent = "预览区";
        uploadHint.textContent = "尚未选择图片文件。";
        delete uploadHint.dataset.tone;
        uploadSubmit.disabled = true;
      }
    });

    dialog.addEventListener("close", () => {
      clearTimeout(previewTimer);
      dialog.remove();
      if (trigger?.isConnected) trigger.focus({ preventScroll: true });
    });

    dialog.showModal();
    loadCurrent();
    return dialog;
  }

  function characterPortrait(sheet, portrait, name, gallery, manager) {
    if (!portraitURL(portrait, sheet.ownerDocument, "full")) return -1;
    const main = matchingPortrait(gallery, portrait);
    const photos = main < 0 ? [{ title: portrait.alt || `${name}的原立绘`, sources: [portrait] }] : gallery;
    const index = Math.max(0, main);
    const photo = photos[index];
    const title = galleryTitle(photo, index);
    sheet.classList.add("has-portrait");
    const figure = classed(sheet, "figure", "character-portrait");
    function attachManage() {
      if (!manager?.targetKey) return;
      const btn = classed(figure, "button", "character-portrait-manage");
      btn.type = "button";
      btn.setAttribute("aria-haspopup", "dialog");
      btn.innerHTML = `${portraitManageIcon}<span>管理立绘</span>`;
      btn.addEventListener("click", event => {
        event.stopPropagation();
        openPortraitManager({
          targetKey: manager.targetKey,
          characterName: name,
          onSaved: manager.onSaved,
          trigger: btn,
        });
      });
    }
    function load() {
      figure.replaceChildren();
      figure.setAttribute("aria-busy", "true");
      const zoom = classed(figure, "button", "character-portrait-zoom");
      portraitZoom(zoom, sheet, photos, index, title);
      const label = classed(zoom, "span", "character-portrait-caption");
      label.textContent = main < 0 ? "放大" : `${title} · 放大`;
      attachManage();
      loadCharacterPortrait(zoom, portraitURLs(photo.sources, sheet.ownerDocument, "full"), portrait.alt || `${name}的原立绘`, {
        loaded() { figure.removeAttribute("aria-busy"); },
        failed() {
          zoom.remove();
          figure.removeAttribute("aria-busy");
          const status = classed(figure, "figcaption", "character-portrait-status");
          element(status, "span").textContent = "立绘暂未载入";
          const retry = element(status, "button");
          retry.type = "button";
          retry.textContent = "重试加载立绘";
          retry.addEventListener("click", load, { once: true });
        },
      });
    }
    load();
    return main;
  }

  function renderCharacterGallery(sheet, gallery, main) {
    if (!gallery.length || (gallery.length === 1 && main === 0)) return;
    const group = classed(sheet, "section", "character-gallery");
    element(group, "h2").textContent = "立绘图集";
    const items = classed(group, "div", "character-gallery-items");
    gallery.forEach((photo, index) => {
      const title = galleryTitle(photo, index);
      const tile = classed(items, "button", "character-gallery-thumb");
      portraitZoom(tile, sheet, gallery, index, title);
      const frame = classed(tile, "span", "character-gallery-thumb-image");
      frame.setAttribute("aria-busy", "true");
      classed(tile, "span", "character-gallery-thumb-title").textContent = title;
      loadCharacterPortrait(frame, portraitURLs(photo.sources, sheet.ownerDocument, "thumb"), "", {
        failed() { element(frame, "span").textContent = "暂未载入"; },
      });
    });
  }

  function renderCharacterHeadingPortrait(heading, panel) {
    const portrait = panel?.portrait;
    if (!portraitURL(portrait, heading.ownerDocument, "thumb")) return;
    const gallery = panel.gallery || [];
    const photo = gallery[matchingPortrait(gallery, portrait)];
    const frame = heading.ownerDocument.createElement("span");
    frame.className = "character-heading-portrait";
    frame.setAttribute("aria-hidden", "true");
    heading.prepend(frame);
    loadCharacterPortrait(frame, portraitURLs(photo?.sources || [portrait], heading.ownerDocument, "thumb"), "");
  }

  const attributeNames = ["力量", "敏捷", "体质", "智力", "精神"];

  let radarId = 0;

  function statScale(peak) {
    return Math.ceil(Math.max(20, peak) / 5) * 5;
  }

  // 沿用《命定之诗工作台》的五轴等角坐标，五维共用绝对刻度。
  function renderRadarSvg(parent, stats, options = {}) {
    const values = attributeNames.map(name => stats.get(name));
    if (!values.every(Number.isFinite)) return;
    const center = 120, radius = 73;
    const max = statScale(Math.max(...values, Number.isFinite(options.maxScale) ? options.maxScale : 0));
    const gradient = `stat-gold-${++radarId}`;
    const point = (index, ratio) => {
      const angle = -Math.PI / 2 + index * 2 * Math.PI / 5;
      return [(center + Math.cos(angle) * radius * ratio).toFixed(2), (center + Math.sin(angle) * radius * ratio).toFixed(2)];
    };
    const points = ratios => ratios.map((ratio, index) => point(index, ratio).join(",")).join(" ");
    // 自定义数值极大时合并细于一个图形像素的网格，避免无限堆叠。
    const step = Math.ceil(max / (radius * 5)) * 5;
    const ticks = [];
    for (let value = step; value < max; value += step) ticks.push(value);
    ticks.push(max);
    const rings = ticks.map(value =>
      `<polygon class="radar-grid" data-tick="${value}" data-major="${value % 10 === 0 || value === max}" points="${points(values.map(() => value / max))}"/>`).join("");
    const labelEvery = Math.ceil(ticks.length / 8);
    const scaleLabels = ticks.filter((value, index) => value === max ||
      ((index + 1) % labelEvery === 0 && max - value >= max / 9)).map(value =>
      `<text x="129" y="${point(0, value / max)[1]}" dy=".33em">${value}</text>`).join("");
    const marks = Array.from({ length: 40 }, (_, index) =>
      `<path transform="rotate(${index * 9} 120 120)" d="M120 40v${index % 5 ? 2 : 5}"/>`).join("");
    const axes = [], nodes = [], labels = [];
    attributeNames.forEach((name, index) => {
      const [ax, ay] = point(index, 1), [dx, dy] = point(index, Math.max(0, values[index]) / max);
      const [lx, ly] = point(index, 1.41);
      const hook = `data-stat-name="${name}"`;
      axes.push(`<line class="radar-axis" ${hook} x1="120" y1="120" x2="${ax}" y2="${ay}"/>`);
      nodes.push(`<g class="radar-node" ${hook}><circle class="radar-hit" cx="${dx}" cy="${dy}" r="9"/>
        <circle class="radar-dot-halo" cx="${dx}" cy="${dy}" r="5"/><circle class="radar-dot" cx="${dx}" cy="${dy}" r="2.4"/></g>`);
      labels.push(`<g class="radar-label" ${hook}><rect class="radar-hit" x="${lx - 18}" y="${ly - 12}" width="36" height="31"/>
        <text x="${lx}" y="${ly}" text-anchor="middle">${name}<tspan x="${lx}" dy="14">${values[index]}</tspan></text></g>`);
    });
    const description = attributeNames.map((name, index) => name + " " + values[index]).join("，");
    parent.insertAdjacentHTML("beforeend", `<svg class="character-radar" width="240" height="220" viewBox="0 0 240 220" role="img" aria-label="五维属性雷达图，上限 ${max}，${description}">
      <defs><radialGradient id="${gradient}"><stop stop-color="var(--stat-gold)" stop-opacity=".06"/>
      <stop offset="1" stop-color="var(--stat-gold)" stop-opacity=".38"/></radialGradient></defs>
      <g class="radar-orbit"><circle cx="120" cy="120" r="80"/>${marks}</g>
      ${rings}<polygon class="radar-bloom radar-value" fill="url(#${gradient})" points="${points(values.map(v => Math.max(0, v) / max))}"/>
      ${axes.join("")}<g class="radar-scale" aria-hidden="true">${scaleLabels}</g>${nodes.join("")}${labels.join("")}</svg>`);
    if (!parent.classList.contains("character-stat-panel")) linkStatHighlights(parent.lastElementChild);
  }

  function linkStatHighlights(panel) {
    let hovered = "", focused = "";
    function update() {
      const name = hovered || focused;
      panel.querySelectorAll("[data-stat-name]").forEach(node => {
        node.classList.toggle("is-stat-active", node.dataset.statName === name);
      });
    }
    const stat = target => panel.contains(target) ? target?.closest?.("[data-stat-name]")?.dataset.statName || "" : "";
    panel.addEventListener("pointerover", event => { hovered = stat(event.target); update(); });
    panel.addEventListener("pointerout", event => { hovered = stat(event.relatedTarget); update(); });
    panel.addEventListener("focusin", event => { focused = stat(event.target); hovered = ""; update(); });
    panel.addEventListener("focusout", event => { focused = stat(event.relatedTarget); update(); });
  }

  function renderCharacterAttributes(parent, attributes, { build = false } = {}) {
    const fields = new Map((attributes || []).filter(item => item?.value != null && String(item.value).trim())
      .map(item => [item.label, item]));
    const names = attributeNames.filter(name => fields.has(name));
    if (!names.length) return;
    const stats = new Map(names.map(name => [name, Number(fields.get(name).value)]));
    const peak = Math.max(...[...stats.values()].filter(Number.isFinite)), maxScale = statScale(peak);
    const panel = classed(parent, "div", "character-stat-panel" + (build ? " build-panel-attributes" : ""));
    const list = classed(panel, "dl", "character-attributes" + (build ? " build-stat-list" : ""));
    list.setAttribute("aria-label", "五维属性");
    for (const [index, name] of names.entries()) {
      const field = fields.get(name), value = stats.get(name);
      const row = element(list, "div");
      row.tabIndex = 0;
      row.dataset.statName = name;
      row.dataset.statPeak = String(value === peak);
      if (field.key) row.dataset.buildStat = field.key;
      row.style.setProperty("--stat-width", `${Number.isFinite(value) ? Math.max(0, value) / maxScale * 100 : 0}%`);
      row.style.setProperty("--stat-delay", `${index * 40}ms`);
      const title = element(row, "dt");
      const icon = window.MingdingBuild?.attributeIcon(name);
      if (icon) title.append(icon);
      title.append(name);
      if (Number.isFinite(value) && value === peak) {
        const badge = classed(title, "span", "stat-peak-badge");
        badge.textContent = "主";
        badge.setAttribute("aria-label", "主能力值");
        badge.title = "主能力值";
      }
      const number = element(row, "dd");
      classed(number, "span", "stat-track").setAttribute("aria-hidden", "true");
      const reading = classed(number, "span", "stat-reading");
      reading.textContent = field.value;
      if (Number.isFinite(field.base) && Number.isFinite(field.add) && field.base + field.add === value) {
        const detail = classed(reading, "small", "stat-breakdown");
        detail.textContent = `${field.base}+${field.add}`;
        detail.setAttribute("aria-label", `基础 ${field.base}，自由加点 ${field.add}`);
      }
    }
    renderRadarSvg(panel, stats, { maxScale });
    linkStatHighlights(panel);
    return panel;
  }


  function classifyResourceKind(label) {
    const text = String(label ?? "").trim();
    if (/^(?:hp|生命(?:值)?|血量)$/i.test(text) || /\bhp\b/i.test(text)) return "hp";
    if (/^(?:mp|魔力(?:值)?|法力(?:值)?|灵力(?:值)?)$/i.test(text) || /\bmp\b/i.test(text)) return "mp";
    if (/^(?:sp|体力(?:值)?|耐力(?:值)?|精力(?:值)?)$/i.test(text) || /\bsp\b/i.test(text)) return "sp";
    return "other";
  }

  function parseResourceNumber(value) {
    if (value == null) return NaN;
    const text = valueText(value).trim();
    if (!text || text === "—") return NaN;
    return Number(text.replace(/[,，]/gu, ""));
  }

  function hasResourceValue(value) {
    return value != null && valueText(value).trim() !== "";
  }

  function resourceValue(current, max) {
    if (hasResourceValue(current) && hasResourceValue(max)) return `${valueText(current)} / ${valueText(max)}`;
    return hasResourceValue(current) ? valueText(current) : `上限 ${valueText(max)}`;
  }

  function renderCharacterResources(parent, resources) {
    const valid = (resources || []).filter(item => item?.label && (hasResourceValue(item.current) || hasResourceValue(item.max)));
    if (!valid.length) return;
    const list = classed(parent, "dl", "build-resources character-resources");
    list.setAttribute("aria-label", "角色资源");
    for (const item of valid) {
      const kind = classifyResourceKind(item.label);
      const row = classed(list, "div", "build-resource");
      row.dataset.resource = kind;
      const dt = element(row, "dt");
      const costHost = element(dt, "span");
      costHost.dataset.dlcCost = "";
      const tag = classed(costHost, "span", `resource-tag cost-resource resource-${kind}`);
      const icon = classed(tag, "span", "resource-icon");
      icon.setAttribute("aria-hidden", "true");
      icon.innerHTML = `<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" focusable="false">${StudioIcons.body("resource" + kind[0].toUpperCase() + kind.slice(1))}</svg>`;
      classed(tag, "span", "resource-text").textContent = item.label;
      const dd = element(row, "dd");
      dd.append(resourceValue(item.current, item.max));
      const limit = parseResourceNumber(item.max);
      const remaining = parseResourceNumber(item.current);
      const progressValue = !hasResourceValue(item.current)
        ? 100
        : limit > 0 && Number.isFinite(remaining)
          ? Math.max(0, Math.min(100, remaining / limit * 100))
          : !hasResourceValue(item.max) && Number.isFinite(remaining) && remaining > 0
            ? 100
            : 0;
      const track = classed(dd, "progress", "build-resource-track");
      track.max = 100;
      track.value = progressValue;
      track.setAttribute("aria-hidden", "true");
    }
  }

  const PROFILE_COLLAPSE_LIMIT = 90;

  function renderCharacterProfileHighlights(parent, profile) {
    const items = (profile || []).map(item => {
      const label = typeof item?.label === "string" ? item.label.trim() : "";
      const raw = typeof item?.text === "string" ? item.text : valueText(item?.value);
      const text = raw.trim();
      return label && text ? { label, field: item?.field ? String(item.field) : "", text } : null;
    }).filter(Boolean);
    if (!items.length) return;
    const list = classed(parent, "dl", "character-profile-highlights");
    list.dataset.characterProfileHighlights = "";
    list.setAttribute("aria-label", "角色设定摘要");
    for (const item of items) {
      const row = classed(list, "div", "character-profile-row");
      if (item.field) row.dataset.profileField = item.field;
      element(row, "dt").textContent = item.label;
      const dd = element(row, "dd");
      const copy = classed(dd, "span", "character-profile-text");
      copy.textContent = item.text;
      const needsToggle = Array.from(item.text).length > PROFILE_COLLAPSE_LIMIT || item.text.split(/\r?\n/u).length > 3;
      if (needsToggle) {
        row.dataset.collapsible = "true";
        row.dataset.expanded = "false";
        const toggle = classed(dd, "button", "character-profile-toggle");
        toggle.type = "button";
        toggle.dataset.profileToggle = "";
        toggle.setAttribute("aria-expanded", "false");
        toggle.textContent = "展开";
        toggle.addEventListener("click", () => {
          const expanded = row.dataset.expanded !== "true";
          row.dataset.expanded = String(expanded);
          toggle.setAttribute("aria-expanded", String(expanded));
          toggle.textContent = expanded ? "收起" : "展开";
        });
      }
    }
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
    if (typeof window.MingdingBuild?.parsePersonalityCode === "function") {
      return window.MingdingBuild.parsePersonalityCode(input);
    }
    const raw = typeof input === "string" ? input.trim() : "";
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

  function extractCharacterPersonality(panel, facts) {
    const candidates = [
      facts?.personalityCode,
      facts?.personality_code,
      panel?.personalityCode,
      panel?.personality_code,
      facts?.build?.personalityCode,
      facts?.build?.personality_code,
      facts?.build?.plans?.[0]?.personalityCode,
      facts?.build?.plans?.[0]?.personality_code,
      facts?.personality,
      facts?.["性格码"],
      facts?.quote,
    ];
    for (const item of facts?.identity || []) {
      candidates.push(valueText(item?.value), item?.text);
    }
    for (const item of facts?.profile || []) {
      candidates.push(item?.text, valueText(item?.value));
    }
    for (const candidate of candidates) {
      const parsed = parsePersonalityCode(candidate);
      if (parsed) return parsed;
    }
    return null;
  }

  function renderCharacterPersonality(parent, rawOrParsed) {
    const parsed = rawOrParsed && typeof rawOrParsed === "object" && rawOrParsed.code && rawOrParsed.shortSummary
      ? rawOrParsed
      : parsePersonalityCode(rawOrParsed);
    if (!parsed) return null;
    const box = classed(parent, "div", "build-personality-badge character-personality-badge");
    box.dataset.personalityCode = parsed.code;
    box.title = parsed.fullSummary;
    box.setAttribute("aria-label", `性格码 ${parsed.code}：${parsed.shortSummary}`);
    classed(box, "span", "build-personality-label").textContent = "性格码";
    classed(box, "code", "build-personality-code").textContent = parsed.code;
    const sep = classed(box, "span", "build-personality-sep");
    sep.setAttribute("aria-hidden", "true");
    sep.textContent = "·";
    classed(box, "span", "build-personality-summary").textContent = parsed.shortSummary;
    return box;
  }

  function renderCharacterOverview(container, panel, { id, facts }, options = {}) {
    const sheet = classed(container, "div", "character-sheet");
    const targetKey = options?.targetKey || panel?.sourceRef || panel?.source?.refId || "";
    const characterName = options?.characterName || panel?.characterName || "";
    const doc = sheet.ownerDocument;
    const content = classed(sheet, "div", "character-sheet-body");

    async function handleSaved(result) {
      options?.onSaved?.(result);
      if (!sheet.isConnected) return;
      const state = result?.normalized || normalizeOverridePayload(result);
      let nextMedia = overrideToPanelMedia(state, characterName);
      if (!nextMedia && panel?.source?.refId) {
        try {
          const url = portraitApiURL(`/api/studio/character-panel?refId=${encodeURIComponent(panel.source.refId)}`, doc);
          const fresh = await fetch(url).then(res => res.ok ? res.json() : null);
          if (fresh?.available) {
            nextMedia = { portrait: fresh.portrait || null, gallery: fresh.gallery || [] };
          }
        } catch { /* 无法拉取默认立绘时保持清空回退 */ }
      }
      panel.portrait = nextMedia?.portrait || null;
      panel.gallery = nextMedia?.gallery || [];
      paintMedia();
      const headingPortrait = doc.querySelector(".character-page-heading h1 .character-heading-portrait");
      const heading = headingPortrait?.parentElement;
      if (headingPortrait && heading) {
        headingPortrait.remove();
        if (panel.portrait) renderCharacterHeadingPortrait(heading, panel);
      }
    }

    const manager = targetKey ? { targetKey, onSaved: handleSaved } : null;

    function paintMedia() {
      sheet.querySelector(":scope > .character-portrait")?.remove();
      sheet.querySelector(":scope > .character-gallery")?.remove();
      content.querySelector(":scope > .character-portrait-empty-bar")?.remove();
      sheet.classList.remove("has-portrait");
      const gallery = (panel.gallery || []).filter(photo => photo.sources?.some(source => portraitURL(source, doc, "full")));
      const main = characterPortrait(sheet, panel.portrait, characterName, gallery, manager);
      const figure = sheet.querySelector(":scope > .character-portrait");
      if (figure) sheet.prepend(figure);
      else if (manager?.targetKey) {
        const barEl = doc.createElement("div");
        barEl.className = "character-portrait-empty-bar";
        const btn = classed(barEl, "button", "character-portrait-manage-empty");
        btn.type = "button";
        btn.setAttribute("aria-haspopup", "dialog");
        btn.innerHTML = `${portraitManageIcon}<span>添加 / 管理立绘</span>`;
        btn.addEventListener("click", () => openPortraitManager({
          targetKey: manager.targetKey,
          characterName,
          onSaved: manager.onSaved,
          trigger: btn,
        }));
        content.prepend(barEl);
      }
      renderCharacterGallery(sheet, gallery, main);
    }

    addFacts(content, facts.identity, "character-identity", "身份与状态");
    const personality = extractCharacterPersonality(panel, facts);
    if (personality) renderCharacterPersonality(content, personality);
    if (facts.quote?.trim()) {
      const quote = classed(content, "blockquote", "character-quote");
      classed(quote, "p", "character-detail-label").textContent = id === "save" ? "心里话" : "登场原话";
      classed(quote, "p", "character-copy").textContent = facts.quote;
    }
    renderCharacterAttributes(content, facts.attributes);
    renderCharacterResources(content, facts.resources);
    paintMedia();
  }

  function skillFor(skills, request) {
    const matches = (skills || []).filter(skill => skill.name === request);
    return matches.length === 1 ? matches[0] : null;
  }

  function characterProfileField(profile, request) {
    const matches = profile.filter(item => item.label === request || item.field === request);
    return matches.length === 1 ? matches[0] : null;
  }

  function renderCharacterProfile(container, profile, selected) {
    const contents = classed(container, "div", "character-profile");
    const clipboard = contents.ownerDocument.defaultView.navigator.clipboard;
    if (clipboard?.writeText) {
      const tools = classed(contents, "div", "character-profile-tools");
      const copy = element(tools, "button");
      copy.type = "button";
      copy.textContent = "复制档案文字";
      const status = classed(tools, "p", "source-reader-note");
      status.setAttribute("role", "status");
      copy.addEventListener("click", async () => {
        try {
          await clipboard.writeText(profile.map(({ label, text }) => `${label}\n${text}`).join("\n\n"));
          status.textContent = "已复制档案文字。";
        } catch {
          status.textContent = "当前窗口无法复制。可选中文字后手动复制。";
        }
      });
    }
    let target;
    let profilePersonality = null;
    for (const item of profile) {
      if (!profilePersonality) profilePersonality = parsePersonalityCode(item?.text);
    }
    if (profilePersonality) renderCharacterPersonality(contents, profilePersonality);
    for (const item of profile) {
      const section = classed(contents, "section", "character-profile-section");
      const title = element(section, "h2");
      title.textContent = item.label;
      classed(section, "p", "character-copy").textContent = item.text;
      if (item === selected) target = title;
    }
    focusHeading(target);
  }

  function renderCharacterSkills(container, skills, request, equipment) {
    const book = classed(container, "div", "character-skills");
    const selected = skillFor(skills, request);
    let target;
    for (const skill of skills) {
      book.insertAdjacentHTML("beforeend", window.MingdingBuild.renderSkill(skill, { headingLevel: 2, className: "character-skill" }));
      const heading = book.lastElementChild.querySelector("h2");
      if (skill === selected) target = heading;
    }
    book.insertAdjacentHTML("beforeend", window.MingdingBuild.renderEquipment(equipment, { headingLevel: 2 }));
    focusHeading(target);
  }

  function bindSourceNavigation(root, redraw, options = {}) {
    const view = root.ownerDocument.defaultView;
    const signal = options?.signal;
    const listenerOpts = signal ? { signal } : undefined;
    const initial = new URL(view.location.href);
    const sourceKeys = ["sourceRef", "dossier", "branch", "saveRef", "swipe"];
    const matches = url => url.origin === initial.origin && url.pathname === initial.pathname
      && sourceKeys.every(key => initial.searchParams.get(key) === url.searchParams.get(key));
    const focusCurrentTab = () => root.querySelector('.source-mode[aria-current="page"]')?.focus({ preventScroll: true });
    root.addEventListener("click", event => {
      if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      const link = event.target.closest("a[data-source-nav][href]");
      if (!link || link.hasAttribute("download") || (link.target && link.target !== "_self")) return;
      const target = new URL(link.href);
      if (!matches(target)) return;
      event.preventDefault();
      if (target.href === view.location.href) return;
      const focused = root.ownerDocument.activeElement === link;
      view.history.pushState(null, "", target);
      redraw(target.searchParams);
      if (focused && root.ownerDocument.activeElement === root.ownerDocument.body) focusCurrentTab();
    }, listenerOpts);
    view.addEventListener("popstate", () => {
      const target = new URL(view.location.href);
      if (matches(target)) redraw(target.searchParams);
    }, listenerOpts);
  }

  window.StudioReader = Object.freeze({ render, isWorldbookReference, normalizeReadingView, readingNote, renderReading, attachFloatingToc,
    applyChangedSections, focusHeading, openRequestedSection,
    verifiedCharacterPanel, hasCharacterFacts, shownCharacterEdition, characterReadingLinks, characterReadingRequest, renderCharacterOverview,
    renderCharacterHeadingPortrait, loadPortraitImage, bindSourceNavigation, skillFor, renderCharacterSkills, characterProfileField,
    renderCharacterProfile, renderCharacterAttributes, renderCharacterResources, renderRadarSvg, openPortraitManager, openPortraitViewer,
    parsePersonalityCode, renderCharacterPersonality });
})();
