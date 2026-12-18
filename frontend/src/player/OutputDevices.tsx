import { useCallback, useEffect, useRef, useState } from 'react';
import { chooseOutput } from './devices';
import { settings } from '../settings/preferences';

const media: MediaDevices & { selectAudioOutput?: () => Promise<MediaDeviceInfo> } = navigator.mediaDevices;
const supported =
  typeof media?.enumerateDevices === 'function' && typeof HTMLMediaElement.prototype.setSinkId === 'function';
const canGrant = supported && Boolean(media.selectAudioOutput || media.getUserMedia);
const permission =
  canGrant && !media.selectAudioOutput ? '浏览器会请求麦克风权限，仅用于列出输出设备，不录音' : undefined;
const defaultNote = '切换后立即生效。';

function outputs(devices: MediaDeviceInfo[]) {
  const options = new Map([['', supported ? '系统默认输出' : '当前浏览器仅支持系统默认输出']]);
  for (const device of devices) {
    if (device.kind === 'audiooutput' && device.deviceId && device.deviceId !== 'default') {
      options.set(device.deviceId, device.label || '输出设备 ' + options.size);
    }
  }
  if (!options.has(settings.device)) options.set(settings.device, '上次的设备不可用，请重新选择或授权');
  return Array.from(options);
}

export function OutputDevices() {
  const [options, setOptions] = useState<[string, string][]>([]);
  const [selected, setSelected] = useState(settings.device);
  const [note, setNote] = useState(defaultNote);
  const [busy, setBusy] = useState(false);
  const revision = useRef(0);

  const refresh = useCallback(async (extra?: MediaDeviceInfo) => {
    const version = ++revision.current;
    let devices: MediaDeviceInfo[] = [];
    try {
      if (supported) devices = await media.enumerateDevices();
    } catch {
      if (version === revision.current) setNote('无法获取设备列表，请检查浏览器的设备权限');
    }
    if (version !== revision.current) return;
    if (extra) devices.push(extra);
    setOptions(outputs(devices));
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
    setNote(defaultNote);
    try {
      await chooseOutput(id);
    } catch (error) {
      setNote(error instanceof Error ? error.message : '无法切换输出设备');
    } finally {
      await refresh(extra);
      setBusy(false);
    }
  }

  async function grant() {
    setBusy(true);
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
        setNote('未获得设备权限，保留原有输出设置');
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="field">
      <label htmlFor="playback-device">试听输出设备</label>
      <div className="line">
        <select
          className="input"
          id="playback-device"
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
          授权访问设备
        </button>
      </div>
      <small id="device-note">{note}</small>
    </div>
  );
}
