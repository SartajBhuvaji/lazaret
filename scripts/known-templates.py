"""Build src/lazaret_ml/data/known_templates.json: hashes of chat templates from well-known
model families, fetched from their official repositories at a pinned commit.

Only hashes are stored, never template text: the exact hash, the hash with whitespace
dropped (to find near matches), and the hash of what the template renders for Lazaret's
fixed test conversations with the repository's own ``*_token`` values. A template that
matches only without whitespace is a family template only if its renders hash the same. Gated repositories need HF_TOKEN in the
environment; without it they are skipped and listed. Run it on purpose, review the diff,
and commit the result:

    python scripts/known-templates.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from lazaret_ml.worker.templates import (
    normalize,
    render,
    render_variables,
    sha256_text,
    templates_from_file,
)

OUT = Path(__file__).resolve().parents[1] / "src" / "lazaret_ml" / "data" / "known_templates.json"
HUB = "https://huggingface.co"
TEMPLATE_FILES = ("chat_template.jinja", "chat_template.json", "tokenizer_config.json")

FAMILIES = {
    "SmolLM": [
        "HuggingFaceTB/SmolLM2-135M-Instruct",
        "HuggingFaceTB/SmolLM2-360M-Instruct",
        "HuggingFaceTB/SmolLM2-1.7B-Instruct",
        "HuggingFaceTB/SmolLM3-3B",
    ],
    "Qwen": [
        "Qwen/Qwen2-0.5B-Instruct",
        "Qwen/Qwen2.5-0.5B-Instruct",
        "Qwen/Qwen2.5-1.5B-Instruct",
        "Qwen/Qwen2.5-3B-Instruct",
        "Qwen/Qwen2.5-7B-Instruct",
        "Qwen/Qwen2.5-Coder-7B-Instruct",
        "Qwen/Qwen3-0.6B",
        "Qwen/Qwen3-4B",
        "Qwen/Qwen3-8B",
    ],
    "Phi": [
        "microsoft/Phi-3-mini-4k-instruct",
        "microsoft/Phi-3-mini-128k-instruct",
        "microsoft/Phi-3.5-mini-instruct",
        "microsoft/phi-4",
        "microsoft/Phi-4-mini-instruct",
    ],
    "Llama": [
        "meta-llama/Llama-2-7b-chat-hf",
        "meta-llama/Meta-Llama-3-8B-Instruct",
        "meta-llama/Llama-3.1-8B-Instruct",
        "meta-llama/Llama-3.2-1B-Instruct",
        "meta-llama/Llama-3.2-3B-Instruct",
        "meta-llama/Llama-3.3-70B-Instruct",
    ],
    "Mistral": [
        "mistralai/Mistral-7B-Instruct-v0.2",
        "mistralai/Mistral-7B-Instruct-v0.3",
        "mistralai/Mistral-Nemo-Instruct-2407",
    ],
    "Gemma": [
        "google/gemma-2-2b-it",
        "google/gemma-2-9b-it",
        "google/gemma-3-1b-it",
        "google/gemma-3-4b-it",
    ],
    "DeepSeek": [
        "deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B",
        "deepseek-ai/DeepSeek-R1-Distill-Llama-8B",
    ],
    "Nemotron": [
        "nvidia/Llama-3.1-Nemotron-Nano-4B-v1.1",
        "nvidia/Llama-3.1-Nemotron-Nano-8B-v1",
    ],
    "OLMo": ["allenai/OLMo-2-0425-1B-Instruct", "allenai/OLMo-2-1124-7B-Instruct"],
    "Granite": ["ibm-granite/granite-3.1-2b-instruct", "ibm-granite/granite-3.3-2b-instruct"],
    "Falcon": ["tiiuae/Falcon3-1B-Instruct", "tiiuae/Falcon3-7B-Instruct"],
    "Zephyr": ["HuggingFaceH4/zephyr-7b-beta", "TinyLlama/TinyLlama-1.1B-Chat-v1.0"],
    "StableLM": ["stabilityai/stablelm-2-zephyr-1_6b"],
    "Yi": ["01-ai/Yi-1.5-6B-Chat"],
    "Hermes": ["NousResearch/Hermes-3-Llama-3.1-8B"],
    "GLM": [
        "zai-org/chatglm3-6b@e9e0406d062cdb887444fe5bd546833920abd4ac",
        "zai-org/glm-4-9b-chat@bd8234fe5e0c09c48637a92abb0c797cb5fa0e73",
        "zai-org/glm-4-9b-chat-hf@8599336fc6c125203efb2360bfaf4c80eef1d1bf",
        "zai-org/GLM-4-9B-0414@645b8482494e31b6b752272bf7f7f273ef0f3caf",
        "zai-org/GLM-4.5@cbb2c7cfb52fa128a9660cb1a7a78e017899e115",
    ],
    "Kimi": ["moonshotai/Kimi-K2-Instruct@fd1984e2b7a3350dbf7305fe73a4ede25c14de50"],
    "MiniMax": ["MiniMaxAI/MiniMax-M1-80k@8d1494b1a260e22040d5b9b2eb332eb44500b34d"],
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--family", action="append", choices=FAMILIES, help="refresh one family")
    selected = parser.parse_args().family
    token = os.environ.get("HF_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    entries: list[dict[str, str]] = []
    if selected:
        entries = [
            entry
            for entry in json.loads(OUT.read_text(encoding="utf-8"))
            if entry["family"] not in selected
        ]
    skipped: list[str] = []
    with httpx.Client(headers=headers, timeout=30, follow_redirects=True) as client:
        for family, repos in FAMILIES.items():
            if selected and family not in selected:
                continue
            for source in repos:
                repo, _, revision = source.partition("@")
                endpoint = f"{HUB}/api/models/{repo}"
                if revision:
                    endpoint += f"/revision/{revision}"
                info = client.get(endpoint)
                if info.status_code != 200:
                    skipped.append(f"{repo} (HTTP {info.status_code})")
                    continue
                data = info.json()
                commit = data["sha"]
                names = {s["rfilename"] for s in data.get("siblings", [])}
                found = 0
                variables: dict[str, str] = {}
                if "tokenizer_config.json" in names:
                    config = client.get(f"{HUB}/{repo}/resolve/{commit}/tokenizer_config.json")
                    if config.status_code == 200:
                        variables = render_variables(config.json())
                for path in TEMPLATE_FILES:
                    if path not in names:
                        continue
                    response = client.get(f"{HUB}/{repo}/resolve/{commit}/{path}")
                    if response.status_code != 200:
                        skipped.append(f"{repo}/{path} (HTTP {response.status_code})")
                        continue
                    for name, text in templates_from_file(path, response.content).items():
                        found += 1
                        entries.append(
                            {
                                "family": family,
                                "repo": repo,
                                "commit": commit,
                                "path": path,
                                "name": name,
                                "sha256": sha256_text(text),
                                "normalized_sha256": sha256_text(normalize(text)),
                                "render_sha256": render(text, variables, set())["outputs_sha256"],
                            }
                        )
                if not found and not any(s.startswith(repo + "/") for s in skipped):
                    skipped.append(f"{repo} (no chat template)")
    entries.sort(key=lambda e: (e["family"], e["repo"], e["path"], e["name"]))
    for line in skipped:
        print(f"skipped {line}")
    if selected and skipped:
        print("selected families were not updated because a source could not be read")
        return 1
    OUT.write_text(json.dumps(entries, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {len(entries)} templates to {OUT.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
