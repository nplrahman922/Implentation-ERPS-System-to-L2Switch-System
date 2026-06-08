#!/bin/bash
#=============================================================================
# update-map-triggers.sh
# Inject trigger "Link down" ke linktriggers pada map Zabbix
#
# KAPAN DIJALANKAN:
#   ~2-3 menit setelah setup-zabbix-hosts.sh, agar LLD sudah selesai
#   mendiscovery interface dan membuat trigger per-port.
#
# YANG SUDAH DIKONFIRMASI ADA DI SISTEM:
#   Template  : 10226 - Network Generic Device by SNMP
#   LLD Rule  : 63320 - Network interfaces discovery
#   Trigger P : 29744 - Interface {#IFNAME}({#IFALIAS}): Link down
#
# TOPOLOGI PORT:
#   sw-bpn : eth1 -> SMD (Primary), eth2 -> BTG (Backup), eth3 -> ME (Uplink)
#   sw-smd : eth1 -> BPN,           eth2 -> BTG
#   sw-btg : eth1 -> SMD,           eth2 -> BPN (Backup)
#   sw-me  : eth1 -> BPN
#
# CATATAN: Nama interface (eth1/eth2/e1/e2) tergantung konfigurasi
#   Containerlab. Script ini akan auto-detect nama yang benar.
#=============================================================================

METADATA_FILE="/tmp/zabbix-erps-metadata.env"

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BLUE='\033[0;34m'
NC='\033[0m'

log_info()  { echo -e "${CYAN}[INFO]${NC}  $1" >&2; }
log_ok()    { echo -e "${GREEN}[OK]${NC}    $1" >&2; }
log_warn()  { echo -e "${YELLOW}[WARN]${NC}  $1" >&2; }
log_error() { echo -e "${RED}[ERROR]${NC} $1" >&2; }
log_step()  { echo -e "\n${BLUE}==============================${NC}" >&2
              echo -e "${BLUE} $1${NC}" >&2
              echo -e "${BLUE}==============================${NC}" >&2; }

#=============================================================================
# Load metadata dari setup script
#=============================================================================
if [ ! -f "$METADATA_FILE" ]; then
  log_error "File metadata tidak ditemukan: $METADATA_FILE"
  log_error "Jalankan setup-zabbix-hosts.sh terlebih dahulu!"
  exit 1
fi

# shellcheck source=/dev/null
source "$METADATA_FILE"
log_ok "Metadata dimuat dari $METADATA_FILE"
log_info "  Map ID    : $MAP_ID"
log_info "  BPN hostid: $HOSTID_BPN"
log_info "  SMD hostid: $HOSTID_SMD"
log_info "  BTG hostid: $HOSTID_BTG"
log_info "  ME  hostid: ${HOSTID_ME:-(tidak ada)}"

#=============================================================================
# HELPER: Zabbix API
#=============================================================================
AUTH_TOKEN=""

zabbix_api() {
  local METHOD=$1
  local PARAMS=$2
  if [ -z "$AUTH_TOKEN" ]; then
    curl -s -X POST "$ZABBIX_URL" \
      -H "Content-Type: application/json" \
      -d "{\"jsonrpc\":\"2.0\",\"method\":\"$METHOD\",\"params\":$PARAMS,\"id\":1}"
  else
    curl -s -X POST "$ZABBIX_URL" \
      -H "Content-Type: application/json" \
      -H "Authorization: Bearer $AUTH_TOKEN" \
      -d "{\"jsonrpc\":\"2.0\",\"method\":\"$METHOD\",\"params\":$PARAMS,\"id\":1}"
  fi
}

#=============================================================================
# STEP 1: Login
#=============================================================================
log_step "STEP 1: Autentikasi Zabbix API"

AUTH_TOKEN=$(zabbix_api "user.login" \
  "{\"username\":\"$ZABBIX_USER\",\"password\":\"$ZABBIX_PASS\"}" \
  | python3 -c "import sys,json; print(json.load(sys.stdin).get('result',''))")

if [ -z "$AUTH_TOKEN" ]; then
  log_error "Login gagal!"
  exit 1
fi
log_ok "Login berhasil. Token: ${AUTH_TOKEN:0:12}..."

#=============================================================================
# STEP 2: Ambil semua trigger "Link down" per host
#
# LLD dari template 10226 membuat trigger dengan nama:
#   "Network Generic Device: Interface {#IFNAME}({#IFALIAS}): Link down"
# Setelah discovery, nama konkretnya misalnya:
#   "Network Generic Device: Interface eth1(): Link down"
#
# Fungsi ini mengembalikan SEMUA trigger link-down dari satu host,
# dalam format: "ifname:triggerid" per baris
#=============================================================================
get_all_linkdown_triggers() {
  local HOST_ID=$1

  zabbix_api "trigger.get" "{
    \"output\": [\"triggerid\", \"description\"],
    \"hostids\": [\"$HOST_ID\"],
    \"search\": {\"description\": \"Link down\"},
    \"searchByAny\": false
  }" | python3 -c "
import sys, json, re
data = json.load(sys.stdin)
for t in data.get('result', []):
    desc = t.get('description', '')
    # Ekstrak nama interface dari deskripsi
    # Contoh: 'Network Generic Device: Interface eth1(alias): Link down'
    m = re.search(r'Interface\s+(\S+?)\s*\(', desc)
    if m:
        ifname = m.group(1).lower()
        print(f'{ifname}:{t[\"triggerid\"]}')
" 2>/dev/null
}

# Fungsi cari triggerid berdasarkan nama interface
find_trigger_for_iface() {
  local TRIGGERS_DATA=$1   # output dari get_all_linkdown_triggers
  local IFACE_HINT=$2      # nama interface yang dicari, e.g. "eth1", "e1"

  echo "$TRIGGERS_DATA" | python3 -c "
import sys
hint = '$IFACE_HINT'.lower().strip()
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    parts = line.split(':')
    if len(parts) >= 2:
        ifname = parts[0]
        triggerid = parts[1]
        if hint in ifname or ifname in hint:
            print(triggerid)
            break
" 2>/dev/null
}

#=============================================================================
# STEP 3: Tampilkan & kumpulkan trigger yang ada
#=============================================================================
log_step "STEP 3: Mengambil Trigger Link Down"

log_info "Mengambil trigger dari sw-bpn (hostid=$HOSTID_BPN)..."
TRIGGERS_BPN=$(get_all_linkdown_triggers "$HOSTID_BPN")
log_info "Trigger sw-bpn:"
if [ -z "$TRIGGERS_BPN" ]; then
  log_warn "  Belum ada trigger! LLD mungkin belum selesai."
else
  echo "$TRIGGERS_BPN" | while IFS= read -r line; do
    log_info "  $line"
  done
fi

log_info "Mengambil trigger dari sw-smd (hostid=$HOSTID_SMD)..."
TRIGGERS_SMD=$(get_all_linkdown_triggers "$HOSTID_SMD")
log_info "Trigger sw-smd:"
if [ -z "$TRIGGERS_SMD" ]; then
  log_warn "  Belum ada trigger!"
else
  echo "$TRIGGERS_SMD" | while IFS= read -r line; do
    log_info "  $line"
  done
fi

log_info "Mengambil trigger dari sw-btg (hostid=$HOSTID_BTG)..."
TRIGGERS_BTG=$(get_all_linkdown_triggers "$HOSTID_BTG")
log_info "Trigger sw-btg:"
if [ -z "$TRIGGERS_BTG" ]; then
  log_warn "  Belum ada trigger!"
else
  echo "$TRIGGERS_BTG" | while IFS= read -r line; do
    log_info "  $line"
  done
fi

TRIGGERS_ME=""
if [ -n "$HOSTID_ME" ]; then
  log_info "Mengambil trigger dari sw-me-kaltim (hostid=$HOSTID_ME)..."
  TRIGGERS_ME=$(get_all_linkdown_triggers "$HOSTID_ME")
  log_info "Trigger sw-me-kaltim:"
  if [ -z "$TRIGGERS_ME" ]; then
    log_warn "  Belum ada trigger!"
  else
    echo "$TRIGGERS_ME" | while IFS= read -r line; do
      log_info "  $line"
    done
  fi
fi

# Cek apakah ada trigger sama sekali
TOTAL=$(( $(echo "$TRIGGERS_BPN" | grep -c ':' 2>/dev/null || echo 0) + \
          $(echo "$TRIGGERS_SMD" | grep -c ':' 2>/dev/null || echo 0) + \
          $(echo "$TRIGGERS_BTG" | grep -c ':' 2>/dev/null || echo 0) ))

if [ "$TOTAL" -eq 0 ]; then
  log_error "Tidak ada trigger 'Link down' yang ditemukan!"
  log_error ""
  log_error "Kemungkinan penyebab:"
  log_error "  1. LLD belum selesai berjalan (tunggu 2-3 menit lagi)"
  log_error "  2. SNMP tidak merespons dari container"
  log_error "  3. Community string salah (cek: public)"
  log_error ""
  log_error "Cara cek manual di Zabbix UI:"
  log_error "  Data Collection > Hosts > [host] > Discovery rules"
  log_error "  Atau: Monitoring > Latest data > pilih host"
  log_error ""
  log_error "Coba jalankan ulang script ini dalam 2-3 menit."
  exit 1
fi

log_ok "Total trigger ditemukan: $TOTAL"

#=============================================================================
# STEP 4: Petakan trigger ke port berdasarkan nama interface
#
# Script otomatis mendeteksi nama interface yang digunakan.
# Biasanya Containerlab memberi nama: eth1, eth2, eth3
# atau bisa juga: e1-1, e1-2, dll (tergantung konfigurasi topology)
#
# Pemetaan port ke link:
#   BPN eth1 <-> SMD eth1  = Link Primary BPN-SMD
#   SMD eth2 <-> BTG eth1  = Link Primary SMD-BTG
#   BTG eth2 <-> BPN eth2  = Link ERPS Backup BTG-BPN
#   BPN eth3 <-> ME  eth1  = Link Uplink Metro (jika ada)
#=============================================================================
log_step "STEP 4: Memetakan Trigger ke Link"

# Auto-detect dengan mencoba eth1/eth2/eth3 lalu e1/e2/e3
detect_trigger() {
  local TRIGGERS_DATA=$1
  local PORT_NUM=$2   # 1, 2, atau 3

  local TID=""
  # Coba berbagai format nama interface
  for HINT in "eth${PORT_NUM}" "e${PORT_NUM}" "e1-${PORT_NUM}" "ge-0/0/${PORT_NUM}"; do
    TID=$(find_trigger_for_iface "$TRIGGERS_DATA" "$HINT")
    if [ -n "$TID" ]; then
      echo "$TID"
      return
    fi
  done
  echo ""
}

# Link BPN-SMD (Primary): BPN port1 <-> SMD port1
TID_BPN_P1=$(detect_trigger "$TRIGGERS_BPN" "1")
TID_SMD_P1=$(detect_trigger "$TRIGGERS_SMD" "1")

# Link SMD-BTG (Primary): SMD port2 <-> BTG port1
TID_SMD_P2=$(detect_trigger "$TRIGGERS_SMD" "2")
TID_BTG_P1=$(detect_trigger "$TRIGGERS_BTG" "1")

# Link BTG-BPN (ERPS Backup): BTG port2 <-> BPN port2
TID_BTG_P2=$(detect_trigger "$TRIGGERS_BTG" "2")
TID_BPN_P2=$(detect_trigger "$TRIGGERS_BPN" "2")

# Link BPN-ME (Uplink Metro): BPN port3 <-> ME port1
TID_BPN_P3=$(detect_trigger "$TRIGGERS_BPN" "3")
TID_ME_P1=""
if [ -n "$HOSTID_ME" ] && [ -n "$TRIGGERS_ME" ]; then
  TID_ME_P1=$(detect_trigger "$TRIGGERS_ME" "1")
fi

echo ""
log_info "Pemetaan trigger per link:"
log_info "  Link BPN-SMD (Primary)    : BPN_P1=${TID_BPN_P1:-(kosong)}  SMD_P1=${TID_SMD_P1:-(kosong)}"
log_info "  Link SMD-BTG (Primary)    : SMD_P2=${TID_SMD_P2:-(kosong)}  BTG_P1=${TID_BTG_P1:-(kosong)}"
log_info "  Link BTG-BPN (ERPS Backup): BTG_P2=${TID_BTG_P2:-(kosong)}  BPN_P2=${TID_BPN_P2:-(kosong)}"
if [ -n "$HOSTID_ME" ]; then
  log_info "  Link BPN-ME  (Uplink Metro): BPN_P3=${TID_BPN_P3:-(kosong)}  ME_P1=${TID_ME_P1:-(kosong)}"
fi

#=============================================================================
# STEP 5: Ambil linkid dari map yang sudah ada
#=============================================================================
log_step "STEP 5: Membaca Link ID dari Map"

MAP_DATA=$(zabbix_api "map.get" "{
  \"sysmapids\": [\"$MAP_ID\"],
  \"output\": \"extend\",
  \"selectSelements\": \"extend\",
  \"selectLinks\": \"extend\"
}")

log_info "Link yang ada di map:"
echo "$MAP_DATA" | python3 -c "
import sys, json
data = json.load(sys.stdin)
maps = data.get('result', [])
if not maps:
    print('  Map tidak ditemukan!')
    sys.exit(1)
for link in maps[0].get('links', []):
    print(f'  linkid={link.get(\"linkid\")}  el1={link.get(\"selementid1\")}  el2={link.get(\"selementid2\")}  label={repr(link.get(\"label\",\"\")[:40])}')
"

# Ambil linkid berdasarkan pasangan selementid (1=BPN, 2=SMD, 3=BTG, 4=ME)
get_linkid() {
  local SID1=$1
  local SID2=$2
  echo "$MAP_DATA" | python3 -c "
import sys, json
data = json.load(sys.stdin)
maps = data.get('result', [])
if not maps:
    sys.exit(1)
for link in maps[0].get('links', []):
    s1 = str(link.get('selementid1',''))
    s2 = str(link.get('selementid2',''))
    if (s1 == '$SID1' and s2 == '$SID2') or (s1 == '$SID2' and s2 == '$SID1'):
        print(link['linkid'])
        break
" 2>/dev/null
}

LINKID_BPN_SMD=$(get_linkid "1" "2")
LINKID_SMD_BTG=$(get_linkid "2" "3")
LINKID_BTG_BPN=$(get_linkid "3" "1")
LINKID_BPN_ME=$(get_linkid "1" "4")

log_info "Link IDs:"
log_info "  BPN-SMD: ${LINKID_BPN_SMD:-(tidak ditemukan)}"
log_info "  SMD-BTG: ${LINKID_SMD_BTG:-(tidak ditemukan)}"
log_info "  BTG-BPN: ${LINKID_BTG_BPN:-(tidak ditemukan)}"
[ -n "$HOSTID_ME" ] && log_info "  BPN-ME : ${LINKID_BPN_ME:-(tidak ditemukan)}"

#=============================================================================
# STEP 6: Build JSON linktriggers dan update map
#
# Setiap link mendapat 2 trigger (dari kedua sisi):
# - Jika salah satu interface down -> link berubah MERAH
#
# drawtype: 2 = bold line (lebih terlihat saat problem)
# color   : FF0000 = merah saat trigger aktif
#=============================================================================
log_step "STEP 6: Update Map dengan Link Triggers"

# Helper bangun array linktriggers JSON
make_linktriggers() {
  local COLOR="${1:-FF0000}"
  local DRAWTYPE="${2:-2}"
  shift 2
  local PARTS=()
  for TID in "$@"; do
    [ -n "$TID" ] && PARTS+=("{\"triggerid\":\"$TID\",\"drawtype\":$DRAWTYPE,\"color\":\"$COLOR\"}")
  done
  if [ ${#PARTS[@]} -eq 0 ]; then
    echo "[]"
  else
    local IFS=','
    echo "[${PARTS[*]}]"
  fi
}

# Bangun JSON untuk semua links
build_all_links() {
  local LINKS=()

  # Link 1: BPN-SMD (Primary) - default hijau, merah saat down
  if [ -n "$LINKID_BPN_SMD" ]; then
    local LT
    LT=$(make_linktriggers "FF0000" "2" "$TID_BPN_P1" "$TID_SMD_P1")
    LINKS+=("{
      \"linkid\": \"$LINKID_BPN_SMD\",
      \"selementid1\": \"1\",
      \"selementid2\": \"2\",
      \"drawtype\": 0,
      \"color\": \"00CC00\",
      \"label\": \"BPN-SMD (Primary)\ne1-1 <-> e1-1\",
      \"linktriggers\": $LT
    }")
  fi

  # Link 2: SMD-BTG (Primary) - default hijau, merah saat down
  if [ -n "$LINKID_SMD_BTG" ]; then
    local LT
    LT=$(make_linktriggers "FF0000" "2" "$TID_SMD_P2" "$TID_BTG_P1")
    LINKS+=("{
      \"linkid\": \"$LINKID_SMD_BTG\",
      \"selementid1\": \"2\",
      \"selementid2\": \"3\",
      \"drawtype\": 0,
      \"color\": \"00CC00\",
      \"label\": \"SMD-BTG (Primary)\ne1-2 <-> e1-1\",
      \"linktriggers\": $LT
    }")
  fi

  # Link 3: BTG-BPN (ERPS Backup) - default oranye, merah saat down
  if [ -n "$LINKID_BTG_BPN" ]; then
    local LT
    LT=$(make_linktriggers "FF0000" "2" "$TID_BTG_P2" "$TID_BPN_P2")
    LINKS+=("{
      \"linkid\": \"$LINKID_BTG_BPN\",
      \"selementid1\": \"3\",
      \"selementid2\": \"1\",
      \"drawtype\": 0,
      \"color\": \"FFAA00\",
      \"label\": \"BTG-BPN (ERPS Backup)\ne1-2 <-> e1-2\",
      \"linktriggers\": $LT
    }")
  fi

  # Link 4: BPN-ME (Uplink Metro) - default biru, merah saat down
  if [ -n "$LINKID_BPN_ME" ] && [ -n "$HOSTID_ME" ]; then
    local LT
    LT=$(make_linktriggers "FF0000" "2" "$TID_BPN_P3" "$TID_ME_P1")
    LINKS+=("{
      \"linkid\": \"$LINKID_BPN_ME\",
      \"selementid1\": \"1\",
      \"selementid2\": \"4\",
      \"drawtype\": 0,
      \"color\": \"0055AA\",
      \"label\": \"Uplink Metro\ne1-3 <-> e1-1\",
      \"linktriggers\": $LT
    }")
  fi

  local IFS=','
  echo "[${LINKS[*]}]"
}

LINKS_JSON=$(build_all_links)

UPDATE_RESULT=$(zabbix_api "map.update" "{
  \"sysmapid\": \"$MAP_ID\",
  \"links\": $LINKS_JSON
}")

UPDATE_STATUS=$(echo "$UPDATE_RESULT" | python3 -c "
import sys, json
r = json.load(sys.stdin)
if 'result' in r:
    print('OK')
else:
    print('ERROR: ' + str(r.get('error',{}).get('data','Unknown')))
" 2>/dev/null)

if [ "$UPDATE_STATUS" = "OK" ]; then
  log_ok "Map berhasil diupdate dengan link triggers!"
else
  log_error "Update map gagal: $UPDATE_STATUS"
  echo "$UPDATE_RESULT" | python3 -m json.tool 2>/dev/null
  exit 1
fi

#=============================================================================
# SELESAI
#=============================================================================
echo ""
echo -e "${GREEN}============================================================${NC}"
echo -e "${GREEN}  UPDATE MAP SELESAI!${NC}"
echo -e "${GREEN}============================================================${NC}"
echo ""
log_ok "Map ID $MAP_ID sudah aktif dengan link triggers."
echo ""
log_info "Buka: http://localhost:8080"
log_info "      Monitoring > Maps > Kaltim ERPS Ring - Metro Ethernet"
echo ""
log_info "Arti warna link:"
log_info "  Hijau  (00CC00) = Link UP - jalur Primary aktif normal"
log_info "  Merah  (FF0000) = Link DOWN! Interface/kabel terputus"
log_info "  Oranye (FFAA00) = ERPS Backup (standby, normal)"
log_info "  Biru   (0055AA) = Uplink Metro"
echo ""
log_info "Test simulasi link down:"
log_info "  sudo ip netns exec clab-kaltim-erps-sw-bpn ip link set eth1 down"
log_info "  # Tunggu ~1 menit, lihat link BPN-SMD berubah merah di map"
log_info "  sudo ip netns exec clab-kaltim-erps-sw-bpn ip link set eth1 up"
echo ""