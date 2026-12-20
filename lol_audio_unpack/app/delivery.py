"""单条音频的按需解码和独占交付。"""

import os
import signal
import subprocess
import sys
import tempfile
import threading
import wave
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import BinaryIO

from ..formats import SAMPLE_FORMATS
from ..messages import error
from .publish import publish_exclusive


@contextmanager
def defer_interrupt():
    """只在临时文件取得和释放期间延后默认 Ctrl+C，保留宿主自定义处理。"""
    if (
        threading.current_thread() is not threading.main_thread()
        or signal.getsignal(signal.SIGINT) is not signal.default_int_handler
    ):
        yield
        return
    pending = False

    def cancel(*_):
        nonlocal pending
        pending = True

    previous = signal.signal(signal.SIGINT, cancel)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)
    if pending:
        raise KeyboardInterrupt


@dataclass(slots=True)
class _StagedFile:
    file: BinaryIO
    moved: bool = False


@contextmanager
def staged(folder):
    """同卷暂存。取消、合并、失败和只建链接时都需要清理临时文件。"""
    pending = None
    try:
        # 默认 Ctrl+C 延至接管临时文件之后，确保能在 finally 中释放。
        with defer_interrupt():
            pending = _StagedFile(
                tempfile.NamedTemporaryFile(dir=folder, delete=False)  # noqa: SIM115  由下方 finally 管理
            )
        yield pending
    finally:
        if pending is not None and not pending.moved:
            with defer_interrupt():
                try:
                    pending.file.close()
                finally:
                    Path(pending.file.name).unlink(missing_ok=True)


def publish(pending, path, check):
    """关闭后核实来源。独占改名成功后，旧路径可能已归别人，不能再删除。"""
    pending.file.close()
    temp = type(path)(pending.file.name)
    check()
    with defer_interrupt():
        pending.moved = publish_exclusive(temp, path)


@contextmanager
def output(path, check):
    if path.exists():
        raise error("file_already_exists", FileExistsError, path=str(path))
    with staged(path.parent) as pending:
        yield pending.file
        publish(pending, path, check)


class CompareWriter:
    """把解码器产生的 WAV 含文件头逐块与已有文件对照，不打开写权限。"""

    def __init__(self, file):
        self.file = file
        self.matches = True

    def write(self, data):
        if self.file.read(len(data)) != data:
            self.matches = False
        return len(data)

    def flush(self):
        pass


@contextmanager
def wav_destination(path, check, reuse):
    if not reuse or not path.exists():
        with output(path, check) as file:
            yield file
        return
    if path.is_symlink() or not path.is_file():
        raise error("output_not_file", FileExistsError, path=str(path))
    with path.open("rb") as file:
        writer = CompareWriter(file)
        yield writer
        if not writer.matches or file.read(1):
            raise error("wav_content_conflict", FileExistsError, path=str(path))


def _read_first_block(stream, requested, result, elapsed):
    from pyvgmstream import SampleFormat

    actual = stream.sample_format
    sample_size = stream.sample_size
    expected_size = {
        SampleFormat.PCM16: 2,
        SampleFormat.PCM24: 3,
        SampleFormat.PCM32: 4,
        SampleFormat.FLOAT: 4,
    }
    if (
        (requested is not None and actual != requested)
        or sample_size != expected_size.get(actual)
        or stream.channels <= 0
    ):
        raise error("decoder_format_mismatch")
    width = stream.channels * sample_size
    block = stream.read_frames(4096)
    if not block or len(block) % width:
        raise error("pcm_first_block_invalid")
    result["pcm"] = {
        "format": actual.name,
        "ignore_loop": True,
        "channels": stream.channels,
        "rate": stream.sample_rate,
        "play_samples": stream.play_samples,
        "first_frames": len(block) // width,
        "ready_ms": elapsed(),
        "played": False,
    }
    return block


def _write_wav(file, stream, block) -> int:
    from pyvgmstream import SampleFormat

    frames = 0
    width = stream.channels * stream.sample_size
    with wave.open(file, "wb") as wav:
        # PCM32 与浮点同为四字节，必须按实际格式标记 WAV 并为浮点写入 fact。
        wav.setparams(
            (
                stream.channels,
                stream.sample_size,
                stream.sample_rate,
                stream.play_samples,
                "NONE",
                "",
                wave.WAVE_FORMAT_IEEE_FLOAT
                if stream.sample_format == SampleFormat.FLOAT
                else wave.WAVE_FORMAT_PCM,
            )
        )
        while block:
            if len(block) % width:
                raise error("pcm_last_frame_incomplete")
            frames += len(block) // width
            if frames > stream.play_samples:
                raise error(
                    "decode_frames_exceeded",
                    frames=frames,
                    expected=stream.play_samples,
                )
            wav.writeframesraw(block)
            block = stream.read_frames(4096)
        if not stream.done or frames != stream.play_samples:
            raise error(
                "decode_incomplete", frames=frames, expected=stream.play_samples
            )
    return frames


@dataclass(frozen=True, slots=True)
class BufferedWave:
    content: bytes
    frames: int
    sample_format: str
    digest: bytes


def decode_buffered(data, options):
    """工作台子进程只返回短 WAV。超出单项预算时，交还请求端分块写入。"""
    decoded = None

    def collect(stream, first, _check):
        nonlocal decoded
        # 一组最多 48 项，待合并的 PCM 合计至多 96 MiB，另计文件头和进程传输。
        if stream.play_samples * stream.sample_size * stream.channels > 2 * 1024 * 1024:
            return
        buffer = BytesIO()
        frames = _write_wav(buffer, stream, first)
        content = buffer.getvalue()
        decoded = BufferedWave(
            content, frames, stream.sample_format.name, sha256(content).digest()
        )

    deliver(data, options, {}, lambda: 0, lambda: None, on_pcm=collect)
    return decoded


def _system_player(command, audio=None):
    # CLI 的标准输出只保留 JSON，播放器诊断不能混入进度流。
    try:
        subprocess.run(command, input=audio, capture_output=True, check=True)
    except FileNotFoundError as exc:
        raise error("player_not_found", RuntimeError, player=command[0]) from exc
    except subprocess.CalledProcessError as exc:
        raise error("player_command_failed", RuntimeError, player=command[0]) from exc


def _play(audio, result, elapsed, check):
    check()
    if os.name == "nt":
        import winsound

        result["pcm"]["play_request_ms"] = elapsed()
        try:
            winsound.PlaySound(
                audio, winsound.SND_MEMORY | winsound.SND_NODEFAULT | winsound.SND_SYNC
            )
        except RuntimeError as exc:
            raise error("playback_device_failed", RuntimeError) from exc
    elif sys.platform == "darwin":
        # afplay 需要文件名。临时 WAV 仅供本次播放，不依赖导出文件的生命周期。
        with tempfile.NamedTemporaryFile(suffix=".wav") as file:
            file.write(audio)
            file.flush()
            check()
            result["pcm"]["play_request_ms"] = elapsed()
            _system_player(["/usr/bin/afplay", file.name])
    elif sys.platform == "linux":
        result["pcm"]["play_request_ms"] = elapsed()
        _system_player(["aplay", "-q", "-t", "wav"], audio)
    else:
        raise error("playback_unsupported", RuntimeError)
    result["pcm"]["played"] = True


def _deliver_wav(stream, block, options, result, elapsed, check, *, wav_buffer, reuse):
    # 命令行播放使用整条内存 WAV。普通导出始终分块写盘。
    if wav_buffer is not None:
        destination = nullcontext(wav_buffer)
    elif options.play:
        destination = nullcontext(BytesIO())
    else:
        destination = wav_destination(options.wav, check, reuse)
    with destination as file:
        frames = _write_wav(file, stream, block)
    result["frames"] = frames
    if wav_buffer is not None:
        check()
        return
    if not options.play:
        result["wav"] = str(options.wav)
        if reuse:
            result["reused"] = isinstance(file, CompareWriter)
        return
    audio = file.getvalue()
    if options.wav:
        with output(options.wav, check) as target:
            target.write(audio)
        result["wav"] = str(options.wav)
    _play(audio, result, elapsed, check)


def deliver(
    data, options, result, elapsed, check, *, reuse=False, wav_buffer=None, on_pcm=None
):
    """按选择交付原件或 PCM。on_pcm 只在回调期间持有解码器，首块包含在参数中。"""
    if options.sample_format not in SAMPLE_FORMATS:
        raise error("decode_sample_format_invalid", format=options.sample_format)
    if not data:
        raise error("audio_payload_empty")
    result[f"{options.input_ext}_bytes"] = len(data)
    if options.wem:
        with output(options.wem, check) as file:
            file.write(data)
        result["wem"] = str(options.wem)
    if not (options.pcm or options.wav or options.play):
        return

    from pyvgmstream import (
        DecodeConfig,
        PyVGMStreamError,
        SampleFormat,
        open_stream_from_buffer,
    )

    requested = (
        None
        if options.sample_format == "auto"
        else SampleFormat[options.sample_format.upper()]
    )
    config = DecodeConfig(sample_format=requested, ignore_loop=True)
    # 仅将打开媒体时的错误归到解码器。交付、来源复核和用户回调的异常保留原义。
    try:
        handle = open_stream_from_buffer(
            data, filename_hint=f"{options.select}.{options.input_ext}", config=config
        )
    except (ValueError, PyVGMStreamError) as exc:
        raise error("audio_decode_failed", type(exc), media_id=options.select) from exc
    with handle as stream:
        block = _read_first_block(stream, requested, result, elapsed)
        if on_pcm is not None:
            on_pcm(stream, block, check)
        elif options.wav or options.play or wav_buffer is not None:
            _deliver_wav(
                stream,
                block,
                options,
                result,
                elapsed,
                check,
                wav_buffer=wav_buffer,
                reuse=reuse,
            )
