// FR-1, FR-2, FR-3, FR-4, FR-4a, FR-4b, FR-5, FR-6, FR-8, FR-8a, NFR-16, §5.1, §5.2, §6.5

let sidebarHost: HTMLDivElement | null = null;
let sidebarIframe: HTMLIFrameElement | null = null;
let capturedText = "";
let capturedSourceUrl = "";
let debounceTimer: ReturnType<typeof setTimeout> | null = null;

// Extension origin for postMessage targetOrigin and event.origin validation (NFR-16)
const EXTENSION_ORIGIN = chrome.runtime.getURL("").slice(0, -1);

function stripHtmlAndNormalise(raw: string): string {
  const stripped = raw.replace(/<[^>]*>/g, "");
  return stripped.replace(/\s+/g, " ").trim();
}

function showInlineMessage(text: string): void {
  const existing = document.getElementById("claimtrace-toast");
  if (existing) existing.remove();

  const toast = document.createElement("div");
  toast.id = "claimtrace-toast";
  toast.setAttribute("role", "status");
  toast.setAttribute("aria-live", "polite");
  // All styles are inline for CSS isolation from the host page (FR-6)
  Object.assign(toast.style, {
    position: "fixed",
    bottom: "20px",
    right: "20px",
    zIndex: "2147483646",
    background: "#1a1a2e",
    color: "#e2e8f0",
    padding: "10px 16px",
    borderRadius: "8px",
    fontSize: "13px",
    fontFamily: "system-ui, sans-serif",
    boxShadow: "0 4px 12px rgba(0,0,0,0.3)",
    maxWidth: "320px",
    lineHeight: "1.4",
    pointerEvents: "none",
  });
  toast.textContent = text;
  document.body.appendChild(toast);
  setTimeout(() => toast.remove(), 3500);
}

function injectSidebar(): void {
  removeSidebar();

  sidebarHost = document.createElement("div");
  sidebarHost.id = "claimtrace-sidebar-host";

  // position: fixed — does not affect document flow (AC-14)
  Object.assign(sidebarHost.style, {
    position: "fixed",
    top: "0",
    right: "0",
    width: "420px",
    height: "100vh",
    zIndex: "2147483647",
    border: "none",
    margin: "0",
    padding: "0",
    background: "transparent",
  });

  sidebarIframe = document.createElement("iframe");
  sidebarIframe.src = chrome.runtime.getURL("sidebar/index.html");
  sidebarIframe.setAttribute("aria-label", "ClaimTrace verification sidebar");
  sidebarIframe.setAttribute("role", "dialog");
  sidebarIframe.setAttribute("aria-modal", "true");
  Object.assign(sidebarIframe.style, {
    width: "100%",
    height: "100%",
    border: "none",
    margin: "0",
    padding: "0",
    display: "block",
  });
  sidebarIframe.setAttribute("allow", "");

  sidebarHost.appendChild(sidebarIframe);
  document.body.appendChild(sidebarHost);
  // AC-13: time from mouseup to this line must be ≤ 300 ms
}

function removeSidebar(): void {
  if (sidebarHost) {
    sidebarHost.remove();
    sidebarHost = null;
    sidebarIframe = null;
  }
  const toast = document.getElementById("claimtrace-toast");
  if (toast) toast.remove();
}

function sendVerifyRequest(): void {
  if (!sidebarIframe?.contentWindow) return;
  sidebarIframe.contentWindow.postMessage(
    {
      type: "VERIFY_REQUEST",
      payload: {
        highlighted_text: capturedText,
        source_url: capturedSourceUrl,
      },
    } satisfies import("./sidebar/types").ContentToSidebarMessage,
    EXTENSION_ORIGIN, // targetOrigin — never "*"
  );
}

// Inbound: messages from sidebar iframe → content script (§6.5, NFR-16)
window.addEventListener("message", (event: MessageEvent) => {
  if (event.origin !== EXTENSION_ORIGIN) return;

  const msg = event.data as import("./sidebar/types").SidebarToContentMessage;

  if (msg?.type === "SIDEBAR_READY") {
    sendVerifyRequest();
  }

  if (msg?.type === "CLOSE_SIDEBAR") {
    removeSidebar();
  }
});

function processText(raw: string, _fromContextMenu = false): void {
  const cleaned = stripHtmlAndNormalise(raw);

  if (cleaned.length === 0) return;

  if (cleaned.length < 20) {
    showInlineMessage(
      "ClaimTrace: select at least 20 characters to verify a claim."
    );
    return;
  }
  if (cleaned.length > 2000) {
    showInlineMessage(
      "ClaimTrace: please select a shorter passage (max 2,000 characters)."
    );
    return;
  }

  capturedText = cleaned;
  capturedSourceUrl = window.location.href;

  // Synchronous injection — must complete ≤ 300 ms from mouseup (AC-13)
  injectSidebar();
  // sendVerifyRequest() fires from SIDEBAR_READY handler, not here,
  // guaranteeing the iframe is mounted and listening first (§6.5)
}

document.addEventListener("mouseup", () => {
  if (debounceTimer) clearTimeout(debounceTimer);

  debounceTimer = setTimeout(() => {
    let selectedText = window.getSelection()?.toString() ?? "";

    // Same-origin iframe selection (FR-4a)
    if (!selectedText && document.activeElement instanceof HTMLIFrameElement) {
      try {
        selectedText =
          document.activeElement.contentWindow?.getSelection()?.toString() ??
          "";
      } catch {
        // Cross-origin iframe — cannot read (FR-4a)
        showInlineMessage("ClaimTrace can't read this selection.");
        return;
      }
    }

    processText(selectedText);
  }, 150); // 150 ms debounce (FR-2)
});

// Context menu relay (FR-4b)
chrome.runtime.onMessage.addListener(
  (message: import("./sidebar/types").BackgroundToContentMessage) => {
    if (message.type !== "CONTEXT_MENU_VERIFY") return;
    processText(message.selectionText, true);
  }
);

// Outside click closes sidebar (FR-8)
document.addEventListener("mousedown", (event: MouseEvent) => {
  if (!sidebarHost) return;
  if (!sidebarHost.contains(event.target as Node)) {
    removeSidebar();
  }
});

// Escape key closes sidebar (FR-8)
document.addEventListener("keydown", (event: KeyboardEvent) => {
  if (event.key === "Escape" && sidebarHost) {
    removeSidebar();
  }
});
