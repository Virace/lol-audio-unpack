import { onReconnect } from '../shared/http';
import { t } from '../shared/i18n';
import { renderRoster, type CatalogEntry } from './FindRoster';
import { searchMode } from '../shared/navigation';
import { renderHeader } from './FindHeader';
import { trackActions, type TrackActionContext } from './track-actions';
import {
  prepareSearch,
  startTransition,
  checkSource,
  openSkins,
  type Choice,
  type Review,
  type Search,
} from './search-session';
import { renderSelectionBar } from './SelectionBar';
import { filterResults, type Selection } from './filter-results';
import { searchCatalog, scopeFor, readSource, clearSources } from './find-source';
import { renderResults, reveal } from './Results';
import { showCover } from '../shell/Studio';
import { $ } from '../shared/common';
import { available, choice, selectionGroups, syncFamilyChoices } from './sound-selection';
import { flattenGroups, retainFocus, trackTitle } from './find-rows';
import { bindNavigation } from './playback-navigation';
import { watchParameters } from './parameters';
import { revealChange } from '../shared/interaction';
import { type PlaybackState, stop, toggle, refreshFavorite } from '../player/player';
import {
  openFavorites,
  isFavorite,
  toggleFavorite,
  favoriteRows,
  highlightFavorite,
  revealFavorite,
  refreshLibrary,
} from '../library/favorites';

import type { Source } from './find-source';
import type { Row, Group } from '../shared/track-types';
import type { Entry } from '../library/library-query';
import type { settings } from '../settings/preferences';

export type FindContext = TrackActionContext & {
  source: Source | null;
  save(changes: Partial<typeof settings>): void;
  refresh(group: 'delivery'): void;
  openGameSource(): void;
  openLibrarySource(): void;
};

type Parameters = ReturnType<typeof watchParameters>;
let ctx: FindContext;
let catalog: ReturnType<typeof searchCatalog>;
let recent: CatalogEntry[] = [];
let model: Search;
let selected: Row | undefined;
let rows: Row[] = [];
let list: Group[] = [];
let audio: PlaybackState | undefined;
let controller: AbortController;
let favoriteFocus: Row | undefined;
let favoriteParameters: Parameters | undefined;
let showHints = false;
let rosterQuery = '',
  revealEntry = 0;
const focused = () => (searchMode === 'find' ? selected : favoriteFocus);
const entryScope = (entry: CatalogEntry) => scopeFor(entry, catalog.source);

const { cart, chosen, favoriteTrack, deliverFavorites, inspect, renderExport, openMenu } = trackActions(
  () => ({ ctx, model, label: catalog?.source.label, selected, favoriteFocus, favoriteParameters, rows, audio }),
  selectionChanged,
  select,
  selectFavorite,
  toggleReview,
  onAudio,
);

export function mountFind(context: FindContext, target: Entry | null = null) {
  ctx = context;
  clearSources();
  openFavorites(
    selectFavorite,
    () => {
      refreshFavorite();
      if (searchMode === 'find') drawResults();
      if (favoriteFocus) {
        const key = favoriteFocus.t.key;
        favoriteFocus = { ...favoriteFocus, index: favoriteRows.findIndex((row) => row.t.key === key) };
      }
      renderExport();
    },
    deliverFavorites,
    () => ctx.refresh('delivery'),
    openMenu,
  );
  if (!ctx.source) {
    controller?.abort();
    controller = new AbortController();
    favoriteParameters = undefined;
    return;
  }
  catalog = searchCatalog(ctx.source);
  showHints = false;
  recent = [];
  resumeGame(target, true);
}

export function gameEntry(): Entry | null {
  if (!model?.entry) return null;
  const entry = model.entry.group === 'item' ? catalog.entries.find((e) => e.id === 'map:0') : model.entry;
  if (!entry || (entry.group !== 'champion' && entry.group !== 'map')) return null;
  return { ...entry, group: entry.group, numbers: model.numbers };
}

export function resumeGame(target: Entry | null, initial = false) {
  rosterQuery = '';
  revealEntry++;
  const { entries } = catalog;
  const previous = initial ? null : model?.entry;
  const id = target?.id?.toLowerCase().replace(/^map-/, 'map:');
  const match = id && entries.find((e) => e.id.toLowerCase() === id);
  const entry =
    match ||
    (id && target ? { ...target, unavailable: true } : previous) ||
    entries.find((e) => e.id.toLowerCase() === 'yasuo') ||
    entries[0];
  const numbers = target?.numbers?.length ? target.numbers : undefined;
  if (
    entry !== previous ||
    model.busy ||
    model.interrupted ||
    (numbers && numbers.join() !== model.numbers.join())
  ) {
    enter(entry, numbers);
  } else {
    const filters = { q: '', group: '', tag: '', raw: '', subject: '', division: '', type: 'ALL' };
    const filtered =
      model.review ||
      (Object.keys(filters) as (keyof typeof filters)[]).some((key) => model[key] !== filters[key]);
    Object.assign(model, filters, { review: undefined });
    roster();
    if (filtered) refresh();
    else drawResults();
  }
}

function chooseEntry(entry: CatalogEntry, reveal = false, skin?: number, mediaId = '') {
  if (reveal || rosterQuery) revealEntry++;
  rosterQuery = '';
  if (entry.group === 'item' && !entry.events) showHints = false;
  if (entry === model.entry && !model.interrupted && !model.warning && !favoriteFocus && !mediaId) {
    if (model.review) toggleReview();
    roster();
  } else enter(entry, skin, false, mediaId);
}

function roster() {
  renderRoster({
    ...catalog,
    entry: model.entry,
    recent,
    showRecent: ctx.settings.recent,
    showHints,
    query: rosterQuery,
    reveal: revealEntry,
    entryScope,
    onChoose: chooseEntry,
    onQuery(text) {
      rosterQuery = text;
      roster();
    },
    onHints(hints) {
      showHints = hints;
      roster();
    },
  });
}

function recentEntries() {
  const { entry } = model;
  if (!ctx.settings.recent) recent = [];
  else if (!entry.unavailable)
    recent = [
      entry,
      ...recent.filter((e) => e.id !== entry.id && catalog.entries.some((t) => e.id === t.id)),
    ].slice(0, 4);
  roster();
}

async function enter(entry: CatalogEntry, number?: Choice, keep = false, mediaId = '', reloading = false) {
  const initial = !$('results').childElementCount;
  controller?.abort();
  controller = new AbortController();
  const { signal } = controller;
  const prepared = prepareSearch(catalog, signal, entry, number, keep ? model : undefined, mediaId, reloading);
  const { current, previousSharing } = prepared;
  favoriteParameters = favoriteFocus = undefined;
  selected = undefined;
  stop(true);
  audio = undefined;
  model = current;
  const finishTransition = startTransition(current, initial);
  if (entry.events) showHints = !!entry.hint;
  roster();
  function present() {
    recentEntries();
    refresh();
    finishTransition();
  }
  await readSource(
    current,
    catalog,
    {
      number: prepared.number,
      mediaId,
      delay: !initial && !reloading && !keep,
      previousSharing,
      hideBase: ctx.settings.hide_base,
    },
    present,
  );
  if (signal.aborted) return;
  if (current.interrupted && !current.tracks.length) {
    onReconnect(signal, () => {
      if (searchMode === 'find' && !current.review) void enter(entry, number, true, mediaId, true);
    });
  }
  // 关联信息稍后到达时，保持已在浏览的媒体列表、滚动位置和播放控件。
  if (current.empty && current.view === 'media' && list.length && !current.q && !current.warning) {
    if (!current.review) header();
    renderSelection();
    if (searchMode === 'find') inspect();
  } else present();
}

function applyFilter(next: Partial<Selection & { view: string }>) {
  if (model.signal.aborted) return;
  if (next.group === 'music' || next.tag === 'music' || next.type === 'MUS') {
    next = { type: 'MUS', group: '', tag: '', raw: '', subject: '' };
  }
  Object.assign(model, next);
  if (next.hideShared !== undefined && !model.ordinary && !model.inherited && !model.numbers.includes(0)) {
    ctx.save({ hide_base: next.hideShared });
  }
  refresh();
}

function header() {
  const { entry, skins, classic, selection, mixed, busy } = model;
  const results = filterResults(model);
  Object.assign(model, results.selection);
  renderHeader({
    filters: results.props,
    entry,
    skins,
    classic,
    selection,
    mixed: !!mixed,
    busy,
    onSkins: () => openSkins(model, catalog, enter),
    onApply: applyFilter,
    onQuery: changeQuery,
    onView(view) {
      if (model.view !== view) applyFilter({ view });
    },
  });
  return results.selected;
}

function refresh({ restore, offset = 0 }: { restore?: Review; offset?: number } = {}) {
  const m = model;
  const before = m.filters;
  const previous = selected;
  const review = !!m.review;
  document.querySelector<HTMLElement>('#find .mid-hero-hd')!.hidden = review;
  let groups: Omit<Group, 'start'>[];
  if (review) {
    groups = selectionGroups(chosen);
  } else {
    if (m.mixed) syncFamilyChoices(m.tracks, chosen);
    groups = m.busy && m.view === 'events' ? [] : header();
  }
  const result = flattenGroups(m, groups);
  list = result.list;
  rows = result.rows;
  const target = restore && !restore.changed ? restore.selected : previous;
  const keep = !favoriteFocus && (restore?.changed || audio?.playing || audio?.loading || audio?.progress);
  selected = retainFocus(rows, target, !!keep);
  m.available = result.available;
  m.summary = result.summary;
  m.empty = result.empty;
  m.offset = offset;
  renderSelection();
  m.parameters.reset();
  drawResults();
  m.filters = JSON.stringify([
    m.view,
    m.type,
    m.group,
    m.tag,
    m.subject,
    m.raw,
    m.division,
    m.hideShared,
    m.showEmpty,
    review,
    m.showFragments,
  ]);
  if (before && before !== m.filters) {
    revealChange($('results'));
    revealChange(document.getElementById('filters'));
  }
  if (searchMode === 'find') {
    if (selected && previous?.t === selected.t && previous.e === selected.e) {
      renderExport();
      model.parameters.select(selected.t);
    } else inspect();
  }
}

function drawResults() {
  if (!model?.empty) return;
  renderResults(
    {
      list,
      rows,
      offset: model.offset,
      review: !!model.review,
      selected,
      chosen: new Set(chosen.keys()),
      playing: audio?.playing && !favoriteFocus ? audio.key : undefined,
      multi: !model.review && model.numbers.length > 1,
      hideBase: !model.review && !!model.hasBase,
      dense: ctx.settings.dense,
      parameters: model.parameters,
      label: trackTitle,
      isFavorite,
      onPlay: (row) => select(row, true),
      onChoose: (row) => cart.update([row]),
      onGroup: (tracks, e) => cart.update(tracks.map((t) => ({ t, e }))),
      onFavorite: (row) => toggleFavorite(favoriteTrack(row)),
      onMenu: openMenu,
      onReveal: () => {
        model.hideShared = false;
        refresh();
      },
    },
    model.empty,
  );
}

window.addEventListener('density', drawResults);

function onAudio(state: PlaybackState) {
  const changed = audio?.playing !== state.playing || state.key !== audio?.key;
  audio = state;
  if (focused()?.t.key !== state.key) return;
  if (model?.review && !favoriteFocus && state.playing && model.review.selected?.t.key !== state.key) {
    model.review.changed = true;
  }
  if (changed) {
    highlightFavorite(state.key, state.playing);
    drawResults();
  }
  if (favoriteFocus) favoriteParameters?.played(state);
  else model.parameters.played(state);
}

export function showFavorites(open: boolean, switching: boolean) {
  $('favorites').hidden = !open;
  $('find').classList.toggle('show-favorites', open);
  if (switching && controller) {
    if (open) {
      model?.parameters.select(null);
      $('inspector').inert = false;
      showCover(null);
    } else {
      favoriteParameters?.reset();
      favoriteFocus = undefined;
    }
    inspect();
  }
  const loaded = refreshLibrary(open && switching);
  if (open) highlightFavorite(focused()?.t.key, audio?.playing);
  renderExport();
  return loaded;
}

function selectFavorite(row: Row, play: boolean) {
  model?.parameters.select(null);
  favoriteFocus = row;
  favoriteParameters ??= watchParameters(controller.signal);
  inspect();
  revealFavorite(row.index);
  if (play) toggle();
}

function select(row: Row, play: boolean) {
  if (!row || row.t.issue) return;
  if (model.review) model.review.changed = true;
  if (play && selected?.index === row.index && selected.t.key !== row.t.key && audio?.key === selected.t.key) {
    return toggle();
  }
  selected = row;
  drawResults();
  reveal(row.index);
  inspect();
  if (play) toggle();
}

bindNavigation({
  current: focused,
  libraryRow: () => favoriteFocus,
  rows: () => rows,
  playing: () => !!audio?.playing,
  scope: () => model.scope,
  reviewing: () => !!model.review,
  chosen,
  select,
  selectFavorite,
  openLibrary: () => ctx.openLibrarySource(),
  openGame: () => ctx.openGameSource(),
  review: toggleReview,
  reset(event) {
    Object.assign(model, {
      q: '',
      group: '',
      tag: '',
      subject: '',
      type: 'ALL',
      division: '',
      raw: '',
      hideShared: false,
      showFragments: true,
    });
    model.view = event ? 'events' : 'media';
    refresh();
  },
});

function renderSelection() {
  const { available: pool, review, scope, stamp } = model;
  const count = pool.filter(({ t }) => chosen.has(choice(t))).length;
  const changed =
    stamp &&
    [...chosen.values()].some(
      (t) =>
        t.scope.client === scope.client &&
        t.scope.locale === scope.locale &&
        t.scope.champion === scope.champion &&
        t.scope.map === scope.map &&
        t.stamp !== stamp,
    );
  const { warning: sourceWarning, lobbyWarning } = model;
  const warning = () =>
    [
      !review && sourceWarning?.(),
      !review && lobbyWarning?.(),
      changed &&
        t(
          '部分已选声音的来源已变化，请在清单中移除并重新勾选。',
          'Some selected sources changed. Remove those sounds from the list and select them again.',
        ),
    ]
      .filter(Boolean)
      .join(' · ');
  renderSelectionBar({
    warning,
    summary: model.summary,
    available: pool.length,
    count,
    total: chosen.size,
    review: !!review,
    busy: model.busy,
    checking: !!model.checking,
    canUndo: cart.canUndo,
    onAll: (checked) => cart.update(pool, checked),
    onReview: toggleReview,
    onUndo: () => cart.undo(),
    onClear: () => cart.clear(),
    onReload: () => checkSource(model, enter, renderSelection),
  });
}

const scrollPosition = () => $('results').querySelector('.sound-scroll')?.scrollTop || 0;

function selectionChanged() {
  if (model.review) return refresh({ offset: scrollPosition() });
  if (model.mixed) {
    syncFamilyChoices(model.tracks, chosen);
    model.available = available(rows);
  }
  renderSelection();
  renderExport();
  drawResults();
}

// 清单只替换中栏，查找范围、筛选和已有播放流都留在原处。
function toggleReview() {
  const restore = model.review;
  model.review = restore ? undefined : { selected, offset: scrollPosition() };
  refresh({ restore, offset: restore?.offset });
}

function changeQuery(query: string) {
  model.q = query;
  const term = model.q.trim();
  if (
    /^id[:：]/i.test(term) ||
    (/^\d+$/.test(term) && model.tracks.some((t) => String(t.id) === term && !t.events?.length))
  )
    model.view = 'media';
  refresh();
}

window.addEventListener('preferences', () => {
  if (focused()?.t) inspect();
  if (!model?.empty) return;
  recentEntries();
  const value =
    model.ordinary || model.inherited
      ? model.hideShared
      : Boolean(ctx.settings.hide_base && !model.numbers.includes(0) && model.hasBase);
  if (value !== model.hideShared) {
    model.hideShared = value;
    refresh();
  }
});
