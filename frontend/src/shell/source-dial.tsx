import { t, useLanguage } from '../shared/i18n';
import { useLayoutEffect, useRef } from 'react';
import { createRoot } from 'react-dom/client';
import { iconPaths } from '../shared/Icon';
import './source-dial.css';

type Source = 'library' | 'game';
const dial = createRoot(document.getElementById('source-dial')!);
const ticks = Array.from({ length: 31 }, (_, i) => (
  <path key={i} transform={`rotate(${(i - 15) * 6})`} d={`M0 -120v${i % 3 ? 4 : 10}`} />
));

function SourceDial({ source }: { source: Source }) {
  useLanguage();
  const node = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const element = node.current!;
    // 内层指针先结束。仅外层淡出完成或被取消时移除整个动效。
    const dismiss = (event: AnimationEvent) => {
      if (event.target === element) dial.render(null);
    };
    element.addEventListener('animationend', dismiss);
    element.addEventListener('animationcancel', dismiss);
    return () => {
      element.removeEventListener('animationend', dismiss);
      element.removeEventListener('animationcancel', dismiss);
    };
  }, []);

  return (
    <div ref={node} className="source-dial" data-source={source} aria-hidden="true">
      <svg viewBox="-144 -144 288 288" fill="none">
        <circle r="132" fill="var(--bg-main)" stroke="var(--primary)" strokeWidth="2" />
        <circle r="125" fill="var(--surface)" stroke="var(--border-strong)" />
        <g className="dial-rim" stroke="var(--primary)">
          <circle r="137" strokeDasharray="64 12 8 12 8 12 87 12" strokeWidth="2" />
          <path d="M0 -143l6 6 -6 6 -6 -6Z M0 143l6 -6 -6 -6 -6 6Z" fill="var(--primary)" />
        </g>
        <g stroke="var(--primary)" strokeWidth="2" opacity=".72">
          {ticks}
        </g>
        <path d="M-102 0A102 102 0 0 0 102 0 M-53 -77A94 94 0 0 1 53 -77" stroke="var(--border-strong)" />
        <g fill="var(--active-bg)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <g transform="translate(-74 -54)" className="dial-game">
            <circle r="17" />
            <path d={iconPaths.folder} transform="translate(-12 -12)" fill="none" />
          </g>
          <g transform="translate(74 -54)" className="dial-library">
            <circle r="17" />
            <path d={iconPaths.library} transform="translate(-12 -12)" fill="none" />
          </g>
        </g>
        <g className="dial-hand">
          <circle r="72" stroke="none" fill="none" />
          <path d="M0 -71L6 -15 0 21 -6 -15Z" fill="var(--play-accent)" />
          <path d="M0 -71L6 -15 0 21Z" fill="var(--bg-main)" opacity=".25" />
        </g>
        <circle r="11" stroke="var(--primary)" strokeWidth="2" fill="var(--bg-main)" />
        <circle r="5" fill="var(--play-accent)" />
        <text y="56" textAnchor="middle" fontSize="24" fontWeight="650" fill="var(--text)">
          {source === 'library' ? t('媒体库', 'Library') : t('游戏目录', 'Game')}
        </text>
        <g stroke="var(--primary)" strokeWidth="2.5" strokeLinecap="round">
          <path d="M-40 76H-19 M19 76H40" />
          <path d={iconPaths.waveform} transform="translate(-12 64)" />
        </g>
      </svg>
    </div>
  );
}

let revision = 0;
export function playSourceDial(source: Source) {
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  dial.render(reduced ? null : <SourceDial key={++revision} source={source} />);
}
