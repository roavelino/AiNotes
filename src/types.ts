export interface Meeting {
  id: number;
  title: string;
  created_at: string;
  status: string;
}

export interface Recording {
  id: number;
  meeting_id: number;
  file_path: string;
  started_at: string;
  stopped_at: string | null;
  duration_seconds: number | null;
}

export interface TranscriptSegment {
  start: number;
  end: number;
  text: string;
  speaker?: string;
  speaker_color?: string;
}

export interface Transcription {
  id: number;
  recording_id: number;
  meeting_id: number;
  model: string;
  status: "pending" | "running" | "completed" | "failed";
  content: string | null;
  segments: string | null;  // JSON string of TranscriptSegment[]
  created_at: string;
}

export type WhisperModel = "tiny" | "base" | "small" | "medium" | "large-v2";

export const WHISPER_MODELS: WhisperModel[] = ["tiny", "base", "small", "medium", "large-v2"];
