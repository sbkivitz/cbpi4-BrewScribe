import unittest

from cbpi4_BrewScribe.calculations import (
    LITERS_PER_US_GALLON,
    boil_off_required,
    dilution_water,
    dry_extract_pounds,
    efficiency_percent,
    flow_estimate,
    grain_potential,
    gravity_points,
)


class CalculationTests(unittest.TestCase):
    def test_sight_glass_example(self):
        result = flow_estimate(5, 6.5, 10, "us_gal", 12.5)
        self.assertAlmostEqual(result.rate_per_minute, 0.15)
        self.assertAlmostEqual(result.minutes_to_target, 40)
        self.assertEqual(result.volume_unit, "us_gal")

    def test_no_target_does_not_invent_an_arrival_time(self):
        self.assertIsNone(flow_estimate(5, 6.5, 10, "us_gal").minutes_to_target)

    def test_zero_flow_has_no_arrival_time_unless_at_target(self):
        self.assertIsNone(flow_estimate(5, 5, 10, "l", 6).minutes_to_target)
        self.assertEqual(flow_estimate(5, 5, 10, "l", 5).minutes_to_target, 0)

    def test_flow_away_from_target_has_no_arrival_time(self):
        self.assertIsNone(flow_estimate(6, 5, 10, "us_gal", 10).minutes_to_target)
        self.assertIsNone(flow_estimate(5, 6, 10, "us_gal", 4).minutes_to_target)

    def test_decreasing_volume_can_estimate_a_lower_target(self):
        result = flow_estimate(10, 9.5, 30, "us_gal", 8)
        self.assertAlmostEqual(result.minutes_to_target, 90)

    def test_flow_rejects_invalid_time_units_and_numbers(self):
        cases = [
            (5, 6, 0, "us_gal"),
            (5, 6, -1, "us_gal"),
            (5, 6, 10, "gal"),
            (5, float("nan"), 10, "l"),
            (True, 6, 10, "l"),
            (-1, 6, 10, "l"),
        ]
        for args in cases:
            with self.subTest(args=args), self.assertRaises(ValueError):
                flow_estimate(*args)

    def test_gravity_points_and_liter_conversion(self):
        self.assertAlmostEqual(gravity_points(10, 1.050, "us_gal"), 500)
        self.assertAlmostEqual(
            gravity_points(10 * LITERS_PER_US_GALLON, 1.050, "l"), 500
        )

    def test_recipe_potential_requires_explicit_grain_yields(self):
        self.assertEqual(grain_potential([(10, 37), (5, 35)]), 545)
        with self.assertRaises(ValueError):
            grain_potential([])
        with self.assertRaises(ValueError):
            grain_potential([(10, 0)])

    def test_efficiency_is_not_silently_clamped(self):
        self.assertAlmostEqual(efficiency_percent(400, 500), 80)
        self.assertAlmostEqual(efficiency_percent(550, 500), 110)
        with self.assertRaises(ValueError):
            efficiency_percent(400, 0)

    def test_numeric_overflow_is_reported_instead_of_returning_infinity(self):
        cases = [
            (flow_estimate, (0, 1e308, 1e-300, "l")),
            (flow_estimate, (0, 1e-300, 1, "l", 1e308)),
            (gravity_points, (1e308, 1.5, "us_gal")),
            (efficiency_percent, (1e308, 1e-300)),
            (dilution_water, (1e308, 1.5, 1.0000000000000002, "us_gal")),
            (dry_extract_pounds, (1e308, 1.040, 1.050, 1e-300, "us_gal")),
            (flow_estimate, (0, 10 ** 400, 1, "l")),
        ]
        for function, args in cases:
            with self.subTest(function=function.__name__), self.assertRaises(ValueError):
                function(*args)
        self.assertAlmostEqual(efficiency_percent(1e308, 1e308), 100)

    def test_dilution_preserves_extract(self):
        added = dilution_water(10, 1.050, 1.040, "us_gal")
        self.assertAlmostEqual(added, 2.5)
        self.assertAlmostEqual(
            gravity_points(10, 1.050, "us_gal"),
            gravity_points(10 + added, 1.040, "us_gal"),
        )

    def test_boil_off_preserves_extract(self):
        lost = boil_off_required(10, 1.040, 1.050, "us_gal")
        self.assertAlmostEqual(lost, 2)
        self.assertAlmostEqual(
            gravity_points(10, 1.040, "us_gal"),
            gravity_points(10 - lost, 1.050, "us_gal"),
        )

    def test_correction_volume_uses_requested_unit(self):
        self.assertAlmostEqual(
            dilution_water(10, 1.050, 1.040, "l"), 2.5
        )
        self.assertAlmostEqual(boil_off_required(10, 1.040, 1.050, "l"), 2)

    def test_dme_requires_product_yield_and_fixed_final_volume(self):
        expected = 100 / 44
        self.assertAlmostEqual(dry_extract_pounds(10, 1.040, 1.050, 44, "us_gal"), expected)
        self.assertAlmostEqual(
            dry_extract_pounds(10 * LITERS_PER_US_GALLON, 1.040, 1.050, 44, "l"),
            expected,
        )
        with self.assertRaises(ValueError):
            dry_extract_pounds(10, 1.040, 1.050, 0, "us_gal")

    def test_no_change_needed_produces_zero_recommendation(self):
        self.assertEqual(dilution_water(10, 1.050, 1.050, "us_gal"), 0)
        self.assertEqual(boil_off_required(10, 1.050, 1.050, "us_gal"), 0)
        self.assertEqual(dry_extract_pounds(10, 1.050, 1.050, 44, "us_gal"), 0)

    def test_impossible_corrections_are_reported(self):
        cases = [
            (dilution_water, (10, 1.040, 1.050, "us_gal")),
            (dilution_water, (10, 1.040, 1.000, "us_gal")),
            (boil_off_required, (10, 1.050, 1.040, "us_gal")),
            (boil_off_required, (10, 1.000, 1.050, "us_gal")),
            (dry_extract_pounds, (10, 1.050, 1.040, 44, "us_gal")),
            (gravity_points, (10, 1050, "us_gal")),
        ]
        for function, args in cases:
            with self.subTest(function=function.__name__, args=args), self.assertRaises(ValueError):
                function(*args)


if __name__ == "__main__":
    unittest.main()
