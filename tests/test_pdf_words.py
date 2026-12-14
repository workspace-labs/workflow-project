"""The PDF word reader needs Poppler, rather than any command named pdftotext."""

import runpy
import subprocess
import unittest
from unittest.mock import patch

import pdf_words


class PopplerAvailability(unittest.TestCase):
    def load_reader(self, executable="pdftotext", stdout=b"", stderr=b"", code=0, error=None):
        result = subprocess.CompletedProcess([], code, stdout, stderr)
        with patch("shutil.which", return_value=executable), \
                patch("subprocess.run", return_value=result, side_effect=error) as run:
            reader = runpy.run_path(pdf_words.__file__)
        return reader, run

    def test_missing_command_is_unavailable_without_starting_a_process(self):
        reader, run = self.load_reader(executable=None)
        self.assertFalse(reader["AVAILABLE"])
        self.assertIn("Poppler", reader["UNAVAILABLE_REASON"])
        run.assert_not_called()

    def test_xpdf_is_unavailable_even_if_the_command_succeeds(self):
        for code in (0, 99):
            with self.subTest(code=code):
                reader, _ = self.load_reader(stderr=b"pdftotext version 4.06 [www.xpdfreader.com]", code=code)
                self.assertFalse(reader["AVAILABLE"])

    def test_poppler_on_stderr_is_available(self):
        reader, run = self.load_reader(stderr=b"pdftotext version 24.02.0\nCopyright The Poppler Developers")
        self.assertTrue(reader["AVAILABLE"])
        run.assert_called_once()

    def test_poppler_on_stdout_is_available_case_insensitively(self):
        reader, _ = self.load_reader(stdout=b"pdftotext version 24.02.0\nCopyright The POPPLER Developers")
        self.assertTrue(reader["AVAILABLE"])

    def test_failed_probe_is_unavailable_even_if_it_names_poppler(self):
        reader, _ = self.load_reader(stderr=b"The Poppler Developers", code=1)
        self.assertFalse(reader["AVAILABLE"])

    def test_command_that_cannot_start_is_unavailable(self):
        reader, _ = self.load_reader(error=OSError("cannot start pdftotext"))
        self.assertFalse(reader["AVAILABLE"])

    def test_timeout_is_bounded_and_makes_the_command_unavailable(self):
        reader, run = self.load_reader(error=subprocess.TimeoutExpired(["pdftotext", "-v"], 5))
        self.assertFalse(reader["AVAILABLE"])
        self.assertGreater(run.call_args.kwargs["timeout"], 0)
        self.assertLessEqual(run.call_args.kwargs["timeout"], 5)
        self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)

    def test_multiple_pdf_reads_do_not_repeat_the_import_probe(self):
        version = subprocess.CompletedProcess([], 0, b"", b"The Poppler Developers")
        page = subprocess.CompletedProcess([], 0, '<page width="100" height="100"></page>', "")
        with patch("shutil.which", return_value="pdftotext"), \
                patch("subprocess.run", side_effect=[version, page, page]) as run:
            reader = runpy.run_path(pdf_words.__file__)
            self.assertTrue(reader["AVAILABLE"])
            self.assertEqual(reader["pages"]("first.pdf"), [(100.0, 100.0, [])])
            self.assertEqual(reader["pages"]("second.pdf"), [(100.0, 100.0, [])])
        self.assertEqual([call.args[0][1] for call in run.call_args_list], ["-v", "-bbox", "-bbox"])


if __name__ == "__main__":
    unittest.main()
