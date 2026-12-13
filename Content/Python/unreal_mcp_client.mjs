const VERSION = '2025-06-18';

export class UnrealMCPClient {
  constructor(timeout = 300000, port = 8000) {
    this.url = `http://127.0.0.1:${port}/mcp`;
    this.timeout = timeout;
    this.requestId = 0;
    this.headers = {
      'Content-Type': 'application/json',
      Accept: 'application/json, text/event-stream',
      'MCP-Protocol-Version': VERSION,
    };
  }

  async initialize() {
    const response = await this.request('initialize', {
      protocolVersion: VERSION,
      capabilities: {},
      clientInfo: { name: 'belagavi-city-builder', version: '1.0' },
    });
    this.sessionId = response.headers.get('Mcp-Session-Id');
    if (!this.sessionId) throw new Error('Unreal MCP did not return a session ID');
    this.headers['Mcp-Session-Id'] = this.sessionId;
    await this.request('notifications/initialized', {}, true);
    return response.json();
  }

  async request(method, params, notification = false) {
    const body = { jsonrpc: '2.0', method, params };
    if (!notification) body.id = ++this.requestId;
    const response = await fetch(this.url, {
      method: 'POST', headers: this.headers, body: JSON.stringify(body),
      signal: AbortSignal.timeout(this.timeout),
    });
    if (!response.ok) throw new Error(`${method}: HTTP ${response.status}: ${await response.text()}`);
    if (notification) {
      await response.body?.cancel();
      return null;
    }
    if (response.headers.get('content-type')?.startsWith('application/json')) {
      return response;
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) throw new Error(`MCP stream ended without a response to ${method}`);
        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split(/\r?\n\r?\n/);
        buffer = events.pop();
        for (const event of events) {
          const data = event.split(/\r?\n/).filter(line => line.startsWith('data:'))
            .map(line => line.slice(5).trimStart()).join('\n');
          if (!data) continue;
          const result = JSON.parse(data);
          if (result.id !== body.id) continue;
          if (result.error) throw new Error(JSON.stringify(result.error));
          return result.result;
        }
      }
    } finally {
      await reader.cancel();
    }
  }

  async call(name, args = {}) {
    return this.request('tools/call', { name, arguments: args });
  }

  async listTools() {
    const response = await this.request('tools/list', {});
    return (await response.json()).result.tools;
  }
}

if (process.argv[1]?.endsWith('unreal_mcp_client.mjs')) {
  const client = new UnrealMCPClient();
  await client.initialize();
  const result = await client.call(process.argv[2], process.argv[3] ? JSON.parse(process.argv[3]) : {});
  console.log(JSON.stringify(result, null, 2));
}
