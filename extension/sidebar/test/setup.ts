import "@testing-library/jest-dom";
import { afterEach } from "vitest";
import { cleanup } from "@testing-library/react";

afterEach(() => cleanup());

// Stub chrome.runtime.getURL so components that reference it indirectly don't throw.
(globalThis as Record<string, unknown>).chrome = {
  runtime: { getURL: (p: string) => `chrome-extension://test-id/${p}` },
};
