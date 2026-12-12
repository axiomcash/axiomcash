# AxiomCash Core Desktop Wallet (Prototype)

A fully English desktop full-node client prototype for Windows. It provides a local chain database, wallet creation and loading, encrypted wallet backup/restore, balance display, prototype faucet funding, payments, local P2P listener, and consensus-vector tools.

## Run from source

```bash
python main.py
```

## Build a Windows portable exe directory

```bash
python -m pip install -e ".[dev]"
pyinstaller --noconfirm --clean packaging/windows/axiomcash-core.spec
```

The portable output is written to `dist/AxiomCashCore/` and the executable is `dist/AxiomCashCore/AxiomCashCore.exe`.

## Build a Windows installer

Install Inno Setup 6, ensure `iscc.exe` is on `PATH`, then run:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\windows\build_windows.ps1
```

The installer is written to `dist/installer/AxiomCashCore-0.1.0-setup.exe`.

## Wallet workflow

1. Open AxiomCash Core.
2. Enter a wallet password.
3. Click **Create Wallet**.
4. Click **Backup Wallet** and store the encrypted `wallet.dat` securely.
5. Click **Fund Wallet (101 Blocks, Prototype Faucet)** to obtain matured prototype funds.
6. Enter a recipient address, amount, and fee; click **Send Payment**.
7. Use **Restore Wallet** to import a previously backed-up wallet with its password.

## Defaults

- Chain data: `%APPDATA%\AxiomCashCore\chain.sqlite3`
- Wallet: `%APPDATA%\AxiomCashCore\wallet.dat`
- GUI language: English only

## Prototype limitations

This is a research prototype, not a production wallet. It uses local prototype mining for funding, does not connect to a public network by default, and must not be used with real funds. Backups are encrypted with the wallet password; losing the password means losing wallet access.
