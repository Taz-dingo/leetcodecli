"""Bundled study plan catalogs and local progress, independent of the website."""
from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path

from .workspace import WorkspaceError

BUILTINS = {'hot100': 'hot100.json'}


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


def load(name: str) -> Plan:
    filename = BUILTINS.get(name)
    if filename is None:
        raise WorkspaceError(f'Unknown study plan {name!r}. Run lc plan list.')
    try:
        catalog = json.loads(files('zed_leetcode').joinpath('plans', filename).read_text(encoding='utf-8'))
        problems = tuple(Problem(id_, slug, title, difficulty, group)
                         for group, rows in catalog['groups'].items() for id_, slug, title, difficulty in rows)
        return Plan(name, catalog['title'], catalog['source'], catalog['snapshot'], problems)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise WorkspaceError(f'Cannot read the bundled {name} catalog; reinstall lc.') from error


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
    path = _progress_file(root)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as temp:
            temporary = Path(temp.name)
            json.dump({'version': 1, 'active': progress.active, 'plans': progress.plans}, temp, indent=2)
            temp.write('\n')
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
