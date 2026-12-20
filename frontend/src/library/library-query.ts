import { settings } from '../settings/preferences';
import { localizedError, requestSuffix, type ErrorRecord } from '../shared/http';
import { t } from '../shared/i18n';
import type { Row, SelectionItem, Track, TrackScope } from '../shared/track-types';

export type Entry = {
  id: string;
  name: string;
  group: 'champion' | 'map';
  number?: number;
  prime_alias?: string;
  numbers?: number[];
  title?: string;
};
export type Target = { id: string; label: string; count: number; entry: Entry };
export type Edition = { id: string; locale: string; patch?: string; label: string; count: number };
export type Directory = { targets: Target[]; versions: Edition[] };
export type LibraryWarnings = {
  warnings: string[];
  warning_details?: (ErrorRecord & { request_id?: string })[];
};
export type Page = Directory &
  LibraryWarnings & {
    total: number;
    page: number;
    pages: number;
    tracks: Track[];
    skins: Record<string, string>;
  };

export function warningText({ warnings, warning_details }: LibraryWarnings) {
  return warnings
    .map((warning, i) => {
      const detail = warning_details?.[i];
      return detail ? (localizedError(detail) || warning) + requestSuffix(detail.request_id) : warning;
    })
    .join(' · ');
}

export type Filters = {
  starred: boolean;
  order: string;
  group: string;
  version: string;
  locale: string;
  mode: string;
  section: string;
  skins: number[];
  kind: string;
  tag: string;
  search: string;
  recent: boolean;
};

export function initialFilters(): Filters {
  return {
    starred: false,
    order: 'hero',
    group: '',
    version: '',
    locale: '',
    mode: '',
    section: '',
    skins: [],
    kind: 'ALL',
    tag: '',
    search: '',
    recent: false,
  };
}

export function editionKey(edition: Edition) {
  return settings.ignore_revision && edition.patch ? edition.patch : edition.id;
}

export function directoryQuery({ version, locale, mode }: Filters) {
  return { version, locale, mode, group_modes: true };
}

export function pageQuery(filters: Filters) {
  const { section, recent, kind, tag, skins, search } = filters;
  return {
    ...directoryQuery(filters),
    target: section,
    recent,
    search,
    type: kind === 'ALL' ? '' : kind,
    tag,
    skins,
  };
}

type Location = Pick<Track, 'id' | 'source' | 'scope'>;
export type Selection = LibraryWarnings & {
  total: number;
  selection: { scope: TrackScope; sources: Record<string, [number, string | null][]> }[];
};

// 同一份声音可能对应不同版本、对象和容器。旧收藏缺少入库凭据时只认原查询的 key。
export function locationKey(track: Location & { key?: string }, identity = track.scope.library) {
  if (!identity) {
    if (!track.key)
      throw new Error(
        t('媒体库缺少版本信息，请刷新后重新选择', 'Missing library version. Refresh and select the audio again.'),
      );
    return track.key;
  }
  const object = track.scope.champion?.toLowerCase() ?? 'map-' + track.scope.map;
  return JSON.stringify([identity, object, track.id, track.source]);
}

// 服务端只返回位置和首选事件。核对整批完成后再合并，取消或失效不能更改已有勾选。
export function checkedSelection(result: Selection, count: number, rows: Row[]) {
  const mismatch = t(
    '媒体库已变化，请刷新后重新选择',
    'The library has changed. Refresh and select the audio again.',
  );
  if (result.warnings.length || result.total !== count) throw new Error(warningText(result) || mismatch);
  const items = new Map<string, SelectionItem>();
  for (const { scope, sources } of result.selection) {
    for (const [source, numbers] of Object.entries(sources)) {
      for (const [id, preferred] of numbers) {
        const item = { scope, source, id, preferred, stamp: scope.library };
        items.set(locationKey(item), item);
      }
    }
  }
  if (items.size !== count || rows.some(({ t }) => !items.has(locationKey(t)))) throw new Error(mismatch);
  return items;
}
