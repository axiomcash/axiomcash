"""All-English Tkinter GUI for the AxiomCash Core desktop full node."""

from __future__ import annotations

import ctypes
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any

from .desktop import DesktopConfig, DesktopNode


class DesktopApp:
    def __init__(self, root: tk.Tk, config: DesktopConfig | None = None) -> None:
        self.root = root
        self.root.title("AxiomCash Core")
        self.root.geometry("980x620")
        self.node = DesktopNode(config)
        self.wallet_password = tk.StringVar()
        self.recipient = tk.StringVar()
        self.amount = tk.StringVar(value="0.0")
        self.fee = tk.StringVar(value="0.00001")
        self.status_text = tk.StringVar(value="")
        self._build()
        self.refresh()

    def _build(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main = ttk.Frame(self.root, padding=12)
        main.grid(row=0, column=0, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.rowconfigure(3, weight=1)

        header = ttk.Frame(main)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(header, text="AxiomCash Core", font=("Segoe UI", 18, "bold")).pack(side=tk.LEFT)
        ttk.Label(header, text="Full Node Wallet (Prototype)", foreground="#666").pack(side=tk.LEFT, padx=10, pady=6)

        toolbar = ttk.Frame(main)
        toolbar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        for text, command in [
            ("Refresh", self.refresh),
            ("Create Wallet", self.create_wallet),
            ("Load Wallet", self.load_wallet),
            ("Backup Wallet", self.backup_wallet),
            ("Restore Wallet", self.restore_wallet),
            ("Export Vectors", self.export_vectors),
        ]:
            ttk.Button(toolbar, text=text, command=command).pack(side=tk.LEFT, padx=(0, 6))

        summary = ttk.LabelFrame(main, text="Node Status", padding=10)
        summary.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.summary_label = ttk.Label(summary, text="", justify=tk.LEFT)
        self.summary_label.pack(anchor=tk.W)

        body = ttk.Frame(main)
        body.grid(row=3, column=0, sticky="nsew")
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        log_frame = ttk.LabelFrame(body, text="Activity Log", padding=8)
        log_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log = tk.Text(log_frame, height=18, wrap=tk.WORD)
        self.log.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(log_frame, command=self.log.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=scroll.set)

        controls = ttk.LabelFrame(body, text="Wallet & Transactions", padding=10)
        controls.grid(row=0, column=1, sticky="nsew")
        controls.columnconfigure(1, weight=1)

        row = 0
        ttk.Label(controls, text="Wallet password:").grid(row=row, column=0, sticky="w", pady=3)
        ttk.Entry(controls, textvariable=self.wallet_password, show="*").grid(row=row, column=1, sticky="ew", pady=3)

        row += 1
        ttk.Label(controls, text="Recipient address:").grid(row=row, column=0, sticky="w", pady=3)
        ttk.Entry(controls, textvariable=self.recipient).grid(row=row, column=1, sticky="ew", pady=3)

        row += 1
        ttk.Label(controls, text="Amount (AXC):").grid(row=row, column=0, sticky="w", pady=3)
        ttk.Entry(controls, textvariable=self.amount).grid(row=row, column=1, sticky="ew", pady=3)

        row += 1
        ttk.Label(controls, text="Fee (AXC):").grid(row=row, column=0, sticky="w", pady=3)
        ttk.Entry(controls, textvariable=self.fee).grid(row=row, column=1, sticky="ew", pady=3)

        row += 1
        ttk.Button(controls, text="Send Payment", command=self.send).grid(row=row, column=0, columnspan=2, sticky="ew", pady=6)
        row += 1
        ttk.Button(controls, text="Mine 1 Block", command=self.mine).grid(row=row, column=0, columnspan=2, sticky="ew", pady=3)
        row += 1
        ttk.Button(controls, text="Fund Wallet (101 Blocks, Prototype Faucet)", command=self.fund_wallet).grid(row=row, column=0, columnspan=2, sticky="ew", pady=3)
        row += 1
        ttk.Button(controls, text="Start Local P2P (Background)", command=self.start_p2p).grid(row=row, column=0, columnspan=2, sticky="ew", pady=3)
        row += 1
        ttk.Button(controls, text="Verify Vectors", command=self.verify_vectors).grid(row=row, column=0, columnspan=2, sticky="ew", pady=3)

        row += 1
        ttk.Label(controls, textvariable=self.status_text, foreground="#0a6", wraplength=360).grid(row=row, column=0, columnspan=2, sticky="w", pady=(8, 0))

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def write(self, message: str) -> None:
        self.log.insert(tk.END, message + "\n")
        self.log.see(tk.END)

    def refresh(self) -> None:
        try:
            status: dict[str, Any] = self.node.status()
            balance = self.node.balance() if status["wallet_loaded"] else 0
            self.summary_label.configure(
                text=(
                    f"Height: {status['height']}\n"
                    f"Tip: {status['tip_hash'][:16]}...\n"
                    f"State root: {status['state_root'][:16]}...\n"
                    f"Mempool: {status['mempool']}\n"
                    f"Issuance: {status['issuance']}\n"
                    f"Wallet: {status['wallet_address'] if status['wallet_address'] else 'Not loaded'}\n"
                    f"Balance: {balance} base units"
                )
            )
            self.status_text.set("Ready")
        except Exception as exc:
            self.status_text.set(str(exc))

    def ask_password(self) -> str:
        password = self.wallet_password.get().strip()
        if not password:
            messagebox.showerror("AxiomCash Core", "Enter the wallet password first.")
            raise ValueError("password required")
        return password

    def create_wallet(self) -> None:
        try:
            password = self.ask_password()
            result = self.node.create_wallet(password)
            messagebox.showinfo("Wallet Created", f"Address: {result['address']}\n\nBack up your wallet now.")
            self.write(f"Wallet created: {result['address']}")
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Create Wallet Failed", str(exc))

    def load_wallet(self) -> None:
        try:
            password = self.ask_password()
            result = self.node.load_wallet(password)
            messagebox.showinfo("Wallet Loaded", f"Address: {result['address']}")
            self.write(f"Wallet loaded: {result['address']}")
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Load Wallet Failed", str(exc))

    def backup_wallet(self) -> None:
        try:
            destination = filedialog.asksaveasfilename(
                title="Back Up Wallet", defaultextension=".dat",
                filetypes=[("Wallet files", "*.dat"), ("All files", "*.*")],
            )
            if not destination:
                return
            result = self.node.backup_wallet(destination)
            messagebox.showinfo("Backup Complete", f"Saved to:\n{result['path']}")
            self.write(f"Wallet backup saved: {result['path']}")
        except Exception as exc:
            messagebox.showerror("Backup Failed", str(exc))

    def restore_wallet(self) -> None:
        try:
            source = filedialog.askopenfilename(
                title="Restore Wallet", filetypes=[("Wallet files", "*.dat"), ("All files", "*.*")],
            )
            if not source:
                return
            password = self.ask_password()
            result = self.node.restore_wallet(source, password)
            messagebox.showinfo("Restore Complete", f"Address: {result['address']}")
            self.write(f"Wallet restored: {result['address']}")
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Restore Failed", str(exc))

    def send(self) -> None:
        try:
            result = self.node.send(
                self.recipient.get().strip(),
                float(self.amount.get()),
                float(self.fee.get()),
            )
            if not result["accepted"]:
                messagebox.showerror("Transaction Rejected", result["error"])
                return
            messagebox.showinfo("Transaction Sent", f"TXID: {result['txid']}")
            self.write(f"Transaction broadcast: {result['txid']}")
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Send Failed", str(exc))

    def mine(self) -> None:
        try:
            blocks = self.node.mine(1)
            messagebox.showinfo("Block Mined", f"Height: {blocks[0]['height']}\nHash: {blocks[0]['hash']}")
            self.write(f"Mined block {blocks[0]['height']}: {blocks[0]['hash']}")
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Mining Failed", str(exc))

    def fund_wallet(self) -> None:
        try:
            blocks = self.node.fund_wallet(101)
            messagebox.showinfo("Wallet Funded", f"Mined {len(blocks)} blocks to your wallet address.\nCoinbase maturity is 100 blocks.")
            self.write(f"Wallet funding complete: {len(blocks)} blocks")
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Funding Failed", str(exc))

    def start_p2p(self) -> None:
        def worker() -> None:
            try:
                port = self.node.start_p2p()
                self.root.after(0, lambda: self.write(f"Local P2P listening on 127.0.0.1:{port}"))
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("P2P Failed", str(exc)))
        threading.Thread(target=worker, daemon=True).start()
        self.status_text.set("Starting local P2P listener...")

    def export_vectors(self) -> None:
        try:
            destination = filedialog.asksaveasfilename(
                title="Export Consensus Vectors", defaultextension=".json",
                filetypes=[("JSON files", "*.json")],
            )
            if not destination:
                return
            result = self.node.export_vectors(destination)
            messagebox.showinfo("Export Complete", f"Saved to:\n{result['path']}")
            self.write(f"Consensus vectors exported: {result['path']}")
        except Exception as exc:
            messagebox.showerror("Export Failed", str(exc))

    def verify_vectors(self) -> None:
        try:
            source = filedialog.askopenfilename(
                title="Verify Consensus Vectors", filetypes=[("JSON files", "*.json")],
            )
            if not source:
                return
            result = self.node.verify_vectors(source)
            messagebox.showinfo("Verification Result", f"Supported: {result['supported']}\nMismatches: {result['mismatches']}")
            self.write(f"Vector verification: {result}")
        except Exception as exc:
            messagebox.showerror("Verification Failed", str(exc))

    def on_close(self) -> None:
        self.node.close()
        self.root.destroy()


def run() -> None:
    enable_windows_dpi_awareness()
    root = tk.Tk()
    configure_widget_fonts(root)
    DesktopApp(root)
    root.mainloop()


def enable_windows_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def configure_widget_fonts(root: tk.Tk) -> None:
    try:
        available = set(tk.font.families(root))
        family = "Segoe UI" if "Segoe UI" in available else "TkDefaultFont"
        root.call("tk", "scaling", 1.25)
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
            current = tk.font.nametofont(name)
            size = current.cget("size")
            if isinstance(size, int) and size > 0:
                current.configure(family=family, size=max(10, int(round(size * 1.18))))
            else:
                current.configure(family=family, size=11)
        tk.font.nametofont("TkFixedFont").configure(family="Consolas", size=10)
    except Exception:
        pass

if __name__ == "__main__":
    run()
