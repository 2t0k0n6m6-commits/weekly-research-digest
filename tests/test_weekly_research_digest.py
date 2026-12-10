"""weekly_research_digest.py のユニットテスト."""

from __future__ import annotations

import datetime as dt
import unittest

import weekly_research_digest as wrd


SAMPLE_AI_MD = """
### 🔬 ロボティクス・科学AI・実世界応用（1本）

| # | タイトル（クリックで本文へ） | 要点 | インパクト根拠 | 公開日 / 掲載誌 | リンク |
| :---: | :--- | :--- | :--- | :--- | :---: |
| 1 | [**強化学習を伴う生成拡散モデルを用いた逆材料設計の加速**](https://www.nature.com/articles/s42256-026-01334-5.pdf)<br>*Accelerating inverse materials design using generative diffusion models with reinforcement learning* | 結晶構造を生成するワークフローを開発。 | IF相当 36.2 / 統合スコア 62.0 | 2026-11-26 / Nature Machine Intelligence | [詳細](https://doi.org/10.1038/s42256-026-01334-5) |
"""

SAMPLE_XAFS_MD = """
### 1. Operando SQXAS and MLIP modeling of Ir oxide OER electrocatalysts
- **分野**: 🔭 計測技術・高度化 | **スコア**: 55.0 (IF相当 14.3)
- **掲載誌 / 公開日**: ACS Catalysis (2026-12-08) | **リンク**: [10.1021/acscatal.test01](https://doi.org/10.1021/acscatal.test01)
- **Abstract**: We combine operando XAS with machine learning interatomic potentials (MLIP) and DFT to reveal OER active sites in IrO2 electrocatalysts.
"""


class TestWeeklyResearchDigest(unittest.TestCase):
    def test_parse_merge_and_crossover(self) -> None:
        ai_recs = wrd.parse_report_markdown(SAMPLE_AI_MD, "ai", "2026-12-10")
        xafs_recs = wrd.parse_report_markdown(SAMPLE_XAFS_MD, "xafs", "2026-12-10")
        merged = wrd.merge_and_score_papers(ai_recs + xafs_recs)

        self.assertEqual(len(merged), 2)
        # XAFS x 触媒 x AI/ML の3軸交差点論文がトップになる
        self.assertEqual(len(merged[0].axes), 3)
        self.assertTrue(merged[0].is_crossover)
        self.assertAlmostEqual(merged[0].weekly_score, 80.0, places=1)
        # AI の逆材料設計論文も 2軸交差点
        self.assertTrue(merged[1].is_crossover)

        md = wrd.render_markdown(
            dt.date(2026, 12, 10),
            7,
            dt.datetime(2026, 12, 10, 21, 0, tzinfo=wrd.JST),
            merged,
            {"ai": 1, "xafs": 1, "inorg": 0},
            [],
        )
        self.assertIn("今週の必読 TOP 5", md)
        self.assertIn("分野交差点", md)
        self.assertIn("Nature Machine Intelligence", md)


if __name__ == "__main__":
    unittest.main()
