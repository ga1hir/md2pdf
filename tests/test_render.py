"""スモークテスト＋版面の回帰テスト。

PDF が例外なく生成されること、版面（字詰め×行数）が厳密に保たれること、
プリセット切替・結合・脚注・ルビ・数式などが壊れていないことを検証する。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pypdf import PdfReader

from md2pdf import layout
from md2pdf.builder import Builder
from md2pdf.document import render_passes
from md2pdf.render.inline import JParagraph, Run

ASSETS = Path(__file__).parent / "assets"


def _pages(path: Path) -> int:
    return len(PdfReader(str(path)).pages)


def _convert(src: str, preset: str, out: Path, **kw) -> int:
    lay = layout.resolve(preset)

    def make():
        b = Builder(lay)
        return b.build(src), b

    return render_passes(str(out), make, lay, **kw)


def test_38x35_grid_exact():
    """本文ブロックが厳密に 38 字 × 35 行で組まれる。"""
    src = (ASSETS / "test_38x35.md").read_text(encoding="utf-8")
    i = src.find("<div>\n<span>")
    j = src.find("</div>", i) + len("</div>")
    lay = layout.resolve("a4-38x35")
    para = next(f for f in Builder(lay).build(src[i:j]) if isinstance(f, JParagraph))
    para.wrap(lay.body_width, 1e9)
    counts = [len(line.atoms) for line in para._lines]
    assert len(para._lines) == 35
    assert min(counts) == 38 and max(counts) == 38


def test_b5_grid_exact():
    """B5変形では 40 字 × 40 行になる。"""
    lay = layout.resolve("b5h-40x40")
    assert lay.chars_per_line == 40 and lay.lines_per_page == 40
    para = JParagraph(
        [__import__("md2pdf.render.inline", fromlist=["Run"]).Run("あ" * 200,
                                                                   size=lay.font_size)],
        lay.leading, base_size=lay.font_size)
    para.wrap(lay.body_width, 1e9)
    assert all(len(l.atoms) == 40 for l in para._lines[:-1])


def test_split_boundary_never_returns_unsplit_self():
    """availHeight が total*leading のごく直下（旧 _FIT_EPS=0.2pt の窓）でも、
    split() は必ず分割し、未分割の自分自身 [self] を返してはならない
    （Splitting error(n==1) の回帰防止。--merge でページ途中からの残り高さが
    たまたまこの窓に落ちると再現していたバグ）。"""
    lay = layout.resolve("b5h-40x40")
    para = JParagraph([Run("あ" * 400, size=lay.font_size)], lay.leading,
                       base_size=lay.font_size)
    para.wrap(lay.body_width, 1e9)
    total = len(para._lines)
    assert total >= 5

    # 修正前の _FIT_EPS(0.2) だとここで n_fit>=total と誤判定され [self] が返っていた。
    avail = total * lay.leading - 0.1
    result = para.split(lay.body_width, avail)
    assert result != [para]
    assert len(result) == 2
    assert sum(len(p._lines) for p in result) == total


def test_split_boundary_no_layout_error_via_reportlab_frame():
    """ReportLab が実際に踏む Frame.add() → Frame.split() → Frame.add(trySplit=0) の
    手順（doctemplate.handle_flowable と同じ）を境界の availHeight で再現し、
    LayoutError('Splitting error') が起きないことを確認する。"""
    import io

    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import Frame

    lay = layout.resolve("b5h-40x40")
    para = JParagraph([Run("あ" * 400, size=lay.font_size)], lay.leading,
                       base_size=lay.font_size)
    para.wrap(lay.body_width, 1e9)
    total = len(para._lines)
    avail = total * lay.leading - 0.1

    canv = Canvas(io.BytesIO(), pagesize=(lay.body_width, avail))
    frame = Frame(0, 0, lay.body_width, avail, leftPadding=0, rightPadding=0,
                  topPadding=0, bottomPadding=0)
    assert frame.add(para, canv) == 0  # 前提: このぎりぎりの高さでは一括では収まらない
    S = frame.split(para, canv)
    assert len(S) >= 1
    assert frame.add(S[0], canv, trySplit=0) == 1


@pytest.mark.parametrize("preset", ["a4-38x35", "b5h-40x40"])
def test_convert_produces_pdf(tmp_path, preset):
    src = (ASSETS / "test_38x35.md").read_text(encoding="utf-8")
    out = tmp_path / f"out_{preset}.pdf"
    pages = _convert(src, preset, out)
    assert out.exists() and out.stat().st_size > 1000
    assert pages >= 1
    assert _pages(out) == pages


def test_features_build(tmp_path):
    """ルビ・脚注・数式・タスクリスト・テーブルが例外なく組める。"""
    src = (
        "# 見出し\n\n本文[^1]に{漢字|かんじ}とルビ。\n\n"
        "インライン $x^2$ とブロック:\n\n$$a^2+b^2=c^2$$\n\n"
        "- [x] 済\n- [ ] 未\n\n"
        "| A | B |\n| - | - |\n| 1 | 2 |\n\n"
        "```python\ndef f():\n    return 1\n```\n\n"
        "[^1]: 脚注本文。\n"
    )
    out = tmp_path / "features.pdf"
    pages = _convert(src, "a4-38x35", out, title="t", author="a")
    assert pages >= 1 and out.stat().st_size > 1000


def test_currency_dollar_stays_literal():
    """通貨表記の$が複数あっても dollarmath に誤認識されず地の文が保持される。"""
    lay = layout.resolve("a4-38x35")
    text = ("固定部分は、作成したWeb ACL1つあたり月額$5.00と、"
            "Web ACLに追加したルール1つあたり月額$1.00です。")
    para = next(f for f in Builder(lay).build(text + "\n") if isinstance(f, JParagraph))
    assert not any(r.image for r in para.runs)
    assert "".join(r.text for r in para.runs) == text


def test_metadata(tmp_path):
    out = tmp_path / "meta.pdf"
    _convert("# T\n\n本文。\n", "a4-38x35", out, title="マイ書籍", author="著者名")
    info = PdfReader(str(out)).metadata
    assert info.title == "マイ書籍"
    assert info.author == "著者名"


def test_merge(tmp_path):
    from reportlab.platypus import PageBreak
    lay = layout.resolve("a4-38x35")
    texts = ["# 章1\n\n本文1[^x]。\n\n[^x]: 注1。\n",
             "# 章2\n\n本文2[^y]。\n\n[^y]: 注2。\n"]

    def make():
        b = Builder(lay)
        story = []
        for i, text in enumerate(texts):
            if i:
                story.append(PageBreak())
            story.extend(b.build(text))
            b.next_file()
        return story, b

    out = tmp_path / "book.pdf"
    pages = render_passes(str(out), make, lay)
    assert pages >= 2
    # 脚注 id が衝突せず両方登録されている
    _, b = make()
    assert len(b.footnotes) == 2


def test_cli_missing_file(tmp_path, capsys):
    from md2pdf.cli import main
    rc = main([str(tmp_path / "nope.md")])
    assert rc == 1


def test_footnote_overflow_examples(tmp_path):
    """多数の長い脚注があっても例外なく変換でき、本文ブロック下部に配置される。"""
    refs = "".join(f"参照{i}[^{i}]。" for i in range(1, 11))
    defs = "\n".join(
        f"[^{i}]: 脚注{i}の本文。少し長めの説明をここに書いて二行以上にします。さらに説明。"
        for i in range(1, 11)
    )
    out = tmp_path / "fn.pdf"
    pages = _convert(f"# 見出し\n\n{refs}\n\n{defs}\n", "a4-38x35", out)
    assert pages >= 1 and out.stat().st_size > 1000


def test_svg_marker_expansion():
    """<marker>/marker-end が実体図形に展開される（svglib は marker 非対応のため）。"""
    from md2pdf.render.flowables import _preprocess_svg
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50" '
        'viewBox="0 0 100 50">'
        '<defs><marker id="a" markerWidth="10" markerHeight="7" refX="9" refY="3.5" '
        'orient="auto"><polygon points="0 0, 10 3.5, 0 7" fill="#333"/></marker></defs>'
        '<line x1="10" y1="25" x2="90" y2="25" stroke="#333" stroke-width="2" '
        'marker-end="url(#a)"/></svg>'
    ).encode("utf-8")
    out = _preprocess_svg(svg)
    assert out is not None
    text = out.decode("utf-8")
    assert "rotate(" in text          # 矢じりの配置 <g> が生成された
    assert "marker-end" not in text   # 元の marker 参照は除去された


def test_svg_with_marker_renders(tmp_path):
    """marker 付き SVG を含む Markdown が例外なく PDF 化できる。"""
    svg = tmp_path / "arrow.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="40" '
        'viewBox="0 0 120 40">'
        '<defs><marker id="a" markerWidth="10" markerHeight="7" refX="9" refY="3.5" '
        'orient="auto"><path d="M0,0 L10,3.5 L0,7 z" fill="#333"/></marker></defs>'
        '<line x1="10" y1="20" x2="110" y2="20" stroke="#333" stroke-width="2" '
        'marker-end="url(#a)"/></svg>',
        encoding="utf-8",
    )
    md = tmp_path / "doc.md"
    md.write_text(f"# 図\n\n![矢印](arrow.svg)\n", encoding="utf-8")
    lay = layout.resolve("a4-38x35")

    def make():
        b = Builder(lay, base_dir=str(tmp_path))
        return b.build(md.read_text(encoding="utf-8")), b

    out = tmp_path / "doc.pdf"
    pages = render_passes(str(out), make, lay)
    assert pages >= 1 and out.stat().st_size > 1000


# --- SVG の書体（GitHub #9） -----------------------------------------------------------

def test_svg_font_family_aliases_mapped():
    """resvg に渡す前に、別名表の font-family を同梱 Noto の family 名へ読み替える。
    引用符と空白は残し、表に無い名前と文字の本文は変えない。"""
    import xml.etree.ElementTree as ET
    from md2pdf.render.flowables import _map_svg_font_families as m
    assert m('<text font-family="Hiragino Sans">a</text>') == \
        '<text font-family="Noto Sans JP">a</text>'
    assert m('<text font-family="Arial, Roboto">a</text>') == \
        '<text font-family="Noto Sans JP, Roboto">a</text>'
    assert m("""<text font-family="'Hiragino Kaku Gothic ProN'">a</text>""") == \
        """<text font-family="'Noto Sans JP'">a</text>"""
    assert m('<text font-family="&quot;Helvetica&quot;">a</text>') == \
        '<text font-family="&quot;Noto Sans JP&quot;">a</text>'
    assert m('<text font-family="arial">a</text>') == '<text font-family="Noto Sans JP">a</text>'
    assert m('<text font-family="Hiragino Mincho ProN">a</text>') == \
        '<text font-family="Noto Serif JP">a</text>'
    assert m('<g font-family="Meiryo"><text>a</text></g>') == \
        '<g font-family="Noto Sans JP"><text>a</text></g>'
    # style 属性（' 区切りでも XML が壊れない）と <style> 要素
    styled = m("""<svg xmlns="http://www.w3.org/2000/svg">"""
               """<text style='fill:#000; font-family: "Yu Gothic", Roboto'>a</text>"""
               """<text style="font-family:'Arial' !important">b</text></svg>""")
    assert """font-family: "Noto Sans JP", Roboto'""" in styled
    assert """font-family:'Noto Sans JP' !important""" in styled
    ET.fromstring(styled)
    assert m('<style>text { font-family: "Hiragino Sans"; }</style>') == \
        '<style>text { font-family: "Noto Sans JP"; }</style>'
    # 表に無い名前、文字の本文はそのまま
    for s in ('<text font-family="Roboto">a</text>',
              '<text>font-family: Arial</text>',
              '<text>font-family="Arial"</text>'):
        assert m(s) == s


@pytest.mark.parametrize("weight", ["normal", "bold"])
def test_svg_font_family_alias_renders_gothic(tmp_path, monkeypatch, weight):
    """resvg の経路で、Hiragino Sans や Arial（<g> からの継承も）の文字がゴシックで描かれる。
    太字はゴシックの太字。"""
    pytest.importorskip("resvg_py")
    from md2pdf import cache
    from md2pdf.render.flowables import _svg_via_resvg
    monkeypatch.setattr(cache, "_CACHE_DIR", tmp_path / "cache")

    def png(attrs: str, wrap: str = "") -> bytes:
        text = (f'<text x="10" y="40" font-size="24px" font-weight="{weight}" {attrs}>'
                f'永和の書体 ABC</text>')
        if wrap:
            text = f'<g {wrap}>{text}</g>'
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="300" height="60">'
               f'<rect width="300" height="60" fill="#fff"/>{text}</svg>')
        img = _svg_via_resvg(svg.encode("utf-8"), 1000, 1000)
        assert img is not None
        return Path(img.filename).read_bytes()

    sans = png("""font-family="'Noto Sans JP'" """)
    serif = png('font-family="Noto Serif JP"')
    assert sans != serif
    assert png('font-family="Hiragino Sans"') == sans
    assert png('font-family="Arial"') == sans
    assert png("", wrap='font-family="Arial"') == sans
    assert png('font-family="Hiragino Mincho ProN"') == serif


def test_leading_zenkaku_indent():
    """段落先頭の全角スペースが字下げ（1行目先頭の全角アトム）として復元される。"""
    lay = layout.resolve("a4-38x35")
    b = Builder(lay)
    story = b.build("　字下げ段落。\n\n地付き段落。")
    paras = [f for f in story if isinstance(f, JParagraph)]
    paras[0].wrap(lay.body_width, 1e9)
    paras[1].wrap(lay.body_width, 1e9)
    assert paras[0]._lines[0].atoms[0].text == "　"   # 字下げが入る
    assert paras[1]._lines[0].atoms[0].text != "　"   # 地付きは入らない


def test_pagebreak_directive(tmp_path):
    src = "# A\n\n前\n\n<!-- pagebreak -->\n\n後\n"
    out = tmp_path / "pb.pdf"
    pages = _convert(src, "a4-38x35", out)
    assert pages == 2


# --- 実原稿で見つかった不具合の回帰テスト ----------------------------------------------

def _pdf_text(path: Path) -> str:
    """PDF 全体のテキスト（空白・改行とノンブル等の数字を除去）。"""
    import re
    text = "".join(p.extract_text() or "" for p in PdfReader(str(path)).pages)
    return re.sub(r"[\s\d]", "", text)


def _kana(n: int) -> str:
    return "".join("いろはにほへとちりぬるをわかよたれそつねならむ"[i % 23] for i in range(n))


@pytest.mark.parametrize("preset", ["a4-38x35", "b5h-40x40"])
def test_page_spanning_paragraph_not_lost(tmp_path, preset):
    """短い段落 14 個の後でページをまたぐ長い段落の全文が PDF に出る（#1）。

    旧版は split() の断片が runs=[] で、ReportLab が断片に wrap() を呼び直すと
    行が作り直されて本文が丸ごと消えていた。"""
    body = "始" + _kana(1500) + "終"
    src = "\n\n".join([f"短い段落です。{_kana(5)}。" for _ in range(14)] + [body]) + "\n"
    out = tmp_path / "span.pdf"
    pages = _convert(src, preset, out)
    assert pages >= 2
    assert body in _pdf_text(out)


def test_split_fragments_survive_rewrap():
    """split() の断片は wrap() を呼び直しても（幅が変わっても）本文を失わない（#1）。"""
    lay = layout.resolve("b5h-40x40")
    text = _kana(400)
    para = JParagraph([Run(text, size=lay.font_size)], lay.leading, base_size=lay.font_size)
    para.wrap(lay.body_width, 1e9)
    first, rest = para.split(lay.body_width, lay.leading * 4)

    def joined(p):
        return "".join(a.text for line in p._lines for a in line.atoms)

    for w in (lay.body_width, lay.body_width * 0.7):
        first.wrap(w, 1e9)
        rest.wrap(w, 1e9)
        assert joined(first) + joined(rest) == text
    first.wrap(lay.body_width, 1e9)
    assert len(first._lines) == 4 and not first._lines[-1].ragged  # 続く行は両端揃え


@pytest.mark.parametrize("preset", ["a4-38x35", "b5h-40x40"])
def test_page_spanning_code_block_not_lost(tmp_path, preset):
    """ページ下部から始まり、ページをまたぐコードブロックの全行が PDF に出る（GitHub #1）。

    旧版は CodeBlock.split() の断片が lines=[] で、wrap() の呼び直しで中身が消えていた。"""
    import re
    lay = layout.resolve(preset)
    body = "\n\n".join("　" + _kana(lay.chars_per_line * 2) for _ in range(lay.lines_per_page // 2 - 4))
    code = "\n".join(f"codeline{chr(65 + i % 26)}{chr(97 + i // 26)}" for i in range(lay.lines_per_page))
    src = f"{body}\n\n```text\n{code}\n```\n\n　後続の段落。\n"
    out = tmp_path / "code.pdf"
    pages = _convert(src, preset, out)
    assert pages >= 2
    text = re.sub(r"[·⏎]", "", _pdf_text(out))
    for i in range(lay.lines_per_page):
        assert f"codeline{chr(65 + i % 26)}{chr(97 + i // 26)}" in text
    assert "後続の段落" in text


def test_code_block_split_fragments_survive_rewrap():
    """CodeBlock.split() の断片は wrap() を呼び直しても（幅が変わっても）行を失わない（GitHub #1）。"""
    from md2pdf import config, fontreg
    from md2pdf.render.flowables import CodeBlock
    fontreg.register_fonts()
    lay = layout.resolve("b5h-40x40")
    lines = [[Run(f"line {i:02d}: sample output text", config.FONT_MONO, lay.font_size)]
             for i in range(1, 26)]
    cb = CodeBlock(lines, lay.font_size, lay.leading)
    cb.wrap(lay.body_width, 1e9)
    head, tail = cb.split(lay.body_width, lay.leading * 10)

    def joined(b):
        return "".join(r.text for line in b._visual for r in line)

    expected = "".join(r.text for line in lines for r in line)
    for w in (lay.body_width, lay.body_width * 0.4):
        head.wrap(w, 1e9)
        tail.wrap(w, 1e9)
        assert joined(head) + joined(tail) == expected
    head.wrap(lay.body_width, 1e9)
    tail.wrap(lay.body_width, 1e9)
    assert (len(head._visual), len(tail._visual)) == (9, 16)


def test_code_block_split_keeps_outer_spacing():
    """分割した前半は元の spaceBefore、後半は元の spaceAfter を持つ（GitHub #2）。"""
    from md2pdf import config, fontreg
    from md2pdf.render.flowables import CodeBlock
    fontreg.register_fonts()
    lay = layout.resolve("b5h-40x40")
    lines = [[Run(f"line {i:02d}", config.FONT_MONO, lay.font_size)] for i in range(25)]
    cb = CodeBlock(lines, lay.font_size, lay.leading)
    cb.spaceBefore = cb.spaceAfter = lay.leading * 0.3
    cb.wrap(lay.body_width, 1e9)
    head, tail = cb.split(lay.body_width, lay.leading * 10)
    assert (head.spaceBefore, head.spaceAfter) == (cb.spaceBefore, 0)
    assert (tail.spaceBefore, tail.spaceAfter) == (0, cb.spaceAfter)


def test_code_block_split_no_layout_error_at_bottom_pad():
    """行は全部入るが下の余白だけ入らない高さでも、CodeBlock.split() は [self] を返さない（GitHub #5）。

    ReportLab の Frame.add() → Frame.split() → Frame.add(trySplit=0) の手順を境界の高さで総当たりする。"""
    import io

    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import Frame

    from md2pdf import config, fontreg
    from md2pdf.render.flowables import _CODE_PAD, CodeBlock
    fontreg.register_fonts()
    lay = layout.resolve("b5h-40x40")
    w = lay.body_width

    def joined(b):
        return [r.text for line in b._visual for r in line]

    for total in range(1, 5):
        for first, last in ((True, True), (True, False), (False, True), (False, False)):
            lines = [[Run(f"line {i}", config.FONT_MONO, lay.font_size)] for i in range(total)]
            cb = CodeBlock(lines, lay.font_size, lay.leading, first=first, last=last)
            _, full = cb.wrap(w, 1e9)
            pad_top = _CODE_PAD if first else 0.0
            heights = {i * 0.25 for i in range(int(full / 0.25) + 1)}
            for n in range(total + 1):
                heights |= {pad_top + n * lay.leading + d for d in (-1e-3, 0.0, 1e-3)}
            for h in sorted(x for x in heights if 0 < x < full):
                canv = Canvas(io.BytesIO(), pagesize=(w, h))

                def frame():
                    return Frame(0, 0, w, h, leftPadding=0, rightPadding=0,
                                 topPadding=0, bottomPadding=0)

                fr = frame()
                if fr.add(cb, canv):
                    continue
                S = fr.split(cb, canv)
                assert cb not in S, (total, first, last, h)
                if S:
                    assert frame().add(S[0], canv, trySplit=0) == 1, (total, first, last, h)
                    assert sum((joined(s) for s in S), []) == joined(cb)


def test_code_block_at_page_bottom_moves_or_splits(tmp_path):
    """ページ末尾で行は入るが下の余白が入らないコードブロック: 1 行なら次ページへ送り、
    2 行以上なら最後の行を次ページへ送って変換を続ける（GitHub #5）。"""
    lay = layout.resolve("b5h-40x40")
    filler = "あ" * lay.chars_per_line

    out = tmp_path / "one.pdf"
    assert _convert(filler * 38 + "\n\n```\ncode\n```\n", "b5h-40x40", out) == 2
    pages = [p.extract_text() or "" for p in PdfReader(str(out)).pages]
    assert "code" not in pages[0] and "code" in pages[1]

    out = tmp_path / "two.pdf"
    assert _convert(filler * 37 + "\n\n```\ncodeA\ncodeB\n```\n", "b5h-40x40", out) == 2
    pages = [p.extract_text() or "" for p in PdfReader(str(out)).pages]
    assert "codeA" in pages[0] and "codeB" not in pages[0]
    assert "codeB" in pages[1]


def test_split_fragment_footnote_ids():
    """分割後の後半にある脚注参照は後半の断片に属する（#8）。"""
    lay = layout.resolve("b5h-40x40")
    src = f"{_kana(100)}[^a]{_kana(300)}[^b]\n\n[^a]: 前半の注。\n[^b]: 後半の注。\n"
    b = Builder(lay)
    para = next(f for f in b.build(src) if isinstance(f, JParagraph))
    assert para.footnote_ids == [0, 1]
    para.wrap(lay.body_width, 1e9)
    first, rest = para.split(lay.body_width, lay.leading * 4)
    assert first.footnote_ids == [0]
    assert rest.footnote_ids == [1]


def _heavy_footnote_src(n_paras: int = 24) -> str:
    paras, defs = [], []
    k = 0
    for i in range(n_paras):
        refs = []
        for _ in range(1 + i % 3):
            k += 1
            refs.append(f"[^{k}]")
            defs.append(f"[^{k}]: 脚注{k}。" + _kana(40 + (k * 37) % 160))
        cut = 60 + (i * 53) % 200
        body = _kana(320 + (i * 71) % 300)
        paras.append(body[:cut] + refs[0] + body[cut:] + "".join(refs[1:]) + "。")
    return "# 見出し\n\n" + "\n\n".join(paras) + "\n\n" + "\n".join(defs) + "\n"


@pytest.mark.parametrize("preset", ["a4-38x35", "b5h-40x40"])
def test_footnotes_single_pass_no_overlap_no_overreserve(tmp_path, preset):
    """脚注の多い文書で、各ページの予約＝必要高、脚注と本文が重ならない、警告なし（#2 #3）。"""
    lay = layout.resolve(preset)
    src = _heavy_footnote_src()
    stats: dict = {}

    def make():
        b = Builder(lay)
        return b.build(src), b

    out = tmp_path / "fn.pdf"
    pages = render_passes(str(out), make, lay, stats=stats)
    assert pages >= 3
    assert stats["passes"] == 1
    assert stats["warnings"] == []
    fn_pages = 0
    for page, s in stats["pages"].items():
        assert not s["overlap"], page
        assert abs(s["reserve"] - s["required"]) <= lay.leading, page
        if s["fn_top"] is not None:
            fn_pages += 1
            assert s["body_bottom"] >= s["fn_top"], page
    assert fn_pages >= 3
    n_fn = src.count("\n[^")
    assert _pdf_text(out).count("脚注。") == n_fn  # 全脚注が 1 回ずつ出力されている


def test_footnotes_in_list_and_blockquote_are_drawn(tmp_path):
    """箇条書き・引用の中の脚注参照も脚注として配置される。"""
    src = ("- 項目[^a]です。\n\n> 引用[^b]です。\n\n"
           "[^a]: りすとのちゅう。\n[^b]: いんようのちゅう。\n")
    out = tmp_path / "nested.pdf"
    _convert(src, "a4-38x35", out)
    text = _pdf_text(out)
    assert "りすとのちゅう。" in text
    assert "いんようのちゅう。" in text


def test_long_url_wraps_within_line():
    """行幅を超える URL は区切り文字の後で折り返し、ハイフンを足さない。"""
    lay = layout.resolve("b5h-40x40")
    url = ("https://docs.example.com/product/latest/developerguide/"
           "managed-rule-groups-use-case-and-something-very-very-long.html")
    b = Builder(lay)
    b.build(f"本文[^1]。\n\n[^1]: 脚注A {url}\n")
    fn = b.styles.footnote
    para = JParagraph(b.footnotes[0][1], fn.leading, base_size=fn.size)
    para.wrap(lay.body_width, 1e9)
    assert len(para._lines) >= 2
    assert all(line.width <= lay.body_width + 0.2 for line in para._lines)
    joined = "".join(a.text for line in para._lines for a in line.atoms)
    assert joined == f"脚注A {url}"


def test_long_word_without_break_chars_split_per_char():
    lay = layout.resolve("b5h-40x40")
    word = "x" * 300
    para = JParagraph([Run(word, size=lay.font_size)], lay.leading, base_size=lay.font_size)
    para.wrap(lay.body_width, 1e9)
    assert all(line.width <= lay.body_width + 0.2 for line in para._lines)
    assert "".join(a.text for line in para._lines for a in line.atoms) == word


def test_consecutive_footnote_refs_are_separated():
    """[^1][^2] は上付きの「1,2」になり「12」と読めない（#6）。"""
    lay = layout.resolve("a4-38x35")
    para = next(f for f in Builder(lay).build("本文です[^1][^2]。\n\n[^1]: A\n[^2]: B\n")
                if isinstance(f, JParagraph))
    sup = "".join(r.text for r in para.runs if r.sup)
    assert sup == "1,2"


def test_cli_merge_missing_input_fails(tmp_path):
    """--merge で入力が見つからなければ変換せず終了コード 1（#4）。"""
    from md2pdf.cli import main
    ok = tmp_path / "ok.md"
    ok.write_text("# A\n\n本文。\n", encoding="utf-8")
    out = tmp_path / "x.pdf"
    assert main(["--merge", "-o", str(out), str(tmp_path / "nope.md")]) == 1
    assert main(["--merge", "-o", str(out), str(tmp_path / "nope.md"), str(ok)]) == 1
    assert not out.exists()
    assert main(["--merge", "-o", str(out), str(ok)]) == 0
    assert out.exists()


def test_cli_output_without_merge(tmp_path):
    """--merge なしの -o: 入力 1 件ならそこへ出力、複数ならエラー（#7）。"""
    from md2pdf.cli import main
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    for p in (a, b):
        p.write_text("本文。\n", encoding="utf-8")
    out = tmp_path / "sub.pdf"
    assert main(["-o", str(out), str(a)]) == 0
    assert out.exists() and not a.with_suffix(".pdf").exists()
    with pytest.raises(SystemExit) as e:
        main(["-o", str(out), str(a), str(b)])
    assert e.value.code == 2


def _alert_box(src: str):
    from md2pdf.render.flowables import _Container
    story = Builder(layout.resolve("a4-38x35")).build(src)
    assert story and isinstance(story[0], _Container)
    return story[0]


@pytest.mark.parametrize("marker,label", [
    ("NOTE", "補足"), ("TIP", "ヒント"), ("IMPORTANT", "重要"),
    ("WARNING", "警告"), ("CAUTION", "注意"), ("tip", "ヒント"),
])
def test_gfm_alert_types(tmp_path, marker, label):
    """GFM アラートは種類ラベル付きで組まれ、[!…] マーカーは本文に残らない。"""
    src = f"> [!{marker}]\n> アラート本文です。\n"
    box = _alert_box(src)
    assert box.kind == marker.lower()
    out = tmp_path / "alert.pdf"
    _convert(src, "a4-38x35", out)
    text = _pdf_text(out)
    assert label in text and "アラート本文です。" in text
    assert "[!" not in text


def test_gfm_alert_blank_line_after_marker():
    """マーカー行の後に空行を挟んだ段落・後続ブロックもアラート本文になる。"""
    box = _alert_box("> [!NOTE]\n>\n> 段落です。\n>\n> - 項目\n")
    assert box.kind == "note"
    assert len(box.children) == 3  # タイトル・段落・リスト項目


@pytest.mark.parametrize("src", [
    "> [!WARNING] 同じ行の本文\n",
    "> [!FOO]\n> 未知の種類\n",
    "> [!NOTE]\n",
])
def test_gfm_alert_not_matched(tmp_path, src):
    """同一行本文・未知の種類・本文なしは通常の引用で、マーカーが文字として残る。"""
    box = _alert_box(src)
    assert not hasattr(box, "kind")
    out = tmp_path / "quote.pdf"
    _convert(src, "a4-38x35", out)
    assert "[!" in _pdf_text(out)


def test_gfm_alert_zenkaku_indent():
    """マーカー次行の全角スペース字下げが保持される。"""
    box = _alert_box("> [!NOTE]\n> 　字下げした本文。\n")
    para = box.children[1]
    assert isinstance(para, JParagraph)
    text = "".join(r.text for r in para.runs)
    assert text.startswith("　字") and not text.startswith("　　")


def test_gfm_alert_title_not_orphaned():
    """ページ末にタイトル行しか入らない場合は分割せず丸ごと次ページへ送る。"""
    lay = layout.resolve("a4-38x35")
    box = _alert_box("> [!NOTE]\n> " + _kana(38 * 5) + "\n")
    w = lay.body_width
    box.wrap(w, lay.body_height)
    title_only = box.pad * 2 + lay.leading + 1.0
    assert box.split(w, title_only) == []
    parts = box.split(w, title_only + lay.leading * 2)
    assert len(parts) == 2 and len(parts[0].children) == 2
    assert parts[0].keep_head == 1 and parts[1].keep_head == 0


def test_gfm_alert_page_spanning_and_footnote(tmp_path):
    """複数ページに跨るアラートの本文が欠落せず、中の脚注も描画される。"""
    body = _kana(38 * 50)
    src = f"> [!WARNING]\n> {body}[^w]\n\n[^w]: あらーとのちゅう。\n"
    out = tmp_path / "long.pdf"
    pages = _convert(src, "a4-38x35", out)
    assert pages >= 2
    text = _pdf_text(out)
    assert body in text
    assert "あらーとのちゅう。" in text


def _para_runs(src: str, preset: str = "a4-38x35") -> list[list[Run]]:
    lay = layout.resolve(preset)
    return [f.runs for f in Builder(lay).build(src) if isinstance(f, JParagraph)]


def test_u_tag_underlines_runs():
    """<u>…</u> の間だけ下線が付き、タグ文字は本文に漏れない。"""
    (runs,) = _para_runs("前<u>下線</u>後\n")
    assert "".join(r.text for r in runs) == "前下線後"
    assert [(r.text, r.underline) for r in runs] == [
        ("前", False), ("下線", True), ("後", False)]


def test_u_tag_with_bold_ruby_code_link():
    (runs,) = _para_runs("<u>**太字**と{漢字|かんじ}と`code`と[リンク](https://e.x)</u>外\n")
    by_text = {r.text: r for r in runs}
    assert by_text["太字"].underline and by_text["太字"].font != by_text["と"].font
    assert by_text["漢字"].underline and by_text["漢字"].ruby == "かんじ"
    assert by_text["code"].underline and by_text["code"].bg is not None
    assert by_text["リンク"].underline and by_text["リンク"].link == "https://e.x"
    assert not by_text["外"].underline


@pytest.mark.parametrize("src", ['<U>大</U>\n', '<u class="x">大</u>\n', '<u >大</u >\n'])
def test_u_tag_case_and_attrs(src):
    (runs,) = _para_runs(src)
    assert [(r.text, r.underline) for r in runs] == [("大", True)]


def test_u_tag_unclosed_does_not_leak():
    """閉じ忘れの <u> は段落末で打ち切る。余分な </u> は無視する。"""
    a, b = _para_runs("<u>開いたまま\n\n次の段落</u>と</u>余分\n")
    assert all(r.underline for r in a if r.text)
    assert not any(r.underline for r in b)
    assert "".join(r.text for r in b) == "次の段落と余分"


def test_38x35_underline_grid_exact():
    """test_38x35.md の下線テスト: 38 字 × 35 行のまま、各行の下線字数が想定どおり。"""
    src = (ASSETS / "test_38x35.md").read_text(encoding="utf-8")
    i = src.find("-->", src.find("## 下線テスト")) + len("-->")
    lay = layout.resolve("a4-38x35")
    para = next(f for f in Builder(lay).build(src[i:]) if isinstance(f, JParagraph))
    para.wrap(lay.body_width, 1e9)
    chars = [sum(len(a.text) for a in line.atoms) for line in para._lines]
    under = [sum(len(a.text) for a in line.atoms if a.run.underline)
             for line in para._lines]
    assert len(para._lines) == 35
    assert chars == [38] * 35
    # 1 全体 / 5 複数区間 / 8 ルビ / 10 入れ子 / 13 余分な </u> / 14〜16 行またぎ / 17〜 16 字ずつ
    assert under == [38, 10, 10, 10, 16, 10, 6, 3, 10, 12, 10, 10, 0, 8, 38, 8] + [16] * 19


def test_u_tag_not_confused_with_other_tags():
    (runs,) = _para_runs("<ul>a</ul>と<b>b</b>\n")
    assert not any(r.underline for r in runs)


def test_u_tag_in_html_block():
    (runs,) = _para_runs("<u>\n下線ブロック\n</u>\n")
    assert [(r.text, r.underline) for r in runs] == [("下線ブロック", True)]
    (runs,) = _para_runs("<p>前<u>中</u>後</p>\n")
    assert [(r.text, r.underline) for r in runs] == [
        ("前", False), ("中", True), ("後", False)]


def test_u_tag_keeps_grid():
    """下線は字幅を変えない: 38 字の段落は 1 行 38 字のまま。"""
    lay = layout.resolve("a4-38x35")
    text = "あ" * 10 + "<u>" + "い" * 18 + "</u>" + "う" * 10
    para = next(f for f in Builder(lay).build(text + "\n") if isinstance(f, JParagraph))
    para.wrap(lay.body_width, 1e9)
    assert [len(line.atoms) for line in para._lines] == [38]


class _LineRecorder:
    """JParagraph.draw が引く線だけを記録する偽キャンバス。"""

    def __init__(self):
        self.lines = []

    def line(self, x1, y1, x2, y2):
        self.lines.append((x1, x2))

    def __getattr__(self, name):
        return lambda *a, **k: None


def test_u_underline_continuous_when_justified():
    """両端揃えで字間が空いても、下線区間は途切れずにつながる。"""
    lay = layout.resolve("a4-38x35")
    # 2 行目に送られる 1 行目は ragged でないので字間 extra が入る
    text = "<u>" + "あ" * 30 + "abc " * 6 + "</u>"
    para = next(f for f in Builder(lay).build(text + "\n") if isinstance(f, JParagraph))
    para.wrap(lay.body_width, 1e9)
    assert len(para._lines) >= 2
    para.canv = _LineRecorder()
    para._draw_line(para._lines[0], 0.0)
    segs = para.canv.lines
    assert len(segs) == len(para._lines[0].atoms)
    for (_, end), (start, _) in zip(segs, segs[1:]):
        assert abs(end - start) < 1e-6


class _TextRecorder:
    """JParagraph.draw が置く文字列の x 位置だけを記録する偽キャンバス。"""

    def __init__(self):
        self.xs = []

    def drawString(self, x, y, text):
        self.xs.append(x)

    def __getattr__(self, name):
        return lambda *a, **k: None


def _drawn_gaps(para, line) -> list:
    """行を描いたときに原子の間へ実際に入った字間（pt）。ルビ・画像を含まない行に使う。"""
    para.canv = _TextRecorder()
    para._draw_line(line, 0.0)
    xs = para.canv.xs
    assert len(xs) == len(line.atoms)
    return [xs[i + 1] - (xs[i] + a.width) for i, a in enumerate(line.atoms[:-1])]


_LONG_CODE = "`example-sample-log-group-name-for-repro`"


@pytest.mark.parametrize("src", [
    f"1. 手順の項目：同じように、項目の文の途中で長い識別子 {_LONG_CODE} を開きます。\n",
    f"段落：同じように、項目の文の途中で長い識別子でございますね {_LONG_CODE} を開きます。\n",
])
def test_long_inline_code_does_not_spread_previous_line(src):
    """次の行の頭へ送られた長いインラインコードの前の行は、字間を広げず左寄せで組む（GitHub #4）。"""
    lay = layout.resolve("b5h-40x40")
    (f,) = Builder(lay).build(src)
    f.wrap(lay.body_width, 1e9)
    para = f if isinstance(f, JParagraph) else f.para
    assert len(para._lines) == 2 and not para._lines[0].ragged  # 行の分け方は変えない
    assert para._lines[1].atoms[0].run.bg is not None           # コードは 2 行目の頭
    assert all(abs(g) < 1e-6 for g in _drawn_gaps(para, para._lines[0]))


@pytest.mark.parametrize("src", [
    "あ" * 39 + "「い」" + "う" * 10,   # 行末禁則で「を次行へ送る
    "あ" * 39 + "Python" + "う" * 10,   # 短い欧文語を次行へ送る
])
def test_justify_kept_for_kinsoku_and_short_word(src):
    """禁則の追い出しや短い欧文語の送りで空いた行は、従来どおり両端揃え（GitHub #4）。"""
    lay = layout.resolve("b5h-40x40")
    para = next(f for f in Builder(lay).build(src + "\n") if isinstance(f, JParagraph))
    para.wrap(lay.body_width, 1e9)
    line = para._lines[0]
    assert len(line.atoms) == 39
    gaps = _drawn_gaps(para, line)
    assert min(gaps) > 0
    assert abs(para.canv.xs[-1] + line.atoms[-1].width - para._width) < 1e-6  # 右端がそろう


def _line_text(line) -> str:
    return "".join(a.text for a in line.atoms)


_KINSOKU_TABLE = """| 項目 | 名前 | 説明 |
| --- | --- | --- |
| 社内の開発用のアップデーター | a | b |
| 開発用のサーバーのアップデーター | a | b |
| 社内の開発用のアップデータ。 | a | b |
"""


def test_kinsoku_squeezed_into_table_cell():
    """表のセルの行末に来た行頭禁則の「ー」は、字間を詰めてセルの幅に収める。句読点はぶら下げ（GitHub #6）。"""
    from reportlab.platypus import Table
    lay = layout.resolve("b5h-40x40")
    (tbl,) = [f for f in Builder(lay).build(_KINSOKU_TABLE) if isinstance(f, Table)]
    tbl.wrap(lay.body_width, 1e9)
    cells = [row[0][0] for row in tbl._cellvalues[1:]]  # wrap 後のセルは _ExpandedCellTuple
    assert [[_line_text(line) for line in c._lines] for c in cells] == [  # 改行位置は変えない
        ["社内の開発用のアップデーター"],
        ["開発用のサーバーのアップデー", "ター"],
        ["社内の開発用のアップデータ。"],
    ]
    for c in cells[:2]:
        line = c._lines[0]
        gaps = _drawn_gaps(c, line)
        assert max(gaps) < 0 and max(gaps) - min(gaps) < 1e-6  # 均等に詰める
        assert abs(c.canv.xs[-1] + line.atoms[-1].width - c._width) < 1e-6  # 右端がセルの幅にそろう
    c = cells[2]
    line = c._lines[0]
    assert all(abs(g) < 1e-6 for g in _drawn_gaps(c, line))  # 詰めない
    assert c.canv.xs[-1] + line.atoms[-1].width > c._width  # 「。」はぶら下げ


@pytest.mark.parametrize("align", ["left", "center", "right", "justify"])
def test_kinsoku_squeeze_fits_line_in_any_align(align):
    """本文の行頭禁則の追い込みも、揃えによらず行の幅に収める。改行位置は変えない（GitHub #6）。"""
    lay = layout.resolve("b5h-40x40")
    Builder(lay)  # フォント登録
    para = JParagraph([Run("あ" * 40 + "ー" + "う" * 5, size=lay.font_size)], lay.leading,
                      align=align, base_size=lay.font_size)
    para.wrap(lay.body_width, 1e9)
    line = para._lines[0]
    assert len(line.atoms) == 41
    gaps = _drawn_gaps(para, line)
    assert max(gaps) < 0 and max(gaps) - min(gaps) < 1e-6
    assert abs(para.canv.xs[0]) < 1e-6
    assert abs(para.canv.xs[-1] + line.atoms[-1].width - para._width) < 1e-6


def test_kinsoku_punct_hangs_in_body():
    """本文の行末の句読点は従来どおりぶら下げる: 字間を詰めず、本文の幅の外に置く（GitHub #6）。"""
    lay = layout.resolve("b5h-40x40")
    para = next(f for f in Builder(lay).build("あ" * 40 + "。" + "う" * 5 + "\n")
                if isinstance(f, JParagraph))
    para.wrap(lay.body_width, 1e9)
    line = para._lines[0]
    assert len(line.atoms) == 41
    assert all(abs(g) < 1e-6 for g in _drawn_gaps(para, line))
    assert abs(para.canv.xs[-1] - para._width) < 1e-6


@pytest.mark.parametrize("text, lines", [
    ("あいうえー", ["あいう", "えー"]),       # 前の字といっしょに送る（追い出し）
    ("あい「うー」", ["あい", "「うー」"]),   # その前の開き括弧も送る
    ("あいうえ。", ["あいうえ。"]),           # 句読点はぶら下げ
    ("ーーーーー", ["ーーーーー"]),           # 行頭に立てる字がない → 送らずに残す
])
def test_kinsoku_push_out_in_narrow_line(text, lines):
    """詰めが 1 間 0.1 字を超える短い行（狭い表セル等）は、追い込まずに追い出す（GitHub #6）。"""
    Builder(layout.resolve("b5h-40x40"))  # フォント登録
    para = JParagraph([Run(text, size=10.0)], 14.0, base_size=10.0)
    para.wrap(40.0, 1e9)  # 4 字幅
    assert [_line_text(line) for line in para._lines] == lines


def test_kinsoku_squeeze_capped_when_nothing_to_push():
    """送れずに残した行も、字間の詰めは 1 間 0.1 字で止める（字が重ならない）（GitHub #6）。"""
    Builder(layout.resolve("b5h-40x40"))  # フォント登録
    para = JParagraph([Run("ー" * 5, size=10.0)], 14.0, base_size=10.0)
    para.wrap(40.0, 1e9)
    assert all(abs(g + 1.0) < 1e-6 for g in _drawn_gaps(para, para._lines[0]))


class _RectRecorder(_TextRecorder):
    """JParagraph.draw が描く背景の枠（左右端）と文字列の x 位置を記録する偽キャンバス。"""

    def __init__(self):
        super().__init__()
        self.rects = []

    def roundRect(self, x, y, w, h, r, stroke=1, fill=1):
        self.rects.append((x, x + w))


def _code_boxes(para, line) -> list:
    """行を描いたときのインラインコードの枠と、各枠が覆うべき範囲（コードの原子の左端〜右端 ± pad）。"""
    para.canv = _RectRecorder()
    para._draw_line(line, 0.0)
    xs = para.canv.xs
    assert len(xs) == len(line.atoms)
    code = [i for i, a in enumerate(line.atoms) if a.run.bg is not None]
    pad = line.atoms[code[0]].run.size * 0.12
    return para.canv.rects, (xs[code[0]] - pad, xs[code[-1]] + line.atoms[code[-1]].width + pad)


@pytest.mark.parametrize("src", [
    "　一覧は、コマンド `ls -l /tmp` で確かめます。\n",   # 空白を含む
    "　置き換える値は `<ファイル名>` です。\n",            # 和文を含む
    "　空白のないコードは `ls` のように1つの枠になります。\n",
])
def test_inline_code_bg_one_box(src):
    """空白や和文を含むインラインコードも、背景は語・字ごとに分けず 1 つの枠で描く（GitHub #7）。"""
    lay = layout.resolve("a4-38x35")
    para = next(f for f in Builder(lay).build(src) if isinstance(f, JParagraph))
    para.wrap(lay.body_width, 1e9)
    (line,) = para._lines
    rects, span = _code_boxes(para, line)
    assert len(rects) == 1
    assert all(abs(a - b) < 1e-6 for a, b in zip(rects[0], span))


def test_inline_code_bg_box_per_line():
    """行をまたぐインラインコードは、行ごとに 1 つの枠。両端揃えの字間も枠に含める（GitHub #7）。"""
    lay = layout.resolve("a4-38x35")
    para = next(f for f in Builder(lay).build("あ" * 34 + "`ls -l /tmp`です。\n")
                if isinstance(f, JParagraph))
    para.wrap(lay.body_width, 1e9)
    first, second = para._lines
    # 前提: コードの中の空白で折り返し、1 行目は両端揃えで字間が入る
    assert _line_text(first).endswith("ls -l") and _line_text(second).startswith("/tmp")
    assert not first.ragged and min(_drawn_gaps(para, first)) > 0
    for line in (first, second):
        rects, span = _code_boxes(para, line)
        assert len(rects) == 1
        assert all(abs(a - b) < 1e-6 for a, b in zip(rects[0], span))


def test_inline_code_bg_separate_spans():
    """別々のインラインコードは、同じ行にあってもそれぞれの枠で描く（GitHub #7）。"""
    lay = layout.resolve("a4-38x35")
    para = next(f for f in Builder(lay).build("`ls -l` と `<ファイル名>` を使う。\n")
                if isinstance(f, JParagraph))
    para.wrap(lay.body_width, 1e9)
    para.canv = _RectRecorder()
    para._draw_line(para._lines[0], 0.0)
    assert len(para.canv.rects) == 2


_LINK_BODY_URL = "https://www.example.org/body/link.html"
_LINK_FN_URL = "https://www.example.org/docs/a/rather/long/path/to/a/page.html"
_LINK_SRC = (
    "# Footnote link test\n\n"
    f"This paragraph has a link in the body: <{_LINK_BODY_URL}>.\n\n"
    "This paragraph has a footnote with a URL.[^1]\n\n"
    f"[^1]: See <{_LINK_FN_URL}> for details.\n"
)


def _link_annots(page) -> list[tuple[str, tuple[float, float, float, float]]]:
    """ページのリンク注釈の (URI, /Rect) の一覧。"""
    out = []
    for ref in page.get("/Annots") or []:
        annot = ref.get_object()
        if annot.get("/Subtype") == "/Link":
            out.append((str(annot["/A"]["/URI"]), tuple(float(v) for v in annot["/Rect"])))
    return out


def _link_annots_of(tmp_path: Path, src: str, preset: str = "a4-38x35"):
    out = tmp_path / "link.pdf"
    _convert(src, preset, out)
    return _link_annots(PdfReader(str(out)).pages[0])


@pytest.mark.parametrize("preset", ["a4-38x35", "b5h-40x40"])
def test_link_annotation_over_text(tmp_path, preset):
    """リンクの注釈は、本文でも脚注でもリンクの文字の上に置く（GitHub #8）。"""
    out = tmp_path / "link.pdf"
    _convert(_LINK_SRC, preset, out)
    page = PdfReader(str(out)).pages[0]
    annots = _link_annots(page)
    # 前提: どちらの URL も 1 行に収まる（注釈は 1 つずつ）
    assert sorted(u for u, _ in annots) == sorted([_LINK_BODY_URL, _LINK_FN_URL])
    # 本文の枠（脚注も枠の下端に組む）の内側にある。旧版はページの左下の余白に置いていた
    fx, fy, fw, fh = layout.resolve(preset).frame
    for _, (x0, y0, x1, y1) in annots:
        assert fx - 2 <= x0 < x1 <= fx + fw + 2
        assert fy - 2 <= y0 < y1 <= fy + fh + 2
    # URL の文字の原点が注釈の矩形に入り、どの注釈も URL の文字を覆う
    origins = _stamp_positions(page, "https://")
    assert len(origins) == 2

    def inside(o, r):
        return r[0] - 0.01 <= o[0] < r[2] and r[1] <= o[1] <= r[3]

    assert all(any(inside(o, r) for _, r in annots) for o in origins)
    assert all(any(inside(o, r) for o in origins) for _, r in annots)


@pytest.mark.parametrize("src,n_cjk", [
    ("　詳しくは[公式サイト](https://e.x)を見てください。\n", 5),       # 和文は 1 字 1 アトム
    ("　詳しくは[**太字**と通常](https://e.x)を見てください。\n", 5),   # 太字で Run が分かれる
    ("　詳しくは [the official site](https://e.x) を見てください。\n", 0),  # 空白を含む
])
def test_link_one_annotation(tmp_path, src, n_cjk):
    """1 つのリンクは、字・語・Run ごとに分けず 1 つの注釈にする（GitHub #8）。"""
    lay = layout.resolve("a4-38x35")
    annots = _link_annots_of(tmp_path, src)
    assert len(annots) == 1
    uri, (x0, _, x1, _) = annots[0]
    assert uri == "https://e.x"
    assert x1 - x0 >= n_cjk * lay.font_size - 0.01


def test_link_annotation_per_line(tmp_path):
    """行をまたぐリンクは、行ごとに 1 つの注釈（GitHub #8）。"""
    lay = layout.resolve("a4-38x35")
    annots = _link_annots_of(tmp_path, "あ" * 35 + "[いいいいいい](https://e.x)です。\n")
    assert len(annots) == 2
    (u1, r1), (u2, r2) = sorted(annots, key=lambda a: -a[1][1])  # 上の行から
    assert u1 == u2 == "https://e.x"
    fx = lay.frame[0]
    # 1 行目は「いいい」で行末まで、2 行目は行頭から「いいい」
    assert abs(r1[0] - (fx + 35 * lay.font_size)) < 0.01
    assert abs(r1[2] - (fx + lay.body_width)) < 0.01
    assert abs(r2[0] - fx) < 0.01
    assert abs(r2[2] - (fx + 3 * lay.font_size)) < 0.01


def _three_pages() -> str:
    return "\n\n".join(f"段落{i}。" + "本文" * 300 for i in range(6)) + "\n"


def test_start_page_nombre_and_labels(tmp_path):
    """--start-page: ノンブルと PDF ページラベルが指定番号から始まり、戻り値は物理ページ数。"""
    out = tmp_path / "s.pdf"
    pages = _convert(_three_pages(), "a4-38x35", out, start_page=21)
    reader = PdfReader(str(out))
    assert pages == len(reader.pages) >= 2
    assert list(reader.page_labels) == [str(21 + i) for i in range(pages)]
    for i, page in enumerate(reader.pages):
        last = page.extract_text().strip().splitlines()[-1]
        assert last.strip() == str(21 + i)


def test_start_page_default_has_no_labels(tmp_path):
    """既定（1 始まり）では /PageLabels を付けず、従来どおりの出力になる。"""
    out = tmp_path / "d.pdf"
    _convert(_three_pages(), "a4-38x35", out)
    reader = PdfReader(str(out))
    assert "/PageLabels" not in reader.trailer["/Root"]
    assert reader.pages[1].extract_text().strip().splitlines()[-1].strip() == "2"


def test_cli_start_page_chains(tmp_path):
    """--merge なしの複数入力では 2 件目以降が前ファイルに続く番号から始まる。"""
    from md2pdf.cli import main
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    a.write_text(_three_pages(), encoding="utf-8")
    b.write_text("本文。\n", encoding="utf-8")
    assert main(["--start-page", "5", str(a), str(b)]) == 0
    n = _pages(a.with_suffix(".pdf"))
    assert PdfReader(str(a.with_suffix(".pdf"))).page_labels[0] == "5"
    assert PdfReader(str(b.with_suffix(".pdf"))).page_labels[0] == str(5 + n)


def test_cli_without_start_page_does_not_chain(tmp_path):
    """--start-page なしの複数入力は従来どおり各ファイル 1 始まり。"""
    from md2pdf.cli import main
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    a.write_text(_three_pages(), encoding="utf-8")
    b.write_text("本文。\n", encoding="utf-8")
    assert main([str(a), str(b)]) == 0
    text = PdfReader(str(b.with_suffix(".pdf"))).pages[0].extract_text()
    assert text.strip().splitlines()[-1].strip() == "1"


def test_cli_start_page_merge(tmp_path):
    """--merge --start-page: 結合 PDF 全体の通し番号が指定番号から始まる。"""
    from md2pdf.cli import main
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    for p in (a, b):
        p.write_text("本文。\n", encoding="utf-8")
    out = tmp_path / "m.pdf"
    assert main(["--merge", "--start-page", "3", "-o", str(out), str(a), str(b)]) == 0
    assert list(PdfReader(str(out)).page_labels) == ["3", "4"]


def test_cli_start_page_invalid(tmp_path):
    """--start-page は 1 以上。"""
    from md2pdf.cli import main
    a = tmp_path / "a.md"
    a.write_text("本文。\n", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        main(["--start-page", "0", str(a)])
    assert e.value.code == 2


# --- 作成日時・原稿更新日時（--timestamp / --source-date） ----------------------------------

_EPOCH = 1793612345  # SOURCE_DATE_EPOCH で日時を固定（ReportLab は UTC で扱う）
_MTIME_A = 1790000000
_MTIME_B = 1791000000


def _stamp_text() -> str:
    import time
    return time.strftime("出力: %Y-%m-%d %H:%M", time.gmtime(_EPOCH))


def _source_text(mtime: float) -> str:
    import time
    return time.strftime("原稿更新: %Y-%m-%d %H:%M", time.localtime(mtime))


def _stamp_positions(page, label: str = "出力") -> list[tuple[float, float]]:
    pos: list[tuple[float, float]] = []

    def visit(text, cm, tm, font_dict, font_size):
        if label in text:
            pos.append((cm[0] * tm[4] + cm[2] * tm[5] + cm[4],
                        cm[1] * tm[4] + cm[3] * tm[5] + cm[5]))

    page.extract_text(visitor_text=visit)
    return pos


def _convert_with_source(src: str, preset: str, out: Path, mtime: float, **kw) -> int:
    from md2pdf.document import SourceDate
    lay = layout.resolve(preset)

    def make():
        b = Builder(lay)
        return [SourceDate(mtime)] + b.build(src), b

    return render_passes(str(out), make, lay, **kw)


def _footnote_src() -> str:
    body = "\n\n".join(f"段落{i}。" + "本文" * 200 + (f"参照[^{i}]。" if i % 2 == 0 else "")
                       for i in range(8))
    notes = "\n\n".join(f"[^{i}]: 脚注{i}。" + "説明" * 40 for i in range(0, 8, 2))
    return body + "\n\n" + notes + "\n"


def _long_first_para() -> str:
    """最初の段落が 1 ページに収まらない原稿（--merge で 2 件目の先頭ページが断片だけになる）。"""
    return "冒頭" + "本文" * 800 + "\n\n" + _three_pages()


@pytest.mark.parametrize("preset", ["a4-38x35", "b5h-40x40"])
def test_timestamp_bottom_right(tmp_path, monkeypatch, preset):
    """--timestamp: 全ページ右下（ノンブルと同じ高さ・中央より右）に作成日時が入り、メタデータと一致する。"""
    monkeypatch.setenv("SOURCE_DATE_EPOCH", str(_EPOCH))
    out = tmp_path / "t.pdf"
    _convert(_three_pages(), preset, out, timestamp=True)
    reader = PdfReader(str(out))
    lay = layout.resolve(preset)
    x, y, w, _ = lay.frame
    page_w, _ = lay.page_size
    assert len(reader.pages) >= 2
    for page in reader.pages:
        assert _stamp_text() in page.extract_text()
        pos = _stamp_positions(page)
        assert len(pos) == 1
        sx, sy = pos[0]
        assert page_w / 2 < sx < x + w
        assert abs(sy - max(14.0, y * 0.45)) < 0.5
    created = reader.metadata.creation_date.strftime("出力: %Y-%m-%d %H:%M")
    assert created == _stamp_text()


@pytest.mark.parametrize("preset", ["a4-38x35", "b5h-40x40"])
def test_source_date_bottom_right(tmp_path, preset):
    """SourceDate のみ: 原稿の更新日時がノンブルと同じ高さの右下に 1 行で入る。"""
    out = tmp_path / "s.pdf"
    _convert_with_source(_three_pages(), preset, out, _MTIME_A)
    lay = layout.resolve(preset)
    x, y, w, _ = lay.frame
    page_w, _ = lay.page_size
    reader = PdfReader(str(out))
    assert len(reader.pages) >= 2
    for page in reader.pages:
        assert _source_text(_MTIME_A) in page.extract_text()
        assert "出力:" not in page.extract_text()
        (sx, sy), = _stamp_positions(page, "原稿更新")
        assert page_w / 2 < sx < x + w
        assert abs(sy - max(14.0, y * 0.45)) < 0.5


@pytest.mark.parametrize("preset", ["a4-38x35", "b5h-40x40"])
def test_stamps_two_lines(tmp_path, monkeypatch, preset):
    """両方指定: 下の行（ノンブルの高さ）が出力、上の行が原稿更新。右端は本文の右端に揃い、本文ブロックより下。"""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from md2pdf import config
    monkeypatch.setenv("SOURCE_DATE_EPOCH", str(_EPOCH))
    out = tmp_path / "b.pdf"
    _convert_with_source(_three_pages(), preset, out, _MTIME_A, timestamp=True)
    lay = layout.resolve(preset)
    x, y, w, _ = lay.frame
    size = lay.font_size * 0.7
    base = max(14.0, y * 0.45)
    for page in PdfReader(str(out)).pages:
        (ox, oy), = _stamp_positions(page, "出力")
        (sx, sy), = _stamp_positions(page, "原稿更新")
        assert abs(oy - base) < 0.5
        assert abs(sy - (base + size * 1.25)) < 0.5
        assert sy + size < y
        for left, text in ((ox, _stamp_text()), (sx, _source_text(_MTIME_A))):
            assert abs(left + stringWidth(text, config.FONT_SANS, size) - (x + w)) < 0.5


@pytest.mark.parametrize("preset", ["a4-38x35", "b5h-40x40"])
@pytest.mark.parametrize("kind", ["grid", "footnotes"])
def test_stamps_keep_page_count(tmp_path, preset, kind):
    """作成日時・原稿更新日時は余白に描くだけなので、ページ数は変わらない（脚注ありも）。"""
    if kind == "grid":
        src = (ASSETS / "test_38x35.md").read_text(encoding="utf-8")
    else:
        src = _footnote_src()
    plain = _convert(src, preset, tmp_path / "p.pdf")
    stamped = _convert_with_source(src, preset, tmp_path / "s.pdf", _MTIME_A, timestamp=True)
    named = _convert_with_name(src, preset, tmp_path / "n.pdf", "ch01.md")
    assert plain == stamped == named


def test_timestamp_off_by_default(tmp_path):
    """既定では作成日時も原稿更新日時も入れない。"""
    out = tmp_path / "d.pdf"
    _convert(_three_pages(), "a4-38x35", out)
    for page in PdfReader(str(out)).pages:
        assert "出力:" not in page.extract_text()
        assert "原稿更新:" not in page.extract_text()


def test_cli_timestamp(tmp_path, monkeypatch):
    """CLI の --timestamp。--no-page-number と併用しても日時は入る。"""
    from md2pdf.cli import main
    monkeypatch.setenv("SOURCE_DATE_EPOCH", str(_EPOCH))
    a = tmp_path / "a.md"
    a.write_text("本文。\n", encoding="utf-8")
    assert main(["--timestamp", "--no-page-number", str(a)]) == 0
    text = PdfReader(str(a.with_suffix(".pdf"))).pages[0].extract_text()
    assert _stamp_text() in text
    assert text.strip().splitlines()[-1].strip() != "1"


def test_cli_source_date_separate_files(tmp_path):
    """--merge なしの複数入力: 各 PDF にそれぞれの原稿の更新日時が入る。"""
    import os
    from md2pdf.cli import main
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    for p, t in ((a, _MTIME_A), (b, _MTIME_B)):
        p.write_text(_three_pages(), encoding="utf-8")
        os.utime(p, (t, t))
    assert main(["--source-date", str(a), str(b)]) == 0
    for p, t in ((a, _MTIME_A), (b, _MTIME_B)):
        for page in PdfReader(str(p.with_suffix(".pdf"))).pages:
            assert _source_text(t) in page.extract_text()


def test_merge_source_date_per_file(tmp_path, monkeypatch):
    """--merge: 各ページにそのページの原稿の更新日時が入る。2 件目が 1 ページに収まらない段落で
    始まっても（先頭ページが分割の断片だけでも）切り替わる。ページ数はオプションなしと同じ。"""
    import os
    from md2pdf.cli import main
    monkeypatch.setenv("SOURCE_DATE_EPOCH", str(_EPOCH))
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    a.write_text(_three_pages(), encoding="utf-8")
    b.write_text(_long_first_para(), encoding="utf-8")
    for p, t in ((a, _MTIME_A), (b, _MTIME_B)):
        os.utime(p, (t, t))
    n_a = _convert(_three_pages(), "a4-38x35", tmp_path / "a_only.pdf")
    plain = tmp_path / "plain.pdf"
    out = tmp_path / "m.pdf"
    assert main(["--merge", "-o", str(plain), str(a), str(b)]) == 0
    assert main(["--merge", "--source-date", "--timestamp", "-o", str(out), str(a), str(b)]) == 0
    pages = PdfReader(str(out)).pages
    assert len(pages) == _pages(plain) > n_a + 1
    for i, page in enumerate(pages):
        text = page.extract_text()
        want, other = (_MTIME_A, _MTIME_B) if i < n_a else (_MTIME_B, _MTIME_A)
        assert _source_text(want) in text, i
        assert _source_text(other) not in text, i
        assert _stamp_text() in text


# --- 原稿ファイル名（--source-name） -----------------------------------------------------

def _convert_with_name(src: str, preset: str, out: Path, name: str, **kw) -> int:
    from md2pdf.document import SourceName
    lay = layout.resolve(preset)

    def make():
        b = Builder(lay)
        return [SourceName(name)] + b.build(src), b

    return render_passes(str(out), make, lay, **kw)


@pytest.mark.parametrize("preset", ["a4-38x35", "b5h-40x40"])
def test_source_name_top_right(tmp_path, preset):
    """SourceName: 全ページの上余白に、本文の右端揃え・ノンブルと上下対称の高さでファイル名が入る。"""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from md2pdf import config
    out = tmp_path / "n.pdf"
    _convert_with_name(_three_pages(), preset, out, "ch01.md")
    lay = layout.resolve(preset)
    x, y, w, h = lay.frame
    _, page_h = lay.page_size
    size = lay.font_size * 0.7
    base = page_h - max(14.0, (page_h - (y + h)) * 0.45) - size * 0.7
    reader = PdfReader(str(out))
    assert len(reader.pages) >= 2
    for page in reader.pages:
        (nx, ny), = _stamp_positions(page, "ch01.md")
        assert abs(nx + stringWidth("ch01.md", config.FONT_SANS, size) - (x + w)) < 0.5
        assert abs(ny - base) < 0.5
        assert y + h < ny and ny + size < page_h - 14.0


def test_cli_source_name_separate_files(tmp_path):
    """--merge なしの複数入力: 各 PDF にそれぞれの原稿のファイル名（和文名も）が入る。
    指定しなければ入らない。"""
    from md2pdf.cli import main
    a = tmp_path / "ch01.md"
    b = tmp_path / "第2章 はじめに.md"
    for p in (a, b):
        p.write_text(_three_pages(), encoding="utf-8")
    assert main(["--source-name", str(a), str(b)]) == 0
    for p, other in ((a, b), (b, a)):
        for page in PdfReader(str(p.with_suffix(".pdf"))).pages:
            text = page.extract_text()
            assert p.name in text
            assert other.name not in text
    assert main([str(a)]) == 0
    for page in PdfReader(str(a.with_suffix(".pdf"))).pages:
        assert a.name not in page.extract_text()


def test_merge_source_name_per_file(tmp_path):
    """--merge: 各ページにそのページの原稿のファイル名が入る。2 件目が 1 ページに収まらない段落で
    始まっても切り替わる。ページ数はオプションなしと同じ。"""
    from md2pdf.cli import main
    a = tmp_path / "ch01.md"
    b = tmp_path / "ch02.md"
    a.write_text(_three_pages(), encoding="utf-8")
    b.write_text(_long_first_para(), encoding="utf-8")
    n_a = _convert(_three_pages(), "a4-38x35", tmp_path / "a_only.pdf")
    plain = tmp_path / "plain.pdf"
    out = tmp_path / "m.pdf"
    assert main(["--merge", "-o", str(plain), str(a), str(b)]) == 0
    assert main(["--merge", "--source-name", "-o", str(out), str(a), str(b)]) == 0
    pages = PdfReader(str(out)).pages
    assert len(pages) == _pages(plain) > n_a + 1
    for i, page in enumerate(pages):
        text = page.extract_text()
        want, other = ("ch01.md", "ch02.md") if i < n_a else ("ch02.md", "ch01.md")
        assert want in text, i
        assert other not in text, i


# --- 表キャプション（GitHub #3） -------------------------------------------------------

_TABLE = "| col A | col B |\n| --- | --- |\n"


def _rows(n: int) -> str:
    return "\n".join(f"| row {i} | value {i} |" for i in range(1, n + 1))


def _page_texts(path: Path) -> list[str]:
    import re
    return [re.sub(r"\s", "", p.extract_text() or "") for p in PdfReader(str(path)).pages]


def _captioned_src(n: int, caption: str = "表1-1：キャプション", rows: int = 5) -> str:
    body = "\n\n".join(f"　短い段落{i}。" for i in range(n))
    return f"{body}\n\n{caption}\n\n{_TABLE}{_rows(rows)}\n\n　後続の段落。\n"


@pytest.mark.parametrize("caption", [
    "表1-1：キャプション", "表 1.2 キャプション", "表１－１　キャプション",
    "Table 2: Caption", "**表1-1** キャプション", "　表1-1：字下げしたキャプション",
])
def test_table_caption_detection(caption):
    """「表＋番号」で始まる表直前の段落は表と 1 つの Captioned になる（GitHub #3）。"""
    from md2pdf.render.flowables import Captioned
    story = Builder(layout.resolve("a4-38x35")).build(f"{caption}\n\n{_TABLE}{_rows(2)}\n")
    assert len(story) == 1 and isinstance(story[0], Captioned)
    assert isinstance(story[0].caption, JParagraph)


@pytest.mark.parametrize("src", [
    f"以下に示す。\n\n{_TABLE}{_rows(2)}\n",
    f"表示例を挙げる。\n\n{_TABLE}{_rows(2)}\n",
    f"表1-1：キャプション\n\n別の段落。\n\n{_TABLE}{_rows(2)}\n",
    "表1-1：表が続かない段落。\n",
])
def test_table_caption_not_matched(src):
    """番号の無い段落や、表の直前でない段落は従来どおり単独で組む。"""
    from reportlab.platypus import Table
    from md2pdf.render.flowables import Captioned
    story = Builder(layout.resolve("a4-38x35")).build(src)
    assert not any(isinstance(f, Captioned) for f in story)
    assert all(isinstance(f, (JParagraph, Table)) for f in story)


def test_table_caption_split():
    """ページ末にキャプションしか入らなければ丸ごと送り、表の 1 行目まで入れば一緒に分割する。"""
    from md2pdf.render.flowables import Captioned
    lay = layout.resolve("b5h-40x40")
    cap = next(iter(Builder(lay).build(f"表1-1：キャプション\n\n{_TABLE}{_rows(10)}\n")))
    assert isinstance(cap, Captioned)
    w = lay.body_width
    _, total = cap.wrap(w, lay.body_height)
    _, ch = cap.caption.wrap(w, lay.body_height)
    _, bh = cap.body.wrap(w, lay.body_height)
    gap = max(cap.caption.getSpaceAfter(), cap.body.getSpaceBefore())
    assert total == pytest.approx(ch + gap + bh)
    assert cap.split(w, ch + 1.0) == []
    head_and_row1 = ch + gap + sum(cap.body._rowHeights[:2]) + 1.0
    parts = cap.split(w, head_and_row1)
    assert len(parts) == 2 and isinstance(parts[0], Captioned)
    assert parts[0].caption is cap.caption
    assert len(parts[0].body._rowHeights) == 2  # ヘッダ＋1 行目


@pytest.mark.parametrize("preset", ["a4-38x35", "b5h-40x40"])
def test_table_caption_same_page_sweep(tmp_path, preset):
    """表の位置をずらしても、キャプションは表の 1 行目と同じページに組まれる（GitHub #3）。

    旧版はキャプションがページの最下行に収まり表の 1 行目が収まらない位置で、
    キャプションだけがページ末に残り、表が次ページへ送られていた。"""
    out = tmp_path / "cap.pdf"
    for n in range(18, 36):
        _convert(_captioned_src(n), preset, out)
        pages = _page_texts(out)
        cap = next(i for i, t in enumerate(pages) if "キャプション" in t)
        row1 = next(i for i, t in enumerate(pages) if "row1value1" in t)
        assert cap == row1, f"n={n}"
        text = "".join(pages)
        assert "row5value5" in text and "後続の段落。" in text


def test_table_caption_long_table_not_pushed(tmp_path):
    """長い表は丸ごと次ページへ送らず、キャプション＋前半をページ末の空きに組む。"""
    out = tmp_path / "long.pdf"
    _convert(_captioned_src(22, rows=40), "b5h-40x40", out)
    pages = _page_texts(out)
    assert "キャプション" in pages[0] and "row1value1" in pages[0]
    assert len(pages) >= 2 and "row40value40" in pages[-1]
    assert "colAcolB" in pages[1]  # ヘッダ行は次ページでも繰り返す


def test_table_caption_footnote(tmp_path):
    """キャプションと表のセルの脚注は、表がページ境界に来ても重ならずに描かれる。"""
    out = tmp_path / "fn.pdf"
    for n in range(20, 34):
        src = _captioned_src(n, caption="表1-1：キャプション[^c]").replace(
            "| row 1 | value 1 |", "| row 1[^t] | value 1 |")
        src += "\n[^c]: きゃぷしょんのちゅう。\n[^t]: せるのちゅう。\n"
        stats: dict = {}
        _convert(src, "b5h-40x40", out, stats=stats)
        assert stats["warnings"] == [], f"n={n}"
        pages = _page_texts(out)
        cap = next(i for i, t in enumerate(pages) if "キャプション" in t)
        assert "きゃぷしょんのちゅう。" in pages[cap] and "せるのちゅう。" in pages[cap]


def test_bold_fonts_are_distinct():
    """明朝・ゴシックの Bold は Regular の別名にならず、字形も字幅も Bold で組まれる（GitHub #10）。

    同梱の Regular/Bold は PostScript 名が同じなので、ReportLab は付け直さないと Bold を Regular の別名にする。"""
    from reportlab.pdfbase import pdfmetrics

    from md2pdf import config, fontreg
    fontreg.register_fonts()
    get, width = pdfmetrics.getFont, pdfmetrics.stringWidth
    for regular, bold in ((config.FONT_SERIF, config.FONT_SERIF_BOLD),
                          (config.FONT_SANS, config.FONT_SANS_BOLD)):
        assert get(bold) is not get(regular)
        assert width("A", bold, 10) > width("A", regular, 10)  # 欧文は Bold が広い
        assert width("漢", bold, 10) == width("漢", regular, 10) == 10  # 和文は 1em のまま
    # 同じファイルを使う登録は従来どおり 1 つのフォントにまとまる
    assert get(config.FONT_MONO_BOLD) is get(config.FONT_MONO)
    assert get("Hiragino Sans") is get(config.FONT_SANS)
    assert get("Yu Mincho") is get(config.FONT_SERIF)


def test_bold_fonts_embedded(tmp_path):
    """見出しと **…** があれば、明朝・ゴシックの太字のフォントが PDF に埋め込まれる（GitHub #10）。"""
    src = ("# 見出しの太字の確認\n\n**段落の頭の語**を太字にする。\n\n"
           "段落の途中の**この語**を太字にする。\n")
    out = tmp_path / "bold.pdf"
    _convert(src, "a4-38x35", out)
    names = set()
    for page in PdfReader(str(out)).pages:
        for font in page["/Resources"]["/Font"].values():
            names.add(str(font.get_object()["/BaseFont"]).split("+", 1)[-1])
    assert {"NotoSerifJP-Regular", "NotoSerifJP-Bold", "NotoSansJP-Bold"} <= names
