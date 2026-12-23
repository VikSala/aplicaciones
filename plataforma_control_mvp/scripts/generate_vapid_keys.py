"""Generate P-256 VAPID keys. Copy values to local .env; never commit them."""
import base64
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization

def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

if __name__ == '__main__':
    key = ec.generate_private_key(ec.SECP256R1())
    print('WEB_PUSH_VAPID_PRIVATE_KEY=' + b64(key.private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption())))
    print('WEB_PUSH_VAPID_PUBLIC_KEY=' + b64(key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)))
    print('WEB_PUSH_VAPID_SUBJECT=mailto:tu-correo@empresa.es')
