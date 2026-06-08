#!/usr/bin/env python3
import subprocess
import os

G  = '\033[0;32m'
R  = '\033[0;31m'
Y  = '\033[1;33m'
C  = '\033[0;36m'
B  = '\033[1m'
NC = '\033[0m'

def header(title):
    print(f"\n{C}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━{NC}")
    print(f"{B}{C}  {title}{NC}")
    print(f"{C}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━{NC}")

def main():
    print(f"\n{B}{C}╔══════════════════════════════════════════════════════════════╗{NC}")
    print(f"{B}{C}║     ERPS EXP-01: L2SW ONLY (Percobaan 2)                     ║{NC}")
    print(f"{B}{C}╚══════════════════════════════════════════════════════════════╝{NC}")
    
    print(f"\n  {Y}Pastikan erps_daemon.py sudah berjalan di terminal lain untuk L2SW!{NC}")
    print(f"  {C}(python3 scripts/erps_daemon.py --node sw1 ... dll){NC}")
    input("\n  Tekan Enter jika ERPS daemon sudah berjalan...")

    # Get the directory of this script to run fot_test.py
    script_dir = os.path.dirname(os.path.realpath(__file__))
    fot_test_path = os.path.join(script_dir, "fot_test.py")

    header("STEP 1: Baseline — Semua Normal")
    subprocess.run(["python3", fot_test_path, "--test", "baseline"])
    
    input("\n  Tekan Enter untuk simulasi FOT-01 (Link failure SW4 ↔ OLT-AN5116)...")
    
    header("STEP 2: Test FOT-01")
    subprocess.run(["python3", fot_test_path, "--test", "FOT-01"])

    input("\n  Tekan Enter untuk simulasi FOT-03 (Link failure SW2 ↔ SW3)...")
    
    header("STEP 3: Test FOT-03")
    subprocess.run(["python3", fot_test_path, "--test", "FOT-03"])

    input("\n  Tekan Enter untuk merecovery semua link...")
    header("STEP 4: Recovery")
    subprocess.run(["python3", fot_test_path, "--test", "recover"])
    
    header("HASIL PERCOBAAN 2 (EXP-01)")
    print(f"  {G}Kesimpulan:{NC}")
    print(f"  - ERPS di L2SW berjalan normal melindungi ring.")
    print(f"  - Saat terjadi link failure, RPL port di SW3 (RPL Owner) otomatis ter-unblock.")
    print(f"  - OLT bersifat pass-through (hanya meneruskan paket R-APS, tidak ikut blocking).")
    print()

if __name__ == "__main__":
    main()
