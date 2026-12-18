export function register(host, source) {
  const { FINANCIAL_CHART_TEMPLATES, extensionCharts, escapeHtml } = host;
  function registerLegacyCharts(legacyCharts) {
    FINANCIAL_CHART_TEMPLATES.unshift(...legacyCharts.slice(0, 6));
    FINANCIAL_CHART_TEMPLATES.push(...legacyCharts.slice(6));
    for (const template of legacyCharts) extensionCharts.set(template.id, renderLegacyChart);
  }

  function renderLegacyChart(kind, list, opts) {
    const W = 520, H = 200;
    const palette = ['#2563eb', '#60a5fa', '#dc2626', '#1e40af', '#64748b', '#93c5fd', '#334155'];
    const numMetric = r => Number(r.metric ?? r.rate);
    const numBase = (r, fb = 2.25) => Number(r.baseline ?? r.bench) || fb;
    const numBudget = r => Number(r.budget ?? r.amount) || 0;
    const numActual = r => Number(r.actual ?? r.own) || 0;
    const numDelta = r => (r.delta != null ? Number(r.delta) : (r.spreadBp != null ? Number(r.spreadBp) : Math.round(((numMetric(r) || 2.3) - numBase(r)) * 100)));
    const rowCycle = r => String(r.cycle || r.term || r.tenor || 'Q3');
    const rowGrade = r => String(r.grade || r.rating || 'A+');
    const rowLabel = r => String(r.name || r.bond || r.team || r.branch || r.id || '');
    const useQ = list.some(r => /^Q[1-4]$/.test(rowCycle(r)));
    const buckets = useQ ? ['Q1', 'Q2', 'Q3', 'Q4'] : ['1Y', '2Y', '3Y', '5Y'];
    const baseLookup = useQ ? { Q1: 2.05, Q2: 2.18, Q3: 2.32, Q4: 2.46 } : { '1Y': 2.05, '2Y': 2.18, '3Y': 2.32, '5Y': 2.46 };

    if (kind === 'yield-curve') {
      const pts = buckets.map(t => {
        const sub = list.filter(r => rowCycle(r) === t && Number.isFinite(numMetric(r)));
        const avg = sub.length ? sub.reduce((s, r) => s + numMetric(r), 0) / sub.length : null;
        const bAvg = sub.length ? sub.reduce((s, r) => s + numBase(r, baseLookup[t]), 0) / sub.length : baseLookup[t];
        return { t, n: sub.length, avg, bAvg };
      });
      const vals = pts.flatMap(p => [p.avg, p.bAvg]).filter(v => v != null);
      const minV = Math.min(...vals) - 0.14, maxV = Math.max(...vals) + 0.16;
      const padL = 46, padR = 26, padT = 26, padB = 30;
      const xOf = i => padL + (i / (buckets.length - 1)) * (W - padL - padR);
      const yOf = v => padT + (1 - (v - minV) / Math.max(0.01, maxV - minV)) * (H - padT - padB);
      const bLine = pts.map((p, i) => `${xOf(i).toFixed(1)},${yOf(p.bAvg).toFixed(1)}`).join(' ');
      const cLine = pts.map((p, i) => p.avg == null ? null : `${xOf(i).toFixed(1)},${yOf(p.avg).toFixed(1)}`).filter(Boolean).join(' ');
      return `<svg viewBox="0 0 ${W} ${H}">
        ${[0, 0.5, 1].map(f => {
          const y = padT + f * (H - padT - padB);
          const v = maxV - f * (maxV - minV);
          return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="var(--line)" stroke-dasharray="3 3"/>
            <text x="${padL - 6}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="10.5" fill="var(--muted)">${v.toFixed(2)}%</text>`;
        }).join('')}
        <polyline fill="none" stroke="var(--muted)" stroke-width="1.6" stroke-dasharray="5 4" points="${bLine}"/>
        <polyline fill="none" stroke="var(--accent)" stroke-width="2.4" points="${cLine}"/>
        ${pts.map((p, i) => {
          const x = xOf(i), yb = yOf(p.bAvg);
          const d = p.avg != null ? Math.round((p.avg - p.bAvg) * 100) : null;
          return `<circle cx="${x.toFixed(1)}" cy="${yb.toFixed(1)}" r="3" fill="var(--muted)"/>
            <text x="${x.toFixed(1)}" y="${H - 10}" text-anchor="middle" font-size="11" fill="var(--muted)">${p.t} (${p.n}条)</text>` +
            (p.avg != null ? `<circle cx="${x.toFixed(1)}" cy="${yOf(p.avg).toFixed(1)}" r="4.5" fill="var(--accent)"><title>${p.t}: 均值 ${p.avg.toFixed(2)}% / 基线 ${p.bAvg.toFixed(2)}% (${d >= 0 ? '+' : ''}${d}Δ)</title></circle>
              <text x="${x.toFixed(1)}" y="${(yOf(p.avg) - 9).toFixed(1)}" text-anchor="middle" font-size="11" font-weight="700" fill="var(--ink)">${p.avg.toFixed(2)}% <tspan fill="${d >= 0 ? 'var(--bad)' : 'var(--good)'}" font-size="10">(${d >= 0 ? '+' : ''}${d}Δ)</tspan></text>` : '');
        }).join('')}
        <text x="${W - padR}" y="14" text-anchor="end" font-size="10.5" fill="var(--muted)">实线：样本均值 · 虚线：平台基线</text>
      </svg>`;
    }

    if (kind === 'valuation-trend') {
      const base = list.reduce((s, r) => s + (numMetric(r) || 2.3), 0) / list.length;
      const days = ['11-28', '11-29', '12-01', '12-02', '12-03', '12-04', '12-05', '12-08', '12-09', '12-10'];
      const vals = [base + 0.08, base + 0.05, base + 0.06, base + 0.03, null, base + 0.01, base - 0.02, base - 0.01, base + 0.02, base];
      const real = vals.filter(v => v != null);
      const minV = Math.min(...real) - 0.05, maxV = Math.max(...real) + 0.05;
      const padL = 46, padR = 20, padT = 26, padB = 30;
      const xOf = i => padL + (i / (days.length - 1)) * (W - padL - padR);
      const yOf = v => padT + (1 - (v - minV) / Math.max(0.01, maxV - minV)) * (H - padT - padB);
      const segs = []; let cur = [];
      vals.forEach((v, i) => {
        if (v == null) { if (cur.length) segs.push(cur); cur = []; }
        else cur.push([xOf(i), yOf(v), v, days[i]]);
      });
      if (cur.length) segs.push(cur);
      return `<svg viewBox="0 0 ${W} ${H}">
        ${[0, 0.5, 1].map(f => {
          const y = padT + f * (H - padT - padB);
          const v = maxV - f * (maxV - minV);
          return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="var(--line)" stroke-dasharray="3 3"/>
            <text x="${padL - 6}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="10.5" fill="var(--muted)">${v.toFixed(2)}%</text>`;
        }).join('')}
        ${segs.map(seg => `<polyline fill="none" stroke="var(--accent)" stroke-width="2.3" points="${seg.map(p => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ')}"/>`).join('')}
        ${vals.map((v, i) => `<text x="${xOf(i).toFixed(1)}" y="${H - 10}" text-anchor="middle" font-size="10" fill="var(--muted)">${days[i]}</text>` +
          (v == null ? `<text x="${xOf(i).toFixed(1)}" y="${(H / 2).toFixed(1)}" text-anchor="middle" font-size="10" fill="var(--warn)">缺失断线</text>`
            : `<circle cx="${xOf(i).toFixed(1)}" cy="${yOf(v).toFixed(1)}" r="3.5" fill="var(--accent)"><title>${days[i]}: ${v.toFixed(2)}%</title></circle>`)).join('')}
        <text x="${W - padR}" y="14" text-anchor="end" font-size="10.5" fill="var(--muted)">样本均值 ${base.toFixed(2)}% · 缺口自动断线不插值</text>
      </svg>`;
    }

    if (kind === 'spread-diverging') {
      const items = list.slice(0, 7).map(r => ({ name: rowLabel(r).slice(0, 11), bp: numDelta(r) })).sort((a, b) => b.bp - a.bp);
      const maxAbs = Math.max(10, ...items.map(x => Math.abs(x.bp)));
      const midX = 290, halfW = 175, rowH = 23, topY = 22;
      const svgH = Math.max(H, topY + items.length * rowH + 14);
      return `<svg viewBox="0 0 ${W} ${svgH}">
        <line x1="${midX}" y1="12" x2="${midX}" y2="${svgH - 8}" stroke="var(--line-strong)" stroke-width="1.3"/>
        <text x="${midX}" y="11" text-anchor="middle" font-size="10" fill="var(--muted)">0 Δ</text>
        ${items.map((it, i) => {
          const y = topY + i * rowH;
          const bw = (Math.abs(it.bp) / maxAbs) * halfW;
          const x = it.bp >= 0 ? midX : midX - bw;
          const fill = it.bp >= 0 ? 'var(--bad)' : 'var(--good)';
          const tx = it.bp >= 0 ? midX + bw + 5 : midX - bw - 5;
          const anchor = it.bp >= 0 ? 'start' : 'end';
          return `<text x="104" y="${y + 13}" text-anchor="end" font-size="11" fill="var(--ink)">${escapeHtml(it.name)}</text>
            <rect x="${x.toFixed(1)}" y="${y + 3}" width="${Math.max(3, bw).toFixed(1)}" height="13" rx="3" fill="${fill}" opacity=".85"><title>${escapeHtml(it.name)}: ${it.bp >= 0 ? '+' : ''}${it.bp}Δ</title></rect>
            <text x="${tx.toFixed(1)}" y="${y + 13}" text-anchor="${anchor}" font-size="10.5" font-weight="600" fill="${fill}">${it.bp >= 0 ? '+' : ''}${it.bp}Δ</text>`;
        }).join('')}
      </svg>`;
    }

    if (kind === 'attribution-waterfall') {
      const gKey = opts.groupBy || (list[0] && 'team' in list[0] ? 'team' : 'branch');
      const vKey = opts.metricField || (list[0] && 'budget' in list[0] ? 'budget' : 'amount');
      const map = new Map();
      list.forEach(r => { const g = String(r[gKey] ?? '其他'); map.set(g, (map.get(g) || 0) + (Number(r[vKey]) || 1)); });
      const top = [...map.entries()].sort((a, b) => b[1] - a[1]).slice(0, 5);
      const total = top.reduce((s, x) => s + x[1], 0);
      const cols = [...top.map(([k, v]) => ({ k, v, isTotal: false })), { k: '总计', v: total, isTotal: true }];
      const padL = 40, padR = 16, padT = 24, padB = 30;
      const bw = 48, gap = (W - padL - padR - cols.length * bw) / Math.max(1, cols.length - 1);
      const yOf = v => padT + (1 - v / Math.max(0.01, total * 1.12)) * (H - padT - padB);
      let acc = 0;
      return `<svg viewBox="0 0 ${W} ${H}">
        <line x1="${padL}" y1="${(H - padB).toFixed(1)}" x2="${W - padR}" y2="${(H - padB).toFixed(1)}" stroke="var(--line-strong)"/>
        ${cols.map((c, i) => {
          const x = padL + i * (bw + gap);
          const y0 = c.isTotal ? yOf(0) : yOf(acc);
          const y1 = c.isTotal ? yOf(c.v) : yOf(acc + c.v);
          if (!c.isTotal) acc += c.v;
          const h = Math.max(3, y0 - y1);
          const fill = c.isTotal ? 'var(--ink)' : palette[i % palette.length];
          return `<rect x="${x.toFixed(1)}" y="${y1.toFixed(1)}" width="${bw}" height="${h.toFixed(1)}" rx="4" fill="${fill}" opacity="${c.isTotal ? '.88' : '.82'}"><title>${escapeHtml(c.k)}: ${c.v.toFixed(1)}</title></rect>
            <text x="${(x + bw / 2).toFixed(1)}" y="${(y1 - 5).toFixed(1)}" text-anchor="middle" font-size="10.5" font-weight="700" fill="var(--ink)">${c.v.toFixed(1)}</text>
            <text x="${(x + bw / 2).toFixed(1)}" y="${H - 10}" text-anchor="middle" font-size="10.5" fill="var(--muted)">${escapeHtml(c.k.slice(0, 5))}</text>`;
        }).join('')}
      </svg>`;
    }

    if (kind === 'maturity-stack') {
      const gKey = opts.groupBy || (list[0] && 'category' in list[0] ? 'category' : 'tag');
      const vKey = opts.metricField || (list[0] && 'budget' in list[0] ? 'budget' : 'amount');
      const map = new Map();
      list.forEach(r => { const g = String(r[gKey] ?? '常规'); map.set(g, (map.get(g) || 0) + (Number(r[vKey]) || 1)); });
      const arr = [...map.entries()].sort((a, b) => b[1] - a[1]);
      const total = Math.max(0.01, arr.reduce((s, x) => s + x[1], 0));
      let curX = 18;
      const barW = W - 36;
      return `<svg viewBox="0 0 ${W} 156">
        <text x="18" y="20" font-size="11" fill="var(--muted)">按 ${escapeHtml(gKey)} 100% 结构拆解（总计 ${total.toFixed(1)}）</text>
        ${arr.map(([k, v], i) => {
          const w = (v / total) * barW;
          const x = curX; curX += w;
          const pct = (v / total * 100).toFixed(1);
          return `<rect x="${x.toFixed(1)}" y="34" width="${Math.max(2, w - 2).toFixed(1)}" height="30" rx="4" fill="${palette[i % palette.length]}"><title>${escapeHtml(k)}: ${v.toFixed(1)} (${pct}%)</title></rect>`;
        }).join('')}
        ${arr.slice(0, 6).map(([k, v], i) => {
          const col = i % 3, row = Math.floor(i / 3);
          const lx = 18 + col * 168, ly = 92 + row * 26;
          return `<rect x="${lx}" y="${ly - 9}" width="10" height="10" rx="2" fill="${palette[i % palette.length]}"/>
            <text x="${lx + 15}" y="${ly}" font-size="11.5" fill="var(--ink)">${escapeHtml(k.slice(0, 7))} <tspan font-weight="700">${(v / total * 100).toFixed(1)}%</tspan></text>`;
        }).join('')}
      </svg>`;
    }

    if (kind === 'tenor-scatter') {
      const cycX = { Q1: 1, Q2: 2, Q3: 3, Q4: 4, '1Y': 1, '2Y': 2, '3Y': 3, '5Y': 4 };
      const gradeColor = { 'A+': '#2563eb', A: '#60a5fa', 'B+': '#dc2626', AAA: '#2563eb', 'AA+': '#60a5fa', AA: '#dc2626' };
      const pts = list.filter(r => Number.isFinite(numMetric(r))).map((r, idx) => ({
        x: (cycX[rowCycle(r)] || (1 + (idx % 4))) + (((idx * 7) % 9) - 4) * 0.04,
        y: numMetric(r),
        grade: rowGrade(r),
        name: rowLabel(r)
      }));
      const ys = pts.map(p => p.y);
      const minY = Math.min(2.0, ...ys) - 0.1, maxY = Math.max(2.6, ...ys) + 0.1;
      const padL = 46, padR = 24, padT = 22, padB = 30;
      const xOf = x => padL + ((x - 0.6) / 3.8) * (W - padL - padR);
      const yOf = y => padT + (1 - (y - minY) / Math.max(0.01, maxY - minY)) * (H - padT - padB);
      const refCurve = [[1, 2.05], [2, 2.18], [3, 2.32], [4, 2.46]].map(([x, y]) => `${xOf(x).toFixed(1)},${yOf(y).toFixed(1)}`).join(' ');
      return `<svg viewBox="0 0 ${W} ${H}">
        ${buckets.map((t, idx) => `<line x1="${xOf(idx + 1).toFixed(1)}" y1="${padT}" x2="${xOf(idx + 1).toFixed(1)}" y2="${H - padB}" stroke="var(--line)" stroke-dasharray="3 3"/>
          <text x="${xOf(idx + 1).toFixed(1)}" y="${H - 10}" text-anchor="middle" font-size="11" fill="var(--muted)">${t}</text>`).join('')}
        <polyline fill="none" stroke="var(--muted)" stroke-width="1.6" stroke-dasharray="5 4" points="${refCurve}"/>
        ${pts.map(p => `<circle cx="${xOf(p.x).toFixed(1)}" cy="${yOf(p.y).toFixed(1)}" r="4.5" fill="${gradeColor[p.grade] || '#2563eb'}" opacity=".82"><title>${escapeHtml(p.name)} (${p.grade}): ${p.y.toFixed(2)}%</title></circle>`).join('')}
        <text x="${W - padR}" y="14" text-anchor="end" font-size="10.5" fill="var(--muted)">深蓝 A+ · 浅蓝 A · 红 B+ · 虚线=参考基线</text>
      </svg>`;
    }

    if (kind === 'dual-volume-rate') {
      const pts = buckets.map(t => {
        const sub = list.filter(r => rowCycle(r) === t);
        const avgR = sub.length ? sub.reduce((s, r) => s + (numMetric(r) || 0), 0) / sub.length : null;
        const vol = sub.reduce((s, r) => s + numBudget(r), 0);
        return { t, avgR, vol };
      });
      const rs = pts.map(p => p.avgR).filter(v => v != null);
      const minR = rs.length ? Math.min(...rs) - 0.12 : 1.8, maxR = rs.length ? Math.max(...rs) + 0.12 : 3.0;
      const maxVol = Math.max(1, ...pts.map(p => p.vol));
      const padL = 44, padR = 24;
      const xOf = i => padL + (i + 0.5) / buckets.length * (W - padL - padR);
      const yRate = r => 20 + (1 - (r - minR) / Math.max(0.01, maxR - minR)) * 72;
      const linePts = pts.map((p, i) => p.avgR == null ? null : `${xOf(i).toFixed(1)},${yRate(p.avgR).toFixed(1)}`).filter(Boolean).join(' ');
      return `<svg viewBox="0 0 ${W} 210">
        <text x="${padL}" y="13" font-size="10.5" fill="var(--muted)">上联：周期达成指数均值 (%)</text>
        <polyline fill="none" stroke="var(--accent)" stroke-width="2.3" points="${linePts}"/>
        ${pts.map((p, i) => p.avgR == null ? '' : `<circle cx="${xOf(i).toFixed(1)}" cy="${yRate(p.avgR).toFixed(1)}" r="4" fill="var(--accent)"/><text x="${xOf(i).toFixed(1)}" y="${(yRate(p.avgR) - 8).toFixed(1)}" text-anchor="middle" font-size="10.5" font-weight="700" fill="var(--ink)">${p.avgR.toFixed(2)}%</text>`).join('')}
        <line x1="${padL}" y1="114" x2="${W - padR}" y2="114" stroke="var(--line)"/>
        <text x="${padL}" y="128" font-size="10.5" fill="var(--muted)">下联：对应周期计划规模合计</text>
        ${pts.map((p, i) => {
          const bh = (p.vol / maxVol) * 52;
          const x = xOf(i) - 18, y = 186 - bh;
          return `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="36" height="${Math.max(3, bh).toFixed(1)}" rx="4" fill="var(--good)" opacity=".82"><title>${p.t}: ${p.vol.toFixed(1)}</title></rect>
            <text x="${xOf(i).toFixed(1)}" y="${(y - 4).toFixed(1)}" text-anchor="middle" font-size="10" fill="var(--good)" font-weight="600">${p.vol.toFixed(0)}</text>
            <text x="${xOf(i).toFixed(1)}" y="202" text-anchor="middle" font-size="11" fill="var(--muted)">${p.t}</text>`;
        }).join('')}
      </svg>`;
    }

    if (kind === 'spread-histogram') {
      const bins = [
        { label: '<0Δ', min: -999, max: 0, color: '#60a5fa' },
        { label: '0~10', min: 0, max: 10, color: '#3b82f6' },
        { label: '10~20', min: 10, max: 20, color: '#2563eb' },
        { label: '20~30', min: 20, max: 30, color: '#1d4ed8' },
        { label: '30~40', min: 30, max: 40, color: '#334155' },
        { label: '>=40Δ', min: 40, max: 9999, color: '#dc2626' }
      ];
      const counts = bins.map(b => list.filter(r => {
        const d = numDelta(r);
        return d >= b.min && d < b.max;
      }).length);
      const maxC = Math.max(1, ...counts);
      const padL = 38, padR = 20, padT = 24, padB = 30;
      const slotW = (W - padL - padR) / bins.length;
      const barW = Math.max(24, slotW - 14);
      return `<svg viewBox="0 0 ${W} ${H}">
        <line x1="${padL}" y1="${H - padB}" x2="${W - padR}" y2="${H - padB}" stroke="var(--line-strong)"/>
        ${bins.map((b, i) => {
          const c = counts[i];
          const bh = (c / maxC) * (H - padT - padB - 8);
          const x = padL + i * slotW + (slotW - barW) / 2;
          const y = H - padB - bh;
          return `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(2, bh).toFixed(1)}" rx="4" fill="${b.color}" opacity=".88"><title>${b.label}: ${c} 条</title></rect>
            <text x="${(x + barW / 2).toFixed(1)}" y="${(y - 5).toFixed(1)}" text-anchor="middle" font-size="11" font-weight="700" fill="var(--ink)">${c}</text>
            <text x="${(x + barW / 2).toFixed(1)}" y="${H - 10}" text-anchor="middle" font-size="10.5" fill="var(--muted)">${b.label}</text>`;
        }).join('')}
        <text x="${W - padR}" y="14" text-anchor="end" font-size="10.5" fill="var(--muted)">共 ${list.length} 条样本 · 红色标示 >=40Δ 高偏离</text>
      </svg>`;
    }

    if (kind === 'rating-matrix') {
      const gradeRows = list.some(r => ['A+', 'A', 'B+'].includes(rowGrade(r))) ? ['A+', 'A', 'B+'] : ['AAA', 'AA+', 'AA'];
      const rCol = { 'A+': '#2563eb', A: '#60a5fa', 'B+': '#dc2626', AAA: '#2563eb', 'AA+': '#60a5fa', AA: '#dc2626' };
      const padL = 56, padR = 24, padT = 26, padB = 26;
      const xOf = ti => padL + (ti + 0.5) / buckets.length * (W - padL - padR);
      const yOf = ri => padT + (ri + 0.5) / gradeRows.length * (H - padT - padB);
      let maxAmt = 1;
      const cells = [];
      gradeRows.forEach((rt, ri) => {
        buckets.forEach((tn, ti) => {
          const sub = list.filter(r => rowGrade(r) === rt && rowCycle(r) === tn);
          const amt = sub.reduce((s, r) => s + numBudget(r), 0);
          const avgR = sub.length ? sub.reduce((s, r) => s + (numMetric(r) || 0), 0) / sub.length : null;
          if (amt > maxAmt) maxAmt = amt;
          cells.push({ rt, tn, ri, ti, n: sub.length, amt, avgR });
        });
      });
      return `<svg viewBox="0 0 ${W} ${H}">
        ${gradeRows.map((rt, ri) => `<line x1="${padL}" y1="${yOf(ri).toFixed(1)}" x2="${W - padR}" y2="${yOf(ri).toFixed(1)}" stroke="var(--line)" stroke-dasharray="3 3"/>
          <text x="${padL - 10}" y="${(yOf(ri) + 4).toFixed(1)}" text-anchor="end" font-size="11.5" font-weight="700" fill="var(--ink)">${rt}</text>`).join('')}
        ${buckets.map((tn, ti) => `<text x="${xOf(ti).toFixed(1)}" y="${H - 8}" text-anchor="middle" font-size="11" fill="var(--muted)">${tn}</text>`).join('')}
        ${cells.map(c => {
          if (!c.n) return `<circle cx="${xOf(c.ti).toFixed(1)}" cy="${yOf(c.ri).toFixed(1)}" r="2" fill="var(--line-strong)"/>`;
          const rad = 8 + Math.sqrt(c.amt / maxAmt) * 16;
          return `<circle cx="${xOf(c.ti).toFixed(1)}" cy="${yOf(c.ri).toFixed(1)}" r="${rad.toFixed(1)}" fill="${rCol[c.rt] || '#2563eb'}" opacity=".78"><title>${c.rt} ${c.tn}: ${c.n}条 / 规模 ${c.amt.toFixed(1)} / 均值 ${c.avgR ? c.avgR.toFixed(2) + '%' : '—'}</title></circle>
            <text x="${xOf(c.ti).toFixed(1)}" y="${(yOf(c.ri) + 3.5).toFixed(1)}" text-anchor="middle" font-size="10" font-weight="700" fill="#ffffff">${c.amt.toFixed(0)}</text>`;
        }).join('')}
        <text x="${W - padR}" y="14" text-anchor="end" font-size="10.5" fill="var(--muted)">气泡面积=计划规模 · 悬停查看条数与均值</text>
      </svg>`;
    }

  }
  registerLegacyCharts(source.charts);
}
