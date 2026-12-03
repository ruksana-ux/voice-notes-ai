"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  CloudUpload,
  FileAudio,
  Loader2,
  Mic,
  Square,
  UploadCloud,
} from "lucide-react";
import { apiErrorMessage, uploadToCloudinary } from "@/lib/api";
import { useApiClient } from "@/lib/client";
import { cn, formatClock } from "@/lib/utils";

type Stage = "idle" | "uploading" | "processing" | "done" | "error";

interface UploadDropzoneProps {
  onUploaded: (noteId: string) => void;
  onClose?: () => void;
}

export function UploadDropzone({ onUploaded, onClose }: UploadDropzoneProps) {
  const api = useApiClient();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<number | null>(null);

  const [title, setTitle] = useState("Untitled Recording");
  const [dragActive, setDragActive] = useState(false);
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [stage, setStage] = useState<Stage>("idle");
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const busy = stage === "uploading" || stage === "processing";

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) window.clearInterval(timerRef.current);
      try {
        recorderRef.current?.stop();
      } catch {
        // already stopped
      }
      streamRef.current?.getTracks().forEach((track) => track.stop());
    };
  }, []);

  const beginUpload = async (file: File) => {
    const cleanTitle = title.trim() || "Untitled Recording";
    setStage("uploading");
    setProgress(0);
    setError(null);

    try {
      const signed = await api.signedUpload(cleanTitle);

      if (signed.local_fallback || !signed.upload_url) {
        throw new Error(
          "Cloudinary is not configured on the backend, so direct-to-cloud upload is unavailable. Add CLOUDINARY_* keys and retry.",
        );
      }

      await uploadToCloudinary(
        signed.upload_url,
        file,
        {
          api_key: signed.api_key,
          timestamp: signed.timestamp,
          signature: signed.signature,
          folder: signed.folder,
          public_id: signed.public_id,
        },
        setProgress,
        file.name,
      );

      setStage("processing");
      await api.processAudio({
        note_id: signed.note_id,
        audio_public_id: signed.audio_public_id,
        title: cleanTitle,
      });

      setStage("done");
      onUploaded(signed.note_id);
    } catch (uploadError) {
      setStage("error");
      setError(apiErrorMessage(uploadError));
    }
  };

  const handleFile = (file: File | undefined | null) => {
    if (!file) return;
    if (!file.type.startsWith("audio/") && !/\.(wav|mp3|m4a|webm|ogg|mp4)$/i.test(file.name)) {
      setStage("error");
      setError("Please choose an audio file (wav, mp3, m4a, webm or ogg).");
      return;
    }
    void beginUpload(file);
  };

  const startRecording = async () => {
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;

      const candidates = [
        "audio/webm;codecs=opus",
        "audio/webm",
        "audio/mp4",
      ];
      const mimeType = candidates.find(
        (candidate) =>
          typeof MediaRecorder !== "undefined" &&
          MediaRecorder.isTypeSupported(candidate),
      );

      const recorder = new MediaRecorder(
        stream,
        mimeType ? { mimeType } : undefined,
      );
      chunksRef.current = [];

      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) chunksRef.current.push(event.data);
      };
      recorder.onstop = () => {
        const type = recorder.mimeType || "audio/webm";
        const blob = new Blob(chunksRef.current, { type });
        stream.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        const extension = type.includes("mp4")
          ? "mp4"
          : type.includes("ogg")
            ? "ogg"
            : "webm";
        const file = new File(
          [blob],
          `recording-${Date.now()}.${extension}`,
          { type },
        );
        void beginUpload(file);
      };

      recorder.start();
      recorderRef.current = recorder;
      setRecording(true);
      setRecordSeconds(0);
      if (timerRef.current !== null) window.clearInterval(timerRef.current);
      timerRef.current = window.setInterval(
        () => setRecordSeconds((value) => value + 1),
        1000,
      );
    } catch (recordError) {
      setError(
        recordError instanceof Error
          ? `Microphone unavailable: ${recordError.message}`
          : "Microphone unavailable.",
      );
    }
  };

  const stopRecording = () => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    setRecording(false);
    try {
      recorderRef.current?.stop();
    } catch {
      // recorder already stopped
    }
  };

  return (
    <section className="rounded-2xl border border-indigo-500/20 bg-slate-900/50 p-4">
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <CloudUpload className="h-4 w-4 text-indigo-300" />
          <h2 className="text-sm font-semibold text-slate-100">
            New Recording / Upload
          </h2>
        </div>
        {onClose ? (
          <button
            type="button"
            onClick={onClose}
            className="text-[11px] text-slate-500 transition hover:text-slate-300"
          >
            Hide
          </button>
        ) : null}
      </div>

      <label className="mb-3 block">
        <span className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
          Meeting title
        </span>
        <input
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          disabled={busy}
          className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950/60 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-indigo-400 disabled:opacity-60"
          placeholder="e.g. Q3 pricing review"
        />
      </label>

      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragActive(true);
        }}
        onDragLeave={() => setDragActive(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragActive(false);
          handleFile(event.dataTransfer.files?.[0]);
        }}
        onClick={() => {
          if (!busy && !recording) fileInputRef.current?.click();
        }}
        role="button"
        tabIndex={0}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") {
            if (!busy && !recording) fileInputRef.current?.click();
          }
        }}
        className={cn(
          "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border border-dashed px-4 py-6 text-center transition",
          dragActive
            ? "border-indigo-400 bg-indigo-500/10"
            : "border-slate-700 bg-slate-950/30 hover:border-slate-500",
          (busy || recording) && "pointer-events-none opacity-60",
        )}
      >
        <UploadCloud className="h-7 w-7 text-slate-400" />
        <p className="text-sm text-slate-300">
          Drop audio here or <span className="text-indigo-300">browse</span>
        </p>
        <p className="text-[11px] text-slate-500">
          Uploads directly to Cloudinary with a signed token, then queues Deepgram
          processing.
        </p>
        <input
          ref={fileInputRef}
          type="file"
          accept="audio/*,.wav,.mp3,.m4a,.webm,.ogg"
          className="hidden"
          onChange={(event) => {
            handleFile(event.target.files?.[0]);
            event.target.value = "";
          }}
        />
      </div>

      <div className="mt-3 flex items-center gap-2">
        {!recording ? (
          <button
            type="button"
            onClick={() => void startRecording()}
            disabled={busy}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-200 transition hover:border-rose-400/60 hover:text-rose-300 disabled:opacity-40"
          >
            <Mic className="h-4 w-4" />
            Record with mic
          </button>
        ) : (
          <button
            type="button"
            onClick={stopRecording}
            className="inline-flex items-center gap-2 rounded-lg border border-rose-500/50 bg-rose-500/10 px-3 py-2 text-xs font-medium text-rose-300 transition hover:bg-rose-500/20"
          >
            <Square className="h-3.5 w-3.5 fill-current" />
            Stop &amp; upload · {formatClock(recordSeconds)}
            <span className="vocalis-recording-dot h-2 w-2 rounded-full bg-rose-400" />
          </button>
        )}
        <span className="ml-auto inline-flex items-center gap-1 text-[11px] text-slate-500">
          <FileAudio className="h-3.5 w-3.5" />
          Cloudinary signed upload
        </span>
      </div>

      {busy || stage === "done" ? (
        <div className="mt-3">
          <div className="flex items-center justify-between text-[11px] text-slate-400">
            <span className="inline-flex items-center gap-1.5">
              {stage === "done" ? (
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
              ) : (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              )}
              {stage === "uploading"
                ? `Uploading to Cloudinary… ${progress}%`
                : stage === "processing"
                  ? "Queued — transcribing & analyzing…"
                  : "Recording queued for processing"}
            </span>
          </div>
          <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-slate-800">
            <div
              className={cn(
                "h-full rounded-full transition-all",
                stage === "done" ? "bg-emerald-400" : "bg-indigo-500",
              )}
              style={{
                width:
                  stage === "processing"
                    ? "100%"
                    : stage === "done"
                      ? "100%"
                      : `${progress}%`,
              }}
            />
          </div>
        </div>
      ) : null}

      {stage === "error" && error ? (
        <p className="mt-3 flex items-start gap-2 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-[11px] text-rose-300">
          <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          {error}
        </p>
      ) : null}
    </section>
  );
}
