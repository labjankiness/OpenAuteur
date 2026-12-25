// How the desktop app starts OpenAuteur's Python engine. No Electron imports, so it is unit-tested with
// `node --test` (desktop/test/engine.test.js).
//
// Packaged app: resources/app holds the staged app (backend, shared, frontend/dist, launch.py) and
// engine/OpenAuteur-engine.exe (installer/bootstrap.py frozen by PyInstaller: finds/installs Python, sets up the
// venv, then runs launch.py --built). User data lives in Electron's userData folder, so updates, which
// replace the install folder, never touch projects, settings, the Python environment or downloaded models.
//
// Development (`npm start` in desktop/): runs launch.py from the repository with the developer's
// backend venv and settings, exactly like `python launch.py --built`.

'use strict';

const fs = require('node:fs');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');

const HOST = '127.0.0.1';
const DEFAULT_PORT = 8000;

/** Environment variables that move every writable path into the user's data folder. */
function userDataEnv(userData) {
  return {
    OPENAUTEUR_VENV: path.join(userData, 'python-env'),
    OPENAUTEUR_SETTINGS: path.join(userData, 'settings.json'),
    OPENAUTEUR_MEDIA_ROOT: path.join(userData, 'projects'),
    OPENAUTEUR_GGUF_DIR: path.join(userData, 'gguf_models'),
    OPENAUTEUR_UPDATES_DIR: path.join(userData, 'updates'),
  };
}

/** "amd" when the AMD-beta installer wrote edition.txt next to the exe, otherwise "" (the main build). */
function readEdition(installDir) {
  try {
    return fs.readFileSync(path.join(installDir, 'edition.txt'), 'utf8').trim().toLowerCase();
  } catch {
    return '';
  }
}

/**
 * The command that starts the engine.
 * @returns {{command: string, args: string[], cwd: string, env: Record<string, string>}}
 */
function engineCommand({ packaged, resourcesPath, repoRoot, userData, port, platform = process.platform, env = process.env, home = os.homedir() }) {
  const common = ['--no-browser', '--backend-port', String(port)];
  const baseEnv = { ...env, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' };
  if (packaged) {
    const appRoot = path.join(resourcesPath, 'app');
    // Shipped unpacked (engine/ + its DLLs) so nothing is extracted to %TEMP% at start (antivirus blocks that).
    const exe = path.join(appRoot, 'engine', platform === 'win32' ? 'OpenAuteur-engine.exe' : 'OpenAuteur-engine');
    return {
      command: exe,
      args: common,
      cwd: appRoot,
      env: {
        ...baseEnv,
        ...userDataEnv(userData),
        OPENAUTEUR_APP_ROOT: appRoot,
        // Windows: ComfyUI installs side by side with the exe (<install folder>/ComfyUI; resources/ sits next to the
        // exe). macOS/Linux: never inside OpenAuteur.app or the read-only AppImage, so ~/OpenAuteur/ComfyUI.
        OPENAUTEUR_COMFYUI_DEFAULT_DIR:
          platform === 'win32' ? path.join(path.dirname(resourcesPath), 'ComfyUI') : path.join(home, 'OpenAuteur', 'ComfyUI'),
        OPENAUTEUR_EDITION: readEdition(path.dirname(resourcesPath)),
      },
    };
  }
  const python = env.OPENAUTEUR_PYTHON || (platform === 'win32' ? 'python' : 'python3');
  return {
    command: python,
    args: [path.join(repoRoot, 'launch.py'), '--root', repoRoot, '--built', ...common],
    cwd: repoRoot,
    env: baseEnv,
  };
}

/** Whether a line from the engine is a yes/no question waiting on stdin (bootstrap.ask). */
function isQuestion(line) {
  return /\[Y\/n\]\s*$/.test(line);
}

/** The question text without the "[OpenAuteur]" tag and the "[Y/n]" suffix. */
function questionText(line) {
  return line.replace(/^\[OpenAuteur\]\s*/, '').replace(/\s*\[Y\/n\]\s*$/, '');
}

function portFree(port, host = HOST) {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.once('error', () => resolve(false));
    server.once('listening', () => server.close(() => resolve(true)));
    server.listen(port, host);
  });
}

/** 8000 when it is free (the address MCP clients are told about), else the next free port up to 8099. */
async function choosePort(isFree = portFree) {
  for (let port = DEFAULT_PORT; port < DEFAULT_PORT + 100; port += 1) {
    if (await isFree(port)) return port;
  }
  throw new Error('No free port between 8000 and 8099.');
}

/** Split streamed output into complete lines, keeping the unfinished tail (prompts have no newline). */
function lineSplitter(onLine) {
  let buffer = '';
  return {
    push(chunk) {
      buffer += chunk;
      const parts = buffer.split(/\r?\n/);
      buffer = parts.pop() ?? '';
      for (const part of parts) if (part.trim()) onLine(part);
      if (isQuestion(buffer)) {
        onLine(buffer);
        buffer = '';
      }
    },
    flush() {
      if (buffer.trim()) onLine(buffer);
      buffer = '';
    },
  };
}

function repoRootFrom(desktopDir) {
  const root = path.resolve(desktopDir, '..');
  return fs.existsSync(path.join(root, 'launch.py')) ? root : desktopDir;
}

/**
 * macOS/Linux: end the engine's whole process group (the engine was spawned detached, so it leads a group that
 * holds launch.py, the backend, ComfyUI and the audio worker). SIGTERM first, then SIGKILL after `graceMs` (the engine itself stays a zombie until Node reaps it, so this usually waits the full grace).
 * Synchronous, so it finishes before the app exits. Killing only the engine left the rest running (fans on).
 */
function killProcessGroup(pid, { kill = process.kill, graceMs = 2500, sleep = sleepSync, now = Date.now } = {}) {
  const alive = () => {
    try {
      kill(-pid, 0);
      return true;
    } catch {
      return false;
    }
  };
  try {
    kill(-pid, 'SIGTERM');
  } catch {
    return 'gone';
  }
  const deadline = now() + graceMs;
  while (now() < deadline) {
    if (!alive()) return 'terminated';
    sleep(100);
  }
  try {
    kill(-pid, 'SIGKILL');
  } catch {
    /* already gone */
  }
  return 'killed';
}

function sleepSync(ms) {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
}

/** Engine URLs that are files to save (exported videos, images, audio), not pages to open. */
function isDownloadUrl(url) {
  try {
    const { pathname } = new URL(url);
    return /\.(mp4|mov|webm|mkv|png|jpe?g|wav|mp3|m4a|srt|vtt)$/i.test(pathname);
  } catch {
    return false;
  }
}

/** Absolute path of a file inside the projects folder, or null (outside it, missing, or not a string). */
function mediaFile(mediaRoot, relativePath, exists = fs.existsSync) {
  if (typeof relativePath !== 'string' || !relativePath) return null;
  const root = path.resolve(mediaRoot);
  const file = path.resolve(root, relativePath);
  if (file !== root && !file.startsWith(root + path.sep)) return null;
  return exists(file) ? file : null;
}

module.exports = {
  isDownloadUrl, mediaFile, killProcessGroup, readEdition, HOST, DEFAULT_PORT, userDataEnv, engineCommand, isQuestion, questionText, choosePort, portFree, lineSplitter, repoRootFrom };
