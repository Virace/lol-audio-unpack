export const formats = { wav: 'WAV', wem: '原始文件', both: '原件和 WAV' };
export const samples = {
  pcm16: 'PCM 16 位',
  pcm24: 'PCM 24 位',
  pcm32: 'PCM 32 位',
  float: '32 位浮点',
  auto: '自动 · 解码器输出',
};
export type ExportFormat = keyof typeof formats;
export type SampleFormat = keyof typeof samples;

// 批量面板的分段按钮和下拉框沿用短标签，选项值与单条导出一致。
export const batchFormats = { ...formats, both: '两种格式' };
export const batchSamples = { ...samples, float: '浮点 32 位', auto: '自动' };
