import { ServiceDisconnected, errorText, localizedError, requestSuffix } from '../shared/http';
import { api, toast } from '../shared/common';
import { t } from '../shared/i18n';
import { trackName } from '../shared/track-labels';
import { connectOutput, disconnectOutput } from './devices';
import { settings } from '../settings/preferences';
import type { AudioInfo, Track } from '../shared/track-types';

export type Wave = AudioInfo & { peaks: number[] };
export type Region = { start: number; end?: number };

// 试听可以先结束或切条，已经提交的原件仍需独立报告保存结果。
async function watchSave(key: string, item: Track) {
  try {
    for (;;) {
      await new Promise((resolve) => setTimeout(resolve, 350));
      const result = await api('preview-save', { key });
      if (result.status === 'waiting' || result.status === 'saving') continue;
      if (result.status === 'failed')
        toast(
          [
            t('试听原件未保存', 'Could not save the original during playback'),
            trackName(item) || item.id,
            localizedError(result),
          ].join(' · ') + requestSuffix(result.request_id),
        );
      if (result.status === 'saved') window.dispatchEvent(new Event('library-changed'));
      return;
    }
  } catch (error) {
    toast(
      errorText(error, t('无法确认试听原件是否已保存 · ', 'Could not confirm whether the original was saved · ')),
    );
  }
}

type Callbacks = {
  update: () => void;
  ended: () => void;
  error: (reason: string) => void;
};

export class PreviewStream {
  readonly audio = new Audio();
  wave?: Wave;
  region?: Region;
  private key?: string;
  private pending?: AbortController;
  private reading?: string;
  private again = false;
  private regionTimer?: number;
  private readonly callbacks: Callbacks;
  private readonly events = new AbortController();

  constructor(callbacks: Callbacks) {
    this.callbacks = callbacks;
    const { audio } = this;
    const options = { signal: this.events.signal };
    for (const type of ['playing', 'pause', 'seeked', 'ratechange']) {
      audio.addEventListener(
        type,
        () => {
          this.scheduleRegion();
          callbacks.update();
        },
        options,
      );
    }
    audio.addEventListener(
      'ended',
      () => {
        if (!audio.ended || !this.key) return;
        callbacks.update();
        callbacks.ended();
      },
      options,
    );
    for (const type of ['loadedmetadata', 'progress', 'suspend']) {
      audio.addEventListener(type, () => this.refreshWave(), options);
    }
    audio.addEventListener('error', () => this.failed(), options);
  }

  get loading() {
    return !!this.pending;
  }

  get playing() {
    return !this.loading && !this.audio.paused && !this.audio.ended;
  }

  // 媒体时钟会因缓冲、暂停和变速偏离墙钟。预计到达终点后再核对一次。
  private scheduleRegion() {
    clearTimeout(this.regionTimer);
    const { audio, region } = this;
    if (region?.end == null || audio.paused || audio.seeking) return;
    const remaining = region.end - audio.currentTime;
    if (remaining <= 0) {
      audio.currentTime = region.start;
      return;
    }
    this.regionTimer = window.setTimeout(
      () => this.scheduleRegion(),
      Math.max(8, (1000 * remaining) / audio.playbackRate),
    );
  }

  // 区间只作用于播放器，不改导出使用的原件范围。
  setRegion(region: Region | undefined, loop: boolean) {
    this.region = region;
    this.audio.loop = loop && region?.end == null;
    this.scheduleRegion();
  }

  seek(position: number) {
    const { audio, region } = this;
    if (region?.end != null && (position < region.start || position >= region.end)) {
      this.setRegion(undefined, audio.loop);
    }
    audio.currentTime = position;
    this.callbacks.update();
  }

  // 服务端凭据只属于这一次试听。进度事件密集时合并轮询，切条后丢弃旧响应。
  private async refreshWave() {
    const key = this.key;
    if (!key) return;
    if (this.reading === key) {
      this.again = true;
      return;
    }
    this.reading = key;
    try {
      const wave: Wave = await api('waveform', { key });
      if (this.key !== key || !wave?.duration) return;
      const max = Math.max(1, ...wave.peaks);
      this.wave = { ...wave, peaks: wave.peaks.map((p) => p / max) };
      this.callbacks.update();
    } catch (error) {
      if (this.key === key && !(error instanceof ServiceDisconnected)) this.callbacks.error(errorText(error));
    } finally {
      if (this.reading === key) {
        this.reading = undefined;
        if (this.again) {
          this.again = false;
          void this.refreshWave();
        }
      }
    }
  }

  private async failed() {
    const key = this.key;
    if (!key) return;
    const info = await api('waveform', { key }).catch((error) => error);
    if (this.key !== key) return;
    this.unload();
    this.callbacks.update();
    if (info instanceof ServiceDisconnected) return;
    if (info instanceof Error) return this.callbacks.error(errorText(info));
    this.callbacks.error(
      (info?.error && localizedError(info) + requestSuffix(info.request_id)) ||
        t(
          '无法读取试听音频，请重新试听或刷新来源',
          'Cannot read this audio. Try playing it again or refresh the source.',
        ),
    );
  }

  private async open(item: Track, signal: AbortSignal) {
    const { id, stamp, scope, source } = item;
    const save = settings.save_preview && !scope.library;
    const key: string = await api('preview', { id, stamp, scope, source, save }, signal);
    if (signal.aborted) {
      void api('release', { key }).catch(() => {});
      return;
    }
    this.key = key;
    // 保存任务可以长于试听，去掉事件图以便切换来源后及时释放。
    if (save) void watchSave(key, { ...item, events: undefined });
    this.audio.src = '/preview/' + key;
  }

  async toggle(item: Track) {
    const { audio } = this;
    if (this.pending) {
      this.unload();
      this.callbacks.update();
      return;
    }
    if (!audio.paused) {
      audio.pause();
      return;
    }
    const controller = new AbortController();
    this.pending = controller;
    this.callbacks.update();
    try {
      await connectOutput(audio);
      if (controller.signal.aborted) return;
      if (!this.key) await this.open(item, controller.signal);
      if (controller.signal.aborted) return;
      const region = this.region;
      if (region?.end != null && (audio.currentTime >= region.end || audio.currentTime < region.start)) {
        audio.currentTime = region.start;
      } else if (audio.ended) audio.currentTime = 0;
      audio.playbackRate = audio.defaultPlaybackRate;
      await audio.play();
    } catch (error) {
      if (
        controller.signal.aborted ||
        error instanceof ServiceDisconnected ||
        (error instanceof Error && error.name === 'AbortError') ||
        audio.error
      )
        return;
      if (this.key) {
        this.unload();
        this.callbacks.update();
      }
      this.callbacks.error(
        error instanceof Error && error.name === 'NotAllowedError'
          ? t('浏览器需要播放许可，请再次点击试听', 'Your browser blocked playback. Click Play again.')
          : error instanceof DOMException || !(error instanceof Error)
            ? t(
                '浏览器无法播放这条音频，请重新试听或检查输出设备。',
                'Your browser could not play this audio. Try again or check your audio output.',
              )
            : errorText(error),
      );
    } finally {
      if (this.pending === controller) {
        this.pending = undefined;
        this.callbacks.update();
      }
    }
  }

  unload() {
    this.pending?.abort();
    this.pending = undefined;
    this.audio.pause();
    this.audio.removeAttribute('src');
    this.audio.load();
    if (this.key) void api('release', { key: this.key }).catch(() => {});
    this.key = this.wave = this.reading = undefined;
    this.again = false;
    this.setRegion(undefined, this.audio.loop);
  }

  dispose() {
    this.events.abort();
    disconnectOutput(this.audio);
    this.unload();
  }
}
