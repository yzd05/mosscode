"""Render settled transcript above the live inline UI into terminal scrollback."""

from functools import lru_cache
from io import StringIO
from time import perf_counter

from markdown_it import MarkdownIt
from pygments.lexers import get_lexer_by_name
from pygments.token import Comment, Generic, Keyword, Number, String
from pygments.util import ClassNotFound
from rich.console import Console
from rich.control import Control
from rich.markdown import CodeBlock, Heading, HorizontalRule, ListItem, Markdown, TableElement
from rich.padding import Padding
from rich.rule import Rule
from rich.segment import Segment
from rich.text import Text
from rich.theme import Theme
from textual.geometry import Offset

from .appearance import (
    BRAND_COLOR,
    ERROR_COLOR,
    MUTED_COLOR,
    OPERATION_COLOR,
    PARAMETER_COLOR,
    RULE_COLOR,
    TOOL_SUCCESS_COLOR,
)

CODE_COLORS = (
    (Comment, MUTED_COLOR),
    (Keyword, BRAND_COLOR),
    (String, TOOL_SUCCESS_COLOR),
    (Number, OPERATION_COLOR),
    (Generic.Inserted, TOOL_SUCCESS_COLOR),
    (Generic.Deleted, ERROR_COLOR),
)


_TOKEN_COLOR_CACHE: dict[object, str | None] = {}


@lru_cache(maxsize=64)
def _cached_lexer(name: str):
    try:
        return get_lexer_by_name(name, stripnl=False, ensurenl=False)
    except ClassNotFound:
        return None


def _token_color(kind) -> str | None:
    color = _TOKEN_COLOR_CACHE.get(kind)
    if color is not None or kind in _TOKEN_COLOR_CACHE:
        return color
    found = next((c for token, c in CODE_COLORS if kind in token), None)
    _TOKEN_COLOR_CACHE[kind] = found
    return found


def highlighted_code(code: str, language: str) -> Text:
    """A fenced block that names its language, colored by token; any other code stays plain."""
    name = language.split()[0] if language.strip() else ""
    if not name:
        return Text(code)
    lexer = _cached_lexer(name)
    if lexer is None:
        return Text(code)
    text = Text()
    append = text.append
    color_cache = _TOKEN_COLOR_CACHE
    for kind, value in lexer.get_tokens(code):
        color = color_cache.get(kind)
        if color is None and kind not in color_cache:
            color = _token_color(kind)
        append(value, style=color)
    return text if text.plain == code else Text(code)


class TranscriptCode(CodeBlock):
    def __rich_console__(self, console, options):
        language = "" if self.lexer_name == "text" else self.lexer_name
        yield Padding(highlighted_code(str(self.text).rstrip(), language), (0, 2))


class LeftHeading(Heading):
    LEVEL_ALIGN = {}


class TranscriptRule(HorizontalRule):
    new_line = True

    def __rich_console__(self, console, options):
        yield Rule(style=RULE_COLOR, characters="─")


class TranscriptTable(TableElement):
    def __rich_console__(self, console, options):
        for table in super().__rich_console__(console, options):
            table.show_edge = False
            yield table


class TranscriptListItem(ListItem):
    def render_number(self, console, options, number, last_number):
        number_width = len(str(last_number)) + 3
        lines = console.render_lines(
            self.elements, options.update(width=options.max_width - number_width), style=self.style
        )
        style = console.get_style("markdown.item.number", default="none")
        numeral = Segment(f"{number}.".rjust(number_width - 1) + " ", style)
        padding = Segment(" " * number_width, style)
        for index, line in enumerate(lines):
            yield padding if index else numeral
            yield from line
            yield Segment.line()


_PARSER = MarkdownIt().enable("strikethrough").enable("table")
_OWN_GAP = frozenset({"bullet_list_open", "ordered_list_open", "blockquote_open", "table_open"})


class TranscriptMarkdown(Markdown):
    elements = {
        **Markdown.elements,
        "fence": TranscriptCode,
        "code_block": TranscriptCode,
        "heading_open": LeftHeading,
        "hr": TranscriptRule,
        "table_open": TranscriptTable,
        "list_item_open": TranscriptListItem,
    }

    def __init__(
        self,
        markup: str,
        code_theme: str = "monokai",
        justify=None,
        style="none",
        hyperlinks: bool = True,
        inline_code_lexer: str | None = None,
        inline_code_theme: str | None = None,
        *,
        parsed=None,
    ) -> None:
        self.markup = markup
        self.parsed = _PARSER.parse(markup) if parsed is None else parsed
        self.code_theme = code_theme
        self.justify = justify
        self.style = style
        self.hyperlinks = hyperlinks
        self.inline_code_lexer = inline_code_lexer
        self.inline_code_theme = inline_code_theme or code_theme

    def __rich_console__(self, console, options):
        with console.use_theme(MARKDOWN_THEME):
            yield from super().__rich_console__(console, options)


MARKDOWN_STYLES = {
    name: "none"
    for name in (
        "markdown.code_block",
        "markdown.block_quote",
        "markdown.list",
        "markdown.item.number",
        "markdown.hr",
        "markdown.table.border",
        "markdown.table.header",
        "markdown.link",
        "markdown.link_url",
        "markdown.h1.border",
        "markdown.h5",
        "markdown.h6",
        "markdown.h7",
    )
}
MARKDOWN_STYLES.update({f"markdown.h{level}": "bold" for level in range(1, 5)})
MARKDOWN_STYLES["markdown.h1"] = "bold underline"
MARKDOWN_STYLES["markdown.code"] = f"bold {PARAMETER_COLOR}"
MARKDOWN_THEME = Theme(MARKDOWN_STYLES)


def _block_starts(source: str) -> list[tuple[int, bool]]:
    """The line each top-level block begins on, and whether its rendering begins with its own blank row."""
    starts: dict[int, bool] = {}
    for token in _PARSER.parse(source):
        if token.level == 0 and token.map:
            starts.setdefault(token.map[0], token.type in _OWN_GAP)
    return sorted(starts.items())


def _first_own_gap(tokens) -> bool:
    earliest_line: int | None = None
    earliest_gap = False
    for token in tokens:
        if token.level == 0 and token.map:
            line = token.map[0]
            if earliest_line is None or line < earliest_line:
                earliest_line = line
                earliest_gap = token.type in _OWN_GAP
    return earliest_gap


class StreamingMarkdown:
    """A reply drawn as TranscriptMarkdown draws it, row for row, while its text is still arriving.

    Rendering the whole reply again for every piece of text slows down as the reply grows. Blocks that the text
    has moved past cannot change any more, so their rows are kept for each width and only the last block, the
    one still being written, is rendered again.
    """

    def __init__(self, source: str = "") -> None:
        self.source = ""
        self.complete = False
        self.tail_seconds = 0.0
        self._settled_lines = 0
        self._tail_offset = 0
        self._settled: list[tuple[bool, str]] = []
        self._tail_own_gap = False
        self._rows: dict[int, list[list[list[Segment]]]] = {}
        self._last: tuple[int, str, list[list[Segment]], bool] | None = None
        self.feed(source)

    def feed(self, text: str) -> None:
        if not text:
            return
        self.source += text
        if "\n" not in text and "\r" not in text:
            return
        tail_text = self.source[self._tail_offset :]
        lines = tail_text.splitlines(keepends=True)
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines.pop()
        if len(lines) < 2:
            return
        starts = _block_starts("".join(lines))
        if len(starts) > 1:
            for (begin, own_gap), (end, _) in zip(starts, starts[1:]):
                chunk = "".join(lines[begin:end])
                self._settled.append((own_gap, chunk))
                self._tail_offset += len(chunk)
            self._settled_lines += starts[-1][0]

    def finish(self, source: str) -> None:
        """The full text: drawn in one piece, since a link reference defined at the end can change a line above it."""
        self.source = source
        self.complete = True
        self._last = None

    @property
    def tail(self) -> str:
        return self.source[self._tail_offset :]

    def _render(self, console, options, source: str) -> tuple[bool, list[list[Segment]]]:
        if self._last is not None and self._last[:2] == (options.max_width, source):
            return self._last[3], self._last[2]
        parsed = _PARSER.parse(source)
        own_gap = _first_own_gap(parsed)
        started = perf_counter()
        rows = console.render_lines(TranscriptMarkdown(source, parsed=parsed), options, pad=False)
        self.tail_seconds = perf_counter() - started
        self._tail_own_gap = own_gap
        self._last = (options.max_width, source, rows, own_gap)
        return own_gap, rows

    def __rich_console__(self, console, options):
        options = options.update(height=None)
        with console.use_theme(MARKDOWN_THEME):
            if self.complete:
                _, rendered = self._render(console, options, self.source)
                blocks = [(False, rendered)]
            else:
                rows = self._rows.setdefault(options.max_width, [])
                for _, source in self._settled[len(rows) :]:
                    rows.append(console.render_lines(TranscriptMarkdown(source), options, pad=False))
                blocks = [(own_gap, block) for (own_gap, _), block in zip(self._settled, rows)]
                tail_text = self.tail
                if tail_text.strip():
                    blocks.append(self._render(console, options, tail_text))
        new_line = Segment.line()
        for index, (own_gap, block) in enumerate(blocks):
            if index and not own_gap:
                yield new_line
            for row in block:
                yield from row
                yield new_line


def capped_lines(text: str, limit: int, label: str = "内容") -> str:
    """Cap multi-line detail blocks (thinking, verbose tool output) before painting or committing."""
    lines = text.splitlines()
    if len(lines) <= limit:
        return text
    return "\n".join(lines[:limit]) + f"\n…（另有 {len(lines) - limit} 行{label}未显示）"


def message_row(marker, body):
    from rich.table import Table

    row = Table.grid(expand=True)
    row.add_column(width=2)
    row.add_column(ratio=1, overflow="fold")
    row.add_row(Text(marker, style="bold"), body)
    return row


def render_transcript(renderables, width: int) -> str:
    stream = StringIO()
    console = Console(
        file=stream,
        width=max(8, width),
        _environ={},
        force_terminal=True,
        color_system="truecolor",
        no_color=False,
        legacy_windows=False,
        highlight=False,
        theme=MARKDOWN_THEME,
    )
    for renderable in renderables:
        console.print(Padding(renderable, (0, 2)))
        console.print()
    return stream.getvalue().replace("\n", "\r\n")


def commit_transcript(app, renderables) -> None:
    """Move the inline origin forward; subsequent relative paints stay below it.

    Textual 8 has no public output-above-inline API. This small adapter owns the
    cursor bookkeeping already used by its inline compositor.
    """
    output = render_transcript(renderables, app.size.width)
    cursor = app._previous_cursor_position
    _write_above(app, Control.move(-cursor.x, -cursor.y).segment.text + "\r\x1b[J" + output)


def redraw_transcript(app, renderables) -> None:
    """Repaint the whole session at the current width after the terminal changed width.

    Terminals re-wrap existing rows on a width change, so the row count behind
    the relative cursor moves no longer holds and old rows keep the old wrapping.
    Clear screen and scrollback, as Pi does, then print the history again.
    """
    output = render_transcript(renderables, app.size.width) if renderables else ""
    _write_above(app, "\x1b[H\x1b[2J\x1b[3J" + output)


def _write_above(app, sequence: str) -> None:
    for start in range(0, len(sequence), 8192):
        app._driver.write(sequence[start : start + 8192])
    app._driver.flush()
    app._previous_cursor_position = Offset(0, 0)
    app._previous_inline_height = None
    app.screen.refresh(layout=True)
