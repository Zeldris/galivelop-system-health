"""What `gvsh needs` prints for a person."""

from collections.abc import Iterable, Iterator

from gvsh.amounts import size
from gvsh.names import plain
from gvsh.needs import Kind, RepoNeeds, Result, Status, Survey, Use, Why, load_catalog
from gvsh.texts import Texts


def _required(result: Result) -> bool:
    return result.need.use is not Use.EXTRA


class _Page:
    def __init__(self, found: Survey, texts: Texts) -> None:
        self._found = found
        self._texts = texts
        self._ports = load_catalog().ports

    def _path(self, path: str) -> str:
        home = self._found.home
        if home and (path == home or path.startswith(f"{home.rstrip('/')}/")):
            path = f"~{path[len(home.rstrip('/')):]}"
        return plain(path)

    def _what(self, result: Result) -> str:
        need, texts = result.need, self._texts
        if need.kind is Kind.SPACE:
            return texts("needs.space", size=size(need.bytes, texts), folder=self._path(need.name))
        if need.kind is Kind.SERVICE:
            return texts("needs.service", name=plain(need.name))
        return plain(f"{need.name} {need.version}" if need.version else need.name)

    def _state(self, result: Result) -> str:
        need, texts, why = result.need, self._texts, result.why
        if result.status is Status.MET:
            if result.found is None:
                return texts("needs.met")
            if result.found.version:
                return texts("needs.met.version", version=plain(result.found.version))
            return texts("needs.met.path", path=self._path(result.found.path))
        if why is Why.VERSION and result.found.version is None:
            return texts("needs.why.version.unlisted", path=self._path(result.found.path))
        values = {
            Why.VERSION: lambda: {"version": plain(result.found.version)},
            # What is short, and not what there is: rounded, that and the asked can look the same.
            Why.ROOM: lambda: {"short": size(need.bytes - result.there, texts)},
            Why.SILENT: lambda: {"port": self._ports[need.name]},
            Why.BOXED: lambda: {"box": plain(need.box)},
            Why.NO_VERSION: lambda: {"path": self._path(result.found.path)},
            Why.UNREAD: lambda: {
                "source": self._path(result.problem.source),
                "reason": texts(f"reason.{result.problem.reason.value}"),
            },
        }.get(why, dict)()
        return texts(f"needs.why.{why.value}", **values)

    def _line(self, result: Result) -> str:
        use = self._texts(f"needs.use.{result.need.use.value}")
        return f"  {self._what(result)} ({use}): {self._state(result)}"

    def one(self, repo: RepoNeeds) -> Iterator[list[str]]:
        if not repo.results:
            yield [self._texts("needs.none", repo=plain(repo.repo))]
            return
        yield [f"{plain(repo.repo)}:", *(self._line(result) for result in repo.results)]

    def _item(self, result: Result) -> str:
        """In the line of a repo. That something is not there goes without saying; another reason does not."""
        if result.why in (Why.ABSENT, Why.SILENT):
            return self._what(result)
        return f"{self._what(result)} ({self._state(result)})"

    def _extras(self, key: str, results: Iterable[tuple[str, list[Result]]]) -> list[str]:
        """One line per repo."""
        lines = []
        for repo, found in results:
            items = [self._item(result) for result in found]
            if items:
                lines.append(f"  {plain(repo)}: {', '.join(items)}")
        return [self._texts(key), *lines] if lines else []

    def all(self) -> Iterator[list[str]]:
        texts = self._texts
        short, unsure, fine, silent = [], [], [], []
        extras: list[tuple[str, list[Result]]] = []
        unread: list[tuple[str, list[Result]]] = []
        for repo in self._found.repos:
            required = [result for result in repo.results if _required(result)]
            missing = [result for result in required if result.status is Status.MISSING]
            unknown = [result for result in required if result.status is Status.UNKNOWN]
            if missing:
                short.append((repo, missing, unknown))
            elif unknown:
                unsure.append((repo, unknown))
            elif repo.results:
                fine.append(plain(repo.repo))
            else:
                silent.append(plain(repo.repo))
            optional = [result for result in repo.results if not _required(result)]
            extras.append((repo.repo, [r for r in optional if r.status is Status.MISSING]))
            unread.append((repo.repo, [r for r in optional if r.status is Status.UNKNOWN]))
        for repo, missing, unknown in sorted(short, key=lambda item: (-len(item[1]), item[0].repo)):
            title = texts("needs.missing", repo=plain(repo.repo), count=len(missing))
            yield [title, *(self._line(result) for result in (*missing, *unknown))]
        for repo, unknown in unsure:
            title = texts("needs.unsure", repo=plain(repo.repo))
            yield [title, *(self._line(result) for result in unknown)]
        rest = []
        if fine:
            rest.append(texts("needs.fine", repos=", ".join(fine)))
        if silent:
            rest.append(texts("needs.no_needs", repos=", ".join(silent)))
        yield rest
        yield self._extras("needs.extras", extras)
        yield self._extras("needs.extras_unread", unread)


def render(found: Survey, texts: Texts, repo: str | None = None) -> str:
    """With `repo`, all it asks; without it, what is missing or unknown of each one."""
    page = _Page(found, texts)
    blocks = page.all() if repo is None else page.one(found.repos[0])
    return "\n\n".join("\n".join(block) for block in blocks if block)
