import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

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
