import hashlib
import hmac
import io
import json
import os
import re
import threading
import time
import uuid
import ipaddress
from datetime import timezone, timedelta, datetime
from hashlib import sha256
from urllib.parse import quote

from config import config
from config.setting import Setting
from tools.log import Log
from view.read.read_perf_probe import timed


class CTime(object):
    def __init__(self):
        self._t1 = time.time()

    def Refresh(self, clsName, des='', checkTime=100):
        t2 = time.time()
        diff = int((t2 - self._t1) * 1000)
        if diff >= checkTime:
            text = 'CTime2 consume:{} ms, {}.{}'.format(diff, clsName, des)
            Log.Warn(text)
        self._t1 = t2
        return diff


def time_me(fn):
    def _wrapper(*args, **kwargs):
        start = time.time()
        rt = fn(*args, **kwargs)
        diff = int((time.time() - start) * 1000)
        if diff >= 50:
            clsName = args[0]
            strLog = 'time_me consume,{} ms, {}.{}'.format(diff, clsName, fn.__name__)
            Log.Warn(strLog)
        return rt

    return _wrapper


class ToolUtil(object):
    AllUseFormat = [".jpg", ".png", ".gif", ".webp", ".bmp", ".apng", ".jpeg", ".jxl", ".avif"]
    AllFormatStr = [v.replace(".", "") for v in AllUseFormat]
    SrNeedConvertFormat = ["avif"]                       # sr_vulkan 导入不支持，超分前需转 PNG
    QtNeedConvertFormat = ["jxl", "avif"]                # Qt 不原生支持，显示前需转 PNG
    SrExportAnimaFormat = ["webp", "apng", "jxl"]        # sr_vulkan 原生支持动图导出
    SrExportFormat = ["bmp", "png", "jpg", "apng", "webp", "jxl"]  # sr_vulkan 原生支持导出
    AnimaFormat = ["gif", "webp", "apng"]                # Pillow save_all 支持的动图导出
    NeedConvertFormat = QtNeedConvertFormat

    @staticmethod
    def DictToUrl(paramDict):
        assert isinstance(paramDict, dict)
        data = ''
        for k, v in paramDict.items():
            data += quote(str(k)) + '=' + quote(str(v))
            data += '&'
        return data.strip('&')

    @classmethod
    def GetHeader(cls, _url: str, method: str) -> dict:
        now = str(int(time.time()))
        nonce = str(uuid.uuid1()).replace("-", "")
        # nonce = "c74f6b365c8411eb97cf3c7c3f156854"

        datas = [
            config.Url, _url.replace(config.Url, ""),
            now,
            nonce,
            method,
            config.ApiKey,
            config.Version,
            config.BuildVersion
        ]
        _src = ToolUtil.__ConFromNative(datas)
        _key = ToolUtil.__SigFromNative()
        signature = ToolUtil.HashKey(_src, _key)

        header = {
            "api-key": config.ApiKey,
            "accept": config.Accept,
            "app-channel": config.AppChannel,
            "time": now,
            "app-uuid": config.Uuid,
            "nonce": nonce,
            "signature": signature,
            "app-version": config.Version,
            "image-quality": config.ImageQuality,
            "app-platform": config.Platform,
            "app-build-version": config.BuildVersion,
            "user-agent": config.Agent,
        }
        if method.lower() in ["post", "put"]:
            header["Content-Type"] = "application/json; charset=UTF-8"

        return header

    @staticmethod
    def GetDownImgHeader():
        header = {
            # "user-agent": config.Agent,
        }
        return header

    @staticmethod
    def GetNewChatHeader():
        header = {
            "user-agent": "Dart/2.19 (dart:io)",
            "accept-encoding": "gzip",
            "api-version": "1.0.3",
            "content-type": "application/json; charset=UTF-8",
        }
        return header

    @staticmethod
    def __ConFromNative(datas):
        # 以下是IDA PRO反编译的混淆代码
        key = ""

        # v6 = datas[0]
        v37 = str(datas[1])
        v7 = str(datas[2])
        v35 = str(datas[3])
        v36 = str(datas[4])
        v8 = str(datas[5])
        # v9 = datas[6]
        # v10 = datas[7]
        # v33 = v9
        # v34 = v6

        key += v37
        key += v7
        key += v35
        key += v36
        key += v8
        return key

    @staticmethod
    def __SigFromNative():
        return '~d}$Q7$eIni=V)9\\RK/P.RM4;9[7|@/CA}b~OW!3?EV`:<>M7pddUBL5n|0/*Cn'
        # 以下是IDA PRO反编译的混淆代码
        key = "~*}$#,$-\").=$)\",,#/-.'%(;$[,|@/&(#\"~%*!-?*\"-:*!!*,$\"%.&'*|%/*,*"
        key = list(key)
        # v5 = int[] 32bit
        # BYTE1(v5[0]) = 100;
        key[1] = chr(100)
        # LOWORD(v5[1]) = 14161;
        key[4:6] = list((14161).to_bytes(2, 'little').decode("utf-8"))
        # *(int *)((char *)&v5[1] + 3) = 1768835429;
        key[7:11] = list((1768835429).to_bytes(4, 'little').decode("utf-8"))
        # LOBYTE(v5[3]) = 86;
        key[12] = chr(86)
        # HIBYTE(v5[4]) = 80;
        key[20 - 1] = chr(80)
        # qmemcpy((char *)&v5[5] + 1, "RM4", 3);
        key[20 + 1:20 + 1 + 3] = list("RM4")
        # qmemcpy((char *)&v5[7] + 3, "CA}b", sizeof(int));
        key[28 + 3:28 + 3 + 4] = list("CA}b")
        # LOWORD(v5[9]) = 22351;
        key[36:38] = list((22351).to_bytes(2, 'little').decode("utf-8"))
        # qmemcpy((char *)&v5[10] + 1, "EV`", 3);
        key[40 + 1:40 + 1 + 3] = list("EV`")
        # qmemcpy((char *)&v5[11] + 1, "<>M7pddUBL5n", 12);
        key[44 + 1:44 + 1 + 12] = list("<>M7pddUBL5n")
        # *(_WORD *)((char *)&v5[15] + 1) = 28227;
        key[60 + 1:63] = list((28227).to_bytes(2, 'little').decode("utf-8"))
        # qmemcpy((char *)&v5[3] + 2, "9\\RK", sizeof(int))
        key[12 + 2:12 + 2 + 4] = list("9\\RK")
        # BYTE1(v5[6]) = 57;
        key[24 + 1] = chr(57)
        # HIBYTE(v5[6]) = 55;
        key[28 - 1] = chr(55)
        # HIBYTE(v5[9]) = 51;
        key[40 - 1] = chr(51)
        # BYTE2(v5[14]) = 48;
        key[56 + 2] = chr(48)
        return "".join(key)

    @staticmethod
    def HashKey(src, key):
        appsecret = key.encode('utf-8')  # 秘钥
        data = src.lower().encode('utf-8')  # 数据
        signature = hmac.new(appsecret, data, digestmod=sha256).hexdigest()
        return signature

    @staticmethod
    def ParseFromData(desc, src):
        try:
            if not src:
                return
            if isinstance(src, str):
                src = json.loads(src)
            for k, v in src.items():
                setattr(desc, k, v)
        except Exception as es:
            Log.Error(src)

    @staticmethod
    def GetCodeErrMsg(code):
        msg = ""
        if code == "1029":
            msg = "你所在的時間線與我們有所不同請你調整一下再嘗試吧！"
        if code == "1026":
            msg = "嗶咔娘認定你的是假冒電郵！！"
        elif code == "1025":
            msg = "嗶咔是註冊商標，不能用的。"
        elif code == "1024":
            msg = "我們不支授此郵箱...QQ和163電郵君不想跟我們做朋友，所以請你用其他電郵服務商吧。例如：Gmail, Yahoo 和 Outlook"
        elif code == "1023":
            msg = "吼！你的要求太多了！有問題你直接找團長吧！"
        elif code == "1017":
            msg = "收藏已满"
        elif code == "1019":
            msg = """小紳紳的等級不夠或者沒有認證帳戶！

認證了的帳戶等級2才能留言唷～

你可以打嗶卡和更換頭像升等級的～"""
        elif code == "1014":
            msg = "這個本子好像正在審核過程當中..？請待會再來吧！"
        elif code == "1010":
            msg = "你輸入的帳戶資料並不正確哦，請重新輸入！"
        elif code == "1009":
            msg = """這個匿稱已經屬於一位紳士
請使用別的匿稱！"""
        elif code == "1008":
            msg = """這個嗶咔帳號已經被註冊！

如果你忘記了密碼，請回上一頁按忘記密碼！"""
        elif code == "1007":
            msg = """欸...!?

404 找不到"""
        elif code == "1006":
            msg = """這個帳戶還沒有被激活！

請前往你註冊的郵箱並找尋【嗶咔邀請函】（有機會在垃圾郵件中）！

如找不到邀請函郵件，請按下方的重新發送邀請函！"""
        elif code == "1005":
            msg = ""
        elif code == "1004":
            msg = "你輸入的帳戶資料並不正確哦，請重新輸入！"
        elif code == "1002":
            msg = """欸...!?
為什麼呢？
認證好像有點問題...

再試試看吧"""
        return msg

    @staticmethod
    def GetUrlHost(url):
        host = url.replace("https://", "")
        host = host.replace("http://", "")
        host = host.split("/")[0]
        return host

    @staticmethod
    def GetDateStr(createdTime):
        timeArray = time.strptime(createdTime, "%Y-%m-%dT%H:%M:%S.%f%z")
        tick = int(time.mktime(timeArray) - time.timezone)
        now = int(time.time())
        day = int((int(now - time.timezone) / 86400) - (int(tick - time.timezone) / 86400))
        return time.localtime(tick), day

    @staticmethod
    def GetUpdateStr(createdTime):
        if not createdTime:
            return ""
        timeArray = time.strptime(createdTime, "%Y-%m-%dT%H:%M:%S.%f%z")
        tick = int(time.mktime(timeArray) - time.timezone)
        return ToolUtil.GetUpdateStrByTick(tick)

    @staticmethod
    def GetUpdateStrByTick(tick):
        now = int(time.time())
        day = (now - tick) // (24 * 3600)
        hour = (now - tick) // 3600
        minute = (now - tick) // 60
        second = (now - tick)

        from tools.str import Str
        if day > 0:
            return "{}".format(day) + Str.GetStr(Str.DayAgo)
        elif hour > 0:
            return "{}".format(hour) + Str.GetStr(Str.HourAgo)
        elif minute > 0:
            return "{}".format(minute) + Str.GetStr(Str.MinuteAgo)
        else:
            return "{}".format(second) + Str.GetStr(Str.SecondAgo)

    @staticmethod
    def GetDownloadSize(downloadLen):
        kb = downloadLen / 1024.0
        if kb <= 0.1:
            size = str(downloadLen) + "bytes"
        else:
            mb = kb / 1024.0
            if mb <= 0.1:
                size = str(round(kb, 2)) + "kb"
            else:
                size = str(round(mb, 2)) + "mb"
        return size

    @staticmethod
    def GetLookScaleModel(category, w, h, mat="jpg", tags=None, manualOverride=None):
        if not config.CanWaifu2x:
            return {}
        if isinstance(manualOverride, dict) and manualOverride.get("model_name"):
            data = ToolUtil.GetModelByIndex(
                manualOverride.get("model_name", Setting.LookModelName.value),
                manualOverride.get("scale", Setting.LookScale.value),
                mat,
            )
            if not data:
                return {}
            if min(w, h) > 3000:
                data["scale"] = 1
            elif min(w, h) > 2000:
                data["scale"] = 1.5
            data["rule_name"] = "手动覆盖"
            data["rule_reason"] = "当前阅读临时手动覆盖"
            return data

        if Setting.LookUseSrRules.value:
            from tools.sr_rules import SrRuleEngine
            match = SrRuleEngine.Evaluate(
                w, h,
                categories=category,
                tags=tags,
                scene="look",
                check_availability=True,
                fallback_model=Setting.LookModelName.value,
            )
            if not match.should_sr:
                return {}
            data = ToolUtil.GetModelByIndex(match.model_name, match.scale, mat)
            if not data:
                return {}
            data["rule_name"] = match.rule_name
            data["rule_reason"] = match.reason
            data["is_rule"] = True
            return data

        data = ToolUtil.GetModelByIndex(Setting.LookModelName.value, Setting.LookScale.value, mat)
        if not data:
            return {}
        # 放大倍数不能过大，如果图片超过4k了，QImage无法显示出来，bug
        if min(w, h) > 3000:
            data["scale"] = 1
        elif min(w, h) > 2000:
            data["scale"] = 1.5
        return data

    @staticmethod
    def GetDownloadScaleModel(w, h, mat, categories=None, tags=None):
        if not config.CanWaifu2x:
            return {}
        if Setting.DownloadUseSrRules.value:
            from tools.sr_rules import SrRuleEngine
            match = SrRuleEngine.Evaluate(
                w, h,
                categories=categories,
                tags=tags,
                scene="download",
                check_availability=True,
                fallback_model=Setting.DownloadModelName.value,
            )
            if not match.should_sr:
                return {
                    "skip_sr": True,
                    "scale": 0,
                    "model": 0,
                    "model_name": "",
                    "format": mat,
                    "rule_name": match.rule_name,
                    "rule_reason": match.reason,
                }
            data = ToolUtil.GetModelByIndex(match.model_name, match.scale, mat)
            if not data:
                return {}
            data["rule_name"] = match.rule_name
            data["rule_reason"] = match.reason
            data["is_rule"] = True
            return data
        return ToolUtil.GetModelByIndex(Setting.DownloadModelName.value, Setting.DownloadScale.value, mat)

    @staticmethod
    def _ExtractJxlCodestream(data):
        if not data or len(data) < 2:
            return b""
        if data[:2] == b"\xff\x0a":
            return data[:256]
        if len(data) >= 12 and data[:12] == b"\x00\x00\x00\x0cJXL \x0d\x0a\x87\x0a":
            import struct
            out = bytearray()
            pos = 12
            n = len(data)
            while pos + 8 <= n and len(out) < 256:
                size, btype = struct.unpack(">I4s", data[pos:pos + 8])
                hdr = 8
                if size == 1:
                    if pos + 16 > n:
                        break
                    size = struct.unpack(">Q", data[pos + 8:pos + 16])[0]
                    hdr = 16
                elif size == 0:
                    size = n - pos
                if size < hdr or pos + size > n:
                    break
                payload = data[pos + hdr:pos + size]
                if btype == b"jxlc":
                    return payload[:256]
                elif btype == b"jxlp":
                    if len(payload) > 4:
                        out.extend(payload[4:4 + (256 - len(out))])
                        if payload[0] & 0x80:
                            break
                pos += size
            return bytes(out)
        return b""

    @staticmethod
    def ParseJxlHeader(data):
        """纯 Python 解析 JPEG XL codestream 头部，返回 (width, height, is_animated) 或 None。
        不调用 Qt 接口，可在后台线程安全使用（避免与主线程 QMovie 死锁）。"""
        cs = ToolUtil._ExtractJxlCodestream(data)
        if len(cs) < 3 or cs[:2] != b"\xff\x0a":
            return None
        try:
            bit_pos = 16
            total_bits = len(cs) * 8

            def read_bits(n):
                nonlocal bit_pos
                if bit_pos + n > total_bits:
                    raise ValueError("EOF")
                val = 0
                for i in range(n):
                    byte_idx = (bit_pos + i) >> 3
                    bit_idx = (bit_pos + i) & 7
                    val |= ((cs[byte_idx] >> bit_idx) & 1) << i
                bit_pos += n
                return val

            def read_u32(bit_counts):
                sel = read_bits(2)
                bits = bit_counts[sel]
                return read_bits(bits) if bits else 0

            def read_size_header():
                div8 = read_bits(1)
                if div8:
                    ysize = (1 + read_bits(5)) * 8
                else:
                    ysize = 1 + read_u32((9, 13, 18, 30))
                ratio = read_bits(3)
                if ratio == 0:
                    if div8:
                        xsize = (1 + read_bits(5)) * 8
                    else:
                        xsize = 1 + read_u32((9, 13, 18, 30))
                elif ratio == 1:
                    xsize = ysize
                elif ratio == 2:
                    xsize = (ysize * 12) // 10
                elif ratio == 3:
                    xsize = (ysize * 4) // 3
                elif ratio == 4:
                    xsize = (ysize * 3) // 2
                elif ratio == 5:
                    xsize = (ysize * 16) // 9
                elif ratio == 6:
                    xsize = (ysize * 5) // 4
                else:
                    xsize = ysize * 2
                return xsize, ysize

            def skip_preview_header():
                div8 = read_bits(1)
                if div8:
                    read_bits(5)
                else:
                    read_u32((6, 8, 10, 12))
                ratio = read_bits(3)
                if ratio == 0:
                    if div8:
                        read_bits(5)
                    else:
                        read_u32((6, 8, 10, 12))

            width, height = read_size_header()
            all_default = read_bits(1)
            if all_default:
                return width, height, False
            extra_fields = read_bits(1)
            if not extra_fields:
                return width, height, False
            orientation_minus_1 = read_bits(3)
            if orientation_minus_1 in (4, 5, 6, 7):
                width, height = height, width
            if read_bits(1):  # have_intrinsic_size
                read_size_header()
            if read_bits(1):  # have_preview
                skip_preview_header()
            have_animation = bool(read_bits(1))
            return width, height, have_animation
        except Exception:
            return None

    @staticmethod
    def IsJxlAnimated(data):
        info = ToolUtil.ParseJxlHeader(data)
        return bool(info and info[2])

    @staticmethod
    def GetAnimationFormat(data):
        if ToolUtil.IsJxlAnimated(data):
            return "JXL"
        try:
            import pillow_jxl
            import pillow_avif
        except Exception as es:
            Log.Error(es)
        try:
            from PIL import Image
            from io import BytesIO
            with (
                BytesIO(data) as buffer,
                Image.open(buffer) as img,
            ):
                format = ""
                if getattr(img, "is_animated", False):
                    format = img.format or ""
                return format
        except Exception as es:
            Log.Error(es)
        return ""

    @timed
    @staticmethod
    def GetPictureSize(data):
        if not data:
            return 0, 0, "jpg", False

        try:
            import pillow_jxl
            import pillow_avif
        except Exception as es:
            Log.Error(es)

        try:
            from PIL import Image
            from io import BytesIO
            with (
                BytesIO(data) as buffer,
                Image.open(buffer) as img,
            ):
                isAnima = getattr(img, "is_animated", False)
                if img.format.upper() == "PNG":
                    mat = "png"
                elif img.format.upper() == "GIF":
                    mat = "gif"
                elif img.format.upper() == "WEBP":
                    mat = "webp"
                elif img.format.upper() == "JXL":
                    mat = "jxl"
                    if not isAnima:
                        isAnima = ToolUtil.IsJxlAnimated(data)
                elif img.format.upper() == "AVIF":
                    mat = "avif"
                elif img.format.upper() == "JPEG":
                    mat = "jpg"
                else:
                    mat = img.format.lower()

                try:
                    exif = img.getexif()
                    orientation = exif.get(274, 1)  # 默认值为 1（正常方向）
                except Exception:
                    orientation = 1
                width, height = img.width, img.height
                if orientation in (5, 6, 7, 8):
                    width, height = height, width  # 互换宽高
                return width, height, mat, isAnima
        except Exception as es:
            jxlInfo = ToolUtil.ParseJxlHeader(data)
            if jxlInfo:
                return jxlInfo[0], jxlInfo[1], "jxl", jxlInfo[2]
            Log.Error(es)
        return 0, 0, "jpg", False

    @staticmethod
    def GetCanUseData(data):
        from qt_owner import QtOwner
        try:
            import pillow_jxl
            import pillow_avif
        except Exception as es:
            Log.Error(es)

        try:
            from PIL import Image, ImageOps
            from io import BytesIO
            with (
                BytesIO(data) as buffer,
                Image.open(buffer) as img,
            ):
                if img.format.lower() in ToolUtil.QtNeedConvertFormat and img.format.lower() not in QtOwner().allSupportFmt:
                    if getattr(img, "is_animated", False):
                        isSuc, newData = ToolUtil.ConvertPicture(data, "webp", isAni=True)
                        if isSuc:
                            return newData
                    toMat = "PNG"
                    img = ImageOps.exif_transpose(img)
                    newBuffer = BytesIO()
                    img.save(newBuffer, format=toMat)
                    newData = newBuffer.getvalue()
                    newBuffer.close()
                    return newData
                else:
                    return data
        except Exception as es:
            Log.Error(es)
        return data

    @staticmethod
    def GetCanConvertUseData(data):
        try:
            import pillow_jxl
            import pillow_avif
        except Exception as es:
            Log.Error(es)

        try:
            from PIL import Image, ImageOps
            from io import BytesIO
            with (
                BytesIO(data) as buffer,
                Image.open(buffer) as img,
            ):
                if img.format.lower() in ToolUtil.SrNeedConvertFormat:
                    toMat = "PNG"
                    img = ImageOps.exif_transpose(img)
                    newBuffer = BytesIO()
                    img.save(newBuffer, format=toMat)
                    newData = newBuffer.getvalue()
                    newBuffer.close()
                    return newData
                else:
                    return data
        except Exception as es:
            Log.Error(es)
        return data

    # @staticmethod
    # def GetLookModel(category):
    #     if Setting.LookModel.value == 0:
    #         if "Cosplay" in category or "cosplay" in category or "CosPlay" in category or "COSPLAY" in category:
    #             return 2
    #         return 3
    #     else:
    #         return Setting.LookModel.value

    # @staticmethod
    # def GetModelAndScale(model):
    #     if not model:
    #         return "cunet", 1, 1
    #     index = model.get('index', 0)
    #     scale = model.get('scale', 0)
    #     noise = model.get('noise', 0)
    #     if index == 0:
    #         model = "anime_style_art_rgb"
    #     elif index == 1:
    #         model = "cunet"
    #     elif index == 2:
    #         model = "photo"
    #     else:
    #         model = "anime_style_art_rgb"
    #     return model, noise, scale

    @staticmethod
    def GetModelByIndex(modelName, scale, mat="jpg"):
        if not config.CanWaifu2x:
            return {}
        from tools.sr_models import SrModelManager
        data = {"scale": scale}
        data["model"] = SrModelManager.ResolveModelIndex(modelName)
        data["model_name"] = modelName
        return data

    @staticmethod
    def GetShowModelName(name):
        from tools.sr_models import SrModelManager
        return SrModelManager.GetDisplayName(name)

    _WIN_RESERVED_NAMES = frozenset({
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    })

    @staticmethod
    def GetCanSaveName(name):
        # 限制文件夹名称为255/3的长度，防止路径穿越与 Windows 保留设备名
        cleaned = re.sub(r'[\x00-\x1f\\/:*?"<>|]', '', str(name or ''))
        cleaned = cleaned[:254 // 3 - 1].strip(" .")
        if not cleaned or cleaned in (".", ".."):
            return "_"
        stem = cleaned.split(".", 1)[0].upper()
        if stem in ToolUtil._WIN_RESERVED_NAMES:
            cleaned = "_" + cleaned
        return cleaned

    @staticmethod
    def LoadCachePicture(filePath):
        try:
            c = CTime()
            path = ""
            for mat in ToolUtil.AllUseFormat:
                if filePath[-4:] in ToolUtil.AllUseFormat:
                    path = filePath
                    mat = filePath[-4:]
                elif filePath[-5:] in ToolUtil.AllUseFormat:
                    path = filePath
                    mat = filePath[-5:]
                else:
                    path = filePath + mat
                if not os.path.isfile(path):
                    continue
                data = None
                with open(path, "rb") as f:
                    data = f.read()
                    if len(data) < 20:
                        Log.Debug(f"load_fail_picture, {path}")
                        continue

                return data
            c.Refresh("LoadCache", path)
        except Exception as es:
            Log.Error(es)
        return None

    @staticmethod
    def _AtomicWriteBytes(path, data):
        parentDir = os.path.dirname(path)
        if parentDir:
            os.makedirs(parentDir, exist_ok=True)
        tmpPath = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            with open(tmpPath, "wb") as f:
                f.write(data)
            os.replace(tmpPath, path)
        except Exception:
            try:
                if os.path.exists(tmpPath):
                    os.remove(tmpPath)
            except OSError:
                pass
            raise

    @staticmethod
    def SavePicture(data, path, format):
        if path and data:
            path = ToolUtil.GetPictureName(path, format)
            ToolUtil._AtomicWriteBytes(path, data)

    @staticmethod
    def SaveConvertPicture(data, path, format, isAni=False, rawFormat=""):
        from qt_owner import QtOwner
        if path and data:
            newFormat = QtOwner().GetConvertFmtRule(rawFormat or format)
            if isAni and newFormat not in ToolUtil.AnimaFormat:
                newFormat = format

            if newFormat != format and newFormat in ToolUtil.AllFormatStr:
                isSuc, newData = ToolUtil.ConvertPicture(data, newFormat, isAni)
                if path[-4:] in ToolUtil.AllUseFormat:
                    path = path[:-4]
                elif path[-5:] in ToolUtil.AllUseFormat:
                    path = path[:-5]
                if isSuc:
                    path = ToolUtil.GetPictureName(path, newFormat)
                else:
                    path = ToolUtil.GetPictureName(path, format)
            else:
                newData = data
                path = ToolUtil.GetPictureName(path, format)
            ToolUtil._AtomicWriteBytes(path, newData)

    @staticmethod
    def SaveDownloadPicture(data, path, format, isAni=False):
        from qt_owner import QtOwner
        if path and data:
            newFormat = QtOwner().GetDownFmtRule(format)
            if isAni and newFormat not in ToolUtil.AnimaFormat:
                newFormat = format

            if newFormat != format and newFormat in ToolUtil.AllFormatStr:
                isSuc, newData = ToolUtil.ConvertPicture(data, newFormat, isAni)
                if path[-4:] in ToolUtil.AllUseFormat:
                    path = path[:-4]
                elif path[-5:] in ToolUtil.AllUseFormat:
                    path = path[:-5]
                if isSuc:
                    path = ToolUtil.GetPictureName(path, newFormat)
                else:
                    path = ToolUtil.GetPictureName(path, format)
            else:
                newData = data
                path = ToolUtil.GetPictureName(path, format)
            ToolUtil._AtomicWriteBytes(path, newData)

    @staticmethod
    def ConvertPicture(data, fmt, isAni=False):
        try:
            import pillow_jxl
            import pillow_avif
        except Exception as es:
            Log.Error(es)
        try:
            from PIL import Image, ImageOps
            from io import BytesIO
            with (
                BytesIO(data) as buffer,
                BytesIO() as output_io,
                Image.open(buffer) as img,
            ):
                imgFmt = fmt
                if not isAni:
                    img = ImageOps.exif_transpose(img)
                    if fmt.lower() == "jpg" and img.mode not in ("RGB", "L"):
                        img = img.convert("RGB")
                    if fmt.lower() == "jpg":
                        imgFmt = "JPEG"
                    if fmt.lower() == "apng":
                        imgFmt = "PNG"
                    img.save(output_io, format=imgFmt)
                    jpeg_bytes = output_io.getvalue()
                    return True, jpeg_bytes
                else:
                    frames = []
                    durations = []
                    if fmt.lower() == "apng":
                        imgFmt = "PNG"
                    for frame_idx in range(getattr(img, "n_frames", 1)):
                        img.seek(frame_idx)
                        rgba_frame = img.convert("RGBA")
                        frames.append(rgba_frame)
                        durations.append(img.info.get("duration", 100))
                    if not frames:
                        return False, data
                    loop = img.info.get("loop", 0)  # 0 表示无限循环
                    frames[0].save(
                        output_io,
                        format=imgFmt,
                        save_all=True,
                        append_images=frames[1:],
                        duration=durations,
                        loop=loop,
                        quality=80,
                    )
                    jpeg_bytes = output_io.getvalue()
                    return True, jpeg_bytes
        except Exception as es:
            Log.Error(es)
        return False, data

    @staticmethod
    def GetPictureName(path, format):
        if path:
            if path[-4:] in ToolUtil.AllUseFormat:
                pass
            elif path[-5:] in ToolUtil.AllUseFormat:
                pass
            else:
                path = path + "." + format
        return path

    @staticmethod
    def IsHaveFile(filePath):
        try:
            if os.path.isfile(filePath):
                return True
            return False
        except Exception as es:
            Log.Error(es)
        return False

    @staticmethod
    def IsHavePictureFile(filePath):
        try:
            if not filePath:
                return False
            if os.path.isfile(filePath) and os.path.getsize(filePath) > 0:
                return True
            lowerPath = filePath.lower()
            hasExt = any(lowerPath.endswith(ext) for ext in ToolUtil.AllUseFormat)
            if not hasExt:
                for ext in ToolUtil.AllUseFormat:
                    path = filePath + ext
                    if os.path.isfile(path) and os.path.getsize(path) > 0:
                        return True
            return False
        except Exception as es:
            Log.Error(es)
        return False

    @staticmethod
    def DiffDays(d1, d2):
        return (int(d1 - time.timezone) // 86400) - (int(d2 - time.timezone) // 86400)

    @staticmethod
    def GetCurZeroDatatime(tick):
        from datetime import timedelta
        from datetime import datetime
        now = datetime.fromtimestamp(tick)
        delta = timedelta(hours=now.hour, minutes=now.minute, seconds=now.second)
        zeroDatetime = now - delta
        return int(time.mktime(zeroDatetime.timetuple()))

    @staticmethod
    def GetTimeTickEx(strDatetime):
        if not strDatetime:
            return 0
        timeArray = time.strptime(strDatetime, "%Y-%m-%d %H:%M:%S")
        tick = int(time.mktime(timeArray))
        return tick

    @staticmethod
    def Escape(s):
        s = s.replace("&", "&amp;")
        s = s.replace("<", "&lt;")
        s = s.replace(">", "&gt;")
        s = s.replace('"', "&quot;")
        s = s.replace('\'', "&#x27;")
        s = s.replace('\n', '<br/>')
        s = s.replace('  ', '&nbsp;')
        s = s.replace(' ', '&emsp;')
        return s

    @staticmethod
    def GetPictureFormat(data):
        _, _, mat, _ = ToolUtil.GetPictureSize(data)
        return mat or "jpg"

    @staticmethod
    def GetStrMaxLen(str, maxLen=6):
        if len(str) > maxLen:
            return str[:maxLen] + "..."
        else:
            return str

    @staticmethod
    def GetRealUrl(url, path):
        if path:
            if url[-7:] != "static/":
                return url + "/static/" + path
            else:
                return url + path
        else:
            return url

    @staticmethod
    def GetRealPath(path, direction):
        if path:
            data = "{}/{}".format(direction, path)
            return data
            # if ".jpg" not in data:
            #     return data + ".jpg"
            # else:
            #     return data
        else:
            return path

    @staticmethod
    def GetMd5RealPath(path, direction):
        if path:
            a = hashlib.md5(path.encode("utf-8")).hexdigest()
            return "{}/{}.jpg".format(direction, a)
        else:
            return path

    @staticmethod
    def SaveFile(data, filePath):
        if not data:
            return
        if not filePath:
            return

        try:
            ToolUtil._AtomicWriteBytes(filePath, data)
            Log.Debug("add chat cache, cachePath:{}".format(filePath))

        except Exception as es:
            Log.Error(es)

    @staticmethod
    def GetComicInfoXml(epsId, picNum, bookInfo):
        from lxml import etree
        from tools.book import Book
        assert isinstance(bookInfo, Book)
        root = etree.Element("ComicInfo")

        title = etree.SubElement(root, "Title")  # 标题
        title.text = bookInfo.title

        publish = etree.SubElement(root, "Publisher")  # 标题
        publish.text = config.ProjectName

        writer = etree.SubElement(root, "Writer")  # 作者
        if bookInfo.chineseTeam and bookInfo.author:
            writer.text = bookInfo.author + "," + bookInfo.chineseTeam
        else:
            writer.text = bookInfo.author

        desc = etree.SubElement(root, "Summary")  # 摘要
        desc.text = bookInfo.description

        bookId = etree.SubElement(root, "BookId")  # 当前章节
        bookId.text = str(bookInfo.id)

        series = etree.SubElement(root, "Series")  # 当前章节
        series.text = str(bookInfo.title)

        number = etree.SubElement(root, "Number")  # 当前章节
        number.text = str(epsId + 1)

        count = etree.SubElement(root, "Count")  # 总章节
        count.text = str(bookInfo.epsCount)
        if bookInfo.created_at:
            timeArray = time.strptime(bookInfo.created_at, "%Y-%m-%dT%H:%M:%S.%f%z")
            year = etree.SubElement(root, "Year")  # 年
            year.text = str(timeArray.tm_year)
            month = etree.SubElement(root, "Month")  # 月
            month.text = str(timeArray.tm_mon)
            day = etree.SubElement(root, "Day")  # 日
            day.text = str(timeArray.tm_mday)

        genre = etree.SubElement(root, "Genre")  # 分类
        genre.text = ",".join(bookInfo.categories)

        tags = etree.SubElement(root, "Tags")
        tags.text = ",".join(bookInfo.tags)

        everyoneTags = ["无h", "無h"]
        isNotH = ToolUtil.IsHaveAssignTag(bookInfo.tags, everyoneTags)
        ageRating = etree.SubElement(root, "AgeRating")  # R18+  Everyone
        if isNotH:
            ageRating.text = "Everyone"
        else:
            ageRating.text = "R18+"

        pageCount = etree.SubElement(root, "PageCount")  # ue
        pageCount.text = str(picNum)

        blackAndWhite = etree.SubElement(root, "BlackAndWhite")  # Yes No
        everyoneTags = ["全彩", "cosplay"]
        isColor = ToolUtil.IsHaveAssignTag(bookInfo.tags, everyoneTags)
        if isColor:
            blackAndWhite.text = "No"
        else:
            blackAndWhite.text = "Yes"

        manga = etree.SubElement(root, "Manga")  # Yes No
        everyoneTags = ["cosplay"]
        isCos = ToolUtil.IsHaveAssignTag(bookInfo.tags, everyoneTags)
        if isCos:
            manga.text = "No"
        else:
            manga.text = "Yes"

        tree = etree.ElementTree(root)
        buffer = io.BytesIO()
        tree.write(buffer, pretty_print=True, xml_declaration=True, encoding='UTF-8')
        data = buffer.getvalue()
        buffer.close()
        return data

    @staticmethod
    def IsHaveAssignTag(tagList, assignList):
        isHave = False
        for tag in tagList:
            for noHtag in assignList:
                if noHtag.lower() in tag.lower():
                    isHave = True
                    break
        return isHave

    @staticmethod
    def IsipAddress(hostname) -> bool:
        if isinstance(hostname, bytes):
            try:
                hostname = hostname.decode("ascii")
            except UnicodeDecodeError:
                return False
        if not isinstance(hostname, str) or not hostname:
            return False
        candidate = hostname.strip()
        if candidate.startswith("[") and candidate.endswith("]"):
            candidate = candidate[1:-1]
        # 兼容 IPv6 zone id（如 fe80::1%eth0 或 fe80::1%25eth0）
        if "%" in candidate:
            candidate = candidate.split("%", 1)[0]
        try:
            ipaddress.ip_address(candidate)
            return True
        except ValueError:
            return False

    @staticmethod
    def HasIpv6() -> bool:
        """Returns True if the system can bind an IPv6 address."""
        host = "::1"
        sock = None
        has_ipv6 = False
        import socket
        if socket.has_ipv6:
            # has_ipv6 returns true if cPython was compiled with IPv6 support.
            # It does not tell us if the system has IPv6 support enabled. To
            # determine that we must bind to an IPv6 address.
            # https://github.com/urllib3/urllib3/pull/611
            # https://bugs.python.org/issue658327
            try:
                sock = socket.socket(socket.AF_INET6)
                sock.bind((host, 0))
                has_ipv6 = True
            except Exception:
                pass

        if sock:
            sock.close()
        return has_ipv6

    @staticmethod
    def ExportIpsByStr(text):
        _IPV4 = re.compile(
            r'(?<![\w.])' r'(?:25[0-5]|2[0-4]\d|1?\d?\d)' r'(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}' r'(?![\w.])')
        _IPV6 = re.compile(r'(?<![0-9A-Fa-f:])([0-9A-Fa-f:]{2,39})(?![0-9A-Fa-f:])')
        found, seen = [], set()
        for raw in _IPV4.findall(text) + _IPV6.findall(text):
            if not raw or raw in seen:
                continue
            try:
                ip = ipaddress.ip_address(raw)
            except ValueError:
                continue
            if (ip.is_loopback or ip.is_link_local or ip.is_unspecified
                    or ip.is_multicast or ip.is_reserved):
                continue
            seen.add(raw)
            found.append(raw)
        return found

    @staticmethod
    def GetAllNeedUpdateDate(start_timestamp, end_timestamp):
        # 1. 显式指定东八区转换时间戳
        # 定义东八区（UTC+8）
        CHINA_TZ = timezone(timedelta(hours=8))
        start_dt = datetime.fromtimestamp(start_timestamp, tz=CHINA_TZ)
        end_dt = datetime.fromtimestamp(end_timestamp, tz=CHINA_TZ)

        start_date = start_dt.date()
        end_date = end_dt.date()
        if end_timestamp <= start_timestamp:
            return []
        today = end_dt.date()
        current_week_start = today - timedelta(days=today.weekday())
        current_week_end = current_week_start + timedelta(days=6)

        aggregated_results = set()

        # 2. 遍历日期
        current_date = start_date
        while current_date <= end_date:
            # 如果是在本周内
            if current_week_start <= current_date <= current_week_end:
                dt = datetime.combine(current_date, datetime.min.time(), tzinfo=CHINA_TZ)
                if current_date == end_date:
                    aggregated_results.add((current_date.strftime('%Y-%m-%d'), end_timestamp, "day"))
                else:
                    aggregated_results.add((current_date.strftime('%Y-%m-%d'), int(dt.timestamp()), "day"))
                current_date += timedelta(days=1)
            else:
                # 如果不在本周内
                days_to_sunday = 6 - current_date.weekday()
                sunday_date = current_date + timedelta(days=days_to_sunday)
                dt = datetime.combine(sunday_date, datetime.min.time(), tzinfo=CHINA_TZ)
                aggregated_results.add((sunday_date.strftime('%Y-%m-%d'), int(dt.timestamp()), "week"))

                current_date = sunday_date + timedelta(days=1)

        return sorted(list(aggregated_results), key=lambda x: x[1])