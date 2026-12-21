"""End-to-end recording tests use synthetic tones and tiny, independent timelines."""
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from filmset import narrated, recording
from filmset.project import Conflict
from filmset.render import tool, run


class Captions(unittest.TestCase):
    def test_cues_preserve_the_script_and_stay_within_one_shot(self):
        words='把两个图形放到同一张图上，逐渐放大。'*4
        s=dict(duration=3,spoken=words)
        pieces=narrated.captions(s)
        self.assertGreater(len(pieces),1)
        self.assertEqual(''.join(c['text'] for c in pieces),words)
        self.assertEqual([c['start'] for c in pieces]+[90],[0]+[c['end'] for c in pieces])
        self.assertEqual(narrated.captions(dict(s,spoken=narrated.SILENT)),[])
        with self.assertRaises(ValueError):
            narrated.captions(dict(s,cues=[dict(text=words,start=0,end=91)]))


@unittest.skipUnless(tool(),'FFmpeg is needed for audio I/O')
class RecordingTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name)
        extra=folder/'待补片段'
        extra.mkdir()
        self.work=folder/'work'
        self.path=folder/'test.film.json'
        self.spec=dict(format='filmset.audio/1',title='测试原声',after='153',audioHashes=[])
        for path,ids,hz in [(folder,['153','157'],314),(extra,['154','155','156'],671)]:
            rows=[dict(unitId=i,title='镜头'+i,spoken='旁白'+i,duration=1,scene='day',effect='still',
                       chapter='例子',cues=[dict(text='旁白'+i,start=0,end=24)]) for i in ids]
            (path/'分镜.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf8')
            audio=path/'旁白音频.m4a'
            run([tool(),'-v','error','-f','lavfi','-i',f'sine=frequency={hz}:sample_rate=48000:duration={len(ids)}',
                 '-c:a','alac',str(audio)])
            self.spec['audioHashes'].append(recording.sha(audio))
        self.path.write_text(json.dumps(self.spec),encoding='utf8')
        self.p=self.open_project()

    def open_project(self):
        return recording.Recording(self.work,*recording.load(self.path))

    def splice(self,attach=True):
        return self.p.change('splice',dict(rev=self.p.rev,insert=attach,after='153'))

    def test_roundtrip(self):
        def samples(path):
            return run([tool(),'-v','error','-i',str(path),'-f','s24le','-'])
        p=self.p
        base=samples(p.audio())
        before=p.state()
        self.assertEqual(before['shots'][1]['start'],1)
        self.assertFalse(before['allowed'])
        state=self.splice()
        self.assertEqual([s['unitId'] for s in state['shots']],['153','154','155','156','157'])
        self.assertEqual(state['shots'][-1]['start'],4)
        self.assertNotEqual(before['full']['name'],state['full']['name'])
        self.assertEqual(samples(p.audio()),base[:144000]+samples(p.extra)+base[144000:])
        with ZipFile(p.package()) as z:
            self.assertEqual(z.read('旁白音频.m4a'),p.audio().read_bytes())
            self.assertIn('旁白155',z.read('旁白稿.txt').decode('utf-8-sig'))
            self.assertIn('**157**',z.read('分镜稿.md').decode('utf-8-sig'))
            self.assertIn('00:00:04,000 --> 00:00:04,800\n旁白157',z.read('字幕.srt').decode('utf-8-sig'))
            self.assertEqual(len(z.read('分镜.jsonl').splitlines()),5)
        new=dict(state['shots'][1],spoken='补回的录音与字幕。'*8)
        p.change('edit',dict(unitId='154',shot=new,rev=p.rev))
        undone=self.splice(False)
        self.assertEqual(before['full'],undone['full'])
        self.assertEqual(samples(p.audio()),base)
        self.assertNotIn('旁白155',narrated.srt(p.shots()))
        self.p=self.open_project()
        self.assertFalse(self.p.inserted)
        self.assertEqual(self.splice()['shots'][1]['spoken'],new['spoken'])
        self.assertTrue(self.open_project().inserted)
        self.assertEqual(recording.sha(p.source),self.spec['audioHashes'][0])

    def test_guardrails(self):
        p=self.p
        with self.assertRaises(ValueError):
            p.change('edit',dict(rev=p.rev,unitId='153',shot=dict(p.shots()[0],duration=1.1)))
        with self.assertRaises(ValueError):
            p.change('splice',dict(rev=p.rev,insert=True,after='157'))
        self.splice()
        with self.assertRaises(ValueError): self.splice()
        with self.assertRaises(Conflict):
            p.change('splice',dict(rev=0,insert=False,after='153'))
        p.change('review',dict(unitId='156',action='add',text='检查字幕',rev=p.rev))
        with self.assertRaises(Conflict): self.splice(False)
        self.assertTrue(self.open_project().inserted)
        with p.extra.open('ab') as out: out.write(b'x')
        with self.assertRaisesRegex(ValueError,'录音内容'): recording.load(self.path)

    def test_portable_package(self):
        for name,total in [('gap',2),('whole',5)]:
            if name=='whole': self.splice()
            folder=self.work/name
            with ZipFile(self.p.package()) as z: z.extractall(folder)
            copy=recording.Recording(folder/'work',*recording.load(folder/'当前剪辑.film.json'))
            self.assertEqual(len(copy.shots()),total)
            self.assertEqual(copy.export(),self.p.export())
            if name=='gap':
                self.assertEqual(copy.ids,['154','155','156'])
                copy.change('splice',dict(rev=0,after='153',insert=True))
            self.assertEqual(len(copy.shots()),5)
            self.assertEqual(copy.shots()[1]['cues'][0]['end'],24)

    def test_render_and_cache(self):
        p=self.p
        def build():
            p.start('full')
            p.worker.join(90)
            self.assertEqual(p.job['phase'],'done',p.job)
            state=p.state()
            self.assertTrue(state['full']['ready'])
            return state
        first=build()
        self.assertEqual(first['full']['seconds'],2)
        self.assertFalse(first['allowed'])
        with self.assertRaises(Conflict): p.change('release',dict(rev=p.rev))
        self.splice()
        restored=build()
        self.assertEqual(restored['full']['seconds'],5)
        self.assertTrue(restored['allowed'])
        self.assertEqual(len(list((p.work/'segments').glob('*.mp4'))),5)
        self.assertEqual(self.splice(False)['full'],first['full'])
