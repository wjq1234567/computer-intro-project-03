"""Project-private music imports. The browser never supplies a filesystem path."""
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time
import unicodedata
from urllib.parse import unquote

from ..recording import sha
from . import takes
from .runtime import put_json
from .timeline import HZ, read

MAX_BYTES = 256 * 1024 * 1024
MAX_SECONDS = 30 * 60
KEY = r'bg-[0-9a-f]{24}'


def home(media):
    path = media.work / 'mixes' / 'uploads'
    if path.resolve() != path or path.is_symlink():
        raise ValueError('自备配乐目录异常，请检查工程工作区')
    return path


def directory(media, key):
    if not isinstance(key, str) or not re.fullmatch(KEY, key):
        raise ValueError('自备配乐编号无效')
    path = home(media) / key
    if path.is_symlink() or path.resolve() != path:
        raise ValueError('自备配乐目录无效')
    return path


def title(encoded):
    # Keep a display label only. Do not save source paths, ID3 tags or browser headers.
    name = unquote(encoded[:1600]).replace('\\', '/').split('/')[-1]
    name = name.rsplit('.', 1)[0] if '.' in name else name
    name = ''.join(' ' if c in '<>:"/\\|?*' or unicodedata.category(c).startswith('C') else c
                   for c in unicodedata.normalize('NFC', name))
    return ' '.join(name.split())[:70].strip('. ') or '我的配乐'


def entry(media, key):
    folder = directory(media, key)
    meta = folder / 'track.json'
    pcm = folder / (key + '.f32')
    wave = folder / 'wave.json'
    for file in (meta, pcm, wave):
        if file.is_symlink() or not file.is_file() or file.resolve() != file:
            raise ValueError('此配乐不完整，请重新上传')
    t = read(meta)
    if (not isinstance(t, dict) or t.get('id') != key or t.get('uploaded') is not True
            or not isinstance(t.get('title'), str) or not 1 <= len(t['title']) <= 70
            or type(t.get('samples')) is not int or not HZ <= t['samples'] <= MAX_SECONDS * HZ
            or type(t.get('loopStart')) is not int or not 0 <= t['loopStart'] <= t['samples']//4
            or type(t.get('created')) is not int or pcm.stat().st_size != t['samples'] * 8
            or not re.fullmatch('[a-f0-9]{64}', t.get('sha256', ''))):
        raise ValueError('自备配乐记录损坏，请重新上传')
    return t


def listing(media):
    folder = home(media)
    items = []
    if folder.is_dir():
        for child in folder.iterdir():
            if not re.fullmatch(KEY, child.name):
                continue
            try:
                items.append(entry(media, child.name))
            except (OSError, ValueError, TypeError, KeyError):
                # One missing song must not disable the rest of the mixer.
                continue
    return sorted(items, key=lambda t: (t['created'], t['id']), reverse=True)


def stage(media, stream, size, name):
    if not 0 < size <= MAX_BYTES:
        raise ValueError('请选择非空且不超过 256 MB 的背景音频')
    folder = home(media)
    folder.mkdir(parents=True, exist_ok=True)
    temp = TemporaryDirectory(dir=folder, prefix='incoming-')
    try:
        digest = sha256()
        remaining = size
        with (Path(temp.name) / 'input.bin').open('wb') as dst:
            while remaining:
                chunk = stream.read(min(1024 * 1024, remaining))
                if not chunk:
                    raise ValueError('音频上传未完成，请重新选择文件')
                if remaining == size:
                    try:
                        fmt = takes.container(chunk[:64])
                    except ValueError as exc:
                        raise ValueError('无法识别音频，请选择 WAV、MP3、M4A、AAC、FLAC、OGG 或 WebM 文件') from exc
                dst.write(chunk)
                digest.update(chunk)
                remaining -= len(chunk)
        return dict(temp=temp, fmt=fmt, key='bg-' + digest.hexdigest()[:24], title=title(name))
    except BaseException:
        temp.cleanup()
        raise


def process_audio(path, rt, measure, report):
    """Bound memory use for long songs. The very first play starts at sample zero."""
    import numpy as np
    size = path.stat().st_size
    if size % 8 or not HZ * 8 <= size <= MAX_SECONDS * HZ * 8:
        raise ValueError('背景音频长度需在 1 秒至 30 分钟之间')
    count = size // 8
    pcm = np.memmap(path, mode='r+', dtype='<f4', shape=(count, 2))
    try:
        # Overlap only the tail. Later iterations skip the head already in the blend.
        overlap = min(HZ // 4, count // 10)
        phase = np.linspace(0, np.pi / 2, overlap, dtype=np.float32)[:, None]
        left, right = np.cos(phase), np.sin(phase)
        pcm[-overlap:] = (pcm[-overlap:] * left + pcm[:overlap] * right) / (left + right)
        report(58, '分析音乐电平与循环接缝')
        peak = 0.
        energy = []
        for start in range(0, count, 10 * HZ):
            rt.check()
            block = pcm[start:start + 10 * HZ]
            if not np.isfinite(block).all():
                del block
                raise ValueError('音频包含无效采样，请换用其他文件')
            peak = max(peak, float(np.abs(block).max()))
            if peak > 100.:
                del block
                raise ValueError('音频电平异常，请检查音频文件')
            # 100 ms cells with a relative gate keep long rests out of the gain estimate.
            e = np.mean(block ** 2, axis=1)
            energy.extend(np.add.reduceat(e, np.arange(0, len(e), HZ//10)) / (HZ//10))
            del block
        if peak < 1e-5:
            raise ValueError('这段音频没有可听声音，请换一段配乐')
        power = np.asarray(energy, dtype=np.float64)
        active = power[power >= max(power) * .001]
        # One constant gain preserves musical dynamics. Leave headroom before the fader.
        gain = min(4., .89 / peak, .126 / np.sqrt(max(1e-12, active.mean())))
        report(74, '匹配背景音乐电平，保留强弱变化')
        for start in range(0, count, 10 * HZ):
            rt.check()
            pcm[start:start + 10 * HZ] *= gain
        pcm.flush()
        report(86, '绘制配乐波形')
        wave = measure(pcm, rt)[0]
    finally:
        del pcm
    return count, overlap, wave


def finish(media, upload, measure, report):
    """Commit the PCM, its hash and the waveform together, after a cancellable decode."""
    key = upload['key']
    rt = media.rt
    target = directory(media, key)
    with upload['temp'] as tmp:
        tmp = Path(tmp)
        if target.exists():
            old = entry(media, key)
            if sha(target / (key + '.f32')) != old['sha256']:
                raise ValueError('本机配乐文件已变动，请先移除旧记录再上传')
            rt.check()
            return old, True
        stage_dir = tmp / 'song'
        stage_dir.mkdir()
        path = stage_dir / (key + '.f32')
        report(12, '解码背景音频 · ' + upload['title'])
        try:
            rt.ffmpeg(['-protocol_whitelist', 'file', '-f', upload['fmt'], '-i', tmp/'input.bin',
                       '-map', '0:a:0', '-vn', '-sn', '-dn', '-map_metadata', '-1', '-t', MAX_SECONDS+1,
                       '-ac', 2, '-ar', HZ, '-c:a', 'pcm_f32le', '-f', 'f32le', path], timeout=240)
        except ValueError as exc:
            raise ValueError('背景音频解码失败，请检查文件是否完整，或换用 WAV、MP3 格式') from exc
        count, overlap, wave = process_audio(path, rt, measure, report)
        report(94, '校验音频并保存到本工程')
        item = dict(id=key, title=upload['title'], style='本地上传', artist='自备配乐',
                    uploaded=True, samples=count, seconds=count / HZ, loopStart=overlap,
                    sha256=sha(path), created=int(time.time() * 1000))
        put_json(stage_dir/'wave.json', wave)
        put_json(stage_dir/'track.json', item)
        rt.check()
        stage_dir.rename(target)
    return item, False


def remove(media, key):
    """Only remove our three derived files. Never touch an original or an export."""
    folder = directory(media, key)
    entry(media, key)
    files = [folder / f for f in (key + '.f32', 'wave.json', 'track.json')]
    if set(folder.iterdir()) != set(files):
        raise ValueError('配乐目录中有其他文件，未移除')
    for path in files:
        path.unlink()
    folder.rmdir()
