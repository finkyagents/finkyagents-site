import base64
import hashlib
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build  # noqa: E402
import build_docs  # noqa: E402
import check_docs  # noqa: E402
import check_site  # noqa: E402

PROJECT = {"slug": "finkydeck", "name": "Sample", "repository": "example/sample"}
INJECTED = '<script>document.title="injected"</script>'
# What a project could put into its docs folder, and the problems its page or file is refused for.
HOSTILE = {
    "script.md": (f"# Page\n\n{INJECTED}\n", ["<script> is not the renderer's"]),
    "script-file.md": ('# Page\n\n<script src="../x.js"></script>\n', ["<script> is not the renderer's"]),
    "handler.md": ('# Page\n\n<a href="#" onclick="alert(1)">x</a>\n', ["onclick is not allowed"]),
    "address.md": ("# Page\n\n[x](javascript:alert(1))\n", ["href holds a 'javascript:' address"]),
    "frame.md": ('# Page\n\n<iframe src="../raw.html"></iframe>\n', ["<iframe> is not the renderer's"]),
    "twice.md": ('# Page\n\n<img alt="" src="a.png" src="b.png">\n', ["<img> names an attribute twice"]),
    "title.md": (f"# Page `</title>{INJECTED}`\n", ["<script> is not the renderer's"]),
    "raw.html": (f"<html>{INJECTED}</html>", ["the trusted build has no such page"]),
    "images/x.svg": (f"<svg>{INJECTED}</svg>", ["neither the renderer's file nor a raster image"]),
    "images/x.png": (INJECTED, ["neither the renderer's file nor a raster image"]),
    "x.js": ("document.title = 1", ["neither the renderer's file nor a raster image"]),
}
FRAME = '<!doctype html>\n<html><head><meta charset="utf-8"><title>{}</title></head><body>{}<script>go(1<2)</script></body></html>'


def write(folder: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    return folder


class FolderTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)


class RenderedDocsTest(FolderTest):
    """Docs that went through the renderer, inside a site."""

    def render(self, files: dict[str, str]) -> Path:
        docs = write(self.work / "docs", {"index.md": "# Start\n", **files})
        return build_docs.build_docs(PROJECT, "v1.2.3", docs, self.work / "site", "/", "https://example.org", staging=self.work / "staging")

    def test_docs_that_add_something_that_runs_are_refused_by_file(self) -> None:
        with self.assertRaises(build.BuildError) as refused:
            self.render({name: text for name, (text, _) in HOSTILE.items()})
        found: dict[str, list[str]] = {}
        for name, problem in re.findall(r"^  (\S+): (?:line \d+: )?(.*)$", str(refused.exception), re.MULTILINE):
            found.setdefault(name, []).append(problem)
        pages = {name: name.replace(".md", "/index.html") for name in HOSTILE}
        self.assertEqual(found, {pages[name]: problems for name, (_, problems) in HOSTILE.items()})
        self.assertIn("Sample", str(refused.exception))
        self.assertFalse((self.work / "site").exists())

    def test_what_a_guide_may_hold_passes(self) -> None:
        page = """# A < B & "quotes" of `<name>`

<!-- a comment with <b>markup</b> -->

| Left | Right |
|:-----|------:|
| <kbd>a</kbd> | [link](https://example.org "one < two") <me@example.org> |

=== "Tab"

    Text

??? note "Folded"

    Text

``` py linenums="1" title="a.py"
if a < 2: pass
```
"""
        rendered = (self.render({"page.md": page}) / "page/index.html").read_text(encoding="utf-8")
        for piece in ('<td align="right">', 'type="radio"', "<details", 'class="linenos"', "<!-- a comment"):
            self.assertIn(piece, rendered)

    def test_each_page_s_policy_names_the_scripts_of_its_trusted_page(self) -> None:
        docs = self.render({"one/two.md": "# Two\n"})
        policies = set()
        for name in ("index.html", "one/two/index.html", "404.html"):
            page, trusted = ((folder / name).read_text(encoding="utf-8") for folder in (docs, self.work / "staging/finkydeck/trusted"))
            inline = [text.encode() for text in re.findall(r"<script>(.*?)</script>", trusted, re.DOTALL)]
            hashes = " ".join(f"'sha256-{base64.b64encode(hashlib.sha256(text).digest()).decode()}'" for text in inline)
            policy = (f"default-src 'self'; script-src 'self' {hashes}; style-src 'self' '{check_docs.STYLE}'; "
                      "img-src 'self' data:; base-uri 'self'; form-action 'none'; object-src 'none'")
            self.assertEqual(len(inline), 3)
            self.assertRegex(page, rf'<head>\s*<meta http-equiv="Content-Security-Policy" content="{re.escape(policy)}">')
            self.assertEqual(page.count("Content-Security-Policy"), 1)
            # A browser looks for the encoding in the first 1024 bytes.
            self.assertLess(page.index('<meta charset="utf-8">'), 1000)
            policies.add(policy)
        self.assertEqual(len(policies), 3)

    def test_the_one_style_is_the_rule_the_renderer_s_script_inserts(self) -> None:
        bundle = next(self.render({}).glob("assets/javascripts/bundle.*.js")).read_text(encoding="utf-8")
        styles = [re.sub(r"\\(.)", r"\1", text) for text in re.findall(r"'((?:[^'\\]|\\.)*)'", bundle)]
        self.assertIn(check_docs.STYLE, [check_docs.digest(text) for text in styles])

    def test_a_refused_rebuild_keeps_the_docs_and_their_trusted_build(self) -> None:
        def saved() -> dict[str, bytes]:
            folders = (self.work / "site", self.work / "staging")
            return {str(path): path.read_bytes() for folder in folders for path in folder.rglob("*") if path.is_file()}

        self.render({})
        before = saved()
        with self.assertRaises(build.BuildError):
            self.render({"added.md": f"# Added\n\n{INJECTED}\n"})
        self.assertEqual(saved(), before)

    def test_docs_without_a_trusted_build_of_their_own_are_refused(self) -> None:
        site = self.work / "site"
        build.build(ROOT / "src", ROOT / "projects.toml", site, "/", "https://example.org")
        self.render({})
        write(site / "docs" / "other", {"index.html": (site / "index.html").read_text(encoding="utf-8")})
        self.assertEqual(check_site.check(site, "/", self.work / "staging"), ["docs/other: no trusted build"])

    def test_a_file_outside_every_project_s_docs_is_refused(self) -> None:
        site = self.work / "site"
        build.build(ROOT / "src", ROOT / "projects.toml", site, "/", "https://example.org")
        self.render({})
        write(site / "docs", {"page.html": (site / "index.html").read_text(encoding="utf-8"), "x.js": "go()"})
        found = [f"docs/{name}: not in the docs of a project" for name in ("page.html", "x.js")]
        self.assertEqual(check_site.check(site, "/", self.work / "staging"), found)

    def test_a_symbolic_link_inside_the_docs_of_a_project_is_refused(self) -> None:
        site = self.work / "site"
        build.build(ROOT / "src", ROOT / "projects.toml", site, "/", "https://example.org")
        docs = self.render({"one/two.md": "# Two\n"})
        outside = write(self.work / "outside", {"x.js": "go()"})
        (docs / "one" / "linked").symlink_to(outside, target_is_directory=True)
        self.assertEqual(check_site.check(site, "/", self.work / "staging"), ["docs/finkydeck/one/linked: a symbolic link"])

    def test_linked_docs_of_a_project_or_of_all_of_them_are_refused(self) -> None:
        site = self.work / "site"
        build.build(ROOT / "src", ROOT / "projects.toml", site, "/", "https://example.org")
        docs = self.render({})
        for folder in (docs, site / "docs"):
            moved = folder.rename(self.work / "moved")
            folder.symlink_to(moved, target_is_directory=True)
            name = folder.relative_to(site).as_posix()
            self.assertEqual(check_site.check(site, "/", self.work / "staging"), [f"{name}: a symbolic link"])
            folder.unlink()
            moved.rename(folder)

    def test_the_site_check_reads_no_folder_as_a_page(self) -> None:
        site = self.work / "site"
        build.build(ROOT / "src", ROOT / "projects.toml", site, "/", "https://example.org")
        self.render({"reference.html/first.md": "# First\n"})
        self.assertEqual(check_site.check(site, "/", self.work / "staging"), [])

    def test_the_site_check_takes_the_scripts_of_checked_docs_only(self) -> None:
        site = self.work / "site"
        build.build(ROOT / "src", ROOT / "projects.toml", site, "/", "https://example.org")
        docs = self.render({})
        self.assertEqual(check_site.check(site, "/", self.work / "staging"), [])
        page, hub = docs / "index.html", site / "index.html"
        for path, old, new, problem in (
            (hub, "</body>", f"{INJECTED}</body>", r"^index.html: line \d+: inline script$"),
            (page, "</article>", f"{INJECTED}</article>", r"^docs/finkydeck/index.html: line \d+: <script> is not the renderer's$"),
            (page, "</article>", '<p style="top: 0">x</p></article>', r"^docs/finkydeck/index.html: line \d+: inline style$"),
            (page, "script-src 'self'", "script-src 'self' 'unsafe-inline'", r"^docs/finkydeck/index.html: line \d+: <meta> is not the renderer's$"),
        ):
            text = path.read_text(encoding="utf-8")
            path.write_text(text.replace(old, new), encoding="utf-8")
            self.assertRegex("\n".join(check_site.check(site, "/", self.work / "staging")), f"(?m){problem}")
            path.write_text(text, encoding="utf-8")
        text = page.read_text(encoding="utf-8")
        for old, new in (("<head>", "<head><p>x</p>"), ("<!doctype html>", "<!doctype html>x")):
            page.write_text(text.replace(old, new), encoding="utf-8")
            self.assertIn("docs/finkydeck/index.html: the content policy does not open the page", check_site.check(site, "/", self.work / "staging"))
        page.write_text(text, encoding="utf-8")
        page.unlink()
        self.assertIn("docs/finkydeck/index.html: missing", check_site.check(site, "/", self.work / "staging"))


class PageTest(unittest.TestCase):
    """Pages as text, for what a browser reads in another way than a careless reader."""

    def problems(self, body: str, title: str = "Page") -> list[str]:
        return check_docs.page_problems(FRAME.format(title, body), FRAME.format("Page", ""))

    def test_text_and_plain_elements_pass(self) -> None:
        for body in ("", "<p class='a' hidden>x &lt; y</p>\n<br/><img alt='' src=\"a.png\" />", '<a href="mailto:a@example.org">x</a>',
                     '<a href="../a/#b" title="Note: javascript: is a scheme">x</a>', '<img alt="" srcset="a.png 1x, b.png 2x">',
                     '<p class = "note" id\t=\n\'a\'>x</p>'):
            self.assertEqual(self.problems(body), [])
        self.assertEqual(self.problems("", "A < B of <name> <!--"), [])

    def test_an_address_of_another_scheme_is_refused(self) -> None:
        for address in ("javascript:x", " JavaScript:x", "java&#10;script:x", "javascript&colon;x", "&#1;javascript:x", "data:text/html,x", "vbscript:x"):
            for name in ("href", "xlink:href"):
                self.assertRegex(self.problems(f'<a {name}="{address}">x</a>')[0], f"^line 2: {name} holds a '.*:' address$")
        # White space around "=" hides neither the name nor the value.
        self.assertEqual(self.problems('<a href = "javascript:x">x</a>'), ["line 2: href holds a 'javascript:' address"])
        self.assertEqual(self.problems('<p onclick\n=\n"x">'), ["line 2: onclick is not allowed"])

    def test_elements_and_attributes_of_the_page_s_frame_are_refused(self) -> None:
        for tag in ("object", "embed", "base", "meta", "link", "style", "form", "svg", "template", "noscript", "textarea", "plaintext"):
            self.assertIn(f"line 2: <{tag}> is not the renderer's", self.problems(f"<{tag.upper()}>"))
        for name in ("onload", "ONCLICK", "style"):
            self.assertEqual(self.problems(f'<p {name}="x">'), [f"line 2: {name.lower()} is not allowed"])

    def test_the_renderer_s_own_elements_come_once_and_in_order(self) -> None:
        for body in ("<script>go(1<2)</script>", "</body>", "</form>", '<meta charset="utf-8">'):
            self.assertIn("the renderer's own elements", self.problems(body)[0])
        self.assertIn("<script> is not the renderer's", self.problems("<script>go(1<3)</script>")[0])

    def test_markup_that_can_be_read_in_two_ways_is_refused(self) -> None:
        for body in ("<p/onclick=x>", "<p title=a>", "<p title = a>", "<p title= >", '<p title="</noscript>">', "<p", "a < b", "<!--> <p> -->", "<!-- a --!> <p> -->",
                     "<!-- </noscript> -->", "<![CDATA[ x ]]>", "<?x ?>", "<p\u00a0onclick='x'>", "<p a='1'b='2'>", "<!-- never closed"):
            self.assertIn("cannot be read for certain", self.problems(body)[0], body)


    def test_every_image_of_a_srcset_is_held_to_the_schemes(self) -> None:
        for srcset in ("a.png 1x, javascript:x 2x", "a.png, data:text/html,x 2x", "a.png 1x,&#10;java&#1;script:x 2x"):
            found = self.problems(f'<img alt="" srcset="{srcset}">')
            self.assertEqual(len(found), 1, srcset)
            self.assertRegex(found[0], "^line 2: srcset holds a '.*:' address$")

    def test_a_srcset_is_parted_as_a_browser_parts_it(self) -> None:
        # Only HTML's own white space ends an address, and a comma in parentheses ends no image.
        for srcset in ("a.png 1x, \x01\x0bjavascript:x 2x", "a.png 1x, \x01\x1fjavascript:x 2x", "a.png (x,y),javascript:x 2x"):
            found = self.problems(f'<img alt="" srcset="{srcset}">')
            self.assertEqual(found, ["line 2: srcset holds a 'javascript:' address"], repr(srcset))


class FileTest(FolderTest):
    def test_an_avif_file_names_an_avif_brand(self) -> None:
        def box(major: bytes, *compatible: bytes) -> bytes:
            brands = b"".join(compatible)
            return (16 + len(brands)).to_bytes(4, "big") + b"ftyp" + major + bytes(4) + brands

        trusted, built = write(self.work / "trusted", {}), self.work / "built"
        trusted.mkdir(exist_ok=True)
        built.mkdir()
        files = {
            "still.avif": box(b"avif", b"mif1"),
            "moving.avif": box(b"avis"),
            "listed.avif": box(b"mif1", b"miaf", b"avif"),
            "video.avif": box(b"isom", b"mp41"),
            "after.avif": box(b"isom") + b"avif",
            "cut.avif": box(b"isom", b"avif")[:18],
            "huge.avif": (1 << 24).to_bytes(4, "big") + box(b"avif")[4:],
            "partial.avif": box(b"avif", b"x"),
        }
        for name, content in files.items():
            (built / name).write_bytes(content)
        self.assertEqual([problem.split(": ")[0] for problem in check_docs.check(built, trusted)], ["after.avif", "cut.avif", "huge.avif", "partial.avif", "video.avif"])

    def test_files_are_the_renderer_s_or_raster_images(self) -> None:
        same = {"a.js": "1", "b.js": "1"}
        trusted = write(self.work / "trusted", {**same, "gone.css": ""})
        built = write(self.work / "built", {**same, "a.js": "2", "guide/search.json": "", "a.PNG": "", "a.gif": "GIF89a"})
        self.assertEqual([problem.split(": ")[0] for problem in check_docs.check(built, trusted)], ["a.PNG", "a.js", "gone.css", "guide/search.json"])

    def test_the_search_index_has_the_renderer_s_shape(self) -> None:
        config = {"lang": ["en"], "separator": " "}
        item = {"location": "a/#b", "level": 2, "title": "B", "text": "<p>x</p>", "path": ["A"], "tags": ["one"]}
        trusted = write(self.work / "trusted", {"search.json": json.dumps({"config": config, "items": []})})

        def problems(content: str) -> list[str]:
            return check_docs.check(write(self.work / "built", {"search.json": content}), trusted)

        for items in ([], [item, {**item, "path": [], "tags": []}]):
            self.assertEqual(problems(json.dumps({"config": config, "items": items})), [])
        malformed = [
            {"items": 1},
            {"config": config, "items": 1},
            {"config": config},
            {"config": config, "items": [], "more": 1},
            {"config": {**config, "separator": "x"}, "items": []},
            [config],
        ]
        bad_items = [
            "x",
            {key: value for key, value in item.items() if key != "text"},
            {**item, "more": ""},
            {**item, "title": None},
            {**item, "level": "2"},
            {**item, "level": True},
            {**item, "path": "A"},
            {**item, "tags": [1]},
        ]
        malformed += [{"config": config, "items": [item, bad]} for bad in bad_items]
        for content in [*map(json.dumps, malformed), "", "{", "\ufeff" + json.dumps({"config": config, "items": []})]:
            self.assertEqual(problems(content), ["search.json: not a search index of the renderer"], content)
        # A browser reads none of these, even where a later key of the same name takes the value's place.
        good = json.dumps({"config": config, "items": [item]})
        for constant in ("NaN", "Infinity", "-Infinity"):
            content = good.replace('"level": 2', f'"level": {constant}, "level": 2')
            self.assertEqual(problems(content), ["search.json: not a search index of the renderer"], content)
