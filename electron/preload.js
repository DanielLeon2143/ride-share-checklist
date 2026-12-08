const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('api', {
  load: () => ipcRenderer.invoke('data:load'),
  save: (d) => ipcRenderer.send('data:save', d),
  dataFile: () => ipcRenderer.invoke('data:file'),
  openDataFolder: () => ipcRenderer.send('data:open'),

  minimize: () => ipcRenderer.send('win:minimize'),
  close: () => ipcRenderer.send('win:close'),
  setTop: (on) => ipcRenderer.invoke('win:set-top', on),
  setOpacity: (v) => ipcRenderer.send('win:opacity', v),

  speechStart: (opts) => ipcRenderer.send('speech:start', opts),
  speechStop: () => ipcRenderer.send('speech:stop'),
  onSpeech: (cb) => ipcRenderer.on('speech:line', (_e, line) => cb(line)),

  whisperStatus: () => ipcRenderer.invoke('whisper:status'),
  whisperInstall: () => ipcRenderer.send('whisper:install'),
  whisperRemove: () => ipcRenderer.invoke('whisper:remove'),
  onWhisperProgress: (cb) => ipcRenderer.on('whisper:progress', (_e, st) => cb(st)),
  mics: () => ipcRenderer.invoke('whisper:mics'),
});
