// 按相对亮度确定浅底上的强调色。深色主题沿用取样色相，在样式中统一明度和彩度。
function accent(hue: number) {
  const channels = [0, 120, 240].map((primary) => {
    const distance = Math.abs(hue - primary);
    const intensity = Math.max(0, Math.min(1, 2 - Math.min(distance, 360 - distance) / 60));
    return 0.22 + 0.78 * intensity;
  });
  const linear = (v: number) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
  let low = 0,
    high = 0.92;
  for (let i = 0; i < 9; i++) {
    const scale = (low + high) / 2;
    const [r, g, b] = channels.map((c) => linear(c * scale));
    const luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b;
    if (1.05 / (luminance + 0.05) >= 6) low = scale;
    else high = scale;
  }
  return 'rgb(' + channels.map((c) => Math.round(c * low * 255)).join(' ') + ')';
}

export function artworkColor(image: HTMLImageElement) {
  const size = 40;
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  let pixels: Uint8ClampedArray;
  try {
    ctx.drawImage(image, 0, 0, size, size);
    pixels = ctx.getImageData(0, 0, size, size).data;
  } catch {
    // 浏览器禁止读取画布像素时仍保留封面和默认配色。
    return null;
  }

  // 按 10 度分组，让主体的鲜明颜色比暗边、灰雾和大面积低饱和背景更有分量。
  const scores = new Float64Array(36);
  for (let i = 0; i < pixels.length; i += 4) {
    const r = pixels[i],
      g = pixels[i + 1],
      b = pixels[i + 2];
    const peak = Math.max(r, g, b);
    const chroma = peak - Math.min(r, g, b);
    if (pixels[i + 3] < 128 || peak < 55 || chroma < 22) continue;
    const x = ((((i / 4) % size) + 0.5) * 2) / size - 1;
    const y = ((Math.floor(i / 4 / size) + 0.5) * 2) / size - 1;
    const weight = chroma * (chroma / peak) ** 2 * (1 - 0.65 * Math.min(1, x * x + y * y));
    const angle = Math.atan2(Math.sqrt(3) * (g - b), 2 * r - g - b);
    const bin = (Math.round((angle * 18) / Math.PI) + 36) % 36;
    // 相邻色共同计分，红色跨过 0 度也不会被拆成两种颜色。
    scores[bin] += weight;
    scores[(bin + 35) % 36] += weight / 2;
    scores[(bin + 1) % 36] += weight / 2;
  }
  const best = Math.max(...scores);
  return best < size * size * 0.1 ? null : accent(scores.indexOf(best) * 10);
}
