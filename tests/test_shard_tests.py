import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from tools import shard_tests


def make_class(name, methods):
    body = {f"test_{index}": (lambda self: None) for index in range(methods)}
    cls = type(name, (unittest.TestCase,), body)
    cls.__module__ = "tests.fake"
    return cls


def make_suite(sizes, repeat=()):
    loader = unittest.TestLoader()
    classes = [make_class(f"Case{index}", size) for index, size in enumerate(sizes)]
    suites = [loader.loadTestsFromTestCase(cls) for cls in classes]
    suites += [loader.loadTestsFromTestCase(classes[index]) for index in repeat]
    return unittest.TestSuite(unittest.TestSuite([suite]) for suite in suites)


class ShardTests(unittest.TestCase):
    def test_every_test_runs_exactly_once_for_any_shard_count(self):
        suite = make_suite([1, 2, 3, 5, 8, 13, 1, 1, 4], repeat=(2, 5))
        for total in range(1, 12):
            self.assertEqual(shard_tests.verify(suite, total, {}), [], total)

    def test_a_class_found_twice_runs_twice_as_without_shards(self):
        suite = make_suite([3, 2], repeat=(0,))
        shards = shard_tests.plan(suite, 2, {})
        self.assertEqual(sum(shard_tests.case_ids(shard).total() for shard in shards), suite.countTestCases())

    def test_the_heaviest_classes_are_spread_out(self):
        suite = make_suite([1] * 6)
        weights = {f"tests.fake.Case{index}": seconds for index, seconds in enumerate([90, 80, 10, 10, 10, 5])}
        shards = shard_tests.plan(suite, 2, weights)
        loads = sorted(sum(weights[shard_tests.class_name(part)] for part in shard) for shard in shards)
        self.assertEqual(loads, [100, 105])

    def test_a_shard_runs_its_heaviest_classes_first(self):
        suite = make_suite([1] * 8)
        weights = {f"tests.fake.Case{index}": float(seconds) for index, seconds in enumerate([5, 50, 1, 30, 2, 40, 3, 20])}
        for shard in shard_tests.plan(suite, 2, weights):
            seconds = [weights[shard_tests.class_name(part)] for part in shard]
            self.assertEqual(seconds, sorted(seconds, reverse=True))

    def test_the_plan_does_not_depend_on_the_run(self):
        suite = make_suite([4, 4, 2, 7, 1, 1, 3])
        weights = {"tests.fake.Case3": 50.0}
        names = lambda: [[shard_tests.class_name(part) for part in shard] for shard in shard_tests.plan(suite, 3, weights)]
        self.assertEqual(names(), names())

    def test_a_class_without_a_weight_counts_by_its_tests(self):
        suite = make_suite([10, 1, 1, 1])
        shards = shard_tests.plan(suite, 2, {})
        alone = [shard for shard in shards if len(shard) == 1]
        self.assertEqual(len(alone), 1)
        self.assertEqual(shard_tests.class_name(alone[0][0]), "tests.fake.Case0")

    def test_weights_are_the_seconds_of_each_class_summed_over_its_tests(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            (directory / "a.json").write_text(json.dumps({"tests": [
                {"module": "tests.x", "class": "A", "test": "t1", "seconds": 1.5},
                {"module": "tests.x", "class": "A", "test": "t2", "seconds": 0.5}]}))
            (directory / "b.json").write_text(json.dumps({"tests": [
                {"module": "tests.y", "class": "B", "test": "t1", "seconds": 3.0}]}))
            target = directory / "weights.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(shard_tests.write_weights(directory, target), 0)
            self.assertEqual(shard_tests.load_weights(target), {"tests.x.A": 2.0, "tests.y.B": 3.0})


def write_all(directory, total=3, sizes=(3, 2, 4, 1)):
    suite = make_suite(list(sizes))
    everything = sorted(shard_tests.case_ids([suite]).elements())
    for index, shard in enumerate(shard_tests.plan(suite, total, {}), 1):
        shard_tests.write_shard_ids(directory, index, total, everything, sorted(shard_tests.case_ids(shard).elements()))


def edit(directory, index, change):
    path = directory / f"shard-{index}.json"
    record = json.loads(path.read_text())
    change(record)
    path.write_text(json.dumps(record))


class CoveredTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)

    def test_a_complete_set_passes(self):
        write_all(self.directory)
        self.assertEqual(shard_tests.covered(self.directory), [])

    def test_the_command_exits_by_the_result(self):
        write_all(self.directory)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(shard_tests.main(["covered", str(self.directory)]), 0)
            (self.directory / "shard-2.json").unlink()
            self.assertEqual(shard_tests.main(["covered", str(self.directory)]), 1)

    def test_an_empty_directory_fails(self):
        self.assertTrue(shard_tests.covered(self.directory))

    def test_a_missing_shard_file_fails(self):
        write_all(self.directory)
        (self.directory / "shard-2.json").unlink()
        problems = shard_tests.covered(self.directory)
        self.assertTrue(any("shard 2 of 3 wrote no file" in problem for problem in problems), problems)

    def test_a_test_no_shard_selected_fails(self):
        write_all(self.directory)
        edit(self.directory, 1, lambda record: record["selected"].pop())
        problems = shard_tests.covered(self.directory)
        self.assertTrue(any("discovered 1 time(s), chosen 0 time(s)" in problem for problem in problems), problems)

    def test_a_test_two_shards_selected_fails(self):
        write_all(self.directory)
        extra = json.loads((self.directory / "shard-2.json").read_text())["selected"][0]
        edit(self.directory, 1, lambda record: record["selected"].append(extra))
        problems = shard_tests.covered(self.directory)
        self.assertTrue(any(extra in problem and "chosen 2 time(s)" in problem for problem in problems), problems)

    def test_shards_that_discovered_different_tests_fail(self):
        write_all(self.directory)
        edit(self.directory, 3, lambda record: record["discovered"].append("tests.fake.Other.test_0"))
        problems = shard_tests.covered(self.directory)
        self.assertTrue(any("discovered different tests" in problem for problem in problems), problems)

    def test_shards_that_disagree_on_the_total_fail(self):
        write_all(self.directory)
        edit(self.directory, 2, lambda record: record.update(total=4))
        problems = shard_tests.covered(self.directory)
        self.assertTrue(any("disagree on the total" in problem for problem in problems), problems)

    def test_a_file_named_for_another_shard_fails(self):
        write_all(self.directory)
        edit(self.directory, 2, lambda record: record.update(index=1))
        problems = shard_tests.covered(self.directory)
        self.assertTrue(any("shard-2.json: says it is shard 1" in problem for problem in problems), problems)
        self.assertTrue(any("shard 2 of 3 wrote no file" in problem for problem in problems), problems)

    def test_an_unreadable_file_fails(self):
        write_all(self.directory)
        (self.directory / "shard-1.json").write_text("not json")
        self.assertTrue(any("unreadable" in problem for problem in shard_tests.covered(self.directory)))


class RunShardTests(unittest.TestCase):
    def run_with(self, stop, ids_directory=None):
        suite = make_suite([3, 2, 4, 1])
        seen = []

        def fake_main(arguments):
            seen.append(unittest.TestLoader().discover("tests", top_level_dir="."))
            if stop is not None:
                raise stop

        parallel = types.ModuleType("unittest_parallel")
        parallel.main = types.SimpleNamespace(main=fake_main)
        with mock.patch.dict(sys.modules, {"unittest_parallel": parallel}), \
                mock.patch.dict(os.environ), \
                mock.patch.object(unittest.TestLoader, "discover", lambda self, *a, **k: suite), \
                contextlib.redirect_stderr(io.StringIO()):
            os.environ.pop(shard_tests.IDS_DIR_VARIABLE, None)
            if ids_directory is not None:
                os.environ[shard_tests.IDS_DIR_VARIABLE] = str(ids_directory)
            code = shard_tests.run_shard(2, 3, ["-s", "tests"])
            patched = unittest.TestLoader.discover
        return code, seen, suite, patched

    def test_the_run_gets_only_its_share_and_the_ids_are_written(self):
        with tempfile.TemporaryDirectory() as folder:
            code, seen, suite, _ = self.run_with(SystemExit(0), Path(folder))
            record = json.loads((Path(folder) / "shard-2.json").read_text())
        expected = shard_tests.case_ids(shard_tests.plan(suite, 3, {})[1])
        self.assertEqual(code, 0)
        self.assertEqual(Counter(case.id() for case in shard_tests.suite_cases(seen[0])), expected)
        self.assertEqual((record["index"], record["total"]), (2, 3))
        self.assertEqual(record["discovered"], sorted(shard_tests.case_ids([suite]).elements()))
        self.assertEqual(record["selected"], sorted(expected.elements()))

    def test_no_ids_are_written_without_the_variable(self):
        with mock.patch.object(shard_tests, "write_shard_ids") as write:
            self.run_with(SystemExit(0))
        write.assert_not_called()

    def test_a_directory_the_surrounding_run_named_is_left_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.dict(os.environ, {shard_tests.IDS_DIR_VARIABLE: folder}):
                self.run_with(SystemExit(0))
                self.assertEqual(os.environ[shard_tests.IDS_DIR_VARIABLE], folder)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_the_loader_is_restored(self):
        suite = make_suite([1])
        with mock.patch.object(unittest.TestLoader, "discover", lambda self, *a, **k: suite):
            before = unittest.TestLoader.discover
            parallel = types.ModuleType("unittest_parallel")
            parallel.main = types.SimpleNamespace(main=lambda arguments: None)
            with mock.patch.dict(sys.modules, {"unittest_parallel": parallel}):
                shard_tests.run_shard(1, 1, [])
            self.assertIs(unittest.TestLoader.discover, before)

    def test_the_loader_is_restored_when_the_run_raises(self):
        suite = make_suite([1])
        with mock.patch.object(unittest.TestLoader, "discover", lambda self, *a, **k: suite):
            before = unittest.TestLoader.discover
            parallel = types.ModuleType("unittest_parallel")

            def boom(arguments):
                raise RuntimeError("boom")

            parallel.main = types.SimpleNamespace(main=boom)
            with mock.patch.dict(sys.modules, {"unittest_parallel": parallel}), self.assertRaises(RuntimeError):
                shard_tests.run_shard(1, 1, [])
            self.assertIs(unittest.TestLoader.discover, before)

    def test_the_exit_code_follows_the_run(self):
        for stop, code in [(SystemExit(0), 0), (SystemExit(3), 3), (SystemExit(None), 0), (SystemExit("message"), 1), (None, 0)]:
            with self.subTest(stop=repr(stop)):
                self.assertEqual(self.run_with(stop)[0], code)
