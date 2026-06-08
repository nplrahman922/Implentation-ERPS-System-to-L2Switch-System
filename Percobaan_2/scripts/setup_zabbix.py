#!/usr/bin/env python3
"""
Setup Zabbix via API — FTTM ERPS Ring Intersite Kaltim
=======================================================
Mendaftarkan semua 9 node containerlab ke Zabbix secara otomatis:
  - Membuat host group
  - Mendaftarkan host (sw3, sw2, sw1, sw4, olt-an6000, olt-an5116, msa1, msa2, metro-svc)
  - Assign template monitoring
  - Membuat network map (visual ring topology)
  - Setup trigger untuk ERPS state change

Cara pakai:
  python3 setup_zabbix.py --wait   (tunggu Zabbix siap dulu)
  python3 setup_zabbix.py          (langsung setup)
"""

import time
import sys
import json
import argparse
from pathlib import Path

try:
    import requests
    import yaml
except ImportError:
    sys.exit("pip install requests pyyaml")

ZABBIX_URL   = "http://localhost:8080"
ZABBIX_USER  = "Admin"
ZABBIX_PASS  = "zabbix"

# Definisi node & posisi di network map Zabbix
# Koordinat (x, y) dalam pixel untuk map layout ring
NODE_LAYOUT = {
    "sw3":        {"x": 400, "y": 200,  "color": "#FF6600", "label": "SW3\n(RPL Owner)"},
    "sw2":        {"x": 700, "y": 200,  "color": "#FF9900", "label": "SW2\n(RPL Neighbor)"},
    "sw1":        {"x": 400, "y": 350,  "color": "#0066CC", "label": "SW1\n(Normal)"},
    "sw4":        {"x": 700, "y": 350,  "color": "#0066CC", "label": "SW4\n(Normal)"},
    "olt-an6000": {"x": 200, "y": 200,  "color": "#009900", "label": "OLT-1\nAN6000"},
    "olt-an5116": {"x": 900, "y": 200,  "color": "#009900", "label": "OLT-2\nAN5116"},
    "msa1":       {"x": 200, "y": 100,  "color": "#666666", "label": "MSA-1\n(NE40)"},
    "msa2":       {"x": 900, "y": 100,  "color": "#666666", "label": "MSA-2\n(NE40)"},
    "metro-svc":  {"x": 550, "y": 50,   "color": "#333333", "label": "Metro\n(NE8000)"},
}


class ZabbixAPI:
    def __init__(self, url, user, password):
        self.url     = f"{url}/api_jsonrpc.php"
        self.auth    = None
        self.user    = user
        self.password = password
        self.request_id = 1

    def call(self, method, params={}):
        data = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
            "id": self.request_id,
        }
        if self.auth:
            data["auth"] = self.auth

        self.request_id += 1
        resp = requests.post(
            self.url,
            headers={"Content-Type": "application/json"},
            json=data,
            timeout=30
        )
        resp.raise_for_status()
        result = resp.json()
        if "error" in result:
            raise Exception(f"Zabbix API error: {result['error']}")
        return result.get("result")

    def login(self):
        result = self.call("user.login", {
            "username": self.user,
            "password": self.password
        })
        self.auth = result
        print(f"[OK] Login Zabbix berhasil")
        return result


def wait_for_zabbix(url, max_wait=300):
    """Tunggu Zabbix web siap."""
    print(f"Menunggu Zabbix siap di {url}...")
    for i in range(max_wait // 5):
        try:
            r = requests.get(f"{url}/api_jsonrpc.php", timeout=5)
            if r.status_code == 200:
                print(f"[OK] Zabbix siap! ({i*5}s)")
                return True
        except Exception:
            pass
        print(f"  ... {i*5}s / {max_wait}s", end="\r")
        time.sleep(5)
    return False


def setup_hosts(api, nodes):
    """Daftarkan semua node sebagai host Zabbix."""
    print("\n[+] Membuat host group 'FTTM ERPS Ring Kaltim'...")

    # Buat host group
    try:
        grp = api.call("hostgroup.create", {"name": "FTTM ERPS Ring Kaltim"})
        group_id = grp["groupids"][0]
        print(f"  Host group dibuat (ID: {group_id})")
    except Exception:
        # Mungkin sudah ada
        groups = api.call("hostgroup.get", {"filter": {"name": "FTTM ERPS Ring Kaltim"}})
        group_id = groups[0]["groupid"]
        print(f"  Host group sudah ada (ID: {group_id})")

    # Template default SR Linux (SNMP monitoring)
    templates = api.call("template.get", {
        "filter": {"host": ["Linux by SNMP", "Network interfaces by SNMP"]}
    })
    template_ids = [{"templateid": t["templateid"]} for t in templates]

    host_ids = {}
    for name, ncfg in nodes.items():
        ip = ncfg["host"]
        role = ncfg.get("role", "normal")
        print(f"  Mendaftar host: {name} ({ip}) — role: {role}...")
        try:
            result = api.call("host.create", {
                "host": name,
                "name": f"{name} ({role})",
                "interfaces": [{
                    "type": 2,       # SNMP
                    "main": 1,
                    "useip": 1,
                    "ip": ip,
                    "dns": "",
                    "port": "161",
                    "details": {
                        "version": "2",
                        "bulk": "1",
                        "community": "public"
                    }
                }],
                "groups": [{"groupid": group_id}],
                "templates": template_ids,
                "description": ncfg.get("description", name),
                "tags": [
                    {"tag": "erps_role", "value": role},
                    {"tag": "project", "value": "fttm-erps-kaltim"},
                ]
            })
            hid = result["hostids"][0]
            host_ids[name] = hid
            print(f"  → {name} terdaftar (hostid: {hid})")
        except Exception as e:
            print(f"  [!] {name}: {e}")
            # Coba ambil ID jika sudah ada
            try:
                existing = api.call("host.get", {"filter": {"host": name}})
                if existing:
                    host_ids[name] = existing[0]["hostid"]
                    print(f"  → {name} sudah ada (hostid: {host_ids[name]})")
            except Exception:
                pass

    return group_id, host_ids


def create_network_map(api, host_ids):
    """Buat network map visual di Zabbix."""
    print("\n[+] Membuat network map 'FTTM Ring Intersite — ERPS Topology'...")

    # Buat element nodes
    elements = []
    idx = 1
    for name, layout in NODE_LAYOUT.items():
        if name in host_ids:
            elements.append({
                "selementid": idx,
                "elementtype": 0,  # host
                "elements": [{"hostid": host_ids[name]}],
                "x": layout["x"],
                "y": layout["y"],
                "label": layout["label"],
                "iconid_off": 0,
            })
            idx += 1

    # Buat koneksi ring (links)
    links = [
        # Ring path
        ("olt-an6000", "sw3"),
        ("sw3", "sw1"),
        ("sw1", "sw2"),
        ("sw2", "sw4"),
        ("sw4", "olt-an5116"),
        ("olt-an5116", "msa2"),
        ("msa2", "metro-svc"),
        ("metro-svc", "msa1"),
        ("msa1", "olt-an6000"),
        # RPL link (ditampilkan merah di map)
        ("sw3", "sw2"),
        # Uplinks
        ("msa1", "sw1"),
        ("msa2", "sw4"),
    ]

    # Build element index
    elem_by_name = {name: i+1 for i, name in enumerate(NODE_LAYOUT.keys())}

    map_links = []
    for src, dst in links:
        if src in elem_by_name and dst in elem_by_name:
            is_rpl = (src == "sw3" and dst == "sw2")
            map_links.append({
                "selementid1": elem_by_name[src],
                "selementid2": elem_by_name[dst],
                "drawtype": 2 if is_rpl else 0,  # dashed jika RPL
                "color": "FF0000" if is_rpl else "000099",
                "label": "RPL (BLOCKED)" if is_rpl else "",
            })

    try:
        result = api.call("map.create", {
            "name": "FTTM Ring Intersite — ERPS Topology",
            "width": 1200,
            "height": 600,
            "label_type": 0,
            "selements": elements,
            "links": map_links,
        })
        print(f"  Network map dibuat (ID: {result['sysmapids'][0]})")
        return result['sysmapids'][0]
    except Exception as e:
        print(f"  [!] Map creation: {e}")
        return None


def main():
    parser = argparse.ArgumentParser(description="Setup Zabbix untuk FTTM ERPS Monitor")
    parser.add_argument("--wait", action="store_true",
                        help="Tunggu Zabbix siap sebelum setup")
    parser.add_argument("--url", default=ZABBIX_URL)
    parser.add_argument("--config", default=None)
    args = parser.parse_args()

    # Load config
    config_path = args.config
    if config_path is None:
        project_root = Path(__file__).resolve().parent.parent
        config_path = str(project_root / "configs" / "erps_config.yml")

    with open(config_path) as f:
        cfg = yaml.safe_load(f)
    nodes = cfg.get("ring", {}).get("nodes", {})

    print("=" * 60)
    print("  Zabbix Setup — FTTM ERPS Ring Intersite Kaltim")
    print("=" * 60)

    if args.wait:
        if not wait_for_zabbix(args.url):
            sys.exit("[ERROR] Zabbix tidak kunjung siap!")
        time.sleep(10)

    # Connect ke Zabbix API
    api = ZabbixAPI(args.url, ZABBIX_USER, ZABBIX_PASS)
    try:
        api.login()
    except Exception as e:
        sys.exit(f"[ERROR] Login gagal: {e}\nPastikan Zabbix sudah running: {args.url}")

    # Setup hosts
    group_id, host_ids = setup_hosts(api, nodes)

    # Create map
    create_network_map(api, host_ids)

    print(f"\n{'='*60}")
    print(f"  Setup selesai!")
    print(f"  Hosts terdaftar: {len(host_ids)}")
    print(f"  Akses Zabbix  : {args.url}")
    print(f"  Login         : Admin / zabbix")
    print(f"  Network Map   : Monitoring > Maps > FTTM Ring Intersite")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
