import json
import unittest
from decimal import Decimal

import pytest

import docuware
from docuware.errors import InternalError
from docuware.structs import Endpoints, ResourcePattern, python_to_dw_field


class StructTests(unittest.TestCase):
    def test_ResourcePattern(self):
        name = "dialog"
        pattern = (
            "/DocuWare/Platform/FileCabinets/{fcId}/Dialogs/{dlgId}?dialogType={dlgType}"
        )
        url = "/DocuWare/Platform/FileCabinets/A/Dialogs/B?dialogType=C"
        p = ResourcePattern(
            {
                "Name": name,
                "UriPattern": pattern,
            },
        )
        self.assertEqual(p.name, name)
        self.assertEqual(p.pattern, pattern)
        self.assertEqual(p.fields, ["fcId", "dlgId", "dlgType"])
        self.assertEqual(p.apply({"dlgId": "B", "fcId": "A", "dlgType": "C"}), url)
        self.assertRaises(
            InternalError,
            p.apply,
            {"dlgId": "B", "dlgType": "C"},
            strict=True,
        )
        self.assertRaises(
            InternalError,
            p.apply,
            {"fcId": "A", "dlgId": "B", "dlgType": "C", "error": "D"},
            strict=True,
        )

    def test_ResourcePattern_literal_backslash_in_value(self):
        # Backslashes in values must not be interpreted as regex escapes
        p = ResourcePattern({"Name": "doc", "UriPattern": "/docs/{docId}"})
        self.assertEqual(p.apply({"docId": "a\\1b"}), "/docs/a\\1b")

    ENDPOINT_TEST_DATA = {
        "Links": [
            {"rel": "schemaSearch", "href": "/DocuWare/Platform/Schema/Search"},
            {
                "rel": "uriTemplatesDocumentation",
                "href": "/DocuWare/Platform/Home/UriTemplatesDocumentation",
            },
            {"rel": "schemas", "href": "/DocuWare/Platform/Schema"},
            {
                "rel": "linkModelOverview",
                "href": "/DocuWare/Platform/Content/PlatformLinkModel.pdf",
            },
            {
                "rel": "documentation",
                "href": "/DocuWare/Platform/Documentation",
                "type": "text/html",
            },
        ],
    }

    def test_Endpoints(self):
        ep = Endpoints(self.ENDPOINT_TEST_DATA)
        self.assertEqual(len(ep), 5)
        self.assertEqual(
            ep["linkModelOvErViEw"],
            self.ENDPOINT_TEST_DATA["Links"][3]["href"],
        )
        self.assertEqual(ep.get("nothingHere", "ABC"), "ABC")
        self.assertRaises(KeyError, ep.__getitem__, "nothingHere")

    def test_python_to_dw_field_decimal(self):
        for value, expected in [("100.50", "100.50"), ("1E+2", "100"), ("-0.1", "-0.1")]:
            self.assertEqual(python_to_dw_field(Decimal(value)), ("Decimal", expected))

    def test_python_to_dw_field_keywords(self):
        for value in (["a", "b"], ("a", "b")):
            type_name, item = python_to_dw_field(value)
            self.assertEqual(type_name, "Keywords")
            # the order of the keys matters to the server
            self.assertEqual(
                json.dumps(item),
                '{"$type": "DocumentIndexFieldKeywords", "Keyword": ["a", "b"]}',
            )
        self.assertEqual(python_to_dw_field([])[1]["Keyword"], [])


if __name__ == "__main__":
    unittest.main()


def test_missing_link_is_named_and_still_a_key_error():
    client = docuware.DocuwareClient("https://dw.example.com")
    with pytest.raises(docuware.MissingLinkError) as exc:
        client.organizations  # noqa: B018 (not logged in)
    assert str(exc.value).startswith("No link 'organizations' from the server")
    assert isinstance(exc.value, KeyError)
    assert isinstance(exc.value, docuware.DocuwareClientException)
    assert client.endpoints.get("organizations") is None
    assert "organizations" not in client.endpoints
