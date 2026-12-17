"""Tests for scripts/bench/extract_benchmarks.py.

These lock the degeneracy filter and the extraction pipeline. The filter is the
part that matters: a model stuck in a repetition loop emits one token forever and
therefore posts the highest tok/s of any sample, so an unfiltered harness selects
for broken models. Every fixture below is a real capture from this project's own
logs.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sqlite3
import sys
import tempfile
import unittest
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "scripts" / "bench" / "extract_benchmarks.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("bench_extract", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules["bench_extract"] = module
    spec.loader.exec_module(module)
    return module


bench = _load_module()


class TestDegeneracyFilter(unittest.TestCase):
    LOOPS = {
        "token loop": "a Google Google Google Google Google Google Google Google Google Google",
        "code loop": "return return return return return return return return return return",
        "whitespace loop": "\\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\",
        "sentence loop": (
            "Paris. The capital of the United States is Washington,"
            "The capital of the United States is Washington,"
            "The capital of the United States is Washington,"
        ),
    }

    PROSE = {
        "encyclopedic": (
            "The capital of France is Paris, and the capital of Italy is Rome. "
            "The capital of Spain is Madrid and the capital of China is Beijing."
        ),
        "newsy": (
            " in the early 1900s, and the first computer was the first computer "
            "to be used in the United States. The first computer was the first"
        ),
    }

    def test_catches_sentence_loop_longer_than_the_period_window(self):
        # Real capture, RTX 3060 Ti, qwen3-0.6b-lb35-skeleton-140-q4_k.gguf,
        # 64 predicted tokens at temperature 0: the same 102-character sentence
        # twice in a row. It passes a period scan capped at 80 characters.
        text = (
            "The local runtime turns a workflow that was needed, and then a small quantes model into a small "
            "quantes model. The local runtime is a small quantes model, and then a small quantes model is "
            "needed. The local runtime is a small quantes model, and then a small quantes model is needed."
        )
        degenerate, unit = bench.is_degenerate(text)
        self.assertTrue(degenerate)
        self.assertTrue(unit)

    def test_repeated_short_sentences_are_not_over_rejected(self):
        text = (
            "Serve the skill locally. The runtime refuses a skill it was never trained on. "
            "That refusal is the product. Nothing here calls the cloud."
        )
        self.assertFalse(bench.is_degenerate(text)[0])

    def test_catches_observed_repetition_loops(self):
        for name, text in self.LOOPS.items():
            with self.subTest(name):
                degenerate, unit = bench.is_degenerate(text)
                self.assertTrue(degenerate, f"{name!r} should be rejected: {text[:60]!r}")
                self.assertTrue(unit, "a rejected sample must name its repeat unit")

    def test_passes_natural_prose(self):
        for name, text in self.PROSE.items():
            with self.subTest(name):
                self.assertFalse(bench.is_degenerate(text)[0], f"{name!r} was over-rejected")

    def test_catches_long_unit_repeated_twice_without_punctuation(self):
        # Realistic in a 64-token generation: a clause longer than the period
        # scan's cap, emitted twice, with no sentence terminator to split on.
        # Neither the period scan nor the sentence check can see this; the
        # whole-tail tiling check must.
        unit = "the assistant should not invent tool calls that were never trained and verified by the runtime "
        degenerate, unit_out = bench.is_degenerate(unit * 2)
        self.assertTrue(degenerate, "a 95-char clause emitted twice is a loop")
        self.assertIn("theassistant", unit_out)

        longer = ("the system refuses to act because the skill was never mastered and the ledger has no verified examples ")
        self.assertTrue(bench.is_degenerate(longer * 2)[0])

    def test_whitespace_only_output_is_a_loop(self):
        # A model emitting only newlines has stopped producing text; normalising
        # it away would let the sample through as clean.
        degenerate, unit = bench.is_degenerate("\n" * 32)
        self.assertTrue(degenerate)
        self.assertEqual(unit, "<whitespace>")

    def test_passes_prose_that_restates_a_clause(self):
        text = ("Build it once with the cloud. Build it once with the cloud and it runs forever.")
        self.assertFalse(bench.is_degenerate(text)[0])

    def test_short_text_is_not_judged(self):
        self.assertFalse(bench.is_degenerate("ok")[0])

    def test_section_header_is_not_a_completion(self):
        # `=== LABEL ===` is periodic, so without this guard every section title
        # would be classified as a degenerate completion.
        self.assertTrue(bench._is_section_header("=== VERIFY 32-STEP SKELETON ==="))
        self.assertFalse(bench._is_section_header("a Google Google Google"))


class TestExtraction(unittest.TestCase):
    def _make_db(self, rows):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        con = sqlite3.connect(tmp.name)
        con.execute(
            "CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT,"
            " tool_name TEXT, timestamp REAL, content TEXT)"
        )
        con.executemany(
            "INSERT INTO messages (id, session_id, role, tool_name, timestamp, content)"
            " VALUES (?,?,?,?,?,?)",
            rows,
        )
        con.commit()
        con.close()
        self.addCleanup(Path(tmp.name).unlink)
        return Path(tmp.name)

    def test_loop_and_clean_samples_are_separated(self):
        payload = {
            "output": (
                "=== BENCH ===\n"
                "a Google Google Google Google Google Google Google Google"
                "[prompt 5 tokens, 9.60 tok/s | generated 48 tokens, 279.55 tok/s]\n"
                "[prompt 128 tokens, 11909.01 tok/s | generated 64 tokens, 248.42 tok/s]\n"
                "qwen3 0.6B Q4_K - Medium, 10 threads\n"
            ),
            "exit_code": 0,
        }
        db = self._make_db([(1, "local-abc", "tool", "terminal", 0.0, json.dumps(payload))])
        rows = bench.extract(db)
        self.assertEqual(len(rows), 2)

        loop, clean = rows[0], rows[1]
        self.assertEqual(loop["status"], "DEGENERATE")
        self.assertEqual(loop["decode_tok_s"], 279.55)
        # The 128/64 row sits under `=== BENCH ===`: prefill/decode on filler with
        # no completion by design, so it is a bench-timing row, not a failed capture.
        self.assertEqual(clean["status"], "bench")
        self.assertEqual(clean["decode_tok_s"], 248.42)
        self.assertIn("Q4_K", clean["banner"])

    def test_perplexity_and_salient_are_extracted(self):
        payload = {
            "output": (
                "start_ppl=1778763.37 -> end_ppl=44.88 | elapsed=96.72s | vram=2911.7 MiB\n"
                "salient_out_err=0.24836 salient_cos=0.97957 (909ms)\n"
            )
        }
        db = self._make_db([(1, "local-abc", "tool", "terminal", 0.0, json.dumps(payload))])
        rows = {r["kind"]: r for r in bench.extract(db)}
        self.assertEqual(rows["perplexity"]["end_ppl"], 44.88)
        self.assertEqual(rows["perplexity"]["elapsed_s"], 96.72)
        self.assertEqual(rows["salient"]["salient_out_err"], 0.24836)

    def test_perplexity_keeps_timing_when_hid_mse_sits_between(self):
        # Real capture, gemeni msg 2013: hid_mse sits between end_ppl and elapsed,
        # which used to silently drop both timing fields.
        payload = {
            "output": (
                "140-step Skeleton Hybrid: start_ppl=1778763.37 -> end_ppl=44.88"
                " | hid_mse: 1.6199 -> 0.4088 | elapsed=96.72s | vram=2911.7 MiB\n"
            )
        }
        db = self._make_db([(1, "local-abc", "tool", "terminal", 0.0, json.dumps(payload))])
        rows = bench.extract(db)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["elapsed_s"], 96.72)
        self.assertEqual(rows[0]["vram_mib"], 2911.7)

    def test_ce_ppl_block_is_extracted(self):
        # Real capture, gemeni msg 2011: the LB trainer prints a three-line block.
        payload = {
            "output": (
                "start: loss=57.3806 ce_ppl=485165195.41 hid_mse=4.1369\n"
                "end  : loss=14.5842 ce_ppl=2046.52 hid_mse=0.6475 (drop 74.58%)\n"
                "vram : 3680.9 MiB | elapsed: 42.2s | tok/s: 247.3\n"
                "start: loss=33.5738 ce_ppl=18763930.86 hid_mse=1.7346\n"
                "end  : loss=13.2888 ce_ppl=793.07 hid_mse=0.5995 (drop 60.42%)\n"
                "vram : 2906.3 MiB | elapsed: 21.88s | tok/s: 477.0\n"
            )
        }
        db = self._make_db([(1, "local-abc", "tool", "terminal", 0.0, json.dumps(payload))])
        rows = bench.extract(db)
        self.assertEqual(len(rows), 2)
        first, second = rows
        self.assertEqual((first["start_ppl"], first["end_ppl"]), (485165195.41, 2046.52))
        self.assertEqual((first["elapsed_s"], first["vram_mib"]), (42.2, 3680.9))
        self.assertEqual((second["end_ppl"], second["elapsed_s"]), (793.07, 21.88))

    def test_openai_timings_json_is_a_throughput_row(self):
        # Real capture, gemeni msg 2118: llama-server's /v1/chat/completions reply
        # for Qwen4-35B-A3B. The rates are JSON fields, not the bracket line, so
        # this record used to be invisible to the extractor and row 101 had no
        # provenance at all.
        response = json.dumps({
            "choices": [{
                "finish_reason": "length",
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "I can't independently verify my exact model identifier "
                               "from within this conversation, so I won't guess it.",
                },
            }],
            "model": "Qwen4-35B-A3B-Uncensored-AD-Q4_K_M-00001-of-00002",
            "timings": {
                "cache_n": 0,
                "prompt_n": 45,
                "prompt_ms": 26336.053,
                "prompt_per_second": 1.7086842891757545,
                "predicted_n": 64,
                "predicted_ms": 17019.285,
                "predicted_per_second": 3.7016831200605664,
            },
        })
        payload = {"output": response, "exit_code": 0}
        db = self._make_db([(1, "local-abc", "tool", "terminal", 0.0, json.dumps(payload))])
        rows = bench.extract(db)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r["kind"], "throughput")
        self.assertEqual((r["prompt_tokens"], r["generated_tokens"]), (45, 64))
        self.assertAlmostEqual(r["prefill_tok_s"], 1.7086842891757545)
        self.assertAlmostEqual(r["decode_tok_s"], 3.7016831200605664)
        self.assertEqual(r["banner"], "Qwen4-35B-A3B-Uncensored-AD-Q4_K_M-00001-of-00002")
        self.assertEqual(r["status"], "ok")
        self.assertIn("model identifier", r["output_preview"])

    def test_openai_timings_loop_is_still_rejected(self):
        # Same JSON shape, but the completion is a stuck loop: the JSON path must
        # not become a way around the repetition filter.
        response = json.dumps({
            "choices": [{"message": {"role": "assistant",
                                     "content": "Google " * 12}}],
            "model": "Qwen4-35B-A3B",
            "timings": {"prompt_n": 6, "prompt_per_second": 30.0,
                        "predicted_n": 64, "predicted_per_second": 279.55},
        })
        payload = {"output": response, "exit_code": 0}
        db = self._make_db([(1, "local-abc", "tool", "terminal", 0.0, json.dumps(payload))])
        rows = bench.extract(db)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "DEGENERATE")
        self.assertEqual(bench.publishable(rows), [])

    def test_session_filter(self):
        payload = {"output": "[prompt 1 tokens, 1.0 tok/s | generated 2 tokens, 3.0 tok/s]"}
        db = self._make_db([
            (1, "local-aaa", "tool", "terminal", 0.0, json.dumps(payload)),
            (2, "local-bbb", "tool", "terminal", 0.0, json.dumps(payload)),
        ])
        self.assertEqual(len(bench.extract(db, "local-aaa")), 1)
        self.assertEqual(len(bench.extract(db)), 2)

    def test_missing_output_is_not_publishable(self):
        # Real failure shape: throughput printed, no completion, and no description
        # line after the bracket to say a timing run was intended.
        payload = {
            "output": (
                "[prompt 128 tokens, 11909.01 tok/s | generated 64 tokens, 248.42 tok/s]\n"
                "loading model shards…\n"
            )
        }
        db = self._make_db([(1, "local-abc", "tool", "terminal", 0.0, json.dumps(payload))])
        rows = bench.extract(db)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "no-output")
        self.assertEqual(bench.publishable(rows), [])

    def test_bench_header_makes_a_timing_row_publishable(self):
        # A headered BENCH row prints its pair on one line and no completion by
        # design — the same bytes, a different kind of measurement.
        payload = {
            "output": (
                "=== 3. VULKAN RTX 3060 Ti BENCH (-ngl 99) ===\n"
                "[prompt 128 tokens, 14489.95 tok/s | generated 64 tokens, 199.91 tok/s]\n"
                "qwen3 0.6B Q1_0, 10 threads\n"
            )
        }
        db = self._make_db([(1, "local-abc", "tool", "terminal", 0.0, json.dumps(payload))])
        rows = bench.extract(db)
        self.assertEqual(rows[0]["status"], "bench")
        self.assertEqual(len(bench.publishable(rows)), 1)
        self.assertIn("[     bench]", bench.render(rows)[0])

    def test_live_generation_row_after_a_bench_section_stays_ok(self):
        # The section header alone must not reclassify a real capture further down:
        # a completion is still a completion.
        payload = {
            "output": (
                "=== 3. VULKAN BENCH (-ngl 99) ===\n"
                "[prompt 128 tokens, 14489.95 tok/s | generated 64 tokens, 199.91 tok/s]\n"
                "=== 4. LIVE GENERATION (VULKAN -ngl 99) ===\n"
                " the capital of the United States, and the United States is the capital of the "
                "United States. The capital of Spain is Madrid and the capital of Italy is "
                "Rome, and the capital of Japan is Tokyo."
                "[prompt 5 tokens, 4.62 tok/s | generated 32 tokens, 227.45 tok/s]\n"
            )
        }
        db = self._make_db([(1, "local-abc", "tool", "terminal", 0.0, json.dumps(payload))])
        statuses = [r["status"] for r in bench.extract(db)]
        # The 128/64 row is followed by another section header, not a description
        # line, so it is a failed capture rather than a bench-timing row; the
        # 5/32 row below it still has a completion and stays ok.
        self.assertEqual(statuses, ["no-output", "ok"])

    def test_banner_above_the_bracket_is_not_a_completion(self):
        # Real capture, gemeni msg 2013 line 0-1: the section banner sits on the
        # line directly above the throughput tag. Reading it back as the
        # completion turned a bench row into DEGENERATE with repeat unit "=".
        # Under the shape rule this row is a bench-timing row — the header's
        # wording ("VERIFY", not "BENCH") does not decide the class.
        payload = {
            "output": (
                "=== VERIFY 32-STEP MIXED DENSE-SKELETON + LITTLEBIT-3 GGUF LOADS & RUNS ON VULKAN ===\n"
                "[prompt 128 tokens, 11909.01 tok/s | generated 64 tokens, 248.42 tok/s]\n"
                "qwen3 0.6B Q4_K - Medium, 10 threads\n"
            )
        }
        db = self._make_db([(1, "local-abc", "tool", "terminal", 0.0, json.dumps(payload))])
        rows = bench.extract(db)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "bench")
        self.assertEqual(rows[0]["repeat_unit"], "")
        self.assertEqual(rows[0]["decode_tok_s"], 248.42)
        self.assertEqual(len(bench.publishable(rows)), 1)

    def test_extractor_report_is_not_a_capture(self):
        # An analyst session pasting this script's own output into a db. Harvesting
        # it would close the provenance chain on itself.
        payload = {
            "output": (
                "16 throughput measurements in the gemeni profile\n"
                "[ no-output] msg 1633  local-8f054449499fd3d17b9d  14,489.95 prefill | 199.91 decode\n"
                "[prompt 128 tokens, 14489.95 tok/s | generated 64 tokens, 199.91 tok/s]\n"
                "19 publishable, 6 rejected as degenerate repetition.\n"
            )
        }
        db = self._make_db([(1, "local-abc", "tool", "execute_code", 0.0, json.dumps(payload))])
        rows = bench.extract(db)
        self.assertTrue(rows)
        self.assertEqual({r["status"] for r in rows}, {"self-report"})
        self.assertEqual(bench.publishable(rows), [])

    def test_publishable_keeps_only_spoken_output(self):
        rows = [
            {"status": "ok", "msg_id": 1},
            {"status": "no-output", "msg_id": 2},
            {"status": "DEGENERATE", "msg_id": 3},
            {"status": "self-report", "msg_id": 4},
        ]
        self.assertEqual([r["msg_id"] for r in bench.publishable(rows)], [1])

    def test_artifact_path_prefers_the_quantize_target(self):
        # msg 2088 shape: the quantizer writes dst, then llama.cpp loads the *src*
        # f16 for meta data. The bench runs dst, so dst is the answer.
        payload = {
            "output": (
                "llama_quantize: quantizing '/m/qwen3-0.6b-hermes-lb3/qwen3-0.6b-hermes-lb3-f16.gguf'"
                " to '/m/qwen3-0.6b-hermes-lb3/qwen3-0.6b-hermes-lb3-q4_k.gguf', 2.52 BPW\n"
                "llama_model_loader: loaded meta data with 33 key-value pairs and 1094 tensors"
                " from /m/qwen3-0.6b-hermes-lb3/qwen3-0.6b-hermes-lb3-f16.gguf\n"
                "=== LIVE VULKAN BENCH ON OUR HERMES-TRAINED LITTLEBIT-3 GGUF ===\n"
                "[prompt 128 tokens, 14427.07 tok/s | generated 64 tokens, 199.62 tok/s]\n"
                "qwen3 0.6B Q4_K - Medium, 10 threads\n"
            )
        }
        db = self._make_db([(1, "local-abc", "tool", "terminal", 0.0, json.dumps(payload))])
        row = bench.extract(db)[0]
        self.assertEqual(row["artifact_path"],
                         "/m/qwen3-0.6b-hermes-lb3/qwen3-0.6b-hermes-lb3-q4_k.gguf")
        self.assertEqual(row["artifact_source"], "quantize")
        self.assertNotIn("f16", row["artifact_path"])

    def test_artifact_path_from_a_device_push(self):
        # msg 1687 shape: the push banner carries only a basename; the push result
        # carries the path on the same line as the byte count.
        payload = {
            "output": (
                "[s25-ultra] Pushing littlebit-qwen3-0.6b-q4_k.gguf (125 MiB)...\n"
                "/m/models/littlebit-qwen3-0.6b/littlebit-qwen3-0.6b-q4_k.gguf:"
                " 1 file pushed, 0 skipped. 43.0 MB/s (131172416 bytes in 2.910s)\n"
                "=== 2. LIVE DEPLOY & BENCHMARK ON GALAXY S25 ULTRA (SM-S938W) ===\n"
                "[prompt 128 tokens, 944.82 tok/s | generated 64 tokens, 133.69 tok/s]\n"
            )
        }
        db = self._make_db([(1, "local-abc", "tool", "terminal", 0.0, json.dumps(payload))])
        row = bench.extract(db)[0]
        self.assertEqual(row["artifact_path"],
                         "/m/models/littlebit-qwen3-0.6b/littlebit-qwen3-0.6b-q4_k.gguf")
        self.assertEqual(row["artifact_source"], "push")

    def test_artifact_is_none_when_the_log_names_no_file(self):
        # msg 1633 shape: description string and a `ls` entry for the quantize
        # binary, no .gguf anywhere. The artifact must stay unknown.
        payload = {
            "output": (
                "-rwxrwxr-x 1 hunter hunter 35M Dec 16 07:00 llama-quantize\n"
                "=== 1. LITTLEBIT INFO ===\n"
                "description      qwen3 0.6B Q1_0\n"
                "littlebit format 1\n"
                "=== 3. VULKAN RTX 3060 Ti BENCH (-ngl 99) ===\n"
                "[prompt 128 tokens, 14489.95 tok/s | generated 64 tokens, 199.91 tok/s]\n"
            )
        }
        db = self._make_db([(1, "local-abc", "tool", "terminal", 0.0, json.dumps(payload))])
        row = bench.extract(db)[0]
        self.assertIsNone(row["artifact_path"])
        self.assertIsNone(row["artifact_source"])

    def test_render_label_cannot_disagree_with_the_tally(self):
        # The printed label used to be hardcoded `ok` for perplexity and salient
        # rows, so a self-report row read as publishable while the counter rejected
        # it. Every rendered tag must be the row's own status.
        rows = [
            {"kind": "salient", "msg_id": 1, "session": "s", "salient_out_err": 0.61,
             "salient_cos": 0.79, "status": "self-report"},
            {"kind": "perplexity", "msg_id": 2, "session": "s", "start_ppl": 1.0,
             "end_ppl": 2.0, "elapsed_s": None, "status": "self-report"},
            {"kind": "throughput", "msg_id": 3, "session": "s", "prefill_tok_s": 4.62,
             "decode_tok_s": 227.45, "prompt_tokens": 5, "generated_tokens": 32,
             "banner": "", "status": "ok", "output_preview": "", "repeat_unit": ""},
        ]
        tags = [line[1:line.index("]")].strip() for line in bench.render(rows)]
        self.assertEqual(tags, [r["status"] for r in rows])
        self.assertEqual(len(bench.publishable(rows)), 1)
        self.assertIn("| self-report |", bench.to_markdown(rows))

    def test_extract_closes_its_sqlite_connection(self):
        payload = {"output": "[prompt 1 tokens, 1.0 tok/s | generated 2 tokens, 3.0 tok/s]"}
        db = self._make_db([(1, "local-abc", "tool", "terminal", 0.0, json.dumps(payload))])
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ResourceWarning)
            bench.extract(db)
            import gc
            gc.collect()
        unclosed = [w for w in caught if issubclass(w.category, ResourceWarning)
                    and "unclosed database" in str(w.message)]
        self.assertEqual(unclosed, [], "extract() leaked an open sqlite3.Connection")


class TestCommandLegAttribution(unittest.TestCase):
    """A multi-arm run: flags in the assistant tool_call, numbers in the output.

    msg 2228 issued three `littlebit run` legs under `echo "=== LABEL ==="`
    markers; msg 2230 printed the three measurements under the same headers.
    Pairing them by tool_call_id and section label is what makes the
    `22.17 / 59.76 / 292.87` ladder attributable to files and `-ngl` flags.
    """

    COMMAND = (
        'echo "=== PLAIN PROMPT ON F16 (CPU) ==="\n'
        "/opt/lb/dist/linux-x86_64/littlebit run \\\n"
        "  /m/qwen3-0.6b-hermes-fluent/qwen3-0.6b-hermes-fluent-f16.gguf \\\n"
        "  -ngl 0 -t 10 --temp 0 -n 24 -p \"The capital of France is\"\n"
        'echo "=== PLAIN PROMPT ON Q4_K_M (CPU) ==="\n'
        "/opt/lb/dist/linux-x86_64/littlebit run \\\n"
        "  /m/qwen3-0.6b-hermes-fluent/qwen3-0.6b-hermes-fluent-q4_k_m.gguf \\\n"
        "  -ngl 0 -t 10 --temp 0 -n 24 -p \"The capital of France is\"\n"
        'echo "=== PLAIN PROMPT ON Q4_K_M (VULKAN -ngl 99) ==="\n'
        "/opt/lb/dist/linux-x86_64/littlebit run \\\n"
        "  /m/qwen3-0.6b-hermes-fluent/qwen3-0.6b-hermes-fluent-q4_k_m.gguf \\\n"
        "  -ngl 99 -t 10 --temp 0 -n 24 -p \"The capital of France is\""
    )
    OUTPUT = {
        "output": (
            "=== PLAIN PROMPT ON F16 (CPU) ===\n"
            " Paris, and the capital of Italy is Rome. The capital of Spain is Madrid."
            " The capital of China is Beijing."
            "[prompt 5 tokens, 87.92 tok/s | generated 24 tokens, 22.17 tok/s]\n\n\n"
            "=== PLAIN PROMPT ON Q4_K_M (CPU) ===\n"
            " Paris, and the capital of the United States is Washington, D.C."
            " The capital of the United States is Washington,"
            "[prompt 5 tokens, 228.77 tok/s | generated 24 tokens, 59.76 tok/s]\n\n\n"
            "=== PLAIN PROMPT ON Q4_K_M (VULKAN -ngl 99) ===\n"
            " Paris, and the capital of the United States is Washington, D.C."
            " The capital of the United States is Washington,"
            "[prompt 5 tokens, 397.15 tok/s | generated 24 tokens, 292.87 tok/s]"
        ),
        "exit_code": 0,
    }

    def _make_db(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        con = sqlite3.connect(tmp.name)
        con.execute(
            "CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT,"
            " tool_name TEXT, timestamp REAL, content TEXT, tool_call_id TEXT, tool_calls TEXT)"
        )
        calls = [{"id": "call_1", "call_id": "call_1", "type": "function",
                  "function": {"name": "terminal",
                               "arguments": json.dumps({"command": self.COMMAND})}}]
        con.executemany(
            "INSERT INTO messages VALUES (?,?,?,?,?,?,?,?)",
            [
                (1, "local-abc", "assistant", None, 0.0, "", None, json.dumps(calls)),
                (2, "local-abc", "tool", "terminal", 1.0, json.dumps(self.OUTPUT), "call_1", None),
            ],
        )
        con.commit()
        con.close()
        self.addCleanup(Path(tmp.name).unlink)
        return Path(tmp.name)

    def test_each_leg_gets_its_own_file_and_offload_flag(self):
        rows = bench.extract(self._make_db())
        self.assertEqual([r["decode_tok_s"] for r in rows], [22.17, 59.76, 292.87])
        self.assertEqual([r["ngl"] for r in rows], [0, 0, 99])
        self.assertEqual(
            [r["artifact_path"].rsplit("/", 1)[-1] for r in rows],
            ["qwen3-0.6b-hermes-fluent-f16.gguf",
             "qwen3-0.6b-hermes-fluent-q4_k_m.gguf",
             "qwen3-0.6b-hermes-fluent-q4_k_m.gguf"],
        )
        self.assertTrue(all(r["artifact_source"] == "command" for r in rows))
        self.assertTrue(all(r["status"] == "ok" for r in rows))

    def test_a_leg_without_offload_is_none_not_zero(self):
        legs = bench._command_legs(
            'echo "=== CPU ===\n/m/a.gguf -t 10\necho "=== GPU ===\n/m/b.gguf -ngl 99"'
        )
        self.assertEqual(legs["cpu"], ("/m/a.gguf", None))
        self.assertEqual(legs["gpu"], ("/m/b.gguf", 99))

    def test_output_section_with_no_matching_command_leg_stays_unattributed(self):
        self.assertEqual(bench._leg_at("=== OTHER ===\n[x]\n", 10, {"cpu": ("/m/a.gguf", 0)}),
                         (None, None))

    def test_two_legs_on_one_file_keeps_the_output_order(self):
        db = self._make_db()
        rows = bench.extract(db)
        self.assertNotEqual(rows[1]["artifact_path"], rows[0]["artifact_path"])
        self.assertEqual(rows[1]["artifact_path"], rows[2]["artifact_path"])


class TestLedgerProvenance(unittest.TestCase):
    """The ledger cites message ids; nothing else re-checked that they exist.

    A public reader has `scripts/bench/README.md` and not the Hermes database, so
    the check has to behave correctly in both worlds: fail on a citation the
    database no longer holds, and say loudly that it could not check when there
    is no database at all.
    """

    LEDGER = (
        "| Published figure | Message | Raw tool output |\n"
        "|---|---:|---|\n"
        "| salient err `0.2484` | 2011 | `salient_out_err=0.24836` |\n"
        "| `14,490` prefill | 1633 | `14489.95 tok/s` |\n"
        "| 35B rates | 2118 (rates), 2116 (VRAM) | `predicted_per_second` |\n"
        "\n"
        "Withdrawn: `66,312` is msg 1919, not part of the table.\n"
        "\n"
        "| Sample | Decode | Output | Verdict |\n"
        "|---|---:|---|---|\n"
        "| msg 2225 | 322.52 | 32 newlines | DEGENERATE |\n"
    )

    def _db(self, ids):
        # content carries the text each row's span claims, so check_ledger's
        # tier-2 sweep can resolve it; role='tool' because only a tool output
        # or its issuing call can carry a claim.
        tmp = Path(tempfile.mkdtemp())
        db = tmp / "state.db"
        con = sqlite3.connect(db)
        con.execute("create table messages (id integer primary key, session_id text, role text,"
                    " tool_name text, content text, tool_calls text)")
        body = {2011: "salient_out_err=0.24836", 1633: "14489.95 tok/s"}
        con.executemany(
            "insert into messages (id, session_id, role, tool_name, content, tool_calls)"
            " values (?, 's', 'tool', 'terminal', ?, null)",
            [(i, body.get(i, "")) for i in ids])
        con.commit()
        con.close()
        return tmp, db

    def test_ids_come_from_the_message_column_and_from_prose(self):
        self.assertEqual(bench.ledger_message_ids(self.LEDGER),
                         [2011, 1633, 2118, 2116, 2225, 1919])

    def test_absent_database_skips_loudly_and_exits_zero(self):
        tmp = Path(tempfile.mkdtemp())
        ledger = tmp / "LEDGER.md"
        ledger.write_text(self.LEDGER)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = bench.check_ledger(tmp / "no-such.db", ledger)
        self.assertEqual(code, 0)
        self.assertIn("SKIPPED", err.getvalue())
        self.assertIn("6 cited", out.getvalue() + err.getvalue().replace("\n", " "))
        self.assertIn("2011", out.getvalue())

    def test_missing_id_fails_and_is_named(self):
        tmp, db = self._db([2011, 1633, 2118, 2116, 2225])   # 1919 is absent
        ledger = tmp / "LEDGER.md"
        ledger.write_text(self.LEDGER)
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = bench.check_ledger(db, ledger)
        self.assertEqual(code, 1)
        self.assertIn("MISSING", err.getvalue())
        self.assertIn("1919", err.getvalue())

    def test_complete_database_passes(self):
        tmp, db = self._db([2011, 1633, 2118, 2116, 2225, 1919])
        ledger = tmp / "LEDGER.md"
        ledger.write_text(self.LEDGER)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = bench.check_ledger(db, ledger)
        self.assertEqual(code, 0)
        self.assertIn("every cited id is present", out.getvalue())

    def test_a_figure_swapped_between_rows_fails_the_published_check(self):
        # Both spans verify in msg 2011; nothing compared column 1 to column 3,
        # so a row could publish any number beside a real span in that message.
        tmp, db = self._db([2011])
        ledger = tmp / "LEDGER.md"
        ledger.write_text(
            "| Published figure | Message | Raw tool output |\n"
            "|---|---:|---|\n"
            "| Salient err `0.6097` | 2011 | `salient_out_err=0.24836` |\n")
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = bench.check_ledger(db, ledger)
        self.assertEqual(code, 1)
        self.assertIn("UNSUPPORTED", err.getvalue())

        # The published figure that actually rounds this row's own span passes.
        ledger.write_text(
            "| Published figure | Message | Raw tool output |\n"
            "|---|---:|---|\n"
            "| Salient err `0.2484` | 2011 | `salient_out_err=0.24836` |\n")
        err2 = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err2):
            code2 = bench.check_ledger(db, ledger)
        self.assertEqual(code2, 0, err2.getvalue())
        self.assertNotIn("UNSUPPORTED", err2.getvalue())

    def test_published_check_runs_without_a_database(self):
        # The ids and verbatim spans need state.db, but the label-vs-evidence
        # comparison does not: a public clone must still catch a swapped figure.
        tmp = Path(tempfile.mkdtemp())
        ledger = tmp / "LEDGER.md"
        ledger.write_text(
            "| Published figure | Message | Raw tool output |\n"
            "|---|---:|---|\n"
            "| Salient err `0.6097` | 2011 | `salient_out_err=0.24836` |\n")
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = bench.check_ledger(tmp / "no-such.db", ledger)
        self.assertEqual(code, 1)
        self.assertIn("UNSUPPORTED", err.getvalue())
        self.assertIn("SKIPPED", err.getvalue())

    def test_skip_message_names_the_spans_as_well_as_the_ids(self):
        tmp = Path(tempfile.mkdtemp())
        ledger = tmp / "LEDGER.md"
        ledger.write_text(self.LEDGER)
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            bench.check_ledger(tmp / "no-such.db", ledger)
        msg = err.getvalue().replace("\n", " ")
        self.assertIn("these 6 ids were NOT re-checked", msg)
        self.assertIn("evidence spans", msg)

    def test_a_ledger_that_cites_nothing_is_a_failure(self):
        tmp = Path(tempfile.mkdtemp())
        ledger = tmp / "LEDGER.md"
        ledger.write_text("# Benchmarks\n\nEvery number came from a run. Trust us.\n")
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = bench.check_ledger(tmp / "state.db", ledger)
        self.assertEqual(code, 1)
        self.assertIn("decorative", err.getvalue())

    def test_the_shipped_ledger_cites_the_published_rows(self):
        ids = bench.ledger_message_ids(bench.LEDGER_PATH.read_text(encoding="utf-8"))
        for expected in (1645, 2011, 2013, 1633, 1687, 2088, 2116, 2118, 1919, 2225):
            self.assertIn(expected, ids)
        self.assertGreaterEqual(len(ids), 10)


class TestVramAndTier2(unittest.TestCase):
    """The `=== HEALTH & VRAM ===` triple, and tier-2 provenance by substring."""

    def _db(self, rows):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        con = sqlite3.connect(tmp.name)
        con.execute(
            "CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT,"
            " tool_name TEXT, timestamp REAL, content TEXT, tool_calls TEXT)"
        )
        con.executemany(
            "INSERT INTO messages (id, session_id, role, tool_name, timestamp, content, tool_calls)"
            " VALUES (?,?,?,?,?,?,?)", [tuple(r) + (None,) if len(r) == 6 else r for r in rows])
        con.commit()
        con.close()
        self.addCleanup(Path(tmp.name).unlink)
        return Path(tmp.name)

    def test_health_vram_triple_is_parsed(self):
        # msg 2116 shape, verbatim.
        payload = {"output": "=== HEALTH & VRAM ===\n{\"status\":\"ok\"}\n6254 MiB, 1581 MiB, 8192 MiB\n"}
        db = self._db([(2116, "local-abc", "tool", "terminal", 0.0, json.dumps(payload))])
        rows = [r for r in bench.extract(db) if r["kind"] == "vram"]
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["vram_used_mib"], r["vram_total_mib"]), (6254.0, 8192.0))
        self.assertEqual(r["vram_other_mib"], 1581.0)
        self.assertEqual(r["status"], "ok")
        self.assertIn("6,254 / 8,192 MiB", bench.render(rows)[0])

    def test_verify_source_accepts_a_tool_record(self):
        db = self._db([
            (2116, "local-abc", "tool", "terminal", 0.0,
             json.dumps({"output": "6254 MiB, 1581 MiB, 8192 MiB"})),
            (2032, "local-abc", "assistant", None, 0.0,
             "the table says 6254 MiB, 1581 MiB, 8192 MiB"),
        ])
        ok, why = bench.verify_source("6254 MiB, 1581 MiB, 8192 MiB", 2116, db)
        self.assertTrue(ok, why)
        # assistant prose is not a source, even with the exact text
        ok2, why2 = bench.verify_source("6254 MiB, 1581 MiB, 8192 MiB", 2032, db)
        self.assertFalse(ok2)
        self.assertIn("role=assistant", why2)
        # a claim that is not in the message fails
        ok3, _ = bench.verify_source("0.55 bpw", 2116, db)
        self.assertFalse(ok3)

    def test_verify_source_rejects_a_read_of_the_document(self):
        # A read_file/`cat` of the ledger carries the text and is not evidence.
        doc = "| throughput | 1633 | `local` | 14,490 | x | bench |\n6254 MiB, 1581 MiB, 8192 MiB\n"
        db = self._db([(9001, "local-abc", "tool", "read_file", 0.0,
                        json.dumps({"content": doc}))])
        ok, why = bench.verify_source("6254 MiB, 1581 MiB, 8192 MiB", 9001, db)
        self.assertFalse(ok)
        self.assertIn("read or diff of the document", why)

    def test_call_carrier_reads_the_issuing_tool_calls(self):
        # msg 2012 shape: role=assistant, content empty, the command in tool_calls,
        # path and flags on separate lines -> two spans, not one joined string.
        args = json.dumps({"command": "littlebit bench \\\n  /m/models/qwen3-0.6b-lb35-skeleton-q4_k.gguf \\\n  -ngl 99 -t 10"})
        db = self._db([
            (2012, "local-abc", "assistant", None, 0.0, "",
             json.dumps([{"id": "call_1", "function": {"name": "terminal", "arguments": args}}])),
        ])
        ok, why = bench.verify_source(
            ["qwen3-0.6b-lb35-skeleton-q4_k.gguf", "-ngl 99 -t 10"], 2012, db, carrier="call")
        self.assertTrue(ok, why)
        # one joined string with a newline between them is NOT a claim
        bad, _ = bench.verify_source(
            "qwen3-0.6b-lb35-skeleton-q4_k.gguf\\\n  -ngl 99 -t 10", 2012, db, carrier="call")
        self.assertFalse(bad)
        # the same id through the output carrier is an assistant record, so refused
        no, why2 = bench.verify_source("qwen3-0.6b-lb35-skeleton-q4_k.gguf", 2012, db)
        self.assertFalse(no)
        self.assertIn("role=assistant", why2)

    def test_call_carrier_refuses_a_write_against_the_document(self):
        # A patch call carries the ledger's own text; it must never verify it.
        args = json.dumps({"path": "scripts/bench/README.md",
                           "new_string": "| `6254 MiB` | 2116 | `6254 MiB, 1581 MiB, 8192 MiB` |"})
        db = self._db([
            (9100, "local-abc", "assistant", None, 0.0, "",
             json.dumps([{"id": "c1", "function": {"name": "patch", "arguments": args}}])),
        ])
        ok, why = bench.verify_source("6254 MiB, 1581 MiB, 8192 MiB", 9100, db, carrier="call")
        self.assertFalse(ok)
        self.assertIn("patch call on the document", why)

    def test_rounds_to_checks_arithmetic_not_substring(self):
        self.assertTrue(bench.rounds_to("0.60968", "0.6097", 4))
        self.assertTrue(bench.rounds_to("1.70868", "1.71", 2))
        self.assertTrue(bench.rounds_to("6254", "6.11", 2, factor=1 / 1024))   # GiB, correct
        self.assertTrue(bench.rounds_to("6254", "6.25", 2, factor=1 / 1000))   # decimal GB — what 6.25 actually is
        self.assertFalse(bench.rounds_to("6254", "6.25", 2, factor=1 / 1024))  # the slip: 6.25 wearing a GiB label


if __name__ == "__main__":

    unittest.main()
