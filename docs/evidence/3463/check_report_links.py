import pathlib
import re
import sys
import unittest

REPORT = pathlib.Path(__file__).resolve().parents[2] / "security" / "market-review.md"
ISSUE_URL = "https://github.com/openwizdev/OpenWiz/issues/{}"
LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]*)\)")
CODE = re.compile(r"`[^`]*`")
REF = re.compile(r"(?<![\w/&])#(\d+)\b")
FINDINGS = ["4853", "4854", "4855", "4856", "4858", "4859",
            "4857", "4860", "4861", "4862", "4863"]


def problems(text):
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        line = CODE.sub("", line)

        def check_link(m):
            label, url = m.group(1), m.group(2)
            refs = REF.findall(label)
            if refs:
                if label != "#" + refs[0] or url != ISSUE_URL.format(refs[0]):
                    found.append(f"{n}: link [{label}]({url}) does not point at its own issue")
            return ""

        rest = LINK.sub(check_link, line)
        for ref in REF.findall(rest):
            found.append(f"{n}: bare #{ref}")
    return found


def finding_rows(text):
    section = text.split("## Findings", 1)[1].split("\n## ", 1)[0]
    rows = [l for l in section.splitlines() if l.startswith("| ") and "---" not in l]
    return [r.split("|")[1].strip() for r in rows[1:]]


class ReportLinks(unittest.TestCase):
    def setUp(self):
        self.text = REPORT.read_text(encoding="utf-8")

    def test_every_issue_number_is_a_link_to_that_issue(self):
        self.assertEqual(problems(self.text), [])

    def test_findings_table_links_each_of_the_11_findings(self):
        want = [f"[#{n}]({ISSUE_URL.format(n)})" for n in FINDINGS]
        self.assertEqual(finding_rows(self.text), want)

    def test_guard_refuses_planted_breaks(self):
        self.assertEqual(problems("see #12"), ["1: bare #12"])
        self.assertEqual(len(problems(f"[#12]({ISSUE_URL.format(13)})")), 1)
        self.assertEqual(len(problems("[#12](https://example.com/issues/12)")), 1)
        self.assertEqual(len(problems(f"[issue #12]({ISSUE_URL.format(12)})")), 1)
        self.assertEqual(problems(f"[#12]({ISSUE_URL.format(12)}) and `#13`"), [])


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
