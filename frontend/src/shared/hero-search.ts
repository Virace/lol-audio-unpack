import table from '../../../lol_audio_unpack/web/hero_keywords.json' with { type: 'json' };
import terms from '../../../lol_audio_unpack/web/search_terms.json' with { type: 'json' };
import { initials } from './initials';

export type SearchEntry = {
  id: string;
  name: string;
  group: string;
  number?: number;
  title?: string;
  english?: string;
  prime_alias?: string;
  hint?: boolean;
};

const classic: Record<string, string> = table.classic;
const keywords: Record<string, string> = table.keywords;
const heroes: Record<string, string[]> = terms.heroes;
const items: Record<string, string[]> = terms.items;

// 当前名单优先使用客户端核实的原英雄。离线收藏只有内部名，沿用词表中已核实的对应关系。
export function heroKeywords(alias?: string | null) {
  if (!alias) return '';
  const key = alias.toLowerCase();
  const hero = classic[key] || key;
  return [keywords[hero], ...(heroes[hero] || [])].filter(Boolean).join(' ');
}

export function entryMatcher(query: string) {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return (entry: SearchEntry) => {
    if (!words.length) return true;
    const hero = entry.group === 'champion' ? entry.prime_alias || entry.id : null;
    const aliases = entry.group === 'item' && !entry.hint ? items[entry.name] : null;
    const text = [
      entry.id,
      entry.number,
      entry.name,
      entry.english,
      entry.title,
      hero && initials[hero],
      heroKeywords(hero),
      aliases?.join(' '),
    ]
      .join(' ')
      .toLowerCase();
    return words.every((term) => text.includes(term));
  };
}
