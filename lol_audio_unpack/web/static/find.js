import { versionLabel } from './preferences.js';
import { renderFilters } from './Filters.tsx';
import { renderResults, reveal } from './Results.tsx';
import { showCover } from './Studio.tsx';
import { openTrackMenu } from './TrackMenu.tsx';
import { $, api, avatar, esc, modal, observePortraits, toast } from './common.js';
import { chooseSkin, chooseFamily } from './skins.js';
import { readFamily } from './family-view.js';
import { loadLobby } from './lobby-sounds.js';
import { available, choice, selectedTrack, selectionGroups, syncFamilyChoices } from './sound-selection.js';
import { initials } from './initials.js';
import { entryMatcher } from './hero-search.js';
import { basename, types, orderEvents, groups, attachEvents, describeEvent, size } from './catalog.js';
import { watchParameters } from './parameters.js';
import { revealChange, updateSegments } from './interaction.js';
import { mountPlayer, stop, toggle, setNavigation, refreshFavorite, skip } from './player.js';
import { openFavorites, isFavorite, toggleFavorite, favoriteRows, highlightFavorite, favoriteSelection, favoriteSelectionCount, revealFavorite, refreshLibrary, turnPage } from './favorites.js';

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
// 只保留成功的小型英雄目录，独立于筛选、播放器和请求生命周期。
const recentSources=new Map();
function rememberSource(key,m) {
  if (!key || !m.stamp || m.warning || m.numbers.length!==1 || m.numbers[0]!==0 ||
      m.events.length>1200 || m.tracks.length>1800 || m.tracks.some(t=>t.issue) ||
      m.events.reduce((n,e)=>n+e.tracks.length,0)>6000) return;
  const {scope,stamp,skins,numbers,abilities,tracks,events,ordinary,hasBase}=m;
  recentSources.delete(key);
  recentSources.set(key,{scope,stamp,skins,numbers,abilities,tracks,events,ordinary,hasBase});
  if (recentSources.size>6) recentSources.delete(recentSources.keys().next().value);
}
let rosterState, favoriteFocus, favoriteParameters;
const focused = () => $('favorites').hidden ? selected : favoriteFocus;
const reload = document.querySelector('[data-action="reload"]');
const letter = e => (initials[e.prime_alias || e.id] || e.prime_alias || e.id)[0].toUpperCase();
const compare = (a,b) => letter(a).localeCompare(letter(b)) || a.name.localeCompare(b.name,'zh-CN');

export function mountFind(context,target=null) {
  ctx = context;
  recentSources.clear();
  rosterState = null;
  openFavorites(selectFavorite, () => {
    refreshFavorite();
    if ($('favorites').hidden) drawResults();
    renderExport();
    if (favoriteFocus) {
      favoriteFocus.index = favoriteRows.findIndex(row=>row.t.key===favoriteFocus.t.key);
      position();
    }
  },deliverFavorites,()=>ctx.refresh('delivery'));
  if (!ctx.source) {
    controller?.abort();
    controller=new AbortController();
    const {signal}=controller;
    model={signal,parameters:watchParameters(signal),numbers:[]};
    return;
  }
  entries = [...ctx.source.entries];
  equipment = null;
  showHints = false;
  const common = entries.find(e => e.id === 'map:0');
  if (common) {
    entries.push({id:'items',group:'item',name:'全部装备事件',title:'含未识别的事件',number:0});
  }
  recent = [];
  $('roster-search').value = '';
  resumeGame(target,true);
}

export function gameEntry() {
  if (!model?.entry) return null;
  const entry=model.entry.group==='item' ? entries.find(e=>e.id==='map:0') : model.entry;
  return {...entry,numbers:model.numbers};
}

export function resumeGame(target,initial=false) {
  $('roster-search').value='';
  $('search').value='';
  const previous=initial ? null : model?.entry;
  const id=target?.id?.toLowerCase().replace(/^map-/, 'map:');
  const match=id && entries.find(e=>e.id.toLowerCase()===id);
  const entry=match || (id ? {...target,unavailable:true} : previous) ||
    entries.find(e=>e.id.toLowerCase()==='yasuo') || entries[0];
  const numbers=target?.numbers?.length ? target.numbers : undefined;
  if (entry!==previous || model.busy || (numbers && numbers.join()!==model.numbers.join())) {
    enter(entry,numbers);
  } else {
    const filters={q:'',group:'',tag:'',raw:'',subject:'',division:'',type:'ALL'};
    const filtered=model.review || Object.keys(filters).some(key=>model[key]!==filters[key]);
    Object.assign(model,filters,{review:null});
    roster();
    if (filtered) refresh();
    else drawResults();
  }
  requestAnimationFrame(()=>$('roster').querySelector('.roster-item.active')?.scrollIntoView({block:'nearest'}));
}

function recentEntries() {
  const strip = $('recent');
  strip.hidden = !ctx.settings.recent;
  if (strip.hidden) { recent=[]; strip.replaceChildren(); return; }
  const entry = model.entry;
  if (!entry.unavailable) recent = [entry,...recent.filter(x=>x.id!==entry.id)].slice(0,4);
  strip.innerHTML = '<span class="muted">最近</span>' + recent.map(e =>
    `<button class="recent-pill ${e === entry ? 'active':''}" data-entry="${esc(e.id)}">${avatar(e,16)} ${esc(e.name)}</button>`).join('');
  strip.scrollLeft=0;
  observePortraits();
}

const alphabet = $('alphabet');
const rosterBox = $('roster');
const rosterWrap = rosterBox.parentElement;
rosterWrap.onpointermove = e => {
  if (e.pointerType !== 'touch' && !alphabet.hidden)
    alphabet.classList.toggle('near', rosterWrap.getBoundingClientRect().right - e.clientX < 50);
};
rosterWrap.onpointerleave = () => alphabet.classList.remove('near');
alphabet.onwheel = e => {
  if (e.ctrlKey || alphabet.scrollHeight > alphabet.clientHeight) return;
  rosterBox.scrollTop += e.deltaY;
  e.preventDefault();
};
alphabet.addEventListener('keydown', e => {
  const next = {ArrowUp:e.target.previousElementSibling, ArrowDown:e.target.nextElementSibling,
    Home:alphabet.firstElementChild, End:alphabet.lastElementChild}[e.key];
  if (next === undefined) return;
  e.stopPropagation();
  e.preventDefault();
  next?.focus();
});

function markLetter() {
  if (alphabet.hidden || !rosterBox.clientHeight) return;
  const groups = rosterBox.children;
  const bottom = rosterBox.scrollTop + rosterBox.clientHeight >= rosterBox.scrollHeight - 1;
  let index = groups.length - 1;
  // 末组不足一屏时停在自然底部，其他组按原始位置判断，避开吸顶标题的偏移。
  if (!bottom || !rosterBox.scrollTop) {
    while (index > 0 && groups[index].offsetTop > rosterBox.scrollTop + 1) index--;
  }
  const current = alphabet.children[index];
  if (!current || current.hasAttribute('aria-current')) return;
  const previous = alphabet.querySelector('[aria-current]');
  if (previous) {
    previous.removeAttribute('aria-current');
    previous.tabIndex = -1;
  }
  current.setAttribute('aria-current','location');
  current.tabIndex = 0;
  if (!alphabet.contains(document.activeElement) && alphabet.scrollHeight > alphabet.clientHeight)
    alphabet.scrollTop = current.offsetTop - (alphabet.clientHeight - current.offsetHeight) / 2;
}
rosterBox.addEventListener('scroll',markLetter,{passive:true});
new ResizeObserver(markLetter).observe(rosterBox);

function jumpLetter(value) {
  const group = $('letter-'+value)?.parentElement;
  if (!group) return;
  rosterBox.scrollTop = group.offsetTop;
  revealChange(rosterBox);
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
    group.firstElementChild.animate([{backgroundColor:'var(--active-bg)'},{backgroundColor:'transparent'}],
      {duration:420,easing:'ease-out'});
  }
}

function equipmentList() {
  let note = rosterBox.querySelector('.roster-note');
  if (!note) {
    rosterBox.innerHTML = '<div class="roster-note"><div class="seg"></div><div></div></div><div></div>';
    note = rosterBox.firstElementChild;
  }
  const count = equipment.hints.length;
  const tabs = note.firstElementChild;
  tabs.hidden = !count;
  if (count) updateSegments(tabs, [['known','已匹配 '+equipment.items.length],['hint','编号线索 '+count]],
    showHints ? 'hint' : 'known', 'items');
  note.lastElementChild.textContent = showHints ? '事件名以装备编号开头，可能沿用旧版名称。请核对原始事件。' :
    `按编号或完整名称匹配 ${equipment.matched} / ${equipment.total} 条有媒体的事件`;
  return note.nextElementSibling;
}

function entrySubtitle(entry) {
  if (entry.group === 'map') return ['Map '+entry.number, entry.title].filter(Boolean).join(' · ');
  if (entry.group === 'item') return entry.title;
  return entry.name === entry.id ? '' : entry.id;
}

function roster() {
  const q = $('roster-search').value.toLowerCase().trim();
  if (rosterState && rosterState.entries===entries && rosterState.category===category &&
      rosterState.q===q && rosterState.hints===showHints) {
    const active = $('roster').querySelector('.roster-item.active');
    active?.classList.remove('active');
    $('roster').querySelector(`[data-entry="${CSS.escape(model.entry.id)}"]`)?.classList.add('active');
    return;
  }
  const previous = rosterState?.category;
  rosterState={entries,category,q,hints:showHints};
  $('locate').hidden = !/^\d+$/.test(q) || Number(q)>4294967295;
  $('locate').textContent = '在此来源查找 ID ' + q + ' →';
  $('roster-search').placeholder = category==='item' ? '搜装备名称、英文名或装备 ID' : '搜名称、外号、拼音或媒体 ID';
  if (category==='item') $('locate').hidden = true;
  const cats = Object.entries(sections).filter(([k]) => entries.some(e=>section(e)===k));
  updateSegments($('categories'),cats.map(([k,v]) => [k,v+(k==='item' ?
    (equipment ? ' '+equipment.items.length : '') : ' '+entries.filter(e=>section(e)===k).length)]),category,'cat','cat-tab');
  const matches = entryMatcher(q);
  const pool = entries.filter(e=>section(e) === category && (!e.events || e.hint===showHints) && matches(e));
  const heroes = ['champion','classic'].includes(category);
  if (heroes) pool.sort(compare);
  const item = e => `<button class="roster-item ${e === model.entry?'active':''}" data-entry="${esc(e.id)}">
      <span class="roster-main">${avatar(e)}<span class="entry-name">${esc(e.name)}
        <small>${esc(entrySubtitle(e))}</small></span></span>
      <span class="muted">${esc(e.group==='champion' ? e.title : e.positions ? e.positions+' 条' : '')}</span></button>`;
  const letters = new Map();
  if (heroes && !q) for (const entry of pool) {
    const l = letter(entry);
    if (!letters.has(l)) letters.set(l, []);
    letters.get(l).push(entry);
  }
  const html = letters.size ? [...letters].map(([l, members]) =>
    `<section class="letter-group"><div class="letter-hd" id="letter-${esc(l)}">${esc(l)}</div>${members.map(item).join('')}</section>`
  ).join('') : pool.map(item).join('');
  const target = category==='item' && equipment ? equipmentList() : rosterBox;
  target.innerHTML = html || '<p class="empty">当前分类没有匹配对象</p>';
  alphabet.hidden = letters.size < 2;
  alphabet.classList.remove('near');
  alphabet.innerHTML = [...letters.keys()].map(l =>
    `<button class="az-btn" tabindex="-1" data-letter="${esc(l)}">${esc(l)}</button>`).join('');
  if (previous !== category) {
    rosterBox.scrollTop = 0;
    if (previous) revealChange(rosterBox);
  }
  markLetter();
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
  const {entry,skins,numbers,selection,classic} = model;
  const skin = skins.find(s=>s.skin===numbers[0]);
  const text = numbers.length>1 ? (!selection && numbers.length===skins.length?'全部皮肤':'已选 '+numbers.length+' 款') :
      skin ? skin.skin+' · '+(skin.skin===0?'原皮肤':skin.name) : '';
  const mode = !selection ? '' : model.mixed ? '普通 + 经典' : selection.has(entry.id) ? '普通' : '经典';
  $('hero').innerHTML = `${avatar(entry,36)}<div class="object-title"><b>${esc(entry.name)}</b>
    <small>${esc(entrySubtitle(entry))}</small></div>
    ${skin || classic ? `<button class="skin-inline-btn" id="skin" data-tip="选择皮肤">
      <span>${esc(text || '选择皮肤')}</span><small>${mode || (classic ? '含经典' : '('+skins.length+')')} ▾</small></button>` : entry.group==='champion' && model.busy?'<span class="skin-loading"></span>':''}`;
  if ($('skin')) $('skin').onclick = () => {
    const apply = ids=>enter(entry,ids,true);
    if (!classic) return chooseSkin(model,apply);
    chooseFamily({scope:entryScope(entry),classic:classic.id,signal:model.signal,
      selected:selection || new Map([[entry.id,numbers]])},apply).catch(err=>{
        if (err.name!=='AbortError') toast(err.message);
      });
  };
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

function showObjectCover({scope, lobby, numbers, signal, stamp}) {
  // 地图的音频凭据不含资料包，背景交给服务端按资料包身份复用。
  if (scope?.map > 0) return showCover(scope, signal);
  return showCover(scope?.champion && !lobby && numbers.length === 1 ? scope : null, signal, stamp);
}

function showCurrentCover() {
  if (!$('favorites').hidden) return;
  if (model.entry?.unavailable) return showCover(null);
  const track = selected?.t;
  if (!track?.version) return showObjectCover(model);
  showObjectCover({scope:track.scope,lobby:track.lobby,numbers:track.scope.skin_ids || [],signal:model.signal,stamp:track.stamp});
}

async function checkSource() {
  const m = model;
  if (m.busy || reload.disabled) return;
  reload.disabled=true;
  reload.classList.add('checking');
  try {
    if (!m.mixed && m.stamp && !m.warning && !m.lobbyWarning) {
      const {stamp} = await api('media',{...m.scope,known_stamp:m.stamp},m.signal);
      if (m.signal.aborted) return;
      if (stamp===m.stamp) {
        toast('当前来源未变化');
        return;
      }
    }
    await enter(m.entry,m.selection || m.numbers,true,'',true);
  } catch (err) {
    if (!m.signal.aborted) toast(err.message);
  } finally {
    if (model===m) {
      setTimeout(()=>{
        if (model===m) { reload.disabled=false; reload.classList.remove('checking'); }
      },1000);
    }
  }
}

function startTransition(current,initial) {
  const find=$('find');
  find.classList.toggle('loading-source',initial);
  find.classList.remove('source-wait');
  find.setAttribute('aria-busy','true');
  document.querySelector('#find .col-mid').inert = true;
  $('inspector').inert = true;
  // 快速切换保留已排好的页面。慢请求才给进度反馈。
  const timer = setTimeout(()=>find.classList.add('source-wait'),230);
  current.signal.addEventListener('abort',()=>clearTimeout(timer),{once:true});
  return () => {
    clearTimeout(timer);
    const slow = find.classList.contains('source-wait') || initial;
    find.classList.remove('loading-source','source-wait');
    find.removeAttribute('aria-busy');
    document.querySelector('#find .col-mid').inert = false;
    $('inspector').inert = false;
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    for (const id of ['hero','results','details']) {
      $(id).animate([{opacity:slow ? .42 : .78},{opacity:1}],{duration:165,easing:'ease-out'});
    }
    $('filters').animate([{backgroundPosition:'200% 0'},{backgroundPosition:'-100% 0'}],
      {duration:320,easing:'ease-out'});
  };
}

async function enter(entry, number, keep=false, mediaId='', reloading=false) {
  const initial=!$('results').childElementCount;
  controller?.abort();
  controller = new AbortController();
  const {signal} = controller;
  const scope = entryScope(entry);
  const classic = entry.group==='champion' && entries.find(e=>e.prime_alias===entry.id);
  const selection = number instanceof Map ? number : null;
  const current = {entry,scope,classic,selection,skins:[],numbers:[],tracks:[],events:[],abilities:{},group:'',tag:'',type:'ALL',
    lobbyTracks:[], raw:'', subject:'', hideShared:false, division:'',
    signal, parameters:watchParameters(signal),
    view:'events',q:'',busy:true,showEmpty:false};
  if (keep) for (const key of ['group','tag','type','view','q','showEmpty']) current[key] = model[key];
  if (reloading) for (const key of ['raw','subject','division','showFragments']) current[key]=model[key];
  if (mediaId) Object.assign(current,{view:'media',q:mediaId});
  if (selection) {
    if (!selection.has(entry.id)) scope.champion=classic.id;
    number = selection.get(scope.champion);
  }
  const previousSharing = keep && model?.scope?.champion===scope.champion ? {data:model.sharing,stamp:model.stamp} : null;
  reload.disabled=true;
  reload.classList.remove('checking');
  favoriteParameters = favoriteFocus = null;
  selected = null;
  stop(true);
  audio = null;
  model = current;
  const finishTransition=startTransition(current,initial);
  if (entry.events) showHints = entry.hint;
  category = section(entry);
  roster();
  const key=scope.champion && number===undefined && !mediaId ? entry.id : null;
  const cached=key && recentSources.get(key);
  function present() {
    recentEntries();
    $('search').value = current.q;
    $('search').placeholder = entry.group==='item' ?
      '搜装备名称、装备 ID、事件或媒体 ID' : scope.champion?'搜技能、动作、关联对象或媒体 ID':'搜分类、事件或媒体 ID';
    hero();
    refresh();
    finishTransition();
    reload.disabled=current.busy;
  }
  if (!initial && !reloading && !keep && !cached) {
    await new Promise(resolve=>setTimeout(resolve,55));
    if (signal.aborted) return;
  }
  let lobbyReady;
  try {
    if (entry.unavailable) {
      current.busy=false;
      current.view='media';
      current.warning='当前游戏目录没有这个对象，请在左侧重新选择。';
      present();
      return;
    }
    if (selection?.size===2) {
      lobbyReady = loadLobby(current,ctx.source);
      await Promise.all([readFamily(current,classic,ctx.source.label), lobbyReady]);
      if (signal.aborted) return;
      current.busy = false;
      present();
      return;
    }
    if (cached) {
      const probe=await api('media',{...cached.scope,known_stamp:cached.stamp},signal);
      if (signal.aborted) return;
      if (probe.stamp===cached.stamp) {
        Object.assign(current,cached,{busy:false,hideShared:cached.ordinary && cached.tracks.some(t=>!t.ordinary)});
        await loadLobby(current,ctx.source);
        if (signal.aborted) return;
        for (const t of current.tracks) if (t.info?.error) delete t.info;
        if (!current.events.some(e=>e.tracks.length)) current.view='media';
        rememberSource(key,current);
        present();
        return;
      }
      recentSources.delete(key);
    }
    if (scope.champion) {
      const info = await api('details',scope,signal);
      if (signal.aborted) return;
      current.skins = info.skins;
      current.abilities = info.abilities;
      const requested = Array.isArray(number)?number:[number];
      current.numbers = info.skins.map(s=>s.skin).filter(n=>requested.includes(n));
      if (number!==undefined && requested.length!==current.numbers.length) {
        current.numbers = [];
        throw new Error('当前版本皮肤名单已变化，请重新选择');
      }
      if (!current.numbers.length && info.skins.length) {
        current.numbers = [info.skins.some(s=>s.skin===0) ? 0 : info.skins[0].skin];
      }
      if (current.numbers.length) scope.skin_ids = current.numbers;
      lobbyReady = loadLobby(current,ctx.source);
    }
    const withEvents = current.view==='events' && entry.group!=='item';
    const {stamp, tracks, warnings, origin, events:readyEvents} = await api('media',{...scope,with_events:withEvents},signal);
    if (signal.aborted) return;
    const skin = current.skins.find(s=>s.skin===current.numbers[0]);
    const variant=current.numbers.length>1?'多款皮肤':skin?.skin===0?'原皮肤':skin?.name;
    const object = classic && scope.champion===classic.id ? classic.name : entry.name;
    const owner=variant?.includes(object)?variant:[object,variant].filter(Boolean).join(' · ');
    const context = [ctx.source.label,entry.hint?entry.title:object,scope.skin_ids?'皮肤 '+summary(scope.skin_ids):''].filter(Boolean).join(' · ');
    current.stamp = stamp;
    if (previousSharing?.stamp===stamp) current.sharing = previousSharing.data;
    const skinId = current.numbers[0];
    if (skinId && !current.sharing) {
      try { current.sharing = await api('skin-sharing',scope,signal); }
      catch { if (signal.aborted) return; }
      if (signal.aborted) return;
    }
    const singleSkin = current.numbers.length===1;
    const classicScope = entry.special || (classic && scope.champion===classic.id);
    const overlap = !classicScope && singleSkin && current.sharing?.overlap?.[skinId];
    const known = singleSkin && skinId && current.sharing?.independent?.[skinId];
    current.noIndependent = Array.isArray(known) && !known.length;
    if (overlap || (!classicScope && current.noIndependent)) {
      current.inherited = true;
      if (overlap) current.parentEvents = new Set(overlap.events.map(e=>JSON.stringify(e)));
    }
    current.tracks = tracks.map(t=>({...t, base:!classicScope && t.base, origin:t.origin ?? origin, context,object,owner,scope,stamp,events:[],
      partial:!!overlap, inherited:current.inherited && (!overlap || overlap.paths.some(p=>t.source.endsWith('/'+p))),
      skins:t.skins?.filter(n=>current.numbers.includes(n)),
      key:JSON.stringify([scope,stamp,t.id,t.source])}));
    current.warning = warnings?.length ? warnings[0] : '';
    current.ordinary = current.tracks.some(t=>t.ordinary);
    current.hasBase = current.numbers.some(Boolean) && current.tracks.some(t=>t.base);
    current.hideShared = !selection && !mediaId && !current.noIndependent &&
      (!current.ordinary || current.tracks.some(t=>!t.ordinary)) && (current.ordinary || !!current.inherited ||
      (current.hasBase && !current.numbers.includes(0) && ctx.settings.hide_base!==false));
    await lobbyReady;
    if (signal.aborted) return;
    if (entry.group==='item' && (equipment?.stamp!==stamp || !entry.events)) {
      try { await loadItems(current,signal); }
      catch (err) { if (signal.aborted) return; current.warning = err.message; }
    }
    if (signal.aborted) return;
    const item = entry.events && entries.find(e=>e.id===entry.id);
    if (entry.events && (!item || equipment?.stamp!==stamp)) throw new Error('当前来源无法确认此装备，请重新选择');
    if (!entry.events && current.view==='media' && current.tracks.length) present();
    const links = readyEvents ? {stamp,events:readyEvents} : await api('relations',scope,signal);
    if (signal.aborted) return;
    if (links.stamp !== stamp) throw new Error('来源在查询期间发生变化，请刷新');
    if (links.warnings?.length) current.warning ||= links.warnings[0];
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
    if (![current.tracks,current.lobbyTracks].some(rows=>rows.some(t=>t.type===current.type))) current.type='ALL';
  } catch (err) {
    if (signal.aborted) return;
    current.warning = err.message;
    if (entry.events) current.tracks = [];
    if (current.tracks.length) current.view = 'media';
  }
  await lobbyReady;
  if (signal.aborted) return;
  current.busy = false;
  rememberSource(key,current);
  reload.disabled=false;
  // 关联信息稍后到达时，保持已在浏览的媒体列表、滚动位置和播放控件。
  if (current.empty && current.view==='media' && list.length && !current.q && $('media-loading') && !current.warning) {
    $('media-loading').remove();
    renderFilters($('filters'),current,refresh,ctx);
    if ($('favorites').hidden) inspect();
  } else present();
}

function refresh({restore,offset=0}={}) {
  const m = model;
  const before = m.filters;
  const previous = selected;
  const review = !!m.review;
  document.querySelector('#find .mid-hero-hd').hidden = review;
  if (review) {
    list = selectionGroups(chosen);
  } else {
    if (m.mixed) syncFamilyChoices(m.tracks, chosen);
    const present = Object.entries(types).filter(([k]) => k === 'ALL' || m.tracks.some(t=>t.type===k) || m.lobbyTracks.some(t=>t.type===k));
    updateSegments($('views'),Object.entries(names),m.view,'view');
    $('types').hidden = present.length < 3 && !present.some(([k])=>k==='MUS');
    updateSegments($('types'),present,m.type,'type');
    list = m.busy && m.view==='events' ? [] : renderFilters($('filters'),m,refresh,ctx);
    if (m.view === 'events') orderEvents(list);
  }
  rows = [];
  for (const group of list) {
    group.start = rows.length;
    for (const t of group.list) rows.push({t,e:group.e,index:rows.length});
  }
  const target = restore && !restore.changed ? restore.selected : previous;
  const keep = target && !favoriteFocus && (restore?.changed || audio?.playing || audio?.loading || audio?.progress);
  selected = target && (rows.find(row => row.t.key===target.t.key && row.e===target.e) ||
    rows.find(row => row.t.key===target.t.key));
  if (!selected) {
    // 同一位置可以从单皮肤与多皮肤进入。保留已打开的试听流，定位到另一范围内的同一条。
    const alias = target?.t.position && rows.find(row=>row.t.position===target.t.position);
    selected = keep ? {...target,index:alias?.index ?? -1} : alias || rows.find(row=>!row.t.issue);
  }
  m.available = available(rows);
  const count = new Set(rows.map(r=>choice(r.t))).size;
  const hidden = !review && m.hideShared
    ? Math.max(0,new Set(groups({...m, hideShared:false}).flatMap(g=>g.list.map(choice))).size - count)
    : 0;
  const events = list.filter(g=>g.e).length;
  $('result-summary').innerHTML = review
    ? `<b>已选清单 · ${chosen.size} 条</b>`
    : (events?events+' 个事件 · ':'')+count+(m.mixed?' 份音频':' 个媒体位置')+
      (hidden?' · 已隐藏 '+hidden+' 条共享':'')+
      (m.busy?'<span id="media-loading" aria-label="正在关联事件"></span>':'');
  m.offset = offset;
  renderSelection();
  m.parameters.reset();
  m.empty = {
    message: review ? '清单已空。可以撤销选择或返回查找。' : m.busy ? '' :
      m.view==='events' && !m.events.length ? '没有可用事件关系，请切换到按媒体浏览。' :
      hidden ? (m.noIndependent ? '这款皮肤没有独立音频。' : '当前匹配的声音均为共用音频。') :
      '当前筛选没有命中，换个关键词或清除筛选。',
    reveal: !m.busy && hidden>0
  };
  drawResults();
  m.filters = JSON.stringify([m.view,m.type,m.group,m.tag,m.subject,m.raw,m.division,m.hideShared,m.showEmpty,review,m.showFragments]);
  if (before && before !== m.filters) {
    revealChange($('results'));
    revealChange($('filters'));
  }
  if ($('favorites').hidden) {
    if (selected && previous?.t===selected.t && previous.e===selected.e) {
      position();
      renderExport();
      model.parameters.select(selected.t);
    } else inspect();
  }
}

function drawResults() {
  if (!model?.empty) return;
  renderResults({
    list,rows,offset:model.offset,review:!!model.review,selected,chosen,playing:audio?.playing && !favoriteFocus ? audio.key : null,
    multi:!model.review && model.numbers.length>1,hideBase:!model.review && model.hasBase,dense:ctx.settings.dense,
    parameters:model.parameters,label:trackTitle,eventLabel:chosenLabel,isFavorite,
  },model.empty);
}

window.addEventListener('density',drawResults);

function trackTitle(row, index) {
  const {t,e} = row;
  if (t.title) return t.title;
  const group = e?.label || e?.category || basename(t.source).replace(/_audio\w*\.(bnk|wpk)$/i,'');
  return group + (e ? ' · '+types[t.type]+' #'+(index+1) : ' · '+t.id);
}

function favoriteTrack(row) {
  const {t,e}=row;
  if (t.preferred || t.version) return t;
  const event=e || t.events?.[0];
  return {...t, title:trackTitle(row,e ? e.tracks.indexOf(t) : 0),
    version:ctx.source.label, object:t.object || (model.classic && t.scope.champion===model.classic.id ? model.classic.name : model.entry.name), preferred:event?.name,
    group:event?.group, tag:event?.tag, category:event?.category, event:event?.label};
}

function deliverFavorites(tracks) {
  if (tracks.length) ctx.deliver(tracks,ctx.settings.format,true,true);
}

function onAudio(state) {
  const changed=audio?.playing!==state.playing || state.key!==audio?.key;
  audio=state;
  if (focused()?.t.key!==state.key) return;
  if (model.review && !favoriteFocus && state.playing && model.review.selected?.t.key!==state.key) {
    model.review.changed = true;
  }
  if(changed) {
    highlightFavorite(state.key,state.playing);
    drawResults();
  }
  (favoriteParameters || model.parameters).played(state);
}

function position() {
  const row = focused();
  const length = favoriteFocus ? favoriteRows.length : rows.length;
  $('position').textContent = row?.index<0?'不在当前结果':row ? `${favoriteFocus?'媒体库 · ':''}第 ${row.index+1} / ${length} 行` : '';
}

function inspect() {
  const row = focused();
  const track = row?.t;
  const e = row?.e;
  renderExport();
  position();
  showCurrentCover();
  if (!track) {
    stop();
    $('details').innerHTML = !$('favorites').hidden ? '<p class="empty">选择已保存的声音，查看来源和试听。</p>' :
      model.busy?'':'<p class="empty">选择一条音频，查看来源和试听。</p>';
    return;
  }
  const kv = (k,v,mono=false) => `<div class="kv"><div class="kv-k">${k}</div><div class="${mono?'mono':''}">${esc(v)}</div></div>`;
  $('details').innerHTML = `<div class="info-card">
    ${e?.subjects?.length?kv('关联对象',e.subjects.map(s=>s.kind==='特定皮肤'?[s.name+' #'+s.number,...s.series].join(' · '):s.name).join('、')):''}
    ${e ? kv('原始事件名',e.name,true)+kv('原始分类',e.category,true) : track.preferred?kv('原始事件名',track.preferred,true)+(track.category?kv('原始分类',track.category,true):''):''}
    ${kv(track.lobby?'英雄 ID / 大小':'媒体 ID / 大小',track.id+' · '+size(track.bytes),true)}
    ${track.lobby?kv('大厅原件',track.title+' · 来源英雄 '+track.asset_id):''}
    <div class="kv"><div class="kv-k">音频参数</div><div class="mono" id="specs"></div></div>
    ${track.skins?.length && (track.scope.skin_ids?.length>1 || model.mixed)?kv('本次选择中的声明皮肤',track.skins.join('、')):''}
    ${kv('取自',versionLabel(track.context))}
    ${track.saved_at?kv('保存时间',new Date(track.saved_at).toLocaleString('zh-CN',{hour12:false})):''}
    <details><summary>查看来源</summary>${versionLabel(track.context)!==track.context?kv('完整来源',track.context):''}${kv('文件',track.source,true)}
    ${track.scope.champion && !track.scope.library && !track.lobby?'<button class="btn btn-sec btn-xs" id="owner">核对皮肤归属</button>':''}</details>
    ${track.events?.length ? `<details><summary>关联事件（${track.events.length}）</summary>
      ${track.events.map(ev=>`<p class="mono">${esc(ev.name)}<br>${esc(ev.category)}</p>`).join('')}</details>`:''}
    ${e ? `<details><summary>解析依据</summary><div class="mono">${esc([e.slot && '技能标记 '+e.slot,
      '事件哈希 '+e.hash,'动作 '+ (e.actions||[]).map(a=>'0x'+a.toString(16)).join(', '),
      '播放关系 '+(e.play_status || e.status),describeEvent(e)].filter(Boolean).join(' · '))}</div></details>`:''}
    </div>`;
  (favoriteParameters || model.parameters).select(track);
  if ($('owner')) $('owner').onclick = async event => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const owners = await api('ownership',track.scope);
      const owner = owners.find(o=>track.source.endsWith('/'+o.path));
      button.replaceWith(owner? '归属 '+owner.owner+' · 声明 '+owner.declared_by.join('、') : '该来源没有可核实的归属记录');
    } catch (err) { button.disabled = false; toast(err.message); }
  };
  mountPlayer($('player'), favoriteFocus?track:favoriteTrack(row),onAudio,toast);
}

export function showFavorites(open) {
  const switching = open === $('favorites').hidden;
  $('favorites').hidden = !open;
  $('find').classList.toggle('show-favorites',open);
  if (switching && model) {
    if (open) {
      model.parameters.select(null);
      $('inspector').inert=false;
      showCover(null);
    } else {
      favoriteParameters?.reset();
      favoriteParameters = favoriteFocus = null;
    }
    inspect();
  }
  const loaded=refreshLibrary(open && switching);
  if (open) highlightFavorite(focused()?.t.key,audio?.playing);
  renderExport();
  return loaded;
}

function selectFavorite(row,play) {
  model.parameters.select(null);
  favoriteFocus=row;
  favoriteParameters = model.favoriteParameters ??= watchParameters(model.signal);
  inspect();
  revealFavorite(row.index);
  if (play) toggle();
}

function select(row, play) {
  if (!row || row.t.issue) return;
  if (model.review) model.review.changed = true;
  if (play && selected?.index===row.index && selected.t.key!==row.t.key && audio?.key===selected.t.key) {
    return toggle();
  }
  selected = row;
  drawResults();
  reveal(row.index);
  inspect();
  if (play) toggle();
}

async function step(delta,play,automatic=false,mode='once') {
  const favorites=!!favoriteFocus || (!automatic && !$('favorites').hidden);
  const queue=favorites ? favoriteRows : rows;
  const current=focused();
  const index=favorites ? queue.findIndex(row=>row.t.key===current?.t.key) : current?.index ?? -1;
  if (!queue.length || (automatic && index<0)) return;
  if (favorites && mode!=='random' && index>=0 && (index+delta<0 || index+delta>=queue.length)) {
    if (await turnPage(delta,play,!automatic || mode!=='continuous')) return;
  }
  if (mode==='random' && queue.length>1) {
    const start=Math.floor(Math.random()*(queue.length-1))+1;
    for (let i=0;i<queue.length;i++) {
      const candidate=queue[(Math.max(0,index)+start+i)%queue.length];
      if (!candidate.t.issue && candidate.t.key!==current?.t.key) {
        return (favorites ? selectFavorite : select)(candidate,play);
      }
    }
  }
  for(let i=1;i<=queue.length;i++){
    const pos = (index < 0 && delta < 0 ? queue.length : index) + i*delta;
    if(automatic && mode==='continuous' && pos>=queue.length) return;
    const next = queue[(pos+queue.length)%queue.length];
    if (next && !next.t.issue) {
      if (next!==current || !audio?.playing) (favorites ? selectFavorite : select)(next,play);
      return;
    }
  }
}

setNavigation({step, isFavorite, toggleFavorite, locate(){
  if (favoriteFocus) {
    $('library-source').click();
    revealFavorite(favoriteFocus.index);
    return;
  }
  if (!$('favorites').hidden) $('game-source').click();
  if (!selected) return;
  if (selected.index<0 && model.review) {
    if (!chosen.has(choice(selected.t))) return toast('当前声音不在已选清单中');
  } else if (selected.index<0 && chosen.has(choice(selected.t))) {
    review();
  } else if (selected.index<0) {
    if (selected.t.scope.client!==model.scope.client || selected.t.scope.champion!==model.scope.champion || selected.t.scope.map!==model.scope.map) {
      return toast('当前声音来自其他对象，请重新选择该对象');
    }
    Object.assign(model,{q:'',group:'',tag:'',subject:'',type:'ALL',division:'',raw:'',hideShared:false,showFragments:true});
    model.view=selected.e?'events':'media';
    $('search').value='';
    refresh();
  }
  requestAnimationFrame(()=>{if(selected)reveal(selected.index)});
}});

function checkpoint() {
  history.push([...chosen.values()]);
  if (history.length>12) history.shift();
}

function chosenLabel(tracks) {
  const enabled = new Set(tracks.filter(t=>!t.issue).map(choice));
  let count = 0;
  for (const key of enabled) if (chosen.has(key)) count++;
  return (count===enabled.size?'✓ ':count?count+'/':'＋ ')+enabled.size+' 条';
}

function remember(t,e) {
  if (chosen.has(choice(t))) return;
  const item = selectedTrack(favoriteTrack({t,e}));
  chosen.set(choice(item),item);
}

function renderExport() {
  const library = !$('favorites').hidden;
  const count = library ? favoriteSelectionCount() : chosen.size;
  const t = library ? favoriteFocus?.t : model?.review && !count ? null : selected?.t;
  const scope = count
    ? library ? '已选 '+count+' 条' : model.review ? '已选清单 · '+count+' 条'
      : `<button class="export-scope review" data-action="review">已勾选 ${count} 条 · 查看清单 ›</button>`
    : t ? '当前音频 · '+esc(t.title || 'ID '+t.id) : library ? '勾选多条声音可以一起导出' : '未选择音频';
  $('actions').innerHTML = `<div class="export-scope">${scope}</div>
    <button class="btn btn-primary" data-action="${library?'export-favorites':'export'}" data-export-count="${count || (t?1:0)}" ${count || t?'':'disabled'}>
      ${count?'导出所选 '+count+' 条':'导出当前音频'}…</button>`;
  ctx.syncExport?.();
}

function renderSelection() {
  const {available:pool,review,scope,stamp} = model;
  const count = pool.filter(({t})=>chosen.has(choice(t))).length;
  const box = $('select-results');
  box.checked = count>0 && count===pool.length;
  box.indeterminate = count>0 && count<pool.length;
  box.disabled = !pool.length;
  box.parentElement.hidden = !!review;
  $('select-label').textContent = (box.checked?'取消':'全选')+'结果'+(count?' · 已选 '+count:'');
  const bar = $('selection-bar');
  const toggle = $('chosen-only');
  toggle.setAttribute('aria-pressed',String(!!review));
  toggle.textContent = review?'← 返回查找':'仅看已选 '+chosen.size;
  toggle.title = review?'返回上一次的查找结果':'查看跨英雄、皮肤和地图的完整已选清单';
  box.title='当前筛选结果中已选 '+count+' / '+pool.length+' 条';
  toggle.disabled = !chosen.size && !review;
  reload.hidden = !!review;
  bar.querySelector('[data-action=clear]').disabled = !chosen.size;
  bar.querySelector('[data-action=undo]').disabled = !history.length;
  const changed = stamp && [...chosen.values()].some(t =>
    t.scope.client===scope.client && t.scope.locale===scope.locale && t.scope.champion===scope.champion &&
    t.scope.map===scope.map && t.stamp!==stamp);
  const warning = [!review && model.warning, !review && model.lobbyWarning,
    changed && '部分已选声音的来源已变化，请在清单中移除并重新勾选。'].filter(Boolean).join(' · ');
  $('warning').hidden = !warning;
  $('warning').textContent = warning;
}

const scrollPosition = () => $('results').querySelector('.sound-scroll')?.scrollTop || 0;

function selectionChanged() {
  if (model.review) return refresh({offset:scrollPosition()});
  if (model.mixed) {
    syncFamilyChoices(model.tracks,chosen);
    model.available = available(rows);
  }
  renderSelection();
  renderExport();
  drawResults();
}

// 清单只替换中栏，查找范围、筛选和已有播放流都留在原处。
function review() {
  const restore = model.review;
  model.review = restore ? null : {selected,offset:scrollPosition()};
  refresh({restore,offset:restore?.offset});
}

function toggleGroup(tracks,e) {
  const live = available(tracks.map(t=>({t,e})));
  if (!live.length) return;
  checkpoint();
  const removing = live.every(({t})=>chosen.has(choice(t)));
  for (const {t} of live) {
    if (removing) chosen.delete(choice(t));
    else remember(t,e);
  }
  selectionChanged();
}

$('roster-search').oninput = () => { roster(); $('roster').scrollTop = 0; };
$('locate').onclick = locate;
$('roster-search').addEventListener('keydown', e => {
  if (e.key==='Enter' && !$('locate').hidden) locate();
});
$('search').oninput = e => {
  model.q = e.target.value;
  const term = model.q.trim();
  if (/^id[:：]/i.test(term) || (/^\d+$/.test(term) &&
      model.tracks.some(t=>String(t.id)===term && !t.events.length) &&
      !model.events.some(e=>e.words.includes(term)))) model.view = 'media';
  refresh();
};
function exportTrack({t,e}) {
  return {...t,preferred:e?.name || t.preferred || t.events?.[0]?.name};
}
function exportOne(row) {
  ctx.deliver([exportTrack(row)],ctx.settings.format);
}

$('find').addEventListener('contextmenu', event => {
  const target = event.target.closest('.sound-row,.favorite-row');
  if (!target) return;
  const library = target.classList.contains('favorite-row');
  const box = target.querySelector('input[type=checkbox]');
  const index = library ? box.dataset.choose : target.dataset.sound;
  if (library && box.disabled) return;
  const row = (library ? favoriteRows : rows)[index];
  if (!row) return;
  const {t,e} = row;
  const current = audio?.key === t.key || (!library && selected?.index===row.index && audio?.key===selected.t.key);
  // 虚拟行和库内分页都可能复用同一行号。操作时仍须指向打开菜单的那一条。
  const guarded = action => () => {
    if (!target.isConnected || (library ? favoriteRows : rows)[index] !== row) return;
    action();
  };
  const quickCount = box.checked ? (library ? favoriteSelectionCount() : chosen.size) : 1;
  openTrackMenu({
    x:event.clientX, y:event.clientY, target, id:t.id, lobby:!!t.lobby,
    canExport:ctx.allowed(1), singleSave:ctx.blocked(),
    names:e ? [e.name] : t.preferred ? [t.preferred] : [...new Set(t.events?.map(ev=>ev.name))],
    checked:box.checked, favorite:isFavorite(t), playable:!t.issue,
    playing:current && audio.playing, loading:current && audio.loading,
    play:guarded(()=> (library ? selectFavorite : select)(row,true)),
    choose:guarded(()=>box.click()),
    collect:guarded(()=>toggleFavorite(library ? t : favoriteTrack(row))),
    quickCount,
    quickWav:guarded(()=>{
      const tracks = quickCount > 1 ? (library ? favoriteSelection() : [...chosen.values()]) : [library ? t : exportTrack(row)];
      if (tracks.length !== quickCount) return toast('勾选已变化，请重新选择');
      ctx.quickWav(tracks);
    }),
    deliver:guarded(()=>library ? deliverFavorites([t]) : exportOne(row)),
  });
});
$('find').onclick = event => {
  if (event.target.closest('#favorites')) return;
  const el = event.target.closest('button');
  const d = el?.dataset || {};
  const row = event.target.closest('[data-sound]');
  if (row) {
    const r = rows[row.dataset.sound];
    if (!r || r.t.issue) return;
    if (d.action==='favorite') return toggleFavorite(favoriteTrack(r));
    if (d.action==='remove-choice' || event.target.tagName === 'INPUT') {
      checkpoint();
      const key = choice(r.t);
      if (chosen.has(key)) chosen.delete(key); else remember(r.t,r.e);
      selectionChanged();
    }
    else select(r,true);
  } else if (d.items) {
    showHints = d.items==='hint';
    roster();
    $('roster').scrollTop = 0;
  } else if (d.entry || d.cat) {
    const revealEntry = d.entry && ($('roster-search').value || el.closest('#recent'));
    $('roster-search').value = '';
    if (d.cat===category) {
      if (model.review) review();
      return roster();
    }
    if (d.cat==='item') showHints = false;
    const next=entries.find(e=>d.cat ? section(e)===d.cat : e.id===d.entry);
    if (next===model.entry && !model.warning && !favoriteFocus) {
      if (model.review) review();
      roster();
    }
    else enter(next);
    if (revealEntry) $('roster').querySelector('.roster-item.active')?.scrollIntoView({block:'nearest'});
  } else if (d.letter) jumpLetter(d.letter);
  else if ('view' in d || 'type' in d) {
    const key = 'view' in d ? 'view' : 'type';
    if (d.type==='MUS') Object.assign(model,{group:'',tag:'',raw:'',subject:''});
    else if (model[key] === d[key]) return;
    model[key] = d[key];
    refresh();
  } else if ('event' in d) {
    const group = list[Number(d.event)];
    toggleGroup(group.list,group.e);
  } else if (d.action==='export-favorites') {
    const items = favoriteSelection();
    deliverFavorites(items.length ? items : favoriteFocus ? [favoriteFocus.t] : []);
  } else if (d.action==='export') {
    if (chosen.size) ctx.deliver([...chosen.values()],ctx.settings.format,true);
    else if (focused()) exportOne(focused());
  } else if (d.action==='reveal') {
    model.hideShared = false;
    refresh();
  }
  else if (d.action === 'review') review();
  else if (d.action === 'reload') checkSource();
  else if (d.action==='undo' && history.length) {
    chosen.clear();
    for (const t of history.pop()) chosen.set(choice(t),t);
    selectionChanged();
  }
  else if (d.action === 'clear' && chosen.size) {
    checkpoint();
    chosen.clear();
    selectionChanged();
  }
};

$('chosen-only').onclick = review;
$('select-results').onchange = event => {
  checkpoint();
  for (const {t,e} of model.available) {
    const key = choice(t);
    if (event.target.checked) { if (!chosen.has(key)) remember(t,e); }
    else chosen.delete(key);
  }
  selectionChanged();
};

window.addEventListener('preferences', () => {
  if (focused()?.t) inspect();
  if (!model?.empty) return;
  recentEntries();
  const value = model.ordinary || model.inherited ? model.hideShared : Boolean(ctx.settings.hide_base && !model.numbers.includes(0) && model.hasBase);
  if (value !== model.hideShared) {
    model.hideShared = value;
    refresh();
  }
});
document.addEventListener('keydown', event => {
  if ($('find').hidden || $('inspector').inert || document.querySelector('dialog[open]') || event.target.closest('#filters,.toc,#player') || event.ctrlKey || event.altKey ||
      event.target.closest('input,select,textarea,[contenteditable]')) return;
  if (event.key === ' ' && focused() && !event.target.closest('button')) {
    event.preventDefault();
    toggle();
  }
  if (!['ArrowDown','ArrowUp'].includes(event.key)) return;
  event.preventDefault();
  skip(event.key==='ArrowDown'?1:-1);
});
