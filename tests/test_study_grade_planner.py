"""Tests for Study Grade Planner (developer: Zeraig Amine)."""
import sys
import tempfile
import unittest
from datetime import date, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from study_grade_planner import Planner, PlannerError, needed_score, parse_day, render_html


class PlannerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.planner = Planner(Path(self.tmp.name) / "study.db")
        self.planner.add_subject("Math", 4)
        self.planner.add_subject("English", 2)

    def tearDown(self):
        self.planner.close()
        self.tmp.cleanup()


class TestSubjectsAndGrades(PlannerTestCase):
    def test_weighted_subject_average(self):
        self.planner.add_grade("Math", "Quiz 1", 14, 20, weight=1)
        self.planner.add_grade("Math", "Test 1", 10, 20, weight=2)
        # (70*1 + 50*2) / 3 = 56.666...
        self.assertAlmostEqual(self.planner.subject_average("Math"), 170 / 3)

    def test_mixed_scales(self):
        self.planner.add_grade("English", "Essay", 80, 100)
        self.planner.add_grade("English", "Oral", 15, 20)
        self.assertAlmostEqual(self.planner.subject_average("English"), 77.5)

    def test_overall_average_uses_coefficients(self):
        self.planner.add_grade("Math", "Quiz", 10, 20)      # 50%, coef 4
        self.planner.add_grade("English", "Essay", 16, 20)  # 80%, coef 2
        self.assertAlmostEqual(self.planner.overall_average(), (50 * 4 + 80 * 2) / 6)

    def test_subject_without_grades_is_ignored(self):
        self.planner.add_grade("Math", "Quiz", 12, 20)
        self.assertIsNone(self.planner.subject_average("English"))
        self.assertAlmostEqual(self.planner.overall_average(), 60.0)

    def test_duplicate_subject_rejected_case_insensitive(self):
        with self.assertRaises(PlannerError):
            self.planner.add_subject("math", 1)

    def test_score_above_max_rejected(self):
        with self.assertRaises(PlannerError):
            self.planner.add_grade("Math", "Quiz", 21, 20)

    def test_unknown_subject_rejected(self):
        with self.assertRaises(PlannerError):
            self.planner.add_grade("History", "Quiz", 10, 20)

    def test_nonpositive_coefficient_and_weight_rejected(self):
        with self.assertRaises(PlannerError):
            self.planner.add_subject("Art", 0)
        with self.assertRaises(PlannerError):
            self.planner.add_grade("Math", "Quiz", 10, 20, weight=0)


class TestNeededScore(unittest.TestCase):
    def test_reachable(self):
        # done: 50% with weight 1; remaining weight 1; target 70 -> need 90%
        result = needed_score(50.0, 1.0, 1.0, 70.0)
        self.assertEqual(result.status, "reachable")
        self.assertAlmostEqual(result.needed_percent, 90.0)

    def test_secured(self):
        result = needed_score(95.0, 1.0, 1.0, 40.0)
        self.assertEqual(result.status, "secured")
        self.assertEqual(result.needed_percent, 0.0)

    def test_impossible_reports_best_possible(self):
        result = needed_score(20.0, 1.0, 1.0, 90.0)
        self.assertEqual(result.status, "impossible")
        self.assertAlmostEqual(result.best_possible_percent, 60.0)

    def test_no_remaining_work(self):
        self.assertEqual(needed_score(80.0, 1.0, 0.0, 70.0).status, "secured")
        self.assertEqual(needed_score(60.0, 1.0, 0.0, 70.0).status, "impossible")

    def test_invalid_target_rejected(self):
        with self.assertRaises(PlannerError):
            needed_score(50.0, 1.0, 1.0, 101.0)


class TestHomeworkExamsTimetable(PlannerTestCase):
    def test_homework_sorted_and_completable(self):
        self.planner.add_homework("Later task", date(2027, 1, 10), "Math", "low")
        first = self.planner.add_homework("Soon task", date(2027, 1, 2), "Math", "high")
        rows = self.planner.homework()
        self.assertEqual([r["title"] for r in rows], ["Soon task", "Later task"])
        self.planner.complete_homework(first)
        self.assertEqual([r["title"] for r in self.planner.homework()], ["Later task"])
        self.assertEqual(len(self.planner.homework(include_done=True)), 2)

    def test_complete_unknown_homework_rejected(self):
        with self.assertRaises(PlannerError):
            self.planner.complete_homework(999)

    def test_exams_upcoming_only(self):
        self.planner.add_exam("Math", "Final", date(2027, 2, 1), "Room 3")
        self.planner.add_exam("Math", "Old test", date(2026, 1, 1))
        rows = self.planner.exams(today=date(2026, 12, 20))
        self.assertEqual([r["title"] for r in rows], ["Final"])

    def test_timetable_clash_detected(self):
        self.planner.add_slot("Math", "monday", time(8, 0), time(9, 0))
        with self.assertRaises(PlannerError):
            self.planner.add_slot("English", "mon", time(8, 30), time(9, 30))
        # Back-to-back is fine.
        self.planner.add_slot("English", "monday", time(9, 0), time(10, 0))
        self.assertEqual(len(self.planner.timetable()), 2)

    def test_timetable_end_before_start_rejected(self):
        with self.assertRaises(PlannerError):
            self.planner.add_slot("Math", "tuesday", time(9, 0), time(8, 0))

    def test_parse_day_prefix_and_invalid(self):
        self.assertEqual(parse_day("Wed"), "wednesday")
        with self.assertRaises(PlannerError):
            parse_day("funday")


class TestImportExport(PlannerTestCase):
    def test_csv_round_trip_creates_subjects(self):
        source = Path(self.tmp.name) / "in.csv"
        source.write_text(
            "subject,title,score,max_score,weight,date\n"
            "Math,Quiz 1,14,20,1,2026-12-01\n"
            "History,Map test,9,10,2,2026-12-02\n", encoding="utf-8")
        self.assertEqual(self.planner.import_grades_csv(source), 2)
        self.assertAlmostEqual(self.planner.subject_average("History"), 90.0)
        out = Path(self.tmp.name) / "out.csv"
        self.assertEqual(self.planner.export_grades_csv(out), 2)
        self.assertIn("History,Map test,9,10,2,2026-12-02", out.read_text(encoding="utf-8"))

    def test_bad_csv_imports_nothing(self):
        source = Path(self.tmp.name) / "bad.csv"
        source.write_text(
            "subject,title,score,max_score\nMath,Quiz,14,20\nMath,Broken,25,20\n",
            encoding="utf-8")
        with self.assertRaises(PlannerError):
            self.planner.import_grades_csv(source)
        self.assertEqual(self.planner.grades(), [])

    def test_summary_and_html_escape_user_text(self):
        self.planner.add_grade("Math", "<script>alert(1)</script>", 10, 20)
        self.planner.add_homework("<b>Read</b> chapter 4", date(2027, 1, 5), "Math")
        summary = self.planner.summary(today=date(2026, 12, 20))
        self.assertEqual(summary["overall_average_out_of_20"], 10.0)
        page = render_html(summary)
        self.assertIn("&lt;b&gt;Read&lt;/b&gt;", page)
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("Zeraig Amine", page)


if __name__ == "__main__":
    unittest.main()
