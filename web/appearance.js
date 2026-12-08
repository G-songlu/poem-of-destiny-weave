"use strict";

(() => {
  const key = "mingding-appearance";
  const fontKey = "mingding-font";
  const motionKey = "mingding-motion";
  const root = document.documentElement;
  const media = window.matchMedia("(prefers-color-scheme: dark)");
  const motionMedia = window.matchMedia("(prefers-reduced-motion: reduce)");
  const modes = ["system", "day", "night"];
  const labels = { day: "日间", night: "夜间" };
  const normalize = value => modes.includes(value) ? value : "system";
  const normalizeMotion = value => (value === "full" || value === "reduced") ? value : null;
  let mode = "system";
  let font = "serif";
  let storedMotion = null;
  let systemTheme = media.matches ? "night" : "day";
  let systemMotion = motionMedia.matches ? "reduced" : "full";
  try { mode = normalize(window.localStorage.getItem(key)); } catch { /* Embedded storage can be unavailable. */ }
  try { if (window.localStorage.getItem(fontKey) === "sans") font = "sans"; } catch { /* Use the local default. */ }
  try { storedMotion = normalizeMotion(window.localStorage.getItem(motionKey)); } catch { /* Follow system motion preference. */ }

  const nextMode = () => (mode === "system" ? systemTheme : mode) === "night" ? "day" : "night";
  const effectiveMotion = () => storedMotion || systemMotion;

  function apply() {
    const effective = mode === "system" ? systemTheme : mode;
    const motion = effectiveMotion();
    const reduced = motion === "reduced";
    root.dataset.theme = effective;
    root.dataset.themeMode = mode;
    root.dataset.font = font;
    root.dataset.motion = motion;
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", effective === "night" ? "#090d1b" : "#f6f1e7");
    for (const button of document.querySelectorAll("[data-theme-toggle]")) {
      button.innerHTML = `${window.StudioIcons?.icon(effective, 16) || ""}<span>${labels[effective]}</span>`;
      button.setAttribute("aria-label", `主题：${labels[effective]}，切换到${labels[nextMode()]}主题`);
    }
    for (const button of document.querySelectorAll("[data-font-toggle]")) {
      const current = font === "serif" ? "典籍衬线" : "清晰无衬线";
      const next = font === "serif" ? "清晰无衬线" : "典籍衬线";
      button.textContent = current;
      button.title = button.ariaLabel = `字体：${current}，切换到${next}`;
    }
    for (const button of document.querySelectorAll("[data-motion-toggle]")) {
      const compact = button.classList.contains("desktop-motion-toggle");
      const icon = window.StudioIcons?.icon(reduced ? "motionOff" : "motion", 16) || "";
      const caption = compact ? (reduced ? "静谧" : "动效") : (reduced ? "低动态模式" : "仪式动效");
      button.innerHTML = `${icon}<span>${caption}</span>`;
      button.setAttribute("aria-pressed", String(reduced));
      const label = reduced ? "当前为低动态模式，点击恢复仪式动效" : "当前为仪式动效，点击切换低动态模式";
      button.title = label;
      button.setAttribute("aria-label", label);
    }
  }

  function systemChanged(event) {
    systemTheme = event.matches ? "night" : "day";
    apply();
  }

  function motionSystemChanged(event) {
    systemMotion = event.matches ? "reduced" : "full";
    apply();
  }

  if (typeof media.addEventListener === "function") media.addEventListener("change", systemChanged);
  else media.addListener(systemChanged);

  if (typeof motionMedia.addEventListener === "function") motionMedia.addEventListener("change", motionSystemChanged);
  else if (typeof motionMedia.addListener === "function") motionMedia.addListener(motionSystemChanged);

  window.MingdingAppearance = Object.freeze({
    setHostTheme(theme) {
      if (theme !== "light" && theme !== "dark") return;
      systemTheme = theme === "dark" ? "night" : "day";
      apply();
    },
    getMotion() {
      return effectiveMotion();
    },
  });

  apply();
  document.addEventListener("DOMContentLoaded", () => {
    apply();
    const header = document.querySelector(".masthead");
    if (!header) return;
    const measure = () => root.style.setProperty("--measured-header", `${header.offsetHeight}px`);
    measure();
    if (typeof ResizeObserver === "function") new ResizeObserver(measure).observe(header);
  });
  document.addEventListener("click", event => {
    if (event.target.closest?.("[data-font-toggle]")) {
      font = font === "serif" ? "sans" : "serif";
      try { window.localStorage.setItem(fontKey, font); } catch { /* Keep the choice for this page. */ }
      apply();
      return;
    }
    if (event.target.closest?.("[data-motion-toggle]")) {
      storedMotion = effectiveMotion() === "reduced" ? "full" : "reduced";
      try { window.localStorage.setItem(motionKey, storedMotion); } catch { /* Keep the choice for this page. */ }
      apply();
      return;
    }
    if (!event.target.closest?.("[data-theme-toggle]")) return;
    mode = nextMode();
    try { window.localStorage.setItem(key, mode); } catch { /* Keep the choice for this page. */ }
    apply();
  });
  window.addEventListener("storage", event => {
    if (event.key !== key && event.key !== fontKey && event.key !== motionKey && event.key !== null) return;
    if (event.key === key || event.key === null) mode = normalize(event.newValue);
    if (event.key === fontKey || event.key === null) font = event.newValue === "sans" ? "sans" : "serif";
    if (event.key === motionKey || event.key === null) storedMotion = normalizeMotion(event.newValue);
    apply();
  });
})();
