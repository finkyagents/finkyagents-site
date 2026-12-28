import base64
import json
import os
import re
import tomllib
from unittest import mock

import test_release
import track_releases
from test_release import ROOT, build, check_release

OPENED = "https://example.org/pull/7"
BRANCHES = "git/matching-refs/heads/release-update/sample/"
MANIFEST = "/_apis/public/gallery/publisher/example/extension/sample/latest/assetbyname/Microsoft.VisualStudio.Code.Manifest"
LATEST = "/repos/example/sample/releases/latest"
GUIDES = 'guides = [{ title = "Guides", path = "docs/index.md" }, { title = "In short", path = "README.md#in-short" }]'


class UpdatesTest(test_release.ReleaseTest):
    def setUp(self) -> None:
        super().setUp()
        self.commit("# Sample\n\n## In short\n", "README.md")
        self.source = check_release.Source(**{**vars(self.source), "marketplace": self.address})
        self.first = self.commit("# Guides\n")
        self.git("tag", "--force", "v0.3.0")
        self.latest("v0.3.0")
        self.market("0.3.0")
        keys = "".join(f'{key} = "{value}"  # kept\n' for key, value in {**self.fallback(), **self.pin()}.items())
        self.write(f"# The projects.\n\n[[project]]\n{keys}{GUIDES}\n")
        (self.src / "pages/sample").mkdir()
        page = "https://marketplace.visualstudio.com/items?itemName=example.sample needs VS Code 1.90 or later"
        (self.src / "pages/sample/index.html").write_text(page, encoding="utf-8")
        # What the site's repository answers, the changes it was asked for, and the one it refuses.
        self.found: dict[str, object] = {"contents/projects.toml?ref=base": {"sha": "blob"}}
        self.sent, self.refused = [], ""
        self.enterContext(mock.patch.object(track_releases, "github", self.github))
        self.enterContext(mock.patch.dict(os.environ, {"GITHUB_SHA": "base", "GITHUB_OUTPUT": str(self.work / "output")}))

    def github(self, method: str, path: str, **fields: object) -> object:
        if method == "GET":
            return self.found.get(path, [])
        self.sent.append({"request": f"{method} {path}", **fields})
        if path == self.refused:
            raise build.BuildError("not permitted")
        return {"html_url": OPENED}

    def write(self, text: str) -> None:
        self.text = text
        (self.work / "projects.toml").write_text(text, encoding="utf-8")

    def market(self, version: str, engine: str = "^1.90.0", preview: bool = True) -> None:
        self.answers[MANIFEST] = (200, json.dumps({"version": version, "engines": {"vscode": engine}, "preview": preview}))

    def latest(self, tag: str) -> None:
        self.answers[LATEST] = (200, f'{{"tag_name": "{tag}"}}')

    def pulls(self, tag: str, *states: str) -> None:
        found = [{"state": state, "html_url": "https://example.org/pull/6"} for state in states]
        self.found[f"pulls?state=all&head={{owner}}:release-update/sample/{tag}"] = found

    def release(self, tag: str = "v0.4.0", text: str | None = "# Guides\n\nMore.\n") -> str:
        commit = self.commit(text)
        self.git("tag", tag)
        self.publish(tag)
        self.latest(tag)
        return commit

    def update(self, flag: str = "", writes: int = 0) -> str:
        """Run it, and return its notes once the flags and the number of writes are as given."""
        self.sent.clear()
        flags, notes = track_releases.run(self.work / "projects.toml", self.src, self.source, opens=True)
        self.assertRegex("\n".join(flags), f"(?s)^sample: .*{flag}" if flag else "^$")
        self.assertEqual(len(self.sent), writes)
        return "\n".join(notes)

    def test_a_newer_release_is_proposed_with_what_a_reviewer_compares(self) -> None:
        self.commit("See the guides.\n", "docs/new.md")
        second = self.release()
        # The other project's repository is away, and its entry has the same lines.
        text, other = self.text, self.text.replace("sample", "other")
        self.write(other + text)
        with self.assertRaisesRegex(AssertionError, "other: "):
            self.update()
        (ref, file, pull), branch = self.sent, "release-update/sample/v0.4.0"
        self.assertEqual(ref, {"request": "POST git/refs", "ref": f"refs/heads/{branch}", "sha": "base"})
        self.assertEqual((file["branch"], file["sha"], pull["head"], pull["base"]), (branch, "blob", branch, "main"))
        self.assertEqual(base64.b64decode(file["content"]).decode(), other + text.replace("v0.3.0", "v0.4.0").replace(self.first, second))
        for shown in (f"| `docs_commit` | `{self.first}` | `{second}` |", "| `release_tag` | `v0.3.0` | `v0.4.0` |", "tree/v0.4.0/docs` |",
                      f"/compare/{self.first}...{second}", "M\tdocs/index.md\nA\tdocs/new.md", "serves '0.3.0', not v0.4.0"):
            self.assertIn(shown, pull["body"])

    def test_a_project_has_one_pull_request_and_a_release_is_proposed_once(self) -> None:
        self.release()
        self.refused = "pulls"
        self.update("not permitted", writes=3)
        self.refused = ""
        # What the refused run left behind is used again.
        self.found[BRANCHES] = [{"ref": "refs/heads/release-update/sample/v0.4.0"}]
        self.assertIn(f"opened {OPENED}", self.update(writes=3))
        self.assertEqual(self.sent[0], {"request": "PATCH git/refs/heads/release-update/sample/v0.4.0", "sha": "base", "force": True})
        for state in ("open", "closed"):
            self.pulls("v0.4.0", state)
            self.assertIn(f"pull/6, for v0.4.0, is {state}", self.update())
        self.release("v0.5.0", "# Guides\n\nMore still.\n")
        self.update(writes=3)
        self.pulls("v0.4.0", "open")
        self.assertIn("v0.5.0 is not proposed", self.update())

    def test_what_is_not_a_newer_release_is_ignored(self) -> None:
        self.release("v0.2.9", "# Guides of main\n")
        self.assertEqual(self.update(), "")
        self.git("tag", "v0.4.0")
        self.publish("v0.4.0", draft=True)
        self.publish("v0.5.0-dry-run.1", prerelease=True)
        self.latest("v0.3.0")
        self.assertEqual(self.update(), "")

    def test_a_newer_release_that_fails_a_check_is_flagged_and_not_proposed(self) -> None:
        self.release()
        for state in ({"draft": True}, {"prerelease": True}, {"immutable": False}):
            self.publish("v0.4.0", **state)
            self.update(f"v0.4.0 has {next(iter(state))}")
        self.publish("v0.4.0")
        self.answers["/example/sample/tree/v0.4.0/docs"] = (404, "")
        self.update("docs_fallback: .*answers 404")
        self.latest("v0.5.0-dry-run.1")
        self.update("no plain version")
        self.release("v0.7.0", None)
        self.update("no docs/index.md")
        for status, body, message in ((403, "{}", "answers 403.*limit"), (200, "<html>", "newer release")):
            self.answers[LATEST] = (status, body)
            self.update(message)

    def test_what_no_longer_fits_the_release_shown_is_flagged(self) -> None:
        for manifest, message in ((["0.2.0"], "serves '0.2.0', not v0.3.0"), (["0.3.0", "^1.95.0"], "VS Code .*1[.]95[.]0.*says 1[.]90"), (["0.3.0", "^1.90.1"], "1[.]90[.]1.*says 1[.]90"), (["0.3.0", "^1.90.0", False], "the status is")):
            self.market(*manifest)
            self.update(message)
        self.market("0.3.0")
        self.answers["/example/sample/tree/v0.3.0/docs"] = (404, "")
        self.update("docs_fallback: .*answers 404")
        self.write(re.sub("(?m)^docs_.*\n", "", self.text))
        self.update()
        del self.answers["/repos/example/sample/releases/tags/v0.3.0"]
        self.update("answers 404")

    def test_a_withdrawn_release_or_stale_wording_does_not_keep_the_next_release_back(self) -> None:
        self.write(re.sub("(?m)^docs_.*\n", "", self.text))
        self.commit(None, "README.md")
        self.release(text="# Handbook\n")
        self.git("tag", "--delete", "v0.3.0")
        self.update("no tag v0.3.0", writes=3)
        for shown in ("docs/index.md has no heading 'Guides'", "README.md is not in v0.4.0", "cannot be compared"):
            self.assertIn(shown, self.sent[-1]["body"])
        self.assertIn(b'title = "Guides"', base64.b64decode(self.sent[1]["content"]))

    def test_the_release_shown_is_still_checked_while_a_newer_one_waits(self) -> None:
        self.release()
        self.market("0.4.0")
        self.update("serves '0.4.0', not v0.3.0", writes=3)
        self.pulls("v0.4.0", "closed")
        self.assertIn("is closed", self.update("serves '0.4.0', not v0.3.0"))

    def test_a_listed_section_is_looked_up_by_its_fragment(self) -> None:
        self.commit("# Sample\n\n```sh\n# In short\n```\n\n## In short\n\n## In short\n", "README.md")
        self.git("tag", "--force", "v0.3.0")
        text = self.text.replace(self.first, self.git("rev-parse", "HEAD"))
        for fragment in ("in-short", "in-short-1"):
            self.write(text.replace("#in-short", f"#{fragment}"))
            self.update()
        for fragment in ("short", "sample"):
            self.write(text.replace("#in-short", f"#{fragment}"))
            self.update(f"README.md#{fragment} has no heading 'In short'")

    def test_fences_and_numbered_fragments_are_read_as_github_reads_them(self) -> None:
        samples = "````md\n## In short\n````\n\n`````\n````\n## In short\n`````\n\n~~~~\n~~~\n## In short\n~~~~\n\n```a``` is code in a line.\n\n"
        self.commit(f"# Sample\n\n{samples}## In short\n\n## In short\n\n## In short-1\n\n```\n## Unclosed\n", "README.md")
        self.git("tag", "--force", "v0.3.0")
        text = self.text.replace(self.first, self.git("rev-parse", "HEAD"))
        for title, fragment in (("In short", "in-short"), ("In short", "in-short-1"), ("In short-1", "in-short-1-1")):
            self.write(text.replace('"In short"', f'"{title}"').replace("#in-short", f"#{fragment}"))
            self.update()
        for title, fragment in (("In short", "in-short-2"), ("In short-1", "in-short-1"), ("Unclosed", "unclosed")):
            self.write(text.replace('"In short"', f'"{title}"').replace("#in-short", f"#{fragment}"))
            self.update(f"README.md#{fragment} has no heading '{title}'")

    def test_two_spellings_of_one_vs_code_requirement_are_the_same(self) -> None:
        for engine in ("^1.90.x", ">=1.90.x", " >=1.90.0\n", ">=1.90.00", "^01.090.0"):
            self.market("0.3.0", engine)
            self.update()
        for engine in ("1.90.x", ">=1.x.x", "^1.90.1"):
            self.market("0.3.0", engine)
            self.update("the page says 1[.]90")

    def test_a_string_over_several_lines_is_moved_whole(self) -> None:
        self.release()
        for quote in ('"""', "'''"):
            text = self.text
            self.write(text.replace('release_tag = "v0.3.0"', f"release_tag = {quote}\nv0.3.0{quote}"))
            self.update(writes=3)
            content = base64.b64decode(self.sent[1]["content"]).decode()
            self.assertEqual(tomllib.loads(content)["project"][0]["release_tag"], "v0.4.0")
            self.assertIn(f"release_tag = {quote}\nv0.4.0{quote}", content)
            self.write(text)

    def test_an_edit_that_would_change_anything_else_is_not_proposed(self) -> None:
        second = self.release()
        # A line of a string that looks like the assignment, while the assignment itself is in an inline form.
        summary = 'note = """\nrelease_tag = "v0.3.0"\n"""\n'
        self.write(self.text.replace('release_tag = "v0.3.0"  # kept\n', f'"release\\u005ftag" = "v0.3.0"\n{summary}'))
        self.assertIn(second, self.update("could not be proposed: .*projects.toml"))

    def test_any_way_of_writing_a_string_is_moved_as_it_was_written(self) -> None:
        second = self.release()
        text = self.text
        for old, new in (('release_tag = "v0.3.0"', "release_tag='v0.3.0'"), ('docs_tag = "v0.3.0"', '  "docs_tag"  =  "v0.3.0"'),
                         (f'docs_commit = "{self.first}"', f'docs_commit = """{self.first}"""')):  # fmt: skip
            text = text.replace(old, new)
        self.write(text)
        self.update(writes=3)
        self.assertEqual(base64.b64decode(self.sent[1]["content"]).decode(), text.replace("v0.3.0", "v0.4.0").replace(self.first, second))

    def test_a_value_that_is_not_equal_to_itself_does_not_refuse_the_edit(self) -> None:
        self.release()
        self.write("threshold = nan\nlimits = [-nan, inf]\n" + self.text)
        self.update(writes=3)
        content = base64.b64decode(self.sent[1]["content"]).decode()
        self.assertIn("threshold = nan\nlimits = [-nan, inf]\n", content)
        self.assertEqual(tomllib.loads(content)["project"][0]["release_tag"], "v0.4.0")

    def test_an_answer_that_is_no_object_keeps_no_other_project_back(self) -> None:
        self.release()
        self.write(self.text.replace("sample", "other") + self.text)
        self.answers["/repos/example/other/releases/latest"] = (200, "[]")
        for answer in ("[]", "null", '"0.3.0"'):
            self.answers[MANIFEST] = (200, answer)
            self.sent.clear()
            flags = "\n".join(track_releases.run(self.work / "projects.toml", self.src, self.source, opens=True)[0])
            self.assertRegex(flags, "other: newer release: .*not a release")
            self.assertRegex(flags, "sample: Marketplace: .*not a manifest")
            self.assertEqual(len(self.sent), 3)

    def test_a_report_changes_nothing_and_tells_the_next_job(self) -> None:
        with mock.patch.multiple(track_releases, ROOT=self.work, GITHUB=self.source), mock.patch("builtins.print") as printed:
            self.assertEqual(track_releases.main([]), 0)
            (self.work / ".github").symlink_to(ROOT / ".github")
            self.release()
            del self.answers["/repos/example/sample/releases/tags/v0.3.0"]
            self.assertEqual(track_releases.main([]), 1)
        self.assertEqual(((self.work / "output").read_text(encoding="utf-8"), self.sent), ("newer=false\nnewer=true\n", []))
        self.assertIn("answers 404", printed.call_args[0][0])

    def test_only_the_job_that_opens_a_pull_request_can_write(self) -> None:
        workflow = re.sub(" *#.*", "", (ROOT / ".github/workflows/release-updates.yml").read_text(encoding="utf-8"))
        start, propose = workflow.split("\n  propose:\n")
        self.assertEqual(re.findall(r"(?m)^  (\w+):", start.split("permissions: {}")[0]), ["schedule", "workflow_dispatch"])
        self.assertEqual(re.findall(r"[\w-]+: write", start), [])
        self.assertEqual(re.findall(r"[\w-]+: write", propose), ["contents: write", "pull-requests: write"])
        self.assertNotIn("secrets.", workflow)
        for condition in ("vars.RELEASE_UPDATES == 'on'", "needs.check.outputs.newer == 'true'", "github.ref == 'refs/heads/main'"):
            self.assertIn(condition, propose)
