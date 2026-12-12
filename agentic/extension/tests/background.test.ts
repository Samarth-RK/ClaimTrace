// Background message routing (DESIGN §17.1): context menu / action → inject → deliver selection.
import { describe, expect, it, vi } from "vitest";
import {
  CONTENT_SCRIPT,
  MENU_ID,
  handleActionClick,
  handleContextMenuClick,
  handleRuntimeMessage,
  isInjectable,
} from "../src/backgroundRouter";
import type { BackgroundDeps } from "../src/backgroundRouter";

function deps(overrides: Partial<BackgroundDeps> = {}) {
  return {
    executeScript: vi.fn<BackgroundDeps["executeScript"]>().mockResolvedValue([]),
    readSelection: vi.fn<BackgroundDeps["readSelection"]>().mockResolvedValue("selected page text here, long enough"),
    sendToTab: vi.fn<BackgroundDeps["sendToTab"]>().mockResolvedValue(undefined),
    openOptionsPage: vi.fn<BackgroundDeps["openOptionsPage"]>(),
    log: vi.fn(),
    ...overrides,
  };
}

const TAB = { id: 7, url: "https://news.example.com/a" };

describe("background routing", () => {
  it("context menu click injects the content script then sends the selection", async () => {
    const d = deps();
    const out = await handleContextMenuClick(d, { menuItemId: MENU_ID, selectionText: "Some claim text" }, TAB);
    expect(out).toBe("sent");
    expect(d.executeScript).toHaveBeenCalledWith(7, [CONTENT_SCRIPT]);
    expect(d.sendToTab).toHaveBeenCalledWith(7, { type: "CT_VERIFY_SELECTION", selectionText: "Some claim text" });
    expect(vi.mocked(d.executeScript).mock.invocationCallOrder[0]!).toBeLessThan(vi.mocked(d.sendToTab).mock.invocationCallOrder[0]!);
  });

  it("ignores other menu ids and missing tabs", async () => {
    const d = deps();
    expect(await handleContextMenuClick(d, { menuItemId: "other" }, TAB)).toBe("ignored");
    expect(await handleContextMenuClick(d, { menuItemId: MENU_ID }, undefined)).toBe("no_tab");
    expect(await handleContextMenuClick(d, { menuItemId: MENU_ID }, { id: -1 })).toBe("no_tab");
    expect(d.executeScript).not.toHaveBeenCalled();
  });

  it("refuses restricted pages", async () => {
    const d = deps();
    for (const url of ["chrome://settings", "chrome-extension://abc/x.html", "https://chromewebstore.google.com/x"]) {
      expect(await handleContextMenuClick(d, { menuItemId: MENU_ID, selectionText: "x" }, { id: 1, url })).toBe(
        "restricted_page",
      );
    }
    expect(isInjectable(undefined)).toBe(true);
    expect(isInjectable("https://example.org")).toBe(true);
    expect(d.executeScript).not.toHaveBeenCalled();
  });

  it("reports injection and delivery failures without throwing", async () => {
    const d1 = deps({ executeScript: vi.fn().mockRejectedValue(new Error("Cannot access")) });
    expect(await handleContextMenuClick(d1, { menuItemId: MENU_ID, selectionText: "x" }, TAB)).toBe("inject_failed");
    expect(d1.sendToTab).not.toHaveBeenCalled();
    const d2 = deps({ sendToTab: vi.fn().mockRejectedValue(new Error("No receiver")) });
    expect(await handleContextMenuClick(d2, { menuItemId: MENU_ID, selectionText: "x" }, TAB)).toBe("send_failed");
  });

  it("action click reads the page selection and delivers it", async () => {
    const d = deps();
    expect(await handleActionClick(d, TAB)).toBe("sent");
    expect(d.readSelection).toHaveBeenCalledWith(7);
    expect(d.sendToTab).toHaveBeenCalledWith(7, {
      type: "CT_VERIFY_SELECTION",
      selectionText: "selected page text here, long enough",
    });
  });

  it("action click still delivers an empty selection when reading fails (content shows the hint)", async () => {
    const d = deps({ readSelection: vi.fn().mockRejectedValue(new Error("x")) });
    expect(await handleActionClick(d, TAB)).toBe("sent");
    expect(d.sendToTab).toHaveBeenCalledWith(7, { type: "CT_VERIFY_SELECTION", selectionText: "" });
  });

  it("runtime messages: only our extension may open the options page", () => {
    const d = deps();
    expect(handleRuntimeMessage(d, { type: "CT_OPEN_OPTIONS" }, { id: "other-ext" }, "me")).toBe(false);
    expect(d.openOptionsPage).not.toHaveBeenCalled();
    expect(handleRuntimeMessage(d, { type: "CT_OPEN_OPTIONS" }, { id: "me" }, "me")).toBe(true);
    expect(d.openOptionsPage).toHaveBeenCalledOnce();
    expect(handleRuntimeMessage(d, { type: "UNKNOWN" }, { id: "me" }, "me")).toBe(false);
    expect(handleRuntimeMessage(d, null, { id: "me" }, "me")).toBe(false);
  });
});
