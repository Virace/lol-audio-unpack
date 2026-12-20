import { useRef, useState } from 'react';
import { api, errorText } from './http';
import { Icon } from './Icon';
import { Segments } from './Segments';
import { setLanguage, t, useLanguage, useLanguagePreference, type LanguagePreference } from './i18n';

// 与音量等即时设置分开排队，避免连点时旧请求最后写回，或其他标签页保存无关设置时覆盖语言。
let pending = Promise.resolve();
let revision = 0;

// 首屏只读偏好时数据库可能正在写入。完整初始化可以补读，但不能覆盖本页刚做的选择。
export function restoreLanguage(value: unknown) {
  if (!revision && (value === 'auto' || value === 'zh' || value === 'en')) setLanguage(value);
}

export function namingNote() {
  return t(
    '切换语言会改变界面和新导出文件的自动命名。游戏音频语言不变，已有文件不会移动或改名。换语言后再次导出，可能会多保存一份文件。',
    'Changing the interface language also changes the folder and file names generated for new exports. Game audio and existing files stay unchanged. Exporting again in another language may create a second copy.',
  );
}

function saveWarning() {
  return t(
    '本次切换已生效，但偏好未能保存。下次打开仍使用之前的设置。',
    'The language changed for this tab only. Your previous setting will apply next time.',
  );
}

export function LanguagePicker({ id }: { id: string }) {
  const current = useLanguage();
  const preference = useLanguagePreference();
  const panel = useRef<HTMLDivElement>(null);
  const [failure, setFailure] = useState<unknown>(null);
  const title = t('界面语言', 'Interface language');

  function select(value: LanguagePreference) {
    const request = ++revision;
    setLanguage(value);
    setFailure(null);
    pending = pending
      .then(() => api('profile-update', { settings: { ui_language: value } }))
      .then(() => {
        if (request === revision) panel.current?.hidePopover();
      })
      .catch((error) => {
        if (request !== revision) return;
        if (panel.current?.matches(':popover-open')) setFailure(error);
        else
          window.dispatchEvent(
            new CustomEvent('language-save-error', { detail: saveWarning() + ' ' + errorText(error) }),
          );
      });
  }

  return (
    <>
      <button
        type="button"
        id={id}
        className="btn btn-ghost btn-sm language-trigger"
        aria-label={title}
        title={title}
        popoverTarget={id + '-options'}
        onClick={(event) => {
          const popup = panel.current;
          if (!popup) return;
          const bounds = event.currentTarget.getBoundingClientRect();
          popup.style.setProperty('--anchor-right', innerWidth - bounds.right + 'px');
          popup.style.top = Math.max(8, Math.min(bounds.bottom + 6, innerHeight - 240)) + 'px';
        }}
      >
        <Icon name="language" />
        <span>{current === 'zh' ? '简体中文' : 'English'}</span>
        <Icon name="chevronDown" />
      </button>
      <div className="language-options" ref={panel} id={id + '-options'} popover="auto">
        <b>{title}</b>
        <div className="seg" role="group" aria-label={title}>
          <Segments<LanguagePreference>
            options={[
              ['auto', t('跟随浏览器 / Auto', 'Auto (browser)')],
              ['zh', '简体中文'],
              ['en', 'English'],
            ]}
            value={preference}
            onChange={select}
          />
        </div>
        <p>{namingNote()}</p>
        {failure != null && (
          <p role="alert" className="error">
            {saveWarning()} {errorText(failure)}
          </p>
        )}
      </div>
    </>
  );
}
