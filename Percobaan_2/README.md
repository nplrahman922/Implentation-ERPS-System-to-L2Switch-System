# Percobaan 2 — EXP-01: ERPS Enabled in L2SW Only
## Simulasi Containerlab + Zabbix Docker

> **Ref:** Lab Trial Ring Intersite FTTM (Telkom NSA, 2025)  
> **EXP-01 Result (Paper):** ✅ OK — ERPS running normally. OLT and Metro only forward R-APS packet.

---

## 🗺️ Topologi Ring (Sesuai Paper)

```
                         Metro Service (NE8000)
                        /metro-svc (172.20.20.10)\
                   [MSA-1]                   [MSA-2]
                  172.20.20.8               172.20.20.9
                  e1-2 ↕ e1-1            e1-2 ↕ e1-1
             [OLT-1 AN6000]               [OLT-2 AN5116]
              172.20.20.6                  172.20.20.7
              e1-1 ↕ e1-2              e1-1 ↕  e1-2
                   │                            │
               ════╪══════ ERPS RING ═══════════╪═════
               SW3 (RPL Owner)           SW4 (Normal)
               172.20.20.2               172.20.20.5
               e1-1(AN6000) e1-2(SW1)    e1-1(SW2) e1-2(AN5116)
               e1-3 ════════════════════ e1-3   (di SW2!)
               (RPL port — BLOCKED)      
                   │                            │
                SW1 (Normal)              SW2 (RPL Neighbor)
                172.20.20.4               172.20.20.3
               e1-1(SW3) e1-2(SW2)    e1-1(SW1) e1-2(SW4)
               e1-3 ↕ MSA-1            e1-3 ↕ RPL Link ke SW3
               ════╪══════════════════════════════╪════
```

**Ring Order (searah jarum jam):**  
`AN6000 → SW3 → SW1 → SW2 → SW4 → AN5116 → MSA2 → Metro → MSA1 → AN6000`

**RPL Link:** `SW3 (e1-3) ↔ SW2 (e1-3)` — **BLOCKED** di normal state

---

## 📦 Stack Komponen

| Komponen | Image | Harga | Fungsi |
|----------|-------|-------|--------|
| SW1–SW4 (FHS 5800) | `ghcr.io/nokia/srlinux:latest` | 🟢 GRATIS | Simulasi L2 Switch ERPS |
| OLT-1 AN6000 | `ghcr.io/nokia/srlinux:latest` | 🟢 GRATIS | Simulasi OLT (pass-through) |
| OLT-2 AN5116 | `ghcr.io/nokia/srlinux:latest` | 🟢 GRATIS | Simulasi OLT (pass-through) |
| MSA-1 & MSA-2 (NE40) | `ghcr.io/nokia/srlinux:latest` | 🟢 GRATIS | Simulasi Metro Access |
| Metro Service (NE8000) | `ghcr.io/nokia/srlinux:latest` | 🟢 GRATIS | Simulasi Metro Backbone |
| Zabbix Server | `zabbix/zabbix-server-mysql:7.0` | 🟢 GRATIS | Network monitoring |
| Zabbix Web UI | `zabbix/zabbix-web-nginx-mysql:7.0` | 🟢 GRATIS | Dashboard web |
| Database | `mariadb:10.11` | 🟢 GRATIS | DB (open-source MySQL) |

> ℹ️ **Nokia SR Linux** tersedia gratis untuk lab/edukatif via Community License.  
> Download: `docker pull ghcr.io/nokia/srlinux:latest`  
> Ref: https://learn.srlinux.dev/

---

## 🚀 Cara Menjalankan Percobaan

### Prasyarat

```bash
# Install containerlab
bash -c "$(curl -sL https://get.containerlab.dev)"

# Verifikasi
containerlab version
docker --version
```

### Step 1: Deploy Containerlab Ring

```bash
cd /home/enbee/network-lab/Percobaan_2

# Deploy topologi (9 node Nokia SR Linux)
sudo containerlab deploy --topo fttm-erps.clab.yml

# Verifikasi semua node UP
sudo containerlab inspect --topo fttm-erps.clab.yml
```

Output yang diharapkan — semua node STATUS: running:
```
╭──────────────────────────────────────────────────────────────────╮
│   Name          │ Kind         │ State   │ IPv4 Address          │
├──────────────────────────────────────────────────────────────────┤
│ sw3             │ nokia_srl    │ running │ 172.20.20.2/24        │
│ sw2             │ nokia_srl    │ running │ 172.20.20.3/24        │
│ sw1             │ nokia_srl    │ running │ 172.20.20.4/24        │
│ sw4             │ nokia_srl    │ running │ 172.20.20.5/24        │
│ olt-an6000      │ nokia_srl    │ running │ 172.20.20.6/24        │
│ olt-an5116      │ nokia_srl    │ running │ 172.20.20.7/24        │
│ msa1            │ nokia_srl    │ running │ 172.20.20.8/24        │
│ msa2            │ nokia_srl    │ running │ 172.20.20.9/24        │
│ metro-svc       │ nokia_srl    │ running │ 172.20.20.10/24       │
╰──────────────────────────────────────────────────────────────────╯
```

### Step 2: Deploy Zabbix Docker Stack

```bash
cd /home/enbee/network-lab/Percobaan_2/zabbix-docker

# PENTING: containerlab harus sudah jalan dulu (Step 1)
# karena kita pakai network yang sama: clab-fttm-erps-ring

docker compose up -d

# Tunggu Zabbix siap (butuh ~2 menit pertama kali)
docker compose logs -f zabbix-server | grep "Zabbix Server started"
```

### Step 3: Setup Monitoring Zabbix & Virtual Environment

Sangat disarankan (dan di beberapa sistem Linux modern, diwajibkan) untuk menggunakan Python *Virtual Environment* (venv) agar instalasi paket tidak bentrok.

```bash
cd /home/enbee/network-lab/Percobaan_2

# Buat dan aktifkan virtual environment (venv)
python3 -m venv venv
source venv/bin/activate

# Install dependencies ke dalam venv
pip install requests pyyaml netmiko

# Auto-setup hosts & network map via Zabbix API
python3 scripts/setup_zabbix.py --wait
```

Akses Zabbix UI: **http://localhost:8080**  
Login: `Admin` / `zabbix`  
Network Map: **Monitoring > Maps > FTTM Ring Intersite — ERPS Topology**

> **💡 Catatan Port Zabbix:** Jika kamu tidak bisa mengakses Zabbix di browser, port tersebut mungkin sedang digunakan aplikasi lain atau belum terekspos. Untuk memastikannya, jalankan perintah `docker ps | grep zabbix-web` di terminal. Kamu akan melihat mapping port yang aktif (misal: `0.0.0.0:8080->8080/tcp`). Jika port bentrok, kamu bisa mengubahnya di file `Percobaan_2/zabbix-docker/docker-compose.yml` pada bagian `ports: - "8080:8080"`.

### Step 4: Jalankan ERPS Daemon (di terminal terpisah, satu per node)

```bash
# Terminal 1 — SW3 (RPL Owner): mem-BLOCK RPL port saat normal
python3 scripts/erps_daemon.py --node sw3

# Terminal 2 — SW2 (RPL Neighbor): juga BLOCK RPL port
python3 scripts/erps_daemon.py --node sw2

# Terminal 3 — SW1 (Normal node)
python3 scripts/erps_daemon.py --node sw1

# Terminal 4 — SW4 (Normal node)  
python3 scripts/erps_daemon.py --node sw4

# OLT dan MSA: tidak perlu daemon (pass-through), opsional:
# python3 scripts/erps_daemon.py --node olt-an6000
```

### Step 5: Jalankan Interactive Test (Otomatis FOT)

Sekarang kamu dapat menjalankan tes fasa Baseline, FOT-01, FOT-03, dan Recovery secara interaktif melalui satu skrip saja:

```bash
python3 scripts/run_exp01_interactive.py
```

Skrip ini akan memandu jalannya percobaan selangkah demi selangkah dan akan menampilkan kesimpulan beserta pembanding pada akhirnya.

---

## 📊 VLAN Plan (Sesuai Paper)

| VLAN | Nama | Keterangan | Melewati L2SW |
|------|------|------------|---------------|
| **20** | CTRL-VLAN | ERPS R-APS Control | ✅ Ya |
| **28** | NodeB-Site-A | NodeB traffic (AN6000 side) | ✅ Ya |
| **73** | NodeB-Site-B | NodeB traffic (AN5116 side) | ✅ Ya |
| **110** | NodeB-Voice | Voice, tidak lewat L2SW ring | ❌ Hanya OLT |
| **111** | NodeB-Data | LTE Data, tidak lewat L2SW ring | ❌ Hanya OLT |
| **2250** | FTTx-BB | Broadband, tidak lewat L2SW ring | ❌ Hanya OLT |

---

## 🧪 Test Matrix (dari Paper)

| Test ID | Deskripsi | Expected | Script |
|---------|-----------|----------|--------|
| EXP-01 | ERPS L2SW only | RPL blocked, ring stable | `fot_test.py --test baseline` |
| FOT-01 | Link SW4 ↔ OLT-AN5116 | Protection state, RPL unblock | `fot_test.py --test FOT-01` |
| FOT-02 | Link SW4 ↔ SW3 area | Protection state | (manual) |
| FOT-03 | Link SW2 ↔ SW3 | Protection state | `fot_test.py --test FOT-03` |
| FOT-04 | Link Metro ↔ OLT | Protection state | (manual) |
| FOT-05 | Link L2SW ↔ OLT | Protection state | (manual) |
| FOT-06 | Topology O failure | Protection state | (manual) |

---

## 🛑 Stop & Cleanup

```bash
# Stop Zabbix
cd /home/enbee/network-lab/Percobaan_2/zabbix-docker
docker compose down

# Destroy containerlab
cd /home/enbee/network-lab/Percobaan_2
sudo containerlab destroy --topo fttm-erps.clab.yml
```

---

## 📁 Struktur File

```
Percobaan_2/
├── fttm-erps.clab.yml          ← Topologi Containerlab (9 node)
├── configs/
│   └── erps_config.yml         ← Konfigurasi ring (IP, role, port)
├── scripts/
│   ├── erps_daemon.py          ← ERPS state machine daemon
│   ├── fot_test.py             ← Automasi Failover Test
│   └── setup_zabbix.py         ← Setup Zabbix via API
├── zabbix-docker/
│   └── docker-compose.yml      ← Zabbix monitoring stack
└── README.md                   ← File ini
```

---

## ➡️ Lanjut ke Percobaan 3

Setelah EXP-01 selesai, lanjut ke **Percobaan_3** (EXP-02):
- Aktifkan ERPS pada OLT-AN6000 dan OLT-AN5116 (role=none)
- Sesuai EXP-02 di paper: "ERPS enabled in L2SW and OLT"
