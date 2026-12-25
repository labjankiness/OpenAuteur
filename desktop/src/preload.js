// Loading screen bridge: engine log lines, status and errors from the main process. Exposes nothing else.
'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('openauteurDesktop', {
  onLog: (cb) => ipcRenderer.on('oa:log', (_e, line) => cb(line)),
  onStatus: (cb) => ipcRenderer.on('oa:status', (_e, text) => cb(text)),
  onError: (cb) => ipcRenderer.on('oa:error', (_e, text) => cb(text)),
  history: () => ipcRenderer.invoke('oa:log-history'),
  quit: () => ipcRenderer.invoke('oa:quit'),
  installUpdate: (version) => ipcRenderer.invoke('oa:install-update', version),
  showExport: (relativePath) => ipcRenderer.invoke('oa:show-export', relativePath),
});
