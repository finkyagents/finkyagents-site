# First task

Body text with a [link](#code), `inline code`, **strong** and *emphasised* words.

## Lists

1. The first step.
2. The second step:
    - a point
    - another point
3. The last step.

## Table

| Setting | Type | Default | What it does |
|---|---|---|---|
| `sample.first` | string | `"a-long-default-value-that-does-not-wrap"` | Sample text for a column that is wider than a narrow screen |
| `sample.second` | number | `4` | Sample text |

## Code

```python
def sample(count: int = 3) -> str:
    # A comment.
    return "sample " * count
```

```sh
echo "a long line that is wider than a narrow screen, so that its block has to scroll sideways" | tee sample.txt
```

## Image

![Two blue bars, one above the other](../images/sample.png)

![An image from another host, which the page does not load](https://example.com/remote.png)

## Admonitions

!!! note
    Sample note.

!!! tip
    Sample tip.

!!! warning
    Sample warning with a [link](index.md) and `code`.

!!! danger "A title of its own"
    Sample danger.

### A third-level heading

Text under it.

#### A fourth-level heading

> A quotation.
