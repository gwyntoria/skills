# Check Markdown references and images

Apply the relevant checks when editing Markdown notes that cite external sources or embed images.

## Source citations

- Cite external sources with numeric footnote markers such as `[^1]`. Assign numbers in order of first citation and reuse the same number each time you cite that source. Skip markers shown as literal examples in code spans or fenced code blocks.
- End a note that cites sources with `## References`. Write standalone footnote definitions in citation order, each on its own line starting with its label and colon, such as `[^1]:`. Give each entry the author, linked title, and year. Add a short description if it helps identify what the source supports.
- Check the whole note when renumbering. Update named markers, repeated citations, and reference entries together. Confirm that every cited number has exactly one matching entry. Recover missing source details from available evidence and report any citation that remains unresolved.

```markdown
The survey covers 40 sites.[^1] A follow-up compares four of them.[^2]
The survey also publishes its sampling method.[^1]

## References

[^1]: Lee, [Site survey](https://example.org/survey), 2024.
[^2]: Chen, [Follow-up study](https://example.org/follow-up), 2025.
```

## Note images

- Store note images at `./assets/<note-stem>/<image-name>.png`, where `<note-stem>` is the note's filename without `.md`. For `docs/field-notes.md`, `![Survey map](./assets/field-notes/map.png)` points to `docs/assets/field-notes/map.png`.
- Resolve each image path from the note's directory. If the image uses a Markdown reference label, check the destination in its definition. Confirm that the file exists at the expected path and that its name and case match the link.
- When moving an image to fix its path, search for links to its old location, update affected links, and verify the new paths from each linking note's directory.
