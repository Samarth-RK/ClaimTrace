// DESIGN §17.1 — background routing logic, kept free of chrome globals so it is unit-testable.
// Context menu "Verify with ClaimTrace" (or the toolbar action) → inject the content script
// into the active tab (activeTab + scripting; no host_permissions) → send it the selection.
import type { BackgroundToContentMessage, RuntimeRequest } from "./messages";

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

// DESIGN §17.1 — runtime.onMessage from extension pages. Only messages from our own
// extension are honoured; returns true when handled.
export function handleRuntimeMessage(
  deps: BackgroundDeps,
  message: unknown,
  sender: { id?: string },
  extensionId: string,
): boolean {
  if (sender.id !== extensionId) return false;
  const msg = message as RuntimeRequest | null;
  if (msg && typeof msg === "object" && msg.type === "CT_OPEN_OPTIONS") {
    void deps.openOptionsPage();
    return true;
  }
  return false;
}
