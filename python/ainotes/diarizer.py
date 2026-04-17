"""
Speaker diarization module — 100% local, no tokens required.

Uses SpeechBrain ECAPA-TDNN for speaker embeddings + agglomerative
clustering.  Models are downloaded from HuggingFace Hub on first use
(public, no auth needed) and cached locally.

Pipeline:
  1. Whisper provides time-aligned transcript segments.
  2. Each segment's audio slice is fed through ECAPA-TDNN → 192-dim embedding.
  3. Agglomerative clustering (cosine distance) groups embeddings by speaker.
  4. Speaker labels + colours are assigned back to the transcript segments.
"""

import os
import sys
import time
import numpy as np
from typing import List, Dict, Any, Optional, Tuple

# SpeechBrain on Windows: use copy instead of symlink (requires no privileges)
os.environ.setdefault("SB_FETCH_LOCAL_STRATEGY", "copy")

# Speaker colours for UI (consistent across sessions)
SPEAKER_COLORS = [
    "#6c7ef7",  # blue
    "#e05c5c",  # red
    "#4caf80",  # green
    "#e0a040",  # amber
    "#c070d0",  # purple
    "#40b8c0",  # teal
    "#f07850",  # orange
    "#7090e0",  # light blue
]

_MODELS_DIR = os.environ.get(
    "AINOTES_MODELS_DIR",
    os.path.join(os.path.dirname(__file__), "..", "..", "data", "models"),
)


# ── Availability check ────────────────────────────────────────────────────────

def is_available() -> Dict[str, Any]:
    """Check if local diarization dependencies are available."""
    report: Dict[str, Any] = {"available": False, "reason": ""}

    try:
        import torch
        report["torch"] = torch.__version__
        report["torch_cuda"] = torch.cuda.is_available()
    except ImportError:
        report["reason"] = "PyTorch not installed"
        return report

    try:
        import speechbrain  # noqa: F401
        report["speechbrain"] = speechbrain.__version__
    except ImportError:
        report["reason"] = "speechbrain not installed. Run: pip install speechbrain"
        return report

    try:
        from sklearn.cluster import AgglomerativeClustering  # noqa: F401
    except ImportError:
        report["reason"] = "scikit-learn not installed. Run: pip install scikit-learn"
        return report

    report["available"] = True
    report["reason"] = "OK — local diarization (SpeechBrain ECAPA-TDNN)"
    return report


# ── Core: extract embeddings ──────────────────────────────────────────────────

def _load_audio(audio_path: str, sr: int = 16000) -> "np.ndarray":
    """Load audio file as float32 mono numpy array at the given sample rate."""
    import torchaudio

    waveform, orig_sr = torchaudio.load(audio_path)
    # Convert to mono
    if waveform.shape[0] > 1:
        waveform = waveform.mean(dim=0, keepdim=True)
    # Resample if needed
    if orig_sr != sr:
        resampler = torchaudio.transforms.Resample(orig_sr, sr)
        waveform = resampler(waveform)
    return waveform.squeeze(0).numpy()


def _extract_embeddings(
    audio: "np.ndarray",
    segments: List[Dict[str, Any]],
    sr: int = 16000,
) -> "np.ndarray":
    """Extract a 192-dim speaker embedding for each segment.

    Args:
        audio: Full audio as float32 numpy array (16 kHz mono).
        segments: List of {"start": float, "end": float, ...}.
        sr: Sample rate.

    Returns:
        (N, 192) numpy array of embeddings.
    """
    import torch
    from speechbrain.inference.speaker import EncoderClassifier
    from speechbrain.utils.fetching import LocalStrategy

    save_dir = os.path.join(_MODELS_DIR, "speechbrain_ecapa_tdnn")
    os.makedirs(save_dir, exist_ok=True)

    # NOTE: Use CPU for embeddings even when GPU is available.
    # ctranslate2 (used by faster-whisper) loads cuDNN 9 DLLs from nvidia-pip,
    # which conflicts with PyTorch's cuDNN when both are in the same process.
    # ECAPA-TDNN is small and fast on CPU (< 2s for typical meetings).
    device = "cpu"

    classifier = EncoderClassifier.from_hparams(
        source="speechbrain/spkrec-ecapa-voxceleb",
        savedir=save_dir,
        run_opts={"device": device},
        local_strategy=LocalStrategy.COPY,
    )

    embeddings = []
    min_samples = int(0.3 * sr)  # at least 300ms of audio

    for seg in segments:
        start_sample = int(seg["start"] * sr)
        end_sample = int(seg["end"] * sr)
        chunk = audio[start_sample:end_sample]

        # Pad very short segments
        if len(chunk) < min_samples:
            chunk = np.pad(chunk, (0, min_samples - len(chunk)))

        waveform = torch.tensor(chunk, dtype=torch.float32).unsqueeze(0).to(device)
        with torch.no_grad():
            emb = classifier.encode_batch(waveform)
        embeddings.append(emb.squeeze().cpu().numpy())

    return np.array(embeddings)


# ── Core: clustering ──────────────────────────────────────────────────────────

def _cluster_speakers(
    embeddings: "np.ndarray",
    num_speakers: Optional[int] = None,
    max_speakers: int = 8,
) -> List[int]:
    """Cluster embeddings into speaker groups.

    If num_speakers is None, tries to auto-detect using silhouette analysis
    (between 2 and max_speakers).

    Returns:
        List of integer speaker labels (0-indexed), one per segment.
    """
    from sklearn.cluster import AgglomerativeClustering
    from sklearn.metrics import silhouette_score
    from sklearn.preprocessing import normalize

    n = len(embeddings)
    if n <= 1:
        return [0] * n

    # L2-normalise for cosine distance
    embeddings_norm = normalize(embeddings)

    if num_speakers is not None:
        k = min(num_speakers, n)
        model = AgglomerativeClustering(
            n_clusters=k,
            metric="cosine",
            linkage="average",
        )
        return model.fit_predict(embeddings_norm).tolist()

    # Auto-detect: try k=2..min(max_speakers, n-1) and pick best silhouette.
    # silhouette_score requires 2 <= k <= n-1.
    max_k = min(max_speakers, n - 1)

    if max_k < 2:
        # Too few segments to cluster — treat as single speaker
        return [0] * n

    best_k = 2
    best_score = -1

    for k in range(2, max_k + 1):
        model = AgglomerativeClustering(
            n_clusters=k,
            metric="cosine",
            linkage="average",
        )
        labels = model.fit_predict(embeddings_norm)
        score = silhouette_score(embeddings_norm, labels, metric="cosine")
        if score > best_score:
            best_score = score
            best_k = k

    model = AgglomerativeClustering(
        n_clusters=best_k,
        metric="cosine",
        linkage="average",
    )
    return model.fit_predict(embeddings_norm).tolist()


# ── Public API ────────────────────────────────────────────────────────────────

def diarize_segments(
    audio_path: str,
    transcript_segments: List[Dict[str, Any]],
    num_speakers: Optional[int] = None,
    max_speakers: int = 8,
) -> List[Dict[str, Any]]:
    """Run local speaker diarization on transcript segments.

    Uses SpeechBrain ECAPA-TDNN embeddings + agglomerative clustering.
    No tokens, no external API — everything runs locally on GPU or CPU.

    Args:
        audio_path: Path to the audio file.
        transcript_segments: Whisper segments [{"start", "end", "text"}, ...].
        num_speakers: Exact speaker count (None = auto-detect).
        max_speakers: Max speakers for auto-detection.

    Returns:
        Enriched segments with "speaker" and "speaker_color" fields.
    """
    if not transcript_segments:
        return []

    t0 = time.perf_counter()

    # 1. Load full audio
    audio = _load_audio(audio_path)
    load_time = time.perf_counter() - t0

    # 2. Extract speaker embeddings for each segment
    t1 = time.perf_counter()
    embeddings = _extract_embeddings(audio, transcript_segments)
    embed_time = time.perf_counter() - t1

    # 3. Cluster into speakers
    t2 = time.perf_counter()
    labels = _cluster_speakers(embeddings, num_speakers=num_speakers, max_speakers=max_speakers)
    cluster_time = time.perf_counter() - t2

    # 4. Map cluster IDs → speaker names + colours
    unique_labels = sorted(set(labels))
    speaker_map = {}
    for i, label in enumerate(unique_labels):
        speaker_map[label] = {
            "name": f"Speaker {i + 1}",
            "color": SPEAKER_COLORS[i % len(SPEAKER_COLORS)],
        }

    # 5. Enrich transcript segments
    result = []
    for seg, label in zip(transcript_segments, labels):
        enriched = dict(seg)
        enriched["speaker"] = speaker_map[label]["name"]
        enriched["speaker_color"] = speaker_map[label]["color"]
        result.append(enriched)

    n_speakers = len(unique_labels)
    total = time.perf_counter() - t0
    sys.stderr.write(
        f"Diarization: {len(result)} segments, {n_speakers} speakers, "
        f"load={load_time:.1f}s, embed={embed_time:.1f}s, "
        f"cluster={cluster_time:.2f}s, total={total:.1f}s\n"
    )

    return result


def merge_consecutive_speakers(segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge consecutive segments from the same speaker into blocks.

    Produces a cleaner transcript with fewer, larger blocks per speaker turn.
    """
    if not segments:
        return []

    merged = [dict(segments[0])]
    for seg in segments[1:]:
        prev = merged[-1]
        # Same speaker and close in time (< 2s gap) -> merge
        if seg.get("speaker") == prev.get("speaker") and (seg["start"] - prev["end"]) < 2.0:
            prev["end"] = seg["end"]
            prev["text"] = prev["text"].rstrip() + " " + seg["text"].lstrip()
        else:
            merged.append(dict(seg))

    return merged
