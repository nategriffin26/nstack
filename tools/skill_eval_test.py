"""Offline regressions: python3 -m unittest skill_eval_test from tools/."""
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import skill_eval as se


class SkillRouting(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        agent = self.home / '.omp' / 'agent'
        agent.mkdir(parents=True)
        (agent / 'config.yml').write_text('skills:\n  includeSkills:\n    - draw-*\n  ignoredSkills:\n    - draw-old*\n'
                                         '  manualSkills:\n    - draw-manual\n')
        self.enterContext(patch.multiple(se, HOME=self.home, OMP_AGENT=agent))
        self.model = self.enterContext(patch.object(se, 'model_call', side_effect=AssertionError('unexpected model call')))

    def skill(self, name, description='Draw a diagram.', flags='', installed=False):
        root = se.OMP_AGENT / 'skills' if installed else self.home / 'draft'
        path = root / name / 'SKILL.md'
        path.parent.mkdir(parents=True)
        path.write_text(f'---\nname: {name}\ndescription: {description}\n{flags}---\n')
        return path

    def test_catalog_keeps_late_triggers_without_a_model(self):
        description = 'Draw a diagram from a written description of the process. ' * 3 + 'Not for patent drawings.'
        self.skill('draw-flow', description, installed=True)
        self.assertIn(description, se.catalog('omp').text)

    def test_proposals_obey_the_same_visibility_rules_as_installed_skills(self):
        self.skill('draw-flow', installed=True)
        self.skill('draw-old-flow', installed=True)
        drafts = [self.skill('draw-flow', flags='hide: true\n'), self.skill('draw-new'), self.skill('outside'),
                  self.skill('draw-manual'), self.skill('draw-old-copy'),
                  self.skill('draw-user', flags='disable-model-invocation: true\n')]
        result = se.catalog('omp', drafts)
        self.assertEqual(result.visible, {'draw-new'})
        self.assertEqual(result.hidden, {'draw-flow', 'draw-manual', 'draw-user'})
        self.assertEqual(result.text.split('<skills>\n')[1], '- draw-new: Draw a diagram.\n</skills>')

    def test_inline_filters_and_disabled_skills_also_apply_to_drafts(self):
        (se.OMP_AGENT / 'config.yml').write_text(
            'skills:\n  includeSkills: [draw-*]\n  manualSkills: [draw-paper]\n'
            'disabledExtensions: ["skill:draw-box"]\n')
        drafts = [self.skill(n) for n in ('draw-flow', 'draw-box', 'draw-paper', 'other')]
        result = se.catalog('omp', drafts)
        self.assertEqual(result.visible, {'draw-flow'})
        self.assertEqual(result.hidden, {'draw-paper'})

    def test_dropping_a_required_skill_does_not_raise_the_score(self):
        self.model.side_effect = None
        self.model.return_value = '{"skills":[]}'
        cases = [{'id':'draw', 'request':'Draw it.', 'expect':['draw-flow']},
                 {'id':'none', 'request':'Hi.', 'expect':[]}]
        with ThreadPoolExecutor(1) as pool:
            results = se.score('model', 'omp', se.catalog('omp'), cases, 1, pool)
        with patch('builtins.print') as log:
            se.report('omp', 'proposed', results)
        self.assertIn('50.0%', log.call_args.args[0])

    def test_one_invalid_reply_cannot_erase_the_other_trials(self):
        self.model.side_effect = ['invalid', '{"skills":[]}']
        with ThreadPoolExecutor(1) as pool:
            result, = se.score('model', 'omp', se.catalog('omp'),
                               [{'id':'none', 'request':'Hi.', 'expect':[]}], 2, pool)
        self.assertEqual((result['passed'], result['runs']), (1, 2))
        self.assertEqual(result['picks'], [None, []])

    def test_absent_required_name_cannot_pass_or_cost_a_call(self):
        self.model.side_effect = None
        self.model.return_value = '{"skills":["outside"]}'
        case = {'id': 'missing', 'request': 'Draw it.', 'expect': ['outside']}
        with ThreadPoolExecutor(1) as pool:
            result, = se.score('model', 'omp', se.catalog('omp'), [case], 1, pool)
        self.assertEqual(result['runs'], 0)
        self.assertEqual(result['unavailable'], ['outside'])
        self.model.assert_not_called()

    def test_stale_allow_cannot_excuse_an_invented_route(self):
        self.skill('draw-flow', installed=True)
        self.model.side_effect = [json.dumps({'skills': picks}) for picks in (['draw-flow', 'outside'], ['draw-flow'])]
        case = {'id': 'draw', 'request': 'Draw it.', 'expect': ['draw-flow'], 'allow': ['outside']}
        with ThreadPoolExecutor(1) as pool:
            result, = se.score('model', 'omp', se.catalog('omp'), [case], 2, pool)
        self.assertEqual(result['passed'], 1)

    def test_malformed_reply_does_not_pass_a_negative_case(self):
        self.model.side_effect = None
        for value in ({}, {'skills': ''}, {'skills': {}}, {'skills': [False]}, [{'skills': []}]):
            self.model.return_value = json.dumps(value)
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                se.route('model', '', 'Read this.')
