"""Noto CJK フォントの登録。

フォントは fonts/ に置く（リポジトリには含めず、python -m md2pdf.fetch_fonts で上流から生成する）。
ReportLab は CFF/OTF を埋め込めないため、フォントはすべて TrueType(glyf)。
本文=明朝(NotoSerifJP)、見出し=ゴシック(NotoSansJP)、コード=等幅(NotoSansMonoCJKjp)。
それぞれ Regular/Bold を登録し、Paragraph の <b> が効くよう FontFamily も登録する。
等幅 Bold は容量節約のため Regular を流用する。
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from . import config

# (論理名, ファイル名) の対応。Bold が無いものは Regular を再利用する。
_FONT_FILES: dict[str, str] = {
    config.FONT_SERIF: "NotoSerifJP-Regular.ttf",
    config.FONT_SERIF_BOLD: "NotoSerifJP-Bold.ttf",
    config.FONT_SANS: "NotoSansJP-Regular.ttf",
    config.FONT_SANS_BOLD: "NotoSansJP-Bold.ttf",
    config.FONT_MONO: "NotoSansMonoCJKjp-Regular.ttf",
    config.FONT_MONO_BOLD: "NotoSansMonoCJKjp-Regular.ttf",  # Bold は Regular 流用
}

# SVG 内の font-family 名の別名表。svglib 経路では ReportLab へ別名登録し、resvg 経路では
# svg_family_alias で同梱 Noto の family 名へ読み替える（GitHub #9）。表に無い名前は読み替えない。
SVG_SANS_ALIASES: tuple[str, ...] = (
    "Hiragino Sans", "Hiragino Kaku Gothic ProN", "Hiragino Kaku Gothic Pro",
    "Yu Gothic", "YuGothic", "Meiryo", "MS Gothic", "sans-serif",
    "Helvetica", "Arial", "Noto Sans JP", "Noto Sans CJK JP",
)
SVG_SERIF_ALIASES: tuple[str, ...] = (
    "Hiragino Mincho ProN", "Yu Mincho", "YuMincho", "MS Mincho",
    "serif", "Times New Roman", "Noto Serif JP", "Noto Serif CJK JP",
)
SVG_SANS_FAMILY = "Noto Sans JP"     # 同梱 TTF の family 名（resvg のフォント DB 上の名前）
SVG_SERIF_FAMILY = "Noto Serif JP"


def _alias_key(name: str) -> str:
    return " ".join(name.split()).casefold()


_SVG_FAMILY_ALIASES: dict[str, str] = {
    **{_alias_key(n): SVG_SANS_FAMILY for n in SVG_SANS_ALIASES},
    **{_alias_key(n): SVG_SERIF_FAMILY for n in SVG_SERIF_ALIASES},
}


def svg_family_alias(name: str) -> Optional[str]:
    """SVG の font-family の 1 項目（引用符を外した名前）を同梱 Noto の family 名へ読み替える。

    大文字小文字と空白の違いは無視する（CSS の family 名の照合と同じ）。表に無ければ None。
    """
    return _SVG_FAMILY_ALIASES.get(_alias_key(name))


_registered = False


def fonts_dir() -> Path:
    return Path(__file__).resolve().parent / "fonts"


def _ttfont(logical: str, path: Path) -> TTFont:
    """TTFont を作り、PDF 上のフォント名（PostScript 名）をファイル名から付け直す（GitHub #10）。

    fetch_fonts が可変フォントから切り出した Regular/Bold は name テーブルが同じで、PostScript 名が
    どちらも NotoSerifJP-ExtraLight / NotoSansJP-Thin のまま。ReportLab は同じ PostScript 名の TTFont を
    先に登録したものの別名にするため、そのままでは Bold が Regular の字形・字幅で組まれる。
    ファイル名（拡張子なし）を名前にすれば Regular/Bold は別のフォントとして埋め込まれ、
    同じファイルを使う登録（等幅 Bold、SVG の別名）は従来どおり 1 つのフォントにまとまる。
    """
    font = TTFont(logical, str(path))
    font.face.name = path.stem.encode("ascii")
    return font


def register_fonts() -> None:
    """fonts/ のフォントを ReportLab に登録する（多重呼び出しは無視）。"""
    global _registered
    if _registered:
        return

    d = fonts_dir()
    for logical, filename in _FONT_FILES.items():
        path = d / filename
        if not path.exists():
            raise FileNotFoundError(
                f"フォントが見つかりません: {path}\n"
                "次のコマンドで Noto CJK フォントを取得・生成してください:\n"
                "  pip install -e '.[fonts]'   （リポジトリのディレクトリで）\n"
                "  python -m md2pdf.fetch_fonts"
            )
        pdfmetrics.registerFont(_ttfont(logical, path))

    # <b> などのインラインマークアップで太字へ切り替えられるよう family を登録
    pdfmetrics.registerFontFamily(
        config.FONT_SERIF,
        normal=config.FONT_SERIF,
        bold=config.FONT_SERIF_BOLD,
        italic=config.FONT_SERIF,
        boldItalic=config.FONT_SERIF_BOLD,
    )
    pdfmetrics.registerFontFamily(
        config.FONT_SANS,
        normal=config.FONT_SANS,
        bold=config.FONT_SANS_BOLD,
        italic=config.FONT_SANS,
        boldItalic=config.FONT_SANS_BOLD,
    )
    pdfmetrics.registerFontFamily(
        config.FONT_MONO,
        normal=config.FONT_MONO,
        bold=config.FONT_MONO_BOLD,
        italic=config.FONT_MONO,
        boldItalic=config.FONT_MONO_BOLD,
    )

    # SVG 内の font-family 名を同梱フォントへ別名登録する。svglib は ReportLab の
    # フォント名で解決するため、これが無いと SVG 中の日本語が豆腐になる。
    # _ttfont を通すので、別名は本文の Regular と同じフォントにまとまる（別に埋め込まれない）。
    sans = d / _FONT_FILES[config.FONT_SANS]
    serif = d / _FONT_FILES[config.FONT_SERIF]
    for alias in SVG_SANS_ALIASES:
        pdfmetrics.registerFont(_ttfont(alias, sans))
    for alias in SVG_SERIF_ALIASES:
        pdfmetrics.registerFont(_ttfont(alias, serif))

    _registered = True
