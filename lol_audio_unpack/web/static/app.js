import { appearance } from './Studio.tsx';
import { $, api, esc, field, modal, observePortraits, problem, setPortraitSource, toast } from './common.js';
import { chooseClient, migrationView, outputField, watchOutput } from './setup.js';
import { setupDevices } from './devices.js';
import { mountBatch, leaveBatch, updateTask, resultInfo, addTarget, showReport } from './batch.js';
import { mountFind, showFavorites } from './find.js';
import { settings, loadSettings, persist } from './preferences.js';
import { setFavorites, archiveFavorites, refreshLibrary } from './favorites.js';
import { revealChange, selectChoice } from './interaction.js';
import './controls.js';

const ctx = {source:null, task:null, settings, api, toast, pick, start, openFolder,
  save, batch:(id, skins) => { switchMode('batch'); addTarget(id,skins); },
  retryFailed:()=>control('retry-failed'), cancel:() => control('cancel'), retry:() => control('retry'), refresh:()=>preferences(), deliver};
let boot, profileDirectory, mode = 'find';
const labels = {running:'处理中', cancelling:'正在取消', ok:'已完成', partial:'部分完成',
  cancelled:'已取消', failed:'失败', skipped:'已跳过'};
const active = task => ['running','cancelling'].includes(task?.status);

function save() {
  appearance(settings,save);
  return persist();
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
  if (!ctx.source && (next!=='favorites' || !profileDirectory || boot.outputError)) return choose();
  const previous=mode;
  mode = next;
  if (previous==='batch' && next!=='batch') leaveBatch();
  $('source').hidden = mode === 'favorites';
  $('welcome').hidden = true;
  $('find').hidden = mode === 'batch';
  $('batch').hidden = mode !== 'batch';
  if (mode !== 'batch') showFavorites(mode === 'favorites');
  if (previous !== mode && mode === 'find') window.dispatchEvent(new Event('resume-find'));
  selectChoice($('find-tab').parentElement, $(mode+'-tab'));
  if (mode === 'batch') {
    refreshLibrary();
    mountBatch($('batch'), ctx);
  }
  if (previous!==next) revealChange(next==='find' ? document.querySelector('#find .col-mid') : $(next));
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

async function applySetup(path,locale,root) {
  const result=await api('setup',{action:root===undefined?'client':'onboard',path,locale,root});
  if (result.moving) { migrationView(); return; }
  const same=ctx.source?.scope.client===path && ctx.source?.locale===locale && result.source?.label===ctx.source?.label;
  Object.assign(settings,result.paths);
  $('dialog').close();
  if (!same) attach(result.source);
  else if (mode==='batch') switchMode(mode);
}

async function choose() {
  try {
    boot=await api('init');
    if (boot.moving) return migrationView();
    if (!boot.onboarding && boot.outputError) return preferences();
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
    <div id="samples" ${format==='wem'?'hidden':''}>${selectBox('sampling','WAV 采样格式',samples,settings.sample_format)}</div>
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
    group_type:$('group_type').checked,group_event:$('group_event').checked,hardlink:$('hardlink').checked};
}
function deliveryOptions(options) {
  return {...options,hardlink:options.format!=='wav' && options.hardlink};
}

async function preferences(page='general') {
  if (!ctx.source && !profileDirectory) return;
  try { boot=await api('init'); }
  catch(error) { return problem(error); }
  if (boot.moving) return migrationView();
  if (boot.onboarding && mode!=='favorites') return chooseClient(boot,applySetup);
  const pages = [['general','工作台'],['player','播放器'],['delivery','存储与导出']];
  const option = (id, label, description, checked) => `<label class="pref-option">
    <span>${label}<small>${description}</small></span>
    <input type="checkbox" role="switch" aria-label="${label}" id="${id}" ${checked?'checked':''}></label>`;
  const dialog = modal('工作台设置', `<div class="preferences">
    <nav aria-label="设置分类">${pages.map(([id,name])=>`<button data-page="${id}" aria-controls="pref-${id}">${name}</button>`).join('')}</nav>
    <section id="pref-general">
    <div class="line space"><label for="theme">外观</label>
      <select id="theme" class="input"><option value="dark">海克斯</option><option value="light">清爽</option><option value="auto">跟随系统</option></select></div>
    ${option('adaptive-color','自适应配色','清爽主题下，「找声音」随英雄头像、皮肤原画或地图组队背景变色。',settings.adaptive_color)}
    ${option('show-recent','显示最近访问','在左栏保留本次访问的最近 4 个对象。关闭后清空记录。',settings.recent)}
    ${option('hide-default','默认隐藏原皮共用的声音','查看其他皮肤时，优先显示独立声音。',settings.hide_base)}
    </section>
    <section id="pref-player" hidden>
    <div class="field"><label for="playback-device">试听输出设备</label>
      <div class="line"><select class="input" id="playback-device"></select></div>
      <small id="device-note">切换后立即生效。</small></div>
    ${option('enable-region','区间循环','在播放器中显示 A/B 起止点，仅影响试听。',settings.region)}
    </section>
    <section id="pref-delivery" hidden>${outputField(boot)}
      ${option('save-preview','试听时自动保存原件','播放时在后台保存到媒体库。关闭时，收藏和导出仍会保留原件。',settings.save_preview)}
      ${option('save-visible','浏览时自动保存原件','读取列表时长时就入库，即使没有点击播放。滚动长列表会增加磁盘占用。',settings.save_visible)}
      ${deliveryFields(settings.format)}
      <div class="config-location">配置与收藏<small class="mono">${esc(profileDirectory)}</small>
        <small>更改存储位置会迁移媒体库。偏好和收藏记录保留在配置目录。</small></div></section>
    </div>`,
    '<button class="btn btn-sec" id="cancel-settings">取消</button><button class="btn btn-primary" id="save">保存设置</button>');
  $('theme').value=settings.theme;
  const tabs=dialog.querySelectorAll('[data-page]');
  function activate(page) {
    for (const tab of tabs) $('pref-'+tab.dataset.page).hidden=tab.dataset.page!==page;
    selectChoice(tabs[0].parentElement, dialog.querySelector(`[data-page="${page}"]`));
  }
  for (const tab of tabs) tab.onclick=()=>activate(tab.dataset.page);
  activate(page);
  setupDevices($('playback-device'),message=>{ if ($('device-note')) $('device-note').textContent=message; });
  bindFormat();
  $('cancel-settings').onclick = () => dialog.close();
  const button=$('save');
  const sync=watchOutput(boot,button);
  if (button.disabled || boot.outputError) activate('delivery');
  button.onclick=async()=>{
    const changes={...exportOptions(),hide_base:$('hide-default').checked,theme:$('theme').value,recent:$('show-recent').checked};
    changes.adaptive_color=$('adaptive-color').checked;
    changes.region=$('enable-region').checked;
    changes.save_preview=$('save-preview').checked;
    changes.save_visible=$('save-visible').checked;
    const root=$('output').value.trim();
    button.disabled=true;
    try {
      Object.assign(settings,changes);
      await save();
      if (root!==boot.custom || boot.outputError) {
        const result=await api('setup',{action:'output',root});
        if (result.moving) return migrationView();
        Object.assign(settings,result.paths);
      }
      window.dispatchEvent(new Event('preferences'));
      if (!button.isConnected) return;
      dialog.close();
      if (!ctx.source && mode!=='favorites') return init();
      if (mode==='batch') switchMode(mode);
      if (mode==='favorites') refreshLibrary();
    } catch(error) { sync(); problem(error); }
  };
}

function deliver(tracks, format, picked=false, favorites=false) {
  const single = tracks.length===1;
  const label = favorites ? '从媒体库导出 '+tracks.length+' 条' : picked ? '导出所选 '+tracks.length+' 条' : '导出当前音频';
  const severalScopes = tracks.some(t=>JSON.stringify(t.scope)!==JSON.stringify(tracks[0].scope));
  const items = tracks.map(({scope,stamp,id,source,preferred})=>({scope,stamp,id,source,preferred}));
  const dialog = modal(label, `
    <div class="line wrap"><label><input name="destination-type" type="radio" checked id="default-output"> 默认导出目录</label>
      <label><input name="destination-type" type="radio" id="other-output"> 另存到其他目录</label></div>
    <div hidden id="other-path">${field('仅本次使用','destination','','请选择或输入完整目录')}</div>
    ${single?`<label class="field" for="filename">文件名（可选）<input class="input" id="filename" placeholder="可写一句台词或备注"></label>`:''}
    <small id="export-path" class="mono"></small>
    ${tracks.some(t=>!t.scope.library) ? `<small class="export-library">原件同时保留在本地媒体库<span class="mono">${esc(settings.library)}</span></small>` : ''}
    <details><summary id="advanced">高级设置</summary>${deliveryFields(format,true)}<small>提交导出后记住以上设置，另存目录仅本次使用。</small></details>`,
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
    const options=deliveryOptions(exportOptions());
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
    const preferences = exportOptions();
    const options = {...deliveryOptions(preferences),filename:$('filename')?.value.trim(),organized:$('default-output').checked};
    button.disabled = true;
    try {
      await start({kind:'selection',action:'export',label:'导出 '+formats[options.format]+' · '+items.length+' 条',items,output:destination(),...options});
      persist(preferences);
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
    if (['archive','export'].includes(task.result?.action)) window.dispatchEvent(new Event('library-changed'));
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
      ${(r.archive_errors || []).map(f => `<div class="error">ID ${esc(f.id)} · ${esc(f.error)}</div>`).join('')}
      </div>`).join('')}</div>`,
    `<button class="btn btn-ghost" id="task-log">任务记录</button>
    ${work ? '<button class="btn btn-sec" id="abort">取消任务</button>' :
      !['ok','skipped'].includes(status) ? '<button class="btn btn-sec" id="retry">按原选择重试</button>' : ''}
    ${ctx.task.retryable ? '<button class="btn btn-sec" id="retry-failed">仅重试失败项</button>' : ''}
    ${rows.length ? '<button class="btn btn-sec" id="report">完整报告</button>' : ''}
    ${result?.output ? '<button class="btn btn-sec" id="folder">打开所在文件夹</button>' : ''}
    ${result?.action==='archive' ? '<button class="btn btn-primary" id="show-library">查看媒体库</button>' : ''}
    `);
  $('task-log').onclick = () => showLog(ctx.task);
  if ($('abort')) $('abort').onclick = ctx.cancel;
  if ($('retry')) $('retry').onclick = ctx.retry;
  if ($('retry-failed')) $('retry-failed').onclick = ctx.retryFailed;
  if ($('report')) $('report').onclick = () => { $('dialog').close(); showReport(ctx.task,ctx); };
  if ($('folder')) $('folder').onclick = () => openFolder(result.folder || result.output);
  if ($('show-library')) $('show-library').onclick = () => { $('dialog').close(); switchMode('favorites'); };

}

$('choose').onclick = $('source').onclick = choose;
$('guide').onclick = () => modal('找声音与导出',`
  <div><b>找声音</b><p>滚动英雄名单或靠近名单右缘，点浮出的首字母跳转。悬停大类或点击旁边的箭头展开筛选，例如“互动 → 对话”。选“音乐”后，点结果数旁的“查看全部”可听到未关联事件的音乐。使用列表右侧的目录跳转。也能直接搜“初遇 亚索”“对话 基兰”“大招”或原始事件名。关联对象有多个时选任意一个即可。没识别的可在“其他”里找。用 id:238018645 可搜指定音频。</p></div>
  <div><b>试听与收藏</b><p>点声音试听，用 ↑ ↓ 切换，空格暂停或继续。播放器可切换播放顺序，在设置中可开启 A/B 区间循环。点爱心保存原件并加入“我的收藏”。取消收藏仍保留原件。</p></div>
  <div><b>本地媒体库</b><p>按游戏版本和语言找回已保存的声音。游戏更新或卸载后仍可试听和导出。相同原件只存一份。默认浏览、试听不入库，可在“设置 → 存储与导出”分别开启自动保存。</p></div>
  <div><b>普通与经典</b><p>同一款皮肤只列一次。点“展开模式”查看两种模式的不同声音，也可以切换模式或输入完整皮肤 ID 单独选择。批量勾选整位英雄会包含经典模式。只想取当前列表时，用“全选结果”。“＋ 批量”带入所选皮肤，包含共用声音，无需另选原皮。</p></div>
  <div><b>批量处理</b><p>选“音乐”后，中栏自动列出有音乐的英雄和皮肤，以及地图和公共资源。切换音频内容会保留原来的勾选。批量入库和音频导出默认包含相应的选人音频，可勾选“仅取独有音频”。同一英雄的相同原件默认只导出一份，可在高级设置中按来源分别导出。事件检查只读。</p></div>
  <div><b>导出</b><p>右下角默认导出当前声音，有勾选时只导出清单内的声音。也可右键选择“导出此条”，不影响已有勾选。媒体库和找声音各自保留选择。默认按音频类型分目录。批量高级设置自动保存，导出弹窗在提交后记住设置。另存只更改本次文件的去向，从游戏导出的原件仍保留在媒体库。</p></div>
  <div><b>节省空间</b><p>高级设置里的硬链接只适用于同一卷上的原始音频。两个文件名共用一份数据，删除导出文件不影响原件，原地修改会同时改动原件。用于剪辑时建议保持关闭。</p></div>`);
$('settings').onclick = () => preferences(mode==='favorites' ? 'delivery' : 'general');
$('find-tab').onclick = () => switchMode('find');
$('favorites-tab').onclick = () => switchMode('favorites');
$('batch-tab').onclick = () => switchMode('batch');
$('task').onclick = taskInfo;
$('reconnect').onclick = () => ctx.source ? poll() : init();

async function init() {
  try {
    boot=await api('init');
    if (boot.moving) {
      delete document.documentElement.dataset.startup;
      return migrationView();
    }
    const profile=await api('profile');
    profileDirectory=profile.directory;
    loadSettings(profile.settings);
    setFavorites(profile.favorites);
    save();
    delete document.documentElement.dataset.startup;
    window.dispatchEvent(new Event('profile-loaded'));
    Object.assign(settings,boot.paths);
    showTask(boot.task);
    if (!boot.onboarding && boot.outputError) {
      $('welcome').hidden=false;
      $('welcome').querySelector('p').textContent=boot.outputError;
      $('choose').textContent='确认存储位置';
      return preferences();
    }
    if (!boot.onboarding) archiveFavorites();
    if (boot.configured && boot.client.locales.includes(boot.locale)) {
      try {
        const source=await api('open',{path:boot.client.path,locale:boot.locale});
        return attach(source);
      } catch(error) {
        if (ctx.source) throw error;
        toast('客户端打开失败，仍可使用媒体库。'+error.message);
      }
    }
    mountFind(ctx);
    if (!boot.outputError && (boot.stored || profile.favorites.length)) return switchMode('favorites');
    $('welcome').hidden=false;
    if (!boot.onboarding) {
      $('welcome').querySelector('p').textContent='请选择要读取的游戏客户端和音频语言。';
      $('choose').textContent='选择客户端';
    }
    chooseClient(boot,applySetup);
  } catch(error) {
    delete document.documentElement.dataset.startup;
    $('welcome').hidden=false;
    if (boot?.clients && profileDirectory) {
      if (!ctx.source) mountFind(ctx);
      chooseClient(boot,applySetup,error.message);
    }
    else if (boot?.clients) modal('无法打开本地配置',`<p>${esc(error.message)}</p><p>如果程序刚更新，请重启 lau-web 服务。请确认配置目录可读写。</p>`);
    else problem(error);
  }
}

matchMedia('(prefers-color-scheme:light)').addEventListener('change',()=>{ if (settings.theme==='auto') save(); });
init();
