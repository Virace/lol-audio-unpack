import { $, api, esc, field, modal, problem, toast } from './common.js';
import { stop } from './player.js';

const languages = {zh_CN:'简体中文',zh_TW:'繁体中文',en_US:'英语',ja_JP:'日语',ko_KR:'韩语'};
const lang = code => languages[code] ? languages[code]+' · '+code : code;
const clean = path => path.trim().replace(/^"|"$/g,'');
const same = (a,b) => a.replace(/[\\/]+$/,'').toLowerCase()===b.replace(/[\\/]+$/,'').toLowerCase();

export function outputField(boot) {
  return field('输出目录','output',boot.custom,boot.default) +
    '<small id="output-note"></small>';
}

export function watchOutput(boot,button,ready=()=>true) {
  const input = $('output');
  const title=button.textContent;
  const sync = () => {
    const value=clean(input.value);
    const invalid=!value && /^c:/i.test(boot.default);
    const changed=!same(value || boot.default,boot.paths.root);
    $('output-note').textContent = invalid ? '程序在 C 盘，请手动选择输出目录。' :
      changed && boot.stored ? '保存时会自动迁移已保存的原件，期间暂停使用。已导出的文件留在原目录。' :
      '留空使用程序旁的 output 文件夹。';
    button.textContent=changed && boot.stored && !invalid ? '保存并迁移' : title;
    button.disabled=invalid || !ready();
  };
  input.oninput=sync;
  sync();
  return sync;
}

export function chooseClient(boot,apply,message='') {
  const clients=[...boot.clients];
  let active=clients.find(c=>c.path===boot.client?.path) || (clients.length===1 ? clients[0] : null);
  let locale=active?.locales.includes(boot.locale)?boot.locale:'';
  if (active?.locales.length===1) locale=active.locales[0];
  let serial=0, loading=false;
  const dialog=modal(boot.configured?'客户端与输出目录':'开始使用',
    `<div class="line space"><b>游戏客户端</b><button class="btn btn-ghost btn-sm" id="manual">选择其他目录…</button></div>
     <div id="clients"></div>
     <div id="manual-path" ${clients.length?'hidden':''}>${field('游戏客户端目录','path','','选择或粘贴英雄联盟客户端目录')}</div>
     ${outputField(boot)}`,
    `<button id="load" class="btn btn-primary">${boot.configured?'保存':'进入工作台'}</button>`);
  const area=$('clients'), button=$('load');
  const sync=watchOutput(boot,button,()=>!!active && !!locale && !loading);
  const valid=()=>dialog.open && area.isConnected;
  function render() {
    area.innerHTML=clients.map((c,i)=>`<div class="client-option ${active===c?'current':''}">
      <button class="client-path" data-client="${i}"><b>${esc(c.edition)} · ${esc(c.version)}</b>
        <small class="mono">${esc(c.path)}</small></button>
      <div class="line wrap"><span class="muted">音频语言</span>
        ${c.locales.map(code=>`<button type="button" class="fchip ${c===active && code===locale?'active':''}"
          aria-pressed="${c===active && code===locale}" data-client="${i}" data-locale="${esc(code)}">${esc(lang(code))}</button>`).join('') || '<small>未找到音频语言包</small>'}
      </div></div>`).join('');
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
    const next=clients[Number(b.dataset.client)];
    select(next,b.dataset.locale || (next===active ? locale : ''));
  };
  $('manual').onclick=()=>{ $('manual-path').hidden=false; $('path').focus(); };
  $('path').oninput=()=>{
    const value=clean($('path').value);
    const token=++serial;
    active=null; locale=''; render();
    if (!value) return;
    setTimeout(async()=>{
      if (!valid() || token!==serial) return;
      try {
        const client=await api('inspect-client',{path:value});
        if (!valid() || token!==serial) return;
        const index=clients.findIndex(c=>same(c.path,client.path));
        if (index<0) clients.push(client); else clients[index]=client;
        select(client);
      } catch(error) { if (valid() && token===serial) problem(error); }
    },250);
  };
  button.onclick=async()=>{
    if (button.disabled) return;
    loading=true; sync();
    try { await apply(active.path,locale); }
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
