'use strict';

const $ = id => document.getElementById(id);
const icons = {
  folder:'M3 6a2 2 0 0 1 2-2h5l2.5 3H19a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM3 10h18',
  folderPlus:'M3 6a2 2 0 0 1 2-2h5l2.5 3H19a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM12 10v7m-3.5-3.5h7',
  grid:'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
  history:'M3 10a9.1 9.1 0 1 1 1.9 8M3 4v6h6m3-3v5l3 2',
  shield:'M12 3l8 3v5c0 5-3 8-8 10-5-2-8-5-8-10V6l8-3m-3.4 9 2.2 2.2 4.7-4.7',
  spark:'M10 3c1.2 6 2.5 7.3 8 8.5-5.5 1.2-6.8 2.5-8 8.5-1.2-6-2.5-7.3-8-8.5C7.5 10.3 8.8 9 10 3Zm9-1v5m-2.5-2.5h5M19 16v5m-2.5-2.5h5',
  list:'M9 6h11M9 12h11M9 18h11M3 5.5 4 7l2-2.5M3 11.5 4 13l2-2.5M3 17.5 4 19l2-2.5',
  wallet:'M19 8V6a2 2 0 0 0-2-2H5a2 2 0 0 0 0 4h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6m18 6h-5a2 2 0 0 0 0 4h5',
  up:'M3 17l6-6 4 4 8-9m-7 0h7v7',retry:'M4 11a8 8 0 1 1 2.3 6.7M4 5v6h6',
  lock:'M6 10h12a1.5 1.5 0 0 1 1.5 1.5v8A1.5 1.5 0 0 1 18 21H6a1.5 1.5 0 0 1-1.5-1.5v-8A1.5 1.5 0 0 1 6 10Zm1 0V8a5 5 0 0 1 10 0v2m-5 4v3',
  arrow:'M3 12h17m-6-6 6 6-6 6', check:'m4 12 5 5L20 6',x:'M6 6l12 12M18 6 6 18',
  doc:'M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8l-5-5Zm0 0v6h5M9 13h6m-6 4h4',
  photo:'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Zm-2 13 6-6 5 5 3-3 4 4M15 9a1.3 1.3 0 1 0 0-.1',
  alert:'M12 8v5m0 3.5v.1M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0Z',
  clock:'M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0Zm9-5v5l3 2'
};
function el(tag, cls='', text='') {
  const item = document.createElement(tag);
  if (cls) item.className = cls;
  item.textContent = text;
  return item;
}
function draw(node, name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  const path = document.createElementNS(svg.namespaceURI, 'path');
  for(const [k,v] of Object.entries({viewBox:'0 0 24 24',fill:'none',stroke:'currentColor',
    'stroke-width':'1.8','stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true'})) svg.setAttribute(k,v);
  path.setAttribute('d',icons[name]);
  svg.append(path);
  node.append(svg);
  return node;
}
const icon = (name,cls='') => draw(el('i',cls), name);
document.querySelectorAll('[data-icon]').forEach(n=>draw(n,n.dataset.icon));
function button(label, cls, onClick, glyph) {
  const node = el('button',cls,label);
  node.type = 'button';
  if (glyph) node.prepend(icon(glyph));
  node.addEventListener('click', onClick);
  return node;
}
const statuses = {pending:'排队中',admission:'核对要求',planning:'正在分类',waiting:'待确认',
  executing:'移动中',verifying:'核对中',passed:'已通过',failed:'未通过',rejected:'已拒绝'};
const messages = {
  EMPTY_PLAN:'没有可以移动的文件。请检查文件是否已归位，或目录是否可读。',
  TASK_ERROR:'任务处理失败，请检查本机服务和文件夹状态。', TRACE_UNAVAILABLE:'操作日志不完整。已停止，请核对文件位置后再决定下一步。',
  MOVE_UNKNOWN:'未收到移动结果，已停止本次整理。请先核对原位置和目标位置，不要重复移动。',
  TIMEOUT:'确认已超时，计划已失效。请重新提交。', BUDGET_LIMIT:'已达到本次用量上限，任务已停止。',
  BILLED_OVERRUN:'模型回执超出预留量，已按实际用量记账并停止。', RETRY_LIMIT:'达到重判上限，仍无法确定文件类型。',
  SOURCE_CHANGED:'文件已发生变化，请重新生成计划。', CONFLICT:'目标位置出现同名文件。',NOT_FOUND:'找不到原文件，请重新生成计划。',
  AUTH_FAILED:'模型服务身份验证失败，请检查本机设置。', NO_BALANCE:'模型账户余额不足。',
  MISSING_API_KEY:'启动环境缺少模型凭证，请检查启动设置。', NETWORK_ERROR:'模型连接中断，请核对用量。',
  CONNECT_FAILED:'无法连接模型服务，请检查网络。', RATE_LIMITED:'模型请求过于频繁，请稍后再试。',
  INVALID_ADMISSION:'模型返回的判断格式有误，无法继续。', PROVIDER_ERROR:'模型服务暂时不可用。',
  VERIFY_FAILED:'文件与计划不完全一致。请检查下面的文件。', NOT_MOVED:'文件没有移动成功。',
  UNPLANNED_MOVE:'计划外文件的位置发生变化。', MISSING_FILE:'未找到该文件。',
  VERIFY_MISMATCH:'文件所在位置与计划不一致。', UNPLANNED_FILE:'目录中出现了计划外文件。',
  VERIFY_UNAVAILABLE:'无法读取目录以核对文件。', UNSAFE_PATH:'路径或文件类型不符合安全要求。',
  IO_ERROR:'文件可能正被占用或无法访问。', SKIPPED_ENTRY_CHANGED:'跳过的条目发生变化。',
  COUNT_MISMATCH:'文件总数与计划不符。'
};
const describe = code => messages[code] || '操作遇到问题，请检查文件和服务状态。';
const labels = {pending:'正在排队',admission:'正在核对整理要求',planning:'正在逐个分类文件',
  executing:'正在按批准的计划移动文件',verifying:'正在核对文件数量和位置'};
const states = {pending:'上一项任务结束后将自动开始。',admission:'正在判断是否属于文件整理任务。',
  planning:'计划生成后需要你确认，文件仍在原位。',executing:'请等待移动结束。',verifying:'正在核对遗漏、额外移动和目标位置。'};
const terminal = s => ['passed','failed','rejected'].includes(s);
const variant = s => terminal(s) || s==='waiting' ? s : 'busy';
const folder = $('folder'), request = $('request'), content = $('content'), actions = $('actions');
const dialog = $('dialog'), dialogBody = $('dialog-body');
let ids = document.querySelector('meta[name="tasks"]').content.split(',').filter(Boolean);
let currentId = null, historyItems = [], pollTimer, validationTimer, validationSeq = 0, generation = 0;
let submitting = false, deciding = false, displayed = null;
function banner(id, message='') {
  $(id).textContent = message;
  $(id).hidden = !message;
}
function service(active) {
  $('local').classList.toggle('lost', !active);
  $('local').lastChild.textContent = active ? '本地运行' : '连接中断';
}
async function api(url, body) {
  const options = body ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {};
  let resp, result;
  try {
    resp = await fetch(url, {...options, signal:AbortSignal.timeout(15000)});
    result = await resp.json();
  } catch {
    service(false);
    throw new Error('无法连接本地服务，请检查服务后重试。');
  }
  service(true);
  if (!resp.ok) {
    const error = new Error(result.message || '请求失败，请重试。');
    error.code = result.code;
    throw error;
  }
  return result;
}
const pathValue = () => folder.value.trim().replace(/^"([^"]+)"$/,'$1');
function hint(msg, type='') {
  $('folder-hint').className='hint '+type;
  $('folder-hint').textContent=msg;
  folder.setAttribute('aria-invalid', String(type==='error'));
}
async function checkFolder() {
  clearTimeout(validationTimer);
  const seq = ++validationSeq, value = pathValue();
  if (!value) {hint('请填写文件夹路径。','error'); return false;}
  hint('正在检查文件夹…');
  try {
    await api('/api/tasks',{folder:value,check_only:true});
    if (seq!==validationSeq) return false;
    hint('文件夹可用','good');
    return true;
  } catch (e) {
    if (seq===validationSeq) hint(e.message,'error');
    return false;
  }
}
folder.addEventListener('input',()=>{
  clearTimeout(validationTimer);
  validationSeq++;
  banner('submit-error');
  if (!pathValue()) return hint('请填写文件夹路径。','error');
  hint('正在检查文件夹…');
  validationTimer=setTimeout(checkFolder,260);
});
folder.addEventListener('blur',()=>{ if(!submitting) checkFolder(); });
request.addEventListener('input',()=>{
  banner('request-hint');
  request.removeAttribute('aria-invalid');
  banner('submit-error');
});
function historyCount(){
  $('history-count').hidden=!ids.length;
  $('history-count').textContent=ids.length;
}
function mobileScroll(){
  if(matchMedia('(max-width:760px)').matches) document.querySelector('.plan').scrollIntoView({block:'start'});
}
$('create').addEventListener('submit',async event=>{
  event.preventDefault();
  if (submitting || deciding) return;
  submitting=true;
  banner('submit-error');
  $('submit').disabled=true;
  $('submit').replaceChildren(el('span','spinner'),'正在提交…');
  try {
    if (!(await checkFolder())) {folder.focus(); return;}
    if (!request.value.trim()) {
      request.setAttribute('aria-invalid','true');
      $('request-hint').className='hint error';
      banner('request-hint','请填写整理要求。');
      request.focus(); return;
    }
    const result=await api('/api/tasks',{folder:pathValue(),request:request.value.trim()});
    ids.push(result.id);historyCount();
    openTask(result.id);
    mobileScroll();
  } catch (e) {
    if(e.code==='INVALID_ROOT' || e.code==='INVALID_TRACE_DIR') hint(e.message,'error');
    else banner('submit-error',e.message);
  } finally {
    submitting=false;
    $('submit').disabled=false;
    $('submit').replaceChildren(icon('spark'),'生成整理计划');
  }
});
function stepper(step) {
  document.querySelectorAll('.steps li').forEach((li,i)=>{
    li.removeAttribute('aria-current');
    li.classList.toggle('done',i<step);
    if(i===step) li.setAttribute('aria-current','step');
    li.firstElementChild.replaceChildren(i<step ? icon('check') : String(i+1));
  });
}
function stats(ledger) {
  const rate = n => n==null ? '—' : Number((n*100).toFixed(2))+'%';
  $('cost').textContent=ledger?.cost==null ? '—' : '¥'+ledger.cost;
  $('up').textContent=rate(ledger?.upgrade_rate);
  $('retry').textContent=rate(ledger?.rework_rate);
}
function clearPlan(title, status, cls, step){
  $('phase-title').textContent=title;
  $('status').className='badge '+cls;
  $('status').textContent=status;
  stepper(step);
  content.replaceChildren();
  actions.hidden=true;
  actions.replaceChildren();
}
function center(title, description, glyph, cls='') {
  const box=el('div','center');
  box.append(glyph ? icon(glyph,'result-icon '+cls) : el('span','spinner'),
             el('h3','',title), el('p','',description));
  content.append(box);
  return box;
}
function showProgress(task) {
  clearPlan('整理计划', statuses[task.state], 'busy',
    ['executing','verifying'].includes(task.state) ? 2 : 0);
  const box=center(labels[task.state], states[task.state], null);
  box.append(el('p','',task.folder || ''));
  if(task.state==='pending'){
    if(task.queue_position) box.append(el('p','','当前排队第 '+task.queue_position+' 位'));
    const other=historyItems.find(t=>t.state==='waiting');
    if (other) box.append(button('查看前面的待确认计划','text-btn',()=>openTask(other.id)));
  }
}
function fileLine(item, choices, choiceHandler, moved) {
  const node=el('div','file');
  const pic=item.category==='图片';
  const special=['表格','其他','压缩包'].includes(item.category);
  node.append(icon(pic?'photo':item.category==='表格'?'grid':'doc','file-icon '+(pic?'photo':special?'other':'')));
  const info=el('div');
  const dest=el('div','destination',item.target);
  dest.prepend(icon('arrow'));
  info.append(el('div','filename',item.source),dest,el('p','',moved?'已核对文件和目标位置':item.reason));
  if(choices){
    const select=el('select');
    select.setAttribute('aria-label',item.source+' 的重名处理方式');
    select.add(new Option('请选择处理方式',''));
    if (choices.can_keep) select.add(new Option('保留原名并移入','keep'));
    select.add(new Option('加上序号后移入','rename'));
    select.add(new Option('留在原处','stay'));
    select.addEventListener('change',()=>{
      select.classList.toggle('chosen',!!select.value);
      choiceHandler(item.source,select.value);
    });
    if(choices.occupied)info.append(el('p','','目标已有同名文件，保留已有文件。'));
    info.append(select);
  }
  node.append(info);
  return node;
}
function displayDetails(task) {
  const done=terminal(task.state), conflicts=task.conflicts || [];
  const passed=task.state==='passed', failed=task.state==='failed';
  const entries=task.plan || [], count=entries.length;
  const issues=Object.entries(task.failures || {});
  const selected=new Map();
  clearPlan(done?'整理结果':'整理计划',conflicts.length?'有重名':statuses[task.state],
            conflicts.length?'conflict':variant(task.state), done?2:1);
  const details=el('div','details');
  const path=el('div','pathline', task.folder);
  path.prepend(icon('folder'));details.append(path);
  if(task.ledger?.trace_complete===false && task.reason!=='TRACE_UNAVAILABLE'){
    const warning=el('div','warning','操作日志不完整，请核对并保存本次结果。');
    if(task.state==='rejected') warning.append(el('p','','任务编号 '+task.id));
    details.append(warning);
  }
  if(task.state==='rejected') {
    center('任务已拒绝',task.explanation || '你已拒绝这份计划，文件保持原位。','x');
    content.append(details);
    return;
  }
  if(passed){
    const v=task.verification;
    const box=el('div','success');
    box.append(el('h3','','整理完成，验证通过'),el('div','',
      '已移动 '+v.moved+' 个文件，目录内共 '+v.actual_count+' 个文件。位置和数量一致，无遗漏或多移。'));
    details.append(box);
  } else if(failed){
    const box=el('div','error-box');
    box.append(el('h3','','任务未通过'),el('div','',describe(task.reason)));
    if(task.reconciliation){
      const r=task.reconciliation;
      if(task.id) box.append(el('p','','任务编号 '+task.id));
      const totals=task.verification?.outcomes;
      if(totals) box.append(el('p','','计划 '+task.verification.planned+' 个，确认移动 '+totals.success+
        ' 个，失败 '+totals.failed+' 个（其中未执行 '+r.not_executed.length+' 个），待核对 '+totals.unknown+' 个。'));
      for(const [label,names] of [['已移动',r.moved],['未执行',r.not_executed],['待核对',r.unknown]]){
        for(const name of names) box.append(el('p','',label+' · '+name+' → '+r.targets[name]));
      }
      box.append(el('p','','箭头右侧为计划目标。请在关闭服务前保存清单，重启后不会自动重试。'));
    }else if(task.verification){
      const v=task.verification;
      box.append(el('div','', '计划移动 '+v.planned+' 个，已移动 '+v.moved+' 个。预计共 '+v.expected_count+
        ' 个文件，实际 '+(v.actual_count ?? '无法核对')+'。'));
    }
    details.append(box);
  }
  if (task.ledger?.billing_complete===false && done) details.append(el('div','warning','费用待核实，当前仅显示已知金额。'));
  const info=el('div','summary-line');
  if(!done || count) info.append(el('strong','', done?'原计划 '+count+' 个文件':'待移动 '+count+' 个文件'));
  if(task.skipped_count) info.append(el('span','', '已归位 '+task.skipped_count+' 个，已跳过'));
  if(task.left_in_place?.length) info.append(el('span','', '保留原位 '+task.left_in_place.length+' 个'));
  if(info.childElementCount) details.append(info);
  const otherIssues=issues.filter(([,reason])=>!task.reconciliation ||
    !['TRACE_UNAVAILABLE','MOVED_TRACE_UNCONFIRMED','MOVE_UNKNOWN','NOT_EXECUTED'].includes(reason));
  if(otherIssues.length){
    const box=el('div','error-box', '以下文件未完成，需单独检查');
    otherIssues.forEach(([name,reason])=>box.append(el('p','',name+' · '+describe(reason))));
    details.append(box);
  }
  if(task.left_in_place?.length) details.append(el('div','tips','按你的选择留在原处的文件有 '+task.left_in_place.join('、')));
  if (conflicts.length) {
    details.append(el('div','warning',conflicts.length+' 个文件需要处理重名。每组最多保留一个原名，其余可加序号或留在原处。选择后重新查看计划。'));
  }
  let confirm;
  const onChange=(name,value)=>{
    if(value) selected.set(name,value); else selected.delete(name);
    confirm.disabled=selected.size!==conflicts.length;
  };
  const byFile=new Map(conflicts.map(c=>[c.source,c]));
  const listing=el('div',count>8?'file-list long':'file-list');
  const ordered=[...entries].sort((a,b)=>Number(byFile.has(b.source))-Number(byFile.has(a.source)));
  for(const item of ordered) listing.append(fileLine(item,byFile.get(item.source),onChange,passed));
  if(count) details.append(listing);
  if(!count && !done) details.append(el('div','tips','这个文件夹是空的。确认后会再次核对文件数量。'));
  if(task.verification?.unexpected?.length) details.append(el('p','error-box','在计划外位置发现 '+task.verification.unexpected.join('、')));
  content.append(details);
  if(!done) {
    const group=el('div','row-actions');
    const reject=button('拒绝计划','button secondary',()=>act(task,'reject'));
    if(conflicts.length){
      confirm=button('更新计划','button primary',()=>act(task,'revise',Object.fromEntries(selected)),'retry');
      confirm.disabled=true;
    }else{
      confirm=button(count?'批准并移动':'批准并验证','button primary',()=>act(task,'approve'),'check');
    }
    group.append(reject,confirm);
    actions.append(group);
    actions.hidden=false;
  }
  const pending=historyItems.find(j=>j.id!==task.id&&!terminal(j.state));
  if(done && pending) details.append(button('查看下一项任务','text-btn',()=>openTask(pending.id)));
}
function render(task, force=false) {
  stats(task.ledger);
  const fingerprint = JSON.stringify([task.id,task.state,task.plan_id,task.conflicts,
                                     task.queue_position,task.state==='pending' && historyItems.map(j=>j.state)]);
  if(displayed===fingerprint&&!force)return;
  displayed=fingerprint;
  if(terminal(task.state)||task.state==='waiting')displayDetails(task);
  else showProgress(task);
}
async function act(task, action, choices) {
  if (deciding || currentId!==task.id) return;
  deciding=true;
  clearTimeout(pollTimer);
  const current=++generation;
  banner('notice');
  const buttons=actions.querySelectorAll('button');
  buttons.forEach(b=>b.disabled=true);
  try{
    const body={plan_id:task.plan_id};
    let url='/api/tasks/'+task.id+'/'+action;
    if(action==='revise'){
      url='/api/tasks';
      Object.assign(body,{task_id:task.id,choices});
    }
    const updated=await api(url,body);
    if(current!==generation)return;
    render(updated,true);
    if(action==='revise') banner('notice','计划已更新。请核对新的文件名和去向，再批准移动。');
    $('notice').className=action==='revise'?'updated':'';
    mobileScroll();
  }catch(e){
    if(current!==generation)return;
    $('notice').className='';
    banner('notice',e.message);
    buttons.forEach(b=>b.disabled=false);
  }finally{
    deciding=false;
    if(current===generation) refresh(current);
  }
}
async function refresh(current) {
  if(current!==generation || !currentId)return;
  try{
    const d=await api('/api/tasks/'+currentId);
    if(current!==generation)return;
    historyItems=d.history;
    ids=historyItems.map(t=>t.id);
    historyCount();
    render(d);
    if(!terminal(d.state)) pollTimer=setTimeout(()=>refresh(current),d.state==='waiting'?1800:650);
  }catch(e){
    if(current!==generation)return;
    displayed=null;
    clearPlan('整理计划','读取失败','failed',0);
    center('暂时无法查看任务',e.message,'alert','failed').append(
      button('重新读取','text-btn',()=>openTask(currentId)));
  }
}
function openTask(id){
  clearTimeout(pollTimer);
  const current=++generation;
  currentId=id;
  displayed=null;
  banner('notice');
  stats(null);
  clearPlan('整理计划','加载中','busy',0);
  center('读取任务中','请稍候…',null);
  refresh(current);
}
function openDialog(title){
  $('dialog-title').textContent=title;
  dialogBody.replaceChildren();
  if (!dialog.open) dialog.showModal();
}
$('close').onclick=()=>dialog.close();
dialog.addEventListener('click',e=>{
  const bounds=dialog.getBoundingClientRect();
  if(e.target===dialog && (e.clientX<bounds.left || e.clientX>bounds.right ||
     e.clientY<bounds.top || e.clientY>bounds.bottom)) dialog.close();
});
$('rules').onclick=()=>{
  openDialog('分类规则');
  for(const [name,list] of [
    ['文档','PDF、DOCX、DOC、TXT、MD、PPTX'],['表格','XLSX、XLS、CSV'],
    ['图片','JPG、JPEG、PNG、GIF、WEBP'],['音频','MP3、WAV、M4A'],
    ['视频','MP4、MOV、MKV'],['压缩包','ZIP、RAR、7Z'],
    ['代码','PY、JS、HTML、CSS、JSON'],['其他','其他后缀或没有后缀的文件']
  ]){
    const line=el('div','rule');
    line.append(el('b','',name),el('span','',list));
    dialogBody.append(line);
  }
  dialogBody.append(el('p','hint','按文件名最后一个后缀分类。已在对应文件夹中的文件会自动跳过。'));
};
async function history(){
  openDialog('任务记录');
  if(!ids.length){
    dialogBody.append(el('p','hint','本次服务启动以来，还没有任务。'));
    return;
  }
  dialogBody.append(el('div','center','正在读取任务…'));
  try{
    const data=await api('/api/tasks/'+ids.at(-1));
    if($('dialog-title').textContent!=='任务记录')return;
    historyItems=data.history;
    dialogBody.replaceChildren();
    for (const job of [...historyItems].reverse()){
      const entry=button('','entry',()=>{dialog.close();openTask(job.id);mobileScroll();});
      const text=el('div');
      text.append(el('div','filename',job.folder),el('small','','任务编号 '+job.id.slice(0,8)));
      entry.append(icon('folder','title-icon'),text,el('span','badge '+variant(job.state),statuses[job.state]));
      dialogBody.append(entry);
    }
    dialogBody.append(el('p','hint','服务重启后，任务记录会清空。费用与操作日志保存在本机。'));
  }catch(e){
    dialogBody.replaceChildren(el('p','error-box',e.message),button('重新读取','text-btn',history));
  }
}
$('history').onclick=history;
historyCount();
if(ids.length)openTask(ids.at(-1));
