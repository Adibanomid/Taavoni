// Exercise the actual delegated picker code without loading the rest of the wizard.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
class Element {
    constructor() { this.children = []; this.listeners = {}; this.attributes = {}; this.dataset = {}; this.style = {}; }
    setAttribute(k, v) { this.attributes[k] = v; }
    hasAttribute(k) { return k in this.attributes; }
    addEventListener(k, fn) { this.listeners[k] = fn; }
    replaceChildren() { this.children = []; }
    append(...items) { this.children.push(...items); }
    insertAdjacentElement(_, element) { this.nextElementSibling = element; }
    dispatchEvent() {}
    remove() { this.removed = true; }
    matches() { return true; }
}
const listeners = {};
const document = {
    getElementById: () => null,
    addEventListener: (type, callback) => { listeners[type] = callback; },
    createElement: () => new Element(),
};
class DataTransfer {
    constructor() {
        this.files = [];
        this.items = { add: file => this.files.push(file) };
    }
}
const source = fs.readFileSync(__dirname + '/static/claims_dashboard/js/claim-authoring.js', 'utf8');
const picker = source.slice(source.indexOf('    // Each multiple picker'), source.indexOf('    // Scrolling'));
vm.runInNewContext(picker, { document, DataTransfer, WeakMap, Event: class {} });
const a = { name: 'a.pdf', size: 10, lastModified: 1 };
const b = { name: 'b.png', size: 20, lastModified: 2 };
const c = { name: 'c.jpg', size: 30, lastModified: 3 };
function select(input, files) { input.files = files; listeners.change({ target: input }); }
const input = new Element();
select(input, [a, b]);
select(input, [c]);
assert.deepEqual(Array.from(input.files), [a, b, c], 'a new selection appends');
select(input, [b]);
assert.equal(input.files.length, 3, 'selecting an identical file twice does not duplicate it');
input.nextElementSibling.children[1].children[1].listeners.click();
assert.deepEqual(Array.from(input.files), [a, c], 'remove only the chosen file');
select(input, []);
assert.equal(input.files.length, 2, 'cancelling the picker retains the selection');
const dynamicInput = new Element();
select(dynamicInput, [b]);
assert.deepEqual(Array.from(dynamicInput.files), [b], 'new nested rows work through delegation');
assert.equal(input.files.length, 2, 'each field owns its independent selection');
listeners.reset({ target: { querySelectorAll: () => [input, dynamicInput] } });
select(input, [b]);
assert.deepEqual(Array.from(input.files), [b], 'reset clears pending state');
console.log('Multi-file picker: append, remove, deduplicate, cancel, dynamic fields, isolation and reset passed.');

const retainedInput = new Element();
retainedInput.name = 'claim-attachments';
retainedInput.parentElement = new Element();
document.getElementById = () => ({ textContent: JSON.stringify([
    { field: 'claim-attachments', id: 'retained', name: 'saved.png', url: '/private/file/', is_image: true },
]) });
document.querySelectorAll = () => [retainedInput];
document.createTextNode = text => text;
const retainedCode = source.slice(source.indexOf('    // Files retained by the server'), source.indexOf('    // Scrolling'));
vm.runInNewContext(retainedCode, { document });
const retainedRow = retainedInput.parentElement.children[0];
assert.equal(retainedRow.children[0].src, '/private/file/');
assert.equal(retainedRow.children[1].textContent, 'saved.png');
assert.equal(retainedRow.children[2].children[0].name, 'remove_pending_uploads');
assert.equal(retainedRow.children[2].children[0].value, 'retained');
let opened = null;
const panes = [false, true, true].map((invalid, index) => ({ id: 'pane' + index, querySelector: () => invalid }));
const alarmCode = source.slice(source.indexOf('    // Keep alarm presentation unchanged'), source.lastIndexOf('})();'));
vm.runInNewContext(alarmCode, {
    document: { querySelectorAll: () => panes }, SERVER_ERROR_SELECTOR: '.is-invalid',
    stageTrigger: pane => ({ id: pane.id + '-tab' }), showTab: id => { opened = id; },
});
assert.equal(opened, 'pane1-tab', 'navigate to the first invalid tab');
console.log('Retained upload previews/removal controls and first-error navigation passed.');
