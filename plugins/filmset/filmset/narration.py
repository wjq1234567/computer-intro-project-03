"""Explicit, text-bound voice takes for ordinary storyboards. No speech synthesis."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

import numpy as np

RATE = 48000
DEMO = Path(__file__).resolve().parents[1] / 'demo'
PACK = DEMO / 'voice'
EXTENSIONS = {'.wav', '.m4a', '.mp3', '.aac', '.flac', '.ogg', '.opus', '.webm'}


def key(uid, text):
    return hashlib.sha256((uid + '\n' + text).encode('utf8')).hexdigest()


def write_json(path, data):
    tmp = path.with_name(uuid4().hex + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    tmp.replace(path)


def valid_digest(value):
    return isinstance(value, str) and re.fullmatch(r'[a-f0-9]{64}', value)


@lru_cache(maxsize=512)
def _verify(path, digest, _size, _mtime):
    return hashlib.sha256(path.read_bytes()).hexdigest() == digest


def intact(path, digest):
    try:
        stat = path.stat()
        return (not path.is_symlink() and path.is_file() and 0 < stat.st_size <= 64*1024**2
                and _verify(path, digest, stat.st_size, stat.st_mtime_ns))
    except OSError:
        return False


@lru_cache(maxsize=1)
def catalog():
    return json.loads((PACK / 'index.json').read_text(encoding='utf8'))


def demo_path(name):
    item = catalog().get(name, {})
    if not re.fullmatch('[A-Za-z0-9_-]{1,48}', name) or not valid_digest(item.get('sha256')):
        raise ValueError('无效的演示配音编号')
    path = PACK / (name + '.ogg')
    if not intact(path, item['sha256']):
        raise ValueError('演示录音不完整，请检查安装包。')
    return path


def take_dir(work):
    # The old speech/*.wav cache may contain automatically synthesized speech.
    return work / 'narration'


def load(work):
    index = take_dir(work) / 'takes.json'
    if not index.exists():
        return {}
    table = json.loads(index.read_text(encoding='utf8'))
    if not isinstance(table, dict) or not all(valid_digest(k) and valid_digest(v) for k,v in table.items()):
        raise ValueError('逐镜配音清单损坏，请检查本项目的 narration/takes.json。')
    return table


def resolve(work, table, demo, uid, text):
    item = key(uid, text)
    if item in table:
        digest = table[item]
        if intact(take_dir(work) / (digest + '.pcm'), digest):
            return 'local-' + digest
    elif demo:
        data = catalog().get(uid) or {}
        if data.get('script') == demo and data.get('text') == text:
            demo_path(uid)
            return 'demo-' + data['sha256']
    return None


def read_pcm(work, shot, ffmpeg, run):
    name = shot.get('voiceKey') or ''
    origin, _, digest = name.partition('-')
    if valid_digest(digest):
        if origin == 'local':
            path = take_dir(work) / (digest + '.pcm')
            if intact(path, digest):
                return path.read_bytes()
        if origin == 'demo':
            path = demo_path(shot['unitId'])
            if catalog()[shot['unitId']]['sha256'] == digest:
                return run([ffmpeg,'-nostdin','-v','error','-f','ogg','-i',str(path),
                            '-ac','1','-ar',str(RATE),'-f','s16le','-'])
    raise ValueError(f"{shot['unitId']} 的配音缺失或已改变，请重新导入。")


def sheet(work, shots):
    path = take_dir(work)
    path.mkdir(exist_ok=True)
    rows = [dict(unitId=s['unitId'], file=s['unitId']+'.wav', start=s['start'], duration=s['duration'],
                 spoken=s['spoken'], ready=bool(s.get('voiceKey'))) for s in shots]
    out = path / '配音清单.json'
    write_json(out, rows)
    return out


def import_folder(work, folder, shots):
    """Decode locally and commit the new text-to-take map only after all clips pass."""
    from .native.takes import container, MAX_BYTES
    from .render import run, tool
    ff = tool()
    if not ff:
        raise ValueError('导入配音需要 FFmpeg。')
    if not folder.is_dir():
        raise ValueError('请指定含逐镜配音文件的目录。')
    names = {r['unitId']:r for r in shots}
    chosen = {}
    for path in folder.iterdir():
        uid = path.stem
        if path.suffix.lower() not in EXTENSIONS or uid not in names:
            continue
        if uid in chosen:
            raise ValueError(f'{uid} 有多个同名录音，请只保留一个。')
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
            raise ValueError(f'{uid} 需要 64 MB 以内的本地录音文件。')
        chosen[uid] = path
    if not chosen:
        raise ValueError('未找到与镜号同名的配音。可先用 --target narration 导出配音清单。')
    out = take_dir(work)
    out.mkdir(exist_ok=True)
    table = load(work)
    with TemporaryDirectory(dir=out) as directory:
        stage = Path(directory)
        for uid, path in chosen.items():
            with path.open('rb') as stream:
                fmt = container(stream.read(32))
            try:
                pcm = run([ff,'-nostdin','-v','error','-protocol_whitelist','file','-f',fmt,'-i',str(path),
                           '-map','0:a:0','-vn','-sn','-dn','-t','61','-ac','1','-ar',str(RATE),'-f','s16le','-'])
            except (RuntimeError, subprocess.TimeoutExpired) as exc:
                raise ValueError(f'{uid} 无法解码，请检查配音或改用 WAV。') from exc
            n = len(pcm) // 2
            if n < RATE//20 or np.abs(np.frombuffer(pcm, '<i2').astype('i4')).max() < 15:
                raise ValueError(f'{uid} 录音过短或没有可听的声音。')
            if n > round(names[uid]['duration'] * RATE):
                raise ValueError(f'{uid} 配音长于该镜头，请去掉首尾空白或延长镜头。原声没有变速或截短。')
            digest = hashlib.sha256(pcm).hexdigest()
            (stage / (digest+'.pcm')).write_bytes(pcm)
            table[key(uid, names[uid]['spoken'])] = digest
        for path in stage.iterdir():
            path.replace(out / path.name)
        write_json(out / 'takes.json', table)
    return table
