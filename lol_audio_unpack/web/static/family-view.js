import {api} from './common.js';
import {attachEvents} from './catalog.js';

// 两个声明范围各自关联事件。相同的媒体只在列表和勾选计数中合并，
// 从某个事件试听或单条导出时仍使用该事件对应的真实位置。
export async function readFamily(model, classic, label) {
  const {scope, entry, selection, signal} = model;
  const ordinary = selection.get(entry.id);
  const other = selection.get(classic.id);
  const scopes = [{...scope,skin_ids:ordinary}, {...scope,champion:classic.id,skin_ids:other}];
  const [parts, ...details] = await Promise.all([
    api('family-media', {...scope, classic:classic.id, champion_skins:ordinary, classic_skins:other},signal),
    ...scopes.map(s=>api('details',s,signal)),
  ]);
  if (signal.aborted) return;
  model.numbers = [...new Set([...ordinary,...other])];
  model.skins = details[0].skins;
  model.abilities = details[0].abilities;
  model.scope = scopes[0];
  model.stamp = parts[0].stamp;
  model.warning = parts.flatMap(p=>p.warnings).join(' · ');
  model.mixed = true;
  const groups = new Map();
  const events = new Map();
  for (const [i,part] of parts.entries()) {
    const {stamp, origin} = part;
    const source = scopes[i];
    const ids = source.skin_ids;
    const mode = i ? '经典' : '普通';
    const skin = details[i].skins.find(s=>s.skin===ids[0]);
    const variant = ids.length>1 ? ids.length+' 款皮肤' : ids[0]===0 ? '原皮肤' : skin.name;
    const owner = [i?classic.name:entry.name,variant].join(' · ');
    const context = [label,owner,source.champion].join(' · ');
    const tracks = part.tracks.map(t=>{
      const key = JSON.stringify([source,stamp,t.id,t.source]);
      const track = {...t,key,scope:source,stamp,origin,owner,context,mode,
        skins:t.skins || ids, events:[]};
      if (t.audio_group!=null) {
        const peer = groups.get(t.audio_group);
        if (peer) {
          track.choice = peer.key;
          if (peer.mode!==mode) peer.mode = track.mode = '两模式共用';
          peer.commonSkins = [...new Set([...(peer.commonSkins || peer.skins),...track.skins])];
        } else groups.set(t.audio_group,track);
      }
      return track;
    });
    attachEvents({tracks,abilities:details[i].abilities},part.events);
    model.tracks.push(...tracks);
    for (const e of part.events) {
      // 保留目标、诊断、声明或动作有差异的事件。两份完全相同的声明只显示一遍。
      const {tracks:linked,words,label,fromParent,...declaration} = e;
      const key = JSON.stringify(declaration);
      const prior = events.get(key);
      if (prior) {
        prior.mode = '两模式共用';
        prior.words += ' '+e.words;
      } else {
        events.set(key,e);
        e.mode = mode;
      }
    }
  }
  model.events = [...events.values()];
  for (const event of model.events) {
    event.words += ' '+event.mode;
    if (event.mode!=='两模式共用') event.label = event.mode+' · '+event.label;
  }
  if (!model.events.some(e=>e.tracks.length)) model.view='media';
  if (!model.tracks.some(t=>t.type===model.type)) model.type='ALL';
}
