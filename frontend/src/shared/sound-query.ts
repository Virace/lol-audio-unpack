import terms from '../../../lol_audio_unpack/web/search_terms.json' with { type: 'json' };
import { heroKeywords, type SearchEntry } from './hero-search';
import type { Section, Track } from './track-types';

type QueryModel = {
  q: string;
  entry?: SearchEntry;
  abilities?: Record<string, string>;
};
type Word = { kind: 'text' | 'slot' | 'type'; value: string };
type Vocabulary = Map<string, Word>;
type Aliases = Record<string, string[]>;
const mediaNames: Aliases = terms.media;

// 只拆已知用语。原始事件名和英文单词中的单个字母不能解释成技能键。
function tokens(query: string, vocabulary: Vocabulary) {
  const keys = [...vocabulary.keys()].sort((a, b) => b.length - a.length);
  const words: Word[] = [];
  for (const word of query.split(/[\s+＋]+/).filter(Boolean)) {
    if (word.includes('_')) {
      words.push({ kind: 'text', value: word });
      continue;
    }
    let start = 0;
    for (let i = 0; i < word.length;) {
      const key = keys.find(
        (k) =>
          word.startsWith(k, i) &&
          !(/[a-z]$/.test(k) && /[a-z]/.test(word[i + k.length] || '')) &&
          !(/^[a-z]/.test(k) && /[a-z]/.test(word[i - 1] || '')),
      );
      if (!key) {
        i++;
        continue;
      }
      if (start < i) words.push({ kind: 'text', value: word.slice(start, i) });
      words.push(vocabulary.get(key)!);
      i += key.length;
      start = i;
    }
    if (start < word.length) words.push({ kind: 'text', value: word.slice(start) });
  }
  return words;
}

function addTerms(dictionary: Vocabulary, table: Aliases, kind: Word['kind'], includeKey = false) {
  for (const [value, names] of Object.entries(table)) {
    for (const name of includeKey ? [value, ...names] : names) {
      if (name) dictionary.set(name.toLowerCase(), { kind, value });
    }
  }
}

const libraryTerms: Vocabulary = new Map();
addTerms(libraryTerms, terms.media, 'type', true);
addTerms(libraryTerms, terms.slots, 'slot', true);
// “大招”也命中已保存的“移动 · 大招就绪”，明确输入 R 时才限定技能标签。
libraryTerms.set('大招', { kind: 'text', value: '大招' });

function label(word: Word) {
  return word.kind === 'type' ? mediaNames[word.value][0] : word.value;
}

// 已保存的事件按技能标签检索。单字母不能在英雄英文名或原始路径里任意命中。
export function libraryQuery(query: string) {
  const input = query
    .trim()
    .toLowerCase()
    .replace(/\bid[:：]\s*(?=\d)/g, 'id:');
  return tokens(input, libraryTerms).map((word) =>
    word.kind === 'slot' ? word.value.toLowerCase() + '技能' : label(word),
  );
}

// “亚索大招”里的亚索是当前英雄。“初遇 亚索”里的亚索仍用来搜索关联对象。
function withoutHeroPrefix(q: string, entry: SearchEntry) {
  const names = [entry.name, entry.id, ...heroKeywords(entry.prime_alias || entry.id).split(/\s+/)]
    .filter((name) => name && (name.length > 1 || name === entry.name))
    .map((n) => n.toLowerCase())
    .sort((a, b) => b.length - a.length);
  const name = names.find(
    (n) =>
      q.startsWith(n) &&
      q.length > n.length &&
      q[n.length] !== '_' &&
      !(/[a-z]$/.test(n) && /[a-z]/.test(q[n.length])),
  );
  return name ? q.slice(name.length).trim() : q;
}

function soundTerms(q: string, { entry, abilities }: QueryModel) {
  const dictionary: Vocabulary = new Map();
  addTerms(dictionary, terms.tags, 'text', true);
  addTerms(dictionary, terms.media, 'type', true);
  if (entry?.group === 'item') {
    if (!entry.hint) addTerms(dictionary, terms.items, 'text', true);
    addTerms(dictionary, terms.itemActions, 'text');
  } else if (entry?.group === 'champion') {
    addTerms(dictionary, terms.slots, 'slot', true);
    for (const [slot, name] of Object.entries(abilities ?? {})) {
      if (name) dictionary.set(name.toLowerCase(), { kind: 'slot', value: slot });
    }
    q = withoutHeroPrefix(q, entry);
  } else {
    addTerms(dictionary, terms.mapNames, 'text');
  }
  return tokens(q, dictionary);
}

export function soundQuery(model: QueryModel) {
  const parts = model.q.trim().toLowerCase().split(/[:：]/, 2);
  const prefix = parts.length === 2 ? parts[0].trim() : '';
  const q = parts[parts.length - 1].trim();
  const numeric = /^\d+$/.test(q);
  const words = q && !numeric && prefix !== 'id' ? soundTerms(q, model) : tokens(q, new Map());
  const media = words.filter((w) => w.kind === 'type').map((w) => w.value);
  const conditions = words.filter((w) => w.kind !== 'type');
  const labels = [...new Set(words.map(label))];
  const explanation =
    labels.length > 1 || (labels.length && labels[0].toLowerCase() !== q) ? labels.join(' ＋ ') : '';
  return {
    prefix,
    q,
    numeric,
    media,
    explanation,
    event(e: { words: string; slot?: string }) {
      if (prefix === 'id') return false;
      if (!media.length && q.length > 1 && e.words.includes(q)) return true;
      return conditions.every((w) =>
        w.kind === 'slot' ? e.slot === w.value : e.words.includes(w.value.toLowerCase()),
      );
    },
    file(t: Pick<Track, 'id' | 'source' | 'title' | 'lobby'>, section?: Pick<Section, 'group' | 'tag'>) {
      if (prefix === 'id' || numeric) return String(t.id) === q;
      if (!conditions.length) return true;
      const text = [t.source, t.title, t.lobby, section?.group, section?.tag]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return conditions.every((w) => w.kind === 'text' && text.includes(w.value.toLowerCase()));
    },
  };
}
