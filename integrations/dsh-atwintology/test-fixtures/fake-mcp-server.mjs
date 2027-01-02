/**
 * Fake stdio MCP server used by the adapter tests.
 *
 * Flags:
 *   --hang-tools            accept initialize, never answer tools/call
 *   --hang-tool <name>      accept initialize, never answer one tools/call name
 *   --exit-on-start         write one line to --count-file, then exit 1
 *   --count-file <path>     line-append file (proves one spawn only)
 *   --log-file <path>       append start/end lines (proves serialization)
 */

import { appendFileSync } from "node:fs";
import readline from "node:readline";

function flag(name) {
  return process.argv.includes(name);
}

function value(name) {
  const index = process.argv.indexOf(name);
  return index >= 0 ? process.argv[index + 1] : undefined;
}

const countFile = value("--count-file");
const logFile = value("--log-file");
const hangTools = flag("--hang-tools");
const hangTool = value("--hang-tool");

function append(path, line) {
  if (path) appendFileSync(path, `${line}\n`);
}

function send(message) {
  process.stdout.write(`${JSON.stringify(message)}\n`);
}

if (flag("--exit-on-start")) {
  append(countFile, "start");
  process.exit(1);
}

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
let initialized = false;

rl.on("line", async (line) => {
  let message;
  try {
    message = JSON.parse(line);
  } catch {
    return;
  }
  if (!message || typeof message !== "object") return;

  if (message.method === "initialize") {
    send({
      jsonrpc: "2.0",
      id: message.id,
      result: {
        protocolVersion: "2025-06-18",
        capabilities: { tools: {} },
        serverInfo: { name: "fake-atwintology", version: "0.0.1" },
        instructions: "fake server for adapter tests",
      },
    });
    return;
  }
  if (message.method === "notifications/initialized") {
    initialized = true;
    return;
  }
  if (message.method === "tools/call") {
    const name = message.params?.name;
    const args = message.params?.arguments ?? {};
    if (!initialized) {
      send({
        jsonrpc: "2.0",
        id: message.id,
        error: { code: -32002, message: "server not initialized" },
      });
      return;
    }
    if (hangTools || name === hangTool) {
      append(logFile, `hang:${name}`);
      return;
    }
    append(logFile, `start:${name}`);
    await new Promise((resolve) => setTimeout(resolve, 20));
    append(logFile, `end:${name}`);
    if (name === "fail") {
      send({
        jsonrpc: "2.0",
        id: message.id,
        result: {
          content: [{ type: "text", text: "boom: refused" }],
          isError: true,
        },
      });
      return;
    }
    if (name === "textonly") {
      send({
        jsonrpc: "2.0",
        id: message.id,
        result: {
          content: [{ type: "text", text: JSON.stringify({ echo: args, mode: "textonly" }) }],
          isError: false,
        },
      });
      return;
    }
    send({
      jsonrpc: "2.0",
      id: message.id,
      result: {
        content: [{ type: "text", text: JSON.stringify({ echo: args, mode: "structured" }) }],
        structuredContent: { echo: args, mode: "structured", tool: name },
        isError: false,
      },
    });
    return;
  }
});

rl.on("close", () => {
  process.exit(0);
});
