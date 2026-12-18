import { useLayoutEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Button } from 'react-aria-components';
import { motion, useReducedMotion } from 'motion/react';
import { Sun, Diamond, PanelRightOpen, PanelRightClose, Rows3, Rows4, Undo2, RefreshCw } from 'lucide-react';
import { api, portraitUrl } from './common.js';
import { artworkColor } from './palette';
import { settings as local, persist } from './preferences.js';

type Settings = { theme: string; adaptive_color: boolean; dense: boolean; collapsed: boolean };
const toolbar = createRoot(document.getElementById('appearance')!);
const narrow = matchMedia('(max-width: 679px)');
function Tools({ light, settings, save }: { light: boolean; settings: Settings; save: () => void }) {
  const reduce = useReducedMotion();
  // 极窄窗口临时收起试听栏。恢复三栏时继续沿用用户保存的偏好。
  const [compact, setCompact] = useState(narrow.matches);
  const [expanded, expand] = useState(false);
  const collapsed = compact ? !expanded : settings.collapsed;
  useLayoutEffect(() => {
    const change = () => {
      setCompact(narrow.matches);
      expand(false);
    };
    narrow.addEventListener('change', change);
    return () => narrow.removeEventListener('change', change);
  }, []);
  useLayoutEffect(() => {
    document.body.classList.toggle('collapsed', collapsed);
  }, [collapsed]);
  return (
    <>
      <div className="theme-switch" role="group" aria-label="外观">
        {['light', 'dark'].map((value, i) => (
          <Button
            key={value}
            onPress={() => {
              settings.theme = value;
              save();
            }}
            aria-pressed={light === (i === 0)}
          >
            {light === (i === 0) && (
              <motion.span
                className="theme-choice"
                layoutId="theme"
                transition={{ duration: reduce ? 0 : 0.18 }}
              />
            )}
            {i ? <Diamond size={14} /> : <Sun size={15} />}
            {i ? '海克斯' : '清爽'}
          </Button>
        ))}
      </div>
      <button
        className="toolbar-icon"
        aria-label="紧凑列表"
        aria-pressed={settings.dense}
        data-tip={settings.dense ? '切换标准行高' : '切换紧凑行高'}
        onClick={() => {
          settings.dense = !settings.dense;
          save();
          window.dispatchEvent(new Event('density'));
        }}
      >
        {settings.dense ? <Rows4 size={17} /> : <Rows3 size={17} />}
      </button>
      <button
        className="toolbar-icon"
        aria-label="显示试听栏"
        aria-pressed={!collapsed}
        aria-controls="inspector"
        data-tip={collapsed ? '展开试听栏' : '收起试听栏'}
        onClick={() => {
          if (compact) return expand(!expanded);
          settings.collapsed = !settings.collapsed;
          save();
        }}
      >
        {collapsed ? <PanelRightOpen size={17} /> : <PanelRightClose size={17} />}
      </button>
    </>
  );
}
function applyTheme(theme: string) {
  const light = theme === 'light' || (theme === 'auto' && matchMedia('(prefers-color-scheme:light)').matches);
  document.body.classList.toggle('theme-light', light);
  return light;
}
// 迁移中或配置读取失败时也沿用首页带来的主题。
applyTheme(document.documentElement.dataset.startup ?? local.theme);

export function appearance(settings: Settings, save: () => void) {
  const light = applyTheme(settings.theme);
  const adaptive = light && settings.adaptive_color;
  if (adaptive !== useArtworkColor) {
    useArtworkColor = adaptive;
    updateAccent();
  }
  document.body.classList.toggle('dense', settings.dense);
  toolbar.render(<Tools light={light} settings={settings} save={save} />);
}
createRoot(document.querySelector('[data-action="undo"]')!).render(<Undo2 size={16} />);
createRoot(document.querySelector('[data-action="reload"]')!).render(<RefreshCw size={16} />);

const layout = document.getElementById('find')!;
for (const side of ['left', 'right'] as const) {
  const handle = document.getElementById('resize-' + side)!;
  const min = side === 'left' ? 204 : 278,
    max = side === 'left' ? 315 : 395;
  const apply = (w: number) => layout.style.setProperty('--' + side, Math.max(min, Math.min(max, w)) + 'px');
  window.addEventListener('profile-loaded',()=>{
    const stored = Number(local[side]);
    if (stored) apply(stored);
  });
  handle.onpointerdown = (e) => {
    if (e.button !== 0) return;
    handle.setPointerCapture(e.pointerId);
    layout.classList.add('resizing');
    const width = layout.querySelector('.col-' + side)!.clientWidth;
    handle.onpointermove = (move) => apply(width + (move.clientX - e.clientX) * (side === 'left' ? 1 : -1));
    handle.onlostpointercapture = () => {
      handle.onpointermove = null;
      layout.classList.remove('resizing');
      persist({ [side]: layout.querySelector<HTMLElement>('.col-' + side)!.offsetWidth });
    };
  };
  handle.ondblclick = () => {
    layout.style.removeProperty('--' + side);
    persist({ [side]: null });
  };
}

const cover = document.getElementById('cover')!;
type CoverScope = { champion: string; skin_ids?: number[] } | { map: number };
type Artwork = {
  key: string;
  signal: AbortSignal;
  portrait?: string;
  image: Promise<HTMLImageElement | null>;
};
let currentArt: Artwork | null = null;
let useArtworkColor = false;

async function updateAccent() {
  const art = currentArt;
  let color = null;
  if (art && useArtworkColor) {
    // 原皮头像更突出英雄本身。没有可用头像时才回到原画，其他款式只取自己的原画。
    if (art.portrait) {
      try {
        const url = await portraitUrl(art.portrait);
        if (url && art === currentArt && !art.signal.aborted) {
          const icon = new Image();
          icon.src = url;
          await icon.decode();
          color = artworkColor(icon);
        }
      } catch { /* 头像解码失败时仍可用原画。 */ }
    }
    if (!color) {
      const image = await art.image;
      if (image && art === currentArt && !art.signal.aborted) color = artworkColor(image);
    }
    if (art !== currentArt || art.signal.aborted || !useArtworkColor) return;
  }
  document.body.style.setProperty('--art-color', color);
  document.body.classList.toggle('has-art-color', !!color);
}

// 只缓存压缩图。来源凭据包含资料包身份，版本变化后不复用旧图。
const artwork = new Map<string, Blob>();
async function loadCover(scope: CoverScope, key: string, signal: AbortSignal, stamp?: string) {
  let url = '';
  try {
    const blob = artwork.get(key) ?? await api('cover', scope, signal);
    if (signal.aborted || !blob.size) return null;
    const image = new Image();
    url = URL.createObjectURL(blob);
    image.src = url;
    image.alt = '';
    if ('map' in scope) image.className = 'map-cover';
    await image.decode();
    if (signal.aborted) return null;
    if (stamp && blob.size <= 4 * 1024 * 1024) {
      artwork.delete(key);
      artwork.set(key,blob);
      if (artwork.size>6) artwork.delete(artwork.keys().next().value!);
    }
    return image;
  } catch {
    return null;
  } finally {
    if (url) URL.revokeObjectURL(url);
  }
}

export async function showCover(scope: CoverScope | null, signal?: AbortSignal, stamp?: string) {
  const key = JSON.stringify([scope, stamp]);
  if (currentArt?.key === key && currentArt.signal === signal) return;
  const art = scope && signal ? {
    key, signal,
    portrait: 'champion' in scope && scope.skin_ids?.[0] === 0 ? scope.champion : undefined,
    image: loadCover(scope, key, signal, stamp),
  } : null;
  currentArt = art;
  updateAccent();
  const image = art && await art.image;
  if (art !== currentArt || art?.signal.aborted) return;
  cover.hidden = !image;
  if (!image) return cover.replaceChildren();
  // 新图解码完成后覆盖旧图，交叠期间只保留最近两张。
  const previous = cover.lastElementChild;
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) cover.replaceChildren(image);
  else {
    if (cover.firstElementChild !== previous) cover.firstElementChild?.remove();
    cover.append(image);
    const fade = image.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 185, easing: 'ease-out' });
    fade.onfinish = () => previous?.remove();
  }
}
