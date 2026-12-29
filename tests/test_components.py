import re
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
COMPONENTS = {"steps": "ol", "flow": "ol", "figure": "figure", "example": "figure", "columns": "div", "table-scroll": "div", "docs-entry": "section"}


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


def tab_stops(element: ET.Element) -> list[str]:
    """What the Tab key would stop at inside an element, itself included."""
    focusable = {"a", "button", "input", "select", "textarea", "summary", "iframe", "audio", "video"}
    return [part.tag for part in element.iter() if part.tag in focusable or {"tabindex", "contenteditable"} & set(part.attrib)]


def rule(styles: str, selector: str) -> str:
    """What one rule holds between its braces, nested rules included."""
    opening = styles.index(f"{selector} {{") + len(selector) + 2
    depth = 1
    for brace in re.finditer(r"[{}]", styles[opening:]):
        depth += 1 if brace.group() == "{" else -1
        if not depth:
            return styles[opening : opening + brace.start()]
    raise ValueError(f"the rule for {selector} never closes")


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

    @unittest.expectedFailure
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

    def test_flow_is_numbered_in_a_row_that_never_wraps_or_in_a_column(self) -> None:
        # In a row that wraps, the arrow of a row's last box would point at nothing.
        flow = rule(self.styles, ".flow")
        self.assertNotIn("list-style: none", flow)
        self.assertIn("display: list-item;", rule(flow, "> li"))
        self.assertIn("::after", flow)
        row = rule(flow, "@media (width >= 60rem)")
        self.assertIn("grid-auto-flow: column;", row)
        self.assertNotIn("grid-auto-flow", flow.replace(row, ""))
        self.assertNotIn("wrap: wrap", flow)

    def test_columns_are_in_reading_order_until_the_screen_is_wide(self) -> None:
        columns = rule(self.styles, ".columns")
        wide = rule(columns, "@media (width >= 60rem)")
        self.assertIn("repeat(2, minmax(0, 1fr))", wide)
        self.assertIn("grid-template-columns: minmax(0, 1fr);", columns.replace(wide, ""))
        self.assertNotIn("order:", columns)

    @unittest.expectedFailure
    def test_docs_entry_has_one_start_then_shortcuts_that_stack_on_a_phone_then_all_guides(self) -> None:
        for element in self.shown("docs-entry"):
            self.assertEqual([classes(part)[-1] for part in element], ["product-name", "button-primary", "shortcuts", "all-guides"])
        entry = rule(self.styles, ".docs-entry")
        self.assertIn("flex-direction: column;", rule(rule(entry, "@media (width < 41rem)"), ".shortcuts"))
        self.assertNotIn("order:", entry.replace("border:", ""))

    def test_a_step_holds_a_command(self) -> None:
        commands = [text(code) for element in self.shown("steps") for code in element.findall("li/div/pre/code")]
        self.assertTrue(any(commands))

    def test_step_that_waits_for_the_reader_says_so_in_words(self) -> None:
        marked = [item for element in self.shown("flow") for item in element if "flow-you" in classes(item)]
        self.assertTrue(marked)
        for item in marked:
            self.assertIn("your decision", text(item))

    def test_figures_have_a_caption_and_an_alternative(self) -> None:
        for element in self.shown("figure"):
            self.assertTrue(text(element.findall("figcaption")[0]))
            images = element.findall(".//img")
            themes = {name: image.get("src") for image in images for name in classes(image)}
            self.assertLessEqual({"only-light", "only-dark"}, themes.keys())
            self.assertNotEqual(themes["only-light"], themes["only-dark"])
            for image in images:
                with self.subTest(image.get("src")):
                    self.assertTrue(image.get("alt", "").strip())
                    self.assertTrue(image.get("src", "").startswith("/assets/"))
                    self.assertTrue(image.get("width") and image.get("height"))

    def test_example_is_labelled_first_and_its_controls_are_only_drawn(self) -> None:
        for element in self.shown("example"):
            self.assertEqual(element[0].tag, "figcaption", "the label is read before the sample")
            frame = next(part for part in element if "example-frame" in classes(part))
            self.assertTrue([part for part in frame.iter() if "example-controls" in classes(part)])
            self.assertEqual(tab_stops(frame), [])

    def test_example_frame_keeps_the_shape_of_a_picture_of_the_task_page(self) -> None:
        # Two thirds of the width it is given, as a least height. A ratio of its own would stop the
        # frame from growing with its text once a least height is stated beside it.
        frame = rule(self.styles, ".example-frame")
        self.assertIn("min-height: max(100cqi * 2 / 3, ", frame)
        self.assertNotIn("aspect-ratio", frame)
        self.assertNotRegex(frame, r"(?<![-\w])(max-)?height:", "larger text makes the frame grow")
        self.assertNotIn("overflow: hidden;", frame)

    def test_example_frame_is_as_tall_for_a_picture_as_for_its_text(self) -> None:
        # On a narrow screen the text is taller than the picture's shape, so the frame states a
        # least height that grows as the frame narrows, whatever it holds.
        self.assertIn("container-type: inline-size;", rule(self.styles, ".example"))
        frame = rule(self.styles, ".example-frame")
        widths = [float(width) for width in re.findall(r"@container \(width < ([\d.]+)rem\)", frame)]
        heights = [float(height) for height in re.findall(r"min-height: (?:max\(100cqi \* 2 / 3, )?([\d.]+)rem\)?;", frame)]
        self.assertTrue(widths)
        self.assertEqual(widths, sorted(widths, reverse=True))
        self.assertEqual(len(heights), len(widths) + 1)
        self.assertEqual(heights, sorted(heights))

    def test_wording_around_the_example_waits_for_approval(self) -> None:
        sections = list(self.page.iter("section"))
        heading = next(part for part in sections if part.get("aria-labelledby") == "example-title")
        field = next(part for part in sections if "hero-product" in classes(part))
        self.assertEqual(unmarked_text(heading), [])
        # "Name" stands for a product's name, as on the other blue field.
        self.assertEqual(unmarked_text(field), ["Name"])

    def test_table_fits_a_phone_and_hidden_columns_leave_a_shadow_at_the_edge(self) -> None:
        # 16rem is the room on a screen 320 pixels wide. Only larger text makes the table scroll there.
        table, region = rule(self.styles, ".table"), rule(self.styles, ".table-scroll")
        self.assertIn("min-width: 16rem;", table)
        self.assertIn("table-layout: fixed;", rule(table, "@container (width < 40rem)"))
        # A cover moves with the table and lies over the shadow, which stays: the first layer is on top.
        self.assertLess(region.rindex("no-repeat local,"), region.index("var(--shade), transparent)"))
        for edge in ("left", "right"):
            self.assertRegex(region, rf"var\(--card\) 50%, transparent\) {edge} / \S+ 100% no-repeat local,")
            self.assertRegex(region, rf"var\(--shade\), transparent\) {edge} / \S+ 100% no-repeat,")

    def test_wide_table_scrolls_in_its_region_and_the_caption_stays(self) -> None:
        region, table = rule(self.styles, ".table-scroll"), rule(self.styles, ".table")
        for declaration in ("overflow-x: auto;", "container-type: inline-size;"):
            self.assertIn(declaration, region)
        for declaration in ("position: sticky;", "left: 0;", "width: 100cqi;"):
            self.assertIn(declaration, rule(table, "caption"))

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

    @unittest.expectedFailure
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
