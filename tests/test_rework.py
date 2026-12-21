from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from filmset import rework
from filmset.project import Conflict, Project
from filmset.render import ROOT
from studio import load_exercise


class ReworkTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.p = Project(self.work)
        self.a = self.add('ch01-U001', '调整标题')
        self.b = self.add('ch01-U001', '调整左侧标签')
        self.c = self.add('ch01-U002', '核对时长')
        self.ids = [self.a, self.b, self.c]
        self.task = rework.assignment(self.p, self.ids)
        self.answer = {
            'ticket': self.task['ticket'],
            'items': [
                dict(id=self.b, decision='accept', reply='已改标签',
                     changes=[dict(field='labelA', value='物理')]),
                dict(id=self.a, decision='accept', reply='已改标题',
                     changes=[dict(field='title', value='抬头看天')]),
                dict(id=self.c, decision='partial', reply='调整时长',
                     changes=[dict(field='duration', value='4.8')]),
            ]
        }

    def change(self, op, **data):
        return self.p.change(op, dict(rev=self.p.rev, **data))

    def add(self, uid, text):
        return self.change('review', action='add', unitId=uid, text=text)['comments'][-1]['id']

    def stage(self):
        state = self.change('import', ids=self.ids, answer=self.answer)
        return state['rounds'][0]['id']

    def test_scope_and_coverage(self):
        self.assertEqual(len(self.task['shots']), 2)
        prompt = self.change('handoff', ids=self.ids)['prompt']
        self.assertNotIn('ch01-U021', prompt)
        self.assertNotIn(str(self.work), prompt)
        self.assertEqual(self.p.rev, 3)
        for ids in [[], [self.a]*2, ['missing'], ['c-0001'], [str(i) for i in range(13)]]:
            with self.assertRaises(ValueError):
                self.change('handoff', ids=ids)
        items = self.answer['items']
        for bad in [items[:-1], [items[0], items[0], items[-1]],
                    [items[0] | dict(id='x'), *items[1:]]]:
            with self.assertRaises(ValueError):
                self.change('import', ids=self.ids, answer=self.answer | dict(items=bad))
        self.assertFalse(self.p.rounds)
        self.assertEqual(self.p.rev, 3)

    def test_reject_bad_patches(self):
        items = self.answer['items']
        for field, value in [('chapter', 'bad'), ('unitId', 'x'), ('scene', 'nonexistent'),
                             ('title', '不同标题'), ('duration', 'NaN'), ('duration', '60.1'),
                             ('labelA', '大气光学'), ('spoken', '')]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                bad = items[0] | dict(changes=[dict(field=field, value=value)])
                self.change('import', ids=self.ids, answer=self.answer | dict(items=[bad, *items[1:]]))
        self.assertFalse(self.p.rounds)
        self.assertEqual(self.p.rev, 3)

    def test_preview_then_adopt_one(self):
        original = self.p.state()
        rid = self.stage()
        self.p = Project(self.work)
        preview = self.p.state()
        self.assertEqual(original['comments'], preview['comments'])
        self.assertEqual(original['full'], preview['full'])
        groups = preview['rounds'][0]['groups']
        self.assertNotEqual(groups[0]['beforeImage'], groups[0]['afterImage'])
        self.assertEqual(groups[1]['beforeImage'], groups[1]['afterImage'])
        for g in groups:
            self.assertTrue((self.work/'frames'/g['afterImage']).is_file())
        state = self.change('decide', id=rid, action='adopted', units=['ch01-U001'])
        self.assertEqual(state['shots'][0]['title'], '抬头看天')
        self.assertEqual(state['shots'][0]['labelA'], '物理')
        self.assertEqual(state['shots'][0]['revision'], 2)
        self.assertEqual(state['shots'][1]['revision'], 1)
        self.assertEqual(self.p.reviews[self.a]['state'], 'replied')
        self.assertEqual(self.p.reviews[self.b]['state'], 'replied')
        self.assertEqual(self.p.reviews[self.c]['state'], 'open')
        self.assertNotEqual(state['full']['name'], original['full']['name'])
        with self.assertRaises(Conflict):
            self.change('decide', id=rid, action='adopted', units=['ch01-U001'])
        self.change('decide', id=rid, action='discarded', units=['ch01-U002'])
        self.p = Project(self.work)
        self.assertEqual([g['status'] for g in self.p.state()['rounds'][0]['groups']], ['adopted','discarded'])
        self.assertEqual(self.p.reviews[self.c]['state'], 'open')
        self.change('review', action='verify', unitId='ch01-U001', id=self.a)
        self.assertEqual(self.p.reviews[self.a]['state'], 'verified')

    def test_stale_proposal_is_atomic(self):
        rid = self.stage()
        s = self.p.shots()[1]
        self.change('edit', unitId=s['unitId'], shot=s | dict(notes='人工补充'))
        old = self.p.rev
        with self.assertRaises(Conflict):
            self.change('decide', id=rid, action='adopted', units=['ch01-U001','ch01-U002'])
        self.assertEqual(self.p.rev, old)
        self.assertEqual(self.p.shots()[0]['revision'], 1)
        self.assertEqual(self.p.state()['rounds'][0]['groups'][1]['status'], 'stale')
        with self.assertRaises(ValueError):
            self.stage()

    def test_clarification_and_supplement(self):
        self.answer['items'][2].update(decision='clarify', changes=[], reply='想延长到几秒？')
        rid = self.stage()
        self.change('decide', id=rid, action='adopted', units=['ch01-U002'])
        self.assertEqual(self.p.reviews[self.c]['state'], 'open')
        with self.assertRaises(ValueError):
            self.change('review', action='verify', unitId='ch01-U002', id=self.c)
        self.change('review', action='supplement', text='延长至 5 秒', unitId='ch01-U002', id=self.c)
        self.assertIn('延长至 5 秒', self.change('handoff',ids=[self.c])['prompt'])

    def test_worker(self):
        def answer(task, images, stop, report):
            self.assertEqual(task, self.task)
            self.assertEqual(len(images), 2)
            return self.answer

        with patch.object(rework, 'invoke', side_effect=answer):
            self.change('propose', ids=self.ids, images=True)
            self.p.worker.join(15)
        self.assertEqual(self.p.job['phase'], 'done', self.p.job)
        self.assertEqual(self.p.state()['rounds'][0]['source'], 'Codex')
        self.assertEqual(self.p.shots()[0]['revision'], 1)

    def test_cancel(self):
        def waiting(task, images, stop, report):
            stop.wait(5)
            report(20, 'test')
            return self.answer

        with patch.object(rework,'invoke',side_effect=waiting):
            job = self.change('propose', ids=self.ids)['job']
            self.change('cancel', id=job['id'])
            self.p.worker.join(10)
        self.assertEqual(self.p.job['phase'], 'cancelled')
        self.assertFalse(self.p.rounds)
        self.assertEqual(self.p.rev, 3)

    def test_recorded_exercise_is_local_and_replayable(self):
        script = ROOT/'demo/返工练习.jsonl'
        with patch.object(rework, 'invoke') as invoke:
            project = Project(self.work/'exercise', script)
            load_exercise(project)
            reopened = Project(self.work/'exercise', script)
            load_exercise(reopened)
            invoke.assert_not_called()
        state = reopened.state()
        self.assertEqual(len(state['rounds']), 1)
        self.assertEqual(state['pending'], 2)
        group = state['rounds'][0]['groups'][0]
        self.assertEqual(group['before']['title'], '看一幅插图')
        self.assertEqual(group['after']['title'], '光与视觉')
        self.assertEqual(group['status'], 'ready')


if __name__ == '__main__':
    unittest.main()
