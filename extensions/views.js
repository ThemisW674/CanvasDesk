export function register(host, source) {
  const { CANVAS_STARTER_TEMPLATES, CUSTOM_CODE_PRESETS, PLUGIN_REGISTRY, PROJECT_ROWS,
    escapeHtml, extensionBlocks, getFilteredRowsForTable, getPageState, getTableById, getTableState,
    makeTableConfig, markDirty, pushContextToAllSandboxes, renderCanvas, runBoundAction, toast } = host;
  function computePivotMatrix(rows, rowField, colField, valueField, agg = 'sum') {
    const rowSet = new Set(), colSet = new Set();
    const bucket = new Map();
    (rows || []).forEach(r => {
      const rk = String(r[rowField] ?? '未分类');
      const ck = String(r[colField] ?? '未分类');
      rowSet.add(rk); colSet.add(ck);
      const k = rk + '\u0000' + ck;
      if (!bucket.has(k)) bucket.set(k, []);
      bucket.get(k).push(r);
    });
    const rowKeys = [...rowSet], colKeys = [...colSet];
    const calc = arr => {
      if (!arr || !arr.length) return null;
      if (agg === 'count') return arr.length;
      const nums = arr.map(x => Number(x[valueField])).filter(Number.isFinite);
      if (!nums.length) return null;
      const sum = nums.reduce((a, b) => a + b, 0);
      return agg === 'avg' ? sum / nums.length : sum;
    };
    const cells = {};
    const rowTotals = {}, colTotals = {};
    let maxVal = 0;
    rowKeys.forEach(rk => {
      cells[rk] = {};
      const rAll = [];
      colKeys.forEach(ck => {
        const arr = bucket.get(rk + '\u0000' + ck) || [];
        rAll.push(...arr);
        const v = calc(arr);
        cells[rk][ck] = v;
        if (v != null && Math.abs(v) > maxVal) maxVal = Math.abs(v);
      });
      rowTotals[rk] = calc(rAll);
    });
    colKeys.forEach(ck => {
      const cAll = [];
      rowKeys.forEach(rk => { cAll.push(...(bucket.get(rk + '\u0000' + ck) || [])); });
      colTotals[ck] = calc(cAll);
    });
    const grandTotal = calc(rows || []);
    return { rowKeys, colKeys, cells, rowTotals, colTotals, grandTotal, maxVal };
  }

  function renderRadarPluginBlock(body, blk) {
    const tb = getTableById(blk.config.targetTableId);
    const rows = tb ? getFilteredRowsForTable(tb) : PROJECT_ROWS;
    const th = Number(blk.config.thresholdBp) || 20;
    const alerts = rows.filter(r => (r.delta != null ? Number(r.delta) : (r.spreadBp != null ? Number(r.spreadBp) : Math.round(((Number(r.metric ?? r.rate) || 0) - 2.32) * 100))) >= th);
    body.innerHTML = `<div class="block-head-lite"><h3>${blk.title} <span class="badge purple">插件块</span></h3><span class="badge warn">偏离 ≥ +${th}Δ：${alerts.length} 条</span></div>
      <div style="display:flex;gap:6px;flex-wrap:wrap">${alerts.slice(0, 8).map(r => `<span class="badge warn">${escapeHtml(r.name || r.bond || r.team)} · ${r.metric ?? r.rate}% (+${r.delta ?? r.spreadBp ?? Math.round(((r.metric ?? r.rate) - 2.32) * 100)}Δ)</span>`).join('') || '<span class="badge good">当前无超阈值偏离</span>'}</div>`;
  }

  // ===== Universal Block 9: DataView (Kanban / Calendar / Timeline / Cards) =====
  function renderDataViewBlock(body, blk) {
    const tb = getTableById(blk.config.targetTableId);
    const rows = (tb ? getFilteredRowsForTable(tb) : PROJECT_ROWS).slice(0, Number(blk.config.limit) || 20);
    const mode = blk.config.viewMode || 'kanban';
    const gField = blk.config.groupField || 'status';
    const dField = blk.config.dateField || 'dueDate';
    const tField = blk.config.titleField || 'name';
    const mField = blk.config.metricField || 'budget';

    const bar = document.createElement('div'); bar.className = 'dv-bar';
    bar.innerHTML = `<div style="display:flex;align-items:center;gap:6px"><h3 style="margin:0;font-size:13px">${escapeHtml(blk.title)}</h3><span class="badge accent">${rows.length} 条</span></div>`;
    const modes = document.createElement('div'); modes.className = 'dv-modes';
    [['kanban', '看板'], ['calendar', '日历'], ['timeline', '时间轴'], ['cards', '卡片']].forEach(([m, label]) => {
      const b = document.createElement('button'); b.type = 'button'; b.textContent = label;
      if (mode === m) b.className = 'active';
      b.onclick = e => { e.stopPropagation(); blk.config.viewMode = m; if (host.editMode) markDirty(); renderCanvas(); };
      modes.append(b);
    });
    bar.append(modes); body.append(bar);

    const pickRow = r => {
      if (!tb) return;
      getTableState(tb.id).activeRowId = r.id;
      renderCanvas();
      toast(`已联动聚焦：${r[tField] || r.id}`);
    };

    if (mode === 'kanban') {
      const wrap = document.createElement('div'); wrap.className = 'dv-kanban';
      const cols = new Map();
      rows.forEach(r => { const g = String(r[gField] ?? '默认'); if (!cols.has(g)) cols.set(g, []); cols.get(g).push(r); });
      [...cols.entries()].slice(0, 4).forEach(([g, list]) => {
        const col = document.createElement('div'); col.className = 'dv-kcol';
        col.innerHTML = `<div class="dv-khead"><span>${escapeHtml(g)}</span><span class="badge muted">${list.length}</span></div>`;
        list.slice(0, 4).forEach(r => {
          const c = document.createElement('div'); c.className = 'dv-kcard';
          c.innerHTML = `<b>${escapeHtml(r[tField] || r.branch || r.id)}</b><span style="color:var(--muted)">${escapeHtml(r.issuer || r.branch || '')}</span><div style="display:flex;justify-content:space-between"><span class="badge accent">${escapeHtml(r.tenor || r.tag || '—')}</span><b>${escapeHtml(r[mField] ?? '—')}</b></div>`;
          c.onclick = () => pickRow(r);
          col.append(c);
        });
        wrap.append(col);
      });
      body.append(wrap);
    } else if (mode === 'calendar') {
      const wrap = document.createElement('div'); wrap.className = 'dv-cal';
      const byDay = new Map();
      rows.forEach(r => { const d = String(r[dField] ?? '未排期'); if (!byDay.has(d)) byDay.set(d, []); byDay.get(d).push(r); });
      [...byDay.entries()].sort((a, b) => a[0].localeCompare(b[0])).slice(0, 12).forEach(([d, list]) => {
        const sum = list.reduce((s, r) => s + (Number(r[mField]) || 0), 0);
        const cell = document.createElement('div'); cell.className = 'dv-cal-cell';
        cell.innerHTML = `<div style="display:flex;justify-content:space-between"><b>${escapeHtml(d)}</b><span class="badge accent">${list.length}笔</span></div>
          <div style="color:var(--muted)">${escapeHtml(list[0]?.[tField] || '—')} 等</div>
          <div style="color:var(--good);font-weight:700">合计 ${sum.toFixed(1)}</div>`;
        cell.onclick = () => pickRow(list[0]);
        wrap.append(cell);
      });
      body.append(wrap);
    } else if (mode === 'timeline') {
      const wrap = document.createElement('div'); wrap.className = 'dv-tl';
      rows.slice(0, 6).forEach(r => {
        const item = document.createElement('div'); item.className = 'dv-tl-item';
        item.innerHTML = `<div><b>${escapeHtml(r[tField] || r.branch || r.id)}</b> <span style="color:var(--muted)">${escapeHtml(r.issuer || '')}</span></div>
          <div style="display:flex;gap:6px;align-items:center"><span class="badge muted">${escapeHtml(r[dField] || '—')}</span><span class="badge good">${escapeHtml(r[gField] || '—')}</span></div>`;
        item.onclick = () => pickRow(r);
        wrap.append(item);
      });
      body.append(wrap);
    } else {
      const wrap = document.createElement('div'); wrap.className = 'dv-cards';
      rows.slice(0, 8).forEach(r => {
        const c = document.createElement('div'); c.className = 'dv-kcard';
        c.innerHTML = `<div style="display:flex;justify-content:space-between"><b>${escapeHtml(r[tField] || r.branch || r.id)}</b><span class="badge accent">${escapeHtml(r.rate != null ? r.rate + '%' : '—')}</span></div>
          <span style="color:var(--muted)">${escapeHtml(r.issuer || r.branch || '')}</span>
          <div style="display:flex;justify-content:space-between;font-size:11px"><span>${escapeHtml(r[gField] || '—')}</span><b>${escapeHtml(r[mField] ?? '—')}</b></div>`;
        c.onclick = () => pickRow(r);
        wrap.append(c);
      });
      body.append(wrap);
    }
  }

  // ===== Universal Block 10: Pivot & Cross-Tab Heatmap Matrix =====
  function renderPivotMatrixBlock(body, blk) {
    const tb = getTableById(blk.config.targetTableId);
    const rows = tb ? getFilteredRowsForTable(tb) : PROJECT_ROWS;
    const rF = blk.config.rowField || 'team';
    const cF = blk.config.colField || 'category';
    const vF = blk.config.valueField || 'budget';
    const agg = blk.config.agg || 'sum';
    const heat = blk.config.heatmap !== false;
    const pv = computePivotMatrix(rows, rF, cF, vF, agg);

    const head = document.createElement('div'); head.className = 'dv-bar';
    head.innerHTML = `<div style="display:flex;align-items:center;gap:6px"><h3 style="margin:0;font-size:13px">${escapeHtml(blk.title)}</h3><span class="badge muted">${escapeHtml(rF)} × ${escapeHtml(cF)}</span></div>`;
    const sw = document.createElement('div'); sw.className = 'dv-modes';
    [['sum', '求和'], ['avg', '均值'], ['count', '笔数']].forEach(([m, label]) => {
      const b = document.createElement('button'); b.type = 'button'; b.textContent = label;
      if (agg === m) b.className = 'active';
      b.onclick = e => { e.stopPropagation(); blk.config.agg = m; if (host.editMode) markDirty(); renderCanvas(); };
      sw.append(b);
    });
    head.append(sw); body.append(head);

    const fmt = v => v == null ? '—' : (agg === 'count' ? String(v) : v.toFixed(1));
    const wrap = document.createElement('div'); wrap.className = 'pivot-wrap';
    const tbl = document.createElement('table'); tbl.className = 'pivot-tbl';
    tbl.innerHTML = `<thead><tr><th>${escapeHtml(rF)} \\ ${escapeHtml(cF)}</th>${pv.colKeys.map(ck => `<th>${escapeHtml(ck)}</th>`).join('')}<th>合计</th></tr></thead>
      <tbody>${pv.rowKeys.map(rk => `<tr><td class="pv-rowh">${escapeHtml(rk)}</td>${pv.colKeys.map(ck => {
        const v = pv.cells[rk][ck];
        const alpha = heat && v != null && pv.maxVal > 0 ? (0.06 + 0.28 * (Math.abs(v) / pv.maxVal)).toFixed(2) : 0;
        const bg = alpha ? ` style="background:rgba(36,87,197,${alpha})"` : '';
        return `<td class="pv-num"${bg}>${fmt(v)}</td>`;
      }).join('')}<td class="pv-num" style="font-weight:700">${fmt(pv.rowTotals[rk])}</td></tr>`).join('')}
      <tr class="pv-total"><td class="pv-rowh">总计</td>${pv.colKeys.map(ck => `<td class="pv-num">${fmt(pv.colTotals[ck])}</td>`).join('')}<td class="pv-num" style="color:var(--accent)">${fmt(pv.grandTotal)}</td></tr></tbody>`;
    wrap.append(tbl); body.append(wrap);
  }

  // ===== Universal Block 11: Dynamic Parameter Form & Live Simulator =====
  function renderParamFormBlock(body, blk) {
    const ps = getPageState();
    const fields = Array.isArray(blk.config.fields) ? blk.config.fields : [];
    const head = document.createElement('div'); head.className = 'block-head-lite';
    head.innerHTML = `<h3>${escapeHtml(blk.title)}</h3><span class="badge good">${blk.config.mode === 'action-submit' ? '动作提交模式' : '实时状态联动'}</span>`;
    body.append(head);

    const grid = document.createElement('div'); grid.className = 'pf-grid';
    fields.forEach(f => {
      const item = document.createElement('div'); item.className = 'pf-item';
      const curVal = ps[f.key] !== undefined ? ps[f.key] : (f.min ?? '');
      const lbl = document.createElement('label');
      const valSpan = document.createElement('b');
      valSpan.textContent = `${curVal}${f.unit || ''}`;
      lbl.innerHTML = `<span>${escapeHtml(f.label)}</span>`;
      lbl.append(valSpan);
      item.append(lbl);

      if (f.input === 'range' || f.input === 'number') {
        const inp = document.createElement('input');
        inp.type = f.input;
        if (f.min != null) inp.min = f.min;
        if (f.max != null) inp.max = f.max;
        if (f.step != null) inp.step = f.step;
        inp.value = curVal;
        if (f.input === 'number') inp.className = 'sel-in';
        inp.oninput = () => {
          const nv = Number(inp.value);
          ps[f.key] = nv;
          valSpan.textContent = `${nv}${f.unit || ''}`;
          pushContextToAllSandboxes();
        };
        item.append(inp);
      } else if (f.input === 'select') {
        const sel = document.createElement('select'); sel.className = 'sel-in';
        (f.options || []).forEach(opt => {
          const o = document.createElement('option'); o.value = opt; o.textContent = opt;
          if (String(curVal) === opt) o.selected = true;
          sel.append(o);
        });
        sel.onchange = () => { ps[f.key] = sel.value; valSpan.textContent = sel.value; pushContextToAllSandboxes(); };
        item.append(sel);
      } else if (f.input === 'toggle') {
        const ck = document.createElement('input'); ck.type = 'checkbox'; ck.checked = Boolean(curVal);
        ck.onchange = () => { ps[f.key] = ck.checked; valSpan.textContent = ck.checked ? '开' : '关'; pushContextToAllSandboxes(); };
        item.append(ck);
      } else {
        const inp = document.createElement('input'); inp.type = 'text'; inp.className = 'sel-in'; inp.value = String(curVal ?? '');
        inp.oninput = () => { ps[f.key] = inp.value; valSpan.textContent = inp.value; pushContextToAllSandboxes(); };
        item.append(inp);
      }
      grid.append(item);
    });
    body.append(grid);
    if (blk.config.mode === 'action-submit') {
      const foot = document.createElement('div'); foot.style.cssText = 'display:flex;justify-content:flex-end;margin-top:8px';
      const btn = document.createElement('button'); btn.type = 'button'; btn.className = 'btn small primary';
      btn.textContent = blk.config.submitLabel || '提交授权动作';
      btn.onclick = () => runBoundAction({ targetTableId: blk.config.targetTableId, action: blk.config.actionId || 'apiMock', actionPayload: { ...ps } });
      foot.append(btn); body.append(foot);
    }
  }

  function registerLegacy(source) {
    Object.assign(CUSTOM_CODE_PRESETS, source.presets);
    Object.assign(PLUGIN_REGISTRY, {
      'share-progress': { id: 'share-progress', name: '达成进度条插件', version: 'v1.0.2', target: 'table', desc: '通过 FinGrid.registerPlugin 注入可视化占比进度条列，零入侵内核。', params: { warnPct: 35 } },
      'spread-heatmap': { id: 'spread-heatmap', name: '偏离度热力染色插件', version: 'v1.1.0', target: 'table', desc: '指标偏离超阈值自动淡红预警，低于基线淡蓝高亮。', params: { thresholdBp: 20 } },
      'daily-summary': { id: 'daily-summary', name: '一键协同日报摘要插件', version: 'v1.0.0', target: 'canvas', action: 'copySummary', desc: '向工具栏开放日报摘要复制动作，自动汇总当前筛选结果。', params: { prefix: '【工作台日报】' } }
    });
    PLUGIN_REGISTRY['share-progress'].columns = ds => {
      const hasProgCols = (ds.columns.some(c => c.key === 'actual') && ds.columns.some(c => c.key === 'budget')) || (ds.columns.some(c => c.key === 'own') && ds.columns.some(c => c.key === 'amount'));
      return hasProgCols ? [{
        key: '__plug_prog', label: '达成进度(插件)', width: 130, align: 'left', isPlugin: true,
        render(td, r) {
          const pct = Math.min(100, Math.round((Number(r.actual ?? r.own) / (Number(r.budget ?? r.amount) || 1)) * 100));
          td.innerHTML = `<div class="prog-wrap"><div class="prog-track"><div class="prog-fill" style="width:${pct}%;background:${pct >= (PLUGIN_REGISTRY['share-progress'].params.warnPct || 35) ? 'var(--good)' : 'var(--accent)'}"></div></div><span style="font-size:11px;min-width:30px;text-align:right">${pct}%</span></div>`;
        }
      }] : [];
    };
    PLUGIN_REGISTRY['spread-heatmap'].decorate = (td, c, r) => {
      const heatTh = PLUGIN_REGISTRY['spread-heatmap'].params.thresholdBp || 20;
      if (c.key === 'delta' || c.key === 'metric' || c.key === 'spreadBp' || c.key === 'rate') {
        const bp = r.delta != null ? Number(r.delta) : (r.spreadBp != null ? Number(r.spreadBp) : Math.round(((Number(r.metric ?? r.rate) || 0) - 2.32) * 100));
        if (bp >= heatTh) { td.style.background = 'var(--bad-bg)'; td.style.color = 'var(--bad)'; td.style.fontWeight = '700'; }
        else if (bp <= -heatTh) { td.style.background = 'var(--good-bg)'; td.style.color = 'var(--good)'; td.style.fontWeight = '700'; }
      }
    };

    extensionBlocks.set('data-view', {
      section: 'display', icon: 'layout', name: '多视图集合', desc: '看板、日历、时间轴与卡片',
      render: renderDataViewBlock, steps: ['看板','日历','时间轴','卡片'],
      create(id, defaultTblId) {
        return { id, type: 'data-view', title: '通用多视图集合（看板/日历/时间轴）', span: 6, visible: true, config: { targetTableId: defaultTblId, viewMode: 'kanban', groupField: 'status', dateField: 'dueDate', titleField: 'name', metricField: 'budget', limit: 18 } };
      }
    });
    extensionBlocks.set('param-form', {
      section: 'controls', icon: 'filter', name: '参数试算表单', desc: '用滑块调整参数，联动试算结果',
      render: renderParamFormBlock, relation: 'state-drive', preview: '<label>输入参数<input type="range" disabled></label><p>试算结果　50</p>',
      create(id, defaultTblId) {
        return {
              id, type: 'param-form', title: '参数试算与输入表单', span: 4, visible: true,
              config: {
                mode: 'state-sim', targetTableId: defaultTblId,
                fields: [
                  { key: 'shiftDelta', label: '指标偏移', input: 'range', min: -30, max: 50, step: 5, unit: 'Δ' },
                  { key: 'minBudget', label: '规模门槛', input: 'range', min: 0, max: 25, step: 5, unit: '' }
                ]
              }
            };
      }
    });
    extensionBlocks.set('pivot-matrix', {
      section: 'analysis', icon: 'grid', name: '透视热力矩阵', desc: '按行列分组汇总，突出数值差异',
      render: renderPivotMatrixBlock, preview: '<div class="cd-pick-flow"><span>18</span><span>27</span><span>36</span></div>',
      create(id, defaultTblId) {
        return { id, type: 'pivot-matrix', title: '通用交叉透视热力矩阵', span: 6, visible: true, config: { targetTableId: defaultTblId, rowField: 'team', colField: 'category', valueField: 'budget', agg: 'sum', heatmap: true } };
      }
    });
    extensionBlocks.set('radar-plugin', {
      section: 'analysis', icon: 'chart', name: '偏离提醒', desc: '列出超过阈值的记录',
      render: renderRadarPluginBlock, preview: '<div class="sf-sec">样例 01　＋ 12%　偏离提醒</div>',
      create(id, defaultTblId) {
        return { id, type: 'radar-plugin', title: '偏离提醒', span: 6, visible: true, config: { targetTableId: defaultTblId, thresholdBp: 20 } };
      }
    });

    CANVAS_STARTER_TEMPLATES.unshift(
      {
        id: 'analytics_cockpit', name: '指标图表驾驶舱', desc: 'KPI 指标 + 周期曲线 + 偏离对比 + 样本散点 + 完整 FinGrid',
        thumbSvg: '<svg viewBox="0 0 180 72"><rect x="8" y="6" width="36" height="14" rx="3" fill="var(--line)"/><rect x="49" y="6" width="36" height="14" rx="3" fill="var(--line)"/><rect x="90" y="6" width="36" height="14" rx="3" fill="var(--line)"/><rect x="131" y="6" width="41" height="14" rx="3" fill="var(--line)"/><rect x="8" y="25" width="79" height="22" rx="4" fill="var(--surface)" stroke="var(--accent)"/><polyline fill="none" stroke="var(--accent)" stroke-width="1.6" points="14,42 36,34 58,36 80,29"/><rect x="93" y="25" width="79" height="22" rx="4" fill="var(--surface)" stroke="var(--line-strong)"/><rect x="128" y="30" width="24" height="5" rx="2" fill="var(--bad)"/><rect x="108" y="38" width="20" height="5" rx="2" fill="var(--good)"/><rect x="8" y="52" width="164" height="15" rx="3" fill="var(--line)"/></svg>',
        build: (id, name, dsId) => ({
          schemaVersion: '1.0.0', id, name, subtitle: '指标分析驾驶舱', icon: '📈', hostTheme: 'neutral', pageMode: 'dashboard', scopedCss: '',
          plugins: { 'share-progress': true, 'spread-heatmap': false, 'daily-summary': true },
          blocks: [
            { id: `${id}_kpi`, type: 'kpi-group', title: '核心指标', span: 12, visible: true, config: { targetTableId: `${id}_tbl`, groupTitleSize: 11.5, groupNumSize: 21, cards: [
              { id: `${id}_k1`, label: '命中条数', metric: 'count', unit: '条', tone: 'accent', width: null, color: '', titleSize: null, numSize: null },
              { id: `${id}_k2`, label: '计划规模', metric: 'sum_budget', unit: '', tone: 'good', width: null, color: '', titleSize: null, numSize: null },
              { id: `${id}_k3`, label: '已落地规模', metric: 'sum_actual', unit: '', tone: 'warn', width: null, color: '', titleSize: null, numSize: null },
              { id: `${id}_k4`, label: '综合落地率', metric: 'ratio', unit: '%', tone: 'accent', width: null, color: '', titleSize: null, numSize: null }
            ] } },
            { id: `${id}_c1`, type: 'chart-deck', title: '周期指标曲线 vs 基线', span: 6, visible: true, config: { targetTableId: `${id}_tbl`, chartType: 'yield-curve', metricField: 'metric', agg: 'avg' } },
            { id: `${id}_c2`, type: 'chart-deck', title: '偏离度正负双向对比 (Δ)', span: 6, visible: true, config: { targetTableId: `${id}_tbl`, chartType: 'spread-diverging' } },
            { id: `${id}_c3`, type: 'chart-deck', title: '周期 × 达成指数散点拟合', span: 6, visible: true, config: { targetTableId: `${id}_tbl`, chartType: 'tenor-scatter' } },
            { id: `${id}_c4`, type: 'chart-deck', title: '曲线 × 规模双联同步图', span: 6, visible: true, config: { targetTableId: `${id}_tbl`, chartType: 'dual-volume-rate' } },
            { id: `${id}_tbl`, type: 'fin-grid', title: '明细样本台账', span: 12, visible: true, config: makeTableConfig(dsId, { height: 280, density: 'compact' }) }
          ]
        })
      },
      {
        id: 'ledger_std', name: '极简台账工作页', desc: '搜索筛选栏 + 全宽 FinGrid 高密表格 + 下方走势与排名双图',
        thumbSvg: '<svg viewBox="0 0 180 72"><rect x="8" y="7" width="164" height="10" rx="3" fill="var(--line)"/><rect x="8" y="21" width="164" height="27" rx="4" fill="var(--surface)" stroke="var(--accent)"/><line x1="8" y1="29" x2="172" y2="29" stroke="var(--line)"/><rect x="8" y="52" width="79" height="14" rx="3" fill="var(--line)"/><rect x="93" y="52" width="79" height="14" rx="3" fill="var(--line)"/></svg>',
        build: (id, name, dsId) => ({
          schemaVersion: '1.0.0', id, name, subtitle: '台账与图表', icon: '📋', hostTheme: 'neutral', pageMode: 'workspace', scopedCss: '',
          plugins: { 'share-progress': true, 'spread-heatmap': false, 'daily-summary': true },
          blocks: [
            { id: `${id}_tb`, type: 'toolbar', title: '检索与操作', span: 12, visible: true, config: { controls: [
              { id: `${id}_s`, kind: 'search', label: '搜索', zone: 'row1-left', targetTableId: `${id}_tbl`, placeholder: '输入关键词检索…', width: 224, color: '' },
              { id: `${id}_new`, kind: 'button', label: '＋ 新增记录', zone: 'row1-right', targetTableId: `${id}_tbl`, action: 'write:projects.create', isWrite: true, confirmBeforeRun: false, afterSuccess: 'refresh', width: null, color: '#2563EB' },
              { id: `${id}_e`, kind: 'button', label: '导出 CSV', zone: 'row1-right', targetTableId: `${id}_tbl`, action: 'exportCsv', width: null, color: '' }
            ] } },
            { id: `${id}_tbl`, type: 'fin-grid', title: '主数据台账', span: 12, visible: true, config: makeTableConfig(dsId, { height: 320 }) },
            { id: `${id}_c1`, type: 'chart-deck', title: '历史指标走势（断线不插值）', span: 6, visible: true, config: { targetTableId: `${id}_tbl`, chartType: 'valuation-trend' } },
            { id: `${id}_c2`, type: 'chart-deck', title: '团队规模排名柱图', span: 6, visible: true, config: { targetTableId: `${id}_tbl`, chartType: 'ranked-bar', groupBy: 'team', metricField: 'budget', agg: 'sum' } }
          ]
        })
      },
      {
        id: 'code_studio', name: '参数试算与代码画布', desc: '参数试算滑块 + 沙箱可编程代码块 + 活跃行详情档案',
        thumbSvg: '<svg viewBox="0 0 180 72"><rect x="8" y="8" width="52" height="32" rx="4" fill="var(--surface)" stroke="var(--line-strong)"/><rect x="66" y="8" width="106" height="32" rx="4" fill="var(--surface)" stroke="var(--purple)"/><text x="119" y="28" text-anchor="middle" font-size="11" fill="var(--purple)" font-family="monospace">&lt;/&gt; JS</text><rect x="8" y="45" width="106" height="20" rx="3" fill="var(--line)"/><rect x="120" y="45" width="52" height="20" rx="3" fill="var(--line)"/></svg>',
        build: (id, name, dsId) => ({
          schemaVersion: '1.0.0', id, name, subtitle: '参数与自定义代码', icon: '🧪', hostTheme: 'neutral', pageMode: 'dashboard', scopedCss: '',
          pageState: { shiftDelta: 10, minBudget: 0, targetRatio: 30 },
          plugins: { 'share-progress': true, 'spread-heatmap': false, 'daily-summary': true },
          blocks: [
            { id: `${id}_pf`, type: 'param-form', title: '试算参数', span: 4, visible: true, config: { mode: 'state-sim', targetTableId: `${id}_tbl`, fields: [
              { key: 'shiftDelta', label: '指标偏移', input: 'range', min: -30, max: 50, step: 5, unit: 'Δ' },
              { key: 'minBudget', label: '规模门槛', input: 'range', min: 0, max: 25, step: 5, unit: '' }
            ] } },
            { id: `${id}_cc`, type: 'custom-code', title: '自定义代码功能块', span: 8, visible: true, config: { mode: 'sandbox-js', folderId: source.registryId, targetTableId: `${id}_tbl`, height: 215, html: CUSTOM_CODE_PRESETS.calculator.html, css: CUSTOM_CODE_PRESETS.calculator.css, js: CUSTOM_CODE_PRESETS.calculator.js, allowActions: ['copySummary', 'exportCsv'], presetName: '交互式参数/指标试算器' } },
            { id: `${id}_tbl`, type: 'fin-grid', title: '数据样本表', span: 8, visible: true, config: makeTableConfig(dsId, { height: 280, density: 'compact' }) },
            { id: `${id}_di`, type: 'detail-inspector', title: '实体详情档案', span: 4, visible: true, config: { targetTableId: `${id}_tbl`, columns: 2, showSparkline: true } }
          ]
        })
      },
    );
  }
  registerLegacy(source);
  return { computePivotMatrix };
}
