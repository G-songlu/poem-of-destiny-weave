(function () {
  "use strict";
  const { asList, copyText, openModal } = window.MingdingProtagonistParts.core;

  window.MingdingProtagonistParts.wizard = function ({ esc, views }) {
    function openWizard(locals, saves, trigger, selected = {}) {
      const modules = ["性格底色、言行习惯与防 OOC 边界", "装备 / 技能 / 资产来路因果与心之壁保密",
        "慢燃风闻伏笔与防遗忘决策整理", "下一阶段成长规划与战斗构筑", "开场白与前中期主线骨架"];
      const bySave = new Map(saves.map(save => [save.save_id, save]));
      const targets = [
        ...locals.flatMap(p => {
          const bindings = asList(p.save_ids).length ? p.save_ids : asList(p.save_bindings).map(binding => binding.save_id).filter(Boolean);
          return (bindings.length ? bindings : [""]).map(id => ({
            group: "本地编辑稿", name: p.name, id: p.protagonist_id, saveId: id, file: bySave.get(id)?.chat_file,
          }));
        }),
        ...saves.map(s => ({group: "酒馆存档", name: s.name, saveId: s.save_id, file: s.chat_file})),
      ];
      const preferred = targets.findIndex(item => (!selected.id || selected.id === item.id)
        && (!selected.saveId || selected.saveId === item.saveId));
      const groups = ["本地编辑稿", "酒馆存档"].map(group => {
        const rows = targets.map((item, i) => item.group === group ? `<option value="${i}" ${preferred === i ? "selected" : ""}>${esc(
          [item.name, item.file || item.saveId || item.id].filter(Boolean).join(" · "))}</option>` : "").join("");
        return rows ? `<optgroup label="${group}">${rows}</optgroup>` : "";
      }).join("");
      openModal({title:"主控全方位优化向导", wide:true, trigger,
        bodyHtml:`<div class="pro-wizard">
          <fieldset data-wizard-step data-wizard-scenario-wrap><legend data-wizard-step-title="选场景">1 · 选场景</legend><div class="pro-choice-grid">
            <label><input type="radio" name="wizard-scenario" value="active" ${targets.length ? "checked" : "disabled"}>优化正在玩的酒馆存档</label>
            <label><input type="radio" name="wizard-scenario" value="new" ${targets.length ? "" : "checked"}>构思一个全新开局</label></div>
            <p class="pro-field-note" data-wizard-new hidden style="margin:.45rem 0 0">将为新开局构思一位全新主角，无需选择现有存档。</p></fieldset>
          <label class="pro-deep-field" data-wizard-step data-wizard-target-wrap><strong data-wizard-step-title="选主角">2 · 选主角</strong><select aria-label="选主角" data-wizard-target>
            ${groups}</select></label>
          <fieldset data-wizard-step><legend data-wizard-step-title="想打磨哪些地方？">3 · 想打磨哪些地方？</legend><div class="pro-choice-grid pro-wizard-modules">
            ${modules.map((label, i) => `<label><input type="checkbox" name="module" value="${i}" ${i < 4 ? "checked" : ""}>${esc(label)}</label>`).join("")}</div>
            <label class="pro-deep-field"><span>写一两句你的想法（选填）</span><textarea rows="2" data-wizard-ideas placeholder="例如，发「继续」时，他会先听完对方的话再作决定。"></textarea></label></fieldset>
          <section data-wizard-step><strong data-wizard-step-title="专属委托口令">4 · 专属委托口令</strong><p class="pro-order-preview" data-wizard-order></p></section></div>`,
        footerHtml:`<small>复制后发给聊天助手，即可接着打磨。</small>${views.deepButton("wizard-copy", "复制委托口令", "copy")}`,
        onMount(dialog) {
          const scenarioWrap = dialog.querySelector("[data-wizard-scenario-wrap]");
          const target = dialog.querySelector("[data-wizard-target]");
          const targetWrap = target.closest('[data-wizard-target-wrap]');
          const newNote = dialog.querySelector("[data-wizard-new]");
          const openingModule = dialog.querySelector('[name="module"][value="4"]');
          const order = dialog.querySelector("[data-wizard-order]");
          const copy = dialog.querySelector("[data-wizard-copy]");
          function syncStepNumbers() {
            let stepNo = 0;
            for (const step of dialog.querySelectorAll("[data-wizard-step]")) {
              if (step.hidden) continue;
              stepNo += 1;
              const title = step.querySelector("[data-wizard-step-title]");
              if (title) title.textContent = `${stepNo} · ${title.dataset.wizardStepTitle}`;
            }
          }
          function update(scenarioChanged = false) {
            const fresh = dialog.querySelector('[name="wizard-scenario"]:checked').value === "new";
            if (scenarioChanged) {
              openingModule.checked = fresh;
              targetWrap.hidden = fresh;
              newNote.hidden = !fresh;
              if (scenarioWrap) scenarioWrap.style.gridColumn = fresh ? "1 / -1" : "";
              syncStepNumbers();
              StudioControls.enhanceSelects(dialog);
              StudioControls.syncSelect(target);
            }
            const who = fresh ? "全新主角" : (() => {
              const t = targets[Number(target.value)];
              if (!t) return "未选定存档";
              return [t.group + "「" + t.name + "」", t.id && "本地档案 " + t.id,
                t.saveId && "存档 " + t.saveId, t.file].filter(Boolean).join("，");
            })();
            const choices = [...dialog.querySelectorAll('[name="module"]:checked')].map(input => modules[Number(input.value)]);
            const ideas = dialog.querySelector("[data-wizard-ideas]").value.trim();
            copy.disabled = !choices.length;
            order.textContent = choices.length ? [
              fresh ? "请帮我构思全新开局。" : "请帮我优化正在玩的酒馆存档，无需重开。",
              "主角与存档：" + who + "。", "请一起打磨：" + choices.join("；") + "。",
              ideas && "我的想法：" + ideas,
              "动笔前请核对当前启用的官方世界书、扩展与开局预设，按我的意图整理本地编辑稿。",
              fresh ? "完成后请交付开局预设、完整开局世界书与酒馆人设。" : "完成后请交付最新酒馆人设和当前局热挂载世界书。",
            ].filter(Boolean).join("\n") : "勾选至少一项想打磨的内容，即可生成委托。";
          }
          dialog.addEventListener("input", event => update(event.target.name === "wizard-scenario"));
          dialog.addEventListener("change", event => {
            if (event.target.name === "wizard-scenario") update(true);
          });
          target.addEventListener("change", () => update());
          copy.onclick = () => copyText(order.textContent, "专属委托口令");
          update(true);
        },
      });
    }

    return { openWizard };
  };
})();
