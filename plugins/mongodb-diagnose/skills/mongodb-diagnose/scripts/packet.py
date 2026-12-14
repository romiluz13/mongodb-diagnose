"""Verify a packet before exposing any of its modules to isolated Python.

The trusted entry point hashes this loader before executing its bytes. The
loader pins every other member, with the two launcher pins blanked to break
the dependency cycle. MANIFEST.sha256 always contains the actual file hashes.
Run tools/build_packet.py after changing any packet member.
"""

import datetime
from hashlib import sha256
from importlib.abc import SourceLoader
from importlib.util import spec_from_loader
from pathlib import Path
import re
import sys


INVENTORY_SHA256 = "d024a91601ab8c9ad52c0ed95e428199c6c03b388b7b61429cf5cf6bd62fcb3b"
MANIFEST = "scripts/MANIFEST.sha256"
LOADER = "scripts/packet.py"
LAUNCHERS = {"scripts/diag.py", "scripts/hook.py"}
REQUIRED = LAUNCHERS | {LOADER, "scripts/forms.json", "scripts/tools-policy.json",
                        "SKILL.md", "references/shell-and-recording.md"}
POLICY = "agents/openai.yaml"
POLICY_BYTES = b"policy:\n  allow_implicit_invocation: false\n"
_source = None


def _contents(directory, expected):
    """Check immediate children without following a link to a subdirectory."""
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError(f"missing or linked packet directory {directory.name}")
    names = {path.name for path in directory.iterdir()}
    if names != expected:
        raise ValueError(f"unexpected or missing packet members in {directory.name}: "
                         + ", ".join(sorted(names ^ expected)))


def _read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError(f"missing, linked or non-regular packet file {path.name}")
    return path.read_bytes()


def _destination(name):
    return "diag.py" if name == "scripts/diag.py" else "skill/" + name


def _entries(raw):
    entries = {}
    for line in raw.decode("ascii").splitlines(keepends=True):
        match = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9_./-]+)\n", line)
        if not match:
            raise ValueError("invalid packet manifest line")
        digest, name = match.groups()
        if name not in REQUIRED and not re.fullmatch(
                r"references/[\w-][\w.-]*\.md|scripts/[A-Za-z_]\w*\.py", name):
            raise ValueError(f"invalid packet entry {name}")
        if name in entries:
            raise ValueError(f"repeated packet entry {name}")
        entries[name] = digest
    if missing := REQUIRED - entries.keys():
        raise ValueError("packet manifest lacks " + ", ".join(sorted(missing)))
    if list(entries) != sorted(entries):
        raise ValueError("unsorted packet manifest")
    return entries


def _check_pin(files):
    """Bind verified bytes to the launcher, even if a manifest was replaced."""
    pin = b'PACKET_SHA256 = "' + sha256(files[LOADER]).hexdigest().encode() + b'"'
    normalized = sha256()
    for name, data in files.items():
        if name == LOADER:
            continue
        if name in LAUNCHERS:
            if data.splitlines().count(pin) != 1:
                raise ValueError(f"{name} does not pin this loader")
            data = data.replace(pin, b'PACKET_SHA256 = ""')
        normalized.update(f"{sha256(data).hexdigest()}  {name}\n".encode())
    if normalized.hexdigest() != INVENTORY_SHA256:
        raise ValueError("packet inventory differs from launcher pin")


def _snapshot(skill, installed):
    if installed:
        _contents(skill.parent, {"diag.py", "skill"})
    _contents(skill, {"SKILL.md", "scripts", "references"} | (set() if installed else {"agents"}))
    if not installed:
        _contents(skill / "agents", {"openai.yaml"})
        if _read(skill / POLICY) != POLICY_BYTES:
            raise ValueError(f"{POLICY} must set policy allow_implicit_invocation: false")
    scripts = skill / "scripts"
    if scripts.is_symlink() or not scripts.is_dir():
        raise ValueError("missing or linked scripts directory")
    raw = _read(skill / MANIFEST)
    entries = _entries(raw)
    for folder in ("scripts", "references"):
        expected = {name.split("/")[1] for name in entries if name.startswith(folder + "/")}
        if folder == "scripts":
            expected.add("MANIFEST.sha256")
            if installed:
                expected.remove("diag.py")
        _contents(skill / folder, expected)
    files = {}
    for name, digest in entries.items():
        path = skill.parent / _destination(name) if installed else skill / name
        data = _read(path)
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"{name} does not match the packet manifest")
        files[name] = data
    _check_pin(files)
    return raw, files


class _Modules(SourceLoader):
    """Path-entry finder and loader backed only by the verified snapshot."""

    def __init__(self, directory, files):
        self.directory = directory
        self.policy = files["scripts/tools-policy.json"]
        self.forms = files["scripts/forms.json"]
        self.modules = {Path(name).stem: data for name, data in files.items()
                        if name.endswith(".py") and name not in LAUNCHERS}

    def find_spec(self, fullname, target=None):
        if fullname in self.modules:
            return spec_from_loader(fullname, self)
        return None

    def get_filename(self, fullname):
        return str(self.directory / (fullname + ".py"))

    def get_data(self, path):
        return self.modules[Path(path).stem]


def bootstrap(entry_file: str) -> tuple[Path | None, str]:
    """Check the exact tree and expose script imports only after all pins pass."""
    global _source
    entry = Path(entry_file).absolute()
    if entry.resolve() != entry:
        raise ValueError("linked packet entry")
    installed = entry.parent.name == "tools" and entry.name == "diag.py"
    if not installed and (entry.parent.name != "scripts" or "scripts/" + entry.name not in LAUNCHERS):
        raise ValueError("unexpected packet entry")
    skill = entry.parent / "skill" if installed else entry.parent.parent
    raw, files = _snapshot(skill, installed)
    directory = skill / "scripts"
    finder = _Modules(directory, files)
    if conflicts := finder.modules.keys() & (sys.stdlib_module_names | (sys.modules.keys() - {"packet"})):
        raise ValueError("conflicting packet modules: " + ", ".join(sorted(conflicts)))
    sys.path_importer_cache[str(directory)] = finder
    sys.path.insert(0, str(directory))
    _source = None if installed else (skill, raw, files)
    return (entry.parent.parent if installed else None), sha256(raw).hexdigest()


def verify(root: Path, digest: str) -> None:
    """Check a bound run from the source hook without executing its launcher."""
    if root.resolve() != root.absolute():
        raise ValueError("linked packet root")
    raw, _ = _snapshot(root / "tools/skill", installed=True)
    if sha256(raw).hexdigest() != digest:
        raise ValueError("installed packet differs from bound build")


def install() -> Path:
    """Publish a new run atomically from the same bytes verified at bootstrap."""
    if _source is None:
        raise ValueError("install requires a verified source packet")
    skill, raw, files = _source
    base = Path.cwd() / "mongodb-diagnostics"
    if base.is_symlink():
        raise ValueError("mongodb-diagnostics is a symlink")
    base.mkdir(exist_ok=True)
    clock = datetime.datetime.now(datetime.timezone.utc)
    while True:
        run = base / clock.strftime("%Y%m%dT%H%M%SZ")
        try:
            run.mkdir(mode=0o700)
            break
        except FileExistsError:
            clock += datetime.timedelta(seconds=1)
    incoming = run / ".tools-incoming"
    incoming.mkdir()
    for name, data in (files | {MANIFEST: raw}).items():
        destination = incoming / _destination(name)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as output:
            output.write(data)
        destination.chmod(0o444)
    (run / "SKILL-SOURCE").write_text(str(skill / "SKILL.md") + "\n", encoding="utf-8")
    try:
        with (base / ".gitignore").open("x", encoding="utf-8") as ignore:
            ignore.write("*\n")
    except FileExistsError:
        pass
    incoming.rename(run / "tools")
    return run
