"""Advisory ordering cannot replace admission or monopolise proof slots."""
import unittest
from unittest.mock import patch
from ink_planner.inner_advice import InnerAdvice
from ink_planner.semantic_search import condition_candidates, search


def variable(name='x', width='U32'):
    return dict(sort={'Value': width}, node={'Free': name})


def operation(name, value):
    return dict(sort=value['sort'], node={'Op': [name, [value]]})


class InnerAdviceTests(unittest.TestCase):
    def fixture(self):
        x = variable()
        goal = dict(**{'from': operation('call:witness', x), 'to': x})
        impossible = dict(**{'from': x, 'to': operation('call:unknown', x)})
        objects = {f'bad{i}': dict(params={'x': x['sort']}, conditions=[impossible], **goal) for i in range(6)}
        objects['good'] = dict(params={'x': x['sort']}, conditions=[], **goal)
        return x, goal, objects

    def test_advice_reaches_later_support_with_same_global_check_budget(self):
        x, goal, objects = self.fixture()
        objects['root'] = dict(params={'x': x['sort']}, conditions=[goal],
                               **{'from': operation('call:main', x), 'to': x})
        def check(apps):
            p = apps[-1]['premises'][0]
            return isinstance(p, dict) and p.get('Use', {}).get('law') == 'good'
        args = (dict(functions={'run': operation('call:main', variable('input'))}),
                dict(roots=['root'], objects=objects), check)
        ordinary, old = search(*args, budget=4)
        advised, new = search(*args, budget=4, inner_advice=InnerAdvice())
        self.assertEqual(ordinary, [])
        self.assertEqual(advised[-1]['premises'][0]['Use']['law'], 'good')
        self.assertLessEqual(new['attempts'], old['attempts'])

    def test_every_other_support_slot_preserves_catalogue_order(self):
        _, goal, objects = self.fixture()
        proposals = condition_candidates(goal, dict(objects=objects), limit=6,
                                        advice=InnerAdvice())
        ids = [p['Use']['law'] for p in proposals if isinstance(p, dict) and 'Use' in p]
        self.assertEqual(ids[:3], ['bad0', 'good', 'bad1'])
        hostile = InnerAdvice({'conditions': -100.0})
        proposals = condition_candidates(goal, dict(objects=objects), limit=6, advice=hostile)
        ids = [p['Use']['law'] for p in proposals if isinstance(p, dict) and 'Use' in p]
        self.assertEqual(ids[:3], ['bad0', 'bad1', 'bad2'])

    def test_advised_invalid_proofs_never_change_baseline(self):
        x, goal, objects = self.fixture()
        objects['root'] = dict(params={'x': x['sort']}, conditions=[goal],
                               **{'from': operation('call:main', x), 'to': x})
        apps, receipt = search(dict(functions={'run': operation('call:main', x)}),
            dict(roots=['root'], objects=objects), lambda _: False,
            budget=4, inner_advice=InnerAdvice())
        self.assertEqual(apps, [])
        self.assertEqual(receipt['initial_cost'], receipt['selected_cost'])
        self.assertLessEqual(receipt['attempts'], 4)

    def test_typed_retrieval_and_refresh_preserve_ordinary_candidates(self):
        _, goal, objects = self.fixture()
        objects['other_width'] = dict(objects['good'], params={'x': {'Value': 'U64'}},
            **{'from': operation('call:witness', variable(width='U64')), 'to': variable(width='U64')})
        advice = InnerAdvice()
        first = condition_candidates(goal, dict(objects=objects), limit=16, advice=advice)
        ordinary = condition_candidates(goal, dict(objects=objects), limit=16)
        key = lambda p: __import__('json').dumps(p, sort_keys=True)
        self.assertEqual(set(map(key, first)), set(map(key, ordinary)))
        objects['new'] = dict(objects['good'])
        updated = condition_candidates(goal, dict(objects=objects), limit=32, advice=advice)
        self.assertIn('new', [p['Use']['law'] for p in updated if isinstance(p, dict) and 'Use' in p])

    def test_large_match_set_falls_back_without_consuming_ordinary_work(self):
        _, goal, objects = self.fixture()
        advice = InnerAdvice()
        with patch.object(advice, 'MAX_MATCHES', 1):
            actual = condition_candidates(goal, dict(objects=objects), advice=advice)
        self.assertEqual(actual, condition_candidates(goal, dict(objects=objects)))

    def test_history_and_model_are_bounded(self):
        for weights in [{'unknown': 1}, {'conditions': float('nan')}, {'conditions': True}, {'conditions': 1e100}, {'conditions': 10**1000}]:
            with self.assertRaises(ValueError):
                InnerAdvice(weights)
        advice = InnerAdvice()
        for i in range(300):
            advice.observe({'Use': {'law': str(i), 'premises': []}}, False)
        self.assertEqual(len(advice.history), advice.MAX_HISTORY)

    def test_large_index_retains_ordinary_search(self):
        _, goal, objects = self.fixture()
        advice = InnerAdvice()
        with patch.object(advice, 'MAX_INDEX_BYTES', 1):
            actual = condition_candidates(goal, dict(objects=objects), advice=advice)
        self.assertEqual(actual, condition_candidates(goal, dict(objects=objects)))
        self.assertEqual(advice.index, {})

    def test_original_source_facts_survive_multiple_support_attempts(self):
        _, goal, objects = self.fixture()
        facts=[dict(**{'from':variable('known'),'to':variable('known')})]
        class Recording(InnerAdvice):
            def __init__(self):super().__init__();self.facts=[]
            def order(self,goal,rows,premises,*args):
                self.facts.append(premises)
                return rows
        advice=Recording()
        condition_candidates(goal,dict(objects=objects),limit=8,advice=advice,
                             premises=facts,_advised_lane=True)
        self.assertGreater(len(advice.facts),2)
        self.assertTrue(all(row==facts for row in advice.facts))


if __name__ == '__main__':
    unittest.main()
