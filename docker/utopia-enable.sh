set -eu
cd /opt/utopia/docker
install -m 0644 utopia-keys.service /etc/systemd/system/
install -m 0644 utopia.nginx /etc/nginx/sites-available/utopia
ln -sfn /etc/nginx/sites-available/utopia /etc/nginx/sites-enabled/utopia
if [ -L /etc/nginx/sites-enabled/default ]; then unlink /etc/nginx/sites-enabled/default; fi
nginx -t
systemctl daemon-reload
systemctl enable utopia-keys.service nginx docker
systemctl reload nginx
systemctl disable --now certbot.timer
install -m 0644 utopia-renew /etc/cron.d/utopia-renew
systemctl is-active cron
systemctl is-enabled utopia-keys.service
