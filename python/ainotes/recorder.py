"""Audio recording module — captures mic + system audio loopback simultaneously."""

import os
import sys
import json
import time
import wave
import queue
import threading
import numpy as np
from datetime import datetime
from typing import Optional

_DATA_DIR = os.environ.get(
    "AINOTES_DATA_DIR",
    os.path.join(os.path.dirname(__file__), "..", "..", "data"),
)

RECORDINGS_DIR = os.path.join(_DATA_DIR, "recordings")
LOCK_FILE = os.path.join(_DATA_DIR, "recording.lock")

SAMPLE_RATE = 16000
CHANNELS = 1
MAX_DURATION_SECONDS = 4 * 3600  # 4 hours


def _find_loopback():
    """Return the WASAPI loopback device matching the default speaker, or any loopback."""
    try:
        import soundcard as sc

        # Preferred: loopback of the default output device (where calls play audio)
        try:
            speaker = sc.default_speaker()
            loopback = sc.get_microphone(speaker.id, include_loopback=True)
            if getattr(loopback, "isloopback", False):
                return loopback
        except Exception:
            pass

        # Fallback: any loopback device
        mics = sc.all_microphones(include_loopback=True)
        for m in mics:
            if getattr(m, "isloopback", False):
                return m
    except Exception:
        pass
    return None


class RecordingSession:
    """Manages a single recording session (mic + optional loopback mix)."""

    def __init__(self):
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._file_path: Optional[str] = None
        self._meeting_id: Optional[int] = None
        self._start_time: Optional[float] = None
        self._rec_id: Optional[int] = None

    def start(self, meeting_id: int) -> dict:
        import soundcard as sc
        from . import db

        os.makedirs(RECORDINGS_DIR, exist_ok=True)

        if os.path.exists(LOCK_FILE):
            with open(LOCK_FILE) as f:
                lock_data = json.load(f)
            raise RuntimeError(
                f"Already recording for meeting {lock_data.get('meeting_id')}. Stop first."
            )

        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        filename = f"meeting_{meeting_id}_{timestamp}.wav"
        self._file_path = os.path.join(RECORDINGS_DIR, filename)
        self._meeting_id = meeting_id
        self._start_time = time.time()

        rec = db.create_recording(meeting_id, self._file_path)
        self._rec_id = rec["id"]
        db.update_meeting_status(meeting_id, "recording")

        loopback = _find_loopback()

        lock_data = {
            "pid": os.getpid(),
            "meeting_id": meeting_id,
            "recording_id": self._rec_id,
            "file_path": self._file_path,
            "started_at": datetime.utcnow().isoformat(),
            "has_loopback": loopback is not None,
        }
        with open(LOCK_FILE, "w") as f:
            json.dump(lock_data, f)

        self._stop_event.clear()
        if loopback:
            self._thread = threading.Thread(
                target=self._record_mixed, args=(loopback,), daemon=True
            )
        else:
            self._thread = threading.Thread(target=self._record_mic_only, daemon=True)
        self._thread.start()

        return {
            "recording_id": self._rec_id,
            "meeting_id": meeting_id,
            "file_path": self._file_path,
            "has_loopback": loopback is not None,
        }

    # ── Recording modes ────────────────────────────────────────────────────────

    def _record_mic_only(self):
        """Original mic-only recording path."""
        import soundcard as sc

        try:
            mic = sc.default_microphone()
        except Exception:
            mics = sc.all_microphones()
            if not mics:
                raise RuntimeError("No microphone found")
            mic = mics[0]

        total_samples = 0
        max_samples = SAMPLE_RATE * MAX_DURATION_SECONDS

        with mic.recorder(samplerate=SAMPLE_RATE, channels=CHANNELS) as recorder:
            wf = wave.open(self._file_path, "wb")
            wf.setnchannels(CHANNELS)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            try:
                while not self._stop_event.is_set() and total_samples < max_samples:
                    data = recorder.record(numframes=SAMPLE_RATE // 10)
                    mono = data[:, 0] if data.ndim > 1 else data
                    pcm = (mono * 32767).astype(np.int16)
                    wf.writeframes(pcm.tobytes())
                    total_samples += len(pcm)
            finally:
                wf.close()

    def _record_mixed(self, loopback):
        """Record mic + loopback simultaneously and mix them into one WAV."""
        import soundcard as sc

        try:
            mic = sc.default_microphone()
        except Exception:
            mics = [m for m in sc.all_microphones(include_loopback=False)]
            mic = mics[0] if mics else None

        mic_queue: queue.Queue = queue.Queue(maxsize=30)
        loop_queue: queue.Queue = queue.Queue(maxsize=30)

        def _record_device(device, buf: queue.Queue, name: str):
            while not self._stop_event.is_set():
                try:
                    with device.recorder(samplerate=SAMPLE_RATE, channels=1) as r:
                        while not self._stop_event.is_set():
                            data = r.record(numframes=SAMPLE_RATE // 10)
                            mono = data[:, 0] if data.ndim > 1 else data
                            try:
                                buf.put_nowait(mono)
                            except queue.Full:
                                try:
                                    buf.get_nowait()
                                    buf.put_nowait(mono)
                                except queue.Empty:
                                    pass
                except Exception:
                    # Transient WASAPI error — wait briefly and retry
                    if not self._stop_event.is_set():
                        time.sleep(0.1)

        threads = []
        if mic:
            t = threading.Thread(target=_record_device, args=(mic, mic_queue, "mic"), daemon=True)
            threads.append(t)
            t.start()

        t_loop = threading.Thread(
            target=_record_device, args=(loopback, loop_queue, "loopback"), daemon=True
        )
        threads.append(t_loop)
        t_loop.start()

        wf = wave.open(self._file_path, "wb")
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)

        total_samples = 0
        max_samples = SAMPLE_RATE * MAX_DURATION_SECONDS

        try:
            while not self._stop_event.is_set() and total_samples < max_samples:
                # Try to get a loopback chunk (primary source for calls)
                loop_chunk = None
                mic_chunk = None

                try:
                    loop_chunk = loop_queue.get(timeout=0.25)
                except queue.Empty:
                    pass

                try:
                    mic_chunk = mic_queue.get_nowait()
                except queue.Empty:
                    pass

                if loop_chunk is None and mic_chunk is None:
                    continue

                if loop_chunk is not None and mic_chunk is not None:
                    # Mix: align lengths, weight loopback slightly higher for calls
                    n = min(len(loop_chunk), len(mic_chunk))
                    mixed = np.clip(
                        loop_chunk[:n] * 0.75 + mic_chunk[:n] * 0.65,
                        -1.0, 1.0
                    )
                elif loop_chunk is not None:
                    mixed = loop_chunk
                else:
                    mixed = mic_chunk  # type: ignore

                pcm = (mixed * 32767).astype(np.int16)
                wf.writeframes(pcm.tobytes())
                total_samples += len(pcm)
        finally:
            wf.close()

    def stop(self) -> dict:
        from . import db

        if not os.path.exists(LOCK_FILE):
            raise RuntimeError("No active recording found")

        with open(LOCK_FILE) as f:
            lock_data = json.load(f)

        rec_id = lock_data["recording_id"]
        file_path = lock_data["file_path"]
        meeting_id = lock_data["meeting_id"]

        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)

        stopped_at = datetime.utcnow().isoformat()
        duration = _measure_duration(file_path, self._start_time)

        db.update_recording(rec_id, stopped_at, duration)
        db.update_meeting_status(meeting_id, "recorded")

        try:
            os.remove(LOCK_FILE)
        except OSError:
            pass

        return {
            "recording_id": rec_id,
            "meeting_id": meeting_id,
            "file_path": file_path,
            "stopped_at": stopped_at,
            "duration_seconds": duration,
        }


def stop_recording_from_lock() -> dict:
    """Stop recording from another process via the lock file."""
    from . import db

    if not os.path.exists(LOCK_FILE):
        raise RuntimeError("No active recording found")

    with open(LOCK_FILE) as f:
        lock_data = json.load(f)

    rec_id = lock_data["recording_id"]
    file_path = lock_data["file_path"]
    meeting_id = lock_data["meeting_id"]
    pid = lock_data.get("pid")

    if pid and pid != os.getpid():
        try:
            if sys.platform == "win32":
                import ctypes
                ctypes.windll.kernel32.TerminateProcess(
                    ctypes.windll.kernel32.OpenProcess(1, False, pid), 0
                )
            else:
                import signal as sig_module
                os.kill(pid, sig_module.SIGTERM)
            time.sleep(1)
        except (ProcessLookupError, PermissionError, OSError):
            pass

    stopped_at = datetime.utcnow().isoformat()
    duration = _measure_duration(file_path, None)

    db.update_recording(rec_id, stopped_at, duration)
    db.update_meeting_status(meeting_id, "recorded")

    try:
        os.remove(LOCK_FILE)
    except OSError:
        pass

    return {
        "recording_id": rec_id,
        "meeting_id": meeting_id,
        "file_path": file_path,
        "stopped_at": stopped_at,
        "duration_seconds": duration,
    }


def _measure_duration(file_path: str, start_time: Optional[float]) -> float:
    if os.path.exists(file_path):
        try:
            with wave.open(file_path, "r") as wf:
                return wf.getnframes() / float(wf.getframerate())
        except Exception:
            pass
    if start_time:
        return time.time() - start_time
    return 0.0
