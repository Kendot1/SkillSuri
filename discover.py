#!/usr/bin/env python3
"""Find public GitHub Agent Skill candidates without installing anything."""

import argparse
import base64
import binascii
import datetime as dt
import hashlib
import http.client
import json
import re
import time
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

CATEGORIES = {
    "frontend": ("frontend", "react", "vite", "nextjs", "web design"),
    "ui-ux": ("design", "accessibility", "ui", "ux"),
    "backend": ("backend", "api", "server", "dotnet"),
    "database": ("database", "postgres", "supabase", "sql"),
    "architecture": ("architecture", "architect", "design system"),
    "e2e": ("e2e", "playwright", "browser testing", "end-to-end"),
    "security": ("secure coding", "defensive", "security best practices", "security review"),
    "review": ("code review", "review", "release readiness"),
}
SEARCH = {
    "frontend": "frontend", "ui-ux": "design", "backend": "backend",
    "database": "database", "architecture": "architecture", "e2e": "playwright",
    "security": '"secure coding"', "review": '"code review"',
}
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}\Z")
SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
EXCLUDE = re.compile(r"\b(?:exploit packs?|red[ -]teaming|malware development|phishing kits?|"
                     r"offensive security|penetration testing|credential theft|exploit development|"
                     r"vulnerability exploitation)\b", re.I)
FILE_CAP = 4
BLOB_LIMIT = 48 * 1024
RESPONSE_LIMIT = 8 * 1024 * 1024


class RateLimit(Exception):
    pass


class InspectionError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class GitHub:
    def __init__(self):
        self.opener = build_opener(NoRedirect())
        self.remaining_calls = 50
        self.deadline = time.monotonic() + 40

    def get(self, path, query=None):
        if not path.startswith("/") or path.startswith("//") or "?" in path or "#" in path:
            raise InspectionError("invalid API path")
        remaining_time = self.deadline - time.monotonic()
        if self.remaining_calls == 0 or remaining_time <= 0:
            raise RateLimit("request budget reached; results may be partial")
        self.remaining_calls -= 1
        url = "https://api.github.com" + path
        if query:
            url += "?" + urlencode(query)
        req = Request(url, headers={"Accept": "application/vnd.github+json",
                                   "User-Agent": "engineering-agent-skills-discovery"},
                      method="GET")
        try:
            with self.opener.open(req, timeout=min(8, remaining_time)) as response:
                raw = response.read(RESPONSE_LIMIT + 1)
                if len(raw) > RESPONSE_LIMIT:
                    raise InspectionError("response size limit reached")
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise InspectionError("unexpected API response")
                return data
        except HTTPError as error:
            if error.code == 429 or (error.code == 403 and
                (error.headers.get("X-RateLimit-Remaining") == "0" or
                 error.headers.get("Retry-After"))):
                raise RateLimit("GitHub rate limit reached; try again later") from None
            raise InspectionError(f"GitHub returned HTTP {error.code}") from None
        except (OSError, http.client.HTTPException, ValueError):
            raise InspectionError("GitHub response unavailable or unreadable") from None


def words(value):
    return " " + re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip() + " "


def relevance(value, category):
    text = words(value)
    return sum(words(term) in text for term in CATEGORIES[category])


def safe_path(path):
    return (isinstance(path, str) and len(path) <= 300 and
            not any(ord(ch) < 32 or ord(ch) == 127 or ch in "\\" for ch in path) and
            all(part not in {"", ".", ".."} for part in path.split("/")))


def skill_frontmatter(text):
    """Read only frontmatter bounded by complete LF or CRLF delimiter lines."""
    text = text.replace("\r\n", "\n")
    opening = "---\n"
    if not text.startswith(opening):
        return None
    end = text.find("\n" + opening, len(opening) - 1)
    return text[len(opening):end + 1] if end != -1 else None


def marker_name(blob, sha):
    """Recognize common frontmatter, not the full Agent Skills specification."""
    if blob.get("sha") != sha or blob.get("encoding") != "base64":
        return None
    if type(blob.get("size")) is not int or not 0 < blob["size"] <= BLOB_LIMIT:
        return None
    encoded = blob.get("content")
    if not isinstance(encoded, str) or len(encoded) > BLOB_LIMIT * 2:
        return None
    try:
        raw = base64.b64decode("".join(encoded.split()), validate=True)
        text = raw.decode("utf-8")
    except (binascii.Error, UnicodeError):
        return None
    if len(raw) != blob["size"]:
        return None
    git_bytes = f"blob {len(raw)}\0".encode("ascii") + raw
    digest = hashlib.sha1(git_bytes, usedforsecurity=False) if len(sha) == 40 else hashlib.sha256(git_bytes)
    if digest.hexdigest() != sha:
        return None
    frontmatter = skill_frontmatter(text)
    if frontmatter is None or len(frontmatter) > 8192:
        return None
    if any(len(re.findall(rf"(?m)^{key}[ \t]*:", frontmatter)) != 1
           for key in ("name", "description")):
        return None
    names = re.findall(r"(?m)^name: *([a-z0-9-]+) *$", frontmatter)
    descriptions = re.findall(r"(?m)^description: *([^\n]*)(?:\n|$)", frontmatter)
    if len(names) != 1 or len(descriptions) != 1:
        return None
    desc = descriptions[0].strip()
    if (len(names[0]) > 64 or not NAME.fullmatch(names[0]) or not desc or
        desc.lower() in {"null", "~", "true", "false", "''", '""'} or
        desc[0] in {"&", "*", "!", "{", "[", "#"}):
        return None
    if desc in {">", "|", ">-", "|-", ">+", "|+"} and not re.search(
        r"(?m)^description: *[>|][+-]? *\n +\S", frontmatter,
    ):
        return None
    if EXCLUDE.search(words(frontmatter)):
        return None
    return names[0]


def scan_repo(api, row, category):
    full_name = row.get("full_name")
    if (not isinstance(full_name, str) or not REPO.fullmatch(full_name) or
        full_name.split("/")[1] in {".", ".."} or row.get("private") is not False or
        row.get("archived") is not False or row.get("fork") is not False or
        row.get("visibility", "public") != "public"):
        return None
    if EXCLUDE.search(words(full_name + " " + str(row.get("description") or ""))):
        return None
    branch = row.get("default_branch")
    if not isinstance(branch, str) or not 0 < len(branch) <= 256 or branch in {".", ".."}:
        return None
    root = "/repos/" + full_name
    ref = api.get(root + "/branches/" + quote(branch, safe="")).get("commit")
    if not isinstance(ref, dict) or not isinstance(ref.get("commit"), dict):
        raise InspectionError("branch metadata unavailable")
    commit = ref.get("sha")
    tree_ref = ref["commit"].get("tree")
    tree_sha = tree_ref.get("sha") if isinstance(tree_ref, dict) else None
    if not isinstance(commit, str) or not SHA.fullmatch(commit) or not isinstance(tree_sha, str) or not SHA.fullmatch(tree_sha):
        raise InspectionError("branch could not be pinned")
    tree = api.get(root + "/git/trees/" + tree_sha, {"recursive": "1"})
    if tree.get("sha") != tree_sha or not isinstance(tree.get("tree"), list):
        raise InspectionError("tree response did not match the pinned ref")
    entries = [
        entry for entry in tree["tree"] if isinstance(entry, dict) and
        safe_path(entry.get("path")) and entry["path"].split("/")[-1] == "SKILL.md" and
        entry.get("type") == "blob" and entry.get("mode") in {"100644", "100755"} and
        isinstance(entry.get("sha"), str) and SHA.fullmatch(entry["sha"]) and
        not EXCLUDE.search(words(entry["path"]))
    ]
    markers = []
    files_incomplete = len(entries) > FILE_CAP
    for entry in sorted(entries, key=lambda e: (
        -relevance(e["path"], category), e["path"].count("/"), e["path"],
    ))[:FILE_CAP]:
        try:
            name = marker_name(api.get(root + "/git/blobs/" + entry["sha"]), entry["sha"])
        except InspectionError:
            name = None
        if name is None:
            files_incomplete = True
        if name and relevance(entry["path"] + " " + name, category):
            segments = entry["path"].split("/")
            markers.append({
                "name": name, "path": entry["path"],
                "folder_name_matches": segments[-2] == name if len(segments) > 1 else None,
                "url": "https://github.com/" + full_name + "/blob/" + commit +
                       "/" + quote(entry["path"], safe="/"),
            })
    if not markers:
        if tree.get("truncated") is not False or files_incomplete:
            raise InspectionError("marker inspection was incomplete")
        return None
    lic = row.get("license")
    spdx = lic.get("spdx_id") if isinstance(lic, dict) else None
    if not isinstance(spdx, str) or spdx == "NOASSERTION" or not re.fullmatch(r"[A-Za-z0-9.+-]{1,48}", spdx):
        spdx = None
    try:
        pushed = dt.date.fromisoformat(row["pushed_at"][:10]).isoformat()
    except (KeyError, ValueError, TypeError):
        pushed = None
    stars = row.get("stargazers_count")
    stars = max(0, stars) if type(stars) is int else 0
    return {"repository": full_name, "commit": commit, "markers": markers,
            "declared_repo_license": spdx, "last_push": pushed, "stars": stars,
            "partial_tree": tree.get("truncated") is not False,
            "partial_markers": files_incomplete,
            "relevance": max(relevance(m["path"] + " " + m["name"], category)
                             for m in markers),
            "review_required": True}


def discover(api, category, limit, repo_names=()):
    inspection_notes = []
    if repo_names:
        candidates = []
        partial = False
        for name in repo_names:
            try:
                candidates.append(api.get("/repos/" + name))
            except InspectionError as error:
                partial = True
                inspection_notes.append(str(error))
            except RateLimit as error:
                partial = True
                inspection_notes.append(str(error))
                break
    else:
        response = api.get("/search/repositories", {
            "q": "skill " + SEARCH[category] + " in:name,description,topics archived:false fork:false",
            "per_page": 8,
        })
        candidates = response.get("items")
        if not isinstance(candidates, list):
            raise InspectionError("search results are unavailable")
        partial = response.get("incomplete_results") is not False
        if partial:
            inspection_notes.append("GitHub did not report a complete search page.")
    found, inspected = [], 0
    for row in candidates[:8]:
        if not isinstance(row, dict):
            partial = True
            continue
        try:
            inspected += 1
            match = scan_repo(api, row, category)
            if match:
                found.append(match)
                partial = partial or match["partial_tree"] or match["partial_markers"]
        except InspectionError as error:
            partial = True
            inspection_notes.append(str(error))
        except RateLimit as error:
            partial = True
            inspection_notes.append(str(error))
            break
    now = dt.date.today()
    def rank(row):
        age = (now - dt.date.fromisoformat(row["last_push"])).days if row["last_push"] else 10**9
        return (-row["relevance"], not bool(row["declared_repo_license"]),
                not any(m["folder_name_matches"] is True for m in row["markers"]),
                not 0 <= age <= 365, row["partial_tree"], -row["stars"], row["repository"].lower())
    found.sort(key=rank)
    return {"category": category, "candidates_inspected": inspected, "inspection_partial": partial,
            "inspection_notes": list(dict.fromkeys(inspection_notes)),
            "matches": found[:limit], "note": "Bounded shortlist, not a safety or quality certification. "
            "Up to four likely markers were checked per repository. "
            "Review source, license scope, scripts and permissions before reusing anything."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("category", choices=CATEGORIES)
    parser.add_argument("--limit", type=int, choices=range(1, 9), default=5)
    parser.add_argument("--repo", action="append", default=[], help="Inspect a public OWNER/REPO directly; repeat up to 4 times")
    args = parser.parse_args()
    if len(args.repo) > 4 or any(not REPO.fullmatch(r) or r.split("/")[1] in {".", ".."} for r in args.repo):
        parser.error("--repo requires a public OWNER/REPO; use at most four")
    try:
        result = discover(GitHub(), args.category, args.limit, args.repo)
    except (InspectionError, RateLimit) as error:
        print(json.dumps({"category": args.category, "error": str(error), "matches": []}))
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
