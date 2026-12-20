import { api } from '../shared/http';
import { label } from '../shared/labels';
import { SearchError, warningsFor, type Warnings } from './warnings';
import { attachEvents, type RawEvent, type RawTrack } from './catalog';
import type { EventInfo, Track, TrackScope } from '../shared/track-types';
import type { SourceModel } from './find-source';
import type { Skin } from '../skins/skin-model';

type Part = Warnings & { stamp: string; origin?: string; tracks: RawTrack[]; events: RawEvent[] };
type Details = { skins: Skin[]; abilities: Record<string, string> };
type FamilyTrack = Track & { skins: number[] };
type Scope = TrackScope & { champion: string; skin_ids: number[] };

function joinTracks(
  part: Part,
  source: Scope,
  groups: Map<number, FamilyTrack>,
  owner: string,
  object: string,
  label: string,
  mode: string,
) {
  const { stamp, origin } = part;
  const context = [label, owner, source.champion].join(' · ');
  return part.tracks.map((t) => {
    const key = JSON.stringify([source, stamp, t.id, t.source]);
    const track: FamilyTrack = {
      ...t,
      key,
      scope: source,
      stamp,
      origin,
      owner,
      object,
      context,
      mode,
      skins: t.skins || source.skin_ids,
      events: [],
    };
    if (t.audio_group != null) {
      const peer = groups.get(t.audio_group);
      if (peer) {
        track.choice = peer.key;
        if (peer.mode !== mode) peer.mode = track.mode = 'both_modes';
        peer.commonSkins = [...new Set([...(peer.commonSkins || peer.skins), ...track.skins])];
      } else groups.set(t.audio_group, track);
    }
    return track;
  });
}

// 保留目标、诊断、声明或动作有差异的事件。两份完全相同的声明只显示一遍。
function joinEvents(events: Map<string, EventInfo>, linked: EventInfo[], mode: string) {
  for (const event of linked) {
    const { tracks, words, label, abilityName, fromParent, ...declaration } = event;
    const key = JSON.stringify(declaration);
    const prior = events.get(key);
    if (prior) {
      prior.mode = 'both_modes';
      prior.words += ' ' + event.words;
    } else {
      events.set(key, event);
      event.mode = mode;
    }
  }
}

// 两个声明范围各自关联事件。相同的媒体只在列表和勾选计数中合并，
// 从某个事件试听或单条导出时仍使用该事件对应的真实位置。
export async function readFamily(model: SourceModel, classic: SourceModel['classic'], sourceLabel: string) {
  const { scope, entry, selection, signal } = model;
  const ordinary = selection?.get(entry.id);
  const other = classic && selection?.get(classic.id);
  if (!classic || !ordinary?.length || !other || !other.length)
    throw new SearchError('请选择两种模式各自的皮肤', 'Choose skins for both modes.');
  const scopes: Scope[] = [
    { ...scope, champion: entry.id, skin_ids: ordinary },
    { ...scope, champion: classic.id, skin_ids: other },
  ];
  const [parts, details] = await Promise.all([
    api(
      'family-media',
      { ...scope, classic: classic.id, champion_skins: ordinary, classic_skins: other },
      signal,
    ) as Promise<Part[]>,
    Promise.all(scopes.map((s) => api('details', s, signal) as Promise<Details>)),
  ]);
  if (signal.aborted) return;
  model.numbers = [...new Set([...ordinary, ...other])];
  model.skins = details[0].skins;
  model.abilities = details[0].abilities;
  model.scope = scopes[0];
  model.stamp = parts[0].stamp;
  const warnings = parts.flatMap(warningsFor);
  if (warnings.length) model.warning = () => warnings.map((warn) => warn()).join(' · ');
  model.mixed = true;
  const groups = new Map<number, FamilyTrack>();
  const events = new Map<string, EventInfo>();
  for (const [i, part] of parts.entries()) {
    const source = scopes[i];
    const ids = source.skin_ids;
    const mode = i ? 'classic' : 'ordinary';
    const skin = details[i].skins.find((s) => s.skin === ids[0]);
    if (ids.length === 1 && ids[0] !== 0 && !skin)
      throw new SearchError(
        '当前版本皮肤名单已变化，请重新选择',
        'The skin list changed. Choose the skins again.',
      );
    const variant = ids.length > 1 ? ids.length + ' 款皮肤' : ids[0] === 0 ? '原皮肤' : skin?.name;
    const object = i ? classic.name : entry.name;
    const owner = [object, variant].join(' · ');
    const tracks = joinTracks(part, source, groups, owner, object, sourceLabel, mode);
    const linked = attachEvents({ tracks, abilities: details[i].abilities }, part.events);
    model.tracks.push(...tracks);
    joinEvents(events, linked, mode);
  }
  model.events = [...events.values()];
  for (const event of model.events) {
    if (event.mode) event.words += ' ' + label(event.mode, 'zh') + ' ' + label(event.mode, 'en').toLowerCase();
  }
  if (!model.events.some((e) => e.tracks.length)) model.view = 'media';
  if (!model.tracks.some((t) => t.type === model.type)) model.type = 'ALL';
}
