// DESIGN §17.1 — content script (injected on demand by background.ts via chrome.scripting):
// selection capture (20..2000 chars), sidebar iframe mount/unmount, Esc closes.
// Built as a classic IIFE; all styles inline so the host page cannot restyle us and we
// cannot restyle it (the sidebar itself is an isolated chrome-extension:// iframe).
import { checkSelection, pageUrl } from "./selection";
import type {
  BackgroundToContentMessage,
  ContentToSidebarMessage,
  SidebarToContentMessage,
} from "./messages";

declare global {
  interface Window {
    __claimtraceContentLoaded?: boolean;
  }
}

(() => {
  if (window.__claimtraceContentLoaded) return; // re-injection on every click is idempotent
  window.__claimtraceContentLoaded = true;

  const EXTENSION_ORIGIN = chrome.runtime.getURL("").replace(/\/$/, "");
  const HOST_ID = "claimtrace-sidebar-host";
  const TOAST_ID = "claimtrace-toast";

  let host: HTMLDivElement | null = null;
  let iframe: HTMLIFrameElement | null = null;
  let previousFocus: Element | null = null;

  function toast(text: string): void {
    document.getElementById(TOAST_ID)?.remove();
    const el = document.createElement("div");
    el.id = TOAST_ID;
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");
    Object.assign(el.style, {
      position: "fixed",
      bottom: "20px",
      right: "20px",
      zIndex: "2147483646",
      background: "#111827",
      color: "#e5e7eb",
      padding: "10px 16px",
      borderRadius: "8px",
      font: "13px/1.4 system-ui, -apple-system, 'Segoe UI', sans-serif",
      boxShadow: "0 6px 20px rgba(0,0,0,0.35)",
      maxWidth: "320px",
      pointerEvents: "none",
    } satisfies Partial<CSSStyleDeclaration>);
    el.textContent = text;
    document.documentElement.appendChild(el);
    setTimeout(() => el.remove(), 3500);
  }

  function post(msg: ContentToSidebarMessage): void {
    iframe?.contentWindow?.postMessage(msg, EXTENSION_ORIGIN); // never "*"
  }

  function unmount(): void {
    host?.remove();
    host = null;
    iframe = null;
    document.getElementById(TOAST_ID)?.remove();
    if (previousFocus instanceof HTMLElement) previousFocus.focus({ preventScroll: true });
    previousFocus = null;
  }

  // AUDIT-SEC-M-3 — 128-bit random nonce naming the stashed request.
  function newNonce(): string {
    const bytes = new Uint8Array(16);
    crypto.getRandomValues(bytes);
    return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  }

  function mount(nonce: string): void {
    unmount();
    previousFocus = document.activeElement;
    host = document.createElement("div");
    host.id = HOST_ID;
    Object.assign(host.style, {
      all: "initial",
      position: "fixed",
      top: "0",
      right: "0",
      width: "min(440px, 100vw)",
      height: "100vh",
      zIndex: "2147483647",
      boxShadow: "-8px 0 24px rgba(0,0,0,0.25)",
    } satisfies Partial<CSSStyleDeclaration>);
    iframe = document.createElement("iframe");
    iframe.src = `${chrome.runtime.getURL("sidebar/index.html")}#req=${nonce}`;
    iframe.title = "ClaimTrace verification sidebar";
    iframe.setAttribute("aria-label", "ClaimTrace verification sidebar");
    Object.assign(iframe.style, {
      width: "100%",
      height: "100%",
      border: "none",
      margin: "0",
      padding: "0",
      display: "block",
      background: "#0b1120",
    } satisfies Partial<CSSStyleDeclaration>);
    iframe.addEventListener("load", () => iframe?.focus());
    iframe.addEventListener("mouseenter", () => iframe?.focus({ preventScroll: true }));
    // Closed shadow root: page scripts cannot walk to the iframe (or read its nonce URL).
    host.attachShadow({ mode: "closed" }).appendChild(iframe);
    document.documentElement.appendChild(host);
  }

  function start(raw: string): void {
    const check = checkSelection(raw);
    if (!check.ok) {
      toast(check.message);
      return;
    }
    // AUDIT-SEC-M-3 — the request goes to the background under a nonce; the sidebar claims it.
    // It never travels through window.postMessage, which the page could forge.
    const nonce = newNonce();
    const payload = { highlighted_text: check.text, source_url: pageUrl(window.location.href) };
    chrome.runtime
      .sendMessage({ type: "CT_STASH_REQUEST", nonce, payload })
      .then((ack: { ok?: boolean } | undefined) => {
        if (ack?.ok) mount(nonce);
        else toast("ClaimTrace: could not start the verification. Please try again.");
      })
      .catch(() => toast("ClaimTrace: could not start the verification. Please try again."));
  }

  // sidebar → content: only from our iframe, only from the extension origin.
  window.addEventListener("message", (event: MessageEvent) => {
    if (!iframe || event.source !== iframe.contentWindow || event.origin !== EXTENSION_ORIGIN) return;
    const msg = event.data as SidebarToContentMessage | null;
    if (msg?.type === "CLOSE_SIDEBAR") unmount();
  });

  // background → content.
  chrome.runtime.onMessage.addListener((message: BackgroundToContentMessage, sender, sendResponse) => {
    if (sender.id !== chrome.runtime.id) return false;
    if (message?.type === "CT_PING") {
      sendResponse({ type: "CT_PONG" });
      return false;
    }
    if (message?.type === "CT_VERIFY_SELECTION") {
      // Prefer the live DOM selection (keeps line breaks the menu text may flatten).
      const live = window.getSelection()?.toString() ?? "";
      start(live.trim().length > 0 ? live : message.selectionText);
    }
    return false;
  });

  // DESIGN §17.1 — Esc on the page closes the sidebar (inside the iframe, App handles Esc).
  window.addEventListener(
    "keydown",
    (e: KeyboardEvent) => {
      if (e.key === "Escape" && host) unmount();
    },
    true,
  );

  // Wheel over the cross-origin iframe would scroll the page underneath; forward it instead.
  window.addEventListener(
    "wheel",
    (event: WheelEvent) => {
      if (!host || !iframe) return;
      const r = host.getBoundingClientRect();
      if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom)
        return;
      event.preventDefault();
      post({ type: "SCROLL_SIDEBAR", deltaY: event.deltaY });
    },
    { passive: false, capture: true },
  );
})();

export {};
