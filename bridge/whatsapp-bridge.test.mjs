// Fake-leg tests for the Baileys bridge builders (importing
// whatsapp-bridge.mjs is main-guarded: no listener, no socket).
// Run: node --test bridge/whatsapp-bridge.test.mjs
import assert from 'node:assert';
import test from 'node:test';

import { buildListMessage, splitTextOverflow }
  from './whatsapp-bridge.mjs';

const flat12 = Array.from({ length: 12 }, (_, i) =>
  [String(i + 1), `cmd${i + 1}`]);

// Striker F3: list form + buttons_overflow === 'text' must
// honour text overflow like native does — first page (pageSize
// rows) tappable, the rest as "• label — /cmd" description
// lines, exactly one page — instead of paginating every page
// while the Python planner/journal plan one page + text lines.
// sendButtonPages (send + media follow-up) and the edit path
// both build the list through splitTextOverflow.
test('list text overflow: one page, overflow as lines', () => {
  const split = splitTextOverflow('pick', flat12, 10);
  assert.equal(split.page.length, 10);
  assert.equal(split.body,
    'pick\n• 11 — ```/cmd11```\n• 12 — ```/cmd12```');
  const list = buildListMessage(split.body, split.page,
    'Actions 1/1');
  assert.equal(list.title, 'Actions 1/1');
  assert.equal(list.description, split.body);
  assert.equal(list.sections.length, 1);
  assert.equal(list.sections[0].rows.length, 10);
  assert.equal(list.sections[0].rows[0].rowId, 'cmd1');
  assert.equal(list.sections[0].rows[9].rowId, 'cmd10');
});

test('list text overflow honours a finer page size', () => {
  const split = splitTextOverflow('pick', flat12.slice(0, 6), 4);
  assert.deepEqual(split.page, flat12.slice(0, 4));
  assert.equal(split.body,
    'pick\n• 5 — ```/cmd5```\n• 6 — ```/cmd6```');
});

test('list text overflow: fits one page / empty body', () => {
  const fits = splitTextOverflow('pick', flat12.slice(0, 3), 10);
  assert.equal(fits.page.length, 3);
  assert.equal(fits.body, 'pick');
  const bare = splitTextOverflow('', flat12, 10);
  assert.equal(bare.body,
    '• 11 — ```/cmd11```\n• 12 — ```/cmd12```');
});
