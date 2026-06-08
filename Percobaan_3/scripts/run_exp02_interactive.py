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
    print(f"{B}{C}║     ERPS EXP-02: L2SW AND OLT (Percobaan 3)                  ║{NC}")
    print(f"{B}{C}╚══════════════════════════════════════════════════════════════╝{NC}")
    
    print(f"\n  {Y}Pastikan erps_daemon.py sudah berjalan di terminal lain untuk L2SW DAN OLT!{NC}")
    print(f"  {C}(Untuk OLT gunakan config erps_config_exp02.yml){NC}")
    input("\n  Tekan Enter jika ERPS daemon sudah berjalan...")

    # Get the directory to run fot_test.py from Percobaan 2
    script_dir = os.path.dirname(os.path.realpath(__file__))
    project_root = os.path.dirname(os.path.dirname(script_dir))
    fot_test_path = os.path.join(project_root, "Percobaan_2", "scripts", "fot_test.py")
    config_path = os.path.join(script_dir, "..", "configs", "erps_config_exp02.yml")

    header("STEP 1: Baseline — Semua Normal")
    subprocess.run(["python3", fot_test_path, "--test", "baseline", "--config", config_path])
    
    input("\n  Tekan Enter untuk simulasi FOT-01 (Link failure SW4 ↔ OLT-AN5116)...")
    
    header("STEP 2: Test FOT-01")
    subprocess.run(["python3", fot_test_path, "--test", "FOT-01", "--config", config_path])

    input("\n  Tekan Enter untuk simulasi FOT-03 (Link failure SW2 ↔ SW3)...")
    
    header("STEP 3: Test FOT-03")
    subprocess.run(["python3", fot_test_path, "--test", "FOT-03", "--config", config_path])

    input("\n  Tekan Enter untuk merecovery semua link...")
    header("STEP 4: Recovery")
    subprocess.run(["python3", fot_test_path, "--test", "recover", "--config", config_path])
    
    header("HASIL PERCOBAAN 3 (EXP-02)")
    print(f"  {G}Kesimpulan:{NC}")
    print(f"  - ERPS berjalan aktif di L2SW dan juga di OLT (ERPSv1, role=none).")
    print(f"  - OLT ikut me-maintain state ERPS tetapi tidak bisa memblokir RPL karena hanya support ERPSv1.")
    print(f"  - Perlindungan tetap stabil dengan RPL diblokir di sisi L2SW (SW3/SW2).")
    print()

if __name__ == "__main__":
    main()
