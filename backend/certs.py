"""Génération automatique d'un certificat TLS local (localhost + IP Wi-Fi LAN).

Indispensable pour que les téléphones sur le Wi-Fi (Android Chrome / iOS Safari)
autorisent l'accès au microphone (getUserMedia exige un contexte sécurisé HTTPS).
"""
from __future__ import annotations

import datetime
import ipaddress
from pathlib import Path

from .config import CERTS_DIR, get_lan_ip


def ensure_tls_certificate(lan_ip: str | None = None) -> tuple[Path, Path]:
    """Retourne (cert_path, key_path). Régénère le certificat si l'IP LAN change."""
    ip_str = lan_ip or get_lan_ip()
    cert_path = CERTS_DIR / "local-cert.pem"
    key_path = CERTS_DIR / "local-key.pem"
    meta_path = CERTS_DIR / "cert-ip.txt"

    if cert_path.exists() and key_path.exists() and meta_path.exists():
        if meta_path.read_text(encoding="utf-8").strip() == ip_str:
            return cert_path, key_path

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "FR"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Chroniques MJ Local"),
            x509.NameAttribute(NameOID.COMMON_NAME, ip_str),
        ]
    )

    san_entries: list[x509.GeneralName] = [
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
    ]
    try:
        ip_obj = ipaddress.ip_address(ip_str)
        if str(ip_obj) != "127.0.0.1":
            san_entries.append(x509.IPAddress(ip_obj))
    except ValueError:
        pass

    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )

    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    meta_path.write_text(ip_str, encoding="utf-8")
    return cert_path, key_path
