from __future__ import annotations

import re
import unicodedata

from enum import Enum

import emoji

from PIL import ImageFont

from typing import Any, Dict, Final, List, NamedTuple, Optional, TYPE_CHECKING, Tuple

if TYPE_CHECKING:
    from .core import FontT

# This is actually way faster than it seems
# Create a dictionary mapping English emoji descriptions to their unicode representations
# Only include emojis that have an English description and are fully qualified
language_pack: Dict[str, str] = {
    data['en']: emj
    for emj, data in emoji.EMOJI_DATA.items()
    if 'en' in data and data['status'] <= emoji.STATUS['fully_qualified']
}


def _is_emoji(emj: str, status: int, /) -> bool:
    if status <= emoji.STATUS['fully_qualified']:
        return True

    # Emojis without their variation selector (U+FE0F) are ambiguous. Symbols that commonly appear in
    # regular text and are usually supported by fonts, such as © or ↔, are left as text. Everything else
    # (sequences and pictographs such as 🏙) can only sensibly be displayed as an emoji.
    return len(emj) > 1 or ord(emj) >= 0x1F000


_UNICODE_EMOJI_REGEX = '|'.join(map(re.escape, sorted(
    (emj for emj, data in emoji.EMOJI_DATA.items() if _is_emoji(emj, data['status'])),
    key=len,
    reverse=True,
)))
_DISCORD_EMOJI_REGEX = '<a?:[a-zA-Z0-9_]{1,32}:[0-9]{17,22}>'

EMOJI_REGEX: Final[re.Pattern[str]] = re.compile(
    # U+FE0E explicitly requests text presentation
    f'((?:{_UNICODE_EMOJI_REGEX})(?!\ufe0e)|{_DISCORD_EMOJI_REGEX})'
)

__all__ = (
    'EMOJI_REGEX',
    'Node',
    'NodeType',
    'to_nodes',
    'getsize'
)


class NodeType(Enum):
    """|enum|

    Represents the type of a :class:`~.Node`.

    Attributes
    ----------
    text
        This node is a raw text node.
    emoji
        This node is a unicode emoji.
    discord_emoji
        This node is a Discord emoji.
    """

    text          = 0
    emoji         = 1
    discord_emoji = 2


class Node(NamedTuple):
    """Represents a parsed node inside of a string.

    Attributes
    ----------
    type: :class:`~.NodeType`
        The type of this node.
    content: str
        The contents of this node.
    """

    type: NodeType
    content: str

    def __repr__(self) -> str:
        return f'<Node type={self.type.name!r} content={self.content!r}>'


def _parse_line(line: str, /) -> List[Node]:
    nodes = []

    for i, chunk in enumerate(EMOJI_REGEX.split(line)):
        if not chunk:
            continue

        if not i % 2:
            nodes.append(Node(NodeType.text, chunk))
            continue

        if len(chunk) > 18:  # This is guaranteed to be a Discord emoji
            node = Node(NodeType.discord_emoji, chunk.split(':')[-1][:-1])
        else:
            node = Node(NodeType.emoji, chunk)

        nodes.append(node)

    return nodes


def to_nodes(text: str, /) -> List[List[Node]]:
    """Parses a string of text into :class:`~.Node`s.

    This method will return a nested list, each element of the list
    being a list of :class:`~.Node`s and representing a line in the string.

    The string ``'Hello\nworld'`` would return something similar to
    ``[[Node('Hello')], [Node('world')]]``.

    Parameters
    ----------
    text: str
        The text to parse into nodes.

    Returns
    -------
    List[List[:class:`~.Node`]]
    """
    return [_parse_line(line) for line in text.splitlines()]


def get_font_size(font: FontT, /) -> float:
    """Returns the size of any type of font, including those which don't have a `size` attribute."""
    if isinstance(font, ImageFont.TransposedFont):
        return get_font_size(font.font)

    if hasattr(font, 'size'):
        return font.size

    # Bitmap fonts. These don't have `getbbox` prior to Pillow 9.2
    return font.getbbox('A')[3] if hasattr(font, 'getbbox') else font.getsize('A')[1]


def is_rtl(line: List[Any], font: FontT, direction: Optional[str]) -> bool:
    """Returns whether the items in the given line should be laid out from right to left.

    Only the Raqm layout engine reorders text, the basic one always draws from left to right.
    """
    if direction is not None:
        return direction == 'rtl'

    if getattr(font, 'layout_engine', None) != ImageFont.Layout.RAQM:
        return False

    for char in ''.join(item for item in line if isinstance(item, str)):
        bidirectional = unicodedata.bidirectional(char)
        if bidirectional in ('L', 'R', 'AL'):
            return bidirectional != 'L'

    return False


def getsize(
    text: str,
    font: FontT = None,
    *,
    spacing: int = 4,
    emoji_scale_factor: float = 1
) -> Tuple[int, int]:
    """Return the width and height of the text when rendered.
    This method supports multiline text.

    Parameters
    ----------
    text: str
        The text to use.
    font
        The font of the text.
    spacing: int
        The spacing between lines, in pixels.
        Defaults to `4`.
    emoji_scale_factor: float
        The rescaling factor for emojis.
        Defaults to `1`.
    """
    if font is None:
        font = ImageFont.load_default()

    font_size = get_font_size(font)
    x, y = 0, 0
    nodes = to_nodes(text)

    for line in nodes:
        this_x = 0
        for node in line:
            content = node.content

            if node.type is not NodeType.text:
                width = round(emoji_scale_factor * font_size)
            elif hasattr(font, 'getlength'):
                width = int(font.getlength(content))
            else:  # Bitmap and transposed fonts prior to Pillow 9.2
                width, _ = font.getsize(content)

            this_x += width

        y += spacing + font_size

        if this_x > x:
            x = this_x

    return x, y - spacing
