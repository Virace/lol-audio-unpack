// 设备标识由浏览器按源分配，只在本机保存。失败时不改用其他设备发声。
const media = navigator.mediaDevices;
const savedKey = 'audio.output';
let selected = localStorage.getItem(savedKey) || '';
let player = null;
let switching = Promise.resolve();

async function route(audio, id) {
  if ((audio.sinkId || '') === id) return;
  if (!audio.setSinkId) throw new Error('当前浏览器只支持系统默认输出');
  try {
    await audio.setSinkId(id);
  } catch {
    throw new Error('无法切换到所选输出，请在设置中检查授权或重新选择设备');
  }
}

export async function connectOutput(audio) {
  player = audio;
  await switching;
  if (player === audio) await route(audio, selected);
}

export function disconnectOutput(audio) {
  if (player === audio) player = null;
}

export function setupDevices(select, notify) {
  const supported = Boolean(media?.enumerateDevices && HTMLMediaElement.prototype.setSinkId);
  const grant = document.createElement('button');
  grant.type = 'button';
  grant.className = 'btn btn-sec btn-sm';
  grant.hidden = !supported || (!media.selectAudioOutput && !media.getUserMedia);
  grant.textContent = media?.selectAudioOutput ? '授权输出设备' : '授权麦克风以列出设备';
  if (!media?.selectAudioOutput) grant.title = '仅用于列出设备，授权后立即停止麦克风，不录音';
  select.after(grant);
  let revision = 0;

  async function refresh(extra) {
    const version = ++revision;
    const options = new Map([['', supported ? '系统默认输出' : '当前浏览器仅支持系统默认输出']]);
    if (supported) {
      try {
        const devices = await media.enumerateDevices();
        if (extra) devices.push(extra);
        for (const d of devices) {
          if (d.kind === 'audiooutput' && d.deviceId && d.deviceId !== 'default') {
            options.set(d.deviceId, d.label || '输出设备 ' + options.size);
          }
        }
      } catch {
        notify('无法获取设备列表，请检查浏览器的设备权限');
      }
    }
    if (revision !== version) return;
    if (!options.has(selected)) options.set(selected, '上次的设备不可用，请重新选择或授权');
    select.replaceChildren(...Array.from(options, ([id, label]) => new Option(label, id)));
    select.value = selected;
    select.disabled = options.size === 1;
  }

  async function choose(id, extra) {
    select.disabled = grant.disabled = true;
    try {
      await route(player || new Audio(), id);
      selected = id;
      localStorage.setItem(savedKey, id);
    } catch (error) {
      notify(error.message);
    } finally {
      grant.disabled = false;
      await refresh(extra);
    }
  }
  select.onchange = () => { switching = choose(select.value); };
  grant.onclick = async () => {
    try {
      if (media.selectAudioOutput) {
        const device = await media.selectAudioOutput();
        switching = choose(device.deviceId === 'default' ? '' : device.deviceId, device);
      } else {
        // 部分浏览器仅在用户明确允许麦克风后公开其他输出设备。
        const stream = await media.getUserMedia({ audio: true });
        try {
          await refresh();
        } finally {
          for (const track of stream.getTracks()) track.stop();
        }
      }
    } catch (error) {
      if (error.name !== 'AbortError') notify('未获得设备权限，保留原有输出设置');
    }
  };
  if (supported) {
    const reload = () => refresh();
    media.addEventListener('devicechange', reload);
    select.closest('dialog')?.addEventListener('close', () => {
      media.removeEventListener('devicechange', reload);
    }, { once: true });
  }
  return refresh();
}
