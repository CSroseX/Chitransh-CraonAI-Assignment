// Chitransh -CraonAI- Assignment
"use client";

import { useState } from "react";
import { removeKey, saveKey, type KeySource } from "@/lib/api";

type Props = {
  source: KeySource;
  onChange: (source: KeySource) => void;
  onCancel: () => void;
};

export function KeyForm({ source, onChange, onCancel }: Props) {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (work: () => Promise<KeySource>) => {
    setBusy(true);
    setError(null);
    try {
      const next = await work();
      setKey("");
      onChange(next);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Something went wrong.");
    }
    setBusy(false);
  };

  return (
    <main className="key">
      <h1>{source ? "Change your Gemini key" : "Add your Gemini key to start"}</h1>
      <p>
        Paste your own key.{" "}
        <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer">
          Get one from Google AI Studio
        </a>
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          run(() => saveKey(key));
        }}
      >
        <input
          type="password"
          value={key}
          autoFocus
          autoComplete="off"
          spellCheck={false}
          aria-label="Gemini API key"
          aria-invalid={!!error}
          placeholder="Gemini API key"
          onChange={(event) => setKey(event.target.value)}
        />
        <button className="primary" disabled={busy || !key.trim()}>
          {busy ? "Checking" : "Use this key"}
        </button>
      </form>
      {error && (
        <p className="notice" role="alert">
          {error}
        </p>
      )}
      <p className="muted">
        The key stays in this computer&apos;s memory and is sent only to Google. It is never saved to disk or shown again,
        so you may need to paste it again after a restart.
      </p>
      {source && (
        <div className="decision">
          <button onClick={onCancel} disabled={busy}>
            Back to chat
          </button>
          {source === "app" && (
            <button className="danger" onClick={() => run(removeKey)} disabled={busy}>
              Remove key
            </button>
          )}
        </div>
      )}
    </main>
  );
}
