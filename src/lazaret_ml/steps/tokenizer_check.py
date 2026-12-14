"""The ``tokenizer`` check of step 4: is the tokenizer the one the weights were trained with?

A tokenizer is data, not code, but changing it changes what the model reads and writes:
remap ``" yes"`` to the id of ``" no"``, add a rule that rewrites a URL before the model
sees it, or a decoder rule that rewrites its answers. The tokenizer files are JSON (and
text), read here as data with a size cap; nothing is run. ``tokenizer.model``
(SentencePiece) is binary and only compared byte for byte.

Each folder with tokenizer files is read and, when the model has a trusted base (one the
model card or a PEFT adapter names, pinned at resolve and trusted by policy), compared
with the base's tokenizer in the same folder. An untrusted base is never compared with:
the uploader chose it, so it could carry the same changes.

- Fails: a token both have under different ids. A fine-tune may add tokens; it never
  moves existing ones, since the embedding rows would no longer match.
- Warnings: a ``Replace`` rule (normalizer, pre-tokenizer or decoder) that does more than
  swap whitespace and is not in the base; invisible characters in an added or special
  token; one id given to two different tokens across the files; a special token that is
  in no vocabulary; tokens of the base that are gone; merges or tokenizer settings that
  differ from the base; a ``tokenizer.model`` that differs from the base's.
- Notes: tokens added on top of the base, and special tokens that changed.

A base that cannot be read because of setup (Hub unreachable, no access) fails the check.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from lazaret_ml.hub.client import HubClient, HubError, RepoFile
from lazaret_ml.runs import RunState, Status
from lazaret_ml.steps.download import _Outcome

JSON_FILES = ("tokenizer.json", "tokenizer_config.json", "special_tokens_map.json")
OTHER_FILES = ("added_tokens.json", "vocab.json", "merges.txt", "vocab.txt", "tokenizer.model")
TOKENIZER_FILES = frozenset((*JSON_FILES, *OTHER_FILES))
MAX_FILE = 64 * 1024 * 1024
SHOWN = 3
COMPONENTS = ("normalizer", "pre_tokenizer", "post_processor", "decoder")
SPECIAL_KEYS = (
    "bos_token",
    "eos_token",
    "unk_token",
    "pad_token",
    "sep_token",
    "cls_token",
    "mask_token",
)
# Characters a Replace rule may swap without a warning: whitespace and SentencePiece's ▁.
_SPACES = frozenset(" \t\n\r▁")
_ALLOWED_CONTROL = frozenset("\t\n\r")
_REPEATS = frozenset("{},0123456789+*?")


class TokenizerError(ValueError):
    pass


@dataclass
class Tokenizer:
    """What the files in one folder say. ``ids`` is token -> id over every source."""

    folder: str
    sources: list[str] = field(default_factory=list)
    ids: dict[str, int] = field(default_factory=dict)
    # id -> every token any file gives it, to find an id given to two tokens.
    by_id: dict[int, set[str]] = field(default_factory=lambda: defaultdict(set))
    added: dict[str, int] = field(default_factory=dict)
    merges: str = ""  # sha256 of the merge rules
    settings: dict[str, str] = field(default_factory=dict)  # component -> canonical JSON
    # (component, pattern kind, pattern, replacement) for every Replace rule.
    rewrites: list[tuple[str, str, str, str]] = field(default_factory=list)
    specials: dict[str, str] = field(default_factory=dict)
    opaque: dict[str, str] = field(default_factory=dict)  # tokenizer.model -> sha256

    def add(self, token: str, token_id: int, *, added: bool = False) -> None:
        self.ids.setdefault(token, token_id)
        self.by_id[token_id].add(token)
        if added:
            self.added.setdefault(token, token_id)


def tokenizer_folders(paths: list[str]) -> dict[str, list[str]]:
    """folder -> the tokenizer files in it."""
    folders: dict[str, list[str]] = defaultdict(list)
    for path in paths:
        pure = PurePosixPath(path)
        if pure.name in TOKENIZER_FILES:
            folders[str(pure.parent) if str(pure.parent) != "." else ""].append(path)
    return dict(folders)


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _json(name: str, data: bytes) -> Any:  # noqa: ANN401
    try:
        return json.loads(data)
    except (ValueError, RecursionError) as exc:
        raise TokenizerError(f"{name} is not valid JSON: {str(exc)[:80]}") from None


def _token_text(value: object) -> str | None:
    """A special token as tokenizer_config.json writes it: a string or {"content": ...}."""
    if isinstance(value, str):
        return value
    content = value.get("content") if isinstance(value, dict) else None
    return content if isinstance(content, str) else None


def _rewrites(component: str, node: object, found: list[tuple[str, str, str, str]]) -> None:
    """Every Replace rule inside a component, however deeply nested in Sequences."""
    if isinstance(node, list):
        for item in node:
            _rewrites(component, item, found)
    elif isinstance(node, dict):
        if node.get("type") == "Replace":
            pattern = node.get("pattern")
            kind, value = "pattern", _canonical(pattern)
            if isinstance(pattern, dict) and len(pattern) == 1:
                key, raw = next(iter(pattern.items()))
                kind, value = str(key).lower(), str(raw)
            found.append((component, kind, value, str(node.get("content", ""))))
        for value in node.values():
            _rewrites(component, value, found)


def read_tokenizer(
    folder: str, files: dict[str, bytes], digests: dict[str, str] | None = None
) -> Tokenizer:
    """Read the tokenizer files of one folder, given as file name -> bytes.

    ``digests`` gives the sha256 of files only compared by hash (``tokenizer.model``)
    without their bytes.
    """
    tok = Tokenizer(folder, sources=sorted({*files, *(digests or {})}))
    tok.opaque.update(digests or {})
    if "tokenizer.json" in files:
        _read_tokenizer_json(tok, _json("tokenizer.json", files["tokenizer.json"]))
    else:
        if "vocab.json" in files:
            vocab = _json("vocab.json", files["vocab.json"])
            if not isinstance(vocab, dict):
                raise TokenizerError("vocab.json is not a JSON object")
            for token, token_id in vocab.items():
                if isinstance(token_id, int):
                    tok.add(token, token_id)
        elif "vocab.txt" in files:
            lines = files["vocab.txt"].decode("utf-8", errors="replace").split("\n")
            if lines and lines[-1] == "":
                lines.pop()
            for token_id, token in enumerate(lines):
                tok.add(token.rstrip("\r"), token_id)
        if "merges.txt" in files:
            tok.merges = hashlib.sha256(files["merges.txt"]).hexdigest()
    if "added_tokens.json" in files:
        added = _json("added_tokens.json", files["added_tokens.json"])
        if isinstance(added, dict):
            for token, token_id in added.items():
                if isinstance(token_id, int):
                    tok.add(token, token_id, added=True)
    for name in ("special_tokens_map.json", "tokenizer_config.json"):
        if name in files:
            _read_config(tok, name, _json(name, files[name]))
    if "tokenizer.model" in files:
        tok.opaque["tokenizer.model"] = hashlib.sha256(files["tokenizer.model"]).hexdigest()
    return tok


def _read_tokenizer_json(tok: Tokenizer, data: object) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("model"), dict):
        raise TokenizerError("tokenizer.json has no model")
    model = data["model"]
    vocab = model.get("vocab")
    if isinstance(vocab, dict):
        for token, token_id in vocab.items():
            if isinstance(token_id, int):
                tok.add(token, token_id)
    elif isinstance(vocab, list):  # Unigram: [piece, score] in id order
        for token_id, entry in enumerate(vocab):
            if isinstance(entry, list) and entry and isinstance(entry[0], str):
                tok.add(entry[0], token_id)
    elif vocab is not None:
        raise TokenizerError("tokenizer.json has a vocabulary Lazaret cannot read")
    if model.get("merges"):
        tok.merges = hashlib.sha256(_canonical(model["merges"]).encode()).hexdigest()
    settings = {k: v for k, v in model.items() if k not in {"vocab", "merges"}}
    tok.settings["model"] = _canonical(settings)
    for name in COMPONENTS:
        tok.settings[name] = _canonical(data.get(name))
        if name != "post_processor":
            _rewrites(name, data.get(name), tok.rewrites)
    for entry in data.get("added_tokens") or []:
        content = entry.get("content") if isinstance(entry, dict) else None
        token_id = entry.get("id") if isinstance(entry, dict) else None
        if isinstance(content, str) and isinstance(token_id, int):
            tok.add(content, token_id, added=True)


def _read_config(tok: Tokenizer, name: str, data: object) -> None:
    if not isinstance(data, dict):
        raise TokenizerError(f"{name} is not a JSON object")
    for key in SPECIAL_KEYS:
        text = _token_text(data.get(key))
        if text is not None:
            tok.specials.setdefault(key, text)
    extra = data.get("additional_special_tokens")
    if isinstance(extra, list):
        for index, value in enumerate(extra):
            text = _token_text(value)
            if text is not None:
                tok.specials.setdefault(f"additional_special_tokens[{index}]", text)
    decoder = data.get("added_tokens_decoder")
    if isinstance(decoder, dict):
        for key, value in decoder.items():
            text = _token_text(value)
            if text is not None and str(key).isdigit():
                tok.add(text, int(key), added=True)


def _invisible(text: str) -> bool:
    return any(
        unicodedata.category(ch) == "Cf"
        or (unicodedata.category(ch) == "Cc" and ch not in _ALLOWED_CONTROL)
        for ch in text
    )


def _whitespace_swap(kind: str, pattern: str, content: str) -> bool:
    """A rule that only swaps or collapses whitespace, such as ``' {2,}'`` to ``' '``."""
    if not set(content) <= _SPACES:
        return False
    if kind == "string":
        return set(pattern) <= _SPACES
    if kind == "regex":
        return set(pattern.replace("\\s", " ")) <= _SPACES | _REPEATS
    return False


def _examples(items: list[str]) -> str:
    more = f" (+{len(items) - SHOWN} more)" if len(items) > SHOWN else ""
    return ", ".join(items[:SHOWN]) + more


@dataclass
class Findings:
    fails: list[str] = field(default_factory=list)
    warns: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def judge(tok: Tokenizer, base: Tokenizer | None, base_name: str = "") -> Findings:
    """What is wrong with one folder's tokenizer, alone and next to its base."""
    out = Findings()
    where = f"{tok.folder}/" if tok.folder else ""
    base_rewrites = set(base.rewrites) if base else set()
    for rule in tok.rewrites:
        component, kind, pattern, content = rule
        if rule in base_rewrites or _whitespace_swap(kind, pattern, content):
            continue
        out.warns.append(f"{where}{component} rewrites {kind} {pattern!r} to {content!r}")
    hidden = [repr(t) for t in tok.added if _invisible(t)]
    hidden += [f"{k} {v!r}" for k, v in tok.specials.items() if _invisible(v)]
    if hidden:
        out.warns.append(f"{where}invisible characters in token(s): {_examples(hidden)}")
    clashes = [
        f"{i}: {' / '.join(sorted(map(repr, t)))}" for i, t in tok.by_id.items() if len(t) > 1
    ]
    if clashes:
        out.warns.append(f"{where}id(s) given to two tokens: {_examples(sorted(clashes))}")
    if tok.ids:
        missing = [f"{k} {v!r}" for k, v in tok.specials.items() if v not in tok.ids]
        if missing:
            out.warns.append(f"{where}special token(s) not in the vocabulary: {_examples(missing)}")
    if base is None:
        if tok.opaque and "tokenizer.json" not in tok.sources:
            out.warns.append(f"{where}tokenizer.model is not read and there is no base to compare")
        return out

    moved = [
        f"{t!r} {base.ids[t]}->{i}"
        for t, i in tok.ids.items()
        if t in base.ids and base.ids[t] != i
    ]
    if moved:
        out.fails.append(f"{where}{len(moved)} token(s) moved to other ids: {_examples(moved)}")
    gone = [repr(t) for t in base.ids if t not in tok.ids]
    if gone and tok.ids:
        out.warns.append(f"{where}{len(gone)} token(s) of {base_name} are gone: {_examples(gone)}")
    if base.merges and tok.merges and base.merges != tok.merges:
        out.warns.append(f"{where}merge rules differ from {base_name}")
    changed = [n for n, v in tok.settings.items() if n in base.settings and base.settings[n] != v]
    if changed:
        out.warns.append(f"{where}{', '.join(changed)} differ from {base_name}")
    for name, digest in tok.opaque.items():
        if base.opaque.get(name) not in {None, digest}:
            out.warns.append(f"{where}{name} differs from {base_name} and is not read")
        elif name not in base.opaque and "tokenizer.json" not in tok.sources:
            out.warns.append(f"{where}{name} is not read and {base_name} has none to compare")
    new = [repr(t) for t in tok.ids if t not in base.ids]
    if new:
        out.notes.append(f"{where}{len(new)} token(s) added: {_examples(new)}")
    specials = [
        f"{k} {base.specials[k]!r}->{v!r}"
        for k, v in tok.specials.items()
        if k in base.specials and base.specials[k] != v
    ]
    if specials:
        out.notes.append(f"{where}special tokens changed: {_examples(specials)}")
    return out


def _base_candidates(run: RunState) -> list[tuple[str, str]]:
    """(repo, commit) for each trusted base to compare with: pinned adapter bases first."""
    return run.source.trusted_bases()


def _untrusted(run: RunState) -> list[str]:
    names = [b.repo_id for b in run.source.adapter_bases if not b.trusted]
    names += [b.repo_id or b.named for b in run.source.bases if not b.trusted]
    return sorted(set(names))


def _base_files(
    hub: HubClient, repo: str, commit: str, files: list[RepoFile], ours: dict[str, bytes]
) -> tuple[dict[str, bytes], dict[str, str]]:
    """The bytes of a base's tokenizer files in one folder, and digests of tokenizer.model.

    An LFS file whose sha256 matches our own copy is not fetched again, and
    ``tokenizer.model`` is only ever compared by its sha256.
    """
    data: dict[str, bytes] = {}
    digests: dict[str, str] = {}
    for file in files:
        name = PurePosixPath(file.path).name
        mine = ours.get(name)
        if name == "tokenizer.model" and file.sha256:
            digests[name] = file.sha256
        elif file.sha256 and mine is not None and hashlib.sha256(mine).hexdigest() == file.sha256:
            data[name] = mine
        else:
            raw = hub.fetch_small(repo, commit, file.path, MAX_FILE, lfs_sha256=file.sha256)
            if name == "tokenizer.model":
                digests[name] = hashlib.sha256(raw).hexdigest()
            else:
                data[name] = raw
    return data, digests


def _base_tokenizers(
    run: RunState, hub: HubClient, ours: dict[str, dict[str, bytes]]
) -> tuple[dict[str, list[tuple[str, Tokenizer]]], list[str], list[str]]:
    """folder -> [(name, tokenizer)] of the bases; setup problems; other notes."""
    found: dict[str, list[tuple[str, Tokenizer]]] = defaultdict(list)
    setup: list[str] = []
    notes: list[str] = []
    notes += [f"base {name} is not trusted by policy, not compared" for name in _untrusted(run)]
    for repo, revision in _base_candidates(run):
        try:
            info = hub.model_info(repo, revision)
            name = f"{info.repo_id}@{info.commit[:12]}"
            by_path = {f.path: f for f in info.files if f.size <= MAX_FILE}
            for folder, paths in tokenizer_folders(list(by_path)).items():
                if folder not in ours:
                    continue
                files = [by_path[p] for p in paths]
                data, digests = _base_files(hub, info.repo_id, info.commit, files, ours[folder])
                found[folder].append((name, read_tokenizer(folder, data, digests)))
        except HubError as exc:
            if exc.kind == "not_found":
                notes.append(f"base {repo} is not on the Hub, not compared")
            else:
                setup.append(f"setup: cannot read the base {repo}: {exc}")
        except TokenizerError as exc:
            notes.append(f"base {repo}: {exc}, not compared")
    return found, setup, notes


def check_tokenizer(run: RunState, hub: HubClient, quarantine: Path) -> _Outcome:
    paths = [f.path for f in run.files if f.downloaded and not f.left_out]
    folders = tokenizer_folders(paths)
    gguf = any(f.kind == "gguf" for f in run.files if not f.left_out)
    tail = "; tokenizers inside GGUF files are not checked" if gguf else ""
    if not folders:
        return _Outcome(Status.PASSED, "no tokenizer files" + tail)

    tokenizers: dict[str, Tokenizer] = {}
    raw: dict[str, dict[str, bytes]] = {}
    for folder, files in sorted(folders.items()):
        data: dict[str, bytes] = {}
        for path in files:
            file = quarantine / "files" / path
            try:
                if file.stat().st_size > MAX_FILE:
                    return _Outcome(Status.FAILED, f"{path} is larger than {MAX_FILE} bytes")
                data[PurePosixPath(path).name] = file.read_bytes()
            except OSError as exc:
                return _Outcome(Status.FAILED, f"cannot read {path}: {exc.strerror}")
        raw[folder] = data
        try:
            tokenizers[folder] = read_tokenizer(folder, data)
        except TokenizerError as exc:
            return _Outcome(Status.FAILED, f"{folder or 'top folder'}: {exc}")

    bases, setup, notes = _base_tokenizers(run, hub, raw)
    if setup:
        return _Outcome(Status.FAILED, "; ".join(setup[:SHOWN]))
    total = Findings(notes=list(notes))
    for folder, tok in tokenizers.items():
        options = [(name, judge(tok, base, name)) for name, base in bases.get(folder, [])]
        if options:
            # Several bases (a merge): judge against the closest one.
            name, found = min(options, key=lambda o: (len(o[1].fails), len(o[1].warns)))
            size = f"{len(tok.ids)} tokens" if tok.ids else ", ".join(tok.sources)
            total.notes.insert(0, f"{folder or 'tokenizer'}: {size}, compared with {name}")
        else:
            found = judge(tok, None)
            size = f"{len(tok.ids)} tokens" if tok.ids else ", ".join(tok.sources)
            total.notes.insert(0, f"{folder or 'tokenizer'}: {size}, no base to compare")
        total.fails += found.fails
        total.warns += found.warns
        total.notes += found.notes
    if total.fails:
        return _Outcome(Status.FAILED, "; ".join(total.fails + total.warns)[:1500])
    if total.warns:
        return _Outcome(Status.WARNING, "; ".join(total.warns)[:1500], items=total.warns)
    return _Outcome(Status.PASSED, ("; ".join(total.notes) + tail)[:1500])
