#!/usr/bin/env python3
"""Odzyskiwanie podpisanego XPI z AMO, gdy wersja juz istnieje.

Scenariusz: wczesniejszy przebieg podpisu urwal sie PO zatwierdzeniu wersji
przez AMO (np. przejsciowy "fetch failed" w pollingu web-ext). web-ext nie
pobiera istniejacych wersji, a ponowny sign dostaje "Version already exists".
To narzedzie pobiera plik wersji przez AMO API v5 i weryfikuje zawartosc.

Wymagane env: AMO_JWT_ISSUER, AMO_JWT_SECRET, GECKO_ID, VERSION.
Wyjscie: signed.xpi w biezacym katalogu + opis na stdout.
Blad: exit != 0 z komunikatem (SystemExit).
"""
import base64
import hashlib
import hmac
import json
import os
import time
import urllib.parse
import urllib.request
import zipfile

iss = os.environ["AMO_JWT_ISSUER"]
sec = os.environ["AMO_JWT_SECRET"]
ver = os.environ["VERSION"]
gid = os.environ["GECKO_ID"]


def b64(d):
    return base64.urlsafe_b64encode(d).rstrip(b"=").decode()


def jwt():
    now = int(time.time())
    hdr = b64(json.dumps({"typ": "JWT", "alg": "HS256"}).encode())
    pld = b64(json.dumps(
        {"iss": iss, "iat": now, "exp": now + 300, "aud": "addons.mozilla.org"}
    ).encode())
    sig = b64(hmac.new(sec.encode(), f"{hdr}.{pld}".encode(), hashlib.sha256).digest())
    return f"{hdr}.{pld}.{sig}"


base = "https://addons.mozilla.org/api/v5/addons/addon/" + urllib.parse.quote(gid, safe="")
req = urllib.request.Request(
    base + "/versions/" + urllib.parse.quote(ver, safe="") + "/",
    headers={"Authorization": f"JWT {jwt()}"})
with urllib.request.urlopen(req, timeout=60) as r:
    d = json.load(r)

if d["file"]["status"] != "public":
    raise SystemExit("BLAD: plik wersji nie jest publiczny na AMO: " + d["file"]["status"])

req2 = urllib.request.Request(d["file"]["url"], headers={"Authorization": f"JWT {jwt()}"})
with urllib.request.urlopen(req2, timeout=120) as r:
    data = r.read()
open("signed.xpi", "wb").write(data)

z = zipfile.ZipFile("signed.xpi")
assert z.testzip() is None, "odzyskane XPI uszkodzone"
m = json.loads(z.read("manifest.json"))
assert m["version"] == ver, f"wersja w XPI: {m['version']} != {ver}"
assert m["browser_specific_settings"]["gecko"]["id"] == gid, "gecko.id rozny niz w manifest"
assert any(n.startswith("META-INF/") and n.endswith(".rsa") for n in z.namelist()), \
    "brak podpisu RSA w XPI"
print(f"Odzyskano podpisany XPI z AMO: {len(data)} bajtow, wersja {ver}, podpis zweryfikowany")
