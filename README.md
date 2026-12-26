# Mouse-To-Key Mapping

A lightweight Windows tray utility that turns four mouse buttons into independently configurable keyboard keys. Map the left button, right button, XBUTTON1, and XBUTTON2 to any key from `A`–`Z` or `Space`, toggle mapping globally with `F1`, and keep the configuration in a portable JSON file.

## Introduction

Mouse-To-Key Mapping is a native Windows desktop utility written in Python using only the standard library and Win32 APIs. When mapping is enabled, it intercepts the four supported mouse buttons with a low-level mouse hook and injects the configured keyboard events with `SendInput`. The original mouse events are swallowed, so applications such as Microsoft Edge do not receive both a click and a keyboard event.

The program runs in the system tray, provides a Chinese-language settings window, and stores its configuration next to the executable. A single-file `Mouse-To-Key Mapping.exe` build is included for use without a Python installation.

## Features

- Independently map four mouse buttons: left, right, side button 1 (`XBUTTON1`), and side button 2 (`XBUTTON2`).
- Bind each button to any of 27 targets: `A`–`Z` or `Space`.
- Toggle mapping globally with `F1` without keeping the settings window focused.
- Intercept native mouse button events while mapping is ON and inject keyboard Key Down / Key Up events.
- Restore native mouse behavior when mapping is OFF or when the program exits.
- Reference-counted shared targets: multiple mouse buttons may be bound to the same key without duplicate releases or stuck keys.
- Safe hot-update: saving a new mapping while mapping is ON releases held injected keys before applying the new configuration.
- Persistent JSON configuration with atomic writes, validation, and automatic recovery from missing or corrupted files.
- System tray icon, status HUD, context menu, single-instance behavior, and a compact Chinese settings window.
- Microsoft Edge compatible without browser extensions.
- Portable single-file executable; no installer, registry entries, services, or startup entries are created.

## How It Works

1. A low-level mouse hook (`WH_MOUSE_LL`) receives mouse events before they reach the target window.
2. When mapping is ON and one of the four supported buttons is pressed or released, the hook looks up the current target key from the live mapping table and injects a matching keyboard Key Down or Key Up through `SendInput`. The mouse message is then swallowed by the hook.
3. A low-level keyboard hook (`WH_KEYBOARD_LL`) handles the global `F1` toggle, including key-repeat rejection and debouncing.
4. Injected events are ignored by the hook to avoid recursive handling. Mouse input over the application's own settings window is passed through so the UI remains usable while mapping is ON.
5. Each target key is tracked with a reference count. The first mouse button that uses a target sends Key Down; only the last button released from that target sends Key Up.
6. Before applying a saved mapping while mapping is ON, the hook thread safely releases all currently held target keys, clears key state, and then switches to the new mapping.
7. `config.json` is written atomically (temporary file, flush, `os.replace`). If a config is missing it is created with defaults; if it is invalid or unreadable, it is backed up as `config.json.bad`, defaults are restored, and the user is notified.

## Requirements

- Windows 10 or Windows 11, 64-bit.
- Prebuilt executable: no Python installation required.
- Running from source: Python 3.10 or newer.
- Building the executable: Python with `pyinstaller` and `pillow` installed.

## Installation

### Option 1: Run the prebuilt executable

1. Open the [latest release](https://github.com/TANG123456-zh/Mouse-To-Key-Mapping/releases/latest).
2. Download `Mouse-To-Key.Mapping.exe` from **Assets** and double-click it. GitHub replaces spaces in release asset names with dots; you can rename the downloaded file back to `Mouse-To-Key Mapping.exe` if you prefer. Alternatively, download `Mouse-To-Key-Mapping-v2.0.0-win64.zip`, extract it, and run `Mouse-To-Key Mapping.exe` from the extracted folder.
3. Put the executable in a writable folder you own. No installation or Python installation is required.
4. `config.json` and the `logs\` directory are created next to the executable at runtime.

> The executable is not code-signed, so Windows SmartScreen may ask for confirmation on first launch. Only run a copy downloaded from this repository's Releases page.

### Option 2: Run from source

```powershell
python src\momo_plugin.py
```

The source version has no third-party runtime dependencies.

### Build the executable

```powershell
python -m pip install pyinstaller pillow
python tools\build.py
```

The build script regenerates icons, runs PyInstaller with `--onefile --windowed`, and writes `Mouse-To-Key Mapping.exe` to the repository root. To create a desktop shortcut on Windows:

```powershell
powershell -ExecutionPolicy Bypass -File tools\create_shortcut.ps1
```

## Usage

1. Launch `Mouse-To-Key Mapping.exe`. The program starts with mapping **OFF** so the mouse behaves normally.
2. The Chinese settings window opens and shows:
   - the program name and current mapping state (`ON` / `OFF`);
   - an `F1` shortcut hint;
   - one row for each mouse button with its current key and a dropdown selector;
   - **Save Configuration** (保存配置), **Restore Defaults** (恢复默认配置), and **Exit** (退出程序) buttons.
3. Press `F1` anywhere to toggle mapping ON or OFF.
4. Select a key from each dropdown and click **Save Configuration** to write `config.json` and apply the mapping immediately. Dropdown edits are not applied until saved.
5. Use **Restore Defaults** to reset the mapping to the built-in defaults and apply them immediately.
6. Closing the settings window hides it to the system tray. Double-click the tray icon or use the tray menu to reopen it. Use the Exit button or tray menu to stop the program and release held keys.

### Default mapping

| Mouse button | Default key |
| --- | --- |
| Left button | `Space` |
| Right button | `Z` |
| Side button 1 (`XBUTTON1` / Mouse Button 4) | `X` |
| Side button 2 (`XBUTTON2` / Mouse Button 5) | `C` |

While mapping is ON, the native mouse button events are intercepted and only the configured keyboard events are emitted. Cursor movement and the scroll wheel are unaffected. While mapping is OFF, all four mouse buttons behave normally.

### Tray and lifecycle behavior

- The tray icon indicates the current state (green for ON, gray for OFF).
- Closing the settings window does not terminate the background hook.
- Launching the executable again brings the existing instance's settings window to the front instead of starting a second resident instance.
- Exiting normally releases all injected keys, removes the hooks, and removes the tray icon. `F1` and the mouse return to native Windows behavior.
- Prefer exiting through the settings window or tray menu. Force-terminating the process with Task Manager may skip key-up cleanup; pressing the affected physical key once will reset it.

## Configuration

The configuration file is `config.json`, stored beside the executable or beside the source entry point. It is excluded from version control because it contains local user mappings.

```json
{
  "version": 2,
  "mappings": {
    "L": "Space",
    "R": "Z",
    "X1": "X",
    "X2": "C"
  }
}
```

- `L`: left mouse button.
- `R`: right mouse button.
- `X1`: side button 1 (`XBUTTON1`).
- `X2`: side button 2 (`XBUTTON2`).
- Each value must be `A`–`Z` or `Space`. `Space` is normalized to `Space` on save; letters are normalized to uppercase.
- The file is read on every startup and saved by the settings UI. Settings persist across program restarts and computer restarts.
- If the file is missing, it is created automatically with the default mapping.
- If the file is corrupted, has an invalid structure, or contains an unsupported key, the original is backed up as `config.json.bad`, the default configuration is restored, and a message box explains the problem.
- If the file cannot be read due to permissions, the program falls back to the default mapping and notifies the user.
- Manual edits should be made while the program is exited. External edits are not hot-reloaded while the program is running.

## Project Structure

```text
Mouse-To-Key Mapping Plugin/
├── Mouse-To-Key Mapping.exe     Prebuilt single-file executable
├── README.md                    English documentation
├── README.zh-CN.md              Chinese documentation
├── .gitignore                   Git ignore rules
├── config.json                  Local runtime configuration (not tracked)
├── logs/                        Runtime logs (not tracked)
├── assets/
│   ├── app.ico                  Application icon
│   ├── on.ico                   Green tray icon for mapping ON
│   ├── off.ico                  Gray tray icon for mapping OFF
│   └── icon_preview.png         Icon preview image
├── src/
│   ├── momo_plugin.py           Main program: Win32 hooks, mapping, tray, HUD, settings window
│   └── config_store.py          Configuration validation, persistence, and recovery
├── tools/
│   ├── build.py                 Build script for the PyInstaller executable
│   ├── make_icons.py            Icon generator (requires Pillow at build time)
│   └── create_shortcut.ps1      Desktop shortcut creation helper
└── tests/
    ├── win_input.py             Test input injection helper
    ├── input_probe.py           Window message probe used by tests
    ├── test_e2e.py              End-to-end input tests (source or --exe)
    ├── test_config_store.py     Unit tests for configuration handling
    ├── test_v2_features.py      End-to-end tests for UI, persistence, conflicts, hot-update, Edge
    ├── test_shell_integration.py Shortcut, single-instance, tray, and exit integration tests
    ├── test_edge.py             Microsoft Edge compatibility test
    ├── edge_test_page.html      Test page for Edge compatibility
    └── visual_capture.py        Visual capture helper for HUD/status states
```

## Technology Stack

- **Language:** Python 3 (standard library only at runtime).
- **Windows integration:** `ctypes` bindings to Win32 APIs, including `SetWindowsHookExW` with `WH_MOUSE_LL` / `WH_KEYBOARD_LL`, `CallNextHookEx`, `SendInput`, and `Shell_NotifyIcon`.
- **Packaging:** PyInstaller (`--onefile --windowed`).
- **Build-time image generation:** Pillow for `assets/*.ico` and `assets/icon_preview.png`.
- **Compatibility:** Microsoft Edge (no extension required) and other standard Windows applications.

## Testing

The repository includes the test suite used during development. Run these commands from the repository root on Windows:

```powershell
# Logic self-test (no hooks installed)
python src\momo_plugin.py --self-test

# Configuration unit tests
python tests\test_config_store.py

# 2.0 feature end-to-end tests
python tests\test_v2_features.py
python tests\test_v2_features.py --exe

# 1.0 regression tests
python tests\test_e2e.py
python tests\test_e2e.py --exe

# Microsoft Edge compatibility test
python tests\test_edge.py

# Shortcut, single-instance, tray, and exit integration tests
python tests\test_shell_integration.py
```