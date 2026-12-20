import { t } from '../shared/i18n';

// 分段按钮使用短标签。选项的键固定，文案在渲染时按当前界面语言读取。
function formatLabels(short: boolean) {
  return {
    wav: 'WAV',
    get wem() {
      return t('原始文件', 'Original');
    },
    get both() {
      return short ? t('两种格式', 'Both') : t('原件和 WAV', 'Original and WAV');
    },
  };
}

function sampleLabels(short: boolean) {
  return {
    get pcm16() {
      return t('PCM 16 位', '16-bit PCM');
    },
    get pcm24() {
      return t('PCM 24 位', '24-bit PCM');
    },
    get pcm32() {
      return t('PCM 32 位', '32-bit PCM');
    },
    get float() {
      return t(short ? '浮点 32 位' : '32 位浮点', '32-bit float');
    },
    get auto() {
      return short ? t('自动', 'Auto') : t('自动 · 解码器输出', 'Auto · Decoder output');
    },
  };
}

export const formats = formatLabels(false);
export const samples = sampleLabels(false);
export const batchFormats = formatLabels(true);
export const batchSamples = sampleLabels(true);
export type ExportFormat = keyof typeof formats;
export type SampleFormat = keyof typeof samples;
