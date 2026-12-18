import { appearance } from './Studio.tsx';
import { $, api, clearLibraryPortraits, esc, field, modal, observePortraits, problem, setPortraitSource, toast } from './common.js';
import { chooseClient, migrationView, outputField, watchOutput } from './setup.js';
import { setupDevices } from './devices.js';
import { taskController } from './task-controller.js';
import { canSaveOne, copyWarning, organizedOptions } from './task-view.js';
import { mountBatch, leaveBatch, showHistory } from './batch.js';
import { mountFind, showFavorites, gameEntry, resumeGame } from './find.js';
import { playSourceDial } from './source-dial.js';
import { settings, loadSettings, persist, versionLabel } from './preferences.js';
import { setFavorites, archiveFavorites, refreshLibrary, prepareLibrary, libraryEntry } from './favorites.js';
import { revealChange, selectChoice, updateSegments } from './interaction.js';
import './controls.js';

const ctx = {source:null, task:null, settings, api, toast, modal, pick, openFolder, quickWav,
  save, history:()=>{ if (mode!=='batch') switchMode('batch'); showHistory(); },
  showLibrary:()=>enterLibrary(), refresh:preferences, deliver};
let boot, profileDirectory, mode='welcome', searchMode='find';
const tasks=taskController(ctx,()=>mode==='batch');

function save() {
  appearance(settings,save);
  return persist();
}

async function pick(kind) {
  try { return await api('pick', {kind}); }
  catch (error) { problem(error); return ''; }
}

async function openFolder(path, file) {
  try { await api('folder', {path,file}); } catch (error) { problem(error); }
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

function switchMode(next, manual=false) {
  const previous=mode;
  mode=next;
  if (previous==='batch' && next!=='batch') leaveBatch();
  const batch=next==='batch';
  const local=next==='favorites';
  $('source').hidden=local;
  $('library-filters').hidden=!local;
  $('sources').hidden=batch;
  $('welcome').hidden=true;
  $('find').hidden=batch;
  $('batch').hidden=!batch;
  selectChoice($('find-tab').parentElement, $(batch?'batch-tab':'find-tab'));
  if (batch) {
    refreshLibrary();
    mountBatch($('batch'),ctx);
  } else {
    searchMode=next;
    selectChoice($('sources'),$(local?'library-source':'game-source'));
    const loaded=showFavorites(local);
    if (local) {
      Promise.resolve(loaded).then(ok=>{
        if (!ok || mode!==next) return;
        if (manual) playSourceDial('library');
        persist({last_source:'library'}).catch(()=>{});
      });
    } else {
      window.dispatchEvent(new Event('resume-find'));
      persist({last_source:'game'}).catch(()=>{});
    }
  }
  if (previous!==next && (previous==='batch' || batch)) revealChange(batch?$('batch'):$('find'));
  tasks.render();
  observePortraits();
}

function enterLibrary(manual=false) {
  if (mode==='favorites') return;
  const changed=searchMode!=='favorites';
  if (changed) prepareLibrary(manual && mode==='find' ? gameEntry() : null);
  switchMode('favorites',manual && changed);
}

function attach(source) {
  $('dialog').close();
  ctx.source=source;
  setPortraitSource(source);
  $('source-label').textContent=versionLabel(source.label);
  $('source').title=source.label + ' · ' + source.scope.client;
  archiveFavorites();
  if (mode==='batch') {
    switchMode('batch');
    return;
  }
  enterGame();
}

let mountedGame;
function enterGame() {
  const changed=mode==='favorites';
  const target=changed ? libraryEntry() : null;
  if (mountedGame!==ctx.source) {
    mountedGame=ctx.source;
    mountFind(ctx,target);
  } else if (changed) resumeGame(target);
  switchMode('find');
  if (changed) playSourceDial('game');
}

async function applySetup(path,locale,root) {
  const result=await api('setup',{action:root===undefined?'client':'onboard',path,locale,root});
  if (result.moving) { migrationView(); return; }
  const same=ctx.source?.scope.client===path && ctx.source?.locale===locale && result.source?.label===ctx.source?.label;
  Object.assign(settings,result.paths);
  $('dialog').close();
  if (!same) attach(result.source);
  else if (mode==='favorites') enterGame();
}

let pendingSource=0;
async function choose() {
  const token=++pendingSource;
  try {
    const info=await api('init');
    if (token!==pendingSource) return;
    boot=info;
    if (boot.moving) return migrationView();
    if (!boot.onboarding && boot.outputError) return preferences('delivery');
    chooseClient(boot,applySetup);
  } catch(error) { if (token===pendingSource) problem(error); }
}

async function connectGame() {
  if (mode==='find' || $('game-source').disabled) return;
  if (ctx.source) return enterGame();
  if (!boot.gamePath || !boot.locale) return choose();
  const token=++pendingSource;
  $('game-source').disabled=true;
  try {
    const source=await api('open',{path:boot.gamePath,locale:boot.locale});
    if (token===pendingSource) attach(source);
  } catch(error) {
    if (token!==pendingSource) return;
    toast('原客户端不可用，请重新选择。'+error.message);
    await choose();
  } finally { $('game-source').disabled=false; }
}

function openLibrary() {
  const dialog=modal('打开已有媒体库',
    field('媒体库或存储目录','existing-library','','选择含 library.json 的目录，或它的存储目录')+
    '<p>以后将使用这里的媒体库和对应的默认导出目录。原目录中的文件会留在原处。收藏和设置仍由本机保存。</p>',
    '<button class="btn btn-sec" id="cancel-library">取消</button><button class="btn btn-primary" id="use-library">打开媒体库</button>');
  $('cancel-library').onclick=()=>dialog.close();
  const button=$('use-library');
  button.onclick=async()=>{
    if (ctx.blocked()) return problem(new Error('请等当前任务结束后再打开其他媒体库'));
    button.disabled=true;
    try {
      await api('setup',{action:'library',root:$('existing-library').value});
      // 跨库切换后旧的播放凭据和选择都应作废。仅本次刷新强制进入媒体库。
      history.replaceState({openLibrary:true},'');
      location.reload();
    } catch(error) { button.disabled=false; problem(error); }
  };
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
      <small>仅限同一卷。原地修改会同时改动库内原件，WAV 始终独立保存。</small>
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
  let logs;
  try { [boot,logs]=await Promise.all([api('init',{discover:false}),api('diagnostics')]); }
  catch(error) { return problem(error); }
  if (boot.moving) return migrationView();
  const pages = [['general','工作台'],['player','播放器'],['delivery','存储与导出']];
  const option = (id, label, checked) => `<label class="pref-option">
    <span>${label}</span><input type="checkbox" role="switch" id="${id}" ${checked?'checked':''}></label>`;
  const segment = (id, label) => `<div class="pref-choice"><span>${label}</span>
    <div class="seg" id="${id}" role="group" aria-label="${label}"></div></div>`;
  const dialog = modal('工作台设置', `<div class="preferences">
    <nav aria-label="设置分类">${pages.map(([id,name])=>`<button data-page="${id}" aria-controls="pref-${id}">${name}</button>`).join('')}</nav>
    <section id="pref-general">
      ${segment('theme','外观')}
      ${segment('startup-source','启动时加载')}
      ${option('adaptive-color','跟随英雄和地图配色',settings.adaptive_color)}
      ${option('show-recent','显示最近访问的 4 个对象',settings.recent)}
      ${option('hide-default','默认隐藏与原皮共用的声音',settings.hide_base)}
      ${option('ignore-revision','忽略游戏版本修订号',settings.ignore_revision)}
      ${option('open-browser','下次启动时自动打开浏览器',settings.open_browser)}
      <div class="log-options">
        ${segment('log-level','日志等级')}
        <div class="line space"><small class="pref-note" id="log-note"></small>
          <button id="open-logs" class="btn btn-sec btn-xs">打开日志目录</button></div>
        ${logs.issue ? `<div class="error">${esc(logs.issue)}</div>` : ''}
      </div>
    </section>
    <section id="pref-player" hidden>
      <div class="field"><label for="playback-device">试听输出设备</label>
        <div class="line"><select class="input" id="playback-device"></select></div>
        <small id="device-note">切换后立即生效。</small></div>
      ${option('enable-region','显示 A/B 区间循环',settings.region)}
    </section>
    <section id="pref-delivery" hidden>${outputField(boot)}
      <button class="btn btn-sec btn-xs" id="switch-library">打开已有媒体库…</button>
      <div>${segment('auto-save','自动保存到媒体库')}<small class="pref-note" id="auto-note"></small></div>
      ${deliveryFields(settings.format)}
      ${option('open-after-export','导出完成后打开所在文件夹',settings.open_after_export)}
      <div class="config-location">配置与收藏<small class="mono">${esc(profileDirectory)}</small></div>
    </section>
    </div>`,
    '<button class="btn btn-sec" id="cancel-settings">取消</button><button class="btn btn-primary" id="save">保存设置</button>');
  function choice(id, labels, current, change) {
    const group = $(id);
    const select = value => {
      group.dataset.value=value;
      updateSegments(group,Object.entries(labels),value,'value');
      change(value);
    };
    group.onclick = e => {
      const button = e.target.closest('button');
      if (button) select(button.dataset.value);
    };
    select(current);
  }
  choice('theme',{light:'清爽',dark:'海克斯',auto:'跟随系统'},settings.theme,value=>{
    $('adaptive-color').closest('label').hidden = value==='dark';
  });
  choice('startup-source',{game:'游戏目录',library:'媒体库',last:'上次使用'},settings.startup_source,()=>{});
  $('switch-library').onclick=openLibrary;
  const logNotes={error:'仅记录失败和异常',warning:'包含任务冲突和部分完成',info:'记录任务起止和重要操作',debug:'额外记录请求耗时和处理阶段'};
  choice('log-level',{error:'错误',warning:'警告',info:'信息',debug:'调试'},logs.level,value=>{
    $('log-note').textContent=logNotes[value];
  });
  const autoSave = settings.save_visible ? (settings.save_preview?'both':'browse') : (settings.save_preview?'listen':'off');
  choice('auto-save',{off:'关闭',listen:'试听',browse:'浏览',both:'试听＋浏览'},autoSave,value=>{
    $('auto-note').textContent = ['browse','both'].includes(value) ? '滚动列表也会保存原件，可能占用较多空间。' : '';
  });
  $('open-logs').onclick=async()=>{
    try { const info=await api('diagnostics',{prepare:true}); await openFolder(info.folder); }
    catch(error) {problem(error);}
  };
  ctx.syncExport();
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
    const changes={...exportOptions(),hide_base:$('hide-default').checked,theme:$('theme').dataset.value,recent:$('show-recent').checked};
    changes.adaptive_color=$('adaptive-color').checked;
    changes.ignore_revision=$('ignore-revision').checked;
    changes.startup_source=$('startup-source').dataset.value;
    changes.open_browser=$('open-browser').checked;
    changes.region=$('enable-region').checked;
    changes.open_after_export=$('open-after-export').checked;
    const automatic=$('auto-save').dataset.value;
    changes.save_preview=['listen','both'].includes(automatic);
    changes.save_visible=['browse','both'].includes(automatic);
    const root=$('output').value.trim();
    const level=$('log-level').dataset.value;
    if (ctx.blocked() && root!==boot.custom) return problem(new Error('请等当前任务结束后再更改存储位置'));
    button.disabled=true;
    try {
      if (logs.level!==level) await api('diagnostics',{level});
      Object.assign(settings,changes);
      await save();
      if (root!==boot.custom || boot.outputError) {
        const result=await api('setup',{action:'output',root});
        if (result.moving) return migrationView();
        if (settings.library!==result.paths.library) clearLibraryPortraits();
        Object.assign(settings,result.paths);
      }
      if (ctx.source) $('source-label').textContent=versionLabel(ctx.source.label);
      window.dispatchEvent(new Event('preferences'));
      if (!button.isConnected) return;
      dialog.close();
      if (mode==='welcome') return init();
      if (mode==='batch') switchMode(mode);
      if (mode==='favorites') refreshLibrary();
    } catch(error) { sync(); problem(error); }
  };
}

const exportItems = tracks => tracks.map(({scope,stamp,id,source,preferred})=>({scope,stamp,id,source,preferred}));

function selectionPayload(items,output,options) {
  return {kind:'selection',action:'export',label:'导出 '+formats[options.format]+' · '+items.length+' 条',items,output,...options};
}

async function quickWav(tracks) {
  if (!tracks.length) return;
  const options={format:'wav',sample_format:settings.sample_format,...organizedOptions(true,false,settings)};
  try { await ctx.start(selectionPayload(exportItems(tracks),settings.output,options)); }
  catch (error) { problem(error); }
}

function deliver(tracks, format, picked=false, favorites=false) {
  if (!ctx.allowed(tracks.length)) return toast('请等待当前任务结束。批量期间可右键单独另存一条声音。');
  const single = tracks.length===1;
  const alongside = canSaveOne(ctx.task) ? ctx.task.id : null;
  const label = alongside ? '单条另存为' : favorites ? '从媒体库导出 '+tracks.length+' 条' : picked ? '导出所选 '+tracks.length+' 条' : '导出当前音频';
  const items = exportItems(tracks);
  const dialog = modal(label, `
    <div class="line wrap" ${alongside?'hidden':''}><label><input name="destination-type" type="radio" ${alongside?'':'checked'} id="default-output"> 默认导出目录</label>
      <label><input name="destination-type" type="radio" ${alongside?'checked':''} id="other-output"> 另存到其他目录</label></div>
    <div id="other-path" ${alongside?'':'hidden'}>
      ${alongside?'<p>批量任务继续运行。请选择与批量输出、媒体库互不包含的目录。</p>':''}
      ${field('仅本次使用','destination','','请选择或输入完整目录')}
      <div class="line wrap save-choices">
        <label><input type="checkbox" id="keep-folders">保留目录结构</label>
        <label><input type="checkbox" id="add-version">加入游戏版本号</label>
      </div>
    </div>
    ${single?`<label class="field" for="filename">文件名（可选）<input class="input" id="filename" placeholder="可写一句台词或备注"></label>`:''}
    <small id="export-path" class="mono"></small>
    <small id="export-rule"></small>
    ${tracks.some(t=>!t.scope.library) ? `<small class="export-library">原件同时保留在本地媒体库<span class="mono">${esc(settings.library)}</span></small>` : ''}
    <details><summary id="advanced">高级设置</summary>${deliveryFields(format,true)}<small>格式设置会记住，另存目录和路径选项仅本次使用。</small></details>`,
    '<button class="btn btn-sec" id="back">取消</button><button class="btn btn-primary" id="send">导出</button>');
  const button=$('send'), path=$('export-path');
  const other=()=>$('other-output').checked;
  const destination=()=>other() ? $('destination').value.trim() : settings.output;
  let files,serial=0,submitting=false;
  function optionsForSave() {
    const preferences=exportOptions();
    const layout=organizedOptions(!other() || $('keep-folders').checked,other() && $('add-version').checked,preferences);
    const options={...deliveryOptions(preferences),...layout,save_as:other()};
    if (alongside) Object.assign(options,{hardlink:false,group_event:false});
    return options;
  }
  function display() {
    if (!path.isConnected) return;
    const root=destination();
    const allowed=alongside ? canSaveOne(ctx.task) && ctx.task.id===alongside : !ctx.blocked();
    button.disabled=submitting || !allowed || !root || (single && !files?.length);
    button.title=allowed || submitting ? '' : '任务已变化，请关闭后重新打开导出';
    if (!root) { path.textContent='';return; }
    if (!single) {
      const opts=optionsForSave();
      path.textContent=root+(opts.organized?'　按语言、对象和皮肤整理':'　直接保存文件')+(opts.include_version?'，带版本目录':'');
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
  ctx.syncDialog=display;
  dialog.addEventListener('close',()=>{if(ctx.syncDialog===display)ctx.syncDialog=null;},{once:true});
  async function preview() {
    const options=optionsForSave();
    const request=++serial;
    $('other-path').hidden=!other();
    $('group_type').disabled=!options.organized;
    $('group_event').disabled=!options.organized || !!alongside;
    $('group_type').closest('.line').hidden=!options.organized;
    if (alongside) {
      $('group_event').closest('label').hidden=true;
      $('link-option').hidden=true;
    }
    $('advanced').textContent='高级设置 · '+formats[options.format]+(options.hardlink?' · 硬链接':'');
    $('export-rule').innerHTML=copyWarning(options) + (single || options.group_event ? '' : '相同成品只写一份，完成后可查看合并数量和对应文件。');
    $('export-rule').hidden=!$('export-rule').textContent;
    if (!single) return display();
    files=null;
    path.textContent='正在确认文件名…';
    display();
    try {
      const result=await api('export-preview',{item:items[0],...options});
      if (!path.isConnected || request!==serial) return;
      files=result;
      $('problem').hidden=true;
      display();
    } catch(error) { if (path.isConnected && request===serial) {path.textContent='';problem(error);} }
  }
  for (const id of ['other-output','default-output','keep-folders','add-version']) $(id).onchange=preview;
  $('destination').oninput=display;
  if (single) $('filename').oninput=display;
  bindFormat(preview);
  $('sampling').onchange=null;
  preview();
  $('back').onclick = () => dialog.close();
  button.onclick = async () => {
    if (button.disabled) return;
    const preferences = exportOptions();
    const options = {...optionsForSave(),filename:$('filename')?.value.trim()};
    const payload=selectionPayload(items,destination(),options);
    submitting = button.disabled = true;
    try {
      if (alongside) await ctx.independent(payload,alongside);
      else await ctx.start(payload);
      persist(preferences);
      if (button.isConnected) dialog.close();
    } catch (err) { problem(err); }
    finally { submitting=false; display(); }
  };
}

$('choose').onclick = $('source').onclick = choose;
$('open-library').onclick=openLibrary;
$('guide').onclick = () => modal('音频检索与导出',`
  <div><b>音频检索</b><p>滚动英雄名单或靠近名单右缘，点浮出的首字母跳转。悬停大类或点击旁边的箭头展开筛选，例如“互动 → 对话”。选中原皮时，“大厅”分组列出英雄的选用语音、禁用语音和选人音效。选“音乐”也能听到未关联事件的音乐。使用列表右侧的目录跳转。也能直接搜“初遇 亚索”“对话 基兰”“大招”或原始事件名。关联对象有多个时选任意一个即可。没识别的可在“其他”里找。用 id:238018645 可搜指定音频。</p></div>
  <div><b>试听与收藏</b><p>点“仅看已选”查看跨英雄、皮肤和地图的完整清单，返回后保留原来的查找条件。拖动分栏后可点“恢复布局”。点声音试听，用 ↑ ↓ 切换，空格暂停或继续。播放器可切换播放顺序，在设置中可开启 A/B 区间循环。点爱心保存原件并加入“我的收藏”。取消收藏仍保留原件。</p></div>
  <div><b>切换来源</b><p>右上角选“游戏目录”读取客户端，选“媒体库”查看本地已保存的声音。切换时保留可用的对象并清空搜索。可在“设置 → 工作台”选择启动来源。本地使用无需安装游戏。</p></div>
  <div><b>本地媒体库</b><p>左栏首项是“我的收藏”。选择“全部已保存”跨对象搜索，按版本和语言筛选。“选择全部结果”可一次勾选多页。相同原件只存一份。默认浏览、试听不入库，可在“设置 → 存储与导出”选择自动保存范围。</p></div>
  <div><b>普通与经典</b><p>同一款皮肤只列一次。点“展开模式”查看两种模式的不同声音，也可以切换模式或输入完整皮肤 ID 单独选择。版本中有经典模式时，批量勾选整位英雄会一并选上。只想取当前列表时，用“全选结果”。批量页可以直接选择对象与皮肤，选中普通和经典时按一位英雄计算进度。</p></div>
  <div><b>批量处理</b><p>选“音乐”后，中栏自动列出有音乐的英雄和皮肤，以及地图和公共资源。切换音频内容会保留原来的勾选。批量入库和音频导出默认包含相应的选人音频，可勾选“仅取独有音频”。相同成品默认只导出一份。任务运行时可继续试听和选声音，右键可单条另存到独立目录。点击取消后需要确认。事件检查只读。</p></div>
  <div><b>导出</b><p>右下角默认导出当前声音，有勾选时只导出清单内的声音。右键已勾选的声音可快速导出整份清单为 WAV。“导出此条…”只导出当前行。游戏目录和媒体库各自保留勾选。默认按音频类型分目录。可在“设置 → 存储与导出”开启导出后打开所在文件夹。另存只更改本次文件的去向，从游戏导出的原件仍保留在媒体库。到“批量处理 → 任务记录”查看当时的选择、结果或重新执行。</p></div>
  <div><b>节省空间</b><p>高级设置里的硬链接只适用于同一卷上的原始音频。两个文件名共用一份数据，删除导出文件不影响原件，原地修改会同时改动原件。用于剪辑时建议保持关闭。</p></div>`);
$('settings').onclick=()=>preferences();
$('game-source').onclick=connectGame;
$('library-source').onclick=()=>{
  ++pendingSource;
  enterLibrary(true);
};
$('find-tab').onclick=()=>{
  if (mode!=='batch') return;
  ++pendingSource;
  if (searchMode==='favorites' || !ctx.source) enterLibrary();
  else enterGame();
};
$('batch-tab').onclick=()=>{
  if (mode==='batch' || mode==='welcome') return;
  ++pendingSource;
  switchMode('batch');
};
$('reconnect').onclick=()=>mode==='welcome' ? init() : tasks.poll();

async function init() {
  try {
    boot=await api('init',{discover:false});
    if (boot.moving) return migrationView();
    const profile=await api('profile');
    profileDirectory=profile.directory;
    loadSettings(profile.settings);
    setFavorites(profile.favorites);
    save();
    window.dispatchEvent(new Event('profile-loaded'));
    Object.assign(settings,boot.paths);
    tasks.showTask(boot.task,false);
    const opened=history.state?.openLibrary;
    if (opened) history.replaceState(null,'');
    const preferred=settings.startup_source==='last' ? settings.last_source : settings.startup_source;
    if (boot.outputError) {
      $('welcome').hidden=false;
      $('welcome').querySelector('p').textContent=boot.outputError;
      if (!boot.onboarding) return preferences('delivery');
      return;
    }
    if (!opened && boot.explicitGame && (!boot.locale || boot.onboarding)) {
      $('welcome').hidden=false;
      return choose();
    }
    if (!opened && (boot.explicitGame || preferred==='game') && boot.gamePath && boot.locale) {
      try {
        const source=await api('open',{path:boot.gamePath,locale:boot.locale});
        return attach(source);
      } catch(error) {
        toast('客户端打开失败，仍可使用媒体库。'+error.message);
      }
    }
    mountFind(ctx);
    if (opened || preferred==='library' || boot.stored || profile.favorites.length) return enterLibrary();
    $('welcome').hidden=false;
  } catch(error) {
    $('welcome').hidden=false;
    problem(error);
  } finally {
    delete document.documentElement.dataset.startup;
  }
}

matchMedia('(prefers-color-scheme:light)').addEventListener('change',()=>{ if (settings.theme==='auto') save(); });
init();
