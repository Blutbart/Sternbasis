"""Lesen aus einem Ordner, der auf einem Netzlaufwerk liegen kann.

Fällt das Laufwerk mitten im Lesen weg, sieht es aus, als gäbe es jede einzelne Datei nicht mehr. Daraus darf die App
nie schließen, dass Seiten fehlen. Deshalb fragt sie nach jedem Fehler nach, ob der Ordner noch antwortet. Tut er das,
geht es nur um diese eine Datei. Sonst kommt DriveGone, und wer liest, bricht ab und behält seinen letzten Stand.
"""
import errno
import os

AWAY = "Das Laufwerk antwortet nicht. Ist es verbunden?"
BROKEN_MAX = 20    # So viele defekte Dateien hat kein gutes Laufwerk. Dann ist die Verbindung schuld.
_LOST = {errno.ETIMEDOUT, errno.EHOSTDOWN, errno.EHOSTUNREACH, errno.ENETDOWN, errno.ENETUNREACH, errno.ENOTCONN,
         errno.ECONNRESET, errno.EPIPE, errno.ESTALE, errno.ENXIO, errno.ENODEV}
_ORDINARY = (FileNotFoundError, NotADirectoryError, PermissionError)   # gelöscht, umbenannt, gesperrt
_SENTENCES = {errno.ENOSPC: "Es ist kein Platz mehr frei.", errno.EROFS: "Das Laufwerk ist schreibgeschützt.",
              errno.EACCES: "Der Zugriff ist nicht erlaubt.", errno.EPERM: "Der Zugriff ist nicht erlaubt.",
              errno.ENOENT: "Die Datei wurde nicht gefunden.", errno.ENAMETOOLONG: "Der Name ist zu lang."}


class DriveGone(OSError):
    """Das Laufwerk antwortet nicht (mehr)."""

    def __init__(self, text: str = AWAY):
        super().__init__(text)


class EmptyFolder(DriveGone):
    """Der Ordner ist da, aber leer, obwohl er vorher Seiten hatte. So sieht ein Einhängepunkt ohne sein Laufwerk aus."""


def lost(e: Exception) -> bool:
    """Liegt der Fehler am Laufwerk und nicht an einer Datei?"""
    return isinstance(e, DriveGone) or isinstance(e, OSError) and (e.errno in _LOST or e.errno == errno.EIO)


def sentence(e: Exception) -> str:
    """Ein Fehler als Satz, ohne Nummern und englische Wörter."""
    if isinstance(e, OSError) and e.errno is not None:
        return AWAY if lost(e) else _SENTENCES.get(e.errno) or str(e.strerror or e)
    return str(e.args[0] if e.args else e)


class Reading:
    """Ein Durchgang durch einen Ordner."""

    def __init__(self, root):
        self.root = os.fspath(root)
        self.broken = 0           # Dateien und Ordner, die da sind und sich trotzdem nicht lesen lassen
        self.forbidden = set()    # Ordner mit gesperrten Dateien, in denen schon nachgesehen wurde

    def attempt(self, path, fn):
        """Das Ergebnis von fn() oder None, wenn sich genau diese Datei nicht lesen lässt."""
        for last in (False, True):
            try:
                return fn()
            except OSError as e:
                self.still_there(path, e)
                if isinstance(e, _ORDINARY):
                    return None
                if last:
                    self._count(e)
        return None

    def walk(self, top=None):
        """Wie os.walk. Ordner, die sich nicht lesen lassen, fehlen in der Liste."""
        found = False

        def failed(e: OSError) -> None:
            path = e.filename or self.root
            self.still_there(path, e)
            if isinstance(e, _ORDINARY):
                return
            try:
                os.listdir(path)
            except OSError:
                self._count(e)
            else:   # nur ein Aussetzer, aber os.walk hat den Ordner schon ausgelassen
                raise DriveGone() from e

        for step in os.walk(self.root if top is None else top, onerror=failed):
            found = found or bool(step[1] or step[2])
            yield step
        if found:
            self.still_there(os.path.join(self.root, "."))

    def still_there(self, path, e: "OSError | None" = None) -> None:
        """Wirft DriveGone, wenn der Ordner, in dem path liegt, nicht mehr antwortet."""
        path = os.fspath(path)
        parent = os.path.dirname(path)
        if e is not None and e.errno in _LOST:
            raise DriveGone() from e
        if isinstance(e, PermissionError) and path != self.root:
            if parent in self.forbidden:
                return
            self.forbidden.add(parent)
        try:
            filled = os.listdir(self.root)
        except PermissionError:
            raise
        except OSError as gone:
            raise DriveGone() from gone
        if path == self.root:
            return
        if not filled:   # ein Einhängepunkt ohne sein Laufwerk
            raise DriveGone() from e
        try:
            os.listdir(parent)
        except _ORDINARY:
            pass         # inzwischen umbenannt oder gelöscht
        except OSError as gone:
            raise DriveGone() from gone

    def _count(self, e: OSError) -> None:
        self.broken += 1
        if self.broken > BROKEN_MAX:
            raise DriveGone() from e
