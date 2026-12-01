# Installing Mimir (Windows 11, Arm64 or x64)

Done once by the operator on the user's PC. Needs internet for setup only.

## 1. Get the release
Download `Mimir-<version>.zip` from the GitHub release page of this repository, check it
against the `.sha256` file next to it, and extract it anywhere (e.g. `Downloads\Mimir-0.1.0`).

## 2. Run the installer (normal PowerShell, as the user who will use Mimir)
```powershell
powershell -ExecutionPolicy Bypass -File .\installer\install.ps1
```
It installs uv and a native Python 3.12 (Arm64 on the Surface), all libraries into a
private environment, Ollama, the models, a logon task and a Start menu shortcut, then runs
`mimir doctor`. SQLite is built into Python; there is no database server to install.

Options: `-SkipModels` (pull later), `-Runtime llamacpp|none`, `-SkipTask`, `-SkipFirewall`,
`-InstallDir <path>`.

## 3. Firewall (elevated PowerShell)
```powershell
powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Programs\Mimir\installer\firewall.ps1"
```
See `docs/firewall.md`.

## 4. Choose models
Run `mimir inventory` to see the memory budget, pick models (`docs/models.md`), set them in
`%LOCALAPPDATA%\Mimir\config.toml` under `[models.roles]`, then:
```powershell
powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Programs\Mimir\installer\pull-models.ps1"
```
Score them on Mimir's own tasks with `uv run python evals/run.py` (from a dev checkout).

## 5. Plaud
See `docs/plaud.md`.

## 6. Check
`%LOCALAPPDATA%\Programs\Mimir\.venv\Scripts\mimir.exe doctor` must show no FAIL lines.
Then open **Mimir** from the Start menu.

## Upgrading
Extract the new release and run `installer\install.ps1` again. Config, database, agents,
trust settings and the audit log are kept.

## Uninstalling
`installer\uninstall.ps1` (keeps data) or `installer\uninstall.ps1 -RemoveData`.

## Where things are
| What | Where |
|---|---|
| Program | `%LOCALAPPDATA%\Programs\Mimir` |
| Config, database, audit log | `%LOCALAPPDATA%\Mimir` |
| API token | Windows Credential Manager, entry `Mimir` |
| Service | Task Scheduler → `Mimir` (runs at logon, 127.0.0.1:8765) |

Keep BitLocker on for the system drive: it is what protects the database at rest today.
Encrypting the database itself (SQLCipher, which has Arm64 wheels) is an open decision.
