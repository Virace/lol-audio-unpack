// 原生控件的伪元素也使用这些轮廓，避免下拉框和自绘按钮出现两套箭头。
export const controlPaths = {
  chevronDown: 'M5.5 9l6.5 6.5L18.5 9',
  close: 'M5 5l14 14M19 5 5 19',
  check: 'M3 12l6 6L21 6',
  minus: 'M4 12h16',
};

const box = 'M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2Z';
const repeat = 'M3 13V9q0-3 3-3h14m-3.5-3.5L20 6l-3.5 3.5M21 11v4q0 3-3 3H4m3.5-3.5L4 18l3.5 3.5';
const speaker = 'M3 9h4l5-5v16l-5-5H3Z';
export const iconPaths = {
  ...controlPaths,
  language: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M2 12h20M12 2C6 7 6 17 12 22C18 17 18 7 12 2Z',
  // 播放键保留实心轮廓，缩至列表行高时仍能分辨暂停和停止。
  play: 'M6.5 4v16l13-8Z',
  pause: 'M6 5h3v14H6zM15 5h3v14h-3z',
  stop: 'M5.5 5.5h13v13h-13Z',
  previous: 'M5 5v14M19 5 8.5 12 19 19Z',
  next: 'M19 5v14M5 5l10.5 7L5 19Z',
  once: 'M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 1 1 19 0M10 10l2.5-2v8',
  continuous: 'M3 5h18M3 12h8M3 19h8M15 10l6 5-6 5Z',
  list: repeat,
  loop: repeat + 'M10.5 11l2-2v6',
  random: 'M3 6h2c6 0 8 12 13 12h3m-3-3 3 3-3 3M3 18h2q2 0 5-4m4-4q2-4 4-4h3m-3-3 3 3-3 3',
  volume: speaker + 'M16 9q3 3 0 6m3-9q5 6 0 12',
  mute: speaker + 'M16 9l6 6m0-6-6 6',
  locate: 'M19 12a7 7 0 1 1-14 0 7 7 0 1 1 14 0M12 2v5m0 10v5M2 12h5m10 0h5M12 12h.01',
  heart: 'M12 21 4.3 13.5C-1.7 7.4 6.5.1 12 6.4 17.5.1 25.7 7.4 19.7 13.5Z',
  chevronRight: 'M9 5l7 7-7 7',
  back: 'M20 12H4m7-7-7 7 7 7',
  forward: 'M4 12h16m-7-7 7 7-7 7',
  branch: 'M5 4v8q0 3 3 3h12m-5-5 5 5-5 5',
  add: 'M6.7 12h10.6M12 6.7v10.6',
  undo: 'M9 4 3 10l6 6M3 10h11a6 6 0 0 1 6 6v3',
  refresh: 'M21 4v6h-6M3 20v-6h6M4 9a8.5 8.5 0 0 1 15-2l2 3M20 15a8.5 8.5 0 0 1-15 2l-2-3',
  pin: 'M8 3h8M9 3l-1 7-3 3v2h14v-2l-3-3-1-7M12 15v6',
  unpin: 'M3 3l18 18M8 10l-3 3v2h10m-3 0v6M10 3h6m-1 0 1 7 3 3',
  tree: 'M4 4v13q0 2 2 2h3M4 10h5m3-6h9m-9 6h9m-9 9h9',
  columns: box + 'M8.5 3v18M15.5 3v18',
  rows: box + 'M3 9h18M3 15h18',
  dense: box + 'M3 7.5h18M3 12h18M3 16.5h18',
  settings: 'M3 7h4m6 0h8M3 17h8m6 0h4M13 7a3 3 0 1 1-6 0 3 3 0 1 1 6 0M17 17a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  square: box,
  checked: box + 'M7.5 12l3 3 6-6',
  copy: 'M8 8h13v13H8zM16 5V3H3v13h2',
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v4q0 2 2 2h12q2 0 2-2v-4',
  music: 'M9 17V6l11-3v11M9 17a3 3 0 1 1-6 0 3 3 0 1 1 6 0M20 14a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  bolt: 'M14 2 4 13h7l-1 9 10-12h-7Z',
  library: 'M3 4v16M8 4v16m4-16v16M16 5l5 14',
  folder: 'M2 5h7l3 3h10v12H2ZM2 11h20',
  waveform: 'M3 10v4m4.5-8v12M12 3v18m4.5-14v10M21 10v4',
  layers: 'M12 3 22 8 12 13 2 8ZM2 12l10 5 10-5M2 16l10 5 10-5',
  map: 'M3 5l6-2 6 2 6-2v16l-6 2-6-2-6 2ZM9 3v16m6-14v16',
  champion: 'M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM4 21v-2c0-7 16-7 16 0v2Z',
  item: 'M3 8l4-5h10l4 5-9 13ZM3 8h18M12 3 8 8l4 13 4-13Z',
};

export type IconName = keyof typeof iconPaths;
type Props = { name: IconName; size?: number; filled?: boolean };
const solid = new Set<IconName>(['play', 'pause', 'stop', 'previous', 'next']);

// 小图标按实际笔画校准。分组加号比半粗体数字略矮，缩短横竖笔画后补足线宽。
export function iconStroke(name: IconName, size: number) {
  if (name === 'add') return 2.9;
  if (name === 'chevronDown' || (name === 'check' && size === 12)) return 2.5;
  return size <= 14 ? 2.2 : 2;
}

// 交互名称由按钮或旁边的文字提供，图标本身不参与朗读和点击定位。
export function Icon({ name, size = name === 'chevronDown' ? 12 : 16, filled = solid.has(name) }: Props) {
  return (
    <svg
      className="ui-icon"
      data-icon={name}
      aria-hidden="true"
      focusable="false"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill={filled ? 'currentColor' : 'none'}
      stroke="currentColor"
      strokeWidth={iconStroke(name, size)}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={iconPaths[name]} />
    </svg>
  );
}
