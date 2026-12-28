#!/bin/bash
cd "$(dirname "$0")" && ./setup.sh && exec python3 server.py
