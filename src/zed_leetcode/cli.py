"""Command line interface."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from itertools import groupby
from pathlib import Path
from typing import NoReturn

from . import auth, runner, study_plan, workspace
from .client import LeetCodeClient
from .statement import Statement

SITES = {'global': 'https://leetcode.com', 'cn': 'https://leetcode.cn'}


class CommandParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        invalid_command = 'argument COMMAND: invalid choice: '
        if message.startswith(invalid_command):
            choice = message.removeprefix(invalid_command).rpartition(' (choose from ')[0]
            message = f'unknown command {choice}'
        hint = 'lc help' if self.prog == 'lc' else f'{self.prog} --help'
        self.exit(2, f'{self.prog}: error: {message}\nRun `{hint}` for help.\n')


def parser() -> argparse.ArgumentParser:
    p = CommandParser(prog='lc', description='A small local LeetCode workspace CLI',
                      epilog='Run "lc help COMMAND" for command-specific help.')
    p.add_argument('--workspace', type=Path, help='explicit workspace path (default: managed user workspace)')
    sub = p.add_subparsers(dest='command', required=True, metavar='COMMAND')
    init = sub.add_parser('init', help='initialize the managed or explicitly selected workspace')
    init.add_argument('--site', choices=SITES, default='cn', help='site (default: cn)')
    search = sub.add_parser('search', help='search online (first 50 results)')
    search.add_argument('keyword', nargs='?', default='')
    search.add_argument('--difficulty', choices=('easy', 'medium', 'hard'))
    fetch = sub.add_parser('fetch', help='fetch or import a problem')
    fetch.add_argument('identifier', nargs='?')
    fetch.add_argument('--import-file', type=Path, help='import a manually prepared JSON file')
    fetch.add_argument('--force', action='store_true', help='overwrite existing problem files')
    for name, summary in (
        ('use', 'select the active problem'),
        ('test', 'run local tests for a problem'),
        ('submit', 'submit a solution to LeetCode China'),
        ('open', 'open the problem and solution in Zed'),
        ('refresh', 'replace only the problem statement and cache its images'),
        ('retry', 'start a fresh attempt without replacing earlier solutions'),
        ('attempts', 'list saved attempts for a problem'),
    ):
        command = sub.add_parser(name, help=summary, description=summary)
        required = name == 'use'
        command.add_argument('identifier', nargs=None if required else '?',
                             help='problem ID or slug' if required else 'problem ID or slug (default: active problem)')
        if name == 'test':
            command.add_argument('--timeout', type=float, default=3.0, help='seconds per case (default: 3)')
    sub.add_parser('login', help='sign in using an isolated browser and macOS Keychain')
    sub.add_parser('logout', help='remove the stored China-site login')
    sub.add_parser('list', help='list local problems')
    sub.add_parser('status', help='show active problem')
    study = sub.add_parser('plan', help='follow a study plan and track local progress')
    plan_commands = study.add_subparsers(dest='plan_command', required=True, metavar='COMMAND')
    plan_commands.add_parser('list', help='list bundled and downloaded study plans')
    fetch_plan = plan_commands.add_parser('fetch', help='download or refresh a public China-site study plan')
    fetch_plan.add_argument('reference', metavar='URL-OR-SLUG', help='leetcode.cn/studyplan link or slug')
    start_plan = plan_commands.add_parser('start', help='select a plan without resetting its progress')
    start_plan.add_argument('name', help='plan name')
    show_plan = plan_commands.add_parser('show', help='show all problems grouped by topic')
    show_plan.add_argument('name', nargs='?', help='plan name (default: active plan)')
    plan_commands.add_parser('status', help='show plan progress, the next problem, and review items')
    next_problem = plan_commands.add_parser('next', help='select the next problem, fetching it only if missing')
    next_problem.add_argument('--review', action='store_true', help='select the first problem marked for review instead')
    done = plan_commands.add_parser('done', help='record that you worked through a problem')
    done.add_argument('identifier', nargs='?', help='plan problem ID or slug (default: active problem)')
    done.add_argument('--review', action='store_true', help='keep the problem on the review list')
    help_command = sub.add_parser('help', help='show general or command-specific help')
    help_command.add_argument('topic', metavar='COMMAND', nargs='?', help='command to describe')
    help_command.set_defaults(topics=sub.choices)
    return p


def report_images(statement: Statement) -> None:
    if statement.images:
        print(f'Saved {len(statement.images)} statement image(s).')
    if statement.unavailable_images:
        print(f'{statement.unavailable_images} image(s) unavailable; see the original problem link in problem.md.', file=sys.stderr)


def select_plan_problem(root: Path, client: LeetCodeClient, problem: study_plan.Problem) -> None:
    local = [meta for _, meta in workspace.problems(root) if meta.get('slug') == problem.slug]
    if local:
        if len(local) != 1 or str(local[0].get('id')) != problem.id:
            raise workspace.WorkspaceError(f'Local problem {problem.slug!r} is ambiguous or has the wrong ID; nothing was replaced.')
        workspace.activate(root, problem.slug)
    else:
        if client.site != SITES['cn']:
            raise workspace.WorkspaceError('Study plan auto-fetch supports only leetcode.cn. Import the problem or use a China-site workspace.')
        try:
            data, statement = client.fetch(problem.slug)
            if data.get('slug') != problem.slug or str(data.get('id')) != problem.id:
                raise workspace.WorkspaceError('Downloaded problem does not match the study plan entry.')
            workspace.create(root, data, statement=statement)
        except workspace.WorkspaceError as error:
            raise workspace.WorkspaceError(
                f'{error} Original problem: {SITES["cn"]}/problems/{problem.slug}/'
            ) from error
        report_images(statement)
        if not data['cases']:
            print('No reliable examples extracted; add cases to test_cases.json.')
    print(f'Active: {problem.label} [{problem.group}]')
    print('Run lc open to edit the solution.')


def run_plan(args: argparse.Namespace, root: Path, client: LeetCodeClient) -> None:
    command = args.plan_command
    if command == 'fetch':
        plan = client.fetch_study_plan(args.reference)
        study_plan.save_catalog(root, plan)
        print(f'Saved plan {plan.name} — {plan.title} ({len(plan.problems)} problems). Progress unchanged.')
        print(f'Run lc plan start {plan.name} or lc plan show {plan.name}.')
        return
    state = study_plan.read_progress(root)
    name = getattr(args, 'name', None) or state.active
    if name is None:
        raise workspace.WorkspaceError('No active study plan. Run lc plan start hot100 or lc plan list.')
    plan = study_plan.load(name, root)
    marks = state.marks(plan.name)
    if command == 'start':
        if state.active != plan.name:
            state.active = plan.name
            study_plan.write_progress(root, state)
        print(f'Active plan: {plan.name} — {plan.title} ({len(plan.problems)} problems)')
    elif command == 'show':
        print(f'{plan.title} — {plan.source} (snapshot {plan.snapshot})')
        for group, problems in groupby(plan.problems, key=lambda problem: problem.group):
            print(f'\n{group}')
            for problem in problems:
                print(f'  [{marks.get(problem.slug, "todo")}] {problem.label}')
    elif command == 'status':
        done_count = sum(marks.get(problem.slug) == 'done' for problem in plan.problems)
        review = [problem for problem in plan.problems if marks.get(problem.slug) == 'review']
        print(f'{plan.title}: {done_count + len(review)}/{len(plan.problems)} practiced; {done_count} done; {len(review)} to review.')
        upcoming = plan.next_problem(marks)
        if upcoming:
            print(f'Next: {upcoming.label} [{upcoming.group}]')
        for problem in review:
            print(f'Review: {problem.label} [{problem.group}]')
    elif command == 'next':
        problem = plan.next_problem(marks, review=args.review)
        if problem is None:
            print('No problems marked for review.' if args.review else 'All problems in this plan have been practiced.')
            return
        select_plan_problem(root, client, problem)
        if args.review:
            print('Run lc retry for a fresh attempt without replacing earlier solutions.')
    elif command == 'done':
        if args.identifier is None:
            _, metadata = workspace.resolve(root, None)
            problem = plan.resolve(metadata['slug'])
            if str(metadata.get('id')) != problem.id:
                raise workspace.WorkspaceError('The active local problem ID does not match the study plan.')
        else:
            problem = plan.resolve(args.identifier)
        state.mark(plan.name, problem.slug, review=args.review)
        study_plan.write_progress(root, state)
        print(f'Marked {"for review" if args.review else "done"}: {problem.label}')


def open_in_zed(path: Path, solution: Path | None = None) -> None:
    files = [path / 'problem.md', solution or path / 'solution.py']
    for file in files:
        if not file.is_file():
            raise workspace.WorkspaceError(f'Problem file missing: {file}')
    # For file-only requests, Zed's wait mode prefers the active local project
    # over another open project that already contains the files.
    try:
        process = subprocess.Popen(
            ['zed', '--existing', '--wait', *(str(file) for file in files)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except FileNotFoundError:
        raise workspace.WorkspaceError('Zed CLI not found. Install the zed command or open the files manually.') from None
    try:
        # Catch immediate CLI errors without waiting for the tabs to close.
        status = process.wait(timeout=0.3)
    except subprocess.TimeoutExpired:
        return
    if status:
        raise workspace.WorkspaceError('Zed could not open the problem files. Check that your zed CLI supports --existing and --wait.')


def main() -> int:
    p = parser()
    args = p.parse_args()
    if args.command == 'help':
        topic = p if args.topic is None else args.topics.get(args.topic)
        if topic is None:
            p.error(f'unknown command {args.topic!r}')
        topic.print_help()
        return 0
    try:
        if args.command == 'plan' and args.plan_command == 'list':
            if args.workspace is not None:
                directory = workspace.get_root(args.workspace)
            else:
                managed = workspace.default_root()
                directory = managed if (managed / '.leetcode/config.toml').is_file() else None
            for name in study_plan.available_names(directory):
                plan = study_plan.load(name, directory)
                print(f'{name}  {plan.title}  ({len(plan.problems)} problems; snapshot {plan.snapshot})')
            return 0
        if args.command == 'login':
            auth.login()
            return 0
        if args.command == 'logout':
            auth.logout()
            print('Removed stored login. Environment variables, if set, still take precedence.')
            return 0
        if args.command == 'init':
            root = (args.workspace or workspace.default_root()).expanduser().resolve()
            if (root / '.leetcode/config.toml').exists():
                print(f'Workspace already initialized: {root}')
                return 0
            root.mkdir(parents=True, exist_ok=True)
            workspace.init(root, SITES[args.site])
            print(f'Initialized workspace: {root}')
            return 0
        root = workspace.get_root(args.workspace)
        config = workspace.read_config(root)
        site = config.get('site')
        if not isinstance(site, str) or site not in SITES.values():
            raise workspace.WorkspaceError('Invalid site in workspace config.')
        client = LeetCodeClient(site)
        if args.command == 'plan':
            run_plan(args, root, client)
        elif args.command == 'search':
            items = client.search(args.keyword, args.difficulty)
            for item in items:
                print(f"{item['questionFrontendId']}  {item.get('translatedTitle') or item['title']}  {item['difficulty']}  {item['titleSlug']}{' [premium]' if item.get('paidOnly') else ''}")
            print(f'{len(items)} result(s); showing at most 50.')
        elif args.command == 'fetch':
            if bool(args.identifier) == bool(args.import_file):
                raise workspace.WorkspaceError('Provide either a problem identifier or --import-file, not both.')
            if args.import_file:
                data = json.loads(args.import_file.read_text(encoding='utf-8'))
                if not isinstance(data, dict):
                    raise workspace.WorkspaceError('Import JSON must be an object.')
                print(f'Created {workspace.create(root, data, args.force)}')
            else:
                data, statement = client.fetch(args.identifier)
                print(f'Created {workspace.create(root, data, args.force, statement=statement)}')
                report_images(statement)
                if not data['cases']:
                    print('No reliable examples extracted; add cases to test_cases.json.')
                else:
                    print(f"Extracted {len(data['cases'])} example(s); review test_cases.json before running.")
        elif args.command == 'list':
            items = workspace.problems(root)
            for _, m in items:
                marker = '*' if m.get('slug') == config.get('active') else ' '
                print(f"{marker} {m['id']}  {m['title']}  {m['difficulty']}  {m['slug']}")
            if not items:
                print('No local problems.')
        elif args.command == 'status':
            print(f'Workspace: {root}')
            if config.get('active'):
                path, metadata = workspace.resolve(root, None)
                print(f"Active: {metadata['id']} {metadata['title']} ({path})")
                attempt = workspace.attempt_history(path)[-1]
                print(f'Attempt: #{attempt.number} ({attempt.solution})')
            else:
                print('Active: none')
        else:
            path, metadata = workspace.resolve(root, getattr(args, 'identifier', None))
            if args.command == 'open':
                open_in_zed(path, workspace.active_attempt(path).solution)
            elif args.command == 'retry':
                attempt = workspace.retry(path, metadata)
                if config.get('active') != metadata['slug']:
                    workspace.activate(root, metadata['slug'])
                print(f'Created attempt #{attempt.number}: {attempt.solution}')
                print('Earlier solutions are unchanged. Run lc open to edit this attempt.')
            elif args.command == 'attempts':
                history = workspace.attempt_history(path)
                for attempt in history:
                    marker = '*' if attempt == history[-1] else ' '
                    print(f'{marker} #{attempt.number}  {attempt.solution}')
            elif args.command == 'refresh':
                statement = client.fetch_statement(metadata['slug'], str(metadata['id']))
                workspace.write_statement(path, metadata, statement)
                print(f'Updated {path / "problem.md"}; solution and test cases unchanged.')
                report_images(statement)
            elif args.command == 'use':
                workspace.activate(root, metadata['slug'])
                print(f"Active: {metadata['id']} {metadata['title']}")
            elif args.command == 'test':
                solution = workspace.active_attempt(path).solution
                return 0 if runner.run(path, metadata, args.timeout, solution=solution) else 1
            elif args.command == 'submit':
                attempt = workspace.active_attempt(path)
                print(f"Submitting {metadata['title']} (attempt #{attempt.number})...", flush=True)
                result = client.submit(metadata['slug'], attempt.solution.read_text(encoding='utf-8'), metadata.get('question_id'))
                print(f"Status: {result['status']}")
                if result['runtime']:
                    print(f"Runtime: {result['runtime']}")
                if result['memory']:
                    print(f"Memory: {result['memory']}")
                return 0 if result['status'] == 'Accepted' else 1
        return 0
    except KeyboardInterrupt:
        print('\nCancelled.', file=sys.stderr)
        return 130
    except (workspace.WorkspaceError, OSError, ValueError, KeyError) as e:
        print(f'Error: {e}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
