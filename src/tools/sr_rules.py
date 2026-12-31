# -*- coding: utf-8 -*-
"""智能超分规则引擎（方案 A：分辨率倍率阶梯 + 标签模型优先级表）。

提供：
- 分辨率档位 -> 倍率/跳过判定（支持短边/长边、条漫长宽比保护、最大输出分辨率/像素防爆护栏）
- 漫画分类（categories）+ 标签（tags）合并后的忽略大小写、简繁归一匹配
- 规则优先级匹配（自上而下首条命中，支持单独跳过、可选 2x/4x 独立模型、末行默认兜底）
- 模型权重缺失自动降级至默认模型
- 看图与下载规则各自独立的 JSON 持久化
"""

from dataclasses import dataclass, field
import json
from typing import Any, Dict, Iterable, List, Optional, Tuple

from config.setting import Setting
from tools.log import Log


DEFAULT_COSPLAY_MODEL = "MODEL_NOMOS8K_SPAN_OTF_MEDIUM_UP4X"
DEFAULT_COLOR_MODEL = "MODEL_ILLUSTRATIONJANAI_V3DENOISE_SPAN_S_UP2X"
DEFAULT_FALLBACK_MODEL = "MODEL_REALCUGAN_PRO_UP2X_CONSERVATIVE"
LEGACY_EMERGENCY_FALLBACK_MODEL = "MODEL_WAIFU2X_ANIME_UP2X_DENOISE3X"
DEFAULT_LOOK_MAX_INPUT_DIM = 4000
DEFAULT_LOOK_OUTPUT_FORMAT = "jpg"
DEFAULT_LOOK_JPG_QUALITY = 92

DEFAULT_DOWN_COSPLAY_MODEL = "MODEL_NOMOS_WEBPHOTO_ESRGAN_UP4X"
DEFAULT_DOWN_COLOR_MODEL_2X = "MODEL_ILLUSTRATIONJANAI_V1_ESRGAN_UP2X"
DEFAULT_DOWN_COLOR_MODEL_4X = "MODEL_ILLUSTRATIONJANAI_V1_ESRGAN_UP4X"
DEFAULT_DOWN_FALLBACK_MODEL = "MODEL_REALCUGAN_PRO_UP2X_DENOISE3X"
DEFAULT_DOWN_MAX_INPUT_DIM = 0
DEFAULT_DOWN_OUTPUT_FORMAT = ""
LOOK_OUTPUT_FORMATS = ("", "jpg", "png", "webp")


@dataclass
class SrScaleTier:
    max_dim: int
    scale: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "max_dim": int(self.max_dim),
            "scale": round(float(self.scale), 2),
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> Optional["SrScaleTier"]:
        if not isinstance(raw, dict):
            return None
        try:
            max_dim = int(raw.get("max_dim", 0))
            scale = float(raw.get("scale", 0.0))
        except (TypeError, ValueError):
            return None
        if max_dim <= 0 or scale < 0:
            return None
        return cls(max_dim=max_dim, scale=round(scale, 2))


@dataclass
class SrTagRule:
    name: str
    tags: List[str] = field(default_factory=list)
    action: str = "sr"  # "sr" | "skip"
    model_2x: str = ""
    model_4x: str = ""
    enabled: bool = True
    is_default: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": str(self.name or ""),
            "tags": [str(t).strip() for t in (self.tags or []) if str(t).strip()],
            "action": "skip" if self.action == "skip" else "sr",
            "model_2x": str(self.model_2x or ""),
            "model_4x": str(self.model_4x or ""),
            "enabled": bool(self.enabled),
            "is_default": bool(self.is_default),
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> Optional["SrTagRule"]:
        if not isinstance(raw, dict):
            return None
        tags_raw = raw.get("tags", [])
        if isinstance(tags_raw, str):
            tags = [t.strip() for t in _split_tag_string(tags_raw) if t.strip()]
        elif isinstance(tags_raw, (list, tuple)):
            tags = [str(t).strip() for t in tags_raw if str(t).strip()]
        else:
            tags = []
        action = "skip" if str(raw.get("action", "sr")).strip().lower() == "skip" else "sr"
        return cls(
            name=str(raw.get("name", "") or "").strip(),
            tags=tags,
            action=action,
            model_2x=str(raw.get("model_2x", "") or "").strip(),
            model_4x=str(raw.get("model_4x", "") or "").strip(),
            enabled=bool(raw.get("enabled", True)),
            is_default=bool(raw.get("is_default", False)),
        )


@dataclass
class SrRuleConfig:
    dim_mode: str = "min"  # "min" (短边) | "max" (长边)
    scale_tiers: List[SrScaleTier] = field(default_factory=list)
    max_input_dim: int = 0
    max_output_dim: int = 8192
    max_output_pixels: int = 64000000
    strip_aspect_ratio: float = 3.0
    strip_max_scale: float = 2.0
    output_format: str = ""  # look 场景生效: "jpg" | "png" | "webp" | "" (跟随原图)
    tag_rules: List[SrTagRule] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": 1,
            "dim_mode": "max" if self.dim_mode == "max" else "min",
            "scale_tiers": [t.to_dict() for t in self.scale_tiers],
            "max_input_dim": max(0, int(self.max_input_dim)),
            "max_output_dim": max(0, int(self.max_output_dim)),
            "max_output_pixels": max(0, int(self.max_output_pixels)),
            "strip_aspect_ratio": max(0.0, round(float(self.strip_aspect_ratio), 2)),
            "strip_max_scale": max(0.0, round(float(self.strip_max_scale), 2)),
            "output_format": str(self.output_format or ""),
            "tag_rules": [r.to_dict() for r in self.tag_rules],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"))

    @classmethod
    def from_dict(cls, raw: Dict[str, Any], scene: str = "look") -> "SrRuleConfig":
        if not isinstance(raw, dict):
            return SrRuleEngine.DefaultConfig(scene)
        dim_mode = "max" if str(raw.get("dim_mode", "min")).strip().lower() == "max" else "min"
        tiers: List[SrScaleTier] = []
        for item in raw.get("scale_tiers", []) or []:
            parsed = SrScaleTier.from_dict(item)
            if parsed is not None:
                tiers.append(parsed)
        if not tiers:
            tiers = SrRuleEngine.DefaultScaleTiers()

        rules: List[SrTagRule] = []
        for item in raw.get("tag_rules", []) or []:
            parsed_rule = SrTagRule.from_dict(item)
            if parsed_rule is not None:
                rules.append(parsed_rule)
        if not rules:
            rules = SrRuleEngine.DefaultTagRules(scene)

        default_max_input = SrRuleEngine.DefaultMaxInputDim(scene)
        try:
            max_input_dim = max(0, int(raw.get("max_input_dim", default_max_input)))
        except (TypeError, ValueError):
            max_input_dim = default_max_input
        try:
            max_output_dim = max(0, int(raw.get("max_output_dim", 8192)))
        except (TypeError, ValueError):
            max_output_dim = 8192
        try:
            max_output_pixels = max(0, int(raw.get("max_output_pixels", 64000000)))
        except (TypeError, ValueError):
            max_output_pixels = 64000000
        try:
            strip_aspect_ratio = max(0.0, float(raw.get("strip_aspect_ratio", 3.0)))
        except (TypeError, ValueError):
            strip_aspect_ratio = 3.0
        try:
            strip_max_scale = max(0.0, float(raw.get("strip_max_scale", 2.0)))
        except (TypeError, ValueError):
            strip_max_scale = 2.0

        default_output_format = SrRuleEngine.DefaultOutputFormat(scene)
        raw_output_format = raw.get("output_format", default_output_format)
        output_format = SrRuleEngine.NormalizeOutputFormat(raw_output_format, scene=scene)

        cfg = cls(
            dim_mode=dim_mode,
            scale_tiers=tiers,
            max_input_dim=max_input_dim,
            max_output_dim=max_output_dim,
            max_output_pixels=max_output_pixels,
            strip_aspect_ratio=strip_aspect_ratio,
            strip_max_scale=strip_max_scale,
            output_format=output_format,
            tag_rules=rules,
        )
        return SrRuleEngine.NormalizeConfig(cfg, scene=scene)


@dataclass
class SrRuleMatch:
    should_sr: bool
    scale: float
    model_name: str
    rule_name: str
    reason: str
    fallback_used: bool = False
    matched_tag: str = ""
    output_format: str = ""


def _split_tag_string(text: str) -> List[str]:
    if not text:
        return []
    s = str(text)
    for sep in ("，", "、", ";", "；", "/", "|", "\n"):
        s = s.replace(sep, ",")
    return [part.strip() for part in s.split(",") if part.strip()]


class SrRuleEngine:
    _zh_converter = None
    _zh_converter_init = False
    _config_cache: Dict[str, Tuple[str, SrRuleConfig]] = {}
    _warned_missing_models: set = set()

    @classmethod
    def _GetZhHansConverter(cls):
        if not cls._zh_converter_init:
            cls._zh_converter_init = True
            try:
                from tools.langconv import Converter
                cls._zh_converter = Converter("zh-hans")
            except Exception:
                cls._zh_converter = None
        return cls._zh_converter

    @classmethod
    def NormalizeText(cls, text: str) -> str:
        if not text:
            return ""
        s = str(text).strip()
        if not s:
            return ""
        conv = cls._GetZhHansConverter()
        if conv is not None:
            try:
                s = conv.convert(s)
            except Exception:
                pass
        return s.lower()

    @classmethod
    def ExtractNormalizedTags(cls, categories=None, tags=None) -> List[str]:
        tokens: List[str] = []
        seen = set()

        def _collect(src):
            if not src:
                return
            if isinstance(src, str):
                items = _split_tag_string(src)
            elif isinstance(src, (list, tuple, set)):
                items = []
                for item in src:
                    if isinstance(item, str):
                        items.extend(_split_tag_string(item))
                    elif item is not None:
                        items.append(str(item))
            else:
                items = [str(src)]
            for raw in items:
                norm = cls.NormalizeText(raw)
                if norm and norm not in seen:
                    seen.add(norm)
                    tokens.append(norm)

        _collect(categories)
        _collect(tags)
        return tokens

    @staticmethod
    def DefaultScaleTiers() -> List[SrScaleTier]:
        return [
            SrScaleTier(max_dim=900, scale=4.0),
            SrScaleTier(max_dim=4000, scale=2.0),
        ]

    @staticmethod
    def DefaultFallbackModel(scene: str = "look") -> str:
        return DEFAULT_DOWN_FALLBACK_MODEL if scene == "download" else DEFAULT_FALLBACK_MODEL

    @staticmethod
    def DefaultMaxInputDim(scene: str = "look") -> int:
        return DEFAULT_DOWN_MAX_INPUT_DIM if scene == "download" else DEFAULT_LOOK_MAX_INPUT_DIM

    @staticmethod
    def DefaultOutputFormat(scene: str = "look") -> str:
        return DEFAULT_DOWN_OUTPUT_FORMAT if scene == "download" else DEFAULT_LOOK_OUTPUT_FORMAT

    @staticmethod
    def NormalizeOutputFormat(fmt: Any, scene: str = "look") -> str:
        if scene == "download":
            return ""
        if fmt is None:
            return DEFAULT_LOOK_OUTPUT_FORMAT
        norm = str(fmt).strip().lower().lstrip(".")
        if norm == "jpeg":
            norm = "jpg"
        if norm in LOOK_OUTPUT_FORMATS:
            return norm
        return DEFAULT_LOOK_OUTPUT_FORMAT

    @staticmethod
    def DefaultTagRules(scene: str = "look") -> List[SrTagRule]:
        if scene == "download":
            return [
                SrTagRule(
                    name="Cosplay",
                    tags=["Cosplay", "写真"],
                    action="sr",
                    model_2x=DEFAULT_DOWN_COSPLAY_MODEL,
                    model_4x="",
                    enabled=True,
                    is_default=False,
                ),
                SrTagRule(
                    name="全彩",
                    tags=["全彩", "CG杂图", "全彩汉化", "AI绘图"],
                    action="sr",
                    model_2x=DEFAULT_DOWN_COLOR_MODEL_2X,
                    model_4x=DEFAULT_DOWN_COLOR_MODEL_4X,
                    enabled=True,
                    is_default=False,
                ),
                SrTagRule(
                    name="默认（其他）",
                    tags=[],
                    action="sr",
                    model_2x=DEFAULT_DOWN_FALLBACK_MODEL,
                    model_4x="",
                    enabled=True,
                    is_default=True,
                ),
            ]
        return [
            SrTagRule(
                name="Cosplay",
                tags=["Cosplay", "写真"],
                action="sr",
                model_2x=DEFAULT_COSPLAY_MODEL,
                model_4x="",
                enabled=True,
                is_default=False,
            ),
            SrTagRule(
                name="全彩",
                tags=["全彩", "CG杂图", "全彩汉化", "AI绘图"],
                action="sr",
                model_2x=DEFAULT_COLOR_MODEL,
                model_4x="",
                enabled=True,
                is_default=False,
            ),
            SrTagRule(
                name="默认（其他）",
                tags=[],
                action="sr",
                model_2x=DEFAULT_FALLBACK_MODEL,
                model_4x="",
                enabled=True,
                is_default=True,
            ),
        ]

    @classmethod
    def DefaultConfig(cls, scene: str = "look") -> SrRuleConfig:
        return SrRuleConfig(
            dim_mode="min",
            scale_tiers=cls.DefaultScaleTiers(),
            max_input_dim=cls.DefaultMaxInputDim(scene),
            max_output_dim=8192,
            max_output_pixels=64000000,
            strip_aspect_ratio=3.0,
            strip_max_scale=2.0,
            output_format=cls.DefaultOutputFormat(scene),
            tag_rules=cls.DefaultTagRules(scene),
        )

    @classmethod
    def NormalizeConfig(cls, cfg: SrRuleConfig, scene: str = "look") -> SrRuleConfig:
        # 分辨率档位按 max_dim 升序排列并去重
        tier_map: Dict[int, SrScaleTier] = {}
        for t in cfg.scale_tiers or []:
            if t.max_dim > 0 and t.scale >= 0:
                tier_map[int(t.max_dim)] = SrScaleTier(max_dim=int(t.max_dim), scale=round(float(t.scale), 2))
        if not tier_map:
            for t in cls.DefaultScaleTiers():
                tier_map[t.max_dim] = t
        cfg.scale_tiers = [tier_map[k] for k in sorted(tier_map.keys())]

        # 保证有且仅有一条默认兜底规则且位于末尾
        fallback_model = cls.DefaultFallbackModel(scene)
        non_defaults: List[SrTagRule] = []
        default_rule: Optional[SrTagRule] = None
        for r in cfg.tag_rules or []:
            if r.is_default:
                if default_rule is None:
                    default_rule = SrTagRule(
                        name=r.name or "默认（其他）",
                        tags=[],
                        action=r.action,
                        model_2x=r.model_2x or fallback_model,
                        model_4x=r.model_4x,
                        enabled=True,
                        is_default=True,
                    )
            else:
                non_defaults.append(SrTagRule(
                    name=r.name or (",".join(r.tags[:2]) if r.tags else "规则"),
                    tags=[t.strip() for t in (r.tags or []) if t.strip()],
                    action="skip" if r.action == "skip" else "sr",
                    model_2x=r.model_2x,
                    model_4x=r.model_4x,
                    enabled=bool(r.enabled),
                    is_default=False,
                ))
        if default_rule is None:
            default_rule = cls.DefaultTagRules(scene)[-1]
        cfg.tag_rules = non_defaults + [default_rule]
        cfg.dim_mode = "max" if cfg.dim_mode == "max" else "min"
        cfg.max_input_dim = max(0, int(cfg.max_input_dim))
        cfg.max_output_dim = max(0, int(cfg.max_output_dim))
        cfg.max_output_pixels = max(0, int(cfg.max_output_pixels))
        cfg.strip_aspect_ratio = max(0.0, round(float(cfg.strip_aspect_ratio), 2))
        cfg.strip_max_scale = max(0.0, round(float(cfg.strip_max_scale), 2))
        cfg.output_format = cls.NormalizeOutputFormat(cfg.output_format, scene=scene)
        return cfg

    @classmethod
    def Deserialize(cls, raw_value: Any, scene: str = "look") -> SrRuleConfig:
        if isinstance(raw_value, list):
            raw_value = ",".join(str(x) for x in raw_value)
        if not raw_value or not isinstance(raw_value, str):
            return cls.DefaultConfig(scene)
        s = raw_value.strip()
        if not s:
            return cls.DefaultConfig(scene)
        try:
            data = json.loads(s)
            return SrRuleConfig.from_dict(data, scene=scene)
        except Exception as ex:
            Log.Warn("解析超分规则失败，已回退默认规则：{}".format(ex))
            return cls.DefaultConfig(scene)

    @classmethod
    def GetRawSetting(cls, scene: str = "look"):
        if scene == "download":
            return Setting.DownloadSrRules
        return Setting.LookSrRules

    @classmethod
    def LoadConfig(cls, scene: str = "look") -> SrRuleConfig:
        setting_item = cls.GetRawSetting(scene)
        raw = setting_item.value
        if isinstance(raw, list):
            raw_str = ",".join(str(x) for x in raw)
        else:
            raw_str = str(raw or "")
        cache_key = "{}:{}".format(scene, setting_item.name or scene)
        cached = cls._config_cache.get(cache_key)
        if cached is not None and cached[0] == raw_str:
            return cached[1]
        cfg = cls.Deserialize(raw_str, scene=scene)
        cls._config_cache[cache_key] = (raw_str, cfg)
        return cfg

    @classmethod
    def SaveConfig(cls, cfg: SrRuleConfig, scene: str = "look") -> str:
        normalized = cls.NormalizeConfig(cfg, scene=scene)
        payload = normalized.to_json()
        target = Setting.DownloadSrRules if scene == "download" else Setting.LookSrRules
        target.SetValue(payload)
        cls._config_cache.clear()
        return payload

    @classmethod
    def ClearCache(cls):
        cls._config_cache.clear()
        cls._warned_missing_models.clear()

    @classmethod
    def FormatSummary(cls, cfg: Optional[SrRuleConfig] = None, scene: str = "look") -> str:
        from tools.sr_models import SrModelManager
        if cfg is None:
            cfg = cls.LoadConfig(scene)
        dim_label = "长边" if cfg.dim_mode == "max" else "短边"
        tier_parts = []
        for t in cfg.scale_tiers:
            if t.scale > 0:
                tier_parts.append("<{}p→{:g}x".format(t.max_dim, t.scale))
            else:
                tier_parts.append("<{}p→跳过".format(t.max_dim))
        if cfg.scale_tiers:
            tier_parts.append("≥{}p→跳过".format(cfg.scale_tiers[-1].max_dim))
        tier_text = "{}：{}".format(dim_label, " / ".join(tier_parts))
        if cfg.max_input_dim > 0:
            tier_text = "原图≤{}p；{}".format(cfg.max_input_dim, tier_text)
        if scene == "look":
            fmt_label = cfg.output_format.upper() if cfg.output_format else "跟随原图"
            tier_text = "{}；格式：{}".format(tier_text, fmt_label)

        rule_parts = []
        for r in cfg.tag_rules:
            if not r.enabled and not r.is_default:
                continue
            label = r.name or ("默认" if r.is_default else ",".join(r.tags[:2]))
            if r.action == "skip":
                rule_parts.append("{}→跳过".format(label))
            else:
                disp = SrModelManager.GetDisplayName(r.model_2x) or r.model_2x or "-"
                if r.model_4x and r.model_4x != r.model_2x:
                    disp4 = SrModelManager.GetDisplayName(r.model_4x) or r.model_4x
                    rule_parts.append("{}→{}(2x)/{}(4x)".format(label, disp, disp4))
                else:
                    rule_parts.append("{}→{}".format(label, disp))
        return "{}；模型：{}".format(tier_text, "，".join(rule_parts))

    @classmethod
    def _MatchTagRule(cls, cfg: SrRuleConfig, norm_tags: List[str]) -> Tuple[SrTagRule, str]:
        default_rule = None
        for r in cfg.tag_rules:
            if r.is_default:
                default_rule = r
                continue
            if not r.enabled or not r.tags:
                continue
            for kw in r.tags:
                norm_kw = cls.NormalizeText(kw)
                if not norm_kw:
                    continue
                for token in norm_tags:
                    if norm_kw == token or norm_kw in token:
                        return r, kw
        if default_rule is not None:
            return default_rule, ""
        return cls.DefaultTagRules()[-1], ""

    @staticmethod
    def _FitsOutputGuard(w: int, h: int, scale: float, max_dim: int, max_pixels: int) -> bool:
        if w <= 0 or h <= 0 or scale <= 0:
            return True
        out_w = w * scale
        out_h = h * scale
        if max_dim > 0 and max(out_w, out_h) > max_dim:
            return False
        if max_pixels > 0 and (out_w * out_h) > max_pixels:
            return False
        return True

    @classmethod
    def _PickAvailableModel(
        cls,
        primary: str,
        secondary: str,
        default_model: str,
        fallback_model: str,
        check_availability: bool,
    ) -> Tuple[str, bool]:
        candidates = []
        for m in (
            primary,
            secondary,
            default_model,
            fallback_model,
            DEFAULT_FALLBACK_MODEL,
            LEGACY_EMERGENCY_FALLBACK_MODEL,
        ):
            if m and m not in candidates:
                candidates.append(m)
        if not candidates:
            return "", False
        if not check_availability:
            return candidates[0], False

        from tools.sr_models import SrModelManager
        for idx, name in enumerate(candidates):
            model_idx, err = SrModelManager.ValidateModelForRun(name)
            if not err and model_idx > 0:
                if idx > 0 and candidates[0] not in cls._warned_missing_models:
                    cls._warned_missing_models.add(candidates[0])
                    Log.Warn("超分规则模型不可用（{}），已自动降级为 {}".format(candidates[0], name))
                return name, (idx > 0)
        return candidates[0], False

    @classmethod
    def Evaluate(
        cls,
        w: int,
        h: int,
        categories=None,
        tags=None,
        config_obj: Optional[SrRuleConfig] = None,
        scene: str = "look",
        check_availability: bool = True,
        fallback_model: str = "",
    ) -> SrRuleMatch:
        cfg = cls.NormalizeConfig(config_obj, scene=scene) if config_obj is not None else cls.LoadConfig(scene)
        norm_tags = cls.ExtractNormalizedTags(categories, tags)
        rule, matched_tag = cls._MatchTagRule(cfg, norm_tags)
        rule_name = rule.name or ("默认（其他）" if rule.is_default else "规则")

        if rule.action == "skip":
            tag_hint = "（标签：{}）".format(matched_tag) if matched_tag else ""
            return SrRuleMatch(
                should_sr=False,
                scale=0.0,
                model_name="",
                rule_name=rule_name,
                reason="命中「{}」{} → 跳过超分".format(rule_name, tag_hint),
                matched_tag=matched_tag,
            )

        notes: List[str] = []
        dim_label = "长边" if cfg.dim_mode == "max" else "短边"

        # 0. 原图分辨率上限判定（小于等于该值才进行转换，超过跳过）
        if w > 0 and h > 0 and cfg.max_input_dim > 0:
            in_max = max(w, h)
            if in_max > cfg.max_input_dim:
                return SrRuleMatch(
                    should_sr=False,
                    scale=0.0,
                    model_name="",
                    rule_name=rule_name,
                    reason="原图最大边 {}p > {}p → 跳过超分".format(in_max, cfg.max_input_dim),
                    matched_tag=matched_tag,
                )

        # 1. 分辨率阶梯判定
        if w > 0 and h > 0:
            dim = max(w, h) if cfg.dim_mode == "max" else min(w, h)
            matched_tier: Optional[SrScaleTier] = None
            for tier in cfg.scale_tiers:
                if dim < tier.max_dim:
                    matched_tier = tier
                    break
            if matched_tier is None:
                top_dim = cfg.scale_tiers[-1].max_dim if cfg.scale_tiers else 0
                return SrRuleMatch(
                    should_sr=False,
                    scale=0.0,
                    model_name="",
                    rule_name=rule_name,
                    reason="{}{}p ≥ {}p → 跳过超分".format(dim_label, dim, top_dim),
                    matched_tag=matched_tag,
                )
            if matched_tier.scale <= 0:
                return SrRuleMatch(
                    should_sr=False,
                    scale=0.0,
                    model_name="",
                    rule_name=rule_name,
                    reason="{}{}p < {}p → 跳过超分".format(dim_label, dim, matched_tier.max_dim),
                    matched_tag=matched_tag,
                )
            scale = float(matched_tier.scale)
            notes.append("{}{}p < {}p → {:g}x".format(dim_label, dim, matched_tier.max_dim, scale))
        else:
            # 尺寸未知时取第一个正倍率档位作为兜底
            pos_tier = next((t for t in cfg.scale_tiers if t.scale > 0), None)
            scale = float(pos_tier.scale) if pos_tier else 2.0
            notes.append("尺寸未知 → 默认 {:g}x".format(scale))

        # 2. 条漫长宽比保护
        if w > 0 and h > 0 and cfg.strip_aspect_ratio > 0:
            aspect = max(w, h) / float(max(1, min(w, h)))
            if aspect >= cfg.strip_aspect_ratio:
                if cfg.strip_max_scale <= 0:
                    return SrRuleMatch(
                        should_sr=False,
                        scale=0.0,
                        model_name="",
                        rule_name=rule_name,
                        reason="条漫比例 {:.1f} ≥ {:.1f} → 跳过超分".format(aspect, cfg.strip_aspect_ratio),
                        matched_tag=matched_tag,
                    )
                if scale > cfg.strip_max_scale:
                    scale = float(cfg.strip_max_scale)
                    notes.append("条漫保护限制为 {:g}x".format(scale))

        # 3. 输出最大边长 / 总像素防爆护栏
        if w > 0 and h > 0 and (cfg.max_output_dim > 0 or cfg.max_output_pixels > 0):
            if not cls._FitsOutputGuard(w, h, scale, cfg.max_output_dim, cfg.max_output_pixels):
                # 仅在高于 1x 时尝试降档；如果原档位本身就是 1x 则尝试 1x，否则降到不低于 1.5x，再不行就跳过
                candidates = [s for s in (4.0, 3.0, 2.0, 1.5) if s < scale]
                if scale <= 1.0:
                    candidates = [1.0]
                picked = 0.0
                for cand in candidates:
                    if cls._FitsOutputGuard(w, h, cand, cfg.max_output_dim, cfg.max_output_pixels):
                        picked = cand
                        break
                if picked <= 0.0:
                    return SrRuleMatch(
                        should_sr=False,
                        scale=0.0,
                        model_name="",
                        rule_name=rule_name,
                        reason="输出超安全上限（{}×{}）→ 跳过超分".format(w, h),
                        matched_tag=matched_tag,
                    )
                notes.append("安全上限降档 {:g}x→{:g}x".format(scale, picked))
                scale = picked

        # 4. 选择模型（scale > 2.0 时优先使用 model_4x，未填则共用 model_2x）
        if scale > 2.0 and rule.model_4x:
            primary = rule.model_4x
            secondary = rule.model_2x
        else:
            primary = rule.model_2x or rule.model_4x
            secondary = rule.model_4x if primary == rule.model_2x else rule.model_2x

        default_rule = next((r for r in cfg.tag_rules if r.is_default), None)
        default_model = (default_rule.model_2x if default_rule else "") or cls.DefaultFallbackModel(scene)
        if not fallback_model:
            fallback_model = cls.DefaultFallbackModel(scene)

        chosen, fallback_used = cls._PickAvailableModel(
            primary=primary,
            secondary=secondary,
            default_model=default_model,
            fallback_model=fallback_model,
            check_availability=check_availability,
        )

        tag_part = "命中「{}」{}".format(rule_name, "（{}）".format(matched_tag) if matched_tag else "")
        notes.append(tag_part)
        if fallback_used:
            notes.append("权重缺失已自动降级")

        return SrRuleMatch(
            should_sr=bool(chosen),
            scale=round(float(scale), 2),
            model_name=chosen,
            rule_name=rule_name,
            reason="；".join(notes),
            fallback_used=fallback_used,
            matched_tag=matched_tag,
            output_format=cfg.output_format if chosen else "",
        )
