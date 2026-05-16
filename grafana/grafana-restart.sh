#!/bin/bash

echo "Membersihkan container lama (jika ada)..."
docker rm -f grafana 2>/dev/null

echo "Menjalankan container Grafana baru dengan penyimpanan permanen..."
docker run -d \
  --name=grafana \
  --network=clab \
  -p 3000:3000 \
  --add-host=host.docker.internal:host-gateway \
  -v grafana-storage:/var/lib/grafana \
  --restart=unless-stopped \
  grafana/grafana:latest

echo "Menunggu 10 detik agar Grafana selesai booting..."
sleep 10

echo "Menginstal plugin Zabbix..."
docker exec grafana grafana-cli plugins install alexanderzobnin-zabbix-app

echo "Me-restart container untuk mengaktifkan plugin..."
docker restart grafana

echo "Selesai! Grafana dan Plugin Zabbix sudah siap."
echo "Silakan buka browser dan akses: http://localhost:3000"