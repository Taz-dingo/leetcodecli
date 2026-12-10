"""Command line interface."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

from . import auth, runner, workspace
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
    help_command = sub.add_parser('help', help='show general or command-specific help')
    help_command.add_argument('topic', metavar='COMMAND', nargs='?', help='command to describe')
    help_command.set_defaults(topics=sub.choices)
    return p


def report_images(statement: Statement) -> None:
    if statement.images:
        print(f'Saved {len(statement.images)} statement image(s).')
    if statement.unavailable_images:
        print(f'{statement.unavailable_images} image(s) unavailable; see the original problem link in problem.md.', file=sys.stderr)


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
        if args.command == 'search':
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
