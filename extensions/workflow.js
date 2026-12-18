const state = { extractorStates:new Map(), workflowStates:new Map() };
export function register(host, source) {
  const { BUTTON_JS_PRESETS, CATEGORIES, CUSTOM_CODE_PRESETS, DATA_SOURCES, PROJECT_FORM_FIELDS, STATUSES,
    TEAMS, apiFetch, applyWriteResult, commitWriteAction, escapeHtml, extensionBlocks, getFilteredRowsForTable,
    getTableById, getTableState, importExamples, isWorkspaceMode, markDirty, renderCanvas, toast, validateAndApplyWriteAction } = host;
  const EXTRACTOR_SAMPLE_TEXTS = {};
  const WORKFLOW_PRESETS = {};

  function heuristicExtractEntity(rawText) {
    const text = String(rawText || '').trim();
    if (!text) return { ok: false, error: '请先粘贴业务文本或导入文件内容后再识别' };
    const fields = {}, evidence = {};
    const mNameLbl = text.match(/(?:项目名称|名称|简称|标题)\s*[:：]\s*([0-9A-Za-z\u4e00-\u9fa5_-]{3,40})/);
    const mNameCode = text.match(/\b(2[0-9][\u4e00-\u9fa5]{1,8}(?:专项|项目|任务|计划)[0-9A-Za-z]{1,6})\b/i);
    if (mNameLbl) { fields.name = mNameLbl[1].trim(); evidence.name = mNameLbl[0].trim(); }
    else if (mNameCode) { fields.name = mNameCode[1].trim(); evidence.name = mNameCode[0].trim(); }

    const mOrgLbl = text.match(/(?:负责主体|主体名称|归属部门|单位)\s*[:：]\s*([^\n，,。；;]{3,40})/);
    const mOrgPat = text.match(/([\u4e00-\u9fa5]{2,24}(?:中心|事业部|研究院|制造部|平台|团队|集团|有限公司))/);
    if (mOrgLbl) { fields.org = mOrgLbl[1].trim(); evidence.org = mOrgLbl[0].trim(); }
    else if (mOrgPat) { fields.org = mOrgPat[1].trim(); evidence.org = mOrgPat[0].trim(); }

    const mBudget = text.match(/(?:计划规模|预算规模|目标规模|总规模)\s*[:：约]?\s*([0-9]+(?:\.[0-9]+)?)/);
    if (mBudget) { fields.budget = Number(Number(mBudget[1]).toFixed(2)); evidence.budget = mBudget[0].trim(); }

    const mActual = text.match(/(?:已落地规模|已落地|实际完成|完成规模)\s*[:：约]?\s*([0-9]+(?:\.[0-9]+)?)/);
    if (mActual) { fields.actual = Number(Number(mActual[1]).toFixed(2)); evidence.actual = mActual[0].trim(); }

    const mMetric = text.match(/(?:达成指数|核心指标|参考指标|完成率|指数)\s*[:：约]?\s*([0-9]+(?:\.[0-9]+)?)\s*%/) || text.match(/\b([0-9]+\.[0-9]{1,2})\s*%/);
    if (mMetric) { fields.metric = Number(Number(mMetric[1]).toFixed(2)); evidence.metric = mMetric[0].trim(); }

    const mCycle = text.match(/(?:执行周期|周期)\s*[:：]?\s*(Q[1-4])/i) || text.match(/\b(Q[1-4])\b/i);
    fields.cycle = mCycle ? mCycle[1].toUpperCase() : 'Q3';
    if (mCycle) evidence.cycle = mCycle[0].trim();

    const mGrade = text.match(/(?:项目等级|等级)\s*[:：]?\s*(A\+|B\+|A)/) || text.match(/\b(A\+|B\+|A)\b/);
    fields.grade = mGrade ? mGrade[1] : 'A+';
    if (mGrade) evidence.grade = mGrade[0];

    const hitCat = CATEGORIES.find(c => text.includes(c));
    fields.category = hitCat || CATEGORIES[0];
    if (hitCat) evidence.category = hitCat;

    const hitTeam = TEAMS.find(t => text.includes(t));
    fields.team = hitTeam || TEAMS[0];
    if (hitTeam) evidence.team = hitTeam;

    const hitSt = STATUSES.find(s => text.includes(s));
    fields.status = hitSt || STATUSES[0];
    if (hitSt) evidence.status = hitSt;

    const mIso = text.match(/(?:目标日期|截止日期|日期)?\s*[:：]?\s*(202\d[-/.]\d{1,2}[-/.]\d{1,2})/);
    const mCn = text.match(/(202\d)年(\d{1,2})月(\d{1,2})日/);
    if (mIso) {
      const ps = mIso[1].split(/[-/.]/);
      fields.dueDate = `${ps[0]}-${String(Number(ps[1])).padStart(2, '0')}-${String(Number(ps[2])).padStart(2, '0')}`;
      evidence.dueDate = mIso[0].trim();
    } else if (mCn) {
      fields.dueDate = `${mCn[1]}-${String(Number(mCn[2])).padStart(2, '0')}-${String(Number(mCn[3])).padStart(2, '0')}`;
      evidence.dueDate = mCn[0].trim();
    } else fields.dueDate = '2026-12-28';

    const req = ['name', 'org', 'budget', 'actual', 'metric'];
    const missingRequired = req.filter(k => fields[k] == null || fields[k] === '');
    const hit = req.length - missingRequired.length;
    return {
      ok: true,
      mode: 'rule_engine',
      fields,
      evidence,
      missingRequired,
      confidence: hit > 0 ? Number((0.55 + 0.085 * hit).toFixed(2)) : 0.2,
      message: `通用规则引擎识别完成：命中 ${hit}/${req.length} 项核心字段` + (missingRequired.length ? `（待补齐：${missingRequired.join(', ')}）` : '，请核对后一键入库')
    };
  }

  function validateWorkflowTransition(fromStage, stages, toStage, checkedItems = [], isRollback = false) {
    const list = Array.isArray(stages) ? stages : [];
    const curObj = list.find(s => s.key === fromStage) || list[0];
    const tgtObj = list.find(s => s.key === toStage);
    if (!curObj || !tgtObj) return { ok: false, error: '无效的流程阶段配置' };
    if (curObj.key === tgtObj.key) return { ok: false, error: '目标阶段与当前阶段相同' };
    if (!isRollback && Array.isArray(curObj.checklist) && curObj.checklist.length) {
      const done = new Set(checkedItems || []);
      const missing = curObj.checklist.filter(item => !done.has(item));
      if (missing.length) return { ok: false, error: `当前阶段尚有 ${missing.length} 项必办清单未勾选：${missing[0]}` };
    }
    return { ok: true, fromStage: curObj.key, toStage: tgtObj.key };
  }

  const { extractorStates, workflowStates } = state;

  // ===== Generic Block 14: AI Document / Entity Extractor & Human Review (ai-doc-extractor) =====
  function renderAiDocExtractorBlock(body, blk) {
    const tb = getTableById(blk.config.targetTableId);
    if (!extractorStates.has(blk.id)) {
      extractorStates.set(blk.id, {
        rawText: blk.config.sampleText ?? '',
        trace: blk.config.trace ?? true, useAI:false, extracted:null,
        formula:blk.config.formula || '[actual] / [budget] * 100', records:[],
        fields: {},
        evidence: {},
        missingRequired: [],
        mode: '',
        message: '导入 DOCX、文本文件或粘贴原文，点击「提取字段」。',
        busy: false
      });
    }
    const est = extractorStates.get(blk.id);

    const head = document.createElement('div'); head.className = 'block-head-lite';
    const modeBadge = est.mode === 'ai'
      ? '<span class="badge accent">AI 大模型抽取</span>'
      : est.mode === 'rule_engine'
        ? '<span class="badge muted">本地规则引擎</span>'
        : `<span class="badge muted">${host.backendState.aiConfig?.configured ? '已接 AI 网关' : '内置规则引擎就绪'}</span>`;
    head.innerHTML = `<h3>${escapeHtml(blk.title)} ${modeBadge}</h3>`;
    const hRight = document.createElement('div'); hRight.style.cssText = 'display:flex;gap:5px;flex-wrap:wrap';
    const bS1 = document.createElement('button'); bS1.type = 'button'; bS1.className = 'btn xs'; bS1.textContent = '立项样本';
    bS1.onclick = () => { resetSource(EXTRACTOR_SAMPLE_TEXTS.brief); };
    const bS2 = document.createElement('button'); bS2.type = 'button'; bS2.className = 'btn xs'; bS2.textContent = '周报样本';
    bS2.onclick = () => { resetSource(EXTRACTOR_SAMPLE_TEXTS.progress); };
    hRight.append(bS1, bS2);
    hRight.inert = est.busy;
    head.append(hRight);
    body.append(head);

    const split = document.createElement('div'); split.className = 'ext-split';

    // Left pane: Source text + Extract trigger
    const left = document.createElement('div'); left.className = 'ext-pane';
    left.innerHTML = `<div class="ext-pane-h"><span>① 非结构化原文 / 业务文本输入</span><span style="font-size:11px;font-weight:400;color:var(--muted)">${est.rawText.length} 字</span></div>`;
    const srcArea = document.createElement('textarea'); srcArea.className = 'ext-src-area';
    srcArea.placeholder = '粘贴项目摘要、审批单、会议纪要等非结构化文本…';
    srcArea.value = est.rawText;
    srcArea.disabled = est.busy;
    srcArea.oninput = () => {
      est.rawText = srcArea.value;
      left.querySelector('.ext-pane-h').lastElementChild.textContent = est.rawText.length + ' 字';
      if (est.extracted) {
        est.extracted = null;
        right.inert = true;
        right.querySelector('.ext-banner').textContent = '原文已更改，请重新提取。';
      }
    };
    left.append(srcArea);

    const lFoot = document.createElement('div'); lFoot.className = 'sf-row';
    function resetSource(text) {
      Object.assign(est,{rawText:text,fields:{},evidence:{},extracted:null,mode:'',missingRequired:[],message:'请核对原文后提取字段。'});
      renderCanvas();
    }
    lFoot.innerHTML = '<button class="btn small" type="button">导入文件</button><input type="file" hidden accept=".txt,.md,.csv,.json,.docx"><button class="btn xs" type="button">清空</button>';
    const [upload,clear] = lFoot.querySelectorAll('button');
    const picker = lFoot.querySelector('input');
    upload.onclick = () => picker.click();
    clear.onclick = () => resetSource('');
    picker.onchange = async () => {
      const file = picker.files[0];
      if (!file) return;
      picker.value = '';
      try {
        if (file.size > 8 * 1024 * 1024) throw Error('文件超过 8 MB，请分段处理。');
        let text;
        if (/\.docx$/i.test(file.name)) {
          if (!host.backendState.connected) throw Error('请先保存为项目以读取 DOCX，或粘贴正文。');
          const base64 = await new Promise((resolve,reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(reader.result.split(',')[1]);
            reader.onerror = () => reject(Error('读取文件失败'));
            reader.readAsDataURL(file);
          });
          const res = await apiFetch('/api/v1/capabilities/docx-text',{ method:'POST',body:JSON.stringify({base64}) });
          if (!res.ok) throw Error(res.data.error);
          text = res.data.text;
        } else if (/\.(txt|md|csv|json)$/i.test(file.name)) text = await file.text();
        else throw Error('请选择 DOCX 或 UTF-8 文本文件。');
        if (!text.trim() || text.length > 16000) throw Error('请提供 1 至 16000 字的文本。');
        resetSource(text);
      } catch (e) { toast(e.message); }
    };
    left.append(lFoot);
    const options = document.createElement('div');
    options.className = 'sf-row';
    options.innerHTML = '<select class="sel-in" aria-label="提取方式"><option>本地规则</option><option>调用 AI</option></select><label><input type="checkbox"> 逐步留痕</label><button type="button" class="btn small primary">提取字段</button>';
    const select = options.querySelector('select'), trace = options.querySelector('input'), bRun = options.querySelector('button');
    select.selectedIndex = est.useAI ? 1 : 0;
    select.onchange = () => { est.useAI = !!select.selectedIndex; };
    trace.checked = est.trace;
    trace.onchange = () => {
      est.trace = trace.checked;
      if (host.editMode) { blk.config.trace = est.trace; markDirty(); }
      renderCanvas();
    };
    if (est.busy) { options.inert = true; lFoot.inert = true; bRun.textContent = '提取中…'; }
    bRun.onclick = async () => {
      const text = est.rawText.trim();
      if (!text || text.length > 16000) return toast('请输入 1 至 16000 字的文本');
      if (est.useAI) {
        if (!host.backendState.connected || !host.backendState.aiConfig.configured) return toast('请先在项目中配置 AI 接口。');
        if (!confirm('将当前正文（' + text.length + ' 字）和提取提示发送给项目配置的 AI 服务。确认已获授权并继续？')) return;
      }
      est.busy = true;
      renderCanvas();
      try {
        const res = host.backendState.connected ? (await apiFetch('/api/v1/capabilities/extract', {
          method:'POST',body:JSON.stringify({text, promptHint:blk.config.promptHint || '',preferAi:est.useAI})
        })).data : heuristicExtractEntity(text);
        if (!res?.ok) throw Error(res?.error || '识别失败');
        if (est.useAI && res.mode !== 'ai') throw Error('AI 未返回有效结果。请检查接口或主动选择本地规则。');
        est.fields = {...res.fields};
        est.extracted = {...res.fields};
        est.evidence = {...res.evidence};
        est.missingRequired = res.missingRequired || [];
        est.mode = res.mode;
        est.message = res.message + '。请核对无原文依据的默认值和金额单位，系统不做单位换算。';
      } catch (e) {
        est.message = e.message;
        est.fields = {}; est.evidence = {}; est.extracted = null; est.mode = '';
        toast(e.message);
      } finally { est.busy = false; renderCanvas(); }
    };
    left.append(options);

    // Right pane: Structured review form + Evidence quotes + 1-click commit to DB
    const right = document.createElement('div'); right.className = 'ext-pane';
    const hasHit = !!est.extracted;
    right.innerHTML = `<div class="ext-pane-h"><span>② 结构化识别结果（人工复核与入库）</span><span class="badge ${est.missingRequired.length ? 'warn' : 'accent'}">${hasHit ? (est.missingRequired.length ? `缺 ${est.missingRequired.length} 项必填` : '核心要素齐全') : '待提取'}</span></div>
      <div class="ext-banner ${hasHit ? 'has-hit' : ''}">${escapeHtml(est.message)}</div>`;

    const fGrid = document.createElement('div'); fGrid.className = 'ext-form-grid';
    const allowedKeys = Array.isArray(blk.config.fields) && blk.config.fields.length ? blk.config.fields : PROJECT_FORM_FIELDS.map(x => x.key);
    const schemaFields = PROJECT_FORM_FIELDS.filter(f => allowedKeys.includes(f.key));
    const inputs = {};
    schemaFields.forEach(f => {
      const val = est.fields[f.key] ?? '';
      const isMiss = hasHit && f.required && (val === '' || val == null);
      const evTxt = est.evidence[f.key] || '';
      const wrap = document.createElement('div'); wrap.className = 'ext-field' + (isMiss ? ' is-missing' : '');
      if (f.key === 'org') wrap.style.gridColumn = 'span 2';
      const lbl = document.createElement('label');
      lbl.innerHTML = `<span>${escapeHtml(f.label)}${f.required ? ' <b style="color:var(--bad)">*</b>' : ''}</span>${evTxt ? `<span class="ext-ev" title="原文证据：${escapeHtml(evTxt)}">${escapeHtml(evTxt)}</span>` : (isMiss ? '<span style="color:var(--bad);font-size:10px">待补齐</span>' : '')}`;
      let el;
      if (f.type === 'select') {
        el = document.createElement('select'); el.className = 'sel-in';
        (f.options || []).forEach(opt => {
          const o = document.createElement('option'); o.value = opt; o.textContent = opt;
          if (String(val || f.default || '') === String(opt)) o.selected = true;
          el.append(o);
        });
        el.onchange = () => { est.fields[f.key] = el.value; };
      } else {
        el = document.createElement('input'); el.className = 'sel-in';
        el.type = f.type === 'number' ? 'number' : f.type === 'date' ? 'date' : 'text';
        if (f.step != null) el.step = String(f.step);
        if (f.placeholder) el.placeholder = f.placeholder;
        el.value = val;
        el.oninput = () => { est.fields[f.key] = f.type === 'number' ? (el.value === '' ? '' : Number(el.value)) : el.value; };
      }
      inputs[f.key] = el;
      wrap.append(lbl, el);
      fGrid.append(wrap);
    });
    right.append(fGrid);
    const reviewed = () => Object.fromEntries(schemaFields.map(f => {
      const v = inputs[f.key].value;
      return [f.key, f.type === 'number' && v !== '' ? Number(v) : v];
    }));
    if (est.trace) {
      const calc = document.createElement('div');
      calc.className = 'ext-trace';
      calc.innerHTML = '<b>③ 公式与留痕</b><small>计划 [budget]　已落地 [actual]　指标 [metric]</small><input class="sel-in" maxlength="240" aria-label="复核公式"><output></output><div class="sf-row"><button type="button" class="btn small">保存流程记录</button><button type="button" class="btn small">查看记录</button></div><div class="ext-history"></div>';
      const expr = calc.querySelector('input'), output = calc.querySelector('output');
      const [save,history] = calc.querySelectorAll('button');
      expr.value = est.formula;
      const calculate = () => {
        const fields = reviewed();
        if (!est.extracted) { output.textContent = '完成提取后可核对计算结果'; return; }
        try {
          for (const [,key] of expr.value.matchAll(/\[([^\]]+)\]/g))
            if (!Number.isFinite(fields[key.trim()])) throw Error('请填写数值字段 ' + key);
          const value = host.evalSafeFormula(expr.value, fields, true);
          if (!Number.isFinite(value)) throw Error('请输入有效的数值公式。');
          output.textContent = '计算结果　' + Number(value.toFixed(6));
          return value;
        } catch(e) { output.textContent = e.message; }
      };
      expr.oninput = () => {
        est.formula = expr.value;
        if (host.editMode) { blk.config.formula = expr.value; markDirty(); }
        calculate();
      };
      fGrid.addEventListener('input',calculate);
      calculate();
      history.onclick = async () => {
        try {
          if (host.backendState.connected) {
            const r = await apiFetch('/api/v1/capabilities/reviews?block='+encodeURIComponent(blk.id));
            if (!r.ok) throw Error(r.data.error);
            est.records = r.data.history;
          }
          const box = calc.querySelector('.ext-history');
          box.textContent = est.records.length ? '' : '暂无记录';
          for (const item of est.records) {
            const line = document.createElement('details'), rec = item.payload;
            const summary = document.createElement('summary'), detail = document.createElement('pre');
            summary.textContent = item.updatedAt + ' · ' + (rec.fields.name || '文档') + ' · ' + rec.result;
            detail.textContent = (rec.mode === 'ai' ? 'AI' : '规则') + '提取 → 复核\n' +
              Object.entries(rec.fields).map(([k,v]) => k + '　' + (rec.extracted[k] ?? '—') + ' → ' + v).join('\n') +
              '\n' + rec.formula + ' = ' + rec.result;
            line.append(summary,detail); box.append(line);
          }
        } catch(e) { toast(e.message); }
      };
      save.disabled = !isWorkspaceMode() || !est.extracted || est.busy;
      save.onclick = async () => {
        const result = calculate();
        if (!Number.isFinite(result) || !est.extracted) return toast('请完成字段提取并检查公式。');
        const payload = {block:blk.id,extracted:est.extracted,mode:est.mode,fields:reviewed(),formula:expr.value,result,confirmed:true};
        const target = host.backendState.connected ? '项目扩展台账' : '当前会话（刷新后清除）';
        if (!confirm('将提取字段、复核字段、公式和结果保存到' + target + '？不保存原文或附件。')) return;
        save.disabled = true;
        try {
          if (host.backendState.connected) {
            const r = await apiFetch('/api/v1/capabilities/reviews',{method:'POST',body:JSON.stringify(payload)});
            if (!r.ok) throw Error(r.data.error);
          } else est.records.unshift({payload,updatedAt:new Date().toLocaleString()});
          await history.onclick(); toast('已保存流程记录。');
        } catch(e) { toast(e.message); }
        finally { save.disabled = false; }
      };
      left.append(calc);
    }

    const rFoot = document.createElement('div'); rFoot.className = 'sf-row';
    const rHint = document.createElement('span'); rHint.style.cssText = 'font-size:11px;color:var(--muted)';
    rHint.textContent = host.backendState.connected ? '确认后直接写入实库并联动刷新下方台账' : '确认后写入当前台账并刷新全页联动块';
    const bCommit = document.createElement('button'); bCommit.type = 'button'; bCommit.className = 'btn small primary';
    bCommit.textContent = `确认复核并入库 (${escapeHtml(blk.config.entityName || '项目')})`;
    bCommit.disabled = !isWorkspaceMode() || est.busy || !est.extracted || !tb || tb.config.dataSourceId !== 'ds_projects';
    if (!tb || tb.config.dataSourceId !== 'ds_projects') rHint.textContent = '入库前请关联项目台账。';
    bCommit.onclick = async () => {
      if (!est.extracted || !confirm('确认复核结果并创建一条项目台账记录？')) return;
      const payload = {};
      schemaFields.forEach(f => {
        const raw = inputs[f.key].value;
        payload[f.key] = f.type === 'number' ? (raw === '' ? NaN : Number(raw)) : raw;
      });
      bCommit.disabled = true;
      const res = await commitWriteAction(tb, blk.config.targetActionId || 'write:projects.create', payload, [], 'refresh');
      bCommit.disabled = false;
      if (!res.ok) return toast(res.error);
      est.message = '✓ 已成功复核入库：' + res.summary;
      renderCanvas();
    };
    rFoot.append(rHint, bCommit);
    right.append(rFoot);

    split.append(left, right);
    body.append(split);
  }

  // ===== Generic Block 15: Configurable Workflow Stage State Machine (workflow-stage) =====
  function renderWorkflowStageBlock(body, blk) {
    const tb = getTableById(blk.config.targetTableId);
    const ds = tb ? (DATA_SOURCES[tb.config.dataSourceId] || DATA_SOURCES.ds_projects) : DATA_SOURCES.ds_projects;
    const rows = tb ? getFilteredRowsForTable(tb) : ds.rows;
    const st = tb ? getTableState(tb.id) : null;
    const row = (st && st.activeRowId ? rows.find(r => r.id === st.activeRowId) : null) || rows[0] || null;
    const stages = Array.isArray(blk.config.stages) && blk.config.stages.length ? blk.config.stages : WORKFLOW_PRESETS.project_std.stages;
    const isStandardStatusFlow = stages.every(s => STATUSES.includes(s.key));

    if (!workflowStates.has(blk.id)) {
      workflowStates.set(blk.id, { checkedByKey: new Map(), customStageByEntity: new Map(), historyByEntity: new Map(), loadedEntities: new Set(), note: '' });
    }
    const wst = workflowStates.get(blk.id);

    const head = document.createElement('div'); head.className = 'block-head-lite';
    head.innerHTML = `<h3>${escapeHtml(blk.title)}</h3>`;
    const hRight = document.createElement('div'); hRight.style.cssText = 'display:flex;gap:5px;align-items:center;flex-wrap:wrap';
    const preSel = document.createElement('select'); preSel.className = 'sel-in';
    preSel.style.cssText = 'height:24px;padding:0 6px;font-size:11px;width:auto';
    preSel.title = '一键切换通用流程模板（展示同一块如何复用为不同专项业务）';
    Object.values(WORKFLOW_PRESETS).forEach(pr => {
      const o = document.createElement('option'); o.value = pr.id; o.textContent = pr.name;
      if (blk.config.workflowName === pr.name) o.selected = true;
      preSel.append(o);
    });
    preSel.onchange = () => {
      const pr = WORKFLOW_PRESETS[preSel.value]; if (!pr) return;
      blk.config.workflowName = pr.name;
      blk.config.stages = structuredClone(pr.stages);
      blk.config.allowRollback = pr.allowRollback;
      if (host.editMode) markDirty();
      renderCanvas();
      toast(`已切换流程模板：${pr.name}`);
    };
    hRight.append(preSel);
    head.append(hRight);
    body.append(head);

    if (!row) {
      body.innerHTML += '<div style="color:var(--muted);font-size:12px">请先绑定包含数据行的表格块</div>';
      return;
    }

    // Load persisted workflow history for this entity once when live backend connected
    const histCacheKey = `${row.id}::${blk.config.workflowName || ''}`;
    if (host.backendState.connected && !wst.loadedEntities.has(histCacheKey)) {
      wst.loadedEntities.add(histCacheKey);
      apiFetch(`/api/v1/capabilities/workflow/history?entityId=${encodeURIComponent(row.id)}&blockId=${encodeURIComponent(blk.id)}`).then(r => {
        if (r.ok && Array.isArray(r.data?.history)) {
          wst.historyByEntity.set(row.id, r.data.history);
          if (!isStandardStatusFlow && r.data.history.length && stages.some(s => s.key === r.data.history[0].toStage)) {
            wst.customStageByEntity.set(row.id, r.data.history[0].toStage);
          }
          renderCanvas();
        }
      }).catch(() => {});
    }

    const curStageKey = isStandardStatusFlow
      ? (stages.some(s => s.key === row.status) ? row.status : stages[0].key)
      : (wst.customStageByEntity.get(row.id) && stages.some(s => s.key === wst.customStageByEntity.get(row.id)) ? wst.customStageByEntity.get(row.id) : stages[0].key);
    const curIdx = Math.max(0, stages.findIndex(s => s.key === curStageKey));
    const curStage = stages[curIdx];
    const prevStage = curIdx > 0 ? stages[curIdx - 1] : null;
    const nextStage = curIdx < stages.length - 1 ? stages[curIdx + 1] : null;

    const wrap = document.createElement('div'); wrap.className = 'wf-wrap';

    // 1) Visual Horizontal Stepper
    const stepper = document.createElement('div'); stepper.className = 'wf-stepper';
    stages.forEach((sg, idx) => {
      const el = document.createElement('div');
      el.className = 'wf-step' + (idx < curIdx ? ' is-done' : idx === curIdx ? ' is-active' : '');
      el.innerHTML = `<span class="wf-step-num">${idx < curIdx ? '✓' : idx + 1}</span><span>${escapeHtml(sg.label)}</span>`;
      stepper.append(el);
    });
    wrap.append(stepper);

    // 2) Active Stage Action & Checklist Card
    const ckKey = `${row.id}::${curStage.key}`;
    if (!wst.checkedByKey.has(ckKey)) wst.checkedByKey.set(ckKey, new Set());
    const checkedSet = wst.checkedByKey.get(ckKey);
    const reqList = Array.isArray(curStage.checklist) ? curStage.checklist : [];
    const doneCount = reqList.filter(item => checkedSet.has(item)).length;

    const card = document.createElement('div'); card.className = 'wf-card';
    card.innerHTML = `<div class="sf-row">
        <div><b>${escapeHtml(row.bond || row.id)}</b> <span style="color:var(--muted);font-size:12px">· ${escapeHtml(row.issuer || '')} · ${row.amount ?? '—'}亿 / ${row.rate ?? '—'}%</span></div>
        <span class="badge accent">当前阶段：${escapeHtml(curStage.label)} · v${row._version || 1}</span>
      </div>
      <div style="font-size:11.5px;color:var(--muted)">${escapeHtml(curStage.desc || '完成以下必办检查项后可推进至下一流程节点')}</div>`;

    if (reqList.length) {
      const clHead = document.createElement('div'); clHead.className = 'sf-row';
      clHead.innerHTML = `<span style="font-size:11px;font-weight:600;color:var(--muted)">本阶段必办检查清单</span><span class="badge ${doneCount === reqList.length ? 'accent' : 'muted'}">已核验 ${doneCount}/${reqList.length}</span>`;
      const clBox = document.createElement('div'); clBox.className = 'wf-check-list';
      reqList.forEach(item => {
        const lbl = document.createElement('label'); lbl.className = 'wf-check-item';
        const ck = document.createElement('input'); ck.type = 'checkbox'; ck.checked = checkedSet.has(item);
        ck.disabled = !isWorkspaceMode();
        ck.onchange = () => {
          if (ck.checked) checkedSet.add(item); else checkedSet.delete(item);
          renderCanvas();
        };
        const sp = document.createElement('span'); sp.textContent = item;
        lbl.append(ck, sp); clBox.append(lbl);
      });
      card.append(clHead, clBox);
    }

    const noteIn = document.createElement('input'); noteIn.className = 'sel-in';
    noteIn.placeholder = '流转备注（可选，写入流程时间轴与审计日志）';
    noteIn.value = wst.note || '';
    noteIn.oninput = () => { wst.note = noteIn.value; };
    card.append(noteIn);

    const doTransition = async (targetStage, isRollback) => {
      if (!isWorkspaceMode()) return toast('普通用户视角仅限只读，无法推进业务流程');
      const chk = validateWorkflowTransition(curStage.key, stages, targetStage.key, [...checkedSet], isRollback);
      if (!chk.ok) return toast(chk.error);
      if (host.backendState.connected) {
        const r = await apiFetch('/api/v1/capabilities/workflow/transition', {
          method: 'POST',
          body: JSON.stringify({
            entityId: row.id,
            blockId: blk.id,
            workflowName: blk.config.workflowName || '业务流程',
            fromStage: curStage.key,
            toStage: targetStage.key,
            requiredChecklist: reqList,
            checkedItems: [...checkedSet],
            isRollback,
            expectedVersion: Number(row._version || 1),
            note: wst.note || '',
            operator: host.role === 'admin' ? '管理员' : '普通用户'
          })
        });
        if (!r.ok || !r.data?.ok) return toast(r.data?.error || '流程流转失败');
        if (!isStandardStatusFlow) wst.customStageByEntity.set(row.id, targetStage.key);
        const hList = wst.historyByEntity.get(row.id) || [];
        if (r.data.transition) hList.unshift(r.data.transition);
        wst.historyByEntity.set(row.id, hList);
        wst.note = '';
        applyWriteResult(tb, {
          ok: true,
          rows: r.data.rows,
          groupSummary: r.data.groupSummary || r.data.branchSummary,
          mutatedIds: r.data.mutatedIds || [row.id],
          summary: r.data.summary,
          audit: r.data.audit
        }, 'refresh');
      } else {
        // Offline pure state-machine transition
        if (isStandardStatusFlow) {
          const res = validateAndApplyWriteAction(DATA_SOURCES.ds_projects.rows, 'write:projects.update', {
            id: row.id, _version: Number(row._version || 1), status: targetStage.key
          });
          if (!res.ok) return toast(res.error);
          applyWriteResult(tb, {
            ...res,
            summary: `流程${isRollback ? '退回' : '推进'} ${row.name || row.id}：${curStage.key} → ${targetStage.key}`
          }, 'refresh');
        } else {
          wst.customStageByEntity.set(row.id, targetStage.key);
          toast(`✓ 流程${isRollback ? '退回' : '推进'} ${row.name || row.id}：${curStage.key} → ${targetStage.key}`);
        }
        const now = new Date();
        const ts = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}:${String(now.getSeconds()).padStart(2, '0')}`;
        const hList = wst.historyByEntity.get(row.id) || [];
        hList.unshift({ time: ts, fromStage: curStage.key, toStage: targetStage.key, operator: '管理员', note: wst.note || '' });
        wst.historyByEntity.set(row.id, hList);
        wst.note = '';
        renderCanvas();
      }
    };

    const actRow = document.createElement('div'); actRow.className = 'sf-row';
    const bBack = document.createElement('button'); bBack.type = 'button'; bBack.className = 'btn small';
    bBack.textContent = prevStage ? `← 退回「${prevStage.label}」` : '← 已在首阶段';
    bBack.disabled = !prevStage || blk.config.allowRollback === false || !isWorkspaceMode();
    bBack.onclick = () => prevStage && doTransition(prevStage, true);

    const bNext = document.createElement('button'); bNext.type = 'button'; bNext.className = 'btn small primary';
    bNext.textContent = nextStage ? `推进至「${nextStage.label}」 →` : '✓ 已完成全部流程阶段';
    bNext.disabled = !nextStage || !isWorkspaceMode();
    bNext.onclick = () => nextStage && doTransition(nextStage, false);

    actRow.append(bBack, bNext);
    card.append(actRow);
    wrap.append(card);

    // 3) Transition Audit Timeline for Active Project
    const hist = wst.historyByEntity.get(row.id) || [];
    const tl = document.createElement('div'); tl.className = 'wf-timeline';
    if (!hist.length) {
      tl.innerHTML = `<div class="wf-tl-item"><span>流转记录 · 点击下方表格任意行可切换项目；推进阶段后自动写入流转历史与审计日志</span></div>`;
    } else {
      hist.slice(0, 5).forEach(h => {
        const it = document.createElement('div'); it.className = 'wf-tl-item';
        it.innerHTML = `<span><b>${escapeHtml(h.fromStage)} → ${escapeHtml(h.toStage)}</b>${h.note ? ` · ${escapeHtml(h.note)}` : ''}</span><span>${escapeHtml(h.operator || '管理员')} · ${escapeHtml(h.time || '')}</span>`;
        tl.append(it);
      });
    }
    wrap.append(tl);
    body.append(wrap);
  }

  function registerAntigravity(source) {
    Object.assign(EXTRACTOR_SAMPLE_TEXTS, source.samples);
    Object.assign(WORKFLOW_PRESETS, source.workflows);
    Object.assign(BUTTON_JS_PRESETS, source.buttonScripts);
    importExamples.push(...source.importExamples);
    extensionBlocks.set('ai-doc-extractor', {
      section: 'documents', icon: 'text', name: 'Word 识别与复核', desc: 'DOCX 或文本，规则 / AI 提取、公式试算、人工复核与流程记录',
      render: renderAiDocExtractorBlock, steps: ['原文','提取','复核'],
      create(id, defaultTblId) {
        return {
              id, type: 'ai-doc-extractor', title: '文档识别与复核', span: 6, visible: true,
              config: {
                targetTableId: defaultTblId, targetActionId: 'write:projects.create', entityName: '通用项目',
                promptHint: '识别项目名称、负责主体、计划规模、已落地规模、达成指数、周期、等级、分类与目标日期',
                sampleText: '',
                fields: ['name', 'org', 'budget', 'actual', 'metric', 'cycle', 'grade', 'category', 'team', 'status', 'dueDate']
              }
            };
      }
    });
    extensionBlocks.set('workflow-stage', {
      section: 'controls', icon: 'branch', name: '流程阶段推进', desc: '步骤条、必办清单与阶段操作',
      render: renderWorkflowStageBlock, relation: 'row-sync', steps: ['准备','审核','完成'],
      create(id, defaultTblId) {
        return {
              id, type: 'workflow-stage', title: '🔀 通用业务流程阶段推进', span: 6, visible: true,
              config: {
                targetTableId: defaultTblId,
                workflowName: WORKFLOW_PRESETS.project_std.name,
                statusField: 'status',
                allowRollback: true,
                stages: WORKFLOW_PRESETS.project_std.stages.map(s => ({ ...s, checklist: [...s.checklist] }))
              }
            };
      }
    });
  }
  registerAntigravity(source);
  return { heuristicExtractEntity, EXTRACTOR_SAMPLE_TEXTS, WORKFLOW_PRESETS, validateWorkflowTransition };
}
