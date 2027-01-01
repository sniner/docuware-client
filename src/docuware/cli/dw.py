"""Search, download and change documents in DocuWare.

Run "dw-client login" first. The other commands use the login it saves.
"""

from __future__ import annotations

import argparse
import getpass
import os
import pathlib
import shlex
import subprocess
import sys
import traceback
from collections.abc import Sequence

import docuware
from docuware import utils


class CliError(Exception):
    """The command cannot be carried out. main() prints the message."""


# --- Command line ---


def _parent_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(add_help=False)


def parse_arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="dw-client",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=__doc__,
    )
    parser.add_argument(
        "--credentials-file",
        type=pathlib.Path,
        help="File with the saved login",
    )
    parser.add_argument("--verbose", action="store_true", help="Output more messages")
    parser.add_argument(
        "--ignore-certificate",
        action="store_true",
        help="Do not verify the certificate of the server",
    )

    cabinet = _parent_parser()
    cabinet.add_argument(
        "--file-cabinet",
        required=True,
        help="Name of the file cabinet or basket",
    )
    document = _parent_parser()
    document.add_argument("--id", required=True, help="Document ID")
    annotations = _parent_parser()
    annotations.add_argument(
        "--annotations",
        action="store_true",
        help="Download as PDF with the annotations",
    )

    # required=True: without a subcommand argparse prints usage and exits(2)
    # instead of silently connecting and doing nothing.
    commands = parser.add_subparsers(
        dest="subcommand",
        required=True,
        metavar="COMMAND",
        title="commands",
    )
    _add_login(commands)
    _add_list(commands)
    _add_info(commands)
    _add_search(commands, [cabinet, annotations])
    _add_get(commands, [cabinet, document, annotations])
    _add_create(commands, [cabinet])
    _add_update(commands, [cabinet, document])
    _add_attach(commands, [cabinet, document])
    _add_detach(commands, [cabinet, document])
    return parser.parse_args(argv)


def _add_login(commands: argparse._SubParsersAction) -> None:
    text = "Log in to a DocuWare server and save the login"
    parser = commands.add_parser("login", help=text, description=text)
    parser.add_argument("--url", help="URL of the DocuWare server")
    parser.add_argument("--username", help="User name")
    parser.add_argument(
        "--password",
        help="Password (omit to be prompted; avoids exposing it in the process list)",
    )
    parser.add_argument("--organization", help="Name or ID of the organization")
    parser.set_defaults(func=login_cmd)


def _add_list(commands: argparse._SubParsersAction) -> None:
    text = "List file cabinets, baskets, dialogs and fields"
    parser = commands.add_parser("list", help=text, description=text)
    parser.add_argument("--file-cabinet", help="Show only this file cabinet or basket")
    parser.add_argument("--dialog", help="Show only the dialog with this name")
    parser.add_argument("--field", help="Show values of the field with this name")
    parser.set_defaults(func=list_cmd)


def _add_info(commands: argparse._SubParsersAction) -> None:
    text = "Show information about the DocuWare installation"
    parser = commands.add_parser("info", help=text, description=text)
    parser.set_defaults(func=info_cmd)


def _add_search(
    commands: argparse._SubParsersAction,
    parents: list[argparse.ArgumentParser],
) -> None:
    text = "Search for documents"
    parser = commands.add_parser("search", help=text, description=text, parents=parents)
    parser.add_argument(
        "--download",
        choices=("document", "attachments", "all"),
        help="Save the documents found in the current directory",
    )
    parser.add_argument(
        "--order-by",
        action="append",
        default=[],
        metavar="FIELD[:asc|desc]",
        help=(
            "Sort the result by a field (default direction: asc). "
            "May be given multiple times for multi-field sort, "
            "e.g. --order-by DocDate:desc --order-by DocNo:asc"
        ),
    )
    parser.add_argument("conditions", nargs="*", help="Search terms: FIELDNAME=VALUE")
    parser.set_defaults(func=search_cmd)


def _add_get(
    commands: argparse._SubParsersAction,
    parents: list[argparse.ArgumentParser],
) -> None:
    text = "Show or download a document"
    parser = commands.add_parser("get", help=text, description=text, parents=parents)
    parser.add_argument(
        "--attachment",
        help=(
            'Download "document", the attachment with this ID, '
            'or "*" for all attachments (needs a directory as --output)'
        ),
    )
    parser.add_argument(
        "--output",
        type=pathlib.Path,
        help="File or directory for the download (default: standard output)",
    )
    parser.set_defaults(func=get_cmd)


def _add_create(
    commands: argparse._SubParsersAction,
    parents: list[argparse.ArgumentParser],
) -> None:
    text = "Create a document"
    parser = commands.add_parser("create", help=text, description=text, parents=parents)
    parser.add_argument("--file", type=pathlib.Path, help="File to upload (optional)")
    parser.add_argument("fields", nargs="*", help="Fields: FIELDNAME=VALUE")
    parser.set_defaults(func=create_cmd)


def _add_update(
    commands: argparse._SubParsersAction,
    parents: list[argparse.ArgumentParser],
) -> None:
    text = "Change index fields of a document"
    parser = commands.add_parser("update", help=text, description=text, parents=parents)
    parser.add_argument("fields", nargs="*", help="Fields: FIELDNAME=VALUE")
    parser.set_defaults(func=update_cmd)


def _add_attach(
    commands: argparse._SubParsersAction,
    parents: list[argparse.ArgumentParser],
) -> None:
    text = "Add an attachment to a document"
    parser = commands.add_parser("attach", help=text, description=text, parents=parents)
    parser.add_argument("--file", type=pathlib.Path, required=True, help="File to attach")
    parser.set_defaults(func=attach_cmd)


def _add_detach(
    commands: argparse._SubParsersAction,
    parents: list[argparse.ArgumentParser],
) -> None:
    text = "Delete an attachment of a document"
    parser = commands.add_parser("detach", help=text, description=text, parents=parents)
    parser.add_argument("--attachment-id", required=True, help="Attachment ID")
    parser.set_defaults(func=detach_cmd)


# --- Shared steps of the commands ---


def command_line(args: argparse.Namespace, *command: str) -> str:
    """A command for the user to run, with the global options of this call."""
    words = ["dw-client"]
    if args.credentials_file:
        words += ["--credentials-file", str(args.credentials_file)]
    if args.ignore_certificate:
        words.append("--ignore-certificate")
    words += command
    return subprocess.list2cmdline(words) if os.name == "nt" else shlex.join(words)


def credentials_file(args: argparse.Namespace) -> pathlib.Path:
    path = args.credentials_file or docuware.default_credentials_file()
    if path.is_dir():
        raise CliError(f"{path} is a directory, not a file")
    return path


def connect(args: argparse.Namespace) -> docuware.DocuwareClient:
    path = credentials_file(args)
    if not path.exists():
        login = command_line(args, "login", "--url", "URL", "--username", "NAME")
        raise CliError(f"no login saved in {path}; run `{login}` first")
    return docuware.connect(
        verify_certificate=not args.ignore_certificate,
        credentials_file=path,
    )


def get_file_cabinet(
    dw: docuware.DocuwareClient,
    args: argparse.Namespace,
) -> docuware.FileCabinet:
    wanted = utils.name_key(args.file_cabinet)
    for org in dw.organizations:
        for fc in org.all_cabinets:
            if utils.name_key(fc.name) == wanted:
                return fc
    raise CliError(
        f"there is no file cabinet or basket {args.file_cabinet!r}; "
        f"run `{command_line(args, 'list')}` to see the names",
    )


def get_document(args: argparse.Namespace) -> docuware.Document:
    return get_file_cabinet(connect(args), args).get_document(args.id)


def get_attachment(
    doc: docuware.Document,
    attachment_id: str,
    args: argparse.Namespace,
) -> docuware.DocumentAttachment:
    for att in doc.attachments:
        if att.id == attachment_id:
            return att
    show = command_line(args, "get", "--file-cabinet", args.file_cabinet, "--id", args.id)
    raise CliError(
        f"document {args.id} has no attachment {attachment_id!r}; "
        f"run `{show}` to see the IDs",
    )


def parse_fields_arg(specs: list[str]) -> dict[str, str]:
    fields = {}
    for spec in specs:
        name, separator, value = spec.partition("=")
        if not separator:
            raise CliError(
                f"{spec!r} is not a field, expected FIELDNAME=VALUE; nothing was changed",
            )
        fields[name] = value
    return fields


def parse_order_by(specs: list[str]) -> list[tuple[str, str]]:
    result = []
    for spec in specs:
        name, separator, direction = spec.partition(":")
        result.append((name.strip(), direction.strip() if separator else "asc"))
    return result


def check_upload_file(path: pathlib.Path) -> None:
    if not path.is_file():
        raise CliError(f"there is no file {path}; nothing was changed")


def download(
    item: docuware.Document | docuware.DocumentAttachment,
    output: pathlib.Path,
    args: argparse.Namespace,
) -> None:
    """Save ``item`` as ``output``, or under its own name if that is a directory."""
    data, _mime, name = item.download(keep_annotations=args.annotations)
    path = docuware.write_binary_file(data, output / name if output.is_dir() else output)
    if args.verbose:
        print(f"Downloaded {name} to {path}", file=sys.stderr)


def indent(n: int) -> str:
    return " " * (n * 4 - 1)


def print_document(doc: docuware.Document, args: argparse.Namespace) -> None:
    print(doc)
    print(indent(1), "Metadata")
    for fld in doc.fields:
        if fld.value is not None and (not fld.internal or args.verbose):
            print(indent(2), fld)
    print(indent(1), "Attachments")
    for att in doc.attachments:
        print(indent(2), att)


# --- Commands ---


def login_cmd(args: argparse.Namespace) -> None:
    path = credentials_file(args)
    path.parent.mkdir(exist_ok=True, parents=True)
    # Passed on as an argument, because connect() does not save it from the environment
    password = args.password or os.environ.get("DW_PASSWORD")
    if args.username and not password and sys.stdin.isatty():
        password = getpass.getpass("Password: ")
    docuware.connect(
        url=args.url,
        username=args.username,
        password=password,
        organization=args.organization,
        verify_certificate=not args.ignore_certificate,
        credentials_file=path,
    )
    print("Login successful", file=sys.stderr)


def list_cmd(args: argparse.Namespace) -> None:
    def selected(name: str, wanted: str | None) -> bool:
        return wanted is None or utils.name_key(name) == utils.name_key(wanted)

    def show_dialog(dlg: docuware.Dialog) -> None:
        print(indent(2), dlg)
        if not isinstance(dlg, docuware.SearchDialog):
            return
        for fld in sorted(dlg.fields.values(), key=lambda f: f.name):
            print(indent(3), fld)
            if args.field and selected(fld.name, args.field):
                for choice in fld.values():
                    print(indent(4), choice)

    for org in connect(args).organizations:
        print(org)
        for fc in org.all_cabinets:
            if selected(fc.name, args.file_cabinet):
                print(indent(1), fc)
                for dlg in fc.dialogs:
                    if selected(dlg.name, args.dialog):
                        show_dialog(dlg)


def info_cmd(args: argparse.Namespace) -> None:
    for org in connect(args).organizations:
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


def search_cmd(args: argparse.Namespace) -> None:
    if not args.conditions:
        raise CliError("no search conditions given, expected FIELDNAME=VALUE")
    dlg = get_file_cabinet(connect(args), args).search_dialog()
    if dlg is None:
        raise CliError(f"{args.file_cabinet!r} has no search dialog")

    here = pathlib.Path()
    result = dlg.search(args.conditions, order_by=parse_order_by(args.order_by))
    for n, item in enumerate(result, start=1):
        doc = item.document
        print(f"{n}: ", end="")
        print_document(doc, args)
        if args.download in ("document", "all"):
            download(doc, here, args)
        if args.download in ("attachments", "all"):
            for att in doc.attachments:
                download(att, here, args)


def get_cmd(args: argparse.Namespace) -> None:
    if args.attachment == "*" and not (args.output and args.output.is_dir()):
        raise CliError("--attachment '*' needs an existing directory as --output")

    doc = get_document(args)
    if not args.attachment:
        print_document(doc, args)
        return
    if args.attachment == "*":
        for att in doc.attachments:
            download(att, args.output, args)
        return
    item = (
        doc
        if args.attachment == "document"
        else get_attachment(doc, args.attachment, args)
    )
    if args.output:
        download(item, args.output, args)
    else:
        data, _mime, _name = item.download(keep_annotations=args.annotations)
        sys.stdout.buffer.write(data)


def create_cmd(args: argparse.Namespace) -> None:
    fields = parse_fields_arg(args.fields)
    if args.file:
        check_upload_file(args.file)
    doc = get_file_cabinet(connect(args), args).create_document(fields=fields)
    print(f"Created document: {doc}")
    if not args.file:
        return
    try:
        att = doc.upload_attachment(args.file)
    except (docuware.DocuwareClientException, OSError) as exc:
        target = ("--file-cabinet", args.file_cabinet, "--id", str(doc.id))
        retry = command_line(args, "attach", *target, "--file", str(args.file))
        raise CliError(
            f"{exc}; document {doc.id} was created without the file, "
            f"run `{retry}` to add it",
        ) from exc
    print(f"Uploaded attachment: {att}")


def update_cmd(args: argparse.Namespace) -> None:
    fields = parse_fields_arg(args.fields)
    if not fields:
        raise CliError("no fields given, expected FIELDNAME=VALUE; nothing was changed")
    doc = get_document(args)
    doc.update(fields)
    print(f"Updated document: {doc}")


def attach_cmd(args: argparse.Namespace) -> None:
    check_upload_file(args.file)
    att = get_document(args).upload_attachment(args.file)
    print(f"Added attachment: {att}")


def detach_cmd(args: argparse.Namespace) -> None:
    attachment = get_attachment(get_document(args), args.attachment_id, args)
    attachment.delete()
    print(f"Deleted attachment: {attachment}")


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_arguments(argv)
    code = 1
    try:
        args.func(args)
        code = 0
    except BrokenPipeError:
        code = 0
    except KeyboardInterrupt:
        code = 255
    except (CliError, docuware.DocuwareClientException, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001 (a message instead of a traceback)
        print(f"ERROR: unexpected {type(exc).__name__}: {exc}", file=sys.stderr)
        if args.verbose:
            traceback.print_exc()
        else:
            print("Use --verbose before the command for details", file=sys.stderr)
    sys.exit(code)


if __name__ == "__main__":
    main()
