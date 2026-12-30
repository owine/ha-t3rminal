# Terminals start with Debian's PATH. Only for t3: agents control this folder.
if [ "$(id -u)" = 61000 ]; then PATH=$PATH:/data/home/.local/bin; fi
