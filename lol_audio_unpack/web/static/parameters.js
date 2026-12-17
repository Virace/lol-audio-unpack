import { $, api } from './common.js';

function duration(seconds) {
  if (seconds < 60) return seconds.toFixed(2) + ' 秒';
  const whole = Math.floor(seconds);
  return Math.floor(whole / 60) + ':' + String(whole % 60).padStart(2, '0');
}

// 同一物理位置可能显示在多条事件下。结果只跟随本次目录中的位置对象。
export function watchParameters(signal) {
  const visible = new Map();
  let selected, timer, loading = false;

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
    const pending = [...new Set([selected, ...visible.values()])]
      .filter(t => t && !t.issue && !t.info).slice(0, 16);
    if (!pending.length || signal.aborted) return;
    loading = true;
    const {scope, stamp} = pending[0];
    const items = pending.map(({id, source}) => ({id, source}));
    try {
      const results = await api('parameters', {scope, stamp, items}, signal);
      if (signal.aborted) return;
      pending.forEach((t, i) => {
        if (!results[i].error || !t.info) t.info = results[i];
      });
    } catch (error) {
      if (signal.aborted) return;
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
      if (isIntersecting && target.isConnected) {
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
      else if (!track.issue) observer.observe(row);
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
