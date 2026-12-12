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

export interface VerifyPayload {
  highlighted_text: string;
  source_url: string;
}

/**
 * sidebar/options/content → background (chrome.runtime.sendMessage).
 * AUDIT-SEC-M-3: the verify request never travels through the page's window. The content script
 * stashes it in the background under a random nonce (CT_STASH_REQUEST) and puts the nonce in the
 * sidebar URL fragment; the sidebar claims it once (CT_CLAIM_REQUEST). Web pages cannot send
 * runtime messages, so a page that frames sidebar/index.html cannot inject a request.
 */
export type RuntimeRequest =
  | { type: "CT_OPEN_OPTIONS" }
  | { type: "CT_STASH_REQUEST"; nonce: string; payload: VerifyPayload }
  | { type: "CT_CLAIM_REQUEST"; nonce: string };

/** background reply to CT_CLAIM_REQUEST (null when unknown, expired, already claimed or refused). */
export type ClaimReply = { request: VerifyPayload; parentOrigin: string } | null;

/** content → sidebar iframe (window.postMessage, targetOrigin = extension origin). Carries no request. */
export type ContentToSidebarMessage = { type: "SCROLL_SIDEBAR"; deltaY: number };

/** sidebar iframe → content (window.parent.postMessage, targetOrigin = the page origin). */
export type SidebarToContentMessage = { type: "CLOSE_SIDEBAR" };

export const MIN_SELECTION = 20;
export const MAX_SELECTION = 2000;
