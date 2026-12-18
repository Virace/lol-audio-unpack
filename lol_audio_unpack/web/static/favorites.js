import { $, api, avatar, esc, modal, observePortraits, toast } from './common.js';
import { types } from './catalog.js';
import { libraryQuery } from './sound-query.js';
import { initials } from './initials.js';
import { heroKeywords, entryMatcher } from './hero-search.js';
import { settings, versionLabel } from './preferences.js';
import { followPlayback } from './player.js';
import { revealChange, updateSegments, overlayScroll } from './interaction.js';
import './favorites.css';

// 收藏跨客户端和版本共用。目录只改变可见行，试听和导出使用入库时的版本。
let tracks = new Map();
const chosen = new Map();
const pending = new Map();
let play, changed, deliver, currentKey, playing;
let order = 'hero', section = '';
let view = 'all', version = '', locale = '', page = 0, pages = 0, versions = [];
let request, searchDelay, refreshDelay, selectionRequest;
let mode = '', tag = '', kind = 'ALL', group = '', skins = [], targets = [], total = 0;
let incoming, focusTarget = false;
$('library-filters').innerHTML = `
  <select id="library-version" class="input" aria-label="游戏版本"><option value="">全部游戏版本</option></select>
  <select id="library-language" class="input" aria-label="音频语言"><option value="">全部语言</option></select>`;
const roster = $('favorite-sections');
const rail = $('library-alphabet');
overlayScroll(roster);
const byLocation = new Map();
export let favoriteRows = [];

// 旧收藏保留当初的查询范围。库内同一条原件以自动版本、对象和实际位置匹配。
function locationKey(t, identity=t.scope.library) {
  const s = t.scope;
  if (!identity) return t.key;
  return JSON.stringify([identity, s.champion?.toLowerCase() ?? 'map-'+s.map, t.id, t.source]);
}

function indexFavorites() {
  byLocation.clear();
  for (const t of tracks.values()) {
    byLocation.set(locationKey(t),t);
    if (t.origin) byLocation.set(locationKey(t,t.origin),t);
  }
  if ($('starred-count')) $('starred-count').textContent = tracks.size.toLocaleString();
}

export function setFavorites(items) {
  tracks = new Map(items.map(t => [t.key, t]));
  indexFavorites();
  if (view === 'starred') renderFavorites();
  changed?.();
}

export async function archiveFavorites() {
  const legacy = [...tracks.values()].filter(t => !t.scope.library);
  if (!legacy.length) return;
  let failed = 0;
  for (const t of legacy) {
    try {
      const saved = await api('archive-favorite', {key:t.key});
      if (saved && tracks.get(t.key) === t) t.scope=saved.scope;
    } catch { failed++; }
  }
  indexFavorites();
  if (view === 'starred') renderFavorites();
  else if (legacy.length > failed) refreshLibrary();
  if (failed) toast(failed+' 条旧收藏未能入库，已保留原记录。请检查客户端和存储位置。');
}

export function openFavorites(select, onChange, onDeliver, openStorage) {
  play = select;
  changed = onChange;
  deliver = onDeliver;
  $('library-storage').onclick=()=>storageUsage(openStorage);
}

function matchingFavorite(t) {
  return tracks.get(t.key) || byLocation.get(locationKey(t)) ||
    (t.origin && byLocation.get(locationKey(t,t.origin)));
}

export function isFavorite(track) {
  return !!matchingFavorite(track);
}

export async function toggleFavorite(track) {
  const original = matchingFavorite(track) || track;
  const {key, scope, stamp, id, source, owner, context, type, title, bytes, lobby, asset_id,
    origin, preferred, version, object, category, group, tag, event} = original;
  if (pending.has(key)) return pending.get(key);
  // 播放器对象含事件图的循环引用，不能直接序列化。
  const favorite = {key, scope, stamp, id, source, owner, context, type, title, bytes, lobby, asset_id,
    origin, preferred, version, object, category, group, tag, event};
  const active = !tracks.has(key);
  const task = api('profile-update', {favorite, active}).then(result => {
    if (active && !result.favorite?.scope.library) {
      toast('当前服务未支持收藏入库，请重启 lau-web。');
      return false;
    }
    if (active) tracks = new Map([[key, result.favorite], ...tracks]);
    else {
      tracks.delete(key);
      if (view === 'starred') chosen.delete(locationKey(original));
    }
    indexFavorites();
    if (view === 'starred') renderFavorites();
    else drawRows();
    changed?.();
    return active;
  }, error => {
    toast('收藏更新失败：' + error.message);
    return tracks.has(key);
  }).finally(() => pending.delete(key));
  pending.set(key, task);
  return task;
}

export function favoriteSelectionCount() {
  return chosen.size;
}

export function favoriteSelection() {
  return [...chosen.values()];
}

let releaseProgress;
export function highlightFavorite(key, active) {
  currentKey = key;
  playing = active;
  const list = $('favorite-list');
  const index = favoriteRows.findIndex(row => row.t.key === key);
  const row = list.children[index];
  releaseProgress?.();
  releaseProgress = row ? followPlayback(row, key) : null;
  const old = list.querySelector('.current');
  if (old && old !== row) {
    old.classList.remove('current');
    old.querySelector('.favorite-icon').textContent = '▶';
  }
  if (row) {
    row.classList.add('current');
    row.querySelector('.favorite-icon').textContent = active ? 'Ⅱ' : '▶';
  }
}

export function revealFavorite(index) {
  if (index < 0 && tracks.has(currentKey) && view==='starred') {
    resetFilters();
    index = favoriteRows.findIndex(row => row.t.key === currentKey);
  }
  $('favorite-list').children[index]?.scrollIntoView({block:'nearest'});
}

function directoryKey(t) {
  if (order === 'hero') return t.scope.champion ? 'hero:' + t.scope.champion.toLowerCase() : t.object || '其他';
  if (t.lobby) return '大厅';
  return [...new Set([t.group,t.tag].filter(Boolean))].join(' · ') || t.event || t.preferred || '未关联事件';
}

function rowHTML({t,index}) {
  const skins = t.scope.skin_ids;
  const owner = t.owner || t.object || t.scope.champion || '未知对象';
  const skinLabel = skins?.length > 4 ? skins.slice(0,3).join('、') + ' 等 ' + skins.length + ' 款' : skins?.join('、');
  const source = skins?.length > 1 ? owner + ' · ' + skinLabel : owner;
  const title = t.event && t.title?.startsWith(t.event + ' · ') ? t.title.slice(t.event.length + 3)
    : t.title || t.event || types[t.type] || '音频';
  const event = t.event || t.preferred || (t.lobby ? '大厅' : '未关联事件');
  const original = t.preferred === event ? t.category : t.preferred;
  const caption = title===types[t.type] ? '' : title;
  const description = esc([source, event, caption, t.id].filter(Boolean).join(' · '));
  const favorite = isFavorite(t);
  const action = favorite ? '取消收藏' : '加入收藏';
  const time = $('library-sort').value==='recent' && view!=='starred' ? '<small>'+ (t.saved_at ? new Date(t.saved_at).toLocaleString('zh-CN',{hour12:false}) : '旧记录 · 时间未知')+'</small>' : '';
  return `<div class="favorite-row">
    <input type="checkbox" data-choose="${index}" aria-label="勾选 ${description}" ${chosen.has(locationKey(t))?'checked':''} ${t.issue?'disabled':''}>
    <button class="favorite-play" data-play="${index}" aria-label="试听 ${description}" ${t.issue?'disabled':''}>
      <span aria-hidden="true" class="favorite-icon">▶</span>
      <span class="saved-sound"><span class="event-kind">${esc(types[t.type] || '音频')}</span><small>ID ${esc(t.id)}</small></span>
      <span class="saved-event"><b>${esc([event,caption].filter(Boolean).join(' · '))}</b>${original ? `<small title="${esc(original)}">${esc(original)}</small>` : ''}</span>
      <span class="saved-source" title="${esc(t.context || source)}">${esc(source)}<small>${esc(versionLabel(t.version || t.context) || t.scope.locale)}</small>${time}${t.scope.library?'':'<small>尚未入库</small>'}</span>
    </button>
    <button data-forget="${index}" aria-pressed="${favorite}" data-tip="${action}" aria-label="${action} ${description}">${favorite?'♥':'♡'}</button>
  </div>`;
}

function updateSelection() {
  const visible = new Set(favoriteRows.filter(({t})=>!t.issue).map(({t}) => locationKey(t)));
  const count = [...visible].filter(key => chosen.has(key)).length;
  const hidden = chosen.size - count;
  const all = $('favorite-all');
  all.disabled = !visible.size;
  all.checked = !!count && count === visible.size;
  all.indeterminate = count > 0 && !all.checked;
  $('favorite-clear').disabled = !chosen.size;
  $('favorite-export').disabled = !chosen.size;
  $('favorite-export').dataset.exportCount = chosen.size;
  window.dispatchEvent(new Event('export-selection'));
  $('favorite-selected').textContent = chosen.size ? '已选 ' + chosen.size.toLocaleString() + ' 条' : '';
  $('favorite-selected').title = hidden ? hidden.toLocaleString() + ' 条未在本页显示' : '';
}

function drawDirectory(matches, labels) {
  const counts = new Map();
  if (group && !labels.has(group)) group = '';
  if (group) counts.set(group, 0);
  for (const t of matches) {
    const label = directoryKey(t);
    counts.set(label, (counts.get(label) || 0) + 1);
  }
  const names = [...counts.keys()].sort((a,b) => labels.get(a).localeCompare(labels.get(b),'zh-CN',{numeric:true}));
  $('favorite-group').innerHTML = ['',...names].map(key =>
    `<option value="${esc(key)}">${esc(labels.get(key) || '全部收藏')} (${key ? counts.get(key) : matches.length})</option>`).join('');
  $('favorite-group').value = group;
}

function renderFavorites() {
  const terms = libraryQuery($('favorite-search').value);
  // 不同语言的同一英雄共用一组，保留每条记录的原始显示名。
  const labels = new Map();
  for (const t of tracks.values()) {
    const key = directoryKey(t);
    if (order === 'hero' && t.scope.champion) {
      if (!labels.has(key) || t.scope.locale === 'zh_CN') labels.set(key, t.object || t.scope.champion);
    } else labels.set(key, key);
  }
  const members = new Set(versions.filter(v=>versionKey(v)===version).map(v=>v.id));
  const matches = [...tracks.values()].filter(t => {
    if ((version && !members.has(t.scope.library)) || (locale && t.scope.locale!==locale)) return false;
    if (kind !== 'ALL' && t.type !== kind) return false;
    if (tag && (t.lobby ? '大厅' : t.tag) !== tag) return false;
    if (!terms.length) return true;
    const slot = /^[PQWER]$/.test(t.tag) ? t.tag+'技能' : '';
    const text = [slot,t.version,t.context,t.object,t.owner,t.title,t.event,t.preferred,t.id,t.group,t.tag,
      labels.get(directoryKey(t)),t.scope.champion,heroKeywords(t.scope.champion),t.scope.locale,t.category,types[t.type]].join(' ').toLowerCase();
    return terms.every(term => {
      const id = term.match(/^id:(\d+)$/) || (terms.length===1 && term.match(/^(\d+)$/));
      return id ? t.id===Number(id[1]) : text.includes(term);
    });
  });
  drawDirectory(matches,labels);
  // 只记录过游戏位置的旧收藏，等连接游戏后再补存，离线页不回查游戏。
  favoriteRows = matches.filter(t => !group || directoryKey(t) === group).map((t,index) => ({
    t:t.scope.library ? t : {...t, issue:'尚未入库，请连接游戏目录后补存'}, index
  }));
  $('favorite-count').textContent = favoriteRows.length + ' 条收藏';
  drawRows();
}

function drawRows() {
  const list = $('favorite-list');
  const directory = JSON.stringify([view,section,order,group,version,locale,page]);
  if (list.dataset.directory !== directory) revealChange(list);
  list.dataset.directory = directory;
  $('favorite-list').innerHTML = favoriteRows.map(rowHTML).join('') ||
    (section || version || locale || mode || tag || group || kind!=='ALL' || $('favorite-search').value.trim() ?
      `<p class="empty">${section && !targets.some(t=>t.id===section) ? '当前范围尚未保存这个对象的声音' : '没有匹配的声音'} <button class="btn btn-sec btn-xs" data-reset>清除筛选</button></p>` :
      view==='starred' ? '<p class="empty">点声音列表或播放器上的爱心，收藏想留用的声音。</p>' :
      '<div class="empty"><b>这里还没有保存的声音</b><p>收藏或导出后，可以在这里找回原件。<br>想保留整套声音，在批量处理中选择“保存到媒体库”。</p></div>');
  highlightFavorite(currentKey, playing);
  updateSelection();
}

$('favorite-search').oninput = () => filterChanged(true);
$('favorite-order').onchange = e => { order = e.target.value; group = ''; filterChanged(); };
$('favorite-group').onchange = e => { group = e.target.value; filterChanged(); };
$('library-sort').onchange = () => filterChanged();
$('library-skin').onchange = e => { skins = e.target.value ? e.target.value.split(',').map(Number) : []; filterChanged(); };
$('library-types').onclick = e => {
  const next = e.target.closest('[data-kind]')?.dataset.kind;
  if (!next || next===kind) return;
  kind = next;
  filterChanged();
};
$('library-tags').onclick = e => {
  const next = e.target.closest('[data-tag]')?.dataset.tag;
  if (next===undefined || next===tag) return;
  tag = next;
  filterChanged();
};
$('library-mode').onclick = e => {
  const next = e.target.closest('[data-mode]')?.dataset.mode;
  if (next===undefined || (next===mode && view==='all')) return;
  mode = next;
  chooseTarget('',false);
};
$('library-roster-search').oninput = () => { renderTargets(); roster.scrollTop = 0; };
roster.onclick = e => {
  const button = e.target.closest('[data-section]');
  if (!button) return;
  const id = button.dataset.section;
  if ((id===section && view==='all') || (id==='starred' && view==='starred')) return;
  chooseTarget(id,true);
};
function chooseTarget(id, focus) {
  view = id==='starred' ? 'starred' : 'all';
  section = view==='all' ? id : '';
  incoming = null;
  group = tag = '';
  skins = [];
  focusTarget = focus;
  if (!focus) roster.scrollTop=0;
  $('library-roster-search').value = '';
  filterChanged();
}

$('favorite-list').onclick = e => {
  const button = e.target.closest('button');
  if (!button) return;
  const {play:index, forget, reset} = button.dataset;
  if (index != null) play(favoriteRows[index], true);
  else if (forget != null) toggleFavorite(favoriteRows[forget].t);
  else if (reset != null) resetFilters();
};
$('favorite-list').onchange = e => {
  cancelSelection();
  const row = favoriteRows[e.target.dataset.choose];
  if (!row) return;
  if (e.target.checked) chosen.set(locationKey(row.t),row.t);
  else chosen.delete(locationKey(row.t));
  updateSelection();
  changed?.();
};
function selectMany(active, clear = false) {
  if (clear) chosen.clear();
  for (const box of $('favorite-list').querySelectorAll('[data-choose]:enabled')) {
    const {t} = favoriteRows[box.dataset.choose];
    const key = locationKey(t);
    box.checked = active;
    if (active) chosen.set(key,t);
    else chosen.delete(key);
  }
  updateSelection();
  changed?.();
}
$('favorite-all').onchange = e => { cancelSelection(); selectMany(e.target.checked); };
$('favorite-clear').onclick = () => { cancelSelection(); selectMany(false, true); };
$('favorite-export').onclick = () => { if (chosen.size) deliver(favoriteSelection()); };

const versionKey = v => settings.ignore_revision && v.patch ? v.patch : v.id;

window.addEventListener('preferences', () => {
  if (!version || versions.some(v=>versionKey(v)===version)) return;
  const selected = versions.find(v=>v.id===version);
  version = selected ? versionKey(selected) : '';
  page = 0;
});

function renderFilters() {
  const languages = new Set(versions.map(v=>v.locale));
  for (const t of tracks.values()) languages.add(t.scope.locale);
  const language = $('library-language');
  language.innerHTML = '<option value="">全部语言</option>'+[...languages].sort().map(code=>
    `<option value="${esc(code)}">${esc(code)}</option>`).join('');
  const edition = $('library-version');
  const groups = new Map();
  for (const v of versions) {
    if (locale && v.locale!==locale) continue;
    const id = versionKey(v);
    if (!groups.has(id)) groups.set(id,{id,label:id===v.id?v.label:v.patch,count:0});
    groups.get(id).count += v.count;
  }
  edition.innerHTML = '<option value="">全部游戏版本</option>'+[...groups.values()].map(v=>
    `<option value="${esc(v.id)}">${esc(v.label)}（${v.count}）</option>`).join('');
  language.value = locale;
  edition.value = version;
  edition.title = edition.selectedOptions[0]?.textContent || '';
}

const letter = e => e.group==='map' ? '地图' : (initials[e.prime_alias || e.id] || e.prime_alias || e.id)[0].toUpperCase();
const special = (id,icon,title,count,active) =>
  `<button class="roster-item ${active?'active':''}" data-section="${id}" aria-pressed="${active}">
    <span class="roster-main"><span class="av" aria-hidden="true">${icon}</span><span class="entry-name">${title}</span></span>
    <span class="muted" ${id==='starred'?'id="starred-count"':''}>${count.toLocaleString()}</span></button>`;

export function libraryEntry() {
  const entry = targets.find(t=>t.id===section)?.entry || incoming;
  return entry ? {...entry,numbers:skins.slice()} : null;
}

function renderTargets() {
  updateSegments($('library-mode'),[['','全部'],['ordinary','英雄'],['classic','经典'],['map','地图']],mode,'mode','cat-tab');
  const query = $('library-roster-search').value.trim();
  const matches = entryMatcher(query);
  const entries = targets.filter(t=>matches(t.entry));
  entries.sort((a,b)=>letter(a.entry).localeCompare(letter(b.entry),'en') || a.label.localeCompare(b.label,'zh-CN'));
  const groups = new Map();
  for (const {id, entry, count} of entries) {
    const key = letter(entry);
    if (!groups.has(key)) groups.set(key,[]);
    const sub = entry.group==='map' ? 'Map '+entry.number : entry.prime_alias || entry.id;
    groups.get(key).push(`<button class="roster-item ${id===section?'active':''}" data-section="${esc(id)}" aria-pressed="${id===section}">
      <span class="roster-main">${avatar({...entry,offline:true})}<span class="entry-name">${esc(entry.name)}
      <small>${esc(sub)}</small></span></span><span class="muted">${count.toLocaleString()}</span></button>`);
  }
  const count = targets.reduce((sum,t)=>sum+t.count,0);
  roster.innerHTML = special('starred','♥','我的收藏',tracks.size,view==='starred')+
    special('','▤','全部已保存',count,view==='all' && !section)+
    ([...groups].map(([key,rows])=>
      `<div class="library-letter"><div class="letter-hd">${esc(key)}</div>${rows.join('')}</div>`).join('') ||
      (query ? '<p class="empty">没有匹配的对象</p>' : ''));
  rail.hidden = !groups.size;
  rail.innerHTML = ['♥',...groups.keys()].map((key,i)=>
    `<button class="az-btn" data-jump="${i}" aria-label="定位${i?esc(key):'我的收藏'}">${key==='地图'?'#':esc(key)}</button>`).join('');
  if (focusTarget) {
    roster.querySelector('.active')?.scrollIntoView({block:'nearest'});
    focusTarget = false;
  }
  observePortraits();
}
roster.parentElement.onpointermove = e => {
  if (e.pointerType!=='touch') rail.classList.toggle('near',roster.parentElement.getBoundingClientRect().right-e.clientX<50);
};
roster.parentElement.onpointerleave = () => rail.classList.remove('near');
rail.onclick = e => {
  const jump = e.target.closest('[data-jump]')?.dataset.jump;
  if (jump===undefined) return;
  const target = jump==='0' ? roster.firstElementChild : roster.querySelectorAll('.library-letter')[Number(jump)-1];
  roster.scrollTop = target.offsetTop;
  revealChange(roster);
};

function renderHeader(available={}) {
  const starred = view==='starred';
  const entry = libraryEntry();
  const title = starred ? '我的收藏' : entry?.name || '全部已保存';
  $('library-object').innerHTML = (entry ? avatar({...entry,offline:true},32) : '')+
    `<span class="object-title"><b>${esc(title)}</b>${entry?.title?`<small>${esc(entry.title)}</small>`:''}</span>`;
  $('library-sort').hidden = starred;
  $('favorite-order').hidden = $('favorite-group').hidden = !starred;
  const skin = $('library-skin');
  skin.hidden = !section || (!Object.keys(available).length && !skins.length);
  const value = skins.join(',');
  const missing = skins.some(n=>!(n in available));
  skin.innerHTML = '<option value="">全部皮肤</option>'+
    (skins.length>1 || missing ? `<option value="${esc(value)}">已选皮肤 ${esc(value)}${missing?' · 未全部保存':''}</option>` : '')+
    Object.entries(available).map(([number,label])=>`<option value="${esc(number)}">${esc(number)} · ${esc(label)}</option>`).join('');
  skin.value = value;
  skin.title = skin.selectedOptions[0]?.textContent || '';
  updateSegments($('library-types'),Object.entries(types),kind,'kind');
  const actions = entry?.group==='map' || mode==='map'
    ? ['界面','系统播报','环境','建筑','音乐','小兵','装备']
    : ['P','Q','W','E','R','攻击','移动','击杀','回城','死亡','大厅'];
  const options = [...new Set(['',...actions,tag])];
  $('library-tags').innerHTML = options.map(key =>
    `<button class="fchip ${tag===key?'active':''}" data-tag="${esc(key)}" aria-pressed="${tag===key}">${esc(key==='R'?'R 大招':key || '全部动作')}</button>`).join('');
  observePortraits();
}

function query() {
  return {version, locale, target:section, recent:$('library-sort').value==='recent',
    search:libraryQuery($('favorite-search').value).join(' '), group_modes:true,
    mode, type:kind==='ALL'?'':kind, tag, skins};
}

// 只在用户明确要求跨页勾选时获取位置，成功后一次性合并，取消或失败不改变旧勾选。
function cancelSelection() {
  selectionRequest?.abort();
  selectionRequest = null;
  $('library-select-all').disabled = false;
  $('library-select-all').textContent = '选择全部结果';
}

$('library-select-all').onclick = async e => {
  const button = e.currentTarget;
  const controller = selectionRequest = new AbortController();
  button.disabled = true;
  button.textContent = '正在选择…';
  try {
    const result = await api('library',{...query(),selection:true},controller.signal);
    if (controller.signal.aborted || $('favorites').hidden || $('find').hidden) return;
    if (result.total!==total || result.warnings.length) {
      toast(result.warnings.join(' · ') || '媒体库已变化，请刷新后重新选择');
      return;
    }
    const pending = new Map();
    for (const {scope,sources} of result.selection) {
      for (const [source,numbers] of Object.entries(sources)) for (const [id,preferred] of numbers) {
        const track = {scope,source,id,preferred,stamp:scope.library};
        pending.set(locationKey(track),track);
      }
    }
    if (pending.size!==total || favoriteRows.some(({t})=>!pending.has(locationKey(t)))) {
      toast('媒体库已变化，请刷新后重新选择');
      return;
    }
    for (const [key,track] of pending) chosen.set(key,track);
    selectMany(true);
  } catch (error) {
    if (!controller.signal.aborted) toast(error.message);
  } finally {
    if (selectionRequest===controller) cancelSelection();
  }
};

function warn(message) {
  $('library-warning').hidden = !message;
  $('library-warning').textContent = message;
}

// 目录、检索和页码在服务端计算，浏览器只持有当前页与跨页勾选的记录。
async function loadPage(scroll = true) {
  cancelSelection();
  request?.abort();
  request = new AbortController();
  const {signal} = request;
  const list = $('favorite-list');
  list.setAttribute('aria-busy','true');
  $('favorite-count').textContent = '正在读取…';
  $('library-pagination').hidden = $('library-select-all').hidden = true;
  $('favorite-all').disabled = true;
  warn('');
  try {
    const result = await api('library', {...query(),directory:true,page},signal);
    if (signal.aborted) return;
    versions = result.versions;
    targets = result.targets;
    total = result.total;
    renderFilters();
    renderTargets();
    renderHeader(result.skins);
    page = result.page;
    pages = result.pages;
    favoriteRows = result.tracks.map((t,index)=>({t,index}));
    $('favorite-count').textContent = total.toLocaleString()+' 条';
    $('library-pagination').hidden = $('library-select-all').hidden = pages<=1;
    $('library-page').textContent = '第 '+(page+1)+' / '+pages+' 页';
    $('library-prev').disabled = page===0;
    $('library-next').disabled = page+1>=pages;
    $('library-all-label').textContent = pages>1 ? '全选本页' : '全选结果';
    warn(result.warnings.join(' · '));
    drawRows();
    if (scroll) list.scrollTop = 0;
    return true;
  } catch (error) {
    if (signal.aborted) return;
    renderTargets();
    renderHeader();
    favoriteRows = [];
    list.replaceChildren();
    $('favorite-count').textContent = '读取失败';
    warn(error.message);
    updateSelection();
  } finally {
    if (!signal.aborted) {
      list.removeAttribute('aria-busy');
      changed?.();
    }
  }
}

export function refreshLibrary(scroll=false) {
  clearTimeout(searchDelay);
  clearTimeout(refreshDelay);
  request?.abort();
  cancelSelection();
  if ($('favorites').hidden || $('find').hidden) return;
  if (view!=='starred') return loadPage(scroll);
  renderTargets();
  renderHeader();
  $('favorite-list').removeAttribute('aria-busy');
  $('library-pagination').hidden = $('library-select-all').hidden = true;
  $('library-all-label').textContent = '全选结果';
  warn('');
  renderFilters();
  renderFavorites();
  if (scroll) $('favorite-list').scrollTop = 0;
  changed?.();
  return true;
}

window.addEventListener('library-changed',()=>{
  if ($('favorites').hidden || view==='starred') return;
  clearTimeout(refreshDelay);
  refreshDelay = setTimeout(()=>refreshLibrary(),300);
});

function filterChanged(delay=false) {
  cancelSelection();
  $('library-select-all').hidden = true;
  page = 0;
  clearTimeout(searchDelay);
  request?.abort();
  if (delay && view!=='starred') searchDelay = setTimeout(()=>refreshLibrary(true),220);
  else refreshLibrary(true);
}

function clearFilters() {
  incoming = null;
  section = group = version = locale = tag = mode = '';
  kind = 'ALL';
  skins = [];
  page = 0;
  $('library-roster-search').value = $('favorite-search').value = '';
}

export function prepareLibrary(entry) {
  clearFilters();
  view = 'all';
  if (entry && ['champion','map'].includes(entry.group)) {
    incoming = entry;
    section = entry.group==='map' ? 'map-'+entry.number : (entry.prime_alias || entry.id).toLowerCase();
    if (entry.group==='champion') skins = entry.numbers?.slice() || [];
    if (entry.prime_alias) mode = 'classic';
  }
  focusTarget = true;
}

function resetFilters() {
  const keep = targets.some(t=>t.id===section) ? section : '';
  clearFilters();
  section = keep;
  filterChanged();
}

$('library-language').onchange = e=>{
  locale = e.target.value;
  version = '';
  filterChanged();
};
$('library-version').onchange = e=>{
  version = e.target.value;
  filterChanged();
};

export async function turnPage(delta,autoPlay=false,wrap=false) {
  if (view==='starred' || pages<2) return false;
  const next = page+delta;
  if ((next<0 || next>=pages) && !wrap) return false;
  page = (next+pages)%pages;
  if (await loadPage() && autoPlay && !$('favorites').hidden && !$('find').hidden) {
    const row = favoriteRows.at(delta>0 ? 0 : -1);
    if (row) play(row,true);
  }
  return true;
}
$('library-prev').onclick = ()=>turnPage(-1);
$('library-next').onclick = ()=>turnPage(1);
$('library-refresh').onclick = async()=>{
  try {
    const profile = await api('profile');
    setFavorites(profile.favorites);
    refreshLibrary();
  } catch (error) { toast(error.message); }
};

async function storageUsage(openStorage) {
  const dialog = modal('存储位置与用量',`
    <div><b>本地媒体库</b><p class="mono">${esc(settings.library)}</p>
      <p id="library-size">正在统计原件…</p></div>
    <div><b>默认导出目录</b><p class="mono">${esc(settings.output)}</p></div>
    <p>这里汇总已登记的原件大小，相同内容只计一次。索引、独立导出、版本核对基线独有的原件和文件系统开销另计。</p>
    <p>请保留完整的媒体库。备份收藏还需保留配置目录里的收藏记录。</p>`,
    '<button id="storage-settings" class="btn btn-primary">存储与导出设置</button>');
  const label = $('library-size');
  $('storage-settings').onclick = ()=>{
    dialog.close();
    openStorage();
  };
  try {
    const {count,bytes,warnings} = await api('library-usage');
    const scale = bytes>=2**30 ? 3 : bytes>=2**20 ? 2 : bytes>=1024 ? 1 : 0;
    label.textContent = count.toLocaleString()+' 份原件 · '+(bytes/1024**scale).toFixed(scale ? 2 : 0)+' '+['B','KiB','MiB','GiB'][scale]+
      (warnings.length ? ' · '+warnings.join(' · ') : '');
  } catch (error) { label.textContent = error.message; }
}
