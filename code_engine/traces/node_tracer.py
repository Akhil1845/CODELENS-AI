"""Real Node.js inspector-based execution tracer for JavaScript and TypeScript."""

from __future__ import annotations

from code_engine.traces.python_tracer import TRACE_MARKER


def build_node_trace_runner(
    target_path: str, *, is_typescript: bool = False, max_steps: int = 500
) -> str:
    """Return a Node.js script using Worker + `inspector.connectToMainThread()` for real line traces."""
    return f"""const {{ Worker }} = require('worker_threads');
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const mod = require('module');

const TARGET = {target_path!r};
const IS_TS = {'true' if is_typescript else 'false'};
const MAX_STEPS = {max_steps};
const MARKER = {TRACE_MARKER!r};
const targetName = path.basename(TARGET);

let source = fs.readFileSync(TARGET, 'utf8');
if (IS_TS) {{
  if (typeof mod.stripTypeScriptTypes === 'function') {{
    source = mod.stripTypeScriptTypes(source, {{ mode: 'strip' }});
  }} else {{
    process.stderr.write('TypeScript tracing requires Node.js >= 22.13 with stripTypeScriptTypes.\\n');
    process.stdout.write(MARKER + JSON.stringify({{
      exit_code: 1, stdout: '', stderr: 'TypeScript type stripping unsupported in this Node runtime.', steps: []
    }}) + '\\n');
    process.exit(1);
  }}
}}

const workerCode = `
const {{ parentPort, workerData }} = require('worker_threads');
const inspector = require('inspector');
const sess = new inspector.Session();
sess.connectToMainThread();

const steps = [];
const maxSteps = workerData.maxSteps;
let targetScriptId = null;
let finished = false;

function serializeVal(val) {{
  if (!val) return {{ kind: 'scalar', type: 'undefined', value: null }};
  if (val.type === 'number' || val.type === 'boolean' || val.type === 'string') {{
    return {{ kind: 'scalar', type: val.type, value: val.value }};
  }}
  if (val.type === 'undefined' || val.subtype === 'null') {{
    return {{ kind: 'scalar', type: val.subtype || 'undefined', value: null }};
  }}
  if (val.subtype === 'array') {{
    return {{ kind: 'array', type: 'Array', repr: val.description || 'Array' }};
  }}
  return {{ kind: 'object', type: val.className || val.type, repr: val.description || String(val.type) }};
}}

sess.on('Debugger.paused', (message) => {{
  if (finished || steps.length >= maxSteps) {{
    sess.post('Debugger.resume');
    return;
  }}
  const frames = message.params.callFrames || [];
  const top = frames[0];
  if (!top || !top.location) {{
    sess.post('Debugger.resume');
    return;
  }}
  if (targetScriptId === null) {{
    targetScriptId = top.location.scriptId;
  }}
  if (top.location.scriptId !== targetScriptId) {{
    sess.post('Debugger.stepOut');
    return;
  }}
  const locals = {{}};
  const localScope = (top.scopeChain || []).find(s => s.type === 'local');
  if (localScope && localScope.object && localScope.object.objectId) {{
    sess.post('Runtime.getProperties', {{
      objectId: localScope.object.objectId,
      ownProperties: true,
    }}, (err, res) => {{
      if (!err && res && Array.isArray(res.result)) {{
        for (const prop of res.result.slice(0, 25)) {{
          if (prop.name && !prop.name.startsWith('__') && prop.value && prop.value.type !== 'function') {{
            locals[prop.name] = serializeVal(prop.value);
          }}
        }}
      }}
      steps.push({{
        step: steps.length + 1,
        event: 'line',
        line: top.location.lineNumber + 1,
        function: top.functionName || '<module>',
        locals,
        call_stack: frames.filter(f => f.location && f.location.scriptId === targetScriptId).slice(0, 12).map(f => ({{
          function: f.functionName || '<module>',
          line: f.location.lineNumber + 1,
        }})),
      }});
      sess.post('Debugger.stepInto');
    }});
    return;
  }}
  steps.push({{
    step: steps.length + 1,
    event: 'line',
    line: top.location.lineNumber + 1,
    function: top.functionName || '<module>',
    locals,
    call_stack: frames.filter(f => f.location && f.location.scriptId === targetScriptId).slice(0, 12).map(f => ({{
      function: f.functionName || '<module>',
      line: f.location.lineNumber + 1,
    }})),
  }});
  sess.post('Debugger.stepInto');
}});

sess.post('Debugger.enable', () => {{
  parentPort.postMessage({{ type: 'ready' }});
}});

parentPort.on('message', (msg) => {{
  if (msg && msg.type === 'done') {{
    finished = true;
    parentPort.postMessage({{ type: 'steps', steps }});
  }}
}});
`;

const allStdout = [];
const allStderr = [];
let exitCode = 0;

const origStdoutWrite = process.stdout.write.bind(process.stdout);
const origStderrWrite = process.stderr.write.bind(process.stderr);
process.stdout.write = (chunk) => {{ allStdout.push(String(chunk)); return true; }};
process.stderr.write = (chunk) => {{ allStderr.push(String(chunk)); return true; }};

const worker = new Worker(workerCode, {{
  eval: true,
  workerData: {{ targetName, maxSteps: MAX_STEPS }},
}});

worker.on('message', (msg) => {{
  if (msg && msg.type === 'ready') {{
    try {{
      const script = new vm.Script('debugger; ' + source, {{ filename: targetName }});
      script.runInThisContext();
    }} catch (err) {{
      exitCode = 1;
      allStderr.push(String(err && err.stack ? err.stack : err));
    }}
    worker.postMessage({{ type: 'done' }});
  }} else if (msg && msg.type === 'steps') {{
    const enrichedSteps = msg.steps.map(s => ({{
      ...s,
      stdout_delta: '',
      stderr_delta: '',
    }}));
    process.stdout.write = origStdoutWrite;
    process.stderr.write = origStderrWrite;
    origStdoutWrite(MARKER + JSON.stringify({{
      exit_code: exitCode,
      stdout: allStdout.join(''),
      stderr: allStderr.join(''),
      steps: enrichedSteps,
    }}) + '\\n');
    worker.terminate().then(() => process.exit(exitCode));
  }}
}});
"""
