import type { CopyOptions } from './task-types';

export function copyWarnings(options: CopyOptions) {
  const effects: string[] = [];
  if (options.include_version) effects.push('每个游戏版本分开保存。音频未变化时，也可能再占用一份空间。');
  if (options.group_event) effects.push('一条声音关联多个事件时，各事件目录会分别保存。');
  else if (options.separate) effects.push('相同原件按来源分别保存，会产生多份文件。');
  return effects;
}

export function CopyWarning({ options }: { options: CopyOptions }) {
  return copyWarnings(options).map((text) => (
    <div className="copy-hint" key={text}>
      {text}
    </div>
  ));
}
