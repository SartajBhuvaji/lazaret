"""Strict GGUF parsing and the canonical rewrite."""

import struct
from pathlib import Path

import numpy as np
import pytest

from lazaret_ml.gguf_file import (
    ALIGNMENT,
    GGML_TYPES,
    GgufError,
    canonical_data,
    gaps,
    keep_metadata,
    parse,
    verify_canonical,
    write_canonical,
)
from weightfiles import NEG_ZERO, ONE, f32, gguf, q8_block

F32, Q8_0, Q4_0, Q2_K, IQ2_XXS, IQ1_M, MXFP4 = 0, 8, 2, 10, 16, 29, 39


def test_clean_file_rewrites_to_the_same_tensors(tmp_path: Path) -> None:
    source = gguf(
        tmp_path / "m.gguf", [("a", (4,), F32, f32(1, 2, 3, 4)), ("b", (2,), F32, f32(5, 6))]
    )
    hashes, cleanup = write_canonical(parse(source), source, tmp_path / "out.gguf")
    again, problems = verify_canonical(tmp_path / "out.gguf")
    assert problems == []
    assert again == hashes
    assert cleanup.negative_zero == cleanup.hidden_blocks == 0


def test_rewrite_clears_padding_trailing_bytes_and_hidden_blocks(tmp_path: Path) -> None:
    hidden = q8_block(0, b"secret message in a zero block!!")
    blocks = q8_block(ONE, bytes(range(32))) + hidden + q8_block(NEG_ZERO, b"\x01" * 32)
    source = gguf(
        tmp_path / "m.gguf",
        [("a", (2,), F32, f32(1, 2)), ("q", (96,), Q8_0, blocks)],
        alignment=64,
        kind_alignment=64,
        padding=b"\xaa",
        trailing=b"tail data",
    )
    parsed = parse(source)
    assert parsed.alignment == 64
    report = gaps(parsed, source)
    assert report.hidden_padding > 0
    assert report.trailing == report.trailing_nonzero == len(b"tail data")

    hashes, cleanup = write_canonical(parsed, source, tmp_path / "out.gguf")
    assert cleanup.hidden_blocks == 2
    assert cleanup.negative_zero == 1
    out = tmp_path / "out.gguf"
    assert b"secret" not in out.read_bytes()
    assert b"tail data" not in out.read_bytes()
    again, problems = verify_canonical(out)
    assert problems == []
    assert again == hashes
    rebuilt = parse(out)
    assert rebuilt.alignment == ALIGNMENT
    assert all(t.offset % ALIGNMENT == 0 for t in rebuilt.tensors)
    assert gaps(rebuilt, out).trailing == 0


def test_quants_under_a_nonzero_scale_are_kept() -> None:
    block = q8_block(ONE, bytes(range(32)))
    data, cleanup = canonical_data(block, GGML_TYPES[Q8_0])
    assert data == block
    assert cleanup.hidden_blocks == 0


def test_q4_1_keeps_its_min_when_the_scale_is_zero() -> None:
    block = struct.pack("<HH", 0, ONE) + b"\x55" * 16
    data, cleanup = canonical_data(block, GGML_TYPES[3])
    assert data == struct.pack("<HH", 0, ONE) + b"\0" * 16
    assert cleanup.hidden_blocks == 1


def test_q2_k_clears_only_the_nibbles_a_zero_scale_governs() -> None:
    block = bytearray(84)
    block[0:16] = b"\x5a" * 16  # low nibble follows d, high nibble follows dmin
    block[16:80] = b"\x11" * 64
    block[80:82] = struct.pack("<H", 0)  # d = 0
    block[82:84] = struct.pack("<H", ONE)  # dmin = 1
    data, cleanup = canonical_data(bytes(block), GGML_TYPES[Q2_K])
    out = np.frombuffer(data, dtype=np.uint8)
    assert bytes(out[0:16]) == b"\x50" * 16
    assert bytes(out[16:80]) == b"\0" * 64
    assert cleanup.hidden_blocks == 1


def test_unsupported_tensor_type_fails(tmp_path: Path) -> None:
    source = gguf(tmp_path / "m.gguf", [("q", (32,), MXFP4, b"\0" * 17)])
    with pytest.raises(GgufError, match="not supported for rebuild yet"):
        parse(source)


# Block sizes from llama.cpp's gguf-py GGML_QUANT_SIZES.
IQ_SIZES = {
    16: (256, 66),
    17: (256, 74),
    18: (256, 98),
    19: (256, 50),
    20: (32, 18),
    21: (256, 110),
    22: (256, 82),
    23: (256, 136),
    29: (256, 56),
    34: (256, 54),
    35: (256, 66),
}


@pytest.mark.parametrize("kind", sorted(IQ_SIZES))
def test_iq_and_tq_block_sizes(kind: int) -> None:
    assert (GGML_TYPES[kind].block, GGML_TYPES[kind].size) == IQ_SIZES[kind]


@pytest.mark.parametrize("kind", [16, 17, 18, 19, 20, 21, 22, 23, 34, 35])
def test_iq_zero_scale_blocks_are_cleared(kind: int) -> None:
    ggml = GGML_TYPES[kind]
    (at, ((begin, end),)) = ggml.layout.scales[0]  # type: ignore[union-attr]
    kept = bytearray(b"\x37" * ggml.size)
    kept[at : at + 2] = struct.pack("<H", ONE)
    zero = bytearray(b"\x37" * ggml.size)
    zero[at : at + 2] = struct.pack("<H", NEG_ZERO)
    data, cleanup = canonical_data(bytes(kept + zero), ggml)
    assert data[: ggml.size] == kept
    assert data[ggml.size :] == bytes(ggml.size)
    assert (cleanup.negative_zero, cleanup.hidden_blocks) == (1, 1)
    assert end - begin == ggml.size - 2


def iq1_m_block(scale: int, quants: bytes, sub: int) -> bytes:
    """56 bytes: 48 of quants, then four uint16 with a 12-bit sub-scale and one nibble of
    the fp16 scale each (lowest nibble first)."""
    words = [(sub & 0x0FFF) | (((scale >> (4 * k)) & 0xF) << 12) for k in range(4)]
    return quants + struct.pack("<4H", *words)


def test_iq1_m_scale_is_read_from_its_nibbles() -> None:
    ggml = GGML_TYPES[IQ1_M]
    kept = iq1_m_block(ONE, b"\x21" * 48, 0x0ABC)
    data, cleanup = canonical_data(kept, ggml)
    assert data == kept
    assert cleanup.hidden_blocks == 0
    for scale in (0, NEG_ZERO):
        data, cleanup = canonical_data(iq1_m_block(scale, b"hidden!!" * 6, 0x0ABC), ggml)
        assert data == bytes(56)
        assert cleanup.hidden_blocks == 1
        assert cleanup.negative_zero == (scale == NEG_ZERO)


def test_iq_tensor_rewrites_and_verifies(tmp_path: Path) -> None:
    blocks = struct.pack("<H", ONE) + bytes(range(64)) + struct.pack("<H", 0) + b"x" * 64
    source = gguf(tmp_path / "m.gguf", [("q", (512,), IQ2_XXS, blocks)])
    hashes, cleanup = write_canonical(parse(source), source, tmp_path / "out.gguf")
    assert cleanup.hidden_blocks == 1
    again, problems = verify_canonical(tmp_path / "out.gguf")
    assert problems == []
    assert again == hashes


def test_rows_must_fill_whole_blocks(tmp_path: Path) -> None:
    source = gguf(tmp_path / "m.gguf", [("q", (33,), Q4_0, b"\0" * 18)])
    with pytest.raises(GgufError, match="not a multiple"):
        parse(source)


def test_tensor_running_past_the_file_fails(tmp_path: Path) -> None:
    source = gguf(tmp_path / "m.gguf", [("a", (4,), F32, f32(1, 2, 3, 4))])
    source.write_bytes(source.read_bytes()[:-4])
    with pytest.raises(GgufError, match="past the end"):
        parse(source)


def test_overlapping_tensors_fail(tmp_path: Path) -> None:
    source = gguf(
        tmp_path / "m.gguf", [("a", (8,), F32, f32(*range(8))), ("b", (8,), F32, f32(*range(8)))]
    )
    raw = bytearray(source.read_bytes())
    # Point b at offset 0, on top of a.
    marker = struct.pack("<IQ", F32, 32)
    at = bytes(raw).index(marker)
    raw[at + 4 : at + 12] = struct.pack("<Q", 0)
    source.write_bytes(bytes(raw))
    with pytest.raises(GgufError, match="overlaps"):
        parse(source)


def test_duplicate_names_and_bad_alignment_fail(tmp_path: Path) -> None:
    dup = gguf(tmp_path / "d.gguf", [("a", (1,), F32, f32(1)), ("a", (1,), F32, f32(2))])
    with pytest.raises(GgufError, match="duplicate tensor name"):
        parse(dup)
    odd = gguf(tmp_path / "o.gguf", [("a", (1,), F32, f32(1))], kind_alignment=48, alignment=48)
    with pytest.raises(GgufError, match="power of two"):
        parse(odd)


def test_verify_flags_a_file_that_is_not_canonical(tmp_path: Path) -> None:
    source = gguf(tmp_path / "m.gguf", [("a", (2,), F32, f32(1, 2))], trailing=b"x")
    _, problems = verify_canonical(source)
    assert any("trailing" in p for p in problems)


def test_keep_metadata_follows_the_architecture(tmp_path: Path) -> None:
    source = gguf(
        tmp_path / "m.gguf",
        [("a", (2,), F32, f32(1, 2))],
        strings={"llama.x": "kept", "qwen2.x": "other arch", "quantize.imatrix.file": "f"},
    )
    kept, dropped = keep_metadata(parse(source).kv)
    assert [k for k, _ in kept] == ["general.architecture", "llama.x", "quantize.imatrix.file"]
    assert dropped == ["qwen2.x"]


def test_verify_flags_metadata_a_rebuild_leaves_out(tmp_path: Path) -> None:
    source = gguf(tmp_path / "m.gguf", [("a", (2,), F32, f32(1, 2))], strings={"zz.x": "y"})
    _, problems = verify_canonical(source)
    assert "1 metadata key(s) a rebuild leaves out" in problems
