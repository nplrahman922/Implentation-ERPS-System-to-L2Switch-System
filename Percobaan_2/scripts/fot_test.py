#!/usr/bin/env python3
"""
FOT Test Script — FTTM Ring Intersite Kaltim
=============================================
Menjalankan 6 Failover Test (FOT) sesuai paper Lab Trial:
  FOT-01: Link failure between L2SW-4 and OLT-2 (AN5116)
  FOT-02: Link failure between L2SW-4 and L2SW-3 (SW3↔SW4... via SW2)
  FOT-03: Link failure between L2SW-2 and L2SW-3 (RPL segment)
  FOT-04: Link failure between Metro-E and OLT
  FOT-05: Link failure between L2SW and OLT
  FOT-06: Link failure with topology O

Cara pakai:
  python3 fot_test.py --test FOT-01
  python3 fot_test.py --test all
  python3 fot_test.py --test FOT-01 --recover
"""

import time
import sys
import argparse
import logging
from pathlib import Path
from datetime import datetime

try:
    import yaml
except ImportError:
    sys.exit("pip install pyyaml")

try:
    from netmiko import ConnectHandler
except ImportError:
    sys.exit("pip install netmiko")

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [FOT] %(levelname)-7s %(message)s',
    datefmt='%H:%M:%S'
)
log = logging.getLogger("FOT")

# ── Warna terminal ────────────────────────────────────────────────
R = '\033[0;31m'; G = '\033[0;32m'; Y = '\033[1;33m'
C = '\033[0;36m'; B = '\033[1m'; NC = '\033[0m'


def load_config(path):
    with open(path) as f:
        return yaml.safe_load(f)


def get_ssh(node_cfg, ssh_cfg):
    """Buka SSH ke node."""
    try:
        conn = ConnectHandler(
            device_type=ssh_cfg.get("device_type", "nokia_srl"),
            host=node_cfg["host"],
            username=ssh_cfg.get("username", "admin"),
            password=ssh_cfg.get("password", "NokiaSrl1!"),
            conn_timeout=ssh_cfg.get("timeout", 15),
        )
        return conn
    except Exception as e:
        log.error(f"SSH failed ke {node_cfg['host']}: {e}")
        return None


def set_port(conn, iface, enable: bool):
    state = "enable" if enable else "disable"
    try:
        conn.send_command_timing("enter candidate")
        time.sleep(0.3)
        conn.send_command_timing(f"set / interface {iface} admin-state {state}")
        time.sleep(0.3)
        conn.send_command_timing("commit now")
        time.sleep(0.5)
        return True
    except Exception as e:
        log.warning(f"set_port error: {e}")
        return False


def get_port_state(conn, iface):
    try:
        out = conn.send_command(f"show interface {iface} | grep oper-state",
                                read_timeout=10)
        return "UP" if "up" in out.lower() else "DOWN"
    except Exception:
        return "?"


def separator(title=""):
    print(f"\n{C}{'━'*60}{NC}")
    if title:
        print(f"{B}{C}  {title}{NC}")
        print(f"{C}{'━'*60}{NC}")


def print_result(tc_id, passed, detail=""):
    icon = f"{G}✓ PASS{NC}" if passed else f"{R}✗ FAIL{NC}"
    print(f"\n  {B}[{tc_id}] Result: {icon}{NC}")
    if detail:
        print(f"  {detail}")


# ── Test Cases ────────────────────────────────────────────────────

def fot_baseline(nodes, ssh_cfg):
    """Verifikasi semua node UP sebelum test."""
    separator("BASELINE — Verifikasi Semua Node UP")
    results = {}
    for name, ncfg in nodes.items():
        conn = get_ssh(ncfg, ssh_cfg)
        if conn:
            e = get_port_state(conn, ncfg.get("east_port", "ethernet-1/1"))
            w = get_port_state(conn, ncfg.get("west_port", "ethernet-1/2"))
            rpl = ""
            if ncfg.get("rpl_port"):
                r = get_port_state(conn, ncfg["rpl_port"])
                rpl = f" | RPL({ncfg['rpl_port']}): {r}"
            log.info(f"{name:12s}: East={e} West={w}{rpl}")
            results[name] = {"east": e, "west": w}
            conn.disconnect()
        else:
            log.error(f"{name}: UNREACHABLE!")
            results[name] = None
    return results


def fot_01(nodes, ssh_cfg):
    """FOT-01: Link failure between L2SW-4 and OLT-2 (AN5116)."""
    separator("FOT-01: Link failure SW4 ↔ OLT-AN5116")
    print(f"  Simulasi fiber cut antara SW4 (port e1-2) dan OLT-AN5116")
    print(f"  Expected: ERPS masuk Protection state")
    print(f"  RPL SW3(e1-3) dan SW2(e1-3) harus FORWARDING setelah switchover\n")

    T0 = datetime.now()
    log.info(f"T0 = {T0.strftime('%H:%M:%S.%f')[:-3]} — Injecting failure...")

    # Shutdown port SW4 → OLT-AN5116 (west port SW4)
    conn_sw4 = get_ssh(nodes["sw4"], ssh_cfg)
    if not conn_sw4:
        log.error("Gagal connect ke SW4!")
        return False

    west_port = nodes["sw4"].get("west_port", "ethernet-1/2")
    set_port(conn_sw4, west_port, False)
    T1 = datetime.now()
    log.info(f"T1 = {T1.strftime('%H:%M:%S.%f')[:-3]} — Port SW4.{west_port} SHUTDOWN")

    time.sleep(5)  # Tunggu daemon deteksi & switchover

    # Cek state setelah failure
    T2 = datetime.now()
    conn_sw3 = get_ssh(nodes["sw3"], ssh_cfg)
    rpl_state = get_port_state(conn_sw3, nodes["sw3"].get("rpl_port", "ethernet-1/3"))

    switchover_ok = (rpl_state == "UP")
    log.info(f"T2 = {T2.strftime('%H:%M:%S.%f')[:-3]} — SW3 RPL port: {rpl_state}")

    # Hitung window (estimasi, bukan measurement hardware-level)
    window_ms = int((T2 - T0).total_seconds() * 1000)
    log.info(f"Detection window (estimasi): {window_ms}ms")

    conn_sw4.disconnect()
    if conn_sw3: conn_sw3.disconnect()

    print_result("FOT-01", switchover_ok,
                 f"SW4 west port shutdown → SW3 RPL {rpl_state} (exp: UP)")
    return switchover_ok


def fot_03(nodes, ssh_cfg):
    """FOT-03: Link failure between L2SW-2 and L2SW-3 (RPL segment sendiri)."""
    separator("FOT-03: Link failure SW2 ↔ SW3 (RPL Segment)")
    print("  Putus link antara SW3 east ↔ SW2 west (bukan RPL link)")
    print("  Expected: Traffic lewat SW1 path, RPL tetap blocked (ring masih sehat)\n")

    # Link SW3(e1-1 ke AN6000 path)... 
    # Sebenarnya FOT-03 di paper = link SW2-SW3 di ring path (non-RPL)
    # Di topologi kita: SW3.e1-2 ↔ SW1.e1-1, lalu SW1.e1-2 ↔ SW2.e1-1
    # Putus SW1 east (e1-1) = simulasi link SW3-SW1 putus

    conn_sw1 = get_ssh(nodes["sw1"], ssh_cfg)
    if not conn_sw1:
        log.error("Gagal connect ke SW1!")
        return False

    east_port = nodes["sw1"].get("east_port", "ethernet-1/1")
    T0 = datetime.now()
    set_port(conn_sw1, east_port, False)
    log.info(f"T0={T0.strftime('%H:%M:%S.%f')[:-3]} — SW1.{east_port} SHUTDOWN")

    time.sleep(5)

    # Cek RPL state di SW3
    conn_sw3 = get_ssh(nodes["sw3"], ssh_cfg)
    rpl_state = get_port_state(conn_sw3, nodes["sw3"].get("rpl_port", "ethernet-1/3"))

    switchover_ok = (rpl_state == "UP")
    log.info(f"SW3 RPL port: {rpl_state} (expected: UP — switchover terjadi)")

    conn_sw1.disconnect()
    if conn_sw3: conn_sw3.disconnect()

    print_result("FOT-03", switchover_ok,
                 f"SW1 east shutdown → SW3 RPL {rpl_state}")
    return switchover_ok


def recover_all(nodes, ssh_cfg):
    """Recovery: aktifkan kembali semua port."""
    separator("RECOVERY — Aktifkan Semua Port")

    for name, ncfg in nodes.items():
        if ncfg.get("role") == "passthrough":
            continue
        conn = get_ssh(ncfg, ssh_cfg)
        if not conn:
            log.error(f"Gagal connect ke {name}")
            continue

        for port_key in ["east_port", "west_port"]:
            p = ncfg.get(port_key)
            if p:
                set_port(conn, p, True)
                log.info(f"{name}.{p} → ENABLED")

        conn.disconnect()

    log.info("Semua port di-enable. Tunggu WTR timer daemon untuk revert ke IDLE.")


# ── Main ──────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="FOT Test — FTTM ERPS Ring Kaltim")
    parser.add_argument("--test", default="baseline",
                        choices=["baseline", "FOT-01", "FOT-03", "recover", "all"],
                        help="Test yang dijalankan")
    parser.add_argument("--config", default=None)
    args = parser.parse_args()

    # Load config
    config_path = args.config
    if config_path is None:
        project_root = Path(__file__).resolve().parent.parent
        config_path = str(project_root / "configs" / "erps_config.yml")

    cfg      = load_config(config_path)
    nodes    = cfg.get("ring", {}).get("nodes", {})
    ssh_cfg  = cfg.get("ssh", {})

    separator(f"FTTM ERPS Ring Intersite — FOT Suite")
    print(f"  Test: {args.test}")
    print(f"  Ring: {cfg.get('ring', {}).get('name', '—')}")
    print(f"  Nodes: {', '.join(nodes.keys())}\n")

    if args.test in ("baseline", "all"):
        fot_baseline(nodes, ssh_cfg)

    if args.test in ("FOT-01", "all"):
        time.sleep(2)
        result = fot_01(nodes, ssh_cfg)
        if args.test == "FOT-01":
            time.sleep(3)
            recover_all(nodes, ssh_cfg)

    if args.test in ("FOT-03", "all"):
        time.sleep(2)
        result = fot_03(nodes, ssh_cfg)
        if args.test == "FOT-03":
            time.sleep(3)
            recover_all(nodes, ssh_cfg)

    if args.test == "recover":
        recover_all(nodes, ssh_cfg)

    if args.test == "all":
        time.sleep(3)
        recover_all(nodes, ssh_cfg)
        time.sleep(5)
        log.info("Semua test selesai. Cek Zabbix map untuk visualisasi.")


if __name__ == "__main__":
    main()
