import { useCallback, useSyncExternalStore } from 'react';
import { subscribeInfo } from './parameters';
import type { Track } from '../shared/track-types';

function useAudioInfo(track: Track) {
  const subscribe = useCallback((changed: () => void) => subscribeInfo(track, changed), [track]);
  return useSyncExternalStore(subscribe, () => track.info);
}

function duration(seconds: number) {
  if (seconds < 60) return seconds.toFixed(2) + ' 秒';
  const whole = Math.floor(seconds);
  return Math.floor(whole / 60) + ':' + String(whole % 60).padStart(2, '0');
}

export function TrackDuration({ track }: { track: Track }) {
  const info = useAudioInfo(track);
  return (
    <span data-duration="" title={info && ('error' in info ? info.error : info.duration.toFixed(2) + ' 秒')}>
      {!info ? '…' : 'error' in info ? '时长未知' : duration(info.duration)}
    </span>
  );
}

export function TrackSpecs({ track }: { track: Track }) {
  const info = useAudioInfo(track);
  const label = !info
    ? ''
    : 'error' in info
      ? '参数暂不可用'
      : [info.duration.toFixed(2) + ' 秒', info.channels + ' 声道', info.rate + ' Hz', info.format]
          .filter(Boolean)
          .join(' · ');
  return (
    <div
      className="mono"
      id="specs"
      title={info && 'error' in info ? info.error : info?.format ? '格式为解码器默认输出，试听使用 PCM16' : ''}
    >
      {label}
    </div>
  );
}
