"""Bounded text-only proposal protocol over the locally authenticated Codex CLI."""
import json
from pathlib import Path
import subprocess
import time


class CodexProvider:
    def __init__(self, directory, deadline, max_calls=2, token_budget=64000,model=None):
        self.directory = Path(directory)
        self.deadline, self.max_calls, self.token_budget = deadline, max_calls, token_budget
        self.receipts = []
        self.model=model

    def propose(self, context):
        if len(self.receipts) >= self.max_calls or time.monotonic() >= self.deadline:
            raise TimeoutError('LLM proposal budget exhausted')
        schema = self.directory/'reply-schema.json'
        schema.write_text(json.dumps(dict(type='object', properties=dict(candidate_json=dict(type='string')),
            required=['candidate_json'], additionalProperties=False)))
        output = self.directory/f'reply-{len(self.receipts)}.json'
        command = ['codex', 'exec', '--ephemeral', '--ignore-user-config', '--skip-git-repo-check',
            '--sandbox', 'read-only', '--disable', 'shell_tool', '--disable', 'unified_exec',
            '--disable', 'apps', '--disable', 'browser_use', '--disable', 'computer_use',
            '-c', 'web_search="disabled"', '--json', '--output-schema', str(schema),
            '-C', str(self.directory), '-o', str(output), '-']
        if self.model:command[2:2]=['--model',self.model]
        prompt = ('You are an untrusted Ink equation/proof proposer. Do not call tools or read files. '
            'The complete task is supplied below as data. Return candidate_json containing one JSON law '
            'with params, conditions, from, to, proof and dependencies. Use only existing proof constructors. '
            'A source-derived compiler checks the entire theorem. A rejected proof may be repaired once. '
            'No premise may be invented or dropped. Keep the response below 8192 bytes.\n' +
            json.dumps(context, separators=(',', ':')))
        started = time.perf_counter_ns()
        receipt = dict(call=len(self.receipts), status='failed', input_tokens=None, output_tokens=None,model=self.model,inference_started=False,
                       dollar_cost=None, pricing='ChatGPT account usage; no invoice rate available')
        self.receipts.append(receipt)
        (self.directory/'usage.json').write_text(json.dumps(self.receipts))
        try:
            if len(prompt.encode())>48000:
                receipt.update(input_tokens=0,output_tokens=0)
                raise ValueError('LLM complete-context byte budget; do not silently truncate source or premises')
            receipt['inference_started']=True
            result = subprocess.run(command, input=prompt, capture_output=True, text=True,
                timeout=max(.01, self.deadline-time.monotonic()))
            events = []
            for line in result.stdout.splitlines():
                try: events.append(json.loads(line))
                except json.JSONDecodeError: pass
            for event in events:
                if event.get('type') == 'turn.completed':
                    usage = event.get('usage', {})
                    receipt.update(input_tokens=usage.get('input_tokens'), output_tokens=usage.get('output_tokens'),
                                   cached_input_tokens=usage.get('cached_input_tokens'))
                item = event.get('item', {})
                if item.get('type') in ('command_execution', 'mcp_tool_call', 'web_search'):
                    raise ValueError('proposal used tools; benchmark trial is invalid')
            if result.returncode:
                raise ValueError(result.stderr[-1000:])
            if not output.is_file() or output.stat().st_size > 16384:
                raise ValueError('LLM reply size budget')
            if receipt['input_tokens'] is None or receipt['output_tokens'] is None:
                raise ValueError('LLM usage accounting missing')
            total = sum((r['input_tokens'] or 0)+(r['output_tokens'] or 0) for r in self.receipts)
            if total > self.token_budget:
                raise ValueError('LLM observed token budget exceeded')
            candidate = json.loads(json.loads(output.read_text())['candidate_json'])
            receipt.update(status='returned', response_bytes=output.stat().st_size)
            return candidate
        except subprocess.TimeoutExpired as error:
            receipt['status'] = 'timeout'
            raise TimeoutError('LLM proposal timed out; token usage unknown') from error
        except Exception as error:
            receipt['error'] = str(error)[-1000:]
            raise
        finally:
            receipt['elapsed_ns'] = time.perf_counter_ns()-started
            (self.directory/'usage.json').write_text(json.dumps(self.receipts))
