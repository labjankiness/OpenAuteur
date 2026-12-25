'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const engine = require('../src/engine');

test('packaged app runs the engine exe with all user data outside the install folder', () => {
  const cmd = engine.engineCommand({
    packaged: true,
    resourcesPath: path.join('C:', 'Apps', 'OpenAuteur', 'resources'),
    repoRoot: 'unused',
    userData: path.join('C:', 'Users', 'u', 'AppData', 'Roaming', 'OpenAuteur'),
    port: 8000,
    platform: 'win32',
    env: { PATH: 'x' },
  });
  assert.equal(path.basename(cmd.command), 'OpenAuteur-engine.exe');
  assert.equal(path.basename(path.dirname(cmd.command)), 'engine'); // unpacked: no extraction to %TEMP%
  assert.equal(cmd.env.OPENAUTEUR_APP_ROOT, cmd.cwd);
  assert.deepEqual(cmd.args, ['--no-browser', '--backend-port', '8000']);
  for (const key of ['OPENAUTEUR_VENV', 'OPENAUTEUR_SETTINGS', 'OPENAUTEUR_MEDIA_ROOT', 'OPENAUTEUR_GGUF_DIR']) {
    assert.ok(cmd.env[key].includes('Roaming'), key);
  }
  assert.equal(cmd.env.PATH, 'x');
  assert.equal(cmd.env.PYTHONUNBUFFERED, '1');
  // ComfyUI installs side by side with the exe: <install folder>/ComfyUI, next to resources/
  assert.equal(cmd.env.OPENAUTEUR_COMFYUI_DEFAULT_DIR, path.join('C:', 'Apps', 'OpenAuteur', 'ComfyUI'));
});

test('development runs launch.py from the repository with the developer settings', () => {
  const cmd = engine.engineCommand({
    packaged: false, resourcesPath: '', repoRoot: '/repo', userData: '/ud', port: 8003, platform: 'linux', env: {},
  });
  assert.equal(cmd.command, 'python3');
  assert.deepEqual(cmd.args.slice(1), ['--root', '/repo', '--built', '--no-browser', '--backend-port', '8003']);
  assert.equal(cmd.env.OPENAUTEUR_SETTINGS, undefined);
});

test('yes/no questions from the first-start setup are recognised', () => {
  const q = '[OpenAuteur] Python 3.10-3.13 was not found. Install Python 3.12 now with winget (about 30 MB)? [Y/n] ';
  assert.ok(engine.isQuestion(q));
  assert.equal(engine.questionText(q), 'Python 3.10-3.13 was not found. Install Python 3.12 now with winget (about 30 MB)?');
  assert.ok(!engine.isQuestion('[OpenAuteur] starting backend...'));
});

test('output is split into lines and a prompt without a newline is delivered', () => {
  const lines = [];
  const s = engine.lineSplitter((l) => lines.push(l));
  s.push('[OpenAuteur] one\r\n[Open');
  s.push('Auteur] two\n\nInstall? [Y/n] ');
  assert.deepEqual(lines, ['[OpenAuteur] one', '[OpenAuteur] two', 'Install? [Y/n] ']);
  s.push('tail without newline');
  s.flush();
  assert.equal(lines.at(-1), 'tail without newline');
});

test('port 8000 is preferred, else the next free one', async () => {
  assert.equal(await engine.choosePort(async () => true), 8000);
  assert.equal(await engine.choosePort(async (p) => p >= 8002), 8002);
  await assert.rejects(engine.choosePort(async () => false), /No free port/);
});

test('readEdition reads edition.txt next to the exe and defaults to the main build', () => {
  const fs = require('node:fs');
  const os = require('node:os');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'oa-edition-'));
  const { readEdition } = require('../src/engine');
  assert.equal(readEdition(dir), '');
  fs.writeFileSync(path.join(dir, 'edition.txt'), 'AMD\n');
  assert.equal(readEdition(dir), 'amd');
});

test('in-app update: only a verified installer in the updates folder can be run', () => {
  const fs = require('node:fs');
  const os = require('node:os');
  const crypto = require('node:crypto');
  const update = require('../src/update');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'oa-upd-'));
  assert.equal(update.installerPath(dir, '../evil'), null);
  assert.equal(update.installerPath(dir, '1.2.3'), path.join(dir, 'updates', 'OpenAuteur-Setup-1.2.3.exe'));
  assert.equal(update.checkInstaller(dir, '1.2.3').ok, false);
  fs.mkdirSync(path.join(dir, 'updates'));
  const file = update.installerPath(dir, '1.2.3');
  fs.writeFileSync(file, 'installer');
  fs.writeFileSync(`${file}.sha256`, `${crypto.createHash('sha256').update('installer').digest('hex')}\n`);
  assert.equal(update.checkInstaller(dir, '1.2.3').ok, true);
  fs.writeFileSync(file, 'tampered');
  assert.match(update.checkInstaller(dir, '1.2.3').error, /checksum/);
});

test('macOS keeps ComfyUI out of the app bundle', () => {
  const cmd = engine.engineCommand({ packaged: true, resourcesPath: '/Applications/OpenAuteur.app/Contents/Resources', userData: '/Users/me/Library/Application Support/OpenAuteur', port: 8000, platform: 'darwin', env: {}, home: '/Users/me' });
  assert.equal(cmd.env.OPENAUTEUR_COMFYUI_DEFAULT_DIR, path.join('/Users/me', 'OpenAuteur', 'ComfyUI'));
  assert.ok(cmd.command.endsWith(path.join('engine', 'OpenAuteur-engine')));
});

test('Linux keeps ComfyUI out of the read-only AppImage', () => {
  const cmd = engine.engineCommand({ packaged: true, resourcesPath: '/tmp/.mount_OpenAu/resources', userData: '/home/me/.config/OpenAuteur', port: 8000, platform: 'linux', env: {}, home: '/home/me' });
  assert.equal(cmd.env.OPENAUTEUR_COMFYUI_DEFAULT_DIR, path.join('/home/me', 'OpenAuteur', 'ComfyUI'));
});

test('quitting ends the whole engine process group, then forces it', () => {
  const calls = [];
  let t = 0;
  const kill = (pid, sig) => {
    calls.push([pid, sig]);
    if (sig === 0 && calls.length > 3) throw new Error('ESRCH');
  };
  assert.equal(engine.killProcessGroup(42, { kill, sleep: () => { t += 100; }, now: () => t }), 'terminated');
  assert.deepEqual(calls[0], [-42, 'SIGTERM']);
  const stubborn = [];
  t = 0;
  assert.equal(engine.killProcessGroup(7, { kill: (p, s) => stubborn.push([p, s]), graceMs: 300, sleep: () => { t += 100; }, now: () => t }), 'killed');
  assert.deepEqual(stubborn.at(-1), [-7, 'SIGKILL']);
  assert.equal(engine.killProcessGroup(9, { kill: () => { throw new Error('ESRCH'); } }), 'gone');
});

test('media links of the engine are downloads, pages are not', () => {
  assert.equal(engine.isDownloadUrl('http://127.0.0.1:8000/media/p1/exports/final_ab12.mp4'), true);
  assert.equal(engine.isDownloadUrl('http://127.0.0.1:8000/media/p1/thumb.PNG?x=1'), true);
  assert.equal(engine.isDownloadUrl('http://127.0.0.1:8000/'), false);
  assert.equal(engine.isDownloadUrl('not a url'), false);
});

test('Show in folder only reveals files inside the projects folder', () => {
  const root = path.join(path.sep, 'data', 'projects');
  const yes = () => true;
  assert.equal(engine.mediaFile(root, 'p1/exports/a.mp4', yes), path.join(root, 'p1', 'exports', 'a.mp4'));
  assert.equal(engine.mediaFile(root, '../settings.json', yes), null);
  assert.equal(engine.mediaFile(root, path.join(path.sep, 'etc', 'passwd'), yes), null);
  assert.equal(engine.mediaFile(root, 'p1/missing.mp4', () => false), null);
  assert.equal(engine.mediaFile(root, 42, yes), null);
});
