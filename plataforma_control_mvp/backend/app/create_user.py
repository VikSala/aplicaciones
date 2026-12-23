"""Provision a first account without publishing open registration."""
import getpass
import sys
from app.db import init_db, SessionLocal
from app.models import User
from app.security import hash_password


def main():
    init_db()
    username = input("Usuario (alias, DNI o correo): ").strip().casefold()
    name = input("Nombre: ").strip()
    password = getpass.getpass("Contraseña: ")
    if not password or len(password) > 200 or not name or not username or len(username) > 255:
        print("Datos inválidos", file=sys.stderr)
        raise SystemExit(1)
    with SessionLocal() as db:
        if db.query(User).filter_by(email=username).first():
            print("Usuario existente", file=sys.stderr)
            raise SystemExit(1)
        db.add(User(email=username, display_name=name, password_hash=hash_password(password)))
        db.commit()
    print("Usuario creado")


if __name__ == "__main__":
    main()
