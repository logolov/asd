import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

os.environ["PGCLIENTENCODING"] = "UTF8"
DB_USER = "postgres"
DB_PASSWORD = "17012008"  
DB_HOST = "localhost"
DB_PORT = "5432"
DB_NAME = "avtosalon"

DB_SSL = "prefer"   

DATABASE_URL = f"postgresql+psycopg2://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

connect_args = {"client_encoding": "utf8"}
if DB_SSL:
    connect_args["sslmode"] = DB_SSL

engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
Base = declarative_base()