"""Rebuild the three local mixer presets from their unmodified, licensed MP3s.

This optional, offline step is only needed for a new workspace without music/.
It does not modify a running project or replace an existing library.
"""
import argparse
import math
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from ..recording import sha
from ..render import FLAGS,tool
from .runtime import put_json
from .timeline import HZ

ALBUM='MINIMAL AMBIENT BOUNCE'
SOURCE='https://loyaltyfreakmusic.com/music/minimal-ambient-bounce/'
# Title, display style, description, original duration, loop points in decoded
# stereo frames at 48 kHz, and hash of the original file from the author's ZIP.
PRESETS=[
    ('Old Key','暖调键盘','疏朗的琴键和轻鼓点',157.85,1276800,5577600,
     '8e770b8f5e82dde7391be3cae194ed4d79ce17c552230ea9edef14ab1c24265b'),
    ('Static Shoes','电子脉冲','轻柔的律动和铺开的和声',233.04,1516800,8426126,
     '33f3d0d5eb39b53a974853289cba75805e735c1af7e70b3f82d5f9d952236c87'),
    ('Lag','空间合成器','舒展的长音和更深的低音',269.80,2169600,10279663,
     'b70e1dedc99a5f33badb86bfbd87d96a63d80333fc65b3ff54bc495bb4363120')]
EQ=('highpass=f=75:p=2,equalizer=f=260:t=q:w=0.85:g=-1.8,'
    'equalizer=f=2150:t=q:w=0.68:g=-3.6,lowpass=f=12600')


def loudness(ff,raw):
    args=[ff,'-hide_banner','-nostdin','-nostats','-f','f32le','-ar',str(HZ),'-ac','2','-i',raw,
          '-af','ebur128=peak=true:framelog=verbose','-f','null','-']
    log=subprocess.run(args,check=True,stderr=subprocess.PIPE,creationflags=FLAGS).stderr
    summary=log.decode('utf8','replace').split('Summary:')[-1]
    return [float(re.search(re.escape(s)+r'\s*(-?[.0-9]+)',summary)[1]) for s in ('I:','Peak:','LRA:')]


def loop_pcm(pcm,start,end,length):
    """Use matched phrases, compensating for correlation during the 8 s overlap."""
    import numpy as np
    from scipy.ndimage import gaussian_filter1d

    left=pcm[start:start+length]
    right=pcm[end:end+length]
    if not length<end-start or len(right)!=length:raise ValueError('循环点超出原曲长度')
    t=np.linspace(0,np.pi*.5,length,dtype='f4')[:,None]
    corr=float(np.mean(left*right))/math.sqrt(float(np.mean(left*left)*np.mean(right*right)))
    blend=(np.cos(t)*right+np.sin(t)*left)/np.sqrt(np.maximum(.5,1+corr*np.sin(2*t)))
    loop=np.concatenate([pcm[start+length:end],blend])
    # Level long swells gently. Use circular smoothing to keep the seam continuous.
    step=HZ//20
    idx=np.arange(0,len(loop),step)
    energy=np.add.reduceat(np.mean(loop**2,axis=1),idx)/step
    db=10*np.log10(gaussian_filter1d(energy,16,mode='wrap')+1e-10)
    adj=np.clip(.54*(np.percentile(db,56)-db),-4.,4.)
    adj=gaussian_filter1d(adj,15,mode='wrap')
    for i in range(0,len(loop),HZ*10):
        last=min(i+HZ*10,len(loop))
        gain=np.interp(np.arange(i,last),idx+step//2,adj,period=len(loop))
        loop[i:last]*=np.asarray(10**(gain/20),dtype='f4')[:,None]
    return loop


def preset(ff,original,tmp,dest,entry):
    import numpy as np
    title,style,note,duration,start,end,expected=entry
    key=title.lower().replace(' ','-')
    path=dest/(key+'.f32')
    decoded=tmp/'song.pcm'
    subprocess.run([ff,'-y','-v','error','-nostdin','-i',original,'-af',EQ,'-ar',str(HZ),
                    '-ac','2','-f','f32le',decoded],creationflags=FLAGS,check=True)
    pcm=np.memmap(decoded,dtype='<f4',mode='r').reshape(-1,2)
    loop=loop_pcm(pcm,start,end,HZ*8)
    del pcm
    loop.astype('<f4',copy=False).tofile(path)
    loop*=10**((-16.7-loudness(ff,path)[0])/20)
    high=abs(loop)>.78
    loop[high]=np.sign(loop[high])*(.78+.16*np.tanh((abs(loop[high])-.78)/.16))
    loop.astype('<f4',copy=False).tofile(path)
    measured,peak,span=loudness(ff,path)
    return dict(id=key,title=title,artist='Loyalty Freak Music',album=ALBUM,style=style,note=note,
                samples=len(loop),seconds=duration,sha256=sha(path),license='CC0 1.0',
                licenseUrl='https://creativecommons.org/publicdomain/zero/1.0/',source=SOURCE,
                trackUrl='https://chezmonplaisir.bandcamp.com/track/'+key,originalHash=expected,
                start=start,end=end,crossfade=HZ*8,measured=measured,peak=peak,range=span)


def install(songs,workspace):
    destination=workspace/'music'
    if destination.exists():raise ValueError('该工作区已有曲库，未覆盖任何文件')
    originals={sha(f):f for f in songs.glob('*.mp3') if f.is_file()}
    missing=[p[0] for p in PRESETS if p[-1] not in originals]
    if missing:raise ValueError('缺少作者原版 MP3 或内容已改变，请核对 '+'、'.join(missing))
    ff=tool()
    if not ff:raise ValueError('请先配置 FFmpeg')
    workspace.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(dir=workspace) as folder:
        tmp=Path(folder)
        stage=tmp/'library'
        stage.mkdir()
        tracks=[]
        for p in PRESETS:
            print('准备 '+p[0],flush=True)
            tracks.append(preset(ff,originals[p[-1]],tmp,stage,p))
        put_json(stage/'catalog.json',dict(tracks=tracks))
        stage.rename(destination)
    return destination


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='从作者官网下载的三个 MP3 准备本地曲库，详情见 manual/原生工程.md')
    parser.add_argument('songs',type=Path,help='三首原曲所在目录')
    parser.add_argument('--workspace',type=Path,default=Path('workspace'))
    args=parser.parse_args()
    try:print(install(args.songs,args.workspace))
    except (OSError,ImportError,ValueError,subprocess.CalledProcessError) as exc:parser.error(str(exc))
