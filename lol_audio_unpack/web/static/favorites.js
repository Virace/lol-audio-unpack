import { $, api, esc, modal, toast } from './common.js';
import { types } from './catalog.js';
import { heroKeywords } from './hero-search.js';
import { settings } from './preferences.js';
import { followPlayback } from './player.js';
import { revealChange, selectChoice } from './interaction.js';
import './favorites.css';

// 收藏跨客户端和版本共用。目录只改变可见行，试听和导出使用入库时的版本。
let tracks = new Map();
const chosen = new Map();
const pending = new Map();
let play, changed, deliver, currentKey, playing;
let order = 'hero', section = '';
let view = 'all', version = '', locale = '', page = 0, pages = 0, versions = [];
let request, searchDelay, refreshDelay;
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
  $('starred-count').textContent = tracks.size.toLocaleString();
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

export function openFavorites(select, onChange, onDeliver) {
  play = select;
  changed = onChange;
  deliver = onDeliver;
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
  const description = esc([source, title, t.id].join(' · '));
  const favorite = isFavorite(t);
  const action = favorite ? '取消收藏' : '加入收藏';
  const time = view==='recent' ? '<small>'+ (t.saved_at ? new Date(t.saved_at).toLocaleString('zh-CN',{hour12:false}) : '旧记录 · 时间未知')+'</small>' : '';
  return `<div class="favorite-row">
    <input type="checkbox" data-choose="${index}" aria-label="勾选 ${description}" ${chosen.has(locationKey(t))?'checked':''}>
    <button class="favorite-play" data-play="${index}" aria-label="试听 ${description}">
      <span aria-hidden="true" class="favorite-icon">▶</span>
      <span class="saved-sound"><b>${esc(title)}</b>
        <small>ID ${esc(t.id)}</small></span>
      <span class="saved-event">${esc(event)}${original ? `<small>${esc(original)}</small>` : ''}</span>
      <span class="saved-source">${esc(source)}<small>${esc(t.version || t.context || t.scope.locale)}</small>${time}${t.scope.library?'':'<small>尚未入库</small>'}</span>
    </button>
    <button data-forget="${index}" aria-pressed="${favorite}" data-tip="${action}" aria-label="${action} ${description}">${favorite?'♥':'♡'}</button>
  </div>`;
}

function updateSelection() {
  const visible = new Set(favoriteRows.map(({t}) => locationKey(t)));
  const count = [...visible].filter(key => chosen.has(key)).length;
  const hidden = chosen.size - count;
  const all = $('favorite-all');
  all.disabled = !favoriteRows.length;
  all.checked = !!count && count === visible.size;
  all.indeterminate = count > 0 && !all.checked;
  $('favorite-clear').disabled = !chosen.size;
  $('favorite-export').disabled = !chosen.size;
  $('favorite-export').dataset.exportCount = chosen.size;
  window.dispatchEvent(new Event('export-selection'));
  $('favorite-selected').textContent = '已选 ' + chosen.size + ' 条' +
    (hidden ? '（另有 ' + hidden + ' 条未显示）' : '');
}

function drawDirectory(matches, labels) {
  const counts = new Map();
  if (section && !labels.has(section)) section = '';
  if (section) counts.set(section, 0);
  for (const t of matches) {
    const label = directoryKey(t);
    counts.set(label, (counts.get(label) || 0) + 1);
  }
  const names = [...counts.keys()].sort((a,b) => labels.get(a).localeCompare(labels.get(b),'zh-CN',{numeric:true}));
  $('favorite-sections').innerHTML = ['',...names].map(name =>
    `<button data-section="${esc(name)}" aria-pressed="${section === name}">
      <span>${esc(labels.get(name) || '全部收藏')}</span><small>${name ? counts.get(name) : matches.length}</small>
    </button>`).join('');
}

function renderFavorites() {
  const terms = $('favorite-search').value.toLowerCase().split(/\s+/).filter(Boolean);
  // 不同语言的同一英雄共用一组，保留每条记录的原始显示名。
  const labels = new Map();
  for (const t of tracks.values()) {
    const key = directoryKey(t);
    if (order === 'hero' && t.scope.champion) {
      if (!labels.has(key) || t.scope.locale === 'zh_CN') labels.set(key, t.object || t.scope.champion);
    } else labels.set(key, key);
  }
  const matches = [...tracks.values()].filter(t => {
    if ((version && t.scope.library!==version) || (locale && t.scope.locale!==locale)) return false;
    if (!terms.length) return true;
    const text = [t.version,t.context,t.object,t.owner,t.title,t.event,t.preferred,t.id,t.group,t.tag,
      labels.get(directoryKey(t)),t.scope.champion,heroKeywords(t.scope.champion),t.scope.locale,t.category,types[t.type]].join(' ').toLowerCase();
    return terms.every(term => text.includes(term));
  });
  drawDirectory(matches,labels);
  favoriteRows = matches.filter(t => !section || directoryKey(t) === section).map((t,index) => ({t,index}));
  $('favorite-count').textContent = favoriteRows.length + ' 条收藏';
  drawRows();
}

function drawRows() {
  const list = $('favorite-list');
  const directory = JSON.stringify([view,section,order,version,locale,page]);
  if (list.dataset.directory !== directory) revealChange(list);
  list.dataset.directory = directory;
  $('favorite-list').innerHTML = favoriteRows.map(rowHTML).join('') ||
    (section || version || locale || $('favorite-search').value.trim() ?
      '<p class="empty">没有匹配的声音 <button class="btn btn-sec btn-xs" data-reset>清除筛选</button></p>' :
      view==='starred' ? '<p class="empty">点声音列表或播放器上的爱心，收藏想留用的声音。</p>' :
      '<div class="empty"><b>这里还没有保存的声音</b><p>收藏或导出后，可以在这里找回原件。<br>想保留整套声音，在批量处理中选择“保存到媒体库”。</p></div>');
  highlightFavorite(currentKey, playing);
  updateSelection();
}

$('favorite-search').oninput = () => filterChanged(true);
$('favorite-order').onclick = e => {
  const next = e.target.closest('[data-by]')?.dataset.by;
  if (!next || next === order) return;
  order = next;
  section = '';
  selectChoice($('favorite-order'), e.target.closest('[data-by]'));
  filterChanged();
  $('favorite-sections').scrollTop = 0;
};
$('favorite-sections').onclick = e => {
  const button = e.target.closest('[data-section]');
  if (!button) return;
  section = button.dataset.section;
  filterChanged();
  $('favorite-sections').querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});
};
$('favorite-list').onclick = e => {
  const button = e.target.closest('button');
  if (!button) return;
  const {play:index, forget, reset} = button.dataset;
  if (index != null) play(favoriteRows[index], true);
  else if (forget != null) toggleFavorite(favoriteRows[forget].t);
  else if (reset != null) resetFilters();
};
$('favorite-list').onchange = e => {
  const row = favoriteRows[e.target.dataset.choose];
  if (!row) return;
  if (e.target.checked) chosen.set(locationKey(row.t),row.t);
  else chosen.delete(locationKey(row.t));
  updateSelection();
  changed?.();
};
function selectMany(active, clear = false) {
  if (clear) chosen.clear();
  for (const box of $('favorite-list').querySelectorAll('[data-choose]')) {
    const {t} = favoriteRows[box.dataset.choose];
    const key = locationKey(t);
    box.checked = active;
    if (active) chosen.set(key,t);
    else chosen.delete(key);
  }
  updateSelection();
  changed?.();
}
$('favorite-all').onchange = e => selectMany(e.target.checked);
$('favorite-clear').onclick = () => selectMany(false, true);
$('favorite-export').onclick = () => { if (chosen.size) deliver(favoriteSelection()); };

function renderFilters() {
  const languages = new Set(versions.map(v=>v.locale));
  for (const t of tracks.values()) languages.add(t.scope.locale);
  const language = $('library-language');
  language.innerHTML = '<option value="">全部语言</option>'+[...languages].sort().map(code=>
    `<option value="${esc(code)}">${esc(code)}</option>`).join('');
  const edition = $('library-version');
  edition.innerHTML = '<option value="">全部游戏版本</option>'+versions.filter(v=>!locale || v.locale===locale).map(v=>
    `<option value="${esc(v.id)}">${esc(v.label)}（${v.count}）</option>`).join('');
  language.value = locale;
  edition.value = version;
  edition.title = edition.selectedOptions[0]?.textContent || '';
}

function renderTargets(targets) {
  const count = targets.reduce((sum, t)=>sum+t.count,0);
  const items = [{id:'',label:'全部对象',count}, ...targets];
  if (section && !targets.some(t=>t.id===section)) items.splice(1,0,{id:section,label:section,count:0});
  $('favorite-sections').innerHTML = items.map(t=>
    `<button data-section="${esc(t.id)}" aria-pressed="${section===t.id}"><span>${esc(t.label)}</span><small>${t.count.toLocaleString()}</small></button>`).join('');
}

function warn(message) {
  $('library-warning').hidden = !message;
  $('library-warning').textContent = message;
}

// 目录、检索和页码在服务端计算，浏览器只持有当前页与跨页勾选的记录。
async function loadPage(scroll = true) {
  request?.abort();
  request = new AbortController();
  const {signal} = request;
  const list = $('favorite-list');
  list.setAttribute('aria-busy','true');
  $('favorite-count').textContent = '正在读取…';
  $('library-pagination').hidden = true;
  $('favorite-all').disabled = true;
  warn('');
  try {
    const result = await api('library', {
      version, locale, target:section, recent:view==='recent', page, search:$('favorite-search').value.trim(),
      group_modes:true, mode:$('library-mode').value
    },signal);
    if (signal.aborted) return;
    versions = result.versions;
    renderFilters();
    renderTargets(result.targets);
    page = result.page;
    pages = result.pages;
    favoriteRows = result.tracks.map((t,index)=>({t,index}));
    $('favorite-count').textContent = result.total.toLocaleString()+' 个来源位置';
    $('library-pagination').hidden = pages<=1;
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
  if ($('favorites').hidden || $('find').hidden) return;
  const starred = view==='starred';
  $('library-mode').hidden = starred;
  $('favorite-order').hidden = !starred;
  if (!starred) return loadPage(scroll);
  $('favorite-list').removeAttribute('aria-busy');
  $('library-pagination').hidden = true;
  $('library-all-label').textContent = '全选结果';
  warn('');
  renderFilters();
  renderFavorites();
  if (scroll) $('favorite-list').scrollTop = 0;
  changed?.();
}

window.addEventListener('library-changed',()=>{
  if ($('favorites').hidden || view==='starred') return;
  clearTimeout(refreshDelay);
  refreshDelay = setTimeout(()=>refreshLibrary(),300);
});

function filterChanged(delay=false) {
  page = 0;
  clearTimeout(searchDelay);
  request?.abort();
  if (delay && view!=='starred') searchDelay = setTimeout(()=>refreshLibrary(true),220);
  else refreshLibrary(true);
}

function resetFilters() {
  section = version = locale = '';
  $('library-mode').value = '';
  $('favorite-search').value = '';
  filterChanged();
}

$('library-language').onchange = e=>{
  locale = e.target.value;
  section = version = '';
  filterChanged();
};
$('library-version').onchange = e=>{
  version = e.target.value;
  section = '';
  filterChanged();
};
$('library-mode').onchange = () => {
  if (section.startsWith('map-')) section = '';
  filterChanged();
};
for (const id of ['library-view','favorite-order']) selectChoice($(id), $(id).querySelector('[aria-pressed=true]'));
$('library-view').onclick = e=>{
  const button = e.target.closest('[data-view]');
  if (!button || button.dataset.view===view) return;
  view = button.dataset.view;
  selectChoice($('library-view'), button);
  $('favorite-sections').scrollTop = 0;
  section = '';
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

$('library-storage').onclick = async()=>{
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
    $('settings').click();
  };
  try {
    const {count,bytes,warnings} = await api('library-usage');
    const scale = bytes>=2**30 ? 3 : bytes>=2**20 ? 2 : bytes>=1024 ? 1 : 0;
    label.textContent = count.toLocaleString()+' 份原件 · '+(bytes/1024**scale).toFixed(scale ? 2 : 0)+' '+['B','KiB','MiB','GiB'][scale]+
      (warnings.length ? ' · '+warnings.join(' · ') : '');
  } catch (error) { label.textContent = error.message; }
};
