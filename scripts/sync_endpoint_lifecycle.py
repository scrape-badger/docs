"""Layer the live endpoint catalog onto the Mintlify source, reversibly.

People edit every file in the docs repository. This script only adds the catalog's layer on top
and can always take its own layer off again, so an editorial change to a file it manages is
never a conflict:

- What it ADDS is recognisable and is taken off first on every run: the warning block on a
  page, and ``x-availability``, the status prefix of the description and the ``deprecated``
  flag on an OpenAPI operation.
- What it REMOVES for a hidden operation is kept in ``.endpoint-lifecycle.json`` and put back
  first on every run: the page, the operation with the components and tags only it used, and
  the navigation entry. Whatever is still hidden is then removed again.

So a run is: put everything back, then apply the catalog. Two runs with the same catalog change
nothing.

Until 2026-11-30 the state file held a hash per managed file, and a run stopped on any file a
person had edited since ("Editorial change to managed file ...; reconcile explicitly"). Every
OpenAPI file is managed (each operation carries ``x-availability``), so the first docs edit to a
spec stopped the job for good: it failed on every run from 2026-11-14 until that was found. A
state file in that format is converted on the first run (``migrate``).
"""

import copy
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen

STATE = ".endpoint-lifecycle.json"
METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}

# Paths the product catalog does not carry. The account and the async-request endpoints are
# gateway plumbing that is never switched per product, so for them "absent from the catalog"
# means "not managed", not "hidden". Without this the two async pages
# (/v1/requests/{request_id} and its /callback) were deleted on every run.
# /v1/quote, /v1/feedback and /v1/batch are the same kind of endpoint.
UNMANAGED = ("/v1/account/", "/v1/requests/", "/v1/quote", "/v1/feedback", "/v1/batch")
UNMANAGED_APIS = {prefix.split("/")[2] for prefix in UNMANAGED}

LABELS = {
    "deprecated": "Deprecated — returns HTTP 410.",
    "temporarily_unavailable": "Temporarily unavailable — returns HTTP 423.",
}
DECLARATION = re.compile(
    r'^(?:openapi|api):\s*["\']?(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+(?:https?://[^/\s]+)?([^\s"\']+)',
    re.M | re.I,
)
NAV_LISTS = {"pages", "groups", "tabs", "dropdowns", "anchors", "navigation"}
NAV_EMPTY = ("pages", "groups", "tabs", "dropdowns")
NAV_NAMES = ("group", "tab", "dropdown", "anchor", "version", "language")


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])


def identity(method, path):
    return method.upper(), re.sub(r"\{[^}]+\}", "{}", path).rstrip("/")


def managed(path):
    return path.startswith("/v1/") and not path.startswith(UNMANAGED)


def dump(document):
    return (json.dumps(document, indent=2) + "\n").encode()


def put(file, content):
    """Write ``content`` (bytes) unless the file already holds it; True when it changed."""
    if file.exists() and file.read_bytes() == content:
        return False
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(content)
    return True


# ---------------------------------------------------------------------------------- pages


def warning(label):
    return "\n\n<Warning>" + label + "</Warning>\n"


def frontmatter_end(text):
    end = text.find("\n---", 3)
    return end + 4 if end >= 0 else -1


def without_warning(text):
    """The page as a person wrote it: this script's warning block, if it is there, removed."""
    end = frontmatter_end(text)
    if end < 0:
        return text
    for label in LABELS.values():
        block = warning(label)
        if text.startswith(block, end):
            return text[:end] + text[end + len(block) :]
    return text


# ---------------------------------------------------------------------------------- specs


def status_prefix(status):
    return status.replace("_", " ").capitalize() + ". "


def operations(document):
    for path, item in list(document.get("paths", {}).items()):
        if isinstance(item, dict):
            for method, operation in list(item.items()):
                if method.lower() in METHODS and isinstance(operation, dict):
                    yield path, item, method, operation


def unlayer_spec(document, stash):
    """Take this script's layer off ``document`` and put back what ``stash`` holds of it."""
    own_flags = stash.get("deprecated", {})
    for path, _item, method, operation in operations(document):
        if not managed(path):
            continue
        status = operation.pop("x-availability", None)
        if status in LABELS:
            description = operation.get("description")
            prefix = status_prefix(status)
            if isinstance(description, str) and description.startswith(prefix):
                if description[len(prefix) :]:
                    operation["description"] = description[len(prefix) :]
                else:
                    del operation["description"]
            own = own_flags.get(f"{method.upper()} {path}")
            if own is None:
                operation.pop("deprecated", None)
            else:
                operation["deprecated"] = own
    for path, item in stash.get("paths", {}).items():
        target = document.setdefault("paths", {}).setdefault(path, {})
        for key, value in item.items():
            target.setdefault(key, copy.deepcopy(value))
    for group, definitions in stash.get("components", {}).items():
        target = document.setdefault("components", {}).setdefault(group, {})
        for name, value in definitions.items():
            target.setdefault(name, copy.deepcopy(value))
    names = {tag.get("name") for tag in document.get("tags", []) if isinstance(tag, dict)}
    for entry in sorted(stash.get("tags", []), key=lambda entry: entry["index"]):
        if entry["tag"].get("name") not in names:
            tags = document.setdefault("tags", [])
            tags.insert(min(entry["index"], len(tags)), copy.deepcopy(entry["tag"]))


def reachable(document):
    """The component refs and the tag names that something outside ``components`` uses."""
    components = document.get("components", {})
    seen = set()
    tags = set()

    def visit(value):
        if isinstance(value, dict):
            tags.update(tag for tag in value.get("tags", []) if isinstance(tag, str))
            ref = value.get("$ref", "")
            if isinstance(ref, str) and ref.startswith("#/components/") and ref not in seen:
                seen.add(ref)
                parts = ref.split("/")
                if len(parts) == 4:
                    visit(components.get(parts[2], {}).get(parts[3], {}))
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    for key, value in document.items():
        if key not in {"components", "tags"}:
            visit(value)
    return seen, tags


def layer_spec(document, statuses):
    """Apply the catalog to ``document``; returns what was removed from it (the new stash).

    With a hidden operation go the components and tags that only hidden operations used. What
    nothing referenced in the first place (a schema kept for readers, the payload of a webhook)
    is a person's and stays: the first version pruned every unreferenced component, which on
    2026-11-30 would have taken ``WebhookEvent`` out of the account spec.
    """
    stash = {}
    refs_before, tags_before = reachable(document)
    for path, item, method, operation in operations(document):
        if not managed(path):
            continue
        status = statuses.get(identity(method, path), "hidden")
        if status == "hidden":
            stash.setdefault("paths", {}).setdefault(path, {})[method] = operation
            del item[method]
            continue
        if status != "active" and "deprecated" in operation:
            stash.setdefault("deprecated", {})[f"{method.upper()} {path}"] = operation["deprecated"]
        operation["x-availability"] = status
        if status != "active":
            operation["description"] = status_prefix(status) + operation.get("description", "")
            operation["deprecated"] = status == "deprecated"
    for path, item in list(document.get("paths", {}).items()):
        if path in stash.get("paths", {}) and not any(key.lower() in METHODS for key in item):
            # Nothing left to call on this path: its shared keys (parameters, summary) go with it.
            stash["paths"][path].update(item)
            del document["paths"][path]
    if "paths" not in stash:
        return stash
    refs_after, tags_after = reachable(document)
    for ref in sorted(refs_before - refs_after):
        _, _, group, name = ref.split("/")
        definitions = document.get("components", {}).get(group, {})
        if group != "securitySchemes" and name in definitions:
            stash.setdefault("components", {}).setdefault(group, {})[name] = definitions.pop(name)
    gone = tags_before - tags_after
    kept = []
    for index, tag in enumerate(document.get("tags", [])):
        if isinstance(tag, dict) and tag.get("name") in gone:
            stash.setdefault("tags", []).append({"index": index, "tag": tag})
        else:
            kept.append(tag)
    if "tags" in document:
        document["tags"] = kept
    return stash


# ----------------------------------------------------------------------------- navigation


def nav_label(item):
    for key in NAV_NAMES:
        if isinstance(item.get(key), str):
            return f"#{key}={item[key]}"
    return None


def nav_filter(value, root, trail, removed):
    """``value`` without the pages that have no file and the groups that left empty.

    Each thing dropped is recorded in ``removed`` with where it was: the trail of keys
    (".tabs") and named items ("#tab=API Reference") down to its list, the sibling it came
    after, and its index there.
    """
    if isinstance(value, list):
        kept = []
        after = None
        for index, item in enumerate(value):
            if isinstance(item, str):
                if (root / (item + ".mdx")).exists() or item.startswith("http"):
                    kept.append(item)
                else:
                    removed.append({"trail": trail, "index": index, "after": after, "item": item})
                after = item
            elif isinstance(item, dict):
                step = nav_label(item) or f"#{index}"
                filtered = nav_filter(item, root, [*trail, step], removed)
                if any(filtered.get(key) == [] for key in NAV_EMPTY):
                    removed.append({"trail": trail, "index": index, "after": after, "item": item})
                else:
                    kept.append(filtered)
                after = nav_label(item) or after
            else:
                kept.append(item)
        return kept
    if isinstance(value, dict):
        return {
            key: nav_filter(item, root, [*trail, "." + key], removed) if key in NAV_LISTS else item
            for key, item in value.items()
        }
    return value


def nav_restore(navigation, entries):
    """Put ``entries`` (from ``nav_filter``) back where they were; returns those it could not place.

    An entry whose place is gone (a person renamed or moved its group) is kept for a later run
    rather than guessed at.
    """
    lost = []
    for entry in sorted(
        entries, key=lambda entry: (len(entry["trail"]), entry["trail"], entry["index"])
    ):
        target = navigation
        for step in entry["trail"]:
            if step.startswith(".") and isinstance(target, dict):
                target = target.get(step[1:])
            elif step.startswith("#") and isinstance(target, list):
                named = [
                    item for item in target if isinstance(item, dict) and nav_label(item) == step
                ]
                if named:
                    target = named[0]
                elif step[1:].isdigit() and int(step[1:]) < len(target):
                    target = target[int(step[1:])]
                else:
                    target = None
            else:
                target = None
            if target is None:
                break
        if not isinstance(target, list):
            lost.append(entry)
            continue
        item = entry["item"]
        if isinstance(item, str):
            present = item in target
        else:
            label = nav_label(item)
            present = label is not None and any(
                isinstance(other, dict) and nav_label(other) == label for other in target
            )
        if not present:
            # Next to the sibling it followed, if that is still there (people add pages around
            # a hole); else at its old index.
            position = min(entry["index"], len(target))
            for at, other in enumerate(target):
                name = (
                    other
                    if isinstance(other, str)
                    else nav_label(other)
                    if isinstance(other, dict)
                    else None
                )
                if entry.get("after") is not None and name == entry["after"]:
                    position = at + 1
            target.insert(position, copy.deepcopy(item))
    return lost


# -------------------------------------------------------------------------------- state


def migrate(root, old):
    """Convert the first format of the state file ({path: {original, generated}}).

    A page or docs.json still exactly as the old script wrote it gets its original back, as the
    old script did at the start of every run; one a person has edited since is left as it is
    (the layer is taken off it in place). A spec always keeps its current content, edited or
    not: only the operations the old script had removed from it are recovered from the
    original, with the components and tags that went with them. (The old script also dropped
    every component nothing referenced; those were dead and stay gone.)
    """
    state = {"version": 2}
    for path, record in old.items():
        file = root / path
        current = file.read_bytes() if file.exists() else None
        digest = hashlib.sha256(current).hexdigest() if current is not None else None
        original = git(root, "cat-file", "blob", record["original"])
        if not re.fullmatch(r"openapi[^/]*\.json", path):
            if digest == record["generated"]:
                put(file, original)
            continue
        if current is None:
            continue
        before, now = json.loads(original), json.loads(current)
        stash = {}
        for spec_path, item in before.get("paths", {}).items():
            if not managed(spec_path) or not isinstance(item, dict):
                continue
            there = now.get("paths", {}).get(spec_path)
            gone = {
                key: value
                for key, value in item.items()
                if key.lower() in METHODS and (there is None or key not in there)
            }
            if gone:
                stash.setdefault("paths", {})[spec_path] = dict(item) if there is None else gone
        if not stash:
            continue
        refs, tags = reachable(
            {"paths": stash["paths"], "components": before.get("components", {})}
        )
        for ref in sorted(refs):
            _, _, group, name = ref.split("/")
            value = before.get("components", {}).get(group, {}).get(name)
            if value is not None and name not in now.get("components", {}).get(group, {}):
                stash.setdefault("components", {}).setdefault(group, {})[name] = value
        names = {tag.get("name") for tag in now.get("tags", []) if isinstance(tag, dict)}
        for index, tag in enumerate(before.get("tags", [])):
            if tag.get("name") in tags and tag.get("name") not in names:
                stash.setdefault("tags", []).append({"index": index, "tag": tag})
        state.setdefault("specs", {})[path] = stash
    return state


def load_state(root):
    path = root / STATE
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"version": 2}
    if state.get("version") != 2:
        state = migrate(root, state)
    return state


# ------------------------------------------------------------------------------ the run


def reconcile(root, entries):
    root = root.resolve()
    state = load_state(root)
    statuses = {identity(row["method"], row["path"]): row["status"] for row in entries}
    visible_apis = {row["api"] if "api" in row else row["path"].split("/")[2] for row in entries}
    new = {"version": 2}

    # 1. Put everything back.
    for path, text in state.get("pages", {}).items():
        if not (root / path).exists():
            put(root / path, text.encode())
    for file in root.rglob("*.mdx"):
        text = file.read_text(encoding="utf-8")
        plain = without_warning(text)
        if plain != text:
            file.write_text(plain, encoding="utf-8")
    specs = {}
    for file in sorted(root.glob("openapi*.json")):
        document = json.loads(file.read_text(encoding="utf-8"))
        unlayer_spec(document, state.get("specs", {}).get(file.name, {}))
        specs[file] = document
    docs = root / "docs.json"
    site = json.loads(docs.read_text(encoding="utf-8"))
    lost = nav_restore(site["navigation"], state.get("navigation", []))

    # 2. Apply the catalog.
    folders = {}
    known_apis = set()
    for page in root.rglob("*.mdx"):
        match = DECLARATION.search(page.read_text(encoding="utf-8"))
        relative = page.relative_to(root)
        if match and match[2].startswith("/v1/") and len(relative.parts) > 1:
            api = match[2].split("/")[2]
            known_apis.add(api)
            for parent in relative.parents:
                if str(parent) != ".":
                    folders.setdefault(str(parent), set()).add(api)
    for api in known_apis:
        folders.setdefault(api, set()).add(api)
    folders.setdefault("web-scraping", {"web"})
    folders.setdefault("twitter-streams", {"twitter"})
    removed_folders = {
        folder
        for folder, apis in folders.items()
        if not apis & visible_apis and not apis & UNMANAGED_APIS
    }

    def hide(file):
        new.setdefault("pages", {})[str(file.relative_to(root))] = file.read_text(encoding="utf-8")
        file.unlink()

    for file in sorted(root.rglob("*.mdx")):
        if any(str(file.relative_to(root)).startswith(folder + "/") for folder in removed_folders):
            hide(file)
            continue
        text = file.read_text(encoding="utf-8")
        match = DECLARATION.search(text)
        if not match or not managed(match[2]):
            continue
        status = statuses.get(identity(match[1], match[2]), "hidden")
        if status == "hidden":
            hide(file)
        elif status != "active":
            end = frontmatter_end(text)
            if end >= 0:
                file.write_text(text[:end] + warning(LABELS[status]) + text[end:], encoding="utf-8")
    for file, document in specs.items():
        stash = layer_spec(document, statuses)
        if stash:
            new.setdefault("specs", {})[file.name] = stash
        put(file, dump(document))
    removed = []
    site["navigation"] = nav_filter(site["navigation"], root, [], removed)
    placed = {json.dumps(entry, sort_keys=True) for entry in removed}
    removed += [entry for entry in lost if json.dumps(entry, sort_keys=True) not in placed]
    if removed:
        new["navigation"] = removed
    put(docs, dump(site))
    put(
        root / STATE,
        (json.dumps(new, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode(),
    )
    return new


if __name__ == "__main__":
    with urlopen("https://scrapebadger.com/api/public/endpoint-catalog", timeout=30) as response:
        catalog = json.load(response)["endpoints"]
    result = reconcile(Path(sys.argv[1]), catalog)
    print(
        f"endpoint lifecycle: {len(catalog)} catalog rows; hidden now: "
        f"{len(result.get('pages', {}))} page(s), "
        f"{len(result.get('specs', {}))} spec file(s) with removed parts, "
        f"{len(result.get('navigation', []))} navigation entries"
    )
