import './source-dial.css';

const ticks = Array.from({length: 31}, (_, i) =>
  `<path transform="rotate(${(i-15)*6})" d="M0 -120v${i%3 ? 4 : 10}"/>`
).join('');

export function playSourceDial(source) {
  document.querySelector('.source-dial')?.remove();
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;

  const library = source === 'library';
  const dial = document.createElement('div');
  dial.className = 'source-dial';
  dial.dataset.source = source;
  dial.setAttribute('aria-hidden', 'true');
  dial.innerHTML = `
    <svg viewBox="-144 -144 288 288" fill="none">
      <circle r="132" fill="var(--bg-main)" stroke="var(--primary)" stroke-width="2"/>
      <circle r="125" fill="var(--surface)" stroke="var(--border-strong)"/>
      <g class="dial-rim" stroke="var(--primary)">
        <circle r="137" stroke-dasharray="64 12 8 12 8 12 87 12" stroke-width="2"/>
        <path d="M0 -143l6 6 -6 6 -6 -6Z M0 143l6 -6 -6 -6 -6 6Z" fill="var(--primary)"/>
      </g>
      <g stroke="var(--primary)" stroke-width="2" opacity=".72">${ticks}</g>
      <path d="M-102 0A102 102 0 0 0 102 0 M-53 -77A94 94 0 0 1 53 -77"
        stroke="var(--border-strong)"/>
      <g fill="var(--active-bg)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <g transform="translate(-74 -54)" class="dial-game">
          <circle r="17"/>
          <path d="M-9 -7H-2L1 -4H9V7H-9Z M-9 -1H9" fill="none"/>
        </g>
        <g transform="translate(74 -54)" class="dial-library">
          <circle r="17"/>
          <path d="M-7 -6V6M-3 -6V6M2 -5L7 6" fill="none"/>
        </g>
      </g>
      <g class="dial-hand">
        <circle r="72" stroke="none" fill="none"/>
        <path d="M0 -71L6 -15 0 21 -6 -15Z" fill="var(--play-accent)"/>
        <path d="M0 -71L6 -15 0 21Z" fill="var(--bg-main)" opacity=".25"/>
      </g>
      <circle r="11" stroke="var(--primary)" stroke-width="2" fill="var(--bg-main)"/>
      <circle r="5" fill="var(--play-accent)"/>
      <text y="56" text-anchor="middle" font-size="24" font-weight="650"
        fill="var(--text)">${library ? '媒体库' : '游戏目录'}</text>
      <path d="M-40 76H-19 M19 76H40 M-10 74v4 m5 -7v10 m5 -14v18 m5 -14v10 m5 -7v4"
        stroke="var(--primary)" stroke-width="2.5" stroke-linecap="round"/>
    </svg>`;
  const dismiss = event => {
    if (event.target === dial) dial.remove();
  };
  dial.addEventListener('animationend', dismiss);
  dial.addEventListener('animationcancel', dismiss);
  document.body.append(dial);
}
