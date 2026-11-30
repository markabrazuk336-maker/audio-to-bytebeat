"""Audio decoding, processing and JavaScript expression export (no FFmpeg)."""

from array import array
import base64
from contextlib import contextmanager
from dataclasses import dataclass
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import wave

RATES = (4000, 8000, 11025, 16000, 22050, 32000, 44100, 48000)
LARGE_CODE = 5 * 1024 * 1024


@dataclass(frozen=True)
class Options:
    rate: int = 48000
    bits: int = 8
    start: float = 0.0
    seconds: float | None = 15.0
    volume: float = 1.0
    bass: float = 0.0  # shelving gain in dB (approximately below 150 Hz)
    normalize: bool = False
    loop: bool = True
    mode: str = 'bytebeat'

    def validate(self):
        if self.rate not in RATES or self.bits not in (4, 8):
            raise ValueError('Неподдерживаемая частота или разрядность.')
        if self.mode not in ('bytebeat', 'floatbeat'):
            raise ValueError('Неизвестный режим.')
        if not math.isfinite(self.start) or self.start < 0:
            raise ValueError('Начало должно быть конечным числом ≥ 0.')
        if self.seconds is not None and (not math.isfinite(self.seconds) or self.seconds <= 0):
            raise ValueError('Длительность должна быть конечным числом > 0.')
        if not 0 <= self.volume <= 4 or not -24 <= self.bass <= 24:
            raise ValueError('Громкость: 0–4×; бас: от −24 до +24 дБ.')


def _decoder():
    try:
        import miniaudio
    except ImportError as exc:
        raise ValueError('Установите зависимости: python -m pip install -r requirements.txt') from exc
    return miniaudio


@contextmanager
def prepared_audio(path):
    """Provide miniaudio with a temporary WAV for M4A sources."""
    path = Path(path)
    if path.suffix.lower() != '.m4a':
        yield path
        return
    powershell = shutil.which('powershell.exe') if sys.platform == 'win32' else None
    if powershell is None:
        raise ValueError('M4A requires Windows PowerShell and Windows media codecs.')
    project = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix='.m4a-', dir=project) as tmp:
        wav = Path(tmp) / 'decoded.wav'
        wav.touch()
        result = subprocess.run(
            [powershell, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'RemoteSigned',
             '-File', str(project / 'decode_m4a.ps1'), '-Source', str(path.resolve()),
             '-Destination', str(wav)],
            capture_output=True, encoding='utf-8', errors='replace',
        )
        if result.returncode or not wav.stat().st_size:
            reason = result.stderr.strip() or result.stdout.strip() or 'No PCM output.'
            raise ValueError(f'M4A: {reason}')
        yield wav


def source_info(path):
    m = _decoder()
    try:
        return m.get_file_info(str(path))
    except (m.MiniaudioError, OSError) as exc:
        raise ValueError(f'Не удалось прочитать сведения об аудио: {exc}') from exc


def expected_frames(info, opt):
    opt.validate()
    available = None
    if info.duration > 0:
        available = max(0, math.ceil((info.duration - opt.start) * opt.rate))
    limit = None if opt.seconds is None else max(1, round(opt.seconds * opt.rate))
    if available is None:
        return limit
    return available if limit is None else min(available, limit)


def estimated_code_bytes(frames, bits):
    packed = frames if bits == 8 else (frames + 1) // 2
    return 4 * ((packed + 2) // 3) + 400


def decode_audio(path, opt, progress=lambda phase, frames: None, *, info=None):
    """Read mono float PCM in chunks; keep only the requested fragment in RAM."""
    opt.validate()
    m = _decoder()
    if info is None:
        info = source_info(path)
    if info.duration > 0 and opt.start >= info.duration:
        raise ValueError('Начало фрагмента находится за пределами файла.')
    limit = None if opt.seconds is None else max(1, round(opt.seconds * opt.rate))
    data = array('f')
    try:
        stream = m.stream_file(str(path), output_format=m.SampleFormat.FLOAT32,
                               nchannels=1, sample_rate=opt.rate, frames_to_read=8192,
                               seek_frame=round(opt.start * opt.rate))
        try:
            for chunk in stream:
                if limit is not None and len(chunk) > limit - len(data):
                    chunk = chunk[:limit - len(data)]
                data.extend(chunk)
                progress('decode', len(data))
                if limit is not None and len(data) >= limit:
                    break
        finally:
            stream.close()
    except (m.MiniaudioError, OSError, OverflowError) as exc:
        raise ValueError(f'Не удалось декодировать аудио: {exc}') from exc
    if not data:
        raise ValueError('В выбранном фрагменте нет аудиосемплов.')
    return data


def quantize(data, opt, progress=lambda phase, frames: None):
    """Apply bass, then optional peak normalization, then volume and clipping."""
    if opt.bass:
        gain = 10 ** (opt.bass / 20) - 1
        alpha = 1 - math.exp(-2 * math.pi * 150 / opt.rate)
        low = 0.0
        for i, x in enumerate(data):
            x = x if math.isfinite(x) else 0.0
            low += alpha * (x - low)
            data[i] = x + gain * low
    volume = opt.volume
    if opt.normalize:
        peak = max((abs(x) for x in data if math.isfinite(x)), default=0)
        if peak:
            volume *= 0.98 / peak
    samples = bytearray(len(data))
    for i, x in enumerate(data):
        y = x * volume if math.isfinite(x) else 0.0
        samples[i] = max(0, min(255, round(128 + 128 * y)))
        if i % 8192 == 0:
            progress('process', i)
    progress('process', len(data))
    return samples


def encode(samples, bits=8, mode='bytebeat', loop=True):
    """Pack 4-bit pairs or 8-bit PCM in Base64, without requiring atob or browser APIs."""
    n = len(samples)
    if not n:
        raise ValueError('В файле нет аудиосемплов.')
    if bits not in (4, 8) or mode not in ('bytebeat', 'floatbeat'):
        raise ValueError('Некорректная разрядность или режим.')
    if bits == 4:
        levels = bytes((x + 8) // 17 for x in samples)
        packed = bytes((levels[i] << 4) | (levels[i + 1] if i + 1 < n else 0)
                       for i in range(0, n, 2))
        preview = bytes(x * 17 for x in levels)
        byte_index = 'Math.floor(i/2)'
        unpack = '(i%2?v&15:v>>4)*17'
    else:
        packed = preview = bytes(samples)
        byte_index = 'i'
        unpack = 'v'
    payload = base64.b64encode(packed).decode('ascii')
    index = f'i%{n}' if loop else 'i'
    silence = '128' if mode == 'bytebeat' else '0'
    stop = '' if loop else f'if(i>={n})return {silence};'
    output = 'v' if mode == 'bytebeat' else '(v-128)/128'
    js = ('(function(i){' + stop + f'i={index};var b={byte_index},p=Math.floor(b*4/3),'
          f's="{payload}",a="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/",'
          'r=b%3,h=a.indexOf(s[p]),l=a.indexOf(s[p+1]),'
          'v=(((h<<6)|l)>>(4-r*2))&255;' + f'v={unpack};return {output};' + '})(Math.max(0,Math.floor(t)))')
    return js, preview


def convert(path, opt, progress=lambda phase, frames: None, *, info=None):
    pcm = decode_audio(path, opt, progress, info=info)
    samples = quantize(pcm, opt, progress)
    del pcm
    return encode(samples, opt.bits, opt.mode, opt.loop)


def write_wav(path, samples, rate):
    with Path(path).open('xb') as stream, wave.open(stream, 'wb') as dst:
        dst.setparams((1, 1, rate, 0, 'NONE', 'not compressed'))
        dst.writeframes(samples)


def save_formula(path, formula):
    with Path(path).open('x', encoding='ascii', newline='\n') as dst:
        dst.write(formula + '\n')
