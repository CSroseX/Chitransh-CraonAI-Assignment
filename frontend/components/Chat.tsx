// Chitransh -CraonAI- Assignment
"use client";

import { Fragment, useEffect, useRef, useState } from "react";
import { clock, type Citation, type Message } from "@/lib/api";

const LABELS: Record<string, string> = {
  clarify: "Needs a detail",
  unknown: "Not found in your files",
  approval: "Needs your approval",
};
const DECIDED: Record<string, string> = {
  running: "Working on it…",
  approved: "You approved this",
  declined: "You declined this",
  cancelled: "No longer needed",
};
const EXAMPLES = ["What are these files about?", "What decisions were made, and when?", "Where is a price shown?"];

type Props = {
  messages: Message[];
  step: string | null;
  error: string | null;
  hasFiles: boolean;
  blocked: string | null;
  onAsk: (question: string) => void;
  onRetry: (() => void) | null;
  onDecide: (message: Message, approved: boolean) => void;
  onCite: (citation: Citation) => void;
};

export function Chat(props: Props) {
  const [draft, setDraft] = useState("");
  const bottom = useRef<HTMLDivElement>(null);
  const busy = props.step !== null;

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [props.messages, props.step, props.error]);

  const send = (question: string) => {
    if (!question.trim() || busy || props.blocked) return;
    props.onAsk(question.trim());
    setDraft("");
  };

  return (
    <main className="chat">
      <div className="messages" aria-live="polite">
        {props.messages.length === 0 && !busy && (
          <div className="welcome">
            <h1>Ask your media anything</h1>
            <p>
              {props.hasFiles
                ? "Every answer links to the picture or the moment it came from."
                : "Add images, videos or audio on the left to begin. Files stay on this computer. Only small pieces are sent to the AI model."}
            </p>
            {props.hasFiles && (
              <div className="examples">
                {EXAMPLES.map((example) => (
                  <button key={example} onClick={() => send(example)} disabled={!!props.blocked}>
                    {example}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
        {props.messages.map((message) => (
          <article key={message.id} className={`message ${message.role} ${message.outcome ?? ""}`}>
            {message.outcome && LABELS[message.outcome] && <p className="label">{LABELS[message.outcome]}</p>}
            <p className="text-body">
              <Text message={message} onCite={props.onCite} />
            </p>
            {!!message.citations?.length && (
              <ul className="sources" aria-label="Sources">
                {message.citations.map((citation) => (
                  <li key={citation.number}>
                    <button
                      onClick={() => props.onCite(citation)}
                      disabled={citation.available === false}
                      title={citation.available === false ? "This file was deleted" : citation.text}
                    >
                      <b>{citation.number}</b> {citation.file_name}
                      {citation.start != null && <time>{clock(citation.start)}</time>}
                      {citation.available === false && " (deleted)"}
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {message.approval?.status === "pending" && (
              <div className="decision">
                <button className="primary" disabled={busy} onClick={() => props.onDecide(message, true)}>
                  Approve
                </button>
                <button disabled={busy} onClick={() => props.onDecide(message, false)}>
                  Decline
                </button>
              </div>
            )}
            {message.approval && message.approval.status !== "pending" && (
              <p className="muted">{DECIDED[message.approval.status]}</p>
            )}
            {message.role === "assistant" && message.seconds != null && !message.approval && (
              <details>
                <summary>{message.seconds.toFixed(1)}s</summary>
                <ul>
                  <li>Collected evidence from your files</li>
                  {message.steps?.map((step, index) => <li key={index}>{step}</li>)}
                </ul>
              </details>
            )}
          </article>
        ))}
        {busy && <p className="working">{props.step}</p>}
        {props.error && (
          <div className="notice" role="alert">
            <p>{props.error}</p>
            {props.onRetry && (
              <button className="text" onClick={props.onRetry}>
                Try again
              </button>
            )}
          </div>
        )}
        <div ref={bottom} />
      </div>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          send(draft);
        }}
      >
        <textarea
          value={draft}
          rows={2}
          maxLength={4000}
          aria-label="Your question"
          placeholder={props.blocked ?? "Ask about your files"}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              send(draft);
            }
          }}
        />
        <button className="primary" disabled={busy || !draft.trim() || !!props.blocked}>
          Ask
        </button>
      </form>
    </main>
  );
}

function Text({ message, onCite }: { message: Message; onCite: (citation: Citation) => void }) {
  if (message.role === "user") return message.text;
  return message.text.split(/(\[\d+\]|\*\*[^*]+\*\*)/).map((part, index) => {
    if (part.startsWith("**") && part.length > 4) return <strong key={index}>{part.slice(2, -2)}</strong>;
    const number = part.match(/^\[(\d+)\]$/)?.[1];
    const citation = message.citations?.find((c) => c.number === Number(number));
    if (!citation) return <Fragment key={index}>{part}</Fragment>;
    return (
      <button
        key={index}
        className="cite"
        aria-label={`Open source ${number}: ${citation.file_name}`}
        disabled={citation.available === false}
        onClick={() => onCite(citation)}
      >
        {number}
      </button>
    );
  });
}
