/* One active view, one filesystem poll. A view rechecks canCommit after its reads. */
(() => {
  "use strict";
  let active;
  const textField = 'textarea:not([readonly]),input:not([readonly]):not([type]),input[type=text]:not([readonly]),[contenteditable=true]';
  const editingDialogs = () => [...document.querySelectorAll("dialog[open]")].filter(dialog =>
    !dialog.matches(".cabinet-sheet, .codex-sheet-dialog, [data-codex-sheet]") && dialog.querySelector(textField + ", form, input[type=file]"));
  function fieldValue(node) {
    return node.isContentEditable ? node.textContent : node.value;
  }
  function activeScrollHost() {
    const sheetHost = window.CodexSheet?.isOpen?.() ? window.CodexSheet.getScrollHost?.() : null;
    if (sheetHost && sheetHost.isConnected) return sheetHost;
    const focusHost = window.CodexFocusFrame?.isActive?.() ? window.CodexFocusFrame.getScrollHost?.() : null;
    if (focusHost && focusHost.isConnected) return focusHost;
    return null;
  }
  function dirty(w) {
    for (const [node, initial] of w.inputs) {
      if (!node.isConnected || fieldValue(node) === initial) w.inputs.delete(node);
    }
    return w.options.isDirty?.() ||
      Boolean(window.CodexSheet?.isOpen?.() && window.CodexSheet.isDirty?.()) ||
      Boolean(window.CodexFocusFrame?.isActive?.() && window.CodexFocusFrame.isDirty?.()) ||
      editingDialogs().length > 0 ||
      !!document.querySelector(".sheet-edit") ||
      [...w.inputs.keys()].some(node => !node.closest("dialog:not([open])"));
  }
  function positionNotice(box) {
    const host = [...document.querySelectorAll("dialog[open]")].pop() || document.body;
    // Keep the buttons inside the modal's interactive subtree. A manual popover
    // escapes the dialog's backdrop-filter containing block and overflow clip.
    if (typeof box.showPopover === "function") {
      box.popover = "manual";
      if (box.parentNode !== host) host.append(box);
      if (!box.matches(":popover-open")) box.showPopover();
    } else {
      box.toggleAttribute("data-sync-inline", host !== document.body);
      if (box.parentNode !== host) host.prepend(box);
    }
  }
  function notice(w, conflict) {
    const box = w.notice || document.createElement("aside");
    clearTimeout(w.noticeTimer);
    box.className = "studio-sync-notice" + (conflict ? " studio-sync-conflict" : "");
    box.setAttribute("role", conflict ? "alert" : "status");
    box.replaceChildren();
    const label = document.createElement("strong");
    label.textContent = conflict ? "检测到聊天助手或另一窗口刚刚更新了本页内容" : "已同步聊天助手的最新修改";
    box.append(label);
    if (conflict) {
      for (const [text, handler] of [
        ["载入最新内容", () => {
          // Keep the old draft until the guarded data read succeeds.
          w.notice?.querySelector("strong")?.replaceChildren("正在载入最新内容…");
          w.force = {edits:w.edits, url:location.href, dialogs:editingDialogs()};
          w.retry = w.busy;
          check(w);
        }],
        ["暂不刷新，继续编辑", () => {
          w.epoch++;
          w.force = null;
          w.pending = null;
          w.silent = false;
          box.remove();
        }],
      ]) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "studio-action";
        button.textContent = text;
        button.onclick = handler;
        box.append(button);
      }
    } else w.noticeTimer = setTimeout(() => box.remove(), 2500);
    positionNotice(box);
    w.notice = box;
  }
  async function read(w) {
    const params = new URLSearchParams({scopes: w.options.scopes.join(",")});
    if (w.options.id) params.set("id", w.options.id);
    const response = await fetch("/api/studio/sync-stamp?" + params, {cache:"no-store", signal:w.life.signal});
    if (!response.ok) throw new Error("暂时无法读取修改时间");
    return (await response.json()).scopes;
  }
  function accept(w, next, ignored = []) {
    if (w.baseline && Object.keys(next).some(scope => !ignored.includes(scope) && w.baseline[scope] !== next[scope])) {
      w.pending = true;
      w.silent = false;
    }
    w.baseline = next;
  }
  async function check(w) {
    if (active !== w || document.hidden || w.writes) return;
    if (w.busy) return;
    w.busy = true;
    const epoch = w.epoch;
    try {
      const stamps = await read(w);
      if (active !== w || epoch !== w.epoch || document.hidden) return;
      accept(w, stamps);
      if (!w.pending && !w.silent) return;
      if (!w.force && dirty(w)) {
        if (w.pending && !w.notice?.isConnected) notice(w, true);
        else if (w.pending && !w.notice?.classList.contains("studio-sync-conflict")) notice(w,true);
        return;
      }
      const consent = w.force;
      const force = !!consent;
      w.force = null;
      if (consent && (w.edits !== consent.edits || location.href !== consent.url)) {
        notice(w,true);
        return;
      }
      const edits = w.edits, url = location.href;
      const canCommit = () => active === w && epoch === w.epoch && edits === w.edits &&
        url === location.href && !document.hidden && (force ? editingDialogs().every(dialog => consent.dialogs.includes(dialog)) : !dirty(w));
      const position = [window.scrollX, window.scrollY];
      const host = activeScrollHost();
      const hostPosition = host ? [host.scrollLeft, host.scrollTop] : null;
      let result;
      if (window.CodexSheet?.isOpen?.() && typeof window.CodexSheet.refreshCurrent === "function") {
        result = await window.CodexSheet.refreshCurrent({canCommit, signal:w.life.signal, force});
        if (result === "fallback") {
          result = await w.options.onRefresh({canCommit, signal:w.life.signal, force});
        }
      } else if (window.CodexFocusFrame?.isActive?.() && typeof window.CodexFocusFrame.refreshCurrent === "function") {
        result = await window.CodexFocusFrame.refreshCurrent({canCommit, signal:w.life.signal, force});
        if (result === "fallback") {
          result = await w.options.onRefresh({canCommit, signal:w.life.signal, force});
        }
      } else {
        result = await w.options.onRefresh({canCommit, signal:w.life.signal, force});
      }
      if (result === false || active !== w || epoch !== w.epoch || edits !== w.edits || location.href !== url) {
        if (active === w && w.pending && dirty(w)) notice(w,true);
        return;
      }
      if (consent) {
        for (const dialog of consent.dialogs) if (dialog.open) dialog.close();
        w.inputs.clear();
      }
      const nextHost = activeScrollHost();
      if (hostPosition && nextHost && nextHost.isConnected) {
        nextHost.scrollTo({left:hostPosition[0], top:hostPosition[1], behavior:"instant"});
      } else {
        window.scrollTo({left:position[0], top:position[1], behavior:"instant"});
      }
      if (w.pending) notice(w,false);
      w.pending = null;
      w.silent = false;
    } catch {
      if (!w.baseline) w.silent = true;
      if (active === w && w.pending) {
        notice(w, true);
        w.notice.querySelector("strong").textContent = "暂时无法载入最新内容，可再次载入或继续编辑。";
      }
    } finally {
      w.busy = false;
      if (w.retry) {
        w.retry = false;
        queueMicrotask(() => check(w));
      }
    }
  }
  function watch(options) {
    active?.stop();
    const life = new AbortController(), inputs = new Map(), initialValues = new WeakMap();
    const w = {options, life, inputs, initialValues, epoch:0, edits:0, writes:0};
    active = w;
    w.silent = document.hidden;
    function focus() {
      clearTimeout(w.focusTimer);
      if (!document.hidden) w.focusTimer = setTimeout(() => check(w), 300);
    }
    function schedule() {
      clearInterval(w.timer);
      clearTimeout(w.focusTimer);
      if (!document.hidden) {
        w.timer = setInterval(() => check(w),2500);
        focus();
      }
    }
    w.stop = () => {
      life.abort();
      clearInterval(w.timer);
      clearTimeout(w.focusTimer);
      clearTimeout(w.noticeTimer);
      w.notice?.remove();
      if (active === w) active = null;
    };
    const listener = {signal:life.signal};
    for (const type of ["focusin", "beforeinput"]) document.addEventListener(type,event => {
      const node = event.target;
      if (options.trackInputs !== false && node.matches?.(textField) && !inputs.has(node))
        initialValues.set(node,fieldValue(node));
    }, {...listener, capture:true});
    for (const type of ["input", "change"]) document.addEventListener(type, event => {
      if (!event.target.matches?.("input,textarea,select,[contenteditable=true]")) return;
      w.edits++;
      const node = event.target;
      if (options.trackInputs !== false && node.matches(textField)) {
        const initial = inputs.get(node) ?? initialValues.get(node) ?? node.defaultValue ?? "";
        if (fieldValue(node) === initial) inputs.delete(node);
        else inputs.set(node,initial);
      }
    }, {...listener, capture:true});
    const followDialog = event => {
      const box = w.notice;
      if (event.target.matches?.("dialog") && w.pending && box?.classList.contains("studio-sync-conflict"))
        positionNotice(box);
    };
    document.addEventListener("toggle", followDialog, {...listener, capture:true});
    document.addEventListener("close", followDialog, {...listener, capture:true});
    window.addEventListener("focus",focus,listener);
    document.addEventListener("visibilitychange",schedule,listener);
    // A page restored from the back-forward cache retains its view and listeners.
    window.addEventListener("pagehide",event => { if (!event.persisted) w.stop(); },listener);
    schedule();
    w.stop.ready = check(w);
    return w.stop;
  }
  function beginWrite(scopes) {
    const w = active;
    const written = (scopes || w?.options.scopes || []).filter(scope => w?.options.scopes.includes(scope));
    if (!written.length) return Object.assign(async () => {}, {ready:Promise.resolve()});
    w.writes++;
    w.epoch++;
    const before = read(w).catch(() => null);
    let completed = false;
    async function finish(success) {
      if (completed) return;
      completed = true;
      try {
        const previous = await before;
        if (!success || active !== w) return;
        const priorBaseline = w.baseline;
        const externalBefore = Boolean(
          previous && priorBaseline &&
          Object.keys(previous).some(scope => priorBaseline[scope] !== previous[scope])
        );
        if (previous) accept(w, previous);
        const current = await read(w);
        if (active !== w) return;
        const afterBaseline = w.baseline;
        const externalOtherScope = Boolean(
          afterBaseline &&
          Object.keys(current).some(scope => !written.includes(scope) && afterBaseline[scope] !== current[scope])
        );
        accept(w, current, written);
        if (externalBefore || externalOtherScope) {
          w.silent = true;
        } else if (!w.pending) {
          w.silent = false;
        }
      } catch { /* next visible poll retries */ }
      finally { w.writes--; }
    }
    finish.ready = before;
    return finish;
  }
  function withWrite(scopes, callback) {
    const w = active;
    if (!w || !scopes.some(scope => w.options.scopes.includes(scope))) return callback();
    // Serialize this tab's stamp snapshots as well as its writes. Otherwise a
    // second write can mistake the first one's newer fingerprint for an outsider.
    const run = async () => {
      const finish = beginWrite(scopes);
      await finish.ready;
      try {
        const result = await callback();
        await finish(true);
        return result;
      } finally { await finish(false); }
    };
    const result = (w.writeQueue || Promise.resolve()).then(run);
    w.writeQueue = result.then(() => {}, () => {});
    return result;
  }
  async function acknowledge(scopes) {
    const w = active;
    if (!w) return;
    const acknowledged = (scopes || w.options.scopes || []).filter(scope => w.options.scopes.includes(scope));
    w.epoch++;
    w.writes++;
    try {
      const current = await read(w);
      if (active !== w) return;
      const externalOtherScope = Boolean(
        w.baseline &&
        Object.keys(current).some(scope => !acknowledged.includes(scope) && w.baseline[scope] !== current[scope])
      );
      accept(w, current, acknowledged);
      if (externalOtherScope) {
        w.silent = true;
      } else if (!w.pending) {
        w.silent = false;
      }
    } catch { /* recover on the next poll */ }
    finally { w.writes--; }
  }
  window.StudioSync = {watch, acknowledge, withWrite, beginWrite,
    clearInput(node) {
      if (active && node) {
        active.inputs.delete(node);
        active.initialValues.set(node,fieldValue(node));
      }
    }};

})();
