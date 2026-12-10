#!/bin/bash
# For a VPS: installs the RAR/7z tools, the Python packages, then starts the bot
apt-get update && apt-get install -y unrar p7zip-full

pip install -r requirements.txt

python3 bot.py
