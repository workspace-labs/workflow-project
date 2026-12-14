"""Crowded boards and maps must pass independent geometry and printed-word checks or be refused."""

import tempfile
import unittest
from pathlib import Path

import geometry_oracle as oracle
import pdf_words
from test_fit import fixture
from test_found_gaps import boxes_for, run_tool
from test_layout import lay_out_all, shapes
from test_systems_pdf import card_pointers


def answer_problems(diagram):
    """Read the finished positions, including arrows routed after the answer was placed."""
    boxes = [(key, box) for key, node in diagram.placed.items() for _, box in shapes(node)]
    for key, node in diagram.placed.items():
        if node.shape == "box":
            x, y = node.cx - node.w / 2 + 3, node.cy - node.h / 2 + 3
            boxes.append((key + " badge", (x - 8.2, y - 8.2, x + 8.2, y + 8.2)))
    problems = []
    for route in diagram.routes:
        text, r = route.edge.label, route.label_at
        if not text:
            continue
        if r is None:
            problems.append(text + " missing")
            continue
        pill = (r.x0, r.y0, r.x1, r.y1)
        if not (96 < r.x0 < r.x1 < diagram.width and
                any(top < r.y0 < r.y1 < bottom for _, top, bottom in diagram.lanes)):
            problems.append(text + " outside the board or across a lane line")
        for name, box in boxes:
            if oracle.boxes_overlap(pill, box):
                problems.append(text + " overlaps " + name)
        for arrow in diagram.routes:
            for a, b in zip(arrow.points, arrow.points[1:]):
                if oracle.segment_enters_box(a, b, pill):
                    problems.append("arrow crosses " + text)
        boxes.append((text, pill))
    return problems


class Crowded(unittest.TestCase):
    def assert_refused(self, data, reason):
        for check in (False, True):
            with tempfile.TemporaryDirectory() as folder:
                result, pdf = run_tool(folder, data, check=check)
                if pdf.exists():
                    problems = answer_problems(lay_out_all(data)[0])
                    if pdf_words.AVAILABLE:
                        problems.extend(pdf_words.problems(pdf))
                    self.assertEqual(problems, [])
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertRegex(result.stderr, r"(?m)^  1\. " + reason)
                self.assertEqual(result.stdout, "")
                self.assertEqual(list(Path(folder).glob("*.pdf")), [])

    def test_answer_position(self):
        data = fixture("answer-position")
        reason = r'Part 1 .*Ask and answer.*Pass\?.*Manual review.*split the part'
        self.assert_refused(data, reason)
        # Now the whole answer fits on the paper but still crosses the board frame.
        del data["parts"][0]["nodes"][3]
        self.assert_refused(data, reason)

        # A wide answer below the decision has room only on the left. A taller
        # preceding step blocks even that position. Never choose the lesser clash.
        data = fixture("answer-position")
        nodes = data["parts"][0]["nodes"]
        decision = nodes[4]
        decision["branches"].pop()
        decision["branches"][0]["label"] = "W" * 13
        nodes[3]["detail"] = "Check the record"
        self.assert_refused(data, r'Part 1 .*Pass\?.*W{13}.*split the part')
        decision["detail"] = nodes[3].pop("detail")
        diagram = lay_out_all(data)[0]
        self.assertEqual(answer_problems(diagram), [])
        wide = next(r for r in diagram.routes if r.edge.label == "W" * 13)
        self.assertLess(wide.label_at.x1, wide.points[0][0])
        # The same position above the box would cover the question mark.
        decision["branches"][0]["label"] = "Yes"
        decision["branches"][1]["label"] = "W" * 13
        self.assert_refused(data, r'Part 1 .*Pass\?.*W{13}.*split the part')

    def test_actor_rows(self):
        data = fixture("actor-rows")
        reason = r"The 13 people .*first map page.*Shorten the roles or names"
        self.assert_refused(data, reason)
        # Just the card border reaches the footer. The words alone would pass.
        data["project"]["actors"][-1]["role"] = "Answers the questions and checks the application."
        self.assert_refused(data, reason)

    def test_many_people_with_one_word_roles(self):
        data = fixture("actor-rows")
        # Keep Customer and Office, then add 58 people with the same job.
        data["project"]["actors"][2:] = [
            {"name": prefix + str(n), "role": "Signs."}
            for prefix, count in (("P", 44), ("Q", 14)) for n in range(1, count + 1)
        ]
        self.assert_refused(data, r"The 60 people .*first map page.*list fewer people.*"
                                  r"one entry for people who do the same job")

    @unittest.skipUnless(pdf_words.AVAILABLE, "pdftotext is not installed")
    def test_same_three_answers_with_room(self):
        data = fixture("answer-position")
        del data["parts"][0]["nodes"][2:4]
        self.assertEqual(answer_problems(lay_out_all(data)[0]), [])
        with tempfile.TemporaryDirectory() as folder:
            result, pdf = run_tool(folder, data)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(pdf_words.problems(pdf), [])
            words = pdf_words.pages(pdf)[2][2]
            # The strip repeats the answer and the footer includes "review".
            self.assertTrue(boxes_for([w for w in words if w[1] < 450], "Manual review", False))

    @unittest.skipUnless(pdf_words.AVAILABLE, "pdftotext is not installed")
    def test_same_people_when_only_the_parts_need_another_map_page(self):
        data = fixture("actor-rows")
        data["project"]["actors"][-1]["role"] = "Answers."
        with tempfile.TemporaryDirectory() as folder:
            result, pdf = run_tool(folder, data)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(pdf_words.problems(pdf), [])
            book = pdf_words.pages(pdf)
        self.assertEqual(len(book), 4)
        self.assertTrue(boxes_for(book[1][2], "Office 13", False))
        self.assertEqual(card_pointers(book[2][2]), [4])
        self.assertTrue(boxes_for(book[3][2], "Ask and answer", False))
        for n, (_, height, words) in enumerate(book[1:], 2):
            self.assertTrue(boxes_for([w for w in words if w[1] > height - 32], "Page %d of 4" % n, False))
