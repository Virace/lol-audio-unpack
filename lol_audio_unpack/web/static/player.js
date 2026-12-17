import { api } from './common.js';
import { connectOutput, disconnectOutput } from './devices.js';

// 跨检视栏重绘保留当前音轨。只有用户请求试听时才读取音频。
let current = null;
let volume = Number(localStorage.getItem('audio.volume') ?? 0.7);
if (!(volume >= 0 && volume <= 1)) volume = 0.7;
let muted = localStorage.getItem('audio.muted') === 'true';
let loop = false;

function clock(seconds) {
  const whole = Math.floor(seconds);
  return Math.floor(whole / 60) + ':' + String(whole % 60).padStart(2, '0');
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
  ui.bars.replaceChildren();
  if (wave) {
    for (const peak of wave.peaks) {
      const bar = document.createElement('span');
      bar.style.height = Math.max(3, 93 * peak) + '%';
      ui.bars.append(bar);
    }
  } else {
    ui.bars.textContent = clip.pending ? '正在读取并解码…' : '试听时显示波形';
  }
  ui.mid.textContent = wave ? clock(wave.duration / 2) : '';
  ui.end.textContent = wave ? clock(wave.duration) : '–:––';
  ui.seek.disabled = !wave;
  ui.head.hidden = !wave;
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
  ui.play.textContent = loading ? '取消' : playing ? 'Ⅱ 暂停' : '▶ 试听';
  ui.time.textContent = position;
  ui.head.style.left = progress * 100 + '%';
  ui.seek.value = progress * 1000;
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
}

function unload(clip) {
  clip.pending?.abort();
  clip.pending = null;
  clip.audio.pause();
  clip.audio.removeAttribute('src');
  clip.audio.load();
  if (clip.key) api('release', { key: clip.key }).catch(() => {});
  clip.key = clip.wave = null;
}

export function stop() {
  const clip = current;
  if (!clip) return;
  current = null;
  clearInterval(clip.timer);
  disconnectOutput(clip.audio);
  unload(clip);
  clip.panel.remove();
  clip.onState({ key: clip.item.key, playing: false, loading: false, progress: 0,
    duration: 0, channels: 0, rate: 0 });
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
      const key = await api('preview', { id, stamp, scope, source }, controller.signal);
      if (controller.signal.aborted) return;
      clip.key = key;
      audio.src = '/preview/' + key;
    }
    if (audio.ended) audio.currentTime = 0;
    await audio.play();
  } catch (error) {
    if (controller.signal.aborted || error.name === 'AbortError' || audio.error) return;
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
  panel.className = 'wave-stage web-player';
  panel.innerHTML = `
    <div class="player-title"><b data-ui="title"></b><span class="badge" data-ui="type"></span></div>
    <div class="wave-ticks"><span>0:00</span><span data-ui="mid"></span><span data-ui="end"></span></div>
    <div class="big-wave-wrap">
      <div class="big-wave" data-ui="bars"></div><div class="playhead" data-ui="head"></div>
      <input data-ui="seek" type="range" min="0" max="1000" aria-label="播放位置">
    </div>
    <div class="player-controls">
      <button type="button" class="btn btn-play btn-sm" data-ui="play"></button>
      <button type="button" class="btn btn-sec btn-sm" data-ui="loop" title="单条循环">↻ 循环</button>
      <button type="button" class="btn btn-ghost btn-xs" data-ui="mute" aria-label="静音">
        <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M3 9h4l5-5v16l-5-5H3z"/>
          <path class="sound-on" d="M16 8q4 4 0 8m3-11q6 7 0 14"/>
          <path class="sound-off" d="m16 9 6 6m0-6-6 6"/>
        </svg>
      </button>
      <input data-ui="volume" type="range" class="vol-slider" min="0" max="100" aria-label="音量">
      <span data-ui="time" class="mono"></span>
    </div>`;
  const ui = Object.fromEntries([...panel.querySelectorAll('[data-ui]')].map(el => [el.dataset.ui, el]));
  const audio = new Audio();
  const clip = { panel, ui, audio };
  function setLoop() {
    audio.loop = loop;
    ui.loop.setAttribute('aria-pressed', String(loop));
  }
  for (const type of ['playing', 'pause', 'ended', 'seeked']) {
    audio.addEventListener(type, () => update(clip));
  }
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
  ui.seek.oninput = () => {
    audio.currentTime = clip.wave.duration * ui.seek.valueAsNumber / 1000;
    update(clip);
  };
  ui.loop.onclick = () => {
    loop = !loop;
    setLoop();
  };
  function setVolume(persist = true) {
    audio.muted = muted;
    audio.volume = volume;
    ui.volume.value = muted ? 0 : volume * 100;
    ui.mute.setAttribute('aria-pressed', String(muted || !volume));
    ui.mute.title = muted || !volume ? '恢复音量' : '静音';
    if (persist) {
      localStorage.setItem('audio.volume', String(volume));
      localStorage.setItem('audio.muted', String(muted));
    }
  }
  ui.volume.oninput = () => {
    volume = ui.volume.valueAsNumber / 100;
    muted = false;
    setVolume();
  };
  ui.mute.onclick = () => {
    muted = volume > 0 && !muted;
    if (!volume) volume = 0.7;
    setVolume();
  };
  setVolume(false);
  setLoop();
  return clip;
}

export function mountPlayer(element, item, onState, onError) {
  if (item.key !== current?.item.key) {
    stop();
    current = makePlayer();
  }
  const { ui, panel } = current;
  Object.assign(current, { item, onState, onError });
  ui.title.textContent = ui.title.title = item.title;
  ui.type.textContent = item.type === 'other' ? '媒体' : item.type;
  ui.type.className = 'badge b-' + item.type;
  if (panel.parentElement !== element) element.replaceChildren(panel);
  draw(current);
}
