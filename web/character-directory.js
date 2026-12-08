(function () {
  "use strict";

  const letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ#";
  const tierOrdinals = "一二三四五六七";
  const tierNames = ["普通", "中坚", "精英", "史诗", "传说", "神话", "神祇"];
  const sources = [["all", "全部"], ["original", "原创"], ["dlc", "DLC"]];
  const tavernIconSvg = StudioIcons.icon("tavern", 18);

  function searchable(value) {
    return String(value || "").normalize("NFKC").toLocaleLowerCase("zh-CN");
  }

  function initialFor(value) {
    return /^[A-Z]$/.test(value) ? value : "#";
  }

  const original = row => row.originKind === "local" || row.ownership === "original";

  function tierLabel(tier) {
    if (!Number.isInteger(tier) || tier < 1 || tier > tierNames.length) return "";
    return `第${tierOrdinals[tier - 1]}层级 · ${tierNames[tier - 1]}`;
  }

  function posterAttributes(character) {
    const tier = character.lifeTier;
    const isOriginal = original(character);
    const displayName = cleanCharacterName(character);
    const tierText = tierLabel(tier);
    const originText = isOriginal ? "我的原创" : (character.sourceName || character.sourceLabel || "已安装 DLC");
    const attrs = [`data-origin="${isOriginal ? "local" : "dlc"}"`];
    if (tierText) attrs.push(`data-life-tier="${tier}"`);
    const aria = [displayName, tierText, originText].filter(Boolean).join("，");
    if (aria) attrs.push(`aria-label="${esc(aria)}"`);
    return attrs.join(" ");
  }

  function originalMark() {
    return "";
  }

  function cleanCharacterName(row) {
    const title = row.name || row.title || "";
    const suffix = title.match(/\s*[（(]([^()（）]+)[)）]\s*$/u);
    if (!suffix || !suffix.index) return title;
    const note = suffix[1].normalize("NFKC").trim();
    const sources = [row.author, row.sourceLabel, row.sourceName].filter(Boolean)
      .map(value => value.normalize("NFKC").trim());
    const credits = note.split(/[,、·]/u);
    const isOfficialNote = String(row.sourceRef || "").startsWith("official_worldbook:") || row.sourceLabel === "官方世界书";
    const looksLikeComment = /[-:：|，,「」]/u.test(note) || note.length >= 10;
    return (isOfficialNote || looksLikeComment || credits.some(value => sources.includes(value.trim())))
      ? title.slice(0, suffix.index).trim()
      : title;
  }

  const reviewLabels = { green: "合规", yellow: "提醒", red: "越界" };

  function complianceLamp(character) {
    const level = character.complianceLevel ?? character.reviewLevel ?? character.completeness?.combat?.level;
    if (!Object.hasOwn(reviewLabels, level)) return "";
    const label = reviewLabels[level];
    return `<span class="cabinet-build-lamp" data-review-level="${level}" title="协议审阅：${label}" aria-label="协议审阅：${label}"><i aria-hidden="true"></i>${label}</span>`;
  }

  function tierBadge(character) {
    const tier = typeof character === "number" ? character : character?.lifeTier;
    if (!Number.isInteger(tier) || tier < 1 || tier > tierNames.length) return "";
    return `<span class="gallery-tier-chip" data-life-tier="${tier}">第${tierOrdinals[tier - 1]}阶 · ${tierNames[tier - 1]}</span>`;
  }

  function posterArt(character) {
    const portrait = /^[a-f0-9]{64}$/.test(character.portraitKey || "");
    return `<span class="gallery-art" aria-hidden="true">
      <svg class="gallery-astrolabe" width="108" height="108" viewBox="0 0 108 108" fill="none" focusable="false" aria-hidden="true">
        <circle cx="54" cy="54" r="46" opacity=".26"/><circle cx="54" cy="54" r="39" stroke-dasharray="1 5" opacity=".62"/>
        <circle cx="54" cy="54" r="31" opacity=".32"/><circle cx="54" cy="54" r="17" opacity=".54"/>
        <ellipse cx="54" cy="54" rx="50" ry="23" transform="rotate(-32 54 54)" opacity=".62"/>
        <path d="M54 6v12m0 72v12M6 54h12m72 0h12M26 26l7 7m42 42 7 7m0-56-7 7M33 75l-7 7" opacity=".48"/>
        <path d="M54 32l4 17 18 5-18 5-4 17-4-17-18-5 18-5Z" fill="currentColor" fill-opacity=".16"/>
        <circle cx="54" cy="54" r="2" fill="currentColor"/>
      </svg>
      ${portrait ? `<img alt="" decoding="async" data-gallery-portrait="${character.portraitKey}" data-gallery-original="${esc(character.portraitUrl)}">` : ""}
    </span>`;
  }

  function watchPortraits() {
    function load(image) {
      const key = image.dataset.galleryPortrait;
      if (!key) return;
      observer?.unobserve(image);
      delete image.dataset.galleryPortrait;
      image.addEventListener("load", () => { if (image.parentElement) image.parentElement.dataset.loaded = "true"; }, { once: true });
      StudioReader.loadPortraitImage(image, `/api/studio/portrait?key=${key}&variant=card`,
        image.dataset.galleryOriginal, () => image.remove());
    }
    const observer = typeof IntersectionObserver === "function" ? new IntersectionObserver(entries => {
      for (const entry of entries) if (entry.isIntersecting && entry.target.isConnected) load(entry.target);
    }, { rootMargin: "480px 0px" }) : null;

    return root => {
      observer?.disconnect();
      if (!root) return;
      for (const [index, image] of [...root.querySelectorAll(".gallery-art img")].entries()) {
        if (!image.dataset.galleryPortrait) continue;
        if (index < 6) image.fetchPriority = "high";
        if (observer) observer.observe(image);
        else load(image);
      }
    };
  }

  function createSection({ key, title, icon = "", sectionClass = "", gridClass = "", countId = "", originalSort = false, originFilter = false, collapseWhenEmpty = false, onCount }) {
    const section = document.createElement("section");
    section.className = `gallery-section ${sectionClass}`;
    section.dataset.gallerySection = key;
    const id = `gallery-${key}`;
    section.setAttribute("aria-labelledby", `${id}-title`);
    const originMarkup = originFilter ? `<div class="character-directory-filters gallery-origin-filters" role="group" aria-label="${esc(title)}归属筛选" data-origin-filter="${esc(key)}">
        ${sources.map(([value, label]) => `<button type="button" value="${value}" data-origin-value="${value}" aria-pressed="${value === "all" ? "true" : "false"}">${label}</button>`).join("")}
      </div>` : "";
    section.innerHTML = `<header class="gallery-section-heading">
      <h2 id="${id}-title"><button type="button" data-gallery-toggle="section" aria-controls="${id}-content" aria-expanded="true">
        <span class="gallery-chevron" aria-hidden="true"></span>${icon}<span>${esc(title)}</span>
        <span class="gallery-section-count"${countId ? ` id="${countId}"` : ""} aria-live="polite"></span>
      </button></h2>
      <div class="gallery-section-actions">
        ${originMarkup}
        ${originalSort ? '<button type="button" class="gallery-priority" aria-pressed="true">原创优先</button>' : ""}
        <button type="button" data-gallery-toggle="index" aria-label="${esc(title)}的首字母索引" aria-controls="${id}-index" aria-expanded="true">
          索引 <span class="gallery-chevron" aria-hidden="true"></span>
        </button>
      </div>
    </header>
    <div id="${id}-content" class="gallery-section-content" data-expanded="true"><div>
      <div id="${id}-index" class="gallery-index-content" data-expanded="true"><div>
        <div class="gallery-index character-directory-index" role="group" aria-label="${key === "tavern" ? "角色名拼音首字母" : `${esc(title)}的拼音首字母`}">
          ${Array.from(letters, letter => `<button type="button" data-initial="${letter}" aria-pressed="false"${letter === "#" ? ' aria-label="其他首字符"' : ""}>${letter}</button>`).join("")}
        </div>
      </div></div>
      <div class="gallery-grid ${gridClass}"></div>
    </div></div>`;
    const grid = section.querySelector(".gallery-grid");
    const count = section.querySelector(".gallery-section-count");
    const content = section.querySelector(".gallery-section-content");
    const indexContent = section.querySelector(".gallery-index-content");
    const choices = [...section.querySelectorAll("[data-initial]")];
    const originButtons = [...section.querySelectorAll("[data-origin-value]")];
    const actionsBar = section.querySelector(".gallery-section-actions");
    const sectionButton = section.querySelector('[data-gallery-toggle="section"]');
    const eagerPortraits = watchPortraits();
    const priority = section.querySelector(".gallery-priority");
    const indexButton = section.querySelector('[data-gallery-toggle="index"]');
    const separator = document.createElement("div");
    separator.className = "gallery-divider";
    separator.textContent = "DLC";
    let preferOriginal = localStorage.getItem("mingding.gallery.originalFirst") !== "off";
    let indexInitialized = false;
    let sectionInitialized = false;
    let userToggledSection = false;
    let autoExpandedForSearch = false;
    const empty = document.createElement("p");
    empty.className = "quiet gallery-empty";
    let selected = "";
    let selectedOrigin = "all";
    let available = new Set();
    let rows = [];

    function isSectionExpanded() {
      return sectionButton.getAttribute("aria-expanded") !== "false";
    }

    function setSectionExpanded(expanded, syncPortraits = true) {
      sectionButton.setAttribute("aria-expanded", String(expanded));
      content.dataset.expanded = String(expanded);
      content.inert = !expanded;
      if (actionsBar) actionsBar.hidden = !expanded;
      if (syncPortraits) eagerPortraits(expanded && !section.hidden ? grid : null);
    }

    function refresh() {
      const originFiltered = rows.filter(row => selectedOrigin === "all" || (row.original ? "original" : "dlc") === selectedOrigin);
      available = new Set(originFiltered.map(row => row.initial));
      if (!available.has(selected)) selected = "";
      const visible = originFiltered.filter(row => !selected || row.initial === selected);
      if (priority) {
        priority.setAttribute("aria-pressed", String(preferOriginal));
        visible.sort((a, b) => (preferOriginal && Number(b.original) - Number(a.original)) ||
          a.initial.localeCompare(b.initial) || a.name.localeCompare(b.name, "zh-CN"));
      }
      for (const button of originButtons) {
        button.setAttribute("aria-pressed", String(button.dataset.originValue === selectedOrigin));
      }
      for (const choice of choices) {
        const letter = choice.dataset.initial;
        choice.disabled = !available.has(letter);
        choice.hidden = letter === "#" && choice.disabled;
        choice.setAttribute("aria-pressed", String(letter === selected));
      }
      count.textContent = visible.length;
      const cards = visible.map(row => row.card);
      const split = priority && preferOriginal && selectedOrigin === "all" ? visible.findIndex(row => !row.original) : -1;
      if (split > 0) cards.splice(split, 0, separator);
      grid.replaceChildren(...(cards.length ? cards : [empty]));
      eagerPortraits(content.inert || section.hidden ? null : grid);
      onCount?.(visible.length);
    }

    priority?.addEventListener("click", () => {
      preferOriginal = !preferOriginal;
      localStorage.setItem("mingding.gallery.originalFirst", preferOriginal ? "on" : "off");
      refresh();
    });
    for (const button of originButtons) {
      button.addEventListener("click", () => {
        selectedOrigin = button.dataset.originValue || "all";
        refresh();
      });
    }
    for (const button of section.querySelectorAll("[data-gallery-toggle]")) {
      const entireSection = button.dataset.galleryToggle === "section";
      const target = entireSection ? content : indexContent;
      button.addEventListener("click", () => {
        const expanded = button.getAttribute("aria-expanded") === "false";
        if (entireSection) {
          userToggledSection = true;
          autoExpandedForSearch = false;
          setSectionExpanded(expanded);
        } else {
          button.setAttribute("aria-expanded", String(expanded));
          target.dataset.expanded = String(expanded);
          target.inert = !expanded;
        }
      });
    }
    for (const choice of choices) choice.addEventListener("click", () => {
      selected = selected === choice.dataset.initial ? "" : choice.dataset.initial;
      refresh();
    });

    function update(items, renderCard, emptyMessage, { searching = false } = {}) {
      const template = document.createElement("template");
      template.innerHTML = items.map(renderCard).join("");
      rows = [...template.content.children].map((card, index) => {
        const record = items[index].item || items[index];
        return { card, initial: initialFor(items[index].initial), original: original(record), name: record.name || record.title || "" };
      });
      if (!indexInitialized) {
        indexInitialized = true;
        const expanded = items.length >= 8;
        indexButton.setAttribute("aria-expanded", String(expanded));
        indexContent.dataset.expanded = String(expanded);
        indexContent.inert = !expanded;
      }
      if (collapseWhenEmpty && !sectionInitialized) {
        sectionInitialized = true;
        setSectionExpanded(items.length > 0, false);
      } else if (searching) {
        if (items.length > 0 && !isSectionExpanded()) {
          autoExpandedForSearch = true;
          setSectionExpanded(true, false);
        }
      } else if (autoExpandedForSearch) {
        autoExpandedForSearch = false;
        if (userToggledSection || (collapseWhenEmpty && items.length === 0)) {
          setSectionExpanded(false, false);
        }
      } else if (collapseWhenEmpty && !userToggledSection) {
        setSectionExpanded(items.length > 0, false);
      }
      empty.textContent = emptyMessage;
      refresh();
    }
    function addTools(...tools) {
      content.firstElementChild.prepend(...tools.filter(Boolean));
    }
    function setOrigin(value) {
      selectedOrigin = value || "all";
      refresh();
    }
    return { section, grid, update, addTools, setOrigin };
  }

  function installedCard(character) {
    const url = new URLSearchParams({ sourceRef: character.sourceRef });
    return `<a class="gallery-poster character-directory-card" href="/?${esc(url)}" ${posterAttributes(character)}>
      ${posterArt(character)}
      ${tierBadge(character)}
      ${complianceLamp(character)}
      <span class="gallery-caption character-directory-label">
        <strong class="gallery-name character-directory-name" title="${esc(character.name)}">${esc(cleanCharacterName(character))}</strong>
        ${character.subtitle ? `<span class="gallery-subtitle character-directory-subtitle" title="${esc(character.subtitle)}">${esc(character.subtitle)}</span>` : ""}
        ${character.hasLinkedDossier ? '<span class="catalog-status" data-status="editing">有修订稿</span>' : ""}
      </span>
    </a>`;
  }

  function render(body, directory, { searchInput = null } = {}) {
    let characters = (Array.isArray(directory?.characters) ? directory.characters : [])
      .filter(row => typeof row?.name === "string" && row.name && StudioReader.isWorldbookReference(row.sourceRef))
      .map(row => {
        const source = original(row) ? "原创" : row.sourceName || row.sourceLabel;
        const displaySource = source?.match(/《[^》]+》\s*$/u)?.[0].trim() || source;
        return {
          ...row,
          subtitle: [displaySource, row.author].filter(Boolean).join(" · "),
          terms: searchable([
            row.name, row.title, row.tagline, row.summary, row.description,
            row.author, row.sourceName, row.sourceLabel, row.sourceFile, row.worldbook,
            source, original(row) ? "我的原创" : "DLC",
            ...(Array.isArray(row.keywords) ? row.keywords : []),
          ].filter(Boolean).join(" ")),
        };
      });
    body.removeAttribute("aria-busy");
    const gallery = createSection({
      key: "installed", title: "酒馆现装角色", icon: tavernIconSvg, sectionClass: "character-directory-group",
      originalSort: true, originFilter: true,
      gridClass: "character-directory-grid character-directory-results",
    });
    if (!characters.length) {
      body.replaceChildren(gallery.section);
      gallery.update([], installedCard, directory ? "本机酒馆来源暂未发现可直达的角色。" : "暂时无法读取酒馆现装角色。");
      return { enrich() {} };
    }
    let search = searchInput;
    if (!search) {
      const controls = document.createElement("div");
      controls.className = "character-directory-controls";
      controls.innerHTML = `<div class="character-directory-tools">
        <label class="character-directory-search"><span>查找角色</span>
          <input type="search" placeholder="角色名、作者或来源" autocomplete="off">
        </label>
      </div>`;
      gallery.addTools(controls);
      search = controls.querySelector("input");
    }
    body.replaceChildren(gallery.section);
    const refresh = () => {
      const terms = searchable(search.value).trim().split(/\s+/u).filter(Boolean);
      const matching = characters.filter(row => terms.every(term => row.terms.includes(term)));
      gallery.update(matching, installedCard, "没有匹配的角色。", { searching: terms.length > 0 });
    };
    search.addEventListener("input", refresh);
    refresh();
    return {
      enrich(metaByRef, linkedRefs) {
        if (!metaByRef && !linkedRefs) return;
        characters = characters.map(row => {
          const meta = metaByRef?.get(row.sourceRef);
          const hasLinked = linkedRefs?.has(row.sourceRef);
          return {
            ...row,
            ...(meta?.complianceLevel ? { complianceLevel: row.complianceLevel || meta.complianceLevel } : {}),
            ...(Number.isInteger(meta?.lifeTier) && !Number.isInteger(row.lifeTier) ? { lifeTier: meta.lifeTier } : {}),
            ...(hasLinked ? { hasLinkedDossier: true } : {}),
          };
        });
        refresh();
      },
    };
  }

  window.MingdingCharacterDirectory = Object.freeze({ render, createSection, posterAttributes, posterArt, tierBadge, tierLabel, complianceLamp, original, originalMark, cleanCharacterName });
})();
