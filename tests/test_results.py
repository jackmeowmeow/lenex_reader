"""Regression tests for both public script entry points; no external packages."""

import contextlib
import io
import tempfile
import unittest
import warnings
from pathlib import Path
from xml.sax.saxutils import quoteattr

import main as original
import main2_0 as enhanced
from lenex_results import format_swim_time, parse_swim_time


FIXTURE = Path(__file__).parent / "fixtures" / "results.lef"
READERS = (original, enhanced)


class TimeTests(unittest.TestCase):
    def test_numeric_time_across_minutes_and_hours(self):
        self.assertEqual(parse_swim_time("00:00:57.12"), 5712)
        self.assertEqual(parse_swim_time("00:02:00.00"), 12000)
        self.assertEqual(parse_swim_time("00:10:00.00"), 60000)
        self.assertEqual(parse_swim_time("01:02:03.45"), 372345)

    def test_legacy_minutes_format(self):
        self.assertEqual(parse_swim_time("02:00.00"), 12000)
        self.assertEqual(parse_swim_time("62:03.45"), 372345)

    def test_no_time_zero_and_malformed_values_are_not_rankable(self):
        for value in ("", "NT", "00:00:00.00", "0:00.00", "bad", "-1:00.00",
                      "00:60:00.00", "00:00:60.00", "00:01:00.001", "100:00:00.00"):
            with self.subTest(value=value):
                self.assertIsNone(parse_swim_time(value))

    def test_display_is_separate_from_sorting(self):
        self.assertEqual(format_swim_time(5712, wiki=True), '57"12')
        self.assertEqual(format_swim_time(12000, wiki=True), '2\'00"00')
        self.assertEqual(format_swim_time(372345, wiki=True), '62\'03"45')
        self.assertEqual(format_swim_time(5712), '0:57.12')


class ReaderTests(unittest.TestCase):
    def load(self, reader, path=FIXTURE):
        events = reader.read_lenex_file_event(path)
        return events, reader.read_lenex_file_results(path, events)

    def custom(self, reader, entries, round_name="FIN", distance="100"):
        """Build a small input independently of the parser's implementation."""
        athletes = []
        for index, attrs in enumerate(entries, 1):
            attributes = " ".join(f"{key}={quoteattr(value)}" for key, value in attrs.items())
            athletes.append(f'<ATHLETE firstname="Swimmer {index}" lastname="TEST">'
                            f'<RESULTS><RESULT eventid="1" {attributes}/></RESULTS></ATHLETE>')
        xml = (f'<LENEX><MEETS><MEET><SESSIONS><SESSION><EVENTS>'
               f'<EVENT eventid="1" round="{round_name}" gender="F">'
               f'<SWIMSTYLE distance="{distance}" stroke="FREE"/>'
               '<HEATS><HEAT heatid="101" number="2"/></HEATS>'
               '</EVENT></EVENTS></SESSION></SESSIONS><CLUBS><CLUB nation="ITA">'
               '<ATHLETES>' + ''.join(athletes)
               + '</ATHLETES></CLUB></CLUBS></MEET></MEETS></LENEX>')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.lef"
            path.write_text(xml)
            return self.load(reader, path)

    def test_two_minutes_sorts_before_ten_in_both_scripts(self):
        for reader in READERS:
            with self.subTest(reader=reader.__name__):
                _, events = self.load(reader)
                self.assertEqual([r["name"] for r in events[0]][:2],
                                 ["Short Swim", "Long Swim"])

    def test_all_results_retained_and_separated_by_event(self):
        for reader in READERS:
            with self.subTest(reader=reader.__name__):
                _, events = self.load(reader)
                self.assertEqual([len(event) for event in events], [6, 1])
                self.assertEqual(events[1][0]["name"], "Timed Swim")

    def test_statuses_do_not_win_or_receive_positions(self):
        for reader in READERS:
            with self.subTest(reader=reader.__name__):
                _, events = self.load(reader)
                self.assertEqual([r["position"] for r in events[0]],
                                 [1, 2, None, None, None, None])
                self.assertEqual(events[0][2]["status"], "EXH")

    def test_missing_first_time_does_not_abort_file(self):
        for reader in READERS:
            _, results = self.custom(reader, [{"status": "DNS"}, {"swimtime": "00:01:00.00"}])
            self.assertEqual(len(results[0]), 2)
            self.assertEqual(results[0][0]["name"], "Swimmer 2 Test")
            self.assertEqual(results[0][1]["time"], "NT")

    def test_missing_later_time_does_not_reuse_previous_swim(self):
        for reader in READERS:
            _, results = self.custom(reader, [{"swimtime": "00:01:00.00"}, {}])
            self.assertEqual(results[0][1]["time"], "NT")
            self.assertIsNone(results[0][1]["position"])

    def test_optional_lane_and_heat_do_not_drop_a_valid_swim(self):
        for reader in READERS:
            _, results = self.custom(reader, [{"swimtime": "00:01:00.00"}])
            self.assertEqual(results[0][0]["position"], 1)
            self.assertEqual(results[0][0]["heat"], "")
            self.assertEqual(results[0][0]["lane"], "")

    def test_standard_heat_reference_and_legacy_heat(self):
        for reader in READERS:
            _, results = self.custom(reader, [
                {"swimtime": "00:01:00.00", "heatid": "101"},
                {"swimtime": "00:02:00.00", "heat": "4"},
                {"swimtime": "00:03:00.00", "heatid": "missing"},
            ])
            self.assertEqual([r["heat"] for r in results[0]], ["2", "4", ""])

    def test_competition_ranks_and_stable_order_for_ties(self):
        for reader in READERS:
            _, results = self.custom(reader, [
                {"swimtime": "00:01:00.00"}, {"swimtime": "01:00.00"},
                {"swimtime": "00:02:00.00"},
            ])
            self.assertEqual([r["position"] for r in results[0]], [1, 1, 3])
            self.assertEqual([r["name"] for r in results[0]][:2],
                             ["Swimmer 1 Test", "Swimmer 2 Test"])

    def test_bad_time_warns_without_losing_other_results(self):
        for reader in READERS:
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                _, results = self.custom(reader, [
                    {"swimtime": "00:00:bad"}, {"swimtime": "00:01:00.00"}])
            self.assertEqual(len(caught), 1)
            self.assertEqual(results[0][0]["position"], 1)
            self.assertEqual(results[0][1]["time"], "00:00:bad")
            self.assertIsNone(results[0][1]["position"])

    def test_all_non_ranked_statuses_are_visible_and_unranked(self):
        statuses = ["DSQ", "DNS", "DNF", "SICK", "WDR", "EXH", "OTHER"]
        for reader in READERS:
            events, results = self.custom(reader, [
                {"status": status, "swimtime": "00:00:45.00"} for status in statuses])
            self.assertEqual(len(results[0]), len(statuses))
            self.assertTrue(all(r["position"] is None for r in results[0]))
            output = reader.create_content_with_swimmers(results, events)
            for status in statuses:
                self.assertIn(status, output)
            self.assertNotIn("{{Med|", output)

    def test_zero_placeholder_cannot_beat_a_valid_time(self):
        for reader in READERS:
            _, results = self.custom(reader, [
                {"swimtime": "00:00:00.00"}, {"swimtime": "00:01:00.00"}])
            self.assertEqual(results[0][0]["name"], "Swimmer 2 Test")
            self.assertIsNone(results[0][1]["position"])

    def test_malformed_xml_and_missing_file_return_no_results(self):
        for reader in READERS:
            with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
                path = Path(directory) / "bad.lef"
                self.assertEqual(reader.read_lenex_file_results(path, [{"id_event": "1"}]), [])
                path.write_text("<LENEX>")
                self.assertEqual(reader.read_lenex_file_results(path, [{"id_event": "1"}]), [])

    def test_final_header_and_rows_have_six_cells_without_duplicate_medal_place(self):
        events, results = self.load(enhanced)
        output = enhanced.create_content_with_swimmers(results[:1], events[:1])
        header = next(line for line in output.splitlines() if line.startswith("! "))
        self.assertEqual(len(header[2:].split(" !! ")), 6)
        rows = [line for line in output.splitlines() if line.startswith("| ")]
        self.assertEqual(len(rows), 6)
        self.assertTrue(all(len(line[2:].split(" || ")) == 6 for line in rows))
        self.assertEqual(output.count("{{Med|"), 2)
        self.assertIn("|| DNS", output)
        self.assertIn("|| DSQ", output)

    def test_preliminary_header_has_seven_cells_and_dns_never_qualifies(self):
        events, results = self.custom(enhanced, [
            {"status": "DNS"}, {"swimtime": "00:00:57.12"}], "PRE")
        output = enhanced.create_content_with_swimmers(results, events)
        self.assertIn("! Posizione !! Batteria !! Corsia", output)
        dns_row = next(line for line in output.splitlines() if "|| DNS" in line)
        self.assertTrue(dns_row.startswith("| — "))
        self.assertNotIn("Q", dns_row)

    def test_tie_across_qualification_cutoff_is_not_decided_by_row_order(self):
        entries = [{"swimtime": f"00:01:{s:02d}.00"} for s in range(7)]
        entries.extend([{"swimtime": "00:01:07.00"}] * 2)
        events, results = self.custom(enhanced, entries, "SEM")
        output = enhanced.create_content_with_swimmers(results, events)
        self.assertEqual(output.count("|| Q\n"), 7)


if __name__ == "__main__":
    unittest.main()
