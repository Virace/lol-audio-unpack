import table from '../hero_keywords.json' with { type: 'json' };
import { initials } from './initials.js';

// 当前名单优先使用客户端核实的原英雄。离线收藏只有内部名，沿用词表中已核实的对应关系。
export function heroKeywords(alias) {
  if (!alias) return '';
  const key = alias.toLowerCase();
  return table.keywords[table.classic[key] || key] || '';
}

export function entryMatcher(query) {
  const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
  return entry => {
    if (!terms.length) return true;
    const hero = entry.group === 'champion' ? entry.prime_alias || entry.id : null;
    const text = [entry.id, entry.number, entry.name, entry.english, entry.title,
      initials[hero], heroKeywords(hero)].join(' ').toLowerCase();
    return terms.every(term => text.includes(term));
  };
}
