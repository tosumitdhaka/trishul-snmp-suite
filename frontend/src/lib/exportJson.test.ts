import { describe, expect, it } from 'vitest';
import { checkedTrapExport } from './exportJson';

function stream(text: string) {
  const bytes = new TextEncoder().encode(text);
  return new ReadableStream<Uint8Array>({ start(controller) {
    for (let i = 0; i < bytes.length; i += 3) controller.enqueue(bytes.slice(i, i + 3));
    controller.close();
  } });
}
describe('streaming trap export validation', () => {
  it('preserves original bytes with nesting, escapes and split Unicode', async () => {
    for (const raw of [' [ ] ', JSON.stringify([{ note: '🟢: }{"', nested: [{ field: 'value' }] }, {}], null, 2)]) {
      expect(await new Response(checkedTrapExport(stream(raw))).text()).toBe(raw);
    }
  });
  it.each(['[{}', '[{}]oops', '[{},]', '[1]', '[{oops}]', '[{"a":[1}]', '[] []'])('rejects malformed export: %s', async raw => {
    await expect(new Response(checkedTrapExport(stream(raw))).text()).rejects.toThrow();
  });
});
