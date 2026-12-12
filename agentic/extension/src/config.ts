// DESIGN §17.1 — backend base URL.
// Resolution order: Options-page override (chrome.storage.sync "apiBase") →
// build-time VITE_API_BASE → http://localhost:8000.

export const FALLBACK_API_BASE = "http://localhost:8000";

export const API_BASE_STORAGE_KEY = "apiBase";

const LOOPBACK_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

// DESIGN §17.1 — build-time default (VITE_API_BASE), validated.
export const API_BASE: string =
  normalizeApiBase((import.meta.env.VITE_API_BASE as string | undefined) ?? "") ??
  FALLBACK_API_BASE;

// DESIGN §17.1 — accept only absolute http(s) URLs; strip trailing slashes, path kept.
export function normalizeApiBase(raw: string): string | null {
  const value = raw.trim();
  if (!value) return null;
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") return null;
  if (url.username || url.password || url.search || url.hash) return null;
  // AUDIT-SEC-L-4 — cleartext http only for a local backend
  if (url.protocol === "http:" && !LOOPBACK_HOSTS.has(url.hostname)) return null;
  return `${url.origin}${url.pathname}`.replace(/\/+$/, "");
}

interface StorageArea {
  get(key: string): Promise<Record<string, unknown>>;
}

// DESIGN §17.1 — resolve the effective base URL at request time.
export async function getApiBase(storage?: StorageArea | null): Promise<string> {
  const area = storage === undefined ? defaultStorage() : storage;
  if (area) {
    try {
      const stored = await area.get(API_BASE_STORAGE_KEY);
      const value = stored[API_BASE_STORAGE_KEY];
      if (typeof value === "string") {
        const normalized = normalizeApiBase(value);
        if (normalized) return normalized;
      }
    } catch {
      // storage unavailable (tests, non-extension context) → build-time default
    }
  }
  return API_BASE;
}

function defaultStorage(): StorageArea | null {
  if (typeof chrome === "undefined" || !chrome.storage?.sync) return null;
  return chrome.storage.sync as unknown as StorageArea;
}
