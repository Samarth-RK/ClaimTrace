// §FR-4b, §5.1 — Service worker: context menu registration and message relay

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "claimtrace-verify",
    title: "Verify with ClaimTrace",
    contexts: ["selection"],
  });
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId !== "claimtrace-verify") return;
  if (!tab?.id) return;

  chrome.tabs.sendMessage(tab.id, {
    type: "CONTEXT_MENU_VERIFY",
    selectionText: info.selectionText ?? "",
  }).catch(() => {
    // Content script not loaded in this tab — the page needs a refresh
    // before ClaimTrace can receive messages. Swallow the rejection so
    // Chrome does not log an uncaught-promise error in the service worker.
  });
});
