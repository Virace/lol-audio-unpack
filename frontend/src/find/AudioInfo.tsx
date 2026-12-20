import { useCallback, useSyncExternalStore } from 'react';
import { subscribeInfo } from './parameters';
import { t, useLanguage } from '../shared/i18n';
import { errorWithId } from '../shared/http';
import type { Track } from '../shared/track-types';

function useAudioInfo(track: Track) {
  const subscribe = useCallback((changed: () => void) => subscribeInfo(track, changed), [track]);
  return useSyncExternalStore(subscribe, () => track.info);
}

function duration(seconds: number) {
  if (seconds < 60) return seconds.toFixed(2) + t(' 秒', ' s');
  const whole = Math.floor(seconds);
  return Math.floor(whole / 60) + ':' + String(whole % 60).padStart(2, '0');
}

export function TrackDuration({ track }: { track: Track }) {
  useLanguage();
  const info = useAudioInfo(track);
  return (
    <span
      data-duration=""
      title={info && ('error' in info ? errorWithId(info) : info.duration.toFixed(2) + t(' 秒', ' s'))}
    >
      {!info ? '…' : 'error' in info ? t('时长未知', 'Unknown') : duration(info.duration)}
    </span>
  );
}

export function TrackSpecs({ track }: { track: Track }) {
  useLanguage();
  const info = useAudioInfo(track);
  const label = !info
    ? ''
    : 'error' in info
      ? t('参数暂不可用', 'Audio details unavailable')
      : [
          info.duration.toFixed(2) + t(' 秒', ' s'),
          info.channels + t(' 声道', info.channels === 1 ? ' channel' : ' channels'),
          info.rate + ' Hz',
          info.format,
        ]
          .filter(Boolean)
          .join(' · ');
  return (
    <div
      className="mono"
      id="specs"
      title={
        info && 'error' in info
          ? errorWithId(info)
          : info?.format
            ? t('格式为解码器默认输出，试听使用 PCM16', 'This is the default decoder format. Previews use PCM16.')
            : ''
      }
    >
      {label}
    </div>
  );
}
