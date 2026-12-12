// DESIGN §17.1 — message contracts between background, content script and sidebar iframe.
// Types only (no runtime values) so the classic-script content bundle stays self-contained.

/** background → content (chrome.tabs.sendMessage). */
export type BackgroundToContentMessage =
  | { type: "CT_VERIFY_SELECTION"; selectionText: string }
  | { type: "CT_PING" };

/** content → background reply to CT_PING. */
export interface ContentPong {
  type: "CT_PONG";
}

/** sidebar/options → background (chrome.runtime.sendMessage). */
export type RuntimeRequest = { type: "CT_OPEN_OPTIONS" };

/** content → sidebar iframe (window.postMessage, targetOrigin = extension origin). */
export type ContentToSidebarMessage =
  | { type: "VERIFY_REQUEST"; payload: { highlighted_text: string; source_url: string } }
  | { type: "SCROLL_SIDEBAR"; deltaY: number };

/** sidebar iframe → content (window.parent.postMessage). */
export type SidebarToContentMessage = { type: "SIDEBAR_READY" } | { type: "CLOSE_SIDEBAR" };

export const MIN_SELECTION = 20;
export const MAX_SELECTION = 2000;
