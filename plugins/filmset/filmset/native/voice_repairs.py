"""Retain verified local de-pop edits when pauses or picture timings change.

Only the short original and repaired windows are stored. A new recording never
inherits an edit by time alone, even if it has exactly the same duration.
"""
from mmap import mmap
from pathlib import Path
from tempfile import TemporaryDirectory

from ..recording import sha
from .runtime import put_json
from .timeline import HZ,read


def save(folder,source,clean,windows):
    """Write an immutable collection of paired snippets from a verified edit."""
    if source.stat().st_size!=clean.stat().st_size:
        raise ValueError('修复不能改变旁白时长')
    folder.parent.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(dir=folder.parent) as tmp:
        stage=Path(tmp)/'data'
        stage.mkdir()
        raw=stage/'pairs.f32'
        with source.open('rb') as old, clean.open('rb') as new, raw.open('wb') as out:
            cursor=0
            for row in windows:
                a,b=row['a'],row['b']
                if not cursor<=a<b<=source.stat().st_size//4 or not a/HZ<=row['at']<=b/HZ:
                    raise ValueError('喷麦修复区间无效或重叠')
                for f in (old,new):
                    f.seek(a*4)
                    out.write(f.read((b-a)*4))
                cursor=b
        put_json(stage/'index.json',dict(sha256=sha(raw),windows=windows))
        stage.replace(folder)


def reuse(folder,voice,shots,rt):
    """Patch a *new* private mix stem only for a unique bit-exact match in the same shot."""
    if not (folder/'index.json').is_file():return []
    data=read(folder/'index.json')
    raw=folder/'pairs.f32'
    if raw.is_symlink() or sha(raw)!=data['sha256']:
        raise ValueError('局部修复素材不完整，请检查混音目录')
    bounds={s['code']:(round(s['start']*HZ)*4,round(s['end']*HZ)*4) for s in shots}
    repaired=[]
    with raw.open('rb') as pairs,voice.open('r+b') as f,mmap(f.fileno(),0) as stem:
        for row in data['windows']:
            rt.check()
            size=(row['b']-row['a'])*4
            before,after=pairs.read(size),pairs.read(size)
            if size<=0 or len(after)!=size:raise ValueError('局部修复片段无效')
            if row['shot'] not in bounds:continue
            lo,hi=bounds[row['shot']]
            start=stem.find(before,lo,hi)
            if start<0 or start%4 or stem.find(before,start+1,hi)>=0:continue
            stem[start:start+size]=after
            delta=start//4-row['a']
            repaired.append(dict(row,a=start//4,b=(start+size)//4,at=row['at']+delta/HZ))
    return sorted(repaired,key=lambda row:row['a'])
