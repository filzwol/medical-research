"""Offline tests: python3 -m unittest discover -s .claude/skills/evidence-check/scripts"""
import os, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
import evidence as ev

PAPER = {"pmid": "1", "title": "T", "year": "2020", "retracted": False, "doi": "x", "sections": {},
         "abstract": "Memory improved versus placebo (SMD = 0\u00b729, 95%CI \u22120.04\u20130.53) in 1,225 adults over 6 weeks."}
ROW = {"pmid": "1", "quote": "Memory improved versus placebo (SMD = 0.29", "result": "SMD 0.29 (-0.04 to 0.53)", "n": "1225", "read": "abstract"}


class Verify(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ev.CACHE = Path(tmp.name)
        ev.save(PAPER)

    def problems(self, **change):
        return " ".join(ev.verify_row({**ROW, **change}))

    def test_good_row_passes_despite_typography(self):
        self.assertEqual(self.problems(), "")

    def test_invented_quote(self):
        self.assertIn("quote not in source", self.problems(quote="Memory doubled in every single adult tested"))

    def test_invented_number(self):
        self.assertIn(".92", self.problems(result="SMD 0.92"))

    def test_unopened_paper(self):
        self.assertIn("never opened", self.problems(pmid="2"))

    def test_abstract_passed_off_as_full(self):
        self.assertIn("only the abstract", self.problems(read="full"))

    def test_retracted(self):
        ev.save({**PAPER, "retracted": True})
        self.assertIn("RETRACTED", self.problems())

    def test_rejects_path_as_pmid(self):
        with self.assertRaises(SystemExit):
            ev.cache_path("../../etc/passwd")


class Parsing(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(ev.tested_on(["Animals", "Mice"], []), "animal")
        self.assertEqual(ev.tested_on(["Humans", "Animals"], []), "human+animal")
        self.assertEqual(ev.tested_on(["Humans", "Cell Line"], []), "human+cells")
        self.assertEqual(ev.tested_on([], ["journal article"]), "not-indexed")

    def test_sections_include_tables(self):
        xml = "<article><body><sec><title>Results</title><p>Fine <i>x</i>.</p><table><tr><td>a</td><td>1.5</td></tr></table></sec></body></article>"
        self.assertEqual(ev.parse_sections(xml), {"Results": "Fine x.\na | 1.5"})

    def test_table_inside_paragraph_keeps_cells_apart(self):
        xml = "<article><body><sec><title>R</title><p>See <table><tr><td>0.028</td><td>0.41</td></tr></table> above.</p></sec></body></article>"
        self.assertEqual(ev.parse_sections(xml), {"R": "See\n0.028 | 0.41\nabove."})


if __name__ == "__main__":
    unittest.main()
