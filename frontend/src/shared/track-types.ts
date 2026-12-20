import type { ErrorRecord } from './http';

export const types = ['ALL', 'VO', 'SFX', 'MUS', 'other'] as const;

export type TrackScope = {
  client?: string;
  locale?: string;
  library?: string;
  champion?: string;
  map?: number;
  skin_ids?: number[];
  lobby?: boolean;
  category?: string;
};

export type AudioInfo = {
  duration: number;
  channels: number;
  rate: number;
  format?: string;
};

export type Track = {
  type: (typeof types)[number];
  id: number;
  source: string;
  bytes: number;
  context: string;
  scope: TrackScope;
  // key 标识一次查询中的播放位置。跨查询勾选优先使用 position，再按本次核实的共用关系取 choice。
  key: string;
  position?: string;
  choice?: string;
  audio_group?: number;
  partial?: boolean;
  commonSkins?: number[];
  saveAttempted?: boolean;
  stamp?: string;
  origin?: string;
  owner?: string;
  fragment?: boolean;
  title?: string;
  lobby?: 'choose' | 'ban' | 'sfx';
  asset_id?: number;
  issue?: string;
  issue_detail?: ErrorRecord;
  multiple?: boolean;
  skins?: number[];
  ordinary?: boolean;
  mode?: string;
  inherited?: boolean;
  base?: boolean;
  object?: string;
  version?: string;
  saved_at?: number | null;
  preferred?: string;
  tag?: string;
  group?: string;
  detail?: string;
  event?: string;
  category?: string;
  events?: (Pick<EventInfo, 'name' | 'category'> &
    Partial<Pick<EventInfo, 'label' | 'group' | 'tag' | 'detail'>>)[];
  info?: AudioInfo | (ErrorRecord & { error: string });
};

export type Section = {
  group: string;
  tag: string;
  subjects: { kind: string; name: string; number?: number; series?: string[]; title?: string; hero?: string }[];
};

export type EventInfo = Section &
  ErrorRecord & {
    tracks: Track[];
    readonly label: string;
    category: string;
    name: string;
    control_only?: boolean;
    skins?: number[];
    slot?: string;
    abilityName?: string;
    itemName?: string;
    itemHint?: number;
    actions?: number[];
    hash?: number;
    play_status?: string;
    status?: string;
    fromParent?: boolean;
    base?: boolean;
    detail?: string;
    mode?: string;
    missing_media?: number[];
    unresolved_events?: unknown[];
    words: string;
    targets?: [number, string][];
  };

export type Group = {
  e?: EventInfo;
  section?: Section;
  heading?: string;
  detail?: () => string;
  list: Track[];
  start: number;
};

export type Row = { t: Track; e?: EventInfo; index: number };

export type SelectionItem = Pick<Track, 'id' | 'source' | 'scope'> & {
  stamp?: string;
  preferred?: string | null;
};
