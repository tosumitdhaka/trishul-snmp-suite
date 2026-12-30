// Validate one JSON object at a time while passing the original bytes to
// Blob storage. A large retention/export must not become a second full JS
// object graph. JSON.parse handles JSON syntax, nesting, and escape validity;
// this small framer only finds each outer object boundary across chunks.
export function checkedTrapExport(body: ReadableStream<Uint8Array>): ReadableStream<Uint8Array> {
  let state: 'start' | 'first' | 'next' | 'row' | 'separator' | 'end' = 'start';
  let depth = 0, quoted = false, escaped = false;
  let parts: string[] = [];
  const decoder = new TextDecoder('utf-8', { fatal: true });
  const invalid = () => { throw new Error('Invalid trap export'); };
  function read(chunk: string) {
    let start = state === 'row' ? 0 : -1;
    for (let i = 0; i < chunk.length; i++) {
      const c = chunk[i];
      if (state === 'row') {
        if (quoted) {
          if (escaped) escaped = false;
          else if (c === '\\') escaped = true;
          else if (c === '"') quoted = false;
        } else if (c === '"') quoted = true;
        else if (c === '{') depth++;
        else if (c === '}' && --depth === 0) {
          parts.push(chunk.slice(start, i + 1));
          JSON.parse(parts.join(''));
          parts = [];
          start = -1;
          state = 'separator';
        }
      } else if (' \r\t\n'.includes(c)) continue;
      else if (state === 'start' && c === '[') state = 'first';
      else if ((state === 'first' || state === 'next') && c === '{') {
        state = 'row'; start = i; depth = 1;
      } else if ((state === 'first' || state === 'separator') && c === ']') state = 'end';
      else if (state === 'separator' && c === ',') state = 'next';
      else invalid();
    }
    if (start !== -1) parts.push(chunk.slice(start));
  }
  return body.pipeThrough(new TransformStream<Uint8Array, Uint8Array>({
    transform(chunk, controller) {
      read(decoder.decode(chunk, { stream: true }));
      controller.enqueue(chunk);
    },
    flush() {
      read(decoder.decode());
      if (state !== 'end') invalid();
    },
  }));
}
