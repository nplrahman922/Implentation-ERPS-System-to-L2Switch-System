#!/bin/bash

sudo clab destroy -t Kaltim-test.clab.yml --cleanup 2>&1 | tee destroy-kaltim.log

echo "Topology is sudah dihentikan!"
echo "Silahkan hapus log dengan perintah: rm deploy-kaltim.log destroy-kaltim.log"