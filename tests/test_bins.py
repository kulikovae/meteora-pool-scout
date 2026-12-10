import math
import unittest

from pool_scout.bins import bid_ask_plan, bin_price, bins_for_drop, parse_drop
from pool_scout.fmt import price


class BinsTest(unittest.TestCase):
    def test_bins_for_common_drops(self):
        # ln(1 / (1 - d)) / ln(1.01), rounded up
        self.assertEqual(bins_for_drop(100, 0.5), 70)
        self.assertEqual(bins_for_drop(100, 0.6), 93)
        self.assertEqual(bins_for_drop(100, 0.7), 121)
        self.assertEqual(bins_for_drop(80, 0.6), 115)

    def test_exact_boundary_is_not_rounded_up(self):
        drop = 1 - 1.01**-50
        self.assertEqual(bins_for_drop(100, drop), 50)

    def test_invalid_input(self):
        for bad in (0, 1, -0.5, 1.5):
            with self.assertRaises(ValueError):
                bins_for_drop(100, bad)
        with self.assertRaises(ValueError):
            bins_for_drop(0, 0.5)

    def test_bin_price(self):
        self.assertAlmostEqual(bin_price(100.0, 100, 1), 101.0)
        self.assertAlmostEqual(bin_price(100.0, 100, -2), 100 / 1.01**2)

    def test_plan(self):
        plan = bid_ask_plan(100, 0.6)
        self.assertEqual(plan.bins, 93)
        self.assertAlmostEqual(sum(plan.weights), 1.0)
        self.assertEqual(list(plan.weights), sorted(plan.weights))  # deeper bins get more
        self.assertGreaterEqual(plan.covered_drop, 0.6)
        self.assertAlmostEqual(plan.covered_drop, 1 - 1.01**-93)
        # the average fill sits between the lowest bin and the current price
        self.assertTrue(1 - plan.covered_drop < plan.avg_fill < 1)
        self.assertAlmostEqual(plan.deeper_half_share, 0.75, delta=0.01)

    def test_avg_fill_matches_brute_force(self):
        plan = bid_ask_plan(250, 0.5)
        sol = plan.allocation(10.0)
        tokens = sum(a / bin_price(1.0, 250, -(k + 1)) for k, a in enumerate(sol))
        self.assertAlmostEqual(plan.avg_fill, 10.0 / tokens)

    def test_parse_drop_accepts_signed_percent(self):
        self.assertEqual(parse_drop(60), 0.6)
        self.assertEqual(parse_drop(-60), 0.6)

    def test_price_format(self):
        self.assertEqual(price(0.000015), "0.00001500")
        self.assertEqual(price(142.5), "142.5")
        self.assertEqual(price(0), "-")
        self.assertTrue(math.isclose(float(price(0.0123456)), 0.01235))


if __name__ == "__main__":
    unittest.main()
