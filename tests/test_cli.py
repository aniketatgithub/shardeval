import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from shardeval import __version__
from shardeval.cli import main

FIXTURES = Path(__file__).parent / "fixtures"


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()




class JsonlTaskIdTests(unittest.TestCase):
    def test_empty_and_whitespace_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.jsonl"
            for task_id in ("", "  ", "\t", "\n"):
                with self.subTest(task_id=task_id):
                    path.write_text(
                        "\n" + json.dumps({
                            "id": task_id,
                            "prompt": "Q?",
                            "answer": "x",
                        }) + "\n",
                        encoding="utf-8",
                    )
                    code, out, err = run_cli(["--check", str(path)])
                    self.assertEqual(code, 1)
                    self.assertEqual(out, "")
                    self.assertIn("line 2", err)
                    self.assertIn("task id", err)
                    self.assertNotIn("Traceback", err)

    def test_missing_required_field_is_clean_error(self):
        complete = {"id": "a", "prompt": "2+2?", "answer": "4"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.jsonl"
            for field_name in ("id", "prompt", "answer"):
                row = {k: v for k, v in complete.items()
                       if k != field_name}
                with self.subTest(missing=field_name):
                    path.write_text(json.dumps(row) + "\n",
                                    encoding="utf-8")
                    code, out, err = run_cli(["--check", str(path)])
                    self.assertEqual(code, 1)
                    self.assertEqual(out, "")
                    self.assertIn("line 1", err)
                    self.assertIn(f"'{field_name}'", err)
                    if field_name != "id":
                        self.assertIn("'a'", err)
                    self.assertNotIn("Traceback", err)
                    self.assertEqual(len(err.strip().splitlines()), 1)
            # Controls: complete task, list answer, explicit shards.
            path.write_text(json.dumps(
                dict(complete, answer=["4"], shards=["2+2?"])
            ) + "\n", encoding="utf-8")
            code, out, err = run_cli(["--check", str(path)])
            self.assertEqual(code, 0)
            self.assertIn("total: 1 tasks", out)
            self.assertEqual(err, "")

    def test_non_object_jsonl_line_is_clean_error(self):
        shapes = [
            ([1, 2], "array"),
            ("hello", "string"),
            (42, "number"),
            (True, "boolean"),
            (None, "null"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.jsonl"
            for value, kind in shapes:
                with self.subTest(kind=kind):
                    path.write_text(json.dumps(value) + "\n",
                                    encoding="utf-8")
                    code, out, err = run_cli(["--check", str(path)])
                    self.assertEqual(code, 1)
                    self.assertEqual(out, "")
                    self.assertIn("line 1", err)
                    self.assertIn("JSON object", err)
                    self.assertIn(kind, err)
                    self.assertNotIn("Traceback", err)
                    self.assertEqual(len(err.strip().splitlines()), 1)

    def test_surrounding_whitespace_is_trimmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.jsonl"
            path.write_text(
                json.dumps({
                    "id": " a ",
                    "prompt": "Q?",
                    "answer": "x",
                }) + "\n",
                encoding="utf-8",
            )
            code, out, err = run_cli(["--check", str(path), "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(json.loads(out)["tasks"][0]["id"], "a")

    def test_duplicates_after_trimming(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.jsonl"
            path.write_text(
                "\n".join(
                    json.dumps({
                        "id": task_id,
                        "prompt": "Q?",
                        "answer": "x",
                    })
                    for task_id in (" a ", "a", "b")
                ) + "\n",
                encoding="utf-8",
            )
            code, out, err = run_cli(["--check", str(path), "--json"])
            self.assertEqual(code, 0)
            report = json.loads(out)
            self.assertEqual(report["total"], 2)
            self.assertEqual(
                [task["id"] for task in report["tasks"]], ["a", "b"]
            )
            self.assertIn("line 2: duplicate id 'a'", err)



class JUnitPathTests(unittest.TestCase):
    def assert_invalid_path(self, path, problem):
        with mock.patch("shardeval.cli.run_eval") as evaluate:
            with mock.patch("shardeval.cli.openai_compatible") as model:
                code, out, err = run_cli([
                    str(FIXTURES / "tasks.csv"),
                    "--model", "test",
                    "--junit", str(path),
                ])

        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("--junit", err)
        self.assertIn(str(path), err)
        self.assertIn(problem, err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(len(err.strip().splitlines()), 1)
        evaluate.assert_not_called()
        model.assert_not_called()

    def test_missing_parent_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "missing" / "report.xml"
            self.assert_invalid_path(path, "parent directory")
            self.assertFalse(path.parent.exists())

    def test_directory_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assert_invalid_path(Path(tmp), "directory")

    def test_unwritable_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.xml"
            path.write_text("existing report")
            with mock.patch("shardeval.cli.os.access", return_value=False):
                self.assert_invalid_path(path, "not writable")
            self.assertEqual(path.read_text(), "existing report")

    def test_valid_junit_report(self):
        import xml.etree.ElementTree as ET

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.xml"
            code, out, err = run_cli([
                "--demo", "--junit", str(path)
            ])
            self.assertEqual(code, 0)
            self.assertIn("JUnit report written", err)
            self.assertEqual(
                ET.parse(path).getroot().tag, "testsuites"
            )

    def test_validation_preserves_existing_report(self):
        from shardeval.cli import _validate_junit_path

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.xml"
            path.write_text("existing report")
            _validate_junit_path(path)
            self.assertEqual(path.read_text(), "existing report")

    def test_final_write_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.xml"
            with mock.patch(
                "shardeval.cli.Path.write_text",
                side_effect=OSError("disk full"),
            ):
                code, out, err = run_cli([
                    "--demo", "--junit", str(path)
                ])

            self.assertEqual(code, 1)
            self.assertEqual(out, "")
            self.assertIn(str(path), err)
            self.assertIn("disk full", err)
            self.assertNotIn("Traceback", err)
            self.assertEqual(len(err.strip().splitlines()), 1)


class EmptyTaskFileTests(unittest.TestCase):
    def assert_clean_error(self, name, content, problem):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            path.write_text(content, encoding="utf-8")

            for flags in (
                [],
                ["--check"],
                ["--check", "--json"],
                ["--demo"],
            ):
                with self.subTest(flags=flags):
                    code, out, err = run_cli([str(path), *flags])
                    self.assertEqual(code, 1)
                    self.assertEqual(out, "")
                    self.assertIn(name, err)
                    self.assertIn(problem, err)
                    self.assertNotIn("Traceback", err)
                    self.assertEqual(len(err.strip().splitlines()), 1)

    def test_empty_jsonl(self):
        self.assert_clean_error(
            "empty.jsonl", "", "no tasks"
        )

    def test_header_only_csv(self):
        self.assert_clean_error(
            "empty.csv",
            "id,prompt,answer\n",
            "no importable CSV rows",
        )

    def test_empty_promptfoo(self):
        self.assert_clean_error(
            "empty.json",
            '{"tests": []}',
            "no tests list",
        )

    def test_valid_json_check_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "valid.jsonl"
            path.write_text(
                json.dumps({
                    "id": "a",
                    "prompt": "Q?",
                    "answer": "x",
                }) + "\n",
                encoding="utf-8",
            )

            code, out, err = run_cli(
                [str(path), "--check", "--json"]
            )
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            report = json.loads(out)
            self.assertTrue(report["ok"])
            self.assertEqual(report["total"], 1)
            self.assertEqual(report["tasks"][0]["id"], "a")


class VersionFlagTests(unittest.TestCase):
    def test_prints_package_version_and_exits_without_tasks_or_model(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True):
            with redirect_stdout(out), redirect_stderr(err):
                with self.assertRaises(SystemExit) as raised:
                    main(["--version"])
        self.assertEqual(raised.exception.code, 0)
        self.assertEqual(out.getvalue(), f"shardeval {__version__}\n")
        self.assertEqual(err.getvalue(), "")


class TimeoutTests(unittest.TestCase):
    args = [str(FIXTURES / "tasks.csv"), "--model", "test"]

    def test_request_timeout(self):
        for env, flags, expected in [
            ({}, [], 120),
            ({"SHARDEVAL_TIMEOUT": "75.5"}, [], 75.5),
            ({"SHARDEVAL_TIMEOUT": "bad"}, ["--timeout", "240.5"], 240.5),
            ({}, ["--check", "--llm-shard", "--timeout", "12"], 12),
        ]:
            with self.subTest(flags=flags, env=env), mock.patch.dict(os.environ, env, clear=True):
                with mock.patch("urllib.request.urlopen") as request:
                    request.return_value.__enter__.return_value.read.return_value = (
                        b'{"choices":[{"message":{"content":"[]"}}]}'
                    )
                    run_cli(self.args + flags)
                    self.assertTrue(request.called)
                    for call in request.call_args_list:
                        self.assertEqual(call.kwargs["timeout"], expected)

    def test_invalid_timeout_before_request(self):
        for value in ("0", "-1", "nan", "inf", "bad"):
            for env, flags in [({}, ["--timeout", value]), ({"SHARDEVAL_TIMEOUT": value}, [])]:
                with self.subTest(flags=flags, env=env), mock.patch.dict(os.environ, env, clear=True):
                    err = io.StringIO()
                    with mock.patch("urllib.request.urlopen") as request, redirect_stderr(err):
                        with self.assertRaises(SystemExit) as raised:
                            main(self.args + flags)
                        self.assertEqual(raised.exception.code, 2)
                        self.assertIn("--timeout", err.getvalue())
                        request.assert_not_called()




class TemperatureTests(unittest.TestCase):
    args = [str(FIXTURES / "tasks.csv"), "--model", "test"]

    def assert_request_temperature(self, env, flags, expected):
        with mock.patch.dict(os.environ, env, clear=True):
            with mock.patch("urllib.request.urlopen") as request:
                request.return_value.__enter__.return_value.read.return_value = (
                    b'{"choices":[{"message":{"content":"[]"}}]}'
                )
                code, _, _ = run_cli(self.args + flags)
                self.assertEqual(code, 0)
                self.assertTrue(request.called)

                for call in request.call_args_list:
                    body = json.loads(call.args[0].data)
                    self.assertEqual(body["temperature"], expected)

    def test_default_temperature(self):
        self.assert_request_temperature({}, [], 0.0)

    def test_environment_temperature(self):
        self.assert_request_temperature(
            {"SHARDEVAL_TEMPERATURE": "0.7"}, [], 0.7
        )

    def test_flag_temperature(self):
        for value in ("0", "0.5", "3.0"):
            with self.subTest(value=value):
                self.assert_request_temperature(
                    {}, ["--temperature", value], float(value)
                )

    def test_flag_overrides_environment(self):
        for value in ("0.7", "bad", "nan", "-1"):
            with self.subTest(value=value):
                self.assert_request_temperature(
                    {"SHARDEVAL_TEMPERATURE": value},
                    ["--temperature", "0"], 0.0
                )

    def test_llm_shard_temperature(self):
        for flags in (
            ["--llm-shard"],
            ["--check", "--llm-shard"],
        ):
            with self.subTest(flags=flags):
                self.assert_request_temperature(
                    {}, flags + ["--temperature", "0.8"], 0.8
                )

    def test_invalid_temperature_before_request(self):
        for value in ("-1", "nan", "inf", "-inf", "bad", ""):
            for env, flags in (
                ({}, [f"--temperature={value}"]),
                ({"SHARDEVAL_TEMPERATURE": value}, []),
            ):
                with self.subTest(env=env, flags=flags):
                    with mock.patch.dict(os.environ, env, clear=True):
                        err = io.StringIO()
                        with mock.patch("urllib.request.urlopen") as request:
                            with redirect_stderr(err):
                                with self.assertRaises(SystemExit) as raised:
                                    main(self.args + flags)

                        self.assertEqual(raised.exception.code, 2)
                        self.assertIn("--temperature", err.getvalue())
                        self.assertIn("finite, non-negative", err.getvalue())
                        self.assertNotIn("Traceback", err.getvalue())
                        request.assert_not_called()

class MaxDropTests(unittest.TestCase):
    # Demo drop is 100%, so any in-range threshold below 1 must fail
    # the gate and 1 must pass it.
    def test_gate_fires_and_passes_in_range(self):
        code, _, err = run_cli(["--demo", "--max-drop", "0.2"])
        self.assertEqual(code, 2)
        self.assertIn("GATE FAILED", err)
        code, _, err = run_cli(["--demo", "--max-drop", "1"])
        self.assertEqual(code, 0)
        self.assertNotIn("GATE FAILED", err)

    def test_out_of_range_max_drop_rejected(self):
        # nan/inf/>1 previously exited 0 on a 100% drop: the gate
        # compared false and silently never fired.
        for value in ("nan", "inf", "-inf", "1.5", "-0.1", "bad"):
            with self.subTest(value=value):
                err = io.StringIO()
                with redirect_stderr(err):
                    with self.assertRaises(SystemExit) as raised:
                        main(["--demo", "--max-drop", value])
                self.assertEqual(raised.exception.code, 2)
                self.assertIn("--max-drop", err.getvalue())


class CheckFlagTests(unittest.TestCase):
    def test_check_csv_fixture_without_model(self):
        # No API key / model configured: rule-mode check must not need one.
        with mock.patch.dict(os.environ, {}, clear=True):
            code, out, err = run_cli(["--check", str(FIXTURES / "tasks.csv")])
        self.assertEqual(code, 0)
        self.assertIn("refund-1\tcontains\t3 shards", out)
        self.assertIn("capital\tcontains\t1 shards", out)
        self.assertIn("total: 2 tasks", out)
        # Skipped rows still reported on stderr, not silently dropped.
        self.assertIn("csv import:", err)
        self.assertIn("line 4: missing answer", err)

    def test_check_jsonl_and_json_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.jsonl"
            path.write_text(
                '{"id": "a", "prompt": "One fact. Another fact. '
                'What follows?", "answer": "x", "scorer": "exact"}\n'
                '{"id": "b", "prompt": "Single question?", '
                '"answer": "y"}\n'
            )
            code, out, _ = run_cli(["--check", "--json", str(path)])
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertTrue(report["ok"])
        self.assertEqual(report["total"], 2)
        self.assertEqual(
            report["tasks"],
            [
                {"id": "a", "scorer": "exact", "shards": 3},
                {"id": "b", "scorer": "contains", "shards": 1},
            ],
        )
        self.assertEqual(report["zero_shard_tasks"], [])

    def test_check_jsonl_keeps_first_id_and_warns_on_stderr(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.jsonl"
            path.write_text(
                '{"id": "a", "prompt": "First?", "answer": "x", "scorer": "exact"}\n'
                '\n'
                '{"id": "b", "prompt": "Second?", "answer": "y"}\n'
                '{"id": "a", "prompt": "Duplicate?", "answer": "z"}\n'
            )
            code, out, err = run_cli(["--check", "--json", str(path)])
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["total"], 2)
        self.assertEqual([task["id"] for task in report["tasks"]], ["a", "b"])
        self.assertEqual(report["tasks"][0]["scorer"], "exact")
        self.assertIn("jsonl import: line 4: duplicate id 'a', row skipped", err)

    def test_check_rejects_junit_and_max_drop(self):
        # Check mode runs no evaluation, so --junit would write no
        # report and --max-drop would gate nothing. Both must fail
        # fast naming the flag instead of being silently ignored.
        for flags in (
            ["--junit", "/nope/report.xml"],
            ["--max-drop", "0.1"],
        ):
            with self.subTest(flags=flags):
                err = io.StringIO()
                with redirect_stderr(err):
                    with self.assertRaises(SystemExit) as raised:
                        main(["--check", str(FIXTURES / "tasks.csv"),
                              *flags])
                self.assertEqual(raised.exception.code, 2)
                self.assertIn("--check", err.getvalue())
                self.assertIn(flags[0], err.getvalue())

    def test_check_and_demo_rejected(self):
        # Check mode runs no evaluation, so --demo's simulated model
        # would be silently ignored. Reject the combination in either
        # flag order, with or without a tasks file, before loading.
        for argv in (
            ["--check", "--demo"],
            ["--demo", "--check"],
            [str(FIXTURES / "tasks.csv"), "--check", "--demo"],
            [str(FIXTURES / "tasks.csv"), "--demo", "--check"],
        ):
            with self.subTest(argv=argv):
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    with self.assertRaises(SystemExit) as raised:
                        main(argv)
                self.assertEqual(raised.exception.code, 2)
                self.assertEqual(out.getvalue(), "")
                message = err.getvalue().strip().splitlines()[-1]
                self.assertIn("--demo", message)
                self.assertIn("--check", message)

    def test_check_and_demo_controls_unchanged(self):
        # Plain --check with a tasks file still validates without a model.
        with mock.patch.dict(os.environ, {}, clear=True):
            code, out, _ = run_cli(["--check", str(FIXTURES / "tasks.csv")])
        self.assertEqual(code, 0)
        self.assertIn("total: 2 tasks", out)

        # Plain --demo still runs the bundled sample.
        code, out, _ = run_cli(["--demo"])
        self.assertEqual(code, 0)
        self.assertIn("DEMO MODE", out)

        # --demo with a tasks file still uses the simulated model on
        # those tasks, not an OpenAI-compatible model.
        with mock.patch("shardeval.cli.openai_compatible") as real_model:
            code, out, _ = run_cli(["--demo", str(FIXTURES / "tasks.csv")])
        self.assertEqual(code, 0)
        self.assertIn("DEMO MODE", out)
        self.assertIn("over 2 tasks", out)
        real_model.assert_not_called()

        # --check --json still emits the machine-readable check report.
        code, out, _ = run_cli(
            ["--check", "--json", str(FIXTURES / "tasks.csv")]
        )
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertTrue(report["ok"])
        self.assertEqual(report["total"], 2)

    def test_demo_rejects_model_flags(self):
        # Demo mode runs the simulated model, so --model/--base-url/
        # --llm-shard would be silently ignored. Each must fail fast
        # naming the flag; plain --demo still runs.
        for flags in (
            ["--model", "gpt-xyz"],
            ["--base-url", "http://localhost:9/v1"],
            ["--llm-shard"],
            ["--timeout", "5"],
            ["--temperature", "0.5"],
        ):
            with self.subTest(flags=flags):
                err = io.StringIO()
                with redirect_stderr(err):
                    with self.assertRaises(SystemExit) as raised:
                        main(["--demo", *flags])
                self.assertEqual(raised.exception.code, 2)
                self.assertIn("--demo", err.getvalue())
                self.assertIn(flags[0], err.getvalue())
        code, out, _ = run_cli(["--demo"])
        self.assertEqual(code, 0)
        self.assertIn("DEMO MODE", out)

    def test_demo_without_tasks_rejects_from(self):
        # Without a tasks file, demo mode loads the bundled sample
        # tasks, so --from would be silently ignored. Both values
        # must fail fast naming --from, with nothing on stdout.
        for source in ("csv", "promptfoo"):
            with self.subTest(source=source):
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    with self.assertRaises(SystemExit) as raised:
                        main(["--demo", "--from", source])
                self.assertEqual(raised.exception.code, 2)
                self.assertEqual(out.getvalue(), "")
                self.assertIn("--demo", err.getvalue())
                self.assertIn("--from", err.getvalue())
        # Controls: plain --demo runs the bundled sample; --from with
        # a real tasks file works in check mode; --demo with a tasks
        # file uses the simulated model on those tasks, and --from
        # still selects that file's input format.
        code, out, _ = run_cli(["--demo"])
        self.assertEqual(code, 0)
        self.assertIn("DEMO MODE", out)
        code, out, _ = run_cli(
            ["--check", str(FIXTURES / "tasks.csv"), "--from", "csv"])
        self.assertEqual(code, 0)
        self.assertIn("total: 2 tasks", out)
        code, out, _ = run_cli(["--demo", str(FIXTURES / "tasks.csv")])
        self.assertEqual(code, 0)
        self.assertIn("DEMO MODE", out)
        code, out, _ = run_cli(
            ["--demo", str(FIXTURES / "promptfoo.json"),
             "--from", "promptfoo"])
        self.assertEqual(code, 0)
        self.assertIn("DEMO MODE", out)

    def test_check_zero_shard_task_exits_2_and_names_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.jsonl"
            path.write_text(
                '{"id": "blank", "prompt": "   ", "answer": "x"}\n'
                '{"id": "fine", "prompt": "Real question?", '
                '"answer": "y"}\n'
            )
            code, out, err = run_cli(["--check", str(path)])
        self.assertEqual(code, 2)
        self.assertIn("blank", err)
        self.assertIn("zero steps", err)
        self.assertIn("total: 2 tasks", out)

    def test_check_rejects_empty_shards_prompt_and_answer(self):
        cases = [
            (
                "empty_shards",
                {"id": "t_shards", "prompt": "p", "answer": "x", "shards": []},
                "zero steps",
            ),
            (
                "empty_prompt",
                {"id": "t_prompt", "prompt": "", "answer": "x", "shards": ["s"]},
                "prompt",
            ),
            (
                "whitespace_prompt",
                {"id": "t_wprompt", "prompt": "   \t", "answer": "x", "shards": ["s"]},
                "prompt",
            ),
            (
                "empty_answer",
                {"id": "t_answer", "prompt": "p", "answer": "", "shards": ["s"]},
                "answer",
            ),
            (
                "whitespace_answer",
                {"id": "t_wanswer", "prompt": "p", "answer": "  \n", "shards": ["s"]},
                "answer",
            ),
        ]
        for label, row, expected in cases:
            with self.subTest(label=label):
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "t.jsonl"
                    path.write_text(json.dumps(row) + "\n")
                    code, _out, err = run_cli(["--check", str(path)])
                    json_code, json_out, _ = run_cli(["--check", "--json", str(path)])
                self.assertEqual(code, 2)
                self.assertEqual(json_code, 2)
                self.assertIn(row["id"], err)
                self.assertIn(expected, err)
                self.assertFalse(json.loads(json_out)["ok"])

        # Controls: bundled sample tasks, single-shard task, and duplicate-id skipping.
        sample = Path(__file__).resolve().parent.parent / "shardeval" / "sample_tasks.jsonl"
        code, _out, _err = run_cli(["--check", str(sample)])
        self.assertEqual(code, 0)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ok.jsonl"
            path.write_text(
                '{"id": "one", "prompt": "Question?", "answer": "42", "shards": ["Question?"]}\n'
                '{"id": "one", "prompt": "Duplicate?", "answer": "99", "shards": ["Duplicate?"]}\n'
            )
            code, out, err = run_cli(["--check", str(path)])
        self.assertEqual(code, 0)
        self.assertIn("one\tcontains\t1 shards", out)
        self.assertIn("duplicate id 'one', row skipped", err)

    def test_check_rejects_non_string_shards_entries(self):
        for label, entry in [
            ("number", 123),
            ("boolean", True),
            ("null", None),
            ("nested_list", ["nested"]),
        ]:
            with self.subTest(label=label):
                row = {"id": "t_bad", "prompt": "p", "answer": "x",
                       "shards": ["fine", entry]}
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "t.jsonl"
                    path.write_text(json.dumps(row) + "\n")
                    code, out, err = run_cli(["--check", str(path)])
                self.assertEqual(code, 1)
                self.assertEqual(out, "")
                self.assertIn("t_bad", err)
                self.assertIn("shards[1] must be a string", err)

        # Controls: string shards and absent shards (auto-shard) load.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ok.jsonl"
            path.write_text(
                '{"id": "one", "prompt": "Question?", "answer": "42", '
                '"shards": ["Question?"]}\n'
                '{"id": "two", "prompt": "Other?", "answer": "7"}\n'
            )
            code, out, _err = run_cli(["--check", str(path)])
        self.assertEqual(code, 0)
        self.assertIn("total: 2 tasks", out)


if __name__ == "__main__":
    unittest.main()
