// Chitransh -CraonAI- Assignment
"use client";

import { useRef, useState } from "react";
import { Close } from "@/components/Close";
import { clock, type MediaFile } from "@/lib/api";

const KINDS = { image: "Image", video: "Video", audio: "Audio" };

type Props = {
  files: MediaFile[];
  loading: boolean;
  excluded: Set<string>;
  notices: string[];
  uploading: boolean;
  locked: boolean;
  openId?: string;
  onUpload: (files: File[]) => void;
  onToggle: (id: string) => void;
  onOpen: (file: MediaFile) => void;
  onDelete: (id: string) => void;
  onClearNotices: () => void;
};

export function Library(props: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [confirming, setConfirming] = useState<string | null>(null);

  return (
    <section className="library" aria-label="Your files">
      <h2>Your files</h2>
      <button
        className={`drop ${dragging ? "over" : ""}`}
        onClick={() => input.current?.click()}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          props.onUpload([...event.dataTransfer.files]);
        }}
        disabled={props.uploading || props.locked}
      >
        <strong>{props.uploading ? "Adding files…" : "Add files"}</strong>
        <span>{props.locked ? "Add your Gemini key first" : "Choose or drop images, videos and audio"}</span>
      </button>
      <input
        ref={input}
        type="file"
        multiple
        hidden
        accept="image/*,video/*,audio/*"
        onChange={(event) => {
          props.onUpload([...(event.target.files ?? [])]);
          event.target.value = "";
        }}
      />

      {props.notices.length > 0 && (
        <div className="notice" role="alert">
          {props.notices.map((notice) => (
            <p key={notice}>{notice}</p>
          ))}
          <button className="text" onClick={props.onClearNotices}>
            Dismiss
          </button>
        </div>
      )}

      {props.loading && <p className="muted">Loading your files</p>}
      <ul>
        {props.files.map((file) => (
          <li key={file.id} className={file.id === props.openId ? "open" : ""}>
            <input
              type="checkbox"
              aria-label={`Use ${file.name} for answers`}
              title="Use this file for answers"
              checked={file.status !== "failed" && !props.excluded.has(file.id)}
              disabled={file.status === "failed"}
              onChange={() => props.onToggle(file.id)}
            />
            <button className="file" onClick={() => props.onOpen(file)}>
              <span className="name" title={file.name}>
                {file.name}
              </span>
              <span className={`status ${file.status}`}>
                {file.status === "queued" && "Waiting"}
                {file.status === "processing" && `Reading ${Math.round((file.progress ?? 0) * 100)}%`}
                {file.status === "failed" && (file.error ?? "Failed")}
                {file.status === "ready" && KINDS[file.kind]}
                {file.status === "ready" && file.duration && <time>{clock(file.duration)}</time>}
              </span>
              {file.status === "processing" && (
                <progress value={file.progress ?? 0} aria-label={`Reading ${file.name}`} />
              )}
            </button>
            {confirming === file.id ? (
              <span className="confirm">
                <button
                  className="text danger"
                  onClick={() => {
                    setConfirming(null);
                    props.onDelete(file.id);
                  }}
                >
                  Delete
                </button>
                <button className="text" onClick={() => setConfirming(null)}>
                  Keep
                </button>
              </span>
            ) : (
              <button
                className="icon"
                aria-label={`Delete ${file.name}`}
                title="Delete"
                onClick={() => setConfirming(file.id)}
              >
                <Close />
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
