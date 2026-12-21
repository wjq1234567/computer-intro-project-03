import json
import tempfile
import unittest
from pathlib import Path

from filmset.project import Project,Conflict
from filmset.render import srt,poster,tool,run

class StudioTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work=Path(self.tmp.name)
        self.p=Project(self.work)

    def change(self,op,**data):
        return self.p.change(op,{'rev':self.p.rev,**data})

    def test_demo(self):
        state=self.p.state()
        shots=state['shots']
        self.assertEqual((len(shots),state['full']['seconds'],state['preview']['seconds']),(41,163.3,30))
        self.assertEqual((shots[20]['labelA'],shots[20]['labelB']),('紫光本来就少','人眼不敏感'))
        self.assertEqual(state['pending'],1)
        self.assertIn('00:02:43,300',srt(shots,'full'))
        self.assertIn('00:00:30,000',srt(shots,'preview'))
        self.assertEqual(len(set(s['key'] for s in shots)),41)
        with self.assertRaises(Conflict): self.change('release')

    def test_revisions(self):
        before=self.p.state()
        s=before['shots'][20]
        uid=s['unitId']
        poster(self.work,s,'lake')
        self.change('review',unitId=uid,id='c-0001',action='verify')
        new=self.change('edit',unitId=uid,shot=dict(s,title='新的一镜',duration=4))
        self.assertEqual(new['comments'][0]['state'],'open')
        self.assertNotEqual(new['full']['name'],before['full']['name'])
        self.assertEqual(new['preview']['name'],before['preview']['name'])
        self.assertEqual(new['shots'][21]['start'],85.7)
        self.assertEqual(new['shots'][19]['key'],before['shots'][19]['key'])
        with self.assertRaises(ValueError): self.change('review',unitId=uid,id='c-0001',action='verify')
        with self.assertRaises(Conflict): self.p.change('restore',{'rev':0,'unitId':uid,'index':0})
        self.p=Project(self.work)
        self.assertEqual(self.p.state()['shots'][20]['title'],'新的一镜')
        restored=self.change('restore',unitId=uid,index=0)
        self.assertEqual(restored['full']['name'],before['full']['name'])
        self.assertEqual(restored['shots'][20]['revision'],3)

    def test_input(self):
        s=self.p.shots()[0]
        for edit in [dict(spoken='  '),dict(duration=0),dict(duration=1.01),dict(effect='bad'),dict(scene='?')]:
            with self.assertRaises(ValueError): self.change('edit',unitId=s['unitId'],shot=s|edit)
        self.assertEqual(self.p.rev,0)
        script=self.work/'custom.jsonl'
        script.write_text('{"unitId":"../test","title":"a","spoken":"b"}',encoding='utf8')
        with self.assertRaises(ValueError): Project(self.work,script)

    @unittest.skipUnless(tool(),'needs ffmpeg')
    def test_pipeline(self):
        script=self.work/'custom.jsonl'
        rows=[dict(title='甲',spoken='测试甲',duration=1,effect='still'),
              dict(title='乙',spoken='测试乙',duration=1.2,effect='fade')]
        script.write_text('\n'.join(map(json.dumps,rows)),encoding='utf8')
        self.p=Project(self.work,script)
        self.change('settings',voice=False,captions=True)
        def build():
            self.p.start('full')
            self.p.worker.join(40)
            self.assertEqual(self.p.job['phase'],'done',self.p.job)
            full=self.p.state()['full']
            self.assertTrue(full['ready'])
            run([tool(),'-v','error','-xerror','-i',str(self.work/'render'/full['name']),'-f','null','-'])
            return {p.name:p.stat().st_mtime_ns for p in (self.work/'segments').glob('*.mp4')}
        files=build()
        self.assertEqual(len(files),2)
        uid='ch01-U001'
        review=self.change('review',unitId=uid,action='add',text='核对字幕')['comments'][0]
        args=dict(unitId=uid,id=review['id'])
        with self.assertRaises(Conflict): self.change('release')
        self.change('review',**args,action='reply',text='已核对')
        with self.assertRaises(Conflict): self.change('release')
        self.change('review',**args,action='verify')
        self.assertTrue(self.change('release')['released'])
        self.assertTrue(Project(self.work,script).state()['released'])
        self.assertFalse(self.change('review',**args,action='reopen')['released'])
        self.assertFalse(self.change('edit',unitId=uid,shot=self.p.shots()[0]|dict(title='甲改'))['full']['ready'])
        after=build()
        self.assertEqual(len(after),3)
        self.assertLessEqual(files.items(),after.items())

if __name__=='__main__':
    unittest.main()
