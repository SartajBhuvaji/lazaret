"""The whole benchmark in one run and one results file: the attack corpus, its clean
controls, and real models from the Hub.

Attacks and good models are scored apart. One number for both would hide false alarms: a
gate that blocks everything stops every attack.
"""

from __future__ import annotations

from typing import Any

from lazaret_ml import __version__
from lazaret_ml.bench import harness

SCHEMA = 1

# Real models every full run checks, pinned so two runs read the same files.
MODELS = (
    ("HuggingFaceTB/SmolLM2-135M-Instruct", "12fd25f77366fa6b3b4b768ec3050bf629380bac"),
    ("Qwen/Qwen2.5-0.5B-Instruct", "7ae557604adf67be50417f59c2c2f167def9a775"),
    ("sentence-transformers/all-MiniLM-L6-v2", "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"),
    ("google-bert/bert-base-uncased", "86b5e0934494bd15c9632b12f734a8a67f723594"),
    ("google/flan-t5-small", "0fc9ddf78a1e988dac52e2dac162b0ede4fd74ab"),
    ("TinyLlama/TinyLlama-1.1B-Chat-v1.0", "fe8a4ea1ffedaf415f4da2f062534de366a451e6"),
)


def model_refs() -> list[tuple[str, str]]:
    """(name, pinned address) for each model."""
    return [(repo, f"https://huggingface.co/{repo}/tree/{commit}") for repo, commit in MODELS]


def _good(rows: list[tuple[str, str]]) -> dict[str, Any]:
    """Good files by outcome. ``refused`` is a stop for a reason other than a finding; the
    model still cannot be promoted, so it counts as stopped."""
    names: dict[str, list[str]] = {"passed": [], "flagged": [], "blocked": [], "refused": []}
    for name, outcome in rows:
        names[outcome].append(name)
    return {"total": len(rows), **names}


def scores(corpus: dict[str, Any], clean: dict[str, Any] | None) -> dict[str, Any]:
    summary = corpus["summary"]
    controls = [(s["id"], s["outcome"]) for s in corpus["samples"] if s["defence"] == "pass"]
    models = [(m["model"], m["outcome"]) for m in clean["models"]] if clean else []
    return {
        "attacks": {
            "total": summary["attacks"],
            "held": summary["lazaret_caught"],
            "not_held": sorted(
                s["id"]
                for s in corpus["samples"]
                if s["defence"] != "pass" and s["category"] != "held"
            ),
        },
        "good_samples": _good(controls),
        "good_models": _good(models) if clean else None,
    }


def combine(
    corpus: dict[str, Any], clean: dict[str, Any] | None, settings: dict[str, Any]
) -> dict[str, Any]:
    return {
        "kind": "benchmark",
        "schema": SCHEMA,
        "lazaret": __version__,
        "date": corpus["date"],
        "settings": settings,
        "scores": scores(corpus, clean),
        "corpus": corpus,
        "clean": clean,
    }


def markdown(results: dict[str, Any]) -> str:
    """The report: the scores first, then the corpus and model tables."""
    if results.get("kind") != "benchmark" or results.get("schema") != SCHEMA:
        raise ValueError("not a results file from bench all")
    corpus, clean = results["corpus"], results["clean"]
    # Counted again from the rows, so an edited summary does not get printed.
    score = scores(corpus, clean)
    attacks = score["attacks"]
    lines = [
        f"Lazaret {results['lazaret']}, {results['date']}.",
        "",
        "| | Total | Result |",
        "| --- | --- | --- |",
        f"| Attacks | {attacks['total']} | {attacks['held']} stopped as intended |",
    ]
    for label, key in (("Good samples", "good_samples"), ("Good models", "good_models")):
        good = score[key]
        if good is None:
            lines.append(f"| {label} | 0 | not run |")
            continue
        stopped = len(good["blocked"]) + len(good["refused"])
        lines.append(
            f"| {label} | {good['total']} | {len(good['passed'])} passed, "
            f"{len(good['flagged'])} need sign-off, {stopped} wrongly stopped |"
        )
    lines.append("")
    if attacks["not_held"]:
        lines += [f"Attacks not stopped as intended: {', '.join(attacks['not_held'])}.", ""]
    return "\n".join(lines) + "\n" + harness.markdown(corpus, clean)
