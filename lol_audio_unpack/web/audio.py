"""为浏览器提供可跳转的 PCM16 WAV。分段请求共用已核验原件，解码器随请求释放。"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
from struct import Struct
from threading import Lock
from uuid import uuid4

from ..app import Request, diagnostics, run
from ..app.delivery import deliver
from .browse import listen, preview_request, retain
from .cache import Recent

HEADER = Struct("<4sI4s4sIHHIIHH4sI")


def probe(request: Request):
    """只解码首块，供用户在播放或导出前核对声道、采样率和时长。"""
    result = run(replace(request, pcm=True, sample_format="auto"))
    if result["status"] != "ok":
        raise ValueError(result.get("error") or "无法读取音频信息")
    return result["pcm"]


class Previews:
    """同源 POST 创建不可猜测的地址。限制断开页面遗留的凭据数量。"""

    def __init__(self, server=None):
        self.setup = server.setup if server else None
        self.lock = Lock()
        self.clips = {}
        self.buffers = Recent(
            32, bytes_limit=128 * 1024 * 1024, weight=lambda v: len(v[0])
        )
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="preview")
        self.saving = set()
        self.queued_bytes = 0
        self.completed = Recent(128)
        self.closed = False

    def register(self, item):
        if not item.get("source"):
            raise ValueError("试听需要指定媒体的具体来源")
        request = preview_request(item)
        key = uuid4().hex
        with self.lock:
            if self.closed:
                raise ValueError("工作台正在退出")
            if len(self.clips) >= 32:
                self._discard(next(iter(self.clips)))
            self.clips[key] = Preview(self, key, item, request)
        return key

    def get(self, key):
        with self.lock:
            return self.clips.get(key)

    def release(self, key):
        with self.lock:
            self._discard(key)

    def _discard(self, key):
        self.clips.pop(key, None)
        self.buffers.discard(key)

    @property
    def pending(self):
        with self.lock:
            return bool(self.saving)

    def status(self, key):
        with self.lock:
            if key in self.saving:
                return {"status": "saving"}
            if result := self.completed.get(key):
                return result
            clip = self.clips.get(key)
            return {"status": "waiting" if clip and clip.save else "skipped"}

    def load(self, clip):
        key = clip.key
        with clip.loading:
            previous = self.buffers.get(key)
            loaded = listen(clip.item, previous)
            with self.lock:
                if key in self.clips and previous is None:
                    self.buffers.put(key, loaded)
            return loaded

    def queue(self, clip, data):
        # 设置更改和入队共用同一把锁。迁移开始后拒绝新保存，入队后阻止迁移。
        with self.setup.lock if self.setup else nullcontext(), self.lock:
            if clip.key not in self.clips or not clip.save:
                return
            clip.save = False
            if self.closed or (
                self.setup and self.setup.state.get("status") in {"running", "paused"}
            ):
                reason = "工作台正在退出或迁移媒体库"
            elif (
                len(self.saving) >= 16
                or self.queued_bytes + len(data) > 192 * 1024 * 1024
            ):
                reason = "试听保存队列已满，请用收藏保存这条声音"
            else:
                number = diagnostics.request_id()
                try:
                    self.worker.submit(self._retain, clip.key, clip.item, data, number)
                except RuntimeError as exc:
                    diagnostics.background("preview-save", number, exc)
                    reason = f"无法启动试听保存任务。{exc} · 编号 {number}"
                else:
                    self.saving.add(clip.key)
                    self.queued_bytes += len(data)
                    return
            self.completed.put(clip.key, {"status": "failed", "error": reason})

    def _retain(self, key, item, data, number):
        try:
            retain(item, payload=data)
            result = {"status": "saved"}
        except Exception as exc:  # noqa: BLE001  入库失败不能中断已经开始的试听。
            diagnostics.background("preview-save", number, exc)
            result = {"status": "failed", "error": f"{exc} · 编号 {number}"}
        with self.lock:
            self.queued_bytes -= len(data)
            self.saving.remove(key)
            self.completed.put(key, result)

    def close(self):
        with self.lock:
            self.closed = True
            for key in list(self.clips):
                self._discard(key)
        self.worker.shutdown(wait=True)


def byte_range(value, size):
    """返回单个字节范围的左闭右开区间，无法满足时返回 None。"""
    if not value:
        return 0, size
    unit, _, bounds = value.partition("=")
    left, dash, right = bounds.partition("-")
    if unit.lower() != "bytes" or not dash or len(bounds) > 48:
        return None
    if not left and right.isdecimal() and int(right):
        return max(0, size - int(right)), size
    if left.isdecimal() and (not right or right.isdecimal()):
        start = int(left)
        end = min(size, int(right) + 1) if right else size
        if start < end:
            return start, end
    return None


class Preview:
    def __init__(self, owner, key, item, request):
        self.owner = owner
        self.key = key
        self.loading = Lock()
        self.save = not request.offline and item.get("save") is True
        self.item = item
        self.request = request
        self.lock = Lock()
        self.info = {}
        self.peaks = []

    def waveform(self):
        with self.lock:
            return dict(self.info, peaks=self.peaks.copy())

    def failed(self, reason):
        with self.lock:
            self.info["error"] = reason
        with self.owner.lock:
            self.save = False

    def _sample(self, block, frame, frames, channels):
        # 每段只采样有限个帧，覆盖全部声道。跳转时只更新实际读取的区间。
        samples = memoryview(block).cast("h")
        count = len(self.peaks)
        stride = max(1, (frames + 262143) // 262144) * channels
        end = frame + len(samples) // channels
        pos = frame
        while pos < end:
            index = pos * count // frames
            stop = min(end, ((index + 1) * frames + count - 1) // count)
            peak = 0
            segment = samples[(pos - frame) * channels : (stop - frame) * channels]
            for c in range(channels):
                values = segment[c::stride]
                peak = max(peak, max(values), -min(values))
            with self.lock:
                self.peaks[index] = max(peak, self.peaks[index])
            pos = stop

    def send(self, open_range, write):
        data, location, _ = self.owner.load(self)
        ext = "ogg" if location.get("lobby") else "wem"

        def begin(size):
            bounds = open_range(size)
            if bounds and self.save:
                self.owner.queue(self, data)
            return bounds

        deliver(
            data,
            replace(self.request, pcm=True, input_ext=ext, sample_format="pcm16"),
            {},
            lambda: 0,
            lambda: None,
            on_pcm=lambda stream, block, check: self._stream(
                begin, write, stream, block, check
            ),
        )

    def _stream(self, open_range, write, stream, block, check):
        frames, rate, channels = (
            stream.play_samples,
            stream.sample_rate,
            stream.channels,
        )
        width = channels * 2
        length = frames * width
        if not 0 < length <= 0xFFFFFFFF - 36 or rate <= 0:
            raise ValueError("音频长度或采样率超出 WAV 试听范围")
        header = HEADER.pack(
            b"RIFF",
            length + 36,
            b"WAVE",
            b"fmt ",
            16,
            1,
            channels,
            rate,
            rate * width,
            width,
            16,
            b"data",
            length,
        )
        size = len(header) + length
        check()
        with self.lock:
            if not self.peaks:
                self.peaks = [0] * min(64, frames)
            self.info = {"duration": frames / rate, "rate": rate, "channels": channels}
        bounds = open_range(size)
        if bounds is None:
            return
        start, end = bounds
        # HTTP 可以从帧内甚至文件头中间开始，只截去传输范围之外的字节。
        frame = max(0, start - len(header)) // width
        offset = len(header) + frame * width
        if frame:
            stream.seek_samples(frame)
            block = stream.read_frames(4096)
        if start < len(header):
            write(header[start:end])
        while offset < end:
            if not block or len(block) % width or offset + len(block) > size:
                raise ValueError("试听数据不完整")
            self._sample(block, frame, frames, channels)
            chunk = block[max(0, start - offset) : end - offset]
            offset += len(block)
            if offset == size and (stream.read_frames(1) or not stream.done):
                raise ValueError("试听帧数与声明不符")
            if offset >= end:
                check()
            write(chunk)
            if offset < end:
                frame += len(block) // width
                block = stream.read_frames(4096)
