from datetime import datetime

from sqlalchemy import Column, Integer, String, Numeric, DateTime, ForeignKey
from sqlalchemy.orm import relationship

from db import Base


class Employee(Base):
    __tablename__ = "employees"

    id = Column(Integer, primary_key=True)
    full_name = Column(String(100), nullable=False)
    position = Column(String(100))
    phone = Column(String(20))


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    login = Column(String(50), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(20), nullable=False, default="manager")  # admin или manager
    

class Car(Base):
    __tablename__ = "cars"

    id = Column(Integer, primary_key=True)
    brand = Column(String(50), nullable=False)
    model = Column(String(50), nullable=False)
    year = Column(Integer, nullable=False)
    price = Column(Numeric(12, 2), nullable=False)
    status = Column(String(20), nullable=False, default="В наличии")
    vin = Column(String(17), unique=True)
    description = Column(String(255))


class Client(Base):
    __tablename__ = "clients"

    id = Column(Integer, primary_key=True)
    full_name = Column(String(100), nullable=False)
    phone = Column(String(20), unique=True, nullable=False)
    email = Column(String(100))


class Sale(Base):
    __tablename__ = "sales"

    id = Column(Integer, primary_key=True)
    sale_date = Column(DateTime, default=datetime.now)

    car_id = Column(Integer, ForeignKey("cars.id"), nullable=False)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    manager_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    seller_id = Column(Integer, ForeignKey("employees.id"), nullable=True)
    seller = relationship("Employee", foreign_keys=[seller_id])
    amount = Column(Numeric(12, 2), nullable=False)
    discount = Column(Numeric(12, 2), default=0)
    extra_services = Column(Numeric(12, 2), default=0)

    car = relationship("Car")
    client = relationship("Client")
    manager = relationship("User")