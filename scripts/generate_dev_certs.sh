#!/usr/bin/env bash
set -e
CERT_DIR="deploy/certs"
mkdir -p "$CERT_DIR"
if [ -f "$CERT_DIR/server.crt" ]; then
    echo "Certificates already exist in $CERT_DIR. Skipping."
    exit 0
fi
echo "Generating self-signed certificate for localhost..."
openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
    -keyout "$CERT_DIR/server.key" \
    -out "$CERT_DIR/server.crt" \
    -subj "/C=UG/ST=Kampala/L=Kampala/O=ZukoIntel/CN=localhost"
echo "Done. Certificates are in $CERT_DIR/"
