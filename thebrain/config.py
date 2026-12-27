"""Konfiguration: Speicherort der App und Liste der eingebundenen Ordner (vaults.json).

vaults.json behält das Format der Vorgänger. Felder, die diese Version nicht mehr kennt, bleiben beim Speichern
unverändert stehen (VaultConfig.rest): So startet auch eine ältere Version weiter mit derselben Datei.
Neue Einstellungen kommen deshalb nie hier hinein, sondern in eigene Dateien.
"""
import functools
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import unicodedata
from dataclasses import MISSING, asdict, dataclass, field, fields
from pathlib import Path

from .vaultwrite import check_folder

CLUSTER_MODES = ("folder", "tag")
_changing = threading.RLock()
DEFAULT_EXCLUDE = (".git/", ".obsidian/", ".claude/", ".trash/", "node_modules/", ".thebrain/")
# Papierkörbe, Schnappschüsse und Vorschaubilder, die eine NAS, Windows oder macOS auf einem Laufwerk anlegt. Darin liegen
# gelöschte und alte Fassungen. Sie gelten immer und stehen nicht in vaults.json: Den Ordner gibt es oft länger als die NAS.
NEVER = ("#recycle/", "@Recycle/", ".recycle/", ".Recycle.Bin/", "$RECYCLE.BIN/", ".Trashes/", "#snapshot/", "@Recently-Snapshot/",
         ".snapshot/", ".zfs/", "@eaDir/", ".@__thumb/")


def app_home() -> Path:
    env = os.environ.get("THEBRAIN_HOME")
    if env:
        return Path(env)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "The Brain 2.0"  # so hieß die App früher, der Ordner bleibt
    return Path.home() / ".local" / "share" / "the-brain-2"


@dataclass
class VaultConfig:
    id: str
    name: str
    path: str
    exclude: list = field(default_factory=lambda: list(DEFAULT_EXCLUDE))
    cluster_mode: str = "folder"
    cluster_depth: int = 2
    cluster_min_size: int = 3
    catalog_path: "str | None" = "INDEX.md"
    catalog_top_n: int = 10
    title_keys: list = field(default_factory=lambda: ["titel", "title"])
    tag_keys: list = field(default_factory=lambda: ["tags"])
    watch: bool = True                                 # bei Dateiänderungen automatisch neu einlesen
    pdf_search: bool = True                            # PDFs mit Textebene durchsuchen
    ocr: bool = True                                   # Text in Scans und Bildern erkennen (Apple Vision, nur mit Hülle)
    backup_keep: int = 10                              # so viele Sicherungen je Ordner
    comment_dir: str = "Kommentare"                    # Ordner der Korrekturen (wird nie eingelesen)
    rest: dict = field(default_factory=dict)           # unbekannte Felder aus vaults.json, unverändert


_KNOWN = tuple(f.name for f in fields(VaultConfig) if f.name != "rest")
_UMLAUTE = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def slugify(name: str, fallback: str = "tresor") -> str:
    s = unicodedata.normalize("NFC", name).casefold()
    for k, v in _UMLAUTE.items():
        s = s.replace(k, v)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or fallback


# --- Lesen und Schreiben ----------------------------------------------------------------------------
def _registry_file(home: Path) -> Path:
    return Path(home) / "vaults.json"


def _check_types(v: VaultConfig) -> None:
    """Jedes Feld hat den Typ seines Vorgabewerts; Listen enthalten nur Text."""
    for f in fields(VaultConfig):
        value = getattr(v, f.name)
        if f.name in ("id", "name", "path"):
            ok = isinstance(value, str)
        elif f.name == "catalog_path":
            ok = value is None or isinstance(value, str)
        else:
            default = f.default if f.default is not MISSING else f.default_factory()
            ok = type(value) is type(default) and (f.name == "rest" or not isinstance(value, list)
                                                   or all(isinstance(x, str) for x in value))
        if not ok:
            raise TypeError(f"„{f.name}“ hat einen falschen Typ")
    if not v.comment_dir.strip():
        raise TypeError("„comment_dir“ ist leer")


def load_registry(home: Path) -> list:
    f = _registry_file(home)
    if not f.exists():
        return []
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        vaults = []
        for item in data["vaults"]:
            v = VaultConfig(**{k: x for k, x in item.items() if k in _KNOWN})
            v.rest = {k: x for k, x in item.items() if k not in _KNOWN}
            _check_types(v)
            vaults.append(v)
        return vaults
    except (json.JSONDecodeError, TypeError, KeyError, AttributeError) as e:
        raise ValueError(f"Die Datei vaults.json ist fehlerhaft ({e}). Bitte prüfen: {f}") from e


def write_json(path: Path, data, private: bool = False) -> None:
    """Schreibt JSON in die App-Daten: erst daneben, dann in einem Zug an seinen Platz."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
        os.chmod(tmp, 0o600 if private else 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _save_registry(home: Path, vaults: list) -> None:
    items = []
    for v in vaults:
        item = asdict(v)
        rest = item.pop("rest")
        items.append({**rest, **item})
    write_json(_registry_file(home), {"vaults": items})


def _alone(fn):
    """Lesen, ändern und speichern am Stück, sonst geht eine von zwei gleichzeitigen Änderungen verloren."""
    @functools.wraps(fn)
    def wrapped(*args, **kw):
        with _changing:
            return fn(*args, **kw)
    return wrapped


# --- Eingebundene Ordner ------------------------------------------------------------------------------------------
@_alone
def add_vault(home: Path, path: Path, name: "str | None" = None, catalog: bool = False) -> VaultConfig:
    folder = on_disk(Path(path).expanduser())
    if not folder.is_dir():
        raise ValueError(f"Ordner nicht gefunden: {folder}")
    resolved = str(folder.resolve())
    vaults = load_registry(home)
    if any(v.path == resolved for v in vaults):
        raise ValueError(f"Dieser Ordner ist schon eingebunden: {resolved}")
    final_name = unicodedata.normalize("NFC", name or folder.resolve().name)
    vault_id = slugify(final_name)
    if any(v.id == vault_id for v in vaults):
        raise ValueError(f"Es gibt schon einen Ordner mit der Kennung „{vault_id}“. Bitte anderen Namen wählen.")
    vault = VaultConfig(id=vault_id, name=final_name, path=resolved, catalog_path="INDEX.md" if catalog else None)
    vaults.append(vault)
    _save_registry(home, vaults)
    return vault


@_alone
def adopt_vault(home: Path, vault_id: str, name: str, path: Path) -> None:
    """Trägt einen Ordner mit der Kennung ein, die er auf der NAS hat."""
    vaults = load_registry(home)
    if not any(v.id == vault_id or v.path == str(path) for v in vaults):
        _save_registry(home, [*vaults, VaultConfig(id=vault_id, name=name, path=str(path), catalog_path=None)])


def on_disk(path: Path) -> Path:
    """Derselbe Ordner so, wie er auf der Platte heißt: Ein ä ist dort mal ein Zeichen, mal a und zwei Punkte. Der Mac macht
    keinen Unterschied, Linux schon. Gibt es ihn nicht, kommt der Pfad unverändert zurück."""
    cur = Path(path.anchor)
    for part in path.parts[1:] if path.is_absolute() and not os.path.lexists(path) else ():
        try:
            cur /= next(x for x in sorted(os.listdir(cur)) if unicodedata.normalize("NFC", x) == unicodedata.normalize("NFC", part))
        except (OSError, StopIteration):
            return path
    return cur if cur != Path(path.anchor) else path


@_alone
def find_again(home: Path) -> None:
    """Nach dem Umzug: trägt Ordner so ein, wie sie auf dieser Platte heißen."""
    vaults = load_registry(home)
    found = [str(on_disk(Path(v.path))) for v in vaults]
    if found != [v.path for v in vaults]:
        for v, path in zip(vaults, found):
            v.path = path
        _save_registry(home, vaults)


def _pick(vaults: list, vault_id: str) -> VaultConfig:
    for v in vaults:
        if v.id == vault_id:
            return v
    raise KeyError(f"Kein Ordner mit der Kennung „{vault_id}“ eingebunden.")


def get_vault(home: Path, vault_id: str) -> VaultConfig:
    return _pick(load_registry(home), vault_id)


def effective_exclude(v: VaultConfig) -> list:
    """Ausschlüsse des eingebundenen Ordners, dazu der Ordner der Korrekturen und NEVER: nie einlesen, sichern, beobachten."""
    return list(dict.fromkeys([*v.exclude, "/" + v.comment_dir.strip("/") + "/", *NEVER]))


def vault_data_dir(home: Path, vault_id: str) -> Path:
    d = Path(home) / "vaults" / vault_id
    d.mkdir(parents=True, exist_ok=True)
    return d


# --- Einstellungen prüfen -------------------------------------------------------------------------------
def validate_exclude(rules: list) -> list:
    if not isinstance(rules, list):
        raise ValueError("Ausschlüsse: bitte eine Liste angeben.")
    out = []
    for r in rules:
        if not isinstance(r, str):
            raise ValueError("Ausschlussregeln müssen Text sein.")
        r = unicodedata.normalize("NFC", r.strip())
        if not r:
            continue
        if ".." in r or "\\" in r:
            raise ValueError(f"Ungültige Ausschlussregel „{r}“: „..“ und „\\“ sind nicht erlaubt.")
        if r not in out:
            out.append(r)
    return out


def _flag(label: str):
    def check(value):
        if not isinstance(value, bool):
            raise ValueError(f"{label}: nur an oder aus.")
        return value
    return check


def _number(label: str, lo: int, hi: int):
    def check(value):
        if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
            raise ValueError(f"{label} muss eine ganze Zahl von {lo} bis {hi} sein.")
        return value
    return check


def _text(label: str, lo: int, hi: int):
    def check(value):
        w = unicodedata.normalize("NFC", value.strip()) if isinstance(value, str) else None
        if w is None or not lo <= len(w) <= hi or _CONTROL_CHARS.search(w):
            raise ValueError(f"{label}: {lo} bis {hi} Zeichen.")
        return w
    return check


def _folder(label: str):
    def check(value):
        try:
            return check_folder(value)
        except ValueError:
            raise ValueError(f"{label}: bitte einen Ordner innerhalb des eingebundenen Ordners angeben "
                             "(ohne „..“, nicht versteckt).") from None
    return check


def _mode(value):
    if value not in CLUSTER_MODES:
        raise ValueError("Bereiche bilden nach: erlaubt sind nur Ordner oder Tags.")
    return value


CHECKS = {
    "name": _text("Der Name", 1, 80),
    "exclude": validate_exclude,
    "cluster_mode": _mode,
    "cluster_depth": _number("Die Tiefe der Bereiche", 1, 10),
    "cluster_min_size": _number("Die Mindestgröße", 1, 1000),
    "watch": _flag("Automatisch neu einlesen"),
    "pdf_search": _flag("PDFs durchsuchen"),
    "ocr": _flag("Texterkennung"),
    "backup_keep": _number("Die Zahl der Sicherungen", 3, 50),
    "comment_dir": _folder("Ordner für Korrekturen"),
}
SETTING_KEYS = tuple(k for k in CHECKS if k != "name")


@_alone
def update_vault(home: Path, vault_id: str, changes: dict) -> VaultConfig:
    """Ändert Einstellungen. Alles wird zuerst geprüft; bei einem Fehler (ValueError) bleibt alles, wie es war."""
    vaults = load_registry(home)
    v = _pick(vaults, vault_id)
    if not isinstance(changes, dict):
        raise ValueError("Ungültige Änderung.")
    checked = {k: CHECKS[k](x) for k, x in changes.items() if k in CHECKS and x is not None}
    if isinstance(changes.get("catalog"), bool):
        checked["catalog_path"] = "INDEX.md" if changes["catalog"] else None
    for k, x in checked.items():
        setattr(v, k, x)
    _save_registry(home, vaults)
    return v


@_alone
def remove_vault(home: Path, vault_id: str) -> VaultConfig:
    """Trägt den Ordner aus und löscht nur die abgeleiteten App-Daten, nie etwas im Ordner selbst."""
    vaults = load_registry(home)
    removed = _pick(vaults, vault_id)
    _save_registry(home, [v for v in vaults if v.id != vault_id])
    base = (Path(home) / "vaults").resolve()
    data = Path(home) / "vaults" / vault_id
    if data.is_dir() and not data.is_symlink() and data.resolve().parent == base:
        shutil.rmtree(data)
    return removed
