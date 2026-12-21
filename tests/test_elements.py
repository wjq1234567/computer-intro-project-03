import copy
from itertools import combinations
import json
from pathlib import Path
import tempfile
import unittest

from PIL import ImageChops, ImageStat

from filmset import motion, palette, rework
from filmset.project import Project, Conflict, validate
from filmset.render import ROOT


class ElementTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.script = ROOT/'demo/月影追光.jsonl'
        self.p = Project(self.work, self.script)

    def change(self, op, **values):
        return self.p.change(op, dict(rev=self.p.rev, **values))

    @staticmethod
    def find(shot, asset='eclipse-moon'):
        return next(l for l in shot['design']['layers'] if l.get('asset') == asset)

    def test_every_shot_changes_visibly_for_each_preset(self):
        # Compare actual pixels, not just filenames or style names.
        for shot in self.p.shots():
            frames = [motion.pose(shot, k, draft=True) for k in palette.PRESETS]
            for a, b in combinations(frames, 2):
                difference = ImageStat.Stat(ImageChops.difference(a, b))
                self.assertGreater(sum(difference.mean)/3, 12, shot['unitId'])

    def test_targeted_tones_keep_unrelated_media_and_survive_export(self):
        initial = self.p.state()
        groups = initial['palette']['groups']
        self.assertEqual(groups['sky']['count'], 3)
        self.assertEqual(groups['land']['count'], 2)
        self.assertEqual(groups['subject']['count'], 0)
        new = self.change('style', style='lake', tones=dict(land='paper'))
        for i, (a, b) in enumerate(zip(initial['shots'], new['shots'])):
            self.assertEqual(a['clip']['name']==b['clip']['name'], i==1)
            self.assertEqual(a['key']==b['key'], i==1)
        self.assertNotEqual(new['full']['name'], initial['full']['name'])
        self.assertEqual(new['tones'], {'land':'paper'})
        self.assertEqual(Project(self.work, self.script).shots(), self.p.shots())
        exported = self.work/'export.jsonl'
        exported.write_text(self.p.export(), encoding='utf8')
        imported = Project(self.work/'other', exported)
        self.assertEqual(imported.shots(), self.p.shots())
        same = self.change('style', style='lake', tones=dict(land='lake'))
        self.assertEqual(same['full'], initial['full'])
        with self.assertRaises(ValueError):
            self.change('style', style='night', tones={'land':'x'})
        with self.assertRaises(ValueError):
            self.change('style', style='night', tones={'other':'lake'})

    def test_group_transforms_and_validation(self):
        part = dict(type='circle', color='trim', r=8, x=40, y=0)
        group = dict(type='group', category='prop', name='灯', asset='lamp', x=180, y=160,
                     parts=[part], keys=[dict(t=1, scale=2, angle=90, x=300)])
        scene = self.p.shots()[0] | dict(design=dict(background='#000000', layers=[group]))
        a = motion.pose(validate(scene), 'lake', 0, draft=True)
        b = motion.pose(validate(scene), 'lake', 1, draft=True)
        self.assertEqual(a.getpixel((220,160)), b.getpixel((300,240)))
        self.assertGreater(b.getpixel((300,240))[0], 200)
        self.assertEqual(b.getpixel((220,160)), (0,0,0))
        for bad in [[group, group], [group|dict(asset='../bad')], [group|dict(parts=[group])],
                    [group|dict(category='other')], [group|dict(parts=[])],
                    [group|dict(parts=[part]*64),part], [group|dict(parts=[part|dict(color='mystery')])]]:
            with self.assertRaises(ValueError):
                validate(scene | dict(design=dict(layers=bad)))

    def test_sync_is_atomic_and_keeps_instance_animation(self):
        before = self.p.shots()
        s = copy.deepcopy(before[0])
        layer = self.find(s)
        layer['parts'][0]['color'] = 'body'
        layer['keys'][-1]['x'] = 1000
        other_id = before[1]['unitId']
        self.change('review', unitId=other_id, action='add', text='检查月球轮廓')
        data = self.change('edit', unitId=s['unitId'], shot=s, sync=[layer['asset']])
        self.assertEqual(self.p.rev, 2)
        self.assertEqual([f['revision'] for f in data['shots']], [2, 2, 2])
        for i, updated in enumerate(data['shots']):
            current = self.find(updated)
            self.assertEqual(current['parts'][0]['color'], 'body')
            if i:
                old = self.find(before[i])
                self.assertEqual(current['keys'], old['keys'])
                self.assertEqual(current['scale'], old['scale'])
                self.assertEqual(old['parts'][0]['color'], 'moon')
        self.assertTrue(data['comments'][0]['changed'])
        self.assertEqual(Project(self.work, self.script).shots(), self.p.shots())
        with self.assertRaises(Conflict):
            self.p.change('edit', dict(unitId=s['unitId'], shot=s, sync=[layer['asset']], rev=1))
        restored = self.change('restore', unitId=s['unitId'], index=0)
        self.assertEqual(self.find(restored['shots'][1])['parts'][0]['color'], 'body')
        self.assertNotIn(layer['asset'], [l.get('asset') for l in restored['shots'][0]['design']['layers']])

    def test_local_edits_keep_links_for_motion_and_fork_appearance(self):
        before = self.p.shots()
        shot = copy.deepcopy(before[0])
        self.find(shot)['scale'] = .8
        moved = self.change('edit', unitId=shot['unitId'], shot=shot)
        self.assertEqual(self.find(moved['shots'][0])['scale'], .8)
        self.find(shot)['parts'][0]['color'] = 'tag'
        changed = self.change('edit', unitId=shot['unitId'], shot=shot)
        self.assertNotIn('eclipse-moon', [l.get('asset') for l in changed['shots'][0]['design']['layers']])
        self.assertEqual(self.p.shots()[1:], before[1:])
        self.assertEqual(self.find(shot)['asset'], 'eclipse-moon')

    def test_sync_validates_every_target_before_mutation(self):
        before = self.p.shots()
        row = copy.deepcopy(before[0])
        # First shot has 46 primitives and still fits, final shot has 48 and would overflow.
        self.find(row)['parts'].extend([dict(type='circle', color='tag', r=3)] * 17)
        validate(row)
        with self.assertRaisesRegex(ValueError, '64'):
            self.change('edit', unitId=row['unitId'], shot=row, sync=['eclipse-moon'])
        self.assertEqual(self.p.rev, 0)
        self.assertEqual(self.p.shots(), before)

    def test_rework_cannot_overwrite_other_instances(self):
        before = self.p.shots()
        row = copy.deepcopy(before[0])
        uid = row['unitId']
        cid = self.change('review', action='add', text='只改本镜月面', unitId=uid)['comments'][0]['id']
        self.find(row)['parts'][0]['color'] = 'trim'
        task = rework.assignment(self.p, [cid])
        self.assertIn('moon', task['colors'])
        answer = dict(ticket=task['ticket'], items=[dict(id=cid, decision='accept', reply='改为暖色',
                      changes=[dict(field='design', value=json.dumps(row['design']))])])
        state = self.change('import', ids=[cid], answer=answer)
        self.assertEqual(self.p.shots()[0]['revision'], 1)
        adopted = self.change('decide', id=state['rounds'][0]['id'], units=[uid], action='adopted')
        self.assertNotIn('eclipse-moon', [l.get('asset') for l in adopted['shots'][0]['design']['layers']])
        self.assertEqual(self.p.shots()[1:], before[1:])

    def test_story_has_shared_subject_prop_and_setting(self):
        p = Project(self.work/'story', ROOT/'demo/星灯归航.jsonl')
        self.assertEqual(p.state()['full']['seconds'], 13)
        self.assertEqual(p.state()['palette']['groups']['subject']['count'], 3)
        for ref in ('scout','lantern','clouds'):
            layers = [self.find(s, ref) for s in p.shots()]
            self.assertTrue(all(l['parts']==layers[0]['parts'] for l in layers))
            self.assertNotEqual(layers[0]['keys'], layers[1]['keys'])


if __name__=='__main__':
    unittest.main()
