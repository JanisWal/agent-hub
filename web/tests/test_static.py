import re
import unittest
from pathlib import Path

from app import layout


class StaticUrlTest(unittest.TestCase):
    def test_url_carries_content_hash(self):
        self.assertRegex(layout.static_url("core.js"), r"^/static/core\.js\?v=[0-9a-f]{10}$")

    def test_different_files_get_different_hashes(self):
        self.assertNotEqual(layout.static_url("core.js"), layout.static_url("app.css"))

    def test_page_links_only_versioned_static_files(self):
        html = layout.page("T", "", "de", scripts=("dashboard.js",), styles=("dashboard.css",))
        links = re.findall(r'(?:href|src)="(/static/[^"]+)"', html)
        # app.css, dashboard.css, theme.js, core.js, dashboard.js and the three icons (svg, png, iPhone)
        self.assertEqual(len(links), 8)
        for link in links:
            self.assertRegex(link, r"\?v=[0-9a-f]{10}$")

    def test_no_page_has_inline_script(self):
        """The content security policy allows scripts from /static only: an inline script would not run."""
        from app.main import CONTENT_POLICY
        self.assertIn("script-src 'self'", CONTENT_POLICY)
        self.assertNotIn("unsafe-inline'; script", CONTENT_POLICY)
        html = layout.page("T", "<p>x</p>", "de", scripts=("dashboard.js",))
        for tag in re.findall(r"<script\b[^>]*>", html):
            self.assertIn(' src="/static/', tag)
        self.assertIsNone(re.search(r"\son[a-z]+\s*=", html))                 # no inline event handlers either
        self.assertLess(html.index("theme.js"), html.index("app.css"))        # the theme is set before the first paint

    def test_every_page_has_the_logo(self):
        html = layout.page("T", "", "de")
        self.assertIn('<link rel="icon" href="/static/icon.svg?v=', html)
        self.assertIn('<link rel="apple-touch-icon" href="/static/icon-180.png?v=', html)
        self.assertIn('name="theme-color" content="#EFDCC6"', html)

    def test_favicon_route(self):
        from app.main import favicon
        response = favicon()                       # no test client needed: the route returns the file response
        self.assertEqual(response.media_type, "image/png")
        with open(response.path, "rb") as icon:
            self.assertTrue(icon.read(4) == b"\x89PNG")



class HubAnswersTest(unittest.TestCase):
    def test_only_the_shared_block_reads_answers_of_the_hub(self):
        """JSON is read by AgentHub.send / must in core.js, so every script treats a missing or refused answer the same.
        The upload engine reads its own (it resumes uploads and has its own test page)."""
        static = Path(layout.__file__).parent / "static"
        readers = sorted(f.name for f in static.glob("*.js")
                         if not f.name.startswith("xterm") and ".json()" in f.read_text())
        self.assertEqual(readers, ["core.js", "upload.js"])




class TextStyleTest(unittest.TestCase):
    def test_no_semicolon_in_any_ui_text(self):
        """Texts are short sentences without semicolons (CLAUDE.md, NORMEN.md N-17). The one exception is a value that
        has one itself: the DMARC record the user is told to enter."""
        source = (Path(__file__).resolve().parent.parent / "app" / "i18n.py").read_text()
        for number, line in enumerate(source.splitlines(), 1):
            if line.lstrip().startswith('"') and not line.lstrip().startswith('"""') and ";" in line and "v=DMARC1; p=none" not in line:
                self.fail(f"i18n.py line {number} has a semicolon: {line.strip()[:80]}")


class TerminalLookTest(unittest.TestCase):
    def test_every_system_has_a_whole_palette_and_the_font_files_exist(self):
        """The terminal of a device looks like the system it belongs to (devshell.js): background, text, cursor, selection
        and the 16 ANSI colours as variables, a skin may replace them; the font is a file of ours (OFL), no outside server."""
        import re
        static = Path(__file__).resolve().parent.parent / "app" / "static"
        css = (static / "project.css").read_text()
        for family in ("windows", "macos", "linux"):
            for name in ["bg", "fg", "cursor", "select"] + [str(i) for i in range(16)]:
                self.assertRegex(css, rf"--term-{family}-{name}: #[0-9a-f]{{6}};", f"{family} {name}")
        for name in ("jetbrains-mono-400.woff2", "jetbrains-mono-700.woff2", "jetbrains-mono-OFL.txt", "xterm-unicode11.js"):
            self.assertTrue((static / name).is_file(), name)
        self.assertEqual(len(re.findall(r"url\(\"/static/jetbrains-mono-", css)), 2)
        script = (static / "devshell.js").read_text()
        self.assertIn('"--term-" + kind + "-" + name', script)       # one place reads the palettes
        self.assertIn("ResizeObserver", script)                       # the terminal follows its box and tells the device


class ValidateTest(unittest.TestCase):
    def test_a_part_of_a_form_that_is_off_is_never_checked(self):
        """The Tailscale dialog switches the Headscale fields off (disabled, hidden): a required field there must not stop
        the save without any message (core.js validate)."""
        core = (Path(__file__).resolve().parent.parent / "app" / "static" / "core.js").read_text()
        self.assertIn('querySelectorAll("input[required]:not(:disabled)")', core)


class ReloadViewTest(unittest.TestCase):
    def test_a_reload_on_another_view_never_paints_the_board_first(self):
        """theme.js (before the first paint) notes the view of the address, project.css keeps the board back until
        stations.js has shown that view and removes the note."""
        app = Path(__file__).resolve().parent.parent / "app" / "static"
        self.assertIn("documentElement.dataset.view = view", (app / "theme.js").read_text())
        self.assertIn("html[data-view] .boardwrap:not([hidden]) { visibility: hidden; }", (app / "project.css").read_text())
        self.assertIn("delete document.documentElement.dataset.view", (app / "stations.js").read_text())


class PasteTest(unittest.TestCase):
    def test_a_long_input_goes_in_pieces_that_fit_the_frames_of_the_relay(self):
        """devshell.js cuts a paste: even with every character escaped by JSON (six bytes), a piece sealed and in base64
        stays below what the relay takes, and its UTF-8 below what the broker writes at once."""
        app = Path(__file__).resolve().parent.parent / "app"
        piece = int(re.search(r"var PIECE = (\d+);", (app / "static" / "devshell.js").read_text()).group(1))
        limit = int(re.search(r"MAX_FRAME = (\d+)", (app / "routes" / "devices.py").read_text()).group(1))
        self.assertLess((piece * 6 + 64 + 28) * 4 // 3 + 4, limit)
        self.assertLess(piece * 3, 65536)


class TypingTest(unittest.TestCase):
    def test_typing_is_never_paused_for_and_swap_keeps_typed_fields(self):
        """Typing is the browser's business (CLAUDE.md): a part follows the server while someone types in it, because
        `swap` carries over every field the user is in or has changed. One block does it; no look is paused for typing."""
        core = (Path(__file__).resolve().parent.parent / "app" / "static" / "core.js").read_text()
        self.assertNotIn("lastTyped", core)
        self.assertNotIn("TYPING_PAUSE", core)
        self.assertEqual(core.count("replaceKeeping("), 2)        # its definition and the one place that swaps a part


if __name__ == "__main__":
    unittest.main()
