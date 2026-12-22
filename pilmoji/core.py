from __future__ import annotations

import math

from PIL import Image, ImageDraw, ImageFont

from typing import Dict, List, Optional, SupportsInt, TYPE_CHECKING, Tuple, Type, TypeVar, Union

from .helpers import Node, NodeType, get_font_size, getsize, is_rtl, to_nodes
from .source import BaseSource, HTTPBasedSource, Twemoji, _has_requests

if TYPE_CHECKING:
    from io import BytesIO

    FontT = Union[ImageFont.ImageFont, ImageFont.FreeTypeFont, ImageFont.TransposedFont]
    ColorT = Union[int, Tuple[int, int, int], Tuple[int, int, int, int], str]


P = TypeVar('P', bound='Pilmoji')

__all__ = (
    'Pilmoji',
)


class Pilmoji:
    """The main emoji rendering interface.

    .. note::
        This should be used in a context manager.

    Parameters
    ----------
    image: :class:`PIL.Image.Image`
        The Pillow image to render on.
    source: Union[:class:`~.BaseSource`, Type[:class:`~.BaseSource`]]
        The emoji image source to use.
        This defaults to :class:`~.TwitterEmojiSource`.
    cache: bool
        Whether or not to cache emojis given from source.
        Enabling this is recommended and by default.
    draw: :class:`PIL.ImageDraw.ImageDraw`
        The drawing instance to use. If left unfilled,
        a new drawing instance will be created.
    render_discord_emoji: bool
        Whether or not to render Discord emoji. Defaults to `True`
    emoji_scale_factor: float
        The default rescaling factor for emojis. Defaults to `1`
    emoji_position_offset: Tuple[int, int]
        A 2-tuple representing the x and y offset for emojis when rendering,
        respectively. Defaults to `(0, 0)`
    """

    def __init__(
        self,
        image: Image.Image,
        *,
        source: Union[BaseSource, Type[BaseSource]] = Twemoji,
        cache: bool = True,
        draw: Optional[ImageDraw.ImageDraw] = None,
        render_discord_emoji: bool = True,
        emoji_scale_factor: float = 1.0,
        emoji_position_offset: Tuple[int, int] = (0, 0)
    ) -> None:
        self.image: Image.Image = image
        self.draw: ImageDraw.ImageDraw = draw

        if isinstance(source, type):
            if not issubclass(source, BaseSource):
                raise TypeError(f'source must inherit from BaseSource, not {source}.')

            source = source()

        elif not isinstance(source, BaseSource):
            raise TypeError(f'source must inherit from BaseSource, not {source.__class__}.')

        self.source: BaseSource = source

        self._cache: bool = cache
        self._closed: bool = False
        self._new_draw: bool = False

        self._render_discord_emoji: bool = render_discord_emoji
        self._default_emoji_scale_factor: float = emoji_scale_factor
        self._default_emoji_position_offset: Tuple[int, int] = emoji_position_offset

        self._emoji_cache: Dict[str, BytesIO] = {}
        self._discord_emoji_cache: Dict[int, BytesIO] = {}

        self._create_draw()

    def open(self) -> None:
        """Re-opens this renderer if it has been closed.
        This should rarely be called.

        Raises
        ------
        ValueError
            The renderer is already open.
        """
        if not self._closed:
            raise ValueError('Renderer is already open.')

        if _has_requests and isinstance(self.source, HTTPBasedSource):
            from requests import Session
            self.source._requests_session = Session()

        self._create_draw()
        self._closed = False

    def close(self) -> None:
        """Safely closes this renderer.

        .. note::
            If you are using a context manager, this should not be called.

        Raises
        ------
        ValueError
            The renderer has already been closed.
        """
        if self._closed:
            raise ValueError('Renderer has already been closed.')

        if self._new_draw:
            del self.draw
            self.draw = None

        if _has_requests and isinstance(self.source, HTTPBasedSource):
            self.source._requests_session.close()

        if self._cache:
            for stream in self._emoji_cache.values():
                stream.close()

            for stream in self._discord_emoji_cache.values():
                stream.close()

            self._emoji_cache = {}
            self._discord_emoji_cache = {}

        self._closed = True

    def _create_draw(self) -> None:
        if self.draw is None:
            self._new_draw = True
            self.draw = ImageDraw.Draw(self.image)

    def _get_emoji(self, emoji: str, /) -> Optional[BytesIO]:
        if self._cache and emoji in self._emoji_cache:
            entry = self._emoji_cache[emoji]
            entry.seek(0)
            return entry

        if stream := self.source.get_emoji(emoji):
            if self._cache:
                self._emoji_cache[emoji] = stream

            stream.seek(0)
            return stream

    def _get_discord_emoji(self, id: SupportsInt, /) -> Optional[BytesIO]:
        id = int(id)

        if self._cache and id in self._discord_emoji_cache:
            entry = self._discord_emoji_cache[id]
            entry.seek(0)
            return entry

        if stream := self.source.get_discord_emoji(id):
            if self._cache:
                self._discord_emoji_cache[id] = stream

            stream.seek(0)
            return stream

    def _get_emoji_image(self, node: Node, width: int) -> Optional[Image.Image]:
        """Returns the resized image for an emoji node, or `None` if the node should be drawn as text."""
        stream = None
        if node.type is NodeType.emoji:
            stream = self._get_emoji(node.content)
        elif node.type is NodeType.discord_emoji and self._render_discord_emoji:
            stream = self._get_discord_emoji(node.content)

        if not stream:
            return None

        asset = Image.open(stream).convert('RGBA')
        size = width, math.ceil(asset.height / asset.width * width)
        return asset.resize(size, Image.Resampling.LANCZOS)

    # this function was removed from pillow somewhere around 11.2
    # this is the same functin that pillow used
    # https://github.com/python-pillow/Pillow/blob/main/LICENSE
    def _multiline_spacing(
        self,
        font: ImageFont.ImageFont | ImageFont.FreeTypeFont | ImageFont.TransposedFont,
        spacing: float,
        stroke_width: float,
    ) -> float:
        return (
            self.draw.textbbox((0, 0), "A", font, stroke_width=stroke_width)[3]
            + stroke_width
            + spacing
        )

    def getsize(
        self,
        text: str,
        font: FontT = None,
        *,
        spacing: int = 4,
        emoji_scale_factor: float = None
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
        emoji_scalee_factor: float
            The rescaling factor for emojis.
            Defaults to the factor given in the class constructor, or `1`.
        """
        if emoji_scale_factor is None:
            emoji_scale_factor = self._default_emoji_scale_factor

        return getsize(text, font, spacing=spacing, emoji_scale_factor=emoji_scale_factor)

    def text(
        self,
        xy: Tuple[int, int],
        text: str,
        fill: ColorT = None,
        font: FontT = None,
        anchor: str = None,
        spacing: int = 4,
        node_spacing: int = 0,
        align: str = "left",
        direction: str = None,
        features: str = None,
        language: str = None,
        stroke_width: int = 0,
        stroke_fill: ColorT = None,
        embedded_color: bool = False,
        *args,
        emoji_scale_factor: float = None,
        emoji_position_offset: Tuple[int, int] = None,
        **kwargs
    ) -> None:
        """Draws the string at the given position, with emoji rendering support.
        This method supports multiline text.

        .. note::
            Some parameters have not been implemented yet.

        .. note::
            The signature of this function is a superset of the signature of Pillow's `ImageDraw.text`.

        .. note::
            Not all parameters are listed here.

        .. note::
            Vertical text (the `ttb` direction, or fonts rotated by 90 or 270 degrees)
            is not supported if the text contains emojis.

        Parameters
        ----------
        xy: Tuple[int, int]
            The position to render the text at.
        text: str
            The text to render.
        fill
            The fill color of the text.
        font
            The font to render the text with.
        spacing: int
            How many pixels there should be between lines. Defaults to `4`
        node_spacing: int
            How many pixels there should be between nodes (text/unicode_emojis/custom_emojis). Defaults to `0`
        emoji_scale_factor: float
            The rescaling factor for emojis. This can be used for fine adjustments.
            Defaults to the factor given in the class constructor, or `1`.
        emoji_position_offset: Tuple[int, int]
            The emoji position offset for emojis. This can be used for fine adjustments.
            Defaults to the offset given in the class constructor, or `(0, 0)`.
        """

        if emoji_scale_factor is None:
            emoji_scale_factor = self._default_emoji_scale_factor

        if emoji_position_offset is None:
            emoji_position_offset = self._default_emoji_position_offset

        if font is None:
            font = ImageFont.load_default()

        if align not in ('left', 'center', 'right'):
            raise ValueError('align must be "left", "center" or "right"')

        # Resolve every line into runs of plain text and emoji images. Emojis which could not
        # be retrieved are merged into the surrounding text, so that they are drawn by the font.
        emoji_width = round(emoji_scale_factor * get_font_size(font))
        lines: List[List[Union[str, Image.Image]]] = []

        for nodes in to_nodes(text):
            line = []
            for node in nodes:
                item = self._get_emoji_image(node, emoji_width) or node.content
                if isinstance(item, str) and line and isinstance(line[-1], str):
                    line[-1] += item
                else:
                    line.append(item)
            lines.append(line)

        def draw_text(position: Tuple[float, float], content: str, anchor: Optional[str], direction: Optional[str]):
            self.draw.text(
                position, content, fill, font, anchor, spacing, align, direction, features,
                language, stroke_width, stroke_fill, embedded_color, *args, **kwargs
            )

        # Without any emojis there is nothing to lay out, so leave everything to Pillow
        if all(isinstance(item, str) for line in lines for item in line):
            draw_text(xy, '\n'.join(''.join(line) for line in lines), anchor, direction)
            return

        if direction == 'ttb':
            raise ValueError('ttb direction is unsupported for text containing emojis')

        if anchor is None:
            anchor = 'la'
        elif len(anchor) != 2:
            raise ValueError('anchor must be a 2 character string')
        elif anchor[0] not in 'lmr' or anchor[1] not in 'atmsbd':
            raise ValueError('bad anchor specified')
        elif anchor[1] in 'tb' and len(lines) > 1:
            raise ValueError('anchor not supported for multiline text')

        orientation = getattr(font, 'orientation', None)
        if orientation in (Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_270):
            raise ValueError('fonts rotated by 90 or 270 degrees are unsupported for text containing emojis')

        x, y = xy
        horizontal, vertical = anchor

        if len(lines) > 1:
            line_spacing = self._multiline_spacing(font, spacing, stroke_width)
            if vertical == 'm':
                y -= (len(lines) - 1) * line_spacing / 2
            elif vertical == 'd':
                y -= (len(lines) - 1) * line_spacing
        else:
            line_spacing = 0

        # Emojis are aligned with the top of capital letters. This is a property of the font rather than
        # of the text in the line, so emojis remain at the same height regardless of what surrounds them.
        cap_offset = 0
        if isinstance(font, ImageFont.FreeTypeFont):
            if vertical in 'tb':
                # These are relative to the drawn text as opposed to the font,
                # so convert them to a baseline that is shared by the entire line
                content = ''.join(item for item in lines[0] if isinstance(item, str))
                if not content.strip():
                    content = 'A'
                y += font.getbbox(content, anchor='l' + vertical)[1] - font.getbbox(content, anchor='ls')[1]
                vertical = 's'

            cap_offset = font.getbbox('A', anchor='l' + vertical)[1]

        widths = [
            node_spacing * (len(line) - 1) + sum(
                self.draw.textlength(
                    item, font, direction=direction, features=features, language=language, embedded_color=embedded_color
                ) if isinstance(item, str) else item.width
                for item in line
            )
            if line else 0
            for line in lines
        ]
        max_width = max(widths)
        ox, oy = emoji_position_offset

        for line, width in zip(lines, widths):
            line_x = x
            if horizontal == 'm':
                line_x -= max_width / 2
            elif horizontal == 'r':
                line_x -= max_width

            if align == 'center':
                line_x += (max_width - width) / 2
            elif align == 'right':
                line_x += max_width - width

            line_direction = direction
            if is_rtl(line, font, direction):
                line_direction = 'rtl'
                line = line[::-1]

            if orientation in (Image.Transpose.ROTATE_180, Image.Transpose.FLIP_LEFT_RIGHT):
                line = line[::-1]

            emojis = []
            for item in line:
                if isinstance(item, str):
                    draw_text((line_x, y), item, 'l' + vertical, line_direction)
                    line_x += node_spacing + self.draw.textlength(
                        item, font, direction=direction, features=features, language=language, embedded_color=embedded_color
                    )
                else:
                    emojis.append((item, line_x))
                    line_x += node_spacing + item.width

            # Emojis go on top of the text, otherwise they could be covered by its stroke
            for asset, emoji_x in emojis:
                if orientation is not None:
                    asset = asset.transpose(orientation)
                self.image.paste(asset, (round(emoji_x + ox), round(y + cap_offset + oy)), asset)

            y += line_spacing

    def __enter__(self: P) -> P:
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def __repr__(self) -> str:
        return f'<Pilmoji source={self.source} cache={self._cache}>'
