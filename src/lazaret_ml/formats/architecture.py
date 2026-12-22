"""Compare dense Transformer dimensions with safetensors metadata in the worker."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from lazaret_ml.formats import headers

FAMILIES = {
    "llama": "Llama",
    "mistral": "Mistral",
    "qwen2": "Qwen2",
    "qwen3": "Qwen3",
    "gemma": "Gemma",
    "gemma2": "Gemma2",
    "bert": "Bert",
    "gpt2": "GPT2",
    "chatglm": "ChatGLM",
    "glm": "Glm",
    "glm4": "Glm4",
}
REVIEW_FAMILIES = {
    "glm4_moe": "Glm4Moe",
    "glm4_moe_lite": "Glm4MoeLite",
    "glm4v": "Glm4v",
    "glm4v_moe": "Glm4vMoe",
    "qwen2_moe": "Qwen2Moe",
    "qwen3_moe": "Qwen3Moe",
    "qwen2_vl": "Qwen2VL",
    "qwen2_5_vl": "Qwen2_5_VL",
    "qwen3_vl": "Qwen3VL",
    "qwen3_vl_moe": "Qwen3VLMoe",
    "qwen3_5": "Qwen3_5",
}
SPECIALIZED_FAMILIES = {
    "kimi_k2": "KimiK2",
    "kimi_linear": "KimiLinear",
    "kimi_k25": "KimiK25",
    "kimi_k3": "KimiK3",
    "kimi_k31": "KimiK31",
    "kimi_vl": "KimiVL",
    "deepseek_v3": "DeepseekV3",
    "moonvit": "MoonViT",
    "kimi_audio": "MoonshotKimia",
    "minimax": "MiniMax",
    "minimax_text_01": "MiniMaxText01",
    "minimax_m1": "MiniMaxM1",
    "minimax_m2": "MiniMaxM2",
    "minimax_m3_vl": "MiniMaxM3Sparse",
    "minimax_m2_mini_vl": "MiniMaxM2MiniVL",
    "minimax_vl_01": "MiniMaxVL01",
    "minimax_music3": "MiniMaxMusic3",
    "vtp": "VTP",
}
NESTED_LAYOUTS = {
    "kimi_k25": "kimi_k2",
    "kimi_k3": "kimi_linear",
    "kimi_k31": "kimi_linear",
    "kimi_vl": "deepseek_v3",
    "minimax_vl_01": "minimax_text_01",
    "minimax_m3_vl": "minimax_m3_vl",
    "minimax_m2_mini_vl": "minimax_m3_vl",
}
MAX_LAYERS = 4096
MAX_CONFIG = 2 * 1024 * 1024
Shape = tuple[int, ...]
Config = dict[str, Any]


class Invalid(Exception):
    pass


def _dim(config: Config, key: str, default: int | None = None) -> int:
    value = config.get(key, default)
    if type(value) is not int or not 0 < value <= 2**31:
        raise Invalid(f"invalid or missing {key}")
    return value


def _flag(config: Config, key: str, default: bool = False) -> bool:
    value = config.get(key, default)
    if type(value) is not bool:
        raise Invalid(f"invalid {key}")
    return value


def _attention_widths(c: Config, h: int, heads: int) -> tuple[int, int]:
    kv = _dim(c, "num_key_value_heads", heads)
    if heads % kv:
        raise Invalid("num_attention_heads must be divisible by num_key_value_heads")
    if c.get("head_dim") is None:
        if h % heads:
            raise Invalid("hidden_size must be divisible by num_attention_heads without head_dim")
        dim = h // heads
    else:
        dim = _dim(c, "head_dim")
    return kv, dim


def _decoder(c: Config, model: str, h: int, heads: int) -> dict[str, Shape]:
    kv, dim = _attention_widths(c, h, heads)
    inner = _dim(c, "intermediate_size")
    attn_bias = _flag(c, "attention_bias")
    mlp_bias = _flag(c, "mlp_bias")
    block: dict[str, Shape] = {
        "input_layernorm.weight": (h,),
        "post_attention_layernorm.weight": (h,),
    }
    for proj, width in (("q", heads * dim), ("k", kv * dim), ("v", kv * dim)):
        block[f"self_attn.{proj}_proj.weight"] = (width, h)
        if model == "qwen2" or attn_bias:
            block[f"self_attn.{proj}_proj.bias"] = (width,)
    block["self_attn.o_proj.weight"] = (h, heads * dim)
    if attn_bias and model != "qwen2":
        block["self_attn.o_proj.bias"] = (h,)
    if model == "qwen3":
        block["self_attn.q_norm.weight"] = block["self_attn.k_norm.weight"] = (dim,)
    if model == "gemma2":
        block["pre_feedforward_layernorm.weight"] = (h,)
        block["post_feedforward_layernorm.weight"] = (h,)
    for proj in ("gate", "up", "down"):
        out, inp = (h, inner) if proj == "down" else (inner, h)
        block[f"mlp.{proj}_proj.weight"] = (out, inp)
        if mlp_bias:
            block[f"mlp.{proj}_proj.bias"] = (out,)
    return block


def _biased(shapes: dict[str, Shape], *, transposed: bool = False) -> dict[str, Shape]:
    block: dict[str, Shape] = {}
    for name, shape in shapes.items():
        block[name + ".weight"] = shape
        block[name + ".bias"] = (shape[-1 if transposed else 0],)
    return block


def _bert(c: Config, h: int, vocab: int) -> tuple[dict[str, Shape], dict[str, Shape]]:
    inner = _dim(c, "intermediate_size")
    base = {
        "embeddings.word_embeddings.weight": (vocab, h),
        "embeddings.position_embeddings.weight": (_dim(c, "max_position_embeddings"), h),
        "embeddings.token_type_embeddings.weight": (_dim(c, "type_vocab_size", 2), h),
        **_biased({"embeddings.LayerNorm": (h,)}),
    }
    block = _biased(
        {
            "attention.self.query": (h, h),
            "attention.self.key": (h, h),
            "attention.self.value": (h, h),
            "attention.output.dense": (h, h),
            "attention.output.LayerNorm": (h,),
            "intermediate.dense": (inner, h),
            "output.dense": (h, inner),
            "output.LayerNorm": (h,),
        }
    )
    return base, block


# Old BERT checkpoints (google-bert/bert-base-uncased among them) keep the TensorFlow
# names of the LayerNorm weight and bias. transformers renames them as it loads.
_BERT_LEGACY = {"LayerNorm.weight": "LayerNorm.gamma", "LayerNorm.bias": "LayerNorm.beta"}


def _bert_stored_names(expected: dict[str, Shape], names: set[str]) -> dict[str, Shape]:
    """The expected BERT tensors under the names this checkpoint stores them by."""
    stored: dict[str, Shape] = {}
    for name, shape in expected.items():
        for modern, old in _BERT_LEGACY.items():
            legacy = name.removesuffix(modern) + old
            if name.endswith(modern) and legacy in names:
                if name in names:
                    raise Invalid(f"bert: both {name} and its legacy name {legacy}")
                name = legacy
                break
        stored[name] = shape
    return stored


def _gpt2(c: Config, h: int, vocab: int) -> tuple[dict[str, Shape], dict[str, Shape]]:
    inner = _dim(c, "n_inner") if c.get("n_inner") is not None else 4 * h
    base = {
        "wte.weight": (vocab, h),
        "wpe.weight": (_dim(c, "n_positions"), h),
        **_biased({"ln_f": (h,)}),
    }
    # Hugging Face GPT-2 stores Conv1D projections as [input, output].
    block = _biased(
        {
            "ln_1": (h,),
            "ln_2": (h,),
            "attn.c_attn": (h, 3 * h),
            "attn.c_proj": (h, h),
            "mlp.c_fc": (h, inner),
            "mlp.c_proj": (inner, h),
        },
        transposed=True,
    )
    return base, block


def _chatglm(
    c: Config, h: int, vocab: int, heads: int
) -> tuple[dict[str, Shape], dict[str, Shape]]:
    dim = _dim(c, "kv_channels")
    groups = _dim(c, "multi_query_group_num", 1) if _flag(c, "multi_query_attention") else heads
    if heads % groups:
        raise Invalid("num_attention_heads must be divisible by multi_query_group_num")
    inner = _dim(c, "ffn_hidden_size")
    fused = (heads + 2 * groups) * dim
    base = {
        "embedding.word_embeddings.weight": (vocab, h),
        "encoder.final_layernorm.weight": (h,),
    }
    block = {
        "input_layernorm.weight": (h,),
        "post_attention_layernorm.weight": (h,),
        "self_attention.query_key_value.weight": (fused, h),
        "self_attention.dense.weight": (h, heads * dim),
        "mlp.dense_h_to_4h.weight": (2 * inner, h),
        "mlp.dense_4h_to_h.weight": (h, inner),
    }
    if _flag(c, "add_qkv_bias"):
        block["self_attention.query_key_value.bias"] = (fused,)
    return base, block


def _glm(c: Config, model: str, h: int, heads: int) -> dict[str, Shape]:
    kv, dim = _attention_widths(c, h, heads)
    inner = _dim(c, "intermediate_size")
    block: dict[str, Shape] = {
        "input_layernorm.weight": (h,),
        "post_attention_layernorm.weight": (h,),
        "self_attn.o_proj.weight": (h, heads * dim),
        "mlp.gate_up_proj.weight": (2 * inner, h),
        "mlp.down_proj.weight": (h, inner),
    }
    if model == "glm4":
        block["post_self_attn_layernorm.weight"] = (h,)
        block["post_mlp_layernorm.weight"] = (h,)
    bias = _flag(c, "attention_bias", True)
    for proj, width in (("q", heads * dim), ("k", kv * dim), ("v", kv * dim)):
        block[f"self_attn.{proj}_proj.weight"] = (width, h)
        if bias:
            block[f"self_attn.{proj}_proj.bias"] = (width,)
    return block


def _vocab(c: Config, model: str) -> int:
    return _dim(c, "padded_vocab_size" if model == "chatglm" else "vocab_size")


def _expected(c: Config, model: str, names: set[str]) -> tuple[dict[str, Shape], int]:
    gpt = model == "gpt2"
    h = _dim(c, "n_embd" if gpt else "hidden_size")
    heads = _dim(c, "n_head" if gpt else "num_attention_heads")
    layer_key = {"gpt2": "n_layer", "chatglm": "num_layers"}.get(model, "num_hidden_layers")
    layers = _dim(c, layer_key)
    if layers > MAX_LAYERS:
        raise Invalid(f"layer count exceeds {MAX_LAYERS}")
    vocab = _vocab(c, model)
    if (gpt or model == "bert") and h % heads:
        raise Invalid("hidden width must be divisible by attention head count")
    if model == "bert":
        prefix, stack = "bert.", "encoder.layer."
        base, block = _bert(c, h, vocab)
    elif gpt:
        prefix, stack = "transformer.", "h."
        base, block = _gpt2(c, h, vocab)
    elif model == "chatglm":
        prefix, stack = "transformer.", "encoder.layers."
        base, block = _chatglm(c, h, vocab, heads)
    else:
        prefix, stack = "model.", "layers."
        base = {"embed_tokens.weight": (vocab, h), "norm.weight": (h,)}
        block = (
            _glm(c, model, h, heads) if model in {"glm", "glm4"} else _decoder(c, model, h, heads)
        )
    if not any(n.startswith(prefix) for n in names):
        prefix = ""
    expected = {prefix + name: shape for name, shape in base.items()}
    for i in range(layers):
        for key, shape in block.items():
            expected[f"{prefix}{stack}{i}.{key}"] = shape
    pattern = re.compile(re.escape(prefix + stack) + r"([0-9]+)\.")
    for name in names:
        match = pattern.match(name)
        if match and (len(match[1]) > 5 or int(match[1]) >= layers):
            raise Invalid(f"unexpected layer in {name[:120]!r}, declared {layers} layers")
    if model == "bert":
        if any(n.startswith(prefix + "pooler.") for n in names):
            expected.update(_biased({prefix + "pooler.dense": (h, h)}))
        if any(n.startswith("cls.predictions.") for n in names) or any(
            cls in {"BertForMaskedLM", "BertForPreTraining", "BertLMHeadModel"}
            for cls in c.get("architectures") or []
        ):
            if not {"cls.predictions.bias", "cls.predictions.decoder.bias"} & names:
                raise Invalid("missing BERT language model bias")
            if not _flag(c, "tie_word_embeddings", True):
                expected["cls.predictions.decoder.weight"] = (vocab, h)
            expected.update(
                _biased(
                    {
                        "cls.predictions.transform.dense": (h, h),
                        "cls.predictions.transform.LayerNorm": (h,),
                    }
                )
            )
            for key, dims in (
                ("bias", (vocab,)),
                ("decoder.bias", (vocab,)),
                ("decoder.weight", (vocab, h)),
            ):
                if "cls.predictions." + key in names:
                    expected["cls.predictions." + key] = dims
        expected = _bert_stored_names(expected, names)
    elif model == "chatglm":
        head = prefix + "output_layer.weight"
        if head in names or not _flag(c, "tie_word_embeddings"):
            expected[head] = (vocab, h)
        rotary = prefix + "rotary_pos_emb.inv_freq"
        if rotary in names:
            expected[rotary] = ((_dim(c, "kv_channels") + 2) // 4,)
    else:
        tied = _flag(c, "tie_word_embeddings", model in {"gpt2", "gemma", "gemma2"})
        if "lm_head.weight" in names or (
            not tied and (_causal(c) or (prefix and not c.get("architectures")))
        ):
            expected["lm_head.weight"] = (vocab, h)
    return expected, layers


def _causal(c: Config) -> bool:
    return any(a.endswith(("ForCausalLM", "LMHeadModel")) for a in c.get("architectures") or [])


def _read(root: Path, files: list[str]) -> dict[str, tuple[Shape, str]]:
    weights: dict[str, tuple[Shape, str]] = {}
    for path in files:
        header, size = headers.read_header(root / path)
        errors: list[str] = []
        names = headers.check_header(header, size, errors)
        if errors:
            raise Invalid(errors[0])
        if len(weights) + len(names) > headers.MAX_TENSORS:
            raise Invalid("too many tensors across shards")
        for name in names:
            if name in weights:
                raise Invalid(f"duplicate tensor across shards: {name[:120]!r}")
            entry = header[name]
            weights[name] = tuple(entry["shape"]), entry["dtype"]
    return weights


def _token_ids(root: Path, vocab: int) -> None:
    # The highest ID matters. Counting entries misses sparse or added token IDs.
    limit = 64 * 1024 * 1024
    with (root / "tokenizer.json").open("rb") as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise Invalid("tokenizer.json exceeds 64 MiB")
    data = headers.load_json(raw)
    if not isinstance(data, dict) or not isinstance(data.get("model"), dict):
        raise Invalid("invalid tokenizer.json model")
    entries = data["model"].get("vocab")
    if isinstance(entries, dict):
        if any(type(i) is not int or not 0 <= i < vocab for i in entries.values()):
            raise Invalid("tokenizer.json contains an ID outside the embedding rows")
    elif isinstance(entries, list):
        if len(entries) > vocab:
            raise Invalid("tokenizer vocabulary exceeds embedding rows")
    elif entries is not None:
        raise Invalid("invalid tokenizer vocabulary")
    added = data.get("added_tokens", [])
    if not isinstance(added, list):
        raise Invalid("invalid added_tokens")
    for token in added:
        if (
            not isinstance(token, dict)
            or type(token.get("id")) is not int
            or not 0 <= token["id"] < vocab
        ):
            raise Invalid("added token has an invalid embedding row")


def _family(name: str) -> str | None:
    # Gemma and Gemma2 share a prefix. Match the start of the class suffix too.
    for model, prefix in (FAMILIES | REVIEW_FAMILIES | SPECIALIZED_FAMILIES).items():
        if name.startswith(prefix) and name[len(prefix) :].startswith(
            ("For", "Model", "LMHeadModel")
        ):
            return model
    return None


def _config_object(config: Config, key: str) -> Config:
    section = config.get(key)
    if not isinstance(section, dict) or not section:
        raise Invalid(f"invalid or missing {key}")
    return section


def _hybrid_layers(config: Config, key: str, layers: int, values: tuple[Any, Any]) -> None:
    schedule = config.get(key)
    if (
        not isinstance(schedule, list)
        or len(schedule) != layers
        or any(type(item) is not type(values[0]) or item not in values for item in schedule)
    ):
        raise Invalid(f"invalid or missing {key}")


def _specialized(c: Config, model: str) -> str:
    if model == "moonvit":
        _dim(c, "patch_size")
        return "vision encoder"
    if model == "vtp":
        _dim(c, "vision_patch_size")
        _dim(c, "vision_depth")
        return "vision tokenizer"
    if model == "kimi_audio":
        _dim(c, "kimia_audio_output_vocab")
        return "audio and text model"
    if model == "minimax_music3":
        if "MiniMaxMusic3ForConditionalGeneration" not in (c.get("architectures") or []):
            raise Invalid("missing MiniMaxMusic3ForConditionalGeneration architecture")
        return "music generation config supplies no dense layout"

    layout = NESTED_LAYOUTS.get(model, model)
    multimodal = model in NESTED_LAYOUTS
    text = c
    if multimodal:
        _config_object(c, "vision_config")
        text = _config_object(c, "text_config")
    layers = _dim(text, "num_hidden_layers")
    if layers > MAX_LAYERS:
        raise Invalid(f"layer count exceeds {MAX_LAYERS}")
    expert_key = {
        "kimi_k2": "n_routed_experts",
        "deepseek_v3": "n_routed_experts",
        "kimi_linear": "num_experts",
    }.get(layout, "num_local_experts")
    top_k_key = "num_experts_per_token" if layout == "kimi_linear" else "num_experts_per_tok"
    experts = _dim(text, expert_key)
    if _dim(text, top_k_key) > experts:
        raise Invalid(f"{top_k_key} exceeds {expert_key}")

    reason = "mixture of experts"
    if layout in {"kimi_k2", "deepseek_v3", "kimi_linear"}:
        _dim(text, "kv_lora_rank")
        _dim(text, "qk_rope_head_dim")
        if text.get("q_lora_rank") is not None:
            _dim(text, "q_lora_rank")
        reason += " with multi-head latent attention"
    if layout == "kimi_linear":
        linear = _config_object(text, "linear_attn_config")
        full = linear.get("full_attn_layers")
        kda = linear.get("kda_layers")
        if not isinstance(full, list) or not isinstance(kda, list) or not full or not kda:
            raise Invalid("invalid full_attn_layers or kda_layers in linear_attn_config")
        indices = full + kda
        if (
            len(indices) != layers
            or any(type(i) is not int for i in indices)
            or sorted(indices) != list(range(1, layers + 1))
        ):
            raise Invalid("linear_attn_config must assign each layer exactly once")
        reason += " and hybrid linear attention"
    if layout in {"minimax_text_01", "minimax_m1"}:
        _hybrid_layers(text, "attn_type_list", layers, (0, 1))
        reason += " with hybrid attention"
    if layout == "minimax":
        _hybrid_layers(text, "layer_types", layers, ("linear_attention", "full_attention"))
        reason += " with hybrid attention"
    if layout == "minimax_m2" and "attn_type_list" in text:
        _hybrid_layers(text, "attn_type_list", layers, (0, 1))
    if layout == "minimax_m3_vl" and text.get("sparse_attention_config") is not None:
        _config_object(text, "sparse_attention_config")
        reason += " with sparse attention"
    quantized = False
    for config in (c, text) if multimodal else (c,):
        if config.get("quantization_config") is not None:
            quant = _config_object(config, "quantization_config")
            if not isinstance(quant.get("quant_method"), str) or not quant["quant_method"].strip():
                raise Invalid("invalid or missing quantization_config.quant_method")
            quantized = True
    if quantized:
        reason += ", quantized weights"
    return f"multimodal {reason}" if multimodal else reason


def validate(root: Path, files: list[str], *, tokenizer: bool = False) -> dict[str, str]:
    """Read metadata only. Return a bounded, explicit coverage result."""
    try:
        with (root / "config.json").open("rb") as handle:
            raw = handle.read(MAX_CONFIG + 1)
        if len(raw) > MAX_CONFIG:
            raise Invalid("config.json exceeds the architecture check limit")
        c = headers.load_json(raw)
        if not isinstance(c, dict):
            raise Invalid("config.json must contain an object")
        model = c.get("model_type")
        classes = c.get("architectures")
        if classes is not None and (
            not isinstance(classes, list) or not all(isinstance(a, str) for a in classes)
        ):
            raise Invalid("invalid architectures")
        families = {_family(name) for name in classes or []}
        if model is None and families == {"kimi_audio"}:
            model = "kimi_audio"
        if isinstance(model, str) and model in SPECIALIZED_FAMILIES:
            reason = _specialized(c, model)
            return {"status": "review", "detail": f"{model}: {reason} outside dense shape coverage"}
        if isinstance(model, str) and model in REVIEW_FAMILIES:
            return {
                "status": "review",
                "detail": f"{model}: architecture check does not cover this variant",
            }
        if not isinstance(model, str) or model not in FAMILIES:
            if families - {None}:
                return {
                    "status": "review",
                    "detail": "recognized architecture without matching model_type",
                }
            return {"status": "unsupported", "detail": "no supported model_type in config.json"}
        if families - {None, model}:
            raise Invalid("architectures conflicts with model_type")
        if (
            c.get("quantization_config") is not None
            or any(c.get(key) for key in ("num_local_experts", "num_experts", "n_routed_experts"))
            or c.get("add_cross_attention")
            or c.get("vision_config") is not None
            or (
                model == "chatglm"
                and (
                    c.get("ffn_hidden_size") is None
                    or c.get("pre_seq_len") is not None
                    or c.get("quantization_bit")
                    or _flag(c, "add_bias_linear")
                    or not _flag(c, "post_layer_norm", True)
                    or not _flag(c, "rmsnorm", True)
                )
            )
        ):
            return {
                "status": "review",
                "detail": f"{model}: architecture check does not cover this variant",
            }
        weights = _read(root, files)
        expected, layers = _expected(c, model, set(weights))
        dtype = c.get("dtype") or c.get("torch_dtype")
        declared = {"float16": "F16", "float32": "F32", "bfloat16": "BF16", "float64": "F64"}.get(
            str(dtype)
        )
        different = 0
        for name, shape in expected.items():
            if name not in weights:
                raise Invalid(f"{model}: missing {name}")
            actual, kind = weights[name]
            if actual != shape:
                raise Invalid(f"{name}: expected {shape}, got {actual[:8]}")
            if kind not in {"F16", "BF16", "F32", "F64"}:
                raise Invalid(f"{name}: expected a floating point weight, got {kind}")
            if declared and kind != declared:
                different += 1
        if tokenizer:
            _token_ids(root, _vocab(c, model))
        extra = sorted(weights.keys() - expected.keys())
        notes = []
        if None in families:
            notes.append("unrecognized architecture class")
        if c.get("tie_word_embeddings") is True and (
            {
                "lm_head.weight",
                "cls.predictions.decoder.weight",
                "transformer.output_layer.weight",
                "output_layer.weight",
            }
            & weights.keys()
        ):
            notes.append(
                "tied embeddings declared with a separate output matrix, values unverified"
            )
        if extra:
            notes.append(f"{len(extra)} unrecognized tensor(s), including {extra[0][:100]!r}")
        if different:
            notes.append(f"{different} tensor(s) differ from declared {declared}")
        detail = f"{model}: {layers} layers, {len(expected)} tensor shapes checked"
        if notes:
            return {"status": "review", "detail": detail + ", " + ", ".join(notes)}
        return {"status": "checked", "detail": detail}
    except (Invalid, headers.HeaderError, ValueError) as exc:
        return {"status": "invalid", "detail": str(exc)[:400]}
    except OSError:
        return {"status": "error", "detail": "cannot read config or weights"}
