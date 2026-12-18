import { $, api, esc, modal, problem } from './common.js';

const nameOf = s => s.skin === 0 ? '原皮肤' : s.name;
const modeName = s => s.classic || s.special ? '经典模式' : '普通模式';

function badges(types) {
  if (!types) return '<span class="badge b-CTRL">未核实</span>';
  if (!types.length) return '<span class="badge b-CTRL">无独立音频</span>';
  const names = {VO:'独立语音', SFX:'独立音效', MUS:'独立音乐'};
  return types.map(k=>`<span class="badge b-${names[k]?k:'ok'}">${names[k] || '独立音频'}</span>`).join('');
}

// 按完整皮肤 ID 保存勾选。只合并已经核对关联且序号相同的两款，
// 关联到同一普通皮肤的其他经典炫彩仍挂在各自的主款下面。
function skinGroups({ordinary,classic,links=[]}) {
  const linked = new Map(links.map(link=>[link.skin,link]));
  const groups = [];
  const prime = new Map();
  for (const side of [ordinary,classic].filter(Boolean)) {
    for (const skin of side.skins) {
      const isClassic = side === classic;
      const link = isClassic ? linked.get(skin.skin) : null;
      const shared = side.sharing?.shared?.[skin.skin];
      const variant = {
        ...skin, id:skin.id ?? skin.skin, alias:side.alias, classic:isClassic, special:side.special,
        types:link && shared==null ? link.independent : side.sharing?.independent?.[skin.skin],
        shared,
        positions:link?.positions,
        unique:link?.unique_positions,
        sameSkin:link?.same_skin_positions,
      };
      const paired = link?.prime === skin.skin && prime.get(skin.skin);
      if (paired) {
        paired.variants[0].positions = link.prime_positions;
        paired.variants.push(variant);
        paired.link = link;
      } else {
        const group = {id:variant.id, variants:[variant]};
        groups.push(group);
        if (!isClassic) prime.set(skin.skin,group);
      }
    }
  }
  return groups;
}

function matchSkin(s,query) {
  if (!query) return true;
  if (/^#?\d+$/.test(query)) {
    const n = Number(query.replace('#',''));
    return s.skin === n || s.id === n;
  }
  return (s.name+' '+nameOf(s)).toLowerCase().includes(query);
}

function skinRows(groups,mode,query,only,collapse,expanded) {
  const nodes = [];
  const byId = new Map();
  for (const {id,variants,link} of groups) {
    let items = variants.filter(s=>!mode || s.alias===mode);
    // 全 ID 精确定位某一侧，序号或名称选择整款。
    if (/^#?\d{4,}$/.test(query)) items = items.filter(s=>matchSkin(s,query));
    if (!items.length) continue;
    // 仅声明不同仍在同一行选择，事件随原始目标分别保留。
    const split = items.length>1 && link.same!==true;
    const node = {id,items,split,link,kids:[],folded:!split && items.every(s=>s.shared!=null)};
    nodes.push(node);
    for (const s of items) byId.set(s.id,node);
  }
  const roots = [];
  const parents = new Set(nodes.map(node=>node.items[0].parent));
  for (const node of nodes) {
    const s = node.items[0];
    const parent = byId.get(s.parent);
    // 主款和原皮共享时仍要能找到它自己的炫彩。
    const foldIntoBase = node.folded && s.shared===0 && !parents.has(s.id);
    if (parent && (parent.items[0].skin!==0 || foldIntoBase)) parent.kids.push(node);
    else roots.push(node);
  }
  const rows = [];
  function append(node,child) {
    const {id,items,kids,split,link} = node;
    const matches = items.some(s=>matchSkin(s,query));
    const via = !matches && only ? kids.filter(k=>k.items.some(s=>matchSkin(s,query))) : [];
    // 独立音频以原皮为比较基准，原皮本身没有新增类型，也要能选。
    const show = (matches || via.length) && (!only || items.some(s=>s.skin===0 || s.types?.length));
    const folded = kids.filter(k=>k.folded);
    const open = expanded.get(id) ?? (!collapse || !!query);
    const count = !only && !query ? folded.length : 0;
    if (show) {
      const fold = split ? (count?'详情':'模式') :
        count ? count+' 款'+(items[0].skin?'炫彩':'') : '';
      const parent = byId.get(items[0].parent)?.items[0];
      const hint = via.length ? '匹配 '+via.map(k=>k.items[0].name).join('、') :
        !child && parent?.skin ? '主款 '+parent.name : '';
      rows.push({id,items,child,fold,open,split,link,hint});
      if (split && open) {
        for (const s of items) rows.push({items:[s],child:true,modeRow:true});
      }
    }
    for (const k of kids) {
      if (!show || open || !k.folded || query || only) append(k,show);
    }
  }
  for (const node of roots) append(node,false);
  return rows;
}

function rowMarkup({id,items,modeRow,child,fold,open,split,link,hint},index,initial,music) {
  const s = items[0];
  const title = modeRow ? modeName(s) : nameOf(s);
  const details = [];
  if (!modeRow && s.classic && !title.includes('经典')) details.push('经典模式');
  if ((modeRow || s.classic) && s.positions!=null) {
    details.push(s.positions+' 个位置');
    if (modeRow && s.sameSkin!=null) details.push(s.sameSkin+' 个与普通同款共用');
    else if (s.unique!=null && s.unique<s.positions) details.push((s.positions-s.unique)+' 个与普通版各款共用');
  }
  const note = hint || details.join(' · ');
  const labels = music ? '' : split ? `<span class="badge b-CTRL">${link.same===false?'模式差异':'待核实'}</span>` :
    s.shared!=null ? `<span class="badge b-CTRL">与${s.shared?'主款':'原皮'}共用</span>` :
    (s.skin || s.classic || s.special) ? badges(s.types) : '';
  const active = items.some(v=>initial.has(v.id));
  const info = items.map(v=>modeName(v)+' #'+v.id);
  if (items.length>1 && link.same && !link.events_same) {
    info.push(link.events_same===false?'声音相同，事件声明不同':'声音相同，事件声明待核实');
  }
  return `<div class="line skin-row ${child?'skin-child':''}">
    <input type="checkbox" aria-label="勾选皮肤 ${s.skin} ${esc(title)}" value="${index}">
    <button class="skin-opt ${active?'active':''} ${s.skin && s.types?.length===0?'skin-shared':''}"
      data-skin="${index}" title="${esc(info.join(' · '))}">
      <span class="mono">${s.skin}</span>
      <span class="skin-name">${esc(title)}${note?`<small>${esc(note)}</small>`:''}${items.length>1?'<small data-partial hidden></small>':''}</span>
      <span class="skin-labels">${labels}</span></button>
    ${fold?`<button class="btn btn-ghost btn-xs skin-fold" data-fold="${id}" aria-expanded="${open}">${open?'收起':'展开'} ${fold} ${open?'▴':'▾'}</button>`:''}</div>`;
}

export function chooseSkin(model,apply,batch=false) {
  const alias = model.scope.champion;
  return choose({
    selected:new Map([[alias,model.numbers]]), signal:model.signal, batch,
    apply:result=>apply(result.get(alias)),
    load:async () => {
      model.sharing ??= await api('skin-sharing',model.scope,model.signal).catch(()=>null);
      return {ordinary:{alias,skins:model.skins,sharing:model.sharing,special:model.entry?.special}};
    },
  });
}

export function chooseFamily({scope,classic,selected,signal},apply,batch=false) {
  return choose({
    selected, signal, batch, apply, classic,
    load:()=>api('skin-family',{...scope,classic},signal),
  });
}

// 只有命中的皮肤可以选择，不为音乐列表再次查询整套语音、音效和共享关系。
export function chooseMusic({ordinary,classic,selected,signal},apply) {
  return choose({selected,signal,apply,batch:true,music:true,load:()=>({ordinary,classic})});
}

async function choose({selected,signal,batch,apply,classic,load,music=false}) {
  const dialog = modal(music?'选择有音乐的皮肤':'选择皮肤',
    `<input class="input" type="search" placeholder="皮肤名、序号或完整 ID" id="skin-search">
     <div class="line wrap" ${music?'hidden':''}>
       ${classic?'<select id="skin-mode" class="input" aria-label="筛选模式" disabled></select>':''}
       <label class="line"><input id="independent-only" type="checkbox" disabled>仅显示原皮和有独立音频的皮肤</label>
       <label class="line" hidden id="shared-option"><input id="collapse-skins" type="checkbox" checked>收起重复款式</label>
     </div>
     <div class="line space"><span class="muted" id="skin-count">${classic?'正在核对两种模式的声音…':'正在查找独立音频…'}</span>
       <div class="line">
       <button class="btn btn-sec btn-sm" id="skin-all" disabled>全选当前</button>
       <button class="btn btn-ghost btn-sm" id="skin-none">清空</button></div>
     </div>
     <details id="hidden-skins" hidden><summary></summary><div class="line wrap"></div></details>
     <div id="skin-list"></div>`,
    `<small>${batch?'点名称只选该款，多选后应用':'点名称查看声音，勾选多款合并浏览'}</small>
     <button class="btn btn-primary" id="skin-apply" disabled>应用选择</button>`);
  const filter = $('skin-search');
  const list = $('skin-list');
  const hiddenSkins = $('hidden-skins');
  filter.focus();
  const valid = () => dialog.open && list.isConnected && !signal.aborted;
  let family;
  try { family = await load(); }
  catch(error) {
    if (valid()) {
      $('skin-count').textContent = '无法核对两种模式的皮肤';
      problem(error);
    }
    return;
  }
  if (!valid()) return;
  const groups = skinGroups(family);
  const variants = groups.flatMap(g=>g.variants);
  const initial = new Set(variants.filter(s=>{
    const ids = selected.get(s.alias);
    return ids===null || ids?.includes(s.skin);
  }).map(s=>s.id));
  const picks = new Set(initial);
  const expanded = new Map();
  const mode = $('skin-mode');
  if (mode) {
    mode.add(new Option('全部模式',''));
    mode.add(new Option('普通模式',family.ordinary.alias));
    mode.add(new Option('经典模式',family.classic.alias));
    mode.disabled = false;
  }
  const collapse = $('collapse-skins');
  const only = $('independent-only');
  only.disabled = music || !variants.some(s=>s.types != null);
  only.checked = !only.disabled;
  if (!music && only.disabled) dialog.querySelector('footer small').textContent = '独立音频未核实，已列出所有款式';
  const shared = variants.some(s=>s.shared!=null);
  if (picks.size<variants.length) {
    for (const g of groups) {
      for (const s of g.variants) {
        if (!picks.has(s.id) || s.shared==null) continue;
        const parent = groups.find(p=>p.variants.some(v=>v.id===s.parent));
        if (parent) expanded.set(parent.id,true);
      }
    }
  }
  function commit(ids) {
    if (!valid() || !ids.size) return;
    // 音乐列表只展示一部分皮肤。原样应用时保留其他类型下的完整选择。
    if (music && ids === picks && ids.size === initial.size && [...ids].every(id=>initial.has(id))) {
      dialog.close();
      return;
    }
    const result = new Map();
    for (const side of [family.ordinary,family.classic].filter(Boolean)) {
      const numbers = side.skins.filter(s=>ids.has(s.id ?? s.skin)).map(s=>s.skin);
      if (numbers.length) {
        const all = batch && classic && numbers.length===side.skins.length;
        result.set(side.alias,all ? null : numbers);
      }
    }
    dialog.close();
    apply(result);
  }

  let visible,rows;
  const update = () => {
    for (const box of list.querySelectorAll('input')) {
      const items = rows[box.value].items;
      box.checked = items.every(s=>picks.has(s.id));
      box.indeterminate = !box.checked && items.some(s=>picks.has(s.id));
      const note = box.parentElement.querySelector('[data-partial]');
      if (note) {
        note.hidden = !box.indeterminate;
        if (box.indeterminate) note.textContent = '仅选'+modeName(items.find(s=>picks.has(s.id)));
      }
    }
    const hidden = groups.map(g=>g.variants.filter(s=>picks.has(s.id) && !visible.has(s.id)))
      .filter(items=>items.length);
    hiddenSkins.hidden = !hidden.length;
    if (hidden.length) {
      hiddenSkins.querySelector('summary').textContent = `${hidden.length} 款含隐藏选择，展开可取消`;
      hiddenSkins.querySelector('div').innerHTML = hidden.flat().map(s=>{
        const label = esc(`${family.classic ? modeName(s)+' · ' : ''}${s.skin} · ${nameOf(s)}`);
        return `<button class="btn btn-sec btn-xs" data-remove="${s.id}" aria-label="取消选择 ${label}">${label} ×</button>`;
      }).join('');
    } else hiddenSkins.open = false;
    const picked = groups.filter(g=>g.variants.some(s=>picks.has(s.id))).length;
    const shown = rows.filter(r=>!r.modeRow).length;
    $('skin-count').textContent = `显示 ${shown} / ${groups.length} 款 · 已选 ${picked}`;
    $('skin-apply').disabled = !picks.size;
    $('skin-all').disabled = !visible.size;
    $('skin-all').textContent = visible.size && [...visible].every(n=>picks.has(n)) ? '取消当前' : '全选当前';
  };
  const refresh = () => {
    $('shared-option').hidden = only.checked || !shared;
    rows = skinRows(groups,mode?.value,filter.value.trim().toLowerCase(),only.checked,collapse.checked,expanded);
    visible = new Set(rows.flatMap(r=>r.items.map(s=>s.id)));
    list.innerHTML = rows.map((row,i)=>rowMarkup(row,i,initial,music)).join('') || '无匹配皮肤';
    update();
  };
  filter.oninput = collapse.onchange = only.onchange = () => {
    expanded.clear();
    refresh();
    list.scrollTop=0;
  };
  if (mode) mode.onchange = filter.oninput;
  hiddenSkins.onclick = ({target}) => {
    if (!target.matches('[data-remove]')) return;
    picks.delete(Number(target.dataset.remove));
    update();
    (hiddenSkins.hidden ? filter : hiddenSkins.querySelector('summary')).focus({preventScroll:true});
  };
  list.onchange = ({target}) => {
    for (const s of rows[target.value].items) {
      if (target.checked) picks.add(s.id); else picks.delete(s.id);
    }
    update();
  };
  list.onclick = e => {
    const b = e.target.closest('[data-skin]');
    if (b) commit(new Set(rows[b.dataset.skin].items.map(s=>s.id)));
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
    update();
  };
  $('skin-none').onclick = () => { picks.clear(); update(); };
  $('skin-apply').onclick = () => commit(picks);
  refresh();
}
