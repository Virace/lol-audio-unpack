import { $, api, toast } from './common.js';
import { settings } from './preferences.js';

function duration(seconds) {
  if (seconds < 60) return seconds.toFixed(2) + ' 秒';
  const whole = Math.floor(seconds);
  return Math.floor(whole / 60) + ':' + String(whole % 60).padStart(2, '0');
}

// 同一物理位置可能显示在多条事件下。结果只跟随本次目录中的位置对象。
export function watchParameters(signal) {
  const visible = new Map();
  let selected, timer, loading = false;
  const canSave = t => settings.save_visible && !t.scope.library && !$('find').hidden && $('favorites').hidden;
  const needsSave = t => canSave(t) && !t.saveAttempted;
  window.addEventListener('preferences', schedule, {signal});
  window.addEventListener('resume-find', schedule, {signal});

  function render(track, row) {
    const info = track.info;
    if (!info) return;
    const label = row?.querySelector('[data-duration]');
    if (label) {
      label.textContent = info.error ? '时长未知' : duration(info.duration);
      label.title = info.error || info.duration.toFixed(2) + ' 秒';
    }
    const specs = $('specs');
    if (track === selected && specs) {
      specs.textContent = info.error ? '参数暂不可用' :
        [info.duration.toFixed(2)+' 秒', info.channels+' 声道', info.rate+' Hz', info.format].filter(Boolean).join(' · ');
      specs.title = info.error || (info.format ? '格式为解码器默认输出，试听使用 PCM16' : '');
    }
  }

  function schedule() {
    clearTimeout(timer);
    if (!loading && !signal.aborted) timer = setTimeout(load, 100);
  }

  async function load() {
    const queue = [...new Set([selected, ...visible.values()])]
      .filter(t => t && !t.issue && (!t.info || needsSave(t)));
    if (!queue.length || signal.aborted) return;
    loading = true;
    // 普通和经典可以同屏，各自的来源凭据与声明范围不能混用。
    const {scope, stamp} = queue[0];
    const pending = queue.filter(t => t.scope===scope && t.stamp===stamp).slice(0, 16);
    const items = pending.map(({id, source}) => ({id, source}));
    try {
      const save = canSave(pending[0]);
      if (save) for (const track of pending) track.saveAttempted=true;
      const results = await api('parameters', {scope, stamp, items, save}, signal);
      if (signal.aborted) return;
      const failure=results.find(item => item.saveError);
      if (save && results.some(item => !item.saveError)) window.dispatchEvent(new Event('library-changed'));
      if (failure) toast('部分声音未能入库 · '+failure.error);
      pending.forEach((t, i) => {
        if (!results[i].error || !t.info) t.info = results[i];
      });
    } catch (error) {
      if (signal.aborted) return;
      if (settings.save_visible) toast('自动保存失败 · '+error.message);
      for (const t of pending) t.info ||= {error:error.message};
    } finally {
      loading = false;
    }
    for (const [row, t] of visible) render(t, row);
    if (selected) render(selected);
    schedule();
  }

  const observer = new IntersectionObserver(entries => {
    for (const {target, isIntersecting} of entries) {
      if (isIntersecting && target.isConnected && target.track) {
        visible.set(target, target.track);
        render(target.track, target);
      } else visible.delete(target);
    }
    schedule();
  }, {root:$('results')});
  function reset() {
    clearTimeout(timer);
    observer.disconnect();
    visible.clear();
    selected = null;
  }
  signal.addEventListener('abort', reset, {once:true});
  return {
    reset,
    observe(row, track) {
      row.track = track;
      if (track.info) render(track, row);
      if (!track.issue) observer.observe(row);
    },
    unobserve(row) {
      observer.unobserve(row);
      row.track = null;
      visible.delete(row);
    },
    select(track) {
      selected = track;
      if (track) render(track);
      schedule();
    },
    played(state) {
      if (!selected || !state.rate || (selected.info && !selected.info.error)) return;
      selected.info = state;
      render(selected);
      for (const [row, t] of visible) if (t === selected) render(t, row);
    }
  };
}
