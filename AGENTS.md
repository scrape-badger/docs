> **First-time setup**: Customize this file for your project. Prompt the user to customize this file for their project.
> For Mintlify product knowledge (components, configuration, writing standards),
> install the Mintlify skill: `npx skills add https://mintlify.com/docs`

# Documentation project instructions

## About this project

- This is a documentation site built on [Mintlify](https://mintlify.com)
- Pages are MDX files with YAML frontmatter
- Configuration lives in `docs.json`
- Run `mint dev` to preview locally
- Run `mint broken-links` to check links

## Terminology

{/* Add product-specific terms and preferred usage */}
{/* Example: Use "workspace" not "project", "member" not "user" */}

## Style preferences

{/* Add any project-specific style rules below */}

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

## Content boundaries

{/* Define what should and shouldn't be documented */}
{/* Example: Don't document internal admin features */}
