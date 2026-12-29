import base64
import contextlib
import hashlib
import http.server
import io
import json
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
import check_docs  # noqa: E402
import check_release  # noqa: E402
import check_site  # noqa: E402
import promote_docs  # noqa: E402
import stage_docs  # noqa: E402

PAGE = '<!DOCTYPE html>\n<html lang="en"><head><title>Page</title></head><body><h1>{}</h1></body></html>\n'
RELEASE = "/repos/example/sample/releases/tags/"
# The guides that the FinkyDeck page names, with the headings it links to.
GUIDES = {"docs/first-task.md": "# First task\n\n## 1. Make the starting repository\n\n## 3. Queue the task\n\n## 5. Read the change\n\n"
          "## What each button does\n\n## On Windows\n", "docs/board.md": "# The board\n", "docs/workflows.md": "# Workflows\n\n## How a task moves\n",
          "docs/getting-started.md": "# Get started\n\n## What each system runs\n", "SECURITY.md": "# Security policy\n"}


def contents(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def render(name: str, config: str, docs: Path, target: Path) -> Path:
    """A renderer without scripts, whose pages the site's own check accepts."""
    target.mkdir(parents=True)
    head = f"<head>{build.NOINDEX if 'noindex = true' in config else ''}"
    (target / "index.html").write_text(PAGE.format((docs / "index.md").read_text(encoding="utf-8").strip()).replace("<head>", head), encoding="utf-8")
    return target


class ReleaseTest(unittest.TestCase):
    """A project on this machine, with a server that answers as GitHub's API and pages do."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name).resolve()
        self.repository = self.work / "example" / "sample.git"
        (self.repository / "docs").mkdir(parents=True)
        self.git("init", "--quiet", "--initial-branch=main")
        self.source = self.serve()
        self.first = self.commit("Guides of 0.3.0")
        self.git("tag", "v0.3.0")
        self.publish("v0.3.0")
        self.site = self.work / "built" / "_site"
        self.site.mkdir(parents=True)
        (self.site / "index.html").write_text(PAGE.format("Home"), encoding="utf-8")
        self.src = self.work / "src"
        shutil.copytree(ROOT / "src" / "partials", self.src / "partials")
        (self.src / "pages").mkdir()
        shutil.copy(self.site / "index.html", self.src / "pages")

    def serve(self) -> check_release.Source:
        answers: dict[str, tuple[int, str]] = {}
        asked: list[tuple[str, str | None]] = []

        class Server(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                asked.append((self.path, self.headers.get("Authorization")))
                status, body = answers.get(self.path, (404, "{}"))
                # Without this header GitHub describes a file and does not render it.
                if "/contents/" in self.path and self.headers["Accept"] != "application/vnd.github.html+json":
                    body = "{}"
                self.send_response(status)
                if status == 301:
                    self.send_header("Location", body)
                self.end_headers()
                self.wfile.write(body.encode())

            log_message = mock.Mock()

        self.answers, self.asked = answers, asked
        server = http.server.HTTPServer(("127.0.0.1", 0), Server)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.shutdown)
        self.address = f"http://127.0.0.1:{server.server_port}/"
        return check_release.Source(git=f"{self.work}/", api=self.address, web=self.address)

    def git(self, *command: str) -> str:
        options = ("-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false")
        run = subprocess.run(["git", *options, *command], cwd=self.repository, capture_output=True, text=True, check=True)
        return run.stdout.strip()

    def commit(self, text: str | None, name: str = "docs/index.md") -> str:
        """Commit a file with the text, or without the file."""
        path = self.repository / name
        path.unlink() if text is None else path.write_text(text, encoding="utf-8")
        self.git("add", "--all")
        self.git("commit", "--quiet", "--message", "Change")
        return self.git("rev-parse", "HEAD")

    def publish(self, tag: str, **state: object) -> None:
        release = {"tag_name": tag, "draft": False, "prerelease": False, "immutable": True, **state}
        self.answers[RELEASE + tag] = (200, json.dumps(release))
        self.answers[f"/example/sample/tree/{tag}/docs"] = (200, "")

    def fallback(self, tag: str = "v0.3.0") -> dict:
        address = f"https://github.com/example/sample/tree/{tag}/docs"
        return {"slug": "sample", "name": "Sample", "status": "preview", "summary": "A sample.", "repository": "example/sample", "release_tag": tag, "docs_fallback": address}

    def pin(self, tag: str = "v0.3.0", commit: str = "", slug: str = "sample") -> dict:
        project = {"slug": slug, "name": "Sample", "status": "preview", "summary": "A sample.", "repository": "example/sample"}
        return {**project, "docs_tag": tag, "docs_commit": commit or self.first}

    def refuse(self, message: str, *projects: dict) -> None:
        for project in projects:
            problems = check_release.check([project], self.source)
            self.assertEqual(len(problems), 1, (message, project))
            self.assertRegex(problems[0], f"(?s)^sample: .*{message}")

    def promote(self, *projects: dict, base: str = "/", noindex: bool = False) -> list[str]:
        with mock.patch.object(build_docs, "render", render):
            return promote_docs.promote([*projects], self.site, base, "https://example.org", noindex, self.source, self.src)

    def refuse_promotion(self, message: str, *projects: dict) -> None:
        """The site, with the docs of an earlier promotion in it, is the same after the refusal."""
        before = contents(self.work / "built")
        with self.assertRaisesRegex(build.BuildError, f"(?s){message}"):
            self.promote(*projects)
        self.assertEqual(contents(self.work / "built"), before)


class IdentityTest(ReleaseTest):
    def test_both_kinds_of_tag_lead_to_their_commit(self) -> None:
        self.assertEqual(check_release.check([self.pin(), self.fallback()], self.source), [])
        second = self.commit("Guides of 0.4.0")
        self.git("tag", "--annotate", "--message", "Release", "v0.4.0")
        self.publish("v0.4.0")
        self.assertEqual(check_release.check([self.pin("v0.4.0", second), self.fallback("v0.4.0")], self.source), [])
        self.refuse("is on commit", self.pin("v0.4.0", self.git("rev-parse", "v0.4.0")))

    def test_a_tag_that_is_gone_or_has_moved_is_refused(self) -> None:
        second = self.commit("Later")
        self.refuse(f"v0.3.0 is on commit {self.first}, not on docs_commit {second}", self.pin(commit=second))
        self.git("tag", "--force", "v0.3.0")
        self.refuse(f"v0.3.0 is on commit {second}, not on docs_commit {self.first}", self.pin())
        self.git("tag", "--delete", "v0.3.0")
        self.refuse("no tag v0.3.0", self.pin(), self.fallback())
        # Git matches a pattern against the end of a ref's name, so these two are listed for the tag too.
        self.git("update-ref", "refs/heads/refs/tags/v0.3.0", self.first)
        self.refuse("no tag v0.3.0", self.pin(), self.fallback())
        self.git("tag", "v0.3.0/docs")
        self.refuse("no tag v0.3.0", self.pin(), self.fallback())

    def test_only_a_published_immutable_release_is_accepted(self) -> None:
        for state in ({"draft": True}, {"prerelease": True}, {"immutable": False}, {"immutable": None}, {"tag_name": "v0.2.0"}):
            self.publish("v0.3.0", **state)
            self.refuse(f"release v0.3.0 .*{next(iter(state))}", self.pin(), self.fallback())
        for status, body, message in ((404, "{}", "answers 404"), (301, f"{RELEASE}v0.4.0", "answers 301"),
                                      (403, "{}", "answers 403.*limit"), (200, "<html>", "not a release"), (200, "[]", "not a release")):
            self.answers[f"{RELEASE}v0.3.0"] = (status, body)
            self.refuse(message, self.pin(), self.fallback())

    def test_a_branch_the_address_could_name_is_refused(self) -> None:
        for branch in ("v0.3.0", "v0.3.0/docs"):
            self.git("update-ref", f"refs/heads/{branch}", self.first)
            self.refuse(f"branch {branch} ", self.pin(), self.fallback())
            self.git("update-ref", "-d", f"refs/heads/{branch}")
        self.git("branch", "v0.3.0-fixes")
        self.assertEqual(check_release.check([self.pin(), self.fallback()], self.source), [])

    def test_the_release_must_hold_its_docs(self) -> None:
        commit = self.commit("Settings", "docs/settings.md")
        commit = self.commit(None)
        self.git("tag", "v0.4.0")
        self.publish("v0.4.0")
        self.refuse("no docs/index.md", self.pin("v0.4.0", commit))
        self.assertEqual(check_release.check([self.fallback("v0.4.0")], self.source), [])
        shutil.rmtree(self.repository / "docs")
        for tag, text in (("v0.5.0", "a file"), ("v0.6.0", None)):
            commit = self.commit(text, "docs")
            self.git("tag", tag)
            self.publish(tag)
            self.refuse("no docs/index.md", self.pin(tag, commit))
            self.refuse("no docs folder", self.fallback(tag))

    def test_the_address_must_answer_by_itself(self) -> None:
        for status in (204, 404, 301, 500):
            self.answers["/example/sample/tree/v0.3.0/docs"] = (status, "/elsewhere")
            self.refuse(f"tree/v0.3.0/docs answers {status}", self.fallback())
        self.assertNotIn("/elsewhere", [path for path, _ in self.asked])

    def test_a_source_that_is_away_or_has_moved_is_refused(self) -> None:
        for source, message in (({"api": "http://127.0.0.1:1/"}, "cannot be reached"), ({"git": f"{self.work}/gone/"}, "git ls-remote")):
            with mock.patch.object(self, "source", check_release.Source(**{**vars(self.source), **source})):
                self.refuse(message, self.pin(), self.fallback())
        self.answers["/example/sample.git/info/refs?service=git-upload-pack"] = (301, "/other/sample.git/info/refs?service=git-upload-pack")
        self.source = check_release.Source(git=self.address, api=self.address, web=self.address)
        self.refuse("git ls-remote", self.pin(), self.fallback())
        self.assertFalse([path for path, _ in self.asked if path.startswith("/other")])

    def test_nothing_is_asked_with_credentials(self) -> None:
        (self.work / ".netrc").write_text("machine 127.0.0.1 login someone password secret\n", encoding="utf-8")
        self.source = check_release.Source(git=self.address, api=self.address, web=self.address)
        with mock.patch.dict(os.environ, {"HOME": str(self.work), "GITHUB_TOKEN": "secret", "GH_TOKEN": "secret"}):
            self.refuse("git ls-remote", self.fallback())
        self.assertGreater(len(self.asked), 1)
        self.assertEqual({credentials for _, credentials in self.asked}, {None})


class RenderedPromotionTest(ReleaseTest):
    """Promotion with the locked renderer, whose pages carry inline scripts, into the real site."""

    def setUp(self) -> None:
        super().setUp()
        build.build(ROOT / "src", ROOT / "projects.toml", self.site, "/", "https://example.org")
        (self.repository / "docs" / "guide").mkdir()
        for path, guide in {"docs/guide/task.md": "# Task\n\nThe first task.\n", **GUIDES}.items():
            self.commit(guide, path)

    def release(self, text: str) -> dict:
        commit = self.commit(text)
        self.git("tag", "--force", "v0.3.0")
        return {**self.pin(commit=commit, slug="finkydeck"), "release_tag": "v0.3.0", "guides": [{"title": "Guide", "path": path} for path in GUIDES]}

    def publish_docs(self, project: dict) -> list[str]:
        return promote_docs.promote([project], self.site, "/", "https://example.org", source=self.source)

    def test_the_renderer_s_scripts_are_published_and_named_by_their_page_s_policy(self) -> None:
        self.assertEqual(self.publish_docs(self.release("# Guides\n\n[Task](guide/task.md)\n")), ["finkydeck"])
        docs = self.site / "docs" / "finkydeck"
        for name in ("index.html", "guide/task/index.html", "404.html"):
            page = (docs / name).read_text(encoding="utf-8")
            scripts = re.findall(r"<script(?![^>]*\s(?:src|type)=)[^>]*>(.*?)</script>", page, re.DOTALL)
            self.assertTrue(scripts, name)
            hashes = {f"'sha256-{base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()}'" for script in scripts}
            found = re.search(r"script-src ([^;]*);", page)
            self.assertEqual(set(found[1].split()) if found else set(), {"'self'", *hashes}, name)
        problems = check_site.check(self.site, "/")
        self.assertTrue(problems, "the site's own check still refuses an inline script")
        self.assertEqual([p for p in problems if not re.fullmatch(r"docs/finkydeck(/.*: inline script|: no trusted build)", p)], [])

    def test_a_script_of_the_project_s_own_is_refused(self) -> None:
        self.publish_docs(self.release("# Guides\n"))
        before = contents(self.work / "built")
        for script in ("<script>run()</script>", '<script id="__config" type="application/json">{}</script>'):
            with self.assertRaisesRegex(build.BuildError, "^finkydeck: .*\n  index.html: line \\d+: <script> is not the renderer's"):
                self.publish_docs(self.release(f"# Guides\n\n{script}\n"))
            self.assertEqual(contents(self.work / "built"), before)


    def test_a_nested_readme_is_linked_as_its_folder_s_page(self) -> None:
        (self.repository / "docs" / "setup").mkdir()
        self.commit("# Setup\n\n## Requirements\n", "docs/setup/README.md")
        project = self.release("# Guides\n")
        path = "docs/setup/README.md#requirements"
        project["guides"].append({"title": "Requirements", "path": path})
        self.publish_docs(project)
        address = build.guide_address(project, path, "v0.3.0", "v0.3.0", self.site)
        self.assertEqual(address, "/docs/finkydeck/setup/#requirements")
        self.assertIn(f"- [Requirements]({address})", (self.site / "llms.txt").read_text(encoding="utf-8"))

    def test_hosted_docs_give_a_readme_guide_no_page_that_another_file_made(self) -> None:
        (self.repository / "docs" / "setup").mkdir()
        self.commit("# Setup\n\n## Requirements\n", "docs/setup/index.md")
        project = self.release("# Guides\n")
        # The guides are those of release_tag, which has a README that the older pinned docs do not.
        project["release_tag"] = "v0.4.0"
        for path in ("docs/setup/README.md", "docs/setup/README.md#requirements"):
            project["guides"].append({"title": "Added later", "path": path})
        self.publish_docs(project)
        for name in ("llms.txt", "docs/finkydeck/llms.txt"):
            index = (self.site / name).read_text(encoding="utf-8")
            self.assertNotIn("Added later", index, name)
            self.assertIn("- [Setup](/docs/finkydeck/setup/)", index, name)

    def test_a_page_cannot_link_a_readme_that_an_index_shadows(self) -> None:
        (self.repository / "docs" / "setup").mkdir()
        self.commit("# Readme\n", "docs/setup/README.md")
        self.commit("# Setup\n", "docs/setup/index.md")
        project = self.release("# Guides\n")
        project["guides"].append({"title": "Readme", "path": "docs/setup/README.md"})
        page = self.src / "pages" / "finkydeck" / "index.html"
        page.parent.mkdir()
        page.write_text(PAGE.format('<a href="{{ guide docs/setup/README.md }}">Readme</a>'), encoding="utf-8")
        with self.assertRaisesRegex(build.BuildError, "the hosted docs of v0.3.0 have no docs/setup/README.md"):
            promote_docs.promote([project], self.site, "/", "https://example.org", source=self.source, src=self.src)

    def test_the_sitemap_is_the_site_s_own_and_a_comment_keeps_no_guide_out_of_it(self) -> None:
        for noindex in (True, False):
            with self.subTest(noindex=noindex):
                project = self.release(f"# Guides\n\n<!-- {build.NOINDEX} {noindex} -->\n")
                promote_docs.promote([project], self.site, "/", "https://example.org", noindex, self.source)
                found = [path.relative_to(self.site).as_posix() for path in self.site.rglob("sitemap*")]
                self.assertEqual(found, ["sitemap.xml"])
                listed = (self.site / "sitemap.xml").read_text(encoding="utf-8")
                self.assertEqual("<loc>https://example.org/docs/finkydeck/</loc>" in listed, not noindex)


class PageGuideTest(ReleaseTest):
    """The guides a project's page names must be in the release it describes, whatever the hosted docs hold."""

    def problems(self, tag: str, path: str, *anchors: str, text: str = "# Task\n", guides_only: bool = False, offered: dict | None = None) -> str:
        """What the check says of a page naming the guide, when GitHub renders `text`, docs/task.md, with these anchors."""
        commit = self.commit(f"{text}<!-- {tag} -->\n", "docs/task.md")
        rendered = "".join(f'<a id="user-content-{anchor}" class="anchor" href="#{anchor}"></a>' for anchor in anchors)
        self.answers[f"/repos/example/sample/contents/docs/task.md?ref={commit}"] = (200, rendered)
        page = self.src / "pages" / "sample" / "index.html"
        page.parent.mkdir(exist_ok=True)
        page.write_text(PAGE.format(f'<a href="{{{{ guide {path} }}}}">Guide</a>'), encoding="utf-8")
        self.git("tag", tag)
        self.publish(tag)
        entry = "".join(f"{key} = {json.dumps(value)}\n".replace('": ', '" = ') for key, value in (self.fallback(tag) | (offered or {})).items())
        (self.work / "projects.toml").write_text(f"[[project]]\n{entry}", encoding="utf-8")
        del self.answers[f"/example/sample/tree/{tag}/docs"]
        errors = io.StringIO()
        with mock.patch.object(check_release, "ROOT", self.work), contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
            status = check_release.main(self.source, guides_only)
        self.assertEqual(status, 1 if errors.getvalue() else 0)
        return errors.getvalue()

    def test_a_release_without_a_named_heading_or_file_is_refused(self) -> None:
        self.assertEqual(self.problems("v0.4.0", "docs/task.md#on-windows", "on-windows", guides_only=True), "")
        self.assertIn("v0.5.0 has no docs/task.md#on-windows", self.problems("v0.5.0", "docs/task.md#on-windows", guides_only=True))
        self.assertIn("v0.6.0 has no docs/gone.md", self.problems("v0.6.0", "docs/gone.md", guides_only=True))
        (self.repository / "docs" / "board.md").mkdir()
        self.commit("# Board\n", "docs/board.md/index.md")
        self.assertIn("v0.7.0 has no docs/board.md", self.problems("v0.7.0", "docs/board.md", guides_only=True))

    def test_headings_are_the_ones_that_github_renders(self) -> None:
        shown = "  ## On [Windows](other.md)\n"
        self.assertNotIn("has no", self.problems("v0.4.0", "docs/task.md#on-windows", "on-windows", text=shown))
        self.assertIn("has no", self.problems("v0.5.0", "docs/task.md#on-windows", text="####### On Windows\n"))

    def test_a_shortcut_that_github_lacks_is_noted_as_unavailable_and_fails_nothing(self) -> None:
        offered = {"docs_start": "docs/index.md", "docs_shortcuts": ["docs/gone.md", "README.md"]}
        for project, expected in (
            (self.fallback() | offered, {"sample": ["docs/gone.md", "README.md"]}),
            # The build looks for the others in the hosted docs, and leaves out what is not there.
            (self.fallback("v0.9.0") | self.pin() | offered, {"sample": ["README.md"]}),
            # Without docs of either kind the project is not on the index.
            ({key: value for key, value in self.fallback().items() if key != "docs_fallback"} | offered, {}),
        ):
            with self.subTest(expected):
                unavailable: dict[str, list[str]] = {}
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(check_release.check_pages([project], self.src, self.source, unavailable), [])
                self.assertEqual(unavailable, expected)

    def test_a_missing_guide_that_the_page_names_fails_even_when_the_docs_index_offers_it(self) -> None:
        offered = {"guides": [{"title": "Gone", "path": "docs/gone.md"}], "docs_start": "docs/gone.md"}
        self.assertIn("v0.4.0 has no docs/gone.md", self.problems("v0.4.0", "docs/gone.md", guides_only=True, offered=offered))


class PromotionTest(ReleaseTest):
    def test_verified_docs_join_the_site_and_replace_those_before_them(self) -> None:
        self.assertEqual(self.promote(self.fallback()), [])
        self.assertEqual(set(contents(self.site)), {"index.html"})
        self.assertEqual(self.promote(self.pin()), ["sample"])
        (self.site / "docs/sample/old.html").write_text(PAGE.format("Old"), encoding="utf-8")
        self.promote(self.pin())
        built = contents(self.work / "built")
        own = {"_site/index.html", "_site/llms.txt", "_site/robots.txt", "_site/sitemap.xml"}
        self.assertEqual(set(built), own | {"_site/docs/sample/index.html", "_site/docs/sample/llms.txt"})
        page = PAGE.format("Guides of 0.3.0")
        self.assertEqual(built["_site/docs/sample/index.html"], check_docs.with_policy(page, check_docs.policy(page)).encode())

    def test_the_indexes_follow_the_release_of_the_docs(self) -> None:
        guides = [{"title": "Start", "path": "docs/index.md"}, {"title": "Security", "path": "SECURITY.md"}]
        self.promote({**self.pin(), "release_tag": "v0.4.0", "guides": guides})
        root = (self.site / "llms.txt").read_text(encoding="utf-8")
        own = (self.site / "docs/sample/llms.txt").read_text(encoding="utf-8")
        for index in (root, own):
            self.assertIn("# Sample v0.3.0\n", index)
            self.assertIn("- [Start](/docs/sample/)", index)
            self.assertIn("/example/sample/refs/tags/v0.3.0/SECURITY.md", index)
            self.assertNotIn("v0.4.0", index)

    def test_the_sitemap_lists_the_docs_only_once_they_are_in_the_site_and_may_be_indexed(self) -> None:
        home, docs = (f"<loc>https://example.org/{path}</loc>" for path in ("", "docs/sample/"))
        sitemap = self.site / "sitemap.xml"
        build.write_sitemap(self.site, "/", "https://example.org")
        before = sitemap.read_text(encoding="utf-8")
        self.promote(self.fallback())
        self.assertEqual((sitemap.read_text(encoding="utf-8"), home in before, docs in before), (before, True, False))
        self.promote(self.pin())
        listed = sitemap.read_text(encoding="utf-8")
        self.assertEqual((listed.count("<loc>"), home in listed, docs in listed), (2, True, True))
        (self.src / "pages/index.html").write_text(PAGE.format("Home").replace("<head>", f"<head>{build.NOINDEX}"), encoding="utf-8")
        for base in ("/", "/preview/"):
            self.promote(self.pin(), base=base, noindex=base == "/")
            self.assertNotIn("<loc>", sitemap.read_text(encoding="utf-8"))

    def test_a_pin_with_a_fallback_that_does_not_answer_changes_nothing(self) -> None:
        project = {**self.pin(), **self.fallback()}
        self.promote(project)
        self.answers["/example/sample/tree/v0.3.0/docs"] = (404, "")
        self.refuse_promotion("^sample: docs_fallback: .*answers 404", project)

    def test_a_site_under_the_published_folder_takes_the_docs(self) -> None:
        self.site = self.site / "preview"
        self.site.mkdir()
        (self.site / "index.html").write_text(PAGE.format("Home"), encoding="utf-8")
        with mock.patch.object(stage_docs, "ROOT", self.work / "built"):
            self.assertEqual(self.promote(self.pin()), ["sample"])
        self.assertIn("_site/preview/docs/sample/index.html", contents(self.work / "built"))
        self.assertNotIn("_site/docs/sample/index.html", contents(self.work / "built"))

    def test_a_failure_leaves_the_site_as_it_was(self) -> None:
        self.promote(self.pin())
        second = self.commit("Guides of 0.4.0")
        self.git("tag", "v0.4.0")
        self.refuse_promotion("^second: .*answers 404", self.pin(), self.pin("v0.4.0", second, "second"))
        self.publish("v0.4.0")
        self.refuse_promotion("^sample: .*is on commit", self.pin("v0.4.0"))
        good = self.pin("v0.4.0", second)
        with mock.patch(f"{__name__}.render", side_effect=build.BuildError("does not build")):
            self.refuse_promotion("^sample: does not build", good)
        with mock.patch(f"{__name__}.render", side_effect=lambda *call: call[-1].mkdir(parents=True)):
            self.refuse_promotion("^sample: .*no index.html", good)
        with mock.patch(f"{__name__}.PAGE", PAGE.replace("<h1>", '<a href="gone/">Gone</a><h1>')):
            self.refuse_promotion("docs/sample/index.html: .*gone/", good)
        rename = Path.rename
        with mock.patch.object(Path, "rename", lambda path, to: self.fail_once(path) or rename(path, to)), self.assertRaises(OSError):
            self.promote(good)
        self.assertIn(b"0.3.0", contents(self.work / "built")["_site/docs/sample/index.html"])
        self.site = self.work / "nothing"
        with self.assertRaisesRegex(build.BuildError, "no built site"):
            self.promote(good)

    def fail_once(self, path: Path) -> None:
        if path.name == "site":
            raise OSError("the disk is full")

    def test_only_a_published_release_and_an_edited_pin_change_the_docs(self) -> None:
        self.promote(self.pin())
        first = contents(self.site)
        second = self.commit("Guides of 0.4.0")
        candidate = self.pin("v0.4.0", second)
        steps = (
            ("answers 404", lambda: None),
            ("answers 404", lambda: (self.git("tag", "v0.4.0-dry-run.1"), self.publish("v0.4.0-dry-run.1", prerelease=True))),
            ("draft", lambda: self.publish("v0.4.0", draft=True)),
            ("prerelease", lambda: (self.git("tag", "v0.4.0"), self.publish("v0.4.0", prerelease=True))),
            ("immutable", lambda: self.publish("v0.4.0", immutable=False)),
        )
        for message, step in steps:
            step()
            self.refuse_promotion(message, candidate)
            self.promote(self.pin())
            self.assertEqual(contents(self.site), first)
        self.publish("v0.4.0")
        self.refuse_promotion("is on commit", self.pin("v0.4.0", self.commit("Guides of 0.5.0")))
        self.promote(self.pin())
        self.assertEqual(contents(self.site), first)
        self.promote(candidate)
        self.assertIn(b"Guides of 0.4.0", contents(self.site)["docs/sample/index.html"])
        self.promote(self.pin())
        self.assertEqual(contents(self.site), first)

    def test_a_site_without_the_pin_is_built_while_the_source_is_away(self) -> None:
        self.promote(self.pin())
        self.repository.rename(self.work / "gone")
        self.refuse_promotion("^sample: .*git ls-remote", self.pin())
        self.answers.clear()
        self.refuse_promotion("^sample: .*answers 404", self.pin())
        self.refuse("answers 404", self.fallback())
        self.asked.clear()
        project = self.fallback()
        shutil.rmtree(self.site / "docs")
        self.assertEqual(self.promote(project), [])
        self.assertEqual((set(contents(self.site)), self.asked), ({"index.html", "llms.txt", "robots.txt", "sitemap.xml"}, []))

    def test_the_deploy_promotes_before_it_uploads(self) -> None:
        workflow = (ROOT / ".github/workflows/deploy.yml").read_text(encoding="utf-8")
        steps = ["scripts/check_release.py --guides --unavailable", "scripts/build.py --noindex --unavailable", "scripts/promote_docs.py --noindex --unavailable", "actions/upload-pages-artifact", "needs: build", "actions/deploy-pages"]
        self.assertEqual(sorted(steps, key=workflow.index), steps)
        self.assertNotIn("continue-on-error", workflow)

    def test_recovery_that_moves_the_release_tag_checks_the_guides(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        recovery = readme.split("## When a release or its repository goes away\n")[1].split("\n## ")[0]
        update = "[Moving a project to a new release](#moving-a-project-to-a-new-release)"
        steps = [text for text in re.split(r"\n(?=\n|\d\. )", recovery) if "set `release_tag`" in " ".join(text.split())]
        self.assertEqual([update in " ".join(step.split()) for step in steps], [True, True])

    def test_a_new_release_tag_does_not_by_itself_move_the_docs_pin(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        update = readme.split("## Moving a project to a new release\n")[1].split("\n## ")[0]
        step = " ".join(update.split("\n4. ")[1].split("\n5. ")[0].split())
        self.assertIn("only to a release that is approved for them and passes the pin's checks", step)
        self.assertIn("leave `docs_tag` and `docs_commit` as they are", step)
        self.assertIn("`release_tag` still moves", step)
        self.assertIn("`docs_fallback` is set as step 3 says", step)

    def test_the_fallback_moves_only_to_a_release_that_passes_its_own_checks(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        update = readme.split("## Moving a project to a new release\n")[1].split("\n## ")[0]
        step = " ".join(update.split("\n3. ")[1].split("\n4. ")[0].split())
        self.assertIn("only if the release passes the fallback's checks: published, immutable, not a pre-release", step)
        self.assertIn("answers `200` to a signed-out visitor, without a redirect", step)
        self.assertIn("Otherwise remove the key", step)
