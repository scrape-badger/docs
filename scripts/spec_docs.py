#!/usr/bin/env python3
"""Keep the API reference in step with the API's OpenAPI document.

    python3 scripts/spec_docs.py                 add what the live document has and the docs lack
    python3 scripts/spec_docs.py --check         offline: every operation has a page, every page an operation
    python3 scripts/spec_docs.py --check --spec  the docs against the live document

``--spec`` takes a file or a URL; without a value it is the live document, which leaves out hidden
operations.

An operation gets an entry in its API's openapi-<api>.json, a page and a place in docs.json. In an
entry that exists, only the set of parameters follows the document: the texts and response schemas
here are often better, so they stay. A page is written once and is then yours to edit. What is
removed or hidden in the API is taken off by sync_endpoint_lifecycle.py.
"""

import argparse
import copy
import json
import re
import sys
from collections import Counter
from itertools import takewhile
from pathlib import Path
from urllib.request import urlopen

from sync_endpoint_lifecycle import DECLARATION, dump, identity, operations

ROOT = Path(__file__).resolve().parent.parent
LIVE = "https://scrapebadger.com/v1/openapi.json"

# Operations without a page of their own, and why.
LEFT_OUT = {
    r"\w+ /v1/([\w-]+/)?health": "status checks",
    r"POST /v1/[\w-]+/(ask|brand-visibility)": "on the page of the GET form",
    r"GET /v1/facebook/search/\w+": "temporarily unavailable; on the Search Facebook page",
    r"GET /v1/web/unblock/{job_id}": "a step of a scrape; on the Scrape page",
    r"POST /v1/public/agent/.+": "sign-up for agents; in ai-agents.mdx",
    r"GET /v1/results/{result_id}": "removed; always 410",
}

HEADER = {
    "openapi": "3.1.0",
    "info": {"title": "", "version": "1.0.0"},
    "servers": [{"url": "https://scrapebadger.com"}],
    "security": [{"ApiKeyAuth": []}],
    "paths": {},
    "components": {
        "securitySchemes": {"ApiKeyAuth": {"type": "apiKey", "in": "header", "name": "X-API-Key"}},
        "schemas": {},
    },
}


def left_out(method, path):
    return any(re.fullmatch(rule, f"{method.upper()} {path}") for rule in LEFT_OUT)


def read_pages():
    """{operation: (page file, whether it reads its operation from an openapi file)}"""
    pages = {}
    for file in sorted(ROOT.rglob("*.mdx")):
        if match := DECLARATION.search(file.read_text(encoding="utf-8")):
            pages[identity(match[1], match[2])] = (file, match[0].startswith("openapi:"))
    return pages


def read_files():
    return {file: json.loads(file.read_bytes()) for file in sorted(ROOT.glob("openapi-*.json"))}


def merged(files):
    """The operations of ``files`` as one document: what the docs can be checked against offline."""
    document = {"paths": {}, "components": {"schemas": {}}}
    for content in files.values():
        for path, item in content["paths"].items():
            document["paths"].setdefault(path, {}).update(item)
        document["components"]["schemas"].update(content["components"].get("schemas", {}))
    return document


def is_async(parameter):
    """The async parameters, the same on every operation, are described in long-running-requests."""
    return parameter.get("x-scrapebadger-async", False)


def entry(operation):
    """``operation`` as a new entry of an openapi file."""
    new = copy.deepcopy(operation)
    new.pop("security", None)
    new["parameters"] = [p for p in new.get("parameters", []) if not is_async(p)]
    new["responses"].pop("202", None)
    return json.loads(json.dumps(new).replace("``", "`"))


def sync_parameters(old, operation):
    """Add the parameters ``old`` lacks and drop those the operation no longer has."""

    def key(parameter):
        return parameter["name"], parameter["in"]

    wanted = {key(p) for p in operation.get("parameters", [])}
    kept = [p for p in old.get("parameters", []) if key(p) in wanted]
    have = {key(p) for p in kept}
    kept += [p for p in entry(operation)["parameters"] if key(p) not in have]
    if kept != old.get("parameters", []):
        old["parameters"] = kept


def add_schemas(content, spec, value):
    """Copy the schemas ``value`` refers to, and theirs, into ``content``."""
    schemas = content["components"].setdefault("schemas", {})
    for name in re.findall(r'"#/components/schemas/([^"]+)"', json.dumps(value)):
        if name not in schemas:
            schemas[name] = spec["components"]["schemas"][name]
            add_schemas(content, spec, schemas[name])


def page_text(method, path, operation):
    title = operation["summary"].split(" (")[0]
    about = re.split(r"\n\n|(?<=[.:]) ", entry(operation).get("description") or title + ".")[0]
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    fields = {"title": title, "openapi": f"{method.upper()} {path}", "description": about.replace("\n", " ")}
    lines = [f"{key}: {json.dumps(text, ensure_ascii=False)}" for key, text in fields.items()]
    return slug, "\n".join(["---", *lines, "---", ""])


def add_to_navigation(site, api, name, path, page, paths_of):
    """Put ``page`` after the last page of the API whose path starts most like ``path``."""

    def alike(other):
        pairs = zip(path.split("/"), paths_of[other].split("/"))
        return len(list(takewhile(lambda pair: pair[0] == pair[1], pairs)))

    tabs = site["navigation"]["tabs"]
    near = [
        (alike(other), group["pages"], other)
        for tab in tabs
        for group in tab["groups"]
        for other in group["pages"]
        if other in paths_of
    ]
    best = max((score for score, _, _ in near), default=0)
    if best > 2:  # more than "/v1"
        siblings, after = [(siblings, other) for score, siblings, other in near if score == best][-1]
        siblings.insert(siblings.index(after) + 1, page)
        return
    overview = f"{api}/overview"
    tab = next((t for t in tabs if any(overview in g["pages"] for g in t["groups"])), None)
    if tab is None:
        tab = {"tab": name, "groups": []}
        tabs.append(tab)
    tab["groups"].append({"group": "Endpoints", "pages": [page]})


def outputs(spec, files, pages):
    """{file: content} of everything the docs should hold for ``spec``."""
    site = json.loads((ROOT / "docs.json").read_bytes())
    file_of = {
        path.split("/")[2]: f for f, c in files.items() for path in c["paths"] if path.startswith("/v1/")
    }
    folders = Counter()
    paths_of = {}
    for (_, path), (file, _) in pages.items():
        folders[path.split("/")[2], file.parent] += 1
        paths_of[str(file.relative_to(ROOT).with_suffix(""))] = path
    out = {}
    for path, _, method, operation in operations(spec):
        if not path.startswith("/v1/") or left_out(method, path):
            continue
        api = path.split("/")[2]
        page, from_file = pages.get(identity(method, path), (None, True))
        content = files.get(file_of.get(api), {"paths": {}})
        old = content["paths"].get(path, {}).get(method)
        if old is not None:
            sync_parameters(old, operation)
        elif from_file:
            if api not in file_of:
                file_of[api] = ROOT / f"openapi-{api}.json"
                files[file_of[api]] = content = copy.deepcopy(HEADER)
                content["info"]["title"] = f"ScrapeBadger {operation['tags'][0]} API"
                site["api"]["openapi"].append(file_of[api].name)
            content["paths"].setdefault(path, {})[method] = new = entry(operation)
            add_schemas(content, spec, new)
        if page is None:
            folder = max((f for a, f in folders if a == api), key=lambda f: folders[api, f], default=None)
            slug, text = page_text(method, path, operation)
            page = (folder or ROOT / "api-reference/endpoint" / api) / f"{slug}.mdx"
            if page.exists() or page in out:
                sys.exit(
                    f"{method.upper()} {path}: {page} is taken by another operation. Write its page by hand."
                )
            out[page] = text.encode()
            name = str(page.relative_to(ROOT).with_suffix(""))
            add_to_navigation(site, api, operation["tags"][0], normal(path), name, paths_of)
            paths_of[name] = normal(path)
    out |= {file: dump(content) for file, content in files.items()}
    out[ROOT / "docs.json"] = dump(site)
    return out


def normal(path):
    return identity("get", path)[1]


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--spec", nargs="?", const=LIVE)
    options = parser.parse_args()

    files, pages = read_files(), read_pages()
    source = options.spec or (None if options.check else LIVE)
    if source is None:
        spec = merged(files)
    elif source.startswith("http"):
        with urlopen(source, timeout=60) as response:
            spec = json.load(response)
    else:
        spec = json.loads(Path(source).read_bytes())
    known = {identity(method, path) for path, _, method, _ in operations(spec)}
    orphans = [
        f"{page.relative_to(ROOT)}: {' '.join(operation)} is in no openapi-*.json"
        for operation, (page, from_file) in pages.items()
        if from_file and operation not in known
    ]
    behind = {f: c for f, c in outputs(spec, files, pages).items() if not f.exists() or f.read_bytes() != c}
    if not options.check:
        for file, content in behind.items():
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content)
            print("wrote", file.relative_to(ROOT))
        return 0
    problems = orphans + [f"{f.relative_to(ROOT)}: {'behind' if f.exists() else 'missing'}" for f in behind]
    if problems:
        print("\n".join(problems))
        print("\nThe API reference does not match the API. Run: python3 scripts/spec_docs.py")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
