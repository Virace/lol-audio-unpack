import { useEffect, useState } from 'react';
import { api, errorText } from '../shared/http';
import { clearProblem, closeDialog, CopyNumber, problem, showDialog, toast } from '../shared/dialog';
import { stop } from '../player/player';

type Progress = {
  status: 'running' | 'paused' | 'failed' | 'done';
  message?: string;
  done?: number;
  total?: number;
  error?: string;
  request_id?: string;
};

function Migration({ chooseOutput }: { chooseOutput: () => void }) {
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

  const count = state?.total ? `${state.done} / ${state.total} 个文件` : `已检查 ${state?.done} 个文件`;
  return (
    <>
      <p id="move-message">{stopped ? '迁移已暂停' : (state?.message ?? '正在检查文件…')}</p>
      <progress
        id="move-progress"
        hidden={stopped}
        max={state?.total || undefined}
        value={state?.total ? state.done : undefined}
      />
      <div id="move-count" className="muted">
        {stopped ? state.error || '上次迁移未完成，继续时会核对已移动的文件。' : state && count}
        {state?.request_id && (
          <>
            {' '}
            · 编号 {state.request_id}
            <CopyNumber number={state.request_id} />
          </>
        )}
      </div>
      {stopped && (
        <button className="btn btn-primary" onClick={retry} disabled={resuming}>
          {state.status === 'paused' ? '继续迁移' : '重新选择目录'}
        </button>
      )}
      <p>完成后自动返回工作台。已经导出的文件仍在原处。</p>
    </>
  );
}

export function migrationView(chooseOutput: () => void) {
  stop();
  showDialog('迁移已保存的声音', <Migration chooseOutput={chooseOutput} />, undefined, true);
}
