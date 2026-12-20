import { api, ServiceDisconnected } from '../shared/http';
import { t as text } from '../shared/i18n';
import { label, labelId } from '../shared/labels';
import { detailId, entryName, tagId } from '../shared/track-labels';
import { heroKeywords } from '../shared/hero-search';
import { libraryQuery, matchesLabel, type Word } from '../shared/sound-query';
import { editionKey, locationKey, type Edition, type Filters } from './library-query';
import type { Track } from '../shared/track-types';

export type FavoriteGroup = { key: string; label: string; count: number };

// 播放器对象可能包含循环引用的事件图，收藏只保存复原位置和展示所需的字段。
function favoriteRecord(track: Track) {
  const {
    key,
    scope,
    stamp,
    id,
    source,
    owner,
    context,
    type,
    title,
    bytes,
    lobby,
    asset_id,
    origin,
    preferred,
    version,
    object,
    category,
    group,
    tag,
    detail,
    mode,
    event,
  } = track;
  return {
    key,
    scope,
    stamp,
    id,
    source,
    owner,
    context,
    type,
    title,
    bytes,
    lobby,
    asset_id,
    origin,
    preferred,
    version,
    object,
    category,
    group,
    tag,
    detail,
    mode,
    event,
  };
}

export class Favorites {
  private records = new Map<string, Track>();
  private locations = new Map<string, Track>();
  locales: string[] = [];

  get count() {
    return this.records.size;
  }

  get items() {
    return [...this.records.values()];
  }

  replace(items: Track[]) {
    this.records = new Map(items.map((t) => [t.key, t]));
    this.locations.clear();
    const locales = new Set<string>();
    for (const t of this.records.values()) {
      if (t.scope.locale) locales.add(t.scope.locale);
      this.locations.set(locationKey(t), t);
      // 游戏与离线位置的 key 不同，origin 保留当时的来源凭据。
      if (t.origin) this.locations.set(locationKey(t, t.origin), t);
    }
    this.locales = [...locales];
  }

  find(t: Track) {
    return (
      this.records.get(t.key) ??
      this.locations.get(locationKey(t)) ??
      (t.origin ? this.locations.get(locationKey(t, t.origin)) : undefined)
    );
  }

  async save(track: Track, active: boolean) {
    const favorite = favoriteRecord(track);
    const result = await api('profile-update', { favorite, active });
    if (active && !result.favorite?.scope.library)
      throw new Error(
        text(
          '当前服务未支持收藏入库，请重启 lau-web。',
          'Restart lau-web to enable saving favorites to the library.',
        ),
      );
    const rest = this.items.filter((item) => item.key !== track.key);
    this.replace(active ? [result.favorite, ...rest] : rest);
  }

  async archiveLegacy() {
    const legacy = this.items.filter((t) => !t.scope.library);
    let failed = 0,
      savedCount = 0;
    for (const t of legacy) {
      try {
        const saved = await api('archive-favorite', { key: t.key });
        if (saved && this.records.get(t.key) === t) this.records.set(t.key, { ...t, scope: saved.scope });
        savedCount++;
      } catch (error) {
        if (error instanceof ServiceDisconnected) break;
        failed++;
      }
    }
    if (legacy.length) this.replace(this.items);
    return { failed, saved: savedCount };
  }
}

function groupId(t: Track) {
  const group = labelId(t.group || '');
  return group === 'music' && tagId(t) === 'music_sfx' ? 'music_sfx' : group;
}

function directoryKey(t: Track, order: string) {
  if (order === 'hero') return t.scope.champion ? 'hero:' + t.scope.champion.toLowerCase() : t.object || 'other';
  if (t.lobby) return 'lobby';
  const ids = [groupId(t), tagId(t)].filter(Boolean);
  return [...new Set(ids)].join(' · ') || t.event || t.preferred || 'unlinked_events';
}

function directoryName(track: Track, name: string, order: string) {
  if (order !== 'hero')
    return name
      .split(' · ')
      .map((part) => label(part))
      .join(' · ');
  if (!track.object && !track.scope.champion) return label('other');
  return entryName({
    name,
    group: track.scope.champion ? 'champion' : 'map',
    number: track.scope.map,
    id: track.scope.champion,
  });
}

// 旧收藏缺少 detail。只还原已确认的事件说明，保留未知值及原始收藏凭据。
function identifiers(t: Track) {
  if (t.lobby) return ['lobby', 'champion_select', t.lobby];
  const ids = [groupId(t), tagId(t), detailId(t)];
  if (t.scope.skin_ids?.includes(0) || t.owner?.endsWith(' · 原皮肤')) ids.push('base_skin');
  return ids;
}

function searchText(t: Track, name: string, ids: string[]) {
  return [
    t.version,
    t.context,
    t.object,
    t.owner,
    t.title,
    t.event,
    t.preferred,
    t.source,
    t.id,
    name,
    ...ids.flatMap((id) => [label(id, 'zh'), label(id, 'en')]),
    t.mode && label(t.mode, 'zh'),
    t.mode && label(t.mode, 'en'),
    t.scope.champion,
    t.scope.map != null ? 'map ' + t.scope.map : '',
    heroKeywords(t.scope.champion),
    t.scope.locale,
    t.category,
    label(t.type, 'zh'),
    label(t.type, 'en'),
  ]
    .join(' ')
    .toLowerCase();
}

function matches(t: Track, name: string, terms: Word[]) {
  if (!terms.length) return true;
  let ids: string[] | undefined, words: string | undefined;
  return terms.every((term) => {
    if (term.kind === 'id') return t.id === Number(term.value);
    if (term.kind === 'type') return t.type === term.value;
    ids ??= identifiers(t);
    if (term.kind === 'text') {
      words ??= searchText(t, name, ids);
      return words.includes(term.value);
    }
    return matchesLabel(term, ids);
  });
}

export function filterFavorites(items: Track[], versions: Edition[], filters: Filters) {
  const { order, version, locale, kind, tag, search } = filters;
  const terms = libraryQuery(search);
  const members = new Set(versions.filter((v) => editionKey(v) === version).map((v) => v.id));
  // 不同语言的同一英雄共用一组，保留每条记录的原始显示名。
  const labels = new Map<string, { name: string; track: Track }>();
  const tracks = items.map((t) => {
    const key = directoryKey(t, order);
    if (order === 'hero' && t.scope.champion) {
      if (!labels.has(key) || t.scope.locale === 'zh_CN')
        labels.set(key, { name: t.object || t.scope.champion, track: t });
    } else labels.set(key, { name: key, track: t });
    return { t, key };
  });
  const group = labels.has(filters.group) ? filters.group : '';
  const counts = new Map<string, number>();
  if (group) counts.set(group, 0);
  const filtered = tracks.filter(({ t, key }) => {
    if ((version && (!t.scope.library || !members.has(t.scope.library))) || (locale && t.scope.locale !== locale))
      return false;
    if (kind !== 'ALL' && t.type !== kind) return false;
    if (tag && (t.lobby ? 'lobby' : tagId(t)) !== labelId(tag)) return false;
    if (!matches(t, labels.get(key)!.name, terms)) return false;
    counts.set(key, (counts.get(key) || 0) + 1);
    return true;
  });
  const groups = [...counts]
    .map(([key, count]) => {
      const { name, track } = labels.get(key)!;
      return {
        key,
        get label() {
          return directoryName(track, name, order);
        },
        count,
      };
    })
    .sort((a, b) => labels.get(a.key)!.name.localeCompare(labels.get(b.key)!.name, 'zh-CN', { numeric: true }));
  groups.unshift({
    key: '',
    get label() {
      return text('全部收藏', 'All favorites');
    },
    count: filtered.length,
  });
  // 只记录过游戏位置的旧收藏，等连接游戏后再补存，离线页不回查游戏。
  const rows = filtered
    .filter((item) => !group || item.key === group)
    .map(({ t }, index) => ({
      t: t.scope.library
        ? t
        : {
            ...t,
            get issue() {
              return text(
                '尚未入库，请连接游戏目录后补存',
                'Connect the game folder to save this favorite to your library.',
              );
            },
          },
      index,
    }));
  return { group, groups, rows };
}
