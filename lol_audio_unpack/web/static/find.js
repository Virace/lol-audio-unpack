import { $, api, avatar, esc, modal, observePortraits, toast } from './common.js';
import { chooseSkin } from './skins.js';
import { initials } from './initials.js';
import { basename, types, tags, subjects, groups, visibleEvent, attachEvents, describeEvent, size } from './catalog.js';
import { watchParameters } from './parameters.js';
import { mountPlayer, stop, toggle } from './player.js';

const chosen = new Map();
const history = [];
const sections = {champion:'英雄',classic:'经典',map:'地图',item:'装备'};
const section = e => e.special ? 'classic' : e.group;
let equipment;
let showHints = false;
const summary = ns => ns.length>4 ? ns.slice(0,3).join('、')+' 等 '+ns.length+' 款' : ns.join('、');
const names = {events:'按事件',media:'按媒体'};
let ctx, entries, recent, category, model, selected, rows = [], list = [], audio;
let controller;
const letter = e => (initials[e.prime_alias || e.id] || e.prime_alias || e.id)[0].toUpperCase();
const compare = (a,b) => letter(a).localeCompare(letter(b)) || a.name.localeCompare(b.name,'zh-CN');
const buttons = (values, current, attr, css='') => values.map(([k,v]) =>
  `<button class="${css} ${current === k ? 'active' : ''}" data-${attr}="${esc(k)}">${esc(v)}</button>`).join('');

export function mountFind(context) {
  ctx = context;
  entries = [...ctx.source.entries];
  equipment = null;
  showHints = false;
  const common = entries.find(e => e.id === 'map:0');
  if (common) {
    entries.push({id:'items',group:'item',name:'全部装备事件',title:'含未识别的事件',number:0});
  }
  recent = [];
  $('roster-search').value = '';
  const first = entries.find(e => e.id.toLowerCase() === 'yasuo') || entries[0];
  enter(first);
}

function roster() {
  const q = $('roster-search').value.toLowerCase().trim();
  $('locate').hidden = !/^\d+$/.test(q) || Number(q)>4294967295;
  $('locate').textContent = '在此来源查找 ID ' + q + ' →';
  $('roster-search').placeholder = category==='item' ? '搜装备名称、英文名或装备 ID' : '中文、拼音简写、内部名或媒体 ID';
  if (category==='item') $('locate').hidden = true;
  const cats = Object.entries(sections).filter(([k]) => entries.some(e=>section(e)===k));
  $('categories').innerHTML = buttons(cats.map(([k,v]) => [k,v+(k==='item' ?
    (equipment ? ' '+equipment.items.length : '') : ' '+entries.filter(e=>section(e)===k).length)]),category,'cat','cat-tab');
  $('recent').innerHTML = '<span class="muted">最近</span>' + recent.map(e =>
    `<button class="recent-pill ${e === model.entry ? 'active':''}" data-entry="${esc(e.id)}">${avatar(e,16)} ${esc(e.name)}</button>`).join('');
  const pool = entries.filter(e=>section(e) === category && (!e.events || e.hint===showHints) && [e.id,e.number,e.name,e.english,e.title,initials[e.prime_alias || e.id]]
    .some(v => v != null && String(v).toLowerCase().includes(q)));
  const letters = [];
  if (['champion','classic'].includes(category)) pool.sort(compare);
  $('roster').innerHTML = pool.map(e => {
    let header = '';
    const l = letter(e);
    if (['champion','classic'].includes(category) && !q && !letters.includes(l)) {
      letters.push(l);
      header = `<div class="letter-hd" id="letter-${esc(l)}">${esc(l)}</div>`;
    }
    return header + `<button class="roster-item ${e === model.entry?'active':''}" data-entry="${esc(e.id)}">
      <span class="roster-main">${avatar(e)}<span class="entry-name">${esc(e.name)}
        <small>${esc(e.group === 'map' ? 'Map '+e.number : e.group === 'item' ? e.title : e.name===e.id ? '' : e.id)}</small></span></span>
      <span class="muted">${esc(e.group==='champion' ? e.title : e.positions ? e.positions+' 条' : '')}</span></button>`;
  }).join('') || '<p class="empty">当前分类没有匹配对象</p>';
  $('alphabet').hidden = !letters.length;
  $('alphabet').innerHTML = buttons(letters.map(l=>[l,l]),null,'letter','az-btn');
  if (category==='item' && equipment) {
    const count = equipment.hints.length;
    const note = showHints ? '事件名以装备编号开头，可能沿用旧版名称。请核对原始事件。' :
      `按编号或完整名称匹配 ${equipment.matched} / ${equipment.total} 条有媒体的事件`;
    $('roster').insertAdjacentHTML('afterbegin', `<div class="roster-note">
      ${count?`<div class="seg">${buttons([['known','已匹配 '+equipment.items.length],['hint','编号线索 '+count]],showHints?'hint':'known','items')}</div>`:''}
      <div>${note}</div></div>`);
  }
  observePortraits();
}

async function loadItems(current,signal) {
  const data = await api('items',ctx.source.scope,signal);
  if (signal.aborted || current!==model) return;
  if (data.stamp!==current.stamp) throw new Error('装备来源发生变化，请刷新');
  equipment = data;
  entries = entries.filter(e=>!e.events);
  for (const hint of [false,true]) {
    for (const row of hint?data.hints:data.items) entries.push({...row,hint,id:(hint?'hint:':'item:')+row.id,
      number:row.id,group:'item',title:(hint?'编号线索 · ':'')+'ID '+row.id});
  }
  recent = recent.filter(old=>entries.some(e=>e.id===old.id));
  roster();
}

async function locate() {
  const id = Number($('roster-search').value);
  const dialog = modal('查找媒体 ID ' + id,
    '<div class="muted" id="scan"></div><div id="hits"></div><details id="skipped" hidden><summary>未核实的对象</summary></details>',
    '<small>查询当前来源的全部对象和皮肤。关闭窗口即停止后续查询。</small><button class="btn btn-sec" id="end">关闭</button>');
  const target = $('hits');
  const queue = ctx.source.entries.slice().sort((a,b) =>
    Number(b===model.entry)-Number(a===model.entry) || Number(b.group==='map')-Number(a.group==='map'));
  $('end').onclick = () => dialog.close();
  let checked = 0, matches = 0, skipped = 0;
  for (const entry of queue) {
    if (!dialog.open || !target.isConnected) return;
    $('scan').textContent = `正在查询 ${entry.name} · ${checked}/${queue.length} · 已找到 ${matches} 处`;
    try {
      const hits = await api('locate',{scope:entryScope(entry),id});
      if (!dialog.open || !target.isConnected) return;
      if (hits.length) {
        matches += hits.length;
        const skins = [...new Set(hits.flatMap(h=>h.skins))].filter(n=>n!=null);
        const card = document.createElement('div');
        card.className = 'info-card';
        card.innerHTML = `<b>${esc(entry.name)} · ${hits.length} 个位置</b><div class="mono">${esc(hits.map(h=>basename(h.source)).join('、'))}</div>`;
        for (const n of skins.length ? skins : [undefined]) {
          const button = document.createElement('button');
          button.className = 'btn btn-sec btn-xs';
          button.textContent = n===undefined ? '查看媒体' : '皮肤 '+n;
          button.onclick = () => {
            dialog.close();
            $('roster-search').value = '';
            enter(entry,n,false,String(id));
          };
          card.append(button);
        }
        target.append(card);
      }
    } catch (err) {
      if (!dialog.open || !target.isConnected) return;
      skipped++;
      $('skipped').hidden = false;
      $('skipped').insertAdjacentHTML('beforeend', `<p>${esc(entry.name)} · ${esc(err.message)}</p>`);
      if (!$('offline').hidden) break;
    }
    checked++;
  }
  if (target.isConnected) $('scan').textContent = `已查 ${checked}/${queue.length} 个对象 · 找到 ${matches} 处 · 未核实 ${skipped} 个对象`;
}

function hero() {
  const {entry,skins,numbers,lobby} = model;
  const skin = skins.find(s=>s.skin===numbers[0]);
  const text = numbers.length>1 ? (numbers.length===skins.length?'全部皮肤':'已选 '+numbers.length+' 款') :
      skin ? skin.skin+' · '+(skin.skin===0?'原皮肤':skin.name) : '';
  $('hero').innerHTML = `${avatar(entry,36)}<div class="object-title"><b>${esc(entry.name)}</b>
    <small>${esc(entry.group==='item' ? entry.title : entry.id===entry.name?'':entry.id)}</small></div>
    ${skin && !lobby ? `<button class="skin-inline-btn" id="skin" title="选择皮肤及炫彩">
      <span>${esc(text)}</span><small>(${skins.length}) ▾</small></button>` : ''}
    ${entry.group==='champion' ? `<button class="fchip ${lobby?'active':''}" id="lobby">${lobby?'返回对局':'大厅音频'}</button>` : ''}
    ${['champion','map'].includes(entry.group) && !lobby ? '<button class="btn btn-ghost btn-xs" id="to-batch" title="加入整个对象及所选皮肤，包含共享声音。仅导出当前列表请用「全选筛选结果」。">＋ 批量</button>' : ''}`;
  if ($('skin')) $('skin').onclick = () => chooseSkin(model, ids=>enter(entry,ids,true));
  if ($('lobby')) $('lobby').onclick = () => enter(entry,numbers,false,'',!lobby);
  if ($('to-batch')) {
    $('to-batch').disabled = entry.group==='champion' && (!skin || (numbers[0] && !model.sharing));
    $('to-batch').onclick = () => ctx.batch(entry.id,numbers.length===skins.length?null:numbers);
  }
  observePortraits();
}

function entryScope(entry) {
  const scope = {...ctx.source.scope};
  if (entry.group === 'champion') scope.champion = entry.id;
  if (entry.group === 'map') scope.map = entry.number;
  if (entry.group === 'item') scope.map = 0;
  if (entry.group === 'item') scope.category = 'ITEMS_Global';
  return scope;
}

async function enter(entry, number, keep=false, mediaId='', lobby=false) {
  controller?.abort();
  controller = new AbortController();
  const {signal} = controller;
  const scope = entryScope(entry);
  const current = {entry,scope,skins:[],numbers:[],tracks:[],events:[],abilities:{},group:'',tag:'',type:'ALL',
    lobby, chosen, raw:'', subject:'', hideShared:false, division:'', onlyChosen:false,
    signal, parameters:watchParameters(signal),
    view:lobby?'lobby':'events',q:'',busy:true,showEmpty:false};
  if (keep) for (const key of ['group','tag','type','view','q','showEmpty']) current[key] = model[key];
  if (mediaId) Object.assign(current,{view:'media',q:mediaId});
  const previousSharing = keep && model?.entry===entry ? {data:model.sharing,stamp:model.stamp} : null;
  model = current;
  if (entry.events) showHints = entry.hint;
  category = section(entry);
  recent = [entry,...recent.filter(x=>x.id!==entry.id)].slice(0,4);
  $('search').value = model.q;
  $('search').placeholder = lobby ? '搜选用、禁用或选人音效' : entry.group==='item' ?
    '搜装备名称、装备 ID、事件或媒体 ID' : scope.champion?'搜技能、动作、关联对象或媒体 ID':'搜分类、事件或媒体 ID';
  roster();
  hero();
  refresh();
  try {
    if (scope.champion) {
      const info = await api('details',scope,signal);
      if (signal.aborted) return;
      current.skins = info.skins;
      current.abilities = info.abilities;
      const requested = Array.isArray(number)?number:[number];
      current.numbers = info.skins.map(s=>s.skin).filter(n=>requested.includes(n));
      if (!current.numbers.length && info.skins.length) {
        current.numbers = [info.skins[0].skin];
      }
      if (lobby) Object.assign(scope,{lobby:true,category:'Lobby'});
      else if (current.numbers.length) scope.skin_ids = current.numbers;
      hero();
    }
    const {stamp, tracks, warnings} = await api('media',scope,signal);
    if (signal.aborted) return;
    const skin = current.skins.find(s=>s.skin===current.numbers[0]);
    const variant=lobby?'大厅':current.numbers.length>1?'多款皮肤':skin?.skin===0?'原皮肤':skin?.name;
    const owner=variant?.includes(entry.name)?variant:[entry.name,variant].filter(Boolean).join(' · ');
    const context = [ctx.source.label,entry.hint?entry.title:entry.name,lobby?'大厅':scope.skin_ids?'皮肤 '+summary(scope.skin_ids):''].filter(Boolean).join(' · ');
    current.stamp = stamp;
    if (previousSharing?.stamp===stamp) current.sharing = previousSharing.data;
    const skinId = current.numbers[0];
    if (skinId && !lobby && !current.sharing) {
      try { current.sharing = await api('skin-sharing',scope,signal); }
      catch { if (signal.aborted) return; }
      if (signal.aborted) return;
    }
    const singleSkin = current.numbers.length===1 && !lobby;
    const overlap = singleSkin && current.sharing?.overlap?.[skinId];
    const known = singleSkin && skinId && current.sharing?.independent?.[skinId];
    current.noIndependent = Array.isArray(known) && !known.length;
    if ($('to-batch') && scope.champion) {
      $('to-batch').disabled = false;
      $('to-batch').hidden = current.noIndependent;
    }
    if (overlap || current.noIndependent) {
      current.inherited = true;
      if (overlap) current.parentEvents = new Set(overlap.events.map(e=>JSON.stringify(e)));
    }
    current.tracks = tracks.filter(t=>!lobby || t.lobby).map(t=>({...t, context,owner,scope,stamp,events:[],
      partial:!!overlap, inherited:current.inherited && (!overlap || overlap.paths.some(p=>t.source.endsWith('/'+p))),
      skins:t.lobby?undefined:t.skins?.filter(n=>current.numbers.includes(n)),
      key:JSON.stringify([scope,stamp,t.id,t.source])}));
    current.warning = warnings?.length ? warnings[0] : '';
    current.ordinary = current.tracks.some(t=>t.ordinary);
    current.hasBase = current.numbers.some(Boolean) && current.tracks.some(t=>t.base);
    current.hideShared = !mediaId && (current.ordinary || !!current.inherited ||
      (current.hasBase && !current.numbers.includes(0) && ctx.settings.hide_base!==false));
    if (!lobby) {
      if (entry.group==='item' && (equipment?.stamp!==stamp || !entry.events)) {
        try { await loadItems(current,signal); }
        catch (err) { if (signal.aborted) return; current.warning = err.message; }
      }
      if (signal.aborted) return;
      const item = entry.events && entries.find(e=>e.id===entry.id);
      if (entry.events && (!item || equipment?.stamp!==stamp)) throw new Error('当前来源无法确认此装备，请重新选择');
      if (!entry.events) refresh();
      const links = await api('relations',scope,signal);
      if (signal.aborted) return;
      if (links.stamp !== stamp) throw new Error('来源在查询期间发生变化，请刷新');
      if (entry.events) {
        const matched = new Set(item.events);
        if (entry.hint) current.warning ||= '仅按编号前缀列出声音，可能含历史版本事件。请核对原名后再导出。';
        const events = links.events.filter(e=>matched.has(e.name));
        attachEvents(current,events);
        current.tracks = current.tracks.filter(t=>t.events.length);
      } else attachEvents(current,links.events);
      if (entry.group==='item' && equipment?.stamp===stamp) {
        const names = new Map();
        for (const item of equipment.items) for (const event of item.events) names.set(event,item);
        for (const e of current.events) {
          if (entry.hint) {
            e.label = '编号线索 '+entry.number;
            e.words += ' '+[entry.name,entry.english].join(' ').toLowerCase();
            continue;
          }
          const item = names.get(e.name);
          if (!item) continue;
          e.label = item.name;
          e.words += ' '+[item.name,item.english,item.id].join(' ').toLowerCase();
        }
      }
      if (current.numbers.length>1) {
        for (const e of current.events) if (e.skins) e.skins = e.skins.filter(n=>current.numbers.includes(n));
      }
      if (!current.events.some(e=>e.tracks.length)) current.view = 'media';
    }
    if (!current.tracks.some(t=>t.type===current.type)) current.type='ALL';
  } catch (err) {
    if (signal.aborted) return;
    current.warning = err.message;
    if (entry.events) current.tracks = [];
    if (current.tracks.length) current.view = 'media';
  }
  if (signal.aborted) return;
  current.busy = false;
  // 关联信息稍后到达时，保持已在浏览的媒体列表、滚动位置和播放控件。
  if (current.view==='media' && list.length && !current.q && $('media-loading') && !current.warning) {
    $('media-loading').remove();
    refine(current);
    inspect();
  } else refresh();
}

function refine(m) {
  const bar = $('refine');
  const raw = [...new Set(m.events.filter(e=>visibleEvent(m,e)).map(e=>e.category))].sort();
  if (!raw.includes(m.raw)) m.raw = '';
  const kinds = m.view==='events'?subjects(m):new Map();
  if (![...kinds].some(([kind,items])=>kind===m.subject || items.has(m.subject))) m.subject='';
  const label = m.noIndependent || m.inherited || m.ordinary ? '仅看独立音频' : '隐藏原皮共享';
  bar.innerHTML = `${raw.length>1?`<select class="input compact" id="raw-filter" aria-label="原始分类">
    <option value="">原始分类 (${raw.length})</option>
    ${raw.map(k=>`<option ${k===m.raw?'selected':''}>${esc(k)}</option>`).join('')}</select>`:''}
    ${kinds.size?`<select class="input compact" id="subject-filter" aria-label="关联对象">
      <option value="">全部关联对象</option>
      ${[...kinds].map(([kind,items])=>`<optgroup label="${esc(kind)}">
        <option value="${esc(kind)}">所有${esc(kind)}</option>
        ${[...items].sort((a,b)=>a.localeCompare(b,'zh-CN')).map(name=>`<option>${esc(name)}</option>`).join('')}
      </optgroup>`).join('')}</select>`:''}
    ${m.numbers.length>1 && !m.lobby?`<select class="input compact" id="sharing" aria-label="皮肤共享范围">
       <option value="">全部归属</option><option value="own">仅单款使用</option><option value="shared">多款共用</option></select>`:''}
    ${m.inherited || m.ordinary || m.hasBase?`<label class="line" title="按实际音频容器核对共享，仅影响浏览和勾选筛选结果。">
       <input type="checkbox" id="hide-base" ${m.hideShared?'checked':''}>${label}</label>${m.noIndependent?`<span class="badge b-CTRL">无独立音频</span>`:''}`:''}
    ${m.lobby?'<small>大厅声音按英雄提供，与对局皮肤无关。</small>':''}`;
  bar.hidden = !bar.children.length;
  if ($('subject-filter')) $('subject-filter').value = m.subject;
  if ($('sharing')) $('sharing').value = m.division;
  bar.onchange = ({target:t}) => {
    if (t.id==='hide-base') {
      m.hideShared = t.checked;
      if (!m.ordinary && !m.inherited && !m.numbers.includes(0)) {
        ctx.settings.hide_base = t.checked;
        ctx.save();
      }
    }
    if (t.id==='subject-filter') m.subject=t.value;
    if (t.id==='sharing') m.division = t.value;
    if (t.id==='raw-filter') m.raw = t.value;
    refresh();
  };
}

function refresh() {
  const m = model;
  const present = Object.entries(types).filter(([k]) => k === 'ALL' || m.tracks.some(t=>t.type===k));
  $('views').innerHTML = m.lobby ? '' : buttons(Object.entries(names),m.view,'view');
  $('views').hidden = !$('views').innerHTML;
  $('types').hidden = present.length < 3;
  $('types').innerHTML = buttons(present,m.type,'type');
  $('families').hidden = m.view!=='events' || !m.events.length;
  $('tags').hidden = true;
  refine(m);
  const previous = selected;
  rows = [];
  const results = groups({...m,group:'',tag:''});
  if (m.view==='events') {
    $('families').innerHTML = buttons([['','全部'],...tags(results,m.group,'group')],m.group,'group','fchip');
    const branch = m.group ? results.filter(g=>g.e.group===m.group) : results;
    if (m.group) {
      const options = tags(branch,m.tag);
      $('tags').hidden = options.length<2 && !m.tag;
      $('tags').innerHTML = buttons([['','全部'+m.group],...options],m.tag,'tag','fchip');
    }
    list = m.tag ? branch.filter(g=>g.e.tag===m.tag) : branch;
  } else list=results;
  for (const group of list) {
    group.start = rows.length;
    for (const t of group.list) rows.push({t,e:group.e,index:rows.length});
  }
  selected = rows.find(row => row.t.key === previous?.t.key && row.e===previous.e) ||
    rows.find(row => row.t.key === previous?.t.key) || rows.find(row=>!row.t.issue);
  const count = new Set(rows.map(r=>r.t.key)).size;
  const hidden = m.hideShared ? new Set(groups({...m, hideShared:false}).flatMap(g=>g.list)).size - count : 0;
  const available = new Map();
  for (const row of rows) if (!row.t.issue && !available.has(row.t.key)) available.set(row.t.key,row);
  m.available = [...available.values()];
  $('result-summary').innerHTML = `<div class="line space">
    <span>${m.view === 'events' ? list.length + ' 个事件 · ':''}${count} 个媒体位置${hidden?' · 已隐藏 '+hidden+' 条共享':''}${m.busy?'<span id="media-loading"> · 正在读取…</span>':''}</span>
    ${m.view==='events' && m.type==='ALL' && m.events.some(e=>!e.tracks.length) ?
      `<label class="line"><input type="checkbox" id="empty-events" ${m.showEmpty?'checked':''}>包含无媒体事件</label>`:''}
    <button class="btn btn-ghost btn-xs" data-action="reload">刷新</button></div>
    ${m.warning ? `<div class="warning">${esc(m.warning)}</div>` : ''}`;
  renderSelection();
  const box = $('results');
  m.parameters.reset();
  if ($('empty-events')) $('empty-events').onchange = event => {
    m.showEmpty = event.target.checked;
    refresh();
  };
  box.replaceChildren();
  box.scrollTop = 0;
  if (list.length) more();
  else box.innerHTML = `<p class="empty">${m.busy?'正在读取本地目录…':m.view==='events' && !m.events.length ?
    '没有可用事件关系，请切换到按媒体浏览。' : hidden ? (m.noIndependent ? '这款皮肤没有独立音频。' : '当前匹配的声音均为共用音频。') + '<br><button class="btn btn-sec btn-sm" data-action="reveal">显示共享声音</button>' :
      '当前筛选没有命中，换个关键词或清除筛选。'}</p>`;
  inspect();
}

// 分段添加列表，不因播放器进度、勾选或任务状态改变重新生成目录。
function more() {
  const box = $('results');
  const next = $('more');
  const from = Number(next?.dataset.from || 0);
  next?.remove();
  let html = '', n = from, count = 0;
  while (n < list.length && count < 80) {
    const {e,list:tracks,start} = list[n++];
    count += 1 + tracks.length;
    const note = e && !e.control_only ? describeEvent(e) : '';
    html += `<section class="ev-section">
      ${e ? `<div class="ev-sec-hd"><div class="ev-name"><span class="type-dot td-${tracks[0]?.type || 'CTRL'}"></span>
        <b>${esc(e.label || e.category)}</b> <span class="mono">${esc(e.name)}</span></div>
        ${model.numbers.length>1 && e.skins?`<small>皮肤 ${esc(summary(e.skins))}</small>`:''}
        ${tracks.some(t=>!t.issue)?`<button class="btn btn-sec btn-xs event-select" data-event="${n-1}" title="勾选或移除此事件当前显示的全部声音">${chosenLabel(tracks)}</button>`:
          e.control_only ? '' : '<small>无媒体</small>'}</div>` : ''}
      ${note ? `<div class="ctrl-note">${esc(note)}</div>` : ''}
      ${tracks.map((t,i)=>trackRow(rows[start+i],i)).join('')}</section>`;
  }
  if (n < list.length) html += `<button class="btn btn-sec" id="more" data-from="${n}" data-action="more">显示更多</button>`;
  box.insertAdjacentHTML('beforeend',html);
  for (let i=from; i<n; i++) {
    const group = list[i];
    group.list.forEach((track,j) => model.parameters.observe($('row-'+(group.start+j)),track));
  }
}

function trackTitle(row, index) {
  const {t,e} = row;
  if (t.lobby) return t.title;
  const group = e?.label || e?.category || basename(t.source).replace(/_audio\w*\.(bnk|wpk)$/i,'');
  return group + (e ? ' · '+types[t.type]+' #'+(index+1) : ' · '+t.id);
}

function trackRow(row, i) {
  const {t,index} = row;
  const title = trackTitle(row,row.e ? row.e.tracks.indexOf(t) : i);
  return `<div class="trk-row ${selected===row?'selected':''} ${t.issue?'missing-row':''}" id="row-${index}" data-index="${index}">
    <input type="checkbox" aria-label="勾选 ${esc(t.title || t.id)}" ${chosen.has(t.key)?'checked':''} ${t.issue?'disabled':''}>
    <button class="play-btn" aria-label="试听 ${esc(t.title || t.id)}" ${t.issue?'disabled':''}>▶</button>
    <div class="track-copy"><div class="line"><b title="${esc(title)}">${esc(title)}</b>
    ${t.multiple && !t.lobby?`<span class="badge b-SFX">${esc(basename(t.source))}</span>`:''}</div>
    <div class="mono">${t.lobby?'英雄 '+esc(t.id):'ID '+esc(t.id)} · ${t.issue?'': '<span data-duration>…</span> · '}${size(t.bytes)} · ${esc(t.issue || t.source.split('.').at(-1).toUpperCase())}${t.inherited||t.ordinary||t.base && model.hasBase?' · 共用':''}${model.numbers.length>1 && t.skins?' · 皮肤 '+esc(summary(t.skins)):''}</div></div>
    <button class="btn btn-ghost btn-xs row-add" aria-label="${chosen.has(t.key)?'移出':'加入'}导出清单" title="加入或移出导出清单" ${t.issue?'disabled':''}>${chosen.has(t.key)?'✓':'＋'}</button></div>`;
}

function onAudio(state) {
  audio = state;
  if (!selected || selected.t.key !== state.key) return;
  const el = $('row-'+selected.index);
  el?.classList.toggle('playing',state.playing);
  const symbol = state.loading ? '…' : state.playing ? 'Ⅱ' : '▶';
  const btn = el?.querySelector('.play-btn');
  if (btn && btn.textContent !== symbol) btn.textContent = symbol;
  model.parameters.played(state);
}

function inspect() {
  const track = selected?.t;
  const e = selected?.e;
  renderExport();
  $('position').textContent = selected ? `第 ${selected.index+1} / ${rows.length} 行` : '';
  if (!track) {
    stop();
    $('details').innerHTML = '<p class="empty">选择一条音频，查看来源和试听。</p>';
    return;
  }
  const kv = (k,v,mono=false) => `<div class="kv"><div class="kv-k">${k}</div><div class="${mono?'mono':''}">${esc(v)}</div></div>`;
  const number = e ? e.tracks.indexOf(track) : 0;
  $('details').innerHTML = `<div class="info-card">
    ${e?.subjects?.length?kv('关联对象',e.subjects.map(s=>s.kind==='特定皮肤'?[s.name+' #'+s.number,...s.series].join(' · '):s.name).join('、')):''}
    ${e ? kv('原始事件名',e.name,true)+kv('原始分类',e.category,true) : ''}
    ${kv(track.lobby?'英雄 ID / 大小':'媒体 ID / 大小',track.id+' · '+size(track.bytes),true)}
    ${track.lobby?kv('大厅原件',track.title+' · 来源英雄 '+track.asset_id):''}
    <div class="kv"><div class="kv-k">音频参数</div><div class="mono" id="specs">读取中…</div></div>
    ${track.skins && model.numbers.length>1?kv('本次选择中的声明皮肤',track.skins.join('、')):''}
    ${kv('取自',track.context)}
    <details><summary>查看来源</summary>${kv('文件',track.source,true)}
    ${track.scope.champion && !track.lobby?'<button class="btn btn-sec btn-xs" id="owner">核对皮肤归属</button>':''}</details>
    ${track.events.length ? `<details><summary>关联事件（${track.events.length}）</summary>
      ${track.events.map(ev=>`<p class="mono">${esc(ev.name)}<br>${esc(ev.category)}</p>`).join('')}</details>`:''}
    ${e ? `<details><summary>解析依据</summary><div class="mono">${esc([e.slot && '技能标记 '+e.slot,
      '事件哈希 '+e.hash,'动作 '+ (e.actions||[]).map(a=>'0x'+a.toString(16)).join(', '),
      '播放关系 '+(e.play_status || e.status),describeEvent(e)].filter(Boolean).join(' · '))}</div></details>`:''}
    </div>`;
  model.parameters.select(track);
  if ($('owner')) $('owner').onclick = async event => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const owners = await api('ownership',track.scope);
      const owner = owners.find(o=>track.source.endsWith('/'+o.path));
      button.replaceWith(owner? '归属 '+owner.owner+' · 声明 '+owner.declared_by.join('、') : '该来源没有可核实的归属记录');
    } catch (err) { button.disabled = false; toast(err.message); }
  };
  mountPlayer($('player'), {...track,title:trackTitle(selected,number)},onAudio,toast);
}

function select(row, play) {
  if (!row || row.t.issue) return;
  const prev = $('row-'+selected?.index);
  prev?.classList.remove('playing','selected');
  if (prev) prev.querySelector('.play-btn').textContent='▶';
  selected = row;
  while (!$('row-'+row.index) && $('more')) more();
  const el = $('row-'+row.index);
  el.classList.add('selected');
  el.scrollIntoView({block:'nearest'});
  inspect();
  if (play) toggle();
}

function checkpoint() {
  history.push([...chosen.values()]);
  if (history.length>12) history.shift();
}

function chosenLabel(tracks) {
  const enabled = tracks.filter(t=>!t.issue);
  const count = enabled.filter(t=>chosen.has(t.key)).length;
  return (count===enabled.length?'✓ ':count?count+'/':'＋ ')+enabled.length+' 条';
}

function remember(t,event) {
  const {key,scope,stamp,id,source,owner,lobby,title} = t;
  const e = event || t.events?.[0];
  chosen.set(key,{key,scope,stamp,id,source,owner,lobby,title,preferred:e?.name,
    label:title || e?.label || types[t.type] || '音频'});
}

function renderExport() {
  const count = chosen.size;
  const t = selected?.t;
  $('actions').innerHTML = count ? `
    <button class="export-scope review" data-action="review">已勾选 ${count} 条 · 查看清单 ›</button>
    <button class="btn btn-primary" data-action="export">导出所选 ${count} 条…</button>` : `
    <div class="export-scope">${t ? '当前音频 · '+esc(t.title || 'ID '+t.id) : '未选择音频'}</div>
    <button class="btn btn-primary" data-action="export" ${t?'':'disabled'}>导出当前音频…</button>`;
}

function renderSelection() {
  const pool = model.available;
  const count = pool.filter(({t})=>chosen.has(t.key)).length;
  const box = $('select-results');
  box.checked = count>0 && count===pool.length;
  box.indeterminate = count>0 && count<pool.length;
  box.disabled = !pool.length;
  $('select-label').textContent = `${box.checked?'取消':'全选'}筛选结果 · ${count}/${pool.length}`;
  const bar = $('selection-bar');
  $('chosen-only').checked = model.onlyChosen;
  $('chosen-only').disabled = !chosen.size;
  bar.querySelector('[data-action=clear]').disabled = !chosen.size;
  bar.querySelector('[data-action=undo]').disabled = !history.length;
}

function selectionChanged() {
  if (model.onlyChosen) {
    if (!chosen.size) model.onlyChosen = false;
    return refresh();
  }
  refine(model);
  renderSelection();
  renderExport();
  for (const el of $('results').querySelectorAll('[data-index]')) {
    const picked = chosen.has(rows[el.dataset.index].t.key);
    el.querySelector('input').checked = picked;
    const add = el.querySelector('.row-add');
    add.textContent = picked ? '✓' : '＋';
    add.setAttribute('aria-label',(picked?'移出':'加入')+'导出清单');
  }
  for (const el of $('results').querySelectorAll('[data-event]')) {
    el.textContent = chosenLabel(list[+el.dataset.event].list);
  }

}

function review() {
  const tracks = [...chosen.values()];
  const groups = new Map();
  const languages = new Set(tracks.map(t=>t.scope.locale));
  for (const [i,t] of tracks.entries()) {
    // 完整来源只用于区分同名文件，清单中每组显示一次短文件名。
    const key=JSON.stringify([t.scope.client,t.scope.locale,t.lobby?t.scope.champion:t.source]);
    if (!groups.has(key)) groups.set(key,{owners:new Set(),file:t.lobby?'':basename(t.source),items:[]});
    const group=groups.get(key);
    group.owners.add(languages.size>1 ? t.owner+' · '+t.scope.locale : t.owner);
    group.items.push(i);
  }
  const dialog = modal('已勾选的音频 · '+tracks.length+' 条',`<div class="selection-list">${[...groups.values()].map(({owners,file,items})=>
    `<section><header class="line space"><b>${esc([...owners].join('、'))}</b><small>${items.length} 条</small></header>
      ${file?`<div class="mono">${esc(file)}</div>`:''}
      ${items.map(i=>`<div class="line selection-item">
        <span>${esc(tracks[i].label)}</span>${tracks[i].lobby?'':`<small class="mono">ID ${esc(tracks[i].id)}</small>`}
        <button class="btn btn-ghost btn-xs" data-remove="${i}" aria-label="移除 ${esc(tracks[i].label)} ${tracks[i].id}">移除</button></div>`).join('')}
    </section>`).join('')}</div>`,
    '<button class="btn btn-sec" id="return-list">返回列表</button>');
  $('return-list').onclick = () => dialog.close();
  const list=dialog.querySelector('.selection-list');
  list.onclick=({target})=>{
    const b=target.closest('[data-remove]');
    if (!b) return;
    const top=list.scrollTop;
    checkpoint();
    chosen.delete(tracks[b.dataset.remove].key);
    selectionChanged();
    if (!chosen.size) return dialog.close();
    review();
    dialog.querySelector('.selection-list').scrollTop=top;
  };
}

$('roster-search').oninput = () => { roster(); $('roster').scrollTop = 0; };
$('locate').onclick = locate;
$('roster-search').onkeydown = e => {
  if (e.key==='Enter' && !$('locate').hidden) locate();
};
$('search').oninput = e => {
  model.q = e.target.value;
  const term = model.q.trim();
  if (!model.lobby && (/^id[:：]/i.test(term) || (/^\d+$/.test(term) &&
      model.tracks.some(t=>String(t.id)===term && !t.events.length) &&
      !model.events.some(e=>e.words.includes(term))))) model.view = 'media';
  refresh();
};
$('results').onscroll = () => {
  const box = $('results');
  if (box.scrollHeight-box.scrollTop-box.clientHeight < 100 && $('more')) more();
};
$('find').onclick = event => {
  const el = event.target.closest('button');
  const d = el?.dataset || {};
  const row = event.target.closest('[data-index]');
  if (row) {
    const r = rows[row.dataset.index];
    if (event.target.tagName === 'INPUT' || el?.classList.contains('row-add')) {
      checkpoint();
      if (chosen.has(r.t.key)) chosen.delete(r.t.key); else remember(r.t,r.e);
      selectionChanged();
    }
    else select(r,true);
  } else if (d.items) {
    showHints = d.items==='hint';
    roster();
    $('roster').scrollTop = 0;
  } else if (d.entry || d.cat) {
    $('roster-search').value = '';
    if (d.cat==='item') showHints = false;
    enter(entries.find(e=>d.cat ? section(e)===d.cat : e.id===d.entry));
    if (d.cat) $('roster').scrollTop = 0;
  } else if (d.letter) $('letter-'+d.letter).scrollIntoView();
  else if ('view' in d || 'group' in d || 'tag' in d || 'type' in d) {
    if ('group' in d) model.tag='';
    for (const k of ['view','group','tag','type']) if (k in d) model[k] = d[k];
    refresh();
  } else if ('event' in d) {
    const tracks = list[Number(d.event)].list.filter(t=>!t.issue);
    checkpoint();
    if (tracks.every(t=>chosen.has(t.key))) for (const t of tracks) chosen.delete(t.key);
    else tracks.forEach(t=>remember(t,list[Number(d.event)].e));
    selectionChanged();
  } else if (d.action==='export') {
    if (chosen.size) ctx.deliver([...chosen.values()],ctx.settings.format,true);
    else if (selected) ctx.deliver([{...selected.t,preferred:selected.e?.name || selected.t.events[0]?.name}],ctx.settings.format);
  } else if (d.action==='reveal') {
    model.hideShared = false;
    refresh();
  }
  else if (d.action === 'review') review();
  else if (d.action === 'more') more();
  else if (d.action === 'reload') enter(model.entry,model.numbers,true,'',model.lobby);
  else if (d.action==='undo' && history.length) {
    chosen.clear();
    for (const t of history.pop()) remember(t);
    selectionChanged();
  }
  else if (d.action === 'clear' && chosen.size) {
    checkpoint();
    chosen.clear();
    selectionChanged();
  }
};

$('chosen-only').onchange = event => {
  model.onlyChosen = event.target.checked;
  refresh();
};
$('select-results').onchange = event => {
  checkpoint();
  for (const {t,e} of model.available) {
    if (event.target.checked) { if (!chosen.has(t.key)) remember(t,e); }
    else chosen.delete(t.key);
  }
  selectionChanged();
};

window.addEventListener('preferences', () => {
  if (!model) return;
  const value = model.ordinary || model.inherited ? model.hideShared : Boolean(ctx.settings.hide_base && !model.numbers.includes(0) && model.hasBase);
  if (value !== model.hideShared) {
    model.hideShared = value;
    refresh();
  } else if (selected) inspect();
});
document.addEventListener('keydown', event => {
  if ($('find').hidden || document.querySelector('dialog[open]') || !rows.length || event.ctrlKey || event.altKey ||
      event.target.closest('input,select,textarea,[contenteditable]')) return;
  if (event.key === ' ' && selected && !event.target.closest('button')) {
    event.preventDefault();
    toggle();
  }
  if (!['ArrowDown','ArrowUp'].includes(event.key)) return;
  event.preventDefault();
  const step = event.key === 'ArrowDown' ? 1 : -1;
  for (let i=1; i<=rows.length; i++) {
    const next = rows[((selected?.index || 0)+step*i+rows.length)%rows.length];
    if (!next.t.issue) {
      if (next !== selected || !audio?.playing) select(next,true);
      break;
    }
  }
});
