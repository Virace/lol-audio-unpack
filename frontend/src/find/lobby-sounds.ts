import { api, errorText, ServiceDisconnected } from '../shared/http';
import { choice } from './sound-selection';
import type { RawTrack } from './catalog';
import type { Track } from '../shared/track-types';
import type { Source, SourceModel } from './find-source';

type Lobby = NonNullable<Track['lobby']>;
type LobbyTrack = Track & { lobby: Lobby };
type LobbyResponse = { stamp: string; tracks: RawTrack[]; warnings: string[] };
const order: Lobby[] = ['choose', 'ban', 'sfx'];

// 大厅是英雄资产。原皮只决定是否展示，不能把皮肤编号写入大厅原件的查询凭据。
export async function loadLobby(model: SourceModel, source: Source) {
  const { entry, classic, signal, selection, numbers } = model;
  if (entry.group !== 'champion') return;
  const heroes = selection
    ? (classic ? [entry, classic] : [entry]).filter((hero) => selection.get(hero.id)?.includes(0))
    : numbers.includes(0)
      ? [entry]
      : [];
  if (!heroes.length) return;
  const parts = await Promise.all(
    heroes.map(async (hero) => {
      const scope = { ...source.scope, champion: hero.id, lobby: true, category: 'Lobby' };
      try {
        const { stamp, tracks, warnings } = (await api('media', scope, signal)) as LobbyResponse;
        const owner = hero.name + ' · 大厅';
        const context = source.label + ' · ' + owner;
        const mode = selection ? (hero.special ? '经典' : '普通') : '';
        const sounds: LobbyTrack[] = [];
        for (const track of tracks) {
          if (!track.lobby) continue;
          sounds.push({
            ...track,
            lobby: track.lobby,
            owner,
            context,
            scope,
            stamp,
            mode,
            events: [],
            object: hero.name,
            key: JSON.stringify([scope, stamp, track.id, track.source]),
          });
        }
        return { warnings, tracks: sounds };
      } catch (error) {
        if (error instanceof ServiceDisconnected) {
          model.interrupted = true;
          return { tracks: [], warnings: [] };
        }
        return { tracks: [], warnings: [errorText(error)] };
      }
    }),
  );
  if (signal.aborted) return;
  const unique = new Map<string, LobbyTrack>();
  const issues: string[] = [];
  for (const [index, part] of parts.entries()) {
    if (part.warnings?.length) issues.push(heroes[index].name + ' · ' + part.warnings.join('、'));
    for (const t of part.tracks) {
      const peer = unique.get(choice(t));
      if (peer) peer.mode = '两模式共用';
      else unique.set(choice(t), t);
    }
  }
  model.lobbyTracks = [...unique.values()].sort((a, b) => order.indexOf(a.lobby) - order.indexOf(b.lobby));
  if (issues.length) model.lobbyWarning = '大厅声音 · ' + issues.join('、');
}
