import { api, ServiceDisconnected } from '../shared/http';
import { t } from '../shared/i18n';
import { SearchError, warningFor, warningsFor, type Warning, type Warnings } from './warnings';
import { readFamily } from './family-view';
import { loadLobby } from './lobby-sounds';
import { attachEvents, type RawEvent, type RawTrack } from './catalog';
import type { Model } from './filter-results';
import type { CatalogEntry } from './FindRoster';
import type { Skin, Sharing } from '../skins/skin-model';
import type { TrackScope } from '../shared/track-types';

import type { Source } from '../shared/game-source';
export type { Source } from '../shared/game-source';

type SkinSharing = Sharing & {
  overlap?: Record<number, { parent: number; events: [string, string, number][]; paths: string[] }>;
};

export type SourceModel = Model & {
  scope: TrackScope;
  entry: CatalogEntry;
  classic?: CatalogEntry;
  selection?: Map<string, number[]>;
  skins: Skin[];
  abilities: Record<string, string>;
  sharing?: SkinSharing | null;
  stamp?: string;
  warning?: Warning;
  interrupted?: boolean;
  lobbyWarning?: Warning;
  parentEvents?: Set<string>;
  mixed?: boolean;
  busy: boolean;
};

type Item = { id: number; name: string; english: string; icon: boolean; events: string[]; positions: number };
type Equipment = { stamp: string; items: Item[]; hints: Item[]; matched: number; total: number };
export type SearchCatalog = { source: Source; entries: CatalogEntry[]; equipment?: Equipment };
type Details = Pick<SourceModel, 'skins' | 'abilities'>;
type Media = Warnings & { stamp: string; origin?: string; tracks: RawTrack[]; events?: RawEvent[] };
type Links = Warnings & { stamp: string; events: RawEvent[] };
type ReadOptions = {
  number?: number | number[];
  mediaId?: string;
  delay?: boolean;
  previousSharing?: { stamp?: string; data?: SkinSharing | null } | null;
  hideBase?: boolean;
};

// 客户端、版本和勾选快照共用这些原始说明；界面统一由 shared/track-labels 按语言显示。
const summary = (numbers: number[]) =>
  numbers.length > 4 ? numbers.slice(0, 3).join('、') + ' 等 ' + numbers.length + ' 款' : numbers.join('、');

// 只保留成功的小型英雄目录，独立于筛选、播放器和请求生命周期。复用前重新核实来源凭据。
type CachedSource = Pick<
  SourceModel,
  'scope' | 'skins' | 'numbers' | 'abilities' | 'tracks' | 'events' | 'ordinary' | 'hasBase'
> & { stamp: string };
const recentSources = new Map<string, CachedSource>();
export function clearSources() {
  recentSources.clear();
}

function rememberSource(key: string | undefined, model: SourceModel) {
  const { scope, stamp, skins, numbers, abilities, tracks, events, ordinary, hasBase } = model;
  if (
    !key ||
    !stamp ||
    model.warning ||
    model.interrupted ||
    numbers.length !== 1 ||
    numbers[0] !== 0 ||
    events.length > 1200 ||
    tracks.length > 1800 ||
    tracks.some((t) => t.issue) ||
    events.reduce((n, e) => n + e.tracks.length, 0) > 6000
  )
    return;
  recentSources.delete(key);
  recentSources.set(key, { scope, stamp, skins, numbers, abilities, tracks, events, ordinary, hasBase });
  if (recentSources.size > 6) recentSources.delete(recentSources.keys().next().value!);
}

export function scopeFor(entry: CatalogEntry, source: Source) {
  const scope: TrackScope & Source['scope'] = { ...source.scope };
  if (entry.group === 'champion') scope.champion = entry.id;
  if (entry.group === 'map') scope.map = entry.number;
  if (entry.group === 'item') {
    scope.map = 0;
    scope.category = 'ITEMS_Global';
  }
  return scope;
}

export function searchCatalog(source: Source): SearchCatalog {
  const entries: CatalogEntry[] = [...source.entries];
  if (entries.some((e) => e.id === 'map:0')) {
    entries.push({ id: 'items', group: 'item', name: '全部装备事件', title: '含未识别的事件', number: 0 });
  }
  return { entries, source };
}

async function loadItems(current: SourceModel, catalog: SearchCatalog) {
  const { signal } = current;
  const data: Equipment = await api('items', catalog.source.scope, signal);
  if (signal.aborted) return;
  if (data.stamp !== current.stamp)
    throw new SearchError('装备来源发生变化，请刷新', 'The item source changed. Refresh the list.');
  const entries = catalog.entries.filter((e) => !e.events);
  for (const hint of [false, true]) {
    for (const row of hint ? data.hints : data.items)
      entries.push({
        ...row,
        hint,
        id: (hint ? 'hint:' : 'item:') + row.id,
        number: row.id,
        group: 'item',
        title: (hint ? '编号线索 · ' : '') + 'ID ' + row.id,
      });
  }
  catalog.entries = entries;
  catalog.equipment = data;
}

function selectSkins(current: SourceModel, info: Details, number: ReadOptions['number']) {
  current.skins = info.skins;
  current.abilities = info.abilities;
  const requested = Array.isArray(number) ? number : number === undefined ? [] : [number];
  current.numbers = info.skins.map((s) => s.skin).filter((n) => requested.includes(n));
  if (requested.length !== current.numbers.length) {
    current.numbers = [];
    throw new SearchError('当前版本皮肤名单已变化，请重新选择', 'The skin list changed. Choose the skins again.');
  }
  if (!current.numbers.length && info.skins.length) {
    current.numbers = [info.skins.some((s) => s.skin === 0) ? 0 : info.skins[0].skin];
  }
  if (current.numbers.length) current.scope.skin_ids = current.numbers;
}

async function resolveSharing(
  current: SourceModel,
  stamp: string,
  previousSharing: ReadOptions['previousSharing'],
) {
  const { signal, scope } = current;
  current.stamp = stamp;
  if (previousSharing?.stamp === stamp) current.sharing = previousSharing.data;
  if (current.numbers[0] && !current.sharing) {
    // 共享关系只用于标记和隐藏重复声音。缺少证据时保留未过滤的目录。
    current.sharing = await api('skin-sharing', scope, signal).catch(() => null);
  }
}

function setTracks(current: SourceModel, media: Media, label: string, options: ReadOptions) {
  const { scope, entry, classic, selection } = current;
  const { tracks, origin, stamp } = media;
  const skinId = current.numbers[0];
  const skin = current.skins.find((s) => s.skin === skinId);
  const variant = current.numbers.length > 1 ? '多款皮肤' : skin?.skin === 0 ? '原皮肤' : skin?.name;
  const object = classic && scope.champion === classic.id ? classic.name : entry.name;
  const owner = variant?.includes(object) ? variant : [object, variant].filter(Boolean).join(' · ');
  const context = [
    label,
    entry.hint ? entry.title : object,
    scope.skin_ids ? '皮肤 ' + summary(scope.skin_ids) : '',
  ]
    .filter(Boolean)
    .join(' · ');
  const singleSkin = current.numbers.length === 1;
  const classicScope = entry.special || (classic && scope.champion === classic.id);
  const overlap = !classicScope && singleSkin && current.sharing?.overlap?.[skinId];
  const known = singleSkin && skinId && current.sharing?.independent?.[skinId];
  current.noIndependent = Array.isArray(known) && !known.length;
  if (overlap || (!classicScope && current.noIndependent)) {
    current.inherited = true;
    if (overlap) current.parentEvents = new Set(overlap.events.map((e) => JSON.stringify(e)));
  }
  current.tracks = tracks.map((t) => ({
    ...t,
    base: !classicScope && t.base,
    origin: t.origin ?? origin,
    context,
    object,
    owner,
    scope,
    stamp,
    events: [],
    partial: !!overlap,
    inherited: current.inherited && (!overlap || overlap.paths.some((p) => t.source.endsWith('/' + p))),
    skins: t.skins?.filter((n) => current.numbers.includes(n)),
    key: JSON.stringify([scope, stamp, t.id, t.source]),
  }));
  current.warning = warningsFor(media)[0];
  current.ordinary = current.tracks.some((t) => t.ordinary);
  current.hasBase = current.numbers.some(Boolean) && current.tracks.some((t) => t.base);
  current.hideShared =
    !selection &&
    !options.mediaId &&
    !current.noIndependent &&
    (!current.ordinary || current.tracks.some((t) => !t.ordinary)) &&
    (current.ordinary ||
      !!current.inherited ||
      (current.hasBase && !current.numbers.includes(0) && options.hideBase !== false));
}

function describeItems(current: SourceModel, equipment: Equipment) {
  const { entry } = current;
  const names = new Map<string, Item>();
  for (const item of equipment.items) for (const event of item.events) names.set(event, item);
  for (const e of current.events) {
    if (entry.hint) {
      e.itemHint = entry.number;
      e.words += ' ' + [entry.name, entry.english].join(' ').toLowerCase();
      continue;
    }
    const item = names.get(e.name);
    if (!item) continue;
    e.itemName = item.name;
    e.words += ' ' + [item.name, item.english, item.id].join(' ').toLowerCase();
  }
}

function attachLinks(current: SourceModel, links: Links, itemEvents: string[] | undefined, equipment?: Equipment) {
  const { entry, stamp } = current;
  if (links.stamp !== stamp)
    throw new SearchError(
      '来源在查询期间发生变化，请刷新',
      'The source changed during the search. Refresh the list.',
    );
  current.warning ||= warningsFor(links)[0];
  if (itemEvents) {
    const matched = new Set(itemEvents);
    if (entry.hint)
      current.warning ||= () =>
        t(
          '仅按编号前缀列出声音，可能含历史版本事件。请核对原名后再导出。',
          'These matches use only the ID prefix and may include older events. Check the original names before exporting.',
        );
    attachEvents(
      current,
      links.events.filter((e) => matched.has(e.name)),
    );
    current.tracks = current.tracks.filter((t) => t.events?.length);
  } else attachEvents(current, links.events);
  if (entry.group === 'item' && equipment && equipment.stamp === stamp) describeItems(current, equipment);
  if (current.numbers.length > 1) {
    for (const e of current.events) if (e.skins) e.skins = e.skins.filter((n) => current.numbers.includes(n));
  }
  if (!current.events.some((e) => e.tracks.length)) current.view = 'media';
  if (![current.tracks, current.lobbyTracks].some((rows) => rows.some((t) => t.type === current.type)))
    current.type = 'ALL';
}

async function reuseCatalog(current: SourceModel, cached: CachedSource, source: Source) {
  const { signal } = current;
  const probe: Pick<Media, 'stamp'> = await api('media', { ...cached.scope, known_stamp: cached.stamp }, signal);
  if (signal.aborted || probe.stamp !== cached.stamp) return false;
  Object.assign(current, cached, { hideShared: cached.ordinary && cached.tracks.some((t) => !t.ordinary) });
  await loadLobby(current, source);
  if (signal.aborted) return false;
  for (const t of current.tracks) if (t.info && 'error' in t.info && t.info.error) delete t.info;
  if (!current.events.some((e) => e.tracks.length)) current.view = 'media';
  return true;
}

async function readLinks(current: SourceModel, catalog: SearchCatalog, media: Media, onMedia: () => void) {
  const { entry, signal, scope } = current;
  if (entry.group === 'item' && (catalog.equipment?.stamp !== media.stamp || !entry.events)) {
    try {
      await loadItems(current, catalog);
    } catch (error) {
      if (signal.aborted) return;
      if (error instanceof ServiceDisconnected) throw error;
      current.warning = warningFor(error);
    }
  }
  if (signal.aborted) return;
  const itemEvents = entry.events ? catalog.entries.find((e) => e.id === entry.id)?.events : undefined;
  if (entry.events && (!itemEvents || catalog.equipment?.stamp !== media.stamp)) {
    throw new SearchError(
      '当前来源无法确认此装备，请重新选择',
      'Could not verify this item in the current source. Choose it again.',
    );
  }
  if (!entry.events && current.view === 'media' && current.tracks.length) onMedia();
  const links: Links = media.events
    ? { stamp: media.stamp, events: media.events }
    : await api('relations', scope, signal);
  if (!signal.aborted) attachLinks(current, links, itemEvents, catalog.equipment);
}

// 先显示可用媒体，再补充事件。切换对象后，不把旧响应交给新的目录或视图。
export async function readSource(
  current: SourceModel,
  catalog: SearchCatalog,
  options: ReadOptions,
  onMedia: () => void,
) {
  const { entry, signal, scope, selection, classic } = current;
  const { number, mediaId, delay, previousSharing } = options;
  const { source } = catalog;
  const key = scope.champion && number === undefined && !mediaId ? entry.id : undefined;
  const cached = key && recentSources.get(key);
  if (delay && !cached) {
    await new Promise((resolve) => setTimeout(resolve, 55));
    if (signal.aborted) return;
  }
  let lobbyReady: Promise<void> | undefined;
  try {
    if (entry.unavailable) {
      current.view = 'media';
      current.warning = () =>
        t(
          '当前游戏目录没有这个对象，请在左侧重新选择。',
          'This entry is unavailable in the current game folder. Choose another on the left.',
        );
      return;
    }
    if (selection?.size === 2) {
      lobbyReady = loadLobby(current, source);
      await Promise.all([readFamily(current, classic, source.label), lobbyReady]);
      return;
    }
    if (cached && key) {
      if (await reuseCatalog(current, cached, source)) return;
      if (signal.aborted) return;
      recentSources.delete(key);
    }
    if (scope.champion) {
      const info: Details = await api('details', scope, signal);
      if (signal.aborted) return;
      selectSkins(current, info, number);
      lobbyReady = loadLobby(current, source);
    }
    const withEvents = current.view === 'events' && entry.group !== 'item';
    const media: Media = await api('media', { ...scope, with_events: withEvents }, signal);
    if (signal.aborted) return;
    await resolveSharing(current, media.stamp, previousSharing);
    if (signal.aborted) return;
    setTracks(current, media, source.label, options);
    await lobbyReady;
    if (!signal.aborted) await readLinks(current, catalog, media, onMedia);
  } catch (err) {
    if (signal.aborted) return;
    if (err instanceof ServiceDisconnected) current.interrupted = true;
    current.warning = err instanceof ServiceDisconnected ? undefined : warningFor(err);
    if (entry.events) current.tracks = [];
    if (current.tracks.length) current.view = 'media';
  } finally {
    await lobbyReady;
    if (!signal.aborted) {
      current.busy = false;
      rememberSource(key, current);
    }
  }
}
