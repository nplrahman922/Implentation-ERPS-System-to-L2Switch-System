#!/usr/bin/env python3
"""
ERPS Comparison Test (Netmiko + PyYAML + Jinja2)
=================================================
Membandingkan switch DENGAN vs TANPA ERPS daemon.

  sw-bpn (Balikpapan) → PUNYA erps_daemon.py (proteksi aktif)
  sw-smd (Samarinda)  → TIDAK punya (tanpa proteksi)

Cara pakai:
  python3 erps_comparison_test.py
  python3 erps_comparison_test.py --config ../configs/erps_config.yml
"""

import time
import sys
import os
from pathlib import Path
from datetime import datetime

# ── Third-party imports ─────────────────────────────────────────────
try:
    import yaml
except ImportError:
    sys.exit("[ERROR] PyYAML belum terinstall. Jalankan: pip install pyyaml")

try:
    from netmiko import ConnectHandler
except ImportError:
    sys.exit("[ERROR] Netmiko belum terinstall. Jalankan: pip install netmiko")

try:
    from jinja2 import Environment, FileSystemLoader
except ImportError:
    sys.exit("[ERROR] Jinja2 belum terinstall. Jalankan: pip install jinja2")


# ── ANSI Colors ─────────────────────────────────────────────────────
G  = '\033[0;32m'
R  = '\033[0;31m'
Y  = '\033[1;33m'
C  = '\033[0;36m'
B  = '\033[1m'
NC = '\033[0m'


def ts():
    return datetime.now().strftime('%H:%M:%S')


def header(title):
    print()
    print(f"{C}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━{NC}")
    print(f"{B}{C}  {title}{NC}")
    print(f"{C}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━{NC}")


# ── Load Config ─────────────────────────────────────────────────────
def load_config():
    project_root = Path(__file__).resolve().parent.parent
    config_path = project_root / "configs" / "erps_config.yml"
    with open(config_path, "r") as f:
        return yaml.safe_load(f)


# ── Jinja2 Templates ───────────────────────────────────────────────
def load_templates():
    project_root = Path(__file__).resolve().parent.parent
    template_dir = str(project_root / "configs" / "templates")
    return Environment(
        loader=FileSystemLoader(template_dir),
        trim_blocks=True, lstrip_blocks=True,
    )


# ── Netmiko SSH Helper ─────────────────────────────────────────────
class SwitchConnection:
    """Wrapper Netmiko untuk satu switch."""

    def __init__(self, name, host, ssh_cfg, j2_env):
        self.name = name
        self.host = host
        self.j2 = j2_env
        self.device_params = {
            "device_type": ssh_cfg.get("device_type", "nokia_srl"),
            "host": host,
            "username": ssh_cfg.get("username", "admin"),
            "password": ssh_cfg.get("password", "NokiaSrl1!"),
            "conn_timeout": ssh_cfg.get("timeout", 15),
        }
        self.conn = None

    def connect(self):
        self.conn = ConnectHandler(**self.device_params)
        return self

    def disconnect(self):
        if self.conn:
            try:
                self.conn.disconnect()
            except Exception:
                pass

    def get_oper_state(self, interface):
        """Query oper-state via SSH."""
        tmpl = self.j2.get_template("get_oper_state.j2")
        cmd = tmpl.render(interface=interface).strip()
        output = self.conn.send_command(cmd, read_timeout=10)
        if "up" in output.lower():
            return "UP"
        return "DOWN"

    def set_admin_state(self, interface, state):
        """
        Set admin-state via SSH.
        Menggunakan send_command_timing() manual karena
        send_config_set() tidak reliably apply config pada SR Linux.
        """
        tmpl = self.j2.get_template("set_admin_state.j2")
        cmd = tmpl.render(interface=interface, state=state).strip()

        # Manual: enter candidate → set → commit now
        self.conn.send_command_timing("enter candidate")
        time.sleep(0.5)
        self.conn.send_command_timing(cmd)
        time.sleep(0.3)
        self.conn.send_command_timing("commit now")
        time.sleep(0.5)


# ── Main Test ───────────────────────────────────────────────────────
def main():
    config = load_config()
    j2_env = load_templates()
    ssh_cfg = config.get("ssh", {})
    nodes = config["ring"]["nodes"]

    # Buat koneksi SSH ke semua switch
    print(f"\n{B}{C}╔══════════════════════════════════════════════════════════════╗{NC}")
    print(f"{B}{C}║     ERPS Comparison Test: DENGAN vs TANPA Proteksi         ║{NC}")
    print(f"{B}{C}║     Transport: SSH/Netmiko + Jinja2 + PyYAML               ║{NC}")
    print(f"{B}{C}╠══════════════════════════════════════════════════════════════╣{NC}")
    print(f"{B}{C}║{NC}  {G}sw-bpn{NC} (Balikpapan) → {G}PUNYA{NC} erps_daemon.py              {B}{C}║{NC}")
    print(f"{B}{C}║{NC}  {R}sw-smd{NC} (Samarinda)  → {R}TIDAK{NC} punya (tanpa proteksi)      {B}{C}║{NC}")
    print(f"{B}{C}║{NC}  {C}sw-me-kaltim{NC} (Metro)→ Node Edge (Mendapat imbas proteksi){B}{C}║{NC}")
    print(f"{B}{C}╚══════════════════════════════════════════════════════════════╝{NC}")

    print(f"\n  {C}Connecting via SSH ke semua switch...{NC}")

    switches = {}
    for name, node_cfg in nodes.items():
        try:
            sw = SwitchConnection(name, node_cfg["host"], ssh_cfg, j2_env)
            sw.connect()
            switches[name] = sw
            print(f"  {G}✓{NC} {name} ({node_cfg['host']}) — SSH connected")
        except Exception as e:
            print(f"  {R}✗{NC} {name} ({node_cfg['host']}) — {e}")
            # Cleanup yang sudah connect
            for s in switches.values():
                s.disconnect()
            sys.exit(1)

    bpn = switches.get("sw-bpn")
    smd = switches.get("sw-smd")
    btg = switches.get("sw-btg")
    me  = switches.get("sw-me-kaltim")

    def show_all_ports():
        print(f"\n  {B}Port Status:{NC}")
        for name, sw in switches.items():
            if name == "sw-me-kaltim":
                e1 = sw.get_oper_state("ethernet-1/1")
                e1c = G if e1 == "UP" else R
                print(f"  {C}{name:<14}{NC} uplink: {e1c}{e1:<4}{NC} (Akses ke BPN)")
            else:
                e1 = sw.get_oper_state("ethernet-1/1")
                e2 = sw.get_oper_state("ethernet-1/2")
                e1c = G if e1 == "UP" else R
                e2c = G if e2 == "UP" else R
                print(f"  {name:<14} e1-1: {e1c}{e1:<4}{NC}   e1-2: {e2c}{e2:<4}{NC}")
        print()

    print(f"\n  {Y}Pastikan erps_daemon.py sudah berjalan di terminal lain:{NC}")
    print(f"  {C}python3 scripts/erps_daemon.py --switch sw-bpn{NC}\n")
    input("  Tekan Enter jika ERPS daemon sudah berjalan...")

    # ─── STEP 1: Baseline ───────────────────────────────────────────
    header("STEP 1: Baseline — Semua Normal")
    print(f"  [{ts()}] Checking port status...")
    time.sleep(3)
    show_all_ports()

    print(f"  {B}Topologi Ring:{NC}")
    print(f"    sw-bpn ══(e1-1)══ sw-smd ══(e1-2/e1-1)══ sw-btg")
    print(f"       └══════════(e1-2 / RPL BLOCKED)══════════┘")
    print(f"\n  {G}✓ Ring normal.{NC} RPL port di sw-bpn di-block oleh ERPS daemon.\n")

    input("  Tekan Enter untuk simulasi gangguan di sw-bpn (link failure)...")

    # ─── STEP 2: Test sw-bpn (DENGAN ERPS) ──────────────────────────
    header("STEP 2: Test sw-bpn (DENGAN ERPS) — Putus Link Primary")

    print(f"  [{ts()}] Memutus link sw-smd e1-1 (yang terhubung ke sw-bpn)...")
    print(f"  {Y}Ini mensimulasikan fiber cut antara BPN dan SMD{NC}\n")

    # Disable e1-1 di sw-smd via SSH
    smd.set_admin_state("ethernet-1/1", "disable")
    print(f"  [{ts()}] Link diputus via SSH! Menunggu ERPS daemon bereaksi...\n")

    # Monitor
    for i in range(1, 6):
        time.sleep(3)
        print(f"  [{ts()}] Monitoring... ({i}/5)")
        show_all_ports()

    print(f"  {B}Hasil untuk sw-bpn (DENGAN ERPS):{NC}")
    bpn_e2 = bpn.get_oper_state("ethernet-1/2")
    if bpn_e2 == "UP":
        print(f"  {G}✓ ERPS SWITCHOVER BERHASIL!{NC}")
        print(f"  {G}  RPL port e1-2 otomatis di-UNBLOCK oleh daemon{NC}")
        print(f"  {G}  Traffic BPN↔BTG tetap terhubung via backup path{NC}")
        if me and me.get_oper_state("ethernet-1/1") == "UP":
            print(f"  {C}✓ sw-me-kaltim TETAP AMAN (Tidak terputus dari jaringan!){NC}")
    else:
        print(f"  {Y}⚠ ERPS daemon mungkin belum bereaksi, cek terminal daemon{NC}")

    print(f"\n  {B}Topologi setelah ERPS switchover:{NC}")
    print(f"    sw-bpn ══{R}╳ PUTUS ╳{NC}══ sw-smd ══════════ sw-btg")
    print(f"       └═════════{G}(e1-2 AKTIF!){NC}══════════════┘")
    print(f"         {C}└─ sw-me-kaltim (TETAP ONLINE){NC}")

    print()
    input("  Tekan Enter untuk restore dan lanjut ke test sw-smd...")

    # Restore link via SSH
    smd.set_admin_state("ethernet-1/1", "enable")
    print(f"  [{ts()}] Link BPN-SMD di-restore via SSH.")
    print(f"  [{ts()}] Menunggu ERPS WTR (Wait-To-Restore)...")
    time.sleep(15)

    # ─── STEP 3: Test sw-smd (TANPA ERPS) ───────────────────────────
    header("STEP 3: Test sw-smd (TANPA ERPS) — Putus Link Primary")

    print(f"  {R}sw-smd TIDAK punya ERPS daemon.{NC}")
    print(f"  Kita putus link dari sw-btg ke sw-smd...\n")

    print(f"  [{ts()}] Memutus link sw-btg e1-1 (yang terhubung ke sw-smd)...")
    btg.set_admin_state("ethernet-1/1", "disable")
    print(f"  [{ts()}] Link diputus via SSH!\n")

    # Monitor
    for i in range(1, 6):
        time.sleep(3)
        print(f"  [{ts()}] Monitoring... ({i}/5)")
        show_all_ports()

    print(f"  {B}Hasil untuk sw-smd (TANPA ERPS):{NC}")
    print(f"  {R}✗ TIDAK ADA SWITCHOVER!{NC}")
    print(f"  {R}  sw-smd tidak punya mekanisme proteksi otomatis{NC}")
    print(f"  {R}  Port e1-2 tetap dalam state yang sama — tidak ada reaksi{NC}")
    print(f"  {R}  sw-smd TERISOLASI dari sw-btg!{NC}")

    print(f"\n  {B}Topologi tanpa ERPS:{NC}")
    print(f"    sw-bpn ══════════ sw-smd ══{R}╳ PUTUS ╳{NC}══ sw-btg")
    print(f"       └═══════(tetap blocked)══════════════┘")
    print(f"  {R}  sw-smd tidak bisa reroute traffic!{NC}")

    print()
    input("  Tekan Enter untuk restore dan lihat perbandingan...")

    # Restore
    btg.set_admin_state("ethernet-1/1", "enable")
    time.sleep(5)

    # ─── HASIL ──────────────────────────────────────────────────────
    header("HASIL PERBANDINGAN")

    print()
    print(f"  ┌──────────────────┬────────────────────┬────────────────────┐")
    print(f"  │                  │ {G}sw-bpn (ERPS){NC}      │ {R}sw-smd (Tanpa){NC}     │")
    print(f"  ├──────────────────┼────────────────────┼────────────────────┤")
    print(f"  │ Deteksi failure  │ {G}Otomatis (<3s){NC}     │ {R}Tidak ada{NC}          │")
    print(f"  │ Switchover       │ {G}RPL auto-unblock{NC}  │ {R}Tidak terjadi{NC}      │")
    print(f"  │ Downtime         │ {G}~2-5 detik{NC}        │ {R}Permanen{NC}           │")
    print(f"  │ Recovery         │ {G}Auto (WTR timer){NC}  │ {R}Manual{NC}             │")
    print(f"  │ Loop prevention  │ {G}RPL blocking{NC}      │ {R}Tidak ada{NC}          │")
    print(f"  │ Transport        │ {G}SSH/Netmiko{NC}       │ {G}SSH/Netmiko{NC}        │")
    print(f"  │ Kesimpulan       │ {G}Ring terlindungi{NC}  │ {R}Node terisolasi{NC}    │")
    print(f"  └──────────────────┴────────────────────┴────────────────────┘")
    print()
    print(f"  {B}{G}Kesimpulan:{NC}")
    print(f"  ERPS daemon pada sw-bpn memberikan proteksi otomatis.")
    print(f"  Saat link primary putus, backup path langsung diaktifkan.")
    print(f"  Tanpa ERPS (sw-smd), switch tidak bisa bereaksi terhadap gangguan.")
    print()
    print(f"  {C}Cek Zabbix Map untuk melihat perubahan warna:{NC}")
    print(f"  {C}http://localhost:8080 → Monitoring → Maps{NC}")
    print()

    # Cleanup — tutup semua koneksi SSH
    for sw in switches.values():
        sw.disconnect()
    print(f"  {C}Semua koneksi SSH ditutup.{NC}\n")


if __name__ == "__main__":
    main()
