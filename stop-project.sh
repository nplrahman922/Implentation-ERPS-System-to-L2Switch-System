#!/bin/bash

# ANSI Colors
G='\033[0;32m'
C='\033[0;36m'
Y='\033[1;33m'
R='\033[0;31m'
NC='\033[0m'

echo -e "${C}╔══════════════════════════════════════════════════════════════╗${NC}"
echo -e "${C}║     SHUTDOWN SCRIPT: Percobaan 2 & Percobaan 3               ║${NC}"
echo -e "${C}╚══════════════════════════════════════════════════════════════╝${NC}"
echo ""
echo -e "Pilih percobaan yang ingin di-stop:"
echo -e "  ${G}2)${NC} Percobaan 2 (EXP-01: ERPS L2SW Only)"
echo -e "  ${G}3)${NC} Percobaan 3 (EXP-02: ERPS L2SW + OLT)"
echo ""
read -p "Masukkan pilihan (2/3): " choice

if [ "$choice" == "2" ]; then
    echo -e "\n${Y}>>> Mematikan Zabbix Docker...${NC}"
    cd Percobaan_2/zabbix-docker
    docker compose down
    cd ../..

    echo -e "\n${Y}>>> Menghancurkan Containerlab Percobaan 2...${NC}"
    cd Percobaan_2
    sudo containerlab destroy -t fttm-erps.clab.yml --cleanup
    cd ..

    echo -e "\n${G}✅ Percobaan 2 berhasil di-stop dan dibersihkan!${NC}"

elif [ "$choice" == "3" ]; then
    echo -e "\n${Y}>>> Mematikan Zabbix Docker...${NC}"
    cd Percobaan_2/zabbix-docker
    docker compose down
    cd ../..

    echo -e "\n${Y}>>> Menghancurkan Containerlab Percobaan 3...${NC}"
    cd Percobaan_3
    sudo containerlab destroy -t fttm-erps-exp02.clab.yml --cleanup
    cd ..

    echo -e "\n${G}✅ Percobaan 3 berhasil di-stop dan dibersihkan!${NC}"

else
    echo -e "${R}Pilihan tidak valid. Dibatalkan.${NC}"
    exit 1
fi
