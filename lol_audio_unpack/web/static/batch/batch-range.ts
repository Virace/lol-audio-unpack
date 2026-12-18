import { entryMatcher } from '../shared/hero-search';
import { onlyLobby, onlyMusic } from './batch-model';
import type { BatchState, Entry, ObjectRange } from './batch-model';
import type { SkinSelection } from '../skins/skin-model';
import type { batchMusic } from './batch-matches';

export type Music = ReturnType<typeof batchMusic>;
type Target = ObjectRange['targets'][number];
type Failure = { id: string; error: string; checked: boolean };

// 头像和计数以英雄为单位，选择和提交保留各个模式自己的内部名与皮肤序号。
export function groupEntries(entries: Entry[]) {
  const groups = new Map(entries.filter((e) => !e.special).map((e) => [e.id, [e]]));
  for (const entry of entries) {
    if (!entry.special) continue;
    const group = entry.prime_alias && groups.get(entry.prime_alias);
    if (group && group.length === 1) group.push(entry);
    else groups.set(entry.id, [entry]);
  }
  return groups;
}

export function selectObjects(previous: SkinSelection, items: ObjectRange[], add: boolean) {
  // 在“已选”页也只处理操作发生时的可见集合，不覆盖已有的皮肤细选。
  const selected = new Map(previous);
  for (const { group } of items) {
    if (add && group.some((e) => selected.has(e.id))) continue;
    for (const { id } of group) {
      if (add) selected.set(id, null);
      else selected.delete(id);
    }
  }
  return { selected, preset: '' };
}

export function selectPreset(entries: Entry[], value: string, lobby: boolean) {
  const selected: SkinSelection = new Map();
  for (const e of entries) {
    if (lobby && e.group === 'map') continue;
    if (value === 'all' || e.group === value || (value === 'classic' && e.special)) selected.set(e.id, null);
  }
  const tab = value === 'classic' ? 'selected' : value === 'clear' ? 'all' : value;
  return { selected, preset: value, tab, search: '' };
}

function matchingMusic(targets: Target[], music: Music, checked: boolean) {
  const hits: Target[] = [];
  const failures: Failure[] = [];
  for (const { id, skins } of targets) {
    const row = music.get(id);
    if (!row) return null;
    if (row.error !== undefined) {
      failures.push({ id, error: row.error, checked });
      continue;
    }
    const numbers = row.skins.map((s) => s.skin).filter((number) => !skins || skins.includes(number));
    if (numbers.length) hits.push({ id, skins: numbers });
  }
  return { hits, failures };
}

// 查找过程只收窄有效范围，不改用户选择。勾选过的来源要优先查，未勾选的只查当前检索范围。
export function contentRange(state: BatchState, groups: Map<string, Entry[]>, music: Music) {
  const test = entryMatcher(state.search);
  const available: ObjectRange[] = [],
    selected: ObjectRange[] = [],
    visible: ObjectRange[] = [];
  const failures: Failure[] = [],
    chosen: string[][] = [],
    others: string[][] = [];
  let pending = 0,
    waiting = false,
    incomplete = false,
    found = 0,
    hidden = 0,
    maps = 0;
  for (const group of groups.values()) {
    const [entry] = group;
    const checked = group.some((e) => state.selected.has(e.id));
    const current =
      (state.tab === 'all' || state.tab === entry.group || (state.tab === 'selected' && checked)) &&
      group.some(test);
    let targets = group
      .filter((e) => !checked || state.selected.has(e.id))
      .map(({ id }) => ({ id, skins: state.selected.get(id) ?? null }));
    if (entry.group === 'map') {
      maps++;
      if (onlyLobby(state)) continue;
    } else if (onlyMusic(state)) {
      const needed = checked || current;
      if (needed) (checked ? chosen : others).push(targets.map((t) => t.id));
      const result = matchingMusic(targets, music, checked);
      if (!result) {
        if (needed) pending++;
        else incomplete = true;
        if (checked) waiting = true;
        continue;
      }
      if (needed) failures.push(...result.failures);
      targets = result.hits;
      if (!targets.length) {
        if (needed && !result.failures.length) hidden++;
        continue;
      }
      if (needed) found++;
    }
    const item = { group, targets };
    available.push(item);
    if (checked) selected.push(item);
    if (current) visible.push(item);
  }
  return {
    available,
    selected,
    visible,
    failures,
    pending,
    waiting,
    incomplete,
    found,
    hidden,
    maps,
    requests: [...chosen, ...others],
    hasHero: selected.some(({ group }) => group[0].group === 'champion'),
    includesMap: selected.some(({ group }) => group[0].group === 'map'),
  };
}
export type BatchRange = ReturnType<typeof contentRange>;

export function scopeLabel([entry, classic]: Entry[], selected: SkinSelection) {
  const ordinary = selected.get(entry.id);
  const special = classic && selected.get(classic.id);
  if (classic && ordinary !== undefined && special !== undefined) {
    if (ordinary === null && special === null) return '普通＋经典';
    if (ordinary?.length === 1 && special?.length === 1 && ordinary[0] === special[0])
      return '双模式 #' + ordinary[0];
    return '双模式自选';
  }
  const mode = classic ? (special !== undefined ? '经典' : '普通') : '';
  const skins = special !== undefined ? special : ordinary;
  if (!skins) return mode ? '仅' + mode + '模式' : '全部皮肤';
  if (skins.length === 1) return !skins[0] ? mode + '原皮肤' : (mode || '皮肤') + ' #' + skins[0];
  return (mode || '已选') + ' ' + skins.length + ' 款';
}
