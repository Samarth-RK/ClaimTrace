// DESIGN §17.1 — MV3 service worker: context menu + toolbar action → inject content script
// → hand it the selection. Backend calls are made by the sidebar page (sidebar/api.ts),
// whose chrome-extension:// origin is the one the server's CORS allow-list names (§14.1).
import {
  MENU_ID,
  RequestStash,
  handleActionClick,
  handleContextMenuClick,
  handleRuntimeMessage,
} from "./backgroundRouter";
import type { BackgroundDeps } from "./backgroundRouter";

const deps: BackgroundDeps = {
  executeScript: (tabId, files) => chrome.scripting.executeScript({ target: { tabId }, files }),
  readSelection: async (tabId) => {
    const [res] = await chrome.scripting.executeScript({
      target: { tabId },
      func: () => window.getSelection()?.toString() ?? "",
    });
    return typeof res?.result === "string" ? res.result : "";
  },
  sendToTab: (tabId, message) => chrome.tabs.sendMessage(tabId, message),
  openOptionsPage: () => chrome.runtime.openOptionsPage(),
  log: (m) => console.warn(`[ClaimTrace] ${m}`),
  stash: new RequestStash(),
};

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: MENU_ID,
      title: "Verify with ClaimTrace",
      contexts: ["selection"],
    });
  });
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  void handleContextMenuClick(deps, info, tab);
});

chrome.action.onClicked.addListener((tab) => {
  void handleActionClick(deps, tab);
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  // AUDIT-SEC-M-3 — CT_CLAIM_REQUEST answers synchronously through sendResponse
  handleRuntimeMessage(deps, message, sender, chrome.runtime.id, sendResponse);
  return false;
});
