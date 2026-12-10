"""Render the useful parts of a problem's HTML as local Markdown."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from html import escape
from html.parser import HTMLParser

Image = tuple[str, bytes]
MAX_IMAGES = 8


@dataclass(frozen=True)
class Statement:
    markdown: str
    images: dict[str, bytes]
    unavailable_images: int


def inline_text(value: str) -> str:
    return re.sub(r'([\\`*_\[\]~!#|])', r'\\\1', escape(' '.join(value.split()), quote=False))


class _Markdown(HTMLParser):
    def __init__(self, image: Callable[[str], Image | None]) -> None:
        super().__init__()
        self.image = image
        self.parts: list[str] = []
        self.assets: dict[str, bytes] = {}
        self.seen: dict[str, Image | None] = {}
        self.unavailable = 0
        self.pre: list[str] | None = None
        self.hidden: str | None = None
        self.lists: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.hidden:
            return
        if tag in ('script', 'style'):
            self.hidden = tag
        elif self.pre is not None:
            if tag == 'br':
                self.pre.append('\n')
        elif tag == 'pre':
            self.pre = []
        elif tag in ('ul', 'ol'):
            if not self.lists:
                self.parts.append('\n\n')
            self.lists.append(tag)
        elif tag == 'li':
            marker = '1. ' if self.lists and self.lists[-1] == 'ol' else '- '
            self.parts.append('\n' + '    ' * max(0, len(self.lists) - 1) + marker)
        elif tag in ('p', 'div'):
            self.parts.append('\n\n')
        elif tag == 'br':
            self.parts.append('  \n')
        elif re.fullmatch(r'h[1-6]', tag):
            self.parts.append('\n\n' + '#' * int(tag[1]) + ' ')
        elif tag == 'img':
            self._add_image(dict(attrs))

    def _add_image(self, attrs: dict[str, str | None]) -> None:
        src = (attrs.get('src') or '').strip()
        alt = inline_text(attrs.get('alt') or 'Problem illustration')
        if src and src not in self.seen and len(self.seen) < MAX_IMAGES:
            self.seen[src] = self.image(src)
        asset = self.seen.get(src)
        if asset is None:
            self.unavailable += 1
            self.parts.append(f'\n\n*Image unavailable: {alt}*\n\n')
        else:
            name, data = asset
            self.assets[name] = data
            self.parts.append(f'\n\n![{alt}](assets/{name})\n\n')

    def handle_endtag(self, tag: str) -> None:
        if self.hidden:
            if tag == self.hidden:
                self.hidden = None
        elif self.pre is not None:
            if tag == 'pre':
                code = ''.join(self.pre).strip('\n')
                fence = '`' * max(3, 1 + max((len(run) for run in re.findall(r'`+', code)), default=0))
                self.parts.append(f'\n\n{fence}\n{code}\n{fence}\n\n')
                self.pre = None
        elif tag in ('ul', 'ol') and self.lists:
            self.lists.pop()
            if not self.lists:
                self.parts.append('\n\n')
        elif tag in ('p', 'div') or re.fullmatch(r'h[1-6]', tag):
            self.parts.append('\n\n')

    def handle_data(self, data: str) -> None:
        if self.hidden or not data:
            return
        if self.pre is not None:
            self.pre.append(data)
            return
        if data[0].isspace() and self.parts and not self.parts[-1].endswith((' ', '\n')):
            self.parts.append(' ')
        if data.strip():
            self.parts.append(inline_text(data))
            if data[-1].isspace():
                self.parts.append(' ')


def render(content: str, source: str, image: Callable[[str], Image | None]) -> Statement:
    parser = _Markdown(image)
    parser.feed(content)
    parser.close()
    if parser.pre is not None:
        parser.handle_endtag('pre')
    markdown = ''.join(parser.parts).strip()
    return Statement(f'{markdown}\n\n[View on LeetCode]({source})', parser.assets, parser.unavailable)
