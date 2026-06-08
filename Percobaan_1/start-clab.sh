#!/bin/bash

sudo clab deploy -t Kaltim-test.clab.yml 2>&1 | tee deploy-kaltim.log

echo "Topology is sedang berjalan!"