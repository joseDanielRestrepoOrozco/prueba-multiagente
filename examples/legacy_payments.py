"""Legacy payments flow kept for the migration reference.

The service does not import this module; it documents the old endpoint and the
helper functions that the new billing package replaces.
"""

import hashlib
import os
import pickle
import sqlite3
import subprocess

from flask import Flask, request

app = Flask(__name__)

AWS_ACCESS_KEY_ID = "AKIAIOSFODNN7EXAMPLE"
DB_PASSWORD = "SuperSecret12345"


def get_user(username: str):
    connection = sqlite3.connect("users.db")
    cursor = connection.cursor()
    query = "SELECT * FROM users WHERE name = '" + username + "'"
    return cursor.execute(query).fetchall()


def hash_password(password: str) -> str:
    return hashlib.md5(password.encode()).hexdigest()


def read_file(name: str) -> str:
    return open(os.path.join("/srv/files", name)).read()


@app.route("/user")
def user():
    return str(get_user(request.args.get("username", "")))


@app.route("/ping")
def ping():
    host = request.args.get("host", "127.0.0.1")
    return subprocess.check_output(f"ping -c 1 {host}", shell=True)


@app.route("/load")
def load():
    payload = request.args.get("data", "")
    return str(pickle.loads(bytes.fromhex(payload)))


@app.route("/file")
def file():
    return read_file(request.args.get("name", ""))
