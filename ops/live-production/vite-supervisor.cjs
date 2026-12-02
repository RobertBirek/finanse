'use strict';
const fs = require('node:fs');
const crypto = require('node:crypto');
const { spawn } = require('node:child_process');

let child;
let stopping = false;
function dependenciesMatch() {
  try {
    const manifest = fs.readFileSync('package.json');
    const lock = fs.readFileSync('package-lock.json');
    const digest = crypto.createHash('sha256').update(lock).digest('hex');
    return manifest.equals(fs.readFileSync('/opt/finanse-live-package.json')) &&
      lock.equals(fs.readFileSync('/opt/finanse-live-package-lock.json')) &&
      digest === fs.readFileSync('node_modules/.finanse-package-lock.sha256', 'utf8').trim();
  } catch { return false; }
}
function stop(code) {
  if (stopping) return;
  stopping = true;
  if (child) {
    child.once('exit', () => process.exit(code));
    child.kill('SIGTERM');
  } else process.exit(code);
}
function validate() {
  if (!dependenciesMatch()) {
    console.error('Frontend dependencies changed; rebuild the reviewed Vite image and use its matching dependency volume');
    stop(1);
  }
}
validate();
const watcher = fs.watch('.', { persistent: false }, (_event, file) => {
  if (!file || file === 'package.json' || file === 'package-lock.json') validate();
});
watcher.on('error', () => stop(1));
validate();
child = spawn('./node_modules/.bin/vite', ['--configLoader', 'runner', '--host', '0.0.0.0'], { stdio: 'inherit' });
child.once('error', () => process.exit(1));
child.once('exit', (code, signal) => { if (!stopping) process.exit(signal ? 1 : (code ?? 1)); });
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => stop(0));
