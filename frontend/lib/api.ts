// Chitransh -CraonAI- Assignment
export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type MediaFile = {
  id: string;
  name: string;
  kind: "image" | "video" | "audio";
  duration: number | null;
  status: "queued" | "processing" | "ready" | "failed";
  progress?: number;
  error: string | null;
  summary?: string;
  warnings?: string[];
};

export type UploadResult = { name: string; status: string; error?: string | null; duplicate?: boolean };

export type Citation = {
  number: number;
  file_id: string;
  file_name: string;
  kind: string;
  start: number | null;
  end: number | null;
  text: string;
  available?: boolean;
};

export type Message = {
  id: string;
  role: "user" | "assistant";
  text: string;
  outcome?: "answer" | "clarify" | "unknown" | "approval" | "declined" | "done";
  citations?: Citation[];
  steps?: string[];
  seconds?: number;
  approval?: { status: "pending" | "running" | "approved" | "declined" | "cancelled" };
};

export type Conversation = { id: string; title: string };

export class ApiError extends Error {}

const OFFLINE = "Can't reach the assistant. Check that it is running, then try again.";

async function request(path: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(API + path, init);
  } catch {
    throw new ApiError(OFFLINE);
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = typeof body?.detail === "string" ? body.detail : "Something went wrong. Please try again.";
    throw new ApiError(detail);
  }
  return response;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export type KeySource = "app" | "env" | null;

export const keySource = async (): Promise<KeySource> => (await (await request("/key")).json()).source;
export const saveKey = async (key: string): Promise<KeySource> =>
  (await (await request("/key", { ...json({ key }), method: "PUT" })).json()).source;
export const removeKey = async (): Promise<KeySource> =>
  (await (await request("/key", { method: "DELETE" })).json()).source;

export const listFiles = async (): Promise<MediaFile[]> => (await request("/files")).json();
export const listConversations = async (): Promise<Conversation[]> => (await request("/conversations")).json();
export const listMessages = async (id: string): Promise<Message[]> => (await request(`/conversations/${id}`)).json();
export const createConversation = async (): Promise<Conversation> =>
  (await request("/conversations", { method: "POST" })).json();
export const deleteConversation = (id: string) => request(`/conversations/${id}`, { method: "DELETE" });
export const deleteFile = (id: string) => request(`/files/${id}`, { method: "DELETE" });
export const contentUrl = (id: string) => `${API}/files/${id}/content`;

export async function uploadFiles(files: File[]): Promise<UploadResult[]> {
  const form = new FormData();
  files.forEach((file) => form.append("files", file));
  return (await request("/files", { method: "POST", body: form })).json();
}

export const ask = (
  conversation: string,
  body: { question: string; file_ids: string[] | null; request_id: string },
  onStep: (text: string) => void,
) => stream(`/conversations/${conversation}/messages`, body, onStep);

export const decide = (
  conversation: string,
  message: string,
  approved: boolean,
  onStep: (text: string) => void,
) => stream(`/conversations/${conversation}/approvals/${message}`, { approved }, onStep);
async function stream(path: string, body: unknown, onStep: (text: string) => void): Promise<Message> {
  const response = await request(path, json(body));
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      const events = buffer.split("\n\n");
      buffer = events.pop()!;
      for (const event of events) {
        const [, name, data] = event.match(/^event: (\w+)\ndata: (.*)$/s) ?? [];
        if (name === "step") onStep(JSON.parse(data).text);
        if (name === "reply") return JSON.parse(data);
        if (name === "error") throw new ApiError(JSON.parse(data).detail);
      }
    }
  } catch (error) {
    if (error instanceof ApiError) throw error;
  }
  throw new ApiError("The connection was lost. Try again to pick up the answer.");
}

export function clock(seconds: number): string {
  const whole = Math.floor(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}
