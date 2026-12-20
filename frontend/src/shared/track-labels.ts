import { t } from './i18n';
import { label, labelId } from './labels';
import type { Track } from './track-types';

type Entry = {
  name: string;
  group: string;
  number?: number;
  id?: string;
  prime_alias?: string;
  special?: string;
};

const sourceNames: Record<string, string> = {
  腾讯国服: 'Tencent China',
  'Riot 客户端': 'Riot client',
  'Riot 客户端（推测）': 'Riot client (inferred)',
  区服未识别: 'Unknown region',
  本地资源: 'Local assets',
  版本未知: 'Unknown version',
  通用: 'Common',
  '公共资源 (Common)': 'Common',
};

// 来源说明也保存在旧收藏和短版本筛选键里。只转换软件生成的部分，不改原始值。
export function sourceLabel(value: string) {
  return value
    .split(' · ')
    .map((part) => {
      if (Object.hasOwn(sourceNames, part)) return t(part, sourceNames[part]);
      if (['公共资源', '经典', '经典召唤师峡谷', '本地版本'].includes(part)) return label(part);
      return /^地图 \d+$/.test(part) ? label('map_number') + part.slice(2) : part;
    })
    .join(' · ');
}

export function entryName({ group, name, number, id, special, prime_alias }: Entry) {
  if (group === 'map') {
    if ((number === 0 && name === '公共资源 (Common)') || (number != null && name === '地图 ' + number))
      return sourceLabel(name);
  }
  if (group === 'item' && id === 'items') return t('全部装备事件', 'All item events');
  if ((special || prime_alias || /^jade_/i.test(id || '')) && name.endsWith(' · 经典'))
    return name.slice(0, -2) + label('classic');
  return name;
}

export function skinName(name: string, id: number) {
  if (id === 0) return label('base_skin');
  return !name || name === '皮肤 ' + id ? label('skin') + ' ' + id : name;
}

function skinText(value: string): string {
  if (value === '原皮肤') return skinName(value, 0);
  if (value === '多款皮肤') return t(value, 'Multiple skins');
  const numbers = value.match(/^皮肤 (\d+(?:、\d+)*)(?: 等 (\d+) 款)?$/);
  if (numbers) {
    const ids = numbers[1].split('、');
    return t(
      value,
      (ids.length === 1 ? 'Skin ' : 'Skins ') +
        ids.join(', ') +
        (numbers[2] ? ' + ' + (Number(numbers[2]) - ids.length) + ' more' : ''),
    );
  }
  const many = value.match(/^(?:(.+)等 )?(\d+) 款(皮肤)?$/);
  if (many)
    return t(value, many[1] ? skinText(many[1]) + ' + ' + (Number(many[2]) - 1) + ' more' : many[2] + ' skins');
  return value;
}

// 游戏专名可能与动作标签同名。只按已知的来源和归属格式还原，未知的旧文字原样显示。
function ownerText(track: Track, value: string) {
  const { object, lobby, scope } = track;
  if (value === '全部装备事件' && scope.category === 'ITEMS_Global') return t(value, 'All item events');
  if (!object || (value !== object && !value.startsWith(object + ' · '))) return value;
  const name = entryName({
    name: object,
    group: scope.map == null ? 'champion' : 'map',
    number: scope.map,
    id: scope.champion,
  });
  if (value === object) return name;
  const suffix = value.slice(object.length + 3);
  if (lobby && suffix === '大厅') return name + ' · ' + label('lobby');
  if (scope.map != null) return name + ' · ' + suffix;
  const skins = /^皮肤 \d+、\d/.test(suffix)
    ? skinText(suffix)
    : suffix.split('、').map(skinText).join(t('、', ', '));
  return name + ' · ' + skins;
}

export function trackOwner(track: Track) {
  return ownerText(track, track.owner || '');
}

export function trackContext(track: Track) {
  const { context, version, owner } = track;
  if (!context) return sourceLabel(version ?? '');
  const prefix =
    version && context.startsWith(version + ' · ') ? version : context.split(' · ').slice(0, 3).join(' · ');
  if (!context.startsWith(prefix + ' · ')) return sourceLabel(context);
  const rest = context.slice(prefix.length + 3);
  let name = ownerText(track, rest);
  if (owner && rest === owner + ' · ' + track.scope.champion)
    name = trackOwner(track) + ' · ' + track.scope.champion;
  if (track.scope.category === 'ITEMS_Global' && /^编号线索 · ID \d+$/.test(rest))
    name = t(rest, rest.replace('编号线索 · ID ', 'ID hint · '));
  return sourceLabel(prefix) + ' · ' + name;
}

function savedSubject(value: string) {
  const series = value.endsWith('（系列）');
  const id = labelId(series ? value.slice(0, -4) : value);
  if (!id.startsWith('subject_')) return value;
  return label(id) + (series ? t('（系列）', ' (skin line)') : '');
}

// 旧收藏的音乐事件没有区分实际容器，沿用工作台和离线库按媒体类型细分的规则。
export function tagId(track: Pick<Track, 'tag' | 'type'>) {
  const id = labelId(track.tag || '');
  return id === 'music' && track.type === 'SFX' ? 'music_sfx' : id;
}

function actionIndex(parts: string[]) {
  return ['普通', '经典'].includes(parts[0]) && parts.length > 1 ? 1 : 0;
}

// 部分旧动作说明自身包含分隔符；只从已核实的动作标题后读取细节，避免拆解游戏技能名。
export function detailId({ tag, event, detail }: Pick<Track, 'tag' | 'event' | 'detail'>) {
  if (detail) return labelId(detail);
  if (!event || !tag) return '';
  const parts = event.split(' · ');
  const index = actionIndex(parts);
  if (parts[index] !== label(tag, 'zh') || !parts[index + 1]) return '';
  const pair = labelId(parts.slice(index + 1, index + 3).join(' · '));
  if (pair === 'first_move_ally' || pair === 'first_move_enemy') return pair;
  const id = labelId(parts[index + 1]);
  return id !== parts[index + 1] && !id.startsWith('subject_') ? id : '';
}

// 事件说明保留可用的本地技能名、关联人名等资料，仅已知的自动标题和动作、细节可翻译。
export function trackEvent(track: Track) {
  if (track.lobby) return label('lobby');
  const { event, tag } = track;
  if (!event) return '';
  if (track.category === 'ITEMS_Global' && event !== '装备')
    return event.replace(/^编号线索 (?=\d+$)/, t('编号线索 ', 'ID hint '));
  const parts = event.split(' · ');
  const index = actionIndex(parts);
  if (index) parts[0] = label(parts[0]);
  const title = parts[index];
  if (tag && title === label(tag, 'zh')) parts[index] = label(tagId(track));
  else if (tag === 'P' && ['被动技能', '被动 P'].includes(title)) parts[index] = t(title, 'P Passive');
  else if (tag && /^[QWER]$/.test(tag) && title === tag + ' 技能') parts[index] = t(title, tag + ' Ability');
  else if (tag === 'R' && title === 'R 大招') parts[index] = t(title, 'R Ultimate');
  if (tag === 'R' && parts[index + 1] === '大招') parts[index + 1] = label('ultimate');
  if (parts.at(-1) === '控制动作') parts[parts.length - 1] = label('control_only');
  const start = index + (tag === 'R' && title === 'R 技能' ? 2 : 1);
  const detail = detailId(track);
  if (detail) {
    const caption = label(detail, 'zh');
    const count = caption.split(' · ').length;
    if (parts.slice(start, start + count).join(' · ') === caption) parts.splice(start, count, label(detail));
  }
  for (let i = start; i < parts.length; i++) {
    parts[i] = parts[i].split('、').map(savedSubject).join(t('、', ', '));
  }
  return parts.join(' · ');
}

export function trackName(track: Track) {
  if (track.lobby) return label(track.lobby);
  const { title, event, type } = track;
  if (!title) return '';
  if (title === label(type, 'zh') || title === type) return label(type);
  if (event && title === event) return trackEvent(track);
  const numbered = title.match(/^(.*) · (语音|音效|音乐|其他) (#\d+)$/);
  if (numbered && numbered[1] === event && numbered[2] === label(type, 'zh')) {
    return trackEvent(track) + ' · ' + label(type) + ' ' + numbered[3];
  }
  return title;
}
