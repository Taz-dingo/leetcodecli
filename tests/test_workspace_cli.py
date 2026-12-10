import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from zed_leetcode import cli, workspace

SOURCE = Path(__file__).resolve().parents[1] / 'src'


class WorkspaceCLITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.home = self.base / 'home'
        self.repo = self.base / 'repo'
        self.home.mkdir()
        self.repo.mkdir()
        self.env = {**os.environ, 'HOME': str(self.home), 'PYTHONPATH': str(SOURCE)}
        self.env.pop('LEETCODE_SESSION', None)
        self.env.pop('LEETCODE_CSRF_TOKEN', None)
        self.managed = self.home / '.local/share/zed-leetcode/workspace'

    def lc(self, *args):
        return subprocess.run([sys.executable, '-m', 'zed_leetcode.cli', *args], cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=15)

    def test_auto_workspace_never_writes_in_current_repo(self):
        (self.repo / 'README.md').write_text('user repo')
        result = self.lc('list')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.managed / '.leetcode/config.toml').is_file())
        self.assertEqual(sorted(p.name for p in self.repo.iterdir()), ['README.md'])
        result = self.lc('status')
        self.assertIn('Active: none', result.stdout)
        self.assertIn(str(self.managed), result.stdout)

    def test_legacy_workspace_not_implicitly_selected(self):
        workspace.init(self.repo, 'https://leetcode.com')
        result = self.lc('status')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(self.managed), result.stdout)
        self.assertNotIn(str(self.repo) + '\n', result.stdout)
        result = self.lc('--workspace', str(self.repo), 'status')
        self.assertIn(f'Workspace: {self.repo}', result.stdout)

    def test_explicit_workspace_requires_initialization(self):
        path = self.base / 'custom'
        result = self.lc('--workspace', str(path), 'list')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(path.exists())
        self.assertEqual(self.lc('--workspace', str(path), 'init').returncode, 0)
        self.assertTrue((path / '.leetcode/config.toml').is_file())
        self.assertFalse(self.managed.exists())

    def test_import_test_and_use_from_unrelated_directory(self):
        data = {'id': '1', 'slug': 'sample', 'title': 'Sample', 'difficulty': 'Easy', 'method': 'solve', 'params': ['x'], 'template': 'class Solution:\n    def solve(self, x): return x\n', 'cases': [{'args': [True], 'expected': True}]}
        source = self.base / 'input.json'
        source.write_text(json.dumps(data))
        result = self.lc('fetch', '--import-file', str(source))
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.lc('test')
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn('1 passed', result.stdout)
        self.assertEqual(self.lc('use', '1').returncode, 0)
        self.assertEqual(list(self.repo.iterdir()), [])

    def import_two_sum(self):
        result = self.lc('fetch', '--import-file', str(SOURCE.parent / 'examples/two-sum.json'))
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.managed / 'problems/0001-two-sum'

    def test_two_sum_accepts_both_index_orders(self):
        problem = self.import_two_sum()
        (problem / 'solution.py').write_text(
            'class Solution:\n    def twoSum(self, nums, target):\n'
            '        return [1, 0] if target == 9 else [1, 2]\n'
        )
        before = {p.name: p.read_bytes() for p in problem.iterdir()}
        result = self.lc('test', 'two-sum')
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn('2 passed, 0 failed', result.stdout)
        self.assertEqual({p.name: p.read_bytes() for p in problem.iterdir()}, before)

    def test_two_sum_rejects_wrong_or_malformed_indices(self):
        problem = self.import_two_sum()
        for answer in ('[2, 0]', '[0, 0]', '[0, 1, 2]', '[False, 1]', '[0.0, 1]'):
            with self.subTest(answer=answer):
                (problem / 'solution.py').write_text(
                    'class Solution:\n    def twoSum(self, nums, target):\n'
                    f'        return {answer} if target == 9 else [1, 2]\n'
                )
                result = self.lc('test', 'two-sum')
                self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
                self.assertIn('1 passed, 1 failed', result.stdout)

    def test_other_problem_still_requires_exact_list_order(self):
        source = self.base / 'ordered.json'
        source.write_text(json.dumps({
            'id': '1', 'slug': 'ordered-sample', 'title': 'Ordered Sample', 'difficulty': 'Easy',
            'method': 'solve', 'params': ['x'],
            'template': 'class Solution:\n    def solve(self, x): return x[::-1]\n',
            'cases': [{'args': [[0, 1]], 'expected': [0, 1]}],
        }))
        result = self.lc('fetch', '--import-file', str(source))
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.lc('test')
        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        self.assertIn('0 passed, 1 failed', result.stdout)

    def test_init_does_not_reset_existing_workspace(self):
        self.assertEqual(self.lc('init').returncode, 0)
        config = self.managed / '.leetcode/config.toml'
        config.write_text('site = "https://leetcode.cn"\nactive = "existing"\nproblems_dir = "problems"\n')
        result = self.lc('init', '--site', 'global')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('active = "existing"', config.read_text())

    def test_open_from_unrelated_repo_uses_managed_files(self):
        self.home = self.base / 'home with spaces'
        self.home.mkdir()
        self.env['HOME'] = str(self.home)
        self.managed = self.home / '.local/share/zed-leetcode/workspace'
        sentinel = self.repo / 'README.md'
        sentinel.write_text('user repo')
        source = self.base / 'input with spaces.json'
        source.write_text(json.dumps({'id': '1', 'slug': 'sample', 'title': 'Sample', 'difficulty': 'Easy', 'method': 'solve', 'params': []}))
        self.assertEqual(self.lc('fetch', '--import-file', str(source)).returncode, 0)
        fake_bin = self.base / 'bin with spaces'
        fake_bin.mkdir()
        args_file = self.base / 'zed-args.txt'
        fake_zed = fake_bin / 'zed'
        fake_zed.write_text(
            '#!/bin/sh\n'
            # Publish the complete record after lc's startup grace period.
            '/bin/sleep 0.5\n'
            'printf "%s\\n" "$@" > "$ZED_ARGS_FILE.tmp" && /bin/mv "$ZED_ARGS_FILE.tmp" "$ZED_ARGS_FILE"\n'
        )
        fake_zed.chmod(0o700)
        self.env['PATH'] = str(fake_bin) + os.pathsep + self.env.get('PATH', '')
        self.env['ZED_ARGS_FILE'] = str(args_file)
        result = self.lc('open')
        self.assertEqual(result.returncode, 0, result.stderr)
        problem = self.managed / 'problems/0001-sample'
        deadline = time.monotonic() + 5
        while not args_file.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(args_file.exists(), 'Background Zed process did not record its arguments')
        self.assertEqual(args_file.read_text().splitlines(), ['--existing', '--wait', str(problem / 'problem.md'), str(problem / 'solution.py')])
        self.assertEqual([p.name for p in self.repo.iterdir()], ['README.md'])
        self.assertEqual(sentinel.read_text(), 'user repo')

    def test_open_without_active_problem_does_not_start_zed(self):
        self.env['PATH'] = str(self.base / 'no-zed')
        result = self.lc('open')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('No active problem', result.stderr)
        self.assertEqual(list(self.repo.iterdir()), [])

    def create_problem(self):
        workspace.init(self.repo, 'https://leetcode.cn')
        return workspace.create(self.repo, {'id': '1', 'slug': 'sample', 'title': 'Sample', 'difficulty': 'Easy', 'method': 'solve', 'params': []})

    def test_open_returns_without_waiting_for_tabs_to_close(self):
        path = self.create_problem()
        with patch('zed_leetcode.cli.subprocess.Popen') as start:
            start.return_value.wait.side_effect = subprocess.TimeoutExpired('zed', 0.3)
            cli.open_in_zed(path)
        start.assert_called_once_with(
            ['zed', '--existing', '--wait', str(path / 'problem.md'), str(path / 'solution.py')],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        start.return_value.wait.assert_called_once_with(timeout=0.3)

    def test_open_reports_immediate_zed_failure(self):
        path = self.create_problem()
        with patch('zed_leetcode.cli.subprocess.Popen') as start:
            start.return_value.wait.return_value = 1
            with self.assertRaisesRegex(workspace.WorkspaceError, 'Zed could not open'):
                cli.open_in_zed(path)

    def test_open_does_not_create_missing_files(self):
        path = self.create_problem()
        (path / 'solution.py').unlink()
        with (
            patch('zed_leetcode.cli.subprocess.Popen') as start,
            self.assertRaisesRegex(workspace.WorkspaceError, 'Problem file missing'),
        ):
            cli.open_in_zed(path)
        start.assert_not_called()
        self.assertFalse((path / 'solution.py').exists())


if __name__ == '__main__':
    unittest.main()
