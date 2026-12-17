import { $, api, esc, field, modal, observePortraits, problem, setPortraitSource, toast } from './common.js';
import { chooseClient, migrationView, outputField, watchOutput } from './setup.js';
import { setupDevices } from './devices.js';
import { mountBatch, updateTask, resultInfo, addTarget, showReport } from './batch.js';
import { mountFind } from './find.js';

const defaults = {output:'', hardlink:false, format:'wav', theme:'dark',sample_format:'pcm16', group_type:false, group_event:false, hide_base:true};
const settings = {...defaults, ...JSON.parse(localStorage.getItem('settings') || '{}')};
const ctx = {source:null, task:null, settings, api, toast, pick, start, openFolder,
  save, batch:(id, skins) => { switchMode('batch'); addTarget(id,skins); },
  retryFailed:()=>control('retry-failed'), cancel:() => control('cancel'), retry:() => control('retry'), refresh:preferences, deliver};
let boot, mode = 'find';
const labels = {running:'处理中', cancelling:'正在取消', ok:'已完成', partial:'部分完成',
  cancelled:'已取消', failed:'失败', skipped:'已跳过'};
const active = task => ['running','cancelling'].includes(task?.status);

function save() {
  localStorage.setItem('settings', JSON.stringify(Object.fromEntries(Object.keys(defaults).filter(k=>k!=='output').map(k=>[k,settings[k]]))));
  document.body.classList.toggle('theme-light', settings.theme === 'light' ||
    (settings.theme==='auto' && matchMedia('(prefers-color-scheme:light)').matches));
}

async function pick(kind) {
  try { return await api('pick', {kind}); }
  catch (error) { problem(error); return ''; }
}

async function openFolder(path) {
  try { await api('folder', {path}); } catch (error) { problem(error); }
}

$('dialog').addEventListener('click', async e => {
  const id = e.target.closest('[data-pick]')?.dataset.pick;
  if (id) {
    e.preventDefault();
    const input = $(id);
    const path = await pick('directory');
    if (path) {
      input.value = path;
      input.dispatchEvent(new Event('input'));
    }
  }
});

function switchMode(next) {
  if (!ctx.source) return choose();
  mode = next;
  $('welcome').hidden = true;
  for (const name of ['find','batch']) {
    $(name).hidden = name !== mode;
    $(name+'-tab').classList.toggle('active', name === mode);
  }
  if (mode === 'batch') mountBatch($('batch'), ctx);
  observePortraits();
}

function attach(source) {
  $('dialog').close();
  ctx.source=source;
  setPortraitSource(source);
  $('source-label').textContent=source.label;
  $('source').title=source.scope.client;
  mountFind(ctx);
  switchMode('find');
}

async function applySetup(path,locale) {
  const result=await api('setup',{path,locale,root:$('output').value});
  if (result.moving) { migrationView(); return; }
  const same=ctx.source?.scope.client===path && ctx.source?.locale===locale;
  Object.assign(settings,result.paths);
  $('dialog').close();
  if (!same) attach(result.source);
  else if (mode==='batch') switchMode(mode);
}

async function choose() {
  try {
    boot=await api('init');
    if (boot.moving) return migrationView();
    chooseClient(boot,applySetup);
  } catch(error) { problem(error); }
}

const samples = {pcm16:'PCM 16 位', pcm24:'PCM 24 位', pcm32:'PCM 32 位', float:'32 位浮点', auto:'自动 · 解码器输出'};
const formats = {wav:'WAV',wem:'原始文件',both:'原件和 WAV'};
function selectBox(id,label,options,value) {
  return `<div class="line space"><label for="${id}">${label}</label>
    <select class="input" id="${id}">${Object.entries(options).map(([k,v])=>
      `<option value="${k}" ${k===value?'selected':''}>${v}</option>`).join('')}</select></div>`;
}
function deliveryFields(format, single=false) {
  return `<div class="export-options">
    ${selectBox('format',single?'保存格式':'默认导出格式',formats,format)}
    <div id="samples" ${single && format==='wem'?'hidden':''}>${selectBox('sampling','WAV 采样格式',samples,settings.sample_format)}</div>
    <div class="line wrap"><span>输出分组</span>
      <label><input type="checkbox" id="group_type" ${settings.group_type?'checked':''}>按音频类型</label>
      <label><input type="checkbox" id="group_event" ${settings.group_event?'checked':''}>按事件</label></div>
    <div id="link-option" ${format==='wav'?'hidden':''}>
      <label><input type="checkbox" id="hardlink" ${settings.hardlink?'checked':''}>原件使用硬链接</label>
      <small>同一卷的两个文件名共用一份数据，节省空间。删除导出文件不影响原件，原地修改会同时改动原件。WAV 始终单独保存。</small>
    </div>
  </div>`;
}
function bindFormat(change=()=>{}) {
  $('format').onchange=()=>{
    $('samples').hidden=$('format').value==='wem';
    $('link-option').hidden=$('format').value==='wav';
    change();
  };
  for (const id of ['sampling','hardlink','group_type','group_event']) $(id).onchange=change;
}
function exportOptions() {
  return {format:$('format').value,sample_format:$('sampling').value,
    group_type:$('group_type').checked,group_event:$('group_event').checked,hardlink:$('format').value!=='wav' && $('hardlink').checked};
}

async function preferences() {
  if (!ctx.source) return choose();
  try { boot=await api('init'); }
  catch(error) { return problem(error); }
  if (boot.moving) return migrationView();
  const dialog = modal('工作台设置', `${outputField(boot)}
    <details><summary>默认导出格式 · ${formats[settings.format]}</summary>${deliveryFields(settings.format,true)}</details>
    <div class="field"><label for="playback-device">试听输出设备</label>
      <div class="line"><select class="input" id="playback-device"></select></div>
      <small id="device-note">切换后立即生效。</small></div>
    <label class="line"><input type="checkbox" id="hide-default" ${settings.hide_base?'checked':''}>默认隐藏原皮共用的声音</label>
    <div class="line space"><label for="theme">外观</label>
      <select id="theme" class="input"><option value="dark">深色工作室</option><option value="light">浅色桌面</option><option value="auto">跟随系统</option></select></div>`,
    '<button class="btn btn-sec" id="reset-source">切换客户端</button><button class="btn btn-primary" id="save">保存设置</button>');
  $('theme').value=settings.theme;
  setupDevices($('playback-device'),message=>{ if ($('device-note')) $('device-note').textContent=message; });
  bindFormat();
  $('reset-source').onclick = choose;
  const button=$('save');
  const sync=watchOutput(boot,button);
  button.onclick=async()=>{
    const changes={...exportOptions(),hide_base:$('hide-default').checked,theme:$('theme').value};
    button.disabled=true;
    try {
      if ($('output').value.trim()!==boot.custom) await applySetup(ctx.source.scope.client,ctx.source.locale);
      Object.assign(settings,changes);
      save();
      if (!button.isConnected) return;
      dialog.close();
      if (mode==='batch') switchMode(mode);
      window.dispatchEvent(new Event('preferences'));
    } catch(error) { sync(); problem(error); }
  };
}

function deliver(tracks, format, picked=false) {
  const single = tracks.length===1;
  const label = picked ? '导出所选 '+tracks.length+' 条' : '导出当前音频';
  const severalScopes = tracks.some(t=>JSON.stringify(t.scope)!==JSON.stringify(tracks[0].scope));
  const items = tracks.map(({scope,stamp,id,source,preferred})=>({scope,stamp,id,source,preferred}));
  const dialog = modal(label, `
    <div class="line wrap"><label><input name="destination-type" type="radio" checked id="default-output"> 默认目录</label>
      <label><input name="destination-type" type="radio" id="other-output"> 另存到其他目录</label></div>
    <div hidden id="other-path">${field('仅本次使用','destination','','请选择或输入完整目录')}</div>
    ${single?`<label class="field" for="filename">文件名（可选）<input class="input" id="filename" placeholder="可写一句台词或备注"></label>`:''}
    <small id="export-path" class="mono"></small>
    <details><summary id="advanced">高级设置</summary>${deliveryFields(format,true)}</details>`,
    '<button class="btn btn-sec" id="back">取消</button><button class="btn btn-primary" id="send">导出</button>');
  const button=$('send');
  const path=$('export-path');
  const destination=()=>$('default-output').checked ? settings.output : $('destination').value.trim();
  let files,serial=0;
  function display() {
    const root=destination();
    button.disabled=!root || (single && !files?.length);
    if (!root) { path.textContent='';return; }
    if (!single) {
      path.textContent=root+($('default-output').checked || severalScopes?'　按语言、英雄或地图、皮肤和版本整理':'');
      return;
    }
    if (!files) return;
    const name=$('filename').value.trim().replace(/\.(wem|ogg|wav)$/i,'');
    const first=files[0];
    const folder=[root.replace(/[\\/]$/,''),first.folder].filter(Boolean).join('\\');
    const matching=files.filter(f=>f.folder===first.folder);
    const suffix=matching.map(f=>f.suffix).join(' / ');
    const more=files.length>matching.length?'（共 '+files.length+' 个文件）':'';
    path.textContent=folder+'\n'+(name||first.stem)+suffix+more;
  }
  async function preview() {
    const options=exportOptions();
    const request=++serial;
    $('advanced').textContent='高级设置 · '+formats[options.format]+(options.hardlink?' · 硬链接':'');
    if (!single) return display();
    files=null;
    path.textContent='正在确认文件名…';
    display();
    try {
      const result=await api('export-preview',{item:items[0],organized:$('default-output').checked,...options});
      if (!path.isConnected || request!==serial) return;
      files=result;
      $('problem').hidden=true;
      display();
    } catch(error) { if (path.isConnected && request===serial) {path.textContent='';problem(error);} }
  }
  $('other-output').onchange = $('default-output').onchange = () => {
    $('other-path').hidden = $('default-output').checked;
    preview();
  };
  $('destination').oninput=display;
  if (single) $('filename').oninput=display;
  bindFormat(preview);
  $('sampling').onchange=null;
  $('hardlink').onchange=()=>{ $('advanced').textContent='高级设置 · '+formats[$('format').value]+($('hardlink').checked?' · 硬链接':''); };
  preview();
  $('back').onclick = () => dialog.close();
  button.onclick = async () => {
    const options = {...exportOptions(),filename:$('filename')?.value.trim(),organized:$('default-output').checked};
    button.disabled = true;
    try {
      await start({kind:'selection',action:'export',label:'导出 '+formats[options.format]+' · '+items.length+' 条',items,output:destination(),...options});
      settings.format=options.format;
      save();
      if (button.isConnected) dialog.close();
    } catch (err) { problem(err); }
    finally { button.disabled=false; }
  };
}

let polling;
function showTask(task) {
  clearTimeout(polling);
  const last = ctx.task;
  ctx.task = task;
  $('task').hidden = !task;
  if (!task) return;
  const p = task.progress;
  $('task').textContent = task.label + ' · ' + labels[task.status] +
    (active(task) && p.index && p.total && p.phase !== 'media' ? ` ${p.index}/${p.total}` : '');
  if (mode === 'batch') updateTask(task);
  if ($('job-body') && $('dialog').open) taskInfo();
  if (active(task)) polling = setTimeout(poll, 400);
  else if (last?.id === task.id && active(last)) {
    const folder=task.result?.folder || task.result?.output;
    if (folder && task.status==='ok') toast('导出完成',()=>openFolder(folder));
    else toast($('task').textContent + '，点击顶部任务查看结果');
  }
}

async function poll() {
  try { showTask(await api('task')); }
  catch { polling = setTimeout(poll,2000); }
}

async function start(payload) {
  const task = await api('start',payload);
  showTask(task);
  return task;
}

async function control(action) {
  try {
    const task = await api(action,{id:ctx.task.id});
    showTask(task);
    return task;
  } catch (err) { problem(err); }
}

async function showLog(task) {
  const phases = {submitted:'已提交', start:'开始处理', done:'对象处理结束', cancelling:'已请求取消', finished:'任务结束'};
  const dialog = modal(task.label+' · 任务记录','<div class="mono" id="log-list">正在读取…</div>',
    '<button class="btn btn-sec" id="back-task">返回任务</button><button class="btn btn-sec" id="reload-log">刷新</button>');
  const list = $('log-list');
  $('back-task').onclick = taskInfo;
  $('reload-log').onclick = () => showLog(task);
  try {
    const records = await api('log',{id:task.id});
    if (dialog.open && list.isConnected) list.innerHTML = records.map(r =>
      `<div>${esc([r.at.slice(11,23),r.target,phases[r.phase] || r.phase,labels[r.status],r.error].filter(Boolean).join(' · '))}</div>`
    ).join('');
  } catch (err) { list.textContent = err.message; }
}

function taskInfo() {
  const {status, label, progress, error, result} = ctx.task;
  const work = active(ctx.task);
  const stats = result?.totals;
  const simple = result?.folder && status==='ok' && result.targets.length===1 && result.targets[0].files?.length<=2 && result.targets[0].details?.files<=2;
  const rows = result?.targets || [];
  modal(label + ' · ' + labels[status], `<div id="job-body">
    ${work ? `${esc(progress.target)} · ${progress.completed ?? progress.index ?? 0} / ${progress.total ?? '…'}` : ''}
    ${simple ? `<p class="mono">${esc(result.folder)}</p>${rows[0].files.map(f=>`<p>${esc(f.file.split('/').pop())}${f.reused?' · 已存在':''}</p>`).join('')}` : ''}
    ${stats && !simple ? `<div class="task-counts">${resultInfo(stats)}
      ${stats.unstarted ? `剩余 ${stats.unstarted} 个对象未启动` : ''}</div>` : ''}
    ${esc(error || result?.error)}
    ${simple ? '' : rows.map(r => `<div class="info-card"><b>${esc(r.target)} · ${esc(labels[r.status] || r.status)}</b>
      <div>${esc(r.error || r.reason)}</div>
      ${rows.length>1?resultInfo(r):''}
      <div class="mono">${esc(r.export)}</div>
      ${(r.files || []).map(f => `<div class="mono">${esc(f.file)} ${f.reused?'· 已复用':''}</div>`).join('')}
      ${(r.export_errors || []).map(f => `<div class="error">${esc(f.file)} · ${esc(f.error)}</div>`).join('')}
      </div>`).join('')}</div>`,
    `<button class="btn btn-ghost" id="task-log">任务记录</button>
    ${work ? '<button class="btn btn-sec" id="abort">取消任务</button>' :
      status !== 'ok' ? '<button class="btn btn-sec" id="retry">按原选择重试</button>' : ''}
    ${ctx.task.retryable ? '<button class="btn btn-sec" id="retry-failed">仅重试失败项</button>' : ''}
    ${rows.length ? '<button class="btn btn-sec" id="report">完整报告</button>' : ''}
    ${result?.output ? '<button class="btn btn-sec" id="folder">打开所在文件夹</button>' : ''}
    `);
  $('task-log').onclick = () => showLog(ctx.task);
  if ($('abort')) $('abort').onclick = ctx.cancel;
  if ($('retry')) $('retry').onclick = ctx.retry;
  if ($('retry-failed')) $('retry-failed').onclick = ctx.retryFailed;
  if ($('report')) $('report').onclick = () => { $('dialog').close(); showReport(ctx.task,ctx); };
  if ($('folder')) $('folder').onclick = () => openFolder(result.folder || result.output);

}

$('choose').onclick = $('source').onclick = choose;
$('guide').onclick = () => modal('找声音与导出',`
  <div><b>找声音</b><p>先选大类再按需细分，例如“互动 → 对话”。也能直接搜“初遇 亚索”“对话 基兰”“大招”或原始事件名。关联对象有多个时选任意一个即可。没识别的可在“其他”里找。用 id:238018645 可搜指定音频。</p></div>
  <div><b>试听</b><p>点一条声音就能听。用 ↑ ↓ 切换，空格暂停或继续。展开皮肤旁的炫彩可以查看其他款式。</p></div>
  <div><b>导出</b><p>点右下角保存当前声音。用 ＋ 加入清单后，右下角只导出已选声音。再次点全选框取消当前结果。</p></div>
  <div><b>节省空间</b><p>试听和导出过的原件会自动保留。高级设置里的硬链接只适用于同一卷上的原始音频。两个文件名共用一份数据，删除导出文件不影响原件，原地修改会同时改动原件。用于剪辑时建议保持关闭。</p></div>`);
$('settings').onclick = preferences;
$('find-tab').onclick = () => switchMode('find');
$('batch-tab').onclick = () => switchMode('batch');
$('task').onclick = taskInfo;
$('reconnect').onclick = () => ctx.source ? poll() : init();

async function init() {
  try {
    boot=await api('init');
    if (boot.moving) return migrationView();
    Object.assign(settings,boot.paths);
    showTask(boot.task);
    if (boot.configured && boot.client.locales.includes(boot.locale)) {
      const source=await api('open',{path:boot.client.path,locale:boot.locale});
      return attach(source);
    }
    $('welcome').hidden=false;
    chooseClient(boot,applySetup);
  } catch(error) {
    $('welcome').hidden=false;
    if (boot?.clients) chooseClient(boot,applySetup,error.message);
    else problem(error);
  }
}

matchMedia('(prefers-color-scheme:light)').addEventListener('change',()=>{ if (settings.theme==='auto') save(); });
save();
init();
