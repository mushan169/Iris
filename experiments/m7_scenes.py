"""Original five-ink seaside prints for the M7 desktop acceptance run."""

from math import cos, pi, sin
from pathlib import Path

from PIL import Image, ImageDraw

from iris.domain.assets import ImageRegion

BLUE = "#2363B5"
ORANGE = "#F26A32"
SLEEVE = ImageRegion(416, 368, 672, 592)

# Flat fills give stable swatches at zero tolerance, even on small selections.
INK, SHADE, PAPER = "#14254B", "#852239", "#FFE9B8"


def _shape(draw: ImageDraw.ImageDraw, color: str, *nodes: tuple[int, ...]) -> None:
    """A point adds a straight edge. Two points add a quadratic curve."""
    points = []
    for node in nodes:
        if len(node) == 2:
            points.append(node)
            continue
        x, y = points[-1]
        a, b, end_x, end_y = node
        for i in range(1, 33):
            t = i / 32
            u = 1 - t
            points.append((round(u*u*x + 2*u*t*a + t*t*end_x), round(u*u*y + 2*u*t*b + t*t*end_y)))
    draw.polygon(points, fill=color)


def _blossom(draw: ImageDraw.ImageDraw, x: int, y: int, radius: int, color: str) -> None:
    for i in range(5):
        angle = (2*i + .25) * pi / 5
        dx, dy = radius * cos(angle), radius * sin(angle)
        draw.polygon([
            (x, y), (x + .65*dx - .42*dy, y + .65*dy + .42*dx),
            (x + dx - .2*dy, y + dy + .2*dx), (x + .85*dx, y + .85*dy),
            (x + dx + .2*dy, y + dy - .2*dx), (x + .65*dx + .42*dy, y + .65*dy - .42*dx),
        ], fill=color)
    draw.ellipse((x-3, y-3, x+3, y+3), fill=SHADE)


def _coast(draw: ImageDraw.ImageDraw, sun: str) -> None:
    draw.ellipse((43, 94, 281, 332), fill=sun)
    for x, y, w in ((-35, 165, 180), (199, 229, 138), (745, 80, 180), (45, 323, 105)):
        draw.rounded_rectangle((x, y, x+w, y+9), 4, fill=BLUE)
        draw.rounded_rectangle((x+16, y+9, x+w+49, y+15), 3, fill=PAPER)
        draw.rounded_rectangle((x+48, y+22, x+w+5, y+25), 2, fill=PAPER)
    for x, y, w in ((293, 64, 24), (370, 148, 40), (430, 105, 16)):
        _shape(draw, PAPER, (x-w, y), (x-w//3, y, x, y+w//3),
               (x+w//3, y-w//5, x+w, y-w//5), (x+w//3, y, x, y+w//2))
    _shape(draw, INK, (0, 321), (43, 301), (155, 377), (303, 330), (555, 385),
           (735, 297), (827, 335), (960, 269), (960, 397), (0, 397))
    _shape(draw, PAPER, (155, 377), (303, 330), (340, 338), (304, 336), (285, 352),
           (289, 341), (253, 356), (267, 346))
    for row in range(18):
        y = 404 + row * 14
        for col in range(6):
            x = (col * 168 + row * 73) % 1010 - 100
            length = 32 + (row + col * 11) * 13 % 97
            color = sun if 60 < x < 220 else INK if row % 3 else PAPER
            _shape(draw, color, (x, y), (x+length, y), (x+length//2, y+2+row//5))


def _figure(draw: ImageDraw.ImageDraw) -> None:
    # Hair streaming towards the sea, a lacquer pin and a crescent of warm light.
    _shape(draw, INK, (526, 119), (600, 6, 702, 77), (774, 123, 726, 215),
           (770, 303, 968, 191), (895, 309, 805, 287), (885, 330, 970, 302),
           (904, 387, 762, 362), (564, 306), (473, 247, 526, 119))
    draw.ellipse((677, 42, 788, 161), fill=INK)
    _shape(draw, BLUE, (549, 107), (631, 28, 706, 114), (625, 43, 549, 107))
    _shape(draw, INK, (703, 159), (808, 235, 929, 130), (830, 247, 703, 181))
    _shape(draw, ORANGE, (619, 100), (835, 55), (811, 68))
    _blossom(draw, 718, 94, 24, PAPER)
    _blossom(draw, 754, 116, 18, ORANGE)
    # Left-facing profile, closed eye, earring, neck and layered collar.
    _shape(draw, PAPER, (560, 122), (533, 140, 542, 175), (527, 206), (541, 210),
           (545, 228), (560, 251, 586, 245), (588, 275), (663, 253),
           (626, 220), (641, 188), (656, 149, 622, 178), (586, 172, 560, 122))
    _shape(draw, SHADE, (586, 245), (614, 236, 630, 211), (587, 264))
    _shape(draw, INK, (540, 178), (553, 185, 575, 176), (557, 191, 540, 178))
    _shape(draw, INK, (546, 166), (565, 155, 579, 165), (557, 162, 546, 166))
    _shape(draw, SHADE, (541, 219), (558, 217), (546, 224))
    draw.line((632, 191, 632, 219), fill=ORANGE, width=2)
    draw.ellipse((627, 214, 637, 226), fill=ORANGE)
    _shape(draw, INK, (563, 121), (606, 178, 565, 261), (595, 191, 563, 121))
    _shape(draw, SHADE, (569, 274), (643, 234), (819, 331), (934, 497, 953, 640), (436, 640))
    _shape(draw, PAPER, (575, 269), (646, 229), (688, 251), (629, 255, 553, 337))
    _shape(draw, ORANGE, (632, 275), (717, 226, 822, 350), (870, 404, 912, 555),
           (836, 457, 801, 451), (888, 533, 845, 640), (486, 640))
    # Hand and raised cuff. The complete SLEEVE rectangle lies inside the fabric.
    _shape(draw, PAPER, (393, 325), (359, 320), (323, 291, 285, 292), (324, 278),
           (349, 280), (330, 261), (347, 260, 372, 286), (402, 293))
    for x, y, r in ((441, 194, 10), (409, 234, 7), (311, 274, 11)):
        _blossom(draw, x, y, r, ORANGE)
    _shape(draw, INK, (383, 271), (410, 261), (422, 362), (372, 374))
    _shape(draw, PAPER, (403, 267), (416, 264), (424, 409), (387, 452))
    _shape(draw, ORANGE, (419, 254), (463, 332, 543, 336), (717, 226, 767, 441),
           (811, 586, 753, 640), (266, 640), (378, 511, 419, 254))
    _shape(draw, SHADE, (419, 254), (482, 399, 364, 557), (412, 459, 419, 254))
    _shape(draw, SHADE, (305, 640), (503, 551, 529, 349), (543, 491, 444, 593),
           (573, 549, 663, 361), (606, 551, 518, 608), (708, 549, 733, 414),
           (733, 607, 649, 640))
    _shape(draw, PAPER, (464, 349), (508, 383, 502, 437), (493, 400, 464, 349))
    _shape(draw, PAPER, (548, 341), (665, 276, 696, 315), (673, 304, 548, 341))
    _shape(draw, SHADE, (759, 350), (844, 476, 832, 610), (804, 443, 759, 350))
    _shape(draw, INK, (392, 640), (561, 572, 623, 397), (584, 552, 432, 640))
    _shape(draw, INK, (574, 506), (638, 497, 707, 418), (664, 494, 574, 512))
    for x, y, r in ((473, 576, 32), (544, 523, 44), (624, 495, 24), (607, 428, 33),
                    (665, 466, 15), (693, 408, 25), (579, 392, 10), (638, 377, 12)):
        _blossom(draw, x, y, r, PAPER)


def _boat(draw: ImageDraw.ImageDraw, sail: str) -> None:
    _shape(draw, INK, (267, 479), (787, 479), (703, 541), (333, 541))
    draw.line((532, 61, 532, 489), fill=INK, width=9)
    _shape(draw, sail, (518, 79), (385, 202, 276, 460), (518, 460))
    _shape(draw, PAPER, (550, 116), (749, 451), (550, 451), (620, 286, 550, 116))
    _shape(draw, SHADE, (518, 251), (494, 386, 310, 452), (518, 452))
    _shape(draw, sail, (537, 63), (692, 91), (537, 110))
    for i in range(5):
        y = 555 + 15*i
        _shape(draw, INK, (358+17*i, y), (686-17*i, y), (489, y+9))


def make_scenes(folder: Path) -> tuple[Path, ...]:
    """Write six PNGs into a fresh input directory, preserving any existing files."""
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, subject, sun in (
        ("海风与红袖", "portrait", PAPER),
        ("花枝绣袖", "detail", ORANGE),
        ("橙帆入港", "boat", ORANGE),
        ("月下白帆", "boat", PAPER),
        ("海上明月", "coast", PAPER),
        ("海上日出", "coast", ORANGE),
    ):
        path = folder / f"{name}.png"
        with Image.new("RGB", (960, 640), BLUE) as image, path.open("xb") as stream:
            draw = ImageDraw.Draw(image)
            _coast(draw, sun)
            if subject == "boat":
                _boat(draw, sun)
            elif subject in ("portrait", "detail"):
                _figure(draw)
            if subject == "portrait":
                exif = Image.Exif()
                exif[274] = 6
                with image.transpose(Image.Transpose.ROTATE_90) as raw:
                    raw.save(stream, format="PNG", exif=exif)
            elif subject == "detail":
                with image.crop((211, 230, 811, 630)) as detail:
                    detail.save(stream, format="PNG")
            else:
                image.save(stream, format="PNG")
        paths.append(path)
    return tuple(paths)
