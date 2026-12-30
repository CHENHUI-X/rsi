// 动态文本先转义。表格的第二个参数为经转义的单元格或受控的按钮。
function grid(labels,rows,cls='') {
  if (!rows.length) return '';
  return '<div class="scroll"><table class="'+cls+'"><thead><tr>'+
    labels.map(t=>'<th>'+esc(t)+'</th>').join('')+'</tr></thead><tbody>'+
    rows.map(r=>'<tr>'+r.map(cell=>'<td>'+cell+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
}
function fields(rows) {
  const body=rows.filter(([,v])=>v!=null && v!=='').map(([k,v])=>
    '<tr><th scope="row">'+esc(k)+'</th><td>'+esc(v)+'</td></tr>').join('');
  return body?'<table class="kv"><tbody>'+body+'</tbody></table>':'';
}
const folded = (title,body) => body?'<details><summary>'+esc(title)+'</summary>'+body+'</details>':'';
const note = value => value ? '<div class="note">'+esc(value)+'</div>' : '';
const label = (str,kind='') => '<span class="tag '+kind+'">'+esc(str)+'</span>';
const heading = text => '<h3>'+esc(text)+'</h3>';
const para = t => t ? '<p>'+esc(t)+'</p>' : '';
const code = t => t ? '<pre>'+esc(t)+'</pre>' : '';
const stepName = key => phaseOf(key).id+' · '+names[key];
const verdict = result => result?.vote ? voteText(result.vote) : result?.attribution ?
  '归因'+voteText(result.attribution)+' / 效果'+voteText(result.quality) : '收票中';
function reviewData(key,branch='') {
  const rows=(view.reviews || []).filter(r=>r.node===key && (!branch || r.item===branch));
  return rows.map(r=>{
    const why=r.ballots.map(b=>[esc(b.member),esc(verdict(b)),esc(b.reason)]);
    return heading((r.item ? r.item+' · ' : '')+verdict(r.result))+
      para('有效票 '+r.ballots.length+' / '+r.members.length+'　各席位独立提交，收齐后按多数表决。')+
      grid(['评审席位','意见','依据'],why);
  }).join('');
}
function callData(key,branch) {
  const calls=(view.calls || []).filter(c=>(c.stage || c.node)===key && (!branch || !c.branch || c.branch===branch));
  if (!calls.length) return '';
  const actors=new Map();
  for (const c of calls) {
    const model=c.model || (view.source==='demo'?'合成规则':'按适配器配置');
    const k=JSON.stringify([c.member,model]);
    if (!actors.has(k)) actors.set(k,[c.member,model,0,0,0]);
    const row=actors.get(k);
    row[2]++;
    row[3]+=Number(c.status==='ok');
    row[4]+=Number(c.status==='running');
  }
  const msg = [...actors.values()].map(([m,model,n,ok,busy])=>[
    esc(m),esc(model),ok+' / '+n+(busy?' · 执行中':'')
  ]);
  const individual = calls.map(c=>[esc(clock(c.at) || '—'),esc(c.branch || '—'),esc(c.member),
    esc(({ok:'成功',running:'执行中'})[c.status] || stateText(c.status)),c.ms==null?'—':esc(c.ms)+' ms']);
  return heading('参与者与调用')+grid(['成员','配置的模型','成功 / 调用'],msg)+
    folded('逐次记录 · '+calls.length,grid(['开始','分支','成员','状态','耗时'],individual));
}
function rulesData() {
  const r=view.plan?.rules;
  if (!r) return '';
  return fields([
    ['允许改动','仅追加离线回复提示词，工具和评分规则保持不变'],
    ['立项要求','同场景至少 '+r.min_low+' 个低分任务，'+r.min_control+' 个成功对照'],
    ['运行上限',r.max_trials+' 个候选，'+r.max_calls+' 次离线调用，每次最多 '+r.timeout+' 秒'],
    ['效果要求','净改善 ≥ '+r.min_gain_pp+' 个百分点，新增错误 ≤ '+r.max_regressions+' 个'],
    ['风险限制','严重退化、空回复或超时均不得送验'],
    ['独立验收','至少 '+r.min_holdout+' 个未使用的同场景任务'],
    ['评分方式',view.runtime?.grading==='exact'?'对照标准答案':'按本轮固定评分标准独立打分']
  ]);
}
function dataSummary() {
  const s=view.stats;
  if (!s) return '';
  const rows=[['数据来源',sourceText(view.source)],['业务日期',view.day],['采集进度',s.watermark],
    ['请求总数',s.total],['可评回复',s.eligible],['跳过',s.skipped],['已评 / 待评',s.scored+' / '+s.pending],
    ['低分回复',s.scored?s.low+' 条（0 或 1 分）':'尚无评分，低分数量未知'],['人工评分',s.human],
    ['评分分歧',s.disagreements],['缺少上下文',s.missing_context],['研究任务',view.unique],['预留验收',view.reserved]];
  return fields(rows)+ (view.source==='query'?para('排除执行失败和空回复。同一条回复优先使用人工分，其次使用 Luna 分。'):'')+
    grid(['有低分的场景','低分任务','成功对照'],(view.groups || []).map(g=>[esc(g.category),esc(g.low),esc(g.control)]));
}
function metrics(s) {
  if (!s) return '';
  return fields([
    ['答对数',s.baseline+' → '+s.candidate+'（共 '+s.n+' 个任务）'],
    ['原问题修复 / 复现',s.issue?s.issue.fixed+' / '+s.issue.reproduced:''],
    ['指定补测',s.coverage?s.coverage.label+' · 答对 '+s.coverage.passed+' / '+s.coverage.n:''],
    ['改对 / 改错',s.fixed+' / '+s.regressed],['净改善',signed(s.gain_pp)+' 个百分点'],
    ['严重退化',s.critical],['评分分歧',s.grading_splits],
    ['响应中位数',s.baseline_ms==null?'':s.baseline_ms+' → '+s.candidate_ms+' ms'],
    ['候选异常',Object.entries(s.candidate_faults || {}).map(([name,count])=>name+' × '+count).join('、') || '无'],
    ['指标达标',s.meets?'是':'否'],['验收表决',s.vote?voteText(s.vote):'']
  ])+grid(['用途','任务数','改对','改错'],Object.entries(s.by_set || {}).map(([name,m])=>
    [esc(name),esc(m.n),esc(m.fixed),esc(m.regressed)]));
}
function proposalData(p) {
  return fields([['提案人',p.author],['假设',p.hypothesis],['支持证据',p.ids?.length+' 个低分任务'],
    ['建议改动',p.change],['预期结果',p.prediction],['能推翻假设的结果',p.falsifier],['互评',p.peer&&voteText(p.peer)]])+
    sampleLinks(p.ids);
}
function sampleLinks(ids) {
  const set=new Set((view.samples || []).map(s=>s.id));
  const buttons=(ids || []).filter(id=>set.has(id)).map(id=>btn('sample',id,id.slice(0,8))).join('');
  return buttons?'<div class="line wrapline">'+buttons+'</div>':'';
}
function lockData() {
  const v=view.locked;
  if (!v) return '';
  return fields([['锁定分支',v.branch],['负责人',v.owner],['择优依据',view.selection],['版本编号',v.id?.slice(0,12)]]);
}
function reportData() {
  const v=view.locked;
  if (!v) return '';
  return fields([['原始目标',view.task],['发现的问题',view.finding?.issue],['原因假设',v.proposal?.hypothesis]])+
    lockData()+heading('追加的提示词')+code(v.append)+
    fields([['风险',v.design.risk],['回退办法','撤销追加规则，恢复本轮基线']])+
    (view.prior_acceptance?folded('上次验收未通过',metrics(view.prior_acceptance)):'')+
    folded('开发与回归对照',metrics(v.stats))+heading('独立验收')+metrics(view.acceptance)+
    (view.acceptance?para('仅显示汇总，独立验收原题及回答不进入研究记录。'):'')+dissent();
}
function dissent() {
  return (view.reviews || []).map(r=>{
    const other=r.ballots.filter(b=>b.vote ? b.vote!=='pass' : b.quality!=='pass' || b.attribution!=='pass');
    return other.length ? note(names[r.node]+' '+r.item+'　'+other.map(b=>b.member+' '+b.reason).join(' / ')):'';
  }).join('');
}
function feedbackData(fb) {
  if (!fb) return '';
  return fields([['决定',decisions[fb.action]],['审批时间',timeText(fb.time)],['共享建议',fb.advice||'无'],['补测场景',fb.coverage||'无'],['负责人',fb.owner],
    ['去向',routes[fb.route]?.[1]],['版本',fb.version?.slice(0,12)]]);
}
function strategyData() {
  const s=view.strategy;
  if (!s) return '';
  const rows=s.result?.results || [];
  return fields([['建议',s.proposal],['验证方法',s.test],['处理结果',s.status]])+
    grid(['课题','原顺序净增','新顺序净增'],rows.map(r=>[runLink(r.run,r.run.slice(-8)),esc(r.first.net),esc(r.supported.net)]));
}
function designData(key,filter) {
  const designs=view.designs || Object.fromEntries(view.trials.map(t=>[t.branch,{...t.design,owner:t.owner,author:t.proposal.author,patch:t.append}]));
  return Object.entries(designs).filter(([b])=>!filter || b===filter).map(([b,d])=>
    heading('分支 '+b+' · '+owner(d.owner))+
    fields([['负责人',d.owner],['提案人',d.author],['设计',d.design],['验证条件',d.check],['风险',d.risk]])+
    (key==='optimize' && d.patch ? heading('追加的提示词')+code(d.patch):'')
  ).join('');
}

function payload(key,branch='') {
  const s=view, trials=s.trials.filter(t=>!branch || t.branch===branch);
  if (replaying()) {
    const es=s.events.filter(e=>e.node===key && (!branch || e.branch===branch));
    return es.map(e=>para(e.detail)).join('')+reviewData(key,branch);
  }
  switch (key) {
    case 'goal': return fields([['原始任务',s.task],['数据来源',sourceText(s.source)],['业务日期',s.day],
      ['运行标识',s.id],['收到任务',timeText(s.created)],['执行方式',s.runtime?.mode]])+
      (s.previous_feedback?heading('上次审批')+feedbackData(s.previous_feedback):'');
    case 'architect': return fields([['研究方向',s.plan.direction],['验证方法',s.plan.measure],['数据来源',sourceText(s.source)],
      ['提示词',s.prompt_length!=null?s.prompt_length+' 字':''],['工具描述',s.tool_count!=null?s.tool_count+' 个':''],
      ['复用策略',s.plan.policy]])+folded('预算与约束',rulesData());
    case 'engine': return rulesData();
    case 'wb': return dataSummary();
    case 'find': return para(s.finding?.issue)+sampleLinks(s.finding?.ids)+folded('样本统计',dataSummary());
    case 'scope': return fields([['课题',s.scope],['依据',s.priority],['研究问题',s.finding?.issue],
      ['对照任务数',s.samples?.length]])+rulesData();
    case 'research': return (s.prior_proposals?folded('重新归因前的提案',s.prior_proposals.map(proposalData).join('')):'')+
      s.proposals.filter(p=>!branch || branch===p.branch).map(p=>heading('提案 '+p.branch)+proposalData(p)).join('');
    case 'peer': return reviewData(key,branch)+s.proposals.filter(p=>p.peer==='no_evidence' && (!branch || p.branch===branch))
      .map(p=>para('提案 '+p.branch+' 缺少支持证据，没有进入互评。')).join('');
    case 'design': case 'optimize': return designData(key,branch);
    case 'lab': case 'pool': return trials.map(t=>heading('分支 '+t.branch+' · '+(t.qualified==null?'待审查':t.qualified?'可送验':'未达标'))+
      metrics(t.stats)+btn('trial',t.branch,'查看逐题变化 →')).join('');
    case 'decide': return (s.prior_acceptance?folded('上次验收未通过',metrics(s.prior_acceptance)):'')+lockData()+(!s.locked?para(s.selection):'')+trialTable(trials);
    case 'verify': return lockData()+metrics(s.acceptance)+reviewData(key)+
      para('研究组只能查看汇总。补测须另用一批未见任务。');
    case 'report': case 'human': return (s.history || []).map(feedbackData).join('')+reportData();
    case 'release': return s.state==='approved_offline' ? lockData()+code('handoff.json')+
      para('交付包保存在本次运行目录中。未修改线上配置和流量。'):'';
    case 'memory': return (s.history || []).map(feedbackData).join('');
    case 'mem': return fields([['运行标识',s.id],['执行记录',s.events.length],['候选数',s.trials.length],
      ['人工决定',s.history?.length || 0],['后续运行',s.next]])+btn('tab','events','查看执行记录 →');
    case 'extract': case 'validate': case 'policy': return strategyData()+reviewData(key);
    default: return reviewData(key,branch);
  }
}
function filters(values,filter,action,all='全部') {
  if (!values.length) return '';
  return '<div class="filters">'+['',...values].map(v=>btn(action,v,v || all,v===filter?'selected':'')).join('')+'</div>';
}
function nodeBranches(key) {
  if (replaying()) return [];
  if (key==='research' || key==='peer') return view.proposals.map(p=>p.branch);
  if (!['design','review','optimize','lab','audit','pool'].includes(key)) return [];
  return [...new Set([
    ...view.events.filter(e=>e.node===key).map(e=>e.branch),
    ...(view.reviews || []).filter(r=>r.node===key).map(r=>r.item),
    ...(view.calls || []).filter(c=>c.stage===key).map(c=>c.branch)
  ].filter(Boolean))];
}
// 这些分支有条件才走，避免在全图上把退回画成每次都要执行的流程。
function nextChoices(key) {
  const choices={
    architect:[['缺数据或评分，先检查材料','wb']],
    wb:[['采集和评分未齐，等待上游后恢复','wb']],
    check:[['证据不足，核对其他候选场景','find']],
    peer:[['有低分证据且通过互评，交给优化研究员','design']],
    review:[['设计通过才允许实施','optimize']],
    pool:[['若两个方案各自修复了不同问题，另做组合实验','design']],
    decide:[['达到送验条件，锁定版本','verify'],['有改善但未达标，原负责人修订','design'],
      ['所有归因被否决，重新提案','research']],
    verify:[['未通过，只反馈失败摘要给主管','decide'],['通过后整理审批材料','report']],
    human:[['批准后生成离线交付包','release'],['归因有误，重新提案','research'],
      ['方案有缺陷，原负责人修订','design'],['覆盖不足，换一批题补测','verify']],
    memory:[['每次决定都保留原话与版本','mem']],
    policy:[['新方法通过验证后，同场景课题可复用选案顺序','scope']]
  }[key];
  if (!choices) return '';
  const constraint=key==='decide'?'是否继续研究受本轮预算限制。无达标版本时停止送验。':
    key==='human'?'也可暂缓，保留原版本等待复审。退回修改后须重新验收。':'';
  return heading('判断与去向')+choices.map(([reason,to])=>to===key?para(reason):
    btn('node',to,reason+' → '+names[to],'rowbtn')).join('')+para(constraint);
}
function nodeDetails(key,filter) {
  const [, ,what,input,output]=spec[key], st=nodeStatus(key);
  const inherited = st==='inherited';
  const es=view.events.filter(e=>e.node===key && (!filter || !e.branch || e.branch===filter));
  let html = label(stLabel(st),st)+esc(members[key])+' · '+esc(roleLabel(key))+
    (inherited?note('沿用已审查的研究记录，本轮未重复执行。')+runLink(view.continuation.from,'查看原始记录 →'):'');
  if (key==='human' && !replaying()) html+=primaryAction('human');
  if (key===view.focus && view.id && !replaying()) {
    html+=note(view.active?.detail || view.message)+para(view.hint)+
      (view.command && !view.busy ? code(view.command):'');
  }
  html+=fields([['职责',what],['输入',input],['交付',output]]);
  if (view.previous_feedback && routes[view.previous_feedback.route]?.[0]===key && !replaying()) {
    html+=heading('上轮退回意见')+feedbackData(view.previous_feedback);
  }
  if (view.id && st!=='idle') {
    const branches=nodeBranches(key);
    if (branches.length>1) html+=filters(branches,filter,'branch','全部分支');
    html+=payload(key,filter)+callData(key,filter);
    if (!replaying() && es.length) html+=heading('执行记录')+
      es.map(e=>'<p><small>'+esc(clock(e.time))+'</small>　'+esc(e.detail)+'</p>').join('');
  } else if (key==='validate' || key==='policy') {
    html+=note('跨课题验证单独启动，本次业务任务可以先结束。');
  } else if (!view.id) {
    if (online) html+=para('启动研究任务后，可在这里查看本轮执行情况。');
  } else if (key==='mem' || key==='memory') {
    html+=para('本轮暂无记录。');
  } else {
    html+=para('本轮尚无执行记录。');
  }
  const links=flows().filter(f=>f.from===key || f.to===key);
  return html+nextChoices(key)+heading('上下游数据')+links.map(f=>btn('flow',f.from+'-'+f.to,
    names[f.from]+' → '+names[f.to]+'　'+f.label,'rowbtn')).join('');
}
function flowDetails(flow,filter) {
  const {from,to,used,received}=flow;
  const shortcut=(from==='wb' && to!=='find') || (from==='scope' && to==='design');
  const source=shortcut ? flow.label : from==='architect' && to==='wb'? '定位到的数据源和需要核对的输入':spec[from][4];
  let html=(view.id?label(used?'已流转':'尚未流转',used?'done':''):'')+fields([
    ['交出',members[from]],['传递内容',source],['接收',members[to]],['用途',spec[to][2]]
  ])+'<div class="line wrapline">'+nodeLink(from,'← '+names[from])+nodeLink(to,names[to]+' →')+'</div>';
  if (from==='policy') {
    html+=note('仅在同一业务场景、评判标准和资源配置下复用。下轮可以先试有更多证据支持的提案，仍需重新实验、验收和审批。');
  } else if (used) {
    const branches=[...received.keys()];
    const branch=received.has(filter) ? filter : branches.at(-1);
    const {out,into}=received.get(branch);
    html+=heading('本轮交接记录');
    if (branches.length>1) html+='<div class="filters">'+branches.map(b=>
      btn('branch',b,b,b===branch?'selected':'')).join('')+'</div>';
    html+=para(out.detail);
    if (shortcut && view.continuation) {
      const prev=view.continuation;
      html+=fields([['上轮候选',prev.branch],['原优化研究员',prev.owner],['处理方式',routes[prev.route]?.[1]]])+
        (view.previous_feedback?feedbackData(view.previous_feedback):'')+runLink(prev.from,'查看原始记录 →');
    } else if (from==='human') html+=replaying()?'':feedbackData(view.feedback);
    else if (from==='pool') html+=trialTable(view.trials.filter(t=>t.qualified));
    else if (from==='decide' && !replaying()) html+=lockData()+code(view.locked?.append);
    else html+=payload(from,branch);
    html+=heading('下游处理')+para(into.detail);
  } else if (view.id) {
    html+=para('此处展示流程定义，当前还没有该次交接的记录。');
  }
  return html;
}
function phaseDetails(phase) {
  const p=phases[phase];
  return para(p.note)+p.keys.map(k=>{
    const n=nodeStatus(k);
    const body=lastEvent(k)?.detail || subtitle(k);
    return '<button class="rowbtn" data-node="'+k+'"><div><strong>'+names[k]+' · '+members[k]+
      '</strong><span class="brief">'+esc(body)+'</span></div>'+label(stLabel(n),n)+'</button>';
  }).join('');
}
function trialTable(items) {
  return grid(['分支','改对','改错','净增百分点','送验'],items.map(t=>[
    btn('trial',t.branch,t.branch),esc(t.stats.fixed),esc(t.stats.regressed),signed(t.stats.gain_pp),
    t.branch===view.locked?.branch?'已锁定':(t.qualified==null?'待审查':t.qualified?'可送验':'不满足')
  ]));
}
function sampleDetails(id) {
  const item=view.samples.find(s=>s.id===id);
  const initial=view.trials.map(t=>view.comparisons?.[t.branch]?.[id]).find(Boolean);
  const evidence=view.proposals.filter(p=>p.ids.includes(id));
  let html=fields([['场景',item.category],['原评分',item.score],['类型',item.score<=1?'低分开发任务':'回归对照'],
    ['重点保护',item.critical?'是':'否'],['编号',id]]);
  if (initial?.example) {
    html+=heading('合成订单')+fields([['完成日',initial.example.completed || '用户未提供'],['咨询日',initial.example.asked],
      ['新规生效日',initial.example.effective],['基线回复',initial.original]]);
  } else if (view.source!=='demo') {
    html+=para('真实业务仅保留任务摘要编号和前后判定，不展示对话原文。');
  }
  if (evidence.length) html+=heading('哪些假设用到这条证据')+evidence.map(p=>para(p.branch+' · '+p.hypothesis)).join('');
  if (initial) html+=heading('同一任务在各分支的表现')+grid(['分支','结果','候选回复或状态'],
    view.trials.map(t=>{
      const r=view.comparisons?.[t.branch]?.[id];
      return [btn('trial',t.branch,t.branch),diffText(r),esc(r?.candidate || r?.fault || (r?.after?'答对':'未答对'))];
    }));
  return html;
}
function diffText(r) {
  if (!r) return '无明细';
  if (r.fault) return '<b class="warn">异常</b>';
  if (r.before===r.after) return r.before?'仍答对':'仍答错';
  return r.after?'<b class="good">改对</b>':'<b class="warn">改错</b>';
}

function trialDetails(branch) {
  const t=view.trials.find(x=>x.branch===branch);
  const rows=view.comparisons?.[branch] || {};
  const visible=(view.samples || []).filter(s=>rows[s.id]);
  const title=branch===view.locked?.branch?'已锁定送验':t.qualified==null?'审查中':t.qualified?'达到送验条件':'未达到送验条件';
  return label(title,t.qualified?'done':'wait')+esc(owner(t.owner))+heading('验证的假设')+
    para(t.proposal.hypothesis)+para(t.proposal.prediction)+heading('候选提示词')+code(t.append)+
    heading('同批任务对照')+metrics(t.stats)+reviewData('audit',branch)+
    (visible.length?heading('逐题查看')+grid(['编号','基线','候选','变化'],visible.map(s=>{
      const r=rows[s.id];
      return [btn('sample',s.id,s.id.slice(0,8)),r.before?'对':'错',r.after?'对':'错',diffText(r)];
    })):'');
}
function drawCompare() {
  if (!view.trials.length) {
    $('compare').innerHTML='<div class="empty">暂无对照结果。'+(view.id?esc(view.message || '实验完成后在这里逐项查看结果。'):'请先发起任务。')+
      '　'+nodeLink(view.focus || 'lab','查看节点 →')+'</div>';
    return;
  }
  const trials=view.trials;
  let html='<h2>同一批任务上的候选表现</h2>'+
    para('点击分支查看改动、评审意见和逐题变化。净增百分点 = 100 ×（改对数 − 改错数）÷ 配对任务数。');
  if (!lastEvent('lab') && view.parent) html+=note('本轮补测沿用上一轮的开发对照结果。');
  html+=grid(['分支','原版答对','候选答对','改对','改错','严重退化','净增百分点','状态'],
    trials.map(t=>{
      const m=t.stats;
      return [btn('trial',t.branch,t.branch),m.baseline+' / '+m.n,m.candidate+' / '+m.n,m.fixed,m.regressed,m.critical,
        '<b class="'+(m.gain_pp>0?'good':'warn')+'">'+signed(m.gain_pp)+'</b>',
        t.branch===view.locked?.branch?'已锁定送验':t.qualified==null?'待审查':t.qualified?'可送验':'未达标'];
    }),'trials');
  if (view.locked) html+=para('主管选择 '+view.locked.branch+'。'+(view.selection || '沿用已锁定版本。'));
  const a=view.acceptance;
  if (a) html+=note('独立验收　'+a.n+' 个未见任务，改对 '+a.fixed+' 个，改错 '+a.regressed+' 个，净增 '+signed(a.gain_pp)+' 个百分点。')+
    nodeLink('verify','查看独立验收与表决 →');
  if (view.samples?.length && view.comparisons) {
    const samples=view.samples.filter(s=>trials.some(t=>view.comparisons[t.branch]?.[s.id]));
    html+='<h2>逐题追踪</h2>'+para('点击编号查看支持的假设、原版表现和各候选结果。下表只含开发与回归任务。')+
      grid(['任务编号','类型','原评分',...trials.map(t=>t.branch)],
        samples.map(s=>[btn('sample',s.id,s.id.slice(0,10)),s.score<=1?'开发':'回归',esc(s.score),
          ...trials.map(t=>diffText(view.comparisons[t.branch]?.[s.id]))]),'cases');
  } else html+=para('本次记录没有保存逐题对照。');
  replaceContent($('compare'),html);
}
function drawEvents() {
  const es=view.events;
  let html='<h2>执行记录</h2>'+para('按发生时间排列。同一节点可能多次执行，回放按记录顺序前进。');
  if (!es.length) html+='<div class="empty">还没有执行记录</div>';
  html+=es.map((e,i)=>'<div class="logrow"><small>'+esc(clock(e.time))+'</small>'+
    nodeLink(e.node,names[e.node]+(e.branch?' · '+e.branch:''))+
    '<span class="msg">'+esc(e.detail)+'</span>'+btn('jump',i+1,'回放 →','plain trace')+'</div>').join('');
  replaceContent($('events'),html);
}
