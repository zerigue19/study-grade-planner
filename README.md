# Study Grade Planner

**Developer: Zeraig Amine** · Version 1.0.0 · MIT License

An offline planner for students and parents: subjects with coefficients,
weighted grades, homework, exam countdowns and a weekly timetable — all in
one local SQLite file. No account, no network, no subscription, and no
limits on how many subjects, grades or tasks you keep.

Most student planner apps cap their free plans (a few tasks, one semester,
a handful of grades per class) and keep your data on their servers. This
tool runs entirely on your computer with Python's standard library only.

## Features

- **Subjects with coefficients** (e.g. Math ×4, English ×2), the way many
  school systems weight the overall average.
- **Weighted grades on any scale** — `/20`, `/100`, `/10` — each with its
  own weight (a quiz counts less than a term test).
- **Subject average and overall weighted average**, shown `/20` and as a
  percent.
- **"What do I need?" calculator**: given a target average and the total
  weight of the assessments still to come, it tells you the average score
  you need — or that the target is already secured, or no longer reachable
  (with the best average still possible).
- **Homework** with due dates and priorities, overdue items flagged.
- **Exam countdowns** and a **weekly timetable** with clash detection
  (back-to-back lessons are fine, overlapping ones are rejected).
- **CSV import/export** of grades (a bad row imports nothing), **JSON
  export**, and a **printable HTML report** for parents' meetings.

## Requirements

Python 3.10 or newer. No third-party packages.

## Quick start

```bash
python study_grade_planner.py --db study.db add-subject Math --coefficient 4
python study_grade_planner.py --db study.db add-subject English --coefficient 2
python study_grade_planner.py --db study.db add-subject Physics --coefficient 3
python study_grade_planner.py --db study.db import-grades examples/grades.csv
python study_grade_planner.py --db study.db report
```

Real output from the bundled example:

```text
Imported 4 grade(s) from examples/grades.csv.
Study Grade Planner report — 2026-12-20  (developer Zeraig Amine)
Overall weighted average: 14.56 / 20  (72.8%)
  English                  coef 2   1 grade(s)   16.00 / 20  (80.0%)
  Math                     coef 4   2 grade(s)   12.00 / 20  (60.0%)
  Physics                  coef 3   1 grade(s)   17.00 / 20  (85.0%)
Open homework: 1   Upcoming exams: 1
  exam 2027-01-15  Math — Term exam (in 26 day(s))
```

### What do I need on the remaining work?

```bash
python study_grade_planner.py --db study.db needed Math --target 70 --remaining-weight 3
# To reach 14.00/20 in Math, you need an average of 16.00/20 (80.0%)
# on the remaining work (total weight 3).
```

`--target` is in percent (70% = 14/20). Add `--remaining-max 100` if the
remaining assessments are graded out of 100.

### Homework, exams, timetable

```bash
python study_grade_planner.py --db study.db add-homework "Exercises page 42" --due 2026-12-22 --subject Math --priority high
python study_grade_planner.py --db study.db homework
python study_grade_planner.py --db study.db done 1
python study_grade_planner.py --db study.db add-exam Math "Term exam" --date 2027-01-15 --room "Room 3"
python study_grade_planner.py --db study.db exams
python study_grade_planner.py --db study.db add-slot Math monday 08:00 09:00 --room "Room 3"
python study_grade_planner.py --db study.db timetable
```

### Grades one by one, and exports

```bash
python study_grade_planner.py --db study.db add-grade Math "Quiz 2" 15 20 --weight 1
python study_grade_planner.py --db study.db grades Math
python study_grade_planner.py --db study.db export-grades grades-export.csv
python study_grade_planner.py --db study.db export-json summary.json
python study_grade_planner.py --db study.db export-html report.html
```

CSV import format (header required, `weight` and `date` optional):

```csv
subject,title,score,max_score,weight,date
Math,Quiz 1,14,20,1,2026-12-01
```

Subjects named in the CSV that do not exist yet are created with
coefficient 1. The whole file is validated before anything is imported.

## Tests

```bash
python -m unittest discover -s tests -v
```

22 tests cover weighted averages, coefficient weighting, the needed-score
calculator (reachable / secured / impossible), homework ordering, exam
filtering, timetable clashes, CSV round-trip and all-or-nothing import,
and HTML escaping of user text.

## Limits

- One student per database file; use a separate `--db` file per child.
- Averages follow the coefficient/weight model described above; schools
  with different rules (dropped lowest grade, category caps) are not
  modelled.
- No reminders or notifications — run `homework` / `exams` to check.

## License

MIT — see [LICENSE](LICENSE). Developer: **Zeraig Amine**.
