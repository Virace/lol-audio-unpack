import { versionLabel } from './preferences.js';

// 播放凭据 key 随查找范围变化。勾选用已核实的物理位置，提交始终沿用点选时的来源和事件。
const position = t => t.position ?? t.key;
export const choice = t => t.choice ?? position(t);

// 普通与经典联合浏览会额外核实同内容的其他位置。该分组仅在本次查询内有效，
// 不将先前实际选中的位置改写为另一种模式的首条，也不把偶然相同的 ID 当成共用声音。
export function syncFamilyChoices(tracks, chosen) {
  const representatives = new Map();
  for (const track of tracks) {
    const group = track.audio_group;
    if (group == null) continue;
    const previous = representatives.get(group);
    if (!previous || (!chosen.has(previous) && chosen.has(position(track)))) {
      representatives.set(group, position(track));
    }
  }
  for (const track of tracks) {
    if (track.audio_group != null) {
      track.choice = chosen.has(position(track)) ? position(track) : representatives.get(track.audio_group);
    }
  }
}

export function available(rows) {
  const unique = new Map();
  for (const row of rows) {
    const key = choice(row.t);
    if (!row.t.issue && !unique.has(key)) unique.set(key, row);
  }
  return [...unique.values()];
}

export function selectedTrack(track) {
  // 仅保留这条声音需要的事件信息，避免勾选一条就让整张地图的事件图常驻内存。
  const {events, ...item} = track;
  return {...item, choice:position(track), events:events.map(({name, category})=>({name, category}))};
}

export function selectionGroups(chosen) {
  const groups = new Map();
  const versions = new Set([...chosen.values()].map(t=>t.version));
  for (const t of chosen.values()) {
    const file = t.lobby ? '' : t.source.split(/[\\/]/).at(-1);
    const key = JSON.stringify([t.scope, t.version, t.owner, t.mode, t.lobby ? '' : t.source]);
    let group = groups.get(key);
    if (!group) {
      const detail = [versions.size>1 && versionLabel(t.version), t.mode, file].filter(Boolean).join(' · ');
      group = {heading:t.owner, detail, list:[]};
      groups.set(key,group);
    }
    group.list.push(t);
  }
  return [...groups.values()];
}
