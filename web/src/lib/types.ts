/**
 * Shared contracts mirrored from the FastAPI backend (`/backend/main.py`,
 * `/backend/database.py`). Keep these in sync with the API response shapes.
 */

export type NoteStatus = "uploading" | "processing" | "ready" | "failed";

export interface Utterance {
  speaker?: string;
  speaker_id?: string;
  start?: number;
  end?: number;
  start_time?: number;
  end_time?: number;
  text?: string;
  transcript?: string;
}

export interface NoteSummary {
  id: string;
  org_id?: string;
  user_id?: string;
  title: string;
  status?: NoteStatus | string;
  created_at: string;
  summary?: string;
  audio_public_id?: string | null;
  audio_path?: string | null;
  error_message?: string | null;
}

export interface NoteDetail extends NoteSummary {
  transcript: string;
  summary: string;
  action_items?: unknown[];
  utterances: Utterance[];
  speaker_map: Record<string, string>;
  audio_url?: string;
}

export interface Commitment {
  id: string;
  org_id?: string;
  user_id?: string;
  note_id: string;
  note_title: string;
  owner?: string | null;
  commitment_text: string;
  item_type?: string | null;
  deadline?: string | null;
  status?: string | null;
  speaker?: string | null;
  speaker_id?: string | null;
  start_time?: number | null;
  end_time?: number | null;
  created_at?: string | null;
  verified?: boolean | null;
  verified_by?: string | null;
}

export interface IntelligenceAlert {
  id: string;
  org_id?: string;
  alert_type?: string;
  severity?: string;
  title?: string;
  explanation?: string;
  old_note_id?: string;
  old_note_title?: string;
  old_speaker?: string;
  old_speaker_name?: string;
  old_start_time?: number;
  new_note_id?: string;
  new_note_title?: string;
  new_speaker?: string;
  new_speaker_name?: string;
  new_start_time?: number;
  status?: string;
  created_at?: string;
}

export interface OrgSettings {
  org_id: string;
  retention_days: number;
  zero_data_retention: boolean;
  slack_webhook_url?: string | null;
  custom_webhook_url?: string | null;
  updated_at?: string | null;
}

export interface MemorySource {
  id?: string;
  note_id: string;
  note_title: string;
  speaker?: string;
  start_time?: number;
  text?: string;
  distance?: number;
}

export interface MemoryAnswer {
  answer: string;
  sources: MemorySource[];
}

export interface SignedUploadResponse {
  note_id: string;
  org_id: string;
  status: string;
  audio_public_id: string;
  upload_url: string;
  signature: string;
  timestamp: number;
  api_key: string;
  cloud_name: string;
  folder: string;
  public_id: string;
  effective_public_id: string;
  resource_type: string;
  local_fallback: boolean;
}

export interface ProcessAudioResponse {
  note_id: string;
  status: string;
  org_id: string;
  mode?: string;
  error?: string;
}

export interface NoteStatusResponse {
  note_id: string;
  org_id: string;
  title: string;
  status: NoteStatus | string;
  error_message: string;
  audio_public_id: string;
  audio_url: string;
  created_at: string;
}

export interface ShareLinkResponse {
  message: string;
  note_id: string;
  token: string;
  share_url: string;
  hide_transcript: boolean;
  expires_at?: string | null;
  created_at?: string | null;
}

export interface ShareLinkOptions {
  hide_transcript?: boolean;
  expires_in_days?: number | null;
}

export interface PublicShareDecision extends Commitment {
  speaker_name?: string;
}

export interface PublicShareClip {
  commitment_id: string;
  start_time: number;
  end_time: number;
  url: string;
}

export interface PublicShareAudio {
  hide_transcript: boolean;
  audio_public_id?: string;
  audio_url?: string;
  clips?: PublicShareClip[];
}

export interface PublicShare {
  note_id: string;
  title: string;
  created_at: string;
  hide_transcript: boolean;
  speaker_map: Record<string, string>;
  decisions: PublicShareDecision[];
  alerts: IntelligenceAlert[];
  audio: PublicShareAudio;
  transcript?: string;
}
