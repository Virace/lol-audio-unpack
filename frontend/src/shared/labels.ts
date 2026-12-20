import translations from '../../../lol_audio_unpack/lookup/labels.json' with { type: 'json' };
import { language, type Language } from './i18n';

// 词条也用于 Python 自动命名，改动前需核对历史任务的相对路径。
export const labels: Record<string, Record<Language, string>> = translations;

// 老收藏的分组是中文；音乐和地图按事件标签还原，不把它们当成媒体类型或目录前缀。
const legacy = new Map<string, string>();
for (const [id, value] of Object.entries(labels)) {
  if (id !== 'MUS' && id !== 'map_number') legacy.set(value.zh, id);
}

export function labelId(value: string) {
  return legacy.get(value) ?? value;
}

/** 仅解释软件生成的标签，遇到未知的历史值保留原文。 */
export function label(value: string, lang: Language = language()) {
  const texts = labels[labelId(value)];
  return texts?.[lang] || texts?.zh || texts?.en || value;
}

/** 只有事件名中已知的系列、阵营等才有跨语言对照，英雄名和皮肤名沿用资料包。 */
export function subjectName(value: string, lang: Language = language()) {
  return value.startsWith('subject_') ? label(value, lang) : value;
}
