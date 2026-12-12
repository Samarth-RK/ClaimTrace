// DESIGN §14.3, §17.1 — fetch-based Server-Sent Events parser.
// EventSource cannot send a POST body, so the sidebar reads the response body stream
// and parses frames itself, following the WHATWG event-stream rules:
//   - lines end in "\n", "\r\n" or "\r" (a "\r\n" pair may be split across chunks);
//   - lines starting with ":" are comments (the server's ": ping" keep-alive);
//   - several "data:" lines join with "\n";
//   - a blank line dispatches the event; an event with no data lines is not dispatched;
//   - a single leading space after the colon is stripped;
//   - an unterminated frame at end-of-stream is discarded.

export interface SSEMessage {
  /** Event name; "message" when the frame has no `event:` field. */
  event: string;
  data: string;
  /** Last event id seen in the stream so far ("" when none). */
  id: string;
}

// DESIGN §14.3 — incremental parser; feed() accepts arbitrary chunk boundaries.
export class SSEParser {
  private buffer = "";
  private pendingCR = false;
  private eventName = "";
  private dataLines: string[] = [];
  private lastId = "";
  private comments = 0;

  /** Number of comment lines seen (e.g. pings); exposed for tests and diagnostics. */
  get commentCount(): number {
    return this.comments;
  }

  // DESIGN §14.3 — feed one decoded text chunk, return the events it completed.
  feed(chunk: string): SSEMessage[] {
    const out: SSEMessage[] = [];
    let text = chunk;
    // A "\r" ended the previous chunk: a "\n" here belongs to that line ending.
    if (this.pendingCR) {
      this.pendingCR = false;
      if (text.startsWith("\n")) text = text.slice(1);
    }
    this.buffer += text;

    let start = 0;
    for (let i = 0; i < this.buffer.length; i++) {
      const ch = this.buffer[i];
      if (ch !== "\n" && ch !== "\r") continue;
      const line = this.buffer.slice(start, i);
      if (ch === "\r") {
        if (i + 1 < this.buffer.length) {
          if (this.buffer[i + 1] === "\n") i++;
        } else {
          this.pendingCR = true;
        }
      }
      start = i + 1;
      const msg = this.processLine(line);
      if (msg) out.push(msg);
    }
    this.buffer = this.buffer.slice(start);
    return out;
  }

  // DESIGN §14.3 — end of stream: an incomplete frame is dropped (per the SSE spec).
  end(): SSEMessage[] {
    this.buffer = "";
    this.eventName = "";
    this.dataLines = [];
    this.pendingCR = false;
    return [];
  }

  private processLine(line: string): SSEMessage | null {
    if (line === "") return this.dispatch();
    if (line.startsWith(":")) {
      this.comments++;
      return null;
    }
    const colon = line.indexOf(":");
    let field: string;
    let value: string;
    if (colon === -1) {
      field = line;
      value = "";
    } else {
      field = line.slice(0, colon);
      value = line.slice(colon + 1);
      if (value.startsWith(" ")) value = value.slice(1);
    }
    switch (field) {
      case "event":
        this.eventName = value;
        break;
      case "data":
        this.dataLines.push(value);
        break;
      case "id":
        if (!value.includes("\0")) this.lastId = value;
        break;
      default:
        // "retry" and unknown fields are ignored.
        break;
    }
    return null;
  }

  private dispatch(): SSEMessage | null {
    const name = this.eventName || "message";
    const lines = this.dataLines;
    this.eventName = "";
    this.dataLines = [];
    if (lines.length === 0) return null;
    return { event: name, data: lines.join("\n"), id: this.lastId };
  }
}

// DESIGN §14.3 / §17.2 — read a fetch body stream and deliver parsed messages in order.
// Resolves when the stream ends; rejects with the reader's error (including AbortError).
export async function readSSE(
  body: ReadableStream<Uint8Array>,
  onMessage: (msg: SSEMessage) => void,
  signal?: AbortSignal,
): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder("utf-8");
  const parser = new SSEParser();
  const onAbort = (): void => {
    void reader.cancel().catch(() => undefined);
  };
  signal?.addEventListener("abort", onAbort, { once: true });
  try {
    for (;;) {
      if (signal?.aborted) throw abortError();
      const { done, value } = await reader.read();
      if (done) {
        const tail = decoder.decode();
        if (tail) parser.feed(tail).forEach(onMessage);
        parser.end();
        if (signal?.aborted) throw abortError();
        return;
      }
      for (const msg of parser.feed(decoder.decode(value, { stream: true }))) {
        onMessage(msg);
      }
    }
  } finally {
    signal?.removeEventListener("abort", onAbort);
    try {
      reader.releaseLock();
    } catch {
      // already released / stream errored
    }
  }
}

// DESIGN §17.2 — a DOMException-compatible AbortError for aborted reads.
export function abortError(): Error {
  const err = new Error("The operation was aborted.");
  err.name = "AbortError";
  return err;
}
