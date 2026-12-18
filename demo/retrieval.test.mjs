import test from 'node:test';import assert from 'node:assert/strict';import {retrieve} from './retrieval.mjs';
test('remote days',()=>assert.match(retrieve('remote work days')[0].excerpt,/3 days/));
test('expense deadline',()=>assert.match(retrieve('expense report deadline')[0].excerpt,/30 days/));
test('stipend',()=>assert.match(retrieve('home office stipend')[0].excerpt,/\$200/));
test('out of domain',()=>assert.deepEqual(retrieve('MRI safety protocol'),[]));
test('empty',()=>assert.deepEqual(retrieve(''),[]));
test('foreign work',()=>assert.match(retrieve('work outside my country')[0].excerpt,/HR approval/));