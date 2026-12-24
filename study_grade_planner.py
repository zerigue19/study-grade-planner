#!/usr/bin/env python3
"""Study Grade Planner - offline grades, homework, exams and timetable.

Developer: Zeraig Amine
License: MIT

A single-file, zero-dependency Python tool for students and parents.
Everything is stored in a local SQLite database: no account, no network,
no subscription, and no limits on subjects, grades or tasks.

Highlights:
- Subjects with coefficients, weighted grades on any scale (e.g. /20, /100).
- Subject average and overall weighted average, shown /20 and as a percent.
- "What do I need?" calculator: the score required on the remaining
  assessments to reach a target average.
- Homework with due dates and priorities, exam countdowns, and a weekly
  timetable with overlap detection.
- CSV import/export of grades, JSON export, and a printable HTML report.
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import sqlite3
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

APP_NAME = "Study Grade Planner"
VERSION = "1.0.0"
DEVELOPER = "Zeraig Amine"
MAX_TEXT = 200
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
PRIORITIES = ("low", "normal", "high")


class PlannerError(ValueError):
    """Raised for invalid user input with a clear, actionable message."""


def _clean_text(value: str, field: str) -> str:
    text = " ".join(str(value).split())
    if not text:
        raise PlannerError(f"{field} must not be empty.")
    if len(text) > MAX_TEXT:
        raise PlannerError(f"{field} must be at most {MAX_TEXT} characters.")
    return text


def _positive(value: float, field: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise PlannerError(f"{field} must be a number.") from None
    if number <= 0:
        raise PlannerError(f"{field} must be greater than zero.")
    return number


def parse_date(value: str, field: str = "date") -> date:
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except (ValueError, AttributeError):
        raise PlannerError(f"{field} must use YYYY-MM-DD format, got {value!r}.") from None


def parse_clock(value: str, field: str = "time") -> time:
    try:
        return datetime.strptime(value.strip(), "%H:%M").time()
    except (ValueError, AttributeError):
        raise PlannerError(f"{field} must use HH:MM format, got {value!r}.") from None


def parse_day(value: str) -> str:
    day = str(value).strip().lower()
    if day in DAYS:
        return day
    matches = [d for d in DAYS if d.startswith(day)] if day else []
    if len(matches) == 1:
        return matches[0]
    raise PlannerError(f"day must be one of: {', '.join(DAYS)}.")


@dataclass(frozen=True)
class NeededResult:
    status: str  # "secured", "reachable" or "impossible"
    needed_percent: float | None
    best_possible_percent: float
    worst_possible_percent: float


def needed_score(earned_weighted_percent: float, done_weight: float,
                 remaining_weight: float, target_percent: float) -> NeededResult:
    """Score needed on remaining work to reach a target average.

    ``earned_weighted_percent`` is sum(percent * weight) for finished work.
    """
    if done_weight < 0 or remaining_weight < 0:
        raise PlannerError("weights must not be negative.")
    if done_weight + remaining_weight <= 0:
        raise PlannerError("total weight must be greater than zero.")
    if not 0 <= target_percent <= 100:
        raise PlannerError("target must be between 0 and 100 percent.")
    total = done_weight + remaining_weight
    worst = earned_weighted_percent / total
    best = (earned_weighted_percent + 100.0 * remaining_weight) / total
    if remaining_weight == 0:
        status = "secured" if worst >= target_percent else "impossible"
        return NeededResult(status, None, best, worst)
    needed = (target_percent * total - earned_weighted_percent) / remaining_weight
    if needed <= 0:
        return NeededResult("secured", 0.0, best, worst)
    if needed > 100:
        return NeededResult("impossible", needed, best, worst)
    return NeededResult("reachable", needed, best, worst)


class Planner:
    """SQLite-backed store for subjects, grades, homework, exams, timetable."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._init_schema()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Planner":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _init_schema(self) -> None:
        with self.conn:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS subjects (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    coefficient REAL NOT NULL CHECK (coefficient > 0)
                );
                CREATE TABLE IF NOT EXISTS grades (
                    id INTEGER PRIMARY KEY,
                    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    score REAL NOT NULL CHECK (score >= 0),
                    max_score REAL NOT NULL CHECK (max_score > 0),
                    weight REAL NOT NULL DEFAULT 1 CHECK (weight > 0),
                    grade_date TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS homework (
                    id INTEGER PRIMARY KEY,
                    subject_id INTEGER REFERENCES subjects(id) ON DELETE SET NULL,
                    title TEXT NOT NULL,
                    due_date TEXT NOT NULL,
                    priority TEXT NOT NULL DEFAULT 'normal',
                    done INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS exams (
                    id INTEGER PRIMARY KEY,
                    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    exam_date TEXT NOT NULL,
                    room TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS timetable (
                    id INTEGER PRIMARY KEY,
                    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
                    day TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    room TEXT NOT NULL DEFAULT ''
                );
                """
            )

    # -- subjects ---------------------------------------------------------
    def add_subject(self, name: str, coefficient: float = 1.0) -> int:
        name = _clean_text(name, "subject name")
        coefficient = _positive(coefficient, "coefficient")
        try:
            with self.conn:
                cur = self.conn.execute(
                    "INSERT INTO subjects(name, coefficient) VALUES (?, ?)",
                    (name, coefficient),
                )
        except sqlite3.IntegrityError:
            raise PlannerError(f"subject {name!r} already exists.") from None
        return int(cur.lastrowid)

    def subject_id(self, name: str) -> int:
        row = self.conn.execute(
            "SELECT id FROM subjects WHERE name = ? COLLATE NOCASE",
            (_clean_text(name, "subject name"),),
        ).fetchone()
        if row is None:
            raise PlannerError(f"unknown subject {name!r}; add it first with add-subject.")
        return int(row["id"])

    def subjects(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM subjects ORDER BY name COLLATE NOCASE"
        ).fetchall()

    # -- grades -----------------------------------------------------------
    def add_grade(self, subject: str, title: str, score: float, max_score: float,
                  weight: float = 1.0, grade_date: date | None = None) -> int:
        sid = self.subject_id(subject)
        title = _clean_text(title, "grade title")
        max_score = _positive(max_score, "max score")
        weight = _positive(weight, "weight")
        try:
            score = float(score)
        except (TypeError, ValueError):
            raise PlannerError("score must be a number.") from None
        if score < 0:
            raise PlannerError("score must not be negative.")
        if score > max_score:
            raise PlannerError(f"score {score:g} exceeds max score {max_score:g}.")
        when = grade_date or date.today()
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO grades(subject_id, title, score, max_score, weight, grade_date)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (sid, title, score, max_score, weight, when.isoformat()),
            )
        return int(cur.lastrowid)

    def grades(self, subject: str | None = None) -> list[sqlite3.Row]:
        sql = ("SELECT g.*, s.name AS subject FROM grades g "
               "JOIN subjects s ON s.id = g.subject_id")
        params: tuple = ()
        if subject:
            sql += " WHERE s.id = ?"
            params = (self.subject_id(subject),)
        sql += " ORDER BY g.grade_date, g.id"
        return self.conn.execute(sql, params).fetchall()

    def subject_average(self, subject: str) -> float | None:
        """Weighted average as a percent, or None when there are no grades."""
        rows = self.grades(subject)
        if not rows:
            return None
        earned = sum((r["score"] / r["max_score"] * 100.0) * r["weight"] for r in rows)
        return earned / sum(r["weight"] for r in rows)

    def overall_average(self) -> float | None:
        """Coefficient-weighted average across subjects that have grades."""
        total = 0.0
        weights = 0.0
        for subject in self.subjects():
            average = self.subject_average(subject["name"])
            if average is None:
                continue
            total += average * subject["coefficient"]
            weights += subject["coefficient"]
        return total / weights if weights else None

    def needed_for_target(self, subject: str, target_percent: float,
                          remaining_weight: float) -> NeededResult:
        rows = self.grades(subject)
        earned = sum((r["score"] / r["max_score"] * 100.0) * r["weight"] for r in rows)
        done = sum(r["weight"] for r in rows)
        return needed_score(earned, done, _positive(remaining_weight, "remaining weight"),
                            float(target_percent))

    # -- homework ---------------------------------------------------------
    def add_homework(self, title: str, due: date, subject: str | None = None,
                     priority: str = "normal") -> int:
        title = _clean_text(title, "homework title")
        if priority not in PRIORITIES:
            raise PlannerError(f"priority must be one of: {', '.join(PRIORITIES)}.")
        sid = self.subject_id(subject) if subject else None
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO homework(subject_id, title, due_date, priority) VALUES (?, ?, ?, ?)",
                (sid, title, due.isoformat(), priority),
            )
        return int(cur.lastrowid)

    def homework(self, include_done: bool = False) -> list[sqlite3.Row]:
        sql = ("SELECT h.*, s.name AS subject FROM homework h "
               "LEFT JOIN subjects s ON s.id = h.subject_id")
        if not include_done:
            sql += " WHERE h.done = 0"
        sql += (" ORDER BY h.done, h.due_date, "
                "CASE h.priority WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END, h.id")
        return self.conn.execute(sql).fetchall()

    def complete_homework(self, homework_id: int) -> None:
        with self.conn:
            cur = self.conn.execute(
                "UPDATE homework SET done = 1 WHERE id = ?", (int(homework_id),))
        if cur.rowcount == 0:
            raise PlannerError(f"no homework with id {homework_id}.")

    # -- exams ------------------------------------------------------------
    def add_exam(self, subject: str, title: str, exam_date: date, room: str = "") -> int:
        sid = self.subject_id(subject)
        title = _clean_text(title, "exam title")
        room = " ".join(str(room).split())[:MAX_TEXT]
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO exams(subject_id, title, exam_date, room) VALUES (?, ?, ?, ?)",
                (sid, title, exam_date.isoformat(), room),
            )
        return int(cur.lastrowid)

    def exams(self, upcoming_only: bool = True, today: date | None = None) -> list[sqlite3.Row]:
        sql = ("SELECT e.*, s.name AS subject FROM exams e "
               "JOIN subjects s ON s.id = e.subject_id")
        params: tuple = ()
        if upcoming_only:
            sql += " WHERE e.exam_date >= ?"
            params = ((today or date.today()).isoformat(),)
        sql += " ORDER BY e.exam_date, e.id"
        return self.conn.execute(sql, params).fetchall()

    # -- timetable --------------------------------------------------------
    def add_slot(self, subject: str, day: str, start: time, end: time,
                 room: str = "") -> int:
        sid = self.subject_id(subject)
        day = parse_day(day)
        if end <= start:
            raise PlannerError("end time must be after start time.")
        clash = self.conn.execute(
            "SELECT t.*, s.name AS subject FROM timetable t "
            "JOIN subjects s ON s.id = t.subject_id "
            "WHERE t.day = ? AND t.start_time < ? AND ? < t.end_time",
            (day, end.strftime("%H:%M"), start.strftime("%H:%M")),
        ).fetchone()
        if clash is not None:
            raise PlannerError(
                f"timetable clash on {day}: {clash['subject']} already runs "
                f"{clash['start_time']}-{clash['end_time']}."
            )
        room = " ".join(str(room).split())[:MAX_TEXT]
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO timetable(subject_id, day, start_time, end_time, room)"
                " VALUES (?, ?, ?, ?, ?)",
                (sid, day, start.strftime("%H:%M"), end.strftime("%H:%M"), room),
            )
        return int(cur.lastrowid)

    def timetable(self) -> list[sqlite3.Row]:
        rows = self.conn.execute(
            "SELECT t.*, s.name AS subject FROM timetable t "
            "JOIN subjects s ON s.id = t.subject_id"
        ).fetchall()
        return sorted(rows, key=lambda r: (DAYS.index(r["day"]), r["start_time"]))

    # -- import / export --------------------------------------------------
    def import_grades_csv(self, path: str | Path) -> int:
        """Import grades from CSV with header: subject,title,score,max_score,weight,date.

        Missing subjects are created with coefficient 1. The whole file is
        validated first, so a bad row imports nothing.
        """
        path = Path(path)
        if not path.is_file():
            raise PlannerError(f"file not found: {path}")
        if path.stat().st_size > 5 * 1024 * 1024:
            raise PlannerError("CSV file is larger than 5 MiB; split it first.")
        rows: list[dict] = []
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            required = {"subject", "title", "score", "max_score"}
            if reader.fieldnames is None or not required.issubset(
                    {f.strip().lower() for f in reader.fieldnames}):
                raise PlannerError(
                    "CSV header must include: subject,title,score,max_score"
                    " (weight and date are optional).")
            for line, raw in enumerate(reader, start=2):
                row = {(k or "").strip().lower(): (v or "").strip()
                       for k, v in raw.items()}
                try:
                    score = float(row["score"])
                    max_score = _positive(row["max_score"], "max score")
                    weight = _positive(row.get("weight") or 1, "weight")
                    when = parse_date(row["date"]) if row.get("date") else date.today()
                    subject = _clean_text(row["subject"], "subject name")
                    title = _clean_text(row["title"], "grade title")
                    if score < 0 or score > max_score:
                        raise PlannerError("score must be between 0 and max score.")
                except PlannerError as exc:
                    raise PlannerError(f"line {line}: {exc}") from None
                rows.append({"subject": subject, "title": title, "score": score,
                             "max_score": max_score, "weight": weight, "date": when})
        known = {s["name"].lower() for s in self.subjects()}
        for row in rows:
            if row["subject"].lower() not in known:
                self.add_subject(row["subject"], 1.0)
                known.add(row["subject"].lower())
        for row in rows:
            self.add_grade(row["subject"], row["title"], row["score"],
                           row["max_score"], row["weight"], row["date"])
        return len(rows)

    def export_grades_csv(self, path: str | Path) -> int:
        rows = self.grades()
        with Path(path).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["subject", "title", "score", "max_score", "weight", "date"])
            for r in rows:
                writer.writerow([r["subject"], r["title"], f"{r['score']:g}",
                                 f"{r['max_score']:g}", f"{r['weight']:g}", r["grade_date"]])
        return len(rows)

    def summary(self, today: date | None = None) -> dict:
        today = today or date.today()
        subjects = []
        for subject in self.subjects():
            average = self.subject_average(subject["name"])
            subjects.append({
                "name": subject["name"],
                "coefficient": subject["coefficient"],
                "grades": len(self.grades(subject["name"])),
                "average_percent": round(average, 2) if average is not None else None,
                "average_out_of_20": round(average / 5.0, 2) if average is not None else None,
            })
        overall = self.overall_average()
        homework = [{
            "id": r["id"], "subject": r["subject"], "title": r["title"],
            "due_date": r["due_date"], "priority": r["priority"],
            "days_left": (parse_date(r["due_date"]) - today).days,
        } for r in self.homework()]
        exams = [{
            "subject": r["subject"], "title": r["title"], "date": r["exam_date"],
            "room": r["room"], "days_left": (parse_date(r["exam_date"]) - today).days,
        } for r in self.exams(today=today)]
        timetable = [{
            "day": r["day"], "start": r["start_time"], "end": r["end_time"],
            "subject": r["subject"], "room": r["room"],
        } for r in self.timetable()]
        return {
            "generated": today.isoformat(),
            "subjects": subjects,
            "overall_average_percent": round(overall, 2) if overall is not None else None,
            "overall_average_out_of_20": round(overall / 5.0, 2) if overall is not None else None,
            "open_homework": homework,
            "upcoming_exams": exams,
            "timetable": timetable,
        }


def render_html(summary: dict) -> str:
    esc = html.escape
    subject_rows = "".join(
        f"<tr><td>{esc(s['name'])}</td><td>{s['coefficient']:g}</td><td>{s['grades']}</td>"
        f"<td>{'—' if s['average_out_of_20'] is None else format(s['average_out_of_20'], '.2f') + ' / 20'}</td>"
        f"<td>{'—' if s['average_percent'] is None else format(s['average_percent'], '.1f') + '%'}</td></tr>"
        for s in summary["subjects"]
    ) or '<tr><td colspan="5">No subjects yet.</td></tr>'
    homework_rows = "".join(
        f"<tr><td>{esc(h['due_date'])}</td><td>{esc(h['subject'] or '-')}</td>"
        f"<td>{esc(h['title'])}</td><td>{esc(h['priority'])}</td><td>{h['days_left']}</td></tr>"
        for h in summary["open_homework"]
    ) or '<tr><td colspan="5">No open homework.</td></tr>'
    exam_rows = "".join(
        f"<tr><td>{esc(e['date'])}</td><td>{esc(e['subject'])}</td><td>{esc(e['title'])}</td>"
        f"<td>{esc(e['room'] or '-')}</td><td>{e['days_left']}</td></tr>"
        for e in summary["upcoming_exams"]
    ) or '<tr><td colspan="5">No upcoming exams.</td></tr>'
    timetable_rows = "".join(
        f"<tr><td>{esc(t['day'].title())}</td><td>{esc(t['start'])}-{esc(t['end'])}</td>"
        f"<td>{esc(t['subject'])}</td><td>{esc(t['room'] or '-')}</td></tr>"
        for t in summary["timetable"]
    ) or '<tr><td colspan="4">No timetable slots yet.</td></tr>'
    overall = summary["overall_average_out_of_20"]
    overall_text = "—" if overall is None else f"{overall:.2f} / 20 ({summary['overall_average_percent']:.1f}%)"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>{APP_NAME} report</title>
<style>
body{{font-family:system-ui,sans-serif;margin:2rem;color:#1c2430}}
h1{{font-size:1.4rem}} h2{{font-size:1.1rem;margin-top:1.6rem}}
table{{border-collapse:collapse;width:100%}}
th,td{{border:1px solid #c9d2dd;padding:.4rem .6rem;text-align:left}}
th{{background:#eef3f8}} .overall{{font-size:1.15rem;font-weight:600}}
footer{{margin-top:2rem;color:#5a6a7a;font-size:.85rem}}
@media print{{body{{margin:1rem}}}}
</style></head><body>
<h1>{APP_NAME} — report {esc(summary['generated'])}</h1>
<p class="overall">Overall weighted average: {overall_text}</p>
<h2>Subjects</h2>
<table><tr><th>Subject</th><th>Coefficient</th><th>Grades</th><th>Average</th><th>Percent</th></tr>
{subject_rows}</table>
<h2>Open homework</h2>
<table><tr><th>Due</th><th>Subject</th><th>Title</th><th>Priority</th><th>Days left</th></tr>
{homework_rows}</table>
<h2>Upcoming exams</h2>
<table><tr><th>Date</th><th>Subject</th><th>Title</th><th>Room</th><th>Days left</th></tr>
{exam_rows}</table>
<h2>Weekly timetable</h2>
<table><tr><th>Day</th><th>Time</th><th>Subject</th><th>Room</th></tr>
{timetable_rows}</table>
<footer>Generated offline by {APP_NAME} {VERSION} — developer {DEVELOPER}.</footer>
</body></html>
"""


def _fmt_average(percent: float | None) -> str:
    if percent is None:
        return "no grades yet"
    return f"{percent / 5.0:.2f} / 20  ({percent:.1f}%)"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="study_grade_planner.py",
        description=f"{APP_NAME} {VERSION} by {DEVELOPER} — offline grades, "
                    "homework, exams and timetable in one SQLite file.")
    parser.add_argument("--db", default="study.db", help="SQLite database path (default: study.db)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add-subject", help="add a subject with a coefficient")
    p.add_argument("name")
    p.add_argument("--coefficient", type=float, default=1.0)

    sub.add_parser("subjects", help="list subjects and averages")

    p = sub.add_parser("add-grade", help="record a grade, e.g. add-grade Math Quiz1 14 20")
    p.add_argument("subject"); p.add_argument("title")
    p.add_argument("score", type=float); p.add_argument("max_score", type=float)
    p.add_argument("--weight", type=float, default=1.0)
    p.add_argument("--date", help="YYYY-MM-DD (default: today)")

    p = sub.add_parser("grades", help="list grades, optionally for one subject")
    p.add_argument("subject", nargs="?")

    p = sub.add_parser("needed", help="score needed on remaining work to reach a target")
    p.add_argument("subject")
    p.add_argument("--target", type=float, required=True,
                   help="target average in percent, e.g. 70 for 14/20")
    p.add_argument("--remaining-weight", type=float, required=True,
                   help="total weight of the assessments still to come")
    p.add_argument("--remaining-max", type=float, default=20.0,
                   help="scale of the remaining assessments (default: 20)")

    p = sub.add_parser("add-homework", help="add homework with a due date")
    p.add_argument("title"); p.add_argument("--due", required=True, help="YYYY-MM-DD")
    p.add_argument("--subject"); p.add_argument("--priority", choices=PRIORITIES, default="normal")

    p = sub.add_parser("homework", help="list open homework (soonest first)")
    p.add_argument("--all", action="store_true", help="include completed homework")

    p = sub.add_parser("done", help="mark homework as completed by id")
    p.add_argument("id", type=int)

    p = sub.add_parser("add-exam", help="add an exam")
    p.add_argument("subject"); p.add_argument("title")
    p.add_argument("--date", required=True, help="YYYY-MM-DD")
    p.add_argument("--room", default="")

    sub.add_parser("exams", help="list upcoming exams with countdown")

    p = sub.add_parser("add-slot", help="add a weekly timetable slot, e.g. add-slot Math monday 08:00 09:00")
    p.add_argument("subject"); p.add_argument("day")
    p.add_argument("start"); p.add_argument("end")
    p.add_argument("--room", default="")

    sub.add_parser("timetable", help="show the weekly timetable")
    sub.add_parser("report", help="overall report: averages, homework, exams")

    p = sub.add_parser("import-grades", help="import grades from a CSV file")
    p.add_argument("path")
    p = sub.add_parser("export-grades", help="export grades to a CSV file")
    p.add_argument("path")
    p = sub.add_parser("export-json", help="export the full summary as JSON")
    p.add_argument("path")
    p = sub.add_parser("export-html", help="export a printable HTML report")
    p.add_argument("path")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        with Planner(args.db) as planner:
            return run(planner, args)
    except PlannerError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


def run(planner: Planner, args: argparse.Namespace) -> int:
    cmd = args.command
    if cmd == "add-subject":
        planner.add_subject(args.name, args.coefficient)
        print(f"Subject added: {args.name} (coefficient {args.coefficient:g})")
    elif cmd == "subjects":
        for s in planner.subjects():
            print(f"{s['name']:<24} coef {s['coefficient']:g}   "
                  f"average {_fmt_average(planner.subject_average(s['name']))}")
    elif cmd == "add-grade":
        when = parse_date(args.date) if args.date else None
        planner.add_grade(args.subject, args.title, args.score, args.max_score,
                          args.weight, when)
        print(f"Grade recorded. {args.subject} average: "
              f"{_fmt_average(planner.subject_average(args.subject))}")
    elif cmd == "grades":
        for r in planner.grades(args.subject):
            print(f"{r['grade_date']}  {r['subject']:<20} {r['title']:<28} "
                  f"{r['score']:g}/{r['max_score']:g}  weight {r['weight']:g}")
    elif cmd == "needed":
        result = planner.needed_for_target(args.subject, args.target, args.remaining_weight)
        target20 = args.target / 5.0
        if result.status == "secured":
            print(f"Target {target20:.2f}/20 in {args.subject} is already secured, "
                  f"even with 0 on the remaining work "
                  f"(worst case {result.worst_possible_percent / 5.0:.2f}/20).")
        elif result.status == "impossible":
            print(f"Target {target20:.2f}/20 in {args.subject} is no longer reachable: "
                  f"it would need {result.needed_percent:.1f}% on the remaining work. "
                  f"Best possible average: {result.best_possible_percent / 5.0:.2f}/20.")
        else:
            needed_mark = result.needed_percent / 100.0 * args.remaining_max
            print(f"To reach {target20:.2f}/20 in {args.subject}, you need an average of "
                  f"{needed_mark:.2f}/{args.remaining_max:g} "
                  f"({result.needed_percent:.1f}%) on the remaining work "
                  f"(total weight {args.remaining_weight:g}).")
    elif cmd == "add-homework":
        hid = planner.add_homework(args.title, parse_date(args.due, "due date"),
                                   args.subject, args.priority)
        print(f"Homework #{hid} added, due {args.due}.")
    elif cmd == "homework":
        today = date.today()
        for r in planner.homework(include_done=args.all):
            days = (parse_date(r["due_date"]) - today).days
            state = "done" if r["done"] else ("OVERDUE" if days < 0 else f"in {days} day(s)")
            print(f"#{r['id']:<4} {r['due_date']}  [{r['priority']}]  "
                  f"{(r['subject'] or '-'):<20} {r['title']}  ({state})")
    elif cmd == "done":
        planner.complete_homework(args.id)
        print(f"Homework #{args.id} marked done.")
    elif cmd == "add-exam":
        planner.add_exam(args.subject, args.title, parse_date(args.date, "exam date"), args.room)
        print(f"Exam added: {args.subject} — {args.title} on {args.date}.")
    elif cmd == "exams":
        today = date.today()
        for r in planner.exams(today=today):
            days = (parse_date(r["exam_date"]) - today).days
            room = f"  room {r['room']}" if r["room"] else ""
            print(f"{r['exam_date']}  {r['subject']:<20} {r['title']}{room}  (in {days} day(s))")
    elif cmd == "add-slot":
        planner.add_slot(args.subject, args.day, parse_clock(args.start, "start time"),
                         parse_clock(args.end, "end time"), args.room)
        print(f"Timetable slot added: {args.subject} {parse_day(args.day)} "
              f"{args.start}-{args.end}.")
    elif cmd == "timetable":
        current = None
        for r in planner.timetable():
            if r["day"] != current:
                current = r["day"]
                print(current.title())
            room = f"  room {r['room']}" if r["room"] else ""
            print(f"  {r['start_time']}-{r['end_time']}  {r['subject']}{room}")
    elif cmd == "report":
        summary = planner.summary()
        print(f"{APP_NAME} report — {summary['generated']}  (developer {DEVELOPER})")
        print(f"Overall weighted average: {_fmt_average(planner.overall_average())}")
        for s in summary["subjects"]:
            print(f"  {s['name']:<24} coef {s['coefficient']:g}   "
                  f"{s['grades']} grade(s)   "
                  f"{_fmt_average(s['average_percent'])}")
        print(f"Open homework: {len(summary['open_homework'])}   "
              f"Upcoming exams: {len(summary['upcoming_exams'])}")
        for e in summary["upcoming_exams"][:5]:
            print(f"  exam {e['date']}  {e['subject']} — {e['title']} (in {e['days_left']} day(s))")
    elif cmd == "import-grades":
        count = planner.import_grades_csv(args.path)
        print(f"Imported {count} grade(s) from {args.path}.")
    elif cmd == "export-grades":
        count = planner.export_grades_csv(args.path)
        print(f"Exported {count} grade(s) to {args.path}.")
    elif cmd == "export-json":
        Path(args.path).write_text(
            json.dumps(planner.summary(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8")
        print(f"Summary written to {args.path}.")
    elif cmd == "export-html":
        Path(args.path).write_text(render_html(planner.summary()), encoding="utf-8")
        print(f"Printable report written to {args.path}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
