import React, { useState, useEffect, useCallback, useRef, useMemo } from "react";
import { convertFileSrc } from "@tauri-apps/api/core";
import type { Meeting, Recording, Transcription, TranscriptSegment, WhisperModel } from "../types";
import { WHISPER_MODELS } from "../types";
import {
  startRecording,
  stopRecording,
  listRecordings,
  deleteRecording,
  startTranscription,
  getTranscriptionStatus,
  listTranscriptions,
  deleteTranscription,
  updateTranscriptionContent,
  detectCall,
  getDiarizeStatus,
} from "../api";
import type { CallDetectionResult, DiarizeStatus } from "../api";

// ─── Helpers ─────────────────────────────────────────────────────────────────

function formatDuration(seconds: number | null): string {
  if (seconds == null) return "—";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
  if (h > 0) return `${h}h ${m}m ${s}s`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

function formatDate(iso: string): string {
  try {
    return new Date(iso + "Z").toLocaleString();
  } catch {
    return iso;
  }
}

// ─── ConfirmDialog ───────────────────────────────────────────────────────────

interface ConfirmProps {
  title: string;
  message: string;
  confirmLabel?: string;
  danger?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

function ConfirmDialog({ title, message, confirmLabel = "Confirm", danger = false, onConfirm, onCancel }: ConfirmProps) {
  return (
    <div className="confirm-overlay" onClick={onCancel}>
      <div className="confirm-box" onClick={e => e.stopPropagation()}>
        <h3>{title}</h3>
        <p>{message}</p>
        <div className="confirm-actions">
          <button className="btn btn-secondary btn-sm" onClick={onCancel}>Cancel</button>
          <button className={`btn btn-sm ${danger ? "btn-danger" : "btn-primary"}`} onClick={onConfirm}>
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

// ─── TranscriptEditor ─────────────────────────────────────────────────────────

interface EditorProps {
  transcription: Transcription;
  onDeleted: (id: number) => void;
  onRerun: (model: WhisperModel) => void;
  canRerun: boolean;
}

/** Format seconds as mm:ss */
function formatTimestamp(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

function TranscriptEditor({ transcription: t, onDeleted, onRerun, canRerun }: EditorProps) {
  const [isExpanded, setIsExpanded] = useState(false);
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved">("idle");
  const [localContent, setLocalContent] = useState(t.content ?? "");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [viewMode, setViewMode] = useState<"speakers" | "text">("speakers");
  const editorRef = useRef<HTMLDivElement>(null);
  const saveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Track whether the user is currently editing so we don't overwrite their work
  const isEditingRef = useRef(false);

  // Parse segments from the transcription
  const segments: TranscriptSegment[] = useMemo(() => {
    if (!t.segments) return [];
    try {
      const parsed = JSON.parse(t.segments);
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }, [t.segments]);

  const hasSpeakers = useMemo(
    () => segments.some(s => s.speaker != null && s.speaker !== ""),
    [segments]
  );

  // Sync the editor DOM whenever:
  // - t.content arrives/changes (e.g. transcription just completed via polling)
  // - the accordion is opened (editor div just mounted)
  useEffect(() => {
    if (!editorRef.current) return;           // editor not in DOM yet
    if (isEditingRef.current) return;         // user is actively editing
    if (t.content == null) return;            // nothing to show
    // Only update DOM if content actually differs to avoid resetting cursor position
    if (editorRef.current.innerText !== t.content) {
      editorRef.current.innerText = t.content;
    }
    setLocalContent(t.content);
  }, [t.content, t.status, isExpanded, viewMode]);

  const handleInput = useCallback(() => {
    const text = editorRef.current?.innerText ?? "";
    setLocalContent(text);
    setSaveState("saving");
    isEditingRef.current = true;

    if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
    saveTimerRef.current = setTimeout(async () => {
      try {
        await updateTranscriptionContent(t.id, text);
        setSaveState("saved");
        isEditingRef.current = false;
        setTimeout(() => setSaveState("idle"), 2000);
      } catch {
        setSaveState("idle");
        isEditingRef.current = false;
      }
    }, 900);
  }, [t.id]);

  const handleCopy = async () => {
    let text: string;
    if (hasSpeakers && viewMode === "speakers") {
      // Copy with speaker labels
      text = segments
        .map(s => `[${formatTimestamp(s.start)}] ${s.speaker ?? "?"}: ${s.text}`)
        .join("\n");
    } else {
      text = editorRef.current?.innerText ?? localContent;
    }
    await navigator.clipboard.writeText(text);
  };

  const handleDelete = async () => {
    try {
      await deleteTranscription(t.id);
      onDeleted(t.id);
    } catch (e) {
      console.error("delete failed", e);
    }
  };

  const saveLabel = saveState === "saving" ? "saving…" : saveState === "saved" ? "✓ saved" : "";
  const isRunning = t.status === "running" || t.status === "pending";
  const showSpeakerView = hasSpeakers && viewMode === "speakers";

  return (
    <div className={`transcription-item ${isExpanded ? "expanded" : ""}`}>
      {/* Header row */}
      <div className="transcription-header">
        <span className="t-chevron" onClick={() => setIsExpanded(v => !v)}>
          {isExpanded ? "▼" : "▶"}
        </span>
        <span className="t-model" onClick={() => setIsExpanded(v => !v)}>{t.model}</span>
        {hasSpeakers && (
          <span className="t-diarized-badge">diarized</span>
        )}
        <span className={`t-status status-${t.status}`}>{t.status}</span>
        <span className="t-date">{formatDate(t.created_at)}</span>
        <div className="t-actions">
          {/* Rerun with same model */}
          <button
            className="btn-icon"
            title={`Re-run with ${t.model}`}
            disabled={!canRerun || isRunning}
            onClick={() => onRerun(t.model as WhisperModel)}
          >
            ↺
          </button>
          {/* Copy */}
          <button
            className="btn-icon"
            title="Copy text"
            onClick={handleCopy}
            disabled={!t.content}
          >
            ⎘
          </button>
          {/* Delete */}
          <button
            className="btn-icon danger"
            title="Delete transcription"
            onClick={() => setConfirmDelete(true)}
          >
            ✕
          </button>
        </div>
      </div>

      {/* Expanded body */}
      {isExpanded && (
        <div className="transcription-body">
          {isRunning ? (
            <div className="hint">⏳ Transcription in progress…</div>
          ) : t.status === "failed" ? (
            <div className="hint" style={{ color: "var(--danger)" }}>⚠ Transcription failed.</div>
          ) : (
            <>
              <div className="editor-toolbar">
                <div className="editor-toolbar-left">
                  <button className="btn btn-ghost btn-sm" onClick={handleCopy}>⎘ Copy</button>
                  {hasSpeakers && (
                    <>
                      <span className="divider" />
                      <button
                        className={`btn btn-sm ${viewMode === "speakers" ? "btn-primary" : "btn-ghost"}`}
                        onClick={() => setViewMode("speakers")}
                      >
                        Speakers
                      </button>
                      <button
                        className={`btn btn-sm ${viewMode === "text" ? "btn-primary" : "btn-ghost"}`}
                        onClick={() => setViewMode("text")}
                      >
                        Plain text
                      </button>
                    </>
                  )}
                </div>
                <span className={`editor-save-indicator ${saveState}`}>{saveLabel}</span>
              </div>

              {showSpeakerView ? (
                <div className="speaker-transcript">
                  {segments.map((seg, i) => (
                    <div key={i} className="speaker-segment">
                      <div className="speaker-segment-header">
                        <span
                          className="speaker-label"
                          style={{ color: seg.speaker_color ?? "var(--accent)" }}
                        >
                          <span
                            className="speaker-dot"
                            style={{ background: seg.speaker_color ?? "var(--accent)" }}
                          />
                          {seg.speaker ?? "Speaker ?"}
                        </span>
                        <span className="speaker-timestamp">
                          {formatTimestamp(seg.start)} — {formatTimestamp(seg.end)}
                        </span>
                      </div>
                      <div className="speaker-segment-text">{seg.text}</div>
                    </div>
                  ))}
                </div>
              ) : (
                <div
                  ref={editorRef}
                  className="notion-editor"
                  contentEditable
                  suppressContentEditableWarning
                  data-placeholder="No transcription text yet…"
                  onInput={handleInput}
                  spellCheck={false}
                />
              )}
            </>
          )}
        </div>
      )}

      {confirmDelete && (
        <ConfirmDialog
          title="Delete Transcription"
          message={`Delete the "${t.model}" transcription from ${formatDate(t.created_at)}? This cannot be undone.`}
          confirmLabel="Delete"
          danger
          onConfirm={handleDelete}
          onCancel={() => setConfirmDelete(false)}
        />
      )}
    </div>
  );
}

// ─── RecordingRow ─────────────────────────────────────────────────────────────

interface RecordingRowProps {
  recording: Recording;
  onDeleted: (id: number) => void;
}

function RecordingRow({ recording: rec, onDeleted }: RecordingRowProps) {
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleteFile, setDeleteFile] = useState(true);

  const audioSrc = rec.file_path ? convertFileSrc(rec.file_path) : null;

  const handleDelete = async () => {
    try {
      await deleteRecording(rec.id, deleteFile);
      onDeleted(rec.id);
    } catch (e) {
      console.error("delete recording failed", e);
    }
  };

  return (
    <div className="recording-row">
      <div className="recording-row-header">
        <div className="recording-row-meta">
          <strong>Recording #{rec.id}</strong>
          <span>{formatDate(rec.started_at)}</span>
          {rec.duration_seconds != null && <span>⏱ {formatDuration(rec.duration_seconds)}</span>}
          {!rec.stopped_at && <span style={{ color: "var(--danger)" }}>● Active</span>}
        </div>
        <button
          className="btn-icon danger"
          title="Delete recording"
          onClick={() => setConfirmDelete(true)}
        >
          ✕
        </button>
      </div>
      {audioSrc && rec.stopped_at && (
        <audio controls src={audioSrc} preload="metadata" />
      )}
      {confirmDelete && (
        <ConfirmDialog
          title="Delete Recording"
          message="Remove this recording from the library?"
          confirmLabel="Delete"
          danger
          onConfirm={handleDelete}
          onCancel={() => setConfirmDelete(false)}
        />
      )}
    </div>
  );
}

// ─── MeetingDetail ───────────────────────────────────────────────────────────

interface Props {
  meeting: Meeting;
  onMeetingUpdated: () => void;
}

export function MeetingDetail({ meeting, onMeetingUpdated }: Props) {
  const [recordings, setRecordings] = useState<Recording[]>([]);
  const [transcriptions, setTranscriptions] = useState<Transcription[]>([]);
  const [isRecording, setIsRecording] = useState(false);
  const [selectedModel, setSelectedModel] = useState<WhisperModel>("small");
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [callDetection, setCallDetection] = useState<CallDetectionResult | null>(null);
  const callPollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const [isStartingTranscription, setIsStartingTranscription] = useState(false);
  const [diarizeStatus, setDiarizeStatus] = useState<DiarizeStatus | null>(null);
  // IDs of transcriptions currently being polled
  const pollingRef = useRef<Set<number>>(new Set());
  const pollIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // ── Data loading ────────────────────────────────────────────────────────────

  const loadRecordings = useCallback(async () => {
    try {
      const list = await listRecordings(meeting.id);
      setRecordings(list);
    } catch { /* non-critical */ }
  }, [meeting.id]);

  const loadTranscriptions = useCallback(async () => {
    try {
      const list = await listTranscriptions(meeting.id);
      setTranscriptions(list);
      return list;
    } catch {
      return [];
    }
  }, [meeting.id]);

  useEffect(() => {
    setRecordings([]);
    setTranscriptions([]);
    setIsRecording(meeting.status === "recording");
    setError(null);
    setStatusMessage(null);
    pollingRef.current.clear();
    loadRecordings();
    loadTranscriptions();
  }, [meeting.id]);

  // ── Check diarization availability (once) ──────────────────────────────────
  useEffect(() => {
    getDiarizeStatus().then(setDiarizeStatus).catch(() => {});
  }, []);

  // ── Call detection polling (every 8s, paused while recording) ────────────

  const runCallDetection = useCallback(async () => {
    try {
      const result = await detectCall();
      setCallDetection(result);
    } catch {
      // non-critical, ignore errors
    }
  }, []);

  useEffect(() => {
    // Run immediately on mount
    runCallDetection();
    // Poll every 8 seconds when not recording
    if (!isRecording) {
      callPollRef.current = setInterval(runCallDetection, 8000);
    }
    return () => {
      if (callPollRef.current) {
        clearInterval(callPollRef.current);
        callPollRef.current = null;
      }
    };
  }, [isRecording, runCallDetection]);

  // ── Polling for running transcriptions ────────────────────────────────────

  const pollRunningTranscriptions = useCallback(async () => {
    const running = transcriptions.filter(
      t => t.status === "running" || t.status === "pending"
    );
    if (running.length === 0) return;

    let anyFinished = false;
    for (const t of running) {
      try {
        const res = await getTranscriptionStatus(t.id);
        const updated = res.transcription;
        if (updated.status !== t.status) {
          anyFinished = true;
          setTranscriptions(prev =>
            prev.map(x => x.id === updated.id ? updated : x)
          );
          if (updated.status === "completed" || updated.status === "failed") {
            pollingRef.current.delete(t.id);
            if (updated.status === "completed") {
              setStatusMessage("✓ Transcription complete!");
              onMeetingUpdated();
            }
          }
        }
      } catch { /* ignore poll errors */ }
    }

    if (anyFinished) {
      await loadRecordings();
    }
  }, [transcriptions, loadRecordings, onMeetingUpdated]);

  // Set up polling interval whenever there are running transcriptions
  useEffect(() => {
    const hasRunning = transcriptions.some(
      t => t.status === "running" || t.status === "pending"
    );
    if (hasRunning) {
      if (!pollIntervalRef.current) {
        pollIntervalRef.current = setInterval(pollRunningTranscriptions, 2500);
      }
    } else {
      if (pollIntervalRef.current) {
        clearInterval(pollIntervalRef.current);
        pollIntervalRef.current = null;
      }
    }
    return () => {
      if (pollIntervalRef.current) {
        clearInterval(pollIntervalRef.current);
        pollIntervalRef.current = null;
      }
    };
  }, [transcriptions, pollRunningTranscriptions]);

  // ── Recording ────────────────────────────────────────────────────────────

  const handleStartRecording = async () => {
    setError(null);
    setStatusMessage("Starting recording…");
    try {
      await startRecording(meeting.id);
      setIsRecording(true);
      setStatusMessage("● Recording in progress…");
      onMeetingUpdated();
      await loadRecordings();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to start recording");
      setStatusMessage(null);
    }
  };

  const handleStopRecording = async () => {
    setError(null);
    setStatusMessage("Stopping…");
    try {
      await stopRecording();
      setIsRecording(false);
      setStatusMessage("Recording saved.");
      onMeetingUpdated();
      await loadRecordings();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to stop recording");
      setStatusMessage(null);
      setIsRecording(false);
    }
  };

  // ── Transcription ────────────────────────────────────────────────────────

  const runTranscription = async (model: WhisperModel) => {
    setError(null);
    setIsStartingTranscription(true);
    setStatusMessage(`Starting transcription (${model})…`);
    try {
      const result = await startTranscription(meeting.id, model);
      // Create a pending placeholder in the list immediately
      const pending: Transcription = {
        id: result.transcription_id,
        meeting_id: meeting.id,
        recording_id: 0,
        model,
        status: "pending",
        content: null,
        segments: null,
        created_at: new Date().toISOString().replace("Z", ""),
      };
      setTranscriptions(prev => [pending, ...prev]);
      setStatusMessage(`Transcribing with "${model}"… This may take several minutes.`);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to start transcription");
      setStatusMessage(null);
    } finally {
      setIsStartingTranscription(false);
    }
  };

  const handleTranscriptionDeleted = (id: number) => {
    setTranscriptions(prev => prev.filter(t => t.id !== id));
  };

  const handleRecordingDeleted = (id: number) => {
    setRecordings(prev => prev.filter(r => r.id !== id));
  };

  const hasCompletedRecording = recordings.some(r => r.stopped_at != null);
  const canRecord = !isRecording && meeting.status !== "recording";
  const canTranscribe = !isStartingTranscription && !isRecording && hasCompletedRecording;
  const hasRunningTranscription = transcriptions.some(
    t => t.status === "running" || t.status === "pending"
  );

  return (
    <main className="main-content">
      {/* ── Header ── */}
      <div className="detail-header">
        <h2 className="detail-title">{meeting.title}</h2>
        <div className="detail-meta">
          Created {formatDate(meeting.created_at)}&nbsp;·&nbsp;
          <span className={`status-badge status-${meeting.status}`}>{meeting.status}</span>
        </div>
      </div>

      {/* ── Call detection banner ── */}
      {callDetection && callDetection.detected && !isRecording && (
        <div className="call-detection-banner">
          <div className="call-detection-left">
            <span className="call-dot" />
            <span className="call-detection-text">
              {(() => {
                const dedicated = callDetection.calls.filter(c => !c.is_browser);
                const browsers  = callDetection.calls.filter(c => c.is_browser);
                if (dedicated.length > 0) {
                  return `${dedicated[0].app} call detected`;
                }
                return `${browsers[0].app} — possible web call`;
              })()}
            </span>
            {callDetection.has_loopback && (
              <span className="call-loopback-badge">+ system audio</span>
            )}
          </div>
          <button
            className="btn btn-danger btn-sm"
            onClick={handleStartRecording}
            disabled={!canRecord}
          >
            ⏺ Record now
          </button>
        </div>
      )}

      {/* ── Status / Error banners ── */}
      {statusMessage && (
        <div className={`status-banner ${error ? "error" : "info"}`}>{statusMessage}</div>
      )}
      {error && <div className="status-banner error">{error}</div>}

      {/* ── Recording Controls ── */}
      <section className="card">
        <h3 className="card-title">🎙 Recording</h3>
        <div className="controls-row">
          {!isRecording ? (
            <button
              className="btn btn-danger"
              onClick={handleStartRecording}
              disabled={!canRecord || isStartingTranscription}
            >
              ⏺ Start Recording
            </button>
          ) : (
            <button className="btn btn-secondary" onClick={handleStopRecording}>
              <span className="recording-dot" style={{ display: "inline-block" }} />
              Stop Recording
            </button>
          )}
        </div>
        {isRecording && (
          <div className="recording-indicator">
            <span className="recording-dot" /> Recording in progress…
          </div>
        )}

        {/* Recordings list */}
        {recordings.length > 0 && (
          <div className="recordings-list">
            {recordings.map(rec => (
              <RecordingRow
                key={rec.id}
                recording={rec}
                onDeleted={handleRecordingDeleted}
              />
            ))}
          </div>
        )}
        {!isRecording && recordings.length === 0 && (
          <p className="hint" style={{ marginTop: 10 }}>No recordings yet. Start recording to begin.</p>
        )}
      </section>

      {/* ── Transcription Controls ── */}
      <section className="card">
        <h3 className="card-title">📝 Transcription</h3>
        <div className="controls-row">
          <select
            className="select"
            value={selectedModel}
            onChange={e => setSelectedModel(e.target.value as WhisperModel)}
            disabled={isStartingTranscription || hasRunningTranscription}
          >
            {WHISPER_MODELS.map(m => (
              <option key={m} value={m}>{m}</option>
            ))}
          </select>
          <button
            className="btn btn-primary"
            onClick={() => runTranscription(selectedModel)}
            disabled={!canTranscribe || hasRunningTranscription}
          >
            {isStartingTranscription ? "Starting…" : hasRunningTranscription ? "⏳ Running…" : "▶ Run Transcription"}
          </button>
        </div>
        {!hasCompletedRecording && !isRecording && (
          <p className="hint">Record a meeting first, then transcribe it.</p>
        )}
        {diarizeStatus && (
          <p className="hint" style={{ marginTop: 8 }}>
            {diarizeStatus.available ? (
              <span style={{ color: "var(--success)" }}>
                Speaker diarization enabled (local, SpeechBrain)
              </span>
            ) : (
              <span>
                Speaker diarization unavailable: {diarizeStatus.reason}
              </span>
            )}
          </p>
        )}
      </section>

      {/* ── Transcription History ── */}
      {transcriptions.length > 0 && (
        <section className="card">
          <h3 className="card-title">
            Versions
            <span className="badge">{transcriptions.length}</span>
          </h3>
          <div className="transcription-list">
            {transcriptions.map(t => (
              <TranscriptEditor
                key={t.id}
                transcription={t}
                onDeleted={handleTranscriptionDeleted}
                onRerun={runTranscription}
                canRerun={canTranscribe && !hasRunningTranscription}
              />
            ))}
          </div>
        </section>
      )}
    </main>
  );
}
