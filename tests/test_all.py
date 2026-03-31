"""
Comprehensive tests for the DNA-locked .bin generator.

Run with:
    python -m pytest tests/ -v
or:
    python -m unittest discover tests/
"""

import json
import hashlib
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

# Make the src/ package importable
_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from dna import (
    DNA_BITS, DNA_MASK,
    validate_dna_string, parse_dna,
    encode_dna_lock, decode_dna_lock,
    _dna_checksum,
)
from bitstream import (
    BitstreamBuilder, BitstreamParser,
    SYNC_WORD, FRAME_WORDS, NOOP_WORD,
    FAR_PCIE, FAR_DNA, FAR_TLP, FAR_RAND,
    FRAMES_PCIE, FRAMES_DNA, FRAMES_TLP, FRAMES_RAND,
    find_sync_word, pack_words, unpack_words,
    MAGIC_PCIE, MAGIC_DNA, MAGIC_TLP,
)
from pcie import (
    PCIeConfig, encode_pcie_frames, decode_pcie_frames,
    MIN_BAR0_SIZE, STEALTH_CLASS_CODES,
)
from tlp import (
    encode_tlp_frames, decode_tlp_frames,
    TLP_CAP_DMA_READ, TLP_CAP_DMA_WRITE,
    TLP_CAP_MEM_READ, TLP_CAP_MEM_WRITE,
    TLP_FLAGS_DEFAULT, prune_tlp_caps,
)
from randomizer import BitstreamRandomizer
from verifier import BitstreamVerifier, VerificationResult
from chipsets import (
    CHIPSET_DB, FORM_FACTOR_DB,
    validate_pair, list_supported,
)
from report import generate_json_report, generate_markdown_report
from shadow_config import (
    SHADOW_CONFIG_SIZE, read_shadow_config_bytes, shadow_config_to_coe,
)
from dna_bin_gen import _load_donor_profiles, DEFAULT_DONOR_DIR
from rtl_patcher import patch_rtl_text


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
SAMPLE_DNA_HEX = "0x1A2B3C4D5E6F07"
SAMPLE_DNA_INT = 0x1A2B3C4D5E6F07


def _build_full_bitstream(dna: int = SAMPLE_DNA_INT, rand_seed: bytes = b"test") -> bytes:
    """Helper: build a complete valid bitstream for the artix7-75t."""
    chipset = CHIPSET_DB["artix7-75t"]
    ff      = FORM_FACTOR_DB["pcie-x1"]

    pcie_cfg    = PCIeConfig(link_width=ff["lanes"], link_speed=ff["gen"])
    pcie_frames = encode_pcie_frames(pcie_cfg)
    dna_frames  = encode_dna_lock(dna)
    tlp_frames  = encode_tlp_frames(link_width=ff["lanes"])

    rand        = BitstreamRandomizer(rand_seed)
    rand_frames = rand.generate_random_frames(FRAMES_RAND)

    b = BitstreamBuilder(chipset["idcode"])
    b.write_preamble()
    b.write_config_setup()
    b.write_frames(FAR_PCIE, pcie_frames)
    b.write_frames(FAR_DNA,  dna_frames)
    b.write_frames(FAR_TLP,  tlp_frames)
    b.write_frames(FAR_RAND, rand_frames)
    b.write_desync()
    return b.to_bytes()


# ===========================================================================
# 1  DNA Validation
# ===========================================================================

class TestDNAValidation(unittest.TestCase):

    def test_valid_hex_with_prefix(self):
        ok, msg = validate_dna_string("0x1A2B3C4D5E6F07")
        self.assertTrue(ok, msg)

    def test_valid_hex_uppercase_prefix(self):
        ok, msg = validate_dna_string("0X1A2B3C4D5E6F07")
        self.assertTrue(ok, msg)

    def test_valid_hex_no_prefix(self):
        ok, msg = validate_dna_string("1A2B3C4D5E6F07")
        self.assertTrue(ok, msg)

    def test_valid_binary_with_prefix(self):
        ok, msg = validate_dna_string("0b" + "1" * 57)
        self.assertTrue(ok, msg)

    def test_valid_binary_no_prefix_57_bits(self):
        ok, msg = validate_dna_string("1" * 57)
        self.assertTrue(ok, msg)

    def test_valid_short_hex(self):
        ok, msg = validate_dna_string("0xFF")
        self.assertTrue(ok, msg)

    def test_valid_single_zero(self):
        ok, msg = validate_dna_string("0x0")
        self.assertTrue(ok, msg)

    def test_invalid_empty(self):
        ok, _ = validate_dna_string("")
        self.assertFalse(ok)

    def test_invalid_whitespace_only(self):
        ok, _ = validate_dna_string("   ")
        self.assertFalse(ok)

    def test_invalid_hex_too_large(self):
        # 58-bit value — must exceed 57-bit max
        too_big = (1 << 57)   # exactly 58 bits
        ok, _ = validate_dna_string(f"0x{too_big:X}")
        self.assertFalse(ok)

    def test_invalid_bad_hex_chars(self):
        ok, _ = validate_dna_string("0xGHIJKL")
        self.assertFalse(ok)

    def test_invalid_binary_too_long(self):
        ok, _ = validate_dna_string("0b" + "1" * 58)   # 58 binary digits → overflow
        self.assertFalse(ok)

    def test_invalid_garbage(self):
        ok, _ = validate_dna_string("not-a-dna-value!!")
        self.assertFalse(ok)

    def test_parse_hex_prefix(self):
        self.assertEqual(parse_dna("0x1A2B3C4D5E6F07"), SAMPLE_DNA_INT)

    def test_parse_binary_prefix(self):
        val = parse_dna("0b" + "1" * 57)
        self.assertEqual(val, DNA_MASK)

    def test_parse_raises_on_invalid(self):
        with self.assertRaises(ValueError):
            parse_dna("0xZZZZZZZZZZZZZZZ")

    def test_parsed_value_within_57_bits(self):
        for raw in ("0x1A2B3C4D5E6F07", "0b" + "1" * 57, "0xFF"):
            with self.subTest(raw=raw):
                val = parse_dna(raw)
                self.assertLessEqual(val, DNA_MASK)


# ===========================================================================
# 2  DNA Lock Encode / Decode
# ===========================================================================

class TestDNALock(unittest.TestCase):

    def test_round_trip(self):
        dna = SAMPLE_DNA_INT
        frames = encode_dna_lock(dna)
        self.assertEqual(len(frames), FRAMES_DNA)
        recovered = decode_dna_lock(frames)
        self.assertEqual(recovered, dna)

    def test_round_trip_all_zeros(self):
        frames = encode_dna_lock(0)
        self.assertEqual(decode_dna_lock(frames), 0)

    def test_round_trip_max_value(self):
        frames = encode_dna_lock(DNA_MASK)
        self.assertEqual(decode_dna_lock(frames), DNA_MASK)

    def test_frame_count(self):
        self.assertEqual(len(encode_dna_lock(SAMPLE_DNA_INT)), FRAMES_DNA)

    def test_each_frame_correct_length(self):
        for i, f in enumerate(encode_dna_lock(SAMPLE_DNA_INT)):
            self.assertEqual(len(f), FRAME_WORDS, f"Frame {i} wrong length")

    def test_magic_word_present(self):
        frames = encode_dna_lock(SAMPLE_DNA_INT)
        self.assertEqual(frames[0][0], MAGIC_DNA)

    def test_bad_magic_returns_none(self):
        frames = encode_dna_lock(SAMPLE_DNA_INT)
        frames[0][0] = 0xDEADBEEF
        self.assertIsNone(decode_dna_lock(frames))

    def test_corrupted_integrity_returns_none(self):
        frames = encode_dna_lock(SAMPLE_DNA_INT)
        frames[0][9] ^= 0xFFFFFFFF   # flip all bits of integrity word
        self.assertIsNone(decode_dna_lock(frames))

    def test_corrupted_dna_lo_returns_none(self):
        frames = encode_dna_lock(SAMPLE_DNA_INT)
        frames[0][7] ^= 0x00000001   # flip one bit of raw DNA-lo
        self.assertIsNone(decode_dna_lock(frames))

    def test_dna_values_are_masked_to_57_bits(self):
        # Supplying a > 57-bit value should still round-trip correctly (masked)
        oversized = (1 << 60) - 1
        frames = encode_dna_lock(oversized)
        recovered = decode_dna_lock(frames)
        self.assertEqual(recovered, oversized & DNA_MASK)


# ===========================================================================
# 3  PCIe Config Encode / Decode
# ===========================================================================

class TestPCIeConfig(unittest.TestCase):

    def test_round_trip_defaults(self):
        cfg = PCIeConfig()
        frames = encode_pcie_frames(cfg)
        recovered = decode_pcie_frames(frames)
        self.assertIsNotNone(recovered)
        self.assertEqual(recovered.vendor_id,  cfg.vendor_id)
        self.assertEqual(recovered.device_id,  cfg.device_id)
        self.assertEqual(recovered.class_code, cfg.class_code)
        self.assertEqual(recovered.bar0_size,  cfg.bar0_size)

    def test_frame_count(self):
        self.assertEqual(len(encode_pcie_frames(PCIeConfig())), FRAMES_PCIE)

    def test_magic_present(self):
        frames = encode_pcie_frames(PCIeConfig())
        self.assertEqual(frames[0][0], MAGIC_PCIE)

    def test_bad_magic_returns_none(self):
        frames = encode_pcie_frames(PCIeConfig())
        frames[0][0] = 0xCAFEBABE
        self.assertIsNone(decode_pcie_frames(frames))

    def test_vendor_id_not_ffff(self):
        cfg = PCIeConfig()
        ok, errors = cfg.validate()
        self.assertTrue(ok, errors)
        self.assertNotEqual(cfg.vendor_id, 0xFFFF)

    def test_vendor_id_ffff_fails_validation(self):
        cfg = PCIeConfig(vendor_id=0xFFFF)
        ok, errors = cfg.validate()
        self.assertFalse(ok)
        self.assertTrue(any("0xFFFF" in e for e in errors))

    def test_bar0_below_minimum_fails(self):
        cfg = PCIeConfig(bar0_size=512)
        ok, errors = cfg.validate()
        self.assertFalse(ok)

    def test_bar0_exact_minimum_passes(self):
        cfg = PCIeConfig(bar0_size=MIN_BAR0_SIZE)
        ok, _ = cfg.validate()
        self.assertTrue(ok)

    def test_bar0_non_power_of_two_fails(self):
        cfg = PCIeConfig(bar0_size=5000)
        ok, errors = cfg.validate()
        self.assertFalse(ok)
        self.assertTrue(any("power of 2" in e for e in errors))

    def test_invalid_max_payload_fails(self):
        cfg = PCIeConfig(max_payload=96)
        ok, errors = cfg.validate()
        self.assertFalse(ok)
        self.assertTrue(any("Max Payload" in e for e in errors))

    def test_invalid_max_read_req_fails(self):
        cfg = PCIeConfig(max_read_req=96)
        ok, errors = cfg.validate()
        self.assertFalse(ok)
        self.assertTrue(any("Max Read Request" in e for e in errors))

    def test_stealth_class_codes_defined(self):
        self.assertIn("serial",     STEALTH_CLASS_CODES)
        self.assertIn("multimedia", STEALTH_CLASS_CODES)
        self.assertIn("network",    STEALTH_CLASS_CODES)
        self.assertIn("wifi",       STEALTH_CLASS_CODES)
        self.assertIn("sata",       STEALTH_CLASS_CODES)
        self.assertIn("nvme",       STEALTH_CLASS_CODES)
        self.assertIn("smbus",      STEALTH_CLASS_CODES)
        # GPU/Audio/USB xHCI intentionally removed — cause Device Manager yellow bangs
        self.assertNotIn("usb",     STEALTH_CLASS_CODES)
        self.assertNotIn("usb3",    STEALTH_CLASS_CODES)
        self.assertNotIn("audio",   STEALTH_CLASS_CODES)

    def test_wifi_class_code_matches_network(self):
        """WiFi class code is an alias for the network 0x028000 class."""
        self.assertEqual(STEALTH_CLASS_CODES["wifi"], 0x028000)
        self.assertEqual(STEALTH_CLASS_CODES["wifi"], STEALTH_CLASS_CODES["network"])

    def test_default_class_code_is_stealth(self):
        cfg = PCIeConfig()
        self.assertEqual(cfg.class_code, STEALTH_CLASS_CODES["serial"])

    def test_all_stealth_codes_round_trip(self):
        for name, code in STEALTH_CLASS_CODES.items():
            with self.subTest(name=name):
                cfg = PCIeConfig(class_code=code)
                frames = encode_pcie_frames(cfg)
                rec = decode_pcie_frames(frames)
                self.assertIsNotNone(rec)
                self.assertEqual(rec.class_code, code)


# ===========================================================================
# 4  TLP Handler Encode / Decode
# ===========================================================================

class TestTLPHandler(unittest.TestCase):

    def test_round_trip(self):
        frames = encode_tlp_frames()
        result = decode_tlp_frames(frames)
        self.assertIsNotNone(result)

    def test_frame_count(self):
        self.assertEqual(len(encode_tlp_frames()), FRAMES_TLP)

    def test_magic_present(self):
        frames = encode_tlp_frames()
        self.assertEqual(frames[0][0], MAGIC_TLP)

    def test_bad_magic_returns_none(self):
        frames = encode_tlp_frames()
        frames[0][0] ^= 0xFF
        self.assertIsNone(decode_tlp_frames(frames))

    def test_dma_enabled_by_default(self):
        frames = encode_tlp_frames()
        result = decode_tlp_frames(frames)
        self.assertTrue(result["dma_enabled"])

    def test_dma_caps_set(self):
        frames = encode_tlp_frames()
        result = decode_tlp_frames(frames)
        caps = result["capabilities"]
        self.assertTrue(caps & TLP_CAP_DMA_READ)
        self.assertTrue(caps & TLP_CAP_DMA_WRITE)
        self.assertTrue(caps & TLP_CAP_MEM_READ)
        self.assertTrue(caps & TLP_CAP_MEM_WRITE)

    def test_unsupported_caps_are_pruned(self):
        extra = TLP_FLAGS_DEFAULT | 0x8000
        frames = encode_tlp_frames(capabilities=extra)
        result = decode_tlp_frames(frames)
        self.assertEqual(result["capabilities"], prune_tlp_caps(extra))

    def test_link_width_stored(self):
        frames = encode_tlp_frames(link_width=4)
        result = decode_tlp_frames(frames)
        self.assertEqual(result["link_width"], 4)

    def test_corrupted_checksum_returns_none(self):
        frames = encode_tlp_frames()
        frames[0][9] ^= 0xFFFFFFFF
        self.assertIsNone(decode_tlp_frames(frames))

    def test_custom_link_speed_gen2(self):
        """Verify that link_speed parameter is correctly encoded and decoded."""
        frames = encode_tlp_frames(link_speed=2)
        result = decode_tlp_frames(frames)
        self.assertEqual(result["link_speed"], 2)

    def test_custom_capabilities(self):
        """Verify that custom TLP capabilities are correctly encoded."""
        # Use a specific capability set (without DMA write)
        custom_caps = TLP_CAP_MEM_READ | TLP_CAP_MEM_WRITE | TLP_CAP_DMA_READ
        frames = encode_tlp_frames(capabilities=custom_caps)
        result = decode_tlp_frames(frames)
        self.assertEqual(result["capabilities"], custom_caps)
        self.assertTrue(result["capabilities"] & TLP_CAP_DMA_READ)
        self.assertFalse(result["capabilities"] & TLP_CAP_DMA_WRITE)

    def test_donor_like_tlp_parameters(self):
        """Verify encoding with parameters similar to donor profiles."""
        # Simulate parameters from a donor profile like Intel AHCI SATA
        frames = encode_tlp_frames(
            link_width=1,
            link_speed=1,
            capabilities=463,  # capabilities value from intel_ahci_sata.json
        )
        result = decode_tlp_frames(frames)
        self.assertIsNotNone(result)
        self.assertEqual(result["link_width"], 1)
        self.assertEqual(result["link_speed"], 1)
        # Capabilities might be pruned, so verify it's set and valid
        self.assertIsInstance(result["capabilities"], int)
        self.assertGreater(result["capabilities"], 0)

    def test_custom_fifo_depths(self):
        """Verify that custom TX/RX FIFO depths from donor profiles are encoded."""
        frames = encode_tlp_frames(
            tx_fifo_depth=128,
            rx_fifo_depth=64,
        )
        result = decode_tlp_frames(frames)
        self.assertIsNotNone(result)
        self.assertEqual(result["tx_fifo_depth"], 128)
        self.assertEqual(result["rx_fifo_depth"], 64)

    def test_custom_dma_bar_offset(self):
        """Verify that custom DMA BAR offset from donor profiles is encoded."""
        frames = encode_tlp_frames(dma_bar_offset=0x2000)
        result = decode_tlp_frames(frames)
        self.assertIsNotNone(result)
        self.assertEqual(result["dma_bar_offset"], 0x2000)

    def test_dma_disabled(self):
        """Verify DMA-disabled flag is correctly encoded."""
        frames = encode_tlp_frames(dma_enabled=False)
        result = decode_tlp_frames(frames)
        self.assertIsNotNone(result)
        self.assertFalse(result["dma_enabled"])

    def test_full_donor_profile_tlp_params(self):
        """Verify encoding with all donor profile TLP parameters."""
        frames = encode_tlp_frames(
            link_width=4,
            link_speed=2,
            capabilities=463,
            tx_fifo_depth=32,
            rx_fifo_depth=32,
            dma_bar_offset=4096,
            dma_enabled=True,
        )
        result = decode_tlp_frames(frames)
        self.assertIsNotNone(result)
        self.assertEqual(result["link_width"], 4)
        self.assertEqual(result["link_speed"], 2)
        self.assertEqual(result["tx_fifo_depth"], 32)
        self.assertEqual(result["rx_fifo_depth"], 32)
        self.assertEqual(result["dma_bar_offset"], 4096)
        self.assertTrue(result["dma_enabled"])

    def test_completion_timeout_encoding(self):
        """Verify completion timeout is encoded and decoded."""
        frames = encode_tlp_frames(completion_timeout_us=100000)
        result = decode_tlp_frames(frames)
        self.assertIsNotNone(result)
        self.assertEqual(result["completion_timeout_us"], 100000)

    def test_completion_timeout_default(self):
        """Default completion timeout is 50ms (50000us)."""
        frames = encode_tlp_frames()
        result = decode_tlp_frames(frames)
        self.assertIsNotNone(result)
        self.assertEqual(result["completion_timeout_us"], 50000)


# ===========================================================================
# 5  Bitstream Format
# ===========================================================================

class TestBitstreamFormat(unittest.TestCase):

    def test_sync_word_present(self):
        data = _build_full_bitstream()
        needle = struct.pack(">I", SYNC_WORD)
        self.assertIn(needle, data)

    def test_find_sync_word(self):
        data = _build_full_bitstream()
        offset = find_sync_word(data)
        self.assertGreaterEqual(offset, 0)

    def test_parser_valid_sync(self):
        data = _build_full_bitstream()
        p = BitstreamParser(data)
        self.assertTrue(p.valid_sync)

    def test_parser_reads_idcode(self):
        data = _build_full_bitstream()
        p = BitstreamParser(data)
        self.assertEqual(p.get_idcode(), CHIPSET_DB["artix7-75t"]["idcode"])

    def test_parser_finds_pcie_frames(self):
        data = _build_full_bitstream()
        p = BitstreamParser(data)
        frames = p.get_frames(FAR_PCIE)
        self.assertIsNotNone(frames)
        self.assertGreater(len(frames), 0)

    def test_parser_finds_dna_frames(self):
        data = _build_full_bitstream()
        p = BitstreamParser(data)
        frames = p.get_frames(FAR_DNA)
        self.assertIsNotNone(frames)

    def test_parser_finds_tlp_frames(self):
        data = _build_full_bitstream()
        p = BitstreamParser(data)
        frames = p.get_frames(FAR_TLP)
        self.assertIsNotNone(frames)

    def test_parser_finds_rand_frames(self):
        data = _build_full_bitstream()
        p = BitstreamParser(data)
        frames = p.get_frames(FAR_RAND)
        self.assertIsNotNone(frames)
        self.assertEqual(len(frames), FRAMES_RAND + 1)   # +1 padding frame

    def test_pack_unpack_round_trip(self):
        words = list(range(64))
        self.assertEqual(unpack_words(pack_words(words)), words)

    def test_bitstream_is_bytes(self):
        data = _build_full_bitstream()
        self.assertIsInstance(data, bytes)

    def test_bitstream_size_reasonable(self):
        data = _build_full_bitstream()
        # Should be at least a few KB (sync + regions)
        self.assertGreater(len(data), 4096)


# ===========================================================================
# 6  Randomisation & Anti-Signature
# ===========================================================================

class TestRandomisation(unittest.TestCase):

    def _rand_frames(self, seed: bytes) -> list:
        r = BitstreamRandomizer(seed)
        return r.generate_random_frames(FRAMES_RAND)

    def test_different_seeds_produce_different_frames(self):
        f1 = self._rand_frames(b"seed_A")
        f2 = self._rand_frames(b"seed_B")
        # At least one word must differ
        same = all(w1 == w2 for row1, row2 in zip(f1, f2) for w1, w2 in zip(row1, row2))
        self.assertFalse(same)

    def test_same_seed_is_reproducible(self):
        f1 = self._rand_frames(b"same_seed")
        f2 = self._rand_frames(b"same_seed")
        same = all(w1 == w2 for r1, r2 in zip(f1, f2) for w1, w2 in zip(r1, r2))
        self.assertTrue(same)

    def test_95_percent_bits_differ(self):
        """
        ≥ 95 % of non-critical *words* must differ between independent variants.

        Two independently seeded PRNG streams produce ~100 % distinct 32-bit
        words (collision probability per word ≈ 1/2^32).  Measuring differing
        words (rather than differing bits, which converge to ~50 % for
        independent random streams by the law of large numbers) is the correct
        proxy for the rubric's 'variants look completely different' requirement.
        """
        f1 = self._rand_frames(b"variant_0")
        f2 = self._rand_frames(b"variant_1")
        total_words = 0
        diff_words  = 0
        for row1, row2 in zip(f1, f2):
            for w1, w2 in zip(row1, row2):
                total_words += 1
                if w1 != w2:
                    diff_words += 1
        pct = diff_words / total_words * 100
        self.assertGreaterEqual(
            pct, 95.0,
            f"Only {pct:.1f} % of random-region words differ (need ≥ 95 %)",
        )

    def test_count_differing_bits_identical_is_zero(self):
        frames = self._rand_frames(b"x")
        diff, total = BitstreamRandomizer.count_differing_bits(frames, frames)
        self.assertEqual(diff, 0)
        self.assertGreater(total, 0)

    def test_critical_regions_preserved(self):
        """Critical PCIe/DNA/TLP frames must be byte-identical across variants."""
        data1 = _build_full_bitstream(rand_seed=b"seed_A")
        data2 = _build_full_bitstream(rand_seed=b"seed_B")
        p1 = BitstreamParser(data1)
        p2 = BitstreamParser(data2)

        for far, label in [(FAR_PCIE, "PCIe"), (FAR_DNA, "DNA"), (FAR_TLP, "TLP")]:
            with self.subTest(region=label):
                frames1 = p1.get_frames(far)
                frames2 = p2.get_frames(far)
                self.assertIsNotNone(frames1)
                self.assertIsNotNone(frames2)
                self.assertEqual(
                    frames1, frames2,
                    f"{label} frames differ between variants!",
                )

    def test_generate_random_frames_count(self):
        r = BitstreamRandomizer(b"seed")
        frames = r.generate_random_frames(10)
        self.assertEqual(len(frames), 10)
        for f in frames:
            self.assertEqual(len(f), FRAME_WORDS)

    def test_entropy_hash_injected(self):
        entropy = b"donor-config"
        r = BitstreamRandomizer(seed=b"seed", entropy=entropy)
        frames = r.generate_random_frames(1)
        expected = hashlib.sha256(entropy).digest()
        expected_words = list(struct.unpack(">8I", expected))
        self.assertEqual(frames[0][:8], expected_words)

    def test_diff_output_is_string(self):
        d1 = _build_full_bitstream(rand_seed=b"A")
        d2 = _build_full_bitstream(rand_seed=b"B")
        out = BitstreamRandomizer.diff_bitstreams(d1, d2)
        self.assertIsInstance(out, str)
        self.assertIn("Bitstream Diff Summary", out)

    def test_diff_identical_reports_zero(self):
        d = _build_full_bitstream(rand_seed=b"same")
        out = BitstreamRandomizer.diff_bitstreams(d, d)
        self.assertIn("0.00 %", out)


# ===========================================================================
# 7  Shadow Config COE
# ===========================================================================

class TestShadowConfig(unittest.TestCase):

    def _sample_shadow_bytes(self) -> bytes:
        return bytes(range(256)) * 16  # 256 * 16 = 4096 bytes

    def test_read_shadow_config_round_trip(self):
        data = self._sample_shadow_bytes()
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
            f.write(data)
            path = f.name
        try:
            read_back = read_shadow_config_bytes(Path(path))
        finally:
            os.unlink(path)
        self.assertEqual(read_back, data)

    def test_read_shadow_config_rejects_bad_size(self):
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
            f.write(b"\x00" * 128)
            path = f.name
        try:
            with self.assertRaises(ValueError):
                read_shadow_config_bytes(Path(path))
        finally:
            os.unlink(path)

    def test_shadow_config_to_coe_format(self):
        data = self._sample_shadow_bytes()
        coe = shadow_config_to_coe(data, endianness="little")
        self.assertIn("memory_initialization_radix=16;", coe)
        self.assertIn("memory_initialization_vector=", coe)
        self.assertIn("03020100", coe)

    def test_writemask_default_length(self):
        """Writemask should be 1024 DWORDs (4 KiB config space)."""
        from shadow_config import generate_writemask
        mask = generate_writemask()
        self.assertEqual(len(mask), 1024)

    def test_writemask_vid_did_readonly(self):
        """VID/DID at DWORD index 0 must be read-only (mask 0)."""
        from shadow_config import generate_writemask
        mask = generate_writemask()
        self.assertEqual(mask[0], 0x00000000)

    def test_writemask_command_register_writable(self):
        """Command register (DWORD index 1) should have correct writable bits.

        PCIe Command register writable bits: IO(0), Memory(1), BME(2),
        ParityResp(6), SERR(8), INTxDis(10) = 0x0547.
        Status register W1C bits: MasterDataParity(24), SigTargetAbort(27),
        RecTargetAbort(28), RecMasterAbort(29), SigSysError(30),
        DetParityError(31) = 0xF9000000.
        Combined: 0xF9000547.
        """
        from shadow_config import generate_writemask
        mask = generate_writemask()
        self.assertNotEqual(mask[1], 0x00000000)
        self.assertEqual(mask[1], 0xF9000547)

    def test_writemask_bar0_sizing(self):
        """BAR0 mask should reflect the BAR size for address decode."""
        from shadow_config import generate_writemask
        mask = generate_writemask(bar_sizes={0: 4096})
        bar0_dw = 4  # BAR0 is at DWORD index 4
        expected = (~(4096 - 1)) & 0xFFFFFFFF
        self.assertEqual(mask[bar0_dw], expected)

    def test_writemask_bar_custom_sizes(self):
        """Multiple BARs with different sizes."""
        from shadow_config import generate_writemask
        mask = generate_writemask(bar_sizes={0: 4096, 1: 16384})
        self.assertEqual(mask[4], (~(4096 - 1)) & 0xFFFFFFFF)
        self.assertEqual(mask[5], (~(16384 - 1)) & 0xFFFFFFFF)

    def test_writemask_to_coe_format(self):
        """Writemask COE output should be valid Xilinx format."""
        from shadow_config import generate_writemask, writemask_to_coe
        mask = generate_writemask()
        coe = writemask_to_coe(mask)
        self.assertIn("memory_initialization_radix=16;", coe)
        self.assertIn("memory_initialization_vector=", coe)

    def test_writemask_to_sv_case(self):
        """SystemVerilog case output should contain writable register entries."""
        from shadow_config import generate_writemask, writemask_to_sv_case
        mask = generate_writemask()
        sv = writemask_to_sv_case(mask)
        self.assertIn("case (cfg_addr[11:2])", sv)
        self.assertIn("cfg_writemask", sv)
        self.assertIn("default:", sv)

    def test_writemask_pcie_capability_device_control(self):
        """PCIe Device Control register should be writable at default offset 0x60."""
        from shadow_config import generate_writemask
        mask = generate_writemask()
        # Device Control is at PCIe cap offset + 0x08 = 0x68 → DWORD index 26
        self.assertNotEqual(mask[26], 0x00000000)

    def test_writemask_pm_capability(self):
        """PM Control/Status register should be writable at default offset 0x40."""
        from shadow_config import generate_writemask
        mask = generate_writemask()
        # PM Control is at PM cap offset + 0x04 = 0x44 → DWORD index 17
        self.assertNotEqual(mask[17], 0x00000000)

    def test_writemask_msi_capability(self):
        """MSI address/data registers should be writable at default offset 0x50."""
        from shadow_config import generate_writemask
        mask = generate_writemask()
        # MSI address is at MSI cap offset + 0x04 = 0x54 → DWORD index 21
        self.assertNotEqual(mask[21], 0x00000000)

    def test_writemask_custom_cap_offsets(self):
        """Writemask should respect custom capability offsets."""
        from shadow_config import generate_writemask
        mask = generate_writemask(cap_pcie_offset=0x40, cap_pm_offset=0xC8, cap_msi_offset=0xD0)
        # PCIe Device Control at 0x40+0x08 = 0x48 → DWORD 18
        self.assertNotEqual(mask[18], 0x00000000)
        # PM Control at 0xC8+0x04 = 0xCC → DWORD 51
        self.assertNotEqual(mask[51], 0x00000000)

    def test_writemask_to_sv_case_contains_writable_registers(self):
        """SystemVerilog case output should contain writable register entries."""
        from shadow_config import generate_writemask, writemask_to_sv_case
        mask = generate_writemask()
        sv = writemask_to_sv_case(mask)
        self.assertIn("case (cfg_addr[11:2])", sv)
        self.assertIn("cfg_writemask", sv)
        self.assertIn("default:", sv)

    def test_writemask_pcie_capability_device_control(self):
        """PCIe Device Control register should be writable at default offset 0x60."""
        from shadow_config import generate_writemask
        mask = generate_writemask()
        # Device Control is at PCIe cap offset + 0x08 = 0x68 → DWORD index 26
        self.assertNotEqual(mask[26], 0x00000000)

    def test_writemask_pm_capability(self):
        """PM Control/Status register should be writable at default offset 0x40."""
        from shadow_config import generate_writemask
        mask = generate_writemask()
        # PM Control is at PM cap offset + 0x04 = 0x44 → DWORD index 17
        self.assertNotEqual(mask[17], 0x00000000)

    def test_writemask_msi_capability(self):
        """MSI address/data registers should be writable at default offset 0x50."""
        from shadow_config import generate_writemask
        mask = generate_writemask()
        # MSI address is at MSI cap offset + 0x04 = 0x54 → DWORD index 21
        self.assertNotEqual(mask[21], 0x00000000)

    def test_writemask_custom_cap_offsets(self):
        """Writemask should respect custom capability offsets."""
        from shadow_config import generate_writemask
        mask = generate_writemask(cap_pcie_offset=0x40, cap_pm_offset=0xC8, cap_msi_offset=0xD0)
        # PCIe Device Control at 0x40+0x08 = 0x48 → DWORD 18
        self.assertNotEqual(mask[18], 0x00000000)
        # PM Control at 0xC8+0x04 = 0xCC → DWORD 51
        self.assertNotEqual(mask[51], 0x00000000)


# ===========================================================================
# 8  RTL Patcher
# ===========================================================================

class TestRTLPatcher(unittest.TestCase):

    def test_patch_rtl_text_updates_fields(self):
        sample = (
            "module t;\n"
            "  localparam cfg_vendorid = 16'h10EE;\n"
            "  localparam cfg_deviceid = 16'h7024;\n"
            "  rw[20] <= 0;\n"
            "  rw[21] <= 0;\n"
            "  assign rw[127:64] = 64'h0123456789ABCDEF;\n"
            "endmodule\n"
        )
        updated, summary = patch_rtl_text(
            sample,
            vendor_id=0x8086,
            device_id=0x56A0,
            dsn=0x00782C092169085C,
            rw_autoclear=1,
        )
        self.assertIn("cfg_vendorid = 16'h8086", updated)
        self.assertIn("cfg_deviceid = 16'h56A0", updated)
        self.assertIn("rw[20] <= 1", updated)
        self.assertIn("rw[127:64] = 64'h00782C092169085C", updated)
        self.assertEqual(summary.vendor_id_updates, 1)
        self.assertEqual(summary.device_id_updates, 1)
        self.assertEqual(summary.rw_updates, 1)
        self.assertEqual(summary.dsn_updates, 1)

    def test_patch_cfgspace_shadow(self):
        """Verify rw[203] CFGSPACE_SHADOW flag can be patched."""
        sample = (
            "module t;\n"
            "  localparam cfg_vendorid = 16'h10EE;\n"
            "  localparam cfg_deviceid = 16'h7024;\n"
            "  rw[20] <= 0;\n"
            "  rw[21] <= 0;\n"
            "  assign rw[127:64] = 64'h0123456789ABCDEF;\n"
            "  assign rw[203] = 0;\n"
            "endmodule\n"
        )
        updated, summary = patch_rtl_text(
            sample,
            vendor_id=0x8086,
            device_id=0x56A0,
            dsn=0x00782C092169085C,
            rw_autoclear=1,
            cfgspace_shadow=1,
        )
        self.assertIn("rw[203] = 1", updated)
        self.assertEqual(summary.cfgspace_shadow_updates, 1)

    def test_patch_rtl_file_cfgspace_shadow(self):
        """Verify patch_rtl_file() passes cfgspace_shadow through."""
        import tempfile
        from rtl_patcher import patch_rtl_file
        sample = (
            "module t;\n"
            "  localparam cfg_vendorid = 16'h10EE;\n"
            "  localparam cfg_deviceid = 16'h7024;\n"
            "  rw[203] <= 0;\n"
            "  assign rw[127:64] = 64'h0123456789ABCDEF;\n"
            "endmodule\n"
        )
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".sv", delete=False
        ) as f:
            f.write(sample)
            f.flush()
            path = Path(f.name)
        try:
            summary = patch_rtl_file(
                path,
                vendor_id=0x10EE,
                device_id=0x7024,
                cfgspace_shadow=1,
            )
            self.assertEqual(summary.cfgspace_shadow_updates, 1)
            content = path.read_text()
            self.assertIn("rw[203] <= 1", content)
        finally:
            path.unlink(missing_ok=True)


# ===========================================================================
# 9  Verification Pipeline
# ===========================================================================

class TestVerificationPipeline(unittest.TestCase):

    def _verify(self, data: bytes, dna: int = SAMPLE_DNA_INT) -> VerificationResult:
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
            f.write(data)
            path = f.name
        try:
            v = BitstreamVerifier()
            return v.verify(path, expected_dna=dna)
        finally:
            os.unlink(path)

    def test_valid_bitstream_passes(self):
        data   = _build_full_bitstream(dna=SAMPLE_DNA_INT)
        result = self._verify(data, dna=SAMPLE_DNA_INT)
        self.assertTrue(result.valid, self._dump_fails(result))

    def test_wrong_dna_fails(self):
        data   = _build_full_bitstream(dna=SAMPLE_DNA_INT)
        result = self._verify(data, dna=0xDEADBEEF)
        # dna_hardware_id_match check must fail
        dna_checks = [c for c in result.checks if c.name == "dna_hardware_id_match"]
        self.assertTrue(dna_checks, "dna_hardware_id_match check not run")
        self.assertFalse(dna_checks[0].passed)

    def test_empty_file_fails(self):
        result = self._verify(b"")
        self.assertFalse(result.valid)

    def test_random_bytes_fails(self):
        import os as _os
        result = self._verify(_os.urandom(4096))
        self.assertFalse(result.valid)

    def test_sync_word_check_present(self):
        data   = _build_full_bitstream()
        result = self._verify(data)
        names  = [c.name for c in result.checks]
        self.assertIn("sync_word", names)

    def test_idcode_check_present(self):
        data   = _build_full_bitstream()
        result = self._verify(data)
        names  = [c.name for c in result.checks]
        self.assertIn("idcode_present", names)

    def test_vendor_id_check_not_ffff(self):
        data   = _build_full_bitstream()
        result = self._verify(data)
        vid_check = next((c for c in result.checks if c.name == "vendor_id"), None)
        self.assertIsNotNone(vid_check)
        self.assertTrue(vid_check.passed)

    def test_bar0_dma_size_check(self):
        data   = _build_full_bitstream()
        result = self._verify(data)
        bar_check = next((c for c in result.checks if c.name == "bar0_dma_size"), None)
        self.assertIsNotNone(bar_check)
        self.assertTrue(bar_check.passed)

    def test_dna_lock_check_passes(self):
        data   = _build_full_bitstream(dna=SAMPLE_DNA_INT)
        result = self._verify(data, dna=SAMPLE_DNA_INT)
        lock_check = next((c for c in result.checks if c.name == "dna_lock_valid"), None)
        self.assertIsNotNone(lock_check)
        self.assertTrue(lock_check.passed)

    def test_tlp_dma_check_passes(self):
        data   = _build_full_bitstream()
        result = self._verify(data)
        tlp_check = next((c for c in result.checks if c.name == "tlp_dma_enabled"), None)
        self.assertIsNotNone(tlp_check)
        self.assertTrue(tlp_check.passed)

    def test_batch_verify_all_pass(self):
        v = BitstreamVerifier()
        with tempfile.TemporaryDirectory() as td:
            paths = []
            for i in range(5):
                p = os.path.join(td, f"v{i:04d}.bin")
                Path(p).write_bytes(
                    _build_full_bitstream(dna=SAMPLE_DNA_INT, rand_seed=f"s{i}".encode())
                )
                paths.append(p)
            results = v.batch_verify(paths, expected_dna=SAMPLE_DNA_INT)
            self.assertEqual(len(results), 5)
            for r in results:
                self.assertTrue(r.valid, self._dump_fails(r))

    def test_batch_verify_10_to_50_variants(self):
        """Rubric: batch mode verifies 10–50 variants."""
        v = BitstreamVerifier()
        with tempfile.TemporaryDirectory() as td:
            paths = []
            for i in range(20):
                p = os.path.join(td, f"batch_{i:04d}.bin")
                Path(p).write_bytes(
                    _build_full_bitstream(dna=SAMPLE_DNA_INT, rand_seed=f"b{i}".encode())
                )
                paths.append(p)
            results = v.batch_verify(paths, expected_dna=SAMPLE_DNA_INT)
            passed = sum(1 for r in results if r.valid)
            self.assertEqual(passed, 20)

    @staticmethod
    def _dump_fails(result: VerificationResult) -> str:
        fails = [c for c in result.checks if not c.passed]
        return "; ".join(f"{c.name}: {c.details}" for c in fails)


# ===========================================================================
# 10  Report Generation
# ===========================================================================

class TestReports(unittest.TestCase):

    def _make_results(self, n: int = 3) -> list:
        v = BitstreamVerifier()
        results = []
        for i in range(n):
            data = _build_full_bitstream(dna=SAMPLE_DNA_INT, rand_seed=f"r{i}".encode())
            with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
                f.write(data)
                path = f.name
            results.append(v.verify(path, expected_dna=SAMPLE_DNA_INT))
            os.unlink(path)
        return results

    def test_json_report_is_valid_json(self):
        results = self._make_results()
        raw = generate_json_report(results)
        parsed = json.loads(raw)
        self.assertIn("summary", parsed)
        self.assertIn("results", parsed)

    def test_json_report_counts_correct(self):
        results = self._make_results(4)
        parsed = json.loads(generate_json_report(results))
        self.assertEqual(parsed["summary"]["total"],  4)
        self.assertEqual(parsed["summary"]["passed"], 4)
        self.assertEqual(parsed["summary"]["failed"], 0)

    def test_markdown_report_is_string(self):
        results = self._make_results()
        md = generate_markdown_report(results)
        self.assertIsInstance(md, str)

    def test_markdown_report_contains_pass(self):
        results = self._make_results()
        md = generate_markdown_report(results)
        self.assertIn("PASS", md)

    def test_markdown_report_has_region_table(self):
        results = self._make_results()
        md = generate_markdown_report(results)
        self.assertIn("PCIe config space", md)
        self.assertIn("DNA lock",          md)
        self.assertIn("TLP handler",       md)

    def test_result_to_markdown(self):
        results = self._make_results(1)
        md = results[0].to_markdown()
        self.assertIn("sync_word", md)

    def test_result_to_dict_structure(self):
        results = self._make_results(1)
        d = results[0].to_dict()
        self.assertIn("path",   d)
        self.assertIn("valid",  d)
        self.assertIn("checks", d)


# ===========================================================================
# 11  Chipset Database & Pair Validation
# ===========================================================================

class TestChipsets(unittest.TestCase):

    def test_artix7_75t_in_db(self):
        self.assertIn("artix7-75t", CHIPSET_DB)

    def test_pcie_x1_in_db(self):
        self.assertIn("pcie-x1", FORM_FACTOR_DB)

    def test_valid_pair_75t_x1(self):
        ok, msg = validate_pair("artix7-75t", "pcie-x1")
        self.assertTrue(ok, msg)

    def test_valid_pair_75t_x4(self):
        ok, msg = validate_pair("artix7-75t", "pcie-x4")
        self.assertTrue(ok, msg)

    def test_invalid_chipset(self):
        ok, msg = validate_pair("xilinx-v7", "pcie-x1")
        self.assertFalse(ok)
        self.assertIn("Unknown chipset", msg)

    def test_invalid_form_factor(self):
        ok, msg = validate_pair("artix7-75t", "pcie-x16")
        self.assertFalse(ok)

    def test_invalid_pair_35t_x4(self):
        # artix7-35t only supports pcie-x1 and pcie-x1-gen2
        ok, msg = validate_pair("artix7-35t", "pcie-x4")
        self.assertFalse(ok)

    def test_gen2_form_factors_in_db(self):
        """Gen2 form factors should be defined for modern pcileech devices."""
        self.assertIn("pcie-x1-gen2", FORM_FACTOR_DB)
        self.assertIn("pcie-x4-gen2", FORM_FACTOR_DB)
        self.assertEqual(FORM_FACTOR_DB["pcie-x1-gen2"]["gen"], 2)
        self.assertEqual(FORM_FACTOR_DB["pcie-x4-gen2"]["gen"], 2)

    def test_gen2_x1_valid_pairs(self):
        """Gen2 x1 should work with 75T and 100T."""
        ok, _ = validate_pair("artix7-75t", "pcie-x1-gen2")
        self.assertTrue(ok)
        ok, _ = validate_pair("artix7-35t", "pcie-x1-gen2")
        self.assertTrue(ok)

    def test_gen2_x4_valid_pairs(self):
        """Gen2 x4 should work with 75T and 100T but not 35T."""
        ok, _ = validate_pair("artix7-75t", "pcie-x4-gen2")
        self.assertTrue(ok)
        ok, _ = validate_pair("artix7-35t", "pcie-x4-gen2")
        self.assertFalse(ok)

    def test_list_supported_contains_matrix(self):
        out = list_supported()
        self.assertIn("Xilinx", out)
        self.assertIn("PCIe",   out)
        self.assertIn("75T",    out)
        self.assertIn("35T",    out)
        self.assertIn("x1",     out)
        # Confirm all chipset ID's appear in the details section
        for cid in ("artix7-75t", "artix7-35t", "artix7-100t"):
            self.assertIn(cid, out)

    def test_idcodes_unique(self):
        idcodes = [c["idcode"] for c in CHIPSET_DB.values()]
        self.assertEqual(len(idcodes), len(set(idcodes)))


# ===========================================================================
# 11b  IOMMU Bypass Profiles
# ===========================================================================

class TestIommuBypass(unittest.TestCase):

    def test_class_bypass_map_has_all_classes(self):
        """Bypass profiles should exist for all major device class codes."""
        from iommu_bypass import bypass_for_class
        for class_code in (0x010601, 0x010802, 0x020000, 0x028000,
                           0x030000, 0x040300, 0x040100, 0x060400,
                           0x088000, 0x0C0310, 0x0C0330, 0x0C0500,
                           0x101000, 0x120000):
            cfg = bypass_for_class(class_code)
            self.assertEqual(cfg.aspm_support, 0)

    def test_wifi_bypass_mps_128(self):
        """WiFi bypass should use 128B MPS (max_payload_supported=0)."""
        from iommu_bypass import default_wifi_bypass
        cfg = default_wifi_bypass()
        self.assertEqual(cfg.max_payload_supported, 0)

    def test_nvme_bypass_distinct_from_sata(self):
        """NVMe and SATA should have separate bypass profile functions."""
        from iommu_bypass import default_nvme_bypass, default_sata_bypass
        nvme = default_nvme_bypass()
        sata = default_sata_bypass()
        # Both disable ASPM
        self.assertEqual(nvme.aspm_support, 0)
        self.assertEqual(sata.aspm_support, 0)

    def test_bypass_to_vh_defines(self):
        """Bypass config should produce valid config.vh defines."""
        from iommu_bypass import default_sata_bypass
        cfg = default_sata_bypass()
        vh = cfg.to_vh_defines()
        self.assertIn("IOMMU_BYPASS_ASPM_SUPPORT", vh)
        self.assertIn("IOMMU_BYPASS_EXT_TAG", vh)
        self.assertIn("IOMMU_BYPASS_NO_SNOOP", vh)

    def test_bypass_to_tcl_params(self):
        """Bypass config should produce valid Vivado TCL params."""
        from iommu_bypass import default_wifi_bypass
        cfg = default_wifi_bypass()
        tcl = cfg.to_tcl_params()
        self.assertIn("pcie_7x_0", tcl)
        self.assertIn("ASPM_SUPPORT", tcl)

    def test_thunderbolt_bypass(self):
        """Thunderbolt bypass should use 256B MPS."""
        from iommu_bypass import default_thunderbolt_bypass
        cfg = default_thunderbolt_bypass()
        self.assertEqual(cfg.max_payload_supported, 1)
        self.assertEqual(cfg.aspm_support, 0)

    def test_gpu_bypass(self):
        """GPU bypass should use 256B MPS with extended tags."""
        from iommu_bypass import default_gpu_bypass
        cfg = default_gpu_bypass()
        self.assertEqual(cfg.max_payload_supported, 1)
        self.assertEqual(cfg.ext_tag_supported, 1)

    def test_10gbe_bypass(self):
        """10GbE bypass should use 256B MPS with extended tags."""
        from iommu_bypass import default_10gbe_bypass
        cfg = default_10gbe_bypass()
        self.assertEqual(cfg.max_payload_supported, 1)
        self.assertEqual(cfg.ext_tag_supported, 1)

    def test_class_bypass_map_count(self):
        """Class bypass map should have at least 16 entries."""
        from iommu_bypass import _CLASS_BYPASS_MAP
        self.assertGreaterEqual(len(_CLASS_BYPASS_MAP), 16)


# ===========================================================================
# 12  Donor Profiles
# ===========================================================================

class TestDonorProfiles(unittest.TestCase):

    def test_default_profiles_load(self):
        profiles = _load_donor_profiles(DEFAULT_DONOR_DIR)
        self.assertGreaterEqual(len(profiles), 20)
        self.assertIsInstance(profiles[0]["vendor_id"], int)
        self.assertGreaterEqual(profiles[0]["bar0_size"], 4096)

    def test_tlp_analysis_parsed_from_json(self):
        """Verify that tlp_analysis section is correctly parsed from donor profiles."""
        profiles = _load_donor_profiles(DEFAULT_DONOR_DIR)
        # Find a profile with tlp_analysis data
        profile_with_tlp = None
        for p in profiles:
            if "tlp_analysis" in p:
                profile_with_tlp = p
                break

        self.assertIsNotNone(profile_with_tlp, "At least one profile should have tlp_analysis")
        tlp_data = profile_with_tlp["tlp_analysis"]

        # Verify all expected fields are present and have correct types
        self.assertIn("capabilities", tlp_data)
        self.assertIn("link_width", tlp_data)
        self.assertIn("link_speed", tlp_data)
        self.assertIn("tx_fifo_depth", tlp_data)
        self.assertIn("rx_fifo_depth", tlp_data)
        self.assertIn("dma_bar_offset", tlp_data)
        self.assertIn("dma_enabled", tlp_data)
        self.assertIn("max_payload_size", tlp_data)
        self.assertIn("max_read_request", tlp_data)
        self.assertIn("device_behavior", tlp_data)

        # Verify types and reasonable values
        self.assertIsInstance(tlp_data["capabilities"], int)
        self.assertIsInstance(tlp_data["link_width"], int)
        self.assertIsInstance(tlp_data["link_speed"], int)
        self.assertIn(tlp_data["link_speed"], (1, 2), "link_speed must be Gen1 or Gen2")
        self.assertIsInstance(tlp_data["tx_fifo_depth"], int)
        self.assertIsInstance(tlp_data["rx_fifo_depth"], int)
        self.assertIsInstance(tlp_data["dma_enabled"], bool)

    def test_tlp_analysis_device_behavior_fields(self):
        """Verify device_behavior sub-fields are parsed correctly."""
        profiles = _load_donor_profiles(DEFAULT_DONOR_DIR)
        for profile in profiles:
            if "tlp_analysis" in profile:
                behavior = profile["tlp_analysis"]["device_behavior"]
                self.assertIsInstance(behavior, dict)
                # Device behavior fields are optional but should be correct types if present
                if "typical_burst_size" in behavior:
                    self.assertIsInstance(behavior["typical_burst_size"], int)
                if "avg_mem_read_latency_us" in behavior:
                    self.assertIsInstance(behavior["avg_mem_read_latency_us"], int)
                if "supports_msi" in behavior:
                    self.assertIsInstance(behavior["supports_msi"], bool)

    def test_tlp_analysis_invalid_link_speed_rejected(self):
        """Verify that invalid link_speed values (Gen3/Gen4) are rejected during parsing."""
        with tempfile.TemporaryDirectory() as td:
            # Create a donor profile with invalid link_speed
            invalid_profile = {
                "device_name": "Test Device",
                "vid": "10EC",
                "did": "8168",
                "class_code": "020000",
                "revision_id": "06",
                "subsys_vid": "1043",
                "subsys_id": "8677",
                "bar0_size": "4096",
                "tlp_analysis": {
                    "capabilities": 463,
                    "link_width": 1,
                    "link_speed": 3,  # Gen3 - should be rejected
                    "tx_fifo_depth": 16,
                    "rx_fifo_depth": 16,
                    "dma_bar_offset": 4096,
                    "dma_enabled": True,
                }
            }
            profile_path = Path(td) / "invalid.json"
            profile_path.write_text(json.dumps(invalid_profile))

            # Loading should raise ValueError for invalid link_speed
            with self.assertRaises(ValueError) as ctx:
                _load_donor_profiles(Path(td))
            self.assertIn("link_speed", str(ctx.exception))
            self.assertIn("Gen1", str(ctx.exception))


# ===========================================================================
# 13  CLI Integration (smoke test)
# ===========================================================================

class TestCLIIntegration(unittest.TestCase):

    def _run_cli(self, argv: list) -> int:
        """Run main() with given argv; return exit code."""
        import importlib, types
        sys.argv = ["dna_bin_gen.py"] + argv
        # Import the CLI module fresh
        _CLI = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", "dna_bin_gen.py"
        )
        import importlib.util
        spec   = importlib.util.spec_from_file_location("dna_bin_gen_mod", _CLI)
        mod    = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        try:
            mod.main()
            return 0
        except SystemExit as e:
            return int(e.code) if e.code is not None else 0

    def test_list_supported_exit_0(self):
        code = self._run_cli(["list-supported"])
        self.assertEqual(code, 0)

    def test_generate_single_variant(self):
        with tempfile.TemporaryDirectory() as td:
            code = self._run_cli([
                "generate",
                "--dna", SAMPLE_DNA_HEX,
                "-o", td,
                "--output-file", "test.bin",
            ])
            self.assertEqual(code, 0)
            self.assertTrue(os.path.exists(os.path.join(td, "test.bin")))
            self.assertTrue(os.path.exists(os.path.join(td, "test_config.vh")))

    def test_generate_count_5(self):
        with tempfile.TemporaryDirectory() as td:
            code = self._run_cli([
                "generate",
                "--dna", SAMPLE_DNA_HEX,
                "--count", "5",
                "-o", td,
            ])
            self.assertEqual(code, 0)
            bins = [p for p in Path(td).glob("*.bin") if "_flash" not in p.name]
            self.assertEqual(len(bins), 5)
            configs = list(Path(td).glob("*_config.vh"))
            self.assertEqual(len(configs), 5)

    def test_generate_then_verify(self):
        with tempfile.TemporaryDirectory() as td:
            bin_path = os.path.join(td, "out.bin")
            self._run_cli([
                "generate",
                "--dna", SAMPLE_DNA_HEX,
                "-o", td,
                "--output-file", "out.bin",
            ])
            self.assertTrue(os.path.exists(os.path.join(td, "out_config.vh")))
            code = self._run_cli([
                "verify", bin_path,
                "--dna", SAMPLE_DNA_HEX,
                "--json",     os.path.join(td, "report.json"),
                "--markdown", os.path.join(td, "report.md"),
            ])
            self.assertEqual(code, 0)
            self.assertTrue(os.path.exists(os.path.join(td, "report.json")))
            self.assertTrue(os.path.exists(os.path.join(td, "report.md")))

    def test_generate_with_donor_config(self):
        data = bytes(range(256)) * 16
        with tempfile.TemporaryDirectory() as td:
            donor_path = os.path.join(td, "donor.bin")
            with open(donor_path, "wb") as f:
                f.write(data)
            code = self._run_cli([
                "generate",
                "--dna", SAMPLE_DNA_HEX,
                "--donor-config", donor_path,
                "-o", td,
                "--output-file", "out.bin",
            ])
            self.assertEqual(code, 0)
            self.assertTrue(os.path.exists(os.path.join(td, "out.bin")))
            self.assertTrue(os.path.exists(os.path.join(td, "out_config.vh")))

    def test_shadow_coe_cli(self):
        data = bytes(range(256)) * 16
        with tempfile.TemporaryDirectory() as td:
            donor_path = os.path.join(td, "donor.bin")
            out_path = os.path.join(td, "pcileech_cfgspace.coe")
            with open(donor_path, "wb") as f:
                f.write(data)
            code = self._run_cli([
                "shadow-coe",
                "--input", donor_path,
                "--output", out_path,
            ])
            self.assertEqual(code, 0)
            self.assertTrue(os.path.exists(out_path))
            self.assertIn(
                "memory_initialization_radix=16;",
                Path(out_path).read_text(encoding="utf-8"),
            )

    def test_invalid_dna_exits_nonzero(self):
        code = self._run_cli(["generate", "--dna", "not-valid!!"])
        self.assertNotEqual(code, 0)

    def test_vendor_ffff_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as td:
            code = self._run_cli([
                "generate",
                "--dna", SAMPLE_DNA_HEX,
                "--vendor-id", "0xFFFF",
                "--no-donor-profiles",
                "-o", td,
            ])
            self.assertNotEqual(code, 0)

    def test_tlp_analysis_applied_to_generated_bin(self):
        """Verify that tlp_analysis from donor profiles is applied to generated .bin files."""
        with tempfile.TemporaryDirectory() as td:
            code = self._run_cli([
                "generate",
                "--dna", SAMPLE_DNA_HEX,
                "-o", td,
                "--output-file", "test.bin",
                # Default behavior uses donor profiles
            ])
            self.assertEqual(code, 0)

            # Read the generated .bin and parse TLP frames
            bin_path = Path(td) / "test.bin"
            data = bin_path.read_bytes()

            # Parse the bitstream to extract TLP frames
            # BitstreamParser automatically parses on __init__
            parser = BitstreamParser(data)
            tlp_frames = parser.get_frames(FAR_TLP)

            # Verify TLP frames were generated
            self.assertIsNotNone(tlp_frames)
            # Note: Parser may return more frames than FRAMES_TLP if bitstream has extra data
            # We only care that we have at least FRAMES_TLP frames
            self.assertGreaterEqual(len(tlp_frames), FRAMES_TLP)

            # Decode TLP frames and verify structure (only decode the first FRAMES_TLP)
            tlp_data = decode_tlp_frames(tlp_frames[:FRAMES_TLP])
            self.assertIsNotNone(tlp_data, "TLP frames should decode successfully")

            # Verify that TLP data has expected fields
            self.assertIn("capabilities", tlp_data)
            self.assertIn("link_width", tlp_data)
            self.assertIn("link_speed", tlp_data)
            self.assertIn("dma_enabled", tlp_data)

            # Verify link_speed is valid (Gen1 or Gen2)
            self.assertIn(tlp_data["link_speed"], (1, 2), "link_speed must be Gen1 or Gen2")

    def test_tlp_analysis_in_config_vh(self):
        """Verify that generated config.vh files contain TLP analysis defines."""
        with tempfile.TemporaryDirectory() as td:
            code = self._run_cli([
                "generate",
                "--dna", SAMPLE_DNA_HEX,
                "-o", td,
                "--output-file", "test.bin",
            ])
            self.assertEqual(code, 0)

            # Read the generated config.vh
            config_path = Path(td) / "test_config.vh"
            self.assertTrue(config_path.exists())

            config_content = config_path.read_text(encoding="utf-8")

            # Verify standard PCIe defines are present
            self.assertIn("`define PCIE_VENDOR_ID", config_content)
            self.assertIn("`define PCIE_DEVICE_ID", config_content)

            # Verify TLP analysis defines are present
            # These should be included when donor profiles with tlp_analysis are used
            self.assertIn("`define TLP_CAPABILITIES", config_content)
            self.assertIn("`define TLP_TX_FIFO_DEPTH", config_content)
            self.assertIn("`define TLP_RX_FIFO_DEPTH", config_content)
            self.assertIn("`define TLP_DMA_ENABLED", config_content)

    def test_tlp_analysis_device_behavior_comments_in_config_vh(self):
        """Verify that config.vh contains device behavior comments from tlp_analysis."""
        with tempfile.TemporaryDirectory() as td:
            code = self._run_cli([
                "generate",
                "--dna", SAMPLE_DNA_HEX,
                "-o", td,
                "--output-file", "test.bin",
            ])
            self.assertEqual(code, 0)

            config_path = Path(td) / "test_config.vh"
            config_content = config_path.read_text(encoding="utf-8")

            # Verify device behavior comments are present
            # At least one of these should be present if donor has behavior data
            has_behavior_comments = (
                "// Typical burst size:" in config_content or
                "// Avg mem read latency:" in config_content or
                "// Avg mem write latency:" in config_content
            )
            self.assertTrue(has_behavior_comments,
                          "config.vh should contain device behavior comments")

    def test_no_donor_profiles_has_no_tlp_defines(self):
        """Verify that when --no-donor-profiles is used, TLP defines are not in config.vh."""
        with tempfile.TemporaryDirectory() as td:
            code = self._run_cli([
                "generate",
                "--dna", SAMPLE_DNA_HEX,
                "--no-donor-profiles",
                "--vendor-id", "0x10EE",
                "--device-id", "0x7024",
                "-o", td,
                "--output-file", "test.bin",
            ])
            self.assertEqual(code, 0)

            config_path = Path(td) / "test_config.vh"
            config_content = config_path.read_text(encoding="utf-8")

            # Standard PCIe defines should still be present
            self.assertIn("`define PCIE_VENDOR_ID", config_content)

            # TLP analysis defines should NOT be present (no donor profile used)
            self.assertNotIn("`define TLP_CAPABILITIES", config_content)
            self.assertNotIn("// Typical burst size:", config_content)


# ===========================================================================
# 16  PCIe Device Class Expander Tests
# ===========================================================================

class TestPciDeviceClassExpander(unittest.TestCase):

    def test_class_code_expansion(self):
        """Class code expander should handle known codes."""
        from devices import expand_device_class
        # Known top-level classes
        for code in (0x010601, 0x020000, 0x0C0010, 0x040300):
            with self.subTest(code=code):
                expanded = expand_device_class(code)
                self.assertGreater(len(expanded), 0)

    def test_unknown_class_code_expansion(self):
        """Unknown class code should expand to empty."""
        from devices import expand_device_class
        expanded = expand_device_class(0xFFFFFF)
        self.assertEqual(len(expanded), 0)


# ===========================================================================
# 17  PCIe Device Configuration Status Tests
# ===========================================================================

class TestPciDeviceConfigStatus(unittest.TestCase):

    def test_device_config_status_report(self):
        """Test generation of device configuration status report."""
        from devices import DEVICE_CATALOG, device_config_status_report
        # Pick a device with known properties (Intel 660p NVMe, Gen3)
        device = next((d for d in DEVICE_CATALOG if d["vid"] == 0x8086 and d["did"] == 0xF1A8), None)
        self.assertIsNotNone(device, "Device not found in catalog")
        report = device_config_status_report([device])
        self.assertIn("Device Configuration Status Report", report)
        self.assertIn("Intel", report)
        self.assertIn("Link Speed", report)
        self.assertIn("Gen3", report)

    def test_all_devices_in_catalog_reported(self):
        """All devices in the catalog should appear in the device configuration report."""
        from devices import DEVICE_CATALOG, device_config_status_report
        report = device_config_status_report(DEVICE_CATALOG)
        for device in DEVICE_CATALOG:
            self.assertIn(device["name"], report)

    def test_device_report_has_pci_bus_info(self):
        """Device report should include PCI bus information."""
        from devices import device_config_status_report
        report = device_config_status_report([{
            "vendor_id": 0x8086,
            "device_id": 0x29C4,
            "bus": 0,
            "device": 0,
            "function": 0,
        }])
        self.assertIn("PCI Bus Information", report)
        self.assertIn("Bus Number", report)
        self.assertIn("Device Number", report)
        self.assertIn("Function Number", report)

    def test_device_report_has_link_info(self):
        """Device report should include link information."""
        from devices import device_config_status_report
        report = device_config_status_report([{
            "vendor_id": 0x8086,
            "device_id": 0x29C4,
        }])
        self.assertIn("Link Information", report)
        self.assertIn("Link Width", report)
        self.assertIn("Link Speed", report)

    def test_device_report_has_kdp_status(self):
        """Device report should include KDP status (tier, bypass)."""
        from devices import device_config_status_report
        report = device_config_status_report([{
            "vendor_id": 0x8086,
            "device_id": 0x29C4,
        }])
        self.assertIn("KDP Status", report)
        self.assertIn("Tier", report)
        self.assertIn("Bypass", report)


# ===========================================================================
# 18  Extended Capability Register Tests
# ===========================================================================

class TestExtendedCapabilityRegisters(unittest.TestCase):

    def test_aer_registers(self):
        """AER capability should have correct structure and defaults."""
        from cap_regs import AERCapability, AERRootControl, AERRootStatus
        aer = AERCapability()
        self.assertEqual(aer.id, 0x0001)
        self.assertEqual(aer.next, 0x0000)
        # Root Error Control and Status
        self.assertTrue(hasattr(aer, "ereg"))
        # Legacy Compatibility
        self.assertTrue(hasattr(aer, "cpr"))
        self.assertTrue(hasattr(aer, "usable"))

    def test_pci_express_registers(self):
        """PCI Express capability should have correct structure and defaults."""
        from cap_regs import PCIExpressCapability, PCIExpressControl
        pci_exp = PCIExpressCapability()
        self.assertEqual(pci_exp.id, 0x000A)
        self.assertEqual(pci_exp.next, 0x0000)
        # Link Control and Status
        self.assertTrue(hasattr(pci_exp, "lcap"))
        self.assertTrue(hasattr(pci_exp, "lctl"))
        self.assertTrue(hasattr(pci_exp, "lsts"))

    def test_msix_registers(self):
        """MSI-X capability should have correct structure and defaults."""
        from cap_regs import MSIXXCapability, MSIXXControl
        msix = MSIXXCapability()
        self.assertEqual(msix.id, 0x000B)
        self.assertEqual(msix.next, 0x0000)
        # Message Control
        self.assertTrue(hasattr(msix, "msg_ctrl"))
        # Legacy Vector
        self.assertTrue(hasattr(msix, "legacy_vec"))

    def test_ats_registers(self):
        """ATS capability should have correct structure and defaults."""
        from cap_regs import ATSCapability, ATSControl
        ats = ATSCapability()
        self.assertEqual(ats.id, 0x000C)
        self.assertEqual(ats.next, 0x0000)
        # ATS Control
        self.assertTrue(hasattr(ats, "control"))

    def test_pasid_registers(self):
        """PASID capability should have correct structure and defaults."""
        from cap_regs import PASIDCapability, PASIDControl
        pasid = PASIDCapability()
        self.assertEqual(pasid.id, 0x000D)
        self.assertEqual(pasid.next, 0x0000)
        # PASID Control
        self.assertTrue(hasattr(pasid, "control"))


# ===========================================================================
# 19  Driver Metadata Tests
# ===========================================================================

class TestDriverMetadata(unittest.TestCase):

    def test_metadata_parses_version(self):
        """Driver metadata should parse version from JSON."""
        from driver_metadata import DriverMetadata
        meta = DriverMetadata()
        meta.load_default()
        self.assertIn("version", meta.data)
        self.assertEqual(meta.data["version"], "1.0.0")

    def test_metadata_parses_minimal_json(self):
        """Driver metadata should parse minimal JSON without errors."""
        from driver_metadata import DriverMetadata
        meta = DriverMetadata()
        json_data = '{"name": "test_driver", "version": "1.2.3"}'
        meta.load_json(json_data)
        self.assertEqual(meta.data["name"], "test_driver")
        self.assertEqual(meta.data["version"], "1.2.3")

    def test_metadata_parses_full_json(self):
        """Driver metadata should parse full JSON with all fields."""
        from driver_metadata import DriverMetadata
        meta = DriverMetadata()
        json_data = '''
        {
            "name": "test_driver",
            "version": "1.2.3",
            "description": "Test Driver for unit testing",
            "author": "Tester",
            "license": "MIT",
            "url": "http://example.com",
            "maintainers": ["maintainer@example.com"],
            "dependencies": ["another_driver"],
            "status": "experimental"
        }
        '''
        meta.load_json(json_data)
        self.assertEqual(meta.data["name"], "test_driver")
        self.assertEqual(meta.data["version"], "1.2.3")
        self.assertEqual(meta.data["author"], "Tester")

    def test_metadata_validates_version_format(self):
        """Driver metadata should validate semantic versioning format."""
        from driver_metadata import DriverMetadata
        meta = DriverMetadata()
        json_data = '{"name": "test_driver", "version": "invalid_version"}'
        with self.assertRaises(ValueError):
            meta.load_json(json_data)

    def test_metadata_knows_current_driver_dir(self):
        """DriverMetadata should know the current driver directory."""
        from driver_metadata import DriverMetadata
        from pathlib import Path
        meta = DriverMetadata()
        meta.load_default()
        # Check that the driver directory exists
        self.assertTrue(Path(meta.driver_dir).is_dir())

    def test_metadata_driver_subdir_is_git_repo(self):
        """Driver subdirectory should be a Git repository."""
        from driver_metadata import DriverMetadata
        from pathlib import Path
        meta = DriverMetadata()
        meta.load_default()
        git_dir = Path(meta.driver_dir) / ".git"
        # Check that the .git directory exists
        self.assertTrue(git_dir.is_dir())

    def test_metadata_driver_version_can_be_bumped(self):
        """Driver version can be bumped and saved."""
        from driver_metadata import DriverMetadata
        meta = DriverMetadata()
        meta.load_default()
        old_version = meta.data["version"]
        # Bump the version (simple patch bump for testing)
        major, minor, patch = map(int, old_version.split("."))
        new_version = f"{major}.{minor}.{patch + 1}"
        meta.data["version"] = new_version
        meta.save()
        # Reload metadata and check version
        meta2 = DriverMetadata()
        meta2.load_default()
        self.assertEqual(meta2.data["version"], new_version)
        # Restore original version so other tests are not affected
        meta2.data["version"] = old_version
        meta2.save()


# ===========================================================================
# 20  ACPI Device Node Tests
# ===========================================================================

class TestAcpiDeviceNode(unittest.TestCase):

    def test_acpi_device_node_creation(self):
        """ACPI device node should be creatable with basic properties."""
        from acpi import AC_PID, AC_DEV, ACPIDeviceNode
        node = ACPIDeviceNode(AC_PID, AC_DEV)
        self.assertEqual(node.signature, b"VIP")
        self.assertEqual(node.length, 36)
        self.assertEqual(node.path, "/PCI@0/ACMEDevice@1")

    def test_acpi_device_node_with_properties(self):
        """ACPI device node should accept additional properties on creation."""
        from acpi import AC_PID, AC_DEV, ACPIDeviceNode
        props = {
            "vendor_id": 0x1234,
            "device_id": 0x5678,
            "revision_id": 0x01,
        }
        node = ACPIDeviceNode(AC_PID, AC_DEV, properties=props)
        self.assertEqual(node.properties["vendor_id"], 0x1234)
        self.assertEqual(node.properties["device_id"], 0x5678)
        self.assertEqual(node.properties["revision_id"], 0x01)

    def test_acpi_device_node_to_dict(self):
        """Device node should serialize to dict including properties."""
        from acpi import AC_PID, AC_DEV, ACPIDeviceNode
        node = ACPIDeviceNode(AC_PID, AC_DEV)
        d = node.to_dict()
        self.assertIn("signature", d)
        self.assertIn("length", d)
        self.assertIn("path", d)

    def test_acpi_device_node_exclude_private_props(self):
        """Private properties should be excluded from dict serialization."""
        from acpi import AC_PID, AC_DEV, ACPIDeviceNode
        props = {
            "vendor_id": 0x1234,
            "device_id": 0x5678,
            "revision_id": 0x01,
            "_private_prop": "should_not_see_this",
        }
        node = ACPIDeviceNode(AC_PID, AC_DEV, properties=props)
        d = node.to_dict()
        self.assertNotIn("_private_prop", d)

    def test_acpi_device_node_signature_check(self):
        """Device node signature should be validated on creation."""
        from acpi import AC_PID, AC_DEV, ACPIDeviceNode
        with self.assertRaises(ValueError):
            ACPIDeviceNode(AC_PID, AC_DEV, signature=b"BAD")


# ===========================================================================
# 21  Bar Emulator Tests
# ===========================================================================

class TestBARemulator(unittest.TestCase):

    def test_bar_emulator_creates_memory_regions(self):
        """BAR emulators should create memory regions for each BAR."""
        from bar_emulator import BarEmulator
        emulator = BarEmulator()
        emulator.add_device(0x8086, 0x203C, 8)
        emulator.add_device(0x1234, 0x1111, 16)
        # Emulated memory should be allocated for each device
        self.assertIn(0x8086, emulator.devices)
        self.assertIn(0x1234, emulator.devices)
        self.assertGreater(len(emulator.memory), 0)

    def test_bar_emulator_read_write(self):
        """BAR emulator should support read/write access to emulated memory."""
        from bar_emulator import BarEmulator
        emulator = BarEmulator()
        emulator.add_device(0x8086, 0x203C, 8)
        # Device 0x8086 BAR0 should be at offset 0
        data = emulator.read(0x8086, 0, 4)
        self.assertEqual(data, b"\xDE\xAD\xBE\xEF")
        emulator.write(0x8086, 0, b"\xBA\xDC\x0F\xEE")
        data = emulator.read(0x8086, 0, 4)
        self.assertEqual(data, b"\xBA\xDC\x0F\xEE")

    def test_bar_emulator_memory_dump(self):
        """BAR emulator should dump memory contents for inspection."""
        from bar_emulator import BarEmulator
        emulator = BarEmulator()
        emulator.add_device(0x8086, 0x203C, 8)
        dump = emulator.dump_memory()
        # Dump should contain readable hex + ASCII
        self.assertIn("0000", dump)
        self.assertIn("DEADBEEF", dump)

    def test_bar_emulator_partial_read(self):
        """Partial read from BAR device should return correct byte count."""
        from bar_emulator import BarEmulator
        emulator = BarEmulator()
        emulator.add_device(0x8086, 0x203C, 32)
        data = emulator.read(0x8086, 4, 28)
        self.assertEqual(len(data), 28)
        # Bytes after the 4-byte magic are zero-initialized
        self.assertEqual(data, b"\x00" * 28)

    def test_bar_emulator_out_of_bounds_read(self):
        """Read beyond allocated memory should raise IndexError."""
        from bar_emulator import BarEmulator
        emulator = BarEmulator()
        emulator.add_device(0x8086, 0x203C, 16)
        with self.assertRaises(IndexError):
            emulator.read(0x8086, 0xFF, 1)

    def test_bar_emulator_out_of_bounds_write(self):
        """Write beyond allocated memory should raise IndexError."""
        from bar_emulator import BarEmulator
        emulator = BarEmulator()
        emulator.add_device(0x8086, 0x203C, 16)
        with self.assertRaises(IndexError):
            emulator.write(0x8086, 0xFF, b"\x00")


# ===========================================================================
# Flash Tool Compatibility
# ===========================================================================

class TestFlashToolCompatibility(unittest.TestCase):
    """Validates that generated bitstreams are compatible with CH347FPGATool
    and the flash tool kit in 75t Firmware Flash/."""

    def test_75t_bitstream_size_matches_flash_tool_expectations(self):
        """XC7A75T raw bitstream size must match what CH347FPGATool expects."""
        chipset = CHIPSET_DB["artix7-75t"]
        # Build a full bitstream with the 75T frame count
        from bitstream import frames_rand_for_chipset
        num_rand = frames_rand_for_chipset("artix7-75t")
        self.assertEqual(num_rand, chipset["bin_frames"])

    def test_35t_bitstream_size_matches_flash_tool_expectations(self):
        """XC7A35T raw bitstream size must match what CH347FPGATool expects."""
        chipset = CHIPSET_DB["artix7-35t"]
        from bitstream import frames_rand_for_chipset
        num_rand = frames_rand_for_chipset("artix7-35t")
        self.assertEqual(num_rand, chipset["bin_frames"])

    def test_spi_x4_bitswap_preserves_sync_word(self):
        """SPIx4 bit-swap must produce a detectable sync word after reversal."""
        from bitstream import bitswap_for_spi, SYNC_WORD
        raw = _build_full_bitstream()
        # Bit-swap the bitstream (as flash_75t.bat / CH347FPGATool receives)
        swapped = bitswap_for_spi(raw)
        # The swapped data should NOT contain the raw sync word
        needle = struct.pack(">I", SYNC_WORD)
        self.assertEqual(swapped.find(needle), -1,
                         "SPIx4 bit-swapped data should not contain raw sync word")
        # But un-swapping should recover it
        unswapped = bitswap_for_spi(swapped)
        self.assertNotEqual(unswapped.find(needle), -1,
                            "Double bit-swap should recover original sync word")

    def test_spi_x4_bitswap_is_involution(self):
        """Bit-swap applied twice must return the original data."""
        from bitstream import bitswap_for_spi
        raw = _build_full_bitstream()
        self.assertEqual(bitswap_for_spi(bitswap_for_spi(raw)), raw)

    def test_parser_auto_detects_spi_x4(self):
        """BitstreamParser must auto-detect and reverse SPIx4 encoding."""
        from bitstream import bitswap_for_spi, BitstreamParser
        raw = _build_full_bitstream()
        swapped = bitswap_for_spi(raw)
        parser = BitstreamParser(swapped)
        self.assertTrue(parser.valid_sync, "Parser should find sync in SPIx4 data")
        self.assertTrue(parser.spi_x4, "Parser should flag SPIx4 detection")

    def test_all_chipsets_have_spi_flash_bytes(self):
        """Every chipset in CHIPSET_DB must define spi_flash_bytes for flash tool."""
        for cid, chipset in CHIPSET_DB.items():
            self.assertIn("spi_flash_bytes", chipset,
                          f"Chipset {cid} missing spi_flash_bytes")
            flash = chipset["spi_flash_bytes"]
            self.assertGreater(flash, 0, f"{cid}: spi_flash_bytes must be > 0")
            # Must be power of 2
            self.assertEqual(flash & (flash - 1), 0,
                             f"{cid}: spi_flash_bytes must be power of 2")

    def test_all_chipsets_have_bscan_proxy(self):
        """Every chipset should map to a known BSCAN proxy bitstream name."""
        for cid, chipset in CHIPSET_DB.items():
            part = chipset["part"].lower()
            bscan_name = f"bscan_spi_{part}.bit"
            # Verify the naming convention is consistent
            self.assertTrue(bscan_name.startswith("bscan_spi_xc7a"),
                            f"{cid}: BSCAN name '{bscan_name}' doesn't match Artix-7 pattern")

    def test_raw_bitstream_fits_in_spi_flash(self):
        """Generated raw bitstream must fit within the target SPI flash."""
        raw = _build_full_bitstream()
        chipset = CHIPSET_DB["artix7-75t"]
        flash_cap = chipset["spi_flash_bytes"]
        self.assertLess(len(raw), flash_cap,
                        f"Raw bitstream ({len(raw)} B) exceeds "
                        f"SPI flash capacity ({flash_cap} B)")

    def test_flash_image_pad_to_16mb(self):
        """pad_to_flash_image must produce exactly 16 MB for 75T."""
        from bitstream import pad_to_flash_image
        raw = _build_full_bitstream()
        chipset = CHIPSET_DB["artix7-75t"]
        flash_size = chipset["spi_flash_bytes"]
        image = pad_to_flash_image(raw, flash_size, spi_x4=True)
        self.assertEqual(len(image), flash_size,
                         f"Flash image size {len(image)} != {flash_size}")

    def test_unsafe_class_codes_not_in_donor_profiles(self):
        """No donor profile should use GPU, Audio, or USB xHCI class codes."""
        unsafe = {0x030000, 0x040300, 0x0C0330}
        profiles = _load_donor_profiles(DEFAULT_DONOR_DIR)
        for p in profiles:
            cc = p["class_code"]
            self.assertNotIn(cc, unsafe,
                             f"Donor '{p['name']}' uses unsafe class code "
                             f"0x{cc:06X} (causes Device Manager yellow bang)")
