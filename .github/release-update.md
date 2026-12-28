## Why the change

{{ name }} has released {{ tag }}, and the site shows {{ old_tag }}.

## Special things to note

- Nothing here is approved yet. Merging deploys the site with this release.
- Only the keys below move. Bring the guides, the page and its pictures in line as the README says under
  "Moving a project to a new release".
{{ findings }}

## Change outline

| Key | From | To |
|---|---|---|
{{ keys }}

[Release {{ tag }}](https://github.com/{{ repository }}/releases/tag/{{ tag }}) is on commit `{{ commit }}`.
{{ comparison }}

## Acceptance checks

- [x] The release is published, immutable and not a pre-release, and its tag leads to that commit.
- [ ] The site's checks pass. They start once a maintainer approves the workflow run.
- [ ] The guides, the page and its pictures are read against the release.

## Findings not built

None.
