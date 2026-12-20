import { online, ServiceDisconnected, errorText, errorWithId } from '../shared/http';
import { t } from '../shared/i18n';
import { $, api, toast } from '../shared/common';
import { mode } from '../shared/navigation';
import { settings } from '../settings/preferences';
import type { AudioInfo, Track } from '../shared/track-types';

type Probe = AudioInfo | { error: string; saveError?: boolean };

// 同一音频可在多个事件和详情同时出现，按轨道对象订阅，避免逐行改写 React 节点。
const subscribers = new WeakMap<Track, Set<() => void>>();
export function subscribeInfo(track: Track, listener: () => void) {
  const listeners = subscribers.get(track) ?? new Set();
  subscribers.set(track, listeners);
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function setInfo(track: Track, info: Probe) {
  track.info = info;
  for (const listener of subscribers.get(track) ?? []) listener();
}

// 同一物理位置可能显示在多条事件下。结果只跟随本次目录中的位置对象。
export function watchParameters(signal: AbortSignal) {
  const observed = new WeakMap<Element, Track>();
  const visible = new Map<Element, Track>();
  let selected: Track | null = null;
  let timer: number | undefined,
    loading = false;
  const canSave = (t: Track) => settings.save_visible && !t.scope.library && mode === 'find';
  const needsSave = (t: Track) => canSave(t) && !t.saveAttempted;
  window.addEventListener('preferences', schedule, { signal });
  window.addEventListener('resume-find', schedule, { signal });
  window.addEventListener('workbench-connection', schedule, { signal });

  function schedule() {
    clearTimeout(timer);
    if (online && !loading && !signal.aborted) timer = window.setTimeout(load, 100);
  }

  async function load() {
    const queue = [...new Set([selected, ...visible.values()])].filter(
      (t): t is Track => !!t && !t.issue && (!t.info || needsSave(t)),
    );
    if (!online || !queue.length || signal.aborted) return;
    loading = true;
    // 普通和经典可以同屏，各自的来源凭据与声明范围不能混用。
    const { scope, stamp } = queue[0];
    // 断连后补读参数时，已尝试保存的条目和首次保存的条目分开发送。
    const save = needsSave(queue[0]);
    const pending = queue
      .filter((t) => t.scope === scope && t.stamp === stamp && needsSave(t) === save)
      .slice(0, 16);
    const items = pending.map(({ id, source }) => ({ id, source }));
    try {
      if (save) for (const track of pending) track.saveAttempted = true;
      const results: Probe[] = await api('parameters', { scope, stamp, items, save }, signal);
      if (signal.aborted) return;
      const failure = results.find((item) => 'saveError' in item && item.saveError);
      if (save && results.some((item) => !('saveError' in item) || !item.saveError))
        window.dispatchEvent(new Event('library-changed'));
      if (failure && 'error' in failure)
        toast(t('部分声音未能入库 · ', 'Some sounds could not be saved to the library · ') + errorWithId(failure));
      pending.forEach((t, i) => {
        if (!('error' in results[i]) || !t.info) setInfo(t, results[i]);
      });
    } catch (error) {
      if (signal.aborted || error instanceof ServiceDisconnected) return;
      if (save) toast(errorText(error, t('自动保存失败 · ', 'Auto-save failed · ')));
      const failure = {
        get error() {
          return errorText(error);
        },
      };
      for (const track of pending) if (!track.info) setInfo(track, failure);
    } finally {
      loading = false;
    }
    schedule();
  }

  const observer = new IntersectionObserver(
    (entries) => {
      for (const { target, isIntersecting } of entries) {
        const track = observed.get(target);
        if (isIntersecting && target.isConnected && track) visible.set(target, track);
        else visible.delete(target);
      }
      schedule();
    },
    { root: $('results') },
  );
  function reset() {
    clearTimeout(timer);
    observer.disconnect();
    visible.clear();
    selected = null;
  }
  signal.addEventListener('abort', reset, { once: true });
  return {
    reset,
    observe(row: HTMLElement, track: Track) {
      observed.set(row, track);
      if (!track.issue) observer.observe(row);
    },
    unobserve(row: HTMLElement) {
      observer.unobserve(row);
      observed.delete(row);
      visible.delete(row);
    },
    select(track: Track | null) {
      selected = track;
      schedule();
    },
    played(state: AudioInfo) {
      if (!selected || !state.rate || (selected.info && !('error' in selected.info))) return;
      setInfo(selected, state);
    },
  };
}
