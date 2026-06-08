#!/bin/bash
#=============================================================================
# Zabbix Host Registration Script (Zabbix 7.x API)
# Mendaftarkan host Containerlab ke Zabbix via API
# Topology: ERPS Ring - Balikpapan, Samarinda, Bontang (Kaltim)
#=============================================================================

ZABBIX_URL="http://localhost:8080/api_jsonrpc.php"
ZABBIX_USER="Admin"
ZABBIX_PASS="zabbix"

# Colors for output
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

log_info()  { echo -e "${CYAN}[INFO]${NC}  $1" >&2; }
log_ok()    { echo -e "${GREEN}[OK]${NC}    $1" >&2; }
log_warn()  { echo -e "${YELLOW}[WARN]${NC}  $1" >&2; }
log_error() { echo -e "${RED}[ERROR]${NC} $1" >&2; }

# Helper: call Zabbix API (Zabbix 7.x uses Bearer token, not auth param)
zabbix_api() {
  local METHOD=$1
  local PARAMS=$2
  
  if [ -z "$AUTH_TOKEN" ]; then
    # No auth yet (for login)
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

#-----------------------------------------------------------------------------
# Step 1: Authenticate to Zabbix API
#-----------------------------------------------------------------------------
log_info "Authenticating to Zabbix API..."

AUTH_TOKEN=$(zabbix_api "user.login" "{\"username\":\"$ZABBIX_USER\",\"password\":\"$ZABBIX_PASS\"}" \
  | python3 -c "import sys,json; print(json.load(sys.stdin).get('result',''))")

if [ -z "$AUTH_TOKEN" ]; then
  log_error "Failed to authenticate! Check Zabbix URL and credentials."
  exit 1
fi
log_ok "Authenticated. Token: ${AUTH_TOKEN:0:10}..."

#-----------------------------------------------------------------------------
# Step 2: Get Template ID for "ICMP Ping"
#-----------------------------------------------------------------------------
log_info "Looking up ICMP Ping template..."

TEMPLATE_RESULT=$(zabbix_api "template.get" '{"output":["templateid","name"],"search":{"name":"ICMP"}}')
TEMPLATE_ID=$(echo "$TEMPLATE_RESULT" | python3 -c "
import sys, json
data = json.load(sys.stdin)
results = data.get('result', [])
for r in results:
    if 'ICMP' in r['name'] and 'Ping' in r['name']:
        print(r['templateid'])
        break
else:
    if results:
        print(results[0]['templateid'])
" 2>/dev/null)

if [ -z "$TEMPLATE_ID" ]; then
  log_warn "No ICMP template found by search. Listing all templates..."
  zabbix_api "template.get" '{"output":["templateid","name"],"limit":30}' | python3 -c "
import sys, json
data = json.load(sys.stdin)
for t in data.get('result', []):
    print(f'  {t[\"templateid\"]}: {t[\"name\"]}')
"
  echo ""
  read -p "Enter template ID to use: " TEMPLATE_ID
fi

log_ok "Template ID: $TEMPLATE_ID"
TEMPLATE_NAME=$(echo "$TEMPLATE_RESULT" | python3 -c "
import sys, json
data = json.load(sys.stdin)
for r in data.get('result', []):
    if r['templateid'] == '$TEMPLATE_ID':
        print(r['name'])
        break
" 2>/dev/null)
log_info "Template name: $TEMPLATE_NAME"

#-----------------------------------------------------------------------------
# Step 3: Create Host Group "Kaltim ERPS Ring"
#-----------------------------------------------------------------------------
log_info "Creating host group 'Kaltim ERPS Ring'..."

GROUP_RESULT=$(zabbix_api "hostgroup.create" '{"name":"Kaltim ERPS Ring"}')
GROUP_ID=$(echo "$GROUP_RESULT" | python3 -c "
import sys, json
r = json.load(sys.stdin)
if 'result' in r:
    print(r['result']['groupids'][0])
" 2>/dev/null)

if [ -z "$GROUP_ID" ]; then
  log_warn "Group might already exist, looking it up..."
  GROUP_ID=$(zabbix_api "hostgroup.get" '{"output":["groupid"],"filter":{"name":"Kaltim ERPS Ring"}}' \
    | python3 -c "import sys,json; r=json.load(sys.stdin)['result']; print(r[0]['groupid'] if r else '')")
fi
log_ok "Host Group ID: $GROUP_ID"

#-----------------------------------------------------------------------------
# Step 4: Register Hosts
#-----------------------------------------------------------------------------
register_host() {
  local HOST_NAME=$1
  local HOST_IP=$2
  local DISPLAY_NAME=$3
  
  log_info "Registering host: $DISPLAY_NAME ($HOST_NAME @ $HOST_IP)..."
  
  RESULT=$(zabbix_api "host.create" "{
    \"host\": \"$HOST_NAME\",
    \"name\": \"$DISPLAY_NAME\",
    \"groups\": [{\"groupid\": \"$GROUP_ID\"}],
    \"templates\": [{\"templateid\": \"$TEMPLATE_ID\"}],
    \"interfaces\": [{
      \"type\": 1,
      \"main\": 1,
      \"useip\": 1,
      \"ip\": \"$HOST_IP\",
      \"dns\": \"\",
      \"port\": \"10050\"
    }],
    \"tags\": [
      {\"tag\": \"Location\", \"value\": \"Kaltim\"},
      {\"tag\": \"Type\", \"value\": \"L2 Switch\"},
      {\"tag\": \"Protocol\", \"value\": \"ERPS\"}
    ],
    \"description\": \"$DISPLAY_NAME - ERPS Ring Node (Containerlab)\"
  }")
  
  HOST_ID=$(echo "$RESULT" | python3 -c "
import sys, json
r = json.load(sys.stdin)
if 'result' in r:
    print(r['result']['hostids'][0])
" 2>/dev/null)
  
  if [ -n "$HOST_ID" ]; then
    log_ok "Created: $HOST_NAME (hostid=$HOST_ID)"
  else
    ERROR=$(echo "$RESULT" | python3 -c "
import sys, json
r = json.load(sys.stdin)
print(r.get('error',{}).get('data','Unknown'))
" 2>/dev/null)
    log_warn "Host may already exist: $ERROR"
    
    # Try to get existing host ID
    HOST_ID=$(zabbix_api "host.get" "{\"output\":[\"hostid\"],\"filter\":{\"host\":\"$HOST_NAME\"}}" \
      | python3 -c "import sys,json; r=json.load(sys.stdin)['result']; print(r[0]['hostid'] if r else '')")
    log_ok "Existing host found: $HOST_NAME (hostid=$HOST_ID)"
  fi
  
  echo "$HOST_ID"
}

#-----------------------------------------------------------------------------
# Step 4.1: Dynamic Host Discovery via Containerlab
#-----------------------------------------------------------------------------
echo ""
log_info "Scanning running Containerlab topology for new hosts..."

# Menggunakan Docker API secara langsung untuk bypass error 'clab inspect'
log_info "Querying Docker directly for running nodes..."

# Cari container yang namanya berawalan clab-kaltim-erps-sw- (termasuk yang sedang stop)
CONTAINER_IDS=$(docker ps -a -q -f name=^clab-kaltim-erps-sw-)

if [ -z "$CONTAINER_IDS" ]; then
  log_error "No running Containerlab nodes found in Docker!"
  exit 1
fi

# Ambil format: /container_name,ip_address
# Menggunakan IPAMConfig.IPv4Address karena IPAddress bisa berisi 'invalid IP' jika container stop
DOCKER_DATA=$(docker inspect -f '{{.Name}},{{range .NetworkSettings.Networks}}{{.IPAMConfig.IPv4Address}}{{end}}' $CONTAINER_IDS)

echo ""
log_info "=== Host Registration Summary ==="

# Inisialisasi variabel host ID untuk Step 6 (map)
# Inisialisasi variabel host ID untuk Step 6 (map)
HOSTID_BPN=""
HOSTID_SMD=""
HOSTID_BTG=""
HOSTID_ME=""

# Looping melalui data dari Docker dan daftarkan ke Zabbix
for ROW in $DOCKER_DATA; do
  # Hilangkan slash (/) di awal nama container bawaan docker
  CLEAN_ROW="${ROW#/}"
  
  # Pisahkan berdasarkan koma
  IFS="," read -r CONTAINER_NAME HOST_IP <<< "$CLEAN_ROW"
  
  # Ekstrak nama asli node (clab-kaltim-erps-sw-me-kaltim -> sw-me-kaltim)
  HOST_NAME="${CONTAINER_NAME#clab-kaltim-erps-}"
  
  # Lewati jika IP kosong atau bukan sw-
  if [ -z "$HOST_IP" ] || [[ ! "$HOST_NAME" == sw-* ]]; then
      continue
  fi

  # Format nama tampilan
  DISPLAY_NAME="SW-${HOST_NAME#sw-} (Auto-ME)"
  
  # Jalankan fungsi register yang sudah ada
  REGISTERED_ID=$(register_host "$HOST_NAME" "$HOST_IP" "$DISPLAY_NAME")
  log_ok "$HOST_NAME: hostid=$REGISTERED_ID  IP=$HOST_IP"
  
  # Simpan ID per node untuk pembuatan Map (Step 6)
  case "$HOST_NAME" in
    "sw-bpn") HOSTID_BPN="$REGISTERED_ID" ;;
    "sw-smd") HOSTID_SMD="$REGISTERED_ID" ;;
    "sw-btg") HOSTID_BTG="$REGISTERED_ID" ;;
    "sw-me-kaltim") HOSTID_ME="$REGISTERED_ID" ;;
  esac
done

#-----------------------------------------------------------------------------
# Step 5: Get icon IDs for the map
#-----------------------------------------------------------------------------
log_info "Getting available icon IDs..."
ICON_ID=$(zabbix_api "image.get" '{"output":["imageid","name"],"search":{"name":"Switch"}}' \
  | python3 -c "
import sys, json
r = json.load(sys.stdin).get('result', [])
if r:
    print(r[0]['imageid'])
else:
    print('2')  # fallback to default icon
" 2>/dev/null)
log_ok "Icon ID: $ICON_ID"

#-----------------------------------------------------------------------------
# Step 6: Create Zabbix Map
#-----------------------------------------------------------------------------
log_info "Creating Zabbix Map: Kaltim ERPS Ring..."

# Hapus map lama jika ada agar bisa recreate dengan node baru
EXISTING_MAP_ID=$(zabbix_api "map.get" '{"output":["sysmapid"],"filter":{"name":"Kaltim ERPS Ring - Metro Ethernet"}}' | python3 -c "import sys,json; r=json.load(sys.stdin).get('result',[]); print(r[0]['sysmapid'] if r else '')" 2>/dev/null)
if [ -n "$EXISTING_MAP_ID" ]; then
  log_warn "Map already exists (ID: $EXISTING_MAP_ID). Deleting to recreate..."
  zabbix_api "map.delete" "[\"$EXISTING_MAP_ID\"]" > /dev/null
fi

if [ -z "$HOSTID_BPN" ] || [ -z "$HOSTID_SMD" ] || [ -z "$HOSTID_BTG" ]; then
  log_error "Missing one or more core host IDs (BPN: '$HOSTID_BPN', SMD: '$HOSTID_SMD', BTG: '$HOSTID_BTG')."
  log_error "Map creation aborted to prevent API errors."
  exit 1
fi

ME_ELEMENT=""
ME_LINK=""
if [ -n "$HOSTID_ME" ]; then
  log_info "sw-me-kaltim ID found. Adding to map..."
  ME_ELEMENT=",
    {
      \"selementid\": \"4\",
      \"elementtype\": 0,
      \"elements\": [{\"hostid\": \"$HOSTID_ME\"}],
      \"iconid_off\": \"$ICON_ID\",
      \"label\": \"sw-me-kaltim\\nMetro Ethernet\\n172.20.20.7\",
      \"x\": 511,
      \"y\": 635
    }"
  ME_LINK=",
    {
      \"selementid1\": \"1\",
      \"selementid2\": \"4\",
      \"color\": \"0000CC\",
      \"label\": \"Uplink Metro\\ne1-3 - e1-1\"
    }"
else
  log_warn "sw-me-kaltim ID is empty! It will be skipped from the map."
fi

MAP_RESULT=$(zabbix_api "map.create" "{
  \"name\": \"Kaltim ERPS Ring - Metro Ethernet\",
  \"width\": 1200,
  \"height\": 800,
  \"label_type\": 0,
  \"selements\": [
    {
      \"selementid\": \"1\",
      \"elementtype\": 0,
      \"elements\": [{\"hostid\": \"$HOSTID_BPN\"}],
      \"iconid_off\": \"$ICON_ID\",
      \"label\": \"sw-bpn\\nBalikpapan\\n172.20.20.2\",
      \"x\": 200,
      \"y\": 600
    },
    {
      \"selementid\": \"2\",
      \"elementtype\": 0,
      \"elements\": [{\"hostid\": \"$HOSTID_SMD\"}],
      \"iconid_off\": \"$ICON_ID\",
      \"label\": \"sw-smd\\nSamarinda\\n172.20.20.3\",
      \"x\": 600,
      \"y\": 300
    },
    {
      \"selementid\": \"3\",
      \"elementtype\": 0,
      \"elements\": [{\"hostid\": \"$HOSTID_BTG\"}],
      \"iconid_off\": \"$ICON_ID\",
      \"label\": \"sw-btg\\nBontang\\n172.20.20.4\",
      \"x\": 1000,
      \"y\": 150
    }${ME_ELEMENT}
  ],
  \"links\": [
    {
      \"selementid1\": \"1\",
      \"selementid2\": \"2\",
      \"color\": \"00CC00\",
      \"label\": \"BPN-SMD (Primary)\\ne1-1\"
    },
    {
      \"selementid1\": \"2\",
      \"selementid2\": \"3\",
      \"color\": \"00CC00\",
      \"label\": \"SMD-BTG (Primary)\\ne1-2 - e1-1\"
    },
    {
      \"selementid1\": \"3\",
      \"selementid2\": \"1\",
      \"color\": \"FFAA00\",
      \"label\": \"BTG-BPN (ERPS Backup)\\ne1-2 - e1-2\"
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
  log_ok "Map created! ID: $MAP_ID"
else
  log_error "Map creation failed!"
  echo "$MAP_RESULT" | python3 -m json.tool 2>/dev/null
fi

echo ""
log_info "=== Setup Complete! ==="
log_info "Zabbix Web: http://localhost:8080"
log_info "Login: Admin / zabbix"
log_info "Map: Monitoring > Maps > Kaltim ERPS Ring"
