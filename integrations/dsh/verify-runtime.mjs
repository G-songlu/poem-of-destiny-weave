import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import vm from 'node:vm';

const [archive, skillHome, agentsHome, dossierId, expectedNames, command, ...args] = process.argv.slice(2);
const name = 'mingding-dlc-studio';
const load = packageName => import(pathToFileURL(
  path.join(archive, 'dsh', 'node_modules', '@deepseek-ai', packageName, 'lib', 'index.js')
).href);
const { FileSystemSkillProvider } = await load('dsh-skill-filesystem');
const { renderSkillContent } = await load('dsh-skill');
const { Config, createMcpToolDefinition, probeServer } = await load('dsh-mcp-client');
const { createToolResultMessage } = await load('dsh-llm');

async function verifySidebarReceipt(context) {
  // Emit the production URL without starting or contacting that port.
  const previewArgs = [...args];
  previewArgs[previewArgs.indexOf('--port') + 1] = '18473';
  const rawName = 'md_open_page';
  const toolName = `mcp__${name}__${rawName}`;
  const refId = 'official_worldbook:uid:22';
  const inputs = [{ dossierId }, { dossierId, branchId: 'main', refId, stage: 'free' },
    { pageView: 'build_compare', left: refId, right: 'dossier:' + dossierId + ':main' },
    { source_ref: refId }, { page_view: 'workshop', tab: 'lorebook' }, { page_view: 'era_legacy', chronicle_id: '演练' }];
  const frames = [
    { id: 1, method: 'initialize', params: { protocolVersion: '2025-11-25', clientInfo: { name: 'DSH fixture', version: '1' } } },
    { method: 'notifications/initialized', params: {} },
    ...inputs.map((request, index) => ({ id: index + 2, method: 'tools/call', params: { name: rawName, arguments: request } })),
  ];
  const result = spawnSync(command, previewArgs, {
    input: frames.map(frame => JSON.stringify({ jsonrpc: '2.0', ...frame })).join('\n') + '\n',
    encoding: 'utf8', timeout: 8000, windowsHide: true,
  });
  assert.equal(result.status, 0, result.stderr);
  const replies = result.stdout.trim().split(/\r?\n/).map(line => JSON.parse(line));

  let plugin;
  let projection;
  const adapter = readFileSync(new URL('sidebar/client.js', import.meta.url), 'utf8');
  vm.runInNewContext(adapter, { URL, window: { __ModuleLoader__: { load: entry => { plugin = entry.factory(); } } } });
  plugin.apply({
    effect: setup => setup(),
    sidebarRight: { mounted: { subscribe: () => () => {}, getSnapshot: () => undefined } },
    uiConversation: { events: { register: definition => { projection = definition; } } },
  });
  for (const [index, request] of inputs.entries()) {
    const receipt = replies.find(frame => frame.id === index + 2).result;
    assert.equal(receipt.isError, false);
    if (request.refId || request.source_ref) {
      assert.equal(receipt.structuredContent.kind, 'source');
      assert.equal(new URL(receipt.structuredContent.viewURL).searchParams.get('sourceRef'), refId);
    }
    const tool = createMcpToolDefinition(context, {
      name: toolName, rawName, description: 'Isolated Studio page', inputSchema: { type: 'object' },
      call: async () => receipt,
    });
    const value = await tool.execute(request, {});
    const callId = `fixture-${index + 1}`;
    const message = createToolResultMessage({ callId, content: tool.output.render(request, value), isError: false });
    const call = { type: 'tool/call', seq: 1, time: 1050,
      data: { turn: 1, callId, name: toolName, arguments: JSON.stringify(request) } };
    const settled = { type: 'tool/result', seq: 2, time: 1100, surfaceOp: 'append', data: { turn: 1, message } };
    const start = { ...projection.match(call), event: call };
    const finish = { ...projection.match(settled), event: settled };
    assert.equal(start.id, finish.id);
    const state = projection.update({ state: projection.start({}, start) }, finish);
    assert.equal(state.page?.url, receipt.structuredContent.viewURL);
  }
}

const stop = new AbortController();
const context = { get() {}, logger: { warn: message => { throw Error(message); } } };
const provider = new FileSystemSkillProvider(
  context,
  { invalidate() {}, signal: stop.signal },
  { dshHome: skillHome, agentsHome, watch: false }
);

try {
  const options = { cwd: process.cwd(), signal: stop.signal };
  const catalog = await provider.list(options);
  assert.ok(Array.isArray(catalog));
  const skill = catalog.find(entry => entry.name === name);
  assert.equal(skill?.source, 'user-dsh');
  assert.equal(skill.invocation.userInvocable, true);
  assert.equal(skill.invocation.modelInvocable, true);
  const definition = await provider.get(skill, options);
  assert.match(renderSkillContent(definition), /<skill_content name="mingding-dlc-studio">/);

  const report = await probeServer(context, Config({ transport: 'stdio', serverName: name, command, args }));
  assert.equal(report.ok, true, report.error);
  assert.equal(report.toolNames.length, 25);
  assert.deepEqual([...report.toolNames].sort(), JSON.parse(expectedNames).sort());
  for (const leaf of ['SKILL.md', 'agents/openai.yaml', ...['characters-and-lineage', 'combat-and-reports',
    'events-and-expansions', 'protagonist', 'workshop-and-lorebook-sim'].map(topic => 'references/' + topic + '.md')]) {
    assert.ok(readFileSync(path.join(skillHome, 'skills', name, leaf)).length > 0, leaf);
  }
  const missing = await probeServer(context, Config({
    transport: 'stdio', serverName: name, command: path.join(agentsHome, 'missing-python.exe'), args: []
  }));
  assert.equal(missing.ok, false);
  assert.equal(missing.stage, 'connect');

  await verifySidebarReceipt(context);

  console.log(JSON.stringify({
    skillScope: skill.source,
    userInvocable: skill.invocation.userInvocable,
    modelInvocable: skill.invocation.modelInvocable,
    toolCount: report.toolNames.length,
    missingExecutableStage: missing.stage,
    sidebarReceiptUsesNativeToolMessage: true,
    actualSourceRefReceipt: true,
  }));
} finally {
  await provider.dispose();
}
