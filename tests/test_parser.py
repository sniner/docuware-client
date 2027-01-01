import unittest

from docuware import parser


class ParserTests(unittest.TestCase):
    CD_OK_1 = 'form-data; Name="fieldName"'
    CD_OK_2 = 'form-data; name="fieldName"; filename="filename.jpg"'
    CD_OK_3 = "form-data; name=fieldName; filename=filename.jpg"
    CD_OK_4 = 'form-data; name="fieldName" ; filename=filename.jpg'
    CD_OK_5 = 'form-data; name="name1; name2"; filename=filename.jpg'
    CD_OK_6 = "form-data;name=;filename=filename.jpg"
    CD_ERR_1 = 'form-data;name="Name"; filename="filename.jpg'
    CD_ERR_2 = "form-data;name="
    CD_EXC_1 = 'form-data;name=="" ?'

    def test_CharReader(self):
        r = parser.CharReader("ABC")
        self.assertEqual(r.getch(), "A")
        self.assertEqual(r.getch(), "B")
        r.ungetch("X")
        self.assertEqual(r.getch(), "X")
        self.assertEqual(r.getch(), "C")
        r.ungetch("Ä")
        r.ungetch("ÖÜ")
        self.assertEqual(r.getch(), "Ä")
        self.assertEqual(r.getch(), "ÖÜ")

    def test_content_disposition_filename(self):
        for header, expected in [
            ("", None),
            ("attachment", None),
            (self.CD_OK_1, None),
            (self.CD_OK_2, "filename.jpg"),
            (self.CD_OK_3, "filename.jpg"),
            (self.CD_OK_4, "filename.jpg"),
            (self.CD_OK_5, "filename.jpg"),
            (self.CD_OK_6, "filename.jpg"),
            (self.CD_ERR_1, "filename.jpg"),
            (self.CD_ERR_2, None),
            (self.CD_EXC_1, None),
            ("attachment; FileName=a.pdf", "a.pdf"),
            ('attachment; filename="a; b.pdf"', "a; b.pdf"),
            (r'attachment; filename="a \"b\".pdf"', 'a "b".pdf'),
            # both forms, as DocuWare 7.11 sends them
            (
                "attachment; filename=Gr__e.pdf; filename*=UTF-8''Gr%C3%B6%C3%9Fe.pdf",
                "Größe.pdf",
            ),
            (
                "attachment; filename*=UTF-8''Gr%C3%B6%C3%9Fe.pdf; filename=Gr__e.pdf",
                "Größe.pdf",
            ),
            ("attachment; filename*=UTF-8''Gr%C3%B6%C3%9Fe.pdf", "Größe.pdf"),
            ("attachment; filename*=iso-8859-1'de'Gr%F6%DFe.pdf", "Größe.pdf"),
            ("attachment; filename*=unknown''a%20b.pdf", "a b.pdf"),
            ("attachment; filename=Größe.pdf", "Größe.pdf"),
        ]:
            with self.subTest(header=header):
                self.assertEqual(parser.content_disposition_filename(header), expected)

    def test_condition_parser(self):
        sc = parser.parse_search_condition("keyword=test")
        self.assertEqual(sc, ("keyword", ["test"]))
        sc = parser.parse_search_condition(" keyword = test ")
        self.assertEqual(sc, ("keyword", ["test"]))
        sc = parser.parse_search_condition("keyword=test1,test2")
        self.assertEqual(sc, ("keyword", ["test1", "test2"]))
        sc = parser.parse_search_condition('keyword="test 1",test2')
        self.assertEqual(sc, ("keyword", ["test 1", "test2"]))
        sc = parser.parse_search_condition('keyword=test1,"test 2"')
        self.assertEqual(sc, ("keyword", ["test1", "test 2"]))
        sc = parser.parse_search_condition('keyword="test 1","test 2"')
        self.assertEqual(sc, ("keyword", ["test 1", "test 2"]))
        sc = parser.parse_search_condition('keyword = "test 1" , "test 2"')
        self.assertEqual(sc, ("keyword", ["test 1", "test 2"]))
        sc = parser.parse_search_condition('keyword = "test\\" 1" , " test 2 "')
        self.assertEqual(sc, ("keyword", [r"test\" 1", " test 2 "]))

    def test_condition_parser_keeps_escapes(self):
        for value, expected in [
            (r"Invoice \(incoming\)", r"Invoice \(incoming\)"),
            (r"\(Foo\)", r"\(Foo\)"),
            (r'"Invoice \(incoming\)"', r"Invoice \(incoming\)"),
            (r'"say \"hello\", twice"', r"say \"hello\", twice"),
            (r"C:\\temp", r"C:\\temp"),
            (r'"C:\\temp"', r"C:\\temp"),
            ('"open\\', "open\\"),
        ]:
            with self.subTest(value=value):
                self.assertEqual(
                    parser.parse_search_condition(f"F={value}"),
                    ("F", [expected]),
                )

    def test_condition_parser_edgecases(self):
        sc = parser.parse_search_condition("keyword")
        self.assertEqual(sc, ("keyword", []))
        sc = parser.parse_search_condition("keyword=")
        self.assertEqual(sc, ("keyword", []))
