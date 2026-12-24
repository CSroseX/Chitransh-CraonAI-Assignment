// Chitransh -CraonAI- Assignment
"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Chat } from "@/components/Chat";
import { Close } from "@/components/Close";
import { KeyForm } from "@/components/KeyForm";
import { Library } from "@/components/Library";
import { Viewer, type View } from "@/components/Viewer";
import * as api from "@/lib/api";
import type { Citation, Conversation, MediaFile, Message } from "@/lib/api";

const LAST_CONVERSATION = "last-conversation";
const explain = (error: unknown) => (error instanceof Error ? error.message : "Something went wrong.");

export default function Page() {
  const [files, setFiles] = useState<MediaFile[]>([]);
  const [excluded, setExcluded] = useState<Set<string>>(new Set());
  const [notices, setNotices] = useState<string[]>([]);
  const [uploading, setUploading] = useState(false);
  const [offline, setOffline] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [key, setKey] = useState<api.KeySource | undefined>(undefined);
  const [editingKey, setEditingKey] = useState(false);

  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [current, setCurrent] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [step, setStep] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState<(() => void) | null>(null);
  const [view, setView] = useState<View | null>(null);
  const shown = useRef<string | null>(null);

  const refreshFiles = useCallback(async () => {
    try {
      const [list, source] = await Promise.all([api.listFiles(), api.keySource()]);
      setFiles(list);
      setKey(source);
      setLoaded(true);
      setOffline(false);
    } catch {
      setOffline(true);
    }
  }, []);

  const open = useCallback(async (id: string | null) => {
    shown.current = id;
    setCurrent(id);
    setMessages([]);
    setError(null);
    setRetry(null);
    setStep(null);
    if (!id) {
      localStorage.removeItem(LAST_CONVERSATION);
      return;
    }
    localStorage.setItem(LAST_CONVERSATION, id);
    try {
      const loaded = await api.listMessages(id);
      if (shown.current === id) setMessages(loaded);
    } catch (problem) {
      if (shown.current === id) setError(explain(problem));
    }
  }, []);

  useEffect(() => {
    refreshFiles();
    api
      .listConversations()
      .then((list) => {
        setConversations(list);
        const last = localStorage.getItem(LAST_CONVERSATION);
        if (last && list.some((c) => c.id === last)) open(last);
      })
      .catch(() => setOffline(true));
  }, [open, refreshFiles]);

  const working = files.some((file) => file.status === "queued" || file.status === "processing");
  useEffect(() => {
    const timer = setInterval(refreshFiles, working || offline ? 1500 : 10000);
    return () => clearInterval(timer);
  }, [working, offline, refreshFiles]);

  const upload = async (chosen: File[]) => {
    if (!chosen.length) return;
    setUploading(true);
    setNotices([]);
    try {
      const results = await api.uploadFiles(chosen);
      setNotices(
        results.flatMap((result) => {
          if (result.status === "rejected") return [`${result.name}: ${result.error}`];
          return result.duplicate ? [`${result.name} was already added.`] : [];
        }),
      );
    } catch (problem) {
      setNotices([explain(problem)]);
    }
    setUploading(false);
    refreshFiles();
  };

  const removeFile = async (id: string) => {
    try {
      await api.deleteFile(id);
      if (view?.file.id === id) setView(null);
      if (shown.current) setMessages(await api.listMessages(shown.current));
    } catch (problem) {
      setNotices([explain(problem)]);
    }
    refreshFiles();
  };
  const run = async (id: string, work: (onStep: (text: string) => void) => Promise<Message>, again?: () => void) => {
    const visible = () => shown.current === id;
    setError(null);
    setRetry(null);
    setStep("Looking through your files");
    try {
      await work((text) => visible() && setStep(text));
      const saved = await api.listMessages(id);
      if (visible()) setMessages(saved);
    } catch (problem) {
      if (visible()) {
        setError(explain(problem));
        setRetry(() => again ?? null);
      }
    }
    if (visible()) setStep(null);
    refreshFiles();
    api.listConversations().then(setConversations).catch(() => {});
  };

  const usable = files.filter((file) => file.status !== "failed");
  const selected = usable.filter((file) => !excluded.has(file.id));

  const ask = async (question: string) => {
    let id = shown.current;
    try {
      if (!id) {
        id = (await api.createConversation()).id;
        shown.current = id;
        setCurrent(id);
        localStorage.setItem(LAST_CONVERSATION, id);
      }
    } catch (problem) {
      setError(explain(problem));
      setRetry(() => () => ask(question));
      return;
    }
    const conversation = id;
    const body = {
      question,
      file_ids: selected.length === usable.length ? null : selected.map((file) => file.id),
      request_id: crypto.randomUUID(),
    };
    setMessages((before) => [...before, { id: body.request_id, role: "user", text: question }]);
    const attempt = () => run(conversation, (onStep) => api.ask(conversation, body, onStep), attempt);
    attempt();
  };

  const decide = (message: Message, approved: boolean) => {
    const conversation = shown.current!;
    run(conversation, (onStep) => api.decide(conversation, message.id, approved, onStep));
  };

  const cite = (citation: Citation) => {
    const file = files.find((f) => f.id === citation.file_id);
    if (!file) return;
    setView({ file, start: citation.start, end: citation.end, note: citation.text, at: Date.now() });
  };

  const removeConversation = async (id: string) => {
    try {
      await api.deleteConversation(id);
      setConversations((before) => before.filter((c) => c.id !== id));
      if (shown.current === id) open(null);
    } catch (problem) {
      setError(explain(problem));
    }
  };

  const cited = messages
    .flatMap((message) => message.citations ?? [])
    .filter((citation) => citation.file_id === view?.file.id && citation.start != null && citation.end != null);
  const moments = [...new Map(cited.map((citation) => [`${citation.start}-${citation.end}`, citation])).values()];

  const blocked = offline
    ? "Can't reach the assistant"
    : !usable.length
      ? "Add a file first"
      : !selected.length
        ? "Tick at least one file"
        : null;

  return (
    <div className={`app ${view ? "viewing" : ""}`}>
      <nav className="side">
        <div className="brand">
          <span>Media assistant</span>
          <button onClick={() => open(null)}>New chat</button>
        </div>
        {offline && (
          <p className="notice" role="alert">
            Can&apos;t reach the assistant. Trying again…
          </p>
        )}
        <Library
          files={files}
          loading={!loaded && !offline}
          excluded={excluded}
          notices={notices}
          uploading={uploading}
          locked={key === null}
          openId={view?.file.id}
          onUpload={upload}
          onToggle={(id) =>
            setExcluded((before) => {
              const next = new Set(before);
              if (!next.delete(id)) next.add(id);
              return next;
            })
          }
          onOpen={(file) => setView({ file, start: null, end: null, at: Date.now() })}
          onDelete={removeFile}
          onClearNotices={() => setNotices([])}
        />
        {conversations.length > 0 && (
          <section className="history" aria-label="Past chats">
            <h2>Chats</h2>
            <ul>
              {conversations.map((conversation) => (
                <li key={conversation.id} className={conversation.id === current ? "open" : ""}>
                  <button className="file" onClick={() => open(conversation.id)}>
                    {conversation.title}
                  </button>
                  <button
                    className="icon"
                    aria-label={`Delete chat ${conversation.title}`}
                    title="Delete chat"
                    onClick={() => removeConversation(conversation.id)}
                  >
                    <Close />
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {key && (
          <p className="key-status">
            <span>{key === "app" ? "Using your Gemini key" : "Using the key from .env"}</span>
            <button className="text" onClick={() => setEditingKey(true)}>
              Change
            </button>
          </p>
        )}
        <p className="watermark">Chitransh -CraonAI- Assignment</p>
      </nav>
      {key === null || editingKey ? (
        <KeyForm
          source={key ?? null}
          onChange={(source) => {
            setKey(source);
            setEditingKey(false);
          }}
          onCancel={() => setEditingKey(false)}
        />
      ) : (
      <Chat
        messages={messages}
        step={step}
        error={error}
        hasFiles={usable.length > 0}
        blocked={blocked}
        onAsk={ask}
        onRetry={retry}
        onDecide={decide}
        onCite={cite}
      />
      )}
      <Viewer view={view} moments={moments} onCite={cite} onClose={() => setView(null)} />
    </div>
  );
}
