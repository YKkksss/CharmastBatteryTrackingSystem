set -euo pipefail
cd /opt/utopia/docker
install -d -m 0700 /run/utopia-keys
for kind in cos ses
do
    systemd-creds decrypt --name="pbdmps-$kind.json" "/etc/pbdmps/credentials/$kind.cred" - > "/run/utopia-keys/$kind.json"
    chown 10001:10001 "/run/utopia-keys/$kind.json"
    chmod 400 "/run/utopia-keys/$kind.json"
    test -s "/run/utopia-keys/$kind.json"
done
install -d -m 2770 /run/utopia-visits
chown 101:10001 /run/utopia-visits
install -d -m 0700 volumes/utopia-api-1/files volumes/utopia-worker-1/work
install -d -m 0755 volumes/utopia-public-1/published
chown 10001:10001 volumes/utopia-api-1/files volumes/utopia-worker-1/work volumes/utopia-public-1/published
if [ ! -e .env ]
then
    umask 077
    printf '%s\n' 'COMPOSE_PROJECT_NAME=utopia' 'COMPOSE_FILE=docker-compose.yaml:docker-compose.visits.yaml:docker-compose.utopia.yaml' 'COMPOSE_PROFILES=app' 'CORS_ORIGINS=https://43.157.63.56:30080' 'PBDMPS_AUTH_ORIGINS=https://43.157.63.56:30080' 'PBDMPS_VISIT_SPOOL_DIRECTORY=/run/utopia-visits' 'PBDMPS_DOMAIN_VERIFICATION_TARGETS={"charmast":{"support.charmast.com":["43.157.63.56"]},"veger":{"support.vegerpower.com":["43.157.63.56"]},"szutopia":{"support.szutopia.com":["43.157.63.56"]}}' > .env
    printf 'POSTGRES_PASSWORD=' >> .env
    openssl rand -hex 32 >> .env
    printf 'PBDMPS_VISIT_HASH_KEY=' >> .env
    openssl rand -hex 32 >> .env
fi
