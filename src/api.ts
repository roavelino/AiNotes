/**
 * Thin wrapper around Tauri commands.
 * All commands return JSON strings that we parse here.
 */
import { invoke } from "@tauri-apps/api/core";
import type { Meeting, Recording, Transcription } from "./types";

async function call<T>(command: string, args?: Record<string, unknown>): Promise<T> {
  const raw = await invoke<string>(command, args);
  const parsed = JSON.parse(raw) as Record<string, unknown>;
  if (parsed.error) {
    throw new Error(parsed.error as string);
  }
  return parsed as unknown as T;
}

// ─── Meetings ─────────────────────────────────────────────────────────────────

export async function createMeeting(title: string): Promise<Meeting> {
  const result = await call<{ success: boolean; meeting: Meeting }>("create_meeting", { title });
  return result.meeting;
}

export async function listMeetings(): Promise<Meeting[]> {
  const result = await call<{ success: boolean; meetings: Meeting[] }>("list_meetings");
  return result.meetings;
}

export async function deleteMeeting(meetingId: number): Promise<{ success: boolean }> {
  return call("delete_meeting", { meetingId });
}

export interface SearchResult {
  meeting_id: number;
  title: string;
  created_at: string;
  status: string;
  title_match: string;
  content_match: string;
}

export async function searchMeetings(query: string): Promise<SearchResult[]> {
  const result = await call<{ success: boolean; results: SearchResult[] }>(
    "search_meetings",
    { query }
  );
  return result.results;
}

// ─── Recordings ───────────────────────────────────────────────────────────────

export async function startRecording(meetingId: number): Promise<{ success: boolean; status: string }> {
  return call("start_recording", { meetingId });
}

export async function stopRecording(): Promise<{ success: boolean }> {
  return call("stop_recording");
}

export async function listRecordings(meetingId: number): Promise<Recording[]> {
  const result = await call<{ success: boolean; recordings: Recording[] }>(
    "list_recordings",
    { meetingId }
  );
  return result.recordings;
}

export async function deleteRecording(recordingId: number, deleteFile: boolean): Promise<{ success: boolean }> {
  return call("delete_recording", { recordingId, deleteFile });
}

// ─── Transcriptions ───────────────────────────────────────────────────────────

/** Non-blocking: creates the DB entry and spawns the worker. Returns the transcription_id immediately. */
export async function startTranscription(
  meetingId: number,
  model: string
): Promise<{ success: boolean; transcription_id: number }> {
  return call("start_transcription", { meetingId, model });
}

/** Poll a single transcription's status from the DB (fast). */
export async function getTranscriptionStatus(
  transcriptionId: number
): Promise<{ success: boolean; transcription: Transcription }> {
  return call("get_transcription_status", { transcriptionId });
}

export async function listTranscriptions(meetingId: number): Promise<Transcription[]> {
  const result = await call<{ success: boolean; transcriptions: Transcription[] }>(
    "list_transcriptions",
    { meetingId }
  );
  return result.transcriptions;
}

export async function deleteTranscription(transcriptionId: number): Promise<{ success: boolean }> {
  return call("delete_transcription", { transcriptionId });
}

export async function updateTranscriptionContent(
  transcriptionId: number,
  content: string
): Promise<{ success: boolean; transcription: Transcription }> {
  return call("update_transcription_content", { transcriptionId, content });
}

// ─── Diarization ─────────────────────────────────────────────────────────────

export interface TranscriptSegment {
  start: number;
  end: number;
  text: string;
  speaker?: string;
  speaker_color?: string;
}

export interface DiarizeStatus {
  success: boolean;
  available: boolean;
  reason: string;
  torch?: string;
  speechbrain?: string;
  torch_cuda?: boolean;
}

export async function getDiarizeStatus(): Promise<DiarizeStatus> {
  return call("get_diarize_status");
}

// ─── System ───────────────────────────────────────────────────────────────────

export interface CallInfo {
  app: string;
  process: string;
  is_browser: boolean;
  pid: number;
}

export interface CallDetectionResult {
  success: boolean;
  detected: boolean;
  has_loopback: boolean;
  calls: CallInfo[];
  error: string | null;
}

export async function detectCall(): Promise<CallDetectionResult> {
  return call("detect_call");
}
