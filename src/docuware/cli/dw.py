from __future__ import annotations

import argparse
import getpass
import os
import pathlib
import sys
from typing import Any, Dict, List, Optional

import docuware
from docuware import types, utils


def parse_arguments() -> argparse.Namespace:
    def case_insensitive_string_opt(arg: Optional[str]) -> Optional[str]:
        if arg is None:
            return None
        return utils.name_key(arg)

    parser = argparse.ArgumentParser(
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=__doc__,
    )

    parser.add_argument(
        "--credentials-file",
        type=pathlib.Path,
        help="Path to credentials file",
    )
    parser.add_argument("--verbose", action="store_true", help="Output more messages")
    parser.add_argument(
        "--ignore-certificate",
        action="store_true",
        help="Do not verify certificate integrity",
    )

    # required=True: without a subcommand argparse prints usage and exits(2)
    # instead of silently connecting and doing nothing.
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    login_parser = subparsers.add_parser(
        "login",
        description="Connect to DocuWare server",
    )
    login_parser.add_argument(
        "--url",
        type=str,
        help="URL of DocuWare server",
    )
    login_parser.add_argument("--username", type=str, help="Username")
    login_parser.add_argument(
        "--password",
        type=str,
        help="Password (omit to be prompted; avoids exposing it in the process list)",
    )
    login_parser.add_argument(
        "--organization",
        type=str,
        default=None,
        help="Organization",
    )

    list_parser = subparsers.add_parser("list", description="List all assets")
    list_parser.add_argument(
        "--file-cabinet",
        type=case_insensitive_string_opt,
        default=None,
        help="Select a file cabinet by name",
    )
    list_parser.add_argument(
        "--dialog",
        type=case_insensitive_string_opt,
        default=None,
        help="Select a dialog by name",
    )
    list_parser.add_argument(
        "--field",
        type=case_insensitive_string_opt,
        default=None,
        help="Select a field by name",
    )

    search_parser = subparsers.add_parser("search", description="Search for documents")
    search_parser.add_argument(
        "--file-cabinet",
        type=case_insensitive_string_opt,
        default=None,
        required=True,
        help="Select a file cabinet by name",
    )
    search_parser.add_argument(
        "--download",
        default=None,
        choices=("document", "attachments", "all"),
        help="Download documents",
    )
    search_parser.add_argument(
        "--annotations",
        action="store_true",
        help="Preserve annotations on downloaded documents",
    )
    search_parser.add_argument(
        "--order-by",
        action="append",
        default=None,
        metavar="FIELD[:asc|desc]",
        help=(
            "Sort the result by a field (default direction: asc). "
            "May be given multiple times for multi-field sort, "
            "e.g. --order-by Belegdatum:desc --order-by Bestellnummer:asc"
        ),
    )
    search_parser.add_argument(
        "conditions",
        nargs="*",
        help="Search terms: FIELDNAME=VALUE",
    )

    get_parser = subparsers.add_parser("get", description="Get a document by ID")
    get_parser.add_argument(
        "--file-cabinet",
        type=case_insensitive_string_opt,
        required=True,
        help="Select a file cabinet by name",
    )
    get_parser.add_argument("--id", required=True, help="Document ID")
    get_parser.add_argument(
        "--attachment",
        default=None,
        help="Download attachment (document, or specific attachment ID)",
    )
    get_parser.add_argument(
        "--output",
        default=None,
        type=pathlib.Path,
        help="Output file or directory for download (defaults to stdout, or filename if directory)",
    )
    get_parser.add_argument(
        "--annotations",
        action="store_true",
        help="Preserve annotations on downloaded documents",
    )

    create_parser = subparsers.add_parser("create", description="Create a new document")
    create_parser.add_argument(
        "--file-cabinet",
        type=case_insensitive_string_opt,
        required=True,
        help="Select a file cabinet by name",
    )
    create_parser.add_argument(
        "--file",
        type=pathlib.Path,
        required=False,
        help="File to upload (optional)",
    )
    create_parser.add_argument("fields", nargs="*", help="Fields: FIELDNAME=VALUE")

    update_parser = subparsers.add_parser("update", description="Update a document")
    update_parser.add_argument(
        "--file-cabinet",
        type=case_insensitive_string_opt,
        required=True,
        help="Select a file cabinet by name",
    )
    update_parser.add_argument("--id", required=True, help="Document ID")
    update_parser.add_argument("fields", nargs="*", help="Fields: FIELDNAME=VALUE")

    attach_parser = subparsers.add_parser(
        "attach",
        description="Add attachment to document",
    )
    attach_parser.add_argument(
        "--file-cabinet",
        type=case_insensitive_string_opt,
        required=True,
        help="Select a file cabinet by name",
    )
    attach_parser.add_argument("--id", required=True, help="Document ID")
    attach_parser.add_argument(
        "--file",
        type=pathlib.Path,
        required=True,
        help="File to attach",
    )

    detach_parser = subparsers.add_parser(
        "detach",
        description="Remove attachment from document",
    )
    detach_parser.add_argument(
        "--file-cabinet",
        type=case_insensitive_string_opt,
        required=True,
        help="Select a file cabinet by name",
    )
    detach_parser.add_argument("--id", required=True, help="Document ID")
    detach_parser.add_argument("--attachment-id", required=True, help="Attachment ID")

    _info_parser = subparsers.add_parser(
        "info",
        description="Show some information about this DocuWare installation",
    )

    return parser.parse_args()


def indent(n: int) -> str:
    return " " * (n * 4 - 1)


def search_cmd(dw: docuware.Client, args: argparse.Namespace) -> Optional[int]:
    if not args.conditions:
        print("No search conditions given (FIELDNAME=VALUE)", file=sys.stderr)
        return 1

    fc = get_file_cabinet(dw, args.file_cabinet)
    if fc is None:
        print(f"File cabinet '{args.file_cabinet}' not found", file=sys.stderr)
        return 1

    dlg = fc.search_dialog()
    if dlg is None:
        print(f"File cabinet '{args.file_cabinet}' has no search dialog", file=sys.stderr)
        return 1

    order_by: Optional[List[tuple]] = None
    if args.order_by:
        order_by = []
        for spec in args.order_by:
            if ":" in spec:
                field, direction = spec.split(":", 1)
            else:
                field, direction = spec, "asc"
            order_by.append((field.strip(), direction.strip()))

    res = dlg.search(args.conditions, order_by=order_by)

    for n, item in enumerate(res):
        doc = item.document
        print(f"{n + 1}:", doc)
        if args.download in ("document", "all"):
            data, mime, fname = doc.download(keep_annotations=args.annotations)
            saved_path = docuware.write_binary_file(data, fname)
            if args.verbose:
                print(f"Downloaded document: {saved_path}", file=sys.stderr)
        print(indent(1), "Metadata")
        for fld in doc.fields:
            if fld.value is not None:
                if not fld.internal or args.verbose:
                    print(indent(2), fld)
        print(indent(1), "Attachments")
        for att in doc.attachments:
            print(indent(2), att)
            if args.download in ("attachments", "all"):
                data, mime, fname = att.download(keep_annotations=args.annotations)
                saved_path = docuware.write_binary_file(data, fname)
                if args.verbose:
                    print(f"Downloaded attachment: {saved_path}", file=sys.stderr)
    return 0


def get_cmd(dw: docuware.Client, args: argparse.Namespace) -> Optional[int]:
    fc = get_file_cabinet(dw, args.file_cabinet)
    if not fc:
        print(f"File cabinet '{args.file_cabinet}' not found", file=sys.stderr)
        return 1

    try:
        doc = fc.get_document(args.id)

        if args.attachment:
            # Download mode
            target_id = args.attachment

            # Helper to download and save one item
            def download_and_save(item, out_path_arg):
                data, mime, fname = item.download(keep_annotations=args.annotations)
                if out_path_arg:
                    out_path = out_path_arg
                    if out_path.is_dir():
                        out_path = out_path / fname
                else:
                    out_path = None

                if out_path:
                    saved_path = docuware.write_binary_file(data, out_path)
                    if args.verbose:
                        print(f"Downloaded {fname} to {saved_path}", file=sys.stderr)
                else:
                    try:
                        sys.stdout.buffer.write(data)
                    except AttributeError:
                        sys.stdout.write(data.decode("latin1"))

            if target_id == "*":
                # Wildcard download
                if not args.output or not args.output.is_dir():
                    print(
                        "Error: --output must be a directory when using wildcard attachment download",
                        file=sys.stderr,
                    )
                    return 1

                for att in doc.attachments:
                    download_and_save(att, args.output)
                return 0

            # Single target download
            content_object = None
            if target_id == "document":
                content_object = doc
            else:
                for att in doc.attachments:
                    if att.id == target_id:
                        content_object = att
                        break

            if not content_object:
                print(f"Attachment '{target_id}' not found", file=sys.stderr)
                return 1

            download_and_save(content_object, args.output)
            return 0

        # Info mode (default)
        print(doc)
        print(indent(1), "Metadata")
        for fld in doc.fields:
            if fld.value is not None:
                if not fld.internal or args.verbose:
                    print(indent(2), fld)

        print(indent(1), "Attachments")
        for att in doc.attachments:
            print(indent(2), att)

    except Exception as e:
        print(f"Error getting document: {e}", file=sys.stderr)
        if args.verbose:
            import traceback

            traceback.print_exc()
        return 1
    return 0


def parse_fields_arg(args: List[str]) -> Dict[str, Any]:
    fields = {}
    for arg in args:
        if "=" in arg:
            key, value = arg.split("=", 1)
            fields[key] = value
        else:
            print(f"Warning: Ignoring invalid field spec '{arg}'", file=sys.stderr)
    return fields


def get_file_cabinet(dw: docuware.Client, name: str) -> Optional[docuware.FileCabinet]:
    name = utils.name_key(name)
    for org in dw.organizations:
        for fc in org.all_cabinets:
            if utils.name_key(fc.name) == name:
                # TODO: We need to return concrete FileCabinet or verify it is one
                return fc  # type: ignore
    return None


def create_cmd(dw: docuware.Client, args: argparse.Namespace) -> Optional[int]:
    fc = get_file_cabinet(dw, args.file_cabinet)
    if not fc:
        print(f"File cabinet '{args.file_cabinet}' not found", file=sys.stderr)
        return 1

    fields = parse_fields_arg(args.fields)
    try:
        doc = fc.create_document(fields=fields)
        print(f"Created document: {doc}")

        if args.file:
            att = doc.upload_attachment(args.file)
            print(f"Uploaded attachment: {att}")
    except Exception as e:
        print(f"Error creating document: {e}", file=sys.stderr)
        return 1
    return 0


def update_cmd(dw: docuware.Client, args: argparse.Namespace) -> Optional[int]:
    fc = get_file_cabinet(dw, args.file_cabinet)
    if not fc:
        print(f"File cabinet '{args.file_cabinet}' not found", file=sys.stderr)
        return 1

    try:
        doc = fc.get_document(args.id)
        fields = parse_fields_arg(args.fields)
        if fields:
            doc.update(fields)
            print(f"Updated document: {doc}")
        else:
            print("No fields to update")
    except Exception as e:
        print(f"Error updating document: {e}", file=sys.stderr)
        return 1
    return 0


def attach_cmd(dw: docuware.Client, args: argparse.Namespace) -> Optional[int]:
    fc = get_file_cabinet(dw, args.file_cabinet)
    if not fc:
        print(f"File cabinet '{args.file_cabinet}' not found", file=sys.stderr)
        return 1

    try:
        doc = fc.get_document(args.id)
        att = doc.upload_attachment(args.file)
        print(f"Added attachment: {att}")
    except Exception as e:
        print(f"Error attaching file: {e}", file=sys.stderr)
        return 1
    return 0


def detach_cmd(dw: docuware.Client, args: argparse.Namespace) -> Optional[int]:
    fc = get_file_cabinet(dw, args.file_cabinet)
    if not fc:
        print(f"File cabinet '{args.file_cabinet}' not found", file=sys.stderr)
        return 1

    try:
        doc = fc.get_document(args.id)
        # Find attachment
        attachment = None
        for att in doc.attachments:
            if att.id == args.attachment_id:
                attachment = att
                break

        if attachment:
            attachment.delete()
            print(f"Deleted attachment: {attachment}")
        else:
            print(f"Attachment '{args.attachment_id}' not found", file=sys.stderr)
            return 1
    except Exception as e:
        print(f"Error detaching file: {e}", file=sys.stderr)
        return 1
    return 0


def list_cmd(dw: docuware.Client, args: argparse.Namespace) -> Optional[int]:
    def show_field(fld: types.SearchFieldP) -> None:
        print(indent(3), fld)
        if args.field and utils.name_key(fld.name) == args.field:
            for choice in fld.values():
                print(indent(4), choice)

    def show_searchdialog(dlg: types.SearchDialogP) -> None:
        print(indent(2), dlg)
        for fld in sorted(dlg.fields.values(), key=lambda f: f.name):
            show_field(fld)

    def show_dialog(dlg: types.DialogP) -> None:
        if args.dialog is None or utils.name_key(dlg.name) == args.dialog:
            if isinstance(dlg, docuware.SearchDialog):
                show_searchdialog(dlg)  # type: ignore
            else:
                print(indent(2), dlg)

    def show_filecabinet(fc: types.FileCabinetP) -> None:
        if args.file_cabinet is None or utils.name_key(fc.name) == args.file_cabinet:
            print(indent(1), fc)
            for dlg in fc.dialogs:
                show_dialog(dlg)

    def show_org(org: types.OrganizationP) -> None:
        print(org)
        for fc in org.all_cabinets:
            show_filecabinet(fc)

    for org in dw.organizations:
        show_org(org)
    return 0


def info_cmd(dw: docuware.Client, args: argparse.Namespace) -> Optional[int]:
    for org in dw.organizations:
        print(org)
        print(indent(1), "Company names:")
        for cn in org.info.get("CompanyNames") or []:
            print(indent(2), cn)
        print(indent(1), "Company address:")
        for al in org.info.get("AddressLines") or []:
            print(indent(2), al)
        print(indent(1), "Administrator:", org.info.get("Administrator"))
        print(indent(1), "Email:", org.info.get("EMail"))
        print(indent(1), "System number:", org.info.get("SystemNumber"))
        print(
            indent(1),
            "Runtime:",
            org.info.get("RuntimeVersion"),
            org.info.get("OrganizationType"),
        )
    return 0


COMMANDS: Dict[str, Any] = {
    "list": list_cmd,
    "search": search_cmd,
    "get": get_cmd,
    "info": info_cmd,
    "create": create_cmd,
    "update": update_cmd,
    "attach": attach_cmd,
    "detach": detach_cmd,
}


def main() -> None:
    args = parse_arguments()
    code = None

    try:
        verify = not args.ignore_certificate
        cred_file = args.credentials_file
        if cred_file is None:
            cred_file = docuware.default_credentials_file()
        elif cred_file.is_dir():
            raise docuware.AccountError(f"{cred_file} is a directory, not a file")
        cred_file.parent.mkdir(exist_ok=True, parents=True)

        if args.subcommand == "login":
            password = args.password
            if (
                args.username
                and not password
                and not os.environ.get("DW_PASSWORD")
                and sys.stdin.isatty()
            ):
                password = getpass.getpass("Password: ")
            docuware.connect(
                url=args.url,
                username=args.username,
                password=password,
                organization=args.organization,
                verify_certificate=verify,
                credentials_file=cred_file,
            )
            print("Login successful", file=sys.stderr)
        else:
            if not cred_file.exists():
                raise docuware.AccountError("Please log in first!")
            dw = docuware.connect(
                verify_certificate=verify,
                credentials_file=cred_file,
            )
            func = COMMANDS.get(args.subcommand)
            if func:
                code = func(dw, args)
    except docuware.DocuwareClientException as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        code = 1
    except BrokenPipeError:
        pass
    except KeyboardInterrupt:
        code = 255

    sys.exit(code if code else 0)


if __name__ == "__main__":
    main()
