# -*- coding: utf-8 -*-
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

from odoo.tools import BinaryBytes

SELF_SIGNED_PASSWORD = "Test1234"


def make_certificate(env, company, eic="CZ8551015704", days_valid=365, name="EET vlastní test"):
    """Pokladní certifikát, který nevydala CA EET (modul ho jen varuje, neblokuje).

    Slouží tam, kde test potřebuje produkci (testovací certifikát FS je jen pro playground)
    nebo vlastní konec platnosti. Server FS by s ním podepsané zprávy odmítl, testy ale
    odesílání nahrazují falešným serverem.
    """
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, eic), x509.NameAttribute(NameOID.COUNTRY_NAME, "CZ")])
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=days_valid))
        .sign(key, hashes.SHA256())
    )
    content = pkcs12.serialize_key_and_certificates(
        b"eet", key, certificate, None, serialization.BestAvailableEncryption(SELF_SIGNED_PASSWORD.encode())
    )
    return env["certificate.certificate"].create({
        "name": name,
        "scope": "eet",
        "company_id": company.id,
        "content": BinaryBytes(content),
        "pkcs12_password": SELF_SIGNED_PASSWORD,
    })
