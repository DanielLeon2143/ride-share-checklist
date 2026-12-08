# Ride Share Checklist

A compact, frameless Windows checklist app for ride-share / rental vehicle inspections (Lyft, Turo, Wingz lists built in).

- Tabs, items that flow into columns, drag to reorder, always-on-top pin, dark/light theme
- **Voice inspection**: say an item and its box gets marked — Windows' built-in speech engine, or an optional Whisper (GPU) download for better accuracy

## Run

```
cd electron
npm install
npm start          # or double-click Start.vbs
npm run dist       # portable build in electron/dist/Checklist-win32-x64
```

Data is stored in `%APPDATA%\ChecklistTool\data.json`.

`checklist.pyw` in the root is the original Python/tkinter version (legacy).
