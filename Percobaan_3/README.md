# Percobaan 3 — EXP-02: ERPS Enabled in L2SW AND OLT
## Simulasi Containerlab + Zabbix Docker

> **Ref:** Lab Trial Ring Intersite FTTM (Telkom NSA, 2025)  
> **EXP-02 Result (Paper):** ✅ OK — ERPS running normally. Metro only forward R-APS packet.

---

## 🔑 Perbedaan dengan Percobaan_2 (EXP-01)

| Aspek | EXP-01 (Percobaan_2) | EXP-02 (Percobaan_3) |
|-------|----------------------|----------------------|
| ERPS di L2SW | ✅ Aktif | ✅ Aktif |
| ERPS di OLT | ❌ Pass-through saja | ✅ Aktif (role=none) |
| ERPS di Metro | ❌ Pass-through | ❌ Pass-through |
| OLT ERPS Version | N/A | **ERPSv1 only** |
| OLT ERPS Role | N/A | **none** (tidak bisa Owner/Neighbor) |

> ⚠️ **PENTING:** Fiberhome OLT hanya support **ERPSv1**, dan **tidak bisa** jadi RPL Neighbor.  
> Dari paper: *"FiberHome OLT supports only ERPS v1, which does not include support for the ERPS Neighbor role. Consequently, the ERPS role on the OLT is configured as none, and the RPL link port on the OLT remains in an unblocked state. The RPL link is blocked only on the L2SW side."*

---

## 🗺️ Topologi (Sama dengan EXP-01, OLT Kini Ikut ERPS)

```
                         Metro Service (NE8000)
                        /    [pass-through]      \
                   [MSA-1]                    [MSA-2]
                 [pass-through]             [pass-through]
                      │                          │
              [OLT-1 AN6000]              [OLT-2 AN5116]
              *** ERPS v1 ***             *** ERPS v1 ***
               role = none                role = none
               ALL ports FWD              ALL ports FWD
                    │                          │
         SW3 ─────────── SW1 ─── SW2 ─────────── SW4
       (Owner)          (None)  (Neighbor)       (None)
        e1-3 ════════════════════ e1-3 ← RPL LINK BLOCKED
```

---

## 🚀 Cara Menjalankan EXP-02

### Step 1: Deploy Containerlab

```bash
cd /home/enbee/network-lab/Percobaan_3

sudo containerlab deploy --topo fttm-erps-exp02.clab.yml
```

### Step 2: Deploy Zabbix (sama dengan Percobaan_2)

```bash
# Gunakan Zabbix stack dari Percobaan_2
cd /home/enbee/network-lab/Percobaan_2/zabbix-docker
docker compose up -d
```

### Step 3: Jalankan ERPS Daemon — L2SW (sama dengan Percobaan_2)

> **💡 Catatan:** Pastikan kamu sudah mengaktifkan *virtual environment* (`source /home/enbee/network-lab/Percobaan_2/venv/bin/activate`) di terminal masing-masing sebelum menjalankan *daemon* ini agar *library* Python-nya terbaca.

```bash
# Di terminal terpisah masing-masing:
python3 /home/enbee/network-lab/Percobaan_2/scripts/erps_daemon.py --node sw3 \
  --config /home/enbee/network-lab/Percobaan_3/configs/erps_config_exp02.yml

python3 /home/enbee/network-lab/Percobaan_2/scripts/erps_daemon.py --node sw2 \
  --config /home/enbee/network-lab/Percobaan_3/configs/erps_config_exp02.yml

python3 /home/enbee/network-lab/Percobaan_2/scripts/erps_daemon.py --node sw1 \
  --config /home/enbee/network-lab/Percobaan_3/configs/erps_config_exp02.yml

python3 /home/enbee/network-lab/Percobaan_2/scripts/erps_daemon.py --node sw4 \
  --config /home/enbee/network-lab/Percobaan_3/configs/erps_config_exp02.yml
```

### Step 4: Jalankan ERPS Daemon — OLT (BARU di EXP-02!)

```bash
# OLT-AN6000: ERPS aktif, role=erps_none (semua port forwarding)
python3 /home/enbee/network-lab/Percobaan_2/scripts/erps_daemon.py \
  --node olt-an6000 \
  --config /home/enbee/network-lab/Percobaan_3/configs/erps_config_exp02.yml

# OLT-AN5116: ERPS aktif, role=erps_none
python3 /home/enbee/network-lab/Percobaan_2/scripts/erps_daemon.py \
  --node olt-an5116 \
  --config /home/enbee/network-lab/Percobaan_3/configs/erps_config_exp02.yml
```

### Step 5: Jalankan Interactive Test (Otomatis FOT)

Sekarang kamu dapat menjalankan tes interaktif yang mencakup fasa Baseline, FOT-01, FOT-03, dan Recovery secara berurutan hanya dengan mengeksekusi satu skrip:

```bash
python3 scripts/run_exp02_interactive.py
```

Skrip ini akan memandu percobaan selangkah demi selangkah dan akan memberikan kesimpulan pada akhirnya.

---

## 📋 Commissioning Order (Sesuai Paper EXP-09)

Paper mendefinisikan urutan ini untuk menghindari looping saat aktivasi:

```
Step 1: Setup VLAN
  1a. Add VLAN 73 di MSA-1, VLAN 28 di MSA-2
  1b. SHUTDOWN VLAN 73 di MSA-1, VLAN 28 di MSA-2 (anti-loop!)
  1c. Add VLAN 28 & 73 di semua L2Switch (tanpa control vlan dulu)
  1d. Add VLAN 28 di OLT-AN6000
  1e. Add VLAN 73 di OLT-AN5116

Step 2: Control VLAN
  2a. Add control VLAN 20 di semua L2Switch
  2b. Add control VLAN 20 di semua Metro (MSA)
  2c. SHUTDOWN VLAN 20 di salah satu MSA (anti-loop!)
  2d. Add control VLAN 20 di kedua OLT
  2e. SHUTDOWN link SW4 ↔ OLT-AN5116
  2f. NO SHUTDOWN VLAN 73 di MSA-1, VLAN 28 di MSA-2, VLAN 20 di MSA

Step 3: Enable ERPS (urutan penting!)
  3a. Enable ERPS di SW4, tambahkan Forced-Switch (FS) di port SW4 ke AN5116
  3b. Enable ERPS di SW1
  3c. Enable ERPS di SW2 (Neighbor) dan SW3 (Owner) beserta RPL Link config
  3d. Clear FS di SW4
  3e. Enable link SW4 ↔ OLT-AN5116

Step 4: Enable ERPS OLT (EXP-02 only)
  4a. Enable ERPS di kedua OLT (role=none)
  4b. Verifikasi traffic NodeB dan service lain normal
```

---

## 📁 Struktur File

```
Percobaan_3/
├── fttm-erps-exp02.clab.yml          ← Topologi (OLT ikut ERPS)
├── configs/
│   └── erps_config_exp02.yml         ← Config (OLT role=erps_none)
└── README.md                         ← File ini

# Script dipakai bersama dari Percobaan_2:
Percobaan_2/scripts/erps_daemon.py    ← Support role erps_none untuk OLT
Percobaan_2/scripts/fot_test.py       ← FOT suite
Percobaan_2/zabbix-docker/            ← Zabbix stack
```
