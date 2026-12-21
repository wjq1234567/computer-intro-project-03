import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from filmset import books, motion, rework, story
from filmset.project import Conflict, Project, validate
from filmset.render import ROOT
from studio import Studio, StudioServer


EXAMPLE = ROOT/'demo/风的来信.txt'
TEXT = EXAMPLE.read_text(encoding='utf8')
SMALL = '# 星光\n人物：小巡（机器人）\n## 森林\n小巡：我找到星星了！'


def element(shot, name):
    return next(l for l in shot['design']['layers'] if l['name']==name)


class BreakdownTest(unittest.TestCase):
    def test_example_assets_timing_and_motion(self):
        plan = story.analyze(TEXT)
        self.assertEqual(plan['title'], '风的来信')
        self.assertEqual({c['name']:c['model'] for c in plan['cast']},
                         {'阿橘':'cat', '小白':'rabbit', '海边山坡':'coast', '海湾灯塔':'beacon', '纸飞机':'plane'})
        self.assertEqual([s['action'] for s in plan['shots']], ['stay','send','fly','receive'])
        draft = story.compose(plan, 'lake')
        rows = draft['shots']
        self.assertEqual(draft['seconds'], 19.2)
        self.assertEqual(len({s['unitId'] for s in rows}), 4)
        self.assertEqual(len({element(s,'纸飞机')['asset'] for s in rows}), 1)
        self.assertIn('从左侧入画', draft['links'][2])
        for s in rows:
            self.assertEqual(validate(s)['design'], s['design'])
            first, last = (motion.pose(s,'lake',t,draft=True).tobytes() for t in (0,1))
            self.assertNotEqual(first, last)
            self.assertNotEqual(last, motion.pose(s,'night',1,draft=True).tobytes())
        for i,k in [(1,'阿橘'), (1,'纸飞机'), (3,'纸飞机'), (3,'海湾灯塔')]:
            start, end = element(rows[i],k), element(rows[i-1],k)
            self.assertEqual(start['parts'], end['parts'])
            for prop in ('x','y','angle','scale'):
                self.assertEqual(start[prop], end['keys'][-1][prop])

    def test_same_location_flight_and_reorder(self):
        plan = story.analyze(TEXT.replace('【海湾灯塔】',''))
        rows = story.compose(plan,'lake')['shots']
        path = []
        for s in rows[1:]:
            obj = element(s,'纸飞机')
            path.extend([obj['x'], *(f['x'] for f in obj['keys'])])
        self.assertEqual(path, sorted(path))
        plan['shots'].pop(2)
        shorter = story.compose(plan,'lake')['shots']
        self.assertEqual(element(shorter[-1],'纸飞机')['x'], element(shorter[-2],'纸飞机')['keys'][-1]['x'])
        self.assertNotEqual(element(shorter[-1],'纸飞机')['x'],element(rows[-1],'纸飞机')['x'])

    def test_dialogue_and_long_sentence(self):
        plan = story.analyze('\ufeff'+SMALL.replace('\n','\r\n')+'\n旁白：'+('长'*126)+'。')
        first, *rest = plan['shots']
        self.assertEqual((plan['title'],first['place'],first['lead'],first['spoken']), ('星光','森林','小巡','我找到星星了！'))
        self.assertEqual(first['prop'],'星星')
        self.assertEqual(''.join(s['spoken'] for s in rest), '长'*126+'。')
        self.assertTrue(all(len(s['spoken'])<=60 for s in rest))
        prose = story.analyze('小明和小红来到森林。小红向左走。')['shots']
        self.assertEqual((prose[0]['lead'],prose[0]['other'],prose[1]['lead'],prose[1]['action']),
                         ('小明','小红','小红','left'))

    def test_two_robots_tower_and_lamp_fit_one_shot(self):
        plan = story.analyze('人物：甲（机器人）、乙（机器人）\n【灯塔】\n甲拿着星灯走向乙。')
        shot = story.compose(plan,'paper')['shots'][0]
        self.assertEqual(plan['shots'][0]['action'],'meet')
        self.assertNotEqual(element(shot,'甲')['asset'],element(shot,'乙')['asset'])
        self.assertLessEqual(sum(len(l.get('parts',[l])) for l in shot['design']['layers']),motion.MAX_LAYERS)

    def test_validation_precedes_any_project_write(self):
        for text in [None, '\ufeff', '【灯塔】', '空'*6001, '晴天。'*61]:
            with self.assertRaises(ValueError): story.analyze(text)
        p = story.analyze(SMALL)
        s = p['shots'][0]
        for update in [dict(duration=True),dict(duration=2.45),dict(duration=65),dict(action='skip'),
                       dict(size='other'),dict(place='小巡'),dict(lead='不存在'),dict(other='小巡'),
                       dict(lead='',other='小巡'),dict(action='meet'),dict(prop='',action='send'),dict(spoken='')]:
            with self.subTest(update=update), self.assertRaises(ValueError):
                story.compose(p|dict(shots=[s|update]),'lake')
        for cast in [p['cast']*2,[p['cast'][0]|dict(model='coast'), *p['cast'][1:]]]:
            with self.assertRaises(ValueError): story.check(p|dict(cast=cast))
        with self.assertRaises(ValueError): story.compose(p,'red')


class BooksTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.root = Project(self.work)
        self.library = books.Books(self.root)
        self.addCleanup(self.library.close)

    def test_text_launch_keeps_initial_plan_and_history(self):
        file = self.work/'故事.md'
        file.write_text(SMALL,encoding='utf-8-sig')
        project = books.from_text(self.work,file)
        self.assertEqual(project.title,'星光')
        project.change('edit',dict(rev=0,unitId='story-001',shot=project.shots()[0]|dict(title='新镜头')))
        with patch.object(story,'analyze',side_effect=AssertionError):
            reopened = books.from_text(self.work,file)
        self.assertEqual(reopened.shots()[0]['title'],'新镜头')
        self.assertEqual(reopened.draft['text'],SMALL)
        self.assertNotEqual(reopened.draft['plan']['shots'][0]['title'],'新镜头')

    def test_codex_handoff_result_and_cancellation(self):
        op = self.library.dispatch
        with patch.object(rework,'structured',return_value=story.analyze(SMALL)) as invoke:
            data = dict(text=SMALL,style='night')
            task = op('handoff',data)
            self.assertIn('小巡',task['prompt'])
            local = op('analyze',data)
            invoke.assert_not_called()
            job = op('ai',data)
            self.library.worker.join(4)
            done = op('progress',dict(id=job['id']))
            self.assertEqual(done['result'],local)
            self.assertEqual(invoke.call_args.args[:3],(task['prompt'],books.schema(),[]))
        def pending(prompt,schema,images,stop,report):
            stop.wait(4)
            report(20,'取消')
        with patch.object(rework,'structured',side_effect=pending):
            job = op('ai',data)
            with self.assertRaises(Conflict): op('ai',data)
            with self.assertRaises(ValueError): op('cancel',{'id':'other'})
            op('cancel',job)
            self.library.worker.join(4)
            self.assertEqual(op('progress',job)['phase'],'cancelled')
        with patch.object(rework,'structured',return_value={}):
            job = op('ai',data)
            self.library.worker.join(4)
            self.assertEqual(op('progress',job)['phase'],'error')
        self.assertEqual(self.root.rev,0)
        self.assertFalse(self.library.folder.exists())

    def test_http_create_reopen_and_isolation(self):
        with StudioServer(('127.0.0.1',0),Studio) as server:
            server.project,server.books = self.root,self.library
            thread = Thread(target=server.serve_forever,daemon=True)
            thread.start()
            def request(route,data=None,raw=False):
                body = None if data is None else json.dumps(data).encode()
                url = 'http://127.0.0.1:'+str(server.server_port)+route
                with urlopen(Request(url,body,{'Content-Type':'application/json'}),timeout=10) as r:
                    return r.read() if raw else json.load(r)
            try:
                root = request('/api/state')
                draft = request('/api/story/analyze',dict(text=SMALL,style='night'))
                data = dict(text=SMALL,plan=draft['plan'],style='night')
                with self.assertRaises(HTTPError) as err: request('/api/story/create',data|dict(plan={}))
                self.assertEqual(err.exception.code,400)
                self.assertFalse(self.library.folder.exists())
                key = request('/api/story/create',data)['id']
                base = '/p/'+key
                self.assertIn(b'/story.js',request(base+'/',raw=True))
                project = self.library.open(key)
                project.worker.join(10)
                self.assertEqual(project.job['phase'],'done')
                state = request(base+'/api/state')
                self.assertEqual((state['title'],state['style'],state['missing']),('星光','night',0))
                shot = state['shots'][0]
                self.assertTrue(request(base+'/frames/'+shot['image'],raw=True).startswith(b'\x89PNG'))
                request(base+'/api/edit',dict(rev=0,unitId=shot['unitId'],shot=shot|dict(title='只改这里')))
                self.assertEqual(json.loads(request(base+'/storyboard.jsonl',raw=True))['title'],'只改这里')
                self.assertEqual(request(base+'/api/story/home')['source'],data)
                self.assertEqual(request('/api/story/home')['recent'][0]['id'],key)
                self.assertEqual(request('/api/state')['rev'],root['rev'])
                self.assertFalse(self.root.log.exists())
                with self.assertRaises(ValueError): self.library.open('../')
                with self.assertRaises(HTTPError): request('/p/'+'a'*32+'/api/state')
            finally:
                server.shutdown()
                thread.join()
        second = books.Books(self.root)
        self.addCleanup(second.close)
        self.assertEqual(second.open(key).shots()[0]['title'],'只改这里')
        self.assertEqual(second.open(key).rev,1)
