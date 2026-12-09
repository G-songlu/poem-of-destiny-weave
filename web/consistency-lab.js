(() => {
  "use strict";
  const extensions = window.StudioExtensions;
  const controls = window.StudioControls;
  const e = value => window.StudioExtensions.getContext().esc(value);
  const icon = (name, size = 17) => StudioIcons.icon(name, size);
  const tabs = { playtest: "事件条件核查与分支试跑", consistency: "全库一致性巡检", "expansion-matrix": "覆写冲突与变量核查" };
  const api = (path, body) => window.StudioExtensions.getContext().request("wo35/" + path, { body });
  const button = (attrs, label, glyph) => `<button type="button" class="studio-action" ${attrs}>${icon(glyph)}${e(label)}</button>`;
  const note = text => `<p class="cl-note">${e(text)}</p>`;
  const title = (label, glyph) => `<h2 class="cl-title">${icon(glyph, 23)}${e(label)}</h2>`;
  const choose = (name, label, items, val) => `<label class="cl-field"><span>${e(label)}</span><select name="${name}" aria-label="${e(label)}">${items.map(([id, text]) => `<option value="${e(id)}"${String(id) === String(val) ? " selected" : ""}>${e(text)}</option>`).join("")}</select></label>`;
  const draw = (root, html) => {
    root.innerHTML = html;
    controls.enhanceSelects(root);
  };
  const kinds = {character:"角色", protagonist:"主控", event:"事件", rumor:"风闻", expansion:"扩展", place:"地点", location:"地点", signal:"信号", dossier:"档案"};
  const labels = {
    broken_directive: "指令断链",
    dangling_signal: "悬空信号",
    trigger_alias_collision: "别名/主词撞车",
    unprotected_broad_keyword: "无保护过宽主词",
    stale_rename: "改名残留",
  };
  const findingTone = type => (type === "broken_directive" || type === "dangling_signal") ? "red" : "yellow";
  const list = (items, render, empty) => items.length ? items.map(render).join("") : note(empty);
  const pageSize = 10;
  function pager(page, total, key) {
    const pages = Math.ceil(total / pageSize);
    return pages > 1 ? `<div class="cl-pager">${button(`data-page="${key}" data-to="${page-1}" ${page === 0 ? "disabled" : ""}`,"上一页","back")}<span>${page+1} / ${pages}</span>${button(`data-page="${key}" data-to="${page+1}" ${page+1 === pages ? "disabled" : ""}`,"下一页","forward")}</div>` : "";
  }
  async function copyText(text, output) {
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
      else {
        const field = document.createElement("textarea");
        field.value = text;
        document.body.append(field);
        field.select();
        let ok;
        try { ok = document.execCommand("copy"); } finally { field.remove(); }
        if (!ok) throw new Error();
      }
      output.textContent = "已复制";
    } catch { output.textContent = "复制未成功，可展开正文手动复制。"; }
  }
  async function consistency(root) {
    let scope = "editable";
    let scanRequest = 0;

    async function loadScan(nextScope) {
      scope = nextScope;
      const ticket = ++scanRequest;
      root.innerHTML = title("全库一致性巡检", "linkCheck") + note("正在扫描条目引用与触发词…");
      const scan = await window.StudioExtensions.getContext().request("wo35/consistency/scan", { params: { scope } });
      if (ticket !== scanRequest) return;
      renderConsistency(scan);
    }

    function renderConsistency(scan) {
      const entities = new Map(scan.entities.map(x => [x.id, x]));
      const ranked = scan.entities;
      const editablePeople = ranked.filter(x => !x.readonlyBaseline && (x.kind === "角色" || x.kind === "主控"));
      const people = editablePeople.length ? editablePeople : ranked.filter(x => x.kind === "角色" || x.kind === "主控");
      let selected = people.find(x => x.findings.length && x.incoming.length && x.outgoing.length)
        || people.find(x => x.incoming.length && x.outgoing.length) || people[0] || ranked[0];
      let filter = "", entityPage = 0, findingPage = 0;
      const suppressed = Number(scan.baselineSuppressedFindings ?? scan.counts?.suppressed_baseline_findings ?? 0);
      const editableCount = Number(scan.counts?.editable_entities ?? ranked.filter(x => !x.readonlyBaseline).length);
      const baselineCount = Number(scan.counts?.baseline_entities ?? ranked.filter(x => x.readonlyBaseline).length);
      const scopeHint = scope === "editable"
        ? `当前范围：用户可改目标（本地编辑中档案 + 已安装 DLC，共 ${editableCount} 项）；官方只读世界书仅作引用基线${baselineCount ? `（关联 ${baselineCount} 项）` : ""}${suppressed ? `，已自动过滤 ${suppressed} 条不可改官方老条目提醒` : ""}。`
        : `当前范围：含只读原件全扫（含官方世界书与核心协议，共 ${entities.size} 项；官方只读原件仅作对照参考）。`;
      const statCards = [
        ["", scope === "editable" ? "可改目标 / 关联实体" : "收录实体", entities.size, ""],
        ...Object.entries(labels).map(([id, label]) => {
          const count = Number(scan.counts?.[id] ?? 0);
          return [id, label, count, count > 0 ? findingTone(id) : "green"];
        }),
      ];
      draw(root, title("全库一致性巡检", "linkCheck")
        + `<div class="cl-scope-bar" role="group" aria-label="巡检范围">
            <div class="cl-scope-buttons">
              <button type="button" class="studio-action" data-scope="editable" aria-pressed="${scope === "editable"}">可改目标（默认）</button>
              <button type="button" class="studio-action" data-scope="all" aria-pressed="${scope === "all"}">含只读原件全扫</button>
            </div>
            <p class="cl-note cl-scope-hint">${e(scopeHint)}</p>
          </div>`
        + `<div class="cl-stats" style="grid-template-columns:repeat(auto-fit,minmax(8.5rem,1fr))">${statCards.map(([id, label, count, tone]) =>
          `<button type="button" data-filter="${id}"><strong${tone ? ` data-tone="${tone}"` : ""}>${e(count)}</strong><span>${label}</span></button>`).join("")}</div>
        <div class="cl-findings" hidden></div><div class="cl-columns"><aside class="cl-index"><label class="cl-field"><span>查找实体</span><input type="search" data-entity-search placeholder="名称、别名或来源"></label><div data-index></div></aside><section class="cl-panel" data-detail></section></div>`);
      const index = root.querySelector("[data-index]"), detail = root.querySelector("[data-detail]"), findings = root.querySelector(".cl-findings");
      const search = root.querySelector("[data-entity-search]");
      function renderIndex() {
        const query = search.value.toLocaleLowerCase().trim();
        const rows = ranked.filter(x => !query || [x.name,x.source,...x.aliases].join(" ").toLocaleLowerCase().includes(query));
        index.innerHTML = list(rows.slice(entityPage*pageSize,(entityPage+1)*pageSize), x=>`<button class="cl-entity" type="button" data-entity="${e(x.id)}" aria-pressed="${x.id===selected?.id}"><span>${e(x.name)}</span><small>${e(kinds[x.kind] || x.kind)}${x.readonlyBaseline ? " · 基线" : ""}</small></button>`,"未找到匹配的实体。") + pager(entityPage,rows.length,"index");
      }
      const issue = f => `<div class="cl-issue" data-tone="${findingTone(f.type)}"><strong><span class="cl-tag" data-tone="${findingTone(f.type)}">${e(labels[f.type] || "提醒")}</span> ${e(f.title)}</strong><p>${e(f.detail)}</p></div>`;
      function renderDetail() {
        const x = selected;
        if (!x) {detail.innerHTML = note("当前没有可速查的实体。"); return;}
        function links(heading, items) {
          return `<section><h5>${heading}<small>${items.length}</small></h5><div class="cl-scroll">${list(items, r=>`<button type="button" class="cl-edge" data-entity="${e(r.id)}"><strong>${e(r.name)}</strong><small>${e(r.evidence)}</small></button>`,"暂无引用记录。")}</div></section>`;
        }
        const hasIssues = Boolean(x.findings && x.findings.length);
        const alertSection = hasIssues
          ? `<div class="cl-scroll">${x.findings.map(issue).join("")}</div>
             <div class="cl-tools">${StudioPrompt.button("复制修复委托口令", `请核对《${x.name}》（来源 ${x.source}，编号 ${x.id}）。${x.repair_text} 请先对照原始条目，再和我商定如何修改本地编辑稿。`)}</div>`
          : x.readonlyBaseline && scope === "editable"
            ? `<p class="cl-ok-banner" data-tone="muted">此项为官方只读引用基线（无需修改），仅用于核对你的档案与 DLC 引用关系。</p>`
            : `<p class="cl-ok-banner" data-tone="green">未发现断链、悬空信号、过宽主词或触发词撞车风险。</p>`;
        const id=x.id.split(":");
        let href;
        if(id[0]==="dossier") href="/?"+new URLSearchParams({dossier:id[1],branch:id.slice(2).join(":") || "main"});
        else if(id[0]==="draft") {
          const params = {view:"expansions",draft:id[1]};
          if (id[2]==="uid" && id[3]) params.uid = id[3];
          href="/?"+new URLSearchParams(params);
        }
        else if(x.kind==="主控" || x.kind==="风闻" || id[0]==="place") {
          const params = {view:"protagonist",protagonist:id[0]==="place"?id[1]:id[0]};
          if (x.kind==="风闻") params.tab = "rumors";
          href="/?"+new URLSearchParams(params);
        }
        else if(x.id.includes(":uid:") && id[0]!=="book") href="/?"+new URLSearchParams({sourceRef:x.id,sourceMode:"raw"});
        const direct=href ? `<a class="studio-action" href="${e(href)}">${icon("book")}${x.id.includes(":uid:") && id[0]!=="draft" ? "打开原文" : "打开档案"}</a>` : id[0]==="book" ? button('data-book-original',"打开原文","book") : "";
        detail.innerHTML = `<div class="cl-meta">${e(kinds[x.kind] || x.kind)} · ${e(x.source)}${x.readonlyBaseline ? " · 官方只读引用基线" : ""}</div><h3>${e(x.name)}</h3>${direct}
          ${x.aliases.length ? note("别名 · " + x.aliases.join("、")) : ""}
          <section class="cl-detail-block">
            <h4>条目之间的引用</h4>
            <div class="cl-pair">${links("被谁引用",x.incoming)}${links("引用了谁",x.outgoing)}</div>
          </section>
          <section class="cl-detail-block">
            <h4>需要核对的引用<small>${x.findings.length}</small></h4>
            ${alertSection}
          </section>`;
      }
      function renderFindings() {
        root.querySelectorAll("[data-filter]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.filter===filter)));
        findings.hidden = !filter;
        if (!filter) return;
        const rows = scan.findings.filter(x=>x.type===filter);
        findings.innerHTML = `<h3>${e(labels[filter])}<small>${rows.length}</small></h3>` + list(rows.slice(findingPage*pageSize,(findingPage+1)*pageSize), f=>`<article>${issue(f)}${button(`data-jump="${e(f.entity_id)}"`,f.entity_name,"book")}</article>`,"当前范围内无此类待改隐患。") + pager(findingPage, rows.length,"findings");
      }
      renderIndex(); renderDetail(); renderFindings();
      search.oninput = () => {entityPage=0;renderIndex();};
      root.onclick = async event => {
        const b = event.target.closest("button");
        if (!b) return;
        if (b.hasAttribute("data-scope")) {
          const nextScope = b.dataset.scope;
          if (nextScope && nextScope !== scope) {
            try { await loadScan(nextScope); }
            catch (err) { root.innerHTML = title("全库一致性巡检", "linkCheck") + note(err.message || "切换巡检范围失败。"); }
          }
          return;
        }
        if(b.hasAttribute("data-book-original")){
          const d=document.createElement("dialog");
          d.className="studio-glass-dialog cl-original";
          d.innerHTML=`<header><h3>${e(selected.name)}</h3>${button("data-close-original","关闭","close")}</header><div data-content>正在读取原文…</div>`;
          document.body.append(d);d.showModal();
          d.querySelector("[data-close-original]").onclick=()=>d.close();
          d.addEventListener("close",()=>d.remove(),{once:true});
          const target=d.querySelector("[data-content]");
          try{
            const result=await window.StudioExtensions.getContext().request("wo35/consistency/original",{params:{ref:selected.id}});
            if(d.open) StudioReader.render(target,result.content,{bodyFormat:"text"});
          }catch(err){target.textContent=err.message;}
          return;
        }
        if (b.hasAttribute("data-entity") || b.hasAttribute("data-jump")) {
          const next = entities.get(b.dataset.entity || b.dataset.jump);
          if (!next) return;
          selected = next;
          if (b.hasAttribute("data-jump")) {filter="";renderFindings();}
          renderDetail(); renderIndex();
          if (matchMedia("(max-width: 767px)").matches || b.hasAttribute("data-jump")) detail.scrollIntoView({block:"start"});
        } else if (b.hasAttribute("data-filter")) {filter=b.dataset.filter;findingPage=0;renderFindings();}
        else if (b.dataset.page === "index") {entityPage=Number(b.dataset.to);renderIndex();}
        else if (b.dataset.page === "findings") {findingPage=Number(b.dataset.to);renderFindings();}
      };
    }

    await loadScan("editable");
  }
  async function expansion(root, route) {
    const requestedSource = route?.get("source")?.trim() || "";
    let matrix;
    if (requestedSource) {
      try {
        matrix = await api("expansion/matrix", { sourceId: requestedSource });
      } catch {
        matrix = await api("expansion/matrix", {});
      }
    } else {
      matrix = await api("expansion/matrix", {});
    }
    let mode = "matrix", sourceRequest = 0, designRequest = 0, timer, rowPage = 0, template = "";
    let writeTarget=null, canonicalNamespace="";
    const packApi=(path, opts)=>window.StudioExtensions.getContext().request("wo27/expansion/"+path,opts);
    let namespace = "", fields = [{path:"",type:"number"}];
    const types = [["number","数值"],["string","文本"],["boolean","开关"]];
    draw(root, title("覆写冲突与变量核查","compare") + `<div class="cl-source"></div><div class="cl-switch" role="group" aria-label="扩展检查工具">
      <button type="button" data-mode="matrix">覆写冲突矩阵</button><button type="button" data-mode="designer">MVU 变量设计器</button></div>
      <div data-work></div>`);
    const work = root.querySelector("[data-work]"), source = root.querySelector(".cl-source");
    function showSource() {
      const formatLabel = x => {
        const tag = x.isReference ? "只读对照样例" : (x.kind || "");
        return tag ? `${x.name}（${tag}）` : x.name;
      };
      const items = matrix.sources.map(x => [x.id, formatLabel(x)]);
      if (!matrix.source) items.unshift(["", "请选择待检扩展（暂无用户扩展草案或已装扩展）"]);
      draw(source, choose("matrix-source", "扩展来源", items, matrix.source?.id || ""));
    }
    function showRows() {
      if (!matrix.source) {
        work.innerHTML = `<section class="cl-panel cl-empty-guide">
          <h3>当前没有默认待检的扩展包</h3>
          ${note(matrix.emptyReason || "当前尚未新建扩展草案，也未检测到可核查的酒馆已装扩展。内置只读对照样例不会自动作为冲突告警源，如需体验可从上方下拉框手动选择。")}
          ${StudioPrompt.card({
            title: "和助手起草新扩展草案",
            description: "在聊天中先定好扩展方向与覆写目标，生成草案后会优先排在本页最上方。",
            prompt: "我想新建一份世界书扩展草案，请先和我确认扩展名称、功能范围以及需要挂接或替换的原版条目，再存入扩展工坊方便我核查覆写冲突。",
          })}
        </section>`;
        return;
      }
      const priority = row => {
        if (["声明停用旧条","声明替换原版"].includes(row.kind)) return 0;
        if (row.kind === "规则替代" && !row.disabled) return 1;
        if (row.level === "red") return 2;
        if (row.level === "yellow") return 3;
        return 4;
      };
      const rows = [...matrix.rows].sort((a,b)=>priority(a)-priority(b));
      const match = r => `<div class="cl-ref"><strong>${e(r.title)}</strong><small>${e(r.book)}</small></div>`;
      const sourceNotice = matrix.source.isReference
        ? `<p class="cl-honest-banner" data-tone="yellow"><strong>只读对照样例</strong>你当前手动选择了内置参考样例《${e(matrix.source.name)}》，仅用于演练覆写冲突展示，不代表你本机酒馆的待修问题。</p>`
        : !matrix.hasDrafts
          ? `<p class="cl-note">当前暂无本地编辑中的扩展草案，已优先为你定位到酒馆现装扩展；起草新扩展草案后会自动排在最上方。</p>`
          : "";
      work.innerHTML = `${sourceNotice}${note("核对本扩展与官方世界书、《更复杂与全面的战斗协议》及其他已装 DLC 之间的冲突：[!旧名] 表示声明停用旧版或原版条目（若本机未装旧版则无冲突），[>目标] 表示声明挂接或替换原版条目。")}<div class="cl-legend"><span>检查了 ${e(matrix.summary.entries)} 个条目</span>${[["red","高风险"],["yellow","需留意"],["green","低风险"]].map(([tone,label])=>`<span data-tone="${tone}">${label} ${e(matrix.summary[tone])}</span>`).join("")}</div>
        <div class="cl-matrix"><div class="cl-matrix-head"><span>本扩展的声明</span><span>官方世界书 / 扩展战斗协议</span><span>其他扩展的交叉冲突</span></div>${list(rows.slice(rowPage*pageSize,(rowPage+1)*pageSize), r=>`<article class="cl-matrix-row"><div><small class="cl-mobile-key">本扩展的声明</small><small class="cl-meta">${e(r.kind)}</small><b class="cl-declaration">${e(["声明替换原版","声明停用旧条","共享触发词"].includes(r.kind) ? r.syntax : r.title)}</b>${note(["声明替换原版","声明停用旧条","共享触发词"].includes(r.kind) ? r.title : r.target)}</div>
        <div><small class="cl-mobile-key">官方世界书 / 扩展战斗协议</small><strong class="cl-tag" data-tone="${e(r.level)}">${e(r.status)}</strong>${r.matches.slice(0,2).map(match).join("")}${r.matches.length>2?`<details><summary>其余 ${r.matches.length-2} 条命中</summary>${r.matches.slice(2).map(match).join("")}</details>`:""}</div>
        <div><small class="cl-mobile-key">其他扩展的交叉冲突</small>${list(r.conflicts.slice(0,2),c=>match(c)+note(c.reason),"未发现交叉冲突。")}${r.conflicts.length>2?`<details><summary>其余 ${r.conflicts.length-2} 项冲突</summary>${r.conflicts.slice(2).map(c=>match(c)+note(c.reason)).join("")}</details>`:""}</div></article>`,"这份扩展没有覆写或挂接声明，也未检出触发词冲突。")}</div>${pager(rowPage,rows.length,"matrix")}`;
    }
    function showDesigner() {
      draw(work, `<section class="cl-panel"><h3>扩展变量树</h3>${StudioPrompt.card({title:"和助手一起设计扩展变量",description:"先说清哪些变化值得记录，以及在什么情节更新。已有想法也可在下方直接核查。",prompt:`我在为「${matrix.source?.name || "新扩展"}」设计变量。请读官方变量更新规则，和我确定变量分组、取值与更新时机，再整理为扩展草案。`})}${note("填写扩展专属的变量分组，再逐项加入字段。检查通过后可复制变量更新规则。")}
        <label class="cl-field"><span>变量分组</span><input name="namespace" placeholder="扩展.领地" value="${e(namespace)}"></label>
        <div class="cl-fields">${fields.map((f,i)=>`<div class="cl-field-row" data-row="${i}"><label class="cl-field"><span>字段路径</span><input name="field-path" value="${e(f.path)}" placeholder="例如：繁荣度"></label>${choose("field-type","取值类型",types,f.type)}${button(`data-remove="${i}" ${fields.length===1 ? "disabled" : ""}`,"移除","close")}</div>`).join("")}</div>
        <div class="cl-tools">${button("data-add","添加字段","branch")}${button("data-validate","检查并生成模板","feather")}</div>
        <div class="cl-design-result" data-design-result aria-live="polite"></div></section>`);
      if (namespace || fields.some(f=>f.path)) schedule();
    }
    function syncForm() {
      namespace = work.querySelector('[name="namespace"]').value;
      fields = Array.from(work.querySelectorAll("[data-row]"), row=>({path:row.querySelector('[name="field-path"]').value, type:row.querySelector('[name="field-type"]').value}));
    }
    async function validate(ticket) {
      const output = work.querySelector("[data-design-result]");
      if (!output || ticket !== designRequest) return;
      output.innerHTML = note("正在对照官方规则与现装扩展…");
      try {
        const result = await api("expansion/mvu-design",{sourceId:matrix.source?.id,namespace,fields});
        const id=matrix.source?.id || "";
        const draft=result.valid && id.startsWith("draft:") ? await packApi("draft",{params:{id:id.slice(6)}}) : null;
        if (ticket !== designRequest || !output.isConnected) return;
        writeTarget=draft;canonicalNamespace=result.canonicalNamespace;
        template = result.valid ? result.template : "";
        output.innerHTML = result.valid
          ? `<h4 data-tone="green">变量检查通过</h4>${note("写入路径 · " + result.canonicalNamespace)}${button('data-copy="template"',"复制变量更新规则","copy")}${draft ? button("data-write-mvu","写入当前扩展草案 [mvu_update]","save") : note("从上方选择一份本地扩展草案，即可将规则写入草案。")}<span role="status"></span><details open><summary>变量更新规则正文</summary><pre>${e(template)}</pre></details>`
          : `<h4 data-tone="red">变量需要调整</h4>${result.issues.map(i=>`<div class="cl-issue" data-tone="red"><strong>${e(i.path)}</strong><p>${e(controls.sourceText(i.message))}</p></div>`).join("")}`;
      } catch (err) {if (ticket === designRequest) output.innerHTML = note(err.message);}
    }
    function schedule(immediate = false) {
      clearTimeout(timer);
      const ticket = ++designRequest;
      template="";writeTarget=null;
      const output = work.querySelector("[data-design-result]");
      if (output) output.innerHTML = note("正在检查变量…");
      if (immediate) validate(ticket);
      else timer=setTimeout(()=>validate(ticket),320);
    }
    function showMode() {
      clearTimeout(timer); ++designRequest;
      root.querySelectorAll("[data-mode]").forEach(b=>b.setAttribute("aria-pressed", String(b.dataset.mode===mode)));
      if (mode==="matrix") showRows(); else showDesigner();
    }
    async function loadSource(id) {
      if (!id) return;
      const ticket = ++sourceRequest;
      clearTimeout(timer); ++designRequest;
      if (mode === "designer" && work.querySelector("[data-row]")) syncForm();
      work.innerHTML = note("正在对照扩展条目…");
      root.querySelector(".cl-switch").inert = true;
      try {
        const result = await api("expansion/matrix", {sourceId:id});
        if (ticket !== sourceRequest) return;
        matrix=result; rowPage=0; showMode();
      } catch(err) {
        if (ticket===sourceRequest) work.innerHTML = note(err.message) + button("data-reload-matrix","重试","history");
      } finally {if(ticket===sourceRequest) root.querySelector(".cl-switch").inert=false;}
    }
    showSource();showMode();
    root.onchange = ev=>{
      if (ev.target.name==="matrix-source") loadSource(ev.target.value);
      else if(ev.target.name==="field-type") {syncForm();schedule();}
    };
    root.oninput = ev=>{if (["namespace","field-path"].includes(ev.target.name)) {syncForm();schedule();}};
    root.onclick = async ev=>{
      const b=ev.target.closest("button");
      if (!b) return;
      if (b.dataset.mode && work.querySelector("[data-reload-matrix]")) {mode=b.dataset.mode;loadSource(source.querySelector("select").value);}
      else if (b.dataset.mode) {if(mode==="designer")syncForm();mode=b.dataset.mode;showMode();}
      else if (b.hasAttribute("data-reload-matrix")) loadSource(source.querySelector("select").value);
      else if(b.dataset.page==="matrix") {rowPage=Number(b.dataset.to);showRows();}
      else if(b.hasAttribute("data-add")) {syncForm();fields.push({path:"",type:"number"});showDesigner();work.querySelectorAll('[name="field-path"]')[fields.length-1].focus();}
      else if(b.hasAttribute("data-remove")) {syncForm();fields.splice(Number(b.dataset.remove),1);showDesigner();}
      else if(b.hasAttribute("data-validate")) {syncForm();schedule(true);}
      else if(b.hasAttribute("data-write-mvu") && writeTarget && template){
        const draft=writeTarget, text=template, label=`[DLC][扩展][${draft.name}][mvu_update]${canonicalNamespace}变量更新规则`;
        const prior=draft.entries.find(row=>row.comment===label);
        const uid=prior?.uid ?? (Math.max(0,...draft.entries.map(row=>Number(row.uid)||0))+1);
        const status=work.querySelector('[role="status"]');
        b.disabled=true;
        try{
          const write=()=>packApi("draft/entry",{body:{id:draft.id,expectedRevision:draft.revision,entry:{uid,comment:label,content:text,order:99994,position:4,depth:1,constant:true,selective:false,key:[],keysecondary:[]}}});
          const saved=await (window.StudioSync ? StudioSync.withWrite(["expansions"],write) : write());
          if(writeTarget===draft){writeTarget=saved;status.textContent="已写入当前扩展草案。";}
        }catch(err){status.textContent=err.message;b.disabled=false;}
      }
      else if(b.dataset.copy==="template" && template) copyText(template,work.querySelector('[role="status"]'));
    };
  }
  async function playtest(root, route) {
    const catalog = await api("playtest/catalog");
    if (!catalog.chains.length) {
      draw(root,title("事件条件核查与分支试跑","branch")+note("尚未找到可试跑的事件或风闻。"));
      return;
    }
    const requestedChain = route?.get("chain") || "";
    const matchedChain = requestedChain && catalog.chains.find(c => c.id === requestedChain);
    let chainId = matchedChain ? matchedChain.id : (catalog.recommendedChainId || catalog.chains[0].id);
    let mountId = catalog.recommendedMountId || catalog.mounts[0]?.id || "";
    let overrides = Object.create(null);
    let result, sequence = 0, lastAction;
    const chainLabels = {event:"结构化事件图", dossier:"本地事件", tavern:"现装手写 EJS 事件", installed_chain:"跨条目手写 EJS 事件链", local:"本地事件", rumor:"结构化风闻", arc:"主线骨架"};
    const modeTag = c => c.mode === "interactive" ? "（结构化 · 交互试跑）" : c.mode === "inspector" ? "（手写 EJS · 只读核查）" : "";
    draw(root, title("事件条件核查与分支试跑","branch") + `<div class="cl-pickers">
      ${choose("story","选择事件",catalog.chains.map(c=>[c.id,c.title + (c.sourceLabel ? " · " + c.sourceLabel : "") + modeTag(c)]),chainId)}
      ${choose("profile","挂载存档或主控",catalog.mounts.length ? catalog.mounts.map(m=>[m.id,m.title + " · " + (m.kind==="save"?"酒馆存档":"本地主控") + (m.level!=null?" Lv."+m.level:"")]) : [["","空白状态"]],mountId)}</div>
      <details class="cl-overrides"><summary>临时调整试跑条件</summary>${note("调整只用于本次推演或条件核查，不会改动任何存档或本地档案。应用后会重新计算。")}
      <div class="cl-edit-grid" style="grid-template-columns:repeat(auto-fit,minmax(11rem,1fr))">${[["lifeTier","生命层级","number"],["level","等级","number"],["location","地点","text"]].map(([key,label,type])=>`<label class="cl-field"><span>${label}</span><input data-override="${key}" type="${type}" ${type==="number"?'min="0" step="1"':""} placeholder="沿用挂载状态"></label>`).join("")}</div>
      <label class="cl-field"><span>好感或自定义变量（每行一个，路径 = 值）</span><textarea name="custom-values" rows="2" placeholder="stat_data.关系列表.角色名.好感度 = 50"></textarea></label>
      <div class="cl-tools">${button("data-apply","应用条件","forward")}${button("data-clear","恢复挂载状态","history")}</div><p role="status" data-form-error></p></details><div data-run aria-live="polite"></div>`);
    const run = root.querySelector("[data-run]");
    const reportError = msg=>{root.querySelector("[data-form-error]").textContent = msg;};
    function resetFields() {
      overrides = Object.create(null);
      root.querySelectorAll("[data-override], [name=custom-values]").forEach(input=>{input.value="";});
      reportError("");
    }
    function readFields() {
      const values = Object.create(null);
      for (const input of root.querySelectorAll("[data-override]")) {
        if (!input.checkValidity()) throw new Error("生命层级和等级请填写非负整数。");
        if(input.value.trim()) values[input.dataset.override] = input.type==="number"?Number(input.value):input.value.trim();
      }
      const lines = root.querySelector("[name=custom-values]").value.split(/\r?\n/u).filter(v=>v.trim());
      for (const line of lines) {
        const at = line.indexOf("=");
        if (at < 1 || !line.slice(at+1).trim()) throw new Error("请按「路径 = 值」填写每一行好感或自定义变量。");
        const path=line.slice(0,at).trim(), raw=line.slice(at+1).trim();
        try { values[path] = JSON.parse(raw); } catch {values[path]=raw;}
      }
      return values;
    }
    function valueLabel(value) {
      if (value == null || value === "") return "未记录";
      if (typeof value === "boolean") return value ? "是" : "否";
      if (Array.isArray(value)) return value.map(valueLabel).join("、") || "无";
      if (typeof value === "object") return Object.entries(value).map(([k,v])=>k + " " + valueLabel(v)).join(" · ") || "未记录";
      return String(value);
    }
    function stateList(data, empty) {
      return list(Object.entries(data || {}),([k,v])=>`<div class="cl-key"><span>${e(k)}</span><b>${e(valueLabel(v))}</b></div>`,empty);
    }
    function renderInspectorSection(sec, expandSummary = false) {
      const tone = sec.status === "matched" ? "green" : sec.status === "dynamic" ? "yellow" : "red";
      const badge = sec.status === "matched"
        ? `${icon("check")} 当前存档已满足`
        : sec.status === "dynamic"
          ? `${icon("radar")} 含动态脚本 · 静态骨架`
          : `${icon("xCircle")} 当前存档未满足`;
      const detail = sec.status === "matched"
        ? "当前挂载存档已满足本幕全部可核查的触发条件。"
        : sec.status === "dynamic"
          ? (sec.missing && sec.missing.length ? sec.missing.join("；") : "含动态脚本，下方已展示该幕的静态可读骨架与触发条件。")
          : (sec.missing && sec.missing.length ? "缺失条件：" + sec.missing.join("；") : "当前存档未满足触发条件。");
      const skeleton = sec.staticSkeleton || {};
      const skeletonChips = [
        ...(skeleton.fieldLabels || []).map(f => `<span class="cl-chip">字段 · ${e(f)}</span>`),
        ...(skeleton.signalWrites || []).map(sig => `<span class="cl-chip cl-chip-signal">写入信号 · ${e(sig)}</span>`),
      ];
      const skeletonBar = skeletonChips.length ? `<div class="cl-chips">${skeletonChips.join("")}</div>` : "";
      const condHtml = sec.conditions && sec.conditions.length
        ? `<details${sec.status === "dynamic" ? " open" : ""}><summary>已提取的触发条件（${sec.conditions.length}）</summary>${sec.conditions.map(c=>note(c)).join("")}</details>` : "";
      const summaryHtml = sec.summary
        ? `<details${expandSummary || sec.status === "matched" ? " open" : ""}><summary>分幕静态骨架摘要</summary><p class="cl-summary">${e(sec.summary)}</p></details>` : "";
      return `<article class="cl-issue" data-tone="${tone}"><strong>${e(sec.title)} · <span data-tone="${tone}">${badge}</span></strong><p>${e(detail)}</p>${skeletonBar}${condHtml}${summaryHtml}</article>`;
    }
    function render(r) {
      const s=r.state, findings=r.findings, current=r.current;
      const isInspector = r.mode === "inspector" || Boolean(r.documentary);
      const isHandwritten = r.eventStructure === "handwritten_ejs" || isInspector;
      const modeBadgeText = r.modeLabel || (isInspector ? "含动态脚本，已展示静态可读骨架与触发条件" : "结构化事件图 · 可交互分支试跑");
      const modeTone = isInspector ? "yellow" : "green";
      const structureTag = isHandwritten ? "手写 EJS 只读事件" : "结构化事件图";
      const modeBadge = `<div class="cl-legend" style="margin:0 0 .65rem"><span class="cl-tag" data-tone="${modeTone}">${e(modeBadgeText)}</span><span class="cl-structure-pill">${e(structureTag)}</span></div>`;
      const stats=[["生命层级",s.lifeTier],["等级",s.level],["地点",s.location]];
      const stages = {idea:"构想留档",rumor:"暗埋风声",ready:"允许推进",active:"进行中",done:"已完结"};
      const localMount = mountId.startsWith("local:");
      const rumorRows = Object.entries(s.rumors || {}).map(([id,stage]) => `<div class="cl-key"><span>${e(id)}</span><b>${e(stages[stage] || stage)}</b></div>`);
      const signals = Array.isArray(s.signals) ? s.signals : s.signals ? [valueLabel(s.signals)] : [];
      const varNames = {lifeTier:"生命层级",location:"地点",level:"等级",time:"世界时间",keywords:"触发关键词"};
      const showVariables = Object.fromEntries(Object.entries(s.variables || {}).map(([k,v])=>[varNames[k] || k, v]));
      const notes=(r.notes || []).map(n=>typeof n==="string"?n:n.detail || n.title).filter(Boolean);
      const story=catalog.chains.find(c=>c.id===chainId);

      let mainPanel = "";
      if (isInspector) {
        const sections = r.sections || [];
        const sum = r.inspectorSummary || {
          total: sections.length,
          matched: sections.filter(x=>x.status==="matched").length,
          unmatched: sections.filter(x=>x.status==="unmatched").length,
          dynamic: sections.filter(x=>x.status==="dynamic").length,
        };
        const known = sections.filter(section => section.status !== "dynamic");
        const dynamic = sections.filter(section => section.status === "dynamic");
        const prompt = `请结合《${r.title}》（事件编号 ${chainId}）的分幕原文与当前挂载存档（${mountId}）核查触发条件。逐幕列出已满足、明确缺少和仍待确认的条件，并说明原文依据。`;
        const honestBanner = dynamic.length
          ? `<p class="cl-honest-banner" data-tone="yellow"><strong>含动态脚本，已展示静态可读骨架与触发条件</strong>本条目包含手写动态脚本（如运行时变量、随机数或自定义调度），离线工具不伪造推演结果；下方已完整列出各分幕的静态可读骨架与提取出的触发条件。</p>`
          : "";
        const dynamicBlock = !dynamic.length
          ? ""
          : known.length === 0 || dynamic.length <= 6
            ? `${known.length ? `<h4 class="cl-subhead">含动态脚本分幕（已展示静态可读骨架与触发条件）<small>${dynamic.length}</small></h4>` : ""}${dynamic.map((sec, idx) => renderInspectorSection(sec, known.length === 0 && idx < 2)).join("")}`
            : `<details open><summary>含动态脚本分幕（共 ${dynamic.length} 幕 · 已展示静态可读骨架与触发条件）</summary>${dynamic.map(sec => renderInspectorSection(sec, false)).join("")}</details>`;
        mainPanel = `${modeBadge}<div class="cl-meta">${e(chainLabels[story?.kind] || "现装手写 EJS 事件")} · ${e(r.title)}</div><h3>${e(current.title)}</h3>
          ${honestBanner}
          <p class="cl-summary">静态已满足 ${e(sum.matched)} 幕 · 静态未满足 ${e(sum.unmatched)} 幕 · 含动态脚本（已展骨架） ${e(sum.dynamic)} 幕</p>
          <div class="cl-tools">${StudioPrompt.button("让助手结合原文与当前存档深查", prompt)}</div>
          <h4>分幕骨架与条件核查<small>${sections.length}</small></h4>
          ${known.map(sec => renderInspectorSection(sec, false)).join("")}
          ${dynamicBlock}
          ${sections.length ? "" : note("该条目未检测到可核查的分幕。")}`;
      } else {
        const trail=r.trail.map(n=>e(n.title)).join('<i aria-hidden="true"> › </i>');
        const gateAlert = !r.entryReady && (r.entryMissing || []).length
          ? `<div class="cl-issue" data-tone="yellow"><strong>当前挂载状态尚未满足入场门控</strong><p>${e(r.entryMissing.join("；"))}</p></div>` : "";
        mainPanel = `${modeBadge}<div class="cl-meta">${e(chainLabels[story?.kind] || "结构化事件")} · ${e(r.title)}</div><h3>${e(current.title)}</h3>
          <p class="cl-summary">${e(current.summary || "这个节点没有附带剧情摘要。")}</p>${gateAlert}
          <h4>可选分支<small>${r.branches.length}</small></h4><div class="cl-branches">${list(r.branches,b=>`<button type="button" data-step="${e(b.id)}" class="cl-branch" ${b.available?"":"disabled"}>
            <span class="cl-branch-line">${icon(b.available?"forward":"branch")}<strong>${e(b.title)}</strong></span><small>${b.available?"当前状态可通行":"条件未满足 · " + e(b.missing.join("；"))}</small></button>`,"当前节点没有后续分支。")}</div>
          <div class="cl-path"><h4>已走过的路径</h4><p>${trail}</p></div>
          <div class="cl-tools">${button(`data-command="back" ${r.history.length?"":"disabled"}`,"回退一步","back")}${button('data-command="reset"',"重置重跑","history")}</div>`;
      }

      const lintSection = isInspector
        ? (notes.length ? `<section class="cl-lint"><h3>${icon("crest")}核查说明</h3>${notes.map(note).join("")}</section>` : "")
        : `<section class="cl-lint"><h3>${icon("crest")}分支体检<small>${findings.length}</small></h3>${list(findings.slice(0,3),lintRow,"未发现死分支、缺少退路或悬空信号。")}${findings.length>3?`<details><summary>查看其余 ${findings.length-3} 条提醒</summary>${findings.slice(3).map(lintRow).join("")}</details>`:""}
          ${notes.length ? `<details open><summary>推演依据</summary>${notes.map(note).join("")}</details>`:""}</section>`;

      run.innerHTML = `<div class="cl-run-layout"><section class="cl-panel">${mainPanel}</section>
        <aside class="cl-status-panel"><h3>${icon("panel")}当前状态</h3>${stateList(Object.fromEntries(stats),"暂无状态")}
        <details><summary>好感与关联人物 · ${Object.keys(s.relations || {}).length}</summary><div class="cl-scroll">${stateList(s.relations,"暂无关联人物。")}</div></details>
        <details><summary>当前信号 · ${signals.length}</summary>${note(signals.map(valueLabel).join("、") || "暂未记录信号。")}</details>
        ${localMount || Object.keys(s.decisions || {}).length ? `<details><summary>已拍板的决策 · ${Object.keys(s.decisions || {}).length}</summary><div class="cl-scroll">${stateList(s.decisions,"暂无已拍板的决策。")}</div></details>` : ""}
        ${localMount || rumorRows.length ? `<details><summary>慢燃风闻阶段 · ${rumorRows.length}</summary><div class="cl-scroll">${rumorRows.join("") || note("暂无慢燃风闻。")}</div></details>` : ""}
        <details><summary>关注变量</summary><div class="cl-scroll">${stateList(showVariables,"暂无变量变化。")}</div></details></aside></div>${lintSection}`;
    }
    function lintRow(f) {
      const tone = {error:"red",warning:"yellow",info:"muted"}[f.level] || "muted";
      return `<article class="cl-issue" data-tone="${tone}"><strong>${e(f.title)}</strong><p>${e(f.detail)}</p></article>`;
    }
    async function runAction(command="", branchId="") {
      const ticket=++sequence;
      lastAction=[command,branchId];
      const body={chainId,mountId,overrides};
      if(command) Object.assign(body,{command,branchId,history:result?.history || []});
      run.innerHTML=note("正在核算事件条件…");
      try {
        const next=await api(command?"playtest/step":"playtest/analyze",body);
        if(ticket!==sequence) return;
        result=next;
        render(result);
      } catch(err) {if(ticket===sequence) run.innerHTML=note(err.message)+button("data-retry-run","重试","history");}
    }
    root.onchange = ev=>{
      if(ev.target.name==="story") {chainId=ev.target.value;runAction();}
      if(ev.target.name==="profile") {mountId=ev.target.value;resetFields();runAction();}
    };
    root.onclick=ev=>{
      const b=ev.target.closest("button");
      if(!b || b.disabled) return;
      if(b.hasAttribute("data-step")) runAction("advance",b.dataset.step);
      else if(b.dataset.command) runAction(b.dataset.command);
      else if(b.hasAttribute("data-retry-run")) runAction(...lastAction);
      else if(b.hasAttribute("data-clear")) {resetFields();runAction();}
      else if(b.hasAttribute("data-apply")) {
        try {overrides=readFields();reportError("");runAction();}
        catch(err){reportError(err.message);}
      }
    };
    await runAction();
  }
  extensions.registerView("consistency-lab", async (main, {route})=>{
    const requested=route.get("tab"), tab=Object.hasOwn(tabs,requested)?requested:"playtest";
    StudioPage.title(tabs[tab]);
    main.innerHTML=MingdingWorkshop.header(tab)+'<section class="cl-lab"></section>';
    const root=main.querySelector(".cl-lab"), load={playtest,consistency,"expansion-matrix":expansion}[tab];
    async function mount() {
      root.innerHTML=note("正在读取本地条目…");
      try {await load(root, route);}
      catch(err) {root.innerHTML=note(err.message || "未能读取本地条目。")+button("data-retry-load","重新读取","history");root.querySelector("[data-retry-load]").onclick=mount;}
    }
    await mount();
  });
})();
