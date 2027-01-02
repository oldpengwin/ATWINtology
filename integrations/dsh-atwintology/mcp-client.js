/**
 * A small stdio MCP client for the DeepSeek Harness adapter.
 *
 * Node built-ins only. One child process, one JSON-RPC session, newline-delimited
 * messages on stdin/stdout (the MCP stdio transport). Calls are serialized so a
 * turn-boundary sync, a tool call and a post-turn ingest never interleave on the
 * pipe. The client starts once and does not respawn per call.
 */

import { spawn } from "node:child_process";

const PROTOCOL_VERSION = "2025-06-18";
const CLIENT_INFO = Object.freeze({ name: "dsh-atwintology", version: "0.1.0" });
const DEFAULT_CALL_TIMEOUT_MS = 5_000;
const DEFAULT_START_TIMEOUT_MS = 30_000;
const MAX_PROTOCOL_LINE = 2_000_000;
const MAX_DETAIL = 600;

function positiveInteger(value, fallback) {
  const number = Number(value);
  return Number.isFinite(number) && number > 0 ? Math.trunc(number) : fallback;
}

function detail(value) {
  return String(value ?? "")
    .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, MAX_DETAIL);
}

export class McpStdioClient {
  constructor({
    command,
    args = [],
    env = process.env,
    cwd,
    timeoutMs = DEFAULT_CALL_TIMEOUT_MS,
    startTimeoutMs,
    label = "ATWINtology MCP",
  } = {}) {
    this.command = typeof command === "string" ? command : "";
    this.args = Array.isArray(args) ? args.map((value) => String(value)) : [];
    this.env = env ?? process.env;
    this.cwd = cwd;
    this.timeoutMs = positiveInteger(timeoutMs, DEFAULT_CALL_TIMEOUT_MS);
    this.startTimeoutMs = positiveInteger(
      startTimeoutMs,
      Math.max(this.timeoutMs, DEFAULT_START_TIMEOUT_MS),
    );
    this.label = label;

    this._child = null;
    this._stdoutBuffer = "";
    this._stderr = "";
    this._queue = Promise.resolve();
    this._pending = new Map();
    this._nextId = 1;
    this._startPromise = null;
    this._failure = null;
    this._closed = false;
    this._closing = null;
    this._initialized = false;
    this._protocolVersion = null;
  }

  get initialized() {
    return this._initialized;
  }

  get protocolVersion() {
    return this._protocolVersion;
  }

  get failure() {
    return this._failure;
  }

  /**
   * Start the child and perform initialize + notifications/initialized. The
   * returned promise settles once the session is usable; a failed start is
   * remembered and is never retried, so a broken command is not respawned once
   * per tool call.
   */
  start() {
    if (this._failure) return Promise.reject(this._failure);
    if (this._startPromise) return this._startPromise;
    if (this._closed) return Promise.reject(this._closedError());
    this._startPromise = this._enqueue(() => this._startLocked()).catch((error) => {
      const failure = this._failure ?? error;
      this._failure = failure;
      throw failure;
    });
    return this._startPromise;
  }

  /** Call one MCP tool and return its structured result. */
  async callTool(name, args = {}) {
    if (this._closed) throw this._closedError();
    await this.start();
    if (this._closed) throw this._closedError();
    if (this._failure) throw this._failure;
    return this._enqueue(async () => {
      if (this._closed) throw this._closedError();
      if (this._failure) throw this._failure;
      const result = await this._request(
        "tools/call",
        { name, arguments: args ?? {} },
        this.timeoutMs,
      );
      return this._toolResult(name, result);
    });
  }

  /** Stop the child. Pending calls reject; a later call fails as closed. */
  close() {
    if (this._closing) return this._closing;
    this._closed = true;
    const closedError = this._closedError();
    if (!this._failure) this._failure = closedError;
    this._rejectPending(closedError);

    const child = this._child;
    if (!child) {
      this._closing = Promise.resolve();
      return this._closing;
    }
    this._closing = new Promise((resolve) => {
      if (child.exitCode !== null) {
        resolve();
        return;
      }
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        resolve();
      };
      const timer = setTimeout(() => {
        this._killChild("SIGKILL");
        finish();
      }, 2_000);
      timer.unref?.();
      child.once("exit", finish);
      try {
        child.stdin.end();
      } catch {
        // The child may already have closed its pipe; the kill below still runs.
      }
      this._killChild();
    });
    return this._closing;
  }

  async _startLocked() {
    if (this._failure) throw this._failure;
    if (this._closed) throw this._closedError();
    if (this._initialized) return;
    if (!this.command) {
      const error = new Error(`${this.label} is not configured: mcpCommand is empty`);
      this._failure = error;
      throw error;
    }

    const child = spawn(this.command, this.args, {
      env: this.env,
      cwd: this.cwd,
      stdio: ["pipe", "pipe", "pipe"],
      windowsHide: true,
    });
    this._child = child;
    this._wire(child);

    try {
      const result = await this._request(
        "initialize",
        {
          protocolVersion: PROTOCOL_VERSION,
          capabilities: {},
          clientInfo: CLIENT_INFO,
        },
        this.startTimeoutMs,
      );
      this._protocolVersion =
        typeof result?.protocolVersion === "string"
          ? result.protocolVersion
          : PROTOCOL_VERSION;
      this._write({ jsonrpc: "2.0", method: "notifications/initialized" });
      this._initialized = true;
    } catch (error) {
      this._killChild();
      if (this._closed) {
        this._failure = this._closedError();
        throw this._failure;
      }
      const failure = this._failure ?? error;
      const wrapped = new Error(
        `${this.label} failed to start (${this._describeCommand()}): ${detail(failure.message)}`,
      );
      this._failure = wrapped;
      throw wrapped;
    }
  }

  _wire(child) {
    child.stdout.setEncoding("utf8");
    child.stdout.on("data", (chunk) => this._onStdout(chunk));
    child.stderr.setEncoding("utf8");
    child.stderr.on("data", (chunk) => {
      this._stderr = `${this._stderr}${chunk}`.slice(-4_000);
    });
    child.stdin.on("error", (error) => {
      this._fail(new Error(`${this.label} stdin failed: ${detail(error.message)}`));
    });
    child.on("error", (error) => {
      this._fail(
        new Error(
          `${this.label} failed to spawn (${this._describeCommand()}): ${detail(error.message)}`,
        ),
      );
    });
    child.on("exit", (code, signal) => {
      if (this._closed) return;
      this._fail(
        new Error(
          `${this.label} exited before replying (code ${code ?? "null"}, signal ${signal ?? "none"})${this._stderrSuffix()}`,
        ),
      );
    });
  }

  _onStdout(chunk) {
    this._stdoutBuffer += chunk;
    if (this._stdoutBuffer.length > MAX_PROTOCOL_LINE) {
      this._fail(new Error(`${this.label} sent an oversized protocol message`));
      this._stdoutBuffer = "";
      return;
    }
    let newline;
    while ((newline = this._stdoutBuffer.indexOf("\n")) >= 0) {
      const line = this._stdoutBuffer.slice(0, newline).replace(/\r$/, "");
      this._stdoutBuffer = this._stdoutBuffer.slice(newline + 1);
      if (line.trim()) this._onProtocolLine(line);
      if (this._failure) {
        this._stdoutBuffer = "";
        return;
      }
    }
  }

  _onProtocolLine(line) {
    let message;
    try {
      message = JSON.parse(line);
    } catch {
      return;
    }
    if (!message || typeof message !== "object") return;
    const id = message.id;
    if (id === undefined || id === null) return; // server notification
    if (message.method) {
      this._answerServerRequest(id, message.method);
      return;
    }

    const pending = this._pending.get(id);
    if (pending) {
      clearTimeout(pending.timer);
      this._pending.delete(id);
      if (message.error) {
        const code = message.error?.code ?? "error";
        const text = detail(message.error?.message ?? "unknown error");
        pending.reject(new Error(`${this.label} ${pending.method} failed (${code}): ${text}`));
      } else {
        pending.resolve(message.result ?? {});
      }
      return;
    }
  }

  _answerServerRequest(id, method) {
    if (this._closed) return;
    try {
      if (method === "ping") {
        this._write({ jsonrpc: "2.0", id, result: {} });
      } else {
        this._write({
          jsonrpc: "2.0",
          id,
          error: { code: -32601, message: "method not supported" },
        });
      }
    } catch {
      // _write already recorded the transport failure.
    }
  }

  _request(method, params, timeoutMs) {
    return new Promise((resolve, reject) => {
      if (this._failure) {
        reject(this._failure);
        return;
      }
      if (this._closed) {
        reject(this._closedError());
        return;
      }
      const id = this._nextId;
      this._nextId += 1;
      const timer = setTimeout(() => {
        if (!this._pending.has(id)) return;
        this._pending.delete(id);
        reject(new Error(`${this.label} ${method} timed out after ${timeoutMs} ms`));
      }, timeoutMs);
      timer.unref?.();
      this._pending.set(id, { id, method, resolve, reject, timer });
      this._write({ jsonrpc: "2.0", id, method, params });
    });
  }

  _write(message) {
    const child = this._child;
    if (!child || !child.stdin || child.stdin.destroyed) {
      const error = new Error(`${this.label} is not running`);
      this._fail(error);
      throw error;
    }
    try {
      child.stdin.write(`${JSON.stringify(message)}\n`);
    } catch (writeError) {
      const error = new Error(`${this.label} write failed: ${detail(writeError.message)}`);
      this._fail(error);
      throw error;
    }
  }

  _toolResult(name, result) {
    const content = Array.isArray(result?.content) ? result.content : [];
    const text = content
      .filter((block) => block?.type === "text" && typeof block.text === "string")
      .map((block) => block.text)
      .join("\n");
    if (result?.isError) {
      throw new Error(
        `${this.label} tool ${name} failed: ${detail(text) || "no error detail"}`,
      );
    }
    if (result?.structuredContent !== undefined && result?.structuredContent !== null) {
      return result.structuredContent;
    }
    if (text) {
      try {
        return JSON.parse(text);
      } catch {
        return { text };
      }
    }
    return {};
  }

  _fail(error) {
    if (this._failure) return;
    this._failure = error;
    this._initialized = false;
    this._rejectPending(error);
  }

  _rejectPending(error) {
    for (const pending of this._pending.values()) {
      clearTimeout(pending.timer);
      pending.reject(error);
    }
    this._pending.clear();
  }

  _killChild(signal = "SIGTERM") {
    const child = this._child;
    if (!child || child.exitCode !== null) return;
    try {
      child.kill(signal);
    } catch {
      // The process already went away.
    }
  }

  _closedError() {
    return new Error(`${this.label} client is closed`);
  }

  _describeCommand() {
    return [this.command, ...this.args].filter(Boolean).join(" ") || "<empty command>";
  }

  _stderrSuffix() {
    const text = detail(this._stderr);
    return text ? `; stderr: ${text}` : "";
  }

  _enqueue(task) {
    const run = this._queue.then(task, task);
    this._queue = run.then(
      () => undefined,
      () => undefined,
    );
    return run;
  }
}
