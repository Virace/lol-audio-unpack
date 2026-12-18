import terms from '../search_terms.json' with { type: 'json' };
import { heroKeywords } from './hero-search.js';

// 只拆已知用语。原始事件名和英文单词中的单个字母不能解释成技能键。
function tokens(query, vocabulary) {
  const keys = [...vocabulary.keys()].sort((a,b) => b.length-a.length);
  const words = [];
  for (const word of query.split(/[\s+＋]+/).filter(Boolean)) {
    if (word.includes('_')) {
      words.push({text:word});
      continue;
    }
    let start = 0;
    for (let i=0; i<word.length;) {
      const key = keys.find(k => word.startsWith(k,i) &&
        !(/[a-z]$/.test(k) && /[a-z]/.test(word[i+k.length] || '')) &&
        !(/^[a-z]/.test(k) && /[a-z]/.test(word[i-1] || '')));
      if (!key) { i++; continue; }
      if (start<i) words.push({text:word.slice(start,i)});
      words.push(vocabulary.get(key));
      i += key.length;
      start = i;
    }
    if (start<word.length) words.push({text:word.slice(start)});
  }
  return words;
}

function addTerms(dictionary, table, field, includeKey=false) {
  for (const [key,names] of Object.entries(table)) {
    for (const name of includeKey ? [key,...names] : names) {
      if (name) dictionary.set(name.toLowerCase(), {[field]:key});
    }
  }
}

const libraryTerms = new Map();
addTerms(libraryTerms, terms.media, 'type', true);
addTerms(libraryTerms, terms.slots, 'slot', true);
// “大招”也命中已保存的“移动 · 大招就绪”，明确输入 R 时才限定技能标签。
libraryTerms.set('大招', {text:'大招'});

// 已保存的事件按技能标签检索。单字母不能在英雄英文名或原始路径里任意命中。
export function libraryQuery(query) {
  const input = query.trim().toLowerCase().replace(/\bid[:：]\s*(?=\d)/g, 'id:');
  return tokens(input, libraryTerms).map(word => {
    if (word.slot) return word.slot.toLowerCase()+'技能';
    if (word.type) return terms.media[word.type][0];
    return word.text;
  });
}

export function soundQuery(model) {
  const parts = model.q.trim().toLowerCase().split(/[:：]/,2);
  const prefix = parts.length===2 ? parts[0].trim() : '';
  const q = parts.at(-1).trim();
  const numeric = /^\d+$/.test(q);
  const dictionary = new Map();
  const entry = model.entry;
  const hero = entry?.group==='champion';
  const items = entry?.group==='item';
  const add = (table, field, includeKey) => addTerms(dictionary, table, field, includeKey);
  let input = q;
  if (q && !numeric && prefix!=='id') {
    add(terms.tags,'text',true);
    add(terms.media,'type',true);
    if (items) {
      if (!entry.hint) add(terms.items,'text',true);
      add(terms.itemActions,'text');
    } else if (hero) {
      add(terms.slots,'slot',true);
      for (const [slot,name] of Object.entries(model.abilities)) {
        if (name) dictionary.set(name.toLowerCase(),{slot});
      }
      const names = [entry.name, entry.id, ...heroKeywords(entry.prime_alias || entry.id).split(/\s+/)]
        .filter(name=>name && (name.length>1 || name===entry.name))
        .map(n=>n.toLowerCase()).sort((a,b)=>b.length-a.length);
      // “亚索大招”里的亚索是当前英雄。“初遇 亚索”里的亚索仍用来搜索关联对象。
      const name = names.find(n => q.startsWith(n) && q.length>n.length && q[n.length]!=='_' &&
        !(/[a-z]$/.test(n) && /[a-z]/.test(q[n.length])));
      if (name) input = q.slice(name.length).trim();
    } else {
      add(terms.mapNames,'text');
    }
  }
  const words = tokens(input,dictionary);
  const media = words.filter(w=>w.type).map(w=>w.type);
  const conditions = words.filter(w=>!w.type);
  const labels = [...new Set(words.map(w=>w.type ? terms.media[w.type][0] : w.slot || w.text))];
  const explanation = labels.length>1 || (labels.length && labels[0].toLowerCase()!==q)
    ? labels.join(' ＋ ') : '';
  return {
    prefix, q, numeric, media, explanation,
    event(e) {
      if (prefix==='id') return false;
      if (!media.length && q.length>1 && e.words.includes(q)) return true;
      return conditions.every(w => w.slot ? e.slot===w.slot : e.words.includes(w.text.toLowerCase()));
    },
    file(t, section) {
      if (prefix==='id' || numeric) return String(t.id)===q;
      if (!conditions.length) return true;
      const text = [t.source,t.title,t.lobby,section?.group,section?.tag].filter(Boolean).join(' ').toLowerCase();
      return conditions.every(w=>w.text && text.includes(w.text.toLowerCase()));
    }
  };
}
