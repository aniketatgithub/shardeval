import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from shardeval.cli import main
from shardeval.core import (
    LLMSharder,
    Report,
    RuleSharder,
    Task,
    rule_shard,
    run_eval,
    score,
)
from shardeval.models import demo_model

TASK = Task(
    id="t1",
    prompt="A crate holds 12 boxes. There are 7 crates. How many boxes?",
    answer="84",
)


class TestSharding(unittest.TestCase):
    def test_rule_shard_one_sentence_each(self):
        self.assertEqual(len(rule_shard(TASK.prompt)), 3)

    def test_rule_shard_single_sentence(self):
        self.assertEqual(rule_shard("Just one?"), ["Just one?"])

    def test_presharded_wins(self):
        t = Task("t", "p", "a", shards=("x", "y"))
        self.assertEqual(RuleSharder().shard(t), ["x", "y"])

    def test_llm_sharder_parses_json(self):
        s = LLMSharder(lambda m: '["first fact", "the question?"]')
        self.assertEqual(s.shard(TASK), ["first fact", "the question?"])

    def test_llm_sharder_falls_back_on_garbage(self):
        s = LLMSharder(lambda m: "no json here")
        self.assertEqual(s.shard(TASK), rule_shard(TASK.prompt))


class TestScoring(unittest.TestCase):
    def test_contains(self):
        self.assertTrue(score(TASK, "The answer is 84 boxes."))

    def test_exact_normalizes(self):
        t = Task("t", "p", "84", scorer="exact")
        self.assertTrue(score(t, " 84. "))
        self.assertFalse(score(t, "84 boxes"))


class TestRun(unittest.TestCase):
    def test_paired_conditions_and_drop(self):
        report = run_eval([TASK], demo_model())
        self.assertEqual(report.rate("FULL"), 1.0)
        self.assertEqual(report.rate("SHARDED"), 0.0)
        self.assertEqual(report.drop, 1.0)
        self.assertEqual(report.premature_rate, 1.0)
        d = report.to_dict()
        self.assertEqual(d["n_tasks"], 1)
        self.assertIn("Relative drop", report.to_markdown())

    def test_perfect_model_no_drop(self):
        report = run_eval([TASK], lambda m: "84")
        self.assertEqual(report.drop, 0.0)
        self.assertEqual(report.unreliability, 0.0)


class TestJUnit(unittest.TestCase):
    def _suite(self, report):
        root = ET.fromstring(report.to_junit_xml())
        self.assertEqual(root.tag, "testsuites")
        suites = root.findall("testsuite")
        self.assertEqual(len(suites), 1)
        return root, suites[0]

    def test_passing_task_has_no_failure(self):
        report = run_eval([TASK], lambda m: "84")
        root, suite = self._suite(report)
        self.assertEqual(root.attrib["tests"], "1")
        self.assertEqual(root.attrib["failures"], "0")
        self.assertIn("relative drop 0%", suite.attrib["name"])
        cases = suite.findall("testcase")
        self.assertEqual([c.attrib["name"] for c in cases], ["t1"])
        self.assertEqual(cases[0].findall("failure"), [])

    def test_drop_is_a_failure(self):
        report = run_eval([TASK], demo_model())
        root, suite = self._suite(report)
        self.assertEqual(root.attrib["failures"], "1")
        self.assertEqual(suite.attrib["failures"], "1")
        self.assertIn("relative drop 100%", suite.attrib["name"])
        failure = suite.find("testcase/failure")
        self.assertIsNotNone(failure)
        self.assertEqual(
            failure.attrib["message"], "SHARDED failed a task FULL passed"
        )

    def test_task_failed_by_both_is_not_a_drop_failure(self):
        report = run_eval([TASK], lambda m: "no idea")
        root, suite = self._suite(report)
        self.assertEqual(root.attrib["failures"], "0")
        self.assertEqual(suite.findall("testcase/failure"), [])
        self.assertIn("FULL=fail", suite.findtext("testcase/system-out"))

    def test_empty_report(self):
        root, suite = self._suite(Report())
        self.assertEqual(root.attrib["tests"], "0")
        self.assertEqual(root.attrib["failures"], "0")
        self.assertEqual(suite.findall("testcase"), [])

    def test_task_id_is_xml_escaped(self):
        task = Task(id='a<&"b', prompt=TASK.prompt, answer="84")
        _, suite = self._suite(run_eval([task], lambda m: "84"))
        self.assertEqual(suite.find("testcase").attrib["name"], 'a<&"b')

    def test_cli_demo_writes_junit_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "reports" / "junit.xml"
            self.assertEqual(main(["--demo", "--junit", str(path)]), 0)
            root = ET.parse(path).getroot()
            self.assertEqual(root.tag, "testsuites")
            self.assertGreater(int(root.attrib["tests"]), 0)


if __name__ == "__main__":
    unittest.main()
