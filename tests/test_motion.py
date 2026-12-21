import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer

from filmset import motion, rework
from filmset.project import Project, Conflict, mark, validate
from filmset.render import ROOT, frame_at, frames, ticks
from studio import Studio


def circle(**fields):
    return dict(type='circle', r=15, color='#ffffff', x=100, y=200) | fields


def design(**fields):
    return dict(background='#000000', layers=[circle(ease='linear', keys=[dict(t=1, x=1100)])]) | fields


class MotionTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.p = Project(self.work)
        self.original = self.p.shots()[0]
        self.uid = self.original['unitId']
        self.scene = validate(self.original | dict(scene='custom', effect='animate', design=design()))

    def change(self, op, **values):
        return self.p.change(op, dict(unitId=self.uid, rev=self.p.rev, **values))

    def test_model_data_is_bounded_and_declarative(self):
        invalid = [
            {}, design(base='day'), design(layers=[]), design(layers=[circle()]*65),
            design(src='https://example.org'), design(background='not-a-color'),
            dict(base='custom', layers=[circle()]), dict(base='unknown', layers=[circle()])
        ]
        for layer in [
            circle(type='script'), circle(r=0), circle(type='glow', r=901),
            circle(scale=11), circle(onload='cmd'), circle(color='url(test)'),
            circle(draw=1), circle(ease='unknown'), circle(x=True), circle(name=123),
            circle(keys=[dict(t=.8, x=0), dict(t=.8, x=1)]),
            circle(keys=[dict(t=.4, x=2), dict(t=.2, x=1)]),
            circle(keys=[dict(t=1, opacity=1.2)]), circle(keys=[dict(t=.5, url='foo')]),
            circle(keys=[dict(t=float('nan'), x=1)]),
            circle(keys=[dict(t=i/30, x=i) for i in range(21)]),
            dict(type='polygon', points=[[0, 0], [1, 1]], color='ink'),
            dict(type='arrow', points=[[0, 0], [1, None]], color='ink', width=3),
            dict(type='text', text='bad\ntext', size=15, color='gold')
        ]:
            invalid.append(design(layers=[layer]))
        for spec in invalid:
            with self.assertRaises(ValueError):
                self.change('edit', shot=self.scene | dict(design=spec))
        self.assertEqual(self.p.rev, 0)

    def test_independent_tracks_and_full_duration(self):
        track = circle(ease='linear', keys=[dict(t=0, opacity=0), dict(t=.5, y=100), dict(t=1, opacity=1)])
        pose = motion.sample(track, .25)
        self.assertEqual((pose['opacity'], pose['x'], pose['y']), (.25, 100, 150))
        self.assertEqual(motion.sample(track, .75)['y'], 100)
        self.assertEqual(motion.sample(circle(keys=[dict(t=1, scale=0)]), .5)['scale'], .5)
        self.assertEqual(motion.sample(circle(ease='out', keys=[dict(t=1, scale=0)]), .5)['scale'], .125)
        self.assertEqual(motion.trace([(0, 0), (1, 0), (1, 9)], .5), [(0, 0), (1, 0), (1, 4)])
        scene = self.scene | dict(duration=6.0)
        last = ticks(scene)-1
        still = motion.pose(scene, 'lake')
        self.assertIs(frame_at(scene, 'lake', last, still), still)
        self.assertIs(frame_at(scene | dict(effect='still'), 'lake', 0, still), still)
        self.assertEqual(frame_at(scene, 'lake', 0).getpixel((100, 200)), (255,)*3)
        self.assertEqual(frame_at(scene, 'lake', 143).getpixel((899, 200)), (255,)*3)
        self.assertEqual(still.getpixel((1100, 200)), (255,)*3)
        with patch('filmset.render.ticks', return_value=2):
            a, b = frames(scene, 'lake', still, 2, False)
        self.assertNotEqual(a, b)
        self.assertEqual(b, still.tobytes())

    def test_text_alpha_and_shapes(self):
        text = dict(type='text', text='$title', x=500, y=240, color='#ffffff', size=44, opacity=.1)
        im = motion.pose(self.scene | dict(design=design(layers=[text])), 'lake', draft=True)
        self.assertTrue(20 <= im.getextrema()[0][1] <= 27)
        layers = [
            dict(type='rect', color='ink', x=480, y=330, angle=30, w=500, h=50),
            dict(type='ring', color='accent', r=60, x=600, y=600, width=3),
            dict(type='glow', color='#ffbb77', x=-200, y=150, r=600, scale=2),
            dict(type='dots', color='gold', r=3, points=[[20, 20], [10, 50]]),
            dict(type='line', color='accent', width=2, points=[[0, 0], [200, 100]], draw=.5),
            dict(type='arrow', color='gold', width=6, points=[[400, 300], [900, 300]], draw=.8),
            dict(type='polygon', color='bg', points=[[0, 0], [120, 120], [250, 100]])
        ]
        spec = motion.validate(dict(base='day', layers=layers))
        im = motion.pose(self.scene | dict(design=spec), 'night', .8)
        self.assertEqual((im.mode, im.size), ('RGB', (1280, 720)))

    def test_roundtrip_and_invalidation(self):
        before = self.p.state()
        saved = self.change('edit', shot=self.scene)
        self.assertNotEqual(saved['shots'][0]['key'], self.original['key'])
        self.assertNotEqual(saved['full']['name'], before['full']['name'])
        self.assertEqual(saved['shots'][1]['clip'], before['shots'][1]['clip'])
        self.assertEqual(Project(self.work).shots()[0]['design'], self.scene['design'])
        key = mark(self.scene, 'lake')['key']
        self.assertEqual(key, mark(self.scene | dict(notes='补充'), 'lake')['key'])
        self.assertNotEqual(key, mark(self.scene | dict(design=design(bottom='ink')), 'lake')['key'])
        # Literal colors stay fixed. Bound colors follow the relevant palette.
        self.assertEqual(key, mark(self.scene, 'paper')['key'])
        themed = self.scene | dict(design=design(bottom='water'))
        self.assertNotEqual(mark(themed, 'lake')['key'], mark(themed, 'paper')['key'])
        with patch('filmset.project.MOTION_ID', 'new'):
            self.assertNotEqual(key, mark(self.scene, 'lake')['key'])
            self.assertEqual(self.original['key'], mark(self.original, 'lake')['key'])
        simple = self.change('edit', shot=self.scene | dict(scene=self.original['scene']))
        self.assertNotIn('design', simple['shots'][0])
        self.assertEqual(self.change('restore', index=1)['shots'][0]['key'], key)

    def test_rework_from_template_adopt_and_verify(self):
        cid = self.change('review', action='add', text='画一个移动的白球')['comments'][-1]['id']
        task = rework.assignment(self.p, [cid])
        self.assertIn('design', rework.schema(task)['properties']['items']['items']['properties']
                      ['changes']['items']['properties']['field']['enum'])
        change = dict(field='design', value=json.dumps(design()))
        changes = [change]
        answer = dict(ticket=task['ticket'], items=[dict(id=cid, decision='accept', reply='白球向右移动', changes=changes)])
        with self.assertRaises(ValueError):
            change['value'] = '{"layers":[{"type":"script"}]}'
            self.change('import', ids=[cid], answer=answer)
        change['value'] = json.dumps(design())
        changes.append(dict(field='scene', value='day'))
        with self.assertRaises(ValueError):
            self.change('import', ids=[cid], answer=answer)
        changes.pop()
        state = self.change('import', ids=[cid], answer=answer)
        self.assertEqual(validate(state['shots'][0]), validate(self.original))
        self.assertEqual(state['shots'][0]['version'], self.original['version'])
        self.assertEqual(state['shots'][0]['revision'], 1)
        group = state['rounds'][0]['groups'][0]
        self.assertNotEqual(group['beforeImage'], group['afterImage'])
        self.assertEqual(group['after']['scene'], 'custom')
        rid = state['rounds'][0]['id']
        with patch('filmset.project.MOTION_ID', 'new'):
            self.assertEqual(self.p.state()['rounds'][0]['groups'][0]['status'], 'stale')
            with self.assertRaises(Conflict):
                self.change('decide', id=rid, units=[self.uid], action='adopted')
        adopted = self.change('decide', id=rid, units=[self.uid], action='adopted')
        self.assertEqual(adopted['comments'][-1]['state'], 'replied')
        self.assertEqual(adopted['shots'][0]['design'], design())
        self.change('review', id=cid, action='verify')
        edited = self.change('edit', shot=self.scene | dict(design=design(layers=[circle(x=220)])))
        self.assertEqual(edited['comments'][-1]['state'], 'open')

    def test_preview_endpoint_read_only(self):
        with ThreadingHTTPServer(('127.0.0.1', 0), Studio) as http:
            http.project = self.p
            url = f'http://127.0.0.1:{http.server_port}'
            worker = Thread(target=http.serve_forever, daemon=True)
            worker.start()
            try:
                def post(t):
                    body = json.dumps(dict(shot=self.scene, t=t, captions=True)).encode()
                    return urlopen(Request(url+'/api/pose', data=body, headers={'Content-Type':'application/json'}), timeout=5)
                with post(.4) as frame:
                    self.assertEqual(frame.headers.get_content_type(), 'image/jpeg')
                    self.assertEqual(frame.read(2), b'\xff\xd8')
                with self.assertRaises(HTTPError) as err:
                    post(2)
                self.assertEqual(err.exception.code, 400)
                self.assertEqual(self.p.rev, 0)
                self.assertFalse(list((self.work/'frames').iterdir()))
            finally:
                http.shutdown()
                worker.join()

    def test_demo(self):
        p = Project(self.work, ROOT/'demo/月影追光.jsonl')
        self.assertEqual(p.state()['full']['seconds'], 18)
        self.assertEqual(len(p.shots()), 3)
        for s in p.shots():
            self.assertEqual(s['scene'], 'custom')
            self.assertIn('design', s)
            self.assertNotEqual(motion.pose(s, 'lake', 0, draft=True).tobytes(),
                                motion.pose(s, 'lake', 1, draft=True).tobytes())


if __name__ == '__main__':
    unittest.main()
