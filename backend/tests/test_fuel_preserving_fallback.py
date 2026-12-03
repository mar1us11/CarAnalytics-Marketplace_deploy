"""Unit tests verifying fuel-preserving year sliding window fallback in Risk Analysis & eval.py."""
from pathlib import Path
import sys
import unittest

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateTable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval import compute_market_baselines
from models import CarListing
from repositories.anomaly_comparisons import AnomalyComparisonsRepository


class FuelPreservingFallbackTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        # Listing and CarListing both map to `listings_cleaned` with extend_existing=True,
        # which attaches duplicate Index objects; emit CREATE TABLE directly for SQLite.
        with self.engine.begin() as conn:
            conn.execute(CreateTable(CarListing.__table__))
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.repo = AnomalyComparisonsRepository(self.db)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def _seed_rows(self, rows):
        for idx, r in enumerate(rows, start=1):
            self.db.add(CarListing(
                id=idx,
                url=f"https://999.md/ro/{idx}",
                brand=r["brand"],
                model=r["model"],
                generation=r["generation"],
                year=r["year"],
                price=r["price_eur"],
                price_eur=r["price_eur"],
                mileage=r["mileage"],
                engine=str(r["engine"]),
                fuel_type=r["fuel_type"],
                gearbox=r.get("gearbox", "Automată"),
                drivetrain=r.get("drivetrain", "4x4"),
                body_type=r.get("body_type", "SUV"),
            ))
        self.db.commit()

    def test_repo_prefers_fuel_preserving_plus_minus_2y_window_before_dropping_fuel(self):
        # Target: 2020 Hybrid (only 2 Hybrids in 2019..2021, but 6 more Hybrids in 2018 & 2022 -> 8 total in +-2y).
        # Meanwhile 2020 Petrol has 10 cars at much lower price (15,000 EUR vs Hybrid 25,000 EUR).
        # With min_samples=6, repository MUST widen to +-2y Hybrid instead of dropping fuel to 2020 Petrol!
        rows = []
        for _ in range(2):
            rows.append(dict(brand="Toyota", model="RAV4", generation="V", year=2020,
                             price_eur=25000.0, mileage=80000, engine=2.5, fuel_type="Hybrid"))
        for y in (2018, 2018, 2018, 2022, 2022, 2022):
            rows.append(dict(brand="Toyota", model="RAV4", generation="V", year=y,
                             price_eur=24500.0, mileage=90000, engine=2.5, fuel_type="Hybrid"))
        for _ in range(10):
            rows.append(dict(brand="Toyota", model="RAV4", generation="V", year=2020,
                             price_eur=15000.0, mileage=110000, engine=2.0, fuel_type="Benzină"))
        self._seed_rows(rows)

        prices = self.repo.get_prices("Toyota", "RAV4", "V", year=2020, fuel_type="Hybrid", engine=2.5, min_samples=6)
        chars = self.repo.get_characteristics("Toyota", "RAV4", "V", year=2020, fuel_type="Hybrid", engine=2.5, min_samples=6)

        self.assertEqual(len(prices), 8)
        self.assertTrue(all(float(p) >= 24000.0 for p in prices))
        self.assertEqual(len(chars), 8)
        self.assertTrue(all(c["fuel_type"] == "Hybrid" for c in chars))

    def test_repo_drops_fuel_type_only_after_fuel_plus_minus_2y_window_is_insufficient(self):
        # Only 3 Electric cars in +-2y (< min_samples=6), while 2020 Petrol has 8 cars.
        # Should fall back to dropping fuel_type and match exact year 2020 (all fuels = 9 cars).
        rows = []
        for y in (2018, 2020, 2022):
            rows.append(dict(brand="VW", model="Golf", generation="VII", year=y,
                             price_eur=14000.0, mileage=70000, engine=0.0, fuel_type="Electricitate"))
        for _ in range(8):
            rows.append(dict(brand="VW", model="Golf", generation="VII", year=2020,
                             price_eur=12500.0, mileage=120000, engine=1.5, fuel_type="Benzină"))
        self._seed_rows(rows)

        prices = self.repo.get_prices("VW", "Golf", "VII", year=2020, fuel_type="Electricitate", engine=None, min_samples=6)
        chars = self.repo.get_characteristics("VW", "Golf", "VII", year=2020, fuel_type="Electricitate", engine=None, min_samples=6)

        # Exact year 2020 all fuels = 1 Electric + 8 Petrol = 9
        self.assertEqual(len(prices), 9)
        self.assertEqual(len(chars), 9)
        self.assertEqual(sum(1 for c in chars if c["fuel_type"] == "Benzină"), 8)

    def test_eval_prefers_fuel_preserving_sliding_window_before_dropping_fuel(self):
        # Target row: 2020 Hybrid with only 2 Hybrids in 2020 (< 5),
        # plus 6 Hybrids in 2018/2019/2021/2022 -> 8 Hybrids in +-2y window (all ~25,000 EUR, ~12k km/yr).
        # Meanwhile 10 Petrol cars in 2020 are priced at ~14,000 EUR with ~25k km/yr.
        # eval.py MUST use the +-2y Hybrid window (~25,000 EUR, ~12k km/yr), NOT 2020 Petrol (~14,000 EUR)!
        rows = []
        rid = 1
        for y in (2020, 2020, 2018, 2018, 2019, 2021, 2022, 2022):
            age = max(1, 2026 - y)
            rows.append({
                "id": rid, "brand": "Toyota", "model": "RAV4", "generation": "V",
                "year": y, "engine": 2.5, "fuel_type": "Hybrid", "gearbox": "Automată",
                "price_eur": 25000.0, "mileage": age * 12000,
            })
            rid += 1
        for i in range(10):
            rows.append({
                "id": rid, "brand": "Toyota", "model": "RAV4", "generation": "V",
                "year": 2020, "engine": 2.0, "fuel_type": "Benzină", "gearbox": "Manuală",
                "price_eur": 14000.0, "mileage": 6 * 25000,
            })
            rid += 1

        full_df = pd.DataFrame(rows)
        target_df = full_df.iloc[[0]].copy()  # 2020 Hybrid
        out_df, _metrics_l1, _spam = compute_market_baselines(target_df, full_df)

        self.assertAlmostEqual(float(out_df.iloc[0]["med_price"]), 25000.0, delta=500.0)
        self.assertAlmostEqual(float(out_df.iloc[0]["med_annual_km"]), 12000.0, delta=500.0)

    def test_eval_drops_fuel_only_when_same_fuel_window_has_too_few_cars(self):
        # Only 2 Electric cars in +-2y (< 5), while 2020 Petrol has 8 cars at 13,000 EUR (~20k km/yr).
        # eval.py should fall back to L4 (exact year 2020, all fuels) -> ~13,000 EUR, ~20k km/yr.
        rows = []
        rid = 1
        for y in (2020, 2021):
            age = max(1, 2026 - y)
            rows.append({
                "id": rid, "brand": "VW", "model": "Golf", "generation": "VII",
                "year": y, "engine": 0.0, "fuel_type": "Electricitate", "gearbox": "Automată",
                "price_eur": 22000.0, "mileage": age * 8000,
            })
            rid += 1
        for i in range(8):
            rows.append({
                "id": rid, "brand": "VW", "model": "Golf", "generation": "VII",
                "year": 2020, "engine": 1.5, "fuel_type": "Benzină", "gearbox": "Manuală",
                "price_eur": 13000.0, "mileage": 6 * 20000,
            })
            rid += 1

        full_df = pd.DataFrame(rows)
        target_df = full_df.iloc[[0]].copy()  # 2020 Electric
        out_df, _metrics_l1, _spam = compute_market_baselines(target_df, full_df)

        self.assertAlmostEqual(float(out_df.iloc[0]["med_price"]), 13000.0, delta=500.0)
        self.assertAlmostEqual(float(out_df.iloc[0]["med_annual_km"]), 20000.0, delta=500.0)


if __name__ == "__main__":
    unittest.main()
