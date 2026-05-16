#!/bin/bash
sudo mkdir -p /var/run/docker/netns
while true; do
  for pid in $(docker ps -q); do
    cpid=$(docker inspect -f '{{.State.Pid}}' $pid 2>/dev/null)
    cnetns=$(docker inspect -f '{{.NetworkSettings.SandboxKey}}' $pid 2>/dev/null)
    if [ ! -z "$cnetns" ]; then
      cnetns_file=$(basename $cnetns)
      if [ ! -f "/var/run/docker/netns/$cnetns_file" ] && [ ! -z "$cpid" ] && [ "$cpid" != "0" ]; then
         sudo ln -sf /proc/$cpid/ns/net /var/run/docker/netns/$cnetns_file 2>/dev/null
         echo "Linked $cnetns_file for PID $cpid"
      fi
    fi
  done
  sleep 0.1
done
