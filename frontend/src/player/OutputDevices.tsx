import { useCallback, useEffect, useRef, useState } from 'react';
import { chooseOutput, defaultOutputOnly } from './devices';
import { settings } from '../settings/preferences';
import { errorText } from '../shared/http';
import { t, useLanguage } from '../shared/i18n';

const media: MediaDevices & { selectAudioOutput?: () => Promise<MediaDeviceInfo> } = navigator.mediaDevices;
const supported =
  typeof media?.enumerateDevices === 'function' && typeof HTMLMediaElement.prototype.setSinkId === 'function';
const canGrant = supported && Boolean(media.selectAudioOutput || media.getUserMedia);

type DeviceNote = 'ready' | 'list' | 'permission' | 'switch' | Error;

function deviceNote(note: DeviceNote) {
  if (note instanceof Error) return errorText(note);
  switch (note) {
    case 'list':
      return t(
        '无法获取设备列表，请检查浏览器的设备权限',
        'Could not list devices. Check your browser permissions.',
      );
    case 'permission':
      return t('未获得设备权限，保留原有输出设置', 'Device access was denied. Your audio output has not changed.');
    case 'switch':
      return t('无法切换输出设备', 'Could not switch audio outputs.');
    case 'ready':
      if (!supported) return defaultOutputOnly();
      return t('切换后立即生效。', 'Changes take effect immediately.');
  }
}

function outputs(devices: MediaDeviceInfo[]) {
  const options = new Map([['', t('系统默认输出', 'System default')]]);
  for (const device of devices) {
    if (device.kind === 'audiooutput' && device.deviceId && device.deviceId !== 'default') {
      options.set(device.deviceId, device.label || t('输出设备 ', 'Audio output ') + options.size);
    }
  }
  if (!options.has(settings.device))
    options.set(
      settings.device,
      t('上次的设备不可用，请重新选择或授权', 'Previous device unavailable. Choose another or grant access.'),
    );
  return Array.from(options);
}

export function OutputDevices() {
  useLanguage();
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [selected, setSelected] = useState(settings.device);
  const [note, setNote] = useState<DeviceNote>('ready');
  const [busy, setBusy] = useState(false);
  const revision = useRef(0);
  const options = outputs(devices);
  const permission =
    canGrant && !media.selectAudioOutput
      ? t(
          '浏览器会请求麦克风权限，仅用于列出输出设备，不录音',
          'The browser will ask for microphone access to list audio outputs. No audio is recorded.',
        )
      : undefined;

  const refresh = useCallback(async (extra?: MediaDeviceInfo) => {
    const version = ++revision.current;
    let devices: MediaDeviceInfo[] = [];
    try {
      if (supported) devices = await media.enumerateDevices();
    } catch {
      if (version === revision.current) setNote('list');
    }
    if (version !== revision.current) return;
    if (extra) devices.push(extra);
    setDevices(devices);
    setSelected(settings.device);
  }, []);

  useEffect(() => {
    const reload = () => void refresh();
    reload();
    if (supported) media.addEventListener('devicechange', reload);
    return () => {
      revision.current++;
      if (supported) media.removeEventListener('devicechange', reload);
    };
  }, [refresh]);

  async function choose(id: string, extra?: MediaDeviceInfo) {
    setBusy(true);
    setNote('ready');
    try {
      await chooseOutput(id);
    } catch (error) {
      setNote(error instanceof Error ? error : 'switch');
    } finally {
      await refresh(extra);
      setBusy(false);
    }
  }

  async function grant() {
    setBusy(true);
    setNote('ready');
    try {
      if (media.selectAudioOutput) {
        const device = await media.selectAudioOutput();
        await choose(device.deviceId === 'default' ? '' : device.deviceId, device);
      } else {
        // 部分浏览器仅在明确允许麦克风后公开设备名，读完名单立即释放所有流。
        const stream = await media.getUserMedia({ audio: true });
        try {
          await refresh();
        } finally {
          for (const track of stream.getTracks()) track.stop();
        }
      }
    } catch (error) {
      if (!(error instanceof Error && error.name === 'AbortError')) {
        setNote('permission');
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="field">
      <label htmlFor="playback-device">{t('试听输出设备', 'Audio output')}</label>
      <div className="line">
        <select
          className="input"
          id="playback-device"
          aria-describedby="device-note"
          value={selected}
          disabled={busy || options.length <= 1}
          onChange={(event) => void choose(event.currentTarget.value)}
        >
          {options.map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="btn btn-sec"
          hidden={!canGrant}
          disabled={busy}
          title={permission}
          aria-description={permission}
          onClick={grant}
        >
          {t('授权访问设备', 'Allow device access')}
        </button>
      </div>
      <small id="device-note" role="status">
        {deviceNote(note)}
      </small>
    </div>
  );
}
