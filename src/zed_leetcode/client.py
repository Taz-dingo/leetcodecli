"""Small adapter for the undocumented LeetCode website GraphQL interface."""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from html.parser import HTMLParser
from http.client import HTTPException
from typing import Any

from . import study_plan
from .statement import Image, Statement, render
from .workspace import WorkspaceError

IMAGE_HOSTS = {'assets.leetcode.cn', 'assets.leetcode-cn.com', 'assets.leetcode.com'}
MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_PLAN_PAGE_BYTES = 2 * 1024 * 1024
RASTER_IMAGES = {
    'image/png': ('png', (b'\x89PNG\r\n\x1a\n',)),
    'image/jpeg': ('jpg', (b'\xff\xd8\xff',)),
    'image/gif': ('gif', (b'GIF87a', b'GIF89a')),
    'image/webp': ('webp', (b'RIFF',)),
}

LIST = '''query problemsetQuestionList($categorySlug: String, $limit: Int, $skip: Int, $filters: QuestionListFilterInput) {
  problemsetQuestionList(categorySlug: $categorySlug, limit: $limit, skip: $skip, filters: $filters) {
    total questions { questionFrontendId: frontendQuestionId title translatedTitle: titleCn titleSlug difficulty }
  }
}'''
DETAIL = '''query questionData($titleSlug: String!) {
  question(titleSlug: $titleSlug) { questionId questionFrontendId title translatedTitle titleSlug difficulty
    content translatedContent metaData codeSnippets { langSlug code } sampleTestCase }
}'''


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ('p', 'pre', 'br', 'li', 'h2', 'h3'):
            self.parts.append('\n')

    def handle_endtag(self, tag: str) -> None:
        if tag in ('p', 'pre', 'li'):
            self.parts.append('\n')

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_text(content: str) -> str:
    parser = TextExtractor()
    parser.feed(content)
    return re.sub(r'\n{3,}', '\n\n', ''.join(parser.parts)).strip()


def extract_cases(description: str, params: list[str]) -> list[dict[str, Any]]:
    """Extract only unambiguous single-line JSON input/output examples."""
    cases = []
    for match in re.finditer(r'(?:输入|Input)\s*[:：]\s*([^\n]+)\n\s*(?:输出|Output)\s*[:：]\s*([^\n]+)', description, re.IGNORECASE):
        raw_args, raw_output = match.groups()
        try:
            decoder = json.JSONDecoder()
            values = {}
            pos = 0
            while pos < len(raw_args):
                found = re.match(r'\s*,?\s*([A-Za-z_][A-Za-z_0-9]*)\s*=\s*', raw_args[pos:])
                if not found:
                    raise ValueError('unsupported input')
                pos += found.end()
                value, end = decoder.raw_decode(raw_args, pos)
                values[found.group(1)] = value
                pos = end
            if set(values) != set(params):
                continue
            expected = json.loads(raw_output.strip())
            cases.append({'args': [values[p] for p in params], 'expected': expected})
        except (ValueError, TypeError):
            continue
    return cases


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


class _PublicPlanPage(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.capture = False
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == 'script' and dict(attrs).get('id') == '__NEXT_DATA__':
            self.capture = True

    def handle_endtag(self, tag: str) -> None:
        if tag == 'script':
            self.capture = False

    def handle_data(self, data: str) -> None:
        if self.capture:
            self.parts.append(data)


def _parse_study_plan(html: str, slug: str) -> study_plan.Plan:
    page = _PublicPlanPage()
    page.feed(html)
    page.close()
    try:
        doc = json.loads(''.join(page.parts))
        queries = doc['props']['pageProps']['dehydratedState']['queries']
        detail, = (query['state']['data']['studyPlanV2Detail'] for query in queries
                   if isinstance(query['state'].get('data'), dict) and 'studyPlanV2Detail' in query['state']['data'])
        if detail['slug'] != slug:
            raise ValueError('Unexpected plan slug')
        if detail.get('premiumOnly') is not False:
            raise WorkspaceError('This study plan is not publicly available; the local catalog was not updated.')
        groups = {}
        for group in detail['planSubGroups']:
            name = group['name'].strip()
            questions = group['questions']
            if not isinstance(questions, list) or name in groups or group['questionNum'] != len(questions):
                raise ValueError('Incomplete or duplicate study plan group')
            if group.get('premiumOnly') is not False or any(q.get('paidOnly') is not False for q in questions):
                raise WorkspaceError('This study plan includes restricted content; the local catalog was not updated.')
            groups[name] = [[q['questionFrontendId'], q['titleSlug'], q.get('translatedTitle') or q['title'], q['difficulty']]
                            for q in questions]
        catalog = {'title': detail['name'], 'source': study_plan.source_url(slug),
                   'snapshot': date.today().isoformat(), 'groups': groups}
        return study_plan.parse_catalog(study_plan.plan_name(slug), catalog)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise WorkspaceError('Public study plan data is unavailable or its format changed; the local catalog was not updated.') from error


class LeetCodeClient:
    def __init__(self, site: str) -> None:
        if site not in ('https://leetcode.cn', 'https://leetcode.com'):
            raise WorkspaceError('Invalid LeetCode site.')
        self.site = site

    def graphql(self, query: str, variables: dict[str, Any], name: str) -> dict[str, Any]:
        body = json.dumps({'query': query, 'variables': variables, 'operationName': name}).encode()
        request = urllib.request.Request(self.site + '/graphql/', data=body, headers={'Content-Type': 'application/json', 'User-Agent': 'leetcli-cn/0.1'})
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                result = json.load(response)
        except urllib.error.HTTPError as e:
            raise WorkspaceError(f'LeetCode HTTP {e.code}: request rejected; check access or try again later.') from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            raise WorkspaceError(f'LeetCode request failed ({type(e).__name__}); check network and try again.') from None
        if not isinstance(result, dict) or result.get('errors') or not isinstance(result.get('data'), dict):
            raise WorkspaceError('LeetCode GraphQL rejected the request or changed its response; see docs/api-research.md.')
        return result['data']

    def fetch_study_plan(self, reference: str) -> study_plan.Plan:
        if self.site != 'https://leetcode.cn':
            raise WorkspaceError('Online study plan fetch is supported only in a leetcode.cn workspace.')
        slug = study_plan.online_slug(reference)
        # The user input is normalized to a slug; never request a supplied URL directly.
        request = urllib.request.Request(study_plan.source_url(slug), headers={'User-Agent': 'leetcli-cn/0.1', 'Accept': 'text/html'})
        try:
            opener = urllib.request.build_opener(NoRedirect())
            with opener.open(request, timeout=12) as response:
                if response.headers.get_content_type() != 'text/html':
                    raise WorkspaceError('Unexpected study plan response; the local catalog was not updated.')
                body = response.read(MAX_PLAN_PAGE_BYTES + 1)
            if len(body) > MAX_PLAN_PAGE_BYTES:
                raise WorkspaceError('Study plan page is too large; the local catalog was not updated.')
            html = body.decode('utf-8')
        except urllib.error.HTTPError as error:
            error.close()
            raise WorkspaceError(f'LeetCode HTTP {error.code}: cannot fetch this public study plan; the local catalog was not updated.') from error
        except (OSError, ValueError, HTTPException) as error:
            raise WorkspaceError('Could not read the public study plan page; the local catalog was not updated.') from error
        return _parse_study_plan(html, slug)

    def search(self, keyword: str, difficulty: str | None) -> list[dict[str, Any]]:
        if self.site != 'https://leetcode.cn':
            raise WorkspaceError('Online search is currently supported only on leetcode.cn.')
        filters: dict[str, str] = {}
        if keyword:
            filters['searchKeywords'] = keyword
        if difficulty:
            filters['difficulty'] = difficulty.upper()
        result = self.graphql(LIST, {'categorySlug': '', 'limit': 50, 'skip': 0, 'filters': filters}, 'problemsetQuestionList')
        page = result.get('problemsetQuestionList')
        if not isinstance(page, dict) or not isinstance(page.get('questions'), list):
            raise WorkspaceError('Unexpected question list response.')
        return [{**item, 'questionFrontendId': item.get('questionFrontendId', item.get('frontendQuestionId')), 'translatedTitle': item.get('translatedTitle', item.get('titleCn'))} for item in page['questions']]

    def _question(self, slug: str) -> tuple[dict[str, Any], str]:
        if not re.fullmatch(r'[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*', slug):
            raise WorkspaceError('Invalid problem slug.')
        question = self.graphql(DETAIL, {'titleSlug': slug}, 'questionData').get('question')
        if not isinstance(question, dict) or question.get('titleSlug') != slug:
            raise WorkspaceError('Question unavailable or unexpected; no bypass attempted.')
        content = question.get('translatedContent') or question.get('content')
        if not isinstance(content, str) or not content.strip():
            raise WorkspaceError('Question content unavailable or requires access; no bypass attempted.')
        return question, content

    def _render_statement(self, slug: str, content: str) -> Statement:
        source = f'{self.site}/problems/{slug}/'
        opener = urllib.request.build_opener(NoRedirect())
        stop_downloads = False

        def download(src: str) -> Image | None:
            nonlocal stop_downloads
            if stop_downloads or len(src) > 2048:
                return None
            try:
                parsed = urllib.parse.urlsplit(urllib.parse.urljoin(source, src))
                if parsed.scheme != 'https' or parsed.netloc.lower() not in IMAGE_HOSTS:
                    return None
                url = parsed._replace(fragment='').geturl()
                request = urllib.request.Request(url, headers={'User-Agent': 'leetcli-cn/0.1', 'Accept': 'image/*'})
                with opener.open(request, timeout=5) as response:
                    mime = response.headers.get_content_type()
                    if mime not in RASTER_IMAGES:
                        return None
                    ext, signatures = RASTER_IMAGES[mime]
                    data = response.read(MAX_IMAGE_BYTES + 1)
                    if len(data) > MAX_IMAGE_BYTES or not data.startswith(signatures):
                        return None
                    if mime == 'image/webp' and data[8:12] != b'WEBP':
                        return None
                    return f'{hashlib.sha256(data).hexdigest()}.{ext}', data
            except urllib.error.HTTPError as e:
                stop_downloads = e.code in (401, 403, 429)
                e.close()
                return None
            except (OSError, HTTPException, ValueError):
                return None

        return render(content, source, download)

    def fetch_statement(self, slug: str, problem_id: str) -> Statement:
        if self.site != 'https://leetcode.cn':
            raise WorkspaceError('Online statement refresh is currently supported only on leetcode.cn.')
        q, content = self._question(slug)
        if str(q.get('questionFrontendId')) != problem_id:
            raise WorkspaceError('Online problem ID does not match the local problem; statement was not replaced.')
        return self._render_statement(slug, content)

    def fetch(self, identifier: str) -> tuple[dict[str, Any], Statement]:
        slug = identifier
        if identifier.isdigit():
            items = self.search(identifier, None)
            matches = [x for x in items if str(x.get('questionFrontendId')) == identifier]
            if not matches:
                raise WorkspaceError(f'Problem {identifier} not found in search results; try its slug.')
            slug = matches[0]['titleSlug']
        q, content = self._question(slug)
        try:
            meta = json.loads(q['metaData'])
            name = meta['name']
            params = [p['name'] for p in meta['params']]
            snippets = q.get('codeSnippets') or []
            template = next((s['code'] for s in snippets if s.get('langSlug') == 'python3'), None)
            data = {'id': q['questionFrontendId'], 'slug': slug, 'title': q.get('translatedTitle') or q['title'],
                    'difficulty': q['difficulty'], 'method': name, 'params': params, 'question_id': str(q['questionId']),
                    'template': template, 'cases': extract_cases(html_text(content), params)}
        except (KeyError, TypeError, ValueError) as e:
            raise WorkspaceError('Question metadata is missing or unsupported (design and interactive problems are not supported).') from e
        return data, self._render_statement(slug, content)

    def submit(self, slug: str, code: str, question_id: str | None = None, timeout: float = 60) -> dict[str, str]:
        if self.site != 'https://leetcode.cn':
            raise WorkspaceError('Online submission currently supports only leetcode.cn.')
        if not re.fullmatch(r'[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*', slug):
            raise WorkspaceError('Invalid problem slug.')
        from .auth import get_credentials
        session, csrf = get_credentials()
        if any(not re.fullmatch(r'[\x21-\x3a\x3c-\x7e]+', value) for value in (session, csrf)):
            raise WorkspaceError('Invalid authentication environment variables.')
        if not question_id:
            q = self.graphql(DETAIL, {'titleSlug': slug}, 'questionData').get('question')
            question_id = str(q.get('questionId', '')) if isinstance(q, dict) else ''
        if not str(question_id).isdigit():
            raise WorkspaceError('Missing or invalid internal question ID; fetch the problem again.')
        headers = {'Content-Type': 'application/json', 'User-Agent': 'leetcli-cn/0.1',
                   'Cookie': f'LEETCODE_SESSION={session}; csrftoken={csrf}', 'x-csrftoken': csrf,
                   'Origin': self.site, 'Referer': f'{self.site}/problems/{slug}/'}
        opener = urllib.request.build_opener(NoRedirect())

        def request(url: str, body: dict[str, Any] | None, request_timeout: float) -> dict[str, Any]:
            data = json.dumps(body).encode() if body is not None else None
            req = urllib.request.Request(url, data=data, headers=headers)
            try:
                with opener.open(req, timeout=request_timeout) as response:
                    result = json.load(response)
            except urllib.error.HTTPError as e:
                raise WorkspaceError(f'LeetCode returned HTTP {e.code}; authentication, permissions, or access restrictions may apply.') from None
            except (urllib.error.URLError, TimeoutError, OSError, ValueError):
                raise WorkspaceError('LeetCode request failed or returned invalid JSON; do not retry a submission until its status is checked.') from None
            if not isinstance(result, dict):
                raise WorkspaceError('Unexpected LeetCode response; submission status is unknown.')
            return result

        deadline = time.monotonic() + timeout
        result = request(f'{self.site}/problems/{slug}/submit/',
                         {'lang': 'python3', 'question_id': int(question_id), 'typed_code': code, 'test_mode': False, 'judge_type': 'large'}, min(15, timeout))
        submission_id = str(result.get('submission_id', ''))
        if not submission_id.isdigit():
            raise WorkspaceError('No submission ID returned; submission may have failed or the interface changed. Check the website before retrying.')
        print(f'Submission ID: {submission_id}', flush=True)
        while time.monotonic() < deadline:
            time.sleep(min(2, max(0, deadline - time.monotonic())))
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                result = request(f'{self.site}/submissions/detail/{submission_id}/check/', None, min(15, remaining))
            except WorkspaceError as e:
                raise WorkspaceError(f'Could not check submission {submission_id}; its result is unknown. {e}') from None
            if result.get('state') == 'SUCCESS':
                status = result.get('status_msg')
                if not isinstance(status, str) or not re.fullmatch(r'[A-Za-z0-9 _-]{1,80}', status) or session in status or csrf in status:
                    raise WorkspaceError(f'Submission {submission_id} completed but returned an unrecognized status.')
                def safe_metric(value: Any) -> str:
                    value = str(value or '')
                    return value if re.fullmatch(r'[0-9. A-Za-z/%-]{1,40}', value) and session not in value and csrf not in value else ''
                return {'submission_id': submission_id, 'status': status,
                        'runtime': safe_metric(result.get('status_runtime')), 'memory': safe_metric(result.get('status_memory'))}
            if result.get('state') not in ('PENDING', 'STARTED', 'RUNNING'):
                raise WorkspaceError(f'Submission {submission_id} returned an unknown state; check the website.')
        raise WorkspaceError(f'Timed out waiting for submission {submission_id}; its result is unknown. Check the website before retrying.')
