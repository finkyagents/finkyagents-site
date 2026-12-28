import filecmp
import http.server
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build  # noqa: E402
import build_docs  # noqa: E402
import stage_docs  # noqa: E402

NOTICE = """<!-- development-notice:start -->
> **Which version:** on the `main` branch these are development guides. Read
> [the published guides](https://example.org/published).
<!-- development-notice:end -->
"""
TITLE = "# Sample guides\n\n"
BODY = """
> **Warning:** the sample runs as you, so read [the limits](guide/settings/limits.md#largest-values) first.

## Adjacent section

```sh
echo "an example that stays"
```

![Two blue bars](images/sample.png)
"""
UNRELATED = ["hook.py", "images/social-preview.png", "images/task.json", "mkdocs.yml", "raw.html", "x.js", "x.svg", "zensical.toml"]


def files(folder: Path) -> set[str]:
    return {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}


def differing(one: Path, other: Path) -> set[str]:
    """The files that only one of the folders has, or that are not the same in both."""
    names = files(one) & files(other)
    return (files(one) ^ files(other)) | names - set(filecmp.cmpfiles(one, other, names, shallow=False)[0])


class StageTest(unittest.TestCase):
    """A project's repository on this machine, staged as one on GitHub would be."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name).resolve()
        self.out = self.work / "staging"
        self.repository = self.work / "example" / "sample.git"
        self.docs = self.repository / "docs"
        shutil.copytree(ROOT / "tests" / "docs-fixture", self.docs)
        self.git("init", "--quiet", "--initial-branch=main")
        self.pinned = self.commit({"docs/index.md": TITLE + NOTICE + BODY})

    def git(self, *command: str, text: str = "") -> str:
        options = ("-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false")
        run = subprocess.run(["git", *options, *command], cwd=self.repository, input=text, capture_output=True, text=True, check=True)
        return run.stdout.strip()

    def commit(self, changes: dict[str, str]) -> str:
        for name, text in changes.items():
            (self.repository / name).write_text(text, encoding="utf-8")
        self.git("add", "--all")
        self.git("commit", "--quiet", "--message", "Change")
        return self.git("rev-parse", "HEAD")

    def project(self, commit: str = "", slug: str = "sample") -> dict:
        return {"slug": slug, "name": "Sample", "repository": "example/sample", "docs_tag": "v1.2.3", "docs_commit": commit or self.pinned}

    def stage(self, *projects: dict, out: Path | None = None, base: str = "/") -> dict[str, list[str]]:
        return stage_docs.stage([*projects], out or self.out, base, "https://example.org", source=f"{self.work}/")

    def refuse(self, message: str, *projects: dict) -> None:
        self.out.mkdir(exist_ok=True)
        with self.assertRaisesRegex(build.BuildError, f"(?s)^sample: .*{message}"):
            self.stage(*projects)
        self.assertFalse(self.out.exists())

    def test_the_pinned_commit_is_rendered_without_its_development_notice(self) -> None:
        self.commit({"docs/index.md": "# Later guides\n", "docs/later.md": "# Later\n"})
        for base in ("/", "/preview/"):
            self.stage(self.project(), base=base)
            page = (self.out / "sample" / "site" / "index.html").read_text(encoding="utf-8")
            self.assertNotRegex(page, "development-notice|Which version|published guides|Later")
            for kept in ("Sample guides", "<strong>Warning:</strong>", 'href="guide/settings/limits/#largest-values"',
                         'id="adjacent-section"', "an example that stays", 'src="images/sample.png"', "tree/v1.2.3",
                         f'href="{base}assets/css/docs.css"', f'<link rel="canonical" href="https://example.org{base}docs/sample/"'):
                self.assertIn(kept, page)
            self.assertEqual(build.NOINDEX in page, base != "/")

    def test_a_folder_may_be_named_like_a_page(self) -> None:
        folders = ("more.md", "reference.html")
        for folder in folders:
            (self.docs / folder).mkdir()
        self.stage(self.project(self.commit({f"docs/{folder}/first.md": "# First\n" for folder in folders})))
        for name in ("site", "trusted"):
            for folder in folders:
                self.assertIn(f"{folder}/first/index.html", files(self.out / "sample" / name))

    def test_only_the_agreed_notice_is_left_out(self) -> None:
        start, *_, end = NOTICE.splitlines(keepends=True)
        for index in (TITLE + NOTICE + BODY, TITLE + BODY):
            self.assertEqual(stage_docs.without_notice({"index.md": index.encode()}), {"index.md": (TITLE + BODY).encode()})
        prose = (TITLE + "The key is `development-notice:start`.\n").encode()
        self.assertEqual(stage_docs.without_notice({"index.md": prose}), {"index.md": prose})
        for wrong in (start + BODY, BODY + end, NOTICE + BODY + NOTICE, BODY + NOTICE, start + "> Notice.\n" + BODY + end):
            with self.assertRaisesRegex(build.BuildError, "development notice"):
                stage_docs.without_notice({"index.md": (TITLE + wrong).encode()})
        self.refuse("guide/index.md.*development notice", self.project(self.commit({"docs/guide/index.md": TITLE + NOTICE})))

    def test_a_page_cannot_select_its_template(self) -> None:
        for start in ("---\n", "\ufeff--- \t\r\n"):
            page = f"{start}template: redirect.html\n---\n# Page\n"
            self.refuse("guide/index.md.*front matter", self.project(self.commit({"docs/guide/index.md": page})))

    def test_a_page_may_start_with_a_longer_rule(self) -> None:
        for start in ("----\n", "--- - -\n"):
            self.stage(self.project(self.commit({"docs/guide/index.md": f"{start}\n# Page\n"})))
            self.assertIn("<hr", (self.out / "sample/site/guide/index.html").read_text(encoding="utf-8"))

    def test_only_markdown_and_raster_images_are_taken(self) -> None:
        commit = self.commit(dict.fromkeys([f"docs/{name}" for name in UNRELATED] + ["zensical.toml"], "raise SystemExit\n"))
        self.assertEqual(self.stage(self.project(commit)), {"sample": UNRELATED})
        for name in ("without", "again"):
            self.stage(self.project(), out=self.work / name)
            self.assertEqual(differing(self.out, self.work / name), set())

    def test_the_trusted_set_has_the_same_pages_and_nothing_of_the_project(self) -> None:
        self.stage(self.project())
        site, trusted = (self.out / "sample" / name for name in ("site", "trusted"))
        pages = {name for name in files(trusted) if name.endswith(".html")}
        self.assertEqual(files(site) ^ files(trusted), {"images/sample.png"})
        self.assertLessEqual(differing(site, trusted), {"images/sample.png", "search.json", *pages})
        for name in {"search.json", *pages}:
            one, other = (site / name).read_bytes(), (trusted / name).read_bytes()
            self.assertNotRegex(other, rb"Sample guides|Adjacent|pomegranate|Limits|First task")
            scripts = [re.findall(rb"<script\b.*?</script>", page, re.DOTALL) for page in (one, other)]
            self.assertEqual(scripts[0], scripts[1])
            self.assertEqual(bool(scripts[0]), name in pages)

    def test_a_folder_that_is_not_a_staging_folder_is_kept(self) -> None:
        self.out.mkdir()
        (self.out / "notes.md").write_text("mine", encoding="utf-8")
        for project in (self.project(), {"slug": "sample"}):
            with self.assertRaisesRegex(build.BuildError, "not a staging folder"):
                self.stage(project)
        self.assertEqual(files(self.out), {"notes.md"})

    def test_names_that_differ_only_in_case_are_refused(self) -> None:
        blob = self.git("rev-parse", "HEAD:docs/guide/index.md")
        for names in (("Notes.md", "notes.md"), ("Images/one.png",), ("Setup.md", "setup/one.md")):
            self.git("read-tree", self.pinned)
            for name in names:
                self.git("update-index", "--add", "--cacheinfo", f"100644,{blob},docs/{name}")
            self.refuse("differ only in case", self.project(self.git("commit-tree", self.git("write-tree"), "-m", "Case")))

    def test_what_cannot_be_staged_leaves_nothing(self) -> None:
        self.refuse("git fetch", self.project("0" * 40))
        self.git("tag", "--annotate", "--message", "One", "v1.2.3")
        self.refuse("not a commit", self.project(self.git("rev-parse", "v1.2.3")))
        self.refuse("page does not exist", self.project(slug="first"), self.project(self.commit({"docs/index.md": "[Gone](gone.md)\n"})))
        self.refuse("index.html: line [0-9]+: <script>", self.project(self.commit({"docs/index.md": f"{TITLE}<script>1</script>\n"})))
        self.refuse("may only have", self.project(self.commit({"docs/index.md": TITLE, "docs/a b.md": "# Name\n"})))
        for name in ("a b.md", "index.md"):
            (self.docs / name).unlink()
        self.refuse("no index.md", self.project(self.commit({})))

    def test_links_and_paths_out_of_the_folder_are_refused(self) -> None:
        for name, target in (("notes.md", "/etc/hosts"), ("folder", "images"), ("data.json", "gone")):
            (self.docs / name).symlink_to(target)
            self.refuse(f"docs/{name} is not a file", self.project(self.commit({})))
            (self.docs / name).unlink()
        self.docs.rename(self.repository / "real")
        self.docs.symlink_to("real")
        self.refuse("docs is not a file", self.project(self.commit({})))
        tree = self.git("mktree", text=f"100644 blob {self.git('rev-parse', 'HEAD:real/index.md')}\tindex.md\n")
        for name in ("..", "docs"):
            tree = self.git("mktree", text=f"040000 tree {tree}\t{name}\n")
        self.refuse("may only have", self.project(self.git("commit-tree", tree, "-m", "Climb")))

    def test_the_source_is_asked_for_without_credentials(self) -> None:
        asked = []

        class Server(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                asked.append(self.headers.get("Authorization"))
                self.wfile.write(b'HTTP/1.0 401 No\r\nWWW-Authenticate: Basic realm="sample"\r\n\r\n')

            log_message = mock.Mock()

        server = http.server.HTTPServer(("127.0.0.1", 0), Server)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        (self.work / ".netrc").write_text("machine 127.0.0.1 login someone password secret\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"HOME": str(self.work)}), self.assertRaisesRegex(build.BuildError, "git fetch"):
            stage_docs.stage([self.project()], self.out, "/", "https://example.org", source=f"http://127.0.0.1:{server.server_port}/")
        self.assertEqual(set(asked), {None})

    def test_another_renderer_than_the_locked_one_is_refused(self) -> None:
        lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
        for name in ("zensical", "zensical-ui"):
            (self.work / "uv.lock").write_text(lock.replace(f'name = "{name}"\nversion', 'name = "other"\nversion'), encoding="utf-8")
            with mock.patch.object(build_docs, "ROOT", self.work):
                self.refuse(f"not pin {name}", self.project())
        # This process finds an installation with the pinned version; the one that renders does not.
        (self.work / "zensical-0.0.1.dist-info").mkdir()
        (self.work / "zensical-0.0.1.dist-info" / "METADATA").write_text("Name: zensical\nVersion: 0.0.1\n", encoding="utf-8")
        other = re.sub(r'(name = "zensical"\nversion = )"[^"]+"', r'\1"0.0.1"', lock)
        (self.work / "uv.lock").write_text(other, encoding="utf-8")
        with mock.patch.object(build_docs, "ROOT", self.work), mock.patch.object(sys, "path", [str(self.work), *sys.path]):
            self.refuse("is installed, but uv.lock pins 0.0.1", self.project())

    def test_the_published_site_never_holds_staged_docs(self) -> None:
        # A root of its own: a staging that is not refused deletes the folder first.
        for folder in (".", "_site", "_site/docs"):
            with mock.patch.object(stage_docs, "ROOT", self.work), self.assertRaisesRegex(build.BuildError, "published site"):
                self.stage(out=self.work / folder)
        for workflow in (ROOT / ".github" / "workflows").glob("*.yml"):
            self.assertNotRegex(workflow.read_text(encoding="utf-8"), "stage_docs|_staging")
        pinned = self.work / "projects.toml"
        pin = f'\ndocs_tag = "v1.2.3"\ndocs_commit = "{self.pinned}"\nrelease_tag ='
        # The list may hold a pin of its own, and TOML refuses a second one.
        listed = re.sub(r"(?m)^docs_(tag|commit) = .*\n", "", (ROOT / "projects.toml").read_text(encoding="utf-8"))
        pinned.write_text(listed.replace("\nrelease_tag =", pin), encoding="utf-8")
        for name, projects in (("today", ROOT / "projects.toml"), ("later", pinned)):
            build.build(ROOT / "src", projects, self.work / name, "/", "https://example.org")
        self.assertEqual(differing(self.work / "today", self.work / "later"), set())
        pinned.write_text(pinned.read_text(encoding="utf-8").replace(self.pinned, "main"), encoding="utf-8")
        with self.assertRaisesRegex(build.BuildError, "docs_commit"):
            build.load_projects(pinned)


class PinTest(unittest.TestCase):
    def test_a_pin_is_a_release_tag_and_a_full_commit(self) -> None:
        good = {"name": "Sample", "repository": "example/sample", "docs_tag": "v1.2.3", "docs_commit": "a1" * 20}
        build.check_docs_pin(good)
        cases = (
            ("docs_tag", (None,), "both docs_tag and docs_commit"),
            ("docs_commit", (None,), "both docs_tag and docs_commit"),
            ("repository", (None,), "no repository"),
            ("docs_tag", ("main", "v1.2.3-dry-run.1", "refs/tags/v1.2.3", "v1.2.\u0663", "", 1), "docs_tag .* version tag"),
            ("docs_commit", ("a1a1a1a", "main", "A1" * 20, "a1" * 32, "", 1), "docs_commit .* full commit"),
        )
        for key, wrong, message in ((key, wrong, message) for key, values, message in cases for wrong in values):
            with self.subTest(key=key, wrong=wrong), self.assertRaisesRegex(build.BuildError, message):
                build.check_docs_pin({**good, key: wrong})
