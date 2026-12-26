'use strict';
const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('dockBridge', Object.freeze({
  open: target => ipcRenderer.invoke('dock:open', target),
  setIgnoreMouse: ignore => ipcRenderer.send('dock:ignore-mouse', ignore),
  quit: () => ipcRenderer.send('dock:quit')
}));
