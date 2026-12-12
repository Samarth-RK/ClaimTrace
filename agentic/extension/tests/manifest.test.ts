// UT-UI-08 — manifest has no host_permissions (and only the DESIGN §17.1 permissions).
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const manifest = JSON.parse(readFileSync(resolve(__dirname, "../manifest.json"), "utf-8")) as Record<string, unknown>;

describe("UT-UI-08 manifest", () => {
  it("ut_ui_08_no_host_permissions", () => {
    expect(manifest).not.toHaveProperty("host_permissions");
    expect(manifest).not.toHaveProperty("optional_host_permissions");
    expect(JSON.stringify(manifest.permissions)).not.toMatch(/<all_urls>|:\/\//);
  });

  it("ut_ui_08_permissions_exactly_as_designed", () => {
    expect([...(manifest.permissions as string[])].sort()).toEqual(["activeTab", "contextMenus", "scripting", "storage"]);
  });

  it("ut_ui_08_mv3_module_worker_no_static_content_scripts", () => {
    expect(manifest.manifest_version).toBe(3);
    expect(manifest.background).toEqual({ service_worker: "background.js", type: "module" });
    expect(manifest).not.toHaveProperty("content_scripts");
    const csp = (manifest.content_security_policy as { extension_pages: string }).extension_pages;
    expect(csp).toContain("script-src 'self'");
    expect(csp).not.toMatch(/unsafe-(inline|eval)/);
  });
});
