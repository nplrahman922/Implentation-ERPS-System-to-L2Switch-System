#!/usr/bin/env python3
"""
ERPS Daemon — FTTM Ring Intersite Kaltim
==========================================
Mensimulasikan ERPS ring protection untuk 4 role:
  - rpl_owner    : SW3 — mem-BLOCK RPL port (e1-3), trigger unblock saat failure
  - rpl_neighbor : SW2 — juga mem-BLOCK RPL port (e1-3), sisi lain RPL link
  - normal       : SW1, SW4 — semua port forwarding, deteksi failure & flush FDB
  - passthrough  : OLT, MSA — forward semua termasuk R-APS, tidak ikut state machine

Topologi Ring (sesuai paper Lab Trial):
  AN6000 ─── SW3(Owner) ─── SW1 ─── SW2(Nbor) ─── SW4 ─── AN5116
    │          │                         │                      │
    └── MSA-1 ─┘                         └── (RPL) ────────────┘
         │                                            (BLOCKED)
         └── Metro-Svc ── MSA-2 ──────────────── AN5116

Control VLAN: 20 | Service VLAN NodeB: 28, 73 | FTTx: 110,111,2250

Cara pakai:
  python3 erps_daemon.py --node sw3 --config ../configs/erps_config.yml
  python3 erps_daemon.py --node sw2
  python3 erps_daemon.py --node sw1
  python3 erps_daemon.py --node sw4
"""

import time
import sys
import os
import argparse
import logging
from datetime import datetime
from enum import Enum
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit("[ERROR] PyYAML belum terinstall. Jalankan: pip install pyyaml")

try:
    from netmiko import ConnectHandler
    from netmiko.exceptions import NetmikoTimeoutException, NetmikoAuthenticationException
except ImportError:
    sys.exit("[ERROR] Netmiko belum terinstall. Jalankan: pip install netmiko")

# ── Logging ──────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [ERPS-%(name)s] %(levelname)-7s %(message)s',
    datefmt='%H:%M:%S'
)


class RingState(Enum):
    INIT       = "INIT"
    IDLE       = "IDLE"        # Normal: RPL blocked, ring sehat
    PROTECTION = "PROTECTION"  # Failure: RPL unblocked, traffic rerouted
    RECOVERING = "RECOVERING"  # Primary kembali, menunggu WTR selesai


class NodeRole(Enum):
    RPL_OWNER    = "rpl_owner"
    RPL_NEIGHBOR = "rpl_neighbor"
    NORMAL       = "normal"
    PASSTHROUGH  = "passthrough"


# ── SSH Connection ────────────────────────────────────────────────────

class SRLinuxSSH:
    """Persistent SSH connection ke Nokia SR Linux node."""

    def __init__(self, host, username, password, device_type="nokia_srl", timeout=15):
        self.params = dict(device_type=device_type, host=host,
                           username=username, password=password,
                           conn_timeout=timeout)
        self.conn = None
        self.host = host

    def connect(self):
        try:
            self.conn = ConnectHandler(**self.params)
            return True
        except (NetmikoAuthenticationException, NetmikoTimeoutException, Exception) as e:
            logging.getLogger("SSH").error(f"Connect failed {self.host}: {e}")
            return False

    def disconnect(self):
        if self.conn:
            try: self.conn.disconnect()
            except Exception: pass
            self.conn = None

    def is_alive(self):
        return self.conn is not None and self.conn.is_alive()

    def ensure_connected(self):
        if self.is_alive():
            return True
        logging.getLogger("SSH").warning(f"Reconnecting to {self.host}...")
        self.disconnect()
        return self.connect()

    def get_oper_state(self, iface):
        """Return 'up' or 'down' untuk interface."""
        if not self.ensure_connected():
            return "unknown"
        try:
            out = self.conn.send_command(
                f"show interface {iface} | grep oper-state",
                read_timeout=10
            )
            if "up" in out.lower():
                return "up"
            return "down"
        except Exception:
            return "unknown"

    def set_iface_state(self, iface, enable: bool):
        """Enable atau disable interface."""
        state = "enable" if enable else "disable"
        if not self.ensure_connected():
            return False
        try:
            self.conn.send_command_timing("enter candidate")
            time.sleep(0.3)
            self.conn.send_command_timing(
                f"set / interface {iface} admin-state {state}"
            )
            time.sleep(0.3)
            self.conn.send_command_timing("commit now")
            time.sleep(0.5)
            return True
        except Exception as e:
            logging.getLogger("SSH").warning(f"set_iface_state error: {e}")
            try: self.conn.send_command_timing("discard now")
            except Exception: pass
            return False

    def flush_fdb(self):
        """Flush MAC address table (simulasi FDB flush saat ERPS switchover)."""
        if not self.ensure_connected():
            return
        try:
            # SR Linux: clear MAC table per bridge domain
            self.conn.send_command_timing(
                "tools network-instance default bridge-table mac-table clear"
            )
        except Exception:
            pass  # OK jika tidak support


# ── ERPS Daemon ───────────────────────────────────────────────────────

class ERPSDaemon:
    """
    ERPS Ring Protection Daemon.
    Mendukung 4 role: rpl_owner, rpl_neighbor, normal, passthrough.
    """

    def __init__(self, node_name: str, node_cfg: dict, ssh: SRLinuxSSH,
                 erps_cfg: dict):
        self.name = node_name
        self.cfg  = node_cfg
        self.ssh  = ssh
        self.log  = logging.getLogger(node_name)

        # Role
        role_str = node_cfg.get("role", "normal")
        self.role = NodeRole(role_str) if role_str in [r.value for r in NodeRole] \
                    else NodeRole.NORMAL

        # Ports
        self.east_port   = node_cfg.get("east_port", "ethernet-1/1")
        self.west_port   = node_cfg.get("west_port", "ethernet-1/2")
        self.rpl_port    = node_cfg.get("rpl_port")     # Hanya Owner & Neighbor
        self.uplink_port = node_cfg.get("uplink_port")

        # Timers
        self.poll_interval = erps_cfg.get("poll_interval", 2.0)
        self.wtr_time      = erps_cfg.get("wtr_time", 10.0)
        self.hold_off      = erps_cfg.get("hold_off_time", 0.5)

        # State
        self.state          = RingState.INIT
        self.failure_time   = None
        self.recovery_start = None
        self.stats = dict(switchovers=0, recoveries=0,
                          total_downtime=0.0, last_event=None)

    # ── Inisialisasi ──────────────────────────────────────────────

    def initialize(self):
        self.log.info("=" * 55)
        self.log.info(f"ERPS Daemon — {self.name}")
        self.log.info(f"  Role        : {self.role.value}")
        self.log.info(f"  East port   : {self.east_port}")
        self.log.info(f"  West port   : {self.west_port}")
        self.log.info(f"  RPL port    : {self.rpl_port or '—'}")
        self.log.info(f"  Poll        : {self.poll_interval}s | WTR: {self.wtr_time}s")
        self.log.info("=" * 55)

        # Pastikan ring port aktif
        self.ssh.set_iface_state(self.east_port, True)
        self.ssh.set_iface_state(self.west_port, True)

        # Block RPL port untuk Owner dan Neighbor
        if self.role in (NodeRole.RPL_OWNER, NodeRole.RPL_NEIGHBOR):
            if self.rpl_port:
                self.log.info(f"Blocking RPL port {self.rpl_port}...")
                self.ssh.set_iface_state(self.rpl_port, False)
                state = self.ssh.get_oper_state(self.rpl_port)
                if state == "down":
                    self.log.info(f"RPL port {self.rpl_port} → BLOCKED ✓")
                else:
                    self.log.warning(f"RPL port masih UP! Cek SSH/config.")

        self.state = RingState.IDLE
        self.log.info(f"State: IDLE — ring normal")
        self._print_status()

    # ── State Machine ─────────────────────────────────────────────

    def _any_primary_down(self):
        """Cek apakah ada primary port (east atau west) yang down."""
        east = self.ssh.get_oper_state(self.east_port)
        west = self.ssh.get_oper_state(self.west_port)
        down = []
        if east != "up": down.append(f"{self.east_port}(east)")
        if west != "up": down.append(f"{self.west_port}(west)")
        return down  # [] jika semua UP

    def _handle_idle(self, failed_ports):
        if not failed_ports:
            return  # Normal — tidak ada aksi
        # FAILURE DETECTED
        time.sleep(self.hold_off)  # Hold-off timer
        # Re-check setelah hold-off (debounce)
        failed_ports = self._any_primary_down()
        if not failed_ports:
            return  # False alarm

        self.failure_time = time.time()
        self.stats["switchovers"] += 1
        self.stats["last_event"] = datetime.now().strftime("%H:%M:%S")

        self.log.warning("!" * 50)
        self.log.warning(f"FAILURE DETECTED: {', '.join(failed_ports)}")
        self.log.warning("ERPS SWITCHOVER — activating backup path")
        self.log.warning("!" * 50)

        # Unblock RPL port (hanya Owner & Neighbor)
        if self.role in (NodeRole.RPL_OWNER, NodeRole.RPL_NEIGHBOR):
            if self.rpl_port:
                self.log.info(f"Unblocking RPL port {self.rpl_port}...")
                self.ssh.set_iface_state(self.rpl_port, True)

        # Flush FDB di semua node (simulasi R-APS SF → flush)
        self.ssh.flush_fdb()

        self.state = RingState.PROTECTION
        self.log.info(f"State: PROTECTION")
        self._print_status()

    def _handle_protection(self, failed_ports):
        if failed_ports:
            return  # Masih dalam kondisi failure
        # Primary kembali! Mulai WTR
        self.log.info(f"Primary ports kembali UP!")
        self.log.info(f"Memulai WTR timer ({self.wtr_time}s)...")
        self.recovery_start = time.time()
        self.state = RingState.RECOVERING

    def _handle_recovering(self, failed_ports):
        if failed_ports:
            self.log.warning("Primary turun lagi selama WTR! Kembali ke PROTECTION")
            self.recovery_start = None
            self.state = RingState.PROTECTION
            return

        elapsed   = time.time() - self.recovery_start
        remaining = self.wtr_time - elapsed

        if remaining > 0:
            self.log.info(f"WTR: {remaining:.0f}s tersisa...")
            return

        # WTR selesai — revert ke normal
        downtime = time.time() - self.failure_time
        self.stats["recoveries"] += 1
        self.stats["total_downtime"] += downtime

        self.log.info("=" * 50)
        self.log.info("WTR selesai — REVERT ke normal (IDLE)")
        self.log.info("=" * 50)

        # Re-block RPL port
        if self.role in (NodeRole.RPL_OWNER, NodeRole.RPL_NEIGHBOR):
            if self.rpl_port:
                self.log.info(f"Re-blocking RPL port {self.rpl_port}...")
                self.ssh.set_iface_state(self.rpl_port, False)

        self.ssh.flush_fdb()

        self.state = RingState.IDLE
        self.failure_time   = None
        self.recovery_start = None

        self.log.info(f"State: IDLE — ring normal (downtime was {downtime:.1f}s)")
        self._print_status()

    # ── Passthrough loop (OLT, MSA) ──────────────────────────────

    def run_passthrough(self):
        """Passthrough node: aktifkan semua port, monitor saja."""
        self.log.info(f"Mode: PASS-THROUGH — forwarding R-APS, no state machine")
        self.ssh.set_iface_state(self.east_port, True)
        self.ssh.set_iface_state(self.west_port, True)

        try:
            while True:
                east = self.ssh.get_oper_state(self.east_port)
                west = self.ssh.get_oper_state(self.west_port)
                self.log.info(
                    f"Passthrough status — {self.east_port}:{east} "
                    f"{self.west_port}:{west}"
                )
                time.sleep(self.poll_interval * 5)  # Less frequent polling
        except KeyboardInterrupt:
            pass

    # ── Main Loop ─────────────────────────────────────────────────

    def run(self):
        if self.role == NodeRole.PASSTHROUGH:
            self.run_passthrough()
            return

        self.initialize()
        self.log.info("Daemon berjalan. Ctrl+C untuk berhenti.\n")

        try:
            while True:
                failed = self._any_primary_down()

                if self.state == RingState.IDLE:
                    self._handle_idle(failed)
                elif self.state == RingState.PROTECTION:
                    self._handle_protection(failed)
                elif self.state == RingState.RECOVERING:
                    self._handle_recovering(failed)

                time.sleep(self.poll_interval)

        except KeyboardInterrupt:
            print()
            self.log.info("Daemon dihentikan.")
            self._print_stats()
        finally:
            self.ssh.disconnect()

    # ── Display ───────────────────────────────────────────────────

    def _print_status(self):
        state = self.state.value
        rpl_status = ""
        if self.rpl_port:
            rpl_status = (
                "🔴 BLOCKED" if self.state == RingState.IDLE else "🟢 FORWARDING"
            )
        east_up = "🟢 UP" if self.state != RingState.PROTECTION else "🔴 DOWN"

        print()
        print(f"  ┌{'─'*52}┐")
        print(f"  │ Node : {self.name:<15} Role: {self.role.value:<16}│")
        print(f"  │ State: {state:<46}│")
        print(f"  ├{'─'*52}┤")
        print(f"  │ East ({self.east_port}): {east_up:<27}│")
        if self.rpl_port:
            print(f"  │ RPL  ({self.rpl_port}): {rpl_status:<27}│")
        print(f"  │ Switchovers: {self.stats['switchovers']:<5} Recoveries: {self.stats['recoveries']:<5}│")
        print(f"  └{'─'*52}┘")
        print()

    def _print_stats(self):
        print()
        print("  ╔══════════════════════════════════════════╗")
        print(f"  ║  ERPS DAEMON STATS — {self.name:<20}║")
        print("  ╠══════════════════════════════════════════╣")
        print(f"  ║  Role          : {self.role.value:<24}║")
        print(f"  ║  Switchovers   : {self.stats['switchovers']:<24}║")
        print(f"  ║  Recoveries    : {self.stats['recoveries']:<24}║")
        print(f"  ║  Total Downtime: {self.stats['total_downtime']:.1f}s{'':<21}║")
        print(f"  ║  Last Event    : {(self.stats['last_event'] or 'None'):<24}║")
        print("  ╚══════════════════════════════════════════╝")
        print()


# ── Entry Point ───────────────────────────────────────────────────────

def load_config(config_path: str) -> dict:
    path = Path(config_path)
    if not path.exists():
        sys.exit(f"[ERROR] Config tidak ditemukan: {config_path}")
    with open(path) as f:
        return yaml.safe_load(f)


def main():
    parser = argparse.ArgumentParser(
        description="ERPS Daemon — FTTM Ring Intersite Kaltim",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Contoh:
  python3 erps_daemon.py --node sw3          # RPL Owner
  python3 erps_daemon.py --node sw2          # RPL Neighbor  
  python3 erps_daemon.py --node sw1          # Normal node
  python3 erps_daemon.py --node sw4          # Normal node
  python3 erps_daemon.py --node olt-an6000   # Passthrough (EXP-01)
        """
    )
    parser.add_argument("--node",   required=True, help="Nama node (sw3/sw2/sw1/sw4/olt-an6000/...)")
    parser.add_argument("--config", default=None,  help="Path config YAML")
    parser.add_argument("--wtr",    type=float,    help="Override WTR time (detik)")
    args = parser.parse_args()

    # Auto-detect config
    config_path = args.config
    if config_path is None:
        project_root = Path(__file__).resolve().parent.parent
        config_path = str(project_root / "configs" / "erps_config.yml")

    cfg      = load_config(config_path)
    nodes    = cfg.get("ring", {}).get("nodes", {})
    ssh_cfg  = cfg.get("ssh", {})
    erps_cfg = cfg.get("erps", {})

    node_name = args.node
    if node_name not in nodes:
        avail = ", ".join(nodes.keys())
        sys.exit(f"[ERROR] Node '{node_name}' tidak ada. Available: {avail}")

    node_cfg = nodes[node_name]
    if args.wtr:
        erps_cfg["wtr_time"] = args.wtr

    # Setup SSH
    ssh = SRLinuxSSH(
        host=node_cfg["host"],
        username=ssh_cfg.get("username", "admin"),
        password=ssh_cfg.get("password", "NokiaSrl1!"),
        device_type=ssh_cfg.get("device_type", "nokia_srl"),
        timeout=ssh_cfg.get("timeout", 15),
    )

    print(f"\n[INFO] Connecting SSH → {node_name} ({node_cfg['host']})...")
    if not ssh.connect():
        sys.exit(f"[ERROR] Gagal connect ke {node_name}")
    print(f"[INFO] Connected ✓\n")

    # Run daemon
    daemon = ERPSDaemon(node_name, node_cfg, ssh, erps_cfg)
    daemon.run()


if __name__ == "__main__":
    main()
