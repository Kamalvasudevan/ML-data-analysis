"""Set up the Flipkart dashboard on a Windows computer after cloning the repo."""

import csv
import getpass
import hashlib
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
VENV_PYTHON = VENV / "Scripts" / "python.exe"
CONFIG = ROOT / ".mysql-project.cnf"
DATABASE = "flipkart_analytics"
PROJECT_USER = "flipkart_project"
REQUIRED_TABLES = {"flipkart_other_products", "category_catalog", "seller_performance"}
RAW_FILES = [
    ROOT / "drive-download-20261124T131811Z-1-001" / name
    for name in (
        "flipkart_other_products.csv",
        "flipkart_category_catalog.json",
        "flipkart_seller_performance.json",
    )
]


def run(command):
    subprocess.run([str(part) for part in command], cwd=ROOT, check=True)


def check_prerequisites():
    if sys.platform != "win32":
        raise RuntimeError("Run this script on Windows, not on the Mac.")
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("Python 3.12 is required. Run: py -3.12 setup_windows.py")
    missing = [str(path.relative_to(ROOT)) for path in RAW_FILES if not path.is_file()]
    if missing:
        raise RuntimeError("Missing source files:\n  " + "\n  ".join(missing))


def prepare_python():
    if not VENV_PYTHON.exists():
        if VENV.exists():
            raise RuntimeError(".venv exists but is not a Windows virtual environment. Do not overwrite it.")
        print("Creating the project virtual environment...")
        run([sys.executable, "-m", "venv", VENV])
    else:
        print("Using the existing project virtual environment.")
    run([
        VENV_PYTHON, "-c",
        "import sys; assert sys.version_info[:2] == (3, 12), "
        "'The project virtual environment must use Python 3.12'",
    ])
    print("Installing/checking project packages...")
    run([VENV_PYTHON, "-m", "pip", "install", "-r", ROOT / "requirements.txt"])
    run([VENV_PYTHON, "-m", "pip", "check"])


def current_windows_sid():
    result = subprocess.run(
        ["whoami", "/user", "/fo", "csv", "/nh"],
        text=True, capture_output=True, check=True,
    )
    for row in csv.reader(result.stdout.splitlines()):
        if len(row) >= 2 and re.fullmatch(r"S-\d+(?:-\d+)+", row[-1].strip(), re.I):
            return row[-1].strip()
    raise RuntimeError("Could not determine the current Windows user's SID.")


def write_private_config(host, port, password):
    """Create, restrict, then populate a new credential file; never overwrite one."""
    sid = current_windows_sid()
    fd = os.open(CONFIG, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        subprocess.run(
            ["icacls", str(CONFIG), "/inheritance:r", "/grant:r",
             f"*{sid}:(F)", "*S-1-5-18:(F)"],
            check=True, stdout=subprocess.DEVNULL,
        )
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as file:
            fd = None
            file.write(
                f"[client]\nuser={PROJECT_USER}\npassword={password}\n"
                f"host={host}\nport={port}\n"
            )
    except Exception:
        if fd is not None:
            os.close(fd)
        CONFIG.unlink(missing_ok=True)
        raise


def create_database(mysql):
    print("\nMySQL project configuration is not present.")
    print("A new project database/user will be created only if neither already exists.")
    print("MySQL must already be installed and running on this Windows machine.")
    host = "127.0.0.1"
    port_text = input("MySQL port [3306]: ").strip() or "3306"
    if not port_text.isdigit() or not 1 <= int(port_text) <= 65535:
        raise ValueError("Invalid MySQL port.")
    port = int(port_text)
    admin_user = input("MySQL administrator username [root]: ").strip() or "root"
    admin_password = getpass.getpass("MySQL administrator password: ")

    try:
        connection = mysql.connect(
            host=host, port=port, user=admin_user, password=admin_password,
            connection_timeout=10, use_pure=True,
        )
    finally:
        admin_password = None
    with connection:
        cursor = connection.cursor()
        cursor.execute(
            "SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME = %s",
            (DATABASE,),
        )
        if cursor.fetchone():
            raise RuntimeError(
                "The flipkart_analytics database already exists. It was not changed. "
                "To reuse it, configure .mysql-project.cnf for an authorized account; "
                "see README.md."
            )
        cursor.execute(
            "SELECT User FROM mysql.user WHERE User = %s AND Host = 'localhost'",
            (PROJECT_USER,),
        )
        if cursor.fetchone():
            raise RuntimeError(
                "The flipkart_project@localhost account already exists. It was not changed. "
                "Review it before creating the project database."
            )
        password = secrets.token_urlsafe(32) + "Aa1!"
        write_private_config(host, port, password)
        try:
            cursor.execute(
                "CREATE DATABASE flipkart_analytics CHARACTER SET utf8mb4 "
                "COLLATE utf8mb4_unicode_ci"
            )
            cursor.execute(
                "CREATE USER 'flipkart_project'@'localhost' IDENTIFIED BY %s", (password,)
            )
            cursor.execute(
                "GRANT ALL PRIVILEGES ON flipkart_analytics.* "
                "TO 'flipkart_project'@'localhost'"
            )
        except Exception:
            print(
                "Database setup did not finish. MySQL DDL may have partially completed; "
                "the private config has been retained. Review the database and user "
                "before retrying."
            )
            raise
        finally:
            password = None
            cursor.close()
    print("Created the project database and a private Windows credential file.")


def configure_database():
    import mysql.connector as mysql

    if not CONFIG.exists():
        create_database(mysql)
    connection = mysql.connect(
        option_files=str(CONFIG), database=DATABASE, connection_timeout=10, use_pure=True
    )
    try:
        cursor = connection.cursor()
        cursor.execute("SHOW FULL TABLES")
        objects = {name: kind for name, kind in cursor.fetchall()}
        cursor.close()
    finally:
        connection.close()

    if not objects:
        print("\nThe project database is empty.")
        print("The initial load uses the raw files in this repository; it does not copy")
        print("any product edits made in the Mac database.")
        answer = input("Load the raw data into this empty database? [y/N]: ").strip().lower()
        if answer not in {"y", "yes"}:
            raise RuntimeError(
                "Initial loading was cancelled. Restore your Mac backup into the empty "
                "database if you need its edits, then run this script again."
            )
        from flipkart_pipeline import run_pipeline

        _, counts = run_pipeline()
        print("Loaded MySQL rows:", counts)
    else:
        if not (
            all(objects.get(name) == "BASE TABLE" for name in REQUIRED_TABLES)
            and objects.get("all_products") == "VIEW"
        ):
            raise RuntimeError(
                "Existing project database is incomplete or contains unrelated objects. "
                "No tables were changed; review it before continuing."
            )
        print("Existing project database detected; no data was overwritten.")

    connection = mysql.connect(
        option_files=str(CONFIG), database=DATABASE, connection_timeout=10, use_pure=True
    )
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT COUNT(*) FROM all_products")
        print(f"Combined MySQL view contains {cursor.fetchone()[0]:,} listings.")
        cursor.close()
    finally:
        connection.close()


def register_kernel():
    from jupyter_client.kernelspec import KernelSpecManager

    # A path-specific name avoids overwriting a kernel registered by another project.
    digest = hashlib.sha256(str(ROOT).encode("utf-8")).hexdigest()[:12]
    name = f"flipkart-windows-{digest}"
    manager = KernelSpecManager()
    existing = manager.find_kernel_specs()
    if name in existing:
        argv = manager.get_kernel_spec(name).argv
        if not argv or Path(argv[0]).resolve() != VENV_PYTHON.resolve():
            raise RuntimeError(f"Kernel {name} already exists with a different interpreter.")
        print(f"Existing Jupyter kernel is ready: {name}")
    else:
        run([
            VENV_PYTHON, "-m", "ipykernel", "install", "--user", "--name", name,
            "--display-name", "Python (Flipkart Windows)",
        ])


def launch():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if sock.connect_ex(("127.0.0.1", 8501)) == 0:
            raise RuntimeError(
                "Port 8501 is already in use. Close the other app or start Streamlit "
                "manually on a different port."
            )
    print("\nLaunching the app at http://localhost:8501. Press Ctrl+C to stop.")
    run([
        VENV_PYTHON, "-m", "streamlit", "run", ROOT / "app.py",
        "--server.address", "127.0.0.1", "--server.port", "8501",
    ])


def main():
    check_prerequisites()
    if sys.argv[1:] == ["--provision"]:
        configure_database()
        register_kernel()
        launch()
    elif not sys.argv[1:]:
        prepare_python()
        run([VENV_PYTHON, ROOT / "setup_windows.py", "--provision"])
    else:
        raise ValueError("Run without arguments: py -3.12 setup_windows.py")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
    except Exception as exc:
        print(f"\nSetup stopped: {exc}", file=sys.stderr)
        sys.exit(1)
