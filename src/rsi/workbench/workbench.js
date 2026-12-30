'use strict';
const $=id=>document.getElementById(id);
const {initial,settings,names}=JSON.parse($('payload').textContent);
const online=Boolean(settings),standalone=!online && !initial;
const blank=()=>({id:'',task:'',state:'empty',busy:false,focus:'',plan:{},events:[],proposals:[],trials:[]});
const routes={cause:['research','独立研究员重查原因'],change:['design','原优化研究员修订'],coverage:['verify','验收组换题补测']};
const decisions={approve:'已批准离线交付',pause:'暂缓',return:'退回'};
const voteText=v=>({pass:'通过',return:'退回',evidence:'补证',no_evidence:'缺少支持证据'})[v] || '待评';
const sourceText=s=>({demo:'合成演示',query:'查询 Agent',auto:'自动识别',jsonl:'本地任务集'})[s] || '未定位来源';
const esc=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')
  .replaceAll('"','&quot;').replaceAll("'",'&#39;');
const clock=t=>t?.slice(11,19);
const timeText=t=>t?.slice(0,19).replace('T',' ');
const signed=n=>(n>0?'+':'')+Number(n).toFixed(2);
const owner=s=>/^optimizer\.[1-3]$/.test(s) ? '优'+String.fromCharCode(64+Number(s.at(-1))) : s;
const btn=(attr,key,text,cls='')=>'<button type="button" data-'+attr+'="'+esc(key)+'" class="'+cls+'">'+esc(text)+'</button>';
const nodeLink=(k,text)=>btn('node',k,text || names[k],'plain');
const runPattern=/^(?:research|query|jsonl|demo)\/\d{8}_\d{6}_[a-f0-9]{10}$/;
function runLink(id,text) {
  if (!runPattern.test(id)) return '';
  return online?btn('run',id,text,'plain'):'<a class="button" href="../../'+id+'/overview.html">'+esc(text)+'</a>';
}
function stateText(s) {
  return ({
    empty:'未选择任务',running:'执行中',waiting_data:'等待数据',needs_input:'缺少材料',needs_config:'待配置离线程序',
    needs_holdout:'等待新验收题',needs_evidence:'待补证',needs_scope:'需明确范围',needs_rubric:'缺少评分标准',
    awaiting_human:'待人工审批',paused:'暂缓审批',returned:'已退回',approved_offline:'已离线交付',
    verification_failed:'独立验收未通过',no_candidate:'无达标候选',no_issue:'未发现低分',no_data:'无可评任务',
    unchanged:'方案没有变化',not_reproduced:'未复现',insufficient_evidence:'共性证据不足',
    baseline_changed:'基线已变化',baseline_failed:'基线回放失败',interrupted:'运行中断',budget_exhausted:'预算用尽',
    worker_error:'程序执行失败',worker_timeout:'程序超时',invalid_reply:'返回格式异常',blocked_leakage:'数据隔离未通过',
    invalid_input:'输入异常',invalid_source:'数据异常',needs_context:'缺少上下文',needs_data:'缺少样本',
    invalid_lock:'版本校验失败',incomplete_review:'缺少有效票',conflict:'评审冲突',needs_reference:'缺少参考答案',
    invalid_evidence:'证据编号不符'
  })[s] || s;
}
let latest=initial || blank(),view=latest,runs=[],tab='map',selected='',token='',inspector=null;
let playIndex=null,playTimer=null,pollTimer=null,requestNo=0,submitting=false,loadErrors=0;
let rolesOnly=false;
const replaying=()=>playIndex!==null;
const urlKey=()=>location.hash.slice(1);
const savedBusy=()=>!online && initial?.busy;
const isReviewer=()=>['awaiting_human','paused'].includes(view.state);
const resumable=()=>!view.next && !['running','approved_offline','awaiting_human','paused','no_issue','empty'].includes(view.state);
const dialog=$('drawer');

function replaceContent(el,string) {
  if (el.rsiContent===string) return;
  const current=el.contains(document.activeElement) ? document.activeElement : null;
  const index=current ? Array.from(el.querySelectorAll('button,[tabindex]')).indexOf(current) : -1;
  const open=Array.from(el.querySelectorAll('details')).map(d=>d.open);
  const top=el.scrollTop;
  el.innerHTML=string;
  el.rsiContent=string;
  if (index>=0) el.querySelectorAll('button,[tabindex]')[index]?.focus({preventScroll:true});
  el.querySelectorAll('details').forEach((d,i)=>{ if(open[i]) d.open=true; });
  el.scrollTop=top;
}
function primaryAction(key) {
  if (!online || !view.id || replaying() || view.busy || view.next) return '';
  if (isReviewer()) return btn('action','review','处理审批 →','primary cta');
  if (!key && resumable()) return btn('action','resume','恢复任务','cta');
  return '';
}
function headline() {
  const v=latest;
  document.title=(v.task || '全局架构')+' · RSI 研究蜂群';
  if (!v.id) {
    if (online && selected) {
      replaceContent($('summary'),'<div class="title"><h1>正在读取任务记录…</h1></div>');
      return;
    }
    const start=standalone?'':btn('action','demo','运行合成示例 →','cta');
    replaceContent($('summary'),'<div class="title"><h1>全局架构</h1><span class="tag">'+phases.length+' 个模块 · '+
      pathKeys.length+' 个节点</span>'+start+'</div><p class="meta">00–04 从业务问题走到人工审批。05 用新课题验证研究方法，通过后供下轮立项复用。</p>');
    return;
  }
  const focus=(replaying()?view.focus:v.focus) || 'goal';
  const homeStatus=v.busy && v.active && !savedBusy() ? (v.state==='waiting_data'?'等待上游':'执行中') : stateText(v.state);
  const tone=stopped(v.state)?'bad':v.busy?'current':v.state==='approved_offline'?'done':'wait';
  const meta=[sourceText(v.source),v.day || timeText(v.created), '编号 '+v.id.slice(-8)];
  const active=v.active;
  let detail=active?.detail || v.message || '已接收任务';
  if (active?.branch) detail+=' · '+active.branch;
  if (active?.total) detail+=' · 已完成 '+active.current+'/'+active.total;
  if (active?.member) detail+=' · '+active.member;
  if (v.state==='awaiting_human' && !v.busy && v.acceptance && v.locked) {
    detail='候选 '+v.locked.branch+' 通过独立验收，'+v.acceptance.n+' 题改对 '+v.acceptance.fixed+' 个、改错 '+v.acceptance.regressed+' 个';
  }
  const point=stepName(focus)+(replaying()?'　回放中 · '+playIndex+' / '+v.events.length:'　'+detail);
  const status=replaying()?label('历史回放','current'):label(savedBusy()?'执行中快照':homeStatus,tone);
  const info='<div class="title"><h1 title="'+esc(v.task)+'">'+esc(v.task)+'</h1>'+status+
    primaryAction()+'</div><div class="line meta wrapline">'+
    '<span>'+esc(meta.join('　·　'))+'</span><span class="divider">|</span><span class="point" title="'+esc(point)+'">'+
    nodeLink(focus,point)+'</span></div>';
  replaceContent($('summary'),info);
  if ($('announcement').textContent!==point) $('announcement').textContent=point;
}
function controls() {
  const v=latest, total=v.events.length;
  $('navigation').hidden=!v.id;
  document.querySelectorAll('[data-tab]').forEach(b=>{
    b.setAttribute('aria-current',String(b.dataset.tab===tab));
    const key=b.dataset.tab;
    const text={map:'全局架构',compare:'实验对比',events:'执行记录'}[key];
    const count={map:pathKeys.length,compare:replaying()?(view.events.at(-1)?.trials ?? '—'):v.trials.length,events:total}[key];
    replaceContent(b,text+'<sup>'+count+'</sup>');
    $(key).hidden=tab!==key || (online && Boolean(selected) && !v.id);
  });
  $('below').hidden=$('map').hidden;
  $('scrub').hidden=!replaying();
  let html='';
  if (tab==='map') html='<span class="key" style="--key:#098471">已执行</span>'+
    '<span class="key" style="--key:#2267d5">执行中</span><span class="key" style="--key:#d27912">待处理</span>'+
    '<span class="key idle">未执行</span>';
  if (!replaying()) {
    if (v.parent) html+=runLink(v.parent,'← 上一轮');
    if (v.next) html+=runLink(v.next,'下一轮 →');
    if (tab==='map') html+=btn('action','roles',rolesOnly?'看进度':'看职责','plain');
    if (total) html+=btn('jump',1,'▷ 回放','plain');
    if (v.id) html+=btn('node','goal','任务详情','plain wide');
  }
  replaceContent($('playback'),html);
  if (!replaying()) return;
  $('step').max=total;
  $('step').value=playIndex;
  $('position').value=playIndex+' / '+total;
  $('back').disabled=playIndex===1;
  $('forward').disabled=playIndex===total;
  $('play').textContent=playTimer?'暂停':'播放';
  const e=view.events.at(-1);
  $('frame').textContent=[clock(e.time),names[e.node],e.branch,e.detail].filter(Boolean).join('　');
}
function render() {
  view=latest;
  if (replaying()) {
    // 事件只提供当时的计数。旧记录没有计数时，不外推后续实验、审批或投票结果。
    playIndex=Math.min(playIndex,latest.events.length);
    const es=latest.events.slice(0,playIndex),last=es.at(-1);
    view={...blank(),id:latest.id,source:latest.source,events:es,focus:last.node,
      calls:latest.calls?.slice(0,last.calls || 0),reviews:latest.reviews?.slice(0,last.reviews || 0)};
  }
  headline();
  controls();
  if (!$('map').hidden) drawMap();
  if (tab==='events') drawEvents();
  if (tab==='compare') drawCompare();
  if (dialog.open && inspector) renderInspector();
}
function stopPlay() {
  clearInterval(playTimer);
  playTimer=null;
}
function switchTab(value) {
  stopPlay();
  playIndex=null;
  tab=value;
  hide();
  render();
}
function jump(i) {
  stopPlay();
  hide();
  playIndex=i;
  rolesOnly=false;
  tab='map';
  render();
}
function startPlay() {
  if (playTimer) stopPlay();
  else {
    if (playIndex===latest.events.length) playIndex=1;
    playTimer=setInterval(()=>{
      if (playIndex<latest.events.length) playIndex++;
      if (playIndex>=latest.events.length) stopPlay();
      render();
    },1050);
  }
  render();
}

function panel(caption,title,content) {
  $('dkind').textContent=caption;
  $('dtitle').textContent=title;
  replaceContent($('details'),content);
  if (!dialog.open) dialog.showModal();
}
function hide() {
  inspector=null;
  if (dialog.open) dialog.close();
}
function inspect(kind,key,filter='') {
  stopPlay();
  if (replaying()) controls();
  inspector={kind,key,filter};
  renderInspector();
  $('details').scrollTop=0;
}
function renderInspector() {
  const {kind,key,filter}=inspector;
  if (kind==='node') {
    const phase=phaseOf(key);
    panel(phase.id+'　'+phase.title,names[key],nodeDetails(key,filter));
  } else if (kind==='flow') {
    const f=flows().find(f=>f.from+'-'+f.to===key);
    if (f) panel('数据流 · '+f.label,names[f.from]+' → '+names[f.to],flowDetails(f,filter));
    else panel('数据流','预检已结束',para('研究计划已启用，请查看最新的数据流。'));
  } else if (kind==='phase') {
    panel('模块 '+phases[key].id,phases[key].title,phaseDetails(key));
  } else if (kind==='trial') {
    panel('实验对比','分支 '+key,trialDetails(key));
  } else if (kind==='sample') {
    panel('开发与回归任务','任务 '+key.slice(0,10),sampleDetails(key));
  }
}
function listRuns() {
  const q=$('search').value.trim().toLowerCase();
  const filtered=runs.filter(r=>[r.task,r.id,r.day,stateText(r.state)].join(' ').toLowerCase().includes(q));
  const rows=filtered.map(r=>
    '<button class="rowbtn'+(r.id===selected?' selected':'')+'" data-run="'+esc(r.id)+'">'+
    '<div><strong>'+esc(r.task)+'</strong><span class="brief">'+esc(timeText(r.created))+' · '+esc(sourceText(r.source))+
    ' · '+esc(r.id.slice(-8))+'</span><span class="brief">'+esc(names[r.focus])+'　'+esc(stateText(r.state))+'</span></div></button>').join('');
  replaceContent($('history'),rows || para('没有符合条件的任务。'));
}
function historyPanel() {
  inspector=null;
  panel('当前运行目录','任务记录','<input type="search" id="search" aria-label="查找任务" placeholder="搜索任务、日期、状态或编号">'+
    (loadErrors?para(loadErrors+' 条记录无法读取，已跳过。'):'')+'<div id="history"></div>');
  $('search').oninput=listRuns;
  listRuns();
  $('search').focus();
}
function form(title,body,button,submit) {
  inspector=null;
  panel('RSI 研究蜂群',title,'<form id="actionForm">'+body+
    '<div class="error" role="alert"></div><button class="primary" type="submit">'+button+'</button></form>');
  const f=$('actionForm');
  f.onsubmit=async e=>{
    e.preventDefault();
    if (submitting) return;
    const b=f.querySelector('button[type="submit"]');
    b.textContent='正在处理…';
    b.disabled=true;
    submitting=true;
    try {
      await submit(Object.fromEntries(new FormData(f)));
    } catch (err) {
      f.querySelector('.error').textContent=err.message;
    } finally {
      submitting=false;
      b.disabled=false;
      b.textContent=button;
    }
  };
  $('details').scrollTop=0;
  return f;
}
const dateInput='<label for="date">业务日期（可选）</label><input type="date" name="day" id="date">';
function newTask() {
  const help=settings.configured?'已绑定工作台启动时指定的离线程序。':'尚未配置离线程序。真实任务会先核对数据与缺项。';
  const f=form('新建研究任务',
    '<label for="task">希望优化什么？</label><textarea id="task" name="task" maxlength="4000" required placeholder="对线上查询 Agent 今天的回复低分 case 进行优化"></textarea>'+
    '<label for="source">数据来源</label><select name="source" id="source">'+
    '<option value="auto">根据任务和项目自动定位</option><option value="query">查询 Agent 工作台（只读）</option>'+
    '<option value="jsonl">本地任务集（服务启动时指定）</option></select>'+
    dateInput+note(help)+para('可以在任务中写“今天”或“昨天”。恢复任务时沿用首次确定的日期。')+
    btn('action','demo','运行合成示例','plain'),'发起研究 →',body=>post('start',body));
  f.elements.task.focus();
}
function addMaterial(locked) {
  if (latest.source==='demo' || !(locked?settings.holdout:settings.configured || settings.project || settings.holdout)) return '';
  return '<label><input type="checkbox" name="supplement" value="yes"> 使用服务启动时指定的'+
    (locked?'新验收集':'补充材料')+'</label>';
}
function resumeTask() {
  const {id,revision}=latest;
  form('恢复研究',para(latest.task)+note(latest.message)+para(latest.hint)+
    (latest.source==='auto'?'<label for="source">补充数据来源</label><select name="source" id="source">'+
      '<option value="">自动定位</option><option value="query">查询 Agent 工作台</option>'+
      '<option value="jsonl">本地任务集</option></select>':'')+
    (latest.day?fields([['业务日期',latest.day]]):(latest.source==='demo'?'':dateInput))+
    addMaterial(!!latest.locked)+para('将生成新一轮记录，保留本轮的所有证据和人工意见。')+
    code(latest.command),'开始下一轮',body=>post('resume',{id,revision,...body}));
}
function reviewTask() {
  const {id,revision}=latest;
  const f=form('人工审批',reportData()+
    '<label for="decision">处理方式</label><select name="action" id="decision" required><option value="">请选择</option>'+
    '<option value="approve">批准离线交付</option><option value="return">退回并继续研究</option><option value="pause">暂缓审批</option></select>'+
    '<fieldset id="destination" hidden disabled><label for="route">退回原因与去向</label><select name="route" id="route" required>'+
    '<option value="">请选择</option><option value="cause">原因判断有误 → 独立研究员</option>'+
    '<option value="change">改法不合适 → 原优化研究员</option><option value="coverage">覆盖不足 → 独立验收组</option></select>'+
    '<label id="coverageLabel" hidden>补测场景标签<input name="coverage" id="coverage" maxlength="80" required disabled placeholder="与验收数据的 coverage 一致，如生效日"></label>'+
    addMaterial(true)+'</fieldset><label for="comment">审批原话（仅留档）</label>'+
    '<textarea name="comment" id="comment" maxlength="4000" required placeholder="写明决定的依据或需要补充的内容"></textarea>'+
    '<label for="advice">可共享建议（选填）</label><textarea name="advice" id="advice" maxlength="1000" placeholder="只写可交给研究组的建议，请勿填写验收原题、答案或个人信息"></textarea>'+
    para('批准仅生成离线交付包，不会发布到线上。'),
    '提交决定',body=>post('review',{id,revision,...body}));
  $('decision').onchange=()=>{
    const on=$('decision').value==='return';
    $('destination').hidden=$('destination').disabled=!on;
  };
  $('route').onchange=()=>{
    $('coverageLabel').hidden=$('coverage').disabled=$('route').value!=='coverage';
  };
}
function auth() {
  form('输入工作台口令','<label for="token">使用启动服务时设置的 RSI_WEB_TOKEN</label>'+
    '<input type="password" id="token" name="token" autocomplete="off" required>','打开工作台',async body=>{
      token=body.token;
      try {
        await refresh(true);
        hide();
      } catch(e) {
        token='';
        throw e;
      }
    });
}

function notice(message='') {
  $('notice').textContent=message;
  $('notice').hidden=!message;
}
async function api(endpoint,body) {
  const headers={'X-RSI':'1'};
  if (token) headers.Authorization='Bearer '+token;
  const options={headers,cache:'no-store'};
  if (body) {
    options.method='POST';
    headers['Content-Type']='application/json';
    options.body=JSON.stringify(body);
  }
  const resp=await fetch('/api/'+endpoint,options);
  const data=await resp.json();
  if (!resp.ok) throw Error(data.error || '请求失败');
  return data;
}
async function post(endpoint,body) {
  const result=await api(endpoint,body);
  await selectRun(result.id);
}
function connected(message,live=false) {
  $('connection').textContent=message;
  $('connection').classList.toggle('live',live);
}
let indexed=0;
async function refresh(force=false) {
  clearTimeout(pollTimer);
  if (settings.protected && !token) return;
  const n=++requestNo;
  try {
    if (force || !selected || Date.now()-indexed>6000 || $('search')) {
      const list=await api('runs');
      if (n!==requestNo) return;
      runs=list.runs;
      loadErrors=list.errors;
      indexed=Date.now();
      if (dialog.open && $('search')) listRuns();
      const first=runs[0];
      const newer=first && selected && first.id!==selected && first.created>=(latest.created || '');
      $('newest').hidden=!newer;
      if (newer) $('newest').dataset.run=first.id;
      if (!selected && runs.length) {
        selected=runs[0].id;
        history.replaceState(null,'','#'+selected);
      }
    }
    let incoming=blank();
    if (selected) incoming=await api('run?id='+encodeURIComponent(selected));
    if (n!==requestNo) return;
    const changed=force || incoming.id!==latest.id || incoming.revision!==latest.revision ||
      incoming.busy!==latest.busy || incoming.state!==latest.state;
    latest=incoming;
    if (changed && !replaying()) render();
    connected('自动刷新',true);
    notice();
  } catch (e) {
    if (n!==requestNo) return;
    connected('刷新失败');
    if (!settings.protected || !submitting) notice('未能更新运行记录。'+e.message+'　上次显示的内容可能已过期。');
    if (force) throw e;
  } finally {
    if (n===requestNo) pollTimer=setTimeout(()=>refresh(),document.hidden?8000:(latest.busy?900:3000));
  }
}
async function selectRun(id) {
  if (!runPattern.test(id)) throw Error('运行标识不正确');
  hide();
  stopPlay();
  playIndex=null;
  selected=id;
  rolesOnly=false;
  tab='map';
  if (urlKey()!==id) history.pushState(null,'','#'+id);
  if (id!==latest.id) {
    latest=blank();
    render();
  }
  await refresh(true);
}
const actions={
  close:hide, history:historyPanel, start:newTask, review:reviewTask, resume:resumeTask,
  roles:()=>{ rolesOnly=!rolesOnly; render(); },
  latest:()=>switchTab('map'), auth,
  demo:async ()=>{
    if (submitting) return;
    submitting=true;
    try { await post('start',{source:'demo'}); }
    finally { submitting=false; }
  }
};
async function handle(e) {
  const el=e.target.closest('button,[data-flow]');
  if (!el || el.disabled) return;
  const d=el.dataset;
  if (d.action) {
    if (online && settings.protected && !token && !['close','auth'].includes(d.action)) return auth();
    return actions[d.action]();
  }
  if (d.tab) return switchTab(d.tab);
  if (d.run) return selectRun(d.run);
  if (d.jump) return jump(Number(d.jump));
  if (d.branch!==undefined) return inspect(inspector.kind,inspector.key,d.branch);
  for (const kind of ['node','flow','phase','trial','sample']) {
    if (d[kind]!==undefined) return inspect(kind,d[kind]);
  }
}
function init() {
  document.addEventListener('click',e=>handle(e).catch(err=>notice(err.message)));
  $('wires').addEventListener('keydown',e=>{
    const k=e.target.dataset.flow;
    if (k && (e.key==='Enter' || e.key===' ')) {
      e.preventDefault();inspect('flow',k);
    }
  });
  dialog.addEventListener('click',e=>{
    if (e.target===dialog && e.clientX<dialog.getBoundingClientRect().left) hide();
  });
  dialog.onclose=()=>{
    if (!dialog.open) {
      inspector=null;
      $('details').replaceChildren();
      $('details').rsiContent=null;
    }
  };
  $('play').onclick=startPlay;
  $('back').onclick=()=>jump(Math.max(1,playIndex-1));
  $('forward').onclick=()=>jump(Math.min(latest.events.length,playIndex+1));
  $('step').oninput=e=>jump(Number(e.target.value));
  new ResizeObserver(drawWires).observe($('map'));
  window.addEventListener('beforeprint',drawWires);
  window.addEventListener('afterprint',drawWires);
  if (standalone) {
    document.querySelector('.bar-title').textContent='研究引擎';
    $('tools').innerHTML=btn('action','print','打印 / PDF');
    actions.print=()=>window.print();
  } else if (online) {
    $('tools').innerHTML='<button id="newest" class="plain wide" hidden>转到最新任务 →</button>'+
      btn('action','history','任务记录')+btn('action','start','＋ 新建任务','primary');
    selected=runPattern.test(urlKey()) ? urlKey() : '';
    window.addEventListener('popstate',()=>{
      if (runPattern.test(urlKey())) selectRun(urlKey()).catch(err=>notice(err.message));
    });
    document.addEventListener('visibilitychange',()=>{
      if (!document.hidden && (!settings.protected || token)) refresh();
    });
    if (settings.protected) auth();
    else refresh();
  } else {
    connected(savedBusy()?'执行快照':'离线快照');
    if (!savedBusy()) $('tools').innerHTML='<a class="button" href="report.html">研究报告 ↗</a>';
    else {
      const stale=()=>Date.now()-Date.parse(initial.active?.time || initial.events.at(-1)?.time || initial.created)>
        Math.max(120000,(initial.plan?.rules?.timeout || 60)*2000);
      setInterval(()=>{
        if (stale()) {
          notice('快照长时间未更新。请通过 make status 或工作台确认进程状态。');
        } else if (!dialog.open && tab==='map' && !replaying() && !document.hidden) location.reload();
      },2500);
    }
  }
  render();
}
document.addEventListener('DOMContentLoaded',init);
