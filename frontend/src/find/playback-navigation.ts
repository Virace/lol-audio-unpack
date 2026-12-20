import { $, toast } from '../shared/common';
import { t } from '../shared/i18n';
import { locationHighlight } from '../shared/interaction';
import { mode as page, searchMode } from '../shared/navigation';
import { reveal } from './Results';
import { skip, toggle, setNavigation } from '../player/player';
import { isFavorite, toggleFavorite, favoriteRows, revealFavorite, turnPage } from '../library/favorites';
import { choice } from './sound-selection';
import type { Row, Track, TrackScope } from '../shared/track-types';

type Navigation = {
  current(): Row | undefined;
  libraryRow(): Row | undefined;
  rows(): Row[];
  playing(): boolean;
  scope(): TrackScope;
  reviewing(): boolean;
  chosen: ReadonlyMap<string, Track>;
  select(row: Row, play: boolean): void;
  selectFavorite(row: Row, play: boolean): void;
  openLibrary(): void;
  openGame(): void;
  review(): void;
  reset(event: boolean): void;
};

function locate(view: Navigation) {
  const library = view.libraryRow();
  if (library) {
    view.openLibrary();
    revealFavorite(library.index, locationHighlight());
    return;
  }
  if (page !== 'find') view.openGame();
  const selected = view.current();
  if (!selected) return;
  if (selected.index < 0 && view.reviewing()) {
    if (!view.chosen.has(choice(selected.t)))
      return toast(t('当前声音不在已选清单中', 'This sound is not in your selection.'));
  } else if (selected.index < 0 && view.chosen.has(choice(selected.t))) {
    view.review();
  } else if (selected.index < 0) {
    const { client, champion, map } = view.scope();
    const source = selected.t.scope;
    if (source.client !== client || source.champion !== champion || source.map !== map) {
      return toast(
        t(
          '当前声音来自其他对象，请重新选择该对象',
          'This sound belongs to another entry. Select that entry first.',
        ),
      );
    }
    view.reset(!!selected.e);
  }
  requestAnimationFrame(() => {
    const current = view.current();
    if (current) reveal(current.index, locationHighlight());
  });
}

async function step(view: Navigation, delta: number, play: boolean, automatic: boolean, mode: string) {
  const favorites = !!view.libraryRow() || (!automatic && searchMode === 'favorites');
  const queue = favorites ? favoriteRows : view.rows();
  const select = favorites ? view.selectFavorite : view.select;
  const current = view.current();
  const index = favorites ? queue.findIndex((row) => row.t.key === current?.t.key) : (current?.index ?? -1);
  if (!queue.length || (automatic && index < 0)) return;
  if (favorites && mode !== 'random' && index >= 0 && (index + delta < 0 || index + delta >= queue.length)) {
    if (await turnPage(delta, play, !automatic || mode !== 'continuous')) return;
  }
  if (mode === 'random' && queue.length > 1) {
    const start = Math.floor(Math.random() * (queue.length - 1)) + 1;
    for (let i = 0; i < queue.length; i++) {
      const candidate = queue[(Math.max(0, index) + start + i) % queue.length];
      if (!candidate.t.issue && candidate.t.key !== current?.t.key) return select(candidate, play);
    }
  }
  for (let i = 1; i <= queue.length; i++) {
    const pos = (index < 0 && delta < 0 ? queue.length : index) + i * delta;
    if (automatic && mode === 'continuous' && pos >= queue.length) return;
    const next = queue[(pos + queue.length) % queue.length];
    if (!next.t.issue) {
      if (next !== current || !view.playing()) select(next, play);
      return;
    }
  }
}

export function bindNavigation(view: Navigation) {
  setNavigation({
    step: (delta, play, automatic, mode) => step(view, delta, play, automatic, mode),
    isFavorite,
    toggleFavorite,
    locate: () => locate(view),
  });
  document.addEventListener('keydown', (event) => {
    if (
      (page !== 'find' && page !== 'favorites') ||
      $('inspector')!.inert ||
      document.querySelector('dialog[open]') ||
      event.ctrlKey ||
      event.altKey ||
      !(event.target instanceof Element) ||
      event.target.closest('#filters,.toc,#player,input,select,textarea,[contenteditable]')
    )
      return;
    if (event.key === ' ' && view.current() && !event.target.closest('button')) {
      event.preventDefault();
      void toggle();
    }
    if (!['ArrowDown', 'ArrowUp'].includes(event.key)) return;
    event.preventDefault();
    skip(event.key === 'ArrowDown' ? 1 : -1);
  });
}
