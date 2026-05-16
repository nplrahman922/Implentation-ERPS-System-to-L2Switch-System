#!/usr/bin/env python3
"""
ERPS Daemon - Ethernet Ring Protection Switching
=================================================
Automasi L2 ring protection menggunakan:
  - Netmiko   : SSH ke Nokia SR Linux (reliable, no subprocess hack)
  - Jinja2    : Template konfigurasi CLI
  - PyYAML    : Membaca konfigurasi topologi dari file YAML

Konsep ERPS sederhana:
  - Normal State : Primary port (e1-1) FORWARDING, RPL port (e1-2) BLOCKED
  - Failure State: Primary port (e1-1) DOWN → RPL port (e1-2) UNBLOCKED
  - Recovery     : Primary port (e1-1) UP → RPL port (e1-2) kembali BLOCKED

Cara pakai:
  python3 erps_daemon.py                           # default: sw-bpn
  python3 erps_daemon.py --switch sw-bpn           # explicit
  python3 erps_daemon.py --config ../configs/erps_config.yml

Switch TANPA script ini (sw-smd) tidak punya mekanisme switchover otomatis.
"""

import time
import sys
import os
import argparse
import logging
from datetime import datetime
from enum import Enum
from pathlib import Path

# ── Third-party imports ─────────────────────────────────────────────
try:
    import yaml
except ImportError:
    sys.exit("[ERROR] PyYAML belum terinstall. Jalankan: pip install pyyaml")

try:
    from netmiko import ConnectHandler
    from netmiko.exceptions import (
        NetmikoTimeoutException,
        NetmikoAuthenticationException,
    )
except ImportError:
    sys.exit("[ERROR] Netmiko belum terinstall. Jalankan: pip install netmiko")

try:
    from jinja2 import Environment, FileSystemLoader
except ImportError:
    sys.exit("[ERROR] Jinja2 belum terinstall. Jalankan: pip install jinja2")


# ── Konfigurasi Logging ─────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [ERPS] %(levelname)s  %(message)s',
    datefmt='%H:%M:%S'
)
log = logging.getLogger("ERPS")


class RingState(Enum):
    """Status ring ERPS"""
    IDLE       = "IDLE"        # Normal, primary aktif, RPL blocked
    PROTECTION = "PROTECTION"  # Failure detected, RPL unblocked
    RECOVERING = "RECOVERING"  # Primary kembali, menunggu WTR
    INIT       = "INIT"        # Inisialisasi


# ── Config Loader (PyYAML) ──────────────────────────────────────────

def load_config(config_path: str) -> dict:
    """Baca konfigurasi ERPS dari file YAML."""
    path = Path(config_path)
    if not path.exists():
        sys.exit(f"[ERROR] Config file tidak ditemukan: {config_path}")

    with open(path, "r") as f:
        config = yaml.safe_load(f)

    log.info(f"Config loaded: {path.name}")
    return config


# ── Jinja2 Template Renderer ────────────────────────────────────────

class SRLinuxTemplates:
    """Render perintah CLI SR Linux dari Jinja2 templates."""

    def __init__(self, template_dir: str = None):
        if template_dir is None:
            # Default: configs/templates/ relatif terhadap project root
            project_root = Path(__file__).resolve().parent.parent
            template_dir = str(project_root / "configs" / "templates")

        self.env = Environment(
            loader=FileSystemLoader(template_dir),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        log.info(f"Jinja2 templates loaded from: {template_dir}")

    def render_admin_state(self, interface: str, state: str) -> str:
        """Render perintah set admin-state."""
        template = self.env.get_template("set_admin_state.j2")
        return template.render(interface=interface, state=state).strip()

    def render_get_oper_state(self, interface: str) -> str:
        """Render perintah query oper-state."""
        template = self.env.get_template("get_oper_state.j2")
        return template.render(interface=interface).strip()


# ── SSH Connection Manager (Netmiko) ────────────────────────────────

class SRLinuxSSH:
    """
    Mengelola koneksi SSH ke Nokia SR Linux via Netmiko.
    Menggunakan persistent connection (tetap terbuka selama daemon berjalan).
    """

    def __init__(self, host: str, username: str, password: str,
                 device_type: str = "nokia_srl", timeout: int = 15):
        self.device_params = {
            "device_type": device_type,
            "host": host,
            "username": username,
            "password": password,
            "conn_timeout": timeout,
        }
        self.connection = None
        self.host = host

    def connect(self) -> bool:
        """Buka koneksi SSH ke switch."""
        try:
            log.info(f"Connecting SSH → {self.host} ...")
            self.connection = ConnectHandler(**self.device_params)
            log.info(f"SSH connected to {self.host} ✓")
            return True
        except NetmikoAuthenticationException:
            log.error(f"Authentication failed untuk {self.host}")
            return False
        except NetmikoTimeoutException:
            log.error(f"Timeout connecting to {self.host}")
            return False
        except Exception as e:
            log.error(f"SSH connection error: {e}")
            return False

    def disconnect(self):
        """Tutup koneksi SSH."""
        if self.connection:
            try:
                self.connection.disconnect()
                log.info(f"SSH disconnected from {self.host}")
            except Exception:
                pass
            self.connection = None

    def is_alive(self) -> bool:
        """Cek apakah koneksi SSH masih aktif."""
        if self.connection is None:
            return False
        try:
            return self.connection.is_alive()
        except Exception:
            return False

    def ensure_connected(self) -> bool:
        """Pastikan koneksi aktif, reconnect jika perlu."""
        if self.is_alive():
            return True
        log.warning("SSH connection lost, reconnecting...")
        self.disconnect()
        return self.connect()

    def send_command(self, command: str, read_timeout: int = 10) -> str:
        """Kirim perintah show/info dan kembalikan output."""
        if not self.ensure_connected():
            return ""
        try:
            output = self.connection.send_command(
                command, read_timeout=read_timeout
            )
            return output.strip()
        except Exception as e:
            log.warning(f"send_command error: {e}")
            return ""

    def send_config(self, commands: list) -> str:
        """
        Kirim konfigurasi ke SR Linux.
        Menggunakan send_command_timing() secara manual karena
        send_config_set() (yang pakai 'enter candidate private')
        tidak reliably apply config pada SR Linux.
        
        Flow manual:
          1. enter candidate
          2. kirim setiap command
          3. commit now
        """
        if not self.ensure_connected():
            return ""
        try:
            import time as _time
            # Masuk ke candidate mode (shared, bukan private)
            self.connection.send_command_timing("enter candidate")
            _time.sleep(0.5)

            # Kirim setiap config command
            for cmd in commands:
                log.debug(f"  Sending: {cmd}")
                self.connection.send_command_timing(cmd)
                _time.sleep(0.3)

            # Commit perubahan
            output = self.connection.send_command_timing("commit now")
            _time.sleep(0.5)
            log.debug(f"  Commit output: {output}")

            return output.strip()
        except Exception as e:
            log.warning(f"send_config error: {e}")
            # Coba discard jika gagal
            try:
                self.connection.send_command_timing("discard now")
            except Exception:
                pass
            return ""


# ── ERPS Daemon ─────────────────────────────────────────────────────

class ERPSDaemon:
    """
    ERPS Ring Protection Daemon untuk L2 Switch.

    Mengelola dua port pada switch:
      - primary_port : port utama ke neighbor (e.g. e1-1 ke sw-smd)
      - rpl_port     : Ring Protection Link / backup (e.g. e1-2 ke sw-btg)

    Dalam keadaan normal, RPL port di-block untuk mencegah loop.
    Saat primary down, RPL di-unblock agar traffic tetap bisa lewat.
    """

    def __init__(self, switch_name: str, ssh: SRLinuxSSH,
                 templates: SRLinuxTemplates,
                 primary_port: str, rpl_port: str,
                 poll_interval: float = 2.0, wtr_time: float = 10.0):
        """
        Args:
            switch_name    : Nama switch (untuk logging)
            ssh            : SRLinuxSSH instance (koneksi Netmiko)
            templates      : SRLinuxTemplates instance (Jinja2)
            primary_port   : Interface utama (e.g. ethernet-1/1)
            rpl_port       : Interface backup / RPL (e.g. ethernet-1/2)
            poll_interval  : Interval pengecekan status (detik)
            wtr_time       : Wait-To-Restore time (detik)
        """
        self.switch_name   = switch_name
        self.ssh           = ssh
        self.templates     = templates
        self.primary_port  = primary_port
        self.rpl_port      = rpl_port
        self.poll_interval = poll_interval
        self.wtr_time      = wtr_time

        self.state = RingState.INIT
        self.failure_time   = None
        self.recovery_start = None
        self.stats = {
            "switchovers": 0,
            "recoveries": 0,
            "total_downtime_sec": 0,
            "last_switchover": None,
        }

    # ── SR Linux Interaction (via Netmiko + Jinja2) ──────────────────

    def get_port_oper_state(self, interface: str) -> str:
        """Cek operational state interface (up/down) via SSH."""
        command = self.templates.render_get_oper_state(interface)
        output = self.ssh.send_command(command)
        if "up" in output.lower():
            return "up"
        elif "down" in output.lower():
            return "down"
        return "unknown"

    def set_port_state(self, interface: str, enable: bool) -> bool:
        """
        Enable atau disable interface via SSH (Netmiko send_config_set).
        Netmiko nokia_srl driver menghandle candidate mode + commit
        secara otomatis.
        """
        state = "enable" if enable else "disable"
        log.info(f"Setting {interface} admin-state → {state}")

        # Render perintah dari Jinja2 template
        config_cmd = self.templates.render_admin_state(interface, state)

        # Kirim via Netmiko (otomatis enter candidate + commit)
        output = self.ssh.send_config([config_cmd])

        if output:
            log.debug(f"Config output: {output}")
            return True
        return False

    # ── ERPS State Machine ───────────────────────────────────────────

    def initialize(self):
        """
        Inisialisasi: pastikan primary UP dan RPL BLOCKED.
        Ini adalah keadaan normal ring — RPL diblock untuk cegah loop.
        """
        log.info("=" * 60)
        log.info(f"ERPS Daemon starting pada {self.switch_name}")
        log.info(f"  Primary port : {self.primary_port}")
        log.info(f"  RPL port     : {self.rpl_port} (backup)")
        log.info(f"  Poll interval: {self.poll_interval}s")
        log.info(f"  WTR time     : {self.wtr_time}s")
        log.info(f"  Transport    : SSH/Netmiko (nokia_srl)")
        log.info("=" * 60)

        # Pastikan primary port enabled
        self.set_port_state(self.primary_port, enable=True)

        # Block RPL port (cegah loop di ring)
        log.info(f"Blocking RPL port {self.rpl_port} (prevent loop)")
        self.set_port_state(self.rpl_port, enable=False)

        # Verifikasi bahwa konfigurasi benar-benar ter-apply
        primary_state = self.get_port_oper_state(self.primary_port)
        rpl_state = self.get_port_oper_state(self.rpl_port)
        log.info(f"Verification — Primary {self.primary_port}: {primary_state}")
        log.info(f"Verification — RPL     {self.rpl_port}: {rpl_state}")

        if rpl_state == "up":
            log.warning("RPL port masih UP setelah disable! Cek koneksi SSH.")
        elif rpl_state == "down":
            log.info("RPL port berhasil di-BLOCK ✓")

        self.state = RingState.IDLE
        log.info(f"Ring state: {self.state.value} — normal operation")
        self._print_status()

    def _handle_idle(self, primary_up: bool):
        """
        State IDLE: Ring normal, primary aktif.
        Jika primary down → switchover ke PROTECTION.
        """
        if not primary_up:
            # ╔══════════════════════════════════════╗
            # ║   FAILURE DETECTED → SWITCHOVER!     ║
            # ╚══════════════════════════════════════╝
            self.failure_time = time.time()
            self.stats["switchovers"] += 1
            self.stats["last_switchover"] = datetime.now().strftime("%H:%M:%S")

            log.warning("!" * 60)
            log.warning(f"PRIMARY PORT {self.primary_port} DOWN!")
            log.warning("ERPS SWITCHOVER — mengaktifkan backup path")
            log.warning("!" * 60)

            # Unblock RPL port → traffic bisa lewat backup
            self.set_port_state(self.rpl_port, enable=True)

            self.state = RingState.PROTECTION
            log.info(f"Ring state: {self.state.value}")
            log.info(f"Traffic dialihkan via RPL port {self.rpl_port}")
            self._print_status()

    def _handle_protection(self, primary_up: bool):
        """
        State PROTECTION: Primary down, RPL unblocked.
        Jika primary kembali up → mulai WTR timer.
        """
        if primary_up:
            # Primary kembali! Mulai Wait-To-Restore
            log.info(f"Primary port {self.primary_port} kembali UP!")
            log.info(f"Memulai WTR timer ({self.wtr_time}s) sebelum revert...")
            self.recovery_start = time.time()
            self.state = RingState.RECOVERING

    def _handle_recovering(self, primary_up: bool):
        """
        State RECOVERING: Primary sudah up, menunggu WTR selesai.
        WTR (Wait-To-Restore) mencegah flapping jika link tidak stabil.
        """
        if not primary_up:
            # Primary turun lagi! Batalkan recovery
            log.warning("Primary turun lagi selama WTR! Kembali ke PROTECTION")
            self.recovery_start = None
            self.state = RingState.PROTECTION
            return

        elapsed = time.time() - self.recovery_start
        remaining = self.wtr_time - elapsed

        if remaining > 0:
            log.info(f"WTR: {remaining:.0f}s tersisa sebelum revert")
        else:
            # ╔══════════════════════════════════════╗
            # ║   WTR SELESAI → REVERT KE NORMAL    ║
            # ╚══════════════════════════════════════╝
            downtime = time.time() - self.failure_time
            self.stats["recoveries"] += 1
            self.stats["total_downtime_sec"] += downtime

            log.info("=" * 60)
            log.info("WTR selesai — melakukan REVERT ke normal")
            log.info("=" * 60)

            # Block RPL port kembali (cegah loop)
            log.info(f"Blocking RPL port {self.rpl_port}")
            self.set_port_state(self.rpl_port, enable=False)

            self.state = RingState.IDLE
            self.failure_time = None
            self.recovery_start = None

            log.info(f"Ring state: {self.state.value} — normal operation restored")
            log.info(f"Total downtime: {downtime:.1f}s")
            self._print_status()

    # ── Display ──────────────────────────────────────────────────────

    def _print_status(self):
        """Cetak status ring saat ini."""
        primary_state = "🟢 UP" if self.state != RingState.PROTECTION else "🔴 DOWN"
        rpl_state = "🔴 BLOCKED" if self.state == RingState.IDLE else "🟢 FORWARDING"

        print()
        print("  ┌─────────────────────────────────────────┐")
        print(f"  │ Switch: {self.switch_name:<15} State: {self.state.value:<12}│")
        print("  ├─────────────────────────────────────────┤")
        print(f"  │ Primary ({self.primary_port}): {primary_state:<18} │")
        print(f"  │ RPL     ({self.rpl_port}): {rpl_state:<18} │")
        print("  ├─────────────────────────────────────────┤")
        print(f"  │ Switchovers: {self.stats['switchovers']:<5}  Recoveries: {self.stats['recoveries']:<5}│")
        print(f"  │ Transport : SSH/Netmiko                │")
        print("  └─────────────────────────────────────────┘")
        print()

    # ── Main Loop ────────────────────────────────────────────────────

    def run(self):
        """Main loop ERPS daemon."""
        self.initialize()

        log.info("Daemon berjalan. Ctrl+C untuk berhenti.")
        print()

        try:
            while True:
                # Cek status primary port via SSH
                primary_oper = self.get_port_oper_state(self.primary_port)
                primary_up = (primary_oper == "up")

                # State machine
                if self.state == RingState.IDLE:
                    self._handle_idle(primary_up)
                elif self.state == RingState.PROTECTION:
                    self._handle_protection(primary_up)
                elif self.state == RingState.RECOVERING:
                    self._handle_recovering(primary_up)

                time.sleep(self.poll_interval)

        except KeyboardInterrupt:
            print()
            log.info("Daemon dihentikan.")
            self._print_stats()
        finally:
            # Tutup koneksi SSH saat daemon berhenti
            self.ssh.disconnect()

    def _print_stats(self):
        """Cetak statistik akhir."""
        downtime_str = f"{self.stats['total_downtime_sec']:.1f}s"
        print()
        print("  ╔═══════════════════════════════════════╗")
        print("  ║        ERPS DAEMON STATISTICS         ║")
        print("  ╠═══════════════════════════════════════╣")
        print(f"  ║  Total Switchovers : {self.stats['switchovers']:<17}║")
        print(f"  ║  Total Recoveries  : {self.stats['recoveries']:<17}║")
        print(f"  ║  Total Downtime    : {downtime_str:<17}║")
        print(f"  ║  Last Switchover   : {(self.stats['last_switchover'] or 'None'):<17}║")
        print(f"  ║  Transport         : {'SSH/Netmiko':<17}║")
        print("  ╚═══════════════════════════════════════╝")
        print()


# ── Entry Point ──────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="ERPS Daemon - Ethernet Ring Protection Switching (Netmiko + Jinja2 + PyYAML)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Contoh penggunaan:
  # Jalankan pada sw-bpn (ada proteksi ERPS)
  python3 erps_daemon.py --switch sw-bpn

  # Dengan config file custom
  python3 erps_daemon.py --switch sw-bpn --config ../configs/erps_config.yml

  # sw-smd TIDAK menjalankan script ini (tanpa proteksi)
  # → Saat terjadi gangguan, sw-smd tidak bisa otomatis switchover
        """
    )

    parser.add_argument("--switch", default="sw-bpn",
                        help="Nama switch (default: sw-bpn)")
    parser.add_argument("--config", default=None,
                        help="Path ke config YAML (auto-detect jika kosong)")
    parser.add_argument("--interval", type=float, default=None,
                        help="Override poll interval (detik)")
    parser.add_argument("--wtr", type=float, default=None,
                        help="Override WTR time (detik)")

    args = parser.parse_args()

    # ── Load Config (PyYAML) ─────────────────────────────────────
    config_path = args.config
    if config_path is None:
        # Auto-detect: cari configs/erps_config.yml dari project root
        project_root = Path(__file__).resolve().parent.parent
        config_path = str(project_root / "configs" / "erps_config.yml")

    config = load_config(config_path)

    # ── Validasi switch ada di config ────────────────────────────
    switch_name = args.switch
    nodes = config.get("ring", {}).get("nodes", {})
    if switch_name not in nodes:
        available = ", ".join(nodes.keys())
        sys.exit(f"[ERROR] Switch '{switch_name}' tidak ada di config. Available: {available}")

    node_cfg = nodes[switch_name]
    ssh_cfg = config.get("ssh", {})
    erps_cfg = config.get("erps", {})

    # ── Setup Jinja2 Templates ───────────────────────────────────
    templates = SRLinuxTemplates()

    # ── Setup SSH Connection (Netmiko) ───────────────────────────
    ssh = SRLinuxSSH(
        host=node_cfg["host"],
        username=ssh_cfg.get("username", "admin"),
        password=ssh_cfg.get("password", "NokiaSrl1!"),
        device_type=ssh_cfg.get("device_type", "nokia_srl"),
        timeout=ssh_cfg.get("timeout", 15),
    )

    if not ssh.connect():
        sys.exit(f"[ERROR] Tidak bisa connect SSH ke {switch_name} ({node_cfg['host']})")

    # ── Buat dan Jalankan ERPS Daemon ────────────────────────────
    daemon = ERPSDaemon(
        switch_name=switch_name,
        ssh=ssh,
        templates=templates,
        primary_port=node_cfg.get("primary_port", "ethernet-1/1"),
        rpl_port=node_cfg.get("rpl_port", "ethernet-1/2"),
        poll_interval=args.interval or erps_cfg.get("poll_interval", 2.0),
        wtr_time=args.wtr or erps_cfg.get("wtr_time", 10.0),
    )

    daemon.run()


if __name__ == "__main__":
    main()
