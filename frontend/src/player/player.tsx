import { createRoot, type Root } from 'react-dom/client';
import { settings, persist } from '../settings/preferences';
import { t } from '../shared/i18n';
import { PlayerPanel, modes, type PlayerActions } from './PlayerPanel';
import { PreviewStream, type Region } from './preview-stream';
import type { AudioInfo, Track } from '../shared/track-types';

type Navigation = {
  step(delta: number, play: boolean, automatic: boolean, mode: string): void;
  isFavorite(item: Track): boolean;
  toggleFavorite(item: Track): void;
  locate(): void;
};

export type PlaybackState = AudioInfo & {
  key: string;
  playing: boolean;
  loading: boolean;
  progress: number;
};

type Focus = {
  item: Track;
  onState: (state: PlaybackState) => void;
  onError: (message: string) => void;
};

type Session = Focus & {
  stream: PreviewStream;
  favorite: boolean;
};

let navigation: Navigation;
let current: Session | undefined;
let panel: Root | undefined;
let panelTimer: number | undefined;
let mode: (typeof modes)[number] = modes[0];
const defaultVolume = 0.2;
let volume = defaultVolume;
let muted = false;
window.addEventListener('profile-loaded', () => {
  ({ volume, muted } = settings);
  mode = modes.find((option) => option.id === settings.mode) ?? modes[0];
});

export function setNavigation(actions: Navigation) {
  navigation = actions;
}

export function skip(delta: number) {
  navigation.step(delta, true, false, mode.id);
}

export function toggle() {
  return current?.stream.toggle(current.item);
}

export function refreshFavorite() {
  if (!current) return;
  current.favorite = navigation.isFavorite(current.item);
  render();
}

// 列表的高频进度只写入已挂载行的 CSS 变量，避免滚动时反复渲染整版结果。
const playbackRows = new Map<HTMLElement, string>();
let progressFrame = 0;

function paintProgress() {
  if (!current || !playbackRows.size) return;
  const { audio, wave } = current.stream;
  const duration = wave?.duration || audio.duration;
  const ratio =
    !audio.ended && Number.isFinite(duration) && duration > 0 ? Math.min(1, audio.currentTime / duration) : 0;
  for (const [row, key] of playbackRows) {
    row.style.setProperty('--played', key === current.item.key ? String(ratio) : '0');
  }
  if (!progressFrame && !audio.paused && !audio.ended) {
    progressFrame = requestAnimationFrame(() => {
      progressFrame = 0;
      paintProgress();
    });
  }
}

export function followPlayback(row: HTMLElement, key: string) {
  playbackRows.set(row, key);
  paintProgress();
  return () => {
    playbackRows.delete(row);
    row.style.removeProperty('--played');
  };
}

function render() {
  if (!current || !panel) return;
  const { stream, item, favorite } = current;
  panel.render(
    <PlayerPanel
      track={item}
      favorite={favorite}
      mode={mode}
      speed={settings.speed}
      volume={volume}
      muted={muted}
      loading={stream.loading}
      playing={stream.playing}
      position={stream.audio.currentTime}
      wave={stream.wave}
      region={stream.region}
      showRegion={settings.region}
      actions={controls}
    />,
  );
}

function update() {
  if (!current) return;
  const { stream, item, onState } = current;
  const { audio, wave, playing, loading } = stream;
  const { duration = 0, channels = 0, rate = 0 } = wave || {};
  const progress = duration ? Math.min(1, audio.currentTime / duration) : 0;
  render();
  if (playing && panelTimer == null) panelTimer = window.setInterval(update, 65);
  if (!playing && panelTimer != null) {
    clearInterval(panelTimer);
    panelTimer = undefined;
  }
  onState({ key: item.key, playing, loading, progress, duration, channels, rate });
  if (!playing || !progressFrame) paintProgress();
}

function setRegion(region?: Region) {
  current?.stream.setRegion(region, mode.id === 'loop');
  render();
}

window.addEventListener('preferences', () => {
  if (!settings.region) setRegion();
  else render();
});

function adjustVolume() {
  if (!current) return;
  const { audio } = current.stream;
  audio.muted = muted;
  audio.volume = volume;
  render();
}

const controls: PlayerActions = {
  toggle,
  skip,
  locate: () => navigation.locate(),
  toggleFavorite() {
    if (current) navigation.toggleFavorite(current.item);
  },
  seek(position) {
    current?.stream.seek(position);
  },
  changeMode() {
    mode = modes[(modes.indexOf(mode) + 1) % modes.length];
    void persist({ mode: mode.id });
    setRegion();
  },
  changeSpeed(speed) {
    if (!current) return;
    const { audio } = current.stream;
    audio.defaultPlaybackRate = audio.playbackRate = speed;
    void persist({ speed });
    render();
  },
  setStart() {
    if (!current?.stream.wave) return;
    const start = current.stream.audio.currentTime;
    if (start >= current.stream.wave.duration)
      return current.onError(t('请先把播放位置移到起点', 'Seek to the start of the loop first.'));
    setRegion({ start });
  },
  setEnd() {
    if (!current?.stream.region) return;
    const { audio, region, loading } = current.stream;
    const end = audio.currentTime;
    if (end <= region.start)
      return current.onError(t('请先移动到起点 A 之后再设置终点', 'Move past point A before setting point B.'));
    // 本次区间循环临时接管播放模式，保留用户的长期偏好。
    mode = modes[0];
    setRegion({ start: region.start, end });
    audio.currentTime = region.start;
    if (audio.paused && !loading) void toggle();
  },
  clearRegion: () => setRegion(),
  setVolume(value) {
    volume = value;
    muted = false;
    adjustVolume();
  },
  saveVolume() {
    void persist({ volume, muted });
  },
  toggleMute() {
    muted = volume > 0 && !muted;
    if (!volume) volume = defaultVolume;
    adjustVolume();
    controls.saveVolume();
  },
};

export function stop(keepPanel = false) {
  if (!keepPanel) panel?.render(null);
  if (!current) return;
  const { stream, item, onState } = current;
  current = undefined;
  cancelAnimationFrame(progressFrame);
  progressFrame = 0;
  for (const row of playbackRows.keys()) row.style.removeProperty('--played');
  clearInterval(panelTimer);
  panelTimer = undefined;
  stream.dispose();
  onState({ key: item.key, playing: false, loading: false, progress: 0, duration: 0, channels: 0, rate: 0 });
}

function ended() {
  if (current?.stream.region?.end != null) void toggle();
  else if (['continuous', 'list', 'random'].includes(mode.id)) navigation.step(1, true, true, mode.id);
}

// 右侧检视栏的播放器跨条目复用，切条释放旧流，保留控件焦点和已选输出设备。
export function mountPlayer(
  element: HTMLElement,
  item: Track,
  onState: Focus['onState'],
  onError: Focus['onError'],
) {
  panel ??= createRoot(element);
  const favorite = navigation.isFavorite(item);
  if (current) {
    if (current.item.key !== item.key) current.stream.unload();
    Object.assign(current, { item, onState, onError, favorite });
  } else {
    const stream = new PreviewStream({ update, ended, error: (reason) => current?.onError(reason) });
    stream.audio.defaultPlaybackRate = settings.speed;
    stream.audio.volume = volume;
    stream.audio.muted = muted;
    stream.audio.loop = mode.id === 'loop';
    current = { stream, item, onState, onError, favorite };
  }
  update();
}
