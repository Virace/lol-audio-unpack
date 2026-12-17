import { $, api, esc, modal } from './common.js';

const nameOf = s => s.skin === 0 ? '原皮肤' : s.name;
const parentOf = s => s.parent == null ? null : s.parent % 1000;

const independent = (info,id) => info.independent?.[id];
const sharedOnly = (info,id) => id!==0 && independent(info,id)?.length===0;

function badges(info,id) {
  if (!id) return '';
  const types=independent(info,id);
  if (!types) return '<span class="badge b-CTRL">未核实</span>';
  if (!types.length) return '<span class="badge b-CTRL">无独立音频</span>';
  const names={VO:'独立语音',SFX:'独立音效',MUS:'独立音乐'};
  return types.map(k=>`<span class="badge b-${names[k]?k:'ok'}">${names[k] || '独立音频'}</span>`).join('');
}

// 保留主皮和炫彩的层级。即使筛掉了炫彩，也能用其名字定位有独立声音的主皮。
function tree(skins, info, query, collapse, expanded, only) {
  const {shared={}} = info;
  const children = new Map();
  const roots = [];
  for (const s of skins.values()) {
    const parent = parentOf(s);
    if (parent && skins.has(parent)) {
      if (!children.has(parent)) children.set(parent, []);
      children.get(parent).push(s);
    } else roots.push(s);
  }
  for (const s of roots) {
    if (shared[s.skin]===0 && !children.has(s.skin)) {
      if (!children.has(0)) children.set(0,[]);
      children.get(0).push(s);
    }
  }
  const matches = s => !query || (s.skin+' '+s.name+' '+nameOf(s)).toLowerCase().includes(query);
  const rows = [];
  function append(s, depth) {
    const id = s.skin;
    const kids = children.get(id) || [];
    const own = matches(s);
    const hits = kids.filter(matches);
    if (!own && !hits.length) return;
    const candidates = own ? kids : hits;
    const folded = candidates.filter(k=>shared[k.skin]!=null);
    const open = !only && (expanded.get(id) ?? !collapse);
    const via = !own && !open ? folded.map(k=>k.name.replace(s.name,'').trim() || k.name) : [];
    const show = !only || (independent(info,id)?.length && (own || via.length));
    if (show) rows.push({s, depth, note:via.length?'匹配 '+via.join('、'):'', count:only?0:folded.length, open});
    for (const k of candidates) if (open || shared[k.skin]==null) append(k,depth+(show?1:0));
  }
  for (const s of roots) if (shared[s.skin]!==0 || children.has(s.skin)) append(s,0);
  return rows;
}

export async function chooseSkin(model, apply, batch=false) {
  const picks = new Set(model.numbers);
  const skins = new Map(model.skins.map(s=>[s.skin,s]));
  const dialog = modal('选择皮肤及炫彩',
    `<input class="input" type="search" placeholder="皮肤名或序号" id="skin-search">
     <div class="line wrap">
       <label class="line"><input id="independent-only" type="checkbox" disabled>仅显示有独立音频的皮肤</label>
       <label class="line" hidden id="shared-option"><input id="collapse-skins" type="checkbox" checked>收起重复款式</label>
     </div>
     <div class="line space"><span class="muted" id="skin-count">正在查找独立音频…</span>
       <div class="line">
       <button class="btn btn-sec btn-sm" id="skin-all" disabled>全选当前</button>
       <button class="btn btn-ghost btn-sm" id="skin-none">清空</button></div>
     </div><div id="skin-list"></div>`,
    `<small>${batch?'勾选需要导出的款式':'点名称查看声音，勾选多款合并浏览'}</small>
     <button class="btn btn-primary" id="skin-apply" disabled>应用选择</button>`);
  const filter = $('skin-search');
  const list = $('skin-list');
  filter.focus();
  const valid = () => dialog.open && list.isConnected && !model.signal.aborted;
  function choose(numbers) {
    if (!valid()) return;
    dialog.close();
    apply(numbers);
  }
  if (!model.sharing) {
    try {
      model.sharing = await api('skin-sharing', model.scope, model.signal);
    } catch {
      if (!valid()) return;
      dialog.querySelector('footer small').textContent = '独立音频未核实，已列出所有款式';
    }
  }
  if (!valid()) return;
  const info = model.sharing || {};
  const collapse = $('collapse-skins');
  const only = $('independent-only');
  only.disabled = !info.independent;
  for (const id of picks) if (sharedOnly(info,id)) picks.delete(id);
  const expanded = new Map();
  $('shared-option').hidden = !Object.keys(info.shared || {}).length;
  if (picks.size < skins.size) for (const id of picks) {
    const parent = info.shared?.[id];
    if (parent!=null) expanded.set(parent,true);
  }
  let visible, total;
  const update = () => {
    const hidden = [...picks].filter(id => !visible.has(id)).length;
    $('skin-count').textContent = `显示 ${total} / ${skins.size} 款 · 已选 ${picks.size}` +
      (hidden ? `（含未显示的 ${hidden} 款）` : '');
    $('skin-apply').disabled = !picks.size;
    $('skin-all').disabled = !visible.size;
    $('skin-all').textContent = visible.size && [...visible].every(n=>picks.has(n)) ? '取消当前' : '全选当前';
  };
  const refresh = () => {
    const rows = tree(skins,info,filter.value.trim().toLowerCase(),collapse.checked,expanded,only.checked);
    total=rows.length;
    visible = new Set(rows.map(({s}) => s.skin).filter(id=>!sharedOnly(info,id)));
    list.innerHTML = rows.map(({s,depth,note,count,open}) => `<div class="line skin-row ${depth?'skin-child':''}">
      ${visible.has(s.skin)?`<input type="checkbox" aria-label="勾选皮肤 ${s.skin}" value="${s.skin}" ${picks.has(s.skin)?'checked':''}>`:'<span class="skin-space"></span>'}
      <button class="skin-opt ${model.numbers.includes(s.skin)?'active':''} ${visible.has(s.skin)?'':'skin-shared'}"
          ${!visible.has(s.skin)?(batch?'disabled':'title="查看共享声音"'):''} data-skin="${s.skin}">
        <span class="mono">${s.skin}</span>
        <span class="skin-name">${esc(nameOf(s))}${note?`<small>${esc(note)}</small>`:''}</span>
        <span class="skin-labels">${badges(info,s.skin)}</span></button>
      ${count?`<button class="btn btn-ghost btn-xs skin-fold" data-fold="${s.skin}" aria-expanded="${open}">${open?'收起':'展开'} ${count} 款${s.skin?'炫彩':''} ${open?'▴':'▾'}</button>`:''}</div>`
    ).join('') || '无匹配皮肤';
    update();
  };
  filter.oninput = () => { expanded.clear(); refresh(); list.scrollTop = 0; };
  collapse.onchange = () => { expanded.clear(); refresh(); };
  only.onchange=()=>{
    $('shared-option').hidden=only.checked || !Object.keys(info.shared || {}).length;
    if (only.checked) for (const id of picks) if (!independent(info,id)?.length) picks.delete(id);
    expanded.clear();
    refresh();
    list.scrollTop=0;
  };
  list.onchange = ({target}) => {
    if (target.checked) picks.add(+target.value);
    else picks.delete(+target.value);
    update();
  };
  list.onclick = e => {
    const b = e.target.closest('[data-skin]');
    if (b) choose([+b.dataset.skin]);
    const f = e.target.closest('[data-fold]');
    if (f) {
      expanded.set(+f.dataset.fold, f.getAttribute('aria-expanded')!=='true');
      refresh();
      list.querySelector(`[data-fold="${f.dataset.fold}"]`)?.focus({preventScroll:true});
    }
  };
  $('skin-all').onclick = () => {
    const remove = [...visible].every(n=>picks.has(n));
    for (const id of visible) if (remove) picks.delete(id); else picks.add(id);
    refresh();
  };
  $('skin-none').onclick = () => { picks.clear(); refresh(); };
  $('skin-apply').onclick = () => choose([...picks].sort((a,b)=>a-b));
  refresh();
}
