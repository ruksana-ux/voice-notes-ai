import type {
  Commitment,
  IntelligenceAlert,
  MemoryAnswer,
  NoteDetail,
  NoteStatusResponse,
  NoteSummary,
  OrgSettings,
  ProcessAudioResponse,
  PublicShare,
  ShareLinkOptions,
  ShareLinkResponse,
  SignedUploadResponse,
} from "./types";

const RAW_BASE =
  process.env.NEXT_PUBLIC_BACKEND_API_URL?.trim() || "http://127.0.0.1:8000";

/** Normalized backend origin without a trailing slash. */
export const BACKEND_API_URL = RAW_BASE.replace(/\/+$/, "");

export type TokenGetter = () => Promise<string | null>;

export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(status: number, detail: unknown, message?: string) {
    super(message || `Request failed with status ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

/** Produces a human-readable message from any error, including FastAPI's `detail`. */
export function apiErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    const detail = error.detail;
    if (typeof detail === "string") return detail;
    if (detail && typeof detail === "object" && "detail" in detail) {
      const inner = (detail as { detail: unknown }).detail;
      if (typeof inner === "string") return inner;
    }
    return error.message;
  }
  return error instanceof Error ? error.message : "Unexpected error";
}

async function parseErrorDetail(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    try {
      return await response.text();
    } catch {
      return null;
    }
  }
}

class ApiClient {
  constructor(private readonly getToken?: TokenGetter) {}

  private async request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const headers = new Headers(init.headers);

    if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }

    if (this.getToken) {
      const token = await this.getToken();
      if (token) headers.set("Authorization", `Bearer ${token}`);
    }

    const response = await fetch(`${BACKEND_API_URL}${path}`, {
      ...init,
      headers,
      cache: "no-store",
    });

    if (!response.ok) {
      throw new ApiError(
        response.status,
        await parseErrorDetail(response),
        `${response.status} ${response.statusText}`,
      );
    }

    if (response.status === 204) return undefined as T;
    const text = await response.text();
    if (!text) return undefined as T;
    return JSON.parse(text) as T;
  }

  // ---- Notes -----------------------------------------------------------
  listNotes(): Promise<NoteSummary[]> {
    return this.request<NoteSummary[]>("/api/notes");
  }

  getNote(noteId: string): Promise<NoteDetail> {
    return this.request<NoteDetail>(`/api/notes/${encodeURIComponent(noteId)}`);
  }

  getNoteStatus(noteId: string): Promise<NoteStatusResponse> {
    return this.request<NoteStatusResponse>(
      `/api/notes/${encodeURIComponent(noteId)}/status`,
    );
  }

  deleteNote(noteId: string): Promise<{ message: string; note_id: string }> {
    return this.request(`/api/notes/${encodeURIComponent(noteId)}`, {
      method: "DELETE",
    });
  }

  updateSpeakers(
    noteId: string,
    speakerMap: Record<string, string>,
  ): Promise<{ message: string; note_id: string; speaker_map: Record<string, string> }> {
    return this.request(`/api/notes/${encodeURIComponent(noteId)}/speakers`, {
      method: "PATCH",
      body: JSON.stringify({ speaker_map: speakerMap }),
    });
  }

  // ---- Audio pipeline --------------------------------------------------
  signedUpload(title: string): Promise<SignedUploadResponse> {
    return this.request<SignedUploadResponse>("/api/audio/signed-upload", {
      method: "POST",
      body: JSON.stringify({ title }),
    });
  }

  processAudio(payload: {
    note_id: string;
    audio_public_id?: string;
    audio_url?: string;
    title?: string;
  }): Promise<ProcessAudioResponse> {
    return this.request<ProcessAudioResponse>("/api/audio/process", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  // ---- Commitments & alerts -------------------------------------------
  listCommitments(params?: {
    status?: string;
    owner?: string;
    item_type?: string;
  }): Promise<Commitment[]> {
    const search = new URLSearchParams();
    if (params?.status) search.set("status", params.status);
    if (params?.owner) search.set("owner", params.owner);
    if (params?.item_type) search.set("item_type", params.item_type);
    const query = search.toString();
    return this.request<Commitment[]>(`/api/commitments${query ? `?${query}` : ""}`);
  }

  verifyCommitment(
    commitmentId: string,
    verified?: boolean,
  ): Promise<{ message: string; id: string; verified: boolean; verified_by: string | null }> {
    return this.request(`/api/commitments/${encodeURIComponent(commitmentId)}/verify`, {
      method: "PATCH",
      body: JSON.stringify(verified === undefined ? {} : { verified }),
    });
  }

  updateCommitmentStatus(
    commitmentId: string,
    status: string,
  ): Promise<{ message: string; id: string; status: string }> {
    return this.request(`/api/commitments/${encodeURIComponent(commitmentId)}`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    });
  }

  listAlerts(params?: {
    status?: string;
    alert_type?: string;
    note_id?: string;
  }): Promise<IntelligenceAlert[]> {
    const search = new URLSearchParams();
    if (params?.status) search.set("status", params.status);
    if (params?.alert_type) search.set("alert_type", params.alert_type);
    if (params?.note_id) search.set("note_id", params.note_id);
    const query = search.toString();
    return this.request<IntelligenceAlert[]>(
      `/api/intelligence/alerts${query ? `?${query}` : ""}`,
    );
  }

  resolveAlert(alertId: string): Promise<{ message: string; id: string; status: string }> {
    return this.request(`/api/intelligence/alerts/${encodeURIComponent(alertId)}`, {
      method: "PATCH",
      body: JSON.stringify({ status: "resolved" }),
    });
  }

  // ---- Cross-meeting RAG ----------------------------------------------
  memoryAsk(question: string, topK = 6): Promise<MemoryAnswer> {
    return this.request<MemoryAnswer>("/api/memory/ask", {
      method: "POST",
      body: JSON.stringify({ question, top_k: topK }),
    });
  }

  // ---- Organization privacy settings ----------------------------------
  getOrgSettings(): Promise<OrgSettings> {
    return this.request<OrgSettings>("/api/org/settings");
  }

  updateOrgSettings(payload: {
    retention_days?: number;
    zero_data_retention?: boolean;
    slack_webhook_url?: string;
    custom_webhook_url?: string;
  }): Promise<OrgSettings> {
    return this.request<OrgSettings>("/api/org/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  }

  // ---- B2B2C share links ----------------------------------------------
  createShareLink(
    noteId: string,
    options: ShareLinkOptions = {},
  ): Promise<ShareLinkResponse> {
    return this.request(`/api/notes/${encodeURIComponent(noteId)}/share`, {
      method: "POST",
      body: JSON.stringify(options),
    });
  }

  revokeShareLinks(
    noteId: string,
  ): Promise<{ message: string; note_id: string; revoked: number }> {
    return this.request(`/api/notes/${encodeURIComponent(noteId)}/share`, {
      method: "DELETE",
    });
  }
}

/** Creates an authenticated client. Pass Clerk's `getToken` from `useAuth()`. */
export function createApiClient(getToken?: TokenGetter): ApiClient {
  return new ApiClient(getToken);
}

export type { ApiClient };

/** Unauthenticated fetch for the public B2B2C share portal. */
export async function fetchPublicShare(token: string): Promise<PublicShare> {
  const response = await fetch(
    `${BACKEND_API_URL}/api/public/share/${encodeURIComponent(token)}`,
    { cache: "no-store" },
  );
  if (!response.ok) {
    throw new ApiError(
      response.status,
      await parseErrorDetail(response),
      `${response.status} ${response.statusText}`,
    );
  }
  return (await response.json()) as PublicShare;
}

/** Uploads a Blob directly to Cloudinary with real progress reporting. */
export function uploadToCloudinary(
  uploadUrl: string,
  file: Blob,
  fields: Record<string, string | number>,
  onProgress?: (percent: number) => void,
  fileName = "recording.webm",
): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    form.append("file", file, fileName);
    for (const [key, value] of Object.entries(fields)) {
      form.append(key, String(value));
    }

    const xhr = new XMLHttpRequest();
    xhr.open("POST", uploadUrl, true);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress(Math.round((event.loaded / event.total) * 100));
      }
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(xhr.responseText ? JSON.parse(xhr.responseText) : {});
        } catch {
          resolve(xhr.responseText);
        }
      } else {
        reject(new ApiError(xhr.status, xhr.responseText, xhr.statusText));
      }
    };
    xhr.onerror = () => reject(new ApiError(0, null, "Network error during upload"));
    xhr.onabort = () => reject(new ApiError(0, null, "Upload aborted"));
    xhr.send(form);
  });
}
