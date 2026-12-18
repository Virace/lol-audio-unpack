import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { api } from '../shared/http';
import { clearProblem, closeDialog, DialogFooter, PathField, problem, showDialog } from '../shared/dialog';
import { useTaskBlocked } from '../tasks/ExportButton';
import { versionLabel } from './preferences';
import type { Task } from '../tasks/task-types';
export { migrationView } from './Migration';

type Client = { path: string; edition: string; version: string; locales: string[] };
export type Boot = {
  clients: Client[];
  client: Client | null;
  gamePath: string | null;
  explicitGame: boolean;
  locale: string | null;
  onboarding: boolean;
  configured: boolean;
  paths: { root: string; library: string; output: string };
  default: string;
  custom: string;
  outputError: string;
  stored: boolean;
  task: Task | null;
};
type Apply = (path: string, locale: string, root?: string) => Promise<void>;

const languages: Record<string, string> = {
  zh_CN: '简体中文',
  zh_TW: '繁体中文',
  en_US: '英语',
  ja_JP: '日语',
  ko_KR: '韩语',
};
const lang = (code: string) => (languages[code] ? languages[code] + ' · ' + code : code);
const clean = (path: string) => path.trim().replace(/^"|"$/g, '');
const trimPath = (path: string) => path.replace(/[\\/]+$/, '');
const same = (a: string, b: string) => trimPath(a).toLowerCase() === trimPath(b).toLowerCase();

// 用户选过的位置可能直接指向媒体库。只有实际换目录才按默认布局推导子目录。
export function outputState(boot: Boot, input: string) {
  const value = clean(input);
  const invalid = !value && /^c:/i.test(boot.default);
  const changed = !same(value || boot.default, boot.paths.root);
  const root = trimPath(value || boot.default);
  const moving = changed && boot.stored && !invalid;
  const library = invalid ? '待选择' : changed ? root + '\\library' : boot.paths.library;
  const output = invalid ? '待选择' : changed ? root + '\\exports' : boot.paths.output;
  const note = invalid
    ? '程序在 C 盘，请手动选择存储位置。'
    : boot.outputError && same(value, boot.custom)
      ? boot.outputError
      : moving
        ? '保存时会自动迁移已保存的原件，期间暂停使用。已导出的文件留在原目录。'
        : boot.onboarding
          ? '收藏和导出会保留原件，游戏更新后仍可使用。'
          : '';
  return { value, invalid, moving, library, output, note };
}

type OutputProps = { boot: Boot; value: string; onChange: (root: string) => void };

export function OutputField({ boot, value, onChange }: OutputProps) {
  const { library, output, note } = outputState(boot, value);
  const blocked = useTaskBlocked();
  return (
    <div className="storage-paths">
      <PathField
        label="存储位置"
        id="output"
        value={value}
        hint={boot.default}
        disabled={blocked}
        onChange={onChange}
      />
      <small id="output-note">{note}</small>
      <dl>
        <dt>本地媒体库</dt>
        <dd id="library-path">{library}</dd>
        <dt>默认导出目录</dt>
        <dd id="exports-path">{output}</dd>
      </dl>
    </div>
  );
}

type Selection = { active: Client | null; locale: string };

function select(active: Client | null, code?: string | null): Selection {
  const locale =
    code && active?.locales.includes(code) ? code : active?.locales.length === 1 ? active.locales[0] : '';
  return { active, locale };
}

function initialClient(boot: Boot) {
  const usable = boot.clients.filter((c) => c.locales.length);
  const preferred = usable.find((c) => c.path === boot.client?.path);
  return preferred ? select(preferred, boot.locale) : select(usable.length === 1 ? usable[0] : null);
}

type Inspection = 'idle' | 'checking' | 'failed';

function clientNote({ active, locale }: Selection, usable: boolean, status: Inspection) {
  if (status === 'checking') return '正在检查客户端…';
  if (status === 'failed') return '';
  if (!active) return usable ? '请选择一个客户端。' : '未检测到可用客户端，请选择游戏目录。';
  if (!active.locales.length) return '请选择已安装音频语言包的客户端。';
  if (!locale) return '请从已安装的语言中选择一种试听语言。';
  return '';
}

type OptionProps = Selection & { client: Client; index: number; choose: (selection: Selection) => void };

function ClientOption({ client, index, active, locale, choose }: OptionProps) {
  const current = active === client;
  return (
    <div className={'client-option' + (current ? ' current' : '')}>
      <button
        className="client-path"
        data-client={index}
        onClick={() => choose(select(client, current ? locale : ''))}
      >
        <b>
          {client.edition} · {versionLabel(client.version)}
        </b>
        <small className="mono">{client.path}</small>
      </button>
      <div className="line wrap">
        <span className="muted">音频语言</span>
        {client.locales.length ? (
          client.locales.map((code) => {
            const selected = current && code === locale;
            return (
              <button
                type="button"
                key={code}
                className={selected ? 'fchip active' : 'fchip'}
                aria-pressed={selected}
                data-client={index}
                data-locale={code}
                onClick={() => choose(select(client, code))}
              >
                {lang(code)}
              </button>
            );
          })
        ) : (
          <small>未找到音频语言包</small>
        )}
      </div>
    </div>
  );
}

function ClientPicker({ boot, apply }: { boot: Boot; apply: Apply }) {
  const [clients, setClients] = useState(boot.clients);
  const [selection, setSelection] = useState(() => initialClient(boot));
  const [root, setRoot] = useState(boot.custom);
  const [path, setPath] = useState('');
  const [status, setStatus] = useState<Inspection>('idle');
  const [loading, setLoading] = useState(false);
  const usable = clients.some((client) => client.locales.length);
  const [manual, setManual] = useState(!usable);
  const field = useRef<HTMLDivElement>(null);
  const focusPath = useRef(false);
  const blocked = useTaskBlocked();
  const output = outputState(boot, root);
  const { active, locale } = selection;
  const disabled = blocked || !active || !locale || loading || (boot.onboarding && output.invalid);

  useLayoutEffect(() => {
    if (manual && focusPath.current) {
      field.current?.querySelector('input')?.focus();
      focusPath.current = false;
    }
  }, [manual]);

  // 每次输入或选择已有客户端都会撤销旧的检查，迟到的结果不能覆盖当前选择。
  useEffect(() => {
    if (status !== 'checking') return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = window.setTimeout(async () => {
      try {
        const client: Client = await api('inspect-client', { path: clean(path) }, signal);
        if (signal.aborted) return;
        setClients((previous) => {
          const index = previous.findIndex((c) => same(c.path, client.path));
          return index < 0 ? [...previous, client] : previous.map((c, i) => (i === index ? client : c));
        });
        setSelection(select(client));
        setStatus('idle');
      } catch (error) {
        if (signal.aborted) return;
        setStatus('failed');
        problem(error);
      }
    }, 250);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [path, status]);

  function inspect(next: string) {
    clearProblem();
    setPath(next);
    setSelection(select(null));
    setStatus(clean(next) ? 'checking' : 'idle');
  }

  function choose(next: Selection) {
    clearProblem();
    setSelection(next);
    setStatus('idle');
    setManual(false);
  }

  async function submit() {
    if (disabled || !active) return;
    setLoading(true);
    try {
      await apply(active.path, locale, boot.onboarding ? output.value : undefined);
    } catch (error) {
      if (!field.current?.closest('dialog')?.open) return;
      setLoading(false);
      problem(error);
    }
  }

  function expand() {
    if (manual) field.current?.querySelector('input')?.focus();
    else {
      focusPath.current = true;
      setManual(true);
    }
  }

  return (
    <>
      <div className="line space">
        <b>游戏客户端</b>
        <button className="btn btn-ghost btn-sm" id="manual" hidden={!usable && manual} onClick={expand}>
          选择其他目录…
        </button>
      </div>
      <div id="clients">
        {clients.map((client, index) => (
          <ClientOption key={client.path} client={client} index={index} {...selection} choose={choose} />
        ))}
      </div>
      <div id="manual-path" hidden={!manual} ref={field}>
        <PathField
          label="游戏客户端目录"
          id="path"
          value={path}
          onChange={inspect}
          hint="选择或粘贴包含 Game 的客户端目录"
        />
      </div>
      <small id="client-note" role="status">
        {clientNote(selection, usable, status)}
      </small>
      {boot.onboarding && <OutputField boot={boot} value={root} onChange={setRoot} />}
      <DialogFooter>
        <button id="cancel-client" className="btn btn-sec" onClick={closeDialog}>
          取消
        </button>
        <button
          id="load"
          className="btn btn-primary"
          onClick={submit}
          disabled={disabled}
          title={blocked ? '请等待当前任务结束' : ''}
        >
          {boot.onboarding ? (output.moving ? '保存并迁移' : '进入工作台') : '应用切换'}
        </button>
      </DialogFooter>
    </>
  );
}

export function chooseClient(boot: Boot, apply: Apply, message = '') {
  if (typeof boot.onboarding !== 'boolean') {
    showDialog('请重启本机服务', <p>当前页面和服务版本不一致。请重启 lau-web 后刷新页面。</p>);
    return;
  }
  showDialog(
    boot.onboarding ? '连接游戏目录' : '选择客户端与音频语言',
    <ClientPicker boot={boot} apply={apply} />,
  );
  if (message) problem(new Error(message));
}
