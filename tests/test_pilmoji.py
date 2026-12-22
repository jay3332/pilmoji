"""Offline tests. Emojis are rendered as solid red squares so that their position can be measured exactly."""

import warnings
from io import BytesIO

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont, features

from pilmoji import NodeType, Pilmoji, getsize, to_nodes
from pilmoji.source import BaseSource, HTTPBasedSource, MicrosoftEmojiSource, Twemoji

SIZE = 40
RED = (255, 0, 0)


class SquareSource(BaseSource):
    def get_emoji(self, emoji, /):
        stream = BytesIO()
        Image.new('RGBA', (72, 72), RED).save(stream, 'PNG')
        return stream

    def get_discord_emoji(self, id, /):
        return self.get_emoji('')


class MissingSource(BaseSource):
    def get_emoji(self, emoji, /):
        return None

    get_discord_emoji = get_emoji


@pytest.fixture
def font():
    try:
        return ImageFont.load_default(SIZE)
    except TypeError:  # Pillow < 10.1 does not bundle a scalable font
        for name in ('Arial.ttf', 'DejaVuSans.ttf'):
            try:
                return ImageFont.truetype(name, SIZE)
            except OSError:
                pass
    pytest.skip('no scalable font available')


def render(text, font, xy=(200, 100), source=SquareSource, **kwargs):
    image = Image.new('RGB', (800, 400), 'white')
    with Pilmoji(image, source=source) as pilmoji:
        pilmoji.text(xy, text, (0, 0, 0), font, **kwargs)
    return image


def emoji_box(image):
    r, g, b = image.split()
    mask = ImageChops.multiply(r.point(lambda v: 255 * (v > 250)), g.point(lambda v: 255 * (v < 5)))
    return mask.getbbox()


def text_box(image):
    # Text is black, so it's the only thing which isn't red at all
    return image.split()[0].point(lambda v: 255 * (v < 100)).getbbox()


@pytest.mark.parametrize('kwargs', [
    {},
    {'anchor': 'mm', 'align': 'center'},
    {'anchor': 'rd', 'align': 'right'},
    {'stroke_width': 3, 'stroke_fill': (0, 0, 255)},
])
def test_plain_text_is_identical_to_pillow(font, kwargs):
    text = 'Hello gypsy\nworld\nThird line'
    expected = Image.new('RGB', (800, 400), 'white')
    ImageDraw.Draw(expected).text((300.5, 150), text, (0, 0, 0), font, **kwargs)
    assert ImageChops.difference(render(text, font, (300.5, 150), **kwargs), expected).getbbox() is None


@pytest.mark.parametrize('line', ['😀', '😀 Word', 'Word 😀', 'aaa 😀', 'gyp 😀'])
def test_emoji_height_is_independent_of_line_contents(font, line):  # 49
    assert emoji_box(render(line, font))[1] == 100 + font.getbbox('A')[1]


def test_emoji_does_not_overlap_next_line(font):  # 49
    image = render('😀\nWord', font)
    assert emoji_box(image)[3] <= text_box(image)[1]


def test_consecutive_emojis_leave_no_gap(font):
    image = render('😀😀😀😀😀W', font)
    assert emoji_box(image)[::2] == (200, 200 + 5 * SIZE)
    assert 0 <= text_box(image)[0] - (200 + 5 * SIZE) <= 4


def test_node_spacing(font):
    assert emoji_box(render('😀😀', font, node_spacing=10))[::2] == (200, 200 + 2 * SIZE + 10)


@pytest.mark.parametrize('anchor, expected', [('la', 200), ('ma', 200 - SIZE), ('ra', 200 - 2 * SIZE)])
def test_horizontal_anchor(font, anchor, expected):  # 23
    assert emoji_box(render('😀😀', font, anchor=anchor))[0] == expected


@pytest.mark.parametrize('align, expected', [('left', 200), ('center', 200 + SIZE), ('right', 200 + 2 * SIZE)])
def test_align(font, align, expected):  # 14
    image = render('😀😀😀\n😀', font, align=align)
    assert emoji_box(image.crop((0, 100 + SIZE + 15, 800, 400)))[0] == expected


@pytest.mark.parametrize('anchor', ['lt', 'lm', 'ls', 'lb', 'ld'])
def test_vertical_anchor_matches_pillow(font, anchor):
    expected = Image.new('RGB', (800, 400), 'white')
    ImageDraw.Draw(expected).text((200, 100), 'Word', (0, 0, 0), font, anchor)
    assert text_box(render('Word😀', font, anchor=anchor)) == text_box(expected)


def test_stroke_applies_to_every_line(font):  # PR 45
    image = render('😀 I\n😀 I', font, stroke_width=4, stroke_fill=(0, 0, 255))
    blue = image.split()[0].point(lambda v: 255 * (v < 5))
    first, second = blue.crop((0, 0, 800, 145)).getbbox(), blue.crop((0, 145, 800, 400)).getbbox()
    assert first[2] - first[0] == second[2] - second[0]


@pytest.mark.skipif(not features.check('raqm'), reason='requires raqm')
def test_right_to_left(font):
    font = font.font_variant(layout_engine=ImageFont.Layout.RAQM)
    image = render('שלום 😀', font)
    assert emoji_box(image)[0] == 200


@pytest.mark.parametrize('orientation', [None, Image.Transpose.ROTATE_180, Image.Transpose.FLIP_LEFT_RIGHT])
def test_transposed_font(font, orientation):  # 25
    transposed = ImageFont.TransposedFont(font, orientation)
    assert emoji_box(render('Hi 😀', transposed))
    assert getsize('Hi 😀', transposed) == pytest.approx(getsize('Hi 😀', font), abs=1)


def test_bitmap_font():
    load = getattr(ImageFont, 'load_default_imagefont', ImageFont.load_default)
    assert emoji_box(render('Hi 😀', load()))
    assert getsize('Hi 😀', load())[0] > getsize('Hi ', load())[0]


def test_missing_emoji_falls_back_to_text(font):  # 10
    image = render('a😀b', font, source=MissingSource)
    expected = Image.new('RGB', (800, 400), 'white')
    ImageDraw.Draw(expected).text((200, 100), 'a😀b', (0, 0, 0), font)
    assert ImageChops.difference(image, expected).getbbox() is None


def test_http_error_is_a_missing_emoji(font, monkeypatch):  # 10, 38
    requests = pytest.importorskip('requests')

    def get(*_, **__):
        response = requests.Response()
        response.status_code = 400
        response.raw = BytesIO(b'Invalid style.')
        return response

    monkeypatch.setattr(requests.Session, 'get', get)
    assert Twemoji().get_emoji('😀') is None
    assert Twemoji().get_discord_emoji(1) is None
    render('😀', font, source=Twemoji)


def test_unavailable_style_warns():  # 38
    with pytest.warns(UserWarning, match='microsoft'):
        MicrosoftEmojiSource()

    class SelfHosted(MicrosoftEmojiSource):
        BASE_EMOJI_CDN_URL = 'https://example.com/'

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        Twemoji()
        SelfHosted()


@pytest.mark.parametrize('text', ['😀', '❤️', '🏙️', '🏙', '👁‍🗨', '👨‍👩‍👧‍👦', '👋🏽', '🇨🇦', '1️⃣'])
def test_recognized_as_single_emoji(text):  # 32
    assert to_nodes(text) == [[(NodeType.emoji, text)]]


@pytest.mark.parametrize('text', ['©', '™', '↔', '❤', '1', '#', '🏙\ufe0e'])
def test_recognized_as_text(text):  # 32
    assert to_nodes(text) == [[(NodeType.text, text)]]


def test_discord_emoji():
    assert to_nodes('<a:hi:596576798351949847>') == [[(NodeType.discord_emoji, '596576798351949847')]]
