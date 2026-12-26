# Stilldock

A framework-free dock interface, with an optional Electron wrapper. No Python, accounts, ads, or runtime web libraries.

## Preview immediately

Open `index.html` in a browser. Hover over icons, drag to reorder them, and right-click the dock to add or remove apps or toggle auto-hide. When auto-hide is enabled, move the pointer to the lower edge to reveal the dock. The on-screen background is a preview; only the transparent dock appears in Electron.

Your pins and auto-hide preference are stored in browser localStorage. Some embedded/sandboxed previews block localStorage or opening new tabs; in that case, open the downloaded HTML file directly in a normal browser. Storage for a browser's file URL and for Electron are separate.

Custom targets can be HTTP(S) URLs or absolute Windows paths such as `C:\Apps\Example.exe`. The optional icon is an HTTPS image URL. Browser security prevents an ordinary HTML page from launching local applications; local paths work only when run in Electron. External icon URLs contact the image host. The default Design icon opens Adobe's web page; the other native Windows shortcuts are wired in `main.js`. Media Player is optional on Windows and may not be installed.

**Dots are session indicators:** a dot appears after clicking an icon. They do not detect actual running processes, and reset when the page restarts. The dock does not currently focus existing windows or monitor processes. In preview mode a local-app click is simulated.

## Optional: build a Windows portable EXE later

This step does require Node.js and terminal commands; it is not required for the HTML preview. On Windows, install Node.js LTS, then open a terminal in this folder and run:

```powershell
npm install
npm start
npm run dist
```

Find the portable `.exe` in the generated `dist` folder. Windows SmartScreen may warn about an unsigned build. Electron bundles Chromium and Node: the interface is framework-free, but the resulting desktop application is **not** guaranteed to use less than 50 MB RAM, and an Electron executable is not ultra-small. The project is Electron-ready, not a prebuilt EXE or a complete Tauri project.

The Electron window is transparent, frameless, always-on-top, and absent from the taskbar; right-click it to quit. Transparent areas forward mouse movement and allow clicks through. It is positioned above the primary display's work area. Windows display scaling, auto-hidden system taskbars, and unusual multi-monitor arrangements should be tested on the target PC. In Electron, local app opening uses a minimal isolated preload bridge, validates URL schemes and local absolute paths, and does not expose Node to the page.

The CSS backdrop blur affects content rendered behind the dock within the page. Electron transparency alone does not guarantee true blur of the Windows desktop underneath; that would require a native Windows backdrop integration.
