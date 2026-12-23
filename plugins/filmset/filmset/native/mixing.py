"""Non-destructive three-stem monitoring and export for native narration projects."""
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from ..project import Conflict
from ..recording import sha
from ..render import digest
from . import music_uploads,takes,voice_repairs
from .media import MOV, verify_master
from .runtime import put_json
from .timeline import HZ, read, shot_code, srt

ACTIONS={'mix-prepare','mix-export'}
GRID=HZ//20
LANES=('music','voice','fx')
LEVELS={'music':(-42,0),'voice':(-36,6),'fx':(-36,6),'duck':(0,12)}
SLUG=r'[a-z][a-z0-9-]{0,30}'
KEY=r'[0-9a-f]{24}'


def library(media):
    if media.work.parent.name=='native':
        return media.work.parent.parent/'music'
    return media.work/'music'


def catalog(media):
    path=library(media)/'catalog.json'
    tracks=read(path)['tracks'] if path.is_file() else []
    ids=set()
    for t in tracks:
        k=t['id']
        if (not re.fullmatch(SLUG,k) or k in ids or k in (*LANES,'none') or t.get('uploaded')
                or re.fullmatch(music_uploads.KEY,k)
                or type(t['samples'])!=int or t['samples']<HZ
                or not re.fullmatch('[a-f0-9]{64}',t['sha256'])):
            raise ValueError('曲库文件无效，请重新导入音乐')
        ids.add(k)
    return tracks+music_uploads.listing(media)


def music_folder(media,track):
    if track and track.get('uploaded'):
        return music_uploads.directory(media,track['id'])
    return library(media)


def playback_grid(media,key):
    """Uploaded songs are per project, independent of immutable timeline snapshots."""
    path,_,_=file_for(media,key,'grid.json')
    grid=read(path)
    for t in music_uploads.listing(media):
        try:
            values=read(music_folder(media,t)/'wave.json')
            if (isinstance(values,list) and len(values)==(t['samples']+GRID-1)//GRID
                    and all(type(v)==int and 0<=v<=255 for v in values)):
                grid['levels'][t['id']]=values
        except (OSError,ValueError):
            continue  # A damaged optional waveform should not hide the other tracks.
    return grid


def configuration(tracks,supplied):
    """Validate an audible mix. Solo is for monitoring only."""
    ids=[t['id'] for t in tracks]
    if not isinstance(supplied,dict) or supplied.get('track') not in ['none',*ids]:
        raise ValueError('请从当前曲库选择背景音乐')
    cfg={'track':supplied['track']}
    for key,(low,high) in LEVELS.items():
        value=supplied.get(key)
        if type(value)!=int or not low<=value<=high:
            raise ValueError('音量或避让幅度超出可调范围')
        cfg[key]=value
    muted=supplied.get('muted')
    if not isinstance(muted,list) or any(k not in LANES for k in muted):
        raise ValueError('音轨静音设置无效')
    cfg['muted']=[k for k in LANES if k in muted]
    if 'music' in muted or cfg['track']=='none':
        cfg.update(track='none',music=-14,duck=0)
        cfg['muted']=[k for k in cfg['muted'] if k!='music']
        if set(cfg['muted'])=={'voice','fx'}:raise ValueError('请至少保留一条可听音轨')
    return cfg


def defaults(track):
    return dict(track=track,music=-14,voice=0,fx=0,duck=6,muted=[])


def root(media):
    return media.work/'mixes'


def session_id(media,edit,tracks):
    # Preserve all v1.0 grids, saved gains and exports when local songs come and go.
    return digest(['mix-1',media.key(edit),[(t['id'],t['sha256']) for t in tracks if not t.get('uploaded')]])


def available(media,edit):
    if not getattr(media.src,'dubbing',None) or edit['attached']:return None
    try:
        tracks=catalog(media)
        draft=takes.Draft(media,edit)
        cuts=[]
        for source,plan in [('current',edit),('draft',draft.candidate() if draft.changes else None)]:
            if plan is None:continue
            key=session_id(media,plan,tracks)
            folder=root(media)/key
            ready=(folder/'grid.json').is_file() and (folder/'picture.mp4').is_file()
            exports=[]
            if ready:
                for p in (folder/'exports').glob('*.json'):
                    if re.fullmatch(KEY,p.stem) and p.with_suffix('.mp4').is_file():
                        row=read(p)
                        if row['session']==key and row['id']==p.stem:exports.append(row)
            cuts.append(dict(key=key,source=source,ready=ready,total=media.src.timeline(plan)['total'],
                             exports=exports))
        return dict(cuts=cuts,tracks=tracks,defaults=defaults(tracks[0]['id'] if tracks else 'none'),
                    uploadLimit=music_uploads.MAX_BYTES)
    except (ValueError,OSError,TypeError,KeyError):
        # A damaged optional library must not prevent editing the film.
        return dict(error='曲库或混音记录无法读取，请检查本地文件')


def file_for(media,key,name):
    """Only fixed filenames from completed mixes or registered local loops are served."""
    if not re.fullmatch(KEY,key):raise ValueError('混音版本无效')
    folder=root(media)/key
    if not (folder/'grid.json').is_file() or folder.resolve()!=media.work/'mixes'/key:
        raise ValueError('请先准备当前版本的三条音轨')
    download=None
    if name in ('voice.f32','fx.f32','picture.mp4','grid.json','captions.srt'):
        mime={'f32':'application/octet-stream','mp4':'video/mp4','json':'application/json',
              'srt':'application/x-subrip'}[name.split('.')[1]]
        if name=='captions.srt':download=media.src.title+'-字幕.srt'
    elif re.fullmatch(KEY+r'\.mp4',name):
        folder=folder/'exports'
        if folder.is_symlink() or folder.resolve()!=media.work/'mixes'/key/'exports':
            raise ValueError('导出目录无效')
        row=read(folder/(name[:-4]+'.json'))
        if row['session']!=key or row['id']!=name[:-4]:raise ValueError('导出版本不匹配')
        download=media.src.title+'-'+row['label']+'.mp4'
        mime='video/mp4'
    elif re.fullmatch(SLUG+r'\.f32',name):
        if re.fullmatch(music_uploads.KEY,name[:-4]):
            folder=music_folder(media,music_uploads.entry(media,name[:-4]))
        elif name[:-4] in [t['id'] for t in catalog(media)]:
            folder=library(media)
        else:raise ValueError('没有该音轨')
        mime='application/octet-stream'
    else:raise ValueError('没有该音轨')
    path=folder/name
    if path.is_symlink() or path.resolve()!=folder/name or not path.is_file():raise ValueError('未找到混音素材')
    return path,mime,download


def execute(media,edit,action,payload,report):
    if action not in ACTIONS:raise ValueError('未知的混音操作')
    if not media.src.dubbing or edit['attached']:raise ValueError('当前工程没有独立旁白')
    tracks=catalog(media)
    if payload.get('source')=='draft':
        draft=takes.Draft(media,edit)
        draft.require(payload)
        if not draft.changes:raise Conflict('配音草稿已改变，请刷新')
        edit=draft.candidate()
    elif payload.get('source')!='current':
        raise ValueError('请选择一个剪辑版本')
    key=session_id(media,edit,tracks)
    if payload.get('key')!=key:raise Conflict('剪辑或曲库已变化，请刷新后再混音')
    if action=='mix-prepare':
        prepare(media,edit,tracks,report)
        return '三轨已对齐，可以试听和导出'
    cfg=configuration(tracks,payload.get('settings'))
    row=export(media,edit,tracks,cfg,report)
    return '已另存「'+row['label']+'」，可下载成片'


def peaks(pcm,rt):
    """Measure one 50 ms cell at a time, keeping long films out of RAM."""
    import numpy as np
    values=[]
    energy=[]
    for start in range(0,len(pcm),GRID*400):
        rt.check()
        x=pcm[start:start+GRID*400]
        if len(x)%GRID:
            x=np.pad(x,((0,GRID-len(x)%GRID), (0,0)))
        x=x.reshape(-1,GRID*x.shape[1])
        values.extend(np.amax(np.abs(x),axis=1))
        energy.extend(np.mean(x*x,axis=1))
    p=np.asarray(values)
    ref=max(.0001,float(p.max()))
    return np.rint(255*(p/ref)**.62).astype(int).tolist(),np.asarray(energy)


def envelope(energy):
    """100 ms look-ahead, short hold across syllables, slow release in pauses."""
    import numpy as np
    db=10*np.log10(1e-15+np.asarray(energy))
    ref=max(-30.,float(np.percentile(db,93)))
    activity=np.clip((db-ref+33)/11,0.,1.)
    hold=np.pad(activity,(6,2))
    activity=np.maximum.reduce([hold[i:i+len(db)] for i in range(9)])
    out=np.empty(len(db))
    prev=0.
    for i,x in enumerate(activity):
        prev=x+(prev-x)*(.22 if x>prev else .92)
        out[i]=prev
    return np.rint(255*out).astype(int).tolist()


def raw(path,channels,samples):
    import numpy as np
    if path.is_symlink() or path.stat().st_size!=samples*channels*4:
        raise ValueError('分轨时长不匹配，请重新准备音轨')
    return np.memmap(path,mode='r',dtype='<f4',shape=(samples,channels))


def prepare(media,edit,tracks,report,*,clean=None,repairs=None):
    """Create a playback snapshot without adopting the draft or moving the live cut."""
    rt=media.rt
    key=session_id(media,edit,tracks)
    dest=root(media)/key
    if (dest/'grid.json').is_file():return dest
    movie=media.assemble(edit,lambda p,s:report(int(p*.55),s))
    table=media.src.timeline(edit)
    voice=media.voice(edit)
    # A picture cache may outlive a regenerated sound-effect stem.
    fx=media.sound(edit,lambda p,s:report(55,s))[0]
    count=round(table['total']*HZ)
    shots=[dict(n=s['n'],code=shot_code(s),start=s['start'],end=s['end'],title=s['title']) for s in table['shots']]
    root(media).mkdir(exist_ok=True)
    with TemporaryDirectory(dir=root(media)) as tmp:
        stage=Path(tmp)/'data'
        stage.mkdir()
        report(57,'分离画面、人声与合成音效')
        rt.ffmpeg(['-i',movie,'-map','0:v:0','-map_chapters','0','-an','-c:v','copy',*MOV,stage/'picture.mp4'],timeout=None)
        for name,src,ch in [('voice',voice,1),('fx',fx,2)]:
            target=stage/(name+'.f32')
            if name=='voice' and clean:
                shutil.copyfile(clean,target)
            elif not src or not src.is_file():
                if name=='voice':raise ValueError('旁白分轨缺失')
                with target.open('wb') as f:f.truncate(count*8)
            else:
                rt.ffmpeg(['-i',src,'-ar',HZ,'-ac',ch,'-c:a','pcm_f32le','-f','f32le',target],timeout=None)
        if not clean:
            report(65,'核对旁白片段，保留匹配的喷麦修复')
            repairs=voice_repairs.reuse(root(media)/'repairs',stage/'voice.f32',shots,rt)
        report(68,'分析旁白停顿，计算音乐避让曲线')
        voice_peaks,energy=peaks(raw(stage/'voice.f32',1,count),rt)
        fx_peaks,_=peaks(raw(stage/'fx.f32',2,count),rt)
        levels=dict(voice=voice_peaks,fx=fx_peaks)
        for i,t in enumerate(t for t in tracks if not t.get('uploaded')):
            report(78+int(18*i/len(tracks)),'核对音乐 · '+t['title'])
            path=library(media)/(t['id']+'.f32')
            if sha(path)!=t['sha256']:raise ValueError('背景音乐已改变，请核对曲库')
            levels[t['id']]=peaks(raw(path,2,t['samples']),rt)[0]
        grid=dict(key=key,samples=count,rate=HZ,step=GRID,levels=levels,duck=envelope(energy),
                  shots=shots,cues=table['cues'],repairs=repairs or [])
        (stage/'captions.srt').write_text(srt(table['cues']),encoding='utf-8-sig')
        put_json(stage/'grid.json',grid)
        rt.check()
        stage.replace(dest)
    return dest


def gain_curve(grid,depth):
    """Linear interpolation between these 50 ms gains is shared with Web Audio."""
    import numpy as np
    length=grid['samples']/HZ
    times=np.minimum(np.arange(len(grid['duck'])+1)*GRID/HZ,length)
    duck=np.asarray(grid['duck']+[grid['duck'][-1]])/255
    fade=np.minimum(times/min(2.8,length*.25),(length-times)/min(5.,length*.25))
    fade=np.sin(.5*np.pi*np.clip(fade,0,1))**2
    return fade*10**(-depth*duck/20)


def mix_blocks(folder,tracks_dir,grid,track,cfg):
    """Use the same clock for all three stems, independent of encoder frame sizes."""
    import numpy as np
    n=grid['samples']
    voice=raw(folder/'voice.f32',1,n)
    fx=raw(folder/'fx.f32',2,n)
    gains={k:0. if k in cfg['muted'] else 10**(cfg[k]/20) for k in LANES}
    if track:
        bed=raw(tracks_dir/(track['id']+'.f32'),2,track['samples'])
        curve=gain_curve(grid,cfg['duck'] if gains['voice'] else 0)
        phase=np.arange(GRID,dtype=np.float32).reshape(1,-1)/GRID
    for first in range(0,n,GRID*80):
        last=min(n,first+GRID*80)
        result=fx[first:last]*gains['fx']+voice[first:last]*gains['voice']
        if track:
            x=curve[first//GRID:(last+GRID-1)//GRID+1]
            g=(x[:-1,None]+np.diff(x)[:,None]*phase).ravel()[:last-first]
            if last==n and n%GRID:
                g[-(n%GRID):]=np.linspace(x[-2],x[-1],n%GRID,endpoint=False)
            i=first
            while i<last:
                restart=track.get('loopStart',0)
                j=i if i<len(bed) else restart+(i-len(bed))%(len(bed)-restart)
                end=i+min(last-i,len(bed)-j)
                result[i-first:end-first]+=bed[j:j+end-i]*(g[i-first:end-first,None]*gains['music'])
                i=end
        yield first,result.astype('<f4',copy=False)


def credit(track):
    if not track:return ''
    if track.get('uploaded'):return ''
    if track.get('studioScore') is True:
        return f"Music: {track['title']} · AI-generated instrumental for Film Set."
    if track.get('generated') is True:
        return f"Music: {track['title']} — {track['artist']} · generated locally for the Film Set practice project."
    return (f"Music: {track['title']} — {track['artist']} · {track['source']} "
            f"({track['license']}, {track['licenseUrl']}) · {track['trackUrl']} "
            "· CC BY 4.0 https://creativecommons.org/licenses/by/4.0/ "
            "· Edited, looped, equalized and mixed under narration.")


def export(media,edit,tracks,settings,report):
    cfg=configuration(tracks,settings)
    key=session_id(media,edit,tracks)
    folder=root(media)/key
    if not (folder/'grid.json').is_file():raise Conflict('请先准备此版的三条音轨')
    grid=read(folder/'grid.json')
    table=media.src.timeline(edit)
    if grid['key']!=key or grid['samples']!=round(table['total']*HZ):
        raise Conflict('混音与影片的时间轴不符，请重新准备')
    rt=media.rt
    track=next((t for t in tracks if t['id']==cfg['track']),None)
    label=track['title'] if track else '无背景音乐'
    if cfg!=configuration(tracks,defaults(cfg['track'])):label+=' · 自定混音'
    uid=digest([key,cfg])
    out=folder/'exports'
    out.mkdir(exist_ok=True)
    final=out/(uid+'.mp4')
    meta=out/(uid+'.json')
    if meta.is_file() and final.is_file():return read(meta)
    row=dict(id=uid,label=label,settings=cfg,session=key,credit=credit(track))
    report(2,'核对分轨与音乐版本')
    tracks_dir=music_folder(media,track)
    if track and sha(tracks_dir/(track['id']+'.f32'))!=track['sha256']:
        raise ValueError('曲库中的音频与预览不一致')
    with TemporaryDirectory(dir=folder) as tmp:
        tmp=Path(tmp)
        audio=tmp/'mix.f32'
        with audio.open('wb') as file:
            progress=-1
            for index,block in mix_blocks(folder,tracks_dir,grid,track,cfg):
                rt.check()
                block.tofile(file)
                p=4+index*43//grid['samples']
                if p!=progress:
                    progress=p
                    report(p,'按播放时间混合人声、音乐与音效')
        if audio.stat().st_size!=grid['samples']*8:raise ValueError('混音长度有误')
        movie=tmp/'out.mp4'
        report(48,'编码立体声，复用原画面和章节')
        log=tmp/'clock'
        def tick():
            if not log.exists():return
            times=re.findall(r'out_time_us=(\d+)',log.read_text(encoding='ascii',errors='ignore'))
            if times:
                p=min(99,int(times[-1])*HZ//(10000*grid['samples']))
                report(48+int(.48*p),f'编码立体声 · {p}%')
        tags=['-metadata','comment='+row['credit']] if track else []
        audio_label='自备配乐' if track and track.get('uploaded') else label
        rt.ffmpeg(['-progress',log,'-i',folder/'picture.mp4','-f','f32le','-ar',HZ,'-ac',2,'-i',audio,
                   '-map','0:v:0','-map','1:a:0','-map_metadata','0','-map_chapters','0','-c:v','copy',
                   '-af',f"alimiter=limit=0.822:attack=5:release=85:level=false:latency=true,atrim=end_sample={grid['samples']}",
                   '-c:a','aac','-b:a','256k','-ar',HZ,'-metadata:s:a:0','language=zho',
                   '-metadata:s:a:0','handler_name=中文旁白 · '+audio_label,*tags,*MOV,movie],timeout=None,tick=tick)
        report(97,'核对帧数、采样数、颜色与章节')
        verify_master(rt.info(movie),table)
        rt.check()
        movie.replace(final)
        put_json(meta,row)
    return row
