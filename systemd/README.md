# Running ydtb with systemd

An example for a Linux host; every name and path below is an example.

1. Create the service user and its data folder:

   ```bash
   sudo useradd --system --home-dir /var/lib/ydtb --create-home ydtb
   ```

2. Install a release of the bot as a command (replace `vX.Y.Z` with a [release](https://github.com/romamo/ydtb/releases)). The tool and its Python go under `/opt/uv`, which the service user can read, not under root's home:

   ```bash
   sudo UV_TOOL_DIR=/opt/uv/tools UV_PYTHON_INSTALL_DIR=/opt/uv/python UV_TOOL_BIN_DIR=/usr/local/bin uv tool install --python 3.14 git+https://github.com/romamo/ydtb@vX.Y.Z
   ```

3. Put `API_ID`, `API_HASH` and `BOT_TOKEN` into `/etc/ydtb.env` (`sudo chmod 600 /etc/ydtb.env`)

4. Install and start the unit:

   ```bash
   sudo cp systemd/ydtb.service /etc/systemd/system/ydtb.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now ydtb
   journalctl -u ydtb -f
   ```

To upgrade, run step 2 again with the new release and `--force`, then `sudo systemctl restart ydtb`.
