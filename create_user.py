from db import engine, SessionLocal, Base
import models
from models import User
from security import hash_password


def create_admin():
    Base.metadata.create_all(engine)

    session = SessionLocal()

    try:
        admin = session.query(User).filter(User.login == "").first()

        if admin:
            print("Пользователь уже существует.")
        else:
            admin = User(
                login="",
                password_hash=hash_password(""),
                role=""
            )

            session.add(admin)
            session.commit()

            print("Пользователь создан.")
            print("Логин:")
            print("Пароль: ")

    finally:
        session.close()


if __name__ == "__main__":
    create_admin()