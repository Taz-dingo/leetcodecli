import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from zed_leetcode import cli, client, study_plan, workspace
from zed_leetcode.statement import Statement

SOURCE = Path(__file__).resolve().parents[1] / 'src'


def problem_data(id_, slug):
    return {'id': id_, 'slug': slug, 'title': slug, 'difficulty': 'Easy', 'method': 'solve', 'params': []}


class StudyPlanTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = base / 'home'
        self.caller = base / 'caller'
        self.home.mkdir()
        self.caller.mkdir()
        self.root = self.home / '.local/share/zed-leetcode/workspace'
        self.progress = self.root / '.leetcode/plans.json'
        self.env = {**os.environ, 'HOME': str(self.home), 'PYTHONPATH': str(SOURCE)}
        self.env.pop('LEETCODE_SESSION', None)
        self.env.pop('LEETCODE_CSRF_TOKEN', None)

    def lc(self, *args):
        return subprocess.run([sys.executable, '-m', 'zed_leetcode.cli', *args], cwd=self.caller,
                              env=self.env, capture_output=True, text=True, timeout=15)

    def run_plan(self, *args):
        output = io.StringIO()
        with (patch.dict(os.environ, self.env, clear=True),
              patch.object(sys, 'argv', ['lc', '--workspace', str(self.root), 'plan', *args]),
              contextlib.redirect_stdout(output), contextlib.redirect_stderr(output)):
            result = cli.main()
        return result, output.getvalue()

    def start(self):
        result = self.lc('plan', 'start', 'hot100')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_hot100_catalog_has_all_topics_and_unique_problems(self):
        plan = study_plan.load('hot100')
        self.assertEqual(plan.source, 'https://leetcode.cn/studyplan/top-100-liked/')
        self.assertEqual(len(plan.problems), 100)
        self.assertEqual(len({q.group for q in plan.problems}), 17)
        self.assertEqual(len({q.id for q in plan.problems}), 100)
        self.assertEqual(len({q.slug for q in plan.problems}), 100)
        self.assertEqual([q.slug for q in plan.problems[:3]], ['two-sum', 'group-anagrams', 'longest-consecutive-sequence'])
        self.assertEqual(plan.problems[-1].slug, 'find-the-duplicate-number')
        self.assertTrue(all(q.id.isdigit() and re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', q.slug) for q in plan.problems))

    def test_list_and_show_work_offline_before_start(self):
        result = self.lc('plan', 'list')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('100 problems', result.stdout)
        self.assertEqual(list(self.home.iterdir()), [])
        result = self.lc('plan', 'show', 'hot100')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('哈希', result.stdout)
        self.assertIn('[todo] 287', result.stdout)
        self.assertEqual(result.stdout.count('[todo]'), 100)
        self.assertFalse(self.progress.exists())
        self.assertEqual(list(self.caller.iterdir()), [])

    def test_next_reuses_local_files_and_keeps_review_items_available(self):
        self.start()
        first = workspace.create(self.root, problem_data('1', 'two-sum'))
        (first / 'solution.py').write_text('# old solution\n')
        attempt = workspace.retry(first, {'method': 'solve', 'params': []})
        attempt.solution.write_text('# current solution\n')
        second = workspace.create(self.root, problem_data('49', 'group-anagrams'))
        with patch.object(client.LeetCodeClient, 'fetch') as fetch:
            result, output = self.run_plan('next')
            self.assertEqual(result, 0, output)
            self.assertIn('two-sum', output)
            result, output = self.run_plan('done', '--review')
            self.assertEqual(result, 0, output)
            result, output = self.run_plan('next')
            self.assertEqual(result, 0, output)
            self.assertIn('group-anagrams', output)
            result, output = self.run_plan('next', '--review')
            self.assertEqual(result, 0, output)
            self.assertIn('lc retry', output)
            fetch.assert_not_called()
        self.assertEqual(workspace.read_config(self.root)['active'], 'two-sum')
        self.assertEqual(workspace.active_attempt(first), attempt)
        self.assertEqual(attempt.solution.read_text(), '# current solution\n')
        self.assertEqual((first / 'solution.py').read_text(), '# old solution\n')
        self.assertTrue((second / 'solution.py').exists())
        count = self.lc('plan', 'status')
        self.assertEqual(count.returncode, 0, count.stderr)
        self.assertIn('1/100 practiced; 0 done; 1 to review.', count.stdout)
        self.assertIn('Next: 49', count.stdout)
        self.assertIn('Review: 1', count.stdout)
        self.start()
        self.assertEqual(study_plan.read_progress(self.root).marks('hot100'), {'two-sum': 'review'})
        result = self.lc('plan', 'done')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(study_plan.read_progress(self.root).marks('hot100'), {'two-sum': 'done'})
        result = self.lc('plan', 'next', '--review')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('No problems marked for review', result.stdout)

    def test_next_fetches_just_one_missing_problem_and_never_marks_it_done(self):
        self.start()
        before = self.progress.read_bytes()
        fixture = {**problem_data('1', 'two-sum'), 'cases': []}, Statement('Example', {}, 0)
        with patch.object(client.LeetCodeClient, 'fetch', return_value=fixture) as fetch:
            for _ in range(2):
                result, output = self.run_plan('next')
                self.assertEqual(result, 0, output)
                self.assertIn('two-sum', output)
            fetch.assert_called_once_with('two-sum')
        self.assertEqual([m['slug'] for _, m in workspace.problems(self.root)], ['two-sum'])
        self.assertEqual(self.progress.read_bytes(), before)

    def test_failed_or_mismatched_fetch_keeps_selection_and_progress(self):
        self.start()
        workspace.create(self.root, problem_data('49', 'group-anagrams'))
        before = self.progress.read_bytes()
        with patch.object(client.LeetCodeClient, 'fetch', side_effect=workspace.WorkspaceError('LeetCode HTTP 429')) as fetch:
            result, output = self.run_plan('next')
            self.assertEqual(result, 1)
            self.assertIn('https://leetcode.cn/problems/two-sum/', output)
            fetch.assert_called_once_with('two-sum')
        mismatch = problem_data('42', 'two-sum'), Statement('Wrong problem', {}, 0)
        with patch.object(client.LeetCodeClient, 'fetch', return_value=mismatch):
            result, output = self.run_plan('next')
            self.assertEqual(result, 1)
            self.assertIn('does not match', output)
        self.assertEqual(workspace.read_config(self.root)['active'], 'group-anagrams')
        self.assertEqual([m['slug'] for _, m in workspace.problems(self.root)], ['group-anagrams'])
        self.assertEqual(self.progress.read_bytes(), before)

    def test_can_mark_problem_done_when_practiced_elsewhere(self):
        self.start()
        result = self.lc('plan', 'done', '146')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('lru-cache', result.stdout)
        self.assertEqual(list((self.root / 'problems').iterdir()), [])
        self.assertEqual(study_plan.read_progress(self.root).marks('hot100'), {'lru-cache': 'done'})
        before = self.progress.read_bytes()
        result = self.lc('plan', 'done', 'not-in-plan')
        self.assertEqual(result.returncode, 1)
        self.assertIn('is not in hot100', result.stderr)
        self.assertEqual(self.progress.read_bytes(), before)

    def test_malformed_progress_is_not_reset(self):
        self.start()
        corrupt = '{"version":1,"active":"hot100","plans":{"hot100":{"two-sum":{}}}}'
        self.progress.write_text(corrupt)
        result = self.lc('plan', 'start', 'hot100')
        self.assertEqual(result.returncode, 1)
        self.assertIn('Invalid study plan progress', result.stderr)
        self.assertEqual(self.progress.read_text(), corrupt)


if __name__ == '__main__':
    unittest.main()
