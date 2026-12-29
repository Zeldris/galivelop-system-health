"""Command line of gvsh.

argparse's own strings are not translated by it, so every one that can reach a person is replaced here: the usage
prefix (formatter), the options heading and the help of `-h` (own group and option) and the errors
(`exit_on_error=False`, and `error` for those that argparse reports through it anyway).
"""

import argparse
import functools
import shlex
import sys
from collections.abc import Sequence

from gvsh import __version__
from gvsh.texts import SUPPORTED, Texts, choose_language

USAGE_ERROR = 2


class _UsageError(Exception):
    """argparse rejected the command line."""


class _Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs) -> None:
        # Raise ArgumentError, which names the option; subparsers are built with this class too.
        kwargs.setdefault("exit_on_error", False)
        super().__init__(*args, **kwargs)
        # Option name, as ArgumentError gives it -> catalog key of the only thing that can be wrong with it.
        self.option_problems: dict[str, str] = {}

    def error(self, message: str) -> None:
        # `message` is in English, so it is not shown.
        raise _UsageError


class _Formatter(argparse.HelpFormatter):
    def __init__(self, *args, usage_prefix: str, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._usage_prefix = usage_prefix

    def add_usage(self, usage, actions, groups, prefix=None) -> None:
        prefix = self._usage_prefix if prefix is None else prefix
        super().add_usage(usage, actions, groups, prefix)


def _build_parser(texts: Texts) -> _Parser:
    parser = _Parser(
        prog="gvsh",
        description=texts("cli.description"),
        add_help=False,
        allow_abbrev=False,
        formatter_class=functools.partial(_Formatter, usage_prefix=texts("cli.usage_prefix")),
    )
    options = parser.add_argument_group(texts("cli.options_heading"))
    flags = (
        options.add_argument("-h", "--help", action="store_true", help=texts("cli.help_help")),
        options.add_argument("--version", action="store_true", help=texts("cli.version_help")),
    )
    language = options.add_argument("--lang", metavar="{%s}" % ",".join(SUPPORTED), help=texts("cli.lang_help"))
    for flag in flags:
        parser.option_problems["/".join(flag.option_strings)] = "cli.takes_no_value"
    parser.option_problems["/".join(language.option_strings)] = "cli.needs_value"
    # Subcommands are registered here (add_subparsers), with their texts from the catalogs.
    return parser


def _requested_language(argv: Sequence[str]) -> str | None:
    """The value of the last `--lang`, read before parsing so that usage errors are translated too."""
    value = None
    for index, argument in enumerate(argv):
        if argument == "--":
            break
        if argument.startswith("--lang="):
            value = argument.partition("=")[2]
        elif argument == "--lang" and index + 1 < len(argv):
            value = argv[index + 1]
    return value


def _usage_error(parser: _Parser, texts: Texts, message: str) -> int:
    sys.stderr.write(parser.format_usage())
    print(texts("cli.error", prog=parser.prog, message=message), file=sys.stderr)
    return USAGE_ERROR


def main(argv: Sequence[str] | None = None) -> int:
    """Run gvsh and return its exit code."""
    argv = sys.argv[1:] if argv is None else list(argv)
    # An output that cannot encode an accent gets it escaped instead of a traceback.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    texts = Texts(choose_language(_requested_language(argv)))
    parser = _build_parser(texts)
    try:
        args, unknown = parser.parse_known_args(argv)
    except (argparse.ArgumentError, _UsageError) as error:
        name = getattr(error, "argument_name", None)
        if name in parser.option_problems:
            message = texts(parser.option_problems[name], option=name)
        else:
            message = texts("cli.invalid_command_line", args=shlex.join(argv))
        return _usage_error(parser, texts, message)
    if args.lang is not None and args.lang not in SUPPORTED:
        message = texts("cli.invalid_language", value=repr(args.lang), choices=", ".join(SUPPORTED))
        return _usage_error(parser, texts, message)
    if unknown:
        return _usage_error(parser, texts, texts("cli.unrecognized_arguments", args=shlex.join(unknown)))
    if args.version and not args.help:
        print(f"{parser.prog} {__version__}")
    else:
        parser.print_help()
    return 0
