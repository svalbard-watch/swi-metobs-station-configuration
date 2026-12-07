"""validate_stations.py as the workflow runs it: loading the files, the command line, and
the datasource check against a stand-in for swi-metobs-caching's DATASOURCE_MAPPING."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import validate_stations as vs  # noqa: E402

FIXED = [
    {
        "id": "SN99895",
        "name": "Test station",
        "project": "Test",
        "variables": {"airTemperature": "temperature"},
        "icon": "weather-station",
        "lat": 78.2,
        "lon": 15.6,
        "datasource": "HolfuySource",
    },
    {"id": "empty", "name": "Not mapped yet", "project": "Test", "variables": {}, "icon": "x", "lat": 78, "lon": 15},
]
MOBILE = [
    {
        "id": "boat",
        "name": "Test boat",
        "project": "Test",
        "variables": {},
        "icon": "boat",
        "import_function": "netcdf_boat.netcdf_boat",
    }
]


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, name, data):
        text = data if isinstance(data, str) else json.dumps(data)
        (self.dir / name).write_text(text, encoding="utf-8")

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = vs.main(["validate_stations.py", *map(str, args)])
        return code, out.getvalue(), err.getvalue()


class LoadFilesTest(Folder):
    def test_missing_and_invalid_files_are_errors(self):
        self.write("fixed_stations.json", "[{")
        contents, errors = vs.load_files(self.dir)
        self.assertEqual(contents, {})
        self.assertEqual(errors[1], "mobile_stations.json: file not found")
        self.assertTrue(errors[0].startswith("fixed_stations.json: invalid JSON (Expecting"))


class CommandLineTest(Folder):
    def test_valid_files_print_notes_and_ok(self):
        self.write("fixed_stations.json", FIXED)
        self.write("mobile_stations.json", MOBILE)
        code, out, err = self.run_main(self.dir)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            out.splitlines(),
            [
                "NOTE fixed_stations.json: 1 stations have no variables and return no data: empty",
                "NOTE mobile_stations.json: 1 stations have no variables and return no data: boat",
                "OK   3 stations in 2 files",
            ],
        )

    def test_problems_are_listed_and_exit_1(self):
        self.write("fixed_stations.json", [{**FIXED[0], "datasource": ""}, {"name": "no id"}, "x"])
        self.write("mobile_stations.json", {"not": "a list"})
        code, out, _ = self.run_main(self.dir)
        self.assertEqual(code, 1)
        self.assertIn("FAIL fixed_stations.json [SN99895]: 'datasource' must be a non-empty string", out)
        self.assertIn("FAIL fixed_stations.json [#1]: 'id' must be 1-64 letters", out)
        self.assertIn("FAIL fixed_stations.json [#2]: is not an object", out)
        self.assertIn("FAIL mobile_stations.json: must be a non-empty list of stations", out)
        self.assertNotIn("OK", out)

    def test_wrong_arguments_print_the_usage(self):
        for args in ([], [self.dir, self.dir], [self.dir, "--check-everything"]):
            code, out, err = self.run_main(*args)
            self.assertEqual((code, out), (2, ""))
            self.assertIn("Validate the station files read by swi-metobs-caching.", err)

    def test_the_committed_station_files_pass(self):
        code, out, _ = self.run_main(ROOT / "stations")
        self.assertEqual(code, 0, out)


class DatasourceCheckTest(Folder):
    def test_without_the_caching_code_the_check_cannot_run(self):
        self.write("fixed_stations.json", FIXED)
        self.write("mobile_stations.json", MOBILE)
        with unittest.mock.patch.dict(sys.modules, {"source": None}):
            code, out, err = self.run_main(self.dir, "--check-datasources")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("error: cannot import swi-metobs-caching (is PYTHONPATH=/swi set?)"))

    def caching_package(self, names):
        """A stand-in for swi-metobs-caching's source/datasource/datasourceFactory.py."""
        package = self.dir / "swi" / "source" / "datasource"
        package.mkdir(parents=True)
        (package.parent / "__init__.py").write_text("")
        (package / "__init__.py").write_text("")
        mapping = ", ".join(f"{name!r}: object" for name in names)
        (package / "datasourceFactory.py").write_text(f"DATASOURCE_MAPPING = {{{mapping}}}\n")
        sys.path.insert(0, str(self.dir / "swi"))
        self.addCleanup(sys.path.remove, str(self.dir / "swi"))
        for module in ("source", "source.datasource", "source.datasource.datasourceFactory"):
            self.addCleanup(sys.modules.pop, module, None)

    def test_datasources_are_checked_against_the_caching_code(self):
        self.caching_package(["FrostSource", "HolfuySource"])
        self.assertEqual(vs.known_datasources_from_package(), {"FrostSource", "HolfuySource"})
        self.write("fixed_stations.json", FIXED)
        self.write("mobile_stations.json", MOBILE)
        code, out, _ = self.run_main(self.dir, "--check-datasources")
        self.assertEqual(code, 0)
        self.assertTrue(out.endswith("OK   3 stations in 2 files, datasources checked against 2 known\n"))

    def test_an_unknown_datasource_fails_the_check(self):
        self.caching_package(["FrostSource"])
        self.write("fixed_stations.json", FIXED)
        self.write("mobile_stations.json", MOBILE)
        code, out, _ = self.run_main(self.dir, "--check-datasources")
        self.assertEqual(code, 1)
        self.assertIn("'datasource' 'HolfuySource' is unknown to swi-metobs-caching (known: FrostSource)", out)


if __name__ == "__main__":
    unittest.main()
