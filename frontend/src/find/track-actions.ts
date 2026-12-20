import { $, toast } from '../shared/common';
import { t as tr } from '../shared/i18n';
import { eventLabel } from './catalog';
import { searchMode } from '../shared/navigation';
import { showCover } from '../shell/Studio';
import { openTrackMenu } from './TrackMenu';
import { renderDetails, renderActions } from './Inspector';
import { trackTitle, exportTrack } from './find-rows';
import {
  isFavorite,
  toggleFavorite,
  favoriteRows,
  favoriteSelection,
  favoriteSelectionCount,
} from '../library/favorites';
import { mountPlayer, stop, type PlaybackState } from '../player/player';
import type { Track, Row, TrackScope, SelectionItem } from '../shared/track-types';
import type { Search } from './search-session';
import { SoundSelection } from './sound-selection';
import type { watchParameters } from './parameters';
import type { ExportFormat } from '../delivery/formats';
import type { settings } from '../settings/preferences';

export type TrackActionContext = {
  settings: typeof settings;
  deliver(items: SelectionItem[], format: ExportFormat, picked?: boolean, favorites?: boolean): void;
  quickWav(items: SelectionItem[]): void;
  allowed(count: number): boolean;
  blocked(): boolean;
};

type View = {
  ctx: TrackActionContext;
  model: Search;
  label: string;
  selected?: Row;
  favoriteFocus?: Row;
  favoriteParameters?: ReturnType<typeof watchParameters>;
  rows: Row[];
  audio?: PlaybackState;
};

function showObjectCover({
  scope,
  lobby,
  numbers,
  signal,
  stamp,
}: {
  scope: TrackScope;
  lobby?: Track['lobby'];
  numbers: number[];
  signal: AbortSignal;
  stamp?: string;
}) {
  // 地图的音频凭据不含资料包，背景交给服务端按资料包身份复用。
  if (scope.map && scope.map > 0) return showCover({ ...scope, map: scope.map }, signal);
  return showCover(
    scope.champion && !lobby && numbers.length === 1 ? { ...scope, champion: scope.champion } : null,
    signal,
    stamp,
  );
}

function showCurrentCover({ model, selected }: View) {
  if (searchMode === 'favorites') return;
  if (model.entry?.unavailable) return showCover(null);
  const track = selected?.t;
  if (!track?.version) return showObjectCover(model);
  showObjectCover({
    scope: track.scope,
    lobby: track.lobby,
    numbers: track.scope.skin_ids || [],
    signal: model.signal,
    stamp: track.stamp,
  });
}

// 两个来源共用右栏、导出入口和上下文菜单，异步菜单操作须在执行时重查当前列表。
export function trackActions(
  view: () => View,
  selectionChanged: () => void,
  select: (row: Row, play: boolean) => void,
  selectFavorite: (row: Row, play: boolean) => void,
  toggleReview: () => void,
  onAudio: (state: PlaybackState) => void,
) {
  const cart = new SoundSelection(favoriteTrack, selectionChanged);
  const chosen = cart.chosen;
  function favoriteTrack(row: Pick<Row, 't' | 'e'>): Track {
    const { model, label } = view();
    const { t, e } = row;
    if (t.preferred || t.version) return t;
    const event = e || t.events?.[0];
    return {
      ...t,
      // 收藏保留旧记录的默认说明和稳定标签。换语言只改标题呈现，不重写选择快照。
      title: trackTitle(row, e ? e.tracks.indexOf(t) : 0, 'zh'),
      version: label,
      object:
        t.object ||
        (model.classic && t.scope.champion === model.classic.id ? model.classic.name : model.entry.name),
      preferred: event?.name,
      group: event?.group,
      tag: event?.tag,
      category: event?.category,
      detail: event?.detail,
      event: event && 'tracks' in event ? eventLabel(event as NonNullable<Row['e']>, 'zh') : event?.label,
    };
  }

  function deliverFavorites(tracks: SelectionItem[]) {
    const { ctx } = view();
    if (tracks.length) ctx.deliver(tracks, ctx.settings.format, true, true);
  }

  function inspect() {
    const current = view();
    const { model, selected, favoriteFocus, favoriteParameters } = current;
    const row = searchMode === 'find' ? selected : favoriteFocus;
    const track = row?.t;
    renderExport();
    showCurrentCover(current);
    renderDetails(row, !!model?.mixed, searchMode === 'favorites', !!model?.busy);
    if (!track || !row) {
      stop();
      return;
    }
    if (favoriteFocus) favoriteParameters?.select(track);
    else model.parameters.select(track);
    mountPlayer($('player'), favoriteFocus ? track : favoriteTrack(row), onAudio, toast);
  }

  function renderExport() {
    const { ctx, model, selected, favoriteFocus, rows } = view();
    const library = searchMode === 'favorites';
    const count = library ? favoriteSelectionCount() : chosen.size;
    const t = library ? favoriteFocus?.t : model?.review && !count ? undefined : selected?.t;
    renderActions({
      library,
      index: (library ? favoriteFocus : selected)?.index,
      total: library ? favoriteRows.length : rows.length,
      count,
      track: t,
      review: !!model?.review,
      onReview: toggleReview,
      onExport() {
        if (library) {
          const items = favoriteSelection();
          deliverFavorites(items.length ? items : favoriteFocus ? [favoriteFocus.t] : []);
        } else if (chosen.size) ctx.deliver([...chosen.values()], ctx.settings.format, true);
        else if (selected) exportOne(selected);
      },
    });
  }

  function exportOne(row: Row) {
    const { ctx } = view();
    ctx.deliver([exportTrack(row)], ctx.settings.format);
  }

  function openMenu(
    event: React.MouseEvent<HTMLElement>,
    row: Row,
    checked: boolean,
    toggleChecked?: (checked: boolean) => void,
  ) {
    const { ctx, selected, audio } = view();
    event.preventDefault();
    const library = toggleChecked !== undefined;
    const target = event.currentTarget;
    const index = row.index;
    const { t, e } = row;
    const current =
      audio?.key === t.key || (!library && selected?.index === row.index && audio?.key === selected.t.key);
    // 虚拟行和库内分页都可能复用同一行号。操作时仍须指向打开菜单的那一条。
    const guarded = (action: () => void) => () => {
      if (!target.isConnected || (library ? favoriteRows : view().rows)[index] !== row) return;
      action();
    };
    const quickCount = checked ? (library ? favoriteSelectionCount() : chosen.size) : 1;
    openTrackMenu({
      x: event.clientX,
      y: event.clientY,
      target,
      id: t.id,
      lobby: !!t.lobby,
      canExport: ctx.allowed(1),
      singleSave: ctx.blocked(),
      names: e ? [e.name] : t.preferred ? [t.preferred] : [...new Set(t.events?.map((ev) => ev.name))],
      checked,
      favorite: isFavorite(t),
      playable: !t.issue,
      playing: current && !!audio?.playing,
      loading: current && !!audio?.loading,
      play: guarded(() => (library ? selectFavorite : select)(row, true)),
      choose: guarded(() => (library ? toggleChecked(!checked) : cart.update([row]))),
      collect: guarded(() => toggleFavorite(library ? t : favoriteTrack(row))),
      quickCount,
      quickWav: guarded(() => {
        const tracks =
          quickCount > 1
            ? library
              ? favoriteSelection()
              : [...chosen.values()]
            : [library ? t : exportTrack(row)];
        if (tracks.length !== quickCount)
          return toast(tr('勾选已变化，请重新选择', 'The selection changed. Select the sounds again.'));
        ctx.quickWav(tracks);
      }),
      deliver: guarded(() => (library ? deliverFavorites([t]) : exportOne(row))),
    });
  }

  return { cart, chosen, favoriteTrack, deliverFavorites, inspect, renderExport, openMenu };
}
