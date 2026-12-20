import { useEffect, useState } from 'react';
import { api, errorText, localizedError, localizedMessage, requestSuffix } from '../shared/http';
import { t, formatNumber, useLanguage } from '../shared/i18n';
import { clearProblem, closeDialog, CopyNumber, problem, showDialog, toast } from '../shared/dialog';
import { stop } from '../player/player';

type Progress = {
  status: 'running' | 'paused' | 'failed' | 'done';
  message?: string;
  message_code?: string;
  done?: number;
  total?: number;
  error?: string;
  request_id?: string;
};

function Migration({ chooseOutput }: { chooseOutput: () => void }) {
  useLanguage();
  const [state, setState] = useState<Progress>();
  const [resuming, setResuming] = useState(false);
  const stopped = state?.status === 'paused' || state?.status === 'failed';

  // 只在上次请求完成后安排轮询。暂停、失败或退出对话框都停止追踪。
  useEffect(() => {
    if (stopped) return;
    const controller = new AbortController();
    const { signal } = controller;
    let timer: number;
    async function poll() {
      try {
        const progress: Progress = await api('migration', {}, signal);
        if (signal.aborted) return;
        if (progress.status === 'done') return location.reload();
        setState(progress);
        if (progress.status === 'paused' || progress.status === 'failed') return;
      } catch (error) {
        if (signal.aborted) return;
        toast(errorText(error));
      }
      timer = window.setTimeout(poll, 450);
    }
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [stopped]);

  async function retry() {
    if (state?.status === 'failed') {
      closeDialog();
      chooseOutput();
      return;
    }
    setResuming(true);
    clearProblem();
    try {
      await api('setup', {});
      setState(undefined);
    } catch (error) {
      problem(error);
    } finally {
      setResuming(false);
    }
  }

  const amount = formatNumber(state?.done ?? 0);
  const count = state?.total
    ? amount + ' / ' + formatNumber(state.total) + t(' 个文件', ' files')
    : t('已检查 ' + amount + ' 个文件', 'Files checked · ' + amount);
  return (
    <>
      <p id="move-message">
        {stopped
          ? t('迁移已暂停', 'Move paused')
          : localizedMessage(state?.message_code, state?.message ?? t('正在检查文件…', 'Checking files…'))}
      </p>
      <progress
        id="move-progress"
        hidden={stopped}
        max={state?.total || undefined}
        value={state?.total ? state.done : undefined}
      />
      <div id="move-count" className="muted">
        {stopped
          ? localizedError(state) ||
            t(
              '上次迁移未完成，继续时会核对已移动的文件。',
              'The last move did not finish. Resuming will verify files already moved.',
            )
          : state && count}
        {state?.request_id && (
          <>
            {requestSuffix(state.request_id)}
            <CopyNumber number={state.request_id} />
          </>
        )}
      </div>
      {stopped && (
        <button className="btn btn-primary" onClick={retry} disabled={resuming}>
          {state.status === 'paused' ? t('继续迁移', 'Resume move') : t('重新选择目录', 'Choose another folder')}
        </button>
      )}
      <p>
        {t(
          '完成后自动返回工作台。已经导出的文件仍在原处。',
          'The workbench will reopen automatically. Existing exports stay where they are.',
        )}
      </p>
    </>
  );
}

export function migrationView(chooseOutput: () => void) {
  stop();
  showDialog(
    () => t('迁移已保存的声音', 'Move saved audio'),
    <Migration chooseOutput={chooseOutput} />,
    undefined,
    true,
  );
}
