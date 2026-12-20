import type { CopyOptions } from './task-types';
import { t, useLanguage } from '../shared/i18n';

export function copyWarnings(options: CopyOptions) {
  const effects: string[] = [];
  if (options.include_version)
    effects.push(
      t(
        '每个游戏版本分开保存。音频未变化时，也可能再占用一份空间。',
        'Each game version gets a separate folder. Unchanged audio may take up extra space.',
      ),
    );
  if (options.group_event)
    effects.push(
      t(
        '一条声音关联多个事件时，各事件目录会分别保存。',
        'Tracks linked to multiple events are saved in each event folder.',
      ),
    );
  else if (options.separate)
    effects.push(
      t('相同原件按来源分别保存，会产生多份文件。', 'Each source gets its own copy, even for identical audio.'),
    );
  return effects;
}

export function CopyWarning({ options }: { options: CopyOptions }) {
  useLanguage();
  return copyWarnings(options).map((text) => (
    <div className="copy-hint" key={text}>
      {text}
    </div>
  ));
}
