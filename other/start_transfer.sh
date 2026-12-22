#!/bin/bash
source ~/.bashrc
cd "$(dirname "$0")" || exit 1
/usr/bin/python3 transfer_v3_to_v4.py
