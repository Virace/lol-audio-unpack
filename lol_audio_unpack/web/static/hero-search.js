import table from '../hero_keywords.json' with { type: 'json' };
import terms from '../search_terms.json' with { type: 'json' };
import { initials } from './initials.js';

// 当前名单优先使用客户端核实的原英雄。离线收藏只有内部名，沿用词表中已核实的对应关系。
export function heroKeywords(alias) {
  if (!alias) return '';
  const key = alias.toLowerCase();
  const hero = table.classic[key] || key;
  return [table.keywords[hero], ...(terms.heroes[hero] || [])].filter(Boolean).join(' ');
}

export function entryMatcher(query) {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return entry => {
    if (!words.length) return true;
    const hero = entry.group === 'champion' ? entry.prime_alias || entry.id : null;
    const aliases = entry.group === 'item' && !entry.hint ? terms.items[entry.name] : null;
    const text = [entry.id, entry.number, entry.name, entry.english, entry.title,
      initials[hero], heroKeywords(hero), aliases?.join(' ')].join(' ').toLowerCase();
    return words.every(term => text.includes(term));
  };
}
