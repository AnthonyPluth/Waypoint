import os
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "tools", "throwaway-postgres")


class RunTests(unittest.TestCase):

    def run_script(self, *args, database_url="postgresql://u:p@h:5432/d"):
        env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
        if database_url:
            env["DATABASE_URL"] = database_url
        return subprocess.run([SCRIPT, *args], env=env, capture_output=True, text=True, timeout=60)

    def test_a_leading_double_dash_is_not_the_command(self):
        done = self.run_script("run", "--", "sh", "-c", "echo $DATABASE_URL")
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "postgresql://u:p@h:5432/d"))

    def test_the_command_runs_as_given_without_the_double_dash(self):
        done = self.run_script("run", "sh", "-c", "exit 3")
        self.assertEqual(done.returncode, 3)

    def test_a_database_url_of_your_own_starts_nothing(self):
        done = self.run_script("run", "--", "true")
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    def test_a_missing_command_says_how_to_use_it(self):
        for args in (("run",), ("run", "--")):
            done = self.run_script(*args)
            self.assertEqual(done.returncode, 2)
            self.assertIn("usage: tools/throwaway-postgres run", done.stderr)

    def test_an_unknown_command_says_how_to_use_it(self):
        done = self.run_script("nonsense")
        self.assertEqual(done.returncode, 2)
        self.assertIn("up | url | down | run", done.stderr)


if __name__ == "__main__":
    unittest.main()
