# md2pdf

Markdown を **最終版面の PDF** に変換し、書籍原稿が「仕上がりで何ページになるか」を
確認しながら執筆するためのツールです。生成 PDF は編集者・組版担当へ渡せる品質
（フォント埋め込み・テキスト選択可・ノンブル・PDF しおり）を備えます。

**pandoc / WeasyPrint / Node / ブラウザに依存しません。** `pip` で入る純 Python
パッケージのみで動作し、日本語フォントをパッケージ内に置いて使うため、オフラインでも全環境で同じ見た目になります。

## 特徴

- **版面を厳密に再現** — 指定した字詰め×行数（例: A4・38字×35行、B5変形・40字×40行）で
  本文を組むため、ページ数が実書籍の見積りと一致します。
- **日本語組版** — 明朝（本文）/ ゴシック（見出し）、禁則処理、均等割り付け、ルビ（`{漢字|かんじ}`）。
- **コードブロック** — シンタックスハイライト（tango 配色）＋空白可視化（半角スペース→`·`、
  全角→`□`、タブ→`→`、行末→`⏎`）、背景・枠、ページ跨ぎ対応。
- **表・引用・GFM アラート・リスト・タスクリスト・脚注**（ページ内別枠）・**数式**（純 Python 描画）・
  **Mermaid**（flowchart / sequence をローカル描画）・**画像**（ラスタ / SVG）。
- **複数ファイルの結合出力**、**ノンブル**、**PDF しおり**、**`--watch`** 自動再生成。

## インストール

```bash
git clone https://github.com/ga1hir/md2pdf.git
cd md2pdf
python3 -m venv .venv && source .venv/bin/activate
pip install -U pip              # macOS 標準 Python 3.9 の pip 21 は editable install 非対応
pip install -e '.[fonts]'
python -m md2pdf.fetch_fonts   # 日本語フォントを取得・生成（初回のみ・要ネット接続）
```

Python 3.9 以上。依存（`markdown-it-py` / `Pygments` / `reportlab` / `matplotlib` /
`resvg-py` / `svglib` / `watchdog`）は自動で入ります。

日本語フォント（Noto Serif JP / Noto Sans JP / Noto Sans Mono CJK JP, SIL OFL）はリポジトリに含めず、
`fetch_fonts` が上流（google/fonts, notofonts/noto-cjk）からコミット固定で取得し、ReportLab が埋め込める
TrueType に変換して `src/md2pdf/fonts/` に置きます。入力・出力とも SHA-256 で照合するので、
どの環境でも同一のフォントになり、ページ数が変わりません。生成後はオフラインで動作します。
SVG は resvg（このフォントで機種非依存に描画）を優先し、未導入環境では svglib にフォールバックします。

## 使い方

```bash
# 個別変換（入力ごとに .pdf を出力）
md2pdf input.md
md2pdf *.md

# 版面プリセット
md2pdf --preset b5h-40x40 input.md
md2pdf --list-presets

# 個別に上書き（プリセットを基底に）
md2pdf --trim 182x230 --chars 40 --lines 40 --font-size 10 input.md

# 出力先の指定（--merge なしなら入力 1 件のときだけ）
md2pdf -o /tmp/out.pdf input.md

# 複数ファイルを 1 つの PDF に結合（章をまとめて 1 冊化）
# 入力が 1 件でも見つからなければ結合せず終了コード 1
md2pdf --merge -o book.pdf 01_*.md 02_*.md

# 保存時に自動再生成（執筆しながらページ数確認）
md2pdf --watch input.md

# メタデータ／ノンブル
md2pdf --title "私の本" --author "著者名" input.md
md2pdf --no-page-number input.md
md2pdf --timestamp input.md              # 右下に PDF 作成日時を入れる
md2pdf --source-date input.md            # 右下に原稿 Markdown の更新日時を入れる
md2pdf --source-name input.md            # 右上に原稿 Markdown のファイル名を入れる

# ノンブルを途中のページから始める（章ごとに分けて出力する場合）
md2pdf --start-page 21 ch02.md
md2pdf --start-page 21 ch02.md ch03.md   # ch03 は ch02 の最終ページの次から連番
```

`--start-page` は紙面のノンブルに加えて PDF のページラベルも設定するため、PDF ビューアの
ページ表示も同じ番号になります。`--merge` と併用すると結合 PDF 全体の通し番号の開始値になります。

`--timestamp` を付けると、各ページの右下（ノンブルと同じ高さ、本文の右端に揃えた位置）に
`出力: 2026-11-02 14:30` の形で PDF の作成日時を入れます。校正紙を出し直したときに版を見分ける
ためのもので、日時は PDF のメタデータの作成日時と同じです。環境変数 `SOURCE_DATE_EPOCH` を
設定すると、その日時（UTC）に固定されます。

`--source-date` を付けると、原稿 Markdown ファイルの更新日時を `原稿更新: 2026-10-30 18:12` の形
（ローカル時刻）で同じ位置に入れます。両方を指定すると右下に 2 行で並びます（上が原稿更新、下が出力）。

```
                                   原稿更新: 2026-10-30 18:12
            12                         出力: 2026-11-02 14:30
```

`--merge` では各ページにそのページの元になった原稿の更新日時が入り、`--merge` なしの複数入力では
PDF ごとにそれぞれの原稿の日時が入ります。更新日時はファイルのコピーや `git checkout` でも
変わる点に注意してください。どちらも余白に描くだけなので、版面とページ数は変わりません。

`--source-name` を付けると、原稿 Markdown のファイル名（`01_intro.md` のようにパスを除いた名前）を
各ページの右上（上余白、本文の右端に揃えた位置）に入れます。校正紙のページがどの原稿から来たかを
見分けるためのものです。`--merge` では各ページにそのページの元になった原稿の名前が入ります。
これも余白に描くだけなので、版面とページ数は変わりません。

変換後、各ファイルおよび合計のページ数を表示します。

```
変換中: input.md → input.pdf
  完了: input.pdf（12ページ）

===== 結果 =====
成功: 1件  失敗: 0件  合計: 12ページ
```

### プリセット

| プリセット | 判型 | 字詰め×行数 | 本文 |
| ---------- | ---- | ----------- | ---- |
| `a4-38x35`（既定） | A4 (210×297mm) | 38字×35行 | 12.68pt |
| `b5h-40x40` | B5変形 (182×230mm) | 40字×40行 | 10pt |

`python -m md2pdf ...` でも実行できます。

## 対応する Markdown

見出し、段落、強調、リスト（番号付き／なし／タスクリスト）、コードブロック、
インラインコード、表、引用、GFM アラート（`> [!NOTE]` / `[!TIP]` / `[!IMPORTANT]` /
`[!WARNING]` / `[!CAUTION]`）、水平線、リンク、画像（PNG/JPEG/SVG）、脚注、定義リスト、
数式（`$...$` / `$$...$$`）、Mermaid（` ```mermaid `）、ルビ（`{漢字|かんじ}`）、下線（HTML の `<u>…</u>`）、
手動改ページ（`<!-- pagebreak -->`）。
表の直前の `表1-1：…` のように「表＋番号」で始まる段落はキャプションとみなし、表と同じページに組みます。

## 制限事項

- 縦書き・段組は非対応（横書きのみ）。
- Mermaid はよく使うサブセット（flowchart / sequenceDiagram）のみ。未対応の図種別・
  構文はスタイル付きコードブロックにフォールバックします。
- SVG 画像内に埋め込まれた CJK テキストはフォント解決の都合で字形が出ない場合があります
  （図形は問題ありません）。
- SVG 画像内の文字は同梱の Noto で描きます。`font-family` の `Hiragino Sans`・`Yu Gothic`・`Meiryo`・
  `Arial`・`Helvetica` などはゴシック、`Hiragino Mincho ProN`・`Yu Mincho`・`Times New Roman` などは
  明朝に読み替えます。それ以外の書体名や、`font-family` の指定がない文字は明朝になります。

## ライセンス

MIT License（[LICENSE](LICENSE)）。日本語フォントは SIL Open Font License
（[src/md2pdf/fonts/](src/md2pdf/fonts/) の各 LICENSE を参照）。
