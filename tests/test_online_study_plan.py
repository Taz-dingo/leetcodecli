import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from unittest.mock import MagicMock, patch

from zed_leetcode import cli, client, study_plan, workspace


def plan_page(slug='leetcode-75', *, restricted=False, count=2, duplicate=False):
    questions = [
        {'questionFrontendId': '1768', 'titleSlug': 'merge-strings-alternately',
         'title': 'Merge Strings Alternately', 'translatedTitle': '交替合并字符串', 'difficulty': 'EASY', 'paidOnly': False},
        {'questionFrontendId': '1071', 'titleSlug': 'greatest-common-divisor-of-strings',
         'title': 'Greatest Common Divisor of Strings', 'difficulty': 'EASY', 'paidOnly': restricted},
    ]
    if duplicate:
        questions[1]['titleSlug'] = questions[0]['titleSlug']
    if slug == 'top-100-liked':
        questions[0] = {'questionFrontendId': '1', 'titleSlug': 'two-sum', 'title': 'Two Sum',
                        'difficulty': 'EASY', 'paidOnly': False}
    detail = {'slug': slug, 'name': 'Fixture plan', 'premiumOnly': False, 'planSubGroups': [
        {'name': '专题', 'premiumOnly': False, 'questionNum': count, 'questions': questions},
    ]}
    payload = {'props': {'pageProps': {'dehydratedState': {'queries': [{'state': {'data': {'studyPlanV2Detail': detail}}}]}}}}
    return ('<script>ignored</script><script type="application/json" id="__NEXT_DATA__">'
            + json.dumps(payload, ensure_ascii=False) + '</script>').encode('utf-8')


def response(body, content_type='text/html; charset=utf-8'):
    result = MagicMock()
    headers = Message()
    headers['Content-Type'] = content_type
    stream = result.__enter__.return_value
    stream.headers = headers
    stream.read.side_effect = io.BytesIO(body).read
    return result


class OnlinePlanTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        workspace.init(self.root, 'https://leetcode.cn')
        self.catalogs = self.root / '.leetcode/plan-catalogs'
        self.progress = self.root / '.leetcode/plans.json'
        self.client = client.LeetCodeClient('https://leetcode.cn')
        self.build_opener = self.enterContext(patch.object(client.urllib.request, 'build_opener'))
        self.open = self.build_opener.return_value.open
        self.enterContext(patch.dict(os.environ, {'HOME': str(self.root / 'home'),
                                                  'LEETCODE_SESSION': 'fake-session', 'LEETCODE_CSRF_TOKEN': 'fake-csrf'}))

    def command(self, *args):
        output = io.StringIO()
        with (patch.object(sys, 'argv', ['lc', '--workspace', str(self.root), 'plan', *args]),
              contextlib.redirect_stdout(output), contextlib.redirect_stderr(output)):
            result = cli.main()
        return result, output.getvalue()

    def test_fetch_catalog_then_use_it_offline(self):
        self.open.return_value = response(plan_page())
        code, result = self.command('fetch', 'https://leetcode.cn/studyplan/leetcode-75?example=ignored#topics')
        self.assertEqual(code, 0, result)
        self.assertIn('Saved plan leetcode-75', result)
        self.assertFalse(self.progress.exists())
        self.assertEqual(list((self.root / 'problems').iterdir()), [])
        request, = self.open.call_args.args
        self.assertEqual(request.full_url, 'https://leetcode.cn/studyplan/leetcode-75/')
        self.assertEqual(request.get_method(), 'GET')
        self.assertFalse(request.has_header('Cookie'))
        self.assertFalse(request.has_header('Authorization'))
        redirect, = self.build_opener.call_args.args
        self.assertIsInstance(redirect, client.NoRedirect)
        self.assertEqual(self.command('start', 'leetcode-75')[0], 0)
        code, result = self.command('show')
        self.assertEqual(code, 0, result)
        self.assertLess(result.index('交替合并字符串'), result.index('Greatest Common Divisor'))
        self.assertIn('专题', result)
        self.assertIn('leetcode-75', self.command('list')[1])
        code, result = self.command('status')
        self.assertEqual(code, 0, result)
        self.assertIn('0/2 practiced', result)
        self.open.assert_called_once()

    def test_refresh_hot100_uses_the_same_progress_key(self):
        self.assertEqual(self.command('start', 'hot100')[0], 0)
        self.assertEqual(self.command('done', '1', '--review')[0], 0)
        before = self.progress.read_bytes()
        config_before = (self.root / '.leetcode/config.toml').read_bytes()
        self.open.return_value = response(plan_page('top-100-liked'))
        code, result = self.command('fetch', 'hot100')
        self.assertEqual(code, 0, result)
        self.assertIn('Saved plan hot100', result)
        self.assertEqual(self.open.call_args.args[0].full_url, 'https://leetcode.cn/studyplan/top-100-liked/')
        self.assertEqual(self.progress.read_bytes(), before)
        self.assertEqual((self.root / '.leetcode/config.toml').read_bytes(), config_before)
        self.assertTrue((self.catalogs / 'hot100.json').is_file())
        self.assertEqual(study_plan.load('top-100-liked', self.root).name, 'hot100')
        code, result = self.command('status')
        self.assertEqual(code, 0, result)
        self.assertIn('1/2 practiced; 0 done; 1 to review.', result)
        self.assertIn('Review: 1', result)

    def test_failed_refresh_preserves_previous_catalog(self):
        self.open.return_value = response(plan_page())
        self.assertEqual(self.command('fetch', 'leetcode-75')[0], 0)
        saved = self.catalogs / 'leetcode-75.json'
        before = saved.read_bytes()
        payloads = [plan_page('different-slug'), plan_page(count=3), plan_page(duplicate=True),
                    plan_page(restricted=True), b'<html>CAPTCHA</html>']
        for payload in payloads:
            with self.subTest(payload=payload[:80]):
                self.open.return_value = response(payload)
                code, result = self.command('fetch', 'leetcode-75')
                self.assertEqual(code, 1, result)
                self.assertIn('local catalog was not updated', result)
                self.assertEqual(saved.read_bytes(), before)
        for status in (302, 403, 429):
            with self.subTest(status=status):
                self.open.reset_mock()
                self.open.side_effect = urllib.error.HTTPError('https://leetcode.cn/', status, 'fixture', Message(), None)
                code, result = self.command('fetch', 'leetcode-75')
                self.assertEqual(code, 1, result)
                self.assertIn(f'HTTP {status}', result)
                self.assertEqual(saved.read_bytes(), before)
                self.open.assert_called_once()

    def test_rejects_non_official_references_before_network(self):
        for reference in ('https://leetcode.com/studyplan/leetcode-75/', 'https://localhost/studyplan/leetcode-75/',
                          'https://leetcode.cn@elsewhere.invalid/studyplan/x/', 'http://leetcode.cn/studyplan/x/',
                          'https://leetcode.cn/studyplan/%2e%2e/', '../../x', 'https://leetcode.cn/problem-list/x/'):
            with (self.subTest(reference=reference),
                  self.assertRaisesRegex(workspace.WorkspaceError, 'Use a study plan slug')):
                self.client.fetch_study_plan(reference)
        self.open.assert_not_called()

    def test_rejects_oversized_or_non_html_page(self):
        with patch.object(client, 'MAX_PLAN_PAGE_BYTES', 8):
            self.open.return_value = response(b'x' * 10)
            with self.assertRaisesRegex(workspace.WorkspaceError, 'too large'):
                self.client.fetch_study_plan('leetcode-75')
            self.open.return_value.__enter__.return_value.read.assert_called_once_with(9)
        self.open.return_value = response(b'{}', 'application/json')
        with self.assertRaisesRegex(workspace.WorkspaceError, 'Unexpected study plan response'):
            self.client.fetch_study_plan('leetcode-75')

    def test_catalog_symlink_is_not_overwritten(self):
        outside = self.root / 'existing.txt'
        outside.write_text('keep me')
        self.catalogs.mkdir()
        (self.catalogs / 'leetcode-75.json').symlink_to(outside)
        self.open.return_value = response(plan_page())
        code, result = self.command('fetch', 'leetcode-75')
        self.assertEqual(code, 1, result)
        self.assertIn('symlink', result)
        self.assertEqual(outside.read_text(), 'keep me')


if __name__ == '__main__':
    unittest.main()
