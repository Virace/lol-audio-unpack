import { basename, orderEvents, groups, eventLabel } from './catalog';
import { formatNumber, t as tr, type Language } from '../shared/i18n';
import { label } from '../shared/labels';
import { trackName } from '../shared/track-labels';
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
  const summary = () =>
    interrupted
      ? ''
      : (events ? formatNumber(events) + tr(' 个事件 · ', events === 1 ? ' event · ' : ' events · ') : '') +
        formatNumber(count) +
        (model.mixed
          ? tr(' 份音频', count === 1 ? ' sound' : ' sounds')
          : tr(' 个媒体位置', count === 1 ? ' location' : ' locations')) +
        (hidden
          ? tr(
              ` · 已隐藏 ${formatNumber(hidden)} 条共享`,
              ` · ${formatNumber(hidden)} shared sound${hidden === 1 ? '' : 's'} hidden`,
            )
          : '');
  const empty = {
    message: () =>
      model.review
        ? tr(
            '清单已空。可以撤销选择或返回查找。',
            'Your selection is empty. Undo the last change or return to search.',
          )
        : model.busy || interrupted
          ? ''
          : model.view === 'events' && !model.events.length
            ? tr(
                '没有可用事件关系，请切换到按媒体浏览。',
                'No event links are available. Switch to Media to browse sounds.',
              )
            : hidden
              ? model.noIndependent
                ? tr('这款皮肤没有独立音频。', 'This skin has no unique audio.')
                : tr('当前匹配的声音均为共用音频。', 'All matching sounds are shared.')
              : tr(
                  '当前筛选没有命中，换个关键词或清除筛选。',
                  'No matches. Try another term or clear the filters.',
                ),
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

export function trackTitle({ t, e }: Pick<Row, 't' | 'e'>, index: number, lang?: Language) {
  if (t.title) return lang === 'zh' ? t.title : trackName(t);
  const group =
    (e && eventLabel(e, lang)) || e?.category || basename(t.source).replace(/_audio\w*\.(bnk|wpk)$/i, '');
  return group + (e ? ' · ' + label(t.type, lang) + ' #' + (index + 1) : ' · ' + t.id);
}

export function exportTrack({ t, e }: Row): Track {
  return { ...t, preferred: e?.name || t.preferred || t.events?.[0]?.name };
}
