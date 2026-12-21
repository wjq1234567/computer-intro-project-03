"""Synthetic sentence edits only. No user takes, projects or model calls."""
from copy import deepcopy
from hashlib import sha256
from http.server import ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from threading import Lock, Thread
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import urlopen
import shutil
import tempfile
import unittest
import wave

from filmset.native import editing, handoff, pauses, retime, takes, timewarp, voice_mix
from filmset.native.media import Media
from filmset.native.segments import Segments, changed, plan
from filmset.native.timeline import HZ, Source, validate_dubbing
from filmset.project import Conflict
from studio import NativeStudio


def source(root,depth=16):
    src=Source.__new__(Source)
    src.build=root
    src.identity='synthetic'
    src.inserted=None
    src.extra_ids=[]
    src.voice=root/'narration.m4a'
    src.mix=root/'mix.m4a'
    src.score=root/'bed.flac'
    src.hashes={src.voice,src.mix}
    src.stamps={}
    src.dubbing=dict(rate=HZ,depth=depth,samples=3*HZ,window=960)
    rows=[dict(n=i+1,code=f'0{i+1}',start=i,end=i+1,origin=i,extra=False,
               title='镜',shot='画面',notes='',text='原文',group='章节',scene='一',
               voice=dict(samples=HZ,first=i*HZ,peaks=[0]*50)) for i in range(3)]
    cues=[dict(n=n,k=k,a=a,b=b,text=f'第{n}镜第{k+1}句')
          for n,k,a,b in [(1,0,.1,.3),(1,1,.4,.8),(2,0,1.,1.5),(3,0,2.25,2.95)]]
    for r in rows:r['subs']=[c['a'] for c in cues if c['n']==r['n']]
    src.base=dict(total=3,shots=rows,cues=cues,dubbing=src.dubbing)
    validate_dubbing(src.base)
    src.all=src.original={r['n']:r for r in rows}
    src.clips={n:root/f'{n:03}.mp4' for n in src.all}
    src.dissolves=set()
    return src


def replace(count,text='新录音',key='a'*64):
    return dict(audio=key,start=1200,end=1200+count,text=text)


class ClockTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.src=source(self.root)

    def test_ripple_from_original_without_rounding_each_line(self):
        base=deepcopy(self.src.base)
        changes={'1:0':replace(14401),'1:1':replace(8998),'2:0':replace(33600)}
        edit=plan(takes=changes)
        result=self.src.timeline(edit)
        first,second,third=result['shots']
        self.assertEqual([s['fill'] for s in result['spans']],[0,601,0])
        self.assertEqual(first['voice']['samples'],HZ-4800)
        self.assertEqual(second['voice']['first'],HZ-4800)
        self.assertEqual(third['voice']['first'],2*HZ+4800)
        self.assertEqual(result['dubbing']['samples'],3*HZ+4800)
        self.assertEqual(result['total'],3.1)
        a,b,c,d=result['cues']
        self.assertEqual(round((b['a']-a['b'])*HZ),4800)
        self.assertEqual(round((c['a']-b['b'])*HZ),9600+601)
        self.assertEqual((c['a'],d['a'],d['b']),(.9,2.35,3.05))
        self.assertEqual(third['voice']['peaks'],[0]*50)
        self.assertNotIn('sync',third)
        for row in (first,second):
            pairs=row['sync']
            for (x,y),(u,v) in zip(pairs,pairs[1:]):
                self.assertLess(x,u)
                self.assertLess(y,v)
                self.assertAlmostEqual(timewarp.source_seconds(row,(y+v)/2/HZ),(x+u)/2/HZ)
        self.assertEqual(self.src.base,base)
        self.assertIs(self.src.timeline(plan()),self.src.base)
        self.assertEqual(self.src.timeline(plan(takes=dict(reversed(changes.items())))),result)
        self.assertEqual(retime.events('1.250\t铃声\n2.100\t鼓\n',result),'0001.250\t铃声\n0002.200\t鼓\n')
        info=handoff.shot_description(second,result['cues'])
        self.assertEqual((info['duration'],info['publishedDuration'],info['cues'][0]['end']),(1.,1.2,.5))

    def test_note_moves_by_pose_and_restores_without_rewriting_history(self):
        edit=plan(takes={'1:0':replace(19200)})
        note=dict(n=1,frame=6,base=plan(),targets=[1])
        self.assertEqual(retime.note_frame(self.src,note,edit),10)
        self.assertEqual(retime.note_frame(self.src,note,plan()),6)
        self.assertEqual(retime.note_frame(self.src,dict(note,base=edit,frame=10),plan()),6)
        self.assertEqual(retime.note_frame(self.src,dict(note,frame=20),edit),26)
        self.assertEqual(retime.note_frame(self.src,dict(note,n=2,frame=4),edit),4)
        after=editing.propose_edit(SimpleNamespace(src=self.src),edit,note,dict(key='a'*64))
        self.assertEqual(after['takes'],edit['takes'])
        self.assertEqual(note['frame'],6)

    def test_video_reuse_and_dissolve(self):
        clips=Segments(SimpleNamespace(src=self.src,work=self.root))
        base=clips.paths(plan())
        self.assertNotIn('takes',plan(takes={}))
        same=plan(takes={'1:0':replace(9600,self.src.base['cues'][0]['text'])})
        self.assertEqual(clips.paths(same),base)
        for duration in (9600,24000):
            new=plan(takes={'1:0':replace(duration)})
            self.src.dissolves=set()
            self.assertEqual(changed(base,clips.paths(new)),[1])
            self.src.dissolves={2,3}
            self.assertEqual(changed(base,clips.paths(new)),[1,2])

    def test_passive_screener_switch_preserves_both_sets_of_cuts(self):
        draft=self.src.timeline(plan(takes={'1:0':replace(19200)}))['shots'][0]
        later=self.src.timeline(plan(takes={'1:1':replace(9600)}))['shots'][0]
        self.assertIsNone(timewarp.player_clock(draft,draft))
        self.assertEqual(timewarp.player_clock(draft,later),
                         [[0,0],[.1,.1],[.5,.3],[.6,.4],[1.,.6],[1.2,.8]])

    def test_invalid_cue_cross_cut_and_unknown_shot(self):
        for changes in ({'1:8':replace(6000)},{'2:0':replace(0)}):
            with self.assertRaises(ValueError):
                self.src.timeline(plan(takes=changes))
        self.src.base['cues'][1]['b']=1.1
        with self.assertRaisesRegex(ValueError,'跨镜'):
            self.src.timeline(plan(takes={'1:1':replace(6000)}))
        with self.assertRaisesRegex(ValueError,'独立旁白'):
            self.src.timeline(plan(True,takes={'1:0':replace(6000)}))


class PauseTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.src=source(Path(folder.name))
        self.media=Media(self.src.build,self.src)

    def test_sentence_change_adjusts_only_a_quiet_part_of_the_gap(self):
        base=self.src.base
        original=deepcopy(base)
        gap=pauses.sentences(base)['1:0']
        self.assertEqual((gap['first'],gap['size'],gap['minFrames']),(14400,4800,-1))
        short=plan(pauses={'1:0':-1})
        table=self.src.timeline(short)
        self.assertEqual(table['dubbing']['samples'],3*HZ-1600)
        self.assertEqual(self.media.diff(plan(),short),[1])
        span,=table['spans']
        self.assertEqual((span['edge'],span['a'],span['b'],span['first'],span['last']),
                         ('inside',14400,19200,14400,17600))
        self.assertEqual(table['cues'][0],base['cues'][0])
        for a,b in zip(base['cues'][1:],table['cues'][1:]):
            for key in ('a','b'):self.assertEqual(round((a[key]-b[key])*HZ),1600)
        self.assertEqual(retime.mapped({1:table['shots'][0]},1,.1),.1)
        self.assertAlmostEqual(timewarp.source_seconds(table['shots'][0],.5),.5+1/30)
        self.assertEqual(base,original)
        # A voiced patch on either side must stay out of the resized interval.
        row=base['shots'][0]
        row['voice']['peaks'][15:20]=[56,39,0,1,0]
        self.assertEqual(pauses.sentences(base)['1:0']['minFrames'],0)
        span,=retime.project(base,{},pauses={'1:0':5})['spans']
        self.assertEqual((span['a'],span['b']),(17*960,20*960))
        row['voice']['peaks'][17:20]=[9,21,20]
        self.assertEqual(pauses.sentences(base),{})
        with self.assertRaisesRegex(ValueError,'句间停顿'):
            retime.project(base,{},pauses={'1:0':1})
        row['voice']['peaks']=[0]*50
        base['cues'][0]['b']=.4
        self.assertEqual(pauses.sentences(base),{})

    def test_mixed_voice_inside_and_shot_pauses_are_independent(self):
        original=plan(takes={'1:0':replace(9601)},pauses={'1':3,'1:0':4})
        def open_draft():return takes.Draft(self.media,original)
        current=open_draft()
        view=current.view()
        first=view['sentencePauses'][0]
        self.assertEqual((first['samples'],first['pad'],first['savedFrames']),(4800+6400+1599,1599,4))
        self.assertEqual(view['pauses'][0]['samples'],14400)
        item=dict(n=1,next=1,k=0,nextK=1,frames=-1)
        current.stage('voice-pauses',dict(draft=current.token,items=[item]))
        staged=open_draft()
        self.assertEqual(staged.changes,{'1:0:pause':-1})
        self.assertEqual(staged.windows(),[[1]])
        self.assertEqual(staged.view()['sentencePauses'][0]['samples'],4799)
        self.assertEqual(staged.view()['pauseCount'],1)
        self.assertEqual(staged.view()['count'],0)
        self.assertEqual(staged.candidate()['takes'],original['takes'])
        self.assertEqual(staged.candidate()['pauses'],{'1':3,'1:0':-1})
        staged.stage('voice-original',dict(draft=staged.token,n=1,k=0))
        staged=open_draft()
        self.assertEqual(staged.view()['sentencePauses'][0]['samples'],3200)
        self.assertEqual((staged.view()['count'],staged.view()['pauseCount']),(1,1))
        staged.stage('voice-pauses',dict(draft=staged.token,items=[dict(item,frames=0),dict(n=1,next=2,frames=1)]))
        staged=open_draft()
        self.assertEqual(staged.candidate(),plan(pauses={'1':1}))
        self.assertEqual(staged.view()['pauseCount'],2)
        self.assertEqual(staged.windows(),[[1,2]])
        staged.stage('voice-pauses',dict(draft=staged.token,items=[dict(item,frames=4)]))
        self.assertEqual(open_draft().candidate(),plan(pauses={'1':1,'1:0':4}))

    def test_sentence_items_require_both_correct_adjacent_cues_and_stage_atomically(self):
        base=self.src.base
        extra=dict(n=1,k=2,a=.91,b=.98,text='第三句')
        base['cues'].insert(2,extra)
        base['shots'][0]['subs'].append(.91)
        draft=takes.Draft(self.media,plan())
        first=dict(n=1,k=0,next=1,nextK=1,frames=3)
        second=dict(n=1,k=1,next=1,nextK=2,frames=-1)
        other=dict(n=1,next=2,frames=1)
        for invalid in (dict(n=1,next=1,frames=0),dict(first,nextK=2),dict(second,k=True),
                        dict(first,frames=2),dict(second,frames=-5),dict(second,next=2),dict(second,nextK=True)):
            with self.assertRaises(ValueError):
                draft.stage('voice-pauses',dict(draft=draft.token,items=[first,invalid]))
            self.assertFalse(draft.changes)
            self.assertFalse(draft.file.exists())
        draft.stage('voice-pauses',dict(draft=draft.token,items=[second,other,first]))
        reopened=takes.Draft(self.media,plan())
        view=reopened.view()
        self.assertEqual((view['count'],view['pauseCount'],view['total']),(0,3,3.1))
        self.assertEqual(reopened.windows(),[[1,2]])
        self.assertEqual([p['samples'] for p in view['sentencePauses']],[9600,3680])
        self.assertEqual(reopened.candidate()['pauses'],{'1:0':3,'1:1':-1,'1':1})
        self.assertEqual(view['pauses'][0]['samples'],2560)
        self.assertEqual([s['edge'] for s in self.src.timeline(reopened.candidate())['spans']],
                         ['inside','inside','tail'])

    def test_two_sided_cut_and_adjacent_changes_move_clocks_once(self):
        base=deepcopy(self.src.base)
        edit=plan(pauses={'1':3,'2':-18})
        self.assertEqual(pauses.split(pauses.boundaries(base)[2],-18),(-14,-4))
        table=self.src.timeline(edit)
        self.assertEqual(table['dubbing']['samples'],3*HZ-15*1600)
        self.assertEqual([r['voice']['samples'] for r in table['shots']],[52800,25600,41600])
        self.assertEqual([(p['edge'],p['n']) for p in table['spans']],[('tail',1),('tail',2),('head',3)])
        self.assertEqual([(q['a'],q['b']) for q in table['cues']],[(.1,.3),(.4,.8),(1.1,1.6),(1.75,2.45)])
        self.assertEqual(retime.events('1.100\t铃声\n2.400\t结束\n',table),'0001.200\t铃声\n0001.900\t结束\n')
        self.assertEqual(self.src.base,base)
        self.assertIs(self.src.timeline(plan(pauses={})),self.src.base)
        self.assertEqual(self.media.diff(plan(),plan(pauses={'1':3})),[1])
        self.assertEqual(self.media.diff(edit,plan(pauses={'1':3})),[2,3])

    def test_guard_no_cut_in_speech_crossing_caption_or_missing_narration(self):
        base=self.src.base
        base['shots'][0]['voice']['peaks'][-1]=45
        base['shots'][1]['voice']['peaks'][-5]=35
        base['shots'][2]['voice']['peaks'][3]=23
        gaps=pauses.boundaries(base)
        self.assertEqual(gaps[1]['minFrames'],0)
        self.assertEqual((gaps[2]['out'],gaps[2]['incoming']),(1,0))
        for k,v in [('1',-1),('2',-2),('01',1),('3',1),('2',True),('1',901),('2',-.5)]:
            with self.assertRaises(ValueError):self.src.timeline(plan(pauses={k:v}))
        base['cues'][1]['b']=1.05
        base['cues'][2]['a']=1.05
        self.assertNotIn(1,pauses.boundaries(base))
        base['cues'].pop()
        self.assertEqual(pauses.boundaries(base),{})

    def test_touching_cues_hold_pose_and_head_extension_moves_both_cue_ends(self):
        base=self.src.base
        base['cues'][1]['b']=1.
        extended=self.src.timeline(plan(pauses={'1':15}))
        self.assertEqual(extended['cues'][1]['b'],1.)
        self.assertEqual(extended['cues'][2]['a'],1.5)
        row=extended['shots'][0]
        self.assertEqual(timewarp.source_seconds(row,1.3),1.)
        self.assertEqual(timewarp.source_seconds(row,.7),.7)
        self.assertEqual(timewarp.convert(row['sync'],HZ),1.5*HZ)
        self.assertEqual(timewarp.player_clock(base['shots'][0],row),[[0,0],[1,1],[1,1.5]])
        base['cues'][2]['a']=1.4
        longer=retime.project(base,{},pauses={'1':15})
        self.assertEqual(longer['spans'][0]['edge'],'head')
        self.assertEqual((longer['cues'][2]['a'],longer['cues'][2]['b']),(1.9,2.))
        self.assertNotIn('sync',longer['shots'][0])

    def test_frame_compensation_after_replacement_is_counted_only_once(self):
        voice={'1:1':replace(18801)}
        edit=plan(takes=voice,pauses={'1':-4})
        d=takes.Draft(self.media,edit)
        p=d.view()['pauses'][0]
        self.assertEqual((p['samples'],p['pad'],p['savedFrames'],p['changed']),(3599,399,-4,False))
        d.stage('voice-pauses',dict(draft=d.token,items=[dict(n=1,next=2,frames=0)]))
        change=takes.Draft(self.media,edit)
        self.assertEqual(change.candidate(),plan(takes=voice))
        self.assertEqual(change.view()['pauses'][0]['samples'],9999)
        self.assertNotEqual(change.file,takes.Draft(self.media,plan(takes=voice)).file)
        change.stage('voice-undo',dict(draft=change.token,n=1,k=1))
        self.assertEqual(takes.Draft(self.media,edit).candidate(),plan(takes=voice))

    def test_batch_atomic_stale_tokens_and_require_a_two_shot_preview(self):
        old=plan(False,{'3':'e'*64})
        def draft():return takes.Draft(self.media,old)
        d=draft()
        one=dict(n=1,next=2,frames=5)
        two=dict(n=2,next=3,frames=-4)
        for bad in [one,dict(two,n=3),dict(two,next=1),dict(two,frames=-22),dict(two,frames=False),None]:
            with self.assertRaises(ValueError):
                d.stage('voice-pauses',dict(draft=d.token,items=[one,bad]))
            self.assertEqual(d.candidate(),old)
        d.stage('voice-pauses',dict(draft=d.token,items=[two,one]))
        saved=draft()
        v=saved.view()
        self.assertEqual((v['count'],v['pauseCount'],v['shots'][0]['members']),(0,2,[1,2,3]))
        self.assertEqual(len(v['shots']),1)
        self.assertEqual(saved.candidate(),dict(old,pauses={'1':5,'2':-4}))
        self.assertFalse(takes.Draft(self.media,plan()).view()['ready'])
        with self.assertRaises(Conflict):saved.stage('voice-discard',dict(draft=d.token))
        allow=dict(draft=saved.token,confirmed=True)
        (self.media.previews/self.media.preview_name(saved.candidate(),1,1)).touch()
        with self.assertRaisesRegex(ValueError,'试看'):saved.prepare(allow,None,apply=True)
        (self.media.previews/self.media.preview_name(saved.candidate(),1,3)).touch()
        self.assertTrue(saved.view()['ready'])
        self.assertEqual(saved.prepare(allow,None,apply=True)[0],saved.candidate())
        saved.stage('voice-pauses',dict(draft=saved.token,items=[dict(one,frames=0)]))
        self.assertEqual(draft().view()['shots'][0]['members'],[2,3])
        self.assertFalse(draft().view()['ready'])
        draft().stage('voice-discard',dict(draft=draft().token))
        self.assertEqual(draft().candidate(),old)


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'需要 FFmpeg 和 FFprobe')
class RecordingTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.upload=self.root/'导入.wav'
        with wave.open(str(self.upload),'wb') as out:
            out.setparams((2,2,44100,0,'NONE',''))
            out.writeframes(b'\0\0\0\0'*4410+b'\x00\x22\x00\x10'*13230+b'\0\0\0\0'*4410)

    def media(self,depth=16):
        home=self.root/str(depth)
        home.mkdir()
        media=Media(home,source(home,depth))
        media.rt.ff=shutil.which('ffmpeg')
        media.rt.probe=shutil.which('ffprobe')
        return media

    def test_draft_reopen_conflict_and_explicit_confirmation(self):
        media=self.media()
        track=takes.ingest(media.audio,self.upload.read_bytes())
        self.assertEqual((track['samples'],track['rate']),(24000,HZ))
        old=plan(False,{'3':'1'*64})
        draft=takes.Draft(media,old)
        data=dict(n=1,k=0,start=4800,end=19200,text='第一句',audio=track['audio'],draft=draft.token)
        for patch in (dict(start=-1),dict(end=24001),dict(end=4805),dict(text=' '),dict(start=True),
                      dict(text='1\n2'),dict(k=-1),dict(audio='../voice')):
            with self.assertRaises(ValueError):
                draft.stage('voice-stage',{**data,**patch})
        self.assertFalse(draft.file.exists())
        draft.stage('voice-stage',data)
        saved=takes.Draft(media,old)
        self.assertEqual(saved.view()['count'],1)
        self.assertEqual(saved.candidate()['edits'],old['edits'])
        self.assertNotIn('takes',old)
        with self.assertRaises(Conflict):
            saved.stage('voice-discard',data)
        allow=dict(draft=saved.token,confirmed=True)
        with self.assertRaisesRegex(ValueError,'试看'):
            saved.prepare(allow,None,apply=True)
        preview=media.previews/media.preview_name(saved.candidate(),1,1)
        preview.touch()
        self.assertTrue(saved.view()['ready'])
        with self.assertRaisesRegex(ValueError,'确认'):
            saved.prepare(dict(allow,confirmed=False),None,apply=True)
        candidate,_=saved.prepare(allow,None,apply=True)
        other=takes.Draft(media,plan())
        self.assertEqual(other.view()['count'],1)
        self.assertFalse(other.view()['ready'])
        with self.assertRaises(Conflict):
            other.prepare(allow,None,apply=True)
        saved.clear()
        applied=takes.Draft(media,candidate)
        self.assertEqual(applied.view()['count'],0)
        applied.stage('voice-original',dict(data,draft=applied.token))
        revert=takes.Draft(media,candidate)
        self.assertEqual(revert.candidate(),old)
        revert.stage('voice-undo',dict(data,draft=revert.token))
        self.assertFalse(revert.file.exists())
        self.assertEqual(takes.Draft(media,candidate).candidate(),candidate)

    def test_repair_keeps_dry_source_and_uses_auditioned_samples(self):
        media=self.media(24)
        dry=takes.ingest(media.audio,self.upload.read_bytes())
        def signal(samples):
            data=BytesIO()
            with wave.open(data,'wb') as wav:
                wav.setparams((1,3,HZ,0,'NONE',''))
                wav.writeframes(b'\x03\x04\x05'*samples)
            return takes.ingest(media.audio,data.getvalue())['audio']
        wet=signal(dry['samples'])
        shorter=signal(dry['samples']-1)
        draft=takes.Draft(media,plan())
        fx=dict(version=1,level=2,source=dry['audio'],regions=[[4800,9600,0],[9801,14400,1]],dbGain=1.5)
        body=dict(n=1,k=0,start=4800,end=14400,draft=draft.token,audio=wet,text='测试',repair=fx)
        for patch in (dict(version=True),dict(level=4),dict(level=True),dict(dbGain=float('nan')),
                      dict(dbGain=-9.4),dict(dbGain=True),dict(source='../wrong'),dict(source=shorter),
                      dict(regions=[[0,1,3]]),dict(regions=[[0,0,1]]),dict(regions=[[False,2,0]]),
                      dict(regions=[[1,26,0],[25,30,1]]),dict(regions=[[0,24001,2]]),
                      dict(regions=[],dbGain=None),dict(regions=[[i,i+1,2] for i in range(257)])):
            with self.subTest(patch=patch),self.assertRaises(ValueError):
                draft.stage('voice-stage',dict(body,repair={**fx,**patch}))
        self.assertFalse(draft.file.exists())
        draft.stage('voice-stage',body)
        reopened=takes.Draft(media,plan())
        self.assertEqual(reopened.view()['repairVersion'],1)
        self.assertEqual(reopened.view()['lines'][0]['take']['repair'],fx)
        self.assertEqual(reopened.view()['total'],media.src.base['total'])
        mixed=voice_mix.replacement(media.audio,reopened.candidate(),dict(n=1,k=0,fill=0),None)
        self.assertEqual(mixed,b'\x03\x04\x05'*9600)
        reopened.stage('voice-stage',dict(n=1,k=0,start=4800,end=14400,audio=fx['source'],draft=reopened.token))
        clean=takes.Draft(media,plan()).view()['lines'][0]['take']
        self.assertNotIn('repair',clean)
        self.assertEqual(clean['audio'],dry['audio'])
        self.assertTrue(takes.recording(media.audio,wet,verify=True).exists())

    def test_balance_is_atomic_and_undo_restores_the_ready_preview(self):
        media=self.media()
        def tone(byte,frames=24000):
            data=BytesIO()
            with wave.open(data,'wb') as out:
                out.setparams((1,2,HZ,0,'NONE',''))
                out.writeframes(bytes([0,byte])*frames)
            return takes.ingest(media.audio,data.getvalue())['audio']
        dry,wet,new,short=tone(4),tone(3),tone(6),tone(6,23000)
        def reopen():return takes.Draft(media,plan())
        fx=dict(version=1,level=2,source=dry,regions=[[6000,10000,1]],dbGain=None)
        for i in (0,1):
            row=dict(n=1,k=i,start=4800,end=19200,text='修改的字幕',audio=dry)
            if i:row.update(audio=wet,repair=fx)
            d=reopen()
            d.stage('voice-stage',dict(row,draft=d.token))
        before=reopen()
        (media.previews/media.preview_name(before.candidate(),1,1)).touch()
        original=before.view()
        self.assertTrue(original['ready'])
        self.assertEqual(original['balanceVersion'],1)
        one=dict(n=1,k=0,gain=3.5,audio=new)
        two=dict(n=1,k=1,gain=-2.1,audio=new)
        def batch(*items):
            reopen().stage('voice-balance',dict(draft=before.token,items=list(items)))
        for bad in (one,None,dict(two,k=2),dict(two,k=False),dict(two,n=2),dict(two,gain=10),
                    dict(two,gain=float('nan')),dict(two,gain=True),dict(two,audio=short),
                    dict(two,audio='missing'),dict(two,gain='3')):
            with self.subTest(bad=bad),self.assertRaises(ValueError):batch(one,bad)
            self.assertEqual(reopen().view(),original)
        with self.assertRaises(ValueError):batch()
        batch(one,two)
        after=reopen()
        balanced=after.view()
        self.assertFalse(balanced['ready'])
        self.assertEqual(balanced['total'],original['total'])
        self.assertEqual(balanced['undoBalance'],2)
        self.assertEqual(balanced['lines'][1]['take'],dict(audio=new,start=4800,end=19200,
            text='修改的字幕',repair=dict(fx,dbGain=-2.1,balance=True)))
        self.assertEqual(balanced['lines'][0]['take']['repair']['source'],dry)
        with self.assertRaises(Conflict):batch(one)
        after.stage('voice-unbalance',dict(draft=after.token))
        self.assertEqual(reopen().view(),original)
        with self.assertRaises(Conflict):reopen().stage('voice-unbalance',dict(draft=before.token))
        batch(one,two)
        d=reopen()
        d.stage('voice-undo',dict(n=1,k=1,draft=d.token))
        self.assertEqual(reopen().view()['undoBalance'],0)
        with self.assertRaises(Conflict):reopen().stage('voice-unbalance',dict(draft=reopen().token))
        reopen().clear()
        self.assertFalse(d.levels.exists())

    def test_bad_upload_and_tampered_recording(self):
        media=self.media()
        for value in (b'',b'#EXTM3U\nfile.wav',b'RIFF0123WAVE'):
            with self.assertRaises(ValueError):
                takes.ingest(media.audio,value)
        data=takes.ingest(media.audio,self.upload.read_bytes())
        raw=takes.recording(media.audio,data['audio'])
        raw.write_bytes(b'broken')
        with self.assertRaisesRegex(ValueError,'改动'):
            takes.checked(media.audio,dict(data,start=0,end=12000))
        self.assertEqual(takes.ingest(media.audio,self.upload.read_bytes()),data)
        self.assertEqual(takes.recording(media.audio,data['audio'],verify=True),raw)

    def test_voice_audition_uses_original_for_pending_restore(self):
        media=self.media()
        src=media.src
        media.rt.ffmpeg(['-f','lavfi','-i','sine=f=220:d=3:r=48000','-ac',1,'-c:a','alac',
                         '-sample_fmt','s16p',src.voice])
        data=takes.ingest(media.audio,self.upload.read_bytes())
        cut=plan(takes={'1:0':replace(14401,key=data['audio'])})
        media.sound(cut)
        project=SimpleNamespace(src=src,media=media,lock=Lock(),current=cut)
        with ThreadingHTTPServer(('127.0.0.1',0),NativeStudio) as server:
            server.project=project
            worker=Thread(target=server.serve_forever,kwargs={'poll_interval':.05})
            worker.start()
            def read(route):
                with urlopen(f'http://127.0.0.1:{server.server_port}/dubbing/{route}.wav',timeout=10) as response:
                    with wave.open(BytesIO(response.read()),'rb') as wav:
                        return wav.readframes(wav.getnframes())
            try:
                published=read('voice/1/0')
                original=read('original/1/0')
                self.assertEqual(len(published),14401*2)
                self.assertEqual(len(original),9600*2)
                self.assertNotEqual(original,published[:len(original)])
                self.assertEqual(read('voice/1/0'),published)
                self.assertEqual(len(read('pause/1/3')),(9600+4800)*2)
                self.assertEqual(len(read('pause/2/-18')),7200*2)
                self.assertEqual(len(read('pause/1/0/-1')),3200*2)
                self.assertEqual(len(read('pause/1/0/3')),9600*2)
                for path in ('original/99/0','original/1/9','original/1','original/1/-1',
                             'pause/1/0/-2','pause/1/1/2','pause/1/-1/2','pause/2/0/2',
                             'pause/3/0','pause/2/-21','pause/1/901','pause/1/text'):
                    with self.assertRaises(HTTPError) as error:read(path)
                    self.assertEqual(error.exception.code,404)
            finally:
                server.shutdown()
                worker.join()

    def test_pause_only_preview_matches_export_and_preserves_every_spoken_sample(self):
        for depth in (16,24):
            with self.subTest(depth=depth):
                media=self.media(depth)
                rt,src=media.rt,media.src
                root=rt.work
                w=depth//8
                fmt=f's{depth}le'
                signal=b''.join((i%129-64).to_bytes(w,'little',signed=True) for i in range(3*HZ))
                (root/'src.pcm').write_bytes(signal)
                rt.ffmpeg(['-f',fmt,'-ar',HZ,'-ac',1,'-i',root/'src.pcm','-c:a','alac',
                           '-sample_fmt','s16p' if depth==16 else 's32p',src.voice])
                rt.ffmpeg(['-f','lavfi','-i','sine=f=220:d=3:r=48000','-ac',2,'-c:a','flac',src.score])
                src.hashes.add(src.score)
                def listen(n,f,k=None):
                    with wave.open(BytesIO(pauses.listen(media.audio,n,f,k)),'rb') as wav:
                        self.assertEqual((wav.getsampwidth(),wav.getframerate()),(w,HZ))
                        return wav.readframes(wav.getnframes())
                self.assertEqual(listen(1,0),signal[38400*w:48000*w])
                a,b=listen(1,3),listen(2,-18)
                self.assertEqual((len(a),len(b)),(14400*w,7200*w))
                self.assertEqual(a[-4800*w:],bytes(4800*w))
                self.assertEqual(b[:1300*w],signal[72000*w:73300*w])
                self.assertEqual(b[-5300*w:],signal[102700*w:108000*w])
                cut=plan(pauses={'1':3,'2':-18})
                table=src.timeline(cut)
                for rows in [table['shots'][1:],table['shots'][:2]]:
                    audition=voice_mix.audition(media.audio,cut,table,rows,[],root)
                    self.assertEqual(int(rt.info(audition)['streams'][0]['duration_ts']),
                                     sum(r['voice']['samples'] for r in rows))
                self.assertFalse(media.voice(cut).exists())
                score,mix=media.sound(cut)
                for path in (score,mix,media.voice(cut)):
                    self.assertEqual(int(rt.info(path)['streams'][0]['duration_ts']),120000)
                rt.ffmpeg(['-i',media.voice(cut),'-f',fmt,root/'check.pcm'])
                expected=signal[:38400*w]+a+signal[48000*w:72000*w]+b+signal[108000*w:]
                self.assertEqual((root/'check.pcm').read_bytes(),expected)
                validate_dubbing(media.timeline(cut))
                # A pause within the same shot uses exactly the WAV sent for
                # A/B audition. Test both shortening and adding room tone.
                f=-1 if depth==16 else 3
                pause=listen(1,f,0)
                self.assertEqual(len(pause),(4800+1600*f)*w)
                self.assertEqual(pause[:1300*w],signal[14400*w:15700*w])
                self.assertEqual(pause[-1300*w:],signal[17900*w:19200*w])
                if f>0:self.assertEqual(pause[2400*w:7200*w],bytes(4800*w))
                edit=plan(pauses={'1:0':f,'1':3,'2':-18})
                media.sound(edit)
                rt.ffmpeg(['-i',media.voice(edit),'-f',fmt,root/'line.pcm'])
                self.assertEqual((root/'line.pcm').read_bytes(),
                                  expected[:14400*w]+pause+expected[19200*w:])
                validate_dubbing(media.timeline(edit))

    def test_preview_full_mix_and_exact_unchanged_pcm(self):
        for depth in (16,24):
            with self.subTest(depth=depth):
                media=self.media(depth)
                rt,src=media.rt,media.src
                root=rt.work
                width=depth//8
                signal=b''.join((i*37%(1<<(depth-2))).to_bytes(width,'little') for i in range(3*HZ))
                (root/'src.pcm').write_bytes(signal)
                src.dubbing['pcmSha256']=sha256(signal).hexdigest()
                raw=f's{depth}le'
                rt.ffmpeg(['-f',raw,'-ar',HZ,'-ac',1,'-i',root/'src.pcm','-c:a','alac',
                           '-sample_fmt','s16p' if depth==16 else 's32p',src.voice])
                if depth==24:
                    rt.ffmpeg(['-f','lavfi','-i','sine=f=220:d=3:r=48000','-ac',2,'-c:a','flac',src.score])
                    src.hashes.add(src.score)
                data=takes.ingest(media.audio,self.upload.read_bytes())
                key=data['audio']
                edits={'1:0':replace(14401,key=key),'3:0':replace(7200,key=key)}
                cut=plan(takes=edits)
                table=src.timeline(cut)
                counts=table['dubbing']['samples']
                cues=[(110400,118400,'double-tone')] if depth==24 else []
                samples=table['shots'][-1]['voice']['samples']
                audition=voice_mix.audition(media.audio,cut,table,table['shots'][-1:],cues,root)
                self.assertEqual(int(rt.info(audition)['streams'][0]['duration_ts']),samples)
                self.assertFalse(media.voice(cut).exists())
                score,mix=media.sound(cut)
                for path in (score,mix,media.voice(cut)):
                    self.assertEqual(int(rt.info(path)['streams'][0]['duration_ts']),counts)
                result=media.timeline(cut)
                validate_dubbing(result)
                self.assertEqual(src.dubbing['samples'],3*HZ)
                with wave.open(str(takes.recording(media.audio,key)),'rb') as wavefile:
                    new=wavefile.readframes(wavefile.getnframes())
                rt.ffmpeg(['-i',media.voice(cut),'-f',raw,root/'check.pcm'])
                expected=(signal[:4800*width]+new[1200*width:15601*width]+bytes(1599*width)
                          +signal[14400*width:108000*width]+new[1200*width:8400*width]
                          +bytes(800*width)+signal[141600*width:])
                self.assertEqual((root/'check.pcm').read_bytes(),expected)
                self.assertEqual(result['dubbing']['pcmSha256'],sha256(expected).hexdigest())
                self.assertEqual(media.sound(cut,cached_only=True),(score,mix))
