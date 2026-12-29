# Fonts

`Amiri-Regular.ttf` and `Amiri-Bold.ttf` are the Amiri typeface by the Amiri
Project Authors (https://github.com/aliftype/amiri), used under the SIL Open
Font License 1.1. The full licence text is in `OFL.txt`.

Amiri is bundled so the generator works out of the box on any machine: reportlab
cannot render Arabic with its built-in fonts, which carry no Arabic glyphs.

To use a different typeface, drop a regular and a bold TTF into this folder and
rename them `Amiri-Regular.ttf` / `Amiri-Bold.ttf`, or point `--font-dir` at
another directory that follows the same naming.
