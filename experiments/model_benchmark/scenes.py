"""Original, deterministic illustration fixtures and predeclared bilingual relevance labels."""

from dataclasses import dataclass
from itertools import product
from random import Random
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL import Image

VERSION = "coast-v1"
FINGERPRINT = "b668f93a538a55460e3d573474f12845802c8c1abc221fdf508e816684112ed2"
SUBJECTS = (
    ("奔跑的人", "a runner in mid-stride"),
    ("跳芭蕾的人", "a ballerina balancing on one leg"),
    ("灯塔", "a lighthouse"),
    ("帆船", "a sailboat"),
    ("松树", "a pine tree"),
    ("木屋", "a wooden cabin"),
)
LIGHTS = (
    ("青蓝色晴空下", "under a turquoise daytime sky"),
    ("橙红色落日下", "against an orange sunset"),
    ("深蓝色月夜里", "on a deep blue moonlit night"),
)
POSITIONS = (("左侧", "on the left"), ("中央", "in the center"), ("右侧", "on the right"))
STYLES = (("平涂剪影", "flat silhouette"), ("轮廓线描", "outline drawing"))


@dataclass(frozen=True)
class Scene:
    subject: int
    light: int
    position: int
    variant: int

    @property
    def code(self) -> str:
        return f"{self.subject}{self.light}{self.position}{self.variant}"


@dataclass(frozen=True)
class Query:
    key: str
    subject: int
    zh: str
    en: str
    relevant: tuple[str, ...]
    reference: str | None = None


def scenes() -> tuple[Scene, ...]:
    return tuple(Scene(*index) for index in product(range(6), range(3), range(3), range(4)))


def queries() -> tuple[Query, ...]:
    result = []
    for s, (zh, en) in enumerate(SUBJECTS):
        for light, (zh_light, en_light) in enumerate(LIGHTS):
            for pos, (zh_pos, en_pos) in enumerate(POSITIONS):
                ids = tuple(Scene(s, light, pos, v).code for v in range(4))
                result.append(Query(
                    f"scene-{s}{light}{pos}", s, f"{zh_light}，画面{zh_pos}有{zh}",
                    f"{en} {en_pos} {en_light}", ids, ids[0],
                ))
        for style, (zh_style, en_style) in enumerate(STYLES):
            ids = tuple(c.code for c in scenes() if c.subject == s and c.variant // 2 == style)
            result.append(Query(
                f"style-{s}{style}", s, f"{zh}的{zh_style}插画", f"{en} in a {en_style} style", ids,
            ))
    return tuple(result)


# Sky, horizon, distant hills, water, highlight and foreground ink.
_PALETTES = (
    ("#2398c4", "#e1f8e9", "#62a6a1", "#297e92", "#fffde1", "#132f41"),
    ("#bb4464", "#ffd176", "#a96466", "#d17a66", "#fff4bb", "#362339"),
    ("#101632", "#52689c", "#293864", "#1c2b52", "#fff4bf", "#0b1126"),
)


def render(scene: Scene) -> "Image.Image":
    """Keep all subjects inside the central crop. Do not draw any text or labels."""
    from PIL import Image, ImageDraw

    sky, horizon, hills, water, glow, ink = _PALETTES[scene.light]
    alternate = scene.variant % 2
    outline = scene.variant >= 2
    rng = Random(305 + alternate)
    image = Image.new("RGB", (320, 320), water)
    draw = ImageDraw.Draw(image)
    gradient = Image.linear_gradient("L").resize((320, 220))
    image.paste(horizon, (0, 0, 320, 220), gradient)
    image.paste(sky, (0, 0, 320, 220), Image.eval(gradient, lambda v: 255 - v))
    if scene.light == 2:
        for _ in range(64):
            x, y = rng.randrange(320), rng.randrange(140)
            draw.ellipse((x, y, x + 1, y + 1), fill=glow)
    else:
        for x, y in ((23, 58), (180, 96), (257, 31)):
            x += alternate * 27
            draw.rounded_rectangle((x, y, x + 72, y + 8), 4, fill=horizon)
            draw.ellipse((x + 12, y - 8, x + 40, y + 7), fill=horizon)
    x = (241, 79)[alternate]
    y = (53, 167, 53)[scene.light]
    radius = (22, 35, 18)[scene.light]
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=glow)
    ridge = [(x, rng.randrange(151, 205)) for x in range(0, 321, 40)]
    draw.polygon([(0, 220), *ridge, (320, 220)], hills)
    for _ in range(60):
        x, y = rng.randrange(320), rng.randrange(224, 320)
        draw.line((x, y, x + rng.randint(4, 26), y), fill=glow if 228 < y < 246 else hills)
    if scene.subject != 3:
        draw.polygon([(0, 267), (170, 264), (319, 267), (319, 320), (0, 320)], ink)

    center = (82, 160, 238)[scene.position] + (4 if alternate else -4)
    fill = horizon if outline else ink

    def polygon(*points: tuple[int, int], color: str = fill) -> None:
        draw.polygon([(x + center, y) for x, y in points], fill=color, outline=ink, width=3)

    def limb(*points: tuple[int, int], width: int = 11) -> None:
        xy = [(x + center, y) for x, y in points]
        draw.line(xy, fill=ink, width=width, joint="curve")
        if outline:
            draw.line(xy, fill=fill, width=width - 5, joint="curve")

    if scene.subject == 0:
        draw.ellipse((center + 9, 110, center + 37, 138), fill, ink, width=3)
        limb((13, 151), (-19, 142), (-43, 164), width=10)
        limb((-6, 193), (-34, 225), (-65, 208), (-68, 218), width=14)
        limb((-6, 193), (29, 209), (17, 259), (33, 262), width=14)
        polygon((12, 132), (26, 145), (5, 204), (-22, 196))
        limb((15, 147), (38, 171), (61, 144), width=10)
    elif scene.subject == 1:
        draw.ellipse((center - 23, 91, center + 3, 118), fill, ink, width=3)
        draw.ellipse((center - 4, 85, center + 8, 99), fill, ink, width=3)
        limb((-7, 127), (-27, 96), (-7, 59), (6, 56), width=8)
        limb((-4, 127), (27, 103), (11, 65), (4, 60), width=8)
        limb((1, 179), (1, 225), (-2, 266), width=12)
        limb((5, 178), (38, 164), (66, 120), width=11)
        polygon((-19, 115), (4, 114), (9, 156), (41, 178), (-39, 190), (-9, 158))
    elif scene.subject == 2:
        polygon((-35, 268), (-18, 114), (18, 114), (35, 268))
        polygon((-24, 159), (24, 159), (27, 183), (-27, 183), color="#d95242")
        polygon((-24, 115), (-24, 83), (24, 83), (24, 115), color=glow)
        polygon((-35, 83), (0, 56), (35, 83))
        limb((-36, 116), (36, 116), width=7)
        limb((0, 229), (0, 265), width=19)
    elif scene.subject == 3:
        polygon((-71, 241), (70, 241), (49, 263), (-46, 263))
        limb((0, 82), (0, 242), width=6)
        polygon((-6, 91), (-6, 233), (-63, 233))
        polygon((5, 113), (64, 233), (5, 233))
        polygon((0, 81), (32, 88), (0, 95), color="#df5640")
    elif scene.subject == 4:
        limb((0, 196), (0, 268), width=16)
        for height, spread in ((233, 65), (191, 51), (150, 39)):
            polygon((-spread, height), (0, height - 93), (spread, height))
    else:
        polygon((32, 119), (49, 119), (49, 177), (32, 177))
        polygon((-55, 175), (55, 175), (55, 268), (-55, 268))
        polygon((-70, 180), (0, 109), (70, 180))
        for left in (-45, 21):
            polygon((left, 202), (left + 24, 202), (left + 24, 225), (left, 225), color=glow)
        polygon((-11, 219), (11, 219), (11, 268), (-11, 268), color=hills)
    return image
