import html
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tools.langconv import Converter


QT_LINGUIST_DIR = os.environ.get("QT_LINGUIST_DIR")
LINGUIST_DIR = Path(QT_LINGUIST_DIR) if QT_LINGUIST_DIR else None


def find_tool(env_name, names):
    env_value = os.environ.get(env_name)
    if env_value:
        return env_value

    if LINGUIST_DIR and LINGUIST_DIR.exists():
        for name in names:
            tool = LINGUIST_DIR / name
            if tool.exists():
                return str(tool)

    scripts_dir = Path(sys.executable).resolve().parent
    for name in names:
        candidate = scripts_dir / name
        if candidate.exists():
            return str(candidate)

    for name in names:
        tool = shutil.which(name)
        if tool:
            return tool

    raise FileNotFoundError(
        "Could not find {}. Set {}, QT_LINGUIST_DIR, or install PySide6 command line tools.".format(names[0], env_name)
    )


def run(*args):
    subprocess.run(args, check=True)


def fill_hk_translations(*paths):
    converter = Converter("zh-hant")
    msg_re = re.compile(r"(<message\b[^>]*>)(.*?)(</message>)", re.DOTALL)
    src_re = re.compile(r"<source>(.*?)</source>", re.DOTALL)
    trans_re = re.compile(
        r'<translation\s+type="unfinished"\s*(?:/>|>.*?</translation>)',
        re.DOTALL,
    )

    for path in paths:
        content = path.read_text(encoding="utf-8")

        def _replace_msg(match):
            head, body, tail = match.group(1), match.group(2), match.group(3)
            src_match = src_re.search(body)
            if not src_match:
                return match.group(0)
            source_text = html.unescape(src_match.group(1))
            translated = xml_escape(converter.convert(source_text))
            new_body = trans_re.sub(
                lambda _: f"<translation>{translated}</translation>",
                body,
                count=1,
            )
            return head + new_body + tail

        path.write_text(msg_re.sub(_replace_msg, content), encoding="utf-8")


def main():
    lupdate = find_tool("LUPDATE", ("lupdate", "lupdate.exe", "pyside6-lupdate", "pyside6-lupdate.exe"))
    lrelease = find_tool("LRELEASE", ("lrelease", "lrelease.exe", "pyside6-lrelease", "pyside6-lrelease.exe"))

    run(str(lupdate), "-no-obsolete", "-source-language", "zh_CN", "-target-language", "zh_HK",
        str(ROOT / "src" / "tools" / "str.py"), "-ts", str(ROOT / "translate" / "str_hk.ts"))
    run(str(lupdate), "-no-obsolete", "-source-language", "zh_CN", "-target-language", "en_US",
        str(ROOT / "src" / "tools" / "str.py"), "-ts", str(ROOT / "translate" / "str_en.ts"))

    run(str(lupdate), "-no-obsolete", "-source-language", "zh_CN", "-target-language", "zh_HK",
        str(ROOT / "ui"), "-ts", str(ROOT / "translate" / "ui_hk.ts"))
    run(str(lupdate), "-no-obsolete", "-source-language", "zh_CN", "-target-language", "en_US",
        str(ROOT / "ui"), "-ts", str(ROOT / "translate" / "ui_en.ts"))

    fill_hk_translations(ROOT / "translate" / "str_hk.ts", ROOT / "translate" / "ui_hk.ts")

    run(str(lrelease), str(ROOT / "translate" / "str_en.ts"), str(ROOT / "translate" / "ui_en.ts"),
        "-qm", str(ROOT / "res" / "tr" / "tr_en.qm"))
    run(str(lrelease), str(ROOT / "translate" / "str_hk.ts"), str(ROOT / "translate" / "ui_hk.ts"),
        "-qm", str(ROOT / "res" / "tr" / "tr_hk.qm"))

    run(sys.executable, str(ROOT / "script" / "build_qrc.py"))


if __name__ == "__main__":
    main()
