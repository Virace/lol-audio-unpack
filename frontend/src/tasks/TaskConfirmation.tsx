import { useLayoutEffect, useState, type ReactNode } from 'react';
import { LanguagePicker } from '../shared/LanguagePicker';
import { PathField } from '../shared/dialog';
import { cleanPath } from '../shared/paths';
import { createRoot } from 'react-dom/client';
import { formatNumber, t, useLanguage } from '../shared/i18n';
import { namingLabel, sourceSummary } from './task-history';
import { taskLabel } from './task-view';
import type { Task, TaskRecord } from './task-types';
import { CopyWarning } from './TaskWarnings';

type Confirmation = () => { title: string; body: ReactNode; accept: string; back?: string };

function ActionForm({ dialog, describe }: { dialog: HTMLDialogElement; describe: Confirmation }) {
  useLanguage();
  const { title, body, accept, back } = describe();
  useLayoutEffect(() => {
    dialog.setAttribute('aria-label', title);
  }, [dialog, title]);
  useLayoutEffect(() => {
    dialog.showModal();
  }, [dialog]);
  return (
    <form method="dialog">
      <header className="modal-hd">
        <b>{title}</b>
        <LanguagePicker id="confirmation-language" />
      </header>
      <div className="modal-body">{body}</div>
      <footer className="modal-ft">
        <button className="btn btn-sec" value="back" autoFocus formNoValidate>
          {back || t('返回', 'Back')}
        </button>
        <button className="btn btn-primary" value="yes">
          {accept}
        </button>
      </footer>
    </form>
  );
}

// 独立模态框保留原窗口和任务详情。语言变化只重绘文案，不重建表单或重置另存目录。
export function confirmAction(describe: Confirmation) {
  const dialog = document.createElement('dialog');
  dialog.className = 'batch-results confirm-action';
  document.body.append(dialog);
  const root = createRoot(dialog);
  return new Promise<boolean>((resolve) => {
    dialog.addEventListener(
      'close',
      () => {
        root.unmount();
        dialog.remove();
        resolve(dialog.returnValue === 'yes');
      },
      { once: true },
    );
    root.render(<ActionForm dialog={dialog} describe={describe} />);
  });
}

export function confirmCancel(task: Task) {
  return confirmAction(() => ({
    title: t('确认取消任务？', 'Cancel this task?'),
    body: (
      <>
        <b>{taskLabel(task)}</b>
        <p>
          {task.action === 'audit'
            ? t('将停止后续检查。', 'No further checks will run.')
            : t(
                '将停止后续处理。已保存的原件和导出文件会保留。',
                'Processing will stop. Originals and exported files already saved will be kept.',
              )}
        </p>
      </>
    ),
    accept: t('确认取消', 'Cancel task'),
    back: t('继续处理', 'Keep running'),
  }));
}

function RepeatPath({ change }: { change: (path: string) => void }) {
  const [path, setPath] = useState('');
  return (
    <PathField
      id="repeat-output"
      label={t('本次另存到', 'Save this export to')}
      value={path}
      required
      hint={t('输入或粘贴完整的本机目录', 'Enter or paste the full local path')}
      onChange={(value) => {
        setPath(value);
        change(cleanPath(value));
      }}
    />
  );
}

export async function confirmRepeat(record: TaskRecord, output: string) {
  let destination = record.save_as ? '' : output;
  const confirmed = await confirmAction(() => {
    const count = formatNumber(record.count);
    const omitted = formatNumber(record.omitted || 0);
    return {
      title: t('重新执行导出？', 'Repeat this export?'),
      accept: t('开始导出', 'Start export'),
      body: (
        <>
          <b>{taskLabel(record)}</b>
          <p>{sourceSummary(record)}</p>
          <p>
            {t(
              `按记录的 ${count} 个声音位置重新导出。缺少的原件将单独报告。`,
              `Export ${count} recorded ${record.count === 1 ? 'track' : 'tracks'} again. Missing originals will be reported separately.`,
            )}
          </p>
          <p>{namingLabel(record)}</p>
          <CopyWarning options={record} />
          {record.hardlink && (
            <p>
              {t(
                '原件使用硬链接，原地编辑会改动媒体库原件。',
                'Editing a hard-linked file in place also changes the library original.',
              )}
            </p>
          )}
          {!!record.omitted && (
            <p>
              {t(
                `原任务另有 ${omitted} 个来源未能取得，本次只处理已记录的部分。`,
                `The original task could not read ${omitted} ${record.omitted === 1 ? 'source' : 'sources'}. Only the recorded tracks will be exported.`,
              )}
            </p>
          )}
          {record.save_as ? (
            <RepeatPath change={(value) => (destination = value)} />
          ) : (
            <div>
              {t('导出到', 'Export to')}
              <div className="mono">{output}</div>
            </div>
          )}
        </>
      ),
    };
  });
  return confirmed ? destination : '';
}
