const test = require('node:test');
const assert = require('node:assert');

test('placeholder: the server module loads its dependencies', () => {
  assert.ok(require.resolve('express'));
});
