"""Prüft die Bau-Dateien der Mac-Hülle, soweit das ohne Mac geht (übersetzt und gestartet wird sie im Mac-Job der CI)."""
import plistlib
import re
import struct
import unittest
from pathlib import Path

import thebrain

MAC = Path(__file__).resolve().parent.parent / "mac"
WEB = MAC.parent / "thebrain" / "web"


def read(name: str) -> str:
    return (MAC / name).read_text(encoding="utf-8")


def swift() -> str:
    return read("Sources/main.swift")


def swift_function(name: str) -> str:
    """Der Rumpf einer Funktion der Hülle."""
    return swift().split(f"func {name}(")[1].split("\n    }\n")[0]


class MacFilesTests(unittest.TestCase):
    def test_info_plist(self):
        data = plistlib.loads((MAC / "Info.plist").read_bytes())
        self.assertEqual(data["CFBundleIdentifier"], "io.github.blutbart.thebrain")
        self.assertEqual(data["CFBundleExecutable"], "TheBrain")
        self.assertEqual(data["LSMinimumSystemVersion"], "14.0")
        self.assertEqual(data["CFBundleShortVersionString"], "__VERSION__")

    def test_info_plist_accepts_folders(self):
        data = plistlib.loads((MAC / "Info.plist").read_bytes())
        types = data["CFBundleDocumentTypes"]
        folder = [t for t in types if "public.folder" in t.get("LSItemContentTypes", [])]
        self.assertEqual(len(folder), 1)
        self.assertEqual(folder[0]["CFBundleTypeRole"], "Viewer")
        self.assertEqual(folder[0]["LSHandlerRank"], "Alternate")

    def test_asks_only_for_what_it_uses(self):
        # Finder, Kalender, Kamera und Ähnliches fragt die App nie an.
        data = plistlib.loads((MAC / "Info.plist").read_bytes())
        self.assertEqual([k for k in data if k.endswith("UsageDescription")], [])
        for rest in ("EventKit", "EKEvent", "calendar", "Calendar"):
            self.assertNotIn(rest, swift())
            self.assertNotIn(rest, read("build.sh"))
            self.assertNotIn(rest, read("smoke.sh"))

    def test_icon_is_a_ready_picture(self):
        data = (MAC / "icon.png").read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", data[16:24]), (1024, 1024))
        self.assertIn('cp "$HERE/icon.png" "$ICONWORK/icon.png"', read("build.sh"))
        self.assertFalse((MAC / "icon.swift").exists())
        self.assertEqual(data[25], 6, "ringsum durchsichtig, sonst steht im Dock ein Kasten")
        small = (MAC.parent / "thebrain/web/symbol.png").read_bytes()
        self.assertEqual(struct.unpack(">II", small[16:24]), (180, 180))
        self.assertEqual(small[25], 2, "ohne Durchsicht: Das iPhone füllt sie sonst schwarz")

    # --- Papierkorb ----------------------------------------------------------------------------------------------
    def test_trash_never_asks_the_finder(self):
        """Auf Laufwerken im Netz löscht der Finder sofort und endgültig. Lehnt macOS eine Datei ab, sagt die Hülle das nur;
        der Kern legt dann eine Kopie in den Papierkorb des Macs."""
        for way in ("NSAppleScript", ".recycle(", 'to delete'):
            self.assertNotIn(way, swift())

    def test_trash_never_deletes(self):
        for part in ('cliValue("--trash")', "fm.trashItem(at:", 'env["THEBRAIN_TRASH_HELPER"] = exe'):
            self.assertIn(part, swift())
        self.assertNotIn("removeItem(", swift())
        self.assertIn("--trash", read("smoke.sh"))

    # --- Text aus PDFs und Bildern -------------------------------------------------------------------------------
    def test_pdf_text_without_a_window(self):
        # Eigener Modus vor dem Start der App; der Kern bekommt den Pfad der Hülle
        code = swift()
        self.assertIn("import PDFKit", code)
        self.assertIn("-framework PDFKit", read("build.sh"))
        self.assertLess(code.index('cliValue("--pdf-text")'), code.index("let app = NSApplication.shared"))
        self.assertIn('env["THEBRAIN_PDF_HELPER"]', code)
        self.assertIn("--pdf-text", read("smoke.sh"))

    def test_text_recognition_with_vision(self):
        # Genau, deutsch und englisch, vor dem Start der App
        code = swift()
        self.assertIn("import Vision", code)
        self.assertIn("-framework Vision", read("build.sh"))
        for part in ("VNRecognizeTextRequest", "recognitionLevel = .accurate", '"de-DE", "en-US"', '"--ocr"', '"--ocr-max"',
                     "ocrEmptyChars = 20"):
            self.assertIn(part, code)
        self.assertLess(code.index('cliValue("--image-text")'), code.index("let app = NSApplication.shared"))
        for part in ("--ocr", "--image-text", "leuchtturm"):
            self.assertIn(part, read("smoke.sh"))

    # --- Fenster und Menüs ---------------------------------------------------------------------------------------
    def test_menu_leads_to_every_place(self):
        code = swift()
        for title, place in (("Suchen", "#/suche"), ("Station", "#/"), ("Fragen", "#/fragen"), ("Regeln", "#/regeln"), ("Pflege", "#/pflege"),
                             ("Alle Seiten", "#/alle"), ("Einstellungen …", "#/einstellungen"), ("Neues Brain …", "#/neu"),
                             ("Ordner einbinden …", "#/neu/ordner")):
            self.assertIn(f'place("{title}", "{place}"', code)
        for title in ("In der Seite suchen", "Zufällige Seite", "Neues hineingeben …", "Neu einlesen",
                      "Als Station", "Als Liste", "Namen ein- oder ausblenden"):
            self.assertIn(f'item("{title}"', code)

    def test_menu_shortcuts_are_unique(self):
        menu = swift().split("private func buildMenu()")[1].split("\n    }\n")[0]
        keys = [(key, mods or ".command") for key, mods in re.findall(r', "(.)"(?:, \[([^\]]*)\])?\)', menu)]
        self.assertGreater(len(keys), 25)
        self.assertEqual([k for k in keys if keys.count(k) > 1], [])
        self.assertNotIn("NSMenuItem(", menu)   # alle über standard, item und place, sonst zählt diese Prüfung falsch

    def test_shell_and_interface_agree(self):
        """Jede Nachricht, die eine Seite schickt, versteht die andere."""
        code, app = swift(), (WEB / "app.js").read_text(encoding="utf-8")
        offered = set(re.findall(r"^  (\w+): ", app.split("window.TheBrain = {")[1].split("\n};")[0], re.M))
        called = set(re.findall(r'tell\("(\w+)"', code))
        self.assertGreater(len(called), 8)
        self.assertEqual(called - offered, set())
        self.assertEqual(offered - called, set())
        sent = set(re.findall(r"tellShell\('(\w+)'", "".join(p.read_text(encoding="utf-8") for p in WEB.glob("*.js"))))
        sent |= set(re.findall(r'cmd: "(\w+)"', code))   # meldet das Skript, das die Hülle vor die Seite setzt
        understood = set(re.findall(r'case "(\w+)": ?', code.split("didReceive message: WKScriptMessage")[1].split("\n    }\n")[0]))
        self.assertEqual(sent, understood)

    def test_folders_go_to_the_shell_and_files_to_the_interface(self):
        drop = swift().split("final class DropWebView")[1].split("final class AppDelegate")[0]
        self.assertIn("isDirectoryKey", drop)
        self.assertIn("if !hasFolder(sender) { return super.performDragOperation(sender) }", drop)
        self.assertIn("func application(_ application: NSApplication, open urls: [URL])", swift())   # Dock-Symbol
        # Auswahl über den Knopf: beliebige Dateien, auch mehrere
        chooser = swift().split("runOpenPanelWith parameters")[1].split("\n    }\n")[0]
        self.assertIn("allowsMultipleSelection = parameters.allowsMultipleSelection", chooser)
        self.assertNotIn("allowedContentTypes", chooser)

    def test_small_window_for_new_things(self):
        self.assertIn('panel.title = "Neues hineingeben"', swift())
        self.assertIn("&h=eingang", swift())
        self.assertIn('"eingang": "/#/eingang?klein"', (MAC.parent / "thebrain" / "server.py").read_text(encoding="utf-8"))
        self.assertIn('case "closeCapture"', swift())

    def test_title_bar_takes_the_color_of_the_interface(self):
        css = (WEB / "app.css").read_text(encoding="utf-8")
        light, dark = (int(c, 16) for c in re.findall(r"--stage: #([0-9a-f]{6})", css)[:2])
        self.assertIn(f"stage(0x{light:06x})", swift())
        self.assertIn(f"stage(0x{dark:06x})", swift())
        self.assertIn("titlebarAppearsTransparent = true", swift())

    def test_tab_key_reaches_links_in_both_windows(self):
        self.assertEqual(swift().count("WKWebViewConfiguration()"), 2)
        self.assertEqual(swift().count("config.preferences.tabFocusesLinks = true"), 2)

    def test_closing_leaves_full_screen_first(self):
        self.assertIn("toggleFullScreen(nil)", swift_function("windowShouldClose"))
        self.assertIn("window.orderOut(nil)", swift_function("windowDidExitFullScreen"))

    def test_mouse_back_and_forward_buttons(self):
        # Seitentasten der Maus (Taste 4 und 5, in AppKit buttonNumber 3 und 4) wie ⌘[ und ⌘]
        self.assertIn("addLocalMonitorForEvents(matching: [.otherMouseDown, .otherMouseUp])", swift())
        monitor = swift().split("addLocalMonitorForEvents")[1].split("\n    }\n")[0]
        for part in ("case 3:", "case 4:", "goBack()", "goForward()"):
            self.assertIn(part, monitor)

    # --- Start und Ende ------------------------------------------------------------------------------------------
    def test_shell_and_core_agree(self):
        code, server = swift(), (MAC.parent / "thebrain" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"THEBRAIN_READY port="', code)
        self.assertIn("THEBRAIN_READY port=", server)
        self.assertIn('"THEBRAIN_TOKEN"', code)
        self.assertIn('"-I", "-B", "-m", "thebrain", "serve", "--port", "0"', code)
        self.assertIn("readabilityHandler = nil", code.split("private func coreEnded")[0].split("readabilityHandler = {")[1])
        self.assertIn('hasSuffix("\\n")', code)
        self.assertIn("-I -B -m thebrain serve", read("smoke.sh"))
        self.assertIn("compileall", read("build.sh"))
        self.assertNotRegex(code, re.compile(r"/Users/"))

    def test_start_error_shown_natively(self):
        # Kein leeres Fenster: Start- und Fehleranzeige nativ, Startbericht zum Kopieren, Zeitlimit für die Oberfläche,
        # Hinweis auf die Quarantäne
        code = swift()
        for part in ("final class StartOverlay: NSView", "private func showStartError(", "private func startReport(",
                     '"Protokoll kopieren"', '"Protokollordner öffnen"', '"Neu starten"', "com.apple.quarantine",
                     "/AppTranslocation/", "private func startUiWatch()", "didFailProvisionalNavigation",
                     '"startbericht.txt"', '"core-stderr.log", "core.log"', "container.addSubview(overlay)"):
            self.assertIn(part, code)
        self.assertNotIn("loadHTMLString", code)

    def test_interface_reports_ready_even_when_hidden(self):
        # requestAnimationFrame ruht in einem verdeckten Fenster, zum Beispiel beim Start mit der Anmeldung. Die Hülle
        # hielte die Oberfläche dann für kaputt.
        app = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertEqual(app.count("tellShell('uiReady')"), 2)   # nach dem Start und nach einem Fehler beim Start
        self.assertNotRegex(app, r"requestAnimationFrame\([^\n]*uiReady")

    def test_title_bar_follows_the_chosen_look(self):
        # Beim Start und nach jeder Änderung, nicht nur beim Umschalten. Das kleine Fenster kennt nur den Stand von
        # seinem Start und hält sich deshalb heraus.
        app = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn("if (!small) tellShell('setAppearance', { theme: wanted });", app.split("function applyLook()")[1].split("\n}\n")[0])
        self.assertEqual(app.count("setAppearance"), 1)

    def test_smoke_test_opens_the_interface(self):
        smoke = read("smoke.sh")
        self.assertIn("werkzeuge/beispiel.py", smoke)
        self.assertIn("Oberfläche bereit", smoke)
        self.assertIn("Oberfläche bereit", swift())
        self.assertIn("Fehler der Oberfläche", smoke)
        self.assertIn("Fehler der Oberfläche", swift())

    def test_clean_exit_on_signals_and_core_follows_app(self):
        # Beenden von außen (kill, Abmelden) läuft wie ⌘Q: Kern stoppen, Rückgabewert 0, launchd startet nicht neu
        self.assertIn("DispatchSource.makeSignalSource(signal: sig, queue: .main)", swift())
        for part in ("SIGTERM", "SIGINT", "SIGHUP", "NSApp.terminate(nil)"):
            self.assertIn(part, swift_function("watchSignals"))
        # Der Kern beendet sich selbst, wenn die App hart beendet wurde
        self.assertIn('env["THEBRAIN_PARENT_PID"] = String(getpid())', swift())
        self.assertIn("THEBRAIN_PARENT_PID", (MAC.parent / "thebrain" / "server.py").read_text(encoding="utf-8"))
        self.assertIn("THEBRAIN_PARENT_PID=999999", read("smoke.sh"))

    def test_asks_before_quit_while_claude_works(self):
        code = swift()
        quit_fn = swift_function("applicationShouldTerminate")
        self.assertIn("if forceQuit { return .terminateNow }", quit_fn)   # Abmelden, Signal: ohne Nachfrage
        self.assertIn('ask("/api/pulse")', quit_fn)
        self.assertIn('\\(aiName(runs.first?["ki"])) arbeitet noch. Trotzdem beenden?', quit_fn)
        self.assertIn(".terminateCancel", quit_fn)
        # Anfrage an den eigenen Kern mit eigenem Cookie, ohne fremde
        for part in ('"http://127.0.0.1:\\(port)', "tb_\\(port)=\\(token)", "httpShouldHandleCookies = false"):
            self.assertIn(part, swift_function("ask"))
        for part in ('case "runDone"', "dockTile.badgeLabel", "requestUserAttention(.informationalRequest)",
                     "UNUserNotificationCenter"):
            self.assertIn(part, code)
        self.assertIn("-framework UserNotifications", read("build.sh"))

    def test_core_gets_time_to_end_a_run(self):
        # Der Kern beendet Claude Code (3 s), prüft danach die Dateien nach (10 s) und trägt den Lauf als abgebrochen ein
        runs = (MAC.parent / "thebrain" / "runs.py").read_text(encoding="utf-8")
        self.assertIn("def stop_all(timeout: float = 10)", runs)
        self.assertIn('cancel(run.id, "cut", grace=3)', runs)
        limit = re.search(r"let stopTimeout: TimeInterval = (\d+)", swift())
        self.assertGreaterEqual(int(limit[1]), 14)
        self.assertIn("addingTimeInterval(stopTimeout)", swift_function("stopCore"))

    # --- Bau -----------------------------------------------------------------------------------------------------
    def test_install_registers_app(self):
        # Nach dem Kopieren bei macOS anmelden (open -a, Spotlight, Launchpad)
        inst = read("build.sh").split('if [ "$INSTALL" = 1 ]; then', 1)[1]
        self.assertIn('"$LSREG" -f "$TARGET/Sternbasis.app"', inst)
        self.assertLess(inst.index("ditto"), inst.index('"$LSREG" -f'))

    def test_python_env_complete(self):
        env = dict(line.split("=", 1) for line in read("python.env").splitlines() if line and not line.startswith("#"))
        self.assertEqual(set(env), {"PY_VERSION", "PBS_TAG", "PBS_FILE", "PBS_SHA256"})
        self.assertTrue(env["PY_VERSION"].startswith("3.13."))
        self.assertEqual(env["PBS_FILE"],
                         f"cpython-{env['PY_VERSION']}+{env['PBS_TAG']}-aarch64-apple-darwin-install_only_stripped.tar.gz")
        self.assertRegex(env["PBS_SHA256"], r"^[0-9a-f]{64}$")

    def test_version(self):
        self.assertRegex(thebrain.__version__, r"^\d+\.\d+\.\d+$")


class LicenseTests(unittest.TestCase):
    ROOT = Path(__file__).resolve().parent.parent

    def test_mit_license_without_personal_data(self):
        text = (self.ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("MIT License"))
        self.assertIn("Copyright (c) 2026 Blutbart", text)
        self.assertNotIn("@", text)
        self.assertIn("MIT-Lizenz", (self.ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("MIT-Lizenz", (self.ROOT / "thebrain" / "web" / "hilfe.html").read_text(encoding="utf-8"))

    def test_app_bundle_keeps_license_texts(self):
        build = (self.ROOT / "mac" / "build.sh").read_text(encoding="utf-8")
        smoke = (self.ROOT / "mac" / "smoke.sh").read_text(encoding="utf-8")
        self.assertIn('cp "$REPO/LICENSE" "$REPO/DRITTANBIETER.md" "$RES/"', build)
        self.assertIn('rm -f "$LIB"/lib-dynload/_dbm.*.so', build)  # mit GNU gdbm gebaut, nicht gebraucht
        self.assertNotIn("LICENSE.txt", build)  # Lizenztext von Python bleibt im Paket
        self.assertIn('"$PYLIB/LICENSE.txt"', smoke)
        self.assertTrue((self.ROOT / "DRITTANBIETER.md").is_file())

    def test_funding_github_sponsors(self):
        funding = (self.ROOT / ".github" / "FUNDING.yml").read_text(encoding="utf-8")
        active = [l.split("#")[0].strip() for l in funding.splitlines()
                  if l.strip() and not l.lstrip().startswith("#")]
        self.assertEqual(active, ["github: Blutbart"])
        url = "https://github.com/sponsors/Blutbart"
        for rel in ("README.md", "README.en.md"):  # Hilfe bleibt ohne externe Adressen
            text = (self.ROOT / rel).read_text(encoding="utf-8")
            self.assertIn(url, text, rel)
            self.assertNotIn("Spendenlink folgt", text, rel)
            self.assertNotIn("will be added here once", text, rel)

    def test_readme_images_exist(self):
        readme = (self.ROOT / "README.md").read_text(encoding="utf-8")
        imgs = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", readme)
        self.assertGreaterEqual(len(imgs), 5)
        for rel in imgs:
            self.assertTrue((self.ROOT / rel).is_file(), rel)


class CommunityFilesTests(unittest.TestCase):
    ROOT = Path(__file__).resolve().parent.parent

    def _read(self, rel):
        return (self.ROOT / rel).read_text(encoding="utf-8")

    def test_the_former_name_is_only_left_where_it_is_needed(self):
        """Die App hieß „The Brain 2.0“. So heißen noch der Datenordner und die Marken in Ordnern der Nutzer, dazu kommt der Hinweis zum Umstieg."""
        allowed = {"thebrain/config.py", "thebrain/vorlagen.py", "thebrain/catalog.py", "mac/build.sh", "thebrain/web/hilfe.html",
                   "README.md", "README.en.md", ".github/release-text.md"}
        files = [p for where in ("thebrain", "mac", ".github") for p in (self.ROOT / where).rglob("*")] + list(self.ROOT.glob("*.md"))
        found = {p.relative_to(self.ROOT).as_posix() for p in files if p.is_file() and p.suffix in {".py", ".js", ".html", ".css", ".md", ".sh", ".swift", ".plist", ".yml"}
                 and "The Brain" in p.read_text(encoding="utf-8")}
        self.assertEqual(found - allowed, set())
        self.assertIn("<h1>Sternbasis</h1>", self._read("thebrain/web/hilfe.html"))

    def test_readmes_link_each_other(self):
        self.assertIn("(README.en.md)", self._read("README.md"))
        self.assertIn("(README.md)", self._read("README.en.md"))
        self.assertIn("MIT License", self._read("README.en.md"))
        for rel in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", self._read("README.en.md")):
            self.assertTrue((self.ROOT / rel).is_file(), rel)

    def test_issue_templates_and_contributing(self):
        tpl = self.ROOT / ".github" / "ISSUE_TEMPLATE"
        bug = self._read(".github/ISSUE_TEMPLATE/fehler.yml")
        for field in ("id: app_version", "id: macos", "id: steps", "id: message"):
            self.assertIn(field, bug)
        self.assertIn("Zugangsdaten", bug)
        self.assertTrue((tpl / "wunsch.yml").is_file())
        self.assertIn("blank_issues_enabled: false", self._read(".github/ISSUE_TEMPLATE/config.yml"))
        contributing = self._read("CONTRIBUTING.md")
        self.assertIn("Externe Dienste nur lesen", contributing)
        self.assertIn("(CONTRIBUTING.md)", self._read("README.md"))

    def test_release_text_used_by_workflow(self):
        text = self._read(".github/release-text.md")
        self.assertIn("Trotzdem öffnen", text)
        self.assertIn("Open Anyway", text)
        self.assertIn("--notes-file .github/release-text.md --generate-notes",
                      self._read(".github/workflows/release.yml"))

    def test_no_personal_data_in_community_files(self):
        for rel in ("README.en.md", "CONTRIBUTING.md", ".github/release-text.md",
                    ".github/ISSUE_TEMPLATE/fehler.yml", ".github/ISSUE_TEMPLATE/wunsch.yml",
                    ".github/ISSUE_TEMPLATE/config.yml"):
            self.assertNotIn("@", self._read(rel), rel)


if __name__ == "__main__":
    unittest.main()
