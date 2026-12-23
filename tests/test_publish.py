"""Testy skryptu publikacji do katalogu Dargoth (scripts/publish.py).

Zasada red->green: te testy padaja na braku implementacji, a po dodaniu
scripts/publish.py caly zestaw musi przechodzic lokalnie.
"""

import io
import json
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import publish as P  # noqa: E402


# ---------------------------------------------------------------------------
# Fixtury
# ---------------------------------------------------------------------------

def index_doc(truwer_ver="1.0.5", imperium_ver="1.8.23", ishtar_ver="1.8.22",
              treningi_ver="1.6.7", skip=None):
    plugins = []
    for name, ver in (("imperium_cal", imperium_ver), ("ishtar_cal", ishtar_ver),
                      ("treningi", treningi_ver), ("truwer", truwer_ver)):
        if name == skip:
            continue
        z = f"{name}_{ver.replace('.', '_')}.zip"
        plugins.append({"name": name, "zip": z, "file": f"{name}.js", "kb": "1.0"})
    return {"built": "2026-09-07T00:00:00.000Z", "plugins": plugins}


def registry_doc(slugs):
    """slugs: dict slug -> wersja (None = brak wpisu w katalogu)."""
    items = [{"slug": s, "latestVersion": v} for s, v in slugs.items() if v is not None]
    return {"items": items}


def arkmail_index_doc(arkmail_ver="1.12.2"):
    """Index Pages repo arkmail (osobne zrodlo prawdy o wydaniach ArkMail)."""
    z = f"arkmail_{arkmail_ver.replace('.', '_')}.zip"
    return {"built": "2026-10-21T00:00:00.000Z", "plugins": [
        {"name": "arkmail", "zip": z, "file": "arkmail.js", "kb": "148.0"}]}


def arkszept_index_doc(arkszept_ver="4.6.0"):
    """Index Pages repo arkszept (osobne zrodlo prawdy o wydaniach ArkSzeptu)."""
    z = f"arkszept_{arkszept_ver.replace('.', '_')}.zip"
    return {"built": "2026-12-15T00:00:00.000Z", "plugins": [
        {"name": "arkszept", "zip": z, "file": "arkszept.js", "kb": "5747.6"}]}


def arksylab_index_doc(arksylab_ver="1.0.4"):
    z = f"arksylab_{arksylab_ver.replace('.', '_')}.zip"
    return {"built": "2026-12-22T00:00:00.000Z", "plugins": [
        {"name": "arksylab", "zip": z, "file": "arksylab.js", "kb": "104.9"}]}


def merged_index_doc(**kw):
    """Scalony index, jaki run() przekazuje build_plan: glowny + arkmail + arkbieg + arkszept."""
    doc = index_doc(**kw)
    doc["plugins"] = (doc["plugins"] + arkmail_index_doc()["plugins"]
                      + arkbieg_index_doc()["plugins"]
                      + arkszept_index_doc()["plugins"]
                      + arksylab_index_doc()["plugins"])
    return doc


def make_zip(name, zip_ver, ts_ver=None, json_ver=None, double_ts=False, no_json=False):
    ts_ver = zip_ver if ts_ver is None else ts_ver
    json_ver = zip_ver if json_ver is None else json_ver
    ts = 'import PluginApi, { PluginInfo } from "plugin-api";\n'
    ts += f'const PLUGIN_VERSION = "{ts_ver}";\n'
    if double_ts:
        ts += f'const PLUGIN_VERSION = "{ts_ver}";\n'
    ts += 'export async function init(api) {}\n'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.writestr(f"{name}/index.ts", ts)
        if not no_json:
            pj = {
                "name": name,
                "entryPoint": "index.ts",
                "metadata": {"name": name, "version": json_ver, "author": "Isithunzi000", "description": "x"},
                "folders": [],
            }
            z.writestr(f"{name}/plugin.json", json.dumps(pj))
    return buf.getvalue()


class FakeFetcher:
    """Atrapa warstwy HTTP: kolejkuje odpowiedzi GET i rejestruje POST-y."""

    def __init__(self):
        self.gets = []   # (url, headers)
        self.posts = []  # (url, body, headers)
        self.routes = {}

    def add(self, url, *payloads):
        self.routes[url] = [p if isinstance(p, bytes) else p.encode("utf-8") for p in payloads]

    def get(self, url, headers=None):
        self.gets.append((url, headers))
        if url not in self.routes:
            raise P.PublishError(f"GET {url}: brak trasy")
        queue = self.routes[url]
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def post(self, url, body, headers):
        self.posts.append((url, body, headers))
        return b'{"ok": true}'


LIST_URL_ALL = P.REGISTRY + "/api/v1/plugins?slugs=imperium-cal,ishtar-cal,treningi,truwer,arkmail,arkbieg,arkszept,arksylab"
OIDC_ENV = {
    "ACTIONS_ID_TOKEN_REQUEST_URL": "http://oidc.local/token?run=1",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "req-tok",
}
OIDC_FULL_URL = "http://oidc.local/token?run=1&audience=arkadia-plugins"


def make_flow_fetcher(registry_slugs):
    """Fetcher z pelna trasa: indexy (glowny + arkmail + arkbieg + arkszept), lista katalogu, zip, OIDC, detail."""
    f = FakeFetcher()
    f.add(P.PAGES_INDEX, json.dumps(index_doc()))
    f.add(P.ARKMAIL_PAGES_INDEX, json.dumps(arkmail_index_doc()))
    f.add(P.ARKBIEG_PAGES_INDEX, json.dumps(arkbieg_index_doc()))
    f.add(P.ARKSZEPT_PAGES_INDEX, json.dumps(arkszept_index_doc()))
    f.add(P.ARKSYLAB_PAGES_INDEX, json.dumps(arksylab_index_doc()))
    f.add(LIST_URL_ALL, json.dumps(registry_doc(registry_slugs)))
    return f


# ---------------------------------------------------------------------------
# Wersje i nazwy
# ---------------------------------------------------------------------------

class TestVersions(unittest.TestCase):
    def test_parse_version_ok(self):
        self.assertEqual(P.parse_version("1.8.23"), (1, 8, 23))
        self.assertEqual(P.parse_version("0.0.1"), (0, 0, 1))

    def test_parse_version_rejects_garbage(self):
        for bad in ("", "1.8", "1.8.x", "v1.8.23", "1.8.23-rc", "1..2"):
            with self.assertRaises(P.PublishError, msg=bad):
                P.parse_version(bad)

    def test_version_newer_semver(self):
        self.assertTrue(P.version_newer("1.8.23", "1.8.22"))
        self.assertTrue(P.version_newer("1.10.0", "1.9.9"))
        self.assertFalse(P.version_newer("1.8.23", "1.8.23"))
        self.assertFalse(P.version_newer("1.0.5", "1.0.6"))

    def test_parse_zip_name(self):
        self.assertEqual(P.parse_zip_name("imperium_cal_1_8_23.zip"), ("imperium_cal", "1.8.23"))
        self.assertEqual(P.parse_zip_name("truwer_1_0_5.zip"), ("truwer", "1.0.5"))

    def test_parse_zip_name_rejects(self):
        for bad in ("foo.zip", "x_1_2.zip", "x_1_2_3.js", "x_1_2_3.zip.bak"):
            with self.assertRaises(P.PublishError, msg=bad):
                P.parse_zip_name(bad)


# ---------------------------------------------------------------------------
# Plan publikacji
# ---------------------------------------------------------------------------

class TestPlan(unittest.TestCase):
    def test_nothing_new_all_skip(self):
        plan = P.build_plan(merged_index_doc(), registry_doc({
            "imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
            "treningi": "1.6.7", "truwer": "1.0.5", "arkmail": "1.12.2", "arkbieg": "1.0.21", "arkszept": "4.6.0", "arksylab": "1.0.4"}))
        self.assertEqual(len(plan), 8)
        self.assertTrue(all(p.action == "skip" for p in plan))

    def test_one_new_version_only_that_publishes(self):
        plan = P.build_plan(merged_index_doc(), registry_doc({
            "imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
            "treningi": "1.6.7", "truwer": "1.0.4", "arkmail": "1.12.2", "arkbieg": "1.0.21", "arkszept": "4.6.0", "arksylab": "1.0.4"}))
        actions = {p.slug: p.action for p in plan}
        self.assertEqual(actions, {"imperium-cal": "skip", "ishtar-cal": "skip",
                                   "treningi": "skip", "truwer": "publish",
                                   "arkmail": "skip", "arkbieg": "skip",
                                   "arkszept": "skip", "arksylab": "skip"})
        truwer = [p for p in plan if p.slug == "truwer"][0]
        self.assertEqual(truwer.version, "1.0.5")
        self.assertEqual(truwer.zip_name, "truwer_1_0_5.zip")
        self.assertEqual(truwer.registry_version, "1.0.4")

    def test_registry_missing_slug_means_publish(self):
        plan = P.build_plan(merged_index_doc(), registry_doc({
            "imperium-cal": "1.8.23", "ishtar-cal": "1.8.22"}))
        truwer = [p for p in plan if p.slug == "truwer"][0]
        self.assertEqual(truwer.action, "publish")
        self.assertIsNone(truwer.registry_version)

    def test_registry_newer_means_skip(self):
        plan = P.build_plan(merged_index_doc(), registry_doc({
            "imperium-cal": "1.8.23", "ishtar-cal": "1.8.22", "truwer": "9.9.9"}))
        truwer = [p for p in plan if p.slug == "truwer"][0]
        self.assertEqual(truwer.action, "skip")

    def test_missing_plugin_in_index_is_error(self):
        with self.assertRaises(P.PublishError):
            P.build_plan(merged_index_doc(skip="truwer"), registry_doc({"truwer": "1.0.5"}))

    def test_selected_plugin_limits_plan(self):
        plan = P.build_plan(merged_index_doc(), registry_doc({"truwer": "1.0.4"}), selected={"truwer"})
        self.assertEqual([p.slug for p in plan], ["truwer"])

    def test_selected_unknown_slug_is_error(self):
        with self.assertRaises(P.PublishError):
            P.build_plan(merged_index_doc(), registry_doc({}), selected={"nie-ma-takiego"})


# ---------------------------------------------------------------------------
# Guard wersji na zipie
# ---------------------------------------------------------------------------

class TestGuard(unittest.TestCase):
    def test_ok(self):
        data = make_zip("truwer", "1.0.5")
        self.assertEqual(P.guard_zip("truwer_1_0_5.zip", data), "1.0.5")

    def test_mismatch_ts(self):
        with self.assertRaises(P.PublishError):
            P.guard_zip("truwer_1_0_5.zip", make_zip("truwer", "1.0.5", ts_ver="1.0.4"))

    def test_mismatch_plugin_json(self):
        with self.assertRaises(P.PublishError):
            P.guard_zip("truwer_1_0_5.zip", make_zip("truwer", "1.0.5", json_ver="9.9.9"))

    def test_missing_plugin_json(self):
        with self.assertRaises(P.PublishError):
            P.guard_zip("truwer_1_0_5.zip", make_zip("truwer", "1.0.5", no_json=True))

    def test_double_plugin_version(self):
        with self.assertRaises(P.PublishError):
            P.guard_zip("truwer_1_0_5.zip", make_zip("truwer", "1.0.5", double_ts=True))

    def test_bad_zip_name(self):
        with self.assertRaises(P.PublishError):
            P.guard_zip("truwer.zip", make_zip("truwer", "1.0.5"))


# ---------------------------------------------------------------------------
# Multipart
# ---------------------------------------------------------------------------

class TestMultipart(unittest.TestCase):
    def test_fields_and_file(self):
        body, ctype = P.build_multipart(
            [("slug", "truwer"), ("version", "1.0.5")], "file", "truwer_1_0_5.zip", b"ZIPDATA",
            boundary="TESTBOUNDARY")
        self.assertIn("multipart/form-data; boundary=TESTBOUNDARY", ctype)
        self.assertIn(b'name="slug"\r\n\r\ntruwer\r\n', body)
        self.assertIn(b'name="version"\r\n\r\n1.0.5\r\n', body)
        self.assertIn(b'name="file"; filename="truwer_1_0_5.zip"', body)
        self.assertIn(b"ZIPDATA", body)
        self.assertTrue(body.endswith(b"--TESTBOUNDARY--\r\n"))


# ---------------------------------------------------------------------------
# Plugin treningi (4. plugin w wydawcy)
# ---------------------------------------------------------------------------

class TestTreningiPlugin(unittest.TestCase):
    def test_treningi_in_publish_plugins_list(self):
        self.assertIn(("treningi", "treningi"), P.PLUGINS)

    def test_treningi_in_verify_plugins_list(self):
        from scripts import verify as V
        self.assertIn(("treningi", "treningi"), V.PLUGINS)

    def test_parse_args_accepts_treningi(self):
        args = P.parse_args(["--plugin", "treningi"])
        self.assertEqual(args.plugin, "treningi")

    def test_plan_includes_treningi(self):
        plan = P.build_plan(merged_index_doc(), registry_doc({
            "imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
            "treningi": "1.6.7", "truwer": "1.0.5", "arkmail": "1.12.2", "arkbieg": "1.0.21", "arkszept": "4.6.0", "arksylab": "1.0.4"}))
        self.assertEqual([p.slug for p in plan],
                         ["imperium-cal", "ishtar-cal", "treningi", "truwer",
                          "arkmail", "arkbieg", "arkszept", "arksylab"])

    def test_treningi_missing_in_registry_means_publish(self):
        plan = P.build_plan(merged_index_doc(), registry_doc({
            "imperium-cal": "1.8.23", "ishtar-cal": "1.8.22", "truwer": "1.0.5"}))
        treningi = [p for p in plan if p.slug == "treningi"][0]
        self.assertEqual(treningi.action, "publish")
        self.assertIsNone(treningi.registry_version)
        self.assertEqual(treningi.zip_name, "treningi_1_6_7.zip")


# ---------------------------------------------------------------------------
# Plugin arkmail (5. plugin w wydawcy; osobne repo i Pages, zip z release)
# ---------------------------------------------------------------------------

class TestArkmailPlugin(unittest.TestCase):
    def test_arkmail_in_publish_plugins_list(self):
        self.assertIn(("arkmail", "arkmail"), P.PLUGINS)

    def test_arkmail_in_verify_plugins_list(self):
        from scripts import verify as V
        self.assertIn(("arkmail", "arkmail"), V.PLUGINS)

    def test_parse_args_accepts_arkmail(self):
        args = P.parse_args(["--plugin", "arkmail"])
        self.assertEqual(args.plugin, "arkmail")

    def test_plan_includes_arkmail_before_arkbieg(self):
        plan = P.build_plan(merged_index_doc(), registry_doc({
            "imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
            "treningi": "1.6.7", "truwer": "1.0.5", "arkmail": "1.12.2", "arkbieg": "1.0.21", "arkszept": "4.6.0", "arksylab": "1.0.4"}))
        self.assertEqual([p.slug for p in plan],
                         ["imperium-cal", "ishtar-cal", "treningi", "truwer",
                          "arkmail", "arkbieg", "arkszept", "arksylab"])

    def test_arkmail_missing_in_registry_means_publish(self):
        plan = P.build_plan(merged_index_doc(), registry_doc({
            "imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
            "treningi": "1.6.7", "truwer": "1.0.5"}))
        arkmail = [p for p in plan if p.slug == "arkmail"][0]
        self.assertEqual(arkmail.action, "publish")
        self.assertIsNone(arkmail.registry_version)
        self.assertEqual(arkmail.zip_name, "arkmail_1_12_2.zip")

    def test_arkmail_zip_url_uses_release_asset(self):
        # zip arkmail NIE lezy w arkadia-dargoth-plugins/releases - pobieramy
        # go z asseta GitHub Release repo arkadia-dargoth-arkmail (publiczny
        # URL po upublicznieniu repo; katalog i tak wymaga publicznego zipa).
        self.assertEqual(
            P.zip_url("arkmail", "arkmail_1_12_2.zip", "1.12.2"),
            "https://github.com/Isithunzi000/arkadia-dargoth-arkmail"
            "/releases/download/v1.12.2/arkmail_1_12_2.zip")
        # pozostale pluginy dalej z releases repo arkadia-dargoth-plugins
        self.assertEqual(
            P.zip_url("truwer", "truwer_1_0_5.zip", "1.0.5"),
            P.RAW_ZIP_TEMPLATE.format(zip="truwer_1_0_5.zip"))


# ---------------------------------------------------------------------------
# Przeplyw run() end-to-end na atraph HTTP
# ---------------------------------------------------------------------------

class TestRun(unittest.TestCase):
    def run_script(self, argv, env, fetcher):
        out, err = io.StringIO(), io.StringIO()
        rc = P.run(argv, env, fetcher, out, err)
        return rc, out.getvalue(), err.getvalue()

    def test_dry_run_reports_and_sends_nothing(self):
        f = make_flow_fetcher({"imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
                               "treningi": "1.6.7", "truwer": "1.0.4",
                               "arkmail": "1.12.2", "arkbieg": "1.0.21", "arkszept": "4.6.0", "arksylab": "1.0.4"})
        f.add(P.RAW_ZIP_TEMPLATE.format(zip="truwer_1_0_5.zip"), make_zip("truwer", "1.0.5"))
        rc, out, _ = self.run_script([], {}, f)
        self.assertEqual(rc, 0)
        self.assertIn("DRY-RUN", out)
        self.assertEqual(f.posts, [])
        urls = [u for u, _ in f.gets]
        self.assertFalse(any("oidc" in u for u in urls), "bez --publish nie pobieramy tokenu OIDC")

    def test_no_new_versions_is_clean_noop(self):
        f = make_flow_fetcher({"imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
                               "treningi": "1.6.7", "truwer": "1.0.5",
                               "arkmail": "1.12.2", "arkbieg": "1.0.21", "arkszept": "4.6.0", "arksylab": "1.0.4"})
        rc, out, _ = self.run_script(["--publish"], OIDC_ENV, f)
        self.assertEqual(rc, 0)
        self.assertIn("Brak nowych wersji", out)
        self.assertEqual(f.posts, [])
        urls = [u for u, _ in f.gets]
        self.assertFalse(any("oidc" in u for u in urls), "bez nowych wersji nie pobieramy tokenu OIDC")

    def test_publish_blocked_outside_actions(self):
        f = make_flow_fetcher({"imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
                               "treningi": "1.6.7", "truwer": "1.0.4",
                               "arkmail": "1.12.2", "arkbieg": "1.0.21", "arkszept": "4.6.0", "arksylab": "1.0.4"})
        f.add(P.RAW_ZIP_TEMPLATE.format(zip="truwer_1_0_5.zip"), make_zip("truwer", "1.0.5"))
        rc, _, err = self.run_script(["--publish"], {}, f)
        self.assertEqual(rc, 1)
        self.assertIn("GitHub Actions", err)
        self.assertEqual(f.posts, [])

    def test_full_publish_flow(self):
        f = make_flow_fetcher({"imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
                               "treningi": "1.6.7", "truwer": "1.0.4",
                               "arkmail": "1.12.2", "arkbieg": "1.0.21", "arkszept": "4.6.0", "arksylab": "1.0.4"})
        zip_data = make_zip("truwer", "1.0.5")
        f.add(P.RAW_ZIP_TEMPLATE.format(zip="truwer_1_0_5.zip"), zip_data)
        f.add(OIDC_FULL_URL, json.dumps({"value": "tok-123"}))
        f.add(P.REGISTRY + "/api/v1/plugins/truwer", json.dumps({"plugin": {"latestVersion": "1.0.5"}}))
        rc, out, _ = self.run_script(["--publish"], OIDC_ENV, f)
        self.assertEqual(rc, 0)
        self.assertIn("opublikowano truwer 1.0.5", out)
        self.assertEqual(len(f.posts), 1)
        url, body, headers = f.posts[0]
        self.assertEqual(url, P.REGISTRY + "/api/v1/publish")
        self.assertEqual(headers["Authorization"], "Bearer tok-123")
        self.assertIn("multipart/form-data", headers["Content-Type"])
        self.assertIn(b'name="slug"\r\n\r\ntruwer\r\n', body)
        self.assertIn(b'name="version"\r\n\r\n1.0.5\r\n', body)
        self.assertIn(b'name="changelog"\r\n\r\nWydanie 1.0.5\r\n', body)
        self.assertIn(b'filename="truwer_1_0_5.zip"', body)
        self.assertIn(zip_data, body)

    def test_custom_changelog(self):
        f = make_flow_fetcher({"imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
                               "treningi": "1.6.7", "truwer": "1.0.4",
                               "arkmail": "1.12.2", "arkbieg": "1.0.21", "arkszept": "4.6.0", "arksylab": "1.0.4"})
        f.add(P.RAW_ZIP_TEMPLATE.format(zip="truwer_1_0_5.zip"), make_zip("truwer", "1.0.5"))
        f.add(OIDC_FULL_URL, json.dumps({"value": "tok-123"}))
        f.add(P.REGISTRY + "/api/v1/plugins/truwer", json.dumps({"plugin": {"latestVersion": "1.0.5"}}))
        rc, _, _ = self.run_script(["--publish", "--changelog", "Poprawki naglowka"], OIDC_ENV, f)
        self.assertEqual(rc, 0)
        self.assertIn("Poprawki naglowka".encode("utf-8"), f.posts[0][1])

    def test_guard_failure_aborts_before_any_post(self):
        f = make_flow_fetcher({"imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
                               "treningi": "1.6.7", "truwer": "1.0.4",
                               "arkmail": "1.12.2", "arkbieg": "1.0.21", "arkszept": "4.6.0", "arksylab": "1.0.4"})
        f.add(P.RAW_ZIP_TEMPLATE.format(zip="truwer_1_0_5.zip"), make_zip("truwer", "1.0.5", ts_ver="1.0.4"))
        rc, _, err = self.run_script(["--publish"], OIDC_ENV, f)
        self.assertEqual(rc, 1)
        self.assertEqual(f.posts, [])

    def test_registry_verify_after_publish_must_match(self):
        f = make_flow_fetcher({"imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
                               "treningi": "1.6.7", "truwer": "1.0.4",
                               "arkmail": "1.12.2", "arkbieg": "1.0.21", "arkszept": "4.6.0", "arksylab": "1.0.4"})
        f.add(P.RAW_ZIP_TEMPLATE.format(zip="truwer_1_0_5.zip"), make_zip("truwer", "1.0.5"))
        f.add(OIDC_FULL_URL, json.dumps({"value": "tok-123"}))
        # katalog po publikacji nadal pokazuje stara wersje -> blad
        f.add(P.REGISTRY + "/api/v1/plugins/truwer", json.dumps({"plugin": {"latestVersion": "1.0.4"}}))
        rc, _, err = self.run_script(["--publish"], OIDC_ENV, f)
        self.assertEqual(rc, 1)
        self.assertIn("weryfikacja", err.lower())

    def test_each_publish_uses_fresh_oidc_token(self):
        # katalog odrzuca ponownie uzyty token OIDC (HTTP 422) - kazdy POST
        # musi miec swiezy token (zweryfikowane w boju: run 34169691714)
        f = FakeFetcher()
        f.add(P.PAGES_INDEX, json.dumps(index_doc(ishtar_ver="1.8.23", truwer_ver="1.0.6")))
        f.add(P.ARKMAIL_PAGES_INDEX, json.dumps(arkmail_index_doc()))
        f.add(P.ARKBIEG_PAGES_INDEX, json.dumps(arkbieg_index_doc()))
        f.add(P.ARKSZEPT_PAGES_INDEX, json.dumps(arkszept_index_doc()))
        f.add(P.ARKSYLAB_PAGES_INDEX, json.dumps(arksylab_index_doc()))
        f.add(LIST_URL_ALL, json.dumps(registry_doc({
            "imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
            "treningi": "1.6.7", "truwer": "1.0.5", "arkmail": "1.12.2", "arkbieg": "1.0.21", "arkszept": "4.6.0", "arksylab": "1.0.4"})))
        f.add(P.RAW_ZIP_TEMPLATE.format(zip="ishtar_cal_1_8_23.zip"), make_zip("ishtar_cal", "1.8.23"))
        f.add(P.RAW_ZIP_TEMPLATE.format(zip="truwer_1_0_6.zip"), make_zip("truwer", "1.0.6"))
        f.add(OIDC_FULL_URL, json.dumps({"value": "tok-1"}), json.dumps({"value": "tok-2"}))
        f.add(P.REGISTRY + "/api/v1/plugins/ishtar-cal", json.dumps({"plugin": {"latestVersion": "1.8.23"}}))
        f.add(P.REGISTRY + "/api/v1/plugins/truwer", json.dumps({"plugin": {"latestVersion": "1.0.6"}}))
        rc, out, _ = self.run_script(["--publish"], OIDC_ENV, f)
        self.assertEqual(rc, 0)
        self.assertEqual(len(f.posts), 2)
        self.assertEqual(f.posts[0][2]["Authorization"], "Bearer tok-1")
        self.assertEqual(f.posts[1][2]["Authorization"], "Bearer tok-2")
        oidc_calls = [u for u, _ in f.gets if "oidc" in u]
        self.assertEqual(len(oidc_calls), 2)

    def test_selected_plugin_uses_single_slug_query(self):
        f = FakeFetcher()
        f.add(P.PAGES_INDEX, json.dumps(index_doc()))
        f.add(P.REGISTRY + "/api/v1/plugins?slugs=truwer", json.dumps(registry_doc({"truwer": "1.0.5"})))
        rc, out, _ = self.run_script(["--plugin", "truwer"], {}, f)
        self.assertEqual(rc, 0)
        urls = [u for u, _ in f.gets]
        self.assertIn(P.REGISTRY + "/api/v1/plugins?slugs=truwer", urls)
        self.assertNotIn(LIST_URL_ALL, urls)
        self.assertNotIn(P.ARKMAIL_PAGES_INDEX, urls,
                         "bez arkmail w wyborze nie pobieramy jego indexu")

    def test_selected_arkmail_fetches_only_arkmail_index(self):
        f = FakeFetcher()
        f.add(P.ARKMAIL_PAGES_INDEX, json.dumps(arkmail_index_doc()))
        f.add(P.REGISTRY + "/api/v1/plugins?slugs=arkmail",
              json.dumps(registry_doc({"arkmail": "1.12.2"})))
        rc, out, _ = self.run_script(["--plugin", "arkmail"], {}, f)
        self.assertEqual(rc, 0)
        urls = [u for u, _ in f.gets]
        self.assertIn(P.ARKMAIL_PAGES_INDEX, urls)
        self.assertNotIn(P.PAGES_INDEX, urls,
                         "przy wyborze samego arkmail glowny index jest zbedny")


# ---------------------------------------------------------------------------
# Plugin arkbieg (6. plugin w wydawcy; osobne repo i Pages, zip z release)
# ---------------------------------------------------------------------------

def arkbieg_index_doc(arkbieg_ver="1.0.21"):
    """Index Pages repo arkbieg (osobne zrodlo prawdy o wydaniach ArkBiega)."""
    z = f"arkbieg_{arkbieg_ver.replace('.', '_')}.zip"
    return {"built": "2026-12-03T00:00:00.000Z", "plugins": [
        {"name": "arkbieg", "zip": z, "file": "arkbieg.js", "kb": "53.7"}]}


class TestArkbiegPlugin(unittest.TestCase):
    def test_arkbieg_in_publish_plugins_list(self):
        self.assertIn(("arkbieg", "arkbieg"), P.PLUGINS)

    def test_arkbieg_in_verify_plugins_list(self):
        from scripts import verify as V
        self.assertIn(("arkbieg", "arkbieg"), V.PLUGINS)

    def test_parse_args_accepts_arkbieg(self):
        args = P.parse_args(["--plugin", "arkbieg"])
        self.assertEqual(args.plugin, "arkbieg")

    def test_plan_includes_arkbieg_as_last(self):
        plan = P.build_plan(merged_index_doc(), registry_doc({
            "imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
            "treningi": "1.6.7", "truwer": "1.0.5", "arkmail": "1.12.2",
            "arkbieg": "1.0.21"}))
        self.assertEqual([p.slug for p in plan],
                         ["imperium-cal", "ishtar-cal", "treningi", "truwer",
                          "arkmail", "arkbieg", "arkszept", "arksylab"])

    def test_arkbieg_missing_in_registry_means_publish(self):
        plan = P.build_plan(merged_index_doc(), registry_doc({
            "imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
            "treningi": "1.6.7", "truwer": "1.0.5", "arkmail": "1.12.2"}))
        arkbieg = [p for p in plan if p.slug == "arkbieg"][0]
        self.assertEqual(arkbieg.action, "publish")
        self.assertIsNone(arkbieg.registry_version)
        self.assertEqual(arkbieg.zip_name, "arkbieg_1_0_21.zip")

    def test_arkbieg_zip_url_uses_release_asset(self):
        # zip arkbieg NIE lezy w arkadia-dargoth-plugins/releases - pobieramy
        # go z asseta GitHub Release repo arkadia-dargoth-arkbieg.
        self.assertEqual(
            P.zip_url("arkbieg", "arkbieg_1_0_21.zip", "1.0.21"),
            "https://github.com/Isithunzi000/arkadia-dargoth-arkbieg"
            "/releases/download/v1.0.21/arkbieg_1_0_21.zip")

    def test_index_url_for_arkbieg_uses_own_pages(self):
        self.assertEqual(P.index_url_for("arkbieg"), P.ARKBIEG_PAGES_INDEX)

    def _run(self, argv, env, fetcher):
        out, err = io.StringIO(), io.StringIO()
        rc = P.run(argv, env, fetcher, out, err)
        return rc, out.getvalue(), err.getvalue()

    def test_selected_arkbieg_fetches_only_arkbieg_index(self):
        f = FakeFetcher()
        f.add(P.ARKBIEG_PAGES_INDEX, json.dumps(arkbieg_index_doc()))
        f.add(P.REGISTRY + "/api/v1/plugins?slugs=arkbieg",
              json.dumps(registry_doc({"arkbieg": "1.0.21"})))
        rc, out, _ = self._run(["--plugin", "arkbieg"], {}, f)
        self.assertEqual(rc, 0)
        urls = [u for u, _ in f.gets]
        self.assertIn(P.ARKBIEG_PAGES_INDEX, urls)
        self.assertNotIn(P.PAGES_INDEX, urls,
                         "przy wyborze samego arkbieg glowny index jest zbedny")

    def test_dry_run_arkbieg_publish_candidate_guard_ok(self):
        f = FakeFetcher()
        f.add(P.ARKBIEG_PAGES_INDEX, json.dumps(arkbieg_index_doc()))
        f.add(P.REGISTRY + "/api/v1/plugins?slugs=arkbieg", json.dumps(registry_doc({})))
        f.add("https://github.com/Isithunzi000/arkadia-dargoth-arkbieg"
              "/releases/download/v1.0.21/arkbieg_1_0_21.zip",
              make_zip("arkbieg", "1.0.21"))
        rc, out, _ = self._run(["--plugin", "arkbieg"], {}, f)
        self.assertEqual(rc, 0)
        self.assertIn("DRY-RUN", out)
        self.assertIn("arkbieg: nasza 1.0.21 / katalog - -> publish (brak wpisu w katalogu)", out)
        self.assertEqual(f.posts, [])


# ---------------------------------------------------------------------------
# Plugin arkszept (7. plugin w wydawcy; osobne repo i Pages, zip w releases)
# ---------------------------------------------------------------------------

class TestArkszeptPlugin(unittest.TestCase):
    def test_arkszept_in_publish_plugins_list(self):
        self.assertIn(("arkszept", "arkszept"), P.PLUGINS)

    def test_arkszept_in_verify_plugins_list(self):
        from scripts import verify as V
        self.assertIn(("arkszept", "arkszept"), V.PLUGINS)

    def test_parse_args_accepts_arkszept(self):
        args = P.parse_args(["--plugin", "arkszept"])
        self.assertEqual(args.plugin, "arkszept")

    def test_plan_includes_arksylab_as_last(self):
        plan = P.build_plan(merged_index_doc(), registry_doc({
            "imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
            "treningi": "1.6.7", "truwer": "1.0.5", "arkmail": "1.12.2",
            "arkbieg": "1.0.21", "arkszept": "4.2.3", "arksylab": "1.0.4"}))
        self.assertEqual([p.slug for p in plan],
                         ["imperium-cal", "ishtar-cal", "treningi", "truwer",
                          "arkmail", "arkbieg", "arkszept", "arksylab"])

    def test_arkszept_missing_in_registry_means_publish(self):
        plan = P.build_plan(merged_index_doc(), registry_doc({
            "imperium-cal": "1.8.23", "ishtar-cal": "1.8.22",
            "treningi": "1.6.7", "truwer": "1.0.5", "arkmail": "1.12.2",
            "arkbieg": "1.0.21"}))
        arkszept = [p for p in plan if p.slug == "arkszept"][0]
        self.assertEqual(arkszept.action, "publish")
        self.assertIsNone(arkszept.registry_version)
        self.assertEqual(arkszept.zip_name, "arkszept_4_6_0.zip")

    def test_arkszept_zip_url_uses_raw_from_own_repo(self):
        # zip arkszept lezy w releases/ wlasnego repo (jak pluginy glowne,
        # tylko inne repo) - pobieramy go raw z arkadia-dargoth-arkszept.
        self.assertEqual(
            P.zip_url("arkszept", "arkszept_4_6_0.zip", "4.6.0"),
            "https://raw.githubusercontent.com/Isithunzi000/arkadia-dargoth-arkszept"
            "/main/releases/arkszept_4_6_0.zip")

    def test_index_url_for_arkszept_uses_own_pages(self):
        self.assertEqual(P.index_url_for("arkszept"), P.ARKSZEPT_PAGES_INDEX)

    def _run(self, argv, env, fetcher):
        out, err = io.StringIO(), io.StringIO()
        rc = P.run(argv, env, fetcher, out, err)
        return rc, out.getvalue(), err.getvalue()

    def test_selected_arkszept_fetches_only_arkszept_index(self):
        f = FakeFetcher()
        f.add(P.ARKSZEPT_PAGES_INDEX, json.dumps(arkszept_index_doc()))
        f.add(P.REGISTRY + "/api/v1/plugins?slugs=arkszept",
              json.dumps(registry_doc({"arkszept": "4.6.0", "arksylab": "1.0.4"})))
        rc, out, _ = self._run(["--plugin", "arkszept"], {}, f)
        self.assertEqual(rc, 0)
        urls = [u for u, _ in f.gets]
        self.assertIn(P.ARKSZEPT_PAGES_INDEX, urls)
        self.assertNotIn(P.PAGES_INDEX, urls,
                         "przy wyborze samego arkszept glowny index jest zbedny")

    def test_dry_run_arkszept_publish_candidate_guard_ok(self):
        f = FakeFetcher()
        f.add(P.ARKSZEPT_PAGES_INDEX, json.dumps(arkszept_index_doc()))
        f.add(P.REGISTRY + "/api/v1/plugins?slugs=arkszept", json.dumps(registry_doc({})))
        f.add("https://raw.githubusercontent.com/Isithunzi000/arkadia-dargoth-arkszept"
              "/main/releases/arkszept_4_6_0.zip",
              make_zip("arkszept", "4.6.0"))
        rc, out, _ = self._run(["--plugin", "arkszept"], {}, f)
        self.assertEqual(rc, 0)
        self.assertIn("DRY-RUN", out)
        self.assertIn("arkszept: nasza 4.6.0 / katalog - -> publish (brak wpisu w katalogu)", out)
        self.assertEqual(f.posts, [])



# ---------------------------------------------------------------------------
# Plugin arksylab (osobne repo i Pages; paczka katalogowa w releases/ repo, gracz pobiera arksylab.zip)
# ---------------------------------------------------------------------------

class TestArksylabPlugin(unittest.TestCase):
    def test_arksylab_in_publish_plugins_list(self):
        self.assertIn(("arksylab", "arksylab"), P.PLUGINS)

    def test_arksylab_in_verify_plugins_list(self):
        from scripts import verify as V
        self.assertIn(("arksylab", "arksylab"), V.PLUGINS)

    def test_parse_args_accepts_arksylab(self):
        args = P.parse_args(["--plugin", "arksylab"])
        self.assertEqual(args.plugin, "arksylab")

    def test_arksylab_plan_last_and_missing_in_registry_publishes(self):
        doc = {"plugins": [
            {"name": name, "zip": f"{name}_9_9_9.zip", "file": f"{name}.js"}
            for name, _ in P.PLUGINS
        ]}
        plan = P.build_plan(doc, registry_doc({}))
        self.assertEqual([p.slug for p in plan][-1], "arksylab")
        self.assertEqual(plan[-1].action, "publish")
        self.assertEqual(plan[-1].zip_name, "arksylab_9_9_9.zip")

    def test_arksylab_urls_use_own_pages_and_raw_repo_zip(self):
        self.assertEqual(P.index_url_for("arksylab"), P.ARKSYLAB_PAGES_INDEX)
        url = P.zip_url("arksylab", "arksylab_1_0_4.zip", "1.0.4")
        self.assertEqual(
            url,
            "https://raw.githubusercontent.com/Isithunzi000/arkadia-dargoth-arksylab"
            "/main/releases/arksylab_1_0_4.zip")
        self.assertNotIn("releases/download", url,
                         "paczka katalogowa nie pochodzi z assetow Release (tam jest tylko arksylab.zip)")

    def test_dry_run_arksylab_selected_fetches_only_own_index_and_no_posts(self):
        f = FakeFetcher()
        f.add(P.ARKSYLAB_PAGES_INDEX, json.dumps({
            "plugins": [{"name": "arksylab", "zip": "arksylab_1_0_4.zip", "file": "arksylab.js"}]}))
        f.add(P.REGISTRY + "/api/v1/plugins?slugs=arksylab", json.dumps(registry_doc({})))
        raw_zip_url = ("https://raw.githubusercontent.com/Isithunzi000/arkadia-dargoth-arksylab"
                       "/main/releases/arksylab_1_0_4.zip")
        f.add(raw_zip_url, make_zip("arksylab", "1.0.4"))
        out, err = io.StringIO(), io.StringIO()
        rc = P.run(["--plugin", "arksylab"], {}, f, out, err)
        self.assertEqual(rc, 0, err.getvalue())
        self.assertIn("arksylab: nasza 1.0.4 / katalog - -> publish (brak wpisu w katalogu)", out.getvalue())
        self.assertIn("guard OK: arksylab_1_0_4.zip (wersja 1.0.4)", out.getvalue())
        self.assertIn("DRY-RUN", out.getvalue())
        self.assertEqual(f.posts, [])
        urls = [u for u, _ in f.gets]
        self.assertNotIn(P.PAGES_INDEX, urls)
        self.assertIn(raw_zip_url, urls)
        self.assertFalse(any("releases/download" in u and "arksylab" in u for u in urls))

    def test_arksylab_versioned_index_zip_matches_plan_version_1_0_10(self):
        doc = {"plugins": [{"name": "arksylab", "zip": "arksylab_1_0_10.zip", "file": "arksylab.js"}]}
        plan = P.build_plan(doc, registry_doc({}), {"arksylab"})
        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0].version, "1.0.10")
        self.assertEqual(plan[0].zip_name, "arksylab_1_0_10.zip")
        self.assertEqual(plan[0].action, "publish")


if __name__ == "__main__":
    unittest.main()
