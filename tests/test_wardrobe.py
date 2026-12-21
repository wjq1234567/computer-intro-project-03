"""Static role uploads, source placement, cancellation and the approval boundary."""
import base64
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw

from filmset import approval, wardrobe
from filmset.project import Conflict
from review_fixture import sample_plan
from studio import ApprovalStudio, StudioServer



def sample():
    im = Image.new('RGB', (150, 120), '#dddddd')
    draw = ImageDraw.Draw(im)
    draw.rectangle((25, 20, 124, 99), '#fc7900')
    draw.rectangle((45, 39, 53, 50), '#151515')
    return wardrobe.png(im)


def answer():
    return dict(description='橘色方形角色', parts=[
        dict(color='#ff7700', path='M0 0 H100 V80 H0 Z'),
        dict(color='#242424', path='M20 20 L28 20 L28 30 L20 30 Z')])


class WardrobeTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.plan = sample_plan()
        self.book = approval.Approval(self.work, self.plan, self.work/'source.mp4')
        self.w = self.book.wardrobe
        self.addCleanup(self.w.close)
        self.b64 = base64.b64encode(sample()).decode()

    def upload(self):
        return self.w.dispatch('upload', dict(image=self.b64))

    def change(self, action, **fields):
        return self.book.change(dict(area='cast', action=action, rev=self.book.state['rev'], **fields))

    def test_upload_and_cut_are_not_approval_edits(self):
        original = self.book.path.read_bytes()
        with patch.object(wardrobe.rework, 'structured') as run:
            draft = self.upload()
            run.assert_not_called()
        self.assertEqual(draft['original']['width'], 150)
        clean = draft['clean']
        self.assertLess(clean['width'], 115)
        self.assertEqual(clean['kind'], 'picture')
        im = Image.open(BytesIO(base64.b64decode(clean['png'])))
        self.assertEqual(im.getpixel((25, 26)), (21, 21, 21, 255))
        self.assertEqual(original, self.book.path.read_bytes())
        self.assertEqual(list(self.work.rglob('*.png')), [])

    def test_reject_broken_large_invisible_and_animated_inputs(self):
        for value in (b'<svg/>', b'', b'\x00', wardrobe.png(Image.new('RGBA', (5, 7))),
                      wardrobe.png(Image.new('RGB', (8193, 2))), b'x'*(wardrobe.MAX_FILE+1)):
            with self.assertRaises(ValueError):
                wardrobe.read_picture(value)
        data = BytesIO()
        red, blue = [Image.new('RGB', (8, 8), c) for c in ('red', 'blue')]
        red.save(data, 'PNG', save_all=True, append_images=[blue], duration=100)
        with self.assertRaises(ValueError):
            wardrobe.read_picture(data.getvalue())
        with self.assertRaises(ValueError):
            self.w.dispatch('upload', dict(ref='../source.mp4'))
        with self.assertRaises(ValueError):
            self.w.dispatch('upload', dict(image='***'))
        self.assertEqual(self.book.state['rev'], 0)

    def test_both_crabs_and_levers_are_reversible_and_persistent(self):
        for area in approval.AREAS:
            self.book.change(dict(action='confirm', area=area, rev=self.book.state['rev']))
        catalog = self.w.catalog(self.book.state)
        ids = [uid for uid, targets in catalog['targets'].items() if 'crab' in targets]
        self.assertEqual(ids, ['EL-036', 'EL-069', 'EL-070'])
        self.assertEqual([uid for uid,t in catalog['targets'].items() if 'turtle' in t], ['EL-085','EL-086','EL-087'])
        self.assertEqual(len(catalog['targets']['EL-030']['snail']['copies']), 2)
        self.assertIn('tadpole', catalog['targets']['EL-046'])
        art = self.upload()['clean']
        doc = self.change('add', candidate=art['id'], name='Claude 吉祥物', scale=100, target='crab', shots=ids)
        code = next(k for k in doc['cast'] if k.startswith('extra_'))
        entries = [s['roles'][code] for s in doc['shots'] if code in s['roles']]
        self.assertEqual(entries[0]['x'], 272)
        self.assertEqual(entries[0]['copies'][0]['x'], 511)
        self.assertEqual([p['turn'] for p in entries], [0, 7, -12])
        self.assertEqual([s['props'] for s in doc['shots']], [s['props'] for s in self.plan['shots']])
        self.assertIsNone(doc['approved']['shots'])
        self.assertIsNone(doc['approved']['cast'])
        self.assertTrue(doc['approved']['palette'])
        self.assertIn('Claude 吉祥物 × 2', approval.markdown(doc))
        restored = approval.Approval(self.work, self.plan, None)
        self.assertEqual(restored.state, doc)
        self.assertIn('snail', wardrobe.available(doc['shots'][68]))
        self.assertNotIn('crab', wardrobe.available(doc['shots'][68]))
        with self.assertRaises(ValueError):
            self.change('add', candidate=art['id'], name='重复', scale=100, target='crab', shots=ids)
        self.assertEqual(doc, self.book.state)
        doc = self.change('remove', id=code)
        self.assertEqual(self.plan['shots'], doc['shots'])
        self.assertEqual(self.plan['cast'], doc['cast'])

    def test_single_shot_free_add_and_reassign_guarded_by_revision(self):
        art = self.upload()['original']
        payload = dict(candidate=art['id'], name='新形象', scale=95)
        for ids in [[], ['EL-036', 'EL-036'], ['EL-036', 'EL-014'], ['missing']]:
            with self.assertRaises(ValueError):
                self.change('add', **payload, target='crab', shots=ids)
        with self.assertRaises(ValueError):
            self.change('remove', id='girl')
        with self.assertRaises(ValueError):
            self.change('assign', id='frog', candidate='unknown', name='错', scale=80)
        self.assertEqual(self.book.state['rev'], 0)
        doc = self.change('add', **payload, target='crab', shots=['EL-036'])
        self.assertIn('crab', wardrobe.available(doc['shots'][69]))
        doc = self.change('add', **payload, target='free', shots=['EL-014'])
        self.assertEqual(len(doc['shots'][13]['roles']), len(self.plan['shots'][13]['roles'])+1)
        with self.assertRaises(Conflict):
            self.book.change(dict(rev=0, action='assign', area='cast', id='girl', **payload))
        doc = self.change('assign', **payload, id='girl')
        self.assertEqual(doc['cast']['girl']['art'], art)
        self.assertEqual(doc['cast']['frog'], self.plan['cast']['frog'])
        self.assertEqual(doc['shots'][13]['roles']['girl'], self.plan['shots'][13]['roles']['girl'])
        doc = self.change('edit', id='girl', patch=dict(model='lady', detail='pin'))
        self.assertEqual(doc['cast']['girl']['art'], art)
        self.assertEqual(list(self.work.rglob('*.mp4')), [])

    def test_ai_uses_one_normalized_image_and_only_returns_a_candidate(self):
        art = self.upload()['clean']
        data = dict(candidate=art['id'], instruction='保留眼睛')
        sent = []
        def mock(prompt, schema, images, stop, report):
            sent.append((prompt, schema, [p.read_bytes() for p in images]))
            return answer()
        with patch.object(wardrobe.rework, 'structured', mock):
            with self.assertRaises(ValueError):
                self.w.dispatch('generate', data)
            job = self.w.dispatch('generate', dict(data, consent=True))
            self.w.worker.join(3)
        self.assertEqual(len(sent), 1)
        prompt, schema, images = sent[0]
        self.assertEqual(images, [base64.b64decode(art['png'])])
        self.assertIn('保留眼睛', prompt)
        self.assertNotIn(self.plan['source']['file'], prompt)
        self.assertFalse(schema['additionalProperties'])
        result = self.w.dispatch('poll', dict(job=job['id']))
        self.assertEqual(result['phase'], 'done')
        self.assertEqual(self.book.state['rev'], 0)
        doc = self.change('assign', id='frog', candidate=result['art']['id'], name='形象', scale=100)
        self.assertEqual(doc['cast']['frog']['art']['parts'], answer()['parts'])

    def test_invalid_ai_and_cancel_leave_review_intact(self):
        art = self.upload()['clean']
        data = dict(candidate=art['id'], instruction='', consent=True)
        for unsafe in ['M0 0 H20Z"/><script>', 'M0 0 Q3 2 Z', 'M0 0 L500000 2 Z', 'url(file:///x)']:
            bad = answer()
            bad['parts'][0]['path'] = unsafe
            with self.assertRaises(ValueError):
                wardrobe.drawing(bad, art)
        with patch.object(wardrobe.rework, 'structured', return_value=bad):
            job = self.w.dispatch('generate', data)
            self.w.worker.join(3)
        self.assertEqual(self.w.dispatch('poll', dict(job=job['id']))['phase'], 'error')
        started = Event()
        def delayed(prompt, schema, images, stop, report):
            started.set()
            stop.wait(3)
            report(50, 'waiting')
            return answer()
        with patch.object(wardrobe.rework, 'structured', delayed):
            job = self.w.dispatch('generate', data)
            self.assertTrue(started.wait(2))
            with self.assertRaises(ValueError):
                self.w.dispatch('generate', data)
            self.w.dispatch('cancel', dict(job=job['id']))
            self.w.worker.join(3)
        self.assertEqual(self.w.dispatch('poll', dict(job=job['id']))['phase'], 'cancelled')
        self.assertEqual(self.book.state['rev'], 0)
        self.assertEqual(self.book.state['cast'], self.plan['cast'])

    def test_http_routes_are_local_and_scope_references_to_this_project(self):
        self.w.library.mkdir()
        (self.w.library/'样例.png').write_bytes(sample())
        (self.w.library/'skip.txt').write_text('no')
        (self.work/'hidden.png').write_bytes(sample())
        with StudioServer(('127.0.0.1', 0), ApprovalStudio) as server:
            server.project = self.book
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            def call(route, data=None, origin=None):
                headers = {'Content-Type': 'application/json'}
                if origin:
                    headers['Origin'] = origin
                req = Request('http://127.0.0.1:'+str(server.server_port)+route,
                              json.dumps(data).encode() if data else None, headers)
                with urlopen(req, timeout=5) as result:
                    return result.read()
            try:
                refs = json.loads(call('/api/wardrobe'))['refs']
                self.assertEqual([r['name'] for r in refs], ['样例'])
                self.assertTrue(call('/wardrobe/'+refs[0]['id']+'.png').startswith(b'\x89PNG'))
                path = '/api/wardrobe/upload'
                result = json.loads(call(path, dict(ref=refs[0]['id'])))
                self.assertEqual(result['original']['kind'], 'picture')
                with self.assertRaises(HTTPError) as error:
                    call(path, dict(image=self.b64), 'https://other.example')
                self.assertEqual(error.exception.code, 403)
                for route in ['/wardrobe/hidden.png', '/wardrobe/../hidden.png', '/api/wardrobe/generate']:
                    with self.assertRaises(HTTPError) as error:
                        call(route)
                    self.assertEqual(error.exception.code, 404)
                self.assertEqual(json.loads(call('/api/state'))['rev'], 0)
            finally:
                server.shutdown()
                worker.join()
