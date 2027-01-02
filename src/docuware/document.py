from __future__ import annotations

import mimetypes
import pathlib
from typing import IO, TYPE_CHECKING, Any

from docuware import cijson, errors, fields, structs, textshot, types, utils

if TYPE_CHECKING:
    from docuware.client import DocuwareClient
    from docuware.filecabinet import FileCabinet


class Document:
    def __init__(self, config: dict, file_cabinet: FileCabinet):
        self.file_cabinet = file_cabinet
        self.id: int = config.get("Id", -1)  # default of the XSD
        self.title: str | None = config.get("Title")
        self.content_type: str | None = config.get("ContentType")
        self.size: int = config.get("FileSize", 0)
        self.modified = utils.datetime_from_string(config.get("LastModified"))
        self.created = utils.datetime_from_string(config.get("CreatedAt"))
        self.endpoints = structs.Endpoints(config)
        self.attachments = [
            DocumentAttachment(s, self) for s in config.get("Sections", [])
        ]
        self._set_fields(config.get("Fields", []))
        self._deleted: bool = False

    def _set_fields(self, configs: list[dict]) -> None:
        self.fields = [fields.FieldValue.from_config(f) for f in configs]

    def _assert_alive(self) -> None:
        if self._deleted:
            raise errors.DataError(f"Document {self.id!r} has already been deleted")

    @property
    def client(self) -> DocuwareClient:
        return self.file_cabinet.organization.client

    def field(
        self,
        key: str,
        default: Any | None = None,
    ) -> fields.FieldValue | None:
        return structs.first_item_by_id_or_name(self.fields, key, default=default)

    @staticmethod
    def _download(
        client: DocuwareClient,
        endpoint: str,
        keep_annotations: bool = True,
    ) -> types.Download:
        return client.conn.get_bytes(
            endpoint,
            params={
                "keepAnnotations": "true" if keep_annotations else "false",
                "targetFileType": "PDF" if keep_annotations else "Auto",
            },
        )

    def _link(self, rel: str) -> str:
        # The server's answer to create_document() has only a few of the links
        if rel not in self.endpoints:
            config = self.client.conn.get_json(self.endpoints["self"])
            self.endpoints = structs.Endpoints(config)
        return self.endpoints[rel]

    def thumbnail(self) -> types.Download:
        self._assert_alive()
        return self.client.conn.get_bytes(self._link("thumbnail"))

    def download(self, keep_annotations: bool = True) -> types.Download:
        self._assert_alive()
        return Document._download(
            self.client,
            self._link("fileDownload"),
            keep_annotations=keep_annotations,
        )

    def download_all(self) -> types.Download:
        """Export the document with all attachments and index data.

        The result is a DocuWare export file (``.dwx``), a ZIP archive that also
        contains XML files with the metadata.
        """
        self._assert_alive()
        # An empty object selects the default export settings
        return self.client.conn.post_bytes(self._link("downloadAsArchive"), json={})

    def delete(self) -> None:
        self._assert_alive()
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        self.client.conn.delete(self.endpoints["self"], headers=headers)
        self._deleted = True

    def update(self, fields: dict[str, Any]) -> Document:
        self._assert_alive()
        data = {"Field": structs.index_fields(fields)}
        headers = {"Content-Type": "application/json", "Accept": "application/json"}

        endpoint = self.endpoints.get("fields")
        if not endpoint:
            # Some document representations omit the "fields" relation; the
            # platform exposes it at <self>/Fields.
            if "self" not in self.endpoints:
                raise errors.InternalError(
                    f"Document {self.id!r} has neither a 'fields' nor a 'self' endpoint",
                )
            endpoint = self.endpoints["self"] + "/Fields"

        result = self.client.conn.put_json(endpoint, headers=headers, json=data)
        # The server answers with all fields of the document, not only the changed ones
        if result.get("Field"):
            self._set_fields(result["Field"])
        return self

    def upload_attachment(
        self,
        file: pathlib.Path | str | IO[bytes],
    ) -> DocumentAttachment:
        self._assert_alive()
        # New sections are posted to the "files" relation; older server
        # versions expose only "sections", which accepts the same POST.
        endpoint = self.endpoints.get("files") or self.endpoints.get("sections")
        if not endpoint:
            if "self" not in self.endpoints:
                raise errors.InternalError(
                    f"Document {self.id!r} has no endpoint to upload an attachment to",
                )
            endpoint = self.endpoints["self"] + "/Sections"

        mime_type = "application/octet-stream"
        filename = "attachment"

        opened_file = None
        if isinstance(file, (str, pathlib.Path)):
            path = pathlib.Path(file)
            filename = utils.nfc(path.name)
            guessed, _ = mimetypes.guess_type(path)
            mime_type = guessed or mime_type
            opened_file = open(path, "rb")  # noqa: SIM115 (closed below)
            content = opened_file
        else:
            content = file
            if hasattr(file, "name"):
                filename = utils.nfc(pathlib.Path(file.name).name)
                guessed, _ = mimetypes.guess_type(filename)
                mime_type = guessed or mime_type

        try:
            # httpx2 sets the multipart boundary; no manual Content-Type here
            files = {"file": (filename, content, mime_type)}
            resp = self.client.conn.post(endpoint, files=files)
        finally:
            if opened_file:
                opened_file.close()

        # The platform answers with the created section
        try:
            data = cijson.loads(resp.text)
        except ValueError:
            data = None
        if data and "ContentType" in data:
            new_att = DocumentAttachment(data, self)
            self.attachments.append(new_att)
            return new_att

        # Unexpected response shape: reload the document and find the new
        # section by its original filename
        doc_data = self.client.conn.get_json(self.endpoints["self"])
        self.attachments = [
            DocumentAttachment(s, self) for s in doc_data.get("Sections", [])
        ]
        for att in reversed(self.attachments):
            if att.filename and utils.nfc(att.filename) == filename:
                return att

        raise errors.InternalError(
            f"Attachment {filename!r} uploaded but not found in reloaded document",
        )

    def __str__(self) -> str:
        return f"{self.__class__.__name__} '{self.title}' [{self.id}]"


# Attachment seems more reasonable than Section. In the DocuWare context a section is
# not a part of a file or document, but an individual attachment to the DocuWare document.
class DocumentAttachment:
    def __init__(self, config: dict, document: Document):
        self.document = document
        self.content_type: str | None = config.get("ContentType")
        self.filename: str | None = config.get("OriginalFileName")
        self.id: str = config.get("Id", "")
        self.size: int = config.get("FileSize", 0)
        self.pages: int = config.get("PageCount", -1)  # -1: unknown, see the XSD
        self.modified = utils.datetime_from_string(config.get("ContentModified"))
        self.has_annotations: bool = config.get("HasTextAnnotation", False)
        self.endpoints = structs.Endpoints(config)

    @property
    def client(self) -> DocuwareClient:
        return self.document.client

    def _fetch_endpoints(self, required: str = "fileDownload") -> None:
        if required not in self.endpoints:
            config = self.client.conn.get_json(self.endpoints["self"])
            self.endpoints = structs.Endpoints(config)

    def download(self, keep_annotations: bool = False) -> types.Download:
        self._fetch_endpoints()
        file = Document._download(
            self.client,
            self.endpoints["fileDownload"],
            keep_annotations=keep_annotations,
        )
        # Unlike the name from get_bytes(), OriginalFileName is not sanitized yet
        name = utils.sanitize_filename(self.filename, default=file.filename)
        if (
            keep_annotations
            and file.content_type.partition(";")[0].strip() == "application/pdf"
        ):
            name = str(pathlib.PurePath(name).with_suffix(".pdf"))
        return file._replace(filename=name)

    def textshot(self) -> textshot.TextShot:
        self._fetch_endpoints(required="textshot")
        endpoint = self.endpoints.get("textshot")
        if not endpoint:
            raise errors.DataError(
                "Attachment has no textshot endpoint; "
                "the file cabinet may not be fulltext-indexed or the document has not been processed yet",
            )
        return textshot.TextShot(self.client.conn.get_json(endpoint))

    def text(self) -> str:
        return self.textshot().text

    def delete(self) -> None:
        # _fetch_endpoints() itself needs the "self" relation, so there is no
        # way to recover when it is missing.
        if "self" not in self.endpoints:
            raise errors.InternalError(
                f"Attachment {self.id!r} has no self endpoint, cannot delete",
            )
        self.client.conn.delete(self.endpoints["self"])
        if self in self.document.attachments:
            self.document.attachments.remove(self)

    def __str__(self) -> str:
        return f"Attachment '{self.filename}' [{self.id}, {self.content_type}]"
