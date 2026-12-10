import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from zed_leetcode import cli, client, workspace

SOURCE = Path(__file__).resolve().parents[1] / 'src'
STARTER = 'class Solution:\n    def solve(self, value: int) -> int:\n        raise NotImplementedError\n'
SOLVED = 'class Solution:\n    def solve(self, value):\n        return value\n'


class AttemptTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.base / 'home'
        self.caller = self.base / 'caller'
        self.home.mkdir()
        self.caller.mkdir()
        self.env = {**os.environ, 'HOME': str(self.home), 'PYTHONPATH': str(SOURCE)}
        self.env.pop('LEETCODE_SESSION', None)
        self.env.pop('LEETCODE_CSRF_TOKEN', None)
        self.root = self.home / '.local/share/zed-leetcode/workspace'
        workspace.init(self.root, 'https://leetcode.cn')
        self.problem = workspace.create(self.root, {
            'id': '42', 'slug': 'sample', 'title': 'Sample', 'difficulty': 'Easy',
            'method': 'solve', 'params': ['value'], 'template': STARTER, 'question_id': '42',
            'cases': [{'args': [7], 'expected': 7}],
        })
        self.original = self.problem / 'solution.py'
        self.original.write_text(SOLVED)

    def lc(self, *args):
        return subprocess.run([sys.executable, '-m', 'zed_leetcode.cli', *args], cwd=self.caller,
                              env=self.env, capture_output=True, text=True, timeout=15)

    def run_main(self, *args):
        output = io.StringIO()
        with (patch.dict(os.environ, self.env, clear=True),
              patch.object(sys, 'argv', ['lc', '--workspace', str(self.root), *args]),
              contextlib.redirect_stdout(output), contextlib.redirect_stderr(output)):
            result = cli.main()
        return result, output.getvalue()

    def test_retry_preserves_prior_attempts_and_other_problem_files(self):
        protected = {p: p.read_bytes() for p in self.problem.iterdir()}
        result = self.lc('retry')
        self.assertEqual(result.returncode, 0, result.stderr)
        second = self.problem / 'attempts/0002/solution.py'
        self.assertEqual(second.read_text(), STARTER)
        second.write_text(SOLVED + '# attempt two\n')
        result = self.lc('retry', '42')
        self.assertEqual(result.returncode, 0, result.stderr)
        third = self.problem / 'attempts/0003/solution.py'
        self.assertEqual(third.read_text(), STARTER)
        self.assertEqual(second.read_text(), SOLVED + '# attempt two\n')
        self.assertEqual({p: p.read_bytes() for p in protected}, protected)
        self.assertEqual(list(self.caller.iterdir()), [])
        result = self.lc('attempts', 'sample')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [f'  #1  {self.original}', f'  #2  {second}', f'* #3  {third}'])
        result = self.lc('status')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f'Attempt: #3 ({third})', result.stdout)

    def test_retry_uses_only_metadata_for_legacy_problem_and_activates_it(self):
        metadata_path = self.problem / 'metadata.json'
        metadata = json.loads(metadata_path.read_text())
        del metadata['starter']
        metadata_path.write_text(json.dumps(metadata))
        workspace.create(self.root, {'id': '43', 'slug': 'another', 'title': 'Another', 'difficulty': 'Easy',
                                     'method': 'solve', 'params': []})
        before = metadata_path.read_bytes()
        result = self.lc('retry', 'sample')
        self.assertEqual(result.returncode, 0, result.stderr)
        attempt = self.problem / 'attempts/0002/solution.py'
        self.assertEqual(attempt.read_text(), 'class Solution:\n    def solve(self, value):\n        raise NotImplementedError\n')
        self.assertEqual(metadata_path.read_bytes(), before)
        self.assertEqual(self.original.read_text(), SOLVED)
        self.assertEqual(workspace.read_config(self.root)['active'], 'sample')

    def test_local_test_runs_current_attempt_with_shared_cases(self):
        result = self.lc('test')
        self.assertIn('1 passed, 0 failed', result.stdout)
        result = self.lc('retry')
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.lc('test')
        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        self.assertIn('NotImplementedError', result.stdout)
        (self.problem / 'attempts/0002/solution.py').write_text(SOLVED)
        result = self.lc('test', 'sample')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('1 passed, 0 failed', result.stdout)

    def test_open_and_submit_use_only_current_attempt(self):
        result = self.lc('retry')
        self.assertEqual(result.returncode, 0, result.stderr)
        attempt = self.problem / 'attempts/0002/solution.py'
        code = SOLVED + '# only in active attempt\n'
        attempt.write_text(code)
        with patch.object(cli.subprocess, 'Popen') as start:
            start.return_value.wait.return_value = 0
            result, output = self.run_main('open')
            self.assertEqual(result, 0, output)
        start.assert_called_once_with(
            ['zed', '--existing', '--wait', str(self.problem / 'problem.md'), str(attempt)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        with patch.object(client.LeetCodeClient, 'submit', return_value={'status': 'Accepted', 'runtime': '', 'memory': ''}) as submit:
            result, output = self.run_main('submit', '42')
            self.assertEqual(result, 0, output)
        submit.assert_called_once_with('sample', code, '42')
        self.assertIn('attempt #2', output)

    def test_missing_current_attempt_does_not_fall_back_to_old_solution(self):
        result = self.lc('retry')
        self.assertEqual(result.returncode, 0, result.stderr)
        (self.problem / 'attempts/0002/solution.py').unlink()
        with patch.object(client.LeetCodeClient, 'submit') as submit:
            result, output = self.run_main('submit')
            self.assertEqual(result, 1)
            self.assertIn('Current attempt #2 is missing', output)
            submit.assert_not_called()
        result = self.lc('retry')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.problem / 'attempts/0003/solution.py').is_file())
        self.assertEqual(self.original.read_text(), SOLVED)

    def test_retry_does_not_write_through_symlink(self):
        (self.problem / 'attempts').symlink_to(self.caller, target_is_directory=True)
        result = self.lc('retry')
        self.assertEqual(result.returncode, 1)
        self.assertIn('symlink', result.stderr)
        self.assertEqual(list(self.caller.iterdir()), [])
        self.assertEqual(self.original.read_text(), SOLVED)


if __name__ == '__main__':
    unittest.main()
