"""Bundled study plan catalogs and local progress, independent of the website."""
from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass, field
from datetime import date
from importlib.resources import files
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .workspace import WorkspaceError

BUILTINS = {'hot100': 'hot100.json'}
REMOTE_SLUGS = {'hot100': 'top-100-liked'}
SLUG = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')


def valid_slug(slug: str) -> bool:
    return len(slug) <= 120 and SLUG.fullmatch(slug) is not None


def plan_name(slug: str) -> str:
    return 'hot100' if slug == 'top-100-liked' else slug


def source_url(slug: str) -> str:
    return f'https://leetcode.cn/studyplan/{REMOTE_SLUGS.get(slug, slug)}/'


def online_slug(reference: str) -> str:
    reference = reference.strip()
    if valid_slug(reference):
        return REMOTE_SLUGS.get(reference, reference)
    error = 'Use a study plan slug or a https://leetcode.cn/studyplan/<slug>/ link.'
    try:
        url = urlsplit(reference)
    except ValueError as exc:
        raise WorkspaceError(error) from exc
    match = re.fullmatch(r'/studyplan/([^/]+)/?', url.path)
    if url.scheme != 'https' or url.netloc != 'leetcode.cn' or match is None or not valid_slug(match[1]):
        raise WorkspaceError(error)
    return REMOTE_SLUGS.get(match[1], match[1])


@dataclass(frozen=True)
class Problem:
    id: str
    slug: str
    title: str
    difficulty: str
    group: str

    @property
    def label(self) -> str:
        return f'{self.id}  {self.title}  {self.difficulty}  {self.slug}'


@dataclass(frozen=True)
class Plan:
    name: str
    title: str
    source: str
    snapshot: str
    problems: tuple[Problem, ...]

    def resolve(self, identifier: str) -> Problem:
        for problem in self.problems:
            if identifier in (problem.slug, problem.id):
                return problem
        raise WorkspaceError(f'Problem {identifier!r} is not in {self.name}.')

    def next_problem(self, marks: dict[str, str], *, review: bool = False) -> Problem | None:
        if review:
            return next((problem for problem in self.problems if marks.get(problem.slug) == 'review'), None)
        return next((problem for problem in self.problems if problem.slug not in marks), None)


def _label(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 200 or not value.isprintable():
        raise ValueError('Invalid study plan label')
    return value.strip()


def parse_catalog(name: str, catalog: dict[str, Any]) -> Plan:
    """Validate the compact format before showing or persisting data from a page."""
    if catalog['source'] != source_url(name):
        raise ValueError('Mismatched study plan source')
    date.fromisoformat(catalog['snapshot'])
    problems = []
    ids: set[str] = set()
    slugs: set[str] = set()
    groups = catalog['groups']
    if not isinstance(groups, dict) or not groups:
        raise ValueError('No study plan groups')
    for group, rows in groups.items():
        group = _label(group)
        if not isinstance(rows, list) or not rows:
            raise ValueError('Empty study plan group')
        for row in rows:
            if not isinstance(row, list) or len(row) != 4:
                raise ValueError('Invalid study plan entry')
            id_, slug, title, difficulty = row
            if (not isinstance(id_, str) or not re.fullmatch(r'[A-Z0-9]+(?: [A-Z0-9]+)*', id_)
                    or len(id_) > 24 or id_ in ids or not isinstance(slug, str) or not valid_slug(slug)
                    or slug in slugs or difficulty not in ('EASY', 'MEDIUM', 'HARD')):
                raise ValueError('Invalid or duplicate study plan entry')
            ids.add(id_)
            slugs.add(slug)
            problems.append(Problem(id_, slug, _label(title), difficulty, group))
    return Plan(name, _label(catalog['title']), catalog['source'], catalog['snapshot'], tuple(problems))


def _catalog_dir(root: Path) -> Path:
    directory = root / '.leetcode' / 'plan-catalogs'
    if directory.parent.is_symlink() or directory.is_symlink():
        raise WorkspaceError('Refusing to use study plan catalogs through a symlink.')
    return directory


def _catalog_file(root: Path, name: str) -> Path:
    path = _catalog_dir(root) / f'{name}.json'
    if path.is_symlink():
        raise WorkspaceError('Refusing to use a symlink as a study plan catalog.')
    return path


def available_names(root: Path | None) -> list[str]:
    names = set(BUILTINS)
    if root is not None:
        directory = _catalog_dir(root)
        if directory.exists():
            names.update(path.stem for path in directory.iterdir() if path.suffix == '.json'
                         and valid_slug(path.stem) and path.stem == plan_name(path.stem))
    return sorted(names)


def load(name: str, root: Path | None = None) -> Plan:
    name = plan_name(name)
    if not valid_slug(name):
        raise WorkspaceError(f'Invalid study plan name {name!r}. Run lc plan list.')
    if root is not None:
        path = _catalog_file(root, name)
        try:
            return parse_catalog(name, json.loads(path.read_text(encoding='utf-8')))
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError) as error:
            raise WorkspaceError(f'Invalid cached {name} catalog; run lc plan fetch {name} to replace it.') from error
    filename = BUILTINS.get(name)
    if filename is None:
        raise WorkspaceError(f'Unknown study plan {name!r}. Run lc plan list or lc plan fetch {name}.')
    try:
        catalog = json.loads(files('zed_leetcode').joinpath('plans', filename).read_text(encoding='utf-8'))
        return parse_catalog(name, catalog)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise WorkspaceError(f'Cannot read the bundled {name} catalog; reinstall lc.') from error


def save_catalog(root: Path, plan: Plan) -> None:
    if not valid_slug(plan.name):
        raise WorkspaceError('Invalid study plan name.')
    path = _catalog_file(root, plan.name)
    groups: dict[str, list[list[str]]] = {}
    for problem in plan.problems:
        groups.setdefault(problem.group, []).append([problem.id, problem.slug, problem.title, problem.difficulty])
    path.parent.mkdir(exist_ok=True)
    _write_json(path, {'title': plan.title, 'source': plan.source, 'snapshot': plan.snapshot, 'groups': groups})


@dataclass
class Progress:
    active: str | None = None
    plans: dict[str, dict[str, str]] = field(default_factory=dict)

    def marks(self, name: str) -> dict[str, str]:
        return self.plans.get(name, {})

    def mark(self, name: str, slug: str, *, review: bool) -> None:
        self.plans.setdefault(name, {})[slug] = 'review' if review else 'done'


def _progress_file(root: Path) -> Path:
    path = root / '.leetcode' / 'plans.json'
    if path.parent.is_symlink() or path.is_symlink():
        raise WorkspaceError('Refusing to use study plan progress through a symlink.')
    return path


def read_progress(root: Path) -> Progress:
    path = _progress_file(root)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return Progress()
    except ValueError as error:
        raise WorkspaceError(f'Invalid study plan progress at {path}; no changes made.') from error
    if not isinstance(data, dict) or type(data.get('version')) is not int or data['version'] != 1:
        raise WorkspaceError(f'Unsupported study plan progress at {path}; no changes made.')
    active, plans = data.get('active'), data.get('plans')
    if ((active is not None and not isinstance(active, str)) or not isinstance(plans, dict)
            or any(not isinstance(marks, dict) or any(value not in ('done', 'review') for value in marks.values())
                   for marks in plans.values())):
        raise WorkspaceError(f'Invalid study plan progress at {path}; no changes made.')
    return Progress(active, plans)


def write_progress(root: Path, progress: Progress) -> None:
    _write_json(_progress_file(root), {'version': 1, 'active': progress.active, 'plans': progress.plans})


def _write_json(path: Path, data: dict[str, Any]) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as temp:
            temporary = Path(temp.name)
            json.dump(data, temp, indent=2, ensure_ascii=False)
            temp.write('\n')
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
