// 标签只帮助检索。关联和位置始终来自服务端的本版声明。
export const types = {ALL:'全部', VO:'语音', SFX:'音效', MUS:'音乐', other:'其他'};
const families = ['战斗','技能','互动','行动','对局','音乐','界面与提示','玩法','场景','模式','其他'];
const order = ['攻击','击杀','助攻','P','Q','W','E','R','技能','初遇','对话','互动','移动','待机','回城','死亡','复活',
  '商店','装备','信号','升级','界面','系统播报','表情','符文','召唤师技能','强化符文','终极技能','环境','建筑','小兵',
  '地图单位','音乐','棋子','棋盘','羁绊','赛季机制','活动','对局','模式'];
const aliases = {初遇:'首次遇见 初次见面 遇到 相遇 遭遇 见面',互动:'表情动作',死亡:'阵亡',复活:'重生',界面:'HUD UI',系统播报:'解说'};

const labels = {P:'被动 P',Q:'Q',W:'W',E:'E',R:'R 大招'};
const filters = {...labels,互动:'表情动作',技能:'未分槽',模式:'其他模式'};

export function attachEvents(model, events) {
  const index = new Map(model.tracks.map(t => [JSON.stringify([t.id,t.source]),t]));
  for (const t of model.tracks) t.events = [];
  for (const e of events) {
    e.fromParent = model.parentEvents?.has(JSON.stringify([e.category,e.name,e.hash]));
    e.tracks = e.targets.map(pair => index.get(JSON.stringify(pair))).filter(Boolean);
    for (const t of e.tracks) t.events.push(e);
    // 本机服务重启前可能仍返回单个对象和扁平标签。
    e.group ??= e.tag;
    e.subjects ??= e.subject ? [e.subject] : [];
    const related=e.subjects;
    const names=related.map(s=>s.kind==='皮肤系列'?s.name+'（系列）':s.name).join('、');
    const action=model.abilities[e.slot] || labels[e.tag] || e.tag;
    e.label = [e.tag==='其他'?e.category:action, e.detail, names, e.control_only?'控制动作':''].filter(Boolean).join(' · ');
    e.words = [e.name,e.category,e.group,e.tag,e.label,aliases[e.tag],labels[e.slot],e.slot==='R'?'终极技能':'',
      e.slot==='P'?'被动技能 passive':'',e.slot && e.slot+'技能',
      ...related.flatMap(s=>[s.kind,s.title,s.hero,s.series?.join(' '),
        s.number!=null?'皮肤 '+s.number+'号 '+s.hero+s.number:''])].filter(Boolean).join(' ').toLowerCase();
  }
  model.events = events;
}

// 经典英雄可能为同一容器新增事件名，展开共享后仍可按这些名字查找。
function shared(track, event) {
  return track.ordinary || (track.inherited && (!event || event.fromParent || !track.partial)) ||
    (track.base && (!event || event.base));
}

export function visibleEvent(model, event) {
  if (!event.tracks.length) return model.showEmpty && !(model.hideShared && event.base);
  return !model.hideShared || event.tracks.some(t => !shared(t, event));
}

// 目录和筛选采用同一顺序，分类内沿用原始事件顺序。
export function orderEvents(list) {
  const rank = (values, key) => {
    const i = values.indexOf(key);
    return i < 0 ? values.length : i;
  };
  return list.sort(({e:a},{e:b}) =>
    rank(families,a.group)-rank(families,b.group) || a.group.localeCompare(b.group) ||
    rank(order,a.tag)-rank(order,b.tag) || a.tag.localeCompare(b.tag));
}

// 使用实际匹配的事件行计数，每条声明只计一次，不按音频条数放大。
export function tags(results, current, field='tag') {
  const counts = new Map();
  if (current) counts.set(current,0);
  for (const {e} of results) counts.set(e[field],(counts.get(e[field])||0)+1);
  const keys = field==='group' ? families : order;
  return [...new Set([...keys,...counts.keys()])].filter(k=>counts.has(k))
    .map(k=>[k,(field==='tag' ? filters[k] || k : k)+' '+counts.get(k)]);
}

export function subjects(model) {
  const kinds=new Map();
  const eligible=model.events.filter(e=>visibleEvent(model,e) && (!model.raw || model.raw===e.category) &&
    (model.type==='ALL' || e.tracks.some(t=>t.type===model.type && !(model.hideShared && shared(t,e)))));
  if (!model.busy && !eligible.some(e=>e.group===model.group)) model.group='';
  if (!model.group || (!model.busy && !eligible.some(e=>e.group===model.group && e.tag===model.tag))) model.tag='';
  for (const e of eligible) {
    if ((model.group && e.group!==model.group) || (model.tag && e.tag!==model.tag)) continue;
    for (const s of e.subjects || []) {
      if (!kinds.has(s.kind)) kinds.set(s.kind,new Set());
      kinds.get(s.kind).add(s.name);
    }
  }
  return kinds;
}

export function groups(model) {
  const {tracks,events,view,type,tag,hideShared,division,onlyChosen} = model;
  const parts = model.q.trim().toLowerCase().split(/[:：]/,2);
  const prefix = parts.length===2 ? parts[0].trim() : '';
  const q = parts.at(-1).trim();
  const numeric = /^\d+$/.test(q);
  const slot = q.replace(/\s/g,'').match(/^([pqwer])(?:技能)?$/);
  const words=q.replace(/^(首次遇见|初次见面|遇见|相遇|遇到|遭遇)/,'初遇')
    .replace(/^(初遇|击杀|攻击|助攻|移动|互动|对话|回城|复活)(?=[^\s])/,'$1 ').split(/\s+/);
  const eventMatch = e => {
    if (prefix==='id') return false;
    if (slot) return e.slot===slot[1].toUpperCase();
    return e.words.includes(q) || words.every(w=>e.words.includes(w)) || (e.slot && model.abilities[e.slot]?.toLowerCase().replace(/\s/g,'')===q.replace(/\s/g,''));
  };
  const include = e => {
    const key = e.category.toLowerCase(), fields = key.split('_');
    if (view==='events' && model.subject && !e.subjects?.some(s=>s.kind===model.subject || s.name===model.subject)) return false;
    return (!model.raw || model.raw===e.category) &&
      (!prefix || prefix==='id' || [key,fields[0],fields.at(-1)].includes(prefix));
  };
  const matches = t => (type==='ALL' || t.type===type) &&
    (!division || (division==='shared') === ((t.commonSkins || t.skins)?.length>1)) &&
    (!onlyChosen || model.chosen.has(t.choice ?? t.key));
  const exact = t => String(t.id)===q;
  if (view !== 'events') {
    const hits = tracks.filter(t => {
      if (!matches(t) || (hideShared && shared(t)) || (view==='lobby' && !t.lobby)) return false;
      const related = t.events.filter(include);
      if ((model.raw || (prefix && prefix!=='id')) && !related.length) return false;
      if (numeric || prefix==='id') return exact(t);
      return [t.source,t.title,t.lobby].some(s=>s?.toLowerCase().includes(q)) || related.some(eventMatch);
    });
    // 先按原始媒体 ID 和关联事件查找，避免同内容的第二个 ID 被去重遮住。
    const seen = new Set();
    const list = model.mixed ? hits.filter(t=>{
      const key = t.choice ?? t.key;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    }) : hits;
    return Array.from({length:Math.ceil(list.length/80)},(_,i)=>({list:list.slice(i*80,i*80+80)}));
  }
  const result = [];
  for (const e of events) {
    if ((model.group && e.group!==model.group) || (tag && e.tag !== tag) || !include(e)) continue;
    const whole = eventMatch(e);
    if (!whole && !numeric) continue;
    const list = e.tracks.filter(t=>matches(t) && (whole || exact(t)) && !(hideShared && shared(t,e)));
    if (list.length || (whole && !e.tracks.length && visibleEvent(model,e) && type==='ALL' &&
        !onlyChosen && !division)) result.push({e,list});
  }
  return result;
}

export function describeEvent(e) {
  if (e.control_only) return '纯控制动作，无播放候选';
  if (e.error) return e.error;
  const notes = [];
  if (e.missing_media?.length) notes.push('缺少媒体 ' + e.missing_media.join('、'));
  if (e.unresolved_events?.length) notes.push('嵌套事件未决');
  const status = e.play_status || e.status;
  if (status !== 'complete' && status !== 'empty') notes.push('播放关系未确认 · ' + status);
  return notes.join(' · ') || (e.tracks.length ? '' : '该范围内没有播放候选');
}

export function size(bytes) {
  if (bytes < 1024) return bytes + ' B';
  return bytes >= 1048576 ? (bytes/1048576).toFixed(2)+' MB' : (bytes/1024).toFixed(1)+' KB';
}

export function basename(path) {
  return path.split(/[\\/]/).at(-1);
}
