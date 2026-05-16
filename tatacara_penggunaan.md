# 📖 Tata Cara Penggunaan Lab ERPS Kaltim Metro Ethernet

## Implementasi Fitur ERPS pada L2 Switch dengan Monitoring Zabbix

**Environment:** Docker on WSL2 (Windows Subsystem for Linux)

---

## Daftar Isi

1. [Prasyarat](#1-prasyarat)
2. [Arsitektur & Topologi](#2-arsitektur--topologi)
3. [Setup Awal](#3-setup-awal)
4. [Registrasi Host di Zabbix](#4-registrasi-host-di-zabbix)
5. [Menjalankan ERPS Daemon](#5-menjalankan-erps-daemon)
6. [Test Perbandingan ERPS](#6-test-perbandingan-erps)
7. [Monitoring via Zabbix Map](#7-monitoring-via-zabbix-map)
8. [Troubleshooting](#8-troubleshooting)

---

## 1. Prasyarat

### Software yang Dibutuhkan

| Software           | Versi  | Fungsi                      |
| ------------------ | ------ | --------------------------- |
| **WSL2** (Ubuntu)  | 22.04+ | Environment Linux           |
| **Docker Desktop** | 4.x+   | Container runtime (via WSL) |
| **Containerlab**   | 0.75+  | Network lab emulator        |
| **Python 3**       | 3.10+  | ERPS daemon & test script   |
| **Zabbix**         | 7.4.x  | Network monitoring & map    |

### Python Libraries

| Library     | Fungsi                                 |
| ----------- | -------------------------------------- |
| **Netmiko** | SSH connection ke Nokia SR Linux       |
| **Jinja2**  | Template konfigurasi CLI               |
| **PyYAML**  | Membaca konfigurasi topologi dari YAML |

### Instalasi Containerlab (jika belum ada)

```bash
# Di dalam WSL Ubuntu
bash -c "$(curl -sL https://get.containerlab.dev)"
```

### Setup Python Virtual Environment

```bash
cd ~/network-lab

# Install python3-venv jika belum ada
sudo apt install python3-full python3-venv -y

# Buat virtual environment
python3 -m venv venv

# Aktifkan virtual environment
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

> [!IMPORTANT]
> Setiap kali membuka terminal baru, aktifkan venv terlebih dahulu:
> `source ~/network-lab/venv/bin/activate`

### Verifikasi Instalasi

```bash
docker --version
clab version
python3 --version
pip list | grep -E "netmiko|jinja2|PyYAML"
```

---

## 2. Arsitektur & Topologi

### Konsep ERPS (Ethernet Ring Protection Switching)

```
ERPS adalah protokol proteksi ring di Layer 2 yang:
  ✓ Memblok satu link (RPL) untuk mencegah loop
  ✓ Mendeteksi kegagalan link secara otomatis
  ✓ Melakukan switchover ke backup path dalam hitungan detik
  ✓ Melakukan revert otomatis setelah WTR (Wait-To-Restore) timer
```

### Topologi Ring Kaltim

```mermaid
graph LR
    subgraph Ring["ERPS Ring - Kaltim Metro Ethernet"]
        BPN["sw-bpn\nBalikpapan\n172.20.20.2\n🟢 ERPS Daemon"]
        SMD["sw-smd\nSamarinda\n172.20.20.3\n🔴 Tanpa ERPS"]
        BTG["sw-btg\nBontang\n172.20.20.4"]
    end

    BPN -- "e1-1 ↔ e1-1\nPrimary Link" --> SMD
    SMD -- "e1-2 ↔ e1-1\nPrimary Link" --> BTG
    BTG -. "e1-2 ↔ e1-2\nRPL (Backup)\nNormal: BLOCKED" .-> BPN

    style BPN fill:#006633,stroke:#00ff77,color:#fff
    style SMD fill:#993300,stroke:#ff6644,color:#fff
    style BTG fill:#333366,stroke:#6688cc,color:#fff
```

### IP Address Plan

| Container     | IP           | Subnet | Fungsi                         |
| ------------- | ------------ | ------ | ------------------------------ |
| sw-bpn        | 172.20.20.2  | /24    | Switch Balikpapan (ERPS aktif) |
| sw-smd        | 172.20.20.3  | /24    | Switch Samarinda (tanpa ERPS)  |
| sw-btg        | 172.20.20.4  | /24    | Switch Bontang                 |
| zabbix-db     | 172.20.20.10 | /24    | MySQL Database                 |
| zabbix-server | 172.20.20.11 | /24    | Zabbix Server                  |
| zabbix-web    | 172.20.20.12 | /24    | Zabbix Web UI                  |

### Struktur File Project

```
network-lab/
├── Kaltim-test.clab.yml              # Topologi containerlab
├── requirements.txt                  # Python dependencies
├── venv/                             # Python virtual environment
├── start-clab.sh                     # Script untuk start topology lab
├── stop-clab.sh                      # Script untuk stop topology lab
├── netns_fix.sh                      # Script fix network namespace (WSL/Docker)
├── configs/
│   ├── erps_config.yml               # ⭐ Konfigurasi ERPS (PyYAML)
│   ├── templates/                    # Template Jinja2 untuk CLI
│   └── generated/                    # Folder hasil render config
├── assets/                           # Folder untuk menyimpan file aset
├── scripts/
│   ├── erps_daemon.py                # ⭐ ERPS daemon (Netmiko + Jinja2 + PyYAML)
│   ├── erps_comparison_test.py       # ⭐ Test perbandingan (Python/Netmiko)
│   ├── man-simulation.sh             # Script simulasi manual
│   └── manage_real_erps.py           # Script manajemen ERPS real
└── zabbix-docker/
    ├── docker-compose.yaml           # Docker Compose Zabbix
    ├── zabbix-start.sh               # Script start stack Zabbix
    ├── zabbix-stop.sh                # Script stop stack Zabbix
    ├── setup-zabbix-hosts-ICMP.sh    # ⭐ Registrasi host & Map via ICMP
    ├── setup-zabbix-hosts-SNMP.sh    # Registrasi host via SNMP (Experimental)
    └── update-map-triggers.sh        # Update trigger pada map Zabbix
```

### Tech Stack Automasi

| Teknologi   | Kegunaan                                        |
| ----------- | ----------------------------------------------- |
| **Netmiko** | SSH persistent connection ke Nokia SR Linux     |
| **Jinja2**  | Templating perintah CLI (reusable & extensible) |
| **PyYAML**  | Konfigurasi terpusat di `erps_config.yml`       |

---

## 3. Cara Menjalankan & Mematikan Lab (Start / Stop)

### 🟢 Cara Menghidupkan (Start) Project

Lakukan secara berurutan di **terminal WSL**:

1. **Deploy Topologi Switch (Containerlab)**

   ```bash
   cd ~/network-lab
   bash start-clab.sh
   ```

2. **Jalankan Zabbix Stack**

   ```bash
   cd ~/network-lab/zabbix-docker
   bash zabbix-start.sh
   ```

   _Tunggu sekitar 60 detik sampai Zabbix Web berstatus healthy._

3. **Verifikasi Start**
   ```bash
   docker ps --format "table {{.Names}}\t{{.Status}}"
   ```
   _Pastikan 3 node `clab-kaltim-erps-*` dan 3 node `zabbix-*` berstatus Up._

> [!NOTE]
> Deploy containerlab **sebelum** Zabbix karena Zabbix membutuhkan Docker network `clab` yang dibuat oleh containerlab.

---

### 🔴 Cara Mematikan (Stop) Project

1. **Stop Zabbix Stack**

   ```bash
   cd ~/network-lab/zabbix-docker
   bash zabbix-stop.sh
   ```

2. **Destroy Topologi Switch**

   ```bash
   cd ~/network-lab
   bash stop-clab.sh
   ```

3. **Verifikasi Stop**
   ```bash
   docker ps
   ```
   _Pastikan tidak ada lagi container yang berhubungan dengan project ini._

---

## 4. Registrasi Host di Zabbix

### Step 4.1: Daftarkan Host via Script

```bash
cd ~/network-lab/zabbix-docker
bash setup-zabbix-hosts-ICMP.sh
```

Script ini mendaftarkan:

- **sw-bpn** (172.20.20.2)
- **sw-smd** (172.20.20.3)
- **sw-btg** (172.20.20.4)
- **sw-me-kaltim** (172.20.20.7)
- **Map Name:** Kaltim ERPS Ring - Metro Ethernet
- **Host Group:** Kaltim ERPS Ring

### Step 4.3: Verifikasi di Browser

1. Buka **http://localhost:8080**
2. Login: `Admin` / `zabbix`
3. Navigasi ke **Monitoring → Hosts** — pastikan 3 host terdaftar
4. Navigasi ke **Monitoring → Maps** — pastikan map "Kaltim ERPS Ring - Metro Ethernet" ada

---

## 5. Menjalankan ERPS Daemon

### Konsep

```
┌─────────────────────────────────────────────────────────────┐
│                     ERPS State Machine                      │
│                                                             │
│   ┌──────┐  Link DOWN   ┌────────────┐                     │
│   │ IDLE │ ──────────→  │ PROTECTION │                     │
│   │      │              │            │                     │
│   │ RPL: │  WTR Done    │ RPL:       │  Link UP            │
│   │BLOCK │ ←─────────── │ FORWARD    │ ──────→ RECOVERING  │
│   └──────┘              └────────────┘   (WTR timer start) │
│                                                             │
│   IDLE       = Normal, primary aktif, RPL blocked           │
│   PROTECTION = Failure, backup path aktif                   │
│   RECOVERING = Primary kembali, tunggu WTR selesai          │
└─────────────────────────────────────────────────────────────┘
```

### Jalankan ERPS Daemon di sw-bpn

> [!IMPORTANT]
> Buka **terminal WSL baru** (terpisah) untuk menjalankan daemon. Daemon harus tetap berjalan selama pengujian.

```bash
# Terminal 1: Aktifkan venv & jalankan ERPS Daemon
source ~/network-lab/venv/bin/activate
python3 scripts/erps_daemon.py --switch sw-bpn
```

### Output Normal (IDLE State)

```
20:47:22 [ERPS] INFO  Config loaded: erps_config.yml
20:47:22 [ERPS] INFO  Jinja2 templates loaded from: .../configs/templates
20:47:22 [ERPS] INFO  Connecting SSH → 172.20.20.2 ...
20:47:22 [ERPS] INFO  SSH connected to 172.20.20.2 ✓
20:47:22 [ERPS] INFO  ERPS Daemon starting pada sw-bpn
20:47:22 [ERPS] INFO    Transport    : SSH/Netmiko (nokia_srl)
20:47:30 [ERPS] INFO  Setting ethernet-1/2 admin-state → disable
20:47:38 [ERPS] INFO  Verification — RPL     ethernet-1/2: down
20:47:38 [ERPS] INFO  RPL port berhasil di-BLOCK ✓
20:47:38 [ERPS] INFO  Ring state: IDLE — normal operation

  ┌─────────────────────────────────────────┐
  │ Switch: sw-bpn          State: IDLE        │
  ├─────────────────────────────────────────┤
  │ Primary (ethernet-1/1): 🟢 UP               │
  │ RPL     (ethernet-1/2): 🔴 BLOCKED          │
  ├─────────────────────────────────────────┤
  │ Switchovers: 0      Recoveries: 0    │
  │ Transport : SSH/Netmiko                │
  └─────────────────────────────────────────┘
```

### Parameter ERPS Daemon

| Parameter    | Default | Sumber            | Penjelasan                    |
| ------------ | ------- | ----------------- | ----------------------------- |
| `--switch`   | sw-bpn  | CLI               | Nama switch                   |
| `--config`   | auto    | CLI               | Path ke config YAML           |
| `--interval` | 2.0     | `erps_config.yml` | Interval cek status (detik)   |
| `--wtr`      | 10.0    | `erps_config.yml` | Wait-To-Restore timer (detik) |

> [!TIP]
> Semua konfigurasi (IP, password, port, timer) terpusat di `configs/erps_config.yml`. Tidak perlu edit script Python.

---

## 6. Test Perbandingan ERPS

### Tujuan Test

Membandingkan perilaku switch **DENGAN ERPS daemon** (sw-bpn) vs **TANPA ERPS** (sw-smd) saat terjadi link failure.

### Persiapan: 2 Terminal WSL

````carousel
**Terminal 1 — ERPS Daemon (biarkan berjalan)**

```bash
source ~/network-lab/venv/bin/activate
python3 scripts/erps_daemon.py --switch sw-bpn
```
<!-- slide -->
**Terminal 2 — Test Perbandingan**

```bash
source ~/network-lab/venv/bin/activate
python3 scripts/erps_comparison_test.py
```
````

### Alur Test

#### Step 1: Baseline — Semua Normal

Semua link UP, RPL port di sw-bpn diblock oleh daemon.

```
Port Status:
sw-bpn     e1-1: UP     e1-2: DOWN    ← RPL blocked ✓
sw-smd     e1-1: UP     e1-2: UP
sw-btg     e1-1: UP     e1-2: DOWN
```

#### Step 2: Test sw-bpn (DENGAN ERPS)

Simulasi fiber cut antara BPN dan SMD (dilakukan otomatis via SSH/Netmiko):

**Yang terjadi:**

1. Test script disable `ethernet-1/1` di sw-smd via SSH
2. Link e1-1 di sw-bpn menjadi `oper-state: down`
3. ERPS daemon mendeteksi dalam ~2-4 detik
4. Daemon otomatis **unblock RPL port** (e1-2) via SSH
5. Traffic BPN↔BTG tetap terhubung via backup path

```
Setelah ERPS Switchover:
  sw-bpn ══╳ PUTUS ╳══ sw-smd ══════════ sw-btg
     └═════════(e1-2 AKTIF!)══════════════┘
```

#### Step 3: Test sw-smd (TANPA ERPS)

Simulasi fiber cut antara SMD dan BTG:

**Yang terjadi:**

1. Test script disable `ethernet-1/1` di sw-btg via SSH
2. **TIDAK ADA daemon** yang mendeteksi
3. **TIDAK ADA switchover** otomatis
4. sw-smd **TERISOLASI** dari sw-btg

```
Tanpa ERPS:
  sw-bpn ══════════ sw-smd ══╳ PUTUS ╳══ sw-btg
     └═══════(tetap BLOCKED)══════════════┘
  ⚠ sw-smd tidak bisa reroute!
```

### Hasil Perbandingan

| Aspek               | sw-bpn (ERPS ✅)     | sw-smd (Tanpa ❌)          |
| ------------------- | -------------------- | -------------------------- |
| **Deteksi failure** | Otomatis (~2-4s)     | Tidak ada                  |
| **Switchover**      | RPL auto-unblock     | Tidak terjadi              |
| **Downtime**        | ~2-5 detik           | Permanen sampai manual fix |
| **Recovery**        | Otomatis (WTR timer) | Harus konfigurasi manual   |
| **Loop prevention** | RPL blocking         | Tidak ada mekanisme        |
| **Transport**       | SSH/Netmiko          | —                          |

> [!CAUTION]
> Tanpa ERPS, saat terjadi link failure, switch tidak bisa otomatis beralih ke jalur backup. Node yang terkena **terisolasi** dan traffic **terputus** sampai ada intervensi manual dari teknisi.

---

## 7. Monitoring via Zabbix Map

### Akses Zabbix

- **URL**: http://localhost:8080
- **Login**: Admin / zabbix
- **Map**: Monitoring → Maps → Kaltim ERPS Ring - Metro Ethernet

### Indikator Warna Map

| Warna Ikon | Arti                         |
| ---------- | ---------------------------- |
| 🟢 Hijau   | Host UP — ICMP ping berhasil |
| 🔴 Merah   | Host DOWN — ICMP ping gagal  |
| 🟡 Orange  | Warning — partial failure    |

### Skenario yang Bisa Diuji Manual

```bash
# Matikan switch Samarinda → lihat map berubah merah
docker stop clab-kaltim-erps-sw-smd

# Tunggu ~60s untuk Zabbix mendeteksi, lalu cek map

# Hidupkan kembali
docker start clab-kaltim-erps-sw-smd
```

> [!TIP]
> Zabbix ICMP check default interval adalah 60 detik. Untuk deteksi lebih cepat, edit host di Zabbix → klik template ICMP Ping → ubah update interval ke **30s**.

---

## 8. Troubleshooting

### Masalah: `pip install` error "externally-managed-environment"

**Penyebab:** Ubuntu 23.04+ melarang install pip langsung ke sistem (PEP 668).

**Solusi:** Gunakan virtual environment:

```bash
cd ~/network-lab
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Masalah: Zabbix error "network clab not found"

**Penyebab:** Docker network `clab` belum dibuat karena containerlab belum di-deploy.

**Solusi:** Deploy containerlab **sebelum** menjalankan Zabbix:

```bash
cd ~/network-lab
bash start-clab.sh
cd zabbix-docker && bash zabbix-start.sh
```

### Masalah: Container SR Linux langsung exit

```bash
# Destroy dan deploy ulang menggunakan script
bash stop-clab.sh
bash start-clab.sh
```

### Masalah: ERPS daemon warning "RPL port masih UP setelah disable!"

**Penyebab:** Koneksi SSH atau perintah CLI tidak ter-apply.

**Solusi:** Pastikan menggunakan versi terbaru `erps_daemon.py` yang menggunakan `send_command_timing()` (bukan `send_config_set()`). Verifikasi di log:

```
Verification — RPL     ethernet-1/2: down
RPL port berhasil di-BLOCK ✓        ← Ini yang benar
```

### Masalah: ERPS daemon langsung masuk PROTECTION saat start

**Penyebab:** Interface masih disabled dari test sebelumnya.

**Solusi:** Reset interface via SSH manual:

```bash
source ~/network-lab/venv/bin/activate
python3 -c "
from netmiko import ConnectHandler
for ip in ['172.20.20.2', '172.20.20.3', '172.20.20.4']:
    conn = ConnectHandler(device_type='nokia_srl', host=ip, username='admin', password='NokiaSrl1!')
    conn.send_command_timing('enter candidate')
    conn.send_command_timing('set / interface ethernet-1/1 admin-state enable')
    conn.send_command_timing('set / interface ethernet-1/2 admin-state enable')
    conn.send_command_timing('commit now')
    conn.disconnect()
    print(f'{ip} ✓ interfaces reset')
"
```

---

## ⚡ Quick Reference Card

| Aksi             | Perintah                                         |
| ---------------- | ------------------------------------------------ |
| Aktifkan venv    | `source ~/network-lab/venv/bin/activate`         |
| Deploy Lab       | `bash start-clab.sh`                             |
| Destroy Lab      | `bash stop-clab.sh`                              |
| Start Zabbix         | `cd zabbix-docker && bash zabbix-start.sh`            |
| Stop Zabbix          | `cd zabbix-docker && bash zabbix-stop.sh`             |
| Register hosts & Map | `cd zabbix-docker && bash setup-zabbix-hosts-ICMP.sh` |
| **ERPS daemon**      | `python3 scripts/erps_daemon.py --switch sw-bpn`      |
| **Test ERPS**        | `python3 scripts/erps_comparison_test.py`             |
| Zabbix Web           | http://localhost:8080 (Admin/zabbix)                  |
| Reset interfaces     | Lihat troubleshooting di atas                         |