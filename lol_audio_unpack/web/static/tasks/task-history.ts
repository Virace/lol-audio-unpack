import { formats } from '../delivery/formats';
import { versionLabel } from '../settings/preferences';
import type { TaskRecord } from './task-types';

const content = { all: '全部', VO: '语音', SFX: '音效', MUS: '音乐', category: '仅选人' };
export const date = (value: string) => value?.slice(0, 19).replace('T', ' ') || '';
export const text = (parts: unknown[]) => parts.filter(Boolean).join(' · ');

export function optionsFor(record: TaskRecord) {
  const o = record.options;
  const audio =
    record.kind === 'batch' && record.action !== 'audit'
      ? [content[o.filter || 'all'], o.lobby && o.category !== 'Lobby' && '含选人音频', o.unique_only && '仅独有']
      : [];
  const layout =
    record.action === 'export'
      ? [
          o.format && formats[o.format],
          o.format !== 'wem' && o.sample_format?.toUpperCase(),
          o.save_as ? '另存为' : '默认目录',
          o.organized ? '保留目录结构' : '平铺',
          o.include_version && '带版本号',
          o.group_type && '按类型',
          o.group_event && '按事件',
          o.separate && !o.group_event && '按来源',
          o.hardlink && '原件硬链接',
          o.filename,
        ]
      : [];
  return [text([versionLabel(o.version ?? ''), o.locale, ...audio]), text(layout)].filter(Boolean);
}

export type Names = ReadonlyMap<string, string>;
type ScopeRow = { name: string; parts: string[] };
const skinName = (n: number) => (n === 0 ? '原皮' : '#' + n);

function itemRow({ id, source, scope, preferred, title }: TaskRecord['items'][number], names: Names): ScopeRow {
  const key = scope.champion ?? 'map:' + scope.map;
  const kind = title || scope.category === 'Lobby' ? '大厅' : scope.skin_ids?.map(skinName).join('、');
  const label = names.get(key) || scope.champion || '地图 ' + scope.map;
  return {
    name: text([label, kind, title || 'ID ' + id]),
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
      group = { name: target.name || names.get(target.id) || target.id, parts: [] };
      groups.set(key, group);
    }
    const skins =
      target.id.startsWith('map:') || options.category === 'Lobby'
        ? ''
        : target.skins?.length
          ? target.skins.map(skinName).join('、')
          : '全部皮肤';
    group.parts.push(
      text([target.mode, target.id, skins, target.failed_count && target.failed_count + ' 个失败项']),
    );
  }
  return { count: groups.size, rows: [...groups.values()].slice(0, limit) };
}
