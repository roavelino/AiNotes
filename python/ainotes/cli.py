"""Click CLI for AiNotes. All output is JSON."""

import json
import os
import sys
import click

# Set data directory relative to project root (parent of python/)
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_ROOT = os.path.abspath(os.path.join(_SCRIPT_DIR, "..", ".."))
_DATA_DIR = os.path.join(_PROJECT_ROOT, "data")

# Override env var so all modules use the same data dir
os.environ.setdefault("AINOTES_DATA_DIR", _DATA_DIR)

from . import db
from .recorder import RecordingSession, stop_recording_from_lock, LOCK_FILE


def output(data):
    """Print data as JSON and exit cleanly."""
    click.echo(json.dumps(data, default=str))


def error_output(message: str, code: int = 1):
    """Print error as JSON and exit with error code."""
    click.echo(json.dumps({"error": message}))
    sys.exit(code)


@click.group()
def cli():
    """AiNotes CLI — all output is JSON."""
    db.init_db()


# ---------------------------------------------------------------------------
# meeting commands
# ---------------------------------------------------------------------------

@cli.group()
def meeting():
    """Meeting management commands."""
    pass


@meeting.command("create")
@click.option("--title", required=True, help="Meeting title")
def meeting_create(title: str):
    """Create a new meeting."""
    try:
        m = db.create_meeting(title)
        output({"success": True, "meeting": m})
    except Exception as e:
        error_output(str(e))


@meeting.command("list")
def meeting_list():
    """List all meetings."""
    try:
        meetings = db.list_meetings()
        output({"success": True, "meetings": meetings})
    except Exception as e:
        error_output(str(e))


@meeting.command("search")
@click.option("--query", required=True, help="Search query")
def meeting_search(query: str):
    """Full-text search across meeting titles and transcription content."""
    try:
        results = db.search_meetings(query)
        output({"success": True, "results": results, "count": len(results)})
    except Exception as e:
        error_output(str(e))


@meeting.command("reindex")
def meeting_reindex():
    """Rebuild the full-text search index from scratch."""
    try:
        count = db.rebuild_search_index()
        output({"success": True, "indexed": count})
    except Exception as e:
        error_output(str(e))


@meeting.command("delete")
@click.option("--id", "meeting_id", required=True, type=int, help="Meeting ID to delete")
def meeting_delete(meeting_id: int):
    """Delete a meeting and all its recordings and transcriptions."""
    try:
        m = db.get_meeting(meeting_id)
        if not m:
            error_output(f"Meeting {meeting_id} not found")
            return
        db.delete_meeting(meeting_id)
        output({"success": True, "deleted_id": meeting_id})
    except Exception as e:
        error_output(str(e))


# ---------------------------------------------------------------------------
# record commands
# ---------------------------------------------------------------------------

@cli.group()
def record():
    """Recording management commands."""
    pass


@record.command("start")
@click.option("--meeting-id", required=True, type=int, help="Meeting ID to record for")
def record_start(meeting_id: int):
    """Start recording audio for a meeting."""
    try:
        # Verify meeting exists
        m = db.get_meeting(meeting_id)
        if not m:
            error_output(f"Meeting {meeting_id} not found")
            return

        session = RecordingSession()
        info = session.start(meeting_id)

        # Keep the process alive while recording
        output({"success": True, "recording": info, "status": "recording"})

        # Block until stop signal (lock file removed)
        import time
        while os.path.exists(LOCK_FILE):
            time.sleep(0.5)

        # Lock file was removed externally — update DB
        # (The stop command already handled the DB update)
        output({"success": True, "status": "stopped"})

    except RuntimeError as e:
        error_output(str(e))
    except Exception as e:
        error_output(str(e))


@record.command("stop")
def record_stop():
    """Stop the current recording."""
    try:
        info = stop_recording_from_lock()
        output({"success": True, "recording": info, "status": "stopped"})
    except RuntimeError as e:
        error_output(str(e))
    except Exception as e:
        error_output(str(e))


# ---------------------------------------------------------------------------
# transcribe commands
# ---------------------------------------------------------------------------

@cli.group()
def transcribe():
    """Transcription management commands."""
    pass


@transcribe.command("run")
@click.option("--meeting-id", required=True, type=int, help="Meeting ID to transcribe")
@click.option("--model", default="base", show_default=True,
              type=click.Choice(["tiny", "base", "small", "medium", "large-v2"]),
              help="Whisper model to use")
def transcribe_run(meeting_id: int, model: str):
    """Run transcription for a meeting's latest recording."""
    from .transcriber import transcribe as do_transcribe, recover_interrupted_jobs

    try:
        # Recover any interrupted jobs first
        recover_interrupted_jobs()

        # Get meeting
        m = db.get_meeting(meeting_id)
        if not m:
            error_output(f"Meeting {meeting_id} not found")
            return

        # Get recordings for this meeting
        recordings = db.get_recordings_for_meeting(meeting_id)
        if not recordings:
            error_output(f"No recordings found for meeting {meeting_id}")
            return

        # Use the most recent completed recording
        rec = None
        for r in recordings:
            if r.get("stopped_at"):
                rec = r
                break

        if not rec:
            error_output(f"No completed recordings found for meeting {meeting_id}")
            return

        # Create transcription record
        t = db.create_transcription(meeting_id, rec["id"], model)
        t_id = t["id"]

        # Update status to running
        db.update_transcription(t_id, "running")

        output({"success": True, "transcription_id": t_id, "status": "running"})

        # Run the actual transcription
        try:
            text, segments = do_transcribe(rec["file_path"], model=model)
            db.update_transcription(t_id, "completed", text, segments=segments)
            db.update_meeting_status(meeting_id, "transcribed")

            t_final = db.get_transcription(t_id)
            output({"success": True, "transcription": t_final, "status": "completed"})

        except Exception as e:
            db.update_transcription(t_id, "failed")
            error_output(f"Transcription failed: {e}")

    except Exception as e:
        error_output(str(e))


# ---------------------------------------------------------------------------
# transcription commands (separate group for listing)
# ---------------------------------------------------------------------------

@cli.group()
def transcription():
    """Transcription listing commands."""
    pass


@transcription.command("list")
@click.option("--meeting-id", required=True, type=int, help="Meeting ID")
def transcription_list(meeting_id: int):
    """List all transcriptions for a meeting."""
    try:
        m = db.get_meeting(meeting_id)
        if not m:
            error_output(f"Meeting {meeting_id} not found")
            return
        transcriptions = db.list_transcriptions(meeting_id)
        output({"success": True, "transcriptions": transcriptions})
    except Exception as e:
        error_output(str(e))


@transcription.command("get")
@click.option("--id", "t_id", required=True, type=int, help="Transcription ID")
def transcription_get(t_id: int):
    """Get a single transcription by ID (used for polling status)."""
    try:
        t = db.get_transcription(t_id)
        if not t:
            error_output(f"Transcription {t_id} not found")
            return
        output({"success": True, "transcription": t})
    except Exception as e:
        error_output(str(e))


@transcription.command("delete")
@click.option("--id", "t_id", required=True, type=int, help="Transcription ID")
def transcription_delete(t_id: int):
    """Delete a transcription."""
    try:
        db.delete_transcription(t_id)
        output({"success": True, "deleted_id": t_id})
    except Exception as e:
        error_output(str(e))


@transcription.command("update-content")
@click.option("--id", "t_id", required=True, type=int, help="Transcription ID")
@click.option("--content", required=True, help="New text content")
def transcription_update_content(t_id: int, content: str):
    """Update the text content of a transcription."""
    try:
        db.update_transcription_content(t_id, content)
        t = db.get_transcription(t_id)
        output({"success": True, "transcription": t})
    except Exception as e:
        error_output(str(e))


# ---------------------------------------------------------------------------
# recording commands
# ---------------------------------------------------------------------------

@cli.group()
def recording():
    """Recording management commands."""
    pass


@recording.command("list")
@click.option("--meeting-id", required=True, type=int, help="Meeting ID")
def recording_list(meeting_id: int):
    """List all recordings for a meeting."""
    try:
        recs = db.get_recordings_for_meeting(meeting_id)
        output({"success": True, "recordings": recs})
    except Exception as e:
        error_output(str(e))


@recording.command("delete")
@click.option("--id", "rec_id", required=True, type=int, help="Recording ID")
@click.option("--delete-file", is_flag=True, default=False, help="Also delete the audio file")
def recording_delete(rec_id: int, delete_file: bool):
    """Delete a recording from the database (optionally also the file)."""
    try:
        rec = db.get_recording(rec_id)
        if not rec:
            error_output(f"Recording {rec_id} not found")
            return
        file_path = rec.get("file_path", "")
        db.delete_recording(rec_id)
        deleted_file = False
        if delete_file and file_path and os.path.exists(file_path):
            os.remove(file_path)
            deleted_file = True
        output({"success": True, "deleted_id": rec_id, "deleted_file": deleted_file})
    except Exception as e:
        error_output(str(e))


# ---------------------------------------------------------------------------
# transcribe init / exec  (for async two-step transcription)
# ---------------------------------------------------------------------------

@transcribe.command("init")
@click.option("--meeting-id", required=True, type=int)
@click.option("--model", default="base", type=click.Choice(["tiny", "base", "small", "medium", "large-v2"]))
def transcribe_init(meeting_id: int, model: str):
    """Create transcription DB entry and return its ID immediately (step 1 of async flow)."""
    try:
        recover_interrupted = False  # don't import here; recovery happens in exec
        m = db.get_meeting(meeting_id)
        if not m:
            error_output(f"Meeting {meeting_id} not found")
            return
        recordings = db.get_recordings_for_meeting(meeting_id)
        rec = next((r for r in recordings if r.get("stopped_at")), None)
        if not rec:
            error_output(f"No completed recording for meeting {meeting_id}")
            return
        t = db.create_transcription(meeting_id, rec["id"], model)
        output({"success": True, "transcription_id": t["id"], "recording_id": rec["id"]})
    except Exception as e:
        error_output(str(e))


@transcribe.command("exec")
@click.option("--transcription-id", required=True, type=int, help="Transcription ID to execute")
@click.option("--diarize/--no-diarize", default=True, help="Enable speaker diarization")
def transcribe_exec(transcription_id: int, diarize: bool):
    """Execute transcription for a given transcription ID (step 2, runs in background)."""
    from .transcriber import transcribe_with_diarization, transcribe as do_transcribe, recover_interrupted_jobs
    try:
        recover_interrupted_jobs()
        t = db.get_transcription(transcription_id)
        if not t:
            error_output(f"Transcription {transcription_id} not found")
            return
        rec = db.get_recording(t["recording_id"])
        if not rec:
            error_output(f"Recording {t['recording_id']} not found")
            return
        db.update_transcription(transcription_id, "running")
        try:
            if diarize:
                text, segments = transcribe_with_diarization(
                    rec["file_path"], model=t["model"]
                )
            else:
                text, segments = do_transcribe(rec["file_path"], model=t["model"])

            db.update_transcription(transcription_id, "completed", text, segments=segments)
            db.update_meeting_status(t["meeting_id"], "transcribed")
            output({"success": True, "transcription_id": transcription_id, "status": "completed"})
        except Exception as e:
            db.update_transcription(transcription_id, "failed")
            error_output(f"Transcription failed: {e}")
    except Exception as e:
        error_output(str(e))


# ---------------------------------------------------------------------------
# system commands
# ---------------------------------------------------------------------------

@cli.group()
def system():
    """System / environment info commands."""
    pass


@system.command("diagnose")
def system_diagnose():
    """Full diagnostic: GPU, CUDA, compute types, cached models."""
    from .transcriber import diagnose
    output({"success": True, **diagnose()})


@system.command("benchmark")
@click.option("--audio", required=True, type=click.Path(exists=True), help="Path to WAV file")
@click.option("--language", default=None, help="Language code (e.g. pt, en). Auto-detect if omitted.")
def system_benchmark(audio: str, language: str):
    """Run transcription benchmark across all configs."""
    from .transcriber import benchmark as run_benchmark
    try:
        result = run_benchmark(audio, language=language)
        output({"success": True, **result})
    except Exception as e:
        error_output(str(e))


@system.command("diarize-status")
def system_diarize_status():
    """Check if speaker diarization dependencies are available."""
    from .diarizer import is_available
    result = is_available()
    output({"success": True, **result})


@system.command("detect-call")
def system_detect_call():
    """Detect active audio calls using Windows Audio Session API."""
    from .call_detector import detect_active_call, has_loopback_device
    result = detect_active_call()
    result["has_loopback"] = has_loopback_device()
    output({"success": True, **result})


@system.command("audio-devices")
def system_audio_devices():
    """List available audio input devices (including loopback)."""
    try:
        import soundcard as sc
        mics = sc.all_microphones(include_loopback=True)
        devices = [
            {
                "name": m.name,
                "id": str(m.id),
                "isloopback": getattr(m, "isloopback", False),
            }
            for m in mics
        ]
        output({"success": True, "devices": devices})
    except Exception as e:
        error_output(str(e))


if __name__ == "__main__":
    cli()
