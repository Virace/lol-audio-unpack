import { ServiceDisconnected } from '../shared/http';
import { api } from '../shared/common';
import { types } from '../find/catalog';
import { heroKeywords } from '../shared/hero-search';
import { libraryQuery } from '../shared/sound-query';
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
    if (active && !result.favorite?.scope.library) throw new Error('当前服务未支持收藏入库，请重启 lau-web。');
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

function directoryKey(t: Track, order: string) {
  if (order === 'hero') return t.scope.champion ? 'hero:' + t.scope.champion.toLowerCase() : t.object || '其他';
  if (t.lobby) return '大厅';
  return [...new Set([t.group, t.tag].filter(Boolean))].join(' · ') || t.event || t.preferred || '未关联事件';
}

function matches(t: Track, label: string, terms: string[]) {
  if (!terms.length) return true;
  const slot = t.tag && /^[PQWER]$/.test(t.tag) ? t.tag + '技能' : '';
  const text = [
    slot,
    t.version,
    t.context,
    t.object,
    t.owner,
    t.title,
    t.event,
    t.preferred,
    t.id,
    t.group,
    t.tag,
    label,
    t.scope.champion,
    heroKeywords(t.scope.champion),
    t.scope.locale,
    t.category,
    types[t.type],
  ]
    .join(' ')
    .toLowerCase();
  return terms.every((term) => {
    const id = term.match(/^id:(\d+)$/) || (terms.length === 1 && term.match(/^(\d+)$/));
    return id ? t.id === Number(id[1]) : text.includes(term);
  });
}

export function filterFavorites(items: Track[], versions: Edition[], filters: Filters) {
  const { order, version, locale, kind, tag, search } = filters;
  const terms = libraryQuery(search);
  const members = new Set(versions.filter((v) => editionKey(v) === version).map((v) => v.id));
  // 不同语言的同一英雄共用一组，保留每条记录的原始显示名。
  const labels = new Map<string, string>();
  const tracks = items.map((t) => {
    const key = directoryKey(t, order);
    if (order === 'hero' && t.scope.champion) {
      if (!labels.has(key) || t.scope.locale === 'zh_CN') labels.set(key, t.object || t.scope.champion);
    } else labels.set(key, key);
    return { t, key };
  });
  const group = labels.has(filters.group) ? filters.group : '';
  const counts = new Map<string, number>();
  if (group) counts.set(group, 0);
  const filtered = tracks.filter(({ t, key }) => {
    if ((version && (!t.scope.library || !members.has(t.scope.library))) || (locale && t.scope.locale !== locale))
      return false;
    if (kind !== 'ALL' && t.type !== kind) return false;
    if (tag && (t.lobby ? '大厅' : t.tag) !== tag) return false;
    if (!matches(t, labels.get(key)!, terms)) return false;
    counts.set(key, (counts.get(key) || 0) + 1);
    return true;
  });
  const groups = [...counts]
    .map(([key, count]) => ({ key, label: labels.get(key)!, count }))
    .sort((a, b) => a.label.localeCompare(b.label, 'zh-CN', { numeric: true }));
  groups.unshift({ key: '', label: '全部收藏', count: filtered.length });
  // 只记录过游戏位置的旧收藏，等连接游戏后再补存，离线页不回查游戏。
  const rows = filtered
    .filter((item) => !group || item.key === group)
    .map(({ t }, index) => ({
      t: t.scope.library ? t : { ...t, issue: '尚未入库，请连接游戏目录后补存' },
      index,
    }));
  return { group, groups, rows };
}
