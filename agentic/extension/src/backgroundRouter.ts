// DESIGN §17.1 — background routing logic, kept free of chrome globals so it is unit-testable.
// Context menu "Verify with ClaimTrace" (or the toolbar action) → inject the content script
// into the active tab (activeTab + scripting; no host_permissions) → send it the selection.
import type { BackgroundToContentMessage, ClaimReply, RuntimeRequest, VerifyPayload } from "./messages";
import { MAX_SELECTION } from "./messages";

export const MENU_ID = "claimtrace-verify";
export const CONTENT_SCRIPT = "content.js";

export interface TabLike {
  id?: number;
  url?: string;
}

export interface BackgroundDeps {
  executeScript(tabId: number, files: string[]): Promise<unknown>;
  /** Runs a function in the page and returns its result (used to read the selection on action click). */
  readSelection(tabId: number): Promise<string>;
  sendToTab(tabId: number, message: BackgroundToContentMessage): Promise<unknown>;
  openOptionsPage(): Promise<void> | void;
  log?(message: string): void;
  /** AUDIT-SEC-M-3 — pending verify requests keyed by nonce. */
  stash?: RequestStash;
}

export interface SenderLike {
  id?: string;
  url?: string;
  tab?: { id?: number };
  frameId?: number;
}

const NONCE_RE = /^[A-Za-z0-9_-]{8,64}$/;

// AUDIT-SEC-M-3 — the sidebar's nonce comes from its URL fragment (#req=<nonce>).
export function readNonce(hash: string): string | null {
  const m = /^#req=([^&]*)$/.exec(hash);
  return m && NONCE_RE.test(m[1]!) ? m[1]! : null;
}

interface StashEntry {
  tabId: number;
  request: VerifyPayload;
  parentOrigin: string;
  createdAt: number;
}

// AUDIT-SEC-M-3 — one-shot, tab-bound, short-lived store of pending verify requests.
export class RequestStash {
  private readonly entries = new Map<string, StashEntry>();

  constructor(
    private readonly now: () => number = Date.now,
    private readonly ttlMs = 60_000,
    private readonly maxEntries = 32,
  ) {}

  get size(): number {
    return this.entries.size;
  }

  put(nonce: string, entry: Omit<StashEntry, "createdAt">): void {
    this.prune();
    while (this.entries.size >= this.maxEntries) {
      const oldest = this.entries.keys().next().value as string;
      this.entries.delete(oldest);
    }
    this.entries.set(nonce, { ...entry, createdAt: this.now() });
  }

  take(nonce: string, tabId: number | undefined): ClaimReply {
    const entry = this.entries.get(nonce);
    if (!entry) return null;
    if (this.now() - entry.createdAt > this.ttlMs) {
      this.entries.delete(nonce);
      return null;
    }
    if (tabId === undefined || tabId !== entry.tabId) return null;
    this.entries.delete(nonce);
    return { request: entry.request, parentOrigin: entry.parentOrigin };
  }

  private prune(): void {
    const t = this.now();
    for (const [k, v] of this.entries) if (t - v.createdAt > this.ttlMs) this.entries.delete(k);
  }
}

function isPayload(p: unknown): p is VerifyPayload {
  if (!p || typeof p !== "object") return false;
  const o = p as Record<string, unknown>;
  return (
    typeof o.highlighted_text === "string" &&
    o.highlighted_text.length <= MAX_SELECTION &&
    typeof o.source_url === "string" &&
    /^https?:\/\//i.test(o.source_url)
  );
}

function originOf(url: string): string | null {
  try {
    const o = new URL(url).origin;
    return o === "null" ? null : o;
  } catch {
    return null;
  }
}

export type RouteOutcome =
  | "sent"
  | "ignored"
  | "no_tab"
  | "restricted_page"
  | "empty_selection"
  | "inject_failed"
  | "send_failed";

// DESIGN §17.1 — Chrome refuses script injection on its own pages and the Web Store.
export function isInjectable(url: string | undefined): boolean {
  if (!url) return true; // activeTab grants access even when the URL is hidden from us
  if (/^(chrome|edge|about|devtools|chrome-extension|view-source):/i.test(url)) return false;
  if (/^https:\/\/chrome\.google\.com\/webstore/i.test(url)) return false;
  if (/^https:\/\/chromewebstore\.google\.com/i.test(url)) return false;
  return true;
}

// DESIGN §17.1 — inject (idempotent: content.ts guards double-loading) and deliver.
export async function deliverSelection(
  deps: BackgroundDeps,
  tab: TabLike | undefined,
  selectionText: string,
): Promise<RouteOutcome> {
  if (!tab || typeof tab.id !== "number" || tab.id < 0) return "no_tab";
  if (!isInjectable(tab.url)) return "restricted_page";
  const tabId = tab.id;
  try {
    await deps.executeScript(tabId, [CONTENT_SCRIPT]);
  } catch (err) {
    deps.log?.(`inject failed: ${(err as Error)?.name ?? "Error"}`);
    return "inject_failed";
  }
  try {
    await deps.sendToTab(tabId, { type: "CT_VERIFY_SELECTION", selectionText });
  } catch (err) {
    deps.log?.(`send failed: ${(err as Error)?.name ?? "Error"}`);
    return "send_failed";
  }
  return "sent";
}

// DESIGN §17.1 — contextMenus.onClicked handler.
export async function handleContextMenuClick(
  deps: BackgroundDeps,
  info: { menuItemId: string | number; selectionText?: string },
  tab: TabLike | undefined,
): Promise<RouteOutcome> {
  if (info.menuItemId !== MENU_ID) return "ignored";
  return deliverSelection(deps, tab, info.selectionText ?? "");
}

// DESIGN §17.1 — toolbar action click: read the page selection, then deliver it.
// An empty selection is still delivered so the content script can show its hint toast.
export async function handleActionClick(deps: BackgroundDeps, tab: TabLike | undefined): Promise<RouteOutcome> {
  if (!tab || typeof tab.id !== "number" || tab.id < 0) return "no_tab";
  if (!isInjectable(tab.url)) return "restricted_page";
  let text = "";
  try {
    text = await deps.readSelection(tab.id);
  } catch {
    text = "";
  }
  return deliverSelection(deps, tab, text);
}

// DESIGN §17.1 (+ AUDIT-SEC-M-3) — runtime.onMessage from our own extension contexts only.
// Returns true when handled. CT_CLAIM_REQUEST always answers through `reply` (null = refused).
export function handleRuntimeMessage(
  deps: BackgroundDeps,
  message: unknown,
  sender: SenderLike,
  extensionId: string,
  reply: (response: ClaimReply | { ok: boolean }) => void = () => undefined,
): boolean {
  if (sender.id !== extensionId) return false;
  const msg = message as RuntimeRequest | null;
  if (!msg || typeof msg !== "object") return false;
  if (msg.type === "CT_OPEN_OPTIONS") {
    void deps.openOptionsPage();
    return true;
  }
  const sidebarPrefix = `chrome-extension://${extensionId}/sidebar/`;
  if (msg.type === "CT_STASH_REQUEST") {
    // from the content script: a tab context whose URL is the page, not an extension page
    const tabId = sender.tab?.id;
    const parentOrigin = sender.url ? originOf(sender.url) : null;
    const valid =
      !!deps.stash &&
      typeof tabId === "number" &&
      !!parentOrigin &&
      !parentOrigin.startsWith("chrome-extension:") &&
      typeof msg.nonce === "string" &&
      NONCE_RE.test(msg.nonce) &&
      isPayload(msg.payload);
    if (!valid || !deps.stash || typeof tabId !== "number" || !parentOrigin) {
      reply({ ok: false });
      return false;
    }
    deps.stash.put(msg.nonce, {
      tabId,
      request: { highlighted_text: msg.payload.highlighted_text, source_url: msg.payload.source_url },
      parentOrigin,
    });
    reply({ ok: true });
    return true;
  }
  if (msg.type === "CT_CLAIM_REQUEST") {
    const fromSidebar = typeof sender.url === "string" && sender.url.startsWith(sidebarPrefix);
    const ok = fromSidebar && deps.stash && typeof msg.nonce === "string" && NONCE_RE.test(msg.nonce);
    reply(ok ? deps.stash!.take(msg.nonce, sender.tab?.id) : null);
    return true;
  }
  return false;
}
