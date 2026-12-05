import re
import unittest
import zipfile
from datetime import date, datetime, time, timezone
from io import BytesIO
from urllib.parse import parse_qs, unquote, urlparse
from xml.dom.minidom import parseString

from src.food_tour.export import (
    build_tour_plan,
    file_stem,
    mailto_url,
    next_weekday,
    plan_docx,
    plan_ics,
    plan_pdf,
    plan_text,
)
from src.food_tour.route import CUMULATIVE_COLUMN, LEG_COLUMN, WALK_MINUTES_COLUMN


HOURS = '{"Monday": "11:0-22:0", "Tuesday": "11:0-22:0"}'


def stop(business_id: str, name: str, **extra) -> dict:
    return {
        "business_id": business_id,
        "name": name,
        "address": f"{business_id} Passyunk Ave",
        "latitude": 39.93,
        "longitude": -75.16,
        "hours_json": HOURS,
        "recommendation score": 80.0,
        "matching food reviews": 40,
        "food positive sentiment": 0.8,
        "food review stars": 4.2,
        "Yelp stars": 4.0,
        "overall Yelp reviews": 500,
        **extra,
    }


def sample_rows() -> list[dict]:
    first = stop("1", "Pat's (King of Steaks)", **{LEG_COLUMN: 0.0, CUMULATIVE_COLUMN: 0.0, WALK_MINUTES_COLUMN: 0})
    second = stop("2", "Geno's, Steaks; & Fries", **{LEG_COLUMN: 0.25, CUMULATIVE_COLUMN: 0.25, WALK_MINUTES_COLUMN: 5})
    return [first, second]


def make_plan(planned=True, skipped=None, **extra):
    rows = sample_rows()
    restaurants = {
        row["business_id"]: {"city": "Philadelphia", "state": "PA", "postal_code": "19147", "is_open": "1"}
        for row in rows
    }
    return build_tour_plan(
        rows,
        skipped or [],
        {"1": 1, "2": 2},
        12,
        "cheesesteak",
        restaurants,
        ("Monday", time(12, 0), time(17, 0), 45) if planned else None,
        directions_urls=["https://www.google.com/maps/dir/?api=1&destination=1,2"],
        **extra,
    )


class BuildPlanTests(unittest.TestCase):
    def test_stops_keep_map_order_and_planned_times(self) -> None:
        plan = make_plan()
        self.assertEqual([s.number for s in plan.stops], [1, 2])
        # 45 minutes at the first stop, then the 5-minute walk.
        self.assertEqual([s.arrive for s in plan.stops], ["12:00 PM", "12:50 PM"])
        self.assertEqual(plan.stops[0].address, "1 Passyunk Ave, Philadelphia, PA 19147")
        self.assertIn("11:00 AM", plan.stops[0].day_hours)
        self.assertTrue(plan.stops[0].reasons[0].startswith("Ranked #1 of 12"))
        self.assertTrue(plan.timed)

    def test_without_window_spaces_stops_from_start_time(self) -> None:
        plan = make_plan(planned=False, start_time=time(18, 30), minutes_per_stop=30)
        # 30 minutes at the first stop plus the 5-minute walk to the next.
        self.assertEqual([s.arrive for s in plan.stops], ["6:30 PM", "7:05 PM"])
        self.assertFalse(plan.timed)
        self.assertIn("suggestions", plan.summary[0])

    def test_visit_date_and_skipped_stops_in_summary(self) -> None:
        late = stop("3", "Late Spot")
        plan = make_plan(skipped=[late], visit_date=date(2026, 11, 30))
        self.assertEqual(plan.summary[0], "Tour date: Monday, November 30, 2026.")
        self.assertIsNone(plan.stops[-1].number)
        self.assertIn("didn't fit", plan.stops[-1].heading)
        self.assertEqual(len(plan.mapped_stops), 2)

    def test_next_weekday(self) -> None:
        saturday = date(2026, 11, 28)
        self.assertEqual(next_weekday("Monday", saturday), date(2026, 11, 30))
        self.assertEqual(next_weekday("Saturday", saturday), saturday)
        self.assertEqual(next_weekday(None, saturday), saturday)

    def test_file_stem_and_title(self) -> None:
        self.assertEqual(file_stem(make_plan()), "philly-cheesesteak-tour")
        rows = sample_rows()
        plan = build_tour_plan(rows, [], {}, 2, "Philly Cheesesteak", {}, None)
        self.assertEqual(plan.title, "Philly Cheesesteak tour")


class TextAndEmailTests(unittest.TestCase):
    def test_plan_text_lists_stops_with_details(self) -> None:
        text = plan_text(make_plan())
        self.assertIn("1. Pat's (King of Steaks)", text)
        self.assertIn("Arrive around 12:50 PM", text)
        self.assertIn("Walk 0.25 mi (about 5 min) from the previous stop.", text)
        self.assertIn("Why this stop:", text)

    def test_mailto_has_subject_body_and_recipient(self) -> None:
        url = mailto_url(make_plan(), "me@example.com")
        parsed = urlparse(url)
        self.assertEqual(parsed.scheme, "mailto")
        self.assertEqual(parsed.path, "me@example.com")
        query = parse_qs(parsed.query)
        self.assertEqual(query["subject"], ["Philly cheesesteak tour"])
        self.assertIn("Geno's, Steaks; & Fries", query["body"][0])

    def test_mailto_shortens_long_plans(self) -> None:
        url = mailto_url(make_plan(), max_length=1000)
        self.assertLessEqual(len(url), 1000)
        self.assertIn("phila.gov", unquote(url))
        body = unquote(url.split("body=", 1)[1])
        self.assertIn("1. Pat's", body)

        tiny = mailto_url(make_plan(), max_length=300)
        self.assertLessEqual(len(tiny), 300)
        self.assertIn("full plan", unquote(tiny))


class CalendarTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ics = plan_ics(
            make_plan(), date(2026, 11, 30), now=datetime(2026, 11, 28, tzinfo=timezone.utc)
        ).decode("utf-8")

    def test_one_event_per_stop_in_new_york_time(self) -> None:
        self.assertEqual(self.ics.count("BEGIN:VEVENT"), 2)
        self.assertIn("DTSTART;TZID=America/New_York:20261130T120000", self.ics)
        self.assertIn("DTEND;TZID=America/New_York:20261130T124500", self.ics)
        self.assertIn("DTSTART;TZID=America/New_York:20261130T125000", self.ics)
        self.assertIn("BEGIN:VTIMEZONE", self.ics)

    def test_text_is_escaped_and_lines_are_folded(self) -> None:
        unfolded = self.ics.replace("\r\n ", "")
        self.assertIn("SUMMARY:Stop 2: Geno's\\, Steaks\\; & Fries", unfolded)
        for line in self.ics.split("\r\n"):
            self.assertLessEqual(len(line.encode("utf-8")), 75)
        self.assertTrue(self.ics.endswith("END:VCALENDAR\r\n"))

    def test_skipped_stops_are_not_events(self) -> None:
        ics = plan_ics(make_plan(skipped=[stop("3", "Late Spot")]), date(2026, 11, 30)).decode()
        self.assertEqual(ics.count("BEGIN:VEVENT"), 2)
        self.assertNotIn("Late Spot", ics)


class DocumentTests(unittest.TestCase):
    def test_docx_is_valid_word_package(self) -> None:
        data = plan_docx(make_plan())
        with zipfile.ZipFile(BytesIO(data)) as archive:
            names = set(archive.namelist())
            self.assertTrue(
                {"[Content_Types].xml", "_rels/.rels", "word/document.xml",
                 "word/_rels/document.xml.rels"} <= names
            )
            for name in names:
                parseString(archive.read(name))  # Every part is well-formed XML.
            document = archive.read("word/document.xml").decode("utf-8")
            rels = archive.read("word/_rels/document.xml.rels").decode("utf-8")
        self.assertIn("Pat's (King of Steaks)", document)
        self.assertIn("Geno's, Steaks; &amp; Fries", document)
        self.assertEqual(document.count("<w:hyperlink"), rels.count("TargetMode"))

    def test_pdf_is_well_formed(self) -> None:
        data = plan_pdf(make_plan())
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertTrue(data.rstrip().endswith(b"%%EOF"))
        self.assertIn(b"(1. Pat's \\(King of Steaks\\)) Tj", data)
        self.assertIn(b"/URI (https://www.google.com/maps/search/", data)
        # Every xref offset points at the start of its object.
        xref_at = int(re.search(rb"startxref\n(\d+)", data).group(1))
        table = data[xref_at:].split(b"trailer")[0].split(b"\n")[3:]
        for number, entry in enumerate(filter(None, table), start=1):
            offset = int(entry[:10])
            self.assertTrue(data[offset:].startswith(f"{number} 0 obj".encode()))

    def test_pdf_spreads_long_plans_over_pages(self) -> None:
        rows = [
            stop(str(i), f"Stop number {i}", **{LEG_COLUMN: 0.1, CUMULATIVE_COLUMN: 0.1 * i})
            for i in range(1, 13)
        ]
        plan = build_tour_plan(rows, [], {}, 12, "cheesesteak", {}, None)
        data = plan_pdf(plan)
        pages = int(re.search(rb"/Count (\d+)", data).group(1))
        self.assertGreater(pages, 1)
        self.assertIn(f"page 1 of {pages}".encode(), data)


if __name__ == "__main__":
    unittest.main()


class CareNoteTest(unittest.TestCase):
    def test_exports_carry_the_check_before_you_go_note(self) -> None:
        from datetime import date, time as clock

        from src.food_tour.care_notes import DISABILITY_OFFICE_URL, tip_html
        from src.food_tour.export import build_tour_plan, plan_ics, plan_text

        row = {
            "business_id": "a", "name": "Spot", "address": "1 Main St",
            "latitude": 39.95, "longitude": -75.16, "leg miles": 0.0,
            "recommendation score": 80.0, "hours_json": "",
        }
        plan = build_tour_plan([row], [], {"a": 1}, 1, "Hoagie", {}, None)
        text = plan_text(plan)
        self.assertIn("check Google Maps", text)
        self.assertIn("food-allergy", text)
        self.assertIn(DISABILITY_OFFICE_URL, text)
        self.assertIn(b"food-allergy", plan_ics(plan, date(2026, 12, 7)).replace(b"\r\n ", b""))
        html = tip_html("Restrooms may be closed.", align="end")
        self.assertIn("care-tip-end", html)
        self.assertIn("Restrooms may be closed.", html)
        self.assertNotIn("<p>", html)
