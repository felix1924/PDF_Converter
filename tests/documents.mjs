import assert from 'node:assert/strict';
import {isLocalServer, selectionFor} from '../dist/documents.js';

const book = {pages: 6, documents: [
  {id: 'D001', start: 1, end: 2}, {id: 'D002', start: 3, end: 5}, {id: 'D003', start: 6, end: 6}
]};
assert.equal(selectionFor(book, [], '').count, 0);
assert.deepEqual(selectionFor(book, new Set(['D001']), 'd002，D001, 2–4,6'), {
  ids: ['D001', 'D002'], pages: '2–4,6', count: 6
});
for (const bad of ['d006', '7', '4-2', '-1', '1,', '0', '1.5', '1–7']) {
  assert.throws(() => selectionFor(book, [], bad));
}
assert.throws(() => selectionFor(book, ['D004'], '1'));
assert.ok(isLocalServer('http://127.0.0.1:8787'));
assert.ok(isLocalServer('http://localhost'));
for (const bad of ['https://example.org', 'http://localhost.example.org', 'http://127.0.0.1@other']) {
  assert.equal(isLocalServer(bad), false);
}
console.log('Document selection tests passed.');
