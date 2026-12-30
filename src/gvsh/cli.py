"""Command line of gvsh.

argparse's own strings are not translated by it, so every one that can reach a person is replaced here: the usage
prefix (formatter), the headings and the help of `-h` (own groups and option) and the errors (`exit_on_error=False`,
and `error` for those that argparse reports through it anyway).
"""

import argparse
import functools
import json
import shlex
import sys
from collections.abc import Sequence

from gvsh import __version__, check, measure, needs_page, space, workloads
from gvsh.areas import document as space_document, survey
from gvsh.diagnosis import document as report_document, examine
from gvsh.names import plain
from gvsh.needs import document as need_document, load_catalog, survey_needs
from gvsh.platforms import detect
from gvsh.texts import SUPPORTED, Texts, choose_language

USAGE_ERROR = 2
# What a shell gives to a command that Ctrl-C stops.
INTERRUPTED = 130
# Those of `measure` that say nothing without a repo.
MEASURE_OPTIONS = ("value", "folder", "limit")


class _UsageError(Exception):
    """argparse rejected the command line."""


class _Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs) -> None:
        # Raise ArgumentError, which names the option; subparsers are built with this class too.
        kwargs.setdefault("exit_on_error", False)
        super().__init__(*args, **kwargs)
        # Option name, as ArgumentError gives it -> catalog key of the only thing that can be wrong with it.
        self.option_problems: dict[str, str] = {}
        # Python 3.14 colours the usage by looking at stdout, and here it can go to stderr.
        self.color = False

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


def _build_parser(texts: Texts) -> tuple[_Parser, dict[str, _Parser]]:
    """The parser of gvsh and those of its commands, by name."""
    settings = {
        "add_help": False,
        "allow_abbrev": False,
        "formatter_class": functools.partial(_Formatter, usage_prefix=texts("cli.usage_prefix")),
    }
    parser = _Parser(prog="gvsh", description=texts("cli.description"), **settings)
    commands = parser.add_subparsers(dest="command", title=texts("cli.commands_heading"))

    def add_options(target: _Parser, flags: dict[str, str], **defaults: str) -> None:
        """`flags` (without a value) and the options of every command: name -> catalog key of the help."""
        options = target.add_argument_group(texts("cli.options_heading"))
        help_ = options.add_argument("-h", "--help", action="store_true", help=texts("cli.help_help"), **defaults)
        actions = [help_, *(options.add_argument(f, action="store_true", help=texts(k)) for f, k in flags.items())]
        language = options.add_argument(
            "--lang", metavar="{%s}" % ",".join(SUPPORTED), help=texts("cli.lang_help"), **defaults
        )
        # In the main parser, which is where the errors of a command end up.
        for action in actions:
            parser.option_problems["/".join(action.option_strings)] = "cli.takes_no_value"
        parser.option_problems["/".join(language.option_strings)] = "cli.needs_value"

    add_options(parser, {"--version": "cli.version_help"})
    # Without SUPPRESS, the default of the command would replace what was given before its name.
    for name, json_help in (
        ("check", "cli.json_help"),
        ("space", "cli.space_json_help"),
        ("needs", "cli.needs_json_help"),
        ("measure", "cli.measure_json_help"),
    ):
        about = texts(f"cli.{name}_help")
        command = commands.add_parser(name, help=about, description=about, **settings)
        if name in ("needs", "measure"):
            arguments = command.add_argument_group(texts("cli.arguments_heading"))
            help_key = "cli.repo_help" if name == "needs" else "cli.measure_repo_help"
            arguments.add_argument("repo", nargs="?", help=texts(help_key))
        if name == "measure":
            options = command.add_argument_group(texts("cli.measure_options_heading"))
            for option in MEASURE_OPTIONS:
                options.add_argument(
                    f"--{option}",
                    action="append" if option == "value" else "store",
                    metavar=texts(f"cli.{option}_metavar"),
                    help=texts(f"cli.{option}_help"),
                )
                parser.option_problems[f"--{option}"] = "cli.needs_value"
        add_options(command, {"--json": json_help}, default=argparse.SUPPRESS)
    return parser, commands.choices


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
    print(texts("cli.error", prog="gvsh", message=message), file=sys.stderr)
    return USAGE_ERROR


def _run(command: str, texts: Texts, as_json: bool, repo: str | None = None) -> None:
    if command == "needs":
        look = functools.partial(survey_needs, repo=repo)
        document, render = need_document, functools.partial(needs_page.render, repo=repo)
    else:
        look, document, render = {
            "check": (examine, report_document, check.render),
            "space": (survey, space_document, space.render),
        }[command]
    found = look(detect())
    # Only ASCII in JSON: the escapes of an output that cannot encode a character would not be valid there.
    print(json.dumps(document(found), indent=2, allow_nan=False) if as_json else render(found, texts))


def _measure_order(args: argparse.Namespace) -> measure.Order | None:
    """What to measure, None without a repo. Raises BadUsage."""
    if args.repo is None:
        for option in MEASURE_OPTIONS:
            if getattr(args, option) is not None:
                raise measure.BadUsage("cli.needs_repo", option=f"--{option}")
        return None
    repo = next(entry for entry in workloads.load_catalog().repos if entry.name == args.repo)
    return measure.read_order(repo, args.value or (), args.folder, args.limit)


def main(argv: Sequence[str] | None = None) -> int:
    """Run gvsh and return its exit code."""
    argv = sys.argv[1:] if argv is None else list(argv)
    # An output that cannot encode an accent gets it escaped instead of a traceback.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    texts = Texts(choose_language(_requested_language(argv)))
    parser, commands = _build_parser(texts)
    try:
        args, unknown = parser.parse_known_args(argv)
    except (argparse.ArgumentError, _UsageError) as error:
        name = getattr(error, "argument_name", None)
        if name in parser.option_problems:
            message = texts(parser.option_problems[name], option=name)
        elif name == "command":
            message = texts("cli.unknown_command", args=shlex.join(argv), choices=", ".join(commands))
        else:
            message = texts("cli.invalid_command_line", args=shlex.join(argv))
        return _usage_error(parser, texts, message)
    current = commands.get(args.command, parser)
    if args.lang is not None and args.lang not in SUPPORTED:
        message = texts("cli.invalid_language", value=repr(args.lang), choices=", ".join(SUPPORTED))
        return _usage_error(current, texts, message)
    if unknown:
        return _usage_error(current, texts, texts("cli.unrecognized_arguments", args=shlex.join(unknown)))
    if args.help or (args.command is None and not args.version):
        current.print_help()
    elif args.version:
        print(f"gvsh {__version__}")
    else:
        repo = getattr(args, "repo", None)
        if repo is not None:
            repos = (workloads.load_catalog() if args.command == "measure" else load_catalog()).repos
            known = [entry.name for entry in repos]
            if repo not in known:
                message = texts("cli.unknown_repo", repo=plain(shlex.join([repo])), choices=", ".join(known))
                return _usage_error(current, texts, message)
        order = None
        if args.command == "measure":
            try:
                order = _measure_order(args)
            except measure.BadUsage as error:
                return _usage_error(current, texts, texts(error.key, **error.details))
        try:
            if order is not None:
                return measure.run(detect(), order, texts, args.json)
            if args.command == "measure":
                return measure.show(detect(), texts, args.json)
            _run(args.command, texts, args.json, repo)
        except KeyboardInterrupt:
            return INTERRUPTED
    return 0
