# Public docs: guide for agents

The site docs.scrapebadger.com, built by [Mintlify](https://mintlify.com): MDX pages with YAML frontmatter,
navigation in `docs.json`. **Merging to `main` publishes.**

- `mint dev` shows the site locally; `mint broken-links` checks the links.
- Write a page only for what is live, and describe what a customer sees, not how it works inside.
- Prices come from the API document and the credit-cost check; do not type them from memory.

## Style

- Use active voice and second person ("you")
- Keep sentences concise — one idea per sentence
- Use sentence case for headings
- Bold for UI elements: Click **Settings**
- Code formatting for file names, commands, paths, and code references

## API reference

- After an endpoint or a parameter was added to the API, run `python3 scripts/spec_docs.py`. It reads the live OpenAPI document and writes the missing entries of `openapi-<api>.json`, the missing pages and their places in `docs.json`. Then improve the new pages: say what the response holds and what a request costs.
- Before a change is live, pass the document as a file: `--spec <file>`.
- A page binds to its operation with `openapi: "GET /v1/..."`. Don't repeat the parameters in its text: they come from the openapi file.
- `python3 scripts/spec_docs.py --check` runs on every pull request. Operations without a page of their own are listed in `LEFT_OUT` of that script, with the reason.
