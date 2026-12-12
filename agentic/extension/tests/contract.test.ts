// CT-13 style check (DESIGN §17.1 types.ts note): the fixtures typed with types.ts validate
// against WP1's exported VerificationResult JSON schema. Skipped if the schema is absent.
import { describe, expect, it } from "vitest";
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { ALL_FAILED, ALL_VERDICTS, RESULT } from "./helpers";

const SCHEMA = resolve(__dirname, "../../tests/fixtures/schema/verification_result.schema.json");

describe.skipIf(!existsSync(SCHEMA))("VerificationResult schema contract", () => {
  const schema = JSON.parse(readFileSync(SCHEMA, "utf-8")) as Record<string, unknown>;
  const ajv = new Ajv2020({ strict: false, allErrors: true });
  addFormats(ajv);
  const validate = ajv.compile(schema);

  it.each([
    ["verification_result", RESULT],
    ["all_verdicts_result", ALL_VERDICTS],
    ["all_failed_result", ALL_FAILED],
  ])("%s validates", (_name, fixture) => {
    const ok = validate(fixture);
    expect(validate.errors ?? []).toEqual([]);
    expect(ok).toBe(true);
  });

  it("every ClaimVerdict / ScoredSource field in the schema is present in the fixtures (types.ts mirror)", () => {
    const defs = schema.$defs as Record<string, { properties: Record<string, unknown> }>;
    const v = ALL_VERDICTS.verdicts[0]!;
    expect(Object.keys(v).sort()).toEqual(Object.keys(defs.ClaimVerdict!.properties).sort());
    expect(Object.keys(v.sources[0]!).sort()).toEqual(Object.keys(defs.ScoredSource!.properties).sort());
    expect(Object.keys(ALL_VERDICTS).sort()).toEqual(Object.keys(schema.properties as object).sort());
  });
});
