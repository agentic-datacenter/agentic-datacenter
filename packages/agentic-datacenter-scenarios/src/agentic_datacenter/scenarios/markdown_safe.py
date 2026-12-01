"""Escape text from outside this project before it goes into generated Markdown.

A proposal's rationale, a gate's reason, an agent's or a gate's name on a card,
a finding's summary: each was written by a gate, an agent or a participant, and
goes into pages published on the site. Written raw, a pipe broke a table row, and
HTML, a link or a heading was rendered (audit). Everything such a text says is
kept; only what Markdown would read as markup is escaped.
"""

from __future__ import annotations

import re

#: Characters a backslash escapes, read by CommonMark and by Python-Markdown alike.
_MARKS = re.compile(r"([\\`*\[\]|])")
#: An underscore that could open or close emphasis: not one inside a word, as in
#: ``null_gate``, which neither renderer reads as emphasis.
_UNDERSCORE = re.compile(r"(?<!\w)_|_(?!\w)")
_LEADING = re.compile(r"^(\s*)(#)")
_SPACE = re.compile(r"[\r\n\t\v\f]+")


def _html(text: str) -> str:
    return text.replace("<", "&lt;").replace(">", "&gt;")


def md_escape(text: object) -> str:
    """Return *text* as one line of Markdown that renders as the text itself.

    Line breaks become spaces, so the text stays in its table cell or sentence;
    ``<`` and ``>`` become entities, so no HTML is rendered; and the characters
    that make emphasis, code, links, tables or headings are escaped. A name or a
    sentence without such characters is returned unchanged.
    """
    one_line = _html(_SPACE.sub(" ", str(text)))
    escaped = _UNDERSCORE.sub(r"\\_", _MARKS.sub(r"\\\1", one_line))
    return _LEADING.sub(lambda m: m.group(1) + "\\" + m.group(2), escaped, count=1)


def md_cell(text: object) -> str:
    """Return a name the project made, such as a point's tag, safe for a table cell.

    Only what would end the cell or render HTML is changed: a tag keeps its
    brackets, as in ``cooling.chw_plant[CHW].chws_sp_c``.
    """
    return _html(_SPACE.sub(" ", str(text))).replace("`", "'").replace("|", "\\|")


def md_code(text: object) -> str:
    """Return *text* for an inline code span, on one line, that no renderer can leave.

    A backtick would close the span and a pipe would end a table cell in a renderer
    that splits cells before it reads code; ``<`` and ``>`` would then be HTML. So
    each is replaced by a character that looks like it: ``'``, ``¦``, ``‹``, ``›``.
    A name this project or an honest card gives has none of them.
    """
    one_line = _SPACE.sub(" ", str(text))
    return one_line.translate(_CODE)


_CODE = str.maketrans({"`": "'", "|": "\u00a6", "<": "\u2039", ">": "\u203a"})
