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

from zed_leetcode import cli, client, statement, workspace

PNG = b'\x89PNG\r\n\x1a\nfixture'
IMAGE_URL = 'https://assets.leetcode.cn/figure.png'
HTML = f'''
<h2>Example</h2><p>Return x &lt; y.</p>
<img src="{IMAGE_URL}" alt="Example [diagram]">
<pre>Input: x = [3, 4]\nOutput: true</pre><ul><li>First item</li><li>Second item</li></ul>
'''


def question(content=HTML, problem_id='2'):
    return {'question': {
        'questionFrontendId': problem_id, 'questionId': '2', 'titleSlug': 'image-problem',
        'title': 'Image Problem', 'difficulty': 'Medium', 'translatedContent': content,
        'metaData': json.dumps({'name': 'solve', 'params': [{'name': 'x'}]}),
    }}


def image_response(data=PNG, mime='image/png'):
    response = MagicMock()
    body = response.__enter__.return_value
    headers = Message()
    headers['Content-Type'] = mime
    body.headers = headers
    body.read.side_effect = io.BytesIO(data).read
    return response


class StatementTests(unittest.TestCase):
    def setUp(self):
        self.client = client.LeetCodeClient('https://leetcode.cn')
        self.graphql = self.enterContext(patch.object(self.client, 'graphql', return_value=question()))
        self.build_opener = self.enterContext(patch('urllib.request.build_opener'))
        self.open = self.build_opener.return_value.open
        self.open.return_value = image_response()

    def test_fetch_renders_statement_and_preserves_example_extraction(self):
        problem, rendered = self.client.fetch('image-problem')
        self.assertEqual(problem['cases'], [{'args': [[3, 4]], 'expected': True}])
        name, = rendered.images
        self.assertEqual(rendered.images[name], PNG)
        self.assertIn('## Example', rendered.markdown)
        self.assertIn('x &lt; y', rendered.markdown)
        self.assertIn(f'![Example \\[diagram\\]](assets/{name})', rendered.markdown)
        self.assertIn('```\nInput: x = [3, 4]\nOutput: true\n```', rendered.markdown)
        self.assertIn('- First item\n- Second item', rendered.markdown)
        self.assertIn('[View on LeetCode](https://leetcode.cn/problems/image-problem/)', rendered.markdown)
        self.assertNotIn(IMAGE_URL, rendered.markdown)
        request = self.open.call_args.args[0]
        self.assertEqual(request.full_url, IMAGE_URL)
        self.assertEqual(request.get_method(), 'GET')
        self.assertFalse(request.has_header('Cookie'))
        self.assertFalse(request.has_header('Authorization'))
        self.assertIsInstance(self.build_opener.call_args.args[0], client.NoRedirect)

    def test_invalid_image_origins_and_untrusted_markup_are_not_loaded(self):
        urls = ['http://assets.leetcode.cn/a.png', 'https://assets.leetcode.cn.evil.invalid/a.png',
                'https://someone@assets.leetcode.cn/a.png', 'https://assets.leetcode.cn:444/a.png',
                'file:///tmp/a.png', 'data:image/png;base64,AA', 'https://localhost/a.png']
        tags = ''.join(f'<img src="{url}" alt="figure">' for url in urls)
        self.graphql.return_value = question(tags + '<script>hidden</script>&lt;img src=x&gt; ![tracking](https://example.invalid/pixel)')
        rendered = self.client.fetch_statement('image-problem', '2')
        self.open.assert_not_called()
        self.assertEqual(rendered.unavailable_images, len(urls))
        self.assertEqual(rendered.images, {})
        self.assertNotIn('hidden', rendered.markdown)
        self.assertIn('&lt;img src=x&gt;', rendered.markdown)
        self.assertIn(r'\!\[tracking\]', rendered.markdown)

    def test_raster_only_and_response_size_limit(self):
        for data, mime in ((PNG, 'image/svg+xml'), (b'<html>', 'image/png'), (PNG + b'x', 'image/png')):
            with self.subTest(data=data, mime=mime), patch.object(client, 'MAX_IMAGE_BYTES', len(PNG)):
                self.open.return_value = image_response(data, mime)
                rendered = self.client.fetch_statement('image-problem', '2')
                self.assertEqual(rendered.images, {})
                self.assertIn('Image unavailable', rendered.markdown)
                self.assertIn('Return x', rendered.markdown)

    def test_rate_limit_stops_downloads_without_losing_statement(self):
        self.graphql.return_value = question(HTML + '<img src="https://assets.leetcode.cn/figure2.png">')
        self.open.side_effect = urllib.error.HTTPError(IMAGE_URL, 429, 'Too Many Requests', Message(), None)
        rendered = self.client.fetch_statement('image-problem', '2')
        self.open.assert_called_once()
        self.assertEqual(rendered.unavailable_images, 2)
        self.assertIn('Return x', rendered.markdown)

    def test_duplicate_images_and_attempt_limit(self):
        same = f'<img src="{IMAGE_URL}">' * 2
        extras = ''.join(f'<img src="https://assets.leetcode.cn/{i}.png">' for i in range(statement.MAX_IMAGES + 1))
        self.graphql.return_value = question(same + extras)
        self.open.side_effect = lambda *args, **kwargs: image_response()
        rendered = self.client.fetch_statement('image-problem', '2')
        self.assertEqual(self.open.call_count, statement.MAX_IMAGES)
        self.assertEqual(len(rendered.images), 1)
        self.assertEqual(rendered.unavailable_images, 2)


class RefreshTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp).resolve()
        workspace.init(self.root, 'https://leetcode.cn')
        self.problem = workspace.create(self.root, {
            'id': '2', 'slug': 'image-problem', 'title': 'Local title', 'difficulty': 'Medium',
            'method': 'solve', 'params': ['x'], 'description': 'Original local statement',
        })
        (self.problem / 'solution.py').write_text('# User edits\n')
        (self.problem / 'test_cases.json').write_text('{"cases": [], "note": "User cases"}\n')
        workspace.activate(self.root, 'another-problem')
        self.graphql = self.enterContext(patch.object(client.LeetCodeClient, 'graphql', return_value=question()))
        self.open = self.enterContext(patch('urllib.request.build_opener')).return_value.open
        self.open.side_effect = lambda *args, **kwargs: image_response()

    def lc(self, *args):
        output, errors = io.StringIO(), io.StringIO()
        with (patch.object(sys, 'argv', ['lc', '--workspace', str(self.root), *args]),
              patch.dict(os.environ, {'HOME': str(self.root / 'test-home')}),
              contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors)):
            result = cli.main()
        return result, output.getvalue() + errors.getvalue()

    def test_refresh_keeps_solution_cases_metadata_and_active_selection(self):
        protected = [self.problem / name for name in ('solution.py', 'test_cases.json', 'metadata.json')]
        protected.append(self.root / '.leetcode/config.toml')
        before = {p: p.read_bytes() for p in protected}
        for _ in range(2):
            result, info = self.lc('refresh', '2')
            self.assertEqual(result, 0, info)
            self.assertIn('test cases unchanged', info)
        self.assertEqual({p: p.read_bytes() for p in protected}, before)
        asset, = (self.problem / 'assets').iterdir()
        self.assertEqual(asset.read_bytes(), PNG)
        self.assertIn(f'(assets/{asset.name})', (self.problem / 'problem.md').read_text())

    def test_refresh_with_mismatched_problem_id_leaves_statement_intact(self):
        original = (self.problem / 'problem.md').read_bytes()
        self.graphql.return_value = question(problem_id='3')
        result, info = self.lc('refresh', 'image-problem')
        self.assertEqual(result, 1)
        self.assertIn('does not match', info)
        self.assertEqual((self.problem / 'problem.md').read_bytes(), original)
        self.open.assert_not_called()

    def test_refresh_refuses_asset_symlink(self):
        other = self.root / 'elsewhere'
        other.mkdir()
        (self.problem / 'assets').symlink_to(other, target_is_directory=True)
        result, info = self.lc('refresh', 'image-problem')
        self.assertEqual(result, 1)
        self.assertIn('symlink', info)
        self.assertEqual(list(other.iterdir()), [])
        self.assertIn('Original local statement', (self.problem / 'problem.md').read_text())

    def test_online_fetch_writes_assets_and_keeps_default_no_overwrite(self):
        result, info = self.lc('fetch', 'image-problem')
        self.assertEqual(result, 1)
        self.assertIn('will not be overwritten', info)
        self.assertFalse((self.problem / 'assets').exists())
        self.assertEqual((self.problem / 'solution.py').read_text(), '# User edits\n')
        fresh = self.root / 'fresh'
        workspace.init(fresh, 'https://leetcode.cn')
        self.root = fresh
        result, info = self.lc('fetch', 'image-problem')
        self.assertEqual(result, 0, info)
        self.assertIn('Saved 1 statement image', info)
        problem = fresh / 'problems/0002-image-problem'
        asset, = (problem / 'assets').iterdir()
        self.assertEqual(asset.read_bytes(), PNG)
        self.assertIn(f'(assets/{asset.name})', (problem / 'problem.md').read_text())
        self.assertEqual(workspace.read_config(fresh)['active'], 'image-problem')


if __name__ == '__main__':
    unittest.main()
