"""为浏览器提供可跳转的 PCM16 WAV。分段请求共用已核验原件，解码器随请求释放。"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from importlib import import_module
from struct import Struct
from threading import Lock
from uuid import uuid4

from ..app import Request, diagnostics, run
from ..app.delivery import deliver
from ..messages import error, error_fields, localized
from . import loaded_wem
from .browse import listen, preview_request, retain
from .cache import Recent
from .manifest_sessions import fork_readers, library_generation

HEADER = Struct("<4sI4s4sIHHIIHH4sI")


def probe(request: Request):
    """只解码首块，供用户在播放或导出前核对声道、采样率和时长。"""
    result = run(replace(request, pcm=True, sample_format="auto"))
    if result["status"] != "ok":
        problem = error(
            result.get("error_code", "probe_failed"), **result.get("error_params", {})
        )
        if "choice" in result:
            problem.field = result["choice"]
        raise problem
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
        self.decoder_requested = False
        self.saving = set()
        self.queued_bytes = 0
        self.completed = Recent(128)
        self.closed = False

    def prepare_decoder(self):
        """打开来源时并行加载解码库。实际试听仍按原入口导入并报告加载失败。"""
        with self.lock:
            if self.closed or self.decoder_requested:
                return
            try:
                self.worker.submit(import_module, "pyvgmstream")
            except RuntimeError:
                # 后台线程不可用时仍允许浏览和同步试听。
                return
            self.decoder_requested = True

    def register(self, item):
        request = preview_request(item)
        key = uuid4().hex
        with self.lock:
            if self.closed:
                raise error("workbench_closing")
            if len(self.clips) >= 32:
                self._discard(next(iter(self.clips)))
            self.clips[key] = Preview(self, key, item, request)
        return key

    def get(self, key):
        with self.lock:
            return self.clips.get(key)

    @contextmanager
    def streaming(self, key, connection):
        # release 可以与最后一次 GET 交错。先取得独立读取权，再放开队列锁。
        with self.lock:
            clip = self.clips.get(key)
            readers = clip.readers.fork(connection) if clip else nullcontext()
        with readers:
            yield clip

    def release(self, key):
        with self.lock:
            self._discard(key)

    def _discard(self, key):
        if clip := self.clips.pop(key, None):
            clip.readers.close()
        self.buffers.discard(key)

    @property
    def pending(self):
        with self.lock:
            return bool(self.saving)

    def status(self, key):
        with self.lock:
            if key in self.saving:
                return {"status": "saving"}
            result = self.completed.get(key)
            if result is None:
                clip = self.clips.get(key)
                return {"status": "waiting" if clip and clip.save else "skipped"}
        # 保存线程和音频 GET 没有页面语言。轮询时按当前请求重绘，保留原排查编号。
        return localized(result)

    def load(self, clip):
        key = clip.key
        with clip.loading:
            if clip.save_loaded and clip.library is not library_generation():
                raise error("source_changed")
            previous = self.buffers.get(key)
            loaded = listen(clip.item, previous)
            with self.lock:
                if key in self.clips and loaded is not previous:
                    self.buffers.put(key, loaded)
            return loaded

    def queue(self, clip, data):
        # 持有播放通道时按设置锁、队列锁的顺序入队。切换媒体库必须先等播放通道退出。
        with self.setup.lock if self.setup else nullcontext(), self.lock:
            if clip.key not in self.clips or not clip.save:
                return
            clip.save = False
            number = diagnostics.request_id()
            cause = None
            if self.closed or (self.setup and self.setup.moving):
                problem = error("preview_save_unavailable")
            elif (
                len(self.saving) >= 16
                or self.queued_bytes + len(data) > 192 * 1024 * 1024
            ):
                problem = error("preview_queue_full")
            else:
                readers = clip.readers.fork()
                try:
                    self.worker.submit(
                        self._retain, clip.key, clip.item, data, number, readers
                    )
                except RuntimeError as exc:
                    readers.close()
                    cause = exc
                    problem = error("preview_save_start_failed")
                else:
                    self.saving.add(clip.key)
                    self.queued_bytes += len(data)
                    return
            self.completed.put(
                clip.key,
                {"status": "failed", "request_id": number, **error_fields(problem)},
            )
        diagnostics.background("preview-save", number, cause or problem)

    def _retain(self, key, item, data, number, readers):
        try:
            with readers:
                retain(item, payload=data)
            result = {"status": "saved"}
        except Exception as exc:  # noqa: BLE001  入库失败不能中断已经开始的试听。
            diagnostics.background("preview-save", number, exc)
            result = {"status": "failed", "request_id": number, **error_fields(exc)}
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
    if value is None:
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


def _pcm16_header(length, rate, channels):
    if not 0 < length <= 0xFFFFFFFF - 36 or rate <= 0:
        raise error("preview_wav_limits")
    width = channels * 2
    return HEADER.pack(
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


class Preview:
    def __init__(self, owner, key, item, request):
        self.owner = owner
        self.key = key
        self.loading = Lock()
        self.save_loaded = not request.offline and loaded_wem.requested(item)
        self.library = library_generation()
        self.save = self.save_loaded or (
            not request.offline and item.get("save") is True
        )
        self.item = item
        self.request = request
        self.readers = fork_readers()
        self.lock = Lock()
        self.info = {}
        self.peaks = []

    def waveform(self):
        with self.lock:
            info = dict(self.info, peaks=self.peaks.copy())
        return localized(info)

    def failed(self, exc, request_id):
        problem = error_fields(exc)
        with self.lock:
            self.info.update(problem, request_id=request_id)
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
        loaded = self.owner.load(self)
        data, location, _ = loaded
        ext = "ogg" if location.get("lobby") else "wem"

        def begin(size):
            bounds = open_range(size)
            if bounds and self.save:
                if self.save_loaded and isinstance(loaded, loaded_wem.LibraryRead):
                    with self.owner.lock:
                        self.save = False
                        self.owner.completed.put(self.key, {"status": "saved"})
                elif self.save_loaded and not loaded_wem.complete(data, location):
                    with self.owner.lock:
                        self.save = False
                else:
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
        header = _pcm16_header(length, rate, channels)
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
                raise error("preview_incomplete")
            self._sample(block, frame, frames, channels)
            chunk = block[max(0, start - offset) : end - offset]
            offset += len(block)
            if offset == size and (stream.read_frames(1) or not stream.done):
                raise error("preview_frame_count_mismatch")
            if offset >= end:
                check()
            write(chunk)
            if offset < end:
                frame += len(block) // width
                block = stream.read_frames(4096)
