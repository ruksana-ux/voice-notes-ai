"use client";

import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
} from "react";
import type WaveSurfer from "wavesurfer.js";
import { Pause, Play, RotateCcw, Volume2, VolumeX } from "lucide-react";
import { cn, formatClock } from "@/lib/utils";

export interface WaveformMarker {
  id: string;
  label: string;
  time: number;
  verified?: boolean;
}

export interface WaveformHandle {
  seek: (seconds: number) => void;
  playFrom: (seconds: number) => void;
}

interface WaveformPlayerProps {
  audioUrl: string;
  markers?: WaveformMarker[];
  className?: string;
  onTimeUpdate?: (seconds: number) => void;
  onReady?: (duration: number) => void;
}

/**
 * WaveSurfer.js player with decision markers overlay. The instance is created
 * lazily in an effect so the module never touches `window` during SSR/build.
 */
export const WaveformPlayer = forwardRef<WaveformHandle, WaveformPlayerProps>(
  function WaveformPlayer(
    { audioUrl, markers = [], className, onTimeUpdate, onReady },
    ref,
  ) {
    const containerRef = useRef<HTMLDivElement | null>(null);
    const waveRef = useRef<WaveSurfer | null>(null);
    const timeCallback = useRef(onTimeUpdate);
    const readyCallback = useRef(onReady);

    timeCallback.current = onTimeUpdate;
    readyCallback.current = onReady;

    const [duration, setDuration] = useState(0);
    const [currentTime, setCurrentTime] = useState(0);
    const [isPlaying, setIsPlaying] = useState(false);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    useImperativeHandle(
      ref,
      () => ({
        seek: (seconds: number) => {
          waveRef.current?.setTime(seconds);
          setCurrentTime(seconds);
        },
        playFrom: (seconds: number) => {
          const wave = waveRef.current;
          if (!wave) return;
          wave.setTime(seconds);
          setCurrentTime(seconds);
          void wave.play();
        },
      }),
      [],
    );

    useEffect(() => {
      let disposed = false;
      let instance: WaveSurfer | null = null;

      async function initialise() {
        if (!containerRef.current || !audioUrl) return;
        setLoading(true);
        setError(null);
        try {
          const { default: WaveSurferCtor } = await import("wavesurfer.js");
          if (disposed || !containerRef.current) return;

          instance = WaveSurferCtor.create({
            container: containerRef.current,
            height: 88,
            waveColor: "#334155",
            progressColor: "#6366f1",
            cursorColor: "#a5b4fc",
            cursorWidth: 2,
            barWidth: 2,
            barGap: 1,
            barRadius: 2,
            normalize: true,
            dragToSeek: true,
          });
          waveRef.current = instance;

          instance.on("ready", (readyDuration) => {
            if (disposed) return;
            setDuration(readyDuration);
            setLoading(false);
            readyCallback.current?.(readyDuration);
          });
          instance.on("timeupdate", (time) => {
            if (disposed) return;
            setCurrentTime(time);
            timeCallback.current?.(time);
          });
          instance.on("play", () => setIsPlaying(true));
          instance.on("pause", () => setIsPlaying(false));
          instance.on("finish", () => setIsPlaying(false));
          instance.on("error", (waveError: Error) => {
            if (disposed) return;
            setError(waveError.message || "Unable to load audio");
            setLoading(false);
          });

          await instance.load(audioUrl);
        } catch (loadError) {
          if (!disposed) {
            // Older test notes can point at a missing Cloudinary asset. Keep
            // the raw URL/error out of the UI and show a calm empty state.
            setError("No audio file attached to this note");
            setLoading(false);
          }
        }
      }

      void initialise();

      return () => {
        disposed = true;
        try {
          instance?.destroy();
        } catch {
          // ignore teardown races
        }
        waveRef.current = null;
      };
    }, [audioUrl]);

    const toggle = () => {
      const wave = waveRef.current;
      if (!wave) return;
      void wave.playPause();
    };

    const restart = () => {
      const wave = waveRef.current;
      if (!wave) return;
      wave.setTime(0);
      setCurrentTime(0);
    };

    return (
      <div
        className={cn(
          "rounded-2xl border border-slate-800/80 bg-slate-900/50 p-4",
          className,
        )}
      >
        <div className="mb-3 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={toggle}
              disabled={loading || Boolean(error)}
              className="inline-flex h-9 w-9 items-center justify-center rounded-full bg-indigo-500 text-white transition hover:bg-indigo-400 disabled:opacity-40"
              aria-label={isPlaying ? "Pause" : "Play"}
            >
              {isPlaying ? (
                <Pause className="h-4 w-4 fill-current" />
              ) : (
                <Play className="h-4 w-4 fill-current" />
              )}
            </button>
            <button
              type="button"
              onClick={restart}
              disabled={loading || Boolean(error)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-slate-700 text-slate-300 transition hover:border-slate-500 hover:text-white disabled:opacity-40"
              aria-label="Restart"
            >
              <RotateCcw className="h-3.5 w-3.5" />
            </button>
            <span className="font-mono text-xs text-slate-400">
              {formatClock(currentTime)} / {formatClock(duration)}
            </span>
          </div>
          <div className="flex items-center gap-1.5 text-[11px] text-slate-500">
            <Volume2 className="h-3.5 w-3.5" />
            {markers.length} decision marker{markers.length === 1 ? "" : "s"}
          </div>
        </div>

        <div className="relative">
          <div
            ref={containerRef}
            className={cn(
              "relative min-h-[88px] w-full overflow-hidden rounded-lg",
              (loading || error) && "opacity-40",
            )}
          />

          {/* Decision markers are positioned as a percentage of the audio duration. */}
          <div className="pointer-events-none absolute inset-0 flex items-start">
            {duration > 0
              ? markers.map((marker) => {
                  const left = Math.min(
                    100,
                    Math.max(0, (marker.time / duration) * 100),
                  );
                  return (
                    <button
                      key={marker.id}
                      type="button"
                      title={`${marker.label} · ${formatClock(marker.time)}`}
                      onClick={() => {
                        const wave = waveRef.current;
                        if (!wave) return;
                        wave.setTime(marker.time);
                        setCurrentTime(marker.time);
                        void wave.play();
                      }}
                      className="pointer-events-auto absolute top-0 -translate-x-1/2"
                      style={{ left: `${left}%` }}
                    >
                      <span
                        className={cn(
                          "block h-3 w-3 rotate-45 rounded-[2px] border shadow",
                          marker.verified
                            ? "border-emerald-300/80 bg-emerald-400"
                            : "border-indigo-300/80 bg-indigo-400",
                        )}
                      />
                    </button>
                  );
                })
              : null}
          </div>

          {loading ? (
            <div className="pointer-events-none absolute inset-0 flex items-center justify-center text-xs text-slate-400">
              Loading waveform…
            </div>
          ) : null}
          {error ? (
            <div className="pointer-events-none absolute inset-0 flex items-center justify-center px-4">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-[11px] text-slate-400">
                <VolumeX className="h-3 w-3" />
                No audio file attached to this note
              </span>
            </div>
          ) : null}
        </div>
      </div>
    );
  },
);
