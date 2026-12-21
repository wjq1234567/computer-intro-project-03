"""Offline checks for the three-track desk, using only synthetic stems."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
import shutil
import tempfile
import threading
import unittest
import wave

import numpy as np

from filmset.native import mixing,music_library,voice_repairs
from filmset.native.media import MOV
from filmset.native.project import NativeProject
from filmset.native.runtime import Runtime,put_json
from filmset.native.timeline import HZ,read
from filmset.project import Conflict
from filmset.recording import sha
from filmset.render import digest

GRID=mixing.GRID


class Mixing(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name).resolve()
        self.lib=self.root/'music'
        self.lib.mkdir()
        self.work=self.root/'native'/'synthetic'
        self.work.mkdir(parents=True)
        self.rt=SimpleNamespace(check=lambda:None)
        self.track=dict(id='demo',title='测试',artist='Tester',style='合成器',license='CC0 1.0',
                        licenseUrl='https://example.test/cc0',trackUrl='https://example.test/music',
                        source='https://example.test',seconds=1,samples=HZ+57)
        t=np.arange(self.track['samples'])/HZ
        self.bed=(np.stack([np.cos(300*t),np.sin(500*t)],axis=1)*.12).astype('<f4')
        file=self.lib/'demo.f32'
        self.bed.tofile(file)
        self.track['sha256']=sha(file)
        self.tracks=[self.track]
        put_json(self.lib/'catalog.json',dict(tracks=self.tracks))
        self.table=dict(total=46/30,shots=[dict(n=1,code='05',start=0,end=46/30,part=1,group='测试',title='分镜一')],
                        cues=[dict(a=.1,b=.5,n=1,k=0,text='测试旁白')])
        self.src=SimpleNamespace(dubbing={'rate':HZ},title='试音',identity='fixture',build=self.root,
                                 timeline=lambda edit:self.table)
        self.media=SimpleNamespace(src=self.src,work=self.work,key=digest,rt=self.rt,
                                   audio=SimpleNamespace(audio=self.work/'audio'))
        self.edit=dict(attached=False,edits={})
        self.key=mixing.session_id(self.media,self.edit,self.tracks)
        self.folder=mixing.root(self.media)/self.key
        self.folder.mkdir(parents=True)
        self.payload=dict(source='current',key=self.key)
        self.report=lambda *args:None

    def test_levels_registration_and_silent_guard(self):
        cfg=mixing.defaults('demo')
        self.assertEqual(mixing.catalog(self.media),self.tracks)
        for problem in [dict(track='../test'),dict(duck=18),dict(fx=-37),dict(music=True),
                        dict(music=2),dict(voice=7),dict(muted=['unknown']),dict(muted='fx'),
                        dict(muted=['music','voice','fx']),dict(track='none',muted=['fx','voice'])]:
            with self.subTest(problem=problem),self.assertRaises(ValueError):
                mixing.configuration(self.tracks,dict(cfg,**problem))
        off=mixing.configuration(self.tracks,mixing.defaults('none'))
        self.assertEqual(off,mixing.configuration(self.tracks,dict(cfg,muted=['music'],music=-27,duck=9)))
        self.assertEqual(mixing.configuration(self.tracks,dict(cfg,solo='voice')),cfg)
        for k in ('fx','..','none','a/b','AUX',''):
            put_json(self.lib/'catalog.json',dict(tracks=[dict(self.track,id=k)]))
            with self.assertRaises(ValueError):mixing.catalog(self.media)
            self.assertIn('error',mixing.available(self.media,self.edit))

    def test_signal_lookahead_hold_release_and_sparse_fx(self):
        speech=np.zeros((110*GRID+10,1),dtype='<f4')
        speech[15*GRID:24*GRID]=.2
        peaks,energies=mixing.peaks(speech,self.rt)
        self.assertEqual(len(peaks),111)
        self.assertEqual(peaks[14:16],[0,255])
        duck=mixing.envelope(energies)
        self.assertEqual(duck[12],0)
        self.assertGreater(duck[13],150)
        self.assertEqual(duck[20],255)
        self.assertEqual(duck[29],255)
        self.assertLess(duck[31],duck[30])
        self.assertLess(duck[100],3)
        self.assertEqual(mixing.envelope(np.zeros(70)),[0]*70)
        levels,_=mixing.peaks(np.array([[0.,-.7]]),self.rt)
        self.assertEqual(levels,[255])

    def test_library_setup_checks_sources_before_writing_and_never_overwrites(self):
        self.assertEqual([x[0] for x in music_library.PRESETS],['Old Key','Static Shoes','Lag'])
        before=(self.lib/'catalog.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'未覆盖'):
            music_library.install(self.root,self.root)
        self.assertEqual((self.lib/'catalog.json').read_bytes(),before)
        with self.assertRaisesRegex(ValueError,'缺少'):
            music_library.install(self.root,self.root/'different')
        self.assertFalse((self.root/'different').exists())
        for i in range(3):(self.root/f'test-{i}.mp3').write_bytes(bytes([i]))
        presets=[(*row[:-1],sha(self.root/f'test-{i}.mp3')) for i,row in enumerate(music_library.PRESETS)]
        with patch.object(music_library,'PRESETS',presets),patch.object(music_library,'tool',return_value='ffmpeg'),\
             patch.object(music_library,'preset',side_effect=ValueError('interrupted')):
            with self.assertRaisesRegex(ValueError,'interrupted'):
                music_library.install(self.root,self.root/'different')
        self.assertFalse((self.root/'different/music').exists())

    def test_loop_and_mix_follow_one_sample_clock(self):
        n=HZ*9+817
        self.voice=np.full((n,1),.07,dtype='<f4')
        fx=np.full((n,2),[.02,-.03],dtype='<f4')
        self.voice.tofile(self.folder/'voice.f32')
        fx.tofile(self.folder/'fx.f32')
        grid=dict(samples=n,duck=[255]*((n+GRID-1)//GRID))
        def hear(**values):
            cfg=mixing.configuration(self.tracks,dict(mixing.defaults('demo'),**values))
            bed=self.track if cfg['track']=='demo' else None
            out=list(mixing.mix_blocks(self.folder,self.lib,grid,bed,cfg))
            self.assertEqual([a for a,x in out],[0,4*HZ,8*HZ])
            result=np.concatenate([x for a,x in out])
            self.assertEqual(result.shape,(n,2))
            return result
        voice_fx=hear(track='none')
        np.testing.assert_array_equal(voice_fx,self.voice+fx)
        np.testing.assert_array_equal(hear(muted=['music','voice']),fx)
        loop=self.bed[np.arange(n)%len(self.bed)]
        # No speech attenuation if the dialogue stem is muted, even with an active detector.
        only=hear(muted=['voice','fx'],music=0)
        np.testing.assert_allclose(only[3*HZ:6*HZ],loop[3*HZ:6*HZ],atol=1e-6)
        self.assertAlmostEqual(float(only[0,0]),0.)
        self.assertLess(abs(float(only[-1,0])),1e-6)
        score=hear(music=-14,duck=6)
        np.testing.assert_allclose(score,voice_fx+only*.1,atol=1e-6)
        np.testing.assert_allclose(hear(music=-14,duck=0),voice_fx+only*10**(-.7),atol=1e-6)
        np.testing.assert_allclose(hear(track='none',fx=-6,voice=3),self.voice*10**.15+fx*10**(-.3),atol=1e-6)

    def test_draft_staleness_and_non_committing_jobs(self):
        draft=mixing.takes.Draft(self.media,self.edit)
        put_json(draft.file,{'1:pause':5})
        preview=mixing.available(self.media,self.edit)
        self.assertEqual([c['source'] for c in preview['cuts']],['current','draft'])
        a,b=preview['cuts']
        self.assertNotEqual(a['key'],b['key'])
        for wrong in [dict(source='draft',key=b['key'],draft=draft.token),dict(source='current',key=b['key'])]:
            with self.assertRaises(Conflict):
                mixing.execute(self.media,self.edit,'mix-prepare',wrong,self.report)
        project=NativeProject.__new__(NativeProject)
        project.media=self.media
        project.stop=threading.Event()
        project.lock=threading.RLock()
        project.commit=Mock(side_effect=AssertionError('must not commit'))
        project.src=self.src
        data=dict(current='one',history=[dict(id='one',plan=self.edit)])
        original=draft.file.read_bytes()
        new=mixing.takes.Draft(self.media,self.edit)
        payload=dict(source='draft',key=b['key'],draft=new.token,settings=mixing.defaults('none'))
        with patch.object(mixing,'prepare') as prep,patch.object(mixing,'export',return_value={'label':'无背景音乐'}) as out:
            for action in ('mix-prepare','mix-export'):
                project._launch(data,action,payload)
                project.worker.join(3)
                self.assertEqual(project.job['phase'],'done',project.job)
            self.assertEqual(prep.call_args.args[1],new.candidate())
            self.assertEqual(out.call_args.args[1],new.candidate())
        project.commit.assert_not_called()
        self.assertEqual(original,draft.file.read_bytes())

    def test_fixed_file_routes(self):
        with self.assertRaises(ValueError):mixing.file_for(self.media,self.key,'demo.f32')
        put_json(self.folder/'grid.json',{'key':self.key})
        path,mime,filename=mixing.file_for(self.media,self.key,'demo.f32')
        self.assertEqual((path,mime,filename),(self.lib/'demo.f32','application/octet-stream',None))
        for n in ('../catalog.json','catalog.json','demo.wav','alien.f32','file.py','../voice.f32'):
            with self.assertRaises(ValueError):mixing.file_for(self.media,self.key,n)
        with self.assertRaises(ValueError):mixing.file_for(self.media,'../'+self.key,'grid.json')
        with self.assertRaises(ValueError):mixing.raw(self.lib/'demo.f32',2,HZ)

    def test_repair_reuse_needs_unique_matching_audio_in_correct_shot(self):
        n=HZ
        speech=np.arange(n,dtype='<f4')/HZ
        clean=speech.copy()
        clean[3000:4400]*=.7
        before=self.root/'old.f32'
        after=self.root/'new.f32'
        speech.tofile(before)
        clean.tofile(after)
        spot=dict(a=3000,b=4400,shot='05',at=3800/HZ)
        folder=self.root/'patches'
        voice_repairs.save(folder,before,after,[spot])
        def repair(pcm,code='05'):
            temp=self.root/'temp.f32'
            pcm.tofile(temp)
            shots=[dict(code=code,start=0,end=len(pcm)/HZ)]
            rows=voice_repairs.reuse(folder,temp,shots,self.rt)
            return rows,np.fromfile(temp,dtype='<f4')
        found,y=repair(np.pad(speech,(1600,0)))
        np.testing.assert_array_equal(y,np.pad(clean,(1600,0)))
        self.assertEqual(found[0]['a'],4600)
        self.assertAlmostEqual(found[0]['at'],5400/HZ)
        rerecord=speech.copy()
        rerecord[3041]=.4
        for signal,code in ((rerecord,'05'),(np.tile(speech,2),'05'),(speech,'06')):
            rows,out=repair(signal,code)
            self.assertEqual(rows,[])
            np.testing.assert_array_equal(out,signal)
        self.assertEqual(before.read_bytes(),speech.tobytes())
        (folder/'pairs.f32').write_bytes(b'bad data')
        with self.assertRaises(ValueError):repair(speech)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'needs FFmpeg')
    def test_real_mp4_export_duration_chapters_and_download(self):
        rt=Runtime(self.work,self.src)
        self.media.rt=rt
        meta=self.root/'in.ffmeta'
        meta.write_text(';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1533\ntitle=测试\n',encoding='utf8')
        movie=self.root/'in.mp4'
        rt.ffmpeg(['-f','lavfi','-i','color=black:s=2560x1440:r=30','-i',meta,'-map','0:v',
                   '-map_chapters','1','-frames:v',46,'-c:v','libx264','-threads',2,'-preset','ultrafast',
                   '-pix_fmt','yuv420p','-x264-params','colorprim=bt709:transfer=bt709:colormatrix=bt709',
                   '-color_primaries','bt709','-colorspace','bt709','-color_trc','bt709',*MOV,movie])
        voice=self.root/'vo.wav'
        with wave.open(str(voice),'wb') as w:
            w.setparams((1,2,HZ,0,'NONE','none'))
            w.writeframes((np.sin(np.arange(46*1600)*.11)*5700).astype('<i2').tobytes())
        self.media.assemble=lambda *args:movie
        self.media.voice=lambda edit:voice
        self.media.sound=lambda *args,**kw:(None,None)
        self.folder.rmdir()
        mixing.execute(self.media,self.edit,'mix-prepare',self.payload,self.report)
        self.assertTrue(mixing.available(self.media,self.edit)['cuts'][0]['ready'])
        self.assertEqual((self.folder/'fx.f32').read_bytes(),bytes(46*1600*8))
        cfg=dict(mixing.defaults('demo'),music=-17,voice=-2,duck=9,muted=['fx'])
        mixing.execute(self.media,self.edit,'mix-export',dict(self.payload,settings=cfg),self.report)
        row=mixing.available(self.media,self.edit)['cuts'][0]['exports'][0]
        self.assertEqual(row['settings'],cfg)
        p,mime,title=mixing.file_for(self.media,self.key,row['id']+'.mp4')
        self.assertEqual(mime,'video/mp4')
        self.assertIn('自定混音',title)
        mixing.verify_master(rt.info(p),self.table)
        with patch.object(rt,'ffmpeg',side_effect=AssertionError('a matching export is immutable')):
            self.assertEqual(row,mixing.export(self.media,self.edit,self.tracks,cfg,self.report))
        self.assertIn('试音',mixing.file_for(self.media,self.key,'captions.srt')[2])
        self.assertIn('测试旁白',(self.folder/'captions.srt').read_text('utf-8-sig'))


if __name__=='__main__':unittest.main()
