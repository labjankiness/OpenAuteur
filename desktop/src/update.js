// In-app update helpers (no Electron imports, so they are unit-tested with `node --test`).
//
// The backend downloads OpenAuteur-Setup-<version>.exe into <userData>/updates and writes <name>.sha256 after
// checking it against the release's checksum file. The main process re-checks the file against that sidecar
// right before running it, and only ever runs a file with that exact name in that exact folder.
'use strict';

const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const VERSION = /^\d+\.\d+\.\d+$/;

/** <userData>/updates/OpenAuteur-Setup-<version>.exe, or null if the version isn't a plain x.y.z. */
function installerPath(userData, version) {
  if (typeof version !== 'string' || !VERSION.test(version)) return null;
  return path.join(userData, 'updates', `OpenAuteur-Setup-${version}.exe`);
}

function sha256File(file) {
  const hash = crypto.createHash('sha256');
  const fd = fs.openSync(file, 'r');
  try {
    const buf = Buffer.alloc(1 << 20);
    for (let n = fs.readSync(fd, buf, 0, buf.length, null); n > 0; n = fs.readSync(fd, buf, 0, buf.length, null)) {
      hash.update(buf.subarray(0, n));
    }
  } finally {
    fs.closeSync(fd);
  }
  return hash.digest('hex');
}

/** Returns {ok, file} when the installer exists and matches its sidecar, else {ok:false, error}. */
function checkInstaller(userData, version) {
  const file = installerPath(userData, version);
  if (!file) return { ok: false, error: 'Unexpected version.' };
  try {
    const expected = fs.readFileSync(`${file}.sha256`, 'utf8').trim().toLowerCase();
    if (!/^[0-9a-f]{64}$/.test(expected)) return { ok: false, error: 'Missing checksum.' };
    if (sha256File(file) !== expected) return { ok: false, error: 'The downloaded installer does not match its checksum.' };
    return { ok: true, file };
  } catch {
    return { ok: false, error: 'The downloaded installer was not found.' };
  }
}

/** Inno Setup flags: progress window, no cancel, close the running app, start the new one afterwards. */
const INSTALLER_ARGS = ['/SILENT', '/NOCANCEL', '/CLOSEAPPLICATIONS', '/RELAUNCH=1'];

module.exports = { installerPath, sha256File, checkInstaller, INSTALLER_ARGS };
