import re
import tempfile
import unittest

from test_build import PAGE, PROJECTS, Site, build, check_site

RELEASED = PROJECTS.replace(
    "page = true",
    """page = true
repository = "owner/two"
release_tag = "v1.2.3"
guides = [
  { title = "Start", path = "docs/index.md" },
  { title = "First task", path = "docs/first-task.md" },
  { title = "Ports", path = "docs/settings/ports.md#default-ports" },
  { title = "Security policy", path = "SECURITY.md" },
]""",
)
BLOB = "https://github.com/owner/two/blob/v1.2.3/"
# Each way to name a guide, and where the docs renderer puts it below /docs/two/.
ROUTES = {
    "docs/index.md": "",
    "docs/first-task.md": "first-task/",
    "docs/first-task.md#on-windows": "first-task/#on-windows",
    "docs/settings/ports.md": "settings/ports/",
    "docs/settings/ports.md#default-ports": "settings/ports/#default-ports",
}
# The pages of the hosted docs, with the headings a link can name.
HOSTED = {"": "start", "first-task/": "on-windows", "settings/ports/": "default-ports"}


class GuideLinksTest(unittest.TestCase):
    """Where a project's page leads for the guides it names, on GitHub and in the hosted docs."""

    def setUp(self) -> None:
        self.site = Site(self.enterContext(tempfile.TemporaryDirectory()))
        self.site.write("src/partials/docs-link.html", "")
        self.site.write("src/partials/docs-entry.html", "")
        self.site.write("projects.toml", RELEASED)

    def links(self, *paths: str, pin: str = "", base: str = "/", page: str = "two/index.html") -> list[str]:
        """The addresses the page gets for these guides. With a pin, docs of that release are in the site."""
        marks = "".join(f'<a href="{{{{ guide {path} }}}}">Guide</a>' for path in paths)
        self.site.write(f"src/pages/{page}", PAGE.replace("<h1>T</h1>", f"<h1>T</h1><p>{marks}</p>"))
        self.site.build(base=base)
        if pin:
            for route, heading in HOSTED.items():
                hosted = f'<!doctype html><html lang="en"><head><title>T</title></head><body><h1 id="{heading}">T</h1></body></html>'
                self.site.write(f"_site/docs/two/{route}index.html", hosted)
            projects = build.load_projects(self.site.projects)
            build.write_pages(self.site.src, projects, self.site.out, base, "https://example.org", False, {"two": pin})
        # The stand-in docs have no trusted build; their addresses are what matters here.
        problems = check_site.check(self.site.out, base)
        self.assertEqual([problem for problem in problems if problem != "docs/two: no trusted build"], [])
        return re.findall(r'<a href="([^"]*)">Guide</a>', self.site.read(page))

    def test_without_hosted_docs_each_guide_is_read_at_the_release_on_github(self) -> None:
        for base in ("/", "/preview/"):
            with self.subTest(base):
                self.assertEqual(self.links(*ROUTES, "SECURITY.md", base=base), [BLOB + path for path in (*ROUTES, "SECURITY.md")])

    def test_hosted_docs_of_the_same_release_have_each_guide_and_heading(self) -> None:
        for base in ("/", "/preview/"):
            with self.subTest(base):
                hosted = [f"{base}docs/two/{route}" for route in ROUTES.values()]
                self.assertEqual(self.links(*ROUTES, pin="v1.2.3", base=base), hosted)

    def test_a_file_outside_the_docs_stays_on_github_at_the_release(self) -> None:
        self.assertEqual(self.links("SECURITY.md", "SECURITY.md#secrets", pin="v1.2.3"), [f"{BLOB}SECURITY.md", f"{BLOB}SECURITY.md#secrets"])

    def test_hosted_docs_of_another_release_do_not_stand_in_for_the_guides_of_this_one(self) -> None:
        for pin in ("v1.2.2", "v1.2.4"):
            with self.subTest(pin):
                self.assertEqual(self.links(*ROUTES, pin=pin), [BLOB + path for path in ROUTES])

    def test_a_list_of_the_hosted_docs_can_link_their_guides_whatever_the_page_describes(self) -> None:
        self.links("docs/index.md", pin="v1.2.2")
        project = next(project for project in build.load_projects(self.site.projects) if project["slug"] == "two")
        for path, route in ROUTES.items():
            self.assertEqual(build.guide_address(project, path, "v1.2.2", "v1.2.2", self.site.out), f"/docs/two/{route}")
        outside = build.guide_address(project, "SECURITY.md", "v1.2.2", "v1.2.2", self.site.out)
        self.assertEqual(outside, "https://github.com/owner/two/blob/v1.2.2/SECURITY.md")

    def test_a_guide_that_the_list_does_not_have_is_refused(self) -> None:
        for path in ("docs/gone.md", "docs/gone.md#on-windows", "docs/first-task.md#", "docs/first-task.md#on windows", "docs/", "README.md"):
            for pin in ("", "v1.2.3"):
                with self.subTest(path, pin=pin), self.assertRaisesRegex(build.BuildError, f"two/index.html: .*{path}"):
                    self.links(path, pin=pin)

    def test_a_page_or_heading_that_the_hosted_docs_lack_is_refused(self) -> None:
        self.site.write("projects.toml", RELEASED.replace("docs/settings/ports.md#default-ports", "docs/later.md"))
        for path in ("docs/first-task.md#gone", "docs/later.md", "docs/later.md#on-windows"):
            with self.subTest(path):
                self.assertEqual(self.links(path), [BLOB + path])
                with self.assertRaisesRegex(build.BuildError, f"two/index.html: the hosted docs of v1.2.3 have no {path}"):
                    self.links(path, pin="v1.2.3")

    def test_a_guide_needs_a_project_with_a_release(self) -> None:
        with self.assertRaisesRegex(build.BuildError, "404.html: no value for {{ guide docs/first-task.md }}"):
            self.links("docs/first-task.md", page="404.html")
        self.site.write("projects.toml", RELEASED.replace('release_tag = "v1.2.3"', ""))
        with self.assertRaisesRegex(build.BuildError, "no value for {{ guide docs/first-task.md }}"):
            self.links("docs/first-task.md")


if __name__ == "__main__":
    unittest.main()
