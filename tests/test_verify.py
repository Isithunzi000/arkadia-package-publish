"""Testy audytu katalogu (scripts/verify.py + scripts/import_probe.mjs).

Zasada red->green: padaja na braku implementacji, po dodaniu verify.py
i import_probe.mjs caly zestaw musi przechodzic lokalnie.
"""

import hashlib
import io
import json
import shutil
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import verify as V  # noqa: E402

NODE = shutil.which("node")
need_node = unittest.skipUnless(NODE, "node niedostepny w PATH")


# ---------------------------------------------------------------------------
# Fixtury
# ---------------------------------------------------------------------------

def make_zip(entries, compression=zipfile.ZIP_STORED):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression) as z:
        for rel, content in entries.items():
            z.writestr(rel, content)
    return buf.getvalue()


GOOD_TS = 'const PLUGIN_VERSION = "1.0.6";\nexport async function init() {}\n'
GOOD_PJ = json.dumps({"name": "truwer", "metadata": {"version": "1.0.6",
                      "author": "Isithunzi000", "description": "d"}})
OUR_ZIP = make_zip({"truwer/index.ts": GOOD_TS, "truwer/plugin.json": GOOD_PJ})
REPACKED_ZIP = make_zip({"truwer/index.ts": GOOD_TS, "truwer/plugin.json": GOOD_PJ},
                        compression=zipfile.ZIP_DEFLATED)


def make_bundle(alias=r"^\/truwer$", trigger=None, popup="truwer|Truwer",
                menu="Truwer", name="truwer", version="1.0.6",
                author="Isithunzi000", description="d"):
    lines = ["export async function init(api) {"]
    if alias is not None:
        lines.append(f"  api.aliases.register(/{alias}/i, () => true);")
    if trigger is not None:
        lines.append(f"  api.triggers.register(/{trigger}/i, () => null);")
    if popup is not None:
        pid, ptitle = popup.split("|", 1)
        lines.append(f'  await api.ui.registerPersistentPopup({{id: "{pid}", title: "{ptitle}"}});')
    if menu is not None:
        lines.append(f'  api.ui.addPopupMenuEntry("{menu}", () => {{}});')
    lines.append(f'  return {{name: "{name}", version: "{version}", author: "{author}", description: "{description}"}};')
    lines.append("}")
    lines.append("export async function destroy() {}")
    return "\n".join(lines) + "\n"


BASE_BUNDLE = make_bundle()


class Resp:
    def __init__(self, body=b"", headers=None, status=200):
        self.status = status
        self.body = body if isinstance(body, bytes) else body.encode("utf-8")
        self.headers = headers or {}


class FakeFetcher:
    """Atrapa HTTP z naglowkami odpowiedzi i rejestron zadan."""

    def __init__(self):
        self.gets = []   # (url, request_headers)
        self.posts = []
        self.routes = {}

    def add(self, url, body=b"", headers=None, status=200):
        self.routes[url] = Resp(body, headers, status)

    def get(self, url, headers=None):
        self.gets.append((url, headers or {}))
        if url not in self.routes:
            raise V.VerifyError(f"GET {url}: brak trasy")
        return self.routes[url]

    def post(self, url, body, headers):
        self.posts.append((url, body, headers))
        return Resp(b"{}")


TRUWER_DETAIL = {
    "plugin": {"slug": "truwer", "latestVersion": "1.0.6", "trustedPublisher": True},
    "versions": [{"version": "1.0.6",
                  "sha256": hashlib.sha256(BASE_BUNDLE.encode("utf-8")).hexdigest(),
                  "yanked": False,
                  "hasSources": True, "provenance": {"repositoryId": V.EXPECTED_REPO_ID}}],
    "install": {"packageUrl": V.REGISTRY + "/r/truwer/1.0.6/package.zip"},
}
JS_HEADERS = {"Content-Type": "text/javascript; charset=utf-8",
              "Access-Control-Allow-Origin": "*"}
ZIP_HEADERS = {"Content-Type": "application/zip"}


def make_flow_fetcher(detail=None, pkg=None, registry_bundle=None, pages_bundle=None,
                      latest_bundle=None, js_headers=None):
    f = FakeFetcher()
    detail = detail if detail is not None else TRUWER_DETAIL
    f.add(V.PAGES_INDEX, json.dumps({"plugins": [
        {"name": "truwer", "zip": "truwer_1_0_6.zip", "file": "truwer.js"}]}))
    f.add(V.REGISTRY + "/api/v1/plugins/truwer", json.dumps(detail))
    f.add(V.RAW_ZIP_TEMPLATE.format(zip="truwer_1_0_6.zip"), OUR_ZIP)
    pkg = pkg if pkg is not None else REPACKED_ZIP
    f.add(detail["install"]["packageUrl"], pkg, ZIP_HEADERS)
    registry_bundle = registry_bundle if registry_bundle is not None else BASE_BUNDLE
    pages_bundle = pages_bundle if pages_bundle is not None else BASE_BUNDLE
    f.add(V.REGISTRY + "/r/truwer/1.0.6/plugin.js", registry_bundle,
          js_headers if js_headers is not None else JS_HEADERS)
    f.add(V.PAGES_BUNDLE.format(name="truwer"), pages_bundle, JS_HEADERS)
    f.add(V.REGISTRY + "/r/truwer/latest/plugin.js",
          latest_bundle if latest_bundle is not None else registry_bundle, JS_HEADERS)
    return f


def run_verify(argv, fetcher):
    out, err = io.StringIO(), io.StringIO()
    rc = V.run(argv, {}, fetcher, out, err)
    return rc, out.getvalue(), err.getvalue()


# ---------------------------------------------------------------------------
# Nazwy i pakiety
# ---------------------------------------------------------------------------

class TestPackages(unittest.TestCase):
    def test_parse_zip_name(self):
        self.assertEqual(V.parse_zip_name("truwer_1_0_6.zip"), ("truwer", "1.0.6"))
        with self.assertRaises(V.VerifyError):
            V.parse_zip_name("truwer.zip")

    def test_compare_identical_content_repacked_container(self):
        self.assertNotEqual(OUR_ZIP, REPACKED_ZIP, "kontenery musza sie roznic bajtowo")
        self.assertEqual(V.compare_packages(OUR_ZIP, REPACKED_ZIP), [])

    def test_compare_tampered_content(self):
        bad = make_zip({"truwer/index.ts": GOOD_TS + "// zlosliwosc\n",
                        "truwer/plugin.json": GOOD_PJ})
        problems = V.compare_packages(OUR_ZIP, bad)
        self.assertTrue(any("index.ts" in p for p in problems))

    def test_compare_missing_entry(self):
        bad = make_zip({"truwer/index.ts": GOOD_TS})
        problems = V.compare_packages(OUR_ZIP, bad)
        self.assertTrue(any("plugin.json" in p for p in problems))

    def test_compare_extra_entry(self):
        bad = make_zip({"truwer/index.ts": GOOD_TS, "truwer/plugin.json": GOOD_PJ,
                        "truwer/extra.js": "x"})
        problems = V.compare_packages(OUR_ZIP, bad)
        self.assertTrue(any("extra" in p for p in problems))


# ---------------------------------------------------------------------------
# Sonda importowa i slad rejestracji
# ---------------------------------------------------------------------------

@need_node
class TestProbe(unittest.TestCase):
    def write_bundle(self, tmp, text):
        p = Path(tmp) / "bundle.js"
        p.write_text(text)
        return str(p)

    def test_probe_extracts_footprint(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            fp = V.run_probe(self.write_bundle(tmp, BASE_BUNDLE))
        self.assertEqual(fp["pluginInfo"], {"name": "truwer", "version": "1.0.6",
                                            "author": "Isithunzi000", "description": "d"})
        self.assertEqual(fp["aliases"], [r"^\/truwer$|i"])
        self.assertEqual(fp["popups"], ["truwer|Truwer"])
        self.assertEqual(fp["menus"], ["Truwer"])
        self.assertEqual(fp["triggers"], [])

    def test_probe_popup_handle_chainable(self):
        # Plugin realnie uzywa uchwytu z registerPersistentPopup (popup.onClose)
        # - atrapia musi znosic laricuchowanie, inaczej init() rzuca TypeError.
        bundle = "\n".join([
            "export async function init(api) {",
            '  const popup = await api.ui.registerPersistentPopup({id: "m", title: "M"});',
            "  popup.onClose(() => {});",
            '  return {name: "m", version: "1.0.0"};',
            "}",
        ]) + "\n"
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            fp = V.run_probe(self.write_bundle(tmp, bundle))
        self.assertEqual(fp["popups"], ["m|M"])

    def test_probe_broken_bundle_raises(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(V.VerifyError):
                V.run_probe(self.write_bundle(tmp, "export async function init( {\n"))

    def test_compare_footprints_same(self):
        fp = {"pluginInfo": {"a": 1}, "aliases": ["x"], "triggers": [], "popups": [], "menus": []}
        self.assertEqual(V.compare_footprints(fp, fp), [])

    def test_compare_footprints_diff_plugininfo(self):
        a = {"pluginInfo": {"name": "truwer", "description": "d"}, "aliases": [], "triggers": [], "popups": [], "menus": []}
        b = {"pluginInfo": {"name": "truwer", "description": "INNE"}, "aliases": [], "triggers": [], "popups": [], "menus": []}
        problems = V.compare_footprints(a, b)
        self.assertTrue(any("PluginInfo" in p for p in problems))

    def test_compare_footprints_missing_alias(self):
        a = {"pluginInfo": {}, "aliases": [r"^\/truwer$|i"], "triggers": [], "popups": [], "menus": []}
        b = {"pluginInfo": {}, "aliases": [], "triggers": [], "popups": [], "menus": []}
        problems = V.compare_footprints(a, b)
        self.assertTrue(any("aliases" in p for p in problems))


# ---------------------------------------------------------------------------
# Stan API
# ---------------------------------------------------------------------------

class TestApiState(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(V.check_api_state(TRUWER_DETAIL, "1.0.6"), [])

    def test_version_mismatch(self):
        problems = V.check_api_state(TRUWER_DETAIL, "9.9.9")
        self.assertTrue(any("latestVersion" in p for p in problems))

    def test_yanked(self):
        detail = json.loads(json.dumps(TRUWER_DETAIL))
        detail["versions"][0]["yanked"] = True
        self.assertTrue(any("yanked" in p for p in V.check_api_state(detail, "1.0.6")))

    def test_wrong_repo_id(self):
        detail = json.loads(json.dumps(TRUWER_DETAIL))
        detail["versions"][0]["provenance"]["repositoryId"] = "999999"
        self.assertTrue(any("repositoryId" in p for p in V.check_api_state(detail, "1.0.6")))

    def test_not_trusted_publisher(self):
        detail = json.loads(json.dumps(TRUWER_DETAIL))
        detail["plugin"]["trustedPublisher"] = False
        self.assertTrue(any("trustedPublisher" in p for p in V.check_api_state(detail, "1.0.6")))


# ---------------------------------------------------------------------------
# Deklarowany sha256 katalogu
# ---------------------------------------------------------------------------

class TestDeclaredSha(unittest.TestCase):
    def test_ok(self):
        blob = b"export async function init() {}\n"
        detail = json.loads(json.dumps(TRUWER_DETAIL))
        detail["versions"][0]["sha256"] = hashlib.sha256(blob).hexdigest()
        self.assertEqual(V.check_declared_sha(detail, "1.0.6", blob), [])

    def test_mismatch(self):
        problems = V.check_declared_sha(TRUWER_DETAIL, "1.0.6", b"inne bajty")
        self.assertTrue(any("sha256" in p for p in problems))

    def test_missing_declared(self):
        detail = json.loads(json.dumps(TRUWER_DETAIL))
        del detail["versions"][0]["sha256"]
        problems = V.check_declared_sha(detail, "1.0.6", b"x")
        self.assertTrue(any("sha256" in p for p in problems))


# ---------------------------------------------------------------------------
# Naglowki
# ---------------------------------------------------------------------------

class TestHeaders(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(V.check_js_headers(JS_HEADERS), [])

    def test_missing_cors(self):
        problems = V.check_js_headers({"Content-Type": "text/javascript"})
        self.assertTrue(any("Access-Control-Allow-Origin" in p for p in problems))

    def test_wrong_mime(self):
        problems = V.check_js_headers({"Content-Type": "text/html",
                                       "Access-Control-Allow-Origin": "*"})
        self.assertTrue(any("Content-Type" in p for p in problems))


# ---------------------------------------------------------------------------
# Normalizacja diffa
# ---------------------------------------------------------------------------

class TestNormalize(unittest.TestCase):
    def test_whitespace_variance_disappears(self):
        a = "var x = 1;\n\nvar y = 2;\n"
        b = "var x = 1;\nvar y = 2;   \n"
        self.assertEqual(V.normalize_js(a), V.normalize_js(b))

    def test_real_difference_survives(self):
        self.assertNotEqual(V.normalize_js("var x = 1;"), V.normalize_js("var x = 2;"))


# ---------------------------------------------------------------------------
# Przeplyw end-to-end na atraph
# ---------------------------------------------------------------------------

@need_node
class TestFlow(unittest.TestCase):
    def test_all_pass_readonly(self):
        f = make_flow_fetcher()
        rc, out, _ = run_verify(["--plugin", "truwer"], f)
        self.assertEqual(rc, 0)
        self.assertIn("[OK] api", out)
        self.assertIn("[OK] package", out)
        self.assertIn("[OK] bundle", out)
        self.assertIn("[OK] latest", out)
        self.assertIn("[OK] naglowki", out)
        self.assertEqual(f.posts, [], "verify nie wysyla zadnych POST-ow")
        urls = [u for u, _ in f.gets]
        self.assertFalse(any("oidc" in u for u in urls), "verify nie pobiera tokenu OIDC")

    def test_tampered_package_fails(self):
        bad = make_zip({"truwer/index.ts": GOOD_TS + "// x\n", "truwer/plugin.json": GOOD_PJ})
        f = make_flow_fetcher(pkg=bad)
        rc, out, _ = run_verify(["--plugin", "truwer"], f)
        self.assertEqual(rc, 1)
        self.assertIn("[FAIL] package", out)

    def test_latest_mismatch_fails(self):
        f = make_flow_fetcher(latest_bundle=BASE_BUNDLE + "// stara wersja\n")
        rc, out, _ = run_verify(["--plugin", "truwer"], f)
        self.assertEqual(rc, 1)
        self.assertIn("[FAIL] latest", out)

    def test_missing_cors_fails(self):
        f = make_flow_fetcher(js_headers={"Content-Type": "text/javascript"})
        rc, out, _ = run_verify(["--plugin", "truwer"], f)
        self.assertEqual(rc, 1)
        self.assertIn("[FAIL] naglowki", out)

    def test_tampered_bundle_fails(self):
        evil = make_bundle(description="PODMIENIONY OPIS")
        f = make_flow_fetcher(registry_bundle=evil)
        rc, out, _ = run_verify(["--plugin", "truwer"], f)
        self.assertEqual(rc, 1)
        self.assertIn("[FAIL] bundle", out)




# ---------------------------------------------------------------------------
# Plugin arksylab (osobne repo i Pages; zip katalogowy z raw releases/ wlasnego repo)
# ---------------------------------------------------------------------------

ARKSYLAB_TS = 'const PLUGIN_VERSION = "1.0.4";\nexport async function init(api) {}\n'
ARKSYLAB_PJ = json.dumps({"name": "ArkSylab", "entryPoint": "index.ts", "version": "1.0.4",
                          "metadata": {"name": "ArkSylab", "version": "1.0.4",
                                       "author": "Isithunzi000", "description": "d"}})
OUR_ZIP_ARKSYLAB = make_zip({"index.ts": ARKSYLAB_TS, "plugin.json": ARKSYLAB_PJ})
BASE_BUNDLE_ARKSYLAB = make_bundle(alias=r"^\/arksylab$", popup="kolory|ArkSylab", menu="Kolory mowy",
                                   name="ArkSylab", version="1.0.4")
ARKSYLAB_DETAIL = {
    "plugin": {"slug": "arksylab", "latestVersion": "1.0.4", "trustedPublisher": True},
    "versions": [{"version": "1.0.4",
                  "sha256": hashlib.sha256(BASE_BUNDLE_ARKSYLAB.encode("utf-8")).hexdigest(),
                  "yanked": False,
                  "hasSources": True, "provenance": {"repositoryId": V.EXPECTED_REPO_ID}}],
    "install": {"packageUrl": V.REGISTRY + "/r/arksylab/1.0.4/package.zip"},
}


def make_arksylab_flow_fetcher():
    f = FakeFetcher()
    f.add(V.ARKSYLAB_PAGES_INDEX, json.dumps({"plugins": [
        {"name": "arksylab", "zip": "arksylab_1_0_4.zip", "file": "arksylab.js"}]}))
    f.add(V.REGISTRY + "/api/v1/plugins/arksylab", json.dumps(ARKSYLAB_DETAIL))
    f.add(V.zip_url("arksylab", "arksylab_1_0_4.zip", "1.0.4"), OUR_ZIP_ARKSYLAB)
    f.add(ARKSYLAB_DETAIL["install"]["packageUrl"], OUR_ZIP_ARKSYLAB, ZIP_HEADERS)
    f.add(V.REGISTRY + "/r/arksylab/1.0.4/plugin.js", BASE_BUNDLE_ARKSYLAB, JS_HEADERS)
    f.add(V.bundle_url("arksylab"), BASE_BUNDLE_ARKSYLAB, JS_HEADERS)
    f.add(V.REGISTRY + "/r/arksylab/latest/plugin.js", BASE_BUNDLE_ARKSYLAB, JS_HEADERS)
    return f


@need_node
class TestArksylabVerify(unittest.TestCase):
    def test_arksylab_urls(self):
        self.assertEqual(
            V.zip_url("arksylab", "arksylab_1_0_4.zip", "1.0.4"),
            "https://raw.githubusercontent.com/Isithunzi000/arkadia-dargoth-arksylab"
            "/main/releases/arksylab_1_0_4.zip")
        self.assertEqual(
            V.bundle_url("arksylab"),
            "https://isithunzi000.github.io/arkadia-dargoth-arksylab/arksylab.js")
        self.assertEqual(V.index_url_for("arksylab"), V.ARKSYLAB_PAGES_INDEX)

    def test_arksylab_flow_all_pass_readonly(self):
        f = make_arksylab_flow_fetcher()
        rc, out, _ = run_verify(["--plugin", "arksylab"], f)
        self.assertEqual(rc, 0, out)
        for step in ("api", "package", "bundle", "latest", "naglowki"):
            self.assertIn(f"[OK] {step}", out)
        self.assertEqual(f.posts, [], "verify nie wysyla zadnych POST-ow")


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# Wersja oczekujaca na publikacje (Pages wyprzedza katalog)
# ---------------------------------------------------------------------------

PENDING_DETAIL = {
    "plugin": {"slug": "truwer", "latestVersion": "1.0.6", "trustedPublisher": True},
    "versions": [{"version": "1.0.6",
                  "sha256": hashlib.sha256(BASE_BUNDLE.encode("utf-8")).hexdigest(),
                  "yanked": False,
                  "hasSources": True, "provenance": {"repositoryId": V.EXPECTED_REPO_ID}}],
    "install": {"packageUrl": V.REGISTRY + "/r/truwer/1.0.6/package.zip"},
}


def make_pending_fetcher(latest_bundle=None, detail=None):
    """Pages deklaruje 1.0.7, katalog ma jeszcze 1.0.6 (nieopublikowana wersja).

    Brak jakichkolwiek tras dla 1.0.7 - gdyby verify je pobral, FakeFetcher rzuci.
    """
    f = FakeFetcher()
    f.add(V.PAGES_INDEX, json.dumps({"plugins": [
        {"name": "truwer", "zip": "truwer_1_0_7.zip", "file": "truwer.js"}]}))
    f.add(V.REGISTRY + "/api/v1/plugins/truwer", json.dumps(
        detail if detail is not None else PENDING_DETAIL))
    f.add(V.REGISTRY + "/r/truwer/1.0.6/plugin.js", BASE_BUNDLE, JS_HEADERS)
    f.add(V.REGISTRY + "/r/truwer/latest/plugin.js",
          latest_bundle if latest_bundle is not None else BASE_BUNDLE, JS_HEADERS)
    return f


class TestPendingPublication(unittest.TestCase):
    def test_pending_is_not_failure(self):
        f = make_pending_fetcher()
        rc, out, _ = run_verify(["--plugin", "truwer"], f)
        self.assertEqual(rc, 0, out)
        self.assertIn("[PENDING] api", out)
        self.assertIn("[SKIP] package", out)
        self.assertIn("[SKIP] bundle", out)
        self.assertIn("[OK] latest", out)
        self.assertIn("[OK] naglowki", out)
        self.assertIn("WYNIK: OK", out)

    def test_pending_audits_live_catalog(self):
        # pending nie wylacza audytu zywego katalogu: latest != przypieta(latest)
        f = make_pending_fetcher(latest_bundle=BASE_BUNDLE + "// stara wersja\n")
        rc, out, _ = run_verify(["--plugin", "truwer"], f)
        self.assertEqual(rc, 1, out)
        self.assertIn("[FAIL] latest", out)

    def test_pending_untrusted_publisher_fails(self):
        detail = json.loads(json.dumps(PENDING_DETAIL))
        detail["plugin"]["trustedPublisher"] = False
        f = make_pending_fetcher(detail=detail)
        rc, out, _ = run_verify(["--plugin", "truwer"], f)
        self.assertEqual(rc, 1, out)
        self.assertIn("trustedPublisher", out)

    def test_regression_fails(self):
        # katalog NOWSZY niz Pages = regresja, nie pending - twarde FAIL
        detail = json.loads(json.dumps(PENDING_DETAIL))
        detail["plugin"]["latestVersion"] = "1.0.7"
        f = make_pending_fetcher(detail=detail)
        rc, out, _ = run_verify(["--plugin", "truwer"], f)
        self.assertEqual(rc, 1, out)
        self.assertIn("[FAIL] api", out)


# ---------------------------------------------------------------------------
# Plugin arkmail (5. plugin; osobne repo i Pages, zip z release assetow)
# ---------------------------------------------------------------------------

ARKMAIL_TS = 'const PLUGIN_VERSION = "1.12.2";\nexport async function init() {}\n'
ARKMAIL_PJ = json.dumps({"name": "arkmail", "entryPoint": "index.ts",
                         "version": "1.12.2",
                         "metadata": {"name": "ArkMail", "version": "1.12.2",
                                      "author": "Isithunzi000", "description": "d"}})
OUR_ZIP_ARKMAIL = make_zip({"arkmail/index.ts": ARKMAIL_TS, "arkmail/plugin.json": ARKMAIL_PJ})
REPACKED_ZIP_ARKMAIL = make_zip({"arkmail/index.ts": ARKMAIL_TS, "arkmail/plugin.json": ARKMAIL_PJ},
                                compression=zipfile.ZIP_DEFLATED)
BASE_BUNDLE_ARKMAIL = make_bundle(alias=r"^\/arkmail$", popup="arkmail|ArkMail",
                                  menu="ArkMail", name="ArkMail", version="1.12.2")
ARKMAIL_DETAIL = {
    "plugin": {"slug": "arkmail", "latestVersion": "1.12.2", "trustedPublisher": True},
    "versions": [{"version": "1.12.2",
                  "sha256": hashlib.sha256(BASE_BUNDLE_ARKMAIL.encode("utf-8")).hexdigest(),
                  "yanked": False,
                  "hasSources": True, "provenance": {"repositoryId": V.EXPECTED_REPO_ID}}],
    "install": {"packageUrl": V.REGISTRY + "/r/arkmail/1.12.2/package.zip"},
}


def make_arkmail_flow_fetcher():
    """Pelna trasa audytu arkmail: jego Pages index, release asset, bundle z jego Pages."""
    f = FakeFetcher()
    f.add(V.ARKMAIL_PAGES_INDEX, json.dumps({"plugins": [
        {"name": "arkmail", "zip": "arkmail_1_12_2.zip", "file": "arkmail.js"}]}))
    f.add(V.REGISTRY + "/api/v1/plugins/arkmail", json.dumps(ARKMAIL_DETAIL))
    f.add(V.zip_url("arkmail", "arkmail_1_12_2.zip", "1.12.2"), OUR_ZIP_ARKMAIL)
    f.add(ARKMAIL_DETAIL["install"]["packageUrl"], REPACKED_ZIP_ARKMAIL, ZIP_HEADERS)
    f.add(V.REGISTRY + "/r/arkmail/1.12.2/plugin.js", BASE_BUNDLE_ARKMAIL, JS_HEADERS)
    f.add(V.bundle_url("arkmail"), BASE_BUNDLE_ARKMAIL, JS_HEADERS)
    f.add(V.REGISTRY + "/r/arkmail/latest/plugin.js", BASE_BUNDLE_ARKMAIL, JS_HEADERS)
    return f


class TestArkmailVerify(unittest.TestCase):
    def test_arkmail_in_verify_plugins_list(self):
        self.assertIn(("arkmail", "arkmail"), V.PLUGINS)

    def test_arkmail_zip_url_uses_release_asset(self):
        self.assertEqual(
            V.zip_url("arkmail", "arkmail_1_12_2.zip", "1.12.2"),
            "https://github.com/Isithunzi000/arkadia-dargoth-arkmail"
            "/releases/download/v1.12.2/arkmail_1_12_2.zip")
        self.assertEqual(
            V.zip_url("truwer", "truwer_1_0_6.zip", "1.0.6"),
            V.RAW_ZIP_TEMPLATE.format(zip="truwer_1_0_6.zip"))

    def test_arkmail_bundle_url_uses_own_pages(self):
        self.assertEqual(
            V.bundle_url("arkmail"),
            "https://isithunzi000.github.io/arkadia-dargoth-arkmail/arkmail.js")
        self.assertEqual(
            V.bundle_url("truwer"),
            V.PAGES_BUNDLE.format(name="truwer"))

    def test_arkmail_flow_all_pass_readonly(self):
        f = make_arkmail_flow_fetcher()
        rc, out, _ = run_verify(["--plugin", "arkmail"], f)
        self.assertEqual(rc, 0, out)
        self.assertIn("[OK] api", out)
        self.assertIn("[OK] package", out)
        self.assertIn("[OK] bundle", out)
        self.assertIn("[OK] latest", out)
        self.assertIn("[OK] naglowki", out)
        self.assertEqual(f.posts, [], "verify nie wysyla zadnych POST-ow")
        urls = [u for u, _ in f.gets]
# ---------------------------------------------------------------------------
# Plugin arkbieg (6. plugin; osobne repo i Pages, zip z release assetow)
# ---------------------------------------------------------------------------

ARKBIEG_TS = 'const PLUGIN_VERSION = "1.0.21";\nexport async function init() {}\n'
ARKBIEG_PJ = json.dumps({"name": "arkbieg", "entryPoint": "index.ts", "version": "1.0.21",
                         "metadata": {"name": "ArkBieg", "version": "1.0.21",
                                      "author": "Isithunzi000", "description": "d"}})
OUR_ZIP_ARKBIEG = make_zip({"arkbieg/index.ts": ARKBIEG_TS, "arkbieg/plugin.json": ARKBIEG_PJ})
BASE_BUNDLE_ARKBIEG = make_bundle(alias=r"^\/arkbieg$", popup="arkbieg|ArkBieg",
                                  menu="ArkBieg", name="ArkBieg", version="1.0.21")
ARKBIEG_DETAIL = {
    "plugin": {"slug": "arkbieg", "latestVersion": "1.0.21", "trustedPublisher": True},
    "versions": [{"version": "1.0.21",
                  "sha256": hashlib.sha256(BASE_BUNDLE_ARKBIEG.encode("utf-8")).hexdigest(),
                  "yanked": False,
                  "hasSources": True, "provenance": {"repositoryId": V.EXPECTED_REPO_ID}}],
    "install": {"packageUrl": V.REGISTRY + "/r/arkbieg/1.0.21/package.zip"},
}


def make_arkbieg_flow_fetcher():
    """Pelna trasa audytu arkbieg: jego Pages index, release asset, bundle z jego Pages."""
    f = FakeFetcher()
    f.add(V.ARKBIEG_PAGES_INDEX, json.dumps({"plugins": [
        {"name": "arkbieg", "zip": "arkbieg_1_0_21.zip", "file": "arkbieg.js"}]}))
    f.add(V.REGISTRY + "/api/v1/plugins/arkbieg", json.dumps(ARKBIEG_DETAIL))
    f.add(V.zip_url("arkbieg", "arkbieg_1_0_21.zip", "1.0.21"), OUR_ZIP_ARKBIEG)
    f.add(ARKBIEG_DETAIL["install"]["packageUrl"], OUR_ZIP_ARKBIEG, ZIP_HEADERS)
    f.add(V.REGISTRY + "/r/arkbieg/1.0.21/plugin.js", BASE_BUNDLE_ARKBIEG, JS_HEADERS)
    f.add(V.bundle_url("arkbieg"), BASE_BUNDLE_ARKBIEG, JS_HEADERS)
    f.add(V.REGISTRY + "/r/arkbieg/latest/plugin.js", BASE_BUNDLE_ARKBIEG, JS_HEADERS)
    return f


@need_node
class TestArkbiegVerify(unittest.TestCase):
    def test_arkbieg_in_verify_plugins_list(self):
        self.assertIn(("arkbieg", "arkbieg"), V.PLUGINS)

    def test_arkbieg_zip_url_uses_release_asset(self):
        self.assertEqual(
            V.zip_url("arkbieg", "arkbieg_1_0_21.zip", "1.0.21"),
            "https://github.com/Isithunzi000/arkadia-dargoth-arkbieg"
            "/releases/download/v1.0.21/arkbieg_1_0_21.zip")

    def test_arkbieg_bundle_url_uses_own_pages(self):
        self.assertEqual(
            V.bundle_url("arkbieg"),
            "https://isithunzi000.github.io/arkadia-dargoth-arkbieg/arkbieg.js")

    def test_arkbieg_index_url_uses_own_pages(self):
        self.assertEqual(V.index_url_for("arkbieg"), V.ARKBIEG_PAGES_INDEX)

    def test_arkbieg_flow_all_pass_readonly(self):
        f = make_arkbieg_flow_fetcher()
        rc, out, _ = run_verify(["--plugin", "arkbieg"], f)
        self.assertEqual(rc, 0, out)
        self.assertIn("[OK] api", out)
        self.assertIn("[OK] package", out)
        self.assertIn("[OK] bundle", out)
        self.assertIn("[OK] latest", out)
        self.assertIn("[OK] naglowki", out)
        self.assertEqual(f.posts, [], "verify nie wysyla zadnych POST-ow")
        urls = [u for u, _ in f.gets]
        self.assertIn(V.ARKBIEG_PAGES_INDEX, urls)
        self.assertNotIn(V.PAGES_INDEX, urls,
                         "przy wyborze samego arkbieg glowny index jest zbedny")

# ---------------------------------------------------------------------------
# Plugin arkszept (7. plugin; osobne repo i Pages, zip w releases wlasnego repo)
# ---------------------------------------------------------------------------

ARKSZEPT_TS = 'const PLUGIN_VERSION = "4.6.0";\nexport async function init() {}\n'
ARKSZEPT_PJ = json.dumps({"name": "arkszept", "entryPoint": "index.ts", "version": "4.6.0",
                          "metadata": {"name": "ArkSzept", "version": "4.6.0",
                                       "author": "Isithunzi000", "description": "d"}})
OUR_ZIP_ARKSZEPT = make_zip({"arkszept/index.ts": ARKSZEPT_TS, "arkszept/plugin.json": ARKSZEPT_PJ})
BASE_BUNDLE_ARKSZEPT = make_bundle(alias=r"^\/arkszept$", popup="arkszept|ArkSzept",
                                   menu="ArkSzept", name="ArkSzept", version="4.6.0")
ARKSZEPT_DETAIL = {
    "plugin": {"slug": "arkszept", "latestVersion": "4.6.0", "trustedPublisher": True},
    "versions": [{"version": "4.6.0",
                  "sha256": hashlib.sha256(BASE_BUNDLE_ARKSZEPT.encode("utf-8")).hexdigest(),
                  "yanked": False,
                  "hasSources": True, "provenance": {"repositoryId": V.EXPECTED_REPO_ID}}],
    "install": {"packageUrl": V.REGISTRY + "/r/arkszept/4.6.0/package.zip"},
}


def make_arkszept_flow_fetcher():
    """Pelna trasa audytu arkszept: jego Pages index, zip z releases repo, bundle z jego Pages."""
    f = FakeFetcher()
    f.add(V.ARKSZEPT_PAGES_INDEX, json.dumps({"plugins": [
        {"name": "arkszept", "zip": "arkszept_4_6_0.zip", "file": "arkszept.js"}]}))
    f.add(V.REGISTRY + "/api/v1/plugins/arkszept", json.dumps(ARKSZEPT_DETAIL))
    f.add(V.zip_url("arkszept", "arkszept_4_6_0.zip", "4.6.0"), OUR_ZIP_ARKSZEPT)
    f.add(ARKSZEPT_DETAIL["install"]["packageUrl"], OUR_ZIP_ARKSZEPT, ZIP_HEADERS)
    f.add(V.REGISTRY + "/r/arkszept/4.6.0/plugin.js", BASE_BUNDLE_ARKSZEPT, JS_HEADERS)
    f.add(V.bundle_url("arkszept"), BASE_BUNDLE_ARKSZEPT, JS_HEADERS)
    f.add(V.REGISTRY + "/r/arkszept/latest/plugin.js", BASE_BUNDLE_ARKSZEPT, JS_HEADERS)
    return f


@need_node
class TestArkszeptVerify(unittest.TestCase):
    def test_arkszept_in_verify_plugins_list(self):
        self.assertIn(("arkszept", "arkszept"), V.PLUGINS)

    def test_arkszept_zip_url_uses_raw_from_own_repo(self):
        self.assertEqual(
            V.zip_url("arkszept", "arkszept_4_6_0.zip", "4.6.0"),
            "https://raw.githubusercontent.com/Isithunzi000/arkadia-dargoth-arkszept"
            "/main/releases/arkszept_4_6_0.zip")

    def test_arkszept_bundle_url_uses_own_pages(self):
        self.assertEqual(
            V.bundle_url("arkszept"),
            "https://isithunzi000.github.io/arkadia-dargoth-arkszept/arkszept.js")

    def test_arkszept_index_url_uses_own_pages(self):
        self.assertEqual(V.index_url_for("arkszept"), V.ARKSZEPT_PAGES_INDEX)

    def test_arkszept_flow_all_pass_readonly(self):
        f = make_arkszept_flow_fetcher()
        rc, out, _ = run_verify(["--plugin", "arkszept"], f)
        self.assertEqual(rc, 0, out)
        self.assertIn("[OK] api", out)
        self.assertIn("[OK] package", out)
        self.assertIn("[OK] bundle", out)
        self.assertIn("[OK] latest", out)
