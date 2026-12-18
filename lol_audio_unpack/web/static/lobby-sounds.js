import { api } from './common.js';
import { choice } from './sound-selection.js';

// 大厅是英雄资产。原皮只决定是否展示，不能把皮肤编号写入大厅原件的查询凭据。
export async function loadLobby(model, source) {
  const {entry, classic, signal, selection, numbers} = model;
  if (entry.group !== 'champion') return;
  const heroes = selection
    ? [entry,classic].filter(hero=>hero && selection.get(hero.id)?.includes(0))
    : numbers.includes(0) ? [entry] : [];
  if (!heroes.length) return;
  const parts = await Promise.all(heroes.map(async hero => {
    const scope = {...source.scope, champion:hero.id, lobby:true, category:'Lobby'};
    try {
      const {stamp, tracks, warnings} = await api('media',scope,signal);
      const owner = hero.name+' · 大厅';
      const context = source.label+' · '+owner;
      const mode = selection ? hero.special?'经典':'普通' : '';
      return {warnings, tracks:tracks.filter(t=>t.lobby).map(t=>({
        ...t, owner, context, scope, stamp, mode, events:[], object:hero.name,
        key:JSON.stringify([scope,stamp,t.id,t.source])
      }))};
    } catch (error) {
      return {tracks:[],warnings:[error.message]};
    }
  }));
  if (signal.aborted) return;
  const unique = new Map();
  const issues = [];
  for (const [index, part] of parts.entries()) {
    if (part.warnings?.length) issues.push(heroes[index].name+' · '+part.warnings.join('、'));
    for (const t of part.tracks) {
      const peer = unique.get(choice(t));
      if (peer) peer.mode = '两模式共用';
      else unique.set(choice(t), t);
    }
  }
  const order = ['choose','ban','sfx'];
  model.lobbyTracks = [...unique.values()].sort((a,b)=>order.indexOf(a.lobby)-order.indexOf(b.lobby));
  if (issues.length) model.lobbyWarning = '大厅声音 · '+issues.join('、');
}
