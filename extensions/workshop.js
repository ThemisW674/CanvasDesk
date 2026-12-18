export function register(host, source) {
  const { CUSTOM_CODE_PRESETS, extensionPages, makeTableConfig } = host;
  // This starter composes legacy views with the extractor and workflow.
  function registerWorkshop() {
    extensionPages.push(() => ({
      universal_lab: {
        schemaVersion: '1.0.0', id: 'universal_lab', name: '万能积木与流程工坊', subtitle: '万能代码块 ↔ 文本抽取 ↔ 流程状态机 ↔ 多视图透视', icon: '🧪', hostTheme: 'neutral', pageMode: 'workspace', scopedCss: '',
        pageState: { shiftDelta: 10, minBudget: 0, targetRatio: 30 },
        plugins: { 'share-progress': true, 'spread-heatmap': false, 'daily-summary': true },
        blockGroups: [
          { id: 'grp_lab_top', axis: 'row', span: 12, weights: [4, 8], members: ['lab_form', 'lab_code'] },
          { id: 'grp_lab_mid', axis: 'row', span: 12, weights: [8, 4], members: ['lab_tbl', 'lab_detail'] }
        ],
        blocks: [
          {
            id: 'lab_tb', type: 'toolbar', title: '全局联动筛选栏', span: 12, visible: true,
            config: {
              controls: [
                { id: 'lab_s', kind: 'search', label: '搜索样本', zone: 'row1-left', targetTableId: 'lab_tbl', placeholder: '输入名称 / 主体 / 团队实时联动全页…', width: 256, color: '' },
                { id: 'lab_cat', kind: 'select', label: '分类筛选', zone: 'row1-left', targetTableId: 'lab_tbl', fieldKey: 'category', width: 128, color: '' },
                { id: 'lab_exp', kind: 'button', label: '导出筛选 CSV', zone: 'row1-right', targetTableId: 'lab_tbl', action: 'exportCsv', width: null, color: '#2457C5' },
                { id: 'lab_clr', kind: 'button', label: '清空筛选', zone: 'row1-right', targetTableId: 'lab_tbl', action: 'clearFilter', width: null, color: '' }
              ]
            }
          },
          {
            id: 'lab_form', type: 'param-form', title: '通用参数试算表单（驱动 pageState）', span: 4, visible: true,
            config: {
              mode: 'state-sim', targetTableId: 'lab_tbl',
              fields: [
                { key: 'shiftDelta', label: '模拟指数偏移', input: 'range', min: -30, max: 50, step: 5, unit: 'Δ' },
                { key: 'minBudget', label: '最小规模门槛', input: 'range', min: 0, max: 25, step: 5, unit: '' },
                { key: 'targetRatio', label: '目标落地率', input: 'range', min: 10, max: 60, step: 5, unit: '%' }
              ]
            }
          },
          {
            id: 'lab_code', type: 'custom-code', title: '万能代码积木（点击 </> 切换样板或自由改码）', span: 8, visible: true,
            config: {
              mode: 'sandbox-js', folderId: source.registryId, targetTableId: 'lab_tbl', height: 215,
              html: CUSTOM_CODE_PRESETS.calculator.html,
              css: CUSTOM_CODE_PRESETS.calculator.css,
              js: CUSTOM_CODE_PRESETS.calculator.js,
              allowActions: ['copySummary', 'exportCsv', 'clearFilter'],
              presetName: '交互式参数/指标试算器'
            }
          },
          {
            id: 'lab_ext', type: 'ai-doc-extractor', title: '🤖 通用结构化文本抽取与复核入库', span: 6, visible: true,
            config: {
              targetTableId: 'lab_tbl',
              targetActionId: 'write:projects.create',
              entityName: '通用项目',
              promptHint: '识别项目名称、负责主体、计划规模、已落地规模、达成指数、周期、等级、分类、团队和目标日期',
              sampleText: source.samples.brief,
              fields: ['name', 'org', 'budget', 'actual', 'metric', 'cycle', 'grade', 'category', 'team', 'status', 'dueDate']
            }
          },
          {
            id: 'lab_wf', type: 'workflow-stage', title: '🔀 通用流程阶段状态机（支持切换流程模板）', span: 6, visible: true,
            config: {
              targetTableId: 'lab_tbl',
              workflowName: source.workflows.project_std.name,
              statusField: 'status',
              allowRollback: true,
              stages: source.workflows.project_std.stages.map(s => ({ ...s, checklist: [...s.checklist] }))
            }
          },
          {
            id: 'lab_tbl', type: 'fin-grid', title: '通用主数据表（点击任意行联动详情档案与流程状态机）', span: 8, visible: true,
            config: makeTableConfig('ds_projects', { height: 290, density: 'compact', hidden: ['dueDate', 'baseline'] })
          },
          {
            id: 'lab_detail', type: 'detail-inspector', title: '实体详情档案（联动活跃行）', span: 4, visible: true,
            config: { targetTableId: 'lab_tbl', columns: 2, showSparkline: true }
          },
          {
            id: 'lab_view', type: 'data-view', title: '通用多视图集合（看板/日历/时间轴/卡片一键切换）', span: 6, visible: true,
            config: { targetTableId: 'lab_tbl', viewMode: 'kanban', groupField: 'status', dateField: 'dueDate', titleField: 'name', metricField: 'budget', limit: 18 }
          },
          {
            id: 'lab_pivot', type: 'pivot-matrix', title: '通用交叉透视与热力矩阵（团队 × 分类）', span: 6, visible: true,
            config: { targetTableId: 'lab_tbl', rowField: 'team', colField: 'category', valueField: 'budget', agg: 'sum', heatmap: true }
          }
        ]
      }
    }));
  }
  registerWorkshop();

  // Business templates are data in the optional catalog. Each canvas stores only block references.
  for (const group of source.groups.filter(g => g.template)) {
    host.CANVAS_STARTER_TEMPLATES.push({
      id:group.id, name:group.label, desc:group.desc,
      thumbSvg:'<svg viewBox="0 0 180 72" fill="var(--accent-soft)"><rect x="10" y="6" width="160" height="10" rx="3"/><rect x="10" y="21" width="77" height="25" rx="4"/><rect x="93" y="21" width="77" height="25" rx="4"/><rect x="10" y="51" width="160" height="15" rx="3"/></svg>',
      build(id,name) {
        const tableId = id + '_table';
        const blocks = group.template.map((key,i) => {
          const blockId = id + '_b' + i;
          const native = host.extensionBlocks.get(key);
          const block = native ? native.create(blockId,tableId) : host.folderBlock(blockId,key,tableId);
          block.config.folderId = source.registryId;
          block.span = 12;
          if (block.type === 'ai-doc-extractor') block.config.sampleText = '';
          return block;
        });
        blocks.splice(1,0,{id:tableId,type:'fin-grid',title:'项目台账',span:12,visible:true,config:makeTableConfig('ds_projects',{height:300})});
        return {schemaVersion:'1.0.0',id,name,subtitle:group.desc,icon:'▤',hostTheme:'neutral',pageMode:'workspace',plugins:{},blocks};
      }
    });
  }
}
