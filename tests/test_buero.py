"""Text aus Word-, Excel- und PowerPoint-Dateien. Die Testdateien entstehen hier im Speicher."""
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from thebrain import buero

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
REL = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'


def pack(files: dict) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
    return out.getvalue()


def docx(body: str) -> bytes:
    return pack({"word/document.xml": f"<w:document {W}><w:body>{body}</w:body></w:document>"})


def para(text, style=""):
    pr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{pr}<w:r><w:t>{text}</w:t></w:r></w:p>"


class OfficeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def text(self, name, data):
        p = Path(self.tmp.name) / name
        p.write_bytes(data)
        return buero.text(p)

    def test_word_with_heading_and_table(self):
        row = lambda *c: "<w:tr>" + "".join(f"<w:tc>{para(x)}</w:tc>" for x in c) + "</w:tr>"  # noqa: E731
        got = self.text("a.docx", docx(para("Mietvertrag", "Heading1") + para("Beginn 1.3.") +
                                       f"<w:tbl>{row('Kaltmiete', '800')}{row('Kaution', '1.600')}</w:tbl>" + para("Ende")))
        self.assertEqual(got, "# Mietvertrag\nBeginn 1.3.\nKaltmiete | 800\nKaution | 1.600\nEnde")

    def test_excel_with_shared_text_and_dates(self):
        got = self.text("b.xlsx", pack({
            "xl/workbook.xml": f'<workbook {S} {R}><sheets><sheet name="Kosten" r:id="r7"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": f'<Relationships {REL}><Relationship Id="r7" Target="worksheets/sheet3.xml"/>'
                                          "</Relationships>",
            "xl/sharedStrings.xml": f"<sst {S}><si><t>Strom</t></si><si><r><t>Fäl</t></r><r><t>lig</t></r></si></sst>",
            "xl/styles.xml": f'<styleSheet {S}><numFmts><numFmt numFmtId="170" formatCode="dd/mm/yyyy"/></numFmts>'
                             '<cellXfs><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="170"/></cellXfs></styleSheet>',
            "xl/worksheets/sheet3.xml": f'<worksheet {S}><sheetData>'
                                        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="C1" t="s"><v>1</v></c></row>'
                                        '<row r="2"><c r="A2"><v>42.5</v></c><c r="B2" s="1"><v>47484</v></c>'
                                        '<c r="C2" s="2"><v>47485</v></c></row>'
                                        '<row r="3"/></sheetData></worksheet>'}))
        self.assertEqual(got, "## Tabelle „Kosten“\nStrom |  | Fällig\n42.5 | 2030-01-01 | 2030-01-02")

    def test_slides_in_order(self):
        slide = lambda t: f"<sld {A}><a:p><a:r><a:t>{t}</a:t></a:r></a:p></sld>"  # noqa: E731
        got = self.text("c.pptx", pack({"ppt/slides/slide10.xml": slide("Zehn"), "ppt/slides/slide2.xml": slide("Zwei")}))
        self.assertEqual(got, "## Folie 2\nZwei\n\n## Folie 10\nZehn")

    def test_unreadable_files(self):
        for name, data in (("a.docx", b"kein zip"), ("b.docx", pack({"x": "y"})), ("c.docx", docx("<kaputt>")),
                           ("d.txt", b"Text"),
                           ("e.docx", pack({"word/document.xml": f'<!DOCTYPE x [<!ENTITY a "b">]><w:document {W}/>'}))):
            self.assertIsNone(self.text(name, data), name)

    def test_a_flipped_bit_is_only_unreadable(self):
        """Sonst scheitert daran der ganze Wochenlauf."""
        whole = docx("".join(para(f"Absatz {n * 7919}") for n in range(300)))
        for at in range(100, len(whole), 97):
            broken = bytearray(whole)
            broken[at:at + 40] = bytes(40)
            self.text(f"k{at}.docx", bytes(broken))

    def test_limits(self):
        got = self.text("lang.docx", docx("".join(para("x" * 1000) for _ in range(100))))
        self.assertLessEqual(len(got), buero.TEXT_MAX + 100)
        self.assertTrue(got.endswith("(gekürzt)"))
        big = pack({"word/document.xml": "x" * (buero.PART_MAX + 1)})  # klein gepackt, ausgepackt riesig
        self.assertLess(len(big), 200_000)
        self.assertIsNone(self.text("bombe.docx", big))


if __name__ == "__main__":
    unittest.main()
