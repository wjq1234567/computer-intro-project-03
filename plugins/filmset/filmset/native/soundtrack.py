"""Sample-accurate dialogue and score edits. Never cut a compressed AAC packet."""
import math
from pathlib import Path
import tempfile
import threading

from .runtime import put_json
from .timeline import HZ,read,text


def join_graph(cut):
    point=round(cut*HZ)
    return ('[0:a]asplit=2[l][r];'
            f'[l]atrim=end_sample={point},asetpts=PTS-STARTPTS[a];'
            f'[r]atrim=start_sample={point},asetpts=PTS-STARTPTS[b];'
            '[1:a]asetpts=PTS-STARTPTS[m];'
            '[a][m][b]concat=n=3:v=0:a=1[out]')


def event_list(source,attached):
    lines=[]
    cut=source.cut-source.lead
    if source.events.is_file():
        for line in text(source.events).splitlines():
            if not line.strip(): continue
            start,data=line.split('\t',1)
            t=float(start)
            if attached and round(t*HZ)>=round(cut*HZ): t+=source.length
            lines.append((t,data))
    return lines


def mix_graph(samples):
    return ('[0:a]pan=stereo|c0=c0|c1=c0[v];'
            '[v][1:a]amix=inputs=2:duration=first:normalize=0,'
            f'alimiter=limit=0.827:attack=5:release=90:level=false:latency=true,atrim=end_sample={samples}[a]')


def check_sound(stream,samples,channels,codec):
    if (stream['time_base']!='1/48000' or int(stream['duration_ts'])!=samples or
            stream['channels']!=channels or stream['codec_name']!=codec or int(stream['sample_rate'])!=HZ):
        raise ValueError(f'音频格式或长度异常，预期 {channels} 声道 / {samples} 个采样点 / {codec}')


def voice_region(timeline,row,cue_index=None):
    """Use the exact interval shown by the in-shot waveform, including a cut."""
    start=row['voice']['first']
    count=row['voice']['samples']
    if cue_index is None: return start,count
    cue=next((q for q in timeline['cues'] if q['n']==row['n'] and q['k']==cue_index),None)
    if not cue: raise ValueError('找不到该镜头的字幕')
    first=round(cue['a']*HZ)
    end=min(start+count,round(cue['b']*HZ))
    if first<0 or first>=end or end>timeline['dubbing']['samples']:
        raise ValueError('这条字幕没有可试听的音频')
    return first,end-first


def levels(raw):
    # The short insert is a little-endian float32 stereo bed. Measure it before mux.
    import array
    import sys
    values=array.array('f')
    values.frombytes(raw.read_bytes())
    if sys.byteorder!='little': values.byteswap()
    peak=max(map(abs,values))
    rms=math.sqrt(sum(x*x for x in values)/len(values))
    if not 0<rms<=peak<1: raise ValueError('补段配乐电平异常')
    return tuple(round(20*math.log10(v),1) for v in (peak,rms))


class Soundtrack:
    def __init__(self,runtime):
        self.rt=runtime
        self.src=runtime.src
        self.audio=runtime.work/'audio'
        self.audio.mkdir(exist_ok=True)
        self.voice=self.audio/'joined.m4a'
        self.stem=self.audio/'score.flac'
        self.mix=self.audio/'mix.m4a'
        self.listen=self.audio/'insert.wav'
        self.manifest=self.audio/'sound.json'
        self.audition_lock=threading.Lock()

    def clip(self,n,track='voice',cue=None,*,edited=None,timeline=None):
        """Produce a local, seekable WAV for an allow-listed shot, with no AAC splice."""
        src=self.src
        if not getattr(src,'dubbing',None) or n not in src.original:
            raise ValueError('没有该镜的配音')
        paths={'voice':src.voice,'score':src.score,'mix':src.mix}
        if track not in paths or paths[track] not in src.hashes:
            raise ValueError('没有该音轨')
        table=timeline or src.base
        row=next(r for r in table['shots'] if r['n']==n)
        first,frames=voice_region(table,row,cue)
        path=edited or paths[track]
        depth=src.dubbing['depth'] if track=='voice' else 16
        channels=1 if track=='voice' else 2
        name=f'{track}-{n}-{first}-{frames}.wav'
        if path!=paths[track]:
            name=path.parent.name+'-'+path.stem+'-'+name
        dst=self.audio/name
        with self.audition_lock:
            if dst.is_file(): return dst
            src.check_inputs()
            with tempfile.TemporaryDirectory(dir=self.audio) as tmp:
                stage=Path(tmp)/name
                # Seek near the cut, then trim in samples. Leave one second of
                # decoder preroll so that AAC, FLAC and ALAC have the same clock.
                before=max(first//HZ-1,0)
                offset=first-before*HZ
                args=['-ss',before,'-i',path,'-map','0:a:0','-map_metadata','-1',
                      '-af',f'atrim=start_sample={offset}:end_sample={offset+frames},asetpts=PTS-STARTPTS',
                      '-ar',HZ,'-ac',channels,'-c:a',f'pcm_s{depth}le',stage]
                self.rt.ffmpeg(args)
                # 24-bit WAVE_FORMAT_EXTENSIBLE requires ffprobe on Python 3.11.
                stream=self.rt.info(stage)['streams'][0]
                check_sound(stream,frames,channels,f'pcm_s{depth}le')
                stage.replace(dst)
        return dst

    def events(self,attached):
        lines=event_list(self.src,attached)
        if attached and self.manifest.is_file():
            record=read(self.manifest)
            if record['bed']:
                lines.append((self.src.cut-self.src.lead,record['bed']))
        return ''.join(f'{at:08.3f}\t{data}\n' for at,data in sorted(lines))

    def prepare(self,attached,report=lambda *args:None):
        src=self.src
        if not attached: return src.mix
        if all(p.is_file() for p in (self.manifest,self.voice,self.stem,self.mix)):
            return self.mix
        if not src.extra: raise ValueError('该工程没有补段')
        src.check_inputs()
        samples=round(src.inserted['total']*HZ)
        original=round(src.base['total']*HZ)
        added=samples-original
        check=lambda f,*args:check_sound(self.rt.info(f)['streams'][0],*args)
        check(src.voice,original,1,'alac')
        check(src.extra_voice,added,1,'alac')
        check(src.score,original,2,'flac')
        ff=self.rt.ffmpeg
        with tempfile.TemporaryDirectory(dir=self.audio) as tmp:
            out=Path(tmp)
            voice,stem,mix=[out/p.name for p in (self.voice,self.stem,self.mix)]
            report(64,'按采样点接回原始旁白')
            ff(['-i',src.voice,'-i',src.extra_voice,'-filter_complex',join_graph(src.cut),'-map','[out]',
                '-c:a','alac','-sample_fmt','s32p','-movie_timescale',HZ,'-movflags','+faststart',voice])
            check(voice,samples,1,'alac')
            report(71,'连接配乐，保留片尾提前起音')
            bed=None
            title=src.config['insert'].get('score')
            if title:
                self.rt.score(out)
                raw=out/'insert.f32'
                peak,rms=levels(raw)
                bed=f'{title}\t{src.length:.3f}\t{peak:.1f}\t{rms:.1f}'
                inp=['-f','f32le','-ar',HZ,'-ac',2,'-i',raw]
            else:
                inp=['-f','lavfi','-i',f'anullsrc=r={HZ}:cl=stereo:d={src.length}']
            ff(['-i',src.score,*inp,'-filter_complex',join_graph(src.cut-src.lead),'-map','[out]',
                '-c:a','flac','-sample_fmt','s32','-bits_per_raw_sample',24,stem])
            check(stem,samples,2,'flac')
            report(78,'沿用原工程的立体声混音和限幅')
            ff(['-i',voice,'-i',stem,'-filter_complex',mix_graph(samples),'-map','[a]',
                '-ar',HZ,'-c:a','aac','-b:a','256k','-movie_timescale',HZ,'-movflags','+faststart',mix])
            check(mix,samples,2,'aac')
            self.rt.check()
            for path in (voice,stem,mix): path.replace(self.audio/path.name)
            put_json(self.manifest,dict(original=original,added=added,samples=samples,
                cut=round(src.cut*HZ),musicCut=round((src.cut-src.lead)*HZ),bed=bed))
        return self.mix

    def audition(self):
        if not self.listen.is_file():
            with tempfile.TemporaryDirectory(dir=self.audio) as tmp:
                dst=Path(tmp)/self.listen.name
                self.rt.ffmpeg(['-i',self.src.extra_voice,'-c:a','pcm_s16le',dst])
                dst.replace(self.listen)
        return self.listen
