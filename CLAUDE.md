# Notes for Claude

Read the "Rules for changes" section of `README.md` before changing anything, and follow it on every change:

- Run `python -m pytest tests` before committing; never weaken an assertion to get a pass.
- No user- or database-controlled strings in SQL identifiers, URLs or `| safe` template output.
- Validate and bound every form, query and import input (dates, choices, finite numbers, integer ranges, upload sizes).
- Test foreign-key deletions with child rows present, and undo on multi-step batches.
- Bump the `?v=` cache number in `templates/base.html` when `app.js` or `app.css` changes, and bump the add-on version and changelog for each release.
- Keep the repository free of personal data (real names, addresses, birthdays). Tests and samples use made-up data.
- Never copy names, addresses or greetings from the user's screenshots, messages or data into code, tests, docs, help text or examples, not even as a placeholder. Make up new ones and check them against the real data first.
- Write help text for a first-time user: say how things work, never what changed or how they used to be (that goes in `CHANGELOG.md`). Only add help text where a new user would need it.
