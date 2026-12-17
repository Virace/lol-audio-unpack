"""为浏览器提供可跳转的 PCM16 WAV。只保留选择和波形，解码器随请求释放。"""

from dataclasses import replace
from struct import Struct
from threading import Lock
from uuid import uuid4

from ..app import Request, run
from .browse import preview_request

HEADER = Struct("<4sI4s4sIHHIIHH4sI")


def probe(request: Request):
    """只解码首块，供用户在播放或导出前核对声道、采样率和时长。"""
    result = run(replace(request, pcm=True, sample_format="auto"))
    if result["status"] != "ok":
        raise ValueError(result.get("error") or "无法读取音频信息")
    return result["pcm"]


class Previews:
    """同源 POST 创建不可猜测的地址。限制断开页面遗留的凭据数量。"""

    def __init__(self):
        self.lock = Lock()
        self.clips = {}

    def register(self, item):
        if not item.get("source"):
            raise ValueError("试听需要指定媒体的具体来源")
        preview_request(item)
        key = uuid4().hex
        with self.lock:
            if len(self.clips) >= 32:
                self.clips.pop(next(iter(self.clips)))
            self.clips[key] = Preview(item)
        return key

    def get(self, key):
        with self.lock:
            return self.clips.get(key)

    def release(self, key):
        with self.lock:
            self.clips.pop(key, None)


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
    def __init__(self, item):
        self.item = item
        self.lock = Lock()
        self.info = {}
        self.peaks = []

    def waveform(self):
        with self.lock:
            return dict(self.info, peaks=self.peaks.copy())

    def failed(self, reason):
        with self.lock:
            self.info["error"] = reason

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
        # 每次 Range 请求重新核实来源。同号不同位置不能共用读取结果。
        request = preview_request(self.item)
        result = run(
            replace(request, sample_format="pcm16"),
            on_pcm=lambda stream, block, check: self._stream(
                open_range, write, stream, block, check
            ),
        )
        if result["status"] != "ok":
            raise ValueError(result.get("error") or "试听已取消")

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
