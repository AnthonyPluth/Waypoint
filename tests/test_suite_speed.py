import ast
import fnmatch
import re
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
WORKFLOW = TESTS.parent / ".github" / "workflows" / "docker.yml"
LONGEST_POLL = 0.1


def serving_threads(tree: ast.AST):
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", None)) == "Thread"):
            continue
        target = next((keyword.value for keyword in node.keywords if keyword.arg == "target"), None)
        if isinstance(target, ast.Attribute) and target.attr == "serve_forever":
            yield node


def poll_of(thread: ast.Call):
    passed = next((keyword.value for keyword in thread.keywords if keyword.arg == "kwargs"), None)
    if not isinstance(passed, ast.Dict):
        return None
    for key, value in zip(passed.keys, passed.values, strict=True):
        if isinstance(key, ast.Constant) and key.value == "poll_interval" and isinstance(value, ast.Constant):
            return value.value
    return None


class ServerShutdownTests(unittest.TestCase):
    def test_every_server_a_test_serves_in_a_thread_stops_within_a_short_poll(self):
        found = []
        for path in sorted(TESTS.rglob("*.py")):
            for thread in serving_threads(ast.parse(path.read_text(), str(path))):
                where = f"{path.relative_to(TESTS)}:{thread.lineno}"
                found.append(where)
                poll = poll_of(thread)
                with self.subTest(where=where):
                    self.assertIsNotNone(poll, "pass kwargs={'poll_interval': 0.01}: serve_forever's default 0.5 s makes every shutdown() wait")
                    self.assertLessEqual(poll, LONGEST_POLL)
        self.assertGreaterEqual(len(found), 10)

    def test_the_check_sees_a_thread_without_a_poll(self):
        slow = ast.parse("threading.Thread(target=server.serve_forever, daemon=True)")
        quick = ast.parse("threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)")
        other = ast.parse("threading.Thread(target=work, daemon=True)")
        self.assertEqual([poll_of(thread) for thread in serving_threads(slow)], [None])
        self.assertEqual([poll_of(thread) for thread in serving_threads(quick)], [0.01])
        self.assertEqual(list(serving_threads(other)), [])


class ShardTests(unittest.TestCase):
    def shards(self):
        return re.findall(r'database: postgres, shard: "([^"]+)"', WORKFLOW.read_text())

    def test_the_postgres_shards_together_run_every_test_module_exactly_once(self):
        shards = self.shards()
        self.assertGreaterEqual(len(shards), 2)
        modules = sorted(path.name for path in TESTS.rglob("test*.py"))
        self.assertGreater(len(modules), 100)
        for name in modules:
            with self.subTest(module=name):
                runs = [shard for shard in shards if fnmatch.fnmatchcase(name, f"test_{shard}*.py")]
                self.assertEqual(len(runs), 1, f"{name} runs in {len(runs)} shards of the Postgres job; every test module belongs to exactly one")

    def test_the_workflow_passes_each_shard_to_the_runner(self):
        text = WORKFLOW.read_text()
        self.assertIn('pattern="test_${SHARD}*.py"', text)
        self.assertIn("SHARD: ${{ matrix.shard }}", text)
        self.assertEqual(text.count('-p "$pattern"'), 2)


if __name__ == "__main__":
    unittest.main()
