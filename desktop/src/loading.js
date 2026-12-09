'use strict';

const bridge = window.openauteurDesktop;
const logEl = document.getElementById('log');
const statusEl = document.getElementById('status');

function addLine(line) {
  logEl.textContent += `${line}\n`;
  logEl.scrollTop = logEl.scrollHeight;
  const m = /^\[OpenAuteur\]\s*(.+)$/.exec(line);
  if (m) statusEl.textContent = m[1];
}

bridge.history().then((lines) => lines.forEach(addLine));
bridge.onLog(addLine);
bridge.onStatus((text) => {
  statusEl.textContent = text;
});
bridge.onError((text) => {
  document.getElementById('root').classList.add('failed');
  document.getElementById('error').textContent = text;
});
document.getElementById('quit').addEventListener('click', () => bridge.quit());
