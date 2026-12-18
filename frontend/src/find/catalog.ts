import { soundQuery } from '../shared/sound-query';
import { choice } from './sound-selection';
import type { Model, Option } from './filter-results';
import type { EventInfo, Group, Section, Track } from '../shared/track-types';

export type RawTrack = Omit<Track, 'scope' | 'key' | 'context' | 'events'>;
export type RawEvent = Omit<EventInfo, 'label' | 'words' | 'tracks' | 'subjects' | 'group' | 'targets'> & {
  targets: [number, string][];
  group?: string;
  subjects?: Section['subjects'];
  subject?: Section['subjects'][number];
};
type EventModel = {
  tracks: Track[];
  events?: EventInfo[];
  parentEvents?: Set<string>;
  abilities: Record<string, string>;
};
type CatalogModel = Model & { mixed?: boolean; busy?: boolean };
type Result = Omit<Group, 'start'>;

// 标签只帮助检索。关联和位置始终来自服务端的本版声明。
export { types } from '../shared/track-types';
const families = [
  '大厅',
  '战斗',
  '技能',
  '互动',
  '行动',
  '对局',
  '音乐',
  '界面与提示',
  '玩法',
  '场景',
  '模式',
  '其他',
];
// 大厅 OGG 有可浏览的分类，没有 Wwise 事件名、动作或皮肤归属。
const lobbySection = { group: '大厅', tag: '选人阶段', subjects: [] };
const order = [
  '攻击',
  '击杀',
  '助攻',
  'P',
  'Q',
  'W',
  'E',
  'R',
  '技能',
  '初遇',
  '对话',
  '互动',
  '移动',
  '待机',
  '回城',
  '死亡',
  '复活',
  '商店',
  '装备',
  '信号',
  '升级',
  '界面',
  '系统播报',
  '表情',
  '符文',
  '召唤师技能',
  '强化符文',
  '终极技能',
  '环境',
  '建筑',
  '小兵',
  '地图单位',
  '音乐',
  '音乐相关音效',
  '棋子',
  '棋盘',
  '羁绊',
  '赛季机制',
  '活动',
  '对局',
  '模式',
];

const labels: Record<string, string> = { P: '被动 P', Q: 'Q', W: 'W', E: 'E', R: 'R 大招' };
const filters: Record<string, string> = { ...labels, 互动: '表情动作', 技能: '未分槽', 模式: '其他模式' };

export function attachEvents(model: EventModel, events: RawEvent[]) {
  const index = new Map(model.tracks.map((t) => [JSON.stringify([t.id, t.source]), t]));
  for (const t of model.tracks) t.events = [];
  const linked = events.map((raw) => {
    const tracks = raw.targets.map((pair) => index.get(JSON.stringify(pair))).filter((t) => t !== undefined);
    // 兼容仍由旧服务返回的单一关联对象和扁平标签。两侧引用同一个事件，不复制动作和诊断。
    const e: EventInfo = Object.assign(raw, {
      fromParent: model.parentEvents?.has(JSON.stringify([raw.category, raw.name, raw.hash])),
      tracks,
      group: raw.group ?? raw.tag,
      subjects: raw.subjects ?? (raw.subject ? [raw.subject] : []),
      label: '',
      words: '',
    });
    for (const t of tracks) t.events!.push(e);
    // 事件名中有 MUS，但实际只引用了音效库。保留原名、原始分类和关联。
    if (e.tag === '音乐' && tracks.length && tracks.every((t) => t.type === 'SFX')) {
      e.tag = '音乐相关音效';
      if (e.group === '音乐') e.group = '音乐相关音效';
    }
    const related = e.subjects;
    const names = related.map((s) => (s.kind === '皮肤系列' ? s.name + '（系列）' : s.name)).join('、');
    const action = (e.slot && model.abilities[e.slot]) || labels[e.tag] || e.tag;
    e.label = [e.tag === '其他' ? e.category : action, e.detail, names, e.control_only ? '控制动作' : '']
      .filter(Boolean)
      .join(' · ');
    e.words = [
      e.name,
      e.category,
      e.group,
      e.tag,
      e.label,
      e.slot && labels[e.slot],
      e.slot && e.slot + '技能',
      ...related.flatMap((s) => [
        s.kind,
        s.title,
        s.hero,
        s.series?.join(' '),
        s.number != null ? '皮肤 ' + s.number + '号 ' + s.hero + s.number : '',
      ]),
    ]
      .filter(Boolean)
      .join(' ')
      .toLowerCase();
    return e;
  });
  model.events = linked;
  return linked;
}

// 勾选清单中的引用只保留名称与分类，不能用于按声明和技能筛选。
function attached(event: Pick<EventInfo, 'name' | 'category'>): event is EventInfo {
  return 'words' in event;
}

// 经典英雄可能为同一容器新增事件名，展开共享后仍可按这些名字查找。
function shared(track: Track, event?: EventInfo) {
  return (
    track.ordinary ||
    (track.inherited && (!event || event.fromParent || !track.partial)) ||
    (track.base && (!event || event.base))
  );
}

export function visibleEvent(model: Model, event: EventInfo) {
  if (!event.tracks.length) return model.showEmpty && !(model.hideShared && event.base);
  return !model.hideShared || event.tracks.some((t) => !shared(t, event));
}

// 目录和筛选采用同一顺序，分类内沿用原始事件顺序。
export function orderEvents<T extends Pick<Result, 'section'>>(list: T[]) {
  const rank = (values: string[], key: string) => {
    const i = values.indexOf(key);
    return i < 0 ? values.length : i;
  };
  return list.sort(({ section: a }, { section: b }) => {
    if (!a || !b) return Number(!a) - Number(!b);
    return (
      rank(families, a.group) - rank(families, b.group) ||
      a.group.localeCompare(b.group) ||
      rank(order, a.tag) - rank(order, b.tag) ||
      a.tag.localeCompare(b.tag)
    );
  });
}

// 一个目录分组只计一次，不按音频条数放大。
export function tags(results: { section: Section }[], current: string, field: 'tag' | 'group' = 'tag'): Option[] {
  const counts = new Map<string, number>();
  if (current) counts.set(current, 0);
  for (const { section } of results) counts.set(section[field], (counts.get(section[field]) || 0) + 1);
  const keys = field === 'group' ? families : order;
  return [...new Set([...keys, ...counts.keys()])]
    .filter((k) => counts.has(k))
    .map((k) => [k, k === '音乐' ? k : (field === 'tag' ? filters[k] || k : k) + ' ' + counts.get(k)]);
}

function hasLobby(model: Model) {
  return (
    !model.raw && !model.division && model.lobbyTracks?.some((t) => model.type === 'ALL' || t.type === model.type)
  );
}

export function subjectOptions(model: CatalogModel) {
  const kinds = new Map<string, Set<string>>();
  const eligible: Section[] = model.events.filter(
    (e) =>
      visibleEvent(model, e) &&
      (!model.raw || model.raw === e.category) &&
      (model.type === 'ALL' || e.tracks.some((t) => t.type === model.type && !(model.hideShared && shared(t, e)))),
  );
  if (hasLobby(model)) eligible.push(lobbySection);
  const group = model.busy || eligible.some((e) => e.group === model.group) ? model.group : '';
  const tag =
    group && (model.busy || eligible.some((e) => e.group === group && e.tag === model.tag)) ? model.tag : '';
  for (const e of eligible) {
    if ((group && e.group !== group) || (tag && e.tag !== tag)) continue;
    for (const s of e.subjects || []) {
      if (!kinds.has(s.kind)) kinds.set(s.kind, new Set());
      kinds.get(s.kind)!.add(s.name);
    }
  }
  return { group, tag, kinds };
}

export function groups(model: CatalogModel, query = soundQuery(model)) {
  const { tracks, events, view, type, tag, hideShared, division } = model;
  const { prefix, q, numeric } = query;
  const include = (e: EventInfo) => {
    const key = e.category.toLowerCase(),
      fields = key.split('_');
    if (
      view === 'events' &&
      model.subject &&
      !e.subjects?.some((s) => s.kind === model.subject || s.name === model.subject)
    )
      return false;
    return (
      (!model.raw || model.raw === e.category) &&
      (!prefix || prefix === 'id' || [key, fields[0], fields.at(-1)].includes(prefix))
    );
  };
  const matches = (t: Track) =>
    (type === 'ALL' || t.type === type) &&
    query.media.every((k: string) => t.type === k) &&
    (model.showFragments || !t.fragment) &&
    (!division || (division === 'shared') === ((t.commonSkins || t.skins)?.length ?? 0) > 1);
  const exact = (t: Track) => String(t.id) === q;
  const music = type === 'MUS' || query.media.includes('MUS');
  const byEvent = view === 'events';
  const result: Result[] = [];
  if (
    hasLobby(model) &&
    (!prefix || prefix === 'id') &&
    (!byEvent ||
      (!model.subject &&
        (!model.group || model.group === lobbySection.group) &&
        (!tag || tag === lobbySection.tag)))
  ) {
    const list = model.lobbyTracks.filter((t) => matches(t) && query.file(t, lobbySection));
    if (list.length) result.push({ section: lobbySection, list });
  }
  if (byEvent) {
    for (const e of events) {
      if ((model.group && e.group !== model.group) || (tag && e.tag !== tag) || !include(e)) continue;
      const whole = query.event(e);
      if (!whole && !numeric) continue;
      const list = e.tracks.filter((t) => matches(t) && (whole || exact(t)) && !(hideShared && shared(t, e)));
      if (
        list.length ||
        (whole && !e.tracks.length && visibleEvent(model, e) && type === 'ALL' && !query.media.length && !division)
      )
        result.push({ e, section: e, list });
    }
  }
  // 只在没有显式事件条件时补齐未关联音乐，保留真实事件分组，不伪造播放关系。
  if (!byEvent || (music && !model.group && !tag && !model.subject && !model.raw && !prefix)) {
    const hits = tracks.filter((t) => {
      if (!matches(t) || (hideShared && shared(t)) || (byEvent && t.events?.length)) return false;
      if ((model.raw || (prefix && prefix !== 'id')) && !t.events?.some((e) => attached(e) && include(e)))
        return false;
      if (numeric || prefix === 'id') return exact(t);
      return query.file(t) || t.events?.some((e) => attached(e) && include(e) && query.event(e));
    });
    // 先按原始媒体 ID 和关联事件查找，避免同内容的第二个 ID 被去重遮住。
    const seen = new Set<string>();
    const list = model.mixed
      ? hits.filter((t) => {
          const key = choice(t);
          if (seen.has(key)) return false;
          seen.add(key);
          return true;
        })
      : hits;
    if (byEvent && list.length) result.push({ heading: '未关联事件的音乐', list });
    if (!byEvent) {
      for (let i = 0; i < list.length; i += 80) result.push({ list: list.slice(i, i + 80) });
    }
  }
  if (model.showFragments) {
    for (const group of result) {
      if (group.list.some((t) => t.fragment))
        group.list.sort((a, b) => Number(!!a.fragment) - Number(!!b.fragment));
    }
  }
  return result;
}

export function describeEvent(e: EventInfo) {
  if (e.control_only) return '纯控制动作，无播放候选';
  if (e.error) return e.error;
  const notes: string[] = [];
  if (e.missing_media?.length) notes.push('缺少媒体 ' + e.missing_media.join('、'));
  if (e.unresolved_events?.length) notes.push('嵌套事件未决');
  const status = e.play_status || e.status;
  if (status !== 'complete' && status !== 'empty') notes.push('播放关系未确认 · ' + status);
  return notes.join(' · ') || (e.tracks.length ? '' : '该范围内没有播放候选');
}

export function size(bytes: number) {
  if (bytes < 1024) return bytes + ' B';
  return bytes >= 1048576 ? (bytes / 1048576).toFixed(2) + ' MB' : (bytes / 1024).toFixed(1) + ' KB';
}

export function basename(path: string) {
  return path.split(/[\\/]/).at(-1)!;
}
