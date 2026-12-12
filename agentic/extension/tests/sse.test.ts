// UT-UI-01 — sse.ts parses multi-line data, comments, ids, and chunk boundaries splitting a frame.
import { describe, expect, it } from "vitest";
import { SSEParser, readSSE } from "../src/sidebar/sse";
import type { SSEMessage } from "../src/sidebar/sse";
import { fullStreamText, streamOf, TRACE_EVENTS } from "./helpers";

function feedAll(chunks: string[]): SSEMessage[] {
  const p = new SSEParser();
  return chunks.flatMap((c) => p.feed(c));
}

describe("UT-UI-01 sse parser", () => {
  it("ut_ui_01_parses_event_id_and_data", () => {
    const msgs = feedAll(['event: trace\nid: 12\ndata: {"seq":12}\n\n']);
    expect(msgs).toEqual([{ event: "trace", id: "12", data: '{"seq":12}' }]);
  });

  it("ut_ui_01_joins_multi_line_data_with_newlines", () => {
    const msgs = feedAll(["event: result\ndata: {\"a\":\ndata: 1}\ndata:\n\n"]);
    expect(msgs).toHaveLength(1);
    expect(msgs[0]?.data).toBe('{"a":\n1}\n');
  });

  it("ut_ui_01_ignores_comments_and_counts_pings", () => {
    const p = new SSEParser();
    const msgs = p.feed(": ping\n\n: another\ndata: x\n\n");
    expect(msgs).toEqual([{ event: "message", id: "", data: "x" }]);
    expect(p.commentCount).toBe(2);
  });

  it("ut_ui_01_frame_split_at_every_possible_boundary", () => {
    const text = 'event: trace\nid: 3\ndata: {"seq":3,"note":"a: b"}\n\nevent: error\ndata: {"error":"no_claims"}\n\n';
    for (let cut = 1; cut < text.length; cut++) {
      const msgs = feedAll([text.slice(0, cut), text.slice(cut)]);
      expect(msgs.map((m) => m.event)).toEqual(["trace", "error"]);
      expect(msgs[0]?.data).toBe('{"seq":3,"note":"a: b"}');
    }
  });

  it("ut_ui_01_one_character_chunks", () => {
    const text = fullStreamText();
    const msgs = feedAll(text.split(""));
    expect(msgs.filter((m) => m.event === "trace")).toHaveLength(TRACE_EVENTS.length);
    expect(msgs.at(-1)?.event).toBe("result");
  });

  it("ut_ui_01_crlf_and_cr_line_endings_including_split_crlf", () => {
    expect(feedAll(["data: a\r\n\r\n"])).toEqual([{ event: "message", id: "", data: "a" }]);
    expect(feedAll(["data: b\r\r"])).toEqual([{ event: "message", id: "", data: "b" }]);
    // "\r" at the end of one chunk, "\n" at the start of the next: one line ending, not two.
    expect(feedAll(["data: c\r", "\ndata: d\r", "\n\r\n"])).toEqual([{ event: "message", id: "", data: "c\nd" }]);
  });

  it("ut_ui_01_strips_only_one_leading_space_and_handles_no_colon", () => {
    expect(feedAll(["data:  two\n\n"])[0]?.data).toBe(" two");
    expect(feedAll(["data\n\n"])[0]?.data).toBe("");
  });

  it("ut_ui_01_id_persists_and_event_name_resets", () => {
    const msgs = feedAll(["event: trace\nid: 7\ndata: a\n\ndata: b\n\n"]);
    expect(msgs[1]).toEqual({ event: "message", id: "7", data: "b" });
  });

  it("ut_ui_01_frame_without_data_is_not_dispatched_and_tail_is_dropped", () => {
    const p = new SSEParser();
    expect(p.feed("event: trace\nid: 1\n\n")).toEqual([]);
    expect(p.feed("event: result\ndata: {}")).toEqual([]);
    expect(p.end()).toEqual([]);
  });

  it("ut_ui_01_readSSE_decodes_utf8_split_across_chunks", async () => {
    const bytes = new TextEncoder().encode('data: {"q":"café – 5°"}\n\n');
    const split = 10; // inside the multi-byte sequence region
    const stream = new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(bytes.slice(0, split));
        c.enqueue(bytes.slice(split, split + 7));
        c.enqueue(bytes.slice(split + 7));
        c.close();
      },
    });
    const got: SSEMessage[] = [];
    await readSSE(stream, (m) => got.push(m));
    expect(got[0]?.data).toBe('{"q":"café – 5°"}');
  });

  it("ut_ui_01_readSSE_delivers_terminal_result_and_error_events", async () => {
    const got: string[] = [];
    await readSSE(streamOf(["event: trace\ndata: 1\n\nevent: err", "or\ndata: {}\n\n"]), (m) => got.push(m.event));
    expect(got).toEqual(["trace", "error"]);
  });
});
