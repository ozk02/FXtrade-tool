import contextlib
import io
import os
import tempfile
import unittest
import zipfile

from fxtrade.cli import main
from fxtrade.data.csv_feed import CSVFeed
from fxtrade.data.merge import _parse_line, merge_files


def mt_line(date, time, o, h, l, c, v=0):
    return f"{date},{time},{o},{h},{l},{c},{v}\n"


class MergeTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def path(self, name):
        return os.path.join(self.dir, name)

    def make_zip(self, name, members):
        with zipfile.ZipFile(self.path(name), "w") as zf:
            for member, text in members.items():
                zf.writestr(member, text)
        return self.path(name)

    def read(self, name):
        with open(self.path(name), encoding="utf-8") as f:
            return f.read().splitlines()


class TestParseLine(unittest.TestCase):
    def test_metatrader_format(self):
        self.assertEqual(_parse_line("2000.05.30,17:27,105.23,105.24,105.22,105.23,0"),
                         (200005301727, "105.23", "105.24", "105.22", "105.23", "0"))

    def test_histdata_ascii_format(self):
        self.assertEqual(_parse_line("20000530 172700;105.230000;105.240000;105.220000;105.230000;0"),
                         (200005301727, "105.230000", "105.240000", "105.220000", "105.230000", "0"))

    def test_iso_format(self):
        self.assertEqual(_parse_line("2000-05-30T17:27:00,105.23,105.24,105.22,105.23,10")[0], 200005301727)

    def test_rejects_header_and_broken_rows(self):
        for bad in ("Date,Time,Open,High,Low,Close,Volume", "", "garbage",
                    "2000.05.30,17:27,105.23,105.20,105.22,105.23,0",    # 高値 < 始値
                    "2000.13.30,17:27,105.23,105.24,105.22,105.23,0",    # 13月
                    "2000.05.30,17:27,abc,105.24,105.22,105.23,0"):
            with self.subTest(line=bad):
                self.assertIsNone(_parse_line(bad))


class TestMergeFiles(MergeTestBase):
    def test_histdata_style_zips_are_merged_in_order(self):
        # 2001年のzipを先に渡しても、時刻順に並ぶ。.txt(欠損レポート)は読まない。
        self.make_zip("HISTDATA_COM_MT_USDJPY_M12001.zip", {
            "DAT_MT_USDJPY_M1_2001.csv": mt_line("2001.01.02", "00:00", 114.1, 114.2, 114.0, 114.1)
                                         + mt_line("2001.01.02", "00:01", 114.1, 114.3, 114.1, 114.2),
            "DAT_MT_USDJPY_M1_2001.txt": "HistData.com gap report: 2001.01.03 missing\n",
        })
        self.make_zip("HISTDATA_COM_MT_USDJPY_M12000.zip", {
            "DAT_MT_USDJPY_M1_2000.csv": mt_line("2000.12.29", "23:59", 114.0, 114.1, 113.9, 114.0),
        })
        stats = merge_files([self.dir], self.path("out.csv"))
        self.assertEqual(self.read("out.csv"), [
            "2000.12.29,23:59,114.0,114.1,113.9,114.0,0",
            "2001.01.02,00:00,114.1,114.2,114.0,114.1,0",
            "2001.01.02,00:01,114.1,114.3,114.1,114.2,0",
        ])
        self.assertEqual((stats.rows_out, stats.skipped, stats.sources), (3, 0, 2))
        self.assertEqual((stats.first, stats.last), ("2000.12.29 23:59", "2001.01.02 00:01"))

    def test_overlap_between_files_is_not_duplicated(self):
        a = self.path("a.csv")
        b = self.path("b.csv")
        with open(a, "w") as f:
            f.write(mt_line("2020.01.01", "00:00", 1, 1, 1, 1) + mt_line("2020.01.01", "00:01", 1, 1, 1, 1))
        with open(b, "w") as f:
            f.write(mt_line("2020.01.01", "00:01", 1, 1, 1, 1) + mt_line("2020.01.01", "00:02", 1, 1, 1, 1))
        stats = merge_files([a, b], self.path("out.csv"))
        self.assertEqual(stats.rows_out, 3)
        self.assertEqual(stats.duplicates, 1)

    def test_mixed_formats_and_unsorted_rows(self):
        p = self.path("mixed.csv")
        with open(p, "w") as f:
            f.write("Date,Time,Open,High,Low,Close,Volume\n")                       # ヘッダ行
            f.write("20200101 000200;1.3;1.3;1.3;1.3;0\n")                          # 順不同・ASCII形式
            f.write(mt_line("2020.01.01", "00:00", 1.1, 1.1, 1.1, 1.1))
            f.write("2020-01-01T00:01:00,1.2,1.2,1.2,1.2,5\n")
        stats = merge_files([p], self.path("out.csv"))
        self.assertEqual([l.split(",")[1] for l in self.read("out.csv")], ["00:00", "00:01", "00:02"])
        self.assertEqual(stats.skipped, 1)

    def test_shift_hours_crosses_midnight(self):
        p = self.path("x.csv")
        with open(p, "w") as f:
            f.write(mt_line("2020.12.31", "20:30", 1, 1, 1, 1))
        merge_files([p], self.path("out.csv"), shift_hours=7)
        self.assertEqual(self.read("out.csv"), ["2021.01.01,03:30,1,1,1,1,0"])

    def test_h1_aggregation(self):
        p = self.path("m1.csv")
        with open(p, "w") as f:
            f.write(mt_line("2020.01.01", "10:00", 100, 101, 99.5, 100.5, 3))
            f.write(mt_line("2020.01.01", "10:30", 100.5, 102, 100.0, 101.5, 2))
            f.write(mt_line("2020.01.01", "10:59", 101.5, 101.6, 98.0, 99.0, 1))
            f.write(mt_line("2020.01.01", "11:00", 99.0, 99.2, 98.9, 99.1, 4))
        merge_files([p], self.path("out.csv"), h1_out_path=self.path("h1.csv"))
        self.assertEqual(self.read("h1.csv"), [
            "2020.01.01,10:00,100,102,98.0,99.0,6",     # 始値=最初, 高値=最大, 安値=最小, 終値=最後, 出来高=合計
            "2020.01.01,11:00,99.0,99.2,98.9,99.1,4",
        ])

    def test_output_is_readable_by_the_tool(self):
        p = self.path("m1.csv")
        with open(p, "w") as f:
            for i in range(120):
                f.write(mt_line("2020.01.01", f"{i // 60:02d}:{i % 60:02d}", 150, 150.1, 149.9, 150))
        merge_files([p], self.path("out.csv"), h1_out_path=self.path("h1.csv"))
        self.assertEqual(len(CSVFeed(self.path("out.csv"))), 120)
        self.assertEqual(len(CSVFeed(self.path("h1.csv"))), 2)

    def test_empty_source_is_reported(self):
        p = self.path("empty.csv")
        with open(p, "w") as f:
            f.write("nothing useful\n")
        stats = merge_files([p], self.path("out.csv"))
        self.assertEqual(stats.rows_out, 0)
        self.assertTrue(stats.notes)


class TestMergeCommand(MergeTestBase):
    def test_cli(self):
        self.make_zip("y.zip", {"d.csv": mt_line("2020.01.01", "00:00", 1, 1, 1, 1)})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["merge-data", self.path("y.zip"), "--out", self.path("o.csv")])
        self.assertEqual(code, 0)
        self.assertIn("まとめた本数 : 1 本", out.getvalue())

    def test_cli_missing_input(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main(["merge-data", self.path("nope.zip"), "--out", self.path("o.csv")])
        self.assertEqual(code, 1)
        self.assertIn("見つかりません", err.getvalue())


if __name__ == "__main__":
    unittest.main()
