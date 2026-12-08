// Builds a portable Windows x64 app into dist/ (npm run dist)
const { packager } = require('@electron/packager');

packager({
  dir: __dirname,
  name: 'Checklist',
  platform: 'win32',
  arch: 'x64',
  out: 'dist',
  overwrite: true,
  asar: true,
  icon: 'assets/icon.ico',
  ignore: [/^\/dist/, /^\/\.git/, /^\/Start\.vbs$/, /^\/build\.js$/],
}).then(([out]) => console.log('Built:', out))
  .catch(e => { console.error(e); process.exit(1); });
