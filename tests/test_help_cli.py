import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'src'


class HelpCLITests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / 'home'
        self.home.mkdir()
        self.env = {**os.environ, 'HOME': str(self.home), 'PYTHONPATH': str(SOURCE)}
        self.env.pop('LEETCODE_SESSION', None)
        self.env.pop('LEETCODE_CSRF_TOKEN', None)

    def lc(self, *args):
        return subprocess.run(
            [sys.executable, '-m', 'zed_leetcode.cli', *args], cwd=self.root,
            env=self.env, capture_output=True, text=True, timeout=15,
        )

    def test_help_lists_commands_without_creating_a_workspace(self):
        result = self.lc('help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, self.lc('--help').stdout)
        self.assertIn('run local tests for a problem', result.stdout)
        self.assertIn('submit a solution to LeetCode China', result.stdout)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_help_for_command_matches_help_flag(self):
        result = self.lc('--workspace', str(self.root / 'missing'), 'help', 'test')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, self.lc('test', '--help').stdout)
        self.assertIn('--timeout', result.stdout)
        self.assertIn('problem ID or slug', result.stdout)
        self.assertFalse((self.root / 'missing').exists())

    def test_unknown_command_points_to_general_help(self):
        for args in (('tset',), ('help', 'tset')):
            with self.subTest(args=args):
                result = self.lc(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, '')
                self.assertEqual(result.stderr, "lc: error: unknown command 'tset'\nRun `lc help` for help.\n")
        self.assertEqual(list(self.home.iterdir()), [])

    def test_invalid_option_points_to_command_help(self):
        result = self.lc('test', '--timeout', 'nope')
        self.assertEqual(result.returncode, 2)
        self.assertIn('argument --timeout', result.stderr)
        self.assertIn('Run `lc test --help`', result.stderr)
        self.assertNotIn('usage:', result.stderr)
        self.assertEqual(list(self.home.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
