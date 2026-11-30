const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const handlers = {};
const window = {};
const document = { body: {}, querySelectorAll: () => [], addEventListener: (name, fn) => { handlers[name] = fn; } };
vm.runInNewContext(fs.readFileSync(__dirname + '/static/claims_dashboard/js/numbers.js', 'utf8'), {
    window, document, MutationObserver: class { observe() {} },
});
const money = window.TaavoniNumbers.money;
assert.equal(money('۱۲۳۴۵۶۷۸۹'), '123,456,789');
assert.equal(money('١٢٣٤٥٦٧'), '1,234,567');
assert.equal(money('۱۲۳٬۴۵۶'), '123,456');
assert.equal(money('999999999999999999'), '999,999,999,999,999,999');
assert.equal(money('-1234567'), '-1,234,567');
assert.equal(money(''), '');
assert.equal(money('bad123'), 'bad123');
assert.equal(money('12.50'), '12.50');
const input = { value: '12345', selectionStart: 3, matches: () => true,
    setSelectionRange(start) { this.cursor = start; } };
document.activeElement = input;
handlers.input({ target: input });
assert.equal(input.value, '12,345');
assert.equal(input.cursor, 4);
console.log('Money inputs: Persian/Arabic digits, grouping, precision, sign, invalid values and caret passed.');
