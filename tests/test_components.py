import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build  # noqa: E402
import check_site  # noqa: E402

APPROVED = {*build.STATUSES.values()}
COMPONENTS = {"steps": "ol", "flow": "ol", "figure": "figure", "table-scroll": "div"}


class Tree(HTMLParser):
    """Reads a page into elements, so that a test can ask what lies inside what."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.builder = ET.TreeBuilder()
        self.feed(page)
        self.close()
        self.root = self.builder.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.builder.start(tag, {name: value or "" for name, value in attrs})
        if tag in check_site.VOID:
            self.builder.end(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.builder.start(tag, {name: value or "" for name, value in attrs})
        self.builder.end(tag)

    def handle_endtag(self, tag: str) -> None:
        self.builder.end(tag)

    def handle_data(self, data: str) -> None:
        self.builder.data(data)


def classes(element: ET.Element) -> list[str]:
    return element.get("class", "").split()


def text(element: ET.Element) -> str:
    return " ".join("".join(element.itertext()).split())


def unmarked_text(element: ET.Element) -> list[str]:
    """The wording of a component that is neither inside a placeholder nor a command."""
    if "placeholder" in classes(element) or element.tag == "code":
        return []
    found = [element.text or ""]
    for child in element:
        found += [*unmarked_text(child), child.tail or ""]
    return [piece.strip() for piece in found if piece.strip()]


class StyleGuideComponentsTest(unittest.TestCase):
    """The pieces of a walkthrough, as the style guide shows them in the built site."""

    @classmethod
    def setUpClass(cls) -> None:
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        out = Path(folder.name) / "_site"
        build.build(ROOT / "src", ROOT / "projects.toml", out, "/", "https://example.com")
        cls.page = Tree((out / "styleguide" / "index.html").read_text(encoding="utf-8")).root
        cls.styles = (out / "assets" / "css" / "components.css").read_text(encoding="utf-8")

    def shown(self, name: str) -> list[ET.Element]:
        found = [element for element in self.page.iter(COMPONENTS[name]) if name in classes(element)]
        self.assertTrue(found, f"the style guide shows no {name}")
        return found

    def test_each_component_is_styled(self) -> None:
        for name in (*COMPONENTS, "flow-you", "table"):
            with self.subTest(name):
                self.assertTrue(f".{name} {{" in self.styles, f"no style for .{name}")

    def test_steps_and_flow_are_ordered_lists(self) -> None:
        for name in ("steps", "flow"):
            for element in self.shown(name):
                with self.subTest(name):
                    self.assertGreater(len(element), 1)
                    self.assertEqual({child.tag for child in element}, {"li"})
                    self.assertTrue(all(text(item) for item in element))

    def test_flow_stays_a_list_without_its_markers(self) -> None:
        # Safari does not announce a list whose markers are styled away, unless it has the role.
        for element in self.shown("flow"):
            self.assertEqual(element.get("role"), "list")

    def test_step_that_waits_for_the_reader_says_so_in_words(self) -> None:
        marked = [item for element in self.shown("flow") for item in element if "flow-you" in classes(item)]
        self.assertTrue(marked)
        for item in marked:
            self.assertIn("your decision", text(item))

    def test_figures_have_a_caption_and_an_alternative(self) -> None:
        for element in self.shown("figure"):
            self.assertTrue(text(element.findall("figcaption")[0]))
            images = element.findall(".//img")
            self.assertTrue(images)
            for image in images:
                with self.subTest(image.get("src")):
                    self.assertTrue(image.get("alt", "").strip())
                    self.assertTrue(image.get("src", "").startswith("/assets/"))
                    self.assertTrue(image.get("width") and image.get("height"))

    def test_table_region_is_reached_by_keyboard_and_named_by_the_caption(self) -> None:
        for region in self.shown("table-scroll"):
            self.assertEqual((region.get("role"), region.get("tabindex")), ("region", "0"))
            captions = region.findall("table/caption")
            self.assertEqual(len(captions), 1)
            self.assertTrue(text(captions[0]))
            self.assertTrue(captions[0].get("id"))
            self.assertEqual(region.get("aria-labelledby"), captions[0].get("id"))

    def test_table_headers_name_their_column_or_row(self) -> None:
        for region in self.shown("table-scroll"):
            self.assertEqual({cell.get("scope") for cell in region.findall("table/thead/tr/th")}, {"col"})
            rows = region.findall("table/tbody/tr")
            self.assertTrue(rows)
            for row in rows:
                self.assertEqual([cell.get("scope") for cell in row.findall("th")], ["row"])

    def test_wording_is_approved_or_marked_as_a_placeholder(self) -> None:
        for name in COMPONENTS:
            for element in self.shown(name):
                with self.subTest(name):
                    self.assertLessEqual(set(unmarked_text(element)), APPROVED)
                    for part in element.iter():
                        if "placeholder" in classes(part):
                            self.assertTrue(text(part).startswith("Placeholder"), text(part))


if __name__ == "__main__":
    unittest.main()
