import { batchFormats as formats, batchSamples as samples } from '../delivery/formats';
import type { settings } from '../settings/preferences';
import type { Task, TaskContext } from '../tasks/task-types';
import type { SkinSelection } from '../skins/skin-model';
import { organizedOptions } from '../tasks/task-view';
import { cleanPath } from '../shared/paths';

export const actions = { archive: '保存到媒体库', export: '导出音频', audit: '检查事件' };
export const modes = { archive: '批量入库', export: '音频导出', audit: '事件检查' };
export const filters = { all: '全部', VO: '语音', SFX: '音效', MUS: '音乐', onlyLobby: '仅选人' };
export const lobbyLabels = {
  all: '选用语音、禁用语音和选人音效',
  VO: '选用语音和禁用语音',
  SFX: '选人音效',
  MUS: '',
  onlyLobby: '',
};
import type { Entry, Source } from '../shared/game-source';
export type { Entry, Source } from '../shared/game-source';
export type BatchContext = Omit<TaskContext, 'source'> & {
  source: Source | null;
  settings: typeof settings;
  task?: Task | null;
  choose: () => void;
  pick: (kind: 'directory') => Promise<string | null>;
  start: (payload: BatchPayload) => Promise<unknown>;
};

type Target = { id: string; skins: number[] | null };
export type ObjectRange = { group: Entry[]; targets: Target[] };
export type BatchState = {
  selected: SkinSelection;
  preset: string;
  tab: string;
  search: string;
  action: keyof typeof actions;
  filter: keyof typeof filters;
  lobby: boolean;
  unique_only: boolean;
  output: string;
  saveAs: boolean;
  organized: boolean;
  includeVersion: boolean;
  advanced: boolean;
  format: keyof typeof formats;
  sample_format: keyof typeof samples;
  hardlink: boolean;
  group_type: boolean;
  group_event: boolean;
  separate: boolean;
};
export type Patch = (changes: Partial<BatchState>) => void;
export type BatchDraft = {
  key: string;
  defaultOutput: string;
  state: BatchState;
  scroll: number;
};

export function defaultOutput(output: string) {
  return { output, saveAs: false, organized: false, includeVersion: false };
}

// 同一范围切页后恢复选择。手动提交的版本原样保留，来源文件变化独立使缓存失效。
export function loadDraft(source: Source, options: typeof settings, previous?: BatchDraft): BatchDraft {
  const { scope, builds, source_stamp, entries } = source;
  const key = JSON.stringify([scope, builds, source_stamp, entries.map((e) => [e.id, e.prime_alias])]);
  const retained = previous?.key === key ? previous : undefined;
  const { output, hardlink, group_type, group_event, separate } = options;
  return {
    key,
    defaultOutput: output,
    scroll: retained?.scroll ?? 0,
    state: {
      selected: new Map(),
      preset: '',
      tab: 'all',
      search: '',
      action: 'export',
      filter: 'all',
      lobby: true,
      unique_only: false,
      advanced: false,
      ...(retained?.state ?? defaultOutput(output)),
      ...(retained && retained.defaultOutput !== output && defaultOutput(output)),
      hardlink,
      group_type,
      group_event,
      separate,
      format: Object.hasOwn(formats, options.format) ? options.format : 'wav',
      sample_format: Object.hasOwn(samples, options.sample_format) ? options.sample_format : 'pcm16',
    },
  };
}

export const onlyLobby = (state: BatchState) => state.action !== 'audit' && state.filter === 'onlyLobby';
export const onlyMusic = (state: BatchState) => state.action !== 'audit' && state.filter === 'MUS';

export function scopeHint(unique: boolean, lobby: boolean, includesMap: boolean) {
  if (!unique) return lobby ? '包含所选模式的共用选人音频。' : '包含所选皮肤共用的声音，无需另选原皮。';
  if (lobby) return '若选普通模式，保留全部选人音频。经典模式只取与普通版不同的选人音频。';
  return (
    '普通皮肤跳过与原皮或主款共用的声音，已选原皮保留。经典模式只取普通版所有皮肤都没有的声音。' +
    (includesMap ? '地图不受影响。' : '')
  );
}

// 确认框与提交共用此快照，避免确认期间的音乐查询改变处理范围。
export function buildPayload(
  source: Source,
  state: BatchState,
  range: { selected: ObjectRange[]; hasHero: boolean },
) {
  const { scope, builds, source_stamp } = source;
  const { action, filter, format } = state;
  const { selected, hasHero } = range;
  const isExport = action === 'export';
  if (!selected.length) throw new Error('本次没有可用目标');
  const targets = selected.flatMap(({ group, targets }) =>
    targets.map((target) => ({
      ...target,
      object: group[0].id,
      name: group[0].name,
      mode: group.length > 1 ? (target.id === group[0].id ? '普通' : '经典') : '',
    })),
  );
  const shared = {
    kind: 'batch' as const,
    action,
    scope,
    builds,
    source_stamp,
    targets,
    filter: action === 'audit' ? ('all' as const) : filter === 'onlyLobby' ? ('category' as const) : filter,
    category: onlyLobby(state) ? 'Lobby' : '',
    lobby: hasHero && (onlyLobby(state) || (action !== 'audit' && state.lobby && !!lobbyLabels[filter])),
    unique_only: hasHero && action !== 'audit' && state.unique_only,
    label: actions[action] + ' · ' + selected.length + ' 个对象' + (isExport ? ' · ' + formats[format] : ''),
  };
  if (!isExport) return shared;
  const output = cleanPath(state.output);
  if (!output) throw new Error('请选择导出目录');
  const layout = organizedOptions(!state.saveAs || state.organized, state.saveAs && state.includeVersion, state);
  return {
    ...shared,
    ...layout,
    output,
    format,
    sample_format: state.sample_format,
    save_as: state.saveAs,
    separate: layout.group_event || (layout.organized && state.separate && hasHero),
    hardlink: state.hardlink && format !== 'wav',
  };
}
export type BatchPayload = ReturnType<typeof buildPayload>;
