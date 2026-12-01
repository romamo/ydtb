cp -R /home/ydtb/main/systemd/ydtb.service /etc/systemd/system/ydtb.service
systemctl daemon-reload
systemctl start ydtb
systemctl status ydtb

systemctl restart ydtb
