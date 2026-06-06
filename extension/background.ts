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
  });
});
