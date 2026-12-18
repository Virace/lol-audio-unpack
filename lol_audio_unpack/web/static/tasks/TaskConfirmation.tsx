import type { ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { versionLabel } from '../settings/preferences';
import type { Task, TaskRecord } from './task-types';
import { CopyWarning } from './TaskWarnings';

// 独立模态框保留原窗口和任务详情，进度刷新不影响正在确认的操作。
export function confirmAction(title: string, body: ReactNode, accept: string, back = '返回') {
  const dialog = document.createElement('dialog');
  dialog.className = 'batch-results confirm-action';
  dialog.setAttribute('aria-label', title);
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
    root.render(
      <form
        method="dialog"
        ref={(form) => {
          if (form && !dialog.open) dialog.showModal();
        }}
      >
        <header className="modal-hd">
          <b>{title}</b>
        </header>
        <div className="modal-body">{body}</div>
        <footer className="modal-ft">
          <button className="btn btn-sec" value="back" autoFocus>
            {back}
          </button>
          <button className="btn btn-primary" value="yes">
            {accept}
          </button>
        </footer>
      </form>,
    );
  });
}

export function confirmCancel(task: Task) {
  const message = task.action === 'audit' ? '将停止后续检查。' : '将停止后续处理。已保存的原件和导出文件会保留。';
  return confirmAction(
    '确认取消任务？',
    <>
      <b>{task.label}</b>
      <p>{message}</p>
    </>,
    '确认取消',
    '继续处理',
  );
}

export function confirmRepeat(record: TaskRecord, output: string) {
  const body = (
    <>
      <b>{record.label}</b>
      <p>{versionLabel(record.sources ?? '')}</p>
      <p>按记录的 {record.count} 个声音位置重新导出。缺少的原件将单独报告。</p>
      <CopyWarning options={record} />
      {record.hardlink && <p>原件使用硬链接，原地编辑会改动媒体库原件。</p>}
      {!!record.omitted && <p>原任务另有 {record.omitted} 个来源未能取得，本次只处理已记录的部分。</p>}
      <div className="mono">{output}</div>
    </>
  );
  return confirmAction('重新执行导出？', body, '开始导出');
}
