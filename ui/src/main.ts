import { app, BrowserWindow, dialog, safeStorage } from 'electron';
import path from 'node:path';
import started from 'electron-squirrel-startup';
import { registerIpcMain } from '@egoist/tipc/main';
import { ApiClient } from './api/api.client';
import { createApiRouter } from './api/api.router';
import { SettingsStore } from './api/settings.store';
import type { WindowAction } from './types/api';

if (started) app.quit();

const store = new SettingsStore(() => app.getPath('userData'), safeStorage);

async function pickFolder(): Promise<string | null> {
    const result = await dialog.showOpenDialog({ properties: ['openDirectory'] });
    return result.canceled ? null : result.filePaths[0];
}

function controlWindow(action: WindowAction) {
    const window = BrowserWindow.getFocusedWindow();
    if (!window) return;
    if (action === 'minimize') window.minimize();
    else if (action === 'close') window.close();
    else if (window.isMaximized()) window.unmaximize();
    else window.maximize();
}

const router = {
    api: createApiRouter(new ApiClient(store), store, pickFolder, controlWindow),
};
registerIpcMain(router);

export type AppRouter = typeof router;

function createWindow() {
    const window = new BrowserWindow({
        title: 'CodeSentinel',
        width: 900,
        height: 600,
        minWidth: 420,
        minHeight: 480,
        autoHideMenuBar: true,
        // No native title bar or window buttons: the page draws its own and marks the drag areas.
        frame: false,
        webPreferences: {
            preload: path.join(__dirname, 'preload.js'),
            contextIsolation: true,
            nodeIntegration: false,
        },
    });
    // The window shows scanned code and LLM text: it never navigates away or opens another page.
    // A reload of the same page must pass: the Vite dev server asks for one after bundling
    // dependencies, and blocking it leaves the window blank.
    window.webContents.on('will-navigate', (event) => {
        if (event.url !== window.webContents.getURL()) event.preventDefault();
    });
    window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));

    if (MAIN_WINDOW_VITE_DEV_SERVER_URL) {
        void window.loadURL(MAIN_WINDOW_VITE_DEV_SERVER_URL);
    } else {
        void window.loadFile(path.join(__dirname, `../renderer/${MAIN_WINDOW_VITE_NAME}/index.html`));
    }
}

void app.whenReady().then(createWindow);
app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit();
});
app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
});
