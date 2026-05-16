#!/bin/bash
#=============================================================================
#  ERPS Failure Test Suite - Kaltim Metro Ethernet Ring
#  Simulates link/node failures and validates Zabbix map color changes
#=============================================================================

CYAN='\033[0;36m'
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
BOLD='\033[1m'
NC='\033[0m'

ZABBIX_URL="http://localhost:8080/api_jsonrpc.php"
ZABBIX_USER="Admin"
ZABBIX_PASS="zabbix"

# Container names (from containerlab)
BPN="clab-kaltim-erps-sw-bpn"
SMD="clab-kaltim-erps-sw-smd"
BTG="clab-kaltim-erps-sw-btg"
MEK="clab-kaltim-erps-sw-me-kaltim"

separator() {
  echo -e "${CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
}

# Function to check real interface status from device
get_interface_status() {
  local node=$1
  local interface=$2
  
  # Check if container is running
  if ! docker ps --format '{{.Names}}' | grep -q "^${node}$"; then
    echo -e "${RED}OFFLINE${NC}"
    return
  fi

  # Query SR Linux for status
  local cmd="show interface $interface"
  local output=$(docker exec "$node" sr_cli "$cmd" 2>/dev/null)
  
  if echo "$output" | grep -q "is up"; then
    echo -e "${GREEN}UP${NC}"
  elif echo "$output" | grep -q "is down"; then
    echo -e "${RED}DOWN${NC}"
  else
    echo -e "${YELLOW}UNKNOWN${NC}"
  fi
}

show_cable_status() {
  echo -e "${BOLD}Real-time Cable/Link Status:${NC}"
  
  # Link 1: BPN e1-1 <-> SMD e1-1
  local s1_a=$(get_interface_status $BPN "ethernet-1/1")
  local s1_b=$(get_interface_status $SMD "ethernet-1/1")
  
  # Link 2: SMD e1-2 <-> BTG e1-1
  local s2_a=$(get_interface_status $SMD "ethernet-1/2")
  local s2_b=$(get_interface_status $BTG "ethernet-1/1")
  
  # Link 3: BTG e1-2 <-> BPN e1-2
  local s3_a=$(get_interface_status $BTG "ethernet-1/2")
  local s3_b=$(get_interface_status $BPN "ethernet-1/2")
  
  # Link 4: BPN e1-3 <-> MEK e1-1
  local s4_a=$(get_interface_status $BPN "ethernet-1/3")
  local s4_b=$(get_interface_status $MEK "ethernet-1/1")

  format_link() {
    local n1=$1 local p1=$2 local st1=$3
    local n2=$4 local p2=$5 local st2=$6
    local label=$7
    
    local link_color=$RED
    local line="xxxxx"
    if [[ "$st1" == *"${GREEN}UP"* && "$st2" == *"${GREEN}UP"* ]]; then
      link_color=$GREEN
      line="━━━━━"
    fi
    
    printf "  %-15s : %s(%s) %b%s%b %s(%s) [%b%s%b / %b%s%b]\n" \
      "$label" "$n1" "$p1" "$link_color" "$line" "$NC" "$n2" "$p2" \
      "$(echo $st1 | cut -d'[' -f1)" "$(echo $st1 | grep -oP '\x1b\[[0-9;]*m[A-Z]+\x1b\[0m')" "" \
      "$(echo $st2 | cut -d'[' -f1)" "$(echo $st2 | grep -oP '\x1b\[[0-9;]*m[A-Z]+\x1b\[0m')" ""
      
    # Simplified version for reliability if regex fails
    # echo -e "  $label: $n1($p1) $link_color$line$NC $n2($p2) [ $st1 / $st2 ]"
  }
  
  # Helper to print colored link
  print_l() {
    local label=$1 local st1=$2 local st2=$3 local n1=$4 local p1=$5 local n2=$6 local p2=$7
    local l_col=$RED
    local l_txt="xxxxx"
    if [[ "$st1" == *"${GREEN}UP"* && "$st2" == *"${GREEN}UP"* ]]; then l_col=$GREEN; l_txt="━━━━━"; fi
    echo -e "  $(printf '%-15s' "$label") : $n1($p1) $l_col$l_txt$NC $n2($p2) [ $st1 / $st2 ]"
  }

  print_l "BPN <-> SMD" "$s1_a" "$s1_b" "sw-bpn" "e1-1" "sw-smd" "e1-1"
  print_l "SMD <-> BTG" "$s2_a" "$s2_b" "sw-smd" "e1-2" "sw-btg" "e1-1"
  print_l "BTG <-> BPN" "$s3_a" "$s3_b" "sw-btg" "e1-2" "sw-bpn" "e1-2"
  print_l "BPN <-> METRO" "$s4_a" "$s4_b" "sw-bpn" "e1-3" "sw-mek" "e1-1"
}

header() {
  echo ""
  separator
  echo -e "${BOLD}${CYAN}  $1${NC}"
  separator
}

pause_check() {
  echo ""
  echo -e "${YELLOW}⏳ Waiting 30 seconds for Zabbix to detect the change...${NC}"
  echo -e "${YELLOW}   Open Zabbix Map: http://localhost:8080${NC}"
  echo -e "${YELLOW}   Navigate to: Monitoring > Maps > Kaltim ERPS Ring${NC}"
  sleep 30
  echo -e "${GREEN}✓ Check the Zabbix map now!${NC}"
}

check_ping() {
  local IP=$1
  local NAME=$2
  if ping -c 2 -W 2 "$IP" &>/dev/null; then
    echo -e "  ${GREEN}✓ $NAME ($IP) - REACHABLE${NC}"
    return 0
  else
    echo -e "  ${RED}✗ $NAME ($IP) - UNREACHABLE${NC}"
    return 1
  fi
}

check_all_hosts() {
  echo -e "\n${BOLD}Ping Status (Management):${NC}"
  check_ping 172.20.20.2 "sw-bpn (Balikpapan)"
  check_ping 172.20.20.3 "sw-smd (Samarinda)"
  check_ping 172.20.20.4 "sw-btg (Bontang)"
  check_ping 172.20.20.7 "sw-me-kaltim (Metro)"
}

auth_zabbix() {
  AUTH_TOKEN=$(curl -s -X POST "$ZABBIX_URL" \
    -H "Content-Type: application/json" \
    -d '{
      "jsonrpc": "2.0",
      "method": "user.login",
      "params": {"username": "'"$ZABBIX_USER"'", "password": "'"$ZABBIX_PASS"'"},
      "id": 1
    }' | python3 -c "import sys,json; print(json.load(sys.stdin).get('result',''))" 2>/dev/null)
  echo "$AUTH_TOKEN"
}

check_zabbix_triggers() {
  local TOKEN=$(auth_zabbix)
  echo -e "\n${BOLD}Zabbix Active Triggers (Problems):${NC}"
  curl -s -X POST "$ZABBIX_URL" \
    -H "Content-Type: application/json" \
    -d '{
      "jsonrpc": "2.0",
      "method": "problem.get",
      "params": {
        "output": ["eventid", "name", "severity"],
        "sortfield": "eventid",
        "sortorder": "DESC",
        "limit": 10,
        "recent": true
      },
      "auth": "'"$TOKEN"'",
      "id": 10
    }' | python3 -c "
import sys, json
data = json.load(sys.stdin)
problems = data.get('result', [])
if not problems:
    print('  ✓ No active problems')
else:
    severity_map = {
        '0': 'Not classified', '1': 'Information',
        '2': 'Warning', '3': 'Average',
        '4': 'High', '5': 'Disaster'
    }
    for p in problems:
        sev = severity_map.get(p['severity'], 'Unknown')
        print(f'  ⚠  [{sev}] {p[\"name\"]}')
" 2>/dev/null
}

#=============================================================================
# MAIN MENU
#=============================================================================
while true; do
  header "ERPS Failure Test Suite - Kaltim Metro Ethernet"
  echo ""
  echo -e "  ${BOLD}Test Scenarios:${NC}"
  echo -e "  ${GREEN}1)${NC} [BASELINE] Verify all nodes are healthy"
  echo -e "  ${RED}2)${NC} [TEST 1]   Matikan sw-smd (Samarinda) - Node Failure"
  echo -e "  ${RED}3)${NC} [TEST 2]   Matikan sw-btg (Bontang) - Node Failure"  
  echo -e "  ${RED}4)${NC} [TEST 3]   Matikan link BPN-SMD - Link Failure"
  echo -e "  ${RED}5)${NC} [TEST 4]   Matikan link SMD-BTG - Link Failure"
  echo -e "  ${RED}6)${NC} [TEST 5]   Multiple Failure (SMD + BTG down)"
  echo -e "  ${GREEN}7)${NC} [RECOVER]  Nyalakan semua node kembali"
  echo -e "  ${CYAN}8)${NC} [STATUS]   Cek status real-time kabel & node"
  echo -e "  ${CYAN}9)${NC} [ZABBIX]   Cek Zabbix triggers/problems"
  echo -e "  ${YELLOW}10)${NC}${BOLD} [MONITOR]  Live Monitoring Loop (Real-time)${NC}"
  echo -e "  ${YELLOW}0)${NC} Exit"
  echo ""
  separator
  read -p "  Pilih test [0-9]: " choice
  
  case $choice in
    1)
      header "BASELINE - Verifikasi Semua Node Sehat"
      echo -e "${CYAN}Memastikan semua container berjalan...${NC}"
      docker start $BPN $SMD $BTG 2>/dev/null
      sleep 5
      check_all_hosts
      check_zabbix_triggers
      
      echo -e "\n${GREEN}${BOLD}Expected Zabbix Map:${NC}"
      echo -e "  • Semua ikon switch: ${GREEN}HIJAU${NC}"
      echo -e "  • Semua garis link:  ${GREEN}HIJAU${NC}"
      echo -e "  • BPN-SMD: ${GREEN}━━━━${NC} OK"
      echo -e "  • SMD-BTG: ${GREEN}━━━━${NC} OK"
      echo -e "  • BTG-BPN: ${YELLOW}━━━━${NC} ERPS Backup (standby)"
      pause_check
      ;;
      
    2)
      header "TEST 1 - Node Failure: Samarinda DOWN"
      echo -e "${RED}Skenario: Switch Samarinda mengalami kegagalan total${NC}"
      echo -e "${CYAN}Simulasi: docker stop sw-smd${NC}"
      echo ""
      echo -e "Mematikan sw-smd (172.20.20.3)..."
      docker stop $SMD
      
      check_all_hosts
      
      echo -e "\n${RED}${BOLD}Expected Zabbix Map:${NC}"
      echo -e "  • sw-bpn: ${GREEN}HIJAU${NC} (masih UP)"
      echo -e "  • sw-smd: ${RED}MERAH${NC} ← PROBLEM DETECTED!"
      echo -e "  • sw-btg: ${GREEN}HIJAU${NC} (masih UP)"
      echo -e "  • BPN-SMD: ${RED}━━━━${NC} LINK DOWN"
      echo -e "  • SMD-BTG: ${RED}━━━━${NC} LINK DOWN"
      echo -e "  • BTG-BPN: ${GREEN}━━━━${NC} ERPS SWITCHOVER → aktif!"
      echo ""
      echo -e "  ${YELLOW}📋 ERPS Behavior:${NC}"
      echo -e "  Traffic Balikpapan↔Bontang di-reroute via backup link"
      pause_check
      ;;
      
    3)
      header "TEST 2 - Node Failure: Bontang DOWN"
      echo -e "${RED}Skenario: Switch Bontang mengalami kegagalan total${NC}"
      echo ""
      # Ensure SMD is up first
      docker start $SMD 2>/dev/null
      sleep 3
      echo -e "Mematikan sw-btg (172.20.20.4)..."
      docker stop $BTG
      
      check_all_hosts
      
      echo -e "\n${RED}${BOLD}Expected Zabbix Map:${NC}"
      echo -e "  • sw-bpn: ${GREEN}HIJAU${NC}"
      echo -e "  • sw-smd: ${GREEN}HIJAU${NC}"
      echo -e "  • sw-btg: ${RED}MERAH${NC} ← PROBLEM!"
      echo -e "  • BPN-SMD: ${GREEN}━━━━${NC} OK"
      echo -e "  • SMD-BTG: ${RED}━━━━${NC} LINK DOWN"
      echo -e "  • BTG-BPN: ${RED}━━━━${NC} LINK DOWN"
      pause_check
      ;;

    4)
      header "TEST 3 - Link Failure: BPN-SMD Disconnected"
      echo -e "${RED}Skenario: Fiber cut antara Balikpapan dan Samarinda${NC}"
      echo ""
      echo -e "Memutus koneksi interface e1-1 di sw-bpn..."
      docker exec $BPN sr_cli "set / interface ethernet-1/1 admin-state disable" 2>/dev/null
      
      check_all_hosts
      
      echo -e "\n${RED}${BOLD}Expected Zabbix Map:${NC}"
      echo -e "  • Semua node: ${GREEN}HIJAU${NC} (masih bisa diping via mgmt)"
      echo -e "  • BPN-SMD: ${RED}━━━━${NC} LINK DOWN (interface disabled)"
      echo -e "  • SMD-BTG: ${GREEN}━━━━${NC} OK"
      echo -e "  • BTG-BPN: ${GREEN}━━━━${NC} ERPS SWITCHOVER → aktif!"
      echo ""
      echo -e "  ${YELLOW}📋 ERPS Behavior:${NC}"
      echo -e "  Ring protection activated, traffic via BTG-BPN backup"
      pause_check
      ;;

    5)
      header "TEST 4 - Link Failure: SMD-BTG Disconnected"
      echo -e "${RED}Skenario: Fiber cut antara Samarinda dan Bontang${NC}"
      echo ""
      # Restore BPN link first
      docker exec $BPN sr_cli "set / interface ethernet-1/1 admin-state enable" 2>/dev/null
      sleep 2
      echo -e "Memutus koneksi interface e1-2 di sw-smd..."
      docker exec $SMD sr_cli "set / interface ethernet-1/2 admin-state disable" 2>/dev/null
      
      check_all_hosts

      echo -e "\n${RED}${BOLD}Expected Zabbix Map:${NC}"
      echo -e "  • Semua node: ${GREEN}HIJAU${NC}"
      echo -e "  • BPN-SMD: ${GREEN}━━━━${NC} OK"
      echo -e "  • SMD-BTG: ${RED}━━━━${NC} LINK DOWN"
      echo -e "  • BTG-BPN: ${GREEN}━━━━${NC} ERPS → aktif!"
      pause_check
      ;;

    6)
      header "TEST 5 - Multiple Failure: SMD + BTG DOWN"
      echo -e "${RED}${BOLD}Skenario: Bencana! Dua node sekaligus mati${NC}"
      echo ""
      echo -e "Mematikan sw-smd DAN sw-btg..."
      docker stop $SMD $BTG
      
      check_all_hosts
      
      echo -e "\n${RED}${BOLD}Expected Zabbix Map:${NC}"
      echo -e "  • sw-bpn: ${GREEN}HIJAU${NC} (isolated)"
      echo -e "  • sw-smd: ${RED}MERAH${NC} ← DOWN!"
      echo -e "  • sw-btg: ${RED}MERAH${NC} ← DOWN!"
      echo -e "  • ALL LINKS: ${RED}━━━━${NC} DOWN"
      echo ""
      echo -e "  ${RED}⚠ RING COMPLETELY BROKEN - No ERPS protection possible${NC}"
      pause_check
      ;;

    7)
      header "RECOVERY - Menghidupkan Semua Node"
      echo -e "${GREEN}Memulai recovery sequence...${NC}"
      echo ""
      
      echo -e "1. Starting sw-smd..."
      docker start $SMD
      sleep 3
      
      echo -e "2. Starting sw-btg..."
      docker start $BTG
      sleep 3
      
      echo -e "3. Re-enabling all interfaces..."
      docker exec $BPN sr_cli "set / interface ethernet-1/1 admin-state enable" 2>/dev/null
      docker exec $BPN sr_cli "set / interface ethernet-1/2 admin-state enable" 2>/dev/null
      docker exec $SMD sr_cli "set / interface ethernet-1/1 admin-state enable" 2>/dev/null
      docker exec $SMD sr_cli "set / interface ethernet-1/2 admin-state enable" 2>/dev/null
      docker exec $BTG sr_cli "set / interface ethernet-1/1 admin-state enable" 2>/dev/null
      docker exec $BTG sr_cli "set / interface ethernet-1/2 admin-state enable" 2>/dev/null
      
      sleep 5
      check_all_hosts
      
      echo -e "\n${GREEN}${BOLD}Expected Zabbix Map:${NC}"
      echo -e "  • Semua node: ${GREEN}HIJAU${NC}"
      echo -e "  • Semua primary link: ${GREEN}HIJAU${NC}"
      echo -e "  • BTG-BPN backup: ${YELLOW}STANDBY${NC}"
      echo ""
      echo -e "  ${GREEN}✓ ERPS Ring fully restored!${NC}"
      pause_check
      ;;

    8)
      header "STATUS - Container & Real-time Cable Check"
      echo -e "\n${BOLD}Docker Containers:${NC}"
      docker ps -a --filter "name=clab-kaltim" --format "table {{.Names}}\t{{.Status}}\t{{.Networks}}"
      echo ""
      echo -e "${BOLD}Zabbix Containers:${NC}"
      docker ps --filter "name=zabbix" --format "table {{.Names}}\t{{.Status}}"
      echo ""
      show_cable_status
      check_all_hosts
      ;;

    9)
      header "ZABBIX - Active Problems"
      check_zabbix_triggers
      ;;

    10)
      header "LIVE MONITORING - Real-time Link Status"
      echo -e "${YELLOW}Monitoring links every 3 seconds. Press Ctrl+C to stop.${NC}"
      sleep 2
      # Use a subshell to handle Ctrl+C locally
      (
        while true; do
          clear
          header "LIVE MONITORING - Kaltim Ring Topology"
          show_cable_status
          check_all_hosts
          echo -e "\n${YELLOW}Last update: $(date +%H:%M:%S) - Press Ctrl+C to exit monitoring${NC}"
          sleep 3
        done
      )
      ;;

    0)
      echo -e "\n${GREEN}Goodbye! 👋${NC}\n"
      exit 0
      ;;

    *)
      echo -e "\n${RED}Invalid option!${NC}"
      ;;
  esac
  
  echo ""
  read -p "  Press Enter to continue..."
done