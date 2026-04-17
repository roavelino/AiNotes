"""
Transcription module using faster-whisper.

Optimised for NVIDIA GTX 1080 Ti (Pascal, CC 6.1):
  - CUDA int8 quantization  (best throughput on this GPU)
  - Batched inference pipeline  (parallel segment processing)
  - Greedy decoding (beam_size=1) by default
  - Silero VAD pre-filter
  - Full timing instrumentation per phase
"""

import os
import sys
import time
import json
import wave
from typing import Optional, Dict, Any, Tuple

VALID_MODELS = ["tiny", "base", "small", "medium", "large-v2", "large-v3"]

# ── Ensure CUDA DLLs from pip nvidia-* packages are visible on Windows ─────
# Must be done BEFORE ctranslate2 is imported, because it calls LoadLibrary
# internally for cublas64_12.dll, cudnn64_9.dll, etc.
if sys.platform == "win32":
    _site = os.path.join(sys.prefix, "Lib", "site-packages", "nvidia")
    if os.path.isdir(_site):
        _dll_dirs = []
        for _sub in os.listdir(_site):
            _bin = os.path.join(_site, _sub, "bin")
            if os.path.isdir(_bin):
                _dll_dirs.append(_bin)
                try:
                    os.add_dll_directory(_bin)
                except (OSError, AttributeError):
                    pass
        if _dll_dirs:
            os.environ["PATH"] = ";".join(_dll_dirs) + ";" + os.environ.get("PATH", "")

_MODELS_DIR = os.environ.get(
    "AINOTES_MODELS_DIR",
    os.path.join(os.path.dirname(__file__), "..", "..", "data", "models"),
)


# ── GPU / device helpers ───────────────────────────────────────────────────────

def _detect_best_device() -> Tuple[str, str]:
    """Return (device, compute_type) for the best available backend.

    Fallback chain:
        1. cuda + int8          (GTX 1080 Ti optimal path)
        2. cuda + int8_float32  (safer CUDA fallback)
        3. cuda + float32       (universal CUDA)
        4. cpu  + int8          (no GPU)
    """
    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() > 0:
            supported = ctranslate2.get_supported_compute_types("cuda")
            for ct in ("int8", "int8_float32", "float32"):
                if ct in supported:
                    return ("cuda", ct)
    except Exception:
        pass
    return ("cpu", "int8")


def diagnose() -> Dict[str, Any]:
    """Return a JSON-friendly diagnostic report."""
    report: Dict[str, Any] = {"python": sys.version}

    try:
        import ctranslate2
        report["ctranslate2"] = ctranslate2.__version__
        n = ctranslate2.get_cuda_device_count()
        report["cuda_devices"] = n
        if n > 0:
            report["cuda_compute_types"] = sorted(ctranslate2.get_supported_compute_types("cuda"))
        report["cpu_compute_types"] = sorted(ctranslate2.get_supported_compute_types("cpu"))
    except Exception as e:
        report["ctranslate2_error"] = str(e)

    try:
        import faster_whisper
        report["faster_whisper"] = faster_whisper.__version__
    except Exception as e:
        report["faster_whisper_error"] = str(e)

    # GPU info via nvidia-smi (non-blocking)
    try:
        import subprocess
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,compute_cap,memory.total,memory.free",
             "--format=csv,noheader"],
            capture_output=True, text=True, timeout=5,
        )
        if r.returncode == 0:
            report["gpu"] = r.stdout.strip()
    except Exception:
        report["gpu"] = "nvidia-smi unavailable"

    device, compute = _detect_best_device()
    report["selected_device"] = device
    report["selected_compute_type"] = compute
    report["models_dir"] = _MODELS_DIR

    if os.path.exists(_MODELS_DIR):
        report["cached_models"] = [
            d for d in os.listdir(_MODELS_DIR)
            if d.startswith("models--")
        ]

    return report


# ── Core transcription ─────────────────────────────────────────────────────────

def transcribe(
    audio_path: str,
    model: str = "base",
    language: Optional[str] = None,
    beam_size: int = 1,
    batch_size: int = 16,
    device: Optional[str] = None,
    compute_type: Optional[str] = None,
) -> str:
    """Transcribe an audio file using faster-whisper with GPU acceleration.

    Args:
        audio_path:   Path to WAV/MP3/etc.
        model:        Whisper model name.
        language:     BCP-47 code (e.g. "pt", "en") or None for auto-detect.
        beam_size:    1 = greedy (fast), 5 = beam search (slower, marginally better).
        batch_size:   Segments per GPU batch (16 is a good default for 11 GB VRAM).
        device:       "cuda" or "cpu". Auto-detected if None.
        compute_type: "int8", "float32", etc. Auto-detected if None.

    Returns:
        Tuple of (full_text, segments_list).
        segments_list: [{"start": float, "end": float, "text": str}, ...]
    """
    if model not in VALID_MODELS:
        raise ValueError(f"Invalid model '{model}'. Must be one of: {VALID_MODELS}")
    if not os.path.exists(audio_path):
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    timings: Dict[str, float] = {}

    # ── Phase 1: resolve device ──
    t0 = time.perf_counter()
    if device is None or compute_type is None:
        auto_dev, auto_ct = _detect_best_device()
        device = device or auto_dev
        compute_type = compute_type or auto_ct
    timings["detect_device"] = time.perf_counter() - t0

    # ── Phase 2: load model ──
    t0 = time.perf_counter()
    from faster_whisper import WhisperModel
    os.makedirs(_MODELS_DIR, exist_ok=True)

    whisper_model = WhisperModel(
        model,
        device=device,
        compute_type=compute_type,
        download_root=_MODELS_DIR,
    )
    timings["load_model"] = time.perf_counter() - t0

    # ── Phase 3: batched inference pipeline (if GPU and batch_size > 1) ──
    t0 = time.perf_counter()
    use_batched = device == "cuda" and batch_size > 1
    pipeline = None
    if use_batched:
        try:
            from faster_whisper import BatchedInferencePipeline
            pipeline = BatchedInferencePipeline(model=whisper_model)
        except ImportError:
            use_batched = False
    timings["init_pipeline"] = time.perf_counter() - t0

    # ── Phase 4: transcribe ──
    t0 = time.perf_counter()

    transcribe_kwargs = dict(
        beam_size=beam_size,
        language=language,
        vad_filter=True,
        vad_parameters=dict(min_silence_duration_ms=500),
    )

    if use_batched and pipeline is not None:
        transcribe_kwargs["batch_size"] = batch_size
        segments, info = pipeline.transcribe(audio_path, **transcribe_kwargs)
    else:
        segments, info = whisper_model.transcribe(audio_path, **transcribe_kwargs)

    # Materialise segments (generator) — keep timestamps for diarization
    raw_segments = []
    texts = []
    for seg in segments:
        txt = seg.text.strip()
        texts.append(txt)
        raw_segments.append({
            "start": round(seg.start, 3),
            "end": round(seg.end, 3),
            "text": txt,
        })
    timings["transcribe"] = time.perf_counter() - t0

    # ── Phase 5: assemble output ──
    result_text = " ".join(texts)

    timings["total"] = sum(timings.values())

    # ── Emit timing report to stderr (visible in logs, not in JSON stdout) ──
    _emit_timing(timings, device, compute_type, model, audio_path, info)

    return result_text, raw_segments


def _emit_timing(
    timings: Dict[str, float],
    device: str,
    compute_type: str,
    model: str,
    audio_path: str,
    info: Any,
) -> None:
    """Write a timing report to stderr for diagnostics."""
    audio_dur = 0.0
    try:
        with wave.open(audio_path, "r") as wf:
            audio_dur = wf.getnframes() / wf.getframerate()
    except Exception:
        pass

    lang = getattr(info, "language", "?")
    lang_prob = getattr(info, "language_probability", 0)

    rtf = timings["transcribe"] / audio_dur if audio_dur > 0 else 0

    lines = [
        "── AiNotes Transcription Benchmark ──",
        f"  model          : {model}",
        f"  device         : {device} ({compute_type})",
        f"  language       : {lang} (prob={lang_prob:.2f})",
        f"  audio duration : {audio_dur:.1f}s",
        f"  detect_device  : {timings['detect_device']:.3f}s",
        f"  load_model     : {timings['load_model']:.3f}s",
        f"  init_pipeline  : {timings['init_pipeline']:.3f}s",
        f"  transcribe     : {timings['transcribe']:.3f}s",
        f"  total          : {timings['total']:.3f}s",
        f"  RTF            : {rtf:.3f}x  (< 1.0 = faster than real-time)",
        "──────────────────────────────────────",
    ]
    sys.stderr.write("\n".join(lines) + "\n")
    sys.stderr.flush()


# ── Benchmark helper ───────────────────────────────────────────────────────────

def benchmark(audio_path: str, language: Optional[str] = None) -> Dict[str, Any]:
    """Run transcriptions across configs and return a comparison table."""
    import numpy as np

    if not os.path.exists(audio_path):
        raise FileNotFoundError(audio_path)

    audio_dur = 0.0
    try:
        with wave.open(audio_path, "r") as wf:
            audio_dur = wf.getnframes() / wf.getframerate()
    except Exception:
        pass

    auto_dev, auto_ct = _detect_best_device()

    configs = [
        # (label, model, device, compute_type, beam, batch)
        ("CPU int8 base beam=5 (OLD)", "base", "cpu", "int8", 5, 1),
        ("CPU int8 base beam=1", "base", "cpu", "int8", 1, 1),
    ]

    if auto_dev == "cuda":
        configs += [
            (f"CUDA {auto_ct} base beam=1", "base", "cuda", auto_ct, 1, 1),
            (f"CUDA {auto_ct} base beam=1 batch=16", "base", "cuda", auto_ct, 1, 16),
            (f"CUDA {auto_ct} small beam=1 batch=16", "small", "cuda", auto_ct, 1, 16),
            (f"CUDA {auto_ct} medium beam=1 batch=16", "medium", "cuda", auto_ct, 1, 16),
            (f"CUDA {auto_ct} large-v2 beam=1 batch=16", "large-v2", "cuda", auto_ct, 1, 16),
        ]

    results = []
    for label, mdl, dev, ct, beam, batch in configs:
        sys.stderr.write(f"\n>>> Running: {label}\n")
        sys.stderr.flush()
        try:
            t0 = time.perf_counter()
            text, _segs = transcribe(
                audio_path,
                model=mdl,
                language=language,
                beam_size=beam,
                batch_size=batch,
                device=dev,
                compute_type=ct,
            )
            elapsed = time.perf_counter() - t0
            rtf = elapsed / audio_dur if audio_dur > 0 else 0
            results.append({
                "config": label,
                "model": mdl,
                "device": dev,
                "compute_type": ct,
                "beam_size": beam,
                "batch_size": batch,
                "elapsed_sec": round(elapsed, 2),
                "rtf": round(rtf, 3),
                "text_preview": text[:120] + "..." if len(text) > 120 else text,
            })
        except Exception as e:
            results.append({
                "config": label,
                "error": str(e),
            })

    return {
        "audio_path": audio_path,
        "audio_duration_sec": round(audio_dur, 1),
        "device_detected": auto_dev,
        "compute_type_detected": auto_ct,
        "results": results,
    }


# ── Recovery ───────────────────────────────────────────────────────────────────

def transcribe_with_diarization(
    audio_path: str,
    model: str = "small",
    language: Optional[str] = None,
    num_speakers: Optional[int] = None,
    **kwargs,
) -> Tuple[str, list]:
    """Transcribe + diarize: returns (full_text, enriched_segments).

    Each segment has: {start, end, text, speaker, speaker_color}
    Falls back to plain segments (no speaker) if diarization is unavailable.

    Uses SpeechBrain ECAPA-TDNN embeddings + clustering — fully local,
    no tokens or external accounts required.
    """
    text, segments = transcribe(audio_path, model=model, language=language, **kwargs)

    # Attempt diarization
    try:
        from .diarizer import is_available, diarize_segments, merge_consecutive_speakers

        status = is_available()
        if status["available"]:
            enriched = diarize_segments(
                audio_path,
                segments,
                num_speakers=num_speakers,
            )
            enriched = merge_consecutive_speakers(enriched)

            # Rebuild full text with speaker labels
            labeled_parts = []
            prev_speaker = None
            for seg in enriched:
                spk = seg.get("speaker", "")
                if spk != prev_speaker:
                    labeled_parts.append(f"\n[{spk}]: {seg['text']}")
                    prev_speaker = spk
                else:
                    labeled_parts.append(seg["text"])

            full_text = " ".join(labeled_parts).strip()
            return full_text, enriched
        else:
            sys.stderr.write(f"Diarization unavailable: {status['reason']}\n")
    except Exception as e:
        sys.stderr.write(f"Diarization failed (falling back to plain): {e}\n")
        import traceback
        traceback.print_exc(file=sys.stderr)

    return text, segments


# ── Recovery ───────────────────────────────────────────────────────────────────

def recover_interrupted_jobs() -> None:
    """Reset transcriptions stuck in 'running' or 'pending' state."""
    from . import db
    pending = db.get_pending_transcriptions()
    for t in pending:
        if t["status"] == "running":
            db.update_transcription(t["id"], "failed", None)
