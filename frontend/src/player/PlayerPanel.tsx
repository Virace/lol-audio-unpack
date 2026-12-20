import { Icon } from '../shared/Icon';
import { memo, useMemo, type ButtonHTMLAttributes } from 'react';
import { t, useLanguage } from '../shared/i18n';
import { Segments } from '../shared/Segments';
import { trackName } from '../shared/track-labels';
import type { Track } from '../shared/track-types';
import type { Region, Wave } from './preview-stream';

export const modes = [
  { id: 'once', zh: '单次播放', en: 'Play once' },
  { id: 'continuous', zh: '顺序播放', en: 'Play in order' },
  { id: 'list', zh: '列表循环', en: 'Repeat all' },
  { id: 'loop', zh: '单曲循环', en: 'Repeat one' },
  { id: 'random', zh: '随机播放', en: 'Shuffle' },
] as const;
const speeds = [0.5, 0.75, 1, 1.5].map((value) => [String(value), value + '×'] as const);

export type PlayerActions = {
  locate(): void;
  toggleFavorite(): void;
  toggle(): void;
  skip(delta: number): void;
  seek(position: number): void;
  changeMode(): void;
  changeSpeed(rate: number): void;
  setVolume(value: number): void;
  saveVolume(): void;
  toggleMute(): void;
  setStart(): void;
  setEnd(): void;
  clearRegion(): void;
};

type PlayerProps = {
  track: Track;
  favorite: boolean;
  mode: (typeof modes)[number];
  loading: boolean;
  playing: boolean;
  position: number;
  wave?: Wave;
  region?: Region;
  showRegion: boolean;
  speed: number;
  volume: number;
  muted: boolean;
  actions: PlayerActions;
};

function clock(seconds: number) {
  const centis = Math.round(seconds * 100);
  return Math.floor(centis / 6000) + ':' + ((centis % 6000) / 100).toFixed(2).padStart(5, '0');
}

type PlayerButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { label: string; name: string };
function PlayerButton({ name, label, children, ...button }: PlayerButtonProps) {
  return (
    <button type="button" data-ui={name} data-tip={label} aria-label={label} {...button}>
      {children}
    </button>
  );
}

// 播放时钟会频繁更新，只有波形或已播放的色块数变化时才重绘整组柱条。
const Peaks = memo(function Peaks({ peaks, played }: { peaks: number[]; played: number }) {
  return (
    <>
      {peaks.map((peak, i) => (
        <span key={i} className={i < played ? 'lit' : ''} style={{ height: Math.max(3, 93 * peak) + '%' }} />
      ))}
    </>
  );
});

function Waveform({ wave, position, region, loading, actions }: PlayerProps) {
  const duration = wave?.duration ?? 0;
  const progress = duration ? Math.min(1, position / duration) : 0;
  const label = clock(position);
  return (
    <>
      <div className="big-wave-wrap">
        <div
          className="ab-region"
          data-ui="region"
          hidden={!region}
          style={
            region && duration
              ? {
                  left: (region.start / duration) * 100 + '%',
                  width: (((region.end ?? region.start) - region.start) / duration) * 100 + '%',
                }
              : undefined
          }
        />
        <div className="big-wave" data-ui="bars">
          {wave ? (
            <Peaks peaks={wave.peaks} played={Math.ceil(progress * wave.peaks.length)} />
          ) : loading ? (
            t('正在读取并解码…', 'Reading and decoding…')
          ) : (
            t('试听时显示波形', 'Play to see the waveform')
          )}
        </div>
        <div className="playhead" data-ui="head" hidden={!wave} style={{ left: progress * 100 + '%' }} />
        <input
          data-ui="seek"
          type="range"
          min="0"
          max={duration || 1}
          step="0.01"
          aria-label={t('播放位置', 'Playback position')}
          value={position}
          disabled={!wave}
          aria-valuetext={label + ' / ' + clock(duration)}
          onChange={(event) => actions.seek(event.currentTarget.valueAsNumber)}
        />
      </div>
      <div className="wave-ticks">
        <span data-ui="time">{label}</span>
        <span data-ui="end">{wave ? clock(duration) : '–:––'}</span>
      </div>
    </>
  );
}

type TransportProps = Pick<PlayerProps, 'favorite' | 'loading' | 'playing' | 'mode' | 'actions'>;
const Transport = memo(function Transport({ favorite, loading, playing, mode, actions }: TransportProps) {
  const lang = useLanguage();
  return (
    <div className="transport">
      <PlayerButton
        name="favorite"
        label={favorite ? t('取消收藏', 'Remove from favorites') : t('收藏当前声音', 'Add to favorites')}
        aria-pressed={favorite}
        onClick={actions.toggleFavorite}
      >
        <Icon name="heart" size={19} filled={favorite} />
      </PlayerButton>
      <PlayerButton name="previous" label={t('上一条', 'Previous track')} onClick={() => actions.skip(-1)}>
        <Icon name="previous" size={17} />
      </PlayerButton>
      <PlayerButton
        name="play"
        label={loading ? t('取消加载', 'Cancel loading') : playing ? t('暂停', 'Pause') : t('播放', 'Play')}
        data-state={loading ? 'loading' : playing ? 'playing' : 'ready'}
        onClick={actions.toggle}
      >
        <Icon name={loading ? 'stop' : playing ? 'pause' : 'play'} size={21} />
      </PlayerButton>
      <PlayerButton name="next" label={t('下一条', 'Next track')} onClick={() => actions.skip(1)}>
        <Icon name="next" size={17} />
      </PlayerButton>
      <PlayerButton
        name="mode"
        label={t(
          '播放模式 · ' + mode[lang] + '，点击切换',
          'Playback mode · ' + mode[lang] + '. Click to change.',
        )}
        data-mode={mode.id}
        onClick={actions.changeMode}
      >
        <Icon name={mode.id} size={19} />
      </PlayerButton>
    </div>
  );
});

type VolumeProps = Pick<PlayerProps, 'speed' | 'volume' | 'muted' | 'actions'>;
const Volume = memo(function Volume({ speed, volume, muted, actions }: VolumeProps) {
  useLanguage();
  const silent = muted || !volume;
  const percent = silent ? 0 : Math.round(volume * 100);
  return (
    <div className="player-controls">
      <div data-ui="speed" role="group" aria-label={t('播放速度', 'Playback speed')}>
        <Segments
          attribute="speed"
          options={speeds}
          value={String(speed)}
          getTip={(rate) => rate + t(' 倍速', '× speed')}
          onChange={(rate) => actions.changeSpeed(Number(rate))}
        />
      </div>
      <PlayerButton
        name="mute"
        label={silent ? t('恢复音量', 'Unmute') : t('静音', 'Mute')}
        aria-pressed={silent}
        onClick={actions.toggleMute}
      >
        <Icon name={silent ? 'mute' : 'volume'} size={17} />
      </PlayerButton>
      <input
        data-ui="volume"
        type="range"
        className="vol-slider"
        min="0"
        max="100"
        aria-label={t('音量', 'Volume')}
        aria-valuetext={percent + '%'}
        data-tip={t('音量 ', 'Volume ') + percent + '%'}
        value={percent}
        onChange={(event) => actions.setVolume(event.currentTarget.valueAsNumber / 100)}
        onPointerUp={actions.saveVolume}
        onKeyUp={actions.saveVolume}
        onBlur={actions.saveVolume}
      />
    </div>
  );
});

export function PlayerPanel(props: PlayerProps) {
  const { track, favorite, loading, playing, mode, speed, volume, muted, region, actions } = props;
  const lang = useLanguage();
  const title = useMemo(() => trackName(track) || 'ID ' + track.id, [track, lang]);
  const { type } = track;
  return (
    <div className="web-player">
      <div className="player-title">
        <b data-ui="title" data-tip={title}>
          {title}
        </b>
        <span className={'badge b-' + type} data-ui="type">
          {type === 'other' ? t('媒体', 'Media') : type}
        </span>
        <PlayerButton
          name="locate"
          label={t('定位当前声音', 'Show current track in list')}
          onClick={actions.locate}
        >
          <Icon name="locate" size={17} />
        </PlayerButton>
      </div>
      <Waveform {...props} />
      <Transport {...{ favorite, loading, playing, mode, actions }} />
      <Volume {...{ speed, volume, muted, actions }} />
      <div className="ab-controls" data-ui="regionControls" hidden={!props.showRegion}>
        <span data-ui="rangeLabel">
          {region?.end == null ? t('区间循环', 'A–B loop') : t('循环中', 'Looping')}
        </span>
        <button
          type="button"
          data-ui="pointA"
          data-tip={t('以当前播放位置设定区间起点', 'Set the start of the loop here')}
          aria-label={t('设起点 A', 'Set A as the start') + (region ? ' · ' + clock(region.start) : '')}
          disabled={!props.wave}
          onClick={actions.setStart}
        >
          {region ? 'A ' + clock(region.start) : t('设起点 A', 'Set A')}
        </button>
        <button
          type="button"
          data-ui="pointB"
          data-tip={t('以当前位置设定终点并循环试听', 'Set the end here and repeat the loop')}
          aria-label={t('设终点 B', 'Set B as the end') + (region?.end != null ? ' · ' + clock(region.end) : '')}
          disabled={!region}
          onClick={actions.setEnd}
        >
          {region?.end == null ? t('设终点 B', 'Set B') : 'B ' + clock(region.end)}
        </button>
        <PlayerButton
          name="clear"
          label={t('清除区间', 'Clear loop')}
          disabled={!region}
          onClick={actions.clearRegion}
        >
          <Icon name="close" size={16} />
        </PlayerButton>
      </div>
    </div>
  );
}
