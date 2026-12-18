import { basename, types, orderEvents, groups } from './catalog';
import { available, choice } from './sound-selection';
import type { Group, Row, Track } from '../shared/track-types';
import type { Model } from './filter-results';

type Search = Model & { mixed?: boolean; busy: boolean; interrupted?: boolean; review?: object };

export function flattenGroups(model: Search, source: Omit<Group, 'start'>[]) {
  const rows: Row[] = [];
  const list = source.slice();
  if (!model.review && model.view === 'events') orderEvents(list);
  const indexed = list.map((group) => {
    const start = rows.length;
    for (const t of group.list) rows.push({ t, e: group.e, index: rows.length });
    return { ...group, start };
  });
  const count = new Set(rows.map((r) => choice(r.t))).size;
  const hidden =
    !model.review && model.hideShared
      ? Math.max(
          0,
          new Set(groups({ ...model, hideShared: false }).flatMap((g) => g.list.map(choice))).size - count,
        )
      : 0;
  const events = list.filter((g) => g.e).length;
  const interrupted = model.interrupted && !model.review && !rows.length;
  const summary = interrupted
    ? ''
    : (events ? events + ' 个事件 · ' : '') +
      count +
      (model.mixed ? ' 份音频' : ' 个媒体位置') +
      (hidden ? ' · 已隐藏 ' + hidden + ' 条共享' : '');
  const empty = {
    message: model.review
      ? '清单已空。可以撤销选择或返回查找。'
      : model.busy || interrupted
        ? ''
        : model.view === 'events' && !model.events.length
          ? '没有可用事件关系，请切换到按媒体浏览。'
          : hidden
            ? model.noIndependent
              ? '这款皮肤没有独立音频。'
              : '当前匹配的声音均为共用音频。'
            : '当前筛选没有命中，换个关键词或清除筛选。',
    reveal: !model.busy && !interrupted && hidden > 0,
  };
  return { list: indexed, rows, available: available(rows), summary, empty };
}

export function retainFocus(rows: Row[], target: Row | undefined, keepStream: boolean) {
  if (target) {
    const match =
      rows.find((row) => row.t.key === target.t.key && row.e === target.e) ||
      rows.find((row) => row.t.key === target.t.key);
    if (match) return match;
    // 单皮肤与多皮肤可能关联同一物理位置。保留已打开的流，并标出它在当前范围内的行。
    const alias = target.t.position ? rows.find((row) => row.t.position === target.t.position) : undefined;
    if (keepStream) return { ...target, index: alias?.index ?? -1 };
    if (alias) return alias;
  }
  return rows.find((row) => !row.t.issue);
}

export function trackTitle({ t, e }: Pick<Row, 't' | 'e'>, index: number) {
  if (t.title) return t.title;
  const group = e?.label || e?.category || basename(t.source).replace(/_audio\w*\.(bnk|wpk)$/i, '');
  return group + (e ? ' · ' + types[t.type] + ' #' + (index + 1) : ' · ' + t.id);
}

export function exportTrack({ t, e }: Row): Track {
  return { ...t, preferred: e?.name || t.preferred || t.events?.[0]?.name };
}
