import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { McpStdioClient } from "./mcp-client.js";
import {
  captureTurn,
  createCaptureState,
  createTools,
  resolveSettings,
} from "./index.js";

const here = dirname(fileURLToPath(import.meta.url));
const fakeServerPath = join(here, "test-fixtures", "fake-mcp-server.mjs");
const repoRoot = resolve(here, "..", "..");
const sourceDir = join(repoRoot, "src");

function tempDir(prefix) {
  return mkdtempSync(join(tmpdir(), `${prefix}-`));
}

async function removeDir(path) {
  for (let attempt = 0; ; attempt += 1) {
    try {
      rmSync(path, { recursive: true, force: true });
      return;
    } catch (error) {
      // Windows can keep the SQLite file handle briefly after the child exits.
      if (attempt >= 20 || !["EBUSY", "EPERM", "ENOTEMPTY"].includes(error.code)) {
        throw error;
      }
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
  }
}

function readLines(path) {
  return readFileSync(path, "utf8")
    .split(/\r?\n/)
    .filter((line) => line.trim() !== "");
}

function valueAfter(args, flag) {
  const index = args.indexOf(flag);
  return index >= 0 ? args[index + 1] : undefined;
}

function probe(command, args, env) {
  const result = spawnSync(command, [...args, "--version"], {
    env: { ...process.env, ...env },
    encoding: "utf8",
    timeout: 30_000,
    windowsHide: true,
  });
  return {
    ok: result.status === 0,
    detail: (result.stderr || result.stdout || result.error?.message || "")
      .trim()
      .slice(0, 500),
  };
}

function realServerSpec() {
  const python = process.env.ATWINTOLOGY_TEST_PYTHON;
  const explicitSource = process.env.ATWINTOLOGY_TEST_SOURCE_DIR;
  const env = {};
  if (python) {
    env.PYTHONPATH = explicitSource || sourceDir;
    return {
      mcp: { command: python, args: ["-m", "atwintology.mcp"] },
      cli: { command: python, args: ["-m", "atwintology"] },
      env,
    };
  }
  if (explicitSource) env.PYTHONPATH = explicitSource;
  return {
    mcp: {
      command: process.env.ATWINTOLOGY_TEST_MCP_COMMAND || "atwintology-mcp",
      args: [],
    },
    cli: {
      command: process.env.ATWINTOLOGY_TEST_CLI_COMMAND || "atwintology",
      args: [],
    },
    env,
  };
}

test("settings use the MCP and CLI defaults with no site dependency", () => {
  const keys = [
    "ATWINTOLOGY_OWNER",
    "ATWINTOLOGY_AGENT_MODEL",
    "ATWINTOLOGY_CLIENT_ID",
    "ATWINTOLOGY_MCP_TOKEN",
    "ATWINTOLOGY_AGENT_TOKEN",
    "ATWINTOLOGY_MCP_COMMAND",
    "ATWINTOLOGY_CLI_COMMAND",
  ];
  const saved = new Map(keys.map((key) => [key, process.env[key]]));
  for (const key of keys) delete process.env[key];
  try {
    const settings = resolveSettings({
      baseUrl: "http://127.0.0.1:8755/api/v1",
      humanToken: "legacy-human-token",
    });
    assert.equal(settings.owner, "frost");
    assert.equal(settings.agentModel, "deepseek-flash");
    assert.equal(settings.clientId, "dsh-web");
    assert.equal(settings.agentToken, "");
    assert.equal(settings.mcpCommand, "atwintology-mcp");
    assert.equal(settings.cliCommand, "atwintology");
    assert.equal(settings.maxContextChars, 5000);
    assert.equal(settings.maxEvents, 40);
    assert.equal(settings.maxTerms, 6);
    assert.equal(settings.timeoutMs, 1800);
    assert.equal(settings.enabled, true);
    assert.equal(settings.capture, true);
    assert.equal("baseUrl" in settings, false);
    assert.equal("humanToken" in settings, false);
  } finally {
    for (const [key, value] of saved) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  }
});

test("MCP client initializes, calls tools, serializes and closes", async (t) => {
  const dir = tempDir("atwintology-dsh-fake");
  const logFile = join(dir, "log.txt");
  const client = new McpStdioClient({
    command: process.execPath,
    args: [fakeServerPath, "--log-file", logFile],
    timeoutMs: 2_000,
  });
  t.after(async () => {
    await client.close();
    await removeDir(dir);
  });

  await client.start();
  assert.equal(client.initialized, true);
  assert.equal(client.protocolVersion, "2025-06-18");

  const structured = await client.callTool("echo", { hello: "world" });
  assert.deepEqual(structured.echo, { hello: "world" });
  assert.equal(structured.mode, "structured");

  const textOnly = await client.callTool("textonly", { a: 1 });
  assert.deepEqual(textOnly, { echo: { a: 1 }, mode: "textonly" });

  await Promise.all([
    client.callTool("echo", { n: 1 }),
    client.callTool("echo", { n: 2 }),
  ]);
  const lines = readLines(logFile);
  assert.equal(lines.length % 2, 0);
  for (let index = 0; index < lines.length; index += 2) {
    assert.match(lines[index], /^start:/);
    assert.match(lines[index + 1], /^end:/);
  }

  await client.close();
  await assert.rejects(() => client.callTool("echo", {}), /closed/);
});

test("MCP client surfaces a tool error and stays usable", async (t) => {
  const client = new McpStdioClient({
    command: process.execPath,
    args: [fakeServerPath],
    timeoutMs: 2_000,
  });
  t.after(() => client.close());

  await assert.rejects(
    () => client.callTool("fail", {}),
    /tool fail failed: boom: refused/,
  );
  const echo = await client.callTool("echo", { ok: true });
  assert.equal(echo.echo.ok, true);
});

test("MCP client enforces the call timeout and stays usable", async (t) => {
  const client = new McpStdioClient({
    command: process.execPath,
    args: [fakeServerPath, "--hang-tool", "hang"],
    timeoutMs: 250,
    startTimeoutMs: 5_000,
  });
  t.after(() => client.close());

  await client.start();
  const started = Date.now();
  await assert.rejects(
    () => client.callTool("hang", {}),
    /tools\/call timed out after 250 ms/,
  );
  const elapsed = Date.now() - started;
  assert.ok(elapsed >= 200, `timeout fired too early: ${elapsed} ms`);
  assert.ok(elapsed < 5_000, `timeout took too long: ${elapsed} ms`);

  const echo = await client.callTool("echo", { after: "timeout" });
  assert.equal(echo.echo.after, "timeout");
});

test("MCP client does not respawn after a failed start", async (t) => {
  const dir = tempDir("atwintology-dsh-count");
  const countFile = join(dir, "count.txt");
  const client = new McpStdioClient({
    command: process.execPath,
    args: [fakeServerPath, "--exit-on-start", "--count-file", countFile],
    timeoutMs: 1_000,
    startTimeoutMs: 5_000,
  });
  t.after(async () => {
    await client.close();
    await removeDir(dir);
  });

  await assert.rejects(() => client.start(), /failed to start|exited/);
  await assert.rejects(() => client.callTool("echo", {}), /failed to start|exited/);
  assert.deepEqual(existsSync(countFile) ? readLines(countFile) : [], ["start"]);
});

test("MCP client reports a clear error for a missing command", async (t) => {
  const dir = tempDir("atwintology-dsh-missing");
  const client = new McpStdioClient({
    command: join(dir, "missing-atwintology-mcp"),
    timeoutMs: 1_000,
    startTimeoutMs: 5_000,
  });
  t.after(async () => {
    await client.close();
    await removeDir(dir);
  });

  await assert.rejects(
    () => client.start(),
    /failed to spawn|failed to start|ENOENT/i,
  );
  await assert.rejects(
    () => client.callTool("echo", {}),
    /failed to spawn|failed to start|ENOENT/i,
  );
});

test("DSH tools map to the MCP argument names", async () => {
  const calls = [];
  const fakeClient = {
    async callTool(name, args) {
      calls.push({ name, args });
      if (name === "atwin_sync") {
        return { events: [], resync_required: false, cursor: 0, latest_cursor: 0 };
      }
      if (name === "atwin_define") return { sense_id: 7, changed: true };
      if (name === "atwin_act") return { id: "act-1", event_seq: 3 };
      if (name === "atwin_lookup") return { found: true };
      return { items: [] };
    },
  };
  const settings = resolveSettings({
    owner: "alice",
    agentModel: "model-x",
    clientId: "client-1",
    agentToken: "token",
  });
  const tools = new Map(createTools(settings, fakeClient).map((tool) => [tool.name, tool]));

  assert.deepEqual([...tools.keys()], [
    "atwintology_look",
    "atwintology_search",
    "atwintology_sync",
    "atwintology_define",
    "atwintology_act",
  ]);

  await tools.get("atwintology_look").execute({ term: "alpha" });
  assert.deepEqual(calls.at(-1), {
    name: "atwin_lookup",
    args: { term: "alpha", scope: "collated" },
  });
  await tools.get("atwintology_look").execute({ term: "alpha", scope: "agent" });
  assert.deepEqual(calls.at(-1), {
    name: "atwin_lookup",
    args: { term: "alpha", scope: "agent", model: "model-x" },
  });

  await tools.get("atwintology_search").execute({ query: "beta", limit: 999 });
  assert.deepEqual(calls.at(-1), {
    name: "atwin_search",
    args: { query: "beta", limit: 50, scope: "collated" },
  });

  const sync = await tools.get("atwintology_sync").execute({});
  assert.deepEqual(sync, { ok: true, context: "No new language events." });

  calls.length = 0;
  const defined = await tools.get("atwintology_define").execute({
    term: "alpha",
    definition: "the first letter",
    mode: "new",
    sense_id: 3,
    note: "test note",
  });
  assert.deepEqual(calls[0], {
    name: "atwin_define",
    args: {
      term: "alpha",
      definition: "the first letter",
      mode: "new",
      source: "agent",
      sense_id: 3,
      note: "test note",
    },
  });
  assert.equal(calls[1].name, "atwin_sync");
  assert.deepEqual(defined, { sense_id: 7, changed: true });

  calls.length = 0;
  const acted = await tools.get("atwintology_act").execute({
    term: "alpha",
    act: "propose",
    text: "proposal",
    reply_to: "act-0",
    request_id: "ask-1",
    target_model: "model-y",
    target_client_id: "client-y",
  });
  assert.deepEqual(calls[0], {
    name: "atwin_act",
    args: {
      term: "alpha",
      act: "propose",
      text: "proposal",
      reply_to: "act-0",
      request_key: "ask-1",
      to: { model: "model-y", client_id: "client-y" },
    },
  });
  assert.equal(calls[1].name, "atwin_sync");
  assert.deepEqual(acted, { id: "act-1", event_seq: 3 });
});

test("post-turn capture uses the CLI for the human lane and MCP for the agent lane", async () => {
  const cliCalls = [];
  const mcpCalls = [];
  const fakeClient = {
    async callTool(name, args) {
      mcpCalls.push({ name, args });
      return { observation_id: 1 };
    },
  };
  const runCli = async (settings, args) => {
    cliCalls.push({ settings, args });
    return "";
  };
  const settings = resolveSettings({
    owner: "alice",
    agentModel: "model-x",
    clientId: "client-1",
    capture: true,
  });
  const humanText = "  exact human text with ünicode\nand a second line  ";
  const assistantText = "  exact assistant text\nwith a second line  ";
  const session = {
    id: "sess-1",
    deriveMessages: () => [
      {
        role: "user",
        source: { kind: "user" },
        id: "u1",
        content: [{ type: "text", text: humanText }],
      },
      {
        role: "assistant",
        id: "a1",
        content: [{ type: "text", text: assistantText }],
      },
    ],
  };
  const timestamp = Date.UTC(2027, 0, 1, 12, 0, 0);
  const observedAt = new Date(timestamp).toISOString();
  const state = createCaptureState();

  await captureTurn(settings, fakeClient, state, "sess-1", session, timestamp, runCli);

  assert.equal(cliCalls.length, 2);
  const [ingestCall, workerCall] = cliCalls;
  assert.deepEqual(workerCall.args, ["worker", "--once"]);
  const args = ingestCall.args;
  assert.equal(args[0], "ingest");
  assert.equal(valueAfter(args, "--owner"), "alice");
  assert.equal(valueAfter(args, "--text"), humanText);
  assert.equal(valueAfter(args, "--author"), "human");
  assert.equal(valueAfter(args, "--name"), "Frost");
  assert.equal(valueAfter(args, "--role"), "user");
  assert.equal(valueAfter(args, "--source"), "chat");
  assert.equal(valueAfter(args, "--conversation"), "sess-1");
  assert.equal(valueAfter(args, "--at"), observedAt);
  assert.equal(valueAfter(args, "--request-key"), "dsh:sess-1:u1:user");
  assert.ok(args.includes("--no-extract"));
  assert.ok(args.includes("--async"));
  assert.ok(args.includes("--json"));

  assert.equal(mcpCalls.length, 1);
  assert.deepEqual(mcpCalls[0], {
    name: "atwin_ingest",
    args: {
      text: assistantText,
      role: "assistant",
      source: "chat",
      conversation_id: "sess-1",
      observed_at: observedAt,
      extract: false,
      metadata: {
        source: "deepseek-harness",
        session_id: "sess-1",
        request_id: "dsh:sess-1:a1:assistant",
      },
    },
  });

  // A repeated turn/end in the same process does not duplicate either side.
  await captureTurn(settings, fakeClient, state, "sess-1", session, timestamp, runCli);
  assert.equal(cliCalls.length, 2);
  assert.equal(mcpCalls.length, 1);
});

test("long human text uses the CLI stdin file path and keeps the exact text", async () => {
  const cliCalls = [];
  const mcpCalls = [];
  const fakeClient = {
    async callTool(name, args) {
      mcpCalls.push({ name, args });
      return { observation_id: 1 };
    },
  };
  const runCli = async (settings, args, stdin) => {
    cliCalls.push({ settings, args, stdin });
    return "";
  };
  const settings = resolveSettings({
    owner: "alice",
    agentModel: "model-x",
    clientId: "client-1",
    capture: true,
  });
  const humanText = `${"x".repeat(20_100)} exact end`;
  const session = {
    id: "sess-long",
    deriveMessages: () => [
      {
        role: "user",
        source: { kind: "user" },
        id: "u-long",
        content: [{ type: "text", text: humanText }],
      },
      {
        role: "assistant",
        id: "a-long",
        content: [{ type: "text", text: "short assistant reply" }],
      },
    ],
  };
  const timestamp = Date.UTC(2027, 0, 1, 12, 0, 0);
  const observedAt = new Date(timestamp).toISOString();

  await captureTurn(
    settings,
    fakeClient,
    createCaptureState(),
    "sess-long",
    session,
    timestamp,
    runCli,
  );

  assert.equal(cliCalls.length, 2);
  const [call, workerCall] = cliCalls;
  assert.deepEqual(workerCall.args, ["worker", "--once"]);
  assert.ok(call.args.includes("--file"));
  assert.equal(valueAfter(call.args, "--file"), "-");
  assert.equal(call.args.includes("--text"), false);
  const observation = JSON.parse(call.stdin);
  assert.equal(observation.text, humanText);
  assert.equal(observation.author_kind, "human");
  assert.equal(observation.author_name, "Frost");
  assert.equal(observation.role, "user");
  assert.equal(observation.source, "chat");
  assert.equal(observation.conversation_id, "sess-long");
  assert.equal(observation.observed_at, observedAt);
  assert.equal(observation.extract, false);
  assert.equal(observation.request_id, "dsh:sess-long:u-long:user");
  assert.equal(observation.metadata.source, "deepseek-harness");
  assert.equal(observation.metadata.session_id, "sess-long");
  assert.equal(observation.metadata.request_id, "dsh:sess-long:u-long:user");
  assert.equal(mcpCalls.length, 1);
});

test("capture is fail-open and retries a failed lane", async () => {
  let cliAttempts = 0;
  let agentAttempts = 0;
  const settings = resolveSettings({
    owner: "alice",
    agentModel: "model-x",
    clientId: "client-1",
    capture: true,
  });
  const state = createCaptureState();
  const session = {
    id: "sess-2",
    deriveMessages: () => [
      {
        role: "user",
        source: { kind: "user" },
        id: "u2",
        content: [{ type: "text", text: "human" }],
      },
      {
        role: "assistant",
        id: "a2",
        content: [{ type: "text", text: "assistant" }],
      },
    ],
  };
  const runCli = async () => {
    cliAttempts += 1;
    throw new Error("cli down");
  };
  const fakeClient = {
    async callTool() {
      agentAttempts += 1;
      throw new Error("mcp down");
    },
  };

  await captureTurn(
    settings,
    fakeClient,
    state,
    "sess-2",
    session,
    Date.UTC(2027, 0, 1, 12, 0, 0),
    runCli,
  );
  assert.equal(cliAttempts, 1);
  assert.equal(agentAttempts, 1);
  assert.equal(state.requests.size, 0);

  await captureTurn(
    settings,
    fakeClient,
    state,
    "sess-2",
    session,
    Date.UTC(2027, 0, 1, 12, 0, 0),
    runCli,
  );
  assert.equal(cliAttempts, 2);
  assert.equal(agentAttempts, 2);
});

test(
  "real atwintology-mcp: initialize, tools/call, and the five DSH tools",
  { timeout: 120_000 },
  async (t) => {
    const spec = realServerSpec();
    const home = tempDir("atwintology-dsh-real");
    let client;
    try {
      const baseEnv = {
        ...process.env,
        ...spec.env,
        ATWINTOLOGY_HOME: home,
        ATWINTOLOGY_TOKEN: "",
      };
      const mcpProbe = probe(spec.mcp.command, spec.mcp.args, baseEnv);
      if (!mcpProbe.ok) {
        t.skip(`real atwintology-mcp is not launchable: ${mcpProbe.detail}`);
        return;
      }
      const cliProbe = probe(spec.cli.command, spec.cli.args, baseEnv);
      if (!cliProbe.ok) {
        t.skip(`real atwintology CLI is not launchable: ${cliProbe.detail}`);
        return;
      }

      const owner = "frost";
      const model = "deepseek-flash";
      const clientId = "dsh-adapter-test";
      const tokenRun = spawnSync(
        spec.cli.command,
        [
          ...spec.cli.args,
          "token",
          "create",
          "--owner",
          owner,
          "--kind",
          "agent",
          "--model",
          model,
          "--label",
          "dsh-adapter-test",
          "--json",
        ],
        {
          env: { ...baseEnv, ATWINTOLOGY_MCP_TOKEN: "" },
          encoding: "utf8",
          timeout: 120_000,
          windowsHide: true,
        },
      );
      assert.equal(
        tokenRun.status,
        0,
        `token create failed: ${tokenRun.stderr || tokenRun.stdout}`,
      );
      const token = JSON.parse(tokenRun.stdout).token;
      assert.match(token, /^atl_a_/);

      client = new McpStdioClient({
        command: spec.mcp.command,
        args: [
          ...spec.mcp.args,
          "--owner",
          owner,
          "--scope",
          "agent",
          "--model",
          model,
          "--write",
          "--client-id",
          clientId,
        ],
        env: { ...baseEnv, ATWINTOLOGY_MCP_TOKEN: token },
        timeoutMs: 20_000,
      });
      await client.start();
      assert.equal(client.initialized, true);
      assert.ok(client.protocolVersion);

      const settings = resolveSettings({
        owner,
        agentModel: model,
        clientId,
        agentToken: token,
        timeoutMs: 20_000,
      });
      const tools = new Map(
        createTools(settings, client).map((tool) => [tool.name, tool]),
      );

      const sync = await tools.get("atwintology_sync").execute({});
      assert.equal(sync.ok, true);

      const defined = await tools.get("atwintology_define").execute({
        term: "rigorous",
        definition: "careful and thorough, with attention to detail",
        mode: "auto",
      });
      assert.notEqual(defined.ok, false);
      assert.equal(typeof defined.sense_id, "number");

      const acted = await tools.get("atwintology_act").execute({
        term: "rigorous",
        act: "propose",
        text: "the agent lane proposes this shared meaning",
        request_id: "dsh-real-act-1",
      });
      assert.notEqual(acted.ok, false);
      assert.ok(acted.id || acted.event_seq !== undefined);

      const actedAgain = await tools.get("atwintology_act").execute({
        term: "rigorous",
        act: "propose",
        text: "the agent lane proposes this shared meaning",
        request_id: "dsh-real-act-1",
      });
      assert.equal(actedAgain.deduplicated, true);

      const looked = await tools.get("atwintology_look").execute({ term: "rigorous" });
      assert.equal(looked.found, true);

      const searched = await tools.get("atwintology_search").execute({
        query: "rigorous",
        limit: 5,
      });
      assert.ok(Array.isArray(searched.items));

      await client.close();
      await assert.rejects(() => client.callTool("atwin_lookup", { term: "x" }), /closed/);
    } finally {
      if (client) await client.close();
      await removeDir(home);
    }
  },
);

test(
  "human turn capture drains through the local CLI worker without the HTTP service",
  { timeout: 120_000 },
  async (t) => {
    const spec = realServerSpec();
    const home = tempDir("atwintology-dsh-human");
    const cliCommand = join(
      dirname(spec.cli.command),
      process.platform === "win32" ? "atwintology.exe" : "atwintology",
    );
    if (!existsSync(cliCommand)) {
      t.skip(`real atwintology CLI is not beside ${spec.cli.command}`);
      return;
    }
    const baseEnv = {
      ...process.env,
      ...spec.env,
      ATWINTOLOGY_HOME: home,
      ATWINTOLOGY_TOKEN: "",
      ATWINTOLOGY_MCP_TOKEN: "",
    };
    const cliProbe = probe(cliCommand, [], baseEnv);
    if (!cliProbe.ok) {
      t.skip(`real atwintology CLI is not launchable: ${cliProbe.detail}`);
      return;
    }
    const mcpProbe = probe(spec.mcp.command, spec.mcp.args, baseEnv);
    if (!mcpProbe.ok) {
      t.skip(`real atwintology-mcp is not launchable: ${mcpProbe.detail}`);
      return;
    }

    const owner = "frost";
    const model = "deepseek-flash";
    const clientId = "dsh-human-test";
    const previous = {
      home: process.env.ATWINTOLOGY_HOME,
      token: process.env.ATWINTOLOGY_TOKEN,
      mcpToken: process.env.ATWINTOLOGY_MCP_TOKEN,
      pythonPath: process.env.PYTHONPATH,
    };
    let client;
    try {
      const tokenRun = spawnSync(
        cliCommand,
        [
          "token",
          "create",
          "--owner",
          owner,
          "--kind",
          "agent",
          "--model",
          model,
          "--label",
          "dsh-human-test",
          "--json",
        ],
        { env: baseEnv, encoding: "utf8", timeout: 120_000, windowsHide: true },
      );
      assert.equal(tokenRun.status, 0, tokenRun.stderr || tokenRun.stdout);
      const token = JSON.parse(tokenRun.stdout).token;
      client = new McpStdioClient({
        command: spec.mcp.command,
        args: [
          ...spec.mcp.args,
          "--owner",
          owner,
          "--scope",
          "agent",
          "--model",
          model,
          "--write",
          "--client-id",
          clientId,
        ],
        env: { ...baseEnv, ATWINTOLOGY_MCP_TOKEN: token },
        timeoutMs: 20_000,
      });
      await client.start();

      // runCliCommand reads process.env, so the human-capture CLI must see the
      // same temporary store as the MCP child.
      process.env.ATWINTOLOGY_HOME = home;
      process.env.ATWINTOLOGY_TOKEN = "";
      process.env.ATWINTOLOGY_MCP_TOKEN = "";
      if (spec.env.PYTHONPATH) process.env.PYTHONPATH = spec.env.PYTHONPATH;

      const settings = resolveSettings({
        owner,
        agentModel: model,
        clientId,
        agentToken: token,
        cliCommand,
        timeoutMs: 20_000,
        capture: true,
      });
      const sessionId = "sess-human";
      const humanText = "the exact human words for the worker";
      const session = {
        id: sessionId,
        deriveMessages: () => [
          {
            role: "user",
            source: { kind: "user" },
            id: "u-human",
            content: [{ type: "text", text: humanText }],
          },
          {
            role: "assistant",
            id: "a-human",
            content: [{ type: "text", text: "assistant ack" }],
          },
        ],
      };

      await captureTurn(
        settings,
        client,
        createCaptureState(),
        sessionId,
        session,
        Date.UTC(2027, 0, 1, 12, 0, 0),
      );

      const searched = spawnSync(
        cliCommand,
        ["search", "human", "--owner", owner, "--scope", "human", "--json"],
        { env: baseEnv, encoding: "utf8", timeout: 120_000, windowsHide: true },
      );
      assert.equal(searched.status, 0, searched.stderr || searched.stdout);
      const found = JSON.parse(searched.stdout);
      assert.ok(
        found.items.some((item) => item.norm === "human"),
        `human observation was not drained into the store: ${searched.stdout}`,
      );
    } finally {
      if (client) await client.close();
      if (previous.home === undefined) delete process.env.ATWINTOLOGY_HOME;
      else process.env.ATWINTOLOGY_HOME = previous.home;
      if (previous.token === undefined) delete process.env.ATWINTOLOGY_TOKEN;
      else process.env.ATWINTOLOGY_TOKEN = previous.token;
      if (previous.mcpToken === undefined) delete process.env.ATWINTOLOGY_MCP_TOKEN;
      else process.env.ATWINTOLOGY_MCP_TOKEN = previous.mcpToken;
      if (previous.pythonPath === undefined) delete process.env.PYTHONPATH;
      else process.env.PYTHONPATH = previous.pythonPath;
      await removeDir(home);
    }
  },
);
