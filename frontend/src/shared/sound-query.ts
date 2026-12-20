import terms from '../../../lol_audio_unpack/web/search_terms.json' with { type: 'json' };
import skills from '../../../lol_audio_unpack/lookup/skill_terms.json' with { type: 'json' };
import { heroKeywords, type SearchEntry } from './hero-search';
import { label, labels } from './labels';
import { t } from './i18n';
import type { EventInfo, Section, Track } from './track-types';

type QueryModel = {
  q: string;
  entry?: SearchEntry;
  abilities?: Record<string, string>;
};
export type Word = { kind: 'text' | 'slot' | 'type' | 'id' | 'label' | 'saved'; value: string };
type Vocabulary = Map<string, Word>;
type Aliases = Record<string, string[]>;
const related = new Map(Object.entries(terms.related));
const saved = new Map(Object.entries(terms.saved));

// 先看完整原名和编号，再优先匹配最长的多词短语。英文单词或编号的中间不能拆出技能键。
function tokens(query: string, vocabulary: Vocabulary) {
  if (!query) return [];
  query = query.replace(/[\s+＋]+/g, ' ').trim();
  const keys = [...vocabulary.keys()].sort((a, b) => b.length - a.length);
  const words: Word[] = [];
  let start = 0;
  for (let i = 0; i < query.length;) {
    if (query[i] === ' ') {
      if (i > start) words.push({ kind: 'text', value: query.slice(start, i) });
      start = ++i;
      continue;
    }
    if (!i || query[i - 1] === ' ') {
      const end = query.indexOf(' ', i);
      const word = query.slice(i, end < 0 ? query.length : end);
      if (word.includes('_') || /^id:\d+$/.test(word)) {
        words.push(word.includes('_') ? { kind: 'text', value: word } : { kind: 'id', value: word.slice(3) });
        i += word.length;
        start = i;
        continue;
      }
    }
    const key = keys.find(
      (k) =>
        query.startsWith(k, i) &&
        !(/[a-z0-9]$/.test(k) && /[a-z0-9]/.test(query[i + k.length] || '')) &&
        !(/^[a-z0-9]/.test(k) && /[a-z0-9]/.test(query[i - 1] || '')),
    );
    if (!key) {
      i++;
      continue;
    }
    if (start < i) words.push({ kind: 'text', value: query.slice(start, i) });
    words.push(vocabulary.get(key)!);
    i += key.length;
    start = i;
  }
  if (start < query.length) words.push({ kind: 'text', value: query.slice(start) });
  return words;
}

function addTerms(dictionary: Vocabulary, table: Aliases, kind: Word['kind'], includeKey = false) {
  for (const [value, names] of Object.entries(table)) {
    const titles = kind === 'type' || kind === 'label' ? Object.values(labels[value]) : [];
    for (const name of [...titles, ...names, ...(includeKey ? [value] : [])]) {
      if (name) dictionary.set(name.toLowerCase(), { kind, value });
    }
  }
}

const commonTerms: Vocabulary = new Map();
addTerms(commonTerms, terms.tags, 'label');
addTerms(commonTerms, terms.media, 'type', true);
addTerms(commonTerms, skills, 'slot', true);
// 地图的终极技能是模式事件。明确写出 R 的查询和英雄条目只匹配技能槽。
const generalTerms = new Map(commonTerms);
addTerms(generalTerms, { ultimate_ability: skills.R.filter((word) => !word.startsWith('R')) }, 'label');
const libraryTerms = new Map(generalTerms);
// “大招”也命中已保存的“移动 · 大招就绪”，明确输入 R 时才限定技能标签。
for (const term of saved.keys()) libraryTerms.set(term.toLowerCase(), { kind: 'saved', value: term });

function explanationFor(word: Word) {
  if (word.kind === 'slot') {
    if (word.value === 'R') return 'R ' + label('ultimate');
    if (word.value === 'P') return 'P ' + label('passive');
  }
  return word.kind === 'type' || word.kind === 'label' ? label(word.value) : word.value;
}

export function matchesLabel(word: Word, ids: string[]) {
  const candidates = (word.kind === 'saved' ? saved : related).get(word.value);
  return candidates ? candidates.some((id) => ids.includes(id)) : ids.includes(word.value);
}

// 收藏只查已保留的事件；离线库由 Python 用同一份词表检索该位置的所有事件。
export function libraryQuery(query: string) {
  const input = query
    .trim()
    .toLowerCase()
    .replace(/(?<!\S)id[:：]\s*(?=\d)/g, 'id:');
  if (/^\d+$/.test(input)) return [{ kind: 'id' as const, value: input }];
  return tokens(input, libraryTerms);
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
  const dictionary = new Map(entry?.group === 'champion' ? commonTerms : generalTerms);
  if (entry?.group === 'item') {
    if (!entry.hint) addTerms(dictionary, terms.items, 'text', true);
    addTerms(dictionary, terms.itemActions, 'text');
  } else if (entry?.group === 'champion') {
    for (const [slot, name] of Object.entries(abilities ?? {})) {
      if (name) dictionary.set(name.toLowerCase().trim().replace(/\s+/g, ' '), { kind: 'slot', value: slot });
    }
    q = withoutHeroPrefix(q, entry);
  } else {
    addTerms(dictionary, terms.mapNames, 'text', true);
  }
  return tokens(q, dictionary);
}

export function soundQuery(model: QueryModel) {
  const parts = model.q.trim().toLowerCase().split(/[:：]/, 2);
  const prefix = parts.length === 2 ? parts[0].trim() : '';
  const q = parts[parts.length - 1].trim();
  const numeric = /^\d+$/.test(q);
  const words = q && !numeric && prefix !== 'id' ? soundTerms(q, model) : [];
  const media = words.filter((w) => w.kind === 'type').map((w) => w.value);
  const conditions = words.filter((w) => w.kind !== 'type');
  const labels = [...new Set(words.map(explanationFor))];
  const explanation =
    labels.length > 1 || (labels.length && labels[0].toLowerCase() !== q) ? labels.join(t(' ＋ ', ' + ')) : '';
  return {
    prefix,
    q,
    numeric,
    media,
    explanation,
    event(e: EventInfo) {
      if (prefix === 'id' || numeric) return false;
      return conditions.every((w) => {
        if (w.kind === 'slot') return e.slot === w.value;
        if (w.kind === 'label') return matchesLabel(w, [e.tag, e.group, e.detail || '']);
        return w.kind === 'text' && e.words.includes(w.value.toLowerCase());
      });
    },
    file(t: Pick<Track, 'id' | 'source' | 'title' | 'lobby' | 'skins'>, section?: Pick<Section, 'group' | 'tag'>) {
      if (prefix === 'id' || numeric) return String(t.id) === q;
      if (!conditions.length) return true;
      const identifiers = t.lobby
        ? ['lobby', 'champion_select', t.lobby]
        : t.skins?.includes(0)
          ? ['base_skin']
          : [];
      const text = [t.source, t.title, t.lobby, section?.group, section?.tag]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return conditions.every((w) =>
        w.kind === 'label'
          ? matchesLabel(w, identifiers)
          : w.kind === 'text' && text.includes(w.value.toLowerCase()),
      );
    },
  };
}
