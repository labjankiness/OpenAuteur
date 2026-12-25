// OpenAuteur desktop app (Electron main process).
// One window: a loading screen while the Python engine starts (first start sets up Python, a few
// minutes), then the editor served by the engine on 127.0.0.1. Closing the window stops the engine.

'use strict';

const { app, BrowserWindow, Menu, dialog, ipcMain, session, shell } = require('electron');
const { execFileSync, spawn } = require('node:child_process');
const http = require('node:http');
const path = require('node:path');
const engine = require('./engine');
const update = require('./update');

let mainWindow = null;
let engineProc = null;
let appUrl = null;
let quitting = false;
const logLines = [];

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (!mainWindow) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  });
  app.whenReady().then(start);
}

function send(channel, payload) {
  if (mainWindow && !mainWindow.isDestroyed() && !appUrl) mainWindow.webContents.send(channel, payload);
}

function log(line) {
  logLines.push(line);
  if (logLines.length > 400) logLines.shift();
  send('oa:log', line);
}

function isAppUrl(url) {
  return Boolean(appUrl) && typeof url === 'string' && url.startsWith(appUrl);
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1600,
    height: 960,
    minWidth: 1100,
    minHeight: 700,
    title: 'OpenAuteur',
    backgroundColor: '#09090b',
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  mainWindow.once('ready-to-show', () => mainWindow.show());
  mainWindow.loadFile(path.join(__dirname, 'loading.html'));

  // Links to other sites open in the user's browser; the window only ever shows OpenAuteur.
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:/.test(url) && !isAppUrl(url)) shell.openExternal(url);
    // "Download MP4" and other media links of the engine: save the file instead of silently doing nothing.
    else if (isAppUrl(url) && engine.isDownloadUrl(url)) mainWindow.webContents.downloadURL(url);
    return { action: 'deny' };
  });
  // Ask where to save (starting in Downloads), and show the file in Finder / Explorer when done.
  mainWindow.webContents.session.on('will-download', (_event, item) => {
    item.setSaveDialogOptions({ defaultPath: path.join(app.getPath('downloads'), item.getFilename()) });
    item.once('done', (_e, state) => {
      if (state === 'completed' && item.getSavePath()) shell.showItemInFolder(item.getSavePath());
    });
  });
  mainWindow.webContents.on('will-navigate', (event, url) => {
    if (isAppUrl(url) || url.startsWith('file:')) return;
    event.preventDefault();
    if (/^https?:/.test(url)) shell.openExternal(url);
  });
  // The editor's beforeunload (unsaved changes) silently cancels Quit in Electron, which made ⌘Q do nothing.
  // Ask instead, and quit when the user agrees.
  mainWindow.webContents.on('will-prevent-unload', (event) => {
    const choice = dialog.showMessageBoxSync(mainWindow, {
      type: 'question',
      buttons: ['Quit', 'Cancel'],
      defaultId: 1,
      cancelId: 1,
      title: 'Unsaved changes',
      message: 'This project has unsaved changes.',
      detail: 'Quit OpenAuteur anyway? A render that is running stops too.',
    });
    if (choice === 0) event.preventDefault(); // preventDefault here lets the window close
    else quitting = false;
  });
  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

function setupPermissions() {
  // The microphone (voice input) is allowed for the editor only; everything else is denied.
  const allowed = new Set(['media', 'clipboard-sanitized-write', 'fullscreen']);
  session.defaultSession.setPermissionRequestHandler((_wc, permission, callback, details) => {
    callback(allowed.has(permission) && isAppUrl(details.requestingUrl));
  });
  session.defaultSession.setPermissionCheckHandler((_wc, permission, origin) => allowed.has(permission) && isAppUrl(origin));
}

function setupMenu() {
  const template = [
    ...(process.platform === 'darwin' ? [{ role: 'appMenu' }] : []),
    { label: 'File', submenu: [{ role: 'quit', label: 'Quit OpenAuteur' }] },
    { role: 'editMenu' },
    {
      label: 'View',
      submenu: [
        { role: 'reload' },
        { role: 'toggleDevTools' },
        { type: 'separator' },
        { role: 'resetZoom' },
        { role: 'zoomIn' },
        { role: 'zoomOut' },
        { type: 'separator' },
        { role: 'togglefullscreen' },
      ],
    },
    {
      label: 'Help',
      submenu: [
        { label: 'OpenAuteur on GitHub', click: () => shell.openExternal('https://github.com/labjankiness/OpenAuteur') },
        { label: 'Open data folder', click: () => shell.openPath(app.getPath('userData')) },
        { label: 'Show engine log', click: showLog },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function showLog() {
  dialog.showMessageBox(mainWindow, {
    type: 'info',
    title: 'Engine log',
    message: 'Last messages from the OpenAuteur engine',
    detail: logLines.slice(-40).join('\n') || '(nothing yet)',
  });
}

function healthy(url) {
  return new Promise((resolve) => {
    const req = http.get(`${url}/api/health`, { timeout: 2000 }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on('error', () => resolve(false));
    req.on('timeout', () => {
      req.destroy();
      resolve(false);
    });
  });
}

async function answerQuestion(line) {
  const { response } = await dialog.showMessageBox(mainWindow, {
    type: 'question',
    buttons: ['Yes', 'No'],
    defaultId: 0,
    cancelId: 1,
    title: 'OpenAuteur setup',
    message: engine.questionText(line),
  });
  if (engineProc && engineProc.stdin.writable) engineProc.stdin.write(response === 0 ? 'y\n' : 'n\n');
}

function startEngine(port) {
  const cmd = engine.engineCommand({
    packaged: app.isPackaged,
    resourcesPath: process.resourcesPath,
    repoRoot: engine.repoRootFrom(path.resolve(__dirname, '..')),
    userData: app.getPath('userData'),
    port,
  });
  log(`[desktop] starting the engine on port ${port}`);
  // detached on macOS/Linux: the engine leads its own process group, so quitting can end everything it started.
  engineProc = spawn(cmd.command, cmd.args, { cwd: cmd.cwd, env: cmd.env, windowsHide: true, detached: process.platform !== 'win32' });
  const onLine = (line) => {
    log(line);
    if (engine.isQuestion(line)) answerQuestion(line);
  };
  const out = engine.lineSplitter(onLine);
  const err = engine.lineSplitter(onLine);
  engineProc.stdout.setEncoding('utf8').on('data', (c) => out.push(c));
  engineProc.stderr.setEncoding('utf8').on('data', (c) => err.push(c));
  engineProc.on('error', (e) => fail(`The engine could not start: ${e.message}`));
  engineProc.on('exit', (code) => {
    out.flush();
    err.flush();
    engineProc = null;
    if (!quitting) fail(`The OpenAuteur engine stopped (exit code ${code}).`);
  });
}

function fail(message) {
  log(`[desktop] ${message}`);
  if (appUrl && mainWindow) {
    dialog.showErrorBox('OpenAuteur', `${message}\n\nLast messages:\n${logLines.slice(-15).join('\n')}`);
    app.quit();
    return;
  }
  send('oa:error', message);
}

async function waitAndOpen(url) {
  send('oa:status', 'Starting OpenAuteur…');
  while (engineProc && !quitting) {
    if (await healthy(url)) {
      appUrl = url;
      log(`[desktop] ready at ${url}`);
      if (mainWindow) await mainWindow.loadURL(url);
      return;
    }
    await new Promise((r) => setTimeout(r, 700));
  }
}

function stopEngine() {
  if (!engineProc) return;
  const pid = engineProc.pid;
  if (process.platform === 'win32') {
    // The engine starts the backend (and maybe Ollama/ComfyUI); end the whole tree it owns. Synchronous:
    // a background taskkill dies with the app before it finishes and leaves the backend running.
    try {
      execFileSync('taskkill', ['/PID', String(pid), '/T', '/F'], { stdio: 'ignore', timeout: 15000, windowsHide: true });
    } catch {
      /* already gone */
    }
  } else {
    log(`[desktop] stopping the engine: ${engine.killProcessGroup(pid)}`);
  }
  engineProc = null;
}

async function start() {
  setupPermissions();
  setupMenu();
  createWindow();
  ipcMain.handle('oa:quit', () => app.quit());
  ipcMain.handle('oa:install-update', (event, version) => {
    // Only the editor page served by our own engine may ask, and only for a verified installer in <userData>/updates.
    if (!isAppUrl(event.senderFrame && event.senderFrame.url)) return { ok: false, error: 'Not allowed.' };
    const checked = update.checkInstaller(app.getPath('userData'), version);
    if (!checked.ok) return checked;
    try {
      spawn(checked.file, update.INSTALLER_ARGS, { detached: true, stdio: 'ignore' }).unref();
    } catch (e) {
      return { ok: false, error: `Could not start the installer: ${e.message}` };
    }
    setTimeout(() => app.quit(), 500);
    return { ok: true };
  });
  ipcMain.handle('oa:log-history', () => logLines.slice());
  // "Show in Finder / Explorer" for an exported file: only the editor may ask, only inside the projects folder.
  ipcMain.handle('oa:show-export', (event, relativePath) => {
    if (!isAppUrl(event.senderFrame && event.senderFrame.url)) return { ok: false, error: 'Not allowed.' };
    const file = engine.mediaFile(engine.userDataEnv(app.getPath('userData')).OPENAUTEUR_MEDIA_ROOT, relativePath);
    if (!file) return { ok: false, error: 'File not found.' };
    shell.showItemInFolder(file);
    return { ok: true };
  });
  try {
    const port = await engine.choosePort();
    startEngine(port);
    await waitAndOpen(`http://${engine.HOST}:${port}`);
  } catch (e) {
    fail(e.message);
  }
}

app.on('before-quit', () => {
  quitting = true;
  stopEngine();
});
app.on('window-all-closed', () => app.quit());
