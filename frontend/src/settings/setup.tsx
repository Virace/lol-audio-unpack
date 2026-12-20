import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { api, errorText, errorWithId, type ErrorRecord } from '../shared/http';
import { t, useLanguage } from '../shared/i18n';
import { sourceLabel } from '../shared/track-labels';
import { cleanPath, directories } from '../shared/paths';
import { clearProblem, closeDialog, DialogFooter, PathField, problem, showDialog } from '../shared/dialog';
import { useTaskBlocked } from '../tasks/ExportButton';
import { versionLabel } from './preferences';
import type { Task } from '../tasks/task-types';
export { migrationView } from './Migration';

type Client = { path: string; edition: string; version: string; locales: string[]; locale?: string };
export type Boot = {
  directories: typeof directories;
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
  output_error?: ErrorRecord | null;
  stored: boolean;
  task: Task | null;
};
type Apply = (path: string, locale: string, root?: string) => Promise<void>;

const languages: Record<string, [string, string]> = {
  zh_CN: ['简体中文', 'Simplified Chinese'],
  zh_TW: ['繁体中文', 'Traditional Chinese'],
  en_US: ['英语', 'English'],
  ja_JP: ['日语', 'Japanese'],
  ko_KR: ['韩语', 'Korean'],
};
const lang = (code: string) => (Object.hasOwn(languages, code) ? t(...languages[code]) + ' · ' + code : code);
type Preview = { value: string; paths?: Boot['paths']; moving?: boolean; error?: unknown };

// 仅在输入改变后查询。旧请求返回时不能用旧库路径或迁移提示确认新选择。
export function useOutput(boot: Boot, input: string) {
  const value = cleanPath(input);
  const [checked, setChecked] = useState<Preview>();
  const original = value === boot.custom && !boot.outputError;
  useEffect(() => {
    if (original) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = window.setTimeout(async () => {
      try {
        const result = await api('storage-preview', { root: value }, signal);
        if (!signal.aborted) setChecked({ value, ...result });
      } catch (error) {
        if (!signal.aborted) setChecked({ value, error });
      }
    }, 250);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [original, value]);

  const preview: Preview | undefined = original
    ? { value, paths: boot.paths }
    : checked?.value === value
      ? checked
      : undefined;
  const moving = !!preview?.moving;
  const note = !preview
    ? t('正在检查存储位置…', 'Checking storage…')
    : (preview.error ? errorText(preview.error) : '') ||
      (value === boot.custom && (boot.output_error ? errorWithId(boot.output_error) : boot.outputError)) ||
      (moving
        ? t(
            '保存时会自动迁移已保存的原件，期间暂停使用。已导出的文件留在原目录。',
            'Saving will move the originals. The workbench will pause during the move. Existing exports stay in place.',
          )
        : boot.onboarding
          ? t(
              '收藏和导出会保留原件，游戏更新后仍可使用。',
              'Favorites and exports keep a copy of the original, even after game updates.',
            )
          : '');
  return { value, invalid: !preview?.paths, moving, paths: preview?.paths, note };
}

type OutputProps = {
  boot: Boot;
  value: string;
  onChange: (root: string) => void;
  output: ReturnType<typeof useOutput>;
};

export function OutputField({ boot, value, onChange, output }: OutputProps) {
  const blocked = useTaskBlocked();
  return (
    <div className="storage-paths">
      <PathField
        label={t('存储位置', 'Storage location')}
        id="output"
        value={value}
        hint={boot.default}
        disabled={blocked}
        onChange={onChange}
      />
      <small id="output-note">{output.note}</small>
      <dl>
        <dt>{t('本地媒体库', 'Local library')}</dt>
        <dd id="library-path">{output.paths?.library || t('待选择', 'Choose a folder')}</dd>
        <dt>{t('默认导出目录', 'Default export folder')}</dt>
        <dd id="exports-path">{output.paths?.output || t('待选择', 'Choose a folder')}</dd>
      </dl>
    </div>
  );
}

type Selection = { active: Client | null; locale: string };

function select(active: Client | null, code?: string | null): Selection {
  code ??= active?.locale;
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
  if (status === 'checking') return t('正在检查客户端…', 'Checking the client…');
  if (status === 'failed') return '';
  if (!active)
    return usable
      ? t('请选择一个客户端。', 'Choose a client.')
      : t(
          '请输入游戏目录，确认后会记住此客户端。',
          'Enter your game folder. This client will be saved when you confirm.',
        );
  if (!active.locales.length)
    return t('请选择已安装音频语言包的客户端。', 'Choose a client with an audio pack installed.');
  if (!locale)
    return t('请从已安装的语言中选择一种试听语言。', 'Choose one of the installed game audio languages.');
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
        onClick={() => choose(select(client, current ? locale : undefined))}
      >
        <b>
          {sourceLabel(client.edition)} · {versionLabel(sourceLabel(client.version))}
        </b>
        <small className="mono">{client.path}</small>
      </button>
      <div className="line wrap">
        <span className="muted">{t('音频语言', 'Audio language')}</span>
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
          <small>{t('未找到音频语言包', 'No audio packs found')}</small>
        )}
      </div>
    </div>
  );
}

function ClientPicker({ boot, apply }: { boot: Boot; apply: Apply }) {
  useLanguage();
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
  const output = useOutput(boot, root);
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
        const client: Client = await api('inspect-client', { path: cleanPath(path) }, signal);
        if (signal.aborted) return;
        setClients((previous) => {
          const index = previous.findIndex((c) => c.path === client.path);
          return index < 0 ? [...previous, client] : previous.map((c, i) => (i === index ? client : c));
        });
        setPath(client.path);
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
    setStatus(cleanPath(next) ? 'checking' : 'idle');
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
        <b>{t('游戏客户端', 'Game client')}</b>
        <button className="btn btn-ghost btn-sm" id="manual" hidden={!usable && manual} onClick={expand}>
          {directories.desktop
            ? t('选择其他目录…', 'Browse for another folder…')
            : t('输入其他目录…', 'Enter another folder…')}
        </button>
      </div>
      <div id="clients">
        {clients.map((client, index) => (
          <ClientOption key={client.path} client={client} index={index} {...selection} choose={choose} />
        ))}
      </div>
      <div id="manual-path" hidden={!manual} ref={field}>
        <PathField
          label={t('游戏客户端目录', 'Game client folder')}
          id="path"
          kind="client"
          value={path}
          onChange={inspect}
          hint={t('输入客户端根目录或 Game 目录的完整路径', 'Full path to the client or its Game folder')}
        />
      </div>
      <small id="client-note" role="status">
        {clientNote(selection, usable, status)}
      </small>
      {boot.onboarding && <OutputField boot={boot} value={root} onChange={setRoot} output={output} />}
      <DialogFooter>
        <button id="cancel-client" className="btn btn-sec" onClick={closeDialog}>
          {t('取消', 'Cancel')}
        </button>
        <button
          id="load"
          className="btn btn-primary"
          onClick={submit}
          disabled={disabled}
          title={blocked ? t('请等待当前任务结束', 'Wait for the current task to finish') : ''}
        >
          {boot.onboarding
            ? output.moving
              ? t('保存并迁移', 'Save and move')
              : t('进入工作台', 'Open workbench')
            : t('应用切换', 'Switch client')}
        </button>
      </DialogFooter>
    </>
  );
}

export function chooseClient(boot: Boot, apply: Apply, message = '') {
  if (typeof boot.onboarding !== 'boolean') {
    showDialog(
      () => t('请重启本机服务', 'Restart the local service'),
      <p>
        {t(
          '当前页面和服务版本不一致。请重启 lau-web 后刷新页面。',
          'The page and service versions differ. Restart lau-web and refresh the page.',
        )}
      </p>,
    );
    return;
  }
  showDialog(
    () =>
      boot.onboarding
        ? t('连接游戏目录', 'Connect a game client')
        : t('选择客户端与音频语言', 'Choose client and audio language'),
    <ClientPicker boot={boot} apply={apply} />,
  );
  if (message) problem(new Error(message));
}
