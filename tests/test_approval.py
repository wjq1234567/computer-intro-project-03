import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from filmset import approval
from filmset.project import Conflict
from filmset.render import run, tool
from review_fixture import sample_plan
from studio import ApprovalStudio, StudioServer



class ApprovalTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work=Path(tmp.name)
        self.data=approval.validate(sample_plan())
        self.book=approval.Approval(self.work,self.data,None)

    def change(self,area='shots',action='edit',**data):
        return self.book.change(dict(action=action,area=area,rev=self.book.state['rev'],**data))

    def test_complete_timeline_and_cast(self):
        rows=self.data['shots']
        self.assertEqual(len(rows),105)
        self.assertEqual(sum(s['end']-s['start'] for s in rows),3903)
        self.assertEqual(len({s['section'] for s in rows}),7)
        self.assertEqual(approval.tc(3903,30),'02:10:03')
        self.assertEqual([sum(k in s['roles'] for s in rows) for k in ('girl','frog')],[43,31])
        self.assertEqual(self.data['cast']['frog']['model'],'whale')
        self.assertTrue(all(not r['roles'] for r in rows[74:]))
        md=approval.markdown(self.book.state)
        self.assertEqual(md.count('| EL-'),105)
        self.assertIn('青蛙 → **海蓝**',md)

    def test_adjacent_frame_bounds_are_atomic(self):
        self.change(id='EL-014',patch={'start':756})
        rows=self.book.state['shots']
        self.assertEqual((rows[12]['end'],rows[13]['start']),(756,756))
        for change in [dict(start=749),dict(start=790),dict(ref=790),dict(start=-1),dict(end=0),
                       dict(roles={'frog':{'x':0}}),dict(roles={'unlisted':{}}),dict(title='  ')]:
            with self.assertRaises(ValueError): self.change(id='EL-014',patch=change)
        self.assertEqual(self.book.state['rev'],1)
        self.assertEqual(self.book.state['shots'][12]['end'],756)
        self.assertEqual(self.data['shots'][12]['end'],755)

    def test_confirm_reopen_flag_edit_and_restart(self):
        self.change(id='EL-005',patch={'flag':True,'note':'尾鳍方向'})
        with self.assertRaises(ValueError): self.change(action='confirm')
        self.change(id='EL-005',patch={'flag':False})
        for area in approval.AREAS: self.change(area,'confirm')
        self.assertTrue(all(self.book.state['approved'].values()))
        self.change('cast',id='frog',patch={'detail':'spray','scale':95})
        self.assertFalse(self.book.state['approved']['cast'])
        self.assertTrue(self.book.state['approved']['palette'])
        self.assertTrue(self.book.state['approved']['shots'])
        self.change('palette',patch={'hair':'#fea542'})
        self.assertFalse(self.book.state['approved']['palette'])
        self.change('shots','reopen')
        restored=approval.Approval(self.work,self.data,None)
        self.assertEqual(restored.state,self.book.state)
        self.assertIn('尾鳍方向',approval.markdown(restored.state))
        self.assertFalse(any(restored.state['approved'].values()))
        self.assertFalse(list(self.work.rglob('*.mp4')))

    def test_reject_invalid_mutations_and_old_tabs(self):
        with self.assertRaises(Conflict): self.book.change(dict(rev=-1,action='confirm',area='shots'))
        for patch in [dict(model='invalid'),dict(detail='flower'),dict(name=''),dict(scale=True),
                      dict(scale=240),dict(source='XXX'),dict(model='lady')]:
            with self.assertRaises(ValueError): self.change('cast',id='frog',patch=patch)
        for patch in [dict(hair='#XYZ'),dict(hair='url(a)'),dict(other='#00ff00')]:
            with self.assertRaises(ValueError): self.change('palette',patch=patch)
        with self.assertRaises(ValueError): self.change(action='job')
        self.assertEqual(self.book.state['rev'],0)

    def test_only_matching_local_video_can_open(self):
        path=self.work/'example.mp4'
        path.write_bytes(b'fixture')
        manifest=self.work/'test.review.json'
        self.data['source'].update(file=path.name,sha256=approval.fingerprint(path))
        manifest.write_text(json.dumps(self.data),encoding='utf8')
        self.assertEqual(approval.load_plan(path),approval.load_plan(manifest))
        path.write_bytes(b'other')
        with self.assertRaises(ValueError): approval.load_plan(manifest)
        self.data['source']['file']='../example.mp4'
        manifest.write_text(json.dumps(self.data),encoding='utf8')
        with self.assertRaises(ValueError): approval.load_plan(manifest)

    def test_read_only_media_routes(self):
        with StudioServer(('127.0.0.1',0),ApprovalStudio) as server:
            server.project=self.book
            worker=Thread(target=server.serve_forever,daemon=True)
            worker.start()
            def send(path,post=None):
                req=Request('http://127.0.0.1:'+str(server.server_port)+path,
                            json.dumps(post).encode() if post is not None else None,
                            {'Content-Type':'application/json'})
                with urlopen(req,timeout=4) as result: return result.read()
            try:
                self.assertIn(b'approval.js',send('/'))
                self.assertEqual(json.loads(send('/api/state'))['rev'],0)
                reply=send('/api/review',dict(action='confirm',area='shots',rev=0))
                self.assertTrue(json.loads(reply)['approved']['shots'])
                self.assertIn('分镜稿已确认',send('/plan.md').decode())
                self.assertEqual(json.loads(send('/plan.json'))['rev'],1)
                for route,body in [('/api/job',{'target':'full'}),('/api/release',{}),
                                   ('/release.mp4',None),('/source/3903.jpg',None)]:
                    with self.assertRaises(HTTPError) as err: send(route,body)
                    self.assertEqual(err.exception.code,404)
            finally:
                server.shutdown()
                worker.join()

    def test_original_frame_extraction_when_source_available(self):
        if not tool(): self.skipTest('需要 FFmpeg')
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        source=Path(directory.name)
        video=source/self.data['source']['file']
        run([tool(),'-nostdin','-v','error','-f','lavfi','-i','testsrc2=s=96x54:r=30',
             '-frames:v','3903','-c:v','libx264','-preset','ultrafast',str(video)])
        self.data['source']['sha256']=approval.fingerprint(video)
        self.book.video=video
        self.book.prepare()
        self.assertEqual(len(list(self.book.cache.glob('*.jpg'))),105)
        pts=[self.data['shots'][i]['ref'] for i in (0,13,36,91,104)]
        refs=[self.book.still(n).read_bytes() for n in pts]
        for n in pts: self.book.still(n).unlink()
        self.assertEqual([self.book.still(n).read_bytes() for n in pts],refs)
        self.assertEqual(approval.fingerprint(video),self.data['source']['sha256'])
        self.assertFalse(list(self.work.rglob('*.mp4')))
