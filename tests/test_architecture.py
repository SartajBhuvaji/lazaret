"""Architecture checks on tiny dense models, without an inference framework."""

import json
import math
from pathlib import Path
from typing import Any

import pytest

from fakes import FakeSandbox
from lazaret_ml.formats import architecture
from lazaret_ml.runs import Reason, Status
from lazaret_ml.worker import main as worker
from test_scan import scan
from weightfiles import safetensors

FAMILIES = ["llama", "mistral", "qwen2", "qwen3", "gemma", "gemma2", "bert", "gpt2"]
Layout = dict[str, list[int]]


def example(model: str) -> tuple[dict[str, Any], Layout]:
    c: dict[str, Any] = dict(
        model_type=model,
        vocab_size=8,
        hidden_size=4,
        num_attention_heads=2,
        num_hidden_layers=1,
        intermediate_size=6,
        max_position_embeddings=16,
    )
    weights: Layout = {}

    def pair(name: str, width: int, *dims: int) -> None:
        weights[name + ".weight"] = [width, *dims]
        weights[name + ".bias"] = [width]

    if model == "bert":
        weights["bert.embeddings.word_embeddings.weight"] = [8, 4]
        weights["bert.embeddings.position_embeddings.weight"] = [16, 4]
        weights["bert.embeddings.token_type_embeddings.weight"] = [2, 4]
        pair("bert.embeddings.LayerNorm", 4)
        for name in ["self.query", "self.key", "self.value", "output.dense"]:
            pair("bert.encoder.layer.0.attention." + name, 4, 4)
        pair("bert.encoder.layer.0.attention.output.LayerNorm", 4)
        pair("bert.encoder.layer.0.intermediate.dense", 6, 4)
        pair("bert.encoder.layer.0.output.dense", 4, 6)
        pair("bert.encoder.layer.0.output.LayerNorm", 4)
    elif model == "gpt2":
        c = dict(model_type=model, vocab_size=8, n_embd=4, n_layer=1, n_head=2, n_positions=16)
        weights["transformer.wte.weight"] = [8, 4]
        weights["transformer.wpe.weight"] = [16, 4]
        for layer in ["ln_f", "h.0.ln_1", "h.0.ln_2"]:
            pair("transformer." + layer, 4)
        for key, shape in {
            "attn.c_attn": [4, 12],
            "attn.c_proj": [4, 4],
            "mlp.c_fc": [4, 16],
            "mlp.c_proj": [16, 4],
        }.items():
            weights["transformer.h.0." + key + ".weight"] = shape
            weights["transformer.h.0." + key + ".bias"] = [shape[-1]]
    else:
        c.update(num_key_value_heads=1, head_dim=3, tie_word_embeddings=False)
        weights.update(
            {
                "model.embed_tokens.weight": [8, 4],
                "model.norm.weight": [4],
                "lm_head.weight": [8, 4],
            }
        )
        prefix = "model.layers.0."
        for name, shape in {
            "input_layernorm": [4],
            "post_attention_layernorm": [4],
            "self_attn.q_proj": [6, 4],
            "self_attn.k_proj": [3, 4],
            "self_attn.v_proj": [3, 4],
            "self_attn.o_proj": [4, 6],
            "mlp.gate_proj": [6, 4],
            "mlp.up_proj": [6, 4],
            "mlp.down_proj": [4, 6],
        }.items():
            weights[prefix + name + ".weight"] = shape
        if model == "qwen2":
            for key, width in [("q", 6), ("k", 3), ("v", 3)]:
                weights[prefix + "self_attn." + key + "_proj.bias"] = [width]
        if model == "qwen3":
            for key in ("q", "k"):
                weights[prefix + "self_attn." + key + "_norm.weight"] = [3]
        if model == "gemma2":
            for key in ("pre", "post"):
                weights[prefix + key + "_feedforward_layernorm.weight"] = [4]
    return c, weights


def write(root: Path, c: dict[str, Any], weights: Layout) -> list[str]:
    root.mkdir(exist_ok=True)
    (root / "config.json").write_text(json.dumps(c))
    paths = ["a.safetensors", "b.safetensors"]
    for i, path in enumerate(paths):
        entries = {
            k: ("F32", dims, bytes(math.prod(dims) * 4)) for k, dims in list(weights.items())[i::2]
        }
        safetensors(root / path, entries)
    return paths


@pytest.mark.parametrize("model", FAMILIES)
def test_across_shards_and_bad_projection(tmp_path: Path, model: str) -> None:
    c, w = example(model)
    valid = architecture.validate(tmp_path, write(tmp_path, c, w))
    assert valid["status"] == "checked", valid
    key = {
        "bert": "bert.encoder.layer.0.attention.self.key.weight",
        "gpt2": "transformer.h.0.attn.c_attn.weight",
    }.get(model, "model.layers.0.self_attn.k_proj.weight")
    w[key] = [4, 3]
    result = architecture.validate(tmp_path, write(tmp_path, c, w))
    assert result["status"] == "invalid" and key in result["detail"]


@pytest.mark.parametrize("model", FAMILIES)
def test_missing_and_duplicate_weights(tmp_path: Path, model: str) -> None:
    c, w = example(model)
    paths = write(tmp_path, c, w)
    result = architecture.validate(tmp_path, [*paths, paths[0]])
    assert result["status"] == "invalid" and "duplicate" in result["detail"]
    w.pop(next(iter(w)))
    assert architecture.validate(tmp_path, write(tmp_path, c, w))["status"] == "invalid"


@pytest.mark.parametrize(
    "overrides",
    [
        {"num_hidden_layers": 0},
        {"num_hidden_layers": 2},
        {"num_hidden_layers": 10**9},
        {"hidden_size": True},
        {"num_key_value_heads": 3},
        {"num_attention_heads": 0},
        {"vocab_size": 7},
        {"intermediate_size": 8},
        {"architectures": ["BertModel"]},
    ],
)
def test_invalid_dimensions(tmp_path: Path, overrides: dict[str, Any]) -> None:
    c, w = example("llama")
    assert architecture.validate(tmp_path, write(tmp_path, c | overrides, w))["status"] == "invalid"


def test_extra_layer_and_optional_tied_head(tmp_path: Path) -> None:
    c, w = example("llama")
    del w["lm_head.weight"]
    assert architecture.validate(tmp_path, write(tmp_path, c, w))["status"] == "invalid"
    c["tie_word_embeddings"] = True
    assert architecture.validate(tmp_path, write(tmp_path, c, w))["status"] == "checked"
    w["model.layers.1.input_layernorm.weight"] = [4]
    assert architecture.validate(tmp_path, write(tmp_path, c, w))["status"] == "invalid"


def test_scope_and_diagnostics(tmp_path: Path) -> None:
    c, w = example("mistral")
    change: dict[str, Any]
    for change in ({"quantization_config": {}}, {"torch_dtype": "float16"}):
        assert architecture.validate(tmp_path, write(tmp_path, c | change, w))["status"] == "review"
    w["something.else"] = [1]
    assert architecture.validate(tmp_path, write(tmp_path, c, w))["status"] == "review"
    c["model_type"] = "whisper"
    assert architecture.validate(tmp_path, write(tmp_path, c, w))["status"] == "unsupported"
    (tmp_path / "config.json").write_bytes(b'{"model_type":"bert","model_type":"gpt2"}')
    assert architecture.validate(tmp_path, [])["status"] == "invalid"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("checked", Status.PASSED),
        ("invalid", Status.FAILED),
        ("review", Status.WARNING),
        ("bogus", Status.FAILED),
    ],
)
def test_scan_routes_worker_results(tmp_path: Path, status: str, expected: Status) -> None:
    box = FakeSandbox(
        architecture_result={"task": "architecture", "status": status, "detail": "test result"}
    )
    run = scan(tmp_path, sandbox=box)
    check = next(c for c in run.step("scan").checks if c.name == "architecture")
    assert check.status is expected
    assert "architecture" in box.read_only_jobs
    if status == "bogus":
        assert check.reason is Reason.ERROR


def test_worker_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    paths = write(tmp_path / "files", *example("bert"))
    monkeypatch.setattr(worker, "QUARANTINE", tmp_path)
    job = tmp_path / "job.json"
    job.write_text(json.dumps({"task": "architecture", "files": paths}))
    worker.main([str(job)])
    assert json.loads(capsys.readouterr().out)["status"] == "checked"


@pytest.mark.parametrize(
    "bad",
    [
        {"model": {"vocab": {"hello": 8}}},
        {"model": {"vocab": [["a", 0]] * 9}},
        {"model": {"vocab": {"a": 1}}, "added_tokens": [{"id": 8}]},
    ],
)
def test_token_ids_must_fit_embeddings(tmp_path: Path, bad: dict[str, Any]) -> None:
    paths = write(tmp_path, *example("bert"))
    tok = tmp_path / "tokenizer.json"
    tok.write_text(json.dumps({"model": {"vocab": {"last": 7}}}))
    assert architecture.validate(tmp_path, paths, tokenizer=True)["status"] == "checked"
    tok.write_text(json.dumps(bad))
    assert architecture.validate(tmp_path, paths, tokenizer=True)["status"] == "invalid"


def test_explicit_tying_with_separate_output_needs_review(tmp_path: Path) -> None:
    c, w = example("llama")
    c["tie_word_embeddings"] = True
    assert architecture.validate(tmp_path, write(tmp_path, c, w))["status"] == "review"


def test_non_float_embedding_is_rejected(tmp_path: Path) -> None:
    c, w = example("gpt2")
    del w["transformer.wte.weight"]
    paths = write(tmp_path, c, w)
    safetensors(tmp_path / "c.safetensors", {"transformer.wte.weight": ("I32", [8, 4], bytes(128))})
    assert architecture.validate(tmp_path, [*paths, "c.safetensors"])["status"] == "invalid"


def test_inapplicable_check_is_explicit(tmp_path: Path) -> None:
    run = scan(tmp_path)
    check = next(c for c in run.step("scan").checks if c.name == "architecture")
    assert check.reason is Reason.INAPPLICABLE


def test_family_names_are_distinct(tmp_path: Path) -> None:
    c, w = example("gemma")
    c["architectures"] = ["Gemma2ForCausalLM"]
    assert architecture.validate(tmp_path, write(tmp_path, c, w))["status"] == "invalid"
    del c["model_type"]
    assert architecture.validate(tmp_path, write(tmp_path, c, w))["status"] == "review"


def test_bare_backbone_with_no_lm_head(tmp_path: Path) -> None:
    c, w = example("llama")
    c["architectures"] = ["LlamaModel"]
    bare = {k.removeprefix("model."): v for k, v in w.items() if k != "lm_head.weight"}
    assert architecture.validate(tmp_path, write(tmp_path, c, bare))["status"] == "checked"


def test_bert_declared_masked_lm_requires_head(tmp_path: Path) -> None:
    c, w = example("bert")
    c["architectures"] = ["BertForMaskedLM"]
    assert architecture.validate(tmp_path, write(tmp_path, c, w))["status"] == "invalid"
