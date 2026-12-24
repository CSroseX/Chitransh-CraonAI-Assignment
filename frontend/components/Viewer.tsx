// Chitransh -CraonAI- Assignment
"use client";

import { useEffect, useRef, useState } from "react";
import { Close } from "@/components/Close";
import { clock, contentUrl, type Citation, type MediaFile } from "@/lib/api";
export type View = { file: MediaFile; start: number | null; end: number | null; note?: string; at: number };

type Props = {
  view: View | null;
  moments: Citation[];
  onCite: (citation: Citation) => void;
  onClose: () => void;
};

export function Viewer({ view, moments, onCite, onClose }: Props) {
  const player = useRef<HTMLMediaElement>(null);
  const [broken, setBroken] = useState(false);

  useEffect(() => {
    setBroken(false);
    const media = player.current;
    if (!media || view?.start == null) return;
    const jump = () => {
      media.currentTime = view.start!;
      media.play().catch(() => {});
    };
    if (media.readyState >= 1) {
      jump();
      return;
    }
    media.addEventListener("loadedmetadata", jump, { once: true });
    return () => media.removeEventListener("loadedmetadata", jump);
  }, [view]);

  if (!view) {
    return (
      <aside className="viewer empty" aria-label="Source viewer">
        <p>Click a source in an answer to see or hear it here.</p>
      </aside>
    );
  }

  const { file } = view;
  const media = { src: contentUrl(file.id), onError: () => setBroken(true) };
  return (
    <aside className="viewer" aria-label="Source viewer">
      <header>
        <h2 title={file.name}>{file.name}</h2>
        <button className="icon" aria-label="Close viewer" onClick={onClose}>
          <Close />
        </button>
      </header>
      {broken ? (
        <p className="notice">Your browser can&apos;t show this format. You can still ask questions about it.</p>
      ) : (
        <>
          {file.kind === "image" && <img key={file.id} {...media} alt={file.summary ?? file.name} />}
          {file.kind === "video" && (
            <video key={file.id} {...media} ref={player as React.RefObject<HTMLVideoElement>} controls playsInline />
          )}
          {file.kind === "audio" && (
            <audio key={file.id} {...media} ref={player as React.RefObject<HTMLAudioElement>} controls />
          )}
        </>
      )}
      {!!file.duration && moments.length > 0 && (
        <div className="strip">
          <div className="track">
            {moments.map((moment) => (
              <button
                key={`${moment.start}-${moment.end}`}
                className={moment.start === view.start && moment.end === view.end ? "current" : ""}
                style={{
                  left: `${(moment.start! / file.duration!) * 100}%`,
                  width: `${((moment.end! - moment.start!) / file.duration!) * 100}%`,
                }}
                aria-label={`Play from ${clock(moment.start!)} to ${clock(moment.end!)}`}
                title={`${clock(moment.start!)} to ${clock(moment.end!)}`}
                onClick={() => onCite(moment)}
              />
            ))}
          </div>
          <time>0:00</time>
          <time>{clock(file.duration)}</time>
        </div>
      )}
      {view.start != null && view.end != null && (
        <p className="range">
          {clock(view.start)} <span>to</span> {clock(view.end)}
        </p>
      )}
      <p className="note">{view.note ?? file.summary}</p>
      {file.warnings?.map((warning) => (
        <p key={warning} className="muted">
          {warning}
        </p>
      ))}
    </aside>
  );
}
