// DESIGN §17.1 — runtime override of the backend URL (chrome.storage.sync "apiBase"),
// with a /health probe so the user can confirm the server is reachable.
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { API_BASE, API_BASE_STORAGE_KEY, normalizeApiBase } from "../config";

type Status = { tone: "ok" | "error" | "info"; text: string } | null;

export function OptionsPage() {
  const [value, setValue] = useState("");
  const [status, setStatus] = useState<Status>(null);

  useEffect(() => {
    chrome.storage.sync
      .get(API_BASE_STORAGE_KEY)
      .then((stored) => {
        const v = stored[API_BASE_STORAGE_KEY];
        setValue(typeof v === "string" ? v : "");
      })
      .catch(() => undefined);
  }, []);

  const save = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    if (value.trim() === "") {
      await chrome.storage.sync.remove(API_BASE_STORAGE_KEY);
      setStatus({ tone: "ok", text: `Cleared. Using the default ${API_BASE}.` });
      return;
    }
    const normalized = normalizeApiBase(value);
    if (!normalized) {
      setStatus({ tone: "error", text: "Enter an absolute http:// or https:// URL, e.g. http://localhost:8000" });
      return;
    }
    await chrome.storage.sync.set({ [API_BASE_STORAGE_KEY]: normalized });
    setValue(normalized);
    setStatus({ tone: "ok", text: `Saved. Requests now go to ${normalized}.` });
  };

  const test = async (): Promise<void> => {
    const base = normalizeApiBase(value) ?? API_BASE;
    setStatus({ tone: "info", text: `Checking ${base}/health…` });
    try {
      const res = await fetch(`${base}/health`, { credentials: "omit", cache: "no-store" });
      const body = (await res.json()) as { status?: string; version?: string; schema_version?: string };
      if (res.ok && body.status === "ok") {
        setStatus({
          tone: body.schema_version === "agentic-1" ? "ok" : "error",
          text:
            body.schema_version === "agentic-1"
              ? `Connected: ClaimTrace ${body.version ?? ""} (schema agentic-1).`
              : `Reachable, but schema "${body.schema_version ?? "unknown"}" is not agentic-1.`,
        });
      } else {
        setStatus({ tone: "error", text: `Server answered HTTP ${res.status}.` });
      }
    } catch {
      setStatus({
        tone: "error",
        text: "Could not reach the server. Check the URL, that it is running, and its ALLOWED_EXTENSION_ORIGIN.",
      });
    }
  };

  return (
    <main className="opt">
      <h1>ClaimTrace settings</h1>
      <form onSubmit={(e) => void save(e)}>
        <label htmlFor="apiBase">Backend URL</label>
        <input
          id="apiBase"
          type="url"
          inputMode="url"
          placeholder={API_BASE}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          aria-describedby="apiBase-help"
        />
        <p id="apiBase-help" className="opt-help">
          Leave empty to use the build default ({API_BASE}). The server must list this extension's origin (
          <code>{typeof chrome !== "undefined" && chrome.runtime?.id ? `chrome-extension://${chrome.runtime.id}` : "chrome-extension://…"}</code>
          ) in <code>ALLOWED_EXTENSION_ORIGIN</code>.
        </p>
        <div className="opt-actions">
          <button type="submit">Save</button>
          <button type="button" onClick={() => void test()}>
            Test connection
          </button>
        </div>
      </form>
      <p className="opt-status" role="status" data-tone={status?.tone ?? "info"}>
        {status?.text ?? ""}
      </p>
    </main>
  );
}
