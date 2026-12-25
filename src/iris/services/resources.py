"""Local drawing resource directory. Reading entries never contacts the sites."""

import re
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address
from urllib.parse import urlsplit

from iris.services.provenance import source_web_url


@dataclass(frozen=True, slots=True)
class Resource:
    name: str
    url: str
    category: str
    purpose: str
    language: str = "未知"
    cost: str = "未知"

    @property
    def domain(self) -> str:
        url = safe_url(self.url)
        return (urlsplit(url).hostname or "") if url else ""


def safe_url(value: str) -> str | None:
    """Apply the asset link policy and reject malformed addresses before saving."""
    url = source_web_url(value)
    if not url or re.search(r'%(?![0-9a-fA-F]{2})|[\s"{}|^`]', url):
        return None
    parts = urlsplit(url)
    host = parts.hostname
    if not host or parts.netloc.endswith(":"):
        return None
    # urlsplit separates an authority but does not check DNS labels or IPv4.
    try:
        if parts.netloc.startswith("["):
            IPv6Address(host)
            if not re.fullmatch(r"\[[^]]+\](?::[0-9]+)?", parts.netloc):
                return None
        else:
            ascii_host = host.encode("idna").decode("ascii").removesuffix(".")
            if len(ascii_host) > 253 or any(
                not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?", label)
                for label in ascii_host.split(".")
            ):
                return None
            if re.fullmatch(r"[0-9.]+", ascii_host):
                IPv4Address(ascii_host)
    except ValueError:
        return None
    return url


def catalog() -> tuple[Resource, ...]:
    """Built-in entries in display order, grouped by category."""
    return _CATALOG


_CSP = "https://assets.clip-studio.com/zh-tw/search?order=dl&type="
_CATALOG = (
    Resource("PoseMy.Art", "https://posemy.art/", "人体动态",
             "摆放 3D 人体，调整动作和观察角度", "英语", "免费及付费"),
    Resource("POSEMANIACS", "https://www.posemaniacs.com/zh-Hans", "人体动态",
             "旋转人体模型，观察肌肉与姿势", "简体中文"),
    Resource("Quickposes", "https://quickposes.com/en/gestures/timed", "人体动态",
             "用人物照片进行限时动态速写", "英语", "免费"),
    Resource("PoseMaker", "https://posemaker.org/hand-pose", "手部与表情",
             "逐指调整手部姿势，观察手掌透视", "英语", "免费"),
    Resource("Bodies in Motion", "https://bodiesinmotion.photo/expressions", "手部与表情",
             "从不同机位观察面部表情的变化", "英语"),
    Resource("Wapopo", "https://wapopo.com/tools/hand-pose-reference", "手部与表情",
             "练习握笔、握拳等手部姿势，切换左右手", "英语", "免费"),
    Resource("中国色", "https://zhongguose.com/", "配色",
             "查阅中国传统色名与对应色值", "简体中文"),
    Resource("Adobe 色轮", "https://color.adobe.com/cn/create/color-wheel", "配色",
             "选定基准色，试配互补色与邻近色", "简体中文"),
    Resource("NIPPON COLORS", "https://nipponcolors.com/", "配色",
             "查找日本传统色的 RGB 与 CMYK 值", "日语"),
    Resource("Asaro 切面头像", "https://jonathanpatterson.com/playground/asaro-head-lighting-reference.html",
             "光影构图", "调整光源，研究面部转折与明暗分界", "英语"),
    Resource("FilmGrab", "https://film-grab.com/", "光影构图",
             "按影片浏览画面，研究取景和光影", "英语"),
    Resource("ShotDeck", "https://shotdeck.com/", "光影构图",
             "检索电影镜头，比较布光和构图", "英语", "付费"),
    Resource("pixivision", "https://www.pixivision.net/zh/", "插画灵感",
             "按主题浏览角色与场景插画特辑", "简体中文"),
    Resource("ArtStation", "https://www.artstation.com/", "插画灵感",
             "浏览概念设计和艺术家作品集", "英语"),
    Resource("Old Book Illustrations", "https://www.oldbookillustrations.com/", "插画灵感",
             "按画师、书名和主题检索古籍插画", "英语"),
    Resource("Pexels 街景", "https://www.pexels.com/zh-cn/search/%E8%A1%97%E6%99%AF/", "摄影场景",
             "观察城市街道透视与行人比例", "简体中文", "免费"),
    Resource("Unsplash 风景", "https://unsplash.com/s/photos/landscape", "摄影场景",
             "用自然风景照片研究远近层次", "英语", "免费及付费"),
    Resource("Pixabay", "https://pixabay.com/zh/photos/", "摄影场景",
             "按主题查找场景和物件照片", "简体中文", "免费"),
    Resource("Poly Haven", "https://polyhaven.com/zh/textures", "材质",
             "参考高清贴图中的自然纹理和细节", "简体中文", "免费"),
    Resource("ambientCG", "https://ambientcg.com/", "材质",
             "比较不同表面的纹理、凹凸与反光", "英语", "免费"),
    Resource("Textures.com", "https://www.textures.com/", "材质",
             "查找建筑表面和环境材质参考", "英语"),
    Resource("CLIP STUDIO TIPS", "https://tips.clip-studio.com/zh-tw", "绘画教程",
             "学习绘画技法和 CSP 工具用法", "繁体中文"),
    Resource("MediBang Paint", "https://medibangpaint.com/zh_CN/use/", "绘画教程",
             "学习插画上色、线稿和漫画制作", "简体中文"),
    Resource("Proko", "https://www.proko.com/browse/all", "绘画教程",
             "练习素描基础和人体结构", "英语", "免费及付费"),
    Resource("CSP 笔刷", _CSP + "brush", "CSP 素材",
             "挑选勾线、上色和纹理笔刷", "繁体中文", "免费及付费"),
    Resource("CSP 姿势", _CSP + "pose", "CSP 素材",
             "查找可套用的 3D 人体姿势", "繁体中文", "免费及付费"),
    Resource("CSP 3D 模型", _CSP + "other_3dmodel,3dhead,3dhand", "CSP 素材",
             "查找 3D 物件、头部和手部模型", "繁体中文", "免费及付费"),
    Resource("CSP 色板", _CSP + "color_set", "CSP 素材",
             "浏览可在 CSP 中使用的成套色板", "繁体中文", "免费及付费"),
)
