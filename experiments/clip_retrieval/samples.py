"""Small bilingual, in-memory retrieval check, independent of user libraries."""

from dataclasses import dataclass
from math import isfinite

from PIL import Image, ImageDraw


@dataclass(frozen=True)
class Sample:
    image: Image.Image
    zh: str
    en: str


def samples() -> list[Sample]:
    result = []
    colors = {"red": "红色", "blue": "蓝色", "green": "绿色", "yellow": "黄色"}
    shapes = {"circle": "圆形", "square": "正方形", "triangle": "三角形"}
    for color, color_zh in colors.items():
        for shape, shape_zh in shapes.items():
            image = Image.new("RGB", (256, 256), "white")
            draw = ImageDraw.Draw(image)
            if shape == "circle":
                draw.ellipse((40, 40, 216, 216), fill=color)
            elif shape == "square":
                draw.rectangle((40, 40, 216, 216), fill=color)
            else:
                draw.polygon([(128, 32), (32, 216), (224, 216)], fill=color)
            result.append(Sample(
                image, f"白色背景上的{color_zh}{shape_zh}", f"a {color} {shape} on a white background"
            ))
    return result


def summarize(scores: list[list[float]]) -> dict[str, int | list[int]]:
    """Each row i describes image i. Use the worst tied rank, never row order."""
    if not scores or any(len(row) != len(scores) for row in scores):
        raise ValueError("查询和目标图片数不匹配。")
    ranks = []
    for i, row in enumerate(scores):
        if not all(isfinite(value) for value in row):
            raise ValueError("相似度出现非有限数值。")
        ranks.append(sum(value >= row[i] for value in row))
    return {
        "top1": ranks.count(1),
        "top3": sum(rank <= 3 for rank in ranks),
        "ranks": ranks,
    }
