import random
import unittest
from ink_planner.procedural_data import propose, regenerate, MASK


class ProceduralData(unittest.TestCase):
    def test_wrapping_affine_and_linear_recurrences_preserve_every_word(self):
        affine = [(MASK - 8 + 13 * i) & MASK for i in range(97)]
        values = [7]
        for _ in range(96): values.append((1664525 * values[-1] + 1013904223) & MASK)
        for data, tag in [(affine, 1), (values, 2)]:
            recipes, _ = propose(data)
            self.assertTrue(any(r[0] == tag for r in recipes))
            for r in recipes: self.assertEqual(regenerate(r), data)

    def test_exact_periodic_and_shift_data_have_reusable_recipes(self):
        periodic = ([0, MASK, 17, 0x80000000] * 30)[:117]
        shift = [0x12345678]
        for _ in range(116):
            x = shift[-1]; x = (x ^ (x << 13)) & MASK
            x = x ^ (x >> 17); shift.append((x ^ (x << 5)) & MASK)
        for data, tag in [(periodic, 4), (shift, 3)]:
            recipes, _ = propose(data)
            self.assertTrue(any(r[0] == tag for r in recipes))
            for r in recipes: self.assertEqual(regenerate(r), data)

    def test_matching_prefix_is_not_admission_and_unknown_data_stays_raw(self):
        data = list(range(97)); data[-1] = MASK
        recipes, _ = propose(data)
        self.assertFalse(any(r[0] == 1 for r in recipes))
        rng = random.Random(1729); data = [rng.getrandbits(32) for _ in range(97)]
        recipes, _ = propose(data)
        self.assertEqual(recipes, [[0, len(data), *data]])

    def test_empty_data_and_exhausted_work_retain_the_exact_baseline(self):
        self.assertEqual(propose([])[0], [[0, 0]])
        data = [0] * 97
        recipes, receipt = propose(data, word_budget=0)
        self.assertEqual(recipes, [[0, len(data), *data]])
        self.assertEqual(receipt['checked_words'], 0)
        _, receipt = propose(data, word_budget=200)
        self.assertLessEqual(receipt['checked_words'], 200)

    def test_malformed_truncated_and_oversized_recipes_reject(self):
        for recipe in [[0, 3, 7], [1, 1, 0], [2, 1, 0, 1], [3, 1, 0, 0, 17, 5],
                       [3, 1, 0, 13, 32, 5], [4, 1, 0, 7], [9, 0], [0, True],
                       [0, 1, -1], [0, 1, 1 << 32]]:
            with self.subTest(recipe=recipe), self.assertRaises(ValueError): regenerate(recipe)
        with self.assertRaises(ValueError): regenerate([1, 10, 0, 1], maximum=9)
        with self.assertRaises(ValueError): regenerate([1, 1048577, 0, 1], maximum=MASK)
        self.assertEqual(regenerate([1, 1, 7, 1], maximum=MASK), [7])


if __name__ == '__main__': unittest.main()
