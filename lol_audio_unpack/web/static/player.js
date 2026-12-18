import { api, toast } from './common.js';
import { settings, persist } from './preferences.js';
import { connectOutput, disconnectOutput } from './devices.js';
import { selectChoice } from './interaction.js';

// 跨检视栏重绘保留当前音轨。只有用户请求试听时才读取音频。
let current = null;
// 只更新当前可见的播放行。列表虚拟化、换页或切换筛选时按音轨重新绑定。
const playbackRows = new Map();
let progressFrame = 0;

function paintProgress() {
  if (!current || !playbackRows.size) return;
  const { audio, wave, item, key } = current;
  const duration = wave?.duration || audio.duration;
  const ratio = key && !audio.ended && Number.isFinite(duration) && duration > 0
    ? Math.min(1, audio.currentTime / duration) : 0;
  for (const [row, track] of playbackRows) {
    row.style.setProperty('--played', track === item.key ? String(ratio) : '0');
  }
  if (!progressFrame && !audio.paused && !audio.ended) {
    progressFrame = requestAnimationFrame(() => {
      progressFrame = 0;
      paintProgress();
    });
  }
}

export function followPlayback(row, key) {
  playbackRows.set(row, key);
  paintProgress();
  return () => {
    playbackRows.delete(row);
    row.style.removeProperty('--played');
  };
}

const defaultVolume = 0.2;
let volume = defaultVolume;
let muted = false;
const repeatPath = 'm14 2 4 4-4 4M3 13V9q0-3 3-3h12m-8 16-4-4 4-4m11-3v4q0 3-3 3H6';
const modes = [
  { id: 'once', name: '单次播放', path: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M10 10l2-2v8' },
  { id: 'continuous', name: '顺序播放', path: 'M3 5h18M3 11h9M3 17h7m6-6 6 5-6 5z' },
  { id: 'list', name: '列表循环', path: repeatPath },
  { id: 'loop', name: '单曲循环', path: repeatPath + 'M10 11l2-2v6' },
  { id: 'random', name: '随机播放', path: 'M3 6h2c5 0 8 12 13 12h3m-3-3 3 3-3 3M3 18h2q2 0 5-4m4-4q2-4 4-4h3m-3-3 3 3-3 3' },
];
let mode = 'once';
let speed = 1;
window.addEventListener('profile-loaded',()=>{
  ({volume,muted,mode,speed}=settings);
});
let navigation;

export function setNavigation(actions) {
  navigation = actions;
}

export function skip(delta) {
  navigation.step(delta, true, false, mode);
}

function hint(button, label) {
  button.dataset.tip = label;
  button.setAttribute('aria-label', label);
}

function setFavorite(button, active) {
  button.setAttribute('aria-pressed', String(active));
  hint(button, active ? '取消收藏' : '收藏当前声音');
}

export function refreshFavorite() {
  if (current) setFavorite(current.ui.favorite, navigation.isFavorite(current.item));
}

function updateRegionPreference(clip) {
  clip.ui.regionControls.hidden = !settings.region;
  if (clip.ui.regionControls.hidden) clearRegion(clip);
}

window.addEventListener('preferences', () => {
  if (current) updateRegionPreference(current);
});

function clock(seconds) {
  const centis = Math.round(seconds * 100);
  return Math.floor(centis / 6000) + ':' + (centis % 6000 / 100).toFixed(2).padStart(5, '0');
}

// 片段只控制这次试听。选区绝不改变传给导出的原件范围。
function showRegion(clip) {
  const { ui, wave, a, b, audio } = clip;
  audio.loop = mode === 'loop' && b == null;
  ui.pointA.disabled = !wave;
  ui.pointB.disabled = a == null;
  ui.clear.disabled = a == null;
  ui.pointA.textContent = a == null ? '设起点 A' : 'A ' + clock(a);
  ui.pointB.textContent = b == null ? '设终点 B' : 'B ' + clock(b);
  ui.region.hidden = a == null;
  if (wave && a != null) {
    ui.region.style.left = (a / wave.duration * 100) + '%';
    ui.region.style.width = ((b ?? a) - a) / wave.duration * 100 + '%';
  }
  ui.rangeLabel.textContent = b == null ? '区间循环' : '循环中';
  scheduleRegion(clip);
}

function clearRegion(clip) {
  clip.a = clip.b = null;
  showRegion(clip);
}

// 媒体时钟会因缓冲、暂停和变速偏离墙钟。到达预计终点后重新核对。
function scheduleRegion(clip) {
  clearTimeout(clip.regionTimer);
  const { audio, a, b } = clip;
  if (current !== clip || b == null || audio.paused || audio.seeking) return;
  const remaining = b - audio.currentTime;
  if (remaining <= 0) {
    audio.currentTime = a;
    return;
  }
  clip.regionTimer = setTimeout(() => scheduleRegion(clip), Math.max(8, 1000 * remaining / audio.playbackRate));
}

// 波形只展示服务端已经解码的区间，进度事件密集时合并请求。
async function refreshWave(clip) {
  const key = clip.key;
  if (!key || current !== clip) return;
  if (clip.reading === key) {
    clip.again = true;
    return;
  }
  clip.reading = key;
  try {
    const wave = await api('waveform', { key });
    if (current !== clip || clip.key !== key || !wave?.duration) return;
    const max = Math.max(1, ...wave.peaks);
    clip.wave = { ...wave, peaks: wave.peaks.map(p => p / max) };
    draw(clip);
  } catch (error) {
    if (current === clip && clip.key === key) clip.onError(error.message);
  } finally {
    if (clip.reading === key) {
      clip.reading = null;
      if (clip.again) {
        clip.again = false;
        refreshWave(clip);
      }
    }
  }
}

function draw(clip) {
  const { ui, wave } = clip;
  if (wave) {
    if (ui.bars.childElementCount !== wave.peaks.length) {
      ui.bars.replaceChildren(...wave.peaks.map(() => document.createElement('span')));
    }
    wave.peaks.forEach((peak, i) => {
      ui.bars.children[i].style.height = Math.max(3, 93 * peak) + '%';
    });
  } else {
    ui.bars.textContent = clip.pending ? '正在读取并解码…' : '试听时显示波形';
  }
  ui.end.textContent = wave ? clock(wave.duration) : '–:––';
  ui.seek.max = wave?.duration ?? 1;
  ui.seek.disabled = !wave;
  ui.head.hidden = !wave;
  showRegion(clip);
  clip.played = -1;
  update(clip);
}

function update(clip) {
  if (current !== clip) return;
  const { audio, wave, ui } = clip;
  const loading = Boolean(clip.pending);
  const playing = !loading && !audio.paused && !audio.ended;
  const { duration = 0, channels = 0, rate = 0 } = wave || {};
  const progress = duration ? Math.min(1, audio.currentTime / duration) : 0;
  const position = clock(audio.currentTime);
  const action = loading ? '取消加载' : playing ? '暂停' : '播放';
  const state = loading ? 'loading' : playing ? 'playing' : 'ready';
  if (ui.play.dataset.state !== state) {
    hint(ui.play, action);
    ui.play.dataset.state = state;
  }
  ui.time.textContent = position;
  ui.head.style.left = progress * 100 + '%';
  ui.seek.value = audio.currentTime;
  ui.seek.setAttribute('aria-valuetext', position + ' / ' + clock(duration));
  if (wave) {
    const played = Math.ceil(progress * wave.peaks.length);
    if (clip.played !== played) {
      clip.played = played;
      for (let i = 0; i < ui.bars.childElementCount; i++) {
        ui.bars.children[i].classList.toggle('lit', i < played);
      }
    }
  }
  if (playing && !clip.timer) clip.timer = setInterval(() => update(clip), 65);
  if (!playing && clip.timer) {
    clearInterval(clip.timer);
    clip.timer = null;
  }
  clip.onState({ key: clip.item.key, playing, loading, progress, duration, channels, rate });
  if (!playing || !progressFrame) paintProgress();
}

function unload(clip) {
  cancelAnimationFrame(progressFrame);
  progressFrame = 0;
  for (const row of playbackRows.keys()) row.style.removeProperty('--played');
  clearInterval(clip.timer);
  clip.timer = null;
  clip.pending?.abort();
  clip.pending = null;
  clip.audio.pause();
  clip.audio.removeAttribute('src');
  clip.audio.load();
  if (clip.key) api('release', { key: clip.key }).catch(() => {});
  clip.key = clip.wave = null;
  clip.reading = null;
  clip.again = false;
  clearRegion(clip);
}

export function stop(keepPanel=false) {
  const clip = current;
  if (!keepPanel) document.getElementById('player').replaceChildren();
  if (!clip) return;
  current = null;
  disconnectOutput(clip.audio);
  unload(clip);
  clip.onState({ key: clip.item.key, playing: false, loading: false, progress: 0,
    duration: 0, channels: 0, rate: 0 });
}

// 试听可以先结束或切条，已经提交的原件仍需独立报告保存结果。
async function watchSave(key, title) {
  try {
    for (;;) {
      await new Promise(resolve => setTimeout(resolve, 350));
      const result = await api('preview-save', { key });
      if (result.status === 'waiting' || result.status === 'saving') continue;
      if (result.status === 'failed') toast('试听原件未保存 · ' + title + ' · ' + result.error);
      if (result.status === 'saved') window.dispatchEvent(new Event('library-changed'));
      return;
    }
  } catch (error) {
    toast('无法确认试听原件是否已保存 · ' + error.message);
  }
}

export async function toggle() {
  const clip = current;
  if (!clip) return;
  if (clip.pending) {
    unload(clip);
    draw(clip);
    return;
  }
  const { audio } = clip;
  if (!audio.paused) {
    audio.pause();
    return;
  }
  const controller = new AbortController();
  clip.pending = controller;
  draw(clip);
  try {
    await connectOutput(audio);
    if (controller.signal.aborted) return;
    if (!clip.key) {
      const { id, stamp, scope, source } = clip.item;
      const save = settings.save_preview && !scope.library;
      const key = await api('preview', { id, stamp, scope, source, save }, controller.signal);
      if (controller.signal.aborted) {
        api('release', { key }).catch(() => {});
        return;
      }
      clip.key = key;
      if (save) watchSave(key, clip.item.title);
      audio.src = '/preview/' + key;
    }
    if (clip.b != null && (audio.currentTime >= clip.b || audio.currentTime < clip.a)) audio.currentTime = clip.a;
    else if (audio.ended) audio.currentTime = 0;
    audio.playbackRate = speed;
    await audio.play();
  } catch (error) {
    if (controller.signal.aborted || error.name === 'AbortError' || audio.error) return;
    if (clip.key) unload(clip);
    clip.onError(error.name === 'NotAllowedError'
      ? '浏览器需要播放许可，请再次点击试听' : error.message);
  } finally {
    if (clip.pending === controller) {
      clip.pending = null;
      draw(clip);
    }
  }
}

function makePlayer() {
  const panel = document.createElement('div');
  panel.className = 'web-player';
  function icon(name, label, paths) {
    return `<button type="button" data-ui="${name}" data-tip="${label}" aria-label="${label}">
      <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>
    </button>`;
  }
  panel.innerHTML = `
    <div class="player-title"><b data-ui="title"></b><span class="badge" data-ui="type"></span>
      ${icon('locate','定位当前声音','<circle cx="12" cy="12" r="7"/><path d="M12 2v5m0 10v5M2 12h5m10 0h5"/><circle cx="12" cy="12" r="1"/>')}
    </div>
    <div class="big-wave-wrap">
      <div class="ab-region" data-ui="region" hidden></div>
      <div class="big-wave" data-ui="bars"></div><div class="playhead" data-ui="head"></div>
      <input data-ui="seek" type="range" min="0" step="0.01" aria-label="播放位置">
    </div>
    <div class="wave-ticks"><span data-ui="time"></span><span data-ui="end"></span></div>
    <div class="transport">
      ${icon('favorite','收藏当前声音','<path d="M20.8 5.6a5.5 5.5 0 0 0-7.8 0l-1 1-1-1a5.5 5.5 0 0 0-7.8 7.8L12 22l8.8-8.6a5.5 5.5 0 0 0 0-7.8Z"/>')}
      ${icon('previous','上一条','<path d="M5 5v14"/><path d="M19 5 8 12l11 7z" fill="currentColor"/>')}
      ${icon('play','播放','<path class="player-start" d="M6 4 20 12 6 20z" fill="currentColor"/><path class="player-pause" d="M8 5v14M16 5v14" stroke-width="4"/><path class="player-cancel" d="M6 6h12v12H6z" fill="currentColor"/>')}
      ${icon('next','下一条','<path d="M19 5v14"/><path d="M5 5 16 12 5 19z" fill="currentColor"/>')}
      ${icon('mode','播放模式','<path data-ui="modePath"/>')}
    </div>
    <div class="player-controls">
      <div data-ui="speed" role="group" aria-label="播放速度">
        ${[0.5,0.75,1,1.5].map(value => `<button type="button" data-speed="${value}" data-tip="${value} 倍速" aria-pressed="${value === speed}">${value}×</button>`).join('')}
      </div>
      ${icon('mute','静音','<path d="M3 9h4l5-5v16l-5-5H3z"/><path class="sound-on" d="M16 8q4 4 0 8m3-11q6 7 0 14"/><path class="sound-off" d="m16 9 6 6m0-6-6 6"/>')}
      <input data-ui="volume" type="range" class="vol-slider" min="0" max="100" aria-label="音量">
    </div>
    <div class="ab-controls" data-ui="regionControls" hidden>
      <span data-ui="rangeLabel"></span>
      <button type="button" data-ui="pointA" data-tip="以当前播放位置设定区间起点"></button>
      <button type="button" data-ui="pointB" data-tip="以当前位置设定终点并循环试听"></button>
      ${icon('clear','清除区间','<path d="m6 6 12 12M18 6 6 18"/>')}
    </div>`;
  const ui = Object.fromEntries([...panel.querySelectorAll('[data-ui]')].map(el => [el.dataset.ui, el]));
  selectChoice(ui.speed, ui.speed.querySelector('[aria-pressed=true]'));
  const audio = new Audio();
  const clip = { panel, ui, audio };
  audio.defaultPlaybackRate = speed;
  for (const type of ['playing', 'pause', 'seeked', 'ratechange']) {
    audio.addEventListener(type, () => {
      update(clip);
      scheduleRegion(clip);
    });
  }
  audio.addEventListener('ended', () => {
    if (current !== clip || !audio.ended || !clip.key) return;
    update(clip);
    if (clip.b != null) toggle();
    else if (['continuous', 'list', 'random'].includes(mode)) navigation.step(1, true, true, mode);
  });
  for (const type of ['loadedmetadata', 'progress', 'suspend']) {
    audio.addEventListener(type, () => refreshWave(clip));
  }
  audio.addEventListener('error', async () => {
    const key = clip.key;
    if (current !== clip || !key) return;
    const info = await api('waveform', { key }).catch(() => null);
    if (current !== clip || clip.key !== key) return;
    unload(clip);
    draw(clip);
    clip.onError(info?.error || '无法读取试听音频，请重新试听或刷新来源');
  });
  ui.play.onclick = toggle;
  ui.favorite.onclick = () => navigation.toggleFavorite(clip.item);
  ui.previous.onclick = () => skip(-1);
  ui.next.onclick = () => skip(1);
  ui.locate.onclick = () => navigation.locate();
  ui.seek.oninput = () => {
    const position = ui.seek.valueAsNumber;
    if (clip.b != null && (position < clip.a || position >= clip.b)) clearRegion(clip);
    audio.currentTime = position;
    update(clip);
  };
  function setMode(option) {
    mode = option.id;
    ui.mode.dataset.mode = mode;
    ui.modePath.setAttribute('d', option.path);
    hint(ui.mode, '播放模式 · ' + option.name + '，点击切换');
  }
  setMode(modes.find(option => option.id === mode));
  ui.mode.onclick = () => {
    const index = modes.findIndex(option => option.id === mode);
    setMode(modes[(index + 1) % modes.length]);
    persist({mode});
    clearRegion(clip);
  };
  ui.speed.onclick = event => {
    const rate = event.target.dataset.speed;
    if (!rate) return;
    speed = audio.defaultPlaybackRate = audio.playbackRate = Number(rate);
    persist({speed});
    selectChoice(ui.speed, event.target);
  };
  ui.pointA.onclick = () => {
    if (audio.currentTime >= clip.wave.duration) return clip.onError('请先把播放位置移到起点');
    clip.a = audio.currentTime;
    clip.b = null;
    showRegion(clip);
  };
  ui.pointB.onclick = () => {
    if (audio.currentTime <= clip.a) return clip.onError('请先移动到起点 A 之后再设置终点');
    clip.b = audio.currentTime;
    setMode(modes[0]);
    showRegion(clip);
    audio.currentTime = clip.a;
    if (audio.paused && !clip.pending) toggle();
  };
  ui.clear.onclick = () => clearRegion(clip);
  function setVolume(save = true) {
    audio.muted = muted;
    audio.volume = volume;
    ui.volume.value = muted ? 0 : volume * 100;
    ui.mute.setAttribute('aria-pressed', String(muted || !volume));
    hint(ui.mute, muted || !volume ? '恢复音量' : '静音');
    ui.volume.dataset.tip = '音量 ' + ui.volume.value + '%';
    if (save) persist({volume,muted});
  }
  ui.volume.oninput = () => {
    volume = ui.volume.valueAsNumber / 100;
    muted = false;
    setVolume(false);
  };
  ui.volume.onchange = () => persist({volume,muted});
  ui.mute.onclick = () => {
    muted = volume > 0 && !muted;
    if (!volume) volume = defaultVolume;
    setVolume();
  };
  setVolume(false);
  updateRegionPreference(clip);
  return clip;
}

export function mountPlayer(element, item, onState, onError) {
  // 切条只释放旧流，控件、键盘焦点和音频输出设备保持原位。
  if (!current) current = makePlayer();
  else if (item.key !== current.item.key) unload(current);
  const { ui, panel } = current;
  Object.assign(current, { item, onState, onError });
  ui.title.textContent = ui.title.dataset.tip = item.title;
  ui.type.textContent = item.type === 'other' ? '媒体' : item.type;
  ui.type.className = 'badge b-' + item.type;
  if (panel.parentElement !== element) element.replaceChildren(panel);
  refreshFavorite();
  draw(current);
}
