import { $, api, copyNumber, esc, field, modal, problem, toast } from './common.js';
import { versionLabel } from './preferences.js';
import { stop } from './player.js';

const languages = {zh_CN:'简体中文',zh_TW:'繁体中文',en_US:'英语',ja_JP:'日语',ko_KR:'韩语'};
const lang = code => languages[code] ? languages[code]+' · '+code : code;
const clean = path => path.trim().replace(/^"|"$/g,'');
const same = (a,b) => a.replace(/[\\/]+$/,'').toLowerCase()===b.replace(/[\\/]+$/,'').toLowerCase();

export function outputField(boot) {
  return '<div class="storage-paths">'+field('存储位置','output',boot.custom,boot.default)+
    '<small id="output-note"></small><dl><dt>本地媒体库</dt><dd id="library-path"></dd>'+
    '<dt>默认导出目录</dt><dd id="exports-path"></dd></dl></div>';
}

export function watchOutput(boot,button,ready=()=>true) {
  const input = $('output');
  const title=button.textContent;
  const sync = () => {
    const value=clean(input.value);
    const invalid=!value && /^c:/i.test(boot.default);
    const changed=!same(value || boot.default,boot.paths.root);
    const root=(value || boot.default).replace(/[\\/]+$/,'');
    $('library-path').textContent = invalid ? '待选择' : changed ? root+'\\library' : boot.paths.library;
    $('exports-path').textContent = invalid ? '待选择' : changed ? root+'\\exports' : boot.paths.output;
    $('output-note').textContent = invalid ? '程序在 C 盘，请手动选择存储位置。' :
      boot.outputError && same(value,boot.custom) ? boot.outputError :
      changed && boot.stored ? '保存时会自动迁移已保存的原件，期间暂停使用。已导出的文件留在原目录。' :
      boot.onboarding ? '收藏和导出会保留原件，游戏更新后仍可使用。' : '';
    button.textContent=changed && boot.stored && !invalid ? '保存并迁移' : title;
    button.disabled=invalid || !ready();
  };
  input.oninput=sync;
  sync();
  return sync;
}

export function chooseClient(boot,apply,message='') {
  if (typeof boot.onboarding!=='boolean') {
    modal('请重启本机服务','<p>当前页面和服务版本不一致。请重启 lau-web 后刷新页面。</p>');
    return;
  }
  const onboarding=boot.onboarding;
  const clients=[...boot.clients];
  const usable=clients.filter(c=>c.locales.length);
  const preferred=usable.find(c=>c.path===boot.client?.path);
  let active=preferred || (usable.length===1 ? usable[0] : null);
  let locale=preferred?.locales.includes(boot.locale)?boot.locale:'';
  if (active?.locales.length===1) locale=active.locales[0];
  let serial=0, loading=false;
  const dialog=modal(onboarding?'连接游戏目录':'选择客户端与音频语言',
    `<div class="line space"><b>游戏客户端</b><button class="btn btn-ghost btn-sm" id="manual" ${usable.length?'':'hidden'}>选择其他目录…</button></div>
     <div id="clients"></div>
     <div id="manual-path" ${usable.length?'hidden':''}>${field('游戏客户端目录','path','','选择或粘贴包含 Game 的客户端目录')}</div>
     <small id="client-note" role="status"></small>
     ${onboarding ? outputField(boot) : ''}`,
    `<button id="cancel-client" class="btn btn-sec">取消</button>
     <button id="load" class="btn btn-primary">${onboarding?'进入工作台':'应用切换'}</button>`);
  const area=$('clients'), button=$('load');
  const ready=()=>!!active && !!locale && !loading;
  const sync=onboarding ? watchOutput(boot,button,ready) : ()=>{ button.disabled=!ready(); };
  const valid=()=>dialog.open && area.isConnected;
  $('cancel-client').onclick=()=>dialog.close();
  function render() {
    area.innerHTML=clients.map((c,i)=>`<div class="client-option ${active===c?'current':''}">
      <button class="client-path" data-client="${i}"><b>${esc(c.edition)} · ${esc(versionLabel(c.version))}</b>
        <small class="mono">${esc(c.path)}</small></button>
      <div class="line wrap"><span class="muted">音频语言</span>
        ${c.locales.map(code=>`<button type="button" class="fchip ${c===active && code===locale?'active':''}"
          aria-pressed="${c===active && code===locale}" data-client="${i}" data-locale="${esc(code)}">${esc(lang(code))}</button>`).join('') || '<small>未找到音频语言包</small>'}
      </div></div>`).join('');
    $('client-note').textContent = !active ?
      (clients.some(c=>c.locales.length) ? '请选择一个客户端。' : '未检测到可用客户端，请选择游戏目录。') :
      !active.locales.length ? '请选择已安装音频语言包的客户端。' :
      !locale ? '请从已安装的语言中选择一种试听语言。' : '';
    sync();
  }
  function select(client,code) {
    active=client;
    locale=code || (client.locales.length===1 ? client.locales[0] : '');
    $('problem').hidden=true;
    render();
  }
  area.onclick=e=>{
    const b=e.target.closest('[data-client]');
    if (!b) return;
    serial++;
    $('manual-path').hidden=true;
    $('manual').hidden=false;
    const next=clients[Number(b.dataset.client)];
    select(next,b.dataset.locale || (next===active ? locale : ''));
  };
  $('manual').onclick=()=>{ $('manual-path').hidden=false; $('path').focus(); };
  $('path').oninput=()=>{
    const value=clean($('path').value);
    const token=++serial;
    $('problem').hidden=true;
    active=null; locale=''; render();
    if (!value) return;
    $('client-note').textContent='正在检查客户端…';
    setTimeout(async()=>{
      if (!valid() || token!==serial) return;
      try {
        const client=await api('inspect-client',{path:value});
        if (!valid() || token!==serial) return;
        const index=clients.findIndex(c=>same(c.path,client.path));
        if (index<0) clients.push(client); else clients[index]=client;
        select(client);
      } catch(error) {
        if (!valid() || token!==serial) return;
        $('client-note').textContent='';
        problem(error);
      }
    },250);
  };
  button.onclick=async()=>{
    if (button.disabled) return;
    loading=true; sync();
    try {
      if (onboarding) await apply(active.path,locale,clean($('output').value));
      else await apply(active.path,locale);
    }
    catch(error) { if (valid()) { loading=false; sync(); problem(error); } }
  };
  render();
  if (message) problem(new Error(message));
}

export async function migrationView() {
  stop();
  const dialog=modal('迁移已保存的声音',`<p id="move-message">正在检查文件…</p>
    <progress id="move-progress"></progress><div id="move-count" class="muted"></div>
    <p>完成后自动返回工作台。已经导出的文件仍在原处。</p>`);
  $('close').hidden=true;
  dialog.oncancel=e=>e.preventDefault();
  async function poll() {
    try {
      const state=await api('migration');
      if (state.status==='done') {
        dialog.oncancel=null;
        location.reload();
        return;
      }
      if (state.status==='failed' || state.status==='paused') {
        $('move-message').textContent='迁移已暂停';
        $('move-count').textContent=state.error || '上次迁移未完成，继续时会核对已移动的文件。';
        if (state.request_id) {
          $('move-count').append(' · 编号 ' + state.request_id);
          copyNumber($('move-count'),state.request_id);
        }
        $('move-progress').hidden=true;
        const retry=document.createElement('button');
        retry.className='btn btn-primary';
        retry.textContent=state.status==='paused'?'继续迁移':'重新选择目录';
        retry.onclick=async()=>{
          if (state.status==='failed') {
            dialog.oncancel=null;
            dialog.close();
            $('settings').click();
            return;
          }
          retry.disabled=true;
          try { await api('setup',{}); migrationView(); }
          catch(e) { retry.disabled=false; problem(e); }
        };
        $('move-count').after(retry);
        return;
      }
      $('move-message').textContent=state.message;
      const bar=$('move-progress');
      if (state.total) { bar.max=state.total; bar.value=state.done; }
      $('move-count').textContent=state.total?`${state.done} / ${state.total} 个文件`:`已检查 ${state.done} 个文件`;
    } catch(e) { toast(e.message); }
    setTimeout(poll,450);
  }
  await poll();
}
