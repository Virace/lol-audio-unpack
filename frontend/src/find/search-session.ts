import { errorText } from '../shared/http';
import { t } from '../shared/i18n';
import { $, api, toast } from '../shared/common';
import { chooseSkin, chooseFamily } from '../skins/skins';
import { scopeFor, type SearchCatalog, type SourceModel } from './find-source';
import { watchParameters } from './parameters';
import type { CatalogEntry } from './FindRoster';
import type { Row } from '../shared/track-types';

export type Review = { selected?: Row; offset: number; changed?: boolean };
type Parameters = ReturnType<typeof watchParameters>;
export type Search = SourceModel & {
  parameters: Parameters;
  checking?: boolean;
  filters?: string;
  review?: Review;
  available: Row[];
  summary: () => string;
  empty?: { message: () => string; reveal: boolean };
  offset: number;
};
export type Choice = number | number[] | Map<string, number[]>;

type Enter = (
  entry: CatalogEntry,
  number?: Choice,
  keep?: boolean,
  mediaId?: string,
  reloading?: boolean,
) => Promise<void>;

export function openSkins(model: Search, catalog: SearchCatalog, enter: Enter) {
  const { entry, classic, selection, numbers, signal } = model;
  const scope = { ...catalog.source.scope, champion: entry.id };
  if (!classic) {
    if (!model.scope.champion) return;
    const single = { ...model, scope: { ...model.scope, ...scope } };
    return chooseSkin(single, (ids) => enter(entry, ids, true));
  }
  chooseFamily(
    { scope, classic: classic.id, signal, selected: selection || new Map([[entry.id, numbers]]) },
    (ids) => {
      // 单次查找始终列出实际选择，批量模式才用 null 指代全部皮肤。
      const picks = new Map<string, number[]>();
      for (const [alias, skins] of ids) if (skins) picks.set(alias, skins);
      if (picks.size) void enter(entry, picks, true);
    },
  ).catch((err) => {
    if (err.name !== 'AbortError') toast(errorText(err));
  });
}

export async function checkSource(m: Search, enter: Enter, renderSelection: () => void) {
  if (m.busy || m.checking) return;
  m.checking = true;
  renderSelection();
  try {
    if (!m.mixed && m.stamp && !m.warning && !m.interrupted && !m.lobbyWarning) {
      const { stamp } = await api('media', { ...m.scope, known_stamp: m.stamp }, m.signal);
      if (m.signal.aborted) return;
      if (stamp === m.stamp) {
        toast(t('当前来源未变化', 'The current source is unchanged.'));
        return;
      }
    }
    await enter(m.entry, m.selection || m.numbers, true, '', true);
  } catch (err) {
    if (!m.signal.aborted) toast(errorText(err));
  } finally {
    if (!m.signal.aborted) {
      setTimeout(() => {
        if (!m.signal.aborted) {
          m.checking = false;
          renderSelection();
        }
      }, 1000);
    }
  }
}

export function startTransition(current: Search, initial: boolean) {
  const find = $('find');
  find.classList.toggle('loading-source', initial);
  find.classList.remove('source-wait');
  find.setAttribute('aria-busy', 'true');
  document.querySelector<HTMLElement>('#find .col-mid')!.inert = true;
  $('inspector').inert = true;
  // 快速切换保留已排好的页面。慢请求才给进度反馈。
  const timer = setTimeout(() => find.classList.add('source-wait'), 230);
  current.signal.addEventListener('abort', () => clearTimeout(timer), { once: true });
  return () => {
    clearTimeout(timer);
    const slow = find.classList.contains('source-wait') || initial;
    find.classList.remove('loading-source', 'source-wait');
    find.removeAttribute('aria-busy');
    document.querySelector<HTMLElement>('#find .col-mid')!.inert = false;
    $('inspector').inert = false;
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    for (const id of ['hero', 'results', 'details']) {
      document
        .getElementById(id)
        ?.animate([{ opacity: slow ? 0.42 : 0.78 }, { opacity: 1 }], { duration: 165, easing: 'ease-out' });
    }
    document
      .getElementById('filters')
      ?.animate([{ backgroundPosition: '200% 0' }, { backgroundPosition: '-100% 0' }], {
        duration: 320,
        easing: 'ease-out',
      });
  };
}

// 按一次检索创建独立的取消、探测和筛选状态，命中相同来源时才会沿用皮肤共享证据。
export function prepareSearch(
  catalog: SearchCatalog,
  signal: AbortSignal,
  entry: CatalogEntry,
  number: Choice | undefined,
  previous: Search | undefined,
  mediaId: string,
  reloading: boolean,
) {
  const scope = scopeFor(entry, catalog.source);
  const classic = entry.group === 'champion' ? catalog.entries.find((e) => e.prime_alias === entry.id) : undefined;
  const selection = number instanceof Map ? number : undefined;
  const current: Search = {
    entry,
    scope,
    classic,
    selection,
    skins: [],
    numbers: [],
    tracks: [],
    events: [],
    abilities: {},
    group: '',
    tag: '',
    type: 'ALL',
    lobbyTracks: [],
    raw: '',
    subject: '',
    hideShared: false,
    division: '',
    signal,
    parameters: watchParameters(signal),
    view: 'events',
    q: '',
    busy: true,
    showEmpty: false,
    available: [],
    summary: () => '',
    offset: 0,
  };
  if (previous) {
    const { group, tag, type, view, q, showEmpty } = previous;
    Object.assign(current, { group, tag, type, view, q, showEmpty });
  }
  if (previous && reloading) {
    const { raw, subject, division, showFragments } = previous;
    Object.assign(current, { raw, subject, division, showFragments });
  }
  if (mediaId) Object.assign(current, { view: 'media', q: mediaId });
  if (number instanceof Map) {
    if (classic && !number.has(entry.id)) scope.champion = classic.id;
    number = number.get(scope.champion || entry.id);
  }
  const previousSharing =
    previous && previous.scope.champion === scope.champion
      ? { data: previous.sharing, stamp: previous.stamp }
      : null;
  return { current, number, previousSharing };
}
