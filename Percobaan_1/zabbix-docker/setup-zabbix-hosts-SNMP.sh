#!/bin/bash
#=============================================================================
# Zabbix Host Registration Script (Zabbix 7.x API)
# Mendaftarkan host Containerlab ke Zabbix via API
# Topology: ERPS Ring - Balikpapan, Samarinda, Bontang (Kaltim)
#
# TEMPLATE YANG DIPAKAI (sudah dikonfirmasi ada di sistem):
#   ID 10226 : Network Generic Device by SNMP
#              -> LLD "Network interfaces discovery" (ID: 63320)
#              -> Trigger prototype "Link down" (ID: 29744)
#
# ALUR KERJA:
#   1. Jalankan script ini  -> host terdaftar, map dibuat, metadata disimpan
#   2. Tunggu 2-3 menit    -> Zabbix LLD berjalan, trigger per-port muncul
#   3. Jalankan update-map-triggers.sh -> link di map bisa berubah warna
#=============================================================================

ZABBIX_URL="http://localhost:8080/api_jsonrpc.php"
ZABBIX_USER="Admin"
ZABBIX_PASS="zabbix"

# Template sudah dikonfirmasi ada (Network Generic Device by SNMP)
TEMPLATE_ID="10226"
TEMPLATE_NAME="Network Generic Device by SNMP"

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
# HELPER: Panggil Zabbix API
#=============================================================================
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
# STEP 1: Autentikasi
#=============================================================================
log_step "STEP 1: Autentikasi Zabbix API"
log_info "Menghubungi: $ZABBIX_URL"

AUTH_TOKEN=$(zabbix_api "user.login" \
  "{\"username\":\"$ZABBIX_USER\",\"password\":\"$ZABBIX_PASS\"}" \
  | python3 -c "import sys,json; print(json.load(sys.stdin).get('result',''))")

if [ -z "$AUTH_TOKEN" ]; then
  log_error "Autentikasi gagal! Periksa URL dan kredensial."
  exit 1
fi
log_ok "Login berhasil. Token: ${AUTH_TOKEN:0:12}..."
log_ok "Template: $TEMPLATE_NAME (ID: $TEMPLATE_ID)"

#=============================================================================
# STEP 2: Buat Host Group
#=============================================================================
log_step "STEP 2: Membuat Host Group"

GROUP_RESULT=$(zabbix_api "hostgroup.create" '{"name":"Kaltim ERPS Ring"}')
GROUP_ID=$(echo "$GROUP_RESULT" | python3 -c "
import sys, json
r = json.load(sys.stdin)
if 'result' in r:
    print(r['result']['groupids'][0])
" 2>/dev/null)

if [ -z "$GROUP_ID" ]; then
  log_warn "Grup mungkin sudah ada, mencari..."
  GROUP_ID=$(zabbix_api "hostgroup.get" \
    '{"output":["groupid"],"filter":{"name":"Kaltim ERPS Ring"}}' \
    | python3 -c "import sys,json; r=json.load(sys.stdin)['result']; print(r[0]['groupid'] if r else '')")
fi

if [ -z "$GROUP_ID" ]; then
  log_error "Gagal mendapatkan Host Group ID!"
  exit 1
fi
log_ok "Host Group ID: $GROUP_ID"

#=============================================================================
# STEP 3: Fungsi Register Host
#
# Macros yang diperlukan agar LLD interface bekerja:
#   {$SNMP_COMMUNITY}    -> community string (public)
#   {$IFNAME.MATCHES}    -> regex interface yang di-discover
#   {$IFNAME.NOT_MATCHES}-> exclude loopback dll
#=============================================================================
register_host() {
  local HOST_NAME=$1
  local HOST_IP=$2
  local DISPLAY_NAME=$3

  log_info "Mendaftarkan: $DISPLAY_NAME ($HOST_NAME @ $HOST_IP)..."

  local RESULT
  RESULT=$(zabbix_api "host.create" "{
    \"host\": \"$HOST_NAME\",
    \"name\": \"$DISPLAY_NAME\",
    \"groups\": [{\"groupid\": \"$GROUP_ID\"}],
    \"templates\": [{\"templateid\": \"$TEMPLATE_ID\"}],
    \"interfaces\": [{
      \"type\": 2,
      \"main\": 1,
      \"useip\": 1,
      \"ip\": \"$HOST_IP\",
      \"dns\": \"\",
      \"port\": \"161\",
      \"details\": {
        \"version\": 2,
        \"bulk\": 1,
        \"community\": \"public\"
      }
    }],
    \"macros\": [
      {\"macro\": \"{\$SNMP_COMMUNITY}\",    \"value\": \"public\"},
      {\"macro\": \"{\$IFNAME.MATCHES}\",     \"value\": \".*\"},
      {\"macro\": \"{\$IFNAME.NOT_MATCHES}\", \"value\": \"(^Software Loopback|^NULL|^[Ll]o[0-9.]*$)\"},
      {\"macro\": \"{\$IF.ERRORS.WARN}\",     \"value\": \"2\"},
      {\"macro\": \"{\$IF.UTIL.MAX}\",        \"value\": \"90\"}
    ],
    \"tags\": [
      {\"tag\": \"Location\", \"value\": \"Kaltim\"},
      {\"tag\": \"Type\",     \"value\": \"L2 Switch\"},
      {\"tag\": \"Protocol\", \"value\": \"ERPS\"}
    ],
    \"description\": \"$DISPLAY_NAME - ERPS Ring Node (Containerlab)\"
  }")

  local HOST_ID
  HOST_ID=$(echo "$RESULT" | python3 -c "
import sys, json
r = json.load(sys.stdin)
if 'result' in r:
    print(r['result']['hostids'][0])
" 2>/dev/null)

  if [ -n "$HOST_ID" ]; then
    log_ok "Dibuat baru: $HOST_NAME (hostid=$HOST_ID)"
  else
    local ERROR
    ERROR=$(echo "$RESULT" | python3 -c "
import sys, json
r = json.load(sys.stdin)
print(r.get('error',{}).get('data','Unknown'))
" 2>/dev/null)
    log_warn "Gagal buat baru ($ERROR), mencari yang sudah ada..."

    HOST_ID=$(zabbix_api "host.get" \
      "{\"output\":[\"hostid\"],\"filter\":{\"host\":\"$HOST_NAME\"}}" \
      | python3 -c "import sys,json; r=json.load(sys.stdin)['result']; print(r[0]['hostid'] if r else '')")

    if [ -n "$HOST_ID" ]; then
      log_ok "Host sudah ada: $HOST_NAME (hostid=$HOST_ID)"
      log_info "Memperbarui template untuk $HOST_NAME..."
      zabbix_api "host.update" "{
        \"hostid\": \"$HOST_ID\",
        \"templates\": [{\"templateid\": \"$TEMPLATE_ID\"}]
      }" > /dev/null
      log_ok "Template diperbarui."
    else
      log_error "Gagal mendapatkan hostid untuk $HOST_NAME!"
    fi
  fi

  echo "$HOST_ID"
}

#=============================================================================
# STEP 4: Scan Docker & Daftarkan Host
#=============================================================================
log_step "STEP 4: Scan Containerlab via Docker"
log_info "Mencari container: clab-kaltim-erps-sw-*"

CONTAINER_IDS=$(docker ps -q -f name=^clab-kaltim-erps-sw-)

if [ -z "$CONTAINER_IDS" ]; then
  log_error "Tidak ada container yang berjalan!"
  log_error "Jalankan dulu: sudo clab deploy -t kaltim-erps.yml"
  exit 1
fi

DOCKER_DATA=$(docker inspect \
  -f '{{.Name}},{{range $k, $v := .NetworkSettings.Networks}}{{if $v.IPAddress}}{{$v.IPAddress}}{{break}}{{end}}{{end}}' \
  $CONTAINER_IDS)

log_info "Container ditemukan:"
while IFS= read -r row; do
  log_info "  ${row#/}"
done <<< "$DOCKER_DATA"

HOSTID_BPN="" ; IP_BPN=""
HOSTID_SMD="" ; IP_SMD=""
HOSTID_BTG="" ; IP_BTG=""
HOSTID_ME=""  ; IP_ME=""

echo ""
log_info "=== Memulai Pendaftaran Host ==="

for ROW in $DOCKER_DATA; do
  CLEAN_ROW="${ROW#/}"
  IFS="," read -r CONTAINER_NAME HOST_IP <<< "$CLEAN_ROW"
  HOST_NAME="${CONTAINER_NAME#clab-kaltim-erps-}"

  if [ -z "$HOST_IP" ] || [[ ! "$HOST_NAME" == sw-* ]]; then
    continue
  fi

  case "$HOST_NAME" in
    "sw-bpn")       DISPLAY_NAME="SW-BPN Balikpapan" ;;
    "sw-smd")       DISPLAY_NAME="SW-SMD Samarinda" ;;
    "sw-btg")       DISPLAY_NAME="SW-BTG Bontang" ;;
    "sw-me-kaltim") DISPLAY_NAME="SW-ME Kaltim Metro Ethernet" ;;
    *)              DISPLAY_NAME="SW-${HOST_NAME#sw-}" ;;
  esac

  REGISTERED_ID=$(register_host "$HOST_NAME" "$HOST_IP" "$DISPLAY_NAME")
  log_ok "  >> $HOST_NAME: hostid=$REGISTERED_ID  IP=$HOST_IP"

  case "$HOST_NAME" in
    "sw-bpn")       HOSTID_BPN="$REGISTERED_ID"; IP_BPN="$HOST_IP" ;;
    "sw-smd")       HOSTID_SMD="$REGISTERED_ID"; IP_SMD="$HOST_IP" ;;
    "sw-btg")       HOSTID_BTG="$REGISTERED_ID"; IP_BTG="$HOST_IP" ;;
    "sw-me-kaltim") HOSTID_ME="$REGISTERED_ID";  IP_ME="$HOST_IP"  ;;
  esac
done

echo ""
log_info "Rangkuman Host ID:"
log_info "  sw-bpn       : $HOSTID_BPN  ($IP_BPN)"
log_info "  sw-smd       : $HOSTID_SMD  ($IP_SMD)"
log_info "  sw-btg       : $HOSTID_BTG  ($IP_BTG)"
log_info "  sw-me-kaltim : $HOSTID_ME   ($IP_ME)"

#=============================================================================
# STEP 5: Ambil Icon Switch
#=============================================================================
log_step "STEP 5: Mengambil Icon Map"

ICON_ID=$(zabbix_api "image.get" \
  '{"output":["imageid","name"],"search":{"name":"Switch_(64)"}}' \
  | python3 -c "
import sys, json
r = json.load(sys.stdin).get('result', [])
print(r[0]['imageid'] if r else '')
" 2>/dev/null)

if [ -z "$ICON_ID" ]; then
  ICON_ID=$(zabbix_api "image.get" \
    '{"output":["imageid","name"],"search":{"name":"Switch"}}' \
    | python3 -c "
import sys, json
r = json.load(sys.stdin).get('result', [])
print(r[0]['imageid'] if r else '2')
" 2>/dev/null)
fi

[ -z "$ICON_ID" ] && ICON_ID="2"
log_ok "Icon ID: $ICON_ID"

#=============================================================================
# STEP 6: Buat Zabbix Map
#=============================================================================
log_step "STEP 6: Membuat Zabbix Map"

if [ -z "$HOSTID_BPN" ] || [ -z "$HOSTID_SMD" ] || [ -z "$HOSTID_BTG" ]; then
  log_error "Host ID inti tidak lengkap!"
  log_error "  BPN='$HOSTID_BPN', SMD='$HOSTID_SMD', BTG='$HOSTID_BTG'"
  exit 1
fi

# Hapus map lama jika ada
EXISTING_MAP_ID=$(zabbix_api "map.get" \
  '{"output":["sysmapid"],"filter":{"name":"Kaltim ERPS Ring - Metro Ethernet"}}' \
  | python3 -c "
import sys,json
r=json.load(sys.stdin).get('result',[])
print(r[0]['sysmapid'] if r else '')
" 2>/dev/null)

if [ -n "$EXISTING_MAP_ID" ]; then
  log_warn "Map lama ditemukan (ID: $EXISTING_MAP_ID), menghapus..."
  zabbix_api "map.delete" "[\"$EXISTING_MAP_ID\"]" > /dev/null
  log_ok "Map lama dihapus."
fi

# Elemen & link ME (opsional)
ME_ELEMENT=""
ME_LINK=""
if [ -n "$HOSTID_ME" ]; then
  log_info "sw-me-kaltim ditemukan, ditambahkan ke map."
  ME_ELEMENT=",
    {
      \"selementid\": \"4\",
      \"elementtype\": 0,
      \"elements\": [{\"hostid\": \"$HOSTID_ME\"}],
      \"iconid_off\": \"$ICON_ID\",
      \"label\": \"sw-me-kaltim\nMetro Ethernet\n$IP_ME\",
      \"x\": 511,
      \"y\": 635
    }"
  ME_LINK=",
    {
      \"selementid1\": \"1\",
      \"selementid2\": \"4\",
      \"drawtype\": 0,
      \"color\": \"0055AA\",
      \"label\": \"Uplink Metro\ne1-3 <-> e1-1\"
    }"
else
  log_warn "sw-me-kaltim tidak ditemukan, dilewati."
fi

MAP_RESULT=$(zabbix_api "map.create" "{
  \"name\": \"Kaltim ERPS Ring - Metro Ethernet\",
  \"width\": 1200,
  \"height\": 800,
  \"label_type\": 0,
  \"highlight\": 1,
  \"markelements\": 1,
  \"expandproblem\": 1,
  \"selements\": [
    {
      \"selementid\": \"1\",
      \"elementtype\": 0,
      \"elements\": [{\"hostid\": \"$HOSTID_BPN\"}],
      \"iconid_off\": \"$ICON_ID\",
      \"label\": \"sw-bpn\nBalikpapan\n$IP_BPN\",
      \"x\": 200,
      \"y\": 580
    },
    {
      \"selementid\": \"2\",
      \"elementtype\": 0,
      \"elements\": [{\"hostid\": \"$HOSTID_SMD\"}],
      \"iconid_off\": \"$ICON_ID\",
      \"label\": \"sw-smd\nSamarinda\n$IP_SMD\",
      \"x\": 580,
      \"y\": 300
    },
    {
      \"selementid\": \"3\",
      \"elementtype\": 0,
      \"elements\": [{\"hostid\": \"$HOSTID_BTG\"}],
      \"iconid_off\": \"$ICON_ID\",
      \"label\": \"sw-btg\nBontang\n$IP_BTG\",
      \"x\": 960,
      \"y\": 120
    }${ME_ELEMENT}
  ],
  \"links\": [
    {
      \"selementid1\": \"1\",
      \"selementid2\": \"2\",
      \"drawtype\": 0,
      \"color\": \"00CC00\",
      \"label\": \"BPN-SMD (Primary)\ne1-1 <-> e1-1\"
    },
    {
      \"selementid1\": \"2\",
      \"selementid2\": \"3\",
      \"drawtype\": 0,
      \"color\": \"00CC00\",
      \"label\": \"SMD-BTG (Primary)\ne1-2 <-> e1-1\"
    },
    {
      \"selementid1\": \"3\",
      \"selementid2\": \"1\",
      \"drawtype\": 0,
      \"color\": \"FFAA00\",
      \"label\": \"BTG-BPN (ERPS Backup)\ne1-2 <-> e1-2\"
    }${ME_LINK}
  ]
}")

MAP_ID=$(echo "$MAP_RESULT" | python3 -c "
import sys, json
r = json.load(sys.stdin)
if 'result' in r:
    print(r['result']['sysmapids'][0])
" 2>/dev/null)

if [ -n "$MAP_ID" ]; then
  log_ok "Map berhasil dibuat! ID: $MAP_ID"
else
  log_error "Map gagal dibuat!"
  echo "$MAP_RESULT" | python3 -m json.tool 2>/dev/null
  exit 1
fi

#=============================================================================
# STEP 7: Simpan metadata
#=============================================================================
log_step "STEP 7: Menyimpan Metadata"

METADATA_FILE="/tmp/zabbix-erps-metadata.env"
cat > "$METADATA_FILE" << EOF
# Auto-generated oleh setup-zabbix-hosts.sh - $(date)
ZABBIX_URL="$ZABBIX_URL"
ZABBIX_USER="$ZABBIX_USER"
ZABBIX_PASS="$ZABBIX_PASS"
TEMPLATE_ID="$TEMPLATE_ID"
MAP_ID="$MAP_ID"
HOSTID_BPN="$HOSTID_BPN"
HOSTID_SMD="$HOSTID_SMD"
HOSTID_BTG="$HOSTID_BTG"
HOSTID_ME="$HOSTID_ME"
IP_BPN="$IP_BPN"
IP_SMD="$IP_SMD"
IP_BTG="$IP_BTG"
IP_ME="$IP_ME"
EOF

log_ok "Metadata disimpan ke: $METADATA_FILE"

#=============================================================================
# SELESAI
#=============================================================================
echo ""
echo -e "${GREEN}============================================================${NC}"
echo -e "${GREEN}  SETUP SELESAI!${NC}"
echo -e "${GREEN}============================================================${NC}"
echo ""
log_info "Zabbix Web : http://localhost:8080  (Admin / zabbix)"
log_info "Map        : Monitoring > Maps > Kaltim ERPS Ring - Metro Ethernet"
echo ""
log_info "LANGKAH SELANJUTNYA:"
log_info "  1. Tunggu 2-3 menit agar LLD interface berjalan di Zabbix"
log_info "  2. Jalankan: bash update-map-triggers.sh"
log_info "  3. Buka map -> link berubah MERAH saat interface down"
echo ""