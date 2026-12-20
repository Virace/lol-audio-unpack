import { formats, samples } from '../delivery/formats';
import { versionLabel } from '../settings/preferences';
import { formatNumber, t, uiLocale } from '../shared/i18n';
import { label, labelId } from '../shared/labels';
import { sourceLabel } from '../shared/track-labels';
import type { TaskRecord, TaskSummary } from './task-types';
import { modeText } from './task-view';

export function date(value: string, timeOnly = false) {
  if (!value) return '';
  const instant = new Date(value);
  if (Number.isNaN(instant.getTime())) return value;
  return timeOnly
    ? instant.toLocaleTimeString(uiLocale(), { hour12: false })
    : instant.toLocaleString(uiLocale(), { hour12: false });
}

export const text = (parts: unknown[]) => parts.filter(Boolean).join(' · ');

function edition(row: Pick<TaskSummary, 'version' | 'locale' | 'edition_count'>) {
  const { locale, version, edition_count } = row;
  const oldCount = version?.match(/^(\d+) 种版本或语言$/)?.[1];
  const count = edition_count ?? Number(oldCount);
  if (count > 1) {
    const n = formatNumber(count);
    return t(`${n} 种版本或语言`, `${n} versions or languages`);
  }
  return text([version && versionLabel(sourceLabel(version)), locale && sourceLabel(locale)]);
}

export function sourceSummary(record: TaskSummary) {
  const { source_names, object_count, source_lobby, source_media_id } = record;
  if (!source_names) {
    // 旧摘要只有拼好的描述。保留第一个字段中的游戏专名，仅翻译已知的大厅标题和版本数量。
    const [names, ...notes] = (record.sources ?? '').split(' · ');
    const details = notes.map((part) => {
      const kind = labelId(part);
      if (['choose', 'ban', 'sfx'].includes(kind)) return label(kind);
      return edition({ version: part });
    });
    return text([sourceLabel(names), ...details]);
  }
  const names = source_names.map((name) => sourceLabel(name)).join(t('、', ', '));
  const more = object_count && object_count > source_names.length ? t('等', ' and others') : '';
  const media = source_lobby ? label(source_lobby) : source_media_id != null && `ID ${source_media_id}`;
  return text([names + more, media, edition(record)]);
}

export function namingLabel(record: TaskRecord) {
  const language = record.options.naming_language ?? record.naming_language;
  if (language === 'en') return t('自动命名 · 英文', 'Automatic names · English');
  if (language === 'zh') return t('自动命名 · 简体中文', 'Automatic names · Simplified Chinese');
  return t('自动命名 · 简体中文（旧版规则）', 'Automatic names · Simplified Chinese (legacy rules)');
}

export function optionsFor(record: TaskRecord) {
  const o = record.options;
  const filter =
    o.filter === 'category'
      ? t('仅选人', 'Champion select only')
      : label(o.filter && o.filter !== 'all' ? o.filter : 'ALL');
  const audio =
    record.kind === 'batch' && record.action !== 'audit'
      ? [
          filter,
          o.lobby && o.category !== 'Lobby' && t('含选人音频', 'Includes champion select'),
          o.unique_only && t('仅独有', 'Unique audio only'),
        ]
      : [];
  const layout =
    record.action === 'export'
      ? [
          o.format && formats[o.format],
          o.format !== 'wem' && o.sample_format && samples[o.sample_format],
          o.save_as ? t('另存为', 'Save as') : t('默认目录', 'Default folder'),
          o.organized ? t('保留目录结构', 'Keep folders') : t('平铺', 'Flat layout'),
          o.include_version && t('带版本号', 'By version'),
          o.group_type && t('按类型', 'By type'),
          o.group_event && t('按事件', 'By event'),
          o.separate && !o.group_event && t('按来源', 'By source'),
          o.hardlink && t('原件硬链接', 'Hard-linked originals'),
          o.filename,
        ]
      : [];
  return [text([edition(o), ...audio]), text(layout), record.action === 'export' && namingLabel(record)].filter(
    Boolean,
  );
}

export type Names = ReadonlyMap<string, string>;
type ScopeRow = { name: string; parts: string[] };
const skinName = (n: number) => (n === 0 ? t('原皮', 'Base skin') : '#' + n);

function itemRow(
  { id, source, scope, preferred, title, lobby }: TaskRecord['items'][number],
  names: Names,
): ScopeRow {
  const key = scope.champion ?? 'map:' + scope.map;
  const lobbyTitle = lobby || title;
  const kind =
    lobbyTitle || scope.category === 'Lobby' ? label('lobby') : scope.skin_ids?.map(skinName).join(t('、', ', '));
  const name =
    names.get(key) ||
    scope.champion ||
    (scope.map === 0 ? label('common_map') : label('map_number') + ' ' + scope.map);
  return {
    name: text([sourceLabel(name), kind, lobbyTitle ? label(lobbyTitle) : 'ID ' + id]),
    parts: [text([preferred, source?.split(/[\\/]/).pop()])],
  };
}

export function scopeRows({ targets, items, options }: TaskRecord, names: Names, limit: number) {
  // 单条勾选可能跨整库。按显示范围格式化，避免展开一份看不见的清单。
  if (!targets.length)
    return { count: items.length, rows: items.slice(0, limit).map((item) => itemRow(item, names)) };
  const groups = new Map<string, ScopeRow>();
  for (const target of targets) {
    const key = target.object || target.id;
    let group = groups.get(key);
    if (!group) {
      group = { name: sourceLabel(target.name || names.get(target.id) || target.id), parts: [] };
      groups.set(key, group);
    }
    const skins =
      target.id.startsWith('map:') || options.category === 'Lobby'
        ? ''
        : target.skins?.length
          ? target.skins.map(skinName).join(t('、', ', '))
          : t('全部皮肤', 'All skins');
    const failed = target.failed_count && formatNumber(target.failed_count);
    group.parts.push(
      text([modeText(target.mode), target.id, skins, failed && t(`${failed} 个失败项`, `${failed} failed`)]),
    );
  }
  return { count: groups.size, rows: [...groups.values()].slice(0, limit) };
}
