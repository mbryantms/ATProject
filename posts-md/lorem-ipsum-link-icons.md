A lecture, a paper, and a dataset can all have the same title. Put them side by side and watch what happens to the links. [Watch on YouTube](https://www.youtube.com/), [read on arXiv](https://arxiv.org/), or [explore Zenodo](https://zenodo.org/). The small mark after each link gives you a clue about where it leads.

## One address, three treatments

Consider a book in the [Internet Archive](https://archive.org/details/texts). Sometimes the archive is the point. Sometimes the book is. And sometimes the same link appears often enough that another icon would get in the way.

- [Internet Archive](https://archive.org/details/texts) uses the site's own mark.
- [Books and texts](https://archive.org/details/texts){link-icon="book-open"} emphasizes the collection's contents.
- [Browse the collection](https://archive.org/details/texts){.icon-not} leaves the words alone.

All three open the same address. Compare the endings of these three lines.

```markdown
[Internet Archive](https://archive.org/details/texts)
[Books and texts](https://archive.org/details/texts){link-icon="book-open"}
[Browse the collection](https://archive.org/details/texts){.icon-not}
```

## What the icon tells you

### A destination

A research trail might begin in [Google Scholar](https://scholar.google.com/), lead to an author on [ORCID](https://orcid.org/), and end with code on [GitHub](https://github.com/). Each site has its own mark. Even within a single domain, [Google Maps](https://www.google.com/maps) and [Google Drive](https://drive.google.com/) have different jobs and different icons.

### A subject

Compare [Nature](https://www.nature.com/) with [Science](https://www.science.org/), then [Reuters](https://www.reuters.com/) with [BBC News](https://www.bbc.com/news). The microscope groups research journals and the newspaper groups news outlets. A shared symbol describes the kind of destination. It says nothing about the reliability of a particular claim.

### A file

A direct link to the [PDF of *Attention Is All You Need*](https://arxiv.org/pdf/1706.03762.pdf) carries a file icon. The same paper's [abstract on arXiv](https://arxiv.org/abs/1706.03762) carries the site's mark. The renderer looks at the URL path, so a link ending in `.pdf` keeps its icon even when followed by a page number such as `#page=3`.

## The icon catalog

Try searching for `youtu.be`, `journal`, or `.csv`. Select a short name beside an example to copy its Markdown attribute. Paste it directly after the closing parenthesis of a link. Expand a longer list to see other domains or extensions that use the same icon.

::: {.link-icon-catalog}
:::

## Choosing an icon in Studio

Write a normal Markdown link first. If the automatic mark works, you're done. For an unfamiliar site, write a descriptive label even if no icon appears.

1. Place the cursor inside an inline link and open **Markdown help** with **Ctrl+/** or **Command+/**.
2. In **Link icons**, search for a name, domain, or extension. Press **Enter** to apply the selected icon.
3. Choose **Automatic** to restore the usual behavior or **No icon** to suppress it. Open **Preview** to check the surrounding line.

You can also start with selected words and choose **Markdown help → Link icons** to turn them into a link. Replace the URL placeholder with the destination.

For more examples of links alongside *italics*, **bold**, and `code`, see [Lorem Ipsum Inline Markup](/posts/lorem-ipsum-inline-markup/). For the distinction between a link and a formal source citation, see [Lorem Ipsum Citations](/posts/lorem-ipsum-citations/).

## Icon sources

The catalog combines Architextual's existing artwork with marks from [Simple Icons](https://simpleicons.org/) and symbols from [Lucide](https://lucide.dev/icons/). The site serves the images locally. See the [Simple Icons disclaimer](https://github.com/simple-icons/simple-icons/blob/develop/DISCLAIMER.md) and the [Lucide license](https://lucide.dev/license) for details.
