#!/bin/bash

# ANSI Colors
G='\033[0;32m'
C='\033[0;36m'
Y='\033[1;33m'
R='\033[0;31m'
NC='\033[0m'

echo -e "${C}╔══════════════════════════════════════════════════════════════╗${NC}"
echo -e "${C}║     STARTUP SCRIPT: Percobaan 2 & Percobaan 3                ║${NC}"
echo -e "${C}╚══════════════════════════════════════════════════════════════╝${NC}"
echo ""
echo -e "Pilih percobaan yang ingin di-start:"
echo -e "  ${G}2)${NC} Percobaan 2 (EXP-01: ERPS L2SW Only)"
echo -e "  ${G}3)${NC} Percobaan 3 (EXP-02: ERPS L2SW + OLT)"
echo ""
read -p "Masukkan pilihan (2/3): " choice

if [ "$choice" == "2" ]; then
    echo -e "\n${Y}>>> Menjalankan Containerlab Percobaan 2...${NC}"
    cd Percobaan_2
    sudo containerlab deploy -t fttm-erps.clab.yml
    
    echo -e "\n${Y}>>> Menjalankan Zabbix Docker...${NC}"
    cd zabbix-docker
    docker compose up -d
    cd ..

    echo -e "\n${Y}>>> Setup Virtual Environment & Konfigurasi Zabbix...${NC}"
    if [ ! -d "venv" ]; then
        python3 -m venv venv
    fi
    source venv/bin/activate
    pip install requests pyyaml netmiko
    python3 scripts/setup_zabbix.py --wait

    echo -e "\n${G}✅ Percobaan 2 berhasil di-start!${NC}"
    echo -e "Kamu bisa lanjut menjalankan: ${C}python3 scripts/run_exp01_interactive.py${NC}"

elif [ "$choice" == "3" ]; then
    echo -e "\n${Y}>>> Menjalankan Containerlab Percobaan 3...${NC}"
    cd Percobaan_3
    sudo containerlab deploy -t fttm-erps-exp02.clab.yml
    
    echo -e "\n${Y}>>> Menjalankan Zabbix Docker (berbagi dari Percobaan 2)...${NC}"
    cd ../Percobaan_2/zabbix-docker
    docker compose up -d
    cd ../../Percobaan_3

    echo -e "\n${Y}>>> Setup Virtual Environment & Konfigurasi Zabbix...${NC}"
    if [ ! -d "../Percobaan_2/venv" ]; then
        cd ../Percobaan_2
        python3 -m venv venv
        cd ../Percobaan_3
    fi
    source ../Percobaan_2/venv/bin/activate
    pip install requests pyyaml netmiko
    python3 ../Percobaan_2/scripts/setup_zabbix.py --wait

    echo -e "\n${G}✅ Percobaan 3 berhasil di-start!${NC}"
    echo -e "Kamu bisa lanjut menjalankan: ${C}python3 scripts/run_exp02_interactive.py${NC}"

else
    echo -e "${R}Pilihan tidak valid. Dibatalkan.${NC}"
    exit 1
fi
