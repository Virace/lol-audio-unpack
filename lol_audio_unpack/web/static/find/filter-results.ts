import { groups, subjectOptions, tags, types, visibleEvent } from './catalog';
import { soundQuery } from '../shared/sound-query';
import type { EventInfo, Track, Section } from '../shared/track-types';

export type Selection = {
  type: keyof typeof types;
  group: string;
  tag: string;
  subject: string;
  raw: string;
  division: string;
  hideShared: boolean;
  showEmpty: boolean;
  showFragments?: boolean;
};
export type Model = Selection & {
  events: EventInfo[];
  tracks: Track[];
  lobbyTracks: Track[];
  view: string;
  q: string;
  numbers: number[];
  ordinary?: boolean;
  inherited?: boolean;
  hasBase?: boolean;
  noIndependent?: boolean;
  signal: AbortSignal;
};
type RowGroup = { section?: Section; list: Track[] };
type Match = { section: Section; list: Track[] };
export type Option = [string, string];

// 在列表构建前处理随来源、类型和共享范围改变而失效的筛选。关键字无结果时仍保留用户选择。
export function filterResults(input: Model) {
  const model = { ...input };
  const raw = [...new Set(model.events.filter((e) => visibleEvent(model, e)).map((e) => e.category))].sort();
  if (!raw.includes(model.raw)) model.raw = '';
  const events = model.view === 'events';
  const { group, tag, kinds } = events
    ? subjectOptions(model)
    : { ...model, kinds: new Map<string, Set<string>>() };
  model.group = group;
  model.tag = tag;
  if (![...kinds].some(([kind, names]) => kind === model.subject || names.has(model.subject))) model.subject = '';
  const query = soundQuery(model);
  const music = model.type === 'MUS' || query.media.includes('MUS');
  const all: RowGroup[] = groups({ ...model, group: '', tag: '', subject: '', showFragments: true }, query);
  const matches = all.filter((hit): hit is Match => !!hit.section);
  const branches = new Map<string, Match[]>([['', matches]]);
  for (const hit of matches) {
    if (!branches.has(hit.section.group)) branches.set(hit.section.group, []);
    branches.get(hit.section.group)!.push(hit);
  }
  const showFamilies =
    events &&
    (model.events.length || model.lobbyTracks.length) &&
    (!music || model.group || matches.some(({ section }) => section.tag !== '音乐'));
  const families: Option[] = showFamilies
    ? [['', '全部'], ...(tags(matches, model.group, 'group') as Option[])]
    : [];
  let selected = all;
  if (events && model.subject) selected = groups({ ...model, showFragments: true }, query);
  else if (events && model.group) {
    const branch = branches.get(model.group) ?? [];
    selected = model.tag ? branch.filter(({ section }) => section.tag === model.tag) : branch;
  }
  const hint = [query.explanation];
  if (model.type !== 'ALL' && query.media.some((kind: string) => kind !== model.type)) {
    hint.push(`当前限定${types[model.type]}，可切回全部类型`);
  }
  let fragmentCount = 0;
  if (music || model.tracks.some((t) => t.fragment)) {
    const positions = new Set(selected.flatMap((group) => group.list));
    let orphaned = 0;
    for (const track of positions) {
      if (track.fragment) fragmentCount++;
      if (!track.events?.length) orphaned++;
    }
    if (music && positions.size) {
      hint.push(`共 ${positions.size} 个音乐位置`);
      if (orphaned) hint.push(`${orphaned} 个位置未关联事件`);
    }
    if (fragmentCount && !model.showFragments) {
      selected = selected.flatMap((group) => {
        if (!group.list.some((t) => t.fragment)) return [group];
        const list = group.list.filter((t) => !t.fragment);
        return list.length ? [{ ...group, list }] : [];
      });
    }
  }

  const { raw: category, subject } = model;
  return {
    selection: { group, tag, raw: category, subject },
    selected,
    props: { m: model, raw, branches, families, hint: hint.filter(Boolean).join(' · '), fragmentCount },
  };
}
