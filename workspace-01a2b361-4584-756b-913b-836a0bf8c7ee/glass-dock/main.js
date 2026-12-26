'use strict';
const { app, BrowserWindow, ipcMain, screen, shell } = require('electron');
const fs = require('node:fs');
const path = require('node:path');

let dockWindow;
function placeWindow() {
  if (!dockWindow || dockWindow.isDestroyed()) return;
  const area = screen.getPrimaryDisplay().workArea;
  const width = Math.min(1000, area.width);
  const height = Math.min(500, area.height);
  dockWindow.setBounds({ x: area.x + Math.round((area.width - width) / 2),
    y: area.y + area.height - height, width, height });
}
function createWindow() {
  dockWindow = new BrowserWindow({
    width: 1000, height: 500, frame: false, transparent: true,
    alwaysOnTop: true, skipTaskbar: true, resizable: false,
    show: false, backgroundColor: '#00000000',
    webPreferences: { preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true, nodeIntegration: false, sandbox: true }
  });
  placeWindow();
  dockWindow.setMenuBarVisibility(false);
  dockWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  dockWindow.webContents.on('will-navigate', event => event.preventDefault());
  dockWindow.loadFile('index.html');
  dockWindow.once('ready-to-show', () => dockWindow.show());
}
function builtInTarget(target) {
  const win = process.env.WINDIR || 'C:\\Windows';
  const files = {
    'app:explorer': path.join(win, 'explorer.exe'),
    'app:notes': path.join(win, 'System32', 'notepad.exe'),
    'app:calculator': path.join(win, 'System32', 'calc.exe'),
    'app:terminal': path.join(win, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe'),
    'app:media': path.join(process.env.ProgramFiles || 'C:\\Program Files', 'Windows Media Player', 'wmplayer.exe')
  };
  return files[target];
}
ipcMain.handle('dock:open', async (event, target) => {
  if (!dockWindow || event.sender !== dockWindow.webContents || typeof target !== 'string' || target.length > 4096)
    return { ok: false, error: 'Invalid target.' };
  try {
    if (target === 'app:settings') {
      await shell.openExternal('ms-settings:');
      return { ok: true };
    }
    if (/^https?:\/\//i.test(target)) {
      const url = new URL(target);
      if (!['http:', 'https:'].includes(url.protocol)) throw new Error('Unsupported URL.');
      await shell.openExternal(url.toString());
      return { ok: true };
    }
    const file = builtInTarget(target) || target;
    // Only local absolute Windows paths are accepted; no arbitrary URI schemes or UNC paths.
    if (!/^[a-z]:\\/i.test(file) || !fs.existsSync(file))
      return { ok: false, error: 'File not found. Check the app path or installation.' };
    const error = await shell.openPath(file);
    return error ? { ok: false, error } : { ok: true };
  } catch (error) { return { ok: false, error: error.message || 'Unable to open target.' }; }
});
ipcMain.on('dock:ignore-mouse', (event, ignore) => {
  if (dockWindow && event.sender === dockWindow.webContents && typeof ignore === 'boolean')
    dockWindow.setIgnoreMouseEvents(ignore, { forward: true });
});
ipcMain.on('dock:quit', event => { if (dockWindow && event.sender === dockWindow.webContents) app.quit(); });
app.whenReady().then(() => {
  createWindow();
  screen.on('display-metrics-changed', placeWindow);
  screen.on('display-added', placeWindow);
  screen.on('display-removed', placeWindow);
  app.on('activate', () => { if (BrowserWindow.getAllWindows().length === 0) createWindow(); });
});
app.on('window-all-closed', () => app.quit());
