import sys
import os
import glob
import shutil
import subprocess
import logging
from datetime import datetime, date

from PyQt5.QtWidgets import (
    QApplication, QDialog, QMainWindow, QWidget, QMessageBox,
    QTableWidgetItem, QHeaderView, QAbstractItemView, QFileDialog
)
from PyQt5.QtCore import Qt, QDate
from PyQt5 import uic
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from db import SessionLocal, DB_USER, DB_PASSWORD, DB_HOST, DB_PORT, DB_NAME
from models import User, Car, Client, Employee, Sale
from security import verify_password

# Папка проекта (рядом с main.py лежат формы из Qt Designer)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_ui(filename, widget):
    """Загружает форму, нарисованную в Qt Designer."""
    path = os.path.join(BASE_DIR, filename)
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"Не найден файл формы «{filename}».\n"
            f"Создайте форму в Qt Designer и сохраните её в папку:\n{BASE_DIR}")
    uic.loadUi(path, widget)


# ============================================================
# ЛОГИРОВАНИЕ (ТЗ п. 5.6.7, 5.7.6)
# ============================================================
LOG_FILE = os.path.join(BASE_DIR, "app.log")

log = logging.getLogger("avtosalon")
log.setLevel(logging.INFO)
log.handlers.clear()

file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
file_handler.setLevel(logging.INFO)
file_handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
log.addHandler(file_handler)


# Глобальный перехват непредвиденных ошибок (ТЗ п. 5.6.7)
def exception_hook(exc_type, exc_value, exc_tb):
    # Не логируем KeyboardInterrupt — это просто закрытие программы
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_tb)
        return
    log.critical("Необработанная ошибка", exc_info=(exc_type, exc_value, exc_tb))
    sys.__excepthook__(exc_type, exc_value, exc_tb)


sys.excepthook = exception_hook


# ============================================================
# РУССКИЕ ДИАЛОГОВЫЕ ОКНА (ТЗ: полная русская локализация)
# ============================================================
def ask_yes_no(parent, title, text):
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Question)
    box.setWindowTitle(title)
    box.setText(text)
    btn_yes = box.addButton("Да", QMessageBox.YesRole)
    btn_no = box.addButton("Нет", QMessageBox.NoRole)
    box.setDefaultButton(btn_no)
    box.exec_()
    return box.clickedButton() == btn_yes


def show_info(parent, title, text):
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Information)
    box.setWindowTitle(title)
    box.setText(text)
    box.addButton("ОК", QMessageBox.AcceptRole)
    box.exec_()


def show_warning(parent, title, text):
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Warning)
    box.setWindowTitle(title)
    box.setText(text)
    box.addButton("ОК", QMessageBox.AcceptRole)
    box.exec_()


def show_error(parent, title, text):
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Critical)
    box.setWindowTitle(title)
    box.setText(text)
    box.addButton("ОК", QMessageBox.AcceptRole)
    box.exec_()


# ============================================================
# ОКНО ВХОДА (интерфейс из login.ui)
# ============================================================
class LoginWindow(QDialog):
    MAX_ATTEMPTS = 5

    def __init__(self):
        super().__init__()
        self.current_user = None
        self.attempts = 0
        load_ui("login.ui", self)
        self.btn_login.clicked.connect(self.check_login)

    def check_login(self):
        login = self.login_edit.text().strip()
        password = self.password_edit.text()
        session = SessionLocal()
        try:
            user = session.query(User).filter(User.login == login).first()
            if user and verify_password(password, user.password_hash):
                self.current_user = {"id": user.id, "login": user.login, "role": user.role}
                log.info(f"Пользователь {login} вошел в систему")
                self.accept()
            else:
                self.attempts += 1
                left = self.MAX_ATTEMPTS - self.attempts
                if left <= 0:
                    log.warning(f"Превышено число попыток входа для логина {login}")
                    show_error(self, "Блокировка",
                               "Превышено количество попыток входа.\nПриложение будет закрыто.")
                    self.reject()
                else:
                    show_warning(self, "Ошибка входа",
                                 f"Неверный логин или пароль.\nОсталось попыток: {left}")
        except Exception as e:
            show_error(self, "Ошибка БД", f"Не удалось подключиться к базе данных.\n\n{e}")
        finally:
            session.close()


# ============================================================
# ВКЛАДКА: АВТОМОБИЛИ (интерфейс из cars_tab.ui)
# ============================================================
class CarsTab(QWidget):
    def __init__(self, user=None):
        super().__init__()
        load_ui("cars_tab.ui", self)

        # Подключение сигналов — логика
        self.btn_find.clicked.connect(self.load_cars)
        self.btn_reset.clicked.connect(self.reset_filters)
        self.btn_add.clicked.connect(lambda: self.open_dialog())
        self.btn_edit.clicked.connect(self.edit_car)
        self.btn_delete.clicked.connect(self.delete_car)

        # Разграничение прав: менеджер видит только просмотр и фильтрацию
        if user is None or user.get("role") != "admin":
            self.btn_add.hide()
            self.btn_edit.hide()
            self.btn_delete.hide()

        # Настройки таблицы — QTableWidget не позволяет полноценно настроить
        # заголовки и режимы растяжения в Designer, поэтому это задаётся кодом
        self.table_cars.setColumnCount(8)
        self.table_cars.setHorizontalHeaderLabels(
            ["ID", "Марка", "Модель", "Год", "Цена", "VIN", "Статус", "Описание"])
        self.table_cars.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_cars.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_cars.setWordWrap(True)

        header = self.table_cars.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Fixed)      # ID
        self.table_cars.setColumnWidth(0, 50)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)  # Марка
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)  # Модель
        header.setSectionResizeMode(3, QHeaderView.Fixed)      # Год
        self.table_cars.setColumnWidth(3, 70)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)  # Цена
        header.setSectionResizeMode(5, QHeaderView.ResizeToContents)  # VIN
        header.setSectionResizeMode(6, QHeaderView.ResizeToContents)  # Статус
        header.setSectionResizeMode(7, QHeaderView.Stretch)    # Описание

        self.table_cars.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)

        self.load_cars()

    def reset_filters(self):
        self.search_brand.clear()
        self.search_model.clear()
        self.price_min.setValue(0)
        self.price_max.setValue(0)
        self.year_filter.setValue(0)
        self.status_filter.setCurrentIndex(0)
        self.load_cars()

    def load_cars(self):
        brand = self.search_brand.text().strip()
        model = self.search_model.text().strip()
        p_min = self.price_min.value()
        p_max = self.price_max.value()
        year = self.year_filter.value()
        status = self.status_filter.currentText()

        session = SessionLocal()
        try:
            q = session.query(Car)
            if brand:
                q = q.filter(Car.brand.ilike(f"%{brand}%"))
            if model:
                q = q.filter(Car.model.ilike(f"%{model}%"))
            if p_min > 0:
                q = q.filter(Car.price >= p_min)
            if p_max > 0:
                q = q.filter(Car.price <= p_max)
            if year > 0:
                q = q.filter(Car.year == year)
            if status != "Все статусы":
                q = q.filter(Car.status == status)
            cars = q.order_by(Car.id).all()

            self.table_cars.setRowCount(len(cars))
            for row, car in enumerate(cars):
                self.table_cars.setItem(row, 0, QTableWidgetItem(str(car.id)))
                self.table_cars.setItem(row, 1, QTableWidgetItem(car.brand))
                self.table_cars.setItem(row, 2, QTableWidgetItem(car.model))
                self.table_cars.setItem(row, 3, QTableWidgetItem(str(car.year)))
                self.table_cars.setItem(row, 4, QTableWidgetItem(f"{float(car.price):,.2f}"))
                self.table_cars.setItem(row, 5, QTableWidgetItem(car.vin or "-"))
                st = QTableWidgetItem(car.status)
                st.setForeground(Qt.red if car.status == "Продан" else Qt.darkGreen)
                self.table_cars.setItem(row, 6, st)
                self.table_cars.setItem(row, 7, QTableWidgetItem(car.description or "-"))
        except Exception as e:
            show_error(self, "Ошибка", f"Не удалось загрузить автомобили:\n{e}")
        finally:
            session.close()

    def refresh(self):
        self.load_cars()

    def get_selected_id(self):
        rows = self.table_cars.selectionModel().selectedRows()
        if not rows:
            show_warning(self, "Внимание", "Сначала выберите строку в таблице!")
            return None
        return int(self.table_cars.item(rows[0].row(), 0).text())

    def open_dialog(self, car_id=None):
        dialog = CarDialog(self, car_id)
        if dialog.exec_() == QDialog.Accepted:
            self.load_cars()

    def edit_car(self):
        car_id = self.get_selected_id()
        if car_id:
            self.open_dialog(car_id)

    def delete_car(self):
        car_id = self.get_selected_id()
        if not car_id:
            return
        if not ask_yes_no(self, "Подтверждение", "Удалить этот автомобиль?"):
            return
        session = SessionLocal()
        try:
            car = session.get(Car, car_id)
            has_sale = session.query(Sale).filter(Sale.car_id == car_id).first()
            if has_sale or car.status == "Продан":
                show_warning(self, "Ошибка",
                             "Нельзя удалить автомобиль: по нему уже есть сделка купли-продажи!")
                return
            session.delete(car)
            session.commit()
            log.info(f"Удален автомобиль ID={car_id}")
            self.load_cars()
        except Exception as e:
            session.rollback()
            show_error(self, "Ошибка", f"Не удалось удалить:\n{e}")
        finally:
            session.close()


# ============================================================
# ДИАЛОГ АВТОМОБИЛЯ (интерфейс из car_dialog.ui)
# ============================================================
class CarDialog(QDialog):
    def __init__(self, parent=None, car_id=None):
        super().__init__(parent)
        self.car_id = car_id
        load_ui("car_dialog.ui", self)

        # Динамическая смена заголовка — логика, не дублирует Designer
        if car_id:
            self.setWindowTitle("Редактирование автомобиля")

        # Подключение сигналов
        self.btn_save.clicked.connect(self.save_data)
        self.btn_cancel.clicked.connect(self.reject)

        # Заполнение полей при редактировании — логика
        if car_id:
            session = SessionLocal()
            try:
                car = session.get(Car, car_id)
                self.brand_edit.setText(car.brand or "")
                self.model_edit.setText(car.model or "")
                self.year_spin.setValue(car.year)
                self.price_spin.setValue(float(car.price))
                self.vin_edit.setText(car.vin or "")
                self.desc_edit.setText(car.description or "")
                self.status_combo.setCurrentText(car.status)
            finally:
                session.close()

    def save_data(self):
        if not self.brand_edit.text().strip() or not self.model_edit.text().strip():
            show_warning(self, "Ошибка", "Марка и модель не могут быть пустыми!")
            return
        session = SessionLocal()
        try:
            if self.car_id:
                car = session.get(Car, self.car_id)
            else:
                car = Car()
                session.add(car)
            car.brand = self.brand_edit.text().strip()
            car.model = self.model_edit.text().strip()
            car.year = self.year_spin.value()
            car.price = self.price_spin.value()
            car.vin = self.vin_edit.text().strip() or None
            car.description = self.desc_edit.text().strip() or None
            car.status = self.status_combo.currentText()
            session.commit()
            log.info(f"Сохранен автомобиль: {car.brand} {car.model} (ID={car.id})")
            self.accept()
        except IntegrityError:
            session.rollback()
            show_warning(self, "Ошибка", "Автомобиль с таким VIN уже существует!")
        except Exception as e:
            session.rollback()
            show_error(self, "Ошибка БД", f"Не удалось сохранить:\n{e}")
        finally:
            session.close()


# ============================================================
# ВКЛАДКА: КЛИЕНТЫ (интерфейс из clients_tab.ui)
# ============================================================
class ClientsTab(QWidget):
    def __init__(self):
        super().__init__()
        load_ui("clients_tab.ui", self)

        self.btn_add.clicked.connect(lambda: self.open_dialog())
        self.btn_edit.clicked.connect(self.edit_client)
        self.btn_delete.clicked.connect(self.delete_client)
        self.btn_history.clicked.connect(self.show_history)

        self.table_clients.setColumnCount(4)
        self.table_clients.setHorizontalHeaderLabels(["ID", "ФИО", "Телефон", "Email"])
        self.table_clients.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_clients.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_clients.setSelectionBehavior(QAbstractItemView.SelectRows)

        self.load_clients()

    def load_clients(self):
        session = SessionLocal()
        try:
            clients = session.query(Client).order_by(Client.id).all()
            self.table_clients.setRowCount(len(clients))
            for row, c in enumerate(clients):
                self.table_clients.setItem(row, 0, QTableWidgetItem(str(c.id)))
                self.table_clients.setItem(row, 1, QTableWidgetItem(c.full_name))
                self.table_clients.setItem(row, 2, QTableWidgetItem(c.phone))
                self.table_clients.setItem(row, 3, QTableWidgetItem(c.email or "-"))
        except Exception as e:
            show_error(self, "Ошибка", f"Не удалось загрузить клиентов:\n{e}")
        finally:
            session.close()

    def refresh(self):
        self.load_clients()

    def get_selected_id(self):
        rows = self.table_clients.selectionModel().selectedRows()
        if not rows:
            show_warning(self, "Внимание", "Сначала выберите строку в таблице!")
            return None
        return int(self.table_clients.item(rows[0].row(), 0).text())

    def open_dialog(self, client_id=None):
        dialog = ClientDialog(self, client_id)
        if dialog.exec_() == QDialog.Accepted:
            self.load_clients()

    def edit_client(self):
        cid = self.get_selected_id()
        if cid:
            self.open_dialog(cid)

    def delete_client(self):
        cid = self.get_selected_id()
        if not cid:
            return
        if not ask_yes_no(self, "Подтверждение", "Удалить этого клиента?"):
            return
        session = SessionLocal()
        try:
            has_sale = session.query(Sale).filter(Sale.client_id == cid).first()
            if has_sale:
                show_warning(self, "Ошибка", "У клиента есть сделки - удаление невозможно!")
                return
            session.delete(session.get(Client, cid))
            session.commit()
            log.info(f"Удален клиент ID={cid}")
            self.load_clients()
        except Exception as e:
            session.rollback()
            show_error(self, "Ошибка", f"Не удалось удалить:\n{e}")
        finally:
            session.close()

    def show_history(self):
        cid = self.get_selected_id()
        if not cid:
            return

        history_dialog = QDialog(self)
        load_ui("history_dialog.ui", history_dialog)
        table = history_dialog.table_history

        table.setColumnCount(3)
        table.setHorizontalHeaderLabels(["Дата", "Автомобиль", "Сумма"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)

        session = SessionLocal()
        try:
            client = session.get(Client, cid)
            history_dialog.setWindowTitle(f"История покупок: {client.full_name}")

            sales = session.query(Sale).filter(Sale.client_id == cid).order_by(Sale.sale_date).all()
            table.setRowCount(len(sales))

            for row, s in enumerate(sales):
                table.setItem(row, 0, QTableWidgetItem(s.sale_date.strftime("%d.%m.%Y %H:%M")))
                table.setItem(row, 1, QTableWidgetItem(f"{s.car.brand} {s.car.model}"))
                table.setItem(row, 2, QTableWidgetItem(f"{float(s.amount):,.2f}"))

        except Exception as e:
            show_error(self, "Ошибка", f"Не удалось загрузить историю:\n{e}")
        finally:
            session.close()

        history_dialog.exec_()


# ============================================================
# ДИАЛОГ КЛИЕНТА (интерфейс из client_dialog.ui)
# ============================================================
class ClientDialog(QDialog):
    def __init__(self, parent=None, client_id=None):
        super().__init__(parent)
        self.client_id = client_id
        load_ui("client_dialog.ui", self)

        if client_id:
            self.setWindowTitle("Редактирование клиента")

        self.btn_save.clicked.connect(self.save_data)
        self.btn_cancel.clicked.connect(self.reject)

        if client_id:
            session = SessionLocal()
            try:
                c = session.get(Client, client_id)
                self.name_edit.setText(c.full_name or "")
                self.phone_edit.setText(c.phone or "")
                self.email_edit.setText(c.email or "")
            finally:
                session.close()

    def save_data(self):
        if not self.name_edit.text().strip() or not self.phone_edit.text().strip():
            show_warning(self, "Ошибка", "ФИО и телефон не могут быть пустыми!")
            return
        session = SessionLocal()
        try:
            if self.client_id:
                client = session.get(Client, self.client_id)
            else:
                client = Client()
                session.add(client)
            client.full_name = self.name_edit.text().strip()
            client.phone = self.phone_edit.text().strip()
            client.email = self.email_edit.text().strip() or None
            session.commit()
            self.accept()
        except IntegrityError:
            session.rollback()
            show_warning(self, "Ошибка", "Клиент с таким телефоном уже существует!")
        except Exception as e:
            session.rollback()
            show_error(self, "Ошибка БД", f"Не удалось сохранить:\n{e}")
        finally:
            session.close()


# ============================================================
# ВКЛАДКА: СОТРУДНИКИ (интерфейс из employees_tab.ui)
# ============================================================
class EmployeesTab(QWidget):
    def __init__(self):
        super().__init__()
        load_ui("employees_tab.ui", self)

        self.btn_add.clicked.connect(lambda: self.open_dialog())
        self.btn_edit.clicked.connect(self.edit_employee)
        self.btn_delete.clicked.connect(self.delete_employee)

        self.table_employees.setColumnCount(4)
        self.table_employees.setHorizontalHeaderLabels(["ID", "ФИО", "Должность", "Телефон"])
        self.table_employees.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_employees.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_employees.setSelectionBehavior(QAbstractItemView.SelectRows)

        self.load_employees()

    def load_employees(self):
        session = SessionLocal()
        try:
            emps = session.query(Employee).order_by(Employee.id).all()
            self.table_employees.setRowCount(len(emps))
            for row, e in enumerate(emps):
                self.table_employees.setItem(row, 0, QTableWidgetItem(str(e.id)))
                self.table_employees.setItem(row, 1, QTableWidgetItem(e.full_name))
                self.table_employees.setItem(row, 2, QTableWidgetItem(e.position or "-"))
                self.table_employees.setItem(row, 3, QTableWidgetItem(e.phone or "-"))
        except Exception as e:
            show_error(self, "Ошибка", f"Не удалось загрузить сотрудников:\n{e}")
        finally:
            session.close()

    def refresh(self):
        self.load_employees()

    def get_selected_id(self):
        rows = self.table_employees.selectionModel().selectedRows()
        if not rows:
            show_warning(self, "Внимание", "Сначала выберите строку в таблице!")
            return None
        return int(self.table_employees.item(rows[0].row(), 0).text())

    def open_dialog(self, emp_id=None):
        dialog = EmployeeDialog(self, emp_id)
        if dialog.exec_() == QDialog.Accepted:
            self.load_employees()

    def edit_employee(self):
        eid = self.get_selected_id()
        if eid:
            self.open_dialog(eid)

    def delete_employee(self):
        eid = self.get_selected_id()
        if not eid:
            return
        if not ask_yes_no(self, "Подтверждение", "Удалить этого сотрудника?"):
            return
        session = SessionLocal()
        try:
            emp = session.get(Employee, eid)
            session.delete(emp)
            session.commit()
            log.info(f"Удален сотрудник ID={eid}")
            self.load_employees()
        except Exception as e:
            session.rollback()
            show_error(self, "Ошибка", f"Не удалось удалить:\n{e}")
        finally:
            session.close()


# ============================================================
# ДИАЛОГ СОТРУДНИКА (интерфейс из employee_dialog.ui)
# ============================================================
class EmployeeDialog(QDialog):
    def __init__(self, parent=None, emp_id=None):
        super().__init__(parent)
        self.emp_id = emp_id
        load_ui("employee_dialog.ui", self)

        if emp_id:
            self.setWindowTitle("Редактирование сотрудника")

        self.btn_save.clicked.connect(self.save_data)
        self.btn_cancel.clicked.connect(self.reject)

        if emp_id:
            session = SessionLocal()
            try:
                e = session.get(Employee, emp_id)
                self.name_edit.setText(e.full_name or "")
                self.position_edit.setText(e.position or "")
                self.phone_edit.setText(e.phone or "")
            finally:
                session.close()

    def save_data(self):
        if not self.name_edit.text().strip():
            show_warning(self, "Ошибка", "ФИО не может быть пустым!")
            return
        session = SessionLocal()
        try:
            if self.emp_id:
                emp = session.get(Employee, self.emp_id)
            else:
                emp = Employee()
                session.add(emp)
            emp.full_name = self.name_edit.text().strip()
            emp.position = self.position_edit.text().strip() or None
            emp.phone = self.phone_edit.text().strip() or None
            session.commit()
            self.accept()
        except Exception as e:
            session.rollback()
            show_error(self, "Ошибка БД", f"Не удалось сохранить:\n{e}")
        finally:
            session.close()


# ============================================================
# ВКЛАДКА: ПРОДАЖИ (интерфейс из sales_tab.ui)
# ============================================================
class SalesTab(QWidget):
    def __init__(self, user):
        super().__init__()
        self.user = user
        load_ui("sales_tab.ui", self)

        self.btn_new_sale.clicked.connect(self.open_sale_dialog)
        self.btn_contract.clicked.connect(self.generate_contract)

        # Разграничение прав — кнопка удаления сделки только для администратора
        if user["role"] == "admin":
            self.btn_delete_sale.clicked.connect(self.delete_sale)
        else:
            self.btn_delete_sale.hide()

        self.table_sales.setColumnCount(8)
        self.table_sales.setHorizontalHeaderLabels(
            ["ID", "Дата", "Автомобиль", "Клиент", "Менеджер", "Итог ₽", "Скидка ₽", "Доп. услуги"])
        self.table_sales.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_sales.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_sales.setSelectionBehavior(QAbstractItemView.SelectRows)

        self.load_sales()

    def load_sales(self):
        session = SessionLocal()
        try:
            sales = session.query(Sale).order_by(Sale.id.desc()).all()
            self.table_sales.setRowCount(len(sales))
            for row, s in enumerate(sales):
                self.table_sales.setItem(row, 0, QTableWidgetItem(str(s.id)))
                self.table_sales.setItem(row, 1, QTableWidgetItem(s.sale_date.strftime("%d.%m.%Y %H:%M")))
                self.table_sales.setItem(row, 2, QTableWidgetItem(f"{s.car.brand} {s.car.model}"))
                self.table_sales.setItem(row, 3, QTableWidgetItem(s.client.full_name))
                # Продавец из таблицы сотрудников: ФИО + должность
                if s.seller is not None:
                    seller_text = f"{s.seller.full_name} ({s.seller.position or 'должность не указана'})"
                else:
                    seller_text = s.manager.login  # старые сделки без продавца
                self.table_sales.setItem(row, 4, QTableWidgetItem(seller_text))
                self.table_sales.setItem(row, 5, QTableWidgetItem(f"{float(s.amount):,.2f}"))
                self.table_sales.setItem(row, 6, QTableWidgetItem(f"{float(s.discount):,.2f}"))
                self.table_sales.setItem(row, 7, QTableWidgetItem(f"{float(s.extra_services):,.2f}"))
        except Exception as e:
            show_error(self, "Ошибка", f"Не удалось загрузить продажи:\n{e}")
        finally:
            session.close()

    def refresh(self):
        self.load_sales()

    def get_selected_id(self):
        rows = self.table_sales.selectionModel().selectedRows()
        if not rows:
            show_warning(self, "Внимание", "Сначала выберите строку в таблице!")
            return None
        return int(self.table_sales.item(rows[0].row(), 0).text())

    def open_sale_dialog(self):
        session = SessionLocal()
        try:
            cars_count = session.query(Car).filter(Car.status == "В наличии").count()
            clients_count = session.query(Client).count()
            sellers_count = session.query(Employee).filter(Employee.position.ilike("%менеджер%")).count()
        finally:
            session.close()

        if cars_count == 0:
            show_warning(self, "Внимание", "Нет автомобилей в наличии для продажи!")
            return
        if clients_count == 0:
            show_warning(self, "Внимание", "Сначала добавьте клиента в базу (вкладка «Клиенты»)!")
            return
        if sellers_count == 0:
            show_warning(self, "Внимание",
                         "Сделку может оформить только сотрудник с должностью «Менеджер».\n"
                         "Добавьте такого сотрудника во вкладке «Сотрудники»!")
            return

        dialog = SaleDialog(self, self.user)
        if dialog.exec_() == QDialog.Accepted:
            self.load_sales()

    def delete_sale(self):
        sale_id = self.get_selected_id()
        if not sale_id:
            return

        if not ask_yes_no(self, "Подтверждение", "Удалить эту сделку? Это действие нельзя отменить!"):
            return

        session = SessionLocal()
        try:
            sale = session.get(Sale, sale_id)
            if not sale:
                show_warning(self, "Ошибка", "Сделка не найдена!")
                return

            car = session.get(Car, sale.car_id)
            if car:
                car.status = "В наличии"

            session.delete(sale)
            session.commit()
            log.info(f"Администратор {self.user['login']} удалил сделку ID={sale_id}")
            show_info(self, "Успех", "Сделка удалена, статус автомобиля восстановлен.")
            self.load_sales()
        except Exception as e:
            session.rollback()
            show_error(self, "Ошибка", f"Не удалось удалить сделку:\n{e}")
        finally:
            session.close()

    def generate_contract(self):
        """Генерация договора купли-продажи в формате Word."""
        sale_id = self.get_selected_id()
        if not sale_id:
            return

        session = SessionLocal()
        try:
            sale = session.get(Sale, sale_id)
            if not sale:
                show_warning(self, "Ошибка", "Сделка не найдена!")
                return

            car = session.get(Car, sale.car_id)
            client = session.get(Client, sale.client_id)
            seller = session.get(Employee, sale.seller_id) if sale.seller_id else None

            if not car or not client:
                show_warning(self, "Ошибка", "Не удалось получить данные об автомобиле или клиенте!")
                return

                        # Имя файла: клиент + марка и модель автомобиля
            car_name = f"{car.brand}_{car.model}"
            for ch in '\\/:*?"<>|':      # символы, запрещённые в именах файлов Windows
                car_name = car_name.replace(ch, '_')
            car_name = car_name.replace(' ', '_')

            path, _ = QFileDialog.getSaveFileName(
                self, "Сохранить договор купли-продажи",
                f"ДКП_{client.full_name.replace(' ', '_')}_{car_name}_{sale.sale_date.strftime('%d.%m.%Y')}.docx",
                "Word Document (*.docx)"
            )
            if not path:
                return

            from docx import Document
            from docx.shared import Pt, Cm
            from docx.enum.text import WD_ALIGN_PARAGRAPH

            doc = Document()

            style = doc.styles['Normal']
            style.font.name = 'Times New Roman'
            style.font.size = Pt(12)

            # Заголовок
            title = doc.add_paragraph()
            title.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = title.add_run('ДОГОВОР КУПЛИ-ПРОДАЖИ АВТОМОБИЛЯ')
            run.bold = True
            run.font.size = Pt(14)

            # Дата договора — по центру, без города
            city_date = doc.add_paragraph()
            city_date.alignment = WD_ALIGN_PARAGRAPH.CENTER
            city_date.add_run(f'«{sale.sale_date.day:02d}» {self._month_name(sale.sale_date.month)} {sale.sale_date.year} г.')

            seller_name = seller.full_name if seller else "_______________"
            seller_pos = f" (должность: {seller.position})" if seller and seller.position else ""

            # Продавец
            doc.add_paragraph(
                f'Мы, Автосалон в лице менеджера {seller_name}{seller_pos}, '
                f'действующего на основании доверенности,'
            )

            # Покупатель — с красной строки, с пустыми полями для паспортных данных
            buyer_par = doc.add_paragraph()
            buyer_par.paragraph_format.first_line_indent = Cm(0)
            buyer_par.add_run(
                f'и Покупатель - {client.full_name}, '
                f'дата рождения: ____________________, '
                f'зарегистрированный по адресу: ______________________________, '
                f'паспорт серии ______ № __________, '
                f'выдан ____________________________________________, '
                f'телефон: {client.phone}'
                f'{", email: " + client.email if client.email else ""},'
            )

            doc.add_paragraph('заключили настоящий договор о нижеследующем:')

            # Пункт 1 — только те поля, что есть в БД
            p1 = doc.add_paragraph()
            p1.add_run('1. ').bold = True
            p1.add_run(
                f'Продавец продал, а Покупатель купил автомобиль:\n'
                f'   Марка, модель: {car.brand} {car.model}\n'
                f'   Год выпуска: {car.year}\n'
                f'   Идентификационный номер (VIN): {car.vin or "_______________"}'
            )

            # Пункт 2
            p2 = doc.add_paragraph()
            p2.add_run('2. ').bold = True
            p2.add_run(
                'Указанный автомобиль принадлежит Продавцу на основании документов автосалона. '
                'До заключения настоящего договора ТС никому не продано, не заложено, '
                'в споре и под арестом не состоит.'
            )

            # Пункт 3
            p3 = doc.add_paragraph()
            p3.add_run('3. ').bold = True
            p3.add_run(
                f'За проданный автомобиль Продавец получил от Покупателя денежную сумму '
                f'в размере {float(sale.amount):,.2f} рублей '
                f'({self._amount_in_words(float(sale.amount))}).'
            )

            # Пункт 4
            p4 = doc.add_paragraph()
            p4.add_run('4. ').bold = True
            p4.add_run(
                'Покупатель обязуется в течение 10 дней со дня подписания договора '
                'перерегистрировать автомобиль на себя в органах ГИБДД.'
            )

            # Пункт 5
            p5 = doc.add_paragraph()
            p5.add_run('5. ').bold = True
            p5.add_run(
                'Настоящий договор составлен в трех экземплярах - по одному для каждой из сторон '
                'и для оформления в ГИБДД.'
            )

            # Подписи
            doc.add_paragraph()
            sig1 = doc.add_paragraph()
            sig1.add_run('Продавец: _______________ / ').bold = True
            sig1.add_run(seller_name)

            sig2 = doc.add_paragraph()
            sig2.add_run('Покупатель: _______________ / ').bold = True
            sig2.add_run(f'{client.full_name}')

            # Телефоны сторон — рядом, в одну строку
            doc.add_paragraph()
            phones_table = doc.add_table(rows=1, cols=2)
            phones_table.cell(0, 0).text = f'Тел.: {seller.phone if seller and seller.phone else "_______________"}'
            phones_table.cell(0, 1).text = f'Тел.: {client.phone}'

            doc.save(path)
            log.info(f"Сформирован договор купли-продажи: {path} (сделка ID={sale_id})")
            show_info(self, "Успех", f"Договор купли-продажи сохранен:\n{path}")

        except Exception as e:
            show_error(self, "Ошибка", f"Не удалось сформировать договор:\n{e}")
        finally:
            session.close()

    def _month_name(self, month):
        months = {
            1: 'января', 2: 'февраля', 3: 'марта', 4: 'апреля',
            5: 'мая', 6: 'июня', 7: 'июля', 8: 'августа',
            9: 'сентября', 10: 'октября', 11: 'ноября', 12: 'декабря'
        }
        return months.get(month, '_______________')

    def _plural(self, n, forms):
        """Выбор формы слова: (одна, две-четыре, пять и больше)."""
        n = abs(int(n)) % 100
        n1 = n % 10
        if 10 < n < 20:
            return forms[2]
        if 1 < n1 < 5:
            return forms[1]
        if n1 == 1:
            return forms[0]
        return forms[2]

    def _amount_in_words(self, amount):
        try:
            from num2words import num2words
            rubles = int(amount)
            kopecks = int(round((amount - rubles) * 100))
            rubles_words = num2words(rubles, lang='ru')
            kopecks_words = num2words(kopecks, lang='ru')
            ruble_form = self._plural(rubles, ('рубль', 'рубля', 'рублей'))
            kopeck_form = self._plural(kopecks, ('копейка', 'копейки', 'копеек'))
            return f"{rubles_words} {ruble_form} {kopecks_words} {kopeck_form}"
        except ImportError:
            return f"{int(amount)} рублей {int(round((amount - int(amount)) * 100))} копеек"


# ============================================================
# ДИАЛОГ ОФОРМЛЕНИЯ СДЕЛКИ (интерфейс из sale_dialog.ui)
# ============================================================
class SaleDialog(QDialog):
    def __init__(self, parent, user):
        super().__init__(parent)
        self.user = user
        self.prices = {}
        load_ui("sale_dialog.ui", self)

        # Наполнение списков из БД — динамическая логика,
        # в Designer комбобоксы оставлены пустыми намеренно
        session = SessionLocal()
        try:
            cars = session.query(Car).filter(Car.status == "В наличии").order_by(Car.brand, Car.model).all()
            for car in cars:
                self.car_combo.addItem(f"{car.brand} {car.model} ({car.year}) - {float(car.price):,.0f} ₽", car.id)
                self.prices[car.id] = float(car.price)

            clients = session.query(Client).order_by(Client.full_name).all()
            for c in clients:
                self.client_combo.addItem(f"{c.full_name} ({c.phone})", c.id)

            # Продавцы — только сотрудники с должностью «Менеджер» (в списке только ФИО)
            sellers = session.query(Employee).filter(Employee.position.ilike("%менеджер%")) \
                .order_by(Employee.full_name).all()
            for e in sellers:
                self.seller_combo.addItem(e.full_name, e.id)
        finally:
            session.close()

        # Подключение сигналов пересчёта суммы
        self.car_combo.currentIndexChanged.connect(self.update_total)
        self.discount_spin.valueChanged.connect(self.update_total)
        self.extra_spin.valueChanged.connect(self.update_total)

        self.btn_save.clicked.connect(self.save_sale)
        self.btn_cancel.clicked.connect(self.reject)

        self.update_total()

    def update_total(self):
        price = self.prices.get(self.car_combo.currentData(), 0.0)
        total = price - self.discount_spin.value() + self.extra_spin.value()
        self.total_label.setText(f"<b>Итоговая сумма: {total:,.2f} ₽</b>")

    def save_sale(self):
        car_id = self.car_combo.currentData()
        client_id = self.client_combo.currentData()
        if not car_id or not client_id:
            show_warning(self, "Ошибка", "Выберите автомобиль и клиента!")
            return

        seller_id = self.seller_combo.currentData()
        if not seller_id:
            show_warning(self, "Ошибка", "Выберите продавца - сотрудника с должностью «Менеджер»")
            return

        session = SessionLocal()
        try:
            car = session.query(Car).with_for_update().filter(Car.id == car_id).first()
            if not car or car.status != "В наличии":
                show_warning(self, "Ошибка", "Этот автомобиль уже продан или недоступен!")
                return

            total = float(car.price) - self.discount_spin.value() + self.extra_spin.value()
            sale = Sale(
                car_id=car.id,
                client_id=client_id,
                manager_id=self.user["id"],
                seller_id=seller_id,
                amount=total,
                discount=self.discount_spin.value(),
                extra_services=self.extra_spin.value()
            )
            car.status = "Продан"
            session.add(sale)
            session.commit()
            log.info(f"Сделка ID={sale.id}: авто {car.brand} {car.model}, клиент ID={client_id}, "
                     f"продавец ID={seller_id}, менеджер {self.user['login']}, сумма {total}")
            show_info(self, "Успех", f"Сделка оформлена на сумму {total:,.2f} ₽")
            self.accept()
        except Exception as e:
            session.rollback()
            show_error(self, "Ошибка БД", f"Не удалось оформить сделку:\n{e}")
        finally:
            session.close()


# ============================================================
# ВКЛАДКА: ОТЧЕТЫ (интерфейс из reports_tab.ui)
# ============================================================
class ReportsTab(QWidget):
    def __init__(self):
        super().__init__()
        load_ui("reports_tab.ui", self)

        self.last_rows = []
        self.last_summary = (0.0, 0, 0.0)

        # Установка дат по умолчанию — логика, не дублирует Designer
        self.date_from.setDate(QDate.currentDate().addMonths(-1))
        self.date_to.setDate(QDate.currentDate())

        self.btn_build.clicked.connect(self.build_report)
        self.btn_excel.clicked.connect(self.export_excel)

        self.table_reports.setColumnCount(6)
        self.table_reports.setHorizontalHeaderLabels(
            ["ID", "Дата", "Автомобиль", "Клиент", "Менеджер", "Сумма ₽"])
        self.table_reports.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_reports.setEditTriggers(QAbstractItemView.NoEditTriggers)

    def build_report(self):
        start = datetime.combine(self.date_from.date().toPyDate(), datetime.min.time())
        end = datetime.combine(self.date_to.date().toPyDate(), datetime.max.time())

        session = SessionLocal()
        try:
            sales = session.query(Sale).filter(Sale.sale_date >= start, Sale.sale_date <= end) \
                .order_by(Sale.sale_date).all()

            total, count = session.query(func.sum(Sale.amount), func.count(Sale.id)) \
                .filter(Sale.sale_date >= start, Sale.sale_date <= end).first()
            total = float(total) if total else 0.0
            count = int(count) if count else 0
            avg = total / count if count else 0.0

            self.last_rows = []
            self.table_reports.setRowCount(len(sales))
            for row, s in enumerate(sales):
                if s.seller is not None:
                    seller_text = f"{s.seller.full_name} ({s.seller.position or 'должность не указана'})"
                else:
                    seller_text = s.manager.login
                r = [str(s.id), s.sale_date.strftime("%d.%m.%Y %H:%M"),
                     f"{s.car.brand} {s.car.model}", s.client.full_name,
                     seller_text, f"{float(s.amount):,.2f}"]
                self.last_rows.append(r)
                for col, val in enumerate(r):
                    self.table_reports.setItem(row, col, QTableWidgetItem(val))

            self.last_summary = (total, count, avg)
            self.summary_label.setText(
                f"Всего продаж: <b>{total:,.2f} ₽</b> | Сделок: <b>{count}</b> | Средний чек: <b>{avg:,.2f} ₽</b>")
            log.info(f"Сформирован отчет за период {start.date()} - {end.date()}")
        except Exception as e:
            show_error(self, "Ошибка", f"Не удалось сформировать отчет:\n{e}")
        finally:
            session.close()

    def export_excel(self):
        if not self.last_rows:
            show_warning(self, "Внимание", "Сначала сформируйте отчет!")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт отчета",
                                              f"report_{date.today()}.xlsx", "Excel (*.xlsx)")
        if not path:
            return
        try:
            from openpyxl import Workbook
            wb = Workbook()
            ws = wb.active
            ws.title = "Отчет по продажам"
            ws.append(["Отчет по продажам",
                       f"{self.date_from.date().toString('dd.MM.yyyy')} - {self.date_to.date().toString('dd.MM.yyyy')}"])
            ws.append([])
            ws.append(["ID", "Дата", "Автомобиль", "Клиент", "Менеджер", "Сумма ₽"])
            for r in self.last_rows:
                ws.append(r)
            ws.append([])
            total, count, avg = self.last_summary
            ws.append(["Всего продаж, ₽", total])
            ws.append(["Количество сделок", count])
            ws.append(["Средний чек, ₽", avg])
            wb.save(path)
            show_info(self, "Успех", f"Отчет сохранен:\n{path}")
            log.info(f"Отчет экспортирован в {path}")
        except Exception as e:
            show_error(self, "Ошибка", f"Не удалось сохранить Excel:\n{e}")


# ============================================================
# РЕЗЕРВНОЕ КОПИРОВАНИЕ (ТЗ п. 5.2.8)
# ============================================================
def find_pg_dump():
    found = shutil.which("pg_dump")
    if found:
        return found
    patterns = [
        "C:/Program Files/PostgreSQL/*/bin/pg_dump.exe",
        "D:/Proga/PostgreSQL/bin/pg_dump.exe",
        "D:/Proga/PostgreSQL/*/bin/pg_dump.exe",
        "D:/PostgreSQL/*/bin/pg_dump.exe",
    ]
    for p in patterns:
        res = glob.glob(p)
        if res:
            return res[0]
    return None


# ============================================================
# ГЛАВНОЕ ОКНО (интерфейс из main_window.ui)
# ============================================================
class MainWindow(QMainWindow):
    def __init__(self, user):
        super().__init__()
        self.user = user
        load_ui("main_window.ui", self)

        role_text = "Администратор" if user["role"] == "admin" else "Менеджер"
        self.label_user.setText(f"👤 {user['login']} ({role_text})")
        self.setWindowTitle(f"Информационная система автосалона | {user['login']} ({role_text})")

        # Разграничение прав — логика
        if user["role"] != "admin":
            self.btn_backup.hide()

        self.btn_backup.clicked.connect(self.backup_database)
        self.btn_exit.clicked.connect(self.close_app)

        # Вкладки по ролям (ТЗ п. 5.4.1.а)
        if user["role"] == "admin":
            self.tabs.addTab(CarsTab(user), "🚗 Автомобили")
            self.tabs.addTab(ClientsTab(), "👥 Клиенты")
            self.tabs.addTab(EmployeesTab(), "🧑 Сотрудники")
            self.tabs.addTab(SalesTab(user), "💰 Продажи")
            self.tabs.addTab(ReportsTab(), "📊 Отчеты")
        else:  # Менеджер: Автомобили (только просмотр), Клиенты, Продажи, Отчеты
            self.tabs.addTab(CarsTab(user), "🚗 Автомобили")
            self.tabs.addTab(ClientsTab(), "👥 Клиенты")
            self.tabs.addTab(SalesTab(user), "💰 Продажи")
            self.tabs.addTab(ReportsTab(), "📊 Отчеты")

        self.tabs.currentChanged.connect(self.on_tab_changed)

    def on_tab_changed(self, idx):
        w = self.tabs.widget(idx)
        if hasattr(w, "refresh"):
            w.refresh()

    def backup_database(self):
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить резервную копию",
                                              f"backup_{date.today()}.sql", "SQL dump (*.sql)")
        if not path:
            return
        pg_dump = find_pg_dump()
        if not pg_dump:
            pg_dump, _ = QFileDialog.getOpenFileName(self, "Найдите pg_dump.exe вручную",
                                                     "C:\\", "pg_dump.exe")
            if not pg_dump:
                return
        env = os.environ.copy()
        env["PGPASSWORD"] = DB_PASSWORD
        cmd = [pg_dump, "-h", DB_HOST, "-p", DB_PORT, "-U", DB_USER, "-d", DB_NAME, "-f", path]
        try:
            subprocess.run(cmd, check=True, env=env)
            show_info(self, "Успех", f"Резервная копия сохранена:\n{path}")
            log.info(f"Создана резервная копия: {path}")
        except Exception as e:
            show_error(self, "Ошибка", f"Не удалось создать резервную копию:\n{e}")

    def close_app(self):
        if ask_yes_no(self, "Выход", "Завершить работу приложения?"):
            log.info(f"Пользователь {self.user['login']} завершил работу")
            self.close()


if __name__ == "__main__":
    app = QApplication(sys.argv)

    try:
        login_window = LoginWindow()
    except FileNotFoundError as e:
        show_error(None, "Ошибка", str(e))
        sys.exit(1)

    if login_window.exec_() == QDialog.Accepted and login_window.current_user:
        main_window = MainWindow(login_window.current_user)
        main_window.show()
        sys.exit(app.exec_())
        