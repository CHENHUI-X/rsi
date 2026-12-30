// 编号与离线架构图一致。节点名称来自报告，说明写清承担者、输入和交付物。
const phases = [
  ['接入与规划','明确目标和可改范围','goal architect plancheck engine'],
  ['发现与立项','核实共性问题','wb find check scope'],
  ['研究与提案','查原因，设计改法','research peer design review'],
  ['实验与择优','比较同一批任务','optimize lab audit pool decide'],
  ['验收与审批','用未见任务复核','verify report human release'],
  ['研究方法改进','跨课题验证 · 按需','memory mem extract validate policy']
].map(([title, note, keys], i) => ({title, note, keys:keys.split(' '), id:'0'+i}));

// 角色、职责、入口、出口。未执行的节点只显示职责和预期交付物。
const spec = {
  goal: ['用户','manual','提交优化目标','用户输入','需要优化的任务和业务日期'],
  architect: ['架1','lead','找数据，定计划','任务、已授权的项目与材料','研究范围、可用场景和验证方法'],
  plancheck: ['审0×3','agent','核对目标和改动权限','研究计划、样本概况和预算','三席对计划的表决与理由'],
  engine: ['引擎','auto','定基线、预算和标准','通过审查的研究计划','本轮任务书和数据使用范围'],
  wb: ['数据','data','核对采集和评分进度','获准只读的业务数据','可评、待评、低分数量与缺项'],
  find: ['探1','agent','从低分记录归纳问题','同场景的低分样本和成功对照','共同失败表现和支持样本编号'],
  check: ['审1×3','agent','排查误判和偶发问题','问题描述、失败证据和成功对照','能否确认一类可复现的问题'],
  scope: ['主1','lead','选择课题和实验预算','核实后的问题和本轮预算','选定场景、优先级和约束'],
  research: ['研×3','agent','独立提出原因和改法','任务书、低分证据和成功对照','各自的假设、预测及反证条件'],
  peer: ['互评×3','agent','核对证据，寻找反例','有支持样本的独立提案','互评意见与保留的提案'],
  design: ['优化','opt','与提案人设计实验','通过互评的提案或退回意见','每条分支的改法、对照条件和风险'],
  review: ['审2×3','agent','检查能否验证假设','实验设计和可修改范围','对各分支的审查结论'],
  optimize: ['优化','opt','按方案修改提示词','审查通过的设计和历史反馈','各候选追加的提示词'],
  lab: ['平台','auto','同批回放原版和候选','基线、候选和开发任务','每个任务的前后变化和净改善'],
  audit: ['审3×3','agent','分别判断原因与收益','实验结果、预测和改动内容','归因、效果两项表决和理由'],
  pool: ['数据','data','记录改对和改错的题','全部已完成的对照和审查','候选记录与可送验的版本'],
  decide: ['主1','lead','选定版本或退回修改','符合送验条件的候选和审查意见','锁定版本、退回理由或停止决定'],
  verify: ['评1×3','agent','用未见任务盲评','锁定版本及隔离的独立验收集','验收汇总与三席表决，原题不回传'],
  report: ['引擎','auto','汇总效果与风险','通过验收的版本和实验记录','原始问题、优化结论、风险和回退办法'],
  human: ['人工','manual','批准、退回或暂缓','原始目标、证据、分歧和优化结论','人工决定、意见原文和退回去向'],
  release: ['引擎','auto','只生成离线交付包','人工批准的指定版本','离线交付包，保留回退办法'],
  memory: ['数据','data','保存每次审批原话','人工决定与锁定版本','意见、负责人和后续处理记录'],
  mem: ['数据','data','各阶段自动留档','实验结果、失败记录与人工意见','可追溯的研究记录，排除独立验收题'],
  extract: ['策1','agent','从成败记录提炼建议','各分支实测效果与人工意见','下轮可以验证的选案顺序'],
  validate: ['评2×3','agent','在新课题上比较方法','同预算的新课题对照','是否支持调整选案顺序'],
  policy: ['主1','lead','决定是否复用新方法','跨课题评估与适用条件','后续课题可选用的已验证策略']
};
const handoffs = {
  goal:'研究任务',architect:'研究计划',plancheck:'计划审查结论',engine:'采集范围与数据约束',
  wb:'低分样本与对照',find:'问题与证据',check:'核实结论',scope:'课题与开发样本',
  research:'独立提案',peer:'通过互评的提案',design:'对照实验设计',review:'准予实施的设计',
  optimize:'候选提示词',lab:'对照结果',audit:'两项表决',pool:'达标候选',decide:'锁定版本',
  verify:'验收汇总',report:'审批材料',human:'批准离线交付',memory:'意见与处理记录',
  mem:'研究记录',extract:'策略建议',validate:'新旧方法对照'
};
const pathKeys = phases.flatMap(p => p.keys);
const members = {
  architect:'研究架构师',find:'发现 Agent',check:'问题审查组',scope:'主管 Agent',
  peer:'交叉互评组',research:'独立研究员',review:'设计审查组',design:'优化研究员和原提案人',
  optimize:'原优化研究员',audit:'实验审查组',verify:'独立验收组',validate:'策略评估组',
  plancheck:'计划审查组',extract:'策略研究员',decide:'主管 Agent',policy:'主管 Agent',
  human:'业务负责人',goal:'任务发起人',engine:'研究引擎',wb:'业务数据源',lab:'实验平台',
  pool:'候选方案库',report:'研究引擎',release:'研究引擎',memory:'人工反馈记录',mem:'研究记录库'
};
const phaseOf = key => phases.find(p => p.keys.includes(key));
const statusTitle = {idle:'未执行',done:'已执行',wait:'等待处理',bad:'已停止',current:'正在执行',inherited:'沿用上轮'};
const lastEvent = key => view.events.findLast(e => e.node === key);
const stopped = s => /^(invalid|blocked|worker|failed|baseline|interrupted|verification_failed|conflict|budget_exhausted|incomplete_review)/.test(s);
function nodeStatus(key) {
  const event = lastEvent(key);
  if (view.focus === key) {
    if (replaying()) return event?.status === 'waiting' ? 'wait' : 'current';
    if (view.busy) return 'current';
    if (stopped(view.state)) return 'bad';
    if (/^(needs_|waiting|awaiting|paused|insufficient|unchanged|not_reproduced)/.test(view.state)) return 'wait';
  }
  if (event?.status === 'waiting') return 'wait';
  if (event) return 'done';
  if (view.continuation && (
    (key==='engine' && view.plan.direction) || (key==='find' && view.finding) ||
    (key==='research' && view.proposals.length && view.continuation.route!=='cause') ||
    (['lab','pool'].includes(key) && view.continuation.route==='coverage' && view.trials.length)
  )) return 'inherited';
  return 'idle';
}
function subtitle(key) {
  const e = lastEvent(key);
  const a = view.active;
  if (a?.node === key) {
    if (a.total) return a.detail+' · '+a.current+' / '+a.total;
    return (a.branch ? a.branch+' · ' : '')+(a.member || a.detail);
  }
  if (view.focus === key && !replaying() && ['bad','wait'].includes(nodeStatus(key))) {
    if (key === 'human') return view.state === 'paused' ? '已暂缓 · 等待复审' : '等待负责人决定';
    if (key === 'wb' && view.stats) return sourceCount(view.stats);
    return stateText(view.state);
  }
  if (nodeStatus(key)==='inherited') return '沿用上轮'+({engine:'计划',find:'问题',research:'提案',lab:'实验',pool:'候选'})[key];
  if (!e || replaying()) return spec[key][2];
  const s = view.stats, t = view.trials;
  const votes = (view.reviews || []).filter(r => r.node === key);
  if (key === 'wb' && s) return sourceCount(s);
  if (key === 'goal') return view.day || sourceText(view.source);
  if (key === 'engine' && view.plan.rules) return '最多比较 '+view.plan.rules.max_trials+' 个候选';
  if (key === 'find' && view.finding) return view.finding.ids.length+' 条低分证据';
  if (key === 'scope' && view.scope) return view.scope;
  if (key === 'research') return view.proposals.length+' 条根因假设';
  if (key === 'peer') return view.proposals.filter(p=>p.peer==='pass').length+' 条通过互评';
  if (key === 'design' && view.designs) return '设计 '+Object.keys(view.designs).length+' 组对照';
  if (key === 'optimize') return '已提交 '+view.events.filter(i=>i.node==='optimize').length+' 项改动';
  if (key === 'lab' && t.length) return t.length+' 个版本 · '+t[0].stats.n+' 个任务';
  if (key === 'pool' && t.length) return t.filter(r=>r.qualified).length+' / '+t.length+' 可送验';
  if (key === 'decide' && view.locked) return '锁定 '+view.locked.branch;
  if (key === 'verify' && view.acceptance) return view.acceptance.n+' 题 · 改对 '+view.acceptance.fixed+' 个';
  if (key === 'human' && view.feedback) return decisions[view.feedback.action];
  if (key === 'memory') return '已记录 '+(view.history?.length || 1)+' 次决定';
  if (key === 'mem') return '已记录 '+view.events.length+' 个事件';
  if (key === 'release') return '交付包已生成 · 未上线';
  if (votes.length === 1 && votes[0].result?.vote) {
    const vote=votes[0].result.vote;
    const count=votes[0].ballots.filter(b=>b.vote===vote).length;
    return count>votes[0].members.length/2 ? count+' / '+votes[0].members.length+' 票'+voteText(vote) : '无多数 · 待补证';
  }
  if (votes.length) return '已审查 '+votes.length+' 项';
  return spec[key][2];
}
function sourceCount(s) {
  return s.scored ? '已评 '+s.scored+' · 低分 '+s.low : s.pending ? '待评分 '+s.pending+' 条' : '已评 0 条 · 低分未知';
}
function roleLabel(key) {
  if (['design','optimize'].includes(key) && !replaying()) {
    const owners = new Set(Object.values(view.designs || {}).map(d=>d.owner));
    if (owners.size === 1) return owner([...owners][0]);
    if (owners.size > 1) return '优×'+owners.size;
  }
  return spec[key][0];
}
function drawMap() {
  const rows = phases.map((p,i)=>{
    const nodes = p.keys.map(key=>{
      const st = nodeStatus(key), role = roleLabel(key), sub = rolesOnly?spec[key][2]:subtitle(key);
      const label = names[key]+'，'+members[key]+'，'+stLabel(st)+'。'+sub;
      return '<button class="node '+spec[key][1]+' '+st+'" data-node="'+key+'" id="n-'+key+
        '" title="'+esc(label)+'" aria-label="'+esc(label)+'"><span class="cap"><span class="badge">'+esc(role)+
        '</span>'+names[key]+'</span><span class="sub">'+esc(sub)+'</span><i class="indicator"></i></button>';
    }).join('');
    return '<section class="lane'+(p.keys.includes(view.focus)?' focus':'')+'" data-lane="'+i+'">'+
      '<button class="phase" data-phase="'+i+'"><b><i>'+p.id+'</i>'+p.title+'</b><small>'+p.note+
      '</small></button><div class="nodes">'+nodes+'</div></section>';
  });
  $('map').classList.toggle('architecture',!view.id);
  replaceContent($('lanes'),rows.join(''));
  drawWires();
  const legend = [
    ['#2157ab','#2157ab','架构师与主管'],['#fff','#86a9de','研究与评审'],['#ebe4ff','#9576dd','优化研究员'],
    ['#d9f2ed','#70bcb0','程序'],['#ffe6c1','#d79342','人工'],['#e0e9f5','#9cb4cc','数据记录']
  ].map(([fill,stroke,label])=>'<span class="legend"><i style="--fill:'+fill+';--stroke:'+stroke+'"></i>'+label+'</span>').join('');
  let route = '';
  if (!replaying() && (view.previous_feedback?.route || view.feedback?.route)) {
    const fb = view.feedback?.route ? view.feedback : view.previous_feedback;
    route = '<div class="return">'+(fb===view.feedback?'人工退回':'上轮退回')+' → '+
      nodeLink(routes[fb.route][0],routes[fb.route][1])+'　'+esc(fb.advice||fb.coverage||'未提供共享建议')+'</div>';
  } else if (!replaying() && view.state==='verification_failed') {
    route = '<div class="return">独立验收未通过 → '+nodeLink('decide','主管根据失败摘要决定如何处理')+'</div>';
  }
  const guide=view.id?'点节点看执行详情，点箭头看数据流':'同号代表同一角色，×3 代表三个独立席位　·　点节点看分工，点箭头看数据流';
  $('below').innerHTML = route+'<div class="line wrapline">'+legend+'<div class="spacer"></div>'+
    '<span class="guide">'+guide+'</span></div>';
}
function stLabel(st) {
  if (!view.id) return '节点职责';
  return st==='current' && replaying() ? '回放位置' : statusTitle[st];
}
function flows() {
  const edges = [];
  const events=view.active ? [...view.events,view.active] : view.events;
  // 按交接时刻匹配上下游。B 设计被退回时，不能把 A 的实施记录接在 B 后面。
  const add = (from,to,label) => {
    const perBranch=['design','review','optimize','lab','audit'].includes(from);
    const sent=new Map(), received=new Map();
    for (const e of events) {
      const branch=perBranch ? e.branch || '' : '';
      if (e.node===from && e.status==='done') sent.set(branch,e);
      if (e.node===to && sent.has(branch)) received.set(branch,{out:sent.get(branch),into:e});
    }
    edges.push({from,to,label:label || handoffs[from],used:received.size>0,received});
  };
  const preflight = !lastEvent('engine') && nodeStatus('wb')!=='idle';
  for (let i=1;i<pathKeys.length;i++) {
    const from = pathKeys[i-1], to = pathKeys[i];
    if (to === 'memory') add('human','memory','保存每次决定和原话');
    else if (to === 'wb' && preflight) add('architect','wb','读取材料，核对缺项');
    else if (to === 'mem') add('memory','mem','关联人工决定与研究结果');
    else add(from,to);
  }
  // 跨课题复用发生在下一轮。只在职责总图上展示，不能算成本轮已执行的交接。
  if (!view.id) add('policy','scope','下轮立项复用已验证的研究方法');
  // 退回后的本轮直接复用上次证据。只连接本次确实发生的交接。
  if (!lastEvent('engine') && lastEvent('wb')?.status==='done') {
    if (lastEvent('scope')) add('wb','scope','原课题与退回原因');
    if (!lastEvent('peer') && lastEvent('scope') && (lastEvent('design') || view.active?.node==='design'))
      add('scope','design','原提案与修订要求');
    if (!lastEvent('scope') && (lastEvent('decide') || view.active?.node==='decide'))
      add('wb','decide','原锁定版本与验收要求');
  }
  return edges;
}

// 连接点按实际卡片的位置计算。SVG 只让线条及其两侧的小范围响应点击。
function drawWires() {
  if ($('map').hidden || !$('n-goal')) return;
  const box = $('map').getBoundingClientRect();
  const mobile = matchMedia('screen and (max-width:899px)').matches;
  const coord = id => {
    const b = $('n-'+id).getBoundingClientRect();
    return {x:(b.left+b.right)/2-box.left,y:(b.top+b.bottom)/2-box.top,
      l:b.left-box.left,r:b.right-box.left,t:b.top-box.top,b:b.bottom-box.top};
  };
  const shape = ({from,to}) => {
    const a=coord(from), b=coord(to);
    if (from==='policy') {
      const rail=mobile?-4:a.l-Math.min(30,box.width*.019);
      return ['M'+a.l+' '+a.y+' H'+rail+' V'+b.y+' H'+(b.l-2),rail,(a.y+b.y)/2];
    }
    if (from==='wb' && to==='scope' && !mobile) {
      const x=a.x-(a.r-a.l)/4, mid=a.t-8;
      return ['M'+x+' '+a.t+' V'+mid+' H'+b.x+' V'+(b.t-1),(x+b.x)/2,mid];
    }
    if (from==='wb' && to==='decide') {
      if (mobile) return ['M'+a.l+' '+a.y+' H4 V'+b.y+' H'+(b.l-1),4,(a.y+b.y)/2];
      const rail=b.l-10, mid=a.b+9;
      return ['M'+a.x+' '+a.b+' V'+mid+' H'+rail+' V'+b.y+' H'+(b.l-1),(a.x+rail)/2,mid];
    }
    if (from==='scope' && to==='design') {
      const x=a.x+(a.r-a.l)/4;
      if (mobile) {
        const mid=a.b+16,rail=box.width-4;
        return ['M'+x+' '+a.b+' V'+mid+' H'+rail+' V'+b.y+' H'+(b.r+1),(x+rail)/2,mid];
      }
      const mid=(a.b+b.t)/2;
      return ['M'+x+' '+a.b+' V'+mid+' H'+b.x+' V'+(b.t-2),(x+b.x)/2,mid];
    }
    if (Math.abs(a.y-b.y)<3) return a.x<b.x
      ? ['M'+a.r+' '+a.y+' H'+(b.l-2),(a.r+b.l)/2,a.y]
      : ['M'+a.l+' '+a.y+' H'+(b.r+2),(a.l+b.r)/2,a.y];
    if (mobile && phaseOf(from)!==phaseOf(to)) {
      const lane=$('n-'+from).closest('.lane').getBoundingClientRect();
      const mid = lane.bottom-box.top+10;
      const start = from==='architect' ? 'M'+a.r+' '+a.y+' H'+(box.width-5) : 'M'+a.x+' '+a.b;
      return [start+' V'+mid+' H4 V'+b.y+' H'+(b.l-1),a.x/2,mid];
    }
    if (Math.abs(a.x-b.x)<(b.r-b.l)*.38) {
      const x=(a.x+b.x)/2;
      return ['M'+x+' '+a.b+' V'+(b.t-2),x,(a.b+b.t)/2];
    }
    const mid=(a.b+b.t)/2;
    return ['M'+a.x+' '+a.b+' V'+mid+' H'+b.x+' V'+(b.t-2),(a.x+b.x)/2,mid];
  };
  let svg = '<defs>'+['#9badc1','#395b80','#087892'].map((color,i)=>
    '<marker id="arrow'+i+'" markerWidth="7" markerHeight="8" viewBox="0 0 7 8" refX="7" refY="4" orient="auto" markerUnits="userSpaceOnUse"><path d="M0 0 L7 4 L0 8Z" fill="'+color+'"/></marker>').join('')+'</defs>';
  for (const flow of flows()) {
    const [d,x,y]=shape(flow), label=names[flow.from]+' → '+names[flow.to]+' · '+flow.label;
    const solid=flow.used || !view.id;
    const reuse=flow.from==='policy';
    const trace=reuse && !mobile ? '<rect x="'+(x-8)+'" y="'+(y-33)+'" width="16" height="66" rx="6" fill="white"/>'+
      [...'下轮复用'].map((char,i)=>'<text x="'+x+'" y="'+(y-18+15*i)+'" text-anchor="middle">'+char+'</text>').join(''):'';
    svg+='<g class="wire'+(solid?' used':'')+(reuse?' reuse':'')+'" role="button" tabindex="0" data-flow="'+flow.from+'-'+flow.to+'" aria-label="'+label+
      '"><title>'+label+'</title><path class="link" d="'+d+'" marker-end="url(#arrow'+(reuse?2:Number(solid))+')"/>'+trace+'<path class="hit" d="'+d+'"/>'+
      '<circle class="target" cx="'+x+'" cy="'+y+'" r="9" fill="transparent" pointer-events="all"/></g>';
  }
  replaceContent($('wires'),svg);
}
