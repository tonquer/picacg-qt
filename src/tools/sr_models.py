# -*- coding: utf-8 -*-
"""超分模型注册表、元数据目录、模型路径管理与运行时校验工具。"""

from dataclasses import dataclass
import os
import sys
from typing import Dict, List, Optional, Tuple

from config import config
from config.setting import Setting
from tools.log import Log


KNOWN_MODEL_SUBDIRS = (
    "waifu2x",
    "realcugan",
    "realesrgan",
    "realsr",
    "apisr",
    "ani4k",
    "ClearReality",
    "janai",
    "NMKD",
    "nomos",
    "other",
)

SPEED_RANK_MAP = {
    "S (极快)": 1,
    "A (很快)": 2,
    "B (较快)": 3,
    "C (中等)": 4,
    "D (较慢)": 5,
}

DENOISE_RANK_MAP = {
    "Lv.0 无": 0,
    "Lv.1 极轻": 1,
    "Lv.1 保守": 1,
    "Lv.2 轻度": 2,
    "Lv.3 中度": 3,
    "Lv.4 强力": 4,
    "Lv.5 极强": 5,
}

SERIES_GROUPS = (
    "JaNai Auto",
    "IllustrationJaNai",
    "MangaJaNai",
    "AnimeJaNai",
    "Waifu2x",
    "Real-CUGAN",
    "Real-ESRGAN",
    "RealSR",
    "APISR",
    "Ani4K",
    "ClearReality",
    "Nomos",
    "OpenModelDB / 其他",
)

SCENE_FILTERS = (
    ("recommended", "推荐精选"),
    ("manga", "黑白漫画"),
    ("illustration", "彩漫与插画"),
    ("anime", "动漫与番剧"),
    ("photo", "写实与照片"),
    ("fast", "极速轻量"),
    ("auto", "自动路由"),
)


@dataclass(frozen=True)
class SrModelMeta:
    enum_name: str
    short_name: str
    display_name: str
    series: str
    series_group: str
    engine: str
    scale: int
    denoise: str
    speed: str
    release_date: str
    tags: Tuple[str, ...]
    description: str
    model_dir: str
    file_name: str
    short_tag: str = "动漫"
    recommended: bool = False
    is_auto_router: bool = False
    is_builtin: bool = True

    @property
    def supports_cpu(self) -> bool:
        return self.engine.lower() != "realesrgan"

    @property
    def speed_rank(self) -> int:
        return SPEED_RANK_MAP.get(self.speed, 9)

    @property
    def denoise_rank(self) -> int:
        return DENOISE_RANK_MAP.get(self.denoise, 9)

    @property
    def scenes(self) -> Tuple[str, ...]:
        tag_text = " ".join(self.tags)
        result = []
        if self.recommended:
            result.append("recommended")
        if self.is_auto_router or "自动路由" in tag_text:
            result.append("auto")
        if any(k in tag_text for k in ("黑白漫画", "网点漫画", "漫画")):
            result.append("manga")
        if any(k in tag_text for k in ("插画", "彩漫", "封面", "壁纸")):
            result.append("illustration")
        if any(k in tag_text for k in ("二次元", "动漫", "动画视频", "老番")):
            result.append("anime")
        if any(k in tag_text for k in ("写实", "照片", "人像", "风景")):
            result.append("photo")
        if self.speed_rank <= 2 or any(k in tag_text for k in ("轻量极速", "轻量快速", "轻量实时", "极致速度")):
            result.append("fast")
        return tuple(result)


def _derive_short_tag(short_name: str, series_group: str, scale: int, tags: Tuple[str, ...], is_auto_router: bool) -> str:
    if is_auto_router:
        return "自动"
    upper = short_name.upper()
    tag_text = " ".join(tags)
    if scale == 1 or "纯降噪" in tag_text:
        return "降噪"
    if series_group == "IllustrationJaNai":
        return "插画"
    if series_group == "MangaJaNai" or "MANGA109" in upper:
        return "漫画"
    if series_group == "APISR" or "ANIMEJANAI_SD_" in upper:
        return "老番"
    if any(k in tag_text for k in ("写实", "照片")):
        return "照片"
    return "动漫"


def _m(
    short_name: str,
    display_name: str,
    series: str,
    series_group: str,
    engine: str,
    scale: int,
    denoise: str,
    speed: str,
    release_date: str,
    tags: str,
    description: str,
    model_dir: str,
    file_name: str,
    recommended: bool = False,
    is_auto_router: bool = False,
    short_tag: str = "",
) -> SrModelMeta:
    tag_tuple = tuple(t.strip() for t in tags.split(",") if t.strip())
    resolved_tag = short_tag or _derive_short_tag(short_name, series_group, scale, tag_tuple, is_auto_router)
    return SrModelMeta(
        enum_name="MODEL_" + short_name,
        short_name=short_name,
        display_name=display_name,
        series=series,
        series_group=series_group,
        engine=engine,
        scale=scale,
        denoise=denoise,
        speed=speed,
        release_date=release_date,
        tags=tag_tuple,
        description=description,
        model_dir=model_dir,
        file_name=file_name,
        short_tag=resolved_tag,
        recommended=recommended,
        is_auto_router=is_auto_router,
        is_builtin=True,
    )


# 全部 93 个内置模型元数据（与 sr-vulkan doc/MODELS.md 保持同步）
BUILTIN_MODELS: Tuple[SrModelMeta, ...] = (
    # ---- 自动路由（优先展示，整本漫画/黑白漫画最省心） ----
    _m(
        "JANAI_AUTO_ESRGAN_UP2X", "JaNai Auto 2x", "JaNai Auto", "JaNai Auto",
        "realesrgan", 2, "Lv.3 中度", "D (较慢)", "2024-05",
        "漫画, 彩漫, 插画, 黑白漫画, 自动路由",
        "内置彩图/灰度自动分流路由器：彩页自动走 IllustrationJaNai V1 2x，黑白页自动走 MangaJaNai Auto 2x；整本含彩页封面与黑白正文的漫画可一键通吃。",
        "janai", "", recommended=True, is_auto_router=True,
    ),
    _m(
        "JANAI_AUTO_ESRGAN_UP4X", "JaNai Auto 4x", "JaNai Auto", "JaNai Auto",
        "realesrgan", 4, "Lv.3 中度", "D (较慢)", "2024-05",
        "漫画, 彩漫, 插画, 黑白漫画, 高倍放大, 自动路由",
        "4 倍彩图/灰度自动分流路由器：彩页自动走 IllustrationJaNai V1 4x，黑白页自动走 MangaJaNai Auto 4x；适合整卷漫画高倍率全自动超分。",
        "janai", "", recommended=True, is_auto_router=True,
    ),
    _m(
        "MANGAJANAI_AUTO_UP2X", "MangaJaNai Auto 2x", "JaNai Auto", "JaNai Auto",
        "realesrgan", 2, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 自动路由",
        "内置高度分桶路由器，自动按原图高度匹配最合适的 2 倍 MangaJaNai（1200p–2048p）模型；省去手动挑分辨率档位的麻烦。",
        "janai", "", recommended=True, is_auto_router=True,
    ),
    _m(
        "MANGAJANAI_AUTO_UP4X", "MangaJaNai Auto 4x", "JaNai Auto", "JaNai Auto",
        "realesrgan", 4, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 高倍放大, 自动路由",
        "内置高度分桶路由器，自动按原图高度匹配最合适的 4 倍 MangaJaNai（1200p–2048p）模型；批量处理不同尺寸黑白漫画最省心。",
        "janai", "", recommended=True, is_auto_router=True,
    ),

    # ---- IllustrationJaNai ----
    _m(
        "ILLUSTRATIONJANAI_V3DETAIL_SPAN_S_UP2X", "IllustrationJaNai V3 Detail 2x", "IllustrationJaNai", "IllustrationJaNai",
        "realesrgan", 2, "Lv.2 轻度", "A (很快)", "2025-11",
        "插画, 彩漫, 细节纹理, 新一代SPAN",
        "2025 年 V3 新一代轻量 SPAN 插画细节版，适合中等以上画质的插画与立绘；强化细微纹理与抗锯齿，兼具高速与高还原度。",
        "janai/Illustration", "2x_IllustrationJaNai_V3detail_SPAN_S_40k_fp16", recommended=True,
    ),
    _m(
        "ILLUSTRATIONJANAI_V3DENOISE_SPAN_S_UP2X", "IllustrationJaNai V3 Denoise 2x", "IllustrationJaNai", "IllustrationJaNai",
        "realesrgan", 2, "Lv.4 强力", "A (很快)", "2025-11",
        "插画, 彩漫, 强降噪, 新一代SPAN",
        "2025 年 V3 新一代轻量 SPAN 插画降噪版，专攻高压缩/噪点多/256 色抖动彩图；体积不到 0.8 MB 却兼顾强降噪、精准色彩与极高速度。",
        "janai/Illustration", "2x_IllustrationJaNai_V3denoise_SPAN_S_30k_fp16", recommended=True,
    ),
    _m(
        "ILLUSTRATIONJANAI_V1_ESRGAN_UP2X", "IllustrationJaNai V1 2x", "IllustrationJaNai", "IllustrationJaNai",
        "realesrgan", 2, "Lv.3 中度", "D (较慢)", "2024-02",
        "插画, 彩漫, 封面, 视觉小说, 二次元",
        "专为彩色插画、彩漫页与漫画封面训练的 2 倍 ESRGAN 模型；色彩保真、笔触细腻，对线条锯齿与压缩噪点清理效果优异。",
        "janai/Illustration", "2x_IllustrationJaNai_V1_ESRGAN_120k",
    ),
    _m(
        "ILLUSTRATIONJANAI_V1_ESRGAN_UP4X", "IllustrationJaNai V1 4x", "IllustrationJaNai", "IllustrationJaNai",
        "realesrgan", 4, "Lv.3 中度", "D (较慢)", "2024-02",
        "插画, 彩漫, 封面, 壁纸, 二次元",
        "彩色插画与彩漫专用 4 倍 ESRGAN 模型，适合低清彩页、封面与壁纸高倍重建；画面精致通透、边缘锐利干净。",
        "janai/Illustration", "4x_IllustrationJaNai_V1_ESRGAN_135k", recommended=True,
    ),

    # ---- Waifu2x CUnet ----
    _m(
        "WAIFU2X_CUNET_UP1X_DENOISE0X", "Waifu2x CUnet 1x D0", "Waifu2x CUnet", "Waifu2x",
        "waifu2x", 1, "Lv.1 极轻", "B (较快)", "2018-09",
        "二次元, 动漫, 插画, 纯降噪",
        "仅做原分辨率极轻度降噪不放大，适合高质量但有轻微 JPEG 压缩痕迹的二次元图；线条与原图纹理保留度极高。",
        "waifu2x/models-cunet", "noise0_model",
    ),
    _m(
        "WAIFU2X_CUNET_UP1X_DENOISE1X", "Waifu2x CUnet 1x D1", "Waifu2x CUnet", "Waifu2x",
        "waifu2x", 1, "Lv.2 轻度", "B (较快)", "2018-09",
        "二次元, 动漫, 插画, 纯降噪",
        "原分辨率轻度降噪，适合常规网图插画与轻压缩漫画页；在去除色块噪点的同时保持线条清晰不发糊。",
        "waifu2x/models-cunet", "noise1_model",
    ),
    _m(
        "WAIFU2X_CUNET_UP1X_DENOISE2X", "Waifu2x CUnet 1x D2", "Waifu2x CUnet", "Waifu2x",
        "waifu2x", 1, "Lv.3 中度", "B (较快)", "2018-09",
        "二次元, 动漫, 漫画, 纯降噪",
        "原分辨率中度降噪，适合多次转发或中等压缩失真的二次元图；CUnet 架构在去块效应与平滑色面方面表现稳健。",
        "waifu2x/models-cunet", "noise2_model",
    ),
    _m(
        "WAIFU2X_CUNET_UP1X_DENOISE3X", "Waifu2x CUnet 1x D3", "Waifu2x CUnet", "Waifu2x",
        "waifu2x", 1, "Lv.4 强力", "B (较快)", "2018-09",
        "二次元, 动漫, 老旧图源, 纯降噪",
        "原分辨率强力降噪，适合重度 JPEG 失真或噪点明显的低质图源；可大幅抹除蚊式噪点并维持边缘整洁。",
        "waifu2x/models-cunet", "noise3_model",
    ),
    _m(
        "WAIFU2X_CUNET_UP2X", "Waifu2x CUnet 2x", "Waifu2x CUnet", "Waifu2x",
        "waifu2x", 2, "Lv.0 无", "B (较快)", "2018-09",
        "二次元, 动漫, 插画, 无损原图",
        "专为干净无损 PNG/CG 设计的 2 倍超分，不引入降噪涂抹；画风还原忠实、支持 CPU 与 GPU 稳定运行。",
        "waifu2x/models-cunet", "scale2.0x_model",
    ),
    _m(
        "WAIFU2X_CUNET_UP2X_DENOISE0X", "Waifu2x CUnet 2x D0", "Waifu2x CUnet", "Waifu2x",
        "waifu2x", 2, "Lv.1 极轻", "B (较快)", "2018-09",
        "二次元, 动漫, 插画",
        "2 倍放大并附带极轻度降噪，适合高码率二次元插画；几乎无涂抹感，同时抑制放大带来的细微压缩伪影。",
        "waifu2x/models-cunet", "noise0_scale2.0x_model",
    ),
    _m(
        "WAIFU2X_CUNET_UP2X_DENOISE1X", "Waifu2x CUnet 2x D1", "Waifu2x CUnet", "Waifu2x",
        "waifu2x", 2, "Lv.2 轻度", "B (较快)", "2018-09",
        "二次元, 动漫, 插画, 彩漫",
        "2 倍放大配轻度降噪，是 Waifu2x CUnet 最常用的通用档位；对线条与渐变色过渡控制自然，不易产生虚假纹理。",
        "waifu2x/models-cunet", "noise1_scale2.0x_model",
    ),
    _m(
        "WAIFU2X_CUNET_UP2X_DENOISE2X", "Waifu2x CUnet 2x D2", "Waifu2x CUnet", "Waifu2x",
        "waifu2x", 2, "Lv.3 中度", "B (较快)", "2018-09",
        "二次元, 动漫, 漫画, 网络图",
        "2 倍放大配中度降噪，适合常见网络二次元图片和压缩漫画；降噪与边缘锐利度平衡出色。",
        "waifu2x/models-cunet", "noise2_scale2.0x_model",
    ),
    _m(
        "WAIFU2X_CUNET_UP2X_DENOISE3X", "Waifu2x CUnet 2x D3", "Waifu2x CUnet", "Waifu2x",
        "waifu2x", 2, "Lv.4 强力", "B (较快)", "2018-09",
        "二次元, 动漫, 老旧图源",
        "2 倍放大配强力降噪，适合严重压缩的旧动漫截图与低清同人图；能强效抚平色块噪点且极少出现伪影。",
        "waifu2x/models-cunet", "noise3_scale2.0x_model", recommended=True,
    ),

    # ---- Waifu2x UpConv-7 Anime ----
    _m(
        "WAIFU2X_ANIME_UP2X", "Waifu2x Anime 2x", "Waifu2x UpConv-7 Anime", "Waifu2x",
        "waifu2x", 2, "Lv.0 无", "S (极快)", "2016-05",
        "二次元, 动漫, 轻量极速",
        "经典 7 层轻量动漫 2 倍模型，无降噪；结构极简、推理速度极快且显存占用极低，适合大批量干净二次元图快速放大。",
        "waifu2x/models-upconv_7_anime_style_art_rgb", "scale2.0x_model",
    ),
    _m(
        "WAIFU2X_ANIME_UP2X_DENOISE0X", "Waifu2x Anime 2x D0", "Waifu2x UpConv-7 Anime", "Waifu2x",
        "waifu2x", 2, "Lv.1 极轻", "S (极快)", "2016-05",
        "二次元, 动漫, 轻量极速",
        "极速轻量动漫 2 倍超分加极轻降噪，适合对速度敏感的高质二次元图；延迟极低且支持低配设备与 CPU 模式。",
        "waifu2x/models-upconv_7_anime_style_art_rgb", "noise0_scale2.0x_model",
    ),
    _m(
        "WAIFU2X_ANIME_UP2X_DENOISE1X", "Waifu2x Anime 2x D1", "Waifu2x UpConv-7 Anime", "Waifu2x",
        "waifu2x", 2, "Lv.2 轻度", "S (极快)", "2016-05",
        "二次元, 动漫, 轻量极速",
        "极速轻量动漫 2 倍超分加轻度降噪，适合在线浏览或实时预处理场景；以极低算力开销换取干净整洁的线条放大效果。",
        "waifu2x/models-upconv_7_anime_style_art_rgb", "noise1_scale2.0x_model",
    ),
    _m(
        "WAIFU2X_ANIME_UP2X_DENOISE2X", "Waifu2x Anime 2x D2", "Waifu2x UpConv-7 Anime", "Waifu2x",
        "waifu2x", 2, "Lv.3 中度", "S (极快)", "2016-05",
        "二次元, 动漫, 网络图, 轻量极速",
        "极速轻量动漫 2 倍超分加中度降噪，适合批量清理网络二次元图片；比 CUnet 更快，适合算力受限环境。",
        "waifu2x/models-upconv_7_anime_style_art_rgb", "noise2_scale2.0x_model",
    ),
    _m(
        "WAIFU2X_ANIME_UP2X_DENOISE3X", "Waifu2x Anime 2x D3", "Waifu2x UpConv-7 Anime", "Waifu2x",
        "waifu2x", 2, "Lv.4 强力", "S (极快)", "2016-05",
        "二次元, 动漫, 老旧图源, 轻量极速",
        "极速轻量动漫 2 倍超分加强力降噪，适合快速批处理高噪点旧图；吞吐极高，能快速消除大块 JPEG 噪点。",
        "waifu2x/models-upconv_7_anime_style_art_rgb", "noise3_scale2.0x_model", recommended=True,
    ),

    # ---- Waifu2x UpConv-7 Photo ----
    _m(
        "WAIFU2X_PHOTO_UP2X", "Waifu2x Photo 2x", "Waifu2x UpConv-7 Photo", "Waifu2x",
        "waifu2x", 2, "Lv.0 无", "S (极快)", "2016-05",
        "写实, 照片, 轻量极速",
        "面向干净写实照片的轻量 2 倍模型，无降噪；不会臆造过度纹理，速度快、显存开销极小，适合老设备快速放大。",
        "waifu2x/models-upconv_7_photo", "scale2.0x_model",
    ),
    _m(
        "WAIFU2X_PHOTO_UP2X_DENOISE0X", "Waifu2x Photo 2x D0", "Waifu2x UpConv-7 Photo", "Waifu2x",
        "waifu2x", 2, "Lv.1 极轻", "S (极快)", "2016-05",
        "写实, 照片, 人像, 轻量极速",
        "轻量写实照片 2 倍超分加极轻降噪，适合清晰度较好的相机直出或人像照；保留真实颗粒感且无塑料感。",
        "waifu2x/models-upconv_7_photo", "noise0_scale2.0x_model",
    ),
    _m(
        "WAIFU2X_PHOTO_UP2X_DENOISE1X", "Waifu2x Photo 2x D1", "Waifu2x UpConv-7 Photo", "Waifu2x",
        "waifu2x", 2, "Lv.2 轻度", "S (极快)", "2016-05",
        "写实, 照片, 网络图, 轻量极速",
        "轻量写实照片 2 倍超分加轻度降噪，适合日常手机照与社交平台压缩图；处理极快且色彩自然不偏色。",
        "waifu2x/models-upconv_7_photo", "noise1_scale2.0x_model",
    ),
    _m(
        "WAIFU2X_PHOTO_UP2X_DENOISE2X", "Waifu2x Photo 2x D2", "Waifu2x UpConv-7 Photo", "Waifu2x",
        "waifu2x", 2, "Lv.3 中度", "S (极快)", "2016-05",
        "写实, 照片, 夜景/噪点, 轻量极速",
        "轻量写实照片 2 倍超分加中度降噪，适合有一定噪点的暗光照片或网络压缩图；速度快且不会产生 GAN 幻觉伪影。",
        "waifu2x/models-upconv_7_photo", "noise2_scale2.0x_model",
    ),
    _m(
        "WAIFU2X_PHOTO_UP2X_DENOISE3X", "Waifu2x Photo 2x D3", "Waifu2x UpConv-7 Photo", "Waifu2x",
        "waifu2x", 2, "Lv.4 强力", "S (极快)", "2016-05",
        "写实, 照片, 老旧图源, 轻量极速",
        "轻量写实照片 2 倍超分加强力降噪，适合高 ISO 噪点或严重压缩的老照片；降噪彻底且保持传统卷积的稳定输出。",
        "waifu2x/models-upconv_7_photo", "noise3_scale2.0x_model",
    ),

    # ---- Real-CUGAN Pro / SE / NOSE ----
    _m(
        "REALCUGAN_PRO_UP2X", "Real-CUGAN Pro 2x", "Real-CUGAN Pro", "Real-CUGAN",
        "realcugan", 2, "Lv.0 无", "B (较快)", "2022-05",
        "二次元, 动漫, 插画, 高保真",
        "Bilibili 改进版 Pro 2 倍无降噪模型，适合高清二次元插画与蓝光截图；相比 SE 版显著减少振铃与过锐化，线条干净质感自然。",
        "realcugan/models-pro", "up2x-no-denoise",
    ),
    _m(
        "REALCUGAN_PRO_UP2X_CONSERVATIVE", "Real-CUGAN Pro 2x 保守", "Real-CUGAN Pro", "Real-CUGAN",
        "realcugan", 2, "Lv.1 保守", "B (较快)", "2022-05",
        "二次元, 动漫, 漫画, 纹理保留",
        "Pro 2 倍保守模式，专为怕丢失画风笔触、网点或背景细节的动漫插画设计；抑噪温和、色彩与纹理还原极为忠实。",
        "realcugan/models-pro", "up2x-conservative", recommended=True,
    ),
    _m(
        "REALCUGAN_PRO_UP2X_DENOISE3X", "Real-CUGAN Pro 2x D3", "Real-CUGAN Pro", "Real-CUGAN",
        "realcugan", 2, "Lv.4 强力", "B (较快)", "2022-05",
        "二次元, 动漫, 动画视频, 强降噪",
        "Pro 2 倍强降噪模型，适合压缩感明显的网络番剧截图与低清插画；强力去伪影同时改善了旧版边缘生硬与过曝问题。",
        "realcugan/models-pro", "up2x-denoise3x", recommended=True,
    ),
    _m(
        "REALCUGAN_PRO_UP3X", "Real-CUGAN Pro 3x", "Real-CUGAN Pro", "Real-CUGAN",
        "realcugan", 3, "Lv.0 无", "B (较快)", "2022-05",
        "二次元, 动漫, 插画, 高保真",
        "Pro 3 倍无降噪模型，适合 720p/1080p 高质二次元图一步拉升分辨率；原生 3x 倍率免去 4x 再缩小的算力浪费。",
        "realcugan/models-pro", "up3x-no-denoise",
    ),
    _m(
        "REALCUGAN_PRO_UP3X_CONSERVATIVE", "Real-CUGAN Pro 3x 保守", "Real-CUGAN Pro", "Real-CUGAN",
        "realcugan", 3, "Lv.1 保守", "B (较快)", "2022-05",
        "二次元, 动漫, 漫画, 纹理保留",
        "Pro 3 倍保守模式，兼顾较高倍率与原生细节保留；极少出现涂抹或假线条，适合注重原汁原味的插画与彩漫。",
        "realcugan/models-pro", "up3x-conservative",
    ),
    _m(
        "REALCUGAN_PRO_UP3X_DENOISE3X", "Real-CUGAN Pro 3x D3", "Real-CUGAN Pro", "Real-CUGAN",
        "realcugan", 3, "Lv.4 强力", "B (较快)", "2022-05",
        "二次元, 动漫, 强降噪",
        "Pro 3 倍强降噪模型，适合画质较差的二次元图源大幅放大；降噪力度大且画面通透，避免过度油画感。",
        "realcugan/models-pro", "up3x-denoise3x",
    ),
    _m(
        "REALCUGAN_SE_UP2X", "Real-CUGAN SE 2x", "Real-CUGAN SE", "Real-CUGAN",
        "realcugan", 2, "Lv.0 无", "B (较快)", "2022-02",
        "二次元, 动漫, 插画",
        "经典 Real-CUGAN SE 2 倍无降噪模型，适合干净动漫图与 CG；锐度高、线条立体感强，推理速度快且支持 CPU。",
        "realcugan/models-se", "up2x-no-denoise",
    ),
    _m(
        "REALCUGAN_SE_UP2X_CONSERVATIVE", "Real-CUGAN SE 2x 保守", "Real-CUGAN SE", "Real-CUGAN",
        "realcugan", 2, "Lv.1 保守", "B (较快)", "2022-02",
        "二次元, 动漫, 纹理保留",
        "SE 2 倍保守版，刻意降低锐化与抹平强度以保全细微纹理和渐变；适合担心画面变塑料的二次元插画。",
        "realcugan/models-se", "up2x-conservative",
    ),
    _m(
        "REALCUGAN_SE_UP2X_DENOISE1X", "Real-CUGAN SE 2x D1", "Real-CUGAN SE", "Real-CUGAN",
        "realcugan", 2, "Lv.2 轻度", "B (较快)", "2022-02",
        "二次元, 动漫, 插画",
        "SE 2 倍 1 级轻度降噪，适合轻度 JPEG 压缩的动漫图；提供细粒度降噪档，便于按图源微调。",
        "realcugan/models-se", "up2x-denoise1x",
    ),
    _m(
        "REALCUGAN_SE_UP2X_DENOISE2X", "Real-CUGAN SE 2x D2", "Real-CUGAN SE", "Real-CUGAN",
        "realcugan", 2, "Lv.3 中度", "B (较快)", "2022-02",
        "二次元, 动漫, 漫画, 网络图",
        "SE 2 倍 2 级中度降噪，适合常见网络二次元图与中等压缩漫画；去噪干净、线条锐利且速度表现均衡。",
        "realcugan/models-se", "up2x-denoise2x",
    ),
    _m(
        "REALCUGAN_SE_UP2X_DENOISE3X", "Real-CUGAN SE 2x D3", "Real-CUGAN SE", "Real-CUGAN",
        "realcugan", 2, "Lv.4 强力", "B (较快)", "2022-02",
        "二次元, 动漫, 老旧图源, 强降噪",
        "SE 2 倍 3 级强力降噪，适合重度压缩或噪点严重的二次元图；画面干净度高，线条重塑能力明显强于传统 Waifu2x。",
        "realcugan/models-se", "up2x-denoise3x", recommended=True,
    ),
    _m(
        "REALCUGAN_SE_UP3X", "Real-CUGAN SE 3x", "Real-CUGAN SE", "Real-CUGAN",
        "realcugan", 3, "Lv.0 无", "B (较快)", "2022-02",
        "二次元, 动漫, 插画",
        "SE 3 倍无降噪模型，适合中等分辨率高清动漫图放大；线条锐度突出，速度显著快于 4x RRDB 系列。",
        "realcugan/models-se", "up3x-no-denoise",
    ),
    _m(
        "REALCUGAN_SE_UP3X_CONSERVATIVE", "Real-CUGAN SE 3x 保守", "Real-CUGAN SE", "Real-CUGAN",
        "realcugan", 3, "Lv.1 保守", "B (较快)", "2022-02",
        "二次元, 动漫, 纹理保留",
        "SE 3 倍保守版，在 3 倍放大时最大程度保真原画纹理与柔和过渡；避免过度锐化导致的线条生硬。",
        "realcugan/models-se", "up3x-conservative",
    ),
    _m(
        "REALCUGAN_SE_UP3X_DENOISE3X", "Real-CUGAN SE 3x D3", "Real-CUGAN SE", "Real-CUGAN",
        "realcugan", 3, "Lv.4 强力", "B (较快)", "2022-02",
        "二次元, 动漫, 强降噪",
        "SE 3 倍强降噪版，适合低清压缩动漫图一步拉升；有效清除块状噪点并强化轮廓清晰度。",
        "realcugan/models-se", "up3x-denoise3x",
    ),
    _m(
        "REALCUGAN_SE_UP4X", "Real-CUGAN SE 4x", "Real-CUGAN SE", "Real-CUGAN",
        "realcugan", 4, "Lv.0 无", "B (较快)", "2022-02",
        "二次元, 动漫, 插画, 高倍放大",
        "SE 4 倍无降噪模型，适合小尺寸清晰二次元图标、立绘与插画；相比 ESRGAN 4x 速度快数倍且显存更友好。",
        "realcugan/models-se", "up4x-no-denoise",
    ),
    _m(
        "REALCUGAN_SE_UP4X_CONSERVATIVE", "Real-CUGAN SE 4x 保守", "Real-CUGAN SE", "Real-CUGAN",
        "realcugan", 4, "Lv.1 保守", "B (较快)", "2022-02",
        "二次元, 动漫, 纹理保留, 高倍放大",
        "SE 4 倍保守版，在高倍率放大下抑制过度涂抹与伪影生成；保留原图颗粒与细腻画风，速度较快。",
        "realcugan/models-se", "up4x-conservative",
    ),
    _m(
        "REALCUGAN_SE_UP4X_DENOISE3X", "Real-CUGAN SE 4x D3", "Real-CUGAN SE", "Real-CUGAN",
        "realcugan", 4, "Lv.4 强力", "B (较快)", "2022-02",
        "二次元, 动漫, 低清修复, 高倍放大",
        "SE 4 倍强降噪版，适合低分辨率压缩动漫图大幅放大；能高效去噪并输出锐利整洁的大尺寸图像。",
        "realcugan/models-se", "up4x-denoise3x",
    ),
    _m(
        "REALCUGAN_NOSE_UP2X_DENOISE", "Real-CUGAN NOSE 2x", "Real-CUGAN NOSE", "Real-CUGAN",
        "realcugan", 2, "Lv.0 无", "B (较快)", "2022-05",
        "二次元, 动漫, 线条锐利, 无分块色差",
        "去除 SE 全局通道注意力的 2 倍无降噪变体（对应 up2x-no-denoise）；分块推理无色差接缝、线条更锋利且比 SE 更快。",
        "realcugan/models-nose", "up2x-no-denoise",
    ),

    # ---- RealSR ----
    _m(
        "REALSR_DF2K_UP4X", "RealSR DF2K 4x", "RealSR", "RealSR",
        "realsr", 4, "Lv.3 中度", "D (较慢)", "2020-05",
        "写实, 照片, 风景, 通用",
        "NTIRE 2020 冠军架构在 DF2K 真实退化集上训练的 4 倍模型，主打写实摄影与风景；去模糊与真实感重建稳健，且支持 CPU 推理。",
        "realsr/models-DF2K", "x4",
    ),

    # ---- Real-ESRGAN ----
    _m(
        "REALESRGAN_ANIMAVIDEOV3_UP2X", "AnimeVideoV3 2x", "Real-ESRGAN", "Real-ESRGAN",
        "realesrgan", 2, "Lv.3 中度", "A (很快)", "2022-04",
        "动漫, 动画视频, 轻量快速",
        "轻量紧凑 SRVGGNet 动漫视频 2 倍模型，适合批量动画帧与常规二次元截图；速度快、线条干净且时间一致性好。",
        "realesrgan", "realesr-animevideov3-x2", recommended=True,
    ),
    _m(
        "REALESRGAN_ANIMAVIDEOV3_UP3X", "AnimeVideoV3 3x", "Real-ESRGAN", "Real-ESRGAN",
        "realesrgan", 3, "Lv.3 中度", "A (很快)", "2022-04",
        "动漫, 动画视频, 轻量快速",
        "轻量紧凑动漫视频 3 倍模型，适合 720p/标清动画素材快速升至高分辨率；压缩伪影去除能力强且显存占用极低。",
        "realesrgan", "realesr-animevideov3-x3",
    ),
    _m(
        "REALESRGAN_ANIMAVIDEOV3_UP4X", "AnimeVideoV3 4x", "Real-ESRGAN", "Real-ESRGAN",
        "realesrgan", 4, "Lv.3 中度", "A (很快)", "2022-04",
        "动漫, 动画视频, 低清修复, 轻量快速",
        "轻量紧凑动漫视频 4 倍模型，适合低清动画视频帧大幅放大；以极小体积实现高倍流畅推理并有效消除振铃与块效应。",
        "realesrgan", "realesr-animevideov3-x4",
    ),
    _m(
        "REALESRGAN_X4PLUS_UP4X", "Real-ESRGAN x4plus", "Real-ESRGAN", "Real-ESRGAN",
        "realesrgan", 4, "Lv.4 强力", "D (较慢)", "2021-08",
        "写实, 照片, 人像, 通用",
        "最经典的通用写实 4 倍盲超分模型，覆盖照片、建筑、风景与混合图文；对未知模糊与重度 JPEG 退化适应面极广。",
        "realesrgan", "realesrgan-x4plus",
    ),
    _m(
        "REALESRGAN_X4PLUSANIME_UP4X", "Real-ESRGAN x4plus Anime", "Real-ESRGAN", "Real-ESRGAN",
        "realesrgan", 4, "Lv.3 中度", "C (中等)", "2021-08",
        "二次元, 动漫, 插画, 漫画",
        "专为动漫优化的 6-Block RRDB 4 倍模型，体积仅为 x4plus 的四分之一；推理更快、线条锐利干净，兼顾插画与彩漫。",
        "realesrgan", "realesrgan-x4plus-anime", recommended=True,
    ),

    # ---- APISR ----
    _m(
        "APISR_RRDB_UP2X", "APISR RRDB 2x", "APISR", "APISR",
        "realesrgan", 2, "Lv.4 强力", "C (中等)", "2024-04",
        "动漫, 动画视频, 低清老番, 线条修复",
        "CVPR 2024 腾讯 ARC 动漫制作导向模型 2 倍版，专攻真实低质/重压缩动画修复；极擅长重建断线、抑振铃并消除色偏与过白边。",
        "apisr", "2x_APISR_RRDB_GAN_generator", recommended=True,
    ),
    _m(
        "APISR_RRDB_UP4X", "APISR RRDB 4x", "APISR", "APISR",
        "realesrgan", 4, "Lv.4 强力", "C (中等)", "2024-04",
        "动漫, 动画视频, 低清老番, 高倍放大",
        "APISR 4 倍版，针对低分辨率、重压缩的现实网络动漫与老番截图；仅 6-Block RRDB 体积即可呈现极强的线条与色块修复效果。",
        "apisr", "4x_APISR_RRDB_GAN_generator",
    ),

    # ---- ClearReality ----
    _m(
        "CLEAR_REALITY_V1_UP4X", "ClearReality V1 4x", "ClearReality", "ClearReality",
        "realesrgan", 4, "Lv.2 轻度", "A (很快)", "2023-12",
        "写实, 照片, 人像, 通用, 高效",
        "基于 SPAN 架构的高口碑轻量 4 倍写实模型，适合清晰或轻压缩照片与 AI 生成图；不到 1 MB 即可做到锐利自然、速度极快。",
        "ClearReality", "4x-ClearRealityV1-fp16", recommended=True,
    ),
    _m(
        "CLEAR_REALITY_V1_SOFT_UP4X", "ClearReality V1 Soft 4x", "ClearReality", "ClearReality",
        "realesrgan", 4, "Lv.2 轻度", "A (很快)", "2023-12",
        "写实, 照片, 人像, 柔和自然",
        "基于 SPAN 架构的轻量 4 倍写实柔和版，适合人像、皮肤与自然风光；输出柔和不扎眼，避免过度锐化且推理飞快。",
        "ClearReality", "4x-ClearRealityV1_Soft-fp16",
    ),

    # ---- Ani4K ----
    _m(
        "ANI4KV2_G6I2_COMPACT_UP2X", "Ani4K v2 Compact 2x", "Ani4K", "Ani4K",
        "realesrgan", 2, "Lv.2 轻度", "A (很快)", "2024-03",
        "动漫, 现代动画, 动画视频, 景深保留",
        "专为现代蓝光/流媒体动漫打造的 2 倍 Compact 模型；擅长保留景深虚化与原片胶片质感，精准清理压缩瑕疵且不破坏线稿。",
        "ani4k", "2x_Ani4Kv2_G6i2_Compact_107500", recommended=True,
    ),
    _m(
        "ANI4KV2_G6I2_ULTRACOMPACT_UP2X", "Ani4K v2 UltraCompact 2x", "Ani4K", "Ani4K",
        "realesrgan", 2, "Lv.2 轻度", "S (极快)", "2024-03",
        "动漫, 现代动画, 轻量实时",
        "Ani4K v2 超轻量 2 倍版，参数量减半、延迟极低；在维持自然线条与现代番剧观感的前提下可胜任实时播放或高并发批处理。",
        "ani4k", "2x_Ani4Kv2_G6i2_UltraCompact_105K",
    ),

    # ---- Nomos ----
    _m(
        "NOMOS8K_SPAN_OTF_WEAK_UP4X", "Nomos8k SPAN Weak 4x", "Nomos", "Nomos",
        "realesrgan", 4, "Lv.2 轻度", "A (很快)", "2023-12",
        "写实, 照片, 风景, 高质图源",
        "Nomos8k 轻量 SPAN 4 倍弱退化版，适合较干净的摄影图片与高质网络图；速度快、细节保留充分且几乎无过度涂抹。",
        "nomos", "4xNomos8k_span_otf_weak_fp16",
    ),
    _m(
        "NOMOS8K_SPAN_OTF_MEDIUM_UP4X", "Nomos8k SPAN Medium 4x", "Nomos", "Nomos",
        "realesrgan", 4, "Lv.3 中度", "A (很快)", "2023-12",
        "写实, 照片, 人像, 网络图, 均衡",
        "Nomos8k 轻量 SPAN 4 倍中退化版，面向日常压缩照片与一般网络实拍图；在速度、去噪与自然质感之间取得极佳平衡。",
        "nomos", "4xNomos8k_span_otf_medium_fp16", recommended=True,
    ),
    _m(
        "NOMOS8K_SPAN_OTF_STRONG_UP4X", "Nomos8k SPAN Strong 4x", "Nomos", "Nomos",
        "realesrgan", 4, "Lv.5 极强", "A (很快)", "2023-12",
        "写实, 照片, 重度压缩, 强降噪",
        "Nomos8k 轻量 SPAN 4 倍强退化版，专治高压缩、重噪点、糊片等恶劣实拍图；极轻架构却具备强力修复与去噪表现。",
        "nomos", "4xNomos8k_span_otf_strong_fp16",
    ),
    _m(
        "NOMOS8K_SC_UP4X", "Nomos8k SC 4x", "Nomos", "Nomos",
        "realesrgan", 4, "Lv.2 轻度", "D (较慢)", "2023-05",
        "写实, 照片, 风景, 高纹理保真",
        "基于 Nomos8k 高清摄影数据集训练的 4 倍 ESRGAN 模型，适合高品质照片与精细纹理场景；画质细腻逼真、少油画感。",
        "nomos", "4xNomos8kSC_fp16",
    ),
    _m(
        "NOMOS_WEBPHOTO_ESRGAN_UP4X", "Nomos WebPhoto 4x", "Nomos", "Nomos",
        "realesrgan", 4, "Lv.4 强力", "D (较慢)", "2024-06",
        "写实, 网络照片, 人像, 社交媒体",
        "专门针对真实互联网压缩照片（JPEG/WebP/二次缩放）训练的 4 倍 ESRGAN 模型；对网图去噪与写实纹理复原极为自然。",
        "nomos", "4xNomosWebPhoto_esrgan_fp16", recommended=True,
    ),
    _m(
        "NOMOS2_REALPLKSR_DYSAMPLE_UP4X", "Nomos2 RealPLKSR 4x", "Nomos", "Nomos",
        "realesrgan", 4, "Lv.3 中度", "B (较快)", "2024-06",
        "写实, 照片, 人像, 景深保留, RealPLKSR",
        "基于 RealPLKSR + DySample 架构与 Nomosv2 摄影数据集训练的新一代 4 倍写实模型；有效规避棋盘格伪影，兼顾清晰纹理还原、景深保留与高效 CNN 推理。",
        "nomos", "4xNomos2_realplksr_dysample_fp16", recommended=True,
    ),

    # ---- AnimeJaNai ----
    _m(
        "ANIMEJANAI_HD_V3_COMPACT_UP2X", "AnimeJaNai HD V3 Compact 2x", "AnimeJaNai", "AnimeJaNai",
        "realesrgan", 2, "Lv.2 轻度", "A (很快)", "2024-01",
        "动漫, 高清动漫, 动画视频, 1080p→4K",
        "专为 1080p 高清动漫放大至 4K 设计的 V3 标准 Compact 模型；精准修复模糊与色带伪影，线条干净且不过度锐化。",
        "janai/Anime", "2x_AnimeJaNai_HD_V3_Compact", recommended=True,
    ),
    _m(
        "ANIMEJANAI_HD_V3_ULTRACOMPACT_UP2X", "AnimeJaNai HD V3 Ultra 2x", "AnimeJaNai", "AnimeJaNai",
        "realesrgan", 2, "Lv.2 轻度", "S (极快)", "2024-01",
        "动漫, 高清动漫, 轻量实时",
        "HD V3 超轻量 2 倍版，在保留大部分 V3 观感的同时显著提速；适合中端显卡或批量动漫帧高速超分。",
        "janai/Anime", "2x_AnimeJaNai_HD_V3_UltraCompact",
    ),
    _m(
        "ANIMEJANAI_HD_V3_SUPERULTRACOMPACT_UP2X", "AnimeJaNai HD V3 SuperUltra 2x", "AnimeJaNai", "AnimeJaNai",
        "realesrgan", 2, "Lv.2 轻度", "S (极快)", "2024-01",
        "动漫, 高清动漫, 极致速度, 低配友好",
        "全库最小（仅 0.09 MB）的极致轻量动漫 2 倍模型；速度登顶，适合核显、移动设备或超大规模实时处理。",
        "janai/Anime", "2x_AnimeJaNai_HD_V3_SuperUltraCompact",
    ),
    _m(
        "ANIMEJANAI_HD_V3SHARP1_COMPACT_UP2X", "AnimeJaNai HD V3Sharp1 Compact 2x", "AnimeJaNai", "AnimeJaNai",
        "realesrgan", 2, "Lv.2 轻度", "A (很快)", "2024-10",
        "动漫, 高清动漫, 锐利线条",
        "HD V3 的锐化增强版（Compact），面向偏软或略模糊的高清番剧；线条轮廓更利落紧致、细节存在感更强。",
        "janai/Anime", "2x_AnimeJaNai_HD_V3Sharp1_Compact",
    ),
    _m(
        "ANIMEJANAI_HD_V3SHARP1_ULTRACOMPACT_UP2X", "AnimeJaNai HD V3Sharp1 Ultra 2x", "AnimeJaNai", "AnimeJaNai",
        "realesrgan", 2, "Lv.2 轻度", "S (极快)", "2024-10",
        "动漫, 高清动漫, 锐利线条, 轻量实时",
        "HD V3Sharp1 超轻量 2 倍版，兼顾更锐利的动漫线稿表现与极快推理速度；适合高效高清动漫增强。",
        "janai/Anime", "2x_AnimeJaNai_HD_V3Sharp1_UltraCompact",
    ),
    _m(
        "ANIMEJANAI_HD_V3SHARP1_SUPERULTRACOMPACT_UP2X", "AnimeJaNai HD V3Sharp1 SuperUltra 2x", "AnimeJaNai", "AnimeJaNai",
        "realesrgan", 2, "Lv.2 轻度", "S (极快)", "2024-10",
        "动漫, 高清动漫, 锐利线条, 极致速度",
        "仅 0.09 MB 的 V3Sharp1 极致轻量版，以最低硬件消耗实现偏锐利风格的高清动漫 2 倍实时超分。",
        "janai/Anime", "2x_AnimeJaNai_HD_V3Sharp1_SuperUltraCompact",
    ),
    _m(
        "ANIMEJANAI_SD_V1BETA34_COMPACT_UP2X", "AnimeJaNai SD V1beta34 2x", "AnimeJaNai", "AnimeJaNai",
        "realesrgan", 2, "Lv.4 强力", "A (很快)", "2024-10",
        "动漫, 老番/SD动画, DVD修复, 强降噪",
        "专为 480p/DVD 等标清低质老番训练的 2 倍 Compact 模型；擅长强效清除老旧动画的模糊、振铃与重度压缩噪点。",
        "janai/Anime", "2x_AnimeJaNai_SD_V1beta34_Compact",
    ),

    # ---- MangaJaNai (2x & 4x) ----
    _m(
        "MANGAJANAI_1200P_V1_ESRGAN_UP2X", "MangaJaNai 1200p 2x", "MangaJaNai", "MangaJaNai",
        "realesrgan", 2, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 文字/线条, ≤1200p",
        "专为高度约 1200p（≤1250px）的黑白漫画页定制的 2 倍模型；精准保留网点纸纹理，同时让墨线与对话框文字清晰锐利。",
        "janai/Manga", "2x_MangaJaNai_1200p_V1_ESRGAN_70k",
    ),
    _m(
        "MANGAJANAI_1300P_V1_ESRGAN_UP2X", "MangaJaNai 1300p 2x", "MangaJaNai", "MangaJaNai",
        "realesrgan", 2, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 文字/线条, ~1300p",
        "针对高度约 1300p 黑白漫画扫描/电子版优化的 2 倍模型；按分辨率匹配网点频率，有效减少摩尔纹并洁净纸面噪点。",
        "janai/Manga", "2x_MangaJaNai_1300p_V1_ESRGAN_75k",
    ),
    _m(
        "MANGAJANAI_1400P_V1_ESRGAN_UP2X", "MangaJaNai 1400p 2x", "MangaJaNai", "MangaJaNai",
        "realesrgan", 2, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 文字/线条, ~1400p",
        "针对高度约 1400p 黑白漫画页优化的 2 倍模型；在清理扫描压缩污点的同时保持网点均匀细腻、字体边缘干脆。",
        "janai/Manga", "2x_MangaJaNai_1400p_V1_ESRGAN_70k",
    ),
    _m(
        "MANGAJANAI_1500P_V1_ESRGAN_UP2X", "MangaJaNai 1500p 2x", "MangaJaNai", "MangaJaNai",
        "realesrgan", 2, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 文字/线条, ~1500p",
        "针对高度约 1500p 常见日漫电子单行本优化的 2 倍模型；网点还原精准，黑白反差扎实且不产生额外灰底脏点。",
        "janai/Manga", "2x_MangaJaNai_1500p_V1_ESRGAN_90k",
    ),
    _m(
        "MANGAJANAI_1600P_V1_ESRGAN_UP2X", "MangaJaNai 1600p 2x", "MangaJaNai", "MangaJaNai",
        "realesrgan", 2, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 文字/线条, ~1600p",
        "针对高度约 1600p 高清漫画源优化的 2 倍模型；擅长精细化密集排线与细小假名文字，完美适配高分屏阅读。",
        "janai/Manga", "2x_MangaJaNai_1600p_V1_ESRGAN_90k",
    ),
    _m(
        "MANGAJANAI_1920P_V1_ESRGAN_UP2X", "MangaJaNai 1920p 2x", "MangaJaNai", "MangaJaNai",
        "realesrgan", 2, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 文字/线条, ~1920p",
        "针对高度约 1920p 准高清黑白漫画优化的 2 倍模型；保留高频细网点与手绘笔触，进一步消除压缩毛边。",
        "janai/Manga", "2x_MangaJaNai_1920p_V1_ESRGAN_70k",
    ),
    _m(
        "MANGAJANAI_2048P_V1_ESRGAN_UP2X", "MangaJaNai 2048p 2x", "MangaJaNai", "MangaJaNai",
        "realesrgan", 2, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 文字/线条, ≥2048p",
        "针对高度 ≥2048p 高分辨率黑白漫画优化的 2 倍模型；专为 4K/打印级输出精修超细网点与墨线质感。",
        "janai/Manga", "2x_MangaJaNai_2048p_V1_ESRGAN_95k",
    ),
    _m(
        "MANGAJANAI_1200P_V1_ESRGAN_UP4X", "MangaJaNai 1200p 4x", "MangaJaNai", "MangaJaNai",
        "realesrgan", 4, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 高倍放大, ≤1200p",
        "专为高度约 1200p 较低清黑白漫画页定制的 4 倍模型；一步大幅提升分辨率，同时保持网点规整、文字清晰可读。",
        "janai/Manga", "4x_MangaJaNai_1200p_V1_ESRGAN_70k",
    ),
    _m(
        "MANGAJANAI_1300P_V1_ESRGAN_UP4X", "MangaJaNai 1300p 4x", "MangaJaNai", "MangaJaNai",
        "realesrgan", 4, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 高倍放大, ~1300p",
        "针对高度约 1300p 黑白漫画定制的 4 倍模型；高倍放大下能精准重建网点颗粒与锐利线条，显著优于通用二次元模型。",
        "janai/Manga", "4x_MangaJaNai_1300p_V1_ESRGAN_75k",
    ),
    _m(
        "MANGAJANAI_1400P_V1_ESRGAN_UP4X", "MangaJaNai 1400p 4x", "MangaJaNai", "MangaJaNai",
        "realesrgan", 4, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 高倍放大, ~1400p",
        "针对高度约 1400p 黑白漫画定制的 4 倍模型；去压缩杂讯干净彻底，适合制作超清大屏阅读版或高清归档。",
        "janai/Manga", "4x_MangaJaNai_1400p_V1_ESRGAN_105k",
    ),
    _m(
        "MANGAJANAI_1500P_V1_ESRGAN_UP4X", "MangaJaNai 1500p 4x", "MangaJaNai", "MangaJaNai",
        "realesrgan", 4, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 高倍放大, ~1500p",
        "针对高度约 1500p 主流漫画电子书定制的 4 倍模型；高倍输出不糊网点、不粘连笔画，是 4x 漫画归档主力档位之一。",
        "janai/Manga", "4x_MangaJaNai_1500p_V1_ESRGAN_105k",
    ),
    _m(
        "MANGAJANAI_1600P_V1_ESRGAN_UP4X", "MangaJaNai 1600p 4x", "MangaJaNai", "MangaJaNai",
        "realesrgan", 4, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 高倍放大, ~1600p",
        "针对高度约 1600p 黑白漫画定制的 4 倍模型；在高倍率下仍维持锐利干脆的线稿与高保真网点结构。",
        "janai/Manga", "4x_MangaJaNai_1600p_V1_ESRGAN_70k",
    ),
    _m(
        "MANGAJANAI_1920P_V1_ESRGAN_UP4X", "MangaJaNai 1920p 4x", "MangaJaNai", "MangaJaNai",
        "realesrgan", 4, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 高倍放大, ~1920p",
        "针对高度约 1920p 黑白漫画定制的 4 倍模型；适合极高分辨率海报级/印刷级输出，细节锐度与纯净度出众。",
        "janai/Manga", "4x_MangaJaNai_1920p_V1_ESRGAN_105k",
    ),
    _m(
        "MANGAJANAI_2048P_V1_ESRGAN_UP4X", "MangaJaNai 2048p 4x", "MangaJaNai", "MangaJaNai",
        "realesrgan", 4, "Lv.3 中度", "D (较慢)", "2024-05",
        "黑白漫画, 网点漫画, 高倍放大, ≥2048p",
        "针对高度 ≥2048p 高清黑白漫画定制的 4 倍模型；用于超高倍率精细放大，避免将极细网点误判为噪点抹除。",
        "janai/Manga", "4x_MangaJaNai_2048p_V1_ESRGAN_70k",
    ),

    # ---- OpenModelDB / Other / NMKD ----
    _m(
        "MODERN_SPANIMATION_V2_UP2X", "ModernSpanimation V2 2x", "ModernSpanimation", "OpenModelDB / 其他",
        "realesrgan", 2, "Lv.3 中度", "A (很快)", "2024-05",
        "动漫, 现代动画, 动画视频, 轻量快速",
        "基于 SPAN 架构的现代动画 2 倍超分模型，面向现代数字制作番剧与视频；体积极小、速度快，线条流畅干净且色彩还原度高。",
        "other/Anime", "2x_ModernSpanimationV2-fp16", recommended=True,
    ),
    _m(
        "ANIMESHARP_UP4X", "AnimeSharp 4x", "AnimeSharp", "OpenModelDB / 其他",
        "realesrgan", 4, "Lv.2 轻度", "D (较慢)", "2021-12",
        "二次元, 动漫, 彩漫, 文字/线条, 锐利",
        "社区高口碑动漫/文字锐化 4 倍 ESRGAN 模型，适合二次元插画、游戏立绘与带字图像；轮廓极为锋利清晰，显著改善模糊感。",
        "other/Anime", "4x-AnimeSharp-fp16", recommended=True,
    ),
    _m(
        "ANIMESHARP_V4_RCAN_UP2X", "AnimeSharp V4 RCAN 2x", "AnimeSharp", "OpenModelDB / 其他",
        "realesrgan", 2, "Lv.2 轻度", "B (较快)", "2025-01",
        "二次元, 动漫, 插画, 彩漫, 锐利, RCAN",
        "Kim2091 基于 RCAN 架构打造的 AnimeSharp V4 2 倍动漫模型，面向动画、彩漫、插画与数字绘图的忠实锐化放大；有效去除 JPEG/视频压缩痕迹，边缘细腻干净且伪影更少。",
        "other/Anime", "2x-AnimeSharpV4_RCAN-fp16", recommended=True,
    ),
    _m(
        "MANGA109_ATTEMPT_UP4X", "Manga109Attempt 4x", "Manga109Attempt", "OpenModelDB / 其他",
        "realesrgan", 4, "Lv.1 极轻", "D (较慢)", "2018-12",
        "漫画, 黑白漫画, 复古/经典",
        "早期基于 Manga109 数据集训练的经典漫画 4 倍 ESRGAN 模型，适合干净无明显噪点的漫画扫描图；保留手绘笔锋与粗粝质感，但降噪较弱。",
        "other/Manga", "4x-Manga109Attempt-fp16",
    ),
    _m(
        "ULTRASHARP_UP4X", "UltraSharp 4x", "UltraSharp", "OpenModelDB / 其他",
        "realesrgan", 4, "Lv.2 轻度", "D (较慢)", "2021-10",
        "写实, 照片, 人像, AI绘图, 通用",
        "社区最知名的 4 倍全能锐化 ESRGAN 模型，广泛用于摄影照片、人像与 AI 绘图放大；微细节与质感增强非常突出，画面通透锐利。",
        "other/Photo", "4x-UltraSharp-fp16", recommended=True,
    ),
    _m(
        "ULTRASHARP_V2_LITE_UP4X", "UltraSharp V2 Lite 4x", "UltraSharp", "OpenModelDB / 其他",
        "realesrgan", 4, "Lv.2 轻度", "A (很快)", "2025-05",
        "写实, 照片, 通用, AI绘图, 轻量快速, 锐利",
        "Kim2091 打造的 UltraSharp V2 轻量加速版（RealPLKSR 架构），兼顾照片、插画与 AI 绘图的通用 4 倍放大；支持去模糊、抗锯齿与轻度去压缩，纹理自然锐利且推理速度远快于初代 ESRGAN。",
        "other/Photo", "4x-UltraSharpV2_Lite-fp16", recommended=True,
    ),
    _m(
        "REMACRI_UP4X", "Remacri 4x", "Remacri", "OpenModelDB / 其他",
        "realesrgan", 4, "Lv.3 中度", "D (较慢)", "2021-04",
        "写实, 照片, 游戏贴图, 通用, 自然质感",
        "融合 BSRGAN 与多模型插值而成的经典 4 倍模型，适合写实照片、人像与游戏贴图；风格比 UltraSharp 更柔和自然，不易过锐化。",
        "other/Photo", "4x_foolhardy_Remacri-fp16",
    ),
    _m(
        "NMKD_SIAX_UP4X", "NMKD Siax 4x", "NMKD", "OpenModelDB / 其他",
        "realesrgan", 4, "Lv.3 中度", "D (较慢)", "2020-11",
        "写实, 照片, 通用, 混合图文",
        "NMKD 经典全能 4 倍 ESRGAN 模型，对照片、游戏截图、图文混合内容均有稳定表现；具备适中去压缩能力且纹理真实自然。",
        "NMKD", "4x_NMKD-Siax_200k-fp16",
    ),
    _m(
        "NMKD_SUPERSCALE_SP_UP4X", "NMKD Superscale SP 4x", "NMKD", "OpenModelDB / 其他",
        "realesrgan", 4, "Lv.1 极轻", "D (较慢)", "2020-07",
        "写实, 照片, 干净图源, 风景/建筑",
        "专为无明显压缩瑕疵的清晰实拍图与渲染图打造的 4 倍模型；主打高保真细节锐化与自然纹理，极少出现伪影或过度涂抹。",
        "NMKD", "4x_NMKD-Superscale-SP_178000_G-fp16",
    ),
)

_MANGA_2X_SUBMODELS = (
    "MODEL_MANGAJANAI_1200P_V1_ESRGAN_UP2X",
    "MODEL_MANGAJANAI_1300P_V1_ESRGAN_UP2X",
    "MODEL_MANGAJANAI_1400P_V1_ESRGAN_UP2X",
    "MODEL_MANGAJANAI_1500P_V1_ESRGAN_UP2X",
    "MODEL_MANGAJANAI_1600P_V1_ESRGAN_UP2X",
    "MODEL_MANGAJANAI_1920P_V1_ESRGAN_UP2X",
    "MODEL_MANGAJANAI_2048P_V1_ESRGAN_UP2X",
)

_MANGA_4X_SUBMODELS = (
    "MODEL_MANGAJANAI_1200P_V1_ESRGAN_UP4X",
    "MODEL_MANGAJANAI_1300P_V1_ESRGAN_UP4X",
    "MODEL_MANGAJANAI_1400P_V1_ESRGAN_UP4X",
    "MODEL_MANGAJANAI_1500P_V1_ESRGAN_UP4X",
    "MODEL_MANGAJANAI_1600P_V1_ESRGAN_UP4X",
    "MODEL_MANGAJANAI_1920P_V1_ESRGAN_UP4X",
    "MODEL_MANGAJANAI_2048P_V1_ESRGAN_UP4X",
)

AUTO_ROUTER_DEPS: Dict[str, Tuple[str, ...]] = {
    "MODEL_MANGAJANAI_AUTO_UP2X": _MANGA_2X_SUBMODELS,
    "MODEL_MANGAJANAI_AUTO_UP4X": _MANGA_4X_SUBMODELS,
    "MODEL_JANAI_AUTO_ESRGAN_UP2X": ("MODEL_ILLUSTRATIONJANAI_V1_ESRGAN_UP2X",) + _MANGA_2X_SUBMODELS,
    "MODEL_JANAI_AUTO_ESRGAN_UP4X": ("MODEL_ILLUSTRATIONJANAI_V1_ESRGAN_UP4X",) + _MANGA_4X_SUBMODELS,
}

_BUILTIN_BY_ENUM: Dict[str, SrModelMeta] = {m.enum_name: m for m in BUILTIN_MODELS}
_BUILTIN_BY_SHORT: Dict[str, SrModelMeta] = {m.short_name: m for m in BUILTIN_MODELS}


class SrModelManager:
    """统一管理超分模型目录、元数据查询、索引解析与本地权重可用性检测。"""

    @staticmethod
    def _GetSrModule():
        if not config.CanWaifu2x:
            return None
        try:
            from sr_vulkan import sr_vulkan as sr
            return sr
        except Exception:
            return None

    @staticmethod
    def _IsLikelyModelsDir(path: str) -> bool:
        if not path or not os.path.isdir(path):
            return False
        for sub in KNOWN_MODEL_SUBDIRS:
            if os.path.isdir(os.path.join(path, sub)):
                return True
        return False

    @staticmethod
    def GetEffectiveModelPath() -> str:
        """获取当前生效的超分模型根目录。

        优先级：
        1. 用户在设置中配置的 Setting.Waifu2xModelPath（即使暂未创建也原样返回，避免静默回退掩盖错误路径）
        2. 当前工作目录 / 程序目录 / 数据目录下的 models 文件夹（仅当存在已知模型子目录时自动启用）
        3. 空字符串（表示交由 sr_vulkan 默认包路径查找）
        """
        configured = (Setting.Waifu2xModelPath.value or "").strip()
        if configured:
            return os.path.normpath(configured)

        candidates = [
            os.path.join(os.path.abspath("."), "models"),
        ]
        if sys.argv and sys.argv[0]:
            candidates.append(os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "models"))
        data_dir = Setting.GetDataPath()
        if data_dir:
            candidates.append(os.path.join(os.path.abspath(data_dir), "models"))

        seen = set()
        for candidate in candidates:
            norm = os.path.normpath(candidate)
            if norm in seen:
                continue
            seen.add(norm)
            if SrModelManager._IsLikelyModelsDir(norm):
                return norm
        return ""

    @staticmethod
    def GetDefaultPackageModelPath() -> str:
        try:
            import sr_vulkan
            pkg_file = getattr(sr_vulkan, "__file__", "")
            if pkg_file:
                return os.path.dirname(os.path.abspath(pkg_file))
        except Exception:
            pass
        return ""

    @staticmethod
    def ApplyModelPath(path: Optional[str] = None) -> Tuple[bool, str]:
        """将模型目录应用到 sr_vulkan（启动时应在 initSet 之前调用，运行期修改路径也可调用）。"""
        effective = os.path.normpath(path.strip()) if isinstance(path, str) and path.strip() else ""
        if path is None:
            effective = SrModelManager.GetEffectiveModelPath()
        config.SrModelPath = effective

        sr = SrModelManager._GetSrModule()
        if sr is None or not hasattr(sr, "setModelPath"):
            return False, effective
        try:
            if effective:
                sts = sr.setModelPath(effective)
            else:
                sts = sr.setModelPath()
            Log.Info("Set sr_vulkan model path: '{}' -> sts={}".format(effective or "<default>", sts))
            return sts == 0, effective
        except Exception as es:
            Log.Error(es)
            return False, effective

    @staticmethod
    def NormalizeModelName(model_name: str) -> Tuple[str, bool]:
        """规范化模型名称，返回 (不含 _TTA 的标准 MODEL_* 名, 是否为 TTA)。"""
        if not model_name:
            return "", False
        raw = str(model_name).strip()
        upper = raw.upper()
        is_tta = upper.endswith("_TTA")
        if is_tta:
            upper = upper[:-4]
        if upper.startswith("MODEL_"):
            return upper, is_tta
        if upper in _BUILTIN_BY_SHORT:
            return "MODEL_" + upper, is_tta
        return raw[:-4] if is_tta else raw, is_tta

    @staticmethod
    def GetAllModels() -> List[SrModelMeta]:
        """返回所有内置模型（并合并 sr.getModelList() 中的最新内置/自定义注册模型）。"""
        live_map: Dict[str, dict] = {}
        live_list: List[dict] = []
        sr = SrModelManager._GetSrModule()
        if sr is not None and hasattr(sr, "getModelList"):
            try:
                live_list = sr.getModelList() or []
                for entry in live_list:
                    name = str(entry.get("name", "")).strip()
                    if name:
                        live_map[name.upper()] = entry
            except Exception as es:
                Log.Warn("sr.getModelList failed: {}".format(es))

        result: List[SrModelMeta] = []
        seen_short = set()
        for meta in BUILTIN_MODELS:
            seen_short.add(meta.short_name.upper())
            live = live_map.get(meta.short_name.upper())
            if live:
                # 同步运行时真实元数据（目录、文件名、引擎、倍率），保留中文文档说明
                result.append(
                    SrModelMeta(
                        enum_name=meta.enum_name,
                        short_name=live.get("name", meta.short_name),
                        display_name=meta.display_name,
                        series=meta.series,
                        series_group=meta.series_group,
                        engine=str(live.get("engine", meta.engine)),
                        scale=int(live.get("scale", meta.scale) or meta.scale),
                        denoise=meta.denoise,
                        speed=meta.speed,
                        release_date=meta.release_date,
                        tags=meta.tags,
                        description=meta.description,
                        model_dir=str(live.get("modelDir", meta.model_dir)),
                        file_name=str(live.get("fileName", meta.file_name)),
                        short_tag=meta.short_tag,
                        recommended=meta.recommended,
                        is_auto_router=meta.is_auto_router,
                        is_builtin=bool(live.get("isBuiltin", True)),
                    )
                )
            else:
                result.append(meta)

        # 补充任何新增内置模型或用户通过 registerModel() 动态注册的自定义模型
        for entry in live_list:
            short = str(entry.get("name", "")).strip()
            if not short or short.upper() in seen_short:
                continue
            seen_short.add(short.upper())
            is_builtin = bool(entry.get("isBuiltin", False))
            engine = str(entry.get("engine", "realesrgan"))
            scale = int(entry.get("scale", 2) or 2)
            enum_name = ("MODEL_" + short.upper()) if is_builtin and not short.upper().startswith("MODEL_") else short
            series = "内置扩展" if is_builtin else "自定义模型"
            result.append(
                SrModelMeta(
                    enum_name=enum_name,
                    short_name=short,
                    display_name=short,
                    series=series,
                    series_group="OpenModelDB / 其他",
                    engine=engine,
                    scale=scale,
                    denoise="Lv.3 中度",
                    speed="C (中等)",
                    release_date="-",
                    tags=("自定义",) if not is_builtin else ("扩展",),
                    description="动态注册的 ncnn 超分模型（{}）".format(entry.get("modelDir") or ""),
                    model_dir=str(entry.get("modelDir", "")),
                    file_name=str(entry.get("fileName", short)),
                    short_tag="扩展" if is_builtin else "自定",
                    recommended=False,
                    is_auto_router=False,
                    is_builtin=is_builtin,
                )
            )
        return result

    @staticmethod
    def GetModelMeta(model_name: str) -> Optional[SrModelMeta]:
        if not model_name:
            return None
        base_enum, _ = SrModelManager.NormalizeModelName(model_name)
        meta = _BUILTIN_BY_ENUM.get(base_enum)
        if meta is not None:
            return meta
        short = base_enum[6:] if base_enum.startswith("MODEL_") else base_enum
        meta = _BUILTIN_BY_SHORT.get(short)
        if meta is not None:
            return meta
        for item in SrModelManager.GetAllModels():
            if item.enum_name.upper() == base_enum.upper() or item.short_name.upper() == short.upper():
                return item
        return None

    @staticmethod
    def GetDisplayName(model_name: str) -> str:
        if not model_name:
            return ""
        base_enum, is_tta = SrModelManager.NormalizeModelName(model_name)
        meta = _BUILTIN_BY_ENUM.get(base_enum)
        if meta is None:
            short = base_enum[6:] if base_enum.startswith("MODEL_") else base_enum
            meta = _BUILTIN_BY_SHORT.get(short)
        if meta is not None:
            return meta.display_name + (" [TTA]" if is_tta else "")
        return str(model_name)

    @staticmethod
    def _CheckWeightPair(base_dir: str, model_dir: str, file_name: str) -> bool:
        if not file_name:
            return False
        if model_dir and os.path.isabs(model_dir):
            full_dir = model_dir
        elif base_dir and model_dir:
            full_dir = os.path.join(base_dir, model_dir)
        elif base_dir:
            full_dir = base_dir
        else:
            full_dir = model_dir
        if not full_dir:
            return False
        param_path = os.path.join(full_dir, file_name + ".param")
        bin_path = os.path.join(full_dir, file_name + ".bin")
        return os.path.isfile(param_path) and os.path.isfile(bin_path)

    @staticmethod
    def _CheckLegacyPackageWeightPair(engine: str, model_dir: str, file_name: str) -> bool:
        """兼容旧版独立 pip 模型包（sr-vulkan-model-waifu2x / realcugan / realesrgan / realsr）。"""
        pkg_dir = SrModelManager.GetDefaultPackageModelPath()
        if not pkg_dir:
            return False
        if SrModelManager._CheckWeightPair(pkg_dir, model_dir, file_name):
            return True
        site_packages = os.path.dirname(pkg_dir)
        legacy_pkg = os.path.join(site_packages, "sr_vulkan_model_" + engine.lower())
        if not os.path.isdir(legacy_pkg):
            return False
        # 旧模型包内路径一般位于 <pkg>/models/<subpath> 或 <pkg>/<modelDir>
        if SrModelManager._CheckWeightPair(legacy_pkg, model_dir, file_name):
            return True
        parts = model_dir.replace("\\", "/").split("/", 1)
        rel_sub = parts[1] if len(parts) > 1 else ""
        legacy_models_dir = os.path.join(legacy_pkg, "models", rel_sub) if rel_sub else os.path.join(legacy_pkg, "models")
        return SrModelManager._CheckWeightPair(legacy_models_dir, "", file_name)

    @staticmethod
    def IsModelFilesAvailable(meta_or_name, base_dir: Optional[str] = None) -> bool:
        meta = meta_or_name if isinstance(meta_or_name, SrModelMeta) else SrModelManager.GetModelMeta(str(meta_or_name))
        if meta is None:
            return False

        effective_dir = SrModelManager.GetEffectiveModelPath() if base_dir is None else base_dir
        if meta.is_auto_router:
            deps = AUTO_ROUTER_DEPS.get(meta.enum_name, ())
            if not deps:
                return False
            return all(SrModelManager.IsModelFilesAvailable(dep, base_dir=effective_dir) for dep in deps)

        if effective_dir:
            return SrModelManager._CheckWeightPair(effective_dir, meta.model_dir, meta.file_name)
        return SrModelManager._CheckLegacyPackageWeightPair(meta.engine, meta.model_dir, meta.file_name)

    @staticmethod
    def CountAvailableModels(base_dir: Optional[str] = None) -> Tuple[int, int]:
        models = SrModelManager.GetAllModels()
        effective_dir = SrModelManager.GetEffectiveModelPath() if base_dir is None else base_dir
        available = sum(1 for m in models if SrModelManager.IsModelFilesAvailable(m, base_dir=effective_dir))
        return available, len(models)

    @staticmethod
    def ResolveModelIndex(model_name: str, tta: bool = False) -> int:
        """将模型名（MODEL_* / 短名 / 带 _TTA 后缀 / 自定义注册名）解析为 sr_vulkan 模型索引。"""
        sr = SrModelManager._GetSrModule()
        if sr is None or not model_name:
            return 0

        base_enum, name_has_tta = SrModelManager.NormalizeModelName(model_name)
        use_tta = bool(tta or name_has_tta)
        target_attr = base_enum + ("_TTA" if use_tta else "")

        idx = getattr(sr, target_attr, None)
        if isinstance(idx, int) and idx > 0:
            return idx
        if use_tta:
            idx = getattr(sr, base_enum, None)
            if isinstance(idx, int) and idx > 0:
                return idx

        if hasattr(sr, "getModelList"):
            short_upper = (base_enum[6:] if base_enum.startswith("MODEL_") else base_enum).upper()
            try:
                for entry in sr.getModelList() or []:
                    entry_name = str(entry.get("name", "")).strip().upper()
                    if entry_name == short_upper or ("MODEL_" + entry_name) == base_enum.upper():
                        if use_tta and isinstance(entry.get("ttaIndex"), int) and entry["ttaIndex"] > 0:
                            return int(entry["ttaIndex"])
                        if isinstance(entry.get("index"), int) and entry["index"] > 0:
                            return int(entry["index"])
            except Exception as es:
                Log.Warn("ResolveModelIndex via getModelList failed: {}".format(es))
        return 0

    @staticmethod
    def GetModelNameByIndex(model_index: int) -> str:
        """根据 sr_vulkan 返回的 modelIndex 反查标准模型名（带 MODEL_ 前缀与 _TTA 后缀）。"""
        if not isinstance(model_index, int) or model_index <= 0:
            return ""
        sr = SrModelManager._GetSrModule()
        if sr is not None:
            if hasattr(sr, "getModelName"):
                try:
                    raw_name = sr.getModelName(model_index)
                    if raw_name:
                        base_enum, is_tta = SrModelManager.NormalizeModelName(str(raw_name))
                        return base_enum + ("_TTA" if is_tta else "")
                except Exception as es:
                    Log.Warn("sr.getModelName({}) failed: {}".format(model_index, es))
            if hasattr(sr, "getModelList"):
                try:
                    for entry in sr.getModelList() or []:
                        short = str(entry.get("name", "")).strip()
                        if not short:
                            continue
                        if entry.get("index") == model_index:
                            base_enum, _ = SrModelManager.NormalizeModelName(short)
                            return base_enum
                        if entry.get("ttaIndex") == model_index:
                            base_enum, _ = SrModelManager.NormalizeModelName(short)
                            return base_enum + "_TTA"
                except Exception as es:
                    Log.Warn("GetModelNameByIndex via getModelList failed: {}".format(es))
        return ""

    @staticmethod
    def ValidateModelForRun(model_name: str, is_cpu_mode: Optional[bool] = None, tta: bool = False) -> Tuple[int, str]:
        """在提交超分任务前校验模型是否可用，返回 (model_index, error_message)。"""
        if not config.CanWaifu2x:
            return 0, "超分模块未就绪"
        model_index = SrModelManager.ResolveModelIndex(model_name, tta=tta)
        if model_index <= 0:
            return 0, "未找到超分模型：{}".format(model_name)

        meta = SrModelManager.GetModelMeta(model_name)
        cpu_mode = (config.Encode == -1) if is_cpu_mode is None else bool(is_cpu_mode)
        if meta is not None:
            if cpu_mode and not meta.supports_cpu:
                return 0, "当前为 CPU 模式，模型 {} 仅支持 Vulkan GPU".format(meta.display_name)
            if not SrModelManager.IsModelFilesAvailable(meta):
                effective = SrModelManager.GetEffectiveModelPath()
                if effective:
                    return 0, "在模型目录中未找到 {} 所需权重文件：{}".format(meta.display_name, effective)
                return 0, "未找到 {} 所需权重文件，请先在「设置 -> 超分设置」中配置超分模型目录".format(meta.display_name)
        return model_index, ""

    @staticmethod
    def SetModelButtonText(button, model_name: str, fallback_width: int = 180):
        """在窄按钮上显示自动省略的模型名，防止长名称撑开侧栏/工具栏，同时保留完整枚举在 toolTip。"""
        from PySide6.QtCore import QEvent, QObject, Qt

        full_display = SrModelManager.GetDisplayName(model_name)
        button.setProperty("_srFullDisplayText", full_display)
        button.setToolTip(model_name or "")

        def _apply_elide():
            text = button.property("_srFullDisplayText") or ""
            cur_w = button.width()
            max_w = button.maximumWidth()
            if cur_w > 40:
                target_w = cur_w
            elif 0 < max_w < 10000:
                target_w = max_w
            else:
                target_w = fallback_width
            avail_w = max(60, target_w - 22)
            elided = button.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, avail_w)
            if button.text() != elided:
                button.setText(elided)

        helper = getattr(button, "_srElideFilter", None)
        if helper is None:
            class _ElideButtonFilter(QObject):
                def eventFilter(self, watched, event):
                    if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.FontChange):
                        _apply_elide()
                    return False

            helper = _ElideButtonFilter(button)
            button._srElideFilter = helper
            button.installEventFilter(helper)
        _apply_elide()
